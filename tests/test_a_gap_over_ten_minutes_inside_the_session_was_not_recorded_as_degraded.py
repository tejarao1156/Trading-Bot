"""CADENCE-GUARD: a lost stretch of a session left no trace the learning loops can read.

**The mistake.** CLAUDE.md 5: "periods when the system was degraded are excluded.
An outage is not a market condition." The repository's detector for that,
``storage.shadow.degraded_windows``, finds a window from the engine's own words in
the ``rejection`` table ("EXIT NOT SENT"). A host that slept wrote nothing there:
no cycle ran, so no cycle wrote a row. Six sessions to 16 Oct 2026 were that blind
spot, and every shadow prediction whose outcome landed in one was learned from as
though the market had spoken.

**What these pin.** The cycle that ends a gap writes it (``host_gap``, keyed on the
previous cycle's instant, so a retry rewrites one row), with the evidence that
makes the row checkable; ``all_degraded_windows`` unions it with the windows the
detector already finds; and ``graded_by_signal`` removes a prediction whose outcome
landed inside one and counts it, exactly as it does for a blocked desk. The scope
line of the record names both detectors, so "0 excluded as degraded" can never be
read as "the host was healthy".
"""
import datetime as dt
import json
import logging

import pytest

from tbot.app import Application
from tbot.market_calendar import ET
from tbot.ops.cadence import Gap
from tbot.risk.portfolio import Portfolio
from tbot.storage.db import connect, migrate
from tbot.storage.host_gap import host_gaps, record_host_gap
from tbot.storage.shadow import (
    DETECTS,
    HOST_GAP_DETECTS,
    all_degraded_windows,
    degraded_windows,
    graded_by_signal,
    record_shadow_candidate,
    resolve_prediction,
)
from tests._cadence_support import TEN_AM, lot_held_since, monitor_on
from tests._host_sleep_support import HELD, FakeHost

DAY = dt.date(2026, 10, 6)


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "t.sqlite3")
    migrate(c)
    yield c
    c.close()


class _Engine:
    """Just what ``Application._observe_cadence`` reads off an engine."""

    def __init__(self, host, portfolio):
        self.host_clock = host
        self.portfolio = portfolio


def _app(conn, host, mon, *, held=True, read_only=False):
    pf = lot_held_since(TEN_AM, 1.0) if held else Portfolio(starting_cash=5000.0)
    return Application(config={"cycle_seconds": 60}, engine=_Engine(host, pf), fetcher=None,
                       registry=_registry(mon), conn=conn, cadence=mon, read_only=read_only)


def _registry(mon):
    from tbot.ops.health import CadenceSource, SourceRegistry
    reg = SourceRegistry()
    reg.sources["host_cadence"] = CadenceSource(
        name="host_cadence", critical=True, expected_gap_s=60.0, monitor=mon)
    return reg


def _predict(conn, *, at, exit_at, pnl=17.0, resolution="WIN"):
    record_shadow_candidate(
        conn, cycle_at=at, market_date=DAY, rank=1, occ_symbol="TSLA261016C00405000",
        root="TSLA", right="C", strike=405.0, expiry=dt.date(2026, 10, 16), dte=10,
        entry_price=1.20, bid=1.10, ask=1.30, mid=1.20, delta=0.3, gamma=0.01,
        theta=-0.5, vega=0.1, iv=0.5, spot=400.0, spot_source="t", signal="opening_drive",
        confidence=0.55, hold_hours=1.0, risk_allowed=True, refusing_rule=None, quantity=1,
        resolve_after=at + dt.timedelta(hours=1))
    row = conn.execute("SELECT id FROM shadow_prediction WHERE cycle_at = ?",
                       (at.astimezone(dt.UTC).isoformat(),)).fetchone()
    resolve_prediction(conn, int(row["id"]), exit_at=exit_at, exit_price=1.37,
                       exit_source="book", pnl_dollars=pnl, pnl_pct=pnl / 100.0,
                       resolution=resolution)


