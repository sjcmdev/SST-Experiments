"""Reproduce every predeclared chi-contract failure of the stationarity finalist."""
import json
import numpy as np
import campaign as c

def main():
    lookup={x['id']:x for x in c.grid()+c.fixtures()+json.loads((c.RUN/'matched-cases.json').read_text())};rows=[]
    for path in (c.RUN/'gate').glob('*.npz'):
        arrays=np.load(path);ref=arrays['LM425'];candidate=arrays['stationarity'];bad=np.flatnonzero(candidate['chi']>ref['chi']*(1+1e-8))
        if not len(bad):continue
        name,pct=path.stem.rsplit('_noise',1);case=lookup[name];y,s=c.noise(case,20000,float(pct),93124);starts=c.starts(case,20000,713)
        for id in bad:
            record=dict(case=name,noise=float(pct),sample=int(id),baseline=dict(chi=float(ref['chi'][id]),status=int(ref['status'][id]),iterations=int(ref['iterations'][id])),stationarity=dict(chi=float(candidate['chi'][id]),status=int(candidate['status'][id]),iterations=int(candidate['iterations'][id]),native_gradient=float(candidate['gradient'][id])))
            record['stationarity'].update(c.diagnostic(case,candidate['p'][id],s,y[id]))
            b,_=c.fit(case,y[id],s,starts[id],0);a,_=c.fit(case,y[id],s,starts[id],12)
            assert b['chi'][0]==ref['chi'][id] and a['chi'][0]==candidate['chi'][id], 'revision changed finalist result'
            polish,ms=c.fit(case,y[id],s,candidate['p'][id],0)
            record['continuation425']=dict(chi=float(polish['chi'][0]),status=int(polish['status'][0]),iterations=int(polish['iterations'][0]),wall_ms=ms)
            alternatives=[]
            for method in (1,2,3,4,5,6,7,8,9,10,11,13,14):
                if method==13 and case['objective']!='signed_sigma':continue
                x,wall=c.fit(case,y[id],s,starts[id],method)
                alternatives.append(dict(method=c.METHODS[method],chi=float(x['chi'][0]),status=int(x['status'][0]),iterations=int(x['iterations'][0]),wall_ms=wall))
            record['alternatives']=alternatives;rows.append(record)
        np.savez_compressed(c.RUN/f'rare-{path.stem}.npz',samples=bad,y=y[bad],sigma=s,initial=starts[bad],reference=ref[bad],stationarity=candidate[bad])
    c.dump(c.RUN/'stationarity-chi-counterexamples.json',rows)
    print('Reproduced',len(rows),'chi-contract counterexamples')
if __name__=='__main__':main()
