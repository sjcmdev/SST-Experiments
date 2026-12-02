// Reuse the bench's typed case loader, RNG, model, solver and CUDA buffers.
#define main existing_lm_main
#include "../lm/bench.cu"
#undef main
#include "resumable.cuh"
#include <cub/device/device_select.cuh>
#include <atomic>
#include <cstring>
#include <numeric>
#include <thread>
using refill::State;
using Clock=std::chrono::steady_clock;
double elapsed(Clock::time_point begin){return std::chrono::duration<double,std::milli>(Clock::now()-begin).count();}

struct Measurement {
 struct Round {int active,remain,added,handed;double capacity_fraction,survivor_fraction,lane_fraction,kernel_ms,compact_ms,host_ms;};
 std::vector<Result> results;
 std::vector<unsigned long long> cycles;
 std::vector<int> sample_ids;
 std::vector<Round> rounds;
 double wall_ms=0,kernel_ms=0,compact_ms=0,cpu_ms=0;
 int handed=0,draws=0,dropped=0;
};
struct Events {
 cudaEvent_t a,b;
 Events(){ck(cudaEventCreate(&a));ck(cudaEventCreate(&b));}
 ~Events(){cudaEventDestroy(a);cudaEventDestroy(b);}
 void start(){ck(cudaEventRecord(a));}
 double stop(){ck(cudaEventRecord(b));ck(cudaEventSynchronize(b));float ms;ck(cudaEventElapsedTime(&ms,a,b));return ms;}
};
__global__ void baselineFit(GpuModelType model,GpuParamLayout l,const double* v,const double* y,int m,int n,uint64_t seed,double pct,Result* out,unsigned long long* ticks,const int* ids=nullptr) {
 int lane=blockIdx.x*blockDim.x+threadIdx.x;if(lane>=n)return;int id=ids?ids[lane]:lane;
 unsigned long long begin=ticks?clock64():0;
 out[id]=variant_fit(model,l,seed,id,pct,v,y+size_t(id)*m,m,425);
 if(ticks)ticks[id]=clock64()-begin;
}
__global__ void initializeStates(GpuModelType model,GpuParamLayout l,const double* v,const double* y,int m,int n,uint64_t seed,double pct,State* states) {
 int id=blockIdx.x*blockDim.x+threadIdx.x;if(id>=n)return;
 double p[8];start(l,seed,id,pct,p);states[id]=refill::initialize(model,l,p,v,y+size_t(id)*m,m);
}
__global__ void fillIds(int* ids,int offset,int first,int count) {
 int i=blockIdx.x*blockDim.x+threadIdx.x;if(i<count)ids[offset+i]=first+i;
}
__global__ void roundFit(GpuModelType model,GpuParamLayout l,const double* v,const double* y,int m,const int* ids,int count,State* states,Result* out,int K,int handoff,unsigned char* keep,unsigned char* cpu) {
 int lane=blockIdx.x*blockDim.x+threadIdx.x;if(lane>=count)return;int id=ids[lane];State s=states[id];
 refill::advance(s,model,l,v,y+size_t(id)*m,m,K);states[id]=s;
 bool hand=!s.done&&handoff>0&&s.rounds>=handoff;
 keep[lane]=!s.done&&!hand;cpu[lane]=hand;
 out[id]=s.out;
}
__global__ void gatherStates(const State* states,const int* ids,State* dense,int n) {
 int i=blockIdx.x*blockDim.x+threadIdx.x;if(i<n)dense[i]=states[ids[i]];
}
__global__ void persistentFit(GpuModelType model,GpuParamLayout l,const double* v,const double* y,int m,int n,uint64_t seed,double pct,Result* out,int* next,int K) {
 int id=-1;bool exhausted=false;State s;
 while(true) {
  if(id<0&&!exhausted) {
   id=atomicAdd(next,1);
   if(id>=n){id=-1;exhausted=true;}
   else{double p[8];start(l,seed,id,pct,p);s=refill::initialize(model,l,p,v,y+size_t(id)*m,m);}
  }
  // Every full launched warp votes together, including exhausted and remainder lanes.
  if(!__any_sync(0xffffffff,id>=0))return;
  if(id>=0) {
   refill::advance(s,model,l,v,y+size_t(id)*m,m,K);
   if(s.done){out[id]=s.out;id=-1;}
  }
 }
}
__global__ void dropFit(GpuModelType model,GpuParamLayout l,const double* v,const double* ideal,int m,int count,uint64_t seed,double pct,double noise,int first,int budget,double* y,Result* out) {
 int lane=blockIdx.x*blockDim.x+threadIdx.x;if(lane>=count)return;int id=first+lane;
 double* sample=y+size_t(lane)*m;
 for(int i=0;i<m;++i)sample[i]=ideal[i]+normal(seed+uint64_t(id)*0xD1B54A32D192ED03ULL,i)*(ideal[i]*noise);
 double p[8];start(l,seed,id,pct,p);out[lane]=fit_variant(model,l,p,v,sample,m,425,budget);
}
template<class F> void parallelSamples(int n,F task) {
 if(!n)return;
 std::atomic<int> next{0};std::vector<std::thread> threads;
 for(unsigned t=0;t<std::min(unsigned(n),std::thread::hardware_concurrency());++t)threads.emplace_back([&]{
  for(;;){int first=next.fetch_add(8);if(first>=n)break;for(int i=first;i<std::min(first+8,n);++i)task(i);}
 });
 for(auto& thread:threads)thread.join();
}
Measurement execute(const Case& c,const std::vector<double>& y,int n,const std::string& mode,int K,int capacity,int handoff=0,bool instrument=false,const std::vector<int>& subset={}) {
 auto begin=Clock::now();Measurement result;int m=int(c.v.size());
 if(mode=="cpu") {
  result.results.resize(n);auto cpu=Clock::now();
  parallelSamples(n,[&](int id){result.results[id]=variant_fit(c.model,c.l,c.seed,id,c.pct,c.v.data(),y.data()+size_t(id)*m,m,425);});
  result.cpu_ms=elapsed(cpu);
  result.wall_ms=elapsed(begin);return result;
 }
 {
 Device<double> dv(m),dy(mode=="drop"?1:y.size());Device<Result> output(mode=="drop"?1:n);dv.upload(c.v);if(mode!="drop")dy.upload(y);
 if(mode=="baseline"||mode=="tail"||mode=="profile") {
  instrument=instrument||mode=="profile";
  Device<unsigned long long> ticks(instrument?n:1);Device<int> ids(subset.empty()?1:n);if(!subset.empty())ids.upload(subset);
  int count=subset.empty()?n:int(subset.size());Events ev;ev.start();
  baselineFit<<<(count+127)/128,128>>>(c.model,c.l,dv.p,dy.p,m,count,c.seed,c.pct,output.p,instrument?ticks.p:nullptr,subset.empty()?nullptr:ids.p);
  ck(cudaGetLastError());result.kernel_ms=ev.stop();
  // Tail runs consume only the selected outputs; unselected output is uninitialized.
  if(mode!="tail")result.results=output.read(n);
  if(instrument)result.cycles=ticks.read(n);
 } else if(mode=="persistent") {
  Device<int> next(1);ck(cudaMemset(next.p,0,sizeof(int)));Events ev;ev.start();
  persistentFit<<<(capacity+127)/128,128>>>(c.model,c.l,dv.p,dy.p,m,n,c.seed,c.pct,output.p,next.p,K);
  ck(cudaGetLastError());result.kernel_ms=ev.stop();result.results=output.read(n);
 } else if(mode=="round"||mode=="handoff") {
  Device<State> states(n),dense(handoff?capacity:1);Device<int> ids(capacity),survivors(capacity),cpuIds(handoff?capacity:1),count(1);
  Device<unsigned char> keep(capacity),cpu(capacity);
  size_t bytes=0;ck(cub::DeviceSelect::Flagged(nullptr,bytes,ids.p,keep.p,survivors.p,count.p,capacity));Device<unsigned char> temp(bytes);
  Events ev;ev.start();initializeStates<<<(n+127)/128,128>>>(c.model,c.l,dv.p,dy.p,m,n,c.seed,c.pct,states.p);
  int active=std::min(n,capacity),incoming=active;fillIds<<<(active+127)/128,128>>>(ids.p,0,0,active);result.kernel_ms+=ev.stop();
  std::vector<std::pair<int,State>> host;
  while(active) {
   auto roundBegin=Clock::now();ev.start();
   roundFit<<<(active+127)/128,128>>>(c.model,c.l,dv.p,dy.p,m,ids.p,active,states.p,output.p,K,handoff,keep.p,cpu.p);
   ck(cudaGetLastError());double fitMs=ev.stop();result.kernel_ms+=fitMs;
   auto compact=Clock::now();
   ck(cub::DeviceSelect::Flagged(temp.p,bytes,ids.p,keep.p,survivors.p,count.p,active));int remain=count.read(1)[0];
   int moved=0;
   if(handoff) {
    ck(cub::DeviceSelect::Flagged(temp.p,bytes,ids.p,cpu.p,cpuIds.p,count.p,active));moved=count.read(1)[0];
    if(moved) {
     gatherStates<<<(moved+127)/128,128>>>(states.p,cpuIds.p,dense.p,moved);ck(cudaGetLastError());
     auto saved=dense.read(moved);auto indices=cpuIds.read(moved);
     for(int i=0;i<moved;++i)host.emplace_back(indices[i],std::move(saved[i]));
    }
   }
   double compactMs=elapsed(compact);result.compact_ms+=compactMs;
   int added=std::min(capacity-remain,n-incoming);
   std::swap(ids.p,survivors.p);
   if(added){fillIds<<<(added+127)/128,128>>>(ids.p,remain,incoming,added);ck(cudaGetLastError());}
   result.rounds.push_back({active,remain,added,moved,double(active)/capacity,double(remain+moved)/active,double(active)/(((active+31)/32)*32),fitMs,compactMs,elapsed(roundBegin)});
   incoming+=added;active=remain+added;
  }
  result.results=output.read(n);auto cpuBegin=Clock::now();
  parallelSamples(int(host.size()),[&](int i){auto& saved=host[i];refill::advance(saved.second,c.model,c.l,c.v.data(),y.data()+size_t(saved.first)*m,m,300);result.results[saved.first]=saved.second.out;});
  result.cpu_ms=elapsed(cpuBegin);result.handed=int(host.size());
 } else if(mode=="drop") {
  Device<double> ideal(m),noise(size_t(capacity)*m);Device<Result> batch(capacity);ideal.upload(c.ideal);
  while(int(result.results.size())<n) {
   int size=std::min(capacity,n-int(result.results.size()));Events ev;ev.start();
   dropFit<<<(size+127)/128,128>>>(c.model,c.l,dv.p,ideal.p,m,size,c.seed,c.pct,c.noise,result.draws,K,noise.p,batch.p);
   ck(cudaGetLastError());result.kernel_ms+=ev.stop();auto values=batch.read(size);
   for(int i=0;i<size;++i)if(values[i].status==1){result.results.push_back(values[i]);result.sample_ids.push_back(result.draws+i);}else ++result.dropped;
   result.draws+=size;
   if(result.draws>n*32)throw std::runtime_error("drop replacement acceptance below 1/32");
  }
 } else throw std::runtime_error("unknown mode");
 }
 result.wall_ms=elapsed(begin);return result;
}

