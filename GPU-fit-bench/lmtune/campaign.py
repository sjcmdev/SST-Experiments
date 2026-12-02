"""CPU experiment. Only check mode is a test; numeric campaigns do not hold build-lock."""
import os
os.environ['PYTHONDONTWRITEBYTECODE']='1'
os.environ['OPENBLAS_NUM_THREADS']='1'
os.environ['OMP_NUM_THREADS']='1'
from pathlib import Path
import ctypes as C
import hashlib
import json
import sys
import time
import csv
import itertools
import numpy as np
from scipy.stats import chi2,ks_2samp,qmc,norm

HERE=Path(__file__).resolve().parent
STUDIO=HERE.parents[2]
RUN=STUDIO/'tools/agents/runs/lmtune1'
METHODS={0:'LM425',1:'geodesic',2:'Nielsen',3:'Marquardt_3_10',4:'delayed_5_2',5:'Broyden5',6:'momentum05',7:'line_search',8:'dogleg',9:'subspace2D',10:'current_scaling',11:'log_shunts',12:'stationarity',13:'VARPRO',14:'augmented_QR',15:'product425'}
NAMES=['I0_A','A','Rs_ohm','Rsh_ohm','alpha','Rsh2_VpowAlpha_per_A','Iph_A']
DT=np.dtype([('p','<f8',(8,)),('chi','<f8'),('gradient','<f8'),('change','<f8'),('step','<f8'),('iterations','<i4'),('status','<i4'),('ms','<f8'),('calls','<i4'),('jacobians','<i4'),('trials','<i4'),('rejected','<i4'),('failed','<i4'),('_pad','<i4')])
LIB=None
def library():
    global LIB
    if LIB is None:
        LIB=C.CDLL(str(HERE/'build/Release/lmtune.dll'))
        ptr=np.ctypeslib.ndpointer(dtype=np.float64,flags='C_CONTIGUOUS')
        LIB.batch.argtypes=[C.c_int]*5+[ptr]*3+[C.c_double]+[ptr]*4+[C.c_int]*3+[C.c_void_p]
        LIB.batch.restype=C.c_int
        LIB.evaluate.argtypes=[C.c_int]*3+[ptr,C.c_double,ptr,ptr,ptr]
        LIB.evaluate.restype=C.c_int
    return LIB
def array(x):return np.ascontiguousarray(x,dtype=np.float64)
def model(c,p=None):
    p=array(c['p'] if p is None else p);v=array(c['v']);value=np.zeros(len(v));J=np.zeros((len(v),c['n']))
    assert library().evaluate(c['model'],c['n'],len(v),p,c['T'],v,value,J)==0
    return value,J
def fit(c,y,sigma,starts,method=0,threads=6,limit=300):
    y=array(np.atleast_2d(y));sigma=array(np.broadcast_to(sigma,y.shape));starts=array(np.broadcast_to(starts,(len(y),8)))
    out=np.zeros(len(y),dtype=DT);begin=time.perf_counter()
    code=library().batch(c['model'],c['n'],y.shape[1],len(y),int(c['objective']=='signed_sigma'),array(c['p']),array(c['lo']),array(c['hi']),c['T'],array(c['v']),y,sigma,starts,method,threads,limit,out.ctypes.data)
    if code:raise RuntimeError(('native batch',code,c['id'],method))
    return out,1000*(time.perf_counter()-begin)
