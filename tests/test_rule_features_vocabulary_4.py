"""The rule features of vocabulary 4: ``ret15_pct``, ``ret30_pct`` and ``gap_pct`` (24 Nov 2026).

The research brief of 24 Nov (``vocabulary-4-features``, section 3) fixes the three readings:

* ``ret15_pct`` and ``ret30_pct``: TSLA's own return over the last N minutes, in percent, from the close of the bar
  stamped EXACTLY N minutes before the newest closed bar to the close of that newest bar. Both ends are regular-session bars
  of today (the overnight change is ``gap_pct``, never a return). A missing reference bar, a newest bar more than three
  minutes old (long_term's own bound, which ``move_from_open_pct`` does not have), an unusable close, or a time outside the
  session: unknown (``None``) with its reason, never 0.0.
* ``gap_pct``: the 09:30 bar's open over the close of the last regular-session bar of the PREVIOUS TRADING DAY, minus one, in
  percent. The previous trading day comes from the exchange calendar (a Monday reads Friday; Fri 27 Nov 2026 reads Wed 25 Nov),
  its last bar must be the session's last minute (15:59, or 12:59 on an early close), and both days are placed by the
  Eastern date. Known from 09:31:00 by the bars' stamps (the 09:30 bar must have closed; see the next paragraph).

**What "known from 09:31" means (review of 24 Nov, SHOULD-FIX 1).** The instants named above are the instants by the bars' own
stamps: a bar has closed once its minute has ended. A reader sees a bar only when the bar book has made it FINAL, and on the
recorded sessions of 28 Oct to 23 Nov that took 7 to 63 s after the minute ended, so ``gap_pct`` is first known at about 09:31:07
and by 09:32:05 on every one of those sessions. The synthetic tapes below carry no such lag; the point-in-time tests at the end of
this file (``write_bars`` with a lag, read through ``BarTape.load``) and in the real-bars file pin what a replay reads.

Every test is named after a mistake the feature could make. The synthetic tapes are hand arithmetic; the real-recording
oracles are in ``tests/test_rule_features_vocabulary_4_real_bars.py``.
"""
from __future__ import annotations

import datetime as dt
import math

import pytest

from tbot.config import DEFAULTS
from tbot.data.bars import Bar
from tbot.market_calendar import ET, is_trading_day, session_for
from tbot.shadow_learning.rules import features, vocabulary
from tests._rule_replay_support import SESSIONS, SOURCE, minute_bars, write_bars

D1, D2, D3, D4 = dt.date(2026, 11, 17), dt.date(2026, 11, 18), dt.date(2026, 11, 19), dt.date(2026, 11, 20)
MON = dt.date(2026, 11, 23)                         # follows Fri 20 Nov over a weekend
WED_BEFORE_THANKS, FRI_AFTER_THANKS = dt.date(2026, 11, 25), dt.date(2026, 11, 27)   # 27 Nov: a 13:00 early close
MON_AFTER_EARLY = dt.date(2026, 11, 30)
NAMES = ("ret15_pct", "ret30_pct", "gap_pct")


def make_day(day: dt.date, closes, *, first_open: float | None = None, volume: float = 1000.0,
             start_minute: int = 0) -> list[Bar]:
    """One bar a minute from ``start_minute`` after the open: each bar opens where the one before closed, with the given
    close. ``first_open`` is the open of the first bar (default: its own close)."""
    session = session_for(day)
    assert session is not None, day
    out: list[Bar] = []
    prev = first_open if first_open is not None else closes[0]
    for i, close in enumerate(closes, start=start_minute):
        ts = (session.open + dt.timedelta(minutes=i)).astimezone(ET)
        out.append(Bar(ts=ts, open=prev, high=max(prev, close) + 0.01, low=min(prev, close) - 0.01,
                       close=close, volume=volume))
        prev = close
    return out


def ramp(n: int, start: float, step: float) -> list[float]:
    return [round(start + step * i, 6) for i in range(n)]


def at(day: dt.date, minute: float) -> dt.datetime:
    """``minute`` minutes after the open of ``day`` (bar k has closed at minute k + 1)."""
    return (session_for(day).open + dt.timedelta(minutes=minute)).astimezone(ET)


def compute(bars, now, *, config=DEFAULTS):
    return features.compute_bar_features(bars, now=now, config=config)


def history(*, days=(D1, D2, D3, D4), last_close: float = 380.0) -> list[Bar]:
    """Four full earlier sessions; the last one closes (its 15:59 bar) at ``last_close``."""
    out: list[Bar] = []
    for i, day in enumerate(days):
        closes = ramp(390, 370.0 + i, 0.02)
        if day == days[-1]:
            closes[-1] = last_close
        out += make_day(day, closes)
    return out


