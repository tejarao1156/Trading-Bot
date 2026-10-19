"""Shared harness for the host-sleep guard's tests (OPS-D1).

Nothing here touches a network, a venue or a model. The two clocks a host has
are a fake pair that a test can put to sleep -- the wall clock advancing 600 s
while the monotonic clock advances 2 -- and the venue is a spy that remembers
every order, cancel and reconcile it was handed.

The day is the incident's own: Tuesday 6 Oct 2026, a full 16:00 ET session.
"""
from __future__ import annotations

import datetime as dt

from tbot.broker.base import Fill
from tbot.broker.simulator import SimulatedBroker
from tbot.config import load_config
from tbot.data.chain import ChainSnapshot
from tbot.engine import Engine
from tbot.market_calendar import ET
from tbot.ops.health import CapabilityLadder, SourceRegistry
from tbot.risk.exits import ExitRules
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.portfolio import Portfolio
from tests.legacy_friday import LEGACY_FRIDAY
from tests.test_risk_rules import quote

#: The cycle of 6 Oct that froze across a sleep and flattened after the bell.
INCIDENT_START = dt.datetime(2026, 10, 6, 15, 47, 2, tzinfo=ET)
#: A mid-session cycle, clear of both bells and of the flatten window.
MIDDAY = dt.datetime(2026, 10, 6, 11, 0, 0, tzinfo=ET)

HELD = "TSLA261016C00380000"
CANDIDATE = "TSLA261016C00405000"
EXPIRY = dt.date(2026, 10, 16)

VENUE = "fake-venue"


class FakeHost:
    """Both clocks of a machine, and the ability to put it to sleep.

    Called as ``host()`` it returns ``(wall, monotonic)``, which is the shape
    :data:`tbot.ops.hostclock.HostClock` has, so one object is the whole
    machine for an engine.
    """

    def __init__(self, wall: dt.datetime, mono: float = 90_000.0) -> None:
        self.wall = wall.astimezone(dt.UTC)
        self.mono = float(mono)

    def __call__(self) -> tuple[dt.datetime, float]:
        return self.wall, self.mono

    def run(self, seconds: float) -> None:
        """Time that passes while the machine is awake: both clocks move."""
        self.wall += dt.timedelta(seconds=seconds)
        self.mono += seconds

    def sleep(self, seconds: float, *, awake_s: float = 2.0) -> None:
        """The machine sleeps: the wall clock runs on, the monotonic one barely."""
        self.wall += dt.timedelta(seconds=seconds)
        self.mono += awake_s


class SpyVenue(SimulatedBroker):
    """A venue that remembers everything it was asked, in order.

    ``before_send`` is called from ``set_cycle_budget``, which the engine calls
    immediately before every submit: it is the one place a test can have the
    machine fall asleep *after* every stage boundary has been passed and
    *before* the order, which is the case the send-side guard exists for. It is
    armed by the reconcile, because the engine offers a budget before the
    reconcile too and that one sends nothing.
    """

    venue = VENUE

    def __init__(self, **kw) -> None:
        super().__init__(**kw)
        self.log: list[str] = []
        self.sent: list[OrderIntent] = []
        self.cancelled: list[str] = []
        self.before_send = None
        self._armed = None

    def set_cycle_budget(self, seconds: float) -> None:
        self.log.append("budget")
        hook, self._armed = self._armed, None
        if hook is not None:
            hook()

    def reconcile(self):
        self.log.append("reconcile")
        self._armed, self.before_send = self.before_send, None
        return super().reconcile()

    def submit(self, intent, idempotency_key):
        self.log.append("submit")
        self.sent.append(intent)
        return super().submit(intent, idempotency_key)

    def cancel(self, order_id):
        self.log.append("cancel")
        self.cancelled.append(order_id)
        return super().cancel(order_id)


def held_quote(*, bid: float = 1.18, ask: float = 1.22):
    return quote(occ_symbol=HELD, expiry=EXPIRY, bid=bid, ask=ask,
                 last=round((bid + ask) / 2, 2), delta=0.30, theta=-0.6)


def candidate_quote():
    """The contract the entry tests buy: a 2-cent spread on a $1.40 mid, so its
    round-trip friction is $2.00.

    Chosen against the cost gate that ships, not the one that preceded it: at a
    target multiple of four with a $12 quick-profit tier the gate admits a
    contract only up to about $3.00 of friction (the earlier 1.38 / 1.42 quote
    had $4.00 and is refused). These tests are about the clock guard, so their
    entry must reach the send under either gate; the same mid, a narrower
    spread."""
    return quote(occ_symbol=CANDIDATE, expiry=EXPIRY, bid=1.39, ask=1.41,
                 last=1.40)


def snapshot_at(at: dt.datetime, *quotes) -> ChainSnapshot:
    return ChainSnapshot(source="cboe", snapshot_ts=at, ingest_ts=at,
                         spot=353.0, quotes=list(quotes))


def healthy_ladder(at: dt.datetime) -> CapabilityLadder:
    registry = SourceRegistry()
    registry.register("chain", critical=True, expected_gap_s=120)
    registry.register("news", expected_gap_s=1080)
    stamp = at.astimezone(dt.UTC)
    for name in registry.sources:
        registry.get(name).record_success(stamp, content_ts=stamp)
    ladder = CapabilityLadder(registry)
    ladder.evaluate(at, market_open=True)
    ladder.evaluate(at, market_open=True)
    return ladder


def book_holding(occ: str = HELD, *, at: dt.datetime = INCIDENT_START) -> Portfolio:
    """A book that bought one contract 20 minutes before ``at``, at this venue."""
    portfolio = Portfolio(starting_cash=5000.0)
    portfolio.apply_fill(
        Fill(occ_symbol=occ, quantity=1, price=1.20, fees=0.04,
             filled_at=at - dt.timedelta(minutes=20), spread_at_fill=0.04,
             venue=VENUE),
        fill_key="opened-before-these-tests")
    return portfolio


def an_entry(at: dt.datetime) -> OrderIntent:
    q = candidate_quote()
    return OrderIntent(
        legs=[Leg(quote=q, side=Side.BUY)], quantity=1, limit_price=1.41,
        submitted_at=at, profit_target=q.round_trip_friction() * 10,
        quote_age_s=60.0, underlying_age_s=5.0)


def build_engine(host: FakeHost | None, venue: SpyVenue, *, at: dt.datetime,
                 portfolio: Portfolio | None = None, propose=None,
                 fetch_chain=None, held_quotes=None, **kw) -> Engine:
    """An engine on ``venue`` whose clocks are ``host``'s, that really sends."""
    snap = snapshot_at(at, held_quote())
    marks = {HELD: 1.20}
    args = dict(
        ladder=healthy_ladder(at),
        portfolio=portfolio if portfolio is not None else book_holding(at=at),
        broker=venue,
        # the nine FRIDAY-MODE settings at their 18 Oct values (tests/legacy_friday.py): these
        # scenes are about the sleep guard, and one trade a day would refuse the entry they watch
        config=load_config(env={}) | LEGACY_FRIDAY,
        fetch_news=lambda now: [],
        fetch_chain=fetch_chain or (lambda now: snap),
        propose=propose or (lambda *_: []),
        marks=lambda: dict(marks),
        dry_run=False,
        exit_rules=ExitRules(),
    )
    if held_quotes is not None:
        args["held_quotes"] = held_quotes
    args.update(kw)
    engine = Engine(**args)
    engine.host_clock = host
    return engine
