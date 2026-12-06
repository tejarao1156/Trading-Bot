"""LONG-TERM (27 Oct 2026): `long_term_exits.decide`'s own precedence, called directly."""
import datetime as dt

import pytest

from tbot.market_calendar import ET
from tbot.paper_trading.compute.long_term import LongTermProfile
from tbot.paper_trading.risk.long_term_exits import LongTermExitReason, decide
from tbot.risk.exits import ExitReason

OPENED = dt.datetime(2026, 9, 3, 10, 0, tzinfo=ET)
NOW = dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET)

PROFILE = LongTermProfile(capital_dollars=2000.0, max_cost_per_contract=1000.0, min_dte=14,
                          target_dte=28, max_dte=90, take_profit_fraction=0.15,
                          stop_fraction=0.25, max_hold_days=45, max_fires_per_day=2,
                          event_flatten_lead_days=3)


def _decide(**kw):
    base = dict(now=NOW, entry_price=10.00, mark=10.00, sellable=10.00, opened_at=OPENED,
               expiry=dt.date(2026, 10, 30), config={}, next_event_date=None,
               printed_bid=10.00, quote_age_s=5.0, profile=PROFILE)
    base.update(kw)
    return decide(**base)


def test_naive_now_is_refused():
    with pytest.raises(ValueError):
        decide(now=dt.datetime(2026, 9, 3, 11, 0), entry_price=10.0, mark=10.0, sellable=10.0,
              opened_at=OPENED, expiry=dt.date(2026, 10, 30), config={}, next_event_date=None)


def test_already_expired_fires_the_shared_expiry_reason():
    d = _decide(expiry=dt.date(2026, 9, 1))
    assert d.reason is ExitReason.EXPIRY
    assert d.urgency == "immediate"


def test_no_mark_fires_the_shared_unpriceable_reason():
    d = _decide(mark=None)
    assert d.reason is ExitReason.UNPRICEABLE


def test_event_flatten_fires_inside_the_lead_and_outranks_target_and_stop():
    d = _decide(next_event_date=dt.date(2026, 9, 5), sellable=20.00, printed_bid=20.00)
    assert d.reason is LongTermExitReason.EVENT_FLATTEN
    assert d.urgency == "immediate"


def test_event_flatten_does_not_fire_outside_the_lead():
    d = _decide(next_event_date=dt.date(2026, 10, 1))      # 28 days out, past the 3-day lead
    assert d.reason is not LongTermExitReason.EVENT_FLATTEN


def test_event_flatten_holds_rather_than_sells_with_no_fresh_bid():
    d = _decide(next_event_date=dt.date(2026, 9, 5), sellable=None, printed_bid=None)
    assert d.reason is ExitReason.HOLD
    assert "event flatten due" in d.detail


def test_max_hold_ceiling_fires_and_outranks_target_and_stop():
    d = _decide(opened_at=NOW - dt.timedelta(days=46), sellable=20.00, printed_bid=20.00)
    assert d.reason is LongTermExitReason.MAX_HOLD
    assert d.urgency == "immediate"


def test_max_hold_does_not_fire_before_the_ceiling():
    d = _decide(opened_at=NOW - dt.timedelta(days=44))
    assert d.reason is not LongTermExitReason.MAX_HOLD


def test_take_profit_fires_at_or_above_the_fraction():
    # entry 10.00, target 15% -> fires at bid >= 11.50
    d = _decide(sellable=11.50, printed_bid=11.50)
    assert d.reason is LongTermExitReason.TARGET


def test_stop_fires_at_or_below_the_fraction():
    # entry 10.00, stop 25% -> fires at bid <= 7.50
    d = _decide(sellable=7.50, printed_bid=7.50)
    assert d.reason is LongTermExitReason.STOP


def test_hold_between_the_target_and_the_stop():
    d = _decide(sellable=10.20, printed_bid=10.20)
    assert d.reason is ExitReason.HOLD


