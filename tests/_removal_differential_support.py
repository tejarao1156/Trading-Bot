"""The helper of the removal's differential test (``docs/PLAN-2026-12-05-REMOVE-UNWANTED.md``, "The differential test"; built in G0).

It builds the REAL proposer (``tbot.app._make_proposer``) and a REAL ``Engine`` in the test process, drives them through ``Engine.tick`` on a
fake clock, writes the records the application writes after a cycle, and returns what ``long_term`` did as plain, comparable values.

Wiring is COPIED here and never imported from another test or script (the rule of the plan: the removal edits those files). The copies come
from ``tests/test_long_term_reach_range_wiring.py`` (the proposer, a tape, a ``webull_chain`` snapshot), ``scripts/rehearsal/half_day_world.py``
(the engine with a ``long_term`` lot hook), ``tests/_entry_read_support.py`` (the fake entry reader, the scripted venue, the fake clocks) and
``scripts/rehearse_open.py`` (the real bar stage). The settings are the 194 rows of the live settings table of 5 Dec 2026 (Step 0's copy:
``tests/fixtures/removal_differential_settings_2026_12_05.json``), read through the real ``ConfigTable`` -> ``apply_overlay`` -> ``refresh_overlay``
path, so the scenarios run the live stop rule (-10% on two readings, -15% at once) and the live +5% profit floor.

Tolerant of later groups: every removable proposer (the drive, MACD/RSI, the desk, the news path) is wired by a function that drops itself when
the name it needs is gone, and the engine and proposer keywords are filtered by what the real classes accept. The golden stays fixed; the
helper follows the code (a group edits the wiring functions, never the golden).

What a scenario returns (``Outcome``): ``long_term``'s intents, verdicts, entry reads, orders sent, exits and the ``long_term`` records written after
the intent (the prediction row, the decision features, the sizing overlay, the gate-first row, the decision and refusal rows). Left out of the
comparison, on purpose: times and row ids, the entry-record fields (X7), the exit-look text, and the ``rank`` of the shadow candidate row.
"""
from __future__ import annotations

import contextlib
import dataclasses
import datetime as dt
import inspect
import json
import pathlib
import sqlite3
from typing import Any

import tbot.app as app_module
import tbot.engine as engine_module
from tbot.broker.base import BrokerError, Fill, OrderStatus, PlacedOrder
from tbot.broker.simulator import SimulatedBroker
from tbot.config import load_config
from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.data.held_read import HeldRead, HeldReadResult
from tbot.engine import Engine
from tbot.market_calendar import ET
from tbot.ops.health import CapabilityLadder, SourceRegistry
from tbot.paper_trading.storage.long_term_log import LongTermLog
from tbot.risk.drawdown import DrawdownHalt
from tbot.risk.exits import ExitRules
from tbot.risk.losing_streak import ConsecutiveLossHalt
from tbot.risk.order import OrderIntent
from tbot.risk.portfolio import Portfolio
from tbot.storage.config_sync import apply_overlay, refresh_overlay
from tbot.storage.config_table import ConfigTable
from tbot.storage.db import connect, migrate
from tbot.storage.trades import record_order
from tbot.web.api import DashboardState, VenueStatus

HERE = pathlib.Path(__file__).resolve().parent
SETTINGS_FIXTURE = HERE / "fixtures" / "removal_differential_settings_2026_12_05.json"
GOLDEN = HERE / "fixtures" / "removal_differential_golden.json"
NORMAL_DAY = dt.date(2026, 12, 2)         # a Wednesday, a full session (closes 16:00 ET)
HALF_DAY = dt.date(2026, 12, 24)          # a Thursday, a 13:00 close
SPOT = 400.0
PLIST_ENV = {"TBOT_ALLOW_WEBULL": "1", "TBOT_DRY_RUN": "false"}


def at(day: dt.date, hour: int, minute: int, second: int = 0) -> dt.datetime:
    return dt.datetime(day.year, day.month, day.day, hour, minute, second, tzinfo=ET)


