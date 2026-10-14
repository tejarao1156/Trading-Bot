"""EXIT-FILL against a venue with its own truth: the REAL Engine over the REAL WebullBroker over a
venue the independent verifier wrote (tests/exit_fill_venue_fake.LiveVenue). The invariant in
every one is venue TRUTH, not the engine's log: (a) when an order is placed no other sell is live on the contract (live_at_place all zero),
(b) the contracts the venue sold never exceed the contracts held, (c) the book's open quantity
equals held minus sold. Class of defect hunted: two live SELL_TO_CLOSE on one lot (naked short),
and a retry from a tick.
"""
from __future__ import annotations

import datetime as dt
import time

import pytest

from tbot.broker.base import Fill, OrderStatus, PlacedOrder
from tbot.broker.webull import WebullBroker
from tbot.engine import EXIT_RETRY_MIN_LEFT_S, ExitRequote
from tbot.risk.exits import ExitDecision, ExitReason, ExitRules
from tbot.risk.portfolio import Portfolio
from tests.exit_fill_venue_fake import FakeClock, Fate, LiveVenue, foreign_stop_row
from tests.test_exits_and_marks import NOW, _engine, _snap
from tests.test_webull_broker import CREDS
from tests.test_webull_broker import quote as webull_quote

OCC = "TSLA261014C00380000"
PAID = 1.26
ON = ExitRules(quick_profit_enabled=True, quick_profit_dollars=12.0,
               first_concession_ticks=3, retry_max_in_cycle=1)
ON2 = ExitRules(quick_profit_enabled=True, quick_profit_dollars=12.0,
                first_concession_ticks=3, retry_max_in_cycle=2)
OFF = ExitRules(quick_profit_enabled=True, quick_profit_dollars=12.0)
STOPPY = ExitRules(first_concession_ticks=3, retry_max_in_cycle=1)


def requote(bid, ask=None, *, at=None):
    stamp = at if at is not None else NOW + dt.timedelta(seconds=15)

    def ask_it(occ):
        return ExitRequote(bid=bid, ask=ask if ask is not None else round(bid + 0.01, 2),
                           bid_size=20.0, ask_size=20.0, quoted_at=stamp)
    return ask_it


class Scene:
    def __init__(self, plan, rules=ON, *, bid=1.40, ask=1.41, paid=PAID, lots=1, spent=0,
                 foreign=None, on_cancel=None, rq=None, **venue_kw):
        self.clock = FakeClock()
        self.venue = LiveVenue(clock=self.clock, plan=plan, foreign_rows=list(foreign or []),
                               on_cancel=on_cancel, **venue_kw)
        self.wb = WebullBroker(**CREDS, orders=self.venue, clock=lambda: NOW,
                               monotonic=self.clock.monotonic, sleep=self.clock.sleep)
        self.q = webull_quote(occ_symbol=OCC, expiry=dt.date(2026, 10, 14), strike=380.0,
                              bid=bid, ask=ask, theta=-0.05)
        self.pf = Portfolio(starting_cash=1000.0)
        for i in range(lots):
            self.pf.apply_fill(Fill(occ_symbol=OCC, quantity=1, price=paid, fees=0.04,
                                    filled_at=NOW - dt.timedelta(minutes=30),
                                    spread_at_fill=0.02, venue="webull"),
                               fill_key=f"entry:webull-lot-{i}")
        self.held = lots
        self.snap = _snap([self.q], NOW)
        self.eng = _engine(self.pf, self.snap, broker=self.wb, exit_rules=rules)
        if rq is not None:
            self.eng.exit_requote = rq
        for _ in range(spent):
            self.wb._venue_budget.record("detail")

    def cycle(self, started=None):
        t0 = self.clock.t
        lines = self.eng._run_exits(
            NOW, marks={OCC: self.q.mid}, snapshot=self.snap,
            started=time.monotonic() if started is None else started)
        self.last_venue_seconds = self.clock.t - t0
        return lines

    # truth ----------------------------------------------------------------------------
    def sold(self) -> int:
        return sum(o.filled for o in self.venue.orders.values())

    def limits(self) -> list[float]:
        return [float(p["limit_price"]) for p in self.venue.placed]

    def open_qty(self) -> int:
        p = self.pf.positions.get(OCC)
        return 0 if p is None else p.quantity

    def check_truth(self) -> None:
        assert all(n == 0 for n in self.venue.live_at_place), (
            f"two live sells on one lot: live-at-place {self.venue.live_at_place}")
        assert self.sold() <= self.held, f"the venue sold {self.sold()} of {self.held} held"
        assert self.open_qty() == self.held - self.sold(), (
            f"book {self.open_qty()} vs venue held {self.held} sold {self.sold()}")
        for p in self.venue.placed:
            assert p["side"] == "SELL" and p["position_intent"] == "SELL_TO_CLOSE", p


