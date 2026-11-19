# gpuref — oracle prądu JFM

## Równania odczytane z kodu

`a=n(k_B/q)T`, `E=I0 exp(V/a)`, `Ec=I0 exp(clamp(V/a,-745,700))`.
`D=(a/Rs)W0((I0 Rs/a) exp(V/a))`, czyli `D=I0 exp((V-Rs D)/a)`.
`u=V-Rs D`. `P=Iph`. Brak składnika `-I0` we wszystkich modelach kodu.

| GpuModelType | Dokładna postać prądu kodu | Gdzie działa Rs / uwagi |
|---|---|---|
| SD0 | `Ec` | clamp wykładnika |
| SDRs | `D` | tylko gałąź diody |
| SDRsh | `E+V/Rsh` | brak clamp |
| SDRsRsh | `D+u/Rsh` | bocznik dodany po rozwiązaniu diody |
| SD0Iph | `Ec-P` | P odejmowane na końcu |
| SDRsIph | `D-P` | P nie wpływa na u |
| SDRshIph | `E+V/Rsh-P` | brak Rs |
| SDRsRshIph | `D+u/Rsh-P` | bocznik i P nie wpływają na u |
| SDRsRshAlphaRsh2 | `D+u/Rsh+u^alpha/Rsh2` | oba boczniki poza rozwiązaniem implicit |
| SDRsRshAlphaRsh2Iph | `D+u/Rsh+u^alpha/Rsh2-P` | oba boczniki i P poza rozwiązaniem implicit |

`Diode4P` i `Diode6P` to aliasy odpowiednio `SDRsRsh` i
`SDRsRshAlphaRsh2`, bez osobnych równań. CPU FitEngine wywołuje funkcje
`sst::physics` z tą samą strukturą. Kolejność mnożeń temperatury może się różnić.
CPU FitEngine i GPU dają `NaN` dla Rs=0 w każdym modelu z Rs; helper biblioteczny
CPU obsługuje Rs=0. Oracle stosuje fizycznie skończony limit Rs→0 i liczy te NaN
jako błędy, bez whitelisty.

Pełny model fizyczny w osobnej referencji:

`I=I0[exp(U/a)-1]+S U/Rsh+N U^alpha/Rsh2-P`, `U=V-Rs I`.

S/N/P są aktywne wyłącznie dla odpowiednich modeli, a Rs=0 dla modeli bez Rs.
Przyjęto standardową konwencję Shockleya z `-1`; różnica `I0` jest zatem
raportowaną różnicą definicji także dla SD0. Nawet po pominięciu `-1`, modele
z Rs i bocznikiem/Iph nie rozwiązują pełnego równania: kod używa D zamiast I
do spadku napięcia na Rs. Nie jest to błąd zaokrąglenia ani zadanie optymalizacji.

`u^alpha` oznacza literalną potęgę, tak jak `pow` w kodzie. Nie zamieniono jej na
`sign(u)|u|^alpha`. Ujemne u i niecałkowite alpha nie mają rzeczywistej wartości.
Pełny model z parzystym całkowitym alpha może mieć dwie rzeczywiste gałęzie albo
nie mieć rozwiązania; fixture zapisuje obie, zamiast ukrywać wybór gałęzi.

Instrukcje uruchomienia, format wariantów i kontrakt gate: [README.md](README.md).

## Wyniki tej sesji (2026-11-18)

**FAIL: 20 540 przypadków, 2464 naruszenia gate liczone jako para ścieżka/przypadek.**
Build: `D:/SJCM/01_SemiconductorStudio/SST-Experiments/GPU-fit-bench/oracle/build`.
MSVC 19.44, CUDA 12.6.20, RTX 4060, driver 610.88; domyślne opcje double, bez fast-math.
Uruchomiono cały CTest tego harnessu pod wspólnym build lock: self-check **PASS**,
double gate **FAIL**. To zmierzone błędy JFM, nie zaakceptowany baseline.