# ------------------------------------------------------------------------------ the declaration
def test_the_vocabulary_4_features_were_not_declared_as_closed_bar_entry_features():
    for name in NAMES:
        spec = vocabulary.FEATURES[name]
        assert spec.kind == "number" and spec.availability == "bars" and spec.scope == "entry", name
        assert spec.closed_bars_only is True and spec.default == 0.0 and spec.default in spec.grid, name
        assert vocabulary.FEATURE_SINCE[name] == 4, name
        assert "closed" in spec.source and "vocabulary 4" in spec.source, name
    assert vocabulary.FEATURES["ret15_pct"].grid == (-1.0, -0.6, -0.4, -0.2, -0.1, 0.0, 0.1, 0.2, 0.4, 0.6, 1.0)
    assert vocabulary.FEATURES["ret30_pct"].grid == (-1.5, -1.0, -0.6, -0.3, 0.0, 0.3, 0.6, 1.0, 1.5)
    assert vocabulary.FEATURES["gap_pct"].grid == (-5.0, -3.0, -2.0, -1.0, -0.5, 0.0, 0.5, 1.0, 2.0, 3.0, 5.0)


def test_the_gap_was_called_the_closing_auction_print():
    """The previous close is the 15:59 BAR's close, not the official closing print, and the open is the 09:30 bar's open, not
    the opening auction. Brief risk 7: the words must say so."""
    meaning = vocabulary.FEATURES["gap_pct"].meaning.lower()
    assert "not the closing auction" in meaning or "not the official" in meaning, meaning


def test_the_return_staleness_bound_was_not_written_in_the_source_text():
    """``ret15_pct`` has a three-minute bound and ``move_from_open_pct`` has none. The difference is written where a reader
    of the vocabulary sees it, so nobody 'fixes' one to match the other (brief 3.1)."""
    for name in ("ret15_pct", "ret30_pct"):
        text = vocabulary.FEATURES[name].source + " " + vocabulary.FEATURES[name].meaning
        assert "3 minutes" in text or "three minutes" in text, name
        assert "exactly" in text, name
    assert "3 minutes" not in vocabulary.FEATURES["move_from_open_pct"].source


def test_every_new_feature_is_in_the_computed_bar_features():
    assert set(NAMES) <= set(features._bar_features_declared())


# ----------------------------------------------------------------------- the return, hand arithmetic
@pytest.mark.parametrize("k", [15, 16, 40, 120, 200, 388])
def test_a_fifteen_minute_return_differed_from_the_hand_arithmetic(k):
    """Newest closed bar k, reference bar k-15 (and k-30): the close of one over the close of the other, in percent. (Bar 389
    closes at 16:00:00, outside the session, so 388 is the last that can be the newest.)"""
    closes = [100.0 + 0.37 * i + (3.0 if i % 7 == 0 else 0.0) for i in range(390)]
    bars = history() + make_day(MON, closes[:k + 1], first_open=380.0)
    fs = compute(bars, at(MON, k + 1) + dt.timedelta(seconds=5))
    assert fs.values["ret15_pct"] == pytest.approx((closes[k] / closes[k - 15] - 1.0) * 100.0, abs=1e-9)
    if k >= 30:
        assert fs.values["ret30_pct"] == pytest.approx((closes[k] / closes[k - 30] - 1.0) * 100.0, abs=1e-9)


def test_a_return_was_measured_open_to_close_not_close_to_close():
    """Both ends are closes: bar k-15's OPEN (its previous close) would be a different reference by one bar."""
    closes = [100.0] * 20 + [110.0] * 20                      # a jump after minute 19
    bars = history() + make_day(MON, closes, first_open=100.0)
    fs = compute(bars, at(MON, 40) + dt.timedelta(seconds=5))
    # newest is bar 39 (close 110), the reference is bar 24 (close 110): the move is over
    assert fs.values["ret15_pct"] == 0.0
    fs = compute(bars, at(MON, 30) + dt.timedelta(seconds=5))
    # newest bar 29 (110), reference bar 14 (100): +10%
    assert fs.values["ret15_pct"] == pytest.approx(10.0)


def test_the_first_minutes_known_were_not_09_46_and_10_01():
    """By the bars' stamps (a tape with no finalisation lag), ``ret15_pct`` is known from the instant bar 15 has closed (09:46:00
    ET) and not one minute before; ``ret30_pct`` from 10:01:00 ET. The first minute with no reference bar of today is unknown, with
    a reason. A reader sees a bar only when it is final: see ``test_a_return_was_known_from_the_minute_the_bar_closed_not_the_minute_it_was_final``."""
    closes = ramp(390, 300.0, 0.1)
    bars = history() + make_day(MON, closes)
    known15 = [m for m in range(1, 60) if compute(bars, at(MON, m)).values["ret15_pct"] is not None]
    known30 = [m for m in range(1, 60) if compute(bars, at(MON, m)).values["ret30_pct"] is not None]
    assert known15[0] == 16 and known15[-1] == 59
    assert known30[0] == 31 and known30[-1] == 59
    assert at(MON, 16).strftime("%H:%M:%S") == "09:46:00" and at(MON, 31).strftime("%H:%M:%S") == "10:01:00"
    early = compute(bars, at(MON, 15))
    assert early.values["ret15_pct"] is None and early.reasons["ret15_pct"]


