"""TARGET versus TRAIL (DESIGN-live-trail-2026-09-28.md section S4).

The operator's decision: while a position's trail is active, the fixed +50%
TARGET no longer sells it -- the position keeps running while the price
rises, and it is sold when the sellable price falls back to the trailing
stop. Section S4 states exactly when that suppression may happen, and it is
tested here at the ``should_exit`` level, on crafted ``trail_stop`` /
``trail_sized_this_cycle`` inputs, the same way ``tests/test_exits_v2_trail.py``
tests the trail itself.

Every test here is named after the mistake it guards, per S4's own counter-
case list, and each one is written to fail against the defect it names --
mutation-tested by reinstating the removed suppression check and confirming
the named test (and only the named test, for the ones that are specific to
it) fails.
"""
from __future__ import annotations

import datetime as dt

from tbot.market_calendar import ET
from tbot.risk.exits import ExitReason, ExitRules, should_exit

NOW = dt.datetime(2026, 9, 24, 11, 0, tzinfo=ET)
EXPIRY = dt.date(2026, 10, 2)

ON = ExitRules(trailing_enabled=True)


def decide(**kw):
    base = dict(now=NOW, entry_price=1.00, opened_at=NOW, expiry=EXPIRY,
                theta=None, rules=ON)
    base.update(kw)
    return should_exit(**base)


# ---------------------------------------------------------------- default off
def test_trail_sized_this_cycle_defaults_to_false():
    """An old caller supplies no ``trail_sized_this_cycle`` at all -- the
    research replay's own call sites among them. The default must be the
    value that suppresses nothing, or every caller written before this
    parameter existed would start suppressing TARGET on a ``trail_stop`` it
    never meant as "sized this cycle".
    """
    d = decide(mark=1.60, sellable=1.60, trail_stop=1.30)
    assert d.reason is ExitReason.TARGET


# --------------------------------------------------- counter-case A (S4)
def test_a_winner_with_no_sizable_trail_lost_its_target():
    """The trail cannot be sized at all (no ``trail_stop`` -- sigma below its
    floor, a quote too old, or no delta, in the live caller), and the
    position is +60%. TARGET must fire exactly as it does today.

    The mistake this guards: suppressing TARGET on the mere existence of the
    switch, rather than on an actually-active, freshly-sized trail, would
    leave a winner with **no** exit that can act on it at all -- section
    S4's invariant is that a position above +target must never be left with
    neither a firing target nor an active trail.
    """
    d = decide(mark=1.60, sellable=1.60, trail_stop=None,
              trail_sized_this_cycle=False)
    assert d.reason is ExitReason.TARGET


def test_a_winner_with_the_switch_off_lost_no_target():
    """The switch itself, independently of everything else: with
    ``trailing_enabled`` False, a caller that (wrongly) supplies an active,
    freshly-sized trail must still get TARGET, exactly as
    ``test_a_trail_stop_supplied_with_the_switch_off_changed_nothing``
    (tests/test_exits_v2_switch_off.py) already proves for TRAIL itself.
    """
    off = ExitRules(trailing_enabled=False)
    d = decide(mark=1.60, sellable=1.60, trail_stop=1.30,
              trail_sized_this_cycle=True, rules=off)
    assert d.reason is ExitReason.TARGET


# --------------------------------------------------- counter-case B (S4)
def test_the_fixed_target_sold_a_winner_the_trail_was_holding():
    """The trail is active, and the price goes from +50% to +80%. There must
    be no TARGET sale at either point -- the position is held for the trail
    to manage, on a stop that has already locked in a real gain over entry.
    """
    active_stop = 1.20                                  # above entry (1.00)
    at_target = decide(mark=1.50, sellable=1.50, trail_stop=active_stop,
                       trail_sized_this_cycle=True)
    assert at_target.reason is ExitReason.HOLD

    past_target = decide(mark=1.80, sellable=1.80, trail_stop=active_stop,
                         trail_sized_this_cycle=True)
    assert past_target.reason is ExitReason.HOLD


def test_a_trail_stop_below_entry_never_suppressed_target():
    """`desired_stop` never constructs a level below entry (design section
    2.2: the trail activates only once it can lock in breakeven or better),
    so a `trail_stop` below entry is not one the live caller could ever
    genuinely pass -- and if one arrived anyway (a caller bug), it must not
    be trusted to suppress TARGET. Defence in depth, the same posture this
    module already takes for TREND's bar-closed check.
    """
    d = decide(mark=1.60, sellable=1.60, trail_stop=0.90,
              trail_sized_this_cycle=True)
    assert d.reason is ExitReason.TARGET


# --------------------------------------------------- counter-case C (S4)
def test_a_frozen_trail_suppressed_the_target():
    """The trail was active and then freezes mid-life (a feed gap): the last
    stop stays in force (unchanged, still passed as ``trail_stop``) but this
    cycle's own ``trail_distance`` could not size it
    (``trail_sized_this_cycle=False``). TARGET must come back for as long as
    the trail is frozen -- an un-raisable trail must not be what keeps a
    spiking winner open with no exit able to act on new information.
    """
    frozen = decide(mark=1.60, sellable=1.60, trail_stop=1.20,
                    trail_sized_this_cycle=False)
    assert frozen.reason is ExitReason.TARGET

    # And the moment the trail can size again, on the very same stop level,
    # TARGET is suppressed once more -- this is a per-cycle re-check, not a
    # one-way switch tripped by the freeze.
    resized = decide(mark=1.60, sellable=1.60, trail_stop=1.20,
                     trail_sized_this_cycle=True)
    assert resized.reason is ExitReason.HOLD


# --------------------------------------------------- counter-case E (S4)
def test_the_trail_outranked_the_session_end_flatten():
    """Named for the mistake it would be, not the behaviour it proves: TRAIL
    (or TARGET suppression) must never outrank SESSION_END. Every position,
    trailing winner or not, is still flattened at 15:40 ET.
    """
    near_close = NOW.replace(hour=15, minute=41)
    d = decide(now=near_close, mark=1.60, sellable=1.60, trail_stop=1.20,
              trail_sized_this_cycle=True)
    assert d.reason is ExitReason.SESSION_END


def test_the_trail_did_not_outrank_expiry_or_the_dte_floor():
    """The same precedence check against the two guards ahead of TARGET in
    the order DESIGN-exits-v2.md section 3.4 states: expired and the DTE
    floor. A trail active on a contract past either one must not keep it
    open a moment longer than an ordinary winner would be.
    """
    expired = should_exit(now=NOW, entry_price=1.00, mark=None,
                          opened_at=NOW - dt.timedelta(days=3),
                          expiry=dt.date(2026, 9, 20), theta=None, rules=ON,
                          trail_stop=1.20, trail_sized_this_cycle=True)
    assert expired.reason is ExitReason.EXPIRY

    near_close = NOW.replace(hour=15, minute=41)
    at_dte_floor = should_exit(
        now=near_close, entry_price=1.00, mark=1.60, sellable=1.60,
        opened_at=NOW, expiry=NOW.date(), theta=None, rules=ON,
        trail_stop=1.20, trail_sized_this_cycle=True)
    assert at_dte_floor.reason is ExitReason.EXPIRY
