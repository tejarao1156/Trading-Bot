"""R17-EVERY-REPORT (21 Nov 2026): the same-day exception of R17 applies to every Tesla earnings
report on paper, not to the one report of 21 Oct 2026.

The operator, Sat 21 Nov 2026, 19:47:11 ET: "anyway we look at all the values right it shouldnt
stop trading it have to trade whateevr it is". Read as: renew the allowance for every report from
now on, keep what makes it same-day (every lot is sold the same day, before the report; no new
position on the report's own trading day from 14:00 ET until the report), and keep a prod
profile on the full blackout. ``docs/r17-same-day.md`` has the 19 Oct rule this renews.

Every test is named after the mistake it guards. The ones marked "guard" pin a behaviour that was
already true before the change (they cannot be red first); the rest fail on the code before it.
"""
from __future__ import annotations

import ast
import dataclasses
import datetime as dt
from pathlib import Path

import pytest

import tbot
from tbot.config import DEFAULTS, load_config
from tbot.data import events as ev
from tbot.data.events import (
    MACRO_SCHEDULE,
    SAME_DAY_ENTRY_CUTOFF,
    TSLA_SCHEDULE,
    ScheduledEvent,
    earnings_blackout_mode,
    earnings_coverage,
    is_in_event_window,
    same_day_cutoff,
)
from tbot.market_calendar import ET, is_trading_day, session_for
from tbot.risk.exits import ExitRules, event_aware_rules
from tbot.risk.r17_report import earnings_blackout_reading
from tbot.risk.rules import RuleContext, r17_no_premium_across_earnings
from tests.test_risk_rules import account, quote, single_leg

SRC = Path(__file__).resolve().parents[1] / "src"
PROD = {"TBOT_PROFILE": "prod"}


def _row(name: str) -> ScheduledEvent:
    return next(e for e in TSLA_SCHEDULE if e.name == name)


def _q4() -> ScheduledEvent:
    """The Q4 2026 earnings row as the calendar holds it NOW. Read at call time and never kept in a
    constant: the January edit replaces the row in place, and a test that kept the old one would
    walk a window the calendar no longer has (``test_the_tests_the_january_edit_turns_red...``
    runs every test of a module that names the report with the edit planted)."""
    return _row("Q4 2026 earnings")


def _q1_deliveries() -> ScheduledEvent:
    return _row("Q1 2027 deliveries")


def _at(day: dt.date, hh: int, mm: int = 0) -> dt.datetime:
    return dt.datetime(day.year, day.month, day.day, hh, mm, tzinfo=ET)


def _paper(mode: str | None = None) -> dict:
    cfg = load_config(env={})
    return cfg if mode is None else {**cfg, "earnings_blackout_mode": mode}


def _prod(asked: str | None = None) -> dict:
    env = dict(PROD)
    if asked is not None:
        env["TBOT_EARNINGS_BLACKOUT_MODE"] = asked
    return load_config(env=env)


def _r17(now: dt.datetime, config: dict, expiry: dt.date, *, schedule=None, macro=None):
    """The real R17, with the module's own calendars replaced for the one call when asked."""
    intent = single_leg(quote=quote(expiry=expiry), submitted_at=now)
    context = RuleContext(account=account(), config=config, now=now, asof=now.astimezone(ET).date())
    with pytest.MonkeyPatch.context() as mp:
        if schedule is not None:
            mp.setattr(ev, "TSLA_SCHEDULE", schedule)
        if macro is not None:
            mp.setattr(ev, "MACRO_SCHEDULE", macro)
        return r17_no_premium_across_earnings(intent, context)


def _q4_confirmed_schedule() -> list[ScheduledEvent]:
    """The shipped list with the Q4 row confirmed (the January edit), so the calendar can answer
    past it. The Q1 rows of W3-CAL are what it then steps onto."""
    name = _q4().name
    return [dataclasses.replace(e, confirmed=True) if e.name == name else e for e in TSLA_SCHEDULE]


def _q4_guess_schedule() -> list[ScheduledEvent]:
    name = _q4().name
    return [dataclasses.replace(e, confirmed=False) if e.name == name else e for e in TSLA_SCHEDULE]


def _report(day: dt.date, *, hh: int = 16, mm: int = 5, confirmed: bool = True) -> ScheduledEvent:
    return ScheduledEvent(f"synthetic earnings {day}", _at(day, hh, mm), "earnings",
                          source="test fixture", confirmed=confirmed, blackout_days_before=3)


