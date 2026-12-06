"""The tracked event calendar: dated, sourced, Eastern, and honest about what it does not know.

Every test is named after the mistake it guards. The calendar was researched from
primary sources into five CSVs that live in a git-ignored folder and are deleted when
the build merges, so these tests pin what the module must keep true after that: the
rows, the flags, the hashes, and the agreement with the bot's own 2026 schedule.
"""

from __future__ import annotations

import csv
import dataclasses
import datetime as dt
import hashlib
import re
from pathlib import Path

import pytest

from tbot.data.events import MACRO_SCHEDULE
from tbot.research import event_calendar as cal
from tbot.research import event_study as es
from tbot.research.event_calendar import (
    ABSENT_EXPECTED,
    EVENTS,
    HELD,
    NOT_PUBLISHED,
    NOT_YET_HELD,
    OTHER_ANNOUNCEMENTS,
    CalendarEvent,
)

ET = es.ET


def _csv_dir() -> Path | None:
    """The research folder, if this checkout (or the one it was branched from) has it."""
    here = Path(__file__).resolve()
    for parent in here.parents:
        candidate = parent / "docs" / "audit" / "research"
        if (candidate / "event-calendar-tesla.csv").exists():
            return candidate
    return None


def _event(kind: str, label: str, when: dt.datetime, known: bool = True, **kw):
    return CalendarEvent(kind, label, when, known, "https://example.test/x", "synthetic", **kw)


# ------------------------------------------------------------------ time
def test_an_event_time_with_no_zone_was_read_as_utc():
    with pytest.raises(ValueError, match="timezone"):
        _event("cpi", "naive", dt.datetime(2026, 6, 10, 8, 30))
    with pytest.raises(ValueError, match="timezone-aware"):
        es.minute_of(dt.datetime(2026, 6, 10, 8, 30))


def test_an_event_time_in_another_zone_was_accepted_without_conversion():
    """A UTC-stamped row would put the 21:34 Eastern evening on tomorrow's date."""
    with pytest.raises(ValueError, match="Eastern"):
        _event("cpi", "utc", dt.datetime(2026, 6, 10, 12, 30, tzinfo=dt.UTC))


def test_the_market_date_of_an_after_close_event_was_taken_in_utc():
    """21:34 Eastern on 2 Jun is 01:34 UTC on 3 Jun: the event belongs to the 2nd."""
    late = _event("earnings", "late", dt.datetime(2026, 6, 2, 21, 34, tzinfo=ET))
    assert late.when.astimezone(dt.UTC).date() == dt.date(2026, 6, 3)
    assert late.release_date == dt.date(2026, 6, 2)


def test_an_08_30_release_on_a_clock_change_day_landed_an_hour_out():
    """The same wall clock is a different UTC minute either side of the change."""
    before = es.minute_of(dt.datetime(2021, 3, 12, 8, 30, tzinfo=ET))   # EST, UTC-5
    after = es.minute_of(dt.datetime(2021, 3, 15, 8, 30, tzinfo=ET))    # EDT, UTC-4
    assert dt.datetime.fromtimestamp(before * 60, dt.UTC).strftime("%H:%M") == "13:30"
    assert dt.datetime.fromtimestamp(after * 60, dt.UTC).strftime("%H:%M") == "12:30"
    assert es.et_minute(dt.date(2021, 3, 15), 8, 30) == after
    # and the 14:00 statement either side of the autumn change
    assert dt.datetime.fromtimestamp(es.et_minute(dt.date(2020, 10, 30), 14, 0) * 60,
                                     dt.UTC).hour == 18
    assert dt.datetime.fromtimestamp(es.et_minute(dt.date(2020, 11, 5), 14, 0) * 60,
                                     dt.UTC).hour == 19


def test_an_event_with_no_sourced_minute_was_given_one():
    midnight = dt.datetime(2022, 4, 2, 0, 0, tzinfo=ET)
    assert not _event("deliveries", "ok", midnight, known=False).time_known
    with pytest.raises(ValueError, match="no minute"):
        _event("deliveries", "invented", midnight.replace(hour=9, minute=1), known=False)
    unknown = [e for e in EVENTS if not e.time_known]
    assert len(unknown) == 32 and {e.kind for e in unknown} == {"deliveries", "earnings"}
    assert all(e.when.time() == dt.time(0, 0) for e in unknown)
    # a sourced minute exists exactly for time classes A and B
    tesla = [e for e in EVENTS if e.kind in ("deliveries", "earnings")]
    assert all(e.time_known == (e.time_quality in ("A", "B")) for e in tesla)
    assert sum(e.time_known for e in tesla) == 38


