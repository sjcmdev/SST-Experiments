# closure1 — known-truth gate

Read-only production: `wt-cl/jfmarr1/.../Analysis/Solver/solver/fit_solver.hpp`.
Only this folder, `tools/agents/runs/closure1/`, and the requested Vault note are written.
No product or existing harness changes. One MSVC Release build directory: `closure/build`.

From SST-Experiments (all evidence redirects belong in the run folder):

```powershell
bash D:/SJCM/01_SemiconductorStudio/tools/agents/build-lock.sh cmake -S GPU-fit-bench/closure -B GPU-fit-bench/closure/build -G "Visual Studio 17 2022" -A x64 -DPython3_EXECUTABLE=D:/SJCM/01_SemiconductorStudio/SST-Experiments/.venv/Scripts/python.exe
bash D:/SJCM/01_SemiconductorStudio/tools/agents/build-lock.sh bash D:/SJCM/01_SemiconductorStudio/tools/agents/runs/closure1/build.sh
bash D:/SJCM/01_SemiconductorStudio/tools/agents/build-lock.sh ctest --test-dir GPU-fit-bench/closure/build -C Release --output-on-failure
.venv/Scripts/python.exe -B GPU-fit-bench/closure/closure_gate.py run --name baseline --K 64 --N 128 --threads 12
```

Numeric campaigns run outside build-lock; max 16 native workers, BLAS/OMP/MKL=1.
Each of 25 truth sets (3 nominal + 6 weak Rs/Rsh + all 16 owner-assigned HZB matched sets)
is measured at 0.5/1/3/5%, with relative-only legacy and signed_sigma absolute-floor policies.
The floor is the current default `max(upper_median(abs(I)), max(abs(I))*1e-12)*1e-4`.
Fresh production Python prefit selects parameters AND window for every independent measurement.
Point weights use observed current, as in BuildFitData. Each nested bootstrap uses the fitted
curve and observed floor, starts from that measurement's prefit ±5%, and calls production
fitSample (LM425 → NM if necessary → LM polish). All finite MC members are retained,
including nonstationary members, matching product acceptance. As in
JFMMonteCarloStatistics.cpp, at least three finite accepted members are required;
N_effective and invalid fraction are reported, without replacement draws.
Failed outer pipelines count
as noncoverage; bias/scatter are explicitly conditional on a returned point estimate.
No oracle start, no resampling-until-success. Negative light currents use signed_sigma;
the relative legacy variant can fail its domain and that failure is reported.

`--method 0` is production fitSample; `--method 1` is bare LM425 diagnostic.
`--point-limit` (2500) and `--limit` (1500 for MC) match JFMFitSettings defaults;
fitSample itself caps each LM phase at 300 and uses the configured budget for NM.
`--case <exact-id>` can repeat; `--noise` and `--variant` filter.
Results are checkpointed every 16 replicas; rerun the identical command to resume.
Manifest mismatch refuses reuse. Use a new `--name` after any code, DLL, policy or adapter change.
Seeds depend on cell/replica/stream, not threads or scheduling. Large MC arrays are ephemeral;
disk NPZ retains only per-replica estimates, spread, intervals and diagnostics.

## Decision contract

Main metrics are known-truth bias/scatter, sigma calibration, pulls, 68.2689/95% symmetric
coverage and empirical percentile coverage. Gaussian symmetric intervals are an explicit
gate convention, not a claim that the GUI currently reports such intervals.
99% pointwise confidence intervals wholly outside bias ±0.1 sigma, width 0.95–1.05 or
coverage ±2 percentage points produce FAIL. Fully inside all margins plus identifiable
interior solutions produce PASS; otherwise UNDETERMINED. Sigma=0 or incomplete pipelines FAIL.
Flat/bound/skewed distributions use only binomial coverage for FAIL and cannot Gaussian-PASS.
No family-wise global PASS is inferred from pointwise tests. A small screen cannot certify
release; predeclare confirmation cells and independent confirmation seeds before selection.
CLI exit codes: 0=all parameters PASS, 1=any FAIL, 2=UNDETERMINED without FAIL.
Baseline characterization is expected to return a nonzero acceptance code; its evidence
is still complete. `check` returns zero only when all self-checks pass.
The finite-N pull-width factor sqrt((N-1)/(N-3)) is a normal approximation diagnostic;
reported raw width and actual normal-interval coverage remain visible. Coverage is not
silently corrected for finite N. CRB is a fixed-design local diagnostic, invalid as a global
bound after adaptive window selection; rank-deficient directions get NaN, never a pseudoinverse.
Chi-square uniformity is diagnostic for these current observed-data weights/adaptive windows,
not an automatic failure criterion. Known fixed sigma + fixed window is needed for that null.

Width confidence intervals use a delta-method sample-SD error from the empirical fourth
central moment of pulls, including observed tails. The normal power calculation is a planning
approximation. `analyze.py baseline` audits every replica ID and recomputes all metrics through
the same `metrics` function; it retains `metrics-producer.csv`, writes final per-cell CSVs,
`baseline-metrics.csv`, summaries and figures. Producer source hashes and final analysis hashes
are separate. The completed baseline data predate the final SE-only audit; source snapshots
are retained in the run folder. No fits were redrawn for this confidence-interval correction.

## Plugging in mcopt1 / lmopt1

