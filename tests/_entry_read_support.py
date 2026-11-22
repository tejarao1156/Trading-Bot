"""Shared fixture of the LONG-TERM-ENTRY-READ tests (wave 3, plan row 16): a real ``Engine`` driven through
``tick``, a ``long_term`` candidate that every rule allows on the chain row, a fake reader that answers what it
is told to, a scripted venue that fills, cancels, rejects or raises as told, and a fake monotonic clock.

Nothing here reaches a network. The engine runs against the same ``SimulatedBroker`` base every engine test uses.
"""
from __future__ import annotations

import dataclasses
import datetime as dt

import tbot.engine as engine_module
from tbot.broker.base import BrokerError, Fill, OrderStatus, PlacedOrder
from tbot.broker.simulator import SimulatedBroker
from tbot.config import load_config
from tbot.data.chain import ChainSnapshot
from tbot.data.held_read import HeldRead, HeldReadResult
from tbot.engine import Engine
from tbot.market_calendar import ET
from tbot.ops.health import CapabilityLadder, SourceRegistry
from tbot.paper_trading.storage.long_term_log import LongTermLog
from tbot.risk.exits import ExitRules
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.portfolio import Portfolio
from tbot.risk.rules import LONG_TERM
from tests.test_risk_rules import quote

OPEN = dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET)               # 15:00 UTC, in session, a Thursday
WALL = dt.datetime(2026, 9, 3, 15, 0, 20, tzinfo=dt.UTC)       # the host's clock, 20 s into the cycle
OCC = "TSLA260925C00450000"
EXPIRY = dt.date(2026, 9, 25)                                   # before the Q3 events: R17 stays out of it
MODE_KEY = "long_term_entry_read_mode"
BOOK_ASK, BOOK_BID = 5.00, 4.90


class Clock:
    """The host's wall and monotonic clocks, moving together and only when told to."""

    def __init__(self, wall: dt.datetime = WALL) -> None:
        self.wall, self.mono = wall, 1000.0

    def __call__(self):
        return self.wall, self.mono

    def advance(self, seconds: float) -> None:
        self.wall += dt.timedelta(seconds=seconds)
        self.mono += seconds


