"""DRIVE-LOCK fix round (22 Nov 2026, review findings SF2, SF3 and the surviving mutant M06).

SF2. When the lock cannot read what it needs (a bad field in the stored calibration, or `lessons.json` and its backup
both unreadable) it used to fail OPEN: the drive got its prior 0.55 back and the boot line said "never judged", at
INFO. That is the mistake the lock exists to stop, reached by another door, and "never judged" asserts something nobody
knows ("unknown is not zero", CLAUDE.md section 2). The lock now fails CLOSED: with no readable record for the path it
is held as judged and refused, at a stated confidence (0.0, a refusal and not a measurement), and the loop logs at
ERROR naming the cause. A path whose record IS readable is judged on it as before: a drive that was never at the
floor still learns by trading. It is the coordinator's reading of section 2, for the operator to confirm, and one
constant (`earned.LOCK_FAILS_CLOSED`) puts the old behaviour back.

(SF3, the floor of the mark, is tested in `tests/test_drive_lock_earned.py`; M06, the `.bak` recovery, in
`tests/test_drive_lock_loop.py`.)
"""
from __future__ import annotations

import ast
import datetime as dt
import json
import logging
import pathlib
from types import SimpleNamespace

import pytest

from tbot.config import load_config
from tbot.learning import earned as earned_module
from tbot.learning.calibration import Calibration
from tbot.learning.earned import earned_confidence
from tbot.learning.evidence import MIN_INDEPENDENT
from tbot.learning.loop import LearningLoop
from tbot.learning.reflection import Outcome, Reflection
from tbot.shadow_learning.compute.opening_drive import STRATEGY, OpeningDriveLog
from tests.legacy_chart_gate import legacy_no_chart_gate  # noqa: F401
from tests.test_opening_drive import (  # noqa: F401  (drive_chain is a fixture)
    DAY,
    _drive_surface,
    _DriveView,
    _et,
    _series,
    drive_chain,
)

APP = pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot" / "app.py"
PATH = "opening_drive"
PRIOR = 0.55
BE = 0.70
BAR = 0.33
CAUSE = "the stored calibration could not be read (ValueError)"
BASE = dt.datetime(2026, 10, 1, 14, 0, tzinfo=dt.UTC)
NOW = dt.datetime(2026, 11, 21, 20, 0, tzinfo=dt.UTC)
MARK = {"n": 31, "wins": 10, "floor": 30, "seen_at": "2026-11-21T20:00:00+00:00", "seen_by": "boot"}


def _gate(perf, judged=None, unreadable=None):
    return earned_confidence(PATH, PRIOR, perf, break_even=BE, judged=judged, judged_unreadable=unreadable)


# ---------------------------------------------------------------------------------------------------- the pure half
@pytest.mark.parametrize("perf", [None, {}, {"n": "x"}, {"n": 5, "wins": 9}, {"n": -1, "wins": 0}, "garbage", [1, 2]],
                         ids=["never graded", "empty", "will not parse", "inconsistent", "negative", "a string",
                              "a list"])
def test_an_unreadable_lock_returned_the_drive_to_its_prior(perf):
    held = _gate(perf, None, CAUSE)
    assert held.confidence == 0.0 and held.adapted and held.demoted, held
    assert held.confidence < BAR
    assert CAUSE in held.reason and "fails closed" in held.reason and PATH in held.reason, held.reason


def test_a_record_at_or_over_the_floor_is_judged_afresh_even_when_the_lock_is_unreadable():
    """From the floor up the record is judged on what it says, as before: it is the measured value, and it is marked
    by the loop at the same moment."""
    assert _gate({"n": 31, "wins": 10}, None, CAUSE) == _gate({"n": 31, "wins": 10})
    assert _gate({"n": 40, "wins": 33}, None, CAUSE) == _gate({"n": 40, "wins": 33})


def test_a_record_under_the_floor_was_not_held_when_the_lock_could_not_tell_if_it_was_judged():
    """Under the floor the record cannot say whether the drive was judged earlier (31 windows, refused, then a count
    of 29 is the cliff the lock exists for). When the stored judged records could not be read, that is unknown, and
    unknown is held."""
    for perf in ({"n": 12, "wins": 4}, {"n": 29, "wins": 9}, {"n": 0, "wins": 0}):
        held = _gate(perf, None, CAUSE)
        assert held.confidence == 0.0 and held.demoted, (perf, held)


