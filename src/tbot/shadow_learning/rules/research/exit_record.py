"""The exit value record of the rule loop (LEARNING-LOOP T3.1, 17 Nov 2026).

Per lot and per observation the nightly keeps what an exit could have read: the bid, the peak bid
since the fill, the gain and the give-back from the peak, the five-minute RSI, the MACD histogram
and its change, the ADX, the stock's move since entry, implied volatility, delta, the decay cost
an hour, days to expiry and minutes held; and the best and the worst point. After a virtual sale
the record **continues to the session close** (phase ``after_sale``: what holding would have
shown), and later nights **extend it, up to the hold limit, while the book carries the contract**.

It is a record, never a lesson: nothing here changes a decision, and the replay does not read it
back. Marking is a valuation (CLAUDE.md section 5); only the learner (T3.3), from closed lots,
draws lessons.

**Where it stops.** After a sale the record runs to the close of the sale's own session at least (the
promise of T3.1), and later nights extend it up to the hold limit while the book carries the contract.

**Bounded.** One row per ``(rule version, lot, session, phase)`` holds at most
``EXIT_POINTS_MAX`` points (thinned evenly, always keeping the first, the last, the best and the
worst; the row says how many were seen). A sold lot is watched until the hold limit, the contract's
expiry, or a night on which the book does not carry it; at most ``MAX_WATCHES`` are watched at once
(a lot beyond that is recorded up to its sale only, and the row says so).

**Unknown is not zero.** A reading the row does not carry is ``None`` in the point, never 0.0.

The recorder is handed to :func:`~tbot.shadow_learning.rules.research.replay.replay_session` as
``observer``. It never touches a control lot: controls get no exit value record (plan T1.5).
"""
from __future__ import annotations

import datetime as dt
import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from tbot.market_calendar import ET, session_for

__all__ = [
    "EXIT_POINTS_MAX", "MAX_WATCHES", "ExitRecorder", "Watch", "watch_from_row", "watch_to_row",
]

EXIT_POINTS_MAX = 120
"""Points kept in one row."""
MAX_WATCHES = 200
"""Sold lots watched at once."""
_TRADING_HOURS = 6.5


@dataclass
class Watch:
    """A sold lot whose contract the record keeps following."""

    rule_id: str
    version: int
    tier: str
    lot_no: int
    occ: str
    expiry: dt.date
    sold_at: dt.datetime
    sold_bid: float
    entry_ask: float
    until_at: dt.datetime
    ended_on: dt.date | None = None
    """The session at whose end the watch stopped, or ``None`` while it goes on. A re-run of that
    session loads the watch as it was before it: it was still active on that day."""

    @property
    def active(self) -> bool:
        return self.ended_on is None


def watch_to_row(w: Watch) -> dict[str, Any]:
    return {"rule_id": w.rule_id, "version": w.version, "tier": w.tier, "lot_no": w.lot_no,
            "occ": w.occ, "expiry": w.expiry.isoformat(),
            "sold_at": w.sold_at.astimezone(dt.UTC).isoformat(), "sold_bid": w.sold_bid,
            "entry_ask": w.entry_ask, "until_at": w.until_at.astimezone(dt.UTC).isoformat(),
            "active": 1 if w.active else 0,
            "ended_on": None if w.ended_on is None else w.ended_on.isoformat()}


def watch_from_row(row: Mapping[str, Any]) -> Watch:
    return Watch(rule_id=row["rule_id"], version=int(row["version"]), tier=row["tier"],
                 lot_no=int(row["lot_no"]), occ=row["occ"],
                 expiry=dt.date.fromisoformat(row["expiry"]),
                 sold_at=dt.datetime.fromisoformat(row["sold_at"]), sold_bid=float(row["sold_bid"]),
                 entry_ask=float(row["entry_ask"]),
                 until_at=dt.datetime.fromisoformat(row["until_at"]),
                 ended_on=(None if row.get("ended_on") is None
                           else dt.date.fromisoformat(row["ended_on"])))


def _num(value: Any) -> float | None:
    """A finite number, or ``None``: unknown is never a zero."""
    if value is None or isinstance(value, bool):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


