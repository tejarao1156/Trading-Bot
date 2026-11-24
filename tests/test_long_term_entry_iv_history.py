"""The IV rank of the entry record of a ``long_term`` buy (LONG-TERM-ENTRY-RECORD, 24 Nov 2026): where today's ATM IV
stands among the SAME source's values of EARLIER sessions at the same Eastern clock.

A contract's own IV has no history at its maturity, so the only percentile there is belongs to an index series, the
recorder's ``chain_summary.atm_iv``. It is a description with its session count beside it, never a finding below 30
sessions. The mistakes guarded: a rank that saw today's own rows or another source's, a session with no row at the
clock counted anyway, an evening row placed on its UTC date, a read every cycle, a failed read that raised.
"""
from __future__ import annotations

import datetime as dt
import logging
import threading
import time

import pytest

from tbot.market_calendar import ET
from tbot.storage.chain_iv_history import (
    BUSY_RETRY_AFTER_S,
    LOCK_WAIT_S,
    LOOKBACK_DAYS,
    RANK_WINDOW_MIN,
    RETRY_AFTER_S,
    EntryIvHistory,
)
from tbot.storage.db import connect, migrate

TODAY = dt.date(2026, 11, 23)
AT = dt.datetime(2026, 11, 23, 10, 4, tzinfo=ET)


@pytest.fixture()
def conn(tmp_path):
    c = connect(tmp_path / "tbot.sqlite3")
    migrate(c)
    yield c
    c.close()


