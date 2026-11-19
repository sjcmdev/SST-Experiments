# G3: batched Levenberg–Marquardt vs Nelder–Mead

Experiment only; JFM sources and oracle `fixed_summary.json` were not changed. GPU: **NVIDIA GeForce RTX 4060**, CUDA 12.6, FP64, sm_89. Build directory: **`GPU-fit-bench/lm/build`**. Commands are listed below; every build, CTest and GPU invocation uses the shared build-lock. No git commands.

## Decision

**Do not replace NM in JFM at G5 with this implementation.** The analytic gradient is correct and LM attains χ² no worse than capped NM on every sample. T247/7p misses the ≥99% objective gate against NM-real at N=1000 and N=20000; its N=20000 true convergence is 73.395% with iteration median/p95 198/300. The CPU/GPU parameter contract also fails, including in 4p cases.

| Gate | Requirement | Result |
|---|---|---|
| Analytic Jacobian, CPU and CUDA | max relative error ≤1e−6 | PASS: 2.09515e-14 |
| LM objective vs NM-real | ≥99% no worse, every case/N | FAIL: T247 98.90% at N=1000; 98.97% at N=20000 |
| LM convergence / iterations | ≥99%; p95 ≤50 | FAIL: strict convergence <99% in every workload; T247 p95=300 |
| CPU/GPU LM parameters | relative error ≤1e−10 | FAIL: 29356/104000 samples |
| Current on bench voltages and starts | relative error ≤1e−12 | PASS: 3.47055e-15 |
| Current including supplemental edges | relative error ≤1e−12 | FAIL: 1.71817e-11 |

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
| HZB_T181_6p | 1000 | 0.00% / 100,100 / 363.6 | 0.10% / 850,1150 / 6365.5 | 98.30% / 18,31 / 217.1 | 100.00% | 100.00% |
| HZB_T181_6p | 5000 | 0.00% / 100,100 / 724.0 | 0.06% / 850,1175 / 12735.5 | 98.22% / 18,32 / 405.1 | 100.00% | 100.00% |
| HZB_T181_6p | 20000 | 0.00% / 100,100 / 2504.2 | 0.04% / 850,1175 / 49055.1 | 98.10% / 18,31 / 1464.7 | 100.00% | 100.00% |
| HZB_T247_7p | 1000 | 0.00% / 100,100 / 466.5 | 0.00% / 850,4027 / 22194.5 | 74.40% / 194,300 / 2106.7 | 100.00% | 98.90% |
| HZB_T247_7p | 5000 | 0.00% / 100,100 / 917.2 | 0.00% / 850,4100 / 48976.1 | 74.32% / 195,300 / 4119.5 | 100.00% | 99.06% |
| HZB_T247_7p | 20000 | 0.00% / 100,100 / 3292.8 | 0.00% / 850,3975 / 156724.5 | 73.39% / 198,300 / 13963.4 | 100.00% | 98.97% |
| HZB_T330_4p | 1000 | 0.00% / 100,100 / 281.6 | 0.40% / 250,300 / 1226.4 | 98.90% / 7,7 / 55.9 | 100.00% | 100.00% |
| HZB_T330_4p | 5000 | 0.00% / 100,100 / 556.3 | 0.40% / 250,300 / 2456.6 | 98.92% / 7,7 / 83.8 | 100.00% | 100.00% |
| HZB_T330_4p | 20000 | 0.00% / 100,100 / 1945.2 | 0.35% / 250,300 / 8354.8 | 98.69% / 7,7 / 221.8 | 100.00% | 100.00% |
| synthetic_forward_4p | 1000 | 3.20% / 500,500 / 2099.4 | 4.50% / 225,275 / 889.8 | 98.60% / 7,9 / 49.4 | 100.00% | 100.00% |
| synthetic_forward_4p | 5000 | 2.90% / 500,500 / 4093.7 | 4.32% / 225,275 / 1771.6 | 98.86% / 7,9 / 70.8 | 100.00% | 100.00% |
| synthetic_forward_4p | 20000 | 3.23% / 500,500 / 14258.1 | 4.18% / 225,275 / 6675.9 | 98.48% / 7,9 / 230.9 | 100.00% | 100.00% |

NM-cap uses 100 iterations (HZB), 500 (synthetic) and the disabled JFM early stop. Its finite final statistic is **not** a convergence status. NM-real runs up to 10000 iterations, retains JFM's degenerate-simplex restart, and checks stationarity every 25 iterations. If both simplex spread and diameter pass but the gradient fails, it stops as **numerical stagnation, not convergence**. A cap hit remains a cap hit; “NM-real” means real-stop instrumentation, not that every sample actually converged. The short CTest smoke workload uses a 500-iteration NM-real cap; the timing workload uses 10000.

LM: bounded damped Gauss–Newton, small dense Gaussian elimination with pivoting on column-normalized normal equations, λ initially 1e−3, /3 after acceptance, ×10 after rejection, up to 24 damping trials and 300 iterations. Active-bound coordinates use the projected gradient. `gradient_norm = max |Jᵀr|/sqrt(diag(JᵀJ) χ²)` on nonactive coordinates. LM stationarity requires gradient ≤1e−8 **and** either accepted relative χ² change ≤1e−12 or relative parameter step ≤1e−9. A rejected negligible step can stop only if the projected gradient also passes. NM uses the same gradient gate with relative simplex objective spread or relative simplex diameter. All three criteria and max_iter/damping status are saved separately.

## Objective distributions and stopping criteria

Raw per-sample results (parameters, minimized χ², clean statistic, iterations and separate criteria): `build/results/*_{NM_max,NM_convergence,LM}.csv`. Aggregate values: [summary.csv](summary.csv). Percent columns below are independent criteria, not substitutes for combined convergence.

