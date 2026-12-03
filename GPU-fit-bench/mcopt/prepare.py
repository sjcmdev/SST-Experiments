"""Reuse refill's exact-replacement approach on the unchanged product LM425."""
from pathlib import Path
import sys

dest, source = map(Path, sys.argv[1:])
s = source.read_text()
fn = s[s.index('JFM_HD inline Result fit_variant('):s.rindex('\n}')]
loop = fn[fn.index(' for(int it=0;it<limit;++it)'):fn.rindex(' out.gradient=gradient')]
for old, new in [
    ('for(int it=0;it<limit;++it)', 'for(int it=s.next;it<limit && it<end;++it)'),
    ('out.iterations=it+1;', 's.next=it+1;out.iterations=it+1;'),
    ('{out.status=1;break;}', '{out.status=1;s.done=true;break;}'),
    ('out.status=1;return out;', 'out.status=1;s.done=true;return;'),
    ('if(!accepted){out.status=', 'if(!accepted){s.done=true;out.status=')]:
    assert loop.count(old) == 1, (old, loop.count(old))
    loop = loop.replace(old, new)
text = '''// Generated from read-only product LM425. No stopping-policy change.
#pragma once
#include "lm_policy425.hpp"
namespace mc {
using namespace lm;
struct State {
 Result out;
 double mu=1e-3,h[64]={},g[8]={},scale[8]={};
 int polish_steps=0,next=0;
 bool done=false;
};
JFM_HD inline State initialize(GpuModelType model,const GpuParamLayout& l,const double* initial,const double* v,const double* y,int count) {
 State s;for(int j=0;j<l.n_free;++j)s.out.p[j]=initial[j];
 s.out.chi=objective(model,l,s.out.p,v,y,count,s.h,s.g,true,true);
 if(!isfinite(s.out.chi)){s.out.status=2;s.done=true;}return s;
}
JFM_HD inline void advance(State& s,GpuModelType model,const GpuParamLayout& l,const double* v,const double* y,int count,int budget,int limit=300) {
 if(s.done)return;
 constexpr bool shared=true;
 auto& out=s.out;auto& mu=s.mu;auto& h=s.h;auto& g=s.g;auto& scale=s.scale;auto& polish_steps=s.polish_steps;
 int end=s.next+budget;
''' + loop + ''' if(s.next>=limit)s.done=true;
 if(s.done)out.gradient=gradient(l,out.p,out.chi,h,g);
}
}
'''
dest.mkdir(parents=True, exist_ok=True)
p = dest/'resumable.hpp'
if not p.exists() or p.read_text() != text:
    p.write_text(text)
policy=source.with_name('fit_solver.hpp').read_text()
begin=policy.index('    if (!useLm || out.result.status != 1)')
end=policy.index('\n}\n\ninline const char* stopReason',begin)
tail=policy[begin:end]
assert tail.endswith('    return out;')
completion='''// Generated verbatim production fallback, polish and flat classification.
#pragma once
#include "fit_solver.hpp"
namespace mc {
JFM_HD inline lm::FitOutcome finish_from_lm(lm::Result result,GpuModelType model,const GpuParamLayout& l,GpuNmConfig config,const double* v,const double* y,int count,uint64_t seed,int sample) {
 using namespace lm;FitOutcome out;out.result=result;out.lm_status=result.status;
 constexpr bool useLm=true;constexpr double perturbPercent=5;
'''+tail+'''\n}
}
'''
q=dest/'completion.hpp'
if not q.exists() or q.read_text()!=completion:q.write_text(completion)
