@echo off
rem Run check_current.py prepare outside the lock before invoking this script.
cd /d D:\SJCM\01_SemiconductorStudio\SST-Experiments
call GPU-fit-bench\lm\build.cmd > GPU-fit-bench\lm\build.log 2>&1
if errorlevel 1 exit /b 1
GPU-fit-bench\lm\build\lm_bench.exe --probe GPU-fit-bench/lm/build/current_input.json GPU-fit-bench/lm/build/current_output.json > GPU-fit-bench/lm/probe.log 2>&1
if errorlevel 1 exit /b 1
ctest --test-dir GPU-fit-bench/lm/build --output-on-failure > GPU-fit-bench/lm/tests.log 2>&1
echo %errorlevel% > GPU-fit-bench/lm/tests.exit
exit /b 0
