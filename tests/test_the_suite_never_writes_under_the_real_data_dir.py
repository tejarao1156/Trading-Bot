"""DATA-DIR (21 Nov 2026): the generic guard of `tests/_real_data_dir_guard.py`, tested with a pretend "real" folder.

The mistake it catches: a test (or the code it runs) writes a state or report file into the LIVE `~/.trading-bot/`. N5 of
the second verification of W2-RECORDS found `big_moves_nightly.json` there; the PD-2 guard covers that one writer. This
guard covers every Python-level write call. The real folder of these tests is a temporary one: nothing here touches the
live folder.
"""
from __future__ import annotations

import ast
import os
import pathlib
import sqlite3
import tempfile
from pathlib import Path

import pytest

import tests._real_data_dir_guard as guard
import tests.conftest as suite

TESTS = pathlib.Path(__file__).resolve().parent


@pytest.fixture()
def _real_data_dir_for_guard(tmp_path, monkeypatch):
    """Overrides the shared fixture of the same name for this module. It runs BEFORE the autouse guard, so the pretend
    folder, a file and a database are made with the real calls. It also names an EXTRA protected folder in the environment
    (the audit mode: a temporary HOME whose default data folder is protected too)."""
    extra = tmp_path / "audit-home" / ".trading-bot"
    extra.mkdir(parents=True)
    monkeypatch.setenv("TBOT_GUARD_EXTRA_PROTECTED_DIRS", str(extra))
    pretend = tmp_path / "pretend-real" / ".trading-bot"
    pretend.mkdir(parents=True)
    (pretend / "state.json").write_text("{}")
    sqlite3.connect(pretend / "ledger.sqlite3").close()
    (tmp_path / "pretend-real" / ".trading-bot-x").mkdir()
    return pretend


def _refused_once(refused: list[str], call: str, path: Path) -> None:
    assert len(refused) == 1 and refused[0].startswith(call) and str(path) in refused[0], refused
    refused.clear()                      # the refusal was the point of this test, not a failure of it


def test_a_test_wrote_a_state_file_with_open(_real_data_dir_for_guard, _no_test_writes_under_the_real_data_dir):
    real, refused = _real_data_dir_for_guard, _no_test_writes_under_the_real_data_dir
    for mode in ("w", "a", "x", "r+", "wb", "ab"):
        with pytest.raises(PermissionError), open(real / "new.json", mode):
            pass
        assert refused[-1].startswith("open(mode="), refused
        refused.clear()
    assert not (real / "new.json").exists()


def test_a_test_wrote_a_state_file_with_path_write_text(_real_data_dir_for_guard,
                                                        _no_test_writes_under_the_real_data_dir):
    real, refused = _real_data_dir_for_guard, _no_test_writes_under_the_real_data_dir
    with pytest.raises(PermissionError):
        (real / "report.json").write_text("{}")
    with pytest.raises(PermissionError):
        (real / "report.bin").write_bytes(b"x")
    assert len(refused) == 2
    refused.clear()
    assert not (real / "report.json").exists()


def test_a_test_wrote_a_state_file_through_a_temp_file_and_a_rename(_real_data_dir_for_guard,
                                                                    _no_test_writes_under_the_real_data_dir):
    """The idiom of every nightly marker: `mkstemp(dir=...)`, write, `os.replace`."""
    real, refused = _real_data_dir_for_guard, _no_test_writes_under_the_real_data_dir
    with pytest.raises(PermissionError):
        tempfile.mkstemp(dir=str(real), suffix=".tmp")
    assert refused[-1].startswith("os.open(write)"), refused
    refused.clear()
    elsewhere = real.parent / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "a.json").write_text("{}")
    with pytest.raises(PermissionError):
        os.replace(elsewhere / "a.json", real / "state.json")           # into the real folder
    with pytest.raises(PermissionError):
        os.rename(elsewhere / "a.json", real / "b.json")
    with pytest.raises(PermissionError):
        os.replace(real / "state.json", elsewhere / "moved.json")        # out of it
    assert [r.split(":")[0] for r in refused] == ["os.replace", "os.rename", "os.replace"], refused
    refused.clear()
    assert (real / "state.json").read_text() == "{}", "the live file was replaced"


