"""What R17's earnings blackout is, said out loud: at every boot and on the Switches page.

R17-SAME-DAY (19 Oct 2026). One reading, two readers. The boot logs it
(:func:`report_earnings_blackout`, called once from ``tbot.app.build``) and the dashboard's
``/api/switches`` row for the R17 switch serves the same text
(:func:`earnings_blackout_reading`), so the line an operator reads in the log and the line the
page shows cannot differ.

It names four things, because a mode nobody can see is a mode nobody can check:

* the EFFECTIVE mode, from the one reader (``tbot.data.events.earnings_blackout_mode``), not
  from the key as written;
* where the value came from (default, environment, settings row), and -- when a source asked for
  something the prod profile replaced -- that it was replaced, never shown as obeyed;
* the next earnings event, with whether Tesla confirmed it;
* the cut-off after which a same-day position is refused, in Eastern time.

It never raises. A reading that cannot be built says so and trading is unaffected.

**The words follow the rule (R17-EVERY-REPORT, 21 Nov 2026).** Three texts said the allowance "ended
with the report of 22 Oct 2026" or covers "the one authorised report": a typed date in a sentence.
Every sentence that describes the allowance is now built here, from the function R17 asks
(:func:`tbot.data.events.same_day_cutoff`) and from the constants the rule is made of
(``SAME_DAY_ENTRY_CUTOFF``, ``ExitRules``, ``PRE_RELEASE_DAYS``): :func:`next_report_sentence` for
the next report, :func:`same_day_scope_words` and :data:`SAME_DAY_SCOPE` for the generic lines.
``tests/test_r17_texts_follow_the_rule.py`` changes the rule under the text and demands that the
text change with it.
"""
from __future__ import annotations

import datetime as dt
import logging
from collections.abc import Mapping
from typing import Any

from tbot.config import R17_ROLLBACK
from tbot.data.events import (
    SAME_DAY_ENTRY_CUTOFF,
    earnings_blackout_mode,
    earnings_coverage,
    same_day_cutoff,
)
from tbot.market_calendar import ET, session_for
from tbot.risk.exits import PRE_RELEASE_DAYS, ExitRules
from tbot.storage.config_sync import value_sources

log = logging.getLogger(__name__)

__all__ = ["KEY", "SAME_DAY_SCOPE", "earnings_blackout_reading", "full_blackout_reason",
           "next_report_sentence", "report_earnings_blackout", "same_day_scope_words"]

KEY = "earnings_blackout_mode"

SAME_DAY_SCOPE = "every Tesla earnings report that lands at or after the close of its own day"
"""Which reports the same-day allowance covers, as the pages and the boot line say it. It is a claim
about ``same_day_cutoff``, and a sweep in ``tests/test_r17_texts_follow_the_rule.py`` checks it
against that function over nine years of dates: a later change of the rule (a date limit, a
confirmed-only test) fails the sweep until this phrase moves with it."""


def _now() -> dt.datetime:
    """The clock the next report is read against. A function so a test can hold it still."""
    return dt.datetime.now(dt.UTC)


def _stamp(moment: dt.datetime) -> str:
    return moment.astimezone(ET).strftime("%a %d %b %Y %H:%M ET")


def full_blackout_reason(event: Any) -> str:
    """Why ``same_day_cutoff`` gave ``event`` no cut-off, so the full blackout applies. Text only.

    Said in the order ``same_day_cutoff`` decides in, so the reason named is the one that
    function actually applied: not an earnings report; landing inside its own day's session.
    (A third reason, "dated after the one report the allowance was approved for", ended on 21 Nov
    2026 with the allowance's end date: R17-EVERY-REPORT.) It was one sentence, "This report is
    not after the close", and it was wrong for a 16:05 ET report (RULES-1, 20 Nov 2026).
    ``tests/test_the_r17_text_named_the_wrong_reason_for_the_full_blackout.py`` checks each reason
    against ``same_day_cutoff`` itself. No rule reads this.
    """
    local = event.when.astimezone(ET)
    if event.kind != "earnings":
        return ("Same-day mode lifts the blackout for earnings reports only, so the full "
                "blackout applies to this event")
    session = session_for(local.date())
    if session is not None and event.when < session.close:
        return (f"This report lands at {local:%H:%M} ET, inside that day's session (it closes "
                f"at {session.close.astimezone(ET):%H:%M} ET), so the full blackout applies to it")
    return "No same-day cut-off can be named for this report, so the full blackout applies to it"


