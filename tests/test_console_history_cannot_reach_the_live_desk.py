"""``tbot.llm.console_history`` must never reach a real order or a real settings write
(CLAUDE.md section 3/4, LLM-CONSOLE-HISTORY, 15 Nov 2026).

It only ever persists a day's own ok/failed status for a gate that already ran, to its
own JSON file -- it must never be able to place, modify, or cancel an order, and must
never write any settings row that could change a real decision later. Structural, in
the pattern of ``tests/test_long_term_giveback_shadow_cannot_reach_the_live_desk.py``:
checked by reading imports, not by trusting a docstring.
"""
from __future__ import annotations

import ast
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "tbot"
MODULE_PATH = SRC / "llm" / "console_history.py"
MODULE_NAME = "tbot.llm.console_history"

LIVE_ORDER_OR_SETTINGS_PATH = (
    "tbot.broker", "tbot.capital", "tbot.money", "tbot.storage.config_sync",
    "tbot.storage.config_table", "tbot.risk.order", "tbot.risk.rules",
    "tbot.paper_trading.compute.long_term", "tbot.paper_trading.risk.long_term_exits",
    "tbot.compute.decision", "tbot.compute.money_gate",
    "tbot.shadow_learning.compute.opening_drive", "tbot.shadow_learning.compute.macd_rsi",
    "tbot.shadow_learning.compute.signal_desk", "tbot.engine",
    "tbot.compute.contract_selection",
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


def test_the_module_imports_none_of_the_live_order_or_settings_path():
    direct = {m for m, _ in _imports(MODULE_PATH)}
    hit = [m for m in direct if any(_under(m, p) for p in LIVE_ORDER_OR_SETTINGS_PATH)]
    assert not hit, f"{MODULE_NAME} imports from the live order/settings path: {hit}"


def test_the_module_writes_no_sql_at_all():
    """A JSON-file recorder, never a settings/trading-table writer -- confirmed by the
    absence of any SQL verb in its own source, not just by its own docstring's claim."""
    text = MODULE_PATH.read_text()
    for verb in ("INSERT INTO", "UPDATE ", "DELETE FROM", "CREATE TABLE"):
        assert verb not in text, f"{MODULE_NAME} contains SQL ({verb!r}) it should not"


def test_nothing_under_the_live_desk_imports_this_module_back():
    graph = _graph()
    for start in ("tbot.app", "tbot.engine", "tbot.paper_trading.compute.long_term",
                  "tbot.paper_trading.risk.long_term_exits",
                  "tbot.shadow_learning.compute.opening_drive",
                  "tbot.shadow_learning.compute.macd_rsi",
                  "tbot.shadow_learning.compute.signal_desk"):
        path = _reaches(graph, start, (MODULE_NAME,))
        assert not path, f"{start} reaches {MODULE_NAME} via: {' -> '.join(path)}"
