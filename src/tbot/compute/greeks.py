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

__all__ = ["DEFAULT_RATE", "MIN_T", "MIN_VOL_RESOLUTION", "VEGA_POINT",
           "binomial_put", "bs_delta", "bs_gamma", "bs_price", "bs_vega",
           "bs_vega_per_point", "d1_d2", "implied_vol"]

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


VEGA_POINT = 0.01
"""One volatility *point*, as a fraction of volatility.

The scale factor between the two vega conventions, written once rather than as
a ``/ 100`` typed at each call site. Which convention a number is on cannot be
recovered from the float, and getting it wrong is a 100x error in a figure
nothing downstream range-checks.
"""


def bs_vega(s: float, k: float, t: float, sigma: float, r: float = DEFAULT_RATE) -> float:
    """Vega per share, per **1.00** of volatility. Identical for calls and puts.

    The textbook closed form, ``S * sqrt(T) * phi(d1)``: the derivative of the
    Black-Scholes price with respect to sigma, in the units sigma is actually
    carried in everywhere in this tree -- a fraction, ``0.4325`` for 43.25%.
    Nothing here is scaled, because a derivative that has been quietly divided
    by a hundred is no longer a derivative.

    **Use :func:`bs_vega_per_point` to fill an ``OptionQuote.vega``.** That
    field is the vendor's convention -- per *one volatility point*, a hundredth
    of this -- and the two are indistinguishable once written to a float
    column. Measured against the captured Cboe book of 2026-09-03
    (``tests/fixtures/tsla_chain_20260903.json.gz``, 4,720 rows): across the
    **188** rows within 3% of the $372.805 spot carrying a positive vendor
    vega, from 1 to 834 days to expiry, ``bs_vega`` divided by the published
    figure runs **97.9x to 100.8x, median 99.9x**. The vendor publishes per
    point.

    **The tenor treatment is part of that measurement, not a detail.** Those
    figures are on ``compute.timeto.years_to_expiry`` -- continuous, to the
    16:00 Eastern expiration moment -- which is what this tree prices with.
    Re-measured on WHOLE-DAY tenors the same 188 rows give 82.3x to 100.8x,
    median 99.4x: the conclusion is unchanged, but the low tail is four times
    wider, because a 1-DTE row's vega is acutely tenor-sensitive and a
    whole-day tenor overstates its remaining life by most of a session. An
    earlier revision of this docstring said "98.5x to 100.8x", which is
    neither figure and reproduces from neither treatment; it is corrected
    here and the range is now pinned by
    ``test_a_computed_vega_is_on_the_vendors_per_point_scale``.

    That measurement is the whole reason this function exists in two forms.
    ``docs/PRD-databento-realtime-and-today.md`` T12 specifies "the
    per-1.00-of-vol convention (``attribution.py:148`` multiplies by
    ``iv_out - iv_in`` directly)", and **both halves of that are wrong**:
    ``learning/attribution.py`` multiplies by ``(iv_out - iv_in) * 100.0``,
    which converts a fractional move in implied volatility into points, and is
    therefore correct only for a per-point vega. Building to the PRD as written
    would have put every Nasdaq row's volatility attribution out by 100x, and
    would have stood it in the ``option_book`` parquet beside Cboe's per-point
    column -- two scales in one field, which is the one thing a recorded book
    promises never to be.
    """
    t = max(t, MIN_T)
    d1, _ = d1_d2(s, k, t, sigma, r)
    return s * math.sqrt(t) * _npdf(d1)


def bs_vega_per_point(s: float, k: float, t: float, sigma: float,
                      r: float = DEFAULT_RATE) -> float:
    """Vega per share, per **one volatility point** (0.01 of sigma).

    The convention :attr:`tbot.data.chain.OptionQuote.vega` carries, MEASURED
    against the vendor rather than recalled -- see :func:`bs_vega` -- and the
    convention :func:`tbot.learning.attribution.attribute` consumes, where the
    volatility leg is ``vega * (iv_out - iv_in) * 100.0 * shares``.

    This is the function a chain parser wants. It is separate from
    :func:`bs_vega` rather than a flag on it because a boolean argument with a
    default is exactly how a scale silently becomes whichever one the caller
    forgot to think about.

    **What it returns on a real TSLA book, with the population named.** A
    median vega quoted without an "of what" beside it is the T6 mistake in
    miniature, so: replayed over the bot's own recorded ``option_book`` rows
    for 2026-09-19 (read-only, solved at 4.00%), on the LAST nasdaq snapshot of
    the session it is a median **0.1493** over the 533 RECORDED rows
    (``option_book_min_abs_delta`` 0.02 to 0.70) and a median **0.2245** over
    the 316 rows inside the TRADEABLE band (1-45 DTE, 0.08-0.65 |delta|). Those
    are different numbers for different books, and the second is the one that
    reaches a candidate. Across the session's 38 nasdaq snapshots the traded-
    band median runs 0.2245 to 0.2318 and the recorded-band median 0.1493 to
    0.1601, so neither figure is an artefact of one instant.
    """
    return bs_vega(s, k, t, sigma, r) * VEGA_POINT


