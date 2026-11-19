"""gpuref thresholds on nominal currents of the actual benchmark requests."""
import json,sys,subprocess
from pathlib import Path
root=Path(__file__).resolve().parent
sys.path.insert(0,str(root/'oracle'))
from check import metrics, compare
from reference import implemented
names=['I0','A','Rs','Rsh','alpha','Rsh2','I_ph']
records=[];stream=[]
for path in sorted((root/'cases').glob('*.resolved.json')):
 j=json.loads(path.read_text());q=j['request']
 values=[1e-10,1.5,0,1e15,2,1e15,0]
 params=j['computed_fit']['parameters'] if 'computed_fit' in j else {k:v['value'] for k,v in j['fit']['parameters'].items()}
 for name,x in params.items():values[names.index(name)]=x
 p=values+[q['T_K']];v=q['voltages_V']
 records.append((j['id'],q,p))
 stream.append(' '.join(map(str,[q['model'],len(v),q['T_K'],*values,*v])))
r=subprocess.run([str(root/'build/gpu_fit_bench.exe'),'--oracle'],input='\n'.join(stream)+'\n',text=True,capture_output=True,check=True)
values=iter(map(float,r.stdout.splitlines()));summary={}
for case,q,p in records:
 cpu=metrics();gpu=metrics()
 for i,(v,ideal) in enumerate(zip(q['voltages_V'],q['ideal_current_A'])):
  ref=implemented(q['model'],v,p)[0];identifier=f'{case}:{i}'
  compare(cpu,ideal,ref,identifier);compare(gpu,next(values),ref,identifier)
 summary[case]=dict(points=len(q['voltages_V']),cpu=cpu,gpu=gpu)
try:next(values);raise AssertionError('extra currents')
except StopIteration:pass
failures=sum(s[k]['failures'] for s in summary.values() for k in ('cpu','gpu'))
(root/'workload-oracle-gpu0b.json').write_text(json.dumps(dict(status='FAIL' if failures else 'PASS',failures=failures,cases=summary),indent=2))
print(json.dumps(summary,indent=2));print('FAIL' if failures else 'PASS',failures)
sys.exit(bool(failures))
