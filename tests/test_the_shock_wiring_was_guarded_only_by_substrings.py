"""BLIND-RUN-REST3 app-1#15: the shock wiring was guarded only by substrings.

``test_shock_detector.py::test_the_shock_is_published_served_and_rendered`` and
its neighbours check ``"self.dashboard.shock = sk" in app_src`` -- the SOURCE
TEXT of ``app.py`` -- never a real ``_record_signal_readings`` call. Nothing
anywhere drove the method and read back a ``signal_reading`` row or a live
``dashboard.shock``. This file does that: every test below builds a real
``Application`` (``tbot.app.build``) and calls the real method, not a string
search over its source.

Doing that found the gap was hiding a real bug, not a merely theoretical one,
proven by ``test_a_shock_read_during_a_missed_fetch_never_reaches_the_graded_
record``: ``spot = getattr(snap, "spot", None)`` is THIS CYCLE's own chain
snapshot, and the write loop that follows it (``app.py``, inside
``_record_signal_readings``) requires ``spot`` truthy before recording ANY
reading. A detected shock, though, is read from ``self.engine.spot_trail`` on
``result.at`` -- not from ``snap`` -- specifically so it survives a chain fetch
that fails straight after the move (``SpotTrail.STALE_AFTER_S`` and
``test_shock_staleness.py`` exist for exactly that outage). So on a cycle
whose book failed to fetch, the shock is still detected, still logged, still
pushed live to ``dashboard.shock`` -- and then silently dropped by the very
next block before it ever reaches ``signal_reading``, the table the whole
feature exists to feed thirty independent observations into. The chip lights
up on a shock that can never be graded, learned from, or found in the ledger
again -- exactly the outage this detector's own docstring says it exists for.

**Not fixed here.** This fix group (REST3-21) owns only this test file; the
fix lives in ``app.py``'s ``_record_signal_readings``, a file this group does
not hold (CLAUDE.md's file-disjointness rule -- one shared file, one group).
Confirmed with a live probe against a real ``Application``: 0 rows written.
Recorded as a genuine, reproduced, ``xfail(strict)`` per this repo's own
``test_a_non_strict_xfail_could_neither_pass_nor_fail_the_suite`` convention
(``test_broker.py``) -- visible in every run, and turns into a hard failure
(XPASS) the moment whoever next owns ``app.py`` fixes it and forgets to
remove the marker, rather than rotting silently. Tracked in this group's
report as an unresolved follow-up for that owner.
"""
from __future__ import annotations

import datetime as dt

import pytest

import tbot.app as app_mod
from tbot.engine import CycleResult
from tbot.ops.health import Level

NOW = dt.datetime(2026, 9, 18, 18, 0, tzinfo=dt.UTC)


@pytest.fixture()
def app(tmp_path):
    a = app_mod.build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    yield a
    a.close()


def _feed_a_real_shock(app, *, last_point_age_s: float) -> None:
    """A real 3% move through the trail's own public ``note``, ending
    ``last_point_age_s`` before ``NOW`` -- inside ``STALE_AFTER_S`` (120s) so
    ``read_shock`` still reports it."""
    trail = app.engine.spot_trail
    trail.note(100.0, NOW - dt.timedelta(minutes=9))
    trail.note(101.0, NOW - dt.timedelta(minutes=6))
    trail.note(102.5, NOW - dt.timedelta(minutes=3))
    trail.note(103.0, NOW - dt.timedelta(seconds=last_point_age_s))


def _rows(app):
    return [dict(r) for r in
            app.conn.execute("SELECT * FROM signal_reading").fetchall()]


# --------------------------------------------------------------- the mistake
@pytest.mark.xfail(reason=(
    "confirmed, reproduced defect in app.py::_record_signal_readings -- a "
    "shock read from the trail during a chain-fetch failure is set on "
    "dashboard.shock and appended to result.signal_readings, then dropped "
    "before signal_reading.record_reading because the write loop still "
    "gates on THIS cycle's (absent) snap.spot. Fix lives in app.py, which "
    "this fix group (REST3-21) does not own -- see module docstring. "
    "xfail_strict is on (pyproject.toml), so this turns into a hard "
    "failure the moment app.py is fixed without removing the marker."))
