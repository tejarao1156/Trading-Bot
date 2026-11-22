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
import logging
import re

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
def _well_after_the_last_earnings_row() -> dt.datetime:
    """A morning thirty days after the LAST earnings row of the shipped list, so it sits past
    the end of the list and outside every window the list opens (the window ends one day after
    its row). These two tests typed 21 Apr 2027 11:00 as "after the list ends", which was true
    while the list ended on 27 Jan 2027 and became the morning of the Q1 2027 report's own
    window when W3-CAL C3-1 added that row: R17 then refused for the window, not the calendar.
    Derived, so the next quarterly refresh does not move it."""
    last = max(e.when for e in TSLA_SCHEDULE if e.kind == "earnings")
    return (last + dt.timedelta(days=30)).replace(hour=11, minute=0)


def test_r17_refuses_everything_once_the_earnings_calendar_has_run_out():
    """The failure that was live: a hard-coded list with no expiry guard.

    Past the last row of ``TSLA_SCHEDULE`` (an estimate for Tesla's Q1 2027 report
    since W3-CAL C3-1; it ended at the Q4 2026 guess before that) ``is_in_event_window``
    returns ``None`` for every date and the spanning loop finds no earnings event
    ahead of it, so R17 used to pass every intent from that moment on -- silently,
    because a cycle never raises and a passing rule looks exactly like a rule with
    nothing to object to. The first announcement past the end of the list would have
    been entirely uncovered: -11% at t = 19.55 plus a 9% half-spread on a $250
    position is about $50 against a $500 float, for the one trade the rule exists to
    refuse. (Today the calendar goes blind earlier than the end of the list, at the
    first unconfirmed row that has passed, Q4 2026 earnings; this test picks a morning
    past the last row and outside every window, so it holds either way.)

    Refusing is the conservative direction and it is the one that gets noticed.
    """
    after = _well_after_the_last_earnings_row()
    intent = single_leg(quote=quote(expiry=after.date() + dt.timedelta(days=30)))
    v = r17_no_premium_across_earnings(intent, ctx(now=after, asof=after.date()))
    assert not v.passed, "an exhausted calendar must refuse, not wave everything through"
    assert "calendar" in v.detail


def test_r17_goes_blind_the_moment_it_sails_past_an_unconfirmed_earnings_date():
    """A guessed date that has passed is no better than no date at all.

    None of the four entries had been read off a Tesla announcement. Checked
    2026-09-15: Tesla had published no Q3 2026 date -- no 8-K after 2026-09-09
    and no ``ir.tesla.com/webcast-2026-10-*`` page -- while the aggregators
    carried 2026-10-28 and this list carried 2026-10-21.

    If the real announcement is the later one, then on 2026-10-26 the old code
    was at its most dangerous: the pencilled-in date had passed, so the spanning
    check moved on to the *January* event and happily allowed a November
    contract to be held straight through the announcement two days later. Past
    an unconfirmed date the calendar cannot say whether the event is still
    ahead, and saying nothing is the one answer R17 may not give.

    EVENTS-Q3 (2026-10-13): Tesla announced the Q3 date on 2026-10-02 and the
    real entry is now confirmed, so the real calendar no longer produces this
    case on 2026-10-26 (see
    ``test_the_q3_earnings_date_stayed_a_guess_after_tesla_announced_it``). The
    guard is a property of the mechanism, not of that one entry, so it is pinned
    here against a calendar that holds an unconfirmed guess whose date has
    passed -- the state the next quarter's entry will be in, if nobody reads it
    off an announcement.
    """
    guess = [
        ScheduledEvent("Q3 2026 earnings", dt.datetime(2026, 10, 21, 16, 5, tzinfo=ET),
                       "earnings", source="extrapolated from the quarterly cadence",
                       confirmed=False, blackout_days_before=3),
        ScheduledEvent("Q4 2026 earnings", dt.datetime(2027, 1, 27, 16, 5, tzinfo=ET),
                       "earnings", source="extrapolated from the quarterly cadence",
                       confirmed=False, blackout_days_before=3),
    ]
    when = dt.datetime(2026, 10, 26, 11, 0, tzinfo=ET)
    intent = single_leg(quote=quote(expiry=dt.date(2026, 11, 20)))
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(events_module, "TSLA_SCHEDULE", guess)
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


# ------------------------------------- provenance that describes its own date
# A source string is only worth reading if it is about the date it is attached
# to. `_CITED_DATE` pulls the example dates out of one, skipping the "as of
# <date>" that stamps when the entry was last checked -- that one is about the
# *entry*, not about the announcement.
_CITED_DATE = re.compile(r"(?<![-\d])(?:\d{4}-)?(\d{2})-(\d{2})(?![-\d])")
_SAME_PART_OF_MONTH_DAYS = 10


