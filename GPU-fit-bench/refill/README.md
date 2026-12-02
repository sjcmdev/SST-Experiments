# G6: refill dla Monte Carlo LM 425

Eksperyment headless; bez zmian produktu. `bench.cu` używa loadera, RNG, modelu i solvera z `../lm/bench.cu`. `prepare.py` generuje punkt wstrzymania z istniejącego `fit_variant`; asercje wykrywają zmianę kształtu źródła. Nie zmieniamy arytmetyki, bounds, stopping ani limitu 300 iteracji.

- `baseline`: jeden launch, niezależne fity do ich własnego końca.
- `round`: K iteracji, CUB DeviceSelect pakuje aktywne IDs, wolne miejsca dostają kolejne global sample IDs. Cały stan LM pozostaje zachowany.
- `handoff`: po N rundach niedokończony stan przechodzi na CPU; continuation wykonuje ten sam kod. Transfer i CPU work wchodzą do wall time.
- `persistent`: pełne warps mają wspólne granice K iteracji; zakończone lanes pobierają nowe IDs z atomic work queue. Stan pozostaje prywatny dla lane, bez globalnego CUB/relaunch.
- `drop`: limit K, odrzucenie każdego statusu innego niż stationary i nowe draws aż do N zachowanych wyników. Wyłącznie pomiar bias; nie jest polityką produkcyjną.

Build w `refill/build`: MSVC Release, CUDA 12.6, sm_89, `--fmad=false`, `/fp:strict`, lineinfo i ptxas resource output. Konfiguracja CMake wymaga istniejących read-only `lm/build/nm.cuh` i `nm_host.cuh` używanych przez bench harness. Wszystkie builds/tests/GPU runs uruchamiać przez `tools/agents/build-lock.sh`; GPU także pod `tools/agents/gpu.lock.d`.

```powershell
bash D:/SJCM/01_SemiconductorStudio/tools/agents/build-lock.sh cmake --build GPU-fit-bench/refill/build --config Release -- '-nr:false' '-m:1'
.venv/Scripts/python.exe D:/SJCM/01_SemiconductorStudio/tools/agents/runs/gpurefill2/run.py gpu ctest-repeat ctest --test-dir D:/SJCM/01_SemiconductorStudio/SST-Experiments/GPU-fit-bench/refill/build -C Release --output-on-failure --parallel 16
```

CLI: `refill_bench case.json output N noise_percent mode K [capacity=4096] [handoff_rounds=2] [reps=5]`. `compare` przeplata baseline/round/persistent/handoff/CPU; `sweep` porównuje K=4/8/16/32/64 i capacities 1024/4096/16384; `diagnose` zapisuje cykle próbek i mierzy kernel po usunięciu najwolniejszych 1/5/10%. Instrumentowane czasy nie służą do rankingu. Noise generation, input preparation i warm-up są wspólnym setupem przed pomiarem; timed GPU path zawiera allocation, upload identycznych noisy inputs, całą pracę GPU/host, download wyników i zwolnienie buforów. CPU otrzymuje te same host inputs i wykorzystuje 24 logical CPUs. Jest to CPU tego samego LM 425, nie późniejszy produkcyjny AVX2 backend z phys1.

Wyniki `.bin`: little-endian 8 doubles parametrów, chi, gradient, relative_change, step, dwa int32 (iterations/status), 104 bytes/sample. `.json` i `.bin` są granicami plikowymi; wykonanie i continuation przekazują typed C++ objects. `analyze.py` sprawdza statistical gate i pełną parzystość 104 bytes/sample. `campaign.py` odtwarza pomiary, a `fixtures.py` przygotowuje pełny zakres 16 HZB ze sprawdzeniem source DAT hashes.

Raport, metodologia, commands/receipts, surowe dane i profile: `D:/SJCM/01_SemiconductorStudio/tools/agents/runs/gpurefill2/` (wznowienie po gpurefill1). Jednoprzejściowy screen wybiera kandydatów; dopiero pięć przeplatanych powtórzeń i niezależne A/A pozwalają oceniać zysk. NCU może wymagać uprawnień do hardware counters; software occupancy/cycle proxies nie zastępują tych liczników.

## G7: long fits i finite oversampling

`longfits.cuh` rozszerza ten sam executable. `prepare.py` generuje z oryginalnego solvera host-only observation i eksperymentalne policies; asercje pilnują kształtu źródła. Produkt i `lm/` pozostają bez zmian. `--longfit case.json output N noise_percent mode [budget=300] [reps=1]`:

- `diagnose`: pełne FP64 CPU do własnego końca; `cpu.bin`, `initial.bin`, `y.bin`, `trace-offsets.bin` (uint64), `trace.bin` (144 bytes/outer iteration). Trace ma p[8], mu_begin/end, chi, gradient, relative_change, step i osiem int32: iteration/status/trials/rejected/solve_failed/invalid/clipped/accepted. Każda retry mnoży λ przez 2, zaakceptowana dzieli przez 10 z floor 1e-15, więc zapis zachowuje całą trajektorię λ. Instrumented wall nie służy rankingowi.
- `policies`: policy0=425, policy1=gradient stationarity, policy2=current column scaling, policy3=nominal fitted start, policy4=log-shunts (297), policy5=previous sample w deterministycznych łańcuchach po 8. To opt-in eksperymenty R2, nie nowy default. Policy1 identifiability flags powstają w analizie endpointów, poza timed solverem.
- `stationarity`: tylko policy0 i policy1 do potwierdzenia czasu po pełnym screenie; ten sam GPU code co `policies`.
- `race`: skończona pula, budget outer iterations, wynik i device-wide `%globaltimer` stationary completion; bez replacement draws. `longfit_analysis.oversample` wybiera pierwsze N ukończonych albo jawnie raportuje niedobór.
- `eval`: plikowy adapter `starts.bin` (N×8 doubles) i `y.bin` → niezmieniony 425, do conditional global start generators. Dane wewnątrz C++ pozostają typed.
- `check`: reference/observed/policies host-device parity, remainder i completion timestamp contract.

`longfit_campaign.py` odtwarza 19×4 komórki i x=5/10/20%; `global_starts.py` testuje SA/DE/CMA-ES/multi-start dopiero dla zmierzonego far prefit, zawsze z final LM425. CMA jest izolowane w run directory, nie zależnością projektu. `longfit_analysis.py` liczy SVD, noise/start/bound diagnostics i per-parameter gate; analiza nie trzyma build-lock. Raw physical JᵀJ condition zależy od jednostek; flat flag używa względnie skalowanego Jacobianu, progu 1e-8 jak G3b.

Raport, predeclared contract, receipts, tabele, wykresy i scoped evidence gate: `D:/SJCM/01_SemiconductorStudio/tools/agents/runs/gpurefill3/`. Konfigurować istniejący build z `-DREFILL_EVIDENCE=.../gpurefill3`; wszystkie builds/tests/GPU runs jak wyżej pod build-lock, GPU dodatkowo pod mutexem. Finite budgets wybrane na tej samej reference są exploratory i wymagają niezależnych seedów przed wdrożeniem. Acceptance nie wynika z samego x ani z 100% convergence zachowanych próbek.
