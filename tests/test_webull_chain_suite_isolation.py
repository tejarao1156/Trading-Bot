"""The suite never arms a Webull DATA reader from the operator's environment.

WB-2 verifier round 4, B1: ``tests/test_measure_webull_chain.py`` executed
``scripts/measure_webull_chain.py`` at collection, the script loaded the
operator's real ``.env`` with python-dotenv at ITS import, and 9 unrelated
tests then built an armed Webull DATA reader for ``api.webull.com`` -- the
production host that also takes real-money orders. Nothing dialled it in that
run. Nothing stopped it either.

The tests here are the regression guard for that, in three layers: no module
loads ``.env`` at import (the root cause); the suite blanks every Webull DATA
switch and setting before each test (the prevention); and the suite fails any
test that builds a reader from a host or key it inherited (the alarm). The
last two are proved in a separate pytest process, against a copy of the real
``conftest.py`` and an operator-shaped ``.env`` with dummy values, so this
process never holds anything that could arm a reader.
"""
from __future__ import annotations

import ast
import os
import pathlib
import subprocess
import sys
import xml.etree.ElementTree as ET

from tests.offline_support import load_tolerant_timeout

REPO = pathlib.Path(__file__).resolve().parents[1]


def _import_time_nodes(tree: ast.Module):
    """Every node that runs when the module is imported: the module body and
    class bodies, never a function body or a lambda."""
    def walk(node):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                             ast.Lambda)):
            return
        yield node
        for child in ast.iter_child_nodes(node):
            yield from walk(child)

    for stmt in tree.body:
        yield from walk(stmt)


def _env_writes_at_import(path: pathlib.Path) -> list[str]:
    found = []
    for node in _import_time_nodes(ast.parse(path.read_text())):
        if isinstance(node, ast.Call):
            f = node.func
            name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", None)
            if name in ("load_dotenv", "putenv"):
                found.append(f"{node.lineno}: {name}()")
            if (isinstance(f, ast.Attribute)
                    and name in ("update", "setdefault", "pop", "clear")
                    and isinstance(f.value, ast.Attribute)
                    and f.value.attr == "environ"):
                found.append(f"{node.lineno}: environ.{name}()")
        if isinstance(node, (ast.Assign, ast.AugAssign, ast.Delete)):
            targets = (node.targets if isinstance(node, (ast.Assign, ast.Delete))
                       else [node.target])
            for t in targets:
                if (isinstance(t, ast.Subscript)
                        and isinstance(t.value, ast.Attribute)
                        and t.value.attr == "environ"):
                    found.append(f"{node.lineno}: environ[...] write")
    return found


def test_a_module_loaded_the_operators_env_at_import():
    """No module in ``src/`` or ``scripts/`` may load ``.env`` or write
    ``os.environ`` when it is imported.

    Importing is not asking. A module that configures the process as a side
    effect of being imported configures whoever imports it -- a test
    collector, a verifier's probe, another script -- with the operator's
    credentials, before any guard has had a chance to run. Configuration is
    read inside ``main()`` (or ``build()``), where the caller chose to run."""
    offenders = {}
    for folder in ("src", "scripts"):
        for path in sorted((REPO / folder).rglob("*.py")):
            hits = _env_writes_at_import(path)
            if hits:
                offenders[str(path.relative_to(REPO))] = hits
    assert not offenders, (
        f"these modules change the environment when imported: {offenders}")


def test_a_script_read_the_env_with_a_different_parser_than_the_bot():
    """No module in ``src/`` or ``scripts/`` imports python-dotenv.

    The bot reads ``.env`` with ``tbot.storage.postgres.load_dotenv``, which
    deliberately keeps an inline ``#`` (a secret may contain one). python-dotenv
    strips it. On the operator's line 43 that difference is the difference
    between an endpoint the bot refuses and ``api.webull.com`` (WB-2 verifier
    round 4, N6): one file, two answers, depending on which program read it."""
    offenders = []
    for folder in ("src", "scripts"):
        for path in sorted((REPO / folder).rglob("*.py")):
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] == "dotenv":
                    offenders.append(f"{path.relative_to(REPO)}:{node.lineno}")
                if isinstance(node, ast.Import) and any(
                        a.name.split(".")[0] == "dotenv" for a in node.names):
                    offenders.append(f"{path.relative_to(REPO)}:{node.lineno}")
    assert not offenders, (
        f"python-dotenv is imported at {offenders}; use the bot's own loader")


def test_the_suite_ran_with_the_operators_webull_switches_live():
    """Inside a test, every Webull DATA switch and setting reads empty.

    Proves the blanking fixture is autouse and wired, not only that its body
    works: a fixture that exists but is never applied would leave these
    exactly as the shell or a collection-time import left them."""
    from conftest import WEBULL_DATA_SETTINGS, WEBULL_DATA_SWITCHES

    for name in (*WEBULL_DATA_SWITCHES, *WEBULL_DATA_SETTINGS):
        assert os.environ.get(name) == "", (
            f"{name}={os.environ.get(name)!r} inside a test")
    from tbot.data.webull_quotes import WebullQuotes
    assert WebullQuotes.from_env() is None


_OPERATOR_SHAPED_ENV = (
    "# dummy values only; the SHAPE of the operator's file, not its contents\n"
    "TBOT_WEBULL_QUOTES=1\n"
    "TBOT_WEBULL_CHAIN=1\n"
    "WEBULL_DATA_APP_KEY=dummy-data-key-not-real\n"
    "WEBULL_DATA_APP_SECRET=dummy-data-secret-not-real\n"
    # the line as the design (D5) says the operator must fix it: a bare host
    "WEBULL_DATA_ENDPOINT=api.webull.com\n"
)