| Case | N | Method | χ² median | χ² p95 | clean statistic mean | f pass % | g pass % | x pass % | max_iter % | damping exhausted % | NM stagnation % |
|---|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| HZB_T181_6p | 1000 | NM_max | 1.9478954e-05 | 2.8816653e-05 | 11.9921 | 0.00 | 0.00 | 0.00 | 100.00 | 0.00 | 0.00 |
| HZB_T181_6p | 1000 | NM_convergence | 1.7785496e-05 | 2.3068714e-05 | 6.04468 | 100.00 | 0.10 | 100.00 | 0.00 | 0.00 | 99.90 |
| HZB_T181_6p | 1000 | LM | 1.7785496e-05 | 2.3068714e-05 | 6.04468 | 99.10 | 98.30 | 8.80 | 0.00 | 1.70 | 0.00 |
| HZB_T181_6p | 5000 | NM_max | 1.9562733e-05 | 2.9293276e-05 | 11.9741 | 0.00 | 0.00 | 0.00 | 100.00 | 0.00 | 0.00 |
| HZB_T181_6p | 5000 | NM_convergence | 1.78107e-05 | 2.3107958e-05 | 6.01813 | 100.00 | 0.06 | 99.96 | 0.00 | 0.00 | 99.94 |
| HZB_T181_6p | 5000 | LM | 1.78107e-05 | 2.3107958e-05 | 6.01813 | 98.96 | 98.22 | 9.14 | 0.00 | 1.78 | 0.00 |
| HZB_T181_6p | 20000 | NM_max | 1.9596804e-05 | 2.8970801e-05 | 11.9764 | 0.00 | 0.00 | 0.00 | 100.00 | 0.00 | 0.00 |
| HZB_T181_6p | 20000 | NM_convergence | 1.7846299e-05 | 2.3165767e-05 | 6.03755 | 100.00 | 0.04 | 99.97 | 0.00 | 0.00 | 99.96 |
| HZB_T181_6p | 20000 | LM | 1.7846299e-05 | 2.3165767e-05 | 6.03755 | 99.04 | 98.10 | 9.38 | 0.00 | 1.90 | 0.00 |
| HZB_T247_7p | 1000 | NM_max | 5.6560762e-05 | 8.4110328e-05 | 19.7285 | 0.00 | 0.00 | 0.00 | 100.00 | 0.00 | 0.00 |
| HZB_T247_7p | 1000 | NM_convergence | 5.3054173e-05 | 7.2955693e-05 | 5.99994 | 100.00 | 0.00 | 100.00 | 0.00 | 0.00 | 100.00 |
| HZB_T247_7p | 1000 | LM | 5.288164e-05 | 7.2622972e-05 | 6.78762 | 75.80 | 74.50 | 6.40 | 23.50 | 2.10 | 0.00 |
| HZB_T247_7p | 5000 | NM_max | 5.7036354e-05 | 8.6836017e-05 | 21.3489 | 0.00 | 0.00 | 0.00 | 100.00 | 0.00 | 0.00 |
| HZB_T247_7p | 5000 | NM_convergence | 5.3148438e-05 | 7.3239621e-05 | 5.85126 | 100.00 | 0.00 | 100.00 | 0.00 | 0.00 | 100.00 |
| HZB_T247_7p | 5000 | LM | 5.3001415e-05 | 7.3114014e-05 | 6.62814 | 75.38 | 74.44 | 6.34 | 24.20 | 1.54 | 0.00 |
| HZB_T247_7p | 20000 | NM_max | 5.7178595e-05 | 8.6980241e-05 | 21.4657 | 0.00 | 0.00 | 0.00 | 100.00 | 0.00 | 0.00 |
| HZB_T247_7p | 20000 | NM_convergence | 5.339551e-05 | 7.3172842e-05 | 5.85663 | 100.00 | 0.00 | 100.00 | 0.01 | 0.00 | 100.00 |
| HZB_T247_7p | 20000 | LM | 5.3168916e-05 | 7.298975e-05 | 6.6415 | 74.43 | 73.51 | 6.38 | 25.17 | 1.49 | 0.00 |
| HZB_T330_4p | 1000 | NM_max | 4.8152752e-05 | 6.7697933e-05 | 5.80801 | 0.00 | 0.00 | 0.00 | 100.00 | 0.00 | 0.00 |
| HZB_T330_4p | 1000 | NM_convergence | 4.7403546e-05 | 6.7092769e-05 | 4.35766 | 100.00 | 0.40 | 99.90 | 0.00 | 0.00 | 99.60 |
| HZB_T330_4p | 1000 | LM | 4.7403546e-05 | 6.7092769e-05 | 4.35766 | 99.60 | 98.90 | 23.50 | 0.00 | 1.10 | 0.00 |
| HZB_T330_4p | 5000 | NM_max | 4.7972967e-05 | 6.7350756e-05 | 5.85293 | 0.00 | 0.00 | 0.00 | 100.00 | 0.00 | 0.00 |
| HZB_T330_4p | 5000 | NM_convergence | 4.7149159e-05 | 6.6247908e-05 | 4.2735 | 100.00 | 0.40 | 99.84 | 0.00 | 0.00 | 99.60 |
| HZB_T330_4p | 5000 | LM | 4.7149159e-05 | 6.6247908e-05 | 4.2735 | 99.60 | 98.92 | 22.06 | 0.00 | 1.08 | 0.00 |
| HZB_T330_4p | 20000 | NM_max | 4.8109355e-05 | 6.782206e-05 | 5.86731 | 0.00 | 0.00 | 0.00 | 100.00 | 0.00 | 0.00 |
| HZB_T330_4p | 20000 | NM_convergence | 4.736117e-05 | 6.668764e-05 | 4.29969 | 100.00 | 0.35 | 99.87 | 0.00 | 0.00 | 99.65 |
| HZB_T330_4p | 20000 | LM | 4.736117e-05 | 6.668764e-05 | 4.29969 | 99.35 | 98.69 | 22.34 | 0.00 | 1.31 | 0.00 |
| synthetic_forward_4p | 1000 | NM_max | 0.0011612928 | 0.0016067239 | 4.1544 | 73.50 | 4.10 | 71.50 | 100.00 | 0.00 | 0.00 |
| synthetic_forward_4p | 1000 | NM_convergence | 0.0011612928 | 0.0016067239 | 4.1544 | 100.00 | 4.50 | 96.80 | 0.00 | 0.00 | 95.50 |
| synthetic_forward_4p | 1000 | LM | 0.0011612928 | 0.0016067239 | 4.1544 | 99.60 | 98.60 | 2.70 | 0.00 | 1.40 | 0.00 |
| synthetic_forward_4p | 5000 | NM_max | 0.0011574962 | 0.0016125954 | 4.11398 | 75.74 | 3.68 | 73.52 | 100.00 | 0.00 | 0.00 |
| synthetic_forward_4p | 5000 | NM_convergence | 0.0011574962 | 0.0016125954 | 4.11398 | 100.00 | 4.32 | 96.86 | 0.00 | 0.00 | 95.68 |
| synthetic_forward_4p | 5000 | LM | 0.0011574962 | 0.0016125954 | 4.11398 | 99.72 | 98.86 | 2.92 | 0.00 | 1.14 | 0.00 |
| synthetic_forward_4p | 20000 | NM_max | 0.0011575457 | 0.0016104776 | 4.15399 | 75.72 | 4.12 | 73.42 | 100.00 | 0.00 | 0.00 |
| synthetic_forward_4p | 20000 | NM_convergence | 0.0011575457 | 0.0016104776 | 4.15399 | 100.00 | 4.18 | 97.09 | 0.00 | 0.00 | 95.82 |
| synthetic_forward_4p | 20000 | LM | 0.0011575457 | 0.0016104776 | 4.15399 | 99.59 | 98.48 | 3.37 | 0.00 | 1.52 | 0.00 |

The per-sample comparison uses χ²_LM ≤ χ²_NM·(1+1e−9), paired by sample ID, against **both** NM populations. [comparisons.csv](comparisons.csv) contains all paired objective values and both acceptance flags. [failures.csv](failures.csv) lists every failure against NM-real, including statuses and relative excess; an empty file contains only a header.

### Failure locations at N=20000

- **HZB_T181_6p**: 0/20000 LM objective failures against NM-real; LM status counts among failures {}. Active LM bounds: none. Rsh LM range 29156.8…30123.2 Ω.
- **HZB_T247_7p**: 206/20000 LM objective failures against NM-real; LM status counts among failures {0: 195, 3: 11}. Active LM bounds: Rsh_ohm: lower 0.00%, upper 29.95%; alpha: lower 0.00%, upper 1.16%; Iph_A: lower 23.73%, upper 0.00%. Rsh LM range 26709…1e+15 Ω.
- **HZB_T330_4p**: 0/20000 LM objective failures against NM-real; LM status counts among failures {}. Active LM bounds: none. Rsh LM range 6821.17…6902.33 Ω.
- **synthetic_forward_4p**: 0/20000 LM objective failures against NM-real; LM status counts among failures {}. Active LM bounds: Rs_ohm: lower 0.16%, upper 0.00%. Rsh LM range 47845.1…52209.9 Ω.

