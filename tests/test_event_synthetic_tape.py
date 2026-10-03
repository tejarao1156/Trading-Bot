"""Synthetic one-minute tapes for the event-study tests, and tests of the builder itself.

A tape built here is a seeded random walk over the real exchange calendar, 04:00 to
20:00 Eastern each session (the extended hours the cached tape carries), with named
jumps, removed minutes and splits. It is small enough that every test that needs one
runs in a fraction of a second, and it is the only tape the fast tests use: the real
cache is read only by tests that skip when it is absent.

The builder is tested because a wrong builder makes every test downstream pass for
the wrong reason.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import numpy as np
import pytest

from tbot.research import event_study as es
from tbot.research.event_calendar import CalendarEvent
from tbot.research.opra_cache import OHLCV_HEADER

ET = es.ET
DAY_MINUTES = 960          # 04:00 to 19:59 Eastern


def trading_days(first: dt.date, last: dt.date) -> list[dt.date]:
    return list(es.Sessions(first, last).days)


def at(day: dt.date, hh: int, mm: int = 0) -> int:
    """Whole epoch minutes of an Eastern wall-clock time."""
    return es.et_minute(day, hh, mm)


def make_tape(days: list[dt.date], *, seed: int = 7, sigma_bp: float = 1.5,
              price0: float = 100.0, jumps: dict[int, float] | None = None,
              drop: set[int] | None = None, splits: dict[dt.date, float] | None = None,
              volume: float = 1000.0) -> es.Tape:
    """A seeded random-walk tape. ``jumps`` maps an epoch minute to a jump in bp that
    lands in the bar STARTING at that minute. ``splits`` maps a day to a ratio: from
    that day's first bar the price is divided by it (the real tape is not adjusted)."""
    rng = np.random.default_rng(seed)
    minutes = np.concatenate([at(d, 4) + np.arange(DAY_MINUTES) for d in days]).astype(np.int64)
    steps = rng.normal(0.0, sigma_bp * 1e-4, minutes.shape[0])
    for minute, bp in (jumps or {}).items():
        steps[int(np.searchsorted(minutes, minute))] += bp * 1e-4
    logp = np.log(price0) + np.cumsum(steps)
    for day, ratio in (splits or {}).items():
        logp[int(np.searchsorted(minutes, at(day, 4))):] -= np.log(ratio)
    close = np.exp(logp)
    open_ = np.concatenate([[close[0]], close[:-1]])
    high = np.maximum(open_, close) * 1.00001
    low = np.minimum(open_, close) * 0.99999
    vol = volume * (1.0 + rng.random(minutes.shape[0]))
    keep = ~np.isin(minutes, list(drop)) if drop else np.ones(minutes.shape[0], dtype=bool)
    tape, _, _ = es.build_tape(minutes[keep], open_[keep], high[keep], low[keep], close[keep],
                               vol[keep])
    return tape


def make_event(kind: str, day: dt.date, hhmm: str | None = "10:00", *,
               label: str | None = None, relation: str = "", **extra) -> CalendarEvent:
    """A synthetic calendar row, in the shape the real module builds."""
    if hhmm is None:
        when, known = dt.datetime.combine(day, dt.time(0, 0), tzinfo=ET), False
    else:
        hh, mm = hhmm.split(":")
        when, known = dt.datetime.combine(day, dt.time(int(hh), int(mm)), tzinfo=ET), True
    return CalendarEvent(kind, label or f"synthetic {kind} {day}", when, known,
                         "https://synthetic.test/calendar", "synthetic", "",
                         session_relation=relation, **extra)


def write_cache(directory: Path, tape: es.Tape, name: str = "timeseries.get_range.synthetic.bin"
                ) -> Path:
    """Write ``tape`` as an ohlcv-1m file the way the vendor cache stores it."""
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    scale = 1_000_000_000
    with path.open("w") as fh:
        fh.write(OHLCV_HEADER + "\n")
        for i in range(len(tape)):
            fh.write(f"{int(tape.minute[i]) * 60 * scale},33,2,1,"
                     f"{round(tape.open[i] * scale)},{round(tape.high[i] * scale)},"
                     f"{round(tape.low[i] * scale)},{round(tape.close[i] * scale)},"
                     f"{int(tape.volume[i])}\n")
    return path


# ------------------------------------------------------------------ the builder
def test_the_synthetic_tape_has_a_bar_for_every_minute_and_the_jump_lands_where_named():
    days = trading_days(dt.date(2023, 3, 1), dt.date(2023, 3, 10))
    t = at(days[3], 10, 0)
    tape = make_tape(days, jumps={t: 50.0}, sigma_bp=0.0)
    assert len(tape) == len(days) * DAY_MINUTES
    i = tape.index_of(t)
    assert tape.close[i] / tape.close[i - 1] == pytest.approx(np.exp(0.005))
    assert tape.close[i - 1] == pytest.approx(tape.close[i - 2])


def test_a_dropped_minute_is_really_absent_and_a_split_divides_the_price():
    days = trading_days(dt.date(2023, 3, 1), dt.date(2023, 3, 10))
    gone = at(days[1], 9, 45)
    tape = make_tape(days, drop={gone}, splits={days[2]: 5.0}, sigma_bp=0.0)
    assert tape.index_of(gone) == -1
    assert abs(tape.close[tape.index_of(at(days[2], 9, 30))] * 5 - 100.0) < 1e-6


def test_the_cache_writer_round_trips_through_the_repositorys_own_reader(tmp_path):
    days = trading_days(dt.date(2023, 3, 1), dt.date(2023, 3, 3))
    tape = make_tape(days)
    write_cache(tmp_path, tape)
    loaded = es.load_tape(tmp_path)
    assert len(loaded.tape) == len(tape)
    assert np.array_equal(loaded.tape.minute, tape.minute)
    assert np.allclose(loaded.tape.close, tape.close, rtol=1e-8)
