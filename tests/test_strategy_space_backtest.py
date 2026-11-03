"""The strategy-space backtest: each test is named after the mistake it catches.

A DECISION to measure the 18 adapted signals on this repository's own data, not a measured edge
(docs/strategy-space.md section 10). These tests say the harness does what the pre-registration says and
nothing else, on synthetic fixtures in the exact formats the real data has
(tests/strategy_space_backtest_support.py). Nothing here reads the operator's disk.
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import itertools
import json
import sys
import types as pytypes
from pathlib import Path

import numpy as np
import pytest

from tbot.compute.indicators import rsi
from tbot.market_calendar import ET, session_for
from tbot.strategy_space import backtest as bt
from tbot.strategy_space.types import Bar, Fire, SignalSpec
from tests.strategy_space_backtest_support import (
    EARLY_CLOSE_DAY,
    SENTINEL,
    book_contract,
    et,
    flat,
    ns_of,
    regular_starts,
    session_rows,
    snapshot_rows,
    tape_dir,
    trading_days,
    webull_minutes,
    write_book,
    write_daily_file,
    write_decoy_files,
    write_tape,
    write_webull_bars,
)


@pytest.fixture(autouse=True)
def _no_home_directory(tmp_path_factory, monkeypatch):
    """Nothing here may read the operator's real ``~/.trading-bot``."""
    monkeypatch.setenv("TBOT_DATA_DIR", str(tmp_path_factory.mktemp("no-home")))


# ------------------------------------------------------------------ a world on disk
def drift(i: int):
    """Session ``i``'s adjusted price path: one slow drift across all sessions, so RSI stays high."""
    return lambda k: 100.0 + 0.002 * (i * 390 + k) + 0.05 * ((k * 7) % 5 - 2)


def build_world(root: Path, *, n_days: int = 30, split_day: int | None = 20, split_ratio: float = 5.0,
                first: dt.date = dt.date(2026, 6, 1), sentinels: int = 0, skip: dict | None = None,
                extra_rows: list | None = None, name: str = "timeseries.get_range.a929db2d00.bin",
                path=None):
    """A data directory with a tape and a daily file. ``split_day`` is the index of the first session
    on the NEW basis; the tape before it is the adjusted path times ``split_ratio`` (unadjusted)."""
    days = trading_days(first, n_days)
    rows: list[tuple] = []
    closes: dict[dt.date, float] = {}
    for i, day in enumerate(days):
        fn = (path or drift)(i)
        scale = split_ratio if (split_day is not None and i < split_day) else 1.0
        rows += session_rows(day, fn, scale=scale, instrument_id=1000 + i,
                             skip=(skip or {}).get(day, ()))
        closes[day] = fn(len(regular_starts(day)))
    rows += extra_rows or []
    write_tape(tape_dir(root) / name, rows, sentinels=sentinels)
    write_daily_file(root, closes)
    return days, closes


def session_closes(tape: bt.MinuteTape) -> list[float]:
    last = np.append(np.flatnonzero(np.diff(tape.session)), len(tape) - 1)
    return [float(tape.close[i]) for i in last]


def crossings_below(closes: list[float], level: float = 35.0) -> list[int]:
    r = rsi(closes, 14, 15)          # the repository's RSI withholds the first 180 bars by default
    return [i for i in range(1, len(r))
            if r[i - 1] is not None and r[i] is not None and r[i - 1] >= level > r[i]]


# ------------------------------------------------------------------ the tape
def test_the_tape_was_used_without_split_adjustment(tmp_path):
    days, closes = build_world(tmp_path, n_days=30, split_day=20, split_ratio=5.0)
    daily = bt.load_daily(tmp_path)
    tape = bt.load_tape(tmp_path, daily.closes, expected_splits=(5.0,))
    adjusted = session_closes(tape)
    raw = [closes[d] * (5.0 if i < 20 else 1.0) for i, d in enumerate(days)]
    # The unadjusted series falls 80% on the split day and RSI14 crosses below 35: a FALSE fire.
    assert crossings_below(raw) == [20], "the fixture no longer produces the false fire it stands for"
    # The loaded tape is continuous across the split, so that fire does not exist.
    assert crossings_below(adjusted) == []
    assert max(abs(b / a - 1.0) for a, b in itertools.pairwise(adjusted)) < 0.01
    [split] = tape.info["splits"]
    assert split["date"] == days[20].isoformat() and split["ratio"] == 5.0
    assert abs(split["measured"] - 5.0) < 0.05
    # And the minutes themselves are adjusted, not only the session closes.
    assert float(tape.close[0]) == pytest.approx(drift(0)(1), rel=1e-9)


def test_a_split_that_was_not_the_stated_ratio_was_accepted(tmp_path):
    build_world(tmp_path, n_days=30, split_day=20, split_ratio=4.0)
    daily = bt.load_daily(tmp_path)
    with pytest.raises(bt.BacktestError, match=r"(?i)split|regime"):
        bt.load_tape(tmp_path, daily.closes, expected_splits=(5.0,))


def test_a_split_that_was_not_in_the_data_was_assumed(tmp_path):
    build_world(tmp_path, n_days=30, split_day=None)
    daily = bt.load_daily(tmp_path)
    with pytest.raises(bt.BacktestError, match=r"(?i)regime|split"):
        bt.load_tape(tmp_path, daily.closes, expected_splits=(5.0,))
    # With no split expected the same tape loads, untouched.
    tape = bt.load_tape(tmp_path, daily.closes, expected_splits=())
    assert tape.info["splits"] == []


def test_a_sentinel_price_reached_an_indicator(tmp_path):
    build_world(tmp_path, n_days=30, split_day=20, sentinels=4)
    daily = bt.load_daily(tmp_path)
    tape = bt.load_tape(tmp_path, daily.closes, expected_splits=(5.0,))
    assert tape.info["dropped_sentinel_rows"] == 4
    for column in (tape.open, tape.high, tape.low, tape.close):
        assert np.isfinite(column).all() and float(column.max()) < 1_000
    assert SENTINEL * 1e-9 > bt.SENTINEL_CEILING_DOLLARS    # the fixture's rows really are above the line
    # Every RSI14 value on the loaded closes is an ordinary number.
    assert all(0.0 <= x <= 100.0 for x in rsi(session_closes(tape), 14, 15) if x is not None)


def test_an_extended_hours_minute_entered_a_regular_session_bar(tmp_path):
    assert session_for(EARLY_CLOSE_DAY).close.astimezone(ET).hour == 13, "fixture: not an early close"
    first = EARLY_CLOSE_DAY - dt.timedelta(days=18)
    days = trading_days(first, 14)
    assert EARLY_CLOSE_DAY in days
    rows, closes = [], {}
    for i, day in enumerate(days):
        fn = drift(i)
        rows += session_rows(day, fn, instrument_id=i)
        closes[day] = fn(len(regular_starts(day)))
    # What a naive 09:30-16:00 filter would keep on the early-close day: bars after the 13:00 close.
    wild = 999.0
    rows += [(ns_of(et(EARLY_CLOSE_DAY, h, m)), 77, wild, wild, wild, wild, 5.0)
             for h, m in ((13, 0), (13, 30), (15, 30), (15, 59))]
    write_tape(tape_dir(tmp_path) / "timeseries.get_range.261cf2c700.bin", rows)
    write_daily_file(tmp_path, closes)
    tape = bt.load_tape(tmp_path, bt.load_daily(tmp_path).closes, expected_splits=())
    assert float(tape.close.max()) < 200, "an extended-hours bar is in the regular-session tape"
    for i in range(len(tape)):
        start = bt.from_ns(int(tape.start_ns[i]))
        session = session_for(start.date())
        assert session is not None and session.open <= start < session.close, start
    per_day = Counter_by_day(tape)
    assert per_day[EARLY_CLOSE_DAY] == 210                      # 09:30 to 13:00, calendar-driven
    assert per_day[days[0]] == 390
    assert tape.info["dropped_extended_hours_rows"] >= 6 * len(days) + 4


