"""Evidence assertions, source identity and authorized append-only Vault delivery."""
import csv
import hashlib
import json
import os
import re
import sys
from pathlib import Path
import numpy as np
import scipy
import campaign as c

def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def main():
    raw=list((c.RUN/'screen').glob('*.npz'));gates=list((c.RUN/'gate').glob('*.npz'))
    assert len(raw)==688 and len(gates)==164
    count=0
    for path in raw:
        with np.load(path) as a:
            assert len(a['LM425'])==64 and 'subspace_boundary33' not in a.files
            assert len(a.files)==(14 if path.stem.startswith('HZB_') else 15)
            assert all(np.isfinite(a[k]['chi']).all() for k in a.files)
            count+=sum(len(a[k]) for k in a.files)
    for path in gates:
        with np.load(path) as a:assert set(a.files)=={'LM425','current_scaling','stationarity'} and all(len(a[k])==20000 for k in a.files)
    checks=[json.loads(p.read_text()) for p in (c.RUN/'revision2-checks').glob('*.json')]
    assert len(checks)==688 and sum(x['samples'] for x in checks if x.get('baseline_bitwise'))==27200
    for path in c.RUN.glob('gpu-*-receipt.json'):assert json.loads(path.read_text())['exit']==0
    for path in c.RUN.glob('gpu-*-avx2.json'):
        assert all(x['status_mismatch']==x['iteration_mismatch']==0 and x['max_parameter_relative']==x['max_chi_relative']==0 for x in json.loads(path.read_text()))
    assert len(list(c.RUN.glob('gpu-*-receipt.json')))==6
    assert '100% tests passed' in (c.RUN/'ctest-final.log').read_text(encoding='utf-16' if (c.RUN/'ctest-final.log').read_bytes().startswith(b'\xff\xfe') else 'utf-8-sig',errors='replace')
    initial=json.loads((c.RUN/'revision1-manifest.json').read_text());source_unchanged={p:sha(Path(p))==h for p,h in initial.items() if '/Analysis/Solver/solver/' in p.replace('\\','/')}
    assert source_unchanged and all(source_unchanged.values()),'read-only product source changed during experiment'
    artifacts=list(c.HERE.glob('*.*'))+list((c.HERE/'build').glob('*.hpp'))+[c.HERE/'build/reference.sha256',c.HERE/'build/Release/lmtune.dll',c.HERE/'build/Release/gpu_confirm.exe',c.RUN/'revision1-lmtune.dll',c.RUN/'matched-cases.json',c.RUN/'cases.json',c.RUN/'project-identity.json']
    product=c.STUDIO/'wt-cl/jfmarr1/SST-Prototypes/Prototypes/JFM'
    artifacts+=list((product/'src/Analysis/Solver/solver').glob('*'))+list((product/'src/Analysis/Solver/gpu').glob('*.hpp'))+list((product/'python/jfm_prefit').rglob('*.py'))+[product/'src/Analysis/JFMFitEngine.cpp',product/'src/Domain/JFMFitSettings.hpp']
    manifest=dict(python=sys.version,numpy=np.__version__,scipy=scipy.__version__,native_reference='MSVC19.44 Release /O2 /fp:strict /arch:AVX2',threads_per_process=6,maximum_own_numeric_threads=24,source_sha256={str(p.resolve()):sha(p) for p in artifacts if p.is_file()},read_only_product_unchanged=source_unchanged,screen_draws=count,full_gate_draws=164*20000*3,spot_draws=4*30000*3,revision_reference_bitwise_draws=27200)
    c.dump(c.RUN/'final-manifest.json',manifest)
    lines=['Boundary self-check: no git diff required; inspect all new experiment sources.', 'C++ solver/current/J/Context/Result: typed arrays/vectors/layout/enums; no JSON/YAML/text transport.', 'Python JSON dumps and CSV/NPZ writes: evidence files on disk. yaml.safe_load: owner project file input.', 'ctypes arrays: Python binding edge; GPU input/output binary: CLI/file edge. No in-process C++ serialization.', 'Matches below are file adapters or names.']
    pattern=re.compile(r'dump\(|dumps\(|parse\(|YAML::|Emit|ostringstream|safe_load')
    for path in sorted(c.HERE.glob('*')):
        if path.suffix not in ('.py','.cpp','.cu','.hpp'):continue
        for i,line in enumerate(path.read_text(encoding='utf-8').splitlines(),1):
            if pattern.search(line):lines.append(f'{path.name}:{i}: {line.strip()}')
    (c.RUN/'boundary-audit.txt').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    vault=c.STUDIO/'Semiconductor-Studio/Semiconductor-Studio-Vault/20_Planning/Initiatives/GPU Fitting and Model JIT Plan.md'
    before=vault.read_bytes();section=(c.RUN/'g8-section.md').read_bytes();heading=b'## G8 LM tuning + synthetic map, 2026-12'
    if heading not in before:
        with vault.open('ab') as f:f.write(section)
    after=vault.read_bytes();assert after.startswith(before) and after.count(heading)==1
    c.dump(c.RUN/'vault-append-proof.json',dict(path=str(vault),prefix_preserved=True,before_sha256=hashlib.sha256(before).hexdigest(),after_sha256=hashlib.sha256(after).hexdigest(),section_sha256=hashlib.sha256(section).hexdigest()))
    c.dump(c.RUN/'evidence-gate.json',dict(screen_cells=688,full_gate_cells=164,screen_draws=count,all_npz_readable=True,all_screen_chi_finite=True,revision_baseline_bitwise_draws=27200,gpu_cases=6,gpu_draws_per_case=257,gpu_policies=2,gpu_avx2_mismatches=0,ctest_passed=True,vault_prefix_preserved=True))
    print('PASS evidence completeness, product source identity, boundary audit and G8 append')
if __name__=='__main__':main()
