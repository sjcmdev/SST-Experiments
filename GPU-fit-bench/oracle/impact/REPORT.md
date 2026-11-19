# gpuref2 — wpływ definicji prądu na HZB

**Decyzja: najpierw naprawić numerykę bez zmiany definicji; pełny circuit model wprowadzić jako wersjonowany model z jawnym refit.** Przy zapisanych parametrach zmiana równania daje **1,00–15,00%** różnicy prądu. Po porównywalnym refit poprawa χ² wynosi tylko **0,012–0,184%**, ale `I0` przy 181 K zmienia się o **−17,42%** względem refit obecnej definicji. Mała zmiana χ² nie oznacza zamienności parametrów.

## HZB: wyniki

16 zapisanych fitów, 1379 punktów; **6p: 181–306 K, 4p: 321/330 K**. Brak zapisanych 7p; pomiary są dark. Wzięto zapisane parametry, bez ponownego prefit. Prąd to druga kolumna DAT [A], nie trzecia kolumna gęstości. Zakresy odtworzono według `BuildFitData`: `[lower_index, upper_index)`. W tabeli rzeczywiste skrajne napięcia użytych punktów.

`max ΔI = max |I_code(p_saved)−I_full(p_saved)|/|I_full(p_saved)|`. `Δp` oznacza `100(p_full_refit/p_saved−1)` w kolejności **I0, n (=A w JFM), Rs, Rsh, α, Rsh2**; dla 4p pierwsze cztery. χ² podano jako **saved-recomputed / code-refit / full-refit**, wszystkie wartości ×10⁻⁴.

| T [K] | Model | Zakres [V] | max ΔI [%] | Δp [%], kolejność powyżej | χ² ×10⁴: saved / code / full | Δχ² full/code [%] |
|---:|:---:|:---:|---:|:---|:---|---:|
|181|6p|0,08–0,91|15,003|−29,97; −2,41; +0,77; −0,53; +0,37; −2,96|1,8163 / 0,9123 / 0,9106| -0,1836 |
|191|6p|0,08–0,93|8,900|−25,82; −1,77; +0,93; −0,27; +0,23; −1,72|3,2908 / 1,5633 / 1,5626| -0,0466 |
|201|6p|0,09–0,93|5,283|−4,15; −0,67; −0,00; +0,11; −0,43; −0,55|4,3273 / 1,8888 / 1,8873| -0,0808 |
|209|6p|0,09–0,95|3,648|−1,73; −0,48; −0,08; +0,20; −0,52; −0,22|5,4361 / 2,2967 / 2,2955| -0,0518 |
|217|6p|0,09–0,99|2,697|−4,49; −0,56; +0,15; +0,17; −0,39; −0,28|7,7466 / 3,8401 / 3,8396| -0,0131 |
|227|6p|0,09–0,99|1,903|+26,01; +0,74; −1,60; +1,66; −3,35; +2,77|7,6545 / 3,2846 / 3,2822| -0,0737 |
|237|6p|0,10–1,14|1,455|+21,11; +0,63; −0,93; +3,63; −5,17; +2,66|14,9799 / 9,5783 / 9,5761| -0,0230 |
|247|6p|0,10–1,07|1,194|+60,85; +2,25; −3,04; +30,86; −15,51; −5,40|15,5269 / 8,8880 / 8,8856| -0,0275 |
|257|6p|0,10–1,02|1,127|+61,46; +2,42; −3,54; +48,51; −19,55; −10,86|15,4127 / 8,9125 / 8,9105| -0,0227 |
|267|6p|0,10–0,99|1,086|+57,08; +2,41; −3,59; +750,19; −24,74; −36,62|14,8715 / 8,7025 / 8,7011| -0,0163 |
|277|6p|0,11–0,96|1,043|+40,24; +1,86; −3,12; +3,83·10¹⁰†; −10,69; −27,13|13,7718 / 8,3491 / 8,3478| -0,0164 |
|286|6p|0,11–0,93|1,037|+35,20; +1,74; −2,98; +3,17·10⁷†; −11,03; −30,55|11,7882 / 6,9547 / 6,9536| -0,0166 |
|296|6p|0,11–0,91|1,029|+30,14; +1,61; −2,75; +268,26†; −1,83; +3,54|11,2140 / 6,8365 / 6,8353| -0,0172 |
|306|6p|0,11–0,88|1,055|+24,74; +1,42; −2,43; +748,72†; −2,03; +3,99|9,3972 / 5,7200 / 5,7190| -0,0175 |
|321|4p|0,17–0,85|1,003|+8,72; +0,42; −1,16; +0,27|7,4923 / 4,7333 / 4,7327| -0,0117 |
|330|4p|0,12–0,83|1,040|+5,83; +0,21; −0,86; +0,05|7,1314 / 4,6806 / 4,6767| -0,0830 |

