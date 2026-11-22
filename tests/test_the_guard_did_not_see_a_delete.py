"""DATA-DIR fix round (22 Nov 2026, review finding SF1): the generic guard saw writes and missed everything else.

`tests/_real_data_dir_guard.py` refused `open`, `os.open`, `os.replace`, `os.rename`, `os.mkdir` and `sqlite3.connect`
under the live data folder. The review drove 17 write paths by hand against a pretend folder and 10 changed it with no
refusal: `os.unlink`, `Path.unlink`, `shutil.rmtree`, `os.rmdir`, `os.truncate`, `os.symlink`, `os.link`, `io.FileIO`,
`sqlite3.dbapi2.connect` and a child process that writes. A deleted live file is worse than a stray one, and the source
deletes inside data folders (`research_daily.py` `shutil.rmtree` and `unlink`, `option_book.py` unlink after a compaction).

Each test below puts one of those calls at a pretend "real" folder and fails if the file, the folder or the link
changed or if no refusal was recorded. The real folder of these tests is a temporary one: nothing here touches the live
folder. The guard also passes itself into a child Python process (an environment marker that a `sitecustomize` in a
folder on the child's `PYTHONPATH` honours); a child that is not Python, or one given its own environment, is not covered
and the guard's docstring says so.
"""
from __future__ import annotations

import io
import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

import tests._real_data_dir_guard as guard


@pytest.fixture()
def _real_data_dir_for_guard(tmp_path, monkeypatch):
    """Overrides the shared fixture of the same name for this module: a pretend folder with a file, a folder holding a
    file, and a database, made with the real calls BEFORE the autouse guard installs."""
    monkeypatch.setenv("TBOT_GUARD_EXTRA_PROTECTED_DIRS", "")
    pretend = tmp_path / "pretend-real" / ".trading-bot"
    (pretend / "sub").mkdir(parents=True)
    (pretend / "state.json").write_text("{}")
    (pretend / "sub" / "track.json").write_text("{}")
    sqlite3.connect(pretend / "ledger.sqlite3").close()
    return pretend


def _refused_once(refused: list[str], call: str) -> None:
    assert len(refused) == 1 and refused[0].startswith(call), refused
    refused.clear()                      # the refusal was the point of this test, not a failure of it


def test_a_test_deleted_a_live_state_file_with_unlink_or_remove(_real_data_dir_for_guard,
                                                                _no_test_writes_under_the_real_data_dir):
    real, refused = _real_data_dir_for_guard, _no_test_writes_under_the_real_data_dir
    for call, name in ((os.unlink, "os.unlink"), (os.remove, "os.remove")):
        with pytest.raises(PermissionError):
            call(real / "state.json")
        _refused_once(refused, name)
    with pytest.raises(PermissionError):
        (real / "state.json").unlink()
    _refused_once(refused, "os.unlink")
    assert (real / "state.json").read_text() == "{}", "the live file was deleted"


def test_a_test_deleted_a_live_file_through_a_directory_descriptor(_real_data_dir_for_guard,
                                                                    _no_test_writes_under_the_real_data_dir):
    """`shutil.rmtree` and `os.unlink(name, dir_fd=fd)` name a file by a folder descriptor and a bare name. The guard
    places the descriptor's own path; a call it cannot place is refused."""
    real, refused = _real_data_dir_for_guard, _no_test_writes_under_the_real_data_dir
    fd = os.open(real, os.O_RDONLY)
    try:
        with pytest.raises(PermissionError):
            os.unlink("state.json", dir_fd=fd)
        _refused_once(refused, "os.unlink")
        with pytest.raises(PermissionError):
            os.rmdir("sub", dir_fd=fd)
        _refused_once(refused, "os.rmdir")
    finally:
        os.close(fd)
    assert (real / "state.json").exists() and (real / "sub").exists()


