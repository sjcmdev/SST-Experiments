"""Write the deliverable from measured evidence, with assertions on its scope."""
import csv
import json
from pathlib import Path
import numpy as np
import campaign as c

def read(name):
    with (c.RUN/name).open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))
def f(x):return f'{float(x):.4g}'
def main():
    gates=[r for p in (c.RUN/'gate').glob('*.json') for r in json.loads(p.read_text())]
    assert len(gates)==492
    gate={m:[r for r in gates if r['method']==m] for m in ('current_scaling','stationarity')}
    assert len(list((c.RUN/'screen').glob('*.npz')))==688
    methods=read('recommendations.csv');speeds=read('speed-summary.csv');prefit=read('prefit.csv');sampling=read('sampling-summary.csv');science=read('scientific-acceptance.csv')
    rare=json.loads((c.RUN/'stationarity-chi-counterexamples.json').read_text());spot=json.loads((c.RUN/'spot30k.json').read_text())
    assert len(rare)==5 and all(x['stationarity']['quality']=='undetermined' for x in rare)
    confirmed=sum(r['timing_confirmed']=='True' for r in speeds if r['method']=='stationarity')
    when={'LM425':'default; zachować', 'geodesic':'curved valleys; ten pilot bez zgody na default','Nielsen':'problem-specific, gate przed tuningiem','Marquardt_3_10':'brak uniwersalnej przewagi','delayed_5_2':'425 już ma delayed /10 ×2','Broyden5':'tylko gdy J rzeczywiście drogi; tu brak zysku','momentum05':'first-trial only + fallback LM; bez globalnego defaultu','line_search':'domain/bounds; dodatkowe evaluations','dogleg':'osobny solver, nie drop-in acceleration','subspace2D':'dokładny 2D TR subproblem; brak globalnego PASS','current_scaling':'odrzucony na tiny Rs','log_shunts':'nie zastępować conductance default','stationarity':'legacy whitelist / przyszły rank guard; nie globalnie','VARPRO':'signed_sigma only; analytic reduced J jako kolejny eksperyment','augmented_QR':'stabilność linear solve, nie wykazany ogólny speed-up'}
    table='\n'.join(f"| {r['method']} | {f(r['median_iterations'])}/{f(r['p95_iterations'])} | {f(r['median_fit_us'])} | {r['contract_pass']}/{r['cells']} | {r['scientific_changed_draws']} | {when[r['method']]} |" for r in methods)
    speedtable='\n'.join(f"| {r['case']} | {r['method']} | {f(r['run_base_ms'])}/{f(r['aa_base_ms'])} | {f(r['run_candidate_ms'])}/{f(r['aa_candidate_ms'])} | {100*float(r['run_gain']):.1f}/{100*float(r['aa_gain']):.1f} | {r['timing_confirmed']} |" for r in speeds)
    selected=[]
    for name in ('HZB_T181_6p','HZB_T227_6p','HZB_T306_6p','HZB_T330_4p'):
        values={r['start']:r for r in prefit if r['case']==name}
        selected.append(f"| {name} | {values['saved_prefit']['iterations']} | {values['fresh_prefit']['iterations']} | {values['default_control']['iterations']} / {values['default_control']['status']} | {values['prefit_3pct']['iterations']} / {values['fit_3pct']['iterations']} |")
    pretable='\n'.join(selected)
    raretable='\n'.join(f"| {x['case']} / {x['sample']} | {f(x['baseline']['chi'])} | {f(x['stationarity']['chi'])} | {x['baseline']['iterations']}/{x['stationarity']['iterations']} | {f(x['continuation425']['chi'])} |" for x in rare)
    spottable='\n'.join(f"| {r['case']} | {r['method']} | {r['distribution_gate']} | {r['chi_worse']} | {f(r['max_chi_relative'])} |" for r in spot if r['method']!='LM425')
    sampletable=[]
    for name in ('truth_4p','truth_7p','HZB_T306_6p'):
        selected={r['kind']:r for r in sampling if r['case']==name and r['samples']=='4096' and r['param']=='Rs_ohm'}
        sampletable.append(f"| {name} | {f(selected['iid']['sigma_relative_error_rmse'])} | {f(selected['antithetic']['sigma_relative_error_rmse'])} | {f(selected['sobol']['sigma_relative_error_rmse'])} |")
    gtable='\n'.join(f"| {m} | {sum(r['distribution_gate'] for r in rows)}/164 | {sum(r['chi_worse'] for r in rows)} | {f(max(r['max_quantile_sigma'] for r in rows))} | {f(min(r['min_ks_p'] for r in rows))} |" for m,rows in gate.items())
    modeltable=[]
    raw=[r for p in (c.RUN/'screen').glob('*.json') for r in json.loads(p.read_text())]
    for n in (4,6,7):
        r=[x for x in raw if x['method']=='LM425' and x['model']==n and x['case'].startswith('truth_')]
        q=[x for x in science if int(x['model'])==n and x['case'].startswith('truth_')]
        modeltable.append(f"| {n}p | {len(r)} | {100*min(x['converged'] for x in r):.2f} | {f(max(x['p95'] for x in r))}/{f(max(x['p99'] for x in r))} | {100*np.mean([float(x['undetermined']) for x in q]):.1f} |")
    report=f'''# lmtune1 — LM tuning i synthetic known-truth map
Headless; MCP gui niedostępne. 2026-12-02. Bez zmian produktu i bez git.
- **Decyzja: zachować LM425 jako default.** Żaden zbadany zamiennik nie ma globalnego PASS kontraktu.
- Mapa: **688 cells × N64**, 4p/6p/7p, cztery noise levels; wszystkie 16 HZB wyłącznie w owner-assigned model.
- Pełny gate: **164 cells × N20k**, dwa finalisty; dodatkowo **4 cells × N30k** z innym seed i augmented QR.
- Stationarity: distribution PASS 164/164, lecz **5 draws narusza χ²**, max +4.16%; drugi seed daje 4 kolejne naruszenia T306.
- Current scaling: distribution PASS 154/164; tiny Rs ujawnia FAIL, mimo bardzo małych quantile shifts.
- Prefit jest używany; MC generuje ideal curve z fitu, lecz free starts bierze z **prefitu**, nie final fitu. Default perturbation **5%**; 3% to konfiguracja benchmarku.
- CPU: MSVC Release/AVX2, jeden build dir; CTest wykonano. GPU: 6 cases ×257 draws ×2 policies, zgodne bitowo także z AVX2 CPU.
- Sobol zmniejszał pilotowy RMSE σ̂; antithetic pogarszał σ̂. To nie walidacja nowego MC defaultu.
- Timing stationarity potwierdzony lokalnie w {confirmed}/5 cases; wynik nie unieważnia failed numerical gates.

## Zakres, tożsamość i protokół

[Protokół ustalony przed pomiarem](methodology.md), [źródła i mechanizmy](literature.md), [manifest](final-manifest.json). Kod: `SST-Experiments/GPU-fit-bench/lmtune/`; produkt read-only: `wt-cl/jfmarr1/.../Analysis`. Reuse rzeczywistego modelu, residual, analytic J, AVX2, layout i loop425; generation przez exact replacements wzorowane na refill/prepare.py. Zmienione są wyłącznie polityki eksperymentu. Drobiazg31–32 pozostaje bez zmian.

137 synthetic settings: Rs×Rsh 5×5 dla każdego modelu, logarytmiczne poziomy I0 i A oraz alpha/Rsh2/Iph tam, gdzie występują; dodatkowe alpha×Rsh2 przy alpha≈1. To strukturalne, nieuniform log slices z dodatkowymi punktami przy degeneracji, **nie pełny tensor 7D**. Rs: 1e−8…1e4 Ω; Rsh: 1e3…1e15 Ω; I0:1e−18…1e−7 A; A:0.7…3.5; alpha:1.0001…4; Rsh2:1e3…1e15 V^alpha/A; Iph:1e−8…1e−2 A. V=.02… .85 V/84 points; T=300 K. Noise0.5/1/3/5%, known fixed sigma=abs(ideal)·noise+1nA. [Cases](cases.json).

548 grid cells +12 nominal synthetic +64 owner-HZB parametric legacy cells +64 exactly matched HZB signed cells =688. T321/T330→4p, pozostałe14→6p; **brak owner-assigned dark7p**, więc 7p pozostaje synthetic. HZB-matched signed cells mają dokładnie fitted parameters, T i V okna HZB, ze znanym syntetycznym sigma; są uczciwszym comparison niż dopasowanie wszystkich HZB jednym modelem. Ich anchors zamrożono po pierwszym native multi-start fit screen; dalsza korekta control start nie zmieniała truth. [Matched cases](matched-cases.json), [rzeczywiste HZB fits wszystkich metod](real-fits.csv).

N20k: 19 fixtures +16 matched cases +6 stress settings, każde ×4 noise =164. Dla każdej komórki te same noisy y i starts dla wszystkich metod. PCG64 seeds: screen912/start713, gate93124/start713; start uniform ±3%. To frozen-input comparison LM, nie replay identycznych hash-RNG draws aplikacji. Spot30k: seed82731/start82023. [N20k per-parameter gates](gate-parameters.csv), [raw NPZ](gate/), [spot30k](spot30k.csv).

Reference to **sam loop LM425 z limitem300**, bez NM rescue, flatDirections cost i Core JobSystem overhead. Wyników wall nie przedstawiam jako pełnego product MC throughput. Free mask obejmuje wszystkie parametry danego modelu. Legacy zachowuje swój objective; nie podmieniono go signed_sigma, aby ułatwić VARPRO.

R2, rollback method0 lub bezpośrednio product425. Gate: relative χ² increase≤1e−8; q5/q50/q95 shifts≤0.1 sigma_MC reference/ddof1; KS p≥.01; bez utraty finite draws; stationary drop≤0.5pp. N64 to **screening**, nie release acceptance. W tabeli screen „pełny kontrakt” dodatkowo wymaga niezmienionej scientific classification wszystkich64 draws; N20k tabela rozdziela distribution i χ². Nie zmieniano progów po kontrprzykładach.

## Mapa known truth: stationarity, bias i informacja

| model | synthetic cells N64 | najniższa stationary [%] | najwyższe p95/p99 iterations | średnio undetermined [%] |
|---|---:|---:|---:|---:|
{chr(10).join(modeltable)}

Skrajne p95/p99 mogą osiągać limit300. Przy N64 p99 jest tylko screeningiem ogona. Statystyki obejmują wszystkie draws, także capped, zamiast usuwać niewygodne realizacje. [Per-cell convergence/iterations/wall/J](screen.csv), [bias/spread wszystkich metod i parametrów](truth-parameters.csv), [scientific acceptance](scientific-acceptance.csv), [zmiany classification kandydatów](candidate-scientific-acceptance.csv).

SVD liczono z **J w relative physical coordinates**, nie z H. Threshold smin/smax<1e−8; skale jak G3, z nominalnym Iph przy zero i nominalnym Rs przy bardzo małym Rs. Zapisano również smin, normalized-column correlations, bound fractions, Rs·I/(A·kT/q) i shunt/noise ratios. [Scientific acceptance CSV](scientific-acceptance.csv) zawiera je per cell; [screen metadata](screen/) zawiera smin i correlation per method.

Scientific acceptance: known signed_sigma, stationary, full-rank i interior → p_GO F z chi-square(m−p), p<.01 rejected. Flat/bound/nonstationary albo legacy bez skalibrowanego likelihood → **undetermined**. Nieznane experimental sigma HZB nie zamieniono w „zmierzone” 1%; real HZB legacy pozostaje undetermined. Bound-limited zero spread nie jest dowodem dokładności; bias/sigma przy sigma=0 pozostawiono nieokreślone. To diagnostyka known-noise synthetics, nie pełne repeated-experiment coverage study.

![Mapa LM425](synthetic-map.png)
![Bias i spread](truth-bias-map.png)
![Identifiability](identifiability.png)

## Co rzeczywiście startuje z prefitu

[source] `JFMFitEngine.cpp:422–434`: ParametersFrom kopiuje wartości; free start=prefit albo tuned.* przy useTunedStart. Fixed values przekazane do Solve pochodzą z tuned array. `Layout:242–258` bierze free ze start i fixed z fixed array, rozszerza bounds przez ParameterSettingIncludingValue i clamps. Wewnętrzna zmiana coordinates log(I0,Rs)/Gsh nie jest podmianą fizycznego startu. Domyślne wartości uzupełniają wyłącznie brakujące parametry.

[source] `JFMFitEngine.cpp:504–578,620`: ideal MC z fitValues; free starts z prefitValues, fixed z fitValues. `lm_core.hpp:35–39` dodaje uniform perturbation i clamps; przy zero ma odrębną skalę. `JFMFitSettings.hpp:48` default=5%, nie3%. Każdy fit resetuje mu=1e−3, historyczne scale i polish counter; przenoszone są p, nie poprzednia macierz ani damping state. Główny fit wymaga completed prefit: **nie istnieje zwykły product mode „fit bez prefitu z uniwersalnego startu”**.

Control poniżej to rzeczywiste `Defaults()` [1e−10,1.5,0,1e15,2,1e15,0], użyte wyłącznie do pomiaru, nie ścieżka dostępna bez completed prefit. Fresh prefit liczy istniejący jfm_prefit na tym samym oknie i modelu, bez auto-zmiany model/range. Zapisany stary projekt ma prefit=fit, więc ta zgodność sama nie dowodzi, że aplikacja zawsze startuje z final fit. Historyczne A przeliczono 8.6e−5/(k_B/q) wyłącznie przy replay fixtures; produkt ParametersFrom nie wykonuje takiego scaling.

| HZB | saved prefit iter | fresh prefit iter | Defaults iter/status | MC median prefit3% / fit3% |
|---|---:|---:|---:|---:|
{pretable}

Status1=stationary, 0=cap300. Wszystkie16 curves, wartości startów, prefit wall i warnings: [prefit.csv](prefit.csv), [prefit details](prefit-details.json). MC comparison N512/noise1%, te same draws, także ±5%; świeży prefit nie zawsze daje lepszy minimum/start. Prefit pomaga mocno względem Defaults, ale near-fit start nie usuwa geometrycznej słabości danych.

![Prefit i MC starts](prefit-starts.png)

## Dlaczego Rs/Rsh nadal kosztują

[inference, model + measured J] Dla Rs·I≪A·kT/q względna kolumna Rs staje się mała; u/Rsh poniżej sigma usuwa informację o Rsh. W 6p/7p przy alpha=1 zależy od danych tylko suma Gsh+Gsh2. Dla alpha≈1 kolumny są niemal równoległe. SVD i correlations pokazują płaską lub bardzo wąską dolinę mimo wizualnie doskonałej curve. Wartości Rs/Rsh mogą przemieszczać się daleko przy małej zmianie curve; **dobry start krzywej nie jest dobrym wyznaczeniem wszystkich parametrów**.

[source/inference] More history-max scaling, log Rs i conductances już są w425. Damping reset oraz bounds zmieniają długość i projekcję kroku; TIGHT425 wymaga dodatkowego polish do target1e−13 albo counter8 po gtol1e−8. To koszt rzeczywisty, ale nie zawsze zbędny: poniższe kontrprzykłady z nowego signed map dowodzą, że prosty stop przy gtol czasem kończy za wcześnie. Nie przypisujemy samemu resetowi mu osobnego zmierzonego procentu czasu. Lambert W w log-domain i model/J nie były zmieniane; nie wykazano, że to jego regime jest przyczyną tych tail cases.

## Kandydaci i kontrakt

Wszystkie wymagane rodziny zmierzono na tej samej mapie i assigned HZB. Geodesic używa directional second residuals i guard; Broyden odświeża J co5 accepted steps i kończy true-J polish w łącznym cap300; momentum .5 działa tylko przy first trial, potem fallback LM; line search to backtracking na LM step; subspace2D minimalizuje 2D quadratic w trust ball przez multiplier bisection. VARPRO: bounded inner active-set QR, numerical reduced J, tylko signed_sigma; legacy=N/A. Augmented QR faktoryzuje [J;sqrt(mu)D], nie H.

To **własne izolowane polityki w loop425**, nie pełne executables GSL/Ceres/MINPACK. Curvature/QR/Broyden/VARPRO probes używają scalar model/J, podczas gdy reference objective ma AVX2. Zatem ich wall opisuje ten pilot; nie dowodzi granicy wydajności zoptymalizowanej implementacji bibliotecznej. Finite-difference reduced J jest istotnym kosztem VARPRO. [Literatura z konkretnymi mechanizmami plateau i różnicami implementacji](literature.md).

| method | pooled median/p95 iter | median fit [us], screen | pełny kontrakt PASS cells | changed scientific draws | when to use |
|---|---:|---:|---:|---:|---|
{table}

Pooled quantiles ze wszystkich draws; wall screen ma n=1/cell i mixed CPU contention, **nie jest potwierdzonym speed rankingiem**. Result identical oznacza tu tolerance/distribution/quality contract, nie bit identity; tylko reference ma bit-identical expectation. Calls, Jacobian evaluations, rejected trials, χ² oraz wszystkie parametry są zapisane per draw w NPZ i per cell w CSV. Numerical Recipes nie daje darmowej pamięci poprzednich kroków; współczesne metody trzeba oceniać razem z kosztem i robustness. Zmiana liczby iteracji bez zgodnego wyniku nie jest acceleration.

![Screen metod](methods-screen.png)

## Pełny gate finalistów i odtworzone kontrprzykłady

| metoda | distribution PASS N20k | draws z χ² increase>1e−8 | max quantile shift/sigma | min KS p |
|---|---:|---:|---:|---:|
{gtable}

5 naruszeń χ² stationarity odtworzono po final rebuild z identycznym baseline wynikiem. Każde jest flat i scientific undetermined; to **nie** powód do zignorowania wcześniej ustalonego kontraktu χ². Continuation425 z ich endpointów odzyskuje niższy koszt. [Pełne kontrprzykłady, gradient i alternatywy](stationarity-chi-counterexamples.json), `rare-*.npz` zawierają y, sigma i starts.

| case / sample ID | χ²425 | χ²early | iterations425/early | χ² po continuation425 |
|---|---:|---:|---:|---:|
{raretable}

Niezależny seed, N30k:

| case | metoda | distribution PASS | χ² failed draws | max relative χ² difference |
|---|---|---:|---:|---:|
{spottable}

Parametric distribution gate nie wystarcza: ogromne sigma słabego shuntu może ukryć nieliczne różnice minimów. Current scaling odpada również w KS na tiny Rs, nawet gdy quantile shifts są małe. Augmented QR przy tych stopping/bounds także ma χ² counterexamples — nie rekomendujemy prostej podmiany linear solve jako gwarantowanego wyniku/speed.

## Timing potwierdzający CPU

N5000/noise1%, 6 workers, 5 interleaved repetitions +5 A/A, warm-up; batch wall obejmuje dispatch/thread creation i solves, poza noise generation, diagnostics i file I/O. Kryterium: delta>max(5%,3CV), Mann–Whitney p<.05 w obu seriach. Power plan Balanced, i7-13700KF/24 threads; nie zmieniano QoS/affinity/power. W tym bloku zakończono własne równoległe kampanie; inne programy/jobs pozostają ograniczeniem maszyny współdzielonej. [Wszystkie timings](speed.csv), [CV/p i decyzja](speed-summary.csv), [warunki](conditions.txt).

| case | metoda | baseline run/A-A [ms] | candidate run/A-A [ms] | wall reduction run/A-A [%] | confirmed |
|---|---|---:|---:|---:|---|
{speedtable}

Confirmed dotyczy tylko timingu i danej komórki; failed accuracy/contract nadal wyklucza globalną rekomendację. Nie używamy timingów z gpurefill2/3 lub phys1 jako pomiarów tego jobu.

## NR review: VARPRO i sampling

Review nrrev2 odczytano po ukończeniu. VARPRO mierzono dla każdego signed synthetic/matched cell, bez cichej zmiany legacy objective. Zmniejsza nonlinear dimension, ale ten bounded finite-difference pilot jest drogi i często nie odtwarza całego kontraktu425. Ewentualny kolejny eksperyment: analytic reduced J z poprawną obsługą active set; obecnych czasów nie traktować jako dowodu, że VARPRO matematycznie nie ma potencjału.

Sampling: 3 cases, N256/1024/4096, **16 niezależnych seeds/scrambles** na punkt, reference32768 IID z innym seed. Nominal starts bez perturbation izolują sampling; wymiar Sobol=#voltage points, nie liczba parametrów. Pełne scrambled power-of-two nets, Gaussian inverse CDF z otwartymi endpoints. Mierzono mean/median/q5/q95/sigma RMSE, convergence i wall. Zależnym parom/nets nie przypisano IID KS p-value. [Pełne wyniki](sampling-summary.csv), [reference uncertainty, block SE approximation](sampling-reference-uncertainty.csv).

| case, N4096, Rs | relative sigma RMSE IID | antithetic | Sobol |
|---|---:|---:|---:|
{chr(10).join(sampletable)}

Sobol jest obiecującym pilotem precision-per-fit; antithetic nie pomaga automatycznie σ̂. Dla near-linear parameters para ±epsilon powtarza kwadrat odchylenia, choć stabilizuje mean. Reference samo ma error; 8-block SE jest przybliżeniem, nie oracle. Pilot nie kalibruje coverage ani pełnego joint distribution gate i nie uprawnia do stałego zmniejszenia N w produkcie. T306 dotyczy stabilizacji estymatora jego wybranego MC distribution, nie odzyskania brakującej informacji o Rsh.

![Sampling RMSE](sampling-rmse.png)

## Propozycja dla właściciela

**Zachować default LM425.** Najmniejszy następny ruch to jawne źródło startu i identifiability/scientific status obok solver status, zgodnie z planem model runtime. Jeżeli wybierać acceleration, badać opt-in stationarity wyłącznie na zweryfikowanej legacy whitelist albo dopiero z rank/bound guard i oddzielnym pełnym gate. Wszystkie5 N20k counterexamples są flat, lecz sam pomysł rank guard **nie został tutaj wdrożony ani zatwierdzony timingiem**; nie rekomendujemy zwracania po prostu dowolnego endpointu z flagą undetermined.

Dla nowych signed fits najpierw potrzebny jest poprawny kontrakt jakości i walidacja trudnych matched cells. VARPRO z analytic reduced J i randomized Sobol to dwa kierunki dalszego eksperymentu; nie zastępują current model, measured sigma ani testów coverage. [Źródła pierwotne i NR §15.5](literature.md) wyjaśniają mechanizmy, nie zapewniają uniwersalnego tuningu plateau.

**Leave as-is:** Drobiazg31–32, shared FP64 math, analytic J, log Rs/ I0, conductances, history-max More, pełna populacja, LM425 oracle. **Simplify away:** ślepy momentum/uphill, „więcej kroków musi rozwiązać brak informacji”, full global search dla każdego bliskiego MC startu oraz uznawanie finite lub small χ² za identifiability.

## Build, testy, granice i hygiene

Build wykonano w `D:/SJCM/01_SemiconductorStudio/SST-Experiments/GPU-fit-bench/lmtune/build`, MSVC19.44 Release /O2 /fp:strict /arch:AVX2. [Final build](build-final.log), [final CTest](ctest-final.log): instrumentation/product425 bit parity na19×129 draws; analytic J finite differences; all-candidate finite/bounds; bounded VARPRO exact truth; zero-start perturbation. Cross-revision reference parity: **27 200 draws**. Pierwszy rebuild ujawnił brak zależności generatora; dodano CMAKE_CONFIGURE_DEPENDS, final build/test wykonano ponownie. Nie zaliczamy wcześniejszego testu starej DLL jako final testu.

GPU to confirmation, nie speed comparison: 6 cases ×257 draws ×2 policies; shared scalar i AVX2 CPU dały **0 parameter/χ²/status/iteration mismatches**. CMake nie znalazł CUDA toolset; użyto nvcc12.6+MSVC w tym samym build dir. [GPU logs](gpu.log), `gpu-*-receipt.json`, `gpu-*-avx2.json`, [GPU build](build-gpu.log). LNK4098 bootstrap warning pozostawiono; wykonane porównania przeszły. Nie uruchamiano Nsight/NCU ani sanitizer suite: GPU służy wyłącznie potwierdzeniu wybranej polityki.

Wszystkie builds/tests/GPU commands pod build-lock; GPU dodatkowo wspólny mutex. Pure numerical campaigns poza build-lock. Screen zrównoleglono do3 disjoint partitions ×6 threads po zachowaniu checkpointów; rewizje safeguardów ponownie zmierzono, nie odziedziczono ich starych wyników. Screen timings są przez to exploratory. Binaries obu rewizji, sources i fixtures mają SHA256. Tylko jeden build dir; evidence i potrzebne plotting deps zachowano. Automatyczna kontrola odrzuciła cleanup własnego uv-cache komunikatem „blocked by policy”, również po sprawdzeniu literalnej ścieżki. Cache pozostawiono: [TODO i gotowe polecenia](cleanup-TODO.md).

[Boundary audit](boundary-audit.txt): C++ data paths mają typed enums/layout/results/vectors i zero JSON/YAML roundtrips. Python JSON/YAML/CSV/NPZ występują przy disk evidence/project input; ctypes jest binding edge. Bez zmian źródeł produktu, bez git/GUI, bez tworzenia skills/MCP/agents. Jedyny wpis poza własnymi roots to jawnie żądana sekcja G8 w GPU Fitting note, append z zachowaniem istniejącego prefixu.

**Nie sprawdzono / ryzyko:** pełny N20–30k gate wszystkich14 kandydatów i wszystkich688 cells, coverage bootstrap, instrument sigma HZB, product NM/Core overhead i gotowe biblioteki GSL/Ceres/MINPACK nie były mierzone. Nie zatwierdzać nowego defaultu na podstawie N64 screening lub samego KS non-rejection. Ready commands, metodologia i kontrprzykłady pozwalają zawęzić kolejny job bez zmian fizyki lub progów.
'''
    (c.RUN/'lmtune1-report.md').write_text(report,encoding='utf-8')
    section=f'''\n\n## G8 LM tuning + synthetic map, 2026-12\n\n2026-12-02, lmtune1. [Pełny raport i PNG](D:/SJCM/01_SemiconductorStudio/tools/agents/runs/lmtune1/lmtune1-report.md); kod `SST-Experiments/GPU-fit-bench/lmtune/`. Bez zmian produktu/modelu i bez git.\n\n**Decyzja: zachować default LM425.** 688 cells N64 (4p/6p/7p, cztery noise levels, 16 assigned HZB i dokładne matched synthetics); pełny gate164 cells N20k dla current scaling/stationarity oraz4 spot cells N30k z nowym seed i augmented QR. Stationarity ma distribution PASS164/164, lecz5 χ² failures, max+4.16%; drugi seed T306/5% daje4 kolejne. Current scaling: PASS154/164; tiny Rs ujawnia KS failures. Żaden kandydat nie dostał globalnej rekomendacji.\n\nPrefit jest wykorzystywany: główny fit używa prefit/tuned.*, MC ideal pochodzi z fitu, ale free starts z prefitu (fixed z fitu). Default perturbation5%, benchmark3%. Prefit pomaga względem rzeczywistego Defaults control (np. T18113iter vs cap300), ale nie usuwa słabości shuntów ani resetu damping/scales. Model Drobiazg31–32 i existing log Rs/conductance/More pozostają.\n\nKnown truth map rozdziela stationarity, SVD identifiability, bias/spread i scientific acceptance: signed_sigma p<.01 rejected, flat/bounds/nonstationary/legacy likelihood → undetermined. HZB T321/T3304p, pozostałe14 6p; bez sztucznych dark7p. Brak measured sigma HZB nie został ukryty za GOF.\n\nGeodesic/damping/Broyden/momentum/line-search/dogleg/subspace2D/scaling/reparam/QR/VARPRO zmierzono jako izolowane polityki; pełne tabele i implementacyjne granice w raporcie. Scalar probes i numerical reduced J ograniczają interpretację ich wall. VARPRO tylko signed_sigma, bounded inner QR; bez zamiany legacy objective. Sobol pilot16rep ×N256/1024/4096 zmniejszał sigma-estimator RMSE; antithetic często pogarszał sigma. Nie jest to release gate dla nowego MC sampling ani coverage study.\n\nNastępny mały eksperyment: opt-in early stop tylko na verified legacy whitelist lub z odrębnym rank/bound guard i pełnym gate; sam guard nie był wdrożony. Dalszy potencjał: analytic reduced J VARPRO oraz precision-per-wall RQMC. Właściciel decyduje o produkcie. MSVC Release/CTest wykonane; GPU6×257×2 zgodne bitowo CPU scalar/AVX2.\n'''
    (c.RUN/'g8-section.md').write_text(section,encoding='utf-8')
    print('Wrote report and ready G8 section')
if __name__=='__main__':main()
