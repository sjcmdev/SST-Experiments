"""Independent 50-digit real-valued oracle, SI units; no product math imports."""
import mpmath as mp

mp.mp.dps = 50
MODELS = ("SD0", "SDRs", "SDRsh", "SDRsRsh", "SD0Iph", "SDRsIph",
          "SDRshIph", "SDRsRshIph", "SDRsRshAlphaRsh2", "SDRsRshAlphaRsh2Iph")
PARAMS = ("I0_A", "n", "Rs_ohm", "Rsh_ohm", "alpha", "Rsh2_V_pow_alpha_per_A", "Iph_A", "T_K")
# Match the shared compiled constant, then perform all subsequent arithmetic at 50 digits.
K = mp.mpf(1.380649e-23 / 1.602176634e-19)


def flags(model):
    return (model in (1,3,5,7,8,9), model in (2,3,6,7,8,9),
            model in (8,9), model in (4,5,6,7,9))


class DomainError(ValueError):
    pass


def power(u, alpha):
    if u < 0 and alpha != int(alpha):
        raise DomainError("NegativeVoltageFractionalPower")
    return u ** alpha


def implemented(model, voltage, values):
    """Return (I_A, diode_A, junction_V); Rs=0 uses the continuous limit."""
    i0, n, rs, rsh, alpha, rsh2, iph, t = map(mp.mpf, values)
    v = mp.mpf(voltage)
    series, shunt, nonlinear, photo = flags(model)
    a = n*K*t
    if series and rs:
        d = a/rs * mp.lambertw(i0*rs/a * mp.exp(v/a))
    else:
        exponent = v/a
        if not series and not shunt:
            exponent = max(mp.mpf(-745), min(mp.mpf(700), exponent))
        d = i0*mp.exp(exponent)
    u = v-rs*d if series else v
    current = d + (u/rsh if shunt else 0)
    if nonlinear:
        current += power(u, alpha)/rsh2
    return current-(iph if photo else 0), d, u


def bracket_root(f, df, lo, hi):
    """Safeguarded Newton on an increasing branch with a certified bracket."""
    assert f(lo) <= 0 <= f(hi)
    x = (lo+hi)/2
    for _ in range(400):
        y = f(x)
        if abs(y) < mp.mpf("1e-46") * max(1, abs(x)):
            return x
        if y < 0:
            lo = x
        else:
            hi = x
        slope = df(x)
        candidate = x-y/slope if slope else lo
        x = candidate if lo < candidate < hi else (lo+hi)/2
        if hi-lo < mp.mpf("1e-46")*max(1, abs(x)):
            return (lo+hi)/2
    raise ArithmeticError("ReferenceRootNotConverged")