MIN_VOL_RESOLUTION = 1e-3
"""The coarsest answer this solver will still call a measurement: 0.1 vol points.

``tol`` is a tolerance on **price**, not on volatility, and the two are the same
thing only where vega is healthy. The band of volatility a price tolerance
cannot distinguish is ``tol / vega``, so on a contract whose vega has collapsed
the bisection accepts the first bracket midpoint it reaches and reports it to
four decimal places. Measured: a $250-strike 1-DTE TSLA call at a spot of
372.805, generated at a true **5%** volatility, solved back to **125.0075%**
under the pre-2026-09-20 solver. Its vega at that true volatility **underflows
to exactly 0.0** per point in float64 -- an earlier draft of this docstring said
1.9e-62 and that figure is withdrawn, it reproduces nothing -- and at the
125.0075% the old solver returned it is **5.0e-10 per point**, five orders of
magnitude under the 1e-5/point this gate demands. Every volatility from 0.01%
up to **151.3%** reproduces that price to within ``tol``; the bracket is not
flat all the way to 500%, where the price is $2.19 higher, so it is the lower
two thirds of the bracket that is indistinguishable, not the whole of it.

A tenth of a volatility point is two orders of magnitude finer than this
solver's own measured disagreement with a vendor -- median |solved - vendor|
**0.0055** of volatility over the 350 traded-band rows of the captured
2026-09-03 Cboe book -- so it refuses nothing the solver was getting right. The
margin is measured rather than assumed: the smallest vega among the **4,094**
rows of that book that solve to anything other than a bracket end is **7.9e-4
per point**, which is 79x the ``tol / MIN_VOL_RESOLUTION`` threshold of 1e-5 per
point, and the smallest over an 8,103-row sample of the bot's own recorded
Nasdaq band is 2.6e-3, which is 260x.
"""


