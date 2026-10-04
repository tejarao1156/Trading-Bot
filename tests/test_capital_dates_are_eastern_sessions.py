"""A capital event is dated by the exchange calendar in Eastern (CAPITAL-CORE).

``docs/audit/research/capital-ledger.md`` section 4.4 and CLAUDE.md section 1: the
market's date is Eastern and never UTC; holidays and early closes come from the
exchange calendar and never from a list; every timestamp is timezone-aware.

The effective date of an event is the first session that OPENS after it was
recorded. It is not a cosmetic field: it attributes the float to a day (the
losing-streak halt measures each past day against the float in force then), so a
date one session off is a threshold applied to the wrong morning.

Each test is named after the mistake it prevents and was watched to fail with
that mistake reinstated.
"""
from __future__ import annotations

import datetime as dt
import sqlite3

import pytest

from tbot.storage.capital import (
    CapitalEvent,
    in_regular_session,
    next_session_date,
    why_invalid,
)
from tests._capital_cli_support import make_ledger, run_cli, table_rows
from tests._capital_support import MONDAY_AFTER_CLOSE, MONDAY_MIDDAY, MONDAY_PREOPEN, et

D = dt.date


def test_a_deposit_after_the_close_was_dated_by_the_utc_calendar():
    """Thu 1 Oct 21:34 ET is Fri 2 Oct 01:34 UTC. The next session is FRIDAY 2 Oct.

    A computation that dates the recording by the UTC calendar day and then asks
    for the session after it lands on Monday 5 Oct: one session late, so the
    float is attributed to the wrong morning and a Friday loss is measured
    against the wrong base. (CLAUDE.md section 1: this exact date mistake priced
    every option one session short.)
    """
    thursday_evening = et(2026, 10, 1, 21, 34)
    assert thursday_evening.astimezone(dt.UTC).date() == D(2026, 10, 2), "the premise"
    assert next_session_date(thursday_evening) == D(2026, 10, 2)
    assert next_session_date(et(2026, 10, 1, 21, 34).astimezone(dt.UTC)) == D(2026, 10, 2), (
        "the answer must not depend on the zone the instant is spelled in")
    # Before the open on a trading day, the effective date is that very day.
    assert next_session_date(MONDAY_PREOPEN) == D(2026, 10, 5)
    # After the close, at a weekend, on a Sunday: the next session.
    assert next_session_date(MONDAY_AFTER_CLOSE) == D(2026, 10, 6)
    assert next_session_date(et(2026, 10, 2, 21, 34)) == D(2026, 10, 5)      # Fri evening
    assert next_session_date(et(2026, 10, 3, 12, 0)) == D(2026, 10, 5)       # Saturday
    assert next_session_date(et(2026, 10, 4, 12, 0)) == D(2026, 10, 5)       # Sunday


def test_a_deposit_before_the_july_3_closure_was_dated_to_a_closed_day():
    """July 3 2026 is a FULL closure (Independence Day falls on a Saturday)."""
    assert next_session_date(et(2026, 7, 2, 17, 0)) == D(2026, 7, 6)
    assert next_session_date(et(2026, 7, 3, 10, 0)) == D(2026, 7, 6)
    assert not in_regular_session(et(2026, 7, 3, 11, 0)), (
        "a holiday morning is not a session, whatever the clock says")


