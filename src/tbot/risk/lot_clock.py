"""LOT-CLOCK A1: the lot census. Observe the position's clock; change nothing.

**The mistake it makes countable.** ``Portfolio.apply_fill`` sets a position's
``opened_at`` only when the quantity goes up from zero, and the exit ladder times,
decays and trails the whole position by it. A second lot of a contract already
held therefore inherits the FIRST purchase's clock: the 2-hour TIME rule fired on
the first lot's age and sold the younger lot 32.9, 52.9, 61.0 and 67.0 minutes
before its own two hours, on four of the 44 recorded Webull lots, while the sell
reason read "held 2.0 trading hours against a 2.0h limit". The page's trade table
prints the lot's own hold beside a "closed by" text that describes a different
clock (``docs/audit/research/lot-clock.md`` section 2).

**What this module is.** Pure: no I/O, no clock, no configuration. From the ledger's
fill rows and the exit orders' decision times it builds one :class:`LotRecord` per
lot (first-in-first-out, the repository's pairing everywhere) and says which sales
the position's clock cut short. Nothing in the money path imports it, and a static
test pins that (``tests/test_lot_clock.py``): it changes nothing the bot buys, sells
or sizes. Below 30 independent observations anything built on it is a design
decision, not a finding.

**Conventions, each paid for.**

* Ages are in TRADING time (``tbot.risk.exits.trading_hours_between``); the night
  and the weekend are not charged to a lot's clock.
* ``max_hold_hours`` is a PARAMETER. The exit rules' constructor resolves two defaults
  through the configuration loader; a pure observation reads no configuration.
* A lot with no recorded fill time is SKIPPED and listed. It is never given the
  position's clock or now (unknown is not a time), and the position it opened has an
  unknown open time for the lots after it.
* Every timestamp must be timezone-aware; a naive one raises ``ValueError``. The only
  caller is an offline report, and a guessed zone is how a session ends up an hour wrong.
* Only ``venue == "webull"`` fills are counted. A simulator, an unknown or an absent
  venue goes to :attr:`LotCensus.excluded`, never blended in and never counted.
* A buy of N contracts is N units of ONE purchase (the same lot number): two contracts
  bought together are not an add-on.
* ``clock_cut_short_minutes`` is non-zero only when the sell reason is exactly
  ``"time"`` and the lot's own age at the decision is under the limit by at least a
  minute. ``None`` means it cannot be said (no decision time, no reason, not sold).
"""
from __future__ import annotations

import datetime as dt
import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from tbot.compute.timeto import market_date
from tbot.market_calendar import ET, session_for
from tbot.risk.exits import trading_hours_between

__all__ = [
    "CUT_SHORT_MIN_MINUTES",
    "WEBULL",
    "CensusSummary",
    "ExitDecision",
    "FillRow",
    "LotCensus",
    "LotRecord",
    "add_trading_hours",
    "build_lot_census",
    "decisions_from_events",
    "decisions_from_rows",
    "decisions_to_rows",
    "fills_from_rows",
    "fills_to_rows",
]

WEBULL = "webull"
"""The only venue whose lots are counted."""

TIME_REASON = "time"
"""The exit reason the engine writes when the 2-hour rule sells."""

CUT_SHORT_MIN_MINUTES = 1.0
"""A lot is called cut short only when it was sold at least this many minutes before
its own limit. A lot sold at 119.5 minutes of its own served its time."""

_WALK_LIMIT_DAYS = 400
_ROUND_MINUTES = 6


# --------------------------------------------------------------------------- inputs
@dataclass(frozen=True, slots=True)
class FillRow:
    """One ledger fill, as the census reads it. ``quantity`` is signed (a sell is negative).

    ``filled_at`` is ``None`` when the fill time is not known; ``venue`` is ``None`` when
    the provenance was never recorded. Neither is replaced by a default."""

    order_id: str
    occ_symbol: str
    quantity: int
    price: float
    fees: float
    filled_at: dt.datetime | None
    venue: str | None