def Counter_by_day(tape: bt.MinuteTape) -> dict[dt.date, int]:
    counts: dict[dt.date, int] = {}
    for s in tape.session:
        counts[tape.sessions[int(s)]] = counts.get(tape.sessions[int(s)], 0) + 1
    return counts


def test_a_tape_file_was_picked_by_its_name_alone(tmp_path):
    build_world(tmp_path, n_days=14, split_day=None)
    write_decoy_files(tmp_path)
    # A second real tape file, named differently: chosen by its header all the same.
    found = bt.tape_files(tape_dir(tmp_path))
    names = [p.name for p in found]
    assert names == ["timeseries.get_range.a929db2d00.bin"], names
    tape = bt.load_tape(tmp_path, bt.load_daily(tmp_path).closes, expected_splits=())
    assert tape.info["files"] == ["timeseries.get_range.a929db2d00.bin"]


def test_an_unreadable_tape_file_ended_in_a_traceback(tmp_path):
    build_world(tmp_path, n_days=14, split_day=None)
    (tape_dir(tmp_path) / "timeseries.get_range.261cf2c700.bin").write_text(
        bt.TAPE_HEADER + "\nnot-a-time,33,2,1,x,y,z,w,v\n")
    with pytest.raises(bt.BacktestError, match="cannot be read"):
        bt.load_tape(tmp_path, bt.load_daily(tmp_path).closes, expected_splits=())


def test_a_missing_minute_was_filled(tmp_path):
    days = trading_days(dt.date(2026, 6, 1), 14)
    gap_day = days[5]
    skip = {gap_day: (10, 11, 200)}
    build_world(tmp_path, n_days=14, split_day=None, skip=skip)
    tape = bt.load_tape(tmp_path, bt.load_daily(tmp_path).closes, expected_splits=())
    assert tape.info["missing_minutes"] == 3
    present = {int(x) for x in tape.start_ns}
    starts = regular_starts(gap_day)
    for k in (10, 11, 200):
        assert ns_of(starts[k]) not in present, f"minute {k} was invented"
    assert len(tape) == sum(len(regular_starts(d)) for d in days) - 3


# ------------------------------------------------------------------ the underlying tier


def ramp_path(per_minute: float = 0.01, level: float = 100.0):
    """Session ``i`` climbs ``per_minute`` a minute from ``level + 10 i``: every fill has a known price."""
    return lambda i: (lambda k: level + 10.0 * i + per_minute * k)


@pytest.fixture
def ramp_tape(tmp_path):
    days, _ = build_world(tmp_path, n_days=14, split_day=None, path=ramp_path())
    tape = bt.load_tape(tmp_path, bt.load_daily(tmp_path).closes, expected_splits=())
    return tape, days


def price(i: int, k: int, per_minute: float = 0.01) -> float:
    return 100.0 + 10.0 * i + per_minute * k


def fire_at(day: dt.date, hour: int, minute: int, side="call", sid="S-TEST") -> Fire:
    return Fire(strategy_id=sid, side=side, bar_end=et(day, hour, minute))


def bar_end_actionable(fire: Fire) -> dt.datetime:
    return fire.bar_end


def at_0945_next_session(fire: Fire) -> dt.datetime | None:
    nxt = bt.calendar_next_session_open(fire.bar_end.astimezone(ET).date())
    return None if nxt is None else nxt.replace(hour=9, minute=45)


def bp(entry: float, leave: float) -> float:
    return (leave / entry - 1.0) * 1e4


def test_the_backtest_entered_on_the_bar_that_gave_the_signal(ramp_tape):
    tape, days = ramp_tape
    day = days[3]
    # The 5-minute bar 10:00-10:05 closed at 10:05; the signal exists from 10:05.
    score = bt.score_underlying([fire_at(day, 10, 5)], tape=tape, side="call", intraday=True,
                                actionable=bar_end_actionable, hurdle_bp=0.0)
    k = 35                                                  # 10:05 is minute 35 of the session
    assert score.samples_bp == [pytest.approx(bp(price(3, k), price(3, k + 61)), rel=1e-9)]
    # Entering on the signal bar itself (the 10:04 minute, which closed AT 10:05) would give this:
    assert score.samples_bp[0] != pytest.approx(bp(price(3, k - 1), price(3, k + 60)), rel=1e-6)
    assert score.entry_dates == [day]


def test_a_daily_fire_entered_before_0945(ramp_tape):
    tape, days = ramp_tape
    day, nxt = days[3], days[4]
    fire = Fire(strategy_id="S-DAILY", side="call", bar_end=session_for(day).close)
    score = bt.score_underlying([fire], tape=tape, side="call", intraday=False,
                                actionable=at_0945_next_session, hurdle_bp=0.0)
    k = 15                                                  # 09:45 is minute 15
    assert score.samples_bp == [pytest.approx(bp(price(4, k), price(4, k + 61)), rel=1e-9)]
    assert score.entry_dates == [nxt]
    assert score.samples_bp[0] != pytest.approx(bp(price(4, 0), price(4, 61)), rel=1e-6)   # the 09:30 open


def test_a_put_outcome_kept_the_calls_sign(ramp_tape):
    tape, days = ramp_tape
    fires = [fire_at(days[2], 10, 30)]
    call = bt.score_underlying(fires, tape=tape, side="call", intraday=True,
                               actionable=bar_end_actionable, hurdle_bp=0.0).samples_bp[0]
    put = bt.score_underlying(fires, tape=tape, side="put", intraday=True,
                              actionable=bar_end_actionable, hurdle_bp=0.0).samples_bp[0]
    assert call > 0, "the price rose, so a call gained"
    assert put == pytest.approx(-call, rel=1e-12), "the price rose, so a put LOST by the same amount"


def test_the_hurdle_was_not_subtracted(ramp_tape):
    tape, days = ramp_tape
    fires = [fire_at(days[2], 10, 30)]
    plain = bt.score_underlying(fires, tape=tape, side="call", intraday=True,
                                actionable=bar_end_actionable, hurdle_bp=0.0).samples_bp[0]
    net = bt.score_underlying(fires, tape=tape, side="call", intraday=True,
                              actionable=bar_end_actionable, hurdle_bp=7.5).samples_bp[0]
    assert net == pytest.approx(plain - 7.5, abs=1e-9)
    # The hurdle comes off a put's outcome too, after the sign (a put that fell 7 bp does not win).
    put = bt.score_underlying(fires, tape=tape, side="put", intraday=True,
                              actionable=bar_end_actionable, hurdle_bp=7.5).samples_bp[0]
    assert put == pytest.approx(-plain - 7.5, abs=1e-9)


def test_the_exit_ran_past_the_1540_cutoff(ramp_tape):
    tape, days = ramp_tape
    day = days[5]
    score = bt.score_underlying([fire_at(day, 15, 0)], tape=tape, side="call", intraday=True,
                                actionable=bar_end_actionable, hurdle_bp=0.0)
    entry_k, exit_k = 330, 370                              # 15:00 and the bar stamped 15:40
    assert score.samples_bp == [pytest.approx(bp(price(5, entry_k), price(5, exit_k + 1)), rel=1e-9)]
    assert bt.from_ns(score.exit_ns[0]).time() == dt.time(15, 41)
    # An entry at or after the cutoff has no hold to measure and is not scored.
    late = bt.score_underlying([fire_at(day, 15, 40)], tape=tape, side="call", intraday=True,
                               actionable=bar_end_actionable, hurdle_bp=0.0)
    assert late.samples_bp == [] and late.skipped["entry_at_or_after_1540"] == 1


def test_the_exit_ran_past_an_early_close(tmp_path):
    first = EARLY_CLOSE_DAY - dt.timedelta(days=18)
    days, _ = build_world(tmp_path, n_days=14, split_day=None, path=ramp_path(), first=first)
    tape = bt.load_tape(tmp_path, bt.load_daily(tmp_path).closes, expected_splits=())
    i = days.index(EARLY_CLOSE_DAY)
    score = bt.score_underlying([fire_at(EARLY_CLOSE_DAY, 12, 30)], tape=tape, side="call", intraday=True,
                                actionable=bar_end_actionable, hurdle_bp=0.0)
    # 12:30 is minute 180; the session's last minute is 12:59 (minute 209), well before entry + 60 or 15:40.
    assert score.samples_bp == [pytest.approx(bp(price(i, 180), price(i, 210)), rel=1e-9)]


