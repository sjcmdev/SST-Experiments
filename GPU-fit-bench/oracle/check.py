"""Run under build-lock.sh. Exit 0=PASS, 1=numerical FAIL, 2=infrastructure error.

Future adapters may emit JSONL {id, current_A} for every input case and use
--variant FILE [--float-variant]; float metrics never change the double gate.
"""
import argparse
import hashlib
import itertools
import json
import math
from pathlib import Path
import random
import struct
import subprocess
import sys

from reference import MODELS, PARAMS, K, DomainError, derivatives, flags, implemented, physical, mp

HERE = Path(__file__).resolve().parent
REL = mp.mpf("1e-12")
ZERO = mp.mpf("1e-30")


def write_json(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")


def generate():
    rows = []
    seen = set()

    def add(model, group, p, voltages):
        for v in voltages:
            key = (model, *p, float(v))
            if key in seen:
                continue
            seen.add(key)
            rows.append(dict(id=f"m{model}-{len(rows):06d}", model=MODELS[model], group=group,
                             voltage_V=float(v), parameters=dict(zip(PARAMS,p))))

    rng = random.Random(20261118)
    baseline = [1e-9, 1.5, 15., 5e4, 2., 1e5, 1e-3, 300.]
    extremes = [[1e-15,1e-3],[.5,5.],[0.,1e4],[1.,1e9],[.1,10.],[1e-6,1e15],[0.,1e6],[100.,400.]]
    for model in range(10):
        series,shunt,nonlinear,photo = flags(model)
        for t in (100.,300.,400.):
            p = baseline.copy(); p[7] = t
            add(model,"dense_5mV",p,[i/200 for i in range(-200,301)])
        active = [0,1,7]+([2] if series else [])+([3] if shunt else [])+([4,5] if nonlinear else [])+([6] if photo else [])
        for corner in itertools.product(*[extremes[i] for i in active]):
            p = baseline.copy()
            for i,x in zip(active,corner): p[i]=x
            add(model,"bounds_corners",p,[-1.,-.1,0.,.5,1.5])
        for _ in range(32):
            p = [10**rng.uniform(-15,-3),rng.uniform(.5,5),10**rng.uniform(-10,4),
                 10**rng.uniform(0,9),rng.choice([.1,.5,1.,1.5,2.,3.,10.]),
                 10**rng.uniform(-6,15),10**rng.uniform(-15,6),rng.uniform(100,400)]
            add(model,"seeded_log_grid",p,[-1.,-.25,0.,.25,.5,1.,1.5])
        p = baseline.copy(); p[7]=100.; p[1]=.5
        a = float(K)*p[1]*p[7]
        add(model,"exp_overflow",p,[a*x for x in (-1000,-746,-745,680,690,700,709,710,720,750,1000,10000)])
        if series:
            for x in (1e-300,1e-20,1.38,236.,1e100,1e300,1e308):
                add(model,"Lambert_argument",p,[float(mp.mpf(a)*mp.log(mp.mpf(x)*a/(mp.mpf(p[0])*p[2])))])
            add(model,"Lambert_beyond_double",p,[a*float(mp.log(mp.mpf(x)*a/(p[0]*p[2]))) for x in ("1e400","1e1000","1e10000")])
        p = baseline.copy(); p[0]=1e-300; p[2]=1e-12; p[3]=1e15; p[5]=1e15; p[6]=1e-300
        add(model,"near_zero",p,[-1.,-1e-12,0.,1e-12,.001])
        if photo or shunt:
            p = baseline.copy(); p[6]=1e-9
            # Find a sign change using the implemented equation, then test binary64 neighbours.
            lo,hi=mp.mpf(-1),mp.mpf(1)
            try:
                for _ in range(180):
                    mid=(lo+hi)/2
                    if implemented(model,mid,p)[0] < 0: lo=mid
                    else: hi=mid
                root=float((lo+hi)/2)
                add(model,"sign_change",p,[root,math.nextafter(root,-math.inf),math.nextafter(root,math.inf),root-1e-12,root+1e-12])
            except DomainError:
                # Nonlinear alpha=2 is real at negative voltage; this is a generation failure.
                raise
    with (HERE/"cases/grid.jsonl").open("w",encoding="utf-8") as f:
        for row in rows: f.write(json.dumps(row,allow_nan=False)+"\n")
    return rows


def derivative_checks():
    fixtures=[]
    maximum=mp.mpf(0)
    for model in range(10):
        for v in (.2,.6):
            p=list(map(mp.mpf,[1e-9,1.5,15.,5e4,1.5,1e5,1e-6,300.]))
            for full in (False,True):
                analytic=derivatives(model,v,p,full)
                finite=[]
                for j,x in enumerate(p):
                    h=max(abs(x),mp.mpf("1e-20"))*mp.mpf("1e-12")
                    plus=p.copy(); minus=p.copy(); plus[j]+=h; minus[j]-=h
                    def evaluate(q):
                        return physical(model,v,q)[0] if full else implemented(model,v,q)[0]
                    fd=(evaluate(plus)-evaluate(minus))/(2*h)
                    finite.append(fd)
                    error=abs(fd-analytic[j])/max(abs(analytic[j]),mp.mpf("1e-25"))
                    maximum=max(maximum,error)
                    assert error < mp.mpf("1e-18"), (MODELS[model],full,PARAMS[j],str(error))
                fixtures.append(dict(model=MODELS[model],voltage_V=v,parameters=dict(zip(PARAMS,map(str,p))),
                    equation="physical" if full else "implemented",derivative_parameters=list(PARAMS),
                    dI_dp=list(map(str,analytic)),finite_difference_dI_dp=list(map(str,finite))))
    return fixtures, maximum


def self_test():
    p=[1e-9,1.5,15.,5e4,1.5,1e5,1e-6,300.]
    # Enum classification must not mistake the substring Rs in Rsh for series resistance.
    assert flags(2)==(False,True,False,False)
    assert flags(6)==(False,True,False,True)
    for m in (2,6):
        expected=mp.mpf(p[0])*mp.exp(mp.mpf(.4)/(mp.mpf(p[1])*K*p[7]))+mp.mpf(.4)/p[3]-(mp.mpf(p[6]) if m==6 else 0)
        assert mp.almosteq(implemented(m,.4,p)[0],expected)
    for model in range(10):
        current,d,u=implemented(model,.4,p)
        series,shunt,nonlinear,photo=flags(model)
        assert mp.almosteq(d,mp.mpf(p[0])*mp.exp(u/(mp.mpf(p[1])*K*p[7])))
        phys=physical(model,.4,p)[0]
        junction=mp.mpf(.4)-(p[2]*phys if series else 0)
        rhs=mp.mpf(p[0])*mp.expm1(junction/(mp.mpf(p[1])*K*p[7]))
        rhs+=(junction/p[3] if shunt else 0)+(junction**mp.mpf(p[4])/p[5] if nonlinear else 0)-(mp.mpf(p[6]) if photo else 0)
        assert abs(phys-rhs) < mp.mpf("1e-40"), (MODELS[model],str(phys-rhs))
    zero=p.copy(); zero[2]=0
    assert mp.isfinite(implemented(1,0,zero)[0])
    try: implemented(8,-1,p)
    except DomainError: pass
    else: raise AssertionError("fractional negative power accepted")
    even=p.copy(); even[4]=2
    assert len(physical(8,.4,even))==2
    saturated=derivatives(4,1000*mp.mpf(p[1])*K*p[7],p)
    assert saturated[1]==saturated[7]==0 and saturated[6]==-1
    for model,v in ((0,40.),(1,40.),(3,-.3),(8,.4),(9,.4)):
        q=p.copy()
        q[4]=2.
        low=implemented(model,v,q)[0]
        low_physical=physical(model,v,q)
        with mp.workdps(100):
            high=implemented(model,v,q)[0]
            high_physical=physical(model,v,q)
            assert abs(low-high)<mp.mpf("1e-40")*max(abs(high),mp.mpf("1e-30"))
            for a,b in zip(low_physical,high_physical):
                assert abs(a-b)<mp.mpf("1e-35")*max(abs(b),mp.mpf("1e-30"))
    s=metrics()
    compare(s,math.nan,mp.mpf(1),"nan")
    compare(s,1.01,mp.mpf(1),"relative")
    compare(s,1e-20,mp.mpf(0),"zero")
    compare(s,0.,None,"domain")
    assert s["failures"]==4 and s["nonfinite_finite_reference"]==1
    fixtures,err=derivative_checks()
    return fixtures,err


def ulp(a,b):
    def ordered(x):
        bits=struct.unpack(">Q",struct.pack(">d",x))[0]
        return (~bits & ((1<<64)-1)) if bits>>63 else bits | (1<<63)
    return abs(ordered(a)-ordered(b)) if a != b else 0


def metrics():
    return dict(max_relative=0.,max_absolute_near_zero_A=0.,nonfinite_finite_reference=0,
                unrepresentable_reference=0,domain_mismatch=0,failures=0,max_log10_abs_error=0.,sign_mismatches=0,worst_id=None)


def compare(stats, value, reference, case_id):
    if reference is None:
        if math.isfinite(value): stats["domain_mismatch"]+=1; stats["failures"]+=1
        return
    if abs(reference)>mp.mpf(sys.float_info.max):
        stats["unrepresentable_reference"]+=1
        return
    if not math.isfinite(value):
        stats["nonfinite_finite_reference"]+=1; stats["failures"]+=1
        if stats["worst_id"] is None: stats["worst_id"]=case_id
        return
    delta=abs(mp.mpf(value)-reference)
    if abs(reference)>ZERO:
        relative=float(delta/abs(reference))
        if relative>stats["max_relative"]:
            stats["max_relative"]=relative; stats["worst_id"]=case_id
        if relative>REL: stats["failures"]+=1
    else:
        stats["max_absolute_near_zero_A"]=max(stats["max_absolute_near_zero_A"],float(delta))
        if delta>ZERO: stats["failures"]+=1
    if reference and value and mp.sign(reference)==mp.sign(value):
        stats["max_log10_abs_error"]=max(stats["max_log10_abs_error"],float(abs(mp.log10(abs(mp.mpf(value)/reference)))))
    elif mp.sign(reference)!=mp.sign(value): stats["sign_mismatches"]+=1


def run(args):
    if args.self_test:
        _,error=self_test()
        print("PASS reference self-check; IFT vs finite differences max scaled error",mp.nstr(error,6))
        return 0
    if not args.probe: raise ValueError("--probe is required")
    output=Path(args.output); output.mkdir(parents=True,exist_ok=True)
    fixtures,derivative_error=self_test()
    write_json(HERE/"cases/derivatives.json",fixtures)
    rows=generate() if args.generate or not (HERE/"cases/grid.jsonl").exists() else [json.loads(s) for s in (HERE/"cases/grid.jsonl").read_text().splitlines()]
    probe=Path(args.probe).resolve()
    hashes=json.loads((probe.parent/"source_hashes.json").read_text())
    studio=HERE.parents[2]
    for name,digest in hashes.items():
        if hashlib.sha256((studio/name).read_bytes()).hexdigest()!=digest:
            raise RuntimeError(f"StaleProbeError: rebuild after change to {name}")
    groups={}
    for row in rows:
        p=[row["parameters"][name] for name in PARAMS]; model=MODELS.index(row["model"])
        groups.setdefault((model,*p),[]).append(row)
    stream=[]; ordered=[]
    for key,group in groups.items():
        model,*p=key
        stream.append(" ".join(map(str,[model,len(group),p[7],*p[:7],*[r["voltage_V"] for r in group]])))
        ordered.extend(group)
    result=subprocess.run([str(probe)],input="\n".join(stream)+"\n",text=True,capture_output=True,check=True)
    lines=result.stdout.splitlines()
    if len(lines)!=len(ordered): raise RuntimeError("ProbeProtocolError: wrong result count")
    variant={}
    if args.variant:
        for s in Path(args.variant).read_text().splitlines():
            r=json.loads(s)
            if r["id"] in variant: raise ValueError("DuplicateVariantId")
            variant[r["id"]]=float(r["current_A"]) if r["current_A"] is not None else math.nan
        if set(variant)!={r["id"] for r in rows}: raise ValueError("VariantCoverageError")
    stats={m:dict(cpu=metrics(),gpu=metrics(),max_ulp=0,bitwise_equal=0,finite_pairs=0,
                  finite_status_disagreements=0,physical_max_relative_gap=0.,physical_domain_errors=0,
                  physical_multiple_roots=0,cases=0,**({"variant":metrics()} if variant else {})) for m in MODELS}
    print(f"Evaluating {len(rows)} cases at {mp.mp.dps} digits",flush=True)
    with (output/"observations.jsonl").open("w",encoding="utf-8") as f:
        for index,(row,line) in enumerate(zip(ordered,lines)):
            cpu,gpu=map(float,line.split()); model=MODELS.index(row["model"]); s=stats[row["model"]]; s["cases"]+=1
            p=[row["parameters"][name] for name in PARAMS]; v=row["voltage_V"]
            domain=None
            try: ref=implemented(model,v,p)[0]
            except DomainError as e: ref=None; domain=str(e)
            physical_error=None
            try: roots=physical(model,v,p)
            except DomainError as e:
                roots=[]; physical_error=str(e); s["physical_domain_errors"]+=1
            if len(roots)>1: s["physical_multiple_roots"]+=1
            if roots and ref is not None:
                gap=abs(ref-roots[0])/max(abs(roots[0]),ZERO)
                s["physical_max_relative_gap"]=max(s["physical_max_relative_gap"],float(min(gap,mp.mpf("1e308"))))
            compare(s["cpu"],cpu,ref,row["id"]); compare(s["gpu"],gpu,ref,row["id"])
            if variant: compare(s["variant"],variant[row["id"]],ref,row["id"])
            if math.isfinite(cpu) and math.isfinite(gpu):
                s["finite_pairs"]+=1; s["max_ulp"]=max(s["max_ulp"],ulp(cpu,gpu))
                s["bitwise_equal"]+=int(struct.pack("d",cpu)==struct.pack("d",gpu))
            elif math.isfinite(cpu)!=math.isfinite(gpu): s["finite_status_disagreements"]+=1
            observation=dict(id=row["id"],reference_A=str(ref) if ref is not None else None,
                reference_error=domain,physical_roots_A=list(map(str,roots)),physical_error=physical_error,
                cpu_A=cpu if math.isfinite(cpu) else None,gpu_A=gpu if math.isfinite(gpu) else None)
            f.write(json.dumps(observation,allow_nan=False)+"\n")
            if index and index%2000==0: print(f"  {index}/{len(rows)}",flush=True)
    failures=sum(s[path]["failures"] for s in stats.values() for path in ("cpu","gpu"))
    if variant and not args.float_variant: failures+=sum(s["variant"]["failures"] for s in stats.values())
    summary=dict(status="FAIL" if failures else "PASS",failures=failures,cases=len(rows),precision_digits=50,
        relative_threshold=str(REL),near_zero_threshold_A=str(ZERO),derivative_max_scaled_error=str(derivative_error),
        models=stats,source_hashes=hashes,build_directory=str(probe.parent),float_variant_report_only=args.float_variant)
    write_json(output/"summary.json",summary)
    table=["| Model | N | CPU max rel | GPU max rel | CPU/GPU NaN* | max ULP |",
           "|---|---:|---:|---:|---:|---:|"]
    for m,s in stats.items():
        table.append(f'| {m} | {s["cases"]} | {s["cpu"]["max_relative"]:.3g} | {s["gpu"]["max_relative"]:.3g} | {s["cpu"]["nonfinite_finite_reference"]}/{s["gpu"]["nonfinite_finite_reference"]} | {s["max_ulp"]} |')
    (output/"table.md").write_text("\n".join(table)+"\n",encoding="utf-8")
    print("\n".join(table)); print(summary["status"],f"({failures} path/case failures)")
    return int(bool(failures))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--probe"); parser.add_argument("--output",default=str(HERE/"build/results"))
    parser.add_argument("--self-test",action="store_true"); parser.add_argument("--generate",action="store_true")
    parser.add_argument("--variant"); parser.add_argument("--float-variant",action="store_true")
    try: sys.exit(run(parser.parse_args()))
    except Exception as e:
        print(f"FAIL {type(e).__name__}: {e}",file=sys.stderr); sys.exit(2)
