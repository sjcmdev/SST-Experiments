# auto1: JFM auto-prefit — wynik eksperymentu

Baseline → prototype: **HZB 14/16 → 1/16**, syntetyki canonical **8/30 → 10/30** trafień modelu.
**Wniosek: prototype nie poprawia trafności HZB; nie wdrażać obecnych progów.**
Trafienie oznacza wyłącznie zgodność modelu z etykietą; nie potwierdza poprawnego zakresu ani identifiability.

Generating model syntetyku nie musi być najniższym modelem rozpoznawalnym po dodaniu szumu lub obcięciu zakresu. Liczba trafień jest porównaniem etykiet, a nie samodzielną miarą poprawności statystycznej.

**Zakres zmian źródeł:** tylko nowy folder eksperymentu. JFM i `.git` bez zapisów; uruchomienia z `-B`. Baseline wywołuje bez zmian `cpp_adapter.auto_prefit_characteristic(..., options={})`, tak jak `JFMPythonPrefitBridge.cpp::runAutoWithPython`. Nie uruchamia późniejszego C++ Simplex/GPU ani GUI.

HZB: wszystkie 16 źródłowych `.dat`, kolumna 1 (druga). Import adapter używa jej też jako fallback `current_density`, dlatego bridge przekazuje `A/cm2`; bez przeskalowania wartości. Zapisany projekt ma 6p do T306 i 4p w T321/T330. To główna interpretacja etykiet właściciela; 6p/7p liczą się jako trafienie poniżej przejścia. Wariant „trzy najwyższe są 4p” zmienia wyłącznie T306.
Wariant top-3: baseline 13/16, prototype 1/16. Etykiety i zapisane parametry nie są wejściem do prototype.

YAML `Prototypes/JFM/install/app/config/jfm_user_settings.yaml` nie ma sekcji `auto_prefit`. Python defaults i C++ defaults okna: fraction=0.05, min=5, max=21. Bridge w tym snapshot przekazuje pusty dict, więc nawet zapisanie innych wartości YAML nie sterowałoby tym wywołaniem.

## HZB: baseline vs prototype

W komórce: model, zakres [V], reduced χ² przy istniejącej konwencji σ=max(10⁻¹², 1%·|I|). To wskaźnik porównawczy, nie χ² względem skalibrowanego szumu aparatury. Diagnostyka log-reszt: runs p / Ljung–Box p / Durbin–Watson. „brak” = brak propozycji; status w CSV.

2p=SD-0; 3p-Rs/Rsh dodaje dany resistor; 4p=SD-RsRsh; 6p dodaje alpha/Rsh2; 7p dodaje I_ph. `-ph` oznacza model z I_ph; pełne model IDs są w CSV.

