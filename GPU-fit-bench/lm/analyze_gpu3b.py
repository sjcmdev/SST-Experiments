"""Follow-up analysis only: no GPU work and no build lock; preserves gpu3 evidence."""
from pathlib import Path
import csv
import json
import sys
sys.dont_write_bytecode = True
import numpy as np
from scipy.special import wrightomega

ROOT = Path(__file__).resolve().parent
FIELDS = ['I0_A', 'A', 'Rs_ohm', 'Rsh_ohm', 'alpha', 'Rsh2_V_pow_alpha_per_A', 'Iph_A']
K = 1.380649e-23 / 1.602176634e-19
LABELS = {0: 'JFM-identical baseline', 1: 'log + More (JFM bounds/start)',
          2: 'sane bounds/start only', 4: 'staged only + joint polish',
          8: 'delayed gratification only', 16: 'LM + NM restart on stall',
          9: 'log + More + delayed', 5: 'log + More + staged',
          17: 'log + More + NM restart', 25: 'log + More + delayed + NM restart',
          3: 'log + More + sane', 11: 'log + More + sane + delayed',
          32: 'precision polish only', 41: 'log + More + delayed + precision polish',
          64: 'geodesic acceleration only', 65: 'log + More + geodesic',
          73: 'log + More + delayed + geodesic',
          77: 'log + More + delayed + geodesic + staged',
          105: 'log + More + delayed + geodesic + precision polish',
          128: 'conductance shunts only + More', 129: 'log I0/Rs + conductance shunts + More',
          137: 'log I0/Rs + conductance shunts + More + delayed',
          153: 'log I0/Rs + conductance shunts + More + delayed + NM restart',
          169: 'log I0/Rs + conductance shunts + More + delayed + precision polish'}
LABELS.update({393: 'conductance + log I0/Rs + More + delayed + shared FP64 math',
               425: 'conductance + log I0/Rs + More + delayed + polish + shared FP64 math',
               361: 'log + More + delayed + geodesic + polish + shared FP64 math'})


def model_jac(p, v, T, model):
    """Vectorized physical analytic Jacobian, independently checked against CUDA probes."""
    i0, n, rs, rsh, alpha, rsh2, iph = [p[:, k, None] for k in range(7)]
    a = n*K*T
    c = np.log(i0)+np.log(np.maximum(rs, 1e-300))-np.log(a)
    w = wrightomega(c+v/a)
    d = np.where(rs > 0, a/np.maximum(rs, 1e-300)*w, i0*np.exp(v/a))
    u = v-rs*d
    nonlinear = model in (8, 9)
    s2 = u**alpha/rsh2 if nonlinear else np.zeros_like(d)
    value = d+u/rsh+s2-(iph if model == 9 else 0.)
    slope = 1/rsh+(alpha*u**(alpha-1)/rsh2 if nonlinear else 0.)
    dd = [d/i0/(1+w), -d*u/(a*n*(1+w)), -d*d/(a*(1+w))]
    du = [-rs*dd[0], -rs*dd[1], -d/(1+w)]
    jac = np.stack([*(dd[k]+slope*du[k] for k in range(3)), -u/rsh**2,
                    s2*np.log(np.maximum(np.abs(u), 1e-300)), -s2/rsh2,
                    np.full_like(d, -1. if model == 9 else 0.)], axis=-1)
    return value, jac


