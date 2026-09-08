"""Wiring and the run loop.

This is the only module that knows how the pieces fit together, so everything
else stays independently testable. It is deliberately thin.

Safety defaults, all of which must be turned off explicitly:

* ``dry_run`` is on, so the bot evaluates and records but places nothing.
* Sources whose terms restrict automated access are disabled.
* Without credentials the bot still runs, on public feeds, at whatever
  capability level its health warrants.
"""

from __future__ import annotations

import datetime as dt
import logging
import os
import signal
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from tbot.agents.panel import AgentPanel
from tbot.broker.base import Broker
from tbot.broker.simulator import SimulatedBroker
from tbot.compute.confidence import assess_data, explain
from tbot.compute.contracts import week_table
from tbot.compute.conviction import CHART_CAP_WHEN_LIVE
from tbot.compute.decision import ACT_THRESHOLD, rank_contracts
from tbot.compute.gex import read_gamma_regime
from tbot.compute.polarity import direction_for_cluster
from tbot.compute.regime import read_regime
from tbot.compute.repricer import build_surface, reprice
from tbot.compute.timeto import market_date
from tbot.compute.volatility import Richness, assess_volatility
from tbot.config import load_config
from tbot.data.bars import (
    StockAnalysisBarClient,
    StockAnalysisIntradayClient,
    YahooBarClient,
    yahoo_allowed,
)
from tbot.data.chain import ChainSnapshot
from tbot.data.chain_router import ChainRouter
from tbot.data.events import classify_timing, is_in_event_window
from tbot.data.fetch import Fetcher
from tbot.data.nasdaq_chain import NasdaqChainClient
from tbot.data.news import NewsCluster, NewsItem, score_cluster
from tbot.data.sources import CHAIN_SOURCES, NEWS_SOURCES, fetch_chain, fetch_news
from tbot.data.yahoo_chain import YahooChainClient
from tbot.engine import CycleResult, Engine
from tbot.learning.loop import LearningLoop
from tbot.learning.precedent import PrecedentBook
from tbot.llm.catalog import ModelCatalog
from tbot.llm.client import OpenRouterClient
from tbot.llm.quota import QuotaLedger
from tbot.llm.router import DEFAULT_MODELS, DEFAULT_QUOTAS, FreeFirstRouter
from tbot.market_calendar import ET, session_for
from tbot.ops.health import CapabilityLadder, SourceRegistry
from tbot.ops.supervisor import Checkpoint, Restart, Supervisor, Watchdog
from tbot.research.trials import TrialRegistry
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.rules import passes_liquidity
from tbot.storage.config_table import ConfigTable
from tbot.storage.db import connect, migrate, utcnow_iso
from tbot.storage.history import record_snapshot
from tbot.storage.postgres import PostgresMirror, load_dotenv, to_postgres_schema
from tbot.storage.trades import (
    rebuild_portfolio,
    record_order,
)
from tbot.web.api import DashboardState

__all__ = ["Application", "build", "main"]

log = logging.getLogger("tbot")