@dataclass(frozen=True, slots=True)
class ExitDecision:
    """When the engine decided an exit order and why: the order's first event time and the
    ``reason`` in the exit meta. Either may be unknown (``None``)."""

    decided_at: dt.datetime | None
    reason: str | None


# --------------------------------------------------------------------------- outputs
@dataclass(frozen=True, slots=True)
class LotRecord:
    """One lot: one contract of one purchase, from its buy to its sale."""

    venue: str | None
    occ_symbol: str
    position_no: int
    """Numbered per venue in the order positions opened (a position is the quantity of one
    contract between two flat moments)."""
    lot_no: int
    """1 for the purchase that opened the position, 2 for the next purchase, and so on."""
    bought_at: dt.datetime
    price: float
    buy_fee: float
    position_opened_at: dt.datetime | None
    """The position's clock when this lot was bought: the opening purchase's fill time
    (``Position.opened_at``), ``None`` when that time is not known."""
    sold_at: dt.datetime | None
    sold_price: float | None
    sell_fee: float | None
    sell_order_id: str | None
    decided_at: dt.datetime | None
    sell_reason: str | None
    own_age_trading_min: float | None
    """The lot's age at the sale's decision, in trading minutes from its own purchase."""
    position_age_trading_min: float | None
    """The position's age at the same moment: what the exit ladder timed the sale on."""
    clock_cut_short_minutes: float | None
    """Minutes the lot was sold before its own limit by the position's clock; ``0.0`` when
    it was not; ``None`` when that cannot be said."""

    @property
    def is_add_on(self) -> bool:
        return self.lot_no > 1

    @property
    def clock_was_cut_short(self) -> bool:
        return self.clock_cut_short_minutes is not None and self.clock_cut_short_minutes > 0.0


@dataclass(frozen=True, slots=True)
class CensusSummary:
    lots: int
    positions: int
    sessions: int
    add_ons: int
    second_lots: int
    third_lots: int
    multi_lot_positions: int
    lots_in_multi_lot_positions: int
    clock_cut: int
    excluded_other_venue: int
    skipped_no_fill_time: int
    unmatched_sells: int


@dataclass(frozen=True, slots=True)
class LotCensus:
    max_hold_hours: float
    counted: tuple[LotRecord, ...]
    """The lots of the counted venue, in the order they were bought."""
    excluded: tuple[LotRecord, ...]
    """Lots of any other venue (simulator, unknown, absent): listed, never counted."""
    skipped: tuple[FillRow, ...]
    """Buys of the counted venue with no recorded fill time: no clock, so no lot."""
    unmatched_sells: tuple[FillRow, ...]
    """Sells with nothing open to close (the window can start after the buy)."""

    def summary(self) -> CensusSummary:
        by_position: dict[int, int] = {}
        for r in self.counted:
            by_position[r.position_no] = max(by_position.get(r.position_no, 0), r.lot_no)
        multi = {p for p, top in by_position.items() if top > 1}
        return CensusSummary(
            lots=len(self.counted),
            positions=len(by_position),
            sessions=len({market_date(r.bought_at) for r in self.counted}),
            add_ons=sum(1 for r in self.counted if r.is_add_on),
            second_lots=sum(1 for r in self.counted if r.lot_no == 2),
            third_lots=sum(1 for r in self.counted if r.lot_no == 3),
            multi_lot_positions=len(multi),
            lots_in_multi_lot_positions=sum(1 for r in self.counted if r.position_no in multi),
            clock_cut=sum(1 for r in self.counted if r.clock_was_cut_short),
            excluded_other_venue=len(self.excluded),
            skipped_no_fill_time=len(self.skipped),
            unmatched_sells=len(self.unmatched_sells),
        )


# --------------------------------------------------------------------------- time
def _require_aware(when: dt.datetime | None, what: str) -> None:
    if when is not None and (when.tzinfo is None or when.utcoffset() is None):
        raise ValueError(f"{what} has no timezone: a naive time is an error, not UTC")


