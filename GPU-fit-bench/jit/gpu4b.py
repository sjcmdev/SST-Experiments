"""G4b measurements. Every invocation touching CUDA runs through build-lock.sh."""
import argparse
import ctypes as C
import json
from pathlib import Path
import re
import statistics as stats
import subprocess
import sys
import tempfile
import time

import numpy as np
from model import ROOT, source, split_source
from runtime import CUDA, GPU, OPTIONS, cached_module, cache_identity, digest
from test_jit import case, same_fit

BUILD = ROOT/'build'


def minimal(text):
    # The original RTC branch already excludes all host headers.
    return text[:text.index('#else')] + '#endif\n' + text[text.index('enum class GpuModelType'):]


def attributes(cuda, functions):
    out = {}
    for name, fn in functions.items():
        values = {}
        for label, attr in [('registers', 4), ('local_bytes_per_thread', 3), ('binary_version', 6)]:
            n = C.c_int(); cuda.check(cuda.cuFuncGetAttribute(C.byref(n), attr, fn)); values[label] = n.value
        out[name] = values
    return out


def fit_pair(cuda, desc, module, functions, samples, reps, save=None):
    reference = GPU(cuda, desc, BUILD/'builtin.cubin')
    candidate = GPU.__new__(GPU)
    from runtime import layout
    candidate.cuda, candidate.desc, candidate.layout = cuda, desc, layout(desc)
    candidate.module, candidate.functions, candidate.resident = module, functions, True
    v, ideal, seed, pct, fraction = case(desc)
    y = reference.noisy(ideal, samples, seed, fraction)
    start = time.perf_counter(); candidate.fit(v, y[:1], seed, pct)
    first_ms = (time.perf_counter()-start)*1000
    first_launch = cuda.last_launch.copy()
    reference.fit(v, y[:1], seed, pct)
    times, refs = [], []
    for rep in range(reps):
        if rep % 2:
            b, bm = reference.fit(v,y,seed,pct); a, am = candidate.fit(v,y,seed,pct)
        else:
            a, am = candidate.fit(v,y,seed,pct); b, bm = reference.fit(v,y,seed,pct)
        parity = same_fit(a,b,candidate.layout.n_free)
        assert parity['bitwise'], parity
        times.append(am); refs.append(bm)
    p = [p['value'] for p in desc['parameters']]
    ai, aj = candidate.evaluate(v,p); bi,bj = reference.evaluate(v,p)
    free = [i for i,p in enumerate(desc['parameters']) if p['free']]
    assert ai.tobytes() == bi.tobytes() and aj[:,free].tobytes() == bj[:,free].tobytes()
    if save: np.savez_compressed(save,jit=a,builtin=b)
    reference.close()
    return dict(samples=samples, repetitions=reps, first_fit_including_allocations_ms=first_ms,
                first_launch=first_launch,
                jit_ms=stats.median(times), builtin_ms=stats.median(refs),
                ratio=stats.median(times)/stats.median(refs), parity=parity,
                jit_times_ms=times,builtin_times_ms=refs)


def variants(desc):
    text = source(desc, outline=False)
    base = [('whole',text,OPTIONS,None), ('minimal',minimal(text),OPTIONS,None),
            ('default-device',minimal(text),OPTIONS+['--device-as-default-execution-space'],None)]
    for std in ('c++11','c++14','c++20'):
        base.append((std,minimal(text),[x if not x.startswith('--std=') else '--std='+std for x in OPTIONS],None))
    base.append(('lto',split_source(desc)[1],OPTIONS+['-dlto'],BUILD/'lm_lto.fatbin'))
    for n in (64,80):
        base.append((f'reg{n}',text,OPTIONS+[f'--maxrregcount={n}'],None))
    # shortcut: guard-log probes T181's DAG indices; use an AST rewrite if it wins.
    guarded = text.replace('(expression_2*expression_18)', '(u==0?0:expression_2*mlog(fabs(u),true))')
    base.append(('guard-log',guarded,OPTIONS,None))
    base.append(('force-inline',text.replace('HD inline double current(', 'HD __forceinline__ double current('),OPTIONS,None))
    base.append(('runtime-temperature',text.replace('const double* p,double,double* jac', 'const double* p,double runtime_T,double* jac').replace(
        f'constexpr double T={repr(float(desc["T_K"]))};', 'double T=runtime_T;'),OPTIONS,None))
    base.append(('noinline-current',text.replace('HD inline double current(', 'HD __noinline__ double current('),OPTIONS,None))
    base.append(('noinline-math',re.sub(r'HD inline double (shared_(?:log|exp)\()',
        r'HD __noinline__ double \1',text),OPTIONS,None))
    return base


