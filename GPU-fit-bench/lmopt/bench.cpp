#include "fit_solver.hpp"
#include <algorithm>
#include <atomic>
#include <chrono>
#include <thread>
#include <vector>
#include <limits>
using namespace lm;
using Vec=std::vector<double>;
using Clock=std::chrono::steady_clock;

// Reorthogonalized QR of at most three linear columns; never factor J'J.
struct QR {
 int m,n; Vec q; double r[9]={}; bool valid=true;
 QR(const Vec& a,int m,int n):m(m),n(n),q(a){
  double largest=0;
  for(int j=0;j<n;++j){
   for(int pass=0;pass<2;++pass)for(int k=0;k<j;++k){double dot=0;for(int i=0;i<m;++i)dot+=q[i*n+k]*q[i*n+j];r[k*3+j]+=dot;for(int i=0;i<m;++i)q[i*n+j]-=dot*q[i*n+k];}
   double norm=0;for(int i=0;i<m;++i)norm=std::hypot(norm,q[i*n+j]);largest=std::max(largest,norm);
   if(!(norm>largest*1e-13)){valid=false;return;}r[j*3+j]=norm;for(int i=0;i<m;++i)q[i*n+j]/=norm;
  }
 }
 void back(double* x)const{for(int j=n-1;j>=0;--j){for(int k=j+1;k<n;++k)x[j]-=r[j*3+k]*x[k];x[j]/=r[j*3+j];}}
 void trans(double* x)const{for(int j=0;j<n;++j){for(int k=0;k<j;++k)x[j]-=r[k*3+j]*x[k];x[j]/=r[j*3+j];}}
 void solve(const Vec& b,double* x)const{for(int j=0;j<n;++j){x[j]=0;for(int i=0;i<m;++i)x[j]+=q[i*n+j]*b[i];}back(x);}
};

