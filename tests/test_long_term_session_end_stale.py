"""LONG-TERM-SESSION-END-STALE (24 Nov 2026): a due ``long_term`` lot with no fresh printed bid is offered for sale off the
last known bid, in the last ten minutes before the close, instead of being carried overnight.

Brief ``docs/audit/research/long-term-session-end-stale-bid-2026-11-24.md`` (local only). What is built: a rung INSIDE the due
branch of ``long_term_exits.decide`` (the branch that today returns a HOLD "no fresh printed bid ... held, and asked again every
cycle"), reached only when the caller passes ``stale_sale_before_end_min`` (default ``None`` = off, so the replays, the nightly
loop, the parameter-candidate test and the manual-verdict line are unchanged). It is a must-fill reason
(``long_term_session_end_stale``), it goes through the SAME ``_run_exits`` loop and the SAME order path as every other exit (no
new order site), and the engine passes the keyword only while ``long_term_session_end_stale_ok`` is exactly True and the profile
is exactly paper.

**The exception, said plainly:** CLAUDE.md says ``long_term`` sells only off a fresh printed bid. This rung strikes a LIMIT from
an old print, because the alternative is a lot carried overnight against the operator's same-day rule. The fill price stays the
venue's. Every test is named after the mistake it prevents. Nothing here claims an edge.
"""
from __future__ import annotations

import ast
import datetime as dt
import logging
import math
import pathlib

import pytest

from tbot.broker.base import OrderStatus, PlacedOrder
from tbot.broker.simulator import SimulatedBroker
from tbot.engine import Engine
from tbot.market_calendar import ET, session_for
from tbot.paper_trading.risk import long_term_exits as lte
from tbot.paper_trading.storage.long_term_log import LongTermLog
from tbot.risk.exits import (
    LONG_TERM_SESSION_END_STALE,
    MUST_FILL_REASONS,
    ExitReason,
    ExitRules,
    exit_concession_ticks,
    exit_limit,
)
from tbot.risk.portfolio import Portfolio
from tests._order_sites import assert_order_sites
from tests.test_long_term_exit_isolation import bought, engine_for, snapshot_of
from tests.test_long_term_same_day import CFG_ON, DAY, EXPIRY, OCC, PAID, at, call, profile
from tests.test_risk_rules import quote

SRC = pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot"
KEY = "long_term_session_end_stale_ok"
LEAD = lte.STALE_SALE_LEAD_MIN
HALF_DAY = dt.date(2026, 11, 27)             # the day after Thanksgiving: a 13:00 close
OLD = 1800.0                                 # seconds: a print from 15:20 seen at 15:50


def stale_call(**kw):
    """``decide`` on the same lot as ``call`` (bought $10.00, same-day rule ON, 20-minute window) with the stale window ON and an
    OLD print: the bid is $10.00 and its age is 30 minutes, unless ``kw`` says otherwise."""
    base = dict(sellable=PAID, printed_bid=PAID, mark=PAID, quote_age_s=OLD, stale_sale_before_end_min=LEAD)
    base.update(kw)
    return call(**base)


def _same_without_the_keyword(**kw):
    base = dict(sellable=PAID, printed_bid=PAID, mark=PAID, quote_age_s=OLD)
    base.update(kw)
    return call(**base)


# ================================================================== the engine, a blind afternoon (the 24 Nov reproduction)
class Spy(SimulatedBroker):
    """The simulated venue that remembers every order it was offered."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.sent: list = []

    def submit(self, intent, key):
        self.sent.append(intent)
        return super().submit(intent, key)

    @property
    def sells(self):
        return [i for i in self.sent if i.meta.get("exit")]


class Declining(Spy):
    """A venue that declines every sell: the order comes back terminal, CANCELLED, with no fill. ``resting`` is what
    ``resting_sell_on_contract`` answers from the start (False: nothing rests, so an offer and an in-cycle retry may go);
    ``resting_after_first`` makes it answer True once one order has been sent (a sell that stays on the book)."""

    def __init__(self, *a, resting=False, resting_after_first=False, **kw):
        super().__init__(*a, **kw)
        self._resting = resting
        self._resting_after_first = resting_after_first

    def resting_sell_on_contract(self, occ):
        return self._resting or (self._resting_after_first and bool(self.sent))

    def submit(self, intent, key):
        self.sent.append(intent)
        n = len(self.sent)
        return PlacedOrder(order_id=f"declined-{n}", idempotency_key=key, status=OrderStatus.CANCELLED, intent=intent,
                           submitted_at=intent.submitted_at, venue=self.venue, fills=[])


def blind_engine(now, *, quoted_at=None, bid=10.00, mark=None, config_extra=None, broker=None, opened=None,
                 rules=None, expiry=EXPIRY):
    """A held ``long_term`` lot bought at $10.00 at 10:00, and a cycle in which the chain read gave nothing: the app's history
    layer hands back the last print (default 15:20). The lot is therefore due from 15:40 and has no fresh price."""
    quoted_at = at(15, 20) if quoted_at is None else quoted_at
    q = quote(occ_symbol=OCC, expiry=expiry, strike=400.0, bid=bid, ask=bid + 0.10, last=bid + 0.05, delta=0.35,
              open_interest=500, quoted_at=quoted_at)
    pf = Portfolio(starting_cash=5000.0)
    opened = at(10, 0) if opened is None else opened
    bought(pf, OCC, PAID, opened)
    lt = LongTermLog(path=None)
    lt.note_entry(opened.astimezone(ET).date(), occ=OCC, filled_at=opened, side="call", qty=1)
    extra = {} if broker is None else {"broker": broker}
    eng = engine_for(pf, snapshot_of(q, at=quoted_at), now=now, config={**CFG_ON, **(config_extra or {})},
                     marks=lambda: {OCC: bid + 0.05 if mark is None else mark},
                     exit_rules=ExitRules(first_concession_ticks=3) if rules is None else rules,
                     fetch_chain=lambda _n: None, held_quotes=lambda occs: {OCC: q},
                     long_term_lot=lambda pos: lt.lot_side(pos) is not None, **extra)
    return eng, pf, q


def _reason(eng: Engine) -> str:
    return eng.last_exit_look.get(OCC, (None, None))[0]


# ============================================================= 1. the mistake: a due lot passed the bell
@pytest.mark.parametrize("hh,mm", [(15, 50), (15, 55), (15, 59)])
def test_a_due_lot_with_no_fresh_bid_was_carried_overnight(hh, mm):
    """The 24 Nov reproduction through the real ``Engine.tick``: no chain this cycle, the last print 15:20, the lot due from
    15:40. Before this rung every cycle from 15:40 to 15:59 held the lot ("asked again every cycle") and it was carried past the
    bell, against the operator's rule that a long_term lot is sold the day it is bought. From 15:50 it is offered for sale."""
    now = at(hh, mm)
    broker = Spy(clock=now)
    eng, pf, q = blind_engine(now, broker=broker)
    eng.tick(now)
    assert _reason(eng) == LONG_TERM_SESSION_END_STALE, eng.last_exit_look
    assert len(broker.sells) == 1, broker.sent
    order = broker.sells[0]
    assert order.meta["reason"] == LONG_TERM_SESSION_END_STALE
    assert order.meta["concession_ticks"] == 6, "a must-fill offer: twice the 3 ticks"
    assert order.meta["printed_bid"] == pytest.approx(10.00)
    assert order.limit_price == pytest.approx(exit_limit(q, "immediate", sellable=10.00, unfilled=0, concession_ticks=6)), (
        "the SAME limit function as every other exit: the old print less six ticks (9.70 on a 10.00 bid)")
    assert order.limit_price < 10.00, "struck UNDER the old print, never at or above it"
    assert not pf.open_positions, "the simulated venue fills a marketable sell at its own bid"


def test_a_lot_with_a_stale_print_was_held_before_the_lead_through_the_engine():
    """15:49 is outside the lead: the due lot is HELD with today's text (the 20-minute window is open, the lead is not)."""
    now = at(15, 49)
    broker = Spy(clock=now)
    eng, pf, _ = blind_engine(now, broker=broker)
    eng.tick(now)
    assert _reason(eng) == str(ExitReason.HOLD) and not broker.sells and pf.open_positions
    detail = eng.last_exit_look[OCC][1]
    assert "same-day sale due" in detail and "no fresh printed bid" in detail, detail


