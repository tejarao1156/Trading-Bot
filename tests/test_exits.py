"""Getting out. There was no exit path at all, which is a total loss by default.

The engine only ever bought. `Side.SELL` appeared nowhere in the live path, so
every position was held to expiry, and since the affordable universe is entirely
out of the money, expiry means zero.
"""
import datetime as dt

from tbot.market_calendar import ET
from tbot.risk.exits import ExitReason, ExitRules, should_exit

# Mid-session on a normal trading Friday, well clear of the close.
NOW = dt.datetime(2026, 9, 4, 11, 0, tzinfo=ET)
EXPIRY = dt.date(2026, 9, 18)


def decide(**kw):
    base = dict(now=NOW, entry_price=1.20, mark=1.20, opened_at=NOW,
                expiry=EXPIRY, theta=None)
    base.update(kw)
    return should_exit(**base)


# ------------------------------------------------------------------ the basics
def test_a_fresh_position_at_its_entry_price_is_held():
    d = decide()
    assert d.reason is ExitReason.HOLD
    assert not d.should_close


def test_the_target_closes_the_position():
    assert decide(mark=1.80).reason is ExitReason.TARGET      # +50%


def test_the_stop_closes_the_position():
    assert decide(mark=0.60).reason is ExitReason.STOP        # -50%


def test_target_and_stop_are_symmetric_so_a_coin_flip_breaks_even():
    """The geometry that was inverted.

    Measured on the live chain: target = 10x friction against a stop of half the
    premium gave a break-even win rate of 64% to 87%, median 76%, because the
    $150 cap forces contracts whose friction is $1-$5 while their premium is
    $70-$150. A rule calibrated for $15-46 friction inverts on this population.
    """
    r = ExitRules()
    assert r.target_fraction == r.stop_fraction
    break_even = r.stop_fraction / (r.stop_fraction + r.target_fraction)
    assert break_even == 0.50


# ------------------------------------------------------------------- the clock
def test_decay_closes_a_position_before_price_does():
    """The measurement this module exists for.

    Not one affordable contract decays slower than 9% a day; the median at 1-7
    days is 27%. A position can be flat on price and still be losing.
    """
    d = decide(theta=-0.35, opened_at=NOW - dt.timedelta(hours=8), mark=1.15)
    assert d.reason is ExitReason.THETA
    assert "decay has taken" in d.detail


def test_the_hard_time_limit_closes_a_position_that_is_going_nowhere():
    d = decide(opened_at=NOW - dt.timedelta(hours=3))
    assert d.reason is ExitReason.TIME


def test_a_position_inside_its_window_with_light_decay_is_held():
    d = decide(theta=-0.02, opened_at=NOW - dt.timedelta(minutes=30), mark=1.25)
    assert d.reason is ExitReason.HOLD


# ------------------------------------------------------------- never overnight
def test_nothing_is_carried_overnight():
    """A 0DTE contract expires worthless and a short-dated one gaps."""
    late = dt.datetime(2026, 9, 4, 15, 45, tzinfo=ET)
    d = should_exit(now=late, entry_price=1.20, mark=1.25, opened_at=late,
                    expiry=EXPIRY, theta=None)
    assert d.reason is ExitReason.SESSION_END
    assert d.urgency == "immediate"


def test_a_contract_expiring_today_is_closed_before_the_bell():
    late = dt.datetime(2026, 9, 4, 15, 45, tzinfo=ET)
    d = should_exit(now=late, entry_price=1.20, mark=1.25, opened_at=late,
                    expiry=dt.date(2026, 9, 4), theta=None)
    assert d.reason is ExitReason.EXPIRY
    assert d.urgency == "immediate"


def test_an_already_expired_contract_is_closed_immediately():
    d = decide(expiry=dt.date(2026, 9, 3))
    assert d.reason is ExitReason.EXPIRY


# ------------------------------------------------------------------ blind risk
def test_a_position_that_cannot_be_priced_is_closed_not_held():
    """Exiting blind is bad. Holding blind is worse: it cannot be risk-managed
    and it freezes the capability ladder."""
    d = decide(mark=None)
    assert d.reason is ExitReason.UNPRICEABLE
    assert d.urgency == "immediate"


# --------------------------------------------------------------------- order
def test_expiry_outranks_a_profitable_target():
    """Severity ordering: what loses the whole position comes first."""
    late = dt.datetime(2026, 9, 4, 15, 50, tzinfo=ET)
    d = should_exit(now=late, entry_price=1.20, mark=5.00, opened_at=late,
                    expiry=dt.date(2026, 9, 4), theta=None)
    assert d.reason is ExitReason.EXPIRY


def test_the_stop_outranks_the_clock():
    d = decide(mark=0.50, opened_at=NOW - dt.timedelta(hours=5), theta=-0.9)
    assert d.reason is ExitReason.STOP
