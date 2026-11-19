import json
import sys
from pathlib import Path

summary = json.loads(Path(sys.argv[1]).read_text())
runs = [r for r in summary['runs'] if r['method'] == 'LM']
assert runs, 'no LM checks'
for r in runs:
    print(r['case'], r['samples'], r['cpu_parity_failures'], r['cpu_max_relative_parameter_error'])
assert all(r['cpu_parity_checked'] == r['samples'] for r in runs), 'incomplete CPU comparison'
assert all(r['cpu_parity_failures'] == 0 for r in runs), 'CPU/GPU parameter gate 1e-10 failed'
