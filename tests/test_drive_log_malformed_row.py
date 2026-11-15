"""A hand-edited opening-drive log row must refuse the drive, never crash the proposer.

The mistake (BLIND-RUN-A-2026-09-22, survivor 72): ``OpeningDriveLog.load``
checked only that the FILE was a JSON object, then trusted every row. A row that
was a string or a list raised ``AttributeError`` from ``row.get`` in
``fires_on``; a recorded ``move`` of ``"0.4%"`` raised ``ValueError`` from
``float(prior)`` in ``blocked``. ``readable`` stayed True in all three, so
nothing refused first. ``read_drive`` calls ``blocked`` unguarded, the app's
proposer calls ``read_drive`` outside its only try, and the engine's
``propose:`` handler then dropped EVERY intent of the cycle -- news, structural
and signal desk included -- on every in-window cycle of that date.

The module already promises the opposite for a hand-edited count and a
hand-edited timestamp. These tests hold it to that promise for the row shape and
the recorded move, and hold the other direction too: a damaged row on ANOTHER
date is that date's problem, not today's, so it must not retire the strategy.
"""

import datetime as dt
import json

import pytest

from tbot.config import load_config
from tbot.data.bars import Bar, BarSeries
from tbot.market_calendar import ET
from tbot.shadow_learning.compute.opening_drive import OpeningDriveLog, read_drive
from tests.legacy_chart_gate import legacy_no_chart_gate  # noqa: F401

DAY = dt.date(2026, 9, 8)          # a normal Tuesday
YESTERDAY = dt.date(2026, 9, 7)


def _et(day: dt.date, hh: int, mm: int) -> dt.datetime:
    return dt.datetime(day.year, day.month, day.day, hh, mm, tzinfo=ET)


def _series(*, open_px: float, last_px: float, last_at: dt.time) -> BarSeries:
    bars = [Bar(ts=_et(DAY, 9, 30), open=open_px, high=open_px, low=open_px,
                close=open_px, volume=1_000_000)]
    bars.append(Bar(ts=_et(DAY, last_at.hour, last_at.minute), open=open_px,
                    high=max(open_px, last_px), low=min(open_px, last_px),
                    close=last_px, volume=500_000))
    return BarSeries("TSLA", "5m", bars)


@pytest.fixture()
def paper_config():
    """Defaults as they ship on paper: several fires a day, the gap and move gates on."""
    return load_config({})


def _log_on_disk(tmp_path, days: dict) -> OpeningDriveLog:
    path = tmp_path / "opening_drive.json"
    path.write_text(json.dumps(days))
    return OpeningDriveLog(path=path)


_OLD_FIRE = _et(DAY, 9, 47).isoformat()     # more than the 120m hold before 12:00


@pytest.mark.parametrize("row", ["fired", [1], 7, None],
                         ids=["string", "list", "number", "null"])
def test_a_malformed_drive_log_row_refuses_the_drive_and_does_not_crash_the_proposer(
        tmp_path, paper_config, row):
    """Today's row is not an object: refused with a stated reason, no traceback."""
    lg = _log_on_disk(tmp_path, {DAY.isoformat(): row})
    why = lg.blocked(DAY, limit=3, move=0.02, now=_et(DAY, 12, 0),
                     min_gap_min=120.0, min_move_change=0.003)
    assert why is not None
    assert lg.fires_on(DAY) > 1_000        # counted as spent, never as free

    series = _series(open_px=400.0, last_px=402.0, last_at=dt.time(9, 45))
    reading = read_drive(now=_et(DAY, 9, 46), series=series,
                         config=paper_config, drive_log=lg)
    assert reading.fires is False
    assert "not a record" in reading.why


@pytest.mark.parametrize("prior", ["0.4%", [0.004], {"v": 0.004}, True],
                         ids=["percent-string", "list", "object", "bool"])