std::vector<double> noisyData(const Case& c,int n) {
 int m=int(c.v.size());Device<double> ideal(m),y(size_t(n)*m);ideal.upload(c.ideal);
 noiseKernel<<<(n*m+255)/256,256>>>(ideal.p,y.p,m,n,c.seed,c.noise);ck(cudaGetLastError());return y.read(size_t(n)*m);
}
bool identical(const Result& a,const Result& b){static_assert(sizeof(Result)==104);return std::memcmp(&a,&b,sizeof(Result))==0;}
void save(const std::filesystem::path& dest,const std::string& name,const Measurement& r,json& table,int rep) {
 int converged=0;for(auto& x:r.results)converged+=x.status==1;
 json rounds=json::array();
 for(const auto& x:r.rounds)rounds.push_back({{"active",x.active},{"remain",x.remain},{"new",x.added},{"handoff",x.handed},{"start_capacity_fraction",x.capacity_fraction},{"survivor_fraction",x.survivor_fraction},{"dense_lane_fraction",x.lane_fraction},{"kernel_ms",x.kernel_ms},{"compact_ms",x.compact_ms},{"host_ms",x.host_ms}});
 table.push_back({{"variant",name},{"rep",rep},{"wall_ms",r.wall_ms},{"kernel_ms",r.kernel_ms},{"compact_ms",r.compact_ms},{"cpu_ms",r.cpu_ms},{"handoff",r.handed},{"draws",r.draws},{"dropped",r.dropped},{"converged",converged},{"rounds",rounds}});
 if(rep==0) {
  std::ofstream out(dest/(name+".bin"),std::ios::binary);out.write(reinterpret_cast<const char*>(r.results.data()),r.results.size()*sizeof(Result));
  if(!out)throw std::runtime_error("result write failed");
  if(!r.sample_ids.empty()){std::ofstream ids(dest/(name+"-ids.bin"),std::ios::binary);ids.write(reinterpret_cast<const char*>(r.sample_ids.data()),r.sample_ids.size()*sizeof(int));if(!ids)throw std::runtime_error("sample ID write failed");}
  if(!r.cycles.empty()){std::ofstream ticks(dest/(name+"-cycles.bin"),std::ios::binary);ticks.write(reinterpret_cast<const char*>(r.cycles.data()),r.cycles.size()*sizeof(unsigned long long));if(!ticks)throw std::runtime_error("cycle write failed");}
 }
 std::ofstream out(dest/"timings.json");out<<table.dump(2);if(!out)throw std::runtime_error("timing write failed");
}
void selfCheck(const std::filesystem::path& cases,const std::filesystem::path& dest) {
 std::filesystem::create_directories(dest);json table=json::array();int checked=0;
 for(auto& entry:std::filesystem::directory_iterator(cases)) {
  if(entry.path().string().find(".resolved.json")==std::string::npos)continue;
  auto c=load(entry.path());auto y=noisyData(c,129);auto ref=execute(c,y,129,"baseline",300,129);
  for(int n:{1,31,33,129})for(int K:{1,4,16,64})for(const std::string mode:{"round","persistent","handoff"}) {
   auto value=execute(c,std::vector<double>(y.begin(),y.begin()+size_t(n)*c.v.size()),n,mode,K,32,mode=="handoff"?1:0);
   for(int i=0;i<n;++i)if(!identical(value.results[i],ref.results[i]))throw std::runtime_error("resume mismatch "+c.id+" "+mode+" K="+std::to_string(K)+" sample="+std::to_string(i));
   ++checked;
  }
  for(int i=0;i<129;++i){double p[8];start(c.l,c.seed,i,c.pct,p);auto s=refill::initialize(c.model,c.l,p,c.v.data(),y.data()+size_t(i)*c.v.size(),int(c.v.size()));while(!s.done)refill::advance(s,c.model,c.l,c.v.data(),y.data()+size_t(i)*c.v.size(),int(c.v.size()),3);auto original=variant_fit(c.model,c.l,c.seed,i,c.pct,c.v.data(),y.data()+size_t(i)*c.v.size(),int(c.v.size()),425);if(!identical(s.out,original))throw std::runtime_error("host resume mismatch");}
  auto bad=y;bad[0]=0;double p[8];start(c.l,c.seed,0,c.pct,p);auto invalid=refill::initialize(c.model,c.l,p,c.v.data(),bad.data(),int(c.v.size()));if(!invalid.done||invalid.out.status!=2)throw std::runtime_error("invalid input not rejected");
  auto dropped=execute(c,y,33,"drop",32,32);auto allY=noisyData(c,dropped.draws);auto complete=execute(c,allY,dropped.draws,"baseline",300,32);
  for(int i=0;i<33;++i)if(!identical(dropped.results[i],complete.results[dropped.sample_ids[i]]))throw std::runtime_error("drop changed a retained sample");
  std::cout<<c.id<<" checked\n"<<std::flush;
 }
 std::ofstream checks(dest/"checks.json");checks<<json({{"queue_cases",checked},{"passed",true},{"remainder_sizes",{1,31,33,129}},{"K",{1,4,16,64}}}).dump(2);if(!checks)throw std::runtime_error("check report write failed");
 std::cout<<"PASS "<<checked<<" queue/resume cases; host oracle and invalid inputs\n";
}
#include "longfits.cuh"
int main(int argc,char** argv)try {
 if(argc>1&&std::string(argv[1])=="--longfit")return longfit::main(argc-2,argv+2);
 if(argc==4&&std::string(argv[1])=="--self-check"){selfCheck(argv[2],argv[3]);return 0;}
 if(argc<7)throw std::runtime_error("usage: refill_bench case.json output N noise_percent mode K [capacity=4096] [rounds=2] [reps=5]");
 auto c=load(argv[1]);std::filesystem::path dest=argv[2];int n=std::stoi(argv[3]),K=std::stoi(argv[6]);c.noise=std::stod(argv[4])*.01;std::string mode=argv[5];
 int capacity=argc>7?std::stoi(argv[7]):4096,handoff=argc>8?std::stoi(argv[8]):2,reps=argc>9?std::stoi(argv[9]):5;
 if(n<1||n>30000||K<1||K>300||capacity<1||capacity>30000||handoff<1||reps<1||reps>20||!(c.noise>0&&c.noise<=1))throw std::runtime_error("invalid experiment settings");
 capacity=std::min(capacity,n);std::filesystem::create_directories(dest);auto y=noisyData(c,mode=="drop"?1:n);
 if(mode!="drop"){std::ofstream data(dest/"y.bin",std::ios::binary);data.write(reinterpret_cast<const char*>(y.data()),y.size()*sizeof(double));if(!data)throw std::runtime_error("noisy input write failed");}
 cudaDeviceProp prop{};ck(cudaGetDeviceProperties(&prop,0));
 {std::ofstream identity(dest/"identity.json");identity<<json({{"case",c.id},{"samples",n},{"noise_percent",c.noise*100},{"K",K},{"capacity",capacity},{"handoff_rounds",handoff},{"flags",425},{"limit",300},{"seed",c.seed},{"cpu_threads",std::thread::hardware_concurrency()},{"gpu",prop.name},{"state_bytes",sizeof(State)},{"result_bytes",sizeof(Result)},{"points",c.v.size()}}).dump(2);if(!identity)throw std::runtime_error("identity write failed");}
 execute(c,y,std::min(n,1),"baseline",K,1);json table=json::array();
 std::vector<std::string> modes=mode=="compare"?std::vector<std::string>{"baseline","round","persistent","handoff","cpu"}:std::vector<std::string>{mode};
 if(mode=="sweep")modes={"baseline","cpu"};
 std::vector<int> tailOrder;
 if(mode=="diagnose") {
  auto probe=execute(c,y,n,"profile",K,capacity);save(dest,"profile",probe,table,0);
  tailOrder.resize(n);std::iota(tailOrder.begin(),tailOrder.end(),0);
  std::stable_sort(tailOrder.begin(),tailOrder.end(),[&](int a,int b){return probe.cycles[a]>probe.cycles[b];});
  modes={"baseline"};
 }
 for(int rep=0;rep<reps;++rep) {
  if(rep%2)std::reverse(modes.begin(),modes.end());
  for(auto& method:modes){auto r=execute(c,y,n,method,K,capacity,method=="handoff"?handoff:0,method=="profile");save(dest,method,r,table,rep);std::cout<<c.id<<" "<<method<<" rep="<<rep<<" ms="<<r.wall_ms<<std::endl;}
  if(mode=="sweep")for(int budget:{4,8,16,32,64})for(int cap:{1024,4096,16384})for(auto method:{"round","persistent"}){
   auto r=execute(c,y,n,method,budget,std::min(n,cap));save(dest,std::string(method)+"-K"+std::to_string(budget)+"-C"+std::to_string(cap),r,table,rep);
  }
  if(mode=="diagnose")for(int percent:{1,5,10}) {
   std::vector<int> ids(tailOrder.begin()+(n*percent+99)/100,tailOrder.end());std::sort(ids.begin(),ids.end());
   auto r=execute(c,y,n,"tail",K,capacity,0,false,ids);save(dest,"without-tail-"+std::to_string(percent),r,table,rep);
  }
 }
 return 0;
}catch(const std::exception& e){std::cerr<<e.what()<<'\n';return 1;}
