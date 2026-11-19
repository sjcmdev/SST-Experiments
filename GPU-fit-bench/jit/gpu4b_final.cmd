@echo off
rem Invoke through build-lock.sh; builds and test children inherit its lock.
call "%~dp0build.cmd"
if errorlevel 1 exit /b 1
cmake -S "%~dp0." -B "%~dp0build/cpu-only" -G "NMake Makefiles" -DCMAKE_BUILD_TYPE=Release -DJIT_GPU=OFF
if errorlevel 1 exit /b 1
cmake --build "%~dp0build/cpu-only"
if errorlevel 1 exit /b 1
ctest --test-dir "%~dp0build/cpu-only" --output-on-failure
if errorlevel 1 exit /b 1
ctest --test-dir "%~dp0build" --output-on-failure
exit /b %errorlevel%