| Model | N | CPU max rel | GPU max rel | CPU/GPU NaN* | max ULP |
|---|---:|---:|---:|---:|---:|
| SD0 | 1784 | 4.04e-14 | 4.04e-14 | 0/0 | 109 |
| SDRs | 1834 | 5.34e-15 | 5.34e-15 | 49/49 | 54 |
| SDRsh | 1829 | 1 | 1 | 2/2 | 157 |
| SDRsRsh | 1919 | 8.88 | 8.88 | 89/89 | 58 |
| SD0Iph | 1829 | 1.89e-06 | 1.89e-06 | 0/0 | 330 |
| SDRsIph | 1919 | 1.51e-06 | 1.51e-06 | 89/89 | 57 |
| SDRshIph | 1909 | 2.01e-09 | 2.01e-09 | 2/2 | 196 |
| SDRsRshIph | 2079 | 1 | 1 | 169/169 | 120 |
| SDRsRshAlphaRsh2 | 2399 | 6.16 | 11.2 | 265/265 | 3570457852772352 |
| SDRsRshAlphaRsh2Iph | 3039 | 1 | 1 | 521/521 | 72 |

*NaN/Inf przy skończonej referencji mieszczącej się w double: **1186 na każdej ścieżce**.
Tabela relative error obejmuje tylko skończone wyniki z `|Iref|>1e-30 A`; NaN zawsze narusza gate.
Trzy niereprezentowalne referencje na każdy z modeli SDRsh/SDRshIph są osobno wyłączone.

| Model | max absolute error przy zerze [A], CPU/GPU | max log residual CPU/GPU |
|---|---:|---:|
| SD0 | 2.47e-45/2.47e-45 | 1.76e-14/1.76e-14 |
| SDRs | 2.39e-45/2.39e-45 | 0.107/0.107 |
| SDRsh | 0/0 | 0.00998/0.00998 |
| SDRsRsh | 1.53e-312/1.53e-312 | 0.276/0.276 |
| SD0Iph | 3.31e-55/3.31e-55 | 1.13e-06/1.13e-06 |
| SDRsIph | 1.12e-31/1.12e-31 | 0.0465/0.0465 |
| SDRshIph | 1.24e-59/1.24e-59 | 8.73e-10/8.73e-10 |
| SDRsRshIph | 1.53e-312/1.53e-312 | 15.2/15.2 |
| SDRsRshAlphaRsh2 | 1.53e-312/1.53e-312 | 0.855/1.09 |
| SDRsRshAlphaRsh2Iph | 1.53e-312/1.53e-312 | 15.2/15.2 |

CPU/GPU bitwise equal: **16740/18685** skończonych par. Log residual oznacza
`abs(log10(abs(Itest))-log10(abs(Iref)))`, tylko dla niezerowych prądów o tym samym znaku.
IFT vs finite differences: max scaled error **5.64e-23**, próg 1e-18 — **PASS**.
Referencje wybranych przypadków sprawdzono dodatkowo przy 100 cyfrach.

## Znalezione problemy

- **Rs=0:** GPU i CPU FitEngine dają NaN zamiast skończonego limitu; dotyczy wszystkich sześciu modeli z Rs.
- **Overflow przed Lambert W:** `m1-003598`, V=3.059153308 V, T=100 K, n=0.5, I0=1e-9 A, Rs=15 Ω:
  referencja 0.19845543997437967 A, CPU/GPU NaN. Sam prąd jest bezpiecznie reprezentowalny.
  W fixtures są też argumenty W od 1e300 do 1e10000; brak log-domain handling.
- **Cancellation i znak:** `m3-007361`, referencja −2.62354e-26 A, CPU/GPU +2.06795e-25 A.
  `m8-017496`: referencja 4.08460e-26 A, GPU 4.99286e-25 A; relative error 11.2.
- **Definicja fizyczna:** brak `−I0`, clamp SD0 oraz boczniki/Iph dodane po rozwiązaniu samej diody.
  Dla modeli z Rs nie jest to pełny implicit circuit model. Literalna potęga nonlinear ma ograniczoną
  dziedzinę i możliwą niejednoznaczność gałęzi; nie zmieniano jej definicji.

Dane do odtworzenia: [cases/grid.jsonl](cases/grid.jsonl), [derivatives.json](cases/derivatives.json),
[summary.json](cases/baseline/summary.json), [observations.jsonl](cases/baseline/observations.jsonl),
[log CTest](cases/baseline/ctest.log). Summary zawiera SHA-256 źródeł, worst IDs i szczegółowe metryki.

Zakres: siatka deterministyczna, nie wyczerpująca przestrzeń parametrów. Nie uruchamiano wariantów float.
JFM i SST-Libraries pozostały tylko do odczytu; nie wykonywano poleceń git.
