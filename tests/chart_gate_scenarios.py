"""The scenarios the chart gate's equivalence golden is made of, and a way to dump it.

``fixtures/chart_gate_off_golden_9e5245d.json`` holds what ``read_drive`` returned at base_tsla
commit 9e5245d -- the commit BEFORE the chart gate -- for every scenario below: one recorded
five-minute tape (``tsla_5m_20260904.json.gz``, 390 real bars, the 4 Sep 2026 session last),
every decision clock from 09:31 to 15:00, both bar conventions (the stockanalysis five-minute
series with its forming bar, and the Webull book's final-only series), two thresholds, two fire
caps, two re-fire gaps and five states of the drive log. The golden was produced by running this
module's ``dump_golden`` at 9e5245d; this file imports nothing the gate added, so it can be run
against that older commit again.

The test (``tests/test_the_chart_gate_changed_a_decision_with_the_gate_off.py``) re-runs the
grid on the current code with the gate OFF and demands the same answer byte for byte.
"""
from __future__ import annotations

import datetime as dt
import gzip
import json
from collections.abc import Iterator
from functools import cache
from pathlib import Path

from tbot.config import load_config
from tbot.data.bars import BarSeries, parse_sa_candles
from tbot.market_calendar import ET
from tbot.shadow_learning.compute.opening_drive import OpeningDriveLog, read_drive

FIXTURES = Path(__file__).parent / "fixtures"
TAPE = FIXTURES / "tsla_5m_20260904.json.gz"
GOLDEN = FIXTURES / "chart_gate_off_golden_9e5245d.json.gz"
DAY = dt.date(2026, 9, 4)

FIELDS = ("fires", "in_window", "direction", "move", "session_open", "last", "why",
          "bar_age_s")
"""The fields ``DriveReading`` had at 9e5245d. The chart gate adds one (``chart``); it is not
compared here, because the point is that every field that existed is unchanged."""


@cache
def tape() -> BarSeries:
    with gzip.open(TAPE, "rb") as fh:
        return parse_sa_candles(json.loads(fh.read()), "TSLA", "5m")


def _clocks() -> list[dt.datetime]:
    out = []
    base = dt.datetime(DAY.year, DAY.month, DAY.day, 9, 31, 7, tzinfo=ET)
    t = base
    while t < dt.datetime(DAY.year, DAY.month, DAY.day, 15, 1, tzinfo=ET):
        out.append(t)
        t += dt.timedelta(minutes=9, seconds=13)
    out.append(dt.datetime(DAY.year, DAY.month, DAY.day, 9, 30, 0, tzinfo=ET))
    out.append(dt.datetime(DAY.year, DAY.month, DAY.day, 15, 59, 59, tzinfo=ET))
    return out


def _fired(move: float, at: dt.time, *, fires: int = 1, direction: str = "up") -> OpeningDriveLog:
    log = OpeningDriveLog(path=None)
    stamp = dt.datetime(DAY.year, DAY.month, DAY.day, at.hour, at.minute, tzinfo=ET)
    for _ in range(fires):
        log.record(DAY, occ_symbol="TSLA260910C00350000", direction=direction,
                   move=move, at=stamp)
    return log


def _log_states() -> dict[str, object]:
    broken = OpeningDriveLog(path=None)
    broken.readable = False
    return {
        "none": None,
        "empty": OpeningDriveLog(path=None),
        "one-up-0940": _fired(0.012, dt.time(9, 40)),
        "one-down-1030": _fired(-0.004, dt.time(10, 30), direction="down"),
        "capped": _fired(0.012, dt.time(9, 40), fires=15),
        "unreadable": broken,
    }


def _config(threshold: float, cap: int, gap: float, profile: str) -> dict:
    cfg = load_config({}) | {"opening_drive_move_threshold": threshold,
                             "opening_drive_max_fires_per_day": cap,
                             "drive_refire_min_gap_min": gap}
    cfg["profile"] = profile
    return cfg


def scenarios() -> Iterator[tuple[str, dict]]:
    """``(key, read_drive kwargs)`` for every scenario, in a fixed order."""
    full = tape()
    for now in _clocks():
        visible = BarSeries(full.symbol, full.interval,
                            [b for b in full.bars if b.ts <= now])
        for final_only in (False, True):
            for threshold in (0.003, 0.01):
                for cap in (1, 15):
                    for gap in (30.0, 120.0):
                        for state, log in _log_states().items():
                            key = (f"{now:%H:%M:%S}|final={int(final_only)}|thr={threshold}|"
                                   f"cap={cap}|gap={gap}|log={state}")
                            yield key, dict(
                                now=now, series=visible,
                                config=_config(threshold, cap, gap, "paper"),
                                drive_log=log, venue_is_remote=False,
                                final_only=final_only,
                                source="webull" if final_only else None)
        # prod: refused whatever the tape says
        yield f"{now:%H:%M:%S}|prod", dict(
            now=now, series=visible, config=_config(0.003, 1, 30.0, "prod"),
            drive_log=None, venue_is_remote=False)


def outcome(reading) -> list:
    """The reading's pre-gate fields as plain JSON values, floats exactly as they are."""
    out = []
    for name in FIELDS:
        value = getattr(reading, name)
        out.append(value)
    return out


def dump_golden(path: Path = GOLDEN) -> int:
    data = {key: outcome(read_drive(**kwargs)) for key, kwargs in scenarios()}
    with gzip.open(path, "wt") as fh:
        fh.write(json.dumps({"scenarios": data}, sort_keys=True, separators=(",", ":")))
    return len(data)


def load_golden(path: Path = GOLDEN) -> dict[str, list]:
    with gzip.open(path, "rt") as fh:
        return json.load(fh)["scenarios"]
