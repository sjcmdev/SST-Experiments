cmake_minimum_required(VERSION 3.24)
project(JFMOracle LANGUAGES CXX CUDA)
set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CUDA_STANDARD 17)
set(CMAKE_CUDA_ARCHITECTURES 89 CACHE STRING "CUDA architectures")
get_filename_component(STUDIO "${CMAKE_CURRENT_SOURCE_DIR}/../../.." ABSOLUTE)
set(JFM "${STUDIO}/SST-Prototypes/Prototypes/JFM/src/Analysis")
set(LIB "${STUDIO}/SST-Libraries")
find_package(Python3 REQUIRED COMPONENTS Interpreter)
execute_process(COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/prepare.py"
  "${STUDIO}" "${CMAKE_CURRENT_BINARY_DIR}" COMMAND_ERROR_IS_FATAL ANY)
add_executable(jfm_oracle probe.cu "${LIB}/SST-Physics/src/iv.cpp" "${LIB}/SST-Math/src/lambert_w.cpp")
target_include_directories(jfm_oracle PRIVATE "${CMAKE_CURRENT_BINARY_DIR}" "${JFM}/Solver/gpu"
  "${JFM}/Solver/lambertw-gpu" "${LIB}/SST-Physics/include" "${LIB}/SST-Math/include"
  "${LIB}/Vendor/boost-math/include")
target_compile_options(jfm_oracle PRIVATE $<$<COMPILE_LANGUAGE:CUDA>:-allow-unsupported-compiler>)
enable_testing()
add_test(NAME oracle_reference_self_check COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/check.py" --self-test)
add_test(NAME oracle_double_gate COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/check.py"
  --probe "$<TARGET_FILE:jfm_oracle>" --output "${CMAKE_CURRENT_BINARY_DIR}/results")
