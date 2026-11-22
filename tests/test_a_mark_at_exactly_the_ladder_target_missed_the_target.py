"""P21 wave 2 (21 Nov 2026), the shared ladder: ``should_exit`` compared a float ratio with the dial.

M-1 fixed ``long_term_exits.decide`` (``tests/test_a_bid_at_exactly_the_target_missed_the_target.py``).
The shared ladder, ``tbot.risk.exits.should_exit``, has the same two comparisons:
``(mark - entry) / entry >= target_fraction`` and ``(sellable - entry) / entry <= -stop_fraction``,
in binary floating point. A mark at exactly +50% of the price paid (2.52 paid, 3.78 mark) gives
0.4999999999999999 and holds; a bid at exactly -25% (4.00 paid, 3.00 bid is exact, but 0.60 paid and
0.45 bid is not) misses the same way. The ladder serves ``opening_drive``, ``macd_rsi`` and
``signal_desk`` (all shadow tier today), and the rule-loop replay sells a virtual ``long_term`` lot
through it with its own target (0.15) and stop (0.20).

The oracle is exact integer arithmetic on whole cents, so it does not share the code's mistake.
"""
import datetime as dt
from dataclasses import replace

import pytest

from tbot.market_calendar import ET
from tbot.risk.exits import EDGE_TOLERANCE, ExitReason, ExitRules, should_exit

NOW = dt.datetime(2026, 9, 4, 11, 0, tzinfo=ET)        # mid-session, well clear of the close
EXPIRY = dt.date(2026, 9, 18)

# (target %, stop %): the live pair (PROFIT-TURN: target 0.50, stop 0.25), the pair the rule-loop
# replay gives a long_term virtual lot (target 0.15, stop 0.20), and the ladder's own defaults.
PAIRS = [(50, 25), (15, 20), (50, 50)]
# Exact-edge bids on the 0.05 grid (entries $0.05 to $15.00, bids to $29.95) and how many of them
# the old float comparison missed, measured with plain arithmetic: (exact target cases, missed,
# exact stop cases, missed).
OLD_MISSES = {(50, 25): (150, 60, 75, 29), (15, 20): (15, 6, 60, 25), (50, 50): (150, 60, 150, 0)}
GRID = range(5, 1501, 5)
BID_GRID = range(5, 3000, 5)


def _rules(target_pct: int, stop_pct: int) -> ExitRules:
    return ExitRules(target_fraction=target_pct / 100.0, stop_fraction=stop_pct / 100.0)


def _reason(entry_c: int, price_c: int, rules: ExitRules, *, bid: bool = True):
    entry, price = entry_c / 100.0, price_c / 100.0
    return should_exit(now=NOW, entry_price=entry, mark=price, opened_at=NOW, expiry=EXPIRY,
                       sellable=price if bid else None, rules=rules).reason


def _exact_target(entry_c: int, price_c: int, pct: int) -> bool:
    return (price_c - entry_c) * 100 >= pct * entry_c


def _exact_stop(entry_c: int, price_c: int, pct: int) -> bool:
    return (entry_c - price_c) * 100 >= pct * entry_c


def _near_an_edge(entry_c: int, price_c: int, target_pct: int, stop_pct: int) -> bool:
    """Only prices within 15 cents of either edge can change a label; the rest are far from both."""
    up = entry_c * (100 + target_pct) / 100.0
    down = entry_c * (100 - stop_pct) / 100.0
    return abs(price_c - up) <= 15 or abs(price_c - down) <= 15


@pytest.mark.parametrize("target_pct,stop_pct", PAIRS)
def test_a_mark_at_exactly_the_ladder_target_missed_the_target(target_pct, stop_pct):
    rules = _rules(target_pct, stop_pct)
    # The case the page's own docstring already knew about: 2.52 paid, 3.78 mark, +50%.
    if target_pct == 50:
        assert (3.78 - 2.52) / 2.52 < 0.50, "the float premise no longer holds"
        assert _reason(252, 378, rules) is ExitReason.TARGET

    wrong, edge_cases, old_misses = [], 0, 0
    for entry_c in GRID:
        for price_c in BID_GRID:
            if not _near_an_edge(entry_c, price_c, target_pct, stop_pct):
                continue
            want = _exact_target(entry_c, price_c, target_pct)
            got = _reason(entry_c, price_c, rules) is ExitReason.TARGET
            if (price_c - entry_c) * 100 == target_pct * entry_c:
                edge_cases += 1
                old_misses += not (((price_c / 100.0) - (entry_c / 100.0)) / (entry_c / 100.0)
                                   >= target_pct / 100.0)
            if got != want:
                wrong.append((entry_c / 100.0, price_c / 100.0, want, got))
    assert not wrong, f"{len(wrong)} wrong, first: {wrong[:5]}"
    cases, missed, _, _ = OLD_MISSES[(target_pct, stop_pct)]
    assert (edge_cases, old_misses) == (cases, missed)


