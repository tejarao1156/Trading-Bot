"""LONG-TERM-SAME-DAY (18 Nov 2026): ``long_term`` sells every lot the day it is bought.

Plan ``docs/PLAN-2026-11-18-EVENING-BUILD.md`` section 6.4; brief
``docs/audit/research/long-term-same-day-and-rules-2026-11-18.md`` section 4. Every test is named
after the mistake it prevents.

What is built: a LAST rung in ``long_term_exits.decide`` (``LongTermExitReason.SESSION_END``), due
when the lot opened on an earlier Eastern day or ``now`` is inside the flatten window
(``close_before_end_min`` minutes before the calendar's close); a due lot with no fresh printed bid
holds and says so; no new ``long_term`` entry in the last 10 minutes before the flatten; the sale is
a must-fill offer. **Not a measured edge:** it is the operator's risk rule, and these tests prove
the wiring, the boundaries and the refusals, never that selling the same day makes money.

``LongTermProfile.same_day_only`` is built by keyword here, as three older tests build the profile:
it defaults to False when a profile is built directly, so every older test keeps the old rule.
"""
from __future__ import annotations

import datetime as dt
import math

import pytest

from tbot.broker.simulator import SimulatedBroker
from tbot.config import load_config
from tbot.engine import Engine
from tbot.market_calendar import ET, session_for
from tbot.paper_trading.compute.long_term import LongTermProfile
from tbot.paper_trading.risk import long_term_exits as lte
from tbot.paper_trading.storage.long_term_log import LongTermLog
from tbot.risk.exits import (
    MUST_FILL_REASONS,
    ExitReason,
    ExitRules,
    event_aware_rules,
    exit_concession_ticks,
    too_late_to_open,
)
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.portfolio import Portfolio
from tests.legacy_friday import LEGACY_FRIDAY
from tests.test_long_term_exit_isolation import bought, engine_for, snapshot_of
from tests.test_risk_rules import quote

DAY = dt.date(2026, 11, 18)                  # a Wednesday, a full 09:30 to 16:00 session
EXPIRY = dt.date(2026, 12, 18)
OCC = "TSLA261218C00400000"
PAID = 10.00


def at(hour: int, minute: int, second: int = 0, *, day: dt.date = DAY) -> dt.datetime:
    return dt.datetime(day.year, day.month, day.day, hour, minute, second, tzinfo=ET)


CFG_ON = {**load_config(env={}), **LEGACY_FRIDAY, "capital": 5000.0, "long_term_enabled": True}
"""The paper configuration, same-day rule ON (its default). ``tests/test_long_term_exit_isolation``'s
own ``CFG`` sets the rollback row, so every engine built here passes this one."""

PROFILE_ARGS = dict(capital_dollars=2000.0, max_cost_per_contract=1000.0, min_dte=14,
                    target_dte=28, max_dte=90, take_profit_fraction=0.15, stop_fraction=0.20,
                    max_hold_days=45, max_fires_per_day=10, event_flatten_lead_days=3)


def profile(same_day: bool = True) -> LongTermProfile:
    return LongTermProfile(**PROFILE_ARGS, same_day_only=same_day)


def call(**kw):
    """``decide`` on a lot bought at $10.00 earlier the same day, a fresh printed bid at the price
    paid, the same-day rule ON and a 20-minute flatten window, with ``kw`` laid over it."""
    base = dict(now=at(12, 0), entry_price=PAID, mark=PAID, sellable=PAID,
                opened_at=at(10, 0), expiry=EXPIRY, config={}, next_event_date=None,
                printed_bid=PAID, quote_age_s=5.0, profile=profile(), close_before_end_min=20.0)
    base.update(kw)
    return lte.decide(**base)


def bid_kw(bid: float) -> dict:
    return dict(mark=bid, sellable=bid, printed_bid=bid)


# =========================================================== R1: the rung, through ``decide``
def test_a_long_term_lot_was_carried_overnight_with_same_day_only_on():
    """At 15:40:00 ET with a fresh printed bid inside the band the verdict is SESSION_END; one second
    earlier it is HOLD. The boundary is the calendar's close minus the flatten window, inclusive."""
    sold = call(now=at(15, 40, 0))
    assert sold.reason is lte.LongTermExitReason.SESSION_END, sold
    assert sold.urgency == "immediate" and sold.should_close
    assert str(sold.reason) == "long_term_session_end"
    held = call(now=at(15, 39, 59))
    assert held.reason is ExitReason.HOLD and not held.should_close, held
    assert call(now=at(15, 40, 0), profile=profile(False)).reason is ExitReason.HOLD


