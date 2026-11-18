# CircuitCore-UI

Eksperymentalny edytor obwodów zastępczych i podgląd spektroskopii impedancyjnej/admitancyjnej.
Samodzielny program Windows/MSVC, bez zależności od kodu Simplex ani CUDA.

## Budowanie i uruchomienie

W PowerShell, z `D:\SJCM\01_SemiconductorStudio\SST-Experiments`:

```powershell
.\tools\premake5.exe vs2022
$msbuild = 'C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\MSBuild\Current\Bin\MSBuild.exe'
& $msbuild .\CircuitCore-UI\CircuitCore-UI.vcxproj /p:Configuration=Release /p:Platform=x64 /m
.\build\bin\Release\CircuitCore-UI\CircuitCore-UI.exe --self-test
.\build\bin\Release\CircuitCore-UI\CircuitCore-UI.exe --smoke-test
.\build\bin\Release\CircuitCore-UI\CircuitCore-UI.exe
```

Wymagane: Visual Studio 2022 Build Tools z C++, Windows SDK, OpenGL 3.3.
Biblioteki GLFW, GLAD, ImGui docking i ImPlot pochodzą z `SST-Experiments/vendor`;
JSON z `SST-Prototypes/Vendor/json/single_include`. DLL GLFW jest kopiowana podczas budowania.
`CircuitCore-UI/premake5.lua` jest dołączony przez `dofile` z głównego premake.
Brak `CUDA_PATH` pomija dwa projekty CUDA i pozwala wygenerować/buildować UI.
Przy ustawionym `CUDA_PATH` projekty CUDA nadal są dołączane ze swoją dotychczasową konfiguracją.

Osobne budowanie CircuitCore (ten sam katalog roboczy):

```powershell
.\tools\premake5.exe --file=..\CircuitCore\premake5.lua vs2022
& $msbuild ..\CircuitCore\build\CircuitCore.sln /p:Configuration=Release /m
..\CircuitCore\build\bin\Release\CircuitCoreTests.exe
..\CircuitCore\build\bin\Release\examples\01_randles_impedance_sweep.exe
```

Windows buduje GoogleTest z istniejących źródeł `SST-Prototypes/Vendor/GoogleTest`
(wzorzec gtest-all/gtest_main, współdzielony CRT). Linux nadal używa systemowych
`gtest`, `gtest_main`, `pthread` w filtrze `system:linux`.

## Obsługa

- Wybierz R/C/L/CPE/W/D (PN)/S (Schottky)/V/I i kliknij płótno. Siatka ma krok 20.
- Select: kliknięcie wybiera element, przeciąganie korpusu przesuwa. R obraca o 90°, Delete usuwa.
- Wire: kliknij kolejno dwa zaciski. Ground, Port + i Port - przypisują wskazany zacisk.
- Kółko powiększa wokół kursora; środkowy/prawy przycisk przesuwa widok; Esc anuluje narzędzie.
- Przewody śledzą zaciski przy przesuwaniu/obrocie. Skrzyżowania przewodów nie tworzą połączeń.
- Panel właściwości ma jednostki i przeciąganie logarytmiczne, również dla wartości źródeł ze znakiem.
  Ctrl+klik pola umożliwia bezpośrednie wpisanie wartości. Po wybraniu zacisku można usunąć jego przewody.
- Importuj np. `R0-p(R1,C1)-W1`, `R0-p(R1,CPE1)` lub zagnieżdżone `p(R0-p(R1,C1),R2)`.
  Import zastępuje schemat i ustawia domyślne wartości. Eksport redukuje bierne obwody R/C/L/CPE/W
  przez operacje szeregowe/równoległe; odrzuca mostki, źródła, diody i zwarte elementy.
- String przechowuje topologię; JSON przechowuje także wartości, zaciski, przewody, port i układ graficzny.
  Ścieżki są względem katalogu uruchomienia. Zapis JSON zachowuje poprzedni plik jako `.bak`.
  Nieudane wczytanie/import nie zastępuje bieżącego dokumentu. Brak automatycznego zapisu.
- Z/Y: Nyquist z równą skalą osi, Bode |Z| i faza oraz C-f i G/omega-f z logarytmiczną osią f.
- I-V/C-V: domyślnie tymczasowe źródło napięcia przy porcie, nieobecne w zapisanym dokumencie.
  Jeśli schemat ma już źródło polaryzacji, wybierz je z listy zamiast dodawać drugie równolegle.
  Dla C-V źródło musi być połączone zaciskami odpowiednio z P+ i P-.
  I-V pokazuje prąd dostarczany przez źródło do obwodu, z opcją log |I|.
