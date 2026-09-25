"""`score_by_tag` read the shared connection outside `write_lock()`.

`db.connect` opens with `check_same_thread=False`: the trading loop -- writing
`signal_reading` rows every cycle through `record_reading`/`resolve_reading`,
both of which already take `write_lock()` -- and a dashboard request
(`/api/learning` -> `learned_rates` -> `score_by_tag`, on a threadpool thread)
drive ONE connection object. `write_lock()`'s own docstring in `storage/db.py`
makes it mandatory for "every writer **and every reader** of the shared
connection", and names the exact failure mode measured when this was missed
before: rows torn mid-read, joins short by up to 296 of 300 rows, keys
cross-wired between decisions.

`score_by_tag`'s `conn.execute(...).fetchall()` was not inside the lock -- a
fourth reader of this shared connection found unlocked, after
`ledger_join._decision_of_order`, `trades.order_key_for/account_curve/
load_fills/_book_dir_for_ledger` and `db.has_column/journal_mode`, all fixed
on 2026-09-14. That fix's own structural scan
(`test_the_ledger_join_read_the_shared_connection_outside_the_write_lock.py`)
named only `web/api.py` and `storage/roundtrips.py`, so it never looked inside
`storage/signal_reading.py` and this one was missed.

A race that takes real concurrency to show is not a test, so this proves the
contract deterministically, the same way that fix did: every statement
`score_by_tag` sends must go out while the calling thread holds the lock.
"""
import datetime as dt
import sqlite3
import threading

from tbot.storage.db import connect, migrate, write_lock
from tbot.storage.signal_reading import (
    TagScore,
    due_readings,
    record_reading,
    resolve_reading,
    score_by_tag,
)

MD = dt.date(2026, 9, 18)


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


def _graded_conn(tmp_path) -> sqlite3.Connection:
    """One resolved, gradeable reading -- so score_by_tag has a row to read."""
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    made = dt.datetime(2026, 9, 18, 18, 49, tzinfo=dt.UTC)
    record_reading(conn, cycle_at=made, market_date=MD, tag="macd_cross",
                   direction="up", confidence=0.3, spot_at=400.0,
                   spot_source="test", horizon_min=5.0, acted_on=False)
    (row,) = due_readings(conn, made + dt.timedelta(minutes=6))
    assert resolve_reading(conn, row, spot_now=404.0, source="test")
    return conn


def test_score_by_tag_read_the_shared_connection_outside_the_write_lock(
        tmp_path):
    conn = _graded_conn(tmp_path)
    witness = _LockWitness(conn)

    score_by_tag(witness)

    assert not witness.unlocked, (
        f"score_by_tag read the shared connection without write_lock(): "
        f"{witness.unlocked} -- a dashboard request and the loop's grading "
        "cycle running the same statement at once can tear rows")
    conn.close()


def test_score_by_tag_still_answers_the_same_under_the_lock(tmp_path):
    """Requirement zero, the other direction: taking the lock changes nothing
    about the answer, and the lock is reentrant so an already-holding caller
    does not deadlock."""
    conn = _graded_conn(tmp_path)

    unlocked = score_by_tag(conn)
    with write_lock():
        held = score_by_tag(conn)
    assert unlocked == held == [
        TagScore(tag="macd_cross", n=1, wins=1, independent=1,
                 independent_wins=1, horizons=(5.0,))]
    conn.close()


def test_a_dashboard_reader_waits_while_the_loop_holds_the_lock(tmp_path):
    """The contract, behaviourally: a reader on another thread is serialised
    behind a holder rather than running beside it on the same connection."""
    conn = _graded_conn(tmp_path)
    done = threading.Event()
    got: list = []

    def dashboard_request():
        got.append(score_by_tag(conn))
        done.set()

    with write_lock():
        worker = threading.Thread(target=dashboard_request)
        worker.start()
        assert not done.wait(0.3), (
            "score_by_tag read the shared connection while another thread "
            "held the lock")
    worker.join(5)
    assert done.is_set() and got[0][0].n == 1
    conn.close()
