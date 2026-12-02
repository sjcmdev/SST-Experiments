"""G7 campaign: one build lock/GPU mutex per binary invocation."""
from pathlib import Path
import hashlib
import json
import sys
sys.dont_write_bytecode=True
import numpy as np
import longfit_analysis as analysis

HERE=Path(__file__).resolve().parent
RUN=HERE.parents[2]/'tools/agents/runs/gpurefill3'
OLD=RUN.parent/'gpurefill2'
runner=analysis.module('g7_runner',RUN/'run.py')
EXE=HERE/'build/Release/refill_bench.exe'
LEGACY=['HZB_T181_6p','HZB_T247_7p','HZB_T330_4p']
CASES=[HERE/'../cases'/f'{name}.json.resolved.json' for name in LEGACY]+sorted((OLD/'fixtures').glob('*.resolved.json'))

def invoke(label,case,dest,n,noise,mode,budget=300,reps=1):
    receipt=RUN/(label+'-receipt.json')
    if receipt.exists() and json.loads(receipt.read_text(encoding='utf-8-sig'))['exit']==0:return
    code=runner.run(label,[EXE,'--longfit',case,dest,n,noise,mode,budget,reps],True,True)
    if code:raise RuntimeError(label)

def campaign():
    assert len(CASES)==19,len(CASES)
    for case in CASES:
        name=case.name.split('.')[0];request=json.loads(case.read_text())['request'];free=request['free_to_total']
        for noise in (.5,1,3,5):
            cell=f'{name}-noise{noise:g}';dest=RUN/'matrix'/cell;dest.mkdir(parents=True,exist_ok=True)
            invoke('diagnose-'+cell,case,dest,24000,noise,'diagnose')
            if not (dest/'summary.json').exists():analysis.diagnostics(dest,case)
            ref=analysis.base.load(dest/'cpu.bin')
            policies=dest/'policies';invoke('policies-'+cell,case,policies,20000,noise,'policies')
            gates={}
            for p in range(6):
                value=analysis.base.load(policies/f'policy{p}.bin')
                gates[str(p)]=analysis.base.gate(ref[:20000],value,free)
            analysis.write(policies/'gates.json',gates)
            # Select the smallest whole-iteration budget with a 0.1% completion
            # reserve. Budgets are reference-informed exploratory candidates.
            # shortcut: budgets use these reference draws; validate on fresh seeds before production.
            for percent in (5,10,20):
                draws=20000*(100+percent)//100
                converged=ref[:draws][ref['status'][:draws]==1]
                if len(converged)<20000:raise RuntimeError('reference lacks N stationary draws')
                budget=int(np.sort(converged['iterations'])[min(20019,len(converged)-1)])
                race=dest/f'oversample{percent}';invoke(f'race{percent}-'+cell,case,race,draws,noise,'race',budget)
                value=analysis.base.load(race/'policy0.bin');finished=np.fromfile(race/'finished.bin',dtype='<u8')
                result=analysis.oversample(ref[:draws],value,finished,free)
                result.update(oversampling_percent=percent,budget=budget,draws=draws)
                if result['enough']:
                    ids=result.pop('retained_ids');np.save(race/'retained-ids.npy',ids)
                    result['retained_reference_bitwise_mismatches']=int(np.count_nonzero(np.any(value[ids].view(np.uint8).reshape(-1,104)!=ref[ids].view(np.uint8).reshape(-1,104),axis=1)))
                analysis.write(race/'gate.json',result)
            analysis.write(dest/'complete.json',dict(case_sha256=hashlib.sha256(case.read_bytes()).hexdigest(),binary_sha256=hashlib.sha256(EXE.read_bytes()).hexdigest()))
            print('COMPLETE',cell,flush=True)

if __name__=='__main__':campaign()
