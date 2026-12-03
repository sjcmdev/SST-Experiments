"""Frozen-input MC experiments; CPU numeric campaigns run outside build-lock."""
import os
os.environ.update(OPENBLAS_NUM_THREADS='1', OMP_NUM_THREADS='1', PYTHONDONTWRITEBYTECODE='1')
import sys
sys.dont_write_bytecode = True
from pathlib import Path
import ctypes as C
import csv
import hashlib
import importlib.util
import json
import subprocess
import time
import zipfile
import numpy as np
from scipy.special import ndtri
from scipy.stats import qmc, ks_2samp, binomtest

HERE = Path(__file__).resolve().parent
STUDIO = HERE.parents[2]
RUN = STUDIO/'tools/agents/runs/mcopt1'
OLD = STUDIO/'tools/agents/runs/lmtune1'
DT = np.dtype([('p','<f8',(8,)),('chi','<f8'),('gradient','<f8'),('change','<f8'),('step','<f8'),('iterations','<i4'),('status','<i4'),('lm_status','<i4'),('fallback','<i4'),('flat','<i4'),('_pad','<i4')])
PTR = C.POINTER(C.c_double)
class Input(C.Structure):
    _fields_ = [(k,C.c_int) for k in ('model','n','m','samples','signed_sigma','limit')]+[('T',C.c_double),('seed',C.c_uint64)]+[(k,PTR) for k in ('nominal','lower','upper','v','y','sigma','starts')]+[('cpu_ids',C.POINTER(C.c_int))]
class Timing(C.Structure):
    _fields_ = [('wall_ms',C.c_double),('handed',C.c_int),('avx2',C.c_int)]
class ProcessMemory(C.Structure):
    _fields_=[('cb',C.c_ulong),('faults',C.c_ulong)]+[(k,C.c_size_t) for k in ('peak_ws','ws','peak_paged','paged','peak_nonpaged','nonpaged','pagefile','peak_pagefile','private')]
def peak_memory_mb():
    counters=ProcessMemory();counters.cb=C.sizeof(counters)
    C.windll.kernel32.GetCurrentProcess.restype=C.c_void_p
    call=C.windll.psapi.GetProcessMemoryInfo;call.argtypes=[C.c_void_p,C.POINTER(ProcessMemory),C.c_ulong]
    return counters.peak_ws/2**20 if call(C.windll.kernel32.GetCurrentProcess(),C.byref(counters),counters.cb) else None
LIB = None
LIB_SHA = None
def library():
    global LIB,LIB_SHA
    if LIB is None:
        LIB = C.CDLL(str(HERE/'build/Release/mcopt.dll'))
        LIB_SHA=hashlib.sha256((HERE/'build/Release/mcopt.dll').read_bytes()).hexdigest()
        assert os.environ.get('JFM_CPU_SCALAR')!='1','This experiment requires production AVX2 dispatch'
        assert LIB.process_qos()==0,'Disable this process EcoQoS using the same API as Core JobPowerGuard'
        LIB.cpu_batch.argtypes = [C.POINTER(Input),C.c_int,C.c_void_p,C.POINTER(Timing)]
        LIB.oracle_batch.argtypes = LIB.cpu_batch.argtypes
        LIB.make_starts.argtypes = [C.POINTER(Input),PTR]
        LIB.gpu_batch.argtypes = [C.POINTER(Input),C.c_int,C.c_int,C.c_int,C.c_void_p,C.POINTER(Timing)]
        LIB.evaluate.argtypes = [C.c_int,C.c_int,PTR,C.c_double,PTR,PTR,PTR]
        LIB.scramble.argtypes = [C.c_int,C.c_int,C.c_uint64,PTR,PTR,C.c_int]
        LIB.gaussian.argtypes = [C.c_int,C.c_int,C.c_uint64,PTR]
    return LIB
def array(x): return np.ascontiguousarray(x,dtype=np.float64)
def pointer(x): return x.ctypes.data_as(PTR)

def result_prefix(path,count):
    # Stream only the replay rows to keep full-corpus CTest within a short lock slot.
    with zipfile.ZipFile(path) as archive,archive.open('out.npy') as source:
        assert np.lib.format.read_magic(source)==(1,0),'Unexpected result cache version'
        shape,fortran,dtype=np.lib.format.read_array_header_1_0(source)
        assert len(shape)==1 and not fortran and dtype==DT and count>=0,'Unexpected result cache layout'
        needed=min(count,shape[0]);out=np.frombuffer(source.read(needed*DT.itemsize),dtype=DT).copy()
        assert len(out)==needed,'Truncated result prefix'
        return out
