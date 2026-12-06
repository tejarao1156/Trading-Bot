"""The trade book: a card for every trade of the day, all four strategies (DR-LEARN, 22 Nov 2026). Pure.

His words (Eastern time, Sun 22 Nov 2026, from the session transcript): 14:02:51 "what do you suggest on 6 it have to best and
optimized to decrease wrong trades yyou look at previous trades and chanegs adn do based on it. main goal it to make it better";
14:07:37 "all the trades have to be looked by every day eod"; 14:07:58 "this rule applies to all stargtegies".

**What it is.** One card for each paper lot (a real order on the paper account, net AFTER fees) and one for each independent practice
window of the shadow strategies and of `long_term`'s refused picks (a modelled one-hour grade, net BEFORE fees), and one for each raw
`macd_rsi` signal bar (graded on the underlying, in basis points, before any option cost). Each card says who, what, in, out, money (and
whether it is before or after fees), why it went in (the readings), the path and the cost split where they were recorded, and one
sentence of **what went right or wrong**, built by code from RECORDED prices out of a fixed vocabulary of thirteen clauses (V13, a sale by the profit floor, was added on 24 Nov 2026).

**What it never does.** It never writes a word of a clause from a model (CLAUDE.md section 3). A clause states what the prices show and
never a cause they do not show: a clause whose input is not recorded is V12 ("not recorded"), never a guess. It reads rows it is given: it
imports `tbot.research.eod_review` for the row classifiers and the independent-window sweep, and no reader of any table. A repeat row is
never a trade (it is counted in its window). A degraded row is listed and marked, never dropped and never counted as clean. Unknown is
`None`, and the text says "not recorded", never 0.

Not claimed: that a clause is a cause. "The stock move paid $a" says what the post-mortem's own decomposition (`pm1`, with its identity
test) assigns to the move; it does not say the entry was a good idea. Practice dollars are modelled and hold no fee. One regime.
"""
from __future__ import annotations

import datetime as dt
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from tbot.market_calendar import ET
from tbot.research import eod_review as er
from tbot.research import reach_lines
from tbot.storage.shadow import ARM_SIGNALS, RICH_LIFTED_SIGNAL, PredictionRow

__all__ = [
    "CLAUSE_IDS",
    "NEAR_STOP_SHARE",
    "NEAR_TARGET_SHARE",
    "TradeBook",
    "TradeCard",
    "build_cards",
    "card_json",
    "render_cards",
]

NEAR_STOP_SHARE = 0.25
"""V5: a lot that WON but whose lowest bid sat within this share of the stop distance above the stop line."""

NEAR_TARGET_SHARE = 0.80
"""V6: a lot whose highest bid reached this share of the target distance but was sold under the target."""

MAX_CLAUSES = 3
CLAUSE_IDS = tuple(f"V{i}" for i in range(1, 14))
CLAUSE_PRIORITY = ("V1", "V2", "V3", "V13", "V4", "V5", "V6", "V7", "V8", "V9", "V10", "V11", "V12")
"""The order the three-clause cap keeps clauses in. V13 (LONG-TERM-PROFIT-FLOOR, 24 Nov 2026: a sale by the profit floor) is
a sale-reason clause and ranks beside V1 to V3, so a cost clause never drops it; V12 ("not recorded") stays the lowest. The ids
stay V1 to V13 in :data:`CLAUSE_IDS`."""
UNDERLYING_COST_BP = 18.0
"""V10: about what a one-hour ticket costs, in basis points of the underlying (the same hurdle as `practice_splits.UNDERLYING_COST_BP`)."""

PAPER_LABEL = "paper, real order, after fees"
PRACTICE_LABEL = "practice, what-if, before fees"
OWN_LABEL = "practice, own shadow row, before fees"
SIGNAL_LABEL = "practice, signal only, underlying in basis points, before any option cost"


@dataclass(frozen=True, slots=True)
class Clause:
    cid: str
    text: str


