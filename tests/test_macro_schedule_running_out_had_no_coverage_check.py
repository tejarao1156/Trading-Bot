"""BLIND-RUN-DEFERRED survivor 17 (data-feeds#9): MACRO_SCHEDULE is 2026 only,
and nothing notices when ``now`` sails past its last entry.

``earnings_coverage`` exists precisely because a hand-written calendar that
runs out silently is indistinguishable from a calendar with nothing left to
say: ``is_in_event_window`` returns ``None`` past the end of the list either
way. ``MACRO_SCHEDULE`` is that same shape of list -- eight FOMC statements
and twenty-four BLS releases, 2026 only, built one calendar year at a time --
and until this file existed nothing asked whether it still covered the
present the way ``earnings_coverage`` asks for ``TSLA_SCHEDULE``.

This does not change what R17 refuses: the macro window is deliberately
narrow, not a full halt (day-granularity blackout on FOMC/CPI/jobs costs 41%
of the trading year, see ``MACRO_NOTE`` and
``test_the_macro_calendar_does_not_eat_the_trading_year``), so running the
macro calendar dry must go on refusing nothing by itself. What closes here is
purely the blind spot: an operator finding out from a refusal log that never
fires, rather than from a build that goes red with weeks of runway.
"""
import datetime as dt

from tbot.data.events import (
    MACRO_FAMILIES,
    MACRO_SCHEDULE,
    ScheduledEvent,
    macro_family,
    macro_schedule_coverage,
)
from tbot.market_calendar import ET


# ----------------------------------------------------- the missing capability
def test_macro_schedule_coverage_says_where_to_look_to_fix_it():
    """The gap sentence must name the exhausted entry and how to extend it,
    the same discipline `earnings_coverage` already applies -- an operator
    told only that the calendar "stopped working" has four candidate lines
    to check; told which one ran out and how it is built, they have one."""
    schedule = [ScheduledEvent(
        "FOMC statement Dec 9", dt.datetime(2026, 12, 9, 14, 0, tzinfo=ET),
        "macro", source="federalreserve.gov, read 2026-09-15", confirmed=True)]
    after = dt.datetime(2026, 12, 9, 14, 1, tzinfo=ET)

    coverage = macro_schedule_coverage(after, schedule=schedule)

    assert not coverage.covered
    assert "FOMC statement Dec 9" in coverage.gap
    assert "federalreserve.gov" in coverage.gap
    assert "extend" in coverage.gap, (
        "the gap must tell the operator to extend the calendar, since a "
        "macro calendar recurs forever and 'no releases coming' is never "
        "the right reading of an empty list")


def test_macro_schedule_coverage_is_covered_while_a_2026_entry_is_still_ahead():
    """Requirement zero: the new check itself must read the real calendar
    correctly today, not just in a synthetic fixture."""
    now = dt.datetime(2026, 9, 24, 11, 0, tzinfo=ET)
    coverage = macro_schedule_coverage(now)
    assert coverage.covered, coverage.gap


def test_macro_schedule_running_out_does_not_change_what_r17_refuses():
    """Requirement zero, the other direction: this is pure detection.

    Running the macro calendar dry must not turn into a new trading refusal
    -- that would re-run the 41%-of-the-year mistake `MACRO_NOTE` already
    paid for. `is_in_event_window` (what R17 actually gates on for macro)
    is untouched by this fix and still returns `None` past the list, exactly
    as before.
    """
    from tbot.data.events import is_in_event_window
    last = max(e.when for e in MACRO_SCHEDULE)
    after = last + dt.timedelta(days=400)
    assert is_in_event_window(after) is None, (
        "the coverage check must be observational only -- it must not make "
        "is_in_event_window start refusing dates past the calendar's end")


# ------------------------------------------------------- the wall-clock alarm
# How much warning the suite gives before the macro calendar goes stale.
# Mirrors test_earnings_calendar.py's `_LEAD_DAYS` alarm for TSLA_SCHEDULE.
_LEAD_DAYS = 30


