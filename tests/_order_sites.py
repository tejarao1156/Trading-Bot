"""G0a of the 5 Dec 2026 removal (plan R-F (1)): the order sites of ``app.py`` and ``engine.py`` as a SITE pin, in one place.

THE MISTAKE. About 20 kept tests pinned the text counts ``broker.submit(`` 0 and ``OrderIntent(`` 4 in ``src/tbot/app.py`` (and 3 and 2 in ``engine.py``). The removal
deletes three of the four ``OrderIntent(`` sites of ``app.py`` (the drive's, MACD/RSI's and the untagged news path's), in three groups, so each group would have
edited every one of those files, and an edit that lowers a count to the new value removes the "no new order site" check with no warning. The pin is now a SITE pin
that holds on every tree of the removal and on the rollback tree:

* ``app.py`` holds no ``broker.submit(`` (a text count, word for word as before);
* ``_long_term_intents`` holds exactly one ``OrderIntent(`` call;
* ``_opening_drive_intents``, ``_macd_rsi_intents`` and ``propose`` (the nested function of ``_make_proposer`` that holds the news site) hold at most one each
  (the base count: they may be removed, none may gain a site);
* no other function of ``app.py`` holds one, and neither does module-level code (the scan walks nested functions too: it names the innermost function);
* ``engine.py`` stays at ``broker.submit(`` 3 and ``OrderIntent(`` 2 as TEXT counts (the 2 includes a docstring; module-level code is outside the per-function scan
  of ``app.py``).

``assert_order_sites(engine_text, app_text)`` is the whole check. ``order_sites(app_text)`` gives the per-function count of ``OrderIntent(`` calls, for a test that
wants the figure. It is a support file of G0 and stays in its G0 form on the rollback tree.
"""
from __future__ import annotations

import ast

LONG_TERM_SITE = "_long_term_intents"
OPTIONAL_SITES = ("_opening_drive_intents", "_macd_rsi_intents", "propose")
ENGINE_TEXT_COUNTS = {"broker.submit(": 3, "OrderIntent(": 2}


def order_sites(app_text: str) -> dict[str, int]:
    """The number of ``OrderIntent(`` calls of ``app.py`` for each innermost function (``""`` for module-level code)."""
    found: dict[str, int] = {}

    def walk(node: ast.AST, scope: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                walk(child, child.name)
                continue
            if isinstance(child, ast.Call):
                func = child.func
                name = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else None
                if name == "OrderIntent":
                    found[scope] = found.get(scope, 0) + 1
            walk(child, scope)

    walk(ast.parse(app_text), "")
    return found


def assert_order_sites(engine_text: str, app_text: str) -> None:
    """The site pin above. Fails with the named function when ``app.py`` gains a site, loses ``long_term``'s, or gains a ``broker.submit(``."""
    assert app_text.count("broker.submit(") == 0, "app.py holds a broker.submit( (the order path is engine.py's)"
    sites = order_sites(app_text)
    assert sites.get(LONG_TERM_SITE, 0) == 1, f"{LONG_TERM_SITE} must hold exactly one OrderIntent( call, it holds {sites.get(LONG_TERM_SITE, 0)}"
    for name, count in sites.items():
        if name == LONG_TERM_SITE:
            continue
        assert name in OPTIONAL_SITES, f"a new order site: OrderIntent( in {name or 'module-level code'} ({count})"
        assert count <= 1, f"{name} holds {count} OrderIntent( calls, it may hold at most one"
    for needle, expected in ENGINE_TEXT_COUNTS.items():
        assert engine_text.count(needle) == expected, f"engine.py holds {engine_text.count(needle)} of {needle!r}, expected {expected}"
