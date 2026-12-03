#include <cuda_runtime.h>
#include "paths.hpp"
#include "warp32.cuh"
#include <stdexcept>
#include <vector>

__device__ Output pack(lm::FitOutcome x) { return {x.result,int(x.fallback),int(x.flat)}; }
__device__ Output pack(lm32::FitOutcome x) {
 Output r{};
 for(int j=0;j<8;++j)r.result.p[j]=x.result.p[j];
 r.result.chi=x.result.chi;r.result.gradient=x.result.gradient;
 r.result.relative_change=x.result.relative_change;r.result.step=x.result.step;
 r.result.iterations=x.result.iterations;r.result.status=x.result.status;
 r.fallback=int(x.fallback);r.flat=int(x.flat);return r;
}
static void ck(cudaError_t e) { if(e!=cudaSuccess)throw std::runtime_error(cudaGetErrorString(e)); }
template<class T>struct Device {
 T* p=nullptr;
 explicit Device(size_t n){ck(cudaMalloc(&p,n*sizeof(T)));}
 ~Device(){cudaFree(p);}
 void put(const T* x,size_t n){ck(cudaMemcpy(p,x,n*sizeof(T),cudaMemcpyHostToDevice));}
 void get(T* x,size_t n){ck(cudaMemcpy(x,p,n*sizeof(T),cudaMemcpyDeviceToHost));}
};
struct View {GpuModelType model;GpuParamLayout l;GpuNmConfig config;int m;uint64_t seed;double perturb;const double *v,*y;};
__global__ void fit64(const View* views,int count,int n,Output* out) {
 int id=blockIdx.x*blockDim.x+threadIdx.x;if(id>=count*n)return;
 auto a=views[id/n];int sample=id%n;
 out[id]=pack(lm::fitSample(a.model,a.l,a.config,a.v,a.y+size_t(sample)*a.m,a.m,a.seed,sample,a.perturb,true));
}
__global__ void fit32(const View* views,int count,int n,Output* out) {
 int id=blockIdx.x*blockDim.x+threadIdx.x;if(id>=count*n)return;
 auto a=views[id/n];int sample=id%n;
 out[id]=pack(lm32::fitSample(a.model,convert(a.l),convert(a.config),a.v,a.y+size_t(sample)*a.m,a.m,a.seed,sample,float(a.perturb),true));
}
__global__ void warpFit32(const View* views,int count,int n,Output* out) {
 int id=(blockIdx.x*blockDim.x+threadIdx.x)/32;if(id>=count*n)return;
 auto a=views[id/n];int sample=id%n;
 __shared__ warp32::State states[4];auto& s=states[threadIdx.x/32];
 warp32::fit(s,a.model,convert(a.l),convert(a.config),a.v,a.y+size_t(sample)*a.m,a.m,a.seed,sample,float(a.perturb),true);
 if(warp32::leader())out[id]=pack(s.out);
}
// Refill's full-warp queue; retain original sample IDs and production completion.
__global__ void persistent64(const View* views,int count,int n,Output* out,int* next) {
 int id=-1;bool exhausted=false;mc::State s;View a;
 while(true) {
  if(id<0&&!exhausted) {
   id=atomicAdd(next,1);
   if(id>=count*n){id=-1;exhausted=true;}
   else{a=views[id/n];double p[8];lm::start(a.l,a.seed,id%n,5,p);s=mc::initialize(a.model,a.l,p,a.v,a.y+size_t(id%n)*a.m,a.m);}
  }
  if(!__any_sync(0xffffffff,id>=0))return;
  if(id>=0) {
   const double* y=a.y+size_t(id%n)*a.m;
   mc::advance(s,a.model,a.l,a.v,y,a.m,16,a.config.max_iter<300?a.config.max_iter:300);
   if(s.done||s.next>=300||s.next>=a.config.max_iter) {
    out[id]=pack(mc::finish_from_lm(s.out,a.model,a.l,a.config,a.v,y,a.m,a.seed,id%n));id=-1;
   }
  }
 }
}
__global__ void handoff64(const View* views,int count,int n,Output* out,mc::State* states,unsigned char* tails) {
 int id=blockIdx.x*blockDim.x+threadIdx.x;if(id>=count*n)return;
 auto a=views[id/n];int sample=id%n;const double* y=a.y+size_t(sample)*a.m;
 double p[8];lm::start(a.l,a.seed,sample,5,p);auto s=mc::initialize(a.model,a.l,p,a.v,y,a.m);
 mc::advance(s,a.model,a.l,a.v,y,a.m,32,a.config.max_iter<300?a.config.max_iter:300);
 tails[id]=!s.done||s.out.status!=1;states[id]=s;
 if(!tails[id])out[id]=pack(mc::finish_from_lm(s.out,a.model,a.l,a.config,a.v,y,a.m,a.seed,sample));
}
extern "C" __declspec(dllexport) int paths_many(const Input* inputs,int count,int path,Output* out) {
 if(!inputs||!out||count<1||count>256||path<0||path>4)return 1;
 const int n=inputs[0].samples;
 if(n<1||n>32768||size_t(n)*count>1048576)return 1;
 size_t points=0;
 for(int k=0;k<count;++k){const auto& a=inputs[k];
  if(!((a.n==4&&a.model==3)||(a.n==6&&a.model==8)||(a.n==7&&a.model==9))||a.m<=a.n||a.m>4096||a.samples!=n||a.limit<1||!(a.T>0)||!std::isfinite(a.T)||
   !a.fixed||!a.prefit||!a.lower||!a.upper||!a.v||!a.y||!a.sigma||(a.perturb!=0&&a.perturb!=5))return 1;
  for(int j=0;j<a.n;++j)if(!(a.lower[j]<a.upper[j])||!std::isfinite(a.lower[j])||!std::isfinite(a.upper[j])||!std::isfinite(a.prefit[j]))return 1;
  for(int i=0;i<a.m;++i)if(!std::isfinite(a.v[i])||!(a.sigma[i]>0)||!std::isfinite(a.sigma[i]))return 1;
  for(size_t i=0;i<size_t(n)*a.m;++i)if(!std::isfinite(a.y[i]))return 1;
  points+=size_t(a.m)*(n+2);
 }
 try {
  std::vector<double> data;data.reserve(points);std::vector<View> views;
  Device<double> device(points);Device<View> dv(count);Device<Output> result(size_t(count)*n);Device<int> next(1);
  for(int k=0;k<count;++k){const auto& a=inputs[k];size_t offset=data.size();
   data.insert(data.end(),a.v,a.v+a.m);data.insert(data.end(),a.sigma,a.sigma+a.m);data.insert(data.end(),a.y,a.y+size_t(n)*a.m);
   auto l=layout(a);l.point_sigma=device.p+offset+a.m;
   views.push_back({GpuModelType(a.model),l,settings(a),a.m,a.seed,a.perturb,device.p+offset,device.p+offset+2*a.m});
  }
  device.put(data.data(),data.size());dv.put(views.data(),views.size());int total=count*n;
  bool mc=n>1&&inputs[0].perturb==5;
  if(path==1&&mc){ck(cudaMemset(next.p,0,sizeof(int)));persistent64<<<32,128>>>(dv.p,count,n,result.p,next.p);}
  else if(path==4&&mc){
   Device<mc::State> states(total);Device<unsigned char> tails(total);
   handoff64<<<(total+127)/128,128>>>(dv.p,count,n,result.p,states.p,tails.p);ck(cudaGetLastError());
   std::vector<mc::State> host(total);std::vector<unsigned char> flags(total);
   states.get(host.data(),total);tails.get(flags.data(),total);result.get(out,total);
   finish_cpu(inputs,count,host.data(),flags.data(),out);return 0;
  }
  else if(path==0||path==1||path==4)fit64<<<(total+127)/128,128>>>(dv.p,count,n,result.p);
  else if(path==2)fit32<<<(total+127)/128,128>>>(dv.p,count,n,result.p);
  else warpFit32<<<(total+3)/4,128>>>(dv.p,count,n,result.p);
  ck(cudaGetLastError());result.get(out,total);return 0;
 }catch(...){return 2;}
}
