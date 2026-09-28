"""A promotion must not flip mid-session on a re-evaluation.

DESIGN-real-money-switch.md sec 3.5: "The first verdict of a date is FROZEN
for that date, and a restart re-reads it." A path's fingerprint can change
mid-day -- a restart with a changed `.env`, a rewritten calibration file --
and if `load_promotion_verdict` read back whichever row was newest, a path
that was READY at 09:30 could silently become NOT READY at 14:00 on nothing
the account actually did, or the reverse: a path that failed at boot could
start trading mid-session on a re-evaluation nobody asked the operator about.

`storage.promotion` freezes on `(market_date, path)` by RECORDING ORDER
(`id ASC`, sec's own module docstring), never by `evaluated_at` newest-first
and never by fingerprint.
"""

from __future__ import annotations

import datetime as dt
import sqlite3

from tbot.research.readiness import Readiness
from tbot.storage import promotion as sp

MARKET_DATE = dt.date(2026, 9, 28)


def _ready(net: float = 100.0) -> Readiness:
    return Readiness(
        ready=True, trades=40, trading_days=20, win_rate=0.65,
        wilson_low=0.42, breakeven=0.40, net_after_costs=net,
        net_after_haircut=net - 20, max_drawdown=0.05, n_trials=16)


def _not_ready(reason: str = "net negative") -> Readiness:
    return Readiness(
        ready=False, trades=40, trading_days=20, win_rate=0.30,
        wilson_low=0.20, breakeven=0.40, net_after_costs=-50.0,
        net_after_haircut=-80.0, max_drawdown=0.4, n_trials=16,
        failures=[reason])


def test_a_promotion_flipped_mid_session():
    conn = sqlite3.connect(":memory:")
    morning = dt.datetime(2026, 9, 28, 13, 30, tzinfo=dt.UTC)   # 09:30 ET
    afternoon = dt.datetime(2026, 9, 28, 18, 0, tzinfo=dt.UTC)  # 14:00 ET

    assert sp.record_promotion_verdict(
        conn, market_date=MARKET_DATE, path="opening_drive",
        fingerprint="fp-morning", verdict=_ready(), independent_windows=32,
        evaluated_at=morning)

    # A restart mid-session picked up a changed calibration file, hashed to a
    # DIFFERENT fingerprint, and re-evaluated -- this time NOT ready. Without
    # freezing, this write would flip the desk's live promotion off with
    # nothing about the account having changed.
    assert sp.record_promotion_verdict(
        conn, market_date=MARKET_DATE, path="opening_drive",
        fingerprint="fp-afternoon", verdict=_not_ready(), independent_windows=5,
        evaluated_at=afternoon)

    record = sp.load_promotion_verdict(
        conn, market_date=MARKET_DATE, path="opening_drive")

    assert record is not None
    assert record.ready is True
    assert record.fingerprint == "fp-morning"
    assert record.independent_windows == 32


def test_a_promotion_flipped_mid_session_the_other_direction():
    """The same guarantee protects against the opposite mistake: a path that
    failed at boot must not start trading mid-session on a later, more
    favourable re-evaluation nobody asked the operator about."""
    conn = sqlite3.connect(":memory:")
    morning = dt.datetime(2026, 9, 28, 13, 30, tzinfo=dt.UTC)
    afternoon = dt.datetime(2026, 9, 28, 18, 0, tzinfo=dt.UTC)

    sp.record_promotion_verdict(
        conn, market_date=MARKET_DATE, path="momentum",
        fingerprint="fp-a", verdict=_not_ready(), independent_windows=10,
        evaluated_at=morning)
    sp.record_promotion_verdict(
        conn, market_date=MARKET_DATE, path="momentum",
        fingerprint="fp-b", verdict=_ready(), independent_windows=40,
        evaluated_at=afternoon)

    record = sp.load_promotion_verdict(
        conn, market_date=MARKET_DATE, path="momentum")
    assert record.ready is False
    assert record.fingerprint == "fp-a"


def test_a_retried_write_of_the_same_evidence_is_a_no_op():
    conn = sqlite3.connect(":memory:")
    at = dt.datetime(2026, 9, 28, 13, 30, tzinfo=dt.UTC)
    for _ in range(3):
        assert sp.record_promotion_verdict(
            conn, market_date=MARKET_DATE, path="opening_drive",
            fingerprint="fp-1", verdict=_ready(), independent_windows=32,
            evaluated_at=at)
    rows = conn.execute(
        "SELECT COUNT(*) FROM promotion_verdict").fetchone()[0]
    assert rows == 1


def test_a_read_before_any_write_is_none_not_an_invented_verdict():
    conn = sqlite3.connect(":memory:")
    assert sp.load_promotion_verdict(
        conn, market_date=MARKET_DATE, path="opening_drive") is None


def test_a_naive_evaluated_at_is_refused_not_guessed():
    conn = sqlite3.connect(":memory:")
    naive = dt.datetime(2026, 9, 28, 13, 30)
    ok = sp.record_promotion_verdict(
        conn, market_date=MARKET_DATE, path="opening_drive",
        fingerprint="fp-1", verdict=_ready(), evaluated_at=naive)
    assert ok is False
    assert sp.load_promotion_verdict(
        conn, market_date=MARKET_DATE, path="opening_drive") is None
