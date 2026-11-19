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

## gpu4b

Date: 2026-11-19. Same RTX 4060/sm_89, CUDA/NVRTC 12.6, MSVC 19.44 and policy 425. All builds, CTest suites, NVRTC compilations, link operations and GPU measurements run under the shared `build-lock.sh`. Source preparation and analysis run outside it. No git commands were used; all entries in `inputs.sha256` were rechecked unchanged.

### Compiler and code-generation screen

T181 screen: five warm-process compilations per variant, median; three alternating JIT/built-in pairs, 4000 samples per implementation, median ratio. Every fit repetition compares the complete result bytes. Nominal currents and free Jacobian columns also compare bitwise. These 4000-sample ratios are a screen, not the 20000-sample gate. All variants disable FMA contraction and fast math; performance runs have line information off. Compiler timings exclude module loading and cache writes; the final latency measurements below include them.

| Variant | NVRTC ms | Link ms | Total compilation ms | LM / built-in (4k) | LM registers | Spill stores / loads B |
|---|---:|---:|---:|---:|---:|---:|
| whole | 2918.81 | 0.00 | 2918.97 | 0.991211 | 94 | 0 / 0 |
| minimal | 2653.83 | 0.00 | 2653.94 | 0.993011 | 94 | 0 / 0 |
| default-device | 2695.86 | 0.00 | 2695.90 | 0.990977 | 94 | 0 / 0 |
| c++11 | 2519.40 | 0.00 | 2519.43 | 0.992144 | 94 | 0 / 0 |
| c++14 | 2643.34 | 0.00 | 2643.37 | 0.989915 | 94 | 0 / 0 |
| c++20 | 2588.35 | 0.00 | 2588.40 | 0.991115 | 94 | 0 / 0 |
| lto | 15.70 | 2636.46 | 2653.95 | 0.991734 | 94 | 0 / 0 |
| reg64 | 2691.56 | 0.00 | 2691.58 | 0.991803 | 64 | 572 / 588 |
| reg80 | 2526.15 | 0.00 | 2526.18 | 0.982394 | 80 | 136 / 188 |
| guard-log | 2501.82 | 0.00 | 2501.85 | 0.990827 | 94 | 0 / 0 |
| force-inline | 2690.98 | 0.00 | 2691.01 | 0.991151 | 94 | 0 / 0 |
| runtime-temperature | 2602.04 | 0.00 | 2602.08 | 0.991922 | 94 | 0 / 0 |
| noinline-current | 1034.83 | 0.00 | 1034.86 | 0.999560 | 95 | 0 / 0 |
| noinline-math | 1846.88 | 0.00 | 1846.91 | 0.988749 | 96 | 0 / 0 |

NVRTC already saw no active host headers in G4: its RTC preprocessor branch used CUDA builtins. Removing the inactive host branch reduced the text by 217 bytes. Minimal text, default-device, and C++11/14/17/20 produce identical executable `.text.*` sections (C++11/14 cubin metadata differs); their timing differences cannot be attributed to different generated kernels.

