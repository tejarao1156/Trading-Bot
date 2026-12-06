"""The rule loop's session replay: rules in, recorded book and bars in, virtual lots out.

LEARNING-LOOP T1.4 and T3.1 (17 Nov 2026), registers R2a-F2, R2b-S4, R2b-S5, R2c-B4, R3b-S12.
This is a third session loop (the plan says so): it neither wraps ``replay_session`` (which walks
a bought-data file) nor ``Backtester`` (a guard forbids a caller). It reuses the replay engine's
parts, so a replayed lot is managed and charged as a live one is:

* the **exit ladder** (``ExitLadder``): decide on an observation, fill on the next, never carry
  a withdrawn exit; for a ``long_term`` rule the decision hook runs ``long_term_exits.decide``;
* the **risk engine**, rule by rule, through ``_risk_verdict`` (the live rule list) with the order
  tagged ``long_term`` for a long_term rule, so R16's carve-out, R20, R21 and R22 act as live, and the
  account recomputed for EVERY candidate from the rule's own virtual book across nights.
  **R7 is not enforced for a ``long_term`` BUY when the rule's frozen config says paper,
  ``paper_friction_budget_enabled`` false and ``long_term_mode`` act, as ``Engine._rule_context``
  does** (PAPER-LOSS-HALTS-OFF, 18 Nov 2026; REPLAY-R7, 24 Nov 2026): the freeze is read, never the host.
  Every other base, and every other case, keeps R7;
* the **fee schedule** (``round_trip_fees``) and the pessimistic fill: buy at the next
  observation's ask (never above the limit), sell at the bid, one contract a lot, displayed size
  required.

**One rule, one virtual book.** Each rule version (``<rule_id>.v<N>.<hash>``) has its own cash,
lots, daily counters and cool-offs. Rules never see each other. Rules with the same base share
the entry reading only (``interpret.read_base``).

**Lots are carried night to night** in a JSON state file (:class:`CarryState`). Lots of an old
rule version run out under that version. A lot whose contract is absent from the recorded book
for three sessions closes at its intrinsic value from the last recorded spot, labelled
``modelled`` (a stale bid is never used as a fill; register R3b-S12). A lot past its expiry
settles at intrinsic value from the recorded spot of its expiry day, labelled ``modelled``.

**Judged and degraded sessions** (T3.1 as corrected by R2c-B4). A SESSION is judged when the
judging tier covers at least ``COVERAGE_FLOOR`` of its minutes. A RULE's session is judged when
the session is, and every lot THAT RULE holds open has a bid no older than its band's own
measured 90th-percentile quote age: one rule's unpriced lot never changes another rule's result
(G7 review B3). A degraded session is not judged and adds nothing to the clock, but **no P&L is
dropped**: the change across it is carried into the next judged session's net, and a lot that
closes in it is counted there. A lot OPENED in a degraded session is "not counted", with all its
P&L, in every session. The share of a session's net that came from carried, modelled or stale
prices is reported beside it.

**Session net** = the net of lots closed in the session plus the change in the bid mark of lots
still open, one contract a lot, fees charged. A lot's contributions telescope: the sessions of its
life add up to its whole net. Marking is a valuation, never a lesson (CLAUDE.md section 5).

Nothing here places an order, writes a setting, opens a socket or writes under the live data
folder: the book and the bars are read, the state and the result are written where the caller says.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import math
import os
import tempfile
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any

from tbot.compute.timeto import market_date
from tbot.config import paper_r7_off
from tbot.market_calendar import ET, can_submit_order, session_for
from tbot.research.intraday_exit_replay import (
    _RULE_NAMES_RUN,
    ExitLadder,
    ReplayConfig,
    _intent,
    _ReplayBook,
    _risk_verdict,
    long_term_decide_fn,
    round_trip_fees,
)
from tbot.risk.exit_arms import ArmState, giveback_step
from tbot.risk.exits import (
    COOLOFF_AFTER_PROFIT,
    ExitDecision,
    ExitReason,
    MacdRsiExitVerdict,
    SpotTrail,
    TrendVerdict,
    donchian_trend_verdict,
    fresh_printed_bid,
    sellable_mark,
    too_late_to_open,
)
from tbot.risk.order import UNKNOWN_RIGHT, AccountState, Side
from tbot.risk.rules import LONG_TERM, RULES, RuleContext, evaluate
from tbot.shadow_learning.compute import macd_rsi as macd_rsi_strategy
from tbot.shadow_learning.rules import adapters, interpret
from tbot.shadow_learning.rules.frozen import apply_boot_derivations
from tbot.shadow_learning.rules.research import controls, floor_ride, inputs

__all__ = [
    "DATA_END", "OUT_OF_BAND", "SETTLED", "CarryState", "Lot", "ReplayParams", "RuleSession",
    "SessionResult", "StateError", "load_state", "previous_session", "replay_session",
    "rule_key", "save_state",
]

log = logging.getLogger(__name__)
_RIDE_FAULTS_LOGGED: set[str] = set()

SCHEMA = 1
OUT_OF_BAND_SESSIONS = 3
"""A lot whose contract is missing from the recorded book for this many sessions is closed."""

DATA_END = "data_end"
OUT_OF_BAND = "out_of_band"
SETTLED = "expiry_settled"

R17_RULE_NAME = "r17_no_premium_across_earnings"
_RULES_WITHOUT_R17 = tuple(f for f in RULES
                           if f.__name__ in _RULE_NAMES_RUN and f.__name__ != R17_RULE_NAME)
"""The live rule list a replay of a session before ``R17_APPLIED_FROM`` runs: R17 cannot answer
for those dates (its calendar starts there), and its refusal would be the calendar's, not a
rule's. The result says so."""


class StateError(RuntimeError):
    """The carry state cannot be used (wrong schema, a session out of order, a missing spot)."""


@dataclass(frozen=True)
class ReplayParams:
    """What a replay says out loud instead of reading from the host."""

    float_dollars: float = 5000.0
    """The virtual book's float, per rule. The frozen config holds the declared capital setting
    and not the capital-ledger float the bot actually runs on; 5,000 is the float since the
    19 Oct 2026 deposit and is said here, not read."""
    gap_cycles: float = 3.0
    """Cycles of silence that end a snapshot's coverage (the book reader's own degraded
    multiple)."""


# ------------------------------------------------------------------------------- the lot
@dataclass
class Lot:
    """One virtual lot: one contract, bought at the ask, sold at the bid."""

    rule_key: str
    lot_no: int
    occ: str
    right: str
    strike: float
    expiry: dt.date
    opened_at: dt.datetime
    opened_session: dt.date
    entry_ask: float
    entry_mid: float | None
    entry_spread: float | None
    buy_fees: float
    counted: bool = True
    mark_bid: float = 0.0
    """The bid this lot was last valued at (its entry ask on the day it opened: the spread paid at
    entry is realised then). The next valuation counts the change from it."""
    mark_at: dt.datetime | None = None
    sessions_out_of_band: int = 0
    arm_high: float | None = None
    net_so_far: float = 0.0
    arm: str | None = None
    """``S`` or ``R`` for a control lot (plan T1.5); ``None`` for a rule's own lot."""
    parent_lot_no: int | None = None
    """The rule lot a control lot was drawn for."""
    status: str = "open"
    closed_at: dt.datetime | None = None
    closed_session: dt.date | None = None
    exit_bid: float | None = None
    exit_reason: str | None = None
    exit_detail: str = ""
    sell_fees: float = 0.0
    price_basis: str = "recorded"
    entry_spot: float | None = None
    """The underlying's price when the lot filled, for the exit value record (the move since
    entry). ``None`` when the row carried none: unknown is not zero."""
    peak_bid: float | None = None
    """The highest bid seen since the fill, kept by the exit recorder when one is attached."""

    @property
    def pnl(self) -> float | None:
        """The lot's whole net, once closed: exit minus entry, both fees, one contract."""
        if self.exit_bid is None:
            return None
        return (self.exit_bid - self.entry_ask) * 100.0 - self.buy_fees - self.sell_fees

    def to_json(self) -> dict[str, Any]:
        out = asdict(self)
        for key in ("expiry", "opened_session", "closed_session"):
            out[key] = None if out[key] is None else out[key].isoformat()
        for key in ("opened_at", "mark_at", "closed_at"):
            out[key] = None if out[key] is None else out[key].isoformat()
        out["pnl"] = self.pnl
        return out

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> Lot:
        data = dict(data)
        data.pop("pnl", None)
        for key in ("expiry", "opened_session", "closed_session"):
            data[key] = None if data[key] is None else dt.date.fromisoformat(data[key])
        for key in ("opened_at", "mark_at", "closed_at"):
            data[key] = None if data[key] is None else dt.datetime.fromisoformat(data[key])
        return cls(**data)


