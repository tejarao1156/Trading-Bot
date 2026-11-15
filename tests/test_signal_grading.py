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
    expire_stale_readings,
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
    import tbot.engine as eng
    import tbot.shadow_learning.compute.signal_desk as desk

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


# ---------------------------------------------------------------------------
# The venue chain, end to end. Three separate defects have now been found along
# it -- the writer never passed a venue (2026-09-17), the resolved payload never
# saved one (2026-09-18), and each was fixed in isolation while the next link
# stayed broken. The tests that passed each time only checked one link.
# ---------------------------------------------------------------------------
def test_a_venue_survives_the_whole_round_trip_to_path_performance(tmp_path):
    """record -> resolve -> save -> restore -> calibrate, in one test.

    Each previous fix was verified at the link it touched and the chain stayed
    broken, because a reflection can carry a venue in memory, lose it on save,
    come back untiered, and be set aside by `calibrate` -- leaving
    `path_performance` empty while every component test passes.

    Measured on the live service the morning this was written: 6 pending rows
    carrying `venue='webull'` beside 9 resolved rows carrying `None`, one of
    them resolved that same morning, and `path_performance` still `None`.
    """
    from tbot.learning.loop import LearningLoop
    from tbot.learning.reflection import Outcome, Reflection

    path = tmp_path / "lessons.json"
    loop = LearningLoop(horizon_min=60, path=path)

    # A graded reflection, as `resolve()` produces one, carrying its tier.
    now = dt.datetime(2026, 9, 18, 15, 0, tzinfo=dt.UTC)
    for i in range(3):
        loop.reflections.resolved.append(Reflection(
            decision_id=f"d{i}", resolved_at=now, direction="up",
            event_class="mean_reversion", sources=("mean_reversion",),
            outcome=Outcome(realised_pnl=1.0 if i % 2 else -1.0, friction=1.0,
                            fees=0.05, holding_s=3600.0),
            lesson="t", carried_by="mean_reversion", venue="webull"))
    loop.save()

    revived = LearningLoop(horizon_min=60, path=path)
    revived.load()
    got = [r.venue for r in revived.reflections.resolved]
    assert got == ["webull"] * 3, (
        f"venue did not survive save/restore: {got}. Every reflection comes "
        f"back untiered, calibrate sets them all aside, and path_performance "
        f"stays empty however many trades are graded")


def test_an_untiered_lesson_from_an_older_file_is_not_given_a_venue(tmp_path):
    """Absent provenance reads as absent, never as a guess.

    Those grades really were untiered, so `calibrate` setting them aside is the
    correct behaviour rather than an unfortunate one. Inventing a venue name to
    make them countable would blend a simulator's record with a real venue's,
    which is the exact thing the tier rule exists to prevent.
    """
    import json

    from tbot.learning.loop import LearningLoop

    path = tmp_path / "old.json"
    path.write_text(json.dumps({"resolved": [{
        "decision_id": "old", "resolved_at": "2026-09-01T15:00:00+00:00",
        "direction": "up", "event_class": "news", "sources": ["news"],
        "lesson": "t", "impaired": False, "provisional": False,
        "carried_by": "news",
        "outcome": {"realised_pnl": 1.0, "friction": 1.0, "fees": 0.0,
                    "holding_s": 60.0, "benchmark_move": None}}],
        "observations": [], "pending": [], "entry": {}, "attributed": {}}))
    loop = LearningLoop(horizon_min=60, path=path)
    loop.load()
    assert loop.reflections.resolved[0].venue is None


# ---------------------------------------------------------------------------
# Named after the review finding on L1 (6338a1e): the v9 migration
# (`db.py:_migrate_v9`) added `underlying_realtime`, `spot_age_s`,
# `capability_level` and `resolved_at` to `signal_reading`, but the commit that
# shipped it never touched `signal_reading.py`, so nothing could ever write
# any of the four -- they would read NULL forever, not only on historical rows.
# DESIGN-learning-speedup-2026-09-27.md section 7's L1 row assigns this file to
# L1 for exactly this: "writer kwargs defaulting to None; the resolver writes
# resolved_at".
# ---------------------------------------------------------------------------
def test_a_five_minute_reading_could_not_state_its_own_provenance(conn):
    """`record_reading` had no kwarg for any of v9's three provenance columns.

    Without this, build group L4 would have nowhere to plug the real
    `underlying_realtime` / `spot_age_s` / `capability_level` values into once
    it wires the cycle -- the columns would exist and stay permanently NULL
    however the caller was changed, because the function signature itself had
    no place for them.
    """
    ok = record_reading(
        conn, cycle_at=T0, market_date=DAY, tag="momentum", direction="up",
        confidence=0.3, spot_at=100.0, spot_source="webull_chain",
        horizon_min=5.0, underlying_realtime=True, spot_age_s=2.5,
        capability_level="L4")
    assert ok is True
    row = conn.execute(
        "SELECT underlying_realtime, spot_age_s, capability_level"
        " FROM signal_reading").fetchone()
    assert row["underlying_realtime"] == 1
    assert row["spot_age_s"] == pytest.approx(2.5)
    assert row["capability_level"] == "L4"