@dataclass(frozen=True, slots=True)
class TradeCard:
    """One trade. Every unknown is ``None``; the text says "not recorded"."""

    strategy: str
    kind: str
    """``paper``, ``own``, ``what_if`` or ``signal_only``."""
    label: str
    source: str
    independent: bool
    repeats: int
    first_at: dt.datetime | None = None
    last_at: dt.datetime | None = None
    degraded: bool = False
    graded_early: bool = False
    contract: str | None = None
    side: str | None = None
    strike: float | None = None
    expiry: dt.date | None = None
    dte: int | None = None
    quantity: int | None = None
    entered_at: dt.datetime | None = None
    entry_price: float | None = None
    entry_basis: str | None = None
    entry_spread_share: float | None = None
    entry_quote_age_s: float | None = None
    book_tier: str | None = None
    exited_at: dt.datetime | None = None
    exit_price: float | None = None
    exit_reason: str | None = None
    held_minutes: float | None = None
    gross: float | None = None
    fees: float | None = None
    net: float | None = None
    fee_basis: str = "before fees"
    pnl_pct: float | None = None
    underlying_bp: float | None = None
    signal: str | None = None
    refusing_rule: str | None = None
    confidence: float | None = None
    act_threshold: float | None = None
    readings: Mapping[str, Any] = field(default_factory=dict)
    path: Mapping[str, Any] = field(default_factory=dict)
    cost_split: Mapping[str, Any] | None = None
    went: tuple[Clause, ...] = ()
    went_text: str = ""
    missing: tuple[str, ...] = ()
    evidence_label: str = "I"
    entry_context: str = ""
    """A paper ``long_term`` lot's entry context in words, from the entry record of its entry order (LONG-TERM-ENTRY-RECORD, 24 Nov
    2026); "unknown (...)" when the order carries none. Empty for every other card."""
    entry_record: Mapping[str, Any] | None = None
    """The entry record as written on the order (JSON only; ``None`` when there is none)."""


@dataclass(frozen=True, slots=True)
class TradeBook:
    day: dt.date
    cards: tuple[TradeCard, ...]
    counts: Mapping[str, int]
    notes: tuple[str, ...] = ()


# --------------------------------------------------------------------------------------------------------- helpers
def _num(value: object) -> float | None:
    return float(value) if isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value) else None


def _money(value: float) -> str:
    return f"{'-' if value < 0 else '+'}${abs(value):,.2f}"


def _pct(value: float) -> str:
    return f"{value:+.1%}"


def _clock(at: dt.datetime | None) -> str:
    return "not recorded" if at is None else f"{at.astimezone(ET):%H:%M:%S} ET"


def _json_value(value: Any) -> Any:
    if isinstance(value, dt.datetime):
        return value.astimezone(ET).isoformat()
    if isinstance(value, dt.date):
        return value.isoformat()
    if isinstance(value, Mapping):
        return {k: _json_value(v) for k, v in value.items()}
    if isinstance(value, tuple | list):
        return [_json_value(v) for v in value]
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


# --------------------------------------------------------------------------------------------------------- the clauses
def _cap(clauses: list[Clause]) -> tuple[Clause, ...]:
    """At most :data:`MAX_CLAUSES`, in the order of :data:`CLAUSE_PRIORITY` (V1 first); V12 is the lowest priority."""
    order = {cid: i for i, cid in enumerate(CLAUSE_PRIORITY)}
    return tuple(sorted(clauses, key=lambda c: order[c.cid])[:MAX_CLAUSES])


STALE_SALE_REASON = "long_term_session_end_stale"
"""``long_term``'s same-day sale struck from an OLD print (LONG-TERM-SESSION-END-STALE, 24 Nov 2026). Its name ends in ``_stale``, not
``session_end``, so clause V3 reads it by the whole string. A copy of ``tbot.risk.exits.LONG_TERM_SESSION_END_STALE`` (this module
imports the review, not the exit rules); a test holds the two equal."""

_SEEN_AGO = re.compile(r"seen (\d+) s ago")
_FLOOR_LEVEL = re.compile(r"at or below the ([+-]\d+)% floor")
"""The level a floor sale was struck at, read from the sale's own recorded exit words (``long_term_exits.decide``: "... at or below the
+5% floor"), so a card never says "back at its price paid" for a sale the prices show above it (E2, 25 Nov 2026)."""


