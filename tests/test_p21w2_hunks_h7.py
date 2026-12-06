"""Hunk H7 (text for the integrator; RED until ``hunks/H7-api-normal-cycle-notes.patch`` is applied).

GA-B1 / M-4: the engine's list of routine cycle notes grew (``engine.ROUTINE_CYCLE_NOTES`` and the new
``ROUTINE_CYCLE_PATTERNS``). Its twin in ``src/tbot/web/api.py`` (``NORMAL_CYCLE_NOTES`` and a new
``NORMAL_CYCLE_PATTERNS``, which ``_is_normal_cycle_note`` reads) paints the cycle table, so until it
says the same thing the dashboard still draws every healthy cycle red. The two lists must stay
identical (``tests/test_the_errors_token_is_lit_on_every_cycle.py``).

The patch is ``hunks/H7-api-normal-cycle-notes.patch`` (``git apply --check`` passes on the group's head).
Run after it: this file, ``tests/test_the_errors_token_is_lit_on_every_cycle.py``,
``tests/test_a_routine_cycle_note_was_logged_as_a_cycle_error.py`` and ``tests/test_web.py``.

The texts are the producers' own (read with ``ast`` by ``tests/test_a_normal_cycle_note_was_drawn_red.py``).
Side effect to tell the board owner: the routine notes stop being logged as ``cycle error:`` (about 364
lines a day), so any monitor that counts those lines moves.
"""
import pytest

from tbot.engine import ROUTINE_CYCLE_NOTES, ROUTINE_CYCLE_PATTERNS
from tbot.web import api
from tests.test_a_normal_cycle_note_was_drawn_red import (
    APP,
    ENGINE,
    MARKETVIEW,
    OPENING_DRIVE,
    REAL_KEY,
    _proposer_notes,
    _real_fault_notes,
    _strings_containing,
)


def _is_normal(note: str) -> bool:
    return api._is_normal_cycle_note(note)


def test_the_two_note_lists_were_edited_one_at_a_time():
    """The engine list and the page list are the same tuple, stems and patterns, in the same order."""
    assert api.NORMAL_CYCLE_NOTES == ROUTINE_CYCLE_NOTES
    assert api.NORMAL_CYCLE_PATTERNS == ROUTINE_CYCLE_PATTERNS


@pytest.mark.parametrize("producer", ["_long_term_intents", "_macd_rsi_intents"])
def test_a_normal_cycle_note_was_drawn_red(producer):
    """The page's classifier on every note the two proposers write on a healthy cycle."""
    assert APP.exists()
    drawn_red = [n for n in _proposer_notes(producer) if not _is_normal(n)]
    assert not drawn_red, drawn_red


@pytest.mark.parametrize("path,phrase", [
    (MARKETVIEW, "no news cluster above the"),
    (MARKETVIEW, "expiries read cheap only because of"),
    (OPENING_DRIVE, "would have vetoed this"),
])
def test_a_normal_cycle_note_was_drawn_red_view_and_drive_notes(path, phrase):
    found = _strings_containing(path, phrase)
    assert found, f"{path.name} no longer writes {phrase!r}"
    assert not [t for t in found if not _is_normal(t)], found


def test_a_real_fault_stayed_red_in_both_lists():
    """The page paints a real fault red exactly as the engine counts it as an error."""
    assert ENGINE.exists()
    notes = _real_fault_notes()
    for note in notes:
        assert not _is_normal(note), note
    assert not _is_normal(f"macd_rsi: ValueError: signal {REAL_KEY}: no order, x")


def test_the_api_cycles_endpoint_split_the_new_notes(snapshot):
    """Served: the notes land in ``notes`` and the exception stays in ``errors``."""
    import datetime as dt

    from fastapi.testclient import TestClient

    from tbot.engine import CycleResult
    from tbot.market_calendar import ET
    from tbot.ops.health import Level
    from tbot.web.api import DashboardState, create_app

    state = DashboardState(config={"symbol": "TSLA", "capital": 5000.0, "dry_run": True},
                           snapshot=snapshot)
    routine = [*_proposer_notes("_macd_rsi_intents"), *_proposer_notes("_long_term_intents")]
    faults = ["macd_rsi: ZeroDivisionError: division by zero", "long_term: RuntimeError: boom"]
    state.record_cycle(CycleResult(at=dt.datetime(2026, 11, 20, 10, 31, tzinfo=ET),
                                   level=Level.L4_FULL, market_open=True,
                                   errors=[*routine, *faults]))
    row = TestClient(create_app(state)).get("/api/cycles").json()[0]
    assert row["errors"] == faults
    assert row["notes"] == routine
