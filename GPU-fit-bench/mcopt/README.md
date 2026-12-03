# mcopt1: randomized Sobol MC and CPU/GPU continuation

Standalone experiment; JFM is read-only. Product LM425, shared FP64 model and AVX2
objective are compiled from `wt-cl/jfmarr1`. The full `fitSample` path is retained:
LM cap300, existing NM fallback/config1500, terminal LM polish300 and flat flags.
`prepare.py` applies refill's exact-replacement resume technique and generates the
unchanged fallback tail; tests compare the real product oracle, including forced fallback. The Python
case loader reuses `lmtune/campaign.py` and its frozen HZB anchors/PREFIT evidence.
Only real Python/file edges use JSON/NPZ. C++ exchanges typed `Input`, `State`, `Result`.

Build in `mcopt/build` with MSVC Release/CUDA12.6, `/fp:strict`, AVX2 and `--fmad=false`.
Use the job's `configure.cmd` and `run.py` under `tools/agents/runs/mcopt1` for build
and GPU mutex/build-lock receipts. Run CTest under both locks because it calls CUDA.

```
python -B campaign.py pilot
python -B campaign.py sample 0 15 262144
python -B campaign.py ordering 16
python -B campaign.py coverage 16 1 256 4096
python -B campaign.py hybrid 0 1 20000 5 32 4096
python -B analyze.py
```

Use the workspace `.venv/Scripts/python.exe`. `sample` indices are case index ×4 +
noise index (0.5/1/3/5%). Cases: 16 assigned HZB, three nominal known truths,
one separately labelled synthetic T2477p stress, tiny Rs/huge Rsh for each model.
`sample` uses 16 independent IID replicates (20k/30k prefixes), 16 Owen scrambles and
16 paired tangent-rotated scrambles, plus a separate large IID reference. Raw fit
results and seeds are saved before statistical analysis. Numeric CPU campaigns do
not acquire build-lock. Each short paired GPU benchmark gets its own child process,
GPU mutex and build-lock; training, prediction and statistics remain outside it. The
CPU comparison is interleaved inside that benchmark; long CPU campaigns stay unlocked.

Statistical IID controls use an independent NumPy PCG64 noise domain. The product
normal() reuses a uniform across adjacent samples and with I0 starts; archived
production-RNG controls cannot certify the requested IID precision/coverage.
Replicate seeds are mixed into separate domains to avoid overlapping native start
streams. Native starts and the complete production fitSample arithmetic stay intact.
Hybrid measurements retain the exact product noise/start mapping and all existing
receipts; statistical results do not silently claim to validate that RNG law.

Owen scrambling has 52 prefix-keyed binary permutations using the existing product
SplitMix64 primitive. A scalar NumPy oracle checks it bitwise. This is a finite
seeded PRNG implementation of nested scrambling, not SciPy's LMS+shift. Orthogonal
tangent rotation preserves standard-normal covariance and concentrates the linear
model sensitivity in leading coordinates. Natural ordering is retained as a control.
No samples are discarded or replaced. Pausing resumes the original state/sample ID.

The harness measures generation + typed binding + fit + result statistics. It does
not measure the Core job dispatch, GUI, HDF5 save or fresh PREFIT estimation per outer
coverage dataset. These limits prevent calling this a complete production MC timing.
Model bounds and likelihood are explicit in `cases.json`; MC config1500, LM cap300
and native PREFIT±5% starts match the inspected production path. Statistical IID
noise has a separate PCG64 domain; hybrid retains the production noise mapping.
Legacy HZB likelihood and synthetic signed-sigma remain
separate. Approximate RQMC KS calibration uses independent-scramble CDFs; IID KS
p-values are never assigned to a dependent Sobol net.
