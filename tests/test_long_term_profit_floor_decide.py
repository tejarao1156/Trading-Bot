"""LONG-TERM-PROFIT-FLOOR (24 Nov 2026): the rung in ``long_term_exits.decide``. Every test is named after the mistake.

The rule (brief ``docs/audit/research/long-term-profit-floor-2026-11-24.md`` sections 2 and 4.1): a lot is ARMED once a
fresh printed bid has been at or above +10% of the price paid (``profit_floor_arm``); an armed lot is sold at the first
later fresh printed bid at or below the price paid (``profit_floor_level`` 0.0). It is NOT a give-back from the peak.
The rung is 7a: after the same-day rung and before the final hold, so it can only turn a HOLD into a sale. It is not a
must-fill reason, and its reason is ``long_term_profit_floor`` (NOT ``long_term_floor``, which the nightly loop's
``floor_ride`` rung already uses for a profit sale). ``floor_peak`` is the engine's memory of the highest fresh printed
bid since the fill (``None`` when unknown): with ``None`` the rung is inert.

The oracles below are exact integer arithmetic on whole cents (no float), so they do not share the code's float edge.
"""
from __future__ import annotations

import datetime as dt
import math

import pytest

from tbot.market_calendar import ET
from tbot.paper_trading.compute.long_term import LongTermProfile
from tbot.paper_trading.risk import long_term_exits as lte
from tbot.risk.exits import (
    MUST_FILL_REASONS,
    ExitReason,
    ExitRules,
    fresh_printed_bid,
)

DAY = dt.date(2026, 11, 24)                   # a Tuesday, a full session
EXPIRY = dt.date(2026, 12, 18)
PROFILE_ARGS = dict(capital_dollars=2000.0, max_cost_per_contract=1000.0, min_dte=14, target_dte=28, max_dte=90,
                    take_profit_fraction=0.15, stop_fraction=0.15, max_hold_days=45, max_fires_per_day=10,
                    event_flatten_lead_days=3)
"""The stop is 15% (the settings row of 24 Nov 03:05:51 ET), the target 15%: the two edges the floor sits between."""


def at(hour: int, minute: int, second: int = 0, *, day: dt.date = DAY) -> dt.datetime:
    return dt.datetime(day.year, day.month, day.day, hour, minute, second, tzinfo=ET)


def profile(*, floor: bool = True, arm: float = 0.10, level: float = 0.0, same_day: bool = True) -> LongTermProfile:
    return LongTermProfile(**PROFILE_ARGS, same_day_only=same_day, profit_floor_enabled=floor,
                           profit_floor_arm=arm, profit_floor_level=level)


def call(entry: float = 8.00, bid: float | None = 8.00, peak: float | None = 8.80, **kw):
    """``decide`` on a lot bought at ``entry`` earlier the same day, a fresh printed bid ``bid`` (and the same sellable),
    the floor ON at 10% / 0, the same-day rule ON with a 20-minute flatten window, at 12:00 ET."""
    base = dict(now=at(12, 0), entry_price=entry, mark=entry if bid is None else bid, sellable=bid,
                opened_at=at(10, 0), expiry=EXPIRY, config={}, next_event_date=None, printed_bid=bid,
                quote_age_s=5.0, profile=profile(), close_before_end_min=20.0, floor_peak=peak)
    base.update(kw)
    return lte.decide(**base)


# ---------------------------------------------------------------------------------------------- the rule itself
def test_a_lot_up_ten_percent_and_back_at_its_price_paid_was_held():
    """The motivating lots of 23 Nov: 11 Dec 420C paid 7.25, best bid +10.3% (7.99), then fell to its stop. Armed at
    +10%, a fresh printed bid back at the price paid is the sale."""
    d = call(entry=7.25, bid=7.25, peak=7.99)
    assert d.reason is lte.LongTermExitReason.PROFIT_FLOOR, d
    assert d.should_close and d.urgency == "immediate"
    assert str(d.reason) == "long_term_profit_floor"
    assert "7.99" in d.detail and "7.25" in d.detail, d.detail      # the peak and the bid are said
    # one tick above the price paid is not the floor
    assert call(entry=7.25, bid=7.30, peak=7.99).reason is ExitReason.HOLD
    # and a bid BELOW the price paid is still the floor (the gap below the level is the cost of a one-bid-a-minute reader)
    assert call(entry=7.25, bid=7.10, peak=7.99).reason is lte.LongTermExitReason.PROFIT_FLOOR


