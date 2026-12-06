"""The operator's MACD/RSI rule as a pure function: each test is named after the mistake it catches.

A DECISION to run the rule on paper, not a measured edge (docs/macd-rsi.md): nothing here says it makes
money. These tests say the rule does what the operator wrote and nothing else, on synthetic
Webull-shaped tapes (tests/macd_rsi_support.py) whose indicator values are re-derived with the
repository's own indicators before they are trusted.
"""

from __future__ import annotations

import ast
import dataclasses
import datetime as dt
import inspect
import itertools
from dataclasses import replace
from pathlib import Path

from tbot.compute.indicators import macd, rsi
from tbot.data.bars import Bar
from tbot.shadow_learning.compute import macd_rsi as m
from tests.macd_rsi_support import (
    BARS_PER_SESSION,
    SIGNAL_DAY,
    WARM_SESSIONS,
    _warm_closes,
    bucket_close,
    now_after_close,
    one_minute,
    served_at,
    signal_tape,
    tape_through,
)

P = m.MacdRsiProfile(symbol="XYZ", rsi_low=30.0, rsi_high=70.0, rsi_exit=50.0, adx_flat=20.0,
                     window_start_min=5.0, window_end_min=330.0, take_profit_dollars=30.0,
                     max_fires_per_day=10, min_dte=5)
FIVE = dt.timedelta(minutes=5)


def _decide(sessions, now, profile=P, *, utc=False):
    return m.evaluate_bars(served_at(one_minute(sessions, utc=utc), now), profile, now)


def _closes(sessions):
    return [c for _d, cs in sessions for c in cs]


# ---------------------------------------------------------------- the closed bar, the next bar
def test_a_signal_used_a_five_minute_bar_that_had_not_closed():
    tape = signal_tape("call")
    k = tape.fires_at
    bars = one_minute(tape_through(tape, k))
    close_k = bucket_close(SIGNAL_DAY, k)
    prior_slot = bucket_close(SIGNAL_DAY, k - 1) - FIVE
    # Four of the signal bar's five minutes have printed 20 s before it closes: it is FORMING.
    for now in (close_k - dt.timedelta(seconds=20), close_k + dt.timedelta(seconds=2)):
        d = m.evaluate_bars(served_at(bars, now), P, now)
        assert not d.is_signal, d.line()
        assert d.slot_ts == prior_slot, (now, d.slot_ts)   # it spoke about the bar that HAD closed
    # Six seconds after the close the fifth minute is final and the bar is a bar.
    now = close_k + dt.timedelta(seconds=6)
    assert m.evaluate_bars(served_at(bars, now), P, now).is_signal
    # And a bucket missing a minute is never built into a bar by the aggregation itself.
    partial = [b for b in bars if b.ts < close_k - dt.timedelta(minutes=1)]
    built = m.closed_five_minute_bars(partial, close_k + dt.timedelta(minutes=10))
    assert built[-1].ts == close_k - FIVE - FIVE, "a four-minute bucket was served as a bar"


def test_the_order_filled_on_the_bar_that_gave_the_signal():
    tape = signal_tape("call")
    k = tape.fires_at
    bars = one_minute(tape_through(tape, k))
    close_k = bucket_close(SIGNAL_DAY, k)
    first = m.evaluate_bars(served_at(bars, close_k + dt.timedelta(seconds=30)), P,
                            close_k + dt.timedelta(seconds=30))
    assert first.is_signal and first.reading.closes_at == close_k <= first.at
    assert first.signal_key == f"{(close_k - FIVE).astimezone(first.at.tzinfo).isoformat()}|call"
    # Acted on within the bar after the one that gave it ...
    now = close_k + dt.timedelta(seconds=299)
    assert m.evaluate_bars(served_at(bars, now), P, now).is_signal
    # ... and dropped once a whole bar older, whether the feed has moved on (+306 s: the next slot
    # has closed and was not served) or is still on the same bar (+301 s).
    for late in (301, 306, 400):
        now = close_k + dt.timedelta(seconds=late)
        d = m.evaluate_bars(served_at(bars, now), P, now)
        assert not d.is_signal and d.status == "stale", (late, d.line())


def test_a_stale_bar_produced_a_signal():
    tape = signal_tape("call")
    k = tape.fires_at
    bars = one_minute(tape_through(tape, k))
    # The feed stopped at the signal bar: eleven minutes later it is two bar periods old and more.
    now = bucket_close(SIGNAL_DAY, k) + dt.timedelta(minutes=11)
    d = m.evaluate_bars(served_at(bars, now), P, now)
    assert d.status == "stale" and not d.is_signal and d.side is None
    assert "minutes ago" in d.reason or "has not been served" in d.reason