def test_a_test_removed_the_live_folder_tree(_real_data_dir_for_guard, _no_test_writes_under_the_real_data_dir):
    real, refused = _real_data_dir_for_guard, _no_test_writes_under_the_real_data_dir
    with pytest.raises(PermissionError):
        shutil.rmtree(real / "sub")
    _refused_once(refused, "shutil.rmtree")
    with pytest.raises(PermissionError):
        shutil.rmtree(real, ignore_errors=True)         # ignore_errors must not swallow the refusal
    _refused_once(refused, "shutil.rmtree")
    with pytest.raises(PermissionError):
        os.rmdir(real / "sub")
    _refused_once(refused, "os.rmdir")
    with pytest.raises(PermissionError):
        (real / "sub").rmdir()
    _refused_once(refused, "os.rmdir")
    assert (real / "sub" / "track.json").exists() and (real / "state.json").exists(), "the live tree lost a file"


def test_a_test_truncated_a_live_file(_real_data_dir_for_guard, _no_test_writes_under_the_real_data_dir):
    real, refused = _real_data_dir_for_guard, _no_test_writes_under_the_real_data_dir
    size = (real / "state.json").stat().st_size
    with pytest.raises(PermissionError):
        os.truncate(real / "state.json", 0)
    _refused_once(refused, "os.truncate")
    assert (real / "state.json").stat().st_size == size


def test_a_test_linked_a_name_into_the_live_folder(_real_data_dir_for_guard, _no_test_writes_under_the_real_data_dir):
    real, refused = _real_data_dir_for_guard, _no_test_writes_under_the_real_data_dir
    elsewhere = real.parent / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "a.json").write_text("{}")
    with pytest.raises(PermissionError):
        os.symlink(elsewhere / "a.json", real / "link.json")
    _refused_once(refused, "os.symlink")
    with pytest.raises(PermissionError):
        (real / "link2.json").symlink_to(elsewhere / "a.json")
    _refused_once(refused, "os.symlink")
    with pytest.raises(PermissionError):
        os.link(elsewhere / "a.json", real / "hard.json")                    # a new name in the live folder
    _refused_once(refused, "os.link")
    with pytest.raises(PermissionError):
        os.link(real / "state.json", elsewhere / "hard2.json")               # a second name for a live file
    _refused_once(refused, "os.link")
    assert sorted(p.name for p in real.iterdir()) == ["ledger.sqlite3", "state.json", "sub"]
    assert not (elsewhere / "hard2.json").exists()


def test_a_test_opened_a_live_file_with_io_fileio(_real_data_dir_for_guard, _no_test_writes_under_the_real_data_dir):
    real, refused = _real_data_dir_for_guard, _no_test_writes_under_the_real_data_dir
    for mode in ("w", "a", "x", "r+", "wb"):
        with pytest.raises(PermissionError), io.FileIO(real / "state.json" if mode != "x" else real / "new.json", mode):
            pass
        _refused_once(refused, "io.FileIO")
    assert (real / "state.json").read_text() == "{}"
    with io.FileIO(real / "state.json", "r") as handle:                       # a read is never refused
        assert handle.read() == b"{}"


def test_io_fileio_stayed_a_class_that_real_files_are_instances_of(tmp_path, _real_data_dir_for_guard):
    """Interposing on `io.FileIO` must not change what `isinstance` and `class X(io.FileIO)` mean for code that is
    nowhere near the data folder."""
    with open(tmp_path / "plain.bin", "wb", buffering=0) as handle:
        assert isinstance(handle, io.FileIO)

    class Sub(io.FileIO):
        pass

    with Sub(tmp_path / "sub.bin", "w") as handle:
        handle.write(b"x")
    assert (tmp_path / "sub.bin").read_bytes() == b"x"


def test_sqlite3_dbapi2_connect_was_not_guarded(_real_data_dir_for_guard, _no_test_writes_under_the_real_data_dir):
    real, refused = _real_data_dir_for_guard, _no_test_writes_under_the_real_data_dir
    with pytest.raises(sqlite3.OperationalError):
        sqlite3.dbapi2.connect(real / "ledger.sqlite3")
    _refused_once(refused, "sqlite3.connect")
    with pytest.raises(sqlite3.OperationalError):
        sqlite3.dbapi2.connect(str(real / "other.sqlite3"))
    _refused_once(refused, "sqlite3.connect")
    import _sqlite3

    with pytest.raises(sqlite3.OperationalError):
        _sqlite3.connect(str(real / "third.sqlite3"))
    _refused_once(refused, "sqlite3.connect")
    assert sorted(p.name for p in real.iterdir()) == ["ledger.sqlite3", "state.json", "sub"]
    conn = sqlite3.dbapi2.connect(f"file:{real / 'ledger.sqlite3'}?mode=ro", uri=True)       # a read-only open is fine
    conn.close()


