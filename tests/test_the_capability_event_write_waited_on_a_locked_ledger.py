"""The capability-level write waited the ledger's whole patience, every cycle (IS-2-FOLLOW).

From the IS-2 Opus review (``docs/audit/fix-IS-2-opus-review.md``, concerns 1
and 2): ``record_capability_event`` took the plain ``write_lock()`` and the
connection's 5-second busy timeout, so while another connection held the
ledger's write lock each attempt cost about **5.3 s**, and because a failed
write leaves the caller's key unset it **retried every cycle**, logging a
WARNING each time (about 1,440 lines a day). It runs after the tick, so no order
was delayed and the live log has never shown "database is locked" -- which is
why this is a follow-up and not a blocker -- but a display write should not be
able to eat a fifth of the cycle's budget.

The fix is the pattern EA-2-FOLLOW-1 already uses for the exit-arm writes
(``Engine._exit_arms_flush``): inside the lock, read the connection's busy
timeout, cut it to 0.10 s, write, and put the old value back in a ``finally``;
and log the first failure at WARNING and later ones at DEBUG, once per process,
reset by a success.

The return contract is unchanged: True on inserted or already-there, False only
on an error, never raises.
"""
import datetime as dt
import logging
import sqlite3
import time

import pytest

from tbot.storage import health_log
from tbot.storage.db import connect, migrate
from tbot.storage.health_log import record_capability_event

AT = dt.datetime(2026, 9, 18, 14, 0, tzinfo=dt.UTC)
MINUTE = dt.timedelta(minutes=1)
ORIGINAL_PATIENCE_MS = 5000          # what `connect` sets
HEALTH_LOG = "tbot.storage.health_log"


@pytest.fixture()
def ledger(tmp_path):
    path = tmp_path / "t.sqlite3"
    conn = connect(path)
    migrate(conn)
    yield conn, path
    conn.close()


@pytest.fixture(autouse=True)
def fresh_failure_flag(monkeypatch):
    """The once-per-process flag is module state; every test starts un-warned."""
    monkeypatch.setattr(health_log, "_capability_failure_logged", False,
                        raising=False)


def patience(conn) -> int:
    return int(conn.execute("PRAGMA busy_timeout").fetchone()[0])


class Spy:
    """Forwards to a real connection and records what ``busy_timeout`` was at the
    instant each INSERT ran -- the value the write actually waited under."""

    def __init__(self, real):
        self.real = real
        self.patience_during_insert: list[int] = []

    def execute(self, sql, params=()):
        if sql.lstrip().upper().startswith("INSERT"):
            self.patience_during_insert.append(patience(self.real))
        return self.real.execute(sql, params)


def hold_the_write_lock(path):
    """A second connection that holds the ledger's write lock, as a second
    process (a blue-green overlap, a backup) would."""
    other = sqlite3.connect(str(path), isolation_level=None)
    other.execute("BEGIN IMMEDIATE")
    return other


# ---------------------------------------------------------- the bounded wait
def test_the_capability_write_waited_five_seconds_on_a_locked_ledger(ledger):
    """The measurement itself: 5.31-5.34 s on 6 of 6 cycles in the review. With
    the wait cut to 0.10 s the call returns False in a fraction of a second.
    (The bound is generous because a loaded machine stretches a sleep; the
    defect it guards is 5 s.)"""
    conn, path = ledger
    other = hold_the_write_lock(path)
    try:
        began = time.monotonic()
        ok = record_capability_event(conn, AT, "L4", "all sources healthy")
        took = time.monotonic() - began
    finally:
        other.execute("ROLLBACK")
        other.close()

    assert ok is False, "a write that could not be made must say so"
    assert took < 3.0, (
        f"the capability write waited {took:.2f}s on a locked ledger; it "
        "inherited the connection's 5 s patience instead of its own 0.10 s")


def test_the_capability_write_ran_under_the_connections_full_patience(ledger):
    """Deterministic form of the test above: the busy timeout in force at the
    instant of the INSERT is 100 ms, not the 5000 the connection carries."""
    conn, _ = ledger
    assert patience(conn) == ORIGINAL_PATIENCE_MS
    spy = Spy(conn)

    assert record_capability_event(spy, AT, "L4", "ok") is True

    assert spy.patience_during_insert == [100], spy.patience_during_insert


def test_a_locked_ledger_does_not_raise_into_the_cycle(ledger):
    conn, path = ledger
    other = hold_the_write_lock(path)
    try:
        assert record_capability_event(conn, AT, "L4", "ok") is False
    finally:
        other.execute("ROLLBACK")
        other.close()


