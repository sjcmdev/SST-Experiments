"""closure1 adapter: identical candidate for point fit and bootstrap, full fallback."""
import sys
from pathlib import Path
import importlib.util
import numpy as np

HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('lmopt_experiment',HERE/'campaign.py')
experiment=importlib.util.module_from_spec(spec);spec.loader.exec_module(experiment)
sys.path.insert(0,str(HERE/'../closure'))
import closure_gate as gate

def initialize():
    gate.LIB=experiment.library()

class Policy:
    def __init__(self,method):self.method=method
    def fit(self,case,y,sigma,prefit,seed,perturb,method,threads,limit):
        initialize()
        return gate.fit(case,y,sigma,prefit,seed,perturb,self.method,threads,limit)
    def bootstrap(self,case,ideal,sigma,prefit,seed,N,threads,limit):
        initialize()
        y=ideal+gate.normal(N,len(ideal),seed)*sigma
        return self.fit(case,y,sigma,prefit,seed,5,self.method,threads,limit)

# The canonical closure_gate CLI can load this file as the guarded adapter.
fit=Policy(1).fit
bootstrap=Policy(1).bootstrap