# ----------------------------------------------------------------------------- the session boundary
def test_a_fifteen_minute_return_crossed_the_overnight_gap():
    """At 09:40 the bar 15 minutes before the newest is yesterday's 15:44. A reader that went back N BARS in the list (or N
    minutes in the raw stamps) would read the overnight change as a 15-minute return. Today's own bars only: unknown."""
    closes_today = ramp(10, 399.0, 0.1)                       # a huge gap up from yesterday's 380 close
    bars = history(last_close=380.0) + make_day(MON, closes_today, first_open=399.0)
    now = at(MON, 10) + dt.timedelta(seconds=5)               # newest bar 9:39, reference would be 09:24
    fs = compute(bars, now)
    assert fs.values["ret15_pct"] is None and fs.values["ret30_pct"] is None
    assert "session" in fs.reasons["ret15_pct"] or "minutes" in fs.reasons["ret15_pct"]
    # and with the bar list shifted so that bar 15 back IN THE LIST is yesterday's: still unknown
    positional = bars[-(10 + 15):-10]
    assert positional and positional[0].ts.date() != MON       # the mistaken reference exists
    assert fs.values["gap_pct"] == pytest.approx((399.0 / 380.0 - 1.0) * 100.0, abs=1e-9)


def test_a_return_used_the_nearest_bar_when_the_exact_bar_was_missing():
    """The reference bar (stamped exactly N minutes before the newest) is missing: the bar before it exists, and so does the
    one after. A nearest-bar reading would be a different N, silently. Unknown."""
    closes = ramp(60, 300.0, 0.2)
    day = make_day(MON, closes)
    newest = 40
    for name, n in (("ret15_pct", 15), ("ret30_pct", 30)):
        ref = newest - n
        holed = [b for i, b in enumerate(day) if i != ref]
        fs = compute(history() + holed, at(MON, newest + 1) + dt.timedelta(seconds=5))
        assert fs.values[name] is None, name
        assert "stamped exactly" in fs.reasons[name] or "exactly" in fs.reasons[name], fs.reasons[name]
    # the other return is untouched by the hole of the first one's reference
    holed = [b for i, b in enumerate(day) if i != newest - 15]
    fs = compute(history() + holed, at(MON, newest + 1) + dt.timedelta(seconds=5))
    assert fs.values["ret30_pct"] == pytest.approx((closes[newest] / closes[newest - 30] - 1.0) * 100.0, abs=1e-9)


def test_a_hole_between_the_ends_cost_the_return():
    """Only the two ends matter: bars in between may be missing (a close-to-close return needs none of them)."""
    closes = ramp(60, 300.0, 0.2)
    day = make_day(MON, closes)
    holed = [b for i, b in enumerate(day) if not 30 <= i <= 38]
    fs = compute(history() + holed, at(MON, 41) + dt.timedelta(seconds=5))
    assert fs.values["ret15_pct"] == pytest.approx((closes[40] / closes[25] - 1.0) * 100.0, abs=1e-9)


# ------------------------------------------------------------------------------- closed bars only
def test_a_return_read_a_forming_bar():
    """No feature reads a forming bar. A bar whose minute has not ended is dropped before the return is read: a silly bar
    the book has not finalised changes nothing."""
    closes = ramp(60, 300.0, 0.2)
    bars = history() + make_day(MON, closes)
    now = at(MON, 41) + dt.timedelta(seconds=5)               # newest closed: bar 40; bar 41 is forming
    forming = make_day(MON, [999.0], start_minute=41)[0]
    plain = compute(bars[:-19], now)                          # the day's bars 0..40
    with_forming = compute([*bars[:-19], forming], now)
    for name in NAMES:
        assert with_forming.values[name] == plain.values[name], name
    assert plain.values["ret15_pct"] is not None


# ------------------------------------------------------------------------------------- staleness
def test_a_return_was_read_off_a_stale_newest_bar():
    """The newest closed bar is more than three minutes old (stamp to now): unknown, as long_term's own direction rule is.
    At exactly three minutes it is still read."""
    closes = ramp(60, 300.0, 0.2)
    bars = history() + make_day(MON, closes[:41])             # bars 0..40; the newest is 40
    newest_ts = bars[-1].ts
    ok = compute(bars, newest_ts + dt.timedelta(seconds=180))
    assert ok.values["ret15_pct"] is not None and ok.values["ret30_pct"] is not None
    stale = compute(bars, newest_ts + dt.timedelta(seconds=181))
    assert stale.values["ret15_pct"] is None and stale.values["ret30_pct"] is None
    assert "old" in stale.reasons["ret15_pct"] and "3" in stale.reasons["ret15_pct"]
    # a vendor that stopped advancing still answers: ten minutes of nothing is unknown, not the old return
    gone = compute(bars, newest_ts + dt.timedelta(minutes=10))
    assert gone.values["ret15_pct"] is None


def test_the_return_bound_was_copied_into_move_from_open_pct():
    """``move_from_open_pct`` has no bound on the newest bar's age (``last = today[-1].close``); the returns have one. Pin
    both, so a change that 'fixes' one to match the other fails here (brief 3.1)."""
    closes = ramp(60, 300.0, 0.2)
    bars = history() + make_day(MON, closes[:41])
    now = bars[-1].ts + dt.timedelta(minutes=10)
    fs = compute(bars, now)
    assert fs.values["move_from_open_pct"] is not None, "move_from_open_pct has no staleness bound"
    assert fs.values["ret15_pct"] is None, "the returns have a three-minute bound"


