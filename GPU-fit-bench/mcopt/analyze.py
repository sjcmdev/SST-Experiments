"""Evidence aggregation. Every table is reconstructed from this job's raw outputs."""
from collections import defaultdict
from pathlib import Path
import csv
import json
import os
os.environ.update(OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1')
import sys
import numpy as np
from scipy.stats import binomtest, mannwhitneyu
import campaign as c

def read(path):
    with path.open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))
def groups(rows,keys):
    d=defaultdict(list)
    for r in rows:d[tuple(r[k] for k in keys)].append(r)
    return d
def bootstrap_ratio(a,b,rng):
    indices=rng.integers(0,len(a),(2000,len(a)));other=rng.integers(0,len(b),(2000,len(b)))
    numerator=np.mean(a[indices]**2,axis=1);denominator=np.mean(b[other]**2,axis=1)
    ratios=np.sqrt(numerator/np.maximum(denominator,1e-300));return np.quantile(ratios,[.025,.975])
def sampling():
    component=[];equiv=[];cells=[];rng=np.random.default_rng(31241)
    for done in sorted((c.RUN/'sampling').glob('*/complete.json')):
        dest=done.parent;rows=read(dest/'statistics.csv');identity=json.loads((dest/'identity.json').read_text());case=identity['case']['id'];noise=identity['noise']
        by=groups(rows,['kind','N','statistic','component']);rmse={};upper={}
        uncertainty={(r['statistic'],r['component']):float(r['reference_se']) for r in read(dest/'reference-uncertainty.csv')}
        ref_se={}
        for stat,j in {(k[2],k[3]) for k in by}:
            scale=1 if stat=='correlation' else max(float(by[('iid','20000','sigma',j)][0]['reference']),1e-300)
            ref_se[(stat,j)]=uncertainty[(stat,j)]/scale
        for key,rs in by.items():
            kind,N,stat,j=key;e=np.array([float(r['error_scaled']) for r in rs]);rmse[key]=float(np.sqrt(np.mean(e*e)))
            for base in (20000,30000):
                reference=np.array([float(r['error_scaled']) for r in by[('iid',str(base),stat,j)]])
                if kind=='iid':continue
                lo,hi=bootstrap_ratio(e,reference,rng);ratio=rmse[key]/max(float(np.sqrt(np.mean(reference*reference))),1e-300);upper[(kind,N,stat,j,base)]=float(hi)
                component.append(dict(case=case,noise=noise,kind=kind,N=int(N),statistic=stat,component=int(j),IID_N=base,RMSE_scaled=rmse[key],RMSE_ratio=ratio,ratio_CI_low=float(lo),ratio_CI_high=float(hi),reference_SE_scaled=ref_se[(stat,j)],reference_resolution_limited=bool(2*ref_se[(stat,j)]>.1),defined=bool(np.isfinite(ratio))))
        for kind in ('owen','owen_tangent'):
            for base in (20000,30000):
                for stat,j in sorted({(k[2],k[3]) for k in by}):
                    candidates=sorted(int(k[1]) for k in by if k[0]==kind and k[2:]==(stat,j))
                    target=rmse[('iid',str(base),stat,j)]
                    point=[n for n in candidates if all(rmse[(kind,str(k),stat,j)]<=target for k in candidates if k>=n)]
                    conservative=[n for n in candidates if all(upper[(kind,str(k),stat,j,base)]<=1 for k in candidates if k>=n)]
                    equiv.append(dict(case=case,noise=noise,kind=kind,IID_N=base,statistic=stat,component=int(j),N_equiv=min(point) if point else None,N_equiv_CI=min(conservative) if conservative else None,max_tested=max(candidates),reference_SE_scaled=ref_se[(stat,j)],reference_resolution_limited=bool(2*ref_se[(stat,j)]>.1)))
                selected=[r for r in equiv if r['case']==case and r['noise']==noise and r['kind']==kind and r['IID_N']==base]
                known=[r['N_equiv'] for r in selected];strict=[r['N_equiv_CI'] for r in selected]
                n=max(known) if all(x is not None for x in known) else None;ns=max(strict) if all(x is not None for x in strict) else None
                gates=read(dest/'acceptance.csv');matching=[r for r in gates if r['kind']==kind and int(r['N'])==(n or max(int(s) for s in candidates))]
                floor=max(2*r['reference_SE_scaled'] for r in selected)
                iid=[r for r in gates if r['kind']=='iid' and int(r['N'])==base]
                cells.append(dict(case=case,noise=noise,kind=kind,IID_N=base,N_equiv_all=n,N_equiv_all_CI=ns,components=len(selected),unmatched=sum(x is None for x in known),reference_2SE_max_scaled=floor,reference_resolved=bool(np.isfinite(floor) and floor<=.1),IID_baseline_gate_pass_reps=sum(r['quantile_convergence_gate']=='True' for r in iid),IID_baseline_reps=len(iid),acceptance_quantile_convergence_all=all(r['quantile_convergence_gate']=='True' for r in matching),max_quantile_shift_sigma=max(float(r['max_quantile_shift_sigma']) for r in matching),KS='RQMC calibration required',coverage='see coverage.csv'))
    c.savecsv(c.RUN/'precision-components.csv',component);c.savecsv(c.RUN/'N-equiv-components.csv',equiv);c.savecsv(c.RUN/'sampling-cells.csv',cells)
    return cells
