"""Regression tests for `research/controlled_replay/isolation.py` (DESIGN §8,
"Isolation:"). Each test is named after the mistake it exists to catch and is
mutation-proven: reinstating the named defect must make exactly that test
fail.

These tests use fixtures only. No live `.env`, no live ledger, no real
network call and no `arm_runner`/`seams` module (a later wave) are touched;
everything runs against `tmp_path`, synthetic objects and loopback sockets
that are never actually dialled (the guard replaces the connect call itself,
so no real syscall happens even in the "before the guard" sanity checks).
"""

from __future__ import annotations

import datetime as dt
import os
import socket
import sqlite3

import dotenv
import pytest

from research.controlled_replay import isolation as iso

UTC = dt.UTC


# --------------------------------------------------------------- fixtures
@pytest.fixture
def repo_root(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    return root


# ============================================================ H1 / worktree
def test_an_arm_worktree_was_created_inside_the_repo(repo_root):
    """H1: "Arm worktrees live OUTSIDE the repo... Never under
    `.claude/worktrees/` and never under the checkout."

    The mistake: an export path nested inside the repo tree (or under a
    `.claude/worktrees/` segment) would let `python-dotenv`'s upward
    `find_dotenv` walk reach the live `.env` (F13).
    """
    # good: a sibling of the repo, entirely outside it
    good_export = repo_root.parent / "scratch" / "export-abc123"
    good_export.mkdir(parents=True)
    iso.assert_export_outside_repo(good_export, repo_root)  # must not raise

    # bad: literally the repo root
    with pytest.raises(iso.WorktreeInsideRepo):
        iso.assert_export_outside_repo(repo_root, repo_root)

    # bad: nested under the repo root
    nested = repo_root / "some" / "export"
    nested.mkdir(parents=True)
    with pytest.raises(iso.WorktreeInsideRepo):
        iso.assert_export_outside_repo(nested, repo_root)

    # bad: outside this particular repo_root, but under a .claude/worktrees/
    # segment of *some* checkout -- forbidden regardless of which repo_root
    # the caller happens to pass.
    other_checkout_worktree = (
        repo_root.parent / "other-checkout" / ".claude" / "worktrees" / "wf_x"
    )
    other_checkout_worktree.mkdir(parents=True)
    with pytest.raises(iso.WorktreeInsideRepo):
        iso.assert_export_outside_repo(other_checkout_worktree, repo_root)


# ========================================================== H4 / dotenv
def test_the_replay_loaded_the_live_env_file(tmp_path, monkeypatch):
    """H4/H6: "The runner replaces `dotenv.load_dotenv` and
    `dotenv.find_dotenv` before importing `tbot`... The test fails if either
    value reaches the arm's `os.environ`."

    The mistake, in two parts:

    1. The `dotenv` package's own `load_dotenv`/`find_dotenv`, if ever
       called directly, walking upward and picking up a canary `.env`
       sitting in a parent of the arm's working tree.
    2. **The real mistake `build()` can actually make.** `app.py` imports
       `load_dotenv` by name from `tbot.storage.postgres`
       (`from tbot.storage.postgres import ..., load_dotenv, ...`), a
       hand-rolled function that reads a literal `.env` from the *current
       working directory* with plain file I/O -- it never touches the
       `dotenv` package. A guard that patches only part 1 (this test's
       earlier shape) proves nothing about the call path `build()` actually
       uses, and would pass unchanged even with `dotenv_disabled()` deleted
       and replaced with a no-op, since python-dotenv is never invoked by
       this codebase's real `.env`-loading path. Part 2 below is what
       catches that: it calls `tbot.storage.postgres.load_dotenv()`, the
       exact function `build()`'s bare `load_dotenv()` resolves to.
    """
    import tbot.storage.postgres as postgres

    parent = tmp_path / "parent"
    child = parent / "arm-working-dir"
    child.mkdir(parents=True)
    canary = parent / ".env"
    canary.write_text(
        "TBOT_ALLOW_WEBULL=1\nSUPABASE_DB_URL=postgres://canary/leaked\n"
    )

    # Isolate the real os.environ from this test process entirely: both
    # loaders write straight into os.environ, so swap in a throwaway dict
    # for the duration of the test (monkeypatch restores the real object
    # after).
    fake_environ: dict[str, str] = {}
    monkeypatch.setattr(os, "environ", fake_environ)
    monkeypatch.chdir(child)

    # Sanity 1: the fixture is a real, loadable .env, and without the guard
    # dotenv's own upward search finds it from a child directory. This
    # proves the guard below is neutralising something real, not asserting
    # against a fixture that could never have leaked in the first place.
    found = dotenv.find_dotenv(usecwd=True)
    assert found == str(canary)
    dotenv.load_dotenv(found)
    assert fake_environ.get("SUPABASE_DB_URL") == "postgres://canary/leaked"
    assert fake_environ.get("TBOT_ALLOW_WEBULL") == "1"
    fake_environ.clear()

    # Sanity 2: the *actual* leak path. `postgres.load_dotenv()` does no
    # upward search -- it reads ".env" relative to cwd -- so give the arm's
    # own working directory a canary directly, exactly as a misconfigured
    # scratch export could (the scenario H4's own docstring warns about).
    child_canary = child / ".env"
    child_canary.write_text(
        "TBOT_ALLOW_WEBULL=1\nSUPABASE_DB_URL=postgres://canary/leaked\n"
    )
    loaded = postgres.load_dotenv()  # unguarded: exactly what build() calls
    assert loaded == 2
    assert fake_environ.get("SUPABASE_DB_URL") == "postgres://canary/leaked"
    assert fake_environ.get("TBOT_ALLOW_WEBULL") == "1"
    fake_environ.clear()

    # Now exercise the guard against both call paths.
    original_load_dotenv = dotenv.load_dotenv
    original_find_dotenv = dotenv.find_dotenv
    original_postgres_load_dotenv = postgres.load_dotenv
    with iso.dotenv_disabled():
        assert dotenv.load_dotenv is not original_load_dotenv
        assert dotenv.find_dotenv is not original_find_dotenv
        assert postgres.load_dotenv is not original_postgres_load_dotenv

        found_guarded = dotenv.find_dotenv(usecwd=True)
        assert found_guarded == ""
        result = dotenv.load_dotenv(str(canary))  # even given the path directly
        assert result is False
        assert "SUPABASE_DB_URL" not in fake_environ

        # The exact call build() makes -- this is the part that used to
        # leak even with the (old, package-only) guard active.
        postgres_result = postgres.load_dotenv()
        assert postgres_result == 0

    assert "SUPABASE_DB_URL" not in fake_environ
    assert "TBOT_ALLOW_WEBULL" not in fake_environ

    # The guard must also restore both real functions afterward, so later
    # code (or a later test) is not silently left with dotenv disabled.
    assert dotenv.load_dotenv is original_load_dotenv
    assert dotenv.find_dotenv is original_find_dotenv
    assert postgres.load_dotenv is original_postgres_load_dotenv
    found_after = dotenv.find_dotenv(usecwd=True)
    assert found_after == str(child_canary)  # closest .env from cwd now
    loaded_after = postgres.load_dotenv()
    assert loaded_after == 2
    fake_environ.clear()


# ============================================================ H5 / network
def test_the_replay_reached_the_network():
    """H5: "A socket guard fails the run on any connect... every attempt is
    logged with its stack."

    The mistake: an arm process reaching a live host, which could fetch data
    stamped after its own clock or place a call the design never authorised.
    No real socket I/O happens in this test either way -- the guard replaces
    the connect call itself before it would ever reach the kernel.
    """
    original_connect = socket.socket.connect
    original_create_connection = socket.create_connection
    original_getaddrinfo = socket.getaddrinfo

    with iso.network_guard() as attempts:
        assert socket.socket.connect is not original_connect

        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        with pytest.raises(iso.ReplayNetworkAttempt):
            sock.connect(("127.0.0.1", 8787))
        assert len(attempts) == 1
        assert attempts[0]["call"] == "socket.socket.connect"
        assert attempts[0]["args"] == (("127.0.0.1", 8787),)
        assert "test_the_replay_reached_the_network" in attempts[0]["stack"]

        with pytest.raises(iso.ReplayNetworkAttempt):
            socket.create_connection(("example.invalid", 443))
        assert len(attempts) == 2

        with pytest.raises(iso.ReplayNetworkAttempt):
            socket.getaddrinfo("example.invalid", 443)
        assert len(attempts) == 3

    # Restored cleanly on exit: the very next connect attempt is a real one
    # again (still never actually called here, just checked by identity).
    assert socket.socket.connect is original_connect
    assert socket.create_connection is original_create_connection
    assert socket.getaddrinfo is original_getaddrinfo


def test_the_replay_reached_the_network_restores_guard_on_exception():
    """The guard must restore the real socket functions even when the `with`
    block exits via an exception, or one raising cycle would permanently
    disable network isolation for the rest of the process.
    """
    original_connect = socket.socket.connect
    with pytest.raises(RuntimeError), iso.network_guard():
        raise RuntimeError("unrelated failure inside the guarded block")
    assert socket.socket.connect is original_connect


# ============================================================ H7 / imports
def test_an_arm_imported_the_other_arms_code(tmp_path):
    """H7: "on start asserts that `tbot.__file__` is inside its own export."

    The mistake: an arm's `sys.path` resolving `tbot` from another arm's
    export (or the repo's own `.venv`, per F12), so the two arms silently
    compare the same code instead of OLD vs NEW.
    """
    export_a = tmp_path / "export-a"
    export_b = tmp_path / "export-b"
    (export_a / "src" / "tbot").mkdir(parents=True)
    (export_b / "src" / "tbot").mkdir(parents=True)

    module_from_a = type(
        "FakeModule", (), {"__file__": str(export_a / "src" / "tbot" / "__init__.py")}
    )()

    # correct: module really does live inside the export it claims to
    iso.assert_tbot_imported_from(export_a, module_from_a)

    # the mistake: this arm believes it is export_b but loaded export_a's code
    with pytest.raises(iso.ForeignCodeImported):
        iso.assert_tbot_imported_from(export_b, module_from_a)


def test_an_arm_imported_the_other_arms_code_default_import_matches_this_interpreter():
    """Without an injected module, the check falls back to the real `tbot`
    package this interpreter loaded, which must be found inside `src/`.
    """
    import tbot

    src_root = tbot.__file__.rsplit("/tbot/", 1)[0]
    iso.assert_tbot_imported_from(src_root)  # must not raise: it's really there

    with pytest.raises(iso.ForeignCodeImported):
        iso.assert_tbot_imported_from("/nonexistent/other-arm-export")


# =================================================== H9 (write) / scratch
def test_the_replay_wrote_outside_its_scratch_directory(tmp_path):
    """H9: "The orchestrator checks the mtimes and sizes under
    `~/.trading-bot` and the repo tree before and after the run. Any change
    voids the run."

    The mistake: an arm (or anything it calls) writing into the live data
    directory or the repo tree instead of its own scratch, invisibly,
    because nothing was watching mtimes and sizes.
    """
    watched = tmp_path / "watched-root"
    scratch = watched / "scratch"
    scratch.mkdir(parents=True)
    untouched = watched / "untouched.txt"
    untouched.write_text("do not touch")

    # Writing only inside scratch: fine.
    with iso.ScratchWriteGuard(watched_roots=[watched], scratch_roots=[scratch]):
        (scratch / "arm_output.json").write_text("{}")

    # The mistake, reinstated: something writes outside scratch but still
    # under the watched root.
    with (
        pytest.raises(iso.ScratchWriteViolation),
        iso.ScratchWriteGuard(watched_roots=[watched], scratch_roots=[scratch]),
    ):
        untouched.write_text("mutated by the mistake")

    # A file removed outside scratch is caught too.
    doomed = watched / "doomed.txt"
    doomed.write_text("will vanish")
    with (
        pytest.raises(iso.ScratchWriteViolation),
        iso.ScratchWriteGuard(watched_roots=[watched], scratch_roots=[scratch]),
    ):
        doomed.unlink()

    # An exception already in flight is left alone: the guard must not mask
    # the real failure behind a spurious ScratchWriteViolation.
    with (
        pytest.raises(ValueError, match="original failure"),
        iso.ScratchWriteGuard(watched_roots=[watched], scratch_roots=[scratch]),
    ):
        untouched.write_text("mutated during an already-failing cycle")
        raise ValueError("original failure")


# ==================================================== live ledger / mode=ro
def _make_sqlite_file(path) -> None:
    conn = sqlite3.connect(str(path))
    conn.execute("CREATE TABLE t (x INTEGER)")
    conn.execute("INSERT INTO t VALUES (1)")
    conn.commit()
    conn.close()


def test_the_live_ledger_was_opened_writable(tmp_path):
    """CLAUDE.md safety rule: "The live ledger ... may be opened ONLY as
    mode=ro."

    The mistake: connecting to the live ledger with a plain path (writable)
    instead of the `mode=ro` URI. Named after that mistake and proven two
    ways: the assertion catches a writable connection directly, and the
    module's own opener never produces one.
    """
    db_path = tmp_path / "tbot.sqlite3"
    _make_sqlite_file(db_path)

    # The mistake, reinstated directly: a plain, writable connection.
    writable_conn = sqlite3.connect(str(db_path))
    with pytest.raises(iso.LedgerOpenedWritable):
        iso.assert_connection_is_readonly(writable_conn)
    writable_conn.close()
    # The probe write must have been cleaned up rather than left behind.
    check_conn = sqlite3.connect(str(db_path))
    tables = {
        row[0]
        for row in check_conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
    }
    assert "__isolation_write_probe__" not in tables
    check_conn.close()

    # The module's real opener must never hand back a writable connection.
    ro_conn = iso.open_live_ledger_readonly(db_path)
    with pytest.raises(sqlite3.OperationalError):
        ro_conn.execute("INSERT INTO t VALUES (2)")
    # And reads still work -- mode=ro is not "closed", it is "read-only".
    rows = list(ro_conn.execute("SELECT x FROM t"))
    assert rows == [(1,)]
    ro_conn.close()


# ==================================================== H8 / future data
def test_an_arm_process_held_data_from_after_its_clock():
    """H8: "Every `inputs` item carries a `visible_at`. The runner rejects
    any item with `visible_at > at`; that is the H8 check at the arm end."

    The mistake: an arm receiving (and using) an input stamped after the
    cycle instant it is deciding at -- lookahead, exactly what F2 warned
    against for the option book.
    """
    at = dt.datetime(2026, 9, 21, 14, 30, 0, tzinfo=UTC)
    before = at - dt.timedelta(seconds=60)
    exactly_at = at
    after = at + dt.timedelta(seconds=1)

    fine_items = [
        {"kind": "book_row", "visible_at": before},
        {"kind": "quote", "visible_at": exactly_at},
        {"kind": "operator_config"},  # no visible_at: not this guard's concern
    ]
    iso.assert_no_future_data(fine_items, at)  # must not raise

    future_items = [
        {"kind": "book_row", "visible_at": before},
        {"kind": "news_item", "visible_at": after},
    ]
    with pytest.raises(iso.FutureDataHeld):
        iso.assert_no_future_data(future_items, at)


def test_an_arm_process_held_data_from_after_its_clock_rejects_naive_timestamps():
    """CLAUDE.md: "A naive datetime is an error, not a default-to-UTC."

    Both the cycle clock and any item's `visible_at` must be tz-aware, since
    a naive comparison could silently compare the wrong zones and let
    lookahead through unnoticed.
    """
    naive_at = dt.datetime(2026, 9, 21, 14, 30, 0)
    with pytest.raises(iso.NaiveReplayClock):
        iso.assert_no_future_data([], naive_at)

    aware_at = dt.datetime(2026, 9, 21, 14, 30, 0, tzinfo=UTC)
    naive_visible_at = dt.datetime(2026, 9, 21, 14, 29, 0)
    with pytest.raises(iso.NaiveReplayClock):
        iso.assert_no_future_data([{"visible_at": naive_visible_at}], aware_at)


# ==================================================== supplementary: H2/H3
def test_environment_allowlist_rejects_a_key_outside_the_pinned_set():
    """H2: an arm environment must contain nothing beyond the base allowlist
    plus its own session's pinned `TBOT_*` keys."""
    iso.assert_environment_allowlisted(
        {"PATH": "/bin", "HOME": "/scratch/home", "TBOT_DATA_DIR": "/scratch/data"}
    )
    iso.assert_environment_allowlisted(
        {"PATH": "/bin", "TBOT_DRY_RUN": "false"}, pinned_tbot_keys=["TBOT_DRY_RUN"]
    )
    with pytest.raises(iso.EnvironmentLeak):
        iso.assert_environment_allowlisted({"PATH": "/bin", "OPENROUTER_API_KEY": "leaked"})
    with pytest.raises(iso.EnvironmentLeak):
        # a "pinned key" that is not TBOT_*-prefixed does not widen anything
        iso.assert_environment_allowlisted(
            {"PATH": "/bin", "SUPABASE_DB_URL": "leaked"},
            pinned_tbot_keys=["SUPABASE_DB_URL"],
        )


def test_home_and_data_dir_guard_rejects_paths_outside_scratch(tmp_path):
    """H3: `HOME` and `TBOT_DATA_DIR` must resolve inside the arm's scratch
    root, since both are read at `tbot` import time (F13)."""
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    home = scratch / "home"
    data_dir = scratch / "home" / ".trading-bot"
    home.mkdir()
    data_dir.mkdir()
    iso.assert_home_and_data_dir_in_scratch(home, data_dir, scratch)  # ok

    real_home = tmp_path / "not-scratch"
    real_home.mkdir()
    with pytest.raises(iso.IsolationViolation):
        iso.assert_home_and_data_dir_in_scratch(real_home, data_dir, scratch)


# ==================================================== supplementary: clock
def test_frozen_clock_freezes_every_wall_clock_read_to_the_given_instant():
    at = dt.datetime(2026, 9, 21, 14, 30, 0, tzinfo=UTC)
    with iso.frozen_clock(at):
        assert dt.datetime.now(UTC) == at


def test_frozen_clock_rejects_a_naive_instant():
    naive_at = dt.datetime(2026, 9, 21, 14, 30, 0)
    with pytest.raises(iso.NaiveReplayClock), iso.frozen_clock(naive_at):
        pass  # pragma: no cover - must never be reached