def add_trading_hours(start: dt.datetime, hours: float) -> dt.datetime:
    """The moment ``hours`` of regular-session time after ``start``.

    A lot's own deadline is its fill plus the limit in trading time, so Friday 15:00 plus
    two hours is Monday 10:30. Sessions, holidays and early closes come from the exchange
    calendar. A start before the open begins counting at the open."""
    _require_aware(start, "start")
    if hours < 0:
        raise ValueError("hours must not be negative")
    remaining = dt.timedelta(hours=hours)
    if not remaining:
        return start
    cursor = start.astimezone(ET)
    day = cursor.date()
    for _ in range(_WALK_LIMIT_DAYS):
        session = session_for(day)
        if session is not None:
            lo = max(session.open, cursor)
            if session.close > lo:
                available = session.close - lo
                if remaining <= available:
                    return (lo.astimezone(dt.UTC) + remaining).astimezone(ET)
                remaining -= available
        day += dt.timedelta(days=1)
    raise ValueError("no session found within the walk limit")


def _trading_minutes(start: dt.datetime | None, end: dt.datetime | None) -> float | None:
    if start is None or end is None:
        return None
    return round(trading_hours_between(start, end) * 60.0, _ROUND_MINUTES)


# --------------------------------------------------------------------------- the census
@dataclass
class _Position:
    number: int
    opened_at: dt.datetime | None
    purchases: int = 0


@dataclass
class _OpenLot:
    buy: FillRow
    unit_fee: float
    position_no: int
    lot_no: int
    position_opened_at: dt.datetime | None
    sell: FillRow | None = None


def build_lot_census(
    fills: Iterable[FillRow], decisions: Mapping[str, ExitDecision], *,
    max_hold_hours: float, venue: str = WEBULL,
) -> LotCensus:
    """One :class:`LotRecord` per lot. ``fills`` are in ledger order (``filled_at`` then
    ``fill_id``); a sell closes the OLDEST open lot of the same venue and contract.

    ``decisions`` maps an order id to its :class:`ExitDecision`. Raises ``ValueError`` for a
    naive timestamp or a limit that is not positive."""
    if not max_hold_hours > 0:
        raise ValueError("max_hold_hours must be positive")
    limit_min = max_hold_hours * 60.0

    queues: dict[tuple[str | None, str], list[_OpenLot]] = {}
    positions: dict[tuple[str | None, str], _Position] = {}
    opened_count: dict[str | None, int] = {}
    lots: list[_OpenLot] = []
    unmatched: list[FillRow] = []

    for row in fills:
        _require_aware(row.filled_at, "a fill time")
        if row.quantity == 0:
            continue
        key = (row.venue, row.occ_symbol)
        queue = queues.setdefault(key, [])
        units = abs(row.quantity)
        if row.quantity > 0:
            if not queue:
                opened_count[row.venue] = opened_count.get(row.venue, 0) + 1
                positions[key] = _Position(opened_count[row.venue], row.filled_at)
            position = positions[key]
            position.purchases += 1
            for _ in range(units):
                lot = _OpenLot(buy=row, unit_fee=row.fees / units, position_no=position.number,
                               lot_no=position.purchases, position_opened_at=position.opened_at)
                queue.append(lot)
                lots.append(lot)
        else:
            closed = 0
            for _ in range(units):
                if not queue:
                    break
                queue.pop(0).sell = row
                closed += 1
            if closed < units and row.venue == venue:
                unmatched.append(row)

    counted: list[LotRecord] = []
    excluded: list[LotRecord] = []
    skipped: list[FillRow] = []
    for lot in lots:
        if lot.buy.filled_at is None:
            if lot.buy.venue == venue:
                skipped.append(lot.buy)
            continue
        record = _record_of(lot, decisions, limit_min)
        (counted if lot.buy.venue == venue else excluded).append(record)
    return LotCensus(max_hold_hours=max_hold_hours, counted=tuple(counted),
                     excluded=tuple(excluded), skipped=tuple(skipped),
                     unmatched_sells=tuple(unmatched))


