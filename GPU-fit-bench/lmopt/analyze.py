"""Produce evidence tables/PNG/report, without changing product or thresholds."""
import os
os.environ.update(OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',MKL_NUM_THREADS='1')
import sys
sys.dont_write_bytecode=True
import importlib.util
from pathlib import Path
import json
import csv
import hashlib
from collections import Counter,defaultdict
import numpy as np
from scipy import stats

HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('lmopt_analysis_experiment',HERE/'campaign.py')
e=importlib.util.module_from_spec(spec);spec.loader.exec_module(e)
RUN=e.RUN
sys.path.insert(0,str(e.OLD/'deps'))
os.environ['MPLCONFIGDIR']=str(RUN/'mpl-cache')
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

def readcsv(path):
    with path.open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))

def aggregate():
    summary={};pooled={}
    for label in ('screen','gate'):
        rows=[r for p in (RUN/label).glob('*_seed*.json') for r in json.loads(p.read_text()) if r['method']!='VARPRO_analytic']
        rows += [r for p in (RUN/(label+'-varpro')).glob('*_seed*.json') for r in json.loads(p.read_text())]
        for r in rows:
            r['counters_measured']=r['method']!='LM425'
            if not r['counters_measured']:
                for field in ('calls','jacobians','retries'):r[field]=None
        e.savecsv(RUN/(label+'.csv'),rows)
        by=defaultdict(list);iterations=defaultdict(list);svd_times=defaultdict(list)
        for r in rows:by[r['method']].append(r)
        for folder in (label,label+'-varpro'):
          for p in (RUN/folder).glob('*_seed*.npz'):
            with np.load(p) as data:
                for method in data.files:
                    if folder==label and method=='VARPRO_analytic':continue
                    a=data[method];iterations[method].append(a['iterations'].copy())
                    svd_times[method].extend(a['cert_ms'][a['ratio']>0].tolist())
        for name,rs in by.items():
            it=np.concatenate(iterations[name]);key=f'{label}/{name}'
            pooled[key]=dict(cells=len(rs),draws=len(it),median_iter=float(np.median(it)),p95_iter=float(np.quantile(it,.95)),wall_fit_median_us=float(np.median([r['fit_ms_p50']*1000 for r in rs])),batch_wall_seconds=float(sum(r['wall_ms'] for r in rs)/1000),chi_violations=sum(r['chi_worse'] for r in rs),contract_pass=sum(r['contract'] for r in rs),distribution_pass=sum(r['distribution_gate'] for r in rs),finite_min=min(r['finite'] for r in rs),stationary_mean=float(np.mean([r['converged'] for r in rs])),certificate_attempts=sum(r['certificate_attempts'] for r in rs),certificate_passes=sum(r['certificate_passes'] for r in rs),certificate_ms=sum(r['certificate_ms'] for r in rs))
            pooled[key]['certificate_us_per_fit']=1000*pooled[key]['certificate_ms']/len(it)
            pooled[key]['certificate_us_per_attempt']=1000*pooled[key]['certificate_ms']/max(1,pooled[key]['certificate_attempts'])
            svd=np.asarray(svd_times[name])*1000
            pooled[key].update(completed_SVD=len(svd),completed_SVD_certificate_median_us=float(np.median(svd)) if len(svd) else 0.,completed_SVD_certificate_p95_us=float(np.quantile(svd,.95)) if len(svd) else 0.)
        summary[label]=dict(cells=len(list((RUN/label).glob('*_seed*.npz'))),methods=dict(Counter(r['method'] for r in rows)))
    e.dump(RUN/'pooled-summary.json',pooled);e.dump(RUN/'completeness.json',summary)
    return pooled

def timing():
    path=RUN/'timing.csv'
    if not path.exists():return []
    rows=readcsv(path);result=[]
    for case in sorted({r['case'] for r in rows}):
      for series in ('first','confirmation'):
        base=[float(r['wall_ms']) for r in rows if r['case']==case and r['series']==series and r['method']=='LM425']
        a,aa=base[::2],base[1::2]
        for method in ('guarded','VARPRO_analytic'):
            candidate=[float(r['wall_ms']) for r in rows if r['case']==case and r['series']==series and r['method']==method]
            cv=max(np.std(a,ddof=1)/np.mean(a),np.std(aa,ddof=1)/np.mean(aa),np.std(candidate,ddof=1)/np.mean(candidate));med=np.median(a);cm=np.median(candidate);delta=1-cm/med;p=stats.mannwhitneyu(a,candidate,alternative='two-sided').pvalue
            result.append(dict(case=case,series=series,method=method,reference_median_ms=float(med),AA_median_ms=float(np.median(aa)),candidate_median_ms=float(cm),baseline_IQR_ms=float(np.subtract(*np.quantile(a,[.75,.25]))),candidate_IQR_ms=float(np.subtract(*np.quantile(candidate,[.75,.25]))),reference_n=len(a),candidate_n=len(candidate),wall_reduction=float(delta),CV=float(cv),p=float(p),gain_gate=bool(delta>max(.05,3*cv) and p<.05)))
    e.savecsv(RUN/'timing-summary.csv',result);return result