def implied_vol(
    price: float, s: float, k: float, t: float, right: str,
    r: float = DEFAULT_RATE, lo: float = 1e-4, hi: float = 5.0, tol: float = 1e-6,
    vol_resolution: float = MIN_VOL_RESOLUTION,
) -> float | None:
    """Solve for implied volatility by bisection, or ``None``. Never a fabrication.

    Bisection rather than Newton: it cannot diverge on a bad vega, which matters
    for the far out-of-the-money contracts where vega approaches zero.

    **Four refusals, three of which this function used to get wrong while its
    docstring claimed otherwise.** It said it returned ``None`` "when the price
    is outside the no-arbitrage bounds"; it checked only the lower one, checked
    it against the *undiscounted* intrinsic ``max(0, S - K)`` rather than the
    forward intrinsic ``S - K e^{-rT}``, and had no answer at all for a price
    above the bracket -- it fell out of the loop and returned the bracket end,
    ``5.0``, as though 500% volatility had been measured.

    Measured on the captured 2026-09-03 Cboe book (4,720 rows,
    ``tests/fixtures/tsla_chain_20260903.json.gz``): **162 rows** solved to
    exactly ``1.0000000000000002e-04`` and **one** to exactly ``5.0``. Every one
    of the 162 is a deep in-the-money call quoted between its undiscounted and
    its forward intrinsic -- a real and ordinary thing for a discounted claim to
    do -- and the old lower bound could not see it.

    **The money impact is nil, and the first two numbers written here to
    justify that were recalled rather than measured.** They said ``|delta|`` at
    or above **0.98** and gamma at or below **0.0013**. Re-measured row by row
    on the same fixture, through ``parse_cboe`` and both solvers: the 163 rows
    carry a *minimum* vendor ``|delta|`` of **0.9610** -- **12** of them below
    0.98, the lowest being ``TSLA260911C00325000`` at 0.9610,
    ``TSLA260916C00315000`` at 0.9630 and ``TSLA260911C00320000`` at 0.9700 --
    and a *maximum* vendor gamma of **0.0028**, more than double the bound
    claimed, with **5** rows above 0.0013.

    The conclusion survives on the corrected numbers and is stated on them:
    **0** of the 163 fall inside the 0.02-0.70 band the option book records or
    the 0.08-0.65 band a trade is chosen from, because 0.9610 is outside both.
    The margin is 0.9610, not 0.98, so a book band widened past ``|delta|``
    0.9610 would reach this population and a reader must not take 0.98 as the
    headroom. This is a fix to the *evidence*, not to the P&L. On the band that
    does reach a decision the solver was already sound: 350 rows, median
    |solved - vendor| **0.0055** of volatility.

    The refusals, in order:

    0. A non-finite price, spot, strike, tenor or rate is not a quote. The
       four below are comparisons, which NaN answers False to every time, so
       without this one a NaN input was solved to the bracket end, 500%.
       ``test_a_nan_input_was_solved_to_five_hundred_percent_volatility``.
    1. A non-positive price is not a quote.
    2. A price at or below ``bs_price(..., lo)`` -- the floor of the bracket,
       which *is* the forward intrinsic to within the width of ``lo`` -- is
       below the no-arbitrage bound.
    3. A price at or above ``bs_price(..., hi)`` is above it. Both ends are
       checked with one expression each rather than one end with a formula
       retyped from the textbook, which is how the discounting went missing.
    4. A solve whose vega cannot resolve volatility to ``vol_resolution``
       is not a measurement. See :data:`MIN_VOL_RESOLUTION`.

    **The fourth refusal subsumes the other two on every price this tree has
    measured, and it is still not the same statement.** A price outside the
    bracket forces the bisection to an end, where vega has collapsed, so the
    vega gate catches it as well -- on all 163 rows of the captured book, and
    on every synthetic case tried. Checks 2 and 3 say a bracket cannot answer
    outside itself, which is true of the arithmetic whatever the gate is set
    to; check 4 says a number the price cannot resolve is not a measurement,
    which is a judgement about evidence. ``vol_resolution=0.0`` switches the
    judgement off and leaves the arithmetic, which is why it is a named
    argument rather than a constant read from module scope. It does **not**
    reintroduce the 125.0075% answer -- an earlier draft said it did, and that
    is wrong: on that input the mid equals ``bs_price(..., lo)`` to the last
    bit, so refusal 2 fires first whatever the gate is set to. The input on
    which the gate is the *only* refusal is a $300.50-strike 3-DTE call at a
    true 45%, whose price sits 1.5e-7 **above** the bracket floor and which the
    gate-off solver answers **31.259375%** -- fourteen volatility points wrong.
    That is the case
    ``test_a_volatility_the_price_cannot_distinguish_is_not_a_measurement``
    pins, for exactly this reason.
    """
    # Refusal 0, and it must come first: every refusal below is a comparison,
    # and every comparison with NaN is False. A NaN price, spot, strike, tenor
    # or rate walked past all four, the bisection took `low = mid` a hundred
    # times, and this returned 5.0 -- the bracket end, as a measurement.
    # Measured: implied_vol(nan, 370, 375, 0.1, "C") == 5.0, and the same for a
    # NaN spot, strike, tenor or rate. An infinity is no quote either, and a
    # -inf tenor would otherwise be clamped to MIN_T below and solved.
    if not all(math.isfinite(x) for x in (price, s, k, t, r)):
        return None
    t = max(t, MIN_T)
    if price <= 0:
        return None
    # The bracket's own ends, priced. A bisection can only answer inside its
    # bracket, so a price outside it has no answer -- and returning the end it
    # ran into is the fabrication this replaces.
    floor = bs_price(s, k, t, lo, right, r)
    ceiling = bs_price(s, k, t, hi, right, r)
    if price <= floor or price >= ceiling:
        return None
    low, high = lo, hi
    solved: float | None = None
    for _ in range(100):
        mid = 0.5 * (low + high)
        diff = bs_price(s, k, t, mid, right, r) - price
        if abs(diff) < tol:
            solved = mid
            break
        if diff > 0:
            high = mid
        else:
            low = mid
    if solved is None:
        # 100 bisections of [1e-4, 5.0] leave a bracket 5e-30 wide, so this is
        # a converged answer rather than a give-up. It is still put through the
        # vega gate below like any other.
        solved = 0.5 * (low + high)
    if vol_resolution > 0 and bs_vega(s, k, t, solved, r) * vol_resolution < tol:
        return None
    return solved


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
