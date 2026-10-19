"""CADENCE-GUARD: across a restart the instants are memory, so the disk must carry the last one.

**The mistake this prevents.** The monitor's instants live in process memory. A
bot that is killed at 10:05 and relaunched at 10:50 would start with an empty
history, see its first cycle, and report a clean slate -- forty-five minutes of
session lost and not one word about it. The first cycle of a new process has to be
measured against the *previous process's* last cycle, which only the disk knows
(the ``heartbeat`` row ``cycle_loop``), and the gap it closes has to be recorded
like any other, marked ``after_restart``.

And the opposite error: the morning restart at 07:00 ET (launchd, every day) is
measured against yesterday's last cycle too, and must not be a gap, because no
session minute lies between them.

Writer: ``Application._observe_cadence`` (one upsert per cycle). Reader:
``build`` -> ``monitor.seed`` before the first cycle. Both are exercised here
through the real ``Application`` method and the real ``_build_cadence``.
"""
import datetime as dt
import logging

import pytest

from tbot.app import Application, _build_cadence
from tbot.market_calendar import ET
from tbot.ops.cadence import CadenceMonitor
from tbot.ops.health import SourceRegistry
from tbot.risk.portfolio import Portfolio
from tbot.storage.db import connect, migrate
from tbot.storage.host_gap import host_gaps, last_cycle_instant, note_cycle_instant
from tbot.web.api import DashboardState
from tests._cadence_support import TEN_AM, fixed_power, monitor_on
from tests._host_sleep_support import FakeHost


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "t.sqlite3")
    migrate(c)
    yield c
    c.close()


class _Engine:
    def __init__(self, host):
        self.host_clock = host
        self.portfolio = Portfolio(starting_cash=5000.0)


def _process(conn, host, *, seeded: bool):
    """One process: a monitor (seeded from the ledger through the real ``build``
    helper, or not) inside an Application that writes to the same ledger."""
    registry = SourceRegistry()
    state = DashboardState(config={"cycle_seconds": 60}, portfolio=Portfolio(starting_cash=5000.0))
    if seeded:
        mon = _build_cadence({"cycle_seconds": 60}, registry, state, conn, read_only=True)
        mon._clock = host                           # the fake machine, not the real one
        mon._born = host()[0]
        mon.power = fixed_power("ac")
    else:
        mon = monitor_on(host)
    app = Application(config={"cycle_seconds": 60}, engine=_Engine(host), fetcher=None,
                      registry=registry, conn=conn, cadence=mon)
    return app, mon, state


def test_a_restart_inside_a_session_was_not_a_gap(conn, caplog):
    """Process one runs 10:00-10:05 and dies. Process two starts at 10:50 and its
    first cycle is a recorded 45-minute gap, marked as a restart."""
    host = FakeHost(TEN_AM)
    app1, _mon1, _ = _process(conn, host, seeded=False)
    for _ in range(6):
        app1._observe_cadence()
        host.run(60.0)
    assert last_cycle_instant(conn) == (TEN_AM + dt.timedelta(minutes=5)).astimezone(dt.UTC)

    host.run(45 * 60.0)                         # the process is down; a new one starts
    app2, mon2, _ = _process(conn, host, seeded=True)
    assert mon2.last_cycle() is None, "the new process remembers nothing in memory"
    with caplog.at_level(logging.WARNING):
        app2._observe_cadence()

    (gap,) = host_gaps(conn)
    assert gap.after_restart is True and gap.state == "asleep"
    assert gap.start == (TEN_AM + dt.timedelta(minutes=5)).astimezone(dt.UTC)
    assert gap.in_session_s == pytest.approx(46 * 60.0)
    (line,) = [r.getMessage() for r in caplog.records if r.getMessage().startswith("session_gap:")]
    assert "the previous process's last cycle" in line


def test_the_page_after_a_restart_still_shows_the_gap_the_last_process_recorded(conn):
    host = FakeHost(TEN_AM)
    app1, _, _ = _process(conn, host, seeded=False)
    app1._observe_cadence()
    host.sleep(30 * 60.0, awake_s=1.0)
    app1._observe_cadence()                     # a recorded 30-minute gap
    host.run(10 * 60.0 + 60.0)                  # then the process is replaced
    _app2, mon2, state2 = _process(conn, host, seeded=True)
    assert state2.cadence is mon2, "the dashboard does not hold the monitor"
    snap = mon2.snapshot()
    assert snap.last_gap is not None and snap.last_gap["notice"], (
        "the notice vanished with the restart")


