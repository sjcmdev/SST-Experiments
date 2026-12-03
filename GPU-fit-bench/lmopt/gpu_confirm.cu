#include <cuda_runtime.h>
#include "lm_core.hpp"
#include <fstream>
#include <iostream>
#include <vector>
#include <stdexcept>
using namespace lm;
void ck(cudaError_t code){if(code!=cudaSuccess)throw std::runtime_error(cudaGetErrorString(code));}
template<class T>std::vector<T> read(std::ifstream& in,size_t n){std::vector<T> x(n);in.read(reinterpret_cast<char*>(x.data()),n*sizeof(T));if(!in)throw std::runtime_error("short input");return x;}
template<class T>struct Device{T* p;explicit Device(size_t n){ck(cudaMalloc(&p,n*sizeof(T)));}~Device(){cudaFree(p);}void upload(const std::vector<T>& x){ck(cudaMemcpy(p,x.data(),x.size()*sizeof(T),cudaMemcpyHostToDevice));}};
__global__ void evaluate_points(GpuModelType model,double T,const double* v,const double* p,int m,int samples,double* output){int id=blockIdx.x*blockDim.x+threadIdx.x;if(id>=samples*m)return;int sample=id/m,point=id%m;double* row=output+size_t(id)*8;row[0]=current(model,v[point],p+size_t(sample)*8,T,row+1,true);}
int main(int argc,char** argv){try{
 if(argc!=3)throw std::runtime_error("gpu_confirm input.bin output.bin");std::ifstream in(argv[1],std::ios::binary);auto h=read<int>(in,4);int model=h[0],n=h[1],m=h[2],samples=h[3];
 if(!((n==4&&model==3)||(n==6&&model==8)||(n==7&&model==9))||m<=n||m>4096||samples<1||samples>65536)throw std::runtime_error("invalid shape");double T=read<double>(in,1)[0];auto v=read<double>(in,m),p=read<double>(in,size_t(samples)*8);if(in.peek()!=EOF)throw std::runtime_error("trailing input");
 Device<double> dv(m),dp(size_t(samples)*8),out(size_t(samples)*m*8);dv.upload(v);dp.upload(p);evaluate_points<<<(samples*m+127)/128,128>>>(GpuModelType(model),T,dv.p,dp.p,m,samples,out.p);ck(cudaDeviceSynchronize());std::vector<double> result(size_t(samples)*m*8);ck(cudaMemcpy(result.data(),out.p,result.size()*sizeof(double),cudaMemcpyDeviceToHost));
 for(int sample=0;sample<samples;++sample)for(int i=0;i<m;++i){double jac[8];double value=current(GpuModelType(model),v[i],p.data()+sample*8,T,jac,true);const double* row=result.data()+(size_t(sample)*m+i)*8;if(value!=row[0])throw std::runtime_error("CPU/GPU current mismatch");for(int k=0;k<n;++k)if(jac[k]!=row[k+1])throw std::runtime_error("CPU/GPU analytic J mismatch");}
 std::ofstream file(argv[2],std::ios::binary);file.write(reinterpret_cast<char*>(result.data()),result.size()*sizeof(double));if(!file)throw std::runtime_error("write failed");std::cout<<"PASS "<<samples<<" endpoints: CPU/GPU current and analytic physical J bit-identical\n";return 0;
 }catch(const std::exception& error){std::cerr<<error.what()<<'\n';return 1;}}