def test_a_missing_bar_was_recorded_under_the_previous_bars_key():
    tape = signal_tape("call")
    k = tape.fires_at
    bars = one_minute(tape_through(tape, k - 1))             # the slot at k+? is not served
    now = bucket_close(SIGNAL_DAY, k) + dt.timedelta(seconds=30)
    d = m.evaluate_bars(served_at(bars, now), P, now)
    assert d.status == "stale"
    rec = d.record()
    assert rec["bar_ts"] == bucket_close(SIGNAL_DAY, k) - FIVE, "keyed by the bar that is missing"
    assert "rsi" not in rec and "hist" not in rec, "the older bar's numbers were filed under it"


# ---------------------------------------------------------------- which side, and the turn
def test_a_put_was_proposed_at_an_rsi_low():
    tape = signal_tape("call")
    k = tape.fires_at
    now = now_after_close(SIGNAL_DAY, k)
    assert _decide(tape_through(tape, k), now).side == "call"
    # One more bar with a sharp drop turns the histogram DOWN while RSI is still low: that is a
    # falling market, not a put (a put needs RSI high and the histogram over zero).
    last = tape.full_today[k]
    sessions = tape_through(tape, k)
    sessions[-1] = (SIGNAL_DAY, [*sessions[-1][1], last - 3.0])
    d = _decide(sessions, now_after_close(SIGNAL_DAY, k + 1))
    r = d.reading
    assert r.rsi <= 30 and r.hist < r.hist_prev and r.hist_prev >= r.hist_prev2, r
    assert d.side is None and d.status == "no-signal", d.line()


def test_a_call_was_proposed_at_an_rsi_high():
    tape = signal_tape("put")
    k = tape.fires_at
    now = now_after_close(SIGNAL_DAY, k)
    assert _decide(tape_through(tape, k), now).side == "put"
    last = tape.full_today[k]
    sessions = tape_through(tape, k)
    sessions[-1] = (SIGNAL_DAY, [*sessions[-1][1], last + 3.0])
    d = _decide(sessions, now_after_close(SIGNAL_DAY, k + 1))
    r = d.reading
    assert r.rsi >= 70 and r.hist > r.hist_prev and r.hist_prev <= r.hist_prev2, r
    assert d.side is None and d.status == "no-signal", d.line()


def test_the_histogram_turn_was_read_one_bar_late_or_early():
    tape = signal_tape("call")
    k = tape.fires_at
    # One bar EARLY: the histogram was still falling.
    before = _decide(tape_through(tape, k - 1), now_after_close(SIGNAL_DAY, k - 1))
    assert not before.is_signal, before.line()
    on = _decide(tape_through(tape, k), now_after_close(SIGNAL_DAY, k))
    assert on.is_signal
    # One bar LATE: the histogram is already rising (the turn was last bar); RSI is still low.
    for extra in (0.2, 0.4, 0.8, 1.2, 2.0):
        sessions = tape_through(tape, k)
        sessions[-1] = (SIGNAL_DAY, [*sessions[-1][1], tape.full_today[k] + extra])
        after = _decide(sessions, now_after_close(SIGNAL_DAY, k + 1))
        r = after.reading
        if r.rsi <= 30 and r.hist < 0 and r.hist > r.hist_prev and r.hist_prev > r.hist_prev2:
            assert not after.is_signal and "already rising" in after.reason, after.line()
            return
    raise AssertionError("no continuation kept RSI low with a rising histogram; fixture is wrong")


def test_a_flat_market_fired_a_trade():
    tape = signal_tape("call")
    k = tape.fires_at
    now = now_after_close(SIGNAL_DAY, k)
    sessions = tape_through(tape, k)
    adx = _decide(sessions, now).reading.adx
    flat = _decide(sessions, now, replace(P, adx_flat=adx + 5.0))
    assert flat.status == "flat-ignored" and flat.side == "call" and not flat.is_signal
    assert "flat" in flat.reason
    assert _decide(sessions, now, replace(P, adx_flat=adx - 5.0)).is_signal


def test_a_per_symbol_profile_was_ignored():
    tape = signal_tape("call")
    k = tape.fires_at
    now = now_after_close(SIGNAL_DAY, k)
    sessions = tape_through(tape, k)
    rsi_now = _decide(sessions, now).reading.rsi
    strict = replace(P, symbol="SPY", rsi_low=rsi_now - 3.0)
    d = _decide(sessions, now, strict)
    assert d.status == "no-signal", "a stricter profile for another symbol still fired"
    assert _decide(sessions, now, replace(P, symbol="QQQ", rsi_low=rsi_now + 3.0)).is_signal