Vec residuals(GpuModelType model,const GpuParamLayout& l,const double* p,const double* v,const double* y,int m,Vec& J){
 double all[8];full(l,p,all);Vec r(m);J.resize(m*l.n_free);
 for(int i=0;i<m;++i){double dj[8],derivative;double value=current(model,v[i],all,l.T,dj,true);
  if(l.objective==JfmObjective::LogLegacy){r[i]=relativeLogResidual(value,y[i],true,true,dj);}
  else{r[i]=statisticalResidual(value,y[i],currentSigma(l,y[i],i),l,&derivative,true);for(int k=0;k<7;++k)dj[k]*=derivative;}
  for(int j=0;j<l.n_free;++j)J[i*l.n_free+j]=dj[l.free_to_total[j]];
 }return r;
}
struct Context {
 int method,calls=0,jacobians=0,trials=0,rejected=0,failed=0,cert_attempt=0,cert_pass=0;
 double cert_ms=0,ratio=0,pred=inf,gnstep=inf;GpuParamLayout original{};
 explicit Context(int method):method(method){}
 bool certify(GpuModelType model,const GpuParamLayout& l,const double* p,const double* v,const double* y,int m,double chi){
  auto begin=Clock::now();++cert_attempt;
  auto finish=[&](bool ok){cert_ms+=std::chrono::duration<double,std::milli>(Clock::now()-begin).count();cert_pass=ok;return ok;};
  const int n=l.n_free;double sc[8];
  for(int j=0;j<n;++j){int k=l.free_to_total[j];double nominal=std::abs(l.fixed_values[k]);sc[j]=std::max(std::abs(p[j]),std::max(nominal*1e-12,1e-30));if(k==6)sc[j]=std::max(nominal,1e-12);if(k==2&&std::abs(p[j])<nominal*1e-6)sc[j]=nominal;
   if(p[j]-l.min_bounds[j]<=1e-6*sc[j]||l.max_bounds[j]-p[j]<=1e-6*sc[j])return finish(false);
  }
  Vec a;auto r=residuals(model,l,p,v,y,m,a);++calls;++jacobians;double V[64]={};for(int j=0;j<n;++j){V[j*8+j]=1;for(int i=0;i<m;++i)a[i*n+j]*=sc[j];}
  // One-sided Jacobi SVD of relative J, retaining its small singular values.
  bool converged=false;
  for(int sweep=0;sweep<40;++sweep){bool changed=false;
   for(int j=0;j<n;++j)for(int k=j+1;k<n;++k){double aa=0,bb=0,ab=0;for(int i=0;i<m;++i){double x=a[i*n+j],z=a[i*n+k];aa+=x*x;bb+=z*z;ab+=x*z;}
    if(std::abs(ab)<=1e-14*std::sqrt(aa)*std::sqrt(bb)||ab==0)continue;changed=true;
    double tau=(bb-aa)/(2*ab),t=std::copysign(1.,tau)/(std::abs(tau)+std::hypot(1.,tau)),c=1/std::sqrt(1+t*t),s=c*t;
    for(int i=0;i<m;++i){double x=a[i*n+j],z=a[i*n+k];a[i*n+j]=c*x-s*z;a[i*n+k]=s*x+c*z;}
    for(int i=0;i<n;++i){double x=V[i*8+j],z=V[i*8+k];V[i*8+j]=c*x-s*z;V[i*8+k]=s*x+c*z;}
   }if(!changed){converged=true;break;}
  }
  if(!converged)return finish(false);
  double smin=inf,smax=0,step[8]={};pred=0;
  for(int j=0;j<n;++j){double ss=0,dot=0;for(int i=0;i<m;++i){ss+=a[i*n+j]*a[i*n+j];dot+=a[i*n+j]*r[i];}smin=std::min(smin,std::sqrt(ss));smax=std::max(smax,std::sqrt(ss));if(!(ss>0))return finish(false);pred+=dot*dot/ss;for(int k=0;k<n;++k)step[k]-=V[k*8+j]*dot/ss;}
  ratio=smin/smax;gnstep=0;for(int j=0;j<n;++j)gnstep=std::max(gnstep,std::abs(step[j]));
  return finish(std::isfinite(pred)&&ratio>1e-6&&pred<=1e-10*std::max(chi,1e-300)&&gnstep<=1e-5);
 }
 double project(GpuModelType model,GpuParamLayout& l,const double* p,const double* v,const double* y,int m,Vec* reduced=nullptr){
  double all[8];full(l,p,all);int indices[3],n=0;
  for(int j=0;j<original.n_free;++j){int k=original.free_to_total[j];if(k==3||k==5||k==6)indices[n++]=k;}
  Vec A(m*n),b(m),derivative(m*n*l.n_free),baseJ(m*l.n_free);
  double lo[3],hi[3],scale[3];
  for(int j=0;j<n;++j){int k=indices[j],f=0;while(original.free_to_total[f]!=k)++f;lo[j]=k==6?original.min_bounds[f]:1/original.max_bounds[f];hi[j]=k==6?original.max_bounds[f]:1/original.min_bounds[f];scale[j]=std::max(std::abs(k==6?original.fixed_values[k]:1/original.fixed_values[k]),1e-20);}
  double basis[8];std::copy(all,all+8,basis);basis[3]=basis[5]=1;basis[6]=0;
  for(int i=0;i<m;++i){double dj[8],bj[8],d=current(GpuModelType::SDRs,v[i],all,l.T,dj,true);current(model,v[i],basis,l.T,bj,true);
   const double u=-bj[3],ua=model==GpuModelType::SDRsRsh?0:-bj[5],sigma=currentSigma(l,y[i],i);
   if(!std::isfinite(d)||!std::isfinite(u)||!std::isfinite(ua))return inf;
   b[i]=(y[i]-d)/sigma;
   for(int j=0;j<n;++j)A[i*n+j]=(indices[j]==3?u:indices[j]==5?ua:-1)/sigma*scale[j];
   if(reduced)for(int j=0;j<l.n_free;++j){int k=l.free_to_total[j];double du=k==0||k==1?-all[2]*dj[k]:k==2?-d-all[2]*dj[2]:0;
    baseJ[i*l.n_free+j]=(k<=2?dj[k]:0)/sigma;
    for(int a=0;a<n;++a){double val=indices[a]==3?du:indices[a]==6?0:(all[4]*mpow(u,all[4]-1,true)*du+(k==4?ua*mlog(u==0?1:std::abs(u),true):0));derivative[(i*n+a)*l.n_free+j]=val/sigma*scale[a];}
   }
  }
  int patterns=1;for(int j=0;j<n;++j)patterns*=3;double best=inf,bestc[3]={};int bestfree[3],bestnf=0,bestpattern=0;
  for(int pattern=0;pattern<patterns;++pattern){int state=pattern,nf=0,free[3];double c[3]={};
   for(int j=0;j<n;++j){int s=state%3;state/=3;if(s==0)free[nf++]=j;else c[j]=(s==1?lo[j]:hi[j])/scale[j];}
   Vec aa(m*nf),bb=b;for(int i=0;i<m;++i){for(int j=0;j<n;++j)bb[i]-=A[i*n+j]*c[j];for(int j=0;j<nf;++j)aa[i*nf+j]=A[i*n+free[j]];}
   QR qr(aa,m,nf);if(!qr.valid)continue;double x[3]={};qr.solve(bb,x);bool valid=true;
   for(int j=0;j<nf;++j){int k=free[j];c[k]=x[j];valid&=c[k]>=lo[k]/scale[k]&&c[k]<=hi[k]/scale[k];}if(!valid)continue;
   double cost=0;for(int i=0;i<m;++i){double r=-b[i];for(int j=0;j<n;++j)r+=A[i*n+j]*c[j];cost+=r*r;}
   if(cost<best){best=cost;std::copy(c,c+n,bestc);std::copy(free,free+nf,bestfree);bestnf=nf;bestpattern=pattern;if(pattern==0)break;}
  }
  if(!std::isfinite(best))return inf;
  for(int j=0;j<n;++j){int k=indices[j],state=bestpattern%3;bestpattern/=3;int f=0;while(original.free_to_total[f]!=k)++f;
   // Preserve exact physical active bounds: 1/(1/Rmax) can land one ULP inside.
   l.fixed_values[k]=state?(k==6?(state==1?original.min_bounds[f]:original.max_bounds[f]):(state==1?original.max_bounds[f]:original.min_bounds[f])):std::clamp(k==6?bestc[j]*scale[j]:1/(bestc[j]*scale[j]),original.min_bounds[f],original.max_bounds[f]);
  }
  if(reduced){Vec af(m*bestnf),r(m);for(int i=0;i<m;++i){r[i]=-b[i];for(int a=0;a<n;++a)r[i]+=A[i*n+a]*bestc[a];for(int a=0;a<bestnf;++a)af[i*bestnf+a]=A[i*n+bestfree[a]];}
   QR qr(af,m,bestnf);if(!qr.valid)return inf;reduced->resize(m*l.n_free);
   for(int j=0;j<l.n_free;++j){Vec fixed(m);double correction[3]={},z[3]={};
    for(int i=0;i<m;++i){fixed[i]=baseJ[i*l.n_free+j];for(int a=0;a<n;++a)fixed[i]+=derivative[(i*n+a)*l.n_free+j]*bestc[a];
     for(int a=0;a<bestnf;++a){z[a]+=qr.q[i*bestnf+a]*fixed[i];correction[a]+=derivative[(i*n+bestfree[a])*l.n_free+j]*r[i];}}
    qr.trans(correction);
    // Golub-Pereyra: (I-QQ') Jfixed - Q R^-T (dA' r), constant active set.
    for(int i=0;i<m;++i){double value=fixed[i];for(int a=0;a<bestnf;++a)value-=qr.q[i*bestnf+a]*(z[a]+correction[a]);(*reduced)[i*l.n_free+j]=value;}
   }
  }
  return best;
 }
 double eval(GpuModelType model,const GpuParamLayout& input,const double* p,const double* v,const double* y,int m,double* h=nullptr,double* g=nullptr,bool precise=true,bool shared=true){
  ++calls;if(g)++jacobians;if(method!=2)return objective(model,input,p,v,y,m,h,g,precise,shared);
  auto l=input;Vec J;double cost=project(model,l,p,v,y,m,g?&J:nullptr);if(!std::isfinite(cost))return inf;
  double all[8];full(l,p,all);Vec r(m);cost=0;
  for(int i=0;i<m;++i){r[i]=(current(model,v[i],all,l.T,nullptr,true)-y[i])/currentSigma(l,y[i],i);cost+=r[i]*r[i];}
  if(g){std::fill(h,h+64,0);std::fill(g,g+8,0);for(int i=0;i<m;++i)for(int j=0;j<l.n_free;++j){g[j]+=J[i*l.n_free+j]*r[i];for(int k=0;k<l.n_free;++k)h[j*8+k]+=J[i*l.n_free+j]*J[i*l.n_free+k];}}
  return std::isfinite(cost)?cost:inf;
 }
};
#include "experiment.hpp"
Result run(int method,GpuModelType model,const GpuParamLayout& original,const double* initial,const double* v,const double* y,int m,int limit,Context& ctx){
 ctx.original=original;if(method==0)return fit_variant(model,original,initial,v,y,m,limit);
 if(method==2&&original.objective!=JfmObjective::SignedSigma){Result out;out.status=2;return out;}
 auto l=original;double p[8];std::copy(initial,initial+8,p);
 if(method==2){l.n_free=0;for(int j=0;j<original.n_free;++j){int k=original.free_to_total[j];if(k!=3&&k!=5&&k!=6){int f=l.n_free++;l.free_to_total[f]=k;l.min_bounds[f]=original.min_bounds[j];l.max_bounds[f]=original.max_bounds[j];p[f]=initial[j];}}}
 auto out=experiment(model,l,p,v,y,m,limit,ctx);
 if(method==2){if(!std::isfinite(ctx.project(model,l,out.p,v,y,m))){out.chi=inf;out.status=2;return out;}double values[8];full(l,out.p,values);for(int j=0;j<original.n_free;++j)out.p[j]=values[original.free_to_total[j]];
  double h[64],g[8];out.chi=objective(model,original,out.p,v,y,m,h,g,true,true);out.gradient=gradient(original,out.p,out.chi,h,g);
  if(out.status==1&&out.gradient>gtol)out.status=3;
 }
 return out;
}
Result dispatch(int method,GpuModelType model,const GpuParamLayout& l,const double* p,const double* v,const double* y,int m,int limit){Context ctx(method);return run(method,model,l,p,v,y,m,limit,ctx);}
#include "candidate_sample.hpp"
struct BaseOutput {Result fit;double ms;int calls,jacobians,trials,rejected,failed;};
struct Output {BaseOutput base;double cert_ms,ratio,pred,gnstep;int cert_attempt,cert_pass;};
static_assert(sizeof(Output)==176);
bool valid(int model,int n,int m,int samples,int objectiveType,const double* nominal,const double* lower,const double* upper,double T,const double* v,const double* ys,const double* sigmas,int method,int threads,int limit){
 if(!((n==4&&model==3)||(n==6&&model==8)||(n==7&&model==9))||m<=n||m>4096||samples<1||samples>1048576||objectiveType<0||objectiveType>1||threads<1||threads>24||method<0||method>2||limit<1||!(T>0)||!std::isfinite(T))return false;
 for(int j=0;j<7;++j)if(!std::isfinite(nominal[j]))return false;
 for(int j=0;j<n;++j)if(!(lower[j]<upper[j])||!std::isfinite(lower[j])||!std::isfinite(upper[j]))return false;
 for(int i=0;i<m;++i)if(!std::isfinite(v[i]))return false;
 for(size_t i=0;i<size_t(samples)*m;++i)if(!std::isfinite(ys[i])||!(sigmas[i]>0)||!std::isfinite(sigmas[i]))return false;return true;
}
GpuParamLayout layout(int n,int m,int objectiveType,const double* nominal,const double* lower,const double* upper,double T){GpuParamLayout l;l.n_total=7;l.n_free=n;l.T=T;l.dof=m-n;l.objective=objectiveType?JfmObjective::SignedSigma:JfmObjective::LogLegacy;std::copy(nominal,nominal+7,l.fixed_values);for(int j=0;j<n;++j){l.free_to_total[j]=j;l.min_bounds[j]=lower[j];l.max_bounds[j]=upper[j];}return l;}
extern "C" __declspec(dllexport) int batch(int model,int n,int m,int samples,int objectiveType,const double* nominal,const double* lower,const double* upper,double T,const double* v,const double* ys,const double* sigmas,const double* starts,int method,int threads,int limit,Output* output){
 if(!valid(model,n,m,samples,objectiveType,nominal,lower,upper,T,v,ys,sigmas,method,threads,limit))return 1;
 for(size_t i=0;i<size_t(samples)*8;++i)if(!std::isfinite(starts[i]))return 2;
 try{auto base=layout(n,m,objectiveType,nominal,lower,upper,T);std::atomic<int> next{0};std::vector<std::thread> pool;
  for(int t=0;t<std::min(threads,samples);++t)pool.emplace_back([&]{for(int id;(id=next.fetch_add(1))<samples;){auto l=base;l.point_sigma=sigmas+size_t(id)*m;Context ctx(method);auto begin=Clock::now();auto r=run(method,GpuModelType(model),l,starts+size_t(id)*8,v,ys+size_t(id)*m,m,limit,ctx);output[id]={{r,std::chrono::duration<double,std::milli>(Clock::now()-begin).count(),ctx.calls,ctx.jacobians,ctx.trials,ctx.rejected,ctx.failed},ctx.cert_ms,ctx.ratio,ctx.pred,ctx.gnstep,ctx.cert_attempt,ctx.cert_pass};}});
  for(auto& thread:pool)thread.join();return 0;
 }catch(...){return 3;}
}
extern "C" __declspec(dllexport) int evaluate(int model,int n,int m,const double* p,double T,const double* v,double* values,double* jac){if(n<1||n>7||m<1||!(T>0))return 1;for(int i=0;i<m;++i){double j[8];values[i]=current(GpuModelType(model),v[i],p,T,j,true);for(int k=0;k<n;++k)jac[i*n+k]=j[k];}return 0;}
struct ClosureOutput{Result fit;int fallback,flat;};
extern "C" __declspec(dllexport) int closure_batch(int model,int n,int m,int samples,int objectiveType,const double* fixed,const double* prefit,const double* lower,const double* upper,double T,const double* v,const double* ys,const double* sigmas,uint64_t seed,double perturb,int method,int threads,int limit,ClosureOutput* output){
 if(!valid(model,n,m,samples,objectiveType,fixed,lower,upper,T,v,ys,sigmas,method,threads,limit)||!std::isfinite(perturb)||perturb<0)return 1;
 for(int j=0;j<n;++j)if(!std::isfinite(prefit[j]))return 2;
 try{auto base=layout(n,m,objectiveType,fixed,lower,upper,T);for(int j=0;j<n;++j)base.fixed_values[j]=prefit[j];GpuNmConfig config;config.max_iter=limit;config.reduced_chi2_tol=-1;
  std::atomic<int> next{0};std::vector<std::thread> pool;for(int t=0;t<std::min(threads,samples);++t)pool.emplace_back([&]{for(int id;(id=next.fetch_add(1))<samples;){auto l=base;l.point_sigma=sigmas+size_t(id)*m;auto r=candidateSample(GpuModelType(model),l,config,v,ys+size_t(id)*m,m,seed,id,perturb,true,method);output[id]={r.result,int(r.fallback),int(r.flat)};}});for(auto& thread:pool)thread.join();return 0;
 }catch(...){return 3;}
}
extern "C" __declspec(dllexport) int closure_noise(int n,int m,uint64_t seed,double* z){if(n<1||m<1)return 1;for(int i=0;i<n;++i)for(int j=0;j<m;++j)z[size_t(i)*m+j]=normal(seed+uint64_t(i)*0xD1B54A32D192ED03ULL,j);return 0;}
extern "C" __declspec(dllexport) int reduced(int model,int n,int m,const double* nominal,const double* lower,const double* upper,double T,const double* v,const double* y,const double* sigma,const double* p,double* r,double* J,double* projected){
 if(!valid(model,n,m,1,1,nominal,lower,upper,T,v,y,sigma,2,1,300))return 1;
 auto original=layout(n,m,1,nominal,lower,upper,T);original.point_sigma=sigma;auto l=original;l.n_free=0;double packed[8]={};
 for(int j=0;j<n;++j)if(j!=3&&j!=5&&j!=6){int f=l.n_free++;l.free_to_total[f]=j;l.min_bounds[f]=lower[j];l.max_bounds[f]=upper[j];packed[f]=p[j];}
 Context ctx(2);ctx.original=original;Vec reduced;double cost=ctx.project(GpuModelType(model),l,packed,v,y,m,&reduced);if(!std::isfinite(cost))return 2;
 full(l,packed,projected);for(int i=0;i<m;++i)r[i]=(current(GpuModelType(model),v[i],projected,T,nullptr,true)-y[i])/sigma[i];std::copy(reduced.begin(),reduced.end(),J);return 0;
}
