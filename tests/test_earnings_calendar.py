"""The calendar R17 gates money with.

R17 is the best-evidenced rule in this repository -- 32,758 announcements,
t = 19.55 -- and its entire input is a handful of literal datetimes in
``tbot.data.events``. Nothing fetches that list, nothing confirms it against a
primary source, and until these tests existed nothing noticed when it ran out:
both halves of the rule returned ``Verdict.ok`` for every intent, forever, and a
rule that has stopped working is indistinguishable from a rule with nothing to
object to.

Every test below fails when the list rots, which is the only thing that can
stand in for the exchange calendar this event has never had.
"""
import datetime as dt

import pytest

from tbot.config import load_config
from tbot.data import events as events_module
from tbot.data.chain import OptionQuote
from tbot.data.events import TSLA_SCHEDULE, ScheduledEvent, earnings_coverage
from tbot.market_calendar import ET
from tbot.risk.order import AccountState, Leg, OrderIntent, Side
from tbot.risk.rules import RuleContext, r17_no_premium_across_earnings

TRADING_TS = dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET)   # a Thursday, mid-session


def quote(**kw) -> OptionQuote:
    base = dict(
        occ_symbol="TSLA260918C00380000", root="TSLA", expiry=dt.date(2026, 9, 18),
        right="C", strike=405.0, bid=1.38, ask=1.42, bid_size=50, ask_size=50,
        last=1.40, volume=1000, open_interest=3000, iv=0.45, delta=0.12,
        gamma=0.01, theta=-0.6, vega=0.3,
    )
    base.update(kw)
    return OptionQuote(**base)


def ctx(**kw) -> RuleContext:
    account = AccountState(equity=5000.0, cash=5000.0, buying_power=5000.0,
                           account_type="margin", friction_spent_today=0.0,
                           maintenance_excess=5000.0, open_positions=0)
    base = dict(account=account, config=load_config(env={}), now=TRADING_TS,
                asof=TRADING_TS.date())
    base.update(kw)
    return RuleContext(**base)


def single_leg(**kw) -> OrderIntent:
    q = kw.pop("quote", quote())
    base = dict(
        legs=[Leg(quote=q, side=Side.BUY)],
        quantity=1,
        limit_price=1.42,
        submitted_at=TRADING_TS,
        profit_target=1000.0,
        quote_age_s=60.0,
        underlying_age_s=5.0,
    )
    base.update(kw)
    return OrderIntent(**base)


# ------------------------------------------------- the calendar running out
def test_r17_refuses_everything_once_the_earnings_calendar_has_run_out():
    """The failure that was live: a hard-coded list with no expiry guard.

    ``TSLA_SCHEDULE`` ends at Tesla's Q4 2026 announcement. One second later
    ``is_in_event_window`` returns ``None`` for every date and the spanning loop
    finds no earnings event ahead of it, so R17 passed every intent from that
    moment on -- silently, because a cycle never raises and a passing rule looks
    exactly like a rule with nothing to object to. Tesla's Q1 2027 announcement
    would have been entirely uncovered: -11% at t = 19.55 plus a 9% half-spread
    on a $250 position is about $50 against a $500 float, for the one trade the
    rule exists to refuse.

    Refusing is the conservative direction and it is the one that gets noticed.
    """
    after = dt.datetime(2027, 4, 21, 11, 0, tzinfo=ET)
    intent = single_leg(quote=quote(expiry=dt.date(2027, 5, 21)))
    v = r17_no_premium_across_earnings(intent, ctx(now=after, asof=after.date()))
    assert not v.passed, "an exhausted calendar must refuse, not wave everything through"
    assert "calendar" in v.detail


def test_r17_goes_blind_the_moment_it_sails_past_an_unconfirmed_earnings_date():
    """A guessed date that has passed is no better than no date at all.

    None of the four entries was ever read off a Tesla announcement. Checked
    2026-09-15: Tesla had published no Q3 2026 date -- no 8-K after 2026-09-09
    and no ``ir.tesla.com/webcast-2026-10-*`` page -- while the aggregators
    carried 2026-10-28 and this list carried 2026-10-21.

    If the real announcement is the later one, then on 2026-10-26 the old code
    was at its most dangerous: the pencilled-in date had passed, so the spanning
    check moved on to the *January* event and happily allowed a November
    contract to be held straight through the announcement two days later. Past
    an unconfirmed date the calendar cannot say whether the event is still
    ahead, and saying nothing is the one answer R17 may not give.
    """
    when = dt.datetime(2026, 10, 26, 11, 0, tzinfo=ET)
    intent = single_leg(quote=quote(expiry=dt.date(2026, 11, 20)))
    v = r17_no_premium_across_earnings(intent, ctx(now=when, asof=when.date()))
    assert not v.passed
    assert "calendar" in v.detail


