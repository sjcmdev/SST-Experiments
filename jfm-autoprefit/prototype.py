"""Experimental model/range proposal; independent of HZB labels and saved fits."""
from __future__ import annotations

import numpy as np
from scipy.optimize import least_squares
from scipy.stats import chi2, norm, f

from jfm_prefit.current_models import evaluate_current
from jfm_prefit.model_registry import MODEL_REGISTRY
from jfm_prefit.prefit import run_prefit
from jfm_prefit.preprocessing import prepare_sample
from jfm_prefit.range_detection import detect_fit_range
from jfm_prefit.types import PrefitOptions


def residual_statistics(current, predicted):
    current, predicted = np.asarray(current), np.asarray(predicted)
    mask = (current > 0) & (predicted > 0) & np.isfinite(predicted)
    r = np.log(predicted[mask]) - np.log(current[mask])
    n = r.size
    if n < 8:
        return dict(n=int(n), structure_free=False, reason="too_few_positive_predictions")
    scale = max(1.4826 * float(np.median(np.abs(np.diff(r, n=2) - np.median(np.diff(r, n=2))))) / np.sqrt(6), 1e-9)
    centered = r - np.mean(r)
    ss = float(centered @ centered)
    if np.max(np.abs(r)) < 1e-7:
        return dict(n=int(n), structure_free=True, runs_p=1., lb_p=1., dw=2., sigma_log=scale, rms_log=float(np.sqrt(np.mean(r*r))))
    signs = r >= 0
    n1, n2 = int(signs.sum()), int((~signs).sum())
    runs = 1 + int(np.count_nonzero(signs[1:] != signs[:-1]))
    mean = 1 + 2 * n1 * n2 / n
    variance = 2 * n1 * n2 * (2 * n1 * n2 - n) / (n*n*(n-1))
    runs_p = float(2 * norm.sf(abs(runs - mean) / np.sqrt(variance))) if variance > 0 else 0.
    lags = min(10, n // 5)
    acf = [float(centered[k:] @ centered[:-k] / ss) if ss else 0. for k in range(1, lags+1)]
    q = n * (n+2) * sum(a*a/(n-k) for k, a in enumerate(acf, 1))
    lb_p = float(chi2.sf(q, lags))
    dw = float(np.diff(r) @ np.diff(r) / (r @ r)) if r @ r else 2.
    return dict(n=int(n), structure_free=bool(runs_p >= .01 and lb_p >= .01),
                runs_p=runs_p, lb_p=lb_p, dw=dw, acf=acf, sigma_log=scale,
                rms_log=float(np.sqrt(np.mean(r*r))))


def data_noise_log(current):
    differences = np.diff(np.log(np.asarray(current)), n=2)
    return max(1.4826 * float(np.median(np.abs(differences-np.median(differences)))) / np.sqrt(6), 1e-7)


def _fit(sample, model, lo, hi, starts):
    names = MODEL_REGISTRY[model].parameter_names
    v, i = sample.voltage[lo:hi], sample.current[lo:hi]
    offset_scale = max(float(np.quantile(i, .1)), 1e-15)
    bounds = {"I0": (-100., 0.), "A": (np.log(.5), np.log(5.)),
              "Rs": (-20., 35.), "Rsh": (-20., 45.), "Rsh2": (-20., 45.),
              "alpha": (.2, 5.), "I_ph": (0., max(float(np.max(i))*10/offset_scale, 10.))}
    lower, upper = np.array([bounds[k] for k in names]).T

    def unpack(x):
        return {name: float(value*offset_scale if name == "I_ph" else value if name == "alpha" else np.exp(value))
                for name, value in zip(names, x)}

    def residual(x):
        with np.errstate(all="ignore"):
            predicted = evaluate_current(v, sample.temperature_k, model, unpack(x))
            return np.nan_to_num(np.log(np.maximum(predicted, 1e-300)) - np.log(i),
                                 nan=700., posinf=700., neginf=-700.)

    best = None
    for p in starts:
        x = np.array([p.get(k, {"alpha": 2., "Rsh2": 1e4, "I_ph": offset_scale}.get(k, 1.)) for k in names])
        x = np.array([value/offset_scale if k == "I_ph" else value if k == "alpha" else np.log(max(value, 1e-40))
                      for k, value in zip(names, x)])
        try:
            fit = least_squares(residual, np.clip(x, lower+1e-8, upper-1e-8), bounds=(lower, upper),
                                max_nfev=350, ftol=1e-9, xtol=1e-9, gtol=1e-9, x_scale="jac")
        except (ValueError, FloatingPointError, OverflowError):
            continue
        if fit.success and (best is None or fit.cost < best.cost):
            best = fit
    if best is None:
        return None
    p = unpack(best.x)
    prediction = evaluate_current(v, sample.temperature_k, model, p)
    stats = residual_statistics(i, prediction)
    sigma_data = data_noise_log(i)
    stats["sigma_data_log"] = sigma_data
    stats["noise_reduced_chi2_log"] = float(2*best.cost/max(1,len(i)-len(names))/sigma_data**2)
    jac = best.jac
    lengths = np.linalg.norm(jac, axis=0)
    normalized = jac / np.maximum(lengths, 1e-30)
    singular = np.linalg.svd(normalized, compute_uv=False)
    condition = float(singular[0] / max(singular[-1], 1e-30))
    covariance = (np.linalg.pinv(normalized.T @ normalized, rcond=1e-15)
                  / np.maximum(np.outer(lengths, lengths), 1e-60)
                  * (2*best.cost/max(1, len(i)-len(names))))
    stderr = np.sqrt(np.maximum(np.diag(covariance), 0))
    corr = covariance / np.maximum(np.outer(stderr, stderr), 1e-30)
    max_corr = float(np.max(np.abs(corr - np.diag(np.diag(corr)))))
    # shortcut: local Jacobian identifies local degeneracy only; bootstrap before production.
    extra = [j for j, name in enumerate(names) if name not in ("I0", "A")]
    uncertainty = {names[j]: float(stderr[j] / max(abs(best.x[j]), 1e-12)
                                  if names[j] in ("alpha", "I_ph") else stderr[j]) for j in extra}
    # shortcut: I0/A precision and active bounds are diagnostic only; reject these degeneracies before product integration.
    identifiable = bool(condition < 1e6 and np.all(lengths > 1e-6)
                        and all(value < .5 for value in uncertainty.values()))
    d = dict(model_id=model, parameter_count=len(names), range_V=[float(v[0]), float(v[-1])],
             lo=lo, hi=hi, point_count=len(i), width_V=float(v[-1]-v[0]), parameters=p,
             log_diagnostics=stats, sse_log=float(2*best.cost),
             reduced_chi2=float(np.sum(((prediction-i)/np.maximum(1e-12, .01*i))**2)/max(1,len(i)-len(names))),
             condition=condition, max_correlation=max_corr, identifiable=identifiable,
             extra_parameter_uncertainty=uncertainty,
             transformed_stderr=dict(zip(names, stderr.tolist())))
    d["is_valid"] = bool(stats["structure_free"] and identifiable and np.all(prediction > 0))
    return d


def _search(sample, model, initial):
    n = len(sample.voltage)
    detected = detect_fit_range(sample).fit_range
    try:
        estimates = run_prefit(sample, model, PrefitOptions(refinement_passes=0)).parameters
        seed = {k: v.value for k, v in estimates.items()}
    except (ValueError, RuntimeError, OverflowError):
        seed = dict(I0=1e-12, A=1.5, Rs=1., Rsh=1e4, alpha=2., Rsh2=1e4, I_ph=0.)
    seeds = [seed]
    if initial:
        seeds.insert(0, {**seed, **initial})
    if "alpha" in MODEL_REGISTRY[model].parameter_names:
        seeds.extend([{**seed, "alpha": a, "Rsh2": max(seed.get("Rsh", 1e4), 1.)} for a in [1.3, 3.]])
    tried = []
    cache = {}

    def fit(lo, hi):
        if (lo, hi) not in cache:
            cache[lo, hi] = _fit(sample, model, lo, hi, seeds)
            if cache[lo, hi]:
                tried.append(cache[lo, hi])
        return cache[lo, hi]

    # shortcut: coarse windows miss disconnected valid intervals; use exhaustive search before promising global optimality.
    minimum = max(30, 5 * len(MODEL_REGISTRY[model].parameter_names))
    valid = []
    for fraction in [1., .9, .8, .7, .6, .5, .4, .3, .2, .1, .05]:
        width = max(minimum, int(round(n*fraction)))
        if width > n:
            continue
        for lo in sorted(set([0, (n-width)//2, n-width, min(detected.lo, n-width),
                              max(0, detected.hi-width)])):
            candidate = fit(lo, lo+width)
            if candidate and candidate["is_valid"]:
                valid.append(candidate)
        if valid:
            break
    if not valid:
        return None, tried
    best = max(valid, key=lambda c: c["width_V"])
    seeds[:] = [best["parameters"]]
    for step in sorted(set([max(1, n//20), 1]), reverse=True):
        changed = True
        while changed:
            changed = False
            for lo, hi in [(max(0, best["lo"]-step), best["hi"]), (best["lo"], min(n, best["hi"]+step))]:
                if (lo, hi) == (best["lo"], best["hi"]):
                    continue
                candidate = fit(lo, hi)
                if candidate and candidate["is_valid"] and candidate["width_V"] > best["width_V"]:
                    best = candidate
                    seeds[:] = [best["parameters"]]
                    changed = True
    return best, tried


def propose(voltage_V, current_A, temperature_K, current_unit="A"):
    """JSON-compatible experiment API; errors are typed, inputs never mutated."""
    try:
        sample, warnings = prepare_sample(np.array(voltage_V), np.array(current_A), temperature_K,
                                          current_unit=current_unit)
    except (ValueError, TypeError) as error:
        return dict(selected=None, error=dict(type="InvalidInput", message=str(error)))
    keep = (sample.current > 0) & (sample.voltage > 0)
    masked = int(np.count_nonzero(~keep))
    if keep.sum() < 35:
        return dict(selected=None, error=dict(type="InsufficientPositiveData", message="35 positive V/I points required"),
                    masked_points=masked)
    sample, _ = prepare_sample(sample.voltage[keep], sample.current[keep], temperature_K, current_unit=current_unit)
    models = sorted(MODEL_REGISTRY, key=lambda m: len(MODEL_REGISTRY[m].parameter_names))
    front, tried, best_parameters = [], [], {}
    for model in models:
        best, candidates = _search(sample, model, best_parameters)
        tried.extend(candidates)
        if best:
            parent = (model.removesuffix("-I_ph") if model.endswith("-I_ph")
                      else {"SD-RsRsh": "SD-Rs", "SD-RsRsh-alpha-Rsh2": "SD-RsRsh"}.get(model,
                            MODEL_REGISTRY[model].parent))
            if parent:
                restricted = _fit(sample, parent, best["lo"], best["hi"], [best["parameters"]])
                if restricted:
                    delta_k = best["parameter_count"] - restricted["parameter_count"]
                    dof = best["point_count"] - best["parameter_count"]
                    statistic = max(0., (restricted["sse_log"]-best["sse_log"])/delta_k) / max(best["sse_log"]/dof, 1e-30)
                    best["promotion"] = dict(parent_model=parent, common_range_V=best["range_V"],
                                             f_statistic=statistic, p_approx=float(f.sf(statistic, delta_k, dof)))
                    # shortcut: nonlinear boundary nesting makes F approximate; calibrate by parametric bootstrap before shipping.
                    if best["promotion"]["p_approx"] >= .01:
                        best["is_valid"] = False
                        best["rejection"] = "extra_parameters_not_supported_on_same_range"
                        continue
            front.append(best)
            best_parameters = best["parameters"]
            if best["lo"] == 0 and best["hi"] == len(sample.voltage):
                break
    pareto = [c for c in front if not any(d["parameter_count"] <= c["parameter_count"] and d["width_V"] >= c["width_V"]
              and (d["parameter_count"] < c["parameter_count"] or d["width_V"] > c["width_V"]) for d in front)]
    selected = None
    if pareto:
        widest = max(c["width_V"] for c in pareto)
        comparable = [c for c in pareto if c["width_V"] >= widest - .02*(sample.voltage[-1]-sample.voltage[0])]
        selected = min(comparable, key=lambda c: (c["parameter_count"], -c["width_V"]))
    return dict(selected=selected, pareto_front=pareto, model_best=front, tested_candidates=tried,
                masked_points=masked, warnings=list(warnings),
                selection_reason="Widest tested adequate identifiable interval; lowest order within 2% of positive-voltage span.",
                error=None if selected else dict(type="NoAdequateIdentifiableFit", message="Review rejected candidates"))


def temperature_consistency(results):
    """Audit neighbours without using owner labels; tie-break only same order/coverage."""
    rows = sorted(results, key=lambda r: r["case"]["temperature_K"])
    audit = []
    for index, row in enumerate(rows):
        chosen = row.get("selected")
        neighbours = [rows[j].get("selected") for j in [index-1, index+1] if 0 <= j < len(rows)]
        neighbours = [c for c in neighbours if c]
        if not chosen:
            continue
        choices = [c for c in row.get("model_best", [chosen]) if c["is_valid"]
                   and c["parameter_count"] == chosen["parameter_count"]
                   and c["width_V"] >= .98*chosen["width_V"]]

        def score(candidate):
            distances = []
            for name in ["A", "Rs", "Rsh", "alpha"]:
                target = [np.log(n["parameters"][name]) for n in neighbours
                          if name in n["parameters"] and n["parameters"][name] > 0]
                if target and candidate["parameters"].get(name, 0) > 0:
                    distances.append(abs(np.log(candidate["parameters"][name])-np.mean(target)))
            return float(np.median(distances)) if distances else 0.

        alternative = min(choices, key=score) if choices else chosen
        audit.append(dict(temperature_K=row["case"]["temperature_K"], model_id=chosen["model_id"],
                          neighbour_log_distance=score(chosen), tie_model_id=alternative["model_id"],
                          changed=alternative["model_id"] != chosen["model_id"]))
    transitions = []
    for low, high in zip(rows, rows[1:]):
        a, b = low.get("selected"), high.get("selected")
        if a and b and a["parameter_count"] >= 6 and b["model_id"] == "SD-RsRsh":
            transitions.append([low["case"]["temperature_K"], high["case"]["temperature_K"]])
    return dict(neighbours=audit, transition_brackets_K=transitions,
                interpretation="Local consistency audit; no forced monotonicity or temperature priors fitted to owner labels.")
