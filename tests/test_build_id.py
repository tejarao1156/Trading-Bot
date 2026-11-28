"""E2 (W3, 27 Nov 2026): the build the bot loaded is in its boot log and on the first row of the ladder it writes.

THE MISTAKE. A commit ref is not the code a process runs: a forced worktree can move the branch while the main checkout keeps older files,
and an uncommitted edit changes the files with no new commit. 116 boot lines of 27 Nov name no commit, so a daily comparison of "what changed,
and how did it respond" could date a change only by a person's memory. Only the process, at its boot, can say which files it had.

Each test is named after a way this could have been built wrong. No network, no write outside ``tmp_path``.
"""
from __future__ import annotations

import ast
import datetime as dt
import hashlib
import os
import pathlib
import shutil
import sqlite3
import subprocess
from types import SimpleNamespace

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
MODULE = ROOT / "src" / "tbot" / "ops" / "build_id.py"
APP = ROOT / "src" / "tbot" / "app.py"


def bid():
    import tbot.ops.build_id as module

    return module


def _blob(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def _repo(tmp_path: pathlib.Path, files: dict[str, bytes], commit="a" * 40, ref="refs/heads/main", packed=False) -> pathlib.Path:
    """A fake checkout: ``.git/HEAD`` -> a ref, the ref (loose or packed) naming ``commit``, and ``src/tbot`` holding ``files``."""
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    (repo / ".git" / "HEAD").write_text(f"ref: {ref}\n")
    if packed:
        (repo / ".git" / "packed-refs").write_text(f"# pack-refs with: peeled fully-peeled sorted\n{commit} {ref}\n")
    else:
        (repo / ".git" / ref).parent.mkdir(parents=True, exist_ok=True)
        (repo / ".git" / ref).write_text(commit + "\n")
    for name, data in files.items():
        path = repo / "src" / "tbot" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return repo


FILES = {"__init__.py": b"x = 1\n", "a.py": b"def f():\n    return 1\n", "sub/b.py": b"y = 2\n"}


def test_a_missing_git_folder_stopped_the_boot(tmp_path):
    """A blue-green export has no ``.git``. The read says so, still gives the fingerprint, and never raises."""
    repo = tmp_path / "export"
    (repo / "src" / "tbot").mkdir(parents=True)
    (repo / "src" / "tbot" / "a.py").write_text("x = 1\n")
    b = bid().read_build(repo)
    assert b.commit is None and b.commit_why and "unknown" in bid().build_line(b)
    assert b.fingerprint and len(b.fingerprint) == 12 and b.files == 1
    assert "commit unknown (" in bid().build_line(b)


def test_the_build_check_raised_on_a_bad_root(tmp_path):
    """A root that does not exist, a HEAD that cannot be read and a ref that names no file are all a stated reason, never an exception."""
    m = bid()
    assert m.read_build(tmp_path / "nowhere").fingerprint is None
    repo = _repo(tmp_path, FILES)
    (repo / ".git" / "refs" / "heads" / "main").unlink()
    b = m.read_build(repo)
    assert b.commit is None and "main" in (b.commit_why or "") and b.fingerprint
    (repo / ".git" / "HEAD").write_bytes(b"\xff\xfe not a ref")
    assert m.read_build(repo).commit is None
    line = m.build_line(m.read_build(tmp_path / "nowhere"))
    assert line.startswith("build:") and "unknown" in line


def test_the_build_line_named_the_ref_while_the_files_differed(tmp_path):
    """The ref names a commit; an uncommitted edit changes the files under it. The commit stays, the fingerprint moves."""
    m = bid()
    repo = _repo(tmp_path, FILES, commit="b" * 40)
    first = m.read_build(repo)
    assert first.commit == "b" * 40 and first.branch == "main"
    (repo / "src" / "tbot" / "a.py").write_bytes(b"def f():\n    return 2\n")        # an edit with no new commit
    second = m.read_build(repo)
    assert second.commit == first.commit and second.fingerprint != first.fingerprint
    line = m.build_line(second)
    assert ("b" * 8) in line and second.fingerprint in line


def test_a_packed_ref_and_a_worktree_git_file_were_not_followed(tmp_path):
    """A worktree's ``.git`` is a FILE naming a gitdir, whose ``commondir`` holds the refs; a ref may live in ``packed-refs``."""
    m = bid()
    common = tmp_path / "main" / ".git"
    (common / "worktrees" / "wt").mkdir(parents=True)
    (common / "packed-refs").write_text(f"# pack-refs with: peeled fully-peeled sorted\n{'c' * 40} refs/heads/feature\n")
    (common / "worktrees" / "wt" / "HEAD").write_text("ref: refs/heads/feature\n")
    (common / "worktrees" / "wt" / "commondir").write_text("../..\n")
    wt = tmp_path / "wt"
    (wt / "src" / "tbot").mkdir(parents=True)
    (wt / "src" / "tbot" / "a.py").write_text("x = 1\n")
    (wt / ".git").write_text(f"gitdir: {common / 'worktrees' / 'wt'}\n")
    b = m.read_build(wt)
    assert (b.commit, b.branch) == ("c" * 40, "feature"), (b.commit, b.branch, b.commit_why)
    detached = _repo(tmp_path / "d", FILES)
    (detached / ".git" / "HEAD").write_text("d" * 40 + "\n")
    got = m.read_build(detached)
    assert got.commit == "d" * 40 and got.branch is None


def test_the_fingerprint_disagreed_with_git_ls_tree(tmp_path):
    """The fingerprint is offline-comparable: the git blob SHA-1 of every file under src/tbot, sorted by path, SHA-256, first 12 hex. Built the
    same way from ``git ls-tree`` of a real repository, it is equal, so an offline script can tell whether a start's files equal a commit."""
    if shutil.which("git") is None:
        pytest.skip("no git")
    repo = tmp_path / "r"
    for name, data in FILES.items():
        path = repo / "src" / "tbot" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    (repo / "src" / "tbot" / "__pycache__").mkdir()
    (repo / "src" / "tbot" / "__pycache__" / "a.cpython-313.pyc").write_bytes(b"\0\1")
    (repo / "src" / "tbot" / ".hidden").write_text("no")
    env = {**os.environ, "GIT_CEILING_DIRECTORIES": str(tmp_path), "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}

    def git(*args: str) -> str:
        return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, env=env, check=True).stdout

    git("init", "-q", "-b", "main")
    git("add", "src/tbot/__init__.py", "src/tbot/a.py", "src/tbot/sub/b.py")
    git("commit", "-q", "-m", "x")
    tree = [(line.split("\t")[1], line.split()[2]) for line in git("ls-tree", "-r", "HEAD", "--", "src/tbot").splitlines()]
    expected = bid().fingerprint_of_blobs(dict(tree))
    b = bid().read_build(repo)
    assert b.fingerprint == expected and b.files == 3, (b.fingerprint, expected, b.files)
    assert b.commit == git("rev-parse", "HEAD").strip() and b.branch == "main"
    assert bid().fingerprint_of_blobs({"src/tbot/a.py": _blob(FILES["a.py"])}) != expected


def test_the_build_check_ran_a_subprocess_or_wrote_the_repo(tmp_path):
    """Standard library only: no subprocess, no os.system, no write mode, no network library, no ``tbot`` import. And the checkout is
    byte for byte the same after a read (a tree hash before and after)."""
    tree = ast.parse(MODULE.read_text())
    imported = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    imported |= {(n.module or "").split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert not imported & {"subprocess", "socket", "requests", "httpx", "urllib", "tbot", "shutil", "tempfile"}, imported
    src = MODULE.read_text()
    for needle in ("os.system", "os.popen", "Popen", "os.exec", "os.spawn", '"w"', "'w'", '"a"', "write_text", "write_bytes", ".unlink(", ".mkdir("):
        assert needle not in src, f"the build read uses {needle}"
    repo = _repo(tmp_path, FILES)

    def snapshot():
        return sorted((str(p.relative_to(repo)), p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest()) for p in repo.rglob("*") if p.is_file())

    before = snapshot()
    bid().read_build(repo)
    assert snapshot() == before


def test_the_build_line_and_token_say_dry_run_and_a_dry_run_start_is_not_a_restart(tmp_path):
    """A candidate or a ``--dry-run`` start is not a restart that loaded a change: its token says so, and the readers of the start rows that decide
    from it (E1's table, `_load_starts`, and the rule review's live stamp, `eod_review.load_process_starts`, since 28 Nov 2026) skip it."""
    m = bid()
    b = m.read_build(_repo(tmp_path, FILES, commit="e" * 40))
    live, dry = m.build_token(b), m.build_token(b, dry_run=True)
    assert live == f"; build {'e' * 8} code {b.fingerprint}" and dry == live + "; dry_run"
    parsed = m.parse_start_reason("process start; all observed sources healthy" + dry)
    assert parsed == m.StartBuild(commit="e" * 8, code=b.fingerprint, dry_run=True)
    assert m.parse_start_reason("process start; market closed") == m.StartBuild(None, None, False)
    assert m.parse_start_reason("process start; all observed sources healthy" + live).dry_run is False


def test_the_build_line_was_not_switchable(tmp_path, monkeypatch):
    """``BUILD_LINE_ENABLED`` False is the way back: no line, no token (a module constant, no setting)."""
    m = bid()
    b = m.read_build(_repo(tmp_path, FILES))
    monkeypatch.setattr(m, "BUILD_LINE_ENABLED", False)
    assert m.build_line(b) == "" and m.build_token(b) == ""


def test_the_build_line_shipped_switched_off(tmp_path):
    """The shipped value of the one switch is True: with it False no restart would say which code it loaded (the line and the token are the whole point)."""
    m = bid()
    assert m.BUILD_LINE_ENABLED is True
    b = m.read_build(_repo(tmp_path, FILES, commit="a" * 40))
    assert m.build_line(b).startswith("build: commit aaaaaaaa") and m.build_token(b).startswith("; build aaaaaaaa code ")


def test_the_report_never_raised_into_the_boot(tmp_path, caplog):
    """``report_build`` is called from ``app.build``: it logs ONE INFO line and returns the token, and a fault in it is one WARNING and an empty
    token (a boot never stops for a line about itself)."""
    import logging

    m = bid()
    log = logging.getLogger("tbot.test_build_report")
    repo = _repo(tmp_path, FILES, commit="f" * 40)
    with caplog.at_level(logging.INFO, logger="tbot.test_build_report"):
        token = m.report_build({"dry_run": False}, log=log, repo_root=repo)
    lines = [r for r in caplog.records if r.getMessage().startswith("build: commit ")]
    assert len(lines) == 1 and lines[0].levelno == logging.INFO and token.startswith("; build ffffffff code ")
    caplog.clear()
    with caplog.at_level(logging.INFO, logger="tbot.test_build_report"):
        dry = m.report_build({"dry_run": True}, log=log, repo_root=repo)
        broken = m.report_build({"dry_run": False}, log=log, repo_root=object())
    assert dry.endswith("; dry_run") and broken == ""
    assert any(r.levelno == logging.WARNING for r in caplog.records)


# ---------------------------------------------------------------------------------------------------- the first row of the ladder
def _db():
    from tbot.storage.db import migrate

    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    migrate(conn)
    return conn


def _app(conn, token: str | None):
    import tbot.app as app_mod
    from tbot.config import DEFAULTS

    class Ladder:
        level = "L4"
        last_target = "L4"
        last_reason = "healthy"

        def describe(self):
            return "all observed sources healthy"

    app = app_mod.Application.__new__(app_mod.Application)
    # 27 Nov 2026 (W3 fix round 1, S8): the first start row now reads the configuration, so a start that is a dry run ends "; dry_run"; the
    # application of this helper is a live one (DEFAULTS holds dry_run true), and the dry case is pinned in tests/test_evening_arms_fix_round_1.py.
    app.config = {**DEFAULTS, "capability_events_enabled": True, "dry_run": False}
    app.conn = conn
    app.engine = SimpleNamespace(ladder=Ladder())
    if token is not None:
        app.build_token = token
    return app


def test_the_build_token_moved_the_process_start_prefix():
    """The first row of the process still starts ``process start; `` (every reader of the start rows reads that prefix) and now ends with the
    token; the second row of the same process carries none; a bare application (no token) writes the old text."""
    conn = _db()
    when = dt.datetime(2026, 11, 30, 6, 0, tzinfo=dt.UTC)
    app = _app(conn, "; build 9911e0e6 code 57811dff10b0")
    app._record_capability(when)
    app.engine.ladder.last_reason = "a source is impaired"
    app._record_capability(when + dt.timedelta(minutes=1))
    rows = [r["reason"] for r in conn.execute("SELECT reason FROM capability_event ORDER BY at")]
    assert rows[0].startswith("process start; ") and rows[0].endswith("; build 9911e0e6 code 57811dff10b0"), rows
    assert "build" not in rows[1] and not rows[1].startswith("process start")
    from tbot.research import eod_review as er

    assert er.load_process_starts(conn, when - dt.timedelta(days=1)) == [when]
    bare = _db()
    _app(bare, None)._record_capability(when)
    assert bare.execute("SELECT reason FROM capability_event").fetchone()["reason"] == "process start; all observed sources healthy"


def test_the_boot_never_reported_the_build():
    """``build`` calls ``report_build`` once, in its own call (a fault is caught inside it), and hands the token to the Application."""
    tree = ast.parse(APP.read_text())
    build = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "build")
    calls = [n for n in ast.walk(build) if isinstance(n, ast.Call)]
    names = [n.func.id if isinstance(n.func, ast.Name) else getattr(n.func, "attr", "") for n in calls]
    assert names.count("report_build") == 1
    app_call = next(n for n in calls if isinstance(n.func, ast.Name) and n.func.id == "Application")
    assert "build_token" in {k.arg for k in app_call.keywords}
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Application")
    record = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "_record_capability")
    assert "build_token" in ast.unparse(record)
