"""Regenerate Polish report and machine-readable comparison from saved runs."""
from __future__ import annotations

import csv
import json
import platform
from pathlib import Path

import numpy as np
import scipy

from run_experiment import HERE, JFM, cases, clean_json
from prototype import temperature_consistency
from jfm_prefit.current_models import evaluate_current


def short(model):
    return {"SD-0": "2p", "SD-Rs": "3p-Rs", "SD-Rsh": "3p-Rsh", "SD-RsRsh": "4p",
            "SD-0-I_ph": "3p-ph", "SD-Rs-I_ph": "4p-Rs-ph", "SD-Rsh-I_ph": "4p-Rsh-ph",
            "SD-RsRsh-I_ph": "5p-ph", "SD-RsRsh-alpha-Rsh2": "6p",
            "SD-RsRsh-alpha-Rsh2-I_ph": "7p"}.get(model, model)


def hit(row, truth):
    return bool(row and row.get("selected") and row["selected"]["model_id"] in truth)


def number(x):
    return "—" if x is None else f"{x:.3g}"


def cell(row):
    s = row and row.get("selected")
    if not s:
        return "brak"
    return f"{short(s['model_id'])} [{s['range_V'][0]:.3f}, {s['range_V'][1]:.3f}]; {number(s['reduced_chi2'])}"


def diag(row):
    s = row and row.get("selected")
    if not s:
        return "—"
    d = s["log_diagnostics"]
    return f"{number(d.get('runs_p'))}/{number(d.get('lb_p'))}/{number(d.get('dw'))}"


def miss_reason(row, truth, method):
    if hit(row, truth):
        return "model matches label (range/adequacy assessed separately)"
    error = row.get("error")
    if error and error["type"] != "NoAdequateIdentifiableFit":
        return error["type"] + ": " + error["message"]
    candidates = [c for c in row.get("tested_candidates", []) if c["model_id"] in truth]
    if not candidates:
        return "GT model not visited by branch/child ladder"
    if method == "prototype":
        adequate = [c for c in candidates if c["log_diagnostics"]["structure_free"]]
        if not adequate:
            return "all tested GT intervals fail runs/Ljung-Box log-residual tests"
        if not any(c["identifiable"] for c in adequate):
            return "adequate GT intervals rejected by Jacobian/extra-parameter uncertainty"
        return "GT loses same-range promotion or width/order Pareto policy"
    valid = [c for c in candidates if c["is_valid"]]
    if not valid:
        failures = set()
        for c in candidates:
            if c.get("warnings"):
                failures.update(c["warnings"])
            if c["residual_problem"] != "none":
                failures.add("localized residual profile: " + c["residual_problem"])
            p = {k: v["value"] for k, v in c["parameters"].items()}
            if "A" in p and not .5 <= p["A"] <= 5:
                failures.add("ideality factor outside [0.5,5]")
            elif not failures:
                failures.add("long same-sign residual run (>20% interval)")
        return "GT candidate invalid: " + ", ".join(sorted(failures))
    selected = row.get("selected")
    if selected:
        for c in valid:
            for name, p in selected["parameters"].items():
                if name == "I0" or name not in c["parameters"]:
                    continue
                a, b = p["value"], c["parameters"][name]["value"]
                if a and b and max(abs(a/b), abs(b/a)) > 1000:
                    return f"valid GT candidate blocked by shared-parameter ratio >1000 ({name})"
    return "valid GT loses range comparability, promotion or lower-order ranking"