`lm_lto.fatbin` is built once by NVCC with `--fatbin -arch=lto_89 --fmad=false`. It exports an unresolved model/Jacobian and coordinate predicates, so the same solver artifact serves all five descriptions. NVRTC compiles only the model and its small math/type dependencies using `-dlto`; nvJitLink 12.6 combines its LTO-IR with that fatbin using `-lto -fma=0`. This follows [NVIDIA's CUDA 12.6 device-LTO example](https://docs.nvidia.com/cuda/archive/12.6.0/nvjitlink/index.html#example-device-lto). The linked cubin has no separate `current`, `conductance` or `logarithmic` function symbol, confirming cross-unit inlining. Its LM register/stack counts and runtime match the whole-program path, but linker backend compilation still dominates latency: reducing NVRTC to 15.70 ms does not close the 2 s gate. This is an observed bottleneck, not proof of a physical lower bound.

The selected change outlines the generated `current` with `__noinline__` in NVRTC only. CPU code keeps `inline`; the built-in kernel and shared arithmetic sources are unchanged. This prevents cloning the complete model/Jacobian into multiple LM objective call sites, cutting T181 compilation from 2918.97 to 1034.86 ms in this screen. LM uses 95 registers versus 94 before and 106 in the built-in kernel, with the same 2576 B stack and zero spill stores/loads. Limits of 64 and 80 registers introduce spills and do not close compilation latency.

Raw screen, five compilation timings, three LM timing pairs, source hashes and ptxas diagnostics: [gpu4b-screen.json](gpu4b-screen.json). Original screen sources/cubins and disassemblies are retained locally in `build/gpu4b-*`.

Outlining the model also reduces the measured T181 cubin from 401760 to 286304 bytes (28.7%). The mathematical expressions, their ordering, and the shared FP64 helper bodies are retained.

### Full LM gate and bitwise validation

Five alternating pairs at 20000 samples per case. The gate remains the ratio of the two medians. Every repetition compares all result bytes, including parameters, objective, status, iterations and stopping diagnostics. All 80000 distinct sample results pass bitwise (400000 selected/reference comparisons over the five repetitions). Nominal currents and free Jacobian columns also pass bitwise. Last-repetition arrays are retained in `build/gpu4b-noinline-current-*-20000.npz`.

| Case | JIT ms | Built-in ms | JIT / built-in | Bitwise samples |
|---|---:|---:|---:|---:|
| HZB_T181_6p | 4717.72 | 4321.01 | 1.091810 | 20000 / 20000 |
| HZB_T247_7p | 13308.66 | 13307.06 | 1.000120 | 20000 / 20000 |
| HZB_T330_4p | 3306.80 | 3532.49 | 0.936110 | 20000 / 20000 |
| synthetic_forward_4p | 327.78 | 341.95 | 0.958566 | 20000 / 20000 |

In the same job, the original T181 whole-program source (same G4 source hash) measures 4649.11 / 4222.41 ms = **1.101054**, still outside 1.10. The selected outlined model measures **1.091810**, leaving only 0.82 percentage points of margin. Individual timings vary on this shared WDDM machine; the data establish a passing five-run gate, not a robust production speedup independent of scheduling variation. Raw pairs and attributes: [gpu4b-full-noinline-current.json](gpu4b-full-noinline-current.json).

### Cache profile and population fix

Hashing the source/options identity is memoized once per process; every disk load still validates its identity and complete binary checksum. Files are mapped with a private view and released after `cuModuleLoadData`; the hit timer includes unmapping. Repeated fits can borrow a module/function map owned by the CUDA runner, with source generation cached by description. `GPU.close()` releases the borrower; `CUDA.clear_modules()` unloads the resident modules after their users close. This experiment retains all entries until that call; G5 needs an explicit worker lifetime/eviction policy.

Mapping alone does not solve G4's fresh-entry stall: the unprimed medians are 5.82--6.31 ms cold and 7.90--12.10 ms warm. Detailed filesystem-only analysis of five fresh files per variant isolates **5.765 ms in the first `open()`**, versus 0.032 ms in `stat`, 0.022 ms creating the mapping, and 0.135 ms touching the mapped bytes (medians of each component). A one-byte read by the writer reduces a later fresh process's first mapped-read total from 5.968 to 0.189 ms. Full-read and mapped-read priming give 0.174/0.199 ms; one byte is sufficient. These are filesystem measurements, not CUDA runs; the system component responsible for the stall was not identified. [Unprimed GPU profile](gpu4b-cache-unprimed.json), [filesystem analysis](gpu4b-io.json).

The runtime now performs that one-byte read immediately after the atomic cache replacement. **Its full first-open cost is inside the measured cache miss**, rather than an untimed benchmark prewarm. The compiler gate still counts NVRTC, module loading, lookups, atomic write/fsync and this population step; the disk-hit gate is still the first load in a fresh process of a newly populated entry. No gate or timer boundary was relaxed. Final population medians add 6.20--14.90 ms cold and 6.25--10.91 ms warm.

Five fresh-process misses/hits and five warm-process misses/hits per model; empty isolated cache directories, new source keys for each repetition, no forced OS page-cache flush, as in G4. Resident values are medians of 25 lookups; complete repeated GPU construction includes description validation and source identification. Source generation and CUDA initialization remain outside disk-hit/compiler timers, as in G4. The final default emits the same outlined device function used by the full matrix, with `JIT_CURRENT` selecting `__noinline__` only in NVRTC.

| Model | Compile cold ms | Compile warm ms | Disk hit cold ms | Disk hit warm ms | Resident lookup ms | Complete resident request ms |
|---|---:|---:|---:|---:|---:|---:|
| HZB_T181_6p | 1089.77 | 1186.79 | 1.266 | 1.306 | 0.094 | 0.143 |
| HZB_T247_7p | 1066.58 | 1163.65 | 1.281 | 1.131 | 0.058 | 0.148 |
| HZB_T330_4p | 957.29 | 1065.33 | 1.154 | 1.317 | 0.101 | 0.130 |
| synthetic_forward_4p | 969.01 | 990.53 | 1.186 | 1.095 | 0.057 | 0.140 |
| user_second_diode | 923.79 | 1033.01 | 1.372 | 1.085 | 0.060 | 0.145 |

Cold-hit phase medians span: identity/hash key 0.202--0.227 ms; file open/stat/map 0.060--0.068 ms; metadata/checksum validation 0.176--0.204 ms; module load 0.525--0.716 ms; all three function lookups 0.107--0.121 ms; unmap 0.044--0.052 ms. The measured driver/module work has no 5 ms floor.

One-time CUDA/NVRTC DLL + driver/device + primary-context initialization is **57.807 ms median**, 54.459--64.316 ms across the 25 fresh hit processes; DLL binding/loading is 2.132 ms, driver/device initialization 12.120 ms, and primary-context retain/set-current 43.532 ms (component medians). Python startup/imports are outside that number. After module load, the first one-point evaluation (buffer allocation/upload, kernel, download and frees) is 0.579 ms median versus 0.443 ms for the second. The launch API itself is 0.033 versus 0.011 ms, and synchronization is 0.028 versus 0.026 ms. These startup costs are reported separately from the actual disk and resident cache-hit costs; none is silently charged to LM runtime or removed from a changed gate. Raw final data: [gpu4b-cache-final.json](gpu4b-cache-final.json).

### Final gates, builds and G5 decision

**All unchanged G4 gates PASS for the selected configuration.** The earlier G4
NO-GO performance result is superseded by this gpu4b measurement for this machine.

| Gate | Original requirement | gpu4b worst per-model median | Result |
|---|---|---:|---|
| Compile, cold and warm | < 2000 ms | 1186.79 ms, including population priming | PASS |
| Disk hit, cold and warm | < 5 ms | 1.373 ms, including hashing/validation/load/lookups/unmap | PASS |
| LM, each captured case | <= 1.10 x built-in | 1.091810 x, T181 | PASS |
| LM correctness | bitwise against built-in 425 | 80000 / 80000 distinct results | PASS |

Final builds completed in **`GPU-fit-bench/jit/build`** and
**`GPU-fit-bench/jit/build/cpu-only`**. Final main CTest: **2/2 PASS**, 19.53 s;
CPU-only CTest: **1/1 PASS**, 0.30 s. They ran after the final source/cache changes.
Tests include exact CPU/JIT/built-in current/free-Jacobian bytes at nominal and
perturbed points, complete LM result bytes, LTO model evaluation/fit parity,
custom-model recovery, corrupt/empty entry repair, options/source invalidation,
hash memoization and shared-module borrower lifetime. Final checks revalidated
all original input hashes, and reloaded the four stored 20k NPZ pairs: each pair
has identical complete result bytes. Raw [GPU tests](gpu4b-tests.json),
[CPU-only tests](gpu4b-cpu-tests.json), and [gates/provenance](gpu4b-gates.json).

**G5: GO for a scoped BatchFit prototype using the outlined whole-program JIT,
primed verified disk cache and resident modules.** Keep the static policy-425
path and CPU execution. Put BatchFit behind the existing Core command -> job ->
embedded nanobind route, exposing headless JSON-compatible requests/results with
units, stable IDs and typed errors. Keep LTO as an experimental comparison:
its 2.64 s link backend does not satisfy the compile gate despite 16 ms NVRTC.
Before production, define context/worker ownership and cache eviction, and check
T181 performance stability on an isolated machine: its measured margin is only
0.82 percentage points on this shared WDDM system. No product/Core/nanobind/UI
integration or validation on another GPU/toolchain was performed here.

Reproduce from SST-Experiments; each whole command and its compiler/test/GPU
children inherit the global lock. Filesystem-only profiling and report/data
analysis run without it.

```powershell
bash D:/SJCM/01_SemiconductorStudio/tools/agents/build-lock.sh cmd.exe //c D:/SJCM/01_SemiconductorStudio/SST-Experiments/GPU-fit-bench/jit/gpu4b_validate.cmd
bash D:/SJCM/01_SemiconductorStudio/tools/agents/build-lock.sh python GPU-fit-bench/jit/gpu4b.py full --variant final --samples 20000 --fit-reps 5
```

The first command builds both configurations, runs both complete CTest suites,
and measures all 14 compiler/code-layout variants. The second repeats the full
selected 20k matrix, a T181 whole-program control, and the five-process cold/warm
latency protocol including the custom model. To rerun only the final latency
protocol, use the same locked Python command with `cache --variant final`.
