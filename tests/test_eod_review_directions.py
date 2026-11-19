"""Which way each shadow key LOOSENS, pinned to the code that reads it (18 Nov 2026).

A tuning line that says "loosen" and moves a key the wrong way is the worst error this review can make:
on 18 Nov at 14:19 ET `signal_desk_macd_cross_floor` was set to 0.0 as the lenient value, and the code
adds that floor to a cross's strength, so 0.0 was the strictest value of its grid (strengths 0.20-0.26
before, 0.01 after). Each test below runs the real function that reads the key (or, where that needs a
whole cycle, reads the one line that compares it) and checks that the value `next_value` calls "looser"
is the value that lets more through. A key added to `LOOSER_SIGN` without a test here fails
`test_every_looser_direction_is_pinned_to_the_code_that_reads_it`.
"""
from __future__ import annotations

import ast
import dataclasses
import re
from dataclasses import replace
from pathlib import Path

import pytest

from tbot.compute.marketview import build_view
from tbot.research import eod_review as er
from tbot.shadow_learning.compute import macd_rsi as m
from tbot.shadow_learning.research.lab_signals import macd_cross, mean_reversion
from tests.macd_rsi_support import (
    SIGNAL_DAY,
    now_after_close,
    one_minute,
    served_at,
    signal_tape,
    tape_through,
)
from tests.test_strategy_lab import NOW, _Chart, chain  # noqa: F401  (chain is a fixture)

SRC = Path(__file__).resolve().parents[1] / "src" / "tbot"
P = m.MacdRsiProfile(symbol="XYZ", rsi_low=30.0, rsi_high=70.0, rsi_exit=50.0, adx_flat=20.0,
                     window_start_min=5.0, window_end_min=330.0, take_profit_dollars=30.0,
                     max_fires_per_day=10, min_dte=5)


def _pin(key: str) -> None:
    """Marks the test as the pin of ``key``; the last test reads these calls from this file's own source."""
    assert key in er.LOOSER_SIGN


def _looser_tighter(key: str, current: float) -> tuple[float, float]:
    looser = er.next_value(key, current, "looser")
    tighter = er.next_value(key, current, "tighter")
    assert looser is not None and tighter is not None
    return looser, tighter


@pytest.fixture()
def view(chain):  # noqa: F811
    return build_view(chain, [], now=NOW, chart=_Chart())


class _Rsi:
    is_known = True

    def __init__(self, rsi: float) -> None:
        self.rsi = rsi

    def factor(self, d):
        return (1.0, "")


class _FreshCross:
    is_known = True
    just_crossed = "up"
    macd_histogram = 0.0                 # a bare crossover: the strength is the floor and nothing else

    def factor(self, d):
        return (1.0, "")


def _decide(sessions, now, profile):
    return m.evaluate_bars(served_at(one_minute(sessions), now), profile, now)


# ------------------------------------------------------------------ signal_desk (lab_signals.py)
def test_a_higher_mean_reversion_rsi_low_was_called_looser_but_read_fewer_dips(view):
    """lab_signals.py:259 `if r <= rsi_low: direction = "up"`: a HIGHER low reads more dips."""
    key = "signal_desk_mean_reversion_rsi_low"
    _pin(key)
    looser, tighter = _looser_tighter(key, 30.0)
    dip = dataclasses.replace(view, chart=_Rsi(30.5))
    assert mean_reversion(dip, rsi_low=30.0) is None
    assert mean_reversion(dip, rsi_low=looser).direction == "up"
    assert mean_reversion(dip, rsi_low=tighter) is None
    assert looser > 30.0 > tighter


def test_a_lower_mean_reversion_rsi_high_was_called_looser_but_read_fewer_peaks(view):
    """lab_signals.py:261 `elif r >= rsi_high: direction = "down"`: a LOWER high reads more peaks."""
    key = "signal_desk_mean_reversion_rsi_high"
    _pin(key)
    looser, tighter = _looser_tighter(key, 70.0)
    peak = dataclasses.replace(view, chart=_Rsi(69.5))
    assert mean_reversion(peak, rsi_high=70.0) is None
    assert mean_reversion(peak, rsi_high=looser).direction == "down"
    assert mean_reversion(peak, rsi_high=tighter) is None
    assert looser < 70.0 < tighter


