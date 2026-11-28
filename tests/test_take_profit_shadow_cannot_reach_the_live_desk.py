"""The take-profit shadow must never reach a real order, and the bot must never load it (option A, 26 Nov 2026).

`tbot.research.take_profit_shadow` replays the live exit functions on recorded rows and writes nothing itself (the review script writes the side
file). It IMPORTS the exit functions (`decide`, `should_exit`: pure decisions, never an order), the fee schedule, the what-if grader and the
review's readers, and it never imports an order submit, the engine, the app, the settings writer, the dashboard, the what-if grade store or option
B's entry-record module. Nothing in the real or paper order path imports it, directly or through another module, and the bot's own process loads
it never. The two process checks run in a fresh child interpreter on `sys.modules`. It has its own guard file: `REVIEW_MODULES` in
`tests/test_eod_review_cannot_reach_the_live_desk.py` is not edited (option B does not edit it either). Pattern:
`tests/test_what_if_ladder_cannot_reach_the_live_desk.py`.

Unlike the what-if grader, this module imports `tbot.research.eod_review` at the top (it reads the lot paths and the bars through it), and the review
loads `tbot.engine`; so "a fresh interpreter that imports it loads no order path" is NOT claimed here. What is claimed is the direction that matters:
no order-path module reaches the shadow, the shadow imports none of the forbidden list directly, and the bot never loads it.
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
MODULE = "tbot.research.take_profit_shadow"
FILE = SRC_TBOT / "research" / "take_profit_shadow.py"
SCRIPT = ROOT / "scripts" / "eod_review.py"

LIVE_ORDER_PATH = (
    "tbot.engine", "tbot.risk", "tbot.paper_trading", "tbot.broker", "tbot.capital", "tbot.money",
    "tbot.compute.decision", "tbot.compute.money_gate", "tbot.compute.contract_selection",
    "tbot.shadow_learning.compute", "tbot.llm",
)
NEVER_IMPORT_IT = (*LIVE_ORDER_PATH, "tbot.app", "tbot.web")
FORBIDDEN_IMPORTS = (
    "tbot.engine", "tbot.app", "tbot.capital", "tbot.money", "tbot.storage.config_sync", "tbot.storage.config_table", "tbot.web",
    "tbot.paper_trading.web", "tbot.llm", "tbot.shadow_learning.compute", "tbot.compute.decision", "tbot.compute.money_gate",
    "tbot.compute.contract_selection", "tbot.broker", "tbot.research.what_if_grade_store",
    "tbot.paper_trading.compute.long_term_entry_record",
)
"""The brief's forbidden list (section 6.1), plus the what-if grade store (a rule's grade is not a `wl2` grade) and option B's entry-record module
(its own guard allows only `tbot.app` and the readings module to import it)."""


def _under(name: str, prefix: str) -> bool:
    return name == prefix or name.startswith(prefix + ".")


def _module_name(path: pathlib.Path) -> str:
    parts = list(path.relative_to(SRC).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _imports(path: pathlib.Path, *, top_level_only: bool = False) -> list[tuple[str, int]]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    nodes = tree.body if top_level_only else list(ast.walk(tree))
    out: list[tuple[str, int]] = []
    for node in nodes:
        if isinstance(node, ast.Import):
            out.extend((alias.name, node.lineno) for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            out.append((node.module, node.lineno))
            out.extend((f"{node.module}.{alias.name}", node.lineno) for alias in node.names)
    return out


def _sources(root: pathlib.Path = SRC_TBOT):
    for path in sorted(root.rglob("*.py")):
        yield _module_name(path), path


def direct_importers(targets: tuple[str, ...], sources) -> list[str]:
    found = []
    for name, path in sources:
        if not any(_under(name, prefix) for prefix in NEVER_IMPORT_IT):
            continue
        for module, line in _imports(path):
            if any(_under(module, t) for t in targets):
                found.append(f"{name}:{line} imports {module}")
    return found


def transitive_importers(targets: tuple[str, ...], sources) -> list[str]:
    sources = list(sources)
    graph = {name: {m for m, _ in _imports(path) if m.startswith("tbot")} for name, path in sources}

    def reaches(start: str) -> bool:
        seen: set[str] = set()
        stack = [start]
        while stack:
            cur = stack.pop()
            if cur in seen:
                continue
            seen.add(cur)
            for nxt in graph.get(cur, ()):
                if any(_under(nxt, t) for t in targets):
                    return True
                stack.append(nxt)
        return False

    return [name for name, _ in sources if any(_under(name, p) for p in NEVER_IMPORT_IT) and reaches(name)]


def test_the_shadow_exists_beside_the_other_research_tools():
    assert FILE.exists()


def test_no_live_order_module_imports_the_take_profit_shadow():
    assert direct_importers((MODULE,), _sources()) == []


def test_no_live_order_module_transitively_imports_the_take_profit_shadow():
    assert transitive_importers((MODULE,), _sources()) == []


def test_the_shadow_imported_a_settings_writer_or_a_broker():
    for module, line in _imports(FILE):
        assert not any(_under(module, f) for f in FORBIDDEN_IMPORTS), f"{FILE.name}:{line} imports {module}"


def test_the_shadow_named_option_bs_entry_record():
    """It must not name the key `entry_record` (option B's record; `tests/test_the_entry_record_reached_a_decision.py` allows only the proposer and
    the review readers to) nor import B's module."""
    text = FILE.read_text(encoding="utf-8")
    assert "entry_record" not in text and "long_term_entry_record" not in text and "entry_readings" not in text