# --------------------------------------------------------------------------- the carry state
@dataclass
class RuleState:
    """What one rule version carries from one session to the next."""

    next_lot_no: int = 1
    pending_net: float = 0.0
    """Net of degraded sessions not yet put into a judged session (R2c-B4)."""
    open_lots: list[Lot] = field(default_factory=list)


@dataclass
class CarryState:
    """The lots and carried net of every rule version, and the spot of every replayed session."""

    tier: str = adapters.JUDGING_TIER
    last_session: dt.date | None = None
    rules: dict[str, RuleState] = field(default_factory=dict)
    spot_by_date: dict[str, float] = field(default_factory=dict)

    def rule(self, key: str) -> RuleState:
        return self.rules.setdefault(key, RuleState())


def save_state(state: CarryState, path: str | Path) -> None:
    """Write the state through a temporary file and a rename, so a crash never leaves half."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    body = {
        "schema": SCHEMA, "tier": state.tier,
        "last_session": None if state.last_session is None else state.last_session.isoformat(),
        "spot_by_date": state.spot_by_date,
        "rules": {key: {"next_lot_no": r.next_lot_no, "pending_net": r.pending_net,
                        "open_lots": [lot.to_json() for lot in r.open_lots]}
                  for key, r in sorted(state.rules.items())},
    }
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=target.name, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(body, handle, sort_keys=True, indent=1)
            handle.write("\n")
        os.replace(tmp, target)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def load_state(path: str | Path) -> CarryState:
    """Read the state, or a fresh one when the file does not exist. A damaged file is an error."""
    target = Path(path)
    if not target.exists():
        return CarryState()
    try:
        body = json.loads(target.read_text(encoding="utf-8"))
        if body.get("schema") != SCHEMA:
            raise StateError(f"{target}: schema {body.get('schema')!r} is not {SCHEMA}")
        state = CarryState(
            tier=body["tier"],
            last_session=(None if body["last_session"] is None
                          else dt.date.fromisoformat(body["last_session"])),
            spot_by_date={str(k): float(v) for k, v in body["spot_by_date"].items()})
        for key, raw in body["rules"].items():
            state.rules[key] = RuleState(
                next_lot_no=int(raw["next_lot_no"]), pending_net=float(raw["pending_net"]),
                open_lots=[Lot.from_json(lot) for lot in raw["open_lots"]])
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise StateError(f"{target} cannot be read as the replay's carry state: {exc}") from exc
    return state


def previous_session(day: dt.date) -> dt.date:
    """The trading session before ``day`` (the exchange calendar, never a weekday guess)."""
    cursor = day
    for _ in range(14):
        cursor -= dt.timedelta(days=1)
        if session_for(cursor) is not None:
            return cursor
    raise ValueError(f"no session in the 14 days before {day}")


def rule_key(plan: interpret.Plan) -> str:
    """``<rule_id>.v<version>.<hash>``: a rule version runs out under its own key."""
    rule = plan.rule
    return f"{rule.rule_id}.v{rule.version}.{(rule.rule_hash or 'nohash')[:12]}"


# ---------------------------------------------------------------------------- the results
@dataclass
class RuleSession:
    """One rule version's session: lots, net, why no trade."""

    rule_key: str
    rule_id: str
    session: dt.date
    judged: bool
    lots_opened: list[dict[str, Any]] = field(default_factory=list)
    lots_closed: list[dict[str, Any]] = field(default_factory=list)
    lots_open_at_end: list[dict[str, Any]] = field(default_factory=list)
    lots_not_counted: list[dict[str, Any]] = field(default_factory=list)
    raw_net: float = 0.0
    closed_lot_net: float = 0.0
    carried_in_net: float = 0.0
    session_net: float | None = None
    modelled_net: float = 0.0
    stale_marks: int = 0
    exposure: bool = False
    stage_counts: dict[str, int] = field(default_factory=dict)
    refusals: dict[str, int] = field(default_factory=dict)
    unfilled: dict[str, int] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    not_as_live: list[str] = field(default_factory=list)
    reason_for_no_trade: str | None = None
    degraded_reasons: list[str] = field(default_factory=list)
    """Why THIS rule's session was not judged although the session itself was: an open lot of this
    rule's own that no fresh bid could value. Empty when the rule is judged."""
    not_point_in_time: bool = False
    """True when the session's bars were read at the instant the recording marked them final,
    hours after their minute (a late-final session, 28 Sep to 1 Oct 2026). It is on the input
    record too; it is carried here so a result read alone cannot be taken for a normal one."""
    point_in_time_note: str | None = None
    contributions: dict[str, float] = field(default_factory=dict)
    """Each counted lot's contribution to ``raw_net`` this session, by lot number."""
    control_contributions: list[list] = field(default_factory=list)
    """For a control book: ``[arm, parent lot number, contribution]`` of each counted lot."""
    paired: dict[str, Any] = field(default_factory=dict)
    """The paired score against each arm's controls (plan T1.5), per exposure session."""
    controls: dict[str, Any] = field(default_factory=dict)
    """A summary of this rule's control lots this session."""

    def to_json(self) -> dict[str, Any]:
        out = asdict(self)
        out["session"] = self.session.isoformat()
        return out


@dataclass
class SessionResult:
    """The replay of one session for every rule asked."""

    session: dt.date
    judged: bool
    coverage: float
    coverage_gap_s: float
    degraded_reasons: list[str]
    input: dict[str, Any]
    rules_not_applied: list[str]
    rules: dict[str, RuleSession]

    def to_json(self) -> dict[str, Any]:
        return {"schema": SCHEMA, "session": self.session.isoformat(), "judged": self.judged,
                "coverage": self.coverage, "coverage_gap_s": self.coverage_gap_s,
                "degraded_reasons": self.degraded_reasons, "input": self.input,
                "rules_not_applied": self.rules_not_applied,
                "rules": {key: r.to_json() for key, r in sorted(self.rules.items())}}


# ------------------------------------------------------------------------ one rule's run
@dataclass
class _Pending:
    occ: str
    limit: float
    decided_at: dt.datetime
    signal_key: str | None
    fire_move: float | None
    quote_dte: int


class _LotCtx:
    """What a lot's decision hook reads: the view and the row of the observation being run."""

    def __init__(self) -> None:
        self.view: interpret.View | None = None
        self.row: Any = None
        self.rules: Any = None
        self.giveback: Any = None
        self.ride_known: bool = False
        """Whether this lot's peak can be known: True for a lot opened in THIS session (every observation since
        the fill was seen), False for a lot carried from an earlier night. The peak lives here and not on
        :class:`Lot`, so the carry-state JSON reads the same under the old and the new code (L3-3)."""
        self.ride_peak: float | None = None
        """The highest fresh printed bid since the fill, for a ``floor_ride`` rule; ``None`` while unknown."""


