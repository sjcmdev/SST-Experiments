"""Turn the raw gpu0b measurements into a compact Polish report."""
import csv,json,hashlib
from pathlib import Path
root=Path(__file__).resolve().parent
lines=(root/'results-gpu0b.csv').read_text().splitlines()
header=next(s for s in lines if s.startswith('ROW,case,')).split(',')[1:]
rows=[dict(zip(header,s.split(',')[1:])) for s in lines if s.startswith('ROW,') and not s.startswith('ROW,case,')]
assert len(rows)==36, f'Incomplete timings: {len(rows)}'
stats=[s.split(',')[1:] for s in lines if s.startswith('STAT,')]
with (root/'distributions-gpu0b.csv').open('w',newline='') as f:
 w=csv.writer(f);w.writerow(['case','variant','samples','parameter','unit','mean','population_std'])
 for case,variant,n,index,mean,std in stats:
  name,unit=[('I0','A'),('A','1'),('Rs','ohm'),('Rsh','ohm'),('alpha','1'),('Rsh2','V^alpha/A'),('I_ph','A')][int(index)]
  w.writerow([case,variant,n,name,unit,mean,std])
resolved={p.name.split('.json')[0]:json.loads(p.read_text()) for p in (root/'cases').glob('*.resolved.json')}
summary=json.loads((root/'oracle/cases/gpu0b/summary.json').read_text())
text=['# gpu0b — rzeczywiste wejścia JFM','',
'RTX 4060, CUDA 12.6, Release. Build: `GPU-fit-bench/build` i `GPU-fit-bench/oracle/build`. Wszystkie buildy, testy i uruchomienia GPU pod globalnym build-lock. JFM bez zmian; bez poleceń git.','',
'Wejścia przechwycone z rzeczywistego `RunJFMMonteCarlo` (łącznie z kalibracją), nie odtworzone ręcznie. `BuildFitData` wybiera zakres prefit; idealna krzywa pochodzi z fit, amplituda szumu = ideal×noise/100, sigma = max(abs(amplituda),1e−30). Free start = prefit, fixed = fit; bounds przez `ParameterSettingIncludingValue`. Pełne requesty i pochodzenie: `cases/*.resolved.json`.','',
'Mediana 3 powtórzeń po warm-up: upload + noise kernel + NM + synchronizacja + download parametrów; bez alokacji, budowy idealnej krzywej i kalibracji. G0: oryginalny kernel, 1 aktywny lane/block; A: 128 fitów/block, fit/thread; B double: warp/fit, równoległe sumowanie objective. Wszystkie używają oryginalnego `evaluateJFMCurrent_d`. Float pominięty. GPU współdzielone (WDDM), pomiar bez izolacji sprzętu.','']
for case in sorted(resolved):
 j=resolved[case];q=j['request'];cs=[r for r in rows if r['case']==case]
 text += [f'## {case} — {j["prefit"]["model"]}', '',f'{len(q["voltages_V"])} punktów, {min(q["voltages_V"]):.6g}…{max(q["voltages_V"]):.6g} V; T={q["T_K"]} K, {q["n_free"]} free/{q["n_total"]} total, max_iter={q["max_iter"]}, noise={j["settings"]["mc_noise_percent"]}%, perturbacja={j["settings"]["mc_start_perturbation_percent"]}%, seed={j["settings"]["mc_seed"]}, tolerance={q["reduced_chi2_tol"]}. Prefit: {j["provenance"].get("prefit_source","request")}.','', '| samples | G0 [ms] | A [ms] | B [ms] | G0/A | converged G0/A/B | mean iterations G0/A/B |', '|---:|---:|---:|---:|---:|---|---|']
 for n in (1000,5000,20000):
  rs=[next(r for r in cs if r['samples']==str(n) and r['variant']==v) for v in ('G0','A','B')]
  ts=[float(r['wall_ms']) for r in rs]
  text.append(f'| {n} | {ts[0]:.3f} | {ts[1]:.3f} | {ts[2]:.3f} | {ts[0]/ts[1]:.2f}× | '+ '/'.join(f'{float(r["converged_fraction"]):.1%}' for r in rs)+' | '+ '/'.join(f'{float(r["mean_iterations"]):.2f}' for r in rs)+' |')
 a=[r for r in cs if r['variant']=='A'];b=[r for r in cs if r['variant']=='B']
 assert all(float(r['max_relative_param_diff'])<=1e-12 and float(r['max_relative_current_diff'])==0 and int(r['iteration_mismatches'])==0 and int(r['status_mismatches'])==0 for r in a)
 bitwise=all(int(r['bitwise_param_equal'])==int(r['samples']) for r in a)
 text += ['',f'A vs G0: parametry {"bitwise identical" if bitwise else "≤1e−12 rel"}, prądy identyczne, iteracje/status identyczne. B vs G0: max param diff={max(float(r["max_relative_param_diff"]) for r in b):.3g} rel; current diff={max(float(r["max_relative_current_diff"]) for r in b):.3g} rel.','']
 parity_b=all(float(r['max_relative_param_diff'])<=1e-12 and float(r['max_relative_current_diff'])==0 and int(r['iteration_mismatches'])==0 and int(r['status_mismatches'])==0 for r in b)
 text += ['B parity: **'+('PASS' if parity_b else 'FAIL')+'** względem G0 dla tego przypadku.', '']
 if j['prefit'].get('warnings'):text += ['Ostrzeżenia prefit JFM: '+', '.join(j['prefit']['warnings'])+'.', '']
 if 'computed_fit' in j:text += [f'Brak zapisanego 7p: wykonano JFM `prefit_characteristic` (light, oryginalny ręczny zakres) i `RunJFMSimplexFit`: {j["computed_fit"]["iterations"]} iter., converged={j["computed_fit"]["converged"]}. Szczegóły/ostrzeżenia w resolved JSON.','']
