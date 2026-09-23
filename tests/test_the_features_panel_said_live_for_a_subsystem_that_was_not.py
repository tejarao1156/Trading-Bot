"""The features panel asserted LIVE for subsystems that were off or failing.

BLIND-RUN-BCD-W5 survivor 10. "Postgres storage" was a hand-written
``("LIVE", "24 tables mirrored")`` while ``/api/resilience`` served the mirror's
own reading -- 10 tables, and on a host with no credentials, disabled. The
strategy lab read LIVE whenever a board was attached, including when its stage
raised on every cycle and ``app.py`` only logged it. The panel whose job is
"what is actually running" was reading configuration, not the process.
"""
import datetime as dt
from types import SimpleNamespace

from fastapi.testclient import TestClient

from tbot.engine import CycleResult
from tbot.market_calendar import ET
from tbot.ops.health import Level
from tbot.web.api import DashboardState, create_app


def _rows(st):
    return {f["name"]: f for f in
            TestClient(create_app(st)).get("/api/features").json()["features"]}


def _mirror(**kw):
    base = {"enabled": True, "connected": True, "tables": ["a"] * 10,
            "last_error": None, "behind_rows": 0, "dropped": 0}
    base.update(kw)
    return base


def test_the_postgres_row_claimed_live_for_a_mirror_that_was_disabled():
    st = DashboardState(config={})
    st.mirror_status = _mirror(enabled=False, connected=False)
    row = _rows(st)["Postgres storage"]
    assert row["state"] != "LIVE", "a disabled mirror read LIVE"
    st.mirror_status = _mirror(connected=False, last_error="timeout")
    row = _rows(st)["Postgres storage"]
    assert row["state"] != "LIVE", "a disconnected mirror read LIVE"
    assert "timeout" in row["evidence"]


def test_the_postgres_row_counts_the_tables_it_actually_mirrors():
    st = DashboardState(config={})
    st.mirror_status = _mirror()
    row = _rows(st)["Postgres storage"]
    assert row["state"] == "LIVE"
    assert "10 tables" in row["evidence"] and "24 tables" not in row["evidence"]


def test_no_mirror_reading_is_not_reported_as_live():
    row = _rows(DashboardState(config={}))["Postgres storage"]
    assert row["state"] != "LIVE"
    assert "not published" in row["evidence"] or "no mirror" in row["evidence"]


def _publish(st, n, *, snapshot=None, level=Level.L4_FULL, market_open=True):
    """Publish ``n`` cycles, each with a NEW chain unless one is given.

    The lab refuses to re-run a snapshot it has already traded, so a cycle that
    carried its chain forward is one on which the lab correctly does nothing.
    A new chain is evidence it should have run only when the level may close:
    after the close the engine still refetches a chain every
    ``closed_chain_poll_s`` at L0, and ``app._run_lab`` declines it by design.
    """
    for i in range(n):
        st.publish_cycle(CycleResult(at=dt.datetime(2026, 9, 15, 10, i, tzinfo=ET),
                                     level=level, market_open=market_open),
                         marks={},
                         snapshot=snapshot or SimpleNamespace(quotes=[]),
                         clusters=[])


def test_a_lab_that_stopped_running_was_reported_live_while_attached():
    lab = SimpleNamespace(books=[1, 2, 3], cycles=5, cycles_run=5)
    st = DashboardState(config={"cycle_seconds": 60})
    st.lab = lab
    _publish(st, 4)            # four cycles publish; the lab's count never moves
    row = _rows(st)["strategy lab"]
    assert row["state"] != "LIVE", "a lab that ran no cycle in four read LIVE"


def test_a_lab_that_runs_every_cycle_is_still_live():
    lab = SimpleNamespace(books=[1, 2, 3], cycles=0, cycles_run=0)
    st = DashboardState(config={"cycle_seconds": 60})
    st.lab = lab
    for _ in range(4):
        lab.cycles += 1
        lab.cycles_run += 1
        _publish(st, 1)
    assert _rows(st)["strategy lab"]["state"] == "LIVE"


def test_a_lab_idle_on_a_carried_forward_chain_is_not_called_down():
    """After the close the chain is not refetched and the lab refuses the
    repeat on identity -- by design. That must not paint the row as down."""
    lab = SimpleNamespace(books=[1], cycles=5, cycles_run=5)
    st = DashboardState(config={"cycle_seconds": 60})
    st.lab = lab
    same = SimpleNamespace(quotes=[])
    _publish(st, 6, snapshot=same)
    assert _rows(st)["strategy lab"]["state"] == "LIVE"


def test_a_lab_declining_new_chains_after_the_close_was_called_down():
    """Review of survivor 10: after the close the engine refetches a NEW chain
    every ``closed_chain_poll_s`` while the ladder sits at L0, and
    ``app._run_lab`` returns without running because L0 may not close. Every
    such publish was counted as a miss, so from about 16:45 ET until the next
    open -- and all weekend -- a healthy lab read DOWN."""
    lab = SimpleNamespace(books=[1, 2], cycles=390, cycles_run=390)
    st = DashboardState(config={"cycle_seconds": 60})
    st.lab = lab
    _publish(st, 1)            # the last in-session cycle: the lab ran
    _publish(st, 6, level=Level.L0_HALTED, market_open=False)
    row = _rows(st)["strategy lab"]
    assert row["state"] == "LIVE", (
        f"a lab declining new chains on a halted desk read {row['state']}")
    assert "idle" in row["evidence"], "the idle lab was described as scoring"


def test_a_lab_failing_on_a_degraded_desk_that_may_close_is_still_down():
    """The other direction: L1 and L2 may close, so ``_run_lab`` runs there,
    and a count that does not move across new chains is still a fault."""
    for level in (Level.L2_DEFENSIVE, Level.L1_FROZEN):
        lab = SimpleNamespace(books=[1], cycles=5, cycles_run=5)
        st = DashboardState(config={"cycle_seconds": 60})
        st.lab = lab
        _publish(st, 4, level=level)
        assert _rows(st)["strategy lab"]["state"] == "DOWN", level


def test_a_lab_failing_on_a_view_the_desk_published_is_down_whatever_the_level():
    """When the desk proposed on this chain, ``_run_lab`` runs on the
    published view without consulting the level; a stuck count there is a
    fault even if the level read is one that could not close."""
    lab = SimpleNamespace(books=[1], cycles=5, cycles_run=5)
    st = DashboardState(config={"cycle_seconds": 60})
    st.lab = lab
    for i in range(4):
        snap = SimpleNamespace(quotes=[])
        st.market_view = SimpleNamespace(snapshot=snap)
        st.publish_cycle(CycleResult(at=dt.datetime(2026, 9, 15, 10, i, tzinfo=ET),
                                     level=Level.L0_HALTED, market_open=True),
                         marks={}, snapshot=snap, clusters=[])
    assert _rows(st)["strategy lab"]["state"] == "DOWN"