# ----------------------------------------------------------------------------- settings
def live_config(tmp: pathlib.Path, extra_rows: dict[str, Any] | None = None):
    """``(config, built_in, table, env)``: the live configuration, composed the way ``app.build`` composes it.

    The rows of Step 0's copy are written to a cache file in ``tmp`` and read by a real ``ConfigTable`` with no mirror (its cache branch), then
    laid over ``load_config`` by ``apply_overlay`` -- the same two calls ``build`` makes -- and the two post-overlay lines of ``build`` are applied.
    ``refresh_overlay(table, built_in, env=env)`` is what the engine's tier re-read calls."""
    rows = json.loads(SETTINGS_FIXTURE.read_text(encoding="utf-8"))
    rows.update(extra_rows or {})
    cache = tmp / "config_cache.json"
    cache.write_text(json.dumps(rows), encoding="utf-8")
    env = {**PLIST_ENV, "TBOT_DATA_DIR": str(tmp)}
    base = load_config(env)
    table = ConfigTable(mirror=None, cache_path=cache)
    overlay = table.load(base)
    config = apply_overlay(base, overlay, env=env)
    config["max_chain_staleness_s"] = min(config["max_chain_staleness_s"], app_module.WEBULL_ENTRY_MAX_AGE_S)
    config["exit_arms_enabled"] = bool(config["exit_arms_shadow_enabled"])
    return config, dict(base), table, env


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


# ----------------------------------------------------------------------------- the chain
EXPIRY_DAYS = 28


def expiry_for(day: dt.date) -> dt.date:
    return day + dt.timedelta(days=EXPIRY_DAYS)


def occ_for(expiry: dt.date, strike: float, right: str = "C") -> str:
    return f"TSLA{expiry:%y%m%d}{right}{round(strike * 1000):08d}"


#: (strike, delta, ask) for the calls the picker may choose between; the bid is 10 cents under the ask (a tight, affordable book).
CALLS = ((425.0, 0.40, 9.90), (430.0, 0.37, 9.10), (435.0, 0.34, 8.40), (440.0, 0.31, 7.70), (445.0, 0.28, 7.00))
PUTS = ((375.0, -0.40, 9.90), (370.0, -0.37, 9.10), (365.0, -0.34, 8.40), (360.0, -0.31, 7.70), (355.0, -0.28, 7.00))


def make_quote(expiry: dt.date, strike: float, right: str, delta: float, ask: float, *, bid: float | None = None, now: dt.datetime | None = None) -> OptionQuote:
    bid = round(ask - 0.10, 2) if bid is None else bid
    return OptionQuote(
        occ_symbol=occ_for(expiry, strike, right), root="TSLA", expiry=expiry, right=right, strike=strike, bid=bid, ask=ask,
        bid_size=50, ask_size=50, last=round((bid + ask) / 2.0, 4), volume=1000, open_interest=3000, iv=0.45, delta=delta,
        gamma=0.01, theta=-0.6, vega=0.3, quoted_at=now)


def build_chain(day: dt.date, now: dt.datetime, *, bids: dict[str, float] | None = None, drop: tuple[str, ...] = ()) -> list[OptionQuote]:
    """Every call and put of the 28-day expiry. ``bids`` overrides a contract's bid (its ask follows at +0.10); ``drop`` removes contracts."""
    expiry = expiry_for(day)
    out: list[OptionQuote] = []
    for right, table in (("C", CALLS), ("P", PUTS)):
        for strike, delta, ask in table:
            occ = occ_for(expiry, strike, right)
            if occ in drop:
                continue
            if bids and occ in bids:
                out.append(make_quote(expiry, strike, right, delta, round(bids[occ] + 0.10, 2), bid=bids[occ], now=now))
            else:
                out.append(make_quote(expiry, strike, right, delta, ask, now=now))
    return out