# ---------------------------------------------------------------- the window
def test_a_signal_fired_outside_the_window():
    tape = signal_tape("call")
    k = tape.fires_at
    now = now_after_close(SIGNAL_DAY, k)
    sessions = tape_through(tape, k)
    late = replace(P, window_start_min=200.0, window_end_min=330.0)
    d = _decide(sessions, now, late)
    assert d.status == "out-of-window" and not d.is_signal and d.record() == {}
    early = replace(P, window_start_min=5.0, window_end_min=60.0)
    assert _decide(sessions, now, early).status == "out-of-window"


def test_the_window_ran_past_an_early_close():
    # Friday 27 Nov 2026 closes at 13:00 ET: a 15:00 window end must be the close, not 15:00.
    session = m.session_for(dt.date(2026, 11, 27))
    assert session is not None and session.is_early_close
    first, last = m.window_bounds(session, P)
    assert last == session.close and first == session.open + dt.timedelta(minutes=5)


# ---------------------------------------------------------------- warm-up across sessions
def _three_sessions_then_monday():
    days = [dt.date(2026, 10, 28), dt.date(2026, 10, 29), dt.date(2026, 10, 30)]
    warm = _warm_closes(BARS_PER_SESSION * 3 + 22)
    sessions = [(d, warm[i * BARS_PER_SESSION:(i + 1) * BARS_PER_SESSION])
                for i, d in enumerate(days)]
    sessions.append((dt.date(2026, 11, 2), warm[3 * BARS_PER_SESSION:]))
    return sessions


def test_the_warmup_crossed_a_session_in_utc():
    # Monday 2 Nov 2026 opens at 14:30 UTC (EST); the Friday before opened at 13:30 UTC (EDT). The
    # warm-up must run across the clock change and the weekend as ONE series, whether the vendor
    # stamps its bars in Eastern or in UTC.
    sessions = _three_sessions_then_monday()
    now = now_after_close(dt.date(2026, 11, 2), 21)
    et = _decide(sessions, now)
    assert et.status not in ("warming", "gap"), et.line()
    assert et.reading.holes == 0
    utc = _decide(sessions, now, utc=True)
    assert (utc.status, utc.reading.rsi, utc.reading.hist) == (
        et.status, et.reading.rsi, et.reading.hist)


def test_the_warmup_was_skipped_with_too_few_sessions():
    warm = _warm_closes(BARS_PER_SESSION + 22)
    sessions = [(WARM_SESSIONS[-1], warm[:BARS_PER_SESSION]), (SIGNAL_DAY, warm[BARS_PER_SESSION:])]
    d = _decide(sessions, now_after_close(SIGNAL_DAY, 21))
    assert d.status == "warming" and not d.is_signal and "warm-up" in d.reason


def test_a_hole_in_the_tape_was_read_as_consecutive_bars():
    tape = signal_tape("call")
    k = tape.fires_at
    bars = one_minute(tape_through(tape, k))
    # Lose one whole five-minute bucket two bars before the signal.
    gone = bucket_close(SIGNAL_DAY, k - 2)
    bars = [b for b in bars if not (gone - FIVE <= b.ts < gone)]
    now = now_after_close(SIGNAL_DAY, k)
    d = m.evaluate_bars(served_at(bars, now), P, now)
    assert d.status == "gap" and not d.is_signal, d.line()


# ---------------------------------------------------------------- ADX, by hand
def test_an_adx_flat_reading_disagreed_with_a_hand_computation():
    # Period 3, seven bars, worked on paper. True range is 2 on every bar. The up moves are 1 for
    # bars 1 to 3 (+DM 1) and the down moves 0.5, 0.5, 1 for bars 4 to 6 (-DM).
    #   i=3 sums: TR 6, +DM 3, -DM 0   -> +DI 50,     -DI 0       -> DX 100
    #   i=4 sums: TR 6, +DM 2, -DM 0.5 -> +DI 33.33,  -DI 8.333   -> DX 60
    #   i=5 sums: TR 6, +DM 4/3, -DM 5/6 -> +DI 22.22, -DI 13.89  -> DX 23.0769
    #   ADX[5]  = (100 + 60 + 23.0769) / 3                         = 61.0256
    #   i=6 sums: TR 6, +DM 8/9, -DM 14/9 -> +DI 14.815, -DI 25.926 -> DX 27.2727
    #   ADX[6]  = (61.0256 * 2 + 27.2727) / 3                      = 49.7746
    highs = [10, 11, 12, 13, 12.5, 12, 11]
    lows = [8, 9, 10, 11, 10.5, 10, 9]
    closes = [9, 10, 11, 12, 11, 10.5, 9.5]
    out = m.adx(highs, lows, closes, period=3)
    assert out[:5] == [None] * 5
    assert abs(out[5] - 61.0256) < 5e-4, out
    assert abs(out[6] - 49.7746) < 5e-4, out


