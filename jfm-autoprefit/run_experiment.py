"""Read-only JFM comparison. Run with -B and the shared build-lock (see REPORT)."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import multiprocessing
import queue
import sys
import time
from pathlib import Path

import numpy as np
import yaml

HERE = Path(__file__).resolve().parent
JFM = HERE.parents[1] / "SST-Prototypes/Prototypes/JFM"
sys.dont_write_bytecode = True
sys.path.insert(0, str(JFM / "python"))

from jfm_prefit.cpp_adapter import auto_prefit_characteristic
from jfm_prefit.current_models import evaluate_current
from jfm_prefit.preprocessing import prepare_sample


def clean_json(value):
    if isinstance(value, dict):
        return {str(k): clean_json(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, np.ndarray)):
        return [clean_json(v) for v in value]
    if isinstance(value, (float, np.floating)):
        return float(value) if math.isfinite(value) else None
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, np.bool_):
        return bool(value)
    return value


def cases():
    project = yaml.safe_load((JFM / "JFM-projects/HZB-project.yaml.jfm.yaml").read_text())
    for c in project["characteristics"]:
        path = JFM / "example-data/real-measurement/dat" / Path(c["source_path"]).name
        data = np.loadtxt(path)
        # Import adapter falls back to column 1 for both current and density.
        yield dict(id=f"HZB-T{c['temperature_K']}", group="HZB", temperature_K=c["temperature_K"],
                   voltage_V=data[:, 0], current_A=data[:, 1], current_unit="A/cm2",
                   source=str(path), truth_models=(["SD-RsRsh"] if c["temperature_K"] >= 310 else
                   ["SD-RsRsh-alpha-Rsh2", "SD-RsRsh-alpha-Rsh2-I_ph"]),
                   truth_top3_models=(["SD-RsRsh"] if c["temperature_K"] >= 306 else
                   ["SD-RsRsh-alpha-Rsh2", "SD-RsRsh-alpha-Rsh2-I_ph"]),
                   owner_prefit=c["prefit"])
    root = JFM / "example-data/syntetic-data/single-diode/canonical"
    for path in sorted(root.rglob("truth.json")):
        truth = json.loads(path.read_text())["case"]
        for variant, data_path in [("clean", path.parent / "clean.dat"),
                                   ("noise1", path.parent / "noise-1pct/seed-0000000042.dat"),
                                   ("noise5", path.parent / "noise-5pct/seed-0000000042.dat")]:
            if not data_path.exists():
                raise FileNotFoundError(data_path)
            data = np.loadtxt(data_path, skiprows=1)
            yield dict(id=f"{truth['case_id']}-{truth['model_id']}-{variant}", group="synthetic",
                       temperature_K=truth["temperature_k"], voltage_V=data[:, 0], current_A=data[:, 1],
                       current_unit="A", source=str(data_path), truth_models=[truth["expected_selected_model"]],
                       truth_parameters=truth["parameters"], valid_range_V=truth["expected_valid_range_v"])


def baseline(case):
    with np.errstate(all="ignore"):
        result = auto_prefit_characteristic(case["voltage_V"], case["current_A"],
                                           case["temperature_K"], case["current_unit"], {})
    selected = result["selected"]
    if selected:
        sample, _ = prepare_sample(np.array(result["voltage"]), np.array(result["current"]),
                                   case["temperature_K"])
        lo, hi = selected["fit_range"]["lo"], selected["fit_range"]["hi"]
        selected["range_V"] = [sample.voltage[lo], sample.voltage[hi - 1]]
        from prototype import residual_statistics
        p = {k: v["value"] for k, v in selected["parameters"].items()}
        pred = evaluate_current(sample.voltage[lo:hi], sample.temperature_k, selected["model_id"], p)
        selected["log_diagnostics"] = residual_statistics(sample.current[lo:hi], pred)
    return result


def _worker(output, case, method):
    try:
        if method == "baseline":
            result = baseline(case)
        else:
            from prototype import propose
            result = propose(case["voltage_V"].tolist(), case["current_A"].tolist(),
                             case["temperature_K"], case["current_unit"])
    except Exception as error:
        result = {"selected": None, "error": {"type": type(error).__name__, "message": str(error)}}
    output.put(result)


def bounded_run(case, method, timeout_s):
    context = multiprocessing.get_context("spawn")
    output = context.Queue()
    process = context.Process(target=_worker, args=(output, case, method))
    process.start()
    try:
        result = output.get(timeout=timeout_s)
    except queue.Empty:
        result = dict(selected=None, error=dict(type="BenchmarkTimeout", message=f"No result within {timeout_s} s"))
    finally:
        if process.is_alive():
            process.terminate()
        process.join()
        output.close()
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--method", choices=["baseline", "prototype"], required=True)
    parser.add_argument("--group", choices=["all", "HZB", "synthetic"], default="all")
    parser.add_argument("--id", help="Substring of stable case ID")
    parser.add_argument("--robust", action="store_true", help="Additional seeded noise, dropouts, nonpositive currents")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--timeout-s", type=float, default=180., help="Same per-case wall-time budget for both methods")
    args = parser.parse_args(argv)
    if args.timeout_s <= 0:
        parser.error("--timeout-s must be positive")
    out = HERE / "results" / args.method
    out.mkdir(parents=True, exist_ok=True)
    hashes = {str(p.relative_to(JFM)): hashlib.sha256(p.read_bytes()).hexdigest()
              for p in sorted((JFM / "python/jfm_prefit").glob("*.py"))}
    for p in [JFM / "src/IO/JFMPythonPrefitBridge.cpp", JFM / "install/app/config/jfm_user_settings.yaml"]:
        hashes[str(p.relative_to(JFM))] = hashlib.sha256(p.read_bytes()).hexdigest()
    manifest = HERE / "results/source_hashes.json"
    if manifest.exists() and json.loads(manifest.read_text()) != hashes:
        raise RuntimeError("JFM sources changed since first run; use a fresh results directory")
    manifest.write_text(json.dumps(hashes, indent=2))
    for case in cases():
        if args.group != "all" and case["group"] != args.group:
            continue
        if args.id and args.id not in case["id"]:
            continue
        variants = [case]
        if args.robust:
            variants = []
            for mode in ["noise3", "missing20", "nonpositive"]:
                c = dict(case, id=case["id"] + "-" + mode, perturbation=mode)
                rng = np.random.default_rng(20261118)
                v, i = case["voltage_V"].copy(), case["current_A"].copy()
                if mode == "noise3":
                    i += rng.normal(size=i.size) * np.maximum(np.abs(i) * .03, 1e-12)
                elif mode == "missing20":
                    keep = rng.random(i.size) >= .2
                    v, i = v[keep], i[keep]
                else:
                    i[::17] = 0
                    i[7::29] = -np.abs(i[7::29])
                c.update(voltage_V=v, current_A=i)
                variants.append(c)
        for c in variants:
            dest = out / (c["id"] + ".json")
            if args.resume and dest.exists():
                continue
            start = time.perf_counter()
            result = bounded_run(c, args.method, args.timeout_s)
            result.update(case={k: v for k, v in c.items() if k not in ("voltage_V", "current_A")},
                          input_sha256=hashlib.sha256(Path(c["source"]).read_bytes()).hexdigest(),
                          input_points=len(c["voltage_V"]),
                          elapsed_s=time.perf_counter() - start)
            temporary = dest.with_suffix(".tmp")
            temporary.write_text(json.dumps(clean_json(result), indent=2, allow_nan=False), encoding="utf-8")
            temporary.replace(dest)
            s = result.get("selected")
            print(c["id"], s and s["model_id"], round(result["elapsed_s"], 2), flush=True)


if __name__ == "__main__":
    main()
