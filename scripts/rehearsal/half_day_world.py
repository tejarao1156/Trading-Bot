"""The synthetic world of the half-day rehearsal: one option chain, one lot, one stub proposer, and the real ``Engine.tick``.

Read by ``scripts/rehearse_half_day.py``. PAPER-ONLY and in-process: the only broker is the
simulator (:class:`RecordingBroker` is a thin subclass that remembers what it was asked), the engine is built with
``dry_run=False`` so that a SALE is shown, and a sale here is a row in an in-memory list, never a request. Nothing in
this file imports the Webull adapter, the venue registry, a network library or an environment reader, and it writes
only into the scratch folder it is handed (the halt latches of the engine). ``tests/test_rehearse_half_day_script.py``
proves each of those by AST.

**What is real:** ``Engine.tick`` (the ladder, reconcile, exits, the gates, propose, the 22 risk rules, the
tier gate, the order path), ``long_term_exits.decide`` and its profit floor, the exchange calendar, the
configuration composed the way ``app.build`` composes it from a COPY of the settings cache.

**What is replayed rather than live:** the option chain (one held contract and one candidate, priced to be
tradeable), the proposer (a stub that returns one candidate tagged with a strategy, so the engine's own gates are what
decide), and the clock (an argument of ``tick``; nothing sleeps and nothing reads ``datetime.now``).

**Every expected value is derived from the calendar's close, never typed**: ``C`` is ``session_for(day).close``, and
each boundary is ``C`` minus a stated number of minutes (the flatten window, the cycle, the long-term buffer). A reader that
keeps a 16:00 close answers with a 16:00-based time and is caught. The golden table of 27 Nov 2026 is typed in the
TEST, not here, so that a change of the rule is a visible edit of two files.

The four things. Writer: this module builds a world per (stage, clock); nothing is kept between runs. Reader: the
script prints it and compares it with the expectation. Across a restart: nothing is held. Venue: none.
"""
from __future__ import annotations

import contextlib
import dataclasses
import datetime as dt
import pathlib
import sys
from collections.abc import Callable
from typing import Any

SCRIPTS_DIR = pathlib.Path(__file__).resolve().parents[1]
ROOT = SCRIPTS_DIR.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(SCRIPTS_DIR))

from rehearsal.rehearse_config import live_config  # noqa: E402
from tbot.broker.base import Fill  # noqa: E402
from tbot.broker.simulator import SimulatedBroker  # noqa: E402
from tbot.config import DEFAULTS  # noqa: E402
from tbot.data.chain import ChainSnapshot, OptionQuote  # noqa: E402
from tbot.engine import Engine  # noqa: E402
from tbot.market_calendar import ET, Session, session_for  # noqa: E402
from tbot.ops.health import CapabilityLadder, SourceRegistry  # noqa: E402
from tbot.paper_trading.risk import long_term_exits as lte  # noqa: E402
from tbot.paper_trading.storage.long_term_log import LongTermLog  # noqa: E402
from tbot.risk.drawdown import DrawdownHalt  # noqa: E402
from tbot.risk.exits import ExitRules  # noqa: E402
from tbot.risk.losing_streak import ConsecutiveLossHalt  # noqa: E402
from tbot.risk.order import Leg, OrderIntent, Side  # noqa: E402
from tbot.risk.portfolio import Portfolio  # noqa: E402

FLOAT_IN_FORCE = 2000.0
"""Dollars. The float in force on 24 Nov 2026 (the capital ledger holds one event, dated 4 Nov 2026, that brings the book to
$2,000; the ``capital`` setting still reads 1,000). ``--float`` changes it."""

EXPIRY_DAYS_OUT = 21
"""The held contract and every candidate expire this many calendar days after the day under rehearsal (18 Dec 2026 on 27 Nov):
inside the long-term picker's 14 to 90 day window, and never already expired on the other half day, 24 Dec."""
LOT_STRIKE = 400.0
"""The held contract's strike."""
NEW_STRIKE = 405.0
"""The strike of the contract a candidate proposes when the held lot's own contract must not be it: a DIFFERENT contract, on
purpose, because the sold contract has its own re-buy cool-off (15 trading minutes), which would refuse first and hide the gate
under test."""


def expiry_for(day: dt.date) -> dt.date:
    return day + dt.timedelta(days=EXPIRY_DAYS_OUT)


def occ_for(expiry: dt.date, strike: float) -> str:
    """The OCC symbol of a TSLA call."""
    return f"TSLA{expiry:%y%m%d}C{round(strike * 1000):08d}"


PAID = 10.00
"""Dollars a share. One contract, $1,000 for the lot."""
OPENED_AT = (10, 0)
"""Eastern. The lot is bought at 10:00 on the day under rehearsal."""
PRIME_AT = (11, 0)
"""Eastern. The tick that arms the profit floor (a fresh printed bid of +10%) comes at this time on the same day."""
UPSIDE_BID = 11.00
"""Dollars a share: +10% of PAID, the floor's arm level, below the +15% target."""
STOP_BID = 8.00
"""Dollars a share: -20% of PAID, through the stop in force (any stop from 10% to 20% sells it: 15% on 24 and 25 Nov, 10% from 27 Nov)."""

