# GPU-fit-bench

Standalone experiment; JFM and SST-Libraries stay read-only. Requires CUDA 12.6, MSVC 2022, Python with numpy/scipy/PyYAML/mpmath, and adjacent checkouts.

From PowerShell in SST-Experiments:

```powershell
bash D:/SJCM/01_SemiconductorStudio/tools/agents/build-lock.sh cmd //c D:/SJCM/01_SemiconductorStudio/SST-Experiments/GPU-fit-bench/run-gpu0b.cmd
```

The single lock covers builds, the complete benchmark/oracle CTest suites, the gpuref check on the shared G0/A/B evaluator, and GPU timings. A failing numerical oracle is recorded in `oracle-gpu0b.exit` and does not mask benchmark parity failures. Both build directories are inside this repository.

`prepare_cases.py` reads the HZB project and current saved JFM settings. It preserves the saved T330/4p and T181/6p stages and runs JFM's Python prefit adapter for T247/7p. `case_bridge.cpp` includes the original FitEngine (only its application PCH include is omitted), runs the missing Simplex fit, and captures the request produced by `RunJFMMonteCarlo`, including calibration. Resolved JSON records the complete request and input provenance. The original engine also supplies CPU/CUDA robustness diagnostics, outside timing.

`generate.py` derives A and B double from the current read-only JFM solver. G0 includes the original GPU translation unit. Every variant calls its original device current evaluator. `--check cases` checks G0 against the original `gpuRunMonteCarlo` and checks A against G0, including fitted currents, iterations and status. B discrepancies are measured and reported. Float variants are omitted.

`results-gpu0b.csv` contains timing rows and mean/population-standard-deviation rows for all variants and sample counts. `python GPU-fit-bench/summarize_gpu0b.py` creates `REPORT-gpu0b.md` and `distributions-gpu0b.csv` from completed measurements. The original `REPORT.md` remains the historical gpu0 result on invalid inputs.

