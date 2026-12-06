"""Build group DATA-HOUSEKEEPING, item 5 (LOG-CYCLE-ERRORS): a routine note is not a cycle error.

``run_once`` logged every entry of ``CycleResult.errors`` as ``WARNING cycle error: ...``. The
engine puts routine, every-cycle notes on that same list (``engine.ROUTINE_CYCLE_NOTES``:
"signal desk: ... no view", the session-end flatten window), because ``tick`` has one list to
record on. Measured on the live log: 19,342 ``cycle error`` lines, 2,630 of them the routine
"signal desk: ... no view" note. A warning that fires on every healthy cycle teaches the
operator to stop reading warnings; the real ones (``CALENDAR_STALE`` 845 lines, ``ingest over
budget``) were buried.

The notes the engine itself names as routine are logged at DEBUG; everything else is a WARNING
exactly as before. The classification is the engine's own list, imported, not a second copy.

Moved by GA-B1 (21 Nov 2026, M-4): the engine's list also holds the stems the producers write
every healthy cycle (``no news cluster above the``, the two ``build_view`` and chart-gate notes, the
``long_term:`` account of each cycle) and a PATTERN for the MACD/RSI account of each signal
(``engine.ROUTINE_CYCLE_PATTERNS``). The wording "no news cluster above the 40% floor, ..." used to
be a WARNING here on purpose and is now routine; ``tests/test_a_normal_cycle_note_was_drawn_red.py``
reads each producer's text with ``ast``. The twin list in ``web/api.py`` is hunk H7.
"""
from __future__ import annotations

import logging

import pytest
from postmortem_wiring_support import make_app
from premarket_wiring_support import Records

import tbot.app as tbot_app
from tbot.engine import ROUTINE_CYCLE_NOTES, _is_routine_cycle_note
from tests.test_a_normal_cycle_note_was_drawn_red import _proposer_notes

AT = tbot_app.dt.datetime(2026, 9, 29, 14, 0, tzinfo=tbot_app.dt.UTC)

ROUTINE = [
    "signal desk: 5 signals read, no view this cycle",
    "signal desk (paper-only): MACD long read, not traded",
    "inside the session-end flatten window; no new positions",
    # GA-B1 (21 Nov 2026): moved here from REAL, and the two proposers' own accounts, taken from
    # their producers.
    "no news cluster above the 40% floor, no thesis this cycle",
    *_proposer_notes("_long_term_intents"),
    *_proposer_notes("_macd_rsi_intents"),
]
REAL = [
    "CALENDAR_STALE: the deliveries calendar has not been confirmed since 2026-09-20",
    "ingest over budget: the chain took 12.3s against a 9.0s budget",
    "signal desk crashed: ZeroDivisionError",
    "chain fetch failed unexpectedly: RuntimeError",
    "macd_rsi: ZeroDivisionError: division by zero",
    "long_term: RuntimeError: boom",
]


@pytest.fixture()
def app(tmp_path):
    a = make_app(tmp_path)
    yield a
    a.close()


def _cycle_with(app, errors: list[str]):
    """The real ``run_once``, its tick adding ``errors`` to the cycle the way the engine's own
    stages do. Returns the log records the cycle made on the ``tbot`` logger."""
    real_tick = app.engine.tick

    def tick(at):
        result = real_tick(at)
        result.errors.extend(errors)
        return result

    app.engine.tick = tick
    with Records() as logs:
        app.run_once(AT)
    return [r for r in logs.items if r.getMessage().startswith("cycle error: ")]


def test_the_routine_notes_are_the_engines_own_list_and_not_empty():
    """The patterns used below come from the engine, so a note the engine stops calling routine
    stops being hidden here without any edit to this file."""
    assert ROUTINE_CYCLE_NOTES and all(isinstance(p, str) and p for p in ROUTINE_CYCLE_NOTES)
    for note in ROUTINE:
        assert _is_routine_cycle_note(note), note
    for note in REAL:
        assert not _is_routine_cycle_note(note), note


