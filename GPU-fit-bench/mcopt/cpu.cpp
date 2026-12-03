#include "api.hpp"
#include <algorithm>
#include <atomic>
#include <chrono>
#include <thread>
#include <vector>
#define NOMINMAX
#include <Windows.h>
extern "C" void worker_qos() {
 THREAD_POWER_THROTTLING_STATE state{THREAD_POWER_THROTTLING_CURRENT_VERSION,THREAD_POWER_THROTTLING_EXECUTION_SPEED,0};
 SetThreadInformation(GetCurrentThread(),ThreadPowerThrottling,&state,sizeof(state));
}
extern "C" int process_qos() {
 PROCESS_POWER_THROTTLING_STATE state{PROCESS_POWER_THROTTLING_CURRENT_VERSION,PROCESS_POWER_THROTTLING_EXECUTION_SPEED|PROCESS_POWER_THROTTLING_IGNORE_TIMER_RESOLUTION,0};
 return SetProcessInformation(GetCurrentProcess(),ProcessPowerThrottling,&state,sizeof(state))?0:int(GetLastError());
}
extern "C" void cpu_finish(const Input* a,int id,mc::State* state,Output* out) {
 auto l=layout(*a,id);
 const int cap=std::min(a->limit,300);const double* y=a->y+size_t(id)*a->m;
 lm::Result result;
 if(state){mc::advance(*state,GpuModelType(a->model),l,a->v,y,a->m,cap,cap);result=state->out;}
 else result=lm::fit_variant(GpuModelType(a->model),l,a->starts+size_t(id)*8,a->v,y,a->m,cap);
 *out=pack(mc::finish_from_lm(result,GpuModelType(a->model),l,settings(*a),a->v,y,a->m,a->seed,id));
}
static int batch(const Input* a,int threads,Output* out,Timing* timing,bool oracle) {
 if(!valid(a)||!out||!timing||threads<1||threads>24)return 1;
 try {
  auto begin=std::chrono::steady_clock::now();std::atomic<int> next{0};std::vector<std::thread> pool;
  for(int t=0;t<threads;++t)pool.emplace_back([&]{worker_qos();for(int id;(id=next.fetch_add(1))<a->samples;){if(oracle){auto l=layout(*a,id);out[id]=pack(lm::fitSample(GpuModelType(a->model),l,settings(*a),a->v,a->y+size_t(id)*a->m,a->m,a->seed,id,5,true));}else cpu_finish(a,id,nullptr,out+id);}});
  for(auto& t:pool)t.join();*timing={std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-begin).count(),0,int(lm::cpu::avx2Available())};return 0;
 }catch(...){return 2;}
}
extern "C" int cpu_batch(const Input* a,int threads,Output* out,Timing* timing){return batch(a,threads,out,timing,false);}
extern "C" int oracle_batch(const Input* a,int threads,Output* out,Timing* timing){return batch(a,threads,out,timing,true);}
extern "C" int make_starts(const Input* a,double* p){
 if(!a||!p||a->samples<1||a->n<1||a->n>7)return 1;
 auto l=layout(*a,0);for(int id=0;id<a->samples;++id)lm::start(l,a->seed,id,5,p+size_t(id)*8);return 0;
}
extern "C" int evaluate(int model,int m,const double* p,double T,const double* v,double* values,double* jac) {
 if(m<1||!p||!v||!values||!jac||!(T>0))return 1;
 for(int i=0;i<m;++i){double j[8];values[i]=lm::current(GpuModelType(model),v[i],p,T,j,true);for(int k=0;k<7;++k)jac[i*7+k]=j[k];}return 0;
}
extern "C" __declspec(dllexport) int scramble(int n,int d,uint64_t seed,const double* raw,double* out,int threads) {
 if(n<1||d<1||d>21201||!raw||!out||threads<1||threads>24)return 1;
 std::atomic<int> next{0};std::vector<std::thread> pool;
 for(int t=0;t<threads;++t)pool.emplace_back([&]{worker_qos();for(int first;(first=next.fetch_add(32))<n;)for(int i=first;i<std::min(first+32,n);++i)for(int j=0;j<d;++j){
  uint64_t bits=uint64_t(raw[size_t(i)*d+j]*4503599627370496.0),prefix=0,value=0,key=lm::mix(uint64_t(j)+seed);
  for(int level=0;level<52;++level){uint64_t bit=(bits>>(51-level))&1,flip=lm::mix(prefix^key^(uint64_t(level+1)*0x100000001B3ULL))&1;value=(value<<1)|(bit^flip);prefix=(prefix<<1)|bit;}
  out[size_t(i)*d+j]=(double(value)+.5)*(1.0/4503599627370496.0);
 }});
 for(auto& t:pool)t.join();return 0;
}
extern "C" __declspec(dllexport) int gaussian(int n,int m,uint64_t seed,double* out) {
 if(n<1||m<1||m>1024||!out)return 1;
 std::atomic<int> next{0};std::vector<std::thread> pool;
 for(int t=0;t<24;++t)pool.emplace_back([&]{worker_qos();for(int first;(first=next.fetch_add(32))<n;)for(int id=first;id<std::min(first+32,n);++id)for(int j=0;j<m;++j)out[size_t(id)*m+j]=lm::normal(seed+uint64_t(id)*0xD1B54A32D192ED03ULL,j);});
 for(auto& t:pool)t.join();return 0;
}
