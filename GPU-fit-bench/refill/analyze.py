"""Offline statistical gate and scheduling diagnostics; never holds a GPU lock."""
import csv
import importlib.util
import json
from pathlib import Path
import sys
sys.dont_write_bytecode = True
import numpy as np
from scipy.stats import ks_2samp, mannwhitneyu

HERE = Path(__file__).resolve().parent
RUN = HERE.parents[2]/'tools/agents/runs/gpurefill2'
FIELDS = ['I0_A','A','Rs_ohm','Rsh_ohm','alpha','Rsh2_V_pow_alpha_per_A','Iph_A']
RESULT = np.dtype([('p','<f8',8),('chi','<f8'),('gradient','<f8'),('relative_change','<f8'),('step','<f8'),('iterations','<i4'),('status','<i4')])
assert RESULT.itemsize == 104

def load(path):
    result = np.fromfile(path, dtype=RESULT)
    if not len(result):
        raise ValueError(f'empty results: {path}')
    return result

def gate(a, b, free):
    fa = np.isfinite(a['p'][:, :len(free)]).all(axis=1)&np.isfinite(a['chi'])
    fb = np.isfinite(b['p'][:, :len(free)]).all(axis=1)&np.isfinite(b['chi'])
    parameters = []
    for j,k in enumerate(free):
        x,y = a['p'][fa,j],b['p'][fb,j]
        sigma = float(np.std(x, ddof=1))
        sigma_trial = float(np.std(y, ddof=1))
        qa,qb = np.quantile(x,[.05,.5,.95]),np.quantile(y,[.05,.5,.95])
        shift = np.abs(qb-qa)/sigma if sigma else np.where(qa==qb,0.,np.inf)
        ks = ks_2samp(x,y,method='asymp')
        parameters.append(dict(parameter=FIELDS[k],sigma_cpu=sigma,sigma_trial=sigma_trial,sigma_ratio=sigma_trial/sigma if sigma else None,cpu_quantiles=qa.tolist(),trial_quantiles=qb.tolist(),shift_sigma=shift.tolist(),D=float(ks.statistic),p=float(ks.pvalue),passed=bool(np.all(shift<=.1) and ks.pvalue>=.01)))
    convergence_delta = float(np.mean(b['status']==1)-np.mean(a['status']==1))
    # Compare the exact 0.5 pp boundary without subtracting rounded fractions.
    convergence_ok=(int(np.count_nonzero(a['status']==1))*len(b)-int(np.count_nonzero(b['status']==1))*len(a))*200<=len(a)*len(b)
    return dict(parameters=parameters,finite_cpu=int(fa.sum()),finite_trial=int(fb.sum()),cpu_converged=float(np.mean(a['status']==1)),trial_converged=float(np.mean(b['status']==1)),convergence_delta_pp=convergence_delta*100,passed=bool(all(p['passed'] for p in parameters) and fb.mean()>=fa.mean() and convergence_ok))

def parity(a,b,nominal,free):
    assert len(a)==len(b)
    bits_a=a.view(np.uint8).reshape(len(a),104)
    bits_b=b.view(np.uint8).reshape(len(b),104)
    bound=1e-12*np.maximum(np.maximum(np.abs(a['p'][:,:len(free)]),np.abs(np.array(nominal)[free])),1e-30)
    delta=np.abs(b['p'][:,:len(free)]-a['p'][:,:len(free)])
    return dict(bitwise_mismatches=int(np.any(bits_a!=bits_b,axis=1).sum()),parameter_tolerance_failures=int(np.any(delta>bound,axis=1).sum()),status_mismatches=int(np.count_nonzero(a['status']!=b['status'])),objective_tolerance_failures=int(np.count_nonzero(np.abs(a['chi']-b['chi'])>1e-12*np.maximum(np.abs(a['chi']),1e-300))))

def timing(rows):
    result={}
    grouped={}
    for row in rows:
        grouped.setdefault(row['variant'],[]).append(row)
    base=np.array([r['wall_ms'] for r in grouped.get('baseline',[])])
    for name,group in grouped.items():
        values=np.array([r['wall_ms'] for r in group])
        cv=float(np.std(values,ddof=1)/np.mean(values)) if len(values)>1 else None
        median=float(np.median(values))
        p=float(mannwhitneyu(base,values,alternative='two-sided').pvalue) if len(base)>=5 and len(values)>=5 else None
        delta=1-median/np.median(base) if len(base) else None
        base_cv=float(np.std(base,ddof=1)/np.mean(base)) if len(base)>1 else 0.
        threshold=max(.05,3*max(cv or 0,base_cv))
        result[name]=dict(median_ms=median,iqr_ms=float(np.subtract(*np.quantile(values,[.75,.25]))),cv=cv,n=len(values),kernel_ms=float(np.median([r['kernel_ms'] for r in group])),compact_ms=float(np.median([r['compact_ms'] for r in group])),cpu_ms=float(np.median([r['cpu_ms'] for r in group])),handoff=group[0]['handoff'],draws=group[0]['draws'],dropped=group[0]['dropped'],converged=group[0]['converged'],vs_baseline_delta=delta,MW_p=p,decision_threshold=threshold,faster_candidate=bool(delta is not None and delta>threshold and p is not None and p<.05))
    return result

