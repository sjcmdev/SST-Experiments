"""Disk evidence -> scientific figures and concise Polish note; no solver runs."""
import os
import sys
from pathlib import Path
HERE=Path(__file__).resolve().parent
STUDIO=HERE.parents[2]
RUN=Path(os.environ.get('CLOSURE_RUN_DIR', str(STUDIO/'tools/agents/runs/closure1')))
os.environ.update(OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',MPLCONFIGDIR=str(RUN/'mpl-cache'))
sys.dont_write_bytecode=True
sys.path.insert(0,str(STUDIO/'tools/agents/runs/lmtune1/deps'))
import numpy as np
from scipy import stats
import csv
import json

def power():
    z=stats.norm.ppf(.995);za=stats.norm.ppf(.8)
    rows={
      'bias_0.1_sigma_80pct_power':int(np.ceil(((z+za)/.1)**2)),
      'width_0.05_80pct_power':int(np.ceil((z+za)**2/(2*.05**2))),
      'coverage68_0.02_80pct_power':int(np.ceil((z+za)**2*.682689*(1-.682689)/.02**2)),
      'coverage95_0.02_80pct_power':int(np.ceil((z+za)**2*.95*.05/.02**2)),
      'N':128,'sigma_relative_SE_normal':float(1/np.sqrt(2*127)),
      'K_confirmation':8192,'cells':200,'full_fits':200*8192*129,
      'pilot_fits':200*64*129,
      'coverage68_99pct_halfwidth_at_K8192':float(z*np.sqrt(.682689*(1-.682689)/8192)),
      'finite_N_pull_width':float(np.sqrt(127/125))}
    assert rows['coverage68_0.02_80pct_power']<8192 and rows['bias_0.1_sigma_80pct_power']>1000
    (RUN/'power.json').write_text(json.dumps(rows,indent=2),encoding='utf-8')
    return rows

def read(path):
    with path.open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))

def audit(folder):
    import closure_gate as gate
    manifest=json.loads((folder/'manifest.json').read_text());rows=[]
    for c in manifest['cases']:
      for pct in manifest['noise']:
       for variant in manifest['variants']:
        cell=f"{c['id']}_noise{pct:g}_{variant}";path=folder/(cell+'.npz')
        errors=json.loads((folder/(cell+'.errors.json')).read_text())
        error_ids={e['replica'] for e in errors}
        assert len(error_ids)==len(errors),'duplicate failed replica IDs'
        if path.exists():
            with np.load(path) as data:
                ids=data['replica'] if 'replica' in data else np.arange(len(data['p']))
                assert len(set(ids))==len(ids) and not set(ids)&error_ids
                assert set(ids)|error_ids==set(range(manifest['K'])),'missing/duplicate measurement IDs'
                assert np.isfinite(data['p']).all() and np.isfinite(data['sd']).all()
                rows+=gate.metrics(data,c,pct,variant,manifest['N'],manifest['K'],len(errors))
        else:
            assert error_ids==set(range(manifest['K']))
            ci=stats.binomtest(0,len(errors)).proportion_ci(.99)
            for parameter in gate.NAMES[:c['n']]:
                rows.append(dict(cell=cell,parameter=parameter,K=0,attempted=len(errors),N=manifest['N'],errors=len(errors),status='FAIL',coverage68=0.,coverage95=0.,coverage68_ci_lo=ci.low,coverage68_ci_hi=ci.high,coverage95_ci_lo=ci.low,coverage95_ci_hi=ci.high))
    assert len(rows)==len(manifest['noise'])*len(manifest['variants'])*sum(c['n'] for c in manifest['cases'])
    assert all(r['attempted']==manifest['K'] for r in rows),'incomplete evidence population'
    fields=list(dict.fromkeys(k for r in rows for k in r))
    rows=[{k:r.get(k,np.nan) for k in fields} for r in rows]
    original=folder/'metrics.csv';backup=folder/'metrics-producer.csv'
    if original.exists() and not backup.exists():backup.write_bytes(original.read_bytes())
    gate.savecsv(original,rows)
    for cell in {r['cell'] for r in rows}:gate.savecsv(folder/(cell+'.csv'),[r for r in rows if r['cell']==cell])
    gate.savecsv(RUN/(folder.name+'-metrics.csv'),rows)
    return rows

