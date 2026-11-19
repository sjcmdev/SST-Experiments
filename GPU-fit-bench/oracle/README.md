# Uruchomienie i kontrakt

Z PowerShell, z dowolnego katalogu (wymagane CUDA 12.6, MSVC, Python + mpmath 1.3.0):

```powershell
bash D:/SJCM/01_SemiconductorStudio/tools/agents/build-lock.sh cmd //c D:/SJCM/01_SemiconductorStudio/SST-Experiments/GPU-fit-bench/oracle/build.cmd
bash D:/SJCM/01_SemiconductorStudio/tools/agents/build-lock.sh ctest --test-dir D:/SJCM/01_SemiconductorStudio/SST-Experiments/GPU-fit-bench/oracle/build --output-on-failure
```

Sam check: `python check.py --probe build/jfm_oracle.exe` (również pod build lock).
`--generate` odtwarza deterministyczną siatkę. Domyślnie używane są zapisane fixtures.
Build jest oddzielny od benchmarku; nie zmienia jego konfiguracji ani generatora.
`prepare.py` wycina **verbatim** prywatne funkcje/model registry CPU z
`JFMFitEngine.cpp` oraz rzeczywisty `evaluateCurrentKernel` z `gpu_backend.cu`.
Kompiluje je z oryginalnymi nagłówkami GPU, `iv.cpp` i `lambert_w.cpp` (Boost CPU).
SHA-256 pilnuje, że probe odpowiada obecnym źródłom. Zmiana źródeł wymaga ponownej
konfiguracji przez `build.cmd`. To narzędzie eksperymentalne, bez nowej operacji produktu.

Warunek double: max relative error ≤1e-12 dla `|Iref|>1e-30 A`, max absolute error
≤1e-30 A poniżej tego progu, zero NaN/Inf dla skończonej reprezentowalnej referencji,
brak skończonych wyników poza rzeczywistą dziedziną równania. Referencje większe
niż `DBL_MAX` są osobno liczone jako niereprezentowalne, a nie jako błąd double.
Nie ma tolerancji dla znanych usterek JFM. Exit code: 0 PASS, 1 numerical FAIL,
2 błąd narzędzia. CTest pozostaje czerwony, dopóki JFM nie spełni warunków.

Nowy wariant: dla każdego ID z `cases/grid.jsonl` zapisać JSONL
`{"id":"m0-000000","current_A":1.23}` (`null` dla NaN/Inf), a następnie użyć
`--variant file.jsonl`. Brakujące/nadmiarowe/powtórzone ID są błędem. Opcja
`--float-variant` raportuje metryki tego wariantu bez włączenia ich do gate double.
Istniejący CPU i GPU zawsze podlegają gate; błędów baseline nie maskuje float.

Referencja ma 50 cyfr dziesiętnych i własne mpmath Lambert W oraz safeguarded
Newton z bracketem. IFT dla kodu rozwiązuje trójkątny układ dwóch residuals dla `(D,I)`;
dla pełnego modelu używa `dI/dp=-F_p/F_I`. Analityczne partial derivatives
unikają cancellation przy różniczkowaniu residuals zawierających `exp(700)`.
Fixtures sprawdzają wszystkie osiem
pochodnych, w tym T, central finite differences z względnym krokiem 1e-12
i progiem scaled error 1e-18. Próbki są gładkie i mają dodatnie napięcie złącza.
To referencja G3, nie implementacja Jacobiana w JFM. Clamp jest uwzględniony
w pochodnych SD0/SD0Iph; dokładnie na granicy clamp funkcja zgłasza
`NondifferentiableClampBoundary`. Ujemne napięcie nonlinear nie ma gładkiej
rzeczywistej pochodnej względem alpha — `NonSmoothNonlinearJacobian`.
Osobny self-check porównuje reprezentatywne referencje przy 50 i 100 cyfrach.

`summary.json` raportuje również max `|log10(abs(Itest))-log10(abs(Iref))|`
dla niezerowych wyników o tym samym znaku, liczbę rozbieżności znaku,
liczbę bitwise equal CPU/GPU i rozbieżności statusu finite. Max ULP dotyczy
par skończonych; błąd prądu podlegający gate obejmuje też NaN/Inf. Zera utracone
przez underflow są widoczne w metryce znaku, ale podlegają progowi absolute error.

