"""G0 of the 5 Dec 2026 removal (plan X11 and R-F (2)): the removed-names list of the removal, and the lazy reads that kept tests make through it.

THE MISTAKE. CLAUDE.md is append-only, so its older entries name files, modules and tests that the removal deletes, and a kept test that reads such a
name (a file that must exist, a module imported at load, a test function that must be defined) would fail on the removal for the right reason and be
edited in a kept file. A kept file must pass on the rollback tree too (R-F), so it cannot say "this file is gone". Instead it reads through
``tests/_model_layer_removed.py``: a read of a removed file or module skips only when the name is on the list and the file is absent; a name that is
absent and NOT on the list still fails (a typo or a rename elsewhere is still caught).

The list for this removal is ``tests/fixtures/removed_with_the_removal_of_5_dec_2026.json``: ``files``, ``tests`` and ``folders`` (a path under a folder is
removed), written from git by the group that deletes them. G0 starts it empty. This file checks the shape of the list and the behaviour of the helpers. It
does not check that a listed file is gone: that is the "is gone" test of each group, which is deleted with the removal on the rollback tree.
"""
from __future__ import annotations

import json
import pathlib

import pytest

from tests import _model_layer_removed as removed

ROOT = pathlib.Path(__file__).resolve().parents[1]
LIST = ROOT / "tests" / "fixtures" / "removed_with_the_removal_of_5_dec_2026.json"


def _raises_not_skips(call, error):
    """``pytest.raises`` lets a skip pass through as a SKIPPED test; a helper that skips for a name not on the list must FAIL the test, so this says so."""
    try:
        call()
    except pytest.skip.Exception:
        pytest.fail("the helper skipped for a name that is not on the removed-names list")
    except error:
        return
    pytest.fail(f"the helper raised nothing (expected {error.__name__})")


def test_the_removal_list_lost_its_shape():
    data = json.loads(LIST.read_text())
    assert set(data) == {"base", "files", "tests", "folders"}, sorted(data)
    assert data["base"] == "34d2eecf"
    for key in ("files", "tests", "folders"):
        assert isinstance(data[key], list) and data[key] == sorted(set(data[key])), f"{key} is not a sorted list with no repeat"
    assert all(f.startswith(("src/", "scripts/", "tests/", "docs/", "rules/", "hunks/")) for f in data["files"]), data["files"][:5]
    assert all(f.endswith("/") for f in data["folders"]), "a folder entry must end with a slash"
    assert all(t.startswith("test_") for t in data["tests"])


def test_the_helper_did_not_merge_the_removal_list():
    """Every name of the list reaches ``removed_path`` and ``removed_test`` (the helper merges it beside the three earlier lists)."""
    data = json.loads(LIST.read_text())
    for path in data["files"]:
        assert removed.removed_path(path), path
    for folder in data["folders"]:
        assert removed.removed_path(folder + "some_module.py"), folder
    for name in data["tests"]:
        assert removed.removed_test(name), name
    assert not removed.removed_path("src/tbot/engine.py") and not removed.removed_test("test_a_name_nobody_removed")


def test_a_removed_module_was_imported_at_load_and_stopped_the_collection(monkeypatch):
    """``import_unless_removed`` skips the calling test when the module is missing AND on the list, and re-raises when it is missing and not on the list."""
    _raises_not_skips(lambda: removed.import_unless_removed("tbot.a_module_nobody_wrote"), ModuleNotFoundError)   # missing, not on the list: still an error
    monkeypatch.setattr(removed, "FILES", removed.FILES | {"src/tbot/a_module_nobody_wrote.py"})
    with pytest.raises(pytest.skip.Exception):
        removed.import_unless_removed("tbot.a_module_nobody_wrote")                       # missing and on the list: the test skips
    monkeypatch.setattr(removed, "FOLDERS", (*removed.FOLDERS, "src/tbot/a_package_nobody_wrote/"))
    with pytest.raises(pytest.skip.Exception):
        removed.import_unless_removed("tbot.a_package_nobody_wrote.inner.leaf")           # under a removed folder
    assert removed.import_unless_removed("tbot.config").__name__ == "tbot.config"         # a module that is there is imported


def test_a_present_module_that_imports_a_missing_one_was_hidden_by_the_skip(monkeypatch, tmp_path):
    """The skip is for the module asked for, not for a module that IT imports: a present module whose own import fails is a real error."""
    pkg = tmp_path / "g0a_probe_pkg"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("")
    (pkg / "leaf.py").write_text("import tbot.a_module_nobody_wrote  # noqa: F401\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setattr(removed, "FILES", removed.FILES | {"src/tbot/a_module_nobody_wrote.py"})
    _raises_not_skips(lambda: removed.import_unless_removed("g0a_probe_pkg.leaf"), ModuleNotFoundError)


def test_a_removed_file_was_read_and_failed_the_kept_test(monkeypatch):
    """``read_unless_removed`` returns the text of a file that is there, skips when the file is absent and on the list, and raises when it is absent and not."""
    assert "removed" in removed.read_unless_removed(ROOT, "tests/_model_layer_removed.py")
    _raises_not_skips(lambda: removed.read_unless_removed(ROOT, "src/tbot/a_file_nobody_wrote.py"), FileNotFoundError)
    monkeypatch.setattr(removed, "FILES", removed.FILES | {"src/tbot/a_file_nobody_wrote.py"})
    with pytest.raises(pytest.skip.Exception):
        removed.read_unless_removed(ROOT, "src/tbot/a_file_nobody_wrote.py")


def test_a_check_that_a_cited_file_exists_failed_on_a_removed_file(monkeypatch):
    """``exists_or_removed`` is True for a file that is there and for a file that is absent and on the list; False for a file that is absent and not on it."""
    assert removed.exists_or_removed(ROOT, "tests/_model_layer_removed.py")
    assert not removed.exists_or_removed(ROOT, "src/tbot/a_file_nobody_wrote.py")
    monkeypatch.setattr(removed, "FILES", removed.FILES | {"src/tbot/a_file_nobody_wrote.py"})
    assert removed.exists_or_removed(ROOT, "src/tbot/a_file_nobody_wrote.py")


def test_a_check_that_needed_a_removed_module_dropped_the_whole_test(monkeypatch):
    """``import_if_present`` gives ``None`` for a module that is missing and on the list (the caller keeps its other checks), the module when it is there, and raises
    when it is missing and not on the list."""
    assert removed.import_if_present("tbot.config").__name__ == "tbot.config"
    _raises_not_skips(lambda: removed.import_if_present("tbot.a_module_nobody_wrote"), ModuleNotFoundError)
    monkeypatch.setattr(removed, "FILES", removed.FILES | {"src/tbot/a_module_nobody_wrote.py"})
    assert removed.import_if_present("tbot.a_module_nobody_wrote") is None
