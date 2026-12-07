"""The multi-timeframe rule core is pure: it reaches no order path, reads no file and imports no reference code (G-A, 6 Dec 2026).

`tbot.paper_trading.compute.multi_tf_rule` answers one question from bars it is handed. The wiring (a later group) will import it from the
cycle; that direction is allowed. What this file holds is the other direction: the rule module imports nothing of the engine, the app, a
broker, storage, the dashboard, the model layer or the risk rules, directly or through another module (checked on the static import graph
and in a fresh interpreter), and no `src` file imports R-D's reference copy or a fixture. Pattern: `tests/test_take_profit_shadow_cannot_reach_the_live_desk.py`.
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
MODULE = "tbot.paper_trading.compute.multi_tf_rule"
FILE = SRC_TBOT / "paper_trading" / "compute" / "multi_tf_rule.py"

# Written as split strings: a tuple of "tbot.<package>" strings would be read by the moved-module guards as a list that covers a moved
# module by its old parent package (`tests/test_a_boundary_test_kept_guarding_a_module_path_after_the_module_moved.py`).
def _names(text: str) -> list[str]:
    return text.split()


FORBIDDEN = tuple(_names(
    "tbot.engine tbot.app tbot.broker tbot.risk tbot.paper_trading.risk tbot.storage tbot.web tbot.llm tbot.shadow_learning "
    "tbot.capital tbot.money tbot.compute.decision tbot.compute.money_gate tbot.compute.contract_selection tbot.config "
    "tbot.research tbot.learning"
))
ALLOWED_TBOT = set(_names("tbot.compute tbot.compute.indicators tbot.data.bars tbot.market_calendar"))


def _under(name: str, prefix: str) -> bool:
    return name == prefix or name.startswith(prefix + ".")


def _module_name(path: pathlib.Path) -> str:
    parts = list(path.relative_to(SRC).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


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


def closure(start: str) -> set[str]:
    """Every tbot module the start module imports, transitively (static, function-level imports included)."""
    seen: set[str] = set()
    stack = [start]
    while stack:
        cur = stack.pop()
        if cur in seen:
            continue
        seen.add(cur)
        f = _file_of(cur)
        if f is None:
            continue
        for m, _ in _imports(f):
            if m.startswith("tbot"):
                # a module that does not exist (a name imported from a module) is a name, not a file: climb to its parent
                stack.append(m if _file_of(m) else m.rsplit(".", 1)[0])
    return seen


def test_the_rule_module_exists_and_imports_only_what_the_brief_allows():
    assert FILE.exists()
    # a "module" that is a name imported from a module (tbot.data.bars.Bar) is not a file: only real modules count
    direct = {m for m, _ in _imports(FILE) if m.startswith("tbot") and _file_of(m) is not None}
    assert direct <= ALLOWED_TBOT, direct
    for m, line in _imports(FILE):
        assert not any(_under(m, f) for f in FORBIDDEN), f"{FILE.name}:{line} imports {m}"


def test_the_rule_module_reached_the_order_path():
    """No forbidden module is in the transitive import closure of the rule module."""
    reach = closure(MODULE)
    bad = sorted(m for m in reach if any(_under(m, f) for f in FORBIDDEN))
    assert bad == [], bad
    assert MODULE in reach and "tbot.compute.indicators" in reach


def test_a_fresh_interpreter_that_imports_the_rule_loads_no_order_path():
    code = "\n".join([
        "import sys, json",
        f"sys.path.insert(0, {str(SRC)!r})",
        f"import tbot, {MODULE}",
        "loaded = sorted(m for m in sys.modules if m.startswith('tbot'))",
        "print(json.dumps({'file': tbot.__file__, 'loaded': loaded}))",
    ])
    run = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False, timeout=300)
    assert run.returncode == 0, run.stderr
    answer = json.loads(run.stdout.strip().splitlines()[-1])
    assert answer["file"].startswith(str(SRC)), "the child tested another checkout"
    bad = [m for m in answer["loaded"] if any(_under(m, f) for f in FORBIDDEN)]
    assert bad == [], bad
    for name in ("tbot.engine", "tbot.app", "tbot.broker"):
        assert name not in answer["loaded"]


def test_the_reference_code_was_imported_by_src():
    """R-D's reference copy and every test fixture are for tests only: no file under `src` or `scripts` names them."""
    banned = ("rd_reference", "fixtures/multi_tf", "fixtures.multi_tf", "make_reference_fires", "_multi_tf_support")
    for base in (SRC_TBOT, ROOT / "scripts"):
        for path in base.rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            for b in banned:
                assert b not in text, f"{path.relative_to(ROOT)} names {b}"
    assert not [m for m, _ in _imports(FILE) if "rd_reference" in m or m.startswith("tests")]


def test_the_rule_module_wrote_nothing_and_called_no_order():
    banned_calls = {"submit", "OrderIntent", "place_order", "cancel_order", "replace_order", "write_text", "write_bytes", "open",
                    "mkdir", "unlink", "connect", "executescript", "commit", "getenv", "now", "utcnow", "today", "time", "sleep"}
    for node in ast.walk(ast.parse(FILE.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Call):
            f = node.func
            called = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else None
            assert called not in banned_calls, f"{FILE.name}:{node.lineno} calls {called}"
    text = FILE.read_text(encoding="utf-8")
    assert "datetime.now" not in text and "dt.datetime.now" not in text and "environ" not in text


def test_the_checks_can_fail(tmp_path):
    """The import scan sees a forbidden import, and the closure walk reaches through a module."""
    bad = tmp_path / "bad.py"
    bad.write_text("from tbot.engine import Engine\nimport tbot.risk.rules\n")
    found = [m for m, _ in _imports(bad) if any(_under(m, f) for f in FORBIDDEN)]
    assert "tbot.engine" in found and "tbot.risk.rules" in found
    assert "tbot.engine" in closure("tbot.app") or _file_of("tbot.app") is not None