def test_the_return_bound_drifted_from_long_terms_own():
    """The three-minute bound is long_term's own direction bound (``DIRECTION_MAX_BAR_AGE_BARS`` bar widths of one minute),
    copied once because the rules package may not import the strategy. If long_term's moves, this fails and says so."""
    from tbot.paper_trading.compute import long_term

    assert features._RETURN_MAX_BAR_AGE_S == long_term.DIRECTION_MAX_BAR_AGE_BARS * 60.0


# ------------------------------------------------------------------------------- unknown is not zero
def test_a_return_was_zero_when_no_bar_was_there():
    """No bar of today: every new feature is None, with a reason, and a condition on it does not hold (whatever the
    operator says)."""
    bars = history()                                          # earlier sessions only
    fs = compute(bars, at(MON, 20) + dt.timedelta(seconds=5))
    for name in NAMES:
        assert fs.values[name] is None and fs.reasons[name], name
        for op, value in (("<", 1.0), ("<=", 0.0), (">", -1.0), (">=", 0.0)):
            holds, why = features.condition_holds({"feature": name, "op": op, "value": value}, fs.values)
            assert holds is False and "unknown" in why, (name, op)


def test_a_flat_return_was_called_unknown():
    """The inverse mistake: a REAL return of exactly zero is a value (0.0), not an unknown, and a condition on it holds."""
    bars = history() + make_day(MON, [300.0] * 45)
    fs = compute(bars, at(MON, 45) + dt.timedelta(seconds=5))
    assert fs.values["ret15_pct"] == 0.0 and fs.values["ret30_pct"] == 0.0
    assert "ret15_pct" not in fs.reasons
    assert features.condition_holds({"feature": "ret15_pct", "op": ">=", "value": 0.0}, fs.values)[0] is True
    assert features.condition_holds({"feature": "ret15_pct", "op": ">", "value": 0.0}, fs.values)[0] is False


@pytest.mark.parametrize("bad", [0.0, -3.0, float("nan"), float("inf")])
def test_a_return_read_an_unusable_close(bad):
    """A close that is not finite or not above zero, at either end, is unknown, never a huge or zero return."""
    closes = ramp(60, 300.0, 0.2)
    day = make_day(MON, closes[:41])
    broken_newest = [*day[:-1], Bar(ts=day[-1].ts, open=300.0, high=301.0, low=299.0, close=bad, volume=10.0)]
    fs = compute(history() + broken_newest, at(MON, 41) + dt.timedelta(seconds=5))
    assert fs.values["ret15_pct"] is None and fs.values["ret30_pct"] is None
    assert fs.reasons["ret15_pct"]
    ref = 40 - 15
    broken_ref = [Bar(ts=b.ts, open=300.0, high=301.0, low=299.0, close=bad, volume=10.0) if i == ref else b
                  for i, b in enumerate(day)]
    fs = compute(history() + broken_ref, at(MON, 41) + dt.timedelta(seconds=5))
    assert fs.values["ret15_pct"] is None and fs.reasons["ret15_pct"]
    assert fs.values["ret30_pct"] is not None, "the other reference bar was fine"


def test_a_return_was_read_when_the_market_was_not_in_session():
    """After the close the day's bars are all closed, but nothing is in session: unknown, as the session features are."""
    bars = history() + make_day(MON, ramp(390, 300.0, 0.05))
    for now in (session_for(MON).close, session_for(MON).close + dt.timedelta(hours=5)):
        fs = compute(bars, now)
        for name in NAMES:
            assert fs.values[name] is None and "not in session" in fs.reasons[name], (now, name)


def test_a_return_read_bars_outside_the_regular_session():
    """A pre-market and an after-hours bar of today with silly prices are not regular-session bars: they are neither the
    newest bar nor a reference."""
    closes = ramp(60, 300.0, 0.2)
    day = make_day(MON, closes[:41])
    pre = Bar(ts=at(MON, -20), open=900.0, high=901.0, low=899.0, close=900.0, volume=1.0)
    post = Bar(ts=at(MON, 400), open=1.0, high=2.0, low=0.5, close=1.0, volume=1.0)
    now = at(MON, 41) + dt.timedelta(seconds=5)
    assert compute([*history(), pre, *day, post], now).values == compute(history() + day, now).values


# ------------------------------------------------------------------------------- an early close day
def test_a_return_ran_on_an_early_close_day_with_the_calendars_last_bar():
    """Fri 27 Nov 2026 closes at 13:00: its last bar is 12:59 and the session is 210 minutes. A return at 12:59:30 reads the
    12:58 bar against the 12:43 bar; a bar stamped 13:00 or later is not regular session."""
    assert session_for(FRI_AFTER_THANKS).close.astimezone(ET).strftime("%H:%M") == "13:00"
    closes = ramp(210, 300.0, 0.1)
    after = Bar(ts=at(FRI_AFTER_THANKS, 210), open=999.0, high=999.0, low=999.0, close=999.0, volume=1.0)
    bars = make_day(WED_BEFORE_THANKS, ramp(390, 295.0, 0.01)) + make_day(FRI_AFTER_THANKS, closes) + [after]
    fs = compute(bars, at(FRI_AFTER_THANKS, 209.5))
    assert fs.values["ret15_pct"] == pytest.approx((closes[208] / closes[193] - 1.0) * 100.0, abs=1e-9)
    assert fs.values["gap_pct"] is not None
    assert compute(bars, at(FRI_AFTER_THANKS, 210)).values["ret15_pct"] is None      # 13:00:00 is out of session