def test_a_readable_mark_beat_the_unreadable_flag():
    """A valid mark is the measured value. With it the lock holds at the mark's own verdict (0.186), not at 0.0; an
    admitted mark holds nothing, and the cause does not turn it into a refusal."""
    held = _gate({"n": 29, "wins": 9}, MARK, CAUSE)
    assert held.confidence == pytest.approx(0.186, abs=0.001) and held.demoted, held
    assert "fails closed" not in held.reason, held.reason
    admitted = _gate(None, {"n": 40, "wins": 33, "floor": 30}, CAUSE)
    assert admitted.confidence == PRIOR and not admitted.demoted, admitted


def test_the_fail_closed_switch_is_one_constant(monkeypatch):
    assert earned_module.LOCK_FAILS_CLOSED is True
    monkeypatch.setattr(earned_module, "LOCK_FAILS_CLOSED", False)
    assert _gate(None, None, CAUSE).confidence == PRIOR, "the one constant did not put the old behaviour back"


@pytest.mark.parametrize("junk", ["garbage", [1, 2], 7, True])
def test_a_record_that_was_not_a_table_raised_in_the_gate(junk):
    """Found by the fail-closed tests: a damaged file can leave a string where a path record belongs, and `.get` on it
    raised AttributeError out of a function that says it never raises."""
    assert _gate(junk).confidence == PRIOR


@pytest.mark.parametrize("junk", [None, "", 7, True, ["x"], {"a": 1}])
def test_a_cause_that_is_not_text_is_not_a_cause(junk):
    assert _gate(None, None, junk).confidence == PRIOR


def test_the_unreadable_lock_never_raises():
    class Odd(str):
        def __str__(self):
            raise RuntimeError("boom")

        __repr__ = __str__

    for perf in (None, "x", 7, [], {"n": float("inf")}):
        try:
            _gate(perf, None, Odd("cause"))
        except Exception as exc:                                    # pragma: no cover
            pytest.fail(f"the gate raised on {perf!r}: {exc!r}")


# --------------------------------------------------------------------------------------------------------- the loop
def _stored(tmp_path, *, name="lessons.json", cal_updates=None, perf=None, judged=None, judged_table=None,
            top_updates=None):
    """A lessons file. ``judged`` is the drive's judged record, stored as ``{PATH: judged}``; ``judged_table`` is the
    whole stored table as given (to store a table that is damaged)."""
    cal = {"band_floors": {}, "source_weights": {}, "class_direction": {},
           "path_performance": {} if perf is None else {PATH: perf},
           "model_error_abs": None, "adjustments": [], "updated_at": BASE.isoformat(), "observations": 0,
           "refused_sources": {}}
    if judged is not None:
        cal["judged_at_floor"] = {PATH: judged}
    if judged_table is not None:
        cal["judged_at_floor"] = judged_table
    cal.update(cal_updates or {})
    payload = {"resolved": [], "observations": [], "pending": [], "entry": {}, "attributed": {}, "calibration": cal}
    payload.update(top_updates or {})
    (tmp_path / name).write_text(json.dumps(payload))


def _load(tmp_path) -> LearningLoop:
    lp = LearningLoop(path=tmp_path / "lessons.json")
    lp.load()
    return lp


def _gate_of(lp: LearningLoop):
    cal = lp.calibration
    perf = (cal.path_performance or {}).get(PATH) if cal is not None else None
    judged = (cal.judged_at_floor or {}).get(PATH) if cal is not None else None
    return _gate(perf, judged, lp.lock_unreadable)


@pytest.mark.parametrize("updates", [{"observations": "x"}, {"adjustments": [{"nope": 1}]}],
                         ids=["observations", "adjustments"])
