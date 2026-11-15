"""The standing VRP shadow arm's pure compute layer (S4, 8 Nov 2026 backlog item).

``tbot.shadow_learning.research.vrp_shadow`` builds eight hypothetical short-premium structures off a chain
snapshot, prices them pessimistically (SELL at bid, BUY at ask to open; the reverse to close),
and says when a session's flatten cutoff has arrived. Every test here works on a hand-built
snapshot -- never the network, never a database.
"""
from __future__ import annotations

import dataclasses
import datetime as dt

import pytest

from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.market_calendar import ET
from tbot.shadow_learning.research.vrp_shadow import (
    MAX_SNAPSHOT_AGE_S,
    MIN_QUOTABLE_IN_EXPIRY,
    STRUCTURES,
    StructurePlan,
    _safe_to_open_structure,
    build_structures,
    flatten_reached,
    front_expiry,
    reprice,
)

ASOF = dt.date(2026, 11, 9)          # a Monday
FRONT_EXPIRY = dt.date(2026, 11, 14)  # 5 DTE from ASOF
SPOT = 400.0

# call strike -> (mid, delta); spread is a flat $0.10 (bid = mid-0.05, ask = mid+0.05)
_CALLS = {
    380.0: (25.0, 0.92), 385.0: (21.0, 0.85), 390.0: (17.0, 0.76), 395.0: (13.5, 0.65),
    400.0: (10.5, 0.50), 405.0: (7.8, 0.35), 410.0: (5.5, 0.24), 415.0: (3.7, 0.18),
    420.0: (2.4, 0.12),
}
# put strike -> (mid, abs(delta)); delta is stored negative, as the real parsers do
_PUTS = {
    380.0: (2.0, 0.12), 385.0: (2.8, 0.18), 390.0: (3.9, 0.24), 395.0: (5.3, 0.35),
    400.0: (7.0, 0.50), 405.0: (9.2, 0.65), 410.0: (11.8, 0.76), 415.0: (14.8, 0.85),
    420.0: (18.2, 0.92),
}


def _quote(*, right: str, strike: float, expiry: dt.date, mid: float, delta: float,
          occ_suffix: str = "") -> OptionQuote:
    signed_delta = delta if right == "C" else -delta
    return OptionQuote(
        occ_symbol=f"TSLA{expiry:%y%m%d}{right}{int(strike * 1000):08d}{occ_suffix}",
        root="TSLA", expiry=expiry, right=right, strike=strike,
        bid=round(mid - 0.05, 2), ask=round(mid + 0.05, 2), bid_size=10.0, ask_size=10.0,
        last=mid, volume=100.0, open_interest=500.0, iv=0.45,
        delta=signed_delta, gamma=0.01, theta=-0.05, vega=0.1,
    )


def _full_chain(*, expiry: dt.date = FRONT_EXPIRY, spot: float = SPOT,
                skip_calls: frozenset[float] = frozenset(),
                skip_puts: frozenset[float] = frozenset()) -> ChainSnapshot:
    quotes = []
    for strike, (mid, delta) in _CALLS.items():
        if strike not in skip_calls:
            quotes.append(_quote(right="C", strike=strike, expiry=expiry, mid=mid, delta=delta))
    for strike, (mid, delta) in _PUTS.items():
        if strike not in skip_puts:
            quotes.append(_quote(right="P", strike=strike, expiry=expiry, mid=mid, delta=delta))
    now = dt.datetime(2026, 11, 9, 15, 0, tzinfo=dt.UTC)
    return ChainSnapshot(source="test", snapshot_ts=now, ingest_ts=now, spot=spot, quotes=quotes)


# --------------------------------------------------------------------------- front_expiry

def test_front_expiry_picks_the_nearest_expiry_with_enough_quotable_rows():
    snap = _full_chain()
    assert front_expiry(snap, ASOF) == FRONT_EXPIRY


def test_front_expiry_skips_a_thin_expiry_for_a_deeper_one_with_enough_rows():
    thin = dt.date(2026, 11, 10)
    thin_quotes = [_quote(right="C", strike=400.0, expiry=thin, mid=5.0, delta=0.5)]
    rich = _full_chain().quotes
    now = dt.datetime(2026, 11, 9, 15, 0, tzinfo=dt.UTC)
    snap = ChainSnapshot(source="test", snapshot_ts=now, ingest_ts=now, spot=SPOT,
                         quotes=thin_quotes + rich)
    assert len(thin_quotes) < MIN_QUOTABLE_IN_EXPIRY
    assert front_expiry(snap, ASOF) == FRONT_EXPIRY


