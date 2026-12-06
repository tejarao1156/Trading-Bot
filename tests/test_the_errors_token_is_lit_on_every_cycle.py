"""Regression for PREMORTEM-2026-09-23.raw.md #12 / OPEN-2026-09-27 index 32.

``CycleResult.summary()`` used to append ``errors {len(self.errors)}`` off the
raw list, counting routine notes -- "inside the session-end flatten window;
no new positions" fires on every one of the last twenty minutes of every
session, and the two "signal desk" readings fire every cycle the live desk is
armed -- exactly like a genuine exception. ``/api/cycles`` already tells
these apart via ``NORMAL_CYCLE_NOTES`` (tbot.web.api) so the dashboard does
not paint a healthy afternoon red, but the log line an operator actually
greps did not, so the last hour of every session (and every cycle the signal
desk publishes a reading) carried an ``errors N`` token that meant nothing.
Measured live: 60 of 60 recent cycles carried the token, 16 of them with
``errors: []`` underneath.

The fix makes ``summary()`` count only the errors that are not one of the
engine's own known-routine notes, so the token disappears from a cycle that
did nothing but decline to open in the flatten window or publish a signal
desk reading, and still fires -- with the right count -- when something real
went wrong alongside a routine note.
"""
import datetime as dt

from tbot.engine import ROUTINE_CYCLE_NOTES, CycleResult
from tbot.market_calendar import ET
from tbot.ops.health import Level
from tbot.web.api import NORMAL_CYCLE_NOTES

AT = dt.datetime(2026, 9, 23, 15, 45, tzinfo=ET)

FLATTEN_NOTE = "inside the session-end flatten window; no new positions"
SIGNAL_DESK_NOTE = "signal desk: TSLA reads bullish 0.62, below the acting bar"
SIGNAL_DESK_PAPER_NOTE = "signal desk (paper-only mode): TSLA reads bearish 0.55"


def _result(errors: list[str]) -> CycleResult:
    return CycleResult(at=AT, level=Level.L4_FULL, market_open=True, errors=errors)


def test_the_errors_token_is_lit_on_every_cycle() -> None:
    """A cycle whose only 'error' is the routine flatten-window note must not
    light the 'errors' token -- that note fires on every cycle of the last
    twenty minutes of every session, by design, and is not a fault."""
    summary = _result([FLATTEN_NOTE]).summary()
    assert "errors" not in summary, summary


def test_the_errors_token_is_lit_on_every_cycle_signal_desk_reading() -> None:
    """Same mistake, the other routine note: a live signal desk reading fires
    every armed cycle and is not a fault either, paper-only wording included."""
    summary = _result([SIGNAL_DESK_NOTE]).summary()
    assert "errors" not in summary, summary
    summary = _result([SIGNAL_DESK_PAPER_NOTE]).summary()
    assert "errors" not in summary, summary


def test_the_errors_token_is_lit_on_every_cycle_still_counts_real_faults() -> None:
    """The safe direction: a genuine error beside a routine note still lights
    the token, and is counted on its own -- the routine note never hides it,
    and never inflates its count either."""
    summary = _result([FLATTEN_NOTE, "chain: RuntimeError: boom"]).summary()
    assert "errors 1" in summary, summary


def test_the_errors_token_is_lit_on_every_cycle_two_real_faults() -> None:
    """Two genuine errors beside two routine notes still count as two, not
    four -- the routine notes are excluded, not merely deduplicated."""
    summary = _result([
        FLATTEN_NOTE,
        SIGNAL_DESK_NOTE,
        "chain: RuntimeError: boom",
        "news: RuntimeError: boom",
    ]).summary()
    assert "errors 2" in summary, summary


def test_the_errors_token_is_lit_on_every_cycle_stays_in_sync_with_the_api() -> None:
    """``ROUTINE_CYCLE_NOTES`` (this module) and ``NORMAL_CYCLE_NOTES``
    (tbot.web.api) classify the identical list for two different readers --
    the log line here, ``/api/cycles`` there -- and cannot share one import
    without a circular dependency (api.py imports CycleResult from here). If
    they drift, the log line and the dashboard disagree about which cycles are
    routine, silently. Guarded by test rather than memory, like
    ``test_the_protective_config_key_never_drifts_from_the_adapter``."""
    # M-4 (GA-B1, 21 Nov 2026): the patterns are part of the list. Imported here and not at the top
    # so that a page that has not been given its half yet fails this one test, not the whole file.
    from tbot.engine import ROUTINE_CYCLE_PATTERNS
    from tbot.web.api import NORMAL_CYCLE_PATTERNS

    assert ROUTINE_CYCLE_NOTES == NORMAL_CYCLE_NOTES
    assert ROUTINE_CYCLE_PATTERNS == NORMAL_CYCLE_PATTERNS
