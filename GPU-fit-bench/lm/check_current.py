"""Small, isolated current gate; never reads or writes fixed_summary.json."""
from pathlib import Path
import importlib.util
import json
import math
import sys
import mpmath as mp

ROOT = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location('fixed', ROOT.parent/'oracle/variants/fixed_numerics.py')
fixed = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixed)
MODELS = {3: 'SDRsRsh', 8: 'SDRsRshAlphaRsh2', 9: 'SDRsRshAlphaRsh2Iph'}
FIELDS = ['I0_A', 'n', 'Rs_ohm', 'Rsh_ohm', 'alpha', 'Rsh2_V_pow_alpha_per_A', 'Iph_A']


def prepare():
    (ROOT/'build').mkdir(exist_ok=True)
    rows = []
    mask = (1 << 64)-1
    def mix(x):
        x = (x+0x9E3779B97F4A7C15) & mask
        x = ((x ^ (x >> 30))*0xBF58476D1CE4E5B9) & mask
        x = ((x ^ (x >> 27))*0x94D049BB133111EB) & mask
        return x ^ (x >> 31)
    for path in sorted((ROOT.parent/'cases').glob('*.resolved.json')):
        saved = json.loads(path.read_text()); r = saved['request']; s = saved['settings']
        for variant in range(5):
            params = r['fixed_values'].copy()
            if variant:
                for j, k in enumerate(r['free_to_total']):
                    value = params[k]
                    scale = abs(value) if abs(value) > 1e-300 else max((r['max_bounds'][j]-r['min_bounds'][j])*1e-12, 1e-15)
                    unit = ((mix(s['mc_seed']+variant*0xD1B54A32D192ED03+j) >> 11)+1.)*(1./9007199254740993.)
                    params[k] = min(max(value+(2*unit-1)*s['mc_start_perturbation_percent']*.01*scale, r['min_bounds'][j]), r['max_bounds'][j])
            rows.append(dict(id=f'{path.name}_start{variant}', case_id=path.name.split('.')[0], model=r['model'], T_K=r['T_K'],
                             parameters=params, voltages_V=r['voltages_V'], free_to_total=r['free_to_total'], ideal_current_A=r['ideal_current_A']))
    for model in MODELS:
        for rs in [0., 1e-30, 1e-12, 10., 1e9]:
            rows.append(dict(id=f'edge_{model}_{rs}', model=model, T_K=300.,
                             parameters=[1e-12, 1.5, rs, 1e6, 1.7, 1e7, 1e-8],
                             voltages_V=[0.001, 0.1, 0.7, 10., 100.]))
    # Deliberate light-current cancellation, and the W underflow branch.
    rows += [dict(id='cancellation', model=9, T_K=300., parameters=[1e-12, 1.5, 10., 1e6, 2., 1e7, 1e-7], voltages_V=[0.01, .1, .3]),
             dict(id='W_underflow', model=3, T_K=300., parameters=[1e-300, 1.5, 1e-100, 1e6, 2., 1e7, 0.], voltages_V=[-.1, .1])]
    rows.append(dict(id='junction_zero_neighbors', model=3, T_K=300.,
                     parameters=[1e-12, 1.5, 1e9, 1e6, 1.7, 1e7, 1e-8],
                     voltages_V=[math.nextafter(.001, 0.), .001, math.nextafter(.001, 1.)]))
    rows += [dict(row, id=row['id']+'_shared', shared_math=True) for row in rows.copy()]
    (ROOT/'build/current_input.json').write_text(json.dumps(rows, indent=2))


