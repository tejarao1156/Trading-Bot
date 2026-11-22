"""M-1 (P21 wave 2, 21 Nov 2026): `long_term_exits.decide` compared a float ratio with the dial.

``(bid - entry) / entry >= take_profit_fraction`` in binary floating point: a bid that is
exactly +15% of the price paid (8.00 paid, 9.20 bid) gives 0.1499999999999999 and HOLDS. The
stop's ``<= -stop_fraction`` has the same shape and the same miss at exactly -20% (8.00 paid,
6.40 bid). The rule says "sell at +15%" and "sell at -20%"; the code did not do it at the exact
edge. The oracle below is exact integer arithmetic on whole cents (no float), so it does not
share the code's mistake. Each test is named after what went wrong.
"""
import datetime as dt

from tbot.market_calendar import ET
from tbot.paper_trading.compute.long_term import LongTermProfile
from tbot.paper_trading.risk.long_term_exits import LongTermExitReason, decide
from tbot.risk.exits import ExitReason

OPENED = dt.datetime(2026, 9, 3, 10, 0, tzinfo=ET)
NOW = dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET)

# The shipped dials (CLAUDE.md section 4: take-profit 15%, stop 20%), not the 0.25 stop the older
# decide tests carry in their own PROFILE.
PROFILE = LongTermProfile(capital_dollars=2000.0, max_cost_per_contract=1000.0, min_dte=14,
                          target_dte=28, max_dte=90, take_profit_fraction=0.15,
                          stop_fraction=0.20, max_hold_days=45, max_fires_per_day=2,
                          event_flatten_lead_days=3)

TARGET_PCT = 15          # +15% of the price paid, as whole percent
STOP_PCT = 20            # -20% of the price paid, as whole percent
TICK_ABOVE_3_CENTS = 5   # the options tick above $3.00 is a nickel
TICK_BELOW_3_CENTS = 1   # and a cent below it


def _decide(entry: float, bid: float, profile=PROFILE):
    return decide(now=NOW, entry_price=entry, mark=bid, sellable=bid, opened_at=OPENED,
                  expiry=dt.date(2026, 10, 30), config={}, next_event_date=None,
                  printed_bid=bid, quote_age_s=5.0, profile=profile)


def _exact_target(entry_c: int, bid_c: int) -> bool:
    """Is the bid at or above +15% of the price paid? Integer cents, no float."""
    return (bid_c - entry_c) * 100 >= TARGET_PCT * entry_c


def _exact_stop(entry_c: int, bid_c: int) -> bool:
    """Is the bid at or below -20% of the price paid? Integer cents, no float."""
    return (entry_c - bid_c) * 100 >= STOP_PCT * entry_c


def _label(entry_c: int, bid_c: int):
    d = _decide(entry_c / 100.0, bid_c / 100.0)
    return d.reason


def _old_float_target(entry_c: int, bid_c: int) -> bool:
    """The comparison the code made before M-1, kept here only to show the sweep is not empty."""
    entry, bid = entry_c / 100.0, bid_c / 100.0
    return (bid - entry) / entry >= 0.15


def _old_float_stop(entry_c: int, bid_c: int) -> bool:
    entry, bid = entry_c / 100.0, bid_c / 100.0
    return (bid - entry) / entry <= -0.20


def _grid(top_cents: int, step_cents: int):
    return range(step_cents, top_cents + 1, step_cents)


def test_a_bid_at_exactly_plus_15_percent_missed_the_target():
    # The case from the gap hunt, stated: 9.20 is exactly +15% of 8.00.
    assert (9.20 - 8.00) / 8.00 < 0.15, "the float premise of M-1 no longer holds"
    d = _decide(8.00, 9.20)
    assert d.reason is LongTermExitReason.TARGET, d

    # Swept over the 0.05 grid: every entry and every bid on it. Whatever the exact integer
    # arithmetic calls a sale, the code sells; whatever it calls a hold, the code holds.
    wrong, edge_cases, old_misses = [], 0, 0
    for entry_c in _grid(1500, TICK_ABOVE_3_CENTS):
        for bid_c in _grid(2500, TICK_ABOVE_3_CENTS):
            want = _exact_target(entry_c, bid_c)
            got = _label(entry_c, bid_c) is LongTermExitReason.TARGET
            if want and (bid_c - entry_c) * 100 == TARGET_PCT * entry_c:
                edge_cases += 1
                old_misses += not _old_float_target(entry_c, bid_c)
            if got != want:
                wrong.append((entry_c / 100.0, bid_c / 100.0, want, got))
    assert not wrong, f"{len(wrong)} wrong, first: {wrong[:5]}"
    assert edge_cases == 15, "the sweep must contain the 15 exact +15% bids of the 0.05 grid"
    assert old_misses >= 1, "the sweep must contain a bid the float comparison missed"


def test_a_bid_at_exactly_minus_20_percent_missed_the_stop():
    assert (6.40 - 8.00) / 8.00 > -0.20, "the float premise of M-1 no longer holds"
    d = _decide(8.00, 6.40)
    assert d.reason is LongTermExitReason.STOP, d
    assert d.urgency == "immediate"

    wrong, edge_cases, old_misses = [], 0, 0
    for entry_c in _grid(1500, TICK_ABOVE_3_CENTS):
        for bid_c in _grid(2500, TICK_ABOVE_3_CENTS):
            want = _exact_stop(entry_c, bid_c)
            got = _label(entry_c, bid_c) is LongTermExitReason.STOP
            if want and (entry_c - bid_c) * 100 == STOP_PCT * entry_c:
                edge_cases += 1
                old_misses += not _old_float_stop(entry_c, bid_c)
            if got != want:
                wrong.append((entry_c / 100.0, bid_c / 100.0, want, got))
    assert not wrong, f"{len(wrong)} wrong, first: {wrong[:5]}"
    assert edge_cases == 60, "the sweep must contain the 60 exact -20% bids of the 0.05 grid"
    assert old_misses >= 1, "the sweep must contain a bid the float comparison missed"


