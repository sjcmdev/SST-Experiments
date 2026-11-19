#include <cuda_runtime.h>
#include "solver.cuh"
// CUDA 12.6/MSVC 19.44 cannot parse nlohmann's bool-pack fold expressions.
#define JSON_HAS_CPP_14
#include <nlohmann/json.hpp>
#include <algorithm>
#include <chrono>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <iomanip>
#include <stdexcept>
#include <vector>
using nlohmann::json;
using namespace lm;
using GpuSimplexTraceResult=GpuSimplexStepResult;
__device__ uint64_t splitmix64(uint64_t x){return mix(x);}
__device__ double unitFromBits(uint64_t x){return unit(x);}
#include "build/nm.cuh"
struct Case {
 std::string id; GpuModelType model; GpuParamLayout l; GpuNmConfig cfg;
 std::vector<double> v,ideal; uint64_t seed;double noise,pct;
};
void ck(cudaError_t e){if(e!=cudaSuccess)throw std::runtime_error(cudaGetErrorString(e));}
template<class T>struct Device {
 T* p;Device(size_t n){ck(cudaMalloc(&p,n*sizeof(T)));}~Device(){cudaFree(p);}
 void upload(const std::vector<T>& v){ck(cudaMemcpy(p,v.data(),v.size()*sizeof(T),cudaMemcpyHostToDevice));}
 std::vector<T> read(size_t n){std::vector<T> out(n);ck(cudaMemcpy(out.data(),p,n*sizeof(T),cudaMemcpyDeviceToHost));return out;}
};
Case load(const std::filesystem::path& path) {
 json j;std::ifstream(path)>>j;auto r=j.at("request");Case c;c.id=path.filename().string();c.id=c.id.substr(0,c.id.find('.'));
 c.model=GpuModelType(r.at("model").get<int>());c.v=r.at("voltages_V").get<std::vector<double>>();c.ideal=r.at("ideal_current_A").get<std::vector<double>>();
 c.l.n_total=r.at("n_total");c.l.n_free=r.at("n_free");c.l.T=r.at("T_K");c.l.dof=r.at("dof");
 if(c.l.n_total!=7||c.l.n_free<1||c.l.n_free>7||!(c.l.T>0)||!std::isfinite(c.l.T))throw std::runtime_error("invalid layout shape/temperature");
 for(int j=0;j<c.l.n_total;++j)c.l.fixed_values[j]=r.at("fixed_values")[j];
 for(int j=0;j<c.l.n_free;++j){c.l.free_to_total[j]=r.at("free_to_total")[j];c.l.min_bounds[j]=r.at("min_bounds")[j];c.l.max_bounds[j]=r.at("max_bounds")[j];}
 c.cfg.max_iter=r.at("max_iter");c.cfg.reduced_chi2_tol=-1;
 auto s=j.at("settings");c.seed=s.at("mc_seed").get<uint64_t>();c.noise=s.at("mc_noise_percent").get<double>()/100;c.pct=s.at("mc_start_perturbation_percent");
 if(c.l.n_total!=7||c.l.n_free<1||c.l.n_free>7||c.v.empty()||c.v.size()!=c.ideal.size())throw std::runtime_error("invalid request shape");
 if(c.model!=GpuModelType::SDRsRsh&&c.model!=GpuModelType::SDRsRshAlphaRsh2&&c.model!=GpuModelType::SDRsRshAlphaRsh2Iph)throw std::runtime_error("unsupported model");
 for(int j=0;j<c.l.n_free;++j)if(c.l.free_to_total[j]<0||c.l.free_to_total[j]>=7||!(c.l.min_bounds[j]<c.l.max_bounds[j]))throw std::runtime_error("invalid layout/bounds");
 for(int j=0;j<c.l.n_free;++j)for(int k=0;k<j;++k)if(c.l.free_to_total[j]==c.l.free_to_total[k])throw std::runtime_error("duplicate free parameter");
 for(double V:c.v)if(!std::isfinite(V))throw std::runtime_error("nonfinite voltage");
 if(!(c.noise>0&&c.noise<=1&&c.pct>=0&&c.pct<=100)||c.cfg.max_iter<1||c.cfg.max_iter>10000)throw std::runtime_error("invalid noise/start/iteration settings");
 for(double I:c.ideal)if(!(I>0&&std::isfinite(I)))throw std::runtime_error("invalid ideal current");
 return c;
}
__global__ void noiseKernel(const double* ideal,double* y,int m,int n,uint64_t seed,double noise) {
 int k=blockIdx.x*blockDim.x+threadIdx.x;if(k>=n*m)return;int s=k/m,i=k%m;
 y[k]=ideal[i]+normal(seed+uint64_t(s)*0xD1B54A32D192ED03ULL,i)*(ideal[i]*noise);
}
__global__ void lmKernel(GpuModelType model,GpuParamLayout l,const double* v,const double* y,int m,int n,uint64_t seed,double pct,Result* out) {
 int s=blockIdx.x*blockDim.x+threadIdx.x;if(s>=n)return;double p[8];start(l,seed,s,pct,p);out[s]=fit(model,l,p,v,y+size_t(s)*m,m);
}
__global__ void currentKernel(GpuModelType model,const double* v,const double* p,double T,double* out,int n,double* jacobian,bool shared=false) {
 int i=blockIdx.x*blockDim.x+threadIdx.x;if(i<n)out[i]=current(model,v[i],p,T,jacobian?jacobian+7*i:nullptr,shared);
}
struct Run {std::vector<Result> results;std::vector<double> y;double ms;};
Run run(const Case& c,int n,int method,int real_limit=10000) {
 int m=int(c.v.size());Device<double> dv(m),di(m),dy(size_t(n)*m);Device<Result> dr(n);
 std::vector<Result> init(n);dr.upload(init);
 auto begin=std::chrono::steady_clock::now();dv.upload(c.v);di.upload(c.ideal);
 noiseKernel<<<(n*m+255)/256,256>>>(di.p,dy.p,m,n,c.seed,c.noise);
 if(method==2)lmKernel<<<(n+127)/128,128>>>(c.model,c.l,dv.p,dy.p,m,n,c.seed,c.pct,dr.p);
 else {auto cfg=c.cfg;if(method==1)cfg.max_iter=real_limit;
  nmKernel<<<(n+127)/128,128>>>(c.model,c.l,cfg,dv.p,dy.p,di.p,nullptr,m,c.seed,c.pct,c.noise,dr.p,n,method==1);
 }
 ck(cudaGetLastError());ck(cudaDeviceSynchronize());Run out;out.results=dr.read(n);
 out.ms=std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-begin).count();
 out.y=dy.read(size_t(n)*m);return out;
}
const char* names[]={"I0_A","A","Rs_ohm","Rsh_ohm","alpha","Rsh2_V_pow_alpha_per_A","Iph_A"};
void currentCheck(const Case& c,json& report) {
 Device<double> dv(c.v.size()),dp(7),dout(c.v.size());dv.upload(c.v);dp.upload(std::vector<double>(c.l.fixed_values,c.l.fixed_values+7));
 currentKernel<<<(int(c.v.size())+127)/128,128>>>(c.model,dv.p,dp.p,c.l.T,dout.p,int(c.v.size()),nullptr);ck(cudaDeviceSynchronize());auto gpu=dout.read(c.v.size());
 double delta=0;for(size_t i=0;i<c.v.size();++i){double I=current(c.model,c.v[i],c.l.fixed_values,c.l.T);if(!std::isfinite(I)||!std::isfinite(gpu[i]))throw std::runtime_error("nonfinite current");delta=std::max(delta,std::abs(I-gpu[i])/std::abs(I));}
 report[c.id]=delta;if(delta>1e-12)throw std::runtime_error("current CPU/GPU mismatch");
}
void writeResults(const Case& c,int n,int method,const Run& r,const std::string& prefix,json& summary,bool check) {
 static const char* methods[]={"NM_max","NM_convergence","LM"};
 std::string name=methods[method];std::ofstream csv(prefix+"/"+c.id+"_"+std::to_string(n)+"_"+name+".csv");csv<<std::setprecision(17);
 csv<<"sample,status,iterations,chi2,clean_statistic,relative_change,gradient_norm,relative_step,cpu_relative_parameter_error";
 for(int j=0;j<c.l.n_free;++j)csv<<','<<names[c.l.free_to_total[j]];csv<<'\n';
 double parity=0;int failedParity=0;double cpuMs=0,chiParity=0,byParam[8]={};int statusMismatch=0;
 for(int s=0;s<n;++s) {
  auto& x=r.results[s];double error=0,clean=0,p[8];full(c.l,x.p,p);
  for(size_t i=0;i<c.v.size();++i){double z=(log(current(c.model,c.v[i],p,c.l.T))-log(c.ideal[i]))/c.noise;clean+=z*z;}
  if(method==2) {
   double initial[8];start(c.l,c.seed,s,c.pct,initial);auto begin=std::chrono::steady_clock::now();
   auto cpu=fit(c.model,c.l,initial,c.v.data(),r.y.data()+size_t(s)*c.v.size(),int(c.v.size()));
   cpuMs+=std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-begin).count();
   for(int j=0;j<c.l.n_free;++j){double e=std::abs(cpu.p[j]-x.p[j])/std::max(std::abs(cpu.p[j]),1e-300);byParam[j]=std::max(byParam[j],e);error=std::max(error,e);}
   if(!std::isfinite(cpu.chi)||!std::isfinite(x.chi))error=lm::inf;
   for(int j=0;j<c.l.n_free;++j)if(!std::isfinite(cpu.p[j])||!std::isfinite(x.p[j]))error=lm::inf;
   chiParity=std::max(chiParity,std::abs(cpu.chi-x.chi)/std::max(std::abs(cpu.chi),1e-300));statusMismatch+=cpu.status!=x.status;
   parity=std::max(parity,error);failedParity+=error>1e-10;
  }
  csv<<s<<','<<x.status<<','<<x.iterations<<','<<x.chi<<','<<clean<<','<<x.relative_change<<','<<x.gradient<<','<<x.step<<',';
  if(method==2)csv<<error;
  for(int j=0;j<c.l.n_free;++j)csv<<','<<x.p[j];csv<<'\n';
 }
 json columns;for(int j=0;j<c.l.n_free;++j)columns[names[c.l.free_to_total[j]]]=byParam[j];
 summary.push_back({{"case",c.id},{"samples",n},{"method",name},{"wall_ms",r.ms},{"cpu_parity_checked",method==2?n:0},{"cpu_parity_failures",failedParity},{"cpu_max_relative_parameter_error",parity},{"cpu_reference_ms",cpuMs},{"cpu_max_relative_chi2_error",chiParity},{"cpu_status_mismatches",statusMismatch},{"cpu_parameter_errors",columns}});
 std::cout<<c.id<<' '<<n<<' '<<name<<" ms="<<r.ms<<" CPU/GPU="<<parity<<std::endl;
}
#include "gpu3b.cuh"
int main(int argc,char** argv)try {
 if(argc>1&&std::string(argv[1])=="--gpu3b")return gpu3b_main(argc,argv);
 if(argc==4&&std::string(argv[1])=="--probe") {
  json input;std::ifstream(argv[2])>>input;json output=json::array();
  for(const auto& row:input) {
   auto p=row.at("parameters").get<std::vector<double>>();auto v=row.at("voltages_V").get<std::vector<double>>();
   if(p.size()!=7||v.empty())throw std::runtime_error("invalid probe shape");
   auto model=GpuModelType(row.at("model").get<int>());double T=row.at("T_K");
   if(model!=GpuModelType::SDRsRsh&&model!=GpuModelType::SDRsRshAlphaRsh2&&model!=GpuModelType::SDRsRshAlphaRsh2Iph)throw std::runtime_error("unsupported probe model");
   for(double x:p)if(!std::isfinite(x))throw std::runtime_error("nonfinite probe parameter");
   for(double V:v)if(!std::isfinite(V))throw std::runtime_error("nonfinite probe voltage");
   Device<double> dp(7),dv(v.size()),di(v.size()),dj(v.size()*7);dp.upload(p);dv.upload(v);
   bool shared=row.value("shared_math",false);
   currentKernel<<<(int(v.size())+127)/128,128>>>(model,dv.p,dp.p,T,di.p,int(v.size()),dj.p,shared);ck(cudaDeviceSynchronize());
   json cpu=json::array(),derivatives=json::array();for(double V:v){double jac[8];cpu.push_back(current(model,V,p.data(),T,jac,shared));derivatives.push_back(std::vector<double>(jac,jac+7));}
   output.push_back({{"id",row.at("id")},{"cpu_current_A",cpu},{"cpu_jacobian",derivatives},{"gpu_current_A",di.read(v.size())},{"gpu_jacobian_flat",dj.read(v.size()*7)}});
  }
  std::ofstream(argv[3])<<output.dump(2);return 0;
 }
 bool check=argc>1&&std::string(argv[1])=="--check";
 if(argc<4)throw std::runtime_error("usage: lm_bench --check|--timing cases output [case_filter] [samples]");
 if(!check&&std::string(argv[1])!="--timing")throw std::runtime_error("unknown mode");
 std::string prefix=argv[3];std::filesystem::create_directories(prefix);cudaDeviceProp prop{};ck(cudaGetDeviceProperties(&prop,0));
 if(check) {
  GpuParamLayout l;l.n_total=7;l.n_free=1;l.free_to_total[0]=3;l.min_bounds[0]=500;l.max_bounds[0]=10000;
  double fixed[7]={1e-20,1.5,0,1000,2,1e15,0};for(int j=0;j<7;++j)l.fixed_values[j]=fixed[j];
  double v[3]={.1,.2,.3},y[3],initial[1]={2000};for(int j=0;j<3;++j)y[j]=current(GpuModelType::SDRsRsh,v[j],fixed,300);
  auto r=fit(GpuModelType::SDRsRsh,l,initial,v,y,3);
  if(r.status!=1||fabs(r.p[0]/1000-1)>1e-7)throw std::runtime_error("scalar LM recovery failed");
  fixed[3]=100;for(int j=0;j<3;++j)y[j]=current(GpuModelType::SDRsRsh,v[j],fixed,300);
  r=fit(GpuModelType::SDRsRsh,l,initial,v,y,3);
  if(r.status!=1||r.p[0]!=500||r.gradient!=0)throw std::runtime_error("projected bound convergence failed");
  for(int flags:{1,4,8,9,32,41,64,73,105,128,137,169,393,425}) {
   fixed[3]=1000;for(int j=0;j<3;++j)y[j]=current(GpuModelType::SDRsRsh,v[j],fixed,300);
   r=flags&STAGED?staged_fit(GpuModelType::SDRsRsh,l,initial,v,y,3,flags):fit_variant(GpuModelType::SDRsRsh,l,initial,v,y,3,flags);
   if(r.status!=1||fabs(r.p[0]/1000-1)>1e-7)throw std::runtime_error("variant scalar recovery failed");
   fixed[3]=100;for(int j=0;j<3;++j)y[j]=current(GpuModelType::SDRsRsh,v[j],fixed,300);
   r=flags&STAGED?staged_fit(GpuModelType::SDRsRsh,l,initial,v,y,3,flags):fit_variant(GpuModelType::SDRsRsh,l,initial,v,y,3,flags);
   if(r.status!=1||r.p[0]!=500||r.gradient!=0)throw std::runtime_error("variant KKT bound check failed");
  }
 }
 std::vector<Case> cases;for(auto& entry:std::filesystem::directory_iterator(argv[2]))if(entry.path().string().find(".resolved.json")!=std::string::npos)cases.push_back(load(entry.path()));
 std::sort(cases.begin(),cases.end(),[](const Case& a,const Case& b){return a.id<b.id;});
 json cur,summary=json::array();
 for(auto& c:cases)if(argc<=4||c.id.find(argv[4])!=std::string::npos)currentCheck(c,cur);
 for(auto& c:cases) {
  if(argc>4&&c.id.find(argv[4])==std::string::npos)continue;
  double p[8];for(int j=0;j<7;++j)p[j]=c.l.fixed_values[j];p[2]=0;
  for(double v:c.v){double actual=current(c.model,v,p,c.l.T);p[2]=1e-15;double tiny=current(c.model,v,p,c.l.T);p[2]=0;if(std::abs(actual-tiny)>1e-12*std::abs(actual))throw std::runtime_error("Rs zero limit failed");}
  auto warm=run(c,1,2);
  if(check) {
   double initial[8];start(c.l,c.seed,0,c.pct,initial);
   double first=objective(c.model,c.l,initial,c.v.data(),warm.y.data(),int(c.v.size()));
   if(!(warm.results[0].chi<=first))throw std::runtime_error("LM failed to decrease objective");
   auto bad=warm.y;bad[0]=0;
   auto invalid=fit(c.model,c.l,initial,c.v.data(),bad.data(),int(c.v.size()));
   if(invalid.status!=2)throw std::runtime_error("invalid current must be rejected");
   for(int j=0;j<c.l.n_free;++j)if(warm.results[0].p[j]<c.l.min_bounds[j]||warm.results[0].p[j]>c.l.max_bounds[j])throw std::runtime_error("LM bounds violated");
  }
  std::vector<int> counts=check?std::vector<int>{64}:std::vector<int>{1000,5000,20000};if(argc>5)counts={std::stoi(argv[5])};
  for(int n:counts)for(int method=0;method<3;++method) {
   if(n<1||n>20000)throw std::runtime_error("sample count must be in [1,20000]");
   Run r;std::vector<double> times;
   for(int rep=0;rep<(check?1:3);++rep){r=run(c,n,method,check?500:10000);times.push_back(r.ms);}
   std::sort(times.begin(),times.end());r.ms=times[times.size()/2];writeResults(c,n,method,r,prefix,summary,check);
  }
 }
 if(summary.empty())throw std::runtime_error("no matching cases");
 std::ofstream(prefix+"/summary.json")<<json({{"gpu",prop.name},{"current_cpu_gpu",cur},{"runs",summary}}).dump(2);
 std::cout<<"NUMERICAL_SELF_CHECK_PASS\n";return 0;
}catch(const std::exception& e){std::cerr<<"LM_ERROR,"<<e.what()<<'\n';return 1;}