def test_a_filing_time_was_taken_as_the_release_time():
    """The 8-K is accepted after the release (median 6 to 19 minutes later): an upper bound."""
    for e in EVENTS:
        m = re.search(r"accepted (\d{4}-\d\d-\d\d \d\d:\d\d):\d\d", e.note)
        if m and e.time_known:
            assert e.when.strftime("%Y-%m-%d %H:%M") != m.group(1), e.label
        if m:
            assert "upper bound" in e.note and "never the release time" in e.note


def test_a_site_migration_timestamp_was_taken_as_a_release_time():
    """Tesla's IR pages were re-stamped on 17 Sep 2020; nothing before it has a minute."""
    tesla = [e for e in EVENTS if e.kind in ("deliveries", "earnings")]
    assert all(not e.time_known for e in tesla if e.release_date <= dt.date(2020, 9, 17))
    assert min(e.release_date for e in tesla if e.time_known) > dt.date(2020, 9, 17)


def test_a_page_timestamp_the_tape_vetoed_was_used():
    vetoed = {e.label for e in EVENTS if e.time_quality == "D"}
    assert vetoed == {"Tesla earnings Q2 2021", "Tesla earnings Q4 2022",
                      "Tesla earnings Q3 2023"}
    assert all(not e.time_known for e in EVENTS if e.label in vetoed)


# ------------------------------------------------------------------ sessions
def test_a_weekend_release_was_given_a_session_on_the_day_it_was_issued():
    by_day = {(e.kind, e.release_date): e for e in EVENTS}
    sat = by_day[("deliveries", dt.date(2021, 10, 2))]
    good_friday = by_day[("deliveries", dt.date(2021, 4, 2))]
    holiday = by_day[("deliveries", dt.date(2023, 1, 2))]
    assert sat.session_closed and sat.first_session == dt.date(2021, 10, 4)
    assert good_friday.session_closed and good_friday.first_session == dt.date(2021, 4, 5)
    assert holiday.session_closed and holiday.first_session == dt.date(2023, 1, 3)


def test_an_after_close_release_reacted_in_the_session_it_was_issued_in():
    after = _event("earnings", "e", dt.datetime(2026, 4, 22, 16, 3, tzinfo=ET))
    before = _event("deliveries", "d", dt.datetime(2026, 4, 2, 8, 59, tzinfo=ET))
    inside = _event("fomc", "f", dt.datetime(2026, 4, 29, 14, 0, tzinfo=ET))
    friday_after = _event("earnings", "fri", dt.datetime(2026, 4, 24, 16, 5, tzinfo=ET))
    assert after.first_session == dt.date(2026, 4, 23)
    assert before.first_session == dt.date(2026, 4, 2)
    assert inside.first_session == dt.date(2026, 4, 29)
    assert friday_after.first_session == dt.date(2026, 4, 27)


def test_a_sunday_announcement_was_dated_as_a_session():
    sunday = [e for e in EVENTS if e.kind == "fomc" and e.release_date == dt.date(2020, 3, 15)]
    assert len(sunday) == 1 and sunday[0].unscheduled
    assert sunday[0].session_closed
    assert sunday[0].first_session == dt.date(2020, 3, 16)


def test_the_march_2_label_hid_a_march_3_release():
    march_2020 = [e for e in EVENTS if e.kind == "fomc" and e.release_date.year == 2020
                  and e.release_date.month == 3]
    assert {(e.release_date.day, e.when.strftime("%H:%M")) for e in march_2020} == {
        (3, "10:00"), (15, "17:00")}
    assert not any(e.release_date == dt.date(2020, 3, 2) for e in EVENTS)