def screen(models, args):
    cuda=CUDA(); desc=models[0]; rows=[]
    ref=GPU(cuda,desc,BUILD/'builtin.cubin')
    info=dict(device=cuda.device_name,driver=cuda.driver_version,nvrtc=cuda.version,init_ms=cuda.init_ms,
              builtin=attributes(cuda,ref.functions)); ref.close()
    for name,text,options,lto in variants(desc):
        if args.variant and name!=args.variant: continue
        measurements=[]
        for rep in range(args.reps):
            t=time.perf_counter(); blob=cuda.compile(text,options)
            if lto: blob=cuda.link(blob,lto.read_bytes())
            measurements.append(dict(total_ms=(time.perf_counter()-t)*1000,**cuda.last_compile))
        path=BUILD/f'gpu4b-{name}.cubin'; path.write_bytes(blob)
        module,functions=cuda.load(blob)
        row=dict(variant=name,options=options,source_bytes=len(text.encode()),compile_runs=measurements,
                 source_sha256=digest(text.encode()),
                 compile_ms=stats.median(x['total_ms'] for x in measurements),attributes=attributes(cuda,functions))
        row['fit']=fit_pair(cuda,desc,module,functions,args.samples,args.fit_reps)
        cuda.check(cuda.cuModuleUnload(module))
        if not lto:
            cuda.compile(text, options+['--ptxas-options=-v'])
            row['ptxas_log'] = cuda.compile_log
        else: row['ptxas_log'] = cuda.link_log
        rows.append(row)
        print(json.dumps(dict(variant=name,compile_ms=row['compile_ms'],ratio=row['fit']['ratio'],
                              bitwise=row['fit']['parity']['bitwise'])),flush=True)
        (BUILD/f'gpu4b-screen{("-"+args.variant) if args.variant else ""}.json').write_text(json.dumps(dict(info=info,variants=rows),indent=2))


def selected(desc, variant):
    if variant=='final': return source(desc),OPTIONS,None
    return next(x[1:] for x in variants(desc) if x[0]==(variant or 'whole'))


def cache_measure(models,args):
    rows=[]
    for desc in models:
        cuda=CUDA(); cold=[]; warm=[]; resident=[]; reads=[]; misses=[]
        base,options,lto=selected(desc,args.variant)
        with tempfile.TemporaryDirectory(dir=BUILD,prefix='gpu4b-cache-') as directory:
            for rep in range(5):
                text=base+f'\n// gpu4b {rep}\n'
                command=[sys.executable,__file__,'probe','--model',desc['id'],'--cache',directory,'--suffix',str(rep)]
                if args.variant: command += ['--variant',args.variant]
                child=subprocess.run(command+['--miss'],capture_output=True,text=True,check=True)
                cold_miss=json.loads(child.stdout)
                # A fresh process hashes once; first disk hit includes the first module load.
                # Use a model description carrying the same harmless suffix via --suffix.
                child=subprocess.run(command,capture_output=True,text=True,check=True)
                cold.append(dict(compile=cold_miss,**json.loads(child.stdout)))
                path=Path(directory)/(cold_miss['timing']['key']+'.cubin')
                begin=time.perf_counter(); entry=path.read_bytes(); read=time.perf_counter()
                header,blob=entry.split(b'\n',1); meta=json.loads(header)
                assert meta['sha256']==digest(blob)
                validated=time.perf_counter(); module,_=cuda.load(blob)
                reads.append(dict(read_ms=(read-begin)*1000,validate_ms=(validated-read)*1000,
                    total_ms=(time.perf_counter()-begin)*1000,**cuda.last_load))
                cuda.check(cuda.cuModuleUnload(module))
                text += '\n// warm\n'
                module,_,miss=cached_module(cuda,text,directory,options,lto); cuda.check(cuda.cuModuleUnload(module)); misses.append(miss)
                module,_,hit=cached_module(cuda,text,directory,options,lto); cuda.check(cuda.cuModuleUnload(module)); warm.append(hit)
                module,_,_=cached_module(cuda,text,directory,options,lto,resident=True)
                for repeat in range(5):
                    _,_,hit=cached_module(cuda,text,directory,options,lto,resident=True); resident.append(hit)
                cuda.clear_modules()
            requests=[]
            for rep in range(6):
                # The public experimental constructor supports whole/LTO. Other variants are screens only.
                gpu=GPU(cuda,desc,cache=directory,options=options,lto=lto)
                requests.append(gpu.timing); gpu.close()
            cuda.clear_modules()
        row=dict(case=desc['id'],cold=cold,warm=warm,resident=resident,requests=requests,read_bytes=reads,warm_compile=misses)
        rows.append(row); (BUILD/f'gpu4b-cache-{args.variant or "whole"}.json').write_text(json.dumps(rows,indent=2))
        print(json.dumps(dict(case=desc['id'],cold_hit_ms=stats.median(x['runs'][0]['elapsed_ms'] for x in cold),
              warm_hit_ms=stats.median(x['elapsed_ms'] for x in warm),resident_ms=stats.median(x['elapsed_ms'] for x in resident))),flush=True)