def test_a_deposit_after_an_early_close_was_dated_from_a_hard_coded_4pm():
    """Fri 27 Nov 2026 closes at 13:00. 13:30 is AFTER the close, not mid-session.

    A hard-coded 16:00 close calls 13:30 an open session (so a valid evening
    recording is refused) and dates it to the wrong morning. Wed 25 Nov after the
    close skips Thanksgiving (26 Nov) to Fri 27 Nov; 24 Dec 2026 also closes at
    13:00 and 25 Dec is a holiday.
    """
    assert not in_regular_session(et(2026, 11, 27, 13, 30))
    assert in_regular_session(et(2026, 11, 27, 12, 59))
    assert next_session_date(et(2026, 11, 27, 13, 30)) == D(2026, 11, 30)
    assert next_session_date(et(2026, 11, 25, 17, 0)) == D(2026, 11, 27)
    assert next_session_date(et(2026, 11, 26, 9, 0)) == D(2026, 11, 27)      # Thanksgiving
    assert not in_regular_session(et(2026, 12, 24, 13, 30))
    assert next_session_date(et(2026, 12, 24, 13, 30)) == D(2026, 12, 28)
    event = CapitalEvent(
        event_key="k:0", batch_key="k", kind="deposit", amount_cents=100,
        effective_date="2026-11-30",
        recorded_at=et(2026, 11, 27, 13, 30).astimezone(dt.UTC).isoformat())
    assert why_invalid(event) is None, "an after-early-close recording was refused"


def test_a_deposit_recorded_mid_session_moved_the_caps_during_the_session(tmp_path):
    """The command refuses inside a regular session, and the row check refuses it too.

    R2, R14, R15 and the kill switch's denominator would change part-way through
    the day, and a per-session float would be undefined for the losing streak.
    """
    path = make_ledger(tmp_path)
    code, text = run_cli(tmp_path, "add", "135.82", now=MONDAY_MIDDAY)
    assert code == 1 and "regular session is open" in text, text
    assert table_rows(path) == [], "a mid-session command wrote a row"

    code, text = run_cli(tmp_path, "add", "135.82", now=MONDAY_MIDDAY, env={})
    assert code == 1
    stamped = CapitalEvent(
        event_key="m:0", batch_key="m", kind="deposit", amount_cents=100,
        effective_date="2026-10-05",
        recorded_at=MONDAY_MIDDAY.astimezone(dt.UTC).isoformat())
    assert "inside a regular session" in (why_invalid(stamped) or "")
    # Between sessions the same command is accepted.
    code, text = run_cli(tmp_path, "add", "135.82", now=MONDAY_PREOPEN)
    assert code == 0, text
    assert [r[1:] for r in table_rows(path)] == [("deposit", 13582, "2026-10-05")]


def test_a_naive_timestamp_was_read_as_utc():
    """A naive stamp is an error, never a default-to-UTC (CLAUDE.md section 1)."""
    naive = dt.datetime(2026, 10, 4, 12, 0)
    with pytest.raises(ValueError):
        next_session_date(naive)
    with pytest.raises(ValueError):
        in_regular_session(naive)
    event = CapitalEvent(
        event_key="n:0", batch_key="n", kind="deposit", amount_cents=100,
        effective_date="2026-10-05", recorded_at=naive.isoformat())
    assert "no timezone" in (why_invalid(event) or "")
    assert event.instant is None and event.effective_day is None


def test_a_calendar_that_disagreed_with_the_stored_date_deleted_the_cash(tmp_path):
    """Red team (low): `effective_date` is derived, so it must not be a validity test.

    A stored date that differs from the calendar's must not delete the cash
    effect: the row is applied on its kind, amount and stamp, the calendar's date
    attributes the float, and the disagreement is a warning.
    """
    from tbot.storage.capital import date_disagreement
    from tbot.storage.trades import rebuild_portfolio

    wrong_date = CapitalEvent(
        event_key="w:0", batch_key="w", kind="deposit", amount_cents=10000,
        effective_date="2026-10-12",
        recorded_at=et(2026, 10, 4, 12, 0).astimezone(dt.UTC).isoformat())
    assert why_invalid(wrong_date) is None
    assert "2026-10-05" in (date_disagreement(wrong_date) or "")
    conn = sqlite3.connect(make_ledger(tmp_path, fixture=False))
    pf = rebuild_portfolio(conn, 1000.0, fills=[], capital_events=[wrong_date])
    assert pf.cash == pytest.approx(1100.0)
    assert pf.book.capital[0].effective_date == D(2026, 10, 5), (
        "the float is attributed to the calendar's date, not the stored one")