def main():
    inputs = {c["id"]: c for c in cases()}
    loaded = {method: {p.stem: json.loads(p.read_text(encoding="utf-8"))
                      for p in (HERE / "results" / method).glob("*.json")}
              for method in ["baseline", "prototype"]}
    base, proto = loaded["baseline"], loaded["prototype"]
    hzbs = [k for k, c in inputs.items() if c["group"] == "HZB"]
    syns = [k for k, c in inputs.items() if c["group"] == "synthetic"]
    missing = [(m, k) for m in loaded for k in inputs if k not in loaded[m]]
    if missing:
        raise RuntimeError(f"Incomplete primary experiment: {missing}")
    errors = [(m, k, row["error"]) for m, rows in loaded.items() for k, row in rows.items()
              if row.get("error") and row["error"]["type"] not in ["NoAdequateIdentifiableFit", "BenchmarkTimeout"]]
    timeouts = [(m, k) for m, rows in loaded.items() for k, row in rows.items()
                if (row.get("error") or {}).get("type") == "BenchmarkTimeout"]
    audit = temperature_consistency([proto[k] for k in hzbs])
    (HERE / "results/temperature_consistency.json").write_text(json.dumps(clean_json(audit), indent=2))
    records, pareto = [], []
    for method, rows in loaded.items():
        for key, row in rows.items():
            original = inputs.get(key) or next((c for k, c in inputs.items() if key.startswith(k+"-")), None)
            if original is None:
                continue
            s = row.get("selected") or {}
            d = s.get("log_diagnostics", {})
            relative_errors = {}
            if s.get("model_id") in original["truth_models"] and "truth_parameters" in original:
                for name, truth in original["truth_parameters"].items():
                    value = s["parameters"].get(name)
                    if isinstance(value, dict):
                        value = value["value"]
                    if value is not None and truth != 0:
                        relative_errors[name] = (value-truth)/abs(truth)
            records.append(dict(case_id=key, group=original["group"], method=method,
                                temperature_K=original["temperature_K"], model_id=s.get("model_id"),
                                truth_models="|".join(original["truth_models"]), hit=hit(row, original["truth_models"]),
                                voltage_min_V=(s.get("range_V") or [None, None])[0],
                                voltage_max_V=(s.get("range_V") or [None, None])[1], reduced_chi2=s.get("reduced_chi2"),
                                runs_p=d.get("runs_p"), ljung_box_p=d.get("lb_p"), durbin_watson=d.get("dw"),
                                sigma_data_log=d.get("sigma_data_log"), condition=s.get("condition"),
                                max_correlation=s.get("max_correlation"), elapsed_s=row["elapsed_s"],
                                parameter_relative_errors_json=json.dumps(relative_errors, allow_nan=False),
                                explanation=miss_reason(row, original["truth_models"], method),
                                error=(row.get("error") or {}).get("type")))
            for c in row.get("pareto_front", []):
                pareto.append(dict(case_id=key, model_id=c["model_id"], parameter_count=c["parameter_count"],
                                   voltage_min_V=c["range_V"][0], voltage_max_V=c["range_V"][1], width_V=c["width_V"],
                                   condition=c["condition"], max_correlation=c["max_correlation"]))
    for name, data in [("comparison.csv", records), ("pareto.csv", pareto)]:
        with (HERE / name).open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=list(data[0]) if data else ["case_id"])
            writer.writeheader()
            writer.writerows(data)
    counts = lambda rows, keys: sum(hit(rows.get(k), inputs[k]["truth_models"]) for k in keys)
    lines = ["# auto1: JFM auto-prefit — wynik eksperymentu", "",
             f"Baseline → prototype: **HZB {counts(base,hzbs)}/16 → {counts(proto,hzbs)}/16**, "
             f"syntetyki canonical **{counts(base,syns)}/{len(syns)} → {counts(proto,syns)}/{len(syns)}** trafień modelu.",
             ("**Wniosek: prototype nie poprawia trafności HZB; nie wdrażać obecnych progów.**" if counts(proto,hzbs) <= counts(base,hzbs)
              else "**Prototype poprawia trafność modelu HZB; wymaga jeszcze kalibracji i parity checks przed wdrożeniem.**"),
             "Trafienie oznacza wyłącznie zgodność modelu z etykietą; nie potwierdza poprawnego zakresu ani identifiability.", "",
             "Generating model syntetyku nie musi być najniższym modelem rozpoznawalnym po dodaniu szumu lub obcięciu zakresu. "
             "Liczba trafień jest porównaniem etykiet, a nie samodzielną miarą poprawności statystycznej.", "",
             "**Zakres zmian źródeł:** tylko nowy folder eksperymentu. JFM i `.git` bez zapisów; uruchomienia z `-B`. "
             "Baseline wywołuje bez zmian `cpp_adapter.auto_prefit_characteristic(..., options={})`, tak jak "
             "`JFMPythonPrefitBridge.cpp::runAutoWithPython`. Nie uruchamia późniejszego C++ Simplex/GPU ani GUI.", "",
             "HZB: wszystkie 16 źródłowych `.dat`, kolumna 1 (druga). Import adapter używa jej też jako fallback "
             "`current_density`, dlatego bridge przekazuje `A/cm2`; bez przeskalowania wartości. "
             "Zapisany projekt ma 6p do T306 i 4p w T321/T330. To główna interpretacja etykiet właściciela; "
             "6p/7p liczą się jako trafienie poniżej przejścia. Wariant „trzy najwyższe są 4p” zmienia wyłącznie T306.",
             f"Wariant top-3: baseline {sum(hit(base[k], inputs[k]['truth_top3_models']) for k in hzbs)}/16, "
             f"prototype {sum(hit(proto[k], inputs[k]['truth_top3_models']) for k in hzbs)}/16. "
             "Etykiety i zapisane parametry nie są wejściem do prototype.", "",
             "YAML `Prototypes/JFM/install/app/config/jfm_user_settings.yaml` nie ma sekcji `auto_prefit`. "
             "Python defaults i C++ defaults okna: fraction=0.05, min=5, max=21. "
             "Bridge w tym snapshot przekazuje pusty dict, więc nawet zapisanie innych wartości YAML nie sterowałoby tym wywołaniem.", "",
             "## HZB: baseline vs prototype", "",
             "W komórce: model, zakres [V], reduced χ² przy istniejącej konwencji σ=max(10⁻¹², 1%·|I|). "
             "To wskaźnik porównawczy, nie χ² względem skalibrowanego szumu aparatury. "
             "Diagnostyka log-reszt: runs p / Ljung–Box p / Durbin–Watson. „brak” = brak propozycji; status w CSV.", "",
             "2p=SD-0; 3p-Rs/Rsh dodaje dany resistor; 4p=SD-RsRsh; 6p dodaje alpha/Rsh2; 7p dodaje I_ph. "
             "`-ph` oznacza model z I_ph; pełne model IDs są w CSV.", "",
             "| T [K] | GT | Baseline: model [V]; χ²ν | Prototype: model [V]; χ²ν | B/P hit | B: pR/pLB/DW | P: pR/pLB/DW |",
             "|---:|---|---|---|---|---|---|"]
    for k in hzbs:
        c = inputs[k]
        gt_range = c["owner_prefit"]["fit_range"]
        gt = ("4p" if c["temperature_K"] >= 310 else "6p/7p") + f" [{gt_range['lower_voltage']:.2f}, {gt_range['upper_voltage']:.2f}]"
        lines.append(f"| {c['temperature_K']} | {gt} | {cell(base[k])} | {cell(proto[k])} | "
                     f"{'✓' if hit(base[k],c['truth_models']) else '×'}/{'✓' if hit(proto[k],c['truth_models']) else '×'} | {diag(base[k])} | {diag(proto[k])} |")
    mean_width = {m: sum((r[k]["selected"]["range_V"][1]-r[k]["selected"]["range_V"][0])
                         if r[k].get("selected") else 0 for k in hzbs)/16 for m, r in loaded.items()}
    lines += ["", f"Średnia szerokość propozycji (brak=0): **{mean_width['baseline']:.3f} V → {mean_width['prototype']:.3f} V**. "
              "Jedyne trafienie modelu prototype, T237, obejmuje 0.01–0.60 V zamiast referencyjnego 0.10–1.14 V; "
              "nie jest sukcesem szerokości zakresu.", "",
              "Przyczyny każdego miss: kolumna `explanation` w [comparison.csv](comparison.csv); pełne candidate traces w `results/`. W HZB:", "",
              "- **Baseline T181/T191:** po zaakceptowaniu wycinka 4p ladder kończy się bez przetestowania 6p "
              "(brak edge-driven child). Są to odpowiednio tylko 0.59 V i 0.14 V zakresu."]
    groups = {"struktura log-reszt GT": [], "identifiability GT": [], "promotion/Pareto": []}
    outside, active = [], []
    for k in hzbs:
        c = inputs[k]
        if not hit(proto[k], c["truth_models"]):
            s = proto[k].get("selected")
            reference = c["owner_prefit"]["fit_range"]
            if s and (s["range_V"][0] > reference["upper_voltage"] or s["range_V"][1] < reference["lower_voltage"]):
                outside.append(c["temperature_K"])
            if s and min(abs(s["parameters"]["A"]-.5), abs(s["parameters"]["A"]-5)) < 1e-6:
                active.append(c["temperature_K"])
            candidates = proto[k].get("tested_candidates", [])
            adequate = [a for a in candidates if a["model_id"] in c["truth_models"] and a["log_diagnostics"]["structure_free"]]
            eligible = [a for a in adequate if a["identifiable"]]
            reason = "struktura log-reszt GT" if not adequate else "identifiability GT" if not eligible else "promotion/Pareto"
            groups[reason].append(c["temperature_K"])
    for reason, temperatures in groups.items():
        if temperatures:
            lines.append(f"- **Prototype — {reason}:** " + ", ".join(f"T{t}" for t in temperatures) + ". "
                         + ("Żaden sprawdzony zakres GT nie przechodzi obu testów reszt." if reason == "struktura log-reszt GT" else
                            "GT przechodzi test reszt, ale nie Jacobian/extra-parameter uncertainty gate." if reason == "identifiability GT" else
                            "GT przegrywa promotion lub ranking zakresów."))
    lines += [f"- **Fałszywe alternatywy:** zakres poza referencyjnym forward region w {', '.join(f'T{t}' for t in outside) or 'brak'}; "
              f"aktywny bound A w {', '.join(f'T{t}' for t in active) or 'brak'}. Prototype nie kontroluje kotwicy informacyjnej ani active bounds; "
              "sama lokalna covariance dodatkowych parametrów nie zabezpiecza przed tym problemem."]
    lines += ["", "Wszystkie 16 wybranych baseline odrzuca Ljung–Box na log-resztach przy α=0.01, "
              "także 14 zgodnych z GT. To przesłanka do sprawdzenia korelacji/kwantyzacji szumu i model parity, "
              "nie dowód, że modele właściciela są błędne. Przed hard gate potrzebna jest covariance/noise calibration "
              "z powtórzeń pomiaru lub niezależnej charakterystyki aparatury; nie należy dopasowywać jej do GT."]
    lines += ["", "## Syntetyki i robustness", "",
              "Z `example-data/syntetic-data/.../canonical`: wszystkie istniejące `truth.json` (10 rodzin), "
              "każda clean, noise1%, noise5%, seed=42: 30 charakterystyk, bez downsampling. "
              "Pełne indywidualne zakresy, χ²ν, diagnostyka obu metod i relative errors znanych parametrów "
              "dla trafionego modelu: [comparison.csv](comparison.csv).", "",
              "| Model GT | clean B/P | noise 1% B/P | noise 5% B/P |",
              "|---|---|---|---|"]
    models = sorted({inputs[k]["truth_models"][0] for k in syns})
    for model in models:
        cells = []
        for variant in ["clean", "noise1", "noise5"]:
            k = next(k for k in syns if inputs[k]["truth_models"] == [model] and k.endswith(variant))
            cells.append(f"{short((base[k].get('selected') or {}).get('model_id','brak'))} / "
                         f"{short((proto[k].get('selected') or {}).get('model_id','brak'))}")
        lines.append(f"| {model} | " + " | ".join(cells) + " |")
    lines += ["", "**Istotny confound:** generator używa pełnego implicit I(V), `expm1` i signed nonlinear shunt; "
              "Python prefit używa `exp`, oblicza diode-only series voltage, a dopiero potem dodaje shunt, "
              "oraz `U**alpha` bez signed power. Ten sam model_id nie gwarantuje tych samych równań. "
              "Prototype zachowuje evaluator JFM, aby nie przypisywać zmiany fizyki algorytmowi selekcji. "
              "Clean nie musi zatem mieć pełnego poprawnego zakresu ani χ²≈0. "
              "Maska I≤0/V≤0 dodatkowo usuwa informację o I_ph i reverse bias.", "",
              ""]
    lines.append("Dokładny powód każdego miss jest w kolumnie `explanation` pliku `comparison.csv`; "
                 "odróżnia timeout, niewejście w model GT, odrzucenie reszt, identifiability i promotion/ranking.")
    robust_ids = sorted((set(base) | set(proto))-set(inputs))
    lines += ["", "Dodatkowe perturbacje: seed=20261118; noise3% (floor 10⁻¹²), losowo brak 20% punktów, "
              "co 17. punkt I=0 i co 29. od indeksu 7 I<0. Baseline otrzymuje te same surowe perturbacje; "
              "prototype jawnie maskuje I≤0 oraz V≤0 przed log-fit.", "",
              "Przypadki: T181, T330, canonical noise1% 4p i 6p; cztery charakterystyki × trzy perturbacje × dwie metody. "
              "Noise3% oznacza szum dodatkowy względem wyjściowej charakterystyki.", "",
              "| Perturbacja | N obu metod | B/P trafienia | B/P brak propozycji |",
              "|---|---:|---|---|"]
    for mode in ["noise3", "missing20", "nonpositive"]:
        keys = [k for k in robust_ids if k.endswith("-"+mode) and k in base and k in proto]
        truth_for = lambda k: next(c["truth_models"] for name, c in inputs.items() if k.startswith(name+"-"))
        lines.append(f"| {mode} | {len(keys)} | {sum(hit(base[k],truth_for(k)) for k in keys)}/"
                     f"{sum(hit(proto[k],truth_for(k)) for k in keys)} | {sum(not base[k].get('selected') for k in keys)}/"
                     f"{sum(not proto[k].get('selected') for k in keys)} |")
    lines += ["", "Prototype poprawia wynik po dodaniu iid noise3% (4/4). Ten paradoks nie potwierdza lepszego modelu; "
              "pokazuje wrażliwość gate na strukturę szumu i potrzebę niezależnej noise calibration. Próba robustness to tylko cztery przypadki."]
    lines += ["", "## Algorytm prototype (7 kroków)", "",
              "- `prepare_sample`: finite, sort, duplicate averaging; jawne maskowanie I≤0/V≤0. Minimum 35 punktów.",
              "- Registry wszystkich 10 modeli: obie gałęzie, 2p → obie 3p → 4p → 6p → 7p (oraz prostsze I_ph). "
              "Starty z `run_prefit(refinement_passes=0)` i bounded multistart `least_squares` na log(I); bez wiedzy o T/GT.",
              "Gdy najniższy poprawny model obejmuje cały dodatni span, dalsze wyższe rzędy są zdominowane i wyszukiwanie kończy się.",
              "- Runs test oraz Ljung–Box do 10 lagów na log-resztach: oba p≥0.01; DW i ACF do audytu. "
              "Szum log(I) z MAD drugich różnic /√6; raportowany noise χ², bez traktowania struktury jako nowej estymaty szumu.",
              "- Identyfikowalność z Jacobian: column-scaled condition<10⁶, czułość kolumn>10⁻⁶. "
              "Marginalny stderr dodatkowych parametrów <0.5 w log-scale lub <50% dla alpha/I_ph; "
              "corr oraz wspólne I0/A pozostają diagnostyką. Poprawna rodzina może wymagać abstencji.",
              "- Zakres: pełny, następnie szerokości 90…5% liczby punktów, także przy brzegach z `detect_fit_range`; min max(30,5k). "
              "Dwustronna ekspansja krokiem 5% i 1 punkt, stop po nieprzejściu testów. "
              "Maksymalizowana szerokość w V w sprawdzonych oknach, nie liczba punktów. Bez dowodu globalnego maksimum.",
              "- Dodatkowe parametry wymagają same-range F-test p<0.01. Jest przybliżony: nonlinear nesting i granice "
              "parametrów wymagają parametric bootstrap przed integracją. Pareto front (k, width_V); "
              "najniższy rząd w granicy 2% pełnego dodatniego span od najszerszego poprawnego okna.",
              "- `temperature_consistency`: porównanie log-parametrów A/Rs/Rsh/alpha z sąsiadami, "
              "propozycja tie-break tylko dla tego samego rzędu i podobnej szerokości; bez wymuszania gładkości/przejścia. "
              "Niezależne propozycje pozostają w głównej tabeli; audit w `results/temperature_consistency.json`.", "",
              f"Wykryte przedziały przejścia 6p/7p→4p [K]: **{audit['transition_brackets_K'] or 'brak wiarygodnego przedziału'}**. "
              "Zapisany projekt wskazuje 306–321 K; opis top-3 dopuszcza także 296–306 K. "
              "Jeśli algorytm nie znajduje obu sąsiednich poprawnych modeli, nie imputuje transition temperature.", "",
              "## Pareto front pokazany do decyzji", "",
              "Wszystkie fronty z zakresami i condition: [pareto.csv](pareto.csv). HZB poniżej (rząd: szerokość [V]):", "",
              "| T [K] | Niezdominowane propozycje |", "|---:|---|"]
    for k in hzbs:
        front = proto[k].get("pareto_front", [])
        lines.append(f"| {inputs[k]['temperature_K']} | " + ("; ".join(f"{short(c['model_id'])}: {c['width_V']:.3f}" for c in front) or "brak") + " |")
    lines += ["", "## Co zmienić w JFM po akceptacji", "",
              "1. Najpierw uzgodnić evaluator: `current_models.py` vs generator i C++ model. Dodać parity checks "
              "na tych samych parametrach (reverse bias, I_ph, shunt/series). Bez tego metryka trafień syntetycznych miesza dwa problemy.",
              "2. `residual_diagnostics.py`: log-reszty, runs/ACF/Ljung–Box, jawna noise estimate/maska; "
              "`types.py`: typed diagnostics i status `NoAdequateIdentifiableFit`.",
              "3. `adaptive_range.py::{fit_and_diagnose,locally_expand_range,optimize_range_for_model}`: "
              "zachować Jacobian, bounded starts, kontrolować active bounds i czułość wspólnych I0/A; "
              "zakotwiczyć zakres w informacyjnym diode/exponential region, aby wykluczyć osobne plateau patches. "
              "Wyszukiwanie obu brzegów i width_V zamiast samego point count. "
              "`model_selection.py`: porównania wyłącznie na wspólnym zakresie; bootstrap-calibrated promotion, "
              "bez AICc porównywanego między różnymi observations; jawny Pareto front. Registry pozostaje źródłem hierarchii.",
              "4. `prefit.py::run_auto_prefit`, `cpp_adapter.py::auto_prefit_characteristic`: wyprowadzić front i typed errors; "
              "series-level neighbour tie-break w istniejącym Core command→job, bez nowego serwera/warstwy AI. "
              "`JFMPythonPrefitBridge.cpp::runAutoWithPython` ma przekazywać residual settings ze store; "
              "`JFMUserSettings.cpp/.hpp` + YAML dopiero po kalibracji progów. Python API przez istniejące nanobind/embedded package "
              "i tę samą ścieżkę Core command→job co GUI; ten folder jest samodzielnym eksperymentem, nie nową operacją produktu.", "",
              "**Ograniczenia:** p-values są exploratory po przeszukiwaniu wielu okien (selection bias), próg corr/condition "
              "i reguła 2% nie są skalibrowane. Jacobian daje lokalną identifiability, nie globalną. "
              "Second differences przy brakujących/nieregularnych punktach obejmują krzywiznę sygnału. "
              "Nie użyto temperature priors do zmiany wyników i nie zrobiono held-out benchmark ani bootstrap. "
              "Nie rekomenduję bezpośredniego wdrożenia tych progów bez tych kontroli.", "",
              "## Uruchomienie i sprawdzenia", "",
              f"Python {platform.python_version()}, NumPy {np.__version__}, SciPy {scipy.__version__}. "
              "Źródła JFM kontrolowane SHA256 w `results/source_hashes.json`; runner odmawia mieszania zmienionych źródeł.", "",
              "Jednakowy limit 180 s/przypadek; `BenchmarkTimeout` oznacza próbę bez zakończonego fitu, "
              "nie statystyczne odrzucenie. W tabeli oznaczony jako brak, a pełny status jest w CSV/JSON. "
              "Pierwsze 25 baseline zapisano bez limitu (każdy <180 s); następny wolny przypadek przerwano po >5 min "
              "i uruchomiono ponownie z limitem. Wynik przerwanej próby nie jest użyty.", "",
              "Z katalogu `SST-Experiments` (każde polecenie obliczeniowe przez globalny lock):", "",
              "```powershell",
              "bash D:/SJCM/01_SemiconductorStudio/tools/agents/build-lock.sh .venv/Scripts/python.exe -B jfm-autoprefit/validate.py",
              "bash D:/SJCM/01_SemiconductorStudio/tools/agents/build-lock.sh .venv/Scripts/python.exe -B jfm-autoprefit/run_experiment.py --method baseline --resume",
              "bash D:/SJCM/01_SemiconductorStudio/tools/agents/build-lock.sh .venv/Scripts/python.exe -B jfm-autoprefit/run_experiment.py --method prototype --resume",
              "bash D:/SJCM/01_SemiconductorStudio/tools/agents/build-lock.sh .venv/Scripts/python.exe -B jfm-autoprefit/run_robustness.py",
              ".venv/Scripts/python.exe -B jfm-autoprefit/summarize.py", "```", "",
              "Build eksperymentu: bytecode wszystkich lokalnych skryptów do "
              "`SST-Experiments/build/jfm-autoprefit`; cały zestaw eksperymentu to `selfcheck.py`. "
              "Self-check uruchamiany z cwd tego build directory. "
              "Nie przebudowano C++ ani całego SST: brak zmian w ich kodzie. "
              "Status wykonania build/self-check zapisany w `validation.log`.", "",
              f"Kontrolowane timeouty: {timeouts or 'brak'}. Błędy wykonania: {errors or 'brak'}. "
              f"Łączny czas obliczeń zapisanych przypadków: baseline {sum(r['elapsed_s'] for r in base.values()):.1f} s, "
              f"prototype {sum(r['elapsed_s'] for r in proto.values()):.1f} s (bez oczekiwania na lock).", ""]
    (HERE / "REPORT.md").write_text("\n".join(lines), encoding="utf-8")
    print("REPORT.md written; comparison.csv and pareto.csv updated.")


if __name__ == "__main__":
    main()
