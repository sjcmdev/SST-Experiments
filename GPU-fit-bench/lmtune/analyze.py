"""Summaries and scientific PNGs from this run only; no solver timings here."""
import os
import sys
from pathlib import Path
HERE=Path(__file__).resolve().parent
RUN=HERE.parents[2]/'tools/agents/runs/lmtune1'
sys.path.insert(0,str(RUN/'deps'))
os.environ['MPLCONFIGDIR']=str(RUN/'mpl-cache')
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np
import json
import csv
from scipy.stats import mannwhitneyu
import campaign as c

def read(name):
    with (RUN/name).open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))
def num(r,key):return float(r[key])
def evidence():
    rows=[]
    for folder in ('screen','gate'):
        for path in sorted((RUN/folder).glob('*.json')):rows.extend(json.loads(path.read_text(encoding='utf-8')))
    return rows
def refresh():
    lookup={x['id']:x for x in c.grid()+c.fixtures()+json.loads((RUN/'matched-cases.json').read_text())}
    for folder in ('screen','gate'):
        for path in (RUN/folder).glob('*.npz'):
            name,noise=path.stem.rsplit('_noise',1);case=lookup[name];y,s=c.noise(case,1,float(noise),912 if folder=='screen' else 93124);arrays=np.load(path);meta=path.with_suffix('.json');rows=json.loads(meta.read_text())
            for row in rows:
                row.update(c.diagnostic(case,np.median(arrays[row['method']]['p'],axis=0),s,y[0]))
            c.dump(meta,rows)
def gate_parameters():
    lookup={x['id']:x for x in c.grid()+c.fixtures()+json.loads((RUN/'matched-cases.json').read_text())};rows=[]
    for path in sorted((RUN/'gate').glob('*.npz')):
        name,noise=path.stem.rsplit('_noise',1);case=lookup[name];arrays=np.load(path);ref=arrays['LM425']
        for method in arrays.files:
            a=arrays[method]
            for j in range(case['n']):
                x=ref['p'][:,j];y=a['p'][:,j];sd=np.std(x,ddof=1);shift=np.max(np.abs(np.quantile(x,[.05,.5,.95])-np.quantile(y,[.05,.5,.95])))/sd if sd else float(np.any(x!=y))*1e300
                test=c.ks_2samp(x,y,method='asymp')
                rows.append(dict(case=name,model=case['n'],noise=float(noise),method=method,param=c.NAMES[j],samples=len(a),reference_median=float(np.median(x)),candidate_median=float(np.median(y)),reference_sigma=float(sd),candidate_sigma=float(np.std(y,ddof=1)),max_quantile_sigma=float(shift),max_paired_sigma=float(np.max(np.abs(x-y))/sd) if sd else float(np.any(x!=y))*1e300,ks_D=float(test.statistic),ks_p=float(test.pvalue),gate=bool(shift<=.1 and test.pvalue>=.01)))
    c.savecsv(RUN/'gate-parameters.csv',rows)
