# lmopt1

Isolated R2 experiment, no product edits. Reuses read-only JFM model/J, AVX2 objective,
LM425 policy and full fitSample fallback, plus lmtune map/gates and closure1 metrics.
Only `lmopt/`, `runs/lmopt1/` and the explicitly requested G10 Vault section are written.
One build directory: `lmopt/build`, MSVC19.44 Release /O2 /fp:strict /arch:AVX2.

The commands below record the executed workflow from SST-Experiments. Do not rerun
them over historical binaries or evidence: live product headers now use RNG v2.
For a new run, first follow `runs/lmopt1/rng-v2-followup.md` and use a new RUN.

```powershell
bash D:/SJCM/01_SemiconductorStudio/tools/agents/build-lock.sh cmd.exe /c D:/SJCM/01_SemiconductorStudio/tools/agents/runs/lmopt1/configure.cmd
bash D:/SJCM/01_SemiconductorStudio/tools/agents/build-lock.sh bash D:/SJCM/01_SemiconductorStudio/tools/agents/runs/lmopt1/build.sh
bash D:/SJCM/01_SemiconductorStudio/tools/agents/build-lock.sh ctest --test-dir GPU-fit-bench/lmopt/build -C Release --output-on-failure
.venv/Scripts/python.exe -B GPU-fit-bench/lmopt/campaign.py screen
.venv/Scripts/python.exe -B GPU-fit-bench/lmopt/campaign.py gate --partition 0 --partitions 3
.venv/Scripts/python.exe -B GPU-fit-bench/lmopt/closure_run.py run --label closure-screen --workers 18
.venv/Scripts/python.exe -B GPU-fit-bench/lmopt/closure_run.py run --label closure-confirmation --workers 6
.venv/Scripts/python.exe -B GPU-fit-bench/lmopt/closure_run.py run --label closure-hard --workers 6
.venv/Scripts/python.exe -B GPU-fit-bench/lmopt/prepare_varpro.py
bash D:/SJCM/01_SemiconductorStudio/tools/agents/build-lock.sh cmd.exe /c D:/SJCM/01_SemiconductorStudio/tools/agents/runs/lmopt1/build-varpro.cmd
bash D:/SJCM/01_SemiconductorStudio/tools/agents/build-lock.sh .venv/Scripts/python.exe -B GPU-fit-bench/lmopt/varpro.py check
.venv/Scripts/python.exe -B GPU-fit-bench/lmopt/varpro.py screen
.venv/Scripts/python.exe -B GPU-fit-bench/lmopt/varpro.py gate --partition 0 --partitions 2
.venv/Scripts/python.exe -B GPU-fit-bench/lmopt/varpro.py closure --label closure-varpro --workers 12
.venv/Scripts/python.exe -B GPU-fit-bench/lmopt/varpro.py closure --label confirmation-varpro --workers 3
.venv/Scripts/python.exe -B GPU-fit-bench/lmopt/varpro.py closure --label hard-varpro --workers 3
bash D:/SJCM/01_SemiconductorStudio/tools/agents/build-lock.sh .venv/Scripts/python.exe -B GPU-fit-bench/lmopt/varpro.py timing
.venv/Scripts/python.exe -B GPU-fit-bench/lmopt/analyze.py --verify
```

The original `campaign.py gate --partitions 3` also needs partitions 1 and 2;
`varpro.py gate --partitions 2` needs partition 1. Partitions are disjoint, manifests
cover all cases/seeds; reuse checks source/DLL/config identity. NPZ commits before JSON.
Closure checkpoints audit exact replica IDs and retain failed pipelines/nonstationary draws.
Campaigns and analysis run outside build-lock; tests, builds, timing benchmark and GPU runs use it.
GPU confirmation wrapper acquires both build-lock and shared GPU mutex. It confirms
current/physical J/chi at CPU solver endpoints, not a CUDA port of either candidate.

Methods:0=unchanged LM425;1=guarded early stop, one direct-J SVD attempt at gtol,
otherwise unchanged425 polish;2=bounded VARPRO with exact analytic Golub–Pereyra reduced J,
signed_sigma only. Bare map limit300; closure keeps production LM/NM/polish budgets.
Neither changes Drobiazg31–32 or replaces the model by an implicit total-current equation.

Report, fixed thresholds, manifests, per-cell raw outputs, all gates, repeated timing and PNG:
`D:/SJCM/01_SemiconductorStudio/tools/agents/runs/lmopt1/lmopt1-report.md`.
Legacy VARPRO is N/A. No statistical PASS may be inferred from distribution parity alone.

Final VARPRO uses column-relative QR rank checks; `screen/gate` contain the immutable
LM425/guard reference and an excluded VARPRO pilot. `screen-varpro/gate-varpro` replace
only candidate2; final closure merges reference/guard CSV with `*-varpro` CSV.
Initial RNG-v1 headers are pinned in runs/lmopt1/frozen-analysis after
external RNG-v2 source drift; a fresh CMake build against live sources is a different law.
Do not overwrite historical binaries/data. `rng-v2-followup.md/.patch` describe a new-run
rebuild and revalidation. GPU confirmation checks endpoints, not candidate solver code.