def dump(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
def savecsv(path,rows):
    if not rows:return
    with path.open('w',newline='',encoding='utf-8-sig') as f:
        w=csv.DictWriter(f,fieldnames=list(dict.fromkeys(k for r in rows for k in r)));w.writeheader();w.writerows(rows)
def module(path):
    spec=importlib.util.spec_from_file_location('reuse_'+path.stem,str(path));m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
def cases():
    old=module(HERE/'../lmtune/campaign.py')
    anchors={x['id'].removeprefix('matched_'):x for x in json.loads((OLD/'matched-cases.json').read_text())}
    prefit={x['case']:x['saved_prefit'] for x in json.loads((OLD/'prefit-details.json').read_text())}
    values=old.fixtures()
    for c in values[:16]:
        c['p']=anchors[c['id']]['p'];c['start']=prefit[c['id']]
    for c in values[16:]:c['start']=c['p'][:]
    req=json.loads((HERE/'../cases/HZB_T247_7p.json.resolved.json').read_text())['request']
    values.append(dict(id='stress_T247_7p',model=9,n=7,T=req['T_K'],p=req['fixed_values'],start=req['fixed_values'],v=req['voltages_V'],lo=req['min_bounds'],hi=req['max_bounds'],objective='signed_sigma',floor=1e-9))
    for base in values[16:19]:
        for label,j,x in [('tiny_Rs',2,1e-8),('huge_Rsh',3,1e15)]:
            c={**base,'id':base['id']+'_'+label,'p':base['p'][:],'start':base['p'][:]};c['p'][j]=x;c['start'][j]=x;values.append(c)
    assert len(values)==26
    assert all(c['n']==(4 if c['T'] in (321.,330.) else 6) for c in values[:16])
    return values
def model(c,p=None):
    p=array(c['p'] if p is None else p);v=array(c['v']);y=np.zeros(len(v));J=np.zeros((len(v),7))
    assert library().evaluate(c['model'],len(v),pointer(p),c['T'],pointer(v),pointer(y),pointer(J))==0
    return y,J[:,:c['n']]
def starts(c,n,seed):
    p=np.zeros((n,8));nominal=array(c['p']);nominal[:c['n']]=np.clip(c['start'][:c['n']],c['lo'],c['hi']);lo=array(c['lo']);hi=array(c['hi'])
    inp=Input(c['model'],c['n'],len(c['v']),n,int(c['objective']=='signed_sigma'),c.get('limit',1500),c['T'],seed,pointer(nominal),pointer(lo),pointer(hi),None,None,None,None,None)
    assert library().make_starts(C.byref(inp),pointer(p))==0
    return p,seed
def convergence(out):return float(np.mean((out['status']==1)&(out['flat']==0)))
def mix(x):
    with np.errstate(over='ignore'):
        x=x+np.uint64(0x9E3779B97F4A7C15);x=(x^(x>>np.uint64(30)))*np.uint64(0xBF58476D1CE4E5B9)
        x=(x^(x>>np.uint64(27)))*np.uint64(0x94D049BB133111EB);return x^(x>>np.uint64(31))

def stream_seed(domain,cell,rep=0):
    assert 0<=domain<65536 and 0<=cell<65536 and 0<=rep<65536
    return int(mix(np.uint64((domain<<32)|(cell<<16)|rep)))&((1<<48)-1)

def iid_noise(n,d,seed):
    # Separate generator domain: production normal() shares uniforms with starts and adjacent samples.
    return np.random.default_rng([seed,0x4D434E4F495345]).standard_normal((n,d))
def owen(n,d,seed,threads=24,python=False):
    """52 binary levels; independent seed/dimension/prefix keyed swaps at every node.

    The finite PRNG tree approximates independent Owen permutations, as all seeded
    implementations do; use the midpoint of the final 52-bit stratum.
    """
    assert n>0 and n&(n-1)==0 and 0<d<=21201 and 0<=seed<2**48
    # Disjoint 16-bit dimension domains prevent key reuse across independent scrambles.
    stream_seed=seed<<16
    raw=array(qmc.Sobol(d,scramble=False,bits=52).random_base2(n.bit_length()-1))
    if not python:
        out=np.empty_like(raw);assert library().scramble(n,d,stream_seed,pointer(raw),pointer(out),threads)==0;return out
    raw=(raw*2.**52).astype(np.uint64)
    out=np.zeros_like(raw);prefix=np.zeros_like(raw)
    key=mix(np.arange(d,dtype=np.uint64)+np.uint64(stream_seed))
    for level in range(52):
        bit=(raw>>np.uint64(51-level))&np.uint64(1)
        flip=mix(prefix^key^np.uint64((level+1)*0x100000001B3))&np.uint64(1)
        out=(out<<np.uint64(1))|(bit^flip);prefix=(prefix<<np.uint64(1))|bit
    # Midpoints stay strictly within (0,1), even at the last binary64 stratum.
    return (out.astype(np.float64)+.5)*2.**-52
def draws(c,n,pct,seed,kind='iid',order='natural'):
    ideal,J=model(c);sigma=np.abs(ideal)*pct/100+c.get('floor',0)
    if kind=='production_rng':
        z=np.empty((n,len(ideal)));assert library().gaussian(n,len(ideal),seed,pointer(z))==0
    elif kind=='iid':z=iid_noise(n,len(ideal),seed)
    else:
        dim=len(ideal) if order!='padded' else 1<<(len(ideal)-1).bit_length()
        u=owen(n,dim,seed)[:,:len(ideal)];z=ndtri(u)
        if order=='leading':
            leverage=np.sum((J*np.maximum(np.abs(np.array(c['p'][:c['n']])),1e-30)/sigma[:,None])**2,axis=1)
            ranking=np.argsort(-leverage,kind='stable');mapped=np.empty_like(z);mapped[:,ranking]=z;z=mapped
        elif order=='tangent':
            # Orthogonal Gaussian rotation, analogous to bridge ordering: no noise covariance change.
            U,_,_=np.linalg.svd(J*np.maximum(np.abs(np.array(c['p'][:c['n']])),1e-30)/sigma[:,None],full_matrices=True)
            z=z@U.T
    assert np.isfinite(z).all() and np.all(sigma>0)
    return array(ideal+z*sigma),sigma,z
def fit(c,y,sigma,p,threads=24,mode=0,budget=32,chunk=4096,cpu_ids=None):
    begin=time.perf_counter()
    y=array(y);n=len(y);sigma=array(sigma);p,seed=p;p=array(p)
    assert sigma.shape==(y.shape[1],)
    nominal=array(c['p']);nominal[:c['n']]=np.clip(c['start'][:c['n']],c['lo'],c['hi'])
    arrays=[nominal,array(c['lo']),array(c['hi']),array(c['v']),y,sigma,p]
    ids=np.ascontiguousarray(np.zeros(n) if cpu_ids is None else cpu_ids,dtype=np.int32)
    inp=Input(c['model'],c['n'],y.shape[1],n,int(c['objective']=='signed_sigma'),c.get('limit',1500),c['T'],seed,*[pointer(a) for a in arrays],ids.ctypes.data_as(C.POINTER(C.c_int)))
    out=np.zeros(n,dtype=DT);t=Timing()
    code=(library().oracle_batch if mode==-1 else library().cpu_batch)(C.byref(inp),threads,out.ctypes.data,C.byref(t)) if mode<=0 else library().gpu_batch(C.byref(inp),mode,budget,chunk,out.ctypes.data,C.byref(t))
    wall=(time.perf_counter()-begin)*1000
    if code:raise RuntimeError(('native',code,c['id'],mode))
    return out,dict(wall_ms=wall,native_ms=t.wall_ms,handed=t.handed,avx2=bool(t.avx2),converged=convergence(out),stationary=float(np.mean(out['status']==1)),flat_fraction=float(np.mean(out['flat']!=0)),fallback_fraction=float(np.mean(out['fallback']!=0)),iterations=float(np.mean(out['iterations'])),process_peak_working_set_MiB=peak_memory_mb(),binary_sha256=LIB_SHA)
def stats(out,n):
    p=out['p'][:,:n];finite=np.isfinite(p).all(axis=1)&np.isfinite(out['chi'])
    if not finite.all():raise RuntimeError(('nonfinite population',len(out)-finite.sum()))
    std=p.std(axis=0,ddof=1)
    corr=np.corrcoef(p,rowvar=False)
    # A degenerate parameter has no defined correlation; preserve that limitation.
    return dict(mean=p.mean(axis=0),median=np.median(p,axis=0),sigma=std,q5=np.quantile(p,.05,axis=0),q95=np.quantile(p,.95,axis=0),correlation=corr[np.triu_indices(n,1)])
def check(gpu=True):
    assert DT.itemsize==120 and C.sizeof(Timing)==16 and C.sizeof(Input)==104
    t=Timing();assert library().cpu_batch(None,24,None,C.byref(t))==1
    assert library().gpu_batch(None,1,32,4096,None,C.byref(t))==1
    u=owen(1024,84,31);assert np.array_equal(u,owen(1024,84,31));assert not np.array_equal(u,owen(1024,84,32))
    assert np.all((u>0)&(u<1))
    for j in (0,1,7,83):assert np.array_equal(np.sort((u[:,j]*1024).astype(int)),np.arange(1024))
    assert np.array_equal(u[:512],owen(512,84,31))
    assert np.array_equal(u,owen(1024,84,31,threads=1))
    assert np.array_equal(u,owen(1024,84,31,python=True))
    domains=np.array([(seed<<16)+j for seed in range(31,47) for j in range(84)],dtype=np.uint64)
    assert len(np.unique(mix(domains)))==16*84,'Independent scramble/dimension key domains'
    seeds=[stream_seed(tag,cell,rep) for tag in range(1,11) for cell in range(104) for rep in range(16)]
    assert len(set(seeds))==len(seeds),'Independent replicate root seeds'
    inv=pow(0xD1B54A32D192ED03,-1,1<<64)
    for tag in (2,3,7):
        for cell in range(104):
            roots=[stream_seed(tag,cell,r) for r in range(16)]
            for i,a in enumerate(roots):
                for b in roots[:i]:
                    for offset in range(-7,8):
                        delta=((a-b+offset)*inv)&((1<<64)-1)
                        assert 262144<delta<(1<<64)-262144,'Overlapping start streams'
    assert np.array_equal(iid_noise(129,84,31),iid_noise(129,84,31))
    assert not np.array_equal(iid_noise(129,84,31),iid_noise(129,84,32))
    for c in [cases()[0],*cases()[16:20]]:
        y,s,_=draws(c,129,1,713);p=starts(c,129,821)
        ref,_=fit(c,y,s,p,threads=1)
        oracle,_=fit(c,y,s,p,threads=1,mode=-1);assert oracle.tobytes()==ref.tobytes(),('production fitSample oracle',c['id'])
        for threads in (8,16,23,24):
            a,_=fit(c,y,s,p,threads=threads);assert a.tobytes()==ref.tobytes(),(c['id'],threads)
        if gpu:
            for mode in (1,2,3):
                for chunk in (32,129):
                    a,t=fit(c,y,s,p,mode=mode,budget=4,chunk=chunk,cpu_ids=np.arange(129)%3==0)
                    assert a.tobytes()==ref.tobytes(),(c['id'],mode,chunk,'resume parity')
        print('PASS',c['id'],'thread/chunk/device/state identity',flush=True)
        short={**c,'limit':2};direct,_=fit(short,y,s,p,mode=-1);decomposed,_=fit(short,y,s,p);assert direct.tobytes()==decomposed.tobytes(),('forced fallback',c['id'])
        if gpu:
            resumed,_=fit(short,y,s,p,mode=2,budget=1,chunk=32);assert direct.tobytes()==resumed.tobytes(),('forced fallback resume',c['id'])
    replayed=0;rows=0
    for identity in (RUN/'sampling').glob('*/identity.json'):
        info=json.loads(identity.read_text());c=info['case']
        for path in [identity.parent/'reference.npz',*identity.parent.glob('iid-*.npz')]:
            if not path.exists():continue
            previous=result_prefix(path,129);meta=json.loads(path.with_suffix('.json').read_text());seed=meta['seed']
            y,s,_=draws(c,len(previous),info['noise'],seed);p=starts(c,len(previous),seed);current,_=fit(c,y,s,p)
            assert current.tobytes()==previous.tobytes(),('cached production IID replay',path)
            replayed+=1;rows+=len(previous)
    dump(RUN/'IID-cache-replay.json',dict(cached_sets=replayed,prefix_rows=rows,bit_identical=True,
        scope='Prefix replay; unchanged native binary and unchanged IID/start code justify retaining full cached IID arrays. Invalid overlapping-key QMC excluded.'))
    print('PASS Owen nesting, dyadic strata, seed replay; FP64 product425 complete-state resume',flush=True)
def pilot():
    rows=[]
    for c in cases():
        y,s,_=draws(c,512,1,713);p=starts(c,512,821);a,t=fit(c,y,s,p)
        rows.append(dict(case=c['id'],**t));print(c['id'],round(t['wall_ms'],1),t['converged'],flush=True)
    savecsv(RUN/'pilot.csv',rows);dump(RUN/'cases.json',cases())
def sample_cell(index,max_power=15,reference_n=262144):
    c=cases()[index//4];pct=(.5,1,3,5)[index%4];dest=RUN/'sampling'/f'{c["id"]}-noise{pct:g}';dest.mkdir(parents=True,exist_ok=True)
    dump(dest/'identity.json',dict(case=c,cell_index=index,noise=pct,max_power=max_power,reference_n=reference_n,replicates=16,start_percent=5,reference_seed=stream_seed(1,index),seed_mapping='SplitMix64(domain<<32 | cell<<16 | replicate) low48; domains reference1/IID2/Owen3',iid_noise='NumPy PCG64 independent noise domain; production fitSample and native starts unchanged',owen_key_domain='(seed << 16) + dimension; seed48/dimension16'))
    def run(label,n,seed,kind):
        path=dest/(label+'.npz');meta=dest/(label+'.json')
        if path.exists() and meta.exists():return np.load(path)['out'],json.loads(meta.read_text())
        begin=time.perf_counter();y,s,_=draws(c,n,pct,seed,kind,'tangent' if kind=='owen_tangent' else 'natural');p=starts(c,n,seed);generation=(time.perf_counter()-begin)*1000
        a,t=fit(c,y,s,p);summary_begin=time.perf_counter();stats(a,c['n']);summary=(time.perf_counter()-summary_begin)*1000
        t.update(generation_ms=generation,summary_ms=summary,total_ms=generation+t['wall_ms']+summary,seed=seed,kind=kind,samples=n)
        np.savez_compressed(path,out=a);dump(meta,t);print('sampling',index,label,n,round(t['total_ms']),flush=True);return a,t
    ref,rt=run('reference',reference_n,stream_seed(1,index),'iid');target=stats(ref,c['n']);sd=target['sigma'];rows=[];gates=[]
    ref_sorted=[np.sort(ref['p'][:,j]) for j in range(c['n'])]
    for rep in range(16):
        for kind,n in [('iid',30000),('owen',2**min(12,max_power)),('owen_tangent',2**max_power)]:
            seed=stream_seed(2 if kind=='iid' else 3,index,rep)
            a,t=run(f'{kind}-{rep:02}',n,seed,kind)
            sizes=(20000,30000) if kind=='iid' else [2**p for p in range(9,n.bit_length())]
            for size in sizes:
                sub=a[:size];s=stats(sub,c['n']);finite=np.isfinite(sub['chi']).all()
                qs=max(float(np.max(np.abs(s[k]-target[k])/np.maximum(sd,1e-300))) for k in ('q5','median','q95'))
                ks=[ks_2samp(ref_sorted[j],sub['p'][:,j],method='asymp') for j in range(c['n'])]
                conv=convergence(sub);refconv=convergence(ref)
                gates.append(dict(case=c['id'],noise=pct,kind=kind,rep=rep,N=size,max_quantile_shift_sigma=qs,max_KS_D=max(float(x.statistic) for x in ks),min_KS_p_IID_only=min(float(x.pvalue) for x in ks) if kind=='iid' else None,converged=conv,reference_converged=refconv,quantile_convergence_gate=bool(finite and qs<=.1 and conv>=refconv-.005)))
                for statistic,value in s.items():
                    for j,(x,truth) in enumerate(zip(value,target[statistic])):
                        scale=1 if statistic=='correlation' else max(float(sd[j]),1e-300)
                        rows.append(dict(case=c['id'],noise=pct,kind=kind,rep=rep,N=size,statistic=statistic,component=j,value=float(x),reference=float(truth),error_scaled=float((x-truth)/scale),defined=bool(np.isfinite(x) and np.isfinite(truth))))
    savecsv(dest/'statistics.csv',rows);savecsv(dest/'acceptance.csv',gates)
    # IID reference uncertainty is explicitly estimated using independent blocks.
    blocks=[stats(b,c['n']) for b in np.array_split(ref,8)];uncertainty=[]
    for k in target:
        se=np.std([b[k] for b in blocks],axis=0,ddof=1)/np.sqrt(8)
        for j,x in enumerate(se):uncertainty.append(dict(statistic=k,component=j,reference_se=float(x)))
    savecsv(dest/'reference-uncertainty.csv',uncertainty)
    dump(dest/'complete.json',dict(cells=1,replicates=16,reference_n=reference_n,max_N=2**max_power,statistics=len(rows),acceptance=len(gates)))
def ordering(index=0):
    c=cases()[index];rows=[]
    for order in ('natural','leading','padded','tangent'):
        for seed in range(16):
            begin=time.perf_counter();y,s,z=draws(c,4096,1,stream_seed(4,index,seed),'owen',order);p=starts(c,4096,stream_seed(5,index,seed));a,t=fit(c,y,s,p)
            # Standard-normal marginals, two-dimensional projection and estimator variation.
            m=np.mean(z,axis=0);v=np.var(z,axis=0);corr=np.corrcoef(z,rowvar=False);np.fill_diagonal(corr,0)
            rows.append(dict(case=c['id'],order=order,seed=seed,points=z.shape[1],mean_error_max=float(np.abs(m).max()),variance_error_max=float(np.abs(v-1).max()),noise_correlation_max=float(np.abs(corr).max()),wall_ms=(time.perf_counter()-begin)*1000,**{f'sigma_{j}':float(x) for j,x in enumerate(stats(a,c['n'])['sigma'])}))
    savecsv(RUN/f'ordering-{c["id"]}.csv',rows)
def validate_cell(index,N=4096):
    c=cases()[index//4];pct=(.5,1,3,5)[index%4];dest=RUN/'validation'/f'{c["id"]}-noise{pct:g}';dest.mkdir(parents=True,exist_ok=True)
    rows=[];reference=None
    for rep in range(-1,16):
        n=131072 if rep<0 else N;kind='iid' if rep<0 else 'owen_tangent';label='reference' if rep<0 else f'owen_tangent-{rep:02}';seed=stream_seed(6,index) if rep<0 else stream_seed(7,index,rep)
        path=dest/(label+'.npz')
        if path.exists() and path.with_suffix('.json').exists():out=np.load(path)['out']
        else:
            y,s,_=draws(c,n,pct,seed,kind,'natural' if rep<0 else 'tangent');p=starts(c,n,seed);out,t=fit(c,y,s,p)
            np.savez_compressed(path,out=out);dump(dest/(label+'.json'),dict(seed=seed,kind=kind,N=n,**t))
        if rep<0:reference=out;target=stats(out,c['n']);continue
        current=stats(out,c['n']);shift=max(float(np.max(np.abs(current[k]-target[k])/np.maximum(target['sigma'],1e-300))) for k in ('q5','median','q95'));converged=convergence(out);refconv=convergence(reference)
        rows.append(dict(case=c['id'],noise=pct,kind=kind,N=N,rep=rep,max_quantile_shift_sigma=shift,converged=converged,reference_converged=refconv,PASS=bool(shift<=.1 and converged>=refconv-.005)))
        print('holdout',index,rep,N,shift,flush=True)
    savecsv(dest/'acceptance.csv',rows);dump(dest/'complete.json',dict(N=N,reference_N=131072,independent_scrambles=16,seeds='independent of precision selection'))
def features(c,z,p):
    # Cheap observable scores; no current sample's final fit cost is consulted.
    s=np.maximum(np.abs(np.array(c['start'][:c['n']])),1e-30)
    return np.column_stack([np.ones(len(z)),np.mean(z,axis=1),np.mean(z*z,axis=1),np.max(np.abs(z),axis=1),z[:,:4],(p[0][:,:c['n']]-np.array(c['start'][:c['n']]))/s])
def gpu_worker(input_path,output_path,mode,budget,chunk):
    with np.load(input_path) as data:
        c=json.loads(str(data['case']));y=data['y'];sigma=data['sigma'];p=(data['starts'],int(data['start_seed']));ids=data['cpu_ids']
    # Warm driver/context separately; production app is persistent. No timing of instrumented runs.
    _,cold=fit(c,y[:129],sigma,(p[0][:129],p[1]),mode=1,chunk=129)
    a,t=fit(c,y,sigma,p,mode=mode,budget=budget,chunk=chunk,cpu_ids=ids)
    t['cold_129_ms']=cold['wall_ms'];np.save(output_path,a);dump(Path(output_path).with_suffix('.json'),t)
def paired_worker(dest,reps,budget,chunk):
    dest=Path(dest);setup=json.loads((dest/'setup.json').read_text());loaded=[];rows=[];proof={}
    for seed in (56100,56101):
        with np.load(dest/f'input-{seed}.npz') as data:
            loaded.append((json.loads(str(data['case'])),data['y'],data['sigma'],(data['starts'],int(data['start_seed'])),data['cpu_ids'],data['reference']))
    c,y,s,p,ids,reference=loaded[0];fit(c,y[:129],s,(p[0][:129],p[1]),mode=1,chunk=129)
    # One short paired GPU benchmark invocation, not the CPU analysis campaign.
    for rep in range(-1,reps*2):
        which=int(rep>=reps);c,y,s,p,ids,reference=loaded[which]
        for mode in ([0,1,2,3] if rep%2 else [3,2,1,0]):
            a,t=fit(c,y,s,p,mode=mode,budget=budget,chunk=len(y) if mode==1 else chunk,cpu_ids=ids)
            assert a.tobytes()==reference.tobytes(),('paired FP64 bit mismatch',c['id'],rep,mode)
            if rep>=0:
                proof[f'{which}-{mode}']=a
                rows.append(dict(series='run' if which==0 else 'aa',rep=rep%reps,mode=('cpu24_avx2','gpu','hybrid_state','predicted_split')[mode],seed_index=which,bit_identical=True,**t))
            print('paired',c['id'],rep,mode,round(t['wall_ms']),t['handed'],flush=True)
    np.savez(dest/'proof.npz',**proof);dump(dest/'fit-timings.json',rows)
def hybrid(index=0,noise=1,N=20000,reps=5,budget=32,chunk=4096):
    c=cases()[index];dest=RUN/'hybrid'/f'{c["id"]}-noise{noise:g}-N{N}-K{budget}-C{chunk}-sharedsigma-fullgpu';dest.mkdir(parents=True,exist_ok=True)
    begin=time.perf_counter();ty,ts,tz=draws(c,1024,noise,77120,'production_rng');tp=starts(c,1024,77120);train,tt=fit(c,ty,ts,tp)
    coef=np.linalg.lstsq(features(c,tz,tp),np.log1p(train['iterations']),rcond=None)[0];calibration=(time.perf_counter()-begin)*1000;setup=[]
    for seed in (56100,56101):
        begin=time.perf_counter();y,s,z=draws(c,N,noise,seed,'production_rng');p=starts(c,N,seed);generation=(time.perf_counter()-begin)*1000
        begin=time.perf_counter();score=features(c,z,p)@coef;ids=score>=np.quantile(score,.5);prediction=(time.perf_counter()-begin)*1000
        reference,_=fit(c,y,s,p);np.savez(dest/f'input-{seed}.npz',case=json.dumps(c),y=y,sigma=s,starts=p[0],start_seed=p[1],cpu_ids=ids,reference=reference)
        setup.append(dict(generation_ms=generation,prediction_ms=prediction))
    dump(dest/'setup.json',setup)
    command=[sys.executable,'-B',str(RUN/'run.py'),'gpu',f'paired-{c["id"]}-{noise:g}-K{budget}-C{chunk}',sys.executable,'-B',str(HERE/'campaign.py'),'paired-worker',str(dest),str(reps),str(budget),str(chunk)]
    result=subprocess.run(command,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
    if result.returncode:raise RuntimeError(result.stdout)
    rows=[]
    with np.load(dest/'proof.npz') as proof:
        for r in json.loads((dest/'fit-timings.json').read_text()):
            mode=('cpu24_avx2','gpu','hybrid_state','predicted_split').index(r['mode']);which=r.pop('seed_index');base=setup[which]
            start=time.perf_counter();stats(proof[f'{which}-{mode}'],c['n']);summary=(time.perf_counter()-start)*1000
            prediction=base['prediction_ms'] if mode==3 else 0
            rows.append(dict(case=c['id'],noise=noise,N=N,budget=budget,chunk=N if mode==1 else chunk,hybrid_chunk=chunk,generation_ms=base['generation_ms'],summary_ms=summary,prediction_ms=prediction,total_ms=base['generation_ms']+r['wall_ms']+summary+prediction,cold_MC_ms=base['generation_ms']+r['wall_ms']+summary+prediction+(calibration if mode==3 else 0),calibration_ms=calibration,**r))
    savecsv(dest/'timings.csv',rows);dump(dest/'complete.json',dict(reps=reps,series=2,N=N,calibration_ms=calibration,training_seed=77120,setup='measured once per independent seed; fit timings interleaved',checked_samples=4*2*reps*N))
def coverage(index=16,noise=1,outer=128,inner=4096,iid_n=20000):
    c=cases()[index]
    assert c['objective']=='signed_sigma','Known truth coverage uses a calibrated fixed-sigma likelihood.'
    dest=RUN/'coverage'/f'{c["id"]}-noise{noise:g}-O{outer}-N{inner}-IID{iid_n}';dest.mkdir(parents=True,exist_ok=True)
    truth=np.array(c['p'][:c['n']]);rows=[]
    for k in range(outer):
        path=dest/f'outer-{k:04}.json'
        if path.exists():rows.extend(json.loads(path.read_text()));continue
        outer_seed=stream_seed(8,index*4+(.5,1,3,5).index(noise),k)
        y,s,_=draws(c,1,noise,outer_seed);p=starts(c,1,outer_seed);anchor,_=fit(c,y,s,p)
        fitted=anchor['p'][0,:7].copy()
        for j in range(c['n'],7):fitted[j]=c['p'][j]
        boot={**c,'p':fitted.tolist()};bootideal,J=model(boot)
        # Bootstrap preserves the fixed known experimental sigma, not sigma of each fitted curve.
        rank=np.linalg.svd(J*np.maximum(np.abs(fitted[:c['n']]),1e-30)/s[:,None],compute_uv=False)
        flat=bool(rank[-1]<rank[0]*1e-8);cell=[]
        U,_,_=np.linalg.svd(J*np.maximum(np.abs(fitted[:c['n']]),1e-30)/s[:,None],full_matrices=True)
        for kind in ('iid','owen_tangent'):
            seed=stream_seed(9,index*4+(.5,1,3,5).index(noise),k)
            size=iid_n if kind=='iid' else inner
            if kind=='iid':
                z=iid_noise(size,len(s),seed)
            else:z=ndtri(owen(size,len(s),seed))@U.T
            start=starts(c,size,seed);a,t=fit(boot,bootideal+z*s,s,start)
            for level,low,high,width in [(68,.16,.84,1.),(95,.025,.975,1.959963984540054)]:
                q=np.quantile(a['p'][:,:c['n']],[low,high],axis=0);mean=np.mean(a['p'][:,:c['n']],axis=0);sd=np.std(a['p'][:,:c['n']],axis=0,ddof=1)
                for j in range(c['n']):
                    for interval,lo,hi in [('percentile',q[0,j],q[1,j]),('normal',mean[j]-width*sd[j],mean[j]+width*sd[j])]:
                        cell.append(dict(case=c['id'],noise=noise,outer=k,kind=kind,N=size,parameter=j,level=level,interval=interval,covered=bool(lo<=truth[j]<=hi),width=float(hi-lo),anchor_status=int(anchor['status'][0]),flat=flat,converged=t['converged']))
        dump(path,cell);rows.extend(cell)
        if k%16==0:print('coverage',c['id'],noise,k,'/',outer,flush=True)
    savecsv(dest/'coverage.csv',rows);dump(dest/'complete.json',dict(outer=outer,inner=inner,iid_n=iid_n,noise=noise,case=c['id']))
def confirm_sample(index,needed=4096,reps=5):
    c=cases()[index//4];pct=(.5,1,3,5)[index%4];dest=RUN/'timing'/f'{c["id"]}-noise{pct:g}-N{needed}';dest.mkdir(parents=True,exist_ok=True);rows=[]
    for series in (('run','aa') if reps>1 else ('run',)):
        for rep in (range(-1,reps) if reps>1 else range(reps)):
            for kind,n in ([('iid20k',20000),('iid30k',30000),('owen_tangent',needed)] if rep%2 else [('owen_tangent',needed),('iid30k',30000),('iid20k',20000)]):
                seed=stream_seed(10,index,max(rep,0)+(30 if series=='aa' else 0))
                begin=time.perf_counter();y,s,_=draws(c,n,pct,seed,'iid' if kind.startswith('iid') else kind,'tangent' if kind=='owen_tangent' else 'natural');p=starts(c,n,seed);generation=(time.perf_counter()-begin)*1000
                a,t=fit(c,y,s,p);start=time.perf_counter();stats(a,c['n']);summary=(time.perf_counter()-start)*1000
                if rep>=0:rows.append(dict(case=c['id'],noise=pct,kind=kind,N=n,series=series,rep=rep,generation_ms=generation,summary_ms=summary,total_ms=generation+t['wall_ms']+summary,**t))
                print('timing',c['id'],pct,series,rep,kind,round(generation+t['wall_ms']+summary),flush=True)
    savecsv(dest/'timings.csv',rows);dump(dest/'complete.json',dict(reps=reps,needed=needed))
if __name__=='__main__':
    RUN.mkdir(parents=True,exist_ok=True)
    mode=sys.argv[1]
    if mode=='sample':sample_cell(*map(int,sys.argv[2:]))
    elif mode=='validate':validate_cell(*map(int,sys.argv[2:]))
    elif mode=='gpu-worker':gpu_worker(*sys.argv[2:4],*map(int,sys.argv[4:]))
    elif mode=='paired-worker':paired_worker(sys.argv[2],*map(int,sys.argv[3:]))
    elif mode=='ordering':ordering(*map(int,sys.argv[2:]))
    elif mode=='hybrid':hybrid(*[float(x) if i==1 else int(x) for i,x in enumerate(sys.argv[2:])])
    elif mode=='coverage':coverage(*[float(x) if i==1 else int(x) for i,x in enumerate(sys.argv[2:])])
    elif mode=='confirm':confirm_sample(*map(int,sys.argv[2:]))
    else:{'check':check,'pilot':pilot}[mode]()