**Kontrola interpretacji:** zapisane fit mają `iterations: 1`; ich zapisane `chi_squared` nie odtwarza się z obecnego równania i danych (np. 181 K: zapis 0,91435·10⁻⁴, przeliczenie 1,81629·10⁻⁴). Nie uznano metadanych χ² za porównywalny baseline. Oba modele refitowano tą samą funkcją JFM `Σ[1−ln(I_model)/ln(I_meas)]²` (`sigma` ignorowana), na tych samych punktach i fallback bounds JFM. Użyto SciPy least_squares w log coordinates, start zapisany i cross-start między definicjami; to ta sama funkcja celu, inny optimizer niż JFM Simplex.

Zmiana **samej definicji**, full-refit względem code-refit: ΔI0 kolejno po temperaturach **−17,42; −10,00; −5,18; −3,37; −2,26; −1,29; −0,82; −0,41; −0,33; −0,25; −0,19; −0,17; −0,14; −0,12; −0,02; −0,05%**. Δn: −1,68% przy 181 K, −0,90% przy 191 K, od −0,50% do −0,09% dalej. Pełne przesunięcia wszystkich parametrów i χ² dla każdej temperatury: [results.json](results.json).

† `Rsh` przy 277–306 K ma płaską dolinę objective: cross-start daje bardzo różne wartości przy niemal identycznym χ². Te procenty są wynikiem konkretnego optimizer run, **nie identyfikowalną zmianą fizyczną**; 267 K również jest wrażliwe. Bez uncertainty/profile analysis nie interpretować takich zmian `Rsh` ani zmian `Rsh2` w oderwaniu od α. Zmiana α zmienia jednostkę `Rsh2` ([V^α/A]); procent `Rsh2` jest porównaniem współczynników w przyjętej konwencji SI.

Dominują boczniki rozwiązane poza sprzężeniem Rs. Wpływ samego brakującego `−I0` jest ograniczony przez `I0/|I_full|`: maksymalnie **0,05455%** (330 K), jeszcze mniej przy niższych T.

## (c)–(e): mierzalny prąd |I| ≥ 10⁻¹³ A

| Domena | N mierzalnych | (c) Rs=0 → NaN | (d) overflow exp przed W | (e) błędny znak |
|:---|---:|---:|---:|---:|
|Zapisane HZB, rzeczywiste punkty fit|1379|0|0|0|
|Lokalna obwiednia HZB, 64 zestawy/T|88 256|0|0|0|
|HZB z Rs=0, reszta zapisana|1379|1379|0|0*|
|HZB z n=0,05, reszta zapisana|1379|0|333|0*|

Obwiednia: rzeczywiste zakresy V/T; I0, Rs, Rsh, Rsh2 ×10^U(−1,1); n ×U(0,5,2), przycięte do [0,5;5]; α ×U(0,5,1,5), przycięte do [0,5;5]; seed 20261118. Dla bezpośredniego double exp→W (SciPy, nie binary Boost JFM) vs log-domain W: **0/88 256** relative errors >10⁻¹²; max **4,45·10⁻¹⁵**. Wszystkie składniki dark mają ten sam znak, więc nie ma cancellation sumy. Zapisane HZB: max V/a=34,70, max log(argument W)=9,51, daleko od overflow.

**(c)** Nie dotyczy zapisanych fit, ale **Rs=0 jest legalną, fizyczną granicą**, nie egzotycznym narożnikiem siatki. **(d)** Nie występuje w lokalnej obwiedni HZB; obecne bounds n∈[0,5] dopuszczają jednak wnętrze n=0,05 (poza przyjętą lokalną obwiednią n≥0,5), gdzie już zakresy V HZB dają 333 overflow exp, w tym 307 z niereprezentowalnym samym argumentem W. **(e)** Zmiany znaku z gpuref są poniżej progu pomiarowego; brak takich zdarzeń tutaj. To nie dowodzi ich braku we wszystkich projektach.