def test_the_close_sale_fired_with_a_fresh_bid_available():
    """A fresh printed bid at 15:55 is sold by the NORMAL rung (``long_term_session_end``), never the stale one."""
    now = at(15, 55)
    broker = Spy(clock=now)
    eng, _pf, _ = blind_engine(now, quoted_at=at(15, 54, 50), broker=broker)
    # this engine still has no chain this cycle, but the history layer's print is 10 s old: fresh
    eng.tick(now)
    assert _reason(eng) == "long_term_session_end", eng.last_exit_look
    assert broker.sells[0].meta["reason"] == "long_term_session_end"
    assert broker.sells[0].meta["concession_ticks"] == 6
    # the decision level agrees, at every age up to the bound and for every minute of the lead
    for age in (0.0, 5.0, 30.0):
        for minute in (50, 55, 59):
            d = stale_call(now=at(15, minute), quote_age_s=age)
            assert d.reason is lte.LongTermExitReason.SESSION_END, (age, minute, d)


def test_the_close_sale_fired_before_the_lead():
    """15:49:59 holds with today's text byte for byte; 15:50:00 sells. The window itself (15:40) is not the lead."""
    held = stale_call(now=at(15, 49, 59))
    assert held.reason is ExitReason.HOLD and not held.should_close, held
    assert held == _same_without_the_keyword(now=at(15, 49, 59)), "the HOLD is today's, byte for byte"
    assert "same-day sale due" in held.detail and "no fresh printed bid" in held.detail
    for hh, mm, ss in ((15, 40, 0), (15, 45, 0), (15, 49, 59), (12, 0, 0)):
        assert stale_call(now=at(hh, mm, ss)).reason is ExitReason.HOLD, (hh, mm, ss)
    sold = stale_call(now=at(15, 50, 0))
    assert sold.reason is lte.LongTermExitReason.SESSION_END_STALE and sold.should_close, sold
    assert sold.urgency == "immediate" and str(sold.reason) == "long_term_session_end_stale"
    assert stale_call(now=at(15, 59, 59)).reason is lte.LongTermExitReason.SESSION_END_STALE
    assert stale_call(now=at(16, 0, 1)).reason is ExitReason.HOLD, "past the bell nothing is due"


def test_the_close_time_was_a_literal_not_the_calendars():
    """Fri 27 Nov 2026 closes at 13:00: the lead starts at 12:50 and a literal 15:50 would have held the lot past a close that
    already happened. The close comes from the exchange calendar, never from a typed time."""
    session = session_for(HALF_DAY)
    assert session is not None and session.close.astimezone(ET).hour == 13
    opened = at(10, 0, day=HALF_DAY)
    window = 20.0                            # the 12:40 flatten on this day
    def at_day(h, m, s=0):
        return at(h, m, s, day=HALF_DAY)
    assert stale_call(now=at_day(12, 49, 59), opened_at=opened, close_before_end_min=window).reason is ExitReason.HOLD
    assert stale_call(now=at_day(12, 50, 0), opened_at=opened,
                      close_before_end_min=window).reason is lte.LongTermExitReason.SESSION_END_STALE
    assert stale_call(now=at_day(15, 50, 0), opened_at=opened, close_before_end_min=window).reason is ExitReason.HOLD, (
        "15:50 on a day that closed at 13:00 is past the close: not due, nothing to sell into")


def test_the_close_sale_used_a_bid_from_yesterday():
    """A print older than today's open, a pre-market print and a print of unknown age are not a price for today."""
    open_ = session_for(dt.date(2026, 11, 18)).open
    now = at(15, 55)
    age_since_open = (now - open_).total_seconds()
    assert stale_call(now=now, quote_age_s=age_since_open - 1.0).reason is lte.LongTermExitReason.SESSION_END_STALE
    assert stale_call(now=now, quote_age_s=age_since_open).reason is lte.LongTermExitReason.SESSION_END_STALE, "AT the open"
    assert stale_call(now=now, quote_age_s=age_since_open + 1.0).reason is ExitReason.HOLD, "a print from before the open"
    assert stale_call(now=now, quote_age_s=age_since_open + 3600.0).reason is ExitReason.HOLD, "the pre-market"
    assert stale_call(now=now, quote_age_s=86400.0 + 3600.0).reason is ExitReason.HOLD, "yesterday"
    for age in (None, math.nan, math.inf, -5.0):
        assert stale_call(now=now, quote_age_s=age).reason is ExitReason.HOLD, f"age {age!r} is not a known age"


@pytest.mark.parametrize("field", ["sellable", "printed_bid"])
@pytest.mark.parametrize("bad", [None, 0.0, -1.0, math.nan, math.inf, -math.inf, True])
def test_the_close_sale_sold_off_a_zero_or_nan_bid(field, bad):
    """A bid that is not a finite positive number is not a print: HOLD, with today's text."""
    d = stale_call(now=at(15, 55), **{field: bad})
    assert d.reason is ExitReason.HOLD and not d.should_close, (field, bad, d)
    assert "same-day sale due" in d.detail


def test_the_close_sale_priced_above_the_corrected_mark():
    """The reference is the LOWER of the printed bid and the corrected bid, so a print that is too high never raises the
    limit: the engine's order is struck from the lower, six ticks under."""
    d = stale_call(now=at(15, 55), printed_bid=10.00, sellable=8.95)
    assert d.reason is lte.LongTermExitReason.SESSION_END_STALE and "$8.95" in d.detail, d
    d2 = stale_call(now=at(15, 55), printed_bid=8.95, sellable=10.00)
    assert d2.reason is lte.LongTermExitReason.SESSION_END_STALE and "$8.95" in d2.detail, d2
    now = at(15, 55)
    broker = Spy(clock=now)
    eng, _pf, q = blind_engine(now, bid=10.00, mark=9.00, broker=broker)       # mark 9.00 less the half spread: 8.95
    eng.tick(now)
    assert len(broker.sells) == 1, broker.sent
    limit = broker.sells[0].limit_price
    assert limit == pytest.approx(exit_limit(q, "immediate", sellable=8.95, unfilled=0, concession_ticks=6)), limit
    assert limit < 8.95, "under the corrected bid, not under the print"


def test_the_close_sale_skipped_the_stop_or_the_target():
    """With the stale window ON, a FRESH bid at +15% is a TARGET and one at -20% is a STOP, each with its own label: the stale rung
    is only the branch of a due lot that has no fresh bid, so it is after both."""
    target = stale_call(now=at(15, 55), mark=11.50, sellable=11.50, printed_bid=11.50, quote_age_s=5.0)
    assert target.reason is lte.LongTermExitReason.TARGET, target
    stop = stale_call(now=at(15, 55), mark=8.00, sellable=8.00, printed_bid=8.00, quote_age_s=5.0)
    assert stop.reason is lte.LongTermExitReason.STOP, stop
    # an OLD print at +15% or -20% is not a target or a stop (both read a fresh bid only): the lot is sold as the stale sale
    for price in (11.50, 8.00, 6.00, 14.00):
        d = stale_call(now=at(15, 55), mark=price, sellable=price, printed_bid=price)
        assert d.reason is lte.LongTermExitReason.SESSION_END_STALE, (price, d)
        assert d.reason not in lte.COOLOFF_AFTER_PROFIT


def test_the_close_sale_did_not_cover_the_event_flatten_or_the_max_hold_holds():
    """The mistake: the event-flatten and max-hold rungs returned their own HOLD on "no fresh printed bid" BEFORE the same-day rung, so an
    earlier-day lot inside a Tesla event lead (or past 45 days) was held past the bell when it had no fresh bid. On 24 Nov 2026 this test pinned
    that limit on purpose (the brief's question 4). His answer of 26 Nov 2026, 20:33:21 ET ("Yes, cover both (Recommended)"), replaced it: at
    15:55, with the lead passed, both lots are offered off the old print under the same-day reason, and the detail says which hold it was."""
    yesterday = at(10, 0, day=dt.date(2026, 11, 17))
    event = dt.date(2026, 11, 20)
    flatten = stale_call(now=at(15, 55), opened_at=yesterday, next_event_date=event)
    assert flatten.reason is lte.LongTermExitReason.SESSION_END_STALE and flatten.should_close, flatten
    assert flatten.urgency == "immediate"
    assert "the event flatten is due (2 day(s) out)" in flatten.detail, flatten.detail
    old = at(10, 0, day=dt.date(2026, 9, 1))
    held = stale_call(now=at(15, 55), opened_at=old)
    assert held.reason is lte.LongTermExitReason.SESSION_END_STALE and held.should_close, held
    assert "the max hold is reached (" in held.detail and "calendar days held)" in held.detail, held.detail


