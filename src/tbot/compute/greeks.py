"""Black-Scholes pricing and greeks.

TSLA pays no dividend, so a call is never rationally exercised early and the
European formula is exact for calls. Puts carry an early-exercise premium; the
binomial routine here is used where that matters.

Time to expiry is floored at ``MIN_T``, one hour, purely as a **numerical guard**
against division by zero in the final moments of a contract's life.

That is deliberately not a modelling decision. How much weight a near-expiry
contract should carry is a judgement that belongs to the caller, because it
visibly changes downstream results: on the 2026-09-03 TSLA book the gamma flip
level moves by more than a dollar depending on the convention chosen. See
``tbot.compute.gex.MIN_DTE_DAYS`` and ``flip_sensitivity``. Mixing the two
concerns here would silently override the caller's choice, which is exactly the
bug this docstring exists to prevent.
"""

from __future__ import annotations

import math

__all__ = ["MIN_T", "binomial_put", "bs_delta", "bs_gamma", "bs_price", "d1_d2", "implied_vol"]

MIN_T = 1.0 / (365.0 * 24.0)   # one hour: a division guard, not a model choice
_SQRT_2PI = math.sqrt(2.0 * math.pi)


def _npdf(x: float) -> float:
    return math.exp(-0.5 * x * x) / _SQRT_2PI


def _ncdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def d1_d2(s: float, k: float, t: float, sigma: float, r: float = 0.04) -> tuple[float, float]:
    t = max(t, MIN_T)
    if s <= 0 or k <= 0 or sigma <= 0:
        raise ValueError("spot, strike and sigma must be positive")
    vt = sigma * math.sqrt(t)
    d1 = (math.log(s / k) + (r + 0.5 * sigma * sigma) * t) / vt
    return d1, d1 - vt


def bs_price(s: float, k: float, t: float, sigma: float, right: str, r: float = 0.04) -> float:
    t = max(t, MIN_T)
    d1, d2 = d1_d2(s, k, t, sigma, r)
    disc = math.exp(-r * t)
    if right.upper() == "C":
        return s * _ncdf(d1) - k * disc * _ncdf(d2)
    return k * disc * _ncdf(-d2) - s * _ncdf(-d1)


def bs_delta(s: float, k: float, t: float, sigma: float, right: str, r: float = 0.04) -> float:
    d1, _ = d1_d2(s, k, max(t, MIN_T), sigma, r)
    return _ncdf(d1) if right.upper() == "C" else _ncdf(d1) - 1.0


def bs_gamma(s: float, k: float, t: float, sigma: float, r: float = 0.04) -> float:
    """Gamma per share. Identical for calls and puts."""
    t = max(t, MIN_T)
    d1, _ = d1_d2(s, k, t, sigma, r)
    return _npdf(d1) / (s * sigma * math.sqrt(t))


def implied_vol(
    price: float, s: float, k: float, t: float, right: str,
    r: float = 0.04, lo: float = 1e-4, hi: float = 5.0, tol: float = 1e-6,
) -> float | None:
    """Solve for implied volatility by bisection.

    Bisection rather than Newton: it cannot diverge on a bad vega, which matters
    for the far out-of-the-money contracts where vega approaches zero. Returns
    ``None`` when the price is outside the no-arbitrage bounds, rather than
    returning a fabricated number.
    """
    t = max(t, MIN_T)
    if price <= 0:
        return None
    intrinsic = max(0.0, (s - k) if right.upper() == "C" else (k - s))
    if price < intrinsic - tol:
        return None
    for _ in range(100):
        mid = 0.5 * (lo + hi)
        diff = bs_price(s, k, t, mid, right, r) - price
        if abs(diff) < tol:
            return mid
        if diff > 0:
            hi = mid
        else:
            lo = mid
    return 0.5 * (lo + hi)


def binomial_put(
    s: float, k: float, t: float, sigma: float, r: float = 0.04, steps: int = 301
) -> float:
    """American put via Cox-Ross-Rubinstein.

    An odd step count is used deliberately: even counts oscillate around the true
    value as the strike falls between nodes.
    """
    t = max(t, MIN_T)
    dt_ = t / steps
    u = math.exp(sigma * math.sqrt(dt_))
    d = 1.0 / u
    disc = math.exp(-r * dt_)
    p = (math.exp(r * dt_) - d) / (u - d)
    if not (0.0 < p < 1.0):
        return bs_price(s, k, t, sigma, "P", r)

    values = [max(0.0, k - s * (u ** (steps - 2 * i))) for i in range(steps + 1)]
    for step in range(steps - 1, -1, -1):
        for i in range(step + 1):
            cont = disc * (p * values[i] + (1.0 - p) * values[i + 1])
            node = s * (u ** (step - 2 * i))
            values[i] = max(cont, k - node)   # early exercise
    return values[0]