def coverage():
    rows=[];paired=[]
    for path in (c.RUN/'coverage').glob('*/coverage.csv'):
        data=read(path)
        for key,rs in groups(data,['case','noise','kind','parameter','level','interval']).items():
            case,noise,kind,j,level,interval=key;k=sum(r['covered']=='True' for r in rs);n=len(rs);ci=binomtest(k,n).proportion_ci(confidence_level=.95,method='exact');nominal=int(level)/100
            rows.append(dict(case=case,noise=float(noise),kind=kind,parameter=int(j),level=int(level),interval=interval,outer=n,covered=k,rate=k/n,CI_low=ci.low,CI_high=ci.high,nominal_inside_CI=bool(ci.low<=nominal<=ci.high),mean_width=float(np.mean([float(r['width']) for r in rs])),flat_fraction=float(np.mean([r['flat']=='True' for r in rs]))))
        for key,rs in groups(data,['case','noise','parameter','level','interval']).items():
            iid={r['outer']:r for r in rs if r['kind']=='iid'};sob={r['outer']:r for r in rs if r['kind']=='owen_tangent'};ids=sorted(set(iid)&set(sob));delta=np.array([int(sob[i]['covered']=='True')-int(iid[i]['covered']=='True') for i in ids]);widths=[float(sob[i]['width'])/max(float(iid[i]['width']),1e-300) for i in ids]
            rng=np.random.default_rng(4132);boot=delta[rng.integers(0,len(ids),(4096,len(ids)))].mean(axis=1);lo,hi=np.quantile(boot,[.025,.975])
            paired.append(dict(case=key[0],noise=float(key[1]),parameter=int(key[2]),level=int(key[3]),interval=key[4],outer=len(ids),coverage_delta=float(delta.mean()),delta_CI_low=float(lo),delta_CI_high=float(hi),median_width_ratio=float(np.median(widths)),width_ratio_q5=float(np.quantile(widths,.05)),width_ratio_q95=float(np.quantile(widths,.95)),significant_extra_undercoverage=bool(hi<0)))
    c.savecsv(c.RUN/'coverage.csv',rows);c.savecsv(c.RUN/'coverage-paired.csv',paired);return rows