# ----------------------------------------------------------------------------- fake clocks, reader, venue
class FakeTime:
    """Stands in for the ``time`` module inside ``tbot.engine``: ``monotonic`` moves only when told to. Everything else is the real module's."""

    def __init__(self, start: float = 5000.0) -> None:
        self.now = start

    def monotonic(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds

    def __getattr__(self, name):
        import time as real

        return getattr(real, name)


class HostClock:
    """The host's wall and monotonic clocks, moving together and only when told to (the engine's ``host_clock`` hook)."""

    def __init__(self, wall: dt.datetime) -> None:
        self.wall, self.mono = wall.astimezone(dt.UTC), 1000.0

    def __call__(self):
        return self.wall, self.mono

    def set_to(self, wall: dt.datetime) -> None:
        self.wall = wall.astimezone(dt.UTC)
        self.mono += 1.0


class EntryReader:
    """A fake ``entry_reads``: answers for the contract asked from the world's own chain, or as scripted. Records every call.

    ``mode``: ``fresh`` (the book row plus ``lift`` on the ask, stamped 2 s old), ``skipped`` (no answer), ``one_sided`` (a zero bid) or
    ``stale`` (a stamp 120 s old). ``lift`` makes the fresh ask differ from the chain row, so a re-struck limit shows."""

    def __init__(self, world: World) -> None:
        self.world = world
        self.mode = "fresh"
        self.lift = 0.05
        self.calls: list[list[str]] = []

    def __call__(self, symbols):
        self.calls.append(list(symbols))
        if self.mode == "skipped":
            return HeldReadResult(skipped="no answer was scripted")
        reads = {}
        wall = self.world.clock.wall
        for occ in symbols:
            row = next((q for q in self.world.quotes if q.occ_symbol == occ), None)
            if row is None:
                continue
            age = 120.0 if self.mode == "stale" else 2.0
            stamped = wall - dt.timedelta(seconds=age)
            bid = 0.0 if self.mode == "one_sided" else row.bid
            ask = round(row.ask + self.lift, 2)
            q = dataclasses.replace(row, bid=bid, ask=ask, last=round((bid + ask) / 2, 4), quoted_at=stamped, open_interest=0.0,
                                    open_interest_known=False, delta=0.0, volume=0.0)
            good = bid > 0 and ask >= bid
            reads[occ] = HeldRead(occ_symbol=occ, received_at=wall, quote=q, mark=((bid + ask) / 2 if good else None), stamp_at=stamped)
        return HeldReadResult(reads=reads, requests=1, latency_ms=300.0)


class ScriptedVenue(SimulatedBroker):
    """The simulator's base. An entry (BUY) is answered as scripted (``fill``, ``cancel``, ``reject``), a sale fills at its limit. Records every order."""

    def __init__(self, clock: dt.datetime, script: list[str] | None = None) -> None:
        super().__init__(clock=clock)
        self.script = list(script or [])
        self.submitted: list[tuple[OrderIntent, str]] = []
        self.placed: dict[str, PlacedOrder] = {}
        self.keyed: dict[str, PlacedOrder] = {}

    def set_cycle_budget(self, seconds: float) -> None:
        pass

    def order_query_state(self, budget_s: float) -> tuple[int, int]:
        return 100, 10

    def rereads_rather_than_places(self, key: str) -> bool:
        return False

    def get_order(self, order_id: str):
        return self.placed.get(order_id)

    def submit(self, intent, idempotency_key):
        prior = self.keyed.get(idempotency_key)
        if prior is not None and prior.fills:                      # the venue's dedupe: a filled decision's key hands the same order back, nothing is placed
            return prior
        self.submitted.append((intent, idempotency_key))
        leg = intent.legs[0]
        is_buy = leg.side.value == "buy" if hasattr(leg.side, "value") else str(leg.side).lower().endswith("buy")
        what = (self.script.pop(0) if self.script else "fill") if is_buy else "fill"
        n = len(self.submitted)
        order_id = f"dx{n}"
        when = intent.submitted_at
        fill = Fill(occ_symbol=leg.quote.occ_symbol, quantity=intent.quantity if is_buy else -intent.quantity, price=intent.limit_price, fees=0.05, filled_at=when,
                    spread_at_fill=0.10, venue=self.venue)
        if what == "raise":
            raise BrokerError("boom")
        status, fills, reason = {
            "fill": (OrderStatus.FILLED, [fill], None), "cancel": (OrderStatus.CANCELLED, [], None),
            "reject": (OrderStatus.REJECTED, [], "no buying power"),
        }[what]
        order = PlacedOrder(order_id=order_id, idempotency_key=idempotency_key, status=status, intent=intent, submitted_at=when, fills=fills,
                            reject_reason=reason, venue=self.venue)
        self.placed[order_id] = order
        self.keyed[idempotency_key] = order
        return order


def ladder_at(now: dt.datetime) -> CapabilityLadder:
    """A ladder whose two sources were healthy at ``now`` and that has been evaluated twice (past the hysteresis)."""
    reg = SourceRegistry()
    reg.register("chain", critical=True, expected_gap_s=120)
    reg.register("news", expected_gap_s=1080)
    stamp = now.astimezone(dt.UTC)
    for name in reg.sources:
        reg.get(name).record_success(stamp, content_ts=stamp)
    ladder = CapabilityLadder(reg)
    ladder.evaluate(now, market_open=True)
    ladder.evaluate(now, market_open=True)
    return ladder


def keep_sources_fresh(ladder: CapabilityLadder, now: dt.datetime) -> None:
    stamp = now.astimezone(dt.UTC)
    for name in ladder.registry.sources:
        ladder.registry.get(name).record_success(stamp, content_ts=stamp)


# ----------------------------------------------------------------------------- the bar stage
def tape_price(day: dt.date, kind: str):
    """``price(day, minute_index)`` for a scripted tape: ``up`` drifts +0.30% by 10:00 and stays; ``down`` the mirror; ``flat`` stays at 400."""
    def price(d: dt.date, i: int) -> float:
        if kind == "flat" or d != day:
            return SPOT
        step = 0.0 if i < 5 else min(1.0, (i - 5) / 25.0)
        return round(SPOT * (1.0 + (0.003 if kind == "up" else -0.003) * step), 2)
    return price


def make_bar_stage(tmp: pathlib.Path, days: tuple[dt.date, ...], kind: str):
    """The real ``_BarStage`` over a fake Webull reader that releases a minute once it has ended (the wiring of ``rehearse_open.py``)."""
    from tbot.data.bars import Bar, BarSeries

    class Fetch:
        def __init__(self, series, delay, endpoint, requested_at, count):
            self.series, self.delay_minutes, self.endpoint, self.requested_at, self.count = series, delay, endpoint, requested_at, count

    class Reader:
        endpoint = "api.webull.com"

        def __init__(self):
            self.truth = {}
            for day in days:
                price = tape_price(day, kind)
                for i in range(390):
                    ts = dt.datetime(day.year, day.month, day.day, 9, 30, tzinfo=ET) + dt.timedelta(minutes=i)
                    p = price(day, i)
                    self.truth[ts] = Bar(ts, p, p, p, p, 1000.0 + i)

        def overlays(self, symbols):
            return {}

        def bar_breaker_reason(self):
            return None

        def stock_bars_fetch(self, symbol, count=200, *, now, end_time=None):
            one = dt.timedelta(minutes=1)
            bars = sorted((b for b in self.truth.values() if b.ts + one <= now), key=lambda b: b.ts)[-count:]
            return Fetch(BarSeries(symbol, "1m", bars) if bars else None, 0.0, self.endpoint, now + dt.timedelta(seconds=0.2), count)

    stage = app_module._BarStage("on", symbol="TSLA", data_dir=str(tmp / "bars"), registry=None, read_only=False)
    stage.attach(Reader())
    return stage


# ----------------------------------------------------------------------------- the world
def _accepts(callable_: Any, kwargs: dict[str, Any]) -> dict[str, Any]:
    """The keywords ``callable_`` takes: a removed parameter is dropped, never an error (the helper follows the code)."""
    params = inspect.signature(callable_).parameters
    if any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()):
        return dict(kwargs)
    return {k: v for k, v in kwargs.items() if k in params}