def test_a_lot_from_an_earlier_day_was_not_sold_at_the_first_fresh_bid():
    """A lot opened yesterday is overdue and is sold at the first fresh printed bid of the morning,
    whatever the window says: here at 09:31 with no window known at all."""
    yesterday = at(10, 0, day=dt.date(2026, 11, 17))
    for window in (20.0, None):
        d = call(now=at(9, 31), opened_at=yesterday, close_before_end_min=window)
        assert d.reason is lte.LongTermExitReason.SESSION_END, (window, d)
    friday = at(15, 0, day=dt.date(2026, 11, 13))
    assert call(now=at(9, 31, day=dt.date(2026, 11, 16)),
                opened_at=friday).reason is lte.LongTermExitReason.SESSION_END
    assert call(now=at(9, 31), opened_at=at(9, 30)).reason is ExitReason.HOLD, "a same-day lot"
    assert call(now=at(9, 31), opened_at=yesterday,
                profile=profile(False)).reason is ExitReason.HOLD, "the rule was off"


@pytest.mark.parametrize("kw", [
    dict(sellable=None, printed_bid=None),                  # no bid at all
    dict(quote_age_s=10_000.0),                             # a stale book
    dict(quote_age_s=None),                                 # an age nobody can read
    dict(printed_bid=0.0),                                  # a printed bid that is not a price
    dict(sellable=math.nan),                                # a modelled price that is not a number
])
def test_the_same_day_sale_sold_off_a_stale_or_modelled_bid(kw):
    """15:45, due, and no FRESH PRINTED bid: HOLD, with the text that says a sale is due, never a
    SESSION_END off a price nobody could fill at (CLAUDE.md section 2). The lot is asked again."""
    d = call(now=at(15, 45), **kw)
    assert d.reason is ExitReason.HOLD and not d.should_close, d
    assert "same-day sale due" in d.detail and "no fresh printed bid" in d.detail, d.detail
    # the same lot from an earlier day holds the same way
    d2 = call(now=at(9, 31), opened_at=at(10, 0, day=dt.date(2026, 11, 17)), **kw)
    assert d2.reason is ExitReason.HOLD and "same-day sale due" in d2.detail, d2.detail


def test_the_session_end_label_hid_a_target_or_stop_hit():
    """At 15:40 a bid at +15% is a TARGET sale and one at -20% is a STOP, each with its own label:
    the rung is LAST. The target keeps the 15-minute re-buy cool-off, which SESSION_END is not in."""
    target = call(now=at(15, 40), **bid_kw(11.50))
    assert target.reason is lte.LongTermExitReason.TARGET, target
    assert target.reason in lte.COOLOFF_AFTER_PROFIT
    stop = call(now=at(15, 40), **bid_kw(8.00))
    assert stop.reason is lte.LongTermExitReason.STOP, stop
    assert lte.LongTermExitReason.SESSION_END not in lte.COOLOFF_AFTER_PROFIT
    assert lte.LongTermExitReason.SESSION_END not in lte.COOLOFF_NEEDS_A_GAIN


def test_the_flatten_time_was_a_literal_not_the_calendars():
    """A 13:00 half day (27 Nov 2026, the day after Thanksgiving) flattens at 12:40, from the
    exchange calendar. A literal 15:40 would have held the lot to a close that already happened."""
    half = dt.date(2026, 11, 27)
    session = session_for(half)
    assert session is not None and session.close.astimezone(ET).hour == 13
    opened = at(10, 0, day=half)
    assert call(now=at(12, 40, day=half), opened_at=opened).reason \
        is lte.LongTermExitReason.SESSION_END
    assert call(now=at(12, 39, 59, day=half), opened_at=opened).reason is ExitReason.HOLD
    assert call(now=at(15, 40, day=half), opened_at=opened).reason is ExitReason.HOLD, (
        "past the close there is no window to be inside (and a literal 15:40 would have said due)")


def test_a_naive_clock_in_the_same_day_rule_was_guessed_as_utc():
    """A naive ``now`` or ``opened_at`` raises, as ``should_exit`` does (CLAUDE.md section 1)."""
    with pytest.raises(ValueError):
        call(now=dt.datetime(2026, 11, 18, 15, 40))
    with pytest.raises(ValueError):
        call(opened_at=dt.datetime(2026, 11, 18, 10, 0))