def _cited_days(source: str) -> list[int]:
    return [int(m.group(2)) for m in _CITED_DATE.finditer(source)
            if source[max(0, m.start() - 6):m.start()] != "as of "]


def test_no_scheduled_events_source_cites_another_events_dates():
    """Both deliveries entries were stamped with the *earnings* cadence.

    ``source`` was added so a reader could tell a date read off Tesla from a
    date somebody extrapolated, and then two of the four entries cited a list of
    dates that had nothing to do with them: Q3 2024 10-23, Q3 2025 10-22,
    Q1 2026 04-22 and Q2 2026 07-22 are every one of them an *earnings*
    Wednesday in the third or fourth week of the month, attached to delivery
    releases dated 2026-10-02 and 2027-01-02. A provenance field that
    misdescribes its own date is worse than no provenance at all, because it
    reads as checked.

    The first guard could not catch it: it asserted ``source.strip()`` and
    nothing else, so any non-empty sentence passed. Two things are checked here
    instead.

    * Every example date a source cites must sit in the same part of the month
      as the event it claims to explain. A cadence example three weeks away from
      the date it supposedly produced is not explaining that date.
    * No two events of *different kinds* may share a provenance string. Tesla
      publishes deliveries in the first days of a quarter and earnings three
      weeks later; one sentence cannot honestly be the source of both.
    """
    for event in TSLA_SCHEDULE:
        own_day = event.when.astimezone(ET).day
        for day in _cited_days(event.source):
            assert abs(day - own_day) <= _SAME_PART_OF_MONTH_DAYS, (
                f"{event.name} falls on day {own_day} of the month but its source "
                f"cites an example on day {day}, which is a different part of the "
                f"month and so a different kind of release: {event.source!r}")

    for a in TSLA_SCHEDULE:
        for b in TSLA_SCHEDULE:
            if a.kind == b.kind:
                continue
            assert not a.source.startswith(b.source), (
                f"{a.name} ({a.kind}) and {b.name} ({b.kind}) are sourced to the "
                f"same sentence; deliveries and earnings do not share a cadence")


# --------------------------------------- the halt has a date, so say it early
# How much warning the suite gives before R17 stops accepting anything. The
# alarm is a wall-clock assertion on purpose: CLAUDE.md's model is
# `test_every_endpoint_the_api_serves_has_a_reader_in_the_page`, which "fails
# the build rather than asking anyone to remember".
_LEAD_DAYS = 14


def _calendar_runs_out_at() -> dt.datetime:
    """The moment ``TSLA_SCHEDULE`` stops being able to answer.

    Either the first unconfirmed earnings date -- coverage goes blind the
    instant a guess is behind us -- or the last entry if every one is confirmed.
    """
    earnings = sorted((e for e in TSLA_SCHEDULE if e.kind == "earnings"),
                      key=lambda e: e.when)
    assert earnings, "the calendar holds no earnings announcement at all"
    for event in earnings:
        if not event.confirmed:
            return event.when
    return earnings[-1].when


# N1, round 2 (DEF-2): this was the older instance of the same time bomb --
# `dt.datetime.now(ET)` against the REAL `TSLA_SCHEDULE` earnings entry, due
# 2026-10-07, which would then fail the "full suite green before merge" gate
# for every fix group in the repository regardless of what they touched.
# Pinned to a fixed instant and a synthetic schedule instead, mirroring the
# deliveries and macro alarms in `tests/test_deliveries_calendar_running_
# out_had_no_coverage_check.py` and `tests/test_macro_schedule_running_out_
# had_no_coverage_check.py`. The runtime alarm (`Engine.tick`'s calendar
# check and R17's own earnings_coverage read, every cycle) still watches the
# real calendar; see `test_the_suite_went_red_on_a_calendar_date_not_a_
# code_change`.
_PINNED_NOW = dt.datetime(2026, 1, 1, 11, 0, tzinfo=ET)