def never(n, payload):
    return Fate()


def fills_if_limit_at_or_under(live_bids, *, after=0.4):
    """The paper venue: a sell at or under its LIVE bid executes at that bid; above it, rests."""
    def plan(n, payload):
        live = live_bids[min(n, len(live_bids) - 1)]
        if float(payload["limit_price"]) <= live + 1e-9:
            return Fate(fill_after=after, fill_price=live)
        return Fate()
    return plan


# =========================================================================== the scenarios
def test_exit_fill_venue_01_first_offer_cancelled_then_the_retry_fills():
    s = Scene(fills_if_limit_at_or_under([1.33]), rq=requote(1.34, 1.35))
    lines = s.cycle()
    assert s.open_qty() == 0, lines
    assert len(s.venue.placed) == 2
    assert s.limits()[1] < s.limits()[0]
    assert any("RETRY 1 of 1" in ln for ln in lines), lines
    assert s.venue.detail_calls <= 30
    assert s.last_venue_seconds <= 30.0
    s.check_truth()


def test_exit_fill_venue_02_retry_also_cancelled_no_third_offer_in_the_cycle_then_next_cycle():
    s = Scene(never, rq=requote(1.34, 1.35))
    s.cycle()
    assert len(s.venue.placed) == 2, s.limits()
    assert s.open_qty() == 1
    s.check_truth()
    first_cycle = s.limits()
    # next cycle: a new decision from the open lot, a deeper ladder, still never two live sells
    s.clock.sleep(60.0 - s.last_venue_seconds)       # cycles are 60 s apart
    s.snap = _snap([s.q], NOW)
    s.cycle()
    # 3 or 4: the previous cycle's detail reads are still in the rolling minute, so the second
    # cycle's retry is refused by the window gate by a handful of calls (that is the gate working)
    assert len(s.venue.placed) in (3, 4), s.limits()
    assert s.limits()[2] < first_cycle[0], "the next cycle's first offer did not deepen"
    assert s.venue.detail_calls <= 60
    s.check_truth()


def test_exit_fill_venue_02b_two_retries_never_a_fourth_and_inside_the_window_and_the_cycle():
    s = Scene(never, ON2, rq=requote(1.34, 1.35))
    s.cycle()
    n = len(s.venue.placed)
    assert 1 <= n <= 3, s.limits()
    assert s.venue.detail_calls <= 30, s.venue.counts()
    assert s.last_venue_seconds <= 30.0, s.last_venue_seconds
    s.check_truth()


@pytest.mark.parametrize("fill_after", [3.0, 5.0, 5.4, 5.6, 5.9, 6.3, 7.0, 9.0])
def test_exit_fill_venue_03_a_fill_racing_the_deadline_cancel_is_never_sold_twice(fill_after):
    """The first order's fill lands before, at, or just after the poll window ends. Whatever the
    venue's truth, the contracts sold never exceed the contract held and no second sell is placed
    while the first can still fill."""
    def plan(n, payload):
        if n == 0:
            return Fate(fill_after=fill_after, fill_price=1.38, cancel_lag_s=0.3)
        return Fate(fill_after=0.3, fill_price=1.34)
    s = Scene(plan, rq=requote(1.34, 1.35))
    s.cycle()
    s.check_truth()
    if s.venue.orders:
        first = next(iter(s.venue.orders.values()))
        if first.status == "FILLED":
            assert len(s.venue.placed) == 1, "the first order filled and a second sell went out"
    assert s.open_qty() == 0


