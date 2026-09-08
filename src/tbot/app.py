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

from tbot.broker.base import Broker
from tbot.broker.simulator import SimulatedBroker
from tbot.compute.confidence import assess_data, explain
from tbot.compute.contracts import week_table
from tbot.compute.conviction import CHART_CAP_WHEN_LIVE
from tbot.compute.decision import ACT_THRESHOLD, rank_contracts
from tbot.compute.gex import read_gamma_regime
from tbot.compute.opening_drive import (
    OPENING_DRIVE_CONFIDENCE,
    OpeningDriveLog,
    read_drive,
    select_contract,
)
from tbot.compute.opening_drive import STRATEGY as OPENING_DRIVE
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
    record_decision,
    record_order,
    record_rejection,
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
    """Shut the process down. Set once and never cleared."""
    _restart_loop: bool = False
    """Break the current loop and come back. Cleared by the loop that acts on it.

    A separate flag from ``_stop`` because the two mean opposite things, and
    sharing one cost a stop: ``request_stop_loop`` raised ``_stop`` and had a
    timer thread clear it half a second later, so a SIGTERM arriving inside that
    window was silently withdrawn and the process went on trading. ``_stop`` is
    also what the watchdog thread reads to decide whether to keep watching, so
    for that half second every observer was told the wrong thing.
    """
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
        back, and it must never be confused with the other: raising ``_stop``
        for half a second and clearing it from a timer thread meant a SIGTERM in
        that window was cancelled by the timer, with nothing raised and nothing
        logged to say the operator's stop had been dropped.

        The flag is consumed by the loop it was aimed at rather than by a clock.
        A timer could also clear it before the loop noticed -- and a stalled
        cycle, the case the watchdog exists for, is precisely the one that
        cannot check a flag within half a second -- so the forced restart was
        dropped and the stall continued.
        """
        self._restart_loop = True

    def request_stop(self, *_args) -> None:
        """Finish the current cycle, then exit. Never mid-order.

        The supervisor is told as well, because its whole job is to restart
        anything that returns and a loop that has been told to stop returns at
        once: without this it records a clean exit, waits its backoff and calls
        the loop again, for ever. That could not be seen while the stop flag was
        being cleared half a second later -- the loop just carried on trading --
        and it appears the moment a stop actually sticks.
        """
        log.info("stop requested; finishing the current cycle")
        self._stop = True
        if self.supervisor is not None:
            self.supervisor.request_stop()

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

        # What was considered and what stopped it. On a session with no fills
        # this is the only evidence the run produces.
        self._record_refusals(at, result)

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
        while not self._stop and not self._restart_loop:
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
            if self._stop or self._restart_loop:
                break
            time.sleep(max(0.0, interval - (time.monotonic() - started)))
        if self._restart_loop:
            # Spent here, by the loop it was aimed at, so the supervisor's next
            # call to `run` proceeds. A shutdown is never cleared this way: a
            # stop, once asked for, stands.
            self._restart_loop = False
            log.warning("loop restart requested; handing back to the supervisor")
        return results

    def _record_refusals(self, now: dt.datetime, result) -> None:
        """Write down what the bot considered and what stopped it.

        `record_decision` and `record_rejection` have existed since the first
        version with **no caller**, so the `decision` and `rejection` tables were
        empty while the bot declined to trade on every cycle of every session.

        Their own module says why that matters: "The refusals matter as much as
        the trades. A dry run's most informative artefact is the record of what
        it would have done and what stopped it." On a two-week run whose product
        is the collected data, and on a morning that has produced no fills at
        all, the refusals are not merely informative -- they are the entire
        dataset.

        Never raises. A bookkeeping failure must not cost the cycle.
        """
        if self.conn is None:
            return
        try:
            level = str(result.level).split("_")[0]
            # Without the contract, deliberately. `RiskDecision` carries only
            # `allowed` and `verdicts`, so the symbol is not reachable from here
            # and pairing decisions to intents by position would be a guess that
            # looked like a fact. The rule code and its detail are the part that
            # answers "why is it not trading"; the contract can be added when
            # the decision carries it, and not by inference.
            for d in result.decisions:
                for v in d.failures:
                    record_rejection(self.conn, as_of=now, rule_code=v.rule,
                                     detail=v.detail[:400],
                                     underlying=self.config["symbol"])
            # A cycle that produced no candidate at all is a refusal too, and
            # the one the "why not trading" panel is really about. Recorded
            # against a synthetic rule code so it can be counted alongside the
            # rest rather than living only in a log line.
            for err in result.errors:
                record_rejection(self.conn, as_of=now, rule_code="NO_CANDIDATE",
                                 detail=err[:400],
                                 underlying=self.config["symbol"])
            for order in result.orders:
                meta = order.intent.meta or {}
                record_decision(
                    self.conn, decision_id=order.idempotency_key, as_of=now,
                    action="buy", capability_level=level,
                    occ_symbol=order.intent.legs[0].quote.occ_symbol,
                    qty=order.intent.quantity,
                    limit_price=order.intent.limit_price,
                    confidence=float(meta.get("confidence", 0.0)),
                    rationale=str(meta.get("headline", ""))[:400],
                    underlying=self.config["symbol"])
        except Exception as exc:
            log.debug("refusals not recorded: %s", type(exc).__name__)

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


def configure_logging(level: int = logging.INFO) -> None:
    """Stamp the log in Eastern, like every other time in this system.

    The default stamps the machine's local zone. On a CDT machine that put
    ``08:21`` beside a cycle summary reading ``09:21`` -- the same instant, an
    hour apart, on adjacent lines -- and it cost real minutes to diagnose a log
    that had "stopped" and was perfectly current.

    The standing rule is that the market's clock is Eastern and never the
    machine's, and the log is where that rule is read most often.
    """
    logging.basicConfig(
        level=level,
        format="%(asctime)s ET %(levelname)-7s %(message)s",
        datefmt="%H:%M:%S",
        force=True,
    )
    logging.Formatter.converter = lambda *_: dt.datetime.now(ET).timetuple()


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


def _apply_volatility(signals, vols, act_threshold: float = ACT_THRESHOLD):
    """Re-weight ranked signals by how the option is priced against realised.

    Returns a new list, re-sorted, with the volatility factor recorded on each
    signal's reasons so a decision can still be explained afterwards.

    ``act_threshold`` must be the one the caller actually decided with. It used
    to be the module-level 0.75 unconditionally, so in learning mode every
    signal was ranked at 0.44, re-tested here at 0.75, and downgraded to "hold"
    -- silently undoing the threshold the operator's run is configured with, at
    the last step before the risk engine. A second copy of a decision boundary
    is a second decision boundary.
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
        if sig.blockers or conf < act_threshold:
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


