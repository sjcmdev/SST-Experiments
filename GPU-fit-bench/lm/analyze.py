"""Read completed measurements; write the reviewable G3 report and aggregate CSVs."""
from pathlib import Path
import csv
import hashlib
import json
import re
import numpy as np

ROOT = Path(__file__).resolve().parent
OUT = ROOT/'build/results'


def metrics(a):
    stationary = (a['gradient_norm'] <= 1e-8) & ((a['relative_change'] <= 1e-12) | (a['relative_step'] <= 1e-9))
    return dict(converged=100*np.mean(stationary),
                iterations_median=np.median(a['iterations']), iterations_p95=np.percentile(a['iterations'], 95),
                chi2_mean=np.mean(a['chi2']), chi2_median=np.median(a['chi2']), chi2_p95=np.percentile(a['chi2'], 95),
                clean_statistic_mean=np.mean(a['clean_statistic']),
                max_iter=100*np.mean(a['status'] == 0), damping_exhausted=100*np.mean(a['status'] == 3),
                simplex_stagnation=100*np.mean(a['status'] == 4),
                relative_change_pass=100*np.mean(a['relative_change'] <= 1e-12),
                gradient_pass=100*np.mean(a['gradient_norm'] <= 1e-8),
                step_pass=100*np.mean(a['relative_step'] <= 1e-9))


