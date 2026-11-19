"""Run under build-lock: CPU tests, CUDA tests, or complete G4 measurements."""
import argparse
import copy
import json
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time

import numpy as np
from model import ModelError, ROOT, generated_current, parse, source, split_source
from runtime import CPU, CUDA, GPU, JitError, OPTIONS, cached_module, cache_identity, operation


def relative(a, b):
    if not np.isfinite(a).all() or not np.isfinite(b).all(): return float('inf')
    return float(np.max(np.abs(a-b)/np.maximum(np.abs(b), 1e-300)))


def same_fit(a, b, free):
    return dict(parameters_relative=relative(a['p'][:, :free], b['p'][:, :free]),
                status_mismatches=int(np.count_nonzero(a['status'] != b['status'])),
                objective_relative=relative(a['chi'], b['chi']),
                bitwise=bool(a.tobytes() == b.tobytes()))


def case(desc):
    data = json.loads(Path(desc['case_file']).read_text())
    r, s = data['request'], data['settings']
    return np.array(r['voltages_V']), np.array(r['ideal_current_A']), int(s['mc_seed']), s['mc_start_perturbation_percent'], s['mc_noise_percent']/100


def validation_tests(desc):
    bad = []
    for expression in ['__import__("os")', 'V.__class__', 'V[0]', 'pow(V)', 'exp(V,1)', '[V]', '1e999', 'missing+u']:
        d = copy.deepcopy(desc); d['current_A'] = expression; bad.append(d)
    for key, value in [('id', '../escape'), ('T_K', 0), ('diode', 'diode_lw(V,I0_A,A,Rs_ohm,T_K)+1')]:
        d = copy.deepcopy(desc); d[key] = value; bad.append(d)
    d = copy.deepcopy(desc); d['parameters'][0]['free'] = 1; bad.append(d)
    d = copy.deepcopy(desc); d['parameters'][1]['name'] = d['parameters'][0]['name']; bad.append(d)
    for d in bad:
        try: generated_current(d)
        except ModelError: pass
        else: raise AssertionError(f'invalid description accepted: {d}')
    assert 'pow' not in generated_current(desc) or 'mpow' in generated_current(desc)


def cpu_tests(models, build):
    validation_tests(models[0]); report = []
    solver = split_source(models[0])[0]
    for desc in models:
        offline, online = split_source(desc)
        assert offline == solver and 'variant_fit(' not in online
    rng = np.random.default_rng(761)
    for desc in models:
        cpu = CPU(desc, build); p = np.array([x['value'] for x in desc['parameters']])
        free = [i for i, x in enumerate(desc['parameters']) if x['free']]
        if 'case_file' not in desc:
            v = np.linspace(.03, 1.1, 111); truth = p.copy(); truth[4] = 2.4; truth[7] = 3.5e-8
            y, j = cpu.evaluate(v, truth)
            for k in free:
                plus, minus = truth.copy(), truth.copy(); h = abs(truth[k])*1e-5
                plus[k] += h; minus[k] -= h
                fd = (cpu.evaluate(v, plus)[0]-cpu.evaluate(v, minus)[0])/(2*h)
                assert relative(j[:, k], fd) < 2e-7
            fit = cpu.fit(v, y[None, :])
            error = relative(fit['p'][0, :len(free)], truth[free])
            assert fit['status'][0] == 1 and error < 1e-6, (fit, error)
            report.append(dict(case=desc['id'], recovery_relative=error, status=int(fit['status'][0])))
            continue
        ref = CPU(desc, build, True); v, ideal, seed, pct, noise = case(desc)
        max_i = max_j = 0.
        for rep in range(5):
            q = p.copy()
            if rep:
                for k in free:
                    spec = desc['parameters'][k]
                    q[k] = np.clip(q[k]*(1+rng.uniform(-pct, pct)/100), spec['min'], spec['max'])
            i, j = cpu.evaluate(v, q); ri, rj = ref.evaluate(v, q)
            max_i = max(max_i, relative(i, ri)); max_j = max(max_j, relative(j[:, free], rj[:, free]))
        assert max_i <= 1e-14 and max_j <= 1e-14, (desc['id'], max_i, max_j)
        y = ideal[None, :]*(1+rng.normal(0, noise, (4, len(v))))
        parity = same_fit(cpu.fit(v, y, seed, pct), ref.fit(v, y, seed, pct), len(free))
        assert parity['parameters_relative'] <= 1e-10 and parity['status_mismatches'] == 0, parity
        request = dict(operation='evaluate', description=desc, voltages_V=v.tolist(), parameters=p.tolist())
        response = operation(request, build)
        assert response['ok'] and len(response['current_A']) == len(v)
        json.dumps(response, allow_nan=False)
        request['description'] = copy.deepcopy(desc); request['description']['T_K'] += 1
        assert not operation(request, build)['ok']
        try: cpu.evaluate([float('nan')], p)
        except JitError: pass
        else: raise AssertionError('nonfinite voltage accepted')
        report.append(dict(case=desc['id'], current_relative=max_i, jacobian_relative=max_j, lm=parity))
    return report


