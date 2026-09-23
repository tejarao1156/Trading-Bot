"""Two reservations read the same total and both passed the ceiling.

``_reserve`` read ``spent_usd`` and then inserted its row as two separate
statements on an autocommit connection. ``write_lock`` is a process-local
``threading.RLock`` and covered only the INSERT, so two spenders -- two CLI
fetches, or two threads -- could both read the same committed total, both
decide they fitted, and both commit.

Measured by the blind audit (REST survivor 30): budget $1.00, two clients on two
connections to one SQLite file, each reserving an estimate of $0.60 with the
reads forced to interleave. No error was raised and the ledger held $1.50
against a $1.00 ceiling. That is the operator's real Databento grant.

The two clients here share one process, so the process-local lock is replaced
with a fresh lock per call: that is exactly what two separate processes see,
and it leaves SQLite as the only thing that can serialise them.
"""
from __future__ import annotations

import contextlib
import threading

import pytest

from tbot.data import databento as dbmod
from tbot.data.databento import BudgetExceeded, DatabentoClient, spent_usd
from tbot.storage.db import connect, migrate

PARAMS = {"dataset": "OPRA.PILLAR", "symbols": "TSLA.OPT", "schema": "cbbo-1m",
          "start": "2026-09-16T13:30:00+00:00",
          "end": "2026-09-16T13:42:00+00:00"}


def _race(tmp_path, monkeypatch, *, budget: float, estimate: float):
    """Two spenders reserve at once; returns (committed total, outcomes)."""
    path = tmp_path / "ledger.sqlite3"
    seed = connect(path)
    migrate(seed)
    seed.close()

    # What a second process has: a lock of its own that excludes nobody.
    monkeypatch.setattr(dbmod, "write_lock", lambda: threading.RLock())

    barrier = threading.Barrier(2)
    real_spent = dbmod.spent_usd

    def interleaved(conn):
        # Force both readers to reach the read before either writes. If the
        # fix serialises them, the second never arrives and the first times
        # out and proceeds alone -- which is the point.
        with contextlib.suppress(threading.BrokenBarrierError):
            barrier.wait(timeout=0.5)
        return real_spent(conn)

    monkeypatch.setattr(dbmod, "spent_usd", interleaved)

    outcomes: list[str] = []
    conns = []

    def spend() -> None:
        conn = connect(path)
        conns.append(conn)
        client = DatabentoClient(conn, budget_usd=budget, key="db-test",
                                 margin=1.25)
        try:
            client._reserve("timeseries.get_range", PARAMS, estimate)
            outcomes.append("reserved")
        except BudgetExceeded:
            outcomes.append("refused")
        except Exception as exc:                     # pragma: no cover
            outcomes.append(f"error: {type(exc).__name__}: {exc}")

    threads = [threading.Thread(target=spend) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    for c in conns:
        c.close()

    check = connect(path)
    total = real_spent(check)
    check.close()
    return total, sorted(outcomes)


def test_two_processes_reserving_at_once_both_passed_the_ceiling(
        tmp_path, monkeypatch):
    """$0.75 each against $1.00: exactly one may reserve, never both."""
    total, outcomes = _race(tmp_path, monkeypatch, budget=1.00, estimate=0.60)
    assert outcomes == ["refused", "reserved"], outcomes
    assert total == pytest.approx(0.75)
    assert total <= 1.00, (
        f"two concurrent reservations committed ${total:.2f} against a "
        f"$1.00 ceiling")


def test_two_reservations_that_both_fit_are_both_granted(tmp_path, monkeypatch):
    """Requirement zero: serialising must not refuse what the budget allows."""
    total, outcomes = _race(tmp_path, monkeypatch, budget=2.00, estimate=0.60)
    assert outcomes == ["reserved", "reserved"], outcomes
    assert total == pytest.approx(1.50)


def test_a_refusal_still_leaves_the_connection_usable(tmp_path):
    """The refusal row commits and no transaction is left open behind it.

    ``BEGIN IMMEDIATE`` takes the write lock on the file. A refusal path that
    raised without committing would hold it, and every later writer on the
    same ledger would wait out its busy timeout and fail.
    """
    conn = connect(tmp_path / "l.sqlite3")
    migrate(conn)
    client = DatabentoClient(conn, budget_usd=1.0, key="db-test")
    with pytest.raises(BudgetExceeded):
        client._reserve("timeseries.get_range", PARAMS, 5.0)
    assert not conn.in_transaction
    state, = conn.execute("SELECT state FROM databento_spend").fetchone()
    assert state == "REFUSED"
    client._reserve("timeseries.get_range", PARAMS, 0.4)
    assert not conn.in_transaction
    assert spent_usd(conn) == pytest.approx(0.5)
    conn.close()