# N1, round 2: same time bomb as the deliveries alarm, on the macro half of
# the calendar. Pinned to a fixed instant and a synthetic schedule instead
# of the wall clock and the real MACRO_SCHEDULE -- see the long comment in
# `test_deliveries_calendar_running_out_had_no_coverage_check.py` for the
# full reasoning. The runtime alarm (`Engine.tick`, every cycle) still
# watches the real calendar; see
# `test_the_real_macro_calendar_running_out_reaches_a_live_cycle` and
# `test_the_suite_went_red_on_a_calendar_date_not_a_code_change`.
_PINNED_NOW = dt.datetime(2026, 1, 1, 11, 0, tzinfo=ET)


def test_the_macro_calendar_goes_red_before_it_runs_out():
    """The moment MACRO_SCHEDULE stops covering the present has a date, and
    nothing named it before this test existed.

    Pinned (N1): the runs-out date is synthetic, built `_LEAD_DAYS + 20`
    days ahead of a fixed `now`, so this never depends on the wall clock or
    on how close the real MACRO_SCHEDULE happens to be to running out today.
    """
    now = _PINNED_NOW
    last = now + dt.timedelta(days=_LEAD_DAYS + 20)
    schedule = [ScheduledEvent(
        "synthetic FOMC statement", last, "macro",
        source="synthetic, built only to pin this lead-time proof",
        confirmed=True)]
    assert macro_schedule_coverage(now, schedule=schedule).covered, (
        f"MACRO_SCHEDULE's last entry, {last:%Y-%m-%d %H:%M %Z}, is already "
        f"behind us: extend it with the next calendar year's FOMC and BLS "
        f"dates now")
    horizon = now + dt.timedelta(days=_LEAD_DAYS)
    assert macro_schedule_coverage(horizon, schedule=schedule).covered, (
        f"MACRO_SCHEDULE runs out at {last:%Y-%m-%d %H:%M %Z}, "
        f"{(last - now).days} days from now: extend it with the next "
        f"calendar year's FOMC and BLS dates before then")


def _first_family_end() -> ScheduledEvent:
    """The last row of whichever family's last row comes FIRST: the moment the calendar
    first has a family with nothing left ahead. (`max(e.when for e in MACRO_SCHEDULE)` is the
    LAST family's end: the CPI and jobs rows had been stale for months by then, so a test
    built on it held for any alarm, the union one included; review finding C5.)"""
    last_of: dict[str, ScheduledEvent] = {}
    for e in MACRO_SCHEDULE:
        family = macro_family(e)
        if family not in last_of or e.when > last_of[family].when:
            last_of[family] = e
    return min(last_of.values(), key=lambda e: e.when)


def test_the_macro_calendar_alarm_is_not_vacuous():
    """The alarm above reads the wall clock, so today it is green by
    construction and proves nothing on its own. This pins the boundary on the real
    calendar: covered one second before the first family's last release, blind from
    that release on, naming that family's last row, and still blind a day later."""
    first = _first_family_end()
    assert macro_schedule_coverage(first.when - dt.timedelta(seconds=1)).covered, (
        f"the calendar was already blind before {first.name}")
    after = macro_schedule_coverage(first.when + dt.timedelta(seconds=1))
    assert not after.covered, (
        "the calendar must go blind the instant the first family's last entry passes")
    assert first.name in after.gap, after.gap
    assert not macro_schedule_coverage(first.when + dt.timedelta(days=1)).covered


# --------------------------------------------- each family is judged on its own
# `macro_schedule_coverage` asked one question of all three families together: is
# there a `macro` entry ahead of now. The eight 2027 FOMC statements went in with
# nothing else, and that one question read "covered to November 2027" from 10 Dec
# 2026, so the alarm for the CPI and the jobs-report calendars -- both of which
# end in December 2026 -- stayed silent, for a calendar nobody had refreshed.
def _row(name: str, when: dt.datetime) -> ScheduledEvent:
    return ScheduledEvent(name, when, "macro", confirmed=True,
                          source="federalreserve.gov or bls.gov, read 2026-11-20")


