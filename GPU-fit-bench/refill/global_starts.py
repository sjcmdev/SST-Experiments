"""Conditional global start generators, followed only by the unchanged LM 425."""
from pathlib import Path
import json
import hashlib
import sys
import time
import warnings
sys.dont_write_bytecode=True
import numpy as np
from scipy.optimize import dual_annealing, differential_evolution
import longfit_analysis as analysis
import longfit_campaign as campaign

RUN=campaign.RUN
sys.path.insert(0,str(RUN/'deps'))
import cma
sys.path.insert(0,str(campaign.HERE.parents[2]/'SST-Prototypes/Prototypes/JFM/python'))
from jfm_prefit.cpp_adapter import prefit_characteristic, auto_prefit_characteristic
PARAMS=['I0','A','Rs','Rsh','alpha','Rsh2','I_ph']

def objective(request,y):
    free=request['free_to_total'];nominal=np.array(request['fixed_values']);v=np.array(request['voltages_V'])
    low=np.array(request['min_bounds']);high=np.array(request['max_bounds'])
    # Search all physical bounds in log coordinates for positive parameters.
    logs=np.array([k in (0,2,3,5) for k in free]);floor=np.maximum(np.abs(nominal[free])*1e-12,1e-30)
    left=np.where(logs,np.log(np.maximum(low+floor,1e-300)),low)
    right=np.where(logs,np.log(np.maximum(high+floor,1e-300)),high)
    def decode(z):
        z=left+np.clip(z,0,1)*(right-left)
        return np.clip(np.where(logs,np.exp(np.minimum(z,700))-floor,z),low,high)
    def encode(p):
        x=np.where(logs,np.log(np.maximum(p+floor,1e-300)),p)
        return np.clip((x-left)/(right-left),0,1)
    def evaluate(z):
        p=nominal.copy();p[free]=decode(z)
        with np.errstate(all='ignore'):
            value,_=analysis.physics.model_jac(p[None,:],v,request['T_K'],request['model'])
            residual=-np.log1p((value[0]-y)/y)/np.log(y)
            chi=float(residual@residual)
        return chi if np.isfinite(chi) else 1e100
    return evaluate,encode,decode

