"""Grading every reading, so the bot stops learning at three facts a day.

The arithmetic this feature exists for: ~3 round trips a day against a floor of
30 independent observations before any path may adapt, while ~3,900 readings a
day are discarded. Nothing in this system has ever adapted, and that is why.

The two tests that matter are ``test_overlapping_readings_are_not_counted_as
_independent`` -- because 390 readings on a 5-minute horizon are nothing like
390 facts, and that exact error once turned about fifteen real observations into
a z of 5.36 -- and ``test_a_graded_reading_is_never_stored_beside_a_fill``,
because a reading that was right says nothing about the spread it would have
crossed.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.storage.db import connect, migrate
from tbot.storage.signal_reading import (
    due_readings,
    record_reading,
    resolve_reading,
    score_by_tag,
)

DAY = dt.date(2026, 9, 18)
T0 = dt.datetime(2026, 9, 18, 14, 0, tzinfo=dt.UTC)


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "t.sqlite3")
    migrate(c)
    yield c
    c.close()


def _rec(conn, *, at, tag="momentum", direction="up", spot=100.0, horizon=5.0,
         confidence=0.20, acted=False):
    return record_reading(conn, cycle_at=at, market_date=DAY, tag=tag,
                          direction=direction, confidence=confidence,
                          spot_at=spot, spot_source="test",
                          horizon_min=horizon, acted_on=acted)


# ------------------------------------------------------------- recording
def test_a_reading_below_the_acting_threshold_is_still_recorded():
    """Those are the bulk of them, and the whole point.

    A signal reading 0.20 against a 0.40 bar never trades, but it is still a
    claim about where the underlying goes, and it is free to write down.
    """
    import pathlib
    import tempfile

    from tbot.storage.db import connect as _c
    from tbot.storage.db import migrate as _m

    with tempfile.TemporaryDirectory() as d:
        c = _c(pathlib.Path(d) / "t.sqlite3")
        _m(c)
        assert _rec(c, at=T0, confidence=0.20, acted=False) is True
        row = c.execute("SELECT acted_on, confidence FROM signal_reading").fetchone()
        assert row["acted_on"] == 0
        assert row["confidence"] == pytest.approx(0.20)
        c.close()


def test_an_ungradeable_reading_is_refused_rather_than_stored_null(conn):
    """A row that can never be graded is worse than no row.

    Later it is indistinguishable from one that was graded and found wrong.
    """
    assert _rec(conn, at=T0, direction="unclear") is False
    assert _rec(conn, at=T0, spot=None) is False
    assert _rec(conn, at=T0, spot=0.0) is False
    n, = conn.execute("SELECT COUNT(*) FROM signal_reading").fetchone()
    assert n == 0


def test_recording_is_idempotent_on_cycle_tag_and_horizon(conn):
    """A retried cycle or a restart must not duplicate evidence."""
    _rec(conn, at=T0)
    _rec(conn, at=T0)
    n, = conn.execute("SELECT COUNT(*) FROM signal_reading").fetchone()
    assert n == 1


# --------------------------------------------------------------- grading
def test_a_reading_is_graded_against_where_the_underlying_went(conn):
    _rec(conn, at=T0, direction="up", spot=100.0)
    due = due_readings(conn, T0 + dt.timedelta(minutes=5))
    assert len(due) == 1
    assert resolve_reading(conn, due[0], spot_now=101.0, source="test") is True
    row = conn.execute("SELECT correct, realised_move FROM signal_reading").fetchone()
    assert row["correct"] == 1
    assert row["realised_move"] == pytest.approx(0.01)


def test_a_down_call_is_right_when_the_price_falls(conn):
    _rec(conn, at=T0, direction="down", spot=100.0)
    due = due_readings(conn, T0 + dt.timedelta(minutes=5))
    resolve_reading(conn, due[0], spot_now=99.0, source="test")
    assert conn.execute("SELECT correct FROM signal_reading").fetchone()[0] == 1


def test_an_unreadable_spot_leaves_the_reading_unresolved(conn):
    """A feed outage must never become evidence about a signal.

    Marking it wrong would let a dead source quietly build a case against a
    strategy that never got a chance to be right.
    """
    _rec(conn, at=T0)
    due = due_readings(conn, T0 + dt.timedelta(minutes=5))
    assert resolve_reading(conn, due[0], spot_now=None, source=None) is False
    row = conn.execute("SELECT resolved, correct FROM signal_reading").fetchone()
    assert row["resolved"] == 0 and row["correct"] is None


def test_a_reading_is_not_due_before_its_horizon(conn):
    _rec(conn, at=T0, horizon=5.0)
    assert due_readings(conn, T0 + dt.timedelta(minutes=4)) == []
    assert len(due_readings(conn, T0 + dt.timedelta(minutes=5))) == 1


# ----------------------------------------------------- the honest count
def test_overlapping_readings_are_not_counted_as_independent(conn):
    """390 readings on a 5-minute horizon are nothing like 390 facts.

    Consecutive cycles share four of their five minutes, so their outcomes are
    almost the same draw. Counting them as independent is the error that turned
    344 overlapping windows into an apparent z of 5.36 over about fifteen real
    observations -- the third false edge this project paid for.
    """
    for i in range(20):                       # one a minute, 5-minute horizon
        at = T0 + dt.timedelta(minutes=i)
        _rec(conn, at=at, spot=100.0)
        due = due_readings(conn, at + dt.timedelta(minutes=5))
        for row in due:
            resolve_reading(conn, row, spot_now=101.0, source="test")

    score = score_by_tag(conn)[0]
    assert score.n == 20, "every reading should be recorded"
    assert score.independent == 4, (
        f"20 readings a minute apart on a 5-minute horizon are 4 independent "
        f"observations, not {score.independent}")
    assert score.rate == 1.0


def test_a_tag_with_no_independent_reading_reports_no_rate(conn):
    _rec(conn, at=T0)
    due = due_readings(conn, T0 + dt.timedelta(minutes=5))
    resolve_reading(conn, due[0], spot_now=101.0, source="test")
    score = score_by_tag(conn)[0]
    assert score.independent == 1
    assert "independent" in score.describe()


def test_each_tag_is_scored_separately(conn):
    _rec(conn, at=T0, tag="momentum", direction="up")
    _rec(conn, at=T0, tag="momentum_inverted", direction="down")
    for row in due_readings(conn, T0 + dt.timedelta(minutes=5)):
        resolve_reading(conn, row, spot_now=101.0, source="test")
    scores = {s.tag: s for s in score_by_tag(conn)}
    assert scores["momentum"].independent_wins == 1
    assert scores["momentum_inverted"].independent_wins == 0


# ------------------------------------------------------------ provenance
def test_a_graded_reading_is_never_stored_beside_a_fill(conn):
    """Tiers are never blended, and this is the structural half of that rule.

    A reading that was right says nothing about the spread it would have
    crossed, the decay it would have carried, or whether the size was there.
    Keeping these in `fill` would put that mistake one careless JOIN away.
    """
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(signal_reading)")}
    fill_cols = {r["name"] for r in conn.execute("PRAGMA table_info(fill)")}
    assert "price" not in cols and "qty" not in cols, (
        "signal_reading carries trade fields; it is a prediction, not a fill")
    assert not (cols & fill_cols) - {"id"}, (
        "signal_reading shares columns with fill, inviting a blend")


# ---------------------------------------------------------------- wiring
def test_the_recorder_is_called_from_the_cycle_and_the_desk_feeds_it():
    """Built, tested and never called is not a feature.

    Four things must line up: the desk collects readings, the cycle passes the
    collector, the recorder runs after the tick, and `CycleResult` can carry
    them.
    """
    import pathlib

    import tbot.app as app_mod
    import tbot.compute.signal_desk as desk
    import tbot.engine as eng

    desk_src = pathlib.Path(desk.__file__).read_text()
    assert "readings_out.append(" in desk_src, (
        "the desk no longer collects the readings it produces")

    app_src = pathlib.Path(app_mod.__file__).read_text()
    assert "readings_out=result.signal_readings" in app_src, (
        "the cycle never hands the desk a collector")
    assert "self._record_signal_readings(result, snap)" in app_src, (
        "the recorder is never called from the cycle")

    assert "signal_readings" in eng.CycleResult.__dataclass_fields__


# ---------------------------------------------------------------------------
# Named after the mistake: the first live session graded 70 readings and every
# realised move was exactly 0.0.
# ---------------------------------------------------------------------------
def test_a_reading_is_not_due_when_its_clock_merely_looks_earlier(conn):
    """ET-stamped `resolve_after` against a UTC `now`, compared as TEXT.

    SQLite compares these columns as strings, and an ISO string does not sort by
    instant across offsets: `2026-09-18T09:40:56-04:00` sorts before
    `2026-09-18T13:36:00+00:00` because "09:40" < "13:36", although the first is
    13:40 UTC and therefore four minutes LATER. Every reading looked due the
    moment it was written, resolved inside its own cycle against its own spot,
    and recorded a move of exactly zero.

    The engine's clock is Eastern, so this fired on every single row.
    """
    et = dt.timezone(dt.timedelta(hours=-4))
    cycle = dt.datetime(2026, 9, 18, 9, 40, tzinfo=et)      # == 13:40 UTC
    assert _rec(conn, at=cycle, horizon=5.0) is True

    # 13:36 UTC is BEFORE the 13:40 UTC reading, let alone its 13:45 horizon.
    too_early = dt.datetime(2026, 9, 18, 13, 36, tzinfo=dt.UTC)
    assert due_readings(conn, too_early) == [], (
        "an Eastern-stamped reading was read as due against an earlier UTC "
        "clock, because the two were compared as text")

    assert due_readings(conn, dt.datetime(2026, 9, 18, 13, 44, tzinfo=dt.UTC)) == []
    assert len(due_readings(conn, dt.datetime(2026, 9, 18, 13, 45, tzinfo=dt.UTC))) == 1


def test_timestamps_are_stored_in_utc_whatever_zone_they_arrive_in(conn):
    """So the text comparison the table relies on sorts by instant."""
    et = dt.timezone(dt.timedelta(hours=-4))
    _rec(conn, at=dt.datetime(2026, 9, 18, 9, 40, tzinfo=et))
    row = conn.execute(
        "SELECT cycle_at, resolve_after FROM signal_reading").fetchone()
    assert row["cycle_at"].endswith("+00:00"), row["cycle_at"]
    assert row["resolve_after"].endswith("+00:00"), row["resolve_after"]
    assert "13:40" in row["cycle_at"] and "13:45" in row["resolve_after"]


def test_a_naive_timestamp_is_refused_rather_than_assumed_utc(conn):
    """Guessing a zone is how a session ends up an hour wrong."""
    assert _rec(conn, at=dt.datetime(2026, 9, 18, 9, 40)) is False


def test_an_unmoved_price_settles_nothing(conn):
    """Zero is neither right nor wrong, and calling it wrong breaks arithmetic.

    Scoring a flat move as incorrect marks a signal AND its mirror wrong at the
    same instant -- both cannot be. That impossibility is what made the timezone
    bug visible instead of merely plausible, so it is pinned here too.
    """
    _rec(conn, at=T0, direction="up", spot=100.0)
    _rec(conn, at=T0, tag="momentum_inverted", direction="down", spot=100.0)
    for row in due_readings(conn, T0 + dt.timedelta(minutes=5)):
        assert resolve_reading(conn, row, spot_now=100.0, source="test") is False
    n, = conn.execute(
        "SELECT COUNT(*) FROM signal_reading WHERE resolved = 1").fetchone()
    assert n == 0


def test_a_signal_and_its_mirror_can_never_both_be_wrong(conn):
    """The invariant that exposed the bug, asserted directly."""
    for spot_now in (101.0, 99.0):
        conn.execute("DELETE FROM signal_reading")
        _rec(conn, at=T0, tag="s", direction="up", spot=100.0)
        _rec(conn, at=T0, tag="s_inverted", direction="down", spot=100.0)
        for row in due_readings(conn, T0 + dt.timedelta(minutes=5)):
            resolve_reading(conn, row, spot_now=spot_now, source="test")
        got = dict(conn.execute(
            "SELECT tag, correct FROM signal_reading WHERE resolved = 1"))
        assert set(got.values()) == {0, 1}, (
            f"at spot {spot_now} a signal and its mirror scored {got}; exactly "
            f"one of them must be right")
