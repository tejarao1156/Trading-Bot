"""The decision cycle.

One tick of the whole system, written so that **every step can fail without
stopping the cycle**. That is the requirement this module exists to satisfy, and
it is why the structure is a sequence of guarded stages rather than a straight
line of calls.

The order matters:

1. Establish the session. Outside it, ingest and learning continue; trading does
   not run at all.
2. Ingest, recording health per source. Failures are recorded, never raised.
3. Recompute the capability level from that health.
4. Reconcile with the venue **before** any new decision, so a crash cannot
   produce a duplicate order.
5. Only then consider trading, and only if the level permits it.

A cycle also has a deadline. Work that overruns is abandoned and recorded as
truncated rather than allowed to run into the next tick (EC-92).
"""

from __future__ import annotations

import datetime as dt
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace

from tbot.broker.base import Broker, PlacedOrder
from tbot.data.chain import ChainSnapshot
from tbot.data.news import NewsCluster, NewsItem, cluster_items, score_cluster
from tbot.market_calendar import ET, session_for
from tbot.ops.health import CapabilityLadder, Level
from tbot.risk.exits import ExitRules, should_exit
from tbot.risk.order import AccountState, Leg, OrderIntent, Side
from tbot.risk.portfolio import Portfolio
from tbot.risk.rules import RiskDecision, RuleContext, evaluate

log = logging.getLogger(__name__)

__all__ = ["CycleResult", "Engine"]


@dataclass(slots=True)
class CycleResult:
    """What one tick did. Everything is recorded, including doing nothing."""

    at: dt.datetime
    level: Level
    market_open: bool
    news_items: int = 0
    clusters: int = 0
    top_confidence: float = 0.0
    chain_contracts: int = 0
    candidates: int = 0
    decisions: list[RiskDecision] = field(default_factory=list)
    orders: list[PlacedOrder] = field(default_factory=list)
    exits: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    truncated: bool = False
    elapsed_s: float = 0.0

    @property
    def traded(self) -> bool:
        return bool(self.orders)

    @property
    def rejections(self) -> list[str]:
        return [code for d in self.decisions for code in d.reason_codes]

    def summary(self) -> str:
        if not self.market_open:
            return f"{self.at:%H:%M:%S} {self.level}: market closed"
        bits = [
            f"{self.at:%H:%M:%S} {self.level}",
            f"news {self.news_items}/{self.clusters}",
            f"chain {self.chain_contracts}",
            f"cand {self.candidates}",
        ]
        if self.exits:
            bits.append(f"EXITS {len(self.exits)}")
        if self.orders:
            bits.append(f"ORDERS {len(self.orders)}")
        elif self.rejections:
            bits.append("rejected " + ",".join(sorted(set(self.rejections))))
        if self.errors:
            bits.append(f"errors {len(self.errors)}")
        if self.truncated:
            bits.append("TRUNCATED")
        return "  ".join(bits)