def test_a_routine_cycle_note_was_logged_as_a_cycle_error(app):
    """Every routine note is logged at DEBUG, in the same words, and none is a WARNING."""
    lines = _cycle_with(app, ROUTINE)

    by_text = {r.getMessage().removeprefix("cycle error: "): r.levelno for r in lines}
    for note in ROUTINE:
        assert by_text.get(note) == logging.DEBUG, (note, by_text.get(note))


def test_a_routine_note_that_began_after_a_prefix_was_logged_as_a_cycle_error(app):
    """The engine's own predicate (``engine._is_routine_cycle_note``, which decides whether
    ``errors N`` lights in ``summary()``) is a SUBSTRING match, so a routine pattern that sits
    after a stage's prefix is routine to the engine. The log must say the same, entry for entry:
    matching only at the start of the entry would warn on a note the engine itself calls routine,
    and the two classifications would drift apart."""
    prefixed = [
        "stage signals: signal desk: 5 signals read, no view this cycle",
        "exits held: inside the session-end flatten window; no new positions",
    ]
    for note in prefixed:
        assert not any(note.startswith(p) for p in ROUTINE_CYCLE_NOTES), note
        assert _is_routine_cycle_note(note), note

    lines = _cycle_with(app, prefixed)

    by_text = {r.getMessage().removeprefix("cycle error: "): r.levelno for r in lines}
    for note in prefixed:
        assert by_text.get(note) == logging.DEBUG, (note, by_text.get(note))


def test_a_real_cycle_error_was_logged_below_a_warning(app):
    """The other direction: the engine's real errors, and the one wording that is routine in
    spirit but not on the engine's list, are WARNINGs exactly as before."""
    lines = _cycle_with(app, REAL)

    by_text = {r.getMessage().removeprefix("cycle error: "): r.levelno for r in lines}
    for note in REAL:
        assert by_text.get(note) == logging.WARNING, (note, by_text.get(note))


def test_a_mixed_cycle_kept_the_order_and_the_count_of_its_errors(app):
    """Nothing is dropped: every entry of the cycle's errors is logged once, in order, at one
    level or the other."""
    mixed = [REAL[0], ROUTINE[0], REAL[1], ROUTINE[2], REAL[3]]
    real_tick = app.engine.tick
    seen: dict = {}

    def tick(at):
        result = real_tick(at)
        seen["before"] = list(result.errors)
        result.errors.extend(mixed)
        return result

    app.engine.tick = tick
    with Records() as logs:
        app.run_once(AT)
    logged = [r.getMessage().removeprefix("cycle error: ") for r in logs.items
              if r.getMessage().startswith("cycle error: ")]

    assert logged == seen["before"] + mixed


def test_the_cycle_error_logging_took_a_second_copy_of_the_routine_list(app, monkeypatch):
    """The classification is the engine's list, read through the one name ``app`` imports it
    as: replace that list and the cycle's logging follows it. A copy of the engine's wording
    inside ``run_once`` would keep hiding 'signal desk' and would not hide the new pattern."""
    import tbot.engine as engine

    # Since GA-B1 (21 Nov 2026) `app` imports the engine's predicate, which reads both lists
    # (substrings and patterns) from the engine's own module, so one replaced list is followed.
    assert tbot_app._is_routine_cycle_note is engine._is_routine_cycle_note
    monkeypatch.setattr(engine, "ROUTINE_CYCLE_NOTES", ("a note nobody wrote yet",))
    monkeypatch.setattr(engine, "ROUTINE_CYCLE_PATTERNS", ())

    lines = _cycle_with(app, ["a note nobody wrote yet, at all", ROUTINE[0]])

    by_text = {r.getMessage().removeprefix("cycle error: "): r.levelno for r in lines}
    assert by_text["a note nobody wrote yet, at all"] == logging.DEBUG
    assert by_text[ROUTINE[0]] == logging.WARNING