Osobny **illuminated stress, nie fit HZB**: te same V/T/parametry, Iph≤1 mA, dobierane dla residual current ≈2·10⁻¹³ A. W **994/994** mierzalnych punktach double ma relative error >10⁻¹² względem 70-digit oracle; max **1,11·10⁻⁵**, absolute ≤**2,21·10⁻¹⁸ A**, **0 zmian znaku**. Cancellation jest więc możliwe także w realistycznym prądzie mierzalnym, lecz tu jego absolute error jest pomijalny dla progu 10⁻¹³ A. Compensated sum nie usuwa błędu powstałego wcześniej w D/W.

*Znak oceniony dla skończonego oracle/limitu; NaN obecnego modelu nie jest poprawnym wynikiem. Liczby dotyczą jawnych zestawów punktów, nie objętości całej przestrzeni bounds. A=0 jest dodatkowo singular i nie było traktowane jako poprawny model.

## Dwie opcje

| Opcja | Koszt i zalety | Wady / wpływ na projekty |
|:---|:---|:---|
|**(i) Zachować definicje, poprawić numerykę**|Rs→0 limit; W z log(argumentu), asymptotic/Newton dla dużych argumentów; compensated sum i stabilne różnice blisko zera. Wspólna specyfikacja CPU/GPU + regression tests. Fast path HZB pozostaje exp/W, oczekiwany narzut mały; wolna gałąź tylko dla trudnych punktów.|Usuwa NaN/overflow, zachowuje znaczenie zapisanych parametrów. **Nie usuwa różnicy prądu 1–15%** względem circuit model. Compensated sum nie zastąpi kontroli błędu W przy cancellation. Nakład: mniejszy; konieczne pokrycie obu backendów i Rs=0.|
|**(ii) Pełny implicit circuit model**|W-start + safeguarded Newton na I, z domain/bracket checks; równoważne rozwiązanie na U=V−RsI jest stabilniejsze. Dla 4p istnieje pełna forma W — można uniknąć Newtona. Poprawna interpretacja fizyczna.|Wymaga wersjonowania modelu i świadomego refit, bez cichego reinterpretowania projektów. Przesunięcia jak wyżej, możliwa zmiana Arrhenius przez zależne od T przesunięcie I0. Nakład większy: solver, derivatives, domain/branch policy dla fractional α i ujemnych U, testy obu backendów oraz migracja.|

**Speed:** lokalny pomiar CPU NumPy, mediany 5 powtórzeń ×50 pełnych zestawów 1379 punktów: code ≈**0,166 ms**, full ≈**2,400 ms**, około **14,4×**. Obejmuje Python/vector overhead; nie jest prognozą binary JFM. Dla C++ 6p orientacyjnie **2–6× koszt ewaluacji** przy kilku Newton steps z exp/pow po W-start; wymaga benchmarku. 4p z analytic full W może mieć koszt zbliżony do obecnego. Nie przenosić tych mnożników na cały fit: liczba ewaluacji optimizer również się zmienia. Dokładne czasy konkretnego run: `results.json`.

## Odtworzenie i weryfikacja

Tylko CPU Python (NumPy/SciPy/mpmath; PyYAML do odczytu istniejącego projektu). Skrypt: [analyze.py](analyze.py); hashe projektu, DAT i źródeł objective/bounds w `results.json`. Zapis wyłącznie w `oracle/impact/`; bez zmian JFM i bez poleceń git.

```powershell
bash D:/SJCM/01_SemiconductorStudio/tools/agents/build-lock.sh python -m compileall -q GPU-fit-bench/oracle/impact
python GPU-fit-bench/oracle/impact/analyze.py
bash D:/SJCM/01_SemiconductorStudio/tools/agents/build-lock.sh python GPU-fit-bench/oracle/impact/analyze.py --self-check
```

Build Python: byte-compilation w `GPU-fit-bench/oracle/impact/__pycache__`, bez build produktu/GPU. **Self-check PASS (2026-11-19), exit code 0:** 144 niezależne porównania z oracle 70-digit (zapisane i refitowane parametry), 16 skończonych funkcji celu, limity Rs=0 i overflow oraz zgodność SHA-256 źródeł/danych. Build i self-check wykonano pod wspólnym lock.

Nie wykonywano nowych fitów GUI/headless JFM, bo wszystkie parametry były zapisane; nie badano uncertainty ani globalnego minimum. Ryzyko: niestabilne `Rsh` i różne metryki historyczne uniemożliwiają przypisanie całego przesunięcia saved→full zmianie definicji — temu służy kontrolny code-refit.