| T [K] | GT | Baseline: model [V]; χ²ν | Prototype: model [V]; χ²ν | B/P hit | B: pR/pLB/DW | P: pR/pLB/DW |
|---:|---|---|---|---|---|---|
| 181 | 6p/7p [0.08, 0.91] | 4p [0.050, 0.640]; 1.5 | 5p-ph [2.010, 2.420]; 0.455 | ×/× | 0.0221/2.66e-06/1.51 | 0.0124/0.0147/1.34 |
| 191 | 6p/7p [0.08, 0.93] | 4p [0.050, 0.190]; 1.95 | 4p-Rsh-ph [0.080, 0.370]; 2.02 | ×/× | 0.000435/1.72e-06/3.64 | 0.92/0.0131/1.52 |
| 201 | 6p/7p [0.09, 0.93] | 6p [0.090, 0.950]; 2.22 | 4p [1.620, 2.020]; 0.342 | ✓/× | 0.0744/7.94e-21/2.09 | 0.04/0.313/1.34 |
| 209 | 6p/7p [0.09, 0.95] | 6p [0.090, 0.960]; 2.07 | 4p [1.390, 1.820]; 0.468 | ✓/× | 0.133/1.12e-36/2.32 | 0.0161/0.0183/1.08 |
| 217 | 6p/7p [0.09, 0.99] | 6p [0.090, 1.030]; 3.94 | 3p-Rs [0.090, 0.520]; 2.21 | ✓/× | 0.607/6.88e-25/1.37 | 0.127/0.015/1.23 |
| 227 | 6p/7p [0.09, 0.99] | 6p [0.060, 1.150]; 5.31 | 3p-Rs [0.070, 0.420]; 2.68 | ✓/× | 0.0652/1.76e-32/0.919 | 0.0185/0.0205/1.14 |
| 237 | 6p/7p [0.10, 1.14] | 6p [0.070, 1.170]; 5.09 | 6p [0.010, 0.600]; 7.5 | ✓/✓ | 5.6e-08/7.23e-30/0.931 | 0.312/0.0302/1.87 |
| 247 | 6p/7p [0.10, 1.07] | 6p [0.070, 1.100]; 5.22 | 3p-Rs [0.080, 0.410]; 2.22 | ✓/× | 8.7e-07/7.4e-30/1.07 | 0.168/0.0162/1.43 |
| 257 | 6p/7p [0.10, 1.02] | 6p [0.070, 1.050]; 4.97 | 3p-Rs [0.080, 0.410]; 2.45 | ✓/× | 7.92e-07/3.3e-32/1.12 | 0.168/0.0101/1.03 |
| 267 | 6p/7p [0.10, 0.99] | 6p [0.070, 1.020]; 5.13 | 3p-Rs [0.080, 0.410]; 2.15 | ✓/× | 0.00217/1.26e-29/1.05 | 0.984/0.0195/1.44 |
| 277 | 6p/7p [0.11, 0.96] | 6p [0.080, 0.990]; 4.97 | 3p-Rs [0.010, 0.300]; 20.6 | ✓/× | 0.0592/6.42e-26/1.41 | 0.0268/0.214/0.876 |
| 286 | 6p/7p [0.11, 0.93] | 6p [0.080, 0.960]; 4.05 | 3p-Rs [0.100, 0.410]; 2.74 | ✓/× | 0.000974/3.2e-26/1.23 | 0.0748/0.0563/0.854 |
| 296 | 6p/7p [0.11, 0.91] | 6p [0.080, 0.940]; 4.29 | 4p-Rsh-ph [0.090, 0.400]; 0.921 | ✓/× | 6.62e-05/1.05e-20/1.29 | 0.457/0.0119/1.7 |
| 306 | 6p/7p [0.11, 0.88] | 6p [0.080, 0.910]; 3.59 | brak | ✓/× | 0.291/1.55e-24/1.62 | — |
| 321 | 4p [0.17, 0.85] | 4p [0.130, 0.880]; 4.47 | brak | ✓/× | 0.0843/4.86e-20/1.41 | — |
| 330 | 4p [0.12, 0.83] | 4p [0.100, 0.860]; 4.12 | brak | ✓/× | 0.0636/5.62e-21/1.45 | — |

Średnia szerokość propozycji (brak=0): **0.846 V → 0.300 V**. Jedyne trafienie modelu prototype, T237, obejmuje 0.01–0.60 V zamiast referencyjnego 0.10–1.14 V; nie jest sukcesem szerokości zakresu.

Przyczyny każdego miss: kolumna `explanation` w [comparison.csv](comparison.csv); pełne candidate traces w `results/`. W HZB:

- **Baseline T181/T191:** po zaakceptowaniu wycinka 4p ladder kończy się bez przetestowania 6p (brak edge-driven child). Są to odpowiednio tylko 0.59 V i 0.14 V zakresu.
- **Prototype — struktura log-reszt GT:** T191, T267, T277, T296, T321, T330. Żaden sprawdzony zakres GT nie przechodzi obu testów reszt.
- **Prototype — identifiability GT:** T181, T201, T209, T217, T227, T247, T257, T286, T306. GT przechodzi test reszt, ale nie Jacobian/extra-parameter uncertainty gate.
- **Fałszywe alternatywy:** zakres poza referencyjnym forward region w T181, T201, T209; aktywny bound A w T181, T191, T201, T209, T277. Prototype nie kontroluje kotwicy informacyjnej ani active bounds; sama lokalna covariance dodatkowych parametrów nie zabezpiecza przed tym problemem.