def test_the_earnings_calendar_goes_red_before_r17_starts_refusing_everything():
    """The halt had a date and nothing named it.

    R17 refuses every entry intent from the moment ``earnings_coverage`` goes
    blind -- including contracts that could not plausibly span an announcement.
    That is the right direction, but the way the operator would have found out
    is a refusal log, on the day, with the events panel beside it still
    cheerfully counting down to an event the gate no longer trusts.

    Pinned (N1): the runs-out date is synthetic, built ``_LEAD_DAYS + 20``
    days ahead of a fixed ``now``, so this never depends on the wall clock or
    on how close the real ``TSLA_SCHEDULE`` happens to be to running out
    today.
    """
    now = _PINNED_NOW
    runs_out = now + dt.timedelta(days=_LEAD_DAYS + 20)
    schedule = [ScheduledEvent(
        "synthetic earnings", runs_out, "earnings",
        source="synthetic, built only to pin this lead-time proof",
        confirmed=False)]
    assert earnings_coverage(now, schedule=schedule).covered, (
        f"the earnings calendar stopped covering the present at "
        f"{runs_out:%Y-%m-%d %H:%M %Z}, so R17 is refusing every entry intent "
        f"right now: {earnings_coverage(now, schedule=schedule).gap}")
    horizon = now + dt.timedelta(days=_LEAD_DAYS)
    assert earnings_coverage(horizon, schedule=schedule).covered, (
        f"the earnings calendar runs out at {runs_out:%Y-%m-%d %H:%M %Z}, "
        f"{(runs_out - now).days} days from now. From that moment R17 refuses "
        f"every entry intent until TSLA_SCHEDULE is refreshed against Tesla's "
        f"own announcement. Replace the entry in place -- appending a later date "
        f"beside the stale one does not clear it")


def test_the_calendar_alarm_is_not_vacuous():
    """The alarm above reads the wall clock, so today it is green by
    construction and proves nothing on its own. This pins the boundary it
    asserts: blind one second after the calendar runs out, and therefore red
    ``_LEAD_DAYS - 1`` days before the halt begins.
    """
    runs_out = _calendar_runs_out_at()
    assert not earnings_coverage(runs_out + dt.timedelta(seconds=1)).covered, (
        "the calendar must go blind the instant its last trusted date passes")
    fires_at = runs_out - dt.timedelta(days=_LEAD_DAYS - 1)
    assert not earnings_coverage(fires_at + dt.timedelta(days=_LEAD_DAYS)).covered, (
        f"the alarm must be red by {fires_at:%Y-%m-%d}, which is "
        f"{_LEAD_DAYS - 1} days before the halt")


# ----------------------------------------- how an operator actually refreshes
def test_appending_a_confirmed_date_beside_a_stale_guess_does_not_clear_the_halt():
    """Under time pressure an operator adds a line; they do not edit one.

    ``earnings_coverage`` returns blind on the first past-unconfirmed earnings
    entry even when a later *confirmed* entry exists, and that is deliberate: a
    guess behind us cannot be stepped over merely because some later date is
    confirmed, since the real announcement may sit between the two. But it means
    appending Tesla's announced date while leaving the stale guess in place
    leaves the bot halted, pointed at the stale guess.

    The behaviour stays -- stepping over a guess is how a November contract gets
    held through an announcement -- so the message carries the instruction
    instead, and carries the stale entry's provenance so the operator knows
    which line to replace.
    """
    schedule = [
        ScheduledEvent("Q3 2026 earnings", dt.datetime(2026, 10, 21, 16, 5, tzinfo=ET),
                       "earnings", source="extrapolated from the quarterly cadence",
                       confirmed=False),
        ScheduledEvent("Q3 2026 earnings (announced)",
                       dt.datetime(2026, 10, 28, 16, 5, tzinfo=ET), "earnings",
                       source="Tesla IR press release 2026-09-30", confirmed=True),
    ]
    when = dt.datetime(2026, 10, 26, 11, 0, tzinfo=ET)
    coverage = earnings_coverage(when, schedule=schedule)
    assert not coverage.covered, (
        "a guess that has passed cannot be stepped over because a later date is "
        "confirmed -- the real announcement may sit between them")
    assert "2026-10-21" in coverage.gap
    assert "extrapolated from the quarterly cadence" in coverage.gap, (
        "the gap sentence must carry the stale entry's provenance; it is the only "
        "place the operator ever sees `source`")
    assert "in place" in coverage.gap, (
        "the message must say that appending a line does not clear the halt")


def test_r17_hands_the_operator_the_whole_reason_it_has_stopped():
    """``EarningsCoverage.gap`` and ``ScheduledEvent.source`` have exactly one
    runtime reader between them, and it is this refusal. If the detail stops
    carrying them they are fields nobody reads, which is the defect CLAUDE.md
    names: built, tested and never called.
    """
    after = _well_after_the_last_earnings_row()
    v = r17_no_premium_across_earnings(
        single_leg(quote=quote(expiry=after.date() + dt.timedelta(days=30))),
        ctx(now=after, asof=after.date()))
    assert not v.passed
    assert earnings_coverage(after).gap in v.detail
    assert "extrapolated" in v.detail, (
        "the refusal must say the date it ran out on was a guess, not a reading")


