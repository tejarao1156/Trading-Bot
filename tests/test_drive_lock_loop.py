"""DRIVE-LOCK (LEARN-6 / LEARN-2, 21 Nov 2026), the storage half: where the judged record lives.

``Calibration.judged_at_floor`` holds, per path, the last record that reached ``MIN_INDEPENDENT`` independent
windows: ``{n, wins, floor, seen_at, seen_by}``. ``LearningLoop`` writes it (``recalibrate``, and the boot seed in
``load`` BEFORE ``restate_path_performance``), carries it across every re-grade, and persists it with the lessons.
It is replaced only by a record that is itself at or over the floor: never lowered, never deleted.
"""
from __future__ import annotations

import datetime as dt
import json
import logging

import pytest

from tbot.learning import calibration as calibration_module
from tbot.learning.calibration import Calibration
from tbot.learning.earned import earned_confidence
from tbot.learning.evidence import MIN_INDEPENDENT
from tbot.learning.loop import LearningLoop
from tbot.learning.reflection import Outcome, Reflection

PATH = "opening_drive"
BASE = dt.datetime(2026, 10, 1, 14, 0, tzinfo=dt.UTC)
NOW = dt.datetime(2026, 11, 21, 20, 0, tzinfo=dt.UTC)


def _lesson(i: int, *, win: bool, carried_by: str = PATH, impaired: bool = False) -> Reflection:
    return Reflection(
        decision_id=f"{carried_by}|{i}", resolved_at=BASE + dt.timedelta(hours=3 * i), direction="up",
        event_class="STRUCTURAL", sources=("chart",), lesson="", venue="webull",
        outcome=Outcome(realised_pnl=5.0 if win else -5.0, friction=1.0, fees=0.1, holding_s=3600.0,
                        benchmark_move=0.01),
        carried_by=carried_by, impaired=impaired)


def _loop(tmp_path, n: int, wins: int, *, path: str = PATH, name: str = "lessons.json") -> LearningLoop:
    lp = LearningLoop(path=tmp_path / name)
    lp.reflections.resolved = [_lesson(i, win=i < wins, carried_by=path) for i in range(n)]
    return lp


def _recalibrate(lp: LearningLoop, now: dt.datetime = NOW) -> Calibration:
    cal = lp.recalibrate(now, band_floors={}, source_weights={}, class_direction={})
    assert cal is not None
    return cal


def _stored(tmp_path, *, n: int = 31, wins: int = 10, judged=None, name: str = "lessons.json") -> None:
    """A lessons file as an older bot wrote it: a path record, no (or a given) judged mark."""
    cal = {"band_floors": {}, "source_weights": {}, "class_direction": {},
           "path_performance": {PATH: {"n": n, "wins": wins, "lots": n + 18, "net_after_costs": -471.56,
                                       "net_source": "ledger", "verdict": "unproven"}},
           "model_error_abs": None, "adjustments": [], "updated_at": BASE.isoformat(), "observations": 0,
           "refused_sources": {}}
    if judged is not None:
        cal["judged_at_floor"] = judged
    (tmp_path / name).write_text(json.dumps({"resolved": [], "observations": [], "pending": [], "entry": {},
                                             "attributed": {}, "calibration": cal}))


def test_the_premise_the_fixture_grades_n_independent_windows(tmp_path):
    cal = _recalibrate(_loop(tmp_path, 31, 10))
    row = cal.path_performance[PATH]
    assert (row["n"], row["wins"]) == (31, 10)


def test_a_mark_was_written_below_the_floor(tmp_path):
    lp = _loop(tmp_path, MIN_INDEPENDENT - 1, 9)
    assert _recalibrate(lp).judged_at_floor == {}, "a record under the floor is not a judgement"
    lp = _loop(tmp_path, MIN_INDEPENDENT, 9)
    mark = _recalibrate(lp).judged_at_floor[PATH]
    assert (mark["n"], mark["wins"], mark["floor"]) == (MIN_INDEPENDENT, 9, MIN_INDEPENDENT)
    assert mark["seen_by"] == "recalibrate" and mark["seen_at"] == NOW.isoformat()


def test_a_mark_is_replaced_only_by_a_record_at_or_over_the_floor(tmp_path):
    lp = _loop(tmp_path, 31, 10)
    _recalibrate(lp)
    lp.reflections.resolved = lp.reflections.resolved[:28]          # a smaller record
    cal = _recalibrate(lp, NOW + dt.timedelta(minutes=5))
    assert cal.path_performance[PATH]["n"] == 28
    assert cal.judged_at_floor[PATH]["n"] == 31, "a smaller record lowered the mark"
    lp.reflections.resolved = [_lesson(i, win=i < 33) for i in range(40)]      # a better one at the floor
    cal = _recalibrate(lp, NOW + dt.timedelta(minutes=10))
    assert (cal.judged_at_floor[PATH]["n"], cal.judged_at_floor[PATH]["wins"]) == (40, 33)