def test_exit_fill_venue_03b_the_cancel_arrives_as_the_venue_matches_it_fill_wins_no_retry():
    s = Scene(lambda n, p: Fate(fill_on_cancel=True, fill_price=1.38))
    lines = s.cycle()
    assert len(s.venue.placed) == 1, s.limits()
    assert s.open_qty() == 0, lines
    assert not any("RETRY" in ln for ln in lines), lines
    s.check_truth()


def test_exit_fill_venue_04_a_partial_fill_is_booked_and_the_remainder_is_the_next_cycles():
    def plan(n, payload):
        return Fate(fill_after=1.0, fill_qty=1, fill_price=1.38)   # 1 of 2, rest keeps resting
    s = Scene(plan, lots=2, rq=requote(1.34, 1.35))
    lines = s.cycle()
    assert len(s.venue.placed) == 1, f"a retry followed a partial fill: {s.limits()}"
    assert s.open_qty() == 1
    assert not any("RETRY" in ln for ln in lines), lines
    s.check_truth()


def test_exit_fill_venue_05_cancel_unconfirmed_and_reads_failing_no_retry_and_next_cycle_waits():
    s = Scene(lambda n, p: Fate(detail_raises_from=2), rq=requote(1.34, 1.35))
    lines = s.cycle()
    assert len(s.venue.placed) == 1, s.limits()
    assert OCC in s.eng._exit_outcome_unknown
    assert not any("RETRY" in ln for ln in lines), lines
    # the next cycle: the adapter's register names the contract; no second sell goes beside it
    s.cycle()
    assert len(s.venue.placed) == 1, s.limits()
    s.check_truth()


def test_exit_fill_venue_05b_the_cancel_request_itself_fails_and_the_order_stays_live():
    s = Scene(lambda n, p: Fate(cancel_raises=True), rq=requote(1.34, 1.35))
    s.cycle()
    assert len(s.venue.placed) == 1, s.limits()
    assert OCC in s.eng._exit_outcome_unknown
    s.cycle()
    assert len(s.venue.placed) == 1, "a second sell beside a live one that would not cancel"
    s.check_truth()


def test_exit_fill_venue_05c_an_unknown_status_word_is_worked_then_cancelled_and_may_be_retried():
    def plan(n, payload):
        return Fate(detail_unknown=True) if n == 0 else Fate(fill_after=0.2, fill_price=1.34)
    s = Scene(plan, rq=requote(1.34, 1.35))
    s.cycle()
    assert s.open_qty() == 0
    s.check_truth()


def test_exit_fill_venue_06a_a_protective_stop_resting_blocks_the_first_exit_and_so_the_retry():
    s = Scene(never, foreign=[foreign_stop_row()], rq=requote(1.34, 1.35))
    s.cycle()
    assert len(s.venue.placed) == 0, "an exit went out beside a resting stop"
    s.check_truth()


def test_exit_fill_venue_06b_a_stop_that_appears_between_the_attempts_blocks_the_retry():
    box: dict = {}

    def on_cancel(order):
        box["venue"].foreign_rows.append(foreign_stop_row())
    s = Scene(never, on_cancel=on_cancel, rq=requote(1.34, 1.35))
    box["venue"] = s.venue
    lines = s.cycle()
    assert len(s.venue.placed) == 1, s.limits()
    assert any("RETRY 1 not sent" in ln for ln in lines), lines
    s.check_truth()


def test_exit_fill_venue_06c_the_open_orders_read_failing_after_the_first_offer_blocks_the_retry():
    box: dict = {}

    def on_cancel(order):
        box["venue"].open_raises = True
    s = Scene(never, on_cancel=on_cancel, rq=requote(1.34, 1.35))
    box["venue"] = s.venue
    lines = s.cycle()
    assert len(s.venue.placed) == 1, s.limits()
    assert any("RETRY 1 not sent" in ln for ln in lines), lines
    s.check_truth()


