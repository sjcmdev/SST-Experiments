#pragma once
#include "gpu/gpu_backend.hpp"
GpuMonteCarloRequest loadCase(const std::string& path);
GpuMonteCarloOutput originalGpuRunMonteCarlo(const GpuMonteCarloRequest&);
