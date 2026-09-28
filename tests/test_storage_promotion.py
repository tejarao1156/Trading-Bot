"""Baseline coverage for `tbot.storage.promotion`.

The named-after-the-mistake regressions live in
`test_a_promotion_flipped_mid_session.py`. This file is the ordinary
round-trip and schema coverage.
"""

from __future__ import annotations

import datetime as dt
import sqlite3

from tbot.research.readiness import Readiness
from tbot.storage import promotion as sp

MARKET_DATE = dt.date(2026, 9, 28)


def _verdict() -> Readiness:
    return Readiness(
        ready=True, trades=40, trading_days=20, win_rate=0.65,
        wilson_low=0.42, breakeven=0.40, net_after_costs=103.95,
        net_after_haircut=50.0, max_drawdown=0.05, n_trials=16,
        notes=["a note"])


def test_ensure_schema_is_idempotent():
    conn = sqlite3.connect(":memory:")
    sp.ensure_schema(conn)
    sp.ensure_schema(conn)  # must not raise on a second call


def test_record_and_load_round_trips_every_field():
    conn = sqlite3.connect(":memory:")
    at = dt.datetime(2026, 9, 28, 13, 30, tzinfo=dt.UTC)
    verdict = _verdict()
    assert sp.record_promotion_verdict(
        conn, market_date=MARKET_DATE, path="opening_drive",
        fingerprint="fp-1", verdict=verdict, independent_windows=32,
        evaluated_at=at)

    record = sp.load_promotion_verdict(
        conn, market_date=MARKET_DATE, path="opening_drive")

    assert record.market_date == MARKET_DATE
    assert record.path == "opening_drive"
    assert record.fingerprint == "fp-1"
    assert record.ready is True
    assert record.trades == 40
    assert record.independent_windows == 32
    assert record.net_after_costs == 103.95
    assert record.failures == []
    assert record.notes == ["a note"]
    assert record.summary == verdict.summary()


def test_a_different_path_on_the_same_date_is_its_own_row():
    conn = sqlite3.connect(":memory:")
    at = dt.datetime(2026, 9, 28, 13, 30, tzinfo=dt.UTC)
    sp.record_promotion_verdict(
        conn, market_date=MARKET_DATE, path="opening_drive",
        fingerprint="fp-1", verdict=_verdict(), evaluated_at=at)
    sp.record_promotion_verdict(
        conn, market_date=MARKET_DATE, path="momentum",
        fingerprint="fp-2", verdict=_verdict(), evaluated_at=at)

    a = sp.load_promotion_verdict(conn, market_date=MARKET_DATE,
                                  path="opening_drive")
    b = sp.load_promotion_verdict(conn, market_date=MARKET_DATE,
                                  path="momentum")
    assert a.fingerprint == "fp-1"
    assert b.fingerprint == "fp-2"


def test_a_different_date_for_the_same_path_is_its_own_row():
    conn = sqlite3.connect(":memory:")
    at = dt.datetime(2026, 9, 28, 13, 30, tzinfo=dt.UTC)
    sp.record_promotion_verdict(
        conn, market_date=dt.date(2026, 9, 28), path="opening_drive",
        fingerprint="fp-1", verdict=_verdict(), evaluated_at=at)
    sp.record_promotion_verdict(
        conn, market_date=dt.date(2026, 9, 29), path="opening_drive",
        fingerprint="fp-2", verdict=_verdict(), evaluated_at=at)

    a = sp.load_promotion_verdict(conn, market_date=dt.date(2026, 9, 28),
                                  path="opening_drive")
    b = sp.load_promotion_verdict(conn, market_date=dt.date(2026, 9, 29),
                                  path="opening_drive")
    assert a.fingerprint == "fp-1"
    assert b.fingerprint == "fp-2"


def test_a_write_against_a_broken_connection_is_reported_not_raised():
    conn = sqlite3.connect(":memory:")
    conn.close()
    ok = sp.record_promotion_verdict(
        conn, market_date=MARKET_DATE, path="opening_drive",
        fingerprint="fp-1", verdict=_verdict(),
        evaluated_at=dt.datetime(2026, 9, 28, 13, 30, tzinfo=dt.UTC))
    assert ok is False


def test_a_read_against_a_broken_connection_is_none_not_raised():
    conn = sqlite3.connect(":memory:")
    conn.close()
    assert sp.load_promotion_verdict(
        conn, market_date=MARKET_DATE, path="opening_drive") is None


# --------------------------------------------------------------------------
# Round-2 review, N4: a plain (non-autocommit) file connection must not lose
# a written row silently. The suite's other tests all use `sqlite3.connect
# (":memory:")` with the DEFAULT isolation level (`""`, an implicit
# transaction) too -- but ":memory:" dies with the connection either way, so
# none of them can tell "committed" from "never flushed" apart. This test
# uses a real file and a SECOND, independent connection to read it back,
# which only sees a committed write.
# --------------------------------------------------------------------------

