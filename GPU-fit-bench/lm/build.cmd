@echo off
call D:\Aplications\VisualStudio\VisualStudioIDE\VC\Auxiliary\Build\vcvars64.bat
if errorlevel 1 exit /b 1
cmake -S D:/SJCM/01_SemiconductorStudio/SST-Experiments/GPU-fit-bench/lm -B D:/SJCM/01_SemiconductorStudio/SST-Experiments/GPU-fit-bench/lm/build -G "NMake Makefiles" -DCMAKE_BUILD_TYPE=Release -DCMAKE_CUDA_COMPILER="C:/Program Files/NVIDIA GPU Computing Toolkit/CUDA/v12.6/bin/nvcc.exe"
if errorlevel 1 exit /b 1
cmake --build D:/SJCM/01_SemiconductorStudio/SST-Experiments/GPU-fit-bench/lm/build
