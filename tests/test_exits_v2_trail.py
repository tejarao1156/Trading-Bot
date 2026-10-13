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
        mid=2.90,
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
    """A delayed book (F1: 900s old on its best day) can print the SAME
    phantom high on cycle after cycle: two readings taken 60s apart on the
    wallclock that agree with each other, while both are 900s stale. The
    pairing rule (design section 2.3, "the lesser of the last two *fresh*
    sellables") requires both readings to be independently fresh, not
    merely to agree with each other -- agreement is exactly what a frozen
    book manufactures for free. Freezing only the *sizing*
    (``trail_distance``'s own quote-age gate) is not enough on its own: the
    polluted HWM would survive that freeze and be used the moment a fresh
    quote finally arrives and unfreezes the sizing. The HWM's own inputs
    must be fresh.
    """
    t0 = NOW
    t1 = NOW + dt.timedelta(seconds=60)
    t2 = NOW + dt.timedelta(seconds=120)

    # The delayed book repeats the same 3.50 print, 900s stale both times.
    # Agreeing readings alone must not raise the mark.
    hwm = update_high_water_mark(
        prior_hwm=2.40, entry_price=2.00,
        previous=(t0, 3.50), current=(t1, 3.50),
        previous_quote_age_s=900.0, current_quote_age_s=900.0, rules=RULES,
    )
    assert hwm == pytest.approx(2.40)   # frozen: neither reading is fresh

    # Nor does pairing the stale phantom against a later, genuinely fresh
    # reading count -- both of the pair must be fresh, not just the newest.
    hwm2 = update_high_water_mark(
        prior_hwm=2.40, entry_price=2.00,
        previous=(t1, 3.50), current=(t2, 3.50),
        previous_quote_age_s=900.0, current_quote_age_s=5.0, rules=RULES,
    )
    assert hwm2 == pytest.approx(2.40)

    # Two genuinely fresh readings that happen to agree at 2.42 DO raise the
    # mark -- freshness is what was missing above, not agreement itself.
    hwm3 = update_high_water_mark(
        prior_hwm=2.40, entry_price=2.00,
        previous=(t0, 2.42), current=(t1, 2.42),
        previous_quote_age_s=5.0, current_quote_age_s=5.0, rules=RULES,
    )
    assert hwm3 == pytest.approx(2.42)


# ---------------------------- test_two_identical_stale_prints_moved_the_high_water_mark
def test_two_identical_stale_prints_moved_the_high_water_mark():
    """Two IDENTICAL stale prints, taken within the pairing gap, must still
    not move the HWM: agreement is not freshness. A delayed book repeating
    itself byte-for-byte is evidence the book has not updated, not evidence
    of a real price.
    """
    t0 = NOW
    t1 = NOW + dt.timedelta(seconds=30)
    hwm = update_high_water_mark(
        prior_hwm=2.00, entry_price=2.00,
        previous=(t0, 2.60), current=(t1, 2.60),
        previous_quote_age_s=900.0, current_quote_age_s=900.0, rules=RULES,
    )
    assert hwm == pytest.approx(2.00)

    # Missing ages are unknown, not fresh (CLAUDE.md section 2: unknown is
    # not zero) -- the same freeze applies when the caller states nothing.
    hwm2 = update_high_water_mark(
        prior_hwm=2.00, entry_price=2.00,
        previous=(t0, 2.60), current=(t1, 2.60), rules=RULES,
    )
    assert hwm2 == pytest.approx(2.00)


# ------------------------------------------------- test_a_naive_stamp_moved_the_high_water_mark
def test_a_naive_stamp_moved_the_high_water_mark():
    """CLAUDE.md section 1: a naive datetime is an error, not a
    default-to-UTC guess. ``update_high_water_mark`` must refuse a naive
    stamp on either reading -- rather than silently reading it as the
    host's zone, mispricing the pairing gap, or comparing it against an
    aware stamp and raising a confusing ``TypeError`` deep inside.
    """
    naive_current = (dt.datetime(2026, 9, 24, 11, 1), 2.60)
    with pytest.raises(ValueError):
        update_high_water_mark(
            prior_hwm=2.00, entry_price=2.00,
            previous=(NOW, 2.05), current=naive_current,
            previous_quote_age_s=5.0, current_quote_age_s=5.0, rules=RULES,
        )

    naive_previous = (dt.datetime(2026, 9, 24, 11, 0), 2.05)
    with pytest.raises(ValueError):
        update_high_water_mark(
            prior_hwm=2.00, entry_price=2.00,
            previous=naive_previous,
            current=(NOW + dt.timedelta(seconds=30), 2.60),
            previous_quote_age_s=5.0, current_quote_age_s=5.0, rules=RULES,
        )