def ordering_summary():
    rows=[]
    for path in c.RUN.glob('ordering-*.csv'):
        if path.name=='ordering-summary.csv':continue
        data=read(path);by=groups(data,['order']);baseline=by[('natural',)]
        sigma=[k for k in baseline[0] if k.startswith('sigma_')]
        spread=np.std([[float(r[k]) for k in sigma] for r in baseline],axis=0,ddof=1)
        for (order,),rs in by.items():
            assert len(rs)==16,(path,order,len(rs))
            current=np.std([[float(r[k]) for k in sigma] for r in rs],axis=0,ddof=1)
            if order=='padded':
                assert [[r[k] for k in sigma] for r in rs]==[[r[k] for k in sigma] for r in baseline],'Padding first coordinates must preserve the same fit statistics'
            rows.append(dict(case=rs[0]['case'],points=int(rs[0]['points']),order=order,
                noise_mean_error_max=max(float(r['mean_error_max']) for r in rs),
                noise_variance_error_max=max(float(r['variance_error_max']) for r in rs),
                noise_correlation_max=max(float(r['noise_correlation_max']) for r in rs),
                sigma_estimator_SD_ratio_median=float(np.median(current/np.maximum(spread,1e-300))),
                sigma_estimator_SD_ratio_max=float(np.max(current/np.maximum(spread,1e-300)))))
    c.savecsv(c.RUN/'ordering-summary.csv',rows);return rows
def calibrated_ks():
    """Independent-scramble multiplier bootstrap; no IID KS p-value for a net."""
    rows=[];rng=np.random.default_rng(99812);replicates=4096;grid_size=2048
    cells=read(c.RUN/'sampling-cells.csv')
    for cell in cells:
        if cell['IID_N']!='20000':continue
        dest=c.RUN/'sampling'/f'{cell["case"]}-noise{float(cell["noise"]):g}';identity=json.loads((dest/'identity.json').read_text());kind=cell['kind'];holdout=c.RUN/'validation'/dest.name
        scope='diagnostic: precision-selection scrambles'
        if kind=='owen_tangent' and (holdout/'complete.json').exists():dest=holdout;scope='independent holdout after N selection'
        reference=np.load(dest/'reference.npz')['out'];raw=[np.load(dest/f'{kind}-{r:02}.npz')['out'] for r in range(16)]
        if scope.startswith('independent'):n=len(raw[0])
        else:
            relevant=[r for r in cells if r['case']==cell['case'] and r['noise']==cell['noise'] and r['kind']==kind]
            conservative=[int(r['N_equiv_all_CI']) for r in relevant if r['N_equiv_all_CI']];point=[int(r['N_equiv_all']) for r in relevant if r['N_equiv_all']];n=max(4096,max(conservative or point or [len(raw[0])]))
        outputs=[a[:n] for a in raw]
        for j in range(identity['case']['n']):
            ref=np.sort(reference['p'][:,j]);x=np.unique(np.quantile(ref,(np.arange(grid_size)+.5)/grid_size))
            left=np.searchsorted(ref,x,side='left')/len(ref);right=np.searchsorted(ref,x,side='right')/len(ref);F=np.column_stack([left,right]).ravel()
            cdfs=np.array([np.column_stack([np.searchsorted(np.sort(a['p'][:,j]),x,side='left')/n,np.searchsorted(np.sort(a['p'][:,j]),x,side='right')/n]).ravel() for a in outputs]);mean=cdfs.mean(axis=0);center=cdfs-mean
            between=float(np.max(np.r_[left[0],left[1:]-right[:-1],1-right[-1]]));assert between<=2/grid_size+2/len(ref)
            observed=float(np.max(np.abs(mean-F)));upper=observed+between;null=[]
            increments=np.diff(np.r_[0,F,1])
            for first in range(0,replicates,128):
                weights=rng.standard_normal((128,16));noise=weights@center/np.sqrt(16*15)
                bridge=np.cumsum(rng.standard_normal((128,len(F)+1))*np.sqrt(increments),axis=1);bridge=bridge[:,:-1]-F[None,:]*bridge[:,-1,None]
                null.extend(np.max(np.abs(noise-bridge/np.sqrt(len(ref))),axis=1))
            critical=float(np.quantile(null,.99));p=(1+np.sum(np.array(null)>=upper))/(replicates+1)
            rows.append(dict(case=cell['case'],noise=float(cell['noise']),kind=kind,N=n,parameter=j,scrambles=16,KS_mean_CDF_grid=observed,KS_upper_bound=upper,critical_alpha_01=critical,bootstrap_p=float(p),PASS=bool(upper<=critical),bootstrap_replicates=replicates,scope=scope+'; mean CDF; approximate finite-R calibration'))
    c.savecsv(c.RUN/'KS-calibrated.csv',rows)