def test_every_fomc_statement_was_assumed_to_be_at_1400():
    held = [e for e in EVENTS if e.kind == "fomc" and e.status == HELD]
    off = {(e.release_date.isoformat(), e.when.strftime("%H:%M")) for e in held
           if e.when.strftime("%H:%M") != "14:00"}
    assert off == {("2020-03-03", "10:00"), ("2020-03-15", "17:00")}
    assert len(held) == 71


def test_eight_meetings_a_year_except_2020():
    scheduled = [e for e in EVENTS if e.kind == "fomc" and not e.unscheduled
                 and e.status == HELD]
    per_year = {y: sum(1 for e in scheduled if e.release_date.year == y)
                for y in range(2018, 2027)}
    assert per_year == {2018: 8, 2019: 8, 2020: 7, 2021: 8, 2022: 8, 2023: 8, 2024: 8,
                        2025: 8, 2026: 6}
    # 2020 lost the cancelled 17-18 March meeting; the emergency actions are separate rows
    assert sum(1 for e in EVENTS if e.kind == "fomc" and e.unscheduled) == 2
    assert not any(e.release_date == dt.date(2020, 3, 18) for e in EVENTS)


def test_every_quarter_is_present_once():
    for kind in ("deliveries", "earnings"):
        labels = [e.label for e in EVENTS if e.kind == kind]
        assert len(labels) == len(set(labels)) == 35
        quarters = {lbl.split()[-2] + " " + lbl.split()[-1] for lbl in labels}
        assert len(quarters) == 35
    assert {"Q1 2018", "Q3 2026"} <= {" ".join(e.label.split()[-2:]) for e in EVENTS
                                      if e.kind == "earnings"}


# ------------------------------------------------------------------ BLS and flags
def test_a_future_meeting_was_counted_as_an_observation():
    ahead = {e.label for e in EVENTS if e.status == NOT_YET_HELD}
    assert ahead == {"FOMC statement 2026-10-28", "FOMC statement 2026-12-09",
                     "Tesla earnings Q3 2026", "BLS CPI for 2026-09", "BLS CPI for 2026-10",
                     "BLS CPI for 2026-11", "BLS Employment Situation for 2026-10",
                     "BLS Employment Situation for 2026-11"}
    assert all(e.scheduled_not_released and e.outside_tape for e in EVENTS
               if e.label in ahead)


def test_a_release_that_was_never_published_was_counted_as_an_event():
    assert {(a.kind, a.reference_month) for a in NOT_PUBLISHED} == {("cpi", "2025-10"),
                                                                    ("jobs", "2025-10")}
    assert not any(e.release_date == a.expected_date for a in NOT_PUBLISHED for e in EVENTS
                   if e.kind == a.kind)
    assert not any("2025-10" in e.label for e in EVENTS if e.kind in ("cpi", "jobs"))


def test_a_release_the_bls_moved_was_placed_on_its_original_date():
    moved = [e for e in EVENTS if e.delayed_from is not None]
    assert len(moved) == 6
    for e in moved:
        assert e.delayed_from < e.release_date
        match = [a for a in ABSENT_EXPECTED if a.kind == e.kind
                 and a.expected_date == e.delayed_from]
        assert len(match) == 1 and match[0].actual_date == e.release_date
        assert not any(o.kind == e.kind and o.release_date == e.delayed_from for o in EVENTS)


def test_the_day_the_market_expected_a_release_was_used_as_an_ordinary_control_day():
    dirty = es.dirty_dates(EVENTS, ABSENT_EXPECTED, OTHER_ANNOUNCEMENTS)
    assert len(ABSENT_EXPECTED) == 8
    for a in ABSENT_EXPECTED:
        assert a.expected_date in dirty
        if a.actual_date is not None:
            assert a.actual_date in dirty
    assert dt.date(2025, 11, 7) in dirty and dt.date(2025, 11, 13) in dirty


def test_a_non_rate_fomc_announcement_became_an_event_or_a_control_day():
    assert len(OTHER_ANNOUNCEMENTS) == 3
    assert not any(e.release_date == o.when.date() and e.kind == "fomc"
                   for o in OTHER_ANNOUNCEMENTS for e in EVENTS)
    dirty = es.dirty_dates(EVENTS, ABSENT_EXPECTED, OTHER_ANNOUNCEMENTS)
    assert all(o.when.date() in dirty for o in OTHER_ANNOUNCEMENTS)


