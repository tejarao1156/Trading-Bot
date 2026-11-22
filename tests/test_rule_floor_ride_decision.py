"""The G1 ``floor_ride`` decision as a pure function (L3-3, 21 Nov 2026).

The intelligent-sell brief (``docs/audit/research/intelligent-sell-2026-11-18.md`` section 5.1) names the
rule: per lot the peak is the highest FRESH PRINTED bid since the fill; once the peak has been +12% a bid at
+8% or less sells (the floor); at +15% the fixed target does not sell and the ride arms; a ridden lot sells
at +10%, or when the newest closed 5-minute bar breaks the three before it. Unknown inputs fall back to the
fixed +15% target, never to "no target and no ride". Every test is named after a mistake the rule could make.
"""
from __future__ import annotations

import datetime as dt
import math

import pytest

from tbot.data.bars import Bar
from tbot.market_calendar import ET, session_for
from tbot.shadow_learning.rules.research import floor_ride as fr

DAY = dt.date(2026, 11, 16)
OPEN = session_for(DAY).open
PAID = 10.0
G1 = fr.PROFILES["g1"]


def _bar(i: int, high: float, low: float, close: float | None = None) -> Bar:
    """The ``i``-th 5-minute bar of the session (``i`` = 0 opens at 09:30)."""
    ts = (OPEN + dt.timedelta(minutes=5 * i)).astimezone(ET)
    close = (high + low) / 2 if close is None else close
    return Bar(ts=ts, open=close, high=high, low=low, close=close, volume=1000.0)


def _decide(bid: float, peak: float | None, *, target_hit: bool | None = None, bars=(), now_min: int = 90,
            opened_min: int = 30, right: str = "C", profile=G1):
    if target_hit is None:
        target_hit = bid >= PAID * 1.15
    return fr.decide(profile, entry_price=PAID, bid=bid, peak=peak, target_hit=target_hit, bars5=tuple(bars),
                     opened_at=OPEN + dt.timedelta(minutes=opened_min), now=OPEN + dt.timedelta(minutes=now_min),
                     right=right)


def test_the_g1_numbers_were_not_the_briefs():
    assert (G1.floor_arm, G1.floor, G1.ride_arm, G1.ride_floor) == (0.12, 0.08, 0.15, 0.10)
    assert G1.turn_bars == 3 and set(fr.PROFILES) == {"g1"}
    assert fr.TARGET_FRACTION == 0.15, "G1's ride arms at the take-profit: 15%"


def test_the_ride_sold_at_plus_fifteen_like_the_fixed_target():
    """With the peak unknown the rule has no opinion, so the base's +15% target stands."""
    assert _decide(11.60, None) is None
    assert _decide(11.60, math.nan) is None


def test_a_lot_above_the_target_had_neither_a_target_nor_a_ride():
    """The invariant (``exits.py`` S4 says it of the trail): at or above the target the lot is sold (target,
    floor or ride) or held on a known peak; it is never in the gap where the base target is withheld and the
    ride has no peak. Peak unknown means the base target sells; peak known means the ride has a verdict."""
    for gain in (0.15, 0.16, 0.2, 0.35, 0.6, 1.5):
        bid = PAID * (1.0 + gain)
        assert _decide(bid, None) is None, "unknown peak: the base target must stand"
        verdict = _decide(bid, bid)
        assert verdict is not None and verdict.action in ("hold", "sell"), gain


def test_the_floor_sold_a_lot_at_a_loss():
    """A gap from +13% to -5% is a floor sale (the trigger is "+8% or less"); the replay books the real fill
    bid, so the sale is a loss on a "profit" rung. The rule says sell; it does not say the price."""
    verdict = _decide(PAID * 0.95, PAID * 1.13)
    assert verdict is not None and verdict.action == "sell" and verdict.reason == "long_term_floor"


def test_the_floor_armed_below_twelve_percent():
    assert _decide(PAID * 1.05, PAID * 1.119) is None
    assert _decide(PAID * 1.07, PAID * 1.12).reason == "long_term_floor"


def test_the_floor_sold_above_eight_percent():
    assert _decide(PAID * 1.081, PAID * 1.13) is None
    assert _decide(PAID * 1.08, PAID * 1.13).reason == "long_term_floor"


def test_the_ride_armed_below_fifteen_percent():
    """A peak of +14.9% never arms the ride: a fall to +9% is not a ride sale (the floor needs 8%)."""
    assert _decide(PAID * 1.09, PAID * 1.149) is None


def test_a_ride_sold_above_the_ten_percent_line():
    peak = PAID * 1.20
    assert _decide(PAID * 1.101, peak) is None
    verdict = _decide(PAID * 1.10, peak)
    assert verdict is not None and verdict.action == "sell" and verdict.reason == "long_term_ride"


def test_the_ride_held_a_lot_it_should_have_sold_at_the_target_with_no_peak_record():
    verdict = _decide(PAID * 1.20, PAID * 1.20)
    assert verdict.action == "hold" and "ride" in verdict.detail