# ============================================================================== the switches, the replays, the callers
def test_the_replay_ran_the_close_sale():
    """``decide`` with no keyword (every caller but the engine: the nightly loop's replay, the intraday replay, the
    parameter-candidate test, the manual-verdict line) never sells off an old print, whatever the clock says."""
    for kw in ({}, {"stale_sale_before_end_min": None}):
        base = dict(now=at(15, 55), entry_price=PAID, mark=PAID, sellable=PAID, opened_at=at(10, 0), expiry=EXPIRY,
                    config={}, next_event_date=None, printed_bid=PAID, quote_age_s=OLD, profile=profile(),
                    close_before_end_min=20.0)
        d = lte.decide(**base, **kw)
        assert d.reason is ExitReason.HOLD and "same-day sale due" in d.detail, d
    tree_hits = []
    for path in sorted(SRC.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Call) and any(k.arg == "stale_sale_before_end_min" for k in node.keywords):
                tree_hits.append((path.relative_to(SRC).as_posix(), node.lineno))
    assert [p for p, _ in tree_hits] == ["engine.py"], (
        f"only the live exit stage may pass the stale window; also passed in {tree_hits}")


def test_the_manual_sale_verdict_line_and_the_candidate_test_never_passed_the_window():
    """Exactly ONE call of ``long_term_exits.decide`` in the engine passes the keyword (the live exit stage); the manual-Sell
    verdict line calls it without (it reports the fresh-only verdict, as before)."""
    tree = ast.parse((SRC / "engine.py").read_text())
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
             and n.func.attr == "decide" and isinstance(n.func.value, ast.Name) and n.func.value.id == "long_term_exits"]
    with_key = [c for c in calls if any(k.arg == "stale_sale_before_end_min" for k in c.keywords)]
    assert len(calls) == 2 and len(with_key) == 1, (len(calls), len(with_key))
    params = (SRC / "learning" / "parameter_candidates.py").read_text()
    assert "stale_sale_before_end_min" not in params


@pytest.mark.parametrize("extra", [
    {KEY: False},                                        # the rollback row
    {KEY: "true"}, {KEY: 1}, {KEY: None}, {KEY: "on"},   # not a boolean: unknown restrains
    {"profile": "prod"}, {"profile": None}, {"profile": "Paper"}, {"profile": "paper "},      # not exactly paper
    {"long_term_same_day_only": False},                  # no same-day rule, no due lot
])
def test_the_close_sale_fired_with_the_switch_off(extra):
    """The engine passes the window only while the key is exactly True AND the profile is exactly ``paper``. Everything else
    keeps today's HOLD (the lot is asked again every cycle)."""
    now = at(15, 55)
    broker = Spy(clock=now)
    eng, pf, _ = blind_engine(now, broker=broker, config_extra=extra)
    eng.tick(now)
    assert not broker.sells and pf.open_positions, (extra, eng.last_exit_look)
    assert _reason(eng) != LONG_TERM_SESSION_END_STALE, extra


def test_the_prod_profile_ran_the_close_sale():
    """A prod profile holds the key at False at every door, so ``load_config`` and ``enforce_profile`` never give the engine a
    True, and an engine handed True by hand with the profile ``prod`` still refuses (the second lock)."""
    from tbot.config import enforce_profile, load_config

    assert load_config(env={"TBOT_PROFILE": "prod"})[KEY] is False
    assert enforce_profile({**load_config(env={}), KEY: True}, {"TBOT_PROFILE": "prod"})[KEY] is False
    now = at(15, 55)
    broker = Spy(clock=now)
    eng, pf, _ = blind_engine(now, broker=broker, config_extra={"profile": "prod", KEY: True})
    assert eng._stale_sale_window_min() is None
    eng.tick(now)
    assert not broker.sells and pf.open_positions


def test_the_paper_engine_asked_for_the_window_only_with_the_two_locks():
    eng, _pf, _ = blind_engine(at(15, 55))
    assert eng._stale_sale_window_min() == LEAD == 10.0
    for extra in ({KEY: False}, {KEY: 1}, {"profile": "prod"}, {"profile": None}):
        e, _p, _q = blind_engine(at(15, 55), config_extra=extra)
        assert e._stale_sale_window_min() is None, extra
    assert lte.stale_sale_before_end_min({KEY: True}) == LEAD
    assert lte.stale_sale_before_end_min({}) is None, "a frozen configuration of an older freeze has no key"
    assert lte.stale_sale_before_end_min(None) is None


def test_a_caller_that_did_not_know_the_close_window_broke():
    """The parameter-candidate call shape (no keyword) and an empty config give today's verdicts; a config with the key present
    does not change what ``decide`` does by itself: the window is an argument, not a read of the config."""
    kw = dict(now=at(15, 55), entry_price=PAID, mark=PAID, sellable=PAID, opened_at=at(10, 0), expiry=EXPIRY,
              next_event_date=None, printed_bid=PAID, quote_age_s=OLD)
    for cfg in ({}, {KEY: True}, {KEY: False}):
        assert lte.decide(**kw, config=cfg, profile=profile(), close_before_end_min=20.0).reason is ExitReason.HOLD, cfg
        assert lte.decide(**kw, config=cfg).reason is ExitReason.HOLD, cfg
    for bad in (0.0, -10.0, math.nan, math.inf, True, "10", 0):
        d = stale_call(now=at(15, 55), stale_sale_before_end_min=bad)
        assert d.reason is ExitReason.HOLD, f"a window of {bad!r} is not a lead"


# ================================================================================ the reason, in every reader of the string
def test_the_close_sale_was_not_a_must_fill():
    """A member of ``MUST_FILL_REASONS`` (its first offer is six ticks under at the shipped three), and the enum's value is the
    constant ``tbot.risk.exits`` declares (the two cannot drift)."""
    assert lte.LongTermExitReason.SESSION_END_STALE.value == LONG_TERM_SESSION_END_STALE == "long_term_session_end_stale"
    assert lte.LongTermExitReason.SESSION_END_STALE in MUST_FILL_REASONS
    assert exit_concession_ticks(lte.LongTermExitReason.SESSION_END_STALE, 3) == 6
    assert exit_concession_ticks(lte.LongTermExitReason.SESSION_END_STALE, 3, attempt=1) == 12
    assert LONG_TERM_SESSION_END_STALE.startswith("long_term_"), "the ledger views find an exit order by the prefix"
    assert "long_term_session_end_stale" not in {r.value for r in ExitReason}, "never a member of the shared enum"


def test_the_close_sale_reached_the_rebuy_sets():
    """Neither a profit sale nor a loss sale by construction (it fires on the calendar): in no re-buy set."""
    from tbot.engine import _ALL_COOLOFF_AFTER_PROFIT, _ALL_COOLOFF_NEEDS_A_GAIN, _ALL_GAIN_REASONS

    r = lte.LongTermExitReason.SESSION_END_STALE
    for s in (lte.COOLOFF_AFTER_PROFIT, lte.COOLOFF_NEEDS_A_GAIN, lte.REBUY_HOLD_ANY_RESULT, _ALL_COOLOFF_AFTER_PROFIT,
              _ALL_COOLOFF_NEEDS_A_GAIN, _ALL_GAIN_REASONS):
        assert r not in s, s


def test_the_enumeration_of_long_term_exit_reasons_missed_the_stale_sale():
    assert {x.name for x in lte.LongTermExitReason} == {
        "TARGET", "STOP", "MAX_HOLD", "EVENT_FLATTEN", "SESSION_END", "PROFIT_FLOOR", "SESSION_END_STALE"}


def test_the_close_sale_hid_the_blocked_opening():
    """The page's alert "A HELD LOT CANNOT BE SOLD NOW" reads the text before the first " | " of a HOLD against four openings.
    The stale decision is a sale, not a HOLD, and its detail carries none of the four phrases; every HOLD that stays is today's."""
    sold = stale_call(now=at(15, 55))
    assert sold.should_close
    for phrase in ("no fresh printed bid", "same-day sale due", "event flatten due", "max-hold reached"):
        assert phrase not in sold.detail, (phrase, sold.detail)
    assert "old print" in sold.detail
    for kw in (dict(now=at(15, 49)), dict(now=at(15, 55), quote_age_s=86400.0 * 2), dict(now=at(15, 55), sellable=None)):
        assert stale_call(**kw) == _same_without_the_keyword(**kw), kw


def test_the_close_sale_said_nothing_about_the_age_or_the_gain():
    """The detail names the old bid, how old it was and what the lot paid, and says the venue fills at its own bid."""
    d = stale_call(now=at(15, 55), printed_bid=10.40, sellable=10.40, mark=10.40, quote_age_s=1800.0)
    assert d.reason is lte.LongTermExitReason.SESSION_END_STALE
    assert "$10.40" in d.detail and "1800 s ago" in d.detail and "+4.0%" in d.detail and "$10.00 paid" in d.detail, d.detail
    assert "15:25" in d.detail, "the clock time of the print (Eastern)"
    assert "venue fills at its own bid" in d.detail