def test_a_lot_that_never_reached_the_arm_was_sold_by_the_floor():
    """A peak of +9.99% never armed the lot: at the price paid it HOLDS (the stop, 15% down, decides it later)."""
    assert call(entry=8.00, bid=8.00, peak=8.79).reason is ExitReason.HOLD
    assert call(entry=8.00, bid=8.00, peak=8.00).reason is ExitReason.HOLD, "the lot's own fill is not an arming bid"
    assert call(entry=8.00, bid=7.90, peak=8.40).reason is ExitReason.HOLD, "+5% is not armed"


def test_a_bid_at_exactly_the_arm_edge_did_not_arm_the_lot():
    """Paid 8.00, peak 8.80 is exactly +10%. And 6.00 / 6.60 is a float miss: (6.60-6.00)/6.00 is 0.09999999999999994,
    below 0.10 in binary floating point, yet exactly +10%. The sweep over the 0.05 grid is held to integer cents."""
    assert call(entry=8.00, bid=8.00, peak=8.80).reason is lte.LongTermExitReason.PROFIT_FLOOR
    assert (6.60 - 6.00) / 6.00 < 0.10, "the float premise of this test no longer holds"
    assert call(entry=6.00, bid=6.00, peak=6.60).reason is lte.LongTermExitReason.PROFIT_FLOOR
    assert call(entry=6.00, bid=6.00, peak=6.55).reason is ExitReason.HOLD
    wrong, edges, float_misses = [], 0, 0
    for entry_c in range(5, 1501, 5):
        for peak_c in range(5, 3001, 5):
            armed = (peak_c - entry_c) * 100 >= 10 * entry_c
            got = call(entry=entry_c / 100.0, bid=entry_c / 100.0, peak=peak_c / 100.0
                       ).reason is lte.LongTermExitReason.PROFIT_FLOOR
            if (peak_c - entry_c) * 100 == 10 * entry_c:
                edges += 1
                float_misses += not ((peak_c / 100.0 - entry_c / 100.0) / (entry_c / 100.0) >= 0.10)
            # a peak at or past the +15% target makes no difference to the rung itself: the bid is at the floor
            if got != armed:
                wrong.append((entry_c / 100.0, peak_c / 100.0, armed, got))
    assert not wrong, f"{len(wrong)} wrong, first {wrong[:5]}"
    assert edges >= 10 and float_misses >= 1, (edges, float_misses)


def test_a_bid_at_exactly_the_floor_level_missed_the_floor():
    """Level 0.0: a bid at the price paid sells. Level 0.05: 8.00 paid and 8.40 is exactly +5%, and the float says
    0.05000000000000004, above 0.05. Both edges are held to ``EDGE_TOLERANCE`` like the target and the stop."""
    assert call(entry=8.00, bid=8.00, peak=8.80).reason is lte.LongTermExitReason.PROFIT_FLOOR
    assert (8.40 - 8.00) / 8.00 > 0.05, "the float premise of this test no longer holds"
    five = profile(level=0.05)
    assert call(entry=8.00, bid=8.40, peak=8.80, profile=five).reason is lte.LongTermExitReason.PROFIT_FLOOR
    assert call(entry=8.00, bid=8.45, peak=8.80, profile=five).reason is ExitReason.HOLD
    wrong = []
    for entry_c in range(5, 1501, 5):
        for bid_c in range(5, 3001, 5):
            at_floor = (bid_c - entry_c) * 100 <= 5 * entry_c
            peak = entry_c * 1.2 / 100.0           # always armed
            d = call(entry=entry_c / 100.0, bid=bid_c / 100.0, peak=peak, profile=five)
            # the target (+15%) and the stop (-15%) keep their own labels and are decided first
            if d.reason in (lte.LongTermExitReason.TARGET, lte.LongTermExitReason.STOP):
                continue
            if (d.reason is lte.LongTermExitReason.PROFIT_FLOOR) != at_floor:
                wrong.append((entry_c / 100.0, bid_c / 100.0, at_floor, d.reason))
    assert not wrong, f"{len(wrong)} wrong, first {wrong[:5]}"