def test_a_regrade_cleared_the_floor_mark(tmp_path, monkeypatch):
    """A window-rule change drops the drive's count from 31 to 29 on the next recalibration."""
    lp = _loop(tmp_path, 31, 10)
    _recalibrate(lp)
    monkeypatch.setattr(calibration_module, "_independent", lambda rows: list(rows)[:29])
    cal = _recalibrate(lp, NOW + dt.timedelta(minutes=5))
    assert cal.path_performance[PATH]["n"] == 29, "the premise: the re-grade dropped the count"
    mark = cal.judged_at_floor[PATH]
    assert (mark["n"], mark["wins"]) == (31, 10), "the re-grade cleared the judged record"
    held = earned_confidence(PATH, 0.55, cal.path_performance[PATH], break_even=0.70, judged=mark)
    assert held.confidence < 0.33 and held.demoted, held


def test_a_withdrawn_path_cleared_the_floor_mark(tmp_path):
    """Every lesson of the drive is now dropped as degraded: the measurement no longer produces the path."""
    lp = _loop(tmp_path, 31, 10)
    _recalibrate(lp)
    lp.reflections.resolved = ([_lesson(i, win=i < 10, impaired=True) for i in range(31)]
                               + [_lesson(0, win=True, carried_by="long_term")])
    cal = _recalibrate(lp, NOW + dt.timedelta(minutes=5))
    assert PATH not in cal.path_performance, "the premise: the active record no longer has the path"
    assert PATH in lp._withdrawn_paths
    assert cal.judged_at_floor[PATH]["n"] == 31, "withdrawing the path cleared the judged record"


def test_a_ledger_that_could_not_be_read_cleared_the_floor_mark(tmp_path):
    """`recalibrate` leaves the calibration exactly as it was when the ledger cannot be read: marks included."""
    lp = _loop(tmp_path, 31, 10)
    cal = _recalibrate(lp)
    lp.ledger_tiers = lambda ledger: None          # a read that failed
    lp.recorded_venues = lambda ledger: None
    lp.conn = object()
    again = lp.recalibrate(NOW + dt.timedelta(minutes=5), band_floors={}, source_weights={}, class_direction={})
    assert again is cal and again.judged_at_floor[PATH]["n"] == 31


def test_the_floor_mark_did_not_survive_a_restart(tmp_path):
    lp = _loop(tmp_path, 31, 10)
    cal = _recalibrate(lp)
    assert lp.save()
    on_disk = json.loads((tmp_path / "lessons.json").read_text())["calibration"]
    assert on_disk["judged_at_floor"][PATH]["n"] == 31, "the mark is not in lessons.json"
    reborn = LearningLoop(path=tmp_path / "lessons.json")
    reborn.load()
    assert reborn.calibration.judged_at_floor == cal.judged_at_floor
    # the second copy, calibration.json, carries it too
    cal.save(tmp_path / "calibration.json")
    assert Calibration.load(tmp_path / "calibration.json").judged_at_floor == cal.judged_at_floor


def test_an_older_lessons_file_loaded_as_never_judged(tmp_path):
    _stored(tmp_path, n=12, wins=4)
    lp = LearningLoop(path=tmp_path / "lessons.json")
    lp.load()
    assert lp.calibration.judged_at_floor == {}, "a record of 12 windows was marked as judged"
    assert lp.floor_marks_unsaved is False
    assert Calibration.from_dict({"path_performance": {}}).judged_at_floor == {}


def test_the_boot_seeds_the_mark_from_the_stored_record(tmp_path):
    """The first boot of the lock build: the stored record (31, 10) has no mark yet. The seed takes it."""
    _stored(tmp_path)
    lp = LearningLoop(path=tmp_path / "lessons.json")
    lp.load()
    mark = lp.calibration.judged_at_floor[PATH]
    assert (mark["n"], mark["wins"], mark["floor"], mark["seen_by"]) == (31, 10, MIN_INDEPENDENT, "boot")
    assert dt.datetime.fromisoformat(mark["seen_at"]).utcoffset() is not None, "seen_at must be timezone-aware"
    assert lp.floor_marks_unsaved is True


def test_a_count_change_in_the_boot_that_first_marked_it_cleared_it(tmp_path, monkeypatch):
    """A counting change ships in the same boot as the lock: `restate_path_performance` re-measures the stored
    record and lowers it to 29. The mark must already hold 31 by then (seed BEFORE the restate)."""
    _stored(tmp_path)

    def restate(self, conn=None, *, now=None):
        self.calibration.path_performance[PATH]["n"] = 29
        return {"restated": [], "unchanged": [], "unmeasurable": [], "dropped_from_measurement": [],
                "saved": False, "ran": True, "why": None}

    monkeypatch.setattr(LearningLoop, "restate_path_performance", restate)
    lp = LearningLoop(path=tmp_path / "lessons.json")
    lp.load()
    assert lp.calibration.path_performance[PATH]["n"] == 29, "the premise: the boot lowered the count"
    assert lp.calibration.judged_at_floor[PATH]["n"] == 31, "the mark was taken after the restate"