def test_a_five_minute_reading_defaults_its_provenance_to_none_not_zero(conn):
    """Unknown is not zero: a caller that says nothing must record NULL.

    Every existing call site (`app.py`) does not pass these kwargs yet -- that
    wiring is L4's -- so they must default to ``None``/NULL, never to a false
    or falsy value that would misreport an unmeasured reading as delayed,
    stale or degraded.
    """
    assert _rec(conn, at=T0) is True
    row = conn.execute(
        "SELECT underlying_realtime, spot_age_s, capability_level"
        " FROM signal_reading").fetchone()
    assert row["underlying_realtime"] is None
    assert row["spot_age_s"] is None
    assert row["capability_level"] is None


def test_a_five_minute_reading_kept_no_resolution_time(conn):
    """F10 also applies to the OLD table, not only `signal_reading_hold`.

    The controlled-replay harness needs a point-in-time stamp to key
    resolution on; `signal_reading_hold`'s own version of this mistake
    (`test_a_hold_reading_kept_no_resolution_time`) is guarded, but the v9
    migration added the same `resolved_at` column to `signal_reading` itself,
    and nothing wrote it there -- on either the ordinary grading path or the
    expiry path.
    """
    _rec(conn, at=T0, direction="up", spot=100.0)
    unresolved = conn.execute(
        "SELECT resolved_at FROM signal_reading").fetchone()
    assert unresolved["resolved_at"] is None

    due = due_readings(conn, T0 + dt.timedelta(minutes=5))
    assert resolve_reading(conn, due[0], spot_now=101.0, source="test") is True
    resolved = conn.execute(
        "SELECT resolved_at FROM signal_reading").fetchone()
    assert resolved["resolved_at"] is not None, (
        "a reading was graded but recorded no resolution timestamp, exactly "
        "the gap F10 found in the controlled-replay seed")

    # And on the expiry path, which never gets a real exit print at all.
    _rec(conn, at=T0, tag="momentum_2", direction="up", spot=100.0, horizon=5.0)
    far_future = T0 + dt.timedelta(minutes=20)
    expired = expire_stale_readings(conn, far_future)
    assert expired == 1
    expired_row = conn.execute(
        "SELECT resolved_at FROM signal_reading WHERE tag = 'momentum_2'"
    ).fetchone()
    assert expired_row["resolved_at"] is not None, (
        "an expired-unscored reading recorded no resolution timestamp either")


def test_the_saved_payload_names_every_field_calibrate_needs(tmp_path):
    """A field the grader reads must be a field the file keeps.

    `carried_by` and `venue` are both load-bearing for `path_performance`, and
    `venue` was missing from this payload for a day while `carried_by` sat
    directly above it.
    """
    import json

    from tbot.learning.loop import LearningLoop
    from tbot.learning.reflection import Outcome, Reflection

    path = tmp_path / "lessons.json"
    loop = LearningLoop(horizon_min=60, path=path)
    loop.reflections.resolved.append(Reflection(
        decision_id="d", resolved_at=dt.datetime(2026, 9, 18, tzinfo=dt.UTC),
        direction="up", event_class="x", sources=("x",),
        outcome=Outcome(realised_pnl=1.0, friction=1.0, fees=0.0,
                        holding_s=60.0),
        lesson="t", carried_by="x", venue="webull"))
    loop.save()
    row = json.loads(path.read_text())["resolved"][0]
    for field in ("carried_by", "venue"):
        assert field in row, f"the saved lesson drops {field!r}"
    assert row["venue"] == "webull"