# What the round-4 measurement script did, reproduced: load `.env` into the
# process at COLLECTION, before any fixture exists. Then, inside the test,
# what `build()` does: load it again and ask `from_env` with no mapping.
_INNER_PREAMBLE = '''\
import pathlib

from tbot.data.webull_quotes import WebullQuotes
from tbot.storage.postgres import load_dotenv

ENV = pathlib.Path(__file__).resolve().parents[{depth}] / ".env"
load_dotenv(ENV)
'''

_INNER_GUARDED = _INNER_PREAMBLE.format(depth=1) + '''

def test_a_build_after_a_collection_time_env_load():
    load_dotenv(ENV)
    assert WebullQuotes.from_env() is None, "the blanking fixture let it arm"
'''

# The same, in a directory whose conftest overrides the blanking fixture with
# a no-op: the prevention layer gone, so only the alarm stands between this
# test and an armed production reader.
_INNER_UNGUARDED_CONFTEST = '''\
import pytest


@pytest.fixture
def _no_ambient_webull_data():
    yield
'''

_INNER_UNGUARDED = _INNER_PREAMBLE.format(depth=2) + '''

def test_a_build_with_the_blanking_gone():
    load_dotenv(ENV)
    WebullQuotes.from_env()


def test_own_keys_but_an_inherited_production_host(monkeypatch):
    monkeypatch.setenv("WEBULL_DATA_APP_KEY", "a-key-this-test-set")
    monkeypatch.setenv("WEBULL_DATA_APP_SECRET", "a-secret-this-test-set")
    WebullQuotes.from_env()


def test_own_sandbox_host_but_inherited_keys(monkeypatch):
    monkeypatch.setenv("WEBULL_DATA_ENDPOINT", "api.sandbox.webull.com")
    WebullQuotes.from_env()
'''


def test_collecting_the_suite_armed_a_production_webull_reader(tmp_path):
    """The real ``conftest.py`` both prevents and catches B1.

    A separate pytest process runs two tests under a copy of this suite's own
    ``conftest.py``, beside an operator-shaped ``.env`` with dummy values that
    each test module loads at COLLECTION -- exactly what the round-4 script did.

    * Guarded: the blanking fixture must leave ``from_env()`` returning
      ``None`` even after ``build``'s own ``load_dotenv`` runs again inside the
      test. With the blanking gone, it arms a reader for ``api.webull.com``.
    * Unguarded: a sub-directory overrides the blanking fixture with a no-op,
      so ``from_env()`` does arm that reader. The alarm fixture must then fail
      the test. With the alarm gone, that test passes silently -- which is
      the round-4 suite exactly.

    Nothing is dialled: building a reader makes no request."""
    root = tmp_path / "inner"
    tests = root / "tests"
    unguarded = tests / "unguarded"
    unguarded.mkdir(parents=True)
    (root / ".env").write_text(_OPERATOR_SHAPED_ENV)
    # `pythonpath` in the ini, not PYTHONPATH: this checkout's path contains
    # ':', which PYTHONPATH would split, silently importing another
    # checkout's `tbot` instead of the code under test.
    (root / "pytest.ini").write_text(
        f"[pytest]\npythonpath = {REPO / 'src'}\n")
    (tests / "conftest.py").write_text((REPO / "tests" / "conftest.py").read_text())
    (tests / "test_guarded.py").write_text(_INNER_GUARDED)
    (unguarded / "conftest.py").write_text(_INNER_UNGUARDED_CONFTEST)
    (unguarded / "test_unguarded.py").write_text(_INNER_UNGUARDED)
    report = tmp_path / "inner.xml"

    env = {"PATH": os.environ.get("PATH", ""), "HOME": str(tmp_path),
           "TBOT_DATA_DIR": str(tmp_path / "data")}
    run = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:randomly",
         "-p", "no:cacheprovider", f"--junitxml={report}", "--rootdir",
         str(root), str(tests)],
        cwd=str(root), env=env, capture_output=True, text=True, timeout=load_tolerant_timeout(300))
    assert report.exists(), (run.stdout[-3000:], run.stderr[-3000:])

    outcomes: dict[str, str] = {}
    for case in ET.parse(report).getroot().iter("testcase"):
        kinds = [child.tag for child in case
                 if child.tag in ("failure", "error", "skipped")]
        text = " ".join((child.get("message") or "") + (child.text or "")
                        for child in case)
        outcomes[case.get("name")] = (kinds[0] if kinds else "passed", text)

    guarded = outcomes.get("test_a_build_after_a_collection_time_env_load")
    assert guarded is not None, outcomes
    assert guarded[0] == "passed", (
        "with an operator-shaped .env loaded at collection, a test built an "
        f"armed Webull DATA reader: {guarded[1][-800:]}")

    unguarded_case = outcomes.get("test_a_build_with_the_blanking_gone")
    assert unguarded_case is not None, outcomes
    assert unguarded_case[0] in ("error", "failure"), (
        "a test built a Webull DATA reader for api.webull.com from an "
        "endpoint it inherited, and the suite let it pass")
    assert "api.webull.com" in unguarded_case[1], unguarded_case[1][-800:]

    # Each half of the alarm on its own: an inherited production HOST with
    # keys the test set itself, and inherited KEYS on a host the test set.
    host_only = outcomes.get("test_own_keys_but_an_inherited_production_host")
    assert host_only is not None and host_only[0] in ("error", "failure"), (
        "a reader dialled an inherited production host with the test's own "
        f"keys, and the suite let it pass: {host_only}")
    keys_only = outcomes.get("test_own_sandbox_host_but_inherited_keys")
    assert keys_only is not None and keys_only[0] in ("error", "failure"), (
        "a reader was armed with inherited credentials on the test's own "
        f"sandbox host, and the suite let it pass: {keys_only}")
