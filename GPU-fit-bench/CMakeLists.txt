cmake_minimum_required(VERSION 3.24)
project(GPUFitBench LANGUAGES CXX CUDA)
set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CUDA_STANDARD 17)
set(CMAKE_CUDA_ARCHITECTURES 89)
get_filename_component(STUDIO "${CMAKE_CURRENT_SOURCE_DIR}/../.." ABSOLUTE)
set(JFM "${STUDIO}/SST-Prototypes/Prototypes/JFM/src/Analysis/Solver")
set(LIB "${STUDIO}/SST-Libraries")
find_package(Python3 REQUIRED COMPONENTS Interpreter)
execute_process(COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/generate.py" COMMAND_ERROR_IS_FATAL ANY)
add_executable(gpu_fit_bench bench.cu case_bridge.cpp
  "${JFM}/solver/diode_objective.cpp" "${JFM}/solver/objective.cpp"
  "${LIB}/SST-Math/src/nelder_mead.cpp" "${LIB}/SST-Math/src/param_utils.cpp"
  "${LIB}/SST-Math/src/lambert_w.cpp" "${LIB}/SST-Physics/src/iv.cpp")
target_include_directories(gpu_fit_bench PRIVATE "${JFM}" "${JFM}/gpu" "${JFM}/lambertw-gpu"
  "${STUDIO}/SST-Prototypes" "${STUDIO}/SST-Prototypes/Prototypes/JFM/src" "${STUDIO}/SST-Prototypes/Vendor/json/include"
  "${LIB}/SST-Math/include" "${LIB}/SST-Physics/include" "${LIB}/Vendor/boost-math/include")
target_compile_options(gpu_fit_bench PRIVATE $<$<COMPILE_LANGUAGE:CUDA>:-lineinfo;-Xptxas=-v;-allow-unsupported-compiler>)
enable_testing()
add_test(NAME numerical_self_check COMMAND gpu_fit_bench --check "${CMAKE_CURRENT_SOURCE_DIR}/cases")
