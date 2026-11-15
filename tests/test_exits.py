"""Getting out. There was no exit path at all, which is a total loss by default.

The engine only ever bought. `Side.SELL` appeared nowhere in the live path, so
every position was held to expiry, and since the affordable universe is entirely
out of the money, expiry means zero.
"""
import datetime as dt
import inspect

import pytest

from tbot.config import load_config
from tbot.market_calendar import ET, session_for
from tbot.risk import exits
from tbot.risk.exits import (
    SESSION_HOURS,
    ExitReason,
    ExitRules,
    exit_limit,
    should_exit,
    trading_hours_between,
)

# Mid-session on a normal trading Friday, well clear of the close.
NOW = dt.datetime(2026, 9, 4, 11, 0, tzinfo=ET)
EXPIRY = dt.date(2026, 9, 18)

# The capture the cost measurements below are taken from.
SNAP_ASOF = dt.date(2026, 9, 3)

# OPERATOR-MANUAL-CLOSE (9 Nov 2026): `should_exit` can never return this reason -- it is
# constructed directly by `Engine._run_exits`'s own short circuit (`ExitDecision(ExitReason.
# OPERATOR_MANUAL, ...)`) BEFORE `should_exit` is even called for that position, exactly like
# the engine's `is_long_term` branch never reaches `should_exit` either. The two exhaustive scans
# below ("every reason has a worked example") are specifically about what `should_exit` itself
# can return, so this one is excluded by name rather than given an unreachable `decide(...)`
# case. See `tests/test_manual_close_engine_short_circuit.py` for OPERATOR_MANUAL's own coverage.
NOT_PRODUCED_BY_SHOULD_EXIT = frozenset({ExitReason.OPERATOR_MANUAL})


def decide(**kw):
    base = dict(now=NOW, entry_price=1.20, mark=1.20, opened_at=NOW,
                expiry=EXPIRY, theta=None)
    base.update(kw)
    return should_exit(**base)


def _tradable_under_the_cap(snapshot):
    """Every hard constraint applied before anything is measured on it.

    Rank only what you can buy: a cost or reachability figure taken over
    contracts the risk engine would reject describes a universe this bot never
    trades. These are R3-R5 and R11 plus the operator's $150 per-contract cap.
    """
    cfg = load_config(env={})
    return [
        q for q in snapshot.quotes
        if q.mid is not None and q.is_standard and q.mid >= cfg["min_premium"]
        and q.spread_fraction is not None
        and q.spread_fraction <= cfg["max_spread_fraction"]
        and q.open_interest >= cfg["min_open_interest"]
        and cfg["single_leg_delta_min"] <= abs(q.delta) <= cfg["single_leg_delta_max"]
        and 0 <= q.dte(SNAP_ASOF) <= cfg["max_dte"]
        and q.mid * 100 <= 150
    ]


def _round_trip_cost(q) -> float:
    """One full spread plus the fees a round trip actually pays, in dollars.

    The SEC fee is levied on the sell side only and is $20.60 per million of
    proceeds, which on a $150 contract is $0.003 -- below a tenth of a cent, so
    it is left out rather than carried as false precision.
    """
    cfg = load_config(env={})
    fees = (cfg["fee_occ_per_contract"] * 2 + cfg["fee_orf_per_contract"] * 2
            + cfg["fee_taf_per_contract_sell"]
            + cfg["commission_per_contract"] * 2)
    return q.round_trip_friction() + fees


# ------------------------------------------------------------------ the basics
def test_a_fresh_position_at_its_entry_price_is_held():
    d = decide()
    assert d.reason is ExitReason.HOLD
    assert not d.should_close


def test_the_target_closes_the_position():
    assert decide(mark=1.80).reason is ExitReason.TARGET      # +50%


def test_the_stop_closes_the_position():
    assert decide(mark=0.60).reason is ExitReason.STOP        # -50%


