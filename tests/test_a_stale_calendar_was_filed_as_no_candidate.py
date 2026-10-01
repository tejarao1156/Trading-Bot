"""CAL-51: a stale calendar was filed as "nothing worth buying".

``Engine.tick`` appends ``"deliveries calendar: CALENDAR_STALE: ..."`` and
``"macro calendar: CALENDAR_STALE: ..."`` to ``CycleResult.errors`` when a
hand-written calendar stops covering the present. They refuse no order, but
``app._refusal_code`` had no branch for them and filed each one as
``NO_CANDIDATE``, the code that means the universe held nothing worth buying.
From Fri 2 Oct 09:01 ET, when the unconfirmed Q3 deliveries entry lapses, that
is about 1,440 mislabelled rows a day.

The fix is the label only: no trading behaviour changes.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path

import pytest

from tbot.app import _refusal_code

DELIVERIES = ("deliveries calendar: CALENDAR_STALE: the scheduled-events "
              "calendar's last trusted date is 2026-10-01")
MACRO = "macro calendar: CALENDAR_STALE: the macro schedule ends 2026-12-16"


@pytest.mark.parametrize("err", [DELIVERIES, MACRO])
def test_a_stale_calendar_was_filed_as_no_candidate(err):
    assert _refusal_code(err) == "CALENDAR_STALE", (
        f"{err!r} is a hand-written list running out, not an empty universe")


def test_the_calendar_code_is_matched_on_the_engines_own_opening():
    """A sentence that merely mentions a calendar stays where it was."""
    assert _refusal_code("no candidate survived the calendar") == "NO_CANDIDATE"
    assert _refusal_code("the deliveries calendar looked fine") == "NO_CANDIDATE"


def test_the_engines_real_calendar_lines_reach_the_new_code():
    """Built from the coverage functions the engine calls, in the engine's own
    format (``f"{name} calendar: {coverage.gap}"``, engine.py), on a date past
    both real calendars, rather than from strings typed into this test."""
    from tbot.data.events import (
        MACRO_SCHEDULE,
        TSLA_SCHEDULE,
        deliveries_coverage,
        macro_schedule_coverage,
    )
    from tbot.market_calendar import ET

    after = max(e.when for e in (*TSLA_SCHEDULE, *MACRO_SCHEDULE)
                ) + dt.timedelta(days=400)
    after = after.astimezone(ET)
    lines = []
    for name, coverage in (("deliveries", deliveries_coverage(after)),
                           ("macro", macro_schedule_coverage(after))):
        assert not coverage.covered, f"{name} still covers {after}"
        lines.append(f"{name} calendar: {coverage.gap}")
    assert [_refusal_code(line) for line in lines] == ["CALENDAR_STALE"] * 2


def test_the_prefix_is_the_one_the_engine_appends():
    """If the engine renames its opening, this fails rather than the mapping
    silently going back to NO_CANDIDATE."""
    src = (Path(__file__).resolve().parent.parent / "src" / "tbot"
           / "engine.py").read_text()
    assert 'f"{calendar_name} calendar: {coverage.gap}"' in src