def test_the_floor_was_labelled_the_ride_when_both_applied():
    """Peak +20%, gap down to +7%: both lines apply. The brief orders the floor first."""
    assert _decide(PAID * 1.07, PAID * 1.20).reason == "long_term_floor"


# ------------------------------------------------------------------------------ the 5-minute turn
def _calls_turn() -> list[Bar]:
    """Three bars with lows at 100.4 / 100.2 / 100.6 and a newest bar that closes at 99.9."""
    return [_bar(6, 101.0, 100.4), _bar(7, 101.0, 100.2), _bar(8, 101.0, 100.6), _bar(9, 100.7, 99.5, 99.9)]


def test_the_ride_ignored_the_turn():
    verdict = _decide(PAID * 1.18, PAID * 1.20, bars=_calls_turn(), now_min=50)
    assert verdict.action == "sell" and verdict.reason == "long_term_ride" and "turn" in verdict.detail


def test_a_put_ride_read_a_call_turn():
    """For a put the turn is a close ABOVE the highest high of the three before."""
    bars = [_bar(6, 100.4, 99.0), _bar(7, 100.2, 99.0), _bar(8, 100.6, 99.0), _bar(9, 101.2, 99.8, 101.1)]
    assert _decide(PAID * 1.18, PAID * 1.20, bars=bars, now_min=50, right="P").reason == "long_term_ride"
    assert _decide(PAID * 1.18, PAID * 1.20, bars=_calls_turn(), now_min=50, right="P").action == "hold"


def test_a_forming_bar_turned_the_ride():
    """A bar that has not ended by ``now`` is not a closed bar and never turns the ride."""
    now_min = 49                                   # bar 9 spans 45 to 50: still forming at minute 49
    verdict = _decide(PAID * 1.18, PAID * 1.20, bars=_calls_turn(), now_min=now_min)
    assert verdict.action == "hold"


def test_the_turn_read_a_bar_from_before_the_fill():
    """The newest closed bar must end after the fill."""
    verdict = _decide(PAID * 1.18, PAID * 1.20, bars=_calls_turn(), now_min=55, opened_min=52)
    assert verdict.action == "hold", "bar 9 ended at minute 50, before the fill at minute 52"
    assert _decide(PAID * 1.18, PAID * 1.20, bars=_calls_turn(), now_min=55, opened_min=48).action == "sell"


def test_a_stale_bar_turned_the_ride():
    """The newest closed bar is older than three bars (15 minutes): the turn is unknown, and the rung
    uses the +10% price line alone."""
    verdict = _decide(PAID * 1.18, PAID * 1.20, bars=_calls_turn(), now_min=75)
    assert verdict.action == "hold"


def test_a_turn_with_too_few_bars_was_read():
    verdict = _decide(PAID * 1.18, PAID * 1.20, bars=_calls_turn()[1:], now_min=50)
    assert verdict.action == "hold", "fewer than three bars before the newest: unknown, not a turn"


def test_a_close_equal_to_the_lowest_low_turned_the_ride():
    bars = [*_calls_turn()[:3], _bar(9, 100.7, 99.5, 100.2)]      # closes AT the lowest low: not below
    assert _decide(PAID * 1.18, PAID * 1.20, bars=bars, now_min=50).action == "hold"


def test_the_turn_sold_a_ride_that_was_not_armed():
    """A turn is read only once the peak has been +15%."""
    assert _decide(PAID * 1.13, PAID * 1.13, bars=_calls_turn(), now_min=50) is None


# ------------------------------------------------------------------------------------ the peak
def test_a_modelled_bid_raised_the_ride_peak():
    assert fr.next_peak(None, 11.0) == 11.0
    assert fr.next_peak(11.0, 10.5) == 11.0
    assert fr.next_peak(11.0, None) == 11.0
    for bad in (math.nan, math.inf, 0.0, -1.0):
        assert fr.next_peak(11.0, bad) == 11.0, bad
    assert fr.next_peak(None, None) is None


@pytest.mark.parametrize("bad", [math.nan, math.inf, 0.0, -2.0])
def test_a_bad_entry_price_made_a_verdict(bad):
    assert fr.decide(G1, entry_price=bad, bid=11.0, peak=11.5, target_hit=False, bars5=(), opened_at=OPEN,
                     now=OPEN + dt.timedelta(minutes=30), right="C") is None


def test_a_bad_bid_made_a_verdict():
    for bad in (None, math.nan, math.inf, 0.0):
        assert fr.decide(G1, entry_price=PAID, bid=bad, peak=PAID * 1.2, target_hit=False, bars5=(),
                         opened_at=OPEN, now=OPEN + dt.timedelta(minutes=30), right="C") is None


def test_a_naive_clock_was_read_as_a_time():
    with pytest.raises(ValueError):
        fr.decide(G1, entry_price=PAID, bid=PAID * 1.18, peak=PAID * 1.2, target_hit=True, bars5=_calls_turn(),
                  opened_at=OPEN.replace(tzinfo=None), now=OPEN.replace(tzinfo=None) + dt.timedelta(minutes=50),
                  right="C")