def test_the_code_under_test_is_this_checkout():
    print("tbot.__file__ =", tbot.__file__)
    assert Path(tbot.__file__).resolve().is_relative_to(SRC.resolve()), tbot.__file__


# ------------------------------------------------------------------ the rule: every report
def test_a_later_report_got_no_same_day_cutoff_after_he_renewed_the_allowance():
    """Every calendar day of 2027 to 2035 as the day of a 16:05 ET report (a half day, a weekend
    and a holiday included): each gets the 14:00 ET cut-off of its own Eastern date, confirmed or
    not. Before the change every report dated after 22 Oct 2026 got ``None``, which is the full
    blackout, on paper too."""
    day = dt.date(2027, 1, 1)
    checked = 0
    while day <= dt.date(2035, 12, 31):
        for confirmed in (True, False):
            event = _report(day, confirmed=confirmed)
            want = dt.datetime.combine(day, SAME_DAY_ENTRY_CUTOFF, tzinfo=ET)
            assert same_day_cutoff(event) == want, (day, confirmed)
            checked += 1
        day += dt.timedelta(days=1)
    assert checked > 6000


def test_the_cutoff_was_read_on_the_utc_date_of_a_late_evening_report():
    """A report at 20:30 ET is 01:30 UTC of the NEXT UTC date. The 14:00 ET cut-off belongs to the
    report's Eastern date (section 1: the market's date is Eastern, never UTC); a cut-off built on
    the UTC date would be a day late. A 16:05 report cannot show it: its UTC date is the same
    until 19:00 ET (20:00 under EDT), so the sweep above passes on either clock."""
    for day in (dt.date(2027, 1, 27), dt.date(2027, 6, 9), dt.date(2027, 11, 3)):   # EST and EDT
        event = _report(day, hh=20, mm=30)
        assert event.when.astimezone(dt.UTC).date() == day + dt.timedelta(days=1)
        assert same_day_cutoff(event) == dt.datetime.combine(day, SAME_DAY_ENTRY_CUTOFF, tzinfo=ET)


def test_a_report_at_exactly_the_close_was_called_inside_the_session():
    """The verifier's survivor V1. The scope is a report that lands AT OR AFTER the close of its own
    day, so a report at exactly the close (16:00 on a full day, 13:00 on a half day) gets the 14:00 ET
    cut-off; the minute before it is inside the session and keeps the full blackout. A cut-off test
    that read ``event.when <= close`` as "inside" would leave that report with no cut-off."""
    seen_full = seen_half = False
    day = dt.date(2027, 1, 4)
    while day <= dt.date(2027, 12, 31):
        session = session_for(day)
        if session is not None:
            at_close = dataclasses.replace(_report(day), when=session.close)
            before = dataclasses.replace(_report(day), when=session.close - dt.timedelta(minutes=1))
            assert same_day_cutoff(at_close) == dt.datetime.combine(day, SAME_DAY_ENTRY_CUTOFF, tzinfo=ET), day
            assert same_day_cutoff(before) is None, day
            half = session.close.astimezone(ET).hour < 16
            seen_half, seen_full = seen_half or half, seen_full or not half
        day += dt.timedelta(days=1)
    assert seen_full and seen_half, "the sweep must meet a full day and a half day"


def test_a_report_inside_the_session_was_opened_by_the_renewal():
    """A report one minute before its own day's close is passed by a lot opened that morning, and
    no 14:00 cut-off describes it: it keeps the full blackout, for a 2027 date as for a 2026 one.
    The close is the exchange calendar's (a half day closes at 13:00), never a literal 16:00."""
    seen_half_day = False
    day = dt.date(2027, 1, 4)
    while day <= dt.date(2027, 12, 31):
        session = session_for(day)
        if session is not None:
            inside = dataclasses.replace(_report(day), when=session.close - dt.timedelta(minutes=1))
            assert same_day_cutoff(inside) is None, day
            seen_half_day = seen_half_day or session.close.astimezone(ET).hour < 16
        day += dt.timedelta(days=1)
    assert seen_half_day, "the sweep never met a half day"
    # and through the real window and the real rule: the whole window stays shut to paper
    wed = dt.date(2027, 6, 9)
    report = dataclasses.replace(_report(wed), when=_at(wed, 10, 0))
    monday = _at(wed - dt.timedelta(days=2), 10, 0)
    assert is_in_event_window(monday, [report], earnings_mode="same_day") is report
    schedule = [report, *[e for e in TSLA_SCHEDULE if e.kind != "earnings"]]
    verdict = _r17(monday, _paper(), wed - dt.timedelta(days=1), schedule=schedule)
    assert not verdict.passed and "inside the blackout" in verdict.detail, verdict.detail