def describe_empty_universe(*, near: int, affordable: int, quoted: int,
                            cap: float, config: dict) -> str:
    """Name the filter that actually emptied the candidate list.

    "Why not trading" is the one panel whose entire job is naming the true
    constraint, and it was naming the wrong one: a flat "no contract at or under
    $X" whatever the cause. Measured at the 2026-09-08 open, on the chain the
    bot was holding, there were 115 contracts in the window and **51 under the
    cap** -- affordability was not binding at all. The liquidity gate and the
    volume filter had removed the rest, and the message sent the reader to the
    single constraint that was fine.

    On this panel that is worse than saying nothing, because it is specific,
    plausible and wrong.

    A function rather than an expression inline, so the wording can be tested
    without standing up a proposer and a chain.
    """
    if near == 0:
        return (f"no contract near spot with volume in the "
                f"{config.get('max_dte', 45)}-day window")
    if affordable == 0:
        return f"{near} contracts near spot, none at or under ${cap:,.0f}"
    if quoted == 0:
        return f"{affordable} affordable, none with a usable quote"
    return (f"{quoted} affordable and quoted, none passing the liquidity gate "
            f"(min premium ${config['min_premium']:.2f}, max spread "
            f"{config['max_spread_fraction']:.0%}, min open interest "
            f"{config.get('min_open_interest', 0)})")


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


