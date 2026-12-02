"""Offline G7 diagnostics and finite oversampling gates; no build/GPU lock."""
from pathlib import Path
import csv
import importlib.util
import json
import sys
sys.dont_write_bytecode = True
import numpy as np
from scipy.stats import spearmanr, ks_2samp

HERE = Path(__file__).resolve().parent
def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    result = importlib.util.module_from_spec(spec); spec.loader.exec_module(result)
    return result
base = module('refill_analysis', HERE/'analyze.py')
physics = module('lm_analysis', HERE/'../lm/analyze_gpu3b.py')
TRACE = np.dtype([(name, '<f8', 8) if name == 'p' else (name, '<f8') for name in
                  ('p','mu_begin','mu_end','chi','gradient','relative_change','step')]+
                 [(name,'<i4') for name in ('iteration','status','trials','rejected','solve_failed','invalid','clipped','accepted')])
assert TRACE.itemsize == 144

def write(path, value):
    def clean(x):
        if isinstance(x, dict): return {str(k):clean(v) for k,v in x.items()}
        if isinstance(x, (list,tuple)): return [clean(v) for v in x]
        if isinstance(x, np.ndarray): return clean(x.tolist())
        if isinstance(x, np.generic): return clean(x.item())
        if isinstance(x, float) and not np.isfinite(x): return None
        return x
    path.write_text(json.dumps(clean(value),indent=2,allow_nan=False),encoding='utf-8')

def diagnostics(directory, case, N=20000):
    request=json.loads(case.read_text())['request']; free=request['free_to_total']; d=len(free)
    a=base.load(directory/'cpu.bin'); total=len(a); nominal=np.array(request['fixed_values'])
    y=np.memmap(directory/'y.bin',dtype='<f8',mode='r',shape=(total,len(request['voltages_V'])))
    traces=np.memmap(directory/'trace.bin',dtype=TRACE,mode='r')
    offsets=np.fromfile(directory/'trace-offsets.bin',dtype='<u8').astype(np.int64)
    initial=np.fromfile(directory/'initial.bin',dtype='<f8').reshape(total,8)
    assert len(offsets)==total+1 and offsets[-1]==len(traces)
    p=np.broadcast_to(nominal,(total,7)).copy();p[:,free]=a['p'][:,:d]
    arrays={name:[] for name in ('singular_raw','singular_relative','weakest_relative','active_bound','noise_mean','noise_std','noise_lag1','min_current','min_abs_u','min_L','max_L','cancellation_ratio')}
    voltage=np.array(request['voltages_V']); ideal=np.array(request['ideal_current_A'])
    noise=json.loads((directory/'diagnostic.json').read_text())['noise_percent']/100
    for first in range(0,total,256):
        last=min(first+256,total);q=p[first:last]
        value,jac=physics.model_jac(q,voltage,request['T_K'],request['model'])
        residual=-np.log1p((value-y[first:last])/y[first:last])/np.log(y[first:last])
        J=-jac[:,:,free]/value[:,:,None]/np.log(y[first:last])[:,:,None]
        scale=np.maximum(np.abs(q[:,free]),np.abs(nominal[free])*1e-12)
        for j,k in enumerate(free):
            if k==6:scale[:,j]=max(abs(nominal[k]),1e-12)
            if k==2:scale[:,j]=np.where(abs(q[:,k])<abs(nominal[k])*1e-6,abs(nominal[k]),scale[:,j])
        singular=np.linalg.svd(J,compute_uv=False)
        _,relative,vectors=np.linalg.svd(J*scale[:,None,:],full_matrices=False)
        gradient=np.einsum('bij,bi->bj',J,residual)
        bound=np.zeros((len(q),d),bool)
        for j,k in enumerate(free):bound[:,j]=((q[:,k]<=request['min_bounds'][j])&(gradient[:,j]>0))|((q[:,k]>=request['max_bounds'][j])&(gradient[:,j]<0))
        z=(y[first:last]-ideal)/(ideal*noise)
        centered=z-z.mean(axis=1,keepdims=True)
        # Reuse the same Lambert-W expression as the existing independent analysis.
        L=np.log(q[:,0,None])+np.log(np.maximum(q[:,2,None],1e-300))-np.log(q[:,1,None]*physics.K*request['T_K'])+voltage/(q[:,1,None]*physics.K*request['T_K'])
        w=physics.wrightomega(L);diode=q[:,1,None]*physics.K*request['T_K']/np.maximum(q[:,2,None],1e-300)*w
        u=voltage-q[:,2,None]*diode
        shunt=u/q[:,3,None];nonlinear=u**q[:,4,None]/q[:,5,None] if request['model'] in (8,9) else 0
        magnitude=np.abs(diode)+np.abs(shunt)+np.abs(nonlinear)+(np.abs(q[:,6,None]) if request['model']==9 else 0)
        values=(singular,relative,vectors[:,-1],bound,z.mean(axis=1),z.std(axis=1,ddof=1),np.sum(centered[:,1:]*centered[:,:-1],axis=1)/np.maximum(np.sum(centered**2,axis=1),1e-300),value.min(axis=1),np.abs(u).min(axis=1),L.min(axis=1),L.max(axis=1),(np.abs(value)/np.maximum(magnitude,1e-300)).min(axis=1))
        for key,val in zip(arrays,values):arrays[key].append(val)
    data={key:np.concatenate(rows) for key,rows in arrays.items()}
    sums={key:np.zeros(total,dtype=np.int32) for key in ('trials','rejected','solve_failed','invalid','clipped','stationary_outer')}
    last_move=np.zeros((total,d));first_gradient=np.full(total,np.nan)
    for i in range(total):
        t=traces[offsets[i]:offsets[i+1]]
        for key in ('trials','rejected','solve_failed','invalid'):sums[key][i]=t[key].sum()
        sums['clipped'][i]=np.count_nonzero(t['clipped']);sums['stationary_outer'][i]=np.count_nonzero(t['gradient']<=1e-8)
        if len(t):
            first_gradient[i]=t['gradient'][0]
            before=np.vstack([initial[i,:d],t['p'][:-1,:d]])
            moves=np.abs(t['p'][:,:d]-before)/np.maximum(np.maximum(np.abs(before),np.abs(nominal[free])),1e-30)
            for j in range(d):
                changed=np.flatnonzero(moves[:,j]>1e-9);last_move[i,j]=(changed[-1]+1) if len(changed) else 0
    data.update(sums,initial=initial,p=a['p'],iterations=a['iterations'],status=a['status'],chi=a['chi'],last_move=last_move,first_gradient=first_gradient)
    data['flat']=data['singular_relative'][:,-1]<data['singular_relative'][:,0]*1e-8
    data['condition_JtJ']=(data['singular_raw'][:,0]/np.maximum(data['singular_raw'][:,-1],1e-300))**2
    sigma=np.std(a['p'][:N,:d],axis=0,ddof=1)
    data['distance_start_solution_sigma']=np.linalg.norm((initial[:,:d]-a['p'][:,:d])/np.maximum(sigma,1e-300),axis=1)
    data['distance_start_solution_relative']=np.max(np.abs(initial[:,:d]-a['p'][:,:d])/np.maximum(np.abs(nominal[free]),1e-30),axis=1)
    data['slow']=a['iterations']>np.quantile(a['iterations'][:N],.95)
    np.savez_compressed(directory/'samples.npz',**data)
    population=np.arange(total)<N;slow=data['slow']&population
    correlations=[]
    for j,k in enumerate(free):
        rho,pvalue=spearmanr(a['iterations'][:N],a['p'][:N,j])
        correlations.append(dict(parameter=base.FIELDS[k],rho=rho,p=pvalue,slow_median=np.median(a['p'][slow,j]),all_median=np.median(a['p'][:N,j])))
    masks=dict(flat=data['flat'],active_bound=data['active_bound'].any(axis=1),invalid_trials=data['invalid']>0,linear_solve_failure=data['solve_failed']>0,clipped_steps=data['clipped']>0,stationarity_polish=data['stationary_outer']>=8,lambert_low=data['min_L']<-40,lambert_transition=(data['min_L']<=1)&(data['max_L']>=1),near_zero_u=data['min_abs_u']<1e-8,near_zero_current=data['min_current']<1e-10,cancellation=data['cancellation_ratio']<1e-4)
    result=dict(N=N,draws=total,case=case.stem,noise_percent=noise*100,converged=int(np.count_nonzero(a['status'][:N]==1)),slow_count=int(slow.sum()),iteration_quantiles=np.quantile(a['iterations'][:N],[.5,.95,.99,1]),iteration_histogram=dict(zip(*np.unique(a['iterations'][:N],return_counts=True))),features={key:dict(all_pct=100*np.mean(mask[:N]),slow_pct=100*np.mean(mask[slow]) if slow.any() else None,iteration_rho=spearmanr(a['iterations'][:N],mask[:N]).statistic if np.unique(mask[:N]).size>1 else None) for key,mask in masks.items()},parameter_iteration_correlations=correlations,condition_JtJ_quantiles=np.quantile(data['condition_JtJ'][:N],[.5,.95,1]),rejection_quantiles=np.quantile(data['rejected'][:N],[.5,.95,.99,1]),last_moving_parameters={base.FIELDS[k]:int(np.count_nonzero((last_move[slow,j]==last_move[slow].max(axis=1))&(last_move[slow,j]>0))) for j,k in enumerate(free)},noise_correlations={key:spearmanr(a['iterations'][:N],data[key][:N]).statistic for key in ('noise_mean','noise_std','noise_lag1','distance_start_solution_sigma')})
    write(directory/'summary.json',result)
    return result

