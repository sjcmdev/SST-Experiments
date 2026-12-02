#include <cuda_runtime.h>
#include "lm_policy425.hpp"
#include "gpu_stationarity.hpp"
#include <fstream>
#include <iostream>
#include <vector>
#include <stdexcept>
using namespace lm;
void ck(cudaError_t code){if(code!=cudaSuccess)throw std::runtime_error(cudaGetErrorString(code));}
template<class T>std::vector<T> read(std::ifstream& in,int n){std::vector<T> v(n);in.read(reinterpret_cast<char*>(v.data()),n*sizeof(T));if(!in)throw std::runtime_error("short input");return v;}
template<class T>struct Device{T* p;explicit Device(int n){ck(cudaMalloc(&p,n*sizeof(T)));}~Device(){cudaFree(p);}void upload(const std::vector<T>& x){ck(cudaMemcpy(p,x.data(),x.size()*sizeof(T),cudaMemcpyHostToDevice));}};
__global__ void confirm(GpuModelType model,GpuParamLayout l,const double* v,const double* y,const double* sigma,const double* starts,int m,int n,Result* results){int id=blockIdx.x*blockDim.x+threadIdx.x;if(id>=n)return;l.point_sigma=sigma+size_t(id)*m;
 results[id*2]=fit_variant(model,l,starts+size_t(id)*8,v,y+size_t(id)*m,m);
 results[id*2+1]=gpu_stationarity(model,l,starts+size_t(id)*8,v,y+size_t(id)*m,m);
}
int main(int argc,char** argv){try{if(argc!=3)throw std::runtime_error("gpu_confirm input.bin output.bin");std::ifstream in(argv[1],std::ios::binary);auto header=read<int>(in,5);int model=header[0],n=header[1],m=header[2],samples=header[3];
 if(n<1||n>7||m<=n||m>1024||samples<1||samples>30000)throw std::runtime_error("invalid shape");double T=read<double>(in,1)[0];auto nominal=read<double>(in,7),lo=read<double>(in,n),hi=read<double>(in,n),v=read<double>(in,m),y=read<double>(in,m*samples),sigma=read<double>(in,m*samples),starts=read<double>(in,8*samples);
 if(in.peek()!=EOF)throw std::runtime_error("trailing input");GpuParamLayout l;l.n_total=7;l.n_free=n;l.T=T;l.dof=m-n;l.objective=header[4]?JfmObjective::SignedSigma:JfmObjective::LogLegacy;
 for(int j=0;j<7;++j)l.fixed_values[j]=nominal[j];for(int j=0;j<n;++j){l.free_to_total[j]=j;l.min_bounds[j]=lo[j];l.max_bounds[j]=hi[j];}
 Device<double> dv(m),dy(m*samples),ds(m*samples),dp(8*samples);Device<Result> out(2*samples);dv.upload(v);dy.upload(y);ds.upload(sigma);dp.upload(starts);
 confirm<<<(samples+127)/128,128>>>(GpuModelType(model),l,dv.p,dy.p,ds.p,dp.p,m,samples,out.p);ck(cudaDeviceSynchronize());std::vector<Result> r(2*samples);ck(cudaMemcpy(r.data(),out.p,r.size()*sizeof(Result),cudaMemcpyDeviceToHost));
 for(int id=0;id<samples;++id){l.point_sigma=sigma.data()+size_t(id)*m;for(int method=0;method<2;++method){auto host=method?gpu_stationarity(GpuModelType(model),l,starts.data()+size_t(id)*8,v.data(),y.data()+size_t(id)*m,m):fit_variant(GpuModelType(model),l,starts.data()+size_t(id)*8,v.data(),y.data()+size_t(id)*m,m);auto device=r[id*2+method];
   if(host.status!=device.status||host.iterations!=device.iterations||host.chi!=device.chi)throw std::runtime_error("host/device trajectory mismatch");for(int j=0;j<n;++j)if(host.p[j]!=device.p[j])throw std::runtime_error("host/device parameter mismatch");}}
 std::ofstream file(argv[2],std::ios::binary);file.write(reinterpret_cast<char*>(r.data()),r.size()*sizeof(Result));if(!file)throw std::runtime_error("write failed");std::cout<<"PASS "<<samples<<" draws x 2 policies: shared scalar CPU/GPU identical\n";return 0;
 }catch(const std::exception& e){std::cerr<<e.what()<<'\n';return 1;}}