def test_the_close_sale_changed_a_decision_outside_its_window():
    """A differential over times, lots, bids, ages and windows: with the keyword absent and with it present, every verdict
    outside the lead and every verdict with a fresh bid is equal; the keyword only ever turns a due HOLD into the stale sale.

    26 Nov 2026: the HOLD the keyword may turn is now one of three (the same-day sale's, and, for a lot that is due, the event flatten's and the
    max hold's, his answer of 20:33:21 ET). The grid has a max-hold lot (1 Sep) and a profile with the same-day rule OFF, where nothing may flip.
    A completeness check restates the rule on each cell: a flip happens exactly when the base is one of the three HOLDs, the lot is due for the
    same-day sale and ``_stale_close_sale`` gives a sale, and every other cell is equal."""
    times = [at(9, 31), at(12, 0), at(15, 39, 59), at(15, 40), at(15, 49, 59), at(15, 50), at(15, 55), at(15, 59, 59), at(16, 30),
             at(9, 31, day=dt.date(2026, 11, 19)), at(12, 50, day=HALF_DAY), at(15, 50, day=HALF_DAY)]
    opened = [at(10, 0), at(10, 0, day=dt.date(2026, 11, 17)), at(10, 0, day=dt.date(2026, 9, 1)), None]
    bids = [None, 7.9, 8.0, 10.0, 11.5, 12.0, math.nan]
    ages = [None, 0.0, 29.0, 31.0, 600.0, 1800.0, 90000.0]
    heads = {"same-day sale due": None, "event flatten due": "the event flatten is due", "max-hold reached": "the max hold is reached"}
    flips = dict.fromkeys(heads, 0)
    for same_day in (True, False):
        prof = profile(same_day=same_day)
        for now in times:
            for opened_at in opened:
                for bid in bids:
                    for age in ages:
                        for window in (None, 20.0):
                            for event in (None, dt.date(2026, 11, 20)):
                                kw = dict(now=now, entry_price=PAID, mark=PAID if bid is None else bid, sellable=bid,
                                          opened_at=opened_at, expiry=EXPIRY, next_event_date=event, config={},
                                          printed_bid=bid, quote_age_s=age, profile=prof, close_before_end_min=window)
                                a = lte.decide(**kw)
                                b = lte.decide(**kw, stale_sale_before_end_min=LEAD)
                                head = next((h for h in heads if a.reason is ExitReason.HOLD and a.detail.startswith(h)), None)
                                due = lte._same_day_due(prof, now, opened_at, window)
                                sale = (lte._stale_close_sale(now, PAID, bid, bid, age, LEAD, "x")
                                        if head is not None and due is not None else None)
                                if sale is None:
                                    assert (a.reason, a.urgency, a.detail) == (b.reason, b.urgency, b.detail), (kw, a, b)
                                    continue
                                assert b.reason is lte.LongTermExitReason.SESSION_END_STALE and b.should_close, (kw, a, b)
                                assert b.urgency == "immediate", (kw, b)
                                assert same_day, "the same-day rule was off and a lot was sold off an old print"
                                flips[head] += 1
                                minutes = (session_for(now.astimezone(ET).date()).close - now).total_seconds() / 60.0
                                assert 0.0 <= minutes <= LEAD, (kw, minutes)
                                assert age is not None and math.isfinite(age) and age > 30.0, (kw, "a fresh bid was available")
                                if heads[head] is not None:
                                    assert heads[head] in b.detail, (kw, b.detail)
    assert all(n > 0 for n in flips.values()), f"the differential never reached a rung it is about: {flips}"


def test_a_fault_in_the_close_sale_skipped_the_stop(monkeypatch, caplog):
    """The rung reads the calendar: a calendar that cannot answer holds the lot (today's text), never raises out of ``decide``,
    and the target and the stop, decided first, keep their labels."""
    def boom(_day):
        raise RuntimeError("the calendar could not answer")

    monkeypatch.setattr(lte, "session_for", boom)
    with caplog.at_level(logging.ERROR):
        held = stale_call(now=at(15, 55))
        stop = stale_call(now=at(15, 55), mark=7.00, sellable=7.00, printed_bid=7.00, quote_age_s=5.0)
        target = stale_call(now=at(15, 55), mark=12.00, sellable=12.00, printed_bid=12.00, quote_age_s=5.0)
    assert held.reason is ExitReason.HOLD and "same-day rule could not be read" in held.detail, held
    assert stop.reason is lte.LongTermExitReason.STOP and target.reason is lte.LongTermExitReason.TARGET


def test_a_stale_sale_helper_that_raised_held_the_lot_with_todays_text(monkeypatch):
    """A fault in the stale rung's OWN reading (after the same-day rule read fine) is a HOLD with today's text, logged, and
    never an exception out of ``decide``. Two ways: the helper raises, and the calendar answers the same-day rule and then
    fails inside the helper."""
    expected = _same_without_the_keyword(now=at(15, 55))

    def boom(*a, **k):
        raise RuntimeError("boom")

    monkeypatch.setattr(lte, "_stale_close_sale", boom)
    assert stale_call(now=at(15, 55)) == expected
    monkeypatch.undo()
    real = lte.session_for
    calls = []

    def second_call_fails(day):
        calls.append(day)
        if len(calls) >= 2:
            raise RuntimeError("the calendar failed on its second read")
        return real(day)

    monkeypatch.setattr(lte, "session_for", second_call_fails)
    got = stale_call(now=at(15, 55))
    assert len(calls) >= 2, "the stale rung did not read the calendar a second time"
    assert got.reason is ExitReason.HOLD and "same-day sale due" in got.detail, got


# ============================================ 26 Nov 2026: the close sale also covers the event-flatten and max-hold holds
EARLIER = at(10, 0, day=dt.date(2026, 11, 17))
EVENT = dt.date(2026, 11, 20)                  # two days after the test day 18 Nov: inside the 3-day event lead
OLD_LOT = at(10, 0, day=dt.date(2026, 9, 1))   # 78 days held on 18 Nov: past the 45-day ceiling
HOLD_WORDS = ("no fresh printed bid", "same-day sale due", "event flatten due", "max-hold reached")


def hold_probe(now, *, opened, event, extra=None, quoted_at=None, broker=None):
    """One cycle through the real ``Engine.tick``; the lot is bought at ``opened`` and the engine reads ``event`` as the next Tesla date.
    Returns ``(orders, exit look, lot still open)``."""
    broker = Spy(clock=now) if broker is None else broker
    eng, pf, _q = blind_engine(now, broker=broker, opened=opened, config_extra=extra, quoted_at=quoted_at)
    if event is not None:
        eng._next_tesla_event_date = lambda _now: event      # an instance attribute: the engine calls self._next_tesla_event_date(now)
    eng.tick(now)
    return list(broker.sells), eng.last_exit_look.get(OCC), bool(pf.open_positions)


@pytest.mark.parametrize("hh,mm", [(15, 50), (15, 55), (15, 59)])
def test_an_earlier_day_lot_inside_the_event_lead_was_held_past_the_bell_with_no_fresh_bid(hh, mm):
    """Through the real engine: a lot bought on 17 Nov, a Tesla date two days out, no chain this cycle and the last print at 15:20. The event flatten
    returned its own HOLD for want of a fresh bid, so the lot passed the bell. From 15:50 it is offered under the same-day reason, as a must-fill
    offer: six ticks under the 10.00 print, limit 9.70, and the simulated venue fills it."""
    sells, _look, still_open = hold_probe(at(hh, mm), opened=EARLIER, event=EVENT)
    assert len(sells) == 1 and not still_open, sells
    order = sells[0]
    assert order.meta["reason"] == LONG_TERM_SESSION_END_STALE, order.meta
    assert order.meta["concession_ticks"] == 6 and order.limit_price == pytest.approx(9.70), (order.meta, order.limit_price)
    assert order.limit_price < 10.00


def test_an_earlier_day_lot_was_held_before_the_lead_inside_the_event_lead():
    """15:49 is before the lead: the event flatten's HOLD stays, byte for byte, with the words the page reads."""
    sells, look, still_open = hold_probe(at(15, 49), opened=EARLIER, event=EVENT)
    assert not sells and still_open
    assert look[0] == str(ExitReason.HOLD) and look[1].startswith("event flatten due (2 day(s) out) but no fresh printed bid"), look


def test_a_lot_past_the_max_hold_ceiling_was_held_past_the_bell_with_no_fresh_bid():
    sells, _look, still_open = hold_probe(at(15, 55), opened=OLD_LOT, event=None)
    assert [o.meta["reason"] for o in sells] == [LONG_TERM_SESSION_END_STALE] and not still_open, sells
    assert sells[0].meta["concession_ticks"] == 6 and sells[0].limit_price == pytest.approx(9.70)
    sells, look, still_open = hold_probe(at(15, 45), opened=OLD_LOT, event=None)
    assert not sells and still_open and look[1].startswith("max-hold reached ("), look


