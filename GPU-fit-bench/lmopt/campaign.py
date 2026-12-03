"""CPU experiment; only check/timing modes are tests requiring build-lock."""
import os
os.environ.update(OPENBLAS_NUM_THREADS='1', OMP_NUM_THREADS='1', MKL_NUM_THREADS='1')
import sys
sys.dont_write_bytecode=True
from pathlib import Path
import ctypes as C
import hashlib
import json
import time
import argparse
import numpy as np
from scipy import stats

HERE=Path(__file__).resolve().parent
STUDIO=HERE.parents[2]
RUN=STUDIO/'tools/agents/runs/lmopt1'
OLD=STUDIO/'tools/agents/runs/lmtune1'
sys.path.insert(0,str(HERE/'../lmtune'))
import campaign as old
DT=old.DT if 'cert_ms' in old.DT.names else np.dtype(old.DT.descr+[('cert_ms','<f8'),('ratio','<f8'),('pred','<f8'),('gnstep','<f8'),('cert_attempt','<i4'),('cert_pass','<i4')])
METHODS={0:'LM425',1:'guarded',2:'VARPRO_analytic'}
LIB=None

def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def library():
    global LIB
    if LIB is None:
        LIB=C.CDLL(str(HERE/'build/Release/lmopt.dll'))
        ptr=np.ctypeslib.ndpointer(dtype=np.float64,flags='C_CONTIGUOUS')
        LIB.batch.argtypes=[C.c_int]*5+[ptr]*3+[C.c_double]+[ptr]*4+[C.c_int]*3+[C.c_void_p]
        LIB.batch.restype=C.c_int
        LIB.evaluate.argtypes=[C.c_int]*3+[ptr,C.c_double,ptr,ptr,ptr]
        LIB.evaluate.restype=C.c_int
        LIB.reduced.argtypes=[C.c_int]*3+[ptr]*3+[C.c_double]+[ptr]*7
        LIB.closure_batch.argtypes=[C.c_int]*5+[ptr]*4+[C.c_double]+[ptr]*3+[C.c_uint64,C.c_double]+[C.c_int]*3+[C.c_void_p]
        LIB.closure_noise.argtypes=[C.c_int,C.c_int,C.c_uint64,ptr]
        LIB.closure_model=LIB.evaluate
    return LIB

old.library=library
old.DT=DT
old.METHODS=METHODS
model,fit,noise,starts,array=old.model,old.fit,old.noise,old.starts,old.array
dump,savecsv=old.dump,old.savecsv

def cases():return old.grid()+old.fixtures()+json.loads((OLD/'matched-cases.json').read_text())
def gatecases():
    stress=[c for c in old.grid() if c['slice']=='Rs_Rsh' and (c['p'][2],c['p'][3]) in ((1e-8,1e7),(1.,1e15))]
    result=old.fixtures()+json.loads((OLD/'matched-cases.json').read_text())+stress
    assert len(result)==41
    return result

def manifest(dest,kind,config):
    dest.mkdir(parents=True,exist_ok=True)
    files=[HERE/x for x in ('campaign.py','prepare.py','bench.cpp','CMakeLists.txt','build/Release/lmopt.dll')]+list((HERE/'build').glob('*.hpp'))
    value=dict(kind=kind,config=config,sha256={str(p):sha(p) for p in files})
    value=json.loads(json.dumps(value))
    path=dest/'manifest.json'
    if path.exists():assert json.loads(path.read_text())==value,('manifest mismatch',dest)
    else:dump(path,value)

def reduced(c,y,s,p):
    q=3 if c['n']==4 else 4;r=np.empty(len(y));J=np.empty((len(y),q));projected=np.zeros(8)
    code=library().reduced(c['model'],c['n'],len(y),array(c['p']),array(c['lo']),array(c['hi']),c['T'],array(c['v']),array(y),array(s),array(p),r,J,projected)
    if code:raise RuntimeError(('reduced',code,c['id']))
    return r,J,projected

