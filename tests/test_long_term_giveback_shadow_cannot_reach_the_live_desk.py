"""The long_term give-back SHADOW must never reach a real order or a real settings write
(CLAUDE.md section 3/4, LONG-TERM-GIVEBACK-SHADOW, 10 Nov 2026).

``tbot.paper_trading.learning.long_term_giveback_shadow`` only ever persists a ``GivebackReading`` that
``Engine._giveback_reading`` already computed for a decision already made -- it must never
be able to place, modify, or cancel an order, and must never write any settings row that
could change a real decision later. Structural, in the pattern of
``tests/test_model_proposed_nudges_cannot_reach_the_live_desk.py`` and
``tests/test_shadow_auto_promotion_cannot_reach_long_term.py``: checked by reading imports
and SQL statements, not by trusting a docstring.
"""
from __future__ import annotations

import ast
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "tbot"
MODULE_PATH = SRC / "paper_trading" / "learning" / "long_term_giveback_shadow.py"
NEW_MODULE = "tbot.paper_trading.learning.long_term_giveback_shadow"

# Anything that could place, modify, or cancel a real order, or change a live settings row.
LIVE_ORDER_OR_SETTINGS_PATH = (
    "tbot.broker", "tbot.capital", "tbot.money", "tbot.storage.config_sync",
    "tbot.storage.config_table", "tbot.risk.order", "tbot.risk.rules",
    "tbot.paper_trading.compute.long_term", "tbot.paper_trading.risk.long_term_exits", "tbot.compute.decision",
    "tbot.compute.money_gate", "tbot.shadow_learning.compute.opening_drive", "tbot.shadow_learning.compute.macd_rsi",
    "tbot.shadow_learning.compute.signal_desk", "tbot.engine",
    "tbot.compute.contract_selection",  # the drive's contract pick, shared (11 Nov 2026)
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


def _reaches(graph: dict[str, set[str]], start: str,
            target_prefixes: tuple[str, ...]) -> list[str]:
    seen: set[str] = set()
    stack: list[list[str]] = [[start]]
    while stack:
        path = stack.pop()
        node = path[-1]
        if node in seen:
            continue
        seen.add(node)
        if node != start and any(_under(node, p) for p in target_prefixes):
            return path
        for neighbour in graph.get(node, ()):
            stack.append([*path, neighbour])
    return []


def test_the_module_imports_none_of_the_live_order_or_settings_path_directly():
    """Direct imports only -- not transitive: this module legitimately imports
    ``tbot.risk.exits`` for the shared ``GivebackReading`` type, which itself (like every
    other module that touches a fee or a fill) transitively reaches ``tbot.broker`` for
    unrelated reasons. A direct import is the real signal: this module calls nothing from
    the live order/settings path itself."""
    direct = {m for m, _ in _imports(MODULE_PATH)}
    hit = [m for m in direct if any(_under(m, p) for p in LIVE_ORDER_OR_SETTINGS_PATH)]
    assert not hit, f"{NEW_MODULE} imports from the live order/settings path: {hit}"


def test_the_only_table_this_module_ever_writes_is_its_own():
    """A recorder that can write to any table but its own could silently become a second
    write path for something else (CLAUDE.md section 5, SHADOW-AUTO-PROMOTE's own worry,
    applied here even though this module has no evidence-floor or settings angle at all).

    Excludes ``ON CONFLICT ... DO UPDATE SET`` (the upsert's own clause, not a second
    ``UPDATE <table>`` statement) from the ``UPDATE`` match."""
    text = MODULE_PATH.read_text()
    inserts = set(re.findall(r"INSERT INTO\s+(\w+)", text))
    bare_updates = set(re.findall(r"(?<!DO )UPDATE\s+(\w+)\s+SET", text))
    deletes = set(re.findall(r"DELETE FROM\s+(\w+)", text))
    assert inserts | bare_updates | deletes == {"long_term_giveback_shadow"}


def test_nothing_under_long_terms_own_order_path_imports_this_module_back():
    """The reverse direction: a shadow recorder is harmless only while nothing real reads
    it back into a decision. Mirrors the forward check, run the other way."""
    graph = _graph()
    for start in ("tbot.paper_trading.compute.long_term", "tbot.paper_trading.risk.long_term_exits", "tbot.engine"):
        path = _reaches(graph, start, (NEW_MODULE,))
        assert not path, f"{start} reaches {NEW_MODULE} via: {' -> '.join(path)}"