@dataclass
class Application:
    config: dict
    engine: Engine
    fetcher: Fetcher
    registry: SourceRegistry
    dashboard: DashboardState | None = None
    watchdog: Watchdog = field(default_factory=lambda: Watchdog(timeout_s=300.0))
    checkpoint: Checkpoint | None = None
    restarts: list[Restart] = field(default_factory=list)
    learning: LearningLoop | None = None
    conn: object | None = None
    mirror: object | None = None
    """Postgres mirror. Optional by design -- the bot runs indefinitely without
    it, and a write that cannot reach Supabase is queued on local disk."""
    _stop: bool = False
    _closers: list = field(default_factory=list)

    # ------------------------------------------------------------ persistence
    def save_checkpoint(self) -> None:
        """Write what a replacement process would need to resume.

        Positions live in the ledger, which is already durable. What is written
        here is the operator-facing state a fresh process cannot rebuild from
        the ledger alone: how long it has been running, what it last saw, and
        how many times it has had to come back.
        """
        if self.checkpoint is None:
            return
        self.checkpoint.save({
            "cycles": self.engine.cycles,
            "cash": self.engine.portfolio.cash,
            "open_positions": len(self.engine.portfolio.open_positions),
            "level": str(self.engine.ladder.level),
            "beats": self.watchdog.beats,
            "restarts": len(self.restarts),
        })

    def resume(self) -> dict:
        """What the previous process left behind, if anything."""
        return self.checkpoint.load() if self.checkpoint else {}

    supervisor: Supervisor | None = None

    def request_stop_loop(self) -> None:
        """Break the current loop so the supervisor restarts it.

        Distinct from ``request_stop``, which means shut down. This means come
        back.
        """
        self._stop = True

        def _clear() -> None:
            time.sleep(0.5)
            self._stop = False

        threading.Thread(target=_clear, daemon=True).start()

    def request_stop(self, *_args) -> None:
        """Finish the current cycle, then exit. Never mid-order."""
        log.info("stop requested; finishing the current cycle")
        self._stop = True

    def run_once(self, now: dt.datetime | None = None) -> CycleResult:
        at = now or dt.datetime.now(dt.UTC)
        # The chart is read BEFORE the cycle, because the proposer reads
        # ``state.regime`` and this is the only thing that sets it. Refreshing
        # it afterwards left the first cycle with no chart read at all and every
        # later cycle deciding on the previous cycle's chart — a full minute
        # stale, and permanently absent under ``--once``. The reader caches on
        # its own three-minute cadence, so this is not an extra request.
        if self.dashboard is not None and self.dashboard.regime_reader is not None:
            try:
                self.dashboard.regime = self.dashboard.regime_reader()
            except Exception:
                log.exception("chart read failed; the cycle continues without it")
        result = self.engine.tick(at)
        log.info(result.summary())
        for err in result.errors:
            log.warning("cycle error: %s", err)

        # Market-structure history. Without this there is nothing to ever ask
        # whether gamma or flow predicted anything, because there is no record.
        try:
            self._record_history()
        except Exception:
            log.exception("history write failed; cycle unaffected")

        # Learning runs after the cycle and can never affect it. A failure to
        # learn must not stop the bot trading, and a failure to trade must not
        # stop it learning, so this is guarded and separate.
        try:
            self._learn(at, result)
        except Exception:
            log.exception("learning failed; trading unaffected")
        if self.dashboard is not None:
            # The dashboard observes; it is never in the decision path, and a
            # failure to update it must not affect the cycle that just ran.
            try:
                self.dashboard.record_cycle(result)
                self.dashboard.marks = self.engine.marks()
                self.dashboard.snapshot = self.engine.last_snapshot
                self.dashboard.clusters = self.engine.last_clusters
            except Exception:
                log.exception("dashboard update failed; cycle unaffected")
        return result

    def run(self, *, max_cycles: int | None = None) -> list[CycleResult]:
        """Loop until stopped.

        Sleeps the full interval outside market hours rather than spinning, but
        keeps ingesting so the event study and learning still receive data.
        """
        # Signal handlers can only be installed on the main thread. When the
        # loop runs alongside the dashboard it is a worker, and the server owns
        # the signals instead.
        if threading.current_thread() is threading.main_thread():
            signal.signal(signal.SIGINT, self.request_stop)
            signal.signal(signal.SIGTERM, self.request_stop)

        interval = float(self.config["cycle_seconds"])
        results: list[CycleResult] = []
        while not self._stop:
            if max_cycles is not None and len(results) >= max_cycles:
                break
            started = time.monotonic()
            try:
                results.append(self.run_once())
                # Proof of progress for the watchdog. A loop that is alive but
                # stuck raises nothing, so the only evidence is that this stops
                # advancing, and only an observer outside the loop can see it.
                self.watchdog.beat()
                self.save_checkpoint()
            except Exception:
                # A cycle must never take the process down. The next tick retries.
                log.exception("cycle raised; continuing")
            if self._stop:
                break
            time.sleep(max(0.0, interval - (time.monotonic() - started)))
        return results

    def _record_history(self) -> None:
        snap = self.engine.last_snapshot
        if snap is None or self.conn is None:
            return
        record_snapshot(self.conn, snap, market_date(snap.snapshot_ts))
        self._mirror_snapshot(snap)

    def _mirror_snapshot(self, snap) -> None:
        """Copy the snapshot to Postgres, after local disk already has it.

        Ordering matters and is the whole design: SQLite is written first and
        synchronously, Postgres second and best-effort. Supabase is a network
        hop to us-west-2 and a cycle with a 60-second budget cannot have a
        remote database on its critical path. A failure here is queued and
        replayed; the loop is never told.
        """
        if self.mirror is None:
            return
        try:
            ts = snap.snapshot_ts.isoformat()
            quotable = snap.quotable()
            self.mirror.write("chain_summary", {
                "snapshot_ts": ts, "source": snap.source, "spot": snap.spot,
                "contracts_seen": len(snap.quotes),
                "contracts_usable": len(quotable),
                "atm_iv": None, "put_call_oi_ratio": None,
                "data_age_s": int(snap.data_age_s),
                "recorded_at": utcnow_iso(),
            }, conflict_key="snapshot_ts")
            # Opportunistic: an outage leaves rows behind, and the cheapest
            # place to notice recovery is the next cycle that succeeds.
            if self.mirror.pending():
                self.mirror.drain(limit=200)
        except Exception as exc:                     # never reaches the loop
            log.debug("mirror skipped this cycle: %s", type(exc).__name__)

    # --------------------------------------------------------------- learning
    def _learn(self, now: dt.datetime, result: CycleResult) -> None:
        """Record what was believed, settle what has matured, adapt.

        Order matters. Recording happens first so a decision made this cycle is
        never settled in the same one, which would judge a trade on the instant
        it was placed.
        """
        loop = self.learning
        if loop is None:
            return

        # 1. Record every fill, with the belief that produced it.
        for order in result.orders:
            meta = order.intent.meta or {}
            factors = meta.get("factors", {})
            fill = order.fills[0] if order.fills else None
            if fill is None:
                continue
            loop.record(
                decision_id=order.idempotency_key,
                now=now,
                occ_symbol=fill.occ_symbol,
                direction="down" if fill.occ_symbol[-9] == "P" else "up",
                confidence=float(meta.get("confidence", 0.0)),
                event_class=str(meta.get("event_class", "unclassified")),
                sources=tuple(sorted(factors)),
                level=str(result.level).split("_")[0],
                entry_price=fill.price,
                spot=self.engine.last_snapshot.spot if self.engine.last_snapshot else 0.0,
                carried_by=str(meta.get("carried_by", "news")),
                greeks=meta.get("greeks"),
            )

        # 2. Settle everything whose window has fully elapsed.
        marks = self.engine.marks()
        spot = self.engine.last_snapshot.spot if self.engine.last_snapshot else None
        lessons = loop.settle(now, marks=marks, spot=spot,
                              portfolio=self.engine.portfolio)

        # 3. Recalibrate only when something new was learned, and persist.
        if lessons:
            from tbot.compute.confidence import BANDS
            from tbot.data.news import (
                SOURCE_RELIABILITY,
                set_learned_reliability,
            )

            # Always from the frozen priors plus the whole observation history,
            # never from the previous learned value. Compounding would move a
            # source all the way to its recent evidence over enough cycles, and
            # the rule is that learning moves *part way*: one unusual month must
            # not erase a prior built over years.
            cal = loop.recalibrate(
                now,
                band_floors={str(b.band): b.floor for b in BANDS},
                source_weights=dict(SOURCE_RELIABILITY),
                class_direction={},
            )
            loop.save()

            # The step that makes this a loop rather than a mirror. Until now
            # `calibrate()` ran every cycle, was rendered on the dashboard, and
            # changed no decision the bot ever made.
            changed = set_learned_reliability(getattr(cal, "source_weights", None))
            if changed:
                log.info("learning applied: %d source weight(s) now differ from "
                         "their prior", changed)
            self._save_calibration(cal)
            if self.dashboard is not None:
                self.dashboard.precedent = loop.precedent
                self.dashboard.calibration = loop.calibration
                self.dashboard.learning = loop.summary()
                # The loop itself, so the readiness gate can read each outcome's
                # profit, cost and date rather than a summary that has already
                # thrown those away.
                self.dashboard.learning_loop = loop

    def _save_calibration(self, cal) -> None:
        """Persist what was learned, so a restart does not discard it.

        `Calibration.save` has existed since the first version and had no
        caller, so every learned weight was lost on exit -- which on a bot that
        restarted six times in four days means learning could never accumulate
        at all.
        """
        if cal is None:
            return
        try:
            cal.save(Path(self.config["data_dir"]) / "calibration.json")
        except Exception as exc:
            log.warning("could not persist the calibration: %s", exc)

    def close(self) -> None:
        if self.learning is not None:
            self.learning.save()
        self.fetcher.close()
        for closer in self._closers:
            closer()


STALE_BAR_LIMIT_S = 900.0
"""How old the intraday series may be before the chart reads as absent.

Fifteen minutes, on five-minute bars. At that age the series is missing three of
its 390 and still describes the market; at an hour it is missing twelve and the
RSI it produces is about a market that has moved on.

Absent rather than stale is the important half. The conviction model treats an
absent chart as no evidence and a stale one as evidence, so a confident number
computed from old bars is worse than no number at all.
"""