def test_a_non_numeric_recorded_move_refuses_rather_than_raises(tmp_path, prior):
    """``float(prior)`` on a hand-edited move raised ValueError into the proposer."""
    lg = _log_on_disk(tmp_path, {DAY.isoformat(): {
        "occ_symbol": "X", "direction": "up", "move": prior,
        "at": _OLD_FIRE, "fires": 1}})
    why = lg.blocked(DAY, limit=3, move=0.02, now=_et(DAY, 12, 0),
                     min_gap_min=120.0, min_move_change=0.003)
    assert why is not None and "will not parse" in why


@pytest.mark.parametrize("prior", ["NaN", "Infinity"])
def test_a_non_finite_recorded_move_is_not_read_as_a_new_signal(tmp_path, prior):
    """NaN compares false with everything, so ``abs(move - nan) < gate`` is False
    and the old code PERMITTED the re-fire: an unknown move read as a new one.
    Written as the bare JSON literal, which ``json.loads`` accepts."""
    path = tmp_path / "opening_drive.json"
    path.write_text(f'{{"{DAY.isoformat()}": {{"occ_symbol": "X", "direction": "up", '
                    f'"move": {prior}, "at": "{_OLD_FIRE}", "fires": 1}}}}')
    lg = OpeningDriveLog(path=path)
    assert lg.readable is True
    why = lg.blocked(DAY, limit=3, move=0.02, now=_et(DAY, 12, 0),
                     min_gap_min=120.0, min_move_change=0.003)
    assert why is not None and "will not parse" in why


def test_a_malformed_row_on_another_date_does_not_retire_the_drive_today(
        tmp_path, paper_config):
    """Requirement zero, the other direction.

    The obvious fix -- reject the whole file in ``load`` when any row is not an
    object -- marks the log unreadable, and an unreadable log refuses EVERY
    date. One damaged historical row would then retire the strategy for good.
    The damage is scoped to the date it is on.
    """
    lg = _log_on_disk(tmp_path, {YESTERDAY.isoformat(): "fired",
                                 "2026-09-04": {"move": "0.4%", "fires": 1}})
    assert lg.readable is True
    assert lg.blocked(DAY, limit=3, move=0.02, now=_et(DAY, 9, 46),
                      min_gap_min=120.0, min_move_change=0.003) is None
    series = _series(open_px=400.0, last_px=402.0, last_at=dt.time(9, 45))
    assert read_drive(now=_et(DAY, 9, 46), series=series,
                      config=paper_config, drive_log=lg).fires is True


def test_a_well_formed_new_move_still_refires_after_the_fix(tmp_path):
    """The guard must not refuse a legitimate re-fire, including a move the log
    holds as a numeric string (a harmless hand edit that parses exactly)."""
    for prior in (0.006, "0.006"):
        lg = _log_on_disk(tmp_path, {DAY.isoformat(): {
            "occ_symbol": "X", "direction": "up", "move": prior,
            "at": _OLD_FIRE, "fires": 1}})
        assert lg.blocked(DAY, limit=3, move=0.011, now=_et(DAY, 12, 0),
                          min_gap_min=120.0, min_move_change=0.003) is None


@pytest.mark.parametrize("row", ["fired", None], ids=["string", "null"])
def test_recording_a_fill_over_a_malformed_row_repairs_it_rather_than_raising(tmp_path, row):
    """``record`` counts prior fires through ``fires_on``, which also called
    ``row.get`` on whatever was there. It runs on the fill path, so a raise there
    would lose the day's record. The count is carried as spent, never reset --
    including for a null row, which a truthiness test read as no row at all."""
    lg = _log_on_disk(tmp_path, {DAY.isoformat(): row})
    lg.record(DAY, occ_symbol="TSLA260911C00400000", direction="up",
              move=0.006, at=_et(DAY, 9, 47))
    reloaded = OpeningDriveLog(path=tmp_path / "opening_drive.json")
    row = reloaded.days[DAY.isoformat()]
    assert isinstance(row, dict)
    assert row["fires"] > 1_000
    assert reloaded.blocked(DAY, limit=20) is not None