def test_r17_reads_the_live_calendar_rather_than_a_copy_taken_at_import():
    """``rules.py`` used to bind ``TSLA_SCHEDULE`` by name at import.

    That makes the schedule unreplaceable at runtime and untestable without
    reaching into the rules module, and it is how the refreshed list an operator
    edits would fail to reach the gate that reads it. The rule asks
    ``tbot.data.events`` each time it runs.
    """
    stale = [ScheduledEvent(
        "Q1 2027 earnings", dt.datetime(2027, 4, 21, 16, 5, tzinfo=ET), "earnings",
        source="test fixture", confirmed=True)]
    when = dt.datetime(2027, 6, 1, 11, 0, tzinfo=ET)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(events_module, "TSLA_SCHEDULE", stale)
        v = r17_no_premium_across_earnings(
            single_leg(quote=quote(expiry=dt.date(2027, 6, 19))),
            ctx(now=when, asof=when.date()))
    assert not v.passed, "the rule must see a schedule replaced after import"


def test_r17_still_lets_a_clean_contract_through_while_the_calendar_covers_now():
    """The guard refuses only when the calendar cannot answer.

    Loosening what gates entry is one thing; a calendar guard that refused all
    the time would be an outage wearing a rule's clothes.
    """
    v = r17_no_premium_across_earnings(single_leg(), ctx())
    assert v.passed, v.detail


# ------------------------------------------------------- provenance and time
def test_every_scheduled_event_says_where_its_date_came_from():
    """Four literal datetimes that gate money and cited nothing.

    CLAUDE.md's holiday rule applied to the one calendar that has no calendar:
    the source travels with the date, so a reader can tell a confirmed
    announcement from a pattern someone extrapolated.
    """
    assert TSLA_SCHEDULE, "an empty calendar is its own defect"
    for event in TSLA_SCHEDULE:
        assert event.source.strip(), f"{event.name} cites no source for its date"


def test_the_earnings_calendar_is_stamped_on_the_market_clock_not_utc():
    """``dt.UTC`` on a date whose whole meaning is 'after the close'.

    ``2026-10-21 20:05 UTC`` is 16:05 EDT, which is what the note says. The
    identical stamp in January -- ``2027-01-27 20:05 UTC`` -- is 15:05 EST, 55
    minutes *before* the close, because the offset moves and a fixed one is
    wrong for four months of the year. The market's clock is Eastern.
    """
    for event in TSLA_SCHEDULE:
        local = event.when.astimezone(ET)
        if event.kind == "earnings":
            assert (local.hour, local.minute) >= (16, 0), (
                f"{event.name} is stamped {local:%H:%M %Z}, which is inside the "
                f"session, not after the close")
        if event.kind == "deliveries":
            assert (local.hour, local.minute) < (9, 30), (
                f"{event.name} is stamped {local:%H:%M %Z}, which is after the open")


def test_a_scheduled_event_refuses_a_naive_datetime():
    """A naive datetime is an error, not a default-to-UTC."""
    with pytest.raises(ValueError):
        ScheduledEvent("naive", dt.datetime(2027, 4, 21, 16, 5), "earnings",
                       source="test fixture")


# --------------------------------------------------------- the helper itself
def test_earnings_coverage_says_why_it_cannot_answer():
    """A sentinel that instructs downstream not to estimate, and says why.

    The reason is the operator's whole instruction set: it names the event, the
    date that was pencilled in and where that date came from.
    """
    passed_guess = [ScheduledEvent(
        "Q3 2026 earnings", dt.datetime(2026, 10, 21, 16, 5, tzinfo=ET), "earnings",
        source="extrapolated from Tesla's quarterly cadence", confirmed=False)]
    when = dt.datetime(2026, 10, 26, 11, 0, tzinfo=ET)
    coverage = earnings_coverage(when, schedule=passed_guess)
    assert coverage.event is None
    assert "Q3 2026 earnings" in coverage.gap
    assert "2026-10-21" in coverage.gap

    confirmed = [ScheduledEvent(
        "Q3 2026 earnings", dt.datetime(2026, 10, 28, 16, 5, tzinfo=ET), "earnings",
        source="Tesla IR press release", confirmed=True)]
    ahead = earnings_coverage(when, schedule=confirmed)
    assert ahead.event is not None and ahead.gap == ""


def test_earnings_coverage_steps_over_an_announcement_that_has_been_confirmed():
    """A date read off the company's own announcement can be trusted to have
    happened, so the calendar moves on to the next one rather than going blind.
    """
    schedule = [
        ScheduledEvent("Q3 2026 earnings", dt.datetime(2026, 10, 28, 16, 5, tzinfo=ET),
                       "earnings", source="Tesla IR press release", confirmed=True),
        ScheduledEvent("Q4 2026 earnings", dt.datetime(2027, 1, 27, 16, 5, tzinfo=ET),
                       "earnings", source="extrapolated", confirmed=False),
    ]
    coverage = earnings_coverage(dt.datetime(2026, 11, 3, 11, 0, tzinfo=ET),
                                 schedule=schedule)
    assert coverage.event is not None
    assert coverage.event.name == "Q4 2026 earnings"
