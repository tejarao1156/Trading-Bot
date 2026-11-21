"""GA-B1 / M-4 (P21 wave 2, 21 Nov 2026): 364 of 364 cycles drew routine notes red.

``Engine.tick`` has one list to record on (``CycleResult.errors``), so the notes the engine's own
producers write on EVERY healthy cycle land beside real faults. ``ROUTINE_CYCLE_NOTES`` (and its
twin ``web.api.NORMAL_CYCLE_NOTES``) say which are routine; they listed three stems and missed the
rest, so the log carried about 364 ``cycle error:`` lines a day and the cycle table drew every cycle
red: "red that fires on purpose is red the operator stops reading".

The texts below are read from the PRODUCING code with ``ast`` and not typed here (the 20 Nov lesson:
a test that matches text another module writes takes that text from the producer). A producer that
changes its wording stops being found, and the test fails instead of the stem going stale.
The engine half is tested here; the ``web/api.py`` half is hunk H7 and its tests are in
``tests/test_p21w2_hunks_h7.py`` (red until the integrator applies it).
"""
from __future__ import annotations

import ast
from functools import cache
from pathlib import Path

import pytest

import tbot
from tbot.engine import ROUTINE_CYCLE_NOTES, _is_routine_cycle_note

SRC = Path(tbot.__file__).resolve().parent
REAL_KEY = "2026-11-20T10:31:00-05:00|call"   # MacdRsiDecision.signal_key: bar open (ET) | side
APP = SRC / "app.py"
ENGINE = SRC / "engine.py"
MARKETVIEW = SRC / "compute" / "marketview.py"
OPENING_DRIVE = SRC / "shadow_learning" / "compute" / "opening_drive.py"


@cache
def _tree(path: Path) -> ast.Module:
    return ast.parse(path.read_text(), filename=str(path))


def _hole_name(node: ast.AST) -> str | None:
    """``key`` for ``{key}`` and ``side`` for ``{decision.side}``."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def _render(node: ast.AST, holes: dict[str, str] | None = None) -> str | None:
    """The text a string literal or f-string produces, with a placeholder for each ``{...}``.

    ``holes`` maps a bare name used in a ``{name}`` to a marker, so the caller can substitute a
    producer's own text there. ``None`` for anything that is not a string expression."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        parts = []
        for v in node.values:
            if isinstance(v, ast.Constant):
                parts.append(str(v.value))
            elif isinstance(v, ast.FormattedValue) and holes and _hole_name(v.value) in holes:
                parts.append(holes[_hole_name(v.value)])
            else:
                parts.append("X")
        return "".join(parts)
    return None


def _function(path: Path, name: str) -> ast.FunctionDef:
    return next(n for n in ast.walk(_tree(path))
                if isinstance(n, ast.FunctionDef) and n.name == name)


def _strings_containing(path: Path, phrase: str) -> list[str]:
    """Every string (constant or rendered f-string) in the file that contains ``phrase``."""
    tree = _tree(path)
    # The pieces of an f-string are visited on their own by `ast.walk`; they are not notes.
    pieces = {id(v) for n in ast.walk(tree) if isinstance(n, ast.JoinedStr) for v in n.values}
    out = []
    for n in ast.walk(tree):
        if id(n) in pieces:
            continue
        text = _render(n)
        if text is not None and phrase in text:
            out.append(text)
    return out


def _proposer_notes(func_name: str) -> list[str]:
    """Every note one app proposer files through its nested ``say``, as the cycle's error list
    receives it: the sink's own prefix plus each ``say(...)`` argument the function calls."""
    func = _function(APP, func_name)
    say_def = next(n for n in ast.walk(func) if isinstance(n, ast.FunctionDef) and n.name == "say")
    sink = next(c.args[0] for c in ast.walk(say_def)
                if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute)
                and c.func.attr == "append")
    # A real key and side, so the sample has the colons the live note has (the key is an ISO stamp).
    template = _render(sink, holes={"text": "\0", "key": REAL_KEY, "side": "call"})
    assert template and "\0" in template, template
    texts = []
    for c in ast.walk(func):
        if isinstance(c, ast.Call) and isinstance(c.func, ast.Name) and c.func.id == "say":
            text = _render(c.args[0])
            assert text is not None, ast.dump(c)
            texts.append(template.replace("\0", text))
    return sorted(set(texts))


