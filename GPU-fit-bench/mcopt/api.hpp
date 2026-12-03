#pragma once
#include "resumable.hpp"
#include "completion.hpp"
struct Input {
 int model,n,m,samples,signed_sigma,limit;
 double T;
 uint64_t seed;
 const double *nominal,*lower,*upper,*v,*y,*sigma,*starts;
 const int* cpu_ids;
};
struct Output {lm::Result fit;int lm_status,fallback,flat,pad;};
static_assert(sizeof(lm::Result)==104 && sizeof(Output)==120);
JFM_HD inline Output pack(lm::FitOutcome x){return{x.result,x.lm_status,int(x.fallback),int(x.flat),0};}
JFM_HD inline GpuNmConfig settings(const Input& a){GpuNmConfig c;c.max_iter=a.limit;c.reduced_chi2_tol=-1;return c;}
struct Timing {double wall_ms;int handed;int avx2;};
inline GpuParamLayout layout(const Input& a,int id) {
 GpuParamLayout l;l.n_total=7;l.n_free=a.n;l.T=a.T;l.dof=a.m-a.n;
 l.objective=a.signed_sigma?JfmObjective::SignedSigma:JfmObjective::LogLegacy;
 for(int j=0;j<7;++j)l.fixed_values[j]=a.nominal[j];
 for(int j=0;j<a.n;++j){l.free_to_total[j]=j;l.min_bounds[j]=a.lower[j];l.max_bounds[j]=a.upper[j];}
 l.point_sigma=a.sigma;return l;
}
inline bool valid(const Input* a) {
 if(!a||a->n<1||a->n>7||a->m<=a->n||a->m>1024||a->samples<1||a->samples>1048576||a->limit<1||a->limit>2500||!(a->T>0)||!a->nominal||!a->lower||!a->upper||!a->v||!a->y||!a->sigma||!a->starts)return false;
 for(int j=0;j<a->n;++j)if(!(a->lower[j]<a->upper[j]))return false;
 return true;
}
extern "C" __declspec(dllexport) int cpu_batch(const Input*,int,Output*,Timing*);
extern "C" __declspec(dllexport) int oracle_batch(const Input*,int,Output*,Timing*);
extern "C" __declspec(dllexport) int make_starts(const Input*,double*);
extern "C" __declspec(dllexport) int gpu_batch(const Input*,int,int,int,Output*,Timing*);
extern "C" void cpu_finish(const Input*,int,mc::State*,Output*);
extern "C" void worker_qos();
extern "C" __declspec(dllexport) int process_qos();
extern "C" __declspec(dllexport) int evaluate(int,int,const double*,double,const double*,double*,double*);
