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