def test_a_test_made_a_folder_under_the_real_data_dir(_real_data_dir_for_guard, _no_test_writes_under_the_real_data_dir):
    real, refused = _real_data_dir_for_guard, _no_test_writes_under_the_real_data_dir
    with pytest.raises(PermissionError):
        (real / "research_daily").mkdir()
    with pytest.raises(PermissionError):
        os.makedirs(real / "a" / "b")
    assert len(refused) == 2 and all(r.startswith("os.mkdir") for r in refused), refused
    refused.clear()
    assert not (real / "research_daily").exists() and not (real / "a").exists()


def test_a_test_opened_the_real_ledger_for_writing(_real_data_dir_for_guard, _no_test_writes_under_the_real_data_dir):
    real, refused = _real_data_dir_for_guard, _no_test_writes_under_the_real_data_dir
    with pytest.raises(sqlite3.OperationalError):
        sqlite3.connect(real / "ledger.sqlite3")
    with pytest.raises(sqlite3.OperationalError):
        sqlite3.connect(f"file:{real / 'ledger.sqlite3'}?mode=rwc", uri=True)
    with pytest.raises(sqlite3.OperationalError):
        sqlite3.connect(str(real / "other.sqlite3"))
    assert len(refused) == 3 and all(r.startswith("sqlite3.connect") for r in refused), refused
    refused.clear()


def test_a_read_of_the_real_data_dir_was_refused(_real_data_dir_for_guard, _no_test_writes_under_the_real_data_dir):
    """Reads are never refused: a few tests read the live ledger with `mode=ro`."""
    real, refused = _real_data_dir_for_guard, _no_test_writes_under_the_real_data_dir
    assert (real / "state.json").read_text() == "{}"
    with open(real / "state.json") as handle:
        assert handle.read() == "{}"
    assert list(real.iterdir())
    conn = sqlite3.connect(f"file:{real / 'ledger.sqlite3'}?mode=ro", uri=True)
    conn.execute("SELECT 1").fetchone()
    conn.close()
    sqlite3.connect(":memory:").close()
    assert refused == []


def test_a_write_in_another_folder_was_refused(_real_data_dir_for_guard, _no_test_writes_under_the_real_data_dir,
                                               tmp_path):
    """A folder with the same prefix (`.trading-bot-x`) and any other folder are not the real one."""
    refused = _no_test_writes_under_the_real_data_dir
    sibling = _real_data_dir_for_guard.parent / ".trading-bot-x"
    (sibling / "a.json").write_text("{}")
    (tmp_path / "elsewhere").mkdir()
    (tmp_path / "elsewhere" / "b.json").write_text("{}")
    fd, name = tempfile.mkstemp(dir=str(tmp_path))
    os.close(fd)
    os.replace(name, tmp_path / "c.json")
    sqlite3.connect(tmp_path / "x.sqlite3").close()
    assert refused == []


def test_a_symlink_into_the_real_folder_was_followed(_real_data_dir_for_guard, _no_test_writes_under_the_real_data_dir,
                                                     tmp_path):
    refused = _no_test_writes_under_the_real_data_dir
    link = tmp_path / "link"
    os.symlink(_real_data_dir_for_guard, link)
    with pytest.raises(PermissionError):
        (link / "via-link.json").write_text("{}")
    assert len(refused) == 1
    refused.clear()