def hybrid():
    summary=[];decisions=[]
    for path in (c.RUN/'hybrid').glob('*/timings.csv'):
        if not path.parent.name.endswith('-sharedsigma-fullgpu'):continue
        if not (path.parent/'complete.json').exists():continue
        data=read(path);medians={};by=groups(data,['series','mode'])
        for (series,mode),rs in by.items():
            a=np.array([float(r['cold_MC_ms']) for r in rs]);medians[(series,mode)]=float(np.median(a));q=np.quantile(a,[.25,.75]);case=rs[0]['case'];noise=float(rs[0]['noise'])
            cpu=np.array([float(r['cold_MC_ms']) for r in by[(series,'cpu24_avx2')]])
            summary.append(dict(case=case,noise=noise,series=series,mode=mode,N=int(rs[0]['N']),budget=int(rs[0]['budget']),chunk=int(rs[0]['chunk']),median_ms=float(np.median(a)),IQR_ms=float(q[1]-q[0]),q25_ms=float(q[0]),q75_ms=float(q[1]),CV=float(a.std(ddof=1)/a.mean()),reps=len(a),cpu_ratio=float(np.median(a)/np.median(cpu)),MW_p=float(mannwhitneyu(a,cpu,alternative='two-sided').pvalue),bit_identical=all(r['bit_identical']=='True' for r in rs),handed_mean=float(np.mean([float(r['handed']) for r in rs])),calibration_ms=float(rs[0]['calibration_ms'])))
        if len(by)==8:
            # Train the routing choice on run series; validate once on a distinct A/A workload seed.
            selected=min(('cpu24_avx2','gpu'),key=lambda m:medians[('run',m)])
            baseline=np.array([float(r['cold_MC_ms']) for r in by[('run',selected)]])
            for candidate in ('hybrid_state','predicted_split'):
                values=np.array([float(r['cold_MC_ms']) for r in by[('run',candidate)]])
                threshold=max(.05,3*baseline.std(ddof=1)/baseline.mean(),3*values.std(ddof=1)/values.mean())
                if medians[('run',candidate)]<medians[('run',selected)]*(1-threshold) and mannwhitneyu(values,baseline).pvalue<.05:selected=candidate
            best=min(medians[('aa',m)] for m in ('cpu24_avx2','gpu'));ratio=medians[('aa',selected)]/best
            decisions.append(dict(case=data[0]['case'],noise=float(data[0]['noise']),budget=int(data[0]['budget']),chunk=int(data[0].get('hybrid_chunk',data[0]['chunk'])),selected_from_run=selected,aa_ratio_to_best_single=ratio,within_5_percent=bool(ratio<=1.05),calibration_amortization='single-job predictor calibration included'))
    c.savecsv(c.RUN/'hybrid-summary.csv',summary);c.savecsv(c.RUN/'routing-decisions.csv',decisions);return summary
def timings():
    rows=[]
    for path in (c.RUN/'timing').glob('*/timings.csv'):
        if not (path.parent/'complete.json').exists():continue
        data=read(path);by=groups(data,['series','kind']);candidate=next(r for r in data if r['kind']=='owen_tangent')
        for baseline in ('iid20k','iid30k'):
            evidence=[]
            for series in ('run','aa'):
                if (series,baseline) not in by:continue
                a=np.array([float(r['total_ms']) for r in by[(series,'owen_tangent')]]);b=np.array([float(r['total_ms']) for r in by[(series,baseline)]])
                ratio=float(np.median(a)/np.median(b));cv_a=float(a.std(ddof=1)/a.mean()) if len(a)>1 else None;cv_b=float(b.std(ddof=1)/b.mean()) if len(b)>1 else None
                p=float(mannwhitneyu(a,b,alternative='two-sided').pvalue);threshold=max(.05,3*cv_a,3*cv_b) if cv_a is not None else None
                evidence.append(dict(series=series,before_ms=float(np.median(b)),after_ms=float(np.median(a)),ratio=ratio,reps=len(a),RQMC_CV=cv_a,IID_CV=cv_b,MW_p=p,decision_threshold=threshold,faster=bool(len(a)>=5 and 1-ratio>threshold and p<.05)))
            confirmed=len(evidence)==2 and all(r['faster'] for r in evidence)
            for r in evidence:rows.append(dict(case=candidate['case'],noise=float(candidate['noise']),IID_N=20000 if baseline=='iid20k' else 30000,RQMC_N=int(candidate['N']),confirmed_faster=confirmed,scope='noise+starts+typed binding+fits+statistics; no Core/GUI/HDF5',**r))
    c.savecsv(c.RUN/'full-MC-timing.csv',rows);return rows