def test_a_shock_read_during_a_missed_fetch_never_reaches_the_graded_record(app):
    """The finding's own scenario: a >2% move, then the NEXT cycle's chain
    fetch fails (``snap`` is ``None``, exactly what ``app.py`` passes when its
    own fetch produced nothing). The shock is still inside the trail's
    ``STALE_AFTER_S`` window, so it is still real and still gradeable -- and it
    is exactly the case the detector's own docstring calls out: "during a
    chain outage straight after a >2% move".
    """
    _feed_a_real_shock(app, last_point_age_s=30.0)
    result = CycleResult(at=NOW, level=Level.L4_FULL, market_open=True)

    app._record_signal_readings(result, None)

    assert app.dashboard.shock is not None, (
        "the chip lit up (this much worked)")
    assert app.dashboard.shock.direction == "up"
    assert result.signal_readings == [("shock_up", "up", pytest.approx(0.03), False)], (
        "the reading reached the in-memory record")

    rows = _rows(app)
    assert rows, (
        "the shock the chip is showing right now was never written to "
        "signal_reading -- it can never be graded, and the tag can never "
        "reach the 30-observation floor learning requires, because every "
        "chain-outage cycle is silently dropped")
    row = rows[0]
    assert row["tag"] == "shock_up"
    assert row["direction"] == "up"
    assert row["spot_at"] == pytest.approx(103.0), (
        "the row must carry the shock's OWN spot, read from the trail, not "
        "this cycle's (absent) book")
    assert row["spot_source"] is None, (
        "the trail's point may be several cycles and providers old; "
        "attaching this cycle's source to it would be inventing provenance "
        "-- 'never mix sources inside one snapshot'")


def test_a_shock_still_carries_the_books_own_spot_and_source_on_a_healthy_cycle(app):
    """Positive control, so the fallback above cannot be satisfied by quietly
    breaking the ordinary path: when the book DID fetch this cycle, the
    recorded row still uses ITS spot and ITS source, never the trail's."""
    from tbot.data.chain import ChainSnapshot

    _feed_a_real_shock(app, last_point_age_s=0.0)
    snap = ChainSnapshot(source="cboe_delayed", snapshot_ts=NOW, ingest_ts=NOW,
                         spot=103.0, quotes=[])
    result = CycleResult(at=NOW, level=Level.L4_FULL, market_open=True)

    app._record_signal_readings(result, snap)

    rows = _rows(app)
    assert rows, "a shock on a healthy cycle must still be recorded"
    assert rows[0]["spot_source"] == "cboe_delayed", (
        "a healthy cycle's own source must not be discarded by the fallback")


def test_no_shock_writes_no_row_and_clears_a_stale_dashboard_chip(app):
    """The other direction, pinned beside the fix: an ordinary session with no
    shock must publish nothing and write nothing -- not "guarded" by a
    substring, actually run."""
    app.dashboard.shock = object()          # a stale reading left over
    result = CycleResult(at=NOW, level=Level.L4_FULL, market_open=True)

    app._record_signal_readings(result, None)

    assert app.dashboard.shock is None, (
        "a chip left showing after the move is over is worse than none")
    assert _rows(app) == []


def test_a_stale_shock_older_than_the_trail_allows_is_still_refused(app):
    """Requirement zero, the other half: the fallback must not resurrect a
    shock the staleness guard already correctly killed. A trail last fed well
    past STALE_AFTER_S (120s) must still yield nothing at all, chip or row."""
    _feed_a_real_shock(app, last_point_age_s=300.0)
    result = CycleResult(at=NOW, level=Level.L4_FULL, market_open=True)

    app._record_signal_readings(result, None)

    assert app.dashboard.shock is None
    assert result.signal_readings == []
    assert _rows(app) == []
