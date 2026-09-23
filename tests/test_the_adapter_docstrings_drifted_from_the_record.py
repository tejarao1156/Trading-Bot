"""The Webull adapter's docstrings drifted from what has been measured.

Operators read these as evidence, and two of them had stopped being true:

* ``_HEALTH_DETAIL_CHARS``'s docstring sat under ``_BALANCE_REFRESH_S``'s,
  attached to nothing, so the constant it explained had no explanation where a
  reader -- or an IDE -- looks for one.
* The module docstring listed "Three gaps" over five bullets, one of which
  still said **"No order has ever been placed through this adapter"** while
  ``tests/test_unsettled_ghost_clears.py`` records live FILLED and CANCELLED
  orders read back from the venue on 2026-09-22, and ``app.py`` records six
  TSLA calls bought at Webull on 2026-09-21.

A stale comment asserting a feature is unproven invites an operator to believe
the first live order is still ahead of them.
"""
import ast
import inspect
from itertools import pairwise

import tbot.broker.webull as webull


def _module_body() -> list[ast.stmt]:
    return ast.parse(inspect.getsource(webull)).body


def test_a_constant_docstring_was_orphaned_under_the_wrong_constant():
    """Every bare string after the module docstring documents an assignment."""
    body = _module_body()
    orphans = []
    for before, stmt in pairwise(body):
        is_string = (isinstance(stmt, ast.Expr)
                     and isinstance(stmt.value, ast.Constant)
                     and isinstance(stmt.value.value, str))
        if is_string and not isinstance(before, (ast.Assign, ast.AnnAssign)):
            orphans.append((stmt.lineno, stmt.value.value.strip().splitlines()[0]))
    assert not orphans, f"docstrings attached to nothing: {orphans}"


def test_the_health_detail_limit_is_explained_where_it_is_defined():
    body = _module_body()
    for stmt, doc in pairwise(body):
        if (isinstance(stmt, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == "_HEALTH_DETAIL_CHARS"
                        for t in stmt.targets)):
            assert isinstance(doc, ast.Expr) and "liveness failure" in str(
                doc.value.value), "the limit's docstring is not under it"
            return
    raise AssertionError("_HEALTH_DETAIL_CHARS is not defined")


def test_the_adapter_docstring_still_said_no_order_had_ever_been_placed():
    doc = webull.__doc__ or ""
    assert "No order has ever been placed through this adapter" not in doc, (
        "live orders have been placed and read back through this adapter")
    assert "Three gaps" not in doc, "the gap count disagreed with the list"