def test_a_fire_the_tape_does_not_cover_was_scored(ramp_tape):
    tape, days = ramp_tape
    before = dt.date(2025, 3, 3)
    after = days[-1] + dt.timedelta(days=20)
    last_minute = fire_at(days[2], 16, 0)                   # the last bar of the day closed: no bar left
    score = bt.score_underlying(
        [fire_at(before, 10, 0), fire_at(after, 10, 0), last_minute], tape=tape, side="call",
        intraday=True, actionable=bar_end_actionable, hurdle_bp=0.0)
    assert score.samples_bp == []
    assert score.skipped["no_bar_in_that_session"] + score.skipped["outside_the_tape"] == 3


def test_a_stale_signal_was_bought_late(tmp_path):
    days = trading_days(dt.date(2026, 6, 1), 14)
    # The minutes 10:05, 10:06, 10:07 and 10:08 never printed: the next bar is 4 minutes late.
    skip = {days[3]: (35, 36, 37, 38)}
    build_world(tmp_path, n_days=14, split_day=None, path=ramp_path(), skip=skip)
    tape = bt.load_tape(tmp_path, bt.load_daily(tmp_path).closes, expected_splits=())
    stale = bt.score_underlying([fire_at(days[3], 10, 5)], tape=tape, side="call", intraday=True,
                                actionable=bar_end_actionable, hurdle_bp=0.0)
    assert stale.samples_bp == [] and stale.skipped["no_bar_inside_the_action_window"] == 1
    # Two minutes late is the edge of the window: the next bar that printed (10:09) is the entry.
    ok = bt.score_underlying([fire_at(days[3], 10, 7)], tape=tape, side="call", intraday=True,
                             actionable=bar_end_actionable, hurdle_bp=0.0)
    assert ok.samples_bp == [pytest.approx(bp(price(3, 39), price(3, 100)), rel=1e-9)]


def test_a_missing_exit_minute_was_filled(tmp_path):
    days = trading_days(dt.date(2026, 6, 1), 14)
    # Entry 10:00 (minute 30); the exit bar stamped 11:00 (minute 90) never printed, nor did 89.
    build_world(tmp_path, n_days=14, split_day=None, path=ramp_path(), skip={days[3]: (89, 90)})
    tape = bt.load_tape(tmp_path, bt.load_daily(tmp_path).closes, expected_splits=())
    score = bt.score_underlying([fire_at(days[3], 10, 0)], tape=tape, side="call", intraday=True,
                                actionable=bar_end_actionable, hurdle_bp=0.0)
    # The last bar at or before the moment is minute 88: its close is the last price printed.
    assert score.samples_bp == [pytest.approx(bp(price(3, 30), price(3, 89)), rel=1e-9)]


def test_a_fold_with_four_fires_was_counted():
    mon = dt.date(2026, 6, 1)                               # three Monday-Friday weeks, 6 / 5 / 4 fires
    dates = [mon] * 6 + [mon + dt.timedelta(days=7)] * 5 + [mon + dt.timedelta(days=14)] * 4
    samples = [1.0] * 6 + [-2.0] * 5 + [50.0] * 4
    stats = bt.fold_stats(dates, samples, intraday=True)
    assert stats["fold_labels"] == ["2026-W23", "2026-W24"]
    assert stats["fold_means"] == [1.0, -2.0] and stats["fold_counts"] == [6, 5]
    assert stats["folds_below_min"] == {"folds": 1, "fires": 4}, "the small fold is reported, not dropped"
    # A daily strategy folds by calendar year, an intraday one by week.
    assert bt.fold_label(dt.date(2026, 12, 31), intraday=False) == "2026"
    assert bt.fold_label(dt.date(2027, 1, 1), intraday=True) == "2026-W53"      # ISO week, Mon-Fri


def test_the_vectorised_scoring_disagreed_with_a_plain_loop(tmp_path):
    """The numpy scoring against a plain, obviously-correct loop, on a tape with holes and random fires."""
    import random

    rng = random.Random(11)
    first = EARLY_CLOSE_DAY - dt.timedelta(days=18)
    days = trading_days(first, 14)
    skip = {d: tuple(rng.sample(range(len(regular_starts(d))), 25)) for d in days}
    build_world(tmp_path, n_days=14, split_day=None, path=ramp_path(0.013), first=first, skip=skip)
    tape = bt.load_tape(tmp_path, bt.load_daily(tmp_path).closes, expected_splits=())
    window, hold, cutoff_k = 2, 60, 370
    fires, expected = [], []
    for _ in range(400):
        i = rng.randrange(len(days))
        day = days[i]
        n = len(regular_starts(day))
        k = rng.randrange(1, n + 1)                       # bar_end = open + k minutes
        fires.append(Fire("S-X", "call", session_for(day).open + dt.timedelta(minutes=k)))
        have = {m for m in range(n) if m not in skip[day]}
        entry = next((m for m in range(k, n) if m in have), None)
        if entry is None or entry - k > window or entry >= cutoff_k:
            expected.append(None)
            continue
        target = min(entry + hold, cutoff_k, n - 1)
        if target <= entry:
            expected.append(None)
            continue
        leave = max((m for m in have if m <= target), default=None)
        if leave is None or leave < entry or target - leave > 2:
            expected.append(None)
            continue
        expected.append(bp(price(i, entry, 0.013), price(i, leave + 1, 0.013)) - 3.0)
    score = bt.score_underlying(fires, tape=tape, side="call", intraday=True,
                                actionable=bar_end_actionable, hurdle_bp=3.0)
    want = [x for x in expected if x is not None]
    assert len(want) > 150, "the random fires scored too few to prove anything"
    assert score.samples_bp == pytest.approx(want, rel=1e-9, abs=1e-9)
    assert len(score.samples_bp) + sum(score.skipped.values()) == len(fires)


def test_overlapping_fires_were_counted_as_independent(ramp_tape):
    tape, days = ramp_tape
    day = days[2]
    fires = [fire_at(day, 10, 0), fire_at(day, 10, 10), fire_at(day, 10, 20), fire_at(day, 12, 0)]
    score = bt.score_underlying(fires, tape=tape, side="call", intraday=True,
                                actionable=bar_end_actionable, hurdle_bp=0.0)
    assert len(score.samples_bp) == 4
    block = bt.underlying_block(score, intraday=True)
    assert block["n_non_overlapping"] == 2, "three fires inside one 60-minute hold are one position"


# ------------------------------------------------------------------ the recorded book and the hurdle
BOOK_DAY = dt.date(2026, 10, 14)


def standard_chain(day: dt.date = BOOK_DAY) -> list[dict]:
    """A chain with a known right answer under the paper defaults (budget $400 on the declared capital).

    The call to buy is C405 (|delta| 0.35, the highest that passes), the put P395 (0.33). The decoys each
    fail one named stage: C400 and P400 are 13% wide (liquidity), C395 costs $450 (budget), and the
    14-day C400 would win on delta if the nearest expiry were not tried first.
    """
    near, far = day + dt.timedelta(days=7), day + dt.timedelta(days=14)
    return [
        book_contract(right="C", strike=405, expiry=near, bid=2.98, ask=3.00, delta=0.35),
        book_contract(right="C", strike=410, expiry=near, bid=1.98, ask=2.00, delta=0.25),
        book_contract(right="C", strike=400, expiry=near, bid=3.50, ask=4.00, delta=0.50),
        book_contract(right="C", strike=395, expiry=near, bid=4.48, ask=4.50, delta=0.60),
        book_contract(right="C", strike=400, expiry=far, bid=3.88, ask=3.90, delta=0.55),
        book_contract(right="P", strike=395, expiry=near, bid=2.88, ask=2.90, delta=-0.33),
        book_contract(right="P", strike=390, expiry=near, bid=1.98, ask=2.00, delta=-0.22),
        book_contract(right="P", strike=400, expiry=near, bid=3.50, ask=4.00, delta=-0.50),
    ]