def cache_tests(cuda, desc, cache):
    text = source(desc); module, _, first = cached_module(cuda, text, cache)
    cuda.cuModuleUnload(module)
    hashed = cache_identity.cache_info()
    module, _, second = cached_module(cuda, text, cache); cuda.cuModuleUnload(module)
    assert second['hit'] and first['key'] == second['key']
    assert cache_identity.cache_info().misses == hashed.misses
    assert cache_identity.cache_info().hits == hashed.hits+1
    path = Path(cache)/(first['key']+'.cubin'); path.write_bytes(b'broken entry')
    module, _, repaired = cached_module(cuda, text, cache); cuda.cuModuleUnload(module)
    assert not repaired['hit']
    # Valid checksum, invalid cubin exercises driver rejection too.
    from runtime import digest
    header, _ = path.read_bytes().split(b'\n', 1); meta = json.loads(header)
    blob = b'not an ELF cubin'; meta['sha256'] = digest(blob)
    path.write_bytes(json.dumps(meta).encode()+b'\n'+blob)
    module, _, repaired = cached_module(cuda, text, cache); cuda.cuModuleUnload(module)
    assert not repaired['hit']
    other_options = OPTIONS+['--generate-line-info']
    module, _, changed = cached_module(cuda, text, cache, other_options); cuda.cuModuleUnload(module)
    assert first['key'] != changed['key']
    module, _, changed_source = cached_module(cuda, text+'\n// different source\n', cache); cuda.cuModuleUnload(module)
    assert first['key'] != changed_source['key']
    path.write_bytes(b'')
    module, _, repaired = cached_module(cuda, text, cache); cuda.cuModuleUnload(module)
    assert not repaired['hit']
    module, functions, disk = cached_module(cuda, text, cache, resident=True)
    again, repeated_functions, memory = cached_module(cuda, text, cache, resident=True)
    assert disk['hit'] and not disk['resident'] and memory['resident']
    assert again.value == module.value and functions is repeated_functions
    first_gpu = GPU(cuda, desc, cache=cache); second_gpu = GPU(cuda, desc, cache=cache)
    first_gpu.close()
    assert second_gpu.timing['resident']
    second_gpu.evaluate([.5], [p['value'] for p in desc['parameters']])
    second_gpu.close()
    cuda.clear_modules()
    assert not list(Path(cache).glob('*.tmp'))
    return dict(corrupt_checksum_recompiled=True, corrupt_binary_recompiled=True, options_and_source_invalidate=True,
                empty_entry_recompiled=True, resident_module_reused=True, hash_memoized=True,
                closing_one_borrower_keeps_module_valid=True)