def _opening_drive_intents(
    snapshot: ChainSnapshot, result: CycleResult, *, config: dict,
    state: DashboardState, drive_log: OpeningDriveLog, surface, asof: dt.date,
) -> list[OrderIntent]:
    """The Opening Drive's proposal for this cycle: one intent at most, or none.

    Deliberately independent of the news, structural and chart paths. Its entire
    justification is that it fires on a **clock** rather than on a story, so it
    runs before the proposer's own early returns rather than after them — the
    days it exists to cover are precisely the days on which those paths return
    nothing, and a strategy reachable only when another one already fired would
    collect nothing at all.

    The clock is ``result.at``, the engine's tick time, and not the ``now`` the
    rest of the proposer uses. That ``now`` is ``snapshot.ingest_ts``, which is
    whenever the chain was fetched; the window here is twelve minutes wide and
    the engine's clock is the authoritative one, so judging the window against a
    fetch time would be judging the wrong moment.

    Pricing goes through the same repricer and the same marketable limit as the
    news path, on purpose. Two paths that price differently drift apart, and
    this repository has already paid for a proposer whose liquidity test
    disagreed with R3's.
    """
    reading = read_drive(now=result.at, series=state.intraday,
                         config=config, drive_log=drive_log)
    state.opening_drive = reading
    if not reading.fires:
        # Recorded only inside the window. Outside it the answer is "not yet"
        # on every one of the day's several hundred cycles, and a log line that
        # appears every cycle is a log line nobody reads.
        if reading.in_window:
            result.errors.append(reading.describe())
        return []

    quote = select_contract(snapshot, reading, asof=asof, config=config)
    if quote is None:
        result.errors.append(
            f"{reading.describe()}, and no contract in the nearest expiries is "
            f"inside the lab budget, the delta band and the liquidity gate")
        return []

    now = snapshot.ingest_ts
    rp = reprice(quote, surface=surface, live_spot=snapshot.spot, asof=asof,
                 staleness_s=snapshot.data_age_s, now=now)
    if rp is None:
        result.errors.append(f"{reading.describe()}, and {quote.occ_symbol} "
                             f"could not be repriced")
        return []
    limit = rp.marketable_limit("buy")
    if limit is None:
        # A normal outcome, not an error: the market is asking above fair value.
        result.errors.append(f"{reading.describe()}, and {quote.occ_symbol} is "
                             f"offered above fair value")
        return []
    friction = quote.round_trip_friction()
    if friction is None:
        return []
    qty = _sized_for_level(1, result.level)
    if qty <= 0:
        return []
    return [OrderIntent(
        legs=[Leg(quote=quote, side=Side.BUY)],
        quantity=qty,
        limit_price=limit,
        submitted_at=now,
        profit_target=friction * config["target_friction_multiple"],
        quote_age_s=snapshot.data_age_s,
        underlying_age_s=0.0,
        meta={"strategy": OPENING_DRIVE,
              # Graded on its own. Averaged into the news path, a clock-fired
              # trade with no measured edge would be indistinguishable from a
              # corroborated story, which defeats the point of running it.
              "carried_by": OPENING_DRIVE,
              "confidence": OPENING_DRIVE_CONFIDENCE,
              "event_class": OPENING_DRIVE,
              "agreement": "single",
              "headline": reading.describe(),
              "repriced": {quote.occ_symbol: rp.theo},
              "greeks": {"delta": quote.delta, "theta": quote.theta,
                         "vega": quote.vega, "iv": quote.iv},
              "drive": {"direction": reading.direction, "move": reading.move,
                        "session_open": reading.session_open,
                        "last": reading.last},
              "factors": {"opening_drive": OPENING_DRIVE_CONFIDENCE}},
    )]


def _note_opening_drive(drive_log: OpeningDriveLog, order) -> None:
    """Write the day to disk once the order has actually become a position.

    On the fill, not on the submission and not on the proposal. A risk rejection
    is not a fire, and neither is a limit that rests and never trades: the
    simulator returns ACCEPTED for an order whose limit did not reach the
    market, and three of this morning's twelve orders rested. Burning the day on
    one of those would retire the strategy for the session having taken no
    position at all -- and the twelve-minute window would be long gone by the
    time anyone noticed.

    The docstring said "once the venue has actually taken the order" while the
    code accepted a resting one, which is the gap this closes.

    In dry run nothing fills, so nothing is recorded and the drive re-proposes
    on each cycle inside the window. That is the same behaviour every other path
    has in dry run, and it is the correct one: the "once daily" rule is about
    positions, and in dry run there are none.
    """
    meta = order.intent.meta or {}
    if meta.get("strategy") != OPENING_DRIVE or meta.get("exit"):
        return
    if not order.fills:
        return
    at = order.intent.submitted_at or order.submitted_at
    drive = meta.get("drive", {})
    drive_log.record(
        market_date(at),
        occ_symbol=order.intent.legs[0].quote.occ_symbol,
        direction=str(drive.get("direction", "unknown")),
        move=drive.get("move"),
        at=at,
    )


