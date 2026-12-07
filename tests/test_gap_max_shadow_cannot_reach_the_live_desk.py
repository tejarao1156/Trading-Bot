"""The gap-max practice copy must never reach a real order, and the bot must never load it (7 Dec 2026). Pattern: ``tests/test_take_profit_shadow_cannot_reach_the_live_desk.py``.

``tbot.research.gap_max_shadow`` replays the live exit function and the gate's readings on recorded rows and writes nothing itself (the review script writes the day file).
It imports pure decision functions and read-only loaders; it imports no order submit, no engine, no app, no settings writer, no dashboard and no model layer.
"""
from __future__ import annotations

import ast
import json
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
SRC_TBOT = SRC / "tbot"
MODULE = "tbot.research.gap_max_shadow"
FILE = SRC_TBOT / "research" / "gap_max_shadow.py"
ARMS = SRC_TBOT / "research" / "evening_arms.py"
SCRIPT = ROOT / "scripts" / "daily_rule_review.py"

LIVE_ORDER_PATH = ("tbot.engine", "tbot.risk", "tbot.paper_trading", "tbot.broker", "tbot.capital", "tbot.money", "tbot.compute.decision", "tbot.compute.money_gate",
                   "tbot.compute.contract_selection", "tbot.shadow_learning.compute", "tbot.llm")
NEVER_IMPORT_IT = (*LIVE_ORDER_PATH, "tbot.app", "tbot.web")
FORBIDDEN_IMPORTS = ("tbot.engine", "tbot.app", "tbot.capital", "tbot.money", "tbot.storage.config_sync", "tbot.storage.config_table", "tbot.web", "tbot.paper_trading.web",
                     "tbot.llm", "tbot.shadow_learning.compute", "tbot.compute.decision", "tbot.compute.money_gate", "tbot.compute.contract_selection", "tbot.broker",
                     "tbot.research.what_if_grade_store")


def _under(name: str, prefix: str) -> bool:
    return name == prefix or name.startswith(prefix + ".")


def _module_name(path: pathlib.Path) -> str:
    parts = list(path.relative_to(SRC).with_suffix("").parts)
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def _imports(path: pathlib.Path) -> list[tuple[str, int]]:
    out: list[tuple[str, int]] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            out.extend((a.name, node.lineno) for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            out.append((node.module, node.lineno))
            out.extend((f"{node.module}.{a.name}", node.lineno) for a in node.names)
    return out


def _sources():
    for path in sorted(SRC_TBOT.rglob("*.py")):
        yield _module_name(path), path


def test_the_practice_copy_exists_beside_the_other_research_tools():
    assert FILE.exists()


def test_no_live_order_module_imports_the_practice_copy():
    found = [f"{n}:{line} imports {m}" for n, p in _sources() if any(_under(n, x) for x in NEVER_IMPORT_IT) for m, line in _imports(p) if _under(m, MODULE)]
    assert found == []


def test_no_live_order_module_transitively_imports_the_practice_copy():
    sources = list(_sources())
    graph = {n: {m for m, _ in _imports(p) if m.startswith("tbot")} for n, p in sources}

    def reaches(start):
        seen, stack = set(), [start]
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

    assert [n for n, _ in sources if any(_under(n, p) for p in NEVER_IMPORT_IT) and reaches(n)] == []


def test_the_practice_copy_imported_a_settings_writer_or_a_broker():
    for module, line in _imports(FILE):
        assert not any(_under(module, f) for f in FORBIDDEN_IMPORTS), f"{FILE.name}:{line} imports {module}"


def test_the_bot_loaded_the_practice_copy():
    """A fresh interpreter that imports ``tbot.app`` loads neither the practice copy nor any new module of this build."""
    code = "\n".join(["import sys, json", f"sys.path.insert(0, {str(SRC)!r})", "import tbot, tbot.app",
                      f"bad = sorted(m for m in sys.modules if m == {MODULE!r} or m.startswith({MODULE + '.'!r}))",
                      "print(json.dumps({'file': tbot.__file__, 'bad': bad}))"])
    run = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, check=False, timeout=600)
    assert run.returncode == 0, run.stderr
    answer = json.loads(run.stdout.strip().splitlines()[-1])
    assert answer["file"].startswith(str(SRC)), "the child tested another checkout"
    assert answer["bad"] == [], answer["bad"]


def test_the_script_imports_the_practice_copy_inside_its_block_only():
    top = [m for m, _ in ((n.module, n.lineno) for n in ast.parse(SCRIPT.read_text(encoding="utf-8")).body if isinstance(n, ast.ImportFrom) and n.module)]
    assert not any("gap_max" in m for m in top), top
    assert any(_under(m, MODULE) for m, _ in _imports(SCRIPT))


def test_the_practice_copy_has_no_order_vocabulary():
    banned = {"submit", "OrderIntent", "place_order", "cancel_order", "replace_order"}
    for node in ast.walk(ast.parse(FILE.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Call):
            f = node.func
            called = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else None
            assert called not in banned, f"{FILE.name}:{node.lineno} calls {called}"


def test_the_practice_copy_wrote_anything_itself():
    """It reads and computes; the review script writes the day file. No write method, no ``open`` for writing, no SQL write, no connection of its own."""
    tree = ast.parse(FILE.read_text(encoding="utf-8"))
    bad = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            f = node.func
            name = f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else None
            if name in {"write_text", "write_bytes", "mkdir", "unlink", "rename", "remove", "rmtree", "touch", "executescript", "executemany", "commit", "connect", "dump"}:
                bad.append(f"line {node.lineno}: {name}")
            if name == "open":
                mode = node.args[1].value if len(node.args) > 1 and isinstance(node.args[1], ast.Constant) else None
                mode = next((kw.value.value for kw in node.keywords if kw.arg == "mode" and isinstance(kw.value, ast.Constant)), mode)
                if mode and any(c in str(mode) for c in "wax+"):
                    bad.append(f"line {node.lineno}: open({mode!r})")
    assert bad == [], bad
    for text in (n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)):
        assert not re.match(r"\s*(INSERT|UPDATE|DELETE|REPLACE|DROP|ALTER|CREATE)\b", text, re.I), text[:60]


def test_the_practice_copy_never_names_the_live_data_folder_or_a_secret():
    text = FILE.read_text(encoding="utf-8")
    assert ".trading-bot" not in text and ".env" not in text and "expanduser" not in text


def test_the_evening_arms_gained_one_keyword_and_nothing_else_of_the_practice_copy():
    """``extra_rung`` is the only change to ``evening_arms``: it names no rung, no peak and no histogram."""
    text = ARMS.read_text(encoding="utf-8")
    assert "extra_rung" in text
    for word in ("gap_max", "GapPeak", "histogram", "macd_hist", "tp-gap"):
        assert word not in text, word


def test_the_checks_can_fail(tmp_path):
    bad = tmp_path / "x.py"
    bad.write_text("from tbot.engine import Engine\nfrom tbot.broker.base import Broker\n")
    assert any(_under(m, "tbot.engine") for m, _ in _imports(bad))