def _clock(minutes_before_close: float) -> str:
    """``HH:MM`` of a full 16:00 day's flatten ``minutes_before_close`` before the bell. Text for
    the operator only: the rule reads the exchange calendar (a half day closes at 13:00)."""
    return (dt.datetime(2000, 1, 1, 16, 0) - dt.timedelta(minutes=minutes_before_close)
            ).strftime("%H:%M")


def same_day_scope_words(rules: ExitRules | None = None) -> str:
    """What the same-day allowance covers and what makes it same-day, in short sentences.

    Every clock in it is read from the rule's own constants and never typed: the cut-off from
    ``SAME_DAY_ENTRY_CUTOFF``, the flatten from ``ExitRules`` (``close_before_end_min`` and
    ``pre_release_extra_flatten_min``) and the days of the early flatten from ``PRE_RELEASE_DAYS``.
    The early flatten covers the report day itself when the report lands after the close
    (``tbot.risk.exits.event_aware_rules``), which the typed sentence it replaces left out.

    Simplified Technical English (the operator's standing rule for a text meant for people): one
    topic to a sentence, at most 25 words, no semicolon. ``tests/test_r17_texts_follow_the_rule.py``
    holds the limit, because the MACD/RSI switch text carries these sentences and has its own."""
    rules = rules or ExitRules()
    normal = _clock(rules.close_before_end_min)
    early = _clock(rules.close_before_end_min + rules.pre_release_extra_flatten_min)
    cut = SAME_DAY_ENTRY_CUTOFF.strftime("%H:%M")
    return (f"In same-day mode, R17 allows a same-day entry for {SAME_DAY_SCOPE}. "
            "A report inside the session keeps the full blackout. "
            f"On the report day, R17 refuses a new position from {cut} ET until the report. "
            "The session-end flatten tries to sell every lot the same day. "
            f"It starts at {normal} ET on a full day. "
            f"It starts at {early} ET within {max(PRE_RELEASE_DAYS)} calendar days before a "
            "release and on the day of an after-the-close release. "
            "So the contract's life through the report is not the position's life.")


def next_report_sentence(*, now: dt.datetime | None = None) -> str:
    """What R17 does about the NEXT earnings report, read from the rule.

    It names the row, its date and whether Tesla confirmed it, then either the cut-off that
    ``same_day_cutoff`` returns for it or the reason it returns none. A calendar that cannot answer
    is said as that. Nothing in it is typed: change the rule and the sentence changes. Never
    raises."""
    try:
        when = now if now is not None else _now()
        coverage = earnings_coverage(when, quiet=True)
        event = coverage.event
        if event is None:
            return ("The earnings calendar cannot name the next report, so R17 refuses every "
                    "new position")
        confirmed = "confirmed by Tesla" if event.confirmed else "NOT confirmed by Tesla"
        head = f"The next report is {event.name}, {_stamp(event.when)} ({confirmed})"
        cutoff = same_day_cutoff(event)
        if cutoff is not None:
            sentence = (f"{head}. In same-day mode R17 refuses new positions from {_stamp(cutoff)} "
                        "until the report")
            if not event.confirmed:
                # A guessed date is a cliff: the calendar cannot answer once a guess has passed.
                sentence += (". If nobody confirms that date, R17 refuses every new position "
                             "once the date has passed")
            return sentence
        return f"{head}. {full_blackout_reason(event)}"
    except Exception as exc:                                  # a sentence never raises
        log.exception("could not read the next earnings report; trading is unaffected")
        return f"the next earnings report could not be read ({type(exc).__name__})"


def _asked(config: Mapping[str, Any], built_in: Mapping[str, Any], rows: Mapping[str, Any],
           env: Mapping[str, str] | None, source: str) -> Any:
    """What the winning source asked for, before the profile's pin was applied."""
    if source == "environment":
        return str((env or {}).get(f"TBOT_{KEY.upper()}", "")).strip().lower()
    if source.startswith("settings row"):
        return rows.get(KEY)
    return built_in.get(KEY)


