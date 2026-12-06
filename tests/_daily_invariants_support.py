"""Builders for the daily-invariant tests (INV-01, INV-03, INV-04; 25 Nov 2026): a ledger with the real schema and the rows each
check reads. Nothing here touches the live data folder. Every stamp is timezone-aware.

The rows are written the way the bot writes them: a lot is an ENTRY order (``meta.strategy = 'long_term'``) and its fill
(the view ``long_term_fills`` finds the lot through them), a held-lot cycle is a ``position_price_snapshot`` row keyed by the
lot's ``opened_at``, a stop sale is one ``order_events`` row whose ``meta`` says ``exit`` and ``long_term_stop``.
"""
from __future__ import annotations

import datetime as dt
import itertools
import json
from collections.abc import Iterable, Mapping
from typing import Any

from tbot.market_calendar import ET

DAY = dt.date(2026, 11, 24)                  # a Tuesday, a full session
OCC_A = "TSLA261218C00415000"
OCC_B = "TSLA261218P00350000"
_ORDER_NUMBERS = itertools.count(1)


def at(h: int, m: int, s: float = 0.0, *, day: dt.date = DAY) -> dt.datetime:
    whole = int(s)
    return dt.datetime(day.year, day.month, day.day, h, m, whole, round((s - whole) * 1e6), tzinfo=ET)


def _utc(when: dt.datetime) -> str:
    return when.astimezone(dt.UTC).isoformat()


def contract(conn, occ: str) -> int:
    conn.execute(
        "INSERT OR IGNORE INTO option_contract (occ_symbol, underlying, expiry, strike, right, root_symbol, first_seen, last_seen) "
        "VALUES (?, 'TSLA', '2026-12-18', 400.0, ?, 'TSLA', '2026-11-01', '2026-11-01')", (occ, "C" if "C0" in occ else "P"))
    return int(conn.execute("SELECT contract_id FROM option_contract WHERE occ_symbol = ?", (occ,)).fetchone()[0])


def _event(conn, order_id: str, seq: int, event_type: str, payload: Mapping[str, Any], when: dt.datetime,
           venue: str | None) -> None:
    conn.execute(
        "INSERT INTO order_events (order_id, seq, event_type, payload_json, occurred_at, recorded_at, idempotency_key, venue) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (order_id, seq, event_type, json.dumps(payload), _utc(when), _utc(when), f"{order_id}:{seq}", venue))


def lot(conn, occ: str, opened: dt.datetime, *, price: float = 8.0, order_id: str | None = None,
        stamp: str | None = None, venue: str = "webull", complete: bool = True, strategy: str | None = "long_term") -> str:
    """A ``long_term`` lot: its entry order and its fill, so that ``long_term_fills`` names it. ``stamp`` overrides the text of
    ``fill.filled_at`` (a lot whose stamp is written in another form). ``complete`` writes a full ``meta.long_term`` (the fields
    INV-04 asks for); ``False`` writes only a direction. ``strategy=None`` writes an entry order with no strategy tag (a lot the bot found
    at the venue): the view ``long_term_fills`` does not name it. Returns the lot's key text (``opened_at`` of its snapshots)."""
    order_id = order_id or f"entry-{next(_ORDER_NUMBERS)}"
    detail = good_long_term() if complete else {"direction": "up"}
    meta: dict[str, Any] = {"long_term": detail} if strategy is None else {"strategy": strategy, "long_term": detail}
    _event(conn, order_id, 0, "filled", {"quantity": 1, "limit_price": price, "venue": venue, "meta": meta}, opened, venue)
    text = stamp if stamp is not None else _utc(opened)
    conn.execute(
        "INSERT INTO fill (order_id, contract_id, qty, price, fees, filled_at, idempotency_key, venue) VALUES (?, ?, 1, ?, 0.65, ?, ?, ?)",
        (order_id, contract(conn, occ), price, text, f"fill:{order_id}", venue))
    return _utc(opened)


def snap(conn, occ: str, opened: dt.datetime, when: dt.datetime, *, bid: float | None = 8.0, age: float | None = 5.0,
         venue: str = "webull", key: str | None = None) -> None:
    """One held-lot cycle: what the exit stage saw for this lot at the cycle clock ``when``."""
    conn.execute(
        "INSERT INTO position_price_snapshot (cycle_at, venue, occ_symbol, opened_at, bid, ask, mark, quote_age_s, recorded_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (_utc(when), venue, occ, key if key is not None else _utc(opened), bid, None if bid is None else bid + 0.1,
         None if bid is None else bid + 0.05, age, _utc(when)))