Wszystkie 16 wybranych baseline odrzuca Ljung–Box na log-resztach przy α=0.01, także 14 zgodnych z GT. To przesłanka do sprawdzenia korelacji/kwantyzacji szumu i model parity, nie dowód, że modele właściciela są błędne. Przed hard gate potrzebna jest covariance/noise calibration z powtórzeń pomiaru lub niezależnej charakterystyki aparatury; nie należy dopasowywać jej do GT.

## Syntetyki i robustness

Z `example-data/syntetic-data/.../canonical`: wszystkie istniejące `truth.json` (10 rodzin), każda clean, noise1%, noise5%, seed=42: 30 charakterystyk, bez downsampling. Pełne indywidualne zakresy, χ²ν, diagnostyka obu metod i relative errors znanych parametrów dla trafionego modelu: [comparison.csv](comparison.csv).

| Model GT | clean B/P | noise 1% B/P | noise 5% B/P |
|---|---|---|---|
| SD-0 | brak / 3p-ph | 2p / 3p-ph | 2p / 3p-ph |
| SD-0-I_ph | 3p-ph / 3p-ph | 3p-ph / 3p-ph | 3p-ph / 3p-ph |
| SD-Rs | brak / 4p-Rs-ph | 4p / 4p-Rs-ph | 4p / 4p-Rs-ph |
| SD-Rs-I_ph | brak / brak | 5p-ph / 4p-Rs-ph | 3p-ph / 3p-ph |
| SD-RsRsh | brak / 5p-ph | 4p / 4p | 2p / 4p |
| SD-RsRsh-I_ph | brak / brak | 5p-ph / 4p-Rs-ph | 3p-ph / 3p-ph |
| SD-RsRsh-alpha-Rsh2 | brak / 7p | 6p / 6p | 3p-Rs / 6p |
| SD-RsRsh-alpha-Rsh2-I_ph | brak / brak | 5p-ph / 4p-Rs-ph | 3p-ph / 3p-ph |
| SD-Rsh | brak / 4p-Rsh-ph | 4p / 3p-Rsh | 4p / 3p-Rsh |
| SD-Rsh-I_ph | brak / 3p-ph | 3p-ph / 3p-ph | 3p-ph / 3p-ph |

**Istotny confound:** generator używa pełnego implicit I(V), `expm1` i signed nonlinear shunt; Python prefit używa `exp`, oblicza diode-only series voltage, a dopiero potem dodaje shunt, oraz `U**alpha` bez signed power. Ten sam model_id nie gwarantuje tych samych równań. Prototype zachowuje evaluator JFM, aby nie przypisywać zmiany fizyki algorytmowi selekcji. Clean nie musi zatem mieć pełnego poprawnego zakresu ani χ²≈0. Maska I≤0/V≤0 dodatkowo usuwa informację o I_ph i reverse bias.


Dokładny powód każdego miss jest w kolumnie `explanation` pliku `comparison.csv`; odróżnia timeout, niewejście w model GT, odrzucenie reszt, identifiability i promotion/ranking.

Dodatkowe perturbacje: seed=20261118; noise3% (floor 10⁻¹²), losowo brak 20% punktów, co 17. punkt I=0 i co 29. od indeksu 7 I<0. Baseline otrzymuje te same surowe perturbacje; prototype jawnie maskuje I≤0 oraz V≤0 przed log-fit.

Przypadki: T181, T330, canonical noise1% 4p i 6p; cztery charakterystyki × trzy perturbacje × dwie metody. Noise3% oznacza szum dodatkowy względem wyjściowej charakterystyki.

| Perturbacja | N obu metod | B/P trafienia | B/P brak propozycji |
|---|---:|---|---|
| noise3 | 4 | 2/4 | 0/0 |
| missing20 | 4 | 2/3 | 0/0 |
| nonpositive | 4 | 0/2 | 3/0 |

Prototype poprawia wynik po dodaniu iid noise3% (4/4). Ten paradoks nie potwierdza lepszego modelu; pokazuje wrażliwość gate na strukturę szumu i potrzebę niezależnej noise calibration. Próba robustness to tylko cztery przypadki.

## Algorytm prototype (7 kroków)