def _engine_fields() -> set[str]:
    return {f.name for f in dataclasses.fields(Engine)}


@dataclasses.dataclass
class World:
    day: dt.date
    tmp: pathlib.Path
    config: dict
    built_in: dict
    table: ConfigTable
    env: dict
    conn: sqlite3.Connection
    state: DashboardState
    engine: Engine
    venue: ScriptedVenue
    portfolio: Portfolio
    ltlog: LongTermLog
    clock: HostClock
    reader: EntryReader
    fake_time: FakeTime
    bar_stage: Any
    carrier: Any
    quotes: list[OptionQuote]
    chain_bids: dict[str, float]
    chain_drop: tuple[str, ...]
    now: dt.datetime
    untagged: set[str]
    outcomes: list[dict]
    held: list[str]
    last_seen: dict[str, OptionQuote] = dataclasses.field(default_factory=dict)
    orders_seen: int = 0


def _optional(name: str):
    return getattr(app_module, name, None)


def _wire_drive():
    """The opening drive's log, or ``None`` once the drive is removed."""
    cls = _optional("OpeningDriveLog")
    return None if cls is None else cls(path=None)


def _wire_macd(conn):
    """MACD/RSI's runtime, or ``None`` once it is removed."""
    runtime, log_cls = _optional("MacdRsiRuntime"), _optional("MacdRsiLog")
    if runtime is None or log_cls is None:
        return None
    return runtime(log=log_cls(path=None))


