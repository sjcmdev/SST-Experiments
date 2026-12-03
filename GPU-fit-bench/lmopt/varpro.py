"""Final VARPRO producer; immutable, already measured reference/guard remain in lmopt.dll."""
import os
os.environ.update(OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',MKL_NUM_THREADS='1')
import sys
sys.dont_write_bytecode=True
import argparse
import ctypes as C
import concurrent.futures as futures
import json
import time
from pathlib import Path
import numpy as np
import closure_run as run
e=run.e
HERE=e.HERE;RUN=e.RUN
LIB=None

def library():
    global LIB
    if LIB is None:
        LIB=C.CDLL(str(HERE/'build/Release/lmopt_varpro.dll'))
        base=e.library()
        for name in ('batch','evaluate','reduced','closure_batch','closure_noise'):
            getattr(LIB,name).argtypes=getattr(base,name).argtypes
            getattr(LIB,name).restype=C.c_int
        LIB.closure_model=LIB.evaluate
    return LIB

def fit(c,y,sigma,starts,method=2,threads=6,limit=300):
    y=e.array(np.atleast_2d(y));sigma=e.array(np.broadcast_to(sigma,y.shape));starts=e.array(np.broadcast_to(starts,(len(y),8)));out=np.zeros(len(y),dtype=e.DT)
    begin=time.perf_counter();code=library().batch(c['model'],c['n'],y.shape[1],len(y),1,e.array(c['p']),e.array(c['lo']),e.array(c['hi']),c['T'],e.array(c['v']),y,sigma,starts,2,threads,limit,out.ctypes.data)
    if code:raise RuntimeError(('VARPRO',code,c['id']))
    return out,1000*(time.perf_counter()-begin)

class Policy:
    def __init__(self,method=2):assert method==2
    def fit(self,case,y,sigma,prefit,seed,perturb,method,threads,limit):
        run.gate.LIB=library()
        return run.gate.fit(case,y,sigma,prefit,seed,perturb,2,threads,limit)
    def bootstrap(self,case,ideal,sigma,prefit,seed,N,threads,limit):
        run.gate.LIB=library();y=ideal+run.gate.normal(N,len(ideal),seed)*sigma
        return self.fit(case,y,sigma,prefit,seed,5,2,threads,limit)

def identity(dest,kind,config):
    e.manifest(dest,kind,config)
    value={str(p):e.sha(p) for p in (Path(__file__),HERE/'prepare_varpro.py',HERE/'build/varpro.cpp',HERE/'build/Release/lmopt_varpro.dll',HERE/'adapter.py',HERE/'closure_run.py',run.gate.HERE/'closure_gate.py',run.gate.HERE/'audit_high_power.py')}
    value.update({str(p):e.sha(p) for p in (RUN/'frozen-analysis').rglob('*') if p.is_file()})
    path=dest/'varpro-source.json'
    if path.exists():assert json.loads(path.read_text())==value
    else:e.dump(path,value)

def cells(mode,partition,partitions):
    cs=e.cases() if mode=='screen' else e.gatecases();N=64 if mode=='screen' else 20000;seeds=[(912,713)] if mode=='screen' else [(93124,713),(82731,82023)]
    dest=RUN/(mode+'-varpro');identity(dest,mode,dict(N=N,seeds=seeds,cases=cs,limit=300,threads=6))
    for cell,(c,pct) in enumerate((c,p) for c in cs for p in (.5,1,3,5)):
      if cell%partitions!=partition or c['objective']!='signed_sigma':continue
      for seed,startseed in seeds:
        stem=f'{c["id"]}_noise{pct:g}_seed{seed}';path=dest/(stem+'.npz');meta=path.with_suffix('.json')
        if meta.exists():continue
        y,s=e.noise(c,N,pct,seed);starts=e.starts(c,N,startseed)
        with np.load(RUN/mode/(stem+'.npz')) as z:ref=z['LM425']
        a,ms=fit(c,y,s,starts);row=e.old.summary(c,pct,2,a,ms,ref,s,y);row.update(seed=seed,certificate_attempts=0,certificate_passes=0,certificate_ms=0.,certificate_us_per_fit=0.,contract=bool(row['distribution_gate'] and row['chi_worse']==0),producer='column-relative QR')
        with path.with_suffix('.tmp').open('wb') as f:np.savez_compressed(f,VARPRO_analytic=a)
        path.with_suffix('.tmp').replace(path);e.dump(meta,[row]);print(mode,cell+1,seed,c['id'],row['chi_worse'],row['contract'],flush=True)

def block(job):
    run.Policy=Policy
    return run.block(job)

def closure(args):
    cs=run.gate.cases();N=128
    if args.label=='closure-varpro':K=64;pcts=[.5,1,3,5];variants=['floor'];methods=[2];tag=run.SEED
    elif args.label=='confirmation-varpro':K=8192;cs=cs[:1];pcts=[1.];variants=['floor'];methods=[2];tag='lmopt1-independent-closure-confirmation-v1'
    else:K=512;cs=cs[1:3];pcts=[1.];variants=['floor'];methods=[2];tag='lmopt1-independent-closure-hard-v1'
    dest=RUN/args.label;identity(dest,'closure',dict(K=K,N=N,cases=cs,noise=pcts,variants=variants,tag=tag,methods=methods,workers=args.workers))
    jobs=[]
    for c in cs:
     for pct in pcts:
      for variant in variants:
       for method in methods:
        for first in range(0,K,16):
            last=first+16;stem=f'{c["id"]}_noise{pct:g}_{variant}_method{method}__{first:05d}_{last:05d}'
            if not (dest/(stem+'.json')).exists():jobs.append((c,pct,variant,method,first,last,args.label,N,tag))
    producer=block
    with futures.ProcessPoolExecutor(max_workers=args.workers) as pool:
        pending={};jobs=iter(jobs);completed=0
        while True:
            while len(pending)<args.workers:
                try:job=next(jobs)
                except StopIteration:break
                pending[pool.submit(producer,job)]=job
            if not pending:break
            done,_=futures.wait(pending,return_when=futures.FIRST_COMPLETED)
            for f in done:
                r=f.result();del pending[f];completed+=1;print(args.label,completed,r['cell'],r['method'],r['first'],r['records'],len(r['errors']),round(r['seconds'],2),flush=True)
    run.analyze(args.label,K,N)

def check():
    e.library=library
    # Avoid recursion after rebinding: the DLL is initialized before the hook.
    e.old.library=library
    e.check()
    c=e.old.fixtures()[-1];y,s=e.noise(c,1,1,93124);p=np.array(c['p']);p[6]=0
    a=e.reduced({**c,'p':p.tolist()},y[0],s,p);b=e.reduced(c,y[0],s,c['p'])
    assert abs(a[0]@a[0]-b[0]@b[0])<1e-7 and np.allclose(a[2][:7],b[2][:7],rtol=1e-7,atol=1e-14)
    e.dump(RUN/'projection-scale-check.json',dict(zero_nominal_chi=float(a[0]@a[0]),positive_nominal_chi=float(b[0]@b[0]),same_projection=True))
    print('PASS: column-relative rank cutoff; zero/positive nominal amplitudes give same bounded projection',flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('mode',choices=['check','screen','gate','closure','timing']);p.add_argument('--partition',type=int,default=0);p.add_argument('--partitions',type=int,default=1);p.add_argument('--workers',type=int,default=6);p.add_argument('--label',default='closure-varpro',choices=['closure-varpro','confirmation-varpro','hard-varpro']);a=p.parse_args()
    library()
    if a.mode in ('screen','gate'):cells(a.mode,a.partition,a.partitions)
    elif a.mode=='closure':closure(a)
    elif a.mode=='check':check()
    else:
        oldfit=e.fit
        def selected(c,y,s,p,method=0,threads=6,limit=300):return fit(c,y,s,p,2,threads,limit) if method==2 else oldfit(c,y,s,p,method,threads,limit)
        e.fit=selected;e.timing()