QUOTE_AGE_S = 60.0
UNDERLYING_AGE_S = 5.0

CODES_CLOSED = "CLOSED"
ABSENT = "ABSENT"
"""The code of a stage this build does not have (the stop-count gate and the close sale off an old print are branches of 24 Nov)."""


# ----------------------------------------------------------------------------- the world
@dataclasses.dataclass(frozen=True)
class World:
    """Everything a stage needs and nothing it may change: the day, its session, the configuration, the scratch folder."""

    day: dt.date
    session: Session | None
    cfg: dict
    scratch: pathlib.Path
    float_cash: float = FLOAT_IN_FORCE
    settings_accepted: int = 0
    """How many rows of the settings cache copy the loader accepted (the bot's own loader and the bot's own refusals)."""
    settings_complaints: tuple[str, ...] = ()
    """The rows it REFUSED, each with its reason. The loader returns them beside the configuration; the first build dropped them."""

    @property
    def close(self) -> dt.datetime | None:
        return None if self.session is None else self.session.close.astimezone(ET)

    @property
    def open(self) -> dt.datetime | None:
        return None if self.session is None else self.session.open.astimezone(ET)


def make_world(day: dt.date, cache: pathlib.Path, scratch: pathlib.Path, *, float_cash: float = FLOAT_IN_FORCE,
               overrides: dict | None = None) -> World:
    """The world for ``day``: its calendar session and the live configuration composed from a COPY of ``cache``.

    ``data_dir`` is pointed into ``scratch`` so that anything that derives a path from it lands there. Overrides are
    for a named what-if (the stop-count gate ships OFF); a key that is not a configuration key is refused, so a typo
    cannot run the baseline and look like a result."""
    scratch = pathlib.Path(scratch)
    scratch.mkdir(parents=True, exist_ok=True)
    cfg, _base, overlay, complaints = live_config(cache)
    bad = [k for k in (overrides or {}) if k not in DEFAULTS]
    if bad:
        raise ValueError(f"not a configuration key: {', '.join(sorted(bad))}")
    cfg = {**cfg, "data_dir": str(scratch), **(overrides or {})}
    return World(day=day, session=session_for(day), cfg=cfg, scratch=scratch, float_cash=float(float_cash),
                 settings_accepted=len(overlay), settings_complaints=tuple(str(c) for c in complaints))


def at(day: dt.date, hour: int, minute: int, second: int = 0) -> dt.datetime:
    """An aware Eastern clock on ``day``."""
    return dt.datetime(day.year, day.month, day.day, hour, minute, second, tzinfo=ET)


# ----------------------------------------------------------------------------- the book
def make_quote(expiry: dt.date, strike: float, bid: float, ask: float, *, delta: float = 0.35) -> OptionQuote:
    """One liquid call, priced the way the project's own fixtures price a tradeable contract."""
    return OptionQuote(
        occ_symbol=occ_for(expiry, strike), root="TSLA", expiry=expiry, right="C", strike=strike, bid=bid, ask=ask, bid_size=50, ask_size=50,
        last=round((bid + ask) / 2.0, 4), volume=1000, open_interest=500, iv=0.45, delta=delta, gamma=0.01, theta=-0.6, vega=0.3)


def lot_quote(expiry: dt.date, bid: float) -> OptionQuote:
    return make_quote(expiry, LOT_STRIKE, bid, round(bid + 0.10, 2))


def candidate_quote(expiry: dt.date, strike: float = LOT_STRIKE) -> OptionQuote:
    """About $141 a contract, a $0.02 spread: the R6 cost gate passes it and so does every other rule at 12:28."""
    return make_quote(expiry, strike, 1.39, 1.41)


def snapshot_of(*quotes: OptionQuote, now: dt.datetime) -> ChainSnapshot:
    return ChainSnapshot(source="cboe", snapshot_ts=now, ingest_ts=now, spot=372.80, quotes=list(quotes))


def ladder_at(now: dt.datetime) -> CapabilityLadder:
    """A ladder whose two sources were healthy at ``now`` and that has been evaluated twice, so it has climbed past the
    hysteresis (the ladder refuses to trade on the first cycle after a start, by design)."""
    reg = SourceRegistry()
    reg.register("chain", critical=True, expected_gap_s=120)
    reg.register("news", expected_gap_s=1080)
    for name in reg.sources:
        reg.get(name).record_success(now.astimezone(dt.UTC), content_ts=now.astimezone(dt.UTC))
    lad = CapabilityLadder(reg)
    lad.evaluate(now, market_open=True)
    lad.evaluate(now, market_open=True)
    return lad


def keep_sources_fresh(ladder: CapabilityLadder, now: dt.datetime) -> None:
    """Stamp every source of the ladder healthy at ``now``, as a live cycle's fetch does. Without it a scene that ticks twice
    in one run would read its sources as 20 minutes silent at the second tick and the ladder would say L2: a fault of the
    harness, not a decision of the engine."""
    stamp = now.astimezone(dt.UTC)
    for name in ladder.registry.sources:
        ladder.registry.get(name).record_success(stamp, content_ts=stamp)