def dump(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
def savecsv(path,rows):
    if not rows:return
    with path.open('w',newline='',encoding='utf-8-sig') as f:
        w=csv.DictWriter(f,fieldnames=list(dict.fromkeys(k for row in rows for k in row)));w.writeheader();w.writerows(rows)
def starts(c,n,seed=713,pct=3):
    rng=np.random.default_rng(seed);p=np.zeros((n,8));p[:,:c['n']]=np.array(c['start'] if 'start' in c else c['p'])[:c['n']]
    values=p[:,:c['n']]
    scale=np.where(np.abs(values)>1e-300,np.abs(values),np.maximum((np.array(c['hi'])-np.array(c['lo']))*1e-12,1e-15))
    jitter=rng.uniform(-pct/100,pct/100,(n,c['n']));zero=np.abs(values)<=1e-300;original=values[zero].copy()
    values *=1+jitter
    values[zero]=original+jitter[zero]*scale[zero]
    p[:,:c['n']]=np.clip(p[:,:c['n']],c['lo'],c['hi']);return p
def noise(c,n,pct,seed=912,kind='iid'):
    ideal,_=model(c);sigma=np.abs(ideal)*pct/100+c.get('floor',0)
    assert np.all(sigma>0)
    if kind=='iid':z=np.random.default_rng(seed).standard_normal((n,len(ideal)))
    elif kind=='antithetic':
        half=np.random.default_rng(seed).standard_normal((n//2,len(ideal)));z=np.concatenate([half,-half])
    else:
        u=qmc.Sobol(len(ideal),scramble=True,seed=seed).random_base2(int(np.log2(n)))
        z=norm.ppf(np.clip(u,np.nextafter(0.,1.),np.nextafter(1.,0.)))
    assert np.isfinite(z).all()
    return ideal+z*sigma,sigma
def fixtures():
    curves=json.loads((STUDIO/'tools/agents/runs/phys1/fixtures.json').read_text())['curves'];cases=[]
    for curve in curves:
        text=(STUDIO/'tools/agents/runs/phys1/fixtures'/f"{curve['name']}.txt").read_text().splitlines();_,T,n,m=text[0].split();n=int(n)
        vals={k:float(v) for k,v in (s.split() for s in text[1:n+1])};pts=np.array([[float(x) for x in s.split()] for s in text[n+1:]])
        names=['I0','A','Rs','Rsh','alpha','Rsh2','I_ph'];p=[vals.get(k,default) for k,default in zip(names,[1e-10,1.5,10,1e15,2,1e15,0])]
        c=dict(id=f'HZB_T{T}_{n}p',model=3 if n==4 else 8,n=n,T=float(T),p=p,v=pts[:,0].tolist(),measured=pts[:,1].tolist(),lo=[1e-30,.3,0,1e-6,.1,1e-6,0][:n],hi=[1,5,1e9,1e15,10,1e15,1e6][:n],objective='log_legacy',source=curve['source'],source_sha256=curve['sha256'])
        assert hashlib.sha256(Path(curve['source']).read_bytes()).hexdigest()==curve['sha256']
        cases.append(c)
    for n in (4,6,7):
        cases.append(dict(id=f'truth_{n}p',model={4:3,6:8,7:9}[n],n=n,T=300.,p=[1e-10,1.5,10.,1e6,2.,1e5,1e-5],v=np.linspace(.02,.85,84).tolist(),lo=[1e-30,.3,0,1e-6,.1,1e-6,0][:n],hi=[1,5,1e9,1e15,10,1e15,1e6][:n],objective='signed_sigma',floor=1e-9))
    return cases
def grid():
    cases=[]
    for base in fixtures()[-3:]:
        def add(kind,indices,values):
            c=dict(base);c['p']=list(base['p']);c['slice']=kind
            for k,x in zip(indices,values):c['p'][k]=float(x)
            c['id']=f"{base['id']}_{kind}_"+'_'.join(f'{x:.5g}' for x in values)
            cases.append(c)
        for rs,rsh in itertools.product([1e-8,1e-3,1,1e2,1e4],[1e3,1e5,1e7,1e11,1e15]):add('Rs_Rsh',[2,3],[rs,rsh])
        axes={0:[1e-18,1e-14,1e-10,1e-7],1:[.7,1.2,2,3.5]}
        if base['n']>=6:axes.update({4:[1.0001,1.1,2,4],5:[1e3,1e5,1e9,1e15]})
        if base['n']==7:axes[6]=[1e-8,1e-6,1e-4,1e-2]
        for k,values in axes.items():
            for x in values:add(NAMES[k],[k],[x])
        if base['n']>=6:
            for alpha,rsh2 in itertools.product([1.0001,1.1,2],[1e3,1e7,1e15]):add('alpha_Rsh2',[4,5],[alpha,rsh2])
    return cases
def diagnostic(c,p,sigma,y):
    values,J=model(c,p);n=c['n'];nominal=np.abs(np.array(c['p'][:n]));scale=np.maximum(np.abs(np.array(p[:n])),np.maximum(nominal*1e-12,1e-30))
    if n==7:scale[6]=max(nominal[6],1e-12)
    if abs(p[2])<nominal[2]*1e-6:scale[2]=nominal[2]
    if c['objective']=='signed_sigma':r=(values-y)/sigma;J=J/sigma[:,None]
    else:r=-np.log1p((values-y)/y)/np.log(y);J=-J/values[:,None]/np.log(y)[:,None]
    S=np.linalg.svd(J*scale,compute_uv=False);unitJ=J/np.maximum(np.linalg.norm(J,axis=0),1e-300)
    corr=np.abs(unitJ.T@unitJ);np.fill_diagonal(corr,0)
    bound=any(p[j]<=c['lo'][j]*(1+1e-10) or p[j]>=c['hi'][j]*(1-1e-10) for j in range(n))
    flat=bool(S[-1]<S[0]*1e-8);gof=float(chi2.sf(r@r,len(y)-n)) if c['objective']=='signed_sigma' else None
    # Legacy objective has no calibrated likelihood; flat/bound need a bootstrap.
    quality='undetermined' if flat or bound or gof is None else 'rejected' if gof<.01 else 'accepted'
    return dict(smin=float(S[-1]),smax=float(S[0]),singular_ratio=float(S[-1]/S[0]),max_correlation=float(corr.max()),flat=flat,bound=bound,p_gof=gof,quality=quality)
def summary(c,pct,method,a,wall,ref,sigma,y):
    n=c['n'];finite=np.isfinite(a['chi'])&np.isfinite(a['p'][:,:n]).all(axis=1);ok=finite&(a['status']==1)
    d=diagnostic(c,np.median(a['p'],axis=0),sigma,y[0])
    shifts=[];ps=[]
    for j in range(n):
        sd=np.std(ref['p'][:,j],ddof=1);q=np.abs(np.quantile(a['p'][:,j],[.05,.5,.95])-np.quantile(ref['p'][:,j],[.05,.5,.95]));shifts.append(float(q.max()/sd) if sd else float(q.max()!=0)*1e300)
        ps.append(float(ks_2samp(ref['p'][:,j],a['p'][:,j],method='asymp').pvalue))
    delta=np.abs(a['chi']-ref['chi'])/np.maximum(ref['chi'],1e-300)
    return dict(case=c['id'],model=n,noise=pct,method=METHODS[method],samples=len(a),converged=float(ok.mean()),finite=float(finite.mean()),p50=float(np.quantile(a['iterations'],.5)),p95=float(np.quantile(a['iterations'],.95)),p99=float(np.quantile(a['iterations'],.99)),wall_ms=wall,fit_ms_p50=float(np.median(a['ms'])),fit_ms_p95=float(np.quantile(a['ms'],.95)),calls=float(np.mean(a['calls'])),jacobians=float(np.mean(a['jacobians'])),retries=float(np.mean(a['rejected'])),max_chi_relative=float(delta.max()),chi_worse=int(np.sum(a['chi']>ref['chi']*(1+1e-8))),max_quantile_sigma=max(shifts),min_ks_p=min(ps),distribution_gate=bool(max(shifts)<=.1 and min(ps)>=.01 and finite.mean()>=np.isfinite(ref['chi']).mean() and ok.sum()>=np.sum(ref['status']==1)-.005*len(a)),**d)
def check():
    assert DT.itemsize==136
    zero={**fixtures()[-1],'p':[1e-10,1.5,0,1e6,2,1e5,0]};z=starts(zero,129)
    assert (z[:,2]==0).any() and (z[:,2]>0).any() and np.max(z[:,2])<=3e-5
    assert (z[:,6]==0).any() and (z[:,6]>0).any()
    for c in fixtures():
        y,s=noise(c,129,1);p=starts(c,129)
        a,_=fit(c,y,s,p,0);b,_=fit(c,y,s,p,15)
        assert all(a[k].tobytes()==b[k].tobytes() for k in ('p','chi','gradient','change','step','iterations','status')), ('instrumentation parity',c['id'])
    for c in fixtures()[-3:]:
        value,J=model(c);p=np.array(c['p']);
        for j in range(c['n']):
            step=max(abs(p[j])*1e-5,1e-20);pp=p.copy();pm=p.copy();pp[j]+=step;pm[j]-=step
            numeric=(model(c,pp)[0]-model(c,pm)[0])/(2*step)
            assert np.linalg.norm(numeric-J[:,j])/max(np.linalg.norm(J[:,j]),1e-20)<2e-5,(c['id'],j)
        y,s=noise(c,4,1);p=starts(c,4)
        for method in range(15):
            a,_=fit(c,y,s,p,method);assert np.isfinite(a['chi']).all(),(c['id'],method)
            assert np.all(a['p'][:,:c['n']]>=np.array(c['lo'])) and np.all(a['p'][:,:c['n']]<=np.array(c['hi'])),(c['id'],method,'bounds')
        exact=model(c)[0];p=starts(c,1,pct=0);a,_=fit(c,exact,s,p,13)
        assert a['chi'][0]<1e-7,(c['id'],'VARPRO exact truth',a['chi'])
    print('PASS: instrumented/product425 bit parity; analytic J differences; all candidate finite/bounds; bounded VARPRO exact truth')
def screen(partition=0,partitions=1):
    cells=[(c,pct) for c in grid() for pct in (.5,1,3,5)]+[(c,pct) for c in fixtures() for pct in (.5,1,3,5)]
    rows=[];paramrows=[];dest=RUN/'screen';dest.mkdir(exist_ok=True)
    for ci,(c,pct) in enumerate(cells):
        if ci%partitions!=partition:continue
        path=dest/f"{c['id']}_noise{pct}.npz";meta=path.with_suffix('.json')
        if meta.exists():rows.extend(json.loads(meta.read_text()));continue
        y,s=noise(c,64,pct,912);p=starts(c,64);outputs={};cellrows=[]
        ref,wall=fit(c,y,s,p);outputs['LM425']=ref
        for method in range(15):
            if method==13 and c['objective']!='signed_sigma':continue
            a,ms=(ref,wall) if method==0 else fit(c,y,s,p,method)
            outputs[METHODS[method]]=a;cellrows.append(summary(c,pct,method,a,ms,ref,s,y))
        np.savez_compressed(path,**outputs);dump(meta,cellrows);rows.extend(cellrows)
        dump(RUN/'revision2-checks'/(path.stem+'.json'),dict(new_cell=True,baseline_bitwise=False,samples=64))
        if ci%10==0:print(f'screen {ci+1}/{len(cells)} {c["id"]}',flush=True)
    savecsv(RUN/'screen.csv',rows);dump(RUN/'cases.json',[c for c,_ in cells[::4]])
    print('screen completed',len(rows),flush=True)

def prefit():
    import yaml
    sys.path.insert(0,str(STUDIO/'wt-cl/jfmarr1/SST-Prototypes/Prototypes/JFM/python'))
    from jfm_prefit.cpp_adapter import prefit_characteristic
    projectpath=STUDIO/'wt-cl/jfmarr1/SST-Prototypes/Prototypes/JFM/JFM-projects/HZB-project.yaml.jfm.yaml'
    project=yaml.safe_load(projectpath.read_text(encoding='utf-8'));saved={x['name']:x for x in project['characteristics']}
    names=['I0','A','Rs','Rsh','alpha','Rsh2','I_ph'];rows=[];details=[];matched=[]
    conversion=8.6e-5/(1.380649e-23/1.602176634e-19)
    frozen={x['id'].removeprefix('matched_'):x for x in json.loads((RUN/'matched-cases.json').read_text())} if (RUN/'matched-cases.json').exists() else {}
    for c in fixtures()[:16]:
        record=saved[f'ivd_HZB25_T{c["T"]:g}_L0'];params=record['prefit']['parameters']
        old=np.array([params[k]['value'] if k in params else c['p'][j] for j,k in enumerate(names)])
        old[1]*=conversion
        begin=time.perf_counter();fresh=prefit_characteristic(c['v'],c['measured'],c['T'],record['prefit']['model'],'dark','A');prefit_ms=1000*(time.perf_counter()-begin)
        freshp=np.array([fresh['parameters'].get(k,{'value':c['p'][j]})['value'] for j,k in enumerate(names)])
        # The product requires a prefit; its only default is prefit, not a universal parameter vector.
        default=np.array([1e-10,1.5,0,1e15,2,1e15,0])
        sigma=np.abs(np.array(c['measured']))*.01
        startsby={'saved_prefit':old,'fresh_prefit':freshp,'fitted_anchor':np.array(c['p']),'default_control':default}
        results={}
        for label,p in startsby.items():
            padded=np.zeros(8);padded[:7]=p;padded[:c['n']]=np.clip(padded[:c['n']],c['lo'],c['hi'])
            nativecase={**c,'p':padded[:7].tolist()}
            a,wall=fit(nativecase,c['measured'],sigma,padded);results[label]=a
            d=diagnostic(c,a['p'][0],sigma,np.array(c['measured']))
            rows.append(dict(case=c['id'],start=label,iterations=int(a['iterations'][0]),status=int(a['status'][0]),chi=float(a['chi'][0]),wall_ms=wall,prefit_ms=prefit_ms if label=='fresh_prefit' else 0,**d))
        best=min(results.values(),key=lambda a:a['chi'][0]);mc=dict(c);mc['p']=frozen[c['id']]['p'] if c['id'] in frozen else best['p'][0,:7].tolist()
        # Restore irrelevant fixed fields: result stores free physical parameters only.
        for j in range(c['n'],7):mc['p'][j]=c['p'][j]
        for label,p in [('prefit_3pct',old),('fit_3pct',np.array(mc['p'])),('prefit_5pct',old),('fit_5pct',np.array(mc['p']))]:
            variant=dict(mc);variant['p']=p.tolist();variant['start']=p.tolist();y,s=noise(mc,512,1,12412);a,wall=fit(variant,y,s,starts(variant,512,733,5 if '5pct' in label else 3))
            rows.append(dict(case=c['id'],start=label,iterations=float(np.median(a['iterations'])),status=float(np.mean(a['status']==1)),chi=float(np.median(a['chi'])),wall_ms=wall,prefit_ms=0,**diagnostic(mc,np.median(a['p'],axis=0),s,y[0])))
        matched.append({**mc,'id':'matched_'+c['id'],'slice':'matched_HZB','objective':'signed_sigma','floor':1e-9})
        details.append(dict(case=c['id'],saved_prefit=old.tolist(),fresh_prefit=freshp.tolist(),fitted=mc['p'],fresh_warnings=fresh['warnings'],saved_equal_fit=bool(np.all(old[:c['n']]==np.array(c['p'])[:c['n']]))))
        print('prefit',c['id'],flush=True)
    savecsv(RUN/'prefit.csv',rows);dump(RUN/'prefit-details.json',details)
    if not frozen:dump(RUN/'matched-cases.json',matched)
    dump(RUN/'project-identity.json',dict(path=str(projectpath),sha256=hashlib.sha256(projectpath.read_bytes()).hexdigest(),historical_A_conversion=conversion))

def matched_screen():
    rows=[]
    for c in json.loads((RUN/'matched-cases.json').read_text()):
        for pct in (.5,1,3,5):
            dest=RUN/'screen'/f"{c['id']}_noise{pct}.npz";meta=dest.with_suffix('.json')
            if meta.exists():rows.extend(json.loads(meta.read_text()));continue
            y,s=noise(c,64,pct,912);p=starts(c,64);ref,wall=fit(c,y,s,p);outputs={'LM425':ref};cellrows=[]
            for method in range(15):
                a,ms=(ref,wall) if method==0 else fit(c,y,s,p,method)
                outputs[METHODS[method]]=a;cellrows.append(summary(c,pct,method,a,ms,ref,s,y))
            np.savez_compressed(dest,**outputs);dump(meta,cellrows);rows.extend(cellrows)
        print('matched',c['id'],flush=True)
    savecsv(RUN/'matched-screen.csv',rows)

def gate(cases=None,label='gate'):
    # Full gates on 19 owner fixtures, then the 16 exactly matched signed cells.
    cases=cases or fixtures()+json.loads((RUN/'matched-cases.json').read_text())
    rows=[];dest=RUN/'gate';dest.mkdir(exist_ok=True)
    for c in cases:
        for pct in (.5,1,3,5):
            path=dest/f"{c['id']}_noise{pct}.npz";meta=path.with_suffix('.json')
            if meta.exists():rows.extend(json.loads(meta.read_text()));continue
            y,s=noise(c,20000,pct,93124);p=starts(c,20000,713);ref,wall=fit(c,y,s,p)
            outputs={'LM425':ref};cellrows=[summary(c,pct,0,ref,wall,ref,s,y)]
            for method in (10,12):
                a,ms=fit(c,y,s,p,method);outputs[METHODS[method]]=a;cellrows.append(summary(c,pct,method,a,ms,ref,s,y))
            np.savez_compressed(path,**outputs);dump(meta,cellrows);rows.extend(cellrows)
        print('gate',c['id'],flush=True)
    savecsv(RUN/(label+'.csv'),rows)

def stress():
    cases=[c for c in grid() if c['slice']=='Rs_Rsh' and (c['p'][2],c['p'][3]) in ((1e-8,1e7),(1.,1e15))]
    assert len(cases)==6
    gate(cases,'stress-gate')

def sampling():
    cases=[fixtures()[-3],fixtures()[-1],fixtures()[13]]
    rows=[];dest=RUN/'sampling';dest.mkdir(exist_ok=True)
    for c in cases:
        y,s=noise(c,32768,1,411973);p=starts(c,len(y),8301,pct=0);ref,wall=fit(c,y,s,p,12)
        np.savez_compressed(dest/f'{c["id"]}_reference.npz',results=ref)
        for n in (256,1024,4096):
            for rep in range(16):
                for kind in ('iid','antithetic','sobol'):
                    y,s=noise(c,n,1,71301+rep*103,kind);p=starts(c,n,1001,pct=0);a,wall=fit(c,y,s,p,12)
                    np.savez_compressed(dest/f'{c["id"]}_{n}_{rep}_{kind}.npz',results=a)
                    for j in range(c['n']):
                        rp=ref['p'][:,j];ap=a['p'][:,j];rsd=np.std(rp,ddof=1)
                        rows.append(dict(case=c['id'],samples=n,rep=rep,kind=kind,param=NAMES[j],wall_ms=wall,converged=float(np.mean(a['status']==1)),reference_sigma=float(rsd),sigma=float(np.std(ap,ddof=1)),sigma_relative_error=float(np.std(ap,ddof=1)/rsd-1) if rsd else 0,mean_error_sigma=float((np.mean(ap)-np.mean(rp))/rsd) if rsd else 0,median_error_sigma=float((np.median(ap)-np.median(rp))/rsd) if rsd else 0,q05_error_sigma=float((np.quantile(ap,.05)-np.quantile(rp,.05))/rsd) if rsd else 0,q95_error_sigma=float((np.quantile(ap,.95)-np.quantile(rp,.95))/rsd) if rsd else 0))
            print('sampling',c['id'],n,flush=True)
    savecsv(RUN/'sampling.csv',rows)

def speed():
    from scipy.stats import mannwhitneyu
    cases=[fixtures()[-3],fixtures()[-1],fixtures()[0],fixtures()[13],fixtures()[15]]
    rows=[]
    for c in cases:
        y,s=noise(c,5000,1,55127);p=starts(c,len(y));fit(c,y[:8],s,p[:8])
        for series in ('run','aa'):
            for rep in range(5):
                for method in ((0,10,12) if rep%2==0 else (12,10,0)):
                    a,wall=fit(c,y,s,p,method)
                    rows.append(dict(case=c['id'],series=series,rep=rep,method=METHODS[method],wall_ms=wall,converged=float(np.mean(a['status']==1)),p50=float(np.median(a['iterations'])),p95=float(np.quantile(a['iterations'],.95))))
        print('speed',c['id'],flush=True)
    savecsv(RUN/'speed.csv',rows)

def revise(partition=0,partitions=1):
    records=[];dest=RUN/'revision2-checks';dest.mkdir(exist_ok=True)
    lookup={c['id']:c for c in grid()+fixtures()+json.loads((RUN/'matched-cases.json').read_text())}
    for i,path in enumerate(sorted((RUN/'screen').glob('*.npz'))):
        if i%partitions!=partition:continue
        name,pct=path.stem.rsplit('_noise',1);c=lookup[name];pct=float(pct);done=dest/(path.stem+'.json')
        if done.exists():continue
        data=dict(np.load(path));meta=path.with_suffix('.json');rows=json.loads(meta.read_text());ref=data['LM425'];y,s=noise(c,len(ref),pct,912);p=starts(c,len(ref))
        fresh,_=fit(c,y,s,p)
        assert all(fresh[k].tobytes()==ref[k].tobytes() for k in ('p','chi','gradient','change','step','iterations','status')),('revision baseline drift',name,pct)
        for method in (5,6,9,13):
            if method==13 and c['objective']!='signed_sigma':continue
            data.pop('subspace_boundary33',None)
            a,ms=fit(c,y,s,p,method);data[METHODS[method]]=a
            rows=[r for r in rows if r['method'] not in (METHODS[method],'subspace_boundary33' if method==9 else '')]
            rows.append(summary(c,pct,method,a,ms,ref,s,y))
        np.savez_compressed(path,**data);dump(meta,rows);dump(done,dict(baseline_bitwise=True,samples=len(ref),methods=[5,6,9,13] if c['objective']=='signed_sigma' else [5,6,9]))
        if i%20==0:print('revision2',i+1,flush=True)
    for label,matched in [('screen.csv',False),('matched-screen.csv',True)]:
        rows=[r for path in (RUN/'screen').glob('*.json') if path.name.startswith('matched_')==matched for r in json.loads(path.read_text())];savecsv(RUN/label,rows)

def real():
    details={x['case']:x for x in json.loads((RUN/'prefit-details.json').read_text())};rows=[]
    for c in fixtures()[:16]:
        c['p']=details[c['id']]['saved_prefit'];p=starts(c,1,pct=0);sigma=np.abs(c['measured'])*.01
        ref,_=fit(c,c['measured'],sigma,p)
        for method in range(15):
            if method==13:continue
            a,wall=fit(c,c['measured'],sigma,p,method);r=a[0]
            rows.append(dict(case=c['id'],model=c['n'],method=METHODS[method],iterations=int(r['iterations']),status=int(r['status']),wall_ms=wall,chi=float(r['chi']),chi_relative_increase=float((r['chi']-ref['chi'][0])/ref['chi'][0]),gradient=float(r['gradient']),parameters=r['p'][:c['n']].tolist()))
    dump(RUN/'real-fits.json',rows)
    for row in rows:row.pop('parameters')
    savecsv(RUN/'real-fits.csv',rows)

def spot():
    lookup={x['id']:x for x in grid()+fixtures()+json.loads((RUN/'matched-cases.json').read_text())};rows=[];dest=RUN/'spot30k';dest.mkdir(exist_ok=True)
    for name,pct in [('matched_HZB_T306_6p',5),('truth_7p',5),('truth_7p_Rs_Rsh_1_1e+15',5),('HZB_T330_4p',1)]:
        c=lookup[name];y,s=noise(c,30000,pct,82731);p=starts(c,30000,82023);ref,ms=fit(c,y,s,p);outputs={'LM425':ref}
        for method in (0,12,14):
            a,wall=(ref,ms) if method==0 else fit(c,y,s,p,method);outputs[METHODS[method]]=a;rows.append(summary(c,pct,method,a,wall,ref,s,y))
        np.savez_compressed(dest/f'{name}_noise{pct}.npz',**outputs);print('spot',name,flush=True)
    dump(RUN/'spot30k.json',rows);savecsv(RUN/'spot30k.csv',rows)

if __name__=='__main__':
    RUN.mkdir(exist_ok=True,parents=True)
    args=[int(x) for x in sys.argv[2:]]
    {'check':check,'screen':screen,'prefit':prefit,'matched':matched_screen,'gate':gate,'stress':stress,'sampling':sampling,'speed':speed,'revise':revise,'real':real,'spot':spot}[sys.argv[1]](*args)
