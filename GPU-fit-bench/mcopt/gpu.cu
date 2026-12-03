#include <cuda_runtime.h>
#include "api.hpp"
#include <algorithm>
#include <chrono>
#include <condition_variable>
#include <deque>
#include <mutex>
#include <stdexcept>
#include <thread>
#include <vector>
static void ck(cudaError_t e){if(e!=cudaSuccess)throw std::runtime_error(cudaGetErrorString(e));}
template<class T>struct Device {
 T* p=nullptr;
 explicit Device(size_t n){ck(cudaMalloc(&p,n*sizeof(T)));}
 ~Device(){cudaFree(p);}
 void put(const T* x,size_t n){ck(cudaMemcpy(p,x,n*sizeof(T),cudaMemcpyHostToDevice));}
 void get(T* x,size_t n){ck(cudaMemcpy(x,p,n*sizeof(T),cudaMemcpyDeviceToHost));}
};
__global__ void fitKernel(Input a,GpuParamLayout l,const double* v,const double* y,const double* sigma,const double* starts,const int* ids,int count,int budget,mc::State* states,Output* out) {
 int lane=blockIdx.x*blockDim.x+threadIdx.x;if(lane>=count)return;int id=ids[lane];l.point_sigma=sigma;
 int cap=a.limit<300?a.limit:300;const double* sample=y+size_t(id)*a.m;
 if(budget>=a.limit){auto result=lm::fit_variant(GpuModelType(a.model),l,starts+size_t(id)*8,v,sample,a.m,cap);out[lane]=pack(mc::finish_from_lm(result,GpuModelType(a.model),l,settings(a),v,sample,a.m,a.seed,id));}
 else {auto s=mc::initialize(GpuModelType(a.model),l,starts+size_t(id)*8,v,sample,a.m);mc::advance(s,GpuModelType(a.model),l,v,sample,a.m,budget,cap);states[lane]=s;out[lane]={s.out,s.out.status,0,0,0};
  if(s.done&&s.out.status==1)out[lane]=pack(mc::finish_from_lm(s.out,GpuModelType(a.model),l,settings(a),v,sample,a.m,a.seed,id));}
}
// CPU state is compiled by MSVC in cpu.cpp, so continuation uses production AVX2.
extern "C" int gpu_batch(const Input* a,int mode,int budget,int chunk,Output* out,Timing* timing) {
 if(!valid(a)||!out||!timing||mode<1||mode>3||budget<1||budget>300||chunk<1||chunk>30000||(mode==3&&!a->cpu_ids))return 1;
 struct Task {int id;mc::State state;bool resume;};
 std::mutex mutex;std::condition_variable cv;std::deque<Task> queue;bool closed=false;std::vector<std::thread> workers;
 auto finish=[&]{ {std::lock_guard<std::mutex> guard(mutex);closed=true;}cv.notify_all();for(auto& t:workers)if(t.joinable())t.join();};
 auto push=[&](Task t){{std::lock_guard<std::mutex> guard(mutex);queue.push_back(std::move(t));}cv.notify_one();};
 try {
  auto begin=std::chrono::steady_clock::now();int handed=0;
  if(mode!=1)for(int t=0;t<24;++t)workers.emplace_back([&]{worker_qos();while(true){Task task;{std::unique_lock<std::mutex> guard(mutex);cv.wait(guard,[&]{return closed||!queue.empty();});if(queue.empty())return;task=std::move(queue.front());queue.pop_front();}cpu_finish(a,task.id,task.resume?&task.state:nullptr,out+task.id);}});
  std::vector<int> ids;ids.reserve(a->samples);
  for(int id=0;id<a->samples;++id)if(mode==3&&a->cpu_ids[id]){push({id,{},false});++handed;}else ids.push_back(id);
  size_t points=size_t(a->samples)*a->m;
  Device<double> dv(a->m),dy(points),ds(a->m),dp(size_t(a->samples)*8);Device<int> di(a->samples);Device<mc::State> states(mode==2?chunk:1);Device<Output> results(chunk);
  dv.put(a->v,a->m);dy.put(a->y,points);ds.put(a->sigma,a->m);dp.put(a->starts,size_t(a->samples)*8);di.put(ids.data(),ids.size());auto l=layout(*a,0);
  std::vector<mc::State> host(mode==2?chunk:0);std::vector<Output> r(chunk);
  for(int first=0;first<int(ids.size());first+=chunk){int count=std::min(chunk,int(ids.size())-first);
   fitKernel<<<(count+127)/128,128>>>(*a,l,dv.p,dy.p,ds.p,dp.p,di.p+first,count,mode==2?budget:a->limit,states.p,results.p);ck(cudaGetLastError());
   if(mode==2)states.get(host.data(),count);results.get(r.data(),count);
   for(int i=0;i<count;++i){int id=ids[first+i];if(mode==2&&(!host[i].done||host[i].out.status!=1)){push({id,std::move(host[i]),true});++handed;}else out[id]=r[i];}
  }
  finish();*timing={std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-begin).count(),handed,int(lm::cpu::avx2Available())};return 0;
 }catch(...){finish();return 2;}
}
