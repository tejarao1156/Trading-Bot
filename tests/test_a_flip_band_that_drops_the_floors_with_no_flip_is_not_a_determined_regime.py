"""Floors that find no flip are evidence, not blanks to filter out.

``read_gamma_regime`` asks four near-expiry conventions where the flip is and
reads the band they span. A convention whose profile never crosses zero inside
the +/-12% grid returned ``None``, and the ``None`` values were filtered out
before ``min``/``max``. So "three of four conventions find no flip" read as a
tight, determined band made of the one that did -- and nothing recorded how many
were dropped.

A profile with no crossing is one-signed across the whole grid, which is a
reading of the regime at spot in its own right. When that reading contradicts
the band, the conventions disagree and the regime is undetermined. Before this,
the contradicted case published a determined ``positive`` that, agreeing with a
positive net GEX, charged ``GAMMA_DAMPED_FACTOR`` (0.90) in ``score_contract``.

The other direction is requirement zero: when the one-signed floors *agree*
with the band, the regime stands -- a negative-gamma read must not be downgraded
into a refusal of the lab's negative-gamma book -- and the dropped floors are
now named on the reading rather than silently discarded.
"""

from __future__ import annotations

import datetime as dt

import pytest

import tbot.compute.gex as gex
from tbot.compute.decision import GAMMA_DAMPED_FACTOR, _gamma_factor
from tbot.compute.gex import MIN_DTE_DAYS, GammaRegime, read_gamma_regime
from tbot.data.chain import ChainSnapshot, OptionQuote

SPOT = 353.0
EXPIRY = dt.date(2026, 9, 18)
TS = dt.datetime(2026, 9, 4, 15, 0, tzinfo=dt.UTC)
ASOF = dt.date(2026, 9, 4)
CROSSING_FLOOR = 2.0
NO_FLIP_FLOORS = (0.5, 1.0, MIN_DTE_DAYS)


def _call_book() -> ChainSnapshot:
    """Calls only, so net GEX is positive and agrees with a positive regime."""
    quotes = [
        OptionQuote(
            occ_symbol=f"TSLA{EXPIRY:%y%m%d}C{int(k * 1000):08d}", root="TSLA",
            expiry=EXPIRY, right="C", strike=k, bid=1.0, ask=1.1, bid_size=10,
            ask_size=10, last=1.05, volume=100, open_interest=1000, iv=0.45,
            delta=0.4, gamma=0.01, theta=-0.5, vega=0.2,
        )
        for k in (340.0, 350.0, 360.0)
    ]
    return ChainSnapshot(source="cboe_delayed", snapshot_ts=TS, ingest_ts=TS,
                         spot=SPOT, quotes=quotes)


def _profiles(monkeypatch, *, flip: float, elsewhere: float) -> None:
    """One floor crosses at ``flip``; every other floor is one-signed."""
    def fake(snap, asof, *, span=0.12, points=25, min_dte_days=MIN_DTE_DAYS, **_):
        grid = [snap.spot * (1 - span + 2 * span * i / (points - 1)) for i in range(points)]
        if min_dte_days == CROSSING_FLOOR:
            return [(s, s - flip) for s in grid]
        return [(s, elsewhere) for s in grid]
    monkeypatch.setattr(gex, "gamma_profile", fake)


def test_a_flip_band_that_drops_the_floors_with_no_flip_is_not_a_determined_regime(
        monkeypatch):
    # Under 2.0 days the flip is $340, below spot: positive. Under the other
    # three the book is negative across the whole +/-12% grid: negative at spot.
    _profiles(monkeypatch, flip=340.0, elsewhere=-1.0)
    read = read_gamma_regime(_call_book(), ASOF)

    assert read.net_gex > 0, "precondition: net GEX would agree with 'positive'"
    assert read.regime is GammaRegime.UNKNOWN
    assert not read.is_certain
    assert read.no_flip_floors == NO_FLIP_FLOORS
    assert "disagree" in read.describe()
    factor, _ = _gamma_factor(read)
    assert factor == 1.0, "a contradicted regime must not be charged the damping factor"


def test_floors_with_no_flip_that_agree_leave_a_positive_regime_standing(monkeypatch):
    _profiles(monkeypatch, flip=340.0, elsewhere=+1.0)
    read = read_gamma_regime(_call_book(), ASOF)

    assert read.regime is GammaRegime.POSITIVE
    assert read.flip == pytest.approx(340.0)
    assert read.no_flip_floors == NO_FLIP_FLOORS
    assert "no flip in range under 3 of 4" in read.describe()
    factor, _ = _gamma_factor(read)
    assert factor == GAMMA_DAMPED_FACTOR


def test_floors_with_no_flip_that_agree_leave_a_negative_regime_standing(monkeypatch):
    """The lab's negative-gamma book reads this; it must not be refused."""
    _profiles(monkeypatch, flip=360.0, elsewhere=-1.0)
    read = read_gamma_regime(_call_book(), ASOF)

    assert read.regime is GammaRegime.NEGATIVE
    assert read.flip == pytest.approx(360.0)
    assert read.no_flip_floors == NO_FLIP_FLOORS


def test_every_floor_crossing_records_no_dropped_floor(snapshot):
    """The recorded book: every floor finds a flip, so nothing is dropped."""
    read = read_gamma_regime(snapshot, dt.date(2026, 9, 3))
    assert read.no_flip_floors == ()
    assert read.regime is GammaRegime.POSITIVE
