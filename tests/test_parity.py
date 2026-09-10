"""The spot the chain already contains, read back out of its own quotes."""
import datetime as dt
import math

import pytest

from tbot.compute.parity import MIN_PAIRS, implied_spot
from tbot.data.chain import OptionQuote
from tbot.data.rates import current_rate
from tbot.market_calendar import ET

NOW = dt.datetime(2026, 9, 8, 15, 0, tzinfo=ET)
EXPIRY = dt.date(2026, 10, 16)
R = 0.0383
"""The one-month rate on 2026-09-03, which ``implied_spot`` used to hard-code.

Kept only as a fixture knob for the mismatch test below. The pairs are now
built at whatever rate the module itself will read, because a fixture that
discounts at a different rate from the code under test is measuring the gap
between them and calling it parity.
"""


def _pair(strike, spot, *, expiry=EXPIRY, spread=0.02, call_edge=0.0, r=None):
    """A call and a put priced to satisfy parity exactly at ``spot``.

    Only the difference C - P matters, so the level is arbitrary: what is
    constructed is a pair whose difference encodes the spot.
    """
    from tbot.compute.timeto import years_to_expiry

    t = years_to_expiry(NOW, expiry)
    rate = current_rate(t, now=NOW) if r is None else r
    diff = spot - strike * math.exp(-rate * t)
    call_mid, put_mid = 20.0 + diff / 2 + call_edge, 20.0 - diff / 2
    out = []
    for right, mid in (("C", call_mid), ("P", put_mid)):
        out.append(OptionQuote(
            occ_symbol=f"TSLA{expiry:%y%m%d}{right}{int(strike*1000):08d}",
            root="TSLA", expiry=expiry, right=right, strike=strike,
            bid=mid - spread / 2, ask=mid + spread / 2, bid_size=10,
            ask_size=10, last=mid, volume=100, open_interest=100, iv=0.45,
            delta=0.5 if right == "C" else -0.5, gamma=0.01, theta=-0.2,
            vega=0.2))
    return out


def _chain(spot, n=20, **kw):
    quotes = []
    for i in range(n):
        quotes += _pair(round(spot + (i - n // 2) * 2.5, 2), spot, **kw)
    return quotes


def test_the_chain_prices_its_own_underlying():
    """Parity is an arbitrage identity, so this is recovery, not estimation."""
    assert implied_spot(_chain(365.40), NOW, reference=365.0) == \
        pytest.approx(365.40, abs=0.01)


def test_discounting_at_a_different_rate_from_the_market_shifts_the_estimate():
    """EC-RATES-MISMATCH. The rate that discounts a pair must be the rate the
    market used, and ``implied_spot`` carried a literal ``0.0383`` -- the
    one-month rate as it stood on 2026-09-03 -- while everything around it
    priced at 4.00%.

    Read a chain that genuinely discounts at 3.83% with a 4.00% assumption and
    the recovered spot comes back low, by ``K * T * dr`` at a six-week tenor:
    about seven cents on a $365 underlying. Small, one-directional, permanent,
    and invisible without a test that pins the two rates to each other -- which
    is what this is.
    """
    quotes = _chain(365.40, n=20, r=R)
    honest = implied_spot(quotes, NOW, reference=365.0, r=R)
    assert honest == pytest.approx(365.40, abs=0.01)
    mismatched = implied_spot(quotes, NOW, reference=365.0, r=0.04)
    assert 0.03 < honest - mismatched < 0.12, honest - mismatched


def test_the_answer_does_not_depend_on_the_seed_it_was_given():
    """The reference only chooses which strikes to look at.

    That property is what makes this usable where the seed is a stale
    five-minute bar: a fixed narrow window would fail exactly when the seed is
    worst, which is when the estimate is most needed. Measured on a live chain,
    a $60 error in the seed moved the answer by $0.28.
    """
    quotes = _chain(365.40, n=40)
    answers = [implied_spot(quotes, NOW, reference=r)
               for r in (300.0, 340.0, 365.0, 400.0, 430.0)]
    assert all(a is not None for a in answers)
    assert max(answers) - min(answers) < 0.05, answers


def test_one_crossed_quote_does_not_move_the_answer():
    """The median, never the mean. A chain always has some bad pairs."""
    quotes = _chain(365.40, n=20)
    # One pair mispriced by $50 on the call side.
    quotes += _pair(365.0, 365.40, call_edge=50.0)
    assert implied_spot(quotes, NOW, reference=365.0) == \
        pytest.approx(365.40, abs=0.05)


def test_too_few_pairs_is_a_refusal_and_never_a_guess():
    """A spot invented from thin quotes would mis-solve every greek.

    That is the failure this module exists to prevent, so it must not be
    relocated into the module itself.
    """
    thin = _chain(365.40, n=(MIN_PAIRS - 1) // 1)[: 2 * (MIN_PAIRS - 1)]
    assert implied_spot(thin, NOW, reference=365.0) is None
    assert implied_spot([], NOW, reference=365.0) is None


def test_an_unpaired_strike_contributes_nothing():
    """Parity needs both sides. A call with no put says nothing about spot."""
    calls_only = [q for q in _chain(365.40, n=20) if q.right == "C"]
    assert implied_spot(calls_only, NOW, reference=365.0) is None


@pytest.mark.parametrize("bid,ask", [
    (0.0, 0.0),        # no market at all
    (0.0, 0.30),       # one-sided: an offer with no bid
    (0.40, 0.30),      # crossed
    (float("nan"), 0.30),
])
def test_a_quote_with_no_mid_is_skipped_rather_than_read_as_zero(bid, ask):
    """Unknown is not zero, and a zero mid here would drag the median.

    `OptionQuote.mid` already refuses to build a price from a one-sided or
    crossed quote -- a mid from those is a phantom -- and this must inherit that
    rather than reimplement it.
    """
    quotes = _chain(365.40, n=20)
    broken = OptionQuote(
        occ_symbol="TSLA261016P00365000", root="TSLA", expiry=EXPIRY,
        right="P", strike=365.0, bid=bid, ask=ask, bid_size=1,
        ask_size=1, last=None, volume=0, open_interest=0, iv=0.0,
        delta=0.0, gamma=0.0, theta=0.0, vega=0.0)
    assert broken.mid is None, "the fixture is not testing what it claims"
    assert implied_spot([*quotes, broken], NOW, reference=365.0) == \
        pytest.approx(365.40, abs=0.05)


def test_a_long_dated_pair_is_left_out():
    """Beyond the front months the discount factor carries its own error, and
    the quotes are wider anyway."""
    far = dt.date(2028, 1, 21)
    only_far = _chain(365.40, n=20, expiry=far)
    assert implied_spot(only_far, NOW, reference=365.0) is None