def _note_orders(world_getter, drive_log, macd_runtime, ltlog, conn, config):
    """The ``on_order`` hook of ``build``: the drive's day, the MACD/RSI log, ``long_term``'s log and the ledger (copied from ``_on_order``)."""
    note_drive, note_macd, note_lt = _optional("_note_opening_drive"), _optional("_note_macd_rsi"), _optional("_note_long_term")

    def on_order(order) -> None:
        if note_drive is not None and drive_log is not None:
            note_drive(drive_log, order)
        if note_macd is not None and macd_runtime is not None:
            note_macd(macd_runtime.log, order)
        if note_lt is not None:
            note_lt(ltlog, order)
        record_order(conn, order, underlying=config["symbol"])
    return on_order


def build_world(tmp: pathlib.Path, *, day: dt.date = NORMAL_DAY, now: dt.datetime | None = None, tape: str = "up", venue_script=None,
                extra_rows: dict[str, Any] | None = None, lots: tuple[dict, ...] = (), conn: sqlite3.Connection | None = None,
                seed_restart: bool = False, with_drive: bool = True, process_started: dt.datetime | None = None, cash: float = 1000.0) -> World:
    """One real engine and one real proposer over a synthetic day. ``lots``: held lots, each ``{"strike", "right", "paid", "tagged"}``."""
    now = now or at(day, 10, 0)
    tmp.mkdir(parents=True, exist_ok=True)
    config, built_in, table, env = live_config(tmp, extra_rows)
    conn = conn or connect(tmp / "tbot.sqlite3")
    migrate(conn)
    state = DashboardState(config=config)
    state.venue_status = VenueStatus(venue="simulator", connected=True, checked_at=now, remote=False)
    clock = HostClock(now + dt.timedelta(seconds=20))
    fake_time = FakeTime()
    exit_rules = exit_rules_from(config)
    stage = make_bar_stage(tmp, (day,), tape)
    drive_log = _wire_drive() if with_drive else None
    macd_runtime = _wire_macd(conn)
    ltlog = LongTermLog(path=None)
    pf = Portfolio(starting_cash=cash)                                    # $1,000 keeps most scenarios to one lot at a time; the scenarios of R21, R22 and a second lot pass more
    carrier = object.__new__(app_module.Application)
    carrier.conn, carrier.config, carrier.dashboard = conn, config, state
    world = World(day=day, tmp=tmp, config=config, built_in=built_in, table=table, env=env, conn=conn, state=state, engine=None, venue=None,  # type: ignore[arg-type]
                  portfolio=pf, ltlog=ltlog, clock=clock, reader=None, fake_time=fake_time, bar_stage=stage, carrier=carrier,  # type: ignore[arg-type]
                  quotes=[], chain_bids={}, chain_drop=(), now=now, untagged=set(), outcomes=[], held=[])
    world.reader = EntryReader(world)
    world.venue = ScriptedVenue(now, venue_script)
    opened = now - dt.timedelta(minutes=30)
    for lot in lots:
        occ = occ_for(expiry_for(day), lot["strike"], lot.get("right", "C"))
        when = lot.get("opened_at", opened)
        pf.apply_fill(Fill(occ_symbol=occ, quantity=1, price=lot["paid"], fees=0.0, filled_at=when, spread_at_fill=0.04),
                      fill_key=f"buy-{occ}-{when.isoformat()}")
        if lot.get("tagged", True):
            ltlog.note_entry(when.date(), occ=occ, filled_at=when, side="call" if lot.get("right", "C") == "C" else "put", qty=1)
        else:
            world.untagged.add(occ)
        world.held.append(occ)
        world.chain_bids[occ] = lot.get("bid", lot["paid"])

    def chain(_now: dt.datetime) -> ChainSnapshot:
        world.quotes = build_chain(day, world.now, bids=world.chain_bids, drop=world.chain_drop)
        for q in world.quotes:
            if q.occ_symbol in world.held or q.occ_symbol in {p.occ_symbol for p in pf.open_positions}:
                world.last_seen[q.occ_symbol] = q
        return ChainSnapshot(source="webull_chain", snapshot_ts=world.now, ingest_ts=world.now, spot=SPOT, quotes=list(world.quotes))

    def marks() -> dict[str, float]:
        held_now = set(world.held) | {p.occ_symbol for p in pf.open_positions}
        out = {q.occ_symbol: round((q.bid + q.ask) / 2, 4) for q in world.quotes if q.occ_symbol in held_now}
        for occ in held_now - set(out):                                   # the app's ``get_marks`` back-fills a contract the book lacks from older snapshots
            if occ in world.last_seen:
                out[occ] = round((world.last_seen[occ].bid + world.last_seen[occ].ask) / 2, 4)
        return out

    def held_quotes(missing: list[str]) -> dict:
        """The app's cross-snapshot history (``get_held_quotes``): the last quote seen of a held contract the new book lacks, with its own old stamp."""
        return {occ: world.last_seen[occ] for occ in missing if occ in world.last_seen}

    proposer_kwargs: dict[str, Any] = {"desk_fires": {}, "bar_stage": stage, "macd_rsi": macd_runtime, "long_term_log": ltlog,
                                       "entry_iv": None, "exit_rules": exit_rules}
    with contextlib.suppress(Exception):
        from tbot.storage.chain_iv_history import EntryIvHistory
        from tbot.storage.db import write_lock
        proposer_kwargs["entry_iv"] = EntryIvHistory(conn, write_lock())
    positional = (drive_log,) if drive_log is not None and "drive_log" in inspect.signature(app_module._make_proposer).parameters else ()
    propose = app_module._make_proposer(config, state, *positional, **_accepts(app_module._make_proposer, proposer_kwargs))
    scratch = tmp / "halts"
    scratch.mkdir(exist_ok=True)
    engine_kwargs: dict[str, Any] = dict(
        ladder=ladder_at(now), portfolio=pf, broker=world.venue, config=config, fetch_news=lambda _now: [], fetch_chain=chain, propose=propose, held_quotes=held_quotes,
        on_order=_note_orders(lambda: world, drive_log, macd_runtime, ltlog, conn, config), marks=marks, exit_rules=exit_rules,
        entry_reads=world.reader, entry_read_book_source=app_module.WEBULL_CHAIN_SOURCE_NAME, host_clock=clock,
        long_term_lot=lambda pos: ltlog.lot_side(pos) is not None,
        long_term_trades_today_fn=lambda t: ltlog.fires_on(app_module.market_date(t)),
        refresh_promoted_strategies=lambda: app_module.promoted_strategies(refresh_overlay(table, built_in, env=env)),
        drawdown_halt=DrawdownHalt(scratch / "drawdown_halt.json"), consecutive_loss_halt=ConsecutiveLossHalt(scratch / "streak_halt.json"),
        dry_run=bool(config["dry_run"]), deadline_s=900.0, ingest_deadline_s=900.0,
        process_started_at=(process_started or at(day, 9, 0)).astimezone(dt.UTC),
        exit_arms_enabled=bool(config["exit_arms_shadow_enabled"]), exit_shadow_conn=conn, position_snapshot_conn=conn,
        fetch_bars=(lambda t: stage.trading_series("1m", t) if stage.mode == "on" else None))
    if macd_runtime is not None and hasattr(app_module, "_macd_rsi_hooks"):
        exit_hook, take_hook = app_module._macd_rsi_hooks(config, stage, macd_runtime)
        engine_kwargs.update(macd_rsi_exit=exit_hook, macd_rsi_take_profit=take_hook)
    world.engine = Engine(**_accepts_dataclass(engine_kwargs))
    state.portfolio = world.engine.portfolio
    if seed_restart:
        restart_seeds(world)
    return world