# ---------------------------------------------------------------------------------------- the gap
def test_the_gap_differed_from_the_hand_arithmetic():
    """09:30 bar's open over yesterday's 15:59 close: (389.12 / 380 - 1) * 100 = 2.4."""
    bars = history(last_close=380.0) + make_day(MON, ramp(30, 389.5, 0.01), first_open=389.12)
    for minute in (1, 2, 17, 29):
        fs = compute(bars, at(MON, minute) + dt.timedelta(seconds=5))
        assert fs.values["gap_pct"] == pytest.approx((389.12 / 380.0 - 1.0) * 100.0, abs=1e-9), minute
    down = history(last_close=400.0) + make_day(MON, ramp(30, 380.0, 0.01), first_open=380.0)
    assert compute(down, at(MON, 5)).values["gap_pct"] == pytest.approx(-5.0, abs=1e-9)
    flat = history(last_close=380.0) + make_day(MON, ramp(30, 380.0, 0.0), first_open=380.0)
    assert compute(flat, at(MON, 5)).values["gap_pct"] == 0.0, "a real zero gap is a value, not unknown"


def test_a_gap_was_measured_from_the_close_of_the_wrong_bar():
    """The previous close is the LAST regular-session bar's CLOSE, not the first bar's, not its open, not a middle one."""
    prev = make_day(D4, ramp(390, 370.0, 0.02))
    prev[-1] = Bar(ts=prev[-1].ts, open=377.0, high=381.0, low=376.0, close=380.0, volume=1.0)
    bars = prev + make_day(MON, ramp(20, 390.0, 0.01), first_open=390.0)
    got = compute(bars, at(MON, 5)).values["gap_pct"]
    assert got == pytest.approx((390.0 / 380.0 - 1.0) * 100.0, abs=1e-9)
    assert got != pytest.approx((390.0 / 377.0 - 1.0) * 100.0)


def test_a_gap_was_measured_from_yesterday_after_a_long_weekend():
    """'Previous trading day' is walked back with the exchange calendar: a Monday reads Friday; Fri 27 Nov reads Wed 25 Nov
    (Thu 26 is shut); Mon 30 Nov reads Fri 27 Nov (an early close)."""
    wed = make_day(WED_BEFORE_THANKS, ramp(390, 300.0, 0.0))
    wed[-1] = Bar(ts=wed[-1].ts, open=300.0, high=301.0, low=299.0, close=301.5, volume=1.0)
    tue = make_day(dt.date(2026, 11, 24), ramp(390, 250.0, 0.0))                       # a different level: a decoy
    fri = make_day(FRI_AFTER_THANKS, ramp(210, 310.0, 0.0), first_open=310.0)
    fri[-1] = Bar(ts=fri[-1].ts, open=310.0, high=311.0, low=309.0, close=312.5, volume=1.0)
    today_fri = make_day(FRI_AFTER_THANKS, ramp(20, 306.0, 0.0), first_open=306.0)
    fs = compute(tue + wed + today_fri, at(FRI_AFTER_THANKS, 5))
    assert fs.values["gap_pct"] == pytest.approx((306.0 / 301.5 - 1.0) * 100.0, abs=1e-9), fs.reasons
    mon = make_day(MON_AFTER_EARLY, ramp(20, 315.0, 0.0), first_open=315.0)
    fs = compute(tue + wed + fri + mon, at(MON_AFTER_EARLY, 5))
    assert fs.values["gap_pct"] == pytest.approx((315.0 / 312.5 - 1.0) * 100.0, abs=1e-9), fs.reasons
    # the plain weekend: Monday 23 Nov reads Friday 20 Nov
    bars = history(last_close=380.0) + make_day(MON, ramp(20, 380.0 * 1.01, 0.0), first_open=380.0 * 1.01)
    assert compute(bars, at(MON, 5)).values["gap_pct"] == pytest.approx(1.0, abs=1e-9)


def test_a_gap_on_an_early_close_was_called_incomplete():
    """Fri 27 Nov's last bar is 12:59, and a session that ends there is complete. A rule that wanted 15:59 would read every
    gap after an early close as unknown."""
    fri = make_day(FRI_AFTER_THANKS, ramp(210, 310.0, 0.0), first_open=310.0)
    assert fri[-1].ts.astimezone(ET).strftime("%H:%M") == "12:59"
    mon = make_day(MON_AFTER_EARLY, ramp(20, 310.0, 0.0), first_open=310.0)
    assert compute(fri + mon, at(MON_AFTER_EARLY, 5)).values["gap_pct"] == 0.0