def test_adx_read_a_series_with_no_range_as_a_trend():
    flat = [100.0] * 40
    out = m.adx(flat, flat, flat, period=14)
    assert out[27] == 0.0 and out[39] == 0.0       # no movement is no trend, not NaN and not None
    # A range with NO direction (inside bars: the same high and low every bar) is also no trend.
    out = m.adx([101.0] * 40, [99.0] * 40, [100.0] * 40, period=14)
    assert out[27] == 0.0 and out[39] == 0.0


# ---------------------------------------------------------------- the exit reading
def _down_turn_after(tape):
    """A continuation whose first extra bar turns the histogram down (found with the repository's
    indicators, so the fixture proves itself)."""
    k = tape.fires_at
    base = _closes(tape_through(tape, k))
    for drop in (0.5, 1.0, 2.0, 3.0, 4.0):
        series = [*base, base[-1] - drop]
        h = macd(series).histogram
        if h[-1] < h[-2]:
            return drop
    raise AssertionError("no drop turned the histogram down")


def test_the_indicator_exit_read_a_bar_that_closed_before_the_fill():
    tape = signal_tape("call")
    k = tape.fires_at
    close_k = bucket_close(SIGNAL_DAY, k)
    bars = one_minute(tape_through(tape, k))
    opened = close_k + dt.timedelta(seconds=20)            # filled after the signal bar closed
    now = close_k + dt.timedelta(seconds=40)
    er = m.exit_reading("call", served_at(bars, now), opened_at=opened, now=now, profile=P)
    assert er.fired is False and "since the fill" in er.why


def test_the_indicator_exit_read_a_put_lot_like_a_call_lot():
    tape = signal_tape("call")
    k = tape.fires_at
    close_k = bucket_close(SIGNAL_DAY, k)
    drop = _down_turn_after(tape)
    sessions = tape_through(tape, k)
    sessions[-1] = (SIGNAL_DAY, [*sessions[-1][1], tape.full_today[k] - drop])
    bars = one_minute(sessions)
    opened = close_k + dt.timedelta(seconds=20)
    now = bucket_close(SIGNAL_DAY, k + 1) + dt.timedelta(seconds=30)
    call = m.exit_reading("call", served_at(bars, now), opened_at=opened, now=now, profile=P)
    put = m.exit_reading("put", served_at(bars, now), opened_at=opened, now=now, profile=P)
    assert call.fired is True and "turned down" in call.why, call
    assert put.fired is False, put                      # the same bar is no reversal against a put
    assert call.bar_closes_at == bucket_close(SIGNAL_DAY, k + 1)


def test_the_indicator_exit_missed_rsi_crossing_back_through_fifty():
    tape = signal_tape("call")
    k = tape.fires_at
    close_k = bucket_close(SIGNAL_DAY, k)
    base = _closes(tape_through(tape, k))
    extra: list[float] = []
    price = base[-1]
    for _ in range(40):                                  # a strong rally until RSI crosses 50
        price += 1.5
        extra.append(price)
        r = rsi([*base, *extra], 14)
        if r[-2] <= 50 < r[-1]:
            break
    else:
        raise AssertionError("the rally never crossed 50; fixture is wrong")
    sessions = tape_through(tape, k)
    sessions[-1] = (SIGNAL_DAY, [*sessions[-1][1], *extra])
    bars = one_minute(sessions)
    now = bucket_close(SIGNAL_DAY, k + len(extra)) + dt.timedelta(seconds=30)
    er = m.exit_reading("call", served_at(bars, now), opened_at=close_k + dt.timedelta(seconds=20),
                        now=now, profile=P)
    assert er.fired is True and "crossed up through 50" in er.why, er
    put = m.exit_reading("put", served_at(bars, now), opened_at=close_k + dt.timedelta(seconds=20),
                         now=now, profile=P)
    assert "crossed" not in put.why


def test_the_indicator_exit_read_an_unreadable_chart_as_a_reversal():
    tape = signal_tape("call")
    k = tape.fires_at
    bars = one_minute(tape_through(tape, k))
    now = bucket_close(SIGNAL_DAY, k) + dt.timedelta(minutes=30)       # the feed stopped
    er = m.exit_reading("call", served_at(bars, now), opened_at=bucket_close(SIGNAL_DAY, k - 1),
                        now=now, profile=P)
    assert er.fired is None and "no chart" in er.why        # unknown sells nothing, never "no"/"yes"


# ---------------------------------------------------------------- the record-only pump/dump size
def _five(open_, close, i):
    ts = dt.datetime(2026, 10, 16, 9, 30, tzinfo=m.ET) + FIVE * i
    return Bar(ts=ts, open=open_, high=max(open_, close), low=min(open_, close), close=close,
               volume=1.0)