def _make_proposer(config: dict, state: DashboardState,
                   drive_log: OpeningDriveLog | None = None):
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

        # Built once and shared. Both the news path and the Opening Drive price
        # against it, and extracting the surface twice a cycle would be the same
        # work done twice against a 30-second deadline.

        # Built once and shared. Both the news path and the Opening Drive price
        # against it, and extracting the surface twice a cycle would be the same
        # work done twice against a 30-second deadline.
        surface = build_surface(snapshot, asof)

        # 0. The Opening Drive (F23), first because it is the one path that
        #    does not depend on anything below it. It fires on a clock, and the
        #    sessions it exists to cover are the ones where the news path clears
        #    nothing -- so every early return after this point returns the
        #    drive's intent rather than an empty list. A strategy reachable only
        #    once another one has already succeeded is not reachable.
        drive_intents: list[OrderIntent] = []
        if drive_log is not None:
            drive_intents = _opening_drive_intents(
                snapshot, result, config=config, state=state,
                drive_log=drive_log, surface=surface, asof=asof)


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
            return drive_intents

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
        # Counted stage by stage so the failure can name the filter that
        # actually bit. The message here used to be a flat "no contract at or
        # under $X", which was wrong more often than right: measured at the
        # 2026-09-08 open there were 115 contracts in the window and 51 under
        # the cap, and the survivors were removed by the liquidity gate and the
        # volume filter. Naming affordability sent the reader to the one
        # constraint that was not binding, on the panel whose entire job is to
        # say why the bot is not trading.
        near = week_table(snapshot, asof, max_dte=config.get("max_dte", 45),
                          limit=400, near_spot=0.25)
        affordable = [r for r in near if r.cost <= cap]
        quoted = [r for r in affordable if r.occ_symbol in by_symbol]
        rows = [r for r in quoted
                if passes_liquidity(by_symbol[r.occ_symbol], config)]
        if not rows:
            result.errors.append(describe_empty_universe(
                near=len(near), affordable=len(affordable), quoted=len(quoted),
                cap=cap, config=config))
            return drive_intents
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
        signals = _apply_volatility(signals, vols, act_threshold)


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
        return drive_intents + intents

    return propose


