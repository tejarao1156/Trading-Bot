"""`tbot.shadow_learning.learning.shadow_auto_promotion` must never apply to `long_term` (CLAUDE.md section
5, SHADOW-AUTO-PROMOTE, 9 Nov 2026).

`long_term` is the one strategy that places real paper orders; every other strategy this
mechanism may touch is shadow-only. Checked structurally, in the pattern
``tests/test_parameter_tuner_cannot_reach_the_live_desk.py`` and
``tests/test_model_proposed_books_cannot_reach_the_live_desk.py`` already use -- by reading
imports, not by trusting a docstring -- but in the OPPOSITE direction from those two files'
own checks. Those ask "does anything in the live order path import the new module" (so an
unvetted proposal can never influence a real decision); this module's own danger runs the
other way -- it is itself allowed to write a settings row, so the property that matters here
is "does the new module import, even transitively, anything under `long_term`'s own order
path", never "does `long_term` import this module" (nothing in the live order path imports
this module either, which the first two tests below also check, for completeness, mirroring
the existing pattern exactly).
"""
from __future__ import annotations

import ast
import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "tbot"

NEW_MODULE = "tbot.shadow_learning.learning.shadow_auto_promotion"

# The real/paper order path -- mirrors the other "cannot reach the live desk" tests exactly.
LIVE_ORDER_PATH = (
    "tbot.engine", "tbot.risk", "tbot.paper_trading.risk", "tbot.broker", "tbot.capital", "tbot.money",
    "tbot.paper_trading.compute.long_term", "tbot.compute.decision", "tbot.compute.money_gate",
    "tbot.shadow_learning.compute.signal_desk", "tbot.shadow_learning.compute.opening_drive", "tbot.shadow_learning.compute.macd_rsi",
    "tbot.compute.contract_selection",  # the drive's contract pick, shared (11 Nov 2026)
)

# `long_term`'s own order path specifically -- the ONE thing this module must never reach,
# by any number of import hops, because this module (unlike parameter_tuner/
# parameter_candidates) IS allowed to write a live settings row for every OTHER strategy.
LONG_TERM_PATH = (
    "tbot.paper_trading.compute.long_term", "tbot.paper_trading.risk.long_term_exits", "tbot.paper_trading.storage.long_term_log",
    "tbot.paper_trading.web.long_term_view",
)