def test_a_bad_field_elsewhere_cost_the_lock_its_mark(tmp_path, updates):
    """One bad field makes `Calibration.from_dict` raise and the loop start from the priors. The lock's own state is
    read from the raw section on its own, so the mark and a record at the floor are not lost with the rest."""
    _stored(tmp_path, cal_updates=updates, perf={"n": 29, "wins": 9}, judged=MARK)
    lp = _load(tmp_path)
    assert lp.calibration is not None and lp.calibration.judged_at_floor[PATH]["n"] == 31
    assert lp.lock_unreadable is None, lp.lock_unreadable
    held = _gate_of(lp)
    assert held.confidence == pytest.approx(0.186, abs=0.001) and held.demoted, held


def test_a_bad_field_elsewhere_dropped_a_record_at_the_floor_with_no_mark(tmp_path):
    _stored(tmp_path, cal_updates={"observations": "x"}, perf={"n": 31, "wins": 10})
    lp = _load(tmp_path)
    mark = lp.calibration.judged_at_floor[PATH]
    assert (mark["n"], mark["wins"], mark["floor"]) == (31, 10, MIN_INDEPENDENT)
    assert lp.floor_marks_unsaved, "a salvaged mark was never going to be saved"
    assert lp.lock_unreadable is None
    assert _gate_of(lp).demoted


def test_a_bad_field_elsewhere_refused_a_drive_that_was_never_judged(tmp_path):
    """Fail closed is for what cannot be read. A drive with a readable record under the floor and no mark was never
    judged: it keeps learning by trading, whatever else is wrong in the file."""
    _stored(tmp_path, cal_updates={"observations": "x"}, perf={"n": 12, "wins": 4})
    lp = _load(tmp_path)
    assert lp.lock_unreadable is None
    assert _gate_of(lp).confidence == PRIOR
    _stored(tmp_path, cal_updates={"observations": "x"}, perf=None)
    lp = _load(tmp_path)
    assert lp.lock_unreadable is None and _gate_of(lp).confidence == PRIOR


@pytest.mark.parametrize("what,cal_updates,perf,judged_table", [
    ("the drive's own record is garbage", {}, "garbage", None),
    ("the path table is not a table", {"path_performance": "x"}, None, None),
    ("the judged table is not a table", {}, {"n": 29, "wins": 9}, "x"),
    ("a judged record is unreadable", {}, {"n": 29, "wins": 9}, {PATH: {"n": 31}}),
    ("a judged record is damaged beside a readable one", {}, {"n": 29, "wins": 9},
     {PATH: {"n": 31}, "other": {"n": 40, "wins": 30, "floor": 30}}),
])
def test_a_lock_that_could_not_read_its_state_acted_on_its_prior(tmp_path, caplog, what, cal_updates, perf,
                                                                 judged_table):
    _stored(tmp_path, cal_updates=cal_updates, perf=perf, judged_table=judged_table)
    with caplog.at_level(logging.ERROR, logger="tbot"):
        lp = _load(tmp_path)
    assert lp.lock_unreadable and isinstance(lp.lock_unreadable, str), what
    held = _gate_of(lp)
    assert held.confidence == 0.0 and held.demoted and lp.lock_unreadable in held.reason, (what, held)
    errors = [r for r in caplog.records if r.levelno >= logging.ERROR and lp.lock_unreadable in r.getMessage()]
    assert errors, f"{what}: no ERROR named the cause: {caplog.text}"
    assert "fail" in errors[0].getMessage().lower() and "closed" in errors[0].getMessage().lower()


def test_lessons_and_the_backup_both_damaged_acted_on_the_prior(tmp_path, caplog):
    (tmp_path / "lessons.json").write_text("{not json")
    (tmp_path / "lessons.json.bak").write_text("[1, 2")
    with caplog.at_level(logging.ERROR, logger="tbot"):
        lp = _load(tmp_path)
    assert lp.lock_unreadable and "lessons.json" in lp.lock_unreadable, lp.lock_unreadable
    assert _gate_of(lp).confidence == 0.0
    assert any(r.levelno >= logging.ERROR for r in caplog.records), caplog.text


def test_only_the_main_file_damaged_and_no_backup_acted_on_the_prior(tmp_path):
    (tmp_path / "lessons.json").write_text("not json")
    lp = _load(tmp_path)
    assert lp.lock_unreadable and _gate_of(lp).confidence == 0.0