def test_a_good_friday_release_was_measured_against_a_session_that_did_not_exist():
    closed = {(e.kind, e.release_date) for e in EVENTS if e.kind in ("cpi", "jobs")
              and e.session_closed}
    assert closed == {("cpi", dt.date(2020, 4, 10)), ("jobs", dt.date(2021, 4, 2)),
                      ("jobs", dt.date(2023, 4, 7)), ("jobs", dt.date(2026, 4, 3))}
    early = {e.release_date for e in EVENTS if e.early_close}
    assert dt.date(2025, 7, 3) in early
    # the flags come from the exchange calendar, not from the data
    assert not any(e.session_closed for e in EVENTS if e.release_date == dt.date(2026, 7, 2))


def test_every_bls_row_is_a_weekday_at_0830_eastern_with_a_source():
    rows = [e for e in EVENTS if e.kind in ("cpi", "jobs")]
    assert len(rows) == 214
    for e in rows:
        assert e.release_date.weekday() < 5, e.label
        assert e.when.strftime("%H:%M") == "08:30" and e.time_known
        assert e.source_url.startswith("https://www.bls.gov/")
        assert e.source_kind == "bls_calendar_via_internet_archive"


KNOWN_MINUTE_DIFFERENCES = {"Q3 2026 deliveries": dt.timedelta(minutes=1)}
"""The one recorded disagreement. The bot keeps the nominal 09:01 (its own comment: the
8-K was accepted 09:04:26 and a filing never precedes the release, so the minute is
unverified); Tesla's IR page was stamped 09:00:02, class B (not tape-corroborated).
Listed here so that any NEW difference fails the build, and this one is not hidden."""


def test_the_calendar_disagreed_with_the_bots_own():
    """Every 2026 entry the bot marks confirmed has the same date, and the same minute.

    The macro entries must match to the minute. The one Tesla entry the bot has
    confirmed (Q3 2026 deliveries) matches on the date and differs by the recorded
    minute; nothing else may differ."""
    from tbot.data.events import TSLA_SCHEDULE

    confirmed = [e for e in MACRO_SCHEDULE if e.confirmed and e.when.year == 2026]
    assert len(confirmed) == 32
    by_key: dict[tuple[str, dt.date], CalendarEvent] = {}
    for e in EVENTS:
        by_key[(e.kind, e.release_date)] = e
    for entry in confirmed:
        kind = ("fomc" if entry.name.startswith("FOMC") else
                "cpi" if entry.name.startswith("CPI") else "jobs")
        got = by_key.get((kind, entry.when.date()))
        assert got is not None, f"{entry.name}: no {kind} row on {entry.when.date()}"
        if got.time_known:
            assert got.when == entry.when, entry.name
    for entry in (e for e in TSLA_SCHEDULE if e.confirmed and e.when.year == 2026):
        got = by_key.get((entry.kind, entry.when.date()))
        assert got is not None, f"{entry.name}: no {entry.kind} row on {entry.when.date()}"
        if got.time_known:
            allowed = KNOWN_MINUTE_DIFFERENCES.get(entry.name, dt.timedelta(0))
            assert abs(got.when - entry.when) <= allowed, entry.name


def test_two_copies_of_the_2026_bls_dates_drifted_apart():
    """The reverse direction: a 2026 BLS or FOMC row the bot has no entry for.

    The bot's side is the 2026 rows only, as `mine` is and as the sibling test above
    already filters. `MACRO_SCHEDULE` holds the 2027 FOMC rows too, and `EVENTS` is the
    research list of 2026: counting the 2027 rows made the two sets differ by exactly
    them. The 2027 rows are pinned in `tests/test_macro_calendar.py`."""
    bot = {("fomc" if m.name.startswith("FOMC") else "cpi" if m.name.startswith("CPI")
            else "jobs", m.when.date()) for m in MACRO_SCHEDULE if m.when.year == 2026}
    mine = {(e.kind, e.release_date) for e in EVENTS
            if e.kind in ("fomc", "cpi", "jobs") and e.release_date.year == 2026}
    assert mine == bot


