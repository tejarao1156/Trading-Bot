"""The reach lines must never reach a real order (CLAUDE.md sections 3 and 7), REACHABLE-RANGE, option B, 26 Nov 2026.

``tbot.research.reach_lines`` reads the entry record of an order after the close, for the paper trade card and the evening review. It
writes nothing. Nothing in the real/paper order path, the bot's own entry or the dashboard may import it, directly or by any number of hops,
and it imports no order submit, no settings write, no engine, no app and no dashboard. This is the guard of ONE module, in a file of its own,
so that ``tests/test_eod_review_cannot_reach_the_live_desk.py`` (whose ``REVIEW_MODULES`` the other review modules share) is not edited.

Checked by reading imports, in the pattern of that file.
"""
from __future__ import annotations

import ast
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "tbot"
MODULE = "tbot.research.reach_lines"

LIVE_ORDER_PATH = (
    "tbot.engine", "tbot.risk", "tbot.paper_trading.risk", "tbot.broker", "tbot.capital", "tbot.money",
    "tbot.paper_trading.compute.long_term", "tbot.compute.decision", "tbot.compute.money_gate",
    "tbot.shadow_learning.compute.signal_desk", "tbot.shadow_learning.compute.opening_drive",
    "tbot.shadow_learning.compute.macd_rsi", "tbot.compute.contract_selection",
)
NEVER_IMPORT_IT = (*LIVE_ORDER_PATH, "tbot.app", "tbot.web", "tbot.learning.long_term_entry_readings",
                   "tbot.paper_trading.compute.long_term_entry_record")
"""The proposer and the record's own modules: the record is built by ``tbot.app`` and read back by the review, never the other way."""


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
            out.extend((f"{node.module}.{alias.name}", node.lineno) for alias in node.names)
    return out


def _sources():
    for path in sorted(SRC.rglob("*.py")):
        yield _module_name(path), path


def test_the_reach_lines_module_exists_beside_the_other_research_tools():
    assert (SRC / "research" / "reach_lines.py").exists()


def test_a_live_order_module_imported_the_reach_lines():
    offenders = []
    for name, path in _sources():
        if not any(_under(name, prefix) for prefix in NEVER_IMPORT_IT):
            continue
        for module, line in _imports(path):
            if _under(module, MODULE):
                offenders.append(f"{name}:{line} imports {module}")
    assert not offenders, "\n".join(offenders)


def test_no_live_order_module_transitively_imports_the_reach_lines():
    graph: dict[str, set[str]] = {}
    for name, path in _sources():
        graph[name] = {m for m, _ in _imports(path) if m.startswith("tbot")}

    def reaches(start: str) -> bool:
        seen: set[str] = set()
        stack = [start]
        while stack:
            cur = stack.pop()
            if cur in seen:
                continue
            seen.add(cur)
            for nxt in graph.get(cur, ()):
                if _under(nxt, MODULE):
                    return True
                stack.append(nxt)
        return False

    offenders = [name for name, _ in _sources() if any(_under(name, p) for p in NEVER_IMPORT_IT) and reaches(name)]
    assert not offenders, offenders


def test_the_reach_lines_imported_an_order_module():
    """It imports the review (to read the order events) and the standard library, and nothing that places an order, writes a setting or
    builds the record."""
    forbidden = (*LIVE_ORDER_PATH, "tbot.storage.config_sync", "tbot.web.api", "tbot.app", "tbot.learning.long_term_entry_readings",
                 "tbot.paper_trading.compute.long_term_entry_record")
    for module, line in _imports(SRC / "research" / "reach_lines.py"):
        assert not any(_under(module, f) for f in forbidden), f"reach_lines:{line} imports {module}"


def test_the_reach_lines_wrote_or_called_an_order():
    """No write, no network, no submit in the module's own source."""
    tree = ast.parse((SRC / "research" / "reach_lines.py").read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            called = ast.unparse(node.func)
            assert not called.endswith((".submit", ".place", ".cancel", ".commit", ".executescript", ".write_text", ".write")), called
            assert called not in {"open", "OrderIntent"}, called