def _register_sources(registry: SourceRegistry) -> None:
    """Register every source, and never let a disabled one count as critical.

    This was the reason the bot could not open a position at all. `yahoo_chain`
    is marked critical and is deliberately switched off, because Yahoo publishes
    a blanket `User-agent: * / Disallow: /` and the standing rule is that
    sources prohibiting automated access are disabled by default. The registry
    then reported a dead critical source on every cycle, the capability ladder
    read that as a degraded system and held at L2_DEFENSIVE, and `L2.may_open`
    is False.

    So a compliance decision silently disabled trading, through a health check,
    for the life of the project. The ladder was working exactly as designed on
    an input that was wrong: **a source we chose not to use is not evidence that
    the system is degraded.** Its absence is a decision, not a failure, and a
    health signal must only carry things that could have gone otherwise.

    Redundancy is unaffected -- Cboe is critical and healthy, and Nasdaq answers
    as the cross-check -- so nothing here weakens the guarantee the flag exists
    to provide.
    """
    for spec in NEWS_SOURCES + CHAIN_SOURCES:
        registry.register(spec.name,
                          critical=spec.critical and spec.enabled,
                          expected_gap_s=spec.expected_gap_s, sparse=spec.sparse)


def _apply_volatility(signals, vols):
    """Re-weight ranked signals by how the option is priced against realised.

    Returns a new list, re-sorted, with the volatility factor recorded on each
    signal's reasons so a decision can still be explained afterwards.
    """
    import dataclasses

    out = []
    for sig in signals:
        vol = vols.get(sig.row.expiry) if vols else None
        if vol is None:
            out.append(sig)
            continue
        f = vol.buyer_factor
        if f == 1.0:
            out.append(sig)
            continue
        conf = round(min(1.0, sig.confidence * f), 4)
        # ``action`` is a stored field, not a property, so it has to be
        # recomputed alongside the confidence that produced it. Replacing one
        # without the other leaves a downgraded signal still saying "buy",
        # which is the worst possible direction for that error.
        if sig.blockers or conf < ACT_THRESHOLD:
            action, quantity = "hold", 0
        else:
            action, quantity = sig.action, sig.quantity
        out.append(dataclasses.replace(
            sig, confidence=conf, action=action, quantity=quantity,
            reasons=[*sig.reasons, f"volatility {vol.richness} ({f:.2f}x)"],
        ))
    out.sort(key=lambda s: -s.confidence)
    return out


def _direction_for(cluster: NewsCluster) -> str:
    """Delegates to the shared resolver so the dashboard cannot diverge."""
    return direction_for_cluster(cluster)


def _structural_reading(snapshot, asof, vols, gamma, regime, accuracy, now):
    """A thesis built from market structure alone, when there is no news.

    Deliberately hard to satisfy, and capped well below what news can reach.
    Three conditions must all hold, which follows the Arena guide's shape — a
    stack of gates, not a blended score — rather than letting a weak reading
    accumulate its way into a trade:

    1. The front expiry must be **cheap** against realised volatility. A buyer
       paying a premium needs a reason, and "no news" is not one.
    2. The chart must give a direction. It may not originate a trade on its own —
       measured over 4,626 five-minute and 5,085 hourly bars, 42 rules produced
       exactly one survivor once overlapping windows were removed, which is what
       chance alone predicts — but it is the only directional input available
       here, so without it there is nothing to express.
    3. The data must be good enough to trust at all.

    The ceiling is 0.80. That is not a tuned value: it is below the 0.90 STRONG
    band, so a structural thesis can never reach full size, and above the 0.75
    act threshold, so it can trade when everything aligns.
    """
    if accuracy is None or not accuracy.is_tradeable:
        return None
    if regime is None:
        return None
    direction = regime.direction if hasattr(regime, "direction") else None
    if direction not in ("up", "down"):
        return None
    front = next(iter(vols.values()), None) if vols else None
    if front is None or front.richness is not Richness.CHEAP:
        return None
    return explain(
        min(0.80, 0.80 * front.buyer_factor / 1.10),
        direction=direction, timing="unscheduled", components={},
        sources=["market structure"], data=accuracy,
    )


def _chart_only_reading(regime, accuracy):
    """A reading carried by the chart alone, for the quiet-news case.

    Deliberately thin. It supplies a *direction* and a low confidence, and the
    real scoring happens in `score_contract`, where the conviction model weighs
    the chart against whatever else has a view and the capability ceiling and
    the learning-mode cap both apply.

    Returns None unless the chart genuinely has a view. `Regime.direction` is
    strict -- momentum and extension must agree -- so an ordinary session
    produces nothing here, which is correct: measured live at RSI 50.9 the
    chart says "unclear", and a bot that traded on that would be trading on
    noise with a number attached.
    """
    if accuracy is None or not accuracy.is_tradeable:
        return None
    direction = getattr(regime, "direction", None) if regime is not None else None
    if direction not in ("up", "down"):
        return None
    return explain(
        0.20,      # a floor, not a forecast: score_contract does the work
        direction=direction, timing="unscheduled", components={},
        sources=["chart"], data=accuracy,
    )


def _sized_for_level(quantity: int, level) -> int:
    """Apply the capability ladder's size multiplier to a proposed quantity.

    `Level.size_multiplier` promises that "position sizing is halved in a
    degraded state rather than unchanged", and until now it was referenced only
    in tests -- so a degraded system sized exactly like a healthy one.

    There is a tension here worth naming rather than resolving silently. The
    smallest tradeable size is one contract, so halving one gives zero, and
    taking that literally would turn L3_REDUCED into a no-trade state -- which
    contradicts `may_open`, which explicitly admits L3. So the multiplier scales
    the quantity and the floor holds at one *for levels that may open at all*.
    A level that may not open is refused earlier, by the ladder, not here.

    The effect today is small because quantity is still hardcoded to one
    upstream, and it becomes real the moment sizing responds to conviction.
    Wiring it now means that change does not silently arrive without its
    safeguard.
    """
    try:
        multiplier = float(level.size_multiplier)
        may_open = bool(level.may_open)
    except AttributeError:
        return quantity
    if not may_open or multiplier <= 0:
        return 0
    return max(1, int(quantity * multiplier))