# ------------------------------------------------ the OFF differential, against the old function
def _old_decide(*, now, entry_price, mark, sellable, opened_at, expiry, next_event_date,
                printed_bid, quote_age_s, prof):
    """``long_term_exits.decide`` as it stood before LONG-TERM-SAME-DAY, copied from the commit
    before it: the oracle the OFF switch is held equal to."""
    from tbot.risk.exits import fresh_printed_bid
    stale = ExitRules()
    today = now.astimezone(ET).date()
    if expiry is not None and (expiry - today).days < 0:
        return ExitReason.EXPIRY, "immediate", "already expired"
    if (mark is None or not math.isfinite(mark) or mark <= 0.0
            or entry_price is None or not math.isfinite(entry_price) or entry_price <= 0.0):
        return ExitReason.UNPRICEABLE, "immediate", "no mark available"
    if next_event_date is not None:
        lead = (next_event_date - today).days
        if 0 <= lead <= prof.event_flatten_lead_days:
            bid = fresh_printed_bid(sellable, printed_bid, quote_age_s, stale)
            if bid is not None:
                return (lte.LongTermExitReason.EVENT_FLATTEN, "immediate",
                        f"{lead} calendar day(s) from a known Tesla earnings/deliveries date, "
                        f"inside the {prof.event_flatten_lead_days}-day lead; flattened regardless "
                        f"of profit or loss")
            return (ExitReason.HOLD, "normal",
                    f"event flatten due ({lead} day(s) out) but no fresh printed bid to sell "
                    f"against this cycle")
    if opened_at is not None:
        held_days = (now - opened_at).total_seconds() / 86400.0
        if held_days >= prof.max_hold_days:
            bid = fresh_printed_bid(sellable, printed_bid, quote_age_s, stale)
            if bid is not None:
                return (lte.LongTermExitReason.MAX_HOLD, "immediate",
                        f"held {held_days:.1f} calendar days, at or past the "
                        f"{prof.max_hold_days}-day ceiling")
            return (ExitReason.HOLD, "normal",
                    f"max-hold reached ({held_days:.1f} days) but no fresh printed bid to sell "
                    f"against this cycle")
    bid = fresh_printed_bid(sellable, printed_bid, quote_age_s, stale)
    if bid is None:
        return ExitReason.HOLD, "normal", "no fresh printed bid to sell against this cycle"
    gain = (bid - entry_price) / entry_price
    if gain >= prof.take_profit_fraction:
        return (lte.LongTermExitReason.TARGET, "normal",
                f"fresh printed bid ${bid:.2f} is {gain:+.1%} of the ${entry_price:.2f} paid, at "
                f"or above the {prof.take_profit_fraction:.0%} target")
    if gain <= -prof.stop_fraction:
        return (lte.LongTermExitReason.STOP, "immediate",
                f"fresh printed bid ${bid:.2f} is {gain:+.1%} of the ${entry_price:.2f} paid, at "
                f"or below the -{prof.stop_fraction:.0%} stop")
    return (ExitReason.HOLD, "normal",
            f"fresh printed bid ${bid:.2f} is {gain:+.1%} of the ${entry_price:.2f} paid; "
            f"inside the target/stop band")


def _grid():
    times = [at(9, 31), at(12, 0), at(15, 39, 59), at(15, 40), at(15, 45), at(16, 30),
             at(9, 31, day=dt.date(2026, 11, 19)), at(15, 40, day=dt.date(2026, 11, 27))]
    opened = [at(10, 0), at(10, 0, day=dt.date(2026, 11, 17)),
              at(10, 0, day=dt.date(2026, 10, 1)), None]
    bids = [None, 7.9, 8.0, 10.0, 11.5, 12.0]
    return [(t, o, b, w, ev) for t in times for o in opened for b in bids for w in (None, 20.0, 30.0)
            for ev in (None, dt.date(2026, 11, 20))]


def test_switching_same_day_only_off_changed_a_long_term_verdict():
    """OFF equals the code before this build, over a grid of times, entry days, prices, windows and
    event dates: the verdict, its urgency and its text. The window argument is read by nothing."""
    prof = profile(False)
    checked = 0
    for now, opened, bid, window, event in _grid():
        kw = dict(now=now, entry_price=PAID, mark=PAID if bid is None else bid,
                  sellable=bid, opened_at=opened, expiry=EXPIRY, next_event_date=event,
                  printed_bid=bid, quote_age_s=5.0)
        got = lte.decide(**kw, config={}, profile=prof, close_before_end_min=window)
        want = _old_decide(**kw, prof=prof)
        assert (got.reason, got.urgency, got.detail) == want, (now, opened, bid, window, event)
        checked += 1
    assert checked == 8 * 4 * 6 * 3 * 2