def test_a_first_start_is_not_a_lost_file(tmp_path):
    """No lessons file and no backup is a first start, and the drive learns by trading from its prior. A lost file
    cannot be told from a first start by the files alone: the boot line says so."""
    lp = _load(tmp_path)
    assert lp.lock_unreadable is None
    assert _gate_of(lp).confidence == PRIOR


def test_the_unreadable_flag_survived_a_restart(tmp_path):
    """The next boot reads a file that the previous run wrote. If the flag was kept only in memory, the first save
    after a bad boot would turn the closed lock into an open one at the next restart. (Both files damaged is the case
    where nothing in the NEW file can say that something was wrong: the flag has to travel by itself.)"""
    (tmp_path / "lessons.json").write_text("{not json")
    (tmp_path / "lessons.json.bak").write_text("[1, 2")
    lp = _load(tmp_path)
    cause = lp.lock_unreadable
    assert cause
    assert lp.save()
    saved = json.loads((tmp_path / "lessons.json").read_text())
    assert saved.get("lock_unreadable") == cause, "the cause was not written with the lessons"
    again = _load(tmp_path)
    assert again.lock_unreadable == cause, "the cause was lost in the save"
    assert _gate_of(again).confidence == 0.0


def test_a_garbage_record_was_flagged_again_by_the_next_boot(tmp_path):
    """A record that does not parse is still in the file the next boot reads, so the next boot finds it again."""
    _stored(tmp_path, perf="garbage")
    lp = _load(tmp_path)
    assert lp.lock_unreadable and lp.save()
    again = _load(tmp_path)
    assert again.lock_unreadable
    assert _gate_of(again).confidence == 0.0


def test_a_clean_loop_writes_no_unreadable_flag(tmp_path):
    lp = LearningLoop(path=tmp_path / "lessons.json")
    assert lp.save()
    assert "lock_unreadable" not in json.loads((tmp_path / "lessons.json").read_text())


def _lesson(i: int, *, win: bool) -> Reflection:
    return Reflection(
        decision_id=f"{PATH}|{i}", resolved_at=BASE + dt.timedelta(hours=3 * i), direction="up",
        event_class="STRUCTURAL", sources=("chart",), lesson="", venue="webull",
        outcome=Outcome(realised_pnl=5.0 if win else -5.0, friction=1.0, fees=0.1, holding_s=3600.0,
                        benchmark_move=0.01),
        carried_by=PATH)


def test_a_regrade_under_the_floor_did_not_reopen_a_closed_lock(tmp_path):
    """A re-grade measures the record again; it cannot recover what was judged before. Under the floor the lock stays
    closed (the history is unknown). At the floor the record is judged on its own and marked, and the mark governs."""
    _stored(tmp_path, perf="garbage")
    lp = _load(tmp_path)
    assert _gate_of(lp).confidence == 0.0
    lp.reflections.resolved = [_lesson(i, win=i < 4) for i in range(12)]
    cal = lp.recalibrate(NOW, band_floors={}, source_weights={}, class_direction={})
    assert cal.path_performance[PATH]["n"] == 12
    assert _gate_of(lp).confidence == 0.0, "a re-grade under the floor reopened a lock that could not read its history"
    lp.reflections.resolved = [_lesson(i, win=i < 10) for i in range(31)]
    cal = lp.recalibrate(NOW + dt.timedelta(minutes=5), band_floors={}, source_weights={}, class_direction={})
    assert cal.judged_at_floor[PATH]["n"] == 31
    held = _gate_of(lp)
    assert held.demoted and held.confidence == pytest.approx(0.186, abs=0.001), held
    lp.reflections.resolved = [_lesson(i, win=i < 30) for i in range(40)]
    cal = lp.recalibrate(NOW + dt.timedelta(minutes=10), band_floors={}, source_weights={}, class_direction={})
    assert _gate_of(lp).confidence >= PRIOR, "a record that earned its way back stayed closed"