def write_day(root: Path, day: dt.date = BOOK_DAY, minutes=(0, 1, 2, 3, 4), chain=None, source=None,
              start=(10, 0)) -> None:
    rows: list[dict] = []
    for m in minutes:
        at = et(day, start[0], start[1]) + dt.timedelta(minutes=m)
        rows += snapshot_rows(day, at, chain or standard_chain(day), spot=400.0,
                              **({"source": source} if source else {}))
    write_book(root, day, rows)


def expected_hurdle_value(ask, bid, delta, day=BOOK_DAY, spot=400.0):
    from tbot.broker.fees import round_trip_fees
    fee = round_trip_fees(1, 1, ask, day, commission=0.0) / 100.0
    return (ask - bid + fee) / (abs(delta) * spot) * 1e4


def test_the_hurdle_was_measured_from_the_picks_the_selector_would_make(tmp_path):
    day = BOOK_DAY
    cheap = day + dt.timedelta(days=7)
    # Snapshots 3 and 4 hold a CHEAP chain whose picks cost far more per unit of delta (a 2-cent spread
    # on a 0.10 delta): six low values and four high ones, so the median and the mean differ a lot.
    wide = [book_contract(right="C", strike=420, expiry=cheap, bid=0.98, ask=1.00, delta=0.10),
            book_contract(right="P", strike=380, expiry=cheap, bid=0.98, ask=1.00, delta=-0.10)]
    rows = []
    for m in range(5):
        rows += snapshot_rows(day, et(day, 10, m), standard_chain(day) if m < 3 else wide, spot=400.0)
    write_book(tmp_path, day, rows)
    books = bt.discover_option_books(tmp_path)
    assert books.sessions == (BOOK_DAY,)
    h, prov = bt.measure_hurdle_bp(books)
    call, put = expected_hurdle_value(3.00, 2.98, 0.35), expected_hurdle_value(2.90, 2.88, 0.33)
    far = expected_hurdle_value(1.00, 0.98, 0.10)
    values = [call] * 3 + [put] * 3 + [far] * 4
    assert float(np.mean(values)) > float(np.median(values)) + 0.5, "the fixture cannot tell a mean from a median"
    assert h == pytest.approx(float(np.median(values)), rel=1e-9)
    assert prov["bp"] == pytest.approx(h, abs=1e-4)
    assert prov["n"] == 10 and prov["picks_call"] == 5 and prov["picks_put"] == 5
    assert prov["window_first"] == prov["window_last"] == BOOK_DAY.isoformat()
    assert "median" in prov["how"] and "select_contract" in prov["how"]


def test_a_guessed_hurdle_was_written_when_the_books_were_missing(tmp_path):
    with pytest.raises(bt.HurdleUnavailable, match="never replaced by a typed number"):
        bt.measure_hurdle_bp(None)
    empty = bt.discover_option_books(tmp_path)                      # a data dir with no book at all
    assert empty.sessions == ()
    with pytest.raises(bt.HurdleUnavailable):
        bt.measure_hurdle_bp(empty)
    # A book that holds only another source is no webull_chain book: still no hurdle.
    write_day(tmp_path, source="cboe_delayed")
    other = bt.discover_option_books(tmp_path)
    assert other.sessions == ()
    with pytest.raises(bt.HurdleUnavailable):
        bt.measure_hurdle_bp(other)


def test_the_hurdle_blended_two_sources(tmp_path):
    day = BOOK_DAY
    wide = [book_contract(right="C", strike=405, expiry=day + dt.timedelta(days=7), bid=2.99, ask=3.00,
                          delta=0.35)]
    rows = []
    for m in range(5):
        at = et(day, 10, m)
        rows += snapshot_rows(day, at, standard_chain(day), spot=400.0)
        rows += snapshot_rows(day, at + dt.timedelta(seconds=30), wide, spot=400.0,
                              source="cboe_delayed")
    write_book(tmp_path, day, rows)
    h, prov = bt.measure_hurdle_bp(bt.discover_option_books(tmp_path))
    call, put = expected_hurdle_value(3.00, 2.98, 0.35), expected_hurdle_value(2.90, 2.88, 0.33)
    assert prov["n"] == 10 and h == pytest.approx(float(np.median([call] * 5 + [put] * 5)), rel=1e-9)


def test_the_hurdle_counted_a_snapshot_outside_the_regular_session(tmp_path):
    day = BOOK_DAY
    rows = []
    for at in (et(day, 10, 0), et(day, 10, 1), et(day, 8, 0), et(day, 16, 30)):
        rows += snapshot_rows(day, at, standard_chain(day), spot=400.0)
    write_book(tmp_path, day, rows)
    _, prov = bt.measure_hurdle_bp(bt.discover_option_books(tmp_path))
    assert prov["snapshots"] == 2 and prov["n"] == 4


def test_the_selection_prefilter_changed_the_pick(tmp_path):
    """The array prefilter is a subset of select_contract's own stages: it must never change its answer."""
    import random

    from tbot.compute.opening_drive import lab_budget
    from tbot.research import cost_alternatives as ca

    rng = random.Random(7)
    day = BOOK_DAY
    contracts = []
    for dte in (0, 1, 3, 7, 30, 120):
        for strike in range(340, 461, 5):
            for right in ("C", "P"):
                mid = round(rng.uniform(0.4, 6.0), 2)
                half = rng.choice([0.01, 0.01, 0.02, 0.05, 0.2])
                delta = round(rng.uniform(0.03, 0.8), 2) * (1 if right == "C" else -1)
                contracts.append(book_contract(
                    right=right, strike=strike, expiry=day + dt.timedelta(days=dte),
                    bid=max(0.01, round(mid - half, 2)), ask=round(mid + half, 2), delta=delta,
                    theta=rng.choice([-0.05, -0.3, -2.0, None]),
                    open_interest=rng.choice([10.0, 500.0, 5000.0]) ))
    rows = []
    for m in range(4):
        rows += snapshot_rows(day, et(day, 10, m), contracts, spot=400.0)
    # Two snapshots where the nearest expiries hold nothing the gate admits and only the 30- and 60-day
    # expiries do: the pick must walk out to them, so a prefilter that cut the window would lose it.
    far_only = [book_contract(right="C", strike=405, expiry=day + dt.timedelta(days=30), bid=2.98, ask=3.00,
                              delta=0.35),
                book_contract(right="P", strike=395, expiry=day + dt.timedelta(days=60), bid=2.88, ask=2.90,
                              delta=-0.33),
                book_contract(right="C", strike=400, expiry=day + dt.timedelta(days=1), bid=3.5, ask=4.0,
                              delta=0.5),
                # the only put in the nearest expiry that passes: a LOW delta (0.12), still inside the band
                book_contract(right="P", strike=380, expiry=day + dt.timedelta(days=7), bid=0.98, ask=1.00,
                              delta=-0.12)]
    for m in (4, 5):
        rows += snapshot_rows(day, et(day, 10, m), far_only, spot=400.0)
    write_book(tmp_path, day, rows)
    books = bt.discover_option_books(tmp_path)
    od = bt.load_option_day(books, day)
    cfg = bt.paper_config()
    budget = lab_budget(cfg)
    picked = 0
    for i in range(len(od)):
        for right in ("C", "P"):
            fast = od.pick(i, right, cfg, budget)
            legs = [ca.leg_from_book(od.book_quote(int(r)), od.extra(int(r))) for r in od.snap_rows[i]]
            slow = ca.pick_at_budget(ca.chain_view(legs), right=right, asof=day, budget=budget, config=cfg)
            assert (None if fast is None else fast[0].occ_symbol) == (None if slow is None else slow.occ_symbol)
            picked += fast is not None
    assert picked > 0, "the random chain never produced a pick, so this proves nothing"
    far = od.pick(5, "C", cfg, budget)
    assert far is not None and far[0].expiry == day + dt.timedelta(days=30), "the far expiry was not reached"
    low = od.pick(5, "P", cfg, budget)
    assert low is not None and low[0].occ_symbol.endswith("P00380000"), "a low-delta pick was lost"


