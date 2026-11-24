"""The rule feature ``drive_adx5``: the opening drive's OWN ADX(14) (vocabulary 3, 22 Nov 2026).

The research brief of 22 Nov (``opening-drive-shadow-arms``) found that the loop's ``adx5`` is not the number the drive
records as ``od_adx``: it comes from the MACD/RSI strategy's ``read_five`` on gap-adjusted closes, and it is unknown
until the first five-minute bar of the day has closed (09:36). The drive's number is ``trend_strength_reading`` on RAW high,
low and close of the closed regular-session five-minute bars, and it is readable at the drive's first fire (09:31), when it
is the previous session's 15:55 value. An arm that says ``adx5 >= 20`` would be a different rule from the drive's own ADX
test and would add a "start at 09:36" effect. Every test is named after a mistake the feature could make.
"""
from __future__ import annotations

import datetime as dt
import math

import pytest

from tbot.config import DEFAULTS
from tbot.data.bars import Bar, BarSeries
from tbot.market_calendar import ET, session_for
from tbot.shadow_learning.compute import macd_rsi
from tbot.shadow_learning.compute import opening_drive as drive
from tbot.shadow_learning.rules import features, vocabulary
from tbot.shadow_learning.rules.frozen import VENUE_IS_REMOTE
from tests._rule_replay_support import SESSIONS, SOURCE, minute_bars, write_bars

DAYS = SESSIONS[-5:]                                   # five consecutive full sessions, the feature's look-back
DAY = DAYS[-1]
OPEN = session_for(DAY).open
FEATURE = "drive_adx5"


@pytest.fixture(scope="module")
def recorded(tmp_path_factory):
    data = tmp_path_factory.mktemp("bars")
    by_day = {d: minute_bars(d, seed=40 + i, drift=0.04 if d == DAY else 0.0) for i, d in enumerate(DAYS)}
    return write_bars(data, by_day), by_day


def _tape(book, as_of):
    return features.BarTape.load(book, "TSLA", SOURCE, as_of=as_of, sessions=features.SEED_SESSIONS)


def _at(recorded, minute: float, day: dt.date = DAY):
    book, _by_day = recorded
    now = session_for(day).open + dt.timedelta(minutes=minute, seconds=5)
    tape = _tape(book, session_for(day).close + dt.timedelta(minutes=5))
    return now, features.compute_bar_features(tape.one_minute_at(now), now=now, config=DEFAULTS)


def _the_drives_own_reading(fs, now):
    """What the drive computes for ``od_adx``, from the five-minute bars the drive's chart input holds
    (``interpret._drive_chart``): ``trend_strength_reading`` on that series, nothing else."""
    series5 = BarSeries("TSLA", "5m", list(fs.closed_five_minute))
    return drive.trend_strength_reading(series5, now=now, config=dict(DEFAULTS))


# ------------------------------------------------------------------------------ the declaration
def test_the_drive_adx_feature_was_not_declared_as_a_closed_bar_entry_feature():
    spec = vocabulary.FEATURES[FEATURE]
    assert spec.kind == "number" and spec.availability == "bars" and spec.scope == "entry"
    assert spec.closed_bars_only is True
    assert spec.grid == (10.0, 15.0, 20.0, 25.0, 30.0, 40.0) and spec.default == 20.0
    assert spec.grid == vocabulary.FEATURES["adx5"].grid, "the drive's ADX is read against the same grid as adx5"
    assert "trend_strength_reading" in spec.source and "od_adx" in spec.source
    # 24 Nov 2026 (vocabulary 4): three more features came in at version 4; drive_adx5 is still the one that came in at 3
    assert vocabulary.FEATURE_SINCE[FEATURE] == 3
    assert {k: v for k, v in vocabulary.FEATURE_SINCE.items() if v == 3} == {FEATURE: 3}


# ------------------------------------------------------------- equal to the number the drive records
def test_the_drive_adx_feature_differed_from_the_drives_own_reading(recorded):
    """The feature is ``trend_strength_reading`` on the same closed five-minute bars the drive reads: equal, to the last
    bit, at instants across five sessions (the brief allowed 0.055; on the 451 recorded ``od_adx`` rows of 10 to 20 Nov
    the difference was 0.0, see HANDOFF)."""
    checked = 0
    for day in DAYS[1:]:
        for minute in (1, 6, 33, 120, 241, 329, 389):
            now, fs = _at(recorded, minute, day)
            want = _the_drives_own_reading(fs, now)
            assert want is not None, (day, minute)
            assert fs.values[FEATURE] == want.adx, (day, minute)
            checked += 1
    assert checked == 28


def test_the_drive_adx_feature_was_not_the_number_the_drive_fired_on(recorded):
    """Not a copy of the code: the drive itself (``read_drive``, as the loop calls it) is run on a drifting session, and
    the ``od_adx`` it records, ``reading.trend.adx``, is the feature's value at that instant."""
    book, _by_day = recorded
    now = OPEN + dt.timedelta(minutes=60, seconds=5)
    tape = _tape(book, session_for(DAY).close + dt.timedelta(minutes=5))
    closed = tape.one_minute_at(now)
    fs = features.compute_bar_features(closed, now=now, config=DEFAULTS)
    reading = drive.read_drive(
        now=now, series=BarSeries("TSLA", "1m", list(fs.closed_one_minute)), config=dict(DEFAULTS), drive_log=None,
        venue_is_remote=VENUE_IS_REMOTE, final_only=True, source="webull",
        chart=drive.ChartInput(BarSeries("TSLA", "5m", list(fs.closed_five_minute)), "webull", None))
    assert reading.trend is not None, reading.why
    assert fs.values[FEATURE] == reading.trend.adx and math.isfinite(reading.trend.adx)