@dataclass
class Engine:
    """Wires the pieces into one tick.

    Collaborators are injected as callables so the whole cycle can be exercised
    offline. Nothing here reaches the network directly.
    """

    ladder: CapabilityLadder
    portfolio: Portfolio
    broker: Broker
    config: dict
    fetch_news: Callable[[dt.datetime], list[NewsItem]]
    fetch_chain: Callable[[dt.datetime], ChainSnapshot | None]
    propose: Callable[[ChainSnapshot, list[NewsCluster], CycleResult], list[OrderIntent]]
    marks: Callable[[], dict[str, float]] = dict
    deadline_s: float = 30.0
    dry_run: bool = True
    cycles: int = 0
    reconciled: bool = False
    last_snapshot: ChainSnapshot | None = None
    last_clusters: list[NewsCluster] = field(default_factory=list)
    exit_rules: ExitRules | None = field(default_factory=ExitRules)
    on_order: Callable[[PlacedOrder], None] | None = None
    """Called after every successful submit, entry and exit alike.

    The ledger has to see exits as well as entries or the replayed book would
    show every position still open. Kept as a hook rather than a direct storage
    call so the engine stays free of a persistence dependency and remains
    testable offline.
    """

    # ------------------------------------------------------------------ tick
    def tick(self, now: dt.datetime) -> CycleResult:
        started = time.monotonic()
        local = now.astimezone(ET)
        session = session_for(local.date())
        market_open = session is not None and session.contains(local)

        result = CycleResult(at=local, level=self.ladder.level, market_open=market_open)
        self.cycles += 1

        # 1. Ingest. Always runs, even outside the session, so learning and the
        #    event study keep receiving data on a closed day.
        news: list[NewsItem] = []
        try:
            news = self.fetch_news(now)
        except Exception as exc:
            result.errors.append(f"news: {type(exc).__name__}: {exc}")

        snapshot: ChainSnapshot | None = None
        try:
            snapshot = self.fetch_chain(now)
        except Exception as exc:
            result.errors.append(f"chain: {type(exc).__name__}: {exc}")

        result.news_items = len(news)
        result.chain_contracts = len(snapshot.quotes) if snapshot else 0
        if snapshot is not None:
            self.last_snapshot = snapshot

        # 2. Capability level, from live health plus what we can price.
        marks = self._safe_marks(result)
        unpriceable = self.portfolio.unpriceable(marks)
        # The kill switch. `kill_switch_daily_loss_fraction` had been declared
        # since the first version and passed to the ladder by nobody, so the
        # parameter existed, the config key existed, and the control could never
        # engage. Now it is computed from the book every cycle.
        killed, kill_why = self._kill_switch(local.date(), marks)
        if killed:
            result.errors.append(kill_why)
        level = self.ladder.evaluate(
            now, market_open=market_open,
            has_unpriceable_position=bool(unpriceable),
            kill_switch=killed,
        )
        result.level = level
        if unpriceable:
            result.errors.append(f"unpriceable: {', '.join(unpriceable)}")

        # 3. Score the news regardless of level, so a halted bot still learns.
        clusters = cluster_items(news)
        self.last_clusters = clusters
        result.clusters = len(clusters)
        if clusters:
            result.top_confidence = max(
                score_cluster(c, now, ceiling=level.confidence_ceiling).confidence
                for c in clusters
            )

        if not market_open or level is Level.L0_HALTED:
            result.elapsed_s = time.monotonic() - started
            return result

        # 4. Reconcile before deciding anything. A crash must never produce a
        #    duplicate order (EC-71).
        if not self.reconciled:
            try:
                self.broker.reconcile()
                self.reconciled = True
            except Exception as exc:
                result.errors.append(f"reconcile: {type(exc).__name__}: {exc}")
                result.elapsed_s = time.monotonic() - started
                return result

        # 5. Exits, before anything else and before the may_open gate.
        #
        # Two orderings matter here and both were wrong.
        #
        # Exits must run *before* entries, because an exit must never be blocked
        # by a budget or trade-count limit meant to restrain new risk. Refusing
        # to close a position because the day's trade limit was reached is how a
        # small loss becomes the whole position.
        #
        # Exits must also run when the system is degraded. ``may_open`` is a
        # gate on taking *new* risk; closing is how risk is reduced, so it is
        # gated on ``may_close`` instead. A bot that loses a data feed and can
        # therefore no longer sell what it already holds has the failure exactly
        # backwards.
        if level.may_close:
            try:
                result.exits = self._run_exits(now, marks, snapshot)
            except Exception as exc:
                result.errors.append(f"exits: {type(exc).__name__}: {exc}")

        if not level.may_open or snapshot is None:
            result.elapsed_s = time.monotonic() - started
            return result

        # 6. Propose, gate, and only then submit.
        try:
            intents = self.propose(snapshot, clusters, result)
        except Exception as exc:
            result.errors.append(f"propose: {type(exc).__name__}: {exc}")
            intents = []
        result.candidates = len(intents)

        for intent in intents:
            if time.monotonic() - started > self.deadline_s:
                result.truncated = True
                break
            # Recomputed for every candidate, not once per tick. Cash, buying
            # power and the day's friction all move as orders fill, so a single
            # snapshot of account state would let a whole tick's worth of trades
            # through on a budget that only had room for one.
            account = self._account_state(now, marks)
            # The engine's clock is authoritative, and it is stamped *before*
            # evaluation. A proposer's own timestamp comes from whenever its
            # data was fetched, which would make the session gate judge the
            # wrong moment and would book the fill on the wrong day near
            # midnight, detaching it from the budget it should count against.
            intent = replace(intent, submitted_at=now)
            ctx = RuleContext(account=account, config=self.config,
                              now=now, asof=local.date())
            decision = evaluate(intent, ctx)
            result.decisions.append(decision)
            if not decision.allowed:
                continue
            if self.dry_run:
                continue
            try:
                order = self.broker.submit(intent, self._idempotency_key(intent, now))
                result.orders.append(order)
                self.portfolio.apply_order(order)
                self._record(order)
            except Exception as exc:
                result.errors.append(f"submit: {type(exc).__name__}: {exc}")

        result.elapsed_s = time.monotonic() - started
        return result

    # ------------------------------------------------------------------ exits
    def _run_exits(self, now: dt.datetime, marks: dict[str, float],
                   snapshot: ChainSnapshot | None) -> list[str]:
        """Close what should be closed. Never gated by the entry rules.

        Before this existed the engine only ever bought. Every position was held
        to expiry, and since the affordable universe is entirely out of the
        money, expiry means zero. Measured on the same universe: not one
        contract decays slower than 9% a day, and the median at 1-7 days is 27%,
        so a position left alone loses half its premium to time within days
        without the stock moving at all.
        """
        if self.exit_rules is None:
            return []
        closed: list[str] = []
        by_symbol = ({q.occ_symbol: q for q in snapshot.quotes}
                     if snapshot is not None else {})
        for pos in list(self.portfolio.open_positions):
            quote = by_symbol.get(pos.occ_symbol)
            decision = should_exit(
                now=now,
                entry_price=pos.avg_cost,
                mark=marks.get(pos.occ_symbol),
                opened_at=pos.opened_at or now,
                expiry=quote.expiry if quote else _expiry_from_occ(pos.occ_symbol),
                theta=quote.theta if quote else None,
                rules=self.exit_rules,
            )
            if not decision.should_close:
                continue
            if quote is None:
                # Nothing to price the exit against. Recorded rather than
                # silently skipped: an unclosable position is a real problem.
                self._log_exit(closed, pos, decision, "no quote to sell against")
                continue
            intent = OrderIntent(
                legs=[Leg(quote=quote, side=Side.SELL)],
                quantity=abs(pos.quantity),
                limit_price=_exit_limit(quote, decision.urgency),
                submitted_at=now,
                meta={"exit": True, "reason": str(decision.reason),
                      "detail": decision.detail},
            )
            if self.dry_run:
                self._log_exit(closed, pos, decision, "dry run")
                continue
            try:
                order = self.broker.submit(
                    intent, f"exit|{self._idempotency_key(intent, now)}")
                self.portfolio.apply_order(order)
                self._record(order)
                self._log_exit(closed, pos, decision, "closed")
            except Exception as exc:
                self._log_exit(closed, pos, decision,
                               f"submit failed: {type(exc).__name__}")
        return closed

    def _record(self, order: PlacedOrder) -> None:
        """Hand the order to the ledger. A bookkeeping failure never stops a cycle."""
        if self.on_order is None:
            return
        try:
            self.on_order(order)
        except Exception:
            log.exception("order not recorded; trading unaffected")

    @staticmethod
    def _log_exit(sink: list[str], pos, decision, outcome: str) -> None:
        sink.append(f"{pos.occ_symbol} {decision.describe()} [{outcome}]")

    # ----------------------------------------------------------------- utils
    def _kill_switch(self, day, marks) -> tuple[bool, str]:
        """Halt for the day once realised losses cross the configured share.

        Realised only, and deliberately. An unrealised drawdown on an open
        option position is normal and reverses routinely; halting on it would
        stop the bot at the worst moment of every ordinary trade. What cannot
        reverse is money already closed out, and friction already paid.

        Never raises: a kill switch that could itself fail the cycle would be a
        new way to stop trading rather than a control on it.
        """
        try:
            fraction = float(self.config.get("kill_switch_daily_loss_fraction", 0.05))
            equity = self.portfolio.equity(marks)
            lost = self.portfolio.day_loss_fraction(day, equity=equity)
            if lost >= fraction > 0:
                return True, (f"kill switch: {lost:.1%} of equity lost today, "
                              f"limit {fraction:.1%}")
        except Exception:
            return False, ""
        return False, ""

    def _safe_marks(self, result: CycleResult) -> dict[str, float]:
        try:
            return self.marks()
        except Exception as exc:
            result.errors.append(f"marks: {type(exc).__name__}: {exc}")
            return {}

    def _account_state(self, now: dt.datetime, marks: dict[str, float]) -> AccountState:
        equity = self.portfolio.equity(marks)
        spent = self.portfolio.friction_spent(now.astimezone(ET).date())
        return AccountState(
            equity=equity,
            cash=self.portfolio.cash,
            buying_power=max(self.portfolio.cash, 0.0),
            account_type=self.config.get("account_type", "margin"),
            friction_spent_today=spent,
            open_positions=len(self.portfolio.open_positions),
            maintenance_excess=max(self.portfolio.cash, 0.0),
            trades_today=self.trades_today(now),
        )

    def trades_today(self, now: dt.datetime) -> int:
        """Round trips opened today, for the operator's trade-count limit."""
        today = now.astimezone(ET).date()
        return sum(
            1 for p in self.portfolio.positions.values()
            if p.opened_at is not None and p.opened_at.astimezone(ET).date() == today
        )

    @staticmethod
    def _idempotency_key(intent: OrderIntent, now: dt.datetime) -> str:
        """Deterministic from the intent and the minute.

        Two identical proposals inside the same minute produce the same key, so
        a retry cannot become a second position.
        """
        legs = "|".join(
            f"{leg.quote.occ_symbol}:{leg.side}:{leg.ratio}" for leg in intent.legs
        )
        return f"{now:%Y%m%dT%H%M}|{legs}|{intent.quantity}|{intent.limit_price:.2f}"


def _expiry_from_occ(symbol: str) -> dt.date:
    """Expiry from an OCC symbol, used when the chain no longer carries it.

    A contract can vanish from the snapshot while still being held — it is the
    delisted and the deep out-of-the-money ones that disappear first, which are
    exactly the positions most in need of an exit.
    """
    body = symbol[-15:]
    return dt.datetime.strptime(body[:6], "%y%m%d").date()


def _exit_limit(quote, urgency: str) -> float:
    """A sell limit that actually fills.

    Rounded **down** to the tick, because a sell rounded to nearest can land a
    cent above the bid and rest there. The bid is taken on every exit, urgent or
    not. Offering the mid to split the spread landed a cent above the bid on
    both positions in the end-to-end fixture, 0.71 against a 0.70 bid and 0.91
    against a 0.90 bid, and a limit inside the quote does not fill: once the
    simulator stopped filling every sell unconditionally, two exits of two
    rested while the positions rode on, which is the failure exits exist to
    prevent. ``urgency`` is kept because the caller still distinguishes the
    cases and a venue model may one day sweep below the bid to get out.
    """
    from tbot.compute.repricer import round_to_tick

    return round_to_tick(max(quote.bid, 0.01), "down")
