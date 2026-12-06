"""The evening comparison must never reach a real order, and the bot must load only its boot line (W3, 27 Nov 2026).

``tbot.research.evening_arms``, ``paper_changes``, ``change_response``, ``target_record`` and ``cycle_spots`` are offline research code: they IMPORT the live exit
function (``long_term_exits.decide``) and the exit rules (``tbot.risk.exits``) to replay a decision, which is a pure function and never an order, and they
import no engine, no app, no broker, no settings writer, no dashboard and no model layer. Nothing in the order path imports them, directly or through
another module, and the bot's own process (started the way the LaunchAgent starts it) loads none of them. The ONE module of this build the bot loads is
``tbot.ops.build_id`` (the boot line and the token on the first ``process start`` row): it imports no ``tbot`` module and no network or process library, and
opens files only for reading. The two process checks run in a fresh child interpreter on ``sys.modules``: a static walk is not the test for that. Each check
takes what it looks at, so ``test_the_checks_can_fail`` plants a defect and watches it fail. Patterns: ``tests/test_what_if_ladder_cannot_reach_the_live_desk.py``.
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
MODULES = ("tbot.research.evening_arms", "tbot.research.paper_changes", "tbot.research.change_response", "tbot.research.target_record",
           "tbot.research.cycle_spots")
FILES = [SRC / (m.replace(".", "/") + ".py") for m in MODULES]
BUILD_ID = SRC_TBOT / "ops" / "build_id.py"

LIVE_ORDER_PATH = (
    "tbot.engine", "tbot.risk", "tbot.paper_trading", "tbot.broker", "tbot.capital", "tbot.money",
    "tbot.compute.decision", "tbot.compute.money_gate", "tbot.compute.contract_selection",
    "tbot.shadow_learning.compute", "tbot.llm",
)
NEVER_IMPORT_IT = (*LIVE_ORDER_PATH, "tbot.app", "tbot.web")
FORBIDDEN_IMPORTS = (
    "tbot.engine", "tbot.app", "tbot.capital", "tbot.money", "tbot.storage.config_sync", "tbot.storage.config_table", "tbot.ops.change_ledger",
    "tbot.web", "tbot.paper_trading.web", "tbot.llm", "tbot.shadow_learning.compute", "tbot.compute.decision",
    "tbot.compute.money_gate", "tbot.compute.contract_selection", "tbot.broker", "sqlite3", "subprocess", "socket", "requests", "httpx", "urllib",
)
NETWORK_OR_PROCESS = ("subprocess", "socket", "requests", "httpx", "urllib", "http", "asyncio", "multiprocessing", "threading", "sqlite3")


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


def test_the_evening_modules_exist_beside_the_other_research_tools():
    for path in (*FILES, BUILD_ID, ROOT / "scripts" / "daily_rule_review.py"):
        assert path.exists(), path


def test_no_live_order_module_imports_the_evening_modules_directly():
    assert direct_importers(MODULES, _sources()) == []


def test_no_live_order_module_transitively_imports_the_evening_modules():
    assert transitive_importers(MODULES, _sources()) == []


def test_the_evening_modules_import_no_order_submit_no_settings_write_and_no_ledger():
    for path in FILES:
        for module, line in _imports(path):
            assert not any(_under(module, f) for f in FORBIDDEN_IMPORTS), f"{path.name}:{line} imports {module}"


def _child(code_body: str, timeout: int = 600) -> dict:
    code = "\n".join(["import sys, json", f"sys.path.insert(0, {str(SRC)!r})", code_body])
    run = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, check=False, timeout=timeout)
    assert run.returncode == 0, run.stderr
    answer = json.loads(run.stdout.strip().splitlines()[-1])
    assert answer["file"].startswith(str(SRC)), "the child tested another checkout"
    return answer


def test_a_fresh_interpreter_that_imports_the_evening_modules_loads_no_order_path():
    """They load the exit function, the exit rules and the fee schedule and nothing of the engine, the app, the settings writer, the dashboard, the model
    layer or a venue adapter."""
    answer = _child("\n".join([
        "import tbot, importlib",
        f"for name in {list(MODULES)!r}:", "    importlib.import_module(name)",
        "bad = sorted(m for m in sys.modules if m.startswith('tbot') and any(",
        f"    m == p or m.startswith(p + '.') for p in {['tbot.engine', 'tbot.app', 'tbot.web', 'tbot.paper_trading.web', 'tbot.llm', 'tbot.capital', 'tbot.storage.config_sync', 'tbot.storage.config_table', 'tbot.ops.change_ledger', 'tbot.shadow_learning.compute']!r}))",
        "broker = sorted(m for m in sys.modules if m.startswith('tbot.broker') and m not in ('tbot.broker', 'tbot.broker.base', 'tbot.broker.fees'))",
        "print(json.dumps({'file': tbot.__file__, 'bad': bad, 'broker': broker}))"]))
    assert answer["bad"] == [], answer["bad"]
    assert answer["broker"] == [], answer["broker"]


def test_the_bot_loaded_the_evening_research_modules():
    """``tbot.app`` is the bot's own entry (the LaunchAgent runs ``python -m tbot.app``): a fresh interpreter that imports it loads none of the five research
    modules. The ONE module of this build it does load is ``tbot.ops.build_id`` (the boot line and the token)."""
    answer = _child("\n".join([
        "import tbot, tbot.app",
        f"names = {list(MODULES)!r}",
        "bad = sorted(m for m in sys.modules if any(m == n or m.startswith(n + '.') for n in names))",
        "print(json.dumps({'file': tbot.__file__, 'bad': bad, 'build_id': 'tbot.ops.build_id' in sys.modules}))"]))
    assert answer["bad"] == [], answer["bad"]
    assert answer["build_id"] is True, "the boot line is wired into the application"


def test_the_one_bot_loaded_module_imports_no_tbot_module_and_no_network_or_process_library():
    for module, line in _imports(BUILD_ID):
        assert not module.startswith("tbot"), f"build_id.py:{line} imports {module}"
        assert module.split(".")[0] not in NETWORK_OR_PROCESS, f"build_id.py:{line} imports {module}"


def test_the_one_bot_loaded_module_opens_files_only_to_read():
    """Every ``open`` call in ``build_id.py`` names the mode ``"rb"``, and the module names no write, delete or rename."""
    tree = ast.parse(BUILD_ID.read_text(encoding="utf-8"))
    opens = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "open"]
    assert opens, "the check saw no open call: it is looking at nothing"
    for call in opens:
        mode = call.args[1] if len(call.args) > 1 else None
        assert isinstance(mode, ast.Constant) and mode.value == "rb", f"build_id.py:{call.lineno} opens a file for more than reading"
    attributes = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    for banned in ("write", "write_text", "write_bytes", "unlink", "rename", "replace", "mkdir", "rmdir", "touch", "chmod", "system", "popen", "Popen", "run"):
        assert banned not in attributes, banned


def test_the_evening_modules_have_no_order_vocabulary():
    banned_calls = {"submit", "OrderIntent", "place_order", "cancel_order", "replace_order"}
    for path in FILES:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call):
                f = node.func
                called = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else None
                assert called not in banned_calls, f"{path.name}:{node.lineno} calls {called}"


WRITE_SQL = re.compile(r"\b(INSERT\s+(?:OR\s+\w+\s+)?INTO|UPDATE|DELETE\s+FROM|REPLACE\s+INTO|DROP|ALTER|CREATE)\b", re.I)


def test_the_evening_modules_hold_no_sql_write():
    """The only SQL any of them holds is the one SELECT of ``cycle_spots`` (the chain rows of a day): no statement of the five writes."""
    seen_select = False
    for path in FILES:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and len(node.value) >= 25:
                text = node.value
                if re.match(r"\s*SELECT\b", text, re.I):
                    seen_select = True
                assert not re.match(r"\s*(INSERT|UPDATE|DELETE|REPLACE|DROP|ALTER|CREATE)\b", text, re.I), (path.name, text[:80])
    assert seen_select, "the check saw no SELECT in cycle_spots: it is looking at nothing"


def test_the_checks_can_fail(tmp_path):
    """A planted order module that imports one of the five is found, directly and through a middleman."""
    (tmp_path / "tbot").mkdir()
    evil = tmp_path / "tbot" / "engine.py"
    evil.write_text("from tbot.research import evening_arms\n")
    middle = tmp_path / "tbot" / "helper.py"
    middle.write_text("import tbot.research.target_record\n")
    chained = tmp_path / "tbot" / "app.py"
    chained.write_text("import tbot.helper\n")

    def sources():
        for path in sorted((tmp_path / "tbot").glob("*.py")):
            yield f"tbot.{path.stem}", path

    assert direct_importers(MODULES, sources()), "the direct check missed a planted import"
    assert transitive_importers(MODULES, sources()), "the transitive check missed a planted import"
    assert direct_importers(MODULES, [("tbot.app", chained)]) == []