def _build_agents(config: dict) -> tuple[AgentPanel | None, list]:
    """Assemble the model layer, or return nothing and say why.

    This function is the whole point of the change it arrived with. Every piece
    below -- the ledger, the router, the client, the panel -- was written,
    tested and had **no caller**: forty-one passing tests and not one line in
    ``build``. A component that is built, tested and never called is not a
    feature, so the call path now starts here and is traced in
    ``tests/test_app.py``.

    Returns ``(panel, closers)``. ``None`` when the layer is switched off or has
    no key, which is a supported configuration rather than an error: the
    deterministic path is the floor and it does not need a model.
    """
    if not config.get("llm_enabled", True):
        log.info("agent layer disabled by config; the deterministic path decides")
        return None, []
    api_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if not api_key:
        log.info("no OPENROUTER_API_KEY; the agent layer stays off and the "
                 "deterministic path decides")
        return None, []

    ledger = QuotaLedger(Path(config["data_dir"]) / "llm_quota.sqlite3",
                         quotas=DEFAULT_QUOTAS)
    # The roster is fetched from OpenRouter at startup, off the trading loop.
    # The seed is a measurement dated 2026-09-08 and nothing more: on that day
    # zero of the five models the router previously shipped with produced a
    # usable answer, and two of them no longer existed.
    catalog = ModelCatalog(api_key=api_key, seed=list(DEFAULT_MODELS),
                           timeout_s=float(config["llm_timeout_s"]))
    catalog.refresh(dt.datetime.now(dt.UTC))
    status = catalog.status(dt.datetime.now(dt.UTC))
    log.info("free model roster: %d models, %s", status["count"],
             "live from OpenRouter" if status["live"]
             else f"seed only ({status['error']})")

    router = FreeFirstRouter(
        ledger=ledger,
        models=list(catalog.models),
        spend_ceiling_usd=float(config["llm_spend_ceiling_usd"]),
        # Off, not last. The operator asked for free models only, and the
        # ceiling exists so that a switch flipped later still cannot run away.
        allow_paid=False,
    )
    client = OpenRouterClient(
        api_key=api_key,
        timeout_s=float(config["llm_timeout_s"]),
        # Every configured credential is scrubbed from every prompt by exact
        # value as well as by pattern. An Alpaca secret and a Supabase service
        # key have no recognisable shape, so the patterns alone would miss them.
        secrets=tuple(v for v in (
            os.environ.get("ALPACA_API_KEY"), os.environ.get("ALPACA_API_SECRET"),
            os.environ.get("SUPABASE_SERVICE_KEY"), os.environ.get("SUPABASE_DB_URL"),
            api_key,
        ) if v),
    )
    panel = AgentPanel(
        router=router,
        call=client.as_callable(need_json=True),
        catalog=catalog,
        max_calls_per_day=int(config["llm_daily_call_cap"]),
        budget_s=float(config["llm_cycle_budget_s"]),
    )
    return panel, [client.close, ledger.close]


def _agent_read(panel, cluster, direction: str, now: dt.datetime,
                ceiling: float, context: dict) -> tuple[bool, dict]:
    """Ask the model about the strongest cluster. Returns ``(veto, record)``.

    **The model may remove a thesis and may never originate one.** That is the
    only wiring this layer is entitled to at the moment, and the reason is the
    sample floor: nothing in this repository has yet graded a single model call
    against an outcome, and thirty observations is the minimum before a
    statistic is a finding rather than a story. Letting an ungraded classifier
    supply a direction would be adapting on a sample of zero.

    So agreement changes nothing, disagreement drops the news thesis, and every
    verdict is recorded on the intent. That record is how the thirty
    observations get collected; until they exist, this can only ever make the
    bot trade less, which is the safe direction for an unmeasured input.

    A degraded panel, an unclear answer and a REVIEW sentinel all leave the
    deterministic read exactly as it was. Absence of a model is not evidence
    against a cluster, and the trading loop never waits on one.
    """
    result = panel.evaluate(cluster, now, ceiling=ceiling, context=context)
    record = {
        "direction": str(result.direction),
        "confidence": round(result.confidence, 3),
        "calls": result.model_calls,
        "degraded": result.degraded,
        "notes": list(result.notes),
    }
    if result.model_calls == 0:
        # No model was reached at all. ``PanelResult.degraded`` is not the test:
        # it is also set when the *panel* stage was unavailable after a
        # successful triage, and the first live run threw away a parsed,
        # high-conviction triage verdict for exactly that reason.
        record["verdict"] = "unavailable"
        return False, record
    verdict_direction = str(result.direction)
    if result.view.needs_review or verdict_direction == "review":
        # A parse failure is never a trade, and it is never a veto either: it
        # says nothing about the cluster, only about the response. Read off
        # ``result.direction`` as well as the triage view, because the panel
        # stage has its own REVIEW path and it is the one that speaks last.
        record["verdict"] = "review"
        return False, record
    if verdict_direction not in ("up", "down"):
        record["verdict"] = "unclear"
        return False, record
    agrees = verdict_direction == direction
    record["verdict"] = "agrees" if agrees else "contradicts"
    log.info("agent read %s: keywords say %s, the model says %s (%d call(s))",
             record["verdict"], direction, verdict_direction, result.model_calls)
    return not agrees, record