def parameters():
    cases=c.grid()+c.fixtures()+json.loads((RUN/'matched-cases.json').read_text());lookup={x['id']:x for x in cases}
    rows=[];samplediag=[];cellrows=[];candidate_quality=[]
    for path in sorted((RUN/'screen').glob('*.npz')):
        name,noise=path.stem.rsplit('_noise',1);case=lookup[name];a=np.load(path)['LM425'];n=case['n'];pct=float(noise);y,sigma=c.noise(case,len(a),pct,912)
        qualities=[];flat=[];bound=[];pvals=[];ratios=[]
        for i,p in enumerate(a['p']):
            d=c.diagnostic(case,p,sigma,y[i]);qualities.append(d['quality'] if a['status'][i]==1 else 'undetermined');flat.append(d['flat']);bound.append(d['bound']);ratios.append(d['singular_ratio'])
            if d['p_gof'] is not None:pvals.append(d['p_gof'])
        for j in range(n):
            x=a['p'][:,j];truth=case['p'][j];sd=float(np.std(x,ddof=1));bias=float(np.mean(x)-truth)
            rows.append(dict(case=name,model=n,noise=pct,method='LM425',param=c.NAMES[j],truth=truth,bias=bias,bias_over_sigma=bias/sd if sd else None,relative_bias=bias/max(abs(truth),1e-300),sigma=sd,q05=float(np.quantile(x,.05)),median=float(np.median(x)),q95=float(np.quantile(x,.95)),at_low=float(np.mean(x<=case['lo'][j])),at_high=float(np.mean(x>=case['hi'][j]))))
        ideal,J=c.model(case);allp=np.array(case['p']);aV=allp[1]*(1.380649e-23/1.602176634e-19)*case['T'];diodep=allp.copy();diodep[3]=diodep[5]=1e300;diodep[6]=0;diode=c.model(case,diodep)[0];u=np.array(case['v'])-allp[2]*diode
        cellrows.append(dict(case=name,model=n,slice=case.get('slice','fixture'),noise=pct,N=len(a),accepted=qualities.count('accepted')/len(a),rejected=qualities.count('rejected')/len(a),undetermined=qualities.count('undetermined')/len(a),flat=float(np.mean(flat)),bound=float(np.mean(bound)),singular_ratio_p50=float(np.median(ratios)),smin_truth=float(np.linalg.svd(J*np.maximum(np.abs(allp[:n]),1e-30)/sigma[:,None],compute_uv=False)[-1]),RsI_over_nVt_max=float(np.max(np.abs(allp[2]*ideal))/aV),linear_shunt_over_noise_max=float(np.max(np.abs(u/allp[3])/sigma)),nonlinear_shunt_over_noise_max=float(np.max(np.abs(u**allp[4]/allp[5])/sigma)) if n>=6 else 0))
        arrays=np.load(path)
        for method in arrays.files:
            point=arrays[method]
            quality=qualities if method=='LM425' else [c.diagnostic(case,p,sigma,y[i])['quality'] if point['status'][i]==1 else 'undetermined' for i,p in enumerate(point['p'])]
            candidate_quality.append(dict(case=name,noise=pct,method=method,samples=len(point),accepted=quality.count('accepted'),rejected=quality.count('rejected'),undetermined=quality.count('undetermined'),classification_changed=sum(x!=z for x,z in zip(qualities,quality))))
            if method!='LM425':
                for j in range(n):
                    x=point['p'][:,j];truth=case['p'][j];sd=float(np.std(x,ddof=1));bias=float(np.mean(x)-truth)
                    rows.append(dict(case=name,model=n,noise=pct,method=method,param=c.NAMES[j],truth=truth,bias=bias,bias_over_sigma=bias/sd if sd else None,relative_bias=bias/max(abs(truth),1e-300),sigma=sd,q05=float(np.quantile(x,.05)),median=float(np.median(x)),q95=float(np.quantile(x,.95)),at_low=float(np.mean(x<=case['lo'][j])),at_high=float(np.mean(x>=case['hi'][j]))))
    c.savecsv(RUN/'truth-parameters.csv',rows);c.savecsv(RUN/'scientific-acceptance.csv',cellrows)
    c.savecsv(RUN/'candidate-scientific-acceptance.csv',candidate_quality)
    return rows,cellrows