def _record_of(lot: _OpenLot, decisions: Mapping[str, ExitDecision], limit_min: float) -> LotRecord:
    buy, sell = lot.buy, lot.sell
    assert buy.filled_at is not None
    decision = decisions.get(sell.order_id) if sell is not None else None
    decided_at = decision.decided_at if decision else None
    reason = decision.reason if decision else None
    _require_aware(decided_at, "a decision time")

    own_age = _trading_minutes(buy.filled_at, decided_at)
    position_age = _trading_minutes(lot.position_opened_at, decided_at)
    cut: float | None
    if sell is None or own_age is None or reason is None:
        cut = None
    else:
        short = round(limit_min - own_age, _ROUND_MINUTES)
        cut = short if reason == TIME_REASON and short >= CUT_SHORT_MIN_MINUTES else 0.0
    return LotRecord(
        venue=buy.venue, occ_symbol=buy.occ_symbol, position_no=lot.position_no,
        lot_no=lot.lot_no, bought_at=buy.filled_at, price=buy.price, buy_fee=lot.unit_fee,
        position_opened_at=lot.position_opened_at,
        sold_at=sell.filled_at if sell else None,
        sold_price=sell.price if sell else None,
        sell_fee=(sell.fees / abs(sell.quantity)) if sell else None,
        sell_order_id=sell.order_id if sell else None,
        decided_at=decided_at, sell_reason=reason, own_age_trading_min=own_age,
        position_age_trading_min=position_age, clock_cut_short_minutes=cut,
    )


# --------------------------------------------------------------------------- the ledger's events
def _aware_time(value: str | dt.datetime, what: str) -> dt.datetime:
    when = dt.datetime.fromisoformat(value) if isinstance(value, str) else value
    _require_aware(when, what)
    return when


def decisions_from_events(
    events: Iterable[tuple[str, str | dt.datetime, str | None]],
) -> dict[str, ExitDecision]:
    """``(order_id, occurred_at, payload_json)`` rows of ``order_events`` -> decisions.

    The decision is the order's FIRST event (the cycle that sent it). The reason is the exit
    meta (``meta.exit`` true, ``meta.reason`` text) on whichever event carries it. A payload
    that is not JSON is ignored: nothing is guessed from it."""
    first: dict[str, dt.datetime] = {}
    reasons: dict[str, str] = {}
    for order_id, occurred_at, payload in events:
        when = _aware_time(occurred_at, "an event time")
        if order_id not in first or when < first[order_id]:
            first[order_id] = when
        meta = _meta_of(payload)
        if meta and meta.get("exit") and isinstance(meta.get("reason"), str):
            reasons[order_id] = meta["reason"]
    return {oid: ExitDecision(at, reasons.get(oid)) for oid, at in first.items()}


def _meta_of(payload: str | None) -> dict | None:
    if not payload:
        return None
    try:
        body = json.loads(payload)
    except (TypeError, ValueError):
        return None
    meta = body.get("meta") if isinstance(body, dict) else None
    return meta if isinstance(meta, dict) else None


# --------------------------------------------------------------------------- rows <-> objects
def fills_to_rows(fills: Sequence[FillRow]) -> list[dict]:
    return [{"order": f.order_id, "occ": f.occ_symbol, "qty": f.quantity, "price": f.price,
             "fees": f.fees, "at": f.filled_at.isoformat() if f.filled_at else None,
             "venue": f.venue} for f in fills]


def fills_from_rows(rows: Iterable[Mapping]) -> list[FillRow]:
    return [FillRow(order_id=r["order"], occ_symbol=r["occ"], quantity=int(r["qty"]),
                    price=float(r["price"]), fees=float(r["fees"]),
                    filled_at=_aware_time(r["at"], "a fill time") if r["at"] else None,
                    venue=r["venue"]) for r in rows]


def decisions_to_rows(decisions: Mapping[str, ExitDecision]) -> list[dict]:
    return [{"order": order, "decided_at": d.decided_at.isoformat() if d.decided_at else None,
             "reason": d.reason} for order, d in sorted(decisions.items())]


def decisions_from_rows(rows: Iterable[Mapping]) -> dict[str, ExitDecision]:
    return {r["order"]: ExitDecision(
        _aware_time(r["decided_at"], "a decision time") if r["decided_at"] else None,
        r["reason"]) for r in rows}