def counterexamples():
    lookup={c['id']:c for c in cases()};rows=[]
    for folder,N,seed,startseed in [('gate',20000,93124,713),('spot30k',30000,82731,82023)]:
      for path in sorted((OLD/folder).glob('*.npz')):
        with np.load(path) as z:
            a,b=z['stationarity'],z['LM425'];bad=np.flatnonzero(a['chi']>b['chi']*(1+1e-8))
            if not len(bad):continue
            name,pct=path.stem.rsplit('_noise',1);c=lookup[name];y,s=noise(c,N,float(pct),seed);p=starts(c,N,startseed)
            guarded,_=fit(c,y[bad],s,p[bad],1)
            for pos,i in enumerate(bad):
                endpoint=a['p'][i];values,J=model(c,endpoint);sc=np.maximum(np.abs(endpoint[:c['n']]),np.maximum(np.abs(c['p'][:c['n']])*1e-12,1e-30))
                if c['n']==7:sc[6]=max(abs(c['p'][6]),1e-12)
                if abs(endpoint[2])<abs(c['p'][2])*1e-6:sc[2]=abs(c['p'][2])
                rel=J/s[:,None]*sc;U,S,V=np.linalg.svd(rel,full_matrices=False);rr=(values-y[i])/s
                delta=-V.T@((U.T@rr)/S);pred=float(np.sum((U.T@rr)**2))
                rows.append(dict(source=folder,case=name,sample=int(i),noise=float(pct),chi425=float(b['chi'][i]),chi_early=float(a['chi'][i]),relative_increase=float(a['chi'][i]/b['chi'][i]-1),rank_ratio=float(S[-1]/S[0]),bound=old.diagnostic(c,endpoint,s,y[i])['bound'],weak_direction={k:float(v) for k,v in zip(old.NAMES[:c['n']],V[-1])},GN_predicted=pred,GN_step=float(np.max(abs(delta))),guarded_chi=float(guarded['chi'][pos]),guarded_iterations=int(guarded['iterations'][pos]),certificate_pass=int(guarded['cert_pass'][pos]),cause='rank-deficient relative J; projected gradient hides weak-direction descent'))
    assert len(rows)==9 and all(r['rank_ratio']<1e-8 and r['certificate_pass']==0 and r['guarded_chi']<=r['chi425']*(1+1e-8) for r in rows)
    dump(RUN/'counterexamples.json',rows);savecsv(RUN/'counterexamples.csv',[{k:v for k,v in r.items() if k!='weak_direction'} for r in rows])
    print('PASS: all9 counterexamples rejected by guard; original425 cost recovered',flush=True)

def check():
    assert DT.itemsize==176
    source=C.CDLL(str(HERE/'../lmtune/build/Release/lmtune.dll'));source.batch.argtypes=library().batch.argtypes
    originalDT=np.dtype(DT.descr[:-6]);assert originalDT.itemsize==136
    for c in old.fixtures():
        y,s=noise(c,17,1);p=starts(c,17);a,_=fit(c,y,s,p)
        ref=np.zeros(17,dtype=originalDT)
        assert source.batch(c['model'],c['n'],len(s),17,int(c['objective']=='signed_sigma'),array(c['p']),array(c['lo']),array(c['hi']),c['T'],array(c['v']),array(y),array(np.broadcast_to(s,y.shape)),p,15,2,300,ref.ctypes.data)==0
        for field in ('p','chi','gradient','change','step','iterations','status'):assert a[field].tobytes()==ref[field].tobytes(),(c['id'],field,'product parity')
    checks=[]
    for c in old.fixtures()[-3:]:
      for active in (False,True):
        y,s=noise(c,1,1);y=y[0];cc=dict(c)
        if active:
            cc={**c,'lo':list(c['lo']),'hi':list(c['hi'])};cc['lo'][3]=c['p'][3]*.9999;cc['hi'][3]=c['p'][3]*1.0001
            if c['n']==7:cc['lo'][6]=c['p'][6]*.9999;cc['hi'][6]=c['p'][6]*1.0001
        r,J,pp=reduced(cc,y,s,c['p'])
        for col,j in enumerate([0,1,2]+([4] if c['n']>4 else [])):
            h=max(abs(c['p'][j])*2e-5,1e-20);plus=np.array(c['p']);minus=plus.copy();plus[j]+=h;minus[j]-=h
            rp,_,pplus=reduced(cc,y,s,plus);rm,_,pminus=reduced(cc,y,s,minus)
            num=(rp-rm)/(2*h);error=np.linalg.norm(num-J[:,col])/max(np.linalg.norm(num),1e-30)
            assert error<3e-4,(c['id'],active,j,error)
            checks.append(dict(case=c['id'],active=active,column=j,relative_error=error))
        a,_=fit(cc,y,s,starts(cc,1,pct=0),2)
        assert np.isfinite(a['chi']).all() and (a['p'][0,:c['n']]>=cc['lo']).all() and (a['p'][0,:c['n']]<=cc['hi']).all()
    dump(RUN/'derivative-checks.json',checks)
    c=old.fixtures()[-1];y,s=noise(c,3,1,93124)
    p=[1.18670384e-10,1.51755529,9.72679765,1.83115138e5,.1,1e15,1.03673758e-5]
    _,_,projected=reduced(c,y[2],s,p)
    assert projected[5]==c['hi'][5],('active conductance must restore exact physical bound',projected[5])
    try:fit(c,y,np.zeros_like(s),starts(c,3),1)
    except RuntimeError:pass
    else:raise AssertionError('zero sigma must fail at binding boundary')
    counterexamples()
    print('PASS: product425 bit parity; exact reduced J interior/bounds; finite/bounded candidates',flush=True)