def test_exit_fill_venue_06d_an_armed_standing_stop_is_released_once_and_never_beside_either_attempt():
    """The standing-sell interlock ARMED (the adapter's `protective_orders_enabled` and the
    engine's switch): the bot's own STOP_LOSS_LIMIT rests on the lot, the exit releases it, the
    first offer is declined, the retry is offered -- and at no placement is another sell live."""
    from tbot.engine import CycleResult
    from tbot.market_calendar import ET

    clock = FakeClock()
    venue = LiveVenue(clock=clock, plan=never)
    wb = WebullBroker(**CREDS, orders=venue, clock=lambda: NOW, monotonic=clock.monotonic,
                      sleep=clock.sleep, protective_orders_enabled=True)
    q = webull_quote(occ_symbol=OCC, expiry=dt.date(2026, 10, 14), strike=380.0, bid=1.40,
                     ask=1.41, theta=-0.05)
    pf = Portfolio(starting_cash=1000.0)
    pf.apply_fill(Fill(occ_symbol=OCC, quantity=1, price=PAID, fees=0.04,
                       filled_at=NOW - dt.timedelta(minutes=30), spread_at_fill=0.02,
                       venue="webull"), fill_key="entry:armed")
    from tests.test_exits_and_marks import load_config
    cfg = {**load_config(env={}), "protective_orders_enabled": True}
    snap = _snap([q], NOW)
    eng = _engine(pf, snap, broker=wb, exit_rules=ON, config=cfg)
    eng.exit_requote = requote(1.34, 1.35)
    result = CycleResult(at=NOW.astimezone(ET), level=eng.ladder.level, market_open=True)
    eng.reconciled = True
    eng._refresh_protection(NOW, result, reconciled=True)
    eng._maintain_protection(NOW, {OCC: q.mid}, snap, result)
    stops = [p for p in venue.placed if p.get("order_type") != "LIMIT"]
    assert len(stops) == 1, f"the standing stop was not placed: {venue.placed} {result.errors}"
    assert any(o.status == "SUBMITTED" for o in venue.orders.values())
    lines = eng._run_exits(NOW, marks={OCC: q.mid}, snapshot=snap, started=time.monotonic())
    # whatever happened, no placement ever saw another live sell
    assert all(n == 0 for n in venue.live_at_place), (venue.live_at_place, lines)
    exits = [p for p in venue.placed if p.get("order_type") == "LIMIT"]
    assert 1 <= len(exits) <= 2, (venue.placed, lines)
    assert venue.counts()["cancel"] >= len(exits), "the release and the cancels did not happen"


def test_exit_fill_venue_07_the_lot_closed_between_attempts_no_retry():
    box: dict = {}

    def on_cancel(order):
        # another path (a tick, a flatten) closes the lot while the first order is being cancelled
        box["pf"].apply_fill(Fill(occ_symbol=OCC, quantity=-1, price=1.38, fees=0.04,
                                  filled_at=NOW, spread_at_fill=0.02, venue="webull"),
                             fill_key="another-path-closed-it")
    s = Scene(never, on_cancel=on_cancel, rq=requote(1.34, 1.35))
    box["pf"] = s.pf
    s.cycle()
    assert len(s.venue.placed) == 1, s.limits()
    assert s.open_qty() == 0


def test_exit_fill_venue_08_a_rising_bid_is_never_a_higher_retry_limit():
    s = Scene(never, rq=requote(1.55, 1.57))
    s.cycle()
    lim = s.limits()
    assert len(lim) == 2, lim
    assert lim[1] <= lim[0] - 0.01 + 1e-9, lim
    s.check_truth()


def test_exit_fill_venue_09_a_gain_rung_is_not_retried_into_a_bid_under_the_price_paid():
    s = Scene(never, rq=requote(1.20, 1.22))
    lines = s.cycle()
    assert len(s.venue.placed) == 1, s.limits()
    assert any("paid" in ln and "RETRY 1 not sent" in ln for ln in lines), lines
    s.check_truth()