@dataclass
class _Run:
    plan: interpret.Plan
    key: str
    cfg: ReplayConfig
    book: _ReplayBook
    state: RuleState
    session: dt.date
    new_marks: dict[int, float] = field(default_factory=dict)
    open_lots: list[Lot] = field(default_factory=list)
    closed_lots: list[Lot] = field(default_factory=list)
    opened_lots: list[Lot] = field(default_factory=list)
    pending: _Pending | None = None
    fires_today: int = 0
    last_sale_at: dt.datetime | None = None
    last_fire: tuple[dt.datetime, float | None] | None = None
    last_fire_bet: str | None = None
    """The side of ``last_fire`` (``up`` for a call, ``down`` for a put), read from the lot the
    fill opened: the signal desk's refire gap holds a same-direction re-entry only."""
    cooled: dict[str, dt.datetime] = field(default_factory=dict)
    taken_signals: set[str] = field(default_factory=set)
    ladders: dict[int, ExitLadder] = field(default_factory=dict)
    ctxs: dict[int, _LotCtx] = field(default_factory=dict)
    stage_counts: Counter = field(default_factory=Counter)
    refusals: Counter = field(default_factory=Counter)
    unfilled: Counter = field(default_factory=Counter)
    last_bid: dict[int, tuple[dt.datetime, float]] = field(default_factory=dict)
    seen_occ: set[str] = field(default_factory=set)
    notes: list[str] = field(default_factory=list)
    unflattened: list[str] = field(default_factory=list)
    """Lots of a rule that may not stay overnight that the recording ended on and no bid could
    stand in for the sale of: the rule's session is not judged."""
    contributions: dict[int, float] = field(default_factory=dict)
    is_control: bool = False
    controls: _Run | None = None
    obs_times: tuple = ()
    schedule: dict = field(default_factory=dict)
    """Control entries to decide, by observation instant: ``(entry, parent lot, parent right)``."""
    control_pending: list = field(default_factory=list)
    controls_planned: int = 0
    observer: Any = None
    """The exit recorder (``exit_record.ExitRecorder``) or ``None``; never set on a control run:
    controls get no exit value record (plan T1.5)."""
    run_out: bool = False
    """True for a rule version that may only run its open lots out: no new entry is decided (a
    retired rule, or the older version of a rule: a retire never closes a lot early)."""

    def rule_book(self, now: dt.datetime) -> interpret.RuleBook:
        return interpret.RuleBook(
            open_occ=frozenset(lot.occ for lot in self.open_lots), open_lots=len(self.open_lots),
            fires_today=self.fires_today, last_sale_at=self.last_sale_at,
            cooled={k: v for k, v in self.cooled.items() if v > now},
            taken_signals=frozenset(self.taken_signals), last_fire=self.last_fire,
            last_fire_bet=self.last_fire_bet)

    def held_cost(self) -> dict[str, float]:
        held: dict[str, float] = {}
        for lot in self.open_lots:
            held[lot.occ] = held.get(lot.occ, 0.0) + lot.entry_ask * 100.0
        return held


def _replay_config(plan: interpret.Plan) -> ReplayConfig:
    # The configuration the risk rules read is the bot's own AFTER app.build's two changes
    # (RULES-3): R9 at the live 300 s, not at a frozen row's 1,200 s. Applied here as well as at
    # the freeze because a rule registered before that fix still carries 1,200.
    plain = apply_boot_derivations(plan.plain)
    return ReplayConfig(
        max_cost_per_contract=float(plain["max_cost_per_contract"]),
        min_premium=float(plain["min_premium"]),
        max_spread_fraction=float(plain["max_spread_fraction"]),
        min_open_interest=int(plain["min_open_interest"]),
        max_concurrent_positions=int(plain["max_concurrent_positions"]),
        max_dte=int(plain["max_dte"]), contracts_per_trade=1, entry_stride_minutes=1,
        profile=str(plain["profile"]), live=plain)


# ---------------------------------------------------------------------- the exit machinery
PROFIT_COOLOFF_REASONS = frozenset({str(r) for r in COOLOFF_AFTER_PROFIT}
                                   | {"long_term_target", "long_term_floor", "long_term_ride"})
"""The exit reasons after which a profitable sale holds its contract for the re-buy window: the shared ladder's
profit sales, the live ``long_term`` target, and the two ``floor_ride`` sales (L3-3), which are profit sales of
the same kind."""


def _floor_ride_step(plan: interpret.Plan, ctx: _LotCtx, lot: Lot, decision: ExitDecision, *, now: dt.datetime,
                     entry_price: float, sellable: float | None, printed_bid: float | None,
                     quote_age_s: float | None) -> ExitDecision | None:
    """The ``floor_ride`` rung's reading of one observation, or ``None`` for "the base's decision stands".

    Only the base's TARGET and HOLD are reinterpreted. A stop, an expiry, an event flatten, a max hold, a
    session end or an unpriceable lot passes through untouched, so no fault and no verdict here can skip the
    stop. The peak rises only on a FRESH PRINTED bid, and only for a lot whose whole life was seen
    (``ctx.ride_known``); a carried lot sells at the fixed target."""
    rules = ctx.rules
    view = ctx.view
    if rules is None or view is None:
        return None
    reason = str(decision.reason)
    if decision.should_close and reason != "long_term_target":
        return None
    bid = fresh_printed_bid(sellable, printed_bid, quote_age_s, rules)
    if ctx.ride_known:
        ctx.ride_peak = floor_ride.next_peak(ctx.ride_peak, bid)
    verdict = floor_ride.decide(
        floor_ride.PROFILES[plan.exit.floor_ride or "g1"], entry_price=entry_price, bid=bid,
        peak=ctx.ride_peak if ctx.ride_known else None, target_hit=reason == "long_term_target",
        bars5=tuple(view.features.closed_five_minute), opened_at=lot.opened_at, now=now, right=lot.right)
    if verdict is None:
        return None
    if verdict.action == "sell":
        return ExitDecision(verdict.reason, verdict.detail, urgency="immediate")
    flat_at = interpret.flatten_at(plan, now, rules)
    if flat_at is not None and now >= flat_at:              # the ride never passes the 15:40 sale
        return ExitDecision(ExitReason.SESSION_END,
                            f"the rule may not stay overnight; flatten from {flat_at.astimezone(ET):%H:%M} ET "
                            "(the ride does not pass it)", urgency="immediate")
    return ExitDecision(ExitReason.HOLD, verdict.detail)