def _fomc_to_2027_cpi_and_jobs_to_december() -> list[ScheduledEvent]:
    """The shape the real file has once the 2027 FOMC rows are in, built by hand."""
    return [
        _row("FOMC statement Dec 9", dt.datetime(2026, 12, 9, 14, 0, tzinfo=ET)),
        _row("FOMC statement Jan 27 2027", dt.datetime(2027, 1, 27, 14, 0, tzinfo=ET)),
        _row("FOMC statement Nov 17 2027", dt.datetime(2027, 11, 17, 14, 0, tzinfo=ET)),
        _row("jobs report Dec", dt.datetime(2026, 12, 4, 8, 30, tzinfo=ET)),
        _row("CPI Dec", dt.datetime(2026, 12, 10, 8, 30, tzinfo=ET)),
    ]


def test_fomc_rows_silenced_the_cpi_calendar_alarm():
    """The mistake, on a calendar built by hand in the shape the real file has once the
    2027 FOMC rows are in (the real calendar's own pin is in the last section).

    One second after the CPI of 10 Dec 2026 the CPI calendar has nothing ahead,
    whatever FOMC rows follow it. The alarm must say so, and must say it is the
    CPI calendar, with the date it ends.
    """
    after = dt.datetime(2026, 12, 10, 8, 30, 1, tzinfo=ET)

    coverage = macro_schedule_coverage(after, schedule=_fomc_to_2027_cpi_and_jobs_to_december())
    assert not coverage.covered, "later FOMC rows hid the end of the CPI calendar"
    assert "CPI Dec" in coverage.gap and "2026-12-10" in coverage.gap


def test_fomc_rows_silenced_the_jobs_calendar_alarm():
    """The same mistake for the jobs report, which ends on 4 Dec 2026, six days
    before the CPI: from that minute the jobs calendar has nothing ahead and the
    CPI calendar still has one release."""
    after_jobs = dt.datetime(2026, 12, 4, 8, 30, 1, tzinfo=ET)

    coverage = macro_schedule_coverage(
        after_jobs, schedule=_fomc_to_2027_cpi_and_jobs_to_december())
    assert not coverage.covered
    assert "jobs report Dec" in coverage.gap and "2026-12-04" in coverage.gap
    assert "CPI Dec" not in coverage.gap, "the CPI calendar still has 10 Dec ahead"


def test_the_jobs_alarm_fires_at_the_second_the_last_report_prints():
    """`event.when > now` is strict: at 08:30:00 on 4 Dec 2026 the last jobs report is no
    longer ahead, so the jobs calendar is stale from that second, not from 08:31 (the
    HANDOFF said 08:31 until the review measured it). One second earlier it is covered."""
    schedule = _fomc_to_2027_cpi_and_jobs_to_december()
    at = dt.datetime(2026, 12, 4, 8, 30, 0, tzinfo=ET)
    assert macro_schedule_coverage(at - dt.timedelta(seconds=1), schedule=schedule).covered
    assert not macro_schedule_coverage(at, schedule=schedule).covered


def test_both_ended_families_are_named_in_one_gap():
    """After 10 Dec 2026 both the CPI and the jobs calendar are over, and one
    line names both: the alarm must not report one and hide the other. A family
    that still has releases ahead is not named. (Hand-built; the real calendar's pin
    is in the last section.)"""
    after = dt.datetime(2026, 12, 10, 8, 30, 1, tzinfo=ET)
    gap = macro_schedule_coverage(
        after, schedule=_fomc_to_2027_cpi_and_jobs_to_december()).gap
    assert "CPI Dec" in gap and "jobs report Dec" in gap
    assert gap.count("CALENDAR_STALE") == 1, "one prefix: the refusal log matches on it"
    assert "[FOMC]" not in gap, "the FOMC calendar runs to 17 Nov 2027 here"