def figures(rows,scientific,parameters):
    base=[r for r in rows if r['method']=='LM425']
    fig,axes=plt.subplots(3,4,figsize=(15,10),layout='constrained')
    for row,n in enumerate((4,6,7)):
        for col,(key,title) in enumerate([('p95','p95 iterations'),('converged','Stationary fraction'),('singular_ratio','log10 smin/smax at median'),('fit_ms_p50','Median fit time [ms]')]):
            selected=[r for r in base if r['model']==n and r['case'].startswith(f'truth_{n}p_Rs_Rsh_') and r['noise']==1]
            z=np.zeros((5,5));rs=[1e-8,1e-3,1,1e2,1e4];rsh=[1e3,1e5,1e7,1e11,1e15]
            for r in selected:
                x,y=map(float,r['case'].split('_Rs_Rsh_')[1].split('_'));v=r[key];z[rs.index(x),rsh.index(y)]=np.log10(max(v,1e-300)) if key=='singular_ratio' else v
            ax=axes[row,col];im=ax.imshow(z,origin='lower',aspect='auto',cmap='viridis');fig.colorbar(im,ax=ax,shrink=.8);ax.set_xticks(range(5),['1e3','1e5','1e7','1e11','1e15']);ax.set_yticks(range(5),['1e-8','1e-3','1','1e2','1e4']);ax.set_xlabel('Rsh [ohm]');ax.set_ylabel('Rs [ohm]');ax.set_title(f'{n}p / 1%: {title}')
    fig.suptitle('Known truth, N=64 per cell; 84 points, 0.02–0.85 V; same FP64 LM425');fig.savefig(RUN/'synthetic-map.png',dpi=150);plt.close(fig)
    fig,axes=plt.subplots(3,3,figsize=(12,10),layout='constrained')
    for row,n in enumerate((4,6,7)):
        for col,(param,metric,title) in enumerate([('Rs_ohm','median','log10 median Rs / truth'),('Rsh_ohm','median','log10 median Rsh / truth'),('Rsh_ohm','sigma','log10 sigma(Rsh) / truth')]):
            z=np.full((5,5),np.nan);rs=[1e-8,1e-3,1,1e2,1e4];rsh=[1e3,1e5,1e7,1e11,1e15]
            for r in parameters:
                if r['method']!='LM425' or r['model']!=n or r['param']!=param or r['noise']!=1 or not r['case'].startswith(f'truth_{n}p_Rs_Rsh_'):continue
                x,y=map(float,r['case'].split('_Rs_Rsh_')[1].split('_'));ratio=r[metric]/r['truth'];z[rs.index(x),rsh.index(y)]=np.log10(max(ratio,1e-12)) if metric=='median' or ratio else np.nan
            ax=axes[row,col];im=ax.imshow(z,origin='lower',aspect='auto',cmap='coolwarm');fig.colorbar(im,ax=ax,shrink=.8);ax.set_xticks(range(5),['1e3','1e5','1e7','1e11','1e15']);ax.set_yticks(range(5),['1e-8','1e-3','1','1e2','1e4']);ax.set_xlabel('Rsh [ohm]');ax.set_ylabel('Rs [ohm]');ax.set_title(f'{n}p / 1%: {title}')
    fig.suptitle('Bias/spread on known truth; gray = zero empirical spread, not proof of identifiability');fig.savefig(RUN/'truth-bias-map.png',dpi=150);plt.close(fig)
    methods=[c.METHODS[i] for i in range(15)];fig,axes=plt.subplots(1,3,figsize=(15,6),layout='constrained')
    for ax,n in zip(axes,(4,6,7)):
        ratios=[];passes=[]
        for method in methods:
            selected=[r for r in rows if r['method']==method and r['model']==n and r['case'].startswith('truth_')];ratio=[]
            for r in selected:
                ref=next(x for x in base if x['case']==r['case'] and x['noise']==r['noise']);ratio.append(r['wall_ms']/ref['wall_ms'])
            ratios.append(np.median(ratio) if ratio else np.nan);passes.append(sum(r['distribution_gate'] and r['chi_worse']==0 for r in selected)/len(selected) if selected else 0)
        bars=ax.barh(methods,ratios,color=plt.cm.RdYlGn(passes));ax.axvline(1,color='k',lw=.8);ax.set_xscale('log');ax.invert_yaxis();ax.set_xlabel('Median paired batch wall / LM425');ax.set_title(f'{n}p, exploratory N64\ncolor = distribution gate only')
    fig.savefig(RUN/'methods-screen.png',dpi=150);plt.close(fig)
    p=read('prefit.csv');fig,axes=plt.subplots(1,2,figsize=(14,5),layout='constrained')
    names=list(dict.fromkeys(r['case'] for r in p));x=np.arange(len(names))
    for label in ('saved_prefit','fresh_prefit','default_control'):
        axes[0].plot(x,[num(next(r for r in p if r['case']==name and r['start']==label),'iterations') for name in names],'.-',label=label)
    for label in ('prefit_3pct','fit_3pct','prefit_5pct','fit_5pct'):
        axes[1].plot(x,[num(next(r for r in p if r['case']==name and r['start']==label),'iterations') for name in names],'.-',label=label)
    for ax in axes:ax.set_xticks(x,[name.split('_')[1] for name in names],rotation=60);ax.set_ylabel('LM425 iterations');ax.legend(fontsize=8);ax.grid(alpha=.2)
    axes[0].set_title('Real owner-assigned HZB fits, same window/objective');axes[1].set_title('MC N512/noise1%: median, same draws, no NM rescue');fig.savefig(RUN/'prefit-starts.png',dpi=150);plt.close(fig)
    fig,axes=plt.subplots(1,3,figsize=(14,4),layout='constrained')
    for ax,n in zip(axes,(4,6,7)):
        for pct in (.5,1,3,5):
            selected=[r for r in scientific if r['model']==n and r['case'].startswith('truth_') and r['noise']==pct];xs=[r['singular_ratio_p50'] for r in selected];ys=[r['undetermined'] for r in selected]
            ax.scatter(xs,ys,s=14,alpha=.7,label=f'{pct}%')
        ax.set_xscale('log');ax.axvline(1e-8,color='k',ls=':');ax.set_xlabel('Median smin/smax (relative J)');ax.set_ylabel('Undetermined fraction');ax.set_title(f'{n}p known truth');ax.legend(fontsize=8)
    fig.savefig(RUN/'identifiability.png',dpi=150);plt.close(fig)
