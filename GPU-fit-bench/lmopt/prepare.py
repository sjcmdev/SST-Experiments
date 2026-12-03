"""Generate isolated policies from the read-only product; refuse source drift."""
from pathlib import Path
import sys

dest, analysis = map(Path, sys.argv[1:])
source = (analysis/'Solver/solver/lm_policy425.hpp').read_text()
fn = source[source.index('JFM_HD inline Result fit_variant('):source.rindex('\n}')]
assert fn.count('double target=1e-13;') == 1
fn = fn.replace('JFM_HD inline Result fit_variant(', 'inline Result experiment(')
fn = fn.replace('int limit=300)', 'int limit, Context& ctx)')
fn = fn.replace('objective(model,', 'ctx.eval(model,')
fn = fn.replace('double target=1e-13;', 'if(ctx.method==1 && out.gradient<=gtol && !ctx.cert_attempt && ctx.certify(model,l,out.p,v,y,count,out.chi)){out.status=1;break;}\n  double target=1e-13;')
fn = fn.replace('double a[64]={},b[8],candidate[8];', '++ctx.trials; double a[64]={},b[8],candidate[8];')
fn = fn.replace('if(!solve(a,b,l.n_free)){mu*=2;continue;}', 'if(!solve(a,b,l.n_free)){++ctx.failed;mu*=2;continue;}')
fn = fn.replace('mu*=2;\n  }', '++ctx.rejected;mu*=2;\n  }')
fit = (analysis/'Solver/solver/fit_solver.hpp').read_text()
fit = fit[fit.index('JFM_HD inline FitOutcome fitSample('):fit.index('\ninline const char* stopReason')]
fit = fit.replace('JFM_HD inline FitOutcome fitSample(', 'inline FitOutcome candidateSample(')
fit = fit.replace('bool useLm)', 'bool useLm, int method)')
assert fit.count('fit_variant(') == 2
fit = fit.replace('fit_variant(', 'dispatch(method,')
dest.mkdir(parents=True, exist_ok=True)
for name, text in [('experiment.hpp', fn), ('candidate_sample.hpp', fit)]:
    target = dest/name
    text = '// Generated from read-only jfmarr1.\n'+text+'\n'
    if not target.exists() or target.read_text() != text: target.write_text(text)