def test_the_write_is_made_once_the_lock_is_released(ledger):
    """The key stays unset on a failure so the next cycle retries: the retry
    must work, and the row must be written exactly once."""
    conn, path = ledger
    other = hold_the_write_lock(path)
    try:
        assert record_capability_event(conn, AT, "L4", "ok") is False
    finally:
        other.execute("ROLLBACK")
        other.close()

    assert record_capability_event(conn, AT, "L4", "ok") is True
    assert record_capability_event(conn, AT, "L4", "ok") is True    # retry
    assert conn.execute("SELECT COUNT(*) FROM capability_event").fetchone()[0] == 1


# ------------------------------------------------- the patience is put back
def test_the_busy_timeout_stayed_lowered_after_a_capability_write(ledger):
    """The connection is shared with the trading loop's own ledger writes, which
    rely on the 5 s patience. Lowering it for a display write and not putting
    it back would make every later write give up after 0.10 s."""
    conn, _ = ledger

    assert record_capability_event(conn, AT, "L4", "ok") is True

    assert patience(conn) == ORIGINAL_PATIENCE_MS, (
        f"busy_timeout left at {patience(conn)} ms after a successful write")


def test_the_busy_timeout_stayed_lowered_after_a_locked_write(ledger):
    conn, path = ledger
    other = hold_the_write_lock(path)
    try:
        assert record_capability_event(conn, AT, "L4", "ok") is False
    finally:
        other.execute("ROLLBACK")
        other.close()

    assert patience(conn) == ORIGINAL_PATIENCE_MS, (
        f"busy_timeout left at {patience(conn)} ms after a failed write")


def test_the_busy_timeout_stayed_lowered_after_a_refused_row(ledger):
    """A row the table's CHECK refuses raises inside the write; the patience
    still has to come back."""
    conn, _ = ledger

    assert record_capability_event(conn, AT, "L9", "not a level") is False

    assert patience(conn) == ORIGINAL_PATIENCE_MS


def test_a_patience_that_was_not_the_default_is_the_one_put_back(ledger):
    """What is restored is what was read, not a constant: another caller may have
    set its own."""
    conn, _ = ledger
    conn.execute("PRAGMA busy_timeout = 1234")

    assert record_capability_event(conn, AT, "L4", "ok") is True

    assert patience(conn) == 1234


# ---------------------------------------------------- the log volume
def capability_lines(caplog):
    return [r for r in caplog.records if r.name == HEALTH_LOG
            and "capability level not recorded" in r.getMessage()]


def test_a_locked_ledger_filled_the_log_with_a_warning_every_cycle(ledger, caplog):
    """About 1,440 WARNING lines a day while the ledger stayed locked. The first
    failure is a WARNING; the same failure again is DEBUG."""
    conn, path = ledger
    other = hold_the_write_lock(path)
    try:
        with caplog.at_level(logging.DEBUG, logger=HEALTH_LOG):
            for i in range(5):
                assert record_capability_event(conn, AT + i * MINUTE,
                                               "L4", "ok") is False
    finally:
        other.execute("ROLLBACK")
        other.close()

    levels = [r.levelno for r in capability_lines(caplog)]
    assert levels == [logging.WARNING] + [logging.DEBUG] * 4, levels


def test_the_first_failure_after_a_success_warns_again(ledger, caplog):
    """The flag is reset by a later success, so a new outage is announced
    rather than lost behind the first one."""
    conn, path = ledger
    with caplog.at_level(logging.DEBUG, logger=HEALTH_LOG):
        for episode in range(2):
            other = hold_the_write_lock(path)
            try:
                for i in range(3):
                    assert record_capability_event(
                        conn, AT + (episode * 10 + i) * MINUTE, "L4", "ok") is False
            finally:
                other.execute("ROLLBACK")
                other.close()
            assert record_capability_event(
                conn, AT + (episode * 10 + 5) * MINUTE, "L4", "ok") is True

    levels = [r.levelno for r in capability_lines(caplog)]
    assert levels == ([logging.WARNING, logging.DEBUG, logging.DEBUG] * 2), levels


def test_an_already_recorded_row_does_not_reset_the_failure_flag_into_noise(
        ledger, caplog):
    """A retried cycle finds its row already there and returns True: that is a
    success and resets the flag, and it must not log anything."""
    conn, _ = ledger
    with caplog.at_level(logging.DEBUG, logger=HEALTH_LOG):
        assert record_capability_event(conn, AT, "L4", "ok") is True
        assert record_capability_event(conn, AT, "L4", "ok") is True
    assert capability_lines(caplog) == []


def test_a_naive_timestamp_is_still_an_error_and_still_returns_false(ledger):
    """The aware-timestamps rule survives the rewrite of the write."""
    conn, _ = ledger
    assert record_capability_event(conn, dt.datetime(2026, 9, 18, 14, 0),
                                   "L4", "ok") is False
    assert conn.execute("SELECT COUNT(*) FROM capability_event").fetchone()[0] == 0