def _long_term_exit(plan: interpret.Plan, ctx: _LotCtx, lot: Lot, trend_closes) -> Any:
    """The decision hook for a long_term rule's lot: long_term's own exit, then the rule's own
    additions. Arguments to the long_term call: the frozen values, the date function, the
    profile; nothing of another strategy (the long_term guard reads this shape)."""
    base = long_term_decide_fn(config=plan.plain, next_event_date=inputs.next_event_date,
                               profile=interpret.long_term_profile_for(plan))

    def decide(*, now: dt.datetime, entry_price: float, mark: float | None,
               sellable: float | None, opened_at: dt.datetime, expiry: dt.date | None,
               printed_bid: float | None, quote_age_s: float | None) -> ExitDecision:
        decision = base(now=now, entry_price=entry_price, mark=mark, sellable=sellable,
                        opened_at=opened_at, expiry=expiry, printed_bid=printed_bid,
                        quote_age_s=quote_age_s)
        if plan.exit.floor_ride is not None:
            try:
                ridden = _floor_ride_step(plan, ctx, lot, decision, now=now, entry_price=entry_price,
                                          sellable=sellable, printed_bid=printed_bid, quote_age_s=quote_age_s)
            except Exception as exc:                       # a fault in the rung never skips the stop
                if type(exc).__name__ not in _RIDE_FAULTS_LOGGED:       # once per cause, not once per row
                    _RIDE_FAULTS_LOGGED.add(type(exc).__name__)
                    log.exception("floor_ride: the rung raised; the live long_term decision stands")
                ridden = None
            if ridden is not None:
                return ridden
        view = ctx.view
        if decision.should_close:
            if interpret.is_target_reason(decision.reason) and view is not None:
                holds, why = interpret.hold_while_holds(plan, view, lot.right)
                if holds:
                    return ExitDecision(ExitReason.HOLD, f"held past the target: {why}")
            return decision
        rules = ctx.rules
        if rules is None or view is None:
            return decision
        flat_at = interpret.flatten_at(plan, now, rules)
        if flat_at is not None and now >= flat_at:
            return ExitDecision(ExitReason.SESSION_END,
                                f"the rule may not stay overnight; flatten from "
                                f"{flat_at.astimezone(ET):%H:%M} ET", urgency="immediate")
        bid = fresh_printed_bid(sellable, printed_bid, quote_age_s, rules)
        if bid is None:
            return decision
        sell_fee = round_trip_fees(market_date(now), 1, bid)[1]
        gain = (bid - entry_price) * 100.0 - sell_fee
        if plan.exit.trend_turn_bars is not None and gain > 0.0:
            verdict = donchian_trend_verdict(
                occ_symbol=lot.occ, closes=trend_closes(), opened_at=opened_at,
                n=plan.exit.trend_turn_bars, rules=rules)
            if verdict.fired and _bar_closed(verdict, now, opened_at):
                return ExitDecision(ExitReason.TREND,
                                    f"the closed bars broke their {plan.exit.trend_turn_bars}-bar "
                                    f"channel against the lot; {verdict.reason}",
                                    urgency="immediate")
        giveback = getattr(ctx, "giveback", None)
        if plan.exit.give_back_fraction is not None and giveback is not None \
                and giveback.fired is True and gain > 0.0:
            return ExitDecision(ExitReason.GIVEBACK,
                                f"a gain was given back from its peak; {giveback.why}",
                                urgency="immediate")
        return decision

    return decide


def _bar_closed(verdict: TrendVerdict, now: dt.datetime, opened_at: dt.datetime) -> bool:
    if verdict.bar_ts is None:
        return False
    return verdict.bar_ts >= opened_at and verdict.bar_ts + dt.timedelta(minutes=1) <= now


def _closes(view: interpret.View) -> list[tuple[dt.datetime, float]]:
    return view.closes()


def _macd_verdict(plan: interpret.Plan, lot: Lot, view: interpret.View, now: dt.datetime,
                  rules) -> MacdRsiExitVerdict | None:
    """The MACD/RSI strategy's own reading of one of its lots (only that strategy's lots)."""
    if plan.base != "macd_rsi" or not rules.macd_rsi_exit_enabled:
        return None
    profile = macd_rsi_strategy.profile_from_config(plan.plain, view.series1.symbol)
    side = "call" if lot.right == "C" else "put"
    reading = macd_rsi_strategy.exit_reading(
        side, list(view.features.closed_one_minute), opened_at=lot.opened_at, now=now,
        profile=profile)
    return MacdRsiExitVerdict(fired=reading.fired, bar_closes_at=reading.bar_closes_at,
                              reason=reading.why)


# ------------------------------------------------------------------------- the loop proper
def replay_session(frozen: inputs.FrozenInput, plans: list[interpret.Plan], state: CarryState, *,
                   params: ReplayParams | None = None, allow_gap: bool = False,
                   observer: Any = None, run_out: frozenset[str] = frozenset()) -> SessionResult:
    """Replay one session for every plan, carrying lots on ``state`` (which is updated).

    Sessions must be replayed in date order: a state whose last session is not the session
    before this one is refused (``allow_gap`` says the sessions in between are known to hold no
    recorded book and are being skipped on purpose). The caller saves ``state`` only on success.

    ``observer`` (the nightly's exit recorder) is told of every priced observation of a rule's own
    lots and of every observation's quotes; it changes no decision. ``run_out`` names rule keys
    (:func:`rule_key`) that may manage their open lots and decide no new entry.
    """
    params = params or ReplayParams()
    if state.tier != frozen.tier:
        raise StateError(f"the state is for tier {state.tier!r}, the input is {frozen.tier!r}")
    if state.last_session is not None:
        if state.last_session >= frozen.session:
            raise StateError(f"{frozen.session} was already replayed (state is at "
                             f"{state.last_session})")
        if not allow_gap and state.last_session != previous_session(frozen.session):
            raise StateError(
                f"the sessions between {state.last_session} and {frozen.session} were not "
                "replayed; replay them in date order first")
    keys = [rule_key(p) for p in plans]
    if len(set(keys)) != len(keys):
        raise ValueError(f"the same rule version was asked twice: {keys}")
    for plan in plans:
        if plan.plain["capital"] != params.float_dollars:
            raise ValueError(
                f"{plan.rule_id} was planned on a float of {plan.plain['capital']}, the replay "
                f"says {params.float_dollars}: plan it with float_dollars=")

    session = frozen.session
    when = session_for(session)
    assert when is not None
    cycle_s = float(plans[0].plain["cycle_seconds"]) if plans else 60.0
    gap_s = params.gap_cycles * cycle_s
    runs = [_start_run(p, k, state, frozen) for p, k in zip(plans, keys, strict=True)]
    unknown = sorted(set(run_out) - set(keys))
    if unknown:
        raise ValueError(f"run_out names rule keys that are not in this replay: {unknown}")
    for run in runs:
        run.observer = observer
        run.run_out = run.key in run_out

    r17_applies = session >= interpret.R17_APPLIED_FROM
    not_applied = [] if r17_applies else [
        f"R17 not applied before {interpret.R17_APPLIED_FROM}: the earnings calendar cannot "
        "answer for this session"]
    trail = SpotTrail()
    last_spot: float | None = None
    row_ages: dict[str, list[float]] = {"hot": [], "warm": []}

    for obs in frozen.observations:
        now = obs.at
        one_minute = frozen.tape.one_minute_at(now)
        chain = adapters.chain_snapshot_from_book(obs.snapshot)
        if math.isfinite(chain.spot):
            trail.note(chain.spot, now)
            last_spot = chain.spot
        for q in obs.snapshot.quotes.values():
            age = adapters.quote_age_s_of(q)
            if age is not None:
                row_ages["hot" if (q.expiry - session).days <= 45 else "warm"].append(age)
        if not runs:
            continue
        # One view per frozen configuration at the instant, shared by every rule frozen on it:
        # the features read the bars and the RSI/ADX periods of THAT configuration (a rule frozen
        # on another one gets its own), and the entry readings are cached on the view under
        # (base, frozen config), so rules of one base and one freeze read it once.
        views: dict[str, interpret.View] = {}
        for run in runs:
            view = views.get(run.plan.frozen_key)
            if view is None:
                view = views[run.plan.frozen_key] = interpret.build_view(
                    now=now, one_minute=one_minute, snapshot=chain, frozen=run.plan.frozen)
            _observe(run, obs, view, trail, r17_applies)
        if observer is not None:
            observer.after_observation(now, obs.snapshot.quotes)

    if last_spot is not None:
        state.spot_by_date[session.isoformat()] = last_spot
    coverage = inputs.coverage([o.at for o in frozen.observations], session, gap_s=gap_s)
    last_at = frozen.observations[-1].at
    result_rules: dict[str, RuleSession] = {}
    reasons: list[str] = []
    if coverage < inputs.COVERAGE_FLOOR:
        reasons.append(f"the judging tier covers {coverage:.0%} of the session's minutes, under "
                       f"the {inputs.COVERAGE_FLOOR:.0%} floor")
    p90 = {band: _nearest_rank(ages, 0.90) for band, ages in row_ages.items()}

    def fresh_within(lot: Lot) -> float:
        """How old a bid may be and still value ``lot``: its band's own measured 90th percentile
        of quote age, never under three cycles of silence."""
        band = "hot" if (lot.expiry - session).days <= 45 else "warm"
        return max(p90[band] or 0.0, gap_s)

    for run in runs:
        _end_of_session(run, frozen, last_at, last_spot, state, fresh_within)
        assert run.controls is not None
        _end_of_session(run.controls, frozen, last_at, last_spot, state, fresh_within)
    judged = not reasons
    for run in runs:
        stale = [f"lot {lot.lot_no} ({lot.occ})" for lot in run.open_lots
                 if not inputs.lot_bid_is_fresh(
                     None if run.last_bid.get(lot.lot_no) is None else run.last_bid[lot.lot_no][0],
                     last_at, threshold_s=fresh_within(lot))]
        # a rule's own open lots judge the rule; another rule's never do (G7 review B3)
        rule_judged = judged and not stale and not run.unflattened
        rs = _close_books(run, state, rule_judged, session)
        if stale:
            rs.degraded_reasons.append(
                f"{len(stale)} open lot(s) of this rule have no bid fresh enough to value them: "
                f"{stale[:5]}")
        if run.unflattened:
            rs.degraded_reasons.append(
                f"{len(run.unflattened)} lot(s) of a rule that may not stay overnight could not "
                f"be flattened when the recording ended: {run.unflattened[:5]}")
        assert run.controls is not None
        cs = _close_books(run.controls, state, rule_judged, session)
        rs.not_as_live = list(run.plan.not_as_live)
        rs.not_point_in_time = frozen.not_point_in_time
        rs.point_in_time_note = next(
            (note for note in frozen.notes if note.startswith("NOT POINT-IN-TIME")), None)
        rs.paired = controls.pair_session(
            {int(k): v for k, v in rs.contributions.items()},
            [(arm, int(parent), amount) for arm, parent, amount in cs.control_contributions])
        rs.controls = {
            "lots_opened": len(cs.lots_opened), "lots_closed": len(cs.lots_closed),
            "lots_open_at_end": len(cs.lots_open_at_end), "raw_net": cs.raw_net,
            "carried_in_net": cs.carried_in_net, "session_net": cs.session_net,
            "not_counted": len(cs.lots_not_counted), "unfilled": cs.unfilled,
            "contributions": cs.control_contributions,
            "lots_planned": run.controls_planned,
            "note": "controls are not rules: no trial, no order the risk engine sees, no exit "
                    "value record, left out of the close-mark test"}
        result_rules[run.key] = rs
    state.last_session = session
    return SessionResult(
        session=session, judged=judged, coverage=coverage, coverage_gap_s=gap_s,
        degraded_reasons=reasons, input=frozen.record(), rules_not_applied=not_applied,
        rules=result_rules)


