#include "fit_solver.hpp"
#include <algorithm>
#include <atomic>
#include <thread>
#include <vector>

// Binding edge: arrays are typed throughout the production solver.
struct Output { lm::Result result; int fallback,flat; };
static_assert(sizeof(Output)==112);
extern "C" __declspec(dllexport) int closure_avx2() { return int(lm::cpu::avx2Available()); }
extern "C" __declspec(dllexport) int closure_batch(int model,int n,int m,int samples,int objective,
 const double* fixed,const double* prefit,const double* lower,const double* upper,double T,
 const double* v,const double* y,const double* sigma,uint64_t seed,double perturb,int method,int threads,int limit,Output* out) {
 if(!((n==4&&model==3)||(n==6&&model==8)||(n==7&&model==9))||m<=n||m>4096||samples<1||samples>1048576||threads<1||threads>16||limit<1||method<0||method>1||!(T>0)||!std::isfinite(T)||
 !fixed||!prefit||!lower||!upper||!v||!y||!sigma||!out)return 1;
 for(int j=0;j<n;++j)if(!(lower[j]<upper[j])||!std::isfinite(lower[j])||!std::isfinite(upper[j])||!std::isfinite(prefit[j]))return 2;
 for(int i=0;i<m;++i)if(!std::isfinite(v[i]))return 2;
 for(size_t i=0;i<size_t(samples)*m;++i)if(!(sigma[i]>0)||!std::isfinite(sigma[i])||!std::isfinite(y[i]))return 2;
 try {
  GpuParamLayout l;l.n_total=7;l.n_free=n;l.T=T;l.dof=m-n;
  l.objective=objective?JfmObjective::SignedSigma:JfmObjective::LogLegacy;
  for(int j=0;j<7;++j)l.fixed_values[j]=j<n?prefit[j]:fixed[j];
  for(int j=0;j<n;++j){l.free_to_total[j]=j;l.min_bounds[j]=lower[j];l.max_bounds[j]=upper[j];}
  GpuNmConfig config;config.max_iter=limit;config.reduced_chi2_tol=-1;
  std::atomic<int> next{0};std::vector<std::thread> pool;
  for(int t=0;t<std::min(threads,samples);++t)pool.emplace_back([&]{
   for(int id;(id=next.fetch_add(1))<samples;){auto layout=l;layout.point_sigma=sigma+size_t(id)*m;
    auto* data=y+size_t(id)*m;
    if(method==0){auto r=lm::fitSample(GpuModelType(model),layout,config,v,data,m,seed,id,perturb,true);out[id]={r.result,int(r.fallback),int(r.flat)};}
    else {double start[8]={};lm::start(layout,seed,id,perturb,start);auto r=lm::fit_variant(GpuModelType(model),layout,start,v,data,m,limit);out[id]={r,0,int(lm::flatDirections(GpuModelType(model),layout,r.p,v,data,m))};}
   }
  });
  for(auto& thread:pool)thread.join();return 0;
 }catch(...){return 3;}
}
extern "C" __declspec(dllexport) int closure_model(int model,int n,int m,const double* p,double T,const double* v,double* y,double* J) {
 if(n<1||n>7||m<1||!p||!v||!y||!J||!(T>0))return 1;
 for(int i=0;i<m;++i){double j[8];y[i]=lm::current(GpuModelType(model),v[i],p,T,j,true);for(int k=0;k<n;++k)J[i*n+k]=j[k];}return 0;
}
extern "C" __declspec(dllexport) int closure_noise(int n,int m,uint64_t seed,double* z) {
 if(n<1||m<1||!z)return 1;
 for(int i=0;i<n;++i)for(int j=0;j<m;++j)z[size_t(i)*m+j]=lm::normal(seed+uint64_t(i)*0xD1B54A32D192ED03ULL,j);return 0;
}
