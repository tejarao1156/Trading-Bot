"""A NaN handed to ``implied_vol`` came back as 500% volatility, measured.

Every refusal in ``implied_vol`` was written as a comparison -- ``price <= 0``,
``price <= floor or price >= ceiling``, ``bs_vega * resolution < tol`` -- and
every comparison with NaN is False. So a NaN price, spot, strike, tenor or rate
walked past all four, the bisection took ``low = mid`` a hundred times and
converged on the top of the bracket, and the function returned ``5.0``: the
exact fabrication its docstring says it never returns. Run before the fix::

    implied_vol(nan, 370, 375, 0.1, "C")   -> 5.0
    implied_vol(5.0, nan, 375, 0.1, "C")   -> 5.0
    implied_vol(5.0, 370, 375, nan, "C")   -> 5.0

Downstream, ``nasdaq_chain._build`` writes that number as ``iv`` with
``iv_known=True`` beside it, and the repricer puts it on the volatility
surface. ``parse_nasdaq`` takes ``spot`` from its caller, so a NaN spot is the
live way in: every quoted row came out "known" at 500% volatility.

**Every case below is one the unguarded function got wrong**, and the wrong
answer it gave is written beside it. That is deliberate. An earlier revision
parametrised the whole price/s/k/t/r x NaN/+inf/-inf x C/P matrix, and eleven
of its items passed with the guard deleted, because refusals 1-3 already
answered ``None`` for them: an infinite price is at or above the ceiling, a
``-inf`` price is non-positive, an infinite rate collapses floor and ceiling
together, and an infinite call spot prices the floor at infinity. Those items
pinned the older refusals, not this one, so they are not here. Measured on the
unguarded code, both rights, at ``T`` and at ``MIN_T``: ``+/-inf`` price,
``+/-inf`` rate and ``+inf`` call spot all return ``None``.

The ``-inf`` tenor was in that decorative set only because of the price it was
handed. ``t = max(t, MIN_T)`` turns ``-inf`` into one hour, and a price struck
at 0.1 years is above the one-hour ceiling, so refusal 3 caught it by accident.
Priced at one hour, the unguarded solver answers ``0.44999...`` -- a real-
looking volatility for a contract with minus infinity years to run. That is
the case the guard's comment names, and it is now pinned with the price that
exposes it.

Requirement zero is pinned the other way: a guard that refused a legitimate
solve would degrade the app. Those tests are mutation-proven against the
over-strict guards someone would plausibly write instead -- ``x > 0`` (which
refuses a zero or negative rate and a zero tenor) and ``x >= 0`` (which refuses
a negative rate) -- and against a guard that refuses everything.
"""

from __future__ import annotations

import datetime as dt
import math

import pytest

from tbot.compute.greeks import MIN_T, bs_price, implied_vol
from tbot.data.nasdaq_chain import parse_nasdaq

NAN = float("nan")
INF = float("inf")

S, K, T, R, SIGMA = 370.0, 375.0, 0.1, 0.04, 0.45

# (field, bad value, tenor the base price is struck at, what the unguarded code did)
_DEFECT_CASES = [
    *[(field, NAN, T, "5.0 for both rights") for field in ("price", "s", "k", "t", "r")],
    ("t", INF, T, "5.0 for both rights"),
    ("k", INF, T, "ValueError out of d1_d2"),
    ("s", -INF, T, "ValueError out of d1_d2"),
    ("k", -INF, T, "ValueError out of d1_d2"),
    ("t", -INF, MIN_T, "0.4499964 for both rights: clamped to one hour and solved"),
]
_DEFECT_IDS = [f"{'nan' if math.isnan(bad) else ('inf' if bad > 0 else '-inf')}-{field}"
               for field, bad, _, _ in _DEFECT_CASES]


def _solve_with(field: str, bad: float, priced_at: float, right: str) -> float | None:
    args = {"price": bs_price(S, K, priced_at, SIGMA, right, R),
            "s": S, "k": K, "t": priced_at, "r": R}
    args[field] = bad
    return implied_vol(args["price"], args["s"], args["k"], args["t"], right, args["r"])


@pytest.mark.parametrize(("field", "bad", "priced_at", "unguarded"), _DEFECT_CASES, ids=_DEFECT_IDS)
@pytest.mark.parametrize("right", ["C", "P"])
def test_a_nan_input_was_solved_to_five_hundred_percent_volatility(
        field, bad, priced_at, unguarded, right):
    """A non-finite input is no quote at all. The answer is ``None``, never a number and never a raise."""
    solved = _solve_with(field, bad, priced_at, right)
    assert solved is None, (
        f"implied_vol with {field}={bad} returned {solved!r} (unguarded: {unguarded}); "
        f"a non-finite input was solved as though volatility had been measured")