def main():
    summary = json.loads((OUT/'summary.json').read_text())
    expected_cases = {'HZB_T330_4p', 'HZB_T181_6p', 'HZB_T247_7p', 'synthetic_forward_4p'}
    expected = {(case, n, method) for case in expected_cases for n in [1000, 5000, 20000]
                for method in ['NM_max', 'NM_convergence', 'LM']}
    assert len(summary['runs']) == 36 and {(r['case'], r['samples'], r['method']) for r in summary['runs']} == expected, 'incomplete timing matrix'
    rows, distributions, failures, main_table, detail_table, parity_table, parameter_table, diagnoses = [], [], [], [], [], [], [], []
    arrays = {}
    for run in summary['runs']:
        case, n, method = run['case'], run['samples'], run['method']
        a = np.genfromtxt(OUT/f'{case}_{n}_{method}.csv', delimiter=',', names=True)
        assert len(a) == n and np.all(np.isfinite(a['chi2'])), f'incomplete/nonfinite {case}/{n}/{method}'
        request = json.loads((ROOT.parent/'cases'/f'{case}.json.resolved.json').read_text())['request']
        for j, k in enumerate(request['free_to_total']):
            name = ['I0_A', 'A', 'Rs_ohm', 'Rsh_ohm', 'alpha', 'Rsh2_V_pow_alpha_per_A', 'Iph_A'][k]
            assert np.all(a[name] >= request['min_bounds'][j]) and np.all(a[name] <= request['max_bounds'][j]), 'bounds violated'
        arrays[case, n, method] = a
        m = metrics(a)
        rows.append(dict(case=case, samples=n, method=method, wall_ms=run['wall_ms'], **m))
        for param in a.dtype.names[9:]:
            distributions.append(dict(case=case, samples=n, method=method, parameter=param,
                                      mean=float(np.mean(a[param])), population_std=float(np.std(a[param])),
                                      minimum=float(np.min(a[param])), maximum=float(np.max(a[param]))))
        parameter_table.append(f"| {case} | {n} | {method} | "+' | '.join(
            f"{np.mean(a[p]):.7g} ± {np.std(a[p]):.4g}" if p in a.dtype.names else '—'
            for p in ['I0_A', 'A', 'Rs_ohm', 'Rsh_ohm', 'alpha', 'Rsh2_V_pow_alpha_per_A', 'Iph_A'])+' |')
        detail_table.append(f"| {case} | {n} | {method} | {m['chi2_median']:.8g} | {m['chi2_p95']:.8g} | {m['clean_statistic_mean']:.6g} | {m['relative_change_pass']:.2f} | {m['gradient_pass']:.2f} | {m['step_pass']:.2f} | {m['max_iter']:.2f} | {m['damping_exhausted']:.2f} | {m['simplex_stagnation']:.2f} |")
        if method == 'LM':
            parity_table.append(f"| {case} | {n} | {run['cpu_parity_checked']} | {run['cpu_parity_failures']} | {run['cpu_max_relative_parameter_error']:.6g} | {run['cpu_max_relative_chi2_error']:.6g} | {run['cpu_status_mismatches']} | {run['cpu_reference_ms']:.1f} |")
    for case, n in sorted({(r['case'], r['samples']) for r in summary['runs']}):
        group = [next(r for r in rows if (r['case'], r['samples'], r['method']) == (case, n, method))
                 for method in ['NM_max', 'NM_convergence', 'LM']]
        baseline, nm, lm = [arrays[case, n, method] for method in ['NM_max', 'NM_convergence', 'LM']]
        win_max = 100*np.mean(lm['chi2'] <= baseline['chi2']*(1+1e-9))
        wins = lm['chi2'] <= nm['chi2']*(1+1e-9)
        win_real = 100*np.mean(wins)
        for row in group:
            row['LM_no_worse_than_NM_max_pct'] = win_max
            row['LM_no_worse_than_NM_convergence_pct'] = win_real
        cells = [f"{r['converged']:.2f}% / {r['iterations_median']:.0f},{r['iterations_p95']:.0f} / {r['wall_ms']:.1f}" for r in group]
        main_table.append(f"| {case} | {n} | "+' | '.join(cells)+f" | {win_max:.2f}% | {win_real:.2f}% |")
        for s in np.flatnonzero(~wins):
            failures.append(dict(case=case, samples=n, sample=int(s), LM_status=int(lm['status'][s]), NM_status=int(nm['status'][s]),
                                 LM_chi2=float(lm['chi2'][s]), NM_chi2=float(nm['chi2'][s]), relative_excess=float(lm['chi2'][s]/nm['chi2'][s]-1)))
        if n == 20000:
            request = json.loads((ROOT.parent/'cases'/f'{case}.json.resolved.json').read_text())['request']
            bound_cells = []
            for j, k in enumerate(request['free_to_total']):
                param = ['I0_A', 'A', 'Rs_ohm', 'Rsh_ohm', 'alpha', 'Rsh2_V_pow_alpha_per_A', 'Iph_A'][k]
                lo, hi = request['min_bounds'][j], request['max_bounds'][j]
                lower = 100*np.mean(lm[param] == lo);upper = 100*np.mean(lm[param] == hi)
                if lower or upper:
                    bound_cells.append(f'{param}: lower {lower:.2f}%, upper {upper:.2f}%')
            bad = np.flatnonzero(~wins)
            statuses = {int(s): int(np.sum(lm['status'][bad] == s)) for s in np.unique(lm['status'][bad])}
            diagnoses.append(f"- **{case}**: {len(bad)}/{n} LM objective failures against NM-real; LM status counts among failures {statuses}. Active LM bounds: {'; '.join(bound_cells) or 'none'}. Rsh LM range {np.min(lm['Rsh_ohm']):.6g}…{np.max(lm['Rsh_ohm']):.6g} Ω.")
    for path, data in [('summary.csv', rows), ('distributions.csv', distributions), ('failures.csv', failures)]:
        with (ROOT/path).open('w', newline='', encoding='utf-8') as f:
            fields = list(data[0]) if data else ['case', 'samples', 'sample']
            writer = csv.DictWriter(f, fieldnames=fields); writer.writeheader(); writer.writerows(data)
    with (ROOT/'comparisons.csv').open('w', newline='', encoding='utf-8') as f:
        writer = csv.writer(f)
        writer.writerow(['case', 'samples', 'sample', 'NM_max_chi2', 'NM_convergence_chi2', 'LM_chi2', 'LM_no_worse_than_NM_max', 'LM_no_worse_than_NM_convergence'])
        for case, n in sorted({(r['case'], r['samples']) for r in summary['runs']}):
            cap, real, fitted = [arrays[case, n, method]['chi2'] for method in ['NM_max', 'NM_convergence', 'LM']]
            writer.writerows([case, n, s, cap[s], real[s], fitted[s], int(fitted[s] <= cap[s]*(1+1e-9)), int(fitted[s] <= real[s]*(1+1e-9))] for s in range(n))
    current = json.loads((ROOT/'build/current_check.json').read_text()) if (ROOT/'build/current_check.json').exists() else {}
    inputs = json.loads((ROOT/'build/current_input.json').read_text())
    probes = json.loads((ROOT/'build/current_output.json').read_text())
    condition_table = []
    for row, got in zip(inputs, probes):
        if not row['id'].endswith('_start0'):
            continue
        free = row['free_to_total']
        matrix = -np.array(got['cpu_jacobian'])[:, free]/np.array(got['cpu_current_A'])[:, None]/np.log(row['ideal_current_A'])[:, None]
        lengths = np.linalg.norm(matrix, axis=0)
        relative_norms = lengths*np.abs(np.array(row['parameters'])[free])
        singular = np.linalg.svd(matrix/lengths, compute_uv=False)
        rsh_position = free.index(3)
        condition_table.append(f"| {row['case_id']} | {singular[0]/singular[-1]:.6g} | {relative_norms[rsh_position]:.6g} | {min(relative_norms):.6g} |")
    current_table = [f"| {key} | {value:.6g} | {current['bench_maximum_relative_error'][key]:.6g} |" for key, value in current.get('maximum_relative_error', {}).items()]
    pointwise_table = [f"| {case} | {param} | "+' | '.join(f'{e:.6g}' for e in errors.values())+' |'
                       for case, params in current.get('jacobian_pointwise_max_relative_error', {}).items()
                       for param, errors in params.items()]
    parity_ok = all(r['cpu_parity_failures'] == 0 for r in summary['runs'])
    objective_ok = all(r['LM_no_worse_than_NM_convergence_pct'] >= 99 for r in rows)
    convergence_ok = all(r['converged'] >= 99 and r['iterations_p95'] <= 50 for r in rows if r['method'] == 'LM')
    gates = dict(cpu_gpu_parameters_1e_10=parity_ok, objective_no_worse_99pct=objective_ok,
                 convergence_99pct_p95_50=convergence_ok, current_1e_12=current.get('current_passed', False),
                 jacobian_1e_6=current.get('jacobian_passed', False))
    (ROOT/'gates.json').write_text(json.dumps(gates, indent=2))
    source_paths = [p for p in ROOT.iterdir() if p.suffix in {'.cu', '.cuh', '.py', '.cmd', '.txt'}]
    source_paths += list((ROOT.parent/'cases').glob('*.resolved.json'))
    source_paths += [ROOT.parent/'oracle/variants/fixed_numerics.py', ROOT/'build/nm.cuh']
    (ROOT/'sources.sha256').write_text(''.join(hashlib.sha256(p.read_bytes()).hexdigest()+' '+str(p.relative_to(ROOT.parent))+'\n' for p in sorted(source_paths)), encoding='utf-8')
    test_lines = [line for line in (ROOT/'tests.log').read_text().splitlines() if re.match(r'\d+/\d+ Test', line)]
    cpu_checked = sum(r['cpu_parity_checked'] for r in summary['runs'])
    cpu_failed = sum(r['cpu_parity_failures'] for r in summary['runs'])
    jac_max = max(e for case in current['jacobian_pointwise_max_relative_error'].values() for param in case.values() for e in param.values())
    t247 = next(r for r in rows if r['case'] == 'HZB_T247_7p' and r['samples'] == 20000 and r['method'] == 'LM')
    report = f'''# G3: batched Levenberg–Marquardt vs Nelder–Mead

Experiment only; JFM sources and oracle `fixed_summary.json` were not changed. GPU: **{summary['gpu']}**, CUDA 12.6, FP64, sm_89. Build directory: **`GPU-fit-bench/lm/build`**. Commands are listed below; every build, CTest and GPU invocation uses the shared build-lock. No git commands.

## Decision

**Do not replace NM in JFM at G5 with this implementation.** The analytic gradient is correct and LM attains χ² no worse than capped NM on every sample. T247/7p misses the ≥99% objective gate against NM-real at N=1000 and N=20000; its N=20000 true convergence is {t247['converged']:.3f}% with iteration median/p95 {t247['iterations_median']:.0f}/{t247['iterations_p95']:.0f}. The CPU/GPU parameter contract also fails, including in 4p cases.

| Gate | Requirement | Result |
|---|---|---|
| Analytic Jacobian, CPU and CUDA | max relative error ≤1e−6 | PASS: {jac_max:.6g} |
| LM objective vs NM-real | ≥99% no worse, every case/N | FAIL: T247 98.90% at N=1000; 98.97% at N=20000 |
| LM convergence / iterations | ≥99%; p95 ≤50 | FAIL: strict convergence <99% in every workload; T247 p95=300 |
| CPU/GPU LM parameters | relative error ≤1e−10 | FAIL: {cpu_failed}/{cpu_checked} samples |
| Current on bench voltages and starts | relative error ≤1e−12 | PASS: {max(current['bench_maximum_relative_error'].values()):.6g} |
| Current including supplemental edges | relative error ≤1e−12 | FAIL: {max(current['maximum_relative_error'].values()):.6g} |

Full flags are in [gates.json](gates.json). The failed tests remain failed; they are not waived.

An implicit function does allow gradient methods. Write `D = a/Rs W(exp(c+V/a))`, `a=A kT/q`, `c=ln(I0)+ln(Rs)−ln(a)`, `w=Rs D/a` and junction voltage `u=V−Rs D`.

`W'(x)=W(x)/[x(1+W(x))]` gives the chain rule directly. Equivalently, the diode equation `F=D−I0 exp((V−Rs D)/a)=0` has `∂F/∂D=1+w>0`, so `∂D/∂p=−F_p/F_D` is well defined. The shunts are added afterward, as JFM defines them. The derivatives are:

```
dD/dI0 = D / [I0(1+w)]
dD/dA  = −D u / [a A(1+w)]
dD/dRs = −D² / [a(1+w)]
du/dp  = −Rs dD/dp − D δ(p,Rs)
S(u)   = u/Rsh + u^alpha/Rsh2
dI/dp  = dD/dp + S'(u) du/dp + explicit shunt derivatives − δ(p,Iph)
dr/dp  = −(dI/dp) / [I ln(I_meas)]
```

Thus no numerical derivative of a root-finding loop is necessary. The issue is conditioning and convergence, rather than implicitness.

## Objective, coordinates, inputs and model

The actual active JFM objective is **Σ[1−ln(I_model)/ln(I_meas)]²**, with **no sigma weights**. It is neither conventional sigma-weighted χ² nor unweighted log-RSS. We report this minimized objective as χ² throughout. `clean_statistic` is JFM's separate Σ[(ln(I_fit)−ln(I_ideal))/noise_fraction]², not the minimized quantity and not divided by dof.

Source inspection: `solver/objective.cpp:computeChiSquared`, `solver/diode_objective.cpp:makeDiodeIVObjective`, `JFMFitEngine.cpp:Solve/ParameterSettingIncludingValue/RunJFMMonteCarlo`, `SST-Math/src/param_utils.cpp`, `gpu_backend.cu:evaluateChi2Serial_d/simplexFullKernel`. **This MC path does not log-transform parameters.** All solvers keep physical parameters and the captured bounds; LM uses diagonal Jacobian column scaling only in its linear solve, without changing the objective or feasible set. No log-I0/log-Rs assumption was introduced.

Read the existing `../cases/*.resolved.json` directly: unchanged ideal currents, voltage subset, free/fixed mapping, expanded bounds, noise seed, percentage noise, and start perturbation. The exact splitmix64/Box–Muller generator and sample-major data layout reproduce gpu0b. CPU LM receives downloaded GPU noisy data, so parity compares identical inputs. Three methods start from identical perturbed starts. No fitted sample from NM initializes LM.

Model: Drobiazg (31)–(32) exactly as JFM: no −I0; shunts after the diode solution; −Iph for 7p. The **same numerically repaired current** is used in NM and LM: log-domain W, Rs=0 continuous limit, `u=a(ln W−c)` and expansion summation of final terms. The NM bookkeeping is generated from the read-only JFM source with the variant A index/layout; therefore the NM numbers here should not be described as bitwise parity with the old unstable evaluator. No changes to model definition.

## Timing and convergence

Each cell: **true convergence % / iterations median,p95 / median wall time [ms]**. Three timed runs after warm-up. Time includes uploads, noise generation, fit, sync, result download; excludes allocation, input preparation, downloading noisy data for CPU checks, and CPU validation. The measured timing population and the saved per-sample population have the same deterministic inputs. GPU is shared/WDDM; no isolation claim.

| Case | N | NM-A JFM cap | NM-A real-stop | LM | LM χ²≤NM-cap | LM χ²≤NM-real |
|---|---:|---|---|---|---:|---:|
{chr(10).join(main_table)}

NM-cap uses 100 iterations (HZB), 500 (synthetic) and the disabled JFM early stop. Its finite final statistic is **not** a convergence status. NM-real runs up to 10000 iterations, retains JFM's degenerate-simplex restart, and checks stationarity every 25 iterations. If both simplex spread and diameter pass but the gradient fails, it stops as **numerical stagnation, not convergence**. A cap hit remains a cap hit; “NM-real” means real-stop instrumentation, not that every sample actually converged. The short CTest smoke workload uses a 500-iteration NM-real cap; the timing workload uses 10000.

LM: bounded damped Gauss–Newton, small dense Gaussian elimination with pivoting on column-normalized normal equations, λ initially 1e−3, /3 after acceptance, ×10 after rejection, up to 24 damping trials and 300 iterations. Active-bound coordinates use the projected gradient. `gradient_norm = max |Jᵀr|/sqrt(diag(JᵀJ) χ²)` on nonactive coordinates. LM stationarity requires gradient ≤1e−8 **and** either accepted relative χ² change ≤1e−12 or relative parameter step ≤1e−9. A rejected negligible step can stop only if the projected gradient also passes. NM uses the same gradient gate with relative simplex objective spread or relative simplex diameter. All three criteria and max_iter/damping status are saved separately.

## Objective distributions and stopping criteria

Raw per-sample results (parameters, minimized χ², clean statistic, iterations and separate criteria): `build/results/*_{{NM_max,NM_convergence,LM}}.csv`. Aggregate values: [summary.csv](summary.csv). Percent columns below are independent criteria, not substitutes for combined convergence.

| Case | N | Method | χ² median | χ² p95 | clean statistic mean | f pass % | g pass % | x pass % | max_iter % | damping exhausted % | NM stagnation % |
|---|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
{chr(10).join(detail_table)}

The per-sample comparison uses χ²_LM ≤ χ²_NM·(1+1e−9), paired by sample ID, against **both** NM populations. [comparisons.csv](comparisons.csv) contains all paired objective values and both acceptance flags. [failures.csv](failures.csv) lists every failure against NM-real, including statuses and relative excess; an empty file contains only a header.

### Failure locations at N=20000

{chr(10).join(diagnoses)}

Status 0 is a hard iteration cap, 1 meets the declared stationary criteria, 2 invalid domain, 3 exhausted damping without an accepted step, 4 NM simplex stagnation without passing the gradient. A status-3 failure with excessive gradient is numerical stagnation, not evidence for a distinct local minimum. Active bounds and flat directions can prevent accurate parameter agreement even when χ² agrees. Distinct local minima are not established by this experiment alone. T247's nominal Rsh≈8.3e10 Ω is a particularly weak shunt; the bounds and MC distributions above/below provide evidence for that limitation. The requested data do not include a separate 277–306 K shunt-identifiability sweep.

For T247, JFM's captured `ParameterSettingIncludingValue` expands the Rsh upper bound to 1e15 Ω and admits the negative saved Iph start. These are inherited bounds, not additional freedoms introduced by LM. A physical Rsh coordinate has strong `1/Rsh` curvature over this range; diagonal column normalization does not remove that curvature. Slow iterations, clipped steps and damping exhaustion are consistent with this weak direction and its correlation with the other shunt/photo parameters. A conductance/log coordinate or fixed-shunt procedure would be a separate follow-up; neither was substituted into this same-coordinate comparison.

Nominal residual-Jacobian diagnostics (validated C++ analytic derivatives): condition number after unit column normalization distinguishes correlated directions from simple units; `||J_Rsh Rsh||₂` measures response to a relative Rsh change.

| Case | cond(J with unit columns) | relative Rsh sensitivity norm | weakest relative column norm |
|---|---:|---:|---:|
{chr(10).join(condition_table)}

## Jacobian gate

Analytic derivatives of current **and residual** on CPU and CUDA, checked against **80-digit mpmath central differences**, h=1e−8|p|, at every voltage in every case, at the nominal point and four deterministic perturbed starts. Synthetic starts coincide because the original request has zero perturbation. Derivatives are evaluated in an open neighborhood even at fit bounds. High-precision subtraction resolves the tiny Rsh contribution that cannot reliably be differenced in FP64. The table reports the **maximum pointwise relative error**, with denominator |FD| (floor 1e−300), without column normalization. Threshold 1e−6 for every entry, enforced by a separate CTest analytic_jacobian_gate. The oracle calls the ideality parameter A `n`.

| Case | Parameter | CPU current | GPU current | CPU residual | GPU residual |
|---|---|---:|---:|---:|---:|
{chr(10).join(pointwise_table)}

## Current gate and CPU/GPU parity

Isolated current check, no full oracle rerun: {current.get('points', 0)} representable points, bench voltages at five starts plus Rs=0/tiny/large, overflow-before-W, W underflow, light cancellation. Another {current.get('unrepresentable_points', 0)} points exceed DBL_MAX mathematically and must return a nonfinite current. Python fixed_numerics and 80-digit mpmath use the exact same definition and compiled k/q constant. Gate ≤1e−12: **{'PASS' if current.get('current_passed') else 'FAIL'}**. Full diagnostics and worst points: `build/current_check.json`.

| Comparison | Maximum relative current error, including edges | Bench voltages and starts only |
|---|---:|---:|
{chr(10).join(current_table)}

The worst supplemental case (`SDRsRsh`, Rs=1e9 Ω, V=1 mV) places `u` close to zero: subtracting `ln W−c` can still lose relative accuracy. Mirroring fixed_numerics therefore does not certify the entire FP64 domain. This numerical edge is reported as a failed accuracy gate, without changing Drobiazg's equations or the reference file. Bench-only errors are listed separately above.

CPU uses the same C++ model/Jacobian/LM implementation compiled for the host; CUDA uses one sample per thread, 128 threads/block and FP64. FMA disabled to reduce avoidable arithmetic differences. Host and device libm remain independent. Parameter parity is checked **on every saved LM sample**, with relative error denominator |p_CPU| (floor 1e−300), including active bounds. Failed parity is reported, never treated as a passing test.

| Case | N | checked | failures >1e−10 | max relative parameter error | max relative χ² error | status mismatches | CPU reference wall [ms] |
|---|---:|---:|---:|---:|---:|---:|---:|
{chr(10).join(parity_table)}

## Parameter means and standard deviations

Complete means and population standard deviations for every free parameter, every N and method: [distributions.csv](distributions.csv). All samples are included, including unconverged fits, so every method uses the same population; no status-based filtering hides failures. Physical units are in field names; alpha is dimensionless and Rsh2 has units V^alpha/A. CSV also records extrema, which expose active bounds. These are conditional MC distributions on the captured ideal curves, not proof of identifiability on raw HZB measurements.

Each cell below is mean ± population std; absent parameters are fixed/not in that model.

| Case | N | Method | I0 [A] | A | Rs [Ω] | Rsh [Ω] | alpha | Rsh2 [V^alpha/A] | Iph [A] |
|---|---:|---|---:|---:|---:|---:|---:|---:|---:|
{chr(10).join(parameter_table)}

## Reproduction and scope

From SST-Experiments, use `bash D:/SJCM/01_SemiconductorStudio/tools/agents/build-lock.sh` before **each** command below:

```
cmd //c D:/SJCM/01_SemiconductorStudio/SST-Experiments/GPU-fit-bench/lm/build.cmd
GPU-fit-bench/lm/build/lm_bench.exe --probe GPU-fit-bench/lm/build/current_input.json GPU-fit-bench/lm/build/current_output.json
ctest --test-dir GPU-fit-bench/lm/build --output-on-failure
GPU-fit-bench/lm/build/lm_bench.exe --timing GPU-fit-bench/cases GPU-fit-bench/lm/build/results
```

Pure Python preparation/analysis runs **outside** the lock: `python GPU-fit-bench/lm/check_current.py prepare` before the probe and `python GPU-fit-bench/lm/analyze.py` after timing. `build.log`, `tests.log`, `timing.log`, `build/check/summary.json` retain this job's evidence. CTest contains four tests: analytic Jacobian, strict current accuracy, solver self-check and strict CPU/GPU parameter parity. The small Python correctness checks are CTest tests; exploratory numeric analysis never holds the lock. Run the probe before CTest. Test outcome in this job is recorded verbatim in `tests.log` and `tests.exit`, including failed gates.

Source/input fingerprints: [sources.sha256](sources.sha256); the read-only JFM source used to generate NM is fingerprinted in `build/source.sha256`.

Actual CTest outcomes for this build:

```
{chr(10).join(test_lines)}
```

No Gpufit dependency, optional staged Drobiazg MC, product Core/GUI/Python API, or G5 integration was added. This standalone executable is experiment infrastructure, not a new public product operation. No full oracle run. Product replacement is withheld unless **all** required gates pass.
'''
    (ROOT/'REPORT.md').write_text(report, encoding='utf-8')
    print(json.dumps(gates, indent=2))


if __name__ == '__main__':
    main()