def test_front_expiry_is_none_when_nothing_in_range_is_usable():
    far_out = dt.date(2027, 3, 1)      # outside MIN_DTE..MAX_DTE
    snap = _full_chain(expiry=far_out)
    assert front_expiry(snap, ASOF) is None


# --------------------------------------------------------------------------- build_structures

def test_all_eight_structures_build_on_a_full_chain():
    snap = _full_chain()
    plans = build_structures(snap, ASOF)
    assert set(plans) == set(STRUCTURES)
    for name in STRUCTURES:
        assert isinstance(plans[name], StructurePlan), f"{name}: {plans[name]!r}"


def test_short_straddle_sells_the_at_the_money_call_and_put():
    plans = build_structures(_full_chain(), ASOF)
    plan = plans["short_straddle"]
    assert {(leg.strike, leg.right, leg.action) for leg in plan.legs} == {
        (400.0, "C", "SELL"), (400.0, "P", "SELL")}
    # bid(400C)=10.45, bid(400P)=6.95 -> credit = (10.45+6.95)*100
    assert plan.credit_received == pytest.approx(1740.0)


def test_short_strangle_25d_picks_the_nearest_to_25_percent_delta_each_side():
    plans = build_structures(_full_chain(), ASOF)
    plan = plans["short_strangle_25d"]
    strikes = {leg.strike for leg in plan.legs}
    assert strikes == {410.0, 390.0}
    assert all(leg.action == "SELL" for leg in plan.legs)
    # bid(410C)=5.45, bid(390P)=3.85
    assert plan.credit_received == pytest.approx(930.0)


def test_short_strangle_16d_picks_the_nearest_to_16_percent_delta_each_side():
    plans = build_structures(_full_chain(), ASOF)
    plan = plans["short_strangle_16d"]
    strikes = {leg.strike for leg in plan.legs}
    assert strikes == {415.0, 385.0}
    assert plan.credit_received == pytest.approx(640.0)   # bid(415C)=3.65, bid(385P)=2.75


def test_bear_call_credit_spread_sells_the_25d_call_and_buys_the_wing_above():
    plans = build_structures(_full_chain(), ASOF)
    plan = plans["bear_call_credit_spread"]
    by_strike = {leg.strike: leg for leg in plan.legs}
    assert by_strike[410.0].action == "SELL"
    assert by_strike[415.0].action == "BUY"
    # 545 (sell bid 410C) - 375 (buy ask 415C)
    assert plan.credit_received == pytest.approx(170.0)


def test_bull_put_credit_spread_sells_the_25d_put_and_buys_the_wing_below():
    plans = build_structures(_full_chain(), ASOF)
    plan = plans["bull_put_credit_spread"]
    by_strike = {leg.strike: leg for leg in plan.legs}
    assert by_strike[390.0].action == "SELL"
    assert by_strike[385.0].action == "BUY"
    assert plan.credit_received == pytest.approx(100.0)   # 385 (sell) - 285 (buy)


def test_iron_condor_combines_the_same_legs_as_the_two_vertical_spreads():
    plans = build_structures(_full_chain(), ASOF)
    condor = plans["iron_condor"]
    call_spread = plans["bear_call_credit_spread"]
    put_spread = plans["bull_put_credit_spread"]
    assert set(condor.legs) == set(call_spread.legs) | set(put_spread.legs)
    assert condor.credit_received == pytest.approx(
        call_spread.credit_received + put_spread.credit_received)


def test_iron_butterfly_sells_the_straddle_and_buys_wings_either_side():
    plans = build_structures(_full_chain(), ASOF)
    plan = plans["iron_butterfly"]
    # 400 carries BOTH a short call and a short put leg, so the key must include `right`.
    by_strike = {(leg.strike, leg.right): leg for leg in plan.legs}
    assert by_strike[(400.0, "C")].action == "SELL"
    assert by_strike[(400.0, "P")].action == "SELL"
    assert by_strike[(405.0, "C")].action == "BUY"
    assert by_strike[(395.0, "P")].action == "BUY"
    straddle = plans["short_straddle"]
    assert plan.credit_received == pytest.approx(420.0)
    assert straddle.credit_received > plan.credit_received   # the wings cost premium


def test_cash_secured_put_is_a_single_short_leg_at_the_money():
    plans = build_structures(_full_chain(), ASOF)
    plan = plans["cash_secured_put"]
    assert len(plan.legs) == 1
    leg = plan.legs[0]
    assert leg.right == "P" and leg.strike == 400.0 and leg.action == "SELL"
    assert plan.credit_received == pytest.approx(695.0)