def _paper_clauses(*, entry: float, exit_price: float, reason: str, path: Mapping[str, Any], split: Mapping[str, Any] | None,
                   stop: float | None, target: float | None, split_why: str | None, is_long_term: bool,
                   sold_detail: str | None = None) -> tuple[list[Clause], list[str]]:
    clauses: list[Clause] = []
    missing: list[str] = []
    move = (exit_price - entry) / entry if entry else None
    if reason.endswith("stop") and move is not None:
        line = f" against the -{stop:.0%} line; {abs(move) - stop:+.1%} past it" if stop is not None and is_long_term else ""
        clauses.append(Clause("V1", f"sold ${exit_price:.2f} at {_pct(move)}{line}"))
    if reason.endswith("target"):
        fresh = path.get("first_fresh_at_target")
        if fresh is not None:
            clauses.append(Clause("V2", f"first fresh printed bid at the target ${fresh['bid']:.2f} at {_clock(fresh['at'])}; sold "
                                        f"{fresh['seconds_to_sale']:.0f} s later at ${exit_price:.2f}"))
        else:
            clauses.append(Clause("V2", f"sold at the target at ${exit_price:.2f}; no fresh printed bid at the target was recorded"))
    if reason.endswith("session_end") and move is not None:
        clauses.append(Clause("V3", f"sold by the same-day rule at {_pct(move)}"))
    if reason == STALE_SALE_REASON and move is not None:
        # LONG-TERM-SESSION-END-STALE: the offer was struck from the last known bid, with no fresh price that cycle. The age is
        # the order's own detail ("seen N s ago"); a detail that does not say is "not recorded", never a guess.
        seen = _SEEN_AGO.search(sold_detail or "")
        age = f"; the bid it was struck from was seen {int(seen.group(1))} s before the sale" if seen else "; the age of that bid was not recorded"
        clauses.append(Clause("V3", f"sold by the same-day rule at {_pct(move)} on an old print (no fresh bid that cycle){age}"))
    if reason == "long_term_profit_floor" and move is not None:
        # LONG-TERM-PROFIT-FLOOR: the peak is the lot's own highest recorded bid while held (a recorded price, or "not
        # recorded"); the clause names no cause the prices do not show.
        peak = path.get("high_bid")
        level = _FLOOR_LEVEL.search(sold_detail or "")
        # the level is the sale's own word (E2): "+0%" is the price paid itself (every sale before the level row of 25 Nov 2026), any
        # other level is named; a detail that does not carry it is "not recorded", never a guess.
        # "its price paid plus 5%", never "+5% of its price paid" (which reads as 5% OF the price: review note of E2, 25 Nov 2026)
        if level is None:
            back = "fell back to its floor level (the level was not recorded)"
        elif int(level.group(1)) == 0:
            back = "came back to its price paid"
        else:
            points = int(level.group(1))
            back = f"fell back to its floor level, at its price paid {'plus' if points > 0 else 'minus'} {abs(points)}%"
        if peak is not None and entry:
            clauses.append(Clause("V13", f"sold by the profit floor at {_pct(move)}; the lot had been up {_pct((peak - entry) / entry)} "
                                         f"(high bid ${peak:.2f}) and {back}"))
        else:
            clauses.append(Clause("V13", f"sold by the profit floor at {_pct(move)}; the peak bid was not recorded"))
    if reason == er.OPERATOR_SELL_REASON and move is not None:
        after = path.get("after_reached_target")
        hits, total = path.get("after_at_target", 0), path.get("after_samples", 0)
        tail = ("no post-exit sample was recorded" if after is None else
                f"after the sale the bid reached the target level in {hits} of {total} sample(s) (hindsight, not a fill)" if after else
                f"after the sale the bid did not reach the target level in any of {total} sample(s) (hindsight, not a fill)")
        clauses.append(Clause("V4", f"operator Sell at {_pct(move)}; {tail}"))
    low, high = path.get("low_bid"), path.get("high_bid")
    won = exit_price > entry
    if is_long_term and stop is not None and low is not None and won:
        line = entry * (1.0 - stop)
        if line < low <= line + NEAR_STOP_SHARE * (entry - line):
            clauses.append(Clause("V5", f"came within ${low - line:.2f} of the stop line, then won"))
    if is_long_term and target is not None and high is not None and not reason.endswith("target"):
        level = entry * (1.0 + target)
        if high >= entry + NEAR_TARGET_SHARE * (level - entry) and exit_price < level:
            clauses.append(Clause("V6", f"target missed by ${level - exit_price:.2f} (high bid {_pct((high - entry) / entry)})"))
    if split is not None:
        parts = {k: split.get(k) for k in ("move_usd", "volatility_usd", "decay_usd", "spread_usd", "venue_fill_usd", "unexplained_usd")}
        known = {k: v for k, v in parts.items() if v is not None}
        if "move_usd" in known:
            move_usd = known["move_usd"]
            if move_usd > 0 and move_usd >= max(known.values()):
                clauses.append(Clause("V7", f"the stock move paid {_money(move_usd)}"))
            if move_usd < 0 and move_usd <= min(known.values()):
                clauses.append(Clause("V8", f"the stock move cost {_money(abs(move_usd))}"))
            cost_keys = ("spread_usd", "decay_usd", "volatility_usd")
            if all(k in known for k in cost_keys):
                costs = sum(known[k] for k in cost_keys)
                if move_usd > 0 and costs < 0 and -costs > move_usd:
                    clauses.append(Clause("V9", f"spread {_money(known['spread_usd'])}, decay {_money(known['decay_usd'])} and IV "
                                                f"{_money(known['volatility_usd'])} took {_money(-costs)}; the move paid {_money(move_usd)}"))
        else:
            missing.append("the move part of the cost split")
    else:
        why = split_why or "no post-mortem row"
        missing.append(f"cost split not available ({why})")
    if low is None:
        missing.append("no path was recorded (no position snapshot)")
    if missing:
        clauses.append(Clause("V12", "; ".join(missing)))
    return clauses, missing


