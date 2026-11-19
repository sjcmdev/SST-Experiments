@echo off
rem Caller holds build-lock; prepare input with check_current.py prepare outside it.
cd /d D:\SJCM\01_SemiconductorStudio\SST-Experiments
GPU-fit-bench\lm\build\lm_bench.exe --probe GPU-fit-bench/lm/build/current_input.json GPU-fit-bench/lm/build/current_output.json > GPU-fit-bench/lm/gpu3b-probe.log 2>&1
if errorlevel 1 exit /b 1
ctest --test-dir GPU-fit-bench/lm/build --output-on-failure --output-junit D:/SJCM/01_SemiconductorStudio/SST-Experiments/GPU-fit-bench/lm/gpu3b-tests.xml > GPU-fit-bench/lm/gpu3b-tests.log 2>&1
set test_exit=%errorlevel%
echo %test_exit% > GPU-fit-bench/lm/gpu3b-tests.exit
exit /b %test_exit%