def test_the_notes_are_read_from_the_producers():
    """The harness itself: it found every shape each proposer writes (a guard on the guard)."""
    long_term = _proposer_notes("_long_term_intents")
    macd = _proposer_notes("_macd_rsi_intents")
    assert len(long_term) >= 4, long_term
    assert len(macd) >= 3, macd
    assert all(n.startswith("long_term: ") for n in long_term)
    assert all(n.startswith(f"macd_rsi: call signal {REAL_KEY}: ") for n in macd), macd


@pytest.mark.parametrize("producer", ["_long_term_intents", "_macd_rsi_intents"])
def test_a_normal_cycle_note_was_drawn_red_app_proposers(producer):
    """Every ``say(...)`` of the two proposers is a routine, every-cycle account of why nothing was
    ordered (or what was proposed). None is a fault, so none may count as an error."""
    drawn_red = [n for n in _proposer_notes(producer) if not _is_routine_cycle_note(n)]
    assert not drawn_red, drawn_red


@pytest.mark.parametrize("path,phrase", [
    (MARKETVIEW, "no news cluster above the"),
    (MARKETVIEW, "expiries read cheap only because of"),
    (OPENING_DRIVE, "the drive goes ahead"),
])
def test_a_normal_cycle_note_was_drawn_red_view_and_drive_notes(path, phrase):
    """The two ``build_view`` notes and the chart gate's note, each rendered from its producer."""
    found = _strings_containing(path, phrase)
    assert found, f"{path.name} no longer writes {phrase!r}: the producer's wording moved"
    drawn_red = [t for t in found if not _is_routine_cycle_note(t)]
    assert not drawn_red, drawn_red


def test_the_stems_are_substrings_not_prefixes():
    """The engine's predicate is a substring match (a stage may prefix a note); the new stems must
    keep that property, so a prefixed note is still routine."""
    assert _is_routine_cycle_note("stage x: long_term: no order, TSLA...")
    assert not _is_routine_cycle_note("")


# ---------------------------------------------------------------- a real fault stays red
def _real_fault_notes() -> list[str]:
    notes = []
    # Strings the engine's and the app's own producers write when something is WRONG.
    for path, phrase in [
        (ENGINE, "no chain snapshot this cycle"),
        (ENGINE, "HELD READ FAILED"),
        (ENGINE, "HELD READ:"),
        (ENGINE, "the entry filled nothing"),
        (APP, "signal desk crashed"),
    ]:
        found = _strings_containing(path, phrase)
        assert found, f"{path.name} no longer writes {phrase!r}"
        notes.extend(found)
    # The two proposers' own exception notes: f"<name>: {type(exc).__name__}: {exc}".
    for prefix in ("long_term: ", "macd_rsi: "):
        found = [n for n in ast.walk(_tree(APP))
                 if isinstance(n, ast.JoinedStr) and _render(n) == f"{prefix}X: X"]
        assert found, f"app.py no longer writes {prefix!r}<ExceptionName>: ..."
        notes.append(_render(found[0]))
    return notes


def test_a_real_fault_stayed_red_in_the_engine_list():
    """``no chain snapshot this cycle``, ``HELD READ``, ``the entry filled nothing``, the desk's
    ``crashed`` and a proposer's own exception note are all still errors."""
    notes = _real_fault_notes()
    assert len(notes) >= 7, notes
    counted_routine = [n for n in notes if _is_routine_cycle_note(n)]
    assert not counted_routine, counted_routine


def test_the_macd_rsi_exception_note_stayed_an_error_beside_its_routine_notes():
    """The reason the MACD/RSI shapes are a PATTERN and not a substring: ``macd_rsi: <Exception>:
    ...`` is a fault and shares the prefix of the routine ``macd_rsi: <side> signal <key>: ...``."""
    assert not _is_routine_cycle_note("macd_rsi: ZeroDivisionError: division by zero")
    assert not _is_routine_cycle_note("macd_rsi: ValueError: bad signal x: no order, y")
    assert _is_routine_cycle_note(f"macd_rsi: call signal {REAL_KEY}: not ordered, fires cap")
    assert _is_routine_cycle_note(f"macd_rsi: put signal {REAL_KEY}: no order, no contract")
    assert _is_routine_cycle_note(
        f"macd_rsi: call signal {REAL_KEY}: proposed TSLA261218C00400000 at $9.65")
    # An exception whose message happens to look like a signal note is still a fault.
    assert not _is_routine_cycle_note(f"macd_rsi: ValueError: signal {REAL_KEY}: no order, x")


def test_the_engine_list_still_holds_its_three_older_stems():
    for stem in ("inside the session-end flatten window", "signal desk: ", "signal desk (paper-only"):
        assert stem in ROUTINE_CYCLE_NOTES