def test_an_infinite_put_spot_was_solved_to_five_hundred_percent_volatility():
    """The one right-specific case: an infinite spot prices a put at ``inf * 0``, NaN.

    A call's floor is infinite there and refusal 2 catches it, so only the put
    reaches the bisection. Unguarded, it answered 5.0.
    """
    assert _solve_with("s", INF, T, "P") is None


# --- requirement zero: the guard refuses nothing a finite quote can answer ---

_LEGITIMATE = [
    pytest.param(T, R, id="t0.1-r0.04"),
    pytest.param(T, 0.0, id="t0.1-r0"),        # a zero rate is a rate
    pytest.param(T, -0.005, id="t0.1-r-0.005"),  # so is a negative one
    pytest.param(0.0, R, id="t0-r0.04"),        # expiry instant: clamped to MIN_T, as before
]


@pytest.mark.parametrize(("tenor", "rate"), _LEGITIMATE)
@pytest.mark.parametrize("right", ["C", "P"])
def test_a_finite_quote_still_solves_to_the_volatility_it_was_priced_at(right, tenor, rate):
    """The other direction: a finite quote round-trips to the volatility it was priced at.

    Zero and negative rates and a zero tenor are included because they are
    finite and were solved before the guard; an over-strict guard written as
    ``x > 0`` or ``x >= 0`` would refuse them and fail here.
    """
    price = bs_price(S, K, tenor, SIGMA, right, rate)
    solved = implied_vol(price, S, K, tenor, right, rate)
    assert solved is not None, f"a finite {right} quote at t={tenor}, r={rate} was refused"
    assert solved == pytest.approx(SIGMA, abs=1e-4)


INGEST = dt.datetime(2026, 9, 9, 14, 31, tzinfo=dt.UTC)
ASOF = dt.date(2026, 9, 9)


def _payload() -> dict:
    """One strike row from the 2026-09-09 capture, as `test_rates.py` builds it."""
    row = {
        "expirygroup": "", "expiryDate": "Oct 16",
        "c_Last": "9.70", "c_Change": "4.63", "c_Bid": "9.60", "c_Ask": "9.80",
        "c_Volume": "19315", "c_Openinterest": "10604", "c_colour": False,
        "strike": "370.00",
        "p_Last": "11.15", "p_Change": "-9.55", "p_Bid": "11.05",
        "p_Ask": "11.15", "p_Volume": "2390", "p_Openinterest": "4482",
        "p_colour": True,
        "drillDownURL": ("/market-activity/stocks/tsla/option-chain/"
                         "call-put-options/tsla--261016c00370000"),
    }
    return {"data": {"totalRecord": 1,
                     "lastTrade": "LAST TRADE: $368.16 (AS OF SEP 8, 2026)",
                     "table": {"rows": [row]}}}


def _parse(spot: float, r: float = 0.04):
    return parse_nasdaq(_payload(), symbol="TSLA", ingest_ts=INGEST,
                        spot=spot, asof=ASOF, r=r)


def test_a_nan_spot_gave_every_nasdaq_row_a_known_five_hundred_percent_volatility():
    """The consumer: a NaN spot must leave every row's volatility unknown, not invented."""
    snap = _parse(NAN)
    assert snap.quotes, "the quotes themselves are real and are still kept"
    for q in snap.quotes:
        assert not q.iv_known, f"{q.occ_symbol} iv={q.iv} marked known on a NaN spot"
        assert q.iv != 5.0
        assert not q.vega_known
        # The placeholders are the documented conservative zeros, flagged unknown.
        assert q.gamma == 0.0 and q.delta == 0.0


@pytest.mark.parametrize("rate", [0.04, 0.0], ids=["r0.04", "r0"])
def test_a_finite_spot_still_solves_every_nasdaq_row(rate):
    """The other direction: the same payload at the captured spot is fully solved.

    Run at a zero caller rate as well, which is finite and was solved before
    the guard, so an over-strict ``x > 0`` guard fails here at the consumer.
    """
    snap = _parse(368.23, rate)
    assert len(snap.quotes) == 2
    for q in snap.quotes:
        assert q.iv_known and q.vega_known, f"{q.occ_symbol} unsolved at r={rate}"
        assert 0.05 < q.iv < 2.0
        assert math.isfinite(q.gamma) and q.gamma > 0
