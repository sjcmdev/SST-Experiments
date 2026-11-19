#define gpuRunMonteCarlo originalGpuRunMonteCarlo
#include "gpu/gpu_backend.cu"
#undef gpuRunMonteCarlo
#include "case_bridge.hpp"
#include <iostream>
#include <fstream>
#include <filesystem>
#include <stdexcept>
#include <numeric>
#include <cstring>
#include "build/variants.cuh"
void ck(cudaError_t e){if(e!=cudaSuccess)throw std::runtime_error(cudaGetErrorString(e));}
template<class T>struct Device{
 T* p=nullptr;Device(size_t n){ck(cudaMalloc(&p,n*sizeof(T)));}~Device(){cudaFree(p);}
 void upload(const std::vector<T>& v){ck(cudaMemcpy(p,v.data(),v.size()*sizeof(T),cudaMemcpyHostToDevice));}
};
std::vector<GpuMcResult> run(int variant,const GpuMonteCarloRequest& q,int n,double& ms){
 const int count=int(q.voltages.size());std::vector<double> amplitude(count),sigma(count);
 const double factor=std::clamp(q.noise_pct,0.,100.)/100.;
 for(int i=0;i<count;++i){amplitude[i]=q.true_current[i]*factor;sigma[i]=std::max(std::abs(amplitude[i]),1e-30);}
 Device<double> dv(count),dc(count),da(count),ds(count),dm(size_t(n)*count);Device<GpuMcResult> dr(n);
 std::vector<GpuMcResult> out(n);const auto begin=std::chrono::steady_clock::now();
 dv.upload(q.voltages);dc.upload(q.true_current);da.upload(amplitude);ds.upload(sigma);
 addPercentNoiseMcKernel<<<(n*count+255)/256,256>>>(dc.p,da.p,dm.p,q.noise_seed,count,n);
 if(variant==0)simplexFullKernel<<<n,32>>>(q.model_type,q.layout,q.nm_config,dv.p,dm.p,dc.p,ds.p,count,q.noise_seed,q.start_perturbation_pct,q.noise_pct/100.,dr.p);
 if(variant==1)threadKernel<<<(n+127)/128,128>>>(q.model_type,q.layout,q.nm_config,dv.p,dm.p,dc.p,ds.p,count,q.noise_seed,q.start_perturbation_pct,q.noise_pct/100.,dr.p,n);
 if(variant==2)warp64::simplexFullKernel<<<n,32>>>(q.model_type,q.layout,q.nm_config,dv.p,dm.p,dc.p,ds.p,count,q.noise_seed,q.start_perturbation_pct,q.noise_pct/100.,dr.p);
 ck(cudaGetLastError());ck(cudaDeviceSynchronize());ck(cudaMemcpy(out.data(),dr.p,n*sizeof(GpuMcResult),cudaMemcpyDeviceToHost));
 ms=std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-begin).count();return out;
}
__global__ void compareCurrents(GpuModelType model,GpuParamLayout layout,const double* v,int count,const GpuMcResult* a,const GpuMcResult* b,double* error,int n){
 int s=blockIdx.x*blockDim.x+threadIdx.x;if(s>=n)return;
 double pa[8]={},pb[8]={};buildFullParams_d(layout,a[s].best_free_params,pa);buildFullParams_d(layout,b[s].best_free_params,pb);double e=0;
 for(int i=0;i<count;++i){double x=evaluateJFMCurrent_d(model,v[i],pa,layout.T),y=evaluateJFMCurrent_d(model,v[i],pb,layout.T);if(!isfinite(x)||!isfinite(y)){e=INFINITY;break;}e=fmax(e,fabs(x-y)/fmax(fabs(y),1e-300));}error[s]=e;
}
double currentDiff(const GpuMonteCarloRequest& q,const std::vector<GpuMcResult>& a,const std::vector<GpuMcResult>& b){
 int n=int(a.size());Device<GpuMcResult> da(n),db(n);Device<double> dv(q.voltages.size()),de(n);da.upload(a);db.upload(b);dv.upload(q.voltages);
 compareCurrents<<<(n+127)/128,128>>>(q.model_type,q.layout,dv.p,int(q.voltages.size()),da.p,db.p,de.p,n);ck(cudaDeviceSynchronize());std::vector<double> e(n);ck(cudaMemcpy(e.data(),de.p,n*sizeof(double),cudaMemcpyDeviceToHost));return *std::max_element(e.begin(),e.end());
}
int oracleProbe(){int model,count;double t;std::cout<<std::setprecision(17);while(std::cin>>model>>count>>t){if(model<0||model>9||count<1||count>1000000)throw std::runtime_error("probe input");std::vector<double> p(7),v(count),out(count);for(auto& x:p)if(!(std::cin>>x))throw std::runtime_error("probe params");for(auto& x:v)if(!(std::cin>>x))throw std::runtime_error("probe voltages");Device<double> dp(7),dv(count),di(count);dp.upload(p);dv.upload(v);evaluateCurrentKernel<<<(count+127)/128,128>>>(GpuModelType(model),dv.p,dp.p,t,di.p,count);ck(cudaDeviceSynchronize());ck(cudaMemcpy(out.data(),di.p,count*sizeof(double),cudaMemcpyDeviceToHost));for(double x:out)std::cout<<x<<'\n';}return 0;}
int main(int argc,char** argv)try{
 if(argc>1&&std::string(argv[1])=="--oracle")return oracleProbe();
 bool check=argc>1&&std::string(argv[1])=="--check";std::string directory=argc>2?argv[2]:"cases";
 std::cout<<std::unitbuf<<std::setprecision(17);
 cudaDeviceProp prop{};ck(cudaGetDeviceProperties(&prop,0));std::cout<<"GPU,"<<prop.name<<"\n";
 std::cout<<"ROW,case,variant,samples,wall_ms,fits_per_s,converged_fraction,mean_iterations,max_relative_param_diff,max_relative_current_diff,iteration_mismatches,status_mismatches,bitwise_param_equal\n";
 for(auto entry:std::filesystem::directory_iterator(directory)){
  if(entry.path().extension()!=".json"||entry.path().string().find(".resolved.")!=std::string::npos||entry.path().string().find(".robustness.")!=std::string::npos)continue;
  const auto id=entry.path().stem().string();auto q=loadCase(entry.path().string());
  if(q.layout.n_free<1||q.layout.n_total!=7||q.voltages.size()!=q.true_current.size()||q.nm_config.reduced_chi2_tol!=-1)throw std::runtime_error("request invariant");
  for(double x:q.true_current)if(!(x>0)||!std::isfinite(x))throw std::runtime_error("invalid clean current: "+id);
  double ms;run(0,q,1,ms);
  if(check){auto reference=q;reference.n_samples=16;auto expected=originalGpuRunMonteCarlo(reference);auto got=run(0,q,16,ms);if(!expected.success||expected.results.size()!=got.size())throw std::runtime_error("JFM MC failed");for(size_t s=0;s<got.size();++s){for(int p=0;p<q.layout.n_free;++p)if(got[s].best_free_params[p]!=expected.results[s].best_free_params[p])throw std::runtime_error("JFM MC params mismatch");if(got[s].iterations!=expected.results[s].iterations||got[s].converged!=expected.results[s].converged)throw std::runtime_error("JFM MC status mismatch");}std::cout<<"JFM_REQUEST_PARITY,"<<id<<",PASS\n";}
  for(int n:check?std::vector<int>{100}:std::vector<int>{1000,5000,20000}){
   auto base=run(0,q,n,ms);
   for(int k=0;k<3;++k){std::vector<double> times;std::vector<GpuMcResult> r;
    for(int repeat=0;repeat<(check?1:3);++repeat){r=run(k,q,n,ms);times.push_back(ms);}std::sort(times.begin(),times.end());ms=times[times.size()/2];
    double delta=0,conv=0,it=0;int iterMismatch=0,statusMismatch=0,bitwise=0;
    for(int s=0;s<n;++s){conv+=r[s].converged;it+=r[s].iterations;iterMismatch+=r[s].iterations!=base[s].iterations;statusMismatch+=r[s].converged!=base[s].converged;bool equal=true;
     for(int j=0;j<q.layout.n_free;++j){double x=r[s].best_free_params[j],y=base[s].best_free_params[j];if(!std::isfinite(x)||!std::isfinite(y))throw std::runtime_error("nonfinite params");delta=std::max(delta,std::abs(x-y)/std::max(std::abs(y),1e-300));equal&=std::memcmp(&x,&y,sizeof(x))==0;}bitwise+=equal;}
    double cd=currentDiff(q,r,base);const char* name=k==0?"G0":k==1?"A":"B";
    std::cout<<"ROW,"<<id<<","<<name<<","<<n<<","<<ms<<","<<n*1000/ms<<","<<conv/n<<","<<it/n<<","<<delta<<","<<cd<<","<<iterMismatch<<","<<statusMismatch<<","<<bitwise<<"\n";
    for(int j=0;j<q.layout.n_free;++j){double mean=0,var=0;for(auto& x:r)mean+=x.best_free_params[j]/n;for(auto& x:r){double d=x.best_free_params[j]-mean;var+=d*d/n;}std::cout<<"STAT,"<<id<<","<<name<<","<<n<<","<<q.layout.free_to_total[j]<<","<<mean<<","<<std::sqrt(var)<<"\n";}
    if(k<2&&(delta>1e-12||cd!=0||iterMismatch||statusMismatch))throw std::runtime_error("G0/A parity failed");
   }
  }
 }
 if(check)std::cout<<"SELF_CHECK_PASS\n";return 0;
}catch(const std::exception& e){std::cerr<<"BENCH_ERROR,"<<e.what()<<"\n";return 1;}
