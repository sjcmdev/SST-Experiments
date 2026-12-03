"""Independent measurement noise, current production MC; bounded-cost closure campaign."""
import os
os.environ.update(OPENBLAS_NUM_THREADS='1', OMP_NUM_THREADS='1', MKL_NUM_THREADS='1')
import sys
sys.dont_write_bytecode = True
import argparse
import concurrent.futures as futures
import hashlib
import json
import time
from pathlib import Path
import closure_gate as gate
import numpy as np

RUN = Path(os.environ.get('CLOSURE2_RUN_DIR', str(gate.STUDIO/'tools/agents/runs/closure2')))
SEED = 'closure2-independent-measurement-v1'


def iid(n, m, seed):
    return np.random.default_rng([seed, 0x4F55544552]).standard_normal((n, m))


def block(job):
    c, pct, variant, first, last, name = job
    gate.SEED_TAG = SEED
    records, errors = [], []
    start = time.perf_counter()
    for rep in range(first, last):
        try:
            record = gate.replica(c, pct, variant, rep, 0, 1, 1500, 128, outer_noise=iid)
            record['replica'] = rep
            records.append(record)
        except (ValueError, RuntimeError, KeyError, FloatingPointError) as error:
            errors.append(dict(replica=rep, error=str(error)))
    cell = f"{c['id']}_noise{pct:g}_{variant}"
    dest = RUN/name
    stem = f'{cell}__{first:05d}_{last:05d}'
    if records:
        gate.save_npz(dest/(stem+'.npz'), records)
    receipt = dict(cell=cell, first=first, last=last, records=len(records), errors=errors,
                   seconds=time.perf_counter()-start)
    gate.write_json(dest/(stem+'.json'), receipt)
    return receipt


def plan(name, confirmation=False, regular_4p=False):
    dest = RUN/name
    dest.mkdir(parents=True, exist_ok=True)
    cs = gate.cases()
    cells = [(c,p,v) for c in cs for p in (.5,1.,3.,5.) for v in ('relative','floor')]
    if confirmation:
        cells=[(c,1.,'floor') for c in cs[:3]]
    if regular_4p:
        cells=[(c,p,v) for c,p,v in cells if c['n']==4 and not any(x in c['id'] for x in ('tiny_Rs','huge_Rsh'))]
        assert len(cells)==24
    identity = dict(seed_tag=SEED, K=8192, N=128, cells=len(cells), cases=cs,
                    confirmation=confirmation,
                    regular_4p=regular_4p,
                    outer_noise='PCG64 independent Gaussian, domain OUTER',
                    inner_noise='unchanged production normal(), seed/id mapping',
                    point_limit=2500, mc_limit=1500, native_threads_per_worker=1,
                    source_sha256={str(p):hashlib.sha256(p.read_bytes()).hexdigest()
                                   for p in [Path(__file__), gate.HERE/'closure_gate.py',
                                             gate.HERE/'bench.cpp', gate.HERE/'build/Release/closure.dll']})
    target = dest/'manifest.json'
    if target.exists():
        assert json.loads(target.read_text()) == identity, 'manifest mismatch; choose a fresh name'
    else:
        gate.write_json(target, identity)
    return cells, dest


def campaign(args):
    cells, dest = plan(args.name,args.confirmation,args.regular_4p)
    begin = time.perf_counter()
    # Receipt is committed after its NPZ; interrupted chunks are redrawn deterministically.
    done = {(r['cell'],r['first'],r['last']) for p in dest.glob('*__*.json')
            for r in [json.loads(p.read_text())]}
    with futures.ProcessPoolExecutor(max_workers=args.workers) as pool:
        for first in range(0,args.K,args.block):
            pending = {}
            jobs = iter((c,p,v,first,min(args.K,first+args.block),args.name) for c,p,v in cells)
            expired = False
            while True:
                while len(pending)<args.workers and not expired:
                    try:
                        job=next(jobs)
                    except StopIteration:
                        break
                    c,p,v,a,b,_=job
                    key=(f"{c['id']}_noise{p:g}_{v}",a,b)
                    if key in done:
                        continue
                    if time.perf_counter()-begin>=args.hours*3600:
                        expired=True
                        break
                    pending[pool.submit(block,job)]=key
                if not pending:
                    break
                completed,_=futures.wait(pending,return_when=futures.FIRST_COMPLETED)
                for future in completed:
                    key=pending.pop(future)
                    receipt=future.result()
                    done.add(key)
                    print(json.dumps(receipt),flush=True)
                gate.write_json(dest/'progress.json',dict(elapsed_s=time.perf_counter()-begin,
                                completed_blocks=len(done),target_K=args.K))
            if expired:
                break
    gate.write_json(dest/'campaign-receipt.json',dict(wall_s=time.perf_counter()-begin,
                    completed_blocks=len(done),target_K=args.K,deadline_hours=args.hours))


def pilot():
    gate.SEED_TAG=SEED
    rows=[]
    for c in gate.cases()[:3]:
        begin=time.perf_counter()
        for rep in range(8):
            r=gate.replica(c,1,'floor',rep,0,1,1500,128,outer_noise=iid)
            assert np.isfinite(r['p']).all() and np.isfinite(r['sd']).all()
        rows.append(dict(case=c['id'],K=8,seconds=time.perf_counter()-begin))
        print(rows[-1],flush=True)
    gate.write_json(RUN/'pilot.json',rows)


def check():
    gate.RUN=RUN/'contract'/hashlib.sha256((gate.HERE/'CMakeLists.txt').read_bytes()).hexdigest()[:12]
    gate.RUN.mkdir(parents=True,exist_ok=True)
    import analyze
    analyze.RUN=gate.RUN
    gate.check()
    z=iid(8192,8,99123)
    assert np.array_equal(z[:2],iid(2,8,99123))
    assert abs(z.mean())<.02 and abs(z.std()-1)<.02
    assert abs(np.corrcoef(z[:-1,0]**2,z[1:,0]**2)[0,1])<.04
    assert not np.array_equal(z,gate.normal(8192,8,99123))
    print('PASS: independent measurement noise and unchanged legacy contract')


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('action',choices=['pilot','run','check'])
    p.add_argument('--name',default='cpu')
    p.add_argument('--workers',type=int,default=8)
    p.add_argument('--K',type=int,default=8192)
    p.add_argument('--block',type=int,default=64)
    p.add_argument('--hours',type=float,default=3.)
    p.add_argument('--confirmation',action='store_true')
    p.add_argument('--regular-4p',action='store_true')
    args=p.parse_args()
    assert 1<=args.workers<=16 and 3<=args.K<=8192 and args.block>0 and args.hours>0
    RUN.mkdir(parents=True,exist_ok=True)
    if args.action=='pilot':pilot()
    elif args.action=='check':check()
    else:campaign(args)
