"""The nightly's modules import nothing that can open a connection or place an order
(LEARNING-LOOP T1.0, read from the actual syntax trees).

The runtime half is in ``test_rule_loop_nightly.py`` (a fixture run with every socket call refused,
the live inputs unchanged byte for byte, writes only in three places) and in
``test_rules_package_cannot_reach_the_live_desk.py`` (a fresh interpreter importing every module of
the package). This file is the static half: the modules that make up the nightly never name a
network library, a broker, the engine, the app, the dashboard or a model client.
"""
from __future__ import annotations

import ast
import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "src" / "tbot" / "shadow_learning" / "rules" / "research"
NIGHTLY_MODULES = ("nightly.py", "stage_engine.py", "report.py", "loop_db.py", "gates.py",
                   "exit_record.py", "macd_cross_record.py", "learner.py", "drift.py")

COVERED_BY_THE_PACKAGE_TEST = ("inputs.py", "replay.py", "runner.py")
"""Modules the nightly imports that are not in the list above. Their names are not in the static
checks here, and each is covered by ``test_rules_package_cannot_reach_the_live_desk.py``, which
imports every module of the package in a fresh interpreter and fails when a forbidden module
loads. A module the nightly imports must be in one list or the other
(``test_a_module_the_nightly_imports_was_left_out_of_both_boundary_lists``)."""

NETWORK = {"socket", "ssl", "http", "urllib", "urllib3", "requests", "httpx", "aiohttp",
           "websocket", "websockets", "ftplib", "smtplib", "telnetlib", "xmlrpc"}
FORBIDDEN_TBOT = ("tbot.engine", "tbot.app", "tbot.capital", "tbot.broker", "tbot.web",
                  "tbot.paper_trading.web", "tbot.llm", "tbot.storage.config_sync",
                  "tbot.storage.postgres", "tbot.data.databento", "tbot.data.webull_chain")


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


def test_a_module_the_nightly_imports_was_left_out_of_both_boundary_lists():
    """G12 review F5: the nightly came to import ``macd_cross_record.py`` and the static checks
    below never named it. Every module of this package that a listed module imports is in
    ``NIGHTLY_MODULES`` (read for network libraries, the desk and processes) or in
    ``COVERED_BY_THE_PACKAGE_TEST`` (loaded in a fresh interpreter by another test)."""
    own = "tbot.shadow_learning.rules.research."
    named = set(NIGHTLY_MODULES) | set(COVERED_BY_THE_PACKAGE_TEST)
    missing: dict[str, list[str]] = {}
    for name in NIGHTLY_MODULES:
        for imported in _imports(PACKAGE / name):
            if not imported.startswith(own):
                continue
            module = imported[len(own):].split(".")[0] + ".py"
            if (PACKAGE / module).exists() and module not in named:
                missing.setdefault(module, []).append(name)
    assert missing == {}, (
        f"modules the nightly imports that no boundary list names: {missing}")
    assert set(NIGHTLY_MODULES).isdisjoint(COVERED_BY_THE_PACKAGE_TEST)
    for module in COVERED_BY_THE_PACKAGE_TEST:
        assert (PACKAGE / module).exists(), f"{module} is listed and is not in the package"


@pytest.mark.parametrize("name", NIGHTLY_MODULES)
def test_a_nightly_module_imported_a_network_library(name):
    bad = [m for m in _imports(PACKAGE / name) if m.split(".")[0] in NETWORK]
    assert bad == []


@pytest.mark.parametrize("name", NIGHTLY_MODULES)
def test_a_nightly_module_imported_the_desk_a_broker_or_a_model(name):
    bad = [m for m in _imports(PACKAGE / name)
           if any(m == f or m.startswith(f + ".") for f in FORBIDDEN_TBOT)]
    assert bad == []


def test_the_nightly_ran_a_program_other_than_the_swap_reading():
    # the one subprocess is `sysctl -n vm.swapusage`; nothing else may start a process
    for name in NIGHTLY_MODULES:
        tree = ast.parse((PACKAGE / name).read_text())
        calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
                 and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name)
                 and n.func.value.id in ("subprocess", "os")
                 and n.func.attr in ("run", "Popen", "call", "check_output", "system", "popen")]
        if name != "nightly.py":
            assert calls == [], name
            continue
        assert len(calls) == 1
        args = calls[0].args[0]
        assert [ast.literal_eval(a) for a in args.elts] == ["sysctl", "-n", "vm.swapusage"]


def test_the_nightly_opened_a_file_for_writing_outside_a_helper_that_takes_its_folder():
    # every write goes through loop_db (a connection on out_dir), report._write_atomic (a path
    # under out_dir) or the registry's own store; nothing builds a path from ~ or the home folder
    for name in NIGHTLY_MODULES:
        text = (PACKAGE / name).read_text()
        assert "expanduser" not in text and "Path.home" not in text, name
        assert ".trading-bot" not in text.replace('"""', ""), name
