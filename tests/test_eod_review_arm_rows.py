"""L3-7 (21 Nov 2026): the review's arm-versus-control lines.

The 18 Nov pre-registration says every arm is judged by "the arm's net minus the control's net, per
session". Nothing computed that difference: the nightly report prints each rule's own nets and the loop
judges against matched random controls. Without a reader, the pre-registered bar is a promise nobody
checks ("a component built, tested and never called is not a feature"). These lines read the loop's own
database read-only and print the bar of the intelligent-sell brief (section 6.3): the running difference
is above zero, still above zero without the best day, days better are at least days worse, and at least 10
sessions where the two differ. **They judge nothing**: the label is INSUFFICIENT or UNDECIDED, never
SUPPORTED (no reviewed always-valid p-value exists; 18 Nov note, section 3).

Every test is named after a mistake the lines could make.
"""
from __future__ import annotations

import datetime as dt
import sqlite3
from pathlib import Path

from tbot.research import eod_review_arm_rows as arm_mod
from tbot.research.readiness import MIN_TRADING_DAYS
from tbot.shadow_learning.rules.research import loop_db

ARM, CONTROL = "long_term@stop25", "long_term@base"
FIRST = dt.date(2026, 11, 23)


def _day(i: int) -> str:
    return (FIRST + dt.timedelta(days=i)).isoformat()