`--adapter D:/.../policy.py` imports a policy with
`bootstrap(case, ideal, sigma, prefit, seed, N, threads, limit) -> structured numpy array`.
The required fields are `p` (N×8 physical values), `chi`, `status`, `flat`, `fallback`.
An optional `fit(case, y, sigma, prefit, seed, perturb, method, threads, limit)` callable
with the same structured output replaces the point estimator too (required for lmopt1).
The adapter must return exactly N draws without selecting only converged members, use the
given full voltage window, keep prefit starts, objective, bounds, noise law and sample IDs,
and record its source/policy hash in a separately named evidence run.
Sobol must use independent scrambles for each outer replica; the outer measurements stay IID.
Use full power-of-two nets, not a prefix selected by convergence. Hybrid CPU/GPU tails return
the entire population. For lmopt1 guarded stop/VARPRO, fit and bootstrap must both use the same
candidate solver via the adapter's `fit` and `bootstrap` functions; changing only MC tests conditional uncertainty, not full
fitter closure. Candidate/reference LM425 parity is an extra diagnostic check, never a closure
substitute; explain differences against known truth rather than treating a biased reference as truth.

Build/tests are in the report. Drobiazg (31–32), FP flags and product files are unchanged.


## closure2b — pełna siatka i GPU, 2026-12-03

Wznowienie evidence closure2: `tools/agents/runs/closure2b/closure2b-report.md`.
Poprzednie wyniki pozostają w closure1/closure2; nie sumować powtórzonych measurement IDs.
`high_power.py` zachowuje pełny prefit → point fit → MC oraz produkcyjny inner RNG.
Outer noise ma niezależny Gaussian PCG64 stream. Stałe K8192/N128 wynika z closure1 power analysis.
Uniform K8192 całej siatki wymaga około50h/12 workers według kosztu screeningu,
więc zadeklarowane endpoints to K64 dla200 komórek i K8192 dla24 regularnych4p
oraz nominal6p/7p floor/1%. Nieukończony endpoint pozostaje UNDETERMINED.

GPU paths: production FP64 full, persistent K16 + production completion,
hand-off K32 do MSVC AVX2 + completion oraz istniejące FP32 thread/warp.
Wszystkie200 komórek mają endpointK64; nominal4p floor/1% ma endpointK8192.
`gpu/` wymaga read-only `mcopt/build/{resumable,completion}.hpp` i
`runs/jfm-fp32stat1/experiments/`. Brak zmian produktu lub Drobiazg31–32.

```powershell
$env:CLOSURE2_RUN_DIR='D:/SJCM/01_SemiconductorStudio/tools/agents/runs/closure2b'
$env:CLOSURE_RUN_DIR="$env:CLOSURE2_RUN_DIR/contract-current"
# run.py obejmuje jeden build/test/GPU experiment przez build-lock; GPU także mutex.
.venv/Scripts/python.exe -B "$env:CLOSURE2_RUN_DIR/run.py" locked cpu-build bash "$env:CLOSURE2_RUN_DIR/build.sh"
.venv/Scripts/python.exe -B "$env:CLOSURE2_RUN_DIR/run.py" locked cpu-tests ctest --test-dir GPU-fit-bench/closure/build -C Release --output-on-failure
.venv/Scripts/python.exe -B "$env:CLOSURE2_RUN_DIR/run.py" locked gpu-build bash "$env:CLOSURE2_RUN_DIR/build-gpu.sh"
.venv/Scripts/python.exe -B "$env:CLOSURE2_RUN_DIR/run.py" gpu gpu-tests ctest --test-dir GPU-fit-bench/closure/gpu/build -C Release --output-on-failure
# CPU numeric campaigns i analiza nie trzymają build-lock.
.venv/Scripts/python.exe -B GPU-fit-bench/closure/audit_high_power.py
.venv/Scripts/python.exe -B GPU-fit-bench/closure/figures_high_power.py
```

`CLOSURE2_RUN_DIR` wybiera katalog evidence dla high_power, GPU drivers, audit i figures;
brak zmiennej zachowuje dawny default closure2. Do nowej metody używać nowej nazwy kampanii.
Manifest mismatch nadal odrzuca ciche reuse; migracja closure2b ma AST/SHA proof w run folderze.
`gpu_paths.py --name` tworzy osobny manifest. Pickle to prywatny file/IPC edge do GPU subprocess;
C++ wymienia typed Input/View/State/Output i arrays. Duże MC populations są ephemeral.

`audit_high_power.py` sprawdza kompletność/unikalność ID, równość wspólnych prefixes,
ten sam statistical gate, osobny WORKING physical gate oraz paired equivalence CI vsCPU.
Physical thresholds są robocze, do review właściciela z ojcem; flat/bound/rank/skew daje undetermined.
Małe K nie dowodzi equivalence nawet przy identycznych wynikach. CSV zachowuje metryki i CI,
PNG pokazuje heat maps. CPU campaign wall i GPU numeric wall nie są speed benchmarkiem.

### closure2c — wznowienie końcowe

Evidence i raport: `tools/agents/runs/closure2c/closure2c-report.md`.
Zachowano kompletne CPU i GPU K8192 control z closure2b oraz 28 gotowych komórek
GPU; `resume2c-proof.json` potwierdza producer source/DLL hashes bez zmian.
`CLOSURE2_RUN_DIR=.../runs/closure2c` kieruje dalsze checkpoints i analizę do nowego
katalogu. Stałe endpoints i seeds pozostają identyczne; nie sumować prefixes
closure2/closure2b/closure2c. Build i wszystkie CTest trzeba wykonać w każdym jobie.
Renderer zapisuje dziewięć PNG, w tym osobne mapy bias i local CRB ratio;
CRB pozostaje lokalną diagnostyką przy adaptacyjnym wyborze okna.