def test_the_same_day_rule_changed_a_verdict_it_had_no_business_to():
    """ON differs from OFF only where the rule is due: a same-day lot outside the window, and every
    lot the rule does not reach, give the same verdict as OFF (the target, the stop, the event
    flatten and the ceiling are decided first and keep their labels)."""
    on, off = profile(True), profile(False)
    for now, opened, bid, window, event in _grid():
        kw = dict(now=now, entry_price=PAID, mark=PAID if bid is None else bid,
                  sellable=bid, opened_at=opened, expiry=EXPIRY, next_event_date=event,
                  printed_bid=bid, quote_age_s=5.0, config={}, close_before_end_min=window)
        a = lte.decide(**kw, profile=on)
        b = lte.decide(**kw, profile=off)
        if a.reason is lte.LongTermExitReason.SESSION_END:
            assert b.reason is ExitReason.HOLD, (now, opened, bid, window, event, b)
        elif "same-day sale due" in a.detail:
            assert b.reason is ExitReason.HOLD and bid is None
        else:
            assert (a.reason, a.urgency) == (b.reason, b.urgency), (now, opened, bid, window)


def test_the_enumeration_of_long_term_exit_reasons_did_not_include_the_same_day_sale():
    # PROFIT_FLOOR joined on 24 Nov 2026 (LONG-TERM-PROFIT-FLOOR); the rung sits after the same-day rung, so the same-day sale
    # is still the last of the SALE rungs that the target and the stop do not decide (`tests/test_long_term_profit_floor_decide.py`).
    # SESSION_END_STALE joined on 24 Nov 2026 (LONG-TERM-SESSION-END-STALE): the same sale struck from the last known bid, inside
    # the due branch of the same rung and off unless the live exit stage passes its window (`tests/test_long_term_session_end_stale.py`).
    assert {r.name for r in lte.LongTermExitReason} == {
        "TARGET", "STOP", "MAX_HOLD", "EVENT_FLATTEN", "SESSION_END", "PROFIT_FLOOR", "SESSION_END_STALE"}
    # never a member of the shared enum: `should_exit` cannot return it (its own test enumerates
    # every ExitReason and needs a worked example for each)
    assert "long_term_session_end" not in {r.value for r in ExitReason}
    assert set(lte.COOLOFF_AFTER_PROFIT) == {lte.LongTermExitReason.TARGET}
    assert set(lte.COOLOFF_NEEDS_A_GAIN) == {lte.LongTermExitReason.TARGET}


# ======================================================================= the None-safe argument
def test_a_caller_that_did_not_know_the_window_broke_on_the_new_argument():
    """``parameter_candidates`` calls ``decide`` with no ``close_before_end_min`` (two places): the
    argument defaults to None, which is "no window". With the rule on, only the earlier-day half
    can fire, so a same-day lot at 15:45 is HOLD and a lot from yesterday is SESSION_END."""
    kw = dict(now=at(15, 45), entry_price=PAID, mark=PAID, sellable=PAID, opened_at=at(10, 0),
              expiry=EXPIRY, config={}, next_event_date=None, printed_bid=PAID, quote_age_s=5.0,
              profile=profile())
    assert lte.decide(**kw).reason is ExitReason.HOLD
    kw["opened_at"] = at(10, 0, day=dt.date(2026, 11, 17))
    assert lte.decide(**kw).reason is lte.LongTermExitReason.SESSION_END
    # and a config with no profile at all (as both callers pass) reads the shipped default (True)
    # from an empty config and from the paper configuration, and the rollback row from its config
    kw.pop("profile")
    assert lte.decide(**kw).reason is lte.LongTermExitReason.SESSION_END
    assert lte.decide(**{**kw, "config": load_config(env={})}).reason \
        is lte.LongTermExitReason.SESSION_END
    assert lte.decide(**{**kw, "config": {"long_term_same_day_only": False}}).reason \
        is ExitReason.HOLD


# ====================================================================== a fault in the new rung
def test_a_fault_in_the_new_rung_skipped_the_stop(monkeypatch, caplog):
    """The rung is read only after the target and the stop have been decided, and a fault in it is
    a HOLD that says so, never an exception out of ``decide`` (the engine's per-position ``try``
    would skip the lot's whole exit check for the cycle, stop included)."""
    def boom(_day):
        raise RuntimeError("the calendar could not answer")

    monkeypatch.setattr(lte, "session_for", boom)
    stop = call(now=at(15, 40), **bid_kw(7.00))
    assert stop.reason is lte.LongTermExitReason.STOP, stop
    target = call(now=at(15, 40), **bid_kw(12.00))
    assert target.reason is lte.LongTermExitReason.TARGET, target
    held = call(now=at(15, 40))
    assert held.reason is ExitReason.HOLD and not held.should_close
    assert "same-day rule could not be read" in held.detail and "RuntimeError" in held.detail
    blind = call(now=at(15, 40), sellable=None, printed_bid=None)
    assert blind.reason is ExitReason.HOLD and "could not be read" in blind.detail


