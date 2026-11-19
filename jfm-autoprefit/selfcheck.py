"""Small numerical regression checks, no writes to JFM."""
import json
import numpy as np

from run_experiment import clean_json, bounded_run, cases
from prototype import _fit, propose, residual_statistics, temperature_consistency
from jfm_prefit.current_models import evaluate_current
from jfm_prefit.preprocessing import prepare_sample


def main():
    rng = np.random.default_rng(317)
    current = np.exp(np.linspace(-12, -2, 400))
    white = current * np.exp(rng.normal(0, .01, 400))
    assert residual_statistics(current, white)["structure_free"]
    structured = current * np.exp(.05*np.sin(np.linspace(0, 9, 400)))
    assert not residual_statistics(current, structured)["structure_free"]
    assert residual_statistics(current, current)["structure_free"]
    assert not residual_statistics(np.ones(6), np.ones(6))["structure_free"]
    assert propose([0, 1], [1, 2], 300)["error"]["type"] == "InvalidInput"
    assert propose(list(range(40)), [-1]*40, 300)["error"]["type"] == "InsufficientPositiveData"
    voltage = np.linspace(.2, .7, 150)
    parameters = dict(I0=1e-10, A=1.5)
    values = evaluate_current(voltage, 300, "SD-0", parameters)
    sample, _ = prepare_sample(voltage, values, 300)
    fit = _fit(sample, "SD-0", 0, len(voltage), [dict(I0=2e-10, A=1.4)])
    assert fit and fit["is_valid"], fit
    assert abs(fit["parameters"]["A"]-1.5) < 1e-5
    assert abs(fit["parameters"]["I0"]/1e-10-1) < 1e-5
    degenerate = _fit(sample, "SD-RsRsh", 0, len(voltage),
                      [{**parameters, "Rs": 1e-8, "Rsh": 1e18}])
    assert degenerate and not degenerate["identifiable"]
    control = next(c for c in cases() if c["id"] == "case-0009-SD-RsRsh-alpha-Rsh2-clean")
    voltage = control["voltage_V"][control["voltage_V"] > 0]
    truth = control["truth_parameters"]
    values = evaluate_current(voltage, control["temperature_K"], control["truth_models"][0], truth)
    sample, _ = prepare_sample(voltage, values, control["temperature_K"])
    perturbed = {**truth, "I0": truth["I0"]*1.5, "A": truth["A"]*.97,
                 "alpha": truth["alpha"]*1.03, "Rsh2": truth["Rsh2"]*1.1}
    control_fit = _fit(sample, control["truth_models"][0], 0, len(voltage), [perturbed])
    assert control_fit and control_fit["log_diagnostics"]["rms_log"] < 1e-5
    assert temperature_consistency([])["transition_brackets_K"] == []
    invalid = dict(voltage_V=np.array([1., 2.]), current_A=np.array([1., 2.]), temperature_K=300, current_unit="A")
    assert bounded_run(invalid, "prototype", 15)["error"]["type"] == "InvalidInput"
    assert bounded_run(invalid, "prototype", .001)["error"]["type"] == "BenchmarkTimeout"
    json.dumps(clean_json(fit), allow_nan=False)
    print("PASS: white/structured/exact residuals, validation, 2p/6p recovery, degeneracy, JSON, series, process timeout")


if __name__ == "__main__":
    main()