Status 0 is a hard iteration cap, 1 meets the declared stationary criteria, 2 invalid domain, 3 exhausted damping without an accepted step, 4 NM simplex stagnation without passing the gradient. A status-3 failure with excessive gradient is numerical stagnation, not evidence for a distinct local minimum. Active bounds and flat directions can prevent accurate parameter agreement even when χ² agrees. Distinct local minima are not established by this experiment alone. T247's nominal Rsh≈8.3e10 Ω is a particularly weak shunt; the bounds and MC distributions above/below provide evidence for that limitation. The requested data do not include a separate 277–306 K shunt-identifiability sweep.

For T247, JFM's captured `ParameterSettingIncludingValue` expands the Rsh upper bound to 1e15 Ω and admits the negative saved Iph start. These are inherited bounds, not additional freedoms introduced by LM. A physical Rsh coordinate has strong `1/Rsh` curvature over this range; diagonal column normalization does not remove that curvature. Slow iterations, clipped steps and damping exhaustion are consistent with this weak direction and its correlation with the other shunt/photo parameters. A conductance/log coordinate or fixed-shunt procedure would be a separate follow-up; neither was substituted into this same-coordinate comparison.

Nominal residual-Jacobian diagnostics (validated C++ analytic derivatives): condition number after unit column normalization distinguishes correlated directions from simple units; `||J_Rsh Rsh||₂` measures response to a relative Rsh change.

| Case | cond(J with unit columns) | relative Rsh sensitivity norm | weakest relative column norm |
|---|---:|---:|---:|
| HZB_T181_6p | 265.578 | 0.531192 | 0.141066 |
| HZB_T247_7p | 1232.27 | 1.10734e-07 | 1.10734e-07 |
| HZB_T330_4p | 30.3324 | 0.444663 | 0.444663 |
| synthetic_forward_4p | 40.4518 | 0.452448 | 0.0495971 |

## Jacobian gate

Analytic derivatives of current **and residual** on CPU and CUDA, checked against **80-digit mpmath central differences**, h=1e−8|p|, at every voltage in every case, at the nominal point and four deterministic perturbed starts. Synthetic starts coincide because the original request has zero perturbation. Derivatives are evaluated in an open neighborhood even at fit bounds. High-precision subtraction resolves the tiny Rsh contribution that cannot reliably be differenced in FP64. The table reports the **maximum pointwise relative error**, with denominator |FD| (floor 1e−300), without column normalization. Threshold 1e−6 for every entry, enforced by a separate CTest analytic_jacobian_gate. The oracle calls the ideality parameter A `n`.

| Case | Parameter | CPU current | GPU current | CPU residual | GPU residual |
|---|---|---:|---:|---:|---:|
| HZB_T181_6p | I0_A | 6.73847e-15 | 6.73847e-15 | 6.57514e-15 | 6.57514e-15 |
| HZB_T181_6p | n | 2.09515e-14 | 2.09515e-14 | 1.90563e-14 | 1.90563e-14 |
| HZB_T181_6p | Rs_ohm | 1.11288e-14 | 1.11288e-14 | 9.7594e-15 | 9.7594e-15 |
| HZB_T181_6p | Rsh_ohm | 8.97648e-16 | 8.97648e-16 | 3.60575e-15 | 3.60575e-15 |
| HZB_T181_6p | alpha | 2.17098e-15 | 2.17098e-15 | 3.27645e-15 | 3.27645e-15 |
| HZB_T181_6p | Rsh2_V_pow_alpha_per_A | 1.99866e-15 | 1.99866e-15 | 3.65747e-15 | 3.65747e-15 |
| HZB_T247_7p | I0_A | 5.30247e-15 | 5.30247e-15 | 5.31145e-15 | 5.31145e-15 |
| HZB_T247_7p | n | 1.00374e-14 | 1.00374e-14 | 7.08247e-15 | 7.08247e-15 |
| HZB_T247_7p | Rs_ohm | 7.59e-15 | 7.59e-15 | 5.70102e-15 | 5.70102e-15 |
| HZB_T247_7p | Rsh_ohm | 1.0168e-15 | 1.0168e-15 | 2.83126e-15 | 2.83126e-15 |
| HZB_T247_7p | alpha | 1.08073e-15 | 1.08073e-15 | 2.91971e-15 | 2.91971e-15 |
| HZB_T247_7p | Rsh2_V_pow_alpha_per_A | 1.32874e-15 | 1.32874e-15 | 2.90562e-15 | 2.90562e-15 |
| HZB_T247_7p | Iph_A | 4.51582e-70 | 4.51582e-70 | 2.84072e-15 | 2.84072e-15 |
| HZB_T330_4p | I0_A | 3.43356e-15 | 3.43356e-15 | 2.935e-15 | 2.935e-15 |
| HZB_T330_4p | n | 5.02216e-15 | 5.02216e-15 | 4.18299e-15 | 4.18299e-15 |
| HZB_T330_4p | Rs_ohm | 5.43203e-15 | 5.43203e-15 | 4.02659e-15 | 4.02659e-15 |
| HZB_T330_4p | Rsh_ohm | 5.71742e-16 | 5.71742e-16 | 2.22829e-15 | 2.22829e-15 |
| synthetic_forward_4p | I0_A | 2.62032e-15 | 2.62032e-15 | 2.42823e-15 | 2.42823e-15 |
| synthetic_forward_4p | n | 3.23005e-15 | 3.23005e-15 | 2.28525e-15 | 2.28525e-15 |
| synthetic_forward_4p | Rs_ohm | 5.01937e-15 | 5.01937e-15 | 3.12772e-15 | 3.12772e-15 |
| synthetic_forward_4p | Rsh_ohm | 1.82625e-15 | 1.82625e-15 | 2.34242e-15 | 2.34242e-15 |

## Current gate and CPU/GPU parity

Isolated current check, no full oracle rerun: 1637 representable points, bench voltages at five starts plus Rs=0/tiny/large, overflow-before-W, W underflow, light cancellation. Another 3 points exceed DBL_MAX mathematically and must return a nonfinite current. Python fixed_numerics and 80-digit mpmath use the exact same definition and compiled k/q constant. Gate ≤1e−12: **FAIL**. Full diagnostics and worst points: `build/current_check.json`.

| Comparison | Maximum relative current error, including edges | Bench voltages and starts only |
|---|---:|---:|
| cpu_vs_fixed | 0 | 0 |
| gpu_vs_fixed | 6.98703e-16 | 6.98703e-16 |
| cpu_vs_mpmath | 1.71817e-11 | 3.47055e-15 |
| gpu_vs_mpmath | 1.71817e-11 | 3.47055e-15 |

The worst supplemental case (`SDRsRsh`, Rs=1e9 Ω, V=1 mV) places `u` close to zero: subtracting `ln W−c` can still lose relative accuracy. Mirroring fixed_numerics therefore does not certify the entire FP64 domain. This numerical edge is reported as a failed accuracy gate, without changing Drobiazg's equations or the reference file. Bench-only errors are listed separately above.

CPU uses the same C++ model/Jacobian/LM implementation compiled for the host; CUDA uses one sample per thread, 128 threads/block and FP64. FMA disabled to reduce avoidable arithmetic differences. Host and device libm remain independent. Parameter parity is checked **on every saved LM sample**, with relative error denominator |p_CPU| (floor 1e−300), including active bounds. Failed parity is reported, never treated as a passing test.