def test_a_fault_in_the_new_rung_stopped_another_lots_exit(monkeypatch):
    """Through the engine: with the long-term rung's calendar broken, the ``long_term`` lot holds
    (and says why) instead of raising out of its exit check, and an ordinary lot is still flattened
    by ``should_exit`` in the same cycle."""
    def boom(_day):
        raise RuntimeError("the calendar could not answer")

    monkeypatch.setattr(lte, "session_for", boom)
    now = at(15, 45)
    other = "TSLA261218C00450000"
    # The long_term lot sits INSIDE its target/stop band (-5%), so its only possible sale is the
    # same-day rung: with the guard removed the broken calendar raises out of `decide`, the engine's
    # per-position `try` skips that lot, and this assertion fails. (A lot past its stop would be
    # sold by the stop before the rung is ever read and would prove nothing.)
    q_lt = quote(occ_symbol=OCC, expiry=EXPIRY, strike=400.0, bid=9.50, ask=9.60, last=9.55,
                 delta=0.35, open_interest=500)
    q_other = quote(occ_symbol=other, expiry=EXPIRY, strike=450.0, bid=5.00, ask=5.10, last=5.05,
                    delta=0.30, open_interest=500)
    pf = Portfolio(starting_cash=5000.0)
    opened = at(10, 0)
    bought(pf, OCC, PAID, opened)
    bought(pf, other, 5.00, opened)
    ltlog = LongTermLog(path=None)
    ltlog.note_entry(DAY, occ=OCC, filled_at=opened, side="call", qty=1)
    eng = engine_for(pf, snapshot_of(q_lt, q_other, at=now), now=now, config=CFG_ON,
                     marks=lambda: {OCC: 9.55, other: 5.05},
                     long_term_lot=lambda pos: ltlog.lot_side(pos) is not None)
    eng.tick(now)
    reason, detail = eng.last_exit_look[OCC]
    assert reason == str(ExitReason.HOLD), eng.last_exit_look
    assert "same-day rule could not be read" in detail, (
        f"the long_term lot's exit check did not complete: {eng.last_exit_look}")
    assert eng.last_exit_look[other][0] == str(ExitReason.SESSION_END), eng.last_exit_look
    assert list(pf.open_positions) and all(p.occ_symbol == OCC for p in pf.open_positions), (
        "the ordinary lot was not flattened beside the broken one")


# ================================================================ the Eastern date, never the UTC date
def test_a_lot_bought_at_20_05_utc_read_as_an_earlier_day():
    """A lot filled at 20:05 UTC on 18 Nov is 15:05 EASTERN on 18 Nov. At 00:30 UTC on the 19th it
    is 19:30 Eastern, still the 18th and past the close: not an earlier day, not in the window,
    nothing due. A UTC date on either side calls the 18th earlier than the 19th and sells at a
    price nobody is quoting after the bell."""
    opened = dt.datetime(2026, 11, 18, 20, 5, tzinfo=dt.UTC)
    assert opened.astimezone(ET).date() == DAY
    later = dt.datetime(2026, 11, 19, 0, 30, tzinfo=dt.UTC)
    assert later.astimezone(ET).date() == DAY and later.date() != opened.date()
    d = call(now=later, opened_at=opened)
    assert d.reason is ExitReason.HOLD and not d.should_close, d
    # the same lot at 14:31 UTC on the 19th (09:31 Eastern) IS an earlier day
    morning = dt.datetime(2026, 11, 19, 14, 31, tzinfo=dt.UTC)
    assert call(now=morning, opened_at=opened).reason is lte.LongTermExitReason.SESSION_END


def test_a_lot_bought_the_evening_before_read_as_the_same_utc_day():
    """The other direction: bought at 23:00 Eastern on 17 Nov (04:00 UTC on the 18th) and read at
    09:31 Eastern (14:31 UTC) the same UTC date is still an EARLIER Eastern day."""
    opened = dt.datetime(2026, 11, 18, 4, 0, tzinfo=dt.UTC)
    assert opened.astimezone(ET).date() == dt.date(2026, 11, 17)
    now = dt.datetime(2026, 11, 18, 14, 31, tzinfo=dt.UTC)
    assert now.date() == opened.date()
    assert call(now=now, opened_at=opened).reason is lte.LongTermExitReason.SESSION_END


def test_an_unknown_fill_time_was_read_as_an_old_lot():
    """``opened_at`` None is due only inside the window: unknown is not old."""
    assert call(now=at(9, 31), opened_at=None).reason is ExitReason.HOLD
    assert call(now=at(15, 40), opened_at=None).reason is lte.LongTermExitReason.SESSION_END