def drop():
    rows=[]
    for done in (c.RUN/'sampling').glob('*/complete.json'):
        dest=done.parent;identity=json.loads((dest/'identity.json').read_text());n=identity['case']['n']
        for path in dest.glob('owen*.npz'):
            a=np.load(path)['out'];full=c.stats(a,n)
            for label,budget in [('K32',32),('K128',128),('K300',300),('p90',np.quantile(a['iterations'],.9))]:
                kept=a[a['iterations']<=budget]
                if len(kept)==len(a):continue
                shift=None
                if len(kept)>n:
                    sub=c.stats(kept,n);shift=max(float(np.max(np.abs(full[k]-sub[k])/np.maximum(full['sigma'],1e-300))) for k in ('q5','median','q95'))
                rows.append(dict(case=identity['case']['id'],noise=identity['noise'],rep=path.stem,policy=label,budget=float(budget),dropped=len(a)-len(kept),fraction_dropped=1-len(kept)/len(a),max_quantile_shift_sigma=shift,quantile_gate=bool(shift is not None and shift<=.1)))
    c.savecsv(c.RUN/'dropping.csv',rows)
def rng_impact():
    rows=[];summary=[]
    for done in sorted((c.RUN/'production-rng-controls/sampling').glob('*/complete.json')):
        old=done.parent;new=c.RUN/'sampling'/old.name
        if not (new/'complete.json').exists():continue
        info=json.loads((old/'identity.json').read_text());current=json.loads((new/'identity.json').read_text())
        assert info['case']==current['case'] and info['noise']==current['noise'],'RNG controls must use the same physical fixture'
        before=json.loads((old/'reference.json').read_text());after=json.loads((new/'reference.json').read_text())
        assert before['binary_sha256']==after['binary_sha256'],'RNG comparison must keep native solver identity'
        x=np.load(old/'reference.npz')['out'];y=np.load(new/'reference.npz')['out'];n=info['case']['n']
        assert x.dtype==y.dtype==c.DT and len(x)==len(y)==262144
        a=c.stats(x,n);b=c.stats(y,n)
        se=[{(r['statistic'],int(r['component'])):float(r['reference_se']) for r in read(p/'reference-uncertainty.csv')} for p in (old,new)]
        for stat in a:
            for j,(left,right) in enumerate(zip(a[stat],b[stat])):
                scale=1 if stat=='correlation' else max(float(b['sigma'][j]),1e-300)
                rows.append(dict(case=info['case']['id'],noise=info['noise'],statistic=stat,component=j,
                    production_rng=float(left),independent_IID=float(right),delta_scaled=float((left-right)/scale),
                    delta_block_SE_scaled=float(np.hypot(se[0][(stat,j)],se[1][(stat,j)])/scale),
                    defined=bool(np.isfinite(left) and np.isfinite(right))))
        summary.append(dict(case=info['case']['id'],noise=info['noise'],objective=info['case']['objective'],N=len(x),
            max_quantile_shift_sigma=max(float(np.max(np.abs(a[k]-b[k])/np.maximum(b['sigma'],1e-300))) for k in ('q5','median','q95')),
            max_mean_shift_sigma=float(np.max(np.abs(a['mean']-b['mean'])/np.maximum(b['sigma'],1e-300))),
            max_abs_sigma_ratio_minus1=float(np.max(np.abs(a['sigma']/np.maximum(b['sigma'],1e-300)-1))),
            production_converged=c.convergence(x),independent_converged=c.convergence(y)))
    c.savecsv(c.RUN/'rng-law-impact.csv',rows);c.savecsv(c.RUN/'rng-law-impact-summary.csv',summary)
    return summary