def test_no_front_expiry_gives_every_structure_a_reason_not_a_plan():
    snap = _full_chain(expiry=dt.date(2027, 3, 1))
    plans = build_structures(snap, ASOF)
    assert set(plans) == set(STRUCTURES)
    for name in STRUCTURES:
        assert isinstance(plans[name], str), f"{name} unexpectedly built: {plans[name]!r}"


def test_missing_atm_pair_only_breaks_the_two_structures_that_need_it():
    # No strike has both a quotable call and a quotable put: calls stop at 395, puts start at 400.
    snap = _full_chain(skip_calls=frozenset({400.0, 405.0, 410.0, 415.0, 420.0}),
                       skip_puts=frozenset({380.0, 385.0, 390.0, 395.0}))
    plans = build_structures(snap, ASOF)
    assert isinstance(plans["short_straddle"], str)
    assert isinstance(plans["iron_butterfly"], str)
    # Strangles and verticals don't need an at-the-money pair, just a near-delta strike each
    # side -- they must still build even though the straddle cannot.
    assert isinstance(plans["short_strangle_25d"], StructurePlan)
    assert isinstance(plans["cash_secured_put"], StructurePlan)   # falls back to short_put25


def test_missing_call_wing_breaks_only_the_structures_that_need_a_call_wing():
    # Remove every call strike above the 25-delta short strike (410): no wing exists beyond it.
    snap = _full_chain(skip_calls=frozenset({415.0, 420.0}))
    plans = build_structures(snap, ASOF)
    assert isinstance(plans["bear_call_credit_spread"], str)
    assert isinstance(plans["iron_condor"], str)
    # Unaffected: the straddle/butterfly wing off the ATM 400 strike only needs 405, still there.
    assert isinstance(plans["short_straddle"], StructurePlan)
    assert isinstance(plans["iron_butterfly"], StructurePlan)
    assert isinstance(plans["bull_put_credit_spread"], StructurePlan)


# --------------------------------------------------------------------------- reprice

def test_reprice_buys_back_sold_legs_at_the_ask_and_sells_bought_legs_at_the_bid():
    plans = build_structures(_full_chain(), ASOF)
    plan = plans["bear_call_credit_spread"]   # SELL 410C, BUY 415C
    # Move the book: 410C now 6.00 mid (bid 5.95/ask 6.05), 415C now 3.00 (bid 2.95/ask 3.05)
    moved = []
    for q in _full_chain().quotes:
        if q.strike == 410.0 and q.right == "C":
            moved.append(dataclasses.replace(q, bid=5.95, ask=6.05))
        elif q.strike == 415.0 and q.right == "C":
            moved.append(dataclasses.replace(q, bid=2.95, ask=3.05))
        else:
            moved.append(q)
    now = dt.datetime(2026, 11, 9, 15, 30, tzinfo=dt.UTC)
    snap2 = ChainSnapshot(source="test", snapshot_ts=now, ingest_ts=now, spot=SPOT, quotes=moved)
    debit = reprice(plan, snap2)
    # buy back 410C at its ask (6.05) = 605; sell 415C at its bid (2.95) = 295
    assert debit == pytest.approx(605.0 - 295.0)


def test_reprice_is_none_when_a_leg_vanished_from_the_book():
    plans = build_structures(_full_chain(), ASOF)
    plan = plans["short_straddle"]
    snap_without_puts = _full_chain(skip_puts=frozenset(_PUTS))
    assert reprice(plan, snap_without_puts) is None


def test_reprice_is_none_when_a_leg_became_one_sided():
    plans = build_structures(_full_chain(), ASOF)
    plan = plans["cash_secured_put"]
    quotes = list(_full_chain().quotes)
    broken = []
    for q in quotes:
        if q.strike == 400.0 and q.right == "P":
            broken.append(dataclasses.replace(q, bid=0.0, ask=0.0))
        else:
            broken.append(q)
    now = dt.datetime(2026, 11, 9, 15, 30, tzinfo=dt.UTC)
    snap = ChainSnapshot(source="test", snapshot_ts=now, ingest_ts=now, spot=SPOT, quotes=broken)
    assert reprice(plan, snap) is None


# --------------------------------------------------------------------------- flatten_reached

def test_flatten_not_reached_well_before_the_close():
    at = dt.datetime(2026, 11, 9, 11, 0, tzinfo=ET)   # 11:00 ET, a normal Monday
    assert flatten_reached(at) is False


