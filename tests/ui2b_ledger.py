"""Ledger builders for the UI-2b reader tests (not collected: no ``test_`` prefix).

Real round trips through the real order writer, and real ``exit_shadow`` rows
through the real shadow writers (``record_exit_shadow_verdict``,
``price_exit_shadow_verdict``, ``resolve_exit_shadow_verdict``) -- the same calls
``Engine._exit_arms_apply`` makes -- so the reader is tested against what the
writer produces and not against a hand-made dictionary.
"""
from __future__ import annotations

import datetime as dt

from tbot.market_calendar import ET
from tbot.storage.exit_shadow import (
    price_exit_shadow_verdict,
    record_exit_shadow_ineligible,
    record_exit_shadow_verdict,
    resolve_exit_shadow_verdict,
)
from tbot.storage.trades import record_order, record_rejection
from tests.postmortem_wiring_support import other_contract
from tests.test_a_venue_discovered_fill_has_no_limit_so_its_residual_is_not_zero import order


def et(hour: int, minute: int = 0, day: int = 28, second: int = 0) -> dt.datetime:
    """A Eastern instant on Sep 2026 (the 28th is a Monday)."""
    return dt.datetime(2026, 9, day, hour, minute, second, tzinfo=ET)


def trip(conn, i: int, *, bought: dt.datetime, sold: dt.datetime, buy: float = 1.00,
         sell: float = 0.80, venue: str = "webull") -> str:
    """One round trip of one contract on contract number ``i`` (its own position,
    so first-in-first-out cannot pair across trips). Fees are the fixture's $0.05
    a fill. Returns the OCC symbol."""
    occ = other_contract(i)
    record_order(conn, order(f"e{i}", qty=1, price=buy, limit=1.0, venue=venue,
                             at=bought, occ=occ))
    record_order(conn, order(f"x{i}", qty=-1, price=sell, limit=0.5, venue=venue,
                             at=sold, occ=occ))
    return occ


def fire(conn, occ: str, bought: dt.datetime, rule: str, *, signal: dt.datetime,
         bid: float | None, nxt_at: dt.datetime | None = None, nxt_bid: float | None = None,
         sold: dt.datetime | None = None, venue: str = "webull", cost: float = 1.00,
         reason: str = "time") -> None:
    """What the engine writes when an arm fires on a lot: the verdict, its price at
    the next observation, and the resolution when the lot closes. ``recorded_at`` is
    set to the signal instant, as the engine's own write time would be."""
    assert record_exit_shadow_verdict(
        conn, venue=venue, occ_symbol=occ, opened_at=bought, rule=rule, bar_ts=bought,
        signal_at=signal, avg_cost=cost, qty=1, bid_at_signal=bid)
    if nxt_at is not None:
        assert price_exit_shadow_verdict(
            conn, venue=venue, occ_symbol=occ, opened_at=bought, rule=rule, bar_ts=bought,
            would_exit_at=nxt_at, would_exit_price=nxt_bid)
    if sold is not None:
        assert resolve_exit_shadow_verdict(
            conn, venue=venue, occ_symbol=occ, opened_at=bought, rule=rule, bar_ts=bought,
            resolved_at=sold, exit_reason=reason)
    conn.execute("UPDATE exit_shadow SET recorded_at = ? WHERE occ_symbol = ? AND rule = ?",
                 (signal.isoformat(), occ, rule))
    conn.commit()


def marker(conn, occ: str, bought: dt.datetime, rule: str, *, at: dt.datetime,
           venue: str = "webull", cost: float = 1.00) -> None:
    """The row an arm writes for a lot opened before this process started."""
    assert record_exit_shadow_ineligible(
        conn, venue=venue, occ_symbol=occ, opened_at=bought, rule=rule, recorded_for=at,
        avg_cost=cost, qty=1)
    conn.execute("UPDATE exit_shadow SET recorded_at = ? WHERE occ_symbol = ? AND rule = ?",
                 (at.isoformat(), occ, rule))
    conn.commit()


def outage(conn, start: dt.datetime, minutes: int = 30) -> None:
    """A degraded window: the desk wanted out and could not, once a minute."""
    for k in range(minutes):
        record_rejection(conn, as_of=(start + dt.timedelta(minutes=k)).astimezone(dt.UTC),
                         rule_code="NO_CANDIDATE",
                         detail=f"EXIT NOT SENT: TSLA has had its exit held back #{k}")
