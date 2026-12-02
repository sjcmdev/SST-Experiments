"""Extend the three legacy bench cases with the 16 curated HZB dark curves."""
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
sys.dont_write_bytecode=True
import numpy as np

HERE=Path(__file__).resolve().parent
RUN=HERE.parents[2]/'tools/agents/runs/gpurefill2'
PHYS=RUN.parent/'phys1'
NAMES=['I0','A','Rs','Rsh','alpha','Rsh2','I_ph']
# Existing ParameterSetting fallback from GPU-fit-bench/build/engine.inc.
FALLBACK=[(1e-300,1.),(0.,5.),(0.,1e9),(1e-6,1e15),(.1,10.),(1e-6,1e15),(0.,1e6)]

def prepare():
    dest=RUN/'fixtures';dest.mkdir(exist_ok=True)
    metadata=json.loads((PHYS/'fixtures.json').read_text())
    spec=importlib.util.spec_from_file_location('lm_analysis',HERE/'../lm/analyze_gpu3b.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    template=json.loads((HERE/'../cases/HZB_T181_6p.json.resolved.json').read_text())
    manifest=[]
    for curve in metadata['curves']:
        source=Path(curve['source'])
        assert hashlib.sha256(source.read_bytes()).hexdigest()==curve['sha256'],source
        fixture=PHYS/'fixtures'/(curve['name']+'.txt')
        lines=fixture.read_text().splitlines();model,T,n,m=lines[0].split();n=int(n);m=int(m);T=float(T)
        params={k:float(v) for k,v in (line.split() for line in lines[1:n+1])}
        points=np.array([[float(x) for x in line.split()] for line in lines[n+1:]])
        assert points.shape==(m,2)
        nominal=[params.get(k,default) for k,default in zip(NAMES,[1e-10,1.5,0.,1e15,2.,1e15,0.])]
        request=copy.deepcopy(template['request']);request.update(T_K=T,n_free=n,free_to_total=list(range(n)),model=3 if n==4 else 8,dof=max(1,m-n),fixed_values=nominal,voltages_V=points[:,0].tolist())
        lower=[];upper=[]
        for j in range(n):
            setting=template['settings']['parameters'][NAMES[j]];lo,hi=setting['minimum'],setting['maximum']
            if nominal[j]<lo:lo=min(FALLBACK[j][0],nominal[j])
            if nominal[j]>hi:hi=max(FALLBACK[j][1],nominal[j])
            lower.append(lo);upper.append(hi)
        request.update(min_bounds=lower,max_bounds=upper)
        ideal=module.model_jac(np.array([nominal]),points[:,0],T,request['model'])[0][0]
        assert np.isfinite(ideal).all() and (ideal>0).all()
        request['ideal_current_A']=ideal.tolist()
        name=f'curated_T{T:g}_{n}p';path=dest/(name+'.json.resolved.json')
        settings=dict(mc_seed=12345,mc_noise_percent=1.,mc_start_perturbation_percent=3.)
        path.write_text(json.dumps(dict(request=request,settings=settings),indent=2))
        manifest.append(dict(name=name,temperature_K=T,parameters=n,points=m,source=str(source),source_sha256=curve['sha256'],parameter_fixture=str(fixture),fixture_sha256=hashlib.sha256(fixture.read_bytes()).hexdigest(),case_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),bounds_rule='legacy settings + existing ParameterSettingIncludingValue fallback',ideal='existing lm/analyze_gpu3b.model_jac, parametric MC; not a new fit to DAT'))
    assert len(manifest)==16
    (RUN/'fixture-manifest.json').write_text(json.dumps(manifest,indent=2))
    print('Prepared 16 HZB curves, verified 16 source DAT SHA256 hashes')

if __name__=='__main__':prepare()
