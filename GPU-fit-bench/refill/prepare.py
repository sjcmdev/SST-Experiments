"""Expose round boundaries in the existing LM; fail if its source shape changes."""
from pathlib import Path
import hashlib
import sys

HERE = Path(__file__).resolve().parent
source = (HERE/'../lm/variants.cuh').read_text()
begin = source.index('HD inline Result fit_variant(')
end = source.index('HD inline void sane_layout', begin)
fn = source[begin:end]
loop = fn[fn.index(' for(int it=0;it<limit;++it)'):fn.rindex(' out.gradient=gradient')]

def once(text, old, new):
    assert text.count(old) == 1, (old, text.count(old))
    return text.replace(old, new)

loop = once(loop, 'for(int it=0;it<limit;++it)', 'for(int it=s.next;it<limit && it<end;++it)')
loop = once(loop, 'out.iterations=it+1;', 's.next=it+1;out.iterations=it+1;')
loop = once(loop, '{out.status=1;break;}', '{out.status=1;s.done=true;break;}')
loop = once(loop, 'out.status=1;return out;', 'out.status=1;s.done=true;return;')
loop = once(loop, 'if(!accepted){out.status=', 'if(!accepted){s.done=true;out.status=')
header = '''// Generated from lm/variants.cuh by prepare.py; do not edit.
#pragma once
#include "../lm/variants.cuh"
namespace refill {
using namespace lm;
struct State {
 Result out;
 double mu=1e-3,h[64]={},g[8]={},scale[8]={};
 int polish_steps=0,next=0,rounds=0;
 bool done=false;
};
HD inline State initialize(GpuModelType model,const GpuParamLayout& l,const double* initial,const double* v,const double* y,int count) {
 State s;
 for(int j=0;j<l.n_free;++j)s.out.p[j]=initial[j];
 s.out.chi=objective(model,l,s.out.p,v,y,count,s.h,s.g,true,true);
 if(!isfinite(s.out.chi)){s.out.status=2;s.done=true;}
 return s;
}
HD inline void advance(State& s,GpuModelType model,const GpuParamLayout& l,const double* v,const double* y,int count,int budget,int limit=300) {
 if(s.done)return;
 constexpr int flags=425;
 constexpr bool shared=true;
 auto& out=s.out;auto& mu=s.mu;auto& h=s.h;auto& g=s.g;auto& scale=s.scale;auto& polish_steps=s.polish_steps;
 int end=s.next+budget;++s.rounds;
'''
footer = ''' if(s.next>=limit)s.done=true;
 if(s.done)out.gradient=gradient(l,out.p,out.chi,h,g);
}
}
'''
dest = Path(sys.argv[1])
dest.mkdir(parents=True, exist_ok=True)
(dest/'resumable.cuh').write_text(header+loop+footer)
(dest/'lm-source.sha256').write_text(hashlib.sha256(source.encode()).hexdigest()+'  lm/variants.cuh\n')

# Host-only observation keeps the reference arithmetic and records every retry.
observed = once(fn, 'HD inline Result fit_variant(', 'inline Result observed_fit(')
observed = once(observed, 'int flags,int limit=300)', 'int flags,int limit,std::vector<Trace>* trace=nullptr,int policy=0)')
observed = once(observed, 'out.iterations=it+1;out.gradient=gradient(l,out.p,out.chi,h,g);',
    'out.iterations=it+1;out.gradient=gradient(l,out.p,out.chi,h,g);\n'
    '  Trace entry{}; Observer observation(trace,entry,out,mu);\n'
    '  if(policy==1 && out.gradient<=gtol){out.status=1;break;}')
observed = once(observed, 'double a[64]={},b[8],candidate[8];', '++entry.trials; double a[64]={},b[8],candidate[8];')
observed = once(observed, 'if(!solve(a,b,l.n_free)){', 'if(!solve(a,b,l.n_free)){++entry.solve_failed;')
observed = once(observed, 'candidate[j]=fmin(fmax(p,l.min_bounds[j]),l.max_bounds[j]);',
    'candidate[j]=fmin(fmax(p,l.min_bounds[j]),l.max_bounds[j]);\n'
    '    if(candidate[j]!=p)entry.clipped|=1<<j;')
observed = once(observed, 'double candidate_gradient=flags&TIGHT?', 'if(!isfinite(chi))++entry.invalid;\n   double candidate_gradient=flags&TIGHT?')
observed = once(observed, 'accepted=true;break;', 'accepted=true;entry.accepted=1;break;')
observed = once(observed, 'mu*=flags&DELAY?2:10;\n  }', '++entry.rejected;mu*=flags&DELAY?2:10;\n  }')
observed = once(observed, 'scale[j]=(flags&(LOG|CONDUCTANCE))?fmax(scale[j],norm):norm;',
    'scale[j]=policy==2?norm:(flags&(LOG|CONDUCTANCE))?fmax(scale[j],norm):norm;')
(dest/'observed.cuh').write_text('''// Generated host-only trace of the original solver; do not edit.
#pragma once
namespace longfit {
struct Trace {
 double p[8],mu_begin,mu_end,chi,gradient,relative_change,step;
 int iteration,status,trials,rejected,solve_failed,invalid,clipped,accepted;
};
static_assert(sizeof(Trace)==144);
struct Observer {
 std::vector<Trace>* rows;Trace& row;Result& out;double& mu;
 Observer(std::vector<Trace>* rows,Trace& row,Result& out,double& mu):rows(rows),row(row),out(out),mu(mu){row.mu_begin=mu;}
 ~Observer(){if(rows){for(int j=0;j<8;++j)row.p[j]=out.p[j];row.mu_end=mu;row.chi=out.chi;row.gradient=out.gradient;row.relative_change=out.relative_change;row.step=out.step;row.iteration=out.iterations;row.status=out.status;rows->push_back(row);}}
};
'''+observed+'\n}\n')

policy = once(fn, 'HD inline Result fit_variant(', 'HD inline Result policy_fit(')
policy = once(policy, 'int flags,int limit=300)', 'int flags,int limit=300,int policy=0)')
policy = once(policy, 'double target=flags&TIGHT?1e-13:gtol;',
    'if(policy==1 && out.gradient<=gtol){out.status=1;break;}\n  double target=flags&TIGHT?1e-13:gtol;')
policy = once(policy, 'scale[j]=(flags&(LOG|CONDUCTANCE))?fmax(scale[j],norm):norm;',
    'scale[j]=policy==2?norm:(flags&(LOG|CONDUCTANCE))?fmax(scale[j],norm):norm;')
(dest/'policy.cuh').write_text('// Generated experimental policies; the reference stays flags=425, policy=0.\n#pragma once\nnamespace longfit {\n'+policy+'\n}\n')
