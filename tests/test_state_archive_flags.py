"""LEARNING-ARCHIVE (22 Nov 2026), "locked": what works on this Mac, and when the flag may be set.

Tested on this host (Darwin 25.6, APFS) and written down in the module docstring: mode 0444 alone does NOT stop the bot's own write
pattern (a temp file plus ``os.replace`` silently replaced the file, ``unlink`` worked); the user-immutable flag ``uchg`` does. The tests that
set a real flag ask for ``real_archive_flags`` (``tests/_archive_flags_off.py``), which clears every flag under the folder when the test ends.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import os
import shutil
import stat

import pytest

from tbot.ops import state_archive as sa
from tbot.ops.state_archive import LESSONS, ArchivePolicy, StateArchive

NOW = dt.datetime(2026, 11, 22, 18, 0, 0, tzinfo=dt.UTC)


def body(n: int) -> bytes:
    return json.dumps({"resolved": [{"decision_id": f"d{i}"} for i in range(n)]}).encode()


def test_the_immutable_flag_was_set_in_a_dry_run(tmp_path, archive_flag_calls):
    a = StateArchive(tmp_path, flags_enabled=lambda: False)
    a.on_save(LESSONS, body(2), now=NOW)
    assert archive_flag_calls == [], "a dry run set an immutable flag"
    assert os.stat(next((tmp_path / "learning-archive" / "versions" / LESSONS).iterdir())).st_mode & 0o777 == 0o444
    # anything that is not exactly True counts as a dry run, and a callable that fails is not a licence
    for each in (lambda: None, lambda: 1, lambda: "true", lambda: (_ for _ in ()).throw(RuntimeError("x"))):
        b = StateArchive(tmp_path / "other", flags_enabled=each)
        b.on_save(LESSONS, body(3), now=NOW)
    assert archive_flag_calls == []
    live = StateArchive(tmp_path / "live", flags_enabled=lambda: True)
    live.on_save(LESSONS, body(2), now=NOW)
    paths = {p: f for p, f in archive_flag_calls}
    version = str(next((tmp_path / "live" / "learning-archive" / "versions" / LESSONS).iterdir()))
    assert paths[version] == stat.UF_IMMUTABLE
    assert paths[str(live.manifest_path)] == stat.UF_APPEND, "the manifest is append-only, not immutable"


def test_the_flag_was_read_when_the_file_was_locked_not_when_the_archive_was_built(tmp_path, archive_flag_calls):
    state = {"dry": False}
    a = StateArchive(tmp_path, flags_enabled=lambda: state["dry"] is True)
    state["dry"] = True                                            # `--once` forces dry_run AFTER the build
    a.on_save(LESSONS, body(2), now=NOW)
    assert any(f == stat.UF_IMMUTABLE for _p, f in archive_flag_calls)
    archive_flag_calls.clear()
    state["dry"] = False
    a.on_save(LESSONS, body(3), now=NOW + dt.timedelta(minutes=1))
    assert archive_flag_calls == []


def test_the_flag_follows_the_named_constant(tmp_path, archive_flag_calls):
    a = StateArchive(tmp_path, flags_enabled=lambda: True, policy=ArchivePolicy(lock_with_immutable_flag=False))
    a.on_save(LESSONS, body(2), now=NOW)
    assert archive_flag_calls == []
    assert "switched off" in a.status()["locked"]
    assert sa.LOCK_VERSIONS_WITH_IMMUTABLE_FLAG is True


def test_a_mode_only_lock_was_called_locked(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(sa, "_flags_supported", lambda: False)
    a = StateArchive(tmp_path, flags_enabled=lambda: True)
    with caplog.at_level(logging.WARNING, logger="tbot.ops.state_archive"):
        a.on_save(LESSONS, body(2), now=NOW)
        a.on_save(LESSONS, body(3), now=NOW + dt.timedelta(minutes=1))
    warned = [r for r in caplog.records if "no file flags" in r.getMessage()]
    assert len(warned) == 1, "one WARNING per boot"
    assert len(a.versions(LESSONS)) == 2, "the bot went on archiving"
    assert a.status()["locked"] == "mode 0444 only (no file flags here)"


def test_a_failed_flag_call_was_not_a_failed_capture(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(sa, "_set_user_flags", lambda path, flags: False)
    a = StateArchive(tmp_path, flags_enabled=lambda: True)
    with caplog.at_level(logging.WARNING, logger="tbot.ops.state_archive"):
        assert a.on_save(LESSONS, body(2), now=NOW).status == "written"
    assert any("could not set the immutable flag" in r.getMessage() for r in caplog.records)


# ------------------------------------------------------------------ the real flag
def test_a_locked_version_was_overwritten_by_the_next_save(tmp_path, real_archive_flags):
    real_archive_flags(tmp_path)
    a = StateArchive(tmp_path, flags_enabled=lambda: True)
    a.on_save(LESSONS, body(2), now=NOW)
    folder = tmp_path / "learning-archive" / "versions" / LESSONS
    version = next(folder.iterdir())
    assert os.stat(version).st_flags & stat.UF_IMMUTABLE
    with pytest.raises(PermissionError):
        version.open("wb")
    with pytest.raises(PermissionError):
        os.unlink(version)
    with pytest.raises(PermissionError):
        os.chmod(version, 0o644)
    other = folder / "next.tmp"
    other.write_bytes(b"x")
    with pytest.raises(PermissionError):
        os.replace(other, version)                                 # the bot's own write pattern
    other.unlink()
    with pytest.raises(PermissionError):
        os.rename(version, folder / "moved")
    with pytest.raises(OSError):
        shutil.rmtree(tmp_path / "learning-archive" / "versions")
    assert version.read_bytes() == body(2)
    (folder / "new-file").write_bytes(b"a NEW file in the folder is allowed")


def test_an_archived_version_was_edited_in_place(tmp_path, real_archive_flags):
    """With the flag an edit in place is refused; if the flag is cleared and the file edited anyway (the owner, or a ransomware
    process of the same user), the checksum in the file's name and in the manifest finds it, and a restore never uses it."""
    real_archive_flags(tmp_path)
    a = StateArchive(tmp_path, flags_enabled=lambda: True)
    for n in (2, 3):
        a.on_save(LESSONS, body(n), now=NOW + dt.timedelta(minutes=n))
    newest = tmp_path / "learning-archive" / "versions" / LESSONS / a.versions(LESSONS)[-1]["file"]
    for mode in ("r+b", "ab", "wb"):
        with pytest.raises(PermissionError):
            newest.open(mode)
    os.chflags(newest, 0)
    os.chmod(newest, 0o644)
    newest.write_bytes(body(40))                                   # valid JSON, different bytes
    assert any("checksum" in p for p in a.verify()["problems"])
    (tmp_path / LESSONS).unlink(missing_ok=True)
    report = StateArchive(tmp_path, flags_enabled=lambda: True).restore_missing(now=NOW + dt.timedelta(minutes=30))
    assert (tmp_path / LESSONS).read_bytes() == body(2), "an edited version was restored"
    assert report.lock_cause