def _nearest_rank(values: list[float], p: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, math.ceil(p * len(ordered)) - 1)]


# ------------------------------------------------------------------------- start of session
def _start_run(plan: interpret.Plan, key: str, state: CarryState,
               frozen: inputs.FrozenInput) -> _Run:
    cfg = _replay_config(plan)
    run = _Run(plan=plan, key=key, cfg=cfg, book=_ReplayBook.opened(cfg),
               state=state.rule(key), session=frozen.session)
    run.open_lots = list(run.state.open_lots)
    run.obs_times = tuple(o.at for o in frozen.observations)
    for lot in list(run.open_lots):                   # an expired lot is settled, not carried
        if lot.expiry < frozen.session:
            _settle_expired(run, lot, state)
    for lot in run.open_lots:                         # the carried lots are in today's book
        run.book.fill(symbol=lot.occ, qty=1, price=lot.entry_ask, fees=lot.buy_fees,
                      at=lot.opened_at, spread=lot.entry_spread)
    # The rule's controls (plan T1.5): a book of their own, kept beside the rule's in the state
    # and never seen by the risk engine, the cool-offs or the rule's own counters.
    ctl = _Run(plan=plan, key=f"{key}#controls", cfg=cfg, book=_ReplayBook.opened(cfg),
               state=state.rule(f"{key}#controls"), session=frozen.session, is_control=True)
    ctl.open_lots = list(ctl.state.open_lots)
    for lot in list(ctl.open_lots):
        if lot.expiry < frozen.session:
            _settle_expired(ctl, lot, state)
    run.controls = ctl
    return run


def _settle_expired(run: _Run, lot: Lot, state: CarryState) -> None:
    """Close a carried lot past its expiry at intrinsic value from the recorded spot."""
    spot = _spot_on(state, lot.expiry)
    if spot is None:
        raise StateError(
            f"{run.key} lot {lot.lot_no} ({lot.occ}) expired on {lot.expiry} and no recorded "
            "spot exists for that day or before it; it cannot be settled without inventing a "
            "price")
    price = inputs.settlement_close(right=lot.right, strike=lot.strike, spot=spot)
    when = session_for(lot.expiry)
    at = when.close if when is not None else lot.opened_at
    _close_lot(run, lot, at=at, bid=price, reason=SETTLED, basis="modelled",
               detail=f"settled at intrinsic value from the recorded spot {spot:.2f}",
               sell_fees=0.0, book_fill=False)


def _spot_on(state: CarryState, day: dt.date) -> float | None:
    """The recorded spot of ``day``, or of the latest replayed session before it."""
    known = sorted(d for d in state.spot_by_date if d <= day.isoformat())
    return state.spot_by_date[known[-1]] if known else None


# --------------------------------------------------------------------- one observation
def _observe(run: _Run, obs: inputs.Observation, view: interpret.View, trail: SpotTrail,
             r17_applies: bool) -> None:
    """One observation for one rule: its own lots and entries, then its controls."""
    _observe_rule(run, obs, view, trail, r17_applies)
    if run.controls is not None:
        _observe_controls(run, run.controls, obs, view, trail)


def _observe_rule(run: _Run, obs: inputs.Observation, view: interpret.View, trail: SpotTrail,
                  r17_applies: bool) -> None:
    now = obs.at
    rows = obs.snapshot.quotes
    plan = run.plan
    held = {lot.occ for lot in run.open_lots}
    marks = {occ: q.mid for occ, q in rows.items() if q.mid is not None and occ in held}
    for lot in list(run.open_lots):
        row = rows.get(lot.occ)
        if row is not None:
            run.seen_occ.add(lot.occ)
            if row.two_sided and row.bid is not None:
                run.last_bid[lot.lot_no] = (now, row.bid)
        _manage_lot(run, lot, row, view, trail, now)
    _fill_pending(run, rows, now)
    if run.run_out:
        run.stage_counts["run_out_only"] += 1
        return
    allowed, _why = can_submit_order(now)
    if not allowed:
        run.stage_counts["market_closed"] += 1
        return
    base_rules = interpret.exit_rules_for_plan(plan, now, lot_strategy=None, ask=None)
    if not plan.exit.overnight and too_late_to_open(now, base_rules):
        run.stage_counts["too_late_to_open"] += 1
        return
    decision = interpret.decide_entry(plan, view, run.rule_book(now))
    run.stage_counts[decision.stage] += 1
    if not decision.enters:
        return
    quote = decision.quote
    row = rows.get(quote.occ_symbol)
    if row is None:
        run.refusals["picked a contract absent from the snapshot"] += 1
        return
    intent_rules = base_rules
    target = interpret.target_fraction_for(plan, base_rules)
    if plan.is_long_term:
        target = interpret.long_term_profile_for(plan).take_profit_fraction
    if math.isfinite(target):
        intent_rules = replace(base_rules, target_fraction=target)
    intent = _intent(quote, now=now, cfg=run.cfg, rules=intent_rules, meta=plan.order_tag)
    age = adapters.quote_age_s_of(row)
    age = float("nan") if age is None else age
    intent = replace(intent, quote_age_s=age, underlying_age_s=age)
    account = _account(run, now, marks, plan)
    config = run.cfg.rule_config()
    ctx = RuleContext(account=account, config=config, now=now, asof=market_date(now),
                      r7_enforced=not _r7_is_off_for(intent, config))
    verdict = _risk_verdict(intent, ctx) if r17_applies else evaluate(
        intent, ctx, rules=_RULES_WITHOUT_R17)
    if not verdict.allowed:
        for code in verdict.reason_codes:
            run.refusals[code] += 1
        return
    run.pending = _Pending(occ=quote.occ_symbol, limit=quote.ask, decided_at=now,
                           signal_key=decision.signal_key, fire_move=decision.fire_move,
                           quote_dte=(quote.expiry - view.asof).days)