@pytest.mark.parametrize("extra", [{"long_term_same_day_only": False}, {KEY: False}, {"profile": "prod"}])
@pytest.mark.parametrize("lot,event", [("event", EVENT), ("maxhold", None)])
def test_the_close_sale_for_a_hold_ran_with_the_same_day_sale_off(extra, lot, event):
    """The engine with the same-day rule OFF (its own rollback), the stale key OFF, or a prod profile: held, with today's text, no order.
    With the same-day rule off nothing is ever due, so a hold must not borrow the close sale (the Option 2 the brief rejected)."""
    opened = EARLIER if lot == "event" else OLD_LOT
    sells, look, still_open = hold_probe(at(15, 55), opened=opened, event=event, extra=extra)
    assert not sells and still_open, (extra, look)
    assert look[0] == str(ExitReason.HOLD) and look[1].split(" but ")[0] in (
        "event flatten due (2 day(s) out)", f"max-hold reached ({(at(15, 55) - opened).total_seconds() / 86400.0:.1f} days)"), look


def test_the_close_sale_for_a_hold_ran_with_the_same_day_sale_off_at_decision_level():
    off = profile(same_day=False)
    for opened, event, head in ((EARLIER, EVENT, "event flatten due"), (OLD_LOT, None, "max-hold reached")):
        d = stale_call(now=at(15, 55), opened_at=opened, next_event_date=event, profile=off)
        assert d.reason is ExitReason.HOLD and d.detail.startswith(head) and not d.should_close, d


def test_the_close_sale_for_a_hold_ran_without_the_lead(monkeypatch):
    """The replays, the nightly loop, the parameter-candidate test and the manual-Sell verdict line call ``decide`` with no lead: both holds keep today's
    text at 15:55 whatever the print, and the hold branches do not even read the calendar for them (the helper returns before the same-day reading)."""
    reads = []
    real = lte.session_for
    monkeypatch.setattr(lte, "session_for", lambda day: reads.append(day) or real(day))
    held = call(now=at(15, 55), next_event_date=EVENT, sellable=PAID, printed_bid=PAID, mark=PAID, quote_age_s=OLD)
    assert held.reason is ExitReason.HOLD and held.detail.startswith("event flatten due"), held
    assert reads == [], "a caller that passed no lead had the calendar read for the event flatten's hold"
    monkeypatch.undo()
    for kw in ({}, {"stale_sale_before_end_min": None}):
        for opened, event, head in ((EARLIER, EVENT, "event flatten due"), (OLD_LOT, None, "max-hold reached")):
            base = dict(now=at(15, 55), entry_price=PAID, mark=PAID, sellable=PAID, opened_at=opened, expiry=EXPIRY, config={},
                        next_event_date=event, printed_bid=PAID, quote_age_s=OLD, profile=profile(), close_before_end_min=20.0)
            d = lte.decide(**base, **kw)
            assert d.reason is ExitReason.HOLD and d.detail.startswith(head) and "no fresh printed bid" in d.detail, d
    for bad in (0.0, -10.0, math.nan, math.inf, True, "10", 0):
        d = stale_call(now=at(15, 55), opened_at=EARLIER, next_event_date=EVENT, stale_sale_before_end_min=bad)
        assert d.reason is ExitReason.HOLD, f"a lead of {bad!r} is not a lead"


def test_the_close_sale_for_a_hold_pre_empted_a_fresh_bid_flatten():
    """A FRESH bid in the lead is still the event flatten (three ticks under, not a must-fill reason), or the max hold: never the stale reason."""
    event = stale_call(now=at(15, 55), opened_at=EARLIER, next_event_date=EVENT, quote_age_s=10.0)
    assert event.reason is lte.LongTermExitReason.EVENT_FLATTEN, event
    maxhold = stale_call(now=at(15, 55), opened_at=OLD_LOT, quote_age_s=10.0)
    assert maxhold.reason is lte.LongTermExitReason.MAX_HOLD, maxhold
    sells, _look, _open = hold_probe(at(15, 55), opened=EARLIER, event=EVENT, quoted_at=at(15, 54, 50))
    assert [o.meta["reason"] for o in sells] == ["long_term_event_flatten"] and sells[0].meta["concession_ticks"] == 3, sells


def test_the_close_sale_for_a_hold_used_a_print_from_yesterday():
    open_ = session_for(dt.date(2026, 11, 18)).open
    now = at(15, 55)
    since_open = (now - open_).total_seconds()
    for opened, event in ((EARLIER, EVENT), (OLD_LOT, None)):
        assert stale_call(now=now, opened_at=opened, next_event_date=event,
                          quote_age_s=since_open).reason is lte.LongTermExitReason.SESSION_END_STALE
        for age in (since_open + 1.0, 86400.0 * 2, None, math.nan, math.inf, -5.0):
            d = stale_call(now=now, opened_at=opened, next_event_date=event, quote_age_s=age)
            assert d.reason is ExitReason.HOLD and not d.should_close, (opened, age, d)
        for field in ("sellable", "printed_bid"):
            for bad in (None, 0.0, -1.0, math.nan, True):
                d = stale_call(now=now, opened_at=opened, next_event_date=event, **{field: bad})
                assert d.reason is ExitReason.HOLD, (field, bad, d)


@pytest.mark.parametrize("exc", [RuntimeError, TypeError, ValueError, KeyError, AttributeError, OSError, OverflowError, ZeroDivisionError])
def test_a_fault_in_the_close_sale_for_a_hold_raised_out_of_decide(monkeypatch, caplog, exc):
    """``_stale_close_sale`` raising, and the calendar failing on its second read: each is a HOLD with today's text, logged at ERROR, and no exception
    out of ``decide`` (a raise there would skip the lot's whole exit check for the cycle)."""
    for opened, event, head in ((EARLIER, EVENT, "event flatten due"), (OLD_LOT, None, "max-hold reached")):
        expected = _same_without_the_keyword(now=at(15, 55), opened_at=opened, next_event_date=event)
        assert expected.detail.startswith(head)

        def boom(*a, **k):
            raise exc("boom")

        monkeypatch.setattr(lte, "_stale_close_sale", boom)
        with caplog.at_level(logging.ERROR):
            got = stale_call(now=at(15, 55), opened_at=opened, next_event_date=event)
        assert got == expected, got
        assert any("event flatten or the max hold holds" in r.getMessage() for r in caplog.records), [r.getMessage()[:80] for r in caplog.records]
        monkeypatch.undo()
        caplog.clear()
        real = lte.session_for
        calls = []

        def calendar_fails(day, _real=real, _calls=calls):
            _calls.append(day)
            raise exc("the calendar could not answer")

        # An earlier-day lot is due without the calendar (``_same_day_due`` answers from the Eastern dates), so the only read is the close sale's own
        # (the helper's fault path); a lot due by the window reads it twice (the rung's own reading, tested through ``test_a_stale_sale_helper_that_raised...``).
        monkeypatch.setattr(lte, "session_for", calendar_fails)
        got = stale_call(now=at(15, 55), opened_at=opened, next_event_date=event)
        assert len(calls) >= 1 and got.reason is ExitReason.HOLD and got.detail.startswith(head), (calls, got)
        monkeypatch.undo()


def test_the_close_sale_for_a_hold_did_not_say_which_hold():
    """The detail names the hold, and carries none of the four openings the page reads as "cannot be sold"."""
    flatten = stale_call(now=at(15, 55), opened_at=EARLIER, next_event_date=EVENT)
    held = stale_call(now=at(15, 55), opened_at=OLD_LOT)
    assert "the event flatten is due (2 day(s) out)" in flatten.detail and "the max hold is reached (" in held.detail
    assert "event flatten" not in held.detail and "max hold" not in flatten.detail
    for sold in (flatten, held):
        assert sold.detail.startswith("same-day sale on an old print: the lot opened on "), sold.detail
        assert "an earlier Eastern day than 2026-11-18" in sold.detail
        for phrase in HOLD_WORDS:
            assert phrase not in sold.detail, (phrase, sold.detail)
        assert "$10.00 was seen 1800 s ago" in sold.detail and "+0.0% of the $10.00 paid" in sold.detail
    # a lot opened today in the lead (the same-day rule's own window) says the window, and the hold it was in
    today = stale_call(now=at(15, 55), next_event_date=EVENT, profile=profile())
    assert today.reason is lte.LongTermExitReason.SESSION_END_STALE and "5 minute(s) to the close" in today.detail
    assert "the event flatten is due (2 day(s) out)" in today.detail


def test_the_close_sale_for_a_hold_was_not_logged_once_a_lot_and_day(caplog):
    now = at(15, 50)
    broker = Declining(clock=now)
    eng, _pf, _ = blind_engine(now, broker=broker, opened=EARLIER)
    eng._next_tesla_event_date = lambda _now: EVENT
    with caplog.at_level(logging.ERROR, logger="tbot.engine"):
        eng.tick(now)
        eng.tick(at(15, 51))
        eng.tick(at(15, 52))
    lines = [r.getMessage() for r in caplog.records if "OLD print" in r.getMessage()]
    assert len(lines) == 1 and OCC in lines[0] and "same day" in lines[0] and "the event flatten is due" in lines[0], lines
    assert len(broker.sells) >= 3, "the venue declined every offer: each cycle offers again"