def gpu_tests(models, build, samples, full):
    cuda = CUDA(); rows = []
    with tempfile.TemporaryDirectory(dir=build, prefix='cache-test-') as cache:
        cache_report = cache_tests(cuda, models[0], cache)
    for desc in models:
        print('measuring '+desc['id'], flush=True)
        jit = GPU(cuda, desc); cpu = CPU(desc, build)
        p = np.array([x['value'] for x in desc['parameters']]); free = [i for i,x in enumerate(desc['parameters']) if x['free']]
        if 'case_file' not in desc:
            v = np.linspace(.03, 1.1, 111); p[4] = 2.4; p[7] = 3.5e-8
            y, jac = cpu.evaluate(v, p); gi, gj = jit.evaluate(v, p)
            fitted, ms = jit.fit(v, y[None, :]); cf = cpu.fit(v, y[None, :])
            error = relative(fitted['p'][0, :len(free)], p[free])
            assert fitted['status'][0] == 1 and error < 1e-6
            lto = GPU(cuda, desc, options=OPTIONS+['-dlto'], lto=Path(build)/'lm_lto.fatbin')
            li, lj = lto.evaluate(v,p); lf, _ = lto.fit(v,y[None,:])
            assert li.tobytes() == gi.tobytes() and lj.tobytes() == gj.tobytes()
            assert same_fit(lf,fitted,len(free))['bitwise']
            lto.close()
            rows.append(dict(case=desc['id'], recovery_relative=error, status=int(fitted['status'][0]),
                             current_relative=relative(gi, y), jacobian_relative=relative(gj[:, free], jac[:, free]),
                             cpu_gpu=same_fit(fitted, cf, len(free))))
            jit.close(); continue
        reference = GPU(cuda, desc, Path(build)/'builtin.cubin')
        v, ideal, seed, pct, fraction = case(desc)
        max_i = max_j = max_cpu_i = max_cpu_j = 0.
        rng = np.random.default_rng(761)
        for rep in range(5):
            q = p.copy()
            if rep:
                for k in free:
                    spec = desc['parameters'][k]
                    q[k] = np.clip(q[k]*(1+rng.uniform(-pct, pct)/100), spec['min'], spec['max'])
            i, j = jit.evaluate(v, q); ri, rj = reference.evaluate(v, q); ci, cj = cpu.evaluate(v, q)
            assert i.tobytes() == ri.tobytes() == ci.tobytes()
            assert j[:,free].tobytes() == rj[:,free].tobytes() == cj[:,free].tobytes()
            max_i = max(max_i, relative(i, ri)); max_j = max(max_j, relative(j[:, free], rj[:, free]))
            max_cpu_i = max(max_cpu_i, relative(i, ci)); max_cpu_j = max(max_cpu_j, relative(j[:, free], cj[:, free]))
        assert max(max_i, max_j, max_cpu_i, max_cpu_j) <= 1e-14, (desc['id'], max_i, max_j, max_cpu_i, max_cpu_j)
        y = reference.noisy(ideal, samples, seed, fraction)
        jit.fit(v, y[:1], seed, pct); reference.fit(v, y[:1], seed, pct)
        times, refs = [], []
        for rep in range(5 if full else 1):
            if rep%2:
                r, rm = reference.fit(v, y, seed, pct); fitted, ms = jit.fit(v, y, seed, pct)
            else:
                fitted, ms = jit.fit(v, y, seed, pct); r, rm = reference.fit(v, y, seed, pct)
            times.append(ms); refs.append(rm)
        parity = same_fit(fitted, r, len(free))
        cf = cpu.fit(v, y[:min(64,samples)], seed, pct)
        cpu_parity = same_fit(fitted[:len(cf)], cf, len(free))
        row = dict(case=desc['id'], samples=samples, current_relative=max_i, jacobian_relative=max_j,
                   cpu_current_relative=max_cpu_i, cpu_jacobian_relative=max_cpu_j,
                   lm=parity, cpu_gpu=cpu_parity, cpu_samples=len(cf), jit_ms=statistics.median(times),
                   builtin_ms=statistics.median(refs), ratio=statistics.median(times)/statistics.median(refs),
                   jit_times_ms=times, builtin_times_ms=refs)
        np.savez_compressed(Path(build)/(desc['id']+f'_{samples}.npz'), jit=fitted, builtin=r, cpu=cf)
        rows.append(row)
        (Path(build)/'gpu-results.json').write_text(json.dumps(rows, indent=2))
        print(json.dumps(row), flush=True)
        assert parity['parameters_relative'] <= 1e-10 and parity['status_mismatches'] == 0, row
        assert cpu_parity['parameters_relative'] <= 1e-10 and cpu_parity['status_mismatches'] == 0, row
        assert parity['bitwise'] and cpu_parity['bitwise'], row
        # Exercise the separately compiled device model through the same solver ABI.
        lto = GPU(cuda, desc, options=OPTIONS+['-dlto'], lto=Path(build)/'lm_lto.fatbin')
        li, lj = lto.evaluate(v, p); ri, rj = reference.evaluate(v, p)
        assert li.tobytes() == ri.tobytes() and lj[:,free].tobytes() == rj[:,free].tobytes()
        lf, _ = lto.fit(v, y[:min(64,samples)], seed, pct)
        assert same_fit(lf,r[:len(lf)],len(free))['bitwise']
        lto.close()
        reference.close(); jit.close()
    cuda.clear_modules()
    return dict(device=cuda.device_name, arch='sm_89', driver_version=cuda.driver_version,
                nvrtc_version=cuda.version, cache_tests=cache_report, cases=rows)


