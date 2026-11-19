@echo off
rem Invoke this whole suite through tools/agents/build-lock.sh.
call "%~dp0build.cmd"
if errorlevel 1 exit /b 1
cmake -S "%~dp0." -B "%~dp0build/cpu-only" -G "NMake Makefiles" -DCMAKE_BUILD_TYPE=Release -DJIT_GPU=OFF
if errorlevel 1 exit /b 1
cmake --build "%~dp0build/cpu-only"
if errorlevel 1 exit /b 1
ctest --test-dir "%~dp0build/cpu-only" --output-on-failure
if errorlevel 1 exit /b 1
ctest --test-dir "%~dp0build" --output-on-failure
if errorlevel 1 exit /b 1
python "%~dp0test_jit.py" --build "%~dp0build" --full --samples 20000
if errorlevel 1 exit /b 1
python "%~dp0test_jit.py" --build "%~dp0build" --timings
if errorlevel 1 exit /b 1
exit /b 0
