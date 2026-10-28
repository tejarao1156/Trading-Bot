"""LONG-TERM (27 Oct 2026): `long_term_exits.decide`'s own precedence, called directly."""
import datetime as dt

import pytest

from tbot.compute.long_term import LongTermProfile
from tbot.market_calendar import ET
from tbot.risk.exits import ExitReason
from tbot.risk.long_term_exits import LongTermExitReason, decide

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


def test_no_sale_without_a_fresh_printed_bid():
    """A degraded or stale quote sells nothing (CLAUDE.md: never a stale or modelled price)."""
    d = _decide(sellable=None, printed_bid=None)
    assert d.reason is ExitReason.HOLD
    assert "no fresh printed bid" in d.detail


def test_a_stale_quote_age_withholds_the_sale_even_at_the_target():
    d = _decide(sellable=11.50, printed_bid=11.50, quote_age_s=10_000.0)
    assert d.reason is ExitReason.HOLD


def test_never_session_end_however_late_in_the_day():
    """The entire point of this module: no SESSION_END rung exists here at all."""
    late = dt.datetime(2026, 9, 3, 15, 55, tzinfo=ET)
    d = decide(now=late, entry_price=10.00, mark=10.00, sellable=10.05, opened_at=OPENED,
              expiry=dt.date(2026, 10, 30), config={}, next_event_date=None,
              printed_bid=10.05, quote_age_s=5.0, profile=PROFILE)
    assert d.reason is not ExitReason.SESSION_END
    assert "session_end" not in str(d.reason).lower()