def test_the_allowance_kept_a_date_the_operator_removed():
    """No module under ``src`` names the one-report limit any more, and the events module has no
    attribute of that name: nothing may format a date from it."""
    assert not hasattr(ev, "SAME_DAY_AUTHORISED_THROUGH")
    offenders = []
    for path in SRC.rglob("*.py"):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Name):
                names.append(node.id)
            elif isinstance(node, ast.Attribute):
                names.append(node.attr)
            elif isinstance(node, ast.alias):
                names.append(node.name)
            elif (isinstance(node, ast.Constant) and isinstance(node.value, str)
                    and node.value == "SAME_DAY_AUTHORISED_THROUGH"):
                names.append(node.value)
            if "SAME_DAY_AUTHORISED_THROUGH" in names:
                offenders.append(f"{path.relative_to(SRC)}:{getattr(node, 'lineno', '?')}")
    assert not offenders, offenders


def test_the_renewal_left_the_q4_window_shut_on_paper():
    """Paper, the shipped Q4 row with its date taken from the row: the sessions before the report
    day pass at 10:00, the report day passes until the cut-off, and from 14:00 until the report
    R17 refuses with the cut-off sentence. Before the change the whole window was refused."""
    q4 = _q4()
    schedule = _q4_confirmed_schedule()
    report_day = q4.when.astimezone(ET).date()
    window_start, window_end = q4.window()
    before = [d for d in (report_day - dt.timedelta(days=n) for n in (3, 2, 1))
              if is_trading_day(d) and window_start <= _at(d, 10) <= window_end]
    assert before, "the window had no session before the report day"
    for day in before:
        verdict = _r17(_at(day, 10), _paper(), day + dt.timedelta(days=1), schedule=schedule)
        assert verdict.passed, (day, verdict.detail)
    # the contract that lives through the report is the only kind there is: the spanning half is
    # lifted inside the window, for the position is closed today
    spanning = _r17(_at(before[0], 10), _paper(), report_day + dt.timedelta(days=30),
                    schedule=schedule)
    assert spanning.passed, spanning.detail
    # the report day: allowed in the morning, refused from the cut-off to the report
    morning = _r17(_at(report_day, 9, 31), _paper(), report_day + dt.timedelta(days=30),
                   schedule=schedule)
    assert morning.passed, morning.detail
    for at in (_at(report_day, 14, 0), _at(report_day, 15, 39), q4.when):
        verdict = _r17(at, _paper(), report_day + dt.timedelta(days=30), schedule=schedule)
        assert not verdict.passed, at
        assert "no new position after 14:00 ET on the day of Q4 2026 earnings" in verdict.detail, (
            at, verdict.detail)
    # the same minutes on the full blackout: refused for the window
    full = _r17(_at(before[0], 10), _paper("full"), before[0] + dt.timedelta(days=1), schedule=schedule)
    assert not full.passed and "inside the blackout for Q4 2026 earnings" in full.detail


def test_the_renewal_hid_the_fomc_window_on_the_report_day():
    """A report day that is also a macro release day: the macro window (an FOMC statement's
    13:30 to 15:30) keeps refusing, because the allowance opens the earnings window only. 27 Jan
    2027 is such a day. A synthetic pair, so the test does not move with the January edit."""
    wed = dt.date(2027, 6, 9)
    fomc = ScheduledEvent("FOMC statement synthetic", _at(wed, 14, 0), "macro", source="test fixture",
                          confirmed=True, blackout_before=dt.timedelta(minutes=30),
                          blackout_after=dt.timedelta(minutes=90))
    nxt = _report(wed + dt.timedelta(days=90))
    schedule = [_report(wed), nxt, *[e for e in TSLA_SCHEDULE if e.kind == "deliveries"]]
    expiry = wed + dt.timedelta(days=1)
    assert _r17(_at(wed, 13, 29), _paper(), expiry, schedule=schedule, macro=[fomc]).passed
    for hh, mm in ((13, 30), (13, 59), (14, 30), (15, 30)):
        verdict = _r17(_at(wed, hh, mm), _paper(), expiry, schedule=schedule, macro=[fomc])
        assert not verdict.passed, (hh, mm, "a macro release window was opened by the renewal")
    assert "release window" in _r17(_at(wed, 13, 45), _paper(), expiry, schedule=schedule,
                                    macro=[fomc]).detail


