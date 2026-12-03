#pragma once
#include "resumable.hpp"
#include "completion.hpp"
struct Output { lm::Result result; int fallback,flat; };
static_assert(sizeof(Output)==112);
struct Input {
 int model,n,m,samples,objective,limit;
 double T,perturb;
 uint64_t seed;
 const double *fixed,*prefit,*lower,*upper,*v,*y,*sigma;
};
inline GpuParamLayout layout(const Input& a) {
 GpuParamLayout l;l.n_total=7;l.n_free=a.n;l.T=a.T;l.dof=a.m-a.n;l.point_sigma=a.sigma;
 l.objective=a.objective?JfmObjective::SignedSigma:JfmObjective::LogLegacy;
 for(int j=0;j<7;++j)l.fixed_values[j]=j<a.n?a.prefit[j]:a.fixed[j];
 for(int j=0;j<a.n;++j){l.free_to_total[j]=j;l.min_bounds[j]=a.lower[j];l.max_bounds[j]=a.upper[j];}
 return l;
}
inline GpuNmConfig settings(const Input& a){GpuNmConfig c;c.max_iter=a.limit;c.reduced_chi2_tol=-1;return c;}
extern "C" void finish_cpu(const Input*,int,const mc::State*,const unsigned char*,Output*);
