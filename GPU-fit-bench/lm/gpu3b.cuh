#include "variants.cuh"
#include "build/nm_host.cuh"
HD Result combined_fit(GpuModelType model,GpuParamLayout l,GpuNmConfig cfg,const double* v,const double* y,const double* ideal,int m,uint64_t seed,int sample,double pct,double noise,int flags) {
 auto r=variant_fit(model,l,seed,sample,pct,v,y,m,flags);
 if((flags&HYBRID)&&r.status!=1) {
  if(flags&SANE)sane_layout(l);
  cfg.max_iter=10000;
  auto nm=gpu3b_nm::fit(model,l,cfg,v,y,ideal,nullptr,m,seed,pct,noise,sample,true);
  auto polish=fit_variant(model,l,nm.p,v,y,m,flags);
  int work=r.iterations+nm.iterations+polish.iterations;
  if(nm.chi<r.chi)r=nm;
  if(polish.chi<=r.chi)r=polish;
  r.iterations=work;
 }
 return r;
}
__global__ void variantKernel(GpuModelType model,GpuParamLayout l,GpuNmConfig cfg,const double* v,const double* y,const double* ideal,int m,int n,uint64_t seed,double pct,double noise,int flags,Result* out) {
 int s=blockIdx.x*blockDim.x+threadIdx.x;if(s>=n)return;
 out[s]=combined_fit(model,l,cfg,v,y+size_t(s)*m,ideal,m,seed,s,pct,noise,flags);
}
Run run_variant(const Case& c,int n,int flags) {
 int m=int(c.v.size());Device<double> dv(m),di(m),dy(size_t(n)*m);Device<Result> dr(n);
 auto begin=std::chrono::steady_clock::now();dv.upload(c.v);di.upload(c.ideal);
 noiseKernel<<<(n*m+255)/256,256>>>(di.p,dy.p,m,n,c.seed,c.noise);
 variantKernel<<<(n+127)/128,128>>>(c.model,c.l,c.cfg,dv.p,dy.p,di.p,m,n,c.seed,c.pct,c.noise,flags,dr.p);
 ck(cudaGetLastError());ck(cudaDeviceSynchronize());Run out;out.results=dr.read(n);
 out.ms=std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-begin).count();
 out.y=dy.read(size_t(n)*m);return out;
}
int gpu3b_main(int argc,char** argv) {
 if(argc<6)throw std::runtime_error("usage: --gpu3b cases output flags samples_or_0 [case_filter]");
 int flags=std::stoi(argv[4]),requested=std::stoi(argv[5]);
 bool compare_cpu=!(argc>7&&std::string(argv[7])=="no-cpu");
 if(flags<0||flags>511||requested<0||requested>20000)throw std::runtime_error("invalid flags/sample count");
 std::filesystem::path dest=argv[3];std::filesystem::create_directories(dest);
 std::vector<Case> cases;for(auto& e:std::filesystem::directory_iterator(argv[2]))if(e.path().string().find(".resolved.json")!=std::string::npos)cases.push_back(load(e.path()));
 std::sort(cases.begin(),cases.end(),[](const Case& a,const Case& b){return a.id<b.id;});
 json summary=json::array();
 for(auto& c:cases) {
  if(argc>6&&c.id.find(argv[6])==std::string::npos)continue;
  run_variant(c,1,flags);
  auto counts=requested?std::vector<int>{requested}:std::vector<int>{1000,5000,20000};
  for(int n:counts) {
   Run r;std::vector<double> times;
   for(int rep=0;rep<3;++rep){r=run_variant(c,n,flags);times.push_back(r.ms);}
   std::sort(times.begin(),times.end());r.ms=times[1];
   auto stem=c.id+"_"+std::to_string(n);
   std::ofstream csv(dest/(stem+".csv"));csv<<std::setprecision(17);
   csv<<"sample,status,iterations,chi2,relative_change,gradient_norm,relative_step,cpu_status,cpu_chi2,cpu_gradient";
   for(auto tag:{"","cpu_"})for(int j=0;j<c.l.n_free;++j)csv<<','<<tag<<names[c.l.free_to_total[j]];csv<<'\n';
   auto begin=std::chrono::steady_clock::now();
   for(int s=0;s<n;++s) {
    auto& x=r.results[s];Result cpu;
    if(compare_cpu)cpu=combined_fit(c.model,c.l,c.cfg,c.v.data(),r.y.data()+size_t(s)*c.v.size(),c.ideal.data(),int(c.v.size()),c.seed,s,c.pct,c.noise,flags);
    else {cpu.status=-1;cpu.chi=NAN;cpu.gradient=NAN;for(int j=0;j<c.l.n_free;++j)cpu.p[j]=NAN;}
    GpuParamLayout bounds=c.l;if(flags&SANE)sane_layout(bounds);
    for(int j=0;j<c.l.n_free;++j)if(!(x.p[j]>=bounds.min_bounds[j]&&x.p[j]<=bounds.max_bounds[j]))throw std::runtime_error("variant bounds violated");
    if(x.status==1&&!(x.gradient<=gtol&&(x.relative_change<=ftol||x.step<=xtol)))throw std::runtime_error("false stationary status");
    csv<<s<<','<<x.status<<','<<x.iterations<<','<<x.chi<<','<<x.relative_change<<','<<x.gradient<<','<<x.step<<','<<cpu.status<<','<<cpu.chi<<','<<cpu.gradient;
    for(auto point:{x,cpu})for(int j=0;j<c.l.n_free;++j)csv<<','<<point.p[j];csv<<'\n';
   }
   double cpuMs=std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-begin).count();
   std::ofstream data(dest/(stem+"_y.bin"),std::ios::binary);data.write(reinterpret_cast<const char*>(r.y.data()),r.y.size()*sizeof(double));
   summary.push_back({{"case",c.id},{"samples",n},{"flags",flags},{"wall_ms",r.ms},{"times_ms",times},{"cpu_ms",cpuMs},{"cpu_checked",compare_cpu?n:0}});
   std::cout<<c.id<<' '<<n<<" flags="<<flags<<" GPU_ms="<<r.ms<<" CPU_ms="<<cpuMs<<std::endl;
   std::ofstream(dest/"summary.json")<<summary.dump(2);
  }
 }
 if(summary.empty())throw std::runtime_error("no matching cases");return 0;
}