def test_the_q3_2026_earnings_date_was_presented_as_verified():
    row = next(e for e in EVENTS if e.label == "Tesla earnings Q3 2026")
    assert row.date_verified is False and not row.time_known
    assert "NOT verified at a primary source" in row.note
    assert row.release_date == dt.date(2026, 10, 21) and row.outside_tape
    assert [e.label for e in EVENTS if not e.date_verified] == ["Tesla earnings Q3 2026"]


# ------------------------------------------------------------------ provenance
def test_every_calendar_row_carries_a_url_and_a_robots_verdict():
    for e in EVENTS:
        assert e.source_url.startswith("http"), e.label
        hosts = cal.source_hosts(e)
        assert hosts, e.label
        for host in hosts:
            assert host in cal.ROBOTS, f"{e.label}: no robots verdict for {host}"
    # a verdict is the answer of the host's robots.txt (a status) and not another remark:
    # "secondary page, read once" once passed for one
    for host, verdict in cal.ROBOTS.items():
        assert re.search(r"robots", verdict, re.I), f"{host}: not about robots.txt: {verdict}"
        assert re.search(r"HTTP [1-5]\d\d", verdict), f"{host}: no status recorded: {verdict}"
    assert set(cal.ROBOTS) == {h for e in EVENTS for h in cal.source_hosts(e)}, (
        "a verdict for a host no row uses, or a host used with none")


def test_the_csv_the_module_was_built_from_was_changed_without_the_hash():
    doc = cal.__doc__ or ""
    for name, digest in cal.SOURCE_FILES.items():
        assert len(digest) == 64 and digest in doc, f"{name}: hash missing from the docstring"
        assert name in doc
    folder = _csv_dir()
    if folder is None:
        pytest.skip("the research CSVs are not on this checkout (they are deleted on merge)")
    for name, digest in cal.SOURCE_FILES.items():
        assert hashlib.sha256((folder / name).read_bytes()).hexdigest() == digest, name


def test_the_module_rows_differ_from_the_csv_they_were_built_from():
    folder = _csv_dir()
    if folder is None:
        pytest.skip("the research CSVs are not on this checkout (they are deleted on merge)")
    with (folder / "event-calendar-tesla.csv").open() as fh:
        tesla = {(r["event_type"], r["date"], r["time_et"] or None) for r in csv.DictReader(fh)}
    with (folder / "event-calendar-fed.csv").open() as fh:
        fed = {("fomc", r["date"], r["time_et"]) for r in csv.DictReader(fh)}
    with (folder / "event-calendar-bls.csv").open() as fh:
        bls = {(r["event_type"], r["date"], r["time_et"]) for r in csv.DictReader(fh) if r["date"]}
    mine = {(e.kind, e.release_date.isoformat(), e.when.strftime("%H:%M") if e.time_known
             else None) for e in EVENTS}
    assert mine == tesla | fed | bls


def _changed(value, name: str):
    """A different, valid value for the named ``CalendarEvent`` field."""
    if name == "kind":
        return "cpi" if value != "cpi" else "jobs"
    if name == "when":
        return value + dt.timedelta(days=1)
    if name in ("time_known", "unscheduled", "date_verified"):
        return not value
    if name == "status":
        return NOT_YET_HELD if value == HELD else HELD
    if name == "delayed_from":
        return dt.date(2020, 1, 2)
    return value + " x"


def test_a_changed_calendar_row_left_the_digest_unchanged(monkeypatch):
    """Every field of a row is an input of the result: change each alone and the digest moves."""
    before = cal.calendar_digest()
    assert before == cal.calendar_digest()
    fields = [f.name for f in dataclasses.fields(CalendarEvent)]
    # a row with no sourced minute, so that time_known can flip without breaking the invariant
    index = next(i for i, e in enumerate(EVENTS) if not e.time_known)
    for name in fields:
        row = EVENTS[index]
        value = _changed(getattr(row, name), name)
        if name == "time_known":
            value = True
        changed = list(EVENTS)
        changed[index] = dataclasses.replace(row, **{name: value})
        monkeypatch.setattr(cal, "EVENTS", tuple(changed))
        assert cal.calendar_digest() != before, f"the digest ignores {name}"
        monkeypatch.setattr(cal, "EVENTS", EVENTS)
    assert cal.calendar_digest() == before
    # the date alone, and the minute alone, of a row with a sourced minute
    timed = next(i for i, e in enumerate(EVENTS) if e.time_known)
    for delta in (dt.timedelta(days=1), dt.timedelta(minutes=1)):
        changed = list(EVENTS)
        changed[timed] = dataclasses.replace(EVENTS[timed], when=EVENTS[timed].when + delta)
        monkeypatch.setattr(cal, "EVENTS", tuple(changed))
        assert cal.calendar_digest() != before, delta
    monkeypatch.setattr(cal, "EVENTS", tuple(EVENTS[:-1]))
    assert cal.calendar_digest() != before                        # a row dropped