def test_the_renewal_opened_a_deliveries_window():
    """The Q1 2027 deliveries window (09:01 to 09:31 on the release day) is refused in same-day
    mode as in full mode: the allowance is for earnings reports only."""
    schedule = _q4_confirmed_schedule()
    q1d = _q1_deliveries()
    day = q1d.when.astimezone(ET).date()
    for mode in ("same_day", "full"):
        for minutes in (1, 10, 30):
            at = q1d.when + dt.timedelta(minutes=minutes)
            verdict = _r17(at, _paper(mode), day + dt.timedelta(days=1), schedule=schedule)
            assert not verdict.passed and "Q1 2027 deliveries" in verdict.detail, (mode, minutes)
    after = _r17(q1d.when + dt.timedelta(minutes=45), _paper(), day + dt.timedelta(days=1),
                 schedule=schedule)
    assert after.passed, after.detail
    assert same_day_cutoff(q1d) is None


def test_the_renewal_removed_the_cliff_of_27_jan():
    """The renewal does not touch the calendar that cannot answer. With Q4 still a guess, R17
    refuses every position from the minute the guess passes (the report's own 16:05), the Thursday
    included, because nothing can be shown not to span an announcement. With Q4 confirmed in place
    and the Q1 row beside it, the day after the report opens on paper and stays shut on prod."""
    q4 = _q4()
    guess = _q4_guess_schedule()
    report_day = q4.when.astimezone(ET).date()
    next_day = report_day + dt.timedelta(days=1)
    while not is_trading_day(next_day):
        next_day += dt.timedelta(days=1)
    for at in (q4.when + dt.timedelta(minutes=1), _at(next_day, 10)):
        verdict = _r17(at, _paper(), at.date() + dt.timedelta(days=1), schedule=guess)
        assert not verdict.passed and "the earnings calendar cannot answer" in verdict.detail, (
            at, verdict.detail)
    confirmed = _q4_confirmed_schedule()
    thursday = _at(next_day, 10)
    paper = _r17(thursday, _paper(), next_day + dt.timedelta(days=1), schedule=confirmed)
    assert paper.passed, paper.detail
    prod = _r17(thursday, _prod(), next_day + dt.timedelta(days=1), schedule=confirmed)
    if thursday <= q4.window()[1]:
        assert not prod.passed and "inside the blackout for Q4 2026 earnings" in prod.detail


# --------------------------------------------------------------------- prod stays blocked
def _walk(rows: list[ScheduledEvent]):
    """Minutes of the days around every window of ``rows``: every 15 minutes, and the edges that a
    window, a cut-off or a flatten can sit on."""
    edges = ((9, 30), (9, 31), (13, 29), (13, 30), (13, 59), (14, 0), (15, 29), (15, 30),
             (15, 39), (15, 40), (16, 0), (16, 5), (16, 6))
    for e in rows:
        start, end = e.window()
        day = start.astimezone(ET).date() - dt.timedelta(days=1)
        last = end.astimezone(ET).date() + dt.timedelta(days=1)
        while day <= last:
            minutes = {(h, m) for h in range(9, 17) for m in (0, 15, 30, 45)} | set(edges)
            for hh, mm in sorted(minutes):
                yield _at(day, hh, mm)
            day += dt.timedelta(days=1)


def _sessions(start: dt.date, end: dt.date):
    """Three minutes of every session day from ``start`` to ``end``: the days between the windows,
    where the spanning half of R17 (a contract that lives through the next report) decides."""
    day = start
    while day <= end:
        if is_trading_day(day):
            for hh, mm in ((9, 31), (12, 0), (15, 45)):
                yield _at(day, hh, mm)
        day += dt.timedelta(days=1)


def _prod_oracle(now: dt.datetime, expiry: dt.date, schedule) -> bool:
    """What a prod profile refuses, from the calendar alone and with no same-day idea in it: any
    earnings, deliveries or macro window that contains ``now``; a calendar that cannot answer;
    a contract that lives through the next report."""
    for e in [*schedule, *MACRO_SCHEDULE]:
        if e.kind in ("earnings", "deliveries", "macro") and e.contains(now):
            return True
    coverage = earnings_coverage(now, schedule, quiet=True)
    if not coverage.covered:
        return True
    return expiry >= coverage.event.when.astimezone(ET).date()