@pytest.mark.parametrize("kw", [
    dict(sellable=None, printed_bid=None, mark=8.0),       # no bid at all
    dict(quote_age_s=31.0),                                # a stale book (the bound is 30 s)
    dict(quote_age_s=None),                                # an age nobody can read
    dict(quote_age_s=-1.0),                                # an age from the future
    dict(printed_bid=0.0),                                 # a printed bid that is not a price
    dict(sellable=math.nan),                               # a modelled price that is not a number
])
def test_the_floor_sold_off_a_stale_or_modelled_bid(kw):
    """An armed lot, the price paid on the board, and no FRESH PRINTED bid: HOLD. A stale or modelled price is never a
    fill (CLAUDE.md section 4: the tier sells only off a fresh, printed bid)."""
    d = call(entry=8.00, bid=8.00, peak=8.80, **kw)
    assert d.reason is ExitReason.HOLD and not d.should_close, (kw, d)


def test_the_floor_read_a_bid_other_than_the_lower_of_the_sellable_and_the_printed_bid():
    """``fresh_printed_bid`` is the LOWER of the sellable and the printed bid: a corrected sellable under the printed
    bid can fire a sale (it sells early at a price the venue would still pay). The floor reads the same bid as the stop."""
    assert call(entry=8.00, peak=8.80, sellable=8.00, printed_bid=8.50, mark=8.30).reason is \
        lte.LongTermExitReason.PROFIT_FLOOR
    assert call(entry=8.00, peak=8.80, sellable=8.50, printed_bid=8.00, mark=8.30).reason is \
        lte.LongTermExitReason.PROFIT_FLOOR


# ------------------------------------------------------------------- where the rung sits (it only turns a HOLD into a sale)
def _decide_before_the_floor(*, now, entry_price, mark, sellable, opened_at, expiry, next_event_date, printed_bid,
                             quote_age_s, prof, close_before_end_min):
    """``long_term_exits.decide`` as it stood at ``c349e90f``, before the profit floor: the oracle the floor is held
    equal to wherever the old function does not hold. Copied, not imported, so a change to the new function cannot
    move it."""
    from tbot.risk.exits import ExitDecision

    stale = ExitRules()
    today = now.astimezone(ET).date()
    if expiry is not None and (expiry - today).days < 0:
        return ExitDecision(ExitReason.EXPIRY, "already expired", urgency="immediate")
    if (mark is None or not math.isfinite(mark) or mark <= 0.0
            or entry_price is None or not math.isfinite(entry_price) or entry_price <= 0.0):
        return ExitDecision(ExitReason.UNPRICEABLE, "no mark available", urgency="immediate")
    if next_event_date is not None:
        lead_days = (next_event_date - today).days
        if 0 <= lead_days <= prof.event_flatten_lead_days and not lte._lot_opened_today_is_sold_today(
                prof, now, opened_at):
            bid = fresh_printed_bid(sellable, printed_bid, quote_age_s, stale)
            if bid is not None:
                return ExitDecision(
                    lte.LongTermExitReason.EVENT_FLATTEN,
                    f"{lead_days} calendar day(s) from a known Tesla earnings/deliveries date, inside the "
                    f"{prof.event_flatten_lead_days}-day lead; flattened regardless of profit or loss",
                    urgency="immediate")
            return ExitDecision(ExitReason.HOLD, f"event flatten due ({lead_days} day(s) out) but no fresh printed bid "
                                                 f"to sell against this cycle")
    if opened_at is not None:
        held_days = (now - opened_at).total_seconds() / 86400.0
        if held_days >= prof.max_hold_days:
            bid = fresh_printed_bid(sellable, printed_bid, quote_age_s, stale)
            if bid is not None:
                return ExitDecision(lte.LongTermExitReason.MAX_HOLD, f"held {held_days:.1f} calendar days, at or past "
                                    f"the {prof.max_hold_days}-day ceiling", urgency="immediate")
            return ExitDecision(ExitReason.HOLD, f"max-hold reached ({held_days:.1f} days) but no fresh printed bid to "
                                                 f"sell against this cycle")
    bid = fresh_printed_bid(sellable, printed_bid, quote_age_s, stale)
    if bid is not None:
        gain = (bid - entry_price) / entry_price
        if gain >= prof.take_profit_fraction - 1e-9:
            return ExitDecision(lte.LongTermExitReason.TARGET,
                                f"fresh printed bid ${bid:.2f} is {gain:+.1%} of the ${entry_price:.2f} paid, at or "
                                f"above the {prof.take_profit_fraction:.0%} target")
        if gain <= -prof.stop_fraction + 1e-9:
            return ExitDecision(lte.LongTermExitReason.STOP,
                                f"fresh printed bid ${bid:.2f} is {gain:+.1%} of the ${entry_price:.2f} paid, at or "
                                f"below the -{prof.stop_fraction:.0%} stop", urgency="immediate")
    due = lte._same_day_due(prof, now, opened_at, close_before_end_min)
    if due is not None:
        if bid is None:
            return ExitDecision(ExitReason.HOLD, f"same-day sale due ({due}), no fresh printed bid to sell against "
                                                 f"this cycle; held, and asked again every cycle")
        return ExitDecision(lte.LongTermExitReason.SESSION_END,
                            f"same-day sale: {due}; sold at the fresh printed bid ${bid:.2f}, "
                            f"{(bid - entry_price) / entry_price:+.1%} of the ${entry_price:.2f} paid",
                            urgency="immediate")
    if bid is None:
        return ExitDecision(ExitReason.HOLD, "no fresh printed bid to sell against this cycle")
    gain = (bid - entry_price) / entry_price
    return ExitDecision(ExitReason.HOLD, f"fresh printed bid ${bid:.2f} is {gain:+.1%} of the ${entry_price:.2f} paid; "
                                         f"inside the target/stop band")


