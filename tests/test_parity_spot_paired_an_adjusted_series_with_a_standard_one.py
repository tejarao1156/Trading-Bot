"""W3-4: parity read the spot out of adjusted-deliverable series too.

``implied_spot`` keyed its pairs on ``(expiry, strike)`` alone. An adjusted
series -- a non-alphabetic root such as ``TSLA1``, whose deliverable is not 100
shares -- quoted at the same expiry and strike as the standard one therefore
overwrote the standard mid, or supplied the other side of a standard pair. Its
``C - P`` encodes the value of a different deliverable, so the pair it produces
is not a reading of the underlying at all.

Every other reader of the book already refuses these: the repricer, the
volatility surface, the opening drive, the option book and the broker all gate
on ``OptionQuote.is_standard``. Parity did not, and parity's answer is the
most consequential number of the lot: ``NasdaqChainClient.fetch`` re-solves
every implied volatility and every greek in the snapshot at it, and the only
check on it is a 5% band. The audit reported a synthetic adjusted series
moving a $370 spot to $355.53, a 3.9% error that passes that band; that figure
was not re-run here.

These fixtures price the adjusted series so that its own ``C - P`` implies
$351.15 -- 3.9% under the true $365.40, the audit's reported error. Before the
fix the mixed book below returned 351.1494.
"""
import datetime as dt
import math

import pytest

from tbot.compute.parity import MIN_PAIRS, implied_spot
from tbot.compute.timeto import years_to_expiry
from tbot.data.chain import OptionQuote
from tbot.data.rates import current_rate
from tbot.market_calendar import ET

NOW = dt.datetime(2026, 9, 8, 15, 0, tzinfo=ET)
EXPIRY = dt.date(2026, 10, 16)
TRUE_SPOT = 365.40
ADJUSTED_READING = TRUE_SPOT * (1 - 0.039)
"""What an adjusted series' own parity implies: not the underlying's price."""


def _quote(root, right, strike, mid):
    return OptionQuote(
        occ_symbol=f"{root}{EXPIRY:%y%m%d}{right}{int(strike * 1000):08d}",
        root=root, expiry=EXPIRY, right=right, strike=strike,
        bid=mid - 0.01, ask=mid + 0.01, bid_size=10, ask_size=10, last=mid,
        volume=100, open_interest=100, iv=0.45,
        delta=0.5 if right == "C" else -0.5, gamma=0.01, theta=-0.2, vega=0.2)


def _series(root, implied, *, n=20, rights=("C", "P")):
    """``n`` strikes around the money whose ``C - P`` encodes ``implied``."""
    t = years_to_expiry(NOW, EXPIRY)
    rate = current_rate(t, now=NOW)
    out = []
    for i in range(n):
        strike = round(TRUE_SPOT + (i - n // 2) * 2.5, 2)
        diff = implied - strike * math.exp(-rate * t)
        mids = {"C": 30.0 + diff / 2, "P": 30.0 - diff / 2}
        out += [_quote(root, right, strike, mids[right]) for right in rights]
    return out


def test_an_adjusted_series_listed_after_the_standard_one_overwrote_its_mids():
    """The dict kept the last quote seen at each (expiry, strike, right).

    With the adjusted series after the standard one in the book, every
    standard mid was replaced and the estimate was the adjusted series'
    reading of a different deliverable.
    """
    book = _series("TSLA", TRUE_SPOT) + _series("TSLA1", ADJUSTED_READING)
    assert all(not q.is_standard for q in book if q.root == "TSLA1"), \
        "the fixture is not testing what it claims"
    assert implied_spot(book, NOW, reference=365.0) == \
        pytest.approx(TRUE_SPOT, abs=0.01)


def test_an_adjusted_put_completed_a_standard_call_into_a_cross_series_pair():
    """Cross-pairing: a standard call and an adjusted put at one strike.

    Only adjusted puts are listed, after the standard ones, so every standard
    call survives and is paired with an adjusted put: each pair is half one
    series and half another, and reads nothing real.
    """
    book = (_series("TSLA", TRUE_SPOT, rights=("C",))
            + _series("TSLA", TRUE_SPOT, rights=("P",))
            + _series("TSLA1", ADJUSTED_READING, rights=("P",)))
    assert implied_spot(book, NOW, reference=365.0) == \
        pytest.approx(TRUE_SPOT, abs=0.01)


def test_a_book_of_only_adjusted_series_is_a_refusal_not_a_spot():
    """No standard pair means no reading of the underlying.

    ``None`` makes the caller keep its supplied spot, which is the documented
    refusal path, rather than re-solve the book at a different deliverable's
    value.
    """
    assert implied_spot(_series("TSLA1", ADJUSTED_READING), NOW,
                        reference=365.0) is None


def test_the_filter_does_not_cost_a_standard_book_its_estimate():
    """Requirement zero, the other direction: a clean standard book, at the
    pair floor exactly and mixed with adjusted noise, still answers."""
    book = (_series("TSLA", TRUE_SPOT, n=MIN_PAIRS)
            + _series("TSLA1", ADJUSTED_READING, n=MIN_PAIRS))
    assert implied_spot(book, NOW, reference=365.0) == \
        pytest.approx(TRUE_SPOT, abs=0.01)
    assert implied_spot(_series("TSLA", TRUE_SPOT, n=MIN_PAIRS), NOW,
                        reference=365.0) == pytest.approx(TRUE_SPOT, abs=0.01)
