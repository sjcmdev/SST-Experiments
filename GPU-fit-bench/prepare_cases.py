"""Read-only JFM inputs; 7p uses the same Python prefit adapter as the GUI."""
import sys, json, hashlib
from pathlib import Path
import yaml
root=Path(__file__).resolve().parent
jfm=root.parents[1]/'SST-Prototypes/Prototypes/JFM'
sys.dont_write_bytecode=True
sys.path.insert(0,str(jfm/'python'))
from jfm_import.dat_parser import parse_dat
from jfm_prefit.cpp_adapter import prefit_characteristic
project=jfm/'JFM-projects/HZB-project.yaml.jfm.yaml'
settings_path=jfm/'install/app/config/jfm_user_settings.yaml'
settings=yaml.safe_load(settings_path.read_text())['fit_monte_carlo']
chars=yaml.safe_load(project.read_text())['characteristics']
out=root/'cases'; out.mkdir(exist_ok=True)
for temp,model in [(330,'SD-RsRsh'),(181,'SD-RsRsh-alpha-Rsh2'),(247,'SD-RsRsh-alpha-Rsh2-I_ph')]:
    ch=next(x for x in chars if x['temperature_K']==temp)
    path=Path(ch['source_path'])
    curve=parse_dat(path)['curves'][0]
    v=[r[0] for r in curve['data']]; current=[r[1] for r in curve['data']]
    assert not any(c['role']=='current_density' for c in ch['columns'])
    saved=ch['prefit']['model']==model and ch['fit']['model']==model
    if not saved:
        p=prefit_characteristic(v,current,temp,model,'light','A',{'range_options':{'manual_lower_voltage':ch['prefit']['manual_lower_voltage'],'manual_upper_voltage':ch['prefit']['manual_upper_voltage']}})
        prefit={'model':model,'parameters':p['parameters'],'fit_range':{'lower_index':p['fit_range']['lo'],'upper_index':p['fit_range']['hi']},'warnings':p['warnings']}
    else: prefit=ch['prefit']
    case=dict(id=f'HZB_T{temp}_{len(prefit["parameters"])}p',temperature_K=temp,voltage_V=v,current_A=current,prefit=prefit,fit=ch['fit'] if saved else None,settings=settings,provenance=dict(project_sha256=hashlib.sha256(project.read_bytes()).hexdigest(),data_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),settings_sha256=hashlib.sha256(settings_path.read_bytes()).hexdigest(),prefit_source='saved' if saved else 'JFM Python prefit_characteristic'))
    (out/(case['id']+'.json')).write_text(json.dumps(case,indent=2,allow_nan=False))
request={line.split()[0]:line.split()[1:] for line in (root.parent/'jax_mc_request.txt').read_text().splitlines()}
v=[float(x) for x in request['voltages'] if float(x)>0]
p={k:{'value':float(x)} for k,x in zip(['I0','A','Rs','Rsh'],request['fixed_values'])}
s=dict(settings); s.update(mc_noise_percent=5,mc_start_perturbation_percent=0,mc_seed=42,mc_max_iterations=500,auto_calibrate_gpu_simplex_iterations=False)
s['parameters']={k:dict(minimum=float(lo),maximum=float(hi),free=True) for k,lo,hi in zip(p,request['min_bounds'],request['max_bounds'])}
stage=dict(model='SD-RsRsh',parameters=p,fit_range=dict(lower_index=0,upper_index=len(v)))
case=dict(id='synthetic_forward_4p',temperature_K=300,voltage_V=v,current_A=[1.]*len(v),prefit=stage,fit=stage,settings=s,provenance=dict(source='jax_mc_request.txt, literal V>0 subset'))
(out/(case['id']+'.json')).write_text(json.dumps(case,indent=2))
print('Prepared', [p.name for p in out.glob('*.json')])