def test_a_changed_absent_release_or_announcement_left_the_digest_unchanged(monkeypatch):
    """The expected-but-absent dates and the non-rate Fed announcements keep days out of
    every control pool, so they are inputs of the result too."""
    before = cal.calendar_digest()
    dated = next(a for a in ABSENT_EXPECTED if a.actual_date is not None)
    undated = next(a for a in ABSENT_EXPECTED if a.actual_date is None)
    for name in [f.name for f in dataclasses.fields(cal.AbsentExpected)]:
        for base in (dated, undated):
            value = getattr(base, name)
            if name == "kind":
                new = "cpi" if value != "cpi" else "jobs"
            elif name in ("expected_date", "actual_date"):
                new = dt.date(2020, 1, 2) if value is None else value + dt.timedelta(days=1)
            else:
                new = value + " x"
            rows = tuple(dataclasses.replace(a, **{name: new}) if a is base else a
                         for a in ABSENT_EXPECTED)
            monkeypatch.setattr(cal, "ABSENT_EXPECTED", rows)
            assert cal.calendar_digest() != before, f"the digest ignores absent.{name}"
    undated_filled = tuple(
        dataclasses.replace(a, actual_date=dt.date(2020, 1, 2)) if a is undated else a
        for a in ABSENT_EXPECTED)
    monkeypatch.setattr(cal, "ABSENT_EXPECTED", undated_filled)
    assert cal.calendar_digest() != before                        # a never-published date moved
    monkeypatch.setattr(cal, "ABSENT_EXPECTED", tuple(ABSENT_EXPECTED[:-1]))
    assert cal.calendar_digest() != before                        # a row dropped
    monkeypatch.setattr(cal, "ABSENT_EXPECTED", ABSENT_EXPECTED)
    assert cal.calendar_digest() == before
    first = OTHER_ANNOUNCEMENTS[0]
    for new in (dataclasses.replace(first, when=first.when + dt.timedelta(minutes=1)),
                dataclasses.replace(first, label=first.label + " x")):
        monkeypatch.setattr(cal, "OTHER_ANNOUNCEMENTS", (new, *OTHER_ANNOUNCEMENTS[1:]))
        assert cal.calendar_digest() != before
    monkeypatch.setattr(cal, "OTHER_ANNOUNCEMENTS", tuple(OTHER_ANNOUNCEMENTS[:-1]))
    assert cal.calendar_digest() != before                        # a row dropped


def test_the_windows_the_bot_has_today_were_retyped_not_imported(monkeypatch):
    """``existing_windows`` reads ``tbot.data.events``; edit an entry and it follows."""
    from dataclasses import replace

    from tbot.data import events as bot_events

    wins = es.existing_windows()
    fomc = next(e for e in MACRO_SCHEDULE if e.name.startswith("FOMC"))
    start, end = fomc.window()
    assert wins["fomc"]["before_minutes"] == (fomc.when - start).total_seconds() / 60
    assert wins["fomc"]["after_minutes"] == (end - fomc.when).total_seconds() / 60
    assert wins["earnings"]["before_minutes"] == 3 * 24 * 60
    patched = [replace(e, blackout_after=dt.timedelta(minutes=7))
               if e.name.startswith("FOMC") else e for e in MACRO_SCHEDULE]
    monkeypatch.setattr(bot_events, "MACRO_SCHEDULE", patched)
    assert es.existing_windows()["fomc"]["after_minutes"] == 7