def figures():
    os.environ['MPLCONFIGDIR']=str(c.RUN/'mpl-cache');sys.path.insert(0,str(c.OLD/'deps'))
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    precision=read(c.RUN/'precision-components.csv') if (c.RUN/'precision-components.csv').exists() else []
    if precision:
        rows=[r for r in precision if r['N']=='4096' and r['IID_N']=='20000'];g=groups(rows,['kind','statistic']);fig,ax=plt.subplots(figsize=(10,5))
        for kind,color in [('owen','#3465a4'),('owen_tangent','#b34d24')]:
            labels=['mean','median','sigma','q5','q95','correlation'];a=[np.array([float(r['RMSE_ratio']) for r in g.get((kind,k),[])]) for k in labels]
            ax.plot(labels,[np.nanmedian(v) for v in a],marker='o',label=kind,color=color)
            ax.fill_between(labels,[np.nanquantile(v,.1) for v in a],[np.nanquantile(v,.9) for v in a],alpha=.15,color=color)
        ax.axhline(1,color='black',linestyle='--');ax.set_ylabel('RMSE N4096 / IID N20000');ax.set_yscale('log');ax.legend();ax.set_title('16 independent scrambles; median and 10–90% across cells/components')
        fig.tight_layout();fig.savefig(c.RUN/'sampling-precision.png',dpi=150);plt.close(fig)
    cov=read(c.RUN/'coverage.csv') if (c.RUN/'coverage.csv').exists() else []
    if cov:
        fig,axes=plt.subplots(1,2,figsize=(11,4))
        for ax,level in zip(axes,(68,95)):
            for kind,color in [('iid','#3465a4'),('owen_tangent','#b34d24')]:
                rs=[r for r in cov if int(r['level'])==level and r['kind']==kind and r['interval']=='percentile'];x=np.arange(len(rs));offset=-.12 if kind=='iid' else .12
                ax.errorbar(x+offset,[float(r['rate']) for r in rs],yerr=[[float(r['rate'])-float(r['CI_low']) for r in rs],[float(r['CI_high'])-float(r['rate']) for r in rs]],fmt='.',alpha=.65,color=color,label=kind)
            ax.axhline(level/100,color='black',linestyle='--');ax.set_ylim(0,1.02);ax.set_title(f'{level}% percentile intervals');ax.set_xlabel('case / noise / parameter');ax.legend()
        fig.tight_layout();fig.savefig(c.RUN/'coverage.png',dpi=150);plt.close(fig)
    h=read(c.RUN/'hybrid-summary.csv') if (c.RUN/'hybrid-summary.csv').exists() else []
    h=[r for r in h if r['budget']=='8']
    if h:
        keys=sorted({(r['case'],r['noise']) for r in h});fig,ax=plt.subplots(figsize=(11,5));x=np.arange(len(keys));width=.2
        for j,mode in enumerate(('cpu24_avx2','gpu','hybrid_state','predicted_split')):
            vals=[next((float(r['median_ms'])/1000 for r in h if (r['case'],r['noise'])==k and r['mode']==mode and r['series']=='aa'),np.nan) for k in keys]
            selected=[next((r for r in h if (r['case'],r['noise'])==k and r['mode']==mode and r['series']=='aa'),None) for k in keys]
            lower=[v-float(r['q25_ms'])/1000 if r else 0 for v,r in zip(vals,selected)];upper=[float(r['q75_ms'])/1000-v if r else 0 for v,r in zip(vals,selected)]
            ax.bar(x+(j-1.5)*width,vals,width,label=mode,yerr=[lower,upper],capsize=2)
        ax.set_xticks(x,[f'{a}\n{b}%' for a,b in keys],rotation=30,ha='right');ax.set_ylabel('generation + fitting + statistics [s]');ax.set_title('K8; A/A median + Q1–Q3; GPU full batch; split includes calibration');ax.legend();fig.tight_layout();fig.savefig(c.RUN/'hybrid-wall.png',dpi=150);plt.close(fig)
def main():
    sampling();coverage();hybrid();timings();drop();ordering_summary();calibrated_ks();rng_impact();figures();print('Aggregated current completed evidence',flush=True)
if __name__=='__main__':main()
