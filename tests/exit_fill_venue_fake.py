"""EXIT-FILL: a scripted Webull order venue over a fake clock (the independent verifier's fake,
adopted so its venue-truth scenarios stay in the suite).

It was written by the verifier, not borrowed from the builder's tests. It models the order endpoints the
REAL ``WebullBroker`` calls (``place_order``, ``get_order_detail``, ``cancel_order``,
``list_order_open``, ``list_order_history``) over one fake monotonic clock that advances only
through the adapter's own ``sleep`` and per-call latencies, so a poll window is real arithmetic.

Truth lives in the venue: an order is LIVE from placement until it is FILLED or CANCELLED. The
venue counts, at every placement, how many sells are live on the contract (its own plus any
``foreign`` row a test injects) -- ``live_at_place`` -- and that count must be zero, or two live
sells stood on one lot.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Any


class Resp:
    def __init__(self, body, status_code: int = 200):
        self.status_code = status_code
        self._body = body

    def json(self):
        return self._body


class FakeClock:
    def __init__(self, start: float = 1000.0):
        self.t = start

    def monotonic(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.t += max(0.0, float(s))


@dataclass
class Fate:
    """What one placed order does. ``None`` for a field means 'never' / 'not this'."""

    fill_after: float | None = None      # seconds after placement the venue matches it
    fill_price: float | None = None
    fill_qty: int | None = None          # None -> the whole order
    cancel_lag_s: float = 0.0            # seconds after the cancel request until it takes effect
    fill_on_cancel: bool = False         # the cancel arrives as the venue matches: it FILLS
    cancel_raises: bool = False          # the cancel request itself errors (order unchanged)
    detail_raises_from: int | None = None  # every detail read from this one on raises
    detail_unknown: bool = False         # detail reports a word the adapter does not know
    place_raises: bool = False           # the place call errors (order may or may not exist)
    place_lands_when_raises: bool = False  # ...and the order did land at the venue
    terminal_at_place: str | None = None   # the venue finishes it at once: REJECTED / EXPIRED / FAILED
    pending_cancel_word: bool = False      # while a cancel is in flight the venue says PENDING_CANCEL


@dataclass
class _Order:
    coid: str
    n: int
    placed_at: float
    qty: int
    limit: float
    fate: Fate
    status: str = "SUBMITTED"
    cancel_at: float | None = None
    filled: int = 0
    price: float | None = None
    detail_reads: int = 0
    legs: list | None = None


@dataclass
class LiveVenue:
    clock: FakeClock
    plan: Any = None                       # callable(n, payload) -> Fate, or list of Fate
    occ: str = "TSLA261014C00380000"
    place_latency: float = 0.4
    detail_latency: float = 0.3
    cancel_latency: float = 0.3
    open_latency: float = 0.3
    foreign_rows: list = field(default_factory=list)
    open_raises: bool = False
    placed: list = field(default_factory=list)
    cancelled: list = field(default_factory=list)
    orders: dict = field(default_factory=dict)
    detail_calls: int = 0
    open_calls: int = 0
    live_at_place: list = field(default_factory=list)
    log: list = field(default_factory=list)       # (t, endpoint, detail)
    detail_times: list = field(default_factory=list)
    on_cancel: Any = None                  # callback(order) at cancel time (a side effect)

    # ------------------------------------------------------------------ helpers
    def _fate(self, n: int, payload: dict) -> Fate:
        if callable(self.plan):
            return self.plan(n, payload)
        if isinstance(self.plan, list) and self.plan:
            return self.plan[min(n, len(self.plan) - 1)]
        return Fate()

    def _advance(self, o: _Order) -> None:
        """Apply time-based venue transitions to one order (fill vs cancel, whichever is first)."""
        if o.status not in ("SUBMITTED", "PARTIAL"):
            return
        f = o.fate
        now = self.clock.t
        fill_t = (o.placed_at + f.fill_after) if f.fill_after is not None else None
        cancel_t = (o.cancel_at + f.cancel_lag_s) if o.cancel_at is not None else None
        if (fill_t is not None and o.status == "SUBMITTED" and now >= fill_t
                and (cancel_t is None or fill_t <= cancel_t)):
            o.filled = f.fill_qty if f.fill_qty is not None else o.qty
            o.price = f.fill_price
            o.status = "FILLED" if o.filled >= o.qty else "PARTIAL"
        if o.status in ("SUBMITTED", "PARTIAL") and cancel_t is not None and now >= cancel_t:
            o.status = "CANCELLED"

    def live_orders(self) -> list:
        out = []
        for o in self.orders.values():
            self._advance(o)
            if o.status in ("SUBMITTED", "PARTIAL"):
                out.append(o)
        return out

    def _row(self, o: _Order) -> dict:
        word = o.status if o.status != "PARTIAL" else "PARTIAL FILLED"
        if (o.fate.pending_cancel_word and o.cancel_at is not None
                and o.status in ("SUBMITTED", "PARTIAL")):
            word = "PENDING_CANCEL"
        row: dict[str, Any] = {"order_status": word, "order_id": f"WB-{o.n}",
                               "client_order_id": o.coid}
        if o.filled:
            row["filled_quantity"] = str(o.filled)
        if o.price is not None and o.filled:
            row["avg_filled_price"] = str(o.price)
        return row

    # --------------------------------------------------------------- endpoints
    def place_order(self, account_id, new_orders, client_combo_order_id=None):
        payload = new_orders[0]
        n = len(self.placed)
        self.placed.append(payload)
        self.clock.sleep(self.place_latency)
        live = self.live_orders()
        self.live_at_place.append(len(live) + len(self.foreign_rows))
        self.log.append((self.clock.t, "place", payload.get("limit_price")))
        fate = self._fate(n, payload)
        coid = payload.get("client_order_id")
        qty = int(float(payload.get("quantity", 1)))
        order = _Order(coid=coid, n=n + 1, placed_at=self.clock.t, qty=qty,
                       limit=float(payload.get("limit_price", 0) or 0), fate=fate,
                       legs=payload.get("legs"))
        if fate.place_raises and not fate.place_lands_when_raises:
            raise RuntimeError("502 Bad Gateway on place")
        self.orders[coid] = order
        if fate.place_raises:
            raise RuntimeError("502 Bad Gateway on place (order landed)")
        if fate.terminal_at_place:
            order.status = fate.terminal_at_place
        return Resp({"orders": [{"order_status": "SUBMITTED", "order_id": f"WB-{order.n}"}]})

    def get_order_detail(self, account_id, client_order_id):
        self.detail_calls += 1
        self.clock.sleep(self.detail_latency)
        self.detail_times.append(self.clock.t)
        o = self.orders.get(client_order_id)
        if o is None:
            raise RuntimeError("417 order not present")
        o.detail_reads += 1
        f = o.fate
        if f.detail_raises_from is not None and o.detail_reads >= f.detail_raises_from:
            self.log.append((self.clock.t, "detail", "raises"))
            raise RuntimeError("429 Too Many Requests")
        self._advance(o)
        if f.detail_unknown and o.status == "SUBMITTED":
            self.log.append((self.clock.t, "detail", "unknown-word"))
            return Resp({"orders": [{"order_status": "QUANTUM_SUPERPOSITION",
                                     "order_id": f"WB-{o.n}"}]})
        self.log.append((self.clock.t, "detail", o.status))
        return Resp({"orders": [self._row(o)]})

    def cancel_order(self, account_id, client_order_id):
        self.clock.sleep(self.cancel_latency)
        self.cancelled.append(client_order_id)
        o = self.orders.get(client_order_id)
        self.log.append((self.clock.t, "cancel", client_order_id))
        if o is None:
            raise RuntimeError("417 order not present")
        self._advance(o)
        if o.fate.cancel_raises:
            raise RuntimeError("503 cancel failed")
        if o.status in ("FILLED", "CANCELLED"):
            raise RuntimeError("417 order already finished")
        if o.fate.fill_on_cancel:
            o.filled = o.fate.fill_qty if o.fate.fill_qty is not None else o.qty
            o.price = o.fate.fill_price
            o.status = "FILLED" if o.filled >= o.qty else "PARTIAL"
            return Resp({"data": "too late"})
        o.cancel_at = self.clock.t
        if self.on_cancel is not None:
            self.on_cancel(o)
        return Resp({"data": "ok"})

    def list_order_open(self, account_id, pagination_key=None):
        self.open_calls += 1
        self.clock.sleep(self.open_latency)
        self.log.append((self.clock.t, "open", None))
        if self.open_raises:
            raise RuntimeError("connection reset")
        rows = list(self.foreign_rows)
        for o in self.live_orders():
            rows.append({
                "client_order_id": o.coid, "order_id": f"WB-{o.n}",
                "order_status": "SUBMITTED" if o.status == "SUBMITTED" else "PARTIAL FILLED",
                "quantity": str(o.qty), "limit_price": f"{o.limit:.2f}",
                "legs": o.legs if o.legs else [
                    {"side": "SELL", "quantity": str(o.qty), "symbol": "TSLA",
                     "strike_price": "380", "option_expire_date": "2026-10-14",
                     "option_type": "CALL", "instrument_type": "OPTION"}]})
        return Resp({"data": rows})

    def list_order_history(self, account_id, **kw):
        return Resp({"data": []})

    # -------------------------------------------------------------- reporting
    def counts(self) -> dict:
        return {"place": len(self.placed), "cancel": len(self.cancelled),
                "detail": self.detail_calls, "open": self.open_calls}


def foreign_stop_row(*, occ_strike: str = "380", expiry: str = "2026-10-14",
                     coid: str = "stop-ours") -> dict:
    """An open STOP_LOSS_LIMIT SELL on the contract, as another process / the protective stage left."""
    return {"client_order_id": coid, "order_id": "WB-STOP", "order_status": "SUBMITTED",
            "quantity": "1", "order_type": "STOP_LOSS_LIMIT", "stop_price": "0.90",
            "limit_price": "0.85",
            "legs": [{"side": "SELL", "quantity": "1", "symbol": "TSLA", "strike_price": occ_strike,
                      "option_expire_date": expiry, "option_type": "CALL",
                      "instrument_type": "OPTION"}]}


UTC = dt.UTC