def test_the_guard_broke_a_delete_in_a_temp_folder(tmp_path, _real_data_dir_for_guard):
    """The other side: nothing outside the real folder is refused, and `shutil.rmtree` (which names its files by a
    folder descriptor inside) still works, because the guard places a descriptor's path instead of refusing it."""
    tree = tmp_path / "scratch"
    (tree / "a" / "b").mkdir(parents=True)
    (tree / "a" / "b" / "f.txt").write_text("x")
    (tree / "g.txt").write_text("x")
    os.unlink(tree / "g.txt")
    os.truncate(tree / "a" / "b" / "f.txt", 0)
    os.symlink(tree / "a", tree / "ln")
    os.link(tree / "a" / "b" / "f.txt", tree / "hard.txt")
    os.remove(tree / "hard.txt")
    os.unlink(tree / "ln")
    shutil.rmtree(tree)
    assert not tree.exists()
    fd = os.open(tmp_path, os.O_RDONLY)
    try:
        (tmp_path / "x.txt").write_text("x")
        os.unlink("x.txt", dir_fd=fd)
    finally:
        os.close(fd)
    assert not (tmp_path / "x.txt").exists()


def _child_env(extra: dict | None = None) -> dict:
    env = dict(os.environ)
    env.update(extra or {})
    return env


def _skip_if_path_has_a_colon():
    if os.pathsep in str(Path(guard.__file__).resolve().parent):
        pytest.skip("PYTHONPATH splits at the colon in this repository's path: run from an export (CLAUDE.md, Working practice)")