# ======================================================================== the must-fill concession
def test_the_session_end_value_in_must_fill_is_the_enums():
    """``MUST_FILL_REASONS`` names the long-term sale by the value ``tbot.risk.exits`` declares and
    the enum member is built from it, so the two cannot drift. The long-term STOP is not a member."""
    from tbot.risk.exits import LONG_TERM_SESSION_END
    assert lte.LongTermExitReason.SESSION_END.value == LONG_TERM_SESSION_END
    assert lte.LongTermExitReason.SESSION_END in MUST_FILL_REASONS
    for other in (lte.LongTermExitReason.STOP, lte.LongTermExitReason.TARGET,
                  lte.LongTermExitReason.MAX_HOLD, lte.LongTermExitReason.EVENT_FLATTEN):
        assert other not in MUST_FILL_REASONS, other
    assert ExitReason.SESSION_END in MUST_FILL_REASONS


def test_the_1540_sale_was_offered_at_the_small_concession():
    """The first offer of the 15:40 sale concedes twice ``exit_first_concession_ticks`` (6 at the
    shipped 3), like the shared session-end flatten; the -20% stop keeps its 3."""
    assert exit_concession_ticks(lte.LongTermExitReason.SESSION_END, 3) == 6
    assert exit_concession_ticks(lte.LongTermExitReason.SESSION_END, 3, attempt=1) == 12
    assert exit_concession_ticks(lte.LongTermExitReason.STOP, 3) == 3
    assert exit_concession_ticks(lte.LongTermExitReason.TARGET, 3) == 3

    class Spy(SimulatedBroker):
        submitted: list

        def __init__(self, *a, **kw):
            super().__init__(*a, **kw)
            self.submitted = []

        def submit(self, intent, key):
            self.submitted.append(intent)
            return super().submit(intent, key)

    for bid, want_reason, want_ticks in ((10.00, "long_term_session_end", 6),
                                         (7.50, "long_term_stop", 3)):
        now = at(15, 40)
        q = quote(occ_symbol=OCC, expiry=EXPIRY, strike=400.0, bid=bid, ask=bid + 0.10,
                  last=bid + 0.05, delta=0.35, open_interest=500)
        pf = Portfolio(starting_cash=5000.0)
        opened = at(10, 0)
        bought(pf, OCC, PAID, opened)
        ltlog = LongTermLog(path=None)
        ltlog.note_entry(DAY, occ=OCC, filled_at=opened, side="call", qty=1)
        broker = Spy(clock=now)
        eng = engine_for(pf, snapshot_of(q, at=now), now=now, broker=broker, config=CFG_ON,
                         marks=lambda b=bid: {OCC: b + 0.05},
                         exit_rules=ExitRules(first_concession_ticks=3),
                         long_term_lot=lambda pos, lg=ltlog: lg.lot_side(pos) is not None)
        eng.tick(now)
        sells = [i for i in broker.submitted if i.meta.get("exit")]
        assert len(sells) == 1, (want_reason, broker.submitted)
        assert sells[0].meta["reason"] == want_reason, sells[0].meta
        assert sells[0].meta["concession_ticks"] == want_ticks, sells[0].meta


# ================================================================== the engine's exit call site
def _engine_with_lot(now: dt.datetime, *, opened: dt.datetime, expiry: dt.date = EXPIRY,
                     occ: str = OCC, config_extra: dict | None = None, bid: float = 10.00):
    q = quote(occ_symbol=occ, expiry=expiry, strike=400.0, bid=bid, ask=bid + 0.10,
              last=bid + 0.05, delta=0.35, open_interest=500)
    pf = Portfolio(starting_cash=5000.0)
    bought(pf, occ, PAID, opened)
    ltlog = LongTermLog(path=None)
    ltlog.note_entry(opened.astimezone(ET).date(), occ=occ, filled_at=opened, side="call", qty=1)
    cfg = {**CFG_ON, **(config_extra or {})}
    eng = engine_for(pf, snapshot_of(q, at=now), now=now, config=cfg,
                     marks=lambda: {occ: bid + 0.05},
                     long_term_lot=lambda pos: ltlog.lot_side(pos) is not None)
    return eng, pf


def _reason(eng: Engine, occ: str = OCC) -> str:
    return eng.last_exit_look.get(occ, (None, None))[0]


def test_the_engine_passed_a_literal_window_to_the_long_term_exit():
    """Through ``Engine._run_exits``: 15:40:00 on a full day sells, 15:39:00 holds."""
    eng, pf = _engine_with_lot(at(15, 40), opened=at(10, 0))
    eng.tick(at(15, 40))
    assert _reason(eng) == "long_term_session_end" and not pf.open_positions
    eng, pf = _engine_with_lot(at(15, 39), opened=at(10, 0))
    eng.tick(at(15, 39))
    assert _reason(eng) == str(ExitReason.HOLD) and pf.open_positions