def test_the_loop_adx_was_used_where_the_drives_adx_was_meant(recorded):
    """``adx5`` (``read_five``, gap-adjusted closes) and the drive's number are different readings: the feature is not
    an alias. They differ at most of the instants of a session, so a rule that said ``adx5`` would be another rule."""
    differ = same = 0
    for minute in range(40, 380, 20):
        _now, fs = _at(recorded, minute)
        a, b = fs.values["adx5"], fs.values[FEATURE]
        assert a is not None and b is not None
        if abs(a - b) > 1e-9:
            differ += 1
        else:
            same += 1
    assert differ > same, (differ, same)


# ------------------------------------------------------------------------- readable at the first fire
def test_the_adx_feature_was_unreadable_at_the_drives_first_fire(recorded):
    """09:31:05: no five-minute bar of today has closed. ``adx5`` is unknown (``read_five`` says the newest bar is stale),
    but the drive's ADX is readable: it is the previous session's last value, as the ledger's first-row ``od_adx`` is.
    The arm must see what the drive recorded, or 75% of the drive's first fires would be a different test."""
    now, fs = _at(recorded, 1)
    assert fs.values["adx5"] is None
    assert fs.values[FEATURE] is not None
    previous = DAYS[-2]
    prev_close = session_for(previous).close
    book, _ = recorded
    tape = _tape(book, session_for(previous).close + dt.timedelta(minutes=5))
    after_final = prev_close + dt.timedelta(minutes=1)          # the 15:59 bar is final 25 s after 16:00
    at_close = features.compute_bar_features(tape.one_minute_at(after_final), now=after_final, config=DEFAULTS)
    assert fs.values[FEATURE] == pytest.approx(at_close.values[FEATURE], abs=1e-12)
    assert _the_drives_own_reading(fs, now).adx == fs.values[FEATURE]


# ------------------------------------------------------------------------------ unknown is not zero
def test_an_unreadable_chart_gave_the_drive_adx_feature_a_value(recorded):
    """Too few five-minute bars (the first sessions of a recording): ``None`` with its reason, never 0.0 and never the
    ``adx5`` value."""
    book, _by_day = recorded
    first = DAYS[0]
    now = session_for(first).open + dt.timedelta(minutes=40, seconds=5)
    tape = features.BarTape.load(book, "TSLA", SOURCE, as_of=session_for(first).close, sessions=1)
    fs = features.compute_bar_features(tape.one_minute_at(now), now=now, config=DEFAULTS)
    assert len(fs.closed_five_minute) < 28
    assert fs.values[FEATURE] is None
    assert fs.reasons[FEATURE], "an unknown feature says why"
    holds, why = features.condition_holds({"feature": FEATURE, "op": ">=", "value": 10.0}, fs.values)
    assert holds is False and "unknown" in why


def test_the_trend_strength_switch_was_not_read_by_the_feature(recorded):
    """The drive's ADX is off when ``trend_strength_enabled`` is false in the frozen config (``od_adx`` is then null).
    The feature follows the same switch, so a freeze that turned it off makes the arm unable to fire, never a default."""
    book, _ = recorded
    now = OPEN + dt.timedelta(minutes=90, seconds=5)
    tape = _tape(book, session_for(DAY).close + dt.timedelta(minutes=5))
    fs = features.compute_bar_features(tape.one_minute_at(now), now=now,
                                       config={**DEFAULTS, drive.TREND_ENABLED_KEY: False})
    assert fs.values[FEATURE] is None and fs.reasons[FEATURE]


def test_the_drive_adx_feature_read_a_forming_bar(recorded):
    """No feature reads a forming bar: a one-minute bar whose minute has not ended is dropped before the ADX is read, so
    rewriting it changes nothing."""
    book, _by_day = recorded
    now = OPEN + dt.timedelta(minutes=100, seconds=5)
    tape = _tape(book, session_for(DAY).close + dt.timedelta(minutes=5))
    closed = tape.one_minute_at(now)
    forming = Bar(ts=(OPEN + dt.timedelta(minutes=100)).astimezone(ET), open=380.0, high=480.0, low=300.0,
                  close=470.0, volume=9e9)
    plain = features.compute_bar_features(closed, now=now, config=DEFAULTS)
    with_forming = features.compute_bar_features([*closed, forming], now=now, config=DEFAULTS)
    assert with_forming.values[FEATURE] == plain.values[FEATURE]


def test_a_naive_clock_was_read_for_the_drive_adx_feature(recorded):
    book, _ = recorded
    tape = _tape(book, session_for(DAY).close + dt.timedelta(minutes=5))
    with pytest.raises(ValueError):
        features.compute_bar_features(tape.one_minute_at(OPEN + dt.timedelta(minutes=50)),
                                      now=(OPEN + dt.timedelta(minutes=50)).replace(tzinfo=None), config=DEFAULTS)


def test_adding_the_drive_adx_changed_what_the_old_features_read(recorded):
    """Adding a feature moved no other: every value the vocabulary had before is what ``read_five`` and ``read_regime``
    give, called on their own."""
    now, fs = _at(recorded, 150)
    five_bars = macd_rsi.closed_five_minute_bars(fs.closed_one_minute, now)
    profile = macd_rsi.profile_from_config(DEFAULTS, "TSLA")
    five = macd_rsi.read_five(five_bars, now, profile)
    assert five.state == "ok"
    assert fs.values["adx5"] == float(five.adx) and fs.values["rsi5"] == float(five.rsi)