def cycles(conn, occ: str, opened: dt.datetime, start: dt.datetime, ages: Iterable[float | None], *, step_s: float = 60.0,
           bid: float | None = 8.0, venue: str = "webull") -> list[dt.datetime]:
    """One cycle for each age, ``step_s`` apart from ``start``; returns the cycle clocks."""
    stamps = []
    for i, age in enumerate(ages):
        when = start + dt.timedelta(seconds=i * step_s)
        snap(conn, occ, opened, when, bid=bid, age=age, venue=venue)
        stamps.append(when)
    return stamps


def stop_order(conn, *, when: dt.datetime, event: str = "filled", reason: str = "long_term_stop", printed_bid: float | None = 8.0,
               limit: float = 7.85, fill_price: float | None = None, fill_delay_s: float | None = 8.0, occ: str = OCC_B,
               order_id: str | None = None, venue: str | None = "webull", with_fill: bool | None = None,
               paid: float | None = None) -> str:
    """One exit order, the way the ledger keeps it: a single event (its end) with ``meta.exit`` and ``meta.reason``; a filled one
    has a ``fill`` row stamped ``fill_delay_s`` after the cycle clock ``when`` (a negative delay is a fill stamped BEFORE the cycle
    clock: a host clock that runs fast)."""
    order_id = order_id or f"exit-{next(_ORDER_NUMBERS)}"
    detail = ("fresh printed bid" if paid is None else
              f"fresh printed bid ${printed_bid or 0:.2f} is -15.0% of the ${paid:.2f} paid, at or below the -15% stop")
    meta: dict[str, Any] = {"exit": True, "reason": reason, "detail": detail, "book": "webull_chain 3s measured",
                            "concession_ticks": 3}
    if printed_bid is not None:
        meta["printed_bid"] = printed_bid
    _event(conn, order_id, 0, event, {"quantity": 1, "limit_price": limit, "reject_reason": None, "venue": venue,
                                      "venue_order_id": f"v-{order_id}", "meta": meta}, when, venue)
    filled = event == "filled" if with_fill is None else with_fill
    if filled and fill_delay_s is not None:
        price = fill_price if fill_price is not None else (printed_bid if printed_bid is not None else limit)
        conn.execute(
            "INSERT INTO fill (order_id, contract_id, qty, price, fees, filled_at, idempotency_key, venue) VALUES (?, ?, -1, ?, 0.65, ?, ?, ?)",
            (order_id, contract(conn, occ), price, _utc(when + dt.timedelta(seconds=fill_delay_s)), f"fill:{order_id}", venue))
    return order_id


GOOD_RECORD: dict[str, Any] = {
    "v": 1, "at": "2026-11-24T09:34:53.678533-05:00", "basis": "chain_row",
    "tape": {"open_px": 383.89, "prev_close": 385.46, "gap": -0.004073, "minutes_since_open": 4.895},
    "needed": {"spot": 387.276, "method": "delta_gamma", "stop_fraction": 0.15},
    "iv": {"atm_iv": 0.52555, "source": "webull_chain", "atm_iv_rank": 0.76},
    "readings": {"drive": {"state": "veto"}, "macd_rsi": {"state": "out-of-window"}, "regime": {"momentum": "falling"},
                 "donchian": {"why": "not computed for an entry (it needs a held position's opened_at)"}},
}
GOOD_STAMP = "2026-11-24T14:34:58.577635+00:00"


def good_long_term(**changes: Any) -> dict[str, Any]:
    """``meta.long_term`` of a complete entry order of 24 Nov 2026; ``changes`` replace keys, and a value of ``...`` removes the key."""
    base: dict[str, Any] = {"direction": "up", "dte": 24, "why": "+0.59% from the 383.89 open clears the threshold",
                            "quote_age_s": 1.9, "quote_stamp": GOOD_STAMP, "carried": False, "book_tier": "warm",
                            "entry_record": json.loads(json.dumps(GOOD_RECORD))}
    for key, value in changes.items():
        if value is ...:
            base.pop(key, None)
        else:
            base[key] = value
    return base


def entry_order(conn, *, when: dt.datetime, long_term: Mapping[str, Any] | None, event: str = "filled", strategy: str | None = "long_term",
                order_id: str | None = None, venue: str | None = "webull", exit_: bool = False) -> str:
    """One entry order with the given ``meta.long_term`` (``None`` writes no such key). ``strategy=None`` writes an order with no tag."""
    order_id = order_id or f"buy-{next(_ORDER_NUMBERS)}"
    meta: dict[str, Any] = {"carried_by": "long_term", "direction": "up"}
    if strategy is not None:
        meta["strategy"] = strategy
    if exit_:
        meta["exit"] = True
    if long_term is not None:
        meta["long_term"] = dict(long_term)
    _event(conn, order_id, 0, event, {"quantity": 1, "limit_price": 10.0, "venue": venue, "meta": meta}, when, venue)
    return order_id