def speed():
    rows=read('speed.csv');result=[]
    for case in dict.fromkeys(r['case'] for r in rows):
        for method in ('current_scaling','stationarity'):
            out=dict(case=case,method=method)
            passall=True
            for series in ('run','aa'):
                a=np.array([num(r,'wall_ms') for r in rows if r['case']==case and r['series']==series and r['method']=='LM425']);b=np.array([num(r,'wall_ms') for r in rows if r['case']==case and r['series']==series and r['method']==method]);cv=max(np.std(a,ddof=1)/np.mean(a),np.std(b,ddof=1)/np.mean(b));gain=1-np.median(b)/np.median(a);p=float(mannwhitneyu(a,b,alternative='two-sided').pvalue)
                out.update({series+'_base_ms':float(np.median(a)),series+'_candidate_ms':float(np.median(b)),series+'_gain':float(gain),series+'_cv':float(cv),series+'_mw_p':p});passall &= gain>max(.05,3*cv) and p<.05
            out['timing_confirmed']=bool(passall);result.append(out)
    c.savecsv(RUN/'speed-summary.csv',result);return result
def sampling():
    rows=read('sampling.csv');out=[];refuncertainty=[]
    for path in (RUN/'sampling').glob('*_reference.npz'):
        a=np.load(path)['results'];name=path.stem.removesuffix('_reference');n=next(x['n'] for x in c.fixtures() if x['id']==name)
        for j in range(n):
            blocks=np.array([np.std(x,ddof=1) for x in np.array_split(a['p'][:,j],8)])
            refuncertainty.append(dict(case=name,param=c.NAMES[j],reference_samples=len(a),reference_sigma=float(np.std(a['p'][:,j],ddof=1)),reference_sigma_SE_block_approx=float(np.std(blocks,ddof=1)/np.sqrt(8))))
    c.savecsv(RUN/'sampling-reference-uncertainty.csv',refuncertainty)
    for case in dict.fromkeys(r['case'] for r in rows):
        for n in (256,1024,4096):
            for param in dict.fromkeys(r['param'] for r in rows if r['case']==case):
                for kind in ('iid','antithetic','sobol'):
                    selected=[r for r in rows if r['case']==case and int(r['samples'])==n and r['param']==param and r['kind']==kind]
                    d=dict(case=case,samples=n,param=param,kind=kind,reps=len(selected),wall_ms_p50=float(np.median([num(r,'wall_ms') for r in selected])))
                    for metric in ('sigma_relative_error','mean_error_sigma','median_error_sigma','q05_error_sigma','q95_error_sigma'):
                        errors=np.array([num(r,metric) for r in selected]);d[metric+'_rmse']=float(np.sqrt(np.mean(errors**2)));d[metric+'_bias']=float(np.mean(errors));d[metric+'_sd']=float(np.std(errors,ddof=1))
                    out.append(d)
    c.savecsv(RUN/'sampling-summary.csv',out)
    fig,axes=plt.subplots(1,3,figsize=(14,4),layout='constrained')
    for ax,case in zip(axes,dict.fromkeys(r['case'] for r in rows)):
        for kind in ('iid','antithetic','sobol'):
            vals=[np.median([r['sigma_relative_error_rmse'] for r in out if r['case']==case and r['samples']==n and r['kind']==kind]) for n in (256,1024,4096)];ax.plot([256,1024,4096],vals,'o-',label=kind)
        ax.set_xscale('log',base=2);ax.set_yscale('log');ax.set_xlabel('Number of fits, 16 independent replicates');ax.set_ylabel('Median parameter relative sigma RMSE');ax.set_title(case);ax.legend()
    fig.savefig(RUN/'sampling-rmse.png',dpi=150);plt.close(fig);return out