def test_a_gap_was_read_from_an_incomplete_previous_session():
    """The last bar of the previous session is not the session's last minute (15:59): the feature is unknown, with the reason,
    and never a gap measured from some earlier close."""
    prev = make_day(D4, ramp(389, 370.0, 0.02))               # bars 0..388: 15:58 is the last
    assert prev[-1].ts.astimezone(ET).strftime("%H:%M") == "15:58"
    bars = prev + make_day(MON, ramp(20, 380.0, 0.0), first_open=380.0)
    fs = compute(bars, at(MON, 5))
    assert fs.values["gap_pct"] is None and "previous" in fs.reasons["gap_pct"] and "15:59" in fs.reasons["gap_pct"]
    # a previous session that is only its second half (the first recorded day, 28 Sep) is complete in this sense
    half = make_day(D4, ramp(30, 380.0, 0.0), start_minute=360)
    assert half[-1].ts.astimezone(ET).strftime("%H:%M") == "15:59"
    assert compute(half + make_day(MON, ramp(20, 380.0, 0.0)), at(MON, 5)).values["gap_pct"] == 0.0


def test_a_gap_was_read_with_no_previous_session_in_the_tape():
    bars = make_day(MON, ramp(20, 380.0, 0.0))
    fs = compute(bars, at(MON, 5))
    assert fs.values["gap_pct"] is None and fs.reasons["gap_pct"]
    # the session before it is a DIFFERENT day than the previous trading day (Wed in the tape, Fri expected): unknown
    wed = make_day(dt.date(2026, 11, 18), ramp(390, 370.0, 0.0))
    fs = compute(wed + bars, at(MON, 5))
    assert fs.values["gap_pct"] is None and "previous" in fs.reasons["gap_pct"]


def test_a_gap_was_read_before_the_first_bar_closed():
    """The 09:30 bar closes at 09:31:00. At 09:30:20 the feature is unknown; a forming 09:30 bar must not be used."""
    forming = make_day(MON, [381.0], first_open=395.0)
    bars = history(last_close=380.0) + forming
    assert compute(bars, at(MON, 0.5)).values["gap_pct"] is None
    assert "official open" in compute(bars, at(MON, 0.5)).reasons["gap_pct"]
    assert compute(bars, at(MON, 1)).values["gap_pct"] == pytest.approx((395.0 / 380.0 - 1.0) * 100.0, abs=1e-9)
    assert compute(bars, at(MON, 0.999)).values["gap_pct"] is None


def test_a_gap_was_read_with_no_bar_at_the_official_open():
    """The first bar of today is stamped 09:31: no bar at the official open, so no open to measure from."""
    late = make_day(MON, ramp(20, 380.0, 0.0), first_open=380.0, start_minute=1)
    fs = compute(history() + late, at(MON, 10))
    assert fs.values["gap_pct"] is None and fs.reasons["gap_pct"]


@pytest.mark.parametrize("bad", [0.0, -1.0, float("nan")])
def test_a_gap_read_an_unusable_price(bad):
    """A previous close or an open that is not finite and above zero: unknown, never a gap against zero."""
    prev = history(last_close=380.0)
    prev[-1] = Bar(ts=prev[-1].ts, open=380.0, high=381.0, low=379.0, close=bad, volume=1.0)
    assert compute(prev + make_day(MON, ramp(20, 380.0, 0.0)), at(MON, 5)).values["gap_pct"] is None
    today = make_day(MON, ramp(20, 380.0, 0.0))
    today[0] = Bar(ts=today[0].ts, open=bad, high=381.0, low=379.0, close=380.0, volume=1.0)
    assert compute(history() + today, at(MON, 5)).values["gap_pct"] is None


def test_a_gap_used_the_utc_date_of_a_late_evening_bar():
    """Both days are placed by the EASTERN date (CLAUDE.md section 1). Bars carried with a UTC zone give the same gap; after-
    hours bars stamped the evening before (Sun 21:30 ET is already Monday in UTC; Fri 20:30 ET is Saturday) are not regular-
    session bars and move nothing; and at 21:34 ET the market is not in session (no 'tomorrow')."""
    base = history(last_close=380.0) + make_day(MON, ramp(20, 389.0, 0.0), first_open=389.0)
    want = compute(base, at(MON, 5)).values["gap_pct"]
    assert want == pytest.approx((389.0 / 380.0 - 1.0) * 100.0, abs=1e-9)
    in_utc = [Bar(ts=b.ts.astimezone(dt.UTC), open=b.open, high=b.high, low=b.low, close=b.close, volume=b.volume)
              for b in base]
    assert compute(in_utc, at(MON, 5).astimezone(dt.UTC)).values["gap_pct"] == want
    sunday_night = Bar(ts=dt.datetime(2026, 11, 22, 21, 30, tzinfo=ET), open=1.0, high=1.0, low=1.0, close=1.0, volume=1.0)
    friday_night = Bar(ts=dt.datetime(2026, 11, 20, 20, 30, tzinfo=ET), open=9.0, high=9.0, low=9.0, close=9.0, volume=1.0)
    assert sunday_night.ts.astimezone(dt.UTC).date() == MON
    assert compute([*base, sunday_night, friday_night], at(MON, 5)).values["gap_pct"] == want
    evening = dt.datetime(2026, 11, 23, 21, 34, tzinfo=ET)
    fs = compute(base, evening)
    assert fs.values["gap_pct"] is None and "not in session" in fs.reasons["gap_pct"]


