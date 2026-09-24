"""One naive shadow row froze every resolution.

``resolve_due`` opened with ``min(p.resolve_after for p in pending)`` and
``max(...)``. One naive ``resolve_after`` among aware ones makes both raise
``TypeError: can't compare offset-naive and offset-aware datetimes`` BEFORE the
loop, on every cycle: ``app.py`` logged "resolution failed" and from then on no
pending prediction was ever scored. One bad row froze the whole record, while
the function's docstring said it never raises and the naive/aware guards
further down (``_book_has_passed``, the ``waited`` clock) could never be
reached.

W4-13 (db93cdf) since made ``pending_predictions`` leave a naive row pending,
so the store no longer hands one over. That closes the path through the store
and it does not make ``resolve_due`` keep its own contract: whatever the list
it is given, one row it cannot place must not stop it scoring the rest. It now
sets such a row aside, logged and left pending -- never guessed into UTC --
and scores every other one.

MEASURED read-only on the live store 2026-09-23: 0 of 145 rows naive. Latent,
so no number on the real record moves.
"""
from __future__ import annotations

import dataclasses
import datetime as dt

import pytest

from tbot.learning import shadow as shadow_loop
from tbot.market_calendar import ET
from tbot.storage import shadow as shadow_db
from tbot.storage.db import connect, migrate

CYCLE = dt.datetime(2026, 9, 22, 10, 0, tzinfo=ET)
DUE = CYCLE + dt.timedelta(hours=2)
NOW = DUE + dt.timedelta(seconds=shadow_loop.LATE_BOOK_GRACE_S + 60)


@pytest.fixture()
def conn():
    c = connect(":memory:")
    migrate(c)
    yield c
    c.close()


def _record(conn, occ: str) -> None:
    assert shadow_db.record_shadow_candidate(
        conn, cycle_at=CYCLE, market_date=CYCLE.date(), rank=1,
        occ_symbol=occ, root="TSLA", right="C", strike=400.0,
        expiry=dt.date(2026, 9, 25), dte=3, entry_price=1.20, bid=1.10,
        ask=1.30, mid=1.20, delta=0.3, gamma=0.01, theta=-0.5, vega=0.1,
        iv=0.5, spot=400.0, spot_source="t", signal="opening_drive",
        confidence=0.55, hold_hours=2.0, risk_allowed=True,
        refusing_rule=None, quantity=1, resolve_after=DUE)


def _resolved(conn) -> dict[str, int]:
    return dict(conn.execute(
        "SELECT occ_symbol, resolved FROM shadow_prediction").fetchall())


def test_a_naive_pending_row_does_not_stop_the_aware_ones_being_scored(
        conn, tmp_path, monkeypatch):
    """The audit's probe, at the function that owns the contract: one aware
    row and one naive row handed to the resolver together."""
    _record(conn, "AWARE")
    _record(conn, "NAIVE")
    real = shadow_db.pending_predictions

    def with_a_naive_row(c, now, **kw):
        rows = real(c, now, **kw)
        return [dataclasses.replace(r, resolve_after=r.resolve_after.replace(
                    tzinfo=None)) if r.occ_symbol == "NAIVE" else r
                for r in rows]

    monkeypatch.setattr(shadow_db, "pending_predictions", with_a_naive_row)
    for _ in range(2):                          # every cycle, not just once
        summary = shadow_loop.resolve_due(conn, str(tmp_path), now=NOW)
    assert _resolved(conn) == {"AWARE": 1, "NAIVE": 0}, (
        "one naive row raised before the loop and no prediction was scored")
    assert summary.resolved == 0                # the aware one went on pass 1


def test_a_row_with_no_resolve_after_is_set_aside_not_raised_on(
        conn, tmp_path, monkeypatch):
    """``_parse_dt`` returns None for a stamp it cannot read; ``min`` over a
    None and a datetime raises the same way."""
    _record(conn, "AWARE")
    _record(conn, "BLANK")
    real = shadow_db.pending_predictions
    monkeypatch.setattr(
        shadow_db, "pending_predictions",
        lambda c, now, **kw: [dataclasses.replace(r, resolve_after=None)
                              if r.occ_symbol == "BLANK" else r
                              for r in real(c, now, **kw)])
    shadow_loop.resolve_due(conn, str(tmp_path), now=NOW)
    assert _resolved(conn) == {"AWARE": 1, "BLANK": 0}


def test_through_the_real_store_a_hand_edited_naive_row_stays_pending(
        conn, tmp_path):
    """The path production actually has: a naive stamp written by hand."""
    _record(conn, "AWARE")
    _record(conn, "NAIVE")
    conn.execute("UPDATE shadow_prediction SET resolve_after = ? "
                 "WHERE occ_symbol = 'NAIVE'",
                 (DUE.astimezone(dt.UTC).replace(tzinfo=None).isoformat(),))
    shadow_loop.resolve_due(conn, str(tmp_path), now=NOW)
    assert _resolved(conn) == {"AWARE": 1, "NAIVE": 0}


def test_requirement_zero_every_aware_row_is_still_scored(conn, tmp_path):
    _record(conn, "A1")
    _record(conn, "A2")
    summary = shadow_loop.resolve_due(conn, str(tmp_path), now=NOW)
    assert summary.resolved == 2 and summary.unknown == 2
    assert _resolved(conn) == {"A1": 1, "A2": 1}