def test_the_morning_restart_is_not_a_gap(conn):
    """Yesterday's last cycle at 16:05 ET, today's first at 07:00 ET: no session
    minute between them."""
    yesterday = dt.datetime(2026, 10, 13, 16, 5, tzinfo=ET)
    host = FakeHost(yesterday)
    note_cycle_instant(conn, host()[0])
    host.sleep(14 * 3600 + 55 * 60, awake_s=0.0)       # to 07:00 the next morning
    app, mon, _ = _process(conn, host, seeded=True)
    app._observe_cadence()
    assert host_gaps(conn) == [], "the daily 07:00 restart was recorded as a lost session"
    assert mon.ladder_state() == "ok"


def test_an_empty_ledger_starts_ok_outside_a_gap(conn):
    host = FakeHost(TEN_AM)
    app, mon, _ = _process(conn, host, seeded=True)
    assert last_cycle_instant(conn) is None
    assert app.cadence.ladder_state() is None, "nothing asked yet, nothing known"
    app._observe_cadence()
    assert mon.ladder_state() == "ok" and host_gaps(conn) == []


def test_a_naive_instant_on_disk_is_refused_not_guessed(conn):
    conn.execute("INSERT INTO heartbeat (component, last_seen, status) "
                 "VALUES ('cycle_loop', '2026-10-06T10:00:00', 'cycle')")
    assert last_cycle_instant(conn) is None, "a naive stamp was read as UTC"


def test_a_unreadable_heartbeat_row_does_not_stop_the_build(conn):
    conn.execute("DROP TABLE heartbeat")
    assert last_cycle_instant(conn) is None
    assert note_cycle_instant(conn, TEN_AM) is False


def test_the_first_cycle_of_a_process_with_a_recent_prior_is_not_a_gap(conn):
    """A restart that took 20 seconds is a restart, not a lost session."""
    host = FakeHost(TEN_AM)
    note_cycle_instant(conn, host()[0])
    host.run(20.0)
    _, mon, _ = _process(conn, host, seeded=True)
    assert mon.observe(host()[0]) is None and mon.ladder_state() == "ok"
    assert isinstance(mon, CadenceMonitor)


def test_the_application_registers_the_cadence_row_as_a_critical_source_the_ladder_reads(conn):
    """``build`` -> ``_build_cadence``: the row is in the registry the ladder is built
    from, it is critical (a loop that is not turning is the one failure every other
    source is blind to), and it is the page's monitor, not a second one."""
    from tbot.ops.health import CadenceSource, Status

    registry = SourceRegistry()
    state = DashboardState(config={"cycle_seconds": 60}, portfolio=Portfolio(starting_cash=5000.0))
    mon = _build_cadence({"cycle_seconds": 60}, registry, state, conn, read_only=True)
    row = registry.sources["host_cadence"]
    assert isinstance(row, CadenceSource) and row.critical is True and row.monitor is mon
    assert state.cadence is mon
    assert row.status(TEN_AM) is Status.UNKNOWN
    assert row.expected_gap_s == 60.0 and row.sparse is False and row.group is None


def test_build_made_the_monitor_but_never_handed_it_to_the_application(tmp_path):
    """The seam the helper tests above cannot see: ``build`` -> ``Application(cadence=...)``.

    ``_build_cadence`` registers the ladder row and gives the page its monitor, so a
    ``build`` that forgot to pass the same monitor on to the ``Application`` still
    passes every test that stops at the helper. The monitor would exist, the row
    would exist and the page would show it, and nothing would ever call
    ``observe``: the row would stay UNKNOWN for ever (the guard silently off) and,
    ten minutes into a session, the page would say ASLEEP. This goes through the real
    ``build`` and the real ``Application._observe_cadence``, the writer ``run_once``
    calls at the start of every cycle, and checks the one monitor is the page's, the
    ladder row's and the loop's.
    """
    from tbot.app import build
    from tbot.ops.health import CadenceSource, Status

    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        monitor = app.cadence
        assert isinstance(monitor, CadenceMonitor), (
            "build() made a monitor and did not give it to the Application: "
            f"Application.cadence is {monitor!r}, so no cycle ever observes it")
        assert app.dashboard.cadence is monitor, "the page reads a different monitor"
        row = app.registry.sources["host_cadence"]
        assert isinstance(row, CadenceSource) and row.monitor is monitor
        assert app.engine.ladder.registry is app.registry, (
            "the ladder judges a registry that does not hold the host_cadence row")
        assert row.status(TEN_AM) is Status.UNKNOWN, "no cycle has begun yet"

        app._observe_cadence()              # what run_once does first, every cycle

        assert monitor.last_cycle() is not None, "the loop's writer never reached the monitor"
        assert row.status(TEN_AM) is Status.HEALTHY, (
            "the cycle began and the ladder's row did not move off UNKNOWN")
    finally:
        app.close()