def _sleep_through(app, host, mon, minutes):
    app._observe_cadence()                      # the cycle before the lid closed
    host.sleep(minutes * 60.0, awake_s=1.0)
    app._observe_cadence()                      # the cycle the wake ran


def test_a_gap_over_ten_minutes_inside_the_session_was_not_recorded_as_degraded(conn, caplog):
    """A 41-minute silence at 10:04: one row, one window, with its evidence."""
    host = FakeHost(TEN_AM)
    mon = monitor_on(host)
    app = _app(conn, host, mon)
    with caplog.at_level(logging.WARNING):
        _sleep_through(app, host, mon, 41)

    rows = host_gaps(conn)
    assert len(rows) == 1, "the closed gap was not written down"
    gap = rows[0]
    assert gap.state == "asleep" and gap.in_session_s == pytest.approx(41 * 60.0)
    assert gap.start == TEN_AM.astimezone(dt.UTC)
    assert gap.end == TEN_AM.astimezone(dt.UTC) + dt.timedelta(minutes=41)

    (window,) = all_degraded_windows(conn)
    assert window.source == "host_gap" and window.start == gap.start and window.end == gap.end
    assert window.cycles == 0 and window.markers == ("HOST GAP ASLEEP",)
    assert degraded_windows(conn) == [], (
        "the desk-blocked detector must stay what it was: it is blind to this class")

    evidence = json.loads(conn.execute("SELECT evidence FROM host_gap").fetchone()[0])
    assert evidence["open_positions"] == [HELD]
    assert evidence["thresholds"]["asleep_after_s"] == 180.0
    assert evidence["power"]["state"] == "ac" and evidence["state"] == "asleep"
    assert evidence["entries_blocked"] is True and evidence["after_restart"] is False

    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("session_gap:")]
    assert len(lines) == 1, "the WARNING is once per gap"
    assert "Exits were not evaluated for 41 minutes" in lines[0]
    assert HELD in lines[0], "the open position at stake is not named"


def test_a_gap_two_cadences_long_is_recorded_too_and_a_normal_one_is_not(conn):
    host = FakeHost(TEN_AM)
    mon = monitor_on(host)
    app = _app(conn, host, mon)
    app._observe_cadence()
    for step in (60.0, 61.0, 72.0, 60.0, 90.0):        # healthy, and exactly the warn line
        host.run(step)
        app._observe_cadence()
    assert host_gaps(conn) == [], "a healthy cadence wrote a gap"
    host.run(125.0)                                      # two missed beats
    app._observe_cadence()
    (gap,) = host_gaps(conn)
    assert gap.state == "act" and gap.entries_blocked
    host.run(100.0)                                      # late: warn, entries still allowed
    app._observe_cadence()
    assert [g.state for g in host_gaps(conn)] == ["act", "late"]


def test_a_prediction_that_resolved_inside_a_lost_stretch_is_not_a_market_observation(conn):
    host = FakeHost(TEN_AM)
    mon = monitor_on(host)
    app = _app(conn, host, mon)
    _sleep_through(app, host, mon, 41)                  # 10:00 -> 10:41

    inside = TEN_AM + dt.timedelta(minutes=20)
    outside = TEN_AM + dt.timedelta(hours=2)
    _predict(conn, at=TEN_AM - dt.timedelta(hours=1), exit_at=inside)
    _predict(conn, at=TEN_AM - dt.timedelta(hours=3), exit_at=outside, pnl=-9.0,
             resolution="LOSS")

    record = graded_by_signal(conn)
    (drive,) = record.by_signal
    assert record.excluded_degraded == 1 and drive.excluded_degraded == 1
    assert drive.n == 1 and drive.net_dollars == pytest.approx(-9.0), (
        "the win inside the lost stretch was counted")
    unfiltered = graded_by_signal(conn, exclude_degraded=False)
    assert unfiltered.excluded_degraded == 0 and unfiltered.by_signal[0].n == 2
    assert unfiltered.windows, "the windows are reported even when nothing is removed"


