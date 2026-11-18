"""The pre-registration modules cannot spend money, open a connection or reach the desk
(LEARNING-LOOP T2.3, plan section 7 rules 3 and 4).

``prereg`` (the draw and the hash), ``prereg_store`` (the append-only record and the purchase
guard) and ``prereg_frame`` (the tape reader) are read from the actual syntax trees for what they
import, and loaded in a fresh interpreter for what they pull in. A guard that could itself buy
data would be the one place the rule "no purchase before a pre-registration" fails; the guard
reads files and answers yes or no, and nothing more.
"""
from __future__ import annotations

import ast
import json
import pathlib
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
PACKAGE = SRC / "tbot" / "shadow_learning" / "rules" / "research"
MODULES = ("prereg.py", "prereg_store.py", "prereg_frame.py")
DOTTED = [f"tbot.shadow_learning.rules.research.{name[:-3]}" for name in MODULES]

NETWORK = {"socket", "ssl", "http", "urllib", "urllib3", "requests", "httpx", "aiohttp",
           "websocket", "websockets", "ftplib", "smtplib", "telnetlib", "xmlrpc", "subprocess"}
FORBIDDEN_TBOT = ("tbot.engine", "tbot.app", "tbot.capital", "tbot.broker", "tbot.web",
                  "tbot.paper_trading.web", "tbot.llm", "tbot.storage.config_sync",
                  "tbot.storage.postgres", "tbot.storage.db", "tbot.data.databento",
                  "tbot.data.databento_cli", "tbot.data.webull_chain")
"""What the three modules may not import themselves (read from their syntax trees)."""
NEVER_LOADED = tuple(m for m in FORBIDDEN_TBOT
                     if m not in ("tbot.storage.db", "tbot.storage.postgres", "tbot.broker"))
"""What may not be loaded at all, however it is reached. The storage modules are left out: the
rules package already imports them through ``tbot.config`` (checked by
``test_rules_package_cannot_reach_the_live_desk``). ``tbot.broker`` is named below with its two
allowed modules."""


def _imports(path: pathlib.Path) -> list[str]:
    tree = ast.parse(path.read_text(), filename=str(path))
    out: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out.extend(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            out.append(node.module)
            out.extend(f"{node.module}.{a.name}" for a in node.names)
    return out


@pytest.mark.parametrize("name", MODULES)
def test_a_pre_registration_module_imported_a_network_library(name):
    assert [m for m in _imports(PACKAGE / name) if m.split(".")[0] in NETWORK] == []


@pytest.mark.parametrize("name", MODULES)
def test_a_pre_registration_module_imported_the_desk_a_broker_a_model_or_the_vendor(name):
    bad = [m for m in _imports(PACKAGE / name)
           if any(m == f or m.startswith(f + ".") for f in FORBIDDEN_TBOT)]
    assert bad == []


@pytest.mark.parametrize("name", ("prereg.py", "prereg_store.py"))
def test_the_record_or_the_draw_opened_a_database(name):
    """The record is files; the guard never reads the live ledger or the spend table."""
    assert [m for m in _imports(PACKAGE / name) if m.split(".")[0] == "sqlite3"] == []


@pytest.mark.parametrize("name", MODULES)
def test_a_pre_registration_module_wrote_where_it_may_not(name):
    """Only the record's own module opens a file for writing; the other two never do."""
    tree = ast.parse((PACKAGE / name).read_text())
    writers = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            fn = node.func
            label = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", "")
            if label in {"write_text", "write_bytes", "unlink", "rmdir", "rename", "replace",
                         "remove", "rmtree"}:
                writers.append((label, node.lineno))
            if (label == "open" and len(node.args) > 1 and isinstance(node.args[1], ast.Constant)
                    and set(str(node.args[1].value)) & set("wax+")):
                writers.append(("open", node.lineno))
    if name == "prereg_store.py":
        assert all(label not in {"unlink", "rmdir", "rename", "replace", "remove", "rmtree"}
                   for label, _ in writers), writers
    else:
        assert writers == [], writers


def test_importing_the_pre_registration_loads_nothing_that_can_spend_or_trade():
    code = "\n".join([
        "import sys, json, importlib",
        f"sys.path.insert(0, {str(SRC)!r})",
        "import tbot",
        f"for name in {DOTTED!r}:",
        "    importlib.import_module(name)",
        "print(json.dumps({'where': tbot.__file__, 'loaded': sorted(sys.modules)}))",
    ])
    done = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True,
                          timeout=300, check=False)
    assert done.returncode == 0, done.stderr
    report = json.loads(done.stdout.strip().splitlines()[-1])
    assert pathlib.Path(report["where"]).resolve() == (SRC / "tbot" / "__init__.py").resolve()
    loaded = report["loaded"]
    bad = [m for m in loaded if m.startswith("tbot") and any(
        m == f or m.startswith(f + ".") for f in (*NEVER_LOADED, "tbot.broker.simulator",
                                                  "tbot.broker.webull"))]
    assert bad == []
    assert "httpx" not in loaded


def test_the_running_bot_loaded_a_pre_registration_module():
    code = "\n".join([
        "import sys, json, importlib",
        f"sys.path.insert(0, {str(SRC)!r})",
        "import tbot",
        "for name in ['tbot.app', 'tbot.engine', 'tbot.web.api',"
        " 'tbot.paper_trading.web.long_term_view']:",
        "    importlib.import_module(name)",
        "print(json.dumps({'where': tbot.__file__, 'loaded': sorted(m for m in sys.modules "
        "if 'prereg' in m)}))",
    ])
    done = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True,
                          timeout=600, check=False)
    assert done.returncode == 0, done.stderr
    report = json.loads(done.stdout.strip().splitlines()[-1])
    assert pathlib.Path(report["where"]).resolve() == (SRC / "tbot" / "__init__.py").resolve()
    assert report["loaded"] == []