def _add(conn, rule: str, i: int, net: float | None, *, judged: int = 1, exposure: int = 1, version: int = 1,
         tier: str = "webull_chain") -> None:
    conn.execute(
        "INSERT INTO session_result (rule_id, version, tier, session_date, judged, exposure, lots, net) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (rule, version, tier, _day(i), judged, exposure, exposure, net))


def _db(tmp_path: Path, arm: list[float | None], control: list[float | None], **kw) -> Path:
    conn = loop_db.open_db(tmp_path / "loop")
    try:
        for i, value in enumerate(arm):
            _add(conn, ARM, i, value, **kw)
        for i, value in enumerate(control):
            _add(conn, CONTROL, i, value, **kw)
    finally:
        conn.close()
    return loop_db.db_path(tmp_path / "loop")


def _text(path, pairs=((ARM, CONTROL),)) -> str:
    return "\n".join(arm_mod.arm_versus_control_lines(path, pairs))


def test_the_review_judged_an_arm_with_no_loop_database(tmp_path):
    text = _text(tmp_path / "nothing" / "rule_loop.sqlite3")
    assert "no loop database" in text and "no arm result" in text
    assert "+$" not in text


def test_the_loop_database_was_not_given(tmp_path):
    assert "no loop database" in "\n".join(arm_mod.arm_versus_control_lines(None, ((ARM, CONTROL),)))


def test_an_arm_with_no_session_in_the_database_was_called_zero(tmp_path):
    path = _db(tmp_path, [], [1.0, 2.0])
    text = _text(path)
    assert "no session of long_term@stop25" in text and "not registered, or not yet replayed" in text


def test_the_running_difference_was_not_the_arm_minus_the_control(tmp_path):
    path = _db(tmp_path, [10.0, -5.0, 20.0, 0.0], [4.0, 1.0, 5.0, 0.0])
    text = _text(path)
    assert "4 judged sessions compared" in text
    assert "running difference +$15" in text           # 6 + (-6) + 15 + 0
    assert "without the best day +$0" in text          # the 15 dropped
    assert "days better 2, worse 1, equal 1" in text
    assert "sessions where the two differ 3" in text


def test_the_best_day_was_not_dropped_from_the_second_line_of_the_bar(tmp_path):
    path = _db(tmp_path, [100.0, -3.0, -3.0, -3.0], [0.0, 0.0, 0.0, 0.0])
    text = _text(path)
    assert "running above 0: yes" in text
    assert "still above 0 without the best day: no" in text


def test_the_bar_was_met_on_fewer_than_ten_differing_sessions(tmp_path):
    arm = [5.0] * 12
    path = _db(tmp_path, arm, [0.0] * 12)
    text = _text(path)
    assert "at least 10 sessions where the two differ: yes" in text
    path = _db(tmp_path / "b", arm[:9], [0.0] * 9)
    assert "at least 10 sessions where the two differ: no" in _text(path)


def test_days_better_were_counted_against_days_worse_the_wrong_way(tmp_path):
    path = _db(tmp_path, [1.0, 1.0, -1.0, -1.0, -1.0], [0.0] * 5)
    assert "days better at least days worse: no" in _text(path)


def test_an_arm_was_supported(tmp_path):
    """Whatever the numbers, the label is INSUFFICIENT or UNDECIDED. SUPPORTED needs an always-valid
    p-value that no reviewed code holds."""
    path = _db(tmp_path, [50.0] * 40, [0.0] * 40)
    text = _text(path)
    assert "Label: UNDECIDED" in text and "SUPPORTED" in text.split("Label:")[1] and "never SUPPORTED" in text
    path = _db(tmp_path / "b", [50.0] * 5, [0.0] * 5)
    assert "Label: INSUFFICIENT" in _text(path)


def test_the_session_floor_was_not_the_notes(tmp_path):
    assert arm_mod.FLOOR_SESSIONS == MIN_TRADING_DAYS == 15


def test_a_session_the_control_was_not_judged_in_was_compared(tmp_path):
    conn = loop_db.open_db(tmp_path / "loop")
    try:
        _add(conn, ARM, 0, 10.0)
        _add(conn, CONTROL, 0, 1.0, judged=0)
        _add(conn, ARM, 1, 10.0)
        _add(conn, CONTROL, 1, 4.0)
    finally:
        conn.close()
    text = _text(loop_db.db_path(tmp_path / "loop"))
    assert "1 judged session compared" in text and "running difference +$6" in text
    assert "1 session not compared (one of the two not judged" in text


def test_an_unknown_net_was_read_as_zero(tmp_path):
    """A judged session with a lot and no stored net is unknown, not zero. One with no lot at all is the note's
    zero (a rule that held no lot has net 0)."""
    conn = loop_db.open_db(tmp_path / "loop")
    try:
        _add(conn, ARM, 0, None, exposure=1)          # a lot, no net: unknown
        _add(conn, CONTROL, 0, 3.0)
        _add(conn, ARM, 1, None, exposure=0)          # no lot: zero
        _add(conn, CONTROL, 1, 3.0)
    finally:
        conn.close()
    text = _text(loop_db.db_path(tmp_path / "loop"))
    assert "1 judged session compared" in text and "running difference -$3" in text
    assert "1 session with a net not stored (unknown, not zero)" in text


def test_an_older_version_of_an_arm_was_read_as_the_arm(tmp_path):
    conn = loop_db.open_db(tmp_path / "loop")
    try:
        _add(conn, ARM, 0, 1000.0, version=1)
        _add(conn, ARM, 0, 7.0, version=2)
        _add(conn, CONTROL, 0, 2.0, version=1)
    finally:
        conn.close()
    assert "running difference +$5" in _text(loop_db.db_path(tmp_path / "loop"))


def test_two_tiers_were_blended_in_one_difference(tmp_path):
    conn = loop_db.open_db(tmp_path / "loop")
    try:
        _add(conn, ARM, 0, 10.0, tier="webull_chain")
        _add(conn, CONTROL, 0, 1.0, tier="bought_cache")
    finally:
        conn.close()
    text = _text(loop_db.db_path(tmp_path / "loop"))
    assert "0 judged sessions compared" in text


def test_the_review_opened_the_loop_database_for_write(tmp_path):
    path = _db(tmp_path, [1.0], [0.0])
    before = path.read_bytes()
    _text(path)
    assert path.read_bytes() == before
    import inspect
    source = inspect.getsource(arm_mod)
    assert "mode=ro" in source and "query_only" in source
    for word in ("INSERT", "UPDATE ", "DELETE", "CREATE", "DROP"):
        assert word not in source, word


def test_a_corrupt_loop_database_raised_in_the_review(tmp_path):
    bad = tmp_path / "rule_loop.sqlite3"
    bad.write_bytes(b"this is not a database")
    text = _text(bad)
    assert "could not be read" in text


def test_an_arm_pair_the_note_names_was_dropped():
    assert arm_mod.ARM_PAIRS == (("long_term@stop25", "long_term@base"),
                                 ("long_term@dte21", "long_term@base"),
                                 ("long_term@floor_ride", "long_term@base"))


def test_a_database_with_no_session_table_said_zero(tmp_path):
    path = tmp_path / "rule_loop.sqlite3"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE other (a INTEGER)")
    conn.commit()
    conn.close()
    assert "could not be read" in _text(path)
