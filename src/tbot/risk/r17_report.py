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
"""
from __future__ import annotations

import datetime as dt
import logging
from collections.abc import Mapping
from typing import Any

from tbot.config import R17_ROLLBACK
from tbot.data.events import (
    SAME_DAY_AUTHORISED_THROUGH,
    earnings_blackout_mode,
    earnings_coverage,
    same_day_cutoff,
)
from tbot.market_calendar import ET, session_for
from tbot.storage.config_sync import value_sources

log = logging.getLogger(__name__)

__all__ = ["KEY", "earnings_blackout_reading", "full_blackout_reason", "report_earnings_blackout"]

KEY = "earnings_blackout_mode"


def _stamp(moment: dt.datetime) -> str:
    return moment.astimezone(ET).strftime("%a %d %b %Y %H:%M ET")


def full_blackout_reason(event: Any) -> str:
    """Why ``same_day_cutoff`` gave ``event`` no cut-off, so the full blackout applies. Text only.

    Said in the order ``same_day_cutoff`` decides in, so the reason named is the one that
    function actually applied: not an earnings report; dated after the one report the allowance
    was approved for (``SAME_DAY_AUTHORISED_THROUGH``); landing inside its own day's session.
    It was one sentence, "This report is not after the close", and it was wrong for the 27 Jan
    2027 report: 16:05 ET is after the close, and the cause is the allowance that ended on
    22 Oct 2026 (RULES-1, 20 Nov 2026). ``tests/test_the_r17_text_named_the_wrong_reason_for_the_
    full_blackout.py`` checks each reason against ``same_day_cutoff`` itself. No rule reads this.
    """
    local = event.when.astimezone(ET)
    if event.kind != "earnings":
        return ("Same-day mode lifts the blackout for earnings reports only, so the full "
                "blackout applies to this event")
    if local.date() > SAME_DAY_AUTHORISED_THROUGH:
        return (f"The same-day allowance was approved for one earlier report and ended on "
                f"{SAME_DAY_AUTHORISED_THROUGH:%a %d %b %Y}; this report is dated "
                f"{local:%a %d %b %Y} and gets the full blackout until the operator renews it")
    session = session_for(local.date())
    if session is not None and event.when < session.close:
        return (f"This report lands at {local:%H:%M} ET, inside that day's session (it closes "
                f"at {session.close.astimezone(ET):%H:%M} ET), so the full blackout applies to it")
    return "No same-day cut-off can be named for this report, so the full blackout applies to it"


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
        cutoff = same_day_cutoff(event) if event is not None else None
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
            text = ("SAME-DAY. Inside the earnings window R17 allows a new position, except on "
                    "the report day from 14:00 ET until the report. The session-end flatten "
                    "closes every lot the same day (15:40 ET; 15:30 ET on the two days before a "
                    "release), so the contract's life through the report is not the position's. "
                    f"{event_text}. {cut}. Deliveries and macro windows are unchanged. This is "
                    "the operator's decision for the paper account, NOT a measured edge: the "
                    "repository measured buying premium into a report at -11% (t=19.55). "
                    f"To go back: set {KEY} {R17_ROLLBACK[KEY]} and restart")
        else:
            text = (f"FULL. R17 refuses every new position inside the earnings window, as it "
                    f"did before 19 Oct 2026. {event_text}. The paper default is same_day; a "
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
