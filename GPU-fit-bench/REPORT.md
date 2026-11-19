# GPU MC fitting — G0 / G1 / G2

RTX 4060 (sm_89), CUDA 12.6.20, driver 610.88, MSVC 19.44 (VS 2022), Release, `-lineinfo -Xptxas=-v`. Build: `GPU-fit-bench/build`. Data: 2026-11-18.

**Zadany przypadek nie daje poprawnych fitów.** SDRsRsh, 100 napięć −0,5…1,0 V; [I0,n,Rs,Rsh]=[1,5e−9 A,2,15 Ω,50000 Ω], T=300 K. Bounds i NM jak w `../jax_mc_request.txt`, max_iter=500, tolerance=1, seed=42, noise=5%, start perturbation=0%. Model jawnie SDRsRsh (enum=3), mimo `model_type 0` w pliku. Ujemny prąd dla ujemnych napięć powoduje χ²=∞: logarytmiczna funkcja celu JFM wymaga dodatnich prądów. Wszystkie próby wykonują **500 iteracji**, zbieżność **0%**. Fits/s oznacza zakończone próby.

Wall time: mediana 3 powtórzeń po inicjalizacji CUDA; upload + oryginalny noise kernel + NM + synchronizacja + download wyników, bez alokacji i budowy czystej krzywej. Max diff = max |p−p_G0|/|p_G0| po wszystkich próbkach i parametrach, przy identycznym szumie.

| variant | precision | samples | time [ms] | fits/s | converged | max param diff vs baseline |
|---|---|---:|---:|---:|---:|---:|
| G0 | double | 1000 | 81.685 | 12242 | 0% | 0 |
| A | double | 1000 | 9.238 | 108244 | 0% | 0 |
| B | double | 1000 | 95.466 | 10475 | 0% | 0 |
| B | float | 1000 | 36.588 | 27331 | 0% | 8.73e-09 |
| B | float-float | 1000 | 154.550 | 6470 | 0% | 1.38e-16 |
| G0 | double | 5000 | 387.897 | 12890 | 0% | 0 |
| A | double | 5000 | 14.942 | 334618 | 0% | 0 |
| B | double | 5000 | 449.802 | 11116 | 0% | 0 |
| B | float | 5000 | 158.974 | 31452 | 0% | 8.73e-09 |
| B | float-float | 5000 | 728.120 | 6867 | 0% | 1.38e-16 |
| G0 | double | 20000 | 1524.339 | 13120 | 0% | 0 |
| A | double | 20000 | 51.592 | 387654 | 0% | 0 |
| B | double | 20000 | 1755.571 | 11392 | 0% | 0 |
| B | float | 20000 | 638.620 | 31318 | 0% | 8.73e-09 |
| B | float-float | 20000 | 2912.623 | 6867 | 0% | 1.38e-16 |

G0 kompiluje bezpośrednio cały oryginalny `gpu_backend.cu` i jego `.cuh` przez include, bez edycji algorytmu. A: 128 threads/block, ceil(samples/128) blocks, jeden fit/thread, oryginalne helpers. B: jeden warp/fit, lanes rozdzielają punkty, χ² przez `__shfl_down_sync`; SoA w shared memory, redundantne bookkeeping i osobna kopia stanu/lane. Wynik zapisuje tylko lane 0. Niedodatnie pomiary odrzucane są wspólnie przez warp.

**Kontrole.** Ostateczny CTest: **1/1 PASS**, `tests.log`. CPU reference: istniejący SST-Math `SANelderMead`, CPU model JFM, ten sam szum skopiowany z GPU; 100 próbek, max relative param diff **0**, identyczna liczba iteracji. Zgodność jest tu trywialna: brak skończonego minimum.

Dodatkowy diagnostic: 100 próbek, 0,05…1,0 V, tolerance=1e−12. Max relative param diff vs G0: A **0**, B double **1,23e−7**, float **1,00e−2**, two-float **4,27e−7**; CPU **6,64e−8**, bez różnic liczby iteracji. Wszystkie dochodzą do 500 iteracji. JFM `converged=1` oznacza tu wyłącznie skończoną końcową wartość statystyki. **B nie przechodzi bramki G1 1e−12.** G2 two-float mieści się w 1e−6 dla tego małego diagnostic; float nie.

G2 zachowuje regiony, aproksymacje i krok Halley oryginalnego Lambert W, przeliczone w wybranej precyzji. CUDA 12.6 nie zawiera tu `cuda::fpmp`; własne two-float operators używają FMA oraz exp/log. Sam model na 100 dodatnich napięciach: max relative current diff float **8,95e−7**, two-float **6,81e−14**. Input/noise i output storage pozostają double; arithmetic NM/modelu/χ² używa wybranej precyzji.

**Profiler.** Nsight Compute 2024.3 uruchomiono pod lockiem: **ERR_NVGPUCTRPERM** (`profiler.log`). Achieved occupancy, local traffic i FP64 utilization **niezmierzone**. Fallback `ptxas -v` (`build.log`): G0 84 registers / 1072 B stack; A 90 / 1072 B; B double 98 / 496 B / 18432 B shared; B float 81 / 272 B / 9216 B shared; B two-float 113 / 816 B / 18432 B shared. Wszystkie: **0 B spill stores/loads**. Stack nadal oznacza local memory; brak spills nie oznacza braku local traffic. Shared zawiera 32 kopie simpleksu. GPU pracuje w WDDM z innymi aplikacjami; pomiar nie izoluje sprzętu. CUDA 12.6 z MSVC 19.44 wymagała `-allow-unsupported-compiler`.

**Rekomendacja.** Najpierw ustalić objective obsługujący znak prądu i rzeczywiste kryterium sukcesu. A zachować jako najmniejszego kandydata G1: dla 20000 próbek **29,5×** względem G0, ale na odrzucanych danych. Obecnego B nie integrować: wolniejszy, zmienia trajektorię NM. G3: batched LM z analitycznym Jacobianem, poprawny signed-current objective, kontrola minimum, ≥99% rzeczywistej zbieżności i ≤50 iteracji. G4: reuse `KernelManager`/`code_gen` z GPU-integration, specjalizacja modelu i Jacobianu, NVRTC/cache poza pomiarem solvera. Wybór precyzji wymaga ponownej kwalifikacji na poprawnym MC workload.

Nie zmieniano JFM ani SST-Libraries; bez poleceń git. Nie wdrażano G3/G4; nie potwierdzono G1-B ani ogólnej bramki G2. Source identities: `sources.sha256`; odtworzenie pomiarów: `README.md`.
