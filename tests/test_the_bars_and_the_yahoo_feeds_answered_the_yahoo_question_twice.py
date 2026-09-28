"""B0: the Yahoo permission is decided once, not asked again per feed.

`_yahoo_allowed()` reads `TBOT_ALLOW_YAHOO` from the environment. Before this
fix, three `SourceSpec`s -- the two Yahoo news feeds and the Yahoo chain --
each called it independently at import time. All three happened to agree only
because nothing changes the environment between the three calls in one
import; nothing in the language guarantees that. A later edit to any one of
the three call sites (or a caller that reads the environment differently, the
way `app.py`'s `bars_allowed` does today) could put the news feeds and the
option chain out of sync on what is supposed to be a single operator
decision.

`YAHOO_ALLOWED` is computed once at import, and every Yahoo-gated spec reads
that frozen value instead of asking the question again. A plain runtime
equality check (`spec.enabled == sources.YAHOO_ALLOWED`) would not catch a
regression here: re-inlining `_yahoo_allowed()` on one spec still reads the
same unchanged environment variable in the same import and produces the same
boolean, so the values would still compare equal. This test instead reads the
source itself: the defect is a `SourceSpec(...)` call whose `enabled=`
keyword is a call to `_yahoo_allowed()` again rather than a reference to the
frozen `YAHOO_ALLOWED` name.
"""

from __future__ import annotations

import ast
import inspect

from tbot.data import sources

# `yahoo_chain` left this set when the Yahoo chain spec was deleted (WO-B).
_KNOWN_YAHOO_SPECS = frozenset({"yahoo_finance", "yahoo_topstories"})


def _source_spec_calls(tree: ast.Module) -> list[ast.Call]:
    return [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "SourceSpec"
    ]


def _spec_name(call: ast.Call) -> str | None:
    if call.args and isinstance(call.args[0], ast.Constant):
        return call.args[0].value
    for kw in call.keywords:
        if kw.arg == "name" and isinstance(kw.value, ast.Constant):
            return kw.value.value
    return None


def _enabled_expr(call: ast.Call) -> ast.expr | None:
    for kw in call.keywords:
        if kw.arg == "enabled":
            return kw.value
    return None


def test_the_bars_and_the_yahoo_feeds_answered_the_yahoo_question_twice() -> None:
    tree = ast.parse(inspect.getsource(sources))
    yahoo_calls = {
        name: _enabled_expr(call)
        for call in _source_spec_calls(tree)
        if (name := _spec_name(call)) is not None and "yahoo" in name
    }

    # Pin the set itself: if a fourth Yahoo spec appears, it must be reviewed
    # here too, not silently skipped by this test.
    assert set(yahoo_calls) == _KNOWN_YAHOO_SPECS, sorted(yahoo_calls)

    for name, enabled in yahoo_calls.items():
        assert enabled is not None, f"{name} has no enabled= keyword"
        assert isinstance(enabled, ast.Name) and enabled.id == "YAHOO_ALLOWED", (
            f"{name}'s enabled= must read the frozen sources.YAHOO_ALLOWED "
            "-- computed once at import -- instead of calling "
            "_yahoo_allowed() again on its own, which is what regressed here"
        )

    # The frozen constant exists, is a bool, and every Yahoo spec's runtime
    # value agrees with it (necessary, though not sufficient on its own --
    # see the module docstring for why the AST check above is load-bearing).
    assert isinstance(sources.YAHOO_ALLOWED, bool)
    for spec in sources.NEWS_SOURCES:
        if spec.name in _KNOWN_YAHOO_SPECS:
            assert spec.enabled == sources.YAHOO_ALLOWED
