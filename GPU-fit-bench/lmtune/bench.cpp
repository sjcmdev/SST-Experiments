#include "lm_policy425.hpp"
#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstring>
#include <thread>
#include <vector>
#include <stdexcept>
using namespace lm;
using Vec=std::vector<double>;

// Small streaming Givens QR: factor the augmented J, never its normal matrix.
bool qr(const Vec& a,const Vec& rhs,int rows,int n,double* x) {
 double R[64]={},z[8]={};
 for(int i=0;i<rows;++i){double row[8];for(int j=0;j<n;++j)row[j]=a[i*n+j];double b=rhs[i];
  for(int j=0;j<n;++j){double d=std::hypot(R[j*8+j],row[j]);if(d==0)continue;double c=R[j*8+j]/d,s=row[j]/d;
   for(int k=j;k<n;++k){double t=c*R[j*8+k]+s*row[k];row[k]=-s*R[j*8+k]+c*row[k];R[j*8+k]=t;}
   double t=c*z[j]+s*b;b=-s*z[j]+c*b;z[j]=t;}}
 for(int j=n-1;j>=0;--j){if(!(std::abs(R[j*8+j])>1e-28))return false;double b=z[j];for(int k=j+1;k<n;++k)b-=R[j*8+k]*x[k];x[j]=b/R[j*8+j];}return true;
}
double residual(double I,double y,int i,const GpuParamLayout& l,double* derivative=nullptr) {
 if(l.objective==JfmObjective::LogLegacy){if(!(I>0&&y>0&&y!=1))return inf;
  double d[7]={1,1,1,1,1,1,1};double r=relativeLogResidual(I,y,true,true,derivative?d:nullptr);if(derivative)*derivative=d[0];return r;}
 return statisticalResidual(I,y,currentSigma(l,y,i),l,derivative,true);
}
Vec residuals(GpuModelType model,const GpuParamLayout& l,const double* p,const double* v,const double* y,int m,Vec* J=nullptr) {
 double all[8];full(l,p,all);Vec r(m);if(J)J->resize(m*l.n_free);
 for(int i=0;i<m;++i){double dj[8],d;double I=current(model,v[i],all,l.T,J?dj:nullptr,true);r[i]=residual(I,y[i],i,l,J?&d:nullptr);
  if(J)for(int j=0;j<l.n_free;++j)(*J)[i*l.n_free+j]=dj[l.free_to_total[j]]*d;}return r;
}
double norm2(const double* x,int n){double s=0;for(int j=0;j<n;++j)s+=x[j]*x[j];return s;}
struct Context {
 int method,calls=0,jacobians=0,trials=0,rejected=0,failed=0,updates=0;double nu=2,radius=1;
 double previous[8]={};Vec cachedJ,cachedR,cachedP,pendingJ,pendingR,pendingP;GpuParamLayout original{};double linear[8]={};
 explicit Context(int method):method(method){}
 // Bounded variable projection is valid only for signed_sigma with fixed sigma.
 void project(GpuModelType model,GpuParamLayout& l,const double* p,const double* v,const double* y,int m) {
  double all[8];full(l,p,all);int indices[3],n=0;
  for(int j=0;j<original.n_free;++j){int k=original.free_to_total[j];if(k==3||k==5||k==6)indices[n++]=k;}
  Vec A(m*n),b(m);double lo[3],hi[3],sc[3];
  for(int j=0;j<n;++j){int k=indices[j],f=0;while(original.free_to_total[f]!=k)++f;
   lo[j]=k==6?original.min_bounds[f]:1/original.max_bounds[f];hi[j]=k==6?original.max_bounds[f]:1/original.min_bounds[f];
   sc[j]=std::max(std::abs(k==6?original.fixed_values[k]:1/original.fixed_values[k]),1e-20);}
  double base[8];std::copy(all,all+8,base);base[3]=base[5]=1e300;base[6]=0;
  for(int i=0;i<m;++i){double dj[8],diode=current(model,v[i],base,l.T,dj,true),u=v[i]-base[2]*diode,sigma=currentSigma(l,y[i],i);
   b[i]=(y[i]-diode)/sigma;
   for(int j=0;j<n;++j)A[i*n+j]=(indices[j]==3?u:indices[j]==5?mpow(u,base[4],true):-1)/sigma*sc[j];}
  int patterns=1;for(int j=0;j<n;++j)patterns*=3;double best=inf,bestc[3]={};
  for(int pattern=0;pattern<patterns;++pattern){int state=pattern,nf=0,free[3];double c[3]={};
   for(int j=0;j<n;++j){int s=state%3;state/=3;if(s==0)free[nf++]=j;else c[j]=(s==1?lo[j]:hi[j])/sc[j];}
   Vec aa(m*nf),bb=b;for(int i=0;i<m;++i){for(int j=0;j<n;++j)bb[i]-=A[i*n+j]*c[j];for(int j=0;j<nf;++j)aa[i*nf+j]=A[i*n+free[j]];}
   double x[8]={};if(nf&&!qr(aa,bb,m,nf,x))continue;bool valid=true;
   for(int j=0;j<nf;++j){int k=free[j];c[k]=x[j];valid&=c[k]>=lo[k]/sc[k]&&c[k]<=hi[k]/sc[k];}if(!valid)continue;
   double cost=0;for(int i=0;i<m;++i){double r=-b[i];for(int j=0;j<n;++j)r+=A[i*n+j]*c[j];cost+=r*r;}
   if(cost<best){best=cost;std::copy(c,c+n,bestc);if(pattern==0)break;}}
  for(int j=0;j<n;++j){int k=indices[j];linear[k]=k==6?bestc[j]*sc[j]:1/(bestc[j]*sc[j]);l.fixed_values[k]=linear[k];}
 }
 double eval(GpuModelType model,const GpuParamLayout& input,const double* p,const double* v,const double* y,int m,double* h=nullptr,double* g=nullptr,bool precise=true,bool shared=true){
  ++calls;if(g)++jacobians;
  if(method!=5&&method!=13)return objective(model,input,p,v,y,m,h,g,precise,shared);
  auto l=input;Vec J,r;
  if(method==13){project(model,l,p,v,y,m);r=residuals(model,l,p,v,y,m);if(g){J.resize(m*l.n_free);
    for(int j=0;j<l.n_free;++j){double pp[8],pm[8];std::copy(p,p+8,pp);std::copy(p,p+8,pm);double d=std::max(std::max(std::abs(p[j]),std::abs(original.fixed_values[l.free_to_total[j]])*1e-6)*1e-5,1e-300);
     pp[j]=std::min(p[j]+d,l.max_bounds[j]);pm[j]=std::max(p[j]-d,l.min_bounds[j]);auto lp=input,lm=input;
     project(model,lp,pp,v,y,m);project(model,lm,pm,v,y,m);auto rp=residuals(model,lp,pp,v,y,m),rm=residuals(model,lm,pm,v,y,m);calls+=2;
     for(int i=0;i<m;++i)J[i*l.n_free+j]=(rp[i]-rm[i])/(pp[j]-pm[j]);}
   }project(model,l,p,v,y,m);
  }else{
   bool secant=g&&!cachedJ.empty()&&updates%5!=0;
   r=residuals(model,l,p,v,y,m,g&&!secant?&J:nullptr);
   if(secant){--jacobians;J=cachedJ;}
   if(g&&!cachedJ.empty()&&updates%5!=0){double d[8],den=0;for(int j=0;j<l.n_free;++j){d[j]=(p[j]-cachedP[j])/std::max(std::abs(original.fixed_values[l.free_to_total[j]]),1e-20);den+=d[j]*d[j];}
    if(den>1e-24){J=cachedJ;for(int i=0;i<m;++i){double e=r[i]-cachedR[i];for(int j=0;j<l.n_free;++j)e-=J[i*l.n_free+j]*(p[j]-cachedP[j]);
      for(int j=0;j<l.n_free;++j)J[i*l.n_free+j]+=e*d[j]/den/std::max(std::abs(original.fixed_values[l.free_to_total[j]]),1e-20);}}}
   if(g){pendingJ=J;pendingR=r;pendingP.assign(p,p+8);if(cachedJ.empty()){cachedJ=J;cachedR=r;cachedP=pendingP;}}
  }
  double chi=0;for(double x:r)chi+=x*x;if(g){std::fill(h,h+64,0);std::fill(g,g+8,0);
   for(int i=0;i<m;++i)for(int j=0;j<l.n_free;++j){g[j]+=J[i*l.n_free+j]*r[i];for(int k=0;k<l.n_free;++k)h[j*8+k]+=J[i*l.n_free+j]*J[i*l.n_free+k];}}
  return std::isfinite(chi)?chi:inf;
 }
 void map(const GpuParamLayout& l,const double* p,const double* b,const double* scale,double* out,double factor=1){
  for(int j=0;j<l.n_free;++j){int k=l.free_to_total[j];double delta=factor*b[j]/scale[j],x=p[j];
   if(method!=11&&(k==3||k==5)){double q=1/x+delta;x=q<=1/l.max_bounds[j]?l.max_bounds[j]:q>=1/l.min_bounds[j]?l.min_bounds[j]:1/q;}
   else if(k==0||k==2||(method==11&&(k==3||k==5)))x=(x+logfloor(l,j))*mexp(std::clamp(delta,-4.,4.),true)-logfloor(l,j);else x+=delta;
   out[j]=std::clamp(x,l.min_bounds[j],l.max_bounds[j]);}
 }
 void modify(GpuModelType model,const GpuParamLayout& l,const double* p,const double* v,const double* y,int m,const double* h,const double* g,const double* chain,const double* scale,double mu,double* b,int retry){
  int n=l.n_free;
  if(method==6&&retry==0){for(int j=0;j<n;++j)b[j]+=.5*previous[j]*scale[j];}
  if(method==1){double pp[8]={},pm[8]={};map(l,p,b,scale,pp,.1);map(l,p,b,scale,pm,-.1);
   auto rp=residuals(model,l,pp,v,y,m),rm=residuals(model,l,pm,v,y,m);Vec J;auto r=residuals(model,l,p,v,y,m,&J);calls+=3;++jacobians;
   double a[64]={},rhs[8]={};for(int j=0;j<n;++j){bool aj=active(l,p,g,j);
    for(int k=0;k<n;++k)a[j*8+k]=aj||active(l,p,g,k)?(j==k?1:0):h[j*8+k]*chain[j]/scale[j]*chain[k]/scale[k]+(j==k?mu:0);
    if(!aj)for(int i=0;i<m;++i)rhs[j]-=.5*J[i*n+j]*chain[j]/scale[j]*(rp[i]-2*r[i]+rm[i])/.01;}
   if(solve(a,rhs,n)&&norm2(rhs,n)<=.140625*norm2(b,n))for(int j=0;j<n;++j)b[j]+=rhs[j];
  }
  if(method==8||method==9||method==14){Vec J;auto r=residuals(model,l,p,v,y,m,&J);++calls;++jacobians;Vec a((m+n)*n),rhs(m+n);
   for(int i=0;i<m;++i){rhs[i]=-r[i];for(int j=0;j<n;++j)a[i*n+j]=active(l,p,g,j)?0:J[i*n+j]*chain[j]/scale[j];}
   for(int j=0;j<n;++j)a[(m+j)*n+j]=method==14?sqrt(mu):1e-9;
   double gn[8]={};if(!qr(a,rhs,m+n,n,gn))return;
   if(method==14){std::copy(gn,gn+n,b);return;}
   double sd[8],gg=0,gHg=0,Hs[64];for(int j=0;j<n;++j){sd[j]=active(l,p,g,j)?0:-g[j]*chain[j]/scale[j];gg+=sd[j]*sd[j];}
   for(int j=0;j<n;++j)for(int k=0;k<n;++k){Hs[j*8+k]=h[j*8+k]*chain[j]/scale[j]*chain[k]/scale[k];gHg+=sd[j]*Hs[j*8+k]*sd[k];}
   double alpha=gg/std::max(gHg,1e-300);for(int j=0;j<n;++j)sd[j]*=alpha;
   double ns=sqrt(norm2(sd,n)),ng=sqrt(norm2(gn,n));if(ng<=radius)std::copy(gn,gn+n,b);
   else if(ns>=radius){for(int j=0;j<n;++j)b[j]=sd[j]*radius/std::max(ns,1e-300);}
   else{double aa=0,bb=0,cc=ns*ns-radius*radius;for(int j=0;j<n;++j){double d=gn[j]-sd[j];aa+=d*d;bb+=2*sd[j]*d;}double t=(-bb+sqrt(std::max(0.,bb*bb-4*aa*cc)))/(2*aa);for(int j=0;j<n;++j)b[j]=sd[j]+t*(gn[j]-sd[j]);}
   if(method==9){ // Minimize the quadratic in the Cauchy/GN plane and trust ball.
    double e1[8],e2[8],proj=0;for(int j=0;j<n;++j){e1[j]=sd[j]/std::max(ns,1e-300);proj+=gn[j]*e1[j];}for(int j=0;j<n;++j)e2[j]=gn[j]-proj*e1[j];double ne=sqrt(norm2(e2,n));
    if(ne>1e-14){for(int j=0;j<n;++j)e2[j]/=ne;double H11=0,H12=0,H22=0,g1=0,g2=0;
     for(int j=0;j<n;++j){double gj=g[j]*chain[j]/scale[j];g1+=gj*e1[j];g2+=gj*e2[j];for(int k=0;k<n;++k){H11+=e1[j]*Hs[j*8+k]*e1[k];H12+=e1[j]*Hs[j*8+k]*e2[k];H22+=e2[j]*Hs[j*8+k]*e2[k];}}
     auto projected=[&](double lambda,double& x,double& y){double a=H11+lambda,d=H22+lambda,det=a*d-H12*H12;if(!(det>1e-30))return false;x=(-d*g1+H12*g2)/det;y=(H12*g1-a*g2)/det;return true;};
     double x=0,y=0;if(!projected(0,x,y)||std::hypot(x,y)>radius){double left=0,right=1;while((!projected(right,x,y)||std::hypot(x,y)>radius)&&right<1e100)right*=2;for(int k=0;k<64;++k){double mid=(left+right)*.5;if(!projected(mid,x,y)||std::hypot(x,y)>radius)left=mid;else right=mid;}projected(right,x,y);}
     for(int j=0;j<n;++j)b[j]=x*e1[j]+y*e2[j];}}
  }
 }
 void line(GpuModelType model,const GpuParamLayout& l,const double* p,double* candidate,const double* v,const double* y,int m,double old,double& chi,double* h,double* g){
  if(chi<old)return;double raw[8];std::copy(candidate,candidate+8,raw);
  for(double f:{.5,.25,.125,.0625}){for(int j=0;j<l.n_free;++j)candidate[j]=p[j]+f*(raw[j]-p[j]);chi=eval(model,l,candidate,v,y,m,h,g);if(chi<old)return;}
 }
 void success(const GpuParamLayout& l,const double* p,const double* candidate,const double* chain,const double* scale,const double* b,const double* h,const double* g,double old,double chi,double& mu){
  double predicted=0;for(int j=0;j<l.n_free;++j){double d=candidate[j]-p[j];previous[j]=b[j]/scale[j];predicted-=2*g[j]*d;for(int k=0;k<l.n_free;++k)predicted-=d*h[j*8+k]*(candidate[k]-p[k]);}
  double rho=(old-chi)/std::max(predicted,1e-300);
  if(method==2){mu*=std::max(1./3,1-std::pow(2*rho-1,3));nu=2;}
  else if(method==3)mu/=3;else if(method==4)mu/=5;else mu/=10;
  mu=std::max(mu,1e-15);if(method==8||method==9){if(rho>.75)radius=std::min(2*radius,1e8);else if(rho<.25)radius*=.25;}
  ++updates;if(method==5){cachedJ=pendingJ;cachedR=pendingR;cachedP=pendingP;}
 }
 void failure(double& mu){if(method==2){mu*=nu;nu=std::min(2*nu,1e12);}else mu*=method==3?10:2;if(method==8||method==9)radius*=.25;}
};
#include "experiment.hpp"
struct Output {Result fit;double ms;int calls,jacobians,trials,rejected,failed;};
static_assert(sizeof(Result)==104);
extern "C" __declspec(dllexport) int batch(int model,int n,int m,int samples,int objectiveType,const double* nominal,const double* lower,const double* upper,double T,const double* v,const double* ys,const double* sigmas,const double* starts,int method,int threads,int limit,Output* output){
 try{if(n<1||n>7||m<=n||samples<1||threads<1||threads>24||method<0||method>15||limit<1)return 1;
  GpuParamLayout layout;layout.n_total=7;layout.n_free=n;layout.T=T;layout.dof=m-n;layout.objective=objectiveType?JfmObjective::SignedSigma:JfmObjective::LogLegacy;
  for(int j=0;j<7;++j)layout.fixed_values[j]=nominal[j];for(int j=0;j<n;++j){if(!(lower[j]<upper[j]))return 2;layout.free_to_total[j]=j;layout.min_bounds[j]=lower[j];layout.max_bounds[j]=upper[j];}
  std::atomic<int> next{0};std::vector<std::thread> workers;
  for(int w=0;w<std::min(threads,samples);++w)workers.emplace_back([&]{for(int id;(id=next.fetch_add(1))<samples;){auto l=layout;l.point_sigma=sigmas+size_t(id)*m;Context ctx(method);ctx.original=l;
   double p[8]={};std::copy(starts+size_t(id)*8,starts+size_t(id)*8+8,p);
   if(method==13){if(!objectiveType){output[id].fit.status=2;continue;}l.n_free=0;for(int j=0;j<n;++j)if(j!=3&&j!=5&&j!=6){int k=l.n_free++;l.free_to_total[k]=j;l.min_bounds[k]=lower[j];l.max_bounds[k]=upper[j];p[k]=starts[size_t(id)*8+j];}}
   const double* y=ys+size_t(id)*m;auto begin=std::chrono::steady_clock::now();auto r=method==15?fit_variant(GpuModelType(model),l,p,v,y,m,limit):experiment(GpuModelType(model),l,p,v,y,m,limit,ctx);
   if(method==13){ctx.project(GpuModelType(model),l,r.p,v,y,m);double fullp[8];full(l,r.p,fullp);std::copy(fullp,fullp+7,r.p);}
   if(method==5){double h[64],g[8];r.chi=lm::objective(GpuModelType(model),ctx.original,r.p,v,y,m,h,g,true,true);r.gradient=gradient(ctx.original,r.p,r.chi,h,g);++ctx.calls;++ctx.jacobians;
    if(r.gradient>gtol&&r.iterations<limit){Context exact(0);auto polished=experiment(GpuModelType(model),ctx.original,r.p,v,y,m,limit-r.iterations,exact);polished.iterations+=r.iterations;r=polished;ctx.calls+=exact.calls;ctx.jacobians+=exact.jacobians;ctx.trials+=exact.trials;ctx.rejected+=exact.rejected;}
    if(r.status==1&&r.gradient>gtol)r.status=3;}
   output[id]={r,std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-begin).count(),ctx.calls,ctx.jacobians,ctx.trials,ctx.rejected,ctx.failed};
  }});for(auto& worker:workers)worker.join();return 0;
 }catch(...){return 3;}
}
extern "C" __declspec(dllexport) int evaluate(int model,int n,int m,const double* p,double T,const double* v,double* values,double* jac){
 if(n<1||n>7||m<1||!(T>0))return 1;for(int i=0;i<m;++i){double j[8];values[i]=current(GpuModelType(model),v[i],p,T,j,true);for(int k=0;k<n;++k)jac[i*n+k]=j[k];}return 0;
}