def fresh_folder(path: pathlib.Path) -> pathlib.Path:
    """``path`` made, with the plain files of an earlier run removed (never a sub-folder, never a link's target): a halt latch left
    by a previous run in the same ``--out`` would otherwise halt this one before it decided anything."""
    path.mkdir(parents=True, exist_ok=True)
    for f in path.iterdir():
        if f.is_file() or f.is_symlink():
            f.unlink()
    return path


def exit_rules_from(cfg: dict) -> ExitRules:
    """The exit rules ``app.build`` hands the engine, off the same post-overlay configuration."""
    return ExitRules(
        expiry_close_before_end_min=float(cfg["expiry_close_before_end_min"]), cycle_seconds=float(cfg["cycle_seconds"]),
        trailing_enabled=bool(cfg["exit_trailing_enabled"]), quick_profit_enabled=bool(cfg["quick_profit_enabled"]),
        quick_profit_dollars=float(cfg["quick_profit_dollars"]), quick_profit_fraction=float(cfg["quick_profit_fraction"]),
        max_hold_hours=float(cfg["max_hold_hours"]), stop_fraction=float(cfg["stop_fraction"]),
        loser_cut_enabled=bool(cfg["loser_cut_enabled"]), loser_cut_minutes=float(cfg["loser_cut_minutes"]),
        loser_cut_reach_dollars=float(cfg["loser_cut_reach_dollars"]), giveback_enabled=bool(cfg["giveback_enabled"]),
        giveback_gate_dollars=float(cfg["giveback_gate_dollars"]), giveback_fraction=float(cfg["giveback_fraction"]),
        trend_mode=str(cfg["exit_trend_mode"]),
        macd_rsi_exit_enabled=(cfg.get("macd_rsi_enabled") is True and cfg.get("macd_rsi_indicator_exit_enabled") is True),
        first_concession_ticks=int(cfg["exit_first_concession_ticks"]), retry_max_in_cycle=int(cfg["exit_retry_max_in_cycle"]))


# ----------------------------------------------------------------------------- the engine
class RecordingBroker(SimulatedBroker):
    """The in-process simulator, remembering every order it was handed. It is the only broker anywhere in this tool.

    ``handed`` counts every order any scene's broker was handed in this process, so the run can say HOW MANY orders it sent (all of
    them to this list, none to a venue) and each stage cell can say how many its scene sent."""

    handed: int = 0

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.submitted: list[OrderIntent] = []

    def submit(self, intent: OrderIntent, key: str):
        self.submitted.append(intent)
        RecordingBroker.handed += 1
        return super().submit(intent, key)


@dataclasses.dataclass
class Scene:
    """One engine and the objects a stage reads back."""

    engine: Engine
    portfolio: Portfolio
    broker: RecordingBroker
    lt_log: LongTermLog
    state: dict
    expiry: dt.date
    lot_occ: str

    def candidate(self, strike: float = LOT_STRIKE) -> OptionQuote:
        """A tradeable candidate quote in this scene's expiry."""
        return candidate_quote(self.expiry, strike)


def build_engine(world: World, now: dt.datetime, *, lot: bool, strategy: str | None, candidate_strike: float | None = None,
                 lot_bid: float = PAID, scratch_name: str = "engine") -> Scene:
    """The real engine over one synthetic chain.

    ``lot``: a ``long_term`` call bought at 10:00 for $10.00 and held. ``strategy``: the tag the stub proposer puts on
    the candidate at ``candidate_strike`` (``None``: it proposes nothing). The chain holds the lot's contract at ``lot_bid`` and, when there is one,
    the candidate. The state dict is what a stage changes between ticks of one engine (the chain and the bid)."""
    day = now.astimezone(ET).date()
    expiry = expiry_for(day)
    lot_occ = occ_for(expiry, LOT_STRIKE)
    pf = Portfolio(starting_cash=world.float_cash)
    lt_log = LongTermLog(path=None)
    opened = at(day, *OPENED_AT)
    if lot:
        pf.apply_fill(Fill(occ_symbol=lot_occ, quantity=1, price=PAID, fees=0.0, filled_at=opened, spread_at_fill=0.04),
                      fill_key=f"buy-{lot_occ}-{opened.isoformat()}")
        lt_log.note_entry(day, occ=lot_occ, filled_at=opened, side="call", qty=1)
    state: dict[str, Any] = {"now": now, "lot_bid": lot_bid,
                             "candidate": None if candidate_strike is None else candidate_quote(expiry, candidate_strike)}

    def chain(_now: dt.datetime) -> ChainSnapshot:
        quotes = [lot_quote(expiry, state["lot_bid"])] if lot else []
        if state["candidate"] is not None:
            quotes.append(state["candidate"])
        return snapshot_of(*quotes, now=state["now"])

    def propose(_snap: Any, _clusters: Any, _result: Any) -> list[OrderIntent]:
        cand = state["candidate"]
        if strategy is None or cand is None:
            return []
        return [OrderIntent(legs=[Leg(quote=cand, side=Side.BUY)], quantity=1, limit_price=round(cand.ask + 0.01, 2),
                            submitted_at=state["now"], profit_target=cand.round_trip_friction() * 10.0,
                            quote_age_s=QUOTE_AGE_S, underlying_age_s=UNDERLYING_AGE_S, meta={"strategy": strategy})]

    def marks() -> dict[str, float]:
        out = {}
        if lot:
            out[lot_occ] = round(state["lot_bid"] + 0.05, 2)
        if state["candidate"] is not None:
            out[state["candidate"].occ_symbol] = state["candidate"].mid
        return out

    scratch = fresh_folder(world.scratch / scratch_name)
    broker = RecordingBroker(clock=now)
    engine = Engine(
        ladder=ladder_at(now), portfolio=pf, broker=broker, config=world.cfg, fetch_news=lambda _now: [],
        fetch_chain=chain, propose=propose, marks=marks, exit_rules=exit_rules_from(world.cfg), dry_run=False,
        long_term_lot=lambda pos: lt_log.lot_side(pos) is not None,
        drawdown_halt=DrawdownHalt(scratch / "drawdown_halt.json"),
        consecutive_loss_halt=ConsecutiveLossHalt(scratch / "streak_halt.json"),
        deadline_s=900.0, ingest_deadline_s=900.0, exit_arms_enabled=False)
    return Scene(engine=engine, portfolio=pf, broker=broker, lt_log=lt_log, state=state, expiry=expiry, lot_occ=lot_occ)