def closure():
    rows=[]
    for label in ('closure-screen','closure-confirmation','closure-hard'):
        path=RUN/(label+'-metrics.csv')
        if path.exists():rows.extend({**r,'campaign':label} for r in readcsv(path) if r['method']!='VARPRO_analytic')
        candidate={'closure-screen':'closure-varpro','closure-confirmation':'confirmation-varpro','closure-hard':'hard-varpro'}[label]
        path=RUN/(candidate+'-metrics.csv')
        if path.exists():rows.extend({**r,'campaign':label} for r in readcsv(path))
    if rows:e.savecsv(RUN/'closure-all-metrics.csv',rows)
    return rows

def figure(pooled,cl):
    fig,ax=plt.subplots(2,2,figsize=(13,9))
    fig.subplots_adjust(left=.08,right=.96,bottom=.08,top=.89,hspace=.35,wspace=.25)
    names=['LM425','guarded','VARPRO_analytic'];colors=['#475569','#0f766e','#b45309']
    a=ax[0,0];rates=[100*pooled['screen/'+n]['contract_pass']/pooled['screen/'+n]['cells'] for n in names];bars=a.bar(names,rates,color=colors)
    a.bar_label(bars,labels=[f'{pooled["screen/"+n]["contract_pass"]}/{pooled["screen/"+n]["cells"]}' for n in names],padding=4);a.set(ylim=(0,112),ylabel='Contract PASS cells [%]',title='688-cell map, N64; legacy VARPRO N/A')
    a=ax[0,1];rows=json.loads((RUN/'counterexamples.json').read_text());a.scatter(range(1,10),[r['rank_ratio'] for r in rows],c=['#b45309' if r['bound'] else '#475569' for r in rows]);a.axhline(1e-6,color='#0f766e',ls='--',label='guard threshold');a.axhline(1e-8,color='gray',ls=':',label='scientific rank threshold');a.set(yscale='log',xlabel='lmtune counterexample (5 + 4)',ylabel='smin / smax of relative J',title='All nine endpoints fail rank certificate');a.legend(fontsize=8);a.text(.02,.05,'orange: bound; grey: interior',transform=a.transAxes,fontsize=8)
    a=ax[1,0];x=np.arange(3);a.bar(x-.17,[pooled['screen/'+n]['median_iter'] for n in names],width=.34,color=colors,label='median');a.bar(x+.17,[pooled['screen/'+n]['p95_iter'] for n in names],width=.34,color=colors,alpha=.4,label='p95');a.set(xticks=x,xticklabels=names,ylabel='Iterations, all draws',title='Bare solver425, cap300');a.legend()
    a=ax[1,1];screen=[r for r in cl if r['campaign']=='closure-screen'];labels=[];counts=[]
    for method in names:
        rs=[r for r in screen if r['method']==method and r['cell'].endswith('_floor')];labels.append(method);counts.append([sum(r['status']==s for r in rs) for s in ('PASS','UNDETERMINED','FAIL')])
    counts=np.asarray(counts);bottom=np.zeros(3)
    for i,(status,col) in enumerate(zip(('PASS','UNDETERMINED','FAIL'),('#0f766e','#cbd5e1','#b45309'))):a.bar(labels,counts[:,i],bottom=bottom,color=col,label=status);bottom+=counts[:,i]
    a.set(ylabel='Parameter rows',title='MAIN statistical closure: floor, K64 / inner N128');a.legend(fontsize=8,ncol=3,loc='upper center')
    fig.suptitle('lmopt1: guarded stop and analytic variable projection',fontsize=15)
    fig.savefig(RUN/'lmopt1-overview.png',dpi=180,bbox_inches='tight',pad_inches=.2);plt.close(fig)