def timings(models, build):
    rows = []
    (ROOT/'cache').mkdir(parents=True, exist_ok=True)
    for desc in models:
        cold = []
        for rep in range(5):
            process = subprocess.run([sys.executable, __file__, '--build', str(build), '--probe', desc['id']],
                                     capture_output=True, text=True, check=True)
            cold.append(json.loads(process.stdout))
        cuda = CUDA(); warm_compile = []; warm_hit = []; warm_load = []; warm_lookup = []
        with tempfile.TemporaryDirectory(dir=ROOT/'cache', prefix='warm-timing-') as cache:
            text = source(desc)
            for rep in range(5):
                module, _, miss = cached_module(cuda, text+f'\n// repeat {rep}\n', cache)
                cuda.cuModuleUnload(module); warm_compile.append(miss['elapsed_ms'])
                module, _, hit = cached_module(cuda, text+f'\n// repeat {rep}\n', cache)
                cuda.cuModuleUnload(module); warm_hit.append(hit['elapsed_ms'])
                warm_load.append(hit['module_load_ms']); warm_lookup.append(hit['function_lookup_ms'])
        rows.append(dict(case=desc['id'], cold_compile_ms=statistics.median(x['compile_ms'] for x in cold),
                         cold_hit_ms=statistics.median(x['hit_ms'] for x in cold),
                         warm_compile_ms=statistics.median(warm_compile), warm_hit_ms=statistics.median(warm_hit),
                         cold_module_load_ms=statistics.median(x['module_load_ms'] for x in cold),
                         cold_function_lookup_ms=statistics.median(x['function_lookup_ms'] for x in cold),
                         warm_module_load_ms=statistics.median(warm_load), warm_function_lookup_ms=statistics.median(warm_lookup),
                         cold_runs=cold, warm_compile_runs_ms=warm_compile, warm_hit_runs_ms=warm_hit))
        print(json.dumps(rows[-1]), flush=True)
        (Path(build)/'timings.json').write_text(json.dumps(rows, indent=2))
    return rows


def main():
    parser = argparse.ArgumentParser(); parser.add_argument('--build', type=Path, default=ROOT/'build')
    parser.add_argument('--cpu', action='store_true'); parser.add_argument('--samples', type=int, default=64)
    parser.add_argument('--full', action='store_true'); parser.add_argument('--timings', action='store_true')
    parser.add_argument('--probe'); parser.add_argument('--hit-cache', type=Path); args = parser.parse_args()
    models = json.loads((args.build/'generated/models.json').read_text())
    if args.probe:
        desc = next(x for x in models if x['id']==args.probe); cuda = CUDA()
        if args.hit_cache:
            module, _, hit = cached_module(cuda, source(desc), args.hit_cache)
            cuda.cuModuleUnload(module)
            assert hit['hit']
            print(json.dumps(dict(hit_ms=hit['elapsed_ms'], **{k:hit[k] for k in
                ('cache_key_ms','cache_read_ms','cache_validate_ms','module_load_ms','function_lookup_ms')})))
            return
        (ROOT/'cache').mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=ROOT/'cache', prefix='cold-timing-') as cache:
            text = source(desc); module, _, miss = cached_module(cuda, text, cache); cuda.cuModuleUnload(module)
            # First module load in a separate fresh process, retaining the disk entry.
            child = subprocess.run([sys.executable, __file__, '--build', str(args.build), '--probe', args.probe,
                                    '--hit-cache', cache], capture_output=True, text=True, check=True)
            hit = json.loads(child.stdout)
        print(json.dumps(dict(compile_ms=miss['elapsed_ms'], **hit)))
        return
    if args.timings:
        result = timings(models, args.build); target = 'timings.json'
    elif args.cpu:
        result = cpu_tests(models, args.build); target = 'cpu-results.json'
    else:
        result = gpu_tests(models, args.build, args.samples, args.full); target = 'gpu-full.json' if args.full else 'gpu-tests.json'
    (args.build/target).write_text(json.dumps(result, indent=2, allow_nan=False)+'\n')
    print('PASS '+target, flush=True)


if __name__ == '__main__': main()
