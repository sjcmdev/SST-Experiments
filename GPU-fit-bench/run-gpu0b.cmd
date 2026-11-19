@echo off
cd /d D:\SJCM\01_SemiconductorStudio\SST-Experiments
python GPU-fit-bench/prepare_cases.py > GPU-fit-bench/prepare-gpu0b.log 2>&1
if errorlevel 1 exit /b 1
call GPU-fit-bench/build.cmd > GPU-fit-bench/build-gpu0b.log 2>&1
if errorlevel 1 exit /b 1
call GPU-fit-bench/oracle/build.cmd > GPU-fit-bench/oracle-build-gpu0b.log 2>&1
if errorlevel 1 exit /b 1
ctest --test-dir GPU-fit-bench/oracle/build --output-on-failure > GPU-fit-bench/oracle-tests-gpu0b.log 2>&1
python GPU-fit-bench/export_oracle.py > GPU-fit-bench/export-oracle-gpu0b.log 2>&1
if errorlevel 1 exit /b 1
python GPU-fit-bench/oracle/check.py --probe GPU-fit-bench/oracle/build/jfm_oracle.exe --variant GPU-fit-bench/oracle/cases/gpu0b-evaluation.jsonl --output GPU-fit-bench/oracle/cases/gpu0b > GPU-fit-bench/oracle-gpu0b.log 2>&1
echo %errorlevel% > GPU-fit-bench/oracle-gpu0b.exit
ctest --test-dir GPU-fit-bench/build --output-on-failure > GPU-fit-bench/tests-gpu0b.log 2>&1
if errorlevel 1 exit /b 1
GPU-fit-bench\build\gpu_fit_bench.exe --timing GPU-fit-bench/cases > GPU-fit-bench/results-gpu0b.csv 2> GPU-fit-bench/run-errors-gpu0b.log
if errorlevel 1 exit /b 1
python GPU-fit-bench/check_workload.py > GPU-fit-bench/workload-oracle-gpu0b.log 2>&1
echo %errorlevel% > GPU-fit-bench/workload-oracle-gpu0b.exit
python GPU-fit-bench/summarize_gpu0b.py
exit /b %errorlevel%