# ------------------------------------------------------ test_a_one_cycle_bid_flash_pulled_the_stop_up
def test_a_one_cycle_bid_flash_pulled_the_stop_up():
    """The mirror of the phantom-high test: a one-cycle flash that then
    reverts must not pull HWM (and so the stop) up on the strength of that
    single cycle. Both readings are fresh here -- isolating the pairing
    (lesser-of-two) rule from the freshness gate B1 covers separately.
    """
    t0 = NOW
    t1 = NOW + dt.timedelta(seconds=30)
    hwm = update_high_water_mark(
        prior_hwm=2.00, entry_price=2.00,
        previous=(t0, 2.05), current=(t1, 2.60),
        previous_quote_age_s=5.0, current_quote_age_s=5.0, rules=RULES,
    )
    assert hwm == pytest.approx(2.05)

    # A prior reading that is itself missing (restart, first cycle) must not
    # let a single flash count either -- there is nothing to pair it with.
    hwm2 = update_high_water_mark(
        prior_hwm=2.00, entry_price=2.00, previous=None, current=(t1, 2.60),
        current_quote_age_s=5.0, rules=RULES,
    )
    assert hwm2 == 2.00


# ----------------------------------------------- test_an_out_of_order_reading_raised_the_high_water_mark
def test_an_out_of_order_reading_raised_the_high_water_mark():
    """``current`` and ``previous`` are meant to be consecutive readings in
    arrival order. The old gap check took the *absolute* difference between
    the two stamps (``abs((curr_ts - prev_ts).total_seconds())``), which is
    symmetric -- it cannot tell a genuine ``current``-after-``previous`` pair
    from one that arrived reversed. A ``previous`` stamped 30s *after*
    ``current`` (a reordered or retried read landing after a fresher one
    already updated this call) passed the same freshness-and-gap test a real
    pair would, and its lesser price still raised the mark on the strength of
    an ordering nobody actually observed. Both readings fresh, both agreeing
    on nothing but arrival order, isolates this from the freshness gate (B1)
    and the pairing (lesser-of-two) rule covered elsewhere.
    """
    t_earlier = NOW
    t_later = NOW + dt.timedelta(seconds=30)

    # `previous` stamped LATER than `current`: out of order. Under the old
    # abs()-based gap check this pairs exactly like a genuine flash and
    # raises the mark to 2.05 (the lesser of 2.60 and 2.05); it must instead
    # freeze.
    hwm = update_high_water_mark(
        prior_hwm=2.00, entry_price=2.00,
        previous=(t_later, 2.05), current=(t_earlier, 2.60),
        previous_quote_age_s=5.0, current_quote_age_s=5.0, rules=RULES,
    )
    assert hwm == pytest.approx(2.00)

    # The same two readings, in genuine arrival order, DO raise the mark --
    # this isn't a blanket freeze of the pairing rule, only of the reversed
    # ordering.
    hwm2 = update_high_water_mark(
        prior_hwm=2.00, entry_price=2.00,
        previous=(t_earlier, 2.05), current=(t_later, 2.60),
        previous_quote_age_s=5.0, current_quote_age_s=5.0, rules=RULES,
    )
    assert hwm2 == pytest.approx(2.05)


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
    d = _distance(abs_delta=0.05, sigma_1m=0.0001, spread=0.03, mid=1.00,
                  hwm=1.00, rules=floor_only)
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
    ``max_spread_fraction`` of the quote's own **mid** -- CLAUDE.md
    section 4's measured case, a sub-$0.25 option with a spread at 100% of
    mid. A numerically valid but very wide spread must never be read as
    "just widen the floor" (``trail_min_spread_multiple * spread``); that is
    a materially different, looser policy than the "freeze, never guess"
    section 2.5's header states.
    """
    # spread is 50% of mid: far past the 5% default max_spread_fraction.
    d = _distance(spread=1.00, mid=2.00, hwm=2.00)
    assert d is None

    d_ok = _distance(spread=0.02, mid=2.00, hwm=2.00)  # 1%: well inside
    assert d_ok is not None


# ---- test_a_wide_spread_did_not_freeze_the_trail_because_it_was_measured_against_the_high
def test_a_wide_spread_did_not_freeze_the_trail_because_it_was_measured_against_the_high():
    """The spread freeze (design section 2.5) must be measured against the
    quote's own mid, not against the high-water mark. The HWM is at or
    above the bid, so measuring against it instead of the mid makes a wide
    spread look artificially narrow and lets a book past the freeze
    threshold through unfrozen. Measured mistake: bid 1.50 / ask 1.62
    (7.7% of its own $1.56 mid) with HWM 3.00 was **not** frozen, because
    0.12/3.00 = 4% reads as inside the 5% ceiling.
    """
    d = _distance(spread=0.12, mid=1.56, hwm=3.00)
    assert d is None   # frozen: 0.12/1.56 = 7.7%, past the 5% ceiling

    # The same HWM, a spread that is inside the ceiling against BOTH
    # denominators -- isolates that the fraction is read from mid, not
    # dragged down by an unrelated, larger HWM.
    d2 = _distance(spread=0.03, mid=1.56, hwm=3.00)
    assert d2 is not None   # 0.03/1.56 = 1.9%: well inside the ceiling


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
    """Never send a stop that is already marketable (design section 1.3): a
    desired stop at or above ``bid - 1 tick`` must exit THIS cycle rather
    than have the engine try to rest an order the venue would reject as
    already-marketable, or that would fill immediately anyway.

    This is a **wider** condition than "the stop is already >= the bid":
    a stop exactly one tick *below* the bid is still ``>= bid - 1 tick`` and
    must also fire. Measured mistake: stop 2.34 against bid 2.35 -- exactly
    one tick below -- returned HOLD, because the guard checked only
    ``fire_price <= trail_stop`` and never the marketable-band case section
    1.3 actually names. The old assertion here (``sellable=2.30,
    trail_stop=2.35``) was satisfied by ``fire_price <= trail_stop`` alone
    and could not tell that boundary apart -- it is kept below as one case
    among three that do.
    """
    # The stop is already at or above the bid: fires under either reading.
    d = decide(entry_price=2.00, mark=2.90, sellable=2.30, trail_stop=2.35)
    assert d.reason is ExitReason.TRAIL
    assert d.should_close

    # The stop is exactly one tick BELOW the bid -- the boundary section 1.3
    # is actually about. Must still fire, not rest.
    d2 = decide(entry_price=2.00, mark=2.90, sellable=2.35, trail_stop=2.34)
    assert d2.reason is ExitReason.TRAIL
    assert d2.should_close

    # Two ticks below the bid is genuinely NOT marketable: must not fire.
    # This isolates the one-tick boundary from "any nearby stop fires".
    d3 = decide(entry_price=2.00, mark=2.90, sellable=2.35, trail_stop=2.33)
    assert d3.reason is not ExitReason.TRAIL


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
    assert "trail_fresh" not in sig.parameters
    # `quote_age_s` IS a keyword now (QUICK-PROFIT-2): it is read by the quick-profit tier and
    # by nothing else -- an optional profit rung that can only sell a winner early, so doubt
    # withholds it. It must never reach a rule that protects money, and it does not: a quote
    # of unknown age, and one forty minutes old, still fire the trail, the stop and the target.
    assert "quote_age_s" in sig.parameters

    for age in (None, 2400.0, float("inf"), float("nan")):
        d = decide(entry_price=2.00, mark=2.90, sellable=2.30, trail_stop=2.35,
                   quote_age_s=age)
        assert d.reason is ExitReason.TRAIL, (age, d)
        stop = decide(entry_price=2.00, mark=0.90, sellable=0.89, quote_age_s=age)
        assert stop.reason is ExitReason.STOP, (age, stop)
        target = decide(entry_price=1.00, mark=1.60, sellable=1.59, quote_age_s=age)
        assert target.reason is ExitReason.TARGET, (age, target)