def test_the_manifest_was_rewritten_not_appended(tmp_path, real_archive_flags):
    real_archive_flags(tmp_path)
    a = StateArchive(tmp_path, flags_enabled=lambda: True)
    a.on_save(LESSONS, body(2), now=NOW)
    manifest = a.manifest_path
    assert os.stat(manifest).st_flags & stat.UF_APPEND
    with pytest.raises(PermissionError):
        manifest.open("wb")                                        # truncate
    with pytest.raises(PermissionError):
        os.unlink(manifest)
    a.on_save(LESSONS, body(3), now=NOW + dt.timedelta(minutes=1))   # an append still works
    seqs = [json.loads(line)["seq"] for line in manifest.read_text().splitlines()]
    assert seqs == [1, 2]


def test_retention_cleared_the_flag_before_it_removed_a_version(tmp_path, real_archive_flags):
    real_archive_flags(tmp_path)
    a = StateArchive(tmp_path, flags_enabled=lambda: True,
                     policy=ArchivePolicy(retain_newest=2, retain_recent_days=0, retain_daily_keep_days=0))
    tr = a.tracked("trials.json")
    for i in range(5):
        a.capture(tr, json.dumps({"i": i}).encode(), reason="sweep", now=dt.datetime(2026, 1, 1 + i, 15, tzinfo=dt.UTC))
    removed = a.prune(dt.datetime(2026, 6, 1, tzinfo=dt.UTC), apply=True)
    assert len(removed["trials.json"]) == 3
    assert len(list((tmp_path / "learning-archive" / "versions" / "trials.json").iterdir())) == 2


def test_unlock_lets_the_owner_delete_the_folder(tmp_path, real_archive_flags):
    real_archive_flags(tmp_path)
    a = StateArchive(tmp_path, flags_enabled=lambda: True)
    a.on_save(LESSONS, body(2), now=NOW)
    with pytest.raises(OSError):
        shutil.rmtree(tmp_path / "learning-archive")
    assert a.set_locks(lock=False) >= 2
    shutil.rmtree(tmp_path / "learning-archive")
    assert not (tmp_path / "learning-archive").exists()


def test_verify_reports_a_missing_flag(tmp_path, real_archive_flags):
    real_archive_flags(tmp_path)
    a = StateArchive(tmp_path, flags_enabled=lambda: True)
    a.on_save(LESSONS, body(2), now=NOW)
    assert a.verify(check_flags=True)["problems"] == []
    version = next((tmp_path / "learning-archive" / "versions" / LESSONS).iterdir())
    os.chflags(version, 0)
    assert any("immutable flag is not set" in p for p in a.verify(check_flags=True)["problems"])
    assert a.verify()["problems"] == [], "a flag is only checked when asked"


def test_the_suite_left_immutable_files_in_pytest_tmp(tmp_path, archive_flag_calls):
    """The autouse fixture: a full archive with flags enabled sets none, so the folder can be removed."""
    a = StateArchive(tmp_path, flags_enabled=lambda: True)
    a.on_save(LESSONS, body(2), now=NOW)
    assert archive_flag_calls, "the stub saw the flag calls"
    files = [p for p in (tmp_path / "learning-archive").rglob("*") if p.is_file()]
    assert files and all(not (getattr(os.stat(p), "st_flags", 0) & (stat.UF_IMMUTABLE | stat.UF_APPEND)) for p in files)
    shutil.rmtree(tmp_path / "learning-archive")
