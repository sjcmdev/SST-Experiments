# gpu0b — rzeczywiste wejścia JFM

RTX 4060, CUDA 12.6, Release. Build: `GPU-fit-bench/build` i `GPU-fit-bench/oracle/build`. Wszystkie buildy, testy i uruchomienia GPU pod globalnym build-lock. JFM bez zmian; bez poleceń git.

Wejścia przechwycone z rzeczywistego `RunJFMMonteCarlo` (łącznie z kalibracją), nie odtworzone ręcznie. `BuildFitData` wybiera zakres prefit; idealna krzywa pochodzi z fit, amplituda szumu = ideal×noise/100, sigma = max(abs(amplituda),1e−30). Free start = prefit, fixed = fit; bounds przez `ParameterSettingIncludingValue`. Pełne requesty i pochodzenie: `cases/*.resolved.json`.

Mediana 3 powtórzeń po warm-up: upload + noise kernel + NM + synchronizacja + download parametrów; bez alokacji, budowy idealnej krzywej i kalibracji. G0: oryginalny kernel, 1 aktywny lane/block; A: 128 fitów/block, fit/thread; B double: warp/fit, równoległe sumowanie objective. Wszystkie używają oryginalnego `evaluateJFMCurrent_d`. Float pominięty. GPU współdzielone (WDDM), pomiar bez izolacji sprzętu.

## HZB_T181_6p — SD-RsRsh-alpha-Rsh2

84 punktów, 0.08…0.91 V; T=181.0 K, 6 free/7 total, max_iter=100, noise=0.5%, perturbacja=3%, seed=3190758099, tolerance=-1.0. Prefit: saved.

| samples | G0 [ms] | A [ms] | B [ms] | G0/A | converged G0/A/B | mean iterations G0/A/B |
|---:|---:|---:|---:|---:|---|---|
| 1000 | 1570.387 | 253.925 | 100.760 | 6.18× | 100.0%/100.0%/100.0% | 100.00/100.00/100.00 |
| 5000 | 7969.561 | 506.346 | 478.384 | 15.74× | 100.0%/100.0%/100.0% | 100.00/100.00/100.00 |
| 20000 | 30873.776 | 1774.054 | 1958.820 | 17.40× | 100.0%/100.0%/100.0% | 100.00/100.00/100.00 |

A vs G0: parametry bitwise identical, prądy identyczne, iteracje/status identyczne. B vs G0: max param diff=0 rel; current diff=0 rel.

B parity: **PASS** względem G0 dla tego przypadku.

Ostrzeżenia prefit JFM: semilog_fit_failed.

## HZB_T247_7p — SD-RsRsh-alpha-Rsh2-I_ph

98 punktów, 0.1…1.07 V; T=247.0 K, 7 free/7 total, max_iter=100, noise=0.5%, perturbacja=3%, seed=3190758099, tolerance=-1.0. Prefit: JFM Python prefit_characteristic.

| samples | G0 [ms] | A [ms] | B [ms] | G0/A | converged G0/A/B | mean iterations G0/A/B |
|---:|---:|---:|---:|---:|---|---|
| 1000 | 2048.610 | 297.163 | 144.056 | 6.89× | 100.0%/100.0%/100.0% | 100.00/100.00/100.00 |
| 5000 | 9681.268 | 608.136 | 696.370 | 15.92× | 100.0%/100.0%/100.0% | 100.00/100.00/100.00 |
| 20000 | 38216.682 | 2203.095 | 2701.077 | 17.35× | 100.0%/100.0%/100.0% | 100.00/100.00/100.00 |

A vs G0: parametry bitwise identical, prądy identyczne, iteracje/status identyczne. B vs G0: max param diff=0 rel; current diff=0 rel.

B parity: **PASS** względem G0 dla tego przypadku.

Brak zapisanego 7p: wykonano JFM `prefit_characteristic` (light, oryginalny ręczny zakres) i `RunJFMSimplexFit`: 1 iter., converged=True. Szczegóły/ostrzeżenia w resolved JSON.

## HZB_T330_4p — SD-RsRsh

72 punktów, 0.12…0.83 V; T=330.0 K, 4 free/7 total, max_iter=100, noise=0.5%, perturbacja=3%, seed=3190758099, tolerance=-1.0. Prefit: saved.

| samples | G0 [ms] | A [ms] | B [ms] | G0/A | converged G0/A/B | mean iterations G0/A/B |
|---:|---:|---:|---:|---:|---|---|
| 1000 | 1050.573 | 160.619 | 77.234 | 6.54× | 100.0%/100.0%/100.0% | 100.00/100.00/100.00 |
| 5000 | 4853.287 | 304.462 | 370.803 | 15.94× | 100.0%/100.0%/100.0% | 100.00/100.00/100.00 |
| 20000 | 19041.982 | 1131.234 | 1464.802 | 16.83× | 100.0%/100.0%/100.0% | 100.00/100.00/100.00 |

A vs G0: parametry bitwise identical, prądy identyczne, iteracje/status identyczne. B vs G0: max param diff=0 rel; current diff=0 rel.

B parity: **PASS** względem G0 dla tego przypadku.

## synthetic_forward_4p — SD-RsRsh

