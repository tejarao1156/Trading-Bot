"""The what-if re-grade must never reach a real order, and the bot must never load it (25 Nov 2026).

``tbot.research.what_if_ladder`` replays the live exit functions on recorded rows; ``tbot.research.what_if_grade_store`` writes
the side file; ``scripts/what_if_regrade.py`` is the command. They IMPORT the exit functions (``should_exit``, ``decide``:
pure decisions, never an order) and the fee schedule, and they never import an order submit, the engine, the app, the
settings writer, the dashboard or the model layer. Nothing in the real or paper order path imports them, directly or through
another module, and the bot's own process (started the way the LaunchAgent starts it) loads neither. The two process checks
run in a fresh child interpreter on ``sys.modules``: a static walk is not the test for that. Each check takes what it looks
at, so ``test_the_checks_can_fail`` plants a defect and watches it fail. Patterns:
``tests/test_od_arms_cannot_reach_the_live_desk.py`` and ``tests/test_rules_package_cannot_reach_the_live_desk.py``.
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
MODULES = ("tbot.research.what_if_ladder", "tbot.research.what_if_grade_store")
FILES = [SRC_TBOT / "research" / "what_if_ladder.py", SRC_TBOT / "research" / "what_if_grade_store.py",
         ROOT / "scripts" / "what_if_regrade.py"]

LIVE_ORDER_PATH = (
    "tbot.engine", "tbot.risk", "tbot.paper_trading", "tbot.broker", "tbot.capital", "tbot.money",
    "tbot.compute.decision", "tbot.compute.money_gate", "tbot.compute.contract_selection",
    "tbot.shadow_learning.compute", "tbot.llm",
)
NEVER_IMPORT_IT = (*LIVE_ORDER_PATH, "tbot.app", "tbot.web")
FORBIDDEN_IMPORTS = (
    "tbot.engine", "tbot.app", "tbot.capital", "tbot.money", "tbot.storage.config_sync", "tbot.storage.config_table",
    "tbot.web", "tbot.paper_trading.web", "tbot.llm", "tbot.shadow_learning.compute", "tbot.compute.decision",
    "tbot.compute.money_gate", "tbot.compute.contract_selection", "tbot.broker.webull", "tbot.broker.simulator",
)
"""``tbot.broker`` itself is not listed: ``tbot.broker.base`` (the types) and ``tbot.broker.fees`` (the schedule) are the two
modules of it the replay needs, and the process check below holds every other broker module out."""
ALLOWED_BROKER = frozenset({"tbot.broker", "tbot.broker.base", "tbot.broker.fees"})
NEVER_LOADED_BY_THE_BOT = MODULES


def _module_name(path: pathlib.Path) -> str:
    parts = list(path.relative_to(SRC).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _under(name: str, prefix: str) -> bool:
    return name == prefix or name.startswith(prefix + ".")


def _imports(path: pathlib.Path) -> list[tuple[str, int]]:
    out: list[tuple[str, int]] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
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
    """The order-path modules that import one of ``targets`` by name."""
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


def test_the_re_grade_exists_beside_the_other_research_tools():
    for path in FILES:
        assert path.exists(), path


def test_no_live_order_module_imports_the_re_grade_directly():
    assert direct_importers(MODULES, _sources()) == []


def test_no_live_order_module_transitively_imports_the_re_grade():
    assert transitive_importers(MODULES, _sources()) == []


def test_the_re_grade_imports_no_order_submit_and_no_settings_write():
    for path in FILES:
        for module, line in _imports(path):
            assert not any(_under(module, f) for f in FORBIDDEN_IMPORTS), f"{path.name}:{line} imports {module}"
            if _under(module, "tbot.broker"):
                assert module in ALLOWED_BROKER, f"{path.name}:{line} imports {module}"


def _child(code_body: str, timeout: int = 600) -> dict:
    code = "\n".join(["import sys, json", f"sys.path.insert(0, {str(SRC)!r})", code_body])
    run = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, check=False, timeout=timeout)
    assert run.returncode == 0, run.stderr
    answer = json.loads(run.stdout.strip().splitlines()[-1])
    assert answer["file"].startswith(str(SRC)), "the child tested another checkout"
    return answer


def test_a_fresh_interpreter_that_imports_the_re_grade_loads_no_order_path():
    """The modules load the exit functions and the fee schedule and nothing of the engine, the app, the settings writer,
    the dashboard, the model layer or a venue adapter."""
    answer = _child("\n".join([
        "import tbot, importlib",
        f"for name in {list(MODULES)!r}:", "    importlib.import_module(name)",
        "bad = sorted(m for m in sys.modules if m.startswith('tbot') and any(",
        f"    m == p or m.startswith(p + '.') for p in {list(FORBIDDEN_IMPORTS)!r}))",
        "broker = sorted(m for m in sys.modules if m.startswith('tbot.broker')"
        f" and m not in {sorted(ALLOWED_BROKER)!r})",
        "print(json.dumps({'file': tbot.__file__, 'bad': bad, 'broker': broker}))"]))
    assert answer["bad"] == [], answer["bad"]
    assert answer["broker"] == [], answer["broker"]


def test_the_bot_loaded_the_re_grade():
    """``tbot.app`` is the bot's own entry (the LaunchAgent runs ``python -m tbot.app``): a fresh interpreter that imports it
    loads neither module."""
    answer = _child("\n".join([
        "import tbot, tbot.app",
        f"names = {list(NEVER_LOADED_BY_THE_BOT)!r}",
        "bad = sorted(m for m in sys.modules if any(m == n or m.startswith(n + '.') for n in names))",
        "print(json.dumps({'file': tbot.__file__, 'bad': bad}))"]))
    assert answer["bad"] == [], answer["bad"]


def test_the_re_grade_has_no_order_vocabulary():
    banned_calls = {"submit", "OrderIntent", "place_order", "cancel_order", "replace_order"}
    for path in FILES:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call):
                f = node.func
                called = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else None
                assert called not in banned_calls, f"{path.name}:{node.lineno} calls {called}"


WRITE_SQL = re.compile(r"\b(INSERT\s+(?:OR\s+\w+\s+)?INTO|UPDATE|DELETE\s+FROM|REPLACE\s+INTO|DROP|ALTER|CREATE)\b", re.I)


def _statements(tree: ast.AST) -> list[str]:
    """Every string a module builds, folded: a plain constant, or an f-string as written (its fields as `{name}`)."""
    inside = {id(part) for node in ast.walk(tree) if isinstance(node, ast.JoinedStr) for part in ast.walk(node)
              if part is not node}
    out = []
    for node in ast.walk(tree):
        if id(node) in inside:
            continue
        if isinstance(node, ast.JoinedStr):
            out.append(ast.unparse(node))
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            out.append(node.value)
    return out


OWN_TABLES = ("what_if_grade", "{TABLE}", "{_META}")


def test_the_re_grade_writes_only_its_own_tables():
    """The ladder module and the script hold no SQL write at all; the store's writes name its own two tables only."""
    seen_write = False
    for path in FILES:
        for text in _statements(ast.parse(path.read_text(encoding="utf-8"))):
            if not WRITE_SQL.search(text) or len(text) < 25:
                continue                                         # a word in a sentence, not a statement
            if path.name == "what_if_grade_store.py":
                seen_write = True
                assert any(own in text for own in OWN_TABLES), (path.name, text[:80])
            else:
                assert not re.match(r"\s*f?['\"]*\s*(INSERT|UPDATE|DELETE|REPLACE|DROP|ALTER|CREATE)\b", text, re.I), (
                    path.name, text[:80])
    assert seen_write, "the check saw no write in the store: it is looking at nothing"


def test_the_checks_can_fail(tmp_path):
    """A planted order module that imports the re-grade is found, directly and through a middleman."""
    (tmp_path / "tbot").mkdir()
    evil = tmp_path / "tbot" / "engine.py"
    evil.write_text("from tbot.research import what_if_ladder\n")
    middle = tmp_path / "tbot" / "helper.py"
    middle.write_text("import tbot.research.what_if_grade_store\n")
    chained = tmp_path / "tbot" / "app.py"
    chained.write_text("import tbot.helper\n")

    def sources():
        for path in sorted((tmp_path / "tbot").glob("*.py")):
            yield f"tbot.{path.stem}", path

    assert direct_importers(MODULES, sources()), "the direct check missed a planted import"
    assert transitive_importers(MODULES, sources()), "the transitive check missed a planted import"
    assert direct_importers(MODULES, [("tbot.app", chained)]) == []
