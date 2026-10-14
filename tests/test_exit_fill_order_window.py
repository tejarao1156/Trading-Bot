"""EXIT-FILL against the venue's own order limits: what a sale attempt may cost, and who may retry.

The venue meters its order endpoints (order detail, open orders, history): 30 calls per 60 s on the
sandbox, 2 per 2 s in production, and a call over the limit is a 429, which on an order's poll is an
order whose fate is unknown. HELD-WATCH-B's 5 s tick sells from the same exit function under an
attempt budget (two a minute, one per contract per cycle) and refuses to start unless the
adapter's order-detail window has room for the attempt's worst case. The in-cycle retry spends the
same window, so these tests say how many place / cancel / detail / open-orders calls each kind of
attempt can make, with the REAL adapter against a venue that never fills (the worst case), and that
a tick never retries in-cycle -- the next tick is the retry.

Nothing touches a network: ``WebullBroker`` runs against the scripted venue of
``tests/test_webull_broker.py`` with its fake clock.
"""
from __future__ import annotations

import datetime as dt
import time

import pytest

from tbot.broker.base import Fill, OrderStatus, PlacedOrder
from tbot.broker.webull import SUBMIT_BUDGET_S
from tbot.engine import EXIT_RETRY_BUDGET_MAX_S, EXIT_RETRY_MIN_LEFT_S
from tbot.risk.exits import ExitDecision, ExitReason, ExitRules
from tbot.risk.portfolio import Portfolio
from tests.test_exits_and_marks import NOW, _engine, _snap
from tests.test_webull_broker import FakeVenue, Resp, broker, detail
from tests.test_webull_broker import quote as webull_quote

OCC = "TSLA261014C00380000"
PAID = 1.26


class NeverFillsVenue(FakeVenue):
    """A venue that takes every order and never fills one: each order is SUBMITTED until it is
    cancelled, then CANCELLED. Counts every endpoint the exit path touches."""

    def __init__(self):
        super().__init__(details=[detail("SUBMITTED")])
        self.cancelled_ids: set[str] = set()
        self.open_calls = 0

    def place_order(self, account_id, new_orders, client_combo_order_id=None):
        self.placed.append(new_orders[0])
        return detail("SUBMITTED", order_id=f"WB-{len(self.placed)}")

    def get_order_detail(self, account_id, client_order_id):
        self.detail_calls += 1
        n = max(len(self.placed), 1)
        return (detail("CANCELLED", order_id=f"WB-{n}") if client_order_id in self.cancelled_ids
                else detail("SUBMITTED", order_id=f"WB-{n}"))

    def cancel_order(self, account_id, client_order_id):
        self.cancelled.append(client_order_id)
        self.cancelled_ids.add(client_order_id)
        return Resp({"data": "ok"})

    def list_order_open(self, account_id, pagination_key=None):
        self.open_calls += 1
        return Resp({"data": []})

    def calls(self) -> tuple[int, int, int, int]:
        return len(self.placed), len(self.cancelled), self.detail_calls, self.open_calls


def _scene(rules: ExitRules, *, spent: int = 0):
    """A long lot at the Webull venue, a +$14 printed bid (the 13 Oct case), the real adapter."""
    q = webull_quote(occ_symbol=OCC, expiry=dt.date(2026, 10, 14), strike=380.0,
                     bid=1.40, ask=1.41, theta=-0.05)
    pf = Portfolio(starting_cash=1000.0)
    pf.apply_fill(Fill(occ_symbol=OCC, quantity=1, price=PAID, fees=0.04,
                       filled_at=NOW - dt.timedelta(minutes=30), spread_at_fill=0.02,
                       venue="webull"), fill_key="entry:webull-lot")
    venue = NeverFillsVenue()
    wb = broker(venue)
    for _ in range(spent):                      # detail calls already made this minute
        wb._venue_budget.record("detail")
    eng = _engine(pf, _snap([q], NOW), broker=wb, exit_rules=rules)
    return eng, wb, venue, q, pf