# ------------------------------------------------------- the sentence must fit a refusal row
# `Engine.tick` writes `f"macro calendar: {gap}"` into the cycle's errors, and the refusal row
# is that line cut to `app._REFUSAL_DETAIL_CHARS`: 400 characters on the head these commits
# were built on, 1,000 on the join head. The first per-family sentence was 919 characters for
# two families (the full source and the how-to-clear hint repeated for each), so from 10 Dec
# 2026 the durable row named CPI and cut the jobs report off (review finding C8). The old
# one-family sentence was 392. Kept short on purpose, whatever the clip is.
_REFUSAL_CLIP_BEFORE_THE_JOIN = 400


def _shipped_rows(*names: str) -> list[ScheduledEvent]:
    """Rows of the real calendar by name, so the sentence under test carries the shipped
    sources."""
    rows = [e for e in MACRO_SCHEDULE if e.name in names]
    assert len(rows) == len(names), names
    return rows


def test_the_two_family_alarm_sentence_fits_in_a_refusal_row():
    """CPI and the jobs report ended, the FOMC calendar still ahead: the whole line, both
    families and the way to clear it, is under the 400-character clip."""
    rows = _shipped_rows("CPI Dec", "jobs report Dec", "FOMC statement Jan 27 2027")
    gap = macro_schedule_coverage(
        dt.datetime(2026, 12, 10, 8, 30, 1, tzinfo=ET), schedule=rows).gap
    line = f"macro calendar: {gap}"
    assert len(line) <= _REFUSAL_CLIP_BEFORE_THE_JOIN, (len(line), line)
    assert "[CPI]" in line and "[jobs report]" in line and "extend" in line
    assert "2026-12-10" in line and "2026-12-04" in line


def test_all_three_family_names_survive_a_400_character_cut():
    """The worst case, all three ended: the sentence may be longer than 400, but the cut
    keeps every family's name and its end date; only the tail of the how-to-clear hint goes."""
    rows = _shipped_rows("CPI Dec", "jobs report Dec", "FOMC statement Nov 17 2027")
    gap = macro_schedule_coverage(
        dt.datetime(2028, 1, 3, 12, 0, tzinfo=ET), schedule=rows).gap
    cut = f"macro calendar: {gap}"[:_REFUSAL_CLIP_BEFORE_THE_JOIN]
    for name, date in (("[FOMC]", "2027-11-17"), ("[CPI]", "2026-12-10"),
                       ("[jobs report]", "2026-12-04")):
        assert name in cut and date in cut, (name, cut)


def test_the_how_to_clear_hint_is_said_once_however_many_families_ended():
    rows = _shipped_rows("CPI Dec", "jobs report Dec", "FOMC statement Nov 17 2027")
    gap = macro_schedule_coverage(
        dt.datetime(2028, 1, 3, 12, 0, tzinfo=ET), schedule=rows).gap
    assert gap.count("extend MACRO_SCHEDULE") == 1, gap
    assert gap.count("CALENDAR_STALE") == 1
    # What to read, for each publisher that is involved and no other.
    assert "federalreserve.gov/monetarypolicy/fomccalendars.htm" in gap
    assert "bls.gov" in gap and "browser" in gap
    bls_only = macro_schedule_coverage(
        dt.datetime(2026, 12, 10, 8, 30, 1, tzinfo=ET),
        schedule=_shipped_rows("CPI Dec", "jobs report Dec", "FOMC statement Jan 27 2027")).gap
    assert "fomccalendars" not in bls_only.partition(". To clear it")[2], bls_only


