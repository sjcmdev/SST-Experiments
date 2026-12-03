"""Audit complete replica IDs, shared closure gate and separate provisional physical gate."""
import os
os.environ.update(OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',MKL_NUM_THREADS='1')
import sys
sys.dont_write_bytecode=True
import json
from pathlib import Path
from collections import Counter
import numpy as np
from scipy import stats
import closure_gate as gate
import high_power as hp

RUN=hp.RUN


def collect(folder):
    groups={}
    for path in sorted(folder.glob('*__*.json')):
        r=json.loads(path.read_text())
        if 'records' not in r:continue
        rows,errors,ids,seconds=groups.setdefault(r['cell'],([],[],set(),[]))
        error_ids={e['replica'] for e in r['errors']}
        assert len(error_ids)==len(r['errors'])
        good=[]
        if r['records']:
            with np.load(path.with_suffix('.npz')) as data:
                arrays={k:data[k] for k in data.files}
            assert len(arrays['replica'])==r['records']
            good=[{k:v[i] for k,v in arrays.items()} for i in range(len(arrays['replica']))]
        success_ids={int(x['replica']) for x in good}
        assert len(success_ids)==len(good) and not success_ids&error_ids
        assert success_ids|error_ids==set(range(r['first'],r['last']))
        assert not ids&(success_ids|error_ids),'duplicate measurement IDs'
        rows.extend(good);errors.extend(r['errors']);ids.update(success_ids|error_ids);seconds.append(r['seconds'])
    result={}
    for cell,(rows,errors,ids,seconds) in groups.items():
        assert ids==set(range(max(ids)+1)),'non-prefix measurement IDs'
        rows.sort(key=lambda r:r['replica'])
        data={k:np.asarray([r[k] for r in rows]) for k in rows[0]} if rows else {}
        result[cell]=(data,errors,len(ids),sum(seconds))
    return result


def physical(row,data,c,j):
    label='UNDETERMINED';value=low=high=limit=np.nan;units=''
    if not data or len(data['p'])<3:return dict(physical_status=label,physical_bias=value,physical_ci_lo=low,physical_ci_hi=high,physical_tolerance=limit,physical_units=units)
    x=data['p'][:,j];truth=c['p'][j]
    undetermined=(row['rank_ratio']<=1e-8 or row['bound']>.01 or row['point_bound']>.01 or abs(row['skew'])>1 or row['flat']>.01)
    if j==0 and truth>0 and np.all(x>0):
        delta=np.log10(x)-np.log10(truth);limit=.05;units='decade'
    elif j==1:delta=x-truth;limit=.02;units='dimensionless'
    elif j==2 and truth<=1e-7:
        ideal,_=gate.model(c);delta=(x-truth)*max(abs(ideal));limit=.01*c['p'][1]*1.380649e-23*c['T']/1.602176634e-19;units='V (max |I| times delta Rs)'
    elif j==4:delta=x-truth;limit=.05;units='dimensionless at Uref=1 V'
    elif j==5 and truth>0 and np.all(x>0):delta=truth/x-1;limit=.05;units='relative G2 at Uref=1 V'
    elif truth!=0:delta=x/truth-1;limit=.01 if j==6 else .05;units='relative'
    else:return dict(physical_status=label,physical_bias=value,physical_ci_lo=low,physical_ci_hi=high,physical_tolerance=limit,physical_units=units)
    value=float(np.mean(delta));half=float(stats.t.ppf(.995,len(x)-1)*np.std(delta,ddof=1)/np.sqrt(len(x)));low=value-half;high=value+half
    if not undetermined and row['errors']==0:
        label='WORKING_PASS' if low>=-limit and high<=limit else 'WORKING_FAIL' if low>limit or high<-limit else 'UNDETERMINED'
    return dict(physical_status=label,physical_bias=value,physical_ci_lo=low,physical_ci_hi=high,physical_tolerance=limit,physical_units=units)


def analyze(folder,label,confirmation=False):
    groups=collect(folder);sources={k:folder.name for k in groups};rows=[];cells=[]
    extras=[RUN/x for x in ('confirmation','regular4p','regular4p-highpower')] if label=='cpu' else [RUN/x/label for x in ('gpu-confirmation','gpu-confirmation-final')] if label in ('fp64','persistent','handoff','fp32','fp32_warp') else []
    if extras:
        for extra in extras:
            for cell,new in collect(extra).items():
                if cell in groups:
                    old=groups[cell];a,b=old[0],new[0]
                    common,ia,ib=np.intersect1d(a.get('replica',[]),b.get('replica',[]),return_indices=True)
                    for key in a.keys()&b.keys():
                        assert np.array_equal(a[key][ia],b[key][ib],equal_nan=True),(cell,key,'overlapping IDs must match')
                    overlap=min(old[2],new[2])
                    assert {e['replica'] for e in old[1] if e['replica']<overlap}=={e['replica'] for e in new[1] if e['replica']<overlap}
                if cell not in groups or new[2]>groups[cell][2]:groups[cell]=new;sources[cell]=str(extra.relative_to(RUN))
    cs=gate.cases()[:3] if confirmation else gate.cases()
    for c in cs:
      for pct in ((1.,) if confirmation else (.5,1.,3.,5.)):
       for variant in (('floor',) if confirmation else ('relative','floor')):
        cell=f"{c['id']}_noise{pct:g}_{variant}"
        data,errors,attempted,seconds=groups.get(cell,({},[],0,0))
        available=attempted
        regular4p=c['n']==4 and not any(x in c['id'] for x in ('tiny_Rs','huge_Rsh'))
        selected=regular4p or (c['id'] in ('truth_4p','truth_6p','truth_7p') and pct==1 and variant=='floor')
        gpu_control=label in ('fp64','persistent','handoff','fp32','fp32_warp') and c['id']=='truth_4p' and pct==1 and variant=='floor'
        endpoint=8192 if confirmation or label=='cpu' and selected or gpu_control else 64
        if attempted>=endpoint:
            data={k:v[data['replica']<endpoint] for k,v in data.items()} if data else {}
            errors=[e for e in errors if e['replica']<endpoint];attempted=endpoint
        if data and len(data['p'])>=3:
            rr=gate.metrics(data,c,pct,variant,128,8192,len(errors))
            for j,r in enumerate(rr):r.update(physical(r,data,c,j))
        else:
            ci=stats.binomtest(0,attempted).proportion_ci(.99) if attempted else None
            rr=[dict(cell=cell,parameter=parameter,K=len(data.get('p',[])),attempted=attempted,N=128,errors=len(errors),status='FAIL' if errors else 'UNDETERMINED',coverage68=0 if attempted else np.nan,coverage95=0 if attempted else np.nan,coverage68_ci_lo=ci.low if ci else np.nan,coverage68_ci_hi=ci.high if ci else np.nan,coverage95_ci_lo=ci.low if ci else np.nan,coverage95_ci_hi=ci.high if ci else np.nan,physical_status='UNDETERMINED') for parameter in gate.NAMES[:c['n']]]
        for r in rr:
            if attempted<endpoint:r['status']='UNDETERMINED';r['physical_status']='UNDETERMINED'
            r.update(path=label,case=c['id'],noise_pct=pct,variant=variant,requested_K=8192,fixed_endpoint_K=endpoint,available_attempted=available,worker_seconds=seconds,evidence_folder=sources.get(cell,folder.name))
        rows.extend(rr)
        states={r['status'] for r in rr};status='FAIL' if 'FAIL' in states else 'UNDETERMINED' if 'UNDETERMINED' in states else 'PASS'
        cells.append(dict(path=label,cell=cell,attempted=attempted,K=len(data.get('p',[])),errors=len(errors),status=status,worker_seconds=seconds))
    assert len(cells)==(3 if confirmation else 200)
    fields=list(dict.fromkeys(k for r in rows for k in r))
    gate.savecsv(RUN/(label+'-metrics.csv'),[{k:r.get(k,np.nan) for k in fields} for r in rows])
    gate.savecsv(RUN/(label+'-cells.csv'),cells)
    gate.write_json(RUN/(label+'-summary.json'),dict(cells=dict(Counter(r['status'] for r in cells)),parameters=dict(Counter(r['status'] for r in rows)),physical=dict(Counter(r['physical_status'] for r in rows)),attempted=sum(r['attempted'] for r in cells),K_min=min(r['attempted'] for r in cells),K_max=max(r['attempted'] for r in cells),high_power_cells=sum(r['attempted']>=8192 for r in cells)))
    return rows,cells,groups


def paired_coverage(a,b,q):
    d=a.astype(int)-b.astype(int);n=len(d)
    plus=stats.binomtest(int((d==1).sum()),n).proportion_ci(.995)
    minus=stats.binomtest(int((d==-1).sum()),n).proportion_ci(.995)
    return float(d.mean()),float(plus.low-minus.high),float(plus.high-minus.low)


def compare(reference,candidate,label):
    rows=[]
    cs={c['id']:c for c in gate.cases()}
    for cell,(b,errors,attempted,_) in candidate.items():
        if cell not in reference:continue
        a,ref_errors,ref_attempted,_=reference[cell]
        c=cs[cell.split('_noise')[0]]
        paired=min(attempted,ref_attempted)
        if not paired:continue
        common,ia,ib=np.intersect1d(a.get('replica',[]),b.get('replica',[]),return_indices=True)
        keep=common<paired;ia=ia[keep];ib=ib[keep];n=int(keep.sum())
        aa=a['p'][ia] if a else np.empty((0,c['n']));bb=b['p'][ib] if b else np.empty((0,c['n']))
        sa=a['sd'][ia] if a else np.empty((0,c['n']));sb=b['sd'][ib] if b else np.empty((0,c['n']))
        for j in range(c['n']):
            truth=c['p'][j];scatter=aa[:,j].std(ddof=1) if n>=3 else np.nan
            bias=half=np.nan;checks=[(-np.inf,np.inf,-.1,.1)]
            if scatter>0:
                delta=(bb[:,j]-aa[:,j])/scatter
                half=float(stats.t.ppf(.995,n-1)*delta.std(ddof=1)/np.sqrt(n));bias=float(delta.mean())
                checks[0]=(bias-half,bias+half,-.1,.1)
            vals={}
            for name,q in [('coverage68',1.),('coverage95',stats.norm.ppf(.975))]:
                # Missing point/interval is noncoverage in the entire paired prefix.
                x=np.zeros(paired,dtype=bool);y=np.zeros(paired,dtype=bool)
                for d,hits in ((b,x),(a,y)):
                    if d:
                        ids=d['replica']<paired
                        hits[d['replica'][ids].astype(int)]=np.abs(d['p'][ids,j]-truth)<=q*d['sd'][ids,j]
                value,low,high=paired_coverage(x,y,q);vals.update({name+'_delta':value,name+'_ci_lo':low,name+'_ci_hi':high});checks.append((low,high,-.02,.02))
            # Paired influence-function delta SE includes the observed fourth moments.
            if n<3 or not scatter>0 or (sa[:,j]<=0).any() or (sb[:,j]<=0).any():
                width=sigma=np.nan;checks.append((-np.inf,np.inf,-.05,.05))
            else:
                ua=(aa[:,j]-truth)/sa[:,j];ub=(bb[:,j]-truth)/sb[:,j]
                wa=ua.std(ddof=1);wb=ub.std(ddof=1)
                if wa>0 and wb>0:
                    influence=((ub-ub.mean())**2-wb**2)/(2*wb)-((ua-ua.mean())**2-wa**2)/(2*wa)
                    width=float((wb-wa)/np.sqrt(127/125));h=float(stats.norm.ppf(.995)*influence.std(ddof=1)/np.sqrt(n)/np.sqrt(127/125))
                    vals.update(width_delta=width,width_ci_lo=width-h,width_ci_hi=width+h);checks.append((width-h,width+h,-.05,.05))
                else:checks.append((-np.inf,np.inf,-.05,.05))
                ra=np.sqrt(np.mean(sa[:,j]**2));rb=np.sqrt(np.mean(sb[:,j]**2))
                sigma=float(rb/ra-1)
                influence=(sb[:,j]**2-rb**2)/(2*rb*ra)-rb*(sa[:,j]**2-ra**2)/(2*ra**3)
                h=float(stats.norm.ppf(.995)*influence.std(ddof=1)/np.sqrt(n))
                vals.update(sigma_rms_relative_delta=sigma,sigma_ci_lo=sigma-h,sigma_ci_hi=sigma+h);checks.append((sigma-h,sigma+h,-.05,.05))
            fail=any(hi<lo_t or lo>hi_t for lo,hi,lo_t,hi_t in checks)
            equivalent=all(lo>=lo_t and hi<=hi_t for lo,hi,lo_t,hi_t in checks)
            regular=n>=3 and scatter>0 and all(np.mean(d['flat'][ids])<=.01 and np.median(d['rank'][ids])>1e-8 and np.mean(d['bound'][ids,j])<=.01 and np.mean((d['p'][ids,j]<=c['lo'][j])|(d['p'][ids,j]>=c['hi'][j]))<=.01 and abs(stats.skew(d['p'][ids,j]))<=1 for d,ids in ((a,ia),(b,ib)))
            if not regular:
                # As in the closure gate, only binomial coverage can reject flat/tail cases.
                fail=any(hi<lo_t or lo>hi_t for lo,hi,lo_t,hi_t in checks[1:3])
                equivalent=False
            complete=n==paired
            status='DIFFERENT' if fail else 'EQUIVALENT' if equivalent and complete else 'UNDETERMINED'
            rows.append(dict(path=label,cell=cell,parameter=gate.NAMES[j],paired_K=n,coverage_paired_K=paired,reference_attempted=ref_attempted,candidate_attempted=attempted,bias_delta_sigma=bias,bias_ci_lo=bias-half,bias_ci_hi=bias+half,regular=regular,vs_cpu=status,**vals))
    fields=list(dict.fromkeys(k for r in rows for k in r))
    gate.savecsv(RUN/(label+'-vs-cpu.csv'),[{k:r.get(k,np.nan) for k in fields} for r in rows])
    return rows


def main():
    cpu=analyze(RUN/'cpu','cpu')
    if (RUN/'confirmation').exists():analyze(RUN/'confirmation','confirmation',True)
    for name in ('fp64','persistent','fp32','fp32_warp','handoff'):
        folder=RUN/'gpu'/name
        if folder.exists():
            result=analyze(folder,name);compare(cpu[2],result[2],name)
        folder=RUN/('gpu-confirmation-final' if (RUN/'gpu-confirmation-final').exists() else 'gpu-confirmation')/name
        if folder.exists():
            result=analyze(folder,'confirmation-'+name,True)
            compare(collect(RUN/'confirmation'),result[2],'confirmation-'+name)
    print('PASS: disjoint complete prefix IDs, shared metrics and separate physical verdicts')


def check():
    folder=RUN/'contract-collect';folder.mkdir(exist_ok=True)
    stem=folder/'cell__00000_00003'
    records=[dict(replica=i,p=np.array([i,2*i])) for i in (0,2)]
    gate.save_npz(stem.with_suffix('.npz'),records)
    errors=[dict(replica=1,error='test pipeline failure')]
    gate.write_json(stem.with_suffix('.json'),dict(cell='cell',first=0,last=3,records=2,errors=errors,seconds=1.5))
    data,lost,attempted,seconds=collect(folder)['cell']
    assert data['replica'].tolist()==[0,2] and data['p'].tolist()==[[0,0],[2,4]]
    assert lost==errors and attempted==3 and seconds==1.5
    c=gate.cases()[0]
    data=dict(p=np.tile(c['p'][:4],(32,1)))
    row=dict(rank_ratio=1.,bound=0.,point_bound=0.,skew=0.,flat=0.,errors=0)
    assert physical(row,data,c,1)['physical_status']=='WORKING_PASS'
    data['p'][:,1]+=.1
    assert physical(row,data,c,1)['physical_status']=='WORKING_FAIL'
    assert physical({**row,'point_bound':.1},data,c,1)['physical_status']=='UNDETERMINED'
    x=np.ones(128,dtype=bool)
    _,lo,hi=paired_coverage(x,x,1)
    assert lo<-.02 and hi>.02,'small exact pairs cannot certify two-pp equivalence'
    x=np.ones(8192,dtype=bool)
    _,lo,hi=paired_coverage(x,x,1)
    assert -.02<lo<=0<=hi<.02
    delta,lo,hi=paired_coverage(x,~x,1)
    assert delta==1 and lo>.99 and hi==1
    n=8192;rng=np.random.default_rng(16);truth=np.array(c['p'][:4]);sd=truth*.01
    data=dict(replica=np.arange(n),p=truth+rng.normal(size=(n,4))*sd,sd=np.broadcast_to(sd,(n,4)),flat=np.zeros(n),rank=np.ones(n),bound=np.zeros((n,4)))
    cell=c['id']+'_noise1_floor';groups={cell:(data,[],n,0)}
    rows=compare(groups,groups,'contract-exact')
    assert len(rows)==4 and all(r['vs_cpu']=='EQUIVALENT' for r in rows)
    small={k:v[:128] for k,v in data.items()};groups_small={cell:(small,[],128,0)}
    assert all(r['vs_cpu']=='UNDETERMINED' for r in compare(groups_small,groups_small,'contract-small'))
    bad={**data,'sd':data['sd']*.1}
    assert all(r['vs_cpu']=='DIFFERENT' for r in compare(groups,{cell:(bad,[],n,0)},'contract-bad'))
    flat={**data,'rank':np.zeros(n)};groups_flat={cell:(flat,[],n,0)}
    assert all(r['vs_cpu']=='UNDETERMINED' for r in compare(groups_flat,groups_flat,'contract-flat'))
    lost={cell:({},[dict(replica=i,error='lost pipeline') for i in range(n)],n,0)}
    dropped=compare(groups,lost,'contract-lost')
    assert len(dropped)==4 and all(r['coverage_paired_K']==n and r['paired_K']==0 and r['vs_cpu']=='DIFFERENT' for r in dropped)
    print('PASS: physical bias gate, bound veto and conservative paired coverage intervals')


if __name__=='__main__':
    if len(sys.argv)>1 and sys.argv[1]=='check':check()
    else:main()