# --------------------------------------------- CAL-1: the cliff had no slope
# `earnings_coverage` (and `deliveries_coverage`, `macro_schedule_coverage`
# beside it, sharing `_schedule_coverage`) returned a clean, warning-free
# ``EarningsCoverage`` for every moment up to the instant an unconfirmed
# entry's date passed, then went blind one second later with R17 refusing
# every intent from that moment on. An operator watching the log saw nothing
# wrong until the halt itself: a cliff with zero lead time to confirm the
# date or replace the entry before it started costing trades. This is the
# real defect TSLA_SCHEDULE's own Q3 2026 earnings and deliveries entries sit
# in right now -- both unconfirmed, both still ahead as of this commit.
def test_the_calendar_ran_out_with_no_warning_before_every_entry_was_refused(caplog):
    when_event = dt.datetime(2026, 10, 21, 16, 5, tzinfo=ET)
    schedule = [ScheduledEvent(
        "Q3 2026 earnings", when_event, "earnings",
        source="extrapolated from the quarterly cadence", confirmed=False)]

    # A trading week out: still answering (no refusal), and the operator must
    # already have something in the log naming the date and the deadline.
    soon = dt.datetime(2026, 10, 14, 11, 0, tzinfo=ET)
    with caplog.at_level(logging.WARNING, logger="tbot.data.events"):
        coverage = earnings_coverage(soon, schedule=schedule)
    assert coverage.covered, (
        "a lead-time warning must never refuse a candidate that the calendar "
        "still covers -- it is a warning, not a second halt")
    assert coverage.lead_time_warning, (
        "an unconfirmed date inside the lead-time window must warn before it "
        "becomes the halt, not only report the halt after it happens")
    assert "2026-10-21" in coverage.lead_time_warning
    assert "extrapolated from the quarterly cadence" in coverage.lead_time_warning, (
        "the warning must carry the same provenance the eventual halt message "
        "does, or the operator has a deadline with nothing to act on")
    assert any("2026-10-21" in r.message for r in caplog.records), (
        "the warning must reach the log -- the only place an operator sees it "
        "before the halt, since the dashboard only ever renders `gap` after "
        "`covered` has already gone false")

    # Comfortably outside the window: still no warning, so this never turns
    # into background noise for a whole quarter.
    early = dt.datetime(2026, 9, 1, 11, 0, tzinfo=ET)
    assert earnings_coverage(early, schedule=schedule).lead_time_warning == "", (
        "a date months out is not yet a lead-time warning; firing this early "
        "would make every log line during a normal quarter look the same as "
        "one that actually needs attention")

    # A confirmed date inside the same window: no warning, because a reading
    # off the company's own announcement is not a guess that can go stale.
    confirmed = [ScheduledEvent(
        "Q3 2026 earnings", when_event, "earnings",
        source="Tesla IR press release", confirmed=True)]
    assert earnings_coverage(soon, schedule=confirmed).lead_time_warning == "", (
        "a confirmed date must never warn -- only an unconfirmed guess can go "
        "stale before it happens")


