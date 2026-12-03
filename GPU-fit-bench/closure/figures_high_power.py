"""Static, exportable scientific heatmaps from audited CSV only."""
import os
import sys
from pathlib import Path
HERE=Path(__file__).resolve().parent
STUDIO=HERE.parents[2]
RUN=Path(os.environ.get('CLOSURE2_RUN_DIR', str(STUDIO/'tools/agents/runs/closure2')))
os.environ.update(OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',MPLCONFIGDIR=str(RUN/'mpl-cache'))
sys.dont_write_bytecode=True
sys.path.insert(0,str(STUDIO/'tools/agents/runs/lmtune1/deps'))
import csv
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.colors import ListedColormap,BoundaryNorm
import closure_gate as gate

CASES=gate.cases()
COLS=[(p,v) for p in (.5,1.,3.,5.) for v in ('relative','floor')]
LABELS=[f'{p:g}%\n'+('legacy' if v=='relative' else 'floor') for p,v in COLS]


def read(name):
    with (RUN/name).open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))


def axes(title):
    fig,ax=plt.subplots(2,4,figsize=(23,15),layout='constrained')
    for i,a in enumerate(ax.flat):
        a.set_xticks(range(8),LABELS,fontsize=8)
        a.set_yticks(range(25),[c['id'].removeprefix('matched_') for c in CASES],fontsize=7)
        a.tick_params(axis='both',length=0)
    fig.suptitle(title,fontsize=17)
    return fig,ax


def field(rows,parameter,key,transform=lambda x:x):
    result=np.full((25,8),np.nan)
    index={(r['case'],float(r['noise_pct']),r['variant']):r for r in rows if r['parameter']==parameter}
    for i,c in enumerate(CASES):
      for j,(pct,variant) in enumerate(COLS):
        r=index.get((c['id'],pct,variant))
        if r:
            try:result[i,j]=transform(r[key])
            except (KeyError,ValueError,TypeError):pass
    return result


def main():
    rows=read('cpu-metrics.csv')
    assert len(rows)==1144
    fig,ax=axes('CPU: statistical closure, 99% pointwise CI; K64 screen / K8192 confirmation, N128')
    colors=ListedColormap(['#d9d9d9','#e8af38','#c44e52','#55a868'])
    norm=BoundaryNorm([-.5,.5,1.5,2.5,3.5],4)
    states={'UNDETERMINED':1,'FAIL':2,'PASS':3}
    for j,param in enumerate(gate.NAMES):
        matrix=field(rows,param,'status',lambda x:states[x])
        attempts=field(rows,param,'attempted',float);matrix[attempts==0]=0
        image=ax.flat[j].imshow(np.ma.masked_invalid(matrix),cmap=colors,norm=norm,aspect='auto')
        ax.flat[j].set_title(param)
    attempts=field(rows,'I0_A','attempted',float)
    im=ax.flat[7].imshow(attempts,cmap='viridis',aspect='auto',vmin=0)
    ax.flat[7].set_title('Independent measurements attained K')
    fig.colorbar(im,ax=ax.flat[7],shrink=.8)
    bar=fig.colorbar(image,ax=list(ax.flat[:7]),ticks=range(4),shrink=.5)
    bar.ax.set_yticklabels(['NOT RUN','UNDETERMINED','FAIL','PASS'])
    fig.savefig(RUN/'cpu-closure-heatmap.png',dpi=150);plt.close(fig)
    for key,title,vmin,vmax,transform in [
        ('bias_sigma','Bias / empirical scatter, clipped [-1,1]',-1,1,float),
        ('sigma_ratio','log10(RMS reported sigma / empirical scatter), clipped [-4,4]',-4,4,lambda x:np.log10(float(x)) if float(x)>0 else np.nan),
        ('pull_width_finiteN','Corrected pull width, clipped [0,2]',0,2,float),
        ('coverage68','Coverage68 minus 0.682689, clipped +/-0.25',-.25,.25,lambda x:float(x)-.682689),
        ('coverage95','Coverage95 minus 0.95, clipped +/-0.25',-.25,.25,lambda x:float(x)-.95),
        ('crb_ratio','log10(scatter / local CRB sd), clipped [-2,2]; local diagnostic',-2,2,lambda x:np.log10(float(x)) if float(x)>0 else np.nan)]:
        fig,ax=axes('CPU: '+title+'; gray = unavailable / not applicable')
        for j,param in enumerate(gate.NAMES):
            matrix=field(rows,param,key,transform)
            cmap=plt.get_cmap('RdBu_r').copy();cmap.set_bad('#dddddd')
            image=ax.flat[j].imshow(matrix,cmap=cmap,aspect='auto',vmin=vmin,vmax=vmax)
            ax.flat[j].set_title(param)
        ax.flat[7].set_visible(False)
        fig.colorbar(image,ax=list(ax.flat[:7]),shrink=.7)
        fig.savefig(RUN/('cpu-'+key+'-heatmap.png'),dpi=150);plt.close(fig)
    fig,ax=axes('Physical bias: provisional thresholds, 99% CI; no production enforcement')
    for j,param in enumerate(gate.NAMES):
        matrix=field(rows,param,'physical_status',lambda x:{'UNDETERMINED':1,'WORKING_FAIL':2,'WORKING_PASS':3}[x])
        attempts=field(rows,param,'attempted',float);matrix[attempts==0]=0
        image=ax.flat[j].imshow(np.ma.masked_invalid(matrix),cmap=colors,norm=norm,aspect='auto')
        ax.flat[j].set_title(param)
    ax.flat[7].set_visible(False)
    bar=fig.colorbar(image,ax=list(ax.flat[:7]),ticks=range(4),shrink=.5)
    bar.ax.set_yticklabels(['NOT RUN','UNDETERMINED','WORKING_FAIL','WORKING_PASS'])
    fig.savefig(RUN/'cpu-physical-heatmap.png',dpi=150);plt.close(fig)
    fig,ax=axes('Full grid: cell statistical gate by path; gray = no measurements')
    for i,name in enumerate(('cpu','fp64','persistent','handoff','fp32','fp32_warp')):
        path=RUN/(name+'-cells.csv')
        if not path.exists():ax.flat[i].set_visible(False);continue
        cells=read(path.name);index={r['cell']:r for r in cells};matrix=np.zeros((25,8))
        for a,c in enumerate(CASES):
          for b,(pct,variant) in enumerate(COLS):
            r=index[f"{c['id']}_noise{pct:g}_{variant}"]
            matrix[a,b]=states[r['status']] if int(r['attempted']) else 0
        image=ax.flat[i].imshow(matrix,cmap=colors,norm=norm,aspect='auto');ax.flat[i].set_title(name)
    for a in ax.flat[6:]:a.set_visible(False)
    bar=fig.colorbar(image,ax=list(ax.flat[:6]),ticks=range(4),shrink=.5)
    bar.ax.set_yticklabels(['NOT RUN','UNDETERMINED','FAIL','PASS'])
    fig.savefig(RUN/'paths-closure-heatmap.png',dpi=150);plt.close(fig)
    print('PASS: 1144 parameter rows -> nine scientific heatmaps')


if __name__=='__main__':main()
