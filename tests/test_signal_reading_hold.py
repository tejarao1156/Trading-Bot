"""The hold-horizon grade of a signal reading (PRD J5.4, build group L1).

`signal_reading` grades a claim on a 5-minute window, which the design
(``docs/audit/DESIGN-learning-speedup-2026-09-27.md``) shows can neither admit
nor retire an options strategy: even a perfect 5-minute call is right only
about 56.5% of the time at the 2-hour hold this bot actually trades on. This
file tests the storage layer of the SEPARATE record that grades a reading over
its real hold instead -- section 4.1 of that design, implemented in
``tbot.storage.signal_reading_hold``.

Not wired to any caller yet (that is build groups L2/L4/L5): every test here
calls the module directly.
"""
from __future__ import annotations

import ast
import datetime as dt
import pathlib

import pytest

import tbot.learning.shadow as shadow_mod
import tbot.storage.signal_reading_hold as hold
from tbot.market_calendar import ET, Session
from tbot.storage.db import connect, migrate

DAY = dt.date(2026, 9, 18)          # a regular 16:00-close Friday
CYCLE_S = 60.0
CONFIG: dict = {}                    # ExitRules defaults: 120 min hold, 20 min flatten


def _et(hour, minute, day=DAY):
    return dt.datetime(day.year, day.month, day.day, hour, minute, tzinfo=ET)


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "t.sqlite3")
    migrate(c)
    yield c
    c.close()


def _record(conn, *, cycle_at, tag="macd_cross", direction="up",
           spot_source="webull_chain", underlying_realtime=True,
           spot_age_s=5.0, capability_level="L4"):
    assert hold.record_reading_hold(
        conn, cycle_at=cycle_at, tag=tag, direction=direction,
        spot_source=spot_source, underlying_realtime=underlying_realtime,
        spot_age_s=spot_age_s, capability_level=capability_level,
        cycle_s=CYCLE_S, config=CONFIG) is True
    row = conn.execute(
        "SELECT id FROM signal_reading_hold WHERE cycle_at = ? AND tag = ?",
        (cycle_at.astimezone(dt.UTC).isoformat(), tag)).fetchone()
    return hold.row_by_id(conn, int(row["id"]))


def _fake_session(day: dt.date, *, close_hour: int, close_minute: int = 0,
                  open_hour: int = 9, open_minute: int = 30) -> Session:
    return Session(
        date=day,
        open=dt.datetime(day.year, day.month, day.day, open_hour, open_minute,
                         tzinfo=ET),
        close=dt.datetime(day.year, day.month, day.day, close_hour,
                          close_minute, tzinfo=ET))


def _patch_session(monkeypatch, session: Session):
    """Make both this module's and `shadow`'s `session_for` agree on one day.

    `signal_reading_hold.record_reading_hold` and `shadow.exit_instant` each
    import `session_for` into their own namespace, so both must be patched for
    a test to control the close consistently between the record-time estimate
    and the entry-time authoritative check.
    """
    monkeypatch.setattr(hold, "session_for",
                        lambda day: session if day == session.date else None)
    monkeypatch.setattr(shadow_mod, "session_for",
                        lambda day: session if day == session.date else None)


# --------------------------------------------------------------- recording


def test_a_reading_graded_on_a_delayed_tape_counted_as_a_prediction(conn):
    """F6/F7: a non-real-time spot must never be counted, ever silently.

    341 of 363 live rows in the 5-minute record were graded on Cboe's
    900-second-delayed tape and counted exactly like a real-time one. This
    table refuses that at the source: `underlying_realtime is not True` is
    excluded before anything else is even checked.
    """
    row = _record(conn, cycle_at=_et(10, 0), underlying_realtime=False)
    assert row.excluded_reason == "delayed"

    unknown = _record(conn, cycle_at=_et(10, 1), tag="mean_reversion",
                      underlying_realtime=None)
    assert unknown.excluded_reason == "delayed"  # unknown is not zero


def test_a_reading_was_recorded_on_the_last_good_spot_from_hours_ago(conn):
    """F8: a spot reused from a stale cycle must never be counted as fresh.

    All 20 `macd_cross` readings recorded on 2026-09-23 shared their previous
    cycle's spot, because nothing checked the spot's age. Two cycles (120s at
    a 60s cadence) is the floor; anything older is `stale_spot`.
    """
    fresh = _record(conn, cycle_at=_et(10, 0), spot_age_s=90.0)
    assert fresh.excluded_reason is None

    stale = _record(conn, cycle_at=_et(10, 1), tag="momentum",
                    spot_age_s=3600.0 * 10)
    assert stale.excluded_reason == "stale_spot"

    unknown_age = _record(conn, cycle_at=_et(10, 2), tag="conviction",
                          spot_age_s=None)
    assert unknown_age.excluded_reason == "stale_spot"  # unknown is not zero