# =========================================================== F2 (28 Oct 2026)
# An independent verifier's run (docs/audit/fix-INTEGRATION-FINAL-verify.md, section 3 Q3,
# and mutant L7 in section 5) found this module's precedence held at +2% (the one gain level
# `test_hold_between_the_target_and_the_stop` above checks) under BOTH `take_profit_fraction`
# 0.15 (this strategy's own, shipped default) AND a mutated 0.04 (Friday-mode's
# `quick_profit_fraction`, the shared ladder's dollar-tier-scaled target) -- so nothing in the
# repository actually distinguished "reads its own fraction" from "reads the ladder's", and L7
# survived every test in this file. These gain levels sit strictly between 0.04 and 0.15, on a
# $5.00 (an exact $500 contract) entry price, matching the verifier's own Q3 table: a
# Friday-mode-tagged lot at the SAME gain would have already sold through the shared ladder's
# quick-profit tier (max($12, 4% of premium) = $20 on a $500 contract), but THIS module must
# hold all the way to its OWN 15% target.
def test_hold_at_three_percent_below_both_the_quick_profit_floor_and_the_own_target():
    """+3% ($515 of $500): below BOTH the ladder's 4% quick-profit floor and this module's own
    15% target -- the one case where every fraction agrees, so it is the floor of the table,
    not yet distinguishing."""
    d = _decide(entry_price=5.00, sellable=5.15, printed_bid=5.15)
    assert d.reason is ExitReason.HOLD


def test_hold_at_five_percent_where_a_quick_profit_fraction_would_have_sold():
    """+5% ($525 of $500): a Friday-mode-tagged lot sells here (5% of $500 = $25 > the ladder's
    $20 quick-profit target). This module must still HOLD -- 5% is nowhere near its own 15%.
    Kills mutant L7 (take_profit_fraction read as 0.04): under that mutation this gain (0.05)
    is >= 0.04 and the mutant wrongly fires TARGET.
    """
    d = _decide(entry_price=5.00, sellable=5.25, printed_bid=5.25)
    assert d.reason is ExitReason.HOLD, (
        f"a long-term lot sold at +5%, inside its own 15% target: {d.reason} ({d.detail})")


def test_hold_at_six_point_four_percent_the_verifiers_own_q3_boundary():
    """+6.4% ($532 of $500), the verifier's own Q3 table entry where a Friday-mode drive lot's
    scaled quick-profit tier would ALSO have fired. This module reads only its own 15% target
    and holds. Kills the same L7 mutation at a second, independent gain level."""
    d = _decide(entry_price=5.00, sellable=5.32, printed_bid=5.32)
    assert d.reason is ExitReason.HOLD, (
        f"a long-term lot sold at +6.4%, inside its own 15% target: {d.reason} ({d.detail})")


def test_target_still_fires_at_its_own_fifteen_percent_on_the_same_five_hundred_dollar_lot():
    """The control completing the table: +16% ($580 of $500) is past this module's OWN 15%
    target and DOES fire TARGET -- proving the three holds above are the band actually working,
    not every sale silently suppressed."""
    d = _decide(entry_price=5.00, sellable=5.80, printed_bid=5.80)
    assert d.reason is LongTermExitReason.TARGET


def test_no_sale_without_a_fresh_printed_bid():
    """A degraded or stale quote sells nothing (CLAUDE.md: never a stale or modelled price)."""
    d = _decide(sellable=None, printed_bid=None)
    assert d.reason is ExitReason.HOLD
    assert "no fresh printed bid" in d.detail


def test_a_stale_quote_age_withholds_the_sale_even_at_the_target():
    d = _decide(sellable=11.50, printed_bid=11.50, quote_age_s=10_000.0)
    assert d.reason is ExitReason.HOLD


def test_never_session_end_however_late_in_the_day_with_the_same_day_rule_off():
    """CHANGED 18 Nov 2026 (LONG-TERM-SAME-DAY, plan section 6.4): this test said "the entire point
    of this module: no SESSION_END rung exists here at all", the rule paper ran until then. A lot is
    now sold the day it is bought while ``long_term_same_day_only`` is on (``tests/
    test_long_term_same_day.py`` pins that). What this test keeps is the OFF state: a profile built
    directly has ``same_day_only`` False, and with the rollback row set a lot is carried overnight
    exactly as before, whatever window the caller passes."""
    late = dt.datetime(2026, 9, 3, 15, 55, tzinfo=ET)
    for window in (None, 20.0, 30.0):
        d = decide(now=late, entry_price=10.00, mark=10.00, sellable=10.05, opened_at=OPENED,
                  expiry=dt.date(2026, 10, 30), config={}, next_event_date=None,
                  printed_bid=10.05, quote_age_s=5.0, profile=PROFILE,
                  close_before_end_min=window)
        assert d.reason is not ExitReason.SESSION_END
        assert d.reason is ExitReason.HOLD
        assert "session_end" not in str(d.reason).lower()
    assert PROFILE.same_day_only is False