class FakeTime:
    """Stands in for the ``time`` module inside ``tbot.engine``: ``monotonic`` moves only when told to, so the
    cycle's deadline can be spent without sleeping. Everything else is the real module's."""

    def __init__(self, start: float = 5000.0) -> None:
        self.now = start

    def monotonic(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds

    def __getattr__(self, name):
        import time as real

        return getattr(real, name)


class Reads:
    """A fake ``entry_reads``: records every call and answers with what it was given."""

    def __init__(self, answers=None, *, raises: Exception | None = None, clock: Clock | None = None,
                 fake_time: FakeTime | None = None, delay_s: float = 0.0) -> None:
        self.answers = list(answers or [])
        self.calls: list[list[str]] = []
        self.raises, self.clock, self.fake_time, self.delay_s = raises, clock, fake_time, delay_s

    def __call__(self, symbols):
        self.calls.append(list(symbols))
        delay = self.delay_s[len(self.calls) - 1] if isinstance(self.delay_s, (list, tuple)) and \
            len(self.calls) <= len(self.delay_s) else (0.0 if isinstance(self.delay_s, (list, tuple))
                                                       else self.delay_s)
        if self.fake_time is not None and delay:
            self.fake_time.advance(delay)
        if self.raises is not None:
            raise self.raises
        if not self.answers:
            return HeldReadResult(skipped="no answer was scripted")
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        return answer(self) if callable(answer) else answer


def book_quote(**kw):
    base = dict(occ_symbol=OCC, expiry=EXPIRY, strike=450.0, right="C", bid=BOOK_BID, ask=BOOK_ASK, last=4.95,
                delta=0.35, open_interest=500, volume=1200.0)
    base.update(kw)
    return quote(**base)


def read_of(bid: float = 5.10, ask: float = 5.20, *, stamp_age_s: float = 2.0, received: dt.datetime = WALL,
            occ: str = OCC, stamp: bool = True, mark=..., quote_occ: str | None = None, **qkw) -> HeldRead:
    """What the in-cycle read returns for one contract: the venue's own answer, stamped ``stamp_age_s`` before it
    was received. ``quote_occ`` makes the QUOTE name another contract than the read is filed under."""
    stamped = received - dt.timedelta(seconds=stamp_age_s)
    q = dataclasses.replace(
        book_quote(occ_symbol=quote_occ or occ, bid=bid, ask=ask, last=(bid + ask) / 2, **qkw),
        quoted_at=stamped if stamp else None, open_interest=0.0, open_interest_known=False, delta=0.0,
        volume=0.0)
    good = bid > 0 and ask >= bid
    return HeldRead(occ_symbol=occ, received_at=received, quote=q,
                    mark=((bid + ask) / 2 if good and stamp else None) if mark is ... else mark,
                    stamp_at=stamped if stamp else None)


def result_of(read: HeldRead, *, requests: int = 1) -> HeldReadResult:
    return HeldReadResult(reads={read.occ_symbol: read}, requests=requests, latency_ms=300.0)


class ScriptedVenue(SimulatedBroker):
    """The simulator's base, answering each entry submit as scripted: ``fill``, ``cancel`` (terminal CANCELLED, no
    fill), ``reject``, ``expire``, ``partial`` (a fill AND a cancelled remainder), ``unknown`` (raises as the real
    adapter does when a cancel cannot be confirmed) or ``raise``. Records every order handed to it, every budget
    it was given and every ``get_order`` (the second look)."""

    def __init__(self, script=(), *, fake_time: FakeTime | None = None, step_s: float = 0.0,
                 detail_room: tuple[int, int] = (30, 0), second_look=None, rereads: bool = False,
                 on_submit=None) -> None:
        super().__init__(clock=OPEN)
        self.script = list(script)
        self.fake_time, self.step_s = fake_time, step_s
        self.submitted: list[tuple[OrderIntent, str]] = []
        self.budgets: list[float] = []
        self.placed: dict[str, PlacedOrder] = {}
        self.gets: list[str] = []
        self.detail_room = detail_room
        self.second_look = second_look
        self._rereads = rereads
        self.on_submit = on_submit

    def set_cycle_budget(self, seconds: float) -> None:
        self.budgets.append(seconds)

    def order_query_state(self, budget_s: float) -> tuple[int, int]:
        room, _ = self.detail_room
        # The adapter's own arithmetic (webull.py): a poll every 0.35 s until the 2.5 s cancel reserve, the
        # cancel's confirming reads, and three more. Worst case of one submit of ``budget_s`` seconds.
        import math

        window = max(float(budget_s) - 2.5, 0.0)
        return room, math.ceil(window / 0.35) + math.ceil(2.5 / 0.35) + 1 + 3

    def rereads_rather_than_places(self, key: str) -> bool:
        return self._rereads

    def get_order(self, order_id: str):
        self.gets.append(order_id)
        if self.second_look is not None:
            return self.second_look(self, order_id)
        return self.placed.get(order_id)

    def submit(self, intent, idempotency_key):
        self.submitted.append((intent, idempotency_key))
        what = self.script.pop(0) if self.script else "fill"
        if self.fake_time is not None:
            self.fake_time.advance(self.step_s)
        if self.on_submit is not None:
            self.on_submit(len(self.submitted))
        n = len(self.submitted)
        order_id = f"sc{n}"
        at = intent.submitted_at
        fill = Fill(occ_symbol=intent.legs[0].quote.occ_symbol, quantity=1, price=intent.limit_price, fees=0.05,
                    filled_at=at, spread_at_fill=0.10, venue=self.venue)
        if what in ("raise", "unknown"):
            raise BrokerError("webull: order was sent and its outcome is unknown" if what == "unknown"
                              else "boom")
        status, fills, reason = {
            "fill": (OrderStatus.FILLED, [fill], None),
            "cancel": (OrderStatus.CANCELLED, [], None),
            "reject": (OrderStatus.REJECTED, [], "no buying power"),
            "expire": (OrderStatus.EXPIRED, [], None),
            "partial": (OrderStatus.CANCELLED, [fill], None),
        }[what]
        order = PlacedOrder(order_id=order_id, idempotency_key=idempotency_key, status=status, intent=intent,
                            submitted_at=at, fills=fills, reject_reason=reason, venue=self.venue)
        self.placed[order_id] = order
        return order


def ladder_at(now: dt.datetime) -> CapabilityLadder:
    reg = SourceRegistry()
    reg.register("chain", critical=True, expected_gap_s=120)
    reg.register("news", expected_gap_s=1080)
    for name in reg.sources:
        reg.get(name).record_success(now.astimezone(dt.UTC), content_ts=now.astimezone(dt.UTC))
    ladder = CapabilityLadder(reg)
    ladder.evaluate(now, market_open=True)
    ladder.evaluate(now, market_open=True)
    return ladder


def candidate(*, quote_age_s: float = 95.0, underlying_age_s: float = 12.0, **qkw) -> OrderIntent:
    """The proposer's own intent for the picked contract, priced off the CHAIN ROW (ask 5.00, 95 s old)."""
    q = book_quote(**qkw)
    return OrderIntent(
        legs=[Leg(quote=q, side=Side.BUY)], quantity=1, limit_price=q.ask, submitted_at=OPEN,
        profit_target=round(0.15 * q.ask * 100.0, 2), quote_age_s=quote_age_s,
        underlying_age_s=underlying_age_s,
        meta={"strategy": LONG_TERM, "carried_by": LONG_TERM, "event_class": LONG_TERM, "direction": "up",
              "headline": f"long-term call: {q.occ_symbol}",
              "long_term": {"direction": "up", "dte": 22, "target_dte": 28, "delta": q.delta,
                            "cost": q.ask * 100.0, "spread_fraction": q.spread_fraction, "fires_today": 0,
                            "fires_cap": 10, "why": "test", "quote_age_s": quote_age_s,
                            "quote_stamp": OPEN.isoformat(), "carried": False, "book_tier": "warm"},
              "factors": {LONG_TERM: 1.0}})


def config(mode: str | None = "read_resend", **extra) -> dict:
    cfg = {**load_config(env={}), "capital": 10_000.0, "max_cost_per_contract": 0, "daily_trading_budget": 0,
           "max_trades_per_day": 0, "long_term_max_fires_per_day": 10, "long_term_capital_dollars": 2000.0,
           "max_total_exposure_fraction": 0.95, "max_concurrent_positions": 10, "profile": "paper",
           "long_term_enabled": True}
    if mode is not None:
        cfg[MODE_KEY] = mode
    cfg.update(extra)
    return cfg


def build(*, reads=None, venue: ScriptedVenue | None = None, mode: str | None = "read_resend",
          intents=None, snapshot_source: str = "webull_chain", book_source: str | None = "webull_chain",
          dry_run: bool = False, clock: Clock | None = None, fake_time: FakeTime | None = None,
          cfg_extra=None, exit_rules=..., deadline_s: float | None = None, monkeypatch=None,
          ltlog: LongTermLog | None = None, portfolio: Portfolio | None = None,
          propose=None, held=(), on_order=None) -> tuple[Engine, ScriptedVenue, Portfolio]:
    pf = portfolio or Portfolio(starting_cash=10_000.0)
    ltlog = ltlog or LongTermLog(path=None)
    marks: dict[str, float] = {}
    earlier = OPEN - dt.timedelta(days=3)
    for held_occ, held_price in held:                           # open long_term call lots, bought earlier
        pf.apply_fill(Fill(occ_symbol=held_occ, quantity=1, price=held_price, fees=0.0, filled_at=earlier,
                           spread_at_fill=0.04), fill_key=f"buy-{held_occ}-{earlier.isoformat()}")
        ltlog.note_entry(earlier.date(), occ=held_occ, filled_at=earlier, side="call", qty=1)
        marks[held_occ] = held_price
    venue = venue or ScriptedVenue(fake_time=fake_time)
    cand = candidate() if intents is None else None
    quotes = [cand.legs[0].quote] if intents is None else [i.legs[0].quote for i in intents]
    snap = ChainSnapshot(source=snapshot_source, snapshot_ts=OPEN, ingest_ts=OPEN, spot=372.80, quotes=quotes)
    chosen = [cand] if intents is None else list(intents)
    if monkeypatch is not None and fake_time is not None:
        monkeypatch.setattr(engine_module, "time", fake_time)
    kw = {}
    if deadline_s is not None:
        kw["deadline_s"] = deadline_s
    eng = Engine(
        ladder=ladder_at(OPEN), portfolio=pf, broker=venue, config=config(mode, **(cfg_extra or {})),
        fetch_news=lambda _now: [], fetch_chain=lambda _now: snap,
        propose=propose or (lambda _snap, _clusters, _result: list(chosen)),
        exit_rules=ExitRules() if exit_rules is ... else exit_rules, dry_run=dry_run, marks=lambda: dict(marks),
        long_term_lot=lambda pos: ltlog.lot_side(pos) is not None,
        entry_reads=reads, entry_read_book_source=book_source, host_clock=clock or Clock(), on_order=on_order, **kw)
    return eng, venue, pf


def entries(result) -> list[PlacedOrder]:
    return [o for o in result.orders if not (o.intent.meta or {}).get("exit")]


def entry_read_meta(intent: OrderIntent) -> dict | None:
    lt = (intent.meta or {}).get("long_term")
    return lt.get("entry_read") if isinstance(lt, dict) else None


def shape(result) -> dict:
    """Everything a decision, an order, a refusal or a record could read of a cycle, with the order's ``meta``
    left out (the entry read adds its record there on purpose)."""
    return {
        "orders": [(o.intent.legs[0].quote.occ_symbol, o.idempotency_key, o.intent.limit_price, o.status.value)
                   for o in result.orders],
        "decisions": [(d.allowed, tuple(d.reason_codes)) for d in result.decisions],
        "priced": [(i.legs[0].quote.occ_symbol, i.limit_price, d.allowed, tuple(d.reason_codes))
                   for i, d in result.priced_candidates],
        "errors": list(result.errors), "candidates": result.candidates,
    }
