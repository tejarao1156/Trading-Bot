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

Both directions are pinned, because requirement zero is that a guard must not
refuse a legitimate solve: a finite quote still round-trips to the volatility
it was priced at, to the solver's own tolerance.
"""

from __future__ import annotations

import datetime as dt
import math

import pytest

from tbot.compute.greeks import bs_price, implied_vol
from tbot.data.nasdaq_chain import parse_nasdaq

NAN = float("nan")
INF = float("inf")

S, K, T, R, SIGMA = 370.0, 375.0, 0.1, 0.04, 0.45
PRICE = bs_price(S, K, T, SIGMA, "C", R)


@pytest.mark.parametrize("field", ["price", "s", "k", "t", "r"])
@pytest.mark.parametrize("bad", [NAN, INF, -INF], ids=["nan", "inf", "-inf"])
@pytest.mark.parametrize("right", ["C", "P"])
def test_a_nan_input_was_solved_to_five_hundred_percent_volatility(field, bad, right):
    """A non-finite input is no quote at all. The answer is ``None``, never the bracket end."""
    args = {"price": bs_price(S, K, T, SIGMA, right, R), "s": S, "k": K, "t": T, "r": R}
    args[field] = bad
    solved = implied_vol(args["price"], args["s"], args["k"], args["t"], right, args["r"])
    assert solved is None, (
        f"implied_vol with {field}={bad} returned {solved!r}; a non-finite input "
        f"was solved as though volatility had been measured")


@pytest.mark.parametrize("right", ["C", "P"])
def test_a_finite_quote_still_solves_to_the_volatility_it_was_priced_at(right):
    """The other direction: the guard refuses nothing a finite quote can answer."""
    price = bs_price(S, K, T, SIGMA, right, R)
    solved = implied_vol(price, S, K, T, right, R)
    assert solved is not None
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


def _parse(spot: float):
    return parse_nasdaq(_payload(), symbol="TSLA", ingest_ts=INGEST,
                        spot=spot, asof=ASOF, r=0.04)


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


def test_a_finite_spot_still_solves_every_nasdaq_row():
    """The other direction: the same payload at the captured spot is fully solved."""
    snap = _parse(368.23)
    assert len(snap.quotes) == 2
    for q in snap.quotes:
        assert q.iv_known and q.vega_known
        assert 0.05 < q.iv < 2.0
        assert math.isfinite(q.gamma) and q.gamma > 0