def tick(scene: Scene, now: dt.datetime, *, lot_bid: float | None = None, candidate_strike: float | None = None):
    """One real ``Engine.tick`` at ``now``. ``lot_bid`` and ``candidate_strike`` change the chain first; the broker's clock moves."""
    scene.state["now"] = now
    if lot_bid is not None:
        scene.state["lot_bid"] = lot_bid
    if candidate_strike is not None:
        scene.state["candidate"] = scene.candidate(candidate_strike)
    scene.broker.clock = now
    keep_sources_fresh(scene.engine.ladder, now)
    return scene.engine.tick(now)


def exit_look(scene: Scene) -> tuple[str | None, str]:
    """``(reason, detail)`` the engine recorded for the held lot on its last tick, or ``(None, "")``."""
    got = scene.engine.last_exit_look.get(scene.lot_occ)
    if not got:
        return None, ""
    return str(got[0]), str(got[1])


# ----------------------------------------------------------------------------- what a stage says
@dataclasses.dataclass(frozen=True)
class Cell:
    """One stage at one clock: a short stable ``code`` (what the golden table pins) and a sentence for a person."""

    code: str
    text: str = ""

    def show(self) -> str:
        return self.code if not self.text else f"{self.code} ({self.text})"


WINDOW_NOTE = "inside the session-end flatten window; no new positions"
BUFFER_NOTE = "the flatten window opens too soon"
PAUSE_NOTE = "paused, a lot was sold by the profit floor"
STOP_PAUSE_NOTE = "paused, a lot was stopped out"
STOP_DAY_NOTE = "halted for the day"

ENTER, ALLOWED, WINDOW, BUFFER, PAUSE = "ENTER", "ALLOWED", "WINDOW", "BUFFER", "PAUSE"
STOP_PAUSE, STOP_DAY = "STOP_PAUSE", "STOP_DAY"
RAN, NOT_RUN, COVERED, NOT_COVERED = "RAN", "NOT_RUN", "COVERED", "NOT_COVERED"
HOLD, SESSION_END, STOP, FLOOR, STALE_SALE = "HOLD", "SESSION_END", "STOP", "PROFIT_FLOOR", "SESSION_END_STALE"

_REASON_CODES = {
    "hold": HOLD, "long_term_session_end": SESSION_END, "long_term_stop": STOP, "long_term_profit_floor": FLOOR,
    "long_term_session_end_stale": STALE_SALE, "long_term_target": "TARGET", "session_end": "SHARED_SESSION_END"}


def entry_cell(result: Any, scene: Scene) -> Cell:
    """What the engine did with the stub candidate."""
    if not result.market_open:
        return Cell(CODES_CLOSED, f"market closed, level {result.level.value}, {len(scene.broker.submitted)} order(s)")
    errors = [str(e) for e in result.errors]
    for note, code in ((WINDOW_NOTE, WINDOW), (BUFFER_NOTE, BUFFER), (PAUSE_NOTE, PAUSE), (STOP_PAUSE_NOTE, STOP_PAUSE),
                       (STOP_DAY_NOTE, STOP_DAY)):
        hit = next((e for e in errors if note in e), None)
        if hit:
            return Cell(code, hit[:110])
    if scene.broker.submitted:
        return Cell(ENTER, f"{len(scene.broker.submitted)} order(s) sent")
    if result.priced_candidates:
        allowed = all(d.allowed for _i, d in result.priced_candidates)
        if allowed:
            return Cell(ALLOWED, "every rule allowed it; the tier gate holds the order (a shadow strategy sends none)")
        failed = [f"{v.rule}: {v.detail}" for _i, d in result.priced_candidates for v in d.failures]
        return Cell("REFUSED", "; ".join(failed)[:110])
    return Cell("NO_CANDIDATE", (errors[:1] or [""])[0][:110])


def exit_cell(result: Any, scene: Scene) -> Cell:
    """What the engine did with the held lot."""
    if not result.market_open:
        still = bool(scene.portfolio.open_positions)
        return Cell(CODES_CLOSED, f"market closed, no decision; the lot is {'still open' if still else 'gone'}")
    reason, detail = exit_look(scene)
    code = _REASON_CODES.get(reason or "", (reason or "NO_LOOK").upper())
    sold = not scene.portfolio.open_positions
    return Cell(code, f"{'sold' if sold else 'held'}: {detail[:90]}")