def test_target_and_stop_are_symmetric():
    """The geometry that was inverted.

    Measured on the live chain: target = 10x friction against a stop of half the
    premium gave a break-even win rate of 64% to 87%, median 76%, because the
    $150 cap forces contracts whose friction is $1-$5 while their premium is
    $70-$150. A rule calibrated for $15-46 friction inverts on this population.

    What the symmetry buys is measured in
    ``test_the_fair_coin_break_even_ignored_the_round_trip``, which replaces the
    assertion that used to live here. That one computed
    ``stop / (stop + target)`` from the fractions alone, got 0.50, and called it
    a fair coin -- an arithmetic identity for any symmetric pair, true in a
    world with no spread and no fees and in no other.
    """
    r = ExitRules()
    assert r.target_fraction == r.stop_fraction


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

    ``theta`` is supplied rather than left None. It used to be left None, and
    that reached the clock only because an absent theta was charged as no decay
    at all -- so the test for the hard clock was passing on the strength of the
    bug in the guard above it. -$0.20 on a $1.20 premium is 16.7% a day, the
    measured 15-30 DTE median, which over three hours spends 7.7% of a 20%
    budget and leaves the clock to do the closing.
    """
    d = decide(now=dt.datetime(2026, 9, 4, 13, 0, tzinfo=ET),
               opened_at=dt.datetime(2026, 9, 4, 10, 0, tzinfo=ET),
               theta=-0.20)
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

    # A published theta, not None: the point here is the hold arithmetic, and
    # leaving it None used to reach HOLD only because an absent theta was
    # charged as no decay. -$0.20 on $1.20 is 16.7% a day, the measured 15-30
    # DTE median, which over 1.5 hours spends 3.8% of a 20% budget.
    d = should_exit(now=now, entry_price=1.20, mark=1.20, opened_at=opened,
                    expiry=dt.date(2026, 9, 18), theta=-0.20)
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
        # LOSER-CUT (STACK-1, 2026-10-13): off by default, so the worked example turns it on.
        # Thirty trading minutes after the fill, a fresh printed bid $6 under the $1.20 paid,
        # and a peak that never got to paid + $5: the ladder's other rungs (the -50% stop, the
        # hold limit, theta) are all still far away, so the cut, not they, is the reason.
        ExitReason.LOSER_CUT: decide(
            mark=1.15, sellable=1.14, quote_age_s=5.0, printed_bid=1.14, peak_bid=1.20,
            opened_at=NOW - dt.timedelta(minutes=30),
            rules=ExitRules(loser_cut_enabled=True)),
        # QUICK-PROFIT (2026-10-05): off by default like the v2 switches, so the worked
        # example turns it on. A bid $12 above the $1.20 paid, nowhere near +50%, on a quote the
        # engine would call fresh (QUICK-PROFIT-2: an unknown age withholds the tier).
        ExitReason.QUICK_PROFIT: decide(
            mark=1.33, sellable=1.32, quote_age_s=5.0, printed_bid=1.32,
            rules=ExitRules(quick_profit_enabled=True)),
        # GIVEBACK (PROFIT-TURN, 13 Oct 2026): off by default, so the worked example turns it on
        # and hands it the verdict the engine's per-cycle step produced: a bid $5 above the
        # $1.20 paid at its peak, now two ticks under it, fresh and printed.
        ExitReason.GIVEBACK: decide(
            mark=1.24, sellable=1.23, quote_age_s=5.0, printed_bid=1.23,
            giveback=exits.GivebackReading(
                fired=True, bid=1.23, previous_bid=1.25, peak_bid=1.25, armed=True,
                sell_at=1.23),
            rules=ExitRules(giveback_enabled=True)),
        # MACD_RSI (MACD-RSI, 18 Oct 2026): off by default, so the worked example turns it on
        # and hands it a verdict that fired on a five-minute bar that closed after the fill: a
        # fresh printed bid $3 above the $1.20 paid, under every price rung's trigger.
        ExitReason.MACD_RSI: decide(
            mark=1.24, sellable=1.23, quote_age_s=5.0, printed_bid=1.23,
            macd_rsi_exit=exits.MacdRsiExitVerdict(
                fired=True, bar_closes_at=NOW - dt.timedelta(seconds=30),
                reason="call lot, 10:55 bar: the MACD histogram turned down"),
            opened_at=NOW - dt.timedelta(minutes=10),
            rules=ExitRules(macd_rsi_exit_enabled=True)),
        # exits v2 (DESIGN-exits-v2.md sections 2 and 3): both switches are
        # off by default, so both worked examples flip the relevant one on.
        ExitReason.TRAIL: decide(
            entry_price=2.00, mark=2.90, sellable=2.30, trail_stop=2.35,
            rules=ExitRules(trailing_enabled=True)),
        ExitReason.TREND: decide(
            # A gross cent of profit is not enough once the fee-netted check
            # (design section 3.3 point 3) is applied -- see
            # test_a_trend_exit_fired_on_a_gross_profit_that_was_a_net_loss_after_fees
            # -- so this worked example uses a move large enough to clear the
            # conservative assumed exit fee, but still under the +50% TARGET
            # threshold so TREND, not TARGET, is the reason under test.
            entry_price=2.00, mark=2.60, sellable=2.60,
            opened_at=NOW - dt.timedelta(minutes=5),
            occ_symbol="TSLA260925C00380000",
            trend_verdict=exits.TrendVerdict(
                fired=True, bar_ts=NOW - dt.timedelta(seconds=90),
                reason="TR-DON(10) adverse edge, still holding"),
            rules=ExitRules(trend_mode="act")),
    }
    assert set(cases) | NOT_PRODUCED_BY_SHOULD_EXIT == set(ExitReason), (
        "a reason with no worked example")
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
    # 15:39 used to be outside the window and is now inside it, because the
    # gate is one cycle wider than the flatten: a position opened with 21
    # minutes to the bell is closed by the next tick with 20. See
    # `test_a_position_cannot_be_opened_one_cycle_before_the_flatten`.
    assert too_late_to_open(dt.datetime(2026, 9, 8, 15, 39, tzinfo=ET))
    assert not too_late_to_open(dt.datetime(2026, 9, 8, 15, 38, tzinfo=ET))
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


# ----------------------------------------------- unknown decay is not no decay
def test_an_unknown_theta_was_read_as_no_decay_at_all():
    """``if theta:`` could not tell an absent theta from a published zero.

    Unknown is never zero. The engine passes ``quote.theta if quote else None``,
    so every position whose contract had dropped out of the cycle's snapshot ran
    with the decay guard silently off -- and a contract that has dropped out of
    the chain is the one most in need of managing, not the least.

    Measured on the 2026-09-03 Cboe capture, over the 918 affordable contracts
    that publish a theta: median decay 11.3% of premium a day, p90 52.1%, p99
    103.8%, worst 118.8%. "No decay at all" is not in that distribution; its
    slowest member still loses 0.18% a day.
    """
    opened = dt.datetime(2026, 9, 4, 9, 30, tzinfo=ET)
    now = dt.datetime(2026, 9, 4, 11, 25, tzinfo=ET)      # 1.9h, inside the clock
    common = dict(now=now, entry_price=1.20, mark=1.20, opened_at=opened,
                  expiry=EXPIRY)

    published_zero = should_exit(**common, theta=0.0)
    unknown = should_exit(**common, theta=None)

    # SUPERSEDED 13 Oct 2026 (PROFIT-TURN, the risk refute pass): this asserted HOLD, "a published
    # zero is data". It is not: a long option does not decay at nothing, and a 0.0 theta is a
    # vendor's placeholder -- the entry filters already refuse it (`daily_decay_fraction`). An
    # unreadable theta is charged at the measured worst case exactly as an absent one is. See
    # `test_a_nan_or_zero_theta_was_read_as_no_decay_and_the_theta_exit_never_fired`.
    assert published_zero.reason is ExitReason.THETA, "a placeholder zero is not a decay rate"
    assert "assumed" in published_zero.detail
    assert unknown.reason is ExitReason.THETA, (
        "an absent theta was charged as no decay, which is the one rate the "
        "measured distribution does not contain")
    assert "assumed" in unknown.detail, "an assumed charge has to say so"


def test_an_assumed_decay_charge_is_labelled_as_assumed():
    """Provenance travels with the result.

    A modelled number is never quoted as a recorded one, so an operator reading
    the exit log can tell which THETA exits were measured and which were an
    assumption standing in for a missing field.
    """
    opened = dt.datetime(2026, 9, 4, 9, 30, tzinfo=ET)
    now = dt.datetime(2026, 9, 4, 11, 25, tzinfo=ET)
    measured = should_exit(now=now, entry_price=1.20, mark=1.20,
                           opened_at=opened, expiry=EXPIRY, theta=-1.128)
    assumed = should_exit(now=now, entry_price=1.20, mark=1.20,
                          opened_at=opened, expiry=EXPIRY, theta=None)
    assert measured.reason is assumed.reason is ExitReason.THETA
    assert "assumed" not in measured.detail
    assert "assumed" in assumed.detail


def test_the_assumed_decay_rate_can_only_shorten_a_hold():
    """The assumption is a bound, not an estimate.

    At the assumed rate the budget is reached after
    ``0.20 * 6.5 / 1.188 = 1.09`` trading hours, inside the 2.0h clock, so a
    position whose decay cannot be measured gets a shorter leash than one whose
    decay can. It can never buy a position more time than the clock allows.
    """
    r = ExitRules()
    hours_to_budget = r.theta_budget * SESSION_HOURS / r.assumed_daily_decay
    assert hours_to_budget == pytest.approx(1.094, abs=0.01)
    assert hours_to_budget < r.max_hold_hours


def test_the_assumed_rate_is_the_measured_worst_case_not_a_percentile(snapshot):
    """Why the worst case, and not the p90 this repository usually reaches for.

    An assumption that under-charges is the guard being off again. Of the 918
    affordable contracts in the 2026-09-03 capture the p90 decay rate is 52.1% a
    day, which over a full two-hour window spends 16.0% of the premium and never
    reaches the 20% budget: assuming the p90 would leave the unmeasured position
    running to the clock, exactly as reading the absent theta as zero did. The
    measured worst case bites, at 1.09 hours.
    """
    r = ExitRules()
    rates = sorted(abs(q.theta) / q.mid for q in snapshot.quotes
                   if q.mid and q.theta is not None and q.mid * 100 <= 150)
    assert len(rates) == 918
    share_of_a_session = r.max_hold_hours / SESSION_HOURS

    p90 = rates[int(0.90 * len(rates)) - 1]
    assert p90 == pytest.approx(0.521, abs=0.005)
    assert p90 * share_of_a_session < r.theta_budget, "a p90 assumption is inert"

    assert r.assumed_daily_decay == pytest.approx(max(rates), abs=1e-3)
    assert r.assumed_daily_decay * share_of_a_session >= r.theta_budget


# ------------------------------------- what a symmetric 50/50 actually costs
def test_the_fair_coin_break_even_ignored_the_round_trip(snapshot):
    """The docstring said 50%, a fair coin. It is not 50%, and costs are why.

    A win pays ``0.5P - c`` and a loss costs ``0.5P + c`` for premium P and
    round-trip friction c, so the break-even win rate is ``0.5 + c/P`` and can
    only equal 0.5 in a world with no spread and no fees. Measured on the
    2026-09-03 Cboe capture over the ten contracts that pass every risk filter
    under the $150 cap: friction of $1.08-$5.08 (one full spread) plus $0.08 of
    round-trip fees against premiums of $79.50-$148.00 puts the break-even at
    **51.4% to 54.9%, median 52.9%**.

    The geometry is still the right one -- the arrangement it replaced measured
    64% to 87%, median 76% -- but "a fair coin" is a claim about a costless
    world, and costs deciding the trade is this module's entire premise.

    This replaces a test that asserted ``break_even == 0.50``, which encoded the
    same omission it was meant to guard.
    """
    r = ExitRules()
    assert r.target_fraction == r.stop_fraction, "the legs are symmetric"

    universe = _tradable_under_the_cap(snapshot)
    assert len(universe) == 10, "the universe the $150 cap actually reaches"
    break_evens = sorted(r.stop_fraction + _round_trip_cost(q) / (q.mid * 100.0)
                         for q in universe)
    assert break_evens[0] == pytest.approx(0.5136, abs=1e-3)
    assert break_evens[-1] == pytest.approx(0.5491, abs=1e-3)
    assert min(break_evens) > 0.50, "a symmetric target is not a fair coin"

    # And the claim has to be gone from where it was written down. An attribute
    # docstring is not reachable at runtime, so this reads the source: a number
    # nobody corrected is how the wrong one survives the fix that disproved it.
    source = inspect.getsource(exits)
    assert "fair coin" not in source, "the corrected claim is still contradicted"
    assert "51.4% to 54.9%" in source, "the measured break-even is not recorded"


# -------------------------------- the exit that could not be priced at all
def test_a_non_finite_bid_made_the_unpriceable_exit_impossible_to_place():
    """UNPRICEABLE fired and closed nothing.

    A non-finite bid is exactly what makes ``mid`` None, and ``mid`` being None
    is what fires UNPRICEABLE -- so the one decision written for a quote this
    bad handed that same quote to ``exit_limit``, which did ``math.floor(nan)``
    and raised ValueError. In the engine that lands in the per-position guard
    and is recorded as "exit check raised", so the position stays open, the
    ladder stays frozen on it, and the exit the rules just demanded is never
    submitted.

    Python's json module parses a bare ``NaN`` token by default, so one
    malformed vendor field is enough; chain.py already carries that incident.
    """
    from tests.test_risk_rules import quote

    q = quote(bid=float("nan"), ask=1.42)
    assert q.mid is None
    blind = should_exit(now=NOW, entry_price=1.20, mark=q.mid, opened_at=NOW,
                        expiry=q.expiry, theta=q.theta)
    assert blind.reason is ExitReason.UNPRICEABLE

    assert exit_limit(q, urgency="immediate") == pytest.approx(0.01), (
        "with no readable bid the exit is offered at the minimum tick, which is "
        "marketable against any real bid; the venue decides the fill price")


def test_an_infinite_bid_does_not_become_an_exit_limit():
    from tests.test_risk_rules import quote

    assert exit_limit(quote(bid=float("inf"), ask=1.42)) == pytest.approx(0.01)
    assert exit_limit(quote(bid=float("-inf"), ask=1.42)) == pytest.approx(0.01)


def test_an_unpriceable_position_is_actually_closed_by_the_engine():
    """End to end, because the exit rule and the exit price live in one module.

    The engine opens nothing here: it is handed a book holding one position
    whose contract has gone to a NaN bid, and it has to act on it in the same
    cycle. Before the fix the cycle recorded "exit check raised: ValueError" and
    the position rode on.
    """
    from tbot.broker.base import Fill
    from tbot.broker.simulator import SimulatedBroker
    from tbot.config import load_config
    from tbot.data.chain import ChainSnapshot
    from tbot.engine import Engine
    from tbot.ops.health import CapabilityLadder, SourceRegistry
    from tbot.risk.portfolio import Portfolio
    from tests.test_risk_rules import quote

    at = dt.datetime(2026, 9, 4, 11, 0, tzinfo=ET)
    bad = quote(bid=float("nan"), ask=1.42)
    snap = ChainSnapshot(source="cboe", snapshot_ts=at, ingest_ts=at,
                         spot=353.0, quotes=[bad])

    registry = SourceRegistry()
    registry.register("chain", critical=True, expected_gap_s=120)
    for name in registry.sources:
        registry.get(name).record_success(at.astimezone(dt.UTC),
                                          content_ts=at.astimezone(dt.UTC))
    ladder = CapabilityLadder(registry)
    ladder.evaluate(at, market_open=True)
    ladder.evaluate(at, market_open=True)

    pf = Portfolio(starting_cash=2000.0)
    pf.apply_fill(
        Fill(occ_symbol=bad.occ_symbol, quantity=1, price=1.40, fees=0.05,
             filled_at=at - dt.timedelta(minutes=30), spread_at_fill=0.04),
        fill_key="opened-before-the-quote-went-bad")
    assert pf.open_positions

    eng = Engine(
        ladder=ladder, portfolio=pf, broker=SimulatedBroker(clock=at),
        config=load_config(env={}), fetch_news=lambda now: [],
        fetch_chain=lambda now: snap,
        propose=lambda snapshot_, clusters, result: [],
        marks=dict, dry_run=False)
    result = eng.tick(at)

    assert result.exits, "the position was never even evaluated"
    assert "unpriceable" in result.exits[0], result.exits
    assert "raised" not in result.exits[0], result.exits


# --------------------------------- the geometry has to be reachable at all
def test_the_target_is_reachable_inside_the_hold_window(snapshot):
    """A target nothing can reach is a stop with extra steps.

    Measured here: one sigma of an hourly TSLA move is $3.49 at a spot of $353,
    which is 0.99% and so $3.69 at the capture's spot of $372.81. On the ten
    contracts that pass every risk filter under the $150 cap, a +50% move in the
    premium needs a 0.77 to 1.28 sigma move over the two-hour window on a linear
    delta, median 0.86. It has to be checked rather than assumed: the same
    arithmetic is what proved the old 0.35 theta budget could never be spent.
    """
    r = ExitRules()
    sigma_1h = 3.49 / 353.0 * snapshot.spot
    sigma_hold = sigma_1h * (r.max_hold_hours ** 0.5)
    sigmas = sorted(r.target_fraction * q.mid / abs(q.delta) / sigma_hold
                    for q in _tradable_under_the_cap(snapshot))
    assert sigmas[0] == pytest.approx(0.77, abs=0.02)
    assert sigmas[-1] == pytest.approx(1.28, abs=0.02)
    assert max(sigmas) < 2.0, (
        "no contract needs a two-sigma move to reach the target inside the hold")


def test_a_fifty_percent_target_only_just_clears_the_cost_cap(snapshot):
    """The cost gate and the spread cap coincide exactly at this target.

    R6 rejects a trade whose target is under ten times round-trip friction, and
    friction is one full spread, so ``0.5 * P >= 10 * s * 100`` is the same
    inequality as ``s / mid <= 0.05`` -- which is ``max_spread_fraction``. Every
    contract inside the spread cap therefore clears the cost gate, with no
    headroom at the boundary: dropping ``target_fraction`` below 0.50 would put
    the widest permitted contract outside R6, and that is a rejection nobody
    would connect back to this field.
    """
    from tbot.config import load_config
    from tests.legacy_cost_gate import LEGACY_COST_GATE

    cfg = load_config(env={})
    r = ExitRules()
    # Updated 2026-10-05 (QUICK-PROFIT): the coincidence below is exact only at the multiple of
    # ten the docstring describes. At the shipped multiple of four the +50% rung clears the
    # cost cap with room to spare (0.50 against 4 x 0.05 = 0.20), so the equality is asserted at
    # the gate it is a fact about and the inequality at the one that ships.
    old_gate = load_config(env={}) | LEGACY_COST_GATE
    assert r.target_fraction == pytest.approx(
        old_gate["target_friction_multiple"] * old_gate["max_spread_fraction"])
    assert r.target_fraction >= (
        cfg["target_friction_multiple"] * cfg["max_spread_fraction"])

    inside_cap = [q for q in snapshot.quotes
                  if q.mid is not None and q.spread_fraction is not None
                  and q.spread_fraction <= cfg["max_spread_fraction"]
                  and q.mid * 100 <= 150]
    assert inside_cap, "nothing to check"
    for q in inside_cap:
        target = r.target_fraction * q.mid * 100.0
        assert target >= cfg["target_friction_multiple"] * q.round_trip_friction()


# ------------------------------------- a stop is a sell, so it is priced to sell
def test_a_stop_measured_on_the_mid_was_realised_half_a_spread_lower():
    """The stop cut at -50% of a price nobody was offering.

    ``stop_fraction`` says "cut at -50% of premium". The money that comes back
    is the *bid*, so measuring the breach on the mid and then selling at the bid
    realises -50% minus half a spread, every time, in the same direction. On the
    live 2026-09-10 Cboe book the half spread is a median 0.88% of the entry
    price over the 139 contracts that pass every risk filter under the $800 cap,
    so the rule was cutting at a realised -50.9%, and at -51.4% on the p90
    contract.

    The quote below is the fixture's own: bid 1.38, ask 1.42, mid 1.40. A
    position entered at 1.20 whose mid has fallen to 0.61 is -49% on the mid and
    -51% on the bid, and the bid is the one that describes what selling it now
    pays.
    """
    from tests.test_risk_rules import quote

    q = quote(bid=0.59, ask=0.63)
    assert q.mid == pytest.approx(0.61)

    on_the_mid = decide(mark=0.61)
    assert on_the_mid.reason is ExitReason.HOLD, (
        "0.61 against 1.20 is -49% on the mid, inside a -50% stop")

    sellable = exits.sellable_mark(0.61, q)
    assert sellable == pytest.approx(0.59), "the bid, to the cent"
    on_the_bid = decide(mark=0.61, sellable=sellable)
    assert on_the_bid.reason is ExitReason.STOP
    assert "on the bid" in on_the_bid.detail
    assert "the mark shows" in on_the_bid.detail, (
        "provenance travels: an operator has to be able to tell a stop the mid "
        "would also have fired from one the spread brought forward")


def test_the_stop_basis_keeps_a_corrected_mark_corrected():
    """``mark - (mid - bid)``, never ``quote.bid``.

    The book is 900s old and ``compute.freshmark`` corrects a held contract's
    mark towards the live underlying -- measured to cut wrong stop decisions
    from 4.36% to 0.33%. Reading ``quote.bid`` straight out of the quote would
    throw that correction away on the one decision it exists for, and would
    reintroduce the one-sided error ``Mark.recorded`` was added to prevent: a
    trigger on the corrected view and a price on the recorded one.

    So the spread is the book's own and the *level* is the caller's. When the
    mark is the recorded mid the two are the same number, which is the property
    that makes this safe to apply everywhere.
    """
    from tests.test_risk_rules import quote

    q = quote(bid=1.38, ask=1.42)          # mid 1.40, half spread 0.02
    assert exits.sellable_mark(q.mid, q) == pytest.approx(q.bid), (
        "on a recorded mark this must be exactly the bid, or it is inventing "
        "a price where the old path had one")

    corrected = 1.10                        # the same book, shifted down $0.30
    assert exits.sellable_mark(corrected, q) == pytest.approx(1.08)
    assert exits.sellable_mark(corrected, q) != pytest.approx(q.bid)


def test_an_unreadable_spread_is_never_why_a_stop_did_not_fire():
    """Unknown is not zero, and it is not a reprieve either.

    A one-sided, crossed or non-finite quote has no ``mid``, so there is no
    spread to apply. The stop then falls back to the mark -- exactly the
    behaviour that stood before -- because a contract that has dropped out of
    the snapshot, or whose vendor field arrived as ``NaN``, is the one most in
    need of an exit.
    """
    from tests.test_risk_rules import quote

    for bad in (quote(bid=float("nan"), ask=1.42),
                quote(bid=0.0, ask=1.42),
                quote(bid=1.50, ask=1.42)):
        assert bad.mid is None
        assert exits.sellable_mark(1.40, bad) is None

    assert exits.sellable_mark(1.40, None) is None
    assert exits.sellable_mark(None, quote()) is None

    fell_through = decide(mark=0.60, sellable=None)
    assert fell_through.reason is ExitReason.STOP
    assert "on the mark" in fell_through.detail

    for junk in (float("nan"), float("-inf"), 0.0, -1.0):
        assert decide(mark=0.60, sellable=junk).reason is ExitReason.STOP, (
            f"a sellable of {junk!r} must fall back to the mark, not disable "
            f"the stop")


def test_the_sellable_price_is_floored_at_the_tick_rather_than_going_negative():
    """A mark under half a spread is a position at the bottom, not a negative one."""
    from tests.test_risk_rules import quote

    q = quote(bid=0.20, ask=1.00)          # mid 0.60, half spread 0.40
    assert exits.sellable_mark(0.05, q) == pytest.approx(exits.MIN_TICK)
    d = decide(mark=0.05, sellable=exits.sellable_mark(0.05, q))
    assert d.reason is ExitReason.STOP


def test_a_nan_mark_used_to_read_as_hold():
    """The one input meaning "this price is broken" produced "this is fine".

    ``nan >= 0.50``, ``nan <= -0.50`` and ``nan < 0`` are all False, so a NaN
    mark fell past TARGET, past STOP, past the decay charge and landed on HOLD,
    describing the position as "nan%, held 0.4 trading hours". Nothing raised
    and nothing looked wrong, on every cycle, for as long as the field stayed
    bad -- the same shape as the incident chain.py already carries for ``mid``,
    and Python's json module parses a bare ``NaN`` token by default.

    Zero and negative go the same way. A mark at or below zero is not a cheap
    option, it is a broken field, and dividing it into a percentage produces a
    -100% that would fire STOP for a reason that has nothing to do with price.
    """
    for broken in (float("nan"), float("inf"), float("-inf"), 0.0, -0.25):
        d = decide(mark=broken)
        assert d.reason is ExitReason.UNPRICEABLE, (
            f"a mark of {broken!r} produced {d.reason}: {d.detail}")
        assert d.urgency == "immediate"

    for broken in (float("nan"), 0.0, -1.0):
        assert decide(entry_price=broken).reason is ExitReason.UNPRICEABLE


def test_every_exit_reason_still_fires_with_a_sellable_price_supplied():
    """The bid basis must not make any guard unreachable.

    ``test_every_exit_reason_can_actually_fire`` proves the ladder over the mark
    alone. This proves it again with the new argument populated on every call,
    because a guard that only fires when an optional argument is absent is a
    guard that has stopped working in the live path.
    """
    from tests.test_risk_rules import quote

    q = quote(bid=1.18, ask=1.22)          # mid 1.20, half spread 0.02
    late = dt.datetime(2026, 9, 4, 15, 45, tzinfo=ET)
    open_bell = dt.datetime(2026, 9, 4, 9, 30, tzinfo=ET)

    def sell(mark):
        return exits.sellable_mark(mark, q)

    cases = {
        ExitReason.UNPRICEABLE: decide(mark=None, sellable=sell(1.20)),
        ExitReason.EXPIRY: decide(expiry=dt.date(2026, 9, 3), sellable=sell(1.20)),
        ExitReason.SESSION_END: should_exit(
            now=late, entry_price=1.20, mark=1.20, sellable=sell(1.20),
            opened_at=late, expiry=EXPIRY, theta=None),
        ExitReason.TARGET: decide(mark=1.80, sellable=sell(1.80)),
        ExitReason.STOP: decide(mark=0.60, sellable=sell(0.60)),
        ExitReason.THETA: should_exit(
            now=dt.datetime(2026, 9, 4, 11, 0, tzinfo=ET), entry_price=1.20,
            mark=1.20, sellable=sell(1.20), opened_at=open_bell, expiry=EXPIRY,
            theta=-1.128),
        ExitReason.TIME: should_exit(
            now=dt.datetime(2026, 9, 4, 13, 0, tzinfo=ET), entry_price=1.20,
            mark=1.20, sellable=sell(1.20), opened_at=open_bell, expiry=EXPIRY,
            theta=-0.01),
        # 1.20 against a 1.20 entry is 0% on the mark and -1.7% on the bid:
        # comfortably inside the stop, so the position is still held.
        ExitReason.HOLD: decide(sellable=sell(1.20)),
        # LOSER-CUT (STACK-1, 2026-10-13): with the sellable and printed bids supplied, as the
        # engine always does, and a peak that never got to paid + $5.
        ExitReason.LOSER_CUT: decide(
            mark=1.15, sellable=1.14, quote_age_s=5.0, printed_bid=1.14, peak_bid=1.20,
            opened_at=NOW - dt.timedelta(minutes=30),
            rules=ExitRules(loser_cut_enabled=True)),
        # QUICK-PROFIT (2026-10-05): with a sellable price supplied, as the engine always does.
        ExitReason.QUICK_PROFIT: decide(
            mark=1.33, sellable=1.32, quote_age_s=5.0, printed_bid=1.32,
            rules=ExitRules(quick_profit_enabled=True)),
        # GIVEBACK (PROFIT-TURN): with the sellable and printed bids supplied, as the engine does.
        ExitReason.GIVEBACK: decide(
            mark=1.24, sellable=1.23, quote_age_s=5.0, printed_bid=1.23,
            giveback=exits.GivebackReading(
                fired=True, bid=1.23, previous_bid=1.25, peak_bid=1.25, armed=True,
                sell_at=1.23),
            rules=ExitRules(giveback_enabled=True)),
        # MACD_RSI (MACD-RSI): with the sellable and printed bids supplied, as the engine does.
        ExitReason.MACD_RSI: decide(
            mark=1.24, sellable=1.23, quote_age_s=5.0, printed_bid=1.23,
            macd_rsi_exit=exits.MacdRsiExitVerdict(
                fired=True, bar_closes_at=NOW - dt.timedelta(seconds=30),
                reason="call lot, 10:55 bar: the MACD histogram turned down"),
            opened_at=NOW - dt.timedelta(minutes=10),
            rules=ExitRules(macd_rsi_exit_enabled=True)),
        ExitReason.TRAIL: decide(
            entry_price=2.00, mark=2.90, sellable=sell(2.90), trail_stop=2.90,
            rules=ExitRules(trailing_enabled=True)),
        ExitReason.TREND: decide(
            # See the matching comment in test_every_exit_reason_can_actually_fire:
            # the fee-netted profit check needs more than a gross cent, and
            # +30% stays clear of the +50% TARGET threshold.
            entry_price=2.00, mark=2.60, sellable=sell(2.60),
            opened_at=NOW - dt.timedelta(minutes=5),
            occ_symbol="TSLA260925C00380000",
            trend_verdict=exits.TrendVerdict(
                fired=True, bar_ts=NOW - dt.timedelta(seconds=90),
                reason="TR-DON(10) adverse edge, still holding"),
            rules=ExitRules(trend_mode="act")),
    }
    assert set(cases) | NOT_PRODUCED_BY_SHOULD_EXIT == set(ExitReason), (
        "a reason with no worked example")
    for reason, decision in cases.items():
        assert decision.reason is reason, (
            f"{reason} did not fire with a sellable price supplied; "
            f"got {decision.reason}: {decision.detail}")


def test_the_bid_basis_only_ever_brings_a_stop_forward():
    """Direction, stated and tested.

    The bid is at or below the mid, so this can only ever fire a stop the mark
    would not have fired -- never withdraw one. Measured over 139,000 replayed
    positions on the live book and the bot's own recorded spot paths: 231 of
    139,000 decisions changed (0.166%), every one of them a new stop, and none
    of them a stop the mid fired and the bid did not.
    """
    from tests.test_risk_rules import quote

    q = quote(bid=0.55, ask=0.65)
    for mark in (0.60, 0.61, 0.70, 1.19, 1.20, 1.80):
        on_mark = decide(mark=mark)
        on_bid = decide(mark=mark, sellable=exits.sellable_mark(mark, q))
        if on_mark.reason is ExitReason.STOP:
            assert on_bid.reason is ExitReason.STOP, (
                f"the mark stopped at {mark} and the bid did not")


# ------------------------------------------------ the incident, replayed
def test_the_2026_09_09_stop_was_late_rather_than_spurious():
    """Do not count "the stop was avoided" as a win without checking the truth.

    The ledger records one contract of TSLA260911C00382500 bought at $2.83 at
    09:46:33 ET on 2026-09-09 and sold at $1.40 at 11:37:11 ET for reason
    "stop". The mark that fired it was -50%; the true P&L at that instant was
    -33%. That reads like a false stop, and it is not one: the true path had
    already been through -50% at 11:23, at $1.360. The book is 900s delayed, so
    the mark read at 11:37 *is* the truth of 11:22 -- $1.415, which is -50% of
    $2.83 to the cent.

    The stop was therefore **late, not wrong**: due at 11:23 and taken at 11:37.
    Every defence in the exit-hardening brief makes a late stop later, so each
    one has to be judged against that rather than against the -33% headline. A
    persistence rule of N=2 would have filled about $5.50 a contract lower and
    prevented nothing, N=4 about $16.50 lower; a freshness gate would not have
    fired the stop at all and would have handed the position to the two-hour
    clock nine minutes later.

    This test pins the two halves that are ours to pin: the incident's own
    numbers still fire a stop, and the bid basis moves that stop *earlier*,
    towards the moment it was actually due.
    """
    entry = 2.83
    assert 0.50 * entry == pytest.approx(1.415)

    # 11:37, the cycle the stop actually fired on: recorded mid 1.415, bid 1.40,
    # which is the $1.40 the ledger records as the fill.
    fired = should_exit(now=NOW, entry_price=entry, mark=1.415, sellable=1.40,
                        opened_at=NOW, expiry=EXPIRY, theta=None)
    assert fired.reason is ExitReason.STOP

    # One cycle earlier the recorded mid was still 1.43 -- inside the stop on
    # the mark, through it on the bid. The bid basis is worth exactly the half
    # spread, $0.015 here, 0.53% of the premium.
    assert should_exit(now=NOW, entry_price=entry, mark=1.43, sellable=None,
                       opened_at=NOW, expiry=EXPIRY,
                       theta=None).reason is ExitReason.HOLD
    earlier = should_exit(now=NOW, entry_price=entry, mark=1.43, sellable=1.415,
                          opened_at=NOW, expiry=EXPIRY, theta=None)
    assert earlier.reason is ExitReason.STOP, (
        "the bid basis has to bring this stop forward, because the truth it was "
        "chasing had breached fourteen minutes before the book showed it")


def test_a_stale_mark_can_never_suppress_an_exit():
    """The asymmetry, enforced structurally rather than by intention.

    "Failing to stop is unbounded loss; stopping early is a bounded, known
    loss" argues for holding through a mark that fails a freshness check. On
    this book it argues the other way, because **the stop is the bound**. Every
    mark here is stale -- 900s, measured four ways -- and on 2026-09-10 the
    correction is refused for the whole session, so a freshness gate would have
    switched the stop off rather than tightened it. Priced over 139,000
    replayed positions: holding instead of stopping costs $54,470, which is
    $10.55 for each of the 5,161 positions that would have stopped, and moves
    the worst single outcome from -$481 to -$504 rather than bounding it.

    So the rules take no age, no staleness and no freshness argument at all.
    There is no input to ``should_exit`` through which the age of a price can
    cancel an exit, and this test is what keeps it that way -- the same shape as
    the read-only dashboard rule, which is also enforced here rather than
    intended.

    Freshness may still *add* an exit, and does: an unusable mark fires
    UNPRICEABLE, immediately.
    """
    params = set(inspect.signature(should_exit).parameters)
    forbidden = {"age", "age_s", "book_age_s", "effective_age_s", "fresh",
                 "freshness", "stale", "is_stale", "max_age_s"}
    assert not (params & forbidden), (
        f"{sorted(params & forbidden)} would let the age of a price cancel an "
        f"exit; the stop is the only bound on the loss and nothing may switch "
        f"it off")

    assert decide(mark=None).reason is ExitReason.UNPRICEABLE
    assert decide(mark=None).urgency == "immediate"