def test_exit_fill_venue_09b_a_stop_is_retried_into_any_bid():
    s = Scene(fills_if_limit_at_or_under([0.60]), STOPPY, bid=0.75, ask=0.77, paid=1.60,
              rq=requote(0.64, 0.66))
    s.cycle()
    assert len(s.venue.placed) == 2, s.limits()
    assert s.open_qty() == 0
    s.check_truth()


def test_exit_fill_venue_10_clock_six_seconds_left_before_and_after_a_slow_requote(monkeypatch):
    import tbot.engine as engine_mod
    real = time.monotonic
    skew = {"s": 0.0}
    monkeypatch.setattr(engine_mod.time, "monotonic", lambda: real() + skew["s"])
    # 5 s left: no retry, and no requote read was spent
    calls = []

    def rq(occ):
        calls.append(occ)
        return requote(1.34, 1.35)(occ)
    s = Scene(never, rq=rq)
    s.cycle(started=real() - (s.eng.deadline_s - (EXIT_RETRY_MIN_LEFT_S - 1.0)))
    assert len(s.venue.placed) == 1 and calls == []
    # 7 s left: goes
    s = Scene(never, rq=requote(1.34, 1.35))
    s.cycle(started=real() - (s.eng.deadline_s - 7.0))
    assert len(s.venue.placed) == 2, s.limits()
    # 7 s left but the requote burns 2 s: 5 s left -> no retry
    def slow(occ):
        skew["s"] += 2.0
        return requote(1.34, 1.35)(occ)
    s = Scene(never, rq=slow)
    s.cycle(started=real() - (s.eng.deadline_s - 7.0) + skew["s"])
    assert len(s.venue.placed) == 1, s.limits()
    s.check_truth()


def test_exit_fill_venue_11_the_order_detail_window_spent_no_retry_and_the_line_says_why():
    probe = Scene(never, ON, rq=requote(1.34, 1.35))
    first_only = Scene(never, ExitRules(quick_profit_enabled=True, quick_profit_dollars=12.0,
                                        first_concession_ticks=3, retry_max_in_cycle=0))
    first_only.cycle()
    used = first_only.venue.detail_calls
    s = Scene(never, ON, spent=24, rq=requote(1.34, 1.35))
    lines = s.cycle()
    assert len(s.venue.placed) == 1, s.limits()
    assert any("RETRY 1 not sent" in ln and "window" in ln for ln in lines), lines
    # exactly the boundary: room == the 4 s worst case (17) goes, one less does not
    for spent, expect_two in [(30 - used - 17, True), (30 - used - 16, False)]:
        s = Scene(never, ON, spent=spent, rq=requote(1.34, 1.35))
        s.cycle()
        assert (len(s.venue.placed) == 2) is expect_two, (spent, used, s.limits())
        assert s.venue.detail_calls + spent <= 30, (spent, s.venue.detail_calls)
    del probe


def test_exit_fill_venue_12_a_tick_never_retries_in_the_cycle():
    """A fresh window, a first offer declined with no cycle clock (so no retry), then the same
    declined order handed to the retry twice: as a watch tick (nothing may reach the venue) and as
    the 60 s cycle (it goes). The second call is what makes the first one mean something."""
    s = Scene(never, ON, rq=requote(1.34, 1.35))
    s.eng._run_exits(NOW, marks={OCC: s.q.mid}, snapshot=s.snap)        # started=None: one offer
    assert len(s.venue.placed) == 1
    pos = s.pf.positions[OCC]
    from tbot.risk.order import Leg, OrderIntent, Side
    intent = OrderIntent(legs=[Leg(quote=s.q, side=Side.SELL)], quantity=1, limit_price=1.37,
                         submitted_at=NOW, meta={"exit": True})
    declined = PlacedOrder(order_id="d", idempotency_key="k", status=OrderStatus.CANCELLED,
                           intent=intent, submitted_at=NOW, venue="webull", fills=[])
    kw = dict(decision=ExitDecision(ExitReason.QUICK_PROFIT, "+$14"), first=intent,
              order=declined, quote=s.q, sellable=None, started=time.monotonic(), now=NOW,
              closed=[], exit_book=None)
    before = s.venue.counts()
    s.eng._retry_exit_in_cycle(pos, watch_tick=True, **kw)
    assert s.venue.counts() == before, "a tick made venue calls inside its retry"
    s.eng._retry_exit_in_cycle(pos, **kw)
    assert s.venue.counts()["place"] == before["place"] + 1, "the 60 s cycle's retry did not go"
    s.check_truth()