def test_a_lower_macd_cross_floor_was_called_looser_but_weakened_every_cross(view):
    """lab_signals.py:318 `strength = min(0.75, floor + min(1.0, hist) * 0.55)`: the floor is ADDED to a
    cross's strength, so a HIGHER floor is the looser one and 0.0 is the strictest value of the grid."""
    key = "signal_desk_macd_cross_floor"
    _pin(key)
    looser, tighter = _looser_tighter(key, 0.20)
    cross = dataclasses.replace(view, chart=_FreshCross())
    strength = {name: macd_cross(cross, floor=value).confidence
                for name, value in (("looser", looser), ("now", 0.20), ("tighter", tighter), ("zero", 0.0))}
    assert strength["looser"] > strength["now"] > strength["tighter"] > strength["zero"]
    assert strength["zero"] == pytest.approx(0.0)
    # the 14:19 change: from 0.20 to 0.0 lowered every cross's strength by the whole floor, so the step
    # a line names from 0.0 must go UP
    assert er.next_value(key, 0.0, "looser") > 0.0
    assert er.next_value(key, 0.0, "tighter") is None                      # 0.0 is already the strictest end


# ------------------------------------------------------------------ macd_rsi (shadow_learning/compute/macd_rsi.py)
def test_a_higher_macd_rsi_rsi_low_was_called_looser_but_fired_less():
    """macd_rsi.py:610 `call = (r.rsi <= profile.rsi_low and ...)`: a HIGHER low fires more calls."""
    key = "macd_rsi_rsi_low"
    _pin(key)
    tape = signal_tape("call")
    k = tape.fires_at
    now, sessions = now_after_close(SIGNAL_DAY, k), tape_through(tape, k)
    rsi_now = _decide(sessions, now, P).reading.rsi
    current = rsi_now - 0.01                                               # just under the bar's RSI
    looser, tighter = _looser_tighter(key, current)
    assert _decide(sessions, now, replace(P, rsi_low=current)).status == "no-signal"
    assert _decide(sessions, now, replace(P, rsi_low=looser)).is_signal
    assert _decide(sessions, now, replace(P, rsi_low=tighter)).status == "no-signal"


def test_a_lower_macd_rsi_rsi_high_was_called_looser_but_fired_less():
    """macd_rsi.py:612 `put = (r.rsi >= profile.rsi_high and ...)`: a LOWER high fires more puts."""
    key = "macd_rsi_rsi_high"
    _pin(key)
    tape = signal_tape("put")
    k = tape.fires_at
    now, sessions = now_after_close(SIGNAL_DAY, k), tape_through(tape, k)
    rsi_now = _decide(sessions, now, P).reading.rsi
    current = rsi_now + 0.01
    looser, tighter = _looser_tighter(key, current)
    assert _decide(sessions, now, replace(P, rsi_high=current)).status == "no-signal"
    assert _decide(sessions, now, replace(P, rsi_high=looser)).is_signal
    assert _decide(sessions, now, replace(P, rsi_high=tighter)).status == "no-signal"


def test_a_higher_macd_rsi_adx_flat_was_called_looser_but_ignored_more_signals():
    """macd_rsi.py:617 `if r.adx < profile.adx_flat:` the signal is ignored: a LOWER line ignores fewer."""
    key = "macd_rsi_adx_flat"
    _pin(key)
    tape = signal_tape("call")
    k = tape.fires_at
    now, sessions = now_after_close(SIGNAL_DAY, k), tape_through(tape, k)
    adx = _decide(sessions, now, P).reading.adx
    # the tape's ADX may sit above the key's grid (5 to 40), so the step is applied to the tape's own value
    step = er.key_grid(key)[2]
    assert er.next_value(key, 20.0, "looser") < 20.0 < er.next_value(key, 20.0, "tighter")   # the table's direction
    current = adx + 0.01                                                   # just over the bar's ADX
    assert _decide(sessions, now, replace(P, adx_flat=current)).status == "flat-ignored"
    assert _decide(sessions, now, replace(P, adx_flat=current - step)).is_signal           # looser: a lower line
    assert _decide(sessions, now, replace(P, adx_flat=current + step)).status == "flat-ignored"