def diagnose(a, request, y, compare_cpu=True):
    free = request['free_to_total']
    cols = [FIELDS[k] for k in free]
    fitted = np.array([a[k] for k in cols]).T
    cpu = np.array([a['cpu_'+k] for k in cols]).T if compare_cpu else fitted.copy()
    nominal = np.array(request['fixed_values'])
    full = np.broadcast_to(nominal, (len(a), 7)).copy()
    full[:, free] = fitted
    physical_error = np.max(np.abs(cpu-fitted)/np.maximum(np.abs(cpu), 1e-300), axis=1)
    chi_error = np.abs(a['cpu_chi2']-a['chi2'])/np.maximum(np.abs(a['cpu_chi2']), 1e-300)
    result = dict(physical_error=physical_error, chi_error=chi_error)
    records = {key: [] for key in ('condition', 'subspace_error', 'null_alignment', 'retained_gradient', 'flat', 'weakest_direction')}
    for start in range(0, len(a), 512):
        end = min(start+512, len(a)); p = full[start:end]
        value, jac = model_jac(p, np.array(request['voltages_V']), request['T_K'], request['model'])
        residual = 1-np.log(value)/np.log(y[start:end])
        jac = -jac[:, :, free]/value[:, :, None]/np.log(y[start:end])[:, :, None]
        scales = np.maximum(np.abs(p[:, free]), np.abs(nominal[free])*1e-12)
        # Iph is linear, with a fixed current scale even at its zero bound.
        for j, k in enumerate(free):
            if k == 6: scales[:, j] = max(abs(nominal[k]), 1e-12)
            if k == 2: scales[:, j] = np.where(np.abs(p[:, k])<abs(nominal[k])*1e-6, abs(nominal[k]), scales[:, j])
        relative = jac*scales[:, None, :]
        _, singular, vectors = np.linalg.svd(relative, full_matrices=False)
        retained = singular >= singular[:, :1]*1e-8
        delta = (cpu[start:end]-fitted[start:end])/scales
        components = np.einsum('bij,bj->bi', vectors, delta)
        subspace_error = np.max(np.where(retained, np.abs(components), 0.), axis=1)
        norm = np.linalg.norm(delta, axis=1)
        alignment = np.divide(np.abs(components[:, -1]), norm, out=np.ones_like(norm), where=norm>0)
        projected = np.einsum('bij,bi->bj', relative, residual)
        # A bound's outward gradient is excluded just as in the optimizer's KKT test.
        active = np.zeros((len(p), len(free)), dtype=bool)
        for j, k in enumerate(free):
            low, high = request['min_bounds'][j], request['max_bounds'][j]
            active[:, j] = ((p[:, k] <= low) & (projected[:, j] > 0)) | ((p[:, k] >= high) & (projected[:, j] < 0))
        projected[active] = 0
        directional = np.abs(np.einsum('bij,bj->bi', vectors, projected))/np.maximum(singular*np.linalg.norm(residual, axis=1)[:, None], 1e-300)
        records['condition'].extend(singular[:, 0]/singular[:, -1])
        records['subspace_error'].extend(subspace_error)
        records['null_alignment'].extend(alignment)
        records['retained_gradient'].extend(np.max(np.where(retained, directional, 0), axis=1))
        records['flat'].extend(np.any(~retained, axis=1))
        records['weakest_direction'].extend(vectors[:, -1])
    result.update({k: np.array(v) for k, v in records.items()})
    if not compare_cpu:
        for key in ('physical_error','chi_error','subspace_error','null_alignment'):
            result[key][:] = np.nan
    return result