def test_the_exit_decision_lost_a_statement_or_reordered_two():
    """``decide`` is the money path. With the two new pairs (the call of ``_stale_sale_for_a_hold`` and the ``if stale is not None: return stale`` after it, in
    rung 3 and rung 4) taken out, its statements are the statements of ``1590431c`` in the same order, so nothing else of it moved: not the
    expiry check, not the unpriceable check, not the target, the stop, rung 7 or the profit floor, and not the HOLD texts of the two rungs."""
    fixture = pathlib.Path(__file__).resolve().parent / "fixtures" / "long_term_decide_body_1590431c.txt"
    old = ast.parse("def _f():\n" + fixture.read_text()).body[0].body
    assert len(old) == 18, "the fixture is not the 18 statements of the body at 1590431c"

    stop_test = ast.dump(ast.parse("_reached_stop(gain_fraction, prof.stop_fraction)").body[0].value)
    pending_test = ast.dump(ast.parse("pending_stop is not None").body[0].value)

    class _Strip(ast.NodeTransformer):
        pairs = 0
        second_reading = 0      # 27 Nov 2026 (LONG-TERM-STOP-2READINGS): the three places that rule changed, counted so that a fourth cannot hide

        def _strip(self, stmts):
            out, i = [], 0
            while i < len(stmts):
                node = stmts[i]
                nxt = stmts[i + 1] if i + 1 < len(stmts) else None
                # (a) the initialiser of the pending-stop text, (b) the pending HOLD return after the floor rung: taken out;
                # (c) the stop rung: its body is rebuilt to the old single return from the `head` it now names (the plain path of the new body is that return).
                if (isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.target.id == "pending_stop"
                        and isinstance(node.value, ast.Constant) and node.value.value is None):
                    _Strip.second_reading += 1
                    i += 1
                    continue
                if isinstance(node, ast.If) and ast.dump(node.test) == pending_test and len(node.body) == 1 and isinstance(node.body[0], ast.Return) \
                        and not node.orelse:
                    _Strip.second_reading += 1
                    i += 1
                    continue
                if (isinstance(node, ast.If) and ast.dump(node.test) == stop_test and node.body and isinstance(node.body[0], ast.Assign)
                        and isinstance(node.body[0].targets[0], ast.Name) and node.body[0].targets[0].id == "head"):
                    plain = ast.parse("ExitDecision(LongTermExitReason.STOP, __head__, urgency='immediate')").body[0].value
                    plain.args[1] = node.body[0].value
                    node.body = [ast.Return(value=plain)]
                    _Strip.second_reading += 1
                if (isinstance(node, ast.Assign) and isinstance(node.value, ast.Call)
                        and isinstance(node.value.func, ast.Name) and node.value.func.id == "_stale_sale_for_a_hold"
                        and isinstance(nxt, ast.If) and ast.dump(nxt.test) == ast.dump(ast.parse("stale is not None").body[0].value)
                        and len(nxt.body) == 1 and isinstance(nxt.body[0], ast.Return) and ast.dump(nxt.body[0].value) == ast.dump(ast.Name("stale", ast.Load()))
                        and not nxt.orelse):
                    _Strip.pairs += 1
                    i += 2
                    continue
                out.append(self.visit(node))
                i += 1
            return out

        def generic_visit(self, node):
            for field, value in ast.iter_fields(node):
                if isinstance(value, list) and value and isinstance(value[0], ast.stmt):
                    setattr(node, field, self._strip(value))
                elif isinstance(value, list):
                    setattr(node, field, [self.visit(v) if isinstance(v, ast.AST) else v for v in value])
                elif isinstance(value, ast.AST):
                    setattr(node, field, self.visit(value))
            return node

    tree = ast.parse(pathlib.Path(lte.__file__).read_text())
    func = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "decide")
    body = func.body[1:] if (isinstance(func.body[0], ast.Expr) and isinstance(func.body[0].value, ast.Constant)) else func.body
    func.body = body
    _Strip().visit(func)
    assert _Strip.pairs == 2, f"expected the call and its return in rung 3 and in rung 4 (2 pairs), found {_Strip.pairs}"
    assert _Strip.second_reading == 3, f"expected the initialiser, the stop rung and the pending HOLD (3 places), found {_Strip.second_reading}"
    assert [ast.dump(n) for n in func.body] == [ast.dump(n) for n in old], "decide lost a statement or reordered two"


def test_the_close_sale_for_a_hold_moved_another_decision_through_the_engine(monkeypatch):
    """The engine differential: a grid of scenes through the real ``Engine.tick``, each run twice, once as built and once with the helper patched to
    ``None`` (by the AST pin above that is the code of ``1590431c``). Orders, the exit look, the open lots and the cycle's errors are equal everywhere
    except the scenes the rule is about, which an independent restatement of the rule names: the paper default, the last ten minutes, an old print
    of today, and a lot that the event flatten (inside the lead, not exempt) or the max hold would hold."""
    clocks = [at(15, 39), at(15, 49, 59), at(15, 50), at(15, 55), at(15, 59, 59), at(16, 5)]
    lots = [("today", at(10, 0)), ("earlier", EARLIER), ("maxhold", OLD_LOT)]
    prints = ["fresh", "old", "yesterday"]
    configs = [("default", {}), ("row false", {KEY: False}), ("prod", {"profile": "prod"}),
               ("same day off", {"long_term_same_day_only": False}), ("blackout full", {"earnings_blackout_mode": "full"})]
    flipped = {"event": 0, "maxhold": 0}
    real = getattr(lte, "_stale_sale_for_a_hold", None)

    def scene(now, opened, event, quoted, extra, patched):
        monkeypatch.setattr(lte, "_stale_sale_for_a_hold", (lambda *a, **k: None) if patched else real, raising=False)
        broker = Spy(clock=now)
        eng, pf, _q = blind_engine(now, broker=broker, opened=opened, config_extra=extra, quoted_at=quoted)
        if event is not None:
            eng._next_tesla_event_date = lambda _now: event
        result = eng.tick(now)
        orders = [(o.meta.get("reason"), round(o.limit_price, 4), o.meta.get("concession_ticks"), o.meta.get("retry_in_cycle"))
                  for o in broker.sells]
        return orders, eng.last_exit_look.get(OCC), tuple(sorted(p.occ_symbol for p in pf.open_positions)), tuple(result.errors)

    for now in clocks:
        quoted = {"fresh": now - dt.timedelta(seconds=5), "old": at(15, 20), "yesterday": at(15, 55, day=dt.date(2026, 11, 17))}
        for lot_name, opened in lots:
            for event in (None, EVENT):
                for kind in prints:
                    for cfg_name, extra in configs:
                        new = scene(now, opened, event, quoted[kind], extra, patched=False)
                        base = scene(now, opened, event, quoted[kind], extra, patched=True)
                        in_lead = 0.0 <= (session_for(now.astimezone(ET).date()).close - now).total_seconds() / 60.0 <= LEAD
                        event_hold = (event is not None and (lot_name != "today" or cfg_name == "blackout full"))
                        maxhold_hold = lot_name == "maxhold"
                        expected_flip = (cfg_name in ("default", "blackout full") and in_lead and kind == "old"
                                         and (event_hold or maxhold_hold))
                        if not expected_flip:
                            assert new == base, (now, lot_name, event, kind, cfg_name, new, base)
                            continue
                        assert [o[0] for o in new[0]] and {o[0] for o in new[0]} == {LONG_TERM_SESSION_END_STALE}, (now, lot_name, event, cfg_name, new)
                        assert not base[0] and base[2], (now, lot_name, event, cfg_name, base)
                        flipped["event" if event_hold else "maxhold"] += 1
    assert flipped["event"] > 0 and flipped["maxhold"] > 0, f"the grid never reached a case it is about: {flipped}"


# ======================================================================================== the order path, unchanged
def test_the_close_sale_added_an_order_site():
    """Money-path guard: ``broker.submit(`` appears 3 times and ``OrderIntent(`` 2 in the engine, 0 and 4 in the app, exactly
    as on the wave-5 base (``20529576``). The stale sale is a reason on the SAME exit loop."""
    engine = (SRC / "engine.py").read_text()
    app = (SRC / "app.py").read_text()
    # G0a of the 5 Dec 2026 removal (plan R-F (1)): the order sites are a SITE pin (tests/_order_sites.py), true on every tree of the removal and on the rollback tree
    assert_order_sites(engine, app)
    for name in ("paper_trading/risk/long_term_exits.py", "risk/exits.py", "config.py"):
        text = (SRC / name).read_text()
        assert "broker.submit(" not in text and "OrderIntent(" not in text, name


