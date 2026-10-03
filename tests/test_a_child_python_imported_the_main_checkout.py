"""A test that starts a fresh Python must import the code UNDER TEST.

The project venv is an editable install of the MAIN checkout
(``site-packages/_editable_impl_trading_bot.pth`` holds main's ``src``).
pytest imports the worktree's code in its own process through the ``pythonpath``
ini setting, but a child interpreter does not read that setting: it gets the
editable finder and therefore main's ``tbot``. Every build, review and
verification, and the merge gate, runs in a git worktree, so about fifteen tests
that spawn ``sys.executable`` judged the wrong code and nothing failed. First
seen on 28 Sep, as a failure caused by main's newer ``sources.py``.

``PYTHONPATH`` cannot carry the checkout's path directly, because the path holds
a colon (``https:/github.com/...``) and ``PYTHONPATH`` splits on it. The suite
therefore exports a colon-free shim directory holding a symlink named ``tbot``
to the running checkout's ``src/tbot``.
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests import _child_python

THIS_CHECKOUT = Path(__file__).resolve().parents[1]
CONFTEST = Path(__file__).resolve().parent / "conftest.py"

PRINT_TBOT = "import os, tbot; print(os.path.realpath(tbot.__file__))"


def _run(code, *args, env=None, cwd=None):
    result = subprocess.run(
        [sys.executable, "-c", code, *args], capture_output=True, text=True,
        timeout=120, env=env, cwd=cwd)
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def _clean_env(**extra):
    """The parent environment with PYTHONPATH removed, plus ``extra``."""
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env.update(extra)
    return env


def test_a_child_python_imported_the_main_checkout(tmp_path):
    """A child started the way existing tests start one resolves THIS checkout.

    It inherits ``os.environ`` unchanged and runs from a neutral directory, so
    neither ``cwd`` nor an ``argv`` bootstrap can rescue it: only the export the
    suite made at session start can point it here. Run in a worktree with that
    export removed, the child prints the main checkout's path and this fails.
    """
    printed = _run(PRINT_TBOT, cwd=tmp_path)
    src = (THIS_CHECKOUT / "src").resolve()
    assert Path(printed).is_relative_to(src), (
        f"child imported {printed}, not the checkout under test ({src})")


def test_the_helper_environment_points_a_child_at_this_checkout(tmp_path):
    """``child_env`` works from an empty environment and does not duplicate."""
    env = _child_python.child_env(base={})
    assert Path(_run(PRINT_TBOT, env=env, cwd=tmp_path)).is_relative_to(
        (THIS_CHECKOUT / "src").resolve())
    again = _child_python.child_env(base=env)
    assert again["PYTHONPATH"] == env["PYTHONPATH"]


def test_the_helper_keeps_a_callers_own_pythonpath_behind_the_shim():
    env = _child_python.child_env(base={"PYTHONPATH": "/somewhere/else"})
    parts = env["PYTHONPATH"].split(os.pathsep)
    assert parts[0] == str(_child_python.shim_dir())
    assert parts[1:] == ["/somewhere/else"]


def test_the_shim_directory_path_has_no_colon():
    """The mistake: ``PYTHONPATH=<checkout>/src`` where the path holds ``https:``.

    The variable splits on the colon and the child silently imports another
    checkout. The shim must be a single path entry.
    """
    shim = _child_python.shim_dir()
    assert ":" not in str(shim)
    exported = os.environ["PYTHONPATH"].split(os.pathsep)
    assert exported[0] == str(shim)
    # And the symlink inside it points at this checkout's package.
    assert (shim / "tbot").is_symlink()
    assert (shim / "tbot").resolve() == (THIS_CHECKOUT / "src" / "tbot").resolve()


def test_a_shim_parent_holding_a_colon_is_refused(tmp_path):
    """The only guard is the per-candidate check in the loop.

    With it removed ``mkdtemp`` succeeds inside the colon parent and a shim whose
    path ``PYTHONPATH`` would split is returned. So the refusal must raise AND
    leave nothing behind in the colon parent.
    """
    parent = tmp_path / "https:"
    parent.mkdir()
    with pytest.raises(ValueError, match="colon"):
        _child_python.build_shim(THIS_CHECKOUT / "src" / "tbot", parent=parent)
    assert list(parent.iterdir()) == []


LEAK_PROBE = r"""
import importlib.util, json, os, sys
root, conftest = sys.argv[1:3]
sys.path.insert(0, root)
spec = importlib.util.spec_from_file_location("probe_conftest", conftest)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
out = {"after_import": os.environ.get("PYTHONPATH")}
mod.pytest_configure(None)
shim = os.environ["PYTHONPATH"].split(os.pathsep)[0]
out["exported_first_exists"] = os.path.isdir(shim)
mod.pytest_unconfigure(None)
out["after_unconfigure"] = os.environ.get("PYTHONPATH")
out["shim_exists_after"] = os.path.exists(shim)
print(json.dumps(out))
"""


def _probe(env):
    import json
    return json.loads(_run(LEAK_PROBE, str(THIS_CHECKOUT), str(CONFTEST), env=env))


def test_the_shim_leaked_into_the_live_environment_when_no_pythonpath_was_set():
    """The export is made by the session hooks only and is undone at their end.

    Importing the conftest must not touch the environment (a developer shell, a
    launchd service importing tests by accident); ``pytest_unconfigure`` must put
    ``PYTHONPATH`` back to ABSENT and remove the directory.
    """
    out = _probe(_clean_env())
    assert out["after_import"] is None
    assert out["exported_first_exists"] is True
    assert out["after_unconfigure"] is None
    assert out["shim_exists_after"] is False


def test_the_shim_leaked_into_the_live_environment_when_a_pythonpath_was_set():
    out = _probe(_clean_env(PYTHONPATH="/developer/own/entry"))
    assert out["after_import"] == "/developer/own/entry"
    assert out["after_unconfigure"] == "/developer/own/entry"
    assert out["shim_exists_after"] is False


def test_the_shim_is_exported_for_the_whole_session_and_present_now():
    """The sentinel for the other direction: during the session it IS exported."""
    shim = os.environ["PYTHONPATH"].split(os.pathsep)[0]
    assert Path(shim, "tbot", "__init__.py").exists()


COPY_PROBE = r"""
import importlib.util, os, sys
spec = importlib.util.spec_from_file_location("copied_conftest", sys.argv[1])
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
mod.pytest_configure(None)
mod.pytest_unconfigure(None)
print(os.environ.get("PYTHONPATH"))
"""


def test_a_copied_conftest_broke_the_nested_suite_isolation_runs(tmp_path):
    """The conftest is copied into scratch trees by the two nested-pytest tests.

    There the helper module does not exist. The first version of the export
    imported it unconditionally and both ``*_suite_isolation`` tests failed with
    ``ImportError`` in their inner run. A copy must load and export nothing.
    """
    copy = tmp_path / "tests" / "conftest.py"
    copy.parent.mkdir()
    copy.write_text(CONFTEST.read_text())
    assert _run(COPY_PROBE, str(copy), env=_clean_env(), cwd=tmp_path) == "None"