| Case | N | checked | failures >1e−10 | max relative parameter error | max relative χ² error | status mismatches | CPU reference wall [ms] |
|---|---:|---:|---:|---:|---:|---:|---:|
| HZB_T181_6p | 1000 | 1000 | 365 | 7.72639e-07 | 1.62437e-13 | 20 | 478.9 |
| HZB_T181_6p | 5000 | 5000 | 1913 | 9.07302e-07 | 1.76355e-13 | 137 | 3129.5 |
| HZB_T181_6p | 20000 | 20000 | 7503 | 9.46742e-07 | 1.90016e-13 | 565 | 10195.6 |
| HZB_T247_7p | 1000 | 1000 | 228 | 1.2422e+09 | 4.34416e-05 | 31 | 7738.4 |
| HZB_T247_7p | 5000 | 5000 | 1142 | 1.2422e+09 | 4.34416e-05 | 118 | 39341.1 |
| HZB_T247_7p | 20000 | 20000 | 4536 | 5.98578e+09 | 0.00553781 | 443 | 155813.3 |
| HZB_T330_4p | 1000 | 1000 | 319 | 3.03427e-08 | 9.23722e-14 | 11 | 161.2 |
| HZB_T330_4p | 5000 | 5000 | 1608 | 3.06282e-08 | 1.18206e-13 | 86 | 648.5 |
| HZB_T330_4p | 20000 | 20000 | 6400 | 3.40774e-08 | 1.24346e-13 | 375 | 2675.1 |
| synthetic_forward_4p | 1000 | 1000 | 187 | 2.99072e-07 | 1.97982e-14 | 20 | 96.0 |
| synthetic_forward_4p | 5000 | 5000 | 1059 | 3.71328e-06 | 2.43776e-14 | 103 | 607.6 |
| synthetic_forward_4p | 20000 | 20000 | 4096 | 3.71328e-06 | 2.79198e-14 | 484 | 2245.5 |

## Parameter means and standard deviations

Complete means and population standard deviations for every free parameter, every N and method: [distributions.csv](distributions.csv). All samples are included, including unconverged fits, so every method uses the same population; no status-based filtering hides failures. Physical units are in field names; alpha is dimensionless and Rsh2 has units V^alpha/A. CSV also records extrema, which expose active bounds. These are conditional MC distributions on the captured ideal curves, not proof of identifiability on raw HZB measurements.

Each cell below is mean ± population std; absent parameters are fixed/not in that model.

