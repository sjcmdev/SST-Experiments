"""Copy the actual variant A bookkeeping, changing only evaluator and stop instrumentation."""
from pathlib import Path
import hashlib

root = Path(__file__).resolve().parent
source = root.parents[2] / 'SST-Prototypes/Prototypes/JFM/src/Analysis/Solver/gpu/gpu_backend.cu'
src = source.read_text(encoding='utf-8')
helpers = src[src.index('__device__ __forceinline__ void buildFullParams_d'):src.index('__device__ void centroidExcluding_d')]
helpers = helpers.replace('evaluateJFMCurrent_d(model, voltages[i], params, layout.T)', 'lm::current(model, voltages[i], params, layout.T)')
kernel = src[src.index('__global__ void simplexFullKernel'):src.index('std::string cudaErrorMessage')]
kernel = kernel.replace('simplexFullKernel', 'nmKernel').replace('    if (threadIdx.x != 0)\n        return;\n', '')
kernel = kernel.replace('const int run = blockIdx.x;', 'const int run = blockIdx.x * blockDim.x + threadIdx.x;\n    if (run >= samples) return;')
kernel = kernel.replace('GpuMcResult* result)', 'lm::Result* result, int samples, bool real_stop)')
kernel = kernel.replace('GpuMcResult* out', 'lm::Result* out')
# A concurrent product job added a different stop rule; retain gpu3's NM comparator.
kernel = kernel.replace('    out->solver_converged = 0;\n', '')
if '        const double high = chi2[order[n_vertices - 1]];' in kernel:
    begin = kernel.index('        const double high = chi2[order[n_vertices - 1]];')
    end = kernel.index('        if (chi2[best] /', begin)
    kernel = kernel[:begin] + kernel[end:]
kernel = kernel.replace('    for (; iteration < config.max_iter;', '    for (; iteration < config.max_iter;')
needle = '        const int second_worst = order[n_vertices - 2];'
assert kernel.count(needle) == 1
kernel = kernel.replace(needle, '''        if (real_stop && iteration % 25 == 0) {
            double h[64], g[8];
            double f=lm::objective(model,layout,vertices[best],voltages,measured_run,point_count,h,g);
            double gn=lm::gradient(layout,vertices[best],f,h,g), span=0, size=0;
            for(int k=1;k<n_vertices;++k) {
                span=fmax(span,fabs(chi2[order[k]]-f)/fmax(f,1e-300));
                for(int j=0;j<n_free;++j) {
                    double scale=fmax(fabs(vertices[best][j]),fmax(fabs(layout.fixed_values[layout.free_to_total[j]]),1e-30));
                    size=fmax(size,fabs(vertices[order[k]][j]-vertices[best][j])/scale);
                }
            }
            out->gradient=gn;out->relative_change=span;out->step=size;
            if(gn<=lm::gtol && (span<=lm::ftol || size<=lm::xtol)) {out->status=1;break;}
            if(span<=lm::ftol && size<=lm::xtol) {out->status=4;break;}
        }
''' + needle)
tail = kernel.index('    const double final_clean_chi2 =')
kernel = kernel[:tail] + '''    for(int j=0;j<n_free;++j)out->p[j]=vertices[best][j];
    out->chi=chi2[best];out->iterations=iteration;
    double h[64],g[8];lm::objective(model,layout,out->p,voltages,measured_run,point_count,h,g);
    out->gradient=lm::gradient(layout,out->p,out->chi,h,g);
    out->relative_change=0;out->step=0;
    for(int k=1;k<n_vertices;++k) {
        out->relative_change=fmax(out->relative_change,fabs(chi2[order[k]]-out->chi)/fmax(out->chi,1e-300));
        for(int j=0;j<n_free;++j) {
            double scale=fmax(fabs(out->p[j]),fmax(fabs(layout.fixed_values[layout.free_to_total[j]]),1e-30));
            out->step=fmax(out->step,fabs(vertices[order[k]][j]-out->p[j])/scale);
        }
    }
    if(!isfinite(out->chi))out->status=2;
}
'''
out = root / 'build'
out.mkdir(exist_ok=True)
(out/'nm.cuh').write_text(helpers+kernel, encoding='utf-8')
(out/'source.sha256').write_text(hashlib.sha256(src.encode()).hexdigest()+' gpu_backend.cu\n', encoding='ascii')
# The follow-up hybrid uses the same NM bookkeeping on host and device.
body = kernel[kernel.index('    double vertices['):]
body = body.rsplit('}', 1)[0] + '    return result;\n}\n'
body = body.replace('splitmix64(', 'lm::mix(').replace('unitFromBits(', 'lm::unit(')
signature = '''namespace gpu3b_nm {
HD lm::Result fit(GpuModelType model,GpuParamLayout layout,GpuNmConfig config,
 const double* voltages,const double* measured_run,const double* reference_current,
 const double* sigma,int point_count,uint64_t start_seed,double start_perturbation_pct,
 double noise_fraction,int run,bool real_stop) {
 lm::Result result;lm::Result* out=&result;
'''
host_helpers = helpers.replace('__device__', 'HD').replace('__longlong_as_double(0x7FF0000000000000ULL)', 'lm::inf')
for name in ['buildFullParams_d', 'evaluateChi2Serial_d', 'evaluateFinalChi2Serial_d', 'clipToBounds_d',
             'simplexDelta_d', 'sortOrder_d', 'initSimplexFromStart_d']:
    host_helpers = host_helpers.replace(name, name+'_b')
    body = body.replace(name, name+'_b')
(out/'nm_host.cuh').write_text('namespace gpu3b_nm {\n'+host_helpers+'}\n'+signature+body+'}\n', encoding='utf-8')