class ExitRecorder:
    """Collects the exit value record of one session. Create one per session replayed."""

    def __init__(self, *, session: dt.date, tier: str,
                 key_map: Mapping[str, tuple[str, int]], hold_minutes: Mapping[str, int],
                 watches: Sequence[Watch] = (), max_points: int = EXIT_POINTS_MAX) -> None:
        self.session = session
        self.tier = tier
        self._keys = dict(key_map)
        self._hold = dict(hold_minutes)
        self._max_points = max_points
        self._held: dict[tuple[str, int, int], list[dict[str, Any]]] = {}
        self._after: dict[tuple[str, int, int], list[dict[str, Any]]] = {}
        self._watches: dict[tuple[str, int, int], Watch] = {
            (w.rule_id, w.version, w.lot_no): w for w in watches}
        self._seen_today: set[tuple[str, int, int]] = set()
        self.unwatched: list[str] = []
        """Sold lots that were not watched because ``MAX_WATCHES`` was reached."""

    # ----------------------------------------------------------------- the held lot
    def lot_point(self, *, rule_key: str, lot: Any, row: Any, features: Mapping[str, Any],
                  now: dt.datetime, sold: bool) -> None:
        """One priced observation of a rule's own open lot. ``lot`` is the replay's ``Lot``; its
        ``peak_bid`` is kept here. Called only for a row with a two-sided bid."""
        ids = self._keys.get(rule_key)
        bid = _num(row.bid)
        if ids is None or bid is None:
            return
        peak = _num(lot.peak_bid)
        lot.peak_bid = bid if peak is None else max(peak, bid)
        entry = float(lot.entry_ask)
        spot, entry_spot = _num(row.spot), _num(lot.entry_spot)
        theta = _num(row.theta)
        point = {
            "t": now.astimezone(ET).isoformat(), "bid": bid, "peak_bid": lot.peak_bid,
            "gain": (bid - entry) * 100.0, "giveback": (lot.peak_bid - bid) * 100.0,
            "rsi5": _num(features.get("rsi5")), "macd_hist5": _num(features.get("macd_hist5")),
            "macd_hist_change5": _num(features.get("macd_hist_slope5")),
            "adx5": _num(features.get("adx5")),
            "stock_move_pct": (None if spot is None or entry_spot is None or entry_spot <= 0.0
                               else (spot / entry_spot - 1.0) * 100.0),
            "iv": _num(row.iv) if getattr(row, "iv_known", True) else None,
            "delta": _num(row.delta),
            "decay_per_hour": None if theta is None else abs(theta) * 100.0 / _TRADING_HOURS,
            "dte": (lot.expiry - now.astimezone(ET).date()).days,
            "minutes_held": (now - lot.opened_at).total_seconds() / 60.0,
        }
        if sold:
            point["sold"] = True
        self._held.setdefault((ids[0], ids[1], lot.lot_no), []).append(point)
        if sold:
            self._watch_sale(rule_key, ids, lot, now, bid)

    def _watch_sale(self, rule_key: str, ids: tuple[str, int], lot: Any, now: dt.datetime,
                    bid: float) -> None:
        key = (ids[0], ids[1], lot.lot_no)
        if key in self._watches:
            return
        if sum(1 for w in self._watches.values() if w.active) >= MAX_WATCHES:
            self.unwatched.append(f"{ids[0]}.v{ids[1]} lot {lot.lot_no}")
            return
        minutes = self._hold.get(rule_key)
        until = lot.opened_at + dt.timedelta(minutes=minutes if minutes is not None else 0)
        when = session_for(now.astimezone(ET).date())
        if when is not None and until < when.close:
            until = when.close          # the record runs to the close of the session of the sale
        self._watches[key] = Watch(
            rule_id=ids[0], version=ids[1], tier=self.tier, lot_no=lot.lot_no, occ=lot.occ,
            expiry=lot.expiry, sold_at=now, sold_bid=bid, entry_ask=float(lot.entry_ask),
            until_at=until)

    # -------------------------------------------------------------- after a sale
    def after_observation(self, now: dt.datetime, quotes: Mapping[str, Any]) -> None:
        """Every observation of the session: extend the record of each sold lot whose contract the
        book still carries, from the observation after the sale, up to the hold limit."""
        for key, watch in self._watches.items():
            if not watch.active or now <= watch.sold_at or now > watch.until_at:
                continue
            row = quotes.get(watch.occ)
            bid = None if row is None or not row.two_sided else _num(row.bid)
            if bid is None:
                continue
            self._seen_today.add(key)
            theta = _num(row.theta)
            self._after.setdefault(key, []).append({
                "t": now.astimezone(ET).isoformat(), "bid": bid,
                "gain_if_held": (bid - watch.entry_ask) * 100.0,
                "vs_sale": (bid - watch.sold_bid) * 100.0,
                "minutes_since_sale": (now - watch.sold_at).total_seconds() / 60.0,
                "iv": _num(row.iv) if getattr(row, "iv_known", True) else None,
                "delta": _num(row.delta),
                "decay_per_hour": None if theta is None else abs(theta) * 100.0 / _TRADING_HOURS,
                "dte": (watch.expiry - now.astimezone(ET).date()).days,
            })

    # --------------------------------------------------------------------- finish
    def finish(self, session_close: dt.datetime) -> tuple[list[dict[str, Any]],
                                                           list[dict[str, Any]]]:
        """The rows to write: ``(exit_value rows, exit_watch rows)``. Ends a watch whose hold limit
        or expiry has passed, or whose contract the book did not carry all session (a watch is
        also ended the night it started only by the first two)."""
        value_rows: list[dict[str, Any]] = []
        for phase, store, best_key in (("held", self._held, "gain"),
                                       ("after_sale", self._after, "bid")):
            for (rule_id, version, lot_no), points in sorted(store.items()):
                value_rows.append(self._row(rule_id, version, lot_no, phase, points, best_key))
        watch_rows: list[dict[str, Any]] = []
        for key, watch in sorted(self._watches.items()):
            carried_today = key in self._seen_today
            started_today = watch.sold_at.astimezone(ET).date() == self.session
            if watch.active and (watch.until_at <= session_close or watch.expiry <= self.session
                                 or (not carried_today and not started_today)):
                watch.ended_on = self.session
            watch_rows.append(watch_to_row(watch))
        return value_rows, watch_rows

    def _row(self, rule_id: str, version: int, lot_no: int, phase: str,
             points: list[dict[str, Any]], best_key: str) -> dict[str, Any]:
        scored = [(i, p[best_key]) for i, p in enumerate(points) if p.get(best_key) is not None]
        best = max(scored, key=lambda t: (t[1], -t[0]))[0] if scored else None
        worst = min(scored, key=lambda t: (t[1], t[0]))[0] if scored else None
        kept = _thin(points, self._max_points, best, worst)
        return {
            "rule_id": rule_id, "version": version, "tier": self.tier, "lot_no": lot_no,
            "session_date": self.session.isoformat(), "phase": phase, "n_points": len(kept),
            "n_seen": len(points), "truncated": 1 if len(kept) < len(points) else 0,
            "best_json": None if best is None else json.dumps(points[best], sort_keys=True),
            "worst_json": None if worst is None else json.dumps(points[worst], sort_keys=True),
            "points_json": json.dumps(kept, sort_keys=True),
        }


def _thin(points: list[dict[str, Any]], limit: int, best: int | None,
          worst: int | None) -> list[dict[str, Any]]:
    """At most ``limit`` points, evenly spaced, always the first, the last, the best, the worst."""
    n = len(points)
    if n <= limit:
        return points
    must = {0, n - 1}
    must.update(i for i in (best, worst) if i is not None)
    room = max(limit - len(must), 1)
    picks = {round(i * (n - 1) / max(room - 1, 1)) for i in range(room)}
    keep = sorted(picks | must)
    while len(keep) > limit:                     # the evenly spaced picks collided with the must
        extra = [i for i in keep if i not in must]
        keep.remove(extra[len(extra) // 2])
    return [points[i] for i in keep]
