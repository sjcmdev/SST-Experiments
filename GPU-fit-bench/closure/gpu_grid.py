"""One fixed K64 full-grid screen: four same-noise cells per typed GPU batch."""
import os
os.environ.update(OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',MKL_NUM_THREADS='1')
import sys
sys.dont_write_bytecode=True
import hashlib
import json
import pickle
import subprocess
import time
from pathlib import Path
import numpy as np
import closure_gate as gate
import high_power as hp
import gpu_paths as gp

RUN=hp.RUN


def main():
    gate.SEED_TAG=hp.SEED
    dest=RUN/'gpu';dest.mkdir(exist_ok=True)
    cases=gate.cases()
    manifest=dict(K=64,N=128,cells=200,paths=gp.PATHS,seed_tag=hp.SEED,cells_per_launch=4,
                  source_sha256={str(p):hashlib.sha256(p.read_bytes()).hexdigest()
                    for p in (Path(__file__),Path(gp.__file__),Path(hp.__file__),Path(gate.__file__),gate.HERE/'gpu/build/Release/closure_paths.dll')})
    target=dest/'manifest.json'
    if target.exists():assert json.loads(target.read_text())==manifest
    else:gate.write_json(target,manifest)
    begin=time.perf_counter();completed=0
    for pct in (.5,1.,3.,5.):
      cells=[(c,variant) for c in cases for variant in ('relative','floor')]
      for first in range(0,len(cells),4):
        batch=cells[first:first+4]
        receipts=[dest/(f"{c['id']}_noise{pct:g}_{v}__00000_00064.json") for c,v in batch]
        if all(p.exists() for p in receipts):completed+=len(batch);continue
        prepared=[];jobs=[];prep_begin=time.perf_counter()
        for c,variant in batch:
            indices=[];errors=[]
            for rep in range(64):
                try:
                    a=gp.prepare(c,pct,variant,rep);indices.append(len(prepared));prepared.append(a)
                except (ValueError,RuntimeError,KeyError,FloatingPointError) as e:errors.append(dict(replica=rep,error=str(e)))
            jobs.append((c,variant,indices,errors))
        assert len(prepared)<=256 and len(jobs)<=4
        source=RUN/'gpu-grid-input.pkl';output=RUN/'gpu-grid-output.pkl'
        with source.open('wb') as f:pickle.dump((prepared,pct),f,protocol=5)
        prep_s=time.perf_counter()-prep_begin
        command=[sys.executable,'-B',str(RUN/'run.py'),'gpu','gpu-grid-execute',sys.executable,'-B',str(Path(gp.__file__)),'execute',str(source),str(output)]
        assert subprocess.run(command).returncode==0,'GPU batch failed; prior cells preserved'
        with output.open('rb') as f:raw=pickle.load(f)
        mappings={name:{index:r['samples'][i] for i,index in enumerate(r['good'])} for name,r in raw.items()}
        for c,variant,indices,errors in jobs:
            cell=f"{c['id']}_noise{pct:g}_{variant}";stem=cell+'__00000_00064';parity={}
            for name in gp.PATHS:
                folder=dest/name;folder.mkdir(exist_ok=True);records=[];failed=errors[:]
                if prepared:
                    r=raw[name]
                    for i in indices:
                        rep=prepared[i]['rep']
                        try:
                            if i in r['errors']:raise ValueError(r['errors'][i])
                            value=gate.replica(c,pct,variant,rep,0,1,1500,128,gp.Replay(r['points'][i],mappings[name][i]),outer_noise=hp.iid)
                            value['replica']=rep;records.append(value)
                        except (ValueError,RuntimeError,KeyError,FloatingPointError) as e:failed.append(dict(replica=rep,error=str(e)))
                    if name in ('persistent','handoff'):
                        common=set(indices)&set(mappings[name])&set(mappings['fp64'])
                        parity[name]=sum(not np.array_equal(mappings[name][i],mappings['fp64'][i]) for i in common)
                if records:gate.save_npz(folder/(stem+'.npz'),records)
                gate.write_json(folder/(stem+'.json'),dict(cell=cell,first=0,last=64,records=len(records),errors=failed,seconds=raw[name]['seconds']/len(jobs) if prepared else 0))
            # Timing belongs to the mixed-cell batch; allocation across cells is only accounting.
            gate.write_json(dest/(stem+'.json'),dict(cell=cell,first=0,last=64,prepared=len(indices),MC_populations_differ_from_fp64=parity))
        completed+=len(jobs)
        receipt=dict(noise=pct,first_cell=first,cells=[f"{c['id']}_noise{pct:g}_{v}" for c,v in batch],preparation_s=prep_s,path_seconds={name:r['seconds'] for name,r in raw.items()})
        gate.write_json(dest/(f'batch-noise{pct:g}-{first:02d}.json'),receipt)
        gate.write_json(dest/'progress.json',dict(elapsed_s=time.perf_counter()-begin,completed_cells=completed,target_cells=200))
        source.unlink();output.unlink()
        print(completed,receipt,flush=True)
    assert completed==200
    gate.write_json(dest/'campaign-receipt.json',dict(wall_s=time.perf_counter()-begin,completed_cells=completed,K=64,N=128))


if __name__=='__main__':main()