def test_flatten_reached_at_the_cutoff():
    # A normal day closes 16:00 ET; FLATTEN_BEFORE_CLOSE_MIN=20 -> cutoff 15:40 ET.
    at = dt.datetime(2026, 11, 9, 15, 40, tzinfo=ET)
    assert flatten_reached(at) is True


def test_flatten_not_yet_one_minute_before_the_cutoff():
    at = dt.datetime(2026, 11, 9, 15, 39, tzinfo=ET)
    assert flatten_reached(at) is False


def test_flatten_reached_is_true_on_a_weekend_so_an_open_structure_is_not_stuck_forever():
    # S4-FLATTEN-WEEKEND, 10 Nov 2026: `flatten_reached` used to return `None` on a
    # non-trading day. The one live caller, `app.py`'s own
    # `reached = bool(_vrp_flatten_reached(at))`, collapses `None` into `False` -- "not
    # reached yet" -- so a structure still open going into a weekend was never flattened and
    # stayed open forever, resolved by nothing. `True` is the honest, definite answer: there
    # is no session today to measure a cutoff against, and a structure still open on a day
    # with no session is overdue, not merely unanswerable.
    saturday = dt.datetime(2026, 11, 7, 12, 0, tzinfo=ET)
    assert flatten_reached(saturday) is True
    # Mirrors app.py's own call site exactly, to prove the "stuck open forever" symptom is
    # actually gone at the one place it was ever observed, not just at this function's own
    # return value.
    assert bool(flatten_reached(saturday)) is True


def test_flatten_reached_is_true_on_an_exchange_holiday_too():
    # Not just a weekend: any day the exchange calendar says has no session (CLAUDE.md
    # section 1 -- holidays come from the calendar, never a hand-rolled weekday check).
    # Thanksgiving 2026 is Thursday 26 November, a full NYSE closure.
    thanksgiving = dt.datetime(2026, 11, 26, 12, 0, tzinfo=ET)
    assert flatten_reached(thanksgiving) is True


def test_flatten_reached_refuses_a_naive_datetime():
    with pytest.raises(ValueError):
        flatten_reached(dt.datetime(2026, 11, 9, 11, 0))


# --------------------------------------------------------------------- _safe_to_open_structure

# A weekday the market is genuinely open, used by every "allow"/isolation case below so only
# the one condition under test is ever the reason for a refusal.
_IN_SESSION = dt.datetime(2026, 11, 9, 10, 0, tzinfo=ET)     # 10:00 ET, a normal Monday


def test_safe_to_open_structure_refuses_outside_market_hours():
    # Reproduces the real bug exactly: this arm's first live day opened all 8 of its
    # structures at 02:40 ET -- hours before the open -- on an otherwise ordinary trading
    # Monday. The snapshot itself is perfectly fresh, so only the session check can be why
    # this refuses.
    before_open = dt.datetime(2026, 11, 9, 2, 40, tzinfo=ET)
    snap = _full_chain()
    assert snap.data_age_s <= MAX_SNAPSHOT_AGE_S
    assert _safe_to_open_structure(before_open, snap) is False


def test_safe_to_open_structure_refuses_a_stale_snapshot():
    # In session, on a real trading day -- but the book is older than MAX_SNAPSHOT_AGE_S
    # (restated from R9's own max_chain_staleness_s ceiling, 1200s/20 minutes).
    fresh = _full_chain()
    stale = dataclasses.replace(
        fresh, ingest_ts=fresh.ingest_ts + dt.timedelta(seconds=MAX_SNAPSHOT_AGE_S + 1.0))
    assert stale.data_age_s > MAX_SNAPSHOT_AGE_S
    assert _safe_to_open_structure(_IN_SESSION, stale) is False


def test_safe_to_open_structure_refuses_a_non_trading_day():
    saturday = dt.datetime(2026, 11, 7, 10, 0, tzinfo=ET)
    snap = _full_chain()
    assert snap.data_age_s <= MAX_SNAPSHOT_AGE_S
    assert _safe_to_open_structure(saturday, snap) is False


def test_safe_to_open_structure_allows_when_in_session_fresh_and_a_trading_day():
    snap = _full_chain()
    assert snap.data_age_s <= MAX_SNAPSHOT_AGE_S
    assert _safe_to_open_structure(_IN_SESSION, snap) is True


def test_safe_to_open_structure_refuses_a_naive_datetime():
    with pytest.raises(ValueError):
        _safe_to_open_structure(dt.datetime(2026, 11, 9, 10, 0), _full_chain())