def _r7_is_off_for(intent, config) -> bool:
    """Whether R7 (the day's friction budget) is NOT enforced for this replayed order, as the live engine decides it.

    ``Engine._r7_off_candidate`` plus the tier half of ``Engine._rule_context`` (PAPER-LOSS-HALTS-OFF, 18 Nov
    2026), read from the RULE's own config (the freeze), never from the host's. Off only when ALL of these hold:
    :func:`tbot.config.paper_r7_off` (``paper_friction_budget_enabled`` is exactly ``False`` AND ``profile`` is
    exactly ``paper``), the order's ``meta["strategy"]`` is ``long_term``, every leg is a BUY, and
    ``long_term_mode`` is exactly ``act`` (the paper tier, ``tier_promotion.tier_from_mode``). **Fail closed:** a
    key that is absent or not exact keeps R7. A replayed rule that is shadow tier, another base, or a freeze made
    by hand without the three keys is judged by R7 as before.

    Two copies of one predicate can drift: the test file named after the mistake (REPLAY-R7) runs this against
    ``Engine._rule_context`` over a grid of profile, switch, mode, strategy tag and legs."""
    if not paper_r7_off(config):
        return False
    meta = getattr(intent, "meta", None) or {}
    if meta.get("strategy") != LONG_TERM:
        return False
    legs = getattr(intent, "legs", None) or []
    if not legs or not all(leg.side is Side.BUY for leg in legs):
        return False
    return config.get("long_term_mode") == "act"


def _open_right(lot: Lot) -> str:
    """The option right of an open lot as R22 reads it: ``"C"`` or ``"P"``, else ``UNKNOWN_RIGHT``.

    The live producer (``Engine._open_lot_right``) reads the right from the lot's OCC symbol and calls an
    unreadable one unknown. A replayed lot carries the right of the recorded book row it was bought on, so this
    reads that, case-folded, and calls anything else unknown. Unknown is not "no lot": R22 refuses every
    ``long_term`` buy beside a lot whose side is unknown."""
    right = lot.right.upper() if isinstance(lot.right, str) else None
    return right if right in ("C", "P") else UNKNOWN_RIGHT


def _account(run: _Run, now: dt.datetime, marks: dict[str, float],
             plan: interpret.Plan) -> AccountState:
    """The account the live rules see for THIS candidate, from the rule's book across nights.

    R21's cost and R22's sides come from the SAME lots (``run.open_lots``, the carried ones included), as the
    live ``Engine._account_state`` fills them in one pass: a lot counts in both or in neither. A replay that
    left the sides out made R22 pass every put beside the rule's own open call (L3-5, wave 3)."""
    held = run.held_cost()
    return run.book.account_state(
        now, marks,
        long_term_trades_today=run.fires_today if plan.is_long_term else 0,
        long_term_open_cost=sum(held.values()) if plan.is_long_term else 0.0,
        long_term_open_rights=(frozenset(_open_right(lot) for lot in run.open_lots)
                               if plan.is_long_term else frozenset()),
        held_cost_by_occ=held)


def _manage_lot(run: _Run, lot: Lot, row, view: interpret.View, trail: SpotTrail,
                now: dt.datetime) -> None:
    plan = run.plan
    strategy = "macd_rsi" if plan.base == "macd_rsi" else None
    rules = interpret.exit_rules_for_plan(plan, now, lot_strategy=strategy,
                                          ask=None if row is None else row.ask)
    ladder = run.ladders.get(lot.lot_no)
    if row is None or not row.two_sided or row.bid is None:
        # This snapshot does not price the lot: the contract is not listed in it, or it has no
        # two-sided market. The recorded book is a band of the chain and a held contract can be
        # missing from one snapshot, so an absent row is UNKNOWN, not "no market" (CLAUDE.md
        # section 2). The ladder's UNPRICEABLE exit (no mark: sell) would then sell a lot on the
        # recorder's gap and book a loss the strategy never chose; so no decision is taken on
        # this observation, and a decided exit is withdrawn exactly as the ladder withdraws one
        # it cannot fill. The session's freshness test still sees that the lot went unpriced.
        if ladder is not None:
            ladder.pending = None
        run.unfilled["lot not priced in this snapshot (no decision, not sold)"] += 1
        return
    if ladder is None:
        ctx = _LotCtx()
        ctx.ride_known = lot.opened_session == run.session
        run.ctxs[lot.lot_no] = ctx
        ladder = ExitLadder(entry_price=lot.entry_ask, opened_at=lot.opened_at,
                            expiry=lot.expiry, occ_symbol=lot.occ, rules=rules)
        if plan.is_long_term:
            ladder.decide_fn = _long_term_exit(plan, ctx, lot, lambda: _closes(ctx.view))
        run.ladders[lot.lot_no] = ladder
    ctx = run.ctxs[lot.lot_no]
    ctx.view, ctx.row, ctx.rules = view, row, rules
    ladder.rules = rules
    age = None if row is None else adapters.quote_age_s_of(row)
    giveback = None
    if rules.giveback_enabled and row is not None and row.bid is not None:
        prior = ArmState(high=lot.arm_high) if lot.arm_high is not None else None
        new_state, giveback = giveback_step(
            prior, price_paid=lot.entry_ask, opened_at=lot.opened_at, now=now,
            sellable=sellable_mark(row.mid, row), printed_bid=row.bid, quote_age_s=age,
            gate_dollars=rules.giveback_gate_dollars, fraction=rules.giveback_fraction,
            process_started_at=lot.opened_at, rules=rules)
        lot.arm_high = new_state.high
    ctx.giveback = giveback
    trend_verdict = None
    if not plan.is_long_term and rules.trend_mode != "off":
        trend_verdict = donchian_trend_verdict(
            occ_symbol=lot.occ, closes=_closes(view), opened_at=lot.opened_at,
            n=rules.trend_donchian_n, rules=rules)
    macd = None if plan.is_long_term else _macd_verdict(plan, lot, view, now, rules)
    step = ladder.observe(
        now, row, trend=trail.trend(now),
        theta=None if row is None else row.theta,
        abs_delta=None if row is None or row.delta is None else abs(row.delta),
        spot=None if row is None else row.spot, spread=None if row is None else row.spread,
        one_sided=None if row is None else not row.two_sided, quote_age_s=age,
        trend_verdict=trend_verdict, printed_bid=None if row is None else row.bid,
        giveback=giveback, macd_rsi_exit=macd)
    if (step.filled and row is not None
            and (row.bid_size is None or row.bid_size < 1)):
        run.unfilled["bid size unknown or zero"] += 1
        ladder.closed, ladder.pending = False, None
        step = ladder.observe(now, row, quote_age_s=age, printed_bid=row.bid)
    if step.unfilled:
        run.unfilled["no two-sided market to sell into"] += 1
    if (step.decided and not plan.is_long_term and plan.exit.hold_while is not None
            and interpret.is_target_reason(step.reason)):
        holds, _why = interpret.hold_while_holds(plan, view, lot.right)
        if holds:
            ladder.pending = None
            run.stage_counts["held_past_target"] += 1
    if run.observer is not None and not run.is_control and row is not None:
        run.observer.lot_point(rule_key=run.key, lot=lot, row=row, features=view.features.values,
                               now=now, sold=bool(step.filled))
    if step.filled and row is not None:
        _close_lot(run, lot, at=now, bid=row.bid, reason=str(step.reason), basis="recorded",
                   detail=str(step.detail), sell_fees=round_trip_fees(
                       market_date(now), 1, row.bid)[1], book_fill=True, spread=row.spread)


