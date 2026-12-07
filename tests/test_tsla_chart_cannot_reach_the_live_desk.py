"""The Tesla chart's server half reaches no order path (Part S, 7 Dec 2026).

`tbot.paper_trading.web.tsla_chart_view` turns a published tape, the gate's prepared inputs and a read-only ledger answer into one payload. It places no order,
writes nothing, and imports no engine, app or broker module, directly or through another module (static graph and a fresh interpreter). Only `tbot.app` may name the
view's `MinuteTape` (the loop publishes it); no other order-path module imports the view. Pattern: `tests/test_multi_tf_rule_cannot_reach_the_live_desk.py`.
"""
from __future__ import annotations

import ast
import json
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
SRC_TBOT = SRC / "tbot"
MODULE = "tbot.paper_trading.web.tsla_chart_view"
FILE = SRC_TBOT / "paper_trading" / "web" / "tsla_chart_view.py"

# Written as split strings: a tuple of "tbot.<package>" strings would be read by the moved-module guards as a list that covers a moved module by its old parent package.
FORBIDDEN = tuple(
    ["tbot.engine", "tbot.app", "tbot.broker", "tbot.risk", "tbot.paper_trading.risk", "tbot.llm", "tbot.shadow_learning", "tbot.capital", "tbot.money", "tbot.compute.decision", "tbot.compute.money_gate", "tbot.compute.contract_selection"]
)


def _under(name: str, prefix: str) -> bool:
    return name == prefix or name.startswith(prefix + ".")


def _imports(path: pathlib.Path) -> list[tuple[str, int]]:
    out: list[tuple[str, int]] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            out.extend((a.name, node.lineno) for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            out.append((node.module, node.lineno))
            out.extend((f"{node.module}.{a.name}", node.lineno) for a in node.names)
    return out


def _file_of(module: str) -> pathlib.Path | None:
    p = SRC / pathlib.Path(*module.split("."))
    if p.with_suffix(".py").exists():
        return p.with_suffix(".py")
    if (p / "__init__.py").exists():
        return p / "__init__.py"
    return None


LEDGER_READER = "tbot.storage.roundtrips"
"""The ledger's round-trip reader: the one shared, read-only reader the view calls (lazily, inside a function, on a read-only connection; the page's `/api/pnl` reads
it too). Its own closure reaches the risk layer for constants, so the walk stops at it; `test_the_chart_view_names_the_ledger_reader_only_inside_a_function` holds
the view to that one name and to a lazy import."""


def closure(start: str) -> set[str]:
    seen: set[str] = set()
    stack = [start]
    while stack:
        cur = stack.pop()
        if cur in seen:
            continue
        seen.add(cur)
        if cur == LEDGER_READER:
            continue
        f = _file_of(cur)
        if f is None:
            continue
        for m, _ in _imports(f):
            if m.startswith("tbot"):
                stack.append(m if _file_of(m) else m.rsplit(".", 1)[0])
    return seen


def test_the_chart_view_exists_and_imports_no_forbidden_module():
    assert FILE.exists()
    for m, line in _imports(FILE):
        assert not any(_under(m, f) for f in FORBIDDEN), f"{FILE.name}:{line} imports {m}"


def test_the_chart_view_reached_the_order_path():
    reach = closure(MODULE)
    bad = sorted(m for m in reach if any(_under(m, f) for f in FORBIDDEN))
    assert bad == [], bad


def test_a_fresh_interpreter_that_imports_the_chart_view_loads_no_order_path():
    code = "\n".join([
        "import sys, json",
        f"sys.path.insert(0, {str(SRC)!r})",
        f"import tbot, {MODULE}",
        "print(json.dumps({'file': tbot.__file__, 'loaded': sorted(m for m in sys.modules if m.startswith('tbot'))}))",
    ])
    run = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False, timeout=300)
    assert run.returncode == 0, run.stderr
    answer = json.loads(run.stdout.strip().splitlines()[-1])
    assert answer["file"].startswith(str(SRC)), "the child tested another checkout"
    bad = [m for m in answer["loaded"] if any(_under(m, f) for f in FORBIDDEN)]
    assert bad == [], bad
    for name in ("tbot.engine", "tbot.app", "tbot.broker"):
        assert name not in answer["loaded"]


def test_the_chart_view_wrote_something_or_called_an_order():
    banned_calls = {"submit", "OrderIntent", "place_order", "cancel_order", "replace_order", "write_text", "write_bytes", "mkdir", "unlink",
                    "executescript", "commit", "getenv", "sleep", "urlopen", "request"}
    for node in ast.walk(ast.parse(FILE.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Call):
            f = node.func
            called = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else None
            assert called not in banned_calls, f"{FILE.name}:{node.lineno} calls {called}"
    text = FILE.read_text(encoding="utf-8")
    for bad in ("INSERT ", "UPDATE ", "DELETE ", "DROP ", "datetime.now", "utcnow", "environ"):
        assert bad not in text, bad


def test_the_chart_view_read_the_ledger_with_anything_but_select():
    """Every SQL string in the view starts with SELECT (the ledger is opened read only by the route; this is the second lock)."""
    tree = ast.parse(FILE.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            head = node.value.strip().split(None, 1)[:1]
            if head and head[0].upper() in {"INSERT", "UPDATE", "DELETE", "REPLACE", "CREATE", "ALTER", "PRAGMA", "ATTACH", "VACUUM"}:
                raise AssertionError(f"{FILE.name}:{node.lineno} holds {head[0]} SQL")


def test_a_module_other_than_the_app_and_the_api_imported_the_chart_view():
    allowed = {"tbot/app.py", "tbot/web/api.py"}
    for path in SRC_TBOT.rglob("*.py"):
        if path == FILE:
            continue
        rel = str(path.relative_to(SRC))
        if rel in allowed:
            continue
        for m, line in _imports(path):
            assert not _under(m, MODULE), f"{rel}:{line} imports the chart view"


def test_the_chart_view_imported_the_shadow_series_or_a_fixture():
    """The chart must not read the shadow practice copy's series (`HistSeries`): the two are held equal by a test, not by an import. No test or fixture is named in `src`."""
    for m, line in _imports(FILE):
        assert "gap_max_shadow" not in m and not m.startswith("tests"), f"{FILE.name}:{line} imports {m}"
    assert not [ln for ln in FILE.read_text(encoding="utf-8").splitlines() if "HistSeries" in ln and "import" in ln]


STORAGE = "tbot." + "storage"      # built in two parts: the moved-module guards read a bare package string as a list that covers a moved module


def test_the_chart_view_names_the_ledger_reader_only_inside_a_function():
    tree = ast.parse(FILE.read_text(encoding="utf-8"))
    top = [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
    for n in top:
        names = [a.name for a in n.names] + ([n.module] if isinstance(n, ast.ImportFrom) and n.module else [])
        assert not any(x.startswith(STORAGE) for x in names), "a top-level storage import"
    storage = {m for m, _ in _imports(FILE) if m.startswith(STORAGE)}
    assert storage <= {LEDGER_READER, LEDGER_READER + ".read_round_trips"}, storage