def _accepts_dataclass(kwargs: dict[str, Any]) -> dict[str, Any]:
    fields = _engine_fields()
    return {k: v for k, v in kwargs.items() if k in fields}


def restart_seeds(world: World) -> None:
    """The four seeds ``build`` runs after the engine is made (a restart remembers today's spend, friction, floor sales and stops)."""
    stamp = world.now.astimezone(dt.UTC)
    for name in ("_seed_todays_spend", "_seed_r7_exempt_friction", "_seed_profit_cooloff", "_seed_stop_sales"):
        fn = _optional(name)
        if fn is not None:
            fn(world.engine, world.conn, now=stamp)


# ----------------------------------------------------------------------------- one cycle, and what it left
def cycle(world: World, now: dt.datetime, *, bids: dict[str, float] | None = None, drop: tuple[str, ...] | None = None,
          reader_mode: str | None = None, script: list[str] | None = None) -> Any:
    """One real ``Engine.tick`` at ``now``, preceded by the bar stage's cycle (as ``run_once`` does) and followed by the writers the application runs."""
    world.now = now
    world.venue.clock = now
    world.clock.set_to(now + dt.timedelta(seconds=20))
    if bids:
        world.chain_bids.update(bids)
    if drop is not None:
        world.chain_drop = drop
    if reader_mode is not None:
        world.reader.mode = reader_mode
    if script is not None:
        world.venue.script = list(script)
    world.bar_stage.begin_cycle(now)
    world.bar_stage.refresh(now)
    keep_sources_fresh(world.engine.ladder, now)
    result = world.engine.tick(now)
    snap = world.engine.last_snapshot
    world.carrier._record_shadow_loop(result, snap, resolve=False)
    world.carrier._record_refusals(now, result)
    world.outcomes.append(summarise(world, result))
    return result


