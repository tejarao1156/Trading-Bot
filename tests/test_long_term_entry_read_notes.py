"""LONG-TERM-ENTRY-READ (wave 3, plan row 16): the texts the entry read and its re-send write on a cycle.

The 21 Nov lesson (GA-B1, ``tests/test_a_normal_cycle_note_was_drawn_red.py``): a routine note that is not in
``ROUTINE_CYCLE_NOTES`` is drawn red and counted in ``errors N`` on every cycle that carries it. Row 16 adds four
routine texts and ONE fault text. The stems are read off the PRODUCING code with ``ast``, never typed here, so a
producer that changes its wording stops being found and the test fails instead of the stem going stale.

The ``web/api.py`` half (the same four stems in ``NORMAL_CYCLE_NOTES`` and the five mode tables) is a hunk for the
integrator (``hunks/H-M3-row16-entry-read-api.patch``); its tests are in ``tests/test_p21w2_hunks_h7.py``,
``tests/test_the_errors_token_is_lit_on_every_cycle.py`` and ``tests/test_p21w2_switch_string_modes.py``, which go red
until that hunk is applied (a stated, expected red).
"""
from __future__ import annotations

import ast
from functools import cache
from pathlib import Path

import pytest

import tbot
from tbot.app import _refusal_code
from tbot.engine import ROUTINE_CYCLE_NOTES, _is_routine_cycle_note

SRC = Path(tbot.__file__).resolve().parent
ENGINE = SRC / "engine.py"
INDEX = SRC / "web" / "static" / "index.html"

STEMS = (
    "long_term: entry read gave nothing, priced off the chain row",
    "long_term: refused on the fresh quote",
    "long_term: re-send after a cancel with no fill",
    "long_term: re-send not sent",
)
FAULT = "ENTRY READ FAILED"
STUCK_EXIT_STEMS = ("EXIT NOT FILLING", "EXIT NOT SENT", "HELD READ FAILED", "HELD READ")


@cache
def _tree() -> ast.Module:
    return ast.parse(ENGINE.read_text(), filename=str(ENGINE))


def _render(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        out = []
        for part in node.values:
            if isinstance(part, ast.Constant):
                out.append(str(part.value))
            else:
                out.append("X")
        return "".join(out)
    return None


def _listing_ids() -> set[int]:
    """The nodes of the ``ROUTINE_CYCLE_NOTES`` tuple itself: the LIST of stems is not a producer of them."""
    skip: set[int] = set()
    for node in ast.walk(_tree()):
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "ROUTINE_CYCLE_NOTES"
                                                for t in node.targets):
            skip |= {id(n) for n in ast.walk(node)}
    return skip


def _producers(prefix: str) -> list[str]:
    """Every string in engine.py that STARTS with ``prefix``, as the producer renders it (``X`` for a hole)."""
    tree = _tree()
    pieces = {id(v) for n in ast.walk(tree) if isinstance(n, ast.JoinedStr) for v in n.values}
    pieces |= _listing_ids()
    found = []
    for node in ast.walk(tree):
        if id(node) in pieces:
            continue
        text = _render(node)
        if text is not None and text.startswith(prefix):
            found.append(text)
    return found


@pytest.mark.parametrize("stem", STEMS)
def test_every_row16_routine_stem_has_a_producer_and_is_listed(stem):
    texts = _producers(stem)
    assert texts, f"no code in engine.py writes {stem!r}"
    assert stem in ROUTINE_CYCLE_NOTES, f"{stem!r} is written every cycle it applies and is not routine"
    for text in texts:
        assert _is_routine_cycle_note(text), text


def test_a_row16_routine_note_was_drawn_red():
    """The four stems are the ONLY routine texts the feature writes: a fifth that nobody listed would count in
    ``errors N`` on every cycle."""
    tree = _tree()
    pieces = {id(v) for n in ast.walk(tree) if isinstance(n, ast.JoinedStr) for v in n.values}
    pieces |= _listing_ids()
    seen = set()
    for node in ast.walk(tree):
        if id(node) in pieces:
            continue
        text = _render(node)
        if text and text.startswith("long_term: ") and any(w in text for w in ("entry read", "re-send", "fresh quote")):
            seen.add(text)
    for text in seen:
        assert _is_routine_cycle_note(text), f"engine.py writes {text!r} and it is not a routine note"
        assert any(text.startswith(stem) for stem in STEMS), f"{text!r} is not one of the four stems"


def test_the_entry_read_fault_is_not_routine_and_is_a_stage_error():
    texts = _producers(FAULT)
    assert texts, "no code writes the fault text"
    for text in texts:
        assert text.startswith("ENTRY READ FAILED: ")
        assert not _is_routine_cycle_note(text), "a fault in our own code must be drawn red"
        assert _refusal_code(text) == "STAGE_ERROR", _refusal_code(text)
    assert FAULT not in " ".join(ROUTINE_CYCLE_NOTES)


def test_a_row16_text_was_filed_under_a_code_it_is_not():
    """No row-16 text may contain words that ``_refusal_code`` files elsewhere: ``forbids opening`` (LEVEL_SHUT),
    ``the entry filled nothing`` (ENTRY_NOT_FILLED: a re-send's refusal is not an unfilled first entry), and none may
    start the way a stuck exit starts (the page's ``STUCK_EXIT_FINDINGS`` matches ``stem + ':'`` at the START)."""
    for stem in (*STEMS, FAULT):
        for text in _producers(stem):
            assert "forbids opening" not in text and "the entry filled nothing" not in text, text
            for stuck in STUCK_EXIT_STEMS:
                assert not text.startswith(stuck + ":"), text
            assert _refusal_code(text) in {"NO_CANDIDATE", "STAGE_ERROR"}, (text, _refusal_code(text))


def test_a_row16_why_text_was_filed_as_an_unfilled_entry():
    """The reasons the engine gives (``_resend_not_sent(..., why)``, the read's ``why``) are read off the code as
    well: none contains the phrase that files a note under ENTRY_NOT_FILLED or LEVEL_SHUT."""
    tree = _tree()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "attr", None) == "_resend_not_sent":
            for arg in node.args[2:]:
                text = _render(arg)
                if text is not None:
                    assert "the entry filled nothing" not in text and "forbids opening" not in text, text


def test_the_page_stuck_exit_stems_still_do_not_match_a_row16_text():
    """``index.html`` draws ``STUCK_EXIT_FINDINGS`` stems at the START of a cycle error with a colon. The feature
    adds none (the page is not edited), and every text it writes starts with ``long_term:`` or ``ENTRY READ``."""
    html = INDEX.read_text()
    assert "const STUCK_EXIT_FINDINGS=[" in html
    for stem in STUCK_EXIT_STEMS:
        assert f'stem:"{stem}"' in html
    for text in (*(t for stem in STEMS for t in _producers(stem)), *_producers(FAULT)):
        assert not any(text.startswith(f"{stem}:") for stem in STUCK_EXIT_STEMS), text