def test_a_reading_filled_at_the_price_that_triggered_it(conn):
    """The entry must be a LATER cycle's fresh spot, never the reading's own.

    A trade could never have got the price that made the signal fire; it can
    only get the next real fetch. Handing `confirm_entry` the reading's own
    cycle instant as the candidate spot must be refused exactly like a spot
    that has not arrived yet -- not silently accepted as the entry.
    """
    row = _record(conn, cycle_at=_et(10, 0))
    same_cycle = row.cycle_at  # the reading's own instant -- not later
    status = hold.confirm_entry(
        conn, row.id, now=_et(10, 0), ingest_ts=same_cycle, spot=420.0,
        source="webull_chain", underlying_realtime=True, spot_age_s=1.0,
        cycle_s=CYCLE_S, config=CONFIG)
    assert status == "waiting"
    refreshed = hold.row_by_id(conn, row.id)
    assert refreshed.entry_at is None

    later = row.cycle_at + dt.timedelta(minutes=1)
    status2 = hold.confirm_entry(
        conn, row.id, now=_et(10, 1), ingest_ts=later, spot=421.0,
        source="webull_chain", underlying_realtime=True, spot_age_s=1.0,
        cycle_s=CYCLE_S, config=CONFIG)
    assert status2 == "entered"
    entered = hold.row_by_id(conn, row.id)
    assert entered.entry_at == later
    assert entered.entry_spot == pytest.approx(421.0)


def test_a_two_hour_reading_was_graded_on_the_overnight_move(monkeypatch, conn):
    """A window must not be allowed to cross the calendar's close.

    Fixture: a 13:00 early close. A reading at 11:30 with a 120-minute hold
    would resolve at 13:30 on a naive wall clock -- past the close entirely,
    which would otherwise grade a 2-hour options claim on the OVERNIGHT move.
    """
    session = _fake_session(DAY, close_hour=13, close_minute=0)
    _patch_session(monkeypatch, session)

    row = _record(conn, cycle_at=_et(11, 30))
    assert row.excluded_reason == "crosses_close"  # caught at record time

    status = hold.confirm_entry(
        conn, row.id, now=_et(11, 31), ingest_ts=row.cycle_at + dt.timedelta(minutes=1),
        spot=420.0, source="webull_chain", underlying_realtime=True,
        spot_age_s=1.0, cycle_s=CYCLE_S, config=CONFIG)
    assert status == "waiting"  # already excluded; confirm_entry leaves it alone
    assert hold.row_by_id(conn, row.id).entry_at is None


def test_a_late_entry_pushed_the_window_past_the_flatten(conn):
    """The provisional record-time estimate is not the authoritative check.

    Fixture: a 13:38 reading whose entry lands at 13:43. `cycle_at + 1 cycle`
    (13:39) plus the 120-minute hold is 15:39, inside the 15:40 flatten, so the
    record-time estimate passes it. But the entry itself takes 5 cycles to
    confirm (a spot that was not fresh yet), landing at 13:43; 13:43 + 120 min
    is 15:43, past the flatten. The row must become `crosses_close` at ENTRY,
    using the real `entry_at` -- not silently accepted because the estimate
    once passed.
    """
    row = _record(conn, cycle_at=_et(13, 38))
    assert row.excluded_reason is None  # the record-time estimate passes it

    entry_at = row.cycle_at + dt.timedelta(minutes=5)  # 13:43
    status = hold.confirm_entry(
        conn, row.id, now=entry_at, ingest_ts=entry_at, spot=420.0,
        source="webull_chain", underlying_realtime=True, spot_age_s=1.0,
        cycle_s=CYCLE_S, config=CONFIG)
    assert status == "no_entry"
    settled = hold.row_by_id(conn, row.id)
    assert settled.excluded_reason == "crosses_close"
    assert settled.resolve_after is None