def _close_lot(run: _Run, lot: Lot, *, at: dt.datetime, bid: float, reason: str, basis: str,
               detail: str, sell_fees: float, book_fill: bool, spread: float | None = None
               ) -> None:
    if book_fill and not run.is_control:
        run.book.fill(symbol=lot.occ, qty=-1, price=bid, fees=sell_fees, at=at,
                      spread=spread or 0.0)
    lot.status, lot.closed_at, lot.closed_session = "closed", at, market_date(at)
    lot.exit_bid, lot.exit_reason, lot.exit_detail = bid, reason, detail
    lot.sell_fees, lot.price_basis = sell_fees, basis
    run.open_lots.remove(lot)
    run.closed_lots.append(lot)
    run.ladders.pop(lot.lot_no, None)
    pnl = lot.pnl or 0.0
    if basis != "recorded":
        return
    run.last_sale_at = at
    reasons_after_profit = PROFIT_COOLOFF_REASONS
    session_end = session_for(market_date(at))
    window_end = None if session_end is None else session_end.close
    if reason in reasons_after_profit and pnl > 0.0:
        minutes = float(run.plan.plain["reentry_after_profit_cooloff_minutes"])
        until = at + dt.timedelta(minutes=minutes)
    elif pnl < 0.0:
        until = at + dt.timedelta(hours=float(run.plan.plain["max_hold_hours"]))
    else:
        until = None
    if until is not None:
        run.cooled[lot.occ] = min(until, window_end) if window_end else until


def _fill_pending(run: _Run, rows, now: dt.datetime) -> None:
    pending = run.pending
    if pending is None:
        return
    run.pending = None
    row = rows.get(pending.occ)
    if row is None or row.ask is None or row.bid is None or not row.two_sided:
        run.unfilled["entry: the market moved away"] += 1
        return
    if row.ask > pending.limit:
        run.unfilled["entry: the ask rose above the limit"] += 1
        return
    if row.ask_size is None or row.ask_size < 1:
        run.unfilled["entry: no displayed ask size"] += 1
        return
    if len(run.open_lots) >= int(run.plan.risk["max_open_lots"]):
        run.unfilled["entry: the rule's book is full"] += 1
        return
    buy_fees = round_trip_fees(market_date(now), 1, row.ask)[0]
    run.book.fill(symbol=pending.occ, qty=1, price=row.ask, fees=buy_fees, at=now,
                  spread=row.spread or 0.0)
    counted = True          # unset in _close_books when the session turns out degraded
    lot = Lot(rule_key=run.key, lot_no=run.state.next_lot_no, occ=pending.occ, right=row.right,
              strike=row.strike, expiry=row.expiry, opened_at=now,
              opened_session=market_date(now), entry_ask=row.ask, entry_mid=row.mid,
              entry_spread=row.spread, buy_fees=buy_fees, counted=counted, mark_bid=row.ask,
              mark_at=now,
              entry_spot=row.spot if row.spot is not None and math.isfinite(row.spot) else None)
    run.state.next_lot_no += 1
    run.open_lots.append(lot)
    run.opened_lots.append(lot)
    _plan_controls(run, lot, now)
    run.fires_today += 1
    run.last_fire = (now, pending.fire_move)
    run.last_fire_bet = "up" if lot.right == "C" else "down"
    if pending.signal_key:
        run.taken_signals.add(pending.signal_key)


# ------------------------------------------------------------------------------- controls
def _observe_controls(run: _Run, ctl: _Run, obs: inputs.Observation, view: interpret.View,
                      trail: SpotTrail) -> None:
    """Manage the open control lots, fill the controls decided on the last observation, and
    decide the ones scheduled for this instant. Same discipline as the rule's own lots."""
    now, rows = obs.at, obs.snapshot.quotes
    for lot in list(ctl.open_lots):
        row = rows.get(lot.occ)
        if row is not None and row.two_sided and row.bid is not None:
            ctl.last_bid[lot.lot_no] = (now, row.bid)
        _manage_lot(ctl, lot, row, view, trail, now)
    waiting, ctl.control_pending = ctl.control_pending, []
    for pending, arm, parent in waiting:
        _fill_control(ctl, pending, arm, parent, rows, now)
    due = run.schedule.pop(now, [])
    if not due:
        return
    for entry, parent_no, parent_right in due:
        bet = entry.bet or ("up" if parent_right == "C" else "down")
        quote = interpret.pick_for_bet(run.plan, view, bet)
        if quote is None:
            ctl.unfilled[f"control {entry.arm}: no contract in the rule's band"] += 1
            continue
        ctl.control_pending.append((_Pending(
            occ=quote.occ_symbol, limit=quote.ask, decided_at=now, signal_key=None,
            fire_move=None, quote_dte=(quote.expiry - view.asof).days), entry.arm, parent_no))


def _fill_control(ctl: _Run, pending: _Pending, arm: str, parent: int, rows,
                  now: dt.datetime) -> None:
    """Fill one control at the next observation's ask, by the rule's own entry discipline: never
    above the limit, a displayed size required. No risk engine and no book limit: a control is
    not an order the rule placed."""
    row = rows.get(pending.occ)
    if row is None or row.ask is None or row.bid is None or not row.two_sided:
        ctl.unfilled[f"control {arm}: the market moved away"] += 1
        return
    if row.ask > pending.limit:
        ctl.unfilled[f"control {arm}: the ask rose above the limit"] += 1
        return
    if row.ask_size is None or row.ask_size < 1:
        ctl.unfilled[f"control {arm}: no displayed ask size"] += 1
        return
    lot = Lot(rule_key=ctl.key, lot_no=ctl.state.next_lot_no, occ=pending.occ, right=row.right,
              strike=row.strike, expiry=row.expiry, opened_at=now, opened_session=market_date(now),
              entry_ask=row.ask, entry_mid=row.mid, entry_spread=row.spread,
              buy_fees=round_trip_fees(market_date(now), 1, row.ask)[0], counted=True,
              mark_bid=row.ask, mark_at=now, arm=arm, parent_lot_no=parent)
    ctl.state.next_lot_no += 1
    ctl.open_lots.append(lot)
    ctl.opened_lots.append(lot)


def _plan_controls(run: _Run, lot: Lot, now: dt.datetime) -> None:
    """Draw the lot's controls (24 a side, seeded) and put them on the schedule."""
    when = session_for(run.session)
    if when is None:
        return
    times = controls.candidate_times(run.obs_times, now, when.close)
    for entry in controls.draw(run.key, run.session, lot.lot_no, times):
        run.schedule.setdefault(entry.at, []).append((entry, lot.lot_no, lot.right))
        run.controls_planned += 1