WALKED_AT_LEAST = 1500
"""What the prod walk below really covers (R17 verdicts: points x two contracts), measured when the
test was written and rounded down. The first version asserted "more than 1,500" over a walk that
yielded 960, and the hand-off said "about 3,000": neither was true. The bound is the walk's own size:
a shrinking walk fails here and does not pass in silence."""


@pytest.mark.parametrize("asked", [None, "same_day"], ids=["the prod default", "same_day asked"])
def test_the_renewal_opened_a_prod_profile(asked):
    """A prod profile, or a line that asks it for ``same_day``, runs the full blackout at every
    walked minute from now to the Q1 report: R17's decision is what the calendar alone says it is.
    The walk has two parts. (1) The days around every window of the four Tesla rows from 23 Nov
    2026 on (the Q4 window, the Q4 and Q1 deliveries windows, the Q1 window): every 15 minutes of a
    session and the edges (09:30, 13:30, 14:00, 15:30, 15:40, 16:05, 16:06). (2) Three minutes of
    every session day from 23 Nov 2026 to 30 Apr 2027 (the days between the windows, where the
    spanning half decides). Each point is asked with a contract that expires the next day and one
    that lives through the next report (60 days out): ``WALKED_AT_LEAST`` verdicts, each compared
    with an oracle that has no same-day idea in it."""
    config = _prod(asked)
    assert config["earnings_blackout_mode"] == "full", "enforce_profile left the key open on prod"
    assert earnings_blackout_mode(config) == "full"
    rows = [e for e in TSLA_SCHEDULE if e.kind in ("earnings", "deliveries")
            and e.when >= _at(dt.date(2026, 11, 23), 0)]
    assert len(rows) >= 4
    schedule = _q4_confirmed_schedule()
    points = sorted({*_walk(rows), *_sessions(dt.date(2026, 11, 23), dt.date(2027, 4, 30))})
    walked = refused = 0
    for at in points:
        if not is_trading_day(at.astimezone(ET).date()):
            continue
        for expiry in (at.astimezone(ET).date() + dt.timedelta(days=1),
                       at.astimezone(ET).date() + dt.timedelta(days=60)):
            verdict = _r17(at, config, expiry, schedule=schedule)
            want = _prod_oracle(at, expiry, schedule)
            assert (not verdict.passed) == want, (at, expiry, verdict.detail)
            walked += 1
            refused += int(want)
    assert walked >= WALKED_AT_LEAST and refused > 300, (walked, refused)
    print(f"prod walk: {walked} R17 verdicts, {refused} refused, 0 differences from the oracle")


def test_a_prod_profile_read_the_boot_line_of_a_paper_one():
    """The boot reading of a prod profile says FULL, names no cut-off, and the paper reading of the
    same clock names the 14:00 ET cut-off of the next report from ``same_day_cutoff`` itself."""
    now = dt.datetime(2026, 11, 22, 12, 0, tzinfo=ET)
    prod = earnings_blackout_reading(_prod("same_day"), DEFAULTS, {}, {"TBOT_PROFILE": "prod"}, now=now)
    assert prod["mode"] == "full" and prod["cutoff"] is None and prod["text"].startswith("FULL")
    paper = earnings_blackout_reading(_paper(), DEFAULTS, {}, {}, now=now)
    assert paper["mode"] == "same_day"
    event = earnings_coverage(now, quiet=True).event
    assert paper["cutoff"] == same_day_cutoff(event).astimezone(ET).isoformat()
    assert "not after the close" not in paper["text"]


# ---------------------------------------------------------------------- the flatten (guard)
def test_the_report_day_flatten_was_missing_for_a_later_report():
    """Guard. Nothing is held through a report because the session-end flatten closes every lot
    first, and the release-aware flatten (15:30, not 15:40) already covers EVERY earnings and
    deliveries row, with no date limit: on the one and two days before a report and on the
    report day itself when it lands after the close. The day after is the normal flatten."""
    base = ExitRules()
    wanted = base.close_before_end_min + base.pre_release_extra_flatten_min
    for report in (_q4(), _row("Q1 2027 earnings"), _report(dt.date(2028, 7, 19))):
        day = report.when.astimezone(ET).date()
        assert session_for(day) is not None and report.when >= session_for(day).close
        for back in (0, 1, 2):
            d = day - dt.timedelta(days=back)
            if is_trading_day(d):
                rules = event_aware_rules(_at(d, 10), base, [report])
                assert rules.close_before_end_min == wanted, (report.name, d)
        after = day + dt.timedelta(days=1)
        assert event_aware_rules(_at(after, 10), base, [report]).close_before_end_min == (
            base.close_before_end_min)