| Case | N | Method | I0 [A] | A | Rs [Ω] | Rsh [Ω] | alpha | Rsh2 [V^alpha/A] | Iph [A] |
|---|---:|---|---:|---:|---:|---:|---:|---:|---:|
| HZB_T181_6p | 1000 | NM_max | 1.788687e-18 ± 6.446e-20 | 1.681895 ± 0.002277 | 146.2574 ± 2.29 | 29625.13 ± 191.5 | 2.313722 ± 0.02431 | 19359.63 ± 146.9 | — |
| HZB_T181_6p | 1000 | NM_convergence | 1.874546e-18 ± 6.993e-19 | 1.681341 ± 0.02043 | 145.4374 ± 2.779 | 29595.6 ± 114.9 | 2.318744 ± 0.01531 | 19317.97 ± 104 | — |
| HZB_T181_6p | 1000 | LM | 1.874546e-18 ± 6.993e-19 | 1.681342 ± 0.02043 | 145.4374 ± 2.779 | 29595.6 ± 114.9 | 2.318744 ± 0.01531 | 19317.97 ± 104 | — |
| HZB_T181_6p | 5000 | NM_max | 1.787553e-18 ± 6.98e-20 | 1.681864 ± 0.002487 | 146.2523 ± 2.278 | 29621.15 ± 189.6 | 2.314062 ± 0.02422 | 19359.61 ± 150 | — |
| HZB_T181_6p | 5000 | NM_convergence | 1.879882e-18 ± 7.428e-19 | 1.681215 ± 0.02119 | 145.4432 ± 2.886 | 29598.23 ± 114.5 | 2.318606 ± 0.01504 | 19316.05 ± 102.1 | — |
| HZB_T181_6p | 5000 | LM | 1.879881e-18 ± 7.428e-19 | 1.681215 ± 0.02119 | 145.4432 ± 2.886 | 29598.23 ± 114.5 | 2.318606 ± 0.01504 | 19316.05 ± 102.1 | — |
| HZB_T181_6p | 20000 | NM_max | 1.788323e-18 ± 7.072e-20 | 1.681889 ± 0.002502 | 146.2446 ± 2.283 | 29618.92 ± 192.3 | 2.314401 ± 0.02434 | 19358.24 ± 147.1 | — |
| HZB_T181_6p | 20000 | NM_convergence | 1.882301e-18 ± 7.377e-19 | 1.681353 ± 0.02095 | 145.4348 ± 2.839 | 29597.29 ± 115.3 | 2.318666 ± 0.01518 | 19317.11 ± 103.6 | — |
| HZB_T181_6p | 20000 | LM | 1.8823e-18 ± 7.377e-19 | 1.681353 ± 0.02095 | 145.4348 ± 2.839 | 29597.29 ± 115.3 | 2.318666 ± 0.01518 | 19317.11 ± 103.6 | — |
| HZB_T247_7p | 1000 | NM_max | 2.762883e-12 ± 1.011e-13 | 1.734237 ± 0.003372 | 8.391687 ± 0.02175 | 8.381969e+10 ± 2.519e+09 | 1.349961 ± 0.005925 | 9958.983 ± 71.15 | -1.298363e-06 ± 2.303e-08 |
| HZB_T247_7p | 1000 | NM_convergence | 2.761791e-12 ± 9.329e-14 | 1.734228 ± 0.003072 | 8.391292 ± 0.02155 | 1.05095e+12 ± 3.121e+13 | 1.352548 ± 0.008232 | 9967.155 ± 91.48 | -1.30696e-06 ± 3.603e-08 |
| HZB_T247_7p | 1000 | LM | 2.740655e-12 ± 1.039e-13 | 1.733564 ± 0.003421 | 8.393338 ± 0.02238 | 3.049987e+14 ± 4.604e+14 | 1.397119 ± 0.06354 | 10779.56 ± 1104 | -1.187653e-06 ± 1.829e-07 |
| HZB_T247_7p | 5000 | NM_max | 2.756936e-12 ± 1.107e-13 | 1.734035 ± 0.003734 | 8.392588 ± 0.02327 | 8.401592e+10 ± 2.587e+09 | 1.350143 ± 0.006275 | 9956.187 ± 74.99 | -1.298054e-06 ± 2.337e-08 |
| HZB_T247_7p | 5000 | NM_convergence | 2.762967e-12 ± 9.101e-14 | 1.734266 ± 0.003 | 8.391357 ± 0.02146 | 5.837289e+11 ± 1.704e+13 | 1.352518 ± 0.008869 | 9969.505 ± 113 | -1.304925e-06 ± 3.777e-08 |
| HZB_T247_7p | 5000 | LM | 2.742034e-12 ± 1.02e-13 | 1.733609 ± 0.003358 | 8.393374 ± 0.0223 | 3.031648e+14 ± 4.596e+14 | 1.396972 ± 0.06333 | 10782.18 ± 1102 | -1.18517e-06 ± 1.82e-07 |
| HZB_T247_7p | 20000 | NM_max | 2.758751e-12 ± 1.117e-13 | 1.73409 ± 0.003775 | 8.392507 ± 0.02347 | 8.398272e+10 ± 2.615e+09 | 1.350111 ± 0.00626 | 9957.127 ± 75.16 | -1.2987e-06 ± 2.235e-08 |
| HZB_T247_7p | 20000 | NM_convergence | 2.761475e-12 ± 9.019e-14 | 1.734217 ± 0.002974 | 8.391687 ± 0.02119 | 5.508372e+11 ± 1.635e+13 | 1.352364 ± 0.008018 | 9967.284 ± 99.83 | -1.305291e-06 ± 3.74e-08 |
| HZB_T247_7p | 20000 | LM | 2.740389e-12 ± 1.013e-13 | 1.733554 ± 0.003336 | 8.393721 ± 0.022 | 3.000593e+14 ± 4.583e+14 | 1.397373 ± 0.06374 | 10790.49 ± 1110 | -1.183761e-06 ± 1.834e-07 |
| HZB_T330_4p | 1000 | NM_max | 9.661597e-09 ± 1.985e-10 | 1.498954 ± 0.002769 | 7.725298 ± 0.02369 | 6864.639 ± 12.47 | — | — | — |
| HZB_T330_4p | 1000 | NM_convergence | 9.60465e-09 ± 1.574e-10 | 1.498188 ± 0.00227 | 7.729165 ± 0.02213 | 6861.703 ± 9.818 | — | — | — |
| HZB_T330_4p | 1000 | LM | 9.60465e-09 ± 1.574e-10 | 1.498188 ± 0.00227 | 7.729165 ± 0.02213 | 6861.703 ± 9.818 | — | — | — |
| HZB_T330_4p | 5000 | NM_max | 9.661961e-09 ± 2.032e-10 | 1.49896 ± 0.002829 | 7.724876 ± 0.02358 | 6864.904 ± 12.68 | — | — | — |
| HZB_T330_4p | 5000 | NM_convergence | 9.60888e-09 ± 1.565e-10 | 1.498247 ± 0.002255 | 7.728538 ± 0.02189 | 6862.062 ± 9.832 | — | — | — |
| HZB_T330_4p | 5000 | LM | 9.60888e-09 ± 1.565e-10 | 1.498247 ± 0.002255 | 7.728538 ± 0.02189 | 6862.062 ± 9.832 | — | — | — |
| HZB_T330_4p | 20000 | NM_max | 9.662776e-09 ± 2.024e-10 | 1.498978 ± 0.002821 | 7.724623 ± 0.02335 | 6864.906 ± 12.72 | — | — | — |
| HZB_T330_4p | 20000 | NM_convergence | 9.60994e-09 ± 1.568e-10 | 1.498267 ± 0.002258 | 7.728341 ± 0.02168 | 6862.014 ± 9.878 | — | — | — |
| HZB_T330_4p | 20000 | LM | 9.60994e-09 ± 1.568e-10 | 1.498267 ± 0.002258 | 7.728341 ± 0.02168 | 6862.014 ± 9.878 | — | — | — |
| synthetic_forward_4p | 1000 | NM_max | 1.513595e-09 ± 2.884e-10 | 1.999045 ± 0.03741 | 15.16957 ± 5.427 | 50056.61 ± 541.2 | — | — | — |
| synthetic_forward_4p | 1000 | NM_convergence | 1.513595e-09 ± 2.884e-10 | 1.999045 ± 0.03741 | 15.16957 ± 5.427 | 50056.61 ± 541.2 | — | — | — |
| synthetic_forward_4p | 1000 | LM | 1.513595e-09 ± 2.884e-10 | 1.999045 ± 0.03741 | 15.16957 ± 5.427 | 50056.61 ± 541.2 | — | — | — |
| synthetic_forward_4p | 5000 | NM_max | 1.516428e-09 ± 2.943e-10 | 1.999313 ± 0.03794 | 15.13565 ± 5.438 | 50042.04 ± 542.1 | — | — | — |
| synthetic_forward_4p | 5000 | NM_convergence | 1.516428e-09 ± 2.943e-10 | 1.999313 ± 0.03794 | 15.13565 ± 5.438 | 50042.04 ± 542.1 | — | — | — |
| synthetic_forward_4p | 5000 | LM | 1.516428e-09 ± 2.943e-10 | 1.999313 ± 0.03794 | 15.13565 ± 5.438 | 50042.04 ± 542.1 | — | — | — |
| synthetic_forward_4p | 20000 | NM_max | 1.519963e-09 ± 2.97e-10 | 1.999681 ± 0.03822 | 15.13634 ± 5.503 | 50057.14 ± 544 | — | — | — |
| synthetic_forward_4p | 20000 | NM_convergence | 1.519963e-09 ± 2.97e-10 | 1.999681 ± 0.03822 | 15.13634 ± 5.503 | 50057.14 ± 544 | — | — | — |
| synthetic_forward_4p | 20000 | LM | 1.519963e-09 ± 2.97e-10 | 1.999681 ± 0.03822 | 15.13634 ± 5.503 | 50057.14 ± 544 | — | — | — |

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
1/4 Test #1: analytic_jacobian_gate ...........   Passed    2.94 sec
2/4 Test #2: current_accuracy_gate ............***Failed    2.94 sec
3/4 Test #3: numerical_self_check .............   Passed    8.85 sec
4/4 Test #4: cpu_gpu_parameter_gate ...........***Failed    0.04 sec
```

No Gpufit dependency, optional staged Drobiazg MC, product Core/GUI/Python API, or G5 integration was added. This standalone executable is experiment infrastructure, not a new public product operation. No full oracle run. Product replacement is withheld unless **all** required gates pass.

## gpu3b

Follow-up, 2026-11-19. JFM product sources were not edited by this job. The original gpu3 section, gate fields and saved NM populations remain above/unchanged. New raw results, paired CPU parameters, exact downloaded noisy inputs and per-sample SVD diagnostics are in `build/gpu3b/v<flags>/`; aggregates are [gpu3b-summary.csv](gpu3b-summary.csv).

**Selected combination: conductance + log I0/Rs + More + delayed + polish + shared FP64 math (flags 425).** Objective gate: True; convergence/identifiability and iteration gate: True; new subspace parity gate: True. These are separate requirements; a good objective does not waive parity.

### Protocol and variants

All timing cells are median of three fresh GPU runs after warm-up, including upload, deterministic noise generation, fit, synchronization and result download. CPU parity and SVD analysis are excluded from GPU timing. The GPU is shared under WDDM. Sample IDs, captured ideal curves, percentage noise and start perturbations match gpu3. Comparator: the preserved gpu3 NM-real population with its three-run timing, **not rerun in gpu3b**; its evaluator has identical bench-current formulas (the numerical fix acts near junction voltage zero). Paired objective tolerance remains LM ≤ NM-real × (1+1e-9). No change to the minimized objective.

JFM-identical retains Rsh ≤ 1e15 Ω, the negative captured Iph start and Iph lower bound −1.3302942998033281e-6 A. The sane variant uses Rsh ≤ 1e9 Ω and Iph ≥ 0. Its Iph start is −I at the closest available voltage (0.1 V; no zero-voltage datum exists), then projected to the new bound, giving zero. It therefore tests a different feasible set and is never substituted for the JFM-identical comparison.

Log coordinates cover I0, Rs, Rsh and Rsh2; A, alpha and Iph stay linear. A zero Rs bound uses log(Rs+offset), offset=max(|nominal Rs|×1e-12,1e-30 Ω), preserving the zero endpoint. Moré scaling takes the running maximum of each transformed Jacobian column norm; individual log steps are capped at 4 to avoid exponential overflow. Staged uses the 0.1–0.3 V subset for Rsh/Rsh2/alpha, then all voltages for I0/A/Rs with shunts and Iph fixed, then a full joint polish. Its iteration counts include **all stages**; it retains the JFM objective rather than substituting the dissertation RSS objective.

The additional conductance experiment uses Gsh=1/Rsh and Gsh2=1/Rsh2, with the same physical bounds, starts, model and objective; I0/Rs can still use log coordinates. Inverting a clipped conductance explicitly restores the exact physical bound endpoint, avoiding a one-ulp interior point with a spurious nonzero projected gradient. This is separately labelled and does not replace the required log-coordinate measurements.

Shared FP64 math is a separate numerical variant: exp uses ln(2) range reduction and an 18th-degree Taylor polynomial; log/log1p use a reduced atanh series through degree 39; expm1 and positive-base pow use those same primitives. CPU and CUDA execute the same arithmetic without FMA contraction, rather than independent platform libm functions. Both evaluators are tested against the 80-digit current/Jacobian reference on the original probes and supplemental edges; shared math is not a tolerance waiver or a parameter canonicalization step. Every fit starts independently on CPU and GPU.

Delayed gratification uses λ ×2 after rejection and /10 after acceptance. Geodesic acceleration uses central directional second differences at ±0.1 of the LM step; the half-acceleration correction is accepted only when its squared scaled norm ≤0.140625 of the velocity norm. See [Transtrum and Sethna (2012)](https://arxiv.org/abs/1201.5885). A hybrid stall means status !=1: run the same captured NM from its original start, then restart LM at the NM point, retaining the lowest objective. Hybrid iterations include original LM + NM + polish. The optional precision polish evaluates the identical residual using log1p, permits at most 2e-14 relative objective roundoff while the projected gradient decreases, targets 1e-13 and performs at most seven additional stationary iterations. Reported stationarity always uses the declared 1e-8 gradient gate.

The legacy control keeps 24 damping trials per iteration; the ablation solver allows 48. Outer LM cap is 300; each preliminary staged fit has cap 100. Timings cover every trial and stage. Status 0 remains an iteration cap, 1 stationary (gradient ≤1e-8 plus f or x criterion), 2 invalid domain, 3 damping exhausted; NM status 4 denotes simplex stagnation. Only status 1 with the gradient criterion is counted as converged. Flat samples are reported separately, never relabelled as status 1.

### T247, separate measurements

**JFM-identical baseline — flags 0**

| N | χ² no worse than NM-real % | converged % | all flat % | explained nonstationary flat % | iterations median/p95 | GPU ms |
|---:|---:|---:|---:|---:|---|---:|
| 1000 | 98.900 | 74.400 | 30.700 | 0.000 | 194/300 | 2202.9 |
| 5000 | 99.060 | 74.260 | 30.760 | 0.020 | 195/300 | 4271.5 |
| 20000 | 98.970 | 73.330 | 30.580 | 0.005 | 198/300 | 16051.0 |

**log + More (JFM bounds/start) — flags 1**

| N | χ² no worse than NM-real % | converged % | all flat % | explained nonstationary flat % | iterations median/p95 | GPU ms |
|---:|---:|---:|---:|---:|---|---:|
| 1000 | 100.000 | 94.100 | 31.400 | 2.300 | 113/280 | 2077.6 |
| 5000 | 100.000 | 94.560 | 31.200 | 1.540 | 113/284 | 3942.4 |
| 20000 | 100.000 | 95.040 | 31.020 | 1.385 | 113/286 | 15022.5 |

**sane bounds/start only — flags 2**

| N | χ² no worse than NM-real % | converged % | all flat % | explained nonstationary flat % | iterations median/p95 | GPU ms |
|---:|---:|---:|---:|---:|---|---:|
| 1000 | 0.000 | 99.500 | 0.000 | 0.000 | 102/123 | 823.8 |
| 5000 | 0.000 | 99.280 | 0.000 | 0.000 | 102/125 | 1654.7 |
| 20000 | 0.000 | 99.540 | 0.000 | 0.000 | 102/125 | 6245.7 |

**staged only + joint polish — flags 4**

| N | χ² no worse than NM-real % | converged % | all flat % | explained nonstationary flat % | iterations median/p95 | GPU ms |
|---:|---:|---:|---:|---:|---|---:|
| 1000 | 98.300 | 67.800 | 30.600 | 0.100 | 297/408 | 2224.7 |
| 5000 | 98.440 | 65.440 | 30.540 | 0.060 | 295/407 | 4322.2 |
| 20000 | 98.565 | 65.050 | 30.290 | 0.070 | 297/407 | 16698.5 |

**delayed gratification only — flags 8**

| N | χ² no worse than NM-real % | converged % | all flat % | explained nonstationary flat % | iterations median/p95 | GPU ms |
|---:|---:|---:|---:|---:|---|---:|
| 1000 | 98.900 | 98.300 | 32.100 | 0.000 | 97/196 | 3954.2 |
| 5000 | 99.280 | 98.840 | 31.740 | 0.000 | 97/196 | 7082.4 |
| 20000 | 99.320 | 98.850 | 31.590 | 0.000 | 98/196 | 22989.8 |

**log + More + delayed — flags 9**

| N | χ² no worse than NM-real % | converged % | all flat % | explained nonstationary flat % | iterations median/p95 | GPU ms |
|---:|---:|---:|---:|---:|---|---:|
| 1000 | 100.000 | 99.000 | 31.400 | 0.100 | 50/118 | 2192.7 |
| 5000 | 100.000 | 99.120 | 31.160 | 0.200 | 53/119 | 4128.9 |
| 20000 | 100.000 | 99.230 | 31.005 | 0.160 | 54/119 | 15285.0 |

**LM + NM restart on stall — flags 16**

| N | χ² no worse than NM-real % | converged % | all flat % | explained nonstationary flat % | iterations median/p95 | GPU ms |
|---:|---:|---:|---:|---:|---|---:|
| 1000 | 100.000 | 77.100 | 31.400 | 0.000 | 200/2375 | 17995.2 |
| 5000 | 100.000 | 77.020 | 31.160 | 0.000 | 202/2350 | 34680.9 |
| 20000 | 100.000 | 76.100 | 31.010 | 0.000 | 208/2350 | 110289.4 |

**log + More + delayed + precision polish — flags 41 (rejected combination; 1000-sample screen only)**

| N | χ² no worse than NM-real % | converged % | all flat % | explained nonstationary flat % | iterations median/p95 | GPU ms |
|---:|---:|---:|---:|---:|---|---:|
| 1000 | 100.000 | 100.000 | 31.400 | 0.000 | 53/121 | 4129.5 |

**geodesic acceleration only — flags 64**

| N | χ² no worse than NM-real % | converged % | all flat % | explained nonstationary flat % | iterations median/p95 | GPU ms |
|---:|---:|---:|---:|---:|---|---:|
| 1000 | 99.600 | 99.100 | 31.900 | 0.000 | 51/97 | 2702.5 |
| 5000 | 99.800 | 99.420 | 31.440 | 0.000 | 52/97 | 4726.8 |
| 20000 | 99.775 | 99.445 | 31.290 | 0.000 | 53/97 | 15775.8 |

**log + More + delayed + geodesic — flags 73**

| N | χ² no worse than NM-real % | converged % | all flat % | explained nonstationary flat % | iterations median/p95 | GPU ms |
|---:|---:|---:|---:|---:|---|---:|
| 1000 | 100.000 | 99.300 | 31.400 | 0.100 | 16/31 | 1858.6 |
| 5000 | 100.000 | 99.340 | 31.160 | 0.100 | 17/31 | 3299.1 |
| 20000 | 100.000 | 99.470 | 31.005 | 0.155 | 17/31 | 10696.7 |

**log + More + delayed + geodesic + staged — flags 77 (rejected combination; 1000-sample screen only)**

| N | χ² no worse than NM-real % | converged % | all flat % | explained nonstationary flat % | iterations median/p95 | GPU ms |
|---:|---:|---:|---:|---:|---|---:|
| 1000 | 100.000 | 98.000 | 31.400 | 0.900 | 40/59 | 3168.2 |

**log + More + delayed + geodesic + precision polish — flags 105**

| N | χ² no worse than NM-real % | converged % | all flat % | explained nonstationary flat % | iterations median/p95 | GPU ms |
|---:|---:|---:|---:|---:|---|---:|
| 1000 | 100.000 | 99.900 | 31.400 | 0.000 | 21/37 | 5358.8 |
| 5000 | 100.000 | 99.960 | 31.160 | 0.000 | 21/37 | 9717.7 |
| 20000 | 100.000 | 99.980 | 31.005 | 0.010 | 22/37 | 34025.5 |

**conductance shunts only + More — flags 128**

| N | χ² no worse than NM-real % | converged % | all flat % | explained nonstationary flat % | iterations median/p95 | GPU ms |
|---:|---:|---:|---:|---:|---|---:|
| 1000 | 100.000 | 99.600 | 31.400 | 0.000 | 19/41 | 377.5 |
| 5000 | 100.000 | 99.220 | 31.160 | 0.000 | 19/41 | 685.6 |
| 20000 | 100.000 | 99.255 | 31.005 | 0.000 | 19/41 | 2334.5 |

**log I0/Rs + conductance shunts + More — flags 129**

| N | χ² no worse than NM-real % | converged % | all flat % | explained nonstationary flat % | iterations median/p95 | GPU ms |
|---:|---:|---:|---:|---:|---|---:|
| 1000 | 100.000 | 99.200 | 31.400 | 0.000 | 20/41 | 395.0 |
| 5000 | 100.000 | 99.140 | 31.160 | 0.000 | 20/41 | 716.9 |
| 20000 | 100.000 | 99.115 | 31.005 | 0.000 | 20/41 | 2384.3 |

**log I0/Rs + conductance shunts + More + delayed — flags 137**

| N | χ² no worse than NM-real % | converged % | all flat % | explained nonstationary flat % | iterations median/p95 | GPU ms |
|---:|---:|---:|---:|---:|---|---:|
| 1000 | 100.000 | 99.800 | 31.400 | 0.000 | 11/20 | 416.0 |
| 5000 | 100.000 | 99.780 | 31.160 | 0.000 | 11/21 | 700.7 |
| 20000 | 100.000 | 99.770 | 31.005 | 0.000 | 11/21 | 2428.4 |

**log I0/Rs + conductance shunts + More + delayed + precision polish — flags 169**

| N | χ² no worse than NM-real % | converged % | all flat % | explained nonstationary flat % | iterations median/p95 | GPU ms |
|---:|---:|---:|---:|---:|---|---:|
| 1000 | 100.000 | 100.000 | 31.400 | 0.000 | 15/25 | 1313.4 |
| 5000 | 100.000 | 100.000 | 31.160 | 0.000 | 15/25 | 2581.2 |
| 20000 | 100.000 | 99.995 | 31.005 | 0.000 | 15/25 | 8690.2 |

**conductance + log I0/Rs + More + delayed + shared FP64 math — flags 393**

| N | χ² no worse than NM-real % | converged % | all flat % | explained nonstationary flat % | iterations median/p95 | GPU ms |
|---:|---:|---:|---:|---:|---|---:|
| 1000 | 100.000 | 99.700 | 31.400 | 0.000 | 11/20 | 671.9 |
| 5000 | 100.000 | 99.860 | 31.160 | 0.000 | 11/21 | 1112.6 |
| 20000 | 100.000 | 99.790 | 31.005 | 0.000 | 11/21 | 3929.6 |

**conductance + log I0/Rs + More + delayed + polish + shared FP64 math — flags 425**

| N | χ² no worse than NM-real % | converged % | all flat % | explained nonstationary flat % | iterations median/p95 | GPU ms |
|---:|---:|---:|---:|---:|---|---:|
| 1000 | 100.000 | 100.000 | 31.400 | 0.000 | 15/25 | 2173.0 |
| 5000 | 100.000 | 100.000 | 31.160 | 0.000 | 15/25 | 3803.0 |
| 20000 | 100.000 | 99.995 | 31.005 | 0.000 | 15/25 | 13077.1 |

### Best-combination regressions

| Case | N | no worse % | stationary % | explained flat % | iterations median/p95 | GPU ms |
|---|---:|---:|---:|---:|---|---:|
| HZB_T181_6p | 1000 | 100.000 | 100.000 | 0.000 | 11/15 | 722.3 |
| HZB_T181_6p | 5000 | 100.000 | 100.000 | 0.000 | 11/14 | 1327.7 |
| HZB_T181_6p | 20000 | 100.000 | 99.995 | 0.000 | 11/15 | 4115.5 |
| HZB_T247_7p | 1000 | 100.000 | 100.000 | 0.000 | 15/25 | 2173.0 |
| HZB_T247_7p | 5000 | 100.000 | 100.000 | 0.000 | 15/25 | 3803.0 |
| HZB_T247_7p | 20000 | 100.000 | 99.995 | 0.000 | 15/25 | 13077.1 |
| HZB_T330_4p | 1000 | 100.000 | 99.900 | 0.000 | 8/13 | 541.1 |
| HZB_T330_4p | 5000 | 100.000 | 99.980 | 0.000 | 8/13 | 1015.4 |
| HZB_T330_4p | 20000 | 100.000 | 99.975 | 0.000 | 8/13 | 3287.6 |
| synthetic_forward_4p | 1000 | 100.000 | 100.000 | 0.000 | 10/13 | 50.0 |
| synthetic_forward_4p | 5000 | 100.000 | 100.000 | 0.000 | 10/13 | 166.2 |
| synthetic_forward_4p | 20000 | 100.000 | 100.000 | 0.000 | 10/13 | 319.9 |

### Active bounds of the selected T247 variant

| N | Rsh upper bound % | Iph lower bound % | all flat % | cond(Jrel) median/p95 |
|---:|---:|---:|---:|---|
| 1000 | 31.400 | 24.900 | 31.400 | 1.5104e+05/6.4737e+14 |
| 5000 | 31.120 | 23.700 | 31.160 | 1.5147e+05/6.4905e+14 |
| 20000 | 30.965 | 23.750 | 31.005 | 1.4779e+05/6.4885e+14 |

### Parity and identifiability

Fresh legacy replay: 29356/104000 original parameter failures; 22 relative χ² failures >1e-12; 114 parameter failures meet the flat-direction, retained-subspace, χ² and alignment checks together. Thus the entire original mismatch population is **not** explained solely by null directions. The 4p/6p Jacobians are full rank; their early stopping can leave parameter differences even with equal objective. T247 additionally includes genuinely different unfinished fits. The local direction evidence is saved per sample, rather than inferring identifiability from equal χ² alone.

Diagnostics use the physical residual Jacobian in relative coordinates (positive parameters scaled by their fitted magnitude, Iph by |nominal Iph|; Rs near zero uses nominal Rs so a coordinate singularity is not labelled model nonidentifiability). SVD retains singular directions with σᵢ ≥1e-8 σmax. Condition number and the full smallest right-singular vector are saved for every sample. A nonstationary sample is explained as flat only if a direction is discarded, the retained-space projected gradient ≤1e-8, and its objective passes the NM-real comparison. These are local numerical identifiability diagnostics, not a proof of global statistical uniqueness.

The new parity gate requires max absolute coefficient of Δp/scales in retained right-singular directions ≤1e-10 **and relative χ² difference ≤1e-12 on every sample**. Original physical parameter gate remains reported separately with its original CPU denominator. Smallest-direction alignment is |vmin·Δp/scales|/||Δp/scales||. A χ² mismatch, a retained-space mismatch, or poor alignment disproves the claim that a sample differs only along the null direction.

| Variant | Case | N | original parameter failures | new subspace/χ² failures | max retained Δp | max relative Δχ² | median cond(Jrel) | median null alignment among original failures |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| 0 | HZB_T181_6p | 1000 | 365 | 365 | 7.7397e-07 | 1.6244e-13 | 3223.7 | 1 |
| 0 | HZB_T181_6p | 5000 | 1913 | 1913 | 9.0878e-07 | 1.7636e-13 | 3223 | 1 |
| 0 | HZB_T181_6p | 20000 | 7503 | 7503 | 9.4824e-07 | 1.9002e-13 | 3222.9 | 1 |
| 0 | HZB_T247_7p | 1000 | 228 | 227 | 0.014263 | 4.3442e-05 | 1.5864e+05 | 0.99949 |
| 0 | HZB_T247_7p | 5000 | 1142 | 1124 | 0.014263 | 4.3442e-05 | 1.6277e+05 | 0.99956 |
| 0 | HZB_T247_7p | 20000 | 4536 | 4443 | 1.2615e+10 | 0.0055378 | 1.6277e+05 | 0.99956 |
| 0 | HZB_T330_4p | 1000 | 319 | 319 | 3.0663e-08 | 9.2372e-14 | 158.61 | 0.99999 |
| 0 | HZB_T330_4p | 5000 | 1608 | 1608 | 3.0958e-08 | 1.1821e-13 | 158.6 | 0.99999 |
| 0 | HZB_T330_4p | 20000 | 6400 | 6403 | 3.4466e-08 | 1.2435e-13 | 158.6 | 0.99999 |
| 0 | synthetic_forward_4p | 1000 | 187 | 187 | 3.0413e-07 | 1.9798e-14 | 340.27 | 0.99374 |
| 0 | synthetic_forward_4p | 5000 | 1059 | 1061 | 3.7137e-06 | 2.4378e-14 | 342.57 | 0.99359 |
| 0 | synthetic_forward_4p | 20000 | 4096 | 4102 | 3.7137e-06 | 2.792e-14 | 343.02 | 0.99355 |
| 425 | HZB_T181_6p | 1000 | 0 | 0 | 0 | 0 | 3223.7 | 1 |
| 425 | HZB_T181_6p | 5000 | 0 | 0 | 0 | 0 | 3223 | 1 |
| 425 | HZB_T181_6p | 20000 | 0 | 0 | 0 | 0 | 3222.9 | 1 |
| 425 | HZB_T247_7p | 1000 | 0 | 0 | 0 | 0 | 1.5104e+05 | 1 |
| 425 | HZB_T247_7p | 5000 | 0 | 0 | 0 | 0 | 1.5147e+05 | 1 |
| 425 | HZB_T247_7p | 20000 | 0 | 0 | 0 | 0 | 1.4779e+05 | 1 |
| 425 | HZB_T330_4p | 1000 | 0 | 0 | 0 | 0 | 158.61 | 1 |
| 425 | HZB_T330_4p | 5000 | 0 | 0 | 0 | 0 | 158.6 | 1 |
| 425 | HZB_T330_4p | 20000 | 0 | 0 | 0 | 0 | 158.6 | 1 |
| 425 | synthetic_forward_4p | 1000 | 0 | 0 | 0 | 0 | 340.27 | 1 |
| 425 | synthetic_forward_4p | 5000 | 0 | 0 | 0 | 0 | 342.57 | 1 |
| 425 | synthetic_forward_4p | 20000 | 0 | 0 | 0 | 0 | 343.02 | 1 |

### Current edge and verification

The triggering point is SDRsRsh, I0=1e-12 A, A=1.5, Rs=1e9 Ω, Rsh=1e6 Ω, T=300 K, V=0.001 V. Here V≈Rs I0 and computing u=a(log W−c) loses digits. The repaired branch solves u+(Rs I0)expm1(u/a)=fma(−Rs,I0,V) near zero and computes D=I0 exp(u/a). It preserves the Drobiazg equation. The 80-digit gate includes both adjacent FP64 voltages around 0.001 V; the old fixed evaluator remains unchanged and its disagreement is recorded separately.

Checked 3280 representable points and 6 mathematically overflowing points. Current CPU/mpmath max relative error 7.8929774e-14; GPU/mpmath 7.8929774e-14. 80-digit current gate: True; parity with the old buggy fixed evaluator: False.

The triggering junction-zero point and both adjacent FP64 voltages now have maximum relative error 8.3680117e-17 over both implementations/platforms. The explicit 80-digit values are in [gpu3b-edge.json](gpu3b-edge.json).

Build directory: `GPU-fit-bench/lm/build`. Final build log: `gpu3b-build-final.log`. Every build, test suite and GPU executable invocation used `bash D:/SJCM/01_SemiconductorStudio/tools/agents/build-lock.sh` (batch scripts inherit the lock for all their GPU children). Pure Python preparation, exploratory fitting and SVD analysis ran outside the lock. No git commands. The generator discards a concurrently added product NM stop rule to retain gpu3’s comparator; no product file is changed by this job.

Fresh CTest outcome:

```
1/8 Test #1: analytic_jacobian_gate ...........   Passed    5.69 sec
2/8 Test #2: current_accuracy_gate ............   Passed    6.47 sec
3/8 Test #3: numerical_self_check .............   Passed    8.72 sec
4/8 Test #4: cpu_gpu_parameter_gate ...........***Failed    0.04 sec
5/8 Test #5: gpu3b_analysis_self_check ........   Passed    0.46 sec
6/8 Test #6: gpu3b_variant_self_check .........   Passed    5.33 sec
7/8 Test #7: gpu3b_shared_math_self_check .....   Passed    6.24 sec
8/8 Test #8: gpu3b_shared_parameter_gate ......   Passed    0.32 sec
```

Reproduction: build with the existing `build.cmd` under the lock; run `check_current.py prepare` outside it; execute `lm_bench --probe build/current_input.json build/current_output.json` and `ctest --test-dir build --output-on-failure` each under the lock. `run_gpu3b_full.ps1` acquires the lock and measures the complete matrix; `run_gpu3b.ps1 -Variants <comma-separated flags> -Case <case substring> -Samples 0` measures individual variants. Case `_` selects all models. `-SkipCpu` skips parity only for rejected/ablation variants (explicit NaN fields and cpu_checked=0); baseline and both shared-math combinations check every CPU sample. Then run `python analyze_gpu3b.py <best flags>` outside the lock.

### Updated G5 verdict

Conditional YES for the measured **4p, 6p and T247 7p MC models**, with this exact coordinate/scaling/shared-FP64 policy and the captured JFM bounds/start. The measured combination passes objective, convergence/iteration and parity gates. Keep NM-real fallback for cap (0), exhausted damping (3), invalid domain (2), or a failed gradient criterion; retain and expose flat-direction diagnostics even for stationary fits. This does not approve the old native-libm LM or change the failed legacy control gate. Product integration still requires the existing Core command/job and nanobind path and separate product validation.

No product Core/GUI/nanobind API, full oracle rerun or JFM deployment was added; this is an extension of the standalone experiment.