# ------------------------------------------------------------------ the option tier
def lot_book(root: Path, path_fn, *, day: dt.date = BOOK_DAY, n: int = 40, with_bars: bool = True) -> None:
    """A session of one-minute snapshots from 09:45 where the call C405's quote follows ``path_fn(m)``."""
    rows: list[dict] = []
    for m in range(n):
        chain = standard_chain(day)
        bid, ask = path_fn(m)
        chain[0] = book_contract(right="C", strike=405, expiry=day + dt.timedelta(days=7), bid=bid, ask=ask,
                                 delta=0.35)
        rows += snapshot_rows(day, et(day, 9, 45) + dt.timedelta(minutes=m), chain, spot=400.0)
    write_book(root, day, rows)
    if with_bars:
        write_webull_bars(root, webull_minutes(day, flat(400.0)))


def rising(m: int) -> tuple[float, float]:
    """Flat at 1.98 / 2.00 until the entry (minute 5), then the bid climbs 3 cents a minute.

    Under $3.00, where the tick is a cent: above it the exit rounds a bid down to the nickel and the
    arithmetic of these tests would be a test of the tick table."""
    bid = 1.98 if m <= 5 else round(1.98 + 0.03 * (m - 5), 2)
    return bid, round(bid + 0.02, 2)


def test_the_option_tier_bought_at_the_mid_instead_of_the_ask(tmp_path):
    from tbot.broker.fees import round_trip_fees

    lot_book(tmp_path, rising)
    books = bt.discover_option_books(tmp_path)
    cfg = bt.paper_config()
    od = bt.load_option_day(books, BOOK_DAY)
    entry_i = od.first_at_or_after(bt.to_ns(et(BOOK_DAY, 9, 50)))
    assert entry_i == 5
    leg, _row = od.pick(entry_i, "C", cfg, 400.0)
    assert leg.occ_symbol.endswith("C00405000")
    result = bt.replay_lot(od, entry_i, leg, rules=bt.paper_exit_rules(cfg), config=cfg, closes=[])
    assert result.entry_ask == 2.00 and result.entry_ask != pytest.approx(1.99)      # the ask, not the mid
    # Decided on the observation that first printed a bid $12 over the price paid (minute 10, bid 2.13),
    # sold into the NEXT book (minute 11) at ITS bid, 2.16, with the fees the schedule charges.
    assert result.exit_reason == "quick_profit"
    assert result.exit_bid == 2.16
    assert result.exit_at == od.effective_at(11)
    fees = round_trip_fees(1, 1, 2.16, BOOK_DAY, commission=0.0)
    assert result.fees == pytest.approx(fees)
    assert result.pnl_dollars == pytest.approx((2.16 - 2.00) * 100.0 - fees, abs=1e-9)


def test_an_option_exit_did_not_go_through_should_exit(tmp_path, monkeypatch):
    import tbot.risk.exits as exits

    lot_book(tmp_path, rising)
    od = bt.load_option_day(bt.discover_option_books(tmp_path), BOOK_DAY)
    cfg = bt.paper_config()
    leg, _ = od.pick(5, "C", cfg, 400.0)
    seen: list[tuple[dt.datetime, str, dict]] = []
    real = exits.should_exit

    def spy(**kw):
        decision = real(**kw)
        seen.append((kw["now"], str(decision.reason), kw))
        return decision

    monkeypatch.setattr(exits, "should_exit", spy)
    result = bt.replay_lot(od, 5, leg, rules=bt.paper_exit_rules(cfg), config=cfg, closes=[])
    assert seen, "the exit never asked tbot.risk.exits.should_exit"
    decided = [s for s in seen if s[1] == result.exit_reason]
    assert decided and decided[0][0] < result.exit_at, "the sale was not struck on a LATER observation"
    # The three arguments ExitLadder leaves out are the ones the quick-profit and give-back rungs read.
    kw = decided[0][2]
    assert kw["printed_bid"] is not None and kw["quote_age_s"] is not None and kw["giveback"] is not None


def test_the_option_replay_never_sold_a_quick_profit(tmp_path):
    lot_book(tmp_path, rising)
    od = bt.load_option_day(bt.discover_option_books(tmp_path), BOOK_DAY)
    cfg = bt.paper_config()
    leg, _ = od.pick(5, "C", cfg, 400.0)
    paper = bt.replay_lot(od, 5, leg, rules=bt.paper_exit_rules(cfg), config=cfg, closes=[])
    assert paper.exit_reason == "quick_profit"
    # The same book under the bare ladder (take-profit tier off) waits for the +50% target or the clock.
    from tbot.risk.exits import ExitRules

    bare = bt.replay_lot(od, 5, leg, rules=ExitRules(), config=cfg, closes=[])
    assert bare.exit_reason != "quick_profit"


def test_a_lot_the_recording_never_closed_was_scored(tmp_path):
    lot_book(tmp_path, lambda m: (1.98, 2.00), n=12)            # flat, and the recording stops at 09:56
    od = bt.load_option_day(bt.discover_option_books(tmp_path), BOOK_DAY)
    cfg = bt.paper_config()
    leg, _ = od.pick(5, "C", cfg, 400.0)
    result = bt.replay_lot(od, 5, leg, rules=bt.paper_exit_rules(cfg), config=cfg, closes=[])
    assert not result.scored and result.pnl_dollars is None and result.exit_reason == "data_end"


def test_a_fire_with_no_affordable_contract_was_counted_as_a_trade(tmp_path):
    day = BOOK_DAY
    wide = [book_contract(right="C", strike=405, expiry=day + dt.timedelta(days=7), bid=2.80, ask=3.20,
                          delta=0.35),
            book_contract(right="P", strike=395, expiry=day + dt.timedelta(days=7), bid=2.70, ask=3.10,
                          delta=-0.33)]
    rows = []
    for m in range(20):
        rows += snapshot_rows(day, et(day, 9, 45) + dt.timedelta(minutes=m), wide, spot=400.0)
    write_book(tmp_path, day, rows)
    write_webull_bars(tmp_path, webull_minutes(day, flat(400.0)))
    books = bt.discover_option_books(tmp_path)
    fires = {("S-TEST", "call"): [(fire_at(day, 9, 50), et(day, 9, 50))]}
    scores = bt.score_option_fires(fires, {"S-TEST": True}, books)
    score = scores[("S-TEST", "call")]
    assert score.samples_dollars == [] and score.skipped["no_contract"] == 1


def test_a_fire_was_entered_on_a_book_older_than_the_signal(tmp_path):
    from tbot.broker.fees import round_trip_fees

    lot_book(tmp_path, rising)
    books = bt.discover_option_books(tmp_path)
    # The signal is actionable at 09:50:30. The 09:50 book (ask 2.00) was true BEFORE it existed, so the
    # entry is the 09:51 book, whose ask is 2.03: a lot bought at 2.00 would be bought on a price the
    # signal could not have acted on.
    when = et(BOOK_DAY, 9, 50) + dt.timedelta(seconds=30)
    fires = {("S-TEST", "call"): [(Fire("S-TEST", "call", when), when)]}
    [(_, score)] = bt.score_option_fires(fires, {"S-TEST": False}, books).items()
    # Entry minute 6 (ask 2.03); the target is $12, so the first bid 12 cents over is 2.16 (minute 11);
    # it sells into the next book, minute 12, whose bid is 2.19.
    fees = round_trip_fees(1, 1, 2.19, BOOK_DAY, commission=0.0)
    assert score.samples_dollars == [pytest.approx((2.19 - 2.03) * 100.0 - fees, abs=1e-9)]
    assert score.exit_reasons == {"quick_profit": 1}


def test_an_option_entry_waited_past_the_action_window(tmp_path):
    day = BOOK_DAY
    rows = []
    for m in (0, 1, 2, 10, 11, 12):                              # no snapshot between 09:48 and 09:55
        rows += snapshot_rows(day, et(day, 9, 45) + dt.timedelta(minutes=m), standard_chain(day), spot=400.0)
    write_book(tmp_path, day, rows)
    write_webull_bars(tmp_path, webull_minutes(day, flat(400.0)))
    books = bt.discover_option_books(tmp_path)
    fires = {("S-TEST", "call"): [(fire_at(day, 9, 49), et(day, 9, 49))],
             ("S-DAY", "call"): [(Fire(strategy_id="S-DAY", side="call", bar_end=et(day, 9, 49)),
                                  et(day, 9, 49))]}
    scores = bt.score_option_fires(fires, {"S-TEST": True, "S-DAY": False}, books)
    # Intraday: the 09:55 book is 6 minutes late and the fire has expired. Daily: it is still before 10:00.
    assert scores[("S-TEST", "call")].skipped["no_snapshot_inside_the_action_window"] == 1
    assert "no_snapshot_inside_the_action_window" not in scores[("S-DAY", "call")].skipped


