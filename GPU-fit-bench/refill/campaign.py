"""One lock per experiment; analysis and orchestration stay outside the lock."""
import importlib.util
import json
from pathlib import Path
import sys
sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
RUN = HERE.parents[2]/'tools/agents/runs/gpurefill2'
spec = importlib.util.spec_from_file_location('job_runner',RUN/'run.py')
runner = importlib.util.module_from_spec(spec);spec.loader.exec_module(runner)
EXE = HERE/'build/Release/refill_bench.exe'
CASES = HERE/'../cases'
NAMES = ['HZB_T181_6p','HZB_T247_7p','HZB_T330_4p']

def cell(group,name,noise=1,N=20000,mode='compare',K=16,capacity=4096,rounds=2,reps=1):
    selection=RUN/'selection.json'
    if selection.exists() and mode=='compare':
        choices=json.loads(selection.read_text())
        key=name if name in choices else ('HZB_T330_4p' if name.endswith('_4p') else 'HZB_T181_6p')
        K,capacity=choices[key]['round']['K'],choices[key]['round']['capacity']
    dest=RUN/group/f'{name}-noise{noise:g}-N{N}'
    label=group+'-'+dest.name
    case=(RUN/'fixtures' if name.startswith('curated_') else CASES)/(name+'.json.resolved.json')
    receipt=RUN/(label+'-receipt.json')
    if not (receipt.exists() and json.loads(receipt.read_text())['exit']==0 and (dest/'timings.json').exists()):
        code=runner.run(label,[EXE,case,dest,N,noise,mode,K,capacity,rounds,reps],True,True)
        if code:raise RuntimeError(label)
    if mode not in ('drop','round','persistent','handoff'):
        spec=importlib.util.spec_from_file_location('analysis',HERE/'analyze.py')
        analysis=importlib.util.module_from_spec(spec);spec.loader.exec_module(analysis)
        output=analysis.analyze(dest,case)
        for variant,result in output['timing'].items():
            print(name,variant,round(result['median_ms'],2),flush=True)
    return dest

if __name__=='__main__':
    mode=sys.argv[1]
    if mode=='pilot':
        for name in NAMES:cell('pilot',name)
    elif mode=='diagnose':
        for name in NAMES:cell('diagnose',name,mode='diagnose',reps=5)
    elif mode=='screen':
        for name in NAMES:cell('screen-final',name,mode='sweep')
    elif mode=='gate':
        for name in NAMES:
            for noise in (.5,1,3,5):cell('gate',name,noise)
    elif mode=='spot':
        for name in NAMES:
            for noise in (.5,1,3,5):cell('spot',name,noise,N=30000)
    elif mode=='drop-spot':
        for name in NAMES:
            for noise in (.5,5):
                for K in (16,64,300):cell('spot-drop-K'+str(K),name,noise,N=30000,mode='drop',K=K)
    elif mode=='drop-speed':
        for name in NAMES:
            for rep in range(5):
                order=('drop','baseline') if rep in (1,2) else ('baseline','drop')
                for method in order:cell(f'drop-speed-r{rep}-{method}',name,mode=method,K=16,capacity=16384)
    elif mode=='speed':
        for name in NAMES:cell('speed',name,reps=5)
    elif mode=='aa':
        for name in NAMES:cell('aa',name,reps=5)
    elif mode=='drop':
        for name in NAMES:
            for noise in (.5,1,3,5):
                for K in (16,32,64,128,300):cell('drop-K'+str(K),name,noise,mode='drop',K=K)
    elif mode=='handoff':
        for name in NAMES:
            for rounds in (1,2,4,8):cell('handoff-R'+str(rounds),name,mode='handoff',K=8,capacity=16384,rounds=rounds,reps=5)
    elif mode=='curated':
        for fixture in json.loads((RUN/'fixture-manifest.json').read_text()):
            for noise in (.5,1,3,5):cell('curated',fixture['name'],noise)
    elif mode=='curated-drop':
        for fixture in json.loads((RUN/'fixture-manifest.json').read_text()):
            for noise in (.5,1,3,5):
                for K in (16,64,300):cell('curated-drop-K'+str(K),fixture['name'],noise,mode='drop',K=K)
    else:raise ValueError(mode)
