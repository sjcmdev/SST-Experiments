"""Typed batched GPU edge; prefit/statistical analysis runs outside the GPU lock."""
import os
os.environ.update(OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',MKL_NUM_THREADS='1')
import sys
sys.dont_write_bytecode=True
import ctypes as C
from pathlib import Path
import argparse
import hashlib
import json
import pickle
import subprocess
import time
import numpy as np
import closure_gate as gate
import high_power as hp

RUN=hp.RUN
PATHS=['fp64','persistent','fp32','fp32_warp','handoff']
PTR=C.POINTER(C.c_double)
class Input(C.Structure):
    _fields_=[(k,C.c_int) for k in ('model','n','m','samples','objective','limit')]+[(k,C.c_double) for k in ('T','perturb')]+[('seed',C.c_uint64)]+[(k,PTR) for k in ('fixed','prefit','lower','upper','v','y','sigma')]
LIB=None


def native(items,path):
    global LIB
    if LIB is None:
        LIB=C.CDLL(str(gate.HERE/'gpu/build/Release/closure_paths.dll'))
        LIB.paths_many.argtypes=[C.POINTER(Input),C.c_int,C.c_int,C.c_void_p]
    assert C.sizeof(Input)==104
    arrays=[];inputs=[]
    for c,y,s,p,seed,perturb,limit in items:
        y=gate.array(np.atleast_2d(y))
        row=[gate.array(x) for x in (c['p'],p,c['lo'],c['hi'],c['v'],y,s)]
        arrays.append(row)
        inputs.append(Input(c['model'],c['n'],len(c['v']),len(y),int(c['objective']=='signed_sigma'),limit,c['T'],perturb,seed,*[x.ctypes.data_as(PTR) for x in row]))
    assert len({len(a[5]) for a in arrays})==1
    out=np.zeros((len(items),len(arrays[0][5])),dtype=gate.DT)
    code=LIB.paths_many((Input*len(inputs))(*inputs),len(inputs),path,out.ctypes.data)
    if code:raise RuntimeError(('paths_many',code,path))
    return out


def prepare(c,pct,variant,rep):
    cell=f"{c['id']}_{pct:g}_{variant}"
    ideal,_=gate.model(c)
    sigma=np.abs(ideal)*pct/100+(0 if variant=='relative' else gate.floor_value(ideal))
    y=ideal+hp.iid(1,len(ideal),gate.seed_for(cell,rep,'outer'))[0]*sigma
    p,keep,_=gate.prefit(c,y)
    cc={**c,'v':gate.array(c['v'])[keep].tolist(),'objective':'log_legacy' if variant=='relative' else 'signed_sigma'}
    floor=0 if variant=='relative' else gate.floor_value(y)
    return dict(c=cc,p=p,y=y[keep],sigma=np.abs(y[keep])*pct/100+floor,floor=floor,
                point_seed=gate.seed_for(cell,rep,'point'),mc_seed=gate.seed_for(cell,rep,'mc'),rep=rep)


def execute(source,target):
    # Pickle is a private file/IPC edge between this driver and its GPU subprocess.
    with source.open('rb') as f:prepared,pct=pickle.load(f)
    result={}
    if prepared:
        for path,name in enumerate(PATHS):
            begin=time.perf_counter()
            items=[(a['c'],a['y'],a['sigma'],a['p'],a['point_seed'],0,2500) for a in prepared]
            points=native(items,path)[:,0]
            good=[];mcitems=[];errors={}
            for i,(a,point) in enumerate(zip(prepared,points)):
                if not np.isfinite(point['chi']):
                    errors[i]='nonfinite point fit';continue
                fitted=gate.array(a['c']['p']);fitted[:a['c']['n']]=point['p'][:a['c']['n']]
                ideal,_=gate.model(a['c'],fitted)
                sigma=np.abs(ideal)*pct/100+a['floor']
                if not np.isfinite(ideal).all() or np.any(sigma<=0):
                    errors[i]='invalid MC ideal/sigma';continue
                y=ideal+gate.normal(128,len(ideal),a['mc_seed'])*sigma
                mcitems.append((a['c'],y,sigma,a['p'],a['mc_seed'],5,1500));good.append(i)
            samples=native(mcitems,path) if mcitems else np.empty((0,128),dtype=gate.DT)
            result[name]=dict(points=points,samples=samples,good=good,errors=errors,seconds=time.perf_counter()-begin)
    with target.open('wb') as f:pickle.dump(result,f,protocol=5)


class Replay:
    def __init__(self,point,samples):self.point,self.samples=point,samples
    def fit(self,*args):return self.point.reshape(1)
    def bootstrap(self,*args):return self.samples


def driver(args):
    gate.SEED_TAG=hp.SEED
    dest=RUN/'gpu';dest.mkdir(parents=True,exist_ok=True)
    cs=gate.cases()
    cells=[(c,p,v) for c in cs for p in (.5,1.,3.,5.) for v in ('relative','floor')]
    if args.confirmation:cells=[(cs[0],1.,'floor')];dest=RUN/'gpu-confirmation';dest.mkdir(exist_ok=True)
    if args.name:dest=RUN/args.name;dest.mkdir(exist_ok=True)
    identity=dict(K=args.K,N=128,seed_tag=hp.SEED,cells=len(cells),paths=PATHS,
                  block=args.block,confirmation=args.confirmation,
                  source_sha256={str(p):hashlib.sha256(p.read_bytes()).hexdigest()
                    for p in [Path(__file__),gate.HERE/'closure_gate.py',gate.HERE/'high_power.py',
                              *list((gate.HERE/'gpu').glob('*.cu')),*list((gate.HERE/'gpu').glob('*.cpp')),
                              *list((gate.HERE/'gpu').glob('*.hpp')),gate.HERE/'gpu/build/Release/closure_paths.dll']})
    manifest=dest/'manifest.json'
    if manifest.exists():assert json.loads(manifest.read_text())==identity,'manifest mismatch'
    else:gate.write_json(manifest,identity)
    prefixes={}
    for path in dest.glob('*__*.json'):
        r=json.loads(path.read_text());prefixes[r['cell']]=max(prefixes.get(r['cell'],0),r['last'])
    begin=time.perf_counter()
    for first in range(0,args.K,args.block):
      for c,pct,variant in cells:
        last=min(args.K,first+args.block);cell=f"{c['id']}_noise{pct:g}_{variant}"
        jobfirst=max(first,prefixes.get(cell,0))
        if jobfirst>=last:continue
        stem=f'{cell}__{jobfirst:05d}_{last:05d}'
        receipt=dest/(stem+'.json')
        if receipt.exists():continue
        if time.perf_counter()-begin>args.hours*3600:return
        prepared=[];errors=[];prep_begin=time.perf_counter()
        for rep in range(jobfirst,last):
            try:prepared.append(prepare(c,pct,variant,rep))
            except (ValueError,RuntimeError,KeyError,FloatingPointError) as e:errors.append(dict(replica=rep,error=str(e)))
        source=RUN/(dest.name+'-input.pkl');target=RUN/(dest.name+'-output.pkl')
        with source.open('wb') as f:pickle.dump((prepared,pct),f,protocol=5)
        preparation_s=time.perf_counter()-prep_begin
        label=dest.name+'-execute'
        command=[sys.executable,'-B',str(RUN/'run.py'),'gpu',label,sys.executable,'-B',str(Path(__file__)),'execute',str(source),str(target)]
        process=subprocess.run(command)
        if process.returncode:raise RuntimeError(('GPU subprocess',process.returncode,stem))
        with target.open('rb') as f:raw=pickle.load(f)
        timings={};mismatches={}
        for name in PATHS:
            folder=dest/name;folder.mkdir(exist_ok=True)
            records=[];failed=errors[:]
            if prepared:
                r=raw[name];samples={index:r['samples'][i] for i,index in enumerate(r['good'])}
                timings[name]=r['seconds']
                for i,a in enumerate(prepared):
                    rep=a['rep']
                    try:
                        if i in r['errors']:raise ValueError(r['errors'][i])
                        value=gate.replica(c,pct,variant,rep,0,1,1500,128,Replay(r['points'][i],samples[i]),outer_noise=hp.iid)
                        value['replica']=rep;records.append(value)
                    except (ValueError,RuntimeError,KeyError,FloatingPointError) as e:failed.append(dict(replica=rep,error=str(e)))
                if name in ('persistent','handoff'):
                    base=raw['fp64']
                    common=sorted(set(r['good'])&set(base['good']))
                    aa={index:r['samples'][i] for i,index in enumerate(r['good'])}
                    bb={index:base['samples'][i] for i,index in enumerate(base['good'])}
                    mismatches[name]=sum(not np.array_equal(aa[i],bb[i]) for i in common)
            if records:gate.save_npz(folder/(stem+'.npz'),records)
            gate.write_json(folder/(stem+'.json'),dict(cell=cell,first=jobfirst,last=last,records=len(records),errors=failed,seconds=timings.get(name,0)))
        gate.write_json(receipt,dict(cell=cell,first=jobfirst,last=last,prepared=len(prepared),preparation_s=preparation_s,path_seconds=timings,MC_populations_differ_from_fp64=mismatches))
        gate.write_json(dest/'progress.json',dict(elapsed_s=time.perf_counter()-begin,cell=cell,first=jobfirst,last=last))
        source.unlink();target.unlink()
        print(stem,timings,mismatches,flush=True)


def check():
    gate.SEED_TAG=hp.SEED
    assert C.sizeof(Input)==104
    items=[]
    for c in gate.cases()[:3]:
        a=prepare(c,1,'floor',0)
        ideal,_=gate.model(a['c']);s=np.abs(ideal)*.01+a['floor']
        y=ideal+gate.normal(129,len(ideal),a['mc_seed'])*s
        items.append((a['c'],y,s,a['p'],a['mc_seed'],5,1500))
    ref=native(items,0)
    for path in (1,4):
        value=native(items,path)
        assert value.tobytes()==ref.tobytes(),('state parity',PATHS[path])
    for path in (2,3):
        value=native(items,path)
        assert np.isfinite(value['p']).all() and np.isfinite(value['chi']).all(),PATHS[path]
    for i,(c,y,s,p,seed,perturb,limit) in enumerate(items):
        cpu=gate.fit(c,y,s,p,seed,perturb,0,1,limit)
        assert cpu.tobytes()==ref[i].tobytes(),('CPU parity',c['id'])
    # Different layouts per launch, remainder population and forced completion fallback.
    short=[(*item[:-1],2) for item in items]
    ref=native(short,0)
    assert native(short,1).tobytes()==ref.tobytes()
    assert native(short,4).tobytes()==ref.tobytes()
    print('PASS: full production FP64 CPU/GPU, persistent and handoff byte parity; FP32/warp finite; fallback/remainder/layouts')


if __name__=='__main__':
    if len(sys.argv)>1 and sys.argv[1]=='execute':execute(Path(sys.argv[2]),Path(sys.argv[3]));raise SystemExit()
    p=argparse.ArgumentParser();p.add_argument('action',choices=['check','run'])
    p.add_argument('--K',type=int,default=128);p.add_argument('--block',type=int,default=64)
    p.add_argument('--hours',type=float,default=2.);p.add_argument('--confirmation',action='store_true')
    p.add_argument('--name')
    args=p.parse_args()
    assert 3<=args.K<=8192 and 1<=args.block<=256 and args.hours>0
    assert args.name is None or args.name and all(c.isalnum() or c in '-_' for c in args.name)
    if args.action=='check':check()
    else:driver(args)