def full(models,args):
    cuda=CUDA(); rows=[]
    for desc in models:
        if 'case_file' not in desc: continue
        text,options,lto=selected(desc,args.variant)
        blob=cuda.compile(text,options)
        if lto: blob=cuda.link(blob,lto.read_bytes())
        module,functions=cuda.load(blob)
        saved=BUILD/f'gpu4b-{args.variant or "whole"}-{desc["id"]}-{args.samples}.npz'
        row=dict(case=desc['id'],attributes=attributes(cuda,functions),
                 **fit_pair(cuda,desc,module,functions,args.samples,args.fit_reps,saved))
        if desc is models[0]:
            baseline=cuda.compile(source(desc,outline=False),OPTIONS)
            bm,bf=cuda.load(baseline)
            row['whole_program']=fit_pair(cuda,desc,bm,bf,args.samples,args.fit_reps,
                BUILD/f'gpu4b-baseline-{desc["id"]}-{args.samples}.npz')
            cuda.check(cuda.cuModuleUnload(bm))
        rows.append(row); print(json.dumps(row),flush=True)
        cuda.check(cuda.cuModuleUnload(module))
        (BUILD/f'gpu4b-full-{args.variant or "whole"}.json').write_text(json.dumps(rows,indent=2))


def main():
    parser=argparse.ArgumentParser(); parser.add_argument('mode',choices=['screen','cache','probe','full'])
    parser.add_argument('--reps',type=int,default=5); parser.add_argument('--fit-reps',type=int,default=3)
    parser.add_argument('--samples',type=int,default=20000); parser.add_argument('--variant')
    parser.add_argument('--cache',type=Path); parser.add_argument('--model'); parser.add_argument('--suffix',default='')
    parser.add_argument('--miss',action='store_true')
    args=parser.parse_args(); models=json.loads((BUILD/'generated/models.json').read_text())
    if args.mode=='screen': screen(models,args)
    elif args.mode=='cache': cache_measure(models,args)
    elif args.mode=='full':
        full(models,args)
        cache_measure(models,args)
    else:
        desc=next(x for x in models if x['id']==args.model)
        cuda=CUDA(); text,options,lto=selected(desc,args.variant)
        text += f'\n// gpu4b {args.suffix}\n'; runs=[]
        cache_identity.cache_clear()
        if args.miss:
            module,_,timing=cached_module(cuda,text,args.cache,options,lto)
            assert not timing['hit']; cuda.check(cuda.cuModuleUnload(module))
            print(json.dumps(dict(init_ms=cuda.init_ms,timing=timing)),flush=True)
            return
        launches=[]
        for rep in range(5):
            module,functions,timing=cached_module(cuda,text,args.cache,options,lto)
            assert timing['hit']; runs.append(timing)
            if rep==0:
                from runtime import layout
                gpu=GPU.__new__(GPU); gpu.cuda,gpu.desc,gpu.layout=cuda,desc,layout(desc)
                gpu.module,gpu.functions,gpu.resident=module,functions,True
                p=[p['value'] for p in desc['parameters']]
                for launch in range(2):
                    begin=time.perf_counter(); gpu.evaluate([.5],p)
                    launches.append(dict(evaluate_including_allocations_ms=(time.perf_counter()-begin)*1000,**cuda.last_launch))
            cuda.check(cuda.cuModuleUnload(module))
        print(json.dumps(dict(init_ms=cuda.init_ms,init_phases=cuda.init_phases,runs=runs,launches=launches)),flush=True)


if __name__=='__main__': main()