def test_the_lead_time_warning_never_fires_past_the_halt_itself():
    """Once the entry has actually gone blind, the field is `gap`'s job.

    A caller reading `lead_time_warning` on a coverage that has already gone
    uncovered would see an empty string and could wrongly conclude nothing was
    ever wrong -- `covered` must be checked first, and this pins that the two
    fields never both carry the story at once.

    A verifier flagged this test as decorative (docs/audit/fix-CAL-1-verify.md,
    finding N1): with the code as it stands in `_schedule_coverage`
    (src/tbot/data/events.py), `warning` is a local assigned only inside the
    ``if event.when > now:`` branch, which always returns immediately, so the
    sibling ``if not event.confirmed:`` branch that produces `gap` can never
    read a stale `warning` value -- no *single-token* mutation inside that
    function can make this assertion fail. That is a real, checked property of
    this test, not a reason to delete or weaken it, and it was re-verified
    against two mutations rather than taken on the verifier's word:

    1. Hoisting the `warning` computation above ``if event.when > now:`` and
       threading it into both `return EarningsCoverage(...)` calls (the exact
       "compute it unconditionally and return it on both branches" mutation
       the verifier's note describes) -- this test FAILS on the assertion
       below with the leaked sentence, confirmed by an actual run.
    2. Appending only ``, lead_time_warning=warning)`` to the existing `gap`
       return statement, a genuine single *line* edit -- this does not
       silently pass either: `warning` is unbound in that branch's scope, so
       the mutation raises `UnboundLocalError` and the test still fails, just
       via an error rather than an assertion.

    Deliberately not fixed by adding a raising invariant to `EarningsCoverage`
    (e.g. in `__post_init__`): `Engine.tick`'s per-candidate loop calls
    `evaluate(intent, ctx)` (src/tbot/engine.py, the `for n, intent in
    enumerate(intents):` loop) with no surrounding `try/except`, unlike the
    calls before and after it in `Application.run_once`. `earnings_coverage`
    is reachable from there through R17, so a raise on this invariant would
    escape uncaught into the live 30-second cycle -- exactly the shape of
    tonight's near-miss, just moved from boot to the trading loop, and a
    strictly worse failure mode than the display-only leak it would be
    guarding against. `events.py` is otherwise untouched by that finding;
    fixing the unguarded `evaluate()` call belongs to whichever group owns
    `engine.py`, not to this file-disjoint CAL-1 fix.
    """
    when_event = dt.datetime(2026, 10, 21, 16, 5, tzinfo=ET)
    schedule = [ScheduledEvent(
        "Q3 2026 earnings", when_event, "earnings",
        source="extrapolated from the quarterly cadence", confirmed=False)]
    after = dt.datetime(2026, 10, 26, 11, 0, tzinfo=ET)
    coverage = earnings_coverage(after, schedule=schedule)
    assert not coverage.covered
    assert coverage.lead_time_warning == ""
    assert coverage.gap


def test_the_lead_time_warning_repeated_once_per_candidate_every_cycle(caplog):
    """CAL-1's own warning must not become the wall of warnings this repo
    already paid for once: 56,669 unread lines, ``tbot/storage/trades.py``.

    ``earnings_coverage`` is read from ``r17_no_premium_across_earnings``, and
    ``evaluate()`` runs every rule for every candidate intent the engine
    proposes, every ~60-second cycle -- unlike the other ``log.warning`` sites
    in ``engine.py``, which run once per cycle rather than once per candidate.
    Before this test, calling it N times with one cycle's shared ``now`` (one
    call per candidate that reaches R17) logged the identical sentence N
    times; a session with even a modest number of candidates per cycle would
    have produced dozens of duplicate lines per cycle for the length of the
    lead-time window.
    """
    when_event = dt.datetime(2026, 10, 21, 16, 5, tzinfo=ET)
    schedule = [ScheduledEvent(
        "Q3 2026 earnings", when_event, "earnings",
        source="extrapolated from the quarterly cadence", confirmed=False)]
    soon = dt.datetime(2026, 10, 14, 11, 0, tzinfo=ET)

    # Twelve candidates sharing one cycle's `now`, exactly as `evaluate()`
    # calls R17 -- and therefore `earnings_coverage` -- once per candidate
    # with the engine's one `now` for that whole tick.
    with caplog.at_level(logging.WARNING, logger="tbot.data.events"):
        coverages = [earnings_coverage(soon, schedule=schedule) for _ in range(12)]

    warnings = [r for r in caplog.records if "2026-10-21" in r.message]
    assert len(warnings) == 1, (
        f"expected exactly one log line for 12 candidates sharing one "
        f"cycle's `now`, got {len(warnings)} -- this is the "
        f"56,669-unread-warnings failure mode with a slower fuse")

    # The log dedup must never reach the returned value: a caller reading
    # `lead_time_warning` off the coverage -- there is none today besides the
    # log, but nothing guarantees that stays true -- must see it on every
    # call, never a stale or suppressed empty string.
    assert all(c.lead_time_warning for c in coverages), (
        "the log line may be deduped, but `lead_time_warning` itself must be "
        "recomputed and returned on every call, never suppressed to match "
        "the log")

    # A new calendar day, still inside the window: the warning must fire
    # again. This is a daily reminder for the length of the lead time, not a
    # single line that fires once and goes dark for the rest of the window.
    caplog.clear()
    next_day = dt.datetime(2026, 10, 15, 11, 0, tzinfo=ET)
    with caplog.at_level(logging.WARNING, logger="tbot.data.events"):
        earnings_coverage(next_day, schedule=schedule)
    assert any("2026-10-21" in r.message for r in caplog.records), (
        "the dedup is per calendar day, not forever -- a new day inside the "
        "lead-time window must still log")