@pytest.mark.parametrize("target_pct,stop_pct", PAIRS)
@pytest.mark.parametrize("on_bid", [True, False], ids=["the bid", "the mark when no bid reads"])
def test_a_bid_at_exactly_the_ladder_stop_missed_the_stop(target_pct, stop_pct, on_bid):
    rules = _rules(target_pct, stop_pct)
    wrong, edge_cases, old_misses = [], 0, 0
    for entry_c in GRID:
        for price_c in BID_GRID:
            if not _near_an_edge(entry_c, price_c, target_pct, stop_pct):
                continue
            want = _exact_stop(entry_c, price_c, stop_pct)
            got = _reason(entry_c, price_c, rules, bid=on_bid) is ExitReason.STOP
            if (entry_c - price_c) * 100 == stop_pct * entry_c:
                edge_cases += 1
                old_misses += not (((price_c / 100.0) - (entry_c / 100.0)) / (entry_c / 100.0)
                                   <= -(stop_pct / 100.0))
            if got != want:
                wrong.append((entry_c / 100.0, price_c / 100.0, want, got))
    assert not wrong, f"{len(wrong)} wrong, first: {wrong[:5]}"
    _, _, cases, missed = OLD_MISSES[(target_pct, stop_pct)]
    assert (edge_cases, old_misses) == (cases, missed)


@pytest.mark.parametrize("target_pct,stop_pct", PAIRS)
def test_a_price_one_tick_inside_either_edge_still_held(target_pct, stop_pct):
    """One tick inside an edge (a cent under $3, a nickel above: the options tick) holds."""
    rules = _rules(target_pct, stop_pct)
    checked_up = checked_down = 0
    for entry_c in range(1, 1501):
        up_c, rem = divmod(entry_c * (100 + target_pct), 100)
        if not rem:
            tick = 1 if up_c < 300 else 5
            if up_c % tick == 0:
                assert _reason(entry_c, up_c, rules) is ExitReason.TARGET, (entry_c, up_c)
                inside = _reason(entry_c, up_c - tick, rules)
                assert inside is not ExitReason.TARGET, (entry_c / 100.0, (up_c - tick) / 100.0)
                checked_up += 1
        down_c, rem = divmod(entry_c * (100 - stop_pct), 100)
        if not rem and down_c >= 1:
            tick = 1 if down_c < 300 else 5
            if down_c % tick == 0:
                assert _reason(entry_c, down_c, rules) is ExitReason.STOP, (entry_c, down_c)
                inside = _reason(entry_c, down_c + tick, rules)
                assert inside is not ExitReason.STOP, (entry_c / 100.0, (down_c + tick) / 100.0)
                checked_down += 1
    assert checked_up >= 20 and checked_down >= 20, (checked_up, checked_down)


def test_a_price_a_tenth_of_a_cent_short_of_the_ladder_edge_still_held():
    """The margin is far below a tick: 0.1 cent short of the edge holds, 0.01 cent past it sells."""
    rules = _rules(50, 25)
    def reason(price):
        return should_exit(now=NOW, entry_price=8.00, mark=price, opened_at=NOW, expiry=EXPIRY,
                           sellable=price, rules=rules).reason
    assert reason(11.999) is ExitReason.HOLD           # +50% would be 12.00
    assert reason(6.001) is ExitReason.HOLD            # -25% would be 6.00
    assert reason(12.0001) is ExitReason.TARGET
    assert reason(5.9999) is ExitReason.STOP


def test_the_ladder_labels_did_not_move():
    rules = _rules(50, 25)
    t = should_exit(now=NOW, entry_price=8.00, mark=12.00, opened_at=NOW, expiry=EXPIRY,
                    sellable=12.00, rules=rules)
    assert t.reason is ExitReason.TARGET
    assert t.detail == "+50% against a +50% target"
    s = should_exit(now=NOW, entry_price=8.00, mark=6.00, opened_at=NOW, expiry=EXPIRY,
                    sellable=6.00, rules=rules)
    assert s.reason is ExitReason.STOP
    assert s.detail == "-25% on the bid against a -25% stop (the mark shows -25%)"


def test_a_trailing_stop_that_holds_the_position_open_still_suppresses_the_target_at_the_edge():
    """The edge fix did not touch S4: a live trail holding the lot open still gives TARGET back to
    the trail, now at the exact edge too."""
    rules = replace(_rules(50, 25), trailing_enabled=True)
    held = should_exit(now=NOW, entry_price=8.00, mark=12.00, opened_at=NOW, expiry=EXPIRY,
                       sellable=12.00, rules=rules, trail_stop=8.50, trail_sized_this_cycle=True)
    assert held.reason is not ExitReason.TARGET
    frozen = should_exit(now=NOW, entry_price=8.00, mark=12.00, opened_at=NOW, expiry=EXPIRY,
                         sellable=12.00, rules=rules, trail_stop=8.50, trail_sized_this_cycle=False)
    assert frozen.reason is ExitReason.TARGET


def test_the_ladder_margin_is_the_one_m1_gave_long_term():
    """One tolerance for both ladders, pinned: neither module may drift from the other. Written
    once per module so that either commit reverts alone."""
    from tbot.paper_trading.risk.long_term_exits import EDGE_TOLERANCE as LONG_TERM_TOLERANCE

    assert EDGE_TOLERANCE == LONG_TERM_TOLERANCE
    tolerance = EDGE_TOLERANCE
    assert 1e-12 <= tolerance <= 1e-6
    assert tolerance <= (0.01 / 50.0) / 1000.0