@contextlib.contextmanager
def patched_engine_time(world: World):
    """``tbot.engine.time`` replaced by the fake clock for the span of a scenario (the engine's cycle deadline is read from it)."""
    previous = engine_module.time
    engine_module.time = world.fake_time
    try:
        yield
    finally:
        engine_module.time = previous


def is_long_term(intent: OrderIntent) -> bool:
    return str((intent.meta or {}).get("strategy")) == "long_term"


def _num(value: Any) -> Any:
    return round(value, 6) if isinstance(value, float) else value


def _intent_row(intent: OrderIntent) -> dict:
    meta = dict(intent.meta or {})
    lt = dict(meta.get("long_term") or {})
    lt.pop("entry_record", None)                                           # X7 changes the entry record on purpose
    return {"contract": intent.legs[0].quote.occ_symbol, "side": str(intent.legs[0].side), "qty": intent.quantity, "limit": _num(intent.limit_price),
            "profit_target": _num(intent.profit_target), "direction": meta.get("direction"), "long_term": json.loads(json.dumps(lt, default=str, sort_keys=True))}


def _verdict_row(intent: OrderIntent, decision: Any) -> dict:
    return {"contract": intent.legs[0].quote.occ_symbol, "allowed": bool(decision.allowed), "codes": sorted(str(c) for c in decision.reason_codes),
            "failures": sorted(f"{v.rule}: {v.detail}" for v in decision.failures)}