def earnings_blackout_reading(config: Mapping[str, Any], built_in: Mapping[str, Any],
                              rows: Mapping[str, Any] | None, env: Mapping[str, str] | None, *,
                              now: dt.datetime | None = None) -> dict[str, Any]:
    """The mode, its source, the next earnings event and the cut-off, as data and as a sentence.

    ``config`` is the configuration the process runs with; ``built_in``, ``rows`` and ``env`` are
    what it was merged from (the same three the other boot lines take). ``now`` is the clock the
    next event is read against, UTC-aware by default. Never raises.
    """
    try:
        rows = rows or {}
        mode = earnings_blackout_mode(config)
        source = value_sources((KEY,), built_in, rows, env=env)[KEY]
        asked = _asked(config, built_in, rows, env, source)
        notes: list[str] = []
        if asked is not None and asked != config.get(KEY):
            notes.append(f"asked {asked!r}, pinned to {config.get(KEY)!r} by the "
                         f"{config.get('profile', '?')} profile")
        elif mode != config.get(KEY):
            notes.append(f"the reader runs {mode!r} for the value {config.get(KEY)!r}")
        when = now if now is not None else dt.datetime.now(dt.UTC)
        coverage = earnings_coverage(when, quiet=True)
        event = coverage.event
        # A cut-off is named only in the mode that has one: a prod profile (or a `full` row) reads
        # `full`, which refuses the whole window, so it has none to offer.
        cutoff = same_day_cutoff(event) if (event is not None and mode == "same_day") else None
        if event is None:
            event_text = (f"The earnings calendar cannot name the next event ({coverage.gap}), "
                          f"so R17 refuses every new position")
        else:
            confirmed = "confirmed by Tesla" if event.confirmed else "NOT confirmed by Tesla"
            event_text = f"Next earnings event: {event.name}, {_stamp(event.when)} ({confirmed})"
            window_start, window_end = event.window()
            event_text += (f". Its window runs from {_stamp(window_start)} to "
                           f"{_stamp(window_end)}")
        if mode == "same_day":
            if cutoff is not None:
                cut = f"New positions stop at {_stamp(cutoff)} and stay refused until the report"
            elif event is not None:
                cut = full_blackout_reason(event)
            else:
                cut = "With no event named there is no same-day cut-off to state"
            text = (f"SAME-DAY. {same_day_scope_words()} "
                    f"{event_text}. {cut}. Deliveries and macro windows are unchanged. This is "
                    "the operator's decision for the paper account, NOT a measured edge: the "
                    "repository measured buying premium into a report at -11% (t=19.55). "
                    f"To go back: set {KEY} {R17_ROLLBACK[KEY]} and restart")
        else:
            text = (f"FULL. R17 refuses every new position inside the earnings window, as it "
                    f"did before the same-day mode existed. {event_text}. The paper default is "
                    f"same_day; a "
                    f"prod profile, real-money credentials or a row of {R17_ROLLBACK[KEY]!r} "
                    f"keep it full")
        return {"mode": mode, "key": KEY, "value": config.get(KEY), "source": source,
                "notes": notes, "text": text,
                "next_event": (None if event is None else {
                    "name": event.name, "when": event.when.astimezone(ET).isoformat(),
                    "confirmed": bool(event.confirmed)}),
                "cutoff": None if cutoff is None else cutoff.astimezone(ET).isoformat()}
    except Exception as exc:                                  # a reading never raises
        log.exception("could not read R17's earnings blackout mode; trading is unaffected")
        return {"mode": None, "key": KEY, "source": "unknown", "notes": [],
                "text": f"the R17 earnings blackout mode could not be read ({type(exc).__name__})",
                "next_event": None, "cutoff": None}


def report_earnings_blackout(config: Mapping[str, Any], built_in: Mapping[str, Any],
                             rows: Mapping[str, Any] | None, env: Mapping[str, str] | None, *,
                             now: dt.datetime | None = None) -> dict[str, Any]:
    """Log the reading at every boot: INFO for the full blackout, WARNING for the open window.

    The open window is the one that can lose money, so it is the one that is said at WARNING.
    A source the prod profile overruled is said at WARNING too. Returns the reading.
    """
    reading = earnings_blackout_reading(config, built_in, rows, env, now=now)
    detail = "; ".join(reading["notes"])
    line = (f"R17 earnings blackout: {reading['text']}. Value and where it came from: "
            f"{KEY}={reading.get('value')!r} [{reading['source']}{', ' + detail if detail else ''}]")
    open_window = reading["mode"] == "same_day"
    (log.warning if (open_window or reading["notes"]) else log.info)("%s", line)
    return reading