def _grid():
    times = [at(9, 31), at(12, 0), at(15, 39, 59), at(15, 40), at(15, 45), at(16, 30),
             at(9, 31, day=dt.date(2026, 11, 25)), at(15, 40, day=dt.date(2026, 11, 27))]
    opened = [at(10, 0), at(10, 0, day=dt.date(2026, 11, 23)), at(10, 0, day=dt.date(2026, 10, 1)), None]
    bids = [None, 6.7, 6.8, 7.2, 8.0, 8.5, 9.2, 9.5, 11.5]
    peaks = [None, 8.0, 8.79, 8.80, 9.0, 11.0, 13.0]
    return [(t, o, b, w, ev, p) for t in times for o in opened for b in bids for w in (None, 20.0, 30.0)
            for ev in (None, dt.date(2026, 11, 27)) for p in peaks]


def _kw(now, opened, bid, window, event):
    return dict(now=now, entry_price=8.00, mark=8.00 if bid is None else bid, sellable=bid, opened_at=opened,
                expiry=EXPIRY, next_event_date=event, printed_bid=bid, quote_age_s=5.0)


def test_the_floor_changed_a_sale_that_already_had_its_own_label():
    """Over a grid of times, entry days, bids, windows, event dates and peaks, wherever the function of ``c349e90f`` does
    NOT hold, the new one returns the very same verdict (reason, urgency, text): the floor sits below the target, the
    stop, the event flatten, the max hold and the same-day sale, and only ever turns a HOLD into a sale. Where it did hold,
    it holds with the same text unless the lot is armed and at the floor."""
    on = profile(same_day=True)
    checked = converted = 0
    for now, opened, bid, window, event, peak in _grid():
        kw = _kw(now, opened, bid, window, event)
        want = _decide_before_the_floor(**kw, prof=on, close_before_end_min=window)
        got = lte.decide(**kw, config={}, profile=on, close_before_end_min=window, floor_peak=peak)
        checked += 1
        if want.reason is not ExitReason.HOLD:
            assert (got.reason, got.urgency, got.detail) == (want.reason, want.urgency, want.detail), \
                (now, opened, bid, window, event, peak, got)
            continue
        if got.reason is lte.LongTermExitReason.PROFIT_FLOOR:
            converted += 1
            armed = peak is not None and (peak - 8.00) * 100 >= 10 * 8.00 - 1e-9
            assert armed and bid is not None and bid <= 8.00 + 1e-9, (now, opened, bid, window, event, peak)
            assert got.should_close and got.urgency == "immediate"
        else:
            assert (got.reason, got.urgency, got.detail) == (want.reason, want.urgency, want.detail), \
                (now, opened, bid, window, event, peak, got)
    assert checked == 8 * 4 * 9 * 3 * 2 * 7
    assert converted > 100, "the grid must contain floor sales or the test is empty"


def test_the_floor_off_returned_a_different_verdict_than_before_the_floor_existed():
    """Switch OFF (``profit_floor_enabled`` False), and an armed peak at the floor: the verdict, its urgency and its text
    equal the function of ``c349e90f`` over the whole grid, whatever the peak."""
    off = profile(floor=False)
    for now, opened, bid, window, event, peak in _grid():
        kw = _kw(now, opened, bid, window, event)
        want = _decide_before_the_floor(**kw, prof=off, close_before_end_min=window)
        got = lte.decide(**kw, config={}, profile=off, close_before_end_min=window, floor_peak=peak)
        assert (got.reason, got.urgency, got.detail) == (want.reason, want.urgency, want.detail), \
            (now, opened, bid, window, event, peak)