def cells(mode,partition=0,partitions=1):
    cs=cases() if mode=='screen' else gatecases();N=64 if mode=='screen' else 20000
    seeds=[(912,713)] if mode=='screen' else [(93124,713),(82731,82023)]
    dest=RUN/mode;manifest(dest,mode,dict(N=N,seeds=seeds,cases=cs,noise=[.5,1,3,5],limit=300,threads=6))
    for cell,(c,pct) in enumerate((c,pct) for c in cs for pct in (.5,1,3,5)):
      if cell%partitions!=partition:continue
      for seed,startseed in seeds:
        stem=f'{c["id"]}_noise{pct:g}_seed{seed}';path=dest/(stem+'.npz');meta=path.with_suffix('.json')
        if meta.exists():continue
        y,s=noise(c,N,pct,seed);p=starts(c,N,startseed);outputs={};rows=[]
        ref,wall=fit(c,y,s,p,0);outputs['LM425']=ref
        for method in (0,1,2):
            if method==2 and c['objective']!='signed_sigma':continue
            a,ms=(ref,wall) if method==0 else fit(c,y,s,p,method)
            outputs[METHODS[method]]=a
            row=old.summary(c,pct,method,a,ms,ref,s,y)
            row.update(seed=seed,certificate_attempts=int(a['cert_attempt'].sum()),certificate_passes=int(a['cert_pass'].sum()),certificate_ms=float(a['cert_ms'].sum()),certificate_us_per_fit=float(a['cert_ms'].mean()*1000),contract=bool(row['distribution_gate'] and row['chi_worse']==0))
            rows.append(row)
        with path.with_suffix('.tmp').open('wb') as f:np.savez_compressed(f,**outputs)
        path.with_suffix('.tmp').replace(path);dump(meta,rows)
        print(mode,cell+1,len(cs)*4,seed,c['id'],[(r['method'],r['chi_worse'],r['contract']) for r in rows],flush=True)

def timing():
    rows=[];lookup={c['id']:c for c in cases()}
    for case in ('truth_4p','truth_6p','truth_7p','matched_HZB_T306_6p'):
        c=lookup[case];N=1024;y,s=noise(c,N,1,472915);p=starts(c,N,618201)
        for method in METHODS:fit(c,y,s,p,method)
        for series in ('first','confirmation'):
          for rep in range(5):
            for method in ((0,1,2,0) if rep%2==0 else (0,2,1,0)):
                a,ms=fit(c,y,s,p,method);rows.append(dict(case=case,series=series,rep=rep,method=METHODS[method],wall_ms=ms,cert_ms=float(a['cert_ms'].sum()),cert_attempts=int(a['cert_attempt'].sum()),cert_passes=int(a['cert_pass'].sum()),median_iter=float(np.median(a['iterations'])),p95_iter=float(np.quantile(a['iterations'],.95)),stationary=float(np.mean(a['status']==1)),samples=N))
        print('timing',case,flush=True)
    savecsv(RUN/'timing.csv',rows)

if __name__=='__main__':
    RUN.mkdir(parents=True,exist_ok=True)
    p=argparse.ArgumentParser();p.add_argument('mode',choices=['check','counterexamples','screen','gate','timing']);p.add_argument('--partition',type=int,default=0);p.add_argument('--partitions',type=int,default=1);args=p.parse_args()
    if args.mode in ('screen','gate'):cells(args.mode,args.partition,args.partitions)
    else:globals()[args.mode]()