def figures(folder,rows):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.ticker import MaxNLocator,ScalarFormatter
    manifest=json.loads((folder/'manifest.json').read_text())
    valid=[r for r in rows if np.isfinite(float(r.get('sigma_ratio',np.nan)))]
    fig,ax=plt.subplots(1,3,figsize=(14,4),layout='constrained')
    chosen=list(folder.glob('truth_*p_noise1_floor.npz'))
    for path in chosen:
        data=np.load(path);c=next(c for c in manifest['cases'] if path.stem.startswith(c['id']+'_noise'))
        for j in {4:[1,2],6:[3,5],7:[3,6]}[c['n']]:
            sd=data['sd'][:,j];good=sd>0;pull=(data['p'][good,j]-c['p'][j])/sd[good]
            bins=np.linspace(-5,5,31)
            ax[0].hist(pull,bins=bins,weights=np.full(len(pull),1/(len(data['p'])*(bins[1]-bins[0]))),histtype='step',label=c['id']+' / '+{1:'A',2:'Rs',3:'Rsh',5:'Rsh2',6:'Iph'}[j])
    x=np.linspace(-5,5,201);ax[0].plot(x,stats.norm.pdf(x),'k--',label='N(0,1)');ax[0].set(xlabel='raw pull (tails beyond ±5 omitted)',ylabel='density');ax[0].legend(fontsize=6)
    for variant,color in [('relative','tab:blue'),('floor','tab:orange')]:
        rr=[r for r in valid if r['cell'].endswith(variant)]
        if not rr:continue
        ax[1].scatter([float(r['coverage68']) for r in rr],[float(r['coverage95']) for r in rr],s=7,alpha=.4,label=variant,color=color)
        ax[2].scatter([float(r['crb_ratio']) for r in rr],[float(r['sigma_ratio']) for r in rr],s=7,alpha=.4,label=variant,color=color)
    ax[1].axvline(.682689,color='k',ls='--');ax[1].axhline(.95,color='k',ls='--');ax[1].set(xlabel='68% coverage',ylabel='95% coverage',xlim=(0,1),ylim=(0,1));ax[1].legend()
    ax[2].axhline(1,color='k',ls='--');ax[2].axvline(1,color='k',ls='--');ax[2].set(xscale='log',yscale='log',xlabel='empirical scatter / local CRB sd',ylabel='RMS reported sigma / empirical scatter');ax[2].legend()
    cr=[float(r['crb_ratio']) for r in valid if np.isfinite(float(r['crb_ratio'])) and float(r['crb_ratio'])>0]
    if cr and max(cr)/min(cr)<10:
        ax[2].set_xscale('linear');ax[2].xaxis.set_major_locator(MaxNLocator(5));ax[2].xaxis.set_major_formatter(ScalarFormatter())
    if folder.name=='confirmation':
        ax[1].set(xlim=(.62,.87),ylim=(.90,.98))
        for r in valid:
            if r['cell'].startswith('truth_6p') and r['parameter'] in ('Rsh_ohm','Rsh2_VpowAlpha_per_A'):
                ax[1].annotate('6p / '+('Rsh' if r['parameter']=='Rsh_ohm' else 'Rsh2'),(r['coverage68'],r['coverage95']),xytext=(-45,10),textcoords='offset points',fontsize=8)
    fig.suptitle(f"Known-truth closure: {folder.name}, K={manifest['K']}, N={manifest['N']} (pointwise)");fig.savefig(RUN/(folder.name+'-overview.png'),dpi=180);plt.close(fig)
    return rows

def main(folder):
    p=power();rows=audit(folder);figures(folder,rows)
    cells={r['cell'] for r in rows};status={k:0 for k in ['FAIL','UNDETERMINED','PASS']}
    for c in cells:
        states={r['status'] for r in rows if r['cell']==c};status['FAIL' if 'FAIL' in states else 'UNDETERMINED' if 'UNDETERMINED' in states else 'PASS']+=1
    assert sum(status.values())==len(cells)
    (RUN/(folder.name+'-summary.json')).write_text(json.dumps(dict(cell_count=len(cells),parameter_rows=len(rows),cells_with_status=status),indent=2),encoding='utf-8')
    print(json.dumps(status))

if __name__=='__main__':
    main(RUN/(sys.argv[1] if len(sys.argv)>1 else 'screen'))