def generate(method,fun,z,seed,budget=1024):
    begin=time.perf_counter();count=0
    def counted(x):
        nonlocal count
        count+=1;return fun(x)
    if method=='annealing':
        r=dual_annealing(counted,[(0,1)]*len(z),x0=z,maxfun=budget,no_local_search=True,rng=np.random.default_rng(seed));best=r.x
    elif method=='DE':
        r=differential_evolution(counted,[(0,1)]*len(z),x0=z,popsize=8,maxiter=max(1,budget//(8*len(z))-1),polish=False,tol=0,atol=0,rng=np.random.default_rng(seed));best=r.x
    elif method=='CMA-ES':
        es=cma.CMAEvolutionStrategy(np.clip(z,1e-8,1-1e-8),.2,{'bounds':[0,1],'maxfevals':budget,'verbose':-9,'verb_log':0,'seed':seed,'tolfun':0,'tolfunhist':0,'tolx':1e-12})
        while not es.stop():
            candidates=es.ask();es.tell(candidates,[counted(x) for x in candidates])
        best=es.result.xbest
    else:raise ValueError(method)
    return best,dict(evaluations=count,generator_ms=1000*(time.perf_counter()-begin),start_chi=fun(best))

def prepare():
    # Search is permitted only after an actual prefit start differs materially
    # from the fitted point or a main-MC start is shown to miss a lower minimum.
    ledger=[]
    analysis.write(RUN/'global-source-identity.json',dict(script_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),cma_version=cma.__version__,prefit_modules={name:dict(path=str(path),sha256=hashlib.sha256(path.read_bytes()).hexdigest()) for name,mod in sys.modules.copy().items() if name.startswith('jfm_prefit') and (filename:=getattr(mod,'__file__',None)) and (path:=Path(filename)).suffix=='.py'}))
    cases=[p for p in campaign.CASES if p.name.split('.')[0] in (*campaign.LEGACY,'curated_T306_6p')]
    for case in cases:
        name=case.name.split('.')[0];cell=RUN/'matrix'/f'{name}-noise5'
        if not (cell/'complete.json').exists():continue
        request=json.loads(case.read_text())['request'];free=request['free_to_total'];nominal=np.array(request['fixed_values'])
        a=analysis.base.load(cell/'cpu.bin');sample= np.load(cell/'samples.npz')
        y=np.memmap(cell/'y.bin',dtype='<f8',mode='r',shape=(len(a),len(request['voltages_V'])))
        # Worst main-MC tails are logged, even when their cause excludes globals.
        candidates=np.argsort(a['iterations'][:20000],kind='stable')[-6:]
        model='SD-RsRsh'+('-alpha-Rsh2' if len(free)>4 else '')+('-I_ph' if len(free)==7 else '')
        starts=[];ys=[];rows=[]
        for id in candidates:
            begin=time.perf_counter()
            try:
                prefit=prefit_characteristic(request['voltages_V'],y[id],request['T_K'],model,'light' if len(free)==7 else 'dark','A')
                p=np.array([prefit['parameters'][PARAMS[k]]['value'] for k in free])
                if not np.all(np.isfinite(p)):raise ValueError('nonfinite prefit start')
                p=np.clip(p,request['min_bounds'],request['max_bounds'])
                prefit_ms=1000*(time.perf_counter()-begin)
            except Exception as e:
                ledger.append(dict(case=name,sample=int(id),prefit_error=str(e)));continue
            sigma=np.std(a['p'][:20000,:len(free)],axis=0,ddof=1)
            distance=float(np.linalg.norm((p-a['p'][id,:len(free)])/np.maximum(sigma,1e-300)))
            record=dict(case=name,sample=int(id),flat=bool(sample['flat'][id]),reference_iterations=int(a['iterations'][id]),reference_chi=float(a['chi'][id]),prefit_ms=prefit_ms,prefit_distance_sigma=distance,prefit_parameters=p.tolist(),prefit_warnings=prefit['warnings'])
            check=RUN/'prefit-check'/name/f'sample{id}';check.mkdir(parents=True,exist_ok=True)
            padded=np.zeros((1,8));padded[0,:len(free)]=p
            padded.astype('<f8').tofile(check/'starts.bin');np.asarray(y[id],dtype='<f8').tofile(check/'y.bin')
            campaign.invoke(f'prefit-check-{name}-{id}',case,check,1,5,'eval')
            far=analysis.base.load(check/'fit.bin')[0]
            record['screen_LM_wall_ms']=json.loads((check/'eval.json').read_text())['wall_ms']
            record.update(prefit_LM_iterations=int(far['iterations']),prefit_LM_status=int(far['status']),prefit_LM_chi=float(far['chi']))
            bad_minimum=not np.isfinite(far['chi']) or far['chi']>a['chi'][id]*(1+1e-8)
            far_problem=bad_minimum or (not record['flat'] and (far['iterations']>a['iterations'][id]+5 or far['status']!=1))
            main_problem=far['status']==1 and (far['chi']<a['chi'][id]*(1-1e-8) or (not record['flat'] and far['iterations']+5<a['iterations'][id]))
            bad_start=far_problem or main_problem
            record.update(native_far_start_problem=bool(far_problem),native_main_start_problem=bool(main_problem),native_start_problem=bool(bad_start))
            if id==candidates[0]:
                begin=time.perf_counter()
                try:
                    auto=auto_prefit_characteristic(request['voltages_V'],y[id],request['T_K'],'A')
                    record['auto_start']=dict(wall_ms=1000*(time.perf_counter()-begin),selected=auto['selected'],reason=auto['selection_reason'],warnings=auto['warnings'])
                    analysis.write(RUN/f'auto-start-{name}.json',record['auto_start'])
                    if auto['selected'] and auto['selected']['model_id']==model:
                        ap=np.array([auto['selected']['parameters'][PARAMS[k]]['value'] for k in free]);ap=np.clip(ap,request['min_bounds'],request['max_bounds'])
                        padded=np.zeros(8);padded[:len(free)]=ap;starts.append(padded);ys.append(y[id]);rows.append({**record,'method':'auto-start-LM','seed':None,'evaluations':0,'generator_ms':record['auto_start']['wall_ms']})
                except Exception as e:record['auto_start_error']=str(e)
            # A flat reference alone never authorizes a global search. A measured
            # far prefit is a separate, explicit stress case.
            if distance<=5 or not bad_start:
                record['global_skip']='no measured far-start iteration/minimum problem';ledger.append(record);continue
            fun,encode,decode=objective(request,y[id]);z=encode(p)
            approx=fun(encode(a['p'][id,:len(free)]))
            record['python_objective_reference_relative_error']=abs(approx-a['chi'][id])/max(a['chi'][id],1e-300)
            # Baseline from the same far prefit; nominal is a diagnostic anchor.
            for method,point,info in [('prefit-LM',p,dict(evaluations=0,generator_ms=prefit_ms)),('nominal-LM',nominal[free],dict(evaluations=0,generator_ms=0))]:
                padded=np.zeros(8);padded[:len(free)]=point;starts.append(padded);ys.append(y[id]);rows.append({**record,**info,'method':method,'seed':None})
            for seed in (421,422,423):
                for method in ('annealing','DE','CMA-ES'):
                    with warnings.catch_warnings():
                        warnings.simplefilter('ignore');best,info=generate(method,fun,z,seed)
                    padded=np.zeros(8);padded[:len(free)]=decode(best);starts.append(padded);ys.append(y[id]);rows.append({**record,**info,'method':method,'seed':seed})
                # Eight genuine LM solves, including the far start itself.
                rng=np.random.default_rng(seed)
                begin=time.perf_counter()
                for restart in range(8):
                    point=p if restart==0 else decode(np.clip(z+rng.normal(0,.15,len(z)),0,1))
                    padded=np.zeros(8);padded[:len(free)]=point;starts.append(padded);ys.append(y[id]);rows.append({**record,'method':'multi-start-LM','seed':seed,'restart':restart,'evaluations':0,'generator_ms':0})
                generation_ms=1000*(time.perf_counter()-begin)
                for row in rows[-8:]:row['generator_ms']=generation_ms/8
            ledger.append(record)
            analysis.write(RUN/'global-start-ledger.json',ledger)
        if not starts:continue
        dest=RUN/'global'/name;dest.mkdir(parents=True,exist_ok=True)
        np.array(starts,dtype='<f8').tofile(dest/'starts.bin');np.array(ys,dtype='<f8').tofile(dest/'y.bin')
        analysis.write(dest/'rows.json',rows)
        campaign.invoke('global-eval-'+name,case,dest,len(starts),5,'eval')
        fit=analysis.base.load(dest/'fit.bin')
        for row,r in zip(rows,fit):row.update(final_chi=r['chi'],iterations=int(r['iterations']),status=int(r['status']))
        analysis.write(dest/'results.json',rows)
        # Time each generator's final LM batch separately; mixed-batch wall time
        # cannot be apportioned by iteration counts or sample count.
        for method in sorted({r['method'] for r in rows}):
            indices=[i for i,r in enumerate(rows) if r['method']==method]
            group=dest/method;group.mkdir(exist_ok=True)
            np.asarray(starts,dtype='<f8')[indices].tofile(group/'starts.bin');np.asarray(ys,dtype='<f8')[indices].tofile(group/'y.bin')
            campaign.invoke('global-method-'+name+'-'+method,case,group,len(indices),5,'eval')
            timing=json.loads((group/'eval.json').read_text())
            for i in indices:
                rows[i]['LM_batch_wall_ms']=timing['wall_ms'];rows[i]['LM_batch_size']=len(indices)
                rows[i]['LM_amortized_ms']=timing['wall_ms']/len(indices)
            if not np.array_equal(analysis.base.load(group/'fit.bin').view('u1'),fit[indices].view('u1')):raise RuntimeError('global batch/chunk parity')
        analysis.write(dest/'results.json',rows)
        print('GLOBAL',name,len(rows),flush=True)
    analysis.write(RUN/'global-start-ledger.json',ledger)

def selfcheck():
    for case in campaign.CASES[:3]:
        request=json.loads(case.read_text())['request'];p=np.array(request['fixed_values'])[request['free_to_total']]
        fun,encode,decode=objective(request,np.array(request['ideal_current_A']))
        assert np.allclose(decode(encode(p)),p,rtol=1e-12,atol=1e-30)
        assert fun(encode(p))<1e-20
    fun=lambda z:float(np.sum((z-.2)**2))
    for method in ('annealing','DE','CMA-ES'):
        z,stats=generate(method,fun,np.array([.8,.8]),421,128)
        assert np.all((z>=0)&(z<=1)) and fun(z)<fun(np.array([.8,.8]))
        assert 1<=stats['evaluations']<=144
    print('PASS objective/coordinate parity, bounded generators and evaluation accounting')

if __name__=='__main__':
    if len(sys.argv)>1 and sys.argv[1]=='--self-check':selfcheck()
    else:prepare()