def test_the_covered_answer_is_the_earliest_release_ahead():
    """Nothing changes while every family has a release ahead: the answer is the
    next macro release of any family, as it was before the families were split."""
    now = dt.datetime(2026, 11, 21, 12, 0, tzinfo=ET)
    coverage = macro_schedule_coverage(now)
    assert coverage.covered, coverage.gap
    assert coverage.event.when == min(e.when for e in MACRO_SCHEDULE if e.when > now)


def test_every_family_of_the_real_calendar_is_one_the_alarm_names():
    """A row whose name matches no family is judged under "other macro", which
    would hide it from a reader looking for CPI. The real rows all match one, and
    all three families are present: deleting every CPI row must fail here, not
    pass quietly because the family is no longer there to be judged."""
    families = {macro_family(e) for e in MACRO_SCHEDULE}
    assert families == set(MACRO_FAMILIES) == {"FOMC", "CPI", "jobs report"}


def test_a_macro_row_with_no_family_name_is_still_judged():
    """The synthetic and unrecognised rows of the other tests stay covered while
    ahead and go red when they pass: a name this file does not know is not a way
    out of the alarm."""
    row = _row("Q9 macro", dt.datetime(2026, 12, 21, 16, 5, tzinfo=ET))
    assert macro_schedule_coverage(row.when - dt.timedelta(days=1), schedule=[row]).covered
    after = macro_schedule_coverage(row.when + dt.timedelta(seconds=1), schedule=[row])
    assert not after.covered and "Q9 macro" in after.gap


def test_a_passed_row_with_no_family_name_is_stale_beside_a_future_fomc_row():
    """The case the one-row test above cannot reach. With a future FOMC row in the
    schedule, a loop that skipped "other macro" would still find a family with a release
    ahead and call the calendar covered, while a misnamed row stood at a date that has
    passed. (With ONE row and nothing else, the shared fallback judges it anyway, which
    is why the test above passed with the family skipped: mutant M6 of the review.)"""
    now = dt.datetime(2026, 12, 1, 12, 0, tzinfo=ET)
    rows = [_row("FOMC statement Dec 9", dt.datetime(2026, 12, 9, 14, 0, tzinfo=ET)),
            _row("Q9 macro", dt.datetime(2026, 11, 20, 8, 30, tzinfo=ET))]
    cov = macro_schedule_coverage(now, schedule=rows)
    assert not cov.covered, "a passed row with an unrecognised name was never judged"
    assert "[other macro]" in cov.gap and "Q9 macro" in cov.gap
    assert "[FOMC]" not in cov.gap, "the FOMC row is still ahead"
    # The same unrecognised row, still ahead: covered, and the next release is the earlier one.
    rows[1] = _row("Q9 macro", dt.datetime(2026, 12, 3, 8, 30, tzinfo=ET))
    ahead = macro_schedule_coverage(now, schedule=rows)
    assert ahead.covered and ahead.event.name == "Q9 macro"


def test_the_real_calendar_goes_blind_when_any_one_family_runs_out():
    """The per-family version of `test_the_macro_calendar_alarm_is_not_vacuous`:
    one second after the last row of EACH family the calendar is blind, and the
    gap names that family's last row. Before any family ends it is covered."""
    assert macro_schedule_coverage(dt.datetime(2026, 12, 3, 12, 0, tzinfo=ET)).covered
    for family in MACRO_FAMILIES:
        last = max((e for e in MACRO_SCHEDULE if macro_family(e) == family),
                   key=lambda e: e.when)
        cov = macro_schedule_coverage(last.when + dt.timedelta(seconds=1))
        assert not cov.covered, f"{family}: blind one second after {last.name}"
        assert last.name in cov.gap, (family, cov.gap)
        assert last.when.strftime("%Y-%m-%d") in cov.gap, (family, cov.gap)