def _make_proposer(config: dict, state: DashboardState):
    """Turn the whole signal set into order intents.

    The score is::

        conviction x flow x precedent x chart x data quality

    where ``conviction`` is the strongest of the independent evidence paths --
    a corroborated story, or a chart with momentum and extension agreeing.

    News used to sit in that first slot directly, which made it a gate rather
    than an input: a clear technical setup during a quiet news week scored 0.16
    against a 0.75 threshold and could never trade. Tesla files an 8-K a median
    of 21 days apart, so that was most days, and four days of live running
    produced zero orders. See compute/conviction.py for the paths and for what
    allowing more than one of them costs.

    Everything after the conviction is a *quality* term -- can this contract be
    traded, and is the data good enough to price it -- rather than another
    independent opinion about direction.

    Nothing here is decorative. Before this was wired the engine filtered on
    liquidity alone and would have traded without consulting a single signal,
    which is worse than not trading: it would have produced a record that looked
    like a strategy and was not one.

    A language model never enters this path. It classifies news upstream; the
    price, the size and the decision are all computed here.
    """
    learning = bool(config.get("learning_mode", True))
    chart_cap = 1.0 if learning else CHART_CAP_WHEN_LIVE
    act_threshold = (float(config.get("learning_act_threshold", 0.55)) if learning
                     else ACT_THRESHOLD)

    def propose(snapshot: ChainSnapshot, clusters: list[NewsCluster],
                result: CycleResult) -> list[OrderIntent]:
        now = snapshot.ingest_ts
        asof = market_date(snapshot.snapshot_ts)

        # 1. Data quality. A product term, so poor data stops everything.
        # The router's cross-check, if it has one. Passing this is the whole
        # point: `assess_data` has always accepted these two arguments and
        # nothing ever supplied them, so the agreement term sat at its
        # single-source default of 0.85 forever. Data quality multiplies a
        # confidence that must clear 0.75, so that permanent haircut cost about
        # 0.03 of the reachable ceiling — while the bot placed zero orders in
        # four days and two sources sat there agreeing to $0.000.
        selection = state.chain_router.last if state.chain_router else None
        agreement = selection.agreement if selection else None
        accuracy = assess_data(
            snapshot,
            cross_source_error=agreement.error if agreement else None,
            sources_agreeing=selection.sources_agreeing if selection else 1,
        )

        # 2. The chart, as a filter on direction rather than a signal.
        regime = state.regime

        # 3. What the option market says about price, independent of news.
        #    This is a *volatility* reading, not a directional one, and it is the
        #    first question a premium buyer should ask: measured 2026-09-04, the
        #    zero-day contract carried a 13.5-point volatility premium over
        #    realised while every expiry from five days out was priced below it.
        vols = assess_volatility(snapshot, asof, daily_closes=state.daily_closes)

        # 4. Where dealer hedging concentrates. A volatility and target reading,
        #    never a directional one, and UNKNOWN when the flip estimate
        #    straddles spot rather than a guess.
        gamma = read_gamma_regime(snapshot, asof)

        # 5. The strongest news cluster, if there is one.
        #
        #    News is a contributor here, not a gate. It used to be a gate: no
        #    cluster above 40% and the proposer returned an empty list, so on a
        #    quiet news day nothing could trade however strongly everything else
        #    lined up. That is the wrong shape for a signal — in a product an
        #    absent factor multiplies to zero and silently vetoes, when the
        #    honest reading of "no news" is "no information from news", which is
        #    neutral.
        # The capability level caps news confidence. A degraded system is meant
        # to trade less, and the ceiling is how that is expressed: at L3 it is
        # 0.75, exactly the act threshold, so a reduced bot needs everything
        # else perfect before it acts at all. Hardcoding 1.0 here meant the
        # ceiling was computed every cycle, written to the log, and had no
        # effect on a single decision.
        ceiling = result.level.confidence_ceiling
        window = is_in_event_window(now)
        best_reading = None
        best_cluster = None
        for cluster in clusters:
            score = score_cluster(cluster, now, ceiling=ceiling)
            if score.confidence < 0.40:
                continue
            direction = _direction_for(cluster)
            if direction == "unclear":
                continue
            reading = explain(
                score.confidence, direction=direction,
                timing=classify_timing(cluster, now=now),
                components=score.components, sources=sorted(cluster.origins),
                data=accuracy, in_event_window=window.name if window else None,
            )
            if best_reading is None or reading.confidence > best_reading.confidence:
                best_reading, best_cluster = reading, cluster

        # 5b. One model call on the strongest cluster, and only that one.
        #
        # The free tier allows fifty requests a day and the loop runs every
        # sixty seconds, so a call per cluster per cycle would exhaust the
        # budget before the opening bell. One cluster, the strongest, and the
        # panel's own thresholds decide whether even that is worth spending.
        #
        # It is guarded because a failing stage is recorded and the loop
        # continues. There is no version of "the model errored" that should stop
        # the bot trading on evidence it already has.
        agent_record: dict | None = None
        if state.agents is not None and best_reading is not None and best_cluster:
            try:
                veto, agent_record = _agent_read(
                    state.agents, best_cluster, best_reading.direction, now,
                    ceiling,
                    # Market structure only. The spot and the gamma regime are
                    # public within seconds and are what a reader needs to judge
                    # a headline; nothing about the account, the book or the
                    # size goes anywhere near a prompt. "unknown" rather than a
                    # number when the reading is absent -- unknown is not zero,
                    # and it is certainly not a made-up level.
                    {"gex": str(getattr(gamma, "regime", "unknown")),
                     "spot": snapshot.spot,
                     "iv": getattr(next(iter(vols.values()), None),
                                   "implied", None) or "unknown"},
                )
                if veto:
                    result.errors.append(
                        f"agent contradicts the keyword read on "
                        f"{best_cluster.event_class}; news thesis dropped")
                    best_reading, best_cluster = None, None
            except Exception as exc:
                log.exception("agent read failed; the cycle continues without it")
                agent_record = {"verdict": "error", "error": f"{type(exc).__name__}: {exc}"}

        # 6. With no news, a trade can still be justified — at a lower ceiling.
        #
        #    The ceiling is the honest part. News has a mechanism, a corroboration
        #    model and a precedent book behind it. A structure-only thesis has a
        #    mechanism and no measured edge on this data, so it is allowed to
        #    trade but never at full confidence.
        if best_reading is None:
            best_reading = _structural_reading(
                snapshot, asof, vols, gamma, state.regime, accuracy, now)
        if best_reading is None:
            # No news and no structural thesis, but the chart may still have a
            # view -- and since the conviction model landed, the chart is an
            # evidence path in its own right rather than a modifier on someone
            # else's direction.
            #
            # Without this the chart path could never originate anything. It
            # was wired into `score_contract`, and `propose` returned before
            # reaching it, so the whole change was unreachable from the entry
            # point. That is the failure this repository keeps having: a
            # subsystem built, tested, and never called.
            #
            # `_structural_reading` requires the front expiry to be CHEAP, on
            # the sound argument that "a buyer paying a premium needs a reason,
            # and no news is not one". The conviction model supplies a different
            # reason, so richness stops being a veto here and stays what it
            # already is elsewhere -- a multiplier, applied by
            # `_apply_volatility` after ranking. Measured on the live chain, a
            # rich front expiry carries a 0.84 buyer factor, so an expensive
            # option still has to clear the threshold while paying for being
            # expensive.
            best_reading = _chart_only_reading(state.regime, accuracy)
        if best_reading is None:
            result.errors.append(
                "no news cluster above the 40% floor, no structural thesis, "
                "and no chart direction")
            return []

        # 4. What this kind of news has done before.
        book = state.precedent
        prec = (book.lookup(str(best_cluster.event_class))
                if book and best_cluster is not None else None)

        # 7. Score the contracts this account can actually buy.
        #
        # Affordability is filtered BEFORE ranking, not after. Ranking first and
        # filtering second was a real bug: on a $356 underlying the highest
        # scoring contracts are all near the money at $300-500 each, so the top
        # of the ranking was always above the $150 per-contract cap and the
        # engine proposed nothing while 23 affordable contracts sat inside the
        # delta band unexamined. Rank what you can buy.
        cap = min(config["capital"] * config["max_position_fraction"],
                  config.get("max_cost_per_contract", 1e9))
        # Both the affordability cap and the liquidity gate are applied here,
        # before ranking. The liquidity gate is R3's own predicate rather than a
        # copy of it: the two used to disagree, so the proposer would rank and
        # propose a contract that R3 rejected on every cycle, burning the
        # candidate budget against a 30-second deadline.
        by_symbol = {q.occ_symbol: q for q in snapshot.quotes}
        rows = [
            r for r in week_table(snapshot, asof,
                                  max_dte=config.get("max_dte", 45),
                                  limit=400, near_spot=0.25)
            if r.cost <= cap
            and r.occ_symbol in by_symbol
            and passes_liquidity(by_symbol[r.occ_symbol], config)
        ]
        if not rows:
            result.errors.append(f"no contract at or under ${cap:.0f}")
            return []
        signals = rank_contracts(rows, best_reading, precedent=prec,
                                 regime=regime, data=accuracy,
                                 chart_cap=chart_cap,
                                 act_threshold=act_threshold)

        # The volatility reading applies per expiry, so it is folded in after
        # ranking rather than inside score_contract, which sees one contract at a
        # time and has no view of the term structure. Bounded 0.70-1.10, so it
        # can discourage or mildly encourage and never carry a trade alone.
        # Measured 2026-09-04: the zero-day contract carried a 13.5-point
        # volatility premium over realised while every expiry from five days out
        # was priced below it, and the $150 cap pushes the affordable set toward
        # exactly the short-dated contracts where the premium is richest.
        signals = _apply_volatility(signals, vols)

        surface = build_surface(snapshot, asof)
        intents: list[OrderIntent] = []

        for sig in signals:
            if not sig.is_actionable:
                continue
            quote = next((q for q in snapshot.quotes
                          if q.occ_symbol == sig.row.occ_symbol), None)
            if quote is None or quote.ask * 100.0 > cap:
                continue
            rp = reprice(quote, surface=surface, live_spot=snapshot.spot,
                         asof=asof, staleness_s=snapshot.data_age_s, now=now)
            if rp is None:
                continue
            limit = rp.marketable_limit("buy")
            if limit is None:
                continue      # the market is asking above fair value
            friction = quote.round_trip_friction()
            if friction is None:
                continue
            qty = _sized_for_level(sig.quantity, result.level)
            if qty <= 0:
                continue
            intents.append(OrderIntent(
                legs=[Leg(quote=quote, side=Side.BUY)],
                quantity=qty,
                limit_price=limit,
                submitted_at=now,
                profit_target=friction * config["target_friction_multiple"],
                quote_age_s=snapshot.data_age_s,
                underlying_age_s=0.0,
                meta={"repriced": {quote.occ_symbol: rp.theo},
                      "confidence": sig.confidence,
                      # Which evidence path produced this belief, carried so the
                      # reflection can grade the paths separately. Recorded at
                      # the moment the belief is formed; inferring it afterwards
                      # from the factor values would be a reconstruction, and a
                      # reconstruction of the thing being measured is not a
                      # measurement.
                      "carried_by": sig.carried_by,
                      "agreement": sig.agreement,
                      # The model's verdict on the cluster that carried this
                      # trade, recorded at the moment the belief was formed.
                      # It changed nothing here -- agreement is not a bonus --
                      # and it exists so that the reflection can eventually grade
                      # the classifier against outcomes. Thirty resolved trades
                      # is the floor before that is a finding; there are none
                      # yet, so this is collection, not evidence.
                      "agent": agent_record,
                      # The greeks the decision was made on, carried so the
                      # reflection can say *why* the trade won or lost rather
                      # than only whether it did. Measured on this chain, decay
                      # runs 8.61% of premium a day against a 2.8% round-trip
                      # spread -- three times the friction -- so "right and
                      # eaten by theta" is the common loss, and it implies a
                      # completely different correction from "wrong".
                      "greeks": {"delta": quote.delta, "theta": quote.theta,
                                 "vega": quote.vega, "iv": quote.iv},
                      # There may be no cluster at all: the structural thesis
                      # exists precisely for the quiet-news case. Dereferencing
                      # it unconditionally raised AttributeError, which the
                      # engine caught and recorded as a cycle error, so the
                      # whole no-news path failed silently and looked like
                      # "nothing qualified" rather than a crash.
                      "headline": (best_cluster.items[0].title
                                   if best_cluster and best_cluster.items else
                                   "market structure, no news"),
                      "event_class": (str(best_cluster.event_class)
                                      if best_cluster else "structural"),
                      "factors": {"news": sig.news_factor, "flow": sig.flow_factor,
                                  "precedent": sig.precedent_factor,
                                  "chart": sig.regime_factor,
                                  "data": sig.data_factor}},
            ))

        # Cheapest friction first: the daily cost budget is finite, so the order
        # of consideration decides what gets it.
        intents.sort(key=lambda i: i.round_trip_friction() or float("inf"))
        return intents

    return propose


