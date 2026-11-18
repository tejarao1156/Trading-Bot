"""The end-of-day review must never reach a real order (CLAUDE.md sections 3 and 7).

`tbot.research.eod_review` reads the ledger and writes nothing. Nothing in the real/paper order path
may import it, and neither may the bot's own entry or the dashboard (a parquet read takes seconds and
the dashboard is read-only). Checked by reading imports, in the pattern of
`tests/test_parameter_tuner_cannot_reach_the_live_desk.py`.

Not checked here: the review's OWN import closure. It imports `tbot.storage.shadow`, which reaches the
risk layer for shared types, so "its closure has no live module" would fail for a harmless reason. The
question that matters is the reverse one: can any order path reach it.
"""
from __future__ import annotations

import ast
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "tbot"
NEW_MODULE = "tbot.research.eod_review"

LIVE_ORDER_PATH = (
    "tbot.engine", "tbot.risk", "tbot.paper_trading.risk", "tbot.broker", "tbot.capital", "tbot.money",
    "tbot.paper_trading.compute.long_term", "tbot.compute.decision", "tbot.compute.money_gate",
    "tbot.shadow_learning.compute.signal_desk", "tbot.shadow_learning.compute.opening_drive",
    "tbot.shadow_learning.compute.macd_rsi", "tbot.compute.contract_selection",
)
NEVER_IMPORT_IT = (*LIVE_ORDER_PATH, "tbot.app", "tbot.web")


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


def test_the_review_module_exists_beside_the_other_research_tools():
    assert (SRC / "research" / "eod_review.py").exists()


def test_no_live_order_module_imports_the_eod_review_directly():
    offenders = []
    for name, path in _sources():
        if not any(_under(name, prefix) for prefix in NEVER_IMPORT_IT):
            continue
        for module, line in _imports(path):
            if _under(module, NEW_MODULE):
                offenders.append(f"{name}:{line} imports {module}")
    assert not offenders, "\n".join(offenders)


def test_no_live_order_module_transitively_imports_the_eod_review():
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
                if _under(nxt, NEW_MODULE):
                    return True
                stack.append(nxt)
        return False

    offenders = [name for name, _ in _sources()
                 if any(_under(name, p) for p in NEVER_IMPORT_IT) and reaches(name)]
    assert not offenders, offenders


def test_the_review_imports_no_order_submit_and_no_settings_write():
    forbidden = ("tbot.broker", "tbot.storage.config_sync", "tbot.capital", "tbot.engine", "tbot.web.api",
                 "tbot.app")
    for module, line in _imports(SRC / "research" / "eod_review.py"):
        assert not any(_under(module, f) for f in forbidden), f"eod_review:{line} imports {module}"
