"""The rule loop must never reach the live desk (LEARNING-LOOP T1.0, 17 Nov 2026).

``tbot.shadow_learning.rules`` holds the custom-rule format, its store and, later, a replay
of recorded data. It is shadow only. These three checks are the isolation tests of task
T1.0, written before any other module of the package:

1. A fresh interpreter that imports every module of the package loads no ``tbot.engine``,
   ``tbot.app``, ``tbot.capital``, ``tbot.storage.config_sync``, ``tbot.web*``, ``tbot.llm*``
   and no ``tbot.broker.*`` module other than ``base`` and ``fees``. This is checked on
   ``sys.modules`` of a real child process. A static walk is NOT the test for this: it reaches
   ``tbot.engine`` through storage modules that never run it.
2. Nothing the running bot loads (``tbot.app``, ``tbot.engine``, ``tbot.web``) imports
   anything from the package. Static, read from the actual syntax tree.
3. No module of the package imports ``tbot.research.replay_tier`` or names it as a string.

Each check is a function that takes what it looks at, so a test can plant a defect and watch
it fail. ``test_the_checks_can_fail`` does that.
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
SRC_TBOT = SRC / "tbot"
PACKAGE = "tbot.shadow_learning.rules"
PACKAGE_DIR = SRC_TBOT / "shadow_learning" / "rules"

FORBIDDEN_PREFIXES = (
    "tbot.engine", "tbot.app", "tbot.capital", "tbot.storage.config_sync",
    "tbot.web", "tbot.paper_trading.web", "tbot.llm", "tbot.broker",
)
"""Modules the package must never load. ``tbot.broker`` is here whole; the three names in
:data:`ALLOWED_BROKER` are the only exceptions (``tbot.broker`` is the parent package of the
other two, so it loads whenever they do). ``tbot.paper_trading.web`` is the dashboard view
``long_term`` moved to (``tests/test_a_boundary_test_kept_guarding_a_module_path_after_the_
module_moved.py`` requires every list that names ``tbot.web`` to name it too)."""

ALLOWED_BROKER = frozenset({"tbot.broker", "tbot.broker.base", "tbot.broker.fees"})


def _package_modules() -> list[str]:
    """Every module of the package, as a dotted name, read from the files on disk."""
    names = []
    for path in sorted(PACKAGE_DIR.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        parts = list(path.relative_to(SRC).with_suffix("").parts)
        if parts[-1] == "__init__":
            parts = parts[:-1]
        names.append(".".join(parts))
    return names


def _is_forbidden(name: str) -> bool:
    if name in ALLOWED_BROKER:
        return False
    return any(name == p or name.startswith(p + ".") for p in FORBIDDEN_PREFIXES)


def forbidden_modules_loaded(modules: list[str], *, before: str = "") -> tuple[str, list[str]]:
    """Import ``modules`` in a fresh isolated interpreter; return (its ``tbot`` path, bad names).

    ``-I`` ignores ``PYTHONPATH``, so this worktree's ``src`` is put first on ``sys.path``
    inside the child, before anything imports ``tbot``. The child prints where it found
    ``tbot`` so the parent can prove it tested this checkout and not another one.
    ``before`` is code run first (a test uses it to plant a defect).
    """
    code = "\n".join([
        "import sys, json, importlib",
        f"sys.path.insert(0, {str(SRC)!r})",
        before,
        "import tbot",
        f"for name in {modules!r}:",
        "    importlib.import_module(name)",
        "print(json.dumps({'where': tbot.__file__, 'loaded': sorted(sys.modules)}))",
    ])
    done = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True,
                          timeout=240, check=False)
    assert done.returncode == 0, done.stderr
    report = json.loads(done.stdout.strip().splitlines()[-1])
    bad = [m for m in report["loaded"] if m.startswith("tbot") and _is_forbidden(m)]
    return report["where"], bad


def rules_modules_loaded_by(targets: list[str], *, before: str = "") -> tuple[str, list[str]]:
    """Import ``targets`` in a fresh isolated interpreter; return (its ``tbot`` path, the
    ``tbot.shadow_learning.rules*`` modules that are loaded afterwards).

    This is check 2's runtime half: the static walk sees only DIRECT imports in three files,
    and the running bot loads hundreds of modules. If any of them reached the package through
    a chain of imports, the package would be in ``sys.modules`` here. ``before`` is code run
    first (a test uses it to plant a defect)."""
    code = "\n".join([
        "import sys, json, importlib",
        f"sys.path.insert(0, {str(SRC)!r})",
        before,
        "import tbot",
        f"for name in {targets!r}:",
        "    importlib.import_module(name)",
        "print(json.dumps({'where': tbot.__file__, 'loaded': sorted("
        "m for m in sys.modules if m == 'tbot.shadow_learning.rules' or "
        "m.startswith('tbot.shadow_learning.rules.'))}))",
    ])
    done = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True,
                          timeout=600, check=False)
    assert done.returncode == 0, done.stderr
    report = json.loads(done.stdout.strip().splitlines()[-1])
    return report["where"], report["loaded"]


BOT_ENTRY_POINTS = ["tbot.app", "tbot.engine", "tbot.web.api",
                    "tbot.paper_trading.web.long_term_view"]


def _imported_names(tree: ast.AST) -> list[str]:
    """Every dotted name a file imports (absolute only; a relative import is resolved by caller)."""
    out: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            out.append(node.module)
            out.extend(f"{node.module}.{alias.name}" for alias in node.names)
    return out


def _string_constants(tree: ast.AST) -> list[str]:
    return [n.value for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str)]


def _names_package(name: str) -> bool:
    return name == PACKAGE or name.startswith(PACKAGE + ".")


def _label(path: pathlib.Path) -> str:
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


def files_that_name_the_package(paths: list[pathlib.Path]) -> list[str]:
    """Files that import the rules package or name it in a string (e.g. ``import_module``)."""
    found = []
    for path in paths:
        tree = ast.parse(path.read_text(), filename=str(path))
        names = _imported_names(tree) + _string_constants(tree)
        if any(_names_package(n) for n in names):
            found.append(_label(path))
    return found


def files_that_name_the_replay_tier(paths: list[pathlib.Path]) -> list[str]:
    """Files that import ``tbot.research.replay_tier`` or contain the name as text."""
    found = []
    for path in paths:
        text = path.read_text()
        if "replay_tier" in text:
            found.append(_label(path))
    return found


def _bot_loaded_files() -> list[pathlib.Path]:
    """The dashboard (``web``, and ``paper_trading/web`` where ``long_term``'s view lives),
    the engine and the app: everything the running bot loads that must not know the package."""
    web = [p for folder in (SRC_TBOT / "web", SRC_TBOT / "paper_trading" / "web")
           for p in folder.rglob("*.py") if "__pycache__" not in p.parts]
    return [SRC_TBOT / "app.py", SRC_TBOT / "engine.py", *sorted(web)]


def _package_files() -> list[pathlib.Path]:
    return sorted(p for p in PACKAGE_DIR.rglob("*.py") if "__pycache__" not in p.parts)


# ======================================================================== check 1
def test_importing_every_module_of_the_rules_package_loads_nothing_that_can_place_an_order():
    """Fresh interpreter, ``sys.modules`` read after importing every module of the package."""
    modules = _package_modules()
    assert PACKAGE in modules, "the package is not where this test expects it"
    where, bad = forbidden_modules_loaded(modules)
    assert pathlib.Path(where).resolve() == (SRC_TBOT / "__init__.py").resolve(), (
        f"the child imported another checkout's tbot: {where}")
    assert bad == [], f"importing the rules package loaded {bad}"


# ======================================================================== check 2
def test_the_running_bot_imports_nothing_from_the_rules_package():
    """``tbot.app``, ``tbot.engine`` and ``tbot.web`` never import, or name, the package."""
    files = _bot_loaded_files()
    assert (SRC_TBOT / "app.py") in files and (SRC_TBOT / "engine.py") in files
    assert len(files) > 3, "the web package was not found"
    assert any("paper_trading" in p.parts for p in files), "paper_trading/web was not walked"
    assert files_that_name_the_package(files) == []


def test_importing_the_running_bot_loads_nothing_from_the_rules_package():
    """Child interpreter: import the app, the engine and the dashboard, then read ``sys.modules``.
    The static check above sees direct imports in three files only; this sees every chain."""
    where, loaded = rules_modules_loaded_by(BOT_ENTRY_POINTS)
    assert pathlib.Path(where).resolve() == (SRC_TBOT / "__init__.py").resolve(), (
        f"the child imported another checkout's tbot: {where}")
    assert loaded == [], f"importing the running bot loaded {loaded}"


# ======================================================================== check 3
def test_nothing_in_the_rules_package_names_the_replay_tier():
    """No module of the package imports ``tbot.research.replay_tier`` or mentions it."""
    files = _package_files()
    assert files, "the package holds no module"
    assert files_that_name_the_replay_tier(files) == []


# ============================================================ the checks can fail
def test_the_checks_can_fail(tmp_path):
    """A planted defect is seen by each check (the checks are not vacuous)."""
    # check 1: an interpreter that imports the engine first is reported.
    _, bad = forbidden_modules_loaded([PACKAGE], before="import tbot.capital")
    assert "tbot.capital" in bad

    # check 1: the two allowed broker modules are not reported, any other one is.
    _, bad = forbidden_modules_loaded([PACKAGE], before="import tbot.broker.base, tbot.broker.fees")
    assert bad == []
    _, bad = forbidden_modules_loaded([PACKAGE], before="import tbot.broker.simulator")
    assert "tbot.broker.simulator" in bad

    # check 2, runtime half: a bot module that reaches the package through ANY import is seen.
    _, loaded = rules_modules_loaded_by(["tbot.engine"],
                                        before="import tbot.shadow_learning.rules.schema")
    assert "tbot.shadow_learning.rules.schema" in loaded
    _, loaded = rules_modules_loaded_by(["tbot.shadow_learning.rules"])
    assert loaded == ["tbot.shadow_learning.rules"]

    # check 2: a file that imports the package, four ways, is reported; a clean file is not.
    planted = {
        "a.py": "import tbot.shadow_learning.rules.schema\n",
        "b.py": "from tbot.shadow_learning.rules import store\n",
        "c.py": "import importlib\nimportlib.import_module('tbot.shadow_learning.rules.intake')\n",
        "d.py": "from tbot.shadow_learning import rules\n",
    }
    for name, text in planted.items():
        path = tmp_path / name
        path.write_text(text)
        assert files_that_name_the_package([path]) == [str(path)], f"{name} was not seen"
    clean = tmp_path / "clean.py"
    clean.write_text("import json\nfrom tbot.shadow_learning.research import lab_gates\n")
    assert files_that_name_the_package([clean]) == []

    # check 3: the text is found as an import, as a string and in a comment.
    for i, text in enumerate(("import tbot.research.replay_tier\n",
                              "x = 'tbot.research.replay_tier'\n", "# replay_tier\n")):
        path = tmp_path / f"t{i}.py"
        path.write_text(text)
        assert files_that_name_the_replay_tier([path]) == [str(path)]
    assert files_that_name_the_replay_tier([clean]) == []


@pytest.mark.parametrize("name", ["tbot.engine", "tbot.app", "tbot.capital",
                                  "tbot.storage.config_sync", "tbot.web.api", "tbot.llm.shadow",
                                  "tbot.broker.simulator", "tbot.broker.webull",
                                  "tbot.paper_trading.web.long_term_view"])
def test_the_forbidden_list_names_what_it_should(name):
    assert _is_forbidden(name)


@pytest.mark.parametrize("name", ["tbot.broker", "tbot.broker.base", "tbot.broker.fees",
                                  "tbot.config", "tbot.storage.config_table",
                                  "tbot.shadow_learning.rules.schema"])
def test_the_forbidden_list_leaves_alone_what_the_package_may_load(name):
    assert not _is_forbidden(name)