# --------------------------------------------------------------------------------------------------------- the gate
def _drive(tmp_path, chain, perf, judged, loop, tag):
    from tbot.app import _opening_drive_intents
    from tbot.engine import CycleResult
    from tbot.ops.health import Level
    from tbot.web.api import DashboardState

    state = DashboardState()
    state.intraday = _series(DAY, open_px=400.0, last_px=402.40)
    state.calibration = Calibration(path_performance={} if perf is None else {STRATEGY: perf},
                                    judged_at_floor={} if judged is None else {STRATEGY: judged})
    state.learning_loop = loop
    result = CycleResult(at=_et(DAY, 9, 46), level=Level.L4_FULL, market_open=True)
    intents = _opening_drive_intents(
        chain, result, config=load_config({}), state=state,
        drive_log=OpeningDriveLog(path=tmp_path / f"drive-{tag}.json"),
        surface=_drive_surface(chain), asof=DAY, view=_DriveView())
    return intents, result


def test_the_drive_gate_never_read_the_unreadable_flag(tmp_path, drive_chain):  # noqa: F811
    """With no readable record and a loop that says why, the drive's gate refuses and names the cause. The control
    (no cause) proposes: the fixture would prove nothing otherwise."""
    control, _ = _drive(tmp_path, drive_chain, None, None, SimpleNamespace(lock_unreadable=None), "control")
    assert control, "the control proposed nothing; the fixture proves nothing"
    held, result = _drive(tmp_path, drive_chain, None, None, SimpleNamespace(lock_unreadable=CAUSE), "held")
    assert held == [], "the drive acted on its prior although the lock could not read its record"
    text = " ".join(result.errors)
    assert CAUSE in text and "fails closed" in text, text
    absent, _ = _drive(tmp_path, drive_chain, None, None, None, "no-loop")
    assert absent, "a state with no learning loop must behave as before"
    below, _ = _drive(tmp_path, drive_chain, {"n": 29, "wins": 9}, None, SimpleNamespace(lock_unreadable=CAUSE), "below")
    assert below == [], "an unknown history under the floor must be held"
    marked, _ = _drive(tmp_path, drive_chain, {"n": 29, "wins": 9}, {"n": 40, "wins": 33, "floor": 30},
                       SimpleNamespace(lock_unreadable=CAUSE), "marked")
    assert marked, "a readable mark that was admitted must not be turned into a refusal by the cause"


def _earned_call() -> ast.Call:
    tree = ast.parse(APP.read_text(encoding="utf-8"))
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_opening_drive_intents")
    return next(n for n in ast.walk(fn) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                and n.func.id == "earned_confidence")


def test_the_drive_gate_passed_no_unreadable_keyword():
    call = _earned_call()
    keywords = {k.arg: ast.unparse(k.value) for k in call.keywords}
    assert "judged_unreadable" in keywords, "earned_confidence is called without the unreadable-lock cause"
    assert "_drive_lock_unreadable" in keywords["judged_unreadable"] and "state" in keywords["judged_unreadable"]
    source = ast.get_source_segment(APP.read_text(encoding="utf-8"), call) or ""
    assert source.index("path_performance") < source.index("judged="), "the pinned reader looks after path_performance"
    assert len(source) < 500, f"the call is {len(source)} characters; test_the_drive_is_actually_wired_to_this reads 500"


# ------------------------------------------------------------------------------------- fix round 2 (verifier's note 1)
ABSENT = object()


def _file_with_lessons(tmp_path, *, n: int = 31, wins: int = 10, calibration=ABSENT, name="lessons.json") -> None:
    """A lessons file written by the real `save` with ``n`` drive lessons resolved, then its calibration section replaced
    by ``calibration`` (or removed, for ``ABSENT``)."""
    lp = LearningLoop(path=tmp_path / name)
    lp.reflections.resolved = [_lesson(i, win=i < wins) for i in range(n)]
    assert lp.save()
    payload = json.loads((tmp_path / name).read_text())
    if calibration is ABSENT:
        payload.pop("calibration", None)
    else:
        payload["calibration"] = calibration
    (tmp_path / name).write_text(json.dumps(payload))


