"""Small compiler-options gate screen; invoke through build-lock.sh."""
import json
import statistics
import tempfile

from model import ROOT
from runtime import CUDA, GPU, OPTIONS
from test_jit import case, same_fit, relative


def main():
    build = ROOT/'build'
    desc = json.loads((build/'generated/HZB_T181_6p.json').read_text())
    cuda = CUDA(); reference = GPU(cuda, desc, build/'builtin.cubin')
    v, ideal, seed, pct, fraction = case(desc)
    y = reference.noisy(ideal, 20000, seed, fraction)
    reference.fit(v, y[:1], seed, pct)
    rows = []
    for level in (2, 1):
        options = OPTIONS+[f'--ptxas-options=-O{level}']
        compile_times = []
        for rep in range(3):
            with tempfile.TemporaryDirectory(dir=build, prefix='options-screen-') as cache:
                jit = GPU(cuda, desc, cache=cache, options=options)
                compile_times.append(jit.timing['elapsed_ms'])
                if rep < 2: jit.close()
        p = [x['value'] for x in desc['parameters']]
        a, aj = jit.evaluate(v, p); b, bj = reference.evaluate(v, p)
        assert relative(a,b) <= 1e-14 and relative(aj,bj) <= 1e-14
        jit.fit(v, y[:1], seed, pct)
        times, refs = [], []
        for rep in range(3):
            fitted, ms = jit.fit(v,y,seed,pct); control, rm = reference.fit(v,y,seed,pct)
            parity = same_fit(fitted,control,6)
            assert parity['parameters_relative'] <= 1e-10 and parity['status_mismatches']==0
            times.append(ms); refs.append(rm)
        row = dict(ptxas_level=level, compile_ms=statistics.median(compile_times),
                   jit_ms=statistics.median(times), builtin_ms=statistics.median(refs),
                   ratio=statistics.median(times)/statistics.median(refs), parity=parity,
                   compile_times_ms=compile_times, jit_times_ms=times, builtin_times_ms=refs)
        rows.append(row); print(json.dumps(row), flush=True); jit.close()
        (build/'options-screen.json').write_text(json.dumps(rows,indent=2))
    reference.close()


if __name__=='__main__': main()