58 punktów, 0.00909091…0.7 V; T=300.0 K, 4 free/7 total, max_iter=500, noise=5%, perturbacja=0%, seed=42, tolerance=-1.0. Prefit: request.

| samples | G0 [ms] | A [ms] | B [ms] | G0/A | converged G0/A/B | mean iterations G0/A/B |
|---:|---:|---:|---:|---:|---|---|
| 1000 | 5189.007 | 1190.713 | 230.952 | 4.36× | 100.0%/100.0%/100.0% | 500.00/500.00/500.00 |
| 5000 | 23400.332 | 2329.155 | 1054.201 | 10.05× | 100.0%/100.0%/100.0% | 500.00/500.00/500.00 |
| 20000 | 92241.688 | 8125.418 | 4466.830 | 11.35× | 100.0%/100.0%/100.0% | 500.00/500.00/500.00 |

A vs G0: parametry bitwise identical, prądy identyczne, iteracje/status identyczne. B vs G0: max param diff=4.09 rel; current diff=7.46e-05 rel.

B parity: **FAIL** względem G0 dla tego przypadku.

## Correctness

Nominalne prądy rzeczywistych requestów vs gpuref (CPU ideal i wspólny evaluator GPU): **PASS**; maks. rel. błąd GPU = 2.05e-15. Ta kontrola dotyczy nominalnych krzywych; globalny gate obejmuje także trudne granice domeny.

CTest benchmark: **1/1 PASS** (kontrola na 100 próbkach/przypadek; dodatkowo 16 próbek vs oryginalny GPU MC). CTest oracle: **1/2 PASS**, double gate FAIL. Oba zestawy uruchomiono w tym jobie.

gpuref uruchomiony na bieżących źródłach i dodatkowo na funkcji prądu benchmarku: **FAIL**, 20540 punktów, 3696 naruszeń path/case (CPU, GPU, benchmark). To nie jest zaliczona bramka dokładności; błędy baseline nie są whitelistowane. Szczegóły: `oracle/cases/gpu0b/summary.json`, `oracle-gpu0b.log`. A/G0 parity i zgodność requestu z oryginalnym GPU MC: `tests-gpu0b.log`; pełne wyniki: `results-gpu0b.csv`.

Rozkłady dla każdego wariantu, każdego N i każdego free parameter: **[distributions-gpu0b.csv](distributions-gpu0b.csv)** (mean i population std; nazwy parametrów i jednostki w CSV). A ma identyczne rozkłady jak G0.

`converged` w JFM MC oznacza skończoną końcową statystykę na idealnej krzywej, a nie osiągnięcie minimum. Ujemna tolerance wyłącza early stop po χ². Dlatego 100% converged przy max_iter nie dowodzi zbieżności optymalizatora.

## JFM robustness — bez poprawki produktu

Błędny zakres [0,0): CPU i CUDA biorą wszystkie punkty, status `completed`, zero warnings:

| case | points | I≤0 / NaN ideal | accepted CUDA/CPU | mean iterations CUDA/CPU |
|---|---:|---|---|---|
| HZB_T181_6p | 301 | 0 / 2 | 0/4 / 0/4 | 25/25 |
| HZB_T247_7p | 301 | 0 / 2 | 0/4 / 0/4 | 25/25 |
| HZB_T330_4p | 301 | 1 / 0 | 0/4 / 0/4 | 25/25 |
| synthetic_forward_4p | 58 | 0 / 0 | 4/4 / 4/4 | 25/25 |

Rzeczywisty engine uruchomiony na CPU i CUDA z błędnym zakresem [0,0) oraz z wymuszonym zakresem zawierającym ujemne napięcia: `cases/*.robustness.json`. `BuildFitData` po cichu bierze całą krzywą. Objective zwraca ∞ dla I_meas≤0 lub I_model≤0/NaN. MC może zakończyć się statusem `completed` i 0/N accepted, bez ostrzeżenia o domenie/range. Dla nonlinear ujemne napięcie wewnętrzne i niecałkowite alpha daje też NaN.

UI pokazuje „MC: completed, 0/N converged”; scatter: „Too few converged samples”. Nie wyjaśnia przyczyny. Odczyt kodu: `JFMImportDialogPanel.cpp:1295`, `JFMFitMonteCarloWidgets.cpp:258`; UI nie uruchamiano.

Propozycja minimalna do decyzji właściciela: jawnie odrzucać niepoprawny prefit range zamiast fallbacku; przed fit/MC sprawdzać finite oraz dodatniość pomiarów i idealnej krzywej i pokazać warning z liczbą/zakresem błędnych punktów. Ewentualne maskowanie tylko jawnie, ze wspólną maską dla V/I/sigma i przeliczeniem dof; walidacja modelu nadal potrzebna dla NaN/Rs=0. 0 accepted powinno generować widoczne ostrzeżenie.

Nie integrowano A/B, nie zmieniano JFM ani definicji objective. Ryzyko: baseline nie przechodzi globalnego oracle; czasy pokazują wykonanie obecnego algorytmu, nie kwalifikację poprawności fizycznej.

MC generuje dane z idealnej krzywej fit. Niedodatni surowy pomiar sam nie wymusza 0% accepted w MC, jeśli idealna krzywa pozostaje dodatnia. Simplex używa pomiarów.
