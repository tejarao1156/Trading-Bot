"""DRIVE-EARN-BACK must never reach a real order, a settings write, or any write beyond its
own once-a-day state marker (CLAUDE.md section 3/5, 11 Nov 2026).

``tbot.shadow_learning.learning.drive_earn_back`` only ever reads ``tier_promotion.compute_eligibility`` and
writes its own ``drive_earn_back_nightly.json`` state file -- never a settings row, never an
order, never a database write of any kind. The only thing that can ever re-arm
``opening_drive``'s real trading is a separate, explicit operator command
(``opening_drive_earn_back_override`` via ``config_sync``), never this module. Structural,
mirroring ``tests/test_shadow_auto_promotion_cannot_reach_long_term.py``'s own AST
import-closure pattern.
"""
from __future__ import annotations

import ast
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "tbot"
MODULE_PATH = SRC / "shadow_learning" / "learning" / "drive_earn_back.py"
NEW_MODULE = "tbot.shadow_learning.learning.drive_earn_back"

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
    direct = {m for m, _ in _imports(MODULE_PATH)}
    hit = [m for m in direct if any(_under(m, p) for p in LIVE_ORDER_OR_SETTINGS_PATH)]
    assert not hit, f"{NEW_MODULE} imports from the live order/settings path: {hit}"


def test_the_module_writes_no_sql_at_all():
    """Unlike the shadow-evidence modules, this one has no table of its own -- it reads
    `tier_promotion.compute_eligibility` and writes only a JSON state file. No SQL write
    statement of any kind belongs here."""
    text = MODULE_PATH.read_text()
    writes = re.findall(r"\b(?:INSERT INTO|UPDATE|DELETE FROM)\s+\w+", text)
    assert writes == [], f"{NEW_MODULE} contains a SQL write statement: {writes}"


def test_nothing_under_opening_drives_own_order_path_imports_this_module_back():
    graph = _graph()
    for start in ("tbot.shadow_learning.compute.opening_drive", "tbot.engine"):
        path = _reaches(graph, start, (NEW_MODULE,))
        assert not path, f"{start} reaches {NEW_MODULE} via: {' -> '.join(path)}"
