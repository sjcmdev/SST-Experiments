"""Double-precision JFM current, Drobiazg eqs (31)-(32), with numerics fixed (definition unchanged).

Fixes vs JFM baseline: log-domain Lambert W (no overflow before W), Rs->0 continuous limit,
junction voltage without cancellation (u = a*(ln W - ln(I0*Rs/a)) instead of V - Rs*D),
exactly rounded final sum (math.fsum). Writes a check.py variant JSONL.
usage: python fixed_numerics.py cases/grid.jsonl out.jsonl
"""
import json
import math
import sys

K = 1.380649e-23 / 1.602176634e-19  # same compiled constant as sst::physics::k_B_over_q
SERIES = {"SDRs", "SDRsRsh", "SDRsIph", "SDRsRshIph", "SDRsRshAlphaRsh2", "SDRsRshAlphaRsh2Iph"}
SHUNT = {"SDRsh", "SDRsRsh", "SDRshIph", "SDRsRshIph", "SDRsRshAlphaRsh2", "SDRsRshAlphaRsh2Iph"}
NONLINEAR = {"SDRsRshAlphaRsh2", "SDRsRshAlphaRsh2Iph"}
PHOTO = {"SD0Iph", "SDRsIph", "SDRshIph", "SDRsRshIph", "SDRsRshAlphaRsh2Iph"}


def lambert_w_log(L):
    """W0(x) for x = exp(L) > 0, given only L (works for L far beyond log(DBL_MAX))."""
    if L < -40.0:                      # x < 4e-18: W = x - x^2 + ..., x^2 below double resolution
        x = math.exp(L)
        return x - x * x
    if L <= 1.0:                       # Halley on w*e^w = x
        x = math.exp(L)
        w = math.log1p(x) if L < 0 else 0.5 * L + 0.5
        for _ in range(60):
            ew = math.exp(w)
            f = w * ew - x
            wn = w - f / (ew * (w + 1.0) - (w + 2.0) * f / (2.0 * w + 2.0))
            if abs(wn - w) <= 4e-16 * abs(wn):
                return wn
            w = wn
        return w
    w = L - math.log(L) if L > 3.0 else 1.0   # Newton on g(w) = w + ln w - L
    for _ in range(60):
        wn = w - (w + math.log(w) - L) / (1.0 + 1.0 / w)
        if abs(wn - w) <= 4e-16 * abs(wn):
            return wn
        w = wn
    return w


def current(model, v, p):
    i0, n, rs, rsh = p["I0_A"], p["n"], p["Rs_ohm"], p["Rsh_ohm"]
    alpha, rsh2, iph, t = p["alpha"], p["Rsh2_V_pow_alpha_per_A"], p["Iph_A"], p["T_K"]
    if not (i0 > 0 and n > 0 and t > 0):
        return None
    a = n * K * t
    series = model in SERIES
    if series and rs < 0:
        return None
    if series and rs > 0:
        c = math.log(i0) + math.log(rs) - math.log(a)      # ln(I0*Rs/a)
        w = lambert_w_log(c + v / a)
        d = a / rs * w
        u = a * (math.log(w) - c) if w > 0 else v - rs * d
    else:                                                    # Rs = 0 limit or no series branch
        e = v / a
        if model in ("SD0", "SD0Iph"):
            e = min(max(e, -745.0), 700.0)                   # JFM definition clamps SD0 only
        try:
            d = i0 * math.exp(e)
        except OverflowError:
            return None
        u = v
    terms = [d]
    if model in SHUNT:
        if not rsh > 0:
            return None
        terms.append(u / rsh)
    if model in NONLINEAR:
        if not (alpha > 0 and rsh2 > 0):
            return None
        if u < 0 and alpha != int(alpha):
            return None                                      # outside the real domain, as the oracle
        terms.append(u ** alpha / rsh2)
    if model in PHOTO:
        terms.append(-iph)
    s = math.fsum(terms)
    return s if math.isfinite(s) else None


def main(grid, out):
    with open(grid, encoding="utf-8") as f, open(out, "w", encoding="utf-8") as g:
        for line in f:
            c = json.loads(line)
            try:
                i = current(c["model"], c["voltage_V"], c["parameters"])
            except (OverflowError, ValueError, ZeroDivisionError):
                i = None
            g.write(json.dumps({"id": c["id"], "current_A": i}) + "\n")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