def _cycle(eng, q):
    return eng._run_exits(NOW, marks={OCC: q.mid}, snapshot=_snap([q], NOW),
                          started=time.monotonic())


ON = ExitRules(quick_profit_enabled=True, quick_profit_dollars=12.0,
               first_concession_ticks=3, retry_max_in_cycle=1)
FIRST_ONLY = ExitRules(quick_profit_enabled=True, quick_profit_dollars=12.0,
                       first_concession_ticks=3, retry_max_in_cycle=0)
AS_BEFORE = ExitRules(quick_profit_enabled=True, quick_profit_dollars=12.0)


# ============================================================ what one attempt can make
def test_the_adapters_order_window_arithmetic_is_the_one_the_retry_is_gated_on():
    """``order_query_state(budget)`` is ``(room left, the most one submit of that budget can
    make)``: a poll every 0.35 s until the 2.5 s cancel reserve, the confirming reads and three
    more. A tick (5 s) is 20; the adapter's own ceiling (8 s) is 28; the floor (4 s) is 17."""
    _eng, wb, _venue, _q, _pf = _scene(ON)
    assert wb.order_query_state(5.0) == (30, 20)
    assert wb.order_query_state(SUBMIT_BUDGET_S) == (30, 28)
    assert wb.order_query_state(4.0) == (30, 17)
    assert EXIT_RETRY_BUDGET_MAX_S == SUBMIT_BUDGET_S, "the engine's ceiling drifted from the adapter's"


def test_the_retry_budget_ceiling_is_the_adapters():
    assert EXIT_RETRY_BUDGET_MAX_S == SUBMIT_BUDGET_S == 8.0
    assert EXIT_RETRY_MIN_LEFT_S >= 6.0


def test_the_first_offer_made_more_venue_calls_with_a_concession_than_without():
    """A concession is a PRICE. Every endpoint count of the first attempt -- place, cancel,
    detail, open orders -- is identical with the dial at 3 and at 0, so a tick sale (which is
    only ever a first attempt) costs the venue what it cost before."""
    counts = []
    for rules in (AS_BEFORE, FIRST_ONLY):
        eng, _wb, venue, q, pf = _scene(rules)
        _cycle(eng, q)
        assert pf.positions[OCC].quantity == 1, "the venue never fills: the lot is still held"
        counts.append(venue.calls())
    assert counts[0] == counts[1], counts
    place, cancel, _detail, opens = counts[0]
    assert (place, cancel, opens) == (1, 1, 1)


def test_the_retry_left_a_cycle_with_more_order_calls_than_the_window_holds():
    """A declined first offer and the retry, against a venue that never fills: the whole cycle
    stays inside 30 detail calls (the sandbox window), is exactly two places and two cancels,
    and three open-order reads (the first offer's release, the retry's release and its own
    strict question)."""
    eng, _wb, venue, q, pf = _scene(ON)
    lines = _cycle(eng, q)
    place, cancel, detail_calls, opens = venue.calls()
    assert (place, cancel, opens) == (2, 2, 3), venue.calls()
    assert detail_calls <= 30, f"{detail_calls} order-detail calls in one cycle against 30 a minute"
    assert pf.positions[OCC].quantity == 1
    assert sum(1 for ln in lines if "RETRY 1 of 1" in ln) == 1, lines
    assert venue.placed[0]["limit_price"] != venue.placed[1]["limit_price"]


def test_a_retry_started_with_the_order_detail_window_spent():
    """With only 6 detail calls of the 30 left the smallest retry (17 worst case) does not fit:
    one place, the exit waits for the next cycle, and the line says why. Nothing is asked of a
    venue that would answer 429."""
    eng, _wb, venue, q, pf = _scene(ON, spent=24)
    lines = _cycle(eng, q)
    assert len(venue.placed) == 1, "a second order went out into a spent window"
    assert pf.positions[OCC].quantity == 1
    assert any("RETRY 1 not sent" in ln and "order-detail window has room for" in ln
               for ln in lines), lines