- `prepare_sample`: finite, sort, duplicate averaging; jawne maskowanie I≤0/V≤0. Minimum 35 punktów.
- Registry wszystkich 10 modeli: obie gałęzie, 2p → obie 3p → 4p → 6p → 7p (oraz prostsze I_ph). Starty z `run_prefit(refinement_passes=0)` i bounded multistart `least_squares` na log(I); bez wiedzy o T/GT.
Gdy najniższy poprawny model obejmuje cały dodatni span, dalsze wyższe rzędy są zdominowane i wyszukiwanie kończy się.
- Runs test oraz Ljung–Box do 10 lagów na log-resztach: oba p≥0.01; DW i ACF do audytu. Szum log(I) z MAD drugich różnic /√6; raportowany noise χ², bez traktowania struktury jako nowej estymaty szumu.
- Identyfikowalność z Jacobian: column-scaled condition<10⁶, czułość kolumn>10⁻⁶. Marginalny stderr dodatkowych parametrów <0.5 w log-scale lub <50% dla alpha/I_ph; corr oraz wspólne I0/A pozostają diagnostyką. Poprawna rodzina może wymagać abstencji.
- Zakres: pełny, następnie szerokości 90…5% liczby punktów, także przy brzegach z `detect_fit_range`; min max(30,5k). Dwustronna ekspansja krokiem 5% i 1 punkt, stop po nieprzejściu testów. Maksymalizowana szerokość w V w sprawdzonych oknach, nie liczba punktów. Bez dowodu globalnego maksimum.
- Dodatkowe parametry wymagają same-range F-test p<0.01. Jest przybliżony: nonlinear nesting i granice parametrów wymagają parametric bootstrap przed integracją. Pareto front (k, width_V); najniższy rząd w granicy 2% pełnego dodatniego span od najszerszego poprawnego okna.
- `temperature_consistency`: porównanie log-parametrów A/Rs/Rsh/alpha z sąsiadami, propozycja tie-break tylko dla tego samego rzędu i podobnej szerokości; bez wymuszania gładkości/przejścia. Niezależne propozycje pozostają w głównej tabeli; audit w `results/temperature_consistency.json`.

Wykryte przedziały przejścia 6p/7p→4p [K]: **brak wiarygodnego przedziału**. Zapisany projekt wskazuje 306–321 K; opis top-3 dopuszcza także 296–306 K. Jeśli algorytm nie znajduje obu sąsiednich poprawnych modeli, nie imputuje transition temperature.

## Pareto front pokazany do decyzji

Wszystkie fronty z zakresami i condition: [pareto.csv](pareto.csv). HZB poniżej (rząd: szerokość [V]):

| T [K] | Niezdominowane propozycje |
|---:|---|
| 181 | 3p-Rs: 0.310; 5p-ph: 0.410 |
| 191 | 4p-Rsh-ph: 0.290 |
| 201 | 3p-Rs: 0.310; 4p: 0.400 |
| 209 | 3p-Rs: 0.300; 4p: 0.430 |
| 217 | 3p-Rs: 0.430 |
| 227 | 3p-Rs: 0.350 |
| 237 | 3p-Rs: 0.430; 6p: 0.590 |
| 247 | 3p-Rs: 0.330 |
| 257 | 3p-Rs: 0.330; 4p-Rsh-ph: 0.340 |
| 267 | 3p-Rs: 0.330 |
| 277 | 3p-Rs: 0.290 |
| 286 | 3p-Rs: 0.310; 4p: 0.360 |
| 296 | 4p-Rsh-ph: 0.310 |
| 306 | brak |
| 321 | brak |
| 330 | brak |

## Co zmienić w JFM po akceptacji