def test_the_pump_dump_size_was_not_a_multiple_of_the_median():
    # fifteen small down bars, four small up bars and one big up bar: the median ABSOLUTE move is
    # 0.1% (the mean is 0.145%, and the SIGNED median is -0.1%)
    bars = [_five(100.0, 100.1 if i % 5 == 0 else 99.9, i) for i in range(19)]
    bars.append(_five(100.0, 101.0, 19))
    bars.append(_five(100.0, 100.5, 20))                    # +0.5% against a 0.1% median
    pct, mult = m._pump_dump(bars)
    assert abs(pct - 0.5) < 1e-9 and abs(mult - 5.0) < 1e-9, (pct, mult)
    # a dump is signed
    bars[-1] = _five(100.0, 99.0, 20)
    pct, mult = m._pump_dump(bars)
    assert pct < 0 and abs(mult + 10.0) < 1e-9
    # unknown stays unknown: too few bars, or a median of zero
    assert m._pump_dump(bars[-10:])[1] is None
    flat = [_five(100.0, 100.0, i) for i in range(20)] + [_five(100.0, 101.0, 20)]
    assert m._pump_dump(flat)[1] is None


# ---------------------------------------------------------------- one entry point, no symbol in it
def test_the_pure_module_named_a_symbol():
    tree = ast.parse(Path(m.__file__).read_text())
    docstrings = {id(n.body[0].value) for n in ast.walk(tree)
                  if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef))
                  and n.body and isinstance(n.body[0], ast.Expr)
                  and isinstance(n.body[0].value, ast.Constant)}
    literals = [n.value for n in ast.walk(tree)
                if isinstance(n, ast.Constant) and isinstance(n.value, str)
                and id(n) not in docstrings]
    for symbol in ("TSLA", "SPY", "QQQ"):
        assert not [s for s in literals if symbol in s], f"{symbol} appears in the rule's code"


def test_the_entry_point_changed_shape_under_a_later_watcher():
    sig = inspect.signature(m.evaluate_bars)
    assert list(sig.parameters) == ["one_minute", "profile", "now"]
    fields = [f.name for f in dataclasses.fields(m.MacdRsiProfile)]
    assert fields[:1] == ["symbol"] and {"rsi_low", "rsi_high", "rsi_exit", "adx_flat",
                                         "window_start_min", "window_end_min",
                                         "take_profit_dollars", "max_fires_per_day",
                                         "min_dte", "rsi_period", "adx_period"} <= set(fields)
    assert dataclasses.is_dataclass(m.MacdRsiProfile) and m.MacdRsiProfile.__dataclass_params__.frozen


def test_a_naive_clock_was_guessed_as_utc():
    naive = dt.datetime(2026, 10, 16, 11, 30)
    # Refused by every layer that reads the clock (the aggregation under them refuses it too).
    for call in (lambda: m.evaluate_bars([], P, naive), lambda: m.read_five([], naive, P),
                 lambda: m.closed_five_minute_bars([], naive),
                 lambda: m.exit_reading("call", [], opened_at=naive, now=naive, profile=P)):
        try:
            call()
        except ValueError:
            continue
        raise AssertionError("a naive timestamp was accepted")


# ---------------------------------------------------------------- the decision, row by row, by hand
# Verifier findings G3 to G7 (19 Oct 2026): five single-token changes to the decision survived every
# test. Each test below fixes ONE reading by hand (no indicator is run, so every number can be
# checked on paper) and asks the real ``evaluate_bars`` what it concludes. ``read_five`` is replaced
# by the hand-built reading; the window, the slot clock, the flat filter and the one-bar freshness
# are the real ones. The indicators themselves are held by the tests above.
TUESDAY = dt.date(2026, 10, 20)


def _hand_reading(slot_close, *, rsi, hist, hist_prev, hist_prev2, adx=30.0):
    """A reading that says: the bar closing at ``slot_close`` is the newest, and these are its numbers."""
    return m.BarReading(
        state="ok", why="", bar_ts=slot_close - FIVE, closes_at=slot_close, age_s=30.0, n_bars=300,
        holes=0, close=400.0, rsi=rsi, rsi_prev=rsi, macd=0.0, signal=0.0, hist=hist,
        hist_prev=hist_prev, hist_prev2=hist_prev2, adx=adx)


def _decide_by_hand(monkeypatch, *, at_minutes, rsi=50.0, hist=0.0, hist_prev=0.0, hist_prev2=0.0,
                    adx=30.0, profile=P, seconds=30.0):
    """``evaluate_bars`` on TUESDAY with the slot that closed ``at_minutes`` after 09:30 ET and the
    reading above. The clock is ``seconds`` after that close (a prompt cycle)."""
    session = m.session_for(TUESDAY)
    slot_close = session.open + dt.timedelta(minutes=at_minutes)
    reading = _hand_reading(slot_close, rsi=rsi, hist=hist, hist_prev=hist_prev,
                            hist_prev2=hist_prev2, adx=adx)
    monkeypatch.setattr(m, "read_five", lambda five, now, prof: reading)
    now = slot_close + dt.timedelta(seconds=seconds)
    return m.evaluate_bars([], profile, now)


