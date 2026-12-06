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
from tbot.research.readiness import MIN_SAMPLE, MIN_TRADING_DAYS
from tbot.shadow_learning.rules.research import loop_db

ARM, CONTROL = "long_term@stop25", "long_term@base"
FIRST = dt.date(2026, 11, 23)


def _day(i: int) -> str:
    return (FIRST + dt.timedelta(days=i)).isoformat()


def _add(conn, rule: str, i: int, net: float | None, *, judged: int = 1, exposure: int = 1, version: int = 1,
         tier: str = "webull_chain", lots: int | None = None) -> None:
    conn.execute(
        "INSERT INTO session_result (rule_id, version, tier, session_date, judged, exposure, lots, net) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (rule, version, tier, _day(i), judged, exposure, exposure if lots is None else lots, net))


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
    assert arm_mod.FLOOR_TRIPS == MIN_SAMPLE == 30


def test_fifteen_trips_were_called_undecided_below_the_trip_floor(tmp_path):
    """S1 of the 22 Nov review. The 18 Nov note's floors are 30 independent trips AND 15 judged sessions with
    exposure, and below them "the only word is INSUFFICIENT" (CLAUDE.md section 5: under thirty observations a
    statistic is insufficient, never a finding). 15 sessions with one lot each are 15 trips: the label said
    UNDECIDED and "floors met"."""
    path = _db(tmp_path, [10.0] * 15, [0.0] * 15)
    text = _text(path)
    assert "Label: INSUFFICIENT" in text and "Label: UNDECIDED" not in text, text
    assert "under 30 trips" in text and "15 lots" in text, text


def test_many_lots_in_few_sessions_were_called_undecided(tmp_path):
    """The other floor: 10 sessions of 5 lots are 50 lots and 10 sessions. Both floors are needed."""
    path = _db(tmp_path, [10.0] * 10, [0.0] * 10, lots=5)
    text = _text(path)
    assert "Label: INSUFFICIENT" in text and "under 15 judged sessions with a lot" in text, text
    assert "Label: UNDECIDED" not in text


def test_both_floors_met_said_undecided_and_not_independent(tmp_path):
    """15 sessions of 2 lots: both floors hold by count. The label may be UNDECIDED, and it says what it did not
    check: the loop database cannot tell independent trips from overlapping lots, so the count is an upper
    bound on independent trips (a lot is not a window)."""
    path = _db(tmp_path, [10.0] * 15, [0.0] * 15, lots=2)
    text = _text(path)
    assert "Label: UNDECIDED" in text and "Label: INSUFFICIENT" not in text, text
    assert "independent trips are not counted here" in text, text
    assert "never SUPPORTED" in text


def test_the_trip_count_was_the_controls_and_not_the_arms(tmp_path):
    """The floor is on the ARM's trips: a control with many lots does not lift an arm with few."""
    conn = loop_db.open_db(tmp_path / "loop")
    try:
        for i in range(15):
            _add(conn, ARM, i, 10.0, lots=1)
            _add(conn, CONTROL, i, 0.0, lots=9)
    finally:
        conn.close()
    text = _text(loop_db.db_path(tmp_path / "loop"))
    assert "Label: INSUFFICIENT" in text and "under 30 trips" in text, text


def test_two_tiers_were_added_into_one_total(tmp_path):
    """S2 of the 22 Nov review. The lines paired within a tier but put every tier's differences into ONE total,
    one count and one label: +$100 in one tier and -$40 in another read as "+$60". Tiers are never blended
    (CLAUDE.md section 5): one block per tier, each with its own totals and its own label."""
    conn = loop_db.open_db(tmp_path / "loop")
    try:
        _add(conn, ARM, 0, 100.0, tier="webull_chain")
        _add(conn, CONTROL, 0, 0.0, tier="webull_chain")
        _add(conn, ARM, 0, -40.0, tier="bought_cache")
        _add(conn, CONTROL, 0, 0.0, tier="bought_cache")
    finally:
        conn.close()
    text = _text(loop_db.db_path(tmp_path / "loop"))
    assert "[webull_chain]" in text and "[bought_cache]" in text, text
    assert "running difference +$100" in text and "running difference -$40" in text, text
    assert "+$60" not in text and "2 judged sessions compared" not in text, text
    assert text.count("Label:") == 2, text


def test_the_floors_of_one_tier_were_filled_by_another(tmp_path):
    """Each tier's own floors: 10 sessions in one tier and 10 in another are not 20 sessions of either."""
    conn = loop_db.open_db(tmp_path / "loop")
    try:
        for i in range(10):
            for tier in ("webull_chain", "bought_cache"):
                _add(conn, ARM, i, 5.0, tier=tier, lots=3)
                _add(conn, CONTROL, i, 0.0, tier=tier, lots=3)
    finally:
        conn.close()
    text = _text(loop_db.db_path(tmp_path / "loop"))
    assert text.count("Label: INSUFFICIENT") == 2 and "Label: UNDECIDED" not in text, text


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


def test_an_older_versions_extra_session_was_read_as_the_arm(tmp_path):
    """M18 of the 22 Nov review: with every version pooled, the newer row wins a shared day by being read last,
    so the old test passed. A day only the OLD version has must not count: version 1 has days 0 to 4, version 2
    (the newest) days 0 to 2."""
    conn = loop_db.open_db(tmp_path / "loop")
    try:
        for i in range(5):
            _add(conn, ARM, i, 1000.0, version=1)
            _add(conn, CONTROL, i, 0.0, version=1)
        for i in range(3):
            _add(conn, ARM, i, 7.0, version=2)
    finally:
        conn.close()
    text = _text(loop_db.db_path(tmp_path / "loop"))
    assert "3 judged sessions compared" in text and "running difference +$21" in text, text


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


def test_a_read_write_open_of_the_loop_database_passed_for_read_only(tmp_path, monkeypatch):
    """M17 of the 22 Nov review: the test above proved read-only by finding the text ``mode=ro`` in the source,
    which a comment satisfies and a byte compare cannot contradict (an rwc open that writes nothing). Here the
    connection the module opens is probed just before the module closes it: a write must raise with
    ``query_only`` as the module left it, and STILL raise with ``query_only`` turned off, which only the
    read-only open of the file (``mode=ro``) guarantees."""
    path = _db(tmp_path, [1.0], [0.0])
    seen: list[str] = []
    real_connect = sqlite3.connect

    class Probe:
        def __init__(self, real):
            self.real = real

        def execute(self, *args, **kw):
            return self.real.execute(*args, **kw)

        def close(self):
            for label, pragma in (("query_only on", None), ("query_only off", "PRAGMA query_only=OFF")):
                if pragma:
                    self.real.execute(pragma)
                try:
                    self.real.execute("CREATE TABLE _probe_write (x INTEGER)")
                    seen.append(f"WROTE with {label}")
                except sqlite3.OperationalError:
                    seen.append(f"refused with {label}")
            self.real.close()

    monkeypatch.setattr(arm_mod.sqlite3, "connect", lambda *a, **k: Probe(real_connect(*a, **k)))
    _text(path)
    assert seen == ["refused with query_only on", "refused with query_only off"], seen


def test_a_corrupt_loop_database_raised_in_the_review(tmp_path):
    bad = tmp_path / "rule_loop.sqlite3"
    bad.write_bytes(b"this is not a database")
    text = _text(bad)
    assert "could not be read" in text


def test_an_arm_pair_the_note_names_was_dropped():
    assert arm_mod.ARM_PAIRS == (("long_term@stop20", "long_term@base"),
                                 ("long_term@one_lot", "long_term@base"),
                                 ("long_term@floor_ride", "long_term@base"),
                                 ("long_term@dte21", "long_term@base"))


def test_the_review_listed_an_arm_the_note_did_not_register():
    """The review's pairs are the four arms of the 24 Nov pre-registration, in its order (``@stop25`` was never registered)."""
    import json
    import re
    from pathlib import Path

    note = (Path(__file__).resolve().parent.parent / "docs" / "research" /
            "long-term-arms-preregistration-2026-11-24.md").read_text(encoding="utf-8")
    block = json.loads(re.search(r"```json\n(.*?)\n```", note, re.S).group(1))
    assert [arm for arm, _control in arm_mod.ARM_PAIRS] == block["arms"]
    assert {control for _arm, control in arm_mod.ARM_PAIRS} == {block["control"]}


def test_a_database_with_no_session_table_said_zero(tmp_path):
    path = tmp_path / "rule_loop.sqlite3"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE other (a INTEGER)")
    conn.commit()
    conn.close()
    assert "could not be read" in _text(path)
