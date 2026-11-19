@echo off
set "PATH=C:\Program Files (x86)\Microsoft Visual Studio\Installer;%PATH%"
call D:\Aplications\VisualStudio\VisualStudioIDE\VC\Auxiliary\Build\vcvars64.bat
if errorlevel 1 exit /b 1
cmake -S "%~dp0." -B "%~dp0build" -G "NMake Makefiles" -DCMAKE_BUILD_TYPE=Release
if errorlevel 1 exit /b 1
cmake --build "%~dp0build"
if errorlevel 1 exit /b 1
exit /b 0
