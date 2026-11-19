"""Offline HZB study; reads JFM, writes only this directory. SI units throughout."""
import hashlib
import json
from pathlib import Path
import sys
import time

sys.dont_write_bytecode = True  # Keep imported JFM/oracle sources read-only.

import mpmath as mp
import numpy as np
from scipy.optimize import least_squares
from scipy.special import lambertw, wrightomega
import yaml

HERE = Path(__file__).resolve().parent
JFM = HERE.parents[3] / 'SST-Prototypes/Prototypes/JFM'
PROJECT = JFM / 'JFM-projects/HZB-project.yaml.jfm.yaml'
K = 1.380649e-23 / 1.602176634e-19
NAMES = ['I0', 'A', 'Rs', 'Rsh', 'alpha', 'Rsh2']
# JFMFitEngine::ParameterSetting fallback bounds; log coordinates exclude singular A=0.
LOW = np.array([1e-300, 1e-10, 0., 1e-6, .1, 1e-6])
HIGH = np.array([1., 5., 1e9, 1e15, 10., 1e15])


def current(v, p, t, physical=False):
    i0, n, rs, rsh = p[:4]
    a = n*K*t
    v = np.asarray(v)
    if rs == 0:
        d = i0*np.exp(v/a)
    else:
        d = a/rs*wrightomega(np.log(i0)+np.log(rs/a)+v/a)
    u = v-rs*d

    def g(x):
        value = i0*np.expm1(x/a)+x/rsh
        if len(p) == 6:
            value = value+np.maximum(x, 0)**p[4]/p[5]
        return value

    if not physical:
        return d+u/rsh+(u**p[4]/p[5] if len(p) == 6 else 0)
    # Positive-voltage dark HZB data: unique increasing branch, U in [0,V].
    lo, hi = np.zeros_like(v), v.copy()
    u = np.clip(u, lo, hi)
    for _ in range(100):
        f = u+rs*g(u)-v
        slope = 1+rs*(i0/a*np.exp(u/a)+1/rsh)
        if len(p) == 6:
            slope += rs*p[4]*np.maximum(u, 1e-300)**(p[4]-1)/p[5]
        done = np.abs(f/slope) <= 3e-16*(1+np.abs(u))
        if np.all(done):
            break
        lo = np.where((f < 0) & ~done, u, lo)
        hi = np.where((f >= 0) & ~done, u, hi)
        candidate = u-f/slope
        candidate = np.where((candidate > lo) & (candidate < hi), candidate, (lo+hi)/2)
        u = np.where(done, u, candidate)
    else:
        raise ArithmeticError('PhysicalRootNotConverged')
    return g(u)


def residual(p, v, y, t, physical):
    pred = current(v, p, t, physical)
    if np.any(pred <= 0) or not np.all(np.isfinite(pred)):
        raise ValueError('NonPositiveFitCurrent')
    return 1-np.log(pred)/np.log(y)


def refit(p, v, y, t, physical):
    size = len(p)
    # Scale positive parameters in log coordinates, retaining exact zero Rs boundary.
    def encode(q):
        q = q.copy()
        q[2] += 1e-9
        return np.log(q)
    def decode(x):
        q = np.exp(x)
        q[2] = max(0., q[2]-1e-9)
        return q
    low, high = LOW[:size].copy(), HIGH[:size].copy()
    result = least_squares(lambda x: residual(decode(x), v, y, t, physical),
                           encode(p), bounds=(encode(low), encode(high)),
                           max_nfev=6000, ftol=1e-12, xtol=1e-12, gtol=1e-12)
    assert result.success, result.message
    return decode(result.x), float(2*result.cost)


def inputs():
    project = yaml.safe_load(PROJECT.read_text(encoding='utf-8'))
    for c in project['characteristics']:
        fit = c['fit']
        assert fit['status'] == 'completed'
        names = NAMES if 'alpha' in fit['model'] else NAMES[:4]
        p = np.array([fit['parameters'][n]['value'] for n in names])
        path = Path(c['source_path'])
        data = np.loadtxt(path)
        r = fit['fit_range']
        # BuildFitData uses an exclusive upper index and first value column (A).
        data = data[r['lower_index']:r['upper_index']]
        yield c, p, data[:, 0], data[:, 1], path


