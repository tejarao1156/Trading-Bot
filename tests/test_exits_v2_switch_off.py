"""Requirement zero (DESIGN-exits-v2.md, the operator's build order): nothing
in this group may degrade the app. Every new behaviour sits behind its own
switch, every switch defaults off, and with a switch off the bot must decide
exactly as it did before this group existed.

These tests call ``should_exit`` exactly as the pre-v2 callers do -- no
``trail_stop``, no ``trend``, no non-default ``ExitRules`` -- and check the
decision against the same fixtures ``tests/test_exits.py`` already uses. If a
default in ``ExitRules`` or a new branch in ``should_exit`` ever changes what
an old caller gets back, one of these fails.
"""
from __future__ import annotations

import datetime as dt

from tbot.market_calendar import ET
from tbot.risk.exits import ExitReason, ExitRules, should_exit

NOW = dt.datetime(2026, 9, 4, 11, 0, tzinfo=ET)
EXPIRY = dt.date(2026, 9, 18)


def decide(**kw):
    base = dict(now=NOW, entry_price=1.20, mark=1.20, opened_at=NOW,
                expiry=EXPIRY, theta=None)
    base.update(kw)
    return should_exit(**base)


def test_the_switches_default_off():
    r = ExitRules()
    assert r.trailing_enabled is False
    assert r.trend_mode == "off"


def test_an_old_caller_with_no_v2_arguments_still_gets_a_hold():
    d = decide()
    assert d.reason is ExitReason.HOLD


def test_an_old_caller_still_gets_target():
    assert decide(mark=1.80).reason is ExitReason.TARGET


def test_an_old_caller_still_gets_stop():
    assert decide(mark=0.60).reason is ExitReason.STOP


def test_a_trail_stop_supplied_with_the_switch_off_changed_nothing():
    """The mistake this guards: a caller further up the stack (engine
    wiring) computes and passes a ``trail_stop`` every cycle regardless of
    the operator's switch, on the assumption that leaving the switch off is
    enough. It is not enough unless ``should_exit`` itself refuses to act on
    that argument while ``trailing_enabled`` is False -- a second,
    independent gate inside the one function every caller shares.
    """
    off = ExitRules(trailing_enabled=False)
    with_trail = decide(entry_price=2.00, mark=1.90, sellable=1.90,
                        trail_stop=1.95, rules=off)
    without_trail = decide(entry_price=2.00, mark=1.90, sellable=1.90,
                           rules=off)
    assert with_trail.reason == without_trail.reason
    assert with_trail.reason is not ExitReason.TRAIL


def test_a_trend_verdict_supplied_with_the_mode_off_changed_nothing():
    """The mistake: the verdict used here had ``bar_ts`` before
    ``opened_at`` (both defaulted from the same ``NOW``), so the
    ``bar_ts >= opened_at`` guard already withheld TREND before the
    ``trend_mode == "act"`` gate was ever reached -- removing the mode
    check entirely still left this test green. ``opened_at`` is set well
    before ``bar_ts`` here, and the position is priced fee-net profitable
    (see ``test_the_trend_profit_check_counted_the_spread_twice`` for why
    the default fee is small), so the mode switch is the ONLY thing left
    that can withhold TREND -- a mutation that ignores ``trend_mode`` must
    fail this test.
    """
    from tbot.risk.exits import TrendVerdict
    off = ExitRules(trend_mode="off")
    opened_at = NOW - dt.timedelta(minutes=10)
    bar_ts = NOW - dt.timedelta(minutes=2)      # after opened_at, bar closed
    verdict = TrendVerdict(fired=True, bar_ts=bar_ts, reason="edge")
    with_trend = decide(entry_price=2.00, mark=2.50, sellable=2.50,
                        trend_verdict=verdict, rules=off, opened_at=opened_at,
                        occ_symbol="TSLA260925C00380000")
    without_trend = decide(entry_price=2.00, mark=2.50, sellable=2.50,
                           rules=off, opened_at=opened_at,
                           occ_symbol="TSLA260925C00380000")
    assert with_trend.reason == without_trend.reason
    assert with_trend.reason is not ExitReason.TREND

    # And with mode="act" (everything else identical), the same verdict DOES
    # fire -- proving the mode switch, not the bar-age or profit guards, is
    # what the "off" case above is actually exercising.
    on = ExitRules(trend_mode="act")
    with_act = decide(entry_price=2.00, mark=2.50, sellable=2.50,
                      trend_verdict=verdict, rules=on, opened_at=opened_at,
                      occ_symbol="TSLA260925C00380000")
    assert with_act.reason is ExitReason.TREND
