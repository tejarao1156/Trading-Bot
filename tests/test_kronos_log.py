"""``tbot.storage.kronos_log.KronosLog`` is append-only and idempotent on its natural
key: a restart, or a retried cycle, must never duplicate a row. Modeled on
``tests/test_macd_rsi_watch_logic.py``'s own log tests, for the Kronos watcher's own,
smaller file.
"""
from __future__ import annotations

import datetime as dt
import math

from tbot.storage.kronos_log import KINDS, KronosLog, clean_symbol, json_safe


def test_a_restart_wrote_the_same_forecast_row_twice(tmp_path):
    """The mistake this guards: a process restarting mid-cycle re-appends a forecast
    it had already recorded, doubling the row on disk. A fresh ``KronosLog`` pointed
    at the same directory (simulating a restart, which rebuilds all in-memory state
    from the file) must still refuse the duplicate."""
    day = dt.date(2026, 10, 27)
    log1 = KronosLog(tmp_path)
    assert log1.append("TSLA", day, "forecast", "fc|1", {"horizon_minutes": 5}) is True
    assert log1.append("TSLA", day, "forecast", "fc|1", {"horizon_minutes": 5}) is False

    log2 = KronosLog(tmp_path)                       # a fresh process, same directory
    assert log2.append("TSLA", day, "forecast", "fc|1", {"horizon_minutes": 999}) is False
    rows = log2.read_day("TSLA", day)
    assert len(rows) == 1
    assert rows[0]["horizon_minutes"] == 5            # the ORIGINAL row, not overwritten

    path = log1.path_for("TSLA", day)
    assert path.read_text().count("\n") == 1


def test_a_different_key_was_refused_as_a_duplicate():
    """The mistake this guards: treating two different forecasts (different horizon,
    same minute) as the same row because only part of the key was compared."""
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        log = KronosLog(d)
        day = dt.date(2026, 10, 27)
        assert log.append("TSLA", day, "forecast", "fc|5", {"horizon_minutes": 5}) is True
        assert log.append("TSLA", day, "forecast", "fc|15", {"horizon_minutes": 15}) is True
        rows = log.read_day("TSLA", day)
        assert len(rows) == 2


def test_an_unknown_kind_was_silently_accepted(tmp_path):
    log = KronosLog(tmp_path)
    day = dt.date(2026, 10, 27)
    assert log.append("TSLA", day, "shadow_open", "x", {}) is False     # not a Kronos kind
    assert log.read_day("TSLA", day) == []
    assert set(KINDS) == {"cycle", "forecast", "grade"}


def test_a_torn_last_line_stopped_every_later_read(tmp_path):
    """A killed process can leave a half-written last line. It must be skipped, not
    treated as fatal -- CLAUDE.md section 6, "a cycle never raises"."""
    log = KronosLog(tmp_path)
    day = dt.date(2026, 10, 27)
    log.append("TSLA", day, "forecast", "fc|1", {"horizon_minutes": 5})
    path = log.path_for("TSLA", day)
    with open(path, "a") as fh:
        fh.write('{"kind": "forecast", "key": "fc|2", "symbol": "TS')   # torn, no newline

    fresh = KronosLog(tmp_path)
    rows = fresh.read_day("TSLA", day)
    assert len(rows) == 1 and rows[0]["key"] == "fc|1"


def test_a_write_to_an_unwritable_directory_raised(tmp_path, monkeypatch):
    """A full disk, or any write failure, must be caught and counted, never raised
    into the caller's cycle."""
    log = KronosLog(tmp_path)
    day = dt.date(2026, 10, 27)

    def boom(*a, **k):
        raise OSError("disk full (simulated)")

    monkeypatch.setattr("builtins.open", boom)
    assert log.append("TSLA", day, "forecast", "fc|1", {}) is False
    assert log.write_failures >= 1
    assert log.last_error and "disk full" in log.last_error


def test_a_nan_forecast_field_was_written_as_zero():
    """CLAUDE.md section 2: "unknown is not zero." A NaN percent-move must serialise
    to JSON ``null``, never ``0``."""
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        log = KronosLog(d)
        day = dt.date(2026, 10, 27)
        log.append("TSLA", day, "forecast", "fc|1", {"predicted_close_pct": math.nan})
        raw = log.path_for("TSLA", day).read_text()
        assert "null" in raw
        assert "NaN" not in raw
        row = log.read_day("TSLA", day)[0]
        assert row["predicted_close_pct"] is None


def test_json_safe_keeps_unknown_unknown():
    assert json_safe(float("nan")) is None
    assert json_safe(float("inf")) is None
    assert json_safe({"a": float("nan"), "b": 1.0}) == {"a": None, "b": 1.0}


def test_clean_symbol_refuses_a_path_shaped_symbol():
    assert clean_symbol("../../etc/passwd") is None
    assert clean_symbol("TSLA") == "TSLA"
    assert clean_symbol(123) is None