# --------------------------------------------------------------------------------------------------------- paper cards
EDGE_TOLERANCE = 1e-9
"""The exits' own tolerance at an exact edge (`long_term_exits.EDGE_TOLERANCE` and `practice_splits.EDGE_TOLERANCE`, W2-MONEY M-1): a bid at
exactly +15% (8.00 paid, 9.20 bid gives 0.1499999999999999) is at the target for the exit and the replay, so it is for the card too (DR-LEARN
fix round 1, review SHOULD-FIX-4). A test pins that the three are equal."""


def at_or_past_target(entry: float, bid: float, target: float) -> bool:
    """``bid`` is at or past the target ``target`` (a fraction of ``entry``), to within :data:`EDGE_TOLERANCE`."""
    return entry > 0 and (bid - entry) / entry >= target - EDGE_TOLERANCE


def _fresh_at_target(entry: float, target: float | None, samples: Sequence[tuple[dt.datetime, float | None, float | None]],
                     closed_at: dt.datetime) -> dict[str, Any] | None:
    if target is None:
        return None
    fresh = [(at, bid) for at, bid, age in samples if bid is not None and age is not None and 0.0 <= age <= er.FRESH_QUOTE_AGE_S
             and at_or_past_target(entry, bid, target)]
    if not fresh:
        return None
    at, bid = min(fresh, key=lambda f: f[0])
    return {"at": at, "bid": bid, "seconds_to_sale": max((closed_at - at).total_seconds(), 0.0)}


def _paper_card(trip: Any, *, posts: Sequence[Mapping[str, Any]], paths: Mapping[Any, Any] | None, features: Sequence[Mapping[str, Any]],
                settings: Mapping[str, Any], entry_records: Mapping[str, Any] | None = None) -> TradeCard:
    why_bought = dict(getattr(trip, "why_bought", None) or {})
    why_sold = dict(getattr(trip, "why_sold", None) or {})
    strategy = str(why_bought.get("strategy") or "unattributed")
    reason = str(why_sold.get("reason") or "unknown")
    entry, exit_price = float(trip.entry_price), float(trip.exit_price)
    is_lt = strategy == "long_term"
    stop = er._fraction(settings, "long_term_stop_fraction", upper=1.0) if is_lt else None
    target = er._fraction(settings, "long_term_take_profit_fraction") if is_lt else None
    # the post-mortem row of THIS trip: by order ids when both are known, else by contract and close time
    post = None
    for p in posts:
        if trip.entry_order_id and trip.exit_order_id:
            if p.get("entry_order_id") == trip.entry_order_id and p.get("exit_order_id") == trip.exit_order_id:
                post = p
                break
        elif p.get("occ_symbol") == trip.occ_symbol:
            closed = er._aware(p.get("closed_at"))
            if closed is not None and abs((closed - trip.closed_at).total_seconds()) <= 120.0:
                post = p
                break
    split_why = None
    split = None
    if post is not None:
        if post.get("status") in ("complete", "partial"):
            split = {k: _num(post.get(k)) for k in ("move_usd", "volatility_usd", "decay_usd", "spread_usd", "venue_fill_usd",
                                                    "unexplained_usd")}
        else:
            split_why = f"post-mortem {post.get('status')}: {post.get('why') or 'no reason stored'}"
    path_obj = (paths or {}).get((trip.occ_symbol, trip.closed_at)) if paths is not None else None
    path: dict[str, Any] = {}
    if path_obj is not None:
        bids = [(at, bid, age) for at, bid, age in path_obj.samples if bid is not None]
        if bids:
            low = min(bids, key=lambda b: b[1])
            high = max(bids, key=lambda b: b[1])
            path.update(low_bid=low[1], low_at=low[0], high_bid=high[1], high_at=high[0], samples=len(path_obj.samples))
            if stop is not None:
                path["stop_line"] = entry * (1.0 - stop)
        fresh = _fresh_at_target(entry, target, path_obj.samples, trip.closed_at)
        if fresh is not None:
            path["first_fresh_at_target"] = fresh
        if reason == er.OPERATOR_SELL_REASON and target is not None:
            path["after_level"] = entry * (1.0 + target)
            path["after_samples"] = len(path_obj.after)
            path["after_at_target"] = sum(1 for _m, bid in path_obj.after if bid is not None and at_or_past_target(entry, bid, target))
            path["after_reached_target"] = None if not path_obj.after else path["after_at_target"] > 0
            path["hindsight"] = True
    # the reasoning sentence and the entry quote, from long_term_decision_features
    readings: dict[str, Any] = {}
    quote_age = None
    if is_lt:
        near = [f for f in features if f.get("occ_symbol") == trip.occ_symbol and (at := er._aware(f.get("cycle_at"))) is not None
                and dt.timedelta(0) <= trip.opened_at - at <= dt.timedelta(minutes=15)]
        if near:
            f = max(near, key=lambda x: er._aware(x["cycle_at"]))
            readings = {k: f.get(k) for k in ("why", "direction", "dte", "target_dte", "delta", "cost", "spread_fraction", "fires_today")}
            quote_age = _num(f.get("quote_age_s"))
    meta = dict(why_bought.get("long_term") or {}) if isinstance(why_bought.get("long_term"), Mapping) else {}
    # The entry record of the entry order (LONG-TERM-ENTRY-RECORD): by order id from the review's read of `order_events`
    # (a trip's `why_bought` does not carry `meta.long_term`), else from `why_bought` when a caller put it there.
    record = None
    if is_lt:
        record = (entry_records or {}).get(getattr(trip, "entry_order_id", None))
        if record is None:
            record = meta.get("entry_record")
    # The entry context: the record's own sentence, then the reachable range of the day at the buy (REACHABLE-RANGE, option B, 26 Nov
    # 2026: ``reach_text`` is ``None`` for a record that is not a table or that faulted as a whole, which the sentence already says).
    context = ""
    if is_lt:
        context = er.entry_record_text(record)
        reach = reach_lines.reach_text(record)
        if reach is not None:
            context = f"{context}; {reach}"
    clauses, missing = _paper_clauses(entry=entry, exit_price=exit_price, reason=reason, path=path, split=split, stop=stop, target=target,
                                      split_why=split_why, is_long_term=is_lt, sold_detail=str(why_sold.get("detail") or ""))
    went = _cap(clauses)
    held = float(trip.held_minutes)
    return TradeCard(
        strategy=strategy, kind="paper", label=PAPER_LABEL, source="round trip" + (f" {trip.entry_order_id}>{trip.exit_order_id}"
                                                                                       if trip.entry_order_id else ""),
        independent=True, repeats=1, first_at=trip.opened_at, last_at=trip.closed_at, contract=trip.occ_symbol,
        quantity=int(trip.quantity), entered_at=trip.opened_at, entry_price=entry, entry_basis="fill", entry_quote_age_s=quote_age,
        book_tier=meta.get("book_tier"), exited_at=trip.closed_at, exit_price=exit_price, exit_reason=reason, held_minutes=held,
        gross=_num(trip.gross), fees=_num(trip.fees), net=_num(trip.net), fee_basis="after fees",
        pnl_pct=(exit_price - entry) / entry if entry else None, signal=strategy, readings=readings, path=path, cost_split=split,
        went=went, went_text="; ".join(c.text for c in went), missing=tuple(missing),
        entry_context=context,
        entry_record=record if isinstance(record, Mapping) else None)


