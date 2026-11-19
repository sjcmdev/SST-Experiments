# G4 — current models compiled on the fly

**Correctness PASS; G4 performance gates FAIL. Production G5/JIT: NO-GO.**

Experiment confined to `GPU-fit-bench/jit/`; JFM and the LM sources are unchanged.
The input is the working G3b policy **425**: log diode coordinates, conductance
shunts, Moré scaling, delayed damping, precision polish and shared FP64 arithmetic.
425 does not set the optional HYBRID/NM bit. The owner identified the baseline as
SST-Experiments `34014b1`; no git commands were used to inspect or change it.

## Description and generated code

The format is JSON metadata with two restricted text expressions:

```json
{
  "id": "example_4p",
  "T_K": 330.0,
  "diode": "diode_lw(V, I0_A, A, Rs_ohm, T_K)",
  "current_A": "I_LW + u/Rsh_ohm",
  "parameters": [
    {"name":"I0_A", "free":true, "value":1e-9, "min":1e-20, "max":1e-5},
    {"name":"A", "free":true, "value":2.0, "min":1.0, "max":4.0},
    {"name":"Rs_ohm", "free":true, "value":15.0, "min":0.0, "max":1000.0},
    {"name":"Rsh_ohm", "free":true, "value":50000.0, "min":100.0, "max":1e15}
  ]
}
```

6p adds `+ pow(u,alpha)/Rsh2_V_pow_alpha_per_A`; 7p adds `- Iph_A`.
Names carry parameter units; `A`, `alpha`, `A2` are dimensionless. Bounds and
values use those same units. The full second-diode description is in
`examples/second_diode.json`: `I_LW + u/Rsh_ohm + I02_A*exp(u/(A2*kT_V))`.
`kT_V = (k_B/q) T_K`. This diode uses the junction voltage of the first implicit
diode; it is an added user term, not a new coupled two-diode circuit equation.

The parser permits finite literals, names, `+ - * / pow exp log`, and one built-in
`diode_lw(V,I0,A,Rs,T_K)` returning `I_LW` and `u`. It rejects attributes, indexing,
arbitrary calls, duplicate names, invalid bounds/masks, and nonfinite inputs.
It never evaluates Python or inserts user text into C++ directly. Limits: eight
parameters (the existing solver capacity), 256 AST nodes, one implicit diode block.

`model.py` adapts the parenthesized expression emission and round-trip double
literals of `GPU-integration/src/code_gen.cpp`. It performs symbolic forward
differentiation, factoring the `I_LW`/`u` chain to retain G3b rounding. Repeated
subexpressions form a DAG: powers, current terms and Jacobian slopes are computed
once without reassociating arithmetic. The diode
block and its analytic derivatives are extracted from `lm/solver.cuh`: log-domain
Lambert W, the continuous Rs=0 limit, the junction-zero repair, and compensated
current summation. This is Drobiazg (31)–(32), **without −I0**. Temperature and
fixed values become `constexpr`; fixed columns have zero derivatives. The
Jacobian gates compare free parameter columns.

The generator includes the existing `solver.cuh`, `shared_math.cuh`, and
`variants.cuh` text, rather than maintaining a second LM implementation. The
coordinate predicates are specialized to the diode arguments and positive shunt
denominators so parameter names/order need not encode JFM's numeric indices.
For the captured JFM cases these predicates reproduce policy 425 exactly.

## Runtime and CPU path

