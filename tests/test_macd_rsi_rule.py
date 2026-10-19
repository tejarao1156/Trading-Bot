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
from dataclasses import replace
from pathlib import Path

from tbot.compute import macd_rsi as m
from tbot.compute.indicators import macd, rsi
from tbot.data.bars import Bar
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