def verify():
    assert len(list((RUN/'screen').glob('*_seed*.npz')))==688
    assert len(list((RUN/'gate').glob('*_seed*.npz')))==328
    assert len(list((RUN/'screen-varpro').glob('*_seed*.npz')))==624
    assert len(list((RUN/'gate-varpro').glob('*_seed*.npz')))==200
    for label in ('screen','gate','closure-screen','closure-confirmation','closure-hard'):
        identity=json.loads((RUN/label/'manifest.json').read_text())['sha256']
        assert all(e.sha(p)==h for p,h in identity.items()),('experiment source drift',label)
    for label,N in [('screen',64),('gate',20000)]:
      for path in (RUN/label).glob('*_seed*.npz'):
        with np.load(path) as a:
            assert all(len(a[k])==N for k in a.files)
            assert set(a.files)==({'LM425','guarded'} if path.stem.startswith('HZB_') else {'LM425','guarded','VARPRO_analytic'})
            assert not np.any(a['guarded']['chi']>a['LM425']['chi']*(1+1e-8)),('guard chi violation',path)
    for label,N in [('screen-varpro',64),('gate-varpro',20000)]:
      for path in (RUN/label).glob('*_seed*.npz'):
        with np.load(path) as a,np.load(RUN/label.removesuffix('-varpro')/path.name) as reference:
            assert a.files==['VARPRO_analytic'] and len(a['VARPRO_analytic'])==N
            data=a['VARPRO_analytic'];assert np.isfinite(data['chi']).all() and np.isfinite(data['p']).all()
            actual=int(np.sum(data['chi']>reference['LM425']['chi']*(1+1e-8)))
            assert actual==json.loads(path.with_suffix('.json').read_text())[0]['chi_worse'],('chi accounting',path)
    source=json.loads((RUN/'initial-identity.json').read_text())['product_source'];unchanged={p:e.sha(p)==h for p,h in source.items()}
    drift=json.loads((RUN/'external-source-drift.json').read_text())
    for row in drift:
        if 'pinned' in row:assert e.sha(row['pinned'])==row['initial']
    assert {Path(p).name for p,ok in unchanged.items() if not ok}<={'lm_core.hpp','nm_real.hpp','gpu_backend.hpp'},'unexpected external source drift'
    reused=json.loads((RUN/'reused-source-sha256.json').read_text());assert all(e.sha(p)==h for p,h in reused.items()),'read-only harness source drift'
    for label in ('closure-screen','closure-confirmation','closure-hard'):
        identity=json.loads((RUN/label/'closure-source.json').read_text())
        assert all(e.sha(p)==h for p,h in identity.items()),('closure source drift',label)
        config=json.loads((RUN/label/'manifest.json').read_text())['config']
        expected=sum((3 if variant=='floor' else 2)*config['K']//16 for c in config['cases'] for pct in config['noise'] for variant in config['variants'])
        assert len(list((RUN/label).glob('*__*.json')))==expected,('closure checkpoint count',label)
    for label,count in [('screen-varpro',624),('gate-varpro',200),('closure-varpro',400),('confirmation-varpro',512),('hard-varpro',64)]:
        identity=json.loads((RUN/label/'varpro-source.json').read_text());assert all(e.sha(p)==h for p,h in identity.items()),('VARPRO source drift',label)
        if 'closure' in label or label in ('confirmation-varpro','hard-varpro'):assert len(list((RUN/label).glob('*__*.json')))==count
    e.dump(RUN/'final-identity.json',dict(live_product_unchanged=unchanged,pinned_initial_sources=True,experiment={str(p):e.sha(p) for p in list(HERE.glob('*.*'))+list((HERE/'build').glob('*.hpp'))+[HERE/'build/Release/lmopt.dll',HERE/'build/Release/lmopt_varpro.dll',HERE/'build/varpro.cpp',HERE/'build/Release/gpu_confirm.exe']}))

def report(p,t,cl):
    screen=p['screen/guarded'];var=p['screen/VARPRO_analytic'];gate=p.get('gate/guarded',{});vg=p.get('gate/VARPRO_analytic',{})
    cs=json.loads((RUN/'closure-screen-summary.json').read_text()) if (RUN/'closure-screen-summary.json').exists() else {}
    cs={name:dict(statistical=dict(Counter(r['status'] for r in cl if r['campaign']=='closure-screen' and r['method']==name and r['cell'].endswith('_floor'))),physical=dict(Counter(r['physical_status'] for r in cl if r['campaign']=='closure-screen' and r['method']==name and r['cell'].endswith('_floor')))) for name in e.METHODS.values()}
    def counts(label):return {name:dict(statistical=dict(Counter(r['status'] for r in cl if r['campaign']==label and r['method']==name)),physical=dict(Counter(r['physical_status'] for r in cl if r['campaign']==label and r['method']==name))) for name in e.METHODS.values()}
    cc=counts('closure-confirmation');ch=counts('closure-hard')
    lines=['# lmopt1 — G10 guarded stop + analytic VARPRO','Headless; MCP gui niedostępne. 2026-12-03. Produkt JFM read-only; bez git.',
      '- **MAIN: brak globalnego closure PASS.** Nominalne 4p floor/1%, K8192/N128: wszystkie trzy metody 4/4 statistical PASS i 4/4 WORKING physical PASS.',
      f'- Guarded stop: mapa **{screen["contract_pass"]}/688 PASS**, zero χ² violations; certyfikat akceptuje {screen["certificate_passes"]}/{screen["draws"]} draws.',
      f'- Dwa seeds N20k: guarded **{gate.get("contract_pass",0)}/{gate.get("cells",0)} PASS**, χ² violations={gate.get("chi_violations",0)}.',
      f'- Analytic VARPRO: screen **{var["contract_pass"]}/624 PASS**, χ² violations={var["chi_violations"]}; N20k dwóch seeds **{vg.get("contract_pass",0)}/{vg.get("cells",0)} PASS**.',
      '- Guard: potwierdzony zysk wall 47% dla nominal6p i 23% dla nominal7p; dla nominal4p pierwsza seria nie spełnia CV gate.',
      '- **Propozycja: zachować LM425 default.** Guard jako kandydat opt-in w regularnych komórkach; VARPRO bez globalnego wdrożenia.',
      '- Wszystkie 9 kontrprzykładów przeanalizowano i odtworzono: rank guard odrzuca każdy, koszt LM425 odzyskany.',
      '- Exact Golub–Pereyra reduced J, bounded active-set QR; signed_sigma only, legacy N/A.',
      f'- Certificate cost screen: {screen["certificate_us_per_attempt"]:.2f} µs/attempt, {screen["certificate_us_per_fit"]:.2f} µs/fit; uwzględniony w wall.',
      '- GPU potwierdza current/J/χ² na CPU endpoints wszystkich 3 metod; nie jest portem solverów ani pomiarem ich GPU wall.',
      '- Build/test MSVC Release/AVX2 w `GPU-fit-bench/lmopt/build`; CTest i raw evidence w tym katalogu zadania.',
      '', '## Metoda i zakres',
      '[Protokół ustalony przed pomiarem](methodology.md), [warunki](conditions.txt), [tożsamość początkowa](initial-identity.json). Nowe pliki tylko w `GPU-fit-bench/lmopt/`, evidence tutaj; żądana append-only sekcja G10 w Vault. Brak zmian JFM/Drobiazg31–32, callerów produktu i sampling/hybrid. Reuse lmtune cases, noise, starts, map i distribution gates. Bare LM425 cap300 w mapie/gate; pełny fitSample LM→NM→polish w closure. R2, rollback method0. Nie utożsamiać standalone solver wall z pełnym Core/GUI/HDF5 job wall.',
      '', '## Dziewięć kontrprzykładów i certyfikat',
      '[Każdy draw, rank, weak direction, GN i recovered cost](counterexamples.json), [CSV](counterexamples.csv). Pięć drawów seed93124 i cztery seed82731. Każdy ma smin/smax<1e−8; sześć leży na bound. Gradient normalizowany kolumnami nie ogranicza ruchu w niemal nieobserwowalnej kombinacji parametrów. GN krok w takich kierunkach bywa ogromny i nie jest wiarygodną obietnicą zysku; mały predicted gain również sam nie wystarcza (np. T306/9742).',
      'Certyfikat przy pierwszym gtol≤1e−8: odległość bounds>1e−6 relative scale, one-sided Jacobi SVD bez JᵀJ, ratio>1e−6, GN predicted decrease≤1e−10·χ² i max relative GN step≤1e−5. Jeden attempt; przy odmowie kontynuowany dokładnie historyczny LM425 state/polish. To lokalny certyfikat numeryczny, nie dowód globalnego minimum ani poprawnej uncertainty. Próg ustalono przed mapą; nie rozszerzano whitelist po wynikach.',
      f'[Certificate costs](screen.csv): {screen["certificate_attempts"]} attempts, {screen["certificate_passes"]} accepted; aggregate {screen["certificate_ms"]:.1f} ms per-fit elapsed. Completed direct-J SVD: {screen["completed_SVD"]}; median/p95 całego takiego certificate (rebuild J+SVD+GN) {screen["completed_SVD_certificate_median_us"]:.2f}/{screen["completed_SVD_certificate_p95_us"]:.2f} µs. Pozostałe attempts mogą odmówić przed SVD na bounds. Per-fit wall clocks nakładają się na 6 threads, więc ich suma nie jest batch wall. W wall certificate jest wliczony; build/I/O/noise/diagnostics poza pomiarem.',
      '', '## Analytic VARPRO i bounds',
      'Drobiazg: I=d(q)+G1·u(q)+G2·u(q)^alpha−Iph, q=(I0,A,Rs,alpha), u=V−Rs·d. Parametry liniowe eliminowane w każdym eval; 4p→3+1, 6p→4+2, 7p→4+3. Bounds conductance są odwrócone: [1/Rmax,1/Rmin]. Enumeracja3^k active sets, reorthogonalized QR free columns, minimum po wszystkich feasible faces; nie unconstrained solve+clamp. Rank threshold QR1e−13, przy degeneracji sprawdzane pozostałe faces. Przy stałym active set pochodne active amplitudes=0; zmiana active set jest piecewise smooth.',
      'Dla r=f−y, A_F=QR: Jred=(I−QQᵀ)Jfixed−Q·R⁻ᵀ·(dA_Fᵀr). Uwzględniony jest drugi człon Golub–Pereyra; nie użyto przybliżenia Kaufman. [Źródło pierwotne: O’Leary–Rust §2.3](https://www.cs.umd.edu/~oleary/software/varpro.pdf); zastosowanie do bounded active faces jest wyprowadzeniem tego jobu. [Finite-difference self-check interior/active bounds](derivative-checks.json) sprawdza reduced residual, bez FD w solverze. Produktowy current/J nadal źródłem modelu. Pilot scalar projection wykonuje dodatkowe przebiegi modelu/QR; baseline/guard objective korzysta z AVX2, więc wall nie dowodzi granicy wydajności zoptymalizowanej biblioteki VARPRO.',
      'Dodatkowy test wykazał błąd pierwotnego QR cutoff: zależność rank od nominalnych jednostek amplitud, m.in. Iph=0. Poprawiono go na diagonal/original-column-norm>1e−13. [Regression](projection-scale-check.json) daje ten sam bounded projection dla zerowego i dodatniego nominalnego Iph; wcześniejszy wariant dawał χ²10288.70 zamiast72.35 przy tym samym q. **Wszystkie końcowe wyniki VARPRO przeliczono** w `screen-varpro/`, `gate-varpro/`, `closure-varpro/`, `confirmation-varpro/`, `hard-varpro/`. LM425/guard używają niezmienionego, już zmierzonego `lmopt.dll`; final VARPRO ma oddzielny `lmopt_varpro.dll` w tym samym build dir. Stary VARPRO w pierwotnych NPZ jest pilotem i nie wchodzi do tabel.',
      'Rs nie jest liniowym parametrem: wchodzi do Lambert-W i u. I0/A/alpha też pozostają nonlinear. W standardowym implicit modelu, gdzie u=V−Rs·I_total, shunty/Iph oddziałują zwrotnie przez Rs i prosta separacja nie obowiązuje; tego modelu nie podmieniono. LogLegacy/log objective nie jest równoważny weighted LS amplitud: VARPRO ma N/A, bez zmiany objective. Stałe point sigma przy signed_sigma obejmują observed-data weights w closure, zamrożone podczas pojedynczego fitu.',
      '[Dwanaście najgorszych failures mapy i kontrolne starts](varpro-failures.json): przy tych samych y start VARPRO z endpointu425 odzyskuje jego minimum. Część oryginalnych starts prowadzi do innego bounded minimum (alpha lower/Rsh2 upper), z bardzo małym projected gradient; sam continuation425 potrafi tam pozostać. Inne draws kończą damping/cap i continuation pomaga. To zmiana basin/outer policy, nie dowód, że poprawny analytic J lub linear projection gwarantuje lepszy endpoint. Nie dodano po obejrzeniu wyników multistart ani tail selection.',
      '', '## Mapa i pełny method-vs-LM425 gate',
      '688×N64: 548 grid +12 nominal +64 owner-HZB legacy +64 HZB matched signed. Ta sama mapa i scopes co lmtune1. Gate: 41 cases×4noise×N20k przy **obu** seeds (93124/713 i82731/82023); drugiego seed nie ograniczono do czterech wcześniejszych cases. Noise0.5/1/3/5%, frozen identical y/sigma/starts dla metod. PCG64 IID domain: to kontrolowany solver comparison, nie reprodukcja production RNG law. Bound i capped draws pozostają w populacji.',
      'Free mask obejmuje wszystkie parametry danego modelu. Dof pozostaje m−p_total także po eliminacji amplitud. Fixed masks i inne modele nie są zakresem tego pilota; nie przenosić na nie propozycji wdrożenia bez osobnego gate.',
      '| method | median/p95 iter, N64; N20k×2 | median fit wall [µs], N64; N20k×2 | χ² violations N64 / N20k×2 | contract PASS N64 / N20k×2 | when to use |',
      '|---|---:|---:|---:|---:|---|']
    for name in e.METHODS.values():
        a=p['screen/'+name];b=p.get('gate/'+name,{})
        use={'LM425':'default; closure ograniczenia nadal jawne','guarded':'regularne 4p interior/full-rank; opt-in po closure i wall','VARPRO_analytic':'signed_sigma eksperyment; brak globalnego kontraktu'}[name]
        lines.append(f'| {name} | {a["median_iter"]:g}/{a["p95_iter"]:g}; {b.get("median_iter",0):g}/{b.get("p95_iter",0):g} | {a["wall_fit_median_us"]:.1f}; {b.get("wall_fit_median_us",0):.1f} | {a["chi_violations"]} / {b.get("chi_violations",0)} | {a["contract_pass"]}/{a["cells"]} / {b.get("contract_pass",0)}/{b.get("cells",0)} | {use} |')
    lines+=['','Wall fit w tabeli jest medianą per-cell medians. Screening ma jeden batch/cell i concurrent campaigns; te wartości służą opisowi kosztu, nie rankingowi speed-up. [Per-cell map](screen.csv), [pełny gate](gate.csv), [pooled iterations/costs](pooled-summary.json). Contract=χ² increase≤1e−8 + q5/q50/q95 shifts≤0.1 sigma_MC + KS p≥.01 + zero finite loss + stationary loss≤0.5pp. To distribution contract; nie utożsamiać go z scientific acceptance lub closure PASS.',
      '', '## MAIN: known-truth closure i WORKING physical thresholds',
      'Użyto bez zmian `closure_gate.replica/metrics` i `audit_high_power.physical`: świeży produkcyjny prefit+window, point fit oraz MC tej samej polityki, LM425→NM→polish, limits2500/1500. Zmieniane oba LM phases; NM i flat diagnostic bez zmian. Outer PCG64 Gaussian niezależny, inner noise/start±5% jak produkt; żadnej selekcji po stationarity. >=3 finite members, failed outer pipeline liczy noncoverage. Wywołanie przez adapter.py z typed arrays. Baseline pełnego fitSample jest bit-identical z istniejącą closure DLL w self-check.',
      'Screen:25truth×4noise×2objectives×K64/N128 dla LM/guard; VARPRO tylko100floor cells. Confirmation z odrębnymi seeds: nominal4p floor1%, K8192; trudne nominal6p/7p floor1%, K512. 99% pointwise CI, bias±0.1sigma, width.95–1.05, coverage±2pp; empirical fourth-moment SE, żadnego globalnego PASS z wielu pointwise tests. CRB local fixed-design diagnostic po adaptive window, nie globalna granica. Robocze progi fizyczne stosowane osobno: I0±.05decade, A±.02, Rs/Rsh±5%, alpha±.05, G2@1V±5%, Iph±1%; tinyRs voltage drop≤.01 A·kT/q. Flat/bound/skew/rank veto physical PASS.',
      '| campaign / method | statistical PASS / U / FAIL (parameter rows) | physical WORKING_PASS / U / WORKING_FAIL |','|---|---:|---:|']
    for label,summary in [('K64 signed floor',cs),('K8192 4p',cc),('K512 6p/7p',ch)]:
        for name,r in summary.items():
            s=r['statistical'];ph=r['physical'];lines.append(f'| {label} / {name} | {s.get("PASS",0)} / {s.get("UNDETERMINED",0)} / {s.get("FAIL",0)} | {ph.get("WORKING_PASS",0)} / {ph.get("UNDETERMINED",0)} / {ph.get("WORKING_FAIL",0)} |')
    lines+=['','Tabela MAIN porównuje ten sam signed-floor zakres wszystkich3 metod. Dodatkowe100 legacy cells LM/guard są w CSV i closure-screen-summary.json; VARPRO ma tam N/A. [Wszystkie metryki, sigma calibration/pulls/coverage/CRB i physical CIs](closure-all-metrics.csv). K64 i K512 są ograniczone mocą; U nie oznacza PASS. Słaby rank/bounds może psuć calibration także niezmienionego425. Wynik candidate-vs-reference nie naprawia estimator closure; dlatego metoda z parity PASS nie dostaje globalnego release PASS.',
      'mcopt1 ujawnił overlap RNG v1: kolejne inner draws nie są idealnie IID (m.in. squared noise). Zakontraktowany v1 zachowano dla wszystkich metod; niezależne outer measurements badają rzeczywiste coverage estimatorów tej law. Finite-N pull-width factor jest normal/IID approximation; raw width i coverage pozostają w CSV. Nie interpretować inner KS jako certyfikacji produkcyjnej niezależności. Podczas jobu współdzielone źródła zmieniły się zewnętrznie na RNG v2; wyniki tego raportu **nie walidują v2**. Ponowne closure na v2 przed wdrożeniem; Sobol/hybrid nie dublowane.',
      'Po zakończeniu pełnego N20k gate screen closure wznowiono z 6→18 niezależnych outer processes, nadal po jednym native thread/fit. N/K, seeds, thresholds, source/DLL i wszystkie już zapisane replicas pozostały identyczne; zmieniono wyłącznie scheduler budget. [Snapshot wcześniejszego manifestu i komplet receipt hashes](worker-schedule-proof.json), [exact replay dwóch zapisanych replicas guard/VARPRO](worker-resume-self-check.json). Timing poniżej wykonano dopiero po zakończeniu kampanii.',
      '[Koszt pełnej ścieżki, T201 floor przy czterech noise levels](fallback-diagnostic.json): 254/256 zwróconych outer estimates na metodę. Średni per-outer MC fallback fraction: 27.18% LM425, 27.18% guard, 28.90% VARPRO; point fallback odpowiednio24.41/24.41/31.10%. Część kosztu stanowi NM rescue, którego sam wcześniejszy stop LM nie usuwa. To diagnostyka wybranej trudnej komórki, nie kontrolowany benchmark pełnego MC.',
      '', '## Powtarzany wall i certificate overhead',
      '[Raw timing](timing.csv), [IQR/CV/U-test/A-A](timing-summary.csv). 6workers, N1024, noise1%, fixed seeds, warmup; 5 interleaved repetitions +5 A/A, dwie serie. Własne numeric campaigns zakończone przed timingiem; benchmark pod build-lock, inne owner jobs pozostają możliwym contention. Zysk potwierdzony tylko gdy obie serie delta>max(5%,3CV) i Mann–Whitney p<.05. Wall dotyczy standalone batch solves z dispatch, bez data generation, I/O i final diagnostics.',
      '| case | method | baseline / candidate [ms], first | baseline / candidate [ms], confirmation | confirmed gain |','|---|---|---:|---:|---|']
    for case in sorted({r['case'] for r in t}):
      for method in ('guarded','VARPRO_analytic'):
        rs=[r for r in t if r['case']==case and r['method']==method];a,b=rs
        lines.append(f'| {case} | {method} | {a["reference_median_ms"]:.2f} / {a["candidate_median_ms"]:.2f} | {b["reference_median_ms"]:.2f} / {b["candidate_median_ms"]:.2f} | {all(r["gain_gate"] for r in rs)} |')
    lines+=['','## Wykres','![Guard, kontrprzykłady, iterations i closure](lmopt1-overview.png)',
      '', '## Build, testy, odtwarzanie i hygiene',
      'Build MSVC19.44 Release /O2 /fp:strict /arch:AVX2, jeden katalog `GPU-fit-bench/lmopt/build`; [LM/guard build](build-final.log), [CTest](ctest-final.log), [final VARPRO build](build-varpro-native.log), [VARPRO tests](ctest-varpro.log). Tests: bit parity model425 i całego fitSample, bounded reduced-J FD, wszystkie 9 rare draws, pełny point→bootstrap adapter, skala liniowych amplitud. [Niezależna kontrola 64 najsłabszych accepted certificates przez LAPACK SVD](certificate-self-check.json): max relative rank-ratio error 2.64e−12. CUDA12.6 sm89 --fmad=false: [build](build-gpu.log), [endpoint checks](gpu-confirmation.json); sześć cases×129draws×3methods, current i physical J CPU/GPU bit-identical, χ²≤1e−12 relative. To potwierdzenie modelu na endpointach; **NOT RUN: CUDA candidate solver/throughput**, brak globalnego MAIN closure PASS nie uzasadnia pełnego portu. LNK4098 warning zachowano w GPU logu.',
      '[Zewnętrzny drift źródeł i snapshot](external-source-drift.json): lm_core.hpp oraz nm_real.hpp odtworzono z mcopt1/source-snapshot, z identycznym SHA256 jak na początku jobu. Nieużywany przez native harness gpu_backend.hpp także zmienił się zewnętrznie. Final VARPRO kompiluje wyłącznie przypięte headers; includes są w build logu. Nie zmieniano produktu. **TODO:** powtórzyć MAIN closure z RNG v2 po ukończeniu jego integracji; [gotowy patch i procedura](rng-v2-followup.md) zmieniają tylko harness i wymagają nowego RUN/manifests. Native MSVC build exit0 oraz identyczna sekcja .text measured/rebuilt DLL: [receipt](build-varpro-native-receipt.json). PowerShell stderr dawał wcześniej mylący wrapper exit1; status native przechwycono przez subprocess.',
      'Każdy build/test/GPU pod build-lock, GPU także wspólny mutex; pure-CPU numerical campaigns bez lock. PNG renderowano i sprawdzono. [Source/binary identities, pinned inputs i live drift](final-identity.json). [Checkpoint correction proof](manifest-normalization-proof.json) dotyczy wcześniejszego pilota; [import-only dtype fix](import-idempotency-proof.json) zachowuje identyczny AST wszystkich funkcji i zachowanie świeżych producer processes. Piloty przed korektą ósmego slotu J, exact physical bounds i column-relative QR są wyłączone. Regression sprawdza dokładną równość Rsh2=Rmax, nie tolerance. Baseline counters są NOT MEASURED; CSV oznacza je pustymi polami i counters_measured=False.',
      'C++ typed structs/vectors/arrays, zero dump/parse/YAML/ostringstream na data paths. GPU binary stream/fstream jest file edge; Python json/CSV/NPZ to manifesty/evidence/checkpoints oraz pliki wejścia/wyjścia CLI, nie C++ in-process transport. [Boundary audit](boundary-audit.txt). Bez product Core/GUI/HDF5 tests, ponieważ nie ma product edits; testy eksperymentu wykonane w tym jobie.',
      '', '## Propozycja dla właściciela',
      '**Zachować default LM425.** Żaden z potwierdzanych przypadków kandydata nie wykazał jednocześnie MAIN closure PASS i potwierdzonego zysku wall: nominal4p przechodzi closure, lecz pierwsza seria wall nie spełnia CV gate; nominal6p/7p mają powtarzalny zysk 47%/23%, lecz statistical closure FAIL. Guarded stop rozwiązuje 9 znanych rare failures i ma znacznie lepszą zgodność niż sam gtol. Opt-in dla regularnych interior/full-rank cases wymaga lokalnego closure/wall gate oraz walidacji RNG v2 i pozostaje decyzją właściciela. VARPRO analytic ma poprawny lokalny Jacobian i bounded solve, lecz nie globalny method contract; nie wdrażać go jako zamiennika LM425 na całej mapie.',
      '**Leave as-is:** Drobiazg31–32, FP64/shared math, bounds, baseline425, NM rescue, pełna populacja, obecny Core path. **Simplify away:** nowe solver families, sampling/hybrid, port odrzuconego solvera na GPU i produktowe abstractions. **Ryzyko:** closure/scientific identifiability i RNG law są odrębne od szybszego osiągania endpointu; nie utożsamiać oszczędności iterations z wiarygodnością σ.']
    formatted=[]
    for line in lines:
        if formatted and formatted[-1] and ((line.startswith('- ') and not formatted[-1].startswith('- ')) or (line.startswith('|') and not formatted[-1].startswith('|'))):formatted.append('')
        formatted.append(line)
        if line.startswith('#'):formatted.append('')
    assert formatted.index('## Metoda i zakres')<=16,'summary must stay within15 lines'
    (RUN/'lmopt1-report.md').write_text('\n'.join(formatted)+'\n',encoding='utf-8')

if __name__=='__main__':
    pooled=aggregate();t=timing();cl=closure();figure(pooled,cl);report(pooled,t,cl)
    if '--verify' in sys.argv:verify()
