"""Export the benchmark's shared device evaluator to the gpuref variant protocol."""
import json, math, subprocess
from pathlib import Path
root=Path(__file__).resolve().parent
rows=[json.loads(s) for s in (root/'oracle/cases/grid.jsonl').read_text().splitlines()]
# Read the names from the oracle; its model grid is the contract.
import sys
sys.path.insert(0,str(root/'oracle'))
from reference import MODELS, PARAMS
stream=[];groups={};ordered=[]
for row in rows:
    p=[row['parameters'][name] for name in PARAMS]
    groups.setdefault((MODELS.index(row['model']),*p),[]).append(row)
for key,group in groups.items():
    model,*p=key
    stream.append(' '.join(map(str,[model,len(group),p[7],*p[:7],*[row['voltage_V'] for row in group]])))
    ordered.extend(group)
r=subprocess.run([str(root/'build/gpu_fit_bench.exe'),'--oracle'],input='\n'.join(stream)+'\n',text=True,capture_output=True,check=True)
values=list(map(float,r.stdout.splitlines()))
assert len(values)==len(rows)
with (root/'oracle/cases/gpu0b-evaluation.jsonl').open('w') as f:
    for row,x in zip(ordered,values):f.write(json.dumps(dict(id=row['id'],current_A=x if math.isfinite(x) else None),allow_nan=False)+'\n')
print('Exported',len(values),'shared G0/A/B evaluations')