# ----------------------------------------------------------------------------- the stages (run mode)
def stage_shared_entry(world: World, now: dt.datetime) -> Cell:
    """S2: another proposer's candidate meets the engine's whole-tick gate (``too_late_to_open``)."""
    scene = build_engine(world, now, lot=False, strategy="macd_rsi", candidate_strike=LOT_STRIKE, scratch_name="s2")
    return entry_cell(tick(scene, now), scene)


def stage_long_term_entry(world: World, now: dt.datetime) -> Cell:
    """S3: a ``long_term`` candidate, the engine's own gates."""
    scene = build_engine(world, now, lot=False, strategy="long_term", candidate_strike=LOT_STRIKE, scratch_name="s3")
    return entry_cell(tick(scene, now), scene)


def stage_long_term_exit(world: World, now: dt.datetime) -> Cell:
    """S4: a ``long_term`` lot bought at 10:00 for $10.00, a fresh printed bid of $10.00 (no target, no stop)."""
    scene = build_engine(world, now, lot=True, strategy=None, lot_bid=PAID, scratch_name="s4")
    return exit_cell(tick(scene, now), scene)


def stage_stop_label(world: World, now: dt.datetime) -> Cell:
    """S5: the same lot with a fresh printed bid of $8.00, -20%, through the stop in force (any stop from 10% to 20% sells it: 15% on 24 and 25 Nov, 10% from 27 Nov)."""
    scene = build_engine(world, now, lot=True, strategy=None, lot_bid=STOP_BID, scratch_name="s5")
    return exit_cell(tick(scene, now), scene)


def stage_floor_label(world: World, now: dt.datetime) -> Cell:
    """S6: the profit floor. A tick at 11:00 sees a fresh printed bid of +10% (the floor arms); the tick under test sees a
    bid at the price paid, which is at or under the floor level whatever the level is (``long_term_profit_floor_level``: 0.0
    as built in, 0.05 with the settings row of 25 Nov 2026). Before the flatten window the floor sells it; from the window on
    the same-day sale (rung 6) comes first and keeps the label ``long_term_session_end``."""
    day = now.astimezone(ET).date()
    scene = build_engine(world, now, lot=True, strategy=None, lot_bid=UPSIDE_BID, scratch_name="s6")
    tick(scene, at(day, *PRIME_AT))
    primed = bool(scene.portfolio.open_positions)
    result = tick(scene, now, lot_bid=PAID)
    cell = exit_cell(result, scene)
    if not primed:
        return Cell("PRIME_FAILED", "the priming tick sold the lot; the floor was never armed")
    return cell


def stage_floor_pause(world: World, now: dt.datetime) -> Cell:
    """S7: a floor sale at 12:20, then a ``long_term`` candidate (a DIFFERENT contract) at ``now``. From 12:21 to 12:35
    the floor's pause refuses it, then the 12:29 buffer and the 12:39 window say their own words."""
    day = now.astimezone(ET).date()
    sale = at(day, 12, 20)
    if now <= sale:
        return Cell("N/A", "before the sale of the scenario (12:20)")
    scene = build_engine(world, sale, lot=True, strategy="long_term", lot_bid=UPSIDE_BID, scratch_name="s7")
    tick(scene, at(day, *PRIME_AT))
    tick(scene, sale, lot_bid=PAID)
    if scene.portfolio.open_positions:
        return Cell("SETUP_FAILED", "the floor did not sell the lot at 12:20")
    scene.broker.submitted.clear()
    result = tick(scene, now, candidate_strike=NEW_STRIKE)
    cell = entry_cell(result, scene)
    left = scene.engine._profit_floor_pause_left(now)
    if left is not None and cell.code not in (PAUSE, CODES_CLOSED):
        return Cell(cell.code, f"{cell.text}; pause still has {left[1] - left[0]:.0f} trading minute(s)")
    return cell


_LEDGERS: dict[str, Any] = {}


def nightly_ledger(world: World) -> Any:
    """One empty, migrated ledger under the scratch folder for the whole run (the nightly passes read it and write only their own
    proposal tables into it). Closed by :func:`close_ledgers`."""
    from tbot.storage.db import connect, migrate

    base = world.scratch / "s15"
    base.mkdir(parents=True, exist_ok=True)
    key = str(base)
    if key not in _LEDGERS:
        conn = connect(base / "ledger.sqlite3")
        migrate(conn, parquet_dir=base / "parquet")
        _LEDGERS[key] = conn
    return _LEDGERS[key]


def close_ledgers() -> None:
    for conn in list(_LEDGERS.values()):
        with contextlib.suppress(Exception):
            conn.close()
    _LEDGERS.clear()


def _nightly_config(world: World, now: dt.datetime) -> dict:
    """The configuration with a fresh data folder for THIS clock, so each clock is the day's first pass (the passes stamp the day)."""
    data = fresh_folder(world.scratch / "s15" / f"data-{now:%H%M%S}")
    return {**world.cfg, "data_dir": str(data)}


