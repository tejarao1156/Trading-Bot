"""A non-raw docstring holding a regular expression (``\\S``) raised a SyntaxWarning at import.

M-4 (21 Nov 2026) put a ``\\S+`` in the docstring of ``engine.ROUTINE_CYCLE_PATTERNS`` without a raw
prefix. Python reads ``\\S`` in an ordinary string as an invalid escape sequence: a SyntaxWarning at every
import of the module (a SyntaxError in a later Python), and ``-W error`` turns it into a failed import. It
was found by another builder, not by a test. Every module this group changed is compiled here with
warnings recorded; none may produce a SyntaxWarning or a DeprecationWarning.
"""
import pathlib
import warnings

import pytest

import tbot

SRC = pathlib.Path(tbot.__file__).resolve().parent
OWNED = [
    "app.py", "engine.py", "risk/exits.py", "paper_trading/risk/long_term_exits.py",
    "broker/webull.py", "storage/trades.py", "learning/parameter_candidates.py",
]


@pytest.mark.parametrize("relative", OWNED)
def test_a_docstring_with_an_invalid_escape_raised_a_syntax_warning_at_import(relative):
    path = SRC / relative
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        compile(path.read_text(), str(path), "exec")
    bad = [(w.category.__name__, str(w.message), w.lineno) for w in caught
           if issubclass(w.category, (SyntaxWarning, DeprecationWarning))]
    assert not bad, f"{relative}: {bad}"