def main():
    base = ROOT/'build/gpu3b'
    rows = []
    for directory in sorted(base.glob('v*'), key=lambda p: int(p.name[1:])):
        if not (directory/'summary.json').exists(): continue
        for run in json.loads((directory/'summary.json').read_text()):
            case, n, flags = run['case'], run['samples'], run['flags']
            if n < 1000: continue
            a = np.genfromtxt(directory/f'{case}_{n}.csv', delimiter=',', names=True)
            assert len(a) == n and np.all(np.isfinite(a['chi2']))
            request = json.loads((ROOT.parent/'cases'/f'{case}.json.resolved.json').read_text())['request']
            if flags & 2:
                for j, k in enumerate(request['free_to_total']):
                    if k == 3: request['max_bounds'][j] = min(request['max_bounds'][j], 1e9)
                    if k == 6: request['min_bounds'][j] = max(request['min_bounds'][j], 0.)
            y = np.fromfile(directory/f'{case}_{n}_y.bin').reshape(n, -1)
            compare_cpu = run.get('cpu_checked', n) == n
            d = diagnose(a, request, y, compare_cpu)
            nm = np.genfromtxt(ROOT/'build/results'/f'{case}_{n}_NM_convergence.csv', delimiter=',', names=True)
            wins = a['chi2'] <= nm['chi2']*(1+1e-9)
            with (directory/f'{case}_{n}_failures.csv').open('w', newline='') as f:
                w=csv.writer(f);w.writerow(['case','flags','samples','sample','status','LM_chi2','NM_real_chi2','relative_excess'])
                w.writerows([case,flags,n,int(s),int(a['status'][s]),a['chi2'][s],nm['chi2'][s],a['chi2'][s]/nm['chi2'][s]-1] for s in np.flatnonzero(~wins))
            strict = (a['status'] == 1) & (a['gradient_norm'] <= 1e-8)
            explained = ~strict & d['flat'] & (d['retained_gradient'] <= 1e-8) & wins
            bad = (d['subspace_error'] > 1e-10) | (d['chi_error'] > 1e-12)
            row = dict(case=case, samples=n, flags=flags, variant=LABELS.get(flags, str(flags)),
                       objective_failures=int(np.sum(~wins)),
                       no_worse_pct=100*np.mean(wins), converged_pct=100*np.mean(strict), explained_flat_pct=100*np.mean(explained),
                       flat_pct=100*np.mean(d['flat']), iterations_median=float(np.median(a['iterations'])), iterations_p95=float(np.percentile(a['iterations'], 95)),
                       wall_ms=run['wall_ms'], physical_parity_failures=int(np.sum(d['physical_error'] > 1e-10)),
                       subspace_parity_failures=int(np.sum(bad)), max_subspace_error=float(np.max(d['subspace_error'])),
                       max_chi_error=float(np.max(d['chi_error'])), condition_median=float(np.median(d['condition'])),
                       chi_parity_failures=int(np.sum(d['chi_error']>1e-12)),
                       cpu_status_mismatches=int(np.sum(a['status'] != a['cpu_status'])) if compare_cpu else None,
                       verified_flat_only_parameter_failures=int(np.sum((d['physical_error']>1e-10)&d['flat']&~bad&(d['null_alignment']>=.999999))),
                       condition_p95=float(np.percentile(d['condition'], 95)), status_cap_pct=100*np.mean(a['status']==0),
                       status_damping_pct=100*np.mean(a['status']==3),
                       rsh_upper_pct=100*np.mean(a['Rsh_ohm'] == request['max_bounds'][request['free_to_total'].index(3)]),
                       iph_lower_pct=100*np.mean(a['Iph_A'] == request['min_bounds'][-1]) if 'Iph_A' in a.dtype.names else 0.)
            rows.append(row)
            if not compare_cpu:
                for key in ('physical_parity_failures','subspace_parity_failures','max_subspace_error','max_chi_error','chi_parity_failures','verified_flat_only_parameter_failures'):
                    row[key] = None
            with (directory/f'{case}_{n}_diagnostics.csv').open('w', newline='') as f:
                w = csv.writer(f);w.writerow(['sample','condition_relative_J','physical_parameter_error','chi2_relative_error','well_determined_parameter_error','smallest_direction_alignment','retained_gradient','flat','explained',*['null_'+FIELDS[k] for k in request['free_to_total']]])
                w.writerows([s,d['condition'][s],d['physical_error'][s],d['chi_error'][s],d['subspace_error'][s],d['null_alignment'][s],d['retained_gradient'][s],int(d['flat'][s]),int(explained[s]),*d['weakest_direction'][s]] for s in range(n))
            mismatch = d['physical_error'] > 1e-10
            row['mismatch_null_alignment_median'] = (float(np.median(d['null_alignment'][mismatch])) if np.any(mismatch) else 1.) if compare_cpu else None
            print(case, n, flags, f"win={row['no_worse_pct']:.3f} conv={row['converged_pct']:.3f} flat_explained={row['explained_flat_pct']:.3f} p95={row['iterations_p95']:.0f} parity={row['subspace_parity_failures']}/{n}", flush=True)
    if not rows: return
    with (ROOT/'gpu3b-summary.csv').open('w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
    (ROOT/'gpu3b-summary.json').write_text(json.dumps(rows, indent=2))
    if len(sys.argv)>1:
        write_report(rows, int(sys.argv[1]))


def write_report(rows, best):
    import hashlib
    import mpmath as mp
    import xml.etree.ElementTree as ET
    tests=list(ET.parse(ROOT/'gpu3b-tests.xml').getroot().iter('testcase'))
    assert len(tests)==8, 'all eight fresh CTest tests must run'
    assert {t.attrib['name'] for t in tests if t.find('failure') is not None}=={'cpu_gpu_parameter_gate'}, 'unexpected test failure (legacy control is intentionally retained as FAIL)'
    selected = [r for r in rows if r['flags'] == best]
    expected = {(c, n) for c in ['HZB_T247_7p','HZB_T181_6p','HZB_T330_4p','synthetic_forward_4p'] for n in [1000,5000,20000]}
    assert {(r['case'], r['samples']) for r in selected} == expected, 'incomplete best-variant regression matrix'
    assert all(r['physical_parity_failures'] is not None for r in selected), 'best variant requires complete CPU parity checks'
    with (ROOT/'gpu3b-failures.csv').open('w', newline='') as f:
        w=csv.writer(f);w.writerow(['case','flags','samples','sample','status','LM_chi2','NM_real_chi2','relative_excess'])
        failed=0
        for r in selected:
            with (ROOT/f"build/gpu3b/v{best}/{r['case']}_{r['samples']}_failures.csv").open() as source:
                reader=csv.reader(source);next(reader)
                for row in reader:w.writerow(row);failed+=1
        assert failed==sum(r['objective_failures'] for r in selected)
    current = json.loads((ROOT/'build/current_check.json').read_text())
    mp.mp.dps = 80
    inputs = json.loads((ROOT/'build/current_input.json').read_text())
    outputs = json.loads((ROOT/'build/current_output.json').read_text())
    edges = []
    for probe, output in zip(inputs, outputs):
        if not probe['id'].startswith('junction_zero_neighbors'): continue
        i0,n,rs,rsh,*_ = map(mp.mpf,probe['parameters']);a=n*mp.mpf(K)*mp.mpf(probe['T_K'])
        for j, voltage in enumerate(probe['voltages_V']):
            v = mp.mpf(voltage);d=a/rs*mp.lambertw(i0*rs/a*mp.exp(v/a));reference=d+(v-rs*d)/rsh
            edges.append(dict(id=probe['id'], voltage_V=voltage, reference_current_A_80_digits=mp.nstr(reference,80),
                              cpu_current_A=output['cpu_current_A'][j],gpu_current_A=output['gpu_current_A'][j],
                              cpu_relative_error=float(abs(mp.mpf(output['cpu_current_A'][j])-reference)/abs(reference)),
                              gpu_relative_error=float(abs(mp.mpf(output['gpu_current_A'][j])-reference)/abs(reference))))
    (ROOT/'gpu3b-edge.json').write_text(json.dumps(edges,indent=2))
    objective = all(r['no_worse_pct'] >= 99 for r in selected)
    convergence = all(r['converged_pct']+r['explained_flat_pct'] >= 99 and r['iterations_p95'] <= 50 for r in selected)
    parity = all(r['subspace_parity_failures'] == 0 for r in selected)
    old = json.loads((ROOT/'gates.json').read_text());old.pop('gpu3b', None)
    gates = dict(best_flags=best, objective_no_worse_99pct=objective, convergence_or_identifiability_99pct_p95_50=convergence,
                 cpu_gpu_original_parameters_1e_10=all(r['physical_parity_failures']==0 for r in selected),
                 cpu_gpu_well_determined_parameters_1e_10_chi2_1e_12=parity,
                 current_80_digit_1e_12=current['current_passed'], fixed_evaluator_parity_1e_12=current['fixed_evaluator_parity_passed'],
                 jacobian_1e_6=current['jacobian_passed'])
    legacy=[r for r in rows if r['flags']==0]
    gates['legacy_replay']=dict(sample_instances=sum(r['samples'] for r in legacy),
                                original_parameter_failures=sum(r['physical_parity_failures'] for r in legacy),
                                chi2_failures=sum(r['chi_parity_failures'] for r in legacy),
                                verified_flat_only_failures=sum(r['verified_flat_only_parameter_failures'] for r in legacy))
    gates['selected_parity']=dict(sample_instances=sum(r['samples'] for r in selected),
                                  original_parameter_failures=sum(r['physical_parity_failures'] for r in selected),
                                  subspace_or_chi2_failures=sum(r['subspace_parity_failures'] for r in selected),
                                  maximum_relative_chi2_error=max(r['max_chi_error'] for r in selected))
    (ROOT/'gates.json').write_text(json.dumps(dict(**old, gpu3b=gates), indent=2))
    text = ['## gpu3b', '', 'Follow-up, 2026-11-19. JFM product sources were not edited by this job. The original gpu3 section, gate fields and saved NM populations remain above/unchanged. New raw results, paired CPU parameters, exact downloaded noisy inputs and per-sample SVD diagnostics are in `build/gpu3b/v<flags>/`; aggregates are [gpu3b-summary.csv](gpu3b-summary.csv).', '',
            f'**Selected combination: {LABELS.get(best, best)} (flags {best}).** Objective gate: {objective}; convergence/identifiability and iteration gate: {convergence}; new subspace parity gate: {parity}. These are separate requirements; a good objective does not waive parity.', '',
            '### Protocol and variants', '',
            'All timing cells are median of three fresh GPU runs after warm-up, including upload, deterministic noise generation, fit, synchronization and result download. CPU parity and SVD analysis are excluded from GPU timing. The GPU is shared under WDDM. Sample IDs, captured ideal curves, percentage noise and start perturbations match gpu3. Comparator: the preserved gpu3 NM-real population with its three-run timing, **not rerun in gpu3b**; its evaluator has identical bench-current formulas (the numerical fix acts near junction voltage zero). Paired objective tolerance remains LM ≤ NM-real × (1+1e-9). No change to the minimized objective.', '',
            'JFM-identical retains Rsh ≤ 1e15 Ω, the negative captured Iph start and Iph lower bound −1.3302942998033281e-6 A. The sane variant uses Rsh ≤ 1e9 Ω and Iph ≥ 0. Its Iph start is −I at the closest available voltage (0.1 V; no zero-voltage datum exists), then projected to the new bound, giving zero. It therefore tests a different feasible set and is never substituted for the JFM-identical comparison.', '',
            'Log coordinates cover I0, Rs, Rsh and Rsh2; A, alpha and Iph stay linear. A zero Rs bound uses log(Rs+offset), offset=max(|nominal Rs|×1e-12,1e-30 Ω), preserving the zero endpoint. Moré scaling takes the running maximum of each transformed Jacobian column norm; individual log steps are capped at 4 to avoid exponential overflow. Staged uses the 0.1–0.3 V subset for Rsh/Rsh2/alpha, then all voltages for I0/A/Rs with shunts and Iph fixed, then a full joint polish. Its iteration counts include **all stages**; it retains the JFM objective rather than substituting the dissertation RSS objective.', '',
            'The additional conductance experiment uses Gsh=1/Rsh and Gsh2=1/Rsh2, with the same physical bounds, starts, model and objective; I0/Rs can still use log coordinates. Inverting a clipped conductance explicitly restores the exact physical bound endpoint, avoiding a one-ulp interior point with a spurious nonzero projected gradient. This is separately labelled and does not replace the required log-coordinate measurements.', '',
            'Shared FP64 math is a separate numerical variant: exp uses ln(2) range reduction and an 18th-degree Taylor polynomial; log/log1p use a reduced atanh series through degree 39; expm1 and positive-base pow use those same primitives. CPU and CUDA execute the same arithmetic without FMA contraction, rather than independent platform libm functions. Both evaluators are tested against the 80-digit current/Jacobian reference on the original probes and supplemental edges; shared math is not a tolerance waiver or a parameter canonicalization step. Every fit starts independently on CPU and GPU.', '',
            'Delayed gratification uses λ ×2 after rejection and /10 after acceptance. Geodesic acceleration uses central directional second differences at ±0.1 of the LM step; the half-acceleration correction is accepted only when its squared scaled norm ≤0.140625 of the velocity norm. See [Transtrum and Sethna (2012)](https://arxiv.org/abs/1201.5885). A hybrid stall means status !=1: run the same captured NM from its original start, then restart LM at the NM point, retaining the lowest objective. Hybrid iterations include original LM + NM + polish. The optional precision polish evaluates the identical residual using log1p, permits at most 2e-14 relative objective roundoff while the projected gradient decreases, targets 1e-13 and performs at most seven additional stationary iterations. Reported stationarity always uses the declared 1e-8 gradient gate.', '',
            'The legacy control keeps 24 damping trials per iteration; the ablation solver allows 48. Outer LM cap is 300; each preliminary staged fit has cap 100. Timings cover every trial and stage. Status 0 remains an iteration cap, 1 stationary (gradient ≤1e-8 plus f or x criterion), 2 invalid domain, 3 damping exhausted; NM status 4 denotes simplex stagnation. Only status 1 with the gradient criterion is counted as converged. Flat samples are reported separately, never relabelled as status 1.', '', '### T247, separate measurements', '']
    for flags in sorted({r['flags'] for r in rows if r['case']=='HZB_T247_7p'}):
        screen=' (rejected combination; 1000-sample screen only)' if flags in (41,77) else ''
        text += [f'**{LABELS.get(flags, flags)} — flags {flags}{screen}**', '', '| N | χ² no worse than NM-real % | converged % | all flat % | explained nonstationary flat % | iterations median/p95 | GPU ms |', '|---:|---:|---:|---:|---:|---|---:|']
        for r in rows:
            if r['case']=='HZB_T247_7p' and r['flags']==flags:
                text.append(f"| {r['samples']} | {r['no_worse_pct']:.3f} | {r['converged_pct']:.3f} | {r['flat_pct']:.3f} | {r['explained_flat_pct']:.3f} | {r['iterations_median']:.0f}/{r['iterations_p95']:.0f} | {r['wall_ms']:.1f} |")
        text.append('')
    text += ['### Best-combination regressions', '', '| Case | N | no worse % | stationary % | explained flat % | iterations median/p95 | GPU ms |', '|---|---:|---:|---:|---:|---|---:|']
    for r in selected:
        text.append(f"| {r['case']} | {r['samples']} | {r['no_worse_pct']:.3f} | {r['converged_pct']:.3f} | {r['explained_flat_pct']:.3f} | {r['iterations_median']:.0f}/{r['iterations_p95']:.0f} | {r['wall_ms']:.1f} |")
    baseline = [r for r in rows if r['flags']==0]
    text += ['', '### Active bounds of the selected T247 variant', '', '| N | Rsh upper bound % | Iph lower bound % | all flat % | cond(Jrel) median/p95 |', '|---:|---:|---:|---:|---|']
    for r in selected:
        if r['case']=='HZB_T247_7p':
            text.append(f"| {r['samples']} | {r['rsh_upper_pct']:.3f} | {r['iph_lower_pct']:.3f} | {r['flat_pct']:.3f} | {r['condition_median']:.5g}/{r['condition_p95']:.5g} |")
    text += ['', '### Parity and identifiability', '',
             f"Fresh legacy replay: {sum(r['physical_parity_failures'] for r in baseline)}/{sum(r['samples'] for r in baseline)} original parameter failures; {sum(r['chi_parity_failures'] for r in baseline)} relative χ² failures >1e-12; {sum(r['verified_flat_only_parameter_failures'] for r in baseline)} parameter failures meet the flat-direction, retained-subspace, χ² and alignment checks together. Thus the entire original mismatch population is **not** explained solely by null directions. The 4p/6p Jacobians are full rank; their early stopping can leave parameter differences even with equal objective. T247 additionally includes genuinely different unfinished fits. The local direction evidence is saved per sample, rather than inferring identifiability from equal χ² alone.", '',
             'Diagnostics use the physical residual Jacobian in relative coordinates (positive parameters scaled by their fitted magnitude, Iph by |nominal Iph|; Rs near zero uses nominal Rs so a coordinate singularity is not labelled model nonidentifiability). SVD retains singular directions with σᵢ ≥1e-8 σmax. Condition number and the full smallest right-singular vector are saved for every sample. A nonstationary sample is explained as flat only if a direction is discarded, the retained-space projected gradient ≤1e-8, and its objective passes the NM-real comparison. These are local numerical identifiability diagnostics, not a proof of global statistical uniqueness.', '',
             'The new parity gate requires max absolute coefficient of Δp/scales in retained right-singular directions ≤1e-10 **and relative χ² difference ≤1e-12 on every sample**. Original physical parameter gate remains reported separately with its original CPU denominator. Smallest-direction alignment is |vmin·Δp/scales|/||Δp/scales||. A χ² mismatch, a retained-space mismatch, or poor alignment disproves the claim that a sample differs only along the null direction.', '',
             '| Variant | Case | N | original parameter failures | new subspace/χ² failures | max retained Δp | max relative Δχ² | median cond(Jrel) | median null alignment among original failures |', '|---|---|---:|---:|---:|---:|---:|---:|---:|']
    for r in rows:
        if r['flags'] in (0,best):
            text.append(f"| {r['flags']} | {r['case']} | {r['samples']} | {r['physical_parity_failures']} | {r['subspace_parity_failures']} | {r['max_subspace_error']:.5g} | {r['max_chi_error']:.5g} | {r['condition_median']:.5g} | {r['mismatch_null_alignment_median']:.5g} |")
    text += ['', '### Current edge and verification', '',
             'The triggering point is SDRsRsh, I0=1e-12 A, A=1.5, Rs=1e9 Ω, Rsh=1e6 Ω, T=300 K, V=0.001 V. Here V≈Rs I0 and computing u=a(log W−c) loses digits. The repaired branch solves u+(Rs I0)expm1(u/a)=fma(−Rs,I0,V) near zero and computes D=I0 exp(u/a). It preserves the Drobiazg equation. The 80-digit gate includes both adjacent FP64 voltages around 0.001 V; the old fixed evaluator remains unchanged and its disagreement is recorded separately.', '',
             f"Checked {current['points']} representable points and {current['unrepresentable_points']} mathematically overflowing points. Current CPU/mpmath max relative error {current['maximum_relative_error']['cpu_vs_mpmath']:.8g}; GPU/mpmath {current['maximum_relative_error']['gpu_vs_mpmath']:.8g}. 80-digit current gate: {current['current_passed']}; parity with the old buggy fixed evaluator: {current['fixed_evaluator_parity_passed']}.", '',
             f"The triggering junction-zero point and both adjacent FP64 voltages now have maximum relative error {max(max(e['cpu_relative_error'],e['gpu_relative_error']) for e in edges):.8g} over both implementations/platforms. The explicit 80-digit values are in [gpu3b-edge.json](gpu3b-edge.json).", '',
             'Build directory: `GPU-fit-bench/lm/build`. Final build log: `gpu3b-build-final.log`. Every build, test suite and GPU executable invocation used `bash D:/SJCM/01_SemiconductorStudio/tools/agents/build-lock.sh` (batch scripts inherit the lock for all their GPU children). Pure Python preparation, exploratory fitting and SVD analysis ran outside the lock. No git commands. The generator discards a concurrently added product NM stop rule to retain gpu3’s comparator; no product file is changed by this job.', '',
             'Fresh CTest outcome:', '', '```']
    import re
    text += [line for line in (ROOT/'gpu3b-tests.log').read_text().splitlines() if re.match(r'\d+/\d+ Test', line)]
    text += ['```', '', 'Reproduction: build with the existing `build.cmd` under the lock; run `check_current.py prepare` outside it; execute `lm_bench --probe build/current_input.json build/current_output.json` and `ctest --test-dir build --output-on-failure` each under the lock. `run_gpu3b_full.ps1` acquires the lock and measures the complete matrix; `run_gpu3b.ps1 -Variants <comma-separated flags> -Case <case substring> -Samples 0` measures individual variants. Case `_` selects all models. `-SkipCpu` skips parity only for rejected/ablation variants (explicit NaN fields and cpu_checked=0); baseline and both shared-math combinations check every CPU sample. Then run `python analyze_gpu3b.py <best flags>` outside the lock.', '', '### Updated G5 verdict', '',
             ('Conditional YES for the measured **4p, 6p and T247 7p MC models**, with this exact coordinate/scaling/shared-FP64 policy and the captured JFM bounds/start. The measured combination passes objective, convergence/iteration and parity gates. Keep NM-real fallback for cap (0), exhausted damping (3), invalid domain (2), or a failed gradient criterion; retain and expose flat-direction diagnostics even for stationary fits. This does not approve the old native-libm LM or change the failed legacy control gate. Product integration still requires the existing Core command/job and nanobind path and separate product validation.' if objective and convergence and parity and current['current_passed'] and current['jacobian_passed'] else 'Do not approve unconditional LM replacement in JFM: the failed gates above remain blocking. LM may be used experimentally for the models/workloads whose measured rows pass the objective/iteration gates, with NM-real fallback on failed gradient, damping exhaustion, cap or invalid domain. A flat fit must expose identifiability diagnostics rather than claim unique parameters. A fallback is not a waiver of the required parity contract.'), '',
             'No product Core/GUI/nanobind API, full oracle rerun or JFM deployment was added; this is an extension of the standalone experiment.']
    report = (ROOT/'REPORT.md').read_text(encoding='utf-8').split('\n## gpu3b')[0]
    (ROOT/'REPORT.md').write_text(report.rstrip()+'\n\n'+'\n'.join(text)+'\n', encoding='utf-8')
    paths = [p for p in ROOT.iterdir() if p.suffix in {'.cu','.cuh','.py','.ps1','.cmd','.txt'}]
    (ROOT/'gpu3b-sources.sha256').write_text(''.join(hashlib.sha256(p.read_bytes()).hexdigest()+' '+p.name+'\n' for p in sorted(paths)))


if __name__ == '__main__':
    main()