# --------------------------------------------------------------------------------------------------------- practice cards
def _strategy(row: PredictionRow) -> str:
    """The strategy of a prediction row. `eod_review.strategy_of_row` names a desk what-if row (``<tag>_below_bar``) by its own signal, on
    purpose, so that no learner counts it as the desk's record; a trade BOOK lists it under the desk."""
    return "signal_desk" if row.signal in er.DESK_BELOW_BAR_SIGNALS else er.strategy_of_row(row)


def _tag(signal: str | None) -> str:
    return str(signal or "").replace("_below_bar", "").replace("_inverted", "")


LT_JOIN_SECONDS = 2.0
"""A refused `long_term` pick's `long_term_prediction` row and its `long_term_decision_features` row are written in the same cycle; the card
joins them on the contract and a cycle time within this many seconds (DR-LEARN fix round 1, review SHOULD-FIX-5)."""


def _long_term_readings(win: PredictionRow, long_term_features: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    near = []
    for f in long_term_features:
        at = er._aware(f.get("cycle_at")) if not isinstance(f.get("cycle_at"), dt.datetime) else f.get("cycle_at")
        if f.get("occ_symbol") == win.occ_symbol and at is not None and abs((at - win.cycle_at).total_seconds()) <= LT_JOIN_SECONDS:
            near.append((abs((at - win.cycle_at).total_seconds()), f))
    if not near:
        return {}
    f = min(near, key=lambda x: x[0])[1]
    return {k: f.get(k) for k in ("why", "direction", "dte", "target_dte", "delta", "cost", "spread_fraction", "fires_today", "quote_age_s")}


def _practice_card(win: PredictionRow, *, group: Sequence[PredictionRow], kind: str, windows: Sequence[Any],
                   features: Mapping[Any, Any] | None, desk_readings: Mapping[Any, Any] | None, settings: Mapping[str, Any],
                   long_term_features: Sequence[Mapping[str, Any]] | None = None) -> TradeCard:
    strategy = _strategy(win)
    inside = [r for r in group if win.cycle_at <= r.cycle_at < win.resolve_after]
    graded = er.is_graded(win)
    readings: dict[str, Any] = {}
    missing: list[str] = []
    feat = (features or {}).get((win.cycle_at, win.occ_symbol, win.signal)) if features is not None else None
    if strategy == "opening_drive" and feat is not None:
        readings = {k: feat.get(k) for k in ("od_move", "od_adx", "od_macd_hist", "od_ema", "od_rsi", "od_why")}
    elif strategy == "macd_rsi" and feat is not None:
        readings = {k: feat.get(k) for k in ("mr_rsi", "mr_hist", "mr_hist_prev", "mr_adx", "mr_move_pct", "mr_move_mult", "mr_reason")}
    elif strategy == "signal_desk" and desk_readings is not None:
        d = desk_readings.get((win.cycle_at, _tag(win.signal)))
        if d is not None:
            readings = {k: d.get(k) for k in ("chart_rsi", "direction", "confidence", "why")}
    elif strategy == "long_term":
        if long_term_features is None:
            missing.append("the long_term decision features could not be read, so the readings it went in on are not shown")
        else:
            readings = _long_term_readings(win, long_term_features)
    if not readings and strategy in ("opening_drive", "macd_rsi", "signal_desk", "long_term") and not (
            strategy == "long_term" and long_term_features is None):
        missing.append("the readings it went in on were not recorded")
    spread = None
    if win.ask is not None and win.bid is not None and win.ask > 0:
        spread = (win.ask - win.bid) / win.ask
    net = win.pnl_dollars if graded else None
    clauses: list[Clause] = []
    if graded and spread is not None and win.entry_price:
        premium_move = (win.exit_price - win.entry_price) / win.entry_price if win.exit_price is not None else None
        if premium_move is not None:
            clauses.append(Clause("V11", f"entry spread {spread:.0%} of the ask; the premium {'fell' if premium_move < 0 else 'rose'} "
                                         f"{abs(premium_move):.0%} in {win.hold_hours:g} h"))
    if graded:
        missing.append("the underlying move at the exit was not read")
    else:
        missing.append("not graded yet")
    if missing:
        clauses.append(Clause("V12", "; ".join(missing)))
    went = _cap(clauses)
    degraded = er.row_excluded(win, windows) if windows else False
    exit_text = f"graded at the recorded bid after {win.hold_hours:g} h" if win.hold_hours is not None else "graded at the recorded bid"
    label = {"own": OWN_LABEL, "what_if": PRACTICE_LABEL}.get(kind, PRACTICE_LABEL)
    return TradeCard(
        strategy=strategy, kind=kind, label=label, source=f"{win.table} #{win.id}", independent=True, repeats=len(inside) or 1,
        first_at=min((r.cycle_at for r in inside), default=win.cycle_at), last_at=max((r.cycle_at for r in inside), default=win.cycle_at),
        degraded=degraded, graded_early=bool(win.graded_before_hold_ended), contract=win.occ_symbol, side=win.right, strike=win.strike,
        expiry=win.expiry, dte=win.dte, quantity=win.quantity, entered_at=win.cycle_at, entry_price=win.entry_price,
        entry_basis="recorded ask", entry_spread_share=spread, exited_at=win.exit_at if graded else None,
        exit_price=win.exit_price if graded else None, exit_reason=exit_text if graded else None,
        held_minutes=(win.hold_hours or 0.0) * 60.0 if graded and win.hold_hours is not None else None, net=net,
        fee_basis="before fees", pnl_pct=win.pnl_pct if graded else None, signal=win.signal, refusing_rule=win.refusing_rule,
        confidence=win.confidence, act_threshold=_num(settings.get("learning_act_threshold")), readings=readings, went=went,
        went_text="; ".join(c.text for c in went), missing=tuple(missing))


def _signal_card(bar: Mapping[str, Any], *, windows: Sequence[Any] = ()) -> TradeCard:
    closes = er._aware(bar.get("closes_at"))
    ret60, ret30 = _num(bar.get("ret_60m_bp")), _num(bar.get("ret_30m_bp"))
    clauses: list[Clause] = []
    missing: list[str] = []
    if ret60 is not None:
        right = ret60 > 0
        clauses.append(Clause("V10", f"the stock moved {ret60:+.1f} bp {'the right way' if right else 'the wrong way'} in an hour; "
                                     f"the ticket needs about {UNDERLYING_COST_BP:g} bp to cover its cost"))
    else:
        missing.append("the underlying move at +60 minutes was not graded (after the close, or still pending)")
    if missing:
        clauses.append(Clause("V12", "; ".join(missing)))
    went = _cap(clauses)
    outcome = str(bar.get("best_outcome") or bar.get("outcome") or "")
    return TradeCard(
        strategy="macd_rsi", kind="signal_only", label=SIGNAL_LABEL, source=f"macd_rsi_bar {bar.get('day')} {bar.get('bar_ts')}",
        independent=True, repeats=1, first_at=closes, last_at=closes, degraded=er.reading_in_windows(bar, windows) if windows else False,
        contract=bar.get("occ_symbol"), side={"call": "C", "put": "P"}.get(str(bar.get("side") or "")), entered_at=closes, entry_price=_num(bar.get("entry_ask")),
        entry_basis="recorded ask" if _num(bar.get("entry_ask")) is not None else None, underlying_bp=ret60, signal="macd_rsi",
        refusing_rule=outcome or None,
        readings={k: bar.get(k) for k in ("rsi", "hist", "hist_prev", "adx", "close", "move_pct", "move_mult", "reason")},
        path={"ret_30m_bp": ret30, "ret_60m_bp": ret60, "bid_30m": _num(bar.get("bid_30m")), "bid_60m": _num(bar.get("bid_60m"))},
        went=went, went_text="; ".join(c.text for c in went), missing=tuple(missing))


# --------------------------------------------------------------------------------------------------------- the book
def build_cards(day: dt.date, *, trips: Sequence[Any] | None, postmortems: Sequence[Mapping[str, Any]] | None,
                lot_paths: Mapping[Any, Any] | None, rows: Sequence[PredictionRow], features: Mapping[Any, Any] | None,
                macd_bars: Sequence[Mapping[str, Any]], desk_readings: Mapping[Any, Any] | None,
                long_term_features: Sequence[Mapping[str, Any]] | None, settings: Mapping[str, Any], windows: Sequence[Any] = (),
                entry_records: Mapping[str, Any] | None = None) -> TradeBook:
    """Every card of ``day``: the paper lots closed that Eastern day, then each stream's independent practice windows, then the raw
    `macd_rsi` signal bars. ``trips`` ``None`` means the round trips were not read (said in ``notes``, never an empty list)."""
    cards: list[TradeCard] = []
    notes: list[str] = []
    counts: dict[str, int] = {"paper_lots": 0, "practice_windows": 0, "practice_rows": 0, "macd_signal_bars": 0, "flat_ignored_bars": 0,
                              "mirror_rows_not_listed": 0, "experiment_rows_not_listed": 0}
    if trips is None:
        notes.append("the round trips were not read, so no paper lot is listed: unknown, not zero")
    else:
        lots = sorted((t for t in trips if getattr(t, "venue", None) == "webull" and t.closed_on == day), key=lambda t: t.closed_at)
        for trip in lots:
            cards.append(_paper_card(trip, posts=postmortems or (), paths=lot_paths, features=long_term_features or (), settings=settings,
                                     entry_records=entry_records))
        counts["paper_lots"] = len(lots)
        if postmortems is None:
            notes.append("the post-mortem rows were not read: no paper lot has a cost split")
        if lot_paths is None:
            notes.append("the lots' bid paths were not read: no paper lot has a path")
    by_stream: dict[tuple[str, str], list[PredictionRow]] = {}
    for row in rows:
        if row.market_date != day:
            continue
        if row.signal in ARM_SIGNALS or row.signal == RICH_LIFTED_SIGNAL:
            counts["experiment_rows_not_listed"] += 1
            continue
        if row.signal and "_inverted_below_bar" in row.signal:
            counts["mirror_rows_not_listed"] += 1
            continue
        strategy = _strategy(row)
        kind = er.kind_of_row(row)
        if strategy == "long_term" and row.risk_allowed:
            continue                                      # the real order is the paper card; the what-if of an allowed pick is a twin
        stream_key = (strategy, "own" if kind == "shadow" else "what_if")
        by_stream.setdefault(stream_key, []).append(row)
    for (_strategy_name, kind), group in sorted(by_stream.items()):
        counts["practice_rows"] += len(group)
        for win in er.independent_rows_in_total_order(group):
            cards.append(_practice_card(win, group=group, kind=kind, windows=windows, features=features, desk_readings=desk_readings,
                                        settings=settings, long_term_features=long_term_features))
            counts["practice_windows"] += 1
    own_macd = [c for c in cards if c.strategy == "macd_rsi" and c.kind == "own"]
    for bar in macd_bars:
        status = str(bar.get("status") or "")
        if status == "flat-ignored":
            counts["flat_ignored_bars"] += 1
            continue
        if status != "signal":
            continue
        closes = er._aware(bar.get("closes_at"))
        if any(c.contract == bar.get("occ_symbol") and bar.get("occ_symbol") and closes is not None and c.entered_at is not None
               and abs((c.entered_at - closes).total_seconds()) <= 600 for c in own_macd):
            continue                                       # the bar has an own row: that card holds it
        cards.append(_signal_card(bar, windows=windows))     # a bar inside a degraded window is listed and marked (fix round 1)
        counts["macd_signal_bars"] += 1
    return TradeBook(day, tuple(cards), counts, tuple(notes))


# --------------------------------------------------------------------------------------------------------- output
def card_json(card: TradeCard) -> dict[str, Any]:
    """One card as plain JSON (every field; ``None`` for an unknown)."""
    out: dict[str, Any] = {}
    for name in card.__dataclass_fields__:
        value = getattr(card, name)
        out[name] = [{"id": c.cid, "text": c.text} for c in value] if name == "went" else _json_value(value)
    return out


def _line(card: TradeCard) -> str:
    when = _clock(card.entered_at)
    who = "-" if card.contract is None else f"{card.contract} {card.side or ''}".strip()
    entry = "not recorded" if card.entry_price is None else f"${card.entry_price:.2f}"
    out = ("not recorded" if card.exit_price is None else f"${card.exit_price:.2f} {_clock(card.exited_at)}"
           + ("" if not card.exit_reason else f" ({card.exit_reason})"))
    if card.kind == "signal_only":
        money = "not recorded" if card.underlying_bp is None else f"{card.underlying_bp:+.1f} bp (underlying, 60 min)"
        out = "not graded in dollars"
    else:
        money = "not recorded" if card.net is None else f"{_money(card.net)} {card.fee_basis}"
    why = ", ".join(f"{k} {v:.4g}" if isinstance(v, float) else f"{k} {v}" for k, v in card.readings.items() if v is not None
                    and k not in ("why", "od_why", "mr_reason", "reason"))[:120] or (
        "-" if card.kind == "paper" else "not read" if any("could not be read" in m for m in card.missing) else "not recorded")
    repeats = f" [{card.repeats} rows in this window]" if card.repeats > 1 else ""
    flags = "".join([" DEGRADED" if card.degraded else "", " graded early" if card.graded_early else ""])
    refused = f" refused by {card.refusing_rule}" if card.refusing_rule and card.kind != "paper" else ""
    return (f"| {when} | {card.kind}{flags} | {who}{refused} | {entry} | {out} | {money} | {why} | "
            f"{card.went_text or 'not recorded'}{repeats} |")


def render_cards(book: TradeBook) -> list[str]:
    """The day file's section "1c": one table a strategy, paper first, then the practice trades apart. A short rule at the top says the
    labels."""
    out = [
        "Labels: **paper** = a real order on the paper account, net AFTER fees; **practice** = a modelled one-hour grade of what the rule "
        "would have bought, net BEFORE fees (it holds no fee); **signal only** = a raw MACD/RSI signal graded on the underlying in basis "
        "points, before any option cost. A practice trade is an independent window (a one-hour hold, no overlap): repeats are counted in "
        "their window, never listed as trades. A degraded row is listed and marked. A sentence says what the recorded prices show, never a "
        "cause they do not show.",
        "",
        "Counts: " + ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in book.counts.items()) + ".",
    ]
    out.extend(f"- {n}" for n in book.notes)
    order = {"paper": 0, "own": 1, "what_if": 2, "signal_only": 3}
    strategies = sorted({c.strategy for c in book.cards}, key=lambda s: (s != "long_term", s))
    if not book.cards:
        out.append("")
        out.append("No trade, window or signal was listed for this day.")
        return out
    for strategy in strategies:
        mine = sorted((c for c in book.cards if c.strategy == strategy), key=lambda c: (order.get(c.kind, 9), c.entered_at or dt.datetime.min.replace(tzinfo=dt.UTC)))
        out.extend(["", f"**Trades of `{strategy}`**", "", "| Entered | Kind | Contract | In | Out | Money | Why in | What went right or wrong |",
                    "|---|---|---|---|---|---|---|---|"])
        out.extend(_line(c) for c in mine)
        context = [c for c in mine if c.kind == "paper" and c.entry_context]
        if context:                 # LONG-TERM-ENTRY-RECORD: what the market looked like at each paper buy (a record, never a score)
            out.append("")
            out.extend(f"- Entry context of {c.contract or 'the lot'} ({_clock(c.entered_at)}): {c.entry_context}." for c in context)
    return out