def test_a_same_day_sale_inside_the_flatten_window_was_labelled_a_floor_sale():
    """At 15:45 (inside the 20-minute window) an armed lot at the price paid is the same-day sale, a must-fill offer at
    twice the concession: a failed fill there leaves the lot overnight, which is why that concession exists. The same
    for a lot from an earlier day."""
    d = call(now=at(15, 45), entry=8.00, bid=8.00, peak=8.80)
    assert d.reason is lte.LongTermExitReason.SESSION_END, d
    assert d.reason in MUST_FILL_REASONS
    old = call(now=at(9, 31), opened_at=at(10, 0, day=dt.date(2026, 11, 23)), entry=8.00, bid=8.00, peak=8.80)
    assert old.reason is lte.LongTermExitReason.SESSION_END, old
    # and outside the window it is the floor
    assert call(now=at(15, 39, 59), entry=8.00, bid=8.00, peak=8.80).reason is lte.LongTermExitReason.PROFIT_FLOOR


def test_a_bid_through_the_stop_was_labelled_a_floor_sale():
    """A bid at or under the -15% stop keeps its own label (and its own re-buy cool-off), armed or not: 6.80 is exactly
    -15% of 8.00 (integer cents), 6.00 is far through it."""
    for bid in (6.80, 6.40, 6.00):
        d = call(entry=8.00, bid=bid, peak=8.80)
        assert d.reason is lte.LongTermExitReason.STOP, (bid, d)
    assert call(entry=8.00, bid=6.85, peak=8.80).reason is lte.LongTermExitReason.PROFIT_FLOOR
    # and a bid at the target keeps the target, whatever the peak
    assert call(entry=8.00, bid=9.20, peak=9.20).reason is lte.LongTermExitReason.TARGET


def test_the_floor_ran_with_no_peak():
    """``floor_peak`` None (unknown: a restart, a lot with no fresh bid yet, a caller that keeps no memory): the rung is
    inert, so a lot at the price paid HOLDS, exactly as before the floor. A peak that is not a real number is unknown
    too: unknown is not armed."""
    assert call(entry=8.00, bid=8.00, peak=None).reason is ExitReason.HOLD
    kw = dict(entry=8.00, bid=8.00)
    for peak in (math.nan, math.inf, -math.inf, 0.0, -1.0, True, "8.80"):
        assert call(**kw, peak=peak).reason is ExitReason.HOLD, peak
    # a caller that omits the argument altogether (every existing caller) is the same as None
    d = lte.decide(now=at(12, 0), entry_price=8.00, mark=8.0, sellable=8.0, opened_at=at(10, 0), expiry=EXPIRY,
                   config={}, next_event_date=None, printed_bid=8.0, quote_age_s=5.0, profile=profile(),
                   close_before_end_min=20.0)
    assert d.reason is ExitReason.HOLD


def test_the_arm_and_the_level_could_not_be_changed_by_a_hand_built_profile():
    """Arm 12% and level +5% on the profile: the rung follows the profile, not a literal."""
    p = profile(arm=0.12, level=0.05)
    assert call(entry=10.00, bid=10.00, peak=11.19, profile=p).reason is ExitReason.HOLD
    assert call(entry=10.00, bid=10.00, peak=11.20, profile=p).reason is lte.LongTermExitReason.PROFIT_FLOOR
    assert call(entry=10.00, bid=10.50, peak=11.20, profile=p).reason is lte.LongTermExitReason.PROFIT_FLOOR
    assert call(entry=10.00, bid=10.55, peak=11.20, profile=p).reason is ExitReason.HOLD


# ----------------------------------------------------------------------------------- the profile read from a configuration
def test_the_floor_reason_was_not_a_member_of_the_shared_enum_or_a_must_fill_reason():
    """The reason is this strategy's own (never a member of ``ExitReason``: ``test_exits`` asserts every member is reachable
    through ``should_exit``), starts with ``long_term_`` (the ledger views find an exit order by that prefix) and is neither
    the nightly loop's ``long_term_floor`` nor a name the trade book reads by its ending."""
    value = lte.LongTermExitReason.PROFIT_FLOOR.value
    assert value == "long_term_profit_floor"
    assert value.startswith("long_term_") and value != "long_term_floor"
    assert not value.endswith(("stop", "target", "session_end"))
    assert value not in {r.value for r in ExitReason}
    assert lte.LongTermExitReason.PROFIT_FLOOR not in MUST_FILL_REASONS
    assert value not in MUST_FILL_REASONS


