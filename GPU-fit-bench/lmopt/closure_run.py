"""Reuse closure1's entire estimator and metrics; checkpoint disjoint replica IDs."""
import os
os.environ.update(OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',MKL_NUM_THREADS='1')
import sys
sys.dont_write_bytecode=True
import argparse
import concurrent.futures as futures
import json
import time
from collections import Counter
import numpy as np
from adapter import Policy,initialize,experiment as e,gate
import audit_high_power as audit

RUN=e.RUN
SEED='lmopt1-independent-closure-screen-v1'

def iid(n,m,seed):return np.random.default_rng([seed,0x4F55544552]).standard_normal((n,m))

def block(job):
    c,pct,variant,method,first,last,label,N,tag=job
    initialize();gate.SEED_TAG=tag
    rows=[];errors=[];begin=time.perf_counter()
    for rep in range(first,last):
        try:
            row=gate.replica(c,pct,variant,rep,0,1,1500,N,Policy(method),2500,outer_noise=iid)
            row['replica']=rep;rows.append(row)
        except (ValueError,RuntimeError,KeyError,FloatingPointError) as error:errors.append(dict(replica=rep,error=str(error)))
    cell=f'{c["id"]}_noise{pct:g}_{variant}'
    stem=f'{cell}_method{method}__{first:05d}_{last:05d}'
    dest=RUN/label
    if rows:gate.save_npz(dest/(stem+'.npz'),rows)
    receipt=dict(case=c['id'],cell=cell,noise=pct,variant=variant,method=method,first=first,last=last,records=len(rows),errors=errors,seconds=time.perf_counter()-begin)
    gate.write_json(dest/(stem+'.json'),receipt)
    return receipt

def campaign(args):
    initialize();cs=gate.cases()
    if args.label=='closure-screen':
        K=64;cs=cs;pcts=[.5,1,3,5];variants=['floor','relative'];tag=SEED
    elif args.label=='closure-confirmation':
        K=8192;cs=cs[:1];pcts=[1.];variants=['floor'];tag='lmopt1-independent-closure-confirmation-v1'
    else:
        K=512;cs=cs[1:3];pcts=[1.];variants=['floor'];tag='lmopt1-independent-closure-hard-v1'
    N=128;dest=RUN/args.label
    e.manifest(dest,'closure',dict(K=K,N=N,cases=cs,noise=pcts,variants=variants,tag=tag,methods=e.METHODS,outer='PCG64 OUTER',inner='unchanged product noise/start',workers=args.workers))
    identity={str(p):e.sha(p) for p in [e.HERE/'adapter.py',e.HERE/'closure_run.py',gate.HERE/'closure_gate.py',gate.HERE/'audit_high_power.py',gate.PRODUCT/'src/Analysis/Solver/solver/fit_solver.hpp']}
    identitypath=dest/'closure-source.json'
    if identitypath.exists():assert json.loads(identitypath.read_text())==identity
    else:gate.write_json(identitypath,identity)
    jobs=[]
    for c in cs:
     for pct in pcts:
      for variant in variants:
       for method in (0,1,2) if variant=='floor' else (0,1):
        for first in range(0,K,16):
            last=min(K,first+16);stem=f'{c["id"]}_noise{pct:g}_{variant}_method{method}__{first:05d}_{last:05d}'
            if not (dest/(stem+'.json')).exists():jobs.append((c,pct,variant,method,first,last,args.label,N,tag))
    with futures.ProcessPoolExecutor(max_workers=args.workers) as pool:
        pending={};jobs=iter(jobs);completed=0
        while True:
            while len(pending)<args.workers:
                try:job=next(jobs)
                except StopIteration:break
                pending[pool.submit(block,job)]=job
            if not pending:break
            done,_=futures.wait(pending,return_when=futures.FIRST_COMPLETED)
            for future in done:
                r=future.result();del pending[future];completed+=1
                print(args.label,completed,r['cell'],r['method'],r['first'],r['last'],r['records'],len(r['errors']),round(r['seconds'],2),flush=True)
    analyze(args.label,K,N)

def analyze(label,K=None,N=128):
    initialize();dest=RUN/label;config=json.loads((dest/'manifest.json').read_text())['config'];K=K or config['K'];lookup={c['id']:c for c in config['cases']};groups={}
    for path in sorted(dest.glob('*__*.json')):
        receipt=json.loads(path.read_text());key=(receipt['cell'],receipt['method']);rows,errors,ids=groups.setdefault(key,([],[],set()))
        if receipt['records']:
            with np.load(path.with_suffix('.npz')) as z:
                assert len(z['replica'])==receipt['records'];rows.extend({k:z[k][i] for k in z.files} for i in range(len(z['replica'])))
                good=set(z['replica'].tolist())
        else:good=set()
        bad={x['replica'] for x in receipt['errors']};assert len(bad)==len(receipt['errors']) and not good&bad
        blockids=good|bad;assert blockids==set(range(receipt['first'],receipt['last'])) and not ids&blockids
        ids.update(blockids);errors.extend(receipt['errors'])
    allrows=[]
    for (cell,method),(rows,errors,ids) in groups.items():
        assert ids==set(range(K)),('incomplete',label,cell,method,len(ids),K)
        c=next(c for c in lookup.values() if cell.startswith(c['id']+'_noise'));pct=float(cell.rsplit('_noise',1)[1].split('_')[0]);variant=cell.rsplit('_',1)[1]
        rows.sort(key=lambda r:r['replica']);data={k:np.asarray([r[k] for r in rows]) for k in rows[0]} if rows else {}
        if len(rows)>=3:
            metrics=gate.metrics(data,c,pct,variant,N,K,len(errors))
            for j,r in enumerate(metrics):r.update(audit.physical(r,data,c,j));r.update(method=e.METHODS[method])
        else:metrics=[dict(cell=cell,parameter=p,method=e.METHODS[method],K=len(rows),attempted=K,errors=len(errors),status='FAIL',physical_status='UNDETERMINED') for p in gate.NAMES[:c['n']]]
        allrows.extend(metrics)
    e.savecsv(RUN/(label+'-metrics.csv'),allrows)
    summary={name:dict(statistical=dict(Counter(r['status'] for r in allrows if r['method']==name)),physical=dict(Counter(r['physical_status'] for r in allrows if r['method']==name))) for name in e.METHODS.values()}
    e.dump(RUN/(label+'-summary.json'),summary);print(summary,flush=True)

def check():
    initialize();cs=gate.cases()
    import ctypes as C
    original=C.CDLL(str(gate.HERE/'build/Release/closure.dll'));original.closure_batch.argtypes=e.library().closure_batch.argtypes
    for c in cs[:3]:
        y,s=e.noise(c,9,1,12171);p=np.asarray(c['p']);a=Policy(0).fit(c,y,s,p,713,5,0,2,300);b=np.zeros(9,dtype=gate.DT)
        assert original.closure_batch(c['model'],c['n'],len(s),len(y),1,e.array(c['p']),e.array(p),e.array(c['lo']),e.array(c['hi']),c['T'],e.array(c['v']),e.array(y),e.array(np.broadcast_to(s,y.shape)),713,5,0,2,300,b.ctypes.data)==0
        assert a.tobytes()==b.tobytes(),(c['id'],'full pipeline parity')
        for method in (0,1,2):
            r=gate.replica(c,1,'floor',0,0,1,300,16,Policy(method),300,outer_noise=iid)
            assert np.isfinite(r['p']).all() and np.isfinite(r['sd']).all() and r['mc_effective']==16
    print('PASS: unchanged fitSample full pipeline bit parity, all3 closure point+bootstrap policies',flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['run','analyze','check']);p.add_argument('--label',default='closure-screen',choices=['closure-screen','closure-confirmation','closure-hard']);p.add_argument('--workers',type=int,default=6);args=p.parse_args()
    if args.action=='run':campaign(args)
    elif args.action=='analyze':analyze(args.label)
    else:check()
