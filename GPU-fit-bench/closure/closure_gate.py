"""Known-truth nested bootstrap. Numeric campaigns run WITHOUT build-lock."""
import os
os.environ.update(OPENBLAS_NUM_THREADS='1', OMP_NUM_THREADS='1', MKL_NUM_THREADS='1')
import sys
sys.dont_write_bytecode = True
from pathlib import Path
import argparse
import ctypes as C
import csv
import hashlib
import importlib.util
import json
import time
import warnings
import numpy as np
from scipy import stats

HERE = Path(__file__).resolve().parent
STUDIO = HERE.parents[2]
RUN = Path(os.environ.get('CLOSURE_RUN_DIR', str(STUDIO/'tools/agents/runs/closure1')))
OLD = STUDIO/'tools/agents/runs/lmtune1'
PRODUCT = STUDIO/'wt-cl/jfmarr1/SST-Prototypes/Prototypes/JFM'
sys.path.insert(0, str(PRODUCT/'python'))
from jfm_prefit.cpp_adapter import prefit_characteristic
NAMES = ['I0_A','A','Rs_ohm','Rsh_ohm','alpha','Rsh2_VpowAlpha_per_A','Iph_A']
KEYS = ['I0','A','Rs','Rsh','alpha','Rsh2','I_ph']
MODELS = {4:'SD-RsRsh',6:'SD-RsRsh-alpha-Rsh2',7:'SD-RsRsh-alpha-Rsh2-I_ph'}
DT = np.dtype([('p','<f8',(8,)),('chi','<f8'),('gradient','<f8'),('change','<f8'),('step','<f8'),('iterations','<i4'),('status','<i4'),('fallback','<i4'),('flat','<i4')])
LIB = None
SEED_TAG = 'closure1'

def module(path):
    spec=importlib.util.spec_from_file_location('closure_adapter_'+path.stem,path)
    result=importlib.util.module_from_spec(spec);spec.loader.exec_module(result);return result

def array(x): return np.ascontiguousarray(x,dtype=np.float64)

def library():
    global LIB
    if LIB is None:
        LIB=C.CDLL(str(HERE/'build/Release/closure.dll'))
        ptr=np.ctypeslib.ndpointer(dtype=np.float64,flags='C_CONTIGUOUS')
        LIB.closure_batch.argtypes=[C.c_int]*5+[ptr]*4+[C.c_double]+[ptr]*3+[C.c_uint64,C.c_double]+[C.c_int]*3+[C.c_void_p]
        LIB.closure_model.argtypes=[C.c_int]*3+[ptr,C.c_double,ptr,ptr,ptr]
        LIB.closure_noise.argtypes=[C.c_int,C.c_int,C.c_uint64,ptr]
    return LIB

def model(c,p=None):
    v=array(c['v']);y=np.zeros(len(v));J=np.zeros((len(v),c['n']))
    assert library().closure_model(c['model'],c['n'],len(v),array(c['p'] if p is None else p),c['T'],v,y,J)==0
    return y,J

def normal(n,m,seed):
    z=np.empty((n,m));assert library().closure_noise(n,m,seed,z)==0;return z

def fit(c,y,sigma,prefit,seed,perturb,method,threads,limit):
    y=array(np.atleast_2d(y));sigma=array(np.broadcast_to(sigma,y.shape));out=np.zeros(len(y),dtype=DT)
    code=library().closure_batch(c['model'],c['n'],y.shape[1],len(y),int(c['objective']=='signed_sigma'),array(c['p']),array(prefit),array(c['lo']),array(c['hi']),c['T'],array(c['v']),y,sigma,seed,perturb,method,threads,limit,out.ctypes.data)
    if code: raise RuntimeError(('closure_batch',code))
    return out

def cases():
    old=module(HERE/'../lmtune/campaign.py')
    values=old.fixtures()[-3:]
    for base in values[:]:
        for label,j,x in [('tiny_Rs',2,1e-8),('huge_Rsh',3,1e15)]:
            p=base['p'][:];p[j]=x;values.append({**base,'id':base['id']+'_'+label,'p':p})
    values+=json.loads((OLD/'matched-cases.json').read_text())
    assert len(values)==25
    return values