def test_a_hold_was_graded_after_the_1540_flatten(conn):
    """The close check is `exit_instant`'s 15:40 flatten, never the 16:00 close.

    A 14:00 entry plus a 120-minute hold lands at exactly 16:00 -- the session
    close itself, but the exit ladder flattens 20 minutes earlier, at 15:40
    (`exits.py`'s `close_before_end_min`), and nothing may be held past that.
    Checked against 16:00 this would wrongly pass; checked against the real
    flatten it must not -- and it must not even reach the entry-time check
    without being caught here first, because the record-time estimate already
    uses the same flatten via the same rule.
    """
    row = _record(conn, cycle_at=_et(13, 59))
    assert row.excluded_reason == "crosses_close"

    # And the authoritative, entry-time check (`confirm_entry`) uses the same
    # 15:40 flatten, not the 16:00 close, so an entry that slipped past the
    # record-time estimate cannot be waved through here either.
    entry_at = _et(14, 0)
    status = hold.confirm_entry(
        conn, row.id, now=entry_at, ingest_ts=entry_at, spot=420.0,
        source="webull_chain", underlying_realtime=True, spot_age_s=1.0,
        cycle_s=CYCLE_S, config=CONFIG)
    assert status == "waiting"  # already excluded; confirm_entry leaves it alone
    assert hold.row_by_id(conn, row.id).entry_at is None


def test_a_restart_inside_the_window_was_graded_as_a_market_move(conn):
    """A gap in the source's own series inside the window must exclude it.

    `chain_gap=True` is the second, independent check the design names beside
    `level_seen_at` staleness -- it catches a source whose fetches fail while
    the loop keeps running, which a level-only check cannot see.
    """
    row = _record(conn, cycle_at=_et(10, 0))
    entry_at = row.cycle_at + dt.timedelta(minutes=1)
    hold.confirm_entry(conn, row.id, now=entry_at, ingest_ts=entry_at,
                       spot=420.0, source="webull_chain",
                       underlying_realtime=True, spot_age_s=1.0,
                       cycle_s=CYCLE_S, config=CONFIG)

    # `level_seen_at` is kept fresh (one minute later, well inside
    # `LEVEL_GAP_S`) so the failure below can only come from `chain_gap`
    # itself, never from staleness.
    t1 = entry_at + dt.timedelta(minutes=1)
    updated = hold.update_level_tracking(conn, now=t1, level="L4",
                                         chain_gap=True)
    assert updated == 1
    assert hold.row_by_id(conn, row.id).excluded_reason == "gap"


def test_a_mid_window_kill_switch_was_counted_as_a_clean_window(conn):
    """A system-wide level drop mid-window, with no chain gap, must count.

    Fixture: L4 at record, L2 for 30 minutes mid-window, no chain gap. The
    level is sampled EVERY cycle after entry, not only at record time -- a row
    sampled once would see only the L4 it started at and call this window
    clean, which is exactly the defect this design exists to fix (F17: no
    table recorded the ladder's level every cycle before this).
    """
    row = _record(conn, cycle_at=_et(10, 0))
    entry_at = row.cycle_at + dt.timedelta(minutes=1)
    hold.confirm_entry(conn, row.id, now=entry_at, ingest_ts=entry_at,
                       spot=420.0, source="webull_chain",
                       underlying_realtime=True, spot_age_s=1.0,
                       cycle_s=CYCLE_S, config=CONFIG)
    assert hold.row_by_id(conn, row.id).worst_level == "L4"

    t1 = entry_at + dt.timedelta(minutes=1)
    hold.update_level_tracking(conn, now=t1, level="L4")
    t2 = t1 + dt.timedelta(minutes=1)
    hold.update_level_tracking(conn, now=t2, level="L2")   # the kill switch fires
    t3 = t2 + dt.timedelta(minutes=1)
    hold.update_level_tracking(conn, now=t3, level="L4")   # ... and clears

    settled = hold.row_by_id(conn, row.id)
    assert settled.worst_level == "L2"
    assert settled.excluded_reason == "degraded"


def test_a_window_the_recorder_never_saw_was_counted(conn):
    """A stale `level_seen_at` means part of the window went unobserved.

    A restart or a skipped recorder stage must not read as "nothing bad
    happened" -- it must read as "nobody was watching", which is worse and is
    excluded on its own, even at a level that was never anything but L4.
    """
    row = _record(conn, cycle_at=_et(10, 0))
    entry_at = row.cycle_at + dt.timedelta(minutes=1)
    hold.confirm_entry(conn, row.id, now=entry_at, ingest_ts=entry_at,
                       spot=420.0, source="webull_chain",
                       underlying_realtime=True, spot_age_s=1.0,
                       cycle_s=CYCLE_S, config=CONFIG)

    much_later = entry_at + dt.timedelta(minutes=30)  # nothing polled it for 30m
    hold.update_level_tracking(conn, now=much_later, level="L4")
    settled = hold.row_by_id(conn, row.id)
    assert settled.excluded_reason == "gap"