def _ran(code_if_ran: str, code_if_not: str, outcome: Any) -> Cell:
    return Cell(code_if_ran, "the pass ran") if outcome is not None else Cell(code_if_not, "nothing is due")


def stage_nightly_tuner(world: World, now: dt.datetime) -> Cell:
    """S15t: the parameter tuner's once-a-day pass, called as ``Application._run_parameter_tuner_nightly`` calls it."""
    from tbot.learning.parameter_tuner import maybe_run_nightly

    return _ran(RAN, NOT_RUN, maybe_run_nightly(nightly_ledger(world), _nightly_config(world, now), now=now))


def stage_nightly_auto_promotion(world: World, now: dt.datetime) -> Cell:
    """S15a: shadow auto-promotion's pass. Its settings-write closure raises if it is ever called: the rehearsal writes no row."""
    from tbot.shadow_learning.learning.shadow_auto_promotion import maybe_run_nightly

    def never_write(*_args: Any, **_kwargs: Any):
        raise AssertionError("the rehearsal's auto-promotion tried to write a settings row")

    return _ran(RAN, NOT_RUN, maybe_run_nightly(nightly_ledger(world), _nightly_config(world, now), now=now, apply_row=never_write))


def stage_nightly_earn_back(world: World, now: dt.datetime) -> Cell:
    """S15e: the drive's earn-back readiness pass."""
    from tbot.shadow_learning.learning.drive_earn_back import maybe_run_nightly

    return _ran(RAN, NOT_RUN, maybe_run_nightly(nightly_ledger(world), _nightly_config(world, now), now=now))


def stage_nightly_big_moves(world: World, now: dt.datetime) -> Cell:
    """S15b: the big moves record covers the day under rehearsal from its close. (The same pass also makes up an EARLIER closed session
    before that; the cell is about the day under rehearsal, judged by the date in the pass's own note.)"""
    from tbot.research.big_moves import maybe_run_nightly

    note = maybe_run_nightly(nightly_ledger(world), _nightly_config(world, now), now=now)
    if note and str(world.day) in note:
        return Cell(COVERED, str(note)[:100])
    return Cell(NOT_COVERED, (str(note)[:100] if note else "nothing is due"))


STOP_AT = (12, 20)
"""Eastern. The scenario's stop: a lot is stopped out at this time, then a candidate in ANOTHER contract is proposed at the clock."""


def _stop_gate(world: World, now: dt.datetime, *, scratch_name: str, overrides: dict) -> Cell:
    """The stop-count gate (``ll/p25-stop-pause``), when this build has it: a lot is stopped at 12:20 (a fresh printed bid of -20%
    through the stop in force), then a ``long_term`` candidate in a DIFFERENT contract is proposed at ``now`` (the stopped contract has its
    own re-buy hold, which would refuse first). Both keys ship OFF, so the scenario SETS them; the row says it is a what-if."""
    if "long_term_pause_after_stop_min" not in DEFAULTS or "long_term_max_stops_per_day" not in DEFAULTS:
        return Cell(ABSENT, "this build has no stop-count gate")
    day = now.astimezone(ET).date()
    stop_at = at(day, *STOP_AT)
    if now <= stop_at:
        return Cell("N/A", "before the stop of the scenario (12:20)")
    what_if = World(day=world.day, session=world.session, scratch=world.scratch, float_cash=world.float_cash,
                    cfg={**world.cfg, **overrides})
    scene = build_engine(what_if, stop_at, lot=True, strategy="long_term", lot_bid=PAID, scratch_name=scratch_name)
    tick(scene, stop_at, lot_bid=STOP_BID)
    if scene.portfolio.open_positions:
        return Cell("SETUP_FAILED", "the stop did not sell the lot at 12:20")
    scene.broker.submitted.clear()
    result = tick(scene, now, candidate_strike=NEW_STRIKE)
    return entry_cell(result, scene)


def stage_stop_gate(world: World, now: dt.datetime) -> Cell:
    """S8: the pause. What-if: ``long_term_max_stops_per_day`` 3 and ``long_term_pause_after_stop_min`` 15 (both ship 0)."""
    return _stop_gate(world, now, scratch_name="s8", overrides={"long_term_max_stops_per_day": 3, "long_term_pause_after_stop_min": 15.0})


def stage_stop_day(world: World, now: dt.datetime) -> Cell:
    """S8d: the day's halt. What-if: ``long_term_max_stops_per_day`` 1 and no pause."""
    return _stop_gate(world, now, scratch_name="s8d", overrides={"long_term_max_stops_per_day": 1, "long_term_pause_after_stop_min": 0.0})


