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

The same reasoning applies to the rate. These functions stay pure: ``r``
defaults to :data:`DEFAULT_RATE`, the one documented constant, and never
reaches out for a live curve on its own. Deciding *which* rate a book is priced
at is the caller's judgement, and it is made once per snapshot by ``repricer``,
``gex``, ``parity`` and the chain parsers through
:func:`tbot.data.rates.rate_basis`. What is fixed here is that the constant is
written once rather than retyped: seven copies of the literal ``0.04`` are how
a measured curve ends up ignored by every pricing call in the system.

The constant lives *here*, in the leaf, and ``tbot.data.rates`` re-exports it.
It was the other way round for one revision, which made ``import
tbot.compute.greeks`` -- pure arithmetic, no I/O -- pull in ``httpx``,
``pandas`` and the exchange calendar for the sake of one float, and pointed the
dependency from the module that cannot fail at the module that talks to the
internet.
"""

from __future__ import annotations

import math

__all__ = ["DEFAULT_RATE", "MIN_T", "binomial_put", "bs_delta", "bs_gamma",
           "bs_price", "d1_d2", "implied_vol"]

DEFAULT_RATE = 0.04
"""The rate to price at when no measured curve is available. Stated, not silent.

It is a placeholder, and it is **not** the conservative side. Measured on this
book -- 372.80 spot, 375 strike, 43 days, 44.5% implied -- a call is worth
$22.4895 at 4.00% and $22.4505 at the 3.81% one-month rate published
2026-09-09. A higher rate raises a call's fair value, so falling back to this
constant makes the offer look *cheaper* than the measured curve says it is, and
this bot buys. The size of that bias is 3.9 cents a contract against $15-46 of
round-trip friction, which is why the constant is acceptable at all; the
direction is recorded here so nobody re-derives it backwards.
"""

MIN_T = 1.0 / (365.0 * 24.0)   # one hour: a division guard, not a model choice
_SQRT_2PI = math.sqrt(2.0 * math.pi)


def _is_call(right: str) -> bool:
    """``True`` for a call, ``False`` for a put, and an error for anything else.

    This used to be ``right.upper() == "C"`` written inline in three places,
    which meant every string that was not a call silently *became a put*.
    ``"call"`` was priced as a put during the 2026-09-14 freshmark
    investigation and returned a confident wrong number -- on the reconstructed
    TSLA $365 call it answers $7.1577 instead of $7.9376, **$78 a contract**,
    with nothing anywhere saying a different contract had been priced. That gap
    is the near-the-money one; it widens to the whole of put-call parity away
    from the strike.

    Every caller in this repository passes ``"C"`` or ``"P"``: ``OptionQuote``
    documents its ``right`` as ``"C" | "P"``, both chain parsers build quotes
    from those literals (``nasdaq_chain.py:317``, ``yahoo_chain.py:137``),
    ``option_backtest`` assigns them the same way and ``repricer`` forwards
    ``quote.right``. So this narrows nothing that was working; it only refuses
    to guess. A raise is the right answer rather than a default because there
    is no conservative side: a call and a put are opposite bets, and silently
    delivering the wrong one is not a smaller error than stopping.
    """
    side = right.upper() if isinstance(right, str) else right
    if side == "C":
        return True
    if side == "P":
        return False
    raise ValueError(f"right must be 'C' or 'P', not {right!r}")


def _npdf(x: float) -> float:
    return math.exp(-0.5 * x * x) / _SQRT_2PI


def _ncdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def d1_d2(s: float, k: float, t: float, sigma: float, r: float = DEFAULT_RATE) -> tuple[float, float]:
    t = max(t, MIN_T)
    if s <= 0 or k <= 0 or sigma <= 0:
        raise ValueError("spot, strike and sigma must be positive")
    vt = sigma * math.sqrt(t)
    d1 = (math.log(s / k) + (r + 0.5 * sigma * sigma) * t) / vt
    return d1, d1 - vt


def bs_price(s: float, k: float, t: float, sigma: float, right: str, r: float = DEFAULT_RATE) -> float:
    t = max(t, MIN_T)
    d1, d2 = d1_d2(s, k, t, sigma, r)
    disc = math.exp(-r * t)
    if _is_call(right):
        return s * _ncdf(d1) - k * disc * _ncdf(d2)
    return k * disc * _ncdf(-d2) - s * _ncdf(-d1)


def bs_delta(s: float, k: float, t: float, sigma: float, right: str, r: float = DEFAULT_RATE) -> float:
    d1, _ = d1_d2(s, k, max(t, MIN_T), sigma, r)
    return _ncdf(d1) if _is_call(right) else _ncdf(d1) - 1.0


def bs_gamma(s: float, k: float, t: float, sigma: float, r: float = DEFAULT_RATE) -> float:
    """Gamma per share. Identical for calls and puts."""
    t = max(t, MIN_T)
    d1, _ = d1_d2(s, k, t, sigma, r)
    return _npdf(d1) / (s * sigma * math.sqrt(t))


def implied_vol(
    price: float, s: float, k: float, t: float, right: str,
    r: float = DEFAULT_RATE, lo: float = 1e-4, hi: float = 5.0, tol: float = 1e-6,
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
    intrinsic = max(0.0, (s - k) if _is_call(right) else (k - s))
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
    s: float, k: float, t: float, sigma: float, r: float = DEFAULT_RATE, steps: int = 301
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