def physical(model, voltage, values):
    """Full Shockley equation with -1, total current through Rs, literal u**alpha.

    Returns all real currents (even integer alpha may give two branches).
    Fractional alpha uses the real domain u>=0, never an invented signed power.
    """
    i0, n, rs, rsh, alpha, rsh2, iph, t = map(mp.mpf, values)
    v = mp.mpf(voltage)
    series, shunt, nonlinear, photo = flags(model)
    rs = rs if series else mp.mpf(0)
    iph = iph if photo else mp.mpf(0)
    a = n*K*t

    def g(u):
        return i0*mp.expm1(u/a)+(u/rsh if shunt else 0)+(power(u, alpha)/rsh2 if nonlinear else 0)-iph

    if not rs:
        return [g(v)]
    if not nonlinear:
        b = 1 + (rs/rsh if shunt else 0)
        c = v+rs*(i0+iph)
        d = a/rs*mp.lambertw(i0*rs/(a*b)*mp.exp(c/(a*b)))
        u = c/b-rs*d
        return [g(u)]

    def f(u):
        return u+rs*g(u)-v

    def df(u):
        return 1+rs*(i0/a*mp.exp(u/a)+1/rsh+alpha*power(u, alpha-1)/rsh2)

    hi = max(mp.mpf(1), v+rs*iph+1)
    # The exponential can be enormous; keep the upper bracket close to the diode limit.
    hi = min(hi, max(mp.mpf(1), a*mp.log(1+(abs(v)+rs*iph+1)/(rs*i0))))
    while f(hi) < 0:
        hi *= 2
    if alpha != int(alpha):
        if f(0) > 0:
            raise DomainError("NoRealPhysicalRoot")
        u = bracket_root(f, df, mp.mpf(0), hi)
        return [g(u)]
    lo = -max(mp.mpf(1), abs(v))
    if int(alpha) % 2:
        while f(lo) > 0:
            lo *= 2
        u = bracket_root(f, df, lo, hi)
        return [g(u)]
    # Even powers: convex f, two roots around its unique minimum, or no root.
    while df(lo) > 0:
        lo *= 2
    minimum = bracket_root(df, lambda u: rs*(i0/a**2*mp.exp(u/a)+alpha*(alpha-1)*u**(alpha-2)/rsh2), lo, hi)
    if f(minimum) > 0:
        raise DomainError("NoRealPhysicalRoot")
    while f(lo) < 0:
        lo *= 2
    upper = bracket_root(f, df, minimum, hi)
    lower = bracket_root(lambda u: -f(u), lambda u: -df(u), lo, minimum)
    return [g(upper), g(lower)]


def derivatives(model, voltage, values, full_physical=False):
    """IFT derivatives in PARAMS order; physical uses the upper-voltage branch."""
    p = list(map(mp.mpf, values))
    i0,n,rs,rsh,alpha,rsh2,iph,t = p
    v = mp.mpf(voltage)
    series, shunt, nonlinear, photo = flags(model)
    a = n*K*t
    if full_physical:
        current = physical(model, v, p)[0]
        u = v-(rs*current if series else 0)
        d = i0*mp.exp(u/a)
    else:
        current,d,u = implemented(model,v,p)
    if nonlinear and (u < 0 or (u == 0 and alpha < 1)):
        raise DomainError("NonSmoothNonlinearJacobian")
    extra_slope = (1/rsh if shunt else 0)+(alpha*power(u,alpha-1)/rsh2 if nonlinear else 0)
    partial = [mp.mpf(0)]*8
    if shunt: partial[3] = -u/rsh**2
    if nonlinear:
        partial[4] = power(u,alpha)*mp.log(u)/rsh2 if u else mp.mpf(0)
        partial[5] = -power(u,alpha)/rsh2**2
    if photo: partial[6] = mp.mpf(-1)
    if full_physical:
        slope = d/a+extra_slope
        denom = 1+(rs*slope if series else 0)
        if denom == 0: raise DomainError("SingularPhysicalJacobian")
        partial[0] = mp.expm1(u/a)
        partial[1] = -d*u/(a*n)
        partial[2] = -current*slope if series else mp.mpf(0)
        partial[7] = -d*u/(a*t)
        return [x/denom for x in partial]
    # Analytic F_p avoids cancellation when a residual contains currents ~exp(700).
    clamped = not series and not shunt and not -745 < v/a < 700
    if not series and not shunt and v/a in (mp.mpf(-745),mp.mpf(700)):
        raise DomainError("NondifferentiableClampBoundary")
    denom = 1+(rs*d/a if series else 0)
    dd = [d/i0/denom, mp.mpf(0) if clamped else -d*u/(a*n*denom),
          -d*d/(a*denom) if series else mp.mpf(0), mp.mpf(0), mp.mpf(0), mp.mpf(0),
          mp.mpf(0), mp.mpf(0) if clamped else -d*u/(a*t*denom)]
    for j in range(8):
        du = -rs*dd[j]-(d if j==2 else 0) if series else mp.mpf(0)
        partial[j] += dd[j]+extra_slope*du
    return partial
