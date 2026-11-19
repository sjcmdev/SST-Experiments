"""Small CPU checks of the analysis and strict follow-up gate semantics."""
import json
from pathlib import Path
import numpy as np
from analyze_gpu3b import model_jac, diagnose, ROOT, FIELDS


def self_check():
    inputs = json.loads((ROOT/'build/current_input.json').read_text())
    outputs = json.loads((ROOT/'build/current_output.json').read_text())
    checked = 0
    for row, out in zip(inputs, outputs):
        if 'free_to_total' not in row: continue
        p = np.array([row['parameters']])
        value, jac = model_jac(p, np.array(row['voltages_V']), row['T_K'], row['model'])
        np.testing.assert_allclose(value[0], out['cpu_current_A'], rtol=1e-12, atol=0.)
        np.testing.assert_allclose(jac[0], out['cpu_jacobian'], rtol=1e-10, atol=1e-290)
        checked += 1
    assert checked == 40
    # An artificial rank-one Jacobian exposes only the Rsh direction.
    request = dict(free_to_total=[3], fixed_values=[1e-20,1.5,0.,1000.,2.,1e15,0.],
                   min_bounds=[500.], max_bounds=[10000.], voltages_V=[.1,.2,.3], T_K=300., model=3)
    a = np.array([(1000.,1000.,1.,1.)], dtype=[('Rsh_ohm',float),('cpu_Rsh_ohm',float),('chi2',float),('cpu_chi2',float)])
    d = diagnose(a, request, np.array([[1.1e-4,2.1e-4,3.1e-4]]))
    assert d['subspace_error'][0] == 0 and not d['flat'][0] and d['condition'][0] == 1
    a['cpu_Rsh_ohm'] = 1000.001
    assert diagnose(a, request, np.array([[1.1e-4,2.1e-4,3.1e-4]]))['subspace_error'][0] > 1e-10
    # A zero Rs endpoint is identifiable in ohms, despite an undefined relative Rs.
    request.update(free_to_total=[0,1,2,3], fixed_values=[1.5e-9,2.,15.,50000.,2.,1e15,0.],
                   min_bounds=[1e-15,1.,0.,1000.], max_bounds=[1e-6,3.,100.,1e6], voltages_V=np.linspace(.1,.7,20).tolist())
    p=np.array([request['fixed_values']]);p[0,2]=0.
    fields=FIELDS[:4]+['cpu_'+k for k in FIELDS[:4]]+['chi2','cpu_chi2']
    point=np.zeros(1,dtype=[(k,float) for k in fields])
    for j,k in enumerate(FIELDS[:4]):point[k]=point['cpu_'+k]=p[0,j]
    point['chi2']=point['cpu_chi2']=1e-4
    y=model_jac(p,np.array(request['voltages_V']),300.,3)[0]*1.001
    assert not diagnose(point,request,y)['flat'][0]
    print('GPU3B_ANALYSIS_SELF_CHECK_PASS', checked)


def parity(directory):
    import sys
    directory = Path(directory)
    runs = json.loads((directory/'summary.json').read_text())
    assert len(runs) == 4
    for r in runs:
        a = np.genfromtxt(directory/f"{r['case']}_{r['samples']}.csv", delimiter=',', names=True)
        assert r['cpu_checked'] == r['samples'] and len(a) == r['samples']
        errors = [np.max(np.abs(a[k]-a['cpu_'+k])/np.maximum(np.abs(a['cpu_'+k]),1e-300))
                  for k in FIELDS if k in a.dtype.names]
        chi = np.max(np.abs(a['chi2']-a['cpu_chi2'])/np.maximum(np.abs(a['cpu_chi2']),1e-300))
        print(r['case'], 'original parameter gate', max(errors), 'chi2', chi)
        assert max(errors) <= 1e-10 and chi <= 1e-12


if __name__ == '__main__':
    import sys
    parity(sys.argv[1]) if len(sys.argv)>1 else self_check()