def self_check():
    import compileall
    assert compileall.compile_file(str(HERE/'analyze.py'), force=True, quiet=1)
    print(f'Python build: {HERE / "__pycache__"}', flush=True)
    mp.mp.dps = 70
    sys.path.insert(0, str(HERE.parent))
    import reference
    reference.mp.mp.dps = 70
    checked = 0
    results = json.loads((HERE/'results.json').read_text(encoding='utf-8'))
    for source, expected in results['sha256'].items():
        assert hashlib.sha256(Path(source).read_bytes()).hexdigest() == expected, source
    for c, p, v, y, _ in inputs():
        t = c['temperature_K']
        for physical in (False, True):
            for index in (0, len(v)//2, len(v)-1):
                params = list(p) if len(p) == 6 else [*p, 2., 1e15]
                values = [*params, 0., t]
                model = 8 if len(p) == 6 else 3
                ref = (reference.physical(model, float(v[index]), values)[0] if physical
                       else reference.implemented(model, float(v[index]), values)[0])
                got = current(v[index:index+1], p, t, physical)[0]
                assert abs(got/float(ref)-1) < 2e-12, (c['id'], physical, got, str(ref))
                checked += 1
        chi = float(np.sum(residual(p, v, y, t, False)**2))
        assert np.isfinite(chi) and chi > 0
        row = next(r for r in results['rows'] if r['temperature_K'] == t)
        fp = np.array([row['full_parameters'][n] for n in NAMES[:len(p)]])
        for index in (0, len(v)//2, len(v)-1):
            params = list(fp) if len(fp) == 6 else [*fp, 2., 1e15]
            ref = reference.physical(8 if len(fp) == 6 else 3, float(v[index]), [*params, 0., t])[0]
            got = current(v[index:index+1], fp, t, True)[0]
            assert abs(got/float(ref)-1) < 2e-12
            checked += 1
        assert np.isclose(np.sum(residual(fp, v, y, t, True)**2), row['chi2_full'], rtol=1e-9)
        assert row['chi2_full'] <= row['chi2_full_at_saved']
    p = np.array([1e-12, 1.5, 0., 1e5])
    v = np.array([.1, .5])
    np.testing.assert_allclose(current(v, p, 300, True), p[0]*np.expm1(v/(p[1]*K*300))+v/p[3])
    p[2] = 15
    assert np.all(np.isfinite(current(np.array([3.]), p, 20)))
    print(f'PASS: {checked} independent 70-digit checks, 16 finite objectives, Rs=0 and overflow limits')


def run():
    rows, sources = [], {}
    total = 0
    max_exponent, max_logw = -np.inf, -np.inf
    for c, p, v, y, path in inputs():
        t = c['temperature_K']
        code = current(v, p, t)
        full = current(v, p, t, True)
        cp, cc = refit(p, v, y, t, False)
        fp, fc = refit(p, v, y, t, True)
        # Cross-start controls local minima without claiming global identifiability.
        cp2, cc2 = refit(fp, v, y, t, False)
        fp2, fc2 = refit(cp, v, y, t, True)
        if cc2 < cc:
            cp, cc = cp2, cc2
        if fc2 < fc:
            fp, fc = fp2, fc2
        saved_chi = float(np.sum(residual(p, v, y, t, False)**2))
        total += len(v)
        max_exponent = max(max_exponent, float(max(v)/(p[1]*K*t)))
        max_logw = max(max_logw, float(np.log(p[0]*p[2]/(p[1]*K*t))+max(v)/(p[1]*K*t)))
        row = dict(temperature_K=t, model=c['fit']['model'], count=len(v),
                   range_V=[float(v[0]), float(v[-1])], saved_parameters=dict(zip(NAMES, p.tolist())),
                   full_parameters=dict(zip(NAMES, fp.tolist())), code_refit_parameters=dict(zip(NAMES, cp.tolist())),
                   max_current_relative_difference=float(max(abs(code-full)/abs(full))),
                   minus_I0_max_relative=float(max(p[0]/abs(full))),
                   parameter_shift_percent=dict(zip(NAMES, (100*(fp/p-1)).tolist())),
                   controlled_shift_percent=dict(zip(NAMES, (100*(fp/cp-1)).tolist())),
                   chi2_saved=saved_chi, chi2_project=c['fit']['chi_squared'], chi2_full=fc, chi2_code_refit=cc,
                   chi2_full_at_saved=float(np.sum(residual(p, v, y, t, True)**2)))
        rows.append(row)
        sources[str(path)] = hashlib.sha256(path.read_bytes()).hexdigest()
        print(t, 'max diff', row['max_current_relative_difference'], 'chi2', saved_chi, cc, fc, flush=True)
    sources[str(PROJECT)] = hashlib.sha256(PROJECT.read_bytes()).hexdigest()
    for relative in ['src/Analysis/JFMFitEngine.cpp', 'src/Analysis/Solver/solver/objective.cpp',
                     'src/App/JFMUserSettings.hpp']:
        path = JFM/relative
        sources[str(path)] = hashlib.sha256(path.read_bytes()).hexdigest()
    for path in [HERE/'analyze.py', HERE.parent/'reference.py',
                 HERE.parents[3]/'SST-Libraries/SST-Physics/src/iv.cpp',
                 HERE.parents[3]/'SST-Libraries/SST-Physics/include/sst/physics/constants.hpp']:
        sources[str(path)] = hashlib.sha256(path.read_bytes()).hexdigest()
    # Realistic-domain deterministic stress: saved HZB parameters, actual fit voltages,
    # vary Rs boundary and n to expose broad bounds versus actual fitted values.
    numerical = {}
    for label, rs_zero, n_override in [('saved', False, None), ('Rs_boundary', True, None), ('n_bound_interior_0.05', False, .05)]:
        counts = dict(points=0, measurable=0, Rs_zero=0, exp_overflow=0, W_argument_overflow=0, sign_error=0)
        for c, p, v, y, _ in inputs():
            p = p.copy()
            if rs_zero:
                p[2] = 0
            if n_override:
                p[1] = n_override
            stable = current(v, p, c['temperature_K'])
            mask = abs(stable) >= 1e-13
            expn = v/(p[1]*K*c['temperature_K'])
            logw = np.log(p[0])+np.log(max(p[2], 1e-300)/(p[1]*K*c['temperature_K']))+expn
            counts['points'] += len(v)
            counts['measurable'] += int(sum(mask))
            counts['Rs_zero'] += int(sum(mask)) if p[2] == 0 else 0
            counts['exp_overflow'] += int(sum(mask & (expn > np.log(np.finfo(float).max))))
            counts['W_argument_overflow'] += int(sum(mask & (logw > np.log(np.finfo(float).max))))
            # HZB has positive U, diode and shunts: no subtraction of opposing terms.
            assert np.all(stable[mask] > 0)
        numerical[label] = counts
    rng = np.random.default_rng(20261118)
    counts = dict(points=0, measurable=0, Rs_zero=0, exp_overflow=0,
                  W_argument_overflow=0, sign_error=0, relative_error_over_1e_12=0,
                  max_relative_error=0.)
    for c, saved, v, y, _ in cached:
        for _ in range(64):
            p = saved*10**rng.uniform(-1, 1, len(saved))
            p[1] = np.clip(saved[1]*rng.uniform(.5, 2), .5, 5)
            if len(p) == 6:
                p[4] = np.clip(saved[4]*rng.uniform(.5, 1.5), .5, 5)
            t = c['temperature_K']
            stable = current(v, p, t)
            mask = abs(stable) >= 1e-13
            a = p[1]*K*t
            expn = v/a
            arg = p[0]*p[2]/a*np.exp(expn)
            d = a/p[2]*lambertw(arg).real
            u = v-p[2]*d
            direct = d+u/p[3]+(u**p[4]/p[5] if len(p) == 6 else 0)
            rel = abs(direct[mask]/stable[mask]-1)
            counts['points'] += len(v)
            counts['measurable'] += int(sum(mask))
            counts['exp_overflow'] += int(sum(mask & ~np.isfinite(np.exp(expn))))
            counts['W_argument_overflow'] += int(sum(mask & ~np.isfinite(arg)))
            counts['sign_error'] += int(sum(np.signbit(direct[mask]) != np.signbit(stable[mask])))
            counts['relative_error_over_1e_12'] += int(sum(rel > 1e-12))
            counts['max_relative_error'] = max(counts['max_relative_error'], float(max(rel)))
    numerical['local_HZB_envelope_seed_20261118'] = counts
    # Separate illuminated stress, not an HZB observation: realistic 0..1 mA Iph,
    # tune a positive residual near the measurement floor using rounded double Iph.
    sys.path.insert(0, str(HERE.parent))
    import reference
    reference.mp.mp.dps = 70
    photo = dict(points=0, sign_error=0, relative_error_over_1e_12=0,
                 max_relative_error=0., max_absolute_error_A=0.)
    for c, p, v, _, _ in cached:
        a = p[1]*K*c['temperature_K']
        d = a/p[2]*lambertw(p[0]*p[2]/a*np.exp(v/a)).real
        u = v-p[2]*d
        direct = d+u/p[3]+(u**p[4]/p[5] if len(p) == 6 else 0)
        for voltage, val in zip(v, direct):
            iph = float(val-2e-13)
            if not 0 < iph <= .001:
                continue
            params = list(p) if len(p) == 6 else [*p, 2., 1e15]
            ref = float(reference.implemented(9 if len(p) == 6 else 7, float(voltage),
                                            [*params, iph, c['temperature_K']])[0])
            if abs(ref) < 1e-13:
                continue
            err = abs((val-iph)-ref)
            photo['points'] += 1
            photo['sign_error'] += int(np.signbit(val-iph) != np.signbit(ref))
            photo['relative_error_over_1e_12'] += int(err/abs(ref) > 1e-12)
            photo['max_relative_error'] = max(photo['max_relative_error'], err/abs(ref))
            photo['max_absolute_error_A'] = max(photo['max_absolute_error_A'], err)
    numerical['illuminated_crossing_stress_not_HZB'] = photo
    timings = {}
    for physical in (False, True):
        durations = []
        for repeat in range(5):
            start = time.perf_counter()
            for _ in range(50):
                for c, p, v, _, _ in cached:
                    current(v, p, c['temperature_K'], physical)
            durations.append((time.perf_counter()-start)/50)
        timings['full_s' if physical else 'code_s'] = float(np.median(durations))
    result = dict(rows=rows, numerical=numerical, saved_points=total,
                  saved_max_exponent=max_exponent, saved_max_logW=max_logw,
                  timings=timings, sha256=sources)
    (HERE/'results.json').write_text(json.dumps(result, indent=2, allow_nan=False), encoding='utf-8')


if __name__ == '__main__':
    cached = list(inputs())
    if '--self-check' in sys.argv:
        self_check()
    else:
        run()