def test_a_lower_macd_rsi_last_signal_min_was_called_looser_but_shut_the_window_earlier():
    """macd_rsi.py:257 and :584 `last = open + window_end_min`; `first <= slot_close <= last`: a HIGHER
    last-signal minute keeps the window open for later bars."""
    key = "macd_rsi_last_signal_min"
    _pin(key)
    tape = signal_tape("call")
    k = tape.fires_at
    now, sessions = now_after_close(SIGNAL_DAY, k), tape_through(tape, k)
    minute_of_close = 5.0 * (k + 1)
    assert minute_of_close >= 66.5, "the fixture's signal bar must sit well inside the key's 60 to 385 grid"
    current = minute_of_close - 0.01                                       # the window ends just before the bar
    looser, tighter = _looser_tighter(key, current)
    assert _decide(sessions, now, replace(P, window_end_min=current)).status == "out-of-window"
    assert _decide(sessions, now, replace(P, window_end_min=looser)).is_signal
    assert _decide(sessions, now, replace(P, window_end_min=tighter)).status == "out-of-window"


# ------------------------------------------------------------------ the lines that read the rest
def _after(path: str, pattern: str) -> re.Match[str] | None:
    return re.search(pattern, (SRC / path).read_text(encoding="utf-8"))


def test_a_lower_opening_drive_move_threshold_was_called_looser_but_armed_the_drive_less():
    """opening_drive.py:1375: the drive is refused while `abs(move) + _MOVE_EPS < threshold`, so a LOWER
    threshold arms it on a smaller move. The threshold is the key itself (`TRIGGER_KEY`, `_trigger`)."""
    key = "opening_drive_move_threshold"
    _pin(key)
    path = "shadow_learning/compute/opening_drive.py"
    assert _after(path, r'TRIGGER_KEY = "opening_drive_move_threshold"')
    assert _after(path, r"return float\(config\.get\(TRIGGER_KEY, DEFAULTS\[TRIGGER_KEY\]\)\)")
    assert _after(path, r"threshold = _trigger\(config\)\n\s+if abs\(move\) \+ _MOVE_EPS < threshold:\n\s+return no\(")
    looser, tighter = _looser_tighter(key, 0.0015)
    assert looser < 0.0015 < tighter


def test_a_lower_macd_rsi_cooloff_min_was_called_looser_but_blocked_longer_after_a_sale():
    """app.py:7257: `if waited < cool: return blocked("cool-off ...")`, so a LOWER cool-off blocks for
    fewer minutes after a sale."""
    key = "macd_rsi_cooloff_min"
    _pin(key)
    assert _after("app.py", r'cool = float\(config\.get\("macd_rsi_cooloff_min", 0\.0\) or 0\.0\)\n'
                            r"\s+if last_sale is not None and cool > 0\.0:\n"
                            r"\s+waited = [^\n]+\n\s+if waited < cool:\n\s+return blocked\(")
    looser, tighter = _looser_tighter(key, 15.0)
    assert looser < 15.0 < tighter


def test_a_higher_confidence_refusal_cap_was_called_looser_but_recorded_fewer_rows():
    """learning/shadow.py:805: `if used >= ceiling: stats.rows_over_ceiling += 1` and no row is written, so a
    HIGHER ceiling records more of the day's what-if rows."""
    key = "shadow_confidence_refusal_max_rows_per_day"
    _pin(key)
    path = "learning/shadow.py"
    assert _after(path, r"ceiling = int\(config\.get\(CONFIDENCE_REFUSAL_DAILY_CEILING_KEY")
    assert _after(path, r"if used >= ceiling:\n\s+stats\.rows_over_ceiling \+= 1")
    looser, tighter = _looser_tighter(key, 100)
    assert looser > 100 > tighter


def test_every_looser_direction_is_pinned_to_the_code_that_reads_it():
    """A key in the direction table with no test above that calls `_pin(key)` fails here, whatever order the
    tests run in."""
    tree = ast.parse(Path(__file__).read_text(encoding="utf-8"))
    pinned: set[str] = set()
    for node in tree.body:
        if not (isinstance(node, ast.FunctionDef) and node.name.startswith("test_")):
            continue
        calls_pin = any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "_pin"
                        for n in ast.walk(node))
        if calls_pin:
            pinned |= {n.value.value for n in ast.walk(node) if isinstance(n, ast.Assign)
                       and any(isinstance(t, ast.Name) and t.id == "key" for t in n.targets)
                       and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str)}
    assert pinned == set(er.LOOSER_SIGN), sorted(set(er.LOOSER_SIGN) ^ pinned)