def build(env: dict[str, str] | None = None, *, broker: Broker | None = None) -> Application:
    """Assemble the application from configuration."""
    config = load_config(env)
    configure_logging()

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
        settings.seed(config, now=utcnow_iso())   # also purges dead rows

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
        """Current mid for every held contract, from the chosen source first.

        Without this the bot holds positions it cannot price and freezes, which
        is the correct response to missing marks but the wrong outcome when the
        marks are sitting in the snapshot it just fetched.

        The chosen source is not always the wide one. Measured this morning, the
        two chain sources differed enormously in coverage within the same
        minute: Cboe 4,704 contracts against Nasdaq's 154 just after the open,
        and the router rightly prefers Nasdaq on freshness. A position opened
        from the wide source and marked only from the narrow one becomes
        unpriceable -- which drives the ladder to L1_FROZEN and, until this
        morning's fix, froze exits on the whole book.
        
        So the chosen snapshot supplies the marks, and any contract it does not
        quote falls back to the most recent snapshot that did. Not a blend: a
        price is taken from exactly one source, and the chosen source always
        wins where it has one. What the fallback prevents is a *missing* mark,
        which is a different thing from a disagreeing one.
        """
        marks: dict[str, float] = {}
        snap = latest.get("chain")
        if snap is not None:
            marks = {q.occ_symbol: q.mid for q in snap.quotes if q.mid is not None}

        held = [p.occ_symbol for p in dashboard.portfolio.open_positions] \
            if dashboard is not None and dashboard.portfolio is not None else []
        missing = [occ for occ in held if occ not in marks]
        if not missing:
            return marks

        for older in reversed(latest.get("recent", [])):
            for q in older.quotes:
                if q.occ_symbol in missing and q.mid is not None:
                    marks[q.occ_symbol] = q.mid
            missing = [occ for occ in missing if occ not in marks]
            if not missing:
                break
        if missing:
            log.info("no mark for %s in any recent snapshot", ", ".join(missing))
        return marks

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
        # Nasdaq publishes no underlying price with the chain, so one has to be
        # supplied. It used to come only from the previous cycle's snapshot,
        # which made this source unavailable on the first cycle after every
        # start -- and the bot restarts often enough for that to matter: measured
        # this morning, Nasdaq reported "failed (no data)" after each restart
        # while the router fell back to Cboe at 0.605 quality against Nasdaq's
        # 0.861. A 42% worse data factor, on a term that multiplies straight
        # into the action threshold, for a circularity rather than a market
        # condition.
        #
        # The intraday bars break it. They are already fetched every 180
        # seconds from a permitted source for MACD and RSI, and their last close
        # is a real traded price -- five minutes old at worst. That is strictly
        # better than what it replaces, because the prior snapshot's spot came
        # from Cboe, whose *own* prices are fifteen minutes delayed.
        #
        # Still not a guess: if neither a bar nor a prior chain is available the
        # source stays unavailable, because inventing a spot would mis-solve the
        # implied volatility of every contract in the book.
        spot = None
        series = bar_cache.get("series")
        if series is not None and getattr(series, "bars", None):
            spot = series.bars[-1].close
        if not spot:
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
        # A short history, so a contract the current source does not quote can
        # still be marked. Bounded at four: enough to cross a source switch,
        # small enough that a mark can never be minutes old without anyone
        # noticing.
        recent = latest.setdefault("recent", [])
        recent.append(snap)
        del recent[:-4]

    def _count_tradeable(snap: ChainSnapshot) -> int:
        """Contracts in this snapshot the account could actually buy.

        The router chooses between sources and must not own the definition of
        "buyable" -- the budget, the premium floor and the liquidity gate live
        in config and in the risk rules, and duplicating them there would give
        the router a second, drifting copy.

        The same constraints the proposer applies, so the count answers the
        question the proposer is about to ask.
        """
        try:
            asof = market_date(snap.snapshot_ts)
            cap = min(config["capital"] * config["max_position_fraction"],
                      config["max_cost_per_contract"])
            n = 0
            for q in snap.quotes:
                if q.mid is None or q.mid * 100.0 > cap:
                    continue
                if not (0 <= (q.expiry - asof).days <= config.get("max_dte", 45)):
                    continue
                if passes_liquidity(q, config):
                    n += 1
            return n
        except Exception:
            return 0

    chain_router = ChainRouter(
        fetchers=[("cboe_delayed", _cboe),
                  ("nasdaq_chain", _nasdaq),
                  ("yahoo_chain", _yahoo)],
        publish_chosen=_publish,
        count_tradeable=_count_tradeable,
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
            # Through _publish, so the snapshot also joins the short history
            # the mark fallback reads. Assigning latest["chain"] directly here
            # bypassed that and left the history holding only cross-check
            # snapshots.
            _publish(selection.snapshot)
        return selection.snapshot

    dashboard = DashboardState(
        config=config, portfolio=None, registry=registry, snapshot=None,
        precedent=PrecedentBook(),
    )
    # The Opening Drive's once-a-day state, on disk beside the other things a
    # restart must not forget. An in-memory flag would be reset by exactly the
    # event it exists to survive: this bot has restarted 22 times, and the
    # window it guards is twelve minutes long.
    drive_log = OpeningDriveLog(
        path=Path(config["data_dir"]) / "opening_drive.json")
    dashboard.opening_drive_log = drive_log

    dashboard.regime_reader = get_regime
    dashboard.chain_router = chain_router
    # How many configurations this project has ever evaluated. The readiness
    # gate widens its interval by it, so a result selected from many attempts is
    # not read as though it were the only one tried.
    dashboard.n_trials = max(1, TrialRegistry(
        path=Path(config["data_dir"]) / "trials.json").n)

    def _on_order(order) -> None:
        # The drive's day is written first. Both writes matter, but only this
        # one prevents a second position, and the ledger write reaches the
        # network-backed mirror path behind it.
        _note_opening_drive(drive_log, order)
        record_order(conn, order, underlying=config["symbol"])

    engine = Engine(
        ladder=CapabilityLadder(registry),
        portfolio=rebuild_portfolio(conn, float(config["capital"])),
        broker=broker or SimulatedBroker(),
        config=config,
        fetch_news=get_news,
        fetch_chain=get_chain,
        propose=_make_proposer(config, dashboard, drive_log),
        on_order=_on_order,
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
                                 nasdaq.close, mirror.close])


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
