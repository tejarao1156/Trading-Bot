"""The order-path scan, kept for the tests that hold a module to "no order path in its import closure".

``order_capability_findings(entry, root)`` says why a module can reach an order (a forbidden import in its ``tbot`` import closure, an order
verb defined anywhere in it, a trade-client token in its text), or returns ``[]``; ``tbot_closure(entry, root)`` is the closure it reads. Both
were written for the read-only pre-market probe of 5 Oct 2026 and lived in that probe's own test file; the MACD/RSI watcher's
test and the Kronos watcher's test copied the scan by importing it from there. The probe asked Webull for SPY, QQQ and VIXY in ``US_ETF`` when a
person ran it, and the operator answered "Delete it" on 26 Nov 2026 (11:40:00 ET, S1): the script and its test are deleted, and the two
helpers (with the constants they read) are moved here unchanged, so the two importers still run the same scan.
``tests/test_order_scan_support.py`` holds the scan's own test: it must be able to say no.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

_FORBIDDEN_PREFIXES = ("tbot.broker", "tbot.engine", "tbot.risk", "tbot.paper_trading.risk", "tbot.app")
# A name that DOES something to an order. A predicate that merely asks whether
# the clock allows one (`market_calendar.can_submit_order`) is not that.
_ORDER_DEF = re.compile(
    r"^(place|submit|cancel|amend|replace|modify|preview)(_|$)|"
    r"^order_(preview|place|submit|cancel|amend)")
_ORDER_SOURCE_TOKENS = (
    "TradeClient", "webull.trade", "trade_client", "place_order", "cancel_order",
    "replace_order", "preview_order", "/openapi/trade", "/trade/", "/orders", "/order/",
    "tbot.broker", "WebullBroker", "broker_from_env")


def _module_file(root: Path, name: str) -> Path | None:
    base = root / Path(*name.split("."))
    for candidate in (base.with_suffix(".py"), base / "__init__.py"):
        if candidate.exists():
            return candidate
    return None


def _imports(path: Path) -> list[str]:
    out: list[str] = []
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            out += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            out.append(node.module)
            out += [f"{node.module}.{a.name}" for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level:
            out.append("<relative>" + (node.module or ""))
    return out


def tbot_closure(entry: Path, root: Path) -> dict[str, Path]:
    """Every ``tbot`` module the entry file can reach by an import statement
    anywhere in it (function bodies included), and the files they live in."""
    seen: dict[str, Path] = {}
    todo = [m for m in _imports(entry) if m.split(".")[0] == "tbot"]
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        path = _module_file(root, name)
        if path is None:
            continue                     # `from tbot.x import Name`: Name is not a module
        seen[name] = path
        parts = name.split(".")
        todo += [".".join(parts[:i]) for i in range(1, len(parts))]
        todo += [m for m in _imports(path) if m.split(".")[0] == "tbot"]
    return seen


def order_capability_findings(entry: Path, root: Path) -> list[str]:
    """Why ``entry`` can reach an order path, or ``[]`` when nothing says so."""
    found: list[str] = []
    text = entry.read_text()
    for token in _ORDER_SOURCE_TOKENS:
        if token.lower() in text.lower():
            found.append(f"{entry.name} contains {token!r}")
    for name in _imports(entry):
        if name.startswith("webull.trade") or name.endswith(".TradeClient"):
            found.append(f"{entry.name} imports {name}")
    closure = tbot_closure(entry, root)
    for name, path in closure.items():
        if name.startswith(_FORBIDDEN_PREFIXES):
            found.append(f"reaches {name}")
        for imported in _imports(path):
            if imported.startswith("webull.trade") or imported.endswith(".TradeClient"):
                found.append(f"{name} imports {imported}")
        for node in ast.walk(ast.parse(path.read_text())):
            if (isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
                    and _ORDER_DEF.search(node.name)):
                found.append(f"{name} defines {node.name}()")
    return found