# -------------------------------------------------------------------------- end of session
def _end_of_session(run: _Run, frozen: inputs.FrozenInput, last_at: dt.datetime,
                    last_spot: float | None, state: CarryState,
                    fresh_within: Callable[[Lot], float]) -> None:
    """Close what may not be carried, and find a bid to value what is.

    A rule that may not stay overnight and still holds a lot when the recording ends was never
    sold: its exit decided on the last observation (or had not come due), and no later
    observation exists to fill it on. That lot is closed ONLY at a bid that could stand in for
    the fill: the last two-sided bid, no older than the lot's own freshness limit, with a
    displayed bid size. The sale is stamped at the end of the recording, never at the older
    instant the bid was seen (back-dating a sale to an earlier bid reads the future), and the
    price is labelled ``modelled`` so it lands in ``modelled_net`` and is never quoted as a
    recorded fill. With no such bid the lot stays open, valued by nothing, and the rule is
    reported not judged (G7 review B4)."""
    if run.pending is not None:
        run.unfilled["entry: the session ended before the next observation"] += 1
        run.pending = None
    last_two_sided: dict[str, tuple[dt.datetime, Any]] = {}
    present: set[str] = set()
    for obs in frozen.observations:
        for occ, q in obs.snapshot.quotes.items():
            present.add(occ)
            if q.two_sided and q.bid is not None:
                last_two_sided[occ] = (obs.at, q)
    for lot in list(run.open_lots):
        seen = last_two_sided.get(lot.occ)
        lot.sessions_out_of_band = 0 if lot.occ in present else lot.sessions_out_of_band + 1
        if not run.plan.exit.overnight:
            why = _no_end_of_recording_bid(lot, seen, last_at, fresh_within(lot))
            if why is None:
                bid = seen[1].bid
                age = (last_at - seen[0]).total_seconds()
                _close_lot(run, lot, at=last_at, bid=bid, reason=DATA_END, basis="modelled",
                           detail=("the rule may not stay overnight and its exit did not fill "
                                   "before the recording ended; valued at the last two-sided bid "
                                   f"({age:.0f} s before the end of the recording), not a "
                                   "recorded fill"),
                           sell_fees=round_trip_fees(market_date(last_at), 1, bid)[1],
                           book_fill=False, spread=seen[1].spread)
                run.notes.append(f"lot {lot.lot_no} closed {DATA_END}: the recording ran out "
                                 "before the exit filled; valued at the last two-sided bid, "
                                 "labelled modelled, not a decision of the exit")
            else:
                run.notes.append(f"lot {lot.lot_no} could not be flattened: {why}")
                run.unflattened.append(f"lot {lot.lot_no} ({lot.occ}): {why}")
            continue
        if lot.sessions_out_of_band >= OUT_OF_BAND_SESSIONS:
            spot = last_spot if last_spot is not None else _spot_on(state, frozen.session)
            if spot is None:
                raise StateError(f"{run.key} lot {lot.lot_no} left the recorded band and no "
                                 "spot exists to value it")
            price = inputs.settlement_close(right=lot.right, strike=lot.strike, spot=spot)
            _close_lot(run, lot, at=last_at, bid=price, reason=OUT_OF_BAND, basis="modelled",
                       detail=f"absent from the recorded book for {lot.sessions_out_of_band} "
                              f"sessions; valued at intrinsic from the spot {spot:.2f}",
                       sell_fees=0.0, book_fill=False)
            continue
        if seen is not None:
            run.new_marks[lot.lot_no] = seen[1].bid


def _no_end_of_recording_bid(lot: Lot, seen: tuple[dt.datetime, Any] | None,
                             last_at: dt.datetime, fresh_s: float) -> str | None:
    """Why no bid can stand in for the fill of a lot the recording ended on, or ``None``."""
    if seen is None or seen[0] <= lot.opened_at:
        return "no two-sided bid after the lot was bought"
    if not inputs.lot_bid_is_fresh(seen[0], last_at, threshold_s=fresh_s):
        return (f"the last two-sided bid is {(last_at - seen[0]).total_seconds():.0f} s older than "
                f"the end of the recording, past the {fresh_s:.0f} s this lot's band allows")
    size = getattr(seen[1], "bid_size", None)
    if size is None or size < 1:
        return "the last two-sided bid shows no displayed size (unknown or zero)"
    return None


def _close_books(run: _Run, state: CarryState, judged: bool, session: dt.date) -> RuleSession:
    """Value the session: each lot's contribution, the carry rule, the rule's own result.

    A lot's contribution this session is the change from the bid it was last valued at (its entry
    ask on the day it opened) to its exit bid or to today's last bid, less the fees paid today.
    Over a lot's life the contributions add up to its whole net."""
    rs = RuleSession(rule_key=run.key, rule_id=run.plan.rule_id, session=session, judged=judged,
                     stage_counts=dict(run.stage_counts), refusals=dict(run.refusals),
                     unfilled=dict(run.unfilled), notes=list(run.notes))
    if not judged:
        for lot in run.opened_lots:
            lot.counted = False                      # opened in a degraded session: never counted
    raw = modelled = 0.0
    for lot in [*run.closed_lots, *run.open_lots]:
        paid_today = lot.buy_fees if lot.opened_session == session else 0.0
        if lot.status == "closed":
            amount = (lot.exit_bid - lot.mark_bid) * 100.0 - lot.sell_fees - paid_today
        else:
            mark = run.new_marks.get(lot.lot_no)
            if mark is None:
                rs.stale_marks += 1
                amount = -paid_today
            else:
                amount = (mark - lot.mark_bid) * 100.0 - paid_today
                lot.mark_bid = mark
                lot.mark_at = None
        lot.net_so_far += amount
        if not lot.counted:
            rs.lots_not_counted.append(lot.to_json())
            continue
        rs.contributions[str(lot.lot_no)] = amount
        if lot.arm is not None:
            rs.control_contributions.append([lot.arm, lot.parent_lot_no, amount])
        raw += amount
        if lot.price_basis == "modelled":
            modelled += amount
    rs.raw_net, rs.modelled_net = raw, modelled
    # every counted lot sold this session, whenever it was bought: a lot carried in from an
    # earlier session and sold today is today's closed lot (G7 review S2)
    rs.closed_lot_net = sum(lot.pnl or 0.0 for lot in run.closed_lots if lot.counted)
    rs.lots_opened = [lot.to_json() for lot in run.opened_lots if lot.counted]
    rs.lots_closed = [lot.to_json() for lot in run.closed_lots if lot.counted]
    rs.lots_open_at_end = [lot.to_json() for lot in run.open_lots]
    # exposure is holding COUNTED lots: lots of a degraded session are not counted, and a session
    # that held only those gave the controls nothing to be paired against (G7 review N3)
    rs.exposure = any(lot.counted for lot in [*run.opened_lots, *run.open_lots, *run.closed_lots])
    run.state.open_lots = list(run.open_lots)
    if judged:
        rs.carried_in_net = run.state.pending_net
        rs.session_net = raw + run.state.pending_net
        run.state.pending_net = 0.0
    else:
        run.state.pending_net += raw
    if not rs.lots_opened and not rs.lots_not_counted:
        rs.reason_for_no_trade = _why_no_trade(run)
    return rs


def _why_no_trade(run: _Run) -> str:
    """The reason a rule bought nothing: the stage that stopped it most often, in words."""
    stages = Counter({k: v for k, v in run.stage_counts.items()
                      if k not in ("ok", "market_closed")})
    if run.refusals:
        top, n = run.refusals.most_common(1)[0]
        return f"refused by the risk engine ({top}: {n} candidate(s))"
    if run.unfilled:
        top, n = run.unfilled.most_common(1)[0]
        return f"decided but not filled ({top}: {n})"
    if not stages:
        return "no observation was in session"
    stage, n = stages.most_common(1)[0]
    return f"{stage} ({n} of {sum(stages.values())} observations)"
