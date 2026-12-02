"""One confirmation run at a time; build-lock and shared GPU mutex both held."""
import os
os.environ['MSYS2_ARG_CONV_EXCL']='*'
import subprocess
import time
import json
import campaign as c
import numpy as np

def main():
    mutex=c.STUDIO/'tools/agents/gpu.lock.d'
    for case in [c.fixtures()[0],c.fixtures()[13],c.fixtures()[15],*c.fixtures()[-3:]]:
        n=257;y,s=c.noise(case,n,1,12731);starts=c.starts(case,n,1720)
        inp=c.RUN/f'gpu-{case["id"]}.bin';out=inp.with_suffix('.results.bin')
        with inp.open('wb') as f:
            np.array([case['model'],case['n'],len(case['v']),n,int(case['objective']=='signed_sigma')],dtype='<i4').tofile(f)
            for a in [[case['T']],case['p'],case['lo'],case['hi'],case['v'],y,np.broadcast_to(s,y.shape),starts]:np.asarray(a,dtype='<f8').tofile(f)
        while True:
            try:mutex.mkdir();break
            except FileExistsError:time.sleep(1)
        (mutex/'owner.txt').write_text(f'lmtune1 {os.getpid()}')
        command=['D:/Aplications/Git/Git/usr/bin/bash.exe',str(c.STUDIO/'tools/agents/build-lock.sh'),str(c.HERE/'build/Release/gpu_confirm.exe'),str(inp),str(out)]
        try:
            with (c.RUN/f'gpu-{case["id"]}.log').open('w') as f:r=subprocess.run(command,stdout=f,stderr=subprocess.STDOUT)
            c.dump(c.RUN/f'gpu-{case["id"]}-receipt.json',dict(command=command,exit=r.returncode,samples=n))
            if r.returncode:raise RuntimeError(('GPU check failed',case['id']))
        finally:
            (mutex/'owner.txt').unlink();mutex.rmdir()
        # Compare actual CUDA outputs with the AVX2 CPU path used for the map.
        dtype=np.dtype([(k,v) if not shape else (k,v,shape) for k,v,shape in [('p','<f8',(8,)),('chi','<f8',()),('gradient','<f8',()),('change','<f8',()),('step','<f8',()),('iterations','<i4',()),('status','<i4',())]])
        gpu=np.fromfile(out,dtype=dtype).reshape(n,2);report=[]
        for i,method in enumerate((0,12)):
            cpu,_=c.fit(case,y,s,starts,method)
            report.append(dict(method=c.METHODS[method],status_mismatch=int(np.sum(cpu['status']!=gpu[:,i]['status'])),iteration_mismatch=int(np.sum(cpu['iterations']!=gpu[:,i]['iterations'])),max_parameter_relative=float(np.max(np.abs(cpu['p'][:,:case['n']]-gpu[:,i]['p'][:,:case['n']])/np.maximum(np.abs(cpu['p'][:,:case['n']]),1e-300))),max_chi_relative=float(np.max(np.abs(cpu['chi']-gpu[:,i]['chi'])/np.maximum(np.abs(cpu['chi']),1e-300)))))
        c.dump(c.RUN/f'gpu-{case["id"]}-avx2.json',report)
        print('GPU confirmed',case['id'],flush=True)
if __name__=='__main__':main()