def test_a_hold_reading_was_graded_on_another_source(conn):
    """Two sources' books are not the same snapshot -- never mix them.

    A row entered on `webull_chain` must not resolve against `nasdaq_chain`'s
    print, even if the timing otherwise lines up, mirroring
    `signal_reading.resolve_reading`'s same rule.
    """
    row = _record(conn, cycle_at=_et(10, 0), spot_source="webull_chain")
    entry_at = row.cycle_at + dt.timedelta(minutes=1)
    hold.confirm_entry(conn, row.id, now=entry_at, ingest_ts=entry_at,
                       spot=420.0, source="webull_chain",
                       underlying_realtime=True, spot_age_s=1.0,
                       cycle_s=CYCLE_S, config=CONFIG)
    entered = hold.row_by_id(conn, row.id)
    assert entered.resolve_after is not None

    resolved = hold.resolve_due_hold(
        conn, entered, now=entered.resolve_after, spot=425.0,
        source="nasdaq_chain", ingest_ts=entered.resolve_after)
    assert resolved is False
    assert hold.row_by_id(conn, row.id).resolved is False

    resolved_same = hold.resolve_due_hold(
        conn, entered, now=entered.resolve_after, spot=425.0,
        source="webull_chain", ingest_ts=entered.resolve_after)
    assert resolved_same is True


def test_a_hold_reading_kept_no_resolution_time(conn):
    """F10: a row must record WHEN it was resolved, unlike the old table.

    The controlled-replay harness resets resolutions by columns that do not
    exist on `signal_reading`, so a row seeded before a replay's `t0` kept
    `correct=1` with its window ending after `t0`. `resolved_at` is the point-
    in-time stamp that fixes that, and both the ordinary and the expiry path
    must write it.
    """
    row = _record(conn, cycle_at=_et(10, 0))
    entry_at = row.cycle_at + dt.timedelta(minutes=1)
    hold.confirm_entry(conn, row.id, now=entry_at, ingest_ts=entry_at,
                       spot=420.0, source="webull_chain",
                       underlying_realtime=True, spot_age_s=1.0,
                       cycle_s=CYCLE_S, config=CONFIG)
    entered = hold.row_by_id(conn, row.id)
    assert entered.resolved_at is None

    now = entered.resolve_after + dt.timedelta(minutes=1)
    hold.resolve_due_hold(conn, entered, now=now, spot=425.0,
                          source="webull_chain", ingest_ts=entered.resolve_after)
    resolved = hold.row_by_id(conn, row.id)
    assert resolved.resolved_at is not None

    # And on the expiry path, which never gets a real exit print at all.
    row2 = _record(conn, cycle_at=_et(11, 0), tag="momentum")
    entry_at2 = row2.cycle_at + dt.timedelta(minutes=1)
    hold.confirm_entry(conn, row2.id, now=entry_at2, ingest_ts=entry_at2,
                       spot=420.0, source="webull_chain",
                       underlying_realtime=True, spot_age_s=1.0,
                       cycle_s=CYCLE_S, config=CONFIG)
    entered2 = hold.row_by_id(conn, row2.id)
    far_future = entered2.resolve_after + dt.timedelta(seconds=3000)
    expired = hold.expire_stale_hold(conn, far_future)
    assert expired == 1
    assert hold.row_by_id(conn, row2.id).resolved_at is not None


def _sql_literals(path: str) -> list[str]:
    """Every string literal passed as the SQL argument of an execute* call."""
    tree = ast.parse(pathlib.Path(path).read_text())
    out = []
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr in ("execute", "executemany", "executescript")):
            for arg in node.args:
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    out.append(arg.value)
    return out


def test_the_hold_record_and_the_five_minute_record_were_scored_as_one():
    """No SQL statement in this module may reference both tables at once.

    `signal_reading` (5 minutes) and `signal_reading_hold` (the real hold) are
    different claims about different windows. CLAUDE.md: data provenance
    travels with every result and tiers are never blended -- a single query
    that joined or unioned both tables would pool them exactly the way keeping
    them in one table was rejected for.
    """
    for sql in _sql_literals(hold.__file__):
        without_hold_table = sql.replace("signal_reading_hold", "")
        assert "signal_reading" not in without_hold_table, (
            f"a query blends the two tiers: {sql!r}")
