"""Final evidence report and authorized append-only G9 delivery. No product edits."""
from pathlib import Path
import hashlib
import json
import sys
import analyze as a
import campaign as c

def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def read(name):return a.read(c.RUN/name) if (c.RUN/name).exists() else []
def main():
    counts=dict(sampling=len(list((c.RUN/'sampling').glob('*/complete.json'))),validation=len(list((c.RUN/'validation').glob('*/complete.json'))),coverage=len(list((c.RUN/'coverage').glob('*/complete.json'))),hybrid=len(list((c.RUN/'hybrid').glob('*sharedsigma-fullgpu/complete.json'))),timing=len(list((c.RUN/'timing').glob('*/complete.json'))))
    assert counts==dict(sampling=104,validation=104,coverage=40,hybrid=20,timing=104),counts
    assert json.loads((c.RUN/'ctest-prefix-final-receipt.json').read_text())['exit']==0
    for label in ('validation-resume-selfcheck','reference-resolution-selfcheck','KS-final','dropping-final'):
        assert json.loads((c.RUN/(label+'-receipt.json')).read_text())['exit']==0,label
    impact=read('rng-law-impact-summary.csv')
    assert len(impact)==len(list((c.RUN/'production-rng-controls/sampling').glob('*/complete.json'))),'Missing RNG-law reference comparisons'
    cells=read('sampling-cells.csv');ks=read('KS-calibrated.csv');coverage=read('coverage.csv');paired=read('coverage-paired.csv');hybrid=read('hybrid-summary.csv');routing=read('routing-decisions.csv');timing=read('full-MC-timing.csv');ordering=read('ordering-summary.csv');dropping=read('dropping.csv')
    lookup={x['id']:x for x in c.cases()};recommend=[]
    for r in cells:
        case=r['case'];noise=float(r['noise']);kind=r['kind'];base=int(r['IID_N']);K=[v for v in ks if v['case']==case and float(v['noise'])==noise and v['kind']==kind]
        C=[v for v in coverage if v['case']==case and float(v['noise'])==noise and v['kind']==kind]
        T=[v for v in timing if v['case']==case and float(v['noise'])==noise and int(v['IID_N'])==base and v['series']=='aa'] or [v for v in timing if v['case']==case and float(v['noise'])==noise and int(v['IID_N'])==base]
        holdout=c.RUN/'validation'/f'{case}-noise{noise:g}'
        H=a.read(holdout/'acceptance.csv') if kind=='owen_tangent' and (holdout/'acceptance.csv').exists() else []
        actual_N=int(K[0]['N']) if K else 0
        time_gain=bool(T) and T[0]['confirmed_faster']=='True' and int(T[0]['RQMC_N'])==actual_N
        precision_gate=bool(r['N_equiv_all_CI']) and actual_N>=int(r['N_equiv_all_CI']) and r['reference_resolved']=='True'
        distribution=bool(H) and all(v['PASS']=='True' for v in H) and bool(K) and all(v['PASS']=='True' for v in K)
        coverage_diagnostic=bool(C) and all(v['nominal_inside_CI']=='True' for v in C) and not any(v['significant_extra_undercoverage']=='True' for v in paired if v['case']==case and float(v['noise'])==noise)
        cov=f"{sum(v['nominal_inside_CI']=='True' for v in C)}/{len(C)} marginal CI95 contains nominal (percentile+normal)" if C else 'NOT RUN: no known-truth coverage for this case/mapping'
        eq=r['N_equiv_all'] or ('>4096' if kind=='owen' else '>32768');ci=r['N_equiv_all_CI'] or 'not established'
        wall=f"{float(T[0]['before_ms']):.1f} -> {float(T[0]['after_ms']):.1f} ms; N={T[0]['RQMC_N']}; n={T[0]['reps']}" if T and kind=='owen_tangent' else 'see raw generation/fit/summary metadata; no matched confirmation'
        proposal='bez wdrożenia Sobola; brak wspólnego gate, osobny audyt RNG' if not (precision_gate and distribution and coverage_diagnostic and time_gain) else 'kandydat do dalszego gate po audycie RNG; bez wdrożenia w tym jobie'
        recommend.append(dict(technique=kind,model=f"{lookup[case]['n']}p",case=case,noise_percent=noise,IID_samples=base,samples_needed=f'{eq}; conditional componentwise CI95: {ci}',wall_full_numeric_MC_before_after=wall,acceptance=f'precision-CI+reference={precision_gate}; quantiles/convergence/approx-KS={distribution}; confirmed numeric wall gain={time_gain}',coverage=cov,risk=f"R2; reference_resolved={r['reference_resolved']}; ideal IID; frozen-prefit coverage",proposal_for_JFM=proposal))
    for r in hybrid:
        if r['series']!='aa':continue
        recommend.append(dict(technique=r['mode']+' K'+r['budget'],model=f"{lookup[r['case']]['n']}p",case=r['case'],noise_percent=r['noise'],IID_samples=20000,samples_needed=20000,wall_full_numeric_MC_before_after=f"{float(r['median_ms'])/float(r['cpu_ratio']):.1f} -> {float(r['median_ms']):.1f} ms; method/CPU={float(r['cpu_ratio']):.3f}",acceptance='bit-identical='+r['bit_identical'],coverage='same exact samples/results as CPU; no new interval law',risk='R0; timing local to RTX4060/WDDM',proposal_for_JFM='konserwatywny routing z drugą serią A/A; patrz routing-decisions.csv'))
    c.savecsv(c.RUN/'recommendations.csv',recommend)
    joint_candidates=sum(r['proposal_for_JFM'].startswith('kandydat') for r in recommend)
    tangent=[r for r in cells if r['kind']=='owen_tangent'];established=sum(bool(r['N_equiv_all_CI']) for r in tangent);point=sum(bool(r['N_equiv_all']) for r in tangent);unresolved=sum(r['reference_resolved']!='True' for r in tangent)
    main_ks=[r for r in ks if r['kind']=='owen_tangent'];ks_pass=sum(r['PASS']=='True' for r in main_ks);cov_ok=sum(r['nominal_inside_CI']=='True' for r in coverage);extra=sum(r['significant_extra_undercoverage']=='True' for r in paired)
    faster=[r for r in timing if r['series']=='aa' and r['confirmed_faster']=='True'];ratios=[float(r['ratio']) for r in faster];routes=sum(r['within_5_percent']=='True' for r in routing)
    cpu_routes=sum(r['selected_from_run']=='cpu24_avx2' for r in routing)
    ordered=[r for r in ordering if r['order']=='tangent'];spread=[float(r['sigma_estimator_SD_ratio_median']) for r in ordered]
    profile=json.loads((c.RUN/'profiling-complete.json').read_text());san=profile['sanitizers']
    summary=[
        '# mcopt1 — Sobol MC i GPU/CPU hybrid tail',
        '',
        f'2026-12-02 – {c.time.strftime("%Y-%m-%d")}. Headless; MCP gui niedostępne. Bez zmian JFM/Drobiazg31–32 i bez git.',
        '',
        '- **Decyzja: brak podstaw do globalnej zamiany IID na Sobol; owner wybiera ewentualny opt-in.**',
        '- **RNG finding:** produkcyjny normal() współdzieli uniforms między samples i ze starts; precision/coverage używają niezależnego IID control, hybrid zachowuje produkcyjny RNG.',
        f'- Precision: **104 cells**, 16 independent scrambles; IID reference262144, IID20k/30k, natural Owen512–4096 i tangent Owen512–32768.',
        f'- Tangent: wspólny conditional point N_equiv **{point}/{len(tangent)}**, conditional componentwise CI95 **{established}/{len(tangent)}** porównań (IID20k/30k); reference nie rozstrzyga **{unresolved}/{len(tangent)}**.',
        f'- Tangent holdout KS: **{ks_pass}/{len(main_ks)}** parametrów PASS;16 nowych scrambles i nowy IID131072; calibration α=.01 approximate.',
        f'- Coverage: **40 cells ×128 outer**; nominal w CI: **{cov_ok}/{len(coverage)}**; dodatkowe undercoverage **{extra}/{len(paired)}** paired tests; frozen PREFIT.',
        f'- Hybrid: **20 cells ×5+5 runs ×N20k**, bit-identical; routing wybrał CPU24 w **{cpu_routes}/{len(routing)}**, A/A ≤1.05× best single: **{routes}/{len(routing)}**.',
        f'- Ordering controls przy1%/N4096: tangent/natural SD estymatora σ, mediana parametrów per case **{min(spread):.2f}–{max(spread):.2f}×**; to point estimates, nie N_equiv.',
        f'- Timing-only wins: **{len(faster)}** porównań; **{joint_candidates}** warunkowe kandydatury do dalszego gate; ratio '+(f'{min(ratios):.3f}–{max(ratios):.3f}.' if ratios else 'brak.'),
        f'- MSVC/CUDA Release; CTest sprawdza realny fitSample oracle i wymuszony fallback. Build: `{(c.HERE/"build").as_posix()}`.',
        '- Wall obejmuje noise/starts, typed binding, fit z transfers/free i statistics; Core dispatch, GUI/HDF5 i fresh outer PREFIT nie zmierzono.',
    ]
    assert len(summary)<=15
    report='\n'.join(summary)+'\n\n'
    report+='## Kontrakt RNG: istotna obserwacja produkcyjna\n\n'
    report+='[Probe 1 048 576 draws](rng-dependence.json) potwierdza dokładny overlap kluczy w read-only lm_core.hpp:31–39 i JFMFitEngine.cpp:574. Box–Muller dla sample i używa uniform z sample i+1; lag1 correlation noise²=0.05792 (analitycznie0.05937), correlation perturbation start I0 przed clamp z pierwszym noise²=−0.61174 (analitycznie−0.61237). Linear noise correlation≈0 nie wykrywa tej zależności. Kolejne seeds replicates różniące się o1 nakładały również native start streams. To obserwacja źródła i osobny problem RNG, bez zmiany produktu.\n\n'
    report+='Wymagany IID reference i IID20k/30k są więc kontrolą idealnego Gaussian IID: NumPy PCG64 w osobnej domenie noise, native PREFIT±5% i niezmieniony pełny produkcyjny fitSample. Replicate/outer seeds mają osobne mixed domains; CTest sprawdza brak start-key overlap dla104 cells. Stare rzeczywiste production-RNG sampling/ordering zachowano w production-rng-controls/, nie są dowodem niezależnej precision/coverage. Wszystkie20 hybrid cells pozostają ważnym pomiarem rzeczywistego produkcyjnego mapowania. N_equiv i coverage nie certyfikują obecnej wspólnej noise/start law JFM; przed wdrożeniem potrzebny osobny fix/audit RNG i ponowny gate. [Runtime versions](environment-resume.json), [warunki resume](conditions-resume.txt).\n\n'
    report+=f'[Wpływ RNG law na fity](rng-law-impact-summary.csv), [każda statystyka/component i block reference SE](rng-law-impact.csv): **{len(impact)}** dopasowanych par reference N262144 z tym samym binary/model/bounds/PREFIT. Maksymalny quantile shift={max(float(r["max_quantile_shift_sigma"]) for r in impact):.4g} sigma_MC; największe abs(sigma_production/sigma_IID−1)={max(float(r["max_abs_sigma_ratio_minus1"]) for r in impact):.4g}. To opisowe porównanie dwóch niezależnych finite references, nie formalny IID KS dla zależnego production comparator i nie dowód izolujący samą jedną współdzieloną uniform.\n\n'
    report+='Największe skoki dotyczą nieregularnych statystyk: mediany Rsh przy około50% masy na bound (np. truth_6p_huge_Rsh/1%, difference block SE≈0.49sigma_MC) oraz sigma Rsh2 zależnej od rzadkiego ekstremalnego wyniku (truth_7p_tiny_Rs/3%, difference block SE≈0.33sigma_MC). Nie interpretujemy ich jako rozstrzygniętego efektu RNG. Mean/sigma/quantiles/correlation mają osobne reference-SE columns.\n\n'
    report+='## Precision i acceptance\n\n'
    report+='[Pełna recommendation table](recommendations.csv), [N_equiv per statistic/component](N-equiv-components.csv), [RMSE i conditional bootstrap CI](precision-components.csv), [per-cell summary](sampling-cells.csv), [KS calibration](KS-calibrated.csv). Mean/median/σ/q5/q95 oceniono dla każdego parametru oraz wszystkich par correlation; brak crossing oznacza wyłącznie >max tested, bez ekstrapolacji. N_equiv wymaga utrzymania crossing przy wszystkich większych zmierzonych N. Natural mapping jest kontrolą do4096, nie pełnym search do32768.\n\n'
    report+='Warunkowa kandydatura wymaga precision-CI, reference resolution, holdout distribution, coverage diagnostic i potwierdzonego zysku numeric wall; nadal wymaga osobnego audytu RNG. Wybrane wcześniej cases przy noise1% i target IID30k; pełne4 noise i oba targetN w CSV. Wall to zmierzony standalone numeric MC, z podaną liczbą repetitions.\n\n| technique | model / case | noise | samples needed | wall numeric MC before/after | acceptance | coverage | risk | proposal for JFM |\n|---|---|---:|---|---|---|---|---|---|\n'
    focus={'truth_4p','truth_6p','truth_7p','HZB_T181_6p','HZB_T247_6p','HZB_T306_6p','HZB_T330_4p','stress_T247_7p'}
    selected=[r for r in recommend if r['technique']=='owen_tangent' and r['IID_samples']==30000 and r['noise_percent']==1 and r['case'] in focus]
    assert len(selected)==len(focus),'Missing focus recommendation rows'
    for r in selected:
        report+=f"| tangent Owen | {r['model']} / {r['case']} | 1% | {r['samples_needed']} | {r['wall_full_numeric_MC_before_after']} | {r['acceptance']} | {r['coverage']} | {r['risk']} | {r['proposal_for_JFM']} |\n"
    report+='\n'
    report+='Dwie warunkowe kandydatury dotyczą regularnego synthetic4p i oznaczają dalszy gate po audycie RNG:\n\n'
    for r in recommend:
        if r['proposal_for_JFM'].startswith('kandydat'):
            report+=f"- {r['case']}, noise{r['noise_percent']:g}%, IID{r['IID_samples']} do N16384: {r['wall_full_numeric_MC_before_after']}; {r['coverage']}.\n"
    report+='\n'
    report+='Component IDs: I0[A], A[1], Rs[Ω], Rsh[Ω], alpha[1], Rsh2[V^alpha/A], Iph[A], z odpowiednim prefix4/6/7p. Correlation IDs idą po parach (0,1),(0,2),…,(n−2,n−1).\n\n'
    report+='Reference ma własny błąd: `sampling/*/reference-uncertainty.csv` zawiera8-block SE. CI ratios są warunkowe na skończonym reference i componentwise, nie wspólnym95% prawdopodobieństwem wszystkich parametrów. Tangent acceptance używa nowych16 scrambles i niezależnego reference131072 po wyborze N; `validation/*/acceptance.csv` zawiera quantile/convergence gates. Natural KS jest wyłącznie selection-data diagnostic. Precision opisuje stabilność estymatora statystyki, nie identyfikowalność parametru fizycznego. IID starts pozostają IID; ich zmienność i optimizer outcomes mogą ograniczać korzyść Sobola.\n\n'
    report+='Reference-resolution diagnostic: 2×block SE≤0.1sigma_MC dla parameter statistics, ≤0.1 dla correlation. To wskaźnik rozdzielczości, bez deklaracji formalnego CI dla nieregularnej mediany. Conditional N_equiv pozostaje w tabeli, lecz reference-limited cell nie kwalifikuje się do propozycji redukcji N. `IID_baseline_gate_pass_reps` pokazuje również, jak często samo IID20k/30k spełnia quantile/convergence rule względem reference; skok mediany na bound może odrzucać obie metody.\n\n'
    report+='![Precision](sampling-precision.png)\n\n'
    report+='## Coverage znanego truth\n\n'
    report+=f'[Marginal coverage i exact binomial95% CI](coverage.csv), [paired differences/width ratios](coverage-paired.csv), raw `coverage/*/outer-*.json`. {cov_ok}/{len(coverage)} marginalnych przedziałów dla coverage rate zawiera nominalne68/95%. To opis, bez korekty multiplicity i bez dowodu equivalence. N128 ogranicza moc dla małych różnic. Proposal stosuje konserwatywny coverage diagnostic: miss nominalnego rate przez dowolny marginal CI lub dodatkowe paired undercoverage wyklucza wdrożenie. Przejście tego diagnostic oznacza jedynie kandydata do dalszego gate, bez deklaracji joint equivalence.\n\n'
    report+='W stress_T247_7p/1%, Rsh2, percentile68 coverage wynosi **3.125%** dla obu metod; percentile95: **53.125% IID** i **53.906% RQMC**. Nominalne coverage nie zostało więc potwierdzone dla całego badanego estimatora. Poniższe paired sygnały dotyczą redukcji do N4096 względem IID20k; median width ratio blisko1 nie usuwa ryzyka rzadkich, bardzo wąskich przedziałów.\n\n| case | noise | parameter | level / interval | N RQMC / IID | delta coverage [pp] | paired CI95 [pp] | q5 width ratio |\n|---|---:|---|---|---|---:|---|---:|\n'
    for r in paired:
        if r['significant_extra_undercoverage']!='True':continue
        n=next(int(k['N']) for k in ks if k['kind']=='owen_tangent' and k['case']==r['case'] and float(k['noise'])==float(r['noise']))
        report+=f"| {r['case']} | {r['noise']}% | {('I0','A','Rs','Rsh','alpha','Rsh2','Iph')[int(r['parameter'])]} | {r['level']} / {r['interval']} | {n} / 20000 | {100*float(r['coverage_delta']):.2f} | [{100*float(r['delta_CI_low']):.2f}, {100*float(r['delta_CI_high']):.2f}] | {float(r['width_ratio_q5']):.2g} |\n"
    report+='\n'
    report+='Outer Gaussian datasets są niezależne, anchor refit używa niezmienionego LM425. Inner bootstrap zachowuje znane, stałe sigma pomiaru; percentile16/84 i2.5/97.5 oraz mean±1/1.959964·σ są mierzone osobno. Start jest warunkowy na zamrożonym synthetic PREFIT, nie ponownie estymowany przez app. To univariate intervals; nie kalibracja joint χ² ellipses GUI. Flat/bound i nonstationary wyniki pozostają w populacji i w raportach. Nie przenosimy coverage z tangent na natural mapping ani z synthetic na rzeczywisty nieznany truth HZB.\n\n'
    report+='![Coverage](coverage.png)\n\n'
    report+='## Hybrid i pełna część numeryczna MC\n\n'
    report+='[Hybrid medians/IQR/CV/MW](hybrid-summary.csv), [routing trained on run, validated A/A](routing-decisions.csv), [numeric MC confirmations](full-MC-timing.csv). GPU-only używa jednego pełnego launchN20k; handoff i predicted split chunks4096. CPU24 to produkcyjny AVX2. Handoff zachowuje p, χ, H, g, mu, history-max scales, polish counter, step i next iteration. CPU pracuje na przeniesionym stanie, gdy GPU przechodzi do następnego chunk; nie uruchamiamy od nowa PREFIT/LM. Każdy wynik porównano bitwise z tym samym CPU input, bez drop/resample.\n\n'
    report+='Predicted split: niezależny pilot1024, OLS log1p(iterations) z tanich noise/start features, najdroższa połowa na CPU; to jedna testowana heurystyka, nie optimum/oracle. Cold numeric-MC wall zawiera koszt jej kalibracji. CUDA context initialization jest poza wall. Common generation zmierzono raz na odrębny seed; fit5+5 jest przeplatany. CPU24 tworzy tymczasowy pool std::thread na batch; współdzieli produkcyjny AVX2 solver, ale nie mierzy trwałego Core JobSystem23 ani jego dispatch. GUI/Core/HDF5 nie są w wall. Reps1 są exploratory; potwierdzony zysk wymaga obu serii, Δ>max(5%,3CV), MW p<.05. Konserwatywny routing dopuszcza hybrid dopiero przy takim marginesie; lokalny wynik ≤5% nie jest gwarancją dla nowej maszyny/obciążenia.\n\n'
    report+=f'Routing wybrał CPU24 AVX2 w **{cpu_routes}/{len(routing)}** testowanych cells. To nie uzasadnia wdrożenia hybrid tail na tej maszynie; zachowany state i bitwise parity są gotowym dowodem poprawności eksperymentu, a nie dowodem zysku.\n\n'
    report+='![Hybrid wall](hybrid-wall.png)\n\n'
    report+='## Reproducibility, dropping i high dimension\n\n'
    report+='[Protokół i jawne korekty](methodology.md), [cases](cases.json), [conditions](conditions-final.txt), [manifest](identity-final.json). Owen:52 prefix-keyed binary permutations z existing SplitMix64, finite PRNG tree; uniform dyadic strata i niezależny NumPy oracle sprawdzone bitwise. To nested scrambling, nie SciPy LMS+shift. Seed replay i solver thread-count1/8/16/23/24 oraz device/chunk/state replay mają realny CTest receipt. Identity obejmuje model, voltage order, bounds, seeds, dependency versions i binary; brak cross-version/ISA obietnicy.\n\n'
    report+='[Ordering summary](ordering-summary.csv) i `ordering-*.csv` mierzą wszystkie voltage dimensions, leading-point leverage order, padding i orthogonal tangent rotation. Padding pierwszych coordinates nie zmienia netu, a dodaje pracę; identyczne sigma statistics sprawdza assert. Rotation zachowuje Gaussian covariance i koncentruje lokalne sensitivities. Scrambles mają rozłączne domeny key input=(seed<<16)+dimension; seed48/dimension16; mieszane seeds rozdzielają całe replicate/start streams. Wczesne seed+dimension i coupled production-RNG controls są zachowane osobno i wyłączone z finalnej analizy. Native binary i solver pozostały niezmienione; wszystkie finalne IID/QMC statistical controls mają nowy jawny kontrakt noise/seed. [Dropping probes](dropping.csv) stosują K32/K128/K300 oraz p90 cost cutoff do już policzonych wyników. Zawieszenie i pełne wznowienie zachowuje wszystkie punkty; usunięcie slow samples tworzy cost-dependent subset i może zmienić marginals/correlation. Nie rekomendujemy drop/resample. [Dokumentacja SciPy](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.qmc.Sobol.html) ostrzega, że thinning traci balance properties netu; [weryfikacja źródeł](primary-sources-verified.json).\n\n'
    report+=f'Dropping: **{sum(r["quantile_gate"]!="True" for r in dropping)}/{len(dropping)}** porównań nie spełnia quantile gate po usunięciu samples. Maksymalny zmierzony quantile shift={max(float(r["max_quantile_shift_sigma"]) for r in dropping if r["max_quantile_shift_sigma"]):.3f} sigma_MC; największy udział usuniętych samples={max(float(r["fraction_dropped"]) for r in dropping):.1%}. To post-hoc iteration cutoffs na pełnych wynikach, nie prospektywny pomiar timeout wall.\n\n'
    report+='Ordering:16 independent scrambles, noise1%, N4096; SD estymatora σ względem natural mapping, point estimates bez CI. Nie jest to RMSE względem IID20k.\n\n| case | voltage dimensions | median SD ratio | worst parameter ratio |\n|---|---:|---:|---:|\n'
    for r in ordered:report+=f"| {r['case']} | {r['points']} | {float(r['sigma_estimator_SD_ratio_median']):.3f} | {float(r['sigma_estimator_SD_ratio_max']):.3f} |\n"
    report+='\n'
    report+='## Build, tools i granice\n\n'
    report+=f'Build i tests wykonano w tym jobie: [production-build](production-build.log), [resume MSVC build](resume-build-msvc.log), [CTest-independent-final](ctest-independent-final.log) i [CTest-prefix-final](ctest-prefix-final.log). Reference odtwarza fitSample: LM do300, istniejący NM fallback z config1500, terminal LM polish do300 i existing flatDirections. CTest porównuje z oryginalnym fitSample, także wymuszając fallback; nie jest to nowy rank guard. Wczesny isolated-LM1500 pilot jest wyłączony i zachowany w isolated-lm1500/. [Profiling receipt](profiling-complete.json): sanitizer exits `{san}`; Nsight Systems exit{profile["timeline_exit"]}; NCU exit{profile["ncu_exit"]}. [Static CUDA](cuda-memcount-final.json): inventory nie jest dynamic local traffic. Process peak working set jest w metadata. nvidia-smi zwraca N/A dla process resident VRAM; requested buffers i trace copy sizes nie udają pomiaru resident peak.\n\n'
    if profile['ncu_exit']:
        report+='TODO: NCU hardware counters po udostępnieniu uprawnień; gotowy retry command w `profiling-complete.json`. Nie zmieniano driver security.\n\n'
    report+='[Transfer sizes/times i requested buffers](transfer-evidence.json) pochodzą z profiled T306 N20k; State768 i Output120 bytes potwierdzają copy sizes. Profilowane czasy nie służą do speed claims.\n\n'
    report+='[Boundary audit](boundary-audit.txt): C++ przekazuje typed Input/State/Result/arrays. JSON/NPZ występuje przy rzeczywistych plikach, CLI/IPC/Python evidence; brak in-process C++ dump/parse/YAML round trips. Model/produkcyjne Core/API pozostają read-only. [Source manifest](new-files-manifest.json) i [full new-file patch](mcopt1-new-files.patch) są w katalogu raportu; LNK4098 zapisano w build log. Wczesne exploratory timing dirs są wyłączone przez suffix sharedsigma-fullgpu.\n\n'
    report+='**Leave as-is:** Drobiazg31–32, shared FP64 math, LM425, bounds fixtures, pełne sample IDs i owner-assigned HZB models. **Simplify away:** antithetic/oversampling nie są ponownie testowane, brak nowego scheduler framework, rank stop i VARPRO pozostają zakresem lmopt1.\n\n'
    report+='Źródła pierwotne: [SciPy Sobol](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.qmc.Sobol.html), [Owen practical QMC](https://artowen.su.domains/mc/practicalqmc.pdf); source evidence poprzednich jobów: lmtune1 §NR review i gpurefill2/3. Ich wyników nie przedstawiamy jako tests tego joba.\n'
    (c.RUN/'mcopt1-report.md').write_text(report,encoding='utf-8')
    section='\n\n## G9 Sobol MC + hybrid tail, 2026-12\n\n'
    section+=f'2026-12-02, mcopt1. [Pełny raport, tabele i PNG](D:/SJCM/01_SemiconductorStudio/tools/agents/runs/mcopt1/mcopt1-report.md). Bez zmian JFM/modelu i bez git.\n\n'
    section+='RNG finding: produkcyjny normal() ma exact uniform reuse między sąsiednimi samples oraz ze startem I0 (lag1 noise² correlation0.05792, start-vs-noise² correlation−0.61174 w probe1M). Statistical controls używają oddzielnej Gaussian IID noise domain i mixed replicate seeds, solver/native starts są produkcyjne; hybrid zachowuje oryginalny RNG. To walidacja idealnego IID law, nie certyfikat obecnego wspólnego RNG JFM; potrzebny osobny fix/audit przed wdrożeniem.\n\n'
    section+=f'104 cells ×16 independent scrambles, reference IID262144, target IID20k/30k; 4p/6p/7p i16 assigned HZB, noise0.5/1/3/5%, flat/tiny-Rs/huge-Rsh controls. Tangent Owen: wspólny point N_equiv {point}/{len(tangent)}, componentwise CI95 gate {established}/{len(tangent)}. Natural high-dimensional control nie daje automatycznie tego samego wyniku. Reference uncertainty i approximate independent-scramble KS są jawne; brak IID KS p-values dla netu.\n\n'
    section+=f'Warunkowych kandydatur do dalszego gate po audycie RNG: {joint_candidates}; wyłącznie regularny synthetic4p. '
    for r in recommend:
        if r['proposal_for_JFM'].startswith('kandydat'):
            section+=f"Noise{r['noise_percent']:g}%, IID{r['IID_samples']} do N16384: {r['wall_full_numeric_MC_before_after']}. "
    section+='\n\n'
    section+=f'Coverage:40 synthetic cells ×128 independent outer, IID inner20k, RQMC przy wybranym N, percentile/normal68/95. Dodatkowe paired undercoverage:{extra}/{len(paired)}; flat/bound outcomes pozostają widoczne. Brak globalnej zgody na zmniejszenie N: precision statystyki nie oznacza poprawnej fizycznej niepewności. Pełna tabela rekomendacji wymaga przeglądu per-case. Stress_T247_7p/1%, Rsh2: percentile68 coverage3.125% dla obu metod; percentile95 coverage53.125% IID/53.906% RQMC. RQMC N4096 ma trzy dodatkowe paired undercoverage signals dla normal Rsh2 intervals przy5% noise; nominalnego coverage całego estimatora nie potwierdzono.\n\n'
    section+=f'Hybrid20 cells,N20k,5+5 interleaved runs: CPU24 AVX2, GPU full batch, keep-state handoffK8/32, predicted-cost split. Routing wybrał CPU24 w {cpu_routes}/{len(routing)}; A/A ≤1.05× best single:{routes}/{len(routing)}; exact sample/state/output identity zachowana. Bez rekomendacji wdrożenia hybrid na tej maszynie. Wnioski lokalne RTX4060/WDDM. Numeryczny MC wall obejmuje generation/transfers/statistics, bez Core/GUI/HDF5.\n\n'
    section+='Build Release MSVC/CUDA i CTest z original fitSample oracle oraz forced fallback wykonane. Szczegóły sanitizer/NSys/NCU, seeds, hashes, raw outputs i ograniczeń w raporcie. Właściciel decyduje o opt-in; rank guard/VARPRO to oddzielny lmopt1.\n'
    (c.RUN/'g9-section.md').write_text(section,encoding='utf-8')
    if '--append-vault' in sys.argv:
        vault=c.STUDIO/'Semiconductor-Studio/Semiconductor-Studio-Vault/20_Planning/Initiatives/GPU Fitting and Model JIT Plan.md';before=vault.read_bytes();heading='## G9 Sobol MC + hybrid tail, 2026-12'
        assert heading.encode() not in before,'G9 already exists; inspect before appending'
        with vault.open('a',encoding='utf-8',newline='') as f:f.write(section)
        after=vault.read_bytes();assert after.startswith(before) and heading.encode() in after
        c.dump(c.RUN/'vault-append-proof.json',dict(path=str(vault),before_sha256=hashlib.sha256(before).hexdigest(),before_bytes=len(before),appended_bytes=len(section.encode("utf-8")),section_sha256=hashlib.sha256(section.encode("utf-8")).hexdigest(),after_sha256=sha(vault),old_prefix_preserved=True))
    c.dump(c.RUN/'delivery-summary.json',dict(counts=counts,tangent_point=point,tangent_CI=established,confirmed_wins=len(faster),routing_pass=routes,routing_total=len(routing),coverage_extra_undercoverage=extra,report_sha256=sha(c.RUN/'mcopt1-report.md')))
    print('Report ready; G9 '+('appended' if '--append-vault' in sys.argv else 'prepared'),counts)
if __name__=='__main__':main()
