#include <cuda_runtime.h>
#include "gpu_types.hpp"
#include "diode_model_device.cuh"
#include <sst/physics/iv.hpp>
#include <array>
#include <vector>
#include <string_view>
#include <limits>
#include <iostream>
#include <iomanip>
#include <stdexcept>
#include "entrypoints.inc"

void ck(cudaError_t result) {
    if (result != cudaSuccess) throw std::runtime_error(cudaGetErrorString(result));
}

// Streaming protocol: model count T_K p[7], then count voltages_V; output cpu_A gpu_A.
int main() try {
    std::cout << std::setprecision(17);
    int model, count;
    double temperature;
    while (std::cin >> model >> count >> temperature) {
        if (model < 0 || model >= 10 || count < 1 || count > 1000000)
            throw std::runtime_error("invalid model/count");
        ParameterArray p{};
        for (auto& x : p) if (!(std::cin >> x)) throw std::runtime_error("truncated parameters");
        std::vector<double> v(count), out(count);
        for (auto& x : v) if (!(std::cin >> x)) throw std::runtime_error("truncated voltages");
        double *dv=nullptr, *dp=nullptr, *di=nullptr;
        ck(cudaMalloc(&dv,count*sizeof(double))); ck(cudaMalloc(&dp,sizeof(p)));
        ck(cudaMalloc(&di,count*sizeof(double)));
        ck(cudaMemcpy(dv,v.data(),count*sizeof(double),cudaMemcpyHostToDevice));
        ck(cudaMemcpy(dp,p.data(),sizeof(p),cudaMemcpyHostToDevice));
        evaluateCurrentKernel<<<(count+127)/128,128>>>(static_cast<GpuModelType>(model),dv,dp,temperature,di,count);
        ck(cudaGetLastError()); ck(cudaDeviceSynchronize());
        ck(cudaMemcpy(out.data(),di,count*sizeof(double),cudaMemcpyDeviceToHost));
        ck(cudaFree(dv)); ck(cudaFree(dp)); ck(cudaFree(di));
        const auto& spec=Models[model];
        for (int i=0;i<count;++i)
            std::cout << spec.current(v[i],temperature,p,spec.dark) << ' ' << out[i] << '\n';
    }
    if (!std::cin.eof()) throw std::runtime_error("invalid input");
    return 0;
} catch (const std::exception& e) {
    std::cerr << "ProbeError: " << e.what() << '\n'; return 2;
}