def _row(conn, local: dt.datetime, iv: float | None, *, source="webull_chain", key=None):
    stamp = local.astimezone(dt.UTC).isoformat()
    conn.execute(
        "INSERT INTO chain_summary (snapshot_key, snapshot_ts, source, spot, contracts_seen, contracts_usable, "
        "atm_iv, put_call_oi_ratio, data_age_s, recorded_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (key or f"{source}|{stamp}", stamp, source, 380.0, 1000, 800, iv, 0.8, 5, stamp))
    conn.commit()


def _day(n: int) -> dt.date:
    """The n-th trading day before TODAY, counting weekdays only (the fixture is not about holidays)."""
    day, count = TODAY, 0
    while count < n:
        day -= dt.timedelta(days=1)
        if day.weekday() < 5:
            count += 1
    return day


def _at(day: dt.date, h=10, m=4) -> dt.datetime:
    return dt.datetime.combine(day, dt.time(h, m), tzinfo=ET)


def test_the_iv_rank_read_today_or_a_later_session(conn):
    """Only sessions BEFORE today, of the same source: today's own rows, a later date and another source never count."""
    for n, iv in enumerate((0.40, 0.45, 0.50, 0.60), start=1):
        _row(conn, _at(_day(n)), iv)
    _row(conn, _at(TODAY), 0.99)                                          # today's own row (written earlier in the day)
    _row(conn, _at(TODAY + dt.timedelta(days=1)), 0.99)                   # a later date
    _row(conn, _at(_day(5)), 0.99, source="cboe_delayed")                 # another source
    _row(conn, _at(_day(6)), 0.10, source="cboe_delayed")                 # another source, another session
    out = EntryIvHistory(conn).rank("webull_chain", AT, 0.55)
    assert out["atm_iv_prior_n"] == 4
    assert out["atm_iv_rank"] == pytest.approx(0.75)                      # 3 of the 4 earlier sessions are lower
    assert out["atm_iv_prior_min"] == pytest.approx(0.40) and out["atm_iv_prior_max"] == pytest.approx(0.60)
    assert out["atm_iv_rank_window_min"] == RANK_WINDOW_MIN == 5 and "why" not in out


def test_a_session_with_no_row_at_the_clock_was_counted(conn):
    """The nearest row must be within five minutes of the clock; a session with only an 11:30 row has no value at 10:04."""
    _row(conn, _at(_day(1)), 0.40)
    _row(conn, _at(_day(2), 10, 8), 0.45)                                 # 4 minutes away: counts
    _row(conn, _at(_day(3), 11, 30), 0.30)                                # 86 minutes away: not counted
    _row(conn, _at(_day(4), 10, 10), 0.35)                                # 6 minutes away: not counted
    out = EntryIvHistory(conn).rank("webull_chain", AT, 0.43)
    assert out["atm_iv_prior_n"] == 2
    assert out["atm_iv_rank"] == pytest.approx(0.5)


def test_the_nearest_row_of_a_session_was_not_the_one_used(conn):
    """One value a session, and it is the nearest to the clock: a farther row of the same day does not add a session."""
    _row(conn, _at(_day(1), 10, 1), 0.10)
    _row(conn, _at(_day(1), 10, 4), 0.90)                                 # the nearest: this one counts
    out = EntryIvHistory(conn).rank("webull_chain", AT, 0.50)
    assert out["atm_iv_prior_n"] == 1 and out["atm_iv_rank"] == 0.0 and out["atm_iv_prior_max"] == pytest.approx(0.90)


def test_a_tie_was_counted_as_lower_or_higher(conn):
    for n, iv in enumerate((0.40, 0.50, 0.50, 0.60), start=1):
        _row(conn, _at(_day(n)), iv)
    assert EntryIvHistory(conn).rank("webull_chain", AT, 0.50)["atm_iv_rank"] == pytest.approx(0.5)   # 1 below + 2 halves


def test_the_iv_rank_with_no_earlier_session_said_zero(conn):
    out = EntryIvHistory(conn).rank("webull_chain", AT, 0.55)
    assert out["atm_iv_rank"] is None and out["atm_iv_prior_n"] == 0 and out["why"]


def test_the_iv_rank_with_no_atm_iv_said_zero(conn):
    _row(conn, _at(_day(1)), 0.40)
    for value in (None, float("nan")):
        out = EntryIvHistory(conn).rank("webull_chain", AT, value)
        assert out["atm_iv_rank"] is None and out["why"], value
        assert out["atm_iv_prior_n"] is None, "no ATM IV today: the earlier sessions were not even counted"


def test_the_iv_rank_used_the_utc_date_in_the_evening(conn):
    """A row stamped 02:30 UTC on 24 Nov is 21:30 ET on 23 Nov: today's. It must not be an 'earlier session' of a
    decision made at 21:35 ET on 23 Nov, and the 22 Nov row at the same clock must be."""
    _row(conn, dt.datetime(2026, 11, 23, 21, 30, tzinfo=ET), 0.99)        # UTC date 24 Nov, Eastern date 23 Nov
    _row(conn, dt.datetime(2026, 11, 20, 21, 30, tzinfo=ET), 0.40)
    out = EntryIvHistory(conn).rank("webull_chain", dt.datetime(2026, 11, 23, 21, 35, tzinfo=ET), 0.50)
    assert out["atm_iv_prior_n"] == 1 and out["atm_iv_prior_max"] == pytest.approx(0.40)


def test_the_iv_history_was_read_every_cycle(conn):
    """One read an Eastern date: a row added after the first rank is not seen by the second the same date, and is by the
    first rank of the next date."""
    _row(conn, _at(_day(1)), 0.40)
    history = EntryIvHistory(conn)
    assert history.rank("webull_chain", AT, 0.50)["atm_iv_prior_n"] == 1
    _row(conn, _at(_day(2)), 0.45)
    assert history.rank("webull_chain", AT + dt.timedelta(minutes=2), 0.50)["atm_iv_prior_n"] == 1
    _row(conn, _at(TODAY, 10, 5), 0.50)                                   # today's own row, written after the tick
    tomorrow = AT + dt.timedelta(days=1)
    assert history.rank("webull_chain", tomorrow, 0.50)["atm_iv_prior_n"] == 3        # today, and the two earlier ones


def test_a_failed_iv_history_read_raised_into_the_proposer(conn, caplog):
    """A table that cannot be read gives an unknown rank and a reason, never an exception; one log line for the cause, and
    no new try inside the retry delay."""
    history = EntryIvHistory(conn)
    conn.execute("DROP TABLE chain_summary")
    conn.commit()
    with caplog.at_level(logging.WARNING):
        first = history.rank("webull_chain", AT, 0.50)
        second = history.rank("webull_chain", AT + dt.timedelta(seconds=10), 0.50)
    assert first["atm_iv_rank"] is None and "could not be read" in first["why"]
    assert second["atm_iv_rank"] is None and "could not be read" in second["why"]
    assert first["atm_iv_prior_n"] is None and second["atm_iv_prior_n"] is None, "an unread history has no count: unknown, not 0"
    assert len([r for r in caplog.records if "ATM IV could not be read" in r.getMessage()]) == 1
    # after the delay it tries again, and now succeeds
    conn.execute("CREATE TABLE chain_summary (snapshot_key TEXT, snapshot_ts TEXT, source TEXT, atm_iv REAL)")
    later = AT + dt.timedelta(seconds=RETRY_AFTER_S + 1)
    conn.execute("INSERT INTO chain_summary VALUES (?,?,?,?)",
                 ("k", _at(_day(1), later.hour, later.minute).astimezone(dt.UTC).isoformat(), "webull_chain", 0.40))
    conn.commit()
    assert history.rank("webull_chain", later, 0.50)["atm_iv_prior_n"] == 1


def test_a_missing_connection_raised(conn):
    out = EntryIvHistory(None).rank("webull_chain", AT, 0.5)
    assert out["atm_iv_rank"] is None and "no ledger connection" in out["why"] and out["atm_iv_prior_n"] is None


def test_a_naive_clock_raised_into_the_proposer(conn):
    out = EntryIvHistory(conn).rank("webull_chain", dt.datetime(2026, 11, 23, 10, 4), 0.5)
    assert out["atm_iv_rank"] is None and out["why"] and out["atm_iv_prior_n"] is None


def test_a_bad_row_stopped_the_history(conn):
    """A stamp that is not a time, a naive stamp and an IV of zero are skipped; the good rows still rank."""
    _row(conn, _at(_day(1)), 0.40)
    conn.execute("INSERT INTO chain_summary (snapshot_key, snapshot_ts, source, spot, contracts_seen, contracts_usable, "
                 "atm_iv, data_age_s, recorded_at) VALUES ('bad1','not a time','webull_chain',1,1,1,0.5,1,'x')")
    conn.execute("INSERT INTO chain_summary (snapshot_key, snapshot_ts, source, spot, contracts_seen, contracts_usable, "
                 "atm_iv, data_age_s, recorded_at) VALUES ('bad2','2026-11-19T10:04:00','webull_chain',1,1,1,0.5,1,'x')")
    _row(conn, _at(_day(3)), 0.0, key="zero-iv")
    conn.commit()
    out = EntryIvHistory(conn).rank("webull_chain", AT, 0.50)
    assert out["atm_iv_prior_n"] == 1 and out["atm_iv_rank"] == 1.0


# ---------------------------------------------------------------------------------- the bound on the shared lock


class _CountingConn:
    """The shared connection as the history sees it, counting every ``execute`` (a C connection cannot be patched)."""

    def __init__(self, inner):
        self.inner, self.statements = inner, []

    def execute(self, sql, params=()):
        self.statements.append((sql, params))
        return self.inner.execute(sql, params)


def _hold(lock, seconds):
    """Hold ``lock`` in another thread for ``seconds``; returns once it is held."""
    held = threading.Event()

    def run():
        with lock:
            held.set()
            time.sleep(seconds)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    assert held.wait(2.0)
    return thread


def test_the_iv_history_waited_on_the_write_lock_inside_the_order_window(conn):
    """The one daily read took the shared write lock with no bound: a page panel that held it for 2 s delayed the buy by 2 s.
    Now the wait is :data:`LOCK_WAIT_S`, a miss is an unknown rank with a reason and no count, and nothing is read from the
    ledger until :data:`BUSY_RETRY_AFTER_S` seconds have passed on the cycle's clock."""
    _row(conn, _at(_day(1)), 0.40)
    lock = threading.RLock()
    counting = _CountingConn(conn)
    history = EntryIvHistory(counting, lock)
    holder = _hold(lock, 2.0)
    started = time.perf_counter()
    out = history.rank("webull_chain", AT, 0.50)
    waited = time.perf_counter() - started
    assert waited < LOCK_WAIT_S + 0.4, f"rank() waited {waited:.2f} s on a lock held for 2 s"
    assert out["atm_iv_rank"] is None and out["atm_iv_prior_n"] is None and "write lock was busy" in out["why"]
    assert counting.statements == [], "the ledger was read without the lock"
    # inside the busy hold-off nothing is tried, even once the lock is free
    holder.join()
    again = history.rank("webull_chain", AT + dt.timedelta(seconds=BUSY_RETRY_AFTER_S - 1), 0.50)
    assert again["atm_iv_rank"] is None and counting.statements == []
    # after it, the next call loads
    later = AT + dt.timedelta(seconds=BUSY_RETRY_AFTER_S + 1)
    _row(conn, _at(_day(2), later.hour, later.minute), 0.45)
    ok = history.rank("webull_chain", later, 0.50)
    assert ok["atm_iv_prior_n"] == 2 and len(counting.statements) == 1     # day 1 (10:04) and day 2 (10:05) are both near 10:05
    assert BUSY_RETRY_AFTER_S < RETRY_AFTER_S, "a busy lock is not a broken table: it is tried again sooner"


def test_a_lock_held_by_the_caller_was_waited_for(conn):
    """The loop thread itself may hold the RLock (a re-entrant acquire must succeed at once, not time out)."""
    _row(conn, _at(_day(1)), 0.40)
    lock = threading.RLock()
    history = EntryIvHistory(conn, lock)
    with lock:
        started = time.perf_counter()
        out = history.rank("webull_chain", AT, 0.50)
    assert out["atm_iv_prior_n"] == 1 and time.perf_counter() - started < LOCK_WAIT_S


def test_the_lock_was_not_released_after_the_read(conn):
    _row(conn, _at(_day(1)), 0.40)
    lock = threading.RLock()
    history = EntryIvHistory(conn, lock)
    history.rank("webull_chain", AT, 0.50)
    got = []
    thread = threading.Thread(target=lambda: got.append(lock.acquire(timeout=1.0)), daemon=True)
    thread.start()
    thread.join(2.0)
    assert got == [True], "the history kept the write lock after its read"
    # and after a failed read too
    conn.execute("DROP TABLE chain_summary")
    conn.commit()
    failing = EntryIvHistory(conn, lock)
    failing.rank("webull_chain", AT, 0.50)
    got.clear()
    thread = threading.Thread(target=lambda: got.append(lock.acquire(timeout=1.0)), daemon=True)
    thread.start()
    thread.join(2.0)
    assert got == [True], "a failed read left the write lock held"


def test_a_failed_read_was_retried_inside_the_hold_off_asserted_on_calls(conn):
    """The log line is deduplicated by cause, so a log count proves nothing: count the statements sent to the ledger.
    Ten cycles inside the 300 s hold-off send one statement; a try after it sends the second."""
    counting = _CountingConn(conn)
    history = EntryIvHistory(counting)
    conn.execute("DROP TABLE chain_summary")
    conn.commit()
    for n in range(10):
        out = history.rank("webull_chain", AT + dt.timedelta(seconds=25 * n), 0.50)
        assert out["atm_iv_rank"] is None and out["atm_iv_prior_n"] is None
    assert len(counting.statements) == 1, "a table that cannot be read was read again inside the hold-off"
    history.rank("webull_chain", AT + dt.timedelta(seconds=RETRY_AFTER_S + 1), 0.50)
    assert len(counting.statements) == 2


def test_the_history_read_every_source_and_every_row_since_september(conn):
    """The read is limited to the book's own source and to :data:`LOOKBACK_DAYS` days, by SQL (a ranked source is one source):
    other sources' rows and rows older than the window are never fetched."""
    for n in range(1, 4):
        _row(conn, _at(_day(n)), 0.40 + n / 100)
    _row(conn, _at(_day(2)), 0.99, source="cboe_delayed")
    old = _at(TODAY - dt.timedelta(days=LOOKBACK_DAYS + 30))
    _row(conn, old, 0.11)
    counting = _CountingConn(conn)
    history = EntryIvHistory(counting)
    out = history.rank("webull_chain", AT, 0.50)
    assert out["atm_iv_prior_n"] == 3 and out["atm_iv_prior_min"] == pytest.approx(0.41)
    (sql, params), = counting.statements
    assert "source = ?" in sql and "webull_chain" in params
    fetched = conn.execute(sql, params).fetchall()
    assert len(fetched) == 3 and {r[1] for r in fetched} == {"webull_chain"}, fetched
    assert all(r[0] > old.astimezone(dt.UTC).isoformat() for r in fetched)


def test_the_history_of_one_source_answered_for_another(conn):
    """One read an Eastern date AND source: the same source asked again the same day sends no statement; a second source asked
    later in the day reads its own rows (and answers from them)."""
    _row(conn, _at(_day(1)), 0.40)
    _row(conn, _at(_day(1)), 0.80, source="cboe_delayed")
    counting = _CountingConn(conn)
    history = EntryIvHistory(counting)
    assert history.rank("webull_chain", AT, 0.50)["atm_iv_prior_max"] == pytest.approx(0.40)
    assert history.rank("webull_chain", AT + dt.timedelta(minutes=1), 0.51)["atm_iv_prior_max"] == pytest.approx(0.40)
    assert len(counting.statements) == 1, "the same source, the same date, was read twice"
    assert history.rank("cboe_delayed", AT, 0.50)["atm_iv_prior_max"] == pytest.approx(0.80)
    assert len(counting.statements) == 2
