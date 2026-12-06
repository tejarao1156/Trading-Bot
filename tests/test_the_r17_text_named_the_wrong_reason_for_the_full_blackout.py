"""R17's boot line and Switches text named the wrong reason for the full blackout (RULES-1).

Live, 20 Nov 2026, in the boot log at 06:00:30 and 21:33:38 ET and in the `/api/switches` row
for the R17 switch: "Next earnings event: Q4 2026 earnings, Wed 27 Jan 2027 16:05 ET ... This
report is not after the close, so the full blackout applies to it." A 16:05 report IS after the
16:00 close. The real cause was the one-report allowance of 19 Oct 2026, which ended on 22 Oct
2026: a report dated after that day got no cut-off from `same_day_cutoff`. So an operator read
"SAME-DAY ... allows a new position" over a mode that had no effect on the next report, and a
reason that was false.

**Changed 21 Nov 2026 (R17-EVERY-REPORT).** The operator renewed the allowance for every report
("anyway we look at all the values right it shouldnt stop trading it have to trade whateevr it
is", 19:47:11 ET). The end date is gone, so the 27 Jan 2027 report now HAS a cut-off and the
boot line says it. What these tests keep: each full-blackout reason is given only where
`same_day_cutoff` really returns `None` (not an earnings report; inside the session), and the
false reason is never in the text. The text itself follows the rule: `tests/test_r17_texts_follow_
the_rule.py`.
"""
from __future__ import annotations

import datetime as dt

from test_r17_same_day_config import KEY, reading

from tbot.config import DEFAULTS, load_config
from tbot.data import events as events_module
from tbot.data.events import (
    TSLA_SCHEDULE,
    ScheduledEvent,
    same_day_cutoff,
)
from tbot.market_calendar import ET
from tbot.risk.r17_report import earnings_blackout_reading, full_blackout_reason

WRONG = "not after the close"


def _next_report(now: dt.datetime) -> ScheduledEvent:
    return next(e for e in TSLA_SCHEDULE if e.kind == "earnings" and e.when > now)


def test_the_r17_text_named_the_wrong_reason_for_the_full_blackout():
    """The 27 Jan 2027 report, 16:05 ET: after the close. It had no cut-off only because the
    allowance had ended; with it renewed it has one, and the text says that and not the old reason."""
    now = dt.datetime(2026, 11, 23, 10, 0, tzinfo=ET)
    event = _next_report(now)
    assert event.when.astimezone(ET) == dt.datetime(2027, 1, 27, 16, 5, tzinfo=ET)
    assert same_day_cutoff(event) == dt.datetime(2027, 1, 27, 14, 0, tzinfo=ET), (
        "the premise: the renewed allowance gives this report its cut-off")

    r = reading(now=now)

    assert r["mode"] == "same_day" and r["cutoff"] == "2027-01-27T14:00:00-05:00"
    assert WRONG not in r["text"], "the false reason is still in the text"
    assert "ended" not in r["text"] and "full blackout applies" not in r["text"]
    assert "New positions stop at Wed 27 Jan 2027 14:00 ET" in r["text"]
    assert "Wed 27 Jan 2027 16:05 ET" in r["text"]


def test_a_report_inside_the_session_was_called_after_the_close(monkeypatch):
    """A 10:00 ET report on a day the allowance still covered: it lands inside the session, so
    the cut-off function returns None for that reason and not for the other."""
    inside = ScheduledEvent("Q3 2026 earnings (moved)",
                            dt.datetime(2026, 10, 21, 10, 0, tzinfo=ET), "earnings",
                            source="a test calendar", confirmed=True)
    monkeypatch.setattr(events_module, "TSLA_SCHEDULE", [inside])
    assert same_day_cutoff(inside) is None

    r = reading(now=dt.datetime(2026, 10, 19, 20, 0, tzinfo=ET))

    assert WRONG not in r["text"]
    assert full_blackout_reason(inside) in r["text"]
    assert "inside that day's session" in r["text"]
    assert "ended" not in r["text"], "no allowance has an end date any more"


def test_the_reasons_follow_the_order_same_day_cutoff_decides_in():
    inside = ScheduledEvent("later", dt.datetime(2027, 1, 27, 10, 0, tzinfo=ET), "earnings",
                            source="a test", confirmed=True)
    other = ScheduledEvent("delivery", dt.datetime(2026, 10, 21, 16, 5, tzinfo=ET), "deliveries",
                           source="a test", confirmed=True)
    # A 2027 report inside its own session: no cut-off, and the reason is the session. (Until 21
    # Nov 2026 the date was checked first and the reason was "the allowance ended".)
    assert same_day_cutoff(inside) is None
    assert "inside that day's session" in full_blackout_reason(inside)
    assert "ended" not in full_blackout_reason(inside)
    # Not an earnings report at all.
    assert same_day_cutoff(other) is None
    assert "earnings reports only" in full_blackout_reason(other)


def test_a_report_with_a_cutoff_still_names_it():
    """Unchanged: the Q3 report (21 Oct 2026, 16:05) has its 14:00 cut-off."""
    r = reading()
    assert r["cutoff"] == "2026-10-21T14:00:00-04:00"
    assert "New positions stop at Wed 21 Oct 2026 14:00 ET" in r["text"]


def test_a_blind_calendar_was_told_the_report_is_not_after_the_close():
    """With no event named, the old text still said "This report is not after the close"."""
    r = reading(now=dt.datetime(2027, 2, 3, 11, 0, tzinfo=ET))
    assert r["next_event"] is None
    assert WRONG not in r["text"]
    assert "cannot name the next event" in r["text"]


def test_the_full_mode_text_is_unchanged():
    full = load_config(env={}) | {KEY: "full"}
    r = earnings_blackout_reading(full, DEFAULTS, {KEY: "full"}, {},
                                  now=dt.datetime(2026, 11, 23, 10, 0, tzinfo=ET))
    assert r["text"].startswith("FULL. R17 refuses every new position")
    assert WRONG not in r["text"]
