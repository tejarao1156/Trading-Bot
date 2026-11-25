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
REVIEW_MODULES = (NEW_MODULE, "tbot.research.eod_review_entry_rows", "tbot.research.eod_review_arm_rows",
                  "tbot.research.host_clock_lines", "tbot.research.daily_invariants")
"""The review and the modules that hold its lines (L3-6, L3-7, 21 Nov 2026; the host clock's and the daily invariants, 25 Nov 2026). ``_under(name, prefix)`` is
``name == prefix or name.startswith(prefix + ".")``, so a module called ``eod_review_entry_rows`` is NOT under
``tbot.research.eod_review``: each is named here, or the guard would not cover it."""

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
    for module in REVIEW_MODULES[1:]:
        assert (SRC / "research" / (module.rsplit(".", 1)[1] + ".py")).exists(), module


def test_no_live_order_module_imports_the_eod_review_directly():
    offenders = []
    for name, path in _sources():
        if not any(_under(name, prefix) for prefix in NEVER_IMPORT_IT):
            continue
        for module, line in _imports(path):
            if any(_under(module, review) for review in REVIEW_MODULES):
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
                if any(_under(nxt, review) for review in REVIEW_MODULES):
                    return True
                stack.append(nxt)
        return False

    offenders = [name for name, _ in _sources()
                 if any(_under(name, p) for p in NEVER_IMPORT_IT) and reaches(name)]
    assert not offenders, offenders


def test_the_review_imports_no_order_submit_and_no_settings_write():
    forbidden = ("tbot.broker", "tbot.storage.config_sync", "tbot.capital", "tbot.engine", "tbot.web.api",
                 "tbot.app")
    for review in REVIEW_MODULES:
        for module, line in _imports(SRC / "research" / (review.rsplit(".", 1)[1] + ".py")):
            assert not any(_under(module, f) for f in forbidden), f"{review}:{line} imports {module}"


def test_the_entry_rows_module_reached_the_live_desk():
    """The two new review modules are read by the review only: no order module imports them, and they import
    neither the engine, the broker, the app nor the dashboard (checked above for every module in
    ``REVIEW_MODULES``; this names the pair so a rename cannot drop them from the guard)."""
    assert "tbot.research.eod_review_entry_rows" in REVIEW_MODULES
    assert "tbot.research.eod_review_arm_rows" in REVIEW_MODULES
    for module in REVIEW_MODULES[1:]:
        assert not any(_under(module, prefix) for prefix in NEVER_IMPORT_IT), module