def test_the_floor_was_filed_as_a_profit_sale():
    """Not a profit sale: a floor sale realises at most the price paid and pays fees. It is in neither re-buy cool-off set
    of the strategy (the loss cool-off, by realised loss, holds a contract that fell under the price paid)."""
    assert lte.LongTermExitReason.PROFIT_FLOOR not in lte.COOLOFF_AFTER_PROFIT
    assert lte.LongTermExitReason.PROFIT_FLOOR not in lte.COOLOFF_NEEDS_A_GAIN


# ------------------------------------------------------------------------------------------------ the pure helpers
def test_the_peak_was_raised_by_a_stale_or_modelled_bid():
    """``next_floor_peak`` is the engine's memory step. It uses the SAME freshness as ``decide`` (30 s, printed, the lower of
    the two prices), so the arm and the sale can never use two bounds."""
    nxt = lte.next_floor_peak
    assert nxt(None, 8.50, 8.50, 5.0) == 8.50
    assert nxt(8.50, 8.90, 8.90, 5.0) == 8.90
    assert nxt(8.90, 8.20, 8.20, 5.0) == 8.90, "a lower bid never lowers the peak"
    for stale in (31.0, None, -1.0, math.nan):
        assert nxt(8.50, 9.50, 9.50, stale) == 8.50, stale            # stale: kept
        assert nxt(None, 9.50, 9.50, stale) is None, stale            # stale and nothing before: unknown
    assert nxt(8.50, None, None, 5.0) == 8.50
    assert nxt(8.50, 9.50, 0.0, 5.0) == 8.50, "a printed bid that is not a price arms nothing"
    assert nxt(8.50, 9.50, 9.00, 5.0) == 9.00, "the lower of the sellable and the printed bid"
    assert nxt(8.50, math.nan, math.nan, 5.0) == 8.50
    assert nxt(math.nan, 9.0, 9.0, 5.0) == 9.0, "an unreadable earlier peak is unknown, not a ceiling"
    # the bid it reads is, by construction, the very bid `decide` reads
    for sellable in (None, 0.0, 7.0, 9.5, math.nan):
        for printed in (None, 0.0, 8.0, 9.0, math.nan):
            for age in (None, -1.0, 0.0, 30.0, 30.1):
                want = fresh_printed_bid(sellable, printed, age, ExitRules())
                got = nxt(8.50, sellable, printed, age)
                assert got == (8.50 if want is None else max(8.50, want)), (sellable, printed, age, got, want)


def test_the_look_prices_were_not_the_rungs_own_edges():
    """``profit_floor_prices`` gives the first whole-cent bid that arms the lot and the dearest whole-cent bid that sells it,
    by the rung's own comparison (EDGE_TOLERANCE included)."""
    arm_price, floor_price = lte.profit_floor_prices(7.25, 0.10, 0.0)
    assert (arm_price, floor_price) == (7.98, 7.25)
    assert call(entry=7.25, bid=7.25, peak=arm_price).reason is lte.LongTermExitReason.PROFIT_FLOOR
    assert call(entry=7.25, bid=7.25, peak=round(arm_price - 0.01, 2)).reason is ExitReason.HOLD
    assert lte.profit_floor_prices(6.00, 0.10, 0.0) == (6.60, 6.00), "the float miss: exactly +10%"
    assert lte.profit_floor_prices(8.00, 0.10, 0.05) == (8.80, 8.40)
    assert lte.profit_floor_prices(0.0, 0.10, 0.0) == (None, None)
    assert lte.profit_floor_prices(math.nan, 0.10, 0.0) == (None, None)


def test_the_look_text_said_armed_for_a_lot_that_was_not():
    paid = 7.25
    armed = lte.profit_floor_look_text(7.99, paid, profile())
    assert armed.startswith("profit floor: armed (peak $7.99, +10.2%)") and "sells at a fresh printed bid of $7.25 or less" in armed
    not_armed = lte.profit_floor_look_text(7.60, paid, profile())
    assert not_armed.startswith("profit floor: not armed (peak $7.60, +4.8%") and "arms at a fresh printed bid of $7.98" in not_armed
    unknown = lte.profit_floor_look_text(None, paid, profile())
    assert "not armed" in unknown and "no fresh printed bid" in unknown and "$7.98" in unknown
    assert lte.profit_floor_look_text(7.99, paid, profile(floor=False)) is None
