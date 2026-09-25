"""A reading recorded on one chain-router source is graded against another.

`record_reading` stores `spot_source` beside `spot_at` (schema.sql has always
carried the column), but `due_readings` never selected it back onto
`ReadingRow`, so `resolve_reading` had nothing to compare the grading cycle's
`source` against. The chain router re-picks its winning source every cycle
(`app.py`'s `_record_signal_readings`/grading pass), so a reading recorded on
`cboe_delayed` five minutes ago -- a book delayed roughly 900s by licence --
could be graded against `nasdaq_chain`'s book now, or the reverse.

Two sources' books are not the same snapshot: CLAUDE.md is explicit that the
bot must "never mix sources inside one snapshot", because two providers have
disagreed on the same day's volume by a factor of three. The realised move
written into `signal_reading.correct` -- the exact record every learned win
rate is computed from -- would be partly a source-to-source gap rather than
the market's actual move, contaminating the one honest measurement this table
exists to keep clean (see the module docstring: "a testable claim standing on
its own").

Every test is named after the specific way that goes wrong.
"""
import datetime as dt
import sqlite3

from tbot.storage.db import connect, migrate
from tbot.storage.signal_reading import (
    due_readings,
    expire_stale_readings,
    record_reading,
    resolve_reading,
    score_by_tag,
)

MD = dt.date(2026, 9, 18)
HORIZON = 5.0


def _db(tmp_path) -> sqlite3.Connection:
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    return conn


def _record(conn, at, *, tag="macd_cross", direction="up", spot=400.0,
            source="cboe_delayed"):
    record_reading(conn, cycle_at=at, market_date=MD, tag=tag,
                   direction=direction, confidence=0.3, spot_at=spot,
                   spot_source=source, horizon_min=HORIZON, acted_on=False)


def test_due_readings_carries_the_source_the_claim_was_recorded_on(tmp_path):
    """The field `resolve_reading` needs must actually reach it."""
    conn = _db(tmp_path)
    made = dt.datetime(2026, 9, 18, 18, 49, tzinfo=dt.UTC)
    _record(conn, made, source="cboe_delayed")

    (row,) = due_readings(conn, made + dt.timedelta(minutes=6))
    assert row.spot_source == "cboe_delayed", (
        "due_readings dropped spot_source, so resolve_reading cannot tell "
        "this cycle's source from the one the claim was made on")


def test_a_reading_recorded_on_one_source_is_not_graded_against_another(
        tmp_path):
    """The defect itself: the chain router's winner changed between the
    recording cycle and the grading cycle."""
    conn = _db(tmp_path)
    made = dt.datetime(2026, 9, 18, 18, 49, tzinfo=dt.UTC)
    _record(conn, made, source="cboe_delayed")

    (row,) = due_readings(conn, made + dt.timedelta(minutes=6))
    assert resolve_reading(
        conn, row, spot_now=404.0, source="nasdaq_chain") is False, (
        "a reading recorded on cboe_delayed was graded against nasdaq_chain")

    stored = conn.execute(
        "SELECT resolved, correct FROM signal_reading").fetchone()
    assert stored["resolved"] == 0, (
        "a cross-source comparison was recorded as a graded verdict")
    assert stored["correct"] is None


def test_the_same_source_still_grades_normally(tmp_path):
    """Requirement zero: the guard must not refuse a legitimate same-source
    grade, which is the overwhelmingly common case."""
    conn = _db(tmp_path)
    made = dt.datetime(2026, 9, 18, 18, 49, tzinfo=dt.UTC)
    _record(conn, made, source="cboe_delayed")

    (row,) = due_readings(conn, made + dt.timedelta(minutes=6))
    assert resolve_reading(
        conn, row, spot_now=404.0, source="cboe_delayed") is True

    (score,) = score_by_tag(conn)
    assert score.n == 1 and score.wins == 1


def test_an_unknown_source_on_either_side_still_grades_as_before(tmp_path):
    """No regression for a row with no recorded source -- there is nothing to
    compare, so it must grade exactly as it did before this field existed."""
    conn = _db(tmp_path)
    made = dt.datetime(2026, 9, 18, 18, 49, tzinfo=dt.UTC)
    _record(conn, made, source=None)

    (row,) = due_readings(conn, made + dt.timedelta(minutes=6))
    assert row.spot_source is None
    assert resolve_reading(
        conn, row, spot_now=404.0, source="nasdaq_chain") is True, (
        "an unknown source on the recorded side blocked an otherwise "
        "gradeable reading")


def test_a_stranded_cross_source_reading_eventually_expires_unscored(
        tmp_path):
    """A reading the cross-source guard actually strands -- the chain router
    never comes back to `cboe_delayed` before this claim ages out -- must not
    sit pending forever. It closes out unscored, exactly like an
    outage-stranded one, never as a loss.

    This has to go through the guard to prove the guard's own failure mode:
    record on one source, have the router hand back a DIFFERENT source at
    the grading cycle (so `resolve_reading` refuses and leaves the row
    pending -- that refusal is the stranding), then let it age past the
    tolerance window so `expire_stale_readings` is what finally closes it.
    Without the guard this reading would have graded normally at the first
    cycle -- `resolve_reading` would return True and leave nothing for
    `expire_stale_readings` to find -- so this only passes because the guard
    stranded it first."""
    conn = _db(tmp_path)
    made = dt.datetime(2026, 9, 18, 18, 49, tzinfo=dt.UTC)
    _record(conn, made, source="cboe_delayed")

    # The chain router's winner at the first grading cycle is NOT the source
    # this claim was recorded on -- the guard must refuse and leave it
    # pending. If it did not, the row would already be resolved by the time
    # `expire_stale_readings` runs below, and this test would fail on the
    # `== 1` assertion -- which is the point.
    due_at = made + dt.timedelta(minutes=6)
    (row,) = due_readings(conn, due_at)
    assert resolve_reading(
        conn, row, spot_now=404.0, source="nasdaq_chain") is False, (
        "setup failure: the guard did not strand this reading, so the rest "
        "of this test would not be exercising expiry of a stranded row")
    stranded = conn.execute(
        "SELECT resolved FROM signal_reading").fetchone()
    assert stranded["resolved"] == 0, (
        "a cross-source comparison was recorded as a graded verdict instead "
        "of leaving the reading pending")

    # Still no source match by the time the claim ages past the tolerance
    # window -- due_readings no longer offers it, and it is expire_stale_
    # readings, not resolve_reading, that has to close it out.
    late = made + dt.timedelta(minutes=HORIZON * 2 + 1)
    assert due_readings(conn, late) == [], (
        "a reading past its grading tolerance was still offered as due")
    assert expire_stale_readings(conn, late) == 1
    closed = conn.execute("SELECT resolved, correct, resolve_source"
                          " FROM signal_reading").fetchone()
    assert closed["resolved"] == 1
    assert closed["correct"] is None
    assert closed["resolve_source"] == "stale"

    scores = score_by_tag(conn)
    assert scores == [] or all(s.n == 0 for s in scores), (
        "a reading stranded on the wrong source was counted in the graded "
        "record")