def test_a_refused_write_did_not_fail_the_test_that_made_it(tmp_path):
    """The refusal alone would hide the breach (the write simply does not happen), so the test that asked for it
    must FAIL at teardown, by name. The fixture is driven by hand: its teardown must raise."""
    raw = guard._no_test_writes_under_the_real_data_dir
    raw = getattr(raw, "__wrapped__", None) or raw._get_wrapped_function()
    real = tmp_path / ".trading-bot"
    real.mkdir()
    patcher = pytest.MonkeyPatch()
    generator = raw(patcher, real)
    try:
        refused = next(generator)
        with pytest.raises(PermissionError), open(real / "x.json", "w"):
            pass
        assert len(refused) == 1
        with pytest.raises(AssertionError, match="under the real data folder"):
            next(generator)
    finally:
        patcher.undo()


def test_the_guard_names_the_real_folder_from_the_password_database_not_from_home(tmp_path, monkeypatch):
    import pwd

    monkeypatch.setenv("HOME", str(tmp_path / "temporary-home"))
    real = guard.real_data_dir()
    assert real.parts[-1] == ".trading-bot"
    assert str(real.parent) == pwd.getpwuid(os.getuid()).pw_dir
    assert str(tmp_path) not in str(real)
    assert real == suite.real_data_dir(), "the guard and the PD-2 guard must name the same folder"


def test_the_guard_never_creates_anything_in_the_real_folder():
    before = guard.real_data_dir().exists()
    guard.real_data_dir()
    assert guard.real_data_dir().exists() == before


def _fixture_decorator(path: pathlib.Path, name: str) -> ast.Call:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name]
    assert len(found) == 1, f"{name} is not defined once in {path.name}"
    calls = [d for d in found[0].decorator_list if isinstance(d, ast.Call)]
    assert calls, f"{name} has no fixture decorator call"
    return calls[0]


def test_the_generic_guard_was_not_autouse():
    call = _fixture_decorator(TESTS / "_real_data_dir_guard.py", "_no_test_writes_under_the_real_data_dir")
    autouse = [kw.value for kw in call.keywords if kw.arg == "autouse"]
    assert len(autouse) == 1 and isinstance(autouse[0], ast.Constant) and autouse[0].value is True, (
        "the decorator of the generic guard must carry autouse=True: without it no test is guarded")


def test_conftest_imports_the_generic_guard():
    tree = ast.parse((TESTS / "conftest.py").read_text(encoding="utf-8"))
    imported = {alias.name for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)
                and node.module == "tests._real_data_dir_guard" for alias in node.names}
    assert {"_no_test_writes_under_the_real_data_dir", "_real_data_dir_for_guard"} <= imported, imported


def test_the_real_conftest_carries_the_generic_guard_fixtures():
    """conftest imports the guard tolerantly (a nested pytest over a COPY of it has no `tests` package); here, in the real
    tree, the fixtures must be there: a deleted or renamed module cannot silently switch the guard off."""
    assert suite._no_test_writes_under_the_real_data_dir is guard._no_test_writes_under_the_real_data_dir
    assert suite._real_data_dir_for_guard is guard._real_data_dir_for_guard


def test_the_pd2_guard_is_still_there():
    """This build widens the PD-2 guard; it does not replace it (`tests/test_the_suite_never_writes_the_pd2_marker_...`)."""
    assert hasattr(suite, "_no_test_writes_the_pd2_marker_under_the_real_data_dir")


def test_an_audit_home_data_folder_was_not_protected(_real_data_dir_for_guard, _no_test_writes_under_the_real_data_dir, tmp_path):
    """The audit mode: a folder named in TBOT_GUARD_EXTRA_PROTECTED_DIRS is guarded like the real one (a run with a
    temporary HOME can then name every test that writes to the DEFAULT data folder, without touching the live one)."""
    refused = _no_test_writes_under_the_real_data_dir
    extra = tmp_path / "audit-home" / ".trading-bot"
    with pytest.raises(PermissionError):
        (extra / "state.json").write_text("{}")
    with pytest.raises(sqlite3.OperationalError):
        sqlite3.connect(extra / "x.sqlite3")
    assert len(refused) == 2, refused
    refused.clear()
    assert not (extra / "state.json").exists()
