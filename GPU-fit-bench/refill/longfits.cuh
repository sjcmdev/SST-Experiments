#pragma once
#include "observed.cuh"
#include "policy.cuh"

namespace longfit {
template<class T> void binary(const std::filesystem::path& path,const std::vector<T>& rows) {
 std::ofstream out(path,std::ios::binary);out.write(reinterpret_cast<const char*>(rows.data()),rows.size()*sizeof(T));
 if(!out)throw std::runtime_error("write failed: "+path.string());
}
template<class T> std::vector<T> readBinary(const std::filesystem::path& path,size_t count) {
 if(std::filesystem::file_size(path)!=count*sizeof(T))throw std::runtime_error("invalid binary shape: "+path.string());
 std::vector<T> rows(count);std::ifstream in(path,std::ios::binary);in.read(reinterpret_cast<char*>(rows.data()),count*sizeof(T));
 if(!in)throw std::runtime_error("read failed: "+path.string());return rows;
}
// Every timestamp uses the device-wide nanosecond timer, never per-SM clock64.
__global__ void policyKernel(GpuModelType model,GpuParamLayout l,const double* v,const double* y,int m,int n,uint64_t seed,double pct,Result* out,int policy,const double* starts,int budget,unsigned long long* finished) {
 int id=blockIdx.x*blockDim.x+threadIdx.x;if(id>=n)return;
 double p[8];start(l,seed,id,policy==3?0:pct,p);
 if(starts)for(int j=0;j<l.n_free;++j)p[j]=starts[size_t(id)*8+j];
 out[id]=policy_fit(model,l,p,v,y+size_t(id)*m,m,policy==4?297:425,budget,policy);
 if(finished){unsigned long long now;asm volatile("mov.u64 %0, %%globaltimer;":"=l"(now));finished[id]=out[id].status==1?now:0;}
}
__global__ void previousKernel(GpuModelType model,GpuParamLayout l,const double* v,const double* y,int m,int n,uint64_t seed,double pct,Result* out) {
 int first=(blockIdx.x*blockDim.x+threadIdx.x)*8;if(first>=n)return;double p[8];start(l,seed,first,pct,p);
 // Fixed chains preserve sample IDs and make scheduling independent of the RNG.
 for(int id=first;id<n&&id<first+8;++id){auto r=fit_variant(model,l,p,v,y+size_t(id)*m,m,425);out[id]=r;
  if(r.status==1)for(int j=0;j<l.n_free;++j)p[j]=r.p[j];else if(id+1<n)start(l,seed,id+1,pct,p);
 }
}
Measurement policies(const Case& c,const std::vector<double>& y,int n,int policy,int budget=300,const std::vector<double>& starts={},std::vector<unsigned long long>* finished=nullptr) {
 auto begin=Clock::now();Measurement r;
 {
 Device<double> dv(c.v.size()),dy(y.size()),ds(starts.empty()?1:starts.size());Device<Result> out(n);Device<unsigned long long> dt(finished?n:1);
 dv.upload(c.v);dy.upload(y);if(!starts.empty())ds.upload(starts);
 Events ev;ev.start();
 if(policy==5)previousKernel<<<((n+7)/8+127)/128,128>>>(c.model,c.l,dv.p,dy.p,int(c.v.size()),n,c.seed,c.pct,out.p);
 else policyKernel<<<(n+127)/128,128>>>(c.model,c.l,dv.p,dy.p,int(c.v.size()),n,c.seed,c.pct,out.p,policy,starts.empty()?nullptr:ds.p,budget,finished?dt.p:nullptr);
 ck(cudaGetLastError());r.kernel_ms=ev.stop();r.results=out.read(n);if(finished)*finished=dt.read(n);
 }
 r.wall_ms=elapsed(begin);return r;
}
void diagnose(const Case& c,const std::vector<double>& y,int n,const std::filesystem::path& dest) {
 std::vector<Result> reference(n);std::vector<std::vector<Trace>> traces(n);std::vector<double> initial(size_t(n)*8);
 auto begin=Clock::now();
 parallelSamples(n,[&](int id){double* p=initial.data()+size_t(id)*8;start(c.l,c.seed,id,c.pct,p);traces[id].reserve(40);
  reference[id]=observed_fit(c.model,c.l,p,c.v.data(),y.data()+size_t(id)*c.v.size(),int(c.v.size()),425,300,&traces[id]);
 });
 double instrumented=elapsed(begin);std::vector<uint64_t> offsets{0};std::ofstream traceFile(dest/"trace.bin",std::ios::binary);
 for(const auto& rows:traces){traceFile.write(reinterpret_cast<const char*>(rows.data()),rows.size()*sizeof(Trace));offsets.push_back(offsets.back()+rows.size());}
 if(!traceFile)throw std::runtime_error("trace write failed");traceFile.close();
 binary(dest/"cpu.bin",reference);binary(dest/"initial.bin",initial);binary(dest/"trace-offsets.bin",offsets);
 std::ofstream meta(dest/"diagnostic.json");meta<<json({{"instrumented_host_ms",instrumented},{"trace_rows",offsets.back()},{"trace_bytes",sizeof(Trace)},{"flags",425},{"limit",300},{"seed",c.seed},{"samples",n},{"points",c.v.size()},{"noise_percent",100*c.noise},{"case",c.id}}).dump(2);
 if(!meta)throw std::runtime_error("diagnostic metadata write failed");
}
void checks(const Case& c,const std::filesystem::path& dest) {
 auto y=noisyData(c,129);diagnose(c,y,129,dest);auto ref=readBinary<Result>(dest/"cpu.bin",129);
 auto gpu=policies(c,y,129,0);auto original=execute(c,y,129,"baseline",300,129);
 for(int i=0;i<129;++i){double p[8];start(c.l,c.seed,i,c.pct,p);auto r=fit_variant(c.model,c.l,p,c.v.data(),y.data()+size_t(i)*c.v.size(),int(c.v.size()),425);
  if(!identical(ref[i],r)||!identical(gpu.results[i],r)||!identical(original.results[i],r))throw std::runtime_error("observed/policy/reference parity failure");
 }
 for(int policy:{1,2,3,4}){auto value=policies(c,y,129,policy);
  for(int id=0;id<129;++id){double p[8];start(c.l,c.seed,id,policy==3?0:c.pct,p);auto host=observed_fit(c.model,c.l,p,c.v.data(),y.data()+size_t(id)*c.v.size(),int(c.v.size()),policy==4?297:425,300,nullptr,policy);
   if(!identical(host,value.results[id]))throw std::runtime_error("policy host/device parity failure");
  }
 }
 auto previous=policies(c,y,129,5);
 for(int first=0;first<129;first+=8){double p[8];start(c.l,c.seed,first,c.pct,p);
  for(int id=first;id<129&&id<first+8;++id){auto r=fit_variant(c.model,c.l,p,c.v.data(),y.data()+size_t(id)*c.v.size(),int(c.v.size()),425);
   if(!identical(r,previous.results[id]))throw std::runtime_error("previous chain host/device mismatch");
   if(r.status==1)for(int j=0;j<c.l.n_free;++j)p[j]=r.p[j];else if(id+1<129)start(c.l,c.seed,id+1,c.pct,p);
  }
 }
 std::vector<unsigned long long> done;auto limited=policies(c,y,129,0,16,{},&done);
 for(int id=0;id<129;++id)if(bool(done[id])!=(limited.results[id].status==1))throw std::runtime_error("completion timestamp contract failure");
 std::cout<<"PASS observed/reference and four policy host/device parity; completion timestamps\n";
}
int main(int argc,char** argv) {
 if(argc<5)throw std::runtime_error("--longfit case output N noise [diagnose|policies|race|eval|check] [budget] [reps]");
 auto c=load(argv[0]);std::filesystem::path dest=argv[1];int n=std::stoi(argv[2]);c.noise=std::stod(argv[3])*.01;std::string mode=argv[4];
 int budget=argc>5?std::stoi(argv[5]):300,reps=argc>6?std::stoi(argv[6]):1;
 if(n<1||n>30000||budget<1||budget>300||reps<1||reps>20||!(c.noise>0&&c.noise<=1))throw std::runtime_error("invalid longfit settings");
 std::filesystem::create_directories(dest);
 if(mode=="check"){checks(c,dest);return 0;}
 if(mode=="eval"){
  // File adapter for global start generators: typed vectors enter the same LM.
  auto y=readBinary<double>(dest/"y.bin",size_t(n)*c.v.size());auto starts=readBinary<double>(dest/"starts.bin",size_t(n)*8);
  for(double x:starts)if(!std::isfinite(x))throw std::runtime_error("nonfinite start");
  for(int i=0;i<n;++i)for(int j=0;j<c.l.n_free;++j)if(starts[size_t(i)*8+j]<c.l.min_bounds[j]||starts[size_t(i)*8+j]>c.l.max_bounds[j])throw std::runtime_error("start outside bounds");
  auto r=policies(c,y,n,0,300,starts);binary(dest/"fit.bin",r.results);std::ofstream out(dest/"eval.json");out<<json({{"wall_ms",r.wall_ms},{"kernel_ms",r.kernel_ms}}).dump(2);return 0;
 }
 auto y=noisyData(c,n);binary(dest/"y.bin",y);
 if(mode=="diagnose"){diagnose(c,y,n,dest);return 0;}
 if(mode!="policies"&&mode!="race"&&mode!="stationarity")throw std::runtime_error("unknown longfit mode");
 policies(c,y,1,0);json table=json::array();
 for(int rep=0;rep<reps;++rep){
  std::vector<int> order=mode=="race"?std::vector<int>{0}:mode=="stationarity"?std::vector<int>{0,1}:std::vector<int>{0,1,2,3,4,5};if(rep%2)std::reverse(order.begin(),order.end());
  for(int p:order){std::vector<unsigned long long> done;auto r=policies(c,y,n,p,budget,{},mode=="race"?&done:nullptr);save(dest,"policy"+std::to_string(p),r,table,rep);if(rep==0&&!done.empty())binary(dest/"finished.bin",done);}
 }
 return 0;
}
}
