"""Getting out. There was no exit path at all, which is a total loss by default.

The engine only ever bought. `Side.SELL` appeared nowhere in the live path, so
every position was held to expiry, and since the affordable universe is entirely
out of the money, expiry means zero.
"""
import datetime as dt

import pytest

from tbot.market_calendar import ET, session_for
from tbot.risk.exits import (
    SESSION_HOURS,
    ExitReason,
    ExitRules,
    should_exit,
    trading_hours_between,
)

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

    The inputs used to be theta=-0.35 held for eight *calendar* hours, which
    only cleared the old budget because eight hours before 11:00 is 03:00 and
    the arithmetic read that as 8/6.5 = 1.23 sessions of decay. The real figure
    is 1.5 trading hours. This now uses the fastest bucket the repo has
    measured, the 0DTE median of 94% a day, which on a $1.20 premium is $1.128.
    """
    d = decide(theta=-1.128, opened_at=dt.datetime(2026, 9, 4, 9, 30, tzinfo=ET),
               mark=1.15)
    assert d.reason is ExitReason.THETA
    assert "decay has taken" in d.detail


def test_the_hard_time_limit_closes_a_position_that_is_going_nowhere():
    """Three trading hours, both stamps inside the same session.

    The stamps used to be 08:00 to 11:00, which is three hours on a wall clock
    and 1.5 in a session that does not open until 09:30.
    """
    d = decide(now=dt.datetime(2026, 9, 4, 13, 0, tzinfo=ET),
               opened_at=dt.datetime(2026, 9, 4, 10, 0, tzinfo=ET))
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


# ------------------------------------------------- a guard that cannot fire
def test_theta_budget_was_unreachable_within_the_hold_window():
    """The budget was 0.35 and nothing could ever spend it.

    Decay is charged as a fraction of one day's theta: the hold is capped at
    ``max_hold_hours`` against a 6.5-hour session, so the most any position can
    spend is 2.0/6.5 = 30.77% of a day's decay. Reaching 0.35 needed a rate of
    0.35 * 6.5 / 2.0 = 113.75% a day. The fastest bucket ever measured here is
    the 0DTE median at 94%, which tops out at 0.94 * 0.3077 = 28.9%. THETA had
    never fired and could not.
    """
    r = ExitRules()
    fastest_measured_daily_decay = 0.94
    most_that_can_ever_be_spent = fastest_measured_daily_decay * (
        r.max_hold_hours / SESSION_HOURS)
    assert most_that_can_ever_be_spent == pytest.approx(0.2892, abs=1e-4)
    assert r.theta_budget < most_that_can_ever_be_spent, (
        "theta_budget must be reachable inside max_hold_hours at a decay rate "
        "this universe has actually shown"
    )


def test_the_affordable_universe_can_actually_spend_the_budget(snapshot):
    """The same question asked of the captured chain instead of the arithmetic.

    The derivation and the capture disagree on the worst rate — 94% a day
    against 118.8% — so the guard is settled empirically. Of the 918 affordable
    contracts in the 2026-09-03 Cboe capture that publish a theta, exactly one
    could have cleared the old 0.35 budget inside the two-hour window, and only
    in its last seconds. 64 can clear 0.20.
    """
    r = ExitRules()
    share_of_a_session = r.max_hold_hours / SESSION_HOURS
    rates = [abs(q.theta) / q.mid for q in snapshot.quotes
             if q.mid and q.theta is not None and q.mid * 100 <= 150]
    assert len(rates) == 918
    assert sum(1 for x in rates if x * share_of_a_session >= 0.35) == 1
    assert sum(1 for x in rates if x * share_of_a_session >= r.theta_budget) == 64


def test_theta_fires_on_the_fastest_measured_bucket_inside_the_window():
    """0DTE at the measured 94% a day reaches the budget at 1.38 trading hours.

    0.20 * 6.5 / 0.94 = 1.383 hours, 37 minutes inside the two-hour clock, so
    the guard cuts the position short rather than being pre-empted by TIME.
    """
    entry = 1.20
    theta = -0.94 * entry                    # the 0DTE median, in dollars a day
    opened = dt.datetime(2026, 9, 4, 9, 30, tzinfo=ET)
    at_1h = should_exit(now=opened + dt.timedelta(hours=1), entry_price=entry,
                        mark=entry, opened_at=opened, expiry=EXPIRY, theta=theta)
    assert at_1h.reason is ExitReason.HOLD   # 0.94 * 1/6.5 = 14.5%, under budget

    later = opened + dt.timedelta(hours=1, minutes=30)
    at_1h30 = should_exit(now=later, entry_price=entry, mark=entry,
                          opened_at=opened, expiry=EXPIRY, theta=theta)
    assert at_1h30.reason is ExitReason.THETA
    assert trading_hours_between(opened, later) < ExitRules().max_hold_hours


# --------------------------------------------- held time is not a wall clock
def test_held_time_was_wall_clock_divided_by_a_session():
    """15:00 Monday to 10:00 Tuesday is 1.5 trading hours, not 19 calendar ones.

    One hour to Monday's close plus half an hour from Tuesday's open. The old
    code took the 19-hour difference and divided it by 6.5, charging the
    position 2.9 sessions of decay and putting it 9.5x past a two-hour clock it
    had barely started.
    """
    opened = dt.datetime(2026, 9, 14, 15, 0, tzinfo=ET)     # Monday
    now = dt.datetime(2026, 9, 15, 10, 0, tzinfo=ET)        # Tuesday
    assert (now - opened).total_seconds() / 3600.0 == 19.0
    assert trading_hours_between(opened, now) == pytest.approx(1.5)

    d = should_exit(now=now, entry_price=1.20, mark=1.20, opened_at=opened,
                    expiry=dt.date(2026, 9, 18), theta=None)
    assert d.reason is ExitReason.HOLD
    assert "1.5 trading hours" in d.detail


def test_a_weekend_contributes_no_trading_hours():
    opened = dt.datetime(2026, 9, 11, 15, 0, tzinfo=ET)     # Friday
    now = dt.datetime(2026, 9, 14, 10, 0, tzinfo=ET)        # Monday
    assert (now - opened).total_seconds() / 3600.0 == 67.0
    assert trading_hours_between(opened, now) == pytest.approx(1.5)


def test_a_holiday_contributes_no_trading_hours():
    """Labor Day 2026 falls on 7 September, and the calendar is what says so."""
    assert session_for(dt.date(2026, 9, 7)) is None
    opened = dt.datetime(2026, 9, 4, 15, 0, tzinfo=ET)      # Friday
    now = dt.datetime(2026, 9, 8, 10, 0, tzinfo=ET)         # Tuesday
    assert (now - opened).total_seconds() / 3600.0 == 91.0
    assert trading_hours_between(opened, now) == pytest.approx(1.5)


def test_an_early_close_is_not_a_full_session():
    """2026 has exactly two 13:00 closes; a nominal 6.5 hours would overcount."""
    early = [d for d in (dt.date(2026, 11, 27), dt.date(2026, 12, 24))
             if (s := session_for(d)) is not None and s.is_early_close]
    assert len(early) == 2
    day = early[0]
    opened = dt.datetime(day.year, day.month, day.day, 12, 0, tzinfo=ET)
    now = dt.datetime(day.year, day.month, day.day, 15, 0, tzinfo=ET)
    assert trading_hours_between(opened, now) == pytest.approx(1.0)


def test_time_never_runs_backwards():
    now = dt.datetime(2026, 9, 4, 11, 0, tzinfo=ET)
    assert trading_hours_between(now, now) == 0.0
    assert trading_hours_between(now + dt.timedelta(hours=1), now) == 0.0


def test_a_naive_timestamp_is_an_error_not_a_guess():
    """Guessing a zone is how sessions end up an hour wrong."""
    with pytest.raises(ValueError):
        trading_hours_between(dt.datetime(2026, 9, 4, 10, 0), NOW)


# ------------------------------------------------------------- the DTE floor
def test_min_dte_to_hold_was_declared_and_never_read():
    """The field existed, had a docstring, and changed nothing.

    Raising the floor to three days must make a contract with two days left
    close for EXPIRY at the session cutoff instead of riding the generic
    session-end flatten. Under the default floor of one day the same contract
    is only flattened for SESSION_END, which is the distinction the field
    exists to draw.
    """
    late = dt.datetime(2026, 9, 4, 15, 45, tzinfo=ET)
    common = dict(now=late, entry_price=1.20, mark=1.25, opened_at=late,
                  expiry=dt.date(2026, 9, 6), theta=None)

    assert should_exit(**common).reason is ExitReason.SESSION_END
    strict = should_exit(**common, rules=ExitRules(min_dte_to_hold=3))
    assert strict.reason is ExitReason.EXPIRY
    assert strict.urgency == "immediate"
    assert "3d floor" in strict.detail


def test_the_dte_floor_does_not_churn_a_position_mid_session():
    """The floor is a carry policy, not a reason to sell what was just bought.

    Round-trip friction is $15-46, so a rule that closed a fresh position the
    moment it could no longer complete a full two-hour hold before the bell
    would pay that twice for nothing. R11 already refuses to open a 0DTE after
    15:00 ET, so the carry decision belongs at the cutoff and nowhere earlier.
    """
    mid = dt.datetime(2026, 9, 4, 14, 0, tzinfo=ET)
    d = should_exit(now=mid, entry_price=1.20, mark=1.20, opened_at=mid,
                    expiry=dt.date(2026, 9, 4), theta=None,
                    rules=ExitRules(min_dte_to_hold=5))
    assert d.reason is ExitReason.HOLD


# ---------------------------------------------------------- every guard fires
def test_every_exit_reason_can_actually_fire():
    """A guard that cannot fire is not a guard.

    THETA was provably unreachable for the life of this module and nothing
    noticed, because a guard that never fires looks exactly like a guard whose
    condition never arose.
    """
    late = dt.datetime(2026, 9, 4, 15, 45, tzinfo=ET)
    open_bell = dt.datetime(2026, 9, 4, 9, 30, tzinfo=ET)
    cases = {
        ExitReason.UNPRICEABLE: decide(mark=None),
        ExitReason.EXPIRY: decide(expiry=dt.date(2026, 9, 3)),
        ExitReason.SESSION_END: should_exit(
            now=late, entry_price=1.20, mark=1.20, opened_at=late,
            expiry=EXPIRY, theta=None),
        ExitReason.TARGET: decide(mark=1.80),
        ExitReason.STOP: decide(mark=0.60),
        ExitReason.THETA: should_exit(
            now=dt.datetime(2026, 9, 4, 11, 0, tzinfo=ET), entry_price=1.20,
            mark=1.20, opened_at=open_bell, expiry=EXPIRY, theta=-1.128),
        ExitReason.TIME: should_exit(
            now=dt.datetime(2026, 9, 4, 13, 0, tzinfo=ET), entry_price=1.20,
            mark=1.20, opened_at=open_bell, expiry=EXPIRY, theta=-0.01),
        ExitReason.HOLD: decide(),
    }
    assert set(cases) == set(ExitReason), "a reason with no worked example"
    for reason, decision in cases.items():
        assert decision.reason is reason, (
            f"{reason} did not fire on an input built to trigger it; "
            f"got {decision.reason}: {decision.detail}"
        )


def test_unpriceable_is_now_reachable_through_the_engine():
    """Un-xfailed exactly as its own reason instructed.

    It was marked `xfail(strict=True)` with the note that the fix belonged in
    health.py and engine.py, and that when L1_FROZEN could close it would XPASS
    and must be un-xfailed. It does, and it is.

    The deadlock was worse than the reason described: L1 is entered when *one*
    position cannot be priced, and `_run_exits` is gated on `may_close`, so a
    single contract losing its mark froze exits on the whole book. Verified end
    to end -- an engine that opens a position and then loses its mark now closes
    it with "unpriceable: no mark available" instead of holding it forever.
    """
    from tbot.ops.health import Level

    assert Level.L1_FROZEN.may_close
    assert not Level.L1_FROZEN.may_open, "no new risk while a position is unpriced"


# ------------------------------------- the operator's same-day expiry rule
def test_a_same_day_expiry_is_closed_at_1530_not_1540():
    """The operator's rule: same-day expiry closes at 15:30 ET.

    It was not being followed. `expiry_force_close_at` said "15:30" in config and
    was read nowhere; the expiry branch used the general 20-minute window, so a
    contract expiring today was carried to 15:40 — ten minutes past the rule,
    with assignment risk rising the whole way.
    """
    today = dt.date(2026, 9, 8)
    at_1530 = dt.datetime(2026, 9, 8, 15, 30, tzinfo=ET)
    at_1400 = dt.datetime(2026, 9, 8, 14, 0, tzinfo=ET)

    # At 15:30 exactly, thirty minutes remain and the rule binds.
    closed = should_exit(now=at_1530, entry_price=1.20, mark=1.25,
                         opened_at=at_1400, expiry=today, theta=None)
    assert closed.reason is ExitReason.EXPIRY
    assert closed.urgency == "immediate"

    # The old behaviour was to carry it to 15:40. Prove that window is gone.
    at_1535 = dt.datetime(2026, 9, 8, 15, 35, tzinfo=ET)
    late = should_exit(now=at_1535, entry_price=1.20, mark=1.25,
                       opened_at=at_1400, expiry=today, theta=None)
    assert late.reason is ExitReason.EXPIRY


def test_a_same_day_expiry_is_still_held_at_1525():
    """The boundary binds at 15:30, not before it."""
    today = dt.date(2026, 9, 8)
    at_1525 = dt.datetime(2026, 9, 8, 15, 25, tzinfo=ET)
    held = should_exit(now=at_1525, entry_price=1.20, mark=1.25,
                       opened_at=dt.datetime(2026, 9, 8, 14, 0, tzinfo=ET),
                       expiry=today, theta=None)
    assert held.reason is not ExitReason.EXPIRY


def test_a_later_expiry_still_uses_the_general_window():
    """Only the contract at or below the DTE floor gets out early. A position
    with days left is flattened with the rest of the book at 15:40."""
    at_1535 = dt.datetime(2026, 9, 8, 15, 35, tzinfo=ET)
    d = should_exit(now=at_1535, entry_price=1.20, mark=1.25,
                    opened_at=dt.datetime(2026, 9, 8, 15, 0, tzinfo=ET),
                    expiry=dt.date(2026, 9, 18), theta=None)
    assert d.reason is not ExitReason.EXPIRY, "not an expiring contract"


def test_the_rule_survives_a_half_day():
    """Expressed in minutes before the close, not as a wall clock.

    2026-11-27 closes at 13:00, so the same-day cutoff must be 12:30. A literal
    "15:30" would be two and a half hours after the bell — a rule that looks
    right in config and is wrong twice a year.
    """
    half_day = dt.date(2026, 11, 27)
    at_1231 = dt.datetime(2026, 11, 27, 12, 31, tzinfo=ET)
    d = should_exit(now=at_1231, entry_price=1.20, mark=1.25,
                    opened_at=dt.datetime(2026, 11, 27, 11, 0, tzinfo=ET),
                    expiry=half_day, theta=None)
    assert d.reason is ExitReason.EXPIRY


# ---------------------------------------------- opening inside the flatten
def test_nothing_opens_inside_the_session_end_flatten_window():
    """The mistake: buy at 15:45, sell at 15:46 because the bell is coming.

    Exits run before entries in the same cycle, so a position opened inside the
    flatten window is closed by the very next tick for SESSION_END -- a full
    round trip of spread, $9 to $15 on this chain, to hold a contract for under
    twenty minutes with the outcome decided by the clock rather than the thesis.
    """
    from tbot.risk.exits import too_late_to_open

    assert too_late_to_open(dt.datetime(2026, 9, 8, 15, 45, tzinfo=ET))
    assert too_late_to_open(dt.datetime(2026, 9, 8, 15, 40, tzinfo=ET))
    assert not too_late_to_open(dt.datetime(2026, 9, 8, 15, 39, tzinfo=ET))
    assert not too_late_to_open(dt.datetime(2026, 9, 8, 10, 0, tzinfo=ET))


def test_the_flatten_window_follows_an_early_close_rather_than_a_clock():
    """2026-11-27 closes at 13:00, so the window is 12:40 to 13:00. A wall-clock
    rule would put it two and a half hours after the bell."""
    from tbot.risk.exits import too_late_to_open

    assert too_late_to_open(dt.datetime(2026, 11, 27, 12, 45, tzinfo=ET))
    assert not too_late_to_open(dt.datetime(2026, 11, 27, 12, 35, tzinfo=ET))


def test_there_is_nothing_to_be_late_for_outside_a_session():
    """R13 refuses those orders on its own; duplicating it here would make a
    closed market look like a late one."""
    from tbot.risk.exits import too_late_to_open

    assert not too_late_to_open(dt.datetime(2026, 9, 5, 15, 45, tzinfo=ET))


def test_unpriceable_is_unreachable_through_the_engine():
    """`ExitReason.UNPRICEABLE` could never fire.

    An unpriceable position is what drives the ladder to L1_FROZEN, and
    `_run_exits` is gated on `may_close` -- which L1 used to refuse. So the rule
    written to close a position that cannot be priced was unreachable from the
    only state that produces one, and a single contract losing its mark froze
    exits across the whole book.
    """
    from tbot.ops.health import Level

    assert Level.L1_FROZEN.may_close, (
        "an unpriceable position freezes the ladder below the level at which "
        "the engine runs exits, so should_exit is never asked about it")
