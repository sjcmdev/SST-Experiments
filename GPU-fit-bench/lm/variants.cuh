#pragma once
#include "solver.cuh"
namespace lm {
enum Variant { LOG=1, SANE=2, STAGED=4, DELAY=8, HYBRID=16, TIGHT=32, GEO=64, CONDUCTANCE=128, SHARED=256 };
HD inline bool conductance(int flags,int total) {return (flags&CONDUCTANCE)&&(total==3||total==5);}
HD inline bool logarithmic(int total) {return total==0||total==2||total==3||total==5;}
HD inline double logfloor(const GpuParamLayout& l,int j) {
 return l.min_bounds[j]>0?0:fmax(fabs(l.fixed_values[l.free_to_total[j]])*1e-12,1e-30);
}
HD inline Result fit_variant(GpuModelType model,const GpuParamLayout& l,const double* initial,const double* v,const double* y,int count,int flags,int limit=300) {
 if(!(flags&(LOG|DELAY|TIGHT|GEO|CONDUCTANCE|SHARED)))return fit(model,l,initial,v,y,count,limit);
 bool shared=flags&SHARED;
 Result out;for(int j=0;j<l.n_free;++j)out.p[j]=initial[j];
 double mu=1e-3,h[64],g[8],scale[8]={};int polish_steps=0;out.chi=objective(model,l,out.p,v,y,count,h,g,flags&TIGHT,shared);
 if(!isfinite(out.chi)){out.status=2;return out;}
 for(int it=0;it<limit;++it) {
  out.iterations=it+1;out.gradient=gradient(l,out.p,out.chi,h,g);
  double target=flags&TIGHT?1e-13:gtol;
  if(out.gradient<=gtol&&(out.relative_change<=ftol||out.step<=xtol)&&
     (!(flags&TIGHT)||out.gradient<=target||++polish_steps>=8)){out.status=1;break;}
  double chain[8];
  for(int j=0;j<l.n_free;++j) {
   chain[j]=(flags&LOG)&&logarithmic(l.free_to_total[j])?out.p[j]+logfloor(l,j):1;
   if(conductance(flags,l.free_to_total[j]))chain[j]=-out.p[j]*out.p[j];
   double norm=sqrt(fmax(h[j*8+j],1e-300))*fabs(chain[j]);
   // More scaling never shrinks a column's trust-region scale.
   scale[j]=(flags&(LOG|CONDUCTANCE))?fmax(scale[j],norm):norm;
  }
  bool accepted=false;
  for(int retry=0;retry<48;++retry) {
   double a[64]={},b[8],candidate[8];
   for(int j=0;j<l.n_free;++j) {
    bool aj=active(l,out.p,g,j);b[j]=aj?0:-g[j]*chain[j]/scale[j];
    for(int k=0;k<l.n_free;++k)a[j*8+k]=aj||active(l,out.p,g,k)?(j==k?1:0):h[j*8+k]*chain[j]/scale[j]*chain[k]/scale[k]+(j==k?mu:0);
   }
   if(!solve(a,b,l.n_free)){mu*=flags&DELAY?2:10;continue;}
   if(flags&GEO) {
    double plus[8],minus[8],pp[8],pm[8],pc[8],rhs[8]={};bool usable=true;
    for(int j=0;j<l.n_free;++j) {
     double delta=.1*b[j]/scale[j];
     bool logged=(flags&LOG)&&logarithmic(l.free_to_total[j]);
     bool inverse=conductance(flags,l.free_to_total[j]);if(inverse)logged=false;
     if(logged&&fabs(delta)>1)usable=false;
     plus[j]=logged?(out.p[j]+logfloor(l,j))*mexp(delta,shared)-logfloor(l,j):out.p[j]+delta;
     minus[j]=logged?(out.p[j]+logfloor(l,j))*mexp(-delta,shared)-logfloor(l,j):out.p[j]-delta;
     if(inverse){plus[j]=1/(1/out.p[j]+delta);minus[j]=1/(1/out.p[j]-delta);}
    }
    full(l,plus,pp);full(l,minus,pm);full(l,out.p,pc);
    if(usable)for(int i=0;i<count;++i) {
     double dj[8],I=current(model,v[i],pc,l.T,dj,shared),Ip=current(model,v[i],pp,l.T,nullptr,shared),Im=current(model,v[i],pm,l.T,nullptr,shared),ly=mlog(y[i],shared);
     if(!(I>0&&Ip>0&&Im>0)){usable=false;break;}
     double second=-(mlog(Ip/I,shared)+mlog(Im/I,shared))/ly/.01;
     for(int j=0;j<l.n_free;++j)rhs[j]+=.5*dj[l.free_to_total[j]]/I/ly*chain[j]/scale[j]*second;
    }
    if(usable) {
     for(int j=0;j<l.n_free;++j) {
      bool aj=active(l,out.p,g,j);if(aj)rhs[j]=0;
      for(int k=0;k<l.n_free;++k)a[j*8+k]=aj||active(l,out.p,g,k)?(j==k?1:0):h[j*8+k]*chain[j]/scale[j]*chain[k]/scale[k]+(j==k?mu:0);
     }
     if(solve(a,rhs,l.n_free)) {
      double velocity=0,acceleration=0;
      for(int j=0;j<l.n_free;++j){velocity+=b[j]*b[j];acceleration+=rhs[j]*rhs[j];}
      if(acceleration<=.140625*velocity)for(int j=0;j<l.n_free;++j)b[j]+=rhs[j];
     }
    }
   }
   double step=0;
   for(int j=0;j<l.n_free;++j) {
    double delta=b[j]/scale[j],p=out.p[j];
    if(conductance(flags,l.free_to_total[j])) {
     double q=1/p+delta;
     p=q<=1/l.max_bounds[j]?l.max_bounds[j]:q>=1/l.min_bounds[j]?l.min_bounds[j]:1/q;
    }
    else if((flags&LOG)&&logarithmic(l.free_to_total[j]))p=(p+logfloor(l,j))*mexp(fmin(fmax(delta,-4.),4.),shared)-logfloor(l,j);
    else p+=delta;
    candidate[j]=fmin(fmax(p,l.min_bounds[j]),l.max_bounds[j]);
    double norm=fmax(fabs(out.p[j]),fmax(fabs(l.fixed_values[l.free_to_total[j]]),1e-30));
    step=fmax(step,fabs(candidate[j]-out.p[j])/norm);
   }
   double ch[64],cg[8];
   double chi=objective(model,l,candidate,v,y,count,flags&TIGHT?ch:nullptr,flags&TIGHT?cg:nullptr,flags&TIGHT,shared);
   double candidate_gradient=flags&TIGHT?gradient(l,candidate,chi,ch,cg):inf;
   bool rounding_polish=(flags&TIGHT)&&chi<=out.chi*(1+2e-14)&&candidate_gradient<out.gradient;
   if(chi<out.chi||rounding_polish) {
    out.relative_change=fabs(out.chi-chi)/fmax(out.chi,1e-300);out.step=step;
    for(int j=0;j<l.n_free;++j)out.p[j]=candidate[j];
    out.chi=objective(model,l,out.p,v,y,count,h,g,flags&TIGHT,shared);mu=fmax(mu/(flags&DELAY?10:3),1e-15);accepted=true;break;
   }
   if(out.gradient<=target&&step<=xtol){out.step=step;out.relative_change=0;out.status=1;return out;}
   mu*=flags&DELAY?2:10;
  }
  if(!accepted){out.status=out.gradient<=gtol&&(out.relative_change<=ftol||out.step<=xtol)?1:3;break;}
 }
 out.gradient=gradient(l,out.p,out.chi,h,g);return out;
}
HD inline void sane_layout(GpuParamLayout& l) {
 for(int j=0;j<l.n_free;++j) {
  if(l.free_to_total[j]==3)l.max_bounds[j]=fmin(l.max_bounds[j],1e9);
  if(l.free_to_total[j]==6)l.min_bounds[j]=fmax(l.min_bounds[j],0.);
 }
}
HD inline Result staged_fit(GpuModelType model,const GpuParamLayout& l,const double* initial,const double* v,const double* y,int count,int flags) {
 double p[8],params[8];for(int j=0;j<l.n_free;++j)p[j]=initial[j];full(l,p,params);
 int iterations=0,low=0;while(low<count&&v[low]<=.3)++low;
 for(int stage=0;stage<2;++stage) {
  GpuParamLayout sub=l;sub.n_free=0;
  for(int k=0;k<l.n_total;++k)sub.fixed_values[k]=params[k];
  double startp[8];
  for(int j=0;j<l.n_free;++j) {
   int k=l.free_to_total[j];bool shunt=k==3||k==4||k==5;
   if((stage==0&&shunt)||(stage==1&&k<3)) {
    int q=sub.n_free++;sub.free_to_total[q]=k;sub.min_bounds[q]=l.min_bounds[j];sub.max_bounds[q]=l.max_bounds[j];startp[q]=params[k];
   }
  }
  if(sub.n_free && (stage!=0||low>=sub.n_free+1)) {
   auto r=fit_variant(model,sub,startp,v,y,stage==0?low:count,flags,100);
   iterations+=r.iterations;for(int j=0;j<sub.n_free;++j)params[sub.free_to_total[j]]=r.p[j];
  }
 }
 for(int j=0;j<l.n_free;++j)p[j]=params[l.free_to_total[j]];
 auto out=fit_variant(model,l,p,v,y,count,flags);out.iterations+=iterations;return out;
}
HD inline Result variant_fit(GpuModelType model,GpuParamLayout l,uint64_t seed,int sample,double pct,const double* v,const double* y,int count,int flags) {
 double initial[8];start(l,seed,sample,pct,initial);
 if(flags&SANE) {
  sane_layout(l);double p[8];full(l,initial,p);int nearest=0;
  for(int i=1;i<count;++i)if(fabs(v[i])<fabs(v[nearest]))nearest=i;
  for(int j=0;j<l.n_free;++j) {
   if(l.free_to_total[j]==6)initial[j]=-y[nearest];
   initial[j]=fmin(fmax(initial[j],l.min_bounds[j]),l.max_bounds[j]);
  }
 }
 return flags&STAGED?staged_fit(model,l,initial,v,y,count,flags):fit_variant(model,l,initial,v,y,count,flags);
}
}