def build(env: dict[str, str] | None = None, *, broker: Broker | None = None) -> Application:
    """Assemble the application from configuration."""
    config = load_config(env)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-7s %(message)s",
        datefmt="%H:%M:%S",
    )

    conn = connect(config["sqlite_path"])
    migrate(conn)

    # Postgres mirror. Absent credentials this disables itself quietly, which is
    # a supported configuration rather than an error.
    load_dotenv()
    mirror = PostgresMirror(
        queue_path=Path(config["data_dir"]) / "mirror_queue.db")
    settings = ConfigTable(
        mirror=mirror, cache_path=Path(config["data_dir"]) / "config_cache.json")
    if mirror.enabled and mirror.connect():
        mirror.apply_schema(to_postgres_schema(
            (Path(__file__).parent / "storage" / "schema.sql").read_text()))
        log.info("Postgres mirror connected; %d rows queued locally",
                 mirror.pending())
        settings.seed(config, now=utcnow_iso())

    # Editable settings, overlaid on the built-in defaults. Every row is checked
    # for type and against a hard bound before it is believed: a settings table
    # feeds the risk engine rather than bypassing it, and a bad value there does
    # not look like an order -- it looks like a policy, and is obeyed silently.
    # How many configurations this project has ever evaluated. The readiness
    # gate widens its interval by it, so a result selected from many attempts is
    # not read as though it were the only one tried.
    overlay = settings.load(config)
    if overlay:
        config = {**config, **overlay}

    registry = SourceRegistry()
    _register_sources(registry)
    fetcher = Fetcher(registry=registry)
    for spec in NEWS_SOURCES + CHAIN_SOURCES:
        from urllib.parse import urlsplit
        fetcher.set_rate_limit(urlsplit(spec.url).netloc, spec.min_interval_s)

    enabled_chain = [s for s in CHAIN_SOURCES if s.enabled and s.name != "yahoo_chain"]
    yahoo = YahooChainClient()
    nasdaq = NasdaqChainClient()
    yahoo_enabled = any(s.name == "yahoo_chain" and s.enabled for s in CHAIN_SOURCES)

    def get_news(now: dt.datetime) -> list[NewsItem]:
        items, _ = fetch_news(fetcher, now=now)
        return items

    latest: dict[str, ChainSnapshot | None] = {"chain": None}
    intraday_client = StockAnalysisIntradayClient()
    bars_client = YahooBarClient()
    daily_client = StockAnalysisBarClient()
    bars_allowed = yahoo_allowed()
    bar_cache: dict[str, object] = {"series": None, "at": None,
                                    "daily": [], "daily_at": None}

    def get_regime():
        """Read the 5-minute chart, refreshed at most every few minutes.

        Bars are fetched on their own cadence rather than every cycle: a
        5-minute bar cannot change more often than every five minutes, so a
        60-second loop asking every cycle would be three requests of waste for
        every one that could carry new information.
        """
        now_ = dt.datetime.now(dt.UTC)
        # Five-minute bars come from stockanalysis.com, whose robots.txt permits
        # the /api/ path on both the site and its API host and whose terms carry
        # no clause about automated access. Measured 2026-09-08: 390 bars, 78 on
        # each of five sessions, which clears the 260 the regime read needs.
        #
        # Yahoo is the fallback and only when the operator has accepted its
        # terms risk: query1.finance.yahoo.com publishes a blanket
        # "User-agent: * / Disallow: /", verified 2026-09-04. It is tried only
        # after the permitted source has actually failed, never in preference to
        # it, so the normal path never touches a prohibited host.
        last = bar_cache["at"]
        if last is None or (now_ - last).total_seconds() > 180:
            series = intraday_client.fetch(config["symbol"], interval="5m")
            if series is None and bars_allowed:
                series = bars_client.fetch(config["symbol"], interval="5m")
            if series is not None:
                bar_cache["series"] = series
                bar_cache["at"] = now_
            else:
                log.warning("no five-minute bars this cycle; the chart read, "
                            "MACD and RSI degrade to absent rather than to a "
                            "guess")
        # Daily closes for the realised-volatility baseline. Refreshed far less
        # often than the intraday bars: a daily series changes once a day.
        last_d = bar_cache["daily_at"]
        if last_d is None or (now_ - last_d).total_seconds() > 3600:
            # Daily closes come from stockanalysis.com rather than Yahoo: its
            # robots.txt permits the /api/ path, whereas Yahoo's host is a
            # blanket disallow. Ten years of daily bars with volume, keyless.
            closes = daily_client.closes(config["symbol"])
            if closes:
                bar_cache["daily"] = closes
                bar_cache["daily_at"] = now_
        if dashboard is not None:
            dashboard.daily_closes = bar_cache["daily"]

        # A cached series is kept when a fetch fails, which is right -- one bad
        # response must not erase the chart. Measured live: this vendor returned
        # 400 for a single cycle at 04:19 and 200 again minutes later, with no
        # header or path change involved.
        #
        # But it is bounded. These are five-minute bars, so a series fifteen
        # minutes old is missing three of its 390 and still describes the
        # market; an hour old it is missing twelve, and the RSI it produces is
        # about a market that has moved on. Past the bound the chart becomes
        # *absent* rather than stale, because the conviction model treats an
        # absent chart as no evidence and a stale one as evidence -- and a
        # confident number computed from old bars is worse than no number.
        series = bar_cache["series"]
        at = bar_cache["at"]
        if series is None or at is None:
            return None
        age_s = (now_ - at).total_seconds()
        if age_s > STALE_BAR_LIMIT_S:
            log.warning("five-minute bars are %.0f minutes old, past the "
                        "%.0f-minute limit; the chart reads as absent rather "
                        "than stale", age_s / 60, STALE_BAR_LIMIT_S / 60)
            return None
        return read_regime(series)

    def get_marks() -> dict[str, float]:
        """Current mid for every contract in the latest snapshot.

        Without this the bot holds positions it cannot price and freezes, which
        is the correct response to missing marks but the wrong outcome when the
        marks are sitting in the snapshot it just fetched.
        """
        snap = latest.get("chain")
        if snap is None:
            return {}
        return {q.occ_symbol: q.mid for q in snap.quotes if q.mid is not None}

    def _cboe(now: dt.datetime) -> ChainSnapshot | None:
        for spec in enabled_chain:
            snap = fetch_chain(fetcher, spec, now=now)
            if snap is not None:
                return snap
        return None

    def _yahoo(now: dt.datetime) -> ChainSnapshot | None:
        return yahoo.fetch(config["symbol"], now=now) if yahoo_enabled else None

    def _nasdaq(now: dt.datetime) -> ChainSnapshot | None:
        """A third, independent chain. Greeks solved locally, not vendor-supplied.

        Added 2026-09-04 after Yahoo began returning 429 on every request, which
        left Cboe as the only working chain source — a single point of failure
        for the data every trade is priced from.

        Cross-validated against Cboe the same minute over 2,348 shared contracts:
        median mid-price difference **$0.000** (p90 $0.05), and locally-solved
        implied volatility within **0.3 percentage points** of Cboe's vendor
        figure on 1,933 contracts five or more days out. So this is a real
        alternative rather than a worse one, and it publishes a fresher
        timestamp: 38 seconds against Cboe's fifteen-minute delay.
        """
        # Nasdaq publishes no underlying price with the chain, so the spot from
        # the previous cycle's snapshot is used. On the very first cycle there
        # is none and this source is simply unavailable — Cboe answers, and a
        # guessed spot would mis-solve every implied volatility in the chain.
        prior = latest.get("chain")
        spot = prior.spot if prior else None
        if not spot:
            return None
        return nasdaq.fetch(config["symbol"], spot=spot,
                            asof=market_date(now), ingest_ts=now)

    # Ordered by expected quality, but the router measures rather than trusts
    # the order: a source that answers is not a source that is usable.
    def _publish(snap: ChainSnapshot) -> None:
        """Make the winning snapshot's spot available to the cross-check source."""
        latest["chain"] = snap

    chain_router = ChainRouter(
        fetchers=[("cboe_delayed", _cboe),
                  ("nasdaq_chain", _nasdaq),
                  ("yahoo_chain", _yahoo)],
        publish_chosen=_publish,
    )

    def get_chain(now: dt.datetime) -> ChainSnapshot | None:
        """Best available source this cycle. Sources are never blended."""
        selection = chain_router.fetch(now)
        for attempt in selection.attempts:
            health = registry.sources.get(attempt.name)
            if health is None:
                continue
            if attempt.skipped:
                # Neither a success nor a failure: nothing was asked. Recording
                # a failure here gave a healthy feed a failure history it never
                # earned, and a dead *critical* source pins the capability
                # ladder at L2_DEFENSIVE, which cannot open a position.
                continue
            if attempt.ok:
                health.record_success(now, content_ts=now)
            else:
                health.record_failure(now, attempt.error)
        if selection.snapshot is not None:
            latest["chain"] = selection.snapshot
        return selection.snapshot

    dashboard = DashboardState(
        config=config, portfolio=None, registry=registry, snapshot=None,
        precedent=PrecedentBook(),
    )
    dashboard.regime_reader = get_regime
    dashboard.chain_router = chain_router
    # The agent layer. Reached from the proposer through ``state.agents``; there
    # is no dashboard route that touches it, because an interface that could act
    # on the bot is a second path into the risk engine.
    agents, agent_closers = _build_agents(config)
    dashboard.agents = agents
    # How many configurations this project has ever evaluated. The readiness
    # gate widens its interval by it, so a result selected from many attempts is
    # not read as though it were the only one tried.
    dashboard.n_trials = max(1, TrialRegistry(
        path=Path(config["data_dir"]) / "trials.json").n)

    engine = Engine(
        ladder=CapabilityLadder(registry),
        portfolio=rebuild_portfolio(conn, float(config["capital"])),
        broker=broker or SimulatedBroker(),
        config=config,
        fetch_news=get_news,
        fetch_chain=get_chain,
        propose=_make_proposer(config, dashboard),
        on_order=lambda order: record_order(conn, order,
                                            underlying=config["symbol"]),
        marks=get_marks,
        dry_run=bool(config["dry_run"]),
    )
    dashboard.portfolio = engine.portfolio
    ckpt = Checkpoint(Path(config["sqlite_path"]).with_name("checkpoint.json"))
    learning = LearningLoop(
        path=Path(config["sqlite_path"]).with_name("lessons.json"))
    restored = learning.load()
    if restored:
        log.info("restored %d prior lessons across %d event classes",
                 restored, len(learning.precedent.classes()))
    dashboard.precedent = learning.precedent

    return Application(
        checkpoint=ckpt, learning=learning, conn=conn, mirror=mirror,
                       config=config, engine=engine, fetcher=fetcher,
                       registry=registry, dashboard=dashboard,
                       _closers=[yahoo.close, bars_client.close,
                                 intraday_client.close, daily_client.close,
                                 nasdaq.close, mirror.close, *agent_closers])


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(prog="tbot", description="TSLA options paper-trading bot")
    parser.add_argument("--once", action="store_true", help="run a single cycle and exit")
    parser.add_argument("--cycles", type=int, default=None, help="stop after N cycles")
    parser.add_argument("--status", action="store_true",
                        help="print configuration and source health, then exit")
    parser.add_argument("--serve", action="store_true",
                        help="run the bot and serve the command centre")
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--install-service", action="store_true",
                        help="start automatically at login and after a crash")
    parser.add_argument("--uninstall-service", action="store_true")
    parser.add_argument("--service-status", action="store_true")
    args = parser.parse_args(argv)

    if args.install_service or args.uninstall_service or args.service_status:
        from tbot.ops import service

        if args.service_status:
            st = service.status()
            print("auto-restart service")
            for k, v in st.items():
                print(f"  {k:<12} {v}")
            if not st.get("installed"):
                print("\n  install with: tbot --install-service")
            return 0
        if args.uninstall_service:
            print("removed" if service.uninstall() else "not installed")
            return 0
        # launchd does not read a shell profile, so anything the bot needs
        # must travel in the job definition itself.
        path = service.install(port=args.port, env={
            k: v for k, v in os.environ.items()
            if k.startswith("TBOT_") or k.startswith("ALPACA_")
            or k.startswith("OPENROUTER_") or k.startswith("SUPABASE_")
        })
        print(f"installed {path}")
        print("  starts at login, restarts after any crash, throttled to 30s")
        return 0

    app = build()
    try:
        if args.status:
            _print_status(app)
            return 0
        if args.once:
            app.run_once()
            return 0
        if args.serve:
            _serve(app, port=args.port, max_cycles=args.cycles)
            return 0
        app.run(max_cycles=args.cycles)
        return 0
    finally:
        app.close()


