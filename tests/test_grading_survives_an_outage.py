"""A reading that was pending while the bot was down must never be graded.

The operator's own scenario: *"if it stops at 2:49 PM and I restarted next day
at 2:40 PM then from this time to that time the data gets missed"*.

`due_readings` selected every row with `resolve_after <= now` and no floor, and
`resolve_reading` settled it against THIS cycle's spot. So the first cycle after
an outage graded every pending five-minute directional claim against a price
nearly twenty-four hours later and wrote the overnight move into
`signal_reading.correct` — the record every learned rate is computed from.

Worse, the failure was silent in both directions: `resolve_reading` returns
False when the move is exactly 0.0, so a reading the outage stranded could also
sit pending and be re-selected on every cycle forever.

The correct pattern already existed in `learning/shadow.py`, which resolves
within a tolerance and marks anything else UNKNOWN — "scored (so it stops being
re-checked every cycle)" and never counted.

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


def _record(conn, at, *, tag="macd_cross", direction="up", spot=400.0):
    record_reading(conn, cycle_at=at, market_date=MD, tag=tag,
                   direction=direction, confidence=0.3, spot_at=spot,
                   spot_source="test", horizon_min=HORIZON, acted_on=False)


def test_a_reading_pending_through_an_outage_is_not_graded_against_the_restart(
        tmp_path):
    """The defect, at the size the operator described: down overnight."""
    conn = _db(tmp_path)
    made = dt.datetime(2026, 9, 18, 18, 49, tzinfo=dt.UTC)   # 14:49 ET
    _record(conn, made)

    back = made + dt.timedelta(hours=23, minutes=51)          # next day 14:40
    assert due_readings(conn, back) == [], (
        "a five-minute claim is being settled by a twenty-four-hour move")


def test_the_stranded_reading_is_closed_out_rather_than_left_pending_forever(
        tmp_path):
    """`resolve_reading` returns False on an exactly-zero move, so without an
    explicit close-out a stranded row is re-selected every cycle for ever."""
    conn = _db(tmp_path)
    made = dt.datetime(2026, 9, 18, 18, 49, tzinfo=dt.UTC)
    _record(conn, made)
    back = made + dt.timedelta(hours=23, minutes=51)

    assert expire_stale_readings(conn, back) == 1
    row = conn.execute("SELECT resolved, correct, resolve_source"
                       " FROM signal_reading").fetchone()
    assert row["resolved"] == 1, "it will be re-checked on every future cycle"
    assert row["correct"] is None, "an outage was recorded as a verdict"
    assert row["resolve_source"] == "stale"
    # And it is not re-expired on the next pass.
    assert expire_stale_readings(conn, back + dt.timedelta(minutes=1)) == 0


def test_an_outage_is_never_counted_as_a_losing_signal(tmp_path):
    """`score_by_tag` reads `int(r["correct"] or 0)`, so a NULL verdict would
    have arrived as a LOSS — the same poisoning by the other door."""
    conn = _db(tmp_path)
    made = dt.datetime(2026, 9, 18, 18, 49, tzinfo=dt.UTC)
    for i in range(3):
        _record(conn, made + dt.timedelta(minutes=i))
    back = made + dt.timedelta(hours=23, minutes=51)
    assert expire_stale_readings(conn, back) == 3

    scores = score_by_tag(conn)
    assert scores == [] or all(s.n == 0 for s in scores), (
        "readings an outage swallowed are being counted in the graded record")


def test_ordinary_grading_one_cycle_late_is_completely_unaffected(tmp_path):
    """The bound must not discard the normal case: the cycle is 60s and every
    reading in the live store resolved within about a minute of falling due."""
    conn = _db(tmp_path)
    made = dt.datetime(2026, 9, 18, 18, 49, tzinfo=dt.UTC)
    _record(conn, made, spot=400.0)

    # Due at +5 min; graded at +6, one ordinary cycle late.
    at = made + dt.timedelta(minutes=6)
    assert expire_stale_readings(conn, at) == 0, "a normal reading was expired"
    (row,) = due_readings(conn, at)
    assert resolve_reading(conn, row, spot_now=404.0, source="test")

    (score,) = score_by_tag(conn)
    assert score.n == 1 and score.wins == 1


def test_a_reading_exactly_one_horizon_late_is_still_graded(tmp_path):
    """The boundary, pinned: tolerance is one horizon, so a five-minute claim
    may be settled by at most a ten-minute move."""
    conn = _db(tmp_path)
    made = dt.datetime(2026, 9, 18, 18, 49, tzinfo=dt.UTC)
    _record(conn, made)

    inside = made + dt.timedelta(minutes=HORIZON * 2 - 0.5)
    assert due_readings(conn, inside), "the boundary excludes a valid reading"

    outside = made + dt.timedelta(minutes=HORIZON * 2 + 1)
    assert due_readings(conn, outside) == [], "the boundary is not enforced"


def test_the_log_stamp_carries_the_date_so_an_outage_can_be_measured(tmp_path):
    """The log is the only durable multi-outage record on this host: launchd
    appends it across every restart and never truncates it, and the live copy
    already holds 127 "resuming after a previous run" markers.

    Every one was useless as history because the stamp was time-of-day only --
    the head of the file read 13:57:58, the tail 17:59:32, and nothing said
    which day either belonged to. Without the date there is no way to answer
    "it stopped at 2:49 PM and came back the next day at 2:40 PM", which is the
    whole question.
    """
    import ast
    import pathlib

    src = pathlib.Path("src/tbot/app.py").read_text()
    tree = ast.parse(src)
    fmts = [
        kw.value.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        for kw in node.keywords
        if kw.arg == "datefmt" and isinstance(kw.value, ast.Constant)
    ]
    assert fmts, "no datefmt is configured at all"
    assert all("%Y" in f and "%d" in f for f in fmts), (
        f"a log stamp carries no date: {fmts} -- an outage spanning midnight "
        "cannot be measured from it")