def check(mode):
    mp.mp.dps = 80
    rows = json.loads((ROOT/'build/current_input.json').read_text())
    actual = json.loads((ROOT/'build/current_output.json').read_text())
    assert len(rows) == len(actual)
    maxima = {'cpu_vs_fixed': 0., 'gpu_vs_fixed': 0., 'cpu_vs_mpmath': 0., 'gpu_vs_mpmath': 0.}
    bench_maxima = dict.fromkeys(maxima, 0.)
    worst = {}
    count = 0
    unrepresentable = 0
    jacobian = {}
    def high_current(model, v, values, T):
        i0, n, rs, rsh, alpha, rsh2, iph = values
        a = n*mp.mpf(fixed.K)*T
        d = a/rs*mp.lambertw(i0*rs/a*mp.exp(v/a)) if rs else i0*mp.exp(v/a)
        u = v-rs*d
        value = d+u/rsh
        if model in (8, 9):
            value += u**alpha/rsh2
        return value-iph if model == 9 else value
    for row, got in zip(rows, actual):
        assert row['id'] == got['id']
        assert len(got['cpu_current_A']) == len(got['gpu_current_A']) == len(row['voltages_V'])
        p = dict(zip(FIELDS, row['parameters']), T_K=row['T_K'])
        for i, v in enumerate(row['voltages_V']):
            ref = fixed.current(MODELS[row['model']], v, p)
            values = list(map(mp.mpf, row['parameters']))
            high = high_current(row['model'], mp.mpf(v), values, row['T_K'])
            assert mp.isfinite(high)
            if abs(high) > sys.float_info.max:
                assert ref is None and got['cpu_current_A'][i] is None and got['gpu_current_A'][i] is None
                unrepresentable += 1
                continue
            assert ref is not None
            for platform in ('cpu', 'gpu'):
                x = got[platform+'_current_A'][i]
                assert x is not None and math.isfinite(x)
                for oracle, value in [('fixed', ref), ('mpmath', high)]:
                    error = float(abs(mp.mpf(x)-value)/max(abs(value), mp.mpf('1e-300')))
                    key = f'{platform}_vs_{oracle}'
                    if error > maxima[key]:
                        maxima[key], worst[key] = error, dict(id=row['id'], voltage_V=v)
                    if 'free_to_total' in row:
                        bench_maxima[key] = max(bench_maxima[key], error)
            count += 1
            for k in row.get('free_to_total', []):
                step = abs(values[k])*mp.mpf('1e-8')
                assert step > 0
                plus, minus = values.copy(), values.copy()
                plus[k] += step
                minus[k] -= step
                ip = high_current(row['model'], mp.mpf(v), plus, row['T_K'])
                im = high_current(row['model'], mp.mpf(v), minus, row['T_K'])
                fd = (ip-im)/(2*step)
                ly = mp.log(mp.mpf(row['ideal_current_A'][i]))
                residual_fd = (mp.log(im)-mp.log(ip))/(2*step*ly)
                case = jacobian.setdefault(row['case_id'], {})
                errors = case.setdefault(FIELDS[k], dict(cpu_current=0., gpu_current=0., cpu_residual=0., gpu_residual=0.))
                for platform in ('cpu', 'gpu'):
                    analytic = mp.mpf(got['cpu_jacobian'][i][k] if platform == 'cpu' else got['gpu_jacobian_flat'][7*i+k])
                    error = float(abs(analytic-fd)/max(abs(fd), mp.mpf('1e-300')))
                    errors[platform+'_current'] = max(errors[platform+'_current'], error)
                    residual_analytic = -analytic/mp.mpf(got[platform+'_current_A'][i])/ly
                    error = float(abs(residual_analytic-residual_fd)/max(abs(residual_fd), mp.mpf('1e-300')))
                    errors[platform+'_residual'] = max(errors[platform+'_residual'], error)
    jac_pass = all(e <= 1e-6 for case in jacobian.values() for param in case.values() for e in param.values())
    # The preserved gpu3 fixed evaluator has the cancellation bug itself.
    current_pass = max(maxima['cpu_vs_mpmath'], maxima['gpu_vs_mpmath']) <= 1e-12
    result = dict(points=count, unrepresentable_points=unrepresentable, maximum_relative_error=maxima, worst=worst,
                  bench_maximum_relative_error=bench_maxima,
                  jacobian_pointwise_max_relative_error=jacobian,
                  current_passed=current_pass, fixed_evaluator_parity_passed=max(maxima['cpu_vs_fixed'], maxima['gpu_vs_fixed']) <= 1e-12,
                  jacobian_passed=jac_pass, passed=current_pass and jac_pass)
    (ROOT/'build/current_check.json').write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=2))
    assert result[{'jacobian': 'jacobian_passed', 'current': 'current_passed'}.get(mode, 'passed')], mode+' accuracy gate failed'


if __name__ == '__main__':
    prepare() if sys.argv[1] == 'prepare' else check(sys.argv[1])