def _row(monkeypatch, **kw):
    d = _decide_by_hand(monkeypatch, at_minutes=120.0, **kw)      # the 11:30 close, mid-window
    return d.status, d.side


# A CALL, by hand: the histogram fell from -0.10 to -0.30 (under zero), then rose to -0.20.
# h[t] = -0.20 < 0, h[t] > h[t-1] (-0.20 > -0.30), h[t-1] <= h[t-2] (-0.30 <= -0.10).
CALL_BAR = {"hist": -0.20, "hist_prev": -0.30, "hist_prev2": -0.10}
# A PUT, by hand, the mirror: the histogram rose +0.10 -> +0.30 over zero, then fell to +0.20.
# h[t] = +0.20 > 0, h[t] < h[t-1] (0.20 < 0.30), h[t-1] >= h[t-2] (0.30 >= 0.10).
PUT_BAR = {"hist": 0.20, "hist_prev": 0.30, "hist_prev2": 0.10}


def test_the_rsi_low_line_was_moved_by_one_point(monkeypatch):
    """Verifier G3 (mutant M02a: ``rsi <= rsi_low - 1.0``; also M02b: ``rsi < rsi_low``).

    The CALL line is 30.0 and the rule reads "at or under" it, so by hand:

    * RSI 30.0 is ON the line: a CALL (``30.0 <= 30.0``). A line moved down one point (29.0) or a
      strict ``<`` would refuse it.
    * RSI 29.5 is 0.5 under the line: a CALL (``29.5 <= 30.0``). A line one point low (29.0) refuses it
      (``29.5 <= 29.0`` is false).
    * RSI 30.5 is 0.5 over the line: no signal, and a line one point HIGH (31.0) would take it.

    Every other leg is fixed at the baseline CALL bar, so only the RSI line decides.
    """
    for rsi_value in (10.0, 25.0, 29.5, 30.0):
        assert _row(monkeypatch, rsi=rsi_value, **CALL_BAR) == ("signal", "call"), rsi_value
    for rsi_value in (30.5, 31.0, 40.0):
        assert _row(monkeypatch, rsi=rsi_value, **CALL_BAR) == ("no-signal", None), rsi_value
    # a profile with another line moves the same boundary by exactly that line, not by one point
    line_25 = replace(P, rsi_low=25.0)
    assert _row(monkeypatch, rsi=25.0, profile=line_25, **CALL_BAR) == ("signal", "call")
    assert _row(monkeypatch, rsi=25.5, profile=line_25, **CALL_BAR) == ("no-signal", None)


def test_a_put_was_taken_without_all_three_of_its_conditions(monkeypatch):
    """Verifier G5 (mutants X03, Y01, Y02: the PUT side was looser than its mirror and no test saw it).

    A PUT needs, all together, RSI at or over 70.0, the histogram over zero, and the histogram just
    turned down (it fell on this bar and had NOT already been falling). By hand, from the baseline
    PUT bar (``h`` +0.20, ``h[t-1]`` +0.30, ``h[t-2]`` +0.10):

    * X03, "already falling" leg gone: h = (+0.20, +0.30, +0.40) fell on two bars in a row
      (0.40 -> 0.30 -> 0.20), so ``h[t-1] >= h[t-2]`` is ``0.30 >= 0.40``, false: this is not the turn.
    * Y01, "over zero" leg gone: h = (-0.10, -0.05, -0.20) is under zero but did turn down
      (``-0.10 < -0.05`` and ``-0.05 >= -0.20``): a PUT needs the histogram OVER zero. Exactly 0.0
      is not over zero either.
    * Y02, line five points low: RSI 66.0 and 69.5 are under the 70.0 line (a line at 65.0 would take
      both); RSI 70.0 is ON the line and 70.5 over it, and both are PUTs.
    """
    for rsi_value in (70.0, 70.5, 85.0):
        assert _row(monkeypatch, rsi=rsi_value, **PUT_BAR) == ("signal", "put"), rsi_value
    for rsi_value in (69.5, 66.0, 65.0, 50.0):                     # Y02
        assert _row(monkeypatch, rsi=rsi_value, **PUT_BAR) == ("no-signal", None), rsi_value
    # X03: falling on two bars in a row
    d = _decide_by_hand(monkeypatch, at_minutes=120.0, rsi=75.0, hist=0.20, hist_prev=0.30,
                        hist_prev2=0.40)
    assert (d.status, d.side) == ("no-signal", None) and "already falling" in d.reason, d.line()
    # Y01: the histogram under zero, and exactly on zero
    d = _decide_by_hand(monkeypatch, at_minutes=120.0, rsi=75.0, hist=-0.10, hist_prev=-0.05,
                        hist_prev2=-0.20)
    assert (d.status, d.side) == ("no-signal", None) and "not over zero" in d.reason, d.line()
    assert _row(monkeypatch, rsi=75.0, hist=0.0, hist_prev=0.05, hist_prev2=0.0) == ("no-signal", None)
    # not turned at all: the histogram is level, then rising
    assert _row(monkeypatch, rsi=75.0, hist=0.30, hist_prev=0.30, hist_prev2=0.10) == ("no-signal", None)
    assert _row(monkeypatch, rsi=75.0, hist=0.40, hist_prev=0.30, hist_prev2=0.10) == ("no-signal", None)