def _serve(app: Application, *, port: int, max_cycles: int | None) -> None:
    """Run the trading loop and the dashboard together.

    The loop runs in a background thread and the web server in the foreground.
    They share only the dashboard state, and the server can never call into the
    engine, so a stalled request cannot delay a cycle.
    """
    import uvicorn

    from tbot.web.api import create_app

    def on_restart(record: Restart) -> None:
        # Restarting is only safe because the engine reconciles with the venue
        # before its first decision. Clearing the flag forces that to happen
        # again, so a crash between placing an order and recording it cannot
        # become a second position. A duplicate costs money; being down does not.
        app.engine.reconciled = False
        app.restarts.append(record)
        if app.dashboard is not None:
            app.dashboard.restarts = app.restarts
        log.warning("recovered: %s", record.describe())

    supervisor = Supervisor(
        run=lambda: app.run(max_cycles=max_cycles),
        watchdog=app.watchdog,
        on_restart=on_restart,
    )
    app.supervisor = supervisor
    if app.dashboard is not None:
        app.dashboard.watchdog = app.watchdog
    prior = app.resume()
    if prior:
        log.info("resuming after a previous run: %d cycles, %d restarts",
                 prior.get("cycles", 0), prior.get("restarts", 0))

    worker = threading.Thread(
        target=supervisor.supervise, daemon=True, name="tbot-loop",
    )
    worker.start()

    # The watchdog observes from outside the loop, which is the only place a
    # stall is visible. A stuck cycle raises nothing, so without this the
    # process would sit there looking healthy and trading nothing.
    def watch() -> None:
        while not app._stop:
            time.sleep(30.0)
            if app.watchdog.expired():
                log.error("loop stalled for %.0fs; forcing a restart",
                          app.watchdog.idle_s)
                app.watchdog.beat()          # so it fires once, not every 30s
                app.request_stop_loop()

    threading.Thread(target=watch, daemon=True, name="tbot-watchdog").start()
    log.info("command centre on http://127.0.0.1:%d", port)
    uvicorn.run(create_app(app.dashboard), host="127.0.0.1", port=port,
                log_level="warning")