# ------------------------------------------------------------------ the whole run, through a fake library

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "strategy_space_backtest.py"


def load_script():
    spec = importlib.util.spec_from_file_location("strategy_space_backtest_script", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


SPEC = SignalSpec(strategy_id="S-TEST", from_ids=("O00",), timeframe="5m", call_rule="up", put_rule="down",
                  params={}, warmup_bars=1)


def fake_library(fires: list[Fire], *, specs=(SPEC,)) -> bt.SignalLibrary:
    """The signal library as a few lines: fires are handed in, the rest is the contract's arithmetic."""
    one = dt.timedelta(minutes=1)

    def history_fires(spec, bars):
        assert "1m" in bars, "the library was handed no one-minute bars"
        return [f for f in fires if f.strategy_id == spec.strategy_id]

    def actionable_at(spec, fire, *, next_session_open):
        if spec.timeframe in ("1d", "1w"):
            nxt = next_session_open(fire.bar_end.astimezone(ET).date())
            return None if nxt is None else nxt.replace(hour=9, minute=45)
        return fire.bar_end

    def from_bot_bars(minutes):
        return [Bar(start=m.ts, end=m.ts + one, open=m.open, high=m.high, low=m.low, close=m.close,
                    volume=m.volume) for m in minutes]

    return bt.SignalLibrary(
        history_fires=history_fires, actionable_at=actionable_at,
        build_barset=lambda minutes, daily, *, now: pytypes.SimpleNamespace(
            bars={"1m": minutes, "1d": daily}),
        daily_from_minutes=lambda minutes, *, now: [], from_bot_bars=from_bot_bars, specs=tuple(specs))


@pytest.fixture
def world(tmp_path):
    """A tape (June 2026, a ramp), the daily file, and one recorded book day (14 Oct 2026) with bars."""
    days, _ = build_world(tmp_path, n_days=14, split_day=None, path=ramp_path())
    lot_book(tmp_path, rising)
    fires = [Fire("S-TEST", "call", et(days[3], 10, 5)), Fire("S-TEST", "put", et(days[3], 10, 5)),
             Fire("S-TEST", "call", et(BOOK_DAY, 9, 50))]
    return tmp_path, days, fires


def test_the_tiers_were_pooled(world):
    root, days, fires = world
    payload = bt.run(bt.load_data(root, expected_splits=()), library=fake_library(fires))
    call, put = payload["sides"]
    assert (call["side"], put["side"]) == ("call", "put")
    # The underlying tier is basis points on the TSLA tape, the option tier is dollars on a contract:
    # different keys, different units, one fire each way, and no sample in both.
    assert set(call["underlying"]) >= {"samples_bp", "fold_labels", "fold_means", "fold_counts", "first", "last"}
    assert set(call["option"]) >= {"samples_dollars", "first", "last"}
    assert "samples_dollars" not in call["underlying"] and "samples_bp" not in call["option"]
    hurdle = payload["hurdle"]["bp"]
    expect_bp = bp(price(3, 35), price(3, 96)) - hurdle
    assert call["underlying"]["samples_bp"] == [pytest.approx(expect_bp, abs=1e-3)]
    assert put["underlying"]["samples_bp"] == [pytest.approx(-bp(price(3, 35), price(3, 96)) - hurdle, abs=1e-3)]
    assert len(call["option"]["samples_dollars"]) == 1 and put["option"]["samples_dollars"] == []
    assert call["underlying"]["first"] == days[3].isoformat()
    assert call["option"]["first"] == BOOK_DAY.isoformat()
    assert payload["data"]["option_books"]["sessions"] == 1


def test_the_output_was_not_the_section_14_2_json(world):
    root, _days, fires = world
    payload = bt.run(bt.load_data(root, expected_splits=()), library=fake_library(fires), z=2.77, min_trades=30,
                     min_fold_fraction=0.6)
    assert payload["schema"] == 1
    assert dt.datetime.fromisoformat(payload["generated_at"]).tzinfo is not None
    assert isinstance(payload["git_sha"], str) and payload["git_sha"]
    assert (payload["z"], payload["min_trades"], payload["min_fold_fraction"]) == (2.77, 30, 0.6)
    assert set(payload["hurdle"]) >= {"bp", "how", "window_first", "window_last", "n"}
    assert set(payload["data"]) == {"minutes", "daily", "option_books"}
    for part in payload["data"].values():
        assert set(part) >= {"source", "first", "last", "sessions"}
    json.dumps(payload, allow_nan=False)                         # strict JSON: no NaN anywhere
    with pytest.raises(ValueError, match="sample floor"):
        bt.run(bt.load_data(root, expected_splits=()), library=fake_library(fires), min_trades=10)


def snapshot_of(root: Path) -> dict[str, tuple[bool, int, int]]:
    """Every file AND directory under ``root`` with its size and modification time."""
    return {str(p.relative_to(root)): (p.is_dir(), p.stat().st_size, p.stat().st_mtime_ns)
            for p in sorted(root.rglob("*"))}


def test_the_cli_wrote_under_the_data_dir(world, tmp_path_factory, capsys):
    root, _days, fires = world
    script = load_script()
    out = tmp_path_factory.mktemp("elsewhere") / "evidence" / "backtest.json"
    before = snapshot_of(root)
    assert script.main(["--data-dir", str(root), "--out", str(out)], library=fake_library(fires),
                       expected_splits=()) == 0
    assert snapshot_of(root) == before, "the CLI changed something under --data-dir"
    assert json.loads(out.read_text())["schema"] == 1
    printed = capsys.readouterr().out
    assert "S-TEST" in printed and "underlying n=" in printed and "option n=" in printed
    # An --out inside --data-dir is refused before anything is read, and nothing is written.
    inside = root / "evidence" / "backtest.json"
    assert script.main(["--data-dir", str(root), "--out", str(inside)], library=fake_library(fires),
                       expected_splits=()) == 2
    assert not inside.exists() and snapshot_of(root) == before
    link = root.parent / "link-into-the-data-dir"
    link.symlink_to(root, target_is_directory=True)
    assert script.main(["--data-dir", str(root), "--out", str(link / "x.json")],
                       library=fake_library(fires), expected_splits=()) == 2


def test_the_cli_wrote_a_file_when_the_hurdle_could_not_be_measured(tmp_path, tmp_path_factory, capsys):
    build_world(tmp_path, n_days=14, split_day=None, path=ramp_path())      # a tape, but no recorded book
    out = tmp_path_factory.mktemp("elsewhere") / "backtest.json"
    code = load_script().main(["--data-dir", str(tmp_path), "--out", str(out)], expected_splits=(),
                              library=fake_library([Fire("S-TEST", "call", et(dt.date(2026, 6, 3), 10, 5))]))
    assert code == 3 and not out.exists()
    assert "friction hurdle" in capsys.readouterr().err


def test_a_partial_file_was_left_after_a_failed_write(tmp_path):
    target = tmp_path / "evidence" / "backtest.json"
    bt.write_atomically(target, {"schema": 1, "ok": True})
    with pytest.raises(ValueError):
        bt.write_atomically(target, {"schema": 1, "bad": float("nan")})
    assert json.loads(target.read_text()) == {"schema": 1, "ok": True}, "the old file was damaged"
    assert [p.name for p in target.parent.iterdir()] == ["backtest.json"], "a temp file was left behind"


def test_a_naive_timestamp_was_read_as_utc(ramp_tape):
    tape, _days = ramp_tape
    with pytest.raises(ValueError, match="naive"):
        bt.to_ns(dt.datetime(2026, 6, 3, 10, 5))
    naive = Fire("S-TEST", "call", dt.datetime(2026, 6, 3, 10, 5))
    with pytest.raises(ValueError, match="naive"):
        bt.score_underlying([naive], tape=tape, side="call", intraday=True,
                            actionable=bar_end_actionable, hurdle_bp=0.0)


# ------------------------------------------------------------------ the whole run, through the real library
def real_library(seen: dict | None = None) -> bt.SignalLibrary:
    """The real G1 modules, with the bars each spec was handed recorded (the first call is the tape's)."""
    from tbot.strategy_space import bars as ss_bars
    from tbot.strategy_space import catalog as ss_catalog
    from tbot.strategy_space import signals as ss_signals

    def history_fires(spec, bars):
        if seen is not None:
            seen.setdefault(spec.strategy_id, bars)
        return ss_signals.history_fires(spec, bars)

    return bt.SignalLibrary(
        history_fires=history_fires, actionable_at=ss_signals.actionable_at,
        build_barset=ss_bars.build_barset, daily_from_minutes=ss_bars.daily_from_minutes,
        from_bot_bars=ss_bars.from_bot_bars, specs=ss_catalog.SPECS)


def sine_path(i: int):
    """A slow swing across sessions plus a 45-minute wave inside each: every kind of signal has a chance."""
    import math

    return lambda k: (100.0 + 6.0 * math.sin(2 * math.pi * (i * 390 + k) / (390 * 22))
                      + 1.0 * math.sin(2 * math.pi * k / 45))


@pytest.fixture
def real_world(tmp_path):
    """70 sessions of tape, a daily file that is NOT the tape (1.003 times its closes), and a recorded day."""
    days = trading_days(dt.date(2026, 3, 2), 70)
    rows, closes = [], {}
    for i, day in enumerate(days):
        fn = sine_path(i)
        rows += session_rows(day, fn, instrument_id=i)
        closes[day] = fn(len(regular_starts(day))) * 1.003
    write_tape(tape_dir(tmp_path) / "timeseries.get_range.a929db2d00.bin", rows)
    write_daily_file(tmp_path, closes)
    # The recorded day: Webull minutes on a 45-minute wave, snapshots every minute from 09:45 to 14:44.
    rows_book: list[dict] = []
    for m in range(300):
        chain = standard_chain(BOOK_DAY)
        rows_book += snapshot_rows(BOOK_DAY, et(BOOK_DAY, 9, 45) + dt.timedelta(minutes=m), chain,
                                   spot=400.0)
    write_book(tmp_path, BOOK_DAY, rows_book)
    write_webull_bars(tmp_path, webull_minutes(BOOK_DAY, sine_path(0)))
    return tmp_path, days


def test_a_price_was_compared_with_a_level_from_another_source(real_world):
    root, _days = real_world
    seen: dict = {}
    data = bt.load_data(root, expected_splits=())
    bt.run(data, library=real_library(seen))
    tape_close = {b.start.astimezone(ET).date(): b.close for b in seen["S-SMA2050D"]["1m"][-1:]}
    assert tape_close, "the one-minute bars were not handed to the library"
    file_closes = [round(b.close, 6) for b in seen["S-SMA2050D"]["1d"]]
    assert file_closes == [round(c, 6) for c in data.daily.closes.values()], "a daily spec must read the FILE"
    for sid in ("S-PULLBACK", "S-BRK20D"):
        built = seen[sid]["1d"]
        ones = seen[sid]["1m"]
        by_day: dict[dt.date, float] = {}
        for b in ones:
            by_day[b.start.astimezone(ET).date()] = b.close        # the last minute of each session
        assert built and all(
            b.close == pytest.approx(by_day[b.start.astimezone(ET).date()], rel=1e-9) for b in built), (
            f"{sid} reads daily levels that are not the same tape's own last prices")
        assert [round(b.close, 6) for b in built] != file_closes[:len(built)]


def test_a_fire_vanished_between_the_library_and_the_sample(real_world):
    root, _days = real_world
    data = bt.load_data(root, expected_splits=())
    payload = bt.run(data, library=real_library())
    from tbot.strategy_space import bars as ss_bars
    from tbot.strategy_space import catalog as ss_catalog
    from tbot.strategy_space import signals as ss_signals

    assert [(r["strategy_id"], r["side"]) for r in payload["sides"]] == [
        (s.strategy_id, side) for s in ss_catalog.SPECS for side in ("call", "put")]
    minutes = bt.minute_bars(data.tape)
    now = bt.from_ns(int(data.tape.close_ns[-1])) + dt.timedelta(minutes=1)
    barset = ss_bars.build_barset(minutes, list(data.daily.bars), now=now).bars
    tape_daily = ss_bars.daily_from_minutes(minutes, now=now)
    scored_somewhere = 0
    for spec in ss_catalog.SPECS:
        fires = ss_signals.history_fires(spec, bt.bars_for_spec(spec, barset, tape_daily))
        for side in ("call", "put"):
            row = next(r for r in payload["sides"] if (r["strategy_id"], r["side"]) == (spec.strategy_id, side))
            u = row["underlying"]
            n_fires = sum(1 for f in fires if f.side == side)
            assert len(u["samples_bp"]) + sum(u["skipped"].values()) == n_fires, (spec.strategy_id, side)
            scored_somewhere += len(u["samples_bp"])
            for label in u["fold_labels"]:
                assert (len(label) == 4) == (spec.timeframe in ("1d", "1w")), (spec.strategy_id, label)
    assert scored_somewhere > 0, "no signal fired on the synthetic tape; this proved nothing"
    ema = next(r for r in payload["sides"] if (r["strategy_id"], r["side"]) == ("S-EMA921M1", "call"))
    assert len(ema["underlying"]["samples_bp"]) > 100


def test_the_option_tier_lost_a_fire_between_the_library_and_the_book(real_world):
    root, _days = real_world
    data = bt.load_data(root, expected_splits=())
    payload = bt.run(data, library=real_library())
    from tbot.strategy_space import bars as ss_bars
    from tbot.strategy_space import catalog as ss_catalog
    from tbot.strategy_space import signals as ss_signals

    webull = sorted((b for d in data.books.option_sessions for b in data.books.bars[d]), key=lambda b: b.ts)
    minutes = ss_bars.from_bot_bars(webull)
    now = bt.from_ns(bt.to_ns(minutes[-1].end)) + dt.timedelta(hours=1)
    barset = ss_bars.build_barset(minutes, list(data.daily.bars), now=now).bars
    daily = ss_bars.daily_from_minutes(minutes, now=now)
    spec = next(s for s in ss_catalog.SPECS if s.strategy_id == "S-EMA921M1")
    fires = ss_signals.history_fires(spec, bt.bars_for_spec(spec, barset, daily))
    assert len(fires) > 5, "the Webull day produced no EMA crosses"
    traded = 0
    for side in ("call", "put"):
        row = next(r for r in payload["sides"] if (r["strategy_id"], r["side"]) == ("S-EMA921M1", side))
        o = row["option"]
        assert len(o["samples_dollars"]) + sum(o["skipped"].values()) == sum(1 for f in fires if f.side == side)
        assert sum(o["exit_reasons"].values()) == len(o["samples_dollars"])
        traded += len(o["samples_dollars"])
    assert traded > 0, "no fire became a lot; the wiring from the library to the book is broken"


def test_a_weekend_fire_was_entered_before_the_next_session(real_world):
    from tbot.strategy_space import catalog as ss_catalog
    from tbot.strategy_space import signals as ss_signals

    spec = next(s for s in ss_catalog.SPECS if s.strategy_id == "S-RSI35D")
    friday = dt.date(2026, 3, 6)
    fire = Fire("S-RSI35D", "call", session_for(friday).close)
    got = ss_signals.actionable_at(spec, fire, next_session_open=bt.calendar_next_session_open)
    assert got == et(dt.date(2026, 3, 9), 9, 45)                     # Monday, not Saturday
    eve = Fire("S-RSI35D", "call", session_for(dt.date(2026, 11, 25)).close)       # Thanksgiving week
    assert ss_signals.actionable_at(spec, eve, next_session_open=bt.calendar_next_session_open) == \
        et(dt.date(2026, 11, 27), 9, 45)


def test_one_unreadable_lot_ended_the_whole_run(tmp_path, monkeypatch):
    lot_book(tmp_path, rising)
    books = bt.discover_option_books(tmp_path)
    fires = {("S-TEST", "call"): [(fire_at(BOOK_DAY, 9, 50), et(BOOK_DAY, 9, 50)),
                                  (fire_at(BOOK_DAY, 9, 51), et(BOOK_DAY, 9, 51)),
                                  (fire_at(BOOK_DAY, 9, 52), et(BOOK_DAY, 9, 52))]}
    real = bt.replay_lot
    calls = []

    def flaky(od, i, leg, **kw):
        calls.append(i)
        if len(calls) == 2:
            raise KeyError("a row nobody can read")
        return real(od, i, leg, **kw)

    monkeypatch.setattr(bt, "replay_lot", flaky)
    [(_, score)] = bt.score_option_fires(fires, {"S-TEST": True}, books).items()
    assert len(score.samples_dollars) == 2 and score.skipped["replay_error"] == 1, (
        "the unreadable lot was neither counted nor survived")
    # And the hurdle counts a snapshot it could not read instead of stopping, or hiding it.
    write_day(tmp_path / "second", minutes=(0, 1, 2, 3))
    other = bt.discover_option_books(tmp_path / "second")
    seen = []
    real_pick = bt.OptionDay.pick

    def flaky_pick(self, i, right, config, budget):
        seen.append((i, right))
        if len(seen) == 1:
            raise ValueError("a malformed snapshot")
        return real_pick(self, i, right, config, budget)

    monkeypatch.setattr(bt.OptionDay, "pick", flaky_pick)
    _, prov = bt.measure_hurdle_bp(other)
    assert prov["pick_errors"] == 1 and prov["n"] == 7


def test_a_quote_stamped_before_the_open_was_picked(tmp_path):
    day = BOOK_DAY
    near = day + dt.timedelta(days=7)
    stale = book_contract(right="C", strike=405, expiry=near, bid=2.98, ask=3.00, delta=0.35,
                          quote_age_s=900.0)                     # quoted at 09:25:03, before the bell
    fresh = book_contract(right="C", strike=410, expiry=near, bid=1.98, ask=2.00, delta=0.25,
                          quote_age_s=3.0)
    rows = snapshot_rows(day, et(day, 9, 40), [stale, fresh], spot=400.0)
    write_book(tmp_path, day, rows)
    od = bt.load_option_day(bt.discover_option_books(tmp_path), day)
    cfg = bt.paper_config()
    leg, _ = od.pick(0, "C", cfg, 400.0)
    # C405 has the higher delta and would win, but its quote is from before the open: live refuses it.
    assert leg.occ_symbol.endswith("C00410000"), "a quote struck before the open was bought"
    # The same contract quoted a few seconds ago is the pick.
    rows = snapshot_rows(day, et(day, 9, 40), [dict(stale, quote_age_s=3.0), fresh], spot=400.0)
    write_book(tmp_path / "again", day, rows)
    other = bt.load_option_day(bt.discover_option_books(tmp_path / "again"), day)
    assert other.pick(0, "C", cfg, 400.0)[0].occ_symbol.endswith("C00405000")


def test_a_row_with_no_stamp_ended_a_lot(tmp_path):
    """One snapshot with no ingest stamp (so no instant it was true) must be left out, not break the lot."""
    day = BOOK_DAY
    rows: list[dict] = []
    for m in range(30):
        chain = standard_chain(day)
        bid, ask = rising(m)
        chain[0] = book_contract(right="C", strike=405, expiry=day + dt.timedelta(days=7), bid=bid, ask=ask,
                                 delta=0.35)
        snap = snapshot_rows(day, et(day, 9, 45) + dt.timedelta(minutes=m), chain, spot=400.0)
        if m == 8:
            for r in snap:
                r["ingest_ts"] = None                     # the vendor stamp is missing on this whole book
        rows += snap
    write_book(tmp_path, day, rows)
    od = bt.load_option_day(bt.discover_option_books(tmp_path), day)
    assert od.undateable == 1 and len(od) == 29
    cfg = bt.paper_config()
    leg, _ = od.pick(5, "C", cfg, 400.0)
    assert len(od.rows_of(leg.occ_symbol)) == 29, "a row with no instant was offered as an observation"
    result = bt.replay_lot(od, 5, leg, rules=bt.paper_exit_rules(cfg), config=cfg, closes=[])
    assert result.scored and result.exit_reason == "quick_profit"


def ladder_result(od, entry_i, leg, rules):
    """The repository's own ExitLadder over the same observations, as ``replay_round_trip`` drives it."""
    from tbot.compute.timeto import market_date
    from tbot.market_calendar import can_submit_order
    from tbot.research.intraday_exit_replay import ExitLadder
    from tbot.research.option_book_replay import BookSnapshot, observations_for
    from tbot.risk.exits import SpotTrail

    opened_at = od.effective_at(entry_i)
    snaps = []
    for r in od.rows_of(leg.occ_symbol):
        q = od.book_quote(int(r))
        snaps.append(BookSnapshot(taken_at=q.taken_at, snapshot_key=q.snapshot_key, source=q.source,
                                  session_date=od.day, quotes={leg.occ_symbol: q}))
    ladder = ExitLadder(entry_price=leg.ask, opened_at=opened_at, expiry=leg.expiry,
                        occ_symbol=leg.occ_symbol, rules=rules)
    trail = SpotTrail()
    for obs in observations_for(snaps, leg.occ_symbol).observations:
        trail.note(obs.quote.spot, obs.at)
        if obs.at <= opened_at or market_date(obs.at) != market_date(opened_at):
            continue
        if not can_submit_order(obs.at)[0]:
            continue
        q = obs.quote
        step = ladder.observe(obs.at, q, trend=trail.trend(obs.at), theta=q.theta,
                              abs_delta=None if q.delta is None else abs(q.delta), spot=q.spot,
                              sigma_1m=None, sigma_1m_sample_count=0, spread=q.spread,
                              one_sided=not q.two_sided, quote_age_s=q.quote_age_s, trend_verdict=None)
        if step.filled:
            return obs.at, q.bid, step.reason
    return None


@pytest.mark.parametrize("name,path,n", [
    ("stop", lambda m: (1.98, 2.00) if m <= 5 else (round(max(0.5, 1.98 - 0.03 * (m - 5)), 2),
                                                    round(max(0.5, 1.98 - 0.03 * (m - 5)) + 0.02, 2)), 40),
    ("target", lambda m: (1.98, 2.00) if m <= 5 else (round(1.98 + 0.12 * (m - 5), 2),
                                                      round(1.98 + 0.12 * (m - 5) + 0.02, 2)), 40),
    ("time", lambda m: (1.98, 2.00), 90),
    ("session end", lambda m: (1.98, 2.00), 380),
])
def test_the_lot_and_the_ladder_disagreed_with_the_extra_rungs_off(tmp_path, name, path, n):
    """With the three rungs the ladder cannot feed switched off, ``Lot`` IS ``ExitLadder`` (same sale, same bid)."""
    import dataclasses

    lot_book(tmp_path, path, n=n)
    od = bt.load_option_day(bt.discover_option_books(tmp_path), BOOK_DAY)
    cfg = bt.paper_config()
    entry_i = 5 if name != "session end" else 330                    # 15:15
    leg, _ = od.pick(entry_i, "C", cfg, 400.0)
    plain = dataclasses.replace(bt.paper_exit_rules(cfg), quick_profit_enabled=False, giveback_enabled=False,
                                trailing_enabled=False, trend_mode="off")
    want = ladder_result(od, entry_i, leg, plain)
    got = bt.replay_lot(od, entry_i, leg, rules=plain, config=cfg, closes=[])
    assert want is not None and got.scored, name
    assert (got.exit_at, got.exit_bid, got.exit_reason) == want, name
    assert got.exit_reason == {"stop": "stop", "target": "target", "time": "time",
                               "session end": "session_end"}[name]