def main():
    refresh();rows=evidence();params,scientific=parameters();gate_parameters();figures([r for r in rows if r['samples']==64],scientific,params)
    if (RUN/'speed.csv').exists():speed()
    if (RUN/'sampling.csv').exists():sampling()
    recommend(rows)
    print('Analyzed',len(rows),'summary rows; figures and parameter tables written')
def recommend(rows=None):
    rows=rows or evidence()
    qchanges={(r['case'],float(r['noise']),r['method']):int(r['classification_changed']) for r in read('candidate-scientific-acceptance.csv')}
    methods=[]
    for method in c.METHODS.values():
        selected=[r for r in rows if r['method']==method and r['samples']==64]
        if not selected:continue
        arrays=[np.load(path)[method] for path in (RUN/'screen').glob('*.npz') if method in np.load(path).files]
        iterations=np.concatenate([a['iterations'] for a in arrays]);times=np.concatenate([a['ms'] for a in arrays])
        methods.append(dict(method=method,cells=len(selected),draws=len(iterations),median_iterations=float(np.median(iterations)),p95_iterations=float(np.quantile(iterations,.95)),median_fit_us=float(np.median(times)*1000),sum_wall_s=sum(r['wall_ms'] for r in selected)/1000,distribution_pass=sum(r['distribution_gate'] for r in selected),contract_pass=sum(r['distribution_gate'] and r['chi_worse']==0 and qchanges[r['case'],r['noise'],method]==0 for r in selected),scientific_changed_draws=sum(qchanges[r['case'],r['noise'],method] for r in selected),worse_chi_draws=sum(r['chi_worse'] for r in selected)))
    c.savecsv(RUN/'recommendations.csv',methods)
def redraw():
    params=read('truth-parameters.csv');scientific=read('scientific-acceptance.csv')
    for r in params:
        r['model']=int(r['model']);r['noise']=float(r['noise'])
        for key in ('truth','median','sigma'):r[key]=float(r[key])
    for r in scientific:
        r['model']=int(r['model'])
        for key in ('noise','singular_ratio_p50','undetermined'):r[key]=float(r[key])
    figures([r for r in evidence() if r['samples']==64],scientific,params)
if __name__=='__main__':
    if len(sys.argv)>1 and sys.argv[1]=='summary':recommend();speed();sampling()
    elif len(sys.argv)>1 and sys.argv[1]=='redraw':redraw()
    else:main()