def _print_status(app: Application) -> None:
    cfg = app.config
    now = dt.datetime.now(dt.UTC)
    session = session_for(now.astimezone(ET).date())
    print("Trading-Bot status")
    print(f"  symbol            {cfg['symbol']}")
    print(f"  capital           ${cfg['capital']:,.0f} ({cfg['account_type']})")
    print(f"  dry run           {cfg['dry_run']}")
    print(f"  max position      {cfg['max_position_fraction']:.0%}")
    print(f"  liquidity gate    premium >= ${cfg['min_premium']:.2f}, "
          f"spread <= {cfg['max_spread_fraction']:.0%}, OI >= {cfg['min_open_interest']}")
    print(f"  profit target     >= {cfg['target_friction_multiple']:.0f}x friction")
    print(f"  friction budget   {cfg['daily_friction_budget_fraction']:.1%} of capital "
          f"(${cfg['capital'] * cfg['daily_friction_budget_fraction']:,.0f}/day)")
    print(f"  storage           {cfg['sqlite_path']}")
    if session:
        print(f"  session today     {session.open:%H:%M}-{session.close:%H:%M} ET"
              f"{' (early close)' if session.is_early_close else ''}")
    else:
        print("  session today     market closed")
    print("\nSources")
    for spec in NEWS_SOURCES + CHAIN_SOURCES:
        state = "enabled " if spec.enabled else "disabled"
        note = f"  {spec.note}" if spec.note else ""
        print(f"  {state} {spec.name:<16}{note}")


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