def test_the_flatten_time_was_a_literal_not_the_calendars_on_a_release_eve(monkeypatch):
    """Tue 20 Oct 2026, the eve of the Q3 earnings: ``_rules_at`` lengthens the window to 30
    minutes, and the engine hands THAT to the long-term exit: 15:30 sells, 15:29 holds. (The event
    flatten, which would sell the lot the whole day, is switched off to isolate the rung.)"""
    monkeypatch.setattr(Engine, "_next_tesla_event_date", lambda self, now: None)
    eve = dt.date(2026, 10, 20)
    expiry = dt.date(2026, 11, 20)
    assert event_aware_rules(at(15, 30, day=eve), ExitRules(cycle_seconds=60.0)
                             ).close_before_end_min == 30.0
    for (hour, minute), want in (((15, 30), "long_term_session_end"), ((15, 29), "hold")):
        now = at(hour, minute, day=eve)
        eng, _pf = _engine_with_lot(now, opened=at(10, 0, day=eve), expiry=expiry,
                                   occ="TSLA261120C00400000")
        eng.tick(now)
        assert _reason(eng, "TSLA261120C00400000") == want, (hour, minute)


def test_the_flatten_time_was_a_literal_not_the_calendars_on_a_half_day():
    half = dt.date(2026, 11, 27)
    for (hour, minute), want in (((12, 40), "long_term_session_end"), ((12, 39), "hold")):
        now = at(hour, minute, day=half)
        eng, _pf = _engine_with_lot(now, opened=at(10, 0, day=half))
        eng.tick(now)
        assert _reason(eng) == want, (hour, minute)


def test_a_lot_from_yesterday_was_held_at_the_open_through_the_engine():
    now = at(9, 31)
    eng, pf = _engine_with_lot(now, opened=at(10, 0, day=dt.date(2026, 11, 17)))
    eng.tick(now)
    assert _reason(eng) == "long_term_session_end" and not pf.open_positions
    eng, pf = _engine_with_lot(now, opened=at(10, 0, day=dt.date(2026, 11, 17)),
                               config_extra={"long_term_same_day_only": False})
    eng.tick(now)
    assert _reason(eng) == str(ExitReason.HOLD) and pf.open_positions, "the rollback row carries it"


# ========================================================================= the entry side
CAND_Q = quote(bid=1.39, ask=1.41, last=1.40)


def _entry_engine(now: dt.datetime, *, strategy: str = "long_term", config_extra=None):
    pf = Portfolio(starting_cash=2000.0)

    def propose(_snap, _clusters, _result):
        return [OrderIntent(
            legs=[Leg(quote=CAND_Q, side=Side.BUY)], quantity=1, limit_price=1.42,
            submitted_at=now, profit_target=CAND_Q.round_trip_friction() * 10,
            quote_age_s=60.0, underlying_age_s=5.0, meta={"strategy": strategy})]

    cfg = {**load_config(env={}), **LEGACY_FRIDAY, "capital": 5000.0, **(config_extra or {})}
    eng = engine_for(pf, snapshot_of(CAND_Q, at=now), now=now, config=cfg, propose=propose)
    return eng, pf


SEPT = dt.date(2026, 9, 3)


def test_a_long_term_entry_was_opened_inside_the_flatten_window():
    """No NEW ``long_term`` entry in the last 10 minutes before the flatten. With 60-second cycles
    the engine's own gate refuses every proposer from 15:39:00; this one refuses ``long_term`` from
    15:29:00 (the 15:40 flatten, a 10-minute margin and the one cycle ``too_late_to_open`` adds)."""
    now = at(15, 20, day=SEPT)
    eng, pf = _entry_engine(now)
    assert eng.tick(now).orders, "the control: 15:20 is well outside the margin"

    now = at(15, 28, 59, day=SEPT)
    eng, pf = _entry_engine(now)
    assert eng.tick(now).orders, "15:28:59 is the last second a long_term entry is allowed"

    now = at(15, 29, 0, day=SEPT)
    eng, pf = _entry_engine(now)
    result = eng.tick(now)
    assert not result.orders and not pf.open_positions
    assert any("a long_term lot is sold the day it is bought" in e for e in result.errors), \
        result.errors
    assert not result.priced_candidates, "a refused candidate is dropped before it is priced"