def floor_value(y):
    mag=np.abs(y);return max(float(np.partition(mag,len(mag)//2)[len(mag)//2]),float(mag.max())*1e-12)*1e-4

def prefit(c,y):
    result=prefit_characteristic(c['v'],y,c['T'],MODELS[c['n']],'light' if c['n']==7 else 'dark','A')
    # No truth-valued defaults: failed/incomplete prefit is a pipeline failure.
    p=[result['parameters'][k]['value'] for k in KEYS[:c['n']]]
    p+= [2.,1e15,0][max(0,c['n']-4):] if c['n']==4 else [0.] if c['n']==6 else []
    p=array(p)
    if len(p)!=7 or not np.isfinite(p).all():raise ValueError('incomplete/nonfinite prefit')
    p[:c['n']]=np.clip(p[:c['n']],c['lo'],c['hi'])
    r=result['fit_range'];v=np.asarray(c['v']);keep=(v>=r['voltage_min']-1e-12)&(v<=r['voltage_max']+1e-12)
    if keep.sum()<c['n']+2:raise ValueError('prefit window too short')
    return p,keep,result['warnings']

def crb(c,sigma):
    _,J=model(c);scale=np.maximum(np.abs(c['p'][:c['n']]),1e-30)
    U,S,V=np.linalg.svd(J/sigma[:,None]*scale,full_matrices=False)
    ratio=S[-1]/S[0]
    # A pseudoinverse would fabricate finite uncertainty in an unobserved direction.
    if ratio<=1e-8:return np.full(c['n'],np.nan),ratio
    covariance=(V.T/S**2)@V
    return np.sqrt(np.diag(covariance))*scale,ratio

def seed_for(cell,rep,stream):
    return int.from_bytes(hashlib.sha256(f'{SEED_TAG}/{cell}/{rep}/{stream}'.encode()).digest()[:8],'little')

def accepted_samples(samples,n):
    valid=np.isfinite(samples['chi'])&np.isfinite(samples['p'][:,:n]).all(axis=1)
    if valid.sum()<3:raise ValueError('fewer than three accepted finite MC members')
    return samples if valid.all() else samples[valid]

def replica(c,pct,variant,rep,method,threads,limit,N,adapter=None,point_limit=2500,outer_noise=None):
    cell=f"{c['id']}_{pct:g}_{variant}"
    ideal,_=model(c);floor=0. if variant=='relative' else floor_value(ideal)
    true_sigma=np.abs(ideal)*pct/100+floor
    noise=normal if outer_noise is None else outer_noise
    y=ideal+noise(1,len(ideal),seed_for(cell,rep,'outer'))[0]*true_sigma
    p,keep,warn=prefit(c,y)
    cc={**c,'v':array(c['v'])[keep].tolist(),'objective':'log_legacy' if variant=='relative' else 'signed_sigma'}
    yy=y[keep];floor_observed=0. if variant=='relative' else floor_value(y)
    sigma_fit=np.abs(yy)*pct/100+floor_observed
    fit_policy=getattr(adapter,'fit',fit) if adapter is not None else fit
    point=fit_policy(cc,yy,sigma_fit,p,seed_for(cell,rep,'point'),0,method,threads,point_limit)[0]
    if not np.isfinite(point['chi']):raise ValueError('nonfinite point fit')
    fitted=array(c['p']);fitted[:c['n']]=point['p'][:c['n']]
    bootstrap_ideal,_=model(cc,fitted)
    mc_sigma=np.abs(bootstrap_ideal)*pct/100+floor_observed
    if np.any(mc_sigma<=0) or not np.isfinite(bootstrap_ideal).all():raise ValueError('invalid MC ideal/sigma')
    seed=seed_for(cell,rep,'mc')
    if adapter is None:
        draws=bootstrap_ideal+normal(N,len(yy),seed)*mc_sigma
        samples=fit(cc,draws,mc_sigma,p,seed,5,method,threads,limit)
    else:
        samples=adapter.bootstrap(cc,bootstrap_ideal,mc_sigma,p,seed,N,threads,limit)
    if len(samples)!=N:raise ValueError('incomplete MC population')
    samples=accepted_samples(samples,c['n']);effective=len(samples)
    x=samples['p'][:,:c['n']]
    sd=x.std(axis=0,ddof=1)
    empirical=np.quantile(x,[.025,.16,.84,.975],axis=0)
    bound=(x<=array(c['lo']))|(x>=array(c['hi']))
    cr,rank=crb(cc,true_sigma[keep])
    return dict(p=point['p'][:c['n']],prefit=p,sd=sd,quantiles=empirical,mcmean=x.mean(axis=0),crb=cr,rank=rank,objective_chi=float(point['chi']),mc_effective=effective,mc_invalid=1-effective/N,
                chi=float(np.sum(((model(cc,fitted)[0]-yy)/true_sigma[keep])**2)),dof=len(yy)-c['n'],
                fit_status=int(point['status']),flat=int(point['flat']),fallback=int(point['fallback']),
                mc_stationary=float(np.mean(samples['status']==1)),mc_flat=float(np.mean(samples['flat'])),
                mc_fallback=float(np.mean(samples['fallback'])),bound=bound.mean(axis=0),window=int(keep.sum()),warnings=len(warn))

def write_json(path,x):
    temporary=path.with_suffix(path.suffix+'.tmp')
    temporary.write_text(json.dumps(x,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
    temporary.replace(path)

def save_npz(path,records):
    temporary=path.with_suffix('.npz.tmp')
    with temporary.open('wb') as f:np.savez_compressed(f,**{k:np.asarray([r[k] for r in records]) for k in records[0]})
    temporary.replace(path)

def savecsv(path,rows):
    if not rows:return
    with path.open('w',newline='',encoding='utf-8-sig') as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)

def metrics(data,c,pct,variant,N,requested,errors):
    K=len(data['p']);attempted=K+errors;rows=[]
    for j in range(c['n']):
        x=data['p'][:,j];sd=data['sd'][:,j];truth=c['p'][j]
        scatter=np.std(x,ddof=1);bias=np.mean(x)-truth
        valid=(sd>0)&np.isfinite(sd);pull=(x[valid]-truth)/sd[valid]
        coverage68=np.abs(x-truth)<=sd;coverage95=np.abs(x-truth)<=stats.norm.ppf(.975)*sd
        # Exact binomial CIs make insufficient precision explicit, even after zero misses.
        ci68=stats.binomtest(int(coverage68.sum()),attempted).proportion_ci(.99)
        ci95=stats.binomtest(int(coverage95.sum()),attempted).proportion_ci(.99)
        c68=float(coverage68.sum()/attempted);c95=float(coverage95.sum()/attempted)
        b=bias/scatter if scatter>0 else np.nan
        bhalf=stats.t.ppf(.995,K-1)/np.sqrt(K)
        width=np.std(pull,ddof=1) if len(pull)>1 else np.nan
        effective=np.asarray(data['mc_effective']) if 'mc_effective' in data else np.full(K,N)
        expected=np.sqrt(np.mean((effective-1)/(effective-3))) if np.all(effective>3) else np.nan
        # Delta-method SE of sample SD uses observed fourth moment, including heavy tails.
        M=len(pull)
        kurtosis=float(np.mean(((pull-pull.mean())/width)**4)) if width>0 else np.nan
        whalf=stats.norm.ppf(.995)*width/expected*np.sqrt(max(0.,kurtosis-(M-3)/(M-1))/(4*M)) if width>0 else 0.
        corrected=width/expected
        ci_width=(corrected-whalf,corrected+whalf)
        target68=stats.norm.cdf(1)-stats.norm.cdf(-1)
        checks=[(b-bhalf,b+bhalf,-.1,.1),(ci_width[0],ci_width[1],.95,1.05),
                (ci68.low,ci68.high,target68-.02,target68+.02),(ci95.low,ci95.high,.93,.97)]
        fail=any(hi<lo_target or lo>hi_target for lo,hi,lo_target,hi_target in checks)
        precise=all(lo>=lo_target and hi<=hi_target for lo,hi,lo_target,hi_target in checks)
        skew=float(stats.skew(x)) if scatter>0 else np.nan
        point_bound=float(np.mean((x<=c['lo'][j])|(x>=c['hi'][j])))
        flat=bool(np.min(effective)<8 or np.mean(data['flat'])>.01 or np.nanmedian(data['rank'])<=1e-8 or np.mean(data['bound'][:,j])>.01 or point_bound>.01 or abs(skew)>1)
        if flat:
            # Coverage remains a binomial experiment; Gaussian width/bias CIs do not.
            fail=any(hi<lo_target or lo>hi_target for lo,hi,lo_target,hi_target in checks[2:])
        status='FAIL' if errors or not valid.all() or fail else 'UNDETERMINED' if flat or not precise or K<requested else 'PASS'
        gof=stats.chi2.sf(data['chi'],data['dof']);ks=stats.kstest(gof,'uniform')
        q=data['quantiles'];cr=data['crb'][:,j]
        rows.append(dict(cell=f"{c['id']}_noise{pct:g}_{variant}",parameter=NAMES[j],K=K,attempted=attempted,N=N,errors=errors,status=status,
          truth=truth,bias=bias,bias_sigma=b,bias_p=float(2*stats.t.sf(abs(b)*np.sqrt(K),K-1)),skew=skew,sigma_true=scatter,sigma_reported=float(np.mean(sd)),sigma_ratio=float(np.sqrt(np.mean(sd**2))/scatter) if scatter>0 else np.nan,
          log10_bias=float(np.mean(np.log10(x))-np.log10(truth)) if truth>0 and np.all(x>0) else np.nan,
          log10_scatter=float(np.std(np.log10(x),ddof=1)) if np.all(x>0) else np.nan,
          pull_mean=float(np.mean(pull)),pull_width=width,pull_kurtosis=kurtosis,pull_width_finiteN=corrected,pull_width_ci_lo=ci_width[0],pull_width_ci_hi=ci_width[1],
          coverage68=c68,coverage68_se=float(np.sqrt(c68*(1-c68)/attempted)),coverage68_ci_lo=ci68.low,coverage68_ci_hi=ci68.high,
          coverage95=c95,coverage95_se=float(np.sqrt(c95*(1-c95)/attempted)),coverage95_ci_lo=ci95.low,coverage95_ci_hi=ci95.high,
          percentile68=float(np.sum((truth>=q[:,1,j])&(truth<=q[:,2,j]))/attempted),percentile95=float(np.sum((truth>=q[:,0,j])&(truth<=q[:,3,j]))/attempted),
          crb_ratio=float(scatter/np.nanmedian(cr)) if np.isfinite(cr).any() else np.nan,rank_ratio=float(np.median(data['rank'])),
          flat=float(np.mean(data['flat'])),bound=float(np.mean(data['bound'][:,j])),point_bound=point_bound,fit_stationary=float(np.mean(data['fit_status']==1)),
          mc_stationary=float(np.mean(data['mc_stationary'])),mc_fallback=float(np.mean(data['mc_fallback'])),mc_effective_min=int(np.min(effective)),mc_effective_mean=float(np.mean(effective)),mc_invalid=float(np.mean(1-effective/N)),gof_ks_p=float(ks.pvalue),gof_reject=float(np.mean(gof<.01))))
    return rows

def run(args):
    global SEED_TAG
    SEED_TAG=args.seed_tag
    RUN.mkdir(parents=True,exist_ok=True);dest=RUN/args.name;dest.mkdir(exist_ok=True)
    adapter=module(Path(args.adapter)) if args.adapter else None
    selected=[c for c in cases() if not args.case or c['id'] in args.case]
    if not selected:raise ValueError('no matching cases')
    sources=[p for p in (PRODUCT/'src/Analysis/Solver').rglob('*') if p.suffix in ('.hpp','.cpp','.h')]+list((PRODUCT/'python/jfm_prefit').glob('*.py'))+[PRODUCT/'python/jfm_constants.py',PRODUCT/'src/Domain/JFMFitSettings.hpp',HERE/'bench.cpp',HERE/'CMakeLists.txt',OLD/'matched-cases.json']
    if args.adapter:sources.append(Path(args.adapter))
    plan=dict(K=args.K,N=args.N,cases=selected,noise=args.noise,variants=args.variant,method=args.method,threads=args.threads,limit=args.limit,point_limit=args.point_limit,adapter=args.adapter,seed_tag=args.seed_tag,
              source_sha256={str(s):hashlib.sha256(s.read_bytes()).hexdigest() for s in sources if s.is_file()},
              dll_sha256=hashlib.sha256((HERE/'build/Release/closure.dll').read_bytes()).hexdigest(),gate_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
    planpath=dest/'manifest.json'
    if planpath.exists() and json.loads(planpath.read_text())!=plan:raise ValueError('manifest mismatch: use a new --name')
    write_json(planpath,plan)
    allrows=[];begin=time.perf_counter()
    for c in selected:
      for pct in args.noise:
       for variant in args.variant:
        cell=f"{c['id']}_noise{pct:g}_{variant}";path=dest/(cell+'.npz');errorpath=dest/(cell+'.errors.json')
        records=[];errors=[]
        if path.exists():
            with np.load(path) as old:
                if 'replica' not in old:raise ValueError('legacy checkpoint without replica IDs: use a new --name')
                records=[{k:old[k][i] for k in old.files} for i in range(len(old['p']))]
        if errorpath.exists():errors=json.loads(errorpath.read_text())
        start=time.perf_counter()
        processed={int(r['replica']) for r in records}|{e['replica'] for e in errors}
        for rep in range(args.K):
            if rep in processed:continue
            try:
                record=replica(c,pct,variant,rep,args.method,args.threads,args.limit,args.N,adapter,args.point_limit)
                record['replica']=rep;records.append(record)
            except (ValueError,RuntimeError,KeyError,FloatingPointError) as e:errors.append(dict(replica=rep,error=str(e)))
            if (rep+1)%16==0 or rep+1==args.K:
                if records:save_npz(path,records)
                write_json(errorpath,errors)
        # A resumed cell can end in already-processed IDs, after the last periodic save.
        if records:save_npz(path,records)
        write_json(errorpath,errors)
        if len(records)>=3:
            data={k:np.asarray([r[k] for r in records]) for k in records[0]};rows=metrics(data,c,pct,variant,args.N,args.K,len(errors));allrows+=rows
            savecsv(path.with_suffix('.csv'),rows)
            for r in rows:
                print(f"{cell} {r['parameter']} {r['status']} bias/sigma={r['bias_sigma']:.4g} pull_width={r['pull_width']:.4g} coverage68/95={r['coverage68']:.4g}/{r['coverage95']:.4g} sigma_ratio={r['sigma_ratio']:.4g} CRB_ratio={r['crb_ratio']:.4g}",flush=True)
        else:
            allrows.append(dict(cell=cell,parameter='ALL',K=len(records),N=args.N,errors=len(errors),status='FAIL'))
        status='FAIL' if errors or any(r['status']=='FAIL' for r in allrows if r['cell']==cell) else 'UNDETERMINED' if any(r['status']=='UNDETERMINED' for r in allrows if r['cell']==cell) else 'PASS'
        print(cell,status,f"K={len(records)}/{args.K} errors={len(errors)} seconds={time.perf_counter()-start:.2f}",flush=True)
    # Rows with completely failed pipelines share the same CSV schema.
    fields=list(dict.fromkeys(k for r in allrows for k in r))
    savecsv(dest/'metrics.csv',[{k:r.get(k,'') for k in fields} for r in allrows])
    write_json(dest/'receipt.json',dict(seconds=time.perf_counter()-begin,completed_cells=len(selected)*len(args.noise)*len(args.variant),parameters=len(allrows)))
    return 1 if any(r['status']=='FAIL' for r in allrows) else 2 if any(r['status']=='UNDETERMINED' for r in allrows) else 0

def check():
    assert DT.itemsize==112 and library().closure_avx2()==1
    cs=cases();assert len(cs)==25 and sum(c['id'].startswith('matched_') for c in cs)==16
    z=normal(8192,8,99123);assert abs(z.mean())<.02 and abs(z.std()-1)<.02
    assert np.array_equal(z[:2],normal(2,8,99123))
    population=np.zeros(4,dtype=DT);population['chi'][0]=np.inf;population['p'][1,0]=2
    finite=accepted_samples(population,4)
    assert len(finite)==3 and (finite['status']==0).all(),'finite nonstationary members must remain accepted'
    assert np.isclose(floor_value(np.array([-1.,2.,3.,4.])),.0003)
    assert seed_for('cell',0,'outer')!=seed_for('cell',0,'mc')
    for c in cs[:3]:
        y,J=model(c);s=np.abs(y)*.01+floor_value(y)
        a=fit(c,y,s,c['p'],91,0,1,1,300)
        b=fit(c,y,s,c['p'],91,0,0,1,300)
        assert a['chi'][0]<1e-12 and b['chi'][0]<1e-12
        yy=y+normal(9,len(y),78)*s
        x=fit(c,yy,s,c['p'],71,5,0,1,300);y2=fit(c,yy,s,c['p'],71,5,0,3,300)
        assert x.tobytes()==y2.tobytes(),'thread parity'
        sd,ratio=crb(c,s);assert ratio>0
        r=replica(c,1,'floor',0,0,2,300,16)
        assert np.isfinite(r['p']).all() and np.isfinite(r['sd']).all()
    c=cs[0];y,_=model(c)
    try:fit(c,y,np.zeros(len(y)),c['p'],1,0,0,1,300)
    except RuntimeError:pass
    else:raise AssertionError('zero sigma must be rejected')
    # The gate must reject an overconfident estimator and never PASS a tiny pilot.
    rng=np.random.default_rng(42);K=32768;c={**cs[0],'p':[10.]*7,'lo':[-100.]*4,'hi':[100.]*4};n=c['n'];p=np.asarray(c['p'][:n])+rng.normal(size=(K,n));sd=np.full((K,n),.3)
    data=dict(p=p,sd=sd,quantiles=np.zeros((K,4,n)),crb=np.ones((K,n)),rank=np.ones(K),chi=np.full(K,80.),dof=np.full(K,80),flat=np.zeros(K),bound=np.zeros((K,n)),fit_status=np.ones(K),mc_stationary=np.ones(K),mc_fallback=np.zeros(K))
    rows=metrics(data,c,1,'floor',128,K,0);assert all(r['status']=='FAIL' for r in rows)
    data['sd']=np.sqrt(rng.chisquare(127,size=(K,n))/127)
    rows=metrics(data,c,1,'floor',128,K,0);assert all(r['status']=='PASS' for r in rows),rows
    assert all(2.7<r['pull_kurtosis']<3.5 for r in rows)
    failed=metrics(data,c,1,'floor',128,2*K,K)
    assert all(r['status']=='FAIL' and .3<r['coverage68']<.4 for r in failed)
    small={k:v[:32] for k,v in data.items()}
    rows=metrics(small,c,1,'floor',128,32,0);assert all(r['status']!='PASS' for r in rows)
    from analyze import power
    assert power()['K_confirmation']==8192
    checkpoint=RUN/'checkpoint-self-check.npz'
    save_npz(checkpoint,[dict(replica=2,p=np.array([1.,2.]))])
    with np.load(checkpoint) as saved:assert saved['replica'].tolist()==[2] and saved['p'].tolist()==[[1.,2.]]
    # Regression: recover ID0 while IDs1/2 already exist; the final checkpoint must include ID0.
    global SEED_TAG
    SEED_TAG='closure1-checkpoint-test'
    test_name='resume-self-check-'+hashlib.sha256(Path(__file__).read_bytes()+(HERE/'build/Release/closure.dll').read_bytes()).hexdigest()[:12]
    dest=RUN/test_name;dest.mkdir(exist_ok=True);records=[]
    for rep in (1,2):
        record=replica(cs[0],1,'floor',rep,0,1,1500,8);record['replica']=rep;records.append(record)
    save_npz(dest/'truth_4p_noise1_floor.npz',records);write_json(dest/'truth_4p_noise1_floor.errors.json',[])
    assert run(argparse.Namespace(name=test_name,K=3,N=8,case=['truth_4p'],noise=[1.],variant=['floor'],method=0,threads=1,limit=1500,point_limit=2500,adapter=None,seed_tag=SEED_TAG)) in (1,2)
    with np.load(dest/'truth_4p_noise1_floor.npz') as saved:assert set(saved['replica'])=={0,1,2}
    print('PASS: production noise, exact truth, thread bit parity, full prefit/fit/MC, overconfidence rejection')

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['check','run']);p.add_argument('--K',type=int,default=64);p.add_argument('--N',type=int,default=128)
    p.add_argument('--name',default='screen');p.add_argument('--case',action='append');p.add_argument('--noise',type=float,nargs='+',default=[.5,1,3,5]);p.add_argument('--variant',nargs='+',choices=['relative','floor'],default=['relative','floor'])
    p.add_argument('--method',type=int,choices=[0,1],default=0);p.add_argument('--threads',type=int,default=16);p.add_argument('--limit',type=int,default=1500);p.add_argument('--point-limit',type=int,default=2500);p.add_argument('--adapter');p.add_argument('--seed-tag',default='closure1')
    args=p.parse_args()
    if args.K<3 or args.N<8 or not 1<=args.threads<=16 or args.limit<1 or args.point_limit<1 or any(x<=0 or x>100 for x in args.noise):p.error('invalid K/N/threads/limit/noise')
    if args.action=='check':check()
    else:raise SystemExit(run(args))