text += ['## Correctness','', 'CTest benchmark: **1/1 PASS** (kontrola na 100 próbkach/przypadek; dodatkowo 16 próbek vs oryginalny GPU MC). CTest oracle: **1/2 PASS**, double gate FAIL. Oba zestawy uruchomiono w tym jobie.', '',f'gpuref uruchomiony na bieżących źródłach i dodatkowo na funkcji prądu benchmarku: **{summary["status"]}**, {summary["cases"]} punktów, {summary["failures"]} naruszeń path/case (CPU, GPU, benchmark). To nie jest zaliczona bramka dokładności; błędy baseline nie są whitelistowane. Szczegóły: `oracle/cases/gpu0b/summary.json`, `oracle-gpu0b.log`. A/G0 parity i zgodność requestu z oryginalnym GPU MC: `tests-gpu0b.log`; pełne wyniki: `results-gpu0b.csv`.','',
'Rozkłady dla każdego wariantu, każdego N i każdego free parameter: **[distributions-gpu0b.csv](distributions-gpu0b.csv)** (mean i population std; nazwy parametrów i jednostki w CSV). A ma identyczne rozkłady jak G0.','',
'`converged` w JFM MC oznacza skończoną końcową statystykę na idealnej krzywej, a nie osiągnięcie minimum. Ujemna tolerance wyłącza early stop po χ². Dlatego 100% converged przy max_iter nie dowodzi zbieżności optymalizatora.','',
'## JFM robustness — bez poprawki produktu','',
'Rzeczywisty engine uruchomiony na CPU i CUDA z błędnym zakresem [0,0) oraz z wymuszonym zakresem zawierającym ujemne napięcia: `cases/*.robustness.json`. `BuildFitData` po cichu bierze całą krzywą. Objective zwraca ∞ dla I_meas≤0 lub I_model≤0/NaN. MC może zakończyć się statusem `completed` i 0/N accepted, bez ostrzeżenia o domenie/range. Dla nonlinear ujemne napięcie wewnętrzne i niecałkowite alpha daje też NaN.','',
'UI pokazuje „MC: completed, 0/N converged”; scatter: „Too few converged samples”. Nie wyjaśnia przyczyny. Odczyt kodu: `JFMImportDialogPanel.cpp:1295`, `JFMFitMonteCarloWidgets.cpp:258`; UI nie uruchamiano.','',
'Propozycja minimalna do decyzji właściciela: jawnie odrzucać niepoprawny prefit range zamiast fallbacku; przed fit/MC sprawdzać finite oraz dodatniość pomiarów i idealnej krzywej i pokazać warning z liczbą/zakresem błędnych punktów. Ewentualne maskowanie tylko jawnie, ze wspólną maską dla V/I/sigma i przeliczeniem dof; walidacja modelu nadal potrzebna dla NaN/Rs=0. 0 accepted powinno generować widoczne ostrzeżenie.','',
'Nie integrowano A/B, nie zmieniano JFM ani definicji objective. Ryzyko: baseline nie przechodzi globalnego oracle; czasy pokazują wykonanie obecnego algorytmu, nie kwalifikację poprawności fizycznej.']
nominal=json.loads((root/'workload-oracle-gpu0b.json').read_text())
insert=text.index('## Correctness')+2
text[insert:insert]=[f'Nominalne prądy rzeczywistych requestów vs gpuref (CPU ideal i wspólny evaluator GPU): **{nominal["status"]}**; maks. rel. błąd GPU = {max(x["gpu"]["max_relative"] for x in nominal["cases"].values()):.3g}. Ta kontrola dotyczy nominalnych krzywych; globalny gate obejmuje także trudne granice domeny.', '']
insert=next(i for i,t in enumerate(text) if t.startswith('## JFM robustness'))+2
robust=['Błędny zakres [0,0): CPU i CUDA biorą wszystkie punkty, status `completed`, zero warnings:', '', '| case | points | I≤0 / NaN ideal | accepted CUDA/CPU | mean iterations CUDA/CPU |', '|---|---:|---|---|---|']
for case in sorted(resolved):
 d=json.loads((root/'cases'/(case+'.json.robustness.json')).read_text())
 gpu,cpu=d[:2]
 robust.append(f'| {case} | {gpu["points"]} | {gpu["nonpositive_ideal"]} / {gpu["nonfinite_ideal"]} | {gpu["accepted"]}/4 / {cpu["accepted"]}/4 | {gpu["mean_iterations"]:.0f}/{cpu["mean_iterations"]:.0f} |')
text[insert:insert]=robust+['']
text += ['', 'MC generuje dane z idealnej krzywej fit. Niedodatni surowy pomiar sam nie wymusza 0% accepted w MC, jeśli idealna krzywa pozostaje dodatnia. Simplex używa pomiarów.']
(root/'REPORT-gpu0b.md').write_text('\n'.join(text)+'\n',encoding='utf-8')
paths=[root/'bench.cu',root/'generate.py',root/'case_bridge.cpp',root/'prepare_cases.py',root/'CMakeLists.txt',root/'case_bridge.hpp',root/'export_oracle.py',root/'check_workload.py',root/'summarize_gpu0b.py',root/'run-gpu0b.cmd']
(root/'sources-gpu0b.sha256').write_text(''.join(hashlib.sha256(p.read_bytes()).hexdigest()+' '+str(p.relative_to(root))+'\n' for p in paths))
print('Wrote REPORT-gpu0b.md and distributions-gpu0b.csv')
