"""Readers of the shared connection that skipped `write_lock()`.

`db.connect` opens with ``check_same_thread=False``: the trading loop and every
web request drive ONE connection object, and the only thing that serialises
them is `db.write_lock()`, whose docstring makes it mandatory for "every writer
**and every reader** of the shared connection". The structural guard in
`test_dashboard_render.py` scanned only `web/api.py` and `storage/roundtrips.py`,
so these readers were never checked and never took the lock:

* `ledger_join._decision_of_order` -- reached from `/api/learning` (a sync
  handler, so a threadpool thread) and from five settle/load paths in
  `learning/loop.py` on the worker thread.
* `trades.order_key_for`, `trades.account_curve`, `trades.load_fills`,
  `trades._book_dir_for_ledger`, `db.has_column`, `db.journal_mode`.

Reproduced by two refuters on CPython 3.12.13 / SQLite 3.50.4 with the real
`_decision_of_order` on two threads over one `db.connect()` connection: 324
rows came back with **0 columns** in 15 s and were dropped, joins came back
84-296 of 300 orders short, and keys were cross-wired -- "order o206 carries
two idempotency keys (k206, k31)" -- so a round trip was credited to another
decision's belief. Same SQL text on two threads is the hazard; `fetchall()`
alone does not close it.

A race that takes fifteen seconds to show is not a test, so this proves the
contract deterministically instead: every statement each reader sends goes out
while the calling thread holds the lock.
"""
import threading

import pytest

from tbot.storage.db import connect, has_column, journal_mode, migrate, write_lock
from tbot.storage.ledger_join import _decision_of_order, join_round_trips
from tbot.storage.trades import (
    _book_dir_for_ledger,
    account_curve,
    load_fills,
    order_key_for,
    record_order,
)
from tests.test_a_venue_discovered_fill_has_no_limit_so_its_residual_is_not_zero import (
    order,
)


class _LockWitness:
    """The shared connection, recording every statement sent without the lock."""

    def __init__(self, conn):
        self._conn = conn
        self.unlocked: list[str] = []

    def _check(self, sql):
        if not write_lock()._is_owned():
            self.unlocked.append(" ".join(str(sql).split())[:60])

    def execute(self, sql, *args):
        self._check(sql)
        return self._conn.execute(sql, *args)

    def executemany(self, sql, *args):
        self._check(sql)
        return self._conn.executemany(sql, *args)

    def __getattr__(self, name):
        return getattr(self._conn, name)


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    record_order(conn, order("buy-1", qty=1, price=0.87, limit=1.81))
    record_order(conn, order("sell-1", qty=-1, price=1.91, limit=0.99))
    yield conn
    conn.close()


READERS = {
    "ledger_join._decision_of_order": lambda c: _decision_of_order(c),
    "ledger_join.join_round_trips": lambda c: join_round_trips(c),
    "trades.order_key_for": lambda c: order_key_for(c, "webull-buy-1"),
    "trades.account_curve": lambda c: account_curve(c),
    "trades.load_fills": lambda c: load_fills(c),
    "trades._book_dir_for_ledger": lambda c: _book_dir_for_ledger(c),
    "db.has_column": lambda c: has_column(c, "fill", "venue"),
    "db.journal_mode": lambda c: journal_mode(c),
}


@pytest.mark.parametrize("name", sorted(READERS))
def test_the_ledger_join_read_the_shared_connection_outside_the_write_lock(
        ledger, name):
    witness = _LockWitness(ledger)
    READERS[name](witness)
    assert not witness.unlocked, (
        f"{name} read the shared connection without write_lock(): "
        f"{witness.unlocked} -- a web request and the loop running the same "
        "statement at once tear rows and cross-wire order keys")


def test_the_join_still_answers_the_same_under_the_lock(ledger):
    """Requirement zero, the other direction: taking the lock changes nothing
    about the answer, and a caller already holding it does not deadlock --
    the lock is reentrant, and every settle path in the loop may hold it."""
    unlocked = _decision_of_order(ledger)
    with write_lock():
        held = _decision_of_order(ledger)
        assert order_key_for(ledger, "webull-buy-1") == "buy-1"
        assert len(load_fills(ledger)) == 2
    assert unlocked == held == {"webull-buy-1": "buy-1",
                                "webull-sell-1": "sell-1"}
    assert join_round_trips(ledger).available


def test_a_reader_waits_while_another_thread_holds_the_lock(ledger):
    """The contract, behaviourally: a reader on another thread is serialised
    behind a holder rather than running beside it on the same connection."""
    done = threading.Event()
    got: list = []

    def web_request():
        got.append(_decision_of_order(ledger))
        done.set()

    with write_lock():
        worker = threading.Thread(target=web_request)
        worker.start()
        assert not done.wait(0.3), (
            "the join read the shared connection while another thread held "
            "the lock")
    worker.join(5)
    assert done.is_set() and got[0]["webull-buy-1"] == "buy-1"