def diagnostics(a,cycles):
    iterations=a['iterations']
    padded=np.pad(iterations,(0,(-len(a))%32)).reshape(-1,32)
    issued=int(np.sum(np.max(padded,axis=1))*32)
    order=np.argsort(cycles,kind='stable')[::-1]
    return dict(iteration_histogram={str(int(k)):int(v) for k,v in zip(*np.unique(iterations,return_counts=True))},iteration_quantiles=np.quantile(iterations,[0,.5,.9,.95,.99,1]).tolist(),iteration_lane_utilization_proxy=float(iterations.sum()/issued),cycle_work_tail_share={str(p):float(cycles[order[:int(np.ceil(len(a)*p/100))]].sum()/cycles.sum()) for p in (1,5,10)},baseline_round_active_fraction={str(K):[float(np.mean(iterations>offset)) for offset in range(0,int(iterations.max()),K)] for K in (4,8,16,32,64)},note='Iteration masks/cycle shares are software work proxies, not NCU hardware branch efficiency or exclusive wall time.')

def flat_flags(a,request,y,details=False):
    spec=importlib.util.spec_from_file_location('existing_lm_analysis',HERE/'../lm/analyze_gpu3b.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    fields=[(FIELDS[k],float) for k in request['free_to_total']]+[('chi2',float),('cpu_chi2',float)]
    rows=np.zeros(len(a),dtype=fields)
    for j,k in enumerate(request['free_to_total']):rows[FIELDS[k]]=a['p'][:,j]
    rows['chi2']=rows['cpu_chi2']=a['chi']
    result=module.diagnose(rows,request,y,False)
    return result if details else result['flat']

def analyze(directory,case_path):
    identity=json.loads((directory/'identity.json').read_text())
    request=json.loads(case_path.read_text())['request']
    free=request['free_to_total']
    output=dict(identity=identity,timing=timing(json.loads((directory/'timings.json').read_text())),gates={},parity={})
    baseline=load(directory/'baseline.bin') if (directory/'baseline.bin').exists() else None
    cpu=load(directory/'cpu.bin') if (directory/'cpu.bin').exists() else None
    for path in directory.glob('*.bin'):
        if path.stem=='y' or path.stem.endswith(('-ids','-cycles')) or not path.stat().st_size:continue
        rows=load(path)
        if cpu is not None:output['gates'][path.stem]=gate(cpu,rows,free)
        if baseline is not None and len(rows)==len(baseline) and path.stem not in ('drop','profile'):
            output['parity'][path.stem]=parity(baseline,rows,request['fixed_values'],free)
        if baseline is not None and path.stem=='drop':
            ids=np.fromfile(directory/'drop-ids.bin',dtype='<i4');paired=ids<len(baseline)
            output['parity']['drop_retained']=parity(baseline[ids[paired]],rows[paired],request['fixed_values'],free)
    if (directory/'profile-cycles.bin').exists():
        output['diagnostics']=diagnostics(load(directory/'profile.bin'),np.fromfile(directory/'profile-cycles.bin',dtype='<u8'))
    (directory/'analysis.json').write_text(json.dumps(output,indent=2,allow_nan=False))
    return output

def selfcheck():
    a=np.zeros(20000,dtype=RESULT);a['p'][:]=np.linspace(1,10,len(a))[:,None];a['chi']=1;a['status']=1
    assert gate(a,a,[3])['passed']
    assert gate(a,a,[3])['parameters'][0]['sigma_ratio']==1
    shifted=a.copy();shifted['p']+=1
    assert not gate(a,shifted,[3])['passed']
    truncated=a[a['p'][:,0]<9]
    assert not gate(a,truncated,[3])['passed']
    failed=a.copy();failed['status'][:101]=0
    assert not gate(a,failed,[3])['passed']
    boundary=a.copy();boundary['status'][:100]=0
    assert gate(a,boundary,[3])['passed']
    assert parity(a,a,[1]*7,[3])['bitwise_mismatches']==0
    print('PASS: identical, shifted, selected and convergence-loss distributions')

if __name__=='__main__':
    if sys.argv[1]=='--self-check':selfcheck()
    else:analyze(Path(sys.argv[1]),Path(sys.argv[2]))