def _module_name(path: pathlib.Path) -> str:
    parts = list(path.relative_to(SRC.parent).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _under(name: str, prefix: str) -> bool:
    return name == prefix or name.startswith(prefix + ".")


def _imports(path: pathlib.Path) -> list[tuple[str, int]]:
    out: list[tuple[str, int]] = []
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            out.extend((alias.name, node.lineno) for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            out.append((node.module, node.lineno))
    return out


def _sources():
    for path in sorted(SRC.rglob("*.py")):
        yield _module_name(path), path


def _graph() -> dict[str, set[str]]:
    return {name: {m for m, _ in _imports(path) if m.startswith("tbot")}
           for name, path in _sources()}


def _reaches(graph: dict[str, set[str]], start: str, target_prefixes: tuple[str, ...]) -> list[str]:
    """A path (list of module names) from `start` to any module under one of
    `target_prefixes`, or `[]` if none exists."""
    seen: set[str] = set()
    stack: list[list[str]] = [[start]]
    while stack:
        path = stack.pop()
        cur = path[-1]
        if cur in seen:
            continue
        seen.add(cur)
        for nxt in graph.get(cur, ()):
            if any(_under(nxt, p) for p in target_prefixes):
                return [*path, nxt]
            stack.append([*path, nxt])
    return []


def test_the_new_module_exists_and_is_under_tbot_shadow_learning():
    path = SRC / "shadow_learning" / "learning" / "shadow_auto_promotion.py"
    assert path.exists(), f"{NEW_MODULE} is not where this test expects it"


# ----------------------------------------------- long_term must never be reachable from here


def test_shadow_auto_promotion_does_not_directly_import_anything_under_long_term():
    path = SRC / "shadow_learning" / "learning" / "shadow_auto_promotion.py"
    offenders = [f"{NEW_MODULE}:{line} imports {module}"
                for module, line in _imports(path)
                if any(_under(module, p) for p in LONG_TERM_PATH)]
    assert not offenders, "\n".join(offenders)


def test_shadow_auto_promotion_does_not_transitively_reach_long_term():
    """The transitive closure, not just the direct one -- a module one hop away (something
    this module imports, which itself imports a `long_term` module) would be the same defect
    wearing an extra layer of indirection. This is the exact property the module's own
    docstring claims for every one of its imports; this test is what makes that claim
    checked, not merely asserted."""
    graph = _graph()
    path = _reaches(graph, NEW_MODULE, LONG_TERM_PATH)
    assert not path, (
        f"{NEW_MODULE} transitively reaches long_term's own order path via: "
        f"{' -> '.join(path)}")


@pytest.mark.parametrize("prefix", LONG_TERM_PATH)
def test_each_long_term_module_is_individually_unreachable(prefix):
    graph = _graph()
    path = _reaches(graph, NEW_MODULE, (prefix,))
    assert not path, f"{NEW_MODULE} reaches {prefix} via: {' -> '.join(path)}"


# -------------------------------------------------- the live/paper order path, for completeness


def test_no_live_order_module_imports_shadow_auto_promotion_directly():
    offenders = []
    for name, path in _sources():
        if not any(_under(name, prefix) for prefix in LIVE_ORDER_PATH):
            continue
        for module, line in _imports(path):
            if module == NEW_MODULE or _under(module, NEW_MODULE):
                offenders.append(f"{name}:{line} imports {module}")
    assert not offenders, "\n".join(offenders)


def test_no_live_order_module_transitively_imports_shadow_auto_promotion():
    graph = _graph()

    def reaches(start: str, target: str) -> bool:
        seen: set[str] = set()
        stack = [start]
        while stack:
            cur = stack.pop()
            if cur in seen:
                continue
            seen.add(cur)
            for nxt in graph.get(cur, ()):
                if nxt == target or _under(nxt, target):
                    return True
                stack.append(nxt)
        return False

    offenders = [name for name, _ in _sources()
                if any(_under(name, p) for p in LIVE_ORDER_PATH)
                and reaches(name, NEW_MODULE)]
    assert not offenders, offenders


# ------------------------------------------------------------ the runtime strategy-name filter


def test_shadow_strategies_excludes_long_term_by_name():
    from tbot.shadow_learning.learning import shadow_auto_promotion as sap

    assert "long_term" not in sap.SHADOW_STRATEGIES


def test_the_runtime_assertion_trips_if_long_term_is_ever_asked_for(tmp_path):
    """Belt and braces, over `SHADOW_STRATEGIES` itself (module docstring, "the long_term
    exclusion", point 2): even if a future edit widened the evaluation loop by mistake, a
    direct call asking this module to apply a `long_term` key must still refuse loudly
    rather than silently. `evaluate_candidates` itself never iterates into `long_term` (the
    outer loop is bounded by `SHADOW_STRATEGIES`), so this calls the one place the guard
    lives directly -- confirming the guard EXISTS and fires, not merely that the normal path
    around it is safe (that is what the other tests in this file already prove)."""
    import datetime as dt

    # `long_term` is reachable only by monkeypatching `SHADOW_STRATEGIES` itself -- the
    # normal call surface cannot reach it (the other tests prove that); this proves the
    # SECOND, independent check still catches it if the first one is ever bypassed.
    import tbot.shadow_learning.learning.shadow_auto_promotion as mod
    from tbot.market_calendar import ET
    from tbot.shadow_learning.learning.shadow_auto_promotion import evaluate_candidates
    from tbot.storage.db import connect, migrate

    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    try:
        conn.execute(
            "INSERT INTO strategy_parameter_proposal (strategy, key, current_value, "
            "proposed_value, measured_target, independent_n, status, reason, proposed_at, "
            "recorded_at) VALUES (?, ?, ?, ?, ?, ?, 'proposed', NULL, ?, ?)",
            ("long_term", "long_term_target_dte", 28.0, 21.0, 21.0, 25,
             dt.datetime(2026, 11, 2, 9, 46, tzinfo=ET).isoformat(),
             dt.datetime.now(dt.UTC).isoformat()))
        conn.commit()
        for i in range(10):
            start = dt.datetime(2026, 11, 2, 9, 46, tzinfo=ET) + dt.timedelta(hours=2 * i)
            conn.execute(
                "INSERT INTO strategy_parameter_candidate (strategy, key, proposed_value, "
                "cycle_at, market_date, occ_symbol, direction, entry_price, quantity, "
                "status, resolution, pnl_dollars, resolved_at, recorded_at) VALUES "
                "('long_term', 'long_term_target_dte', 21.0, ?, ?, 'TSLA261106C00400000', "
                "'up', 2.00, 1, 'resolved', 'WIN', 50.0, ?, ?)",
                (start.isoformat(), start.date().isoformat(),
                 (start + dt.timedelta(minutes=30)).isoformat(),
                 dt.datetime.now(dt.UTC).isoformat()))
        conn.commit()

        saved = mod.SHADOW_STRATEGIES
        mod.SHADOW_STRATEGIES = frozenset({"long_term"})
        try:
            with pytest.raises(AssertionError, match="long_term"):
                evaluate_candidates(
                    conn, {"long_term_target_dte": 28.0}, now=dt.datetime(
                        2026, 11, 2, 16, 1, tzinfo=ET),
                    apply_row=lambda *a: (_ for _ in ()).throw(
                        AssertionError("must never be called")))
        finally:
            mod.SHADOW_STRATEGIES = saved
    finally:
        conn.close()