def test_a_reporting_process_wrote_the_floor_mark(tmp_path):
    """`load` seeds in memory and writes nothing (a `--status` beside the live bot, the repair script's dry run)."""
    _stored(tmp_path)
    before = (tmp_path / "lessons.json").read_bytes()
    lp = LearningLoop(path=tmp_path / "lessons.json")
    lp.load()
    assert lp.calibration.judged_at_floor[PATH]["n"] == 31
    assert (tmp_path / "lessons.json").read_bytes() == before, "load wrote the file"
    assert lp.floor_marks_unsaved is True
    assert lp.save()
    assert lp.floor_marks_unsaved is False
    assert json.loads((tmp_path / "lessons.json").read_text())["calibration"]["judged_at_floor"][PATH]["n"] == 31


def test_a_recalibration_with_no_change_rewrote_the_mark(tmp_path):
    lp = _loop(tmp_path, 31, 10)
    first = _recalibrate(lp).judged_at_floor[PATH]
    assert lp.floor_marks_unsaved is True
    assert lp.save() and lp.floor_marks_unsaved is False
    again = _recalibrate(lp, NOW + dt.timedelta(hours=1)).judged_at_floor[PATH]
    assert again == first, "an unchanged record refreshed its stamp"
    assert lp.floor_marks_unsaved is False, "an unchanged record asked for a save"


def test_a_corrupt_mark_in_the_file_stopped_the_boot(tmp_path, caplog):
    good = {"n": 31, "wins": 10, "floor": 30, "seen_at": NOW.isoformat(), "seen_by": "boot"}
    _stored(tmp_path, n=12, wins=4,
            judged={PATH: good, "macd_rsi": {"n": "x"}, "long_term": 7, "mean_reversion": {**good, "wins": 99}})
    with caplog.at_level(logging.WARNING, logger="tbot"):
        lp = LearningLoop(path=tmp_path / "lessons.json")
        lp.load()
    assert set(lp.calibration.judged_at_floor) == {PATH}, lp.calibration.judged_at_floor
    assert sum("judged" in r.getMessage() for r in caplog.records) >= 1, "a dropped mark was not reported"
    _stored(tmp_path, n=12, wins=4, judged="nonsense")
    LearningLoop(path=tmp_path / "lessons.json").load()          # must not raise


def test_a_naive_clock_stamped_a_mark_as_utc(tmp_path):
    """A naive instant is an error, not a default-to-UTC: no mark is written, the recalibration still returns."""
    lp = _loop(tmp_path, 31, 10)
    cal = lp.recalibrate(dt.datetime(2026, 11, 21, 15, 0), band_floors={}, source_weights={}, class_direction={})
    assert cal is not None and cal.path_performance[PATH]["n"] == 31
    assert cal.judged_at_floor == {}


def test_a_fault_in_the_mark_stopped_the_recalibration(tmp_path, monkeypatch):
    lp = _loop(tmp_path, 31, 10)

    def boom(*a, **k):
        raise RuntimeError("boom")

    monkeypatch.setattr(LearningLoop, "_note_floor_judgements", boom)
    cal = _recalibrate(lp)                     # a cycle never raises
    assert cal.path_performance[PATH]["n"] == 31


def test_every_path_keeps_a_mark(tmp_path):
    """Q2 of the brief: every path keeps its judged record; only the drive's gate reads it today."""
    lp = _loop(tmp_path, 31, 20, path="long_term")
    assert "long_term" in _recalibrate(lp).judged_at_floor


@pytest.mark.parametrize("raw", [None, [], "x", 3])
def test_from_dict_tolerates_a_judged_section_of_the_wrong_type(raw):
    assert Calibration.from_dict({"judged_at_floor": raw}).judged_at_floor == {}


def test_the_mark_was_lost_when_lessons_were_recovered_from_the_backup(tmp_path):
    """Review of 22 Nov 2026, surviving mutant M06: no test covered the lock through the `.bak` recovery of `load`. The
    main file is damaged, the backup holds a record of 29 windows and the mark of 31: the lock must hold."""
    mark = {"n": 31, "wins": 10, "floor": 30, "seen_at": "2026-11-21T20:00:00+00:00", "seen_by": "boot"}
    _stored(tmp_path, n=29, wins=9, judged={PATH: mark}, name="lessons.json.bak")
    (tmp_path / "lessons.json").write_text("{not json")
    lp = LearningLoop(path=tmp_path / "lessons.json")
    lp.load()
    assert lp.calibration.judged_at_floor[PATH]["n"] == 31, "the backup recovery dropped the mark"
    assert lp.calibration.path_performance[PATH]["n"] == 29
    held = earned_confidence(PATH, 0.55, lp.calibration.path_performance[PATH], break_even=0.70,
                             judged=lp.calibration.judged_at_floor[PATH])
    assert held.demoted and held.confidence < 0.33, held