def oversample(reference, trial, finished, free, N=20000):
    eligible=np.flatnonzero((trial['status']==1)&(finished>0))
    if len(eligible)<N:return dict(enough=False,eligible=len(eligible),missing=N-len(eligible),passed=False)
    ids=eligible[np.argsort(finished[eligible],kind='stable')[:N]]
    result=base.gate(reference[:N],trial[ids],free)
    # Also compare the selected population with all draws taken to their own end.
    result['all_draws_gate']=base.gate(reference,trial[ids],free)
    result.update(enough=True,eligible=len(eligible),retained_ids=ids,discarded=len(trial)-N,completion_ns=int(finished[ids].max()-finished[eligible].min()))
    return result

def selfcheck():
    base.selfcheck()
    a=np.zeros(24000,dtype=base.RESULT);a['p'][:,0]=np.arange(len(a));a['status']=1;a['chi']=1
    t=np.arange(1,len(a)+1,dtype=np.uint64)
    g=oversample(a,a,t,[0]);assert g['enough'] and np.array_equal(g['retained_ids'],np.arange(20000))
    b=a.copy();b['status'][:5000]=0;assert not oversample(a,b,t,[0])['enough']
    reverse=t[::-1].copy();assert not oversample(a,a,reverse,[0])['passed']
    print('PASS finite oversampling: deterministic ordering, shortage, selection bias')

if __name__=='__main__':
    if sys.argv[1]=='--self-check':selfcheck()
    else:diagnostics(Path(sys.argv[1]),Path(sys.argv[2]))