def test_a_child_process_wrote_under_the_live_folder(_real_data_dir_for_guard, _no_test_writes_under_the_real_data_dir):
    """The guard passes itself into a child Python: the environment names the protected folders, a `sitecustomize`
    on the child's PYTHONPATH installs the same interposers, and a refusal is logged to a file that the parent reads."""
    _skip_if_path_has_a_colon()
    real, refused = _real_data_dir_for_guard, _no_test_writes_under_the_real_data_dir
    code = (f"import os, pathlib; r = pathlib.Path({str(real)!r}); "
            "out = []\n"
            "for step in (lambda: open(r / 'child.json', 'w'), lambda: os.unlink(r / 'state.json'), "
            "lambda: (r / 'sub').rmdir()):\n"
            "    try:\n        step(); out.append('allowed')\n    except PermissionError:\n        out.append('refused')\n"
            "print(','.join(out))")
    done = subprocess.run([sys.executable, "-c", code], env=_child_env(), capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "refused,refused,refused", (done.stdout, done.stderr)
    assert (real / "state.json").exists() and not (real / "child.json").exists() and (real / "sub").exists()
    log = Path(os.environ["TBOT_GUARD_CHILD_LOG"])
    lines = [line for line in log.read_text().splitlines() if line]
    assert len(lines) == 3 and all("child" in line for line in lines), lines
    log.write_text("")                    # the refusals were the point of this test, not a failure of it
    assert refused == []


def test_the_teardown_of_a_child_refusal_failed_the_test_that_started_the_child(tmp_path):
    """A refused child write that nobody looked at must fail the parent test BY NAME at teardown: the fixture reads the
    child log into its list of refusals. Driven by hand (the way `test_a_refused_write_did_not_fail_the_test_that_made_it`
    drives it) so that its own teardown can be seen to raise."""
    _skip_if_path_has_a_colon()
    raw = guard._no_test_writes_under_the_real_data_dir
    raw = getattr(raw, "__wrapped__", None) or raw._get_wrapped_function()
    real = tmp_path / "hand-driven" / ".trading-bot"
    real.mkdir(parents=True)
    patcher = pytest.MonkeyPatch()
    generator = raw(patcher, real)
    try:
        next(generator)
        done = subprocess.run([sys.executable, "-c", f"open({str(real / 'x.json')!r}, 'w')"], env=_child_env(),
                              capture_output=True, text=True, timeout=60)
        assert done.returncode != 0 and "PermissionError" in done.stderr, (done.returncode, done.stderr)
        with pytest.raises(AssertionError, match="child process"):
            next(generator)
    finally:
        patcher.undo()
    assert not (real / "x.json").exists()


def test_a_call_the_guard_could_not_place_was_allowed(tmp_path, monkeypatch, _real_data_dir_for_guard,
                                                      _no_test_writes_under_the_real_data_dir):
    """A call that names a file by a folder descriptor is placed by the descriptor's own path. When the platform cannot
    say what that path is, the call is refused: unknown is not safe here."""
    import tests._real_data_dir_guard_core as core

    refused = _no_test_writes_under_the_real_data_dir
    (tmp_path / "x.txt").write_text("x")
    fd = os.open(tmp_path, os.O_RDONLY)
    try:
        monkeypatch.setattr(core, "_fd_path", lambda _fd: None)
        with pytest.raises(PermissionError):
            os.unlink("x.txt", dir_fd=fd)
    finally:
        os.close(fd)
    assert (tmp_path / "x.txt").exists()
    _refused_once(refused, "os.unlink")


def test_shutil_rmtree_kept_the_attribute_other_code_reads():
    assert hasattr(shutil.rmtree, "avoids_symlink_attacks")


def test_a_child_python_writes_in_its_own_temp_folder_were_refused(tmp_path, _real_data_dir_for_guard):
    _skip_if_path_has_a_colon()
    code = (f"import os, pathlib, shutil; t = pathlib.Path({str(tmp_path / 'child-scratch')!r}); t.mkdir(); "
            "(t / 'a.txt').write_text('x'); os.unlink(t / 'a.txt'); shutil.rmtree(t); print('ok')")
    done = subprocess.run([sys.executable, "-c", code], env=_child_env(), capture_output=True, text=True, timeout=60)
    assert done.returncode == 0 and done.stdout.strip() == "ok", (done.stdout, done.stderr)
    assert not Path(os.environ["TBOT_GUARD_CHILD_LOG"]).read_text().strip()


def test_a_second_install_of_the_guard_broke_io_fileio(tmp_path, monkeypatch, _real_data_dir_for_guard,
                                                       _no_test_writes_under_the_real_data_dir):
    """Found by the child-process audit: a child pytest starts with the guard installed by `sitecustomize` AND installs
    it again from its own conftest, and a fixture driven by hand sits on top of the autouse one. The second
    `GuardedFileIO` was derived from the first, whose metaclass is not a base of the second's: `TypeError: metaclass
    conflict` at setup, and every test of the child errored."""
    other = tmp_path / "second-root"
    other.mkdir()
    refused: list[str] = []
    guard.install((str(other),), refused, monkeypatch)            # on top of the autouse install
    with open(tmp_path / "plain.bin", "wb", buffering=0) as handle:
        assert isinstance(handle, io.FileIO)
    with io.FileIO(tmp_path / "also.bin", "w") as handle:
        handle.write(b"x")
    with pytest.raises(PermissionError):
        io.FileIO(other / "x.bin", "w")
    assert len(refused) == 1 and refused[0].startswith("io.FileIO"), refused
    with pytest.raises(PermissionError):                          # and the first install still guards the real folder
        io.FileIO(_real_data_dir_for_guard / "state.json", "w")
    _refused_once(_no_test_writes_under_the_real_data_dir, "io.FileIO")


def test_the_guard_named_what_it_cannot_see():
    """The docstring is the contract: every guarded call is named in it, and so is what stays uncovered."""
    doc = guard.__doc__ or ""
    for name in guard.GUARDED_CALLS:
        assert name in doc, f"the docstring does not name the guarded call {name}"
    for word in ("child process", "not covered", "io.FileIO", "pyarrow", "already-open", "posix", "tarfile", "ATTACH",
                 "mkfifo", "fork child", "over-refusal"):
        assert word in doc, f"the docstring does not say: {word}"


def test_every_guarded_call_is_one_the_guard_really_patches(monkeypatch):
    """GUARDED_CALLS is the list the docstring and the tests share. It must be what `install` patches."""
    patched: list[str] = []

    class Spy:
        def setattr(self, target, name, value):
            patched.append(f"{getattr(target, '__name__', target)}.{name}")

    guard.install((str(Path("/nonexistent-root")),), [], Spy())
    for name in guard.GUARDED_CALLS:
        assert name in patched, f"{name} is listed as guarded and not patched: {patched}"
