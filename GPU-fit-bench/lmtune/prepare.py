"""Instrument the read-only product LM425; exact replacements fail on source drift."""
from pathlib import Path
import hashlib
import sys

dest, analysis = map(Path, sys.argv[1:])
source = (analysis/'Solver/solver/lm_policy425.hpp').read_text()
fn = source[source.index('JFM_HD inline Result fit_variant('):source.rindex('\n}')]
def once(old, new):
    global fn
    assert fn.count(old) == 1, (old, fn.count(old))
    fn = fn.replace(old, new)
once('JFM_HD inline Result fit_variant(', 'inline Result experiment(')
once('int limit=300)', 'int limit, Context& ctx)')
fn = fn.replace('objective(model,', 'ctx.eval(model,')
once('out.gradient=gradient(l,out.p,out.chi,h,g);\n  double target',
     'out.gradient=gradient(l,out.p,out.chi,h,g);\n  if(ctx.method==12 && out.gradient<=gtol){out.status=1;break;}\n  double target')
once('scale[j]=fmax(scale[j],norm);', 'scale[j]=ctx.method==10?norm:fmax(scale[j],norm);')
fn = fn.replace('(l.free_to_total[j]==3||l.free_to_total[j]==5)', '(ctx.method!=11 && (l.free_to_total[j]==3||l.free_to_total[j]==5))')
fn = fn.replace('(l.free_to_total[j]==0||l.free_to_total[j]==2)', '((l.free_to_total[j]==0||l.free_to_total[j]==2)||(ctx.method==11&&(l.free_to_total[j]==3||l.free_to_total[j]==5)))')
once('double a[64]={},b[8],candidate[8];', '++ctx.trials; double a[64]={},b[8],candidate[8];')
once('if(!solve(a,b,l.n_free)){mu*=2;continue;}',
     'if(!solve(a,b,l.n_free)){++ctx.failed;mu*=2;continue;}\n   ctx.modify(model,l,out.p,v,y,count,h,g,chain,scale,mu,b,retry);')
once('double chi=ctx.eval(model,l,candidate,v,y,count,ch,cg,true,shared);',
     'double chi=ctx.eval(model,l,candidate,v,y,count,ch,cg,true,shared);\n   if(ctx.method==7)ctx.line(model,l,out.p,candidate,v,y,count,out.chi,chi,ch,cg);')
once('out.chi=chi;mu=fmax(mu/(10),1e-15);accepted=true;break;',
     'ctx.success(l,out.p,candidate,chain,scale,b,h,g,out.chi,chi,mu);\n    out.chi=chi;accepted=true;break;')
# success needs old point, H and g, before the original assignment loop.
once('for(int j=0;j<l.n_free;++j) {\n     out.p[j]=candidate[j];',
     'ctx.success(l,out.p,candidate,chain,scale,b,h,g,out.chi,chi,mu);\n    for(int j=0;j<l.n_free;++j) {\n     out.p[j]=candidate[j];')
once('ctx.success(l,out.p,candidate,chain,scale,b,h,g,out.chi,chi,mu);\n    out.chi=chi;', 'out.chi=chi;')
once('mu*=2;\n  }', '++ctx.rejected;ctx.failure(mu);\n  }')
dest.mkdir(exist_ok=True, parents=True)
def write(name,text):
    path=dest/name
    if not path.exists() or path.read_text()!=text:path.write_text(text)
write('experiment.hpp','// Generated from read-only jfmarr1 LM425.\n'+fn)
write('reference.sha256',hashlib.sha256(source.encode()).hexdigest()+' lm_policy425.hpp\n')
gpu=source[source.index('JFM_HD inline Result fit_variant('):source.rindex('\n}')]
gpu=gpu.replace('Result fit_variant(', 'Result gpu_stationarity(')
assert gpu.count('double target=1e-13;')==1
gpu=gpu.replace('double target=1e-13;','if(out.gradient<=gtol){out.status=1;break;}\n  double target=1e-13;')
write('gpu_stationarity.hpp','// Generated early stop from product LM425.\nnamespace lm {\n'+gpu+'\n}\n')