1. Najpierw uzgodnić evaluator: `current_models.py` vs generator i C++ model. Dodać parity checks na tych samych parametrach (reverse bias, I_ph, shunt/series). Bez tego metryka trafień syntetycznych miesza dwa problemy.
2. `residual_diagnostics.py`: log-reszty, runs/ACF/Ljung–Box, jawna noise estimate/maska; `types.py`: typed diagnostics i status `NoAdequateIdentifiableFit`.
3. `adaptive_range.py::{fit_and_diagnose,locally_expand_range,optimize_range_for_model}`: zachować Jacobian, bounded starts, kontrolować active bounds i czułość wspólnych I0/A; zakotwiczyć zakres w informacyjnym diode/exponential region, aby wykluczyć osobne plateau patches. Wyszukiwanie obu brzegów i width_V zamiast samego point count. `model_selection.py`: porównania wyłącznie na wspólnym zakresie; bootstrap-calibrated promotion, bez AICc porównywanego między różnymi observations; jawny Pareto front. Registry pozostaje źródłem hierarchii.
4. `prefit.py::run_auto_prefit`, `cpp_adapter.py::auto_prefit_characteristic`: wyprowadzić front i typed errors; series-level neighbour tie-break w istniejącym Core command→job, bez nowego serwera/warstwy AI. `JFMPythonPrefitBridge.cpp::runAutoWithPython` ma przekazywać residual settings ze store; `JFMUserSettings.cpp/.hpp` + YAML dopiero po kalibracji progów. Python API przez istniejące nanobind/embedded package i tę samą ścieżkę Core command→job co GUI; ten folder jest samodzielnym eksperymentem, nie nową operacją produktu.

**Ograniczenia:** p-values są exploratory po przeszukiwaniu wielu okien (selection bias), próg corr/condition i reguła 2% nie są skalibrowane. Jacobian daje lokalną identifiability, nie globalną. Second differences przy brakujących/nieregularnych punktach obejmują krzywiznę sygnału. Nie użyto temperature priors do zmiany wyników i nie zrobiono held-out benchmark ani bootstrap. Nie rekomenduję bezpośredniego wdrożenia tych progów bez tych kontroli.

## Uruchomienie i sprawdzenia

Python 3.13.2, NumPy 2.5.0, SciPy 1.18.0. Źródła JFM kontrolowane SHA256 w `results/source_hashes.json`; runner odmawia mieszania zmienionych źródeł.

Jednakowy limit 180 s/przypadek; `BenchmarkTimeout` oznacza próbę bez zakończonego fitu, nie statystyczne odrzucenie. W tabeli oznaczony jako brak, a pełny status jest w CSV/JSON. Pierwsze 25 baseline zapisano bez limitu (każdy <180 s); następny wolny przypadek przerwano po >5 min i uruchomiono ponownie z limitem. Wynik przerwanej próby nie jest użyty.

Z katalogu `SST-Experiments` (każde polecenie obliczeniowe przez globalny lock):

```powershell
bash D:/SJCM/01_SemiconductorStudio/tools/agents/build-lock.sh .venv/Scripts/python.exe -B jfm-autoprefit/validate.py
bash D:/SJCM/01_SemiconductorStudio/tools/agents/build-lock.sh .venv/Scripts/python.exe -B jfm-autoprefit/run_experiment.py --method baseline --resume
bash D:/SJCM/01_SemiconductorStudio/tools/agents/build-lock.sh .venv/Scripts/python.exe -B jfm-autoprefit/run_experiment.py --method prototype --resume
bash D:/SJCM/01_SemiconductorStudio/tools/agents/build-lock.sh .venv/Scripts/python.exe -B jfm-autoprefit/run_robustness.py
.venv/Scripts/python.exe -B jfm-autoprefit/summarize.py
```

Build eksperymentu: bytecode wszystkich lokalnych skryptów do `SST-Experiments/build/jfm-autoprefit`; cały zestaw eksperymentu to `selfcheck.py`. Self-check uruchamiany z cwd tego build directory. Nie przebudowano C++ ani całego SST: brak zmian w ich kodzie. Status wykonania build/self-check zapisany w `validation.log`.

Kontrolowane timeouty: [('baseline', 'case-0004-SD-RsRsh-clean'), ('baseline', 'case-0006-SD-Rs-I_ph-clean'), ('baseline', 'case-0010-SD-RsRsh-alpha-Rsh2-I_ph-clean')]. Błędy wykonania: brak. Łączny czas obliczeń zapisanych przypadków: baseline 1236.3 s, prototype 1051.5 s (bez oczekiwania na lock).