def stage_close_sale(world: World, now: dt.datetime) -> Cell:
    """S9: the close sale off an old print (``ll/p25-close-sale``), when this build has it. The lot is due for the same-day
    sale; the chain's quote of it is 5 minutes old (a print of TODAY, not a fresh one). Before the last
    ``STALE_SALE_LEAD_MIN`` minutes it holds; from them it offers the lot off that print."""
    if not hasattr(lte, "STALE_SALE_LEAD_MIN") or "long_term_session_end_stale_ok" not in DEFAULTS:
        return Cell(ABSENT, "this build has no close sale off an old print")
    day = now.astimezone(ET).date()
    scene = build_engine(world, now, lot=True, strategy=None, lot_bid=PAID, scratch_name="s9")
    old = lot_quote(scene.expiry, PAID)
    # "a print from 12:45": 5 minutes old at 12:50. At a clock before 12:46 the print is 5 minutes old instead, never in the future.
    stamped = dataclasses.replace(old, quoted_at=min(at(day, 12, 45), now - dt.timedelta(minutes=5)))
    scene.state["lot_bid"] = PAID
    scene.engine.fetch_chain = lambda _now: ChainSnapshot(
        source="cboe", snapshot_ts=now, ingest_ts=now, spot=372.80, quotes=[stamped])
    return exit_cell(scene.engine.tick(now), scene)


def stage_thursday(world: World, now: dt.datetime) -> Cell:
    """S17: a closed day. A lot left over from the day before, a ``long_term`` candidate: no decision, no order."""
    scene = build_engine(world, now, lot=True, strategy="long_term", candidate_strike=NEW_STRIKE, scratch_name="s17")
    result = tick(scene, now)
    still = bool(scene.portfolio.open_positions)
    if result.market_open or scene.broker.submitted or exit_look(scene)[0] is not None or not still:
        return Cell("ACTED", f"market_open={result.market_open} orders={len(scene.broker.submitted)} look={exit_look(scene)[0]} lot_open={still}")
    return Cell(CODES_CLOSED, f"level {result.level.value}, 0 orders, no exit decision, the lot stays open")


@dataclasses.dataclass(frozen=True)
class Stage:
    id: str
    name: str
    run: Callable[[World, dt.datetime], Cell]
    expect: Callable[[World, dt.datetime], str]


# ----------------------------------------------------------------------------- expected values, from the calendar
def _minutes(m: float) -> dt.timedelta:
    return dt.timedelta(seconds=round(m * 60.0))


@dataclasses.dataclass(frozen=True)
class Edges:
    """The boundaries of a session day, each ``C`` minus a stated number of minutes. ``C`` is the calendar's close."""

    open: dt.datetime
    close: dt.datetime
    window_from: dt.datetime        # no new position of any proposer: C - (flatten window + one cycle)
    buffer_from: dt.datetime        # no new long_term entry: window_from - the long-term buffer
    sale_from: dt.datetime          # the same-day sale of a long_term lot: C - the flatten window
    stale_from: dt.datetime | None  # the close sale off an old print: C - its lead (None when this build has none)
    floor_pause_until: dt.datetime  # the floor's pause after the scenario's 12:20 sale (trading minutes)


def edges_of(world: World) -> Edges:
    """The expected boundaries of ``world.day``, computed from its session's close and the standing minute counts."""
    if world.session is None:
        raise ValueError(f"{world.day} has no session")
    flatten = float(ExitRules().close_before_end_min)
    cycle_min = float(world.cfg["cycle_seconds"]) / 60.0
    buf = float(lte.LONG_TERM_LAST_ENTRY_BUFFER_MIN)
    close = world.session.close.astimezone(ET)
    window_from = close - _minutes(flatten + cycle_min)
    stale = None
    if hasattr(lte, "STALE_SALE_LEAD_MIN"):
        stale = close - _minutes(float(lte.STALE_SALE_LEAD_MIN))
    pause_min = float(world.cfg.get("long_term_profit_floor_pause_min", 0.0))
    return Edges(open=world.session.open.astimezone(ET), close=close, window_from=window_from,
                 buffer_from=window_from - _minutes(buf), sale_from=close - _minutes(flatten), stale_from=stale,
                 floor_pause_until=at(world.day, 12, 20) + _minutes(pause_min))


def _in_session(e: Edges, now: dt.datetime) -> bool:
    return e.open <= now < e.close


def expect_shared_entry(w: World, now: dt.datetime) -> str:
    e = edges_of(w)
    if not _in_session(e, now):
        return CODES_CLOSED
    return WINDOW if now >= e.window_from else ALLOWED


def expect_long_term_entry(w: World, now: dt.datetime) -> str:
    e = edges_of(w)
    if not _in_session(e, now):
        return CODES_CLOSED
    if now >= e.window_from:
        return WINDOW
    return BUFFER if now >= e.buffer_from else ENTER


def expect_long_term_exit(w: World, now: dt.datetime) -> str:
    e = edges_of(w)
    if not _in_session(e, now):
        return CODES_CLOSED
    return SESSION_END if now >= e.sale_from else HOLD


def expect_stop_label(w: World, now: dt.datetime) -> str:
    e = edges_of(w)
    return STOP if _in_session(e, now) else CODES_CLOSED


def expect_floor_label(w: World, now: dt.datetime) -> str:
    e = edges_of(w)
    if not _in_session(e, now):
        return CODES_CLOSED
    return SESSION_END if now >= e.sale_from else FLOOR


def expect_floor_pause(w: World, now: dt.datetime) -> str:
    e = edges_of(w)
    if now <= at(w.day, 12, 20):
        return "N/A"
    if not _in_session(e, now):
        return CODES_CLOSED
    # The entry loop checks the whole-tick window, then the long-term buffer, THEN the floor's pause: from 12:29 the buffer note is the
    # one that shows although the pause (to 12:35) still holds; S7p reads the pause itself.
    if now >= e.window_from:
        return WINDOW
    if now >= e.buffer_from:
        return BUFFER
    return PAUSE if now < e.floor_pause_until else ENTER