def test_a_call_was_taken_with_the_histogram_over_zero(monkeypatch):
    """Verifier G6 (mutant X04: the CALL's ``hist < 0`` leg removed).

    The operator's CALL is "MACD and RSI at the lowest". A histogram that has already climbed over
    zero is not at its lowest, however sharp the turn. By hand, with RSI 25.0 (under the 30.0 line):

    * h = (-0.20, -0.30, -0.10), the baseline: under zero, rose from -0.30: a CALL.
    * h = (+0.10, -0.05, 0.00): rose from -0.05 (``0.10 > -0.05``) after a fall (``-0.05 <= 0.00``)
      but it is OVER zero, so no CALL.
    * h = (0.00, -0.05, 0.00): exactly zero is not under zero, so no CALL.
    """
    assert _row(monkeypatch, rsi=25.0, **CALL_BAR) == ("signal", "call")
    d = _decide_by_hand(monkeypatch, at_minutes=120.0, rsi=25.0, hist=0.10, hist_prev=-0.05,
                        hist_prev2=0.0)
    assert (d.status, d.side) == ("no-signal", None) and "not under zero" in d.reason, d.line()
    assert _row(monkeypatch, rsi=25.0, hist=0.0, hist_prev=-0.05, hist_prev2=0.0) == ("no-signal", None)


def test_the_fifteen_hundred_close_was_left_out_of_the_window(monkeypatch):
    """Verifier G7 (mutant X05: ``first <= slot_close <= last`` became ``... < last``).

    The window is the bar CLOSES from 09:35 to 15:00 ET, both ends included. By hand: the session
    opens 09:30, so ``window_start_min`` 5 gives 09:35 and ``window_end_min`` 330 gives
    09:30 + 330 min = 15:00; the 15:00 bar is the 66th five-minute bar of the day (66 x 5 = 330).

    * ``window_bounds`` returns exactly (09:35, 15:00).
    * The slot that closed at 15:00 (330 minutes after the open) is read, not ``out-of-window``: with
      a CALL reading it is a signal. The slot that closed at 09:35 (5 minutes) likewise.
    * The slot that closed at 15:05 (335 minutes) is ``out-of-window``, and so is the one at 15:30.
    """
    session = m.session_for(TUESDAY)
    first, last = m.window_bounds(session, P)
    assert (first.astimezone(m.ET).strftime("%H:%M"), last.astimezone(m.ET).strftime("%H:%M")) == (
        "09:35", "15:00")
    for minutes, label in ((330.0, "15:00"), (5.0, "09:35"), (325.0, "14:55")):
        d = _decide_by_hand(monkeypatch, at_minutes=minutes, rsi=25.0, **CALL_BAR)
        assert d.status == "signal" and d.in_window, (label, d.line())
        assert d.slot_ts == session.open + dt.timedelta(minutes=minutes - 5.0), label
    for minutes, label in ((335.0, "15:05"), (360.0, "15:30")):
        d = _decide_by_hand(monkeypatch, at_minutes=minutes, rsi=25.0, **CALL_BAR)
        assert d.status == "out-of-window" and not d.in_window and d.record() == {}, (label, d.line())
        assert "outside" in d.reason, d.reason


def test_the_last_signal_close_of_a_real_tape_was_left_out_of_the_window():
    """Verifier G7 again, on real bars: the same boundary through the whole chain.

    ``signal_tape`` fires on bar ``k`` of the signal day, which closes ``5 x (k + 1)`` minutes after the
    09:30 open. A window whose last close IS that close (``window_end_min`` = 5 x (k + 1)) must still
    take the signal; one that ends a bar earlier (5 x k) must not read it at all.
    """
    tape = signal_tape("call")
    k = tape.fires_at
    now = now_after_close(SIGNAL_DAY, k)
    sessions = tape_through(tape, k)
    ends_on_it = replace(P, window_end_min=5.0 * (k + 1))
    assert _decide(sessions, now, ends_on_it).is_signal
    ends_before = replace(P, window_end_min=5.0 * k)
    d = _decide(sessions, now, ends_before)
    assert d.status == "out-of-window" and not d.is_signal, d.line()