def test_record_promotion_verdict_commits_on_a_non_autocommit_connection(tmp_path):
    """Mistake this guards: `storage.db.connect` opens with
    `isolation_level=None` (autocommit), so a missing `conn.commit()` here
    was invisible against every connection this module was ever tested with.
    A caller that instead hands in a plain `sqlite3.connect(path)` file
    connection -- the default isolation level, an implicit transaction --
    would have the row silently discarded the moment the writer's connection
    closed, indistinguishable from "recorded" until the next boot found no
    verdict at all.
    """
    db_path = tmp_path / "promotion.sqlite3"
    writer = sqlite3.connect(str(db_path))  # DEFAULT isolation level, on purpose
    assert sp.record_promotion_verdict(
        writer, market_date=MARKET_DATE, path="opening_drive",
        fingerprint="fp-1", verdict=_verdict(), independent_windows=32,
        evaluated_at=dt.datetime(2026, 9, 28, 13, 30, tzinfo=dt.UTC))
    writer.close()  # no explicit commit call from the test itself

    reader = sqlite3.connect(str(db_path))
    record = sp.load_promotion_verdict(
        reader, market_date=MARKET_DATE, path="opening_drive")
    reader.close()

    assert record is not None, (
        "the row was not committed before the writer's connection closed")
    assert record.fingerprint == "fp-1"
    assert record.independent_windows == 32


# --------------------------------------------------------------------------
# fingerprint_first_seen (B1: a per-path evidence cutoff must survive a
# restart, never be re-derived from "today").
# --------------------------------------------------------------------------

def test_fingerprint_first_seen_returns_the_earliest_recorded_date():
    conn = sqlite3.connect(":memory:")
    sp.record_promotion_verdict(
        conn, market_date=dt.date(2026, 3, 1), path="opening_drive",
        fingerprint="fp-b", verdict=_verdict(),
        evaluated_at=dt.datetime(2026, 3, 1, 13, 30, tzinfo=dt.UTC))
    sp.record_promotion_verdict(
        conn, market_date=dt.date(2026, 3, 2), path="opening_drive",
        fingerprint="fp-b", verdict=_verdict(),
        evaluated_at=dt.datetime(2026, 3, 2, 13, 30, tzinfo=dt.UTC))

    assert sp.fingerprint_first_seen(
        conn, path="opening_drive", fingerprint="fp-b") == dt.date(2026, 3, 1)


def test_fingerprint_first_seen_does_not_move_forward_on_a_restart():
    """The property that actually matters: re-recording the SAME fingerprint
    on a later date (what a restart that changes nothing does) must not move
    the first-seen date forward -- it is read back from what was already
    written, never re-derived from "today".
    """
    conn = sqlite3.connect(":memory:")
    sp.record_promotion_verdict(
        conn, market_date=dt.date(2026, 3, 1), path="opening_drive",
        fingerprint="fp-b", verdict=_verdict(),
        evaluated_at=dt.datetime(2026, 3, 1, 13, 30, tzinfo=dt.UTC))
    before_restart = sp.fingerprint_first_seen(
        conn, path="opening_drive", fingerprint="fp-b")

    # A restart, days later, re-evaluates the SAME evidence to the SAME
    # fingerprint and records a new day's row for it (idempotent per date).
    sp.record_promotion_verdict(
        conn, market_date=dt.date(2026, 3, 10), path="opening_drive",
        fingerprint="fp-b", verdict=_verdict(),
        evaluated_at=dt.datetime(2026, 3, 10, 13, 30, tzinfo=dt.UTC))
    after_restart = sp.fingerprint_first_seen(
        conn, path="opening_drive", fingerprint="fp-b")

    assert after_restart == before_restart == dt.date(2026, 3, 1)


def test_fingerprint_first_seen_is_per_path_and_per_fingerprint():
    conn = sqlite3.connect(":memory:")
    sp.record_promotion_verdict(
        conn, market_date=dt.date(2026, 3, 1), path="opening_drive",
        fingerprint="fp-a", verdict=_verdict(),
        evaluated_at=dt.datetime(2026, 3, 1, 13, 30, tzinfo=dt.UTC))
    sp.record_promotion_verdict(
        conn, market_date=dt.date(2026, 3, 5), path="opening_drive",
        fingerprint="fp-b", verdict=_verdict(),
        evaluated_at=dt.datetime(2026, 3, 5, 13, 30, tzinfo=dt.UTC))
    sp.record_promotion_verdict(
        conn, market_date=dt.date(2026, 2, 1), path="momentum",
        fingerprint="fp-a", verdict=_verdict(),
        evaluated_at=dt.datetime(2026, 2, 1, 13, 30, tzinfo=dt.UTC))

    assert sp.fingerprint_first_seen(
        conn, path="opening_drive", fingerprint="fp-a") == dt.date(2026, 3, 1)
    assert sp.fingerprint_first_seen(
        conn, path="opening_drive", fingerprint="fp-b") == dt.date(2026, 3, 5)
    assert sp.fingerprint_first_seen(
        conn, path="momentum", fingerprint="fp-a") == dt.date(2026, 2, 1)


def test_fingerprint_first_seen_returns_none_for_an_unseen_fingerprint():
    conn = sqlite3.connect(":memory:")
    assert sp.fingerprint_first_seen(
        conn, path="opening_drive", fingerprint="never-recorded") is None


def test_fingerprint_first_seen_against_a_broken_connection_is_none_not_raised():
    conn = sqlite3.connect(":memory:")
    conn.close()
    assert sp.fingerprint_first_seen(
        conn, path="opening_drive", fingerprint="fp-1") is None
