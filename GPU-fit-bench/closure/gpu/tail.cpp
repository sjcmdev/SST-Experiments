#include "paths.hpp"
#include <atomic>
#include <thread>
#include <vector>
extern "C" void finish_cpu(const Input* inputs,int count,const mc::State* states,const unsigned char* tails,Output* out) {
 const int n=inputs[0].samples,total=count*n;
 std::atomic<int> next{0};std::vector<std::thread> pool;
 for(int t=0;t<12;++t)pool.emplace_back([&]{
  for(int id;(id=next.fetch_add(1))<total;)if(tails[id]) {
   const auto& a=inputs[id/n];auto l=layout(a);auto s=states[id];
   mc::advance(s,GpuModelType(a.model),l,a.v,a.y+size_t(id%n)*a.m,a.m,300,a.limit<300?a.limit:300);
   auto r=mc::finish_from_lm(s.out,GpuModelType(a.model),l,settings(a),a.v,a.y+size_t(id%n)*a.m,a.m,a.seed,id%n);
   out[id]={r.result,int(r.fallback),int(r.flat)};
  }
 });
 for(auto& thread:pool)thread.join();
}