def test_two_orders_went_out_for_one_lot():
    """A venue that declines: one live order at a time. Inside a cycle the retry is offered only after the first came back
    terminal and nothing rests on the contract, and its limit is strictly lower; the next cycle's first offer is lower than the
    last cycle's first (the ladder deepens). With a sell still resting there is no second offer at all."""
    now = at(15, 50)
    broker = Declining(clock=now)
    eng, pf, _ = blind_engine(now, broker=broker, rules=ExitRules(first_concession_ticks=3, retry_max_in_cycle=1))
    eng.tick(now)
    first_cycle = [i.limit_price for i in broker.sells]
    assert len(first_cycle) == 2 and first_cycle[1] < first_cycle[0], first_cycle
    assert pf.open_positions, "declined: the lot is still held, and asked again next cycle"
    eng.tick(at(15, 51))
    second_cycle = [i.limit_price for i in broker.sells][2:]
    assert len(second_cycle) == 2 and second_cycle[0] < first_cycle[0] and second_cycle[1] < second_cycle[0], (
        first_cycle, second_cycle)
    assert {i.meta["reason"] for i in broker.sells} == {LONG_TERM_SESSION_END_STALE}
    keys = [i.meta.get("retry_in_cycle") for i in broker.sells]
    assert keys == [None, 1, None, 1], keys
    # a sell that already rests on the contract: no offer at all (never a second sell beside a live one)
    resting = Declining(clock=now, resting=True)
    eng, pf, _ = blind_engine(now, broker=resting, rules=ExitRules(first_concession_ticks=3, retry_max_in_cycle=1))
    eng.tick(now)
    assert not resting.sells and pf.open_positions, [i.limit_price for i in resting.sells]
    # a sell that is left on the book by the first offer: exactly one offer, the retry is refused
    stays = Declining(clock=now, resting_after_first=True)
    eng, pf, _ = blind_engine(now, broker=stays, rules=ExitRules(first_concession_ticks=3, retry_max_in_cycle=1))
    eng.tick(now)
    assert len(stays.sells) == 1, [i.limit_price for i in stays.sells]


def test_a_restart_inside_the_close_window_lost_the_sale():
    """The rung is stateless (a function of the clock, the lot and the quote): a NEW engine, built at 15:55 with the lot
    rebuilt from the ledger and no memory of any earlier cycle (the first cycle after a restart), sells the lot."""
    now = at(15, 55)
    broker = Spy(clock=now)
    eng, pf, _ = blind_engine(now, broker=broker)
    assert eng._profit_floor_peaks == {} and eng._unfilled_exit_cycles == {}
    eng.tick(now)
    assert [i.meta["reason"] for i in broker.sells] == [LONG_TERM_SESSION_END_STALE]
    assert not pf.open_positions


def test_the_close_sale_was_logged_once_a_lot_and_day(caplog):
    """One ERROR line the first time the rung fires for a lot on an Eastern day, and none for the next cycle's offers: the
    operator reads one line, the order meta and the exit line carry every attempt."""
    now = at(15, 50)
    broker = Declining(clock=now)
    eng, _pf, _ = blind_engine(now, broker=broker)
    with caplog.at_level(logging.ERROR, logger="tbot.engine"):
        eng.tick(now)
        eng.tick(at(15, 51))
        eng.tick(at(15, 52))
    lines = [r.getMessage() for r in caplog.records if "OLD print" in r.getMessage()]
    assert len(lines) == 1, lines
    assert OCC in lines[0] and "$10.00" in lines[0] and "same day" in lines[0], lines[0]


def test_the_close_sale_said_it_sent_an_order_in_a_dry_run(caplog):
    """A dry run sends nothing: the ERROR line says the lot "is due to be offered" and that the exit loop's own checks (a dry run among them)
    still apply, never "is offered for sale"."""
    now = at(15, 50)
    broker = Spy(clock=now)
    eng, pf, _ = blind_engine(now, broker=broker)
    eng.dry_run = True
    with caplog.at_level(logging.ERROR, logger="tbot.engine"):
        eng.tick(now)
    assert not broker.sells and pf.open_positions, "a dry run sent an order"
    lines = [r.getMessage() for r in caplog.records if "OLD print" in r.getMessage()]
    assert len(lines) == 1 and "is due to be offered" in lines[0] and "is offered for sale" not in lines[0], lines
    assert "a dry run" in lines[0] and "the exit loop's own checks still apply" in lines[0], lines


@pytest.mark.parametrize("how", ["a sell already rests on the contract", "an earlier exit's outcome is unknown"])
def test_the_close_sale_logged_an_offer_the_exit_loop_never_sent(how, caplog):
    """The ERROR line is written right after ``decide``, BEFORE the exit loop's own interlocks (a resting sell, an unknown earlier order, the
    venue and dry-run checks), and once per lot and day. With a resting sell or an unresolved exit it sent 0 orders and still said "is offered for
    sale". It now says "is due to be offered" and that those checks still apply; a later cycle that does send writes no second line, and the
    first one was true."""
    now = at(15, 50)
    broker = Declining(clock=now, resting=True)
    eng, pf, _ = blind_engine(now, broker=broker)
    if how.startswith("an earlier"):
        eng._exit_outcome_unknown.add(OCC)
    with caplog.at_level(logging.ERROR, logger="tbot.engine"):
        eng.tick(now)
    assert not broker.sells and pf.open_positions, (how, "the interlock should have sent nothing")
    lines = [r.getMessage() for r in caplog.records if "OLD print" in r.getMessage()]
    assert len(lines) == 1, lines
    assert "is due to be offered" in lines[0] and "is offered for sale" not in lines[0], lines[0]
    assert "a sell resting on the contract" in lines[0] and "an earlier order whose outcome is unknown" in lines[0], lines[0]


def test_a_healthy_lot_was_logged_as_an_old_print_sale(caplog):
    """Mutant S07: with the guard ``decision.reason is SESSION_END_STALE`` replaced by ``True`` the engine wrote "OLD print ... offered for
    sale" for EVERY healthy long_term lot. A normal cycle (a fresh bid inside the band, a HOLD), a due lot sold on a FRESH bid and a due lot
    held before the lead write no such line; the rung's own sale writes exactly one."""
    with caplog.at_level(logging.ERROR, logger="tbot.engine"):
        for hh, mm, quoted in ((12, 0, at(11, 59, 50)), (15, 55, at(15, 54, 50)), (15, 45, at(15, 20))):
            now = at(hh, mm)
            broker = Spy(clock=now)
            eng, _pf, _ = blind_engine(now, broker=broker, quoted_at=quoted)
            eng.tick(now)
    assert not [r for r in caplog.records if "OLD print" in r.getMessage()], [r.getMessage()[:90] for r in caplog.records]
    caplog.clear()
    with caplog.at_level(logging.ERROR, logger="tbot.engine"):
        now = at(15, 50)
        eng, _pf, _ = blind_engine(now, broker=Spy(clock=now))
        eng.tick(now)
    assert len([r for r in caplog.records if "OLD print" in r.getMessage()]) == 1


OCC2 = "TSLA261218C00410000"


def two_lot_engine(now, broker):
    """Two held long_term lots bought at $10.00 at 10:00, two contracts, no chain this cycle and both last printed at 15:20."""
    quoted_at = at(15, 20)
    quotes = {occ: quote(occ_symbol=occ, expiry=EXPIRY, strike=strike, bid=10.00, ask=10.10, last=10.05, delta=0.35,
                         open_interest=500, quoted_at=quoted_at) for occ, strike in ((OCC, 400.0), (OCC2, 410.0))}
    pf = Portfolio(starting_cash=9000.0)
    lt = LongTermLog(path=None)
    for occ in quotes:
        bought(pf, occ, PAID, at(10, 0))
        lt.note_entry(DAY, occ=occ, filled_at=at(10, 0), side="call", qty=1)
    eng = engine_for(pf, snapshot_of(*quotes.values(), at=quoted_at), now=now, config=dict(CFG_ON), broker=broker,
                     marks=lambda: {occ: 10.05 for occ in quotes}, exit_rules=ExitRules(first_concession_ticks=3),
                     fetch_chain=lambda _n: None, held_quotes=lambda occs: dict(quotes),
                     long_term_lot=lambda pos: lt.lot_side(pos) is not None)
    return eng, pf