def summarise(world: World, result: Any) -> dict:
    """``long_term``'s part of one cycle: its intents and verdicts, its orders (entries and sales), and the notes it wrote."""
    lt_priced = [(i, d) for i, d in result.priced_candidates if is_long_term(i)]
    orders = []
    placed = list(world.venue.placed.values())
    new_orders, world.orders_seen = placed[world.orders_seen:], len(placed)      # a sale is not in ``result.orders``: the venue's own list is the record
    for o in new_orders:
        meta = o.intent.meta or {}
        strategy = str(meta.get("strategy"))
        occ = o.intent.legs[0].quote.occ_symbol
        is_exit = bool(meta.get("exit")) or o.intent.legs[0].side.value != "buy"
        if strategy == "long_term" or is_exit:                                       # only long_term and the scenario's own lots ever trade here
            orders.append({"contract": occ, "exit": is_exit, "reason": str(meta.get("reason")) if is_exit else None, "strategy": strategy,
                           "limit": _num(o.intent.limit_price), "status": o.status.value, "filled": len(o.fills),
                           "entry_read": json.loads(json.dumps((meta.get("long_term") or {}).get("entry_read"), default=str, sort_keys=True)),
                           "concession_ticks": meta.get("concession_ticks"), "printed_bid": _num(meta.get("printed_bid"))})
    notes = sorted(str(e) for e in result.errors if "long_term" in str(e) or "long-term" in str(e))
    return {"at": result.at.isoformat(), "intents": [_intent_row(i) for i, _ in lt_priced], "verdicts": [_verdict_row(i, d) for i, d in lt_priced],
            "orders": orders, "notes": notes, "exits": {occ: [str(look[0])] for occ, look in sorted(world.engine.last_exit_look.items())
                                                       if occ in {p.occ_symbol for p in world.engine.portfolio.open_positions}}}


#: columns that are times, row ids or ordering that the golden leaves out
_DROP_COLUMNS = {"id", "rank", "created_at", "recorded_at", "updated_at"}


def _rows(conn: sqlite3.Connection, table: str, where: str = "", params: tuple = ()) -> list[dict]:
    try:
        cur = conn.execute(f"SELECT * FROM {table} {where}", params)
    except sqlite3.Error:
        return []
    names = [d[0] for d in cur.description]
    out = []
    for raw in cur.fetchall():
        row = {}
        for name, value in zip(names, raw, strict=False):
            if name in _DROP_COLUMNS or name.endswith("_at") or name.endswith("_ts") or name in ("as_of", "cycle_at", "resolve_after"):
                continue
            row[name] = _num(value)
        out.append(row)
    return sorted(out, key=lambda r: json.dumps(r, sort_keys=True, default=str))


def long_term_records(world: World) -> dict:
    """The ``long_term`` records written after the intents: the prediction row, the decision features, the sizing overlay, the gate-first row, and the
    decision and refusal rows that name a ``long_term`` contract or note."""
    conn = world.conn
    lt_contracts = sorted({row["contract"] for out in world.outcomes for row in out["intents"]})
    marks = ",".join("?" for _ in lt_contracts) or "''"
    rejection = _rows(conn, "rejection", f"WHERE occ_symbol IN ({marks}) OR detail LIKE '%long%term%' OR rule_code LIKE '%LONG%'", tuple(lt_contracts)) if lt_contracts else \
        _rows(conn, "rejection", "WHERE detail LIKE '%long%term%' OR rule_code LIKE '%LONG%'")
    decision = _rows(conn, "decision", f"WHERE occ_symbol IN ({marks})", tuple(lt_contracts)) if lt_contracts else []
    return {
        "long_term_prediction": _rows(conn, "long_term_prediction"), "long_term_decision_features": _rows(conn, "long_term_decision_features"),
        "long_term_sizing_overlay": _rows(conn, "long_term_sizing_overlay"), "long_term_gate_first": _rows(conn, "long_term_gate_first"),
        "rejection_long_term": rejection, "decision_long_term": decision,
    }


def collect(world: World) -> dict:
    """Everything a scenario hands the golden: each cycle's ``long_term`` part, the records, and what the engine and the venue ended with."""
    return {
        "cycles": world.outcomes, "records": long_term_records(world),
        "venue_orders": [{"contract": i.legs[0].quote.occ_symbol, "side": str(i.legs[0].side), "limit": _num(i.limit_price), "strategy": str((i.meta or {}).get("strategy")),
                          "reason": str((i.meta or {}).get("reason")) if (i.meta or {}).get("exit") else None}
                         for i, _k in world.venue.submitted if is_long_term(i) or bool((i.meta or {}).get("exit"))],
        "open_lots": sorted(p.occ_symbol for p in world.engine.portfolio.open_positions),
    }