def test_the_new_features_cost_a_second_an_instant():
    """Brief risk 2: the previous close is found once per call, by a scan from the end of the tape, not once per feature by a
    full scan. A call on a real-sized tape (5 sessions of 390 bars and today's) stays far under a second."""
    import time
    bars = []
    days = [dt.date(2026, 11, 13), dt.date(2026, 11, 16), D1, D2, D3, D4]
    for i, day in enumerate(days[-5:]):
        bars += make_day(day, ramp(390, 370.0 + i, 0.02))
    bars += make_day(MON, ramp(390, 380.0, 0.01))
    now = at(MON, 200) + dt.timedelta(seconds=5)
    compute(bars, now)
    start = time.perf_counter()
    for _ in range(5):
        compute(bars, now)
    per_call = (time.perf_counter() - start) / 5
    assert per_call < 1.0, f"one call took {per_call:.2f} s"


# ------------------------------------------------------------------------- no setting is read
def test_the_new_features_added_a_defaults_key():
    """The three features read no setting: with every key of the configuration gone they have the values they have with the
    shipped one (a new ``DEFAULTS`` key would move every freeze hash, as wave 4's two did). They also changed no key of the
    configuration: ``vocabulary`` and ``features`` import no part of ``tbot.config``."""
    import ast
    import pathlib

    bars = history(last_close=380.0) + make_day(MON, ramp(60, 390.0, 0.05), first_open=388.0)
    now = at(MON, 45) + dt.timedelta(seconds=5)
    full = compute(bars, now, config=DEFAULTS)
    for name in NAMES:
        assert full.values[name] is not None, name
    sub = compute(bars, now, config={})
    for name in NAMES:
        assert sub.values[name] == full.values[name], name
    root = pathlib.Path(features.__file__).parent
    for module in ("features.py", "vocabulary.py"):
        tree = ast.parse((root / module).read_text())
        imported = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
        imported |= {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        assert not any(m == "tbot.config" or m.startswith("tbot.config.") for m in imported), (module, imported)
    assert not math.isnan(full.values["gap_pct"])


# ------------------------------------------------------------------- the old features did not move
def test_adding_vocabulary_4_changed_what_the_old_features_read():
    """Every value the vocabulary had before is what the strategy's own readers give called on their own, and the session
    features are the hand arithmetic, at instants across a synthetic session; the real recording has its own differential
    in ``test_rule_features_vocabulary_4_real_bars.py``."""
    from tbot.compute.regime import read_regime
    from tbot.data.bars import BarSeries
    from tbot.shadow_learning.compute import macd_rsi

    closes = [300.0 + 0.1 * i + (0.5 if i % 9 == 0 else 0.0) for i in range(390)]
    bars = history() + make_day(MON, closes)
    profile = macd_rsi.profile_from_config(DEFAULTS, "TSLA")
    for minute in (3, 20, 60, 150, 240, 389):
        now = at(MON, minute) + dt.timedelta(seconds=5)
        fs = compute(bars, now)
        five_bars = macd_rsi.closed_five_minute_bars(fs.closed_one_minute, now)
        five = macd_rsi.read_five(five_bars, now, profile)
        if five.state == "ok":
            assert fs.values["rsi5"] == float(five.rsi) and fs.values["adx5"] == float(five.adx), minute
        regime = read_regime(BarSeries("TSLA", "5m", list(five_bars)), now=now, source="webull")
        assert fs.values["momentum_regime"] == (regime.momentum.value if regime.is_known else None), minute
        today = [c for c in closes[:minute]]
        assert fs.values["move_from_open_pct"] == pytest.approx((today[-1] - closes[0]) / closes[0] * 100.0, abs=1e-9)
        assert fs.values["minute_of_day"] == pytest.approx(minute + 5 / 60, abs=1e-9)


# --------------------------------------------------------------- what the words say about WHEN it is known
def test_the_gap_was_called_known_from_0931():
    """SHOULD-FIX 1 of the review: "known from 09:31" is true by the bar's stamp and false for a reader, who sees the 09:30 bar
    only once the bar book has made it final (7 to 63 s after its minute on the recorded sessions of 28 Oct to 23 Nov). The
    vocabulary's own words say so, and say that a rule gated on the gap loses its 09:31 fires."""
    meaning = vocabulary.FEATURES["gap_pct"].meaning
    assert "Known from 09:31 ET" not in meaning
    assert "final" in meaning and "09:32" in meaning and "09:31:07" in meaning, meaning
    doc = vocabulary.__doc__
    assert "09:31 fires" in doc or "09:31 fire" in doc, "the version 4 paragraph must name the cost to an arm"
    assert "final" in features.__doc__ and "09:31 fires" in features.__doc__
    for name in ("ret15_pct", "ret30_pct"):
        assert "final" in vocabulary.FEATURES[name].meaning, name


# ----------------------------------------------------------------- the walk back to the previous trading day
FOUR_DAY_CLOSURES = [
    pytest.param(dt.date(2026, 12, 24), dt.date(2026, 12, 28), id="mon-28-dec-2026-after-an-early-close-and-christmas"),
    pytest.param(dt.date(2026, 9, 4), dt.date(2026, 9, 8), id="tue-8-sep-2026-after-labor-day"),
    pytest.param(dt.date(2027, 1, 15), dt.date(2027, 1, 19), id="tue-19-jan-2027-after-mlk-day"),
    pytest.param(dt.date(2026, 4, 2), dt.date(2026, 4, 6), id="mon-6-apr-2026-after-good-friday"),
    pytest.param(dt.date(2026, 12, 31), dt.date(2027, 1, 4), id="mon-4-jan-2027-across-the-year"),
]


@pytest.mark.parametrize(("previous", "day"), FOUR_DAY_CLOSURES)
def test_a_gap_was_unknown_after_a_four_day_closure(previous, day):
    """SHOULD-FIX 2 of the review: the previous trading day is four calendar days back after a Monday holiday (the Tuesday), a
    Friday holiday (the Monday) or a Christmas on a Friday. A walk of 3 (or 4 steps counted wrongly) turned the gap to unknown on
    every such day, silently, and every other test passed."""
    assert (day - previous).days == 4 and session_for(previous) is not None and session_for(day) is not None
    for offset in (1, 2, 3):
        assert session_for(day - dt.timedelta(days=offset)) is None, "a day between is open: not a four-day closure"
    closes = ramp(int(session_for(previous).minutes), 300.0, 0.0)
    bars = make_day(previous, closes) + make_day(day, ramp(20, 307.5, 0.0), first_open=307.5)
    fs = compute(bars, at(day, 5))
    assert fs.values["gap_pct"] == pytest.approx(2.5, abs=1e-9), fs.reasons.get("gap_pct")
    assert (day - previous).days <= features._GAP_WALK_DAYS


def test_the_gap_walk_was_shorter_than_the_longest_closure():
    """Over every trading day from 2020 to 2027 the previous trading day is at most four calendar days back (and four
    happens, 60 times); the walk is five, one more than the longest closure on the calendar."""
    longest, day = 0, dt.date(2020, 1, 2)
    while day < dt.date(2028, 1, 1):
        if is_trading_day(day):
            back = day - dt.timedelta(days=1)
            steps = 1
            while not is_trading_day(back):
                back -= dt.timedelta(days=1)
                steps += 1
            longest = max(longest, steps)
        day += dt.timedelta(days=1)
    assert longest == 4
    assert longest <= features._GAP_WALK_DAYS


# ------------------------------------------------------- point in time: a bar is read when it is FINAL, not when it closed
def _recorded(tmp_path, lag_s: float):
    """Three consecutive sessions written as the bot records them, each bar final ``lag_s`` after its minute ended, and the
    tape the loop would read at the close of the last one (``BarTape.load``: ``final_at`` counts)."""
    days = SESSIONS[-3:]
    by_day = {d: minute_bars(d, seed=70 + i, start=380.0 + 6 * i) for i, d in enumerate(days)}
    book = write_bars(tmp_path, by_day, lag_s=lag_s)
    day = days[-1]
    tape = features.BarTape.load(book, "TSLA", SOURCE, as_of=session_for(day).close + dt.timedelta(minutes=5),
                                 sessions=features.SEED_SESSIONS)
    return day, by_day, tape


def test_a_gap_was_read_off_a_bar_that_was_not_final_yet(tmp_path):
    """SHOULD-FIX 3 of the review. The 09:30 bar becomes final 40 s after its minute ends: at 09:31:05 the reader holds only the
    previous sessions, so ``gap_pct`` is unknown (and says there is no bar at the official open); at 09:31:45 it equals the hand
    arithmetic. A reader that took the closed bar before its final line would have the gap 40 s early."""
    day, by_day, tape = _recorded(tmp_path, lag_s=40.0)
    prev = SESSIONS[-2]
    want = (by_day[day][0].open / by_day[prev][-1].close - 1.0) * 100.0
    early = at(day, 1) + dt.timedelta(seconds=5)
    fs = compute(tape.one_minute_at(early), early)
    assert fs.values["gap_pct"] is None and "official open" in fs.reasons["gap_pct"]
    late = at(day, 1) + dt.timedelta(seconds=45)
    fs = compute(tape.one_minute_at(late), late)
    assert fs.values["gap_pct"] == pytest.approx(want, abs=1e-9)
    assert abs(want) > 0.1, "the two sessions must differ, or the test cannot tell the gap from zero"


def test_a_return_was_known_from_the_minute_the_bar_closed_not_the_minute_it_was_final(tmp_path):
    """The same lag for the returns: with every bar final 40 s late, ``ret15_pct`` is first known at 09:46:40 (the bar of
    09:45 is final), not at 09:46:00, and ``ret30_pct`` at 10:01:40."""
    day, by_day, tape = _recorded(tmp_path, lag_s=40.0)
    bars = by_day[day]

    def read(minute_and_seconds):
        now = at(day, 0) + dt.timedelta(seconds=minute_and_seconds)
        return compute(tape.one_minute_at(now), now).values

    assert read(16 * 60 + 5)["ret15_pct"] is None                      # 09:46:05: the 09:45 bar closed but is not final
    assert read(16 * 60 + 45)["ret15_pct"] == pytest.approx((bars[15].close / bars[0].close - 1.0) * 100.0, abs=1e-9)
    assert read(31 * 60 + 5)["ret30_pct"] is None
    assert read(31 * 60 + 45)["ret30_pct"] == pytest.approx((bars[30].close / bars[0].close - 1.0) * 100.0, abs=1e-9)