def test_a_second_lot_was_swallowed_by_the_once_a_day_error_key(caplog):
    """Mutant S03: with the once-a-day key swapped to the DAY alone, the first lot's line hid every other lot's. Two lots due on one cycle each get
    their own line, naming their own contract, and neither is written twice by the next cycle."""
    now = at(15, 50)
    broker = Declining(clock=now)
    eng, _pf = two_lot_engine(now, broker)
    with caplog.at_level(logging.ERROR, logger="tbot.engine"):
        eng.tick(now)
        eng.tick(at(15, 51))
    lines = [r.getMessage() for r in caplog.records if "OLD print" in r.getMessage()]
    assert len(lines) == 2, lines
    assert sum(OCC in m.split("is due for")[0] for m in lines) == 1 and sum(OCC2 in m.split("is due for")[0] for m in lines) == 1, lines
    assert {i.legs[0].quote.occ_symbol for i in broker.sells} == {OCC, OCC2}


def declined_ladder(minutes=range(50, 60)):
    """The limits of every offer from 15:50 to 15:59 when the venue declines all of them, one fresh cycle at a time, with the in-cycle retry on:
    ``[(first offer, retry), ...]`` per cycle, from the real engine and the real order path, on a 10.00 print."""
    now = at(15, minutes[0])
    broker = Declining(clock=now)
    eng, _pf, _ = blind_engine(now, broker=broker, rules=ExitRules(first_concession_ticks=3, retry_max_in_cycle=1))
    out, seen = [], 0
    for minute in minutes:
        eng.tick(at(15, minute))
        out.append(tuple(i.limit_price for i in broker.sells[seen:]))
        seen = len(broker.sells)
    return out


def test_a_declined_ladder_reached_the_cap_by_the_bell():
    """The worst case, stated so the operator sees it before he says yes: on a 10.00 print with every offer declined, the first offer of each cycle
    from 15:50 to 15:59 is 9.70, 9.50, 9.00 ... 5.50, and the in-cycle retry at 15:59 reaches 5.00, the 50% cap of the print. The limit is only
    the willingness to sell; the fill is the venue's bid."""
    ladder = declined_ladder()
    assert [round(first, 2) for first, _ in ladder] == [9.70, 9.50, 9.00, 8.50, 8.00, 7.50, 7.00, 6.50, 6.00, 5.50], ladder
    assert round(ladder[-1][1], 2) == 5.00, ladder[-1]
    assert all(len(cycle) == 2 and cycle[1] < cycle[0] for cycle in ladder), ladder
    assert min(r for _, r in ladder) == pytest.approx(10.00 * (1.0 - 0.50)), "no offer under the 50% cap"


def test_declined_stale_offers_changed_the_ladder_of_the_next_fresh_cycle():
    """Said in the entry: declined offers in stale cycles carry into the next FRESH cycle's ladder (the unfilled count), so a fresh bid of 10.15 that
    the base would have offered at 9.85 (six ticks under) is offered lower when two stale offers were declined before it. No money effect while
    the venue fills at its bid, but a change inside the window."""
    def first_fresh_limit(declined_cycles):
        now = at(15, 50)
        broker = Declining(clock=now)
        eng, _pf, _ = blind_engine(now, broker=broker)
        for minute in range(50, 50 + declined_cycles):
            eng.tick(at(15, minute))
        fresh = quote(occ_symbol=OCC, expiry=EXPIRY, strike=400.0, bid=10.15, ask=10.25, last=10.20, delta=0.35, open_interest=500,
                      quoted_at=at(15, 50 + declined_cycles, 55))
        eng.held_quotes = lambda occs: {OCC: fresh}
        eng.marks = lambda: {OCC: 10.20}
        before = len(broker.sells)
        eng.tick(at(15, 50 + declined_cycles, 59))
        assert eng.last_exit_look[OCC][0] == "long_term_session_end", eng.last_exit_look
        return broker.sells[before].limit_price

    assert first_fresh_limit(0) == pytest.approx(9.85)
    assert first_fresh_limit(2) == pytest.approx(9.10)


def test_the_close_sale_left_the_exit_look_of_a_lot_it_did_not_sell_alone():
    """Outside the lead, with the switch on, the lot's exit look is today's text and the lot is still held."""
    now = at(15, 45)
    broker = Spy(clock=now)
    eng, pf, _ = blind_engine(now, broker=broker)
    eng.tick(now)
    assert _reason(eng) == str(ExitReason.HOLD) and pf.open_positions and not broker.sells


# ========================================================================================== the trade card and the page
def test_the_trade_card_said_nothing_of_the_stale_sale():
    """V3 ("sold by the same-day rule") must also read the new reason and say the sale was struck from an old print and how old,
    from the order's own detail; it adds no new clause id."""
    import dataclasses

    from tbot.research import trade_book as tb
    from tests.test_review_trade_book import _path, _paths, book, clause_ids, post, trip

    assert tb.STALE_SALE_REASON == LONG_TERM_SESSION_END_STALE, "the review's copy of the reason drifted"
    t = trip(entry=8.0, exit_=8.2, reason="long_term_session_end_stale")
    card = book(trips=[t], posts=[post(move_usd=20.0)], paths=_paths(_path(low=7.9, high=8.4), t)).cards[0]
    assert "V3" in clause_ids(card), card.went_text
    assert "same-day rule" in card.went_text and "old print" in card.went_text, card.went_text
    assert [c.cid for c in card.went].count("V3") == 1
    detail = stale_call(now=at(15, 55)).detail
    t2 = dataclasses.replace(t, why_sold={"reason": "long_term_session_end_stale", "detail": detail})
    card2 = book(trips=[t2], posts=[post(move_usd=20.0)], paths=_paths(_path(low=7.9, high=8.4), t2)).cards[0]
    assert "seen 1800 s before the sale" in card2.went_text, card2.went_text
    plain = trip(entry=8.0, exit_=8.2, reason="long_term_session_end")
    card3 = book(trips=[plain], posts=[post(move_usd=20.0)], paths=_paths(_path(low=7.9, high=8.4), plain)).cards[0]
    assert "old print" not in card3.went_text, "the plain same-day sale is not called stale"


def test_the_page_drew_the_raw_stale_reason_code():
    html = (SRC / "web" / "static" / "index.html").read_text()
    assert "long_term_session_end_stale:" in html, "EXIT_REASON_LABELS has no label for the stale same-day sale"


# ================================================================== the four texts that said a due lot with no fresh bid always holds
def test_the_same_day_texts_said_a_due_lot_with_no_fresh_bid_always_holds():
    """With the close sale ON (the paper default) a due lot with no fresh printed bid is no longer always held: in the last 10 minutes before the
    close it is offered for sale off the last known bid. Four texts said "holds" with no exception: the Switches text of the same-day key, the
    same-day boot line, the module docstring of ``long_term_exits.py`` and section 4b of ``docs/long-term.md``. Each now names the exception and
    the key."""
    from tbot.config import load_config
    from tbot.learning.long_term_same_day_boot import report_long_term_same_day
    from tbot.web.api import _SWITCH_WHAT

    clause_key = "long_term_session_end_stale_ok"
    assert clause_key in _SWITCH_WHAT["long_term_same_day_only"] and "last 10 minutes before the close" in _SWITCH_WHAT["long_term_same_day_only"]
    config = load_config(env={})
    [line] = report_long_term_same_day(config, dict(config), {}, {})
    assert clause_key in line and "last 10 minutes before the close" in line, line
    doc = " ".join((lte.__doc__ or "").split())
    assert "(no fresh printed bid) means \"no sale this cycle\"" in doc
    tail = doc.split("(no fresh printed bid) means \"no sale this cycle\"")[1][:400]
    assert "except" in tail and clause_key in tail, "the docstring's no-sale sentence has no exception"
    docs = (pathlib.Path(__file__).resolve().parents[1] / "docs" / "long-term.md").read_text()
    section = " ".join(docs[docs.index("## 4b."):].split("\n## ")[0].split())
    assert "printed bid HOLDS" in section and clause_key in section.split("printed bid HOLDS")[1][:500], "section 4b says HOLDS with no exception"


def test_the_close_sale_for_a_hold_was_not_passed_on_the_report_day_itself():
    """Event lead 0 (the report day, for example 27 Jan 2027 before the 16:05 ET report): the event flatten's hold gets the close sale too."""
    d = stale_call(now=at(15, 55), opened_at=EARLIER, next_event_date=DAY)
    assert d.reason is lte.LongTermExitReason.SESSION_END_STALE and d.should_close, d


def test_the_close_sale_for_a_hold_was_passed_only_a_day_past_the_max_hold_ceiling():
    """A lot held 45.5 days (past the 45-day ceiling by half a day, not by a whole one) gets the close sale at the max-hold hold."""
    now = at(15, 55)
    opened = now - dt.timedelta(days=45.5)
    d = stale_call(now=now, opened_at=opened)
    assert d.reason is lte.LongTermExitReason.SESSION_END_STALE and d.should_close, d