def test_the_engine_gate_read_the_plain_flatten_on_a_release_eve():
    """Review fix 1 (18 Nov 2026): the engine's per-intent late-entry gate must read the
    RELEASE-AWARE rules (``_rules_at``: a 30-minute flatten on the day before a release after the
    close), not ``self.exit_rules``. Tue 20 Oct 2026 is the eve of the Q3 earnings: 15:18:59 is
    allowed and 15:19:00 refused. A gate that read the plain 20-minute flatten would refuse from
    15:29:00 and let a long_term lot be bought at 15:25 and sold at 15:30."""
    eve = dt.date(2026, 10, 20)
    now = at(15, 18, 59, day=eve)
    eng, _ = _entry_engine(now)
    assert eng._rules_at(now).close_before_end_min == 30.0, "the premise: a release-eve flatten"
    assert eng.tick(now).orders, "15:18:59 on a release eve is allowed"
    now = at(15, 19, 0, day=eve)
    eng, pf = _entry_engine(now)
    result = eng.tick(now)
    assert not result.orders and not pf.open_positions, result.errors
    assert any("a long_term lot is sold the day it is bought" in e for e in result.errors), \
        result.errors
    # ...and the plain-flatten mutant is caught: at 15:25 the release-aware gate already refuses,
    # which a gate reading `self.exit_rules` (20 minutes, 15:29:00) would not.
    now = at(15, 25, 0, day=eve)
    eng, _ = _entry_engine(now)
    assert not eng.tick(now).orders


def test_the_late_entry_cutoff_followed_the_switch_and_the_strategy():
    """Only ``long_term``, and only while the rule is on: the rollback row and another proposer's
    candidate at the same minute are not refused by this gate."""
    now = at(15, 29, 30, day=SEPT)
    eng, _ = _entry_engine(now, config_extra={"long_term_same_day_only": False})
    assert eng.tick(now).orders, "with the rule off a late long_term entry is allowed"
    eng, _ = _entry_engine(now, strategy="opening_drive",
                           config_extra={"opening_drive_mode": "act"})
    result = eng.tick(now)
    assert result.orders, result.errors
    assert not any("sold the day it is bought" in e for e in result.errors)


def test_the_late_entry_cutoff_on_a_release_eve_and_a_half_day():
    """The cut-off reads the engine's own release-aware rules, so it moves with them: 15:19:00 on
    the eve of a release (30-minute flatten), 12:29:00 on a half day (the calendar's 13:00 close).
    Pure function, same arithmetic the engine calls."""
    config = load_config(env={})
    eve = dt.date(2026, 10, 20)
    rules = event_aware_rules(at(15, 0, day=eve), ExitRules(cycle_seconds=60.0))
    assert rules.close_before_end_min == 30.0
    assert not lte.too_late_for_a_long_term_entry(at(15, 18, 59, day=eve), rules, config)
    assert lte.too_late_for_a_long_term_entry(at(15, 19, 0, day=eve), rules, config)
    half = dt.date(2026, 11, 27)
    plain = ExitRules(cycle_seconds=60.0)
    assert not lte.too_late_for_a_long_term_entry(at(12, 28, 59, day=half), plain, config)
    assert lte.too_late_for_a_long_term_entry(at(12, 29, 0, day=half), plain, config)
    # the margin is added to the flatten window and nothing else
    assert lte.LONG_TERM_LAST_ENTRY_BUFFER_MIN == 10
    assert lte.too_late_for_a_long_term_entry(at(15, 29, 0), plain, config)
    assert not lte.too_late_for_a_long_term_entry(at(15, 28, 59), plain, config)
    assert too_late_to_open(at(15, 39, 0), plain) and not too_late_to_open(at(15, 38, 59), plain)
    # outside a session there is nothing to be late for, and a naive clock is refused
    assert not lte.too_late_for_a_long_term_entry(at(15, 29, 0, day=dt.date(2026, 11, 21)),
                                                  plain, config)
    with pytest.raises(ValueError):
        lte.too_late_for_a_long_term_entry(dt.datetime(2026, 11, 18, 15, 29), plain, config)
    assert not lte.too_late_for_a_long_term_entry(
        at(15, 29, 0), plain, {**config, "long_term_same_day_only": False})


def test_the_engine_did_not_hand_the_late_entry_gate_its_release_aware_rules(monkeypatch):
    """Wiring: the engine's per-intent gate is called with ``_rules_at(now)`` and its own config,
    for a ``long_term`` intent and for no other."""
    seen = []
    real = lte.too_late_for_a_long_term_entry

    def spy(now, rules, config):
        seen.append((now, rules, config))
        return real(now, rules, config)

    monkeypatch.setattr(lte, "too_late_for_a_long_term_entry", spy)
    now = at(11, 0, day=SEPT)
    eng, _ = _entry_engine(now)
    eng.tick(now)
    assert len(seen) == 1 and seen[0][0] == now
    assert seen[0][1] == eng._rules_at(now) and seen[0][2] is eng.config
    seen.clear()
    eng, _ = _entry_engine(now, strategy="macd_rsi")
    eng.tick(now)
    assert seen == [], "another proposer's candidate reached the long_term gate"
