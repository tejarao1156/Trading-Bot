"""The daily invariants module must never reach a real order, and the bot must never load it (25 Nov 2026).

``tbot.research.daily_invariants`` reads the ledger through the review's own read-only connection and prints lines. Nothing in the real or
paper order path may import it (directly or through other modules), neither may the bot's own entry or the dashboard, and it imports no order
submit, no settings write, no engine and no app. The bot's own process, started the way the LaunchAgent starts it, loads neither this module
nor the review (checked on ``sys.modules`` of a real child process: a static walk is not the test for this). Each check takes what it looks
at, so ``test_the_checks_can_fail`` plants a defect and watches it fail. Pattern: ``tests/test_od_arms_cannot_reach_the_live_desk.py``.
The module is also named in ``REVIEW_MODULES`` of ``tests/test_eod_review_cannot_reach_the_live_desk.py``, the guard of the one reader
of ``position_price_snapshot``.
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
NEW_MODULE = "tbot.research.daily_invariants"

LIVE_ORDER_PATH = (
    "tbot.engine", "tbot.risk", "tbot.paper_trading.risk", "tbot.broker", "tbot.capital", "tbot.money",
    "tbot.paper_trading.compute.long_term", "tbot.compute.decision", "tbot.compute.money_gate",
    "tbot.shadow_learning.compute.signal_desk", "tbot.shadow_learning.compute.opening_drive",
    "tbot.shadow_learning.compute.macd_rsi", "tbot.compute.contract_selection",
)
NEVER_IMPORT_IT = (*LIVE_ORDER_PATH, "tbot.app", "tbot.web")
NEVER_LOADED_BY_THE_BOT = ("tbot.research.daily_invariants", "tbot.research.eod_review")


def _module_name(path: pathlib.Path) -> str:
    parts = list(path.relative_to(SRC).with_suffix("").parts)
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


def _sources(root: pathlib.Path = SRC_TBOT):
    for path in sorted(root.rglob("*.py")):
        yield _module_name(path), path


def direct_importers(target: str, sources) -> list[str]:
    found = []
    for name, path in sources:
        if not any(_under(name, prefix) for prefix in NEVER_IMPORT_IT):
            continue
        for module, line in _imports(path):
            if _under(module, target):
                found.append(f"{name}:{line} imports {module}")
    return found


def transitive_importers(target: str, sources) -> list[str]:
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
                if _under(nxt, target):
                    return True
                stack.append(nxt)
        return False

    return [name for name, _ in sources if any(_under(name, p) for p in NEVER_IMPORT_IT) and reaches(name)]


def test_the_module_exists_beside_the_other_research_tools():
    assert (SRC_TBOT / "research" / "daily_invariants.py").exists()
    assert (ROOT / "scripts" / "eod_review.py").exists()


def test_no_live_order_module_imports_the_daily_invariants_directly():
    assert direct_importers(NEW_MODULE, _sources()) == []


def test_no_live_order_module_transitively_imports_the_daily_invariants():
    assert transitive_importers(NEW_MODULE, _sources()) == []


def test_the_module_imports_no_order_submit_and_no_settings_write():
    forbidden = ("tbot.broker", "tbot.storage.config_sync", "tbot.capital", "tbot.engine", "tbot.web", "tbot.paper_trading.web",
                 "tbot.app", "tbot.llm", "tbot.shadow_learning.compute", "tbot.risk", "tbot.paper_trading.risk",
                 "tbot.paper_trading.compute", "tbot.storage.shadow", "tbot.storage.db")
    for module, line in _imports(SRC_TBOT / "research" / "daily_invariants.py"):
        assert not any(_under(module, f) for f in forbidden), f"daily_invariants.py:{line} imports {module}"


def test_the_review_guard_names_the_new_module():
    """The guard of the one allowed reader of ``position_price_snapshot`` covers this module too, and it is checked in the same way."""
    text = (ROOT / "tests" / "test_eod_review_cannot_reach_the_live_desk.py").read_text()
    assert '"tbot.research.daily_invariants"' in text, "REVIEW_MODULES does not name the invariants module"


def test_the_bot_loaded_the_invariants_module():
    """``tbot.app`` is the bot's own entry. A fresh interpreter that imports it loads neither the invariants module nor the review."""
    code = "\n".join([
        "import sys, json",
        f"sys.path.insert(0, {str(SRC)!r})",
        "import tbot, tbot.app",
        f"names = {list(NEVER_LOADED_BY_THE_BOT)!r}",
        "bad = sorted(m for m in sys.modules if any(m == n or m.startswith(n + '.') for n in names))",
        "print(json.dumps({'file': tbot.__file__, 'bad': bad}))",
    ])
    run = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, check=False, timeout=300)
    assert run.returncode == 0, run.stderr
    answer = json.loads(run.stdout.strip().splitlines()[-1])
    assert answer["file"].startswith(str(SRC)), "the child tested another checkout"
    assert answer["bad"] == [], answer["bad"]


def test_the_checks_can_fail(tmp_path):
    """A planted order module that imports the module is found, directly and through a middleman."""
    evil = tmp_path / "tbot" / "engine.py"
    evil.parent.mkdir(parents=True)
    evil.write_text("from tbot.research import daily_invariants\n")
    middle = tmp_path / "tbot" / "helper.py"
    middle.write_text("import tbot.research.daily_invariants\n")
    chained = tmp_path / "tbot" / "app.py"
    chained.write_text("import tbot.helper\n")

    def sources():
        for path in sorted((tmp_path / "tbot").glob("*.py")):
            yield f"tbot.{path.stem}", path

    assert direct_importers(NEW_MODULE, sources()), "the direct check missed a planted import"
    assert transitive_importers(NEW_MODULE, sources()), "the transitive check missed a planted import"
    assert direct_importers(NEW_MODULE, [("tbot.app", chained)]) == []