# =========================================================================================
# THE 2027 CPI AND JOBS-REPORT DATES HAVE NOT BEEN READ (bls.gov refused automated access on
# 2026-11-20). Everything below pins the REAL calendar's gap, so each test is red BY DESIGN
# from the day the 2027 BLS rows land. When they do: delete this whole section, add
# (2027, "CPI") and (2027, "jobs report") with their read days to `_READ_ON` in
# tests/test_macro_calendar.py, and leave every other test as it is (they use hand-built
# schedules or the family ends the calendar itself holds).
# =========================================================================================
def test_macro_schedule_coverage_reports_when_the_2026_calendar_has_run_out():
    """Before this existed, nothing could answer "can the macro calendar
    still be trusted right now" -- `is_in_event_window` just goes quiet.

    One second after the last 2026 entry (2026-12-10 08:30 CPI release), the
    CPI and jobs families have nothing left to say and must say so, not read
    the same as a calendar with no release anywhere near.

    `last` was `max(e.when for e in MACRO_SCHEDULE)` until the eight 2027 FOMC rows
    went in: that is now the FOMC statement of 17 Nov 2027, and the test would
    have been checking the end of 2027. It is the last 2026 row it always meant.
    """
    last = max(e.when for e in MACRO_SCHEDULE if e.when.year == 2026)
    assert last.strftime("%Y-%m-%d") == "2026-12-10"
    after = last + dt.timedelta(seconds=1)

    coverage = macro_schedule_coverage(after)

    assert not coverage.covered, (
        "the macro calendar ran out and nothing noticed -- 2027's CPI and "
        "jobs-report dates are not in MACRO_SCHEDULE, so classify_timing and the "
        "pre-open window both go silently blind from here on")
    assert "2026" in coverage.gap or last.strftime("%Y-%m-%d") in coverage.gap


def test_the_real_cpi_and_jobs_calendars_still_end_in_december_2026():
    """The alarm keeps saying what the file holds: the jobs calendar ends 4 Dec 2026 and the
    CPI calendar 10 Dec 2026, each with the page it was read from, while the FOMC calendar
    (to 17 Nov 2027) is never called stale."""
    jobs = macro_schedule_coverage(dt.datetime(2026, 12, 4, 8, 30, 1, tzinfo=ET))
    assert not jobs.covered, "the 2027 FOMC rows silenced the jobs alarm"
    assert "jobs report Dec" in jobs.gap and "2026-12-04" in jobs.gap
    assert "bls.gov/schedule/news_release/empsit.htm" in jobs.gap
    assert "CPI Dec" not in jobs.gap, "the CPI calendar still has 10 Dec ahead"

    for when in (dt.datetime(2026, 12, 10, 8, 30, 1, tzinfo=ET),
                 dt.datetime(2027, 1, 15, 12, 0, tzinfo=ET)):
        both = macro_schedule_coverage(when)
        assert not both.covered, "the 2027 FOMC rows silenced the CPI alarm"
        assert "CPI Dec" in both.gap and "2026-12-10" in both.gap
        assert "bls.gov/schedule/news_release/cpi.htm" in both.gap
        assert "jobs report Dec" in both.gap
        assert "[FOMC]" not in both.gap
        assert both.gap.count("CALENDAR_STALE") == 1

    after_fomc = macro_schedule_coverage(dt.datetime(2027, 11, 17, 14, 1, tzinfo=ET)).gap
    assert "[FOMC]" in after_fomc and "FOMC statement Nov 17 2027" in after_fomc


def test_no_2027_cpi_or_jobs_row_was_invented():
    """bls.gov refused automated access on 2026-11-20 and none of its 2027 dates
    was read. Unknown is not a date: the BLS rows end in December 2026."""
    bls = [e for e in MACRO_SCHEDULE if not e.name.startswith("FOMC")]
    assert bls and all(e.when.year == 2026 for e in bls)
    assert max(e.when for e in bls if e.name.startswith("CPI")).date() == dt.date(2026, 12, 10)
    assert max(e.when for e in bls if e.name.startswith("jobs report")).date() == dt.date(2026, 12, 4)