def _jump(bars, offsets):
    """The same bars with every price of each Eastern date moved by ``offsets[date]`` (0 when absent)."""
    out = []
    for b in bars:
        off = offsets.get(b.ts.astimezone(m.ET).date(), 0.0)
        out.append(Bar(ts=b.ts, open=b.open + off, high=b.high + off, low=b.low + off,
                       close=b.close + off, volume=b.volume))
    return out


def test_the_overnight_gap_reached_the_indicator_input():
    """Verifier G4 (mutant M08b: ``.regular_session().gap_adjusted()`` became ``.regular_session()``).

    RSI and MACD are recursive, so one overnight jump would bend every later reading. The reader
    differences the jump out (``gap_adjusted``), which means a pure OVERNIGHT move changes nothing.
    By hand: move every price of the three warm-up sessions by +12.00, -9.00 and +20.00 and leave the
    signal day alone. Inside a session nothing changes (every difference is the same), and the three
    boundaries now carry jumps of -21.00, +29.00 and -20.00 (the next session's shift less this
    one's), 5 to 7 percent of a 400.00 price. Closing each jump gives the original path back, so RSI,
    the histogram (three bars) and ADX must equal those of the gapless tape to 1e-6 and the CALL must
    still fire. With the jumps left in the input the same readings are far off.
    """
    tape = signal_tape("call")
    k = tape.fires_at
    now = now_after_close(SIGNAL_DAY, k)
    plain = one_minute(tape_through(tape, k))
    d0, d1, d2 = WARM_SESSIONS
    jumped = _jump(plain, {d0: 12.0, d1: -9.0, d2: 20.0})
    # the fixture really has overnight jumps, of the size stated above
    gaps = [round(cur.open - prev.close, 6) for prev, cur in itertools.pairwise(jumped)
            if cur.ts.astimezone(m.ET).date() != prev.ts.astimezone(m.ET).date()]
    assert gaps == [-21.0, 29.0, -20.0], gaps
    gapless = m.evaluate_bars(served_at(plain, now), P, now)
    gapped = m.evaluate_bars(served_at(jumped, now), P, now)
    assert gapless.is_signal, gapless.line()
    a, b = gapless.reading, gapped.reading
    for field in ("rsi", "macd", "signal", "hist", "hist_prev", "hist_prev2", "adx"):
        assert abs(getattr(a, field) - getattr(b, field)) < 1e-6, (field, getattr(a, field),
                                                                   getattr(b, field))
    assert gapped.is_signal, gapped.line()


# ---------------------------------------------------------------- UI-N10: the reason after the close
def test_the_reading_said_before_the_window_after_the_close():
    """After the close the reading said "before the 09:35 ET window": the slot test is skipped outside the
    session, so the first branch of the reason always read "before". It is after the close, and the
    first bar close the rule reads is the NEXT session's."""
    tape = signal_tape("call")
    k = tape.fires_at
    sessions = tape_through(tape, k)
    session = m.session_for(SIGNAL_DAY)
    for hour, minute in ((16, 0), (16, 1), (17, 30), (23, 59)):
        now = dt.datetime.combine(SIGNAL_DAY, dt.time(hour, minute), tzinfo=m.ET)
        d = _decide(sessions, now)
        assert d.status == "out-of-window" and not d.is_signal, (hour, minute, d.line())
        assert "before" not in d.reason, (hour, minute, d.reason)
        assert "after the close" in d.reason and f"{session.close.astimezone(m.ET):%H:%M} ET" in d.reason, d.reason
        assert "09:35" in d.reason                       # the window it waits for is still named
    # the other two cases keep their own words
    pre = dt.datetime.combine(SIGNAL_DAY, dt.time(8, 0), tzinfo=m.ET)
    assert "before the 09:35 ET window" in _decide(sessions, pre).reason
    first_minute = dt.datetime.combine(SIGNAL_DAY, dt.time(9, 31), tzinfo=m.ET)
    assert "before the 09:35 ET window" in _decide(sessions, first_minute).reason
    late = replace(P, window_start_min=5.0, window_end_min=60.0)
    assert "is outside the" in _decide(sessions, now_after_close(SIGNAL_DAY, k), late).reason


def test_the_reading_after_an_early_close_names_the_early_close():
    session = m.session_for(dt.date(2026, 11, 27))
    assert session is not None and session.is_early_close
    now = dt.datetime.combine(dt.date(2026, 11, 27), dt.time(14, 0), tzinfo=m.ET)
    d = m.evaluate_bars([], P, now)
    assert d.status == "out-of-window" and "before" not in d.reason and "13:00 ET" in d.reason, d.reason