def test_the_retry_was_given_a_whole_eight_seconds_it_could_not_afford():
    """With 18 detail calls left AFTER the first offer the full eight-second retry (28 worst
    case) and the 6 and 5 s ones (22 and 20) do not fit but the 4 s one (17) does: the retry
    goes, with a 4 s submit budget, and the cycle stays inside the window."""
    probe, _wb, probe_venue, q, _pf = _scene(FIRST_ONLY)
    _cycle(probe, q)
    used_by_the_first_offer = probe_venue.detail_calls
    assert 1 <= used_by_the_first_offer <= 20, used_by_the_first_offer
    spent = 30 - used_by_the_first_offer - 18
    eng, wb, venue, q, _pf = _scene(ON, spent=spent)
    _cycle(eng, q)
    assert len(venue.placed) == 2, venue.calls()
    assert wb._cycle_budget_s == pytest.approx(4.0), wb._cycle_budget_s
    assert spent + venue.detail_calls <= 30, "the cycle spent more than the window held"


def test_a_wide_open_window_gave_the_retry_the_adapters_ceiling():
    eng, wb, venue, q, _pf = _scene(ON)
    _cycle(eng, q)
    assert len(venue.placed) == 2
    # Ask the chooser itself. The adapter floors a cycle budget at 4 s and clamps it at 8 s, so a
    # range test on ``wb._cycle_budget_s`` held whatever the chooser returned (a verifier reinstated
    # "the cap is what is left, 8 s never a candidate" and it still passed): with the window wide
    # open the retry gets what the cycle has left, up to the adapter's ceiling and never more.
    wb.order_query_state = lambda budget: (30, 10)
    for left, want in [(6.5, 6.5), (7.9, 7.9), (12.0, EXIT_RETRY_BUDGET_MAX_S), (5.0, 5.0)]:
        go, budget, _why = eng._retry_submit_budget(left)
        assert go, (left, _why)
        assert budget == pytest.approx(want), (left, budget, want)


# ===================================================== a tick never retries in-cycle
def test_a_tick_retried_in_cycle_and_spent_the_attempts_the_watch_budget_counted():
    """A held-position watch tick passes ``watch_tick=True``. Handed a declined first order by a
    real adapter, the retry makes NO place, cancel, detail or open-orders call, and the same call
    from the 60 s cycle makes them: the next tick, five seconds on, is the tick's retry."""
    eng, _wb, venue, q, _pf = _scene(FIRST_ONLY)
    _cycle(eng, q)                                   # the first attempt, declined
    assert venue.calls()[0] == 1
    first = venue.placed[0]
    assert first
    pos = eng.portfolio.positions[OCC]
    from tbot.risk.order import Leg, OrderIntent, Side

    intent = OrderIntent(legs=[Leg(quote=q, side=Side.SELL)], quantity=1, limit_price=1.37,
                         submitted_at=NOW, meta={"exit": True})
    declined = PlacedOrder(order_id="d", idempotency_key="k", status=OrderStatus.CANCELLED,
                           intent=intent, submitted_at=NOW, venue="webull", fills=[])
    kw = dict(decision=ExitDecision(ExitReason.QUICK_PROFIT, "+$14"), first=intent,
              order=declined, quote=q, sellable=None, started=time.monotonic(), now=NOW,
              closed=[], exit_book=None)
    eng.exit_rules = ON
    before = venue.calls()
    eng._retry_exit_in_cycle(pos, watch_tick=True, **kw)
    assert venue.calls() == before, "a tick made venue calls in its retry"
    eng._retry_exit_in_cycle(pos, **kw)
    assert venue.calls()[0] == before[0] + 1, "the 60 s cycle's retry did not go"