def test_the_bot_loaded_the_take_profit_shadow():
    code = "\n".join(["import sys, json", f"sys.path.insert(0, {str(SRC)!r})", "import tbot, tbot.app",
                      f"bad = sorted(m for m in sys.modules if m == {MODULE!r} or m.startswith({MODULE + '.'!r}))",
                      "print(json.dumps({'file': tbot.__file__, 'bad': bad}))"])
    run = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, check=False, timeout=600)
    assert run.returncode == 0, run.stderr
    answer = json.loads(run.stdout.strip().splitlines()[-1])
    assert answer["file"].startswith(str(SRC)), "the child tested another checkout"
    assert answer["bad"] == [], answer["bad"]


def test_the_review_script_imported_the_shadow_at_the_top():
    """The import is LOCAL, inside the block (the coordinator's anchor 1): line 35 of the script, the shared import line, is not edited, so option
    B's block and this one never touch the same line."""
    tops = [m for m, _ in _imports(SCRIPT, top_level_only=True)]
    assert not any("take_profit_shadow" in m for m in tops), tops
    shared = [line for line in SCRIPT.read_text(encoding="utf-8").splitlines() if line.startswith("from tbot.research import daily_invariants")]
    assert shared == ["from tbot.research import daily_invariants, desk_fates, host_clock_lines"], "the shared import line moved"
    assert any(module == MODULE for module, _ in _imports(SCRIPT)), "the block imports the module (locally)"


def test_the_shadow_has_no_order_vocabulary():
    banned_calls = {"submit", "OrderIntent", "place_order", "cancel_order", "replace_order"}
    for node in ast.walk(ast.parse(FILE.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Call):
            f = node.func
            called = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else None
            assert called not in banned_calls, f"{FILE.name}:{node.lineno} calls {called}"


def test_the_shadow_wrote_anything_itself():
    """The module reads and computes; the review script writes the one side file. No `open` for writing, no write method, no SQL write."""
    tree = ast.parse(FILE.read_text(encoding="utf-8"))
    bad = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            f = node.func
            name = f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else None
            if name in {"write_text", "write_bytes", "mkdir", "unlink", "rename", "remove", "rmtree", "touch", "executescript",
                        "executemany", "commit", "connect", "dump"}:
                bad.append(f"line {node.lineno}: {name}")
            if name == "open":
                mode = None
                if len(node.args) > 1 and isinstance(node.args[1], ast.Constant):
                    mode = node.args[1].value
                for kw in node.keywords:
                    if kw.arg == "mode" and isinstance(kw.value, ast.Constant):
                        mode = kw.value.value
                if mode and any(c in str(mode) for c in "wax+"):
                    bad.append(f"line {node.lineno}: open({mode!r})")
    assert bad == [], bad
    for text in (n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)):
        assert not re.match(r"\s*(INSERT|UPDATE|DELETE|REPLACE|DROP|ALTER|CREATE)\b", text, re.I), text[:60]


def test_the_shadow_lost_the_stop_pair_path_it_depends_on():
    """F14 (the 15% against 20% table) has a sunset after Fri 27 Nov. The shadow keeps its path machinery: pinned, so a removal of it does not
    break the shadow in silence."""
    from tbot.research import stop_pair as sp

    for name in ("merged_path", "PathPoint", "StopPairLot", "START_GAP_S", "FRESH_AGE_S"):
        assert hasattr(sp, name), name
    assert sp.START_GAP_S == 180.0 and sp.FRESH_AGE_S == 30.0
    text = FILE.read_text(encoding="utf-8")
    for name in ("merged_path", "PathPoint", "StopPairLot", "START_GAP_S"):
        assert name in text, f"the shadow no longer uses {name}"


def test_the_checks_can_fail(tmp_path):
    """A planted order module that imports the shadow is found, directly and through a middleman."""
    (tmp_path / "tbot").mkdir()
    (tmp_path / "tbot" / "engine.py").write_text("from tbot.research import take_profit_shadow\n")
    (tmp_path / "tbot" / "helper.py").write_text("import tbot.research.take_profit_shadow\n")
    (tmp_path / "tbot" / "app.py").write_text("import tbot.helper\n")

    def sources():
        for path in sorted((tmp_path / "tbot").glob("*.py")):
            yield f"tbot.{path.stem}", path

    assert direct_importers((MODULE,), sources())
    assert transitive_importers((MODULE,), sources())