- C-V: AC o amplitudzie 1 V przy zadanym f, świeży punkt DC dla każdego bias, C=Im(-Iźródła)/omega.
  Jest to małosygnałowe AC (amplituda normalizująca), nie duże wymuszenie nieliniowe.
- Aktualizacja po 180 ms od ostatniej zmiany. Pin zachowuje do 8 przebiegów, widocznych w danym trybie.
  CSV eksportuje aktualne dane z jednostkami w nagłówkach; nieudane punkty mają NaN.

## Architektura — 10 linii

```text
CircuitDocument.h: czyste dane elementów, węzłów, przewodów, portu i parametrów.
CircuitDocument.cpp: walidacja, wersjonowany JSON, parser i redukcja stringów.
Węzeł dokumentu oznacza zacisk; przewody łączą zaciski w klasy równoważności.
SchematicEditor: samodzielny widget ImGui/ImDrawList, bez wywołań symulatora.
AnalysisRunner::compileDocument: klasy węzłów -> CircuitBuilder -> CircuitDefinition.
AnalysisRunner::runAnalysis: lokalny registry, compile, parametry, stan, wyniki i diagnostyka.
Curves: dane liczbowe niezależne od GLFW/ImGui oraz kopiowalne snapshoty.
PlotViews: widoki ImPlot, bez wiedzy o edycji dokumentu ani solverze.
App: zestawia panel, obsługuje zmiany, pliki, przykłady i debounce.
main.cpp: tylko kontekst GLFW/OpenGL/ImGui, pętla i wejścia testowe.
```

## Zrobione i ograniczenia

Zaimplementowano elementy i edycję MVP, kompilację i diagnostykę CircuitCore, parser z autoukładem,
eksport redukowalnych obwodów, Z/Y, DC I-V, bias AC C-V, snapshoty, CSV, JSON oraz cztery przykłady.
Self-check działa także w Release i sprawdza parser/poprawne odrzucenia, kompilację,
granice Randlesa R0+R1 i R0, eksport zagnieżdżonego obwodu, JSON z backupem,
wartość C-V i oba rodzaje źródła polaryzacji, przykłady, CSV oraz diagnostykę błędów.

CircuitCore obsługuje węzły bez drogi DC do masy: po wykryciu osobliwej macierzy DC dodaje
GMIN=1e-12 S. Macierz AC/Z nie zawiera GMIN. Menu **Randles + Warburg** używa klasycznego
`R0-p(R1-W1,C1)`. Działają również szeregowe C/CPE/W, bez dodatkowych elementów w UI.
Idealne źródło V bezpośrednio na porcie zwiera go dla analizy Z — wybierz I-V/C-V albo usuń źródło.
Komunikaty i błędne punkty są pokazywane zamiast pozornie poprawnego widma.

Modele PN/Schottky udost?pniaj? Cj0 [F], Vbi [V], m, FC i tau [s] w panelu w?a?ciwo?ci.
Parametry s? zapisywane w JSON; starsze pliki otrzymuj? Cj0=tau=0.
C-V korzysta z modelu ?adunku CircuitCore i pokazuje pojemno?? ca?ego portu.
Obliczenia są synchroniczne; duże obwody mogą chwilowo blokować interfejs. Limity: 128 elementów,
1201 punktów częstotliwości, 301 punktów bias, 1 MiB JSON, 32 poziomy nawiasów.
Eksport stringu może zmienić kolejność równoważnych elementów szeregowych.
Nie zaimplementowano undo/redo, zaznaczania wielu elementów, przeciągania kolanek przewodów,
modelu Cj(V) z profilu domieszkowania/Poissona, walidacji porównawczej z impedance.py ani integracji z prototypem.

## Weryfikacja i osadzenie

MSVC Release po zmianie GMIN: CircuitCore 58/58 testów (52 dotychczasowe i 6 nowych),
CircuitCore-UI self-check PASS z klasycznym Randles + Warburg i szeregowymi C/CPE/W.
Wcześniej sprawdzono także 60 klatek OpenGL 3.3 (`--smoke-test`) oraz premake z i bez `CUDA_PATH`.
Nie budowano projektów GPU/Simplex ani nie uruchamiano kompilacji Linux.

Do prototypu przenieść widget SchematicEditor, PlotViews i model/runner; główne okno GLFW pozostaje
wyłącznie hostem eksperymentalnym. Następnie uruchamiać runner na workerze z numerem rewizji dokumentu,
udostępnić wybrane porty/wyniki modułom CV/DLCP, AS, IS i Walter oraz dodać Cj(V).
Nie należy przenosić obiektów CompiledCircuit poza
czas życia DeviceRegistry, na który wskazują.

D3: Release UI build i self-check PASS; self-check obejmuje analityczne C-V
obu diod i zachowanie wszystkich pi?ciu parametr?w po zapisie/odczycie JSON.
