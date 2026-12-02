"""Reuse complete strict-screen populations; rerun only MC populations needing product aggregation."""
import sys
sys.dont_write_bytecode=True
import argparse
import hashlib
import json
import zipfile
import closure_gate as gate
import numpy as np

def reconcile(source_name,destination,threads):
    source=gate.RUN/source_name;dest=gate.RUN/destination
    if dest.exists():raise ValueError('destination already exists; resume its closure_gate command instead')
    plan=json.loads((source/'manifest.json').read_text())
    assert plan['dll_sha256']==hashlib.sha256((gate.HERE/'build/Release/closure.dll').read_bytes()).hexdigest()
    for path,sha in plan['source_sha256'].items():
        assert hashlib.sha256(gate.Path(path).read_bytes()).hexdigest()==sha,('source drift',path)
    dest.mkdir();reused=0;kept_errors=0;checks=0
    gate.SEED_TAG=plan['seed_tag']
    for c in plan['cases']:
      for pct in plan['noise']:
       for variant in plan['variants']:
        cell=f"{c['id']}_noise{pct:g}_{variant}";path=source/(cell+'.npz');errors_path=source/(cell+'.errors.json')
        try:
            errors=json.loads(errors_path.read_text())
            if path.exists():
                with np.load(path) as x:records=[{k:x[k][i] for k in x.files} for i in range(len(x['p']))]
            else:records=[]
        except (FileNotFoundError,json.JSONDecodeError,zipfile.BadZipFile,EOFError):continue
        if len(records)+len(errors)!=plan['K']:continue
        error_ids={e['replica'] for e in errors};ids=sorted(set(range(plan['K']))-error_ids)
        assert len(ids)==len(records)
        for rep,record in zip(ids,records):
            record.update(replica=rep,mc_effective=plan['N'],mc_invalid=0.)
        if records and checks<3 and c['id'] in ('truth_4p','truth_6p','truth_7p') and variant=='floor':
            record=records[0]
            fresh=gate.replica(c,pct,variant,record['replica'],plan['method'],1,plan['limit'],plan['N'],point_limit=plan['point_limit'])
            assert all(np.array_equal(record[k],fresh[k],equal_nan=True) for k in fresh),('reuse parity',cell)
            checks+=1
        if records:gate.save_npz(dest/(cell+'.npz'),records)
        retained=[e for e in errors if e['error']!='incomplete/nonfinite MC population']
        gate.write_json(dest/(cell+'.errors.json'),retained)
        reused+=len(records);kept_errors+=len(retained)
    gate.write_json(dest/'reuse-receipt.json',dict(source=source_name,source_manifest_sha256=hashlib.sha256((source/'manifest.json').read_bytes()).hexdigest(),reused_complete_populations=reused,retained_point_errors=kept_errors,bit_parity_checks=checks,rerun_policy='same seeds, production finite accepted aggregation; no redraw/replacement'))
    args=argparse.Namespace(name=destination,K=plan['K'],N=plan['N'],case=[c['id'] for c in plan['cases']],noise=plan['noise'],variant=plan['variants'],method=plan['method'],threads=threads,limit=plan['limit'],point_limit=plan['point_limit'],adapter=None,seed_tag=plan['seed_tag'])
    return gate.run(args)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('source');p.add_argument('destination');p.add_argument('--threads',type=int,default=12)
    args=p.parse_args()
    if not 1<=args.threads<=16:p.error('threads must be 1..16')
    raise SystemExit(reconcile(args.source,args.destination,args.threads))
