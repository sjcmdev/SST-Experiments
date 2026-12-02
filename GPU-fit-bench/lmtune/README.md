# lmtune1

Eksperyment CPU-first, bez zmian JFM. Reference to read-only `wt-cl/jfmarr1` LM425, nie nowy model diody. Wyniki, PNG, manifesty i raport: `D:/SJCM/01_SemiconductorStudio/tools/agents/runs/lmtune1/`.

`prepare.py` generuje instrumentowaną kopię dokładnego loop425 i odrzuca zmianę jego kształtu. `bench.cpp` reuse produktowy model, residual, Jacobian, AVX2 i layout. Python przekazuje typed arrays przez ctypes; JSON/NPZ/CSV służą wyłącznie zapisowi evidence. Metody są opt-in w eksperymencie, nie w aplikacji.

Build w jednym `lmtune/build`, MSVC /O2 /fp:strict, bez fast-math. Polecenia z katalogu SST-Experiments:

```powershell
bash D:/SJCM/01_SemiconductorStudio/tools/agents/build-lock.sh cmd.exe /c D:/SJCM/01_SemiconductorStudio/tools/agents/runs/lmtune1/configure.cmd
bash D:/SJCM/01_SemiconductorStudio/tools/agents/build-lock.sh cmake --build GPU-fit-bench/lmtune/build --config Release -- /nr:false /m:1
bash D:/SJCM/01_SemiconductorStudio/tools/agents/build-lock.sh ctest --test-dir GPU-fit-bench/lmtune/build -C Release --output-on-failure
```

`campaign.py`: check, prefit, real, screen, matched, gate, stress, sampling, speed, revise. Pure numerical campaigns **bez build-lock**. `screen`/`revise` mogą dostać disjoint partition index/count, np. `screen 0 3`; każda używa sześciu native workers. W tym jobie najpierw zakończono wszystkie screen partitions, potem revise partitions; nie uruchamiać obu faz równocześnie. Zapisy per-cell są checkpointami tego jobu, nie cache o automatycznie weryfikowanej tożsamości nowych źródeł. Pełne nowe odtworzenie wymaga nowego evidence run i zmiany RUN.

`analyze.py` tworzy tabele/PNG; lokalne matplotlib deps są w run/deps. GPU to wyłącznie confirmation: build-gpu.cmd (nvcc+MSVC w tym samym build dir), następnie `confirm_gpu.py`, który sam trzyma build-lock i wspólny GPU mutex. Nie uruchamiać executable poza tym wrapperem.

N64 map to screening, nie release gate. Pełne N20k gates obejmują 19 fixtures, 16 dokładnych HZB-matched signed cases i sześć stress settings przy czterech noise levels. Scientific acceptance, stationarity i distribution parity są osobnymi metrykami. Szczegóły protokołu, źródeł i failed gates: raport lmtune1.