def expect_floor_pause_reading(w: World, now: dt.datetime) -> str:
    e = edges_of(w)
    sale = at(w.day, 12, 20)
    if now <= sale:
        return "N/A"
    if not _in_session(e, now):
        return "EXPIRED"
    return "ACTIVE" if now < e.floor_pause_until else "EXPIRED"


def _expect_stop_gate(w: World, now: dt.datetime, *, held: str, until: dt.datetime | None) -> str:
    if "long_term_pause_after_stop_min" not in DEFAULTS or "long_term_max_stops_per_day" not in DEFAULTS:
        return ABSENT
    e = edges_of(w)
    stop_at = at(w.day, *STOP_AT)
    if now <= stop_at:
        return "N/A"
    if not _in_session(e, now):
        return CODES_CLOSED
    # The entry loop checks the whole-tick window, then the long-term buffer, and only then the pauses and the stop gate.
    if now >= e.window_from:
        return WINDOW
    if now >= e.buffer_from:
        return BUFFER
    return held if (until is None or now < until) else ENTER


def expect_stop_gate(w: World, now: dt.datetime) -> str:
    return _expect_stop_gate(w, now, held=STOP_PAUSE, until=at(w.day, *STOP_AT) + _minutes(15.0))


def expect_stop_day(w: World, now: dt.datetime) -> str:
    return _expect_stop_gate(w, now, held=STOP_DAY, until=None)


def expect_close_sale(w: World, now: dt.datetime) -> str:
    e = edges_of(w)
    if e.stale_from is None or "long_term_session_end_stale_ok" not in DEFAULTS:
        return ABSENT
    if not _in_session(e, now):
        return CODES_CLOSED
    if now >= e.stale_from:
        return STALE_SALE
    return HOLD


def expect_nightly(w: World, now: dt.datetime) -> str:
    """The once-a-day passes run from the first cycle at or after the calendar's close."""
    return RAN if now >= edges_of(w).close else NOT_RUN


def expect_big_moves(w: World, now: dt.datetime) -> str:
    return COVERED if now >= edges_of(w).close else NOT_COVERED


def expect_closed_day(_w: World, _now: dt.datetime) -> str:
    return CODES_CLOSED


def stage_floor_pause_reading(world: World, now: dt.datetime) -> Cell:
    """S7p: the engine's own reading of the pause (``_profit_floor_pause_left``) after the same sale at 12:20. It is counted in
    TRADING minutes, so it holds until 12:35 and says nothing after; the entry loop checks the 12:29 buffer BEFORE the pause, so from
    12:29 the decision stage (S7) shows the buffer while this one still shows the pause."""
    day = now.astimezone(ET).date()
    sale = at(day, 12, 20)
    if now <= sale:
        return Cell("N/A", "before the sale of the scenario (12:20)")
    scene = build_engine(world, sale, lot=True, strategy="long_term", lot_bid=UPSIDE_BID, scratch_name="s7p")
    tick(scene, at(day, *PRIME_AT))
    tick(scene, sale, lot_bid=PAID)
    if scene.portfolio.open_positions:
        return Cell("SETUP_FAILED", "the floor did not sell the lot at 12:20")
    left = scene.engine._profit_floor_pause_left(now)
    if left is None:
        return Cell("EXPIRED", "no pause")
    return Cell("ACTIVE", f"{left[0]:.0f} of {left[1]:.0f} trading minutes passed")


STAGES: tuple[Stage, ...] = (
    Stage("S2", "shared entry gate (macd_rsi candidate)", stage_shared_entry, expect_shared_entry),
    Stage("S3", "long_term entry", stage_long_term_entry, expect_long_term_entry),
    Stage("S4", "long_term exit, flat price", stage_long_term_exit, expect_long_term_exit),
    Stage("S5", "long_term stop label (-20%)", stage_stop_label, expect_stop_label),
    Stage("S6", "profit floor label (armed +10%, bid at the price paid: at or under the floor level)", stage_floor_label, expect_floor_label),
    Stage("S7", "profit floor pause (sale at 12:20, new contract)", stage_floor_pause, expect_floor_pause),
    Stage("S7p", "profit floor pause reading (trading minutes)", stage_floor_pause_reading, expect_floor_pause_reading),
    Stage("S8", "stop-count gate: pause (stop at 12:20, new contract)", stage_stop_gate, expect_stop_gate),
    Stage("S8d", "stop-count gate: day halt (stop at 12:20, limit 1)", stage_stop_day, expect_stop_day),
    Stage("S9", "close sale off an old print (print from 12:45)", stage_close_sale, expect_close_sale),
    Stage("S15t", "once a day: parameter tuner pass", stage_nightly_tuner, expect_nightly),
    Stage("S15a", "once a day: shadow auto-promotion pass", stage_nightly_auto_promotion, expect_nightly),
    Stage("S15e", "once a day: drive earn-back pass", stage_nightly_earn_back, expect_nightly),
    Stage("S15b", "once a day: big moves record covers the day", stage_nightly_big_moves, expect_big_moves),
)
