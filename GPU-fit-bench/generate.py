from pathlib import Path
import re, hashlib
root=Path(__file__).resolve().parent
jfm=root.parent.parent/'SST-Prototypes/Prototypes/JFM/src/Analysis/Solver'
src=(jfm/'gpu/gpu_backend.cu').read_text(encoding='utf-8')
out=root/'build'; out.mkdir(exist_ok=True)
helpers=src[src.index('__device__ __forceinline__ void buildFullParams_d'):src.index('__global__ void simplexTraceKernel')]
kernel=src[src.index('__global__ void simplexFullKernel'):src.index('std::string cudaErrorMessage')]
assert kernel.count('const int run = blockIdx.x;')==1
# G0 includes the original complete translation unit; only variants are generated.
a=kernel.replace('simplexFullKernel','threadKernel').replace('    if (threadIdx.x != 0)\n        return;\n','').replace('const int run = blockIdx.x;', 'const int run = blockIdx.x * blockDim.x + threadIdx.x;\n    if (run >= samples) return;').replace('    GpuMcResult* result)', '    GpuMcResult* result, int samples)')
text=a
for ns,scalar in [('warp64','double')]:
    s=helpers+kernel
    s=s.replace('    if (threadIdx.x != 0)\n        return;\n','')
    s=s.replace('double', 'Real').replace('static_cast<Real>', 'static_cast<Real>')
    # Inputs remain double; arithmetic, model, simplex and reduction use Real.
    for name in ['voltages','measured','reference_current','sigma','true_current','measured_run']:
        s=s.replace('const Real* '+name, 'const double* '+name)
    s=s.replace('__longlong_as_Real(0x7FF0000000000000ULL)', 'Real(INFINITY)')
    s=s.replace('evaluateJFMCurrent_d(model, voltages[i], params, layout.T)', 'evaluateJFMCurrent_d(model, Real(voltages[i]), params, Real(layout.T))')
    s=s.replace('std::log','log')
    s=s.replace('double vertices', 'Real vertices')
    pat=r'Real vertices\[GpuSimplex(?:Trace|Step)Result::MAX_VERTICES\]\[GpuSimplex(?:Trace|Step)Result::MAX_FREE\]'
    s=re.sub(pat, 'Vertices& vertices', s)
    s=s.replace('Vertices& vertices = {};','__shared__ Real simplexState[8][9][32];\n    Vertices vertices{simplexState};\n    for(int j=0;j<8;++j) for(int v=0;v<9;++v) vertices[v][j]=Real(0);')
    for name in ['buildFullParams_d','evaluateChi2Serial_d','evaluateFinalChi2Serial_d','clipToBounds_d','initSimplexFromStart_d']:
        pos=s.index('__device__',s.index(name)-65 if s.index(name)>65 else 0)
        # Locate the declaration start, not any call.
        decl=s.rfind('__device__',0,s.index(name))
        s=s[:decl]+'template<class P>\n'+s[decl:]
    s=s.replace('const Real* free_values','P free_values').replace('Real* values','P values').replace('const Real* start,','P start,')
    # Only lane zero writes the result; simplex bookkeeping is redundant.
    at=s.index('    for (int j = 0; j < n_free; ++j)\n        out->best_free_params')
    s=s[:at]+'    if (threadIdx.x == 0) {\n'+s[at:]
    end=s.rfind('}')
    s=s[:end]+'    }\n'+s[end:]
    # All literals and configuration values are explicitly narrowed to the selected precision.
    s=re.sub(r'(?<![\w.])((?:\d+\.\d*|\d*\.\d+)(?:[eE][+-]?\d+)?)(?![\w.])',r'Real(\1)',s)
    s=s.replace('fmin(fmax(values[j], layout.min_bounds[j]), layout.max_bounds[j])','fmin(fmax(values[j], Real(layout.min_bounds[j])), Real(layout.max_bounds[j]))')
    for field in ['alpha','gamma','rho','sigma_shrink','degenerate_tol','reduced_chi2_tol']:
        s=s.replace('config.'+field,'Real(config.'+field+')')
    for field in ['min_bounds[j]','max_bounds[j]']:
        s=s.replace('layout.'+field,'Real(layout.'+field+')')
    # Replace serial objective with a warp reduction. All lanes take the same branches.
    start=s.index('    Real chi2 = Real(0.0);',s.index('Real evaluateChi2Serial_d'))
    end=s.index('\n}\n',start)
    s=s[:start]+'''    bool invalid=false;
    for (int i=threadIdx.x & 31;i<count;i+=32) invalid |= !(measured[i]>0.0) || !isfinite(measured[i]);
    if (__any_sync(0xffffffff,invalid)) return Real(INFINITY);
    Real chi2 = Real(0.0);
    for (int i = threadIdx.x & 31; i < count; i += 32) {
        Real current = evaluateJFMCurrent_d(model, Real(voltages[i]), params, Real(layout.T));
        Real r = Real(1.0) - log(current) / log(Real(measured[i]));
        chi2 += (!(measured[i] > 0.0) || !(current > Real(0.0)) || !isfinite(r)) ? Real(INFINITY) : r*r;
    }
    for (int offset=16; offset; offset/=2) chi2 += __shfl_down_sync(0xffffffff, chi2, offset);
    return __shfl_sync(0xffffffff, chi2, 0);
'''+s[end:]
    header='''
struct Vertices {
    Real (*data)[9][32];
    struct Row { Real (*data)[9][32]; int v, lane; __device__ Real& operator[](int j) const { return data[j][v][lane]; } };
    __device__ Row operator[](int v) { return {data,v,int(threadIdx.x & 31)}; }
};
'''
    text+=f'\nnamespace {ns} {{\nusing Real={scalar};\n'+header+s+'\n}\n' 
(out/'variants.cuh').write_text(text,encoding='utf-8')
(out/'source.sha256').write_text(hashlib.sha256(src.encode()).hexdigest()+' gpu_backend.cu\n')
print('Generated variants; baseline remains #include of JFM gpu_backend.cu')
engine=(jfm.parent/'JFMFitEngine.cpp').read_text(encoding='utf-8')
(out/'engine.inc').write_text(engine.replace('#include "Core/dspch.hpp"',''),encoding='utf-8')
