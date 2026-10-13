"""QUICK-PROFIT: the exit ladder's small take-profit (operator override, 5 Oct 2026).

Why it exists. Of 49 counted Webull trades only 5 reached the +50% target, and the
22 two-hour time exits lost $16.43 each (docs/audit/research/entry-timing.md,
"RESULT of the third look"). The operator, on paper money, asked for a position that
is up a little to be SOLD instead of waiting for +50% or the clock. The semantics:

* a new exit reason ``quick_profit`` -- a long, single-leg lot is sold when the BID
  (the price the position can actually be sold at, ``sellable``) is at least the price
  paid plus ``quick_profit_dollars`` per contract;
* it sits where TARGET sits in the precedence list, so everything that outranks the
  target outranks it, and the old +50% target stays as the ceiling;
* with the switch off the ladder gives EXACTLY the old decision (Requirement Zero), proved
  here against the 11 recorded Webull round trips with decisions frozen from the
  pre-change code.

Every test is named after the mistake it prevents.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pytest

from tbot.market_calendar import ET
from tbot.risk.exits import ExitReason, ExitRules, should_exit

NOW = dt.datetime(2026, 10, 6, 11, 0, tzinfo=ET)          # a Tuesday, mid-session
EXPIRY = dt.date(2026, 10, 16)
ON = ExitRules(quick_profit_enabled=True, quick_profit_dollars=12.0)
OFF = ExitRules(quick_profit_enabled=False, quick_profit_dollars=12.0)

FIXTURE = (Path(__file__).resolve().parent / "fixtures" / "exit_arms_eleven_paths.json")


def decide(**kw):
    # `quote_age_s`: the tier is withheld on a quote of unknown age (QUICK-PROFIT-2), so a test
    # that is about the dollar arithmetic says its quote is five seconds old.
    base = dict(now=NOW, entry_price=0.95, mark=0.95, sellable=0.95,
                opened_at=NOW - dt.timedelta(minutes=20), expiry=EXPIRY,
                theta=-0.01, rules=ON, quote_age_s=5.0)
    base.update(kw)
    return should_exit(**base)


# ---------------------------------------------------------------- the rule itself
def test_a_position_up_twelve_dollars_waited_for_the_fifty_percent_target():
    """The mistake: a lot up $12 a contract sat there until +50% or the clock.

    Paid 0.95; a bid of 1.07 is $12.00 a contract above it, still far from the +50% target
    (1.43). The ladder must say ``quick_profit``, and the same lot one dollar short must hold.
    """
    d = decide(entry_price=0.95, mark=1.08, sellable=1.07)
    assert d.reason is ExitReason.QUICK_PROFIT, d
    assert str(d.reason) == "quick_profit"
    assert d.should_close
    assert "$12" in d.detail, "the sentence must carry the number it fired on"

    short = decide(entry_price=0.95, mark=1.07, sellable=1.06)       # $11 up
    assert short.reason is ExitReason.HOLD, short


@pytest.mark.parametrize("paid", [0.95, 1.01, 0.57, 2.28, 0.29, 1.10, 3.08])
def test_a_position_up_exactly_twelve_dollars_missed_the_target_to_float_noise(paid):
    """The boundary is in whole cents. 1.07 - 0.95 is not exactly 0.12 in binary, and a raw
    ``>=`` on the float difference misses a position that is exactly $12 up on some prices.
    Whatever the price paid, a bid exactly 12 cents above it fires and 11 cents does not."""
    at = round(paid + 0.12, 2)
    just_under = round(paid + 0.11, 2)
    assert decide(entry_price=paid, mark=at, sellable=at).reason is ExitReason.QUICK_PROFIT
    assert decide(entry_price=paid, mark=just_under,
                  sellable=just_under).reason is ExitReason.HOLD


def test_the_old_fifty_percent_target_stays_as_the_ceiling_and_keeps_its_name():
    """Where the +50% target is reached the exit is still called TARGET: the new reason is
    checked AFTER it, so a position the old ladder would have sold is sold as before."""
    d = decide(entry_price=0.40, mark=0.61, sellable=0.60)
    assert d.reason is ExitReason.TARGET, d


def test_the_quick_profit_sold_for_less_than_the_fee_and_spread_it_cost():
    """The mistake: measuring the quick profit on the MID. The mid is a price nobody is
    offering; selling at the bid gives back half the spread, and a $12 mark gain with a
    $2.45 spread is a sale at about $10.8 -- before the $0.12 of fees.

    The trigger is the bid, so the profit that fires it is a profit that is realised.
    """
    # Mid is $12.50 up, the bid only $10.70 up: the bid is what is sold into. Hold.
    d = decide(entry_price=0.95, mark=1.075, sellable=1.057)
    assert d.reason is ExitReason.HOLD, d

    # The bid at exactly $12 up is realised $12 before fees and $11.88 after the $0.12 round
    # trip (the ledger's fee): a positive result, not a gross number that the friction eats.
    fired = decide(entry_price=0.95, mark=1.08, sellable=1.07)
    assert fired.reason is ExitReason.QUICK_PROFIT
    assert (1.07 - 0.95) * 100 - 0.12 > 11.0


def test_the_quick_profit_priced_the_sale_at_a_mid_nobody_bid():
    """Unknown is not zero, and it is not the mid either. With no readable bid the profit
    tier is withheld (like TREND), never evaluated on the mark."""
    d = decide(entry_price=0.95, mark=1.20, sellable=None)
    assert d.reason is not ExitReason.QUICK_PROFIT, d
    for junk in (float("nan"), 0.0, -1.0, float("inf")):
        again = decide(entry_price=0.95, mark=1.20, sellable=junk)
        assert again.reason is not ExitReason.QUICK_PROFIT, (junk, again)


def test_a_short_leg_was_sold_by_the_quick_profit_rule():
    """The mistake: the profit tier read a short position as a long one. A short leg that
    has fallen $12 is a GAIN on the short, and the engine buys nothing back to close; the
    ladder must never name a quick profit for a leg it does not own long.

    (The engine also refuses a short book before ``should_exit`` -- ``BOOK SHORT`` -- see
    ``tests/test_quick_profit_engine.py``; this is the function's own second gate.)"""
    long_ = decide(entry_price=0.95, mark=1.08, sellable=1.07, qty=1)
    assert long_.reason is ExitReason.QUICK_PROFIT
    for q in (-1, -3, 0):
        d = decide(entry_price=0.95, mark=1.08, sellable=1.07, qty=q)
        assert d.reason is not ExitReason.QUICK_PROFIT, (q, d)


def test_quick_profit_ranks_with_the_target_so_the_flatten_and_expiry_still_win():
    """Same precedence as TARGET: expired, unpriceable, the DTE floor and the session-end
    flatten all outrank it."""
    late = dt.datetime(2026, 10, 6, 15, 45, tzinfo=ET)
    d = decide(now=late, opened_at=late - dt.timedelta(minutes=20),
               entry_price=0.95, mark=1.08, sellable=1.07)
    assert d.reason is ExitReason.SESSION_END, d
    d = decide(expiry=dt.date(2026, 10, 5), entry_price=0.95, mark=1.08, sellable=1.07)
    assert d.reason is ExitReason.EXPIRY, d
    d = decide(mark=None, entry_price=0.95, sellable=1.07)
    assert d.reason is ExitReason.UNPRICEABLE, d


def test_the_quick_profit_waited_for_a_trail_that_was_holding_the_position_open():
    """The target is suppressed while a live trail holds a position open (S4). The quick
    profit is not the target: a position that went up $12 and had its trail activate is the
    very one the operator says to SELL, so an active trail must not switch the tier off.
    The trail itself is untouched (it still fires on its own condition)."""
    rules = ExitRules(quick_profit_enabled=True, quick_profit_dollars=12.0,
                      trailing_enabled=True)
    d = decide(entry_price=0.95, mark=1.08, sellable=1.07, trail_stop=0.97,
               trail_sized_this_cycle=True, rules=rules)
    assert d.reason is ExitReason.QUICK_PROFIT, d
    # and the +50% target is still held back by that same trail, as it always was
    held = decide(entry_price=0.40, mark=0.61, sellable=0.60, trail_stop=0.45,
                  trail_sized_this_cycle=True,
                  rules=ExitRules(quick_profit_enabled=False, trailing_enabled=True))
    assert held.reason is not ExitReason.TARGET


def test_a_position_down_twelve_dollars_was_sold_as_a_quick_profit():
    """The mistake a sign slip makes: ``abs(gain) >= 12`` sells a loser as a "profit". A bid
    $12 BELOW the price paid is not a profit, and (at -13%) is nowhere near the -50% stop, so
    the ladder must simply hold it. The stop itself is unchanged."""
    d = decide(entry_price=0.95, mark=0.84, sellable=0.83)
    assert d.reason is ExitReason.HOLD, d
    d = decide(entry_price=0.95, mark=0.45, sellable=0.44)
    assert d.reason is ExitReason.STOP, d


# ------------------------------------------------- the switch off is the old ladder
OLD_LADDER = {
    # lot_id: (index of the first non-HOLD observation, reason), frozen from the code as it
    # stood at 7764ab8 (before this change), run with theta=-0.05 so decay does not pre-empt
    # the clock. Regenerate NOTHING here by running the new code.
    "2026-09-28-0947-261002P00335000": (118, "time"),
    "2026-09-28-1021-261002P00335000": (119, "time"),
    "2026-09-28-1053-260930P00347500": (118, "time"),
    "2026-09-28-1223-261002P00337500": (117, "time"),
    "2026-09-28-1348-261002P00335000": (110, "session_end"),
    "2026-09-28-1505-261002P00335000": (34, "session_end"),
    "2026-09-29-0947-261002P00332500": (103, "time"),
    "2026-09-29-1017-261002P00335000": (103, "time"),
    "2026-09-29-1125-261002P00335000": (119, "time"),
    "2026-09-29-1444-261002P00335000": (55, "session_end"),
    "2026-09-29-1521-261002P00335000": (18, "session_end"),
}


def _lots():
    return json.loads(FIXTURE.read_text())["lots"]


def _first_exit(lot, rules):
    entry = lot["entry_price"]
    opened = dt.datetime.fromisoformat(lot["entry_at"])
    occ = lot["occ"]
    expiry = dt.date(2000 + int(occ[4:6]), int(occ[6:8]), int(occ[8:10]))
    for i, (ts, bid, ask, age) in enumerate(lot["obs"]):
        # The recorded age of each quote (3 to 14 s on all 2,469 observations) and the printed
        # bid, which on a recorded path is the sellable price itself.
        d = should_exit(now=dt.datetime.fromisoformat(ts), entry_price=entry,
                        mark=(bid + ask) / 2, sellable=bid, opened_at=opened,
                        expiry=expiry, theta=-0.05, rules=rules,
                        quote_age_s=age, printed_bid=bid)
        if d.should_close:
            return i, str(d.reason)
    return None


def test_quick_profit_off_changed_the_old_ladder():
    """Requirement Zero. With the switch off the ladder gives the old decision on every
    recorded path -- and the dollar figure, which only the new tier reads, must not matter."""
    lots = _lots()
    assert len(lots) == 11 and set(OLD_LADDER) == {x["lot_id"] for x in lots}
    for lot in lots:
        want = OLD_LADDER[lot["lot_id"]]
        assert _first_exit(lot, ExitRules()) == want, lot["lot_id"]
        assert _first_exit(lot, OFF) == want, lot["lot_id"]
        assert _first_exit(lot, ExitRules(quick_profit_enabled=False,
                                          quick_profit_dollars=5.0)) == want, lot["lot_id"]


def test_the_switch_on_changes_only_the_lots_that_touched_twelve_dollars():
    """The new tier must do what it says on the recorded paths and nothing else: it sells at
    the first observation whose bid is $12 above the price paid, if that comes before the old
    exit; every other lot is decided exactly as before. The oracle is the raw bid column, not
    ``should_exit``."""
    changed = 0
    for lot in _lots():
        old_i, old_reason = OLD_LADDER[lot["lot_id"]]
        entry = lot["entry_price"]
        first_q = next((i for i, (_t, bid, _a, _g) in enumerate(lot["obs"])
                        if round((bid - entry) * 100, 4) >= 12.0), None)
        want = ((first_q, "quick_profit")
                if first_q is not None and first_q < old_i else (old_i, old_reason))
        assert _first_exit(lot, ON) == want, lot["lot_id"]
        changed += want[1] == "quick_profit"
    # The fixture's own paths: four of the eleven lots touched +$12 before their old exit
    # (Mon 10:21, Mon 12:23, Tue 11:25, Tue 14:44). A description of eleven paths, not a result.
    assert changed == 4
