"""The trailing stop (DESIGN-exits-v2.md section 2): volatility-scaled, only
ever moves up, freezes rather than guesses on a bad input, and fires on
whatever price there is -- stale or not -- exactly as the existing STOP does.

Every test here is named after a mistake the design specifically measured or
reasoned against. A test that would pass whether the guard existed or not is
decoration, not a regression test; each one is written to fail against the
defect it names, and the fix pass proves that mutation-tested.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.market_calendar import ET
from tbot.risk.exits import (
    ExitReason,
    ExitRules,
    desired_stop,
    should_exit,
    trail_distance,
    update_high_water_mark,
)

NOW = dt.datetime(2026, 9, 24, 11, 0, tzinfo=ET)
EXPIRY = dt.date(2026, 10, 2)

RULES = ExitRules(trailing_enabled=True)


def _distance(**kw):
    base = dict(
        abs_delta=0.30,
        spot=380.0,
        sigma_1m=0.00063,
        sigma_1m_sample_count=30,
        spread=0.05,
        hwm=2.90,
        quote_age_s=5.0,
        one_sided=False,
        rules=RULES,
    )
    base.update(kw)
    return trail_distance(**base)


def decide(**kw):
    base = dict(now=NOW, entry_price=1.20, mark=1.20, opened_at=NOW,
                expiry=EXPIRY, theta=None, rules=RULES)
    base.update(kw)
    return should_exit(**base)


# --------------------------------------------------------------- the worked
# example in DESIGN-exits-v2.md section 2.2, used as a sanity check on the
# arithmetic before anything is tested against a mistake.
def test_the_design_worked_example_matches():
    d = _distance(abs_delta=0.30, spot=380.0, sigma_1m=0.00063, spread=0.02,
                  hwm=2.90)
    assert d == pytest.approx(0.556, abs=0.001)


# ----------------------------------------------- test_a_trailing_stop_was_lowered_on_a_stale_quote
def test_a_trailing_stop_was_lowered_on_a_stale_quote():
    """A quote older than the 30s freshness gate must freeze the trail, not
    move it -- in either direction. The bug this guards: a stale quote fed
    straight into the distance/level arithmetic can produce a smaller D (or a
    smaller HWM) than the level already resting, and if the caller trusted
    that number the stop would be *lowered*, the one direction section 2.3
    forbids absolutely.
    """
    fresh = _distance(quote_age_s=5.0)
    assert fresh is not None

    stale = _distance(quote_age_s=45.0)          # older than the 30s gate
    assert stale is None                          # frozen: nothing to act on

    # And desired_stop, given no distance, never invents a lower number than
    # what is already resting -- it defers to the caller's existing floor.
    stop = desired_stop(hwm=2.90, entry_price=2.00, base_stop=1.00,
                         last_confirmed_stop=2.35, distance=stale)
    assert stop is None
    # last_confirmed_stop of 2.35 must never come back as something lower;
    # the caller keeps sending 2.35 when this returns None.


# ---------------------------------- test_a_trail_ratcheted_on_a_phantom_high_from_a_delayed_book
def test_a_trail_ratcheted_on_a_phantom_high_from_a_delayed_book():
    """A single delayed-book print far above the surrounding readings must
    not become the high-water mark on its own. HWM only moves on the LESSER
    of the last two fresh sellables (design section 2.3), which discounts a
    spike rather than trusting it.
    """
    t0 = NOW
    t1 = NOW + dt.timedelta(seconds=30)
    # A phantom high of 3.50 shows up for one reading, sandwiched between two
    # readings around 2.40. Paired with the reading either side of it, the
    # lesser of each pair keeps the phantom out of the HWM.
    hwm = update_high_water_mark(
        prior_hwm=2.40, entry_price=2.00,
        previous=(t0, 2.42), current=(t1, 3.50), rules=RULES,
    )
    assert hwm == pytest.approx(2.42)   # the lesser of the pair, not 3.50


# ------------------------------------------------------ test_a_one_cycle_bid_flash_pulled_the_stop_up
def test_a_one_cycle_bid_flash_pulled_the_stop_up():
    """The mirror of the phantom-high test: a one-cycle flash that then
    reverts must not pull HWM (and so the stop) up on the strength of that
    single cycle.
    """
    t0 = NOW
    t1 = NOW + dt.timedelta(seconds=30)
    hwm = update_high_water_mark(
        prior_hwm=2.00, entry_price=2.00,
        previous=(t0, 2.05), current=(t1, 2.60), rules=RULES,
    )
    assert hwm == pytest.approx(2.05)

    # A prior reading that is itself missing (restart, first cycle) must not
    # let a single flash count either -- there is nothing to pair it with.
    hwm2 = update_high_water_mark(
        prior_hwm=2.00, entry_price=2.00, previous=None, current=(t1, 2.60),
        rules=RULES,
    )
    assert hwm2 == 2.00


# --------------------------------------------------------------- test_the_trail_sat_inside_the_spread
def test_the_trail_sat_inside_the_spread():
    """The distance must never be smaller than 2x the current spread. Without
    that floor, a wide-spread quote lets D shrink to almost nothing, and the
    trail stop rests inside the bid/ask band instead of clear below it.

    ``trail_min_hwm_fraction`` is zeroed for this one case so the spread
    floor is the term actually being exercised. A spread wide enough to
    dominate the HWM floor on its own (>5% of HWM at the defaults) is also
    past section 2.5's freeze threshold -- see
    ``test_a_trail_was_sized_on_a_spread_above_the_freeze_threshold`` -- so
    the two floors can no longer both be demonstrated on the same wide-spread
    input; that test covers the freeze side, this one the floor.
    """
    floor_only = ExitRules(trailing_enabled=True, trail_min_hwm_fraction=0.0)
    d = _distance(abs_delta=0.05, sigma_1m=0.0001, spread=0.03, hwm=1.00,
                  rules=floor_only)
    assert d is not None
    assert d >= 2 * 0.03 - 1e-9


# ------------------------------------------- test_a_trail_was_sized_on_a_volatility_from_eleven_bars
def test_a_trail_was_sized_on_a_volatility_from_eleven_bars():
    """Nothing adapts below its sample floor (CLAUDE.md section 5). Thirty
    1-minute returns is the floor; a trail sized on eleven bars of history is
    reporting a distribution from a different, thinner quantity as though it
    were the real one.
    """
    d = _distance(sigma_1m_sample_count=11)
    assert d is None

    ok = _distance(sigma_1m_sample_count=30)
    assert ok is not None


# ------------------------------------------------- test_an_unknown_delta_became_a_zero_width_trail
def test_an_unknown_delta_became_a_zero_width_trail():
    """Unknown is not zero. A vendor delta that is absent must freeze the
    trail (None), never silently size it as delta=0, which would produce a
    zero-width volatility term and let the spread/HWM floors alone decide --
    a materially different, un-stated policy wearing the same return type.
    """
    d = _distance(abs_delta=None)
    assert d is None


# --------------------------------------------- test_a_trail_ratcheted_from_a_one_sided_quote
def test_a_trail_ratcheted_from_a_one_sided_quote():
    """DESIGN-exits-v2.md section 2.5: the trail must freeze, not size a
    distance, when the quote is one-sided. A one-sided book (a bid with no
    ask, or vice versa) is exactly the kind of print section 2.5 names
    alongside a stale or unstamped quote -- something that must never be
    trusted enough to size a ratchet from.
    """
    d = _distance(one_sided=True)
    assert d is None

    # Unknown one-sidedness is not "known two-sided" (CLAUDE.md section 2:
    # unknown is not zero) -- a caller that has not checked must freeze too,
    # not default to the optimistic answer.
    d_unknown = _distance(one_sided=None)
    assert d_unknown is None

    d_ok = _distance(one_sided=False)
    assert d_ok is not None


# ----------------------------- test_a_trail_was_sized_on_a_spread_above_the_freeze_threshold
def test_a_trail_was_sized_on_a_spread_above_the_freeze_threshold():
    """Section 2.5 also freezes when the spread is above
    ``max_spread_fraction`` -- CLAUDE.md section 4's measured case, a
    sub-$0.25 option with a spread at 100% of mid. A numerically valid but
    very wide spread must never be read as "just widen the floor"
    (``trail_min_spread_multiple * spread``); that is a materially different,
    looser policy than the "freeze, never guess" section 2.5's header states.
    """
    # spread is 50% of hwm: far past the 5% default max_spread_fraction.
    d = _distance(spread=1.00, hwm=2.00)
    assert d is None

    d_ok = _distance(spread=0.02, hwm=2.00)   # 1%: well inside the threshold
    assert d_ok is not None


# --------------------------------------------- test_a_trail_armed_before_it_could_lock_in_breakeven
def test_a_trail_armed_before_it_could_lock_in_breakeven():
    """The trail is active only once HWM - D >= entry: it may only ever lock
    in breakeven or better. Sending a trail stop below entry turns a rule
    that is supposed to protect an unrealised gain into a second, tighter
    loss cut on the downside -- the leak this design's F10 measured.
    """
    # entry 2.00, HWM 2.20, D 0.50 -> trail would be 1.70, below entry: must
    # not arm.
    stop = desired_stop(hwm=2.20, entry_price=2.00, base_stop=1.00,
                         last_confirmed_stop=None, distance=0.50)
    assert stop is None

    # Raise the HWM until it clears breakeven and the trail arms.
    stop2 = desired_stop(hwm=2.60, entry_price=2.00, base_stop=1.00,
                          last_confirmed_stop=None, distance=0.50)
    assert stop2 is not None
    assert stop2 >= 2.00


# -------------------------------------- test_a_desired_stop_above_the_bid_was_sent_instead_of_exiting
def test_a_desired_stop_above_the_bid_was_sent_instead_of_exiting():
    """Never send a stop that is already marketable (design section 1.3): if
    the desired stop is at or above the current sellable price, the position
    must exit this cycle rather than have the engine try to rest an order
    the venue would reject or that would fill immediately anyway. Here that
    means ``should_exit`` fires TRAIL as soon as the sellable price is at or
    below the computed trail stop -- it does not wait for a resting order to
    be confirmed first.
    """
    d = decide(entry_price=2.00, mark=2.90, sellable=2.30, trail_stop=2.35)
    assert d.reason is ExitReason.TRAIL
    assert d.should_close


def test_trail_never_fires_above_its_stop():
    d = decide(entry_price=2.00, mark=2.90, sellable=2.40, trail_stop=2.35)
    assert d.reason is not ExitReason.TRAIL


# ------------------------------------------------------- ordering: TRAIL comes after STOP, before THETA
def test_trail_only_fires_when_the_switch_is_on():
    """Requirement zero: off by default. A caller that forgets to flip
    ``trailing_enabled`` must get exactly the old behaviour, even if it is
    still passing a computed trail_stop through."""
    off = ExitRules(trailing_enabled=False)
    d = decide(entry_price=2.00, mark=2.90, sellable=2.30, trail_stop=2.35,
               rules=off)
    assert d.reason is not ExitReason.TRAIL


def test_stop_still_takes_precedence_over_trail_when_both_could_fire():
    # A trail_stop so high it would also satisfy STOP's -50% test is still
    # reported as STOP first -- price-limit ordering is unchanged by this
    # design (section 3.4: STOP before TRAIL).
    d = decide(entry_price=2.00, mark=0.90, sellable=0.90, trail_stop=1.50)
    assert d.reason is ExitReason.STOP


# ------------------------------------------- test_a_stale_trail_quote_stopped_the_trail_exit_from_firing
def test_a_stale_trail_quote_stopped_the_trail_exit_from_firing():
    """F11: freshness may add an exit, never take one away. Firing the TRAIL
    exit must use whatever price there is, stale or not, exactly like STOP
    already does -- there is no freshness parameter on the firing path at
    all, so a caller cannot wire one in by mistake and have it withhold a
    fire that would otherwise have protected money.
    """
    import inspect
    sig = inspect.signature(should_exit)
    # No freshness/staleness keyword governs whether TRAIL *fires*; the only
    # freshness gate in this module lives in trail_distance/desired_stop,
    # which govern whether the stop may *ratchet*, a different question.
    assert "quote_age_s" not in sig.parameters
    assert "trail_fresh" not in sig.parameters

    d = decide(entry_price=2.00, mark=2.90, sellable=2.30, trail_stop=2.35)
    assert d.reason is ExitReason.TRAIL