@pytest.mark.parametrize("section", [[], "", 0, False], ids=["empty list", "empty string", "zero", "false"])
@pytest.mark.parametrize("lessons", [0, 31], ids=["no lessons", "drive lessons"])
def test_a_calibration_section_that_was_falsy_but_not_a_table_read_as_a_first_start(tmp_path, caplog, section, lessons):
    """Verifier note 1a: `_lock_state_problem` began `if not raw: return None`, so `[]`, `""`, `0` and `false` were not
    flagged although `"x"`, `7` and `true` were. None of them is a table."""
    _file_with_lessons(tmp_path, n=lessons, calibration=section)
    with caplog.at_level(logging.ERROR, logger="tbot"):
        lp = _load(tmp_path)
    assert lp.lock_unreadable and "not a table" in lp.lock_unreadable, lp.lock_unreadable
    assert _gate_of(lp).confidence == 0.0
    assert any(r.levelno >= logging.ERROR and lp.lock_unreadable in r.getMessage() for r in caplog.records), caplog.text


@pytest.mark.parametrize("section", [None, {}, ABSENT], ids=["null", "empty table", "absent"])
def test_a_calibration_section_that_was_missing_beside_drive_lessons_read_as_a_first_start(tmp_path, caplog, section):
    """Verifier note 1b: with 31 drive lessons in the file and no calibration the drive got 0.55, no flag and an INFO line.
    The loop holds the lessons, so it can tell this from a first start. Held at 0.0, ERROR naming the cause."""
    _file_with_lessons(tmp_path, n=31, calibration=section)
    with caplog.at_level(logging.ERROR, logger="tbot"):
        lp = _load(tmp_path)
    assert len(lp.reflections.resolved) == 31, "the premise: the lessons loaded"
    cause = lp.lock_unreadable
    assert cause and PATH in cause and "31" in cause, cause
    assert _gate_of(lp).confidence == 0.0
    assert any(r.levelno >= logging.ERROR and cause in r.getMessage() for r in caplog.records), caplog.text
    assert lp.save()
    assert _load(tmp_path).lock_unreadable == cause, "the cause was lost in the save"


@pytest.mark.parametrize("section", [None, {}, ABSENT], ids=["null", "empty table", "absent"])
def test_a_calibration_section_that_was_missing_with_no_lessons_stays_a_first_start(tmp_path, section):
    """The truly empty first start is the operator's question and stays as it is: no lessons, nothing to hold."""
    _file_with_lessons(tmp_path, n=0, calibration=section)
    lp = _load(tmp_path)
    assert lp.lock_unreadable is None
    assert _gate_of(lp).confidence == PRIOR


def test_lessons_beside_a_readable_calibration_flag_nothing(tmp_path):
    """The live shape: lessons and a recalibrated calibration. Nothing is unreadable and the mark governs."""
    lp = LearningLoop(path=tmp_path / "lessons.json")
    lp.reflections.resolved = [_lesson(i, win=i < 10) for i in range(31)]
    lp.recalibrate(NOW, band_floors={}, source_weights={}, class_direction={})
    assert lp.save()
    again = _load(tmp_path)
    assert again.lock_unreadable is None
    held = _gate_of(again)
    assert held.demoted and held.confidence == pytest.approx(0.186, abs=0.001), held


def test_the_loop_still_flagged_with_the_fail_closed_switch_off(tmp_path, monkeypatch):
    """Verifier mutant V10: the loop keeps the flag whatever the constant says; only the gate reads the constant."""
    monkeypatch.setattr(earned_module, "LOCK_FAILS_CLOSED", False)
    _stored(tmp_path, perf="garbage")
    lp = _load(tmp_path)
    assert lp.lock_unreadable, "the loop stopped flagging with the switch off"
    assert _gate_of(lp).confidence == PRIOR


@pytest.mark.parametrize("row", [{"n": 5, "wins": 9}, {"n": "x", "wins": 1}, {"n": -1, "wins": 0}, {"n": 31, "wins": -2}],
                         ids=["wins over n", "n not a number", "negative n", "negative wins"])
def test_a_stored_row_the_gate_cannot_read_was_not_flagged_by_the_loop(tmp_path, row):
    """Verifier mutant V06: no loop-level test of an inconsistent or unparseable stored row."""
    _stored(tmp_path, perf=row)
    lp = _load(tmp_path)
    assert lp.lock_unreadable, row
    assert _gate_of(lp).confidence == 0.0