def test_a_bid_one_tick_inside_the_target_still_held():
    # 8.00 paid: the target bid is 9.20; one nickel inside it is 9.15 and must HOLD.
    d = _decide(8.00, 9.15)
    assert d.reason is ExitReason.HOLD, d

    # Every exact edge on the grid: the bid one tick inside holds. Above $3 the tick is a nickel,
    # below it a cent (the options tick); both are swept.
    checked = 0
    for entry_c in _grid(1500, TICK_BELOW_3_CENTS):
        edge_c, rem = divmod(entry_c * (100 + TARGET_PCT), 100)
        if rem:
            continue                      # the exact edge is not a whole cent: no exact bid
        tick = TICK_BELOW_3_CENTS if edge_c < 300 else TICK_ABOVE_3_CENTS
        if edge_c % tick:
            continue                      # the edge is not on the tick grid for its price
        assert _label(entry_c, edge_c) is LongTermExitReason.TARGET, (entry_c, edge_c)
        inside = _label(entry_c, edge_c - tick)
        assert inside is not LongTermExitReason.TARGET, (entry_c / 100.0, (edge_c - tick) / 100.0)
        checked += 1
    assert checked == 26      # the exact +15% edges that sit on their own tick grid


def test_a_bid_one_tick_inside_the_stop_still_held():
    # 8.00 paid: the stop bid is 6.40; one nickel inside it is 6.45 and must HOLD.
    d = _decide(8.00, 6.45)
    assert d.reason is ExitReason.HOLD, d

    checked = 0
    for entry_c in _grid(1500, TICK_BELOW_3_CENTS):
        edge_c, rem = divmod(entry_c * (100 - STOP_PCT), 100)
        if rem:
            continue
        tick = TICK_BELOW_3_CENTS if edge_c < 300 else TICK_ABOVE_3_CENTS
        if edge_c % tick or edge_c - tick < 1:
            continue
        assert _label(entry_c, edge_c) is LongTermExitReason.STOP, (entry_c, edge_c)
        inside = _label(entry_c, edge_c + tick)
        assert inside is not LongTermExitReason.STOP, (entry_c / 100.0, (edge_c + tick) / 100.0)
        checked += 1
    assert checked == 120     # the exact -20% edges that sit on their own tick grid


def test_the_cent_grid_below_three_dollars_matches_exact_arithmetic_at_both_edges():
    """Below $3 the tick is a cent: sweep every entry and bid on whole cents there."""
    wrong = []
    for entry_c in _grid(300, TICK_BELOW_3_CENTS):
        # Only bids within a few cents of either edge matter; the rest cannot change a label.
        lo = max(1, entry_c * (100 - STOP_PCT) // 100 - 3)
        hi = entry_c * (100 + TARGET_PCT) // 100 + 3
        for bid_c in range(lo, hi + 1):
            reason = _label(entry_c, bid_c)
            if (reason is LongTermExitReason.TARGET) != _exact_target(entry_c, bid_c):
                wrong.append(("target", entry_c / 100.0, bid_c / 100.0, reason))
            if (reason is LongTermExitReason.STOP) != _exact_stop(entry_c, bid_c):
                wrong.append(("stop", entry_c / 100.0, bid_c / 100.0, reason))
    assert not wrong, f"{len(wrong)} wrong, first: {wrong[:5]}"


def test_a_bid_off_the_grid_just_short_of_the_edge_still_held():
    """The tolerance is far below a tick: a bid a tenth of a cent short of the edge holds."""
    assert _decide(8.00, 9.199).reason is ExitReason.HOLD       # 0.1 cent under +15%
    assert _decide(8.00, 6.401).reason is ExitReason.HOLD       # 0.1 cent over -20%
    assert _decide(8.00, 9.2001).reason is LongTermExitReason.TARGET
    assert _decide(8.00, 6.3999).reason is LongTermExitReason.STOP


def test_the_labels_and_the_precedence_did_not_move():
    """The label text is the engine's and the page's: it is the same words at the exact edge."""
    t = _decide(8.00, 9.20)
    assert t.detail == ("fresh printed bid $9.20 is +15.0% of the $8.00 paid, at or above the "
                        "15% target")
    s = _decide(8.00, 6.40)
    assert s.detail == ("fresh printed bid $6.40 is -20.0% of the $8.00 paid, at or below the "
                        "-20% stop")
    # The target is read before the stop, so a lot cannot be both (the fractions are positive).
    assert t.reason is LongTermExitReason.TARGET and s.reason is LongTermExitReason.STOP


def test_the_edge_tolerance_is_between_float_noise_and_a_tick():
    """The margin must absorb float error (about 1e-16) and stay far below one tick as a fraction
    of the price paid: one cent on the dearest premium the bot may buy ($50, the bound of
    ``long_term_max_cost_per_contract``) is 2e-4. Both ends are pinned, so neither a zero
    tolerance (the defect) nor a tick-sized one can be put in unseen."""
    from tbot.paper_trading.risk.long_term_exits import EDGE_TOLERANCE

    tolerance = EDGE_TOLERANCE
    assert 1e-12 <= tolerance <= 1e-6
    smallest_tick_as_a_fraction = 0.01 / 50.0
    assert tolerance <= smallest_tick_as_a_fraction / 1000.0