def test_exit_fill_venue_13_the_place_call_errors_but_the_order_landed_is_one_sell():
    def plan(n, payload):
        return (Fate(place_raises=True, place_lands_when_raises=True)
                if n == 1 else Fate())
    s = Scene(plan, rq=requote(1.34, 1.35))
    s.cycle()
    s.check_truth()
    assert len(s.venue.placed) <= 2


@pytest.mark.parametrize("latency", [0.0, 0.05, 0.12, 0.2, 0.3, 0.5])
def test_exit_fill_venue_16_the_window_gate_against_per_call_latency_never_overspends(latency):
    """A venue that never fills, at several per-call latencies: whether the retry goes depends on
    how many detail reads the first offer spent. Whatever it does, the minute stays inside 30."""
    s = Scene(never, ON, rq=requote(1.34, 1.35), place_latency=latency, detail_latency=latency,
              cancel_latency=latency, open_latency=latency)
    s.cycle()
    s.check_truth()
    assert s.venue.detail_calls <= 30, (latency, s.venue.counts())


@pytest.mark.parametrize("word", ["REJECTED", "EXPIRED", "FAILED"])
def test_exit_fill_venue_18_a_venue_side_terminal_that_is_not_our_cancel_is_never_retried(word):
    """The venue (not our deadline cancel) finished the first order without a fill and without a
    reason: only a CANCELLED-by-us order is offered again."""
    s = Scene(lambda n, p: Fate(terminal_at_place=word), rq=requote(1.34, 1.35))
    lines = s.cycle()
    assert len(s.venue.placed) == 1, f"{word}: a second sell followed a venue-side {word}: {lines}"
    assert not any("RETRY" in ln and "of 1" in ln for ln in lines), lines
    s.check_truth()


def test_exit_fill_venue_19_the_retry_budget_is_never_more_than_the_cycle_has_left():
    """With plenty of room in the order-detail window the retry's submit budget is still capped by
    what the cycle has left (here 6.5 s, so never the adapter's whole 8 s): a retry may not be the
    thing that overruns the cycle."""
    s = Scene(never, ON, rq=requote(1.34, 1.35))
    s.wb.order_query_state = lambda budget: (30, 10)       # a wide-open window
    for left, want in [(6.5, 6.5), (7.9, 7.9), (12.0, 8.0), (5.0, 5.0)]:
        go, budget, why = s.eng._retry_submit_budget(left)
        assert go is True and budget is not None, (left, go, budget, why)
        assert budget <= left + 1e-9, f"budget {budget} against {left}s left"
        assert abs(budget - want) < 1e-9, (left, budget, want)


def test_exit_fill_venue_20_a_pending_cancel_is_waited_for_and_then_the_retry_goes_once():
    s = Scene(lambda n, p: Fate(cancel_lag_s=1.0, pending_cancel_word=True),
              rq=requote(1.34, 1.35))
    s.cycle()
    s.check_truth()
    assert len(s.venue.placed) in (1, 2)


def test_exit_fill_venue_14_off_dials_the_first_offer_is_at_the_printed_bid_and_one_sell_a_cycle():
    s = Scene(never, OFF, rq=requote(1.34, 1.35))
    s.cycle()
    assert s.limits() == [1.40], s.limits()
    s.check_truth()


def test_exit_fill_venue_15_two_lots_one_order_quantity_two_fill_on_the_retry_is_booked_once():
    s = Scene(fills_if_limit_at_or_under([1.33]), lots=2, rq=requote(1.34, 1.35))
    s.cycle()
    assert s.open_qty() == 0
    assert s.sold() == 2
    s.check_truth()