def test_the_record_says_which_two_failure_classes_it_searched_for(conn):
    lines = graded_by_signal(conn).describe()
    (scope,) = [ln for ln in lines if "searched for" in ln]
    assert DETECTS in scope and HOST_GAP_DETECTS in scope and "HOST GAP" in scope
    assert any("0 excluded as degraded" in ln for ln in lines)


def test_recording_the_same_gap_twice_leaves_one_row(conn):
    start = TEN_AM.astimezone(dt.UTC)
    gap = Gap(start=start, end=start + dt.timedelta(minutes=41), wall_s=2460.0,
              in_session_s=2460.0, state="asleep")
    assert record_host_gap(conn, gap, {"a": 1}) and record_host_gap(conn, gap, {"a": 2})
    assert conn.execute("SELECT count(*) FROM host_gap").fetchone()[0] == 1
    assert json.loads(conn.execute("SELECT evidence FROM host_gap").fetchone()[0]) == {"a": 2}


def test_a_gap_is_recorded_in_utc_whatever_zone_the_cycle_clock_spoke(conn):
    gap = Gap(start=TEN_AM, end=TEN_AM + dt.timedelta(minutes=12), wall_s=720.0,
              in_session_s=720.0, state="asleep")             # Eastern in, UTC out
    assert record_host_gap(conn, gap)
    stored = conn.execute("SELECT start_utc, end_utc FROM host_gap").fetchone()
    assert stored[0].endswith("+00:00") and stored[1].endswith("+00:00")
    assert dt.datetime.fromisoformat(stored[0]) == TEN_AM
    assert dt.datetime.fromisoformat(stored[0]).utcoffset() == dt.timedelta(0)
    naive = Gap(start=TEN_AM.replace(tzinfo=None), end=TEN_AM, wall_s=1.0, in_session_s=1.0,
                state="late")
    assert record_host_gap(conn, naive) is False, "a naive timestamp is an error, not UTC"


def test_a_reporting_process_beside_the_service_writes_no_gap(conn):
    host = FakeHost(TEN_AM)
    mon = monitor_on(host)
    app = _app(conn, host, mon, read_only=True)
    _sleep_through(app, host, mon, 41)
    assert host_gaps(conn) == []
    assert conn.execute("SELECT count(*) FROM heartbeat").fetchone()[0] == 0


def test_a_gap_with_nothing_open_says_so(conn, caplog):
    host = FakeHost(TEN_AM)
    mon = monitor_on(host)
    app = _app(conn, host, mon, held=False)
    with caplog.at_level(logging.WARNING):
        _sleep_through(app, host, mon, 41)
    (line,) = [r.getMessage() for r in caplog.records if r.getMessage().startswith("session_gap:")]
    assert "no position was open" in line


def test_the_table_the_reader_needs_may_be_absent_on_an_archived_ledger(tmp_path):
    import sqlite3
    old = sqlite3.connect(str(tmp_path / "old.sqlite3"))
    old.row_factory = sqlite3.Row
    old.execute("CREATE TABLE rejection (rejection_id INTEGER PRIMARY KEY, as_of TEXT, "
                "rule_code TEXT, detail TEXT, contract_id INTEGER, recorded_at TEXT)")
    assert all_degraded_windows(old) == []         # no host_gap table: not an error


def test_the_gap_message_uses_eastern_clock_times():
    start = dt.datetime(2026, 10, 6, 14, 4, tzinfo=dt.UTC)           # 10:04 ET
    gap = Gap(start=start, end=start + dt.timedelta(minutes=41), wall_s=2460.0,
              in_session_s=2460.0, state="asleep")
    assert "from 10:04 to 10:45 ET" in gap.message()
    assert start.astimezone(ET).hour == 10