`runtime.py` ports the small lifecycle from `GPU-integration/src/kernel_manager.cpp`
to ctypes: NVRTC create/compile/log/destroy, binary extraction, module load,
function lookup and unload. Unlike its PTX path, G4 requests **sm_89 cubin** with
`nvrtcGetCUBIN`, using C++17 and `--fmad=false` ([NVIDIA NVRTC 12.6](https://docs.nvidia.com/cuda/archive/12.6.0/nvrtc/index.html)).

`jit/cache/` is ignored. SHA-256 keys cover architecture, `nvrtcVersion`, source,
and ordered compiler options. Each entry contains identity, binary checksum and
cubin in one file. Writes use a unique same-directory temporary file, flush,
fsync, then atomic replace. A malformed/checksum-invalid entry or rejected module
is deleted and recompiled. Partial modules are unloaded on symbol lookup failure.
Cache tests exercise malformed files, checksum-valid invalid cubins, source/options
invalidation, and absence of leftover temporary files.

The same generated C++ builds offline into CPU DLLs with `/O2 /fp:strict`.
`CPU.evaluate`/`CPU.fit` need neither CUDA initialization nor a GPU. `operation`
and the stdin JSON CLI expose evaluation/fitting with model/sample IDs and typed
errors (`invalid_model`, `invalid_input`, `model_domain`, etc.). Status numbers
are inherited from LM. An offline description mismatch is rejected rather than
silently using a stale CPU model. This standalone experiment has no product Core
command/job or nanobind package; that integration belongs to G5.

Fitting retains G3b's positive-current objective
`sum((1 - ln(I_model)/ln(I_meas))^2)` and its precision polish, without sigma
weights. Evaluation accepts finite currents of either sign; fitting rejects
nonpositive measured currents and `I_meas = 1 A`. Signed-current objectives are
outside this experiment, rather than being silently substituted into policy 425.

## Measurements and gates

Date: 2026-11-19. NVIDIA GeForce RTX 4060, sm_89; NVRTC 12.6; CUDA driver API version 13030. CPU: Intel Core i7-13700KF. MSVC 19.44, CUDA Toolkit 12.6.20. Shared Windows/WDDM machine; the build-lock serializes compilers, test suites and GPU runs, without claiming complete machine isolation.

Both builds completed in **`GPU-fit-bench/jit/build`** and **`GPU-fit-bench/jit/build/cpu-only`**. The latter uses `JIT_GPU=OFF` and only the C++ compiler. Final main CTest: **2/2 PASS** (18.71 s); CPU-only CTest: **1/1 PASS**. Cache corruption/repair and source/options invalidation checks passed. Logs: local `validation.log`, `final-tests.log`, `final-timings.log` (ignored).

| Gate | Requirement | Result |
|---|---|---|
| CPU/GPU current and free Jacobian | relative error <= 1e-14, or bitwise | PASS: maximum 0 |
| JIT vs built-in LM, 20000 samples/case | parameters <= 1e-10; identical statuses | PASS: 80000/80000 bitwise results |
| CPU/GPU LM | additional 64 samples/case | PASS: 256/256 bitwise results |
| JIT LM time | <= 1.10 x built-in, each case | FAIL: T181 1.105856 x |
| Recompilation, cold and warm | median of 5 < 2000 ms | FAIL: 6p/7p; warm synthetic 2003.16 ms |
| Disk cache hit, cold and warm | median of 5 < 5 ms | FAIL: every model |
| New user model | compile, fit synthetic data, recover free parameters | PASS: two parameters, maximum relative error 0; status 1 |

### LM timing and parity

Five repetitions per implementation; alternating JIT/reference order. Entries are medians. Time includes kernel launch, synchronization and result download; excludes allocation, input uploads and noise generation equally for both paths. The gate uses the ratio of the two medians, not a selectively chosen repetition. Every run uses the captured bounds, starts, noise seed and ideal currents.

| Case | Samples | Max current / Jacobian relative error | Max parameter relative error | Status mismatches | JIT ms | Built-in ms | JIT/reference | Runtime gate |
|---|---:|---|---:|---:|---:|---:|---:|---|
| T181 6p | 20000 | 0 / 0 | 0 | 0 | 4546.93 | 4111.69 | 1.105856 | FAIL |
| T247 7p | 20000 | 0 / 0 | 0 | 0 | 13424.64 | 13308.68 | 1.008713 | PASS |
| T330 4p | 20000 | 0 / 0 | 0 | 0 | 3395.80 | 3563.41 | 0.952964 | PASS |
| synthetic 4p | 20000 | 0 / 0 | 0 | 0 | 340.39 | 342.15 | 0.994848 | PASS |

Current/Jacobian checks cover every captured voltage at the nominal point and four deterministic perturbations. Synthetic perturbation is zero, as in its captured request. CPU current/Jacobian differences are also zero. Bitwise LM parity includes the complete result structure: parameters, objective, statuses, iterations and stopping diagnostics. The full 20k matrix uses the final DAG-generated model and the retained default NVRTC options. Later host cache I/O cleanup leaves that model and solver binary unchanged; final CTest rechecks the integrated path.

The new model is in `examples/second_diode.json`. On 111 noiseless voltages, 0.03--1.1 V, starting from `A2=2.2`, `I02_A=2e-8 A`, both CPU and GPU recover **`A2=2.4`, `I02_A=3.5e-8 A` exactly**, status 1. The first diode and shunt are fixed; these are the only two free parameters. Its current and Jacobian agree bitwise between CPU/GPU, and its derivatives are checked against central differences. This demonstrates user-defined terms without modifying a JFM enum or evaluator.

### Compilation and disk cache

All entries are medians of five, in milliseconds. Cold compilation uses five fresh processes and empty isolated cache directories under `jit/cache/`; the cold cache hit is the first module load in another fresh process using the produced entry. Warm compilation uses one initialized process with five new source keys; each warm hit reloads the corresponding disk entry after unloading its module. No resident-module cache is substituted for a disk hit. Each hit includes key hashing, file read, identity/checksum validation, module load and all three function lookups. CUDA/NVRTC DLL loading, context initialization, expression generation and module unload are outside these timers. OS page caches are not forcibly flushed.

| Model | Compile cold ms | Compile warm ms | Hit cold ms | Hit warm ms | Compile gate | Hit gate |
|---|---:|---:|---:|---:|---|---|
| T181 6p | 2308.85 | 2363.47 | 6.015 | 8.350 | FAIL | FAIL |
| T247 7p | 2507.77 | 2568.56 | 6.278 | 8.407 | FAIL | FAIL |
| T330 4p | 1789.72 | 1748.98 | 6.062 | 7.800 | PASS | FAIL |
| synthetic 4p | 1676.90 | 2003.16 | 5.630 | 8.693 | FAIL | FAIL |
| user second diode | 1701.16 | 1799.16 | 5.635 | 7.435 | PASS | FAIL |

The cold-hit breakdown isolates **4.63--5.13 ms in the file read**. Module loading is 0.60--0.74 ms; function lookup is 0.12--0.16 ms. This attributes the measured overhead to the read phase; it does not establish an antivirus/filesystem root cause. A separate read-only Python I/O check on an older existing entry took about 0.4--0.5 ms for the whole non-CUDA cache path, so the fresh-entry protocol matters. The failed disk-hit gate is retained.

The unfactored generator repeated powers/slopes and was 35--38% slower in 6p/7p. DAG reuse reduced this to +10.6%/+0.9%. A bounded compiler-options screen also checked `--ptxas-options=-O2` and `-O1` on T181 (three warm-process cache misses and three 20k fits each). They preserved bitwise results but gave 2.63/2.15 s compilation and LM ratios 1.124/1.132. Both were rejected; final options remain `--gpu-architecture=sm_89 --std=c++17 --fmad=false`.

Raw, reviewable data: [gpu-full.json](gpu-full.json), [cpu-results.json](cpu-results.json), [gpu-tests.json](gpu-tests.json), [timings.json](timings.json), [options-screen.json](options-screen.json), and machine-readable [gates.json](gates.json). Per-sample 20k results are retained locally in `build/*_20000.npz`; seeds and input cases reproduce them. [inputs.sha256](inputs.sha256) records the input sources/data, which remained unchanged during this job. `gates.json` records the generated-source hashes and compiler options. No git commands were used.

## G5 recommendation

**NO-GO for promoting this JIT implementation into production BatchFit yet.** Numerical reuse is proven for the requested cases and the CPU fallback works, but the G4 latency gates and T181 runtime gate are not closed. Keep the passing policy-425 static LM as the GPU baseline. A focused G4 follow-up should reduce whole-kernel compilation cost, investigate fresh-entry read latency, and remove the remaining 6p overhead, then repeat the unchanged gates.

When these gates pass, introduce BatchFit in SST-Libraries/SST-Math through the existing Core command -> job and embedded nanobind path, with JSON-compatible inputs/outputs, explicit units, stable IDs and typed errors; JFM should be its first client. Retain CPU execution and expose stationary/flat-direction/fallback diagnostics from G3b. Product integration, signed-current objective changes, a complete high-precision oracle rerun, CapLab/PlotLab integration and deployment were not performed in this experiment.

## Reproduction

Run from SST-Experiments. The complete validator builds both configurations,
runs both CTest suites, the 20k matrix and all cold/warm measurements. Its build,
test and GPU children inherit one global lock. Standalone Python analysis and
source/data preparation run outside it.

```powershell
bash D:/SJCM/01_SemiconductorStudio/tools/agents/build-lock.sh cmd.exe //c D:/SJCM/01_SemiconductorStudio/SST-Experiments/GPU-fit-bench/jit/validate.cmd
```

For CPU-only builds configure CMake with `-DJIT_GPU=OFF`; no CUDA compiler/library
is needed. For other descriptions pass their paths in `-DJIT_MODEL_FILES=...`
(a semicolon-separated CMake list) and use a separate build directory. Generated
sources and descriptions live under that build's `generated/` directory.

The default benchmark generates descriptions directly from all four captured
`cases/*.resolved.json` inputs: voltage subset, ideal currents, free mask, bounds,
seed and perturbation/noise are retained. GPU noise is the same splitmix64/
Box–Muller path as LM. The offline cubin retains the built-in dynamic current;
the JIT cubin uses the generated current. Both run `variant_fit(...,425)`.
