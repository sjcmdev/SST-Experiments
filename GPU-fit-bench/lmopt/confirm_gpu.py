"""GPU confirms endpoint model/J only; does not claim a CUDA solver or throughput."""
import os
os.environ.update(MSYS2_ARG_CONV_EXCL='*',OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1')
import sys
sys.dont_write_bytecode=True
import subprocess
import time
import numpy as np
from pathlib import Path
import importlib.util
spec=importlib.util.spec_from_file_location('lmopt_gpu_experiment',Path(__file__).with_name('campaign.py'))
mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)

def main():
    cases=mod.old.fixtures()[-3:]+[c for c in mod.cases() if c['id'] in ('matched_HZB_T181_6p','matched_HZB_T306_6p','matched_HZB_T330_4p')]
    rows=[]
    for c in cases:
        y,s=mod.noise(c,129,1,719032);p=mod.starts(c,129,132910);fits=[mod.fit(c,y,s,p,m)[0] for m in (0,1,2)]
        endpoints=np.concatenate([a['p'] for a in fits]);inp=mod.RUN/f'gpu-{c["id"]}.bin';out=inp.with_suffix('.output.bin')
        with inp.open('wb') as f:
            np.asarray([c['model'],c['n'],len(c['v']),len(endpoints)],dtype='<i4').tofile(f)
            for value in ([c['T']],c['v'],endpoints):np.asarray(value,dtype='<f8').tofile(f)
        mutex=mod.STUDIO/'tools/agents/gpu.lock.d'
        while True:
            try:mutex.mkdir();break
            except FileExistsError:time.sleep(1)
        (mutex/'owner.txt').write_text(f'lmopt1 {os.getpid()}')
        command=['D:/Aplications/Git/Git/usr/bin/bash.exe',str(mod.STUDIO/'tools/agents/build-lock.sh'),str(mod.HERE/'build/Release/gpu_confirm.exe'),str(inp),str(out)]
        try:
            with (mod.RUN/f'gpu-{c["id"]}.log').open('w') as f:result=subprocess.run(command,stdout=f,stderr=subprocess.STDOUT)
        finally:
            (mutex/'owner.txt').unlink();mutex.rmdir()
        if result.returncode:raise RuntimeError(('GPU failed',c['id'],result.returncode))
        data=np.fromfile(out,dtype='<f8').reshape(len(endpoints),len(c['v']),8)
        for i,method in enumerate(mod.METHODS.values()):
            segment=data[i*129:(i+1)*129];pred,J=mod.model(c,endpoints[i*129]);assert np.array_equal(pred,segment[0,:,0]) and np.array_equal(J,segment[0,:,1:c['n']+1])
            chi=np.sum(((segment[:,:,0]-y)/s)**2,axis=1);rel=np.max(np.abs(chi-fits[i]['chi'])/np.maximum(np.abs(fits[i]['chi']),1e-300));assert rel<1e-12
            rows.append(dict(case=c['id'],method=method,endpoints=129,max_chi_relative=float(rel),model_J_bitwise=True,scope='endpoint current and physical J; CPU candidate solver'))
        mod.dump(mod.RUN/'gpu-confirmation.json',rows);print('GPU endpoints confirmed',c['id'],flush=True)

if __name__=='__main__':main()
