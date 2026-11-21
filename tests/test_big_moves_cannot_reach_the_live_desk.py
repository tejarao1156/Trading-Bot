"""PD-2 (21 Nov 2026): the big-move record cannot reach an order.

Structural, in the pattern of ``tests/test_drive_earn_back_cannot_reach_the_live_desk.py``: read from the parse tree.
``tbot.research.big_moves`` and ``tbot.storage.big_moves`` write one table (``big_move_record``) and one marker file, read
the stored tape and the ledger, and import no broker, engine or order path. Nothing on the trading path imports them: the
one caller is ``Application._run_big_moves_nightly`` (hunk H9), which is not a decision path.
"""
from __future__ import annotations

import ast
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "tbot"
MODULES = ("tbot.research.big_moves", "tbot.storage.big_moves")
FILES = [SRC / "research" / "big_moves.py", SRC / "storage" / "big_moves.py"]

LIVE_ORDER_PATH = (
    "tbot.engine", "tbot.risk", "tbot.paper_trading", "tbot.broker", "tbot.capital", "tbot.money",
    "tbot.compute.decision", "tbot.compute.money_gate", "tbot.compute.contract_selection",
    "tbot.shadow_learning.compute", "tbot.llm",
)
ALLOWED_IMPORTERS = {"tbot.app", "tbot.research.eod_review", "tbot.research.big_moves"}
WRITE_SQL = re.compile(r"\b(INSERT INTO|UPDATE|DELETE FROM|REPLACE INTO|DROP |ALTER |CREATE )\s*(\w+)?", re.I)


def _module_name(path: pathlib.Path) -> str:
    parts = list(path.relative_to(SRC.parent).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _under(name: str, prefix: str) -> bool:
    return name == prefix or name.startswith(prefix + ".")


def _imports(path: pathlib.Path) -> list[str]:
    out: list[str] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            out.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            out.append(node.module)
            out.extend(f"{node.module}.{alias.name}" for alias in node.names)
    return out


def test_the_big_move_record_reached_the_live_desk():
    """The named guard (the mistake it prevents: a module on the order path importing, directly or through another module,
    the record or the pass that writes it). The two checks below say which of the two it was."""
    test_no_live_order_module_imports_the_big_move_record()
    test_no_live_order_module_transitively_reaches_the_big_move_record()


def test_no_live_order_module_imports_the_big_move_record():
    offenders = []
    for path in sorted(SRC.rglob("*.py")):
        name = _module_name(path)
        if not any(_under(name, prefix) for prefix in LIVE_ORDER_PATH):
            continue
        for module in _imports(path):
            if any(_under(module, m) for m in MODULES):
                offenders.append(f"{name} imports {module}")
    assert not offenders, "\n".join(offenders)


def test_no_live_order_module_transitively_reaches_the_big_move_record():
    graph: dict[str, set[str]] = {}
    for path in sorted(SRC.rglob("*.py")):
        graph[_module_name(path)] = {m for m in _imports(path) if m.startswith("tbot")}

    def reaches(start: str) -> bool:
        seen: set[str] = set()
        stack = [start]
        while stack:
            node = stack.pop()
            if node in seen:
                continue
            seen.add(node)
            if any(_under(node, m) for m in MODULES):
                return True
            stack.extend(graph.get(node, ()))
        return False

    bad = [name for name in graph if any(_under(name, prefix) for prefix in LIVE_ORDER_PATH)
           and any(reaches(dep) for dep in graph[name])]
    assert not bad, bad


def test_only_the_application_and_the_review_import_the_big_move_modules():
    importers = set()
    for path in sorted(SRC.rglob("*.py")):
        name = _module_name(path)
        if any(any(_under(m, mod) for mod in MODULES) for m in _imports(path)):
            importers.add(name)
    assert importers <= ALLOWED_IMPORTERS | set(MODULES), importers - ALLOWED_IMPORTERS


def test_the_big_move_modules_import_no_order_path():
    for path in FILES:
        bad = [m for m in _imports(path) if any(_under(m, prefix) for prefix in LIVE_ORDER_PATH)]
        assert not bad, (path.name, bad)


def test_the_big_move_modules_write_only_their_own_table():
    """Every SQL write in either module names ``big_move_record`` or ``big_move_coverage`` (the per-session coverage row); the
    pass writes nothing else to the ledger."""
    for path in FILES:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not (isinstance(node, ast.Constant) and isinstance(node.value, str)):
                continue
            for match in WRITE_SQL.finditer(node.value):
                if match.group(1).upper().startswith(("INSERT", "REPLACE", "DELETE", "UPDATE", "DROP", "ALTER", "CREATE")):
                    assert "big_move_record" in node.value or "big_move_coverage" in node.value, (path.name, node.value[:80])


def test_the_pass_has_no_network_and_no_order_vocabulary():
    for path in FILES:
        text = path.read_text(encoding="utf-8")
        for banned in ("requests", "urllib", "httpx", "socket", "OrderIntent", "submit(", "broker"):
            assert banned not in ast.unparse(ast.parse(text)).replace("'broker'", ""), (path.name, banned)
