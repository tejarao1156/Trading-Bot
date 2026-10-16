"""Shared harness for the host-cadence guard's tests (CADENCE-GUARD).

Nothing here touches a network, a venue, a model or ``pmset``. The machine is the
fake pair of clocks ``tests/_host_sleep_support.FakeHost`` already provides -- a
test puts it to sleep without sleeping -- and the venue is the same spy.

The day is the host-sleep guard's own: Tuesday 6 Oct 2026, a full 16:00 ET
session, which is also the first of the six sessions the guard exists for.
"""
from __future__ import annotations

import datetime as dt

from tbot.app import Application
from tbot.broker.base import Fill
from tbot.market_calendar import ET
from tbot.ops.cadence import (
    HOST_CADENCE_SOURCE_NAME,
    CadenceMonitor,
    PowerReader,
)
from tbot.ops.health import CadenceSource, CapabilityLadder, SourceRegistry
from tbot.risk.portfolio import Portfolio
from tests._host_sleep_support import (
    CANDIDATE,
    HELD,
    VENUE,
    FakeHost,
    SpyVenue,
    an_entry,
    build_engine,
    candidate_quote,
    held_quote,
    snapshot_at,
)

#: 12:00 ET: the lot below has been held one hour, so nothing is due.
NOON = dt.datetime(2026, 10, 6, 12, 0, 0, tzinfo=ET)
#: An hour of sleep later the same lot is two hours old, which is the time limit.
ONE_PM = dt.datetime(2026, 10, 6, 13, 0, 0, tzinfo=ET)
#: Mid-morning, for the tests that only need a quiet session.
TEN_AM = dt.datetime(2026, 10, 6, 10, 0, 0, tzinfo=ET)

PERIOD_S = 60.0


def fixed_power(state: str = "battery", charge: int = 87, lid: str = "open") -> PowerReader:
    """A power reader whose two runners are plain strings: it spawns nothing."""
    text = (f"Now drawing from '{'Battery' if state == 'battery' else 'AC'} Power'\n"
            f" -InternalBattery-0 (id=1)\t{charge}%; discharging; 5:23 remaining\n")
    ioreg = f'    | |   "AppleClamshellState" = {"Yes" if lid == "closed" else "No"}\n'
    reader = PowerReader(runner=lambda: text, lid_runner=lambda: ioreg)
    reader.refresh_now()
    return reader


def monitor_on(host: FakeHost, *, power: PowerReader | None = None,
               **config) -> CadenceMonitor:
    """A monitor on ``host``'s clocks, with the repository's own cadence config."""
    cfg = {"cycle_seconds": PERIOD_S, **config}
    return CadenceMonitor(cfg, clock=host, power=power or fixed_power("ac"))


def lot_held_since(at: dt.datetime, hours: float = 1.0) -> Portfolio:
    """One long call bought ``hours`` before ``at`` at this venue."""
    portfolio = Portfolio(starting_cash=5000.0)
    portfolio.apply_fill(
        Fill(occ_symbol=HELD, quantity=1, price=1.20, fees=0.04,
             filled_at=at - dt.timedelta(hours=hours), spread_at_fill=0.04,
             venue=VENUE),
        fill_key="the-lot-under-test")
    return portfolio


def ladder_with(monitor: CadenceMonitor | None, at: dt.datetime) -> CapabilityLadder:
    """The healthy two-feed ladder the host-sleep tests use, plus -- when a monitor
    is given -- the critical ``host_cadence`` row the application registers."""
    registry = SourceRegistry()
    registry.register("chain", critical=True, expected_gap_s=120)
    registry.register("news", expected_gap_s=1080)
    stamp = at.astimezone(dt.UTC)
    for name in list(registry.sources):
        registry.get(name).record_success(stamp, content_ts=stamp)
    if monitor is not None:
        registry.sources[HOST_CADENCE_SOURCE_NAME] = CadenceSource(
            name=HOST_CADENCE_SOURCE_NAME, critical=True,
            expected_gap_s=PERIOD_S, monitor=monitor)
    ladder = CapabilityLadder(registry)
    ladder.evaluate(at, market_open=True)
    ladder.evaluate(at, market_open=True)
    return ladder


def refresh_feeds(ladder: CapabilityLadder, stamp: dt.datetime) -> None:
    """What a cycle's ingest does every minute: the feeds answered just now. Without
    it a test that moves the clock for an hour is a test of two dead feeds."""
    for name in ("chain", "news"):
        ladder.registry.get(name).record_success(stamp, content_ts=stamp)


class Rig:
    """An engine on a fake host, driven the way ``Application.run_once`` drives it.

    ``guard=True`` builds the application's own wiring -- the monitor, the ladder
    row and ``Application._observe_cadence`` -- and ``guard=False`` builds the
    engine as it was before the guard existed. Everything else is identical, which
    is what a differential needs.
    """

    def __init__(self, start: dt.datetime, *, guard: bool, hours_held: float = 1.0,
                 offer: bool = True, config: dict | None = None) -> None:
        self.host = FakeHost(start)
        self.venue = SpyVenue(clock=start)
        self.proposed = 0
        self.offer = offer
        self.monitor = monitor_on(self.host, **(config or {})) if guard else None

        def propose(*_args):
            self.proposed += 1
            return [an_entry(self.now())] if self.offer else []

        # Both contracts are quoted every cycle, so a position the script opens can be
        # priced and exited like any other; otherwise it would freeze the ladder on its
        # own and the comparison would be about that, not about the guard.
        self.engine = build_engine(
            self.host, self.venue, at=start, portfolio=lot_held_since(start, hours_held),
            propose=propose, ladder=ladder_with(self.monitor, start),
            marks=lambda: {HELD: 1.20, CANDIDATE: 1.40},
            fetch_chain=lambda now: snapshot_at(now, held_quote(), candidate_quote()))
        self.engine.reconciled = True
        self.app = Application(config={"cycle_seconds": PERIOD_S}, engine=self.engine,
                               fetcher=None, registry=self.engine.ladder.registry,
                               cadence=self.monitor)
        self.results = []

    def now(self) -> dt.datetime:
        return self.host.wall.astimezone(ET)

    def cycle(self, offer: bool | None = None):
        """One cycle in the loop's own order: begin, observe the cadence, tick.
        ``offer`` sets whether the proposer has a candidate from this cycle on."""
        if offer is not None:
            self.offer = offer
        now = self.now()
        stamp = self.host.wall
        refresh_feeds(self.engine.ladder, stamp)
        self.engine.begin_cycle(now)
        self.app._observe_cadence()
        result = self.engine.tick(now)
        self.results.append(result)
        return result

    def sent(self) -> list[tuple]:
        """Every order the venue was handed: side, contract, quantity, limit."""
        return [(str(i.legs[0].side), i.legs[0].quote.occ_symbol, i.quantity,
                 i.limit_price) for i in self.venue.sent]
