"""LEARNING-ARCHIVE (22 Nov 2026), the archive itself: capture, checks, restore, retention, the allow-list.

The operator's words (Eastern time, 22 Nov 2026): 13:20:06 "can we do it for all? have 2 to 3 copies, one is running copy and
locked one which stores the versions of it. what say"; 13:28:01 "cool creating new copy everytime thats great".

Every test is named after the mistake it guards. They run on a temporary data folder; no flag is ever set here (``tests/_archive_flags_off.py``),
the flag tests are in ``tests/test_state_archive_flags.py``.
"""
from __future__ import annotations

import datetime as dt
import fcntl
import gzip
import json
import os
import sqlite3
import time

import pytest

from tbot.ops import state_archive as sa
from tbot.ops.state_archive import (
    LESSONS,
    ArchivePolicy,
    StateArchive,
    tracked_for,
)

NOW = dt.datetime(2026, 11, 22, 18, 0, 0, tzinfo=dt.UTC)           # Sun 13:00 ET


def lessons_bytes(n: int, *, mark: bool = True, extra: dict | None = None) -> bytes:
    body: dict = {"resolved": [{"decision_id": f"d{i}"} for i in range(n)], "pending": [], "entry": {}}
    if mark:
        body["calibration"] = {"judged_at_floor": {"opening_drive": {"n": 31, "wins": 10, "floor": 30}}}
    body.update(extra or {})
    return json.dumps(body, indent=2).encode("utf-8")


@pytest.fixture
def data(tmp_path):
    d = tmp_path / "data"
    d.mkdir()
    return d


def make(data, **kw) -> StateArchive:
    kw.setdefault("flags_enabled", lambda: False)
    return StateArchive(data, **kw)


def at(minutes: int = 0, *, base: dt.datetime = NOW) -> dt.datetime:
    return base + dt.timedelta(minutes=minutes)


def manifest(archive: StateArchive) -> list[dict]:
    text = archive.manifest_path.read_text()
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def others(report) -> list:
    """The report's items that are not about lessons.json (a boot with no lessons file also says `first_start`)."""
    return [i for i in report.items if i.name != LESSONS]


def version_files(archive: StateArchive, name: str):
    folder = archive.root / "versions" / name.replace("/", "__")
    return sorted(p for p in folder.iterdir() if not p.name.startswith(".")) if folder.exists() else []


# ------------------------------------------------------------------ capture
def test_an_unchanged_save_added_a_version(data):
    a = make(data)
    first = a.on_save(LESSONS, lessons_bytes(3), now=at(0))
    second = a.on_save(LESSONS, lessons_bytes(3), now=at(1))
    assert (first.status, second.status) == ("written", "unchanged")
    assert len(version_files(a, LESSONS)) == 1, "the same bytes made a second version"


def test_every_content_changing_save_wrote_a_new_locked_version(data):
    a = make(data)
    for n in (3, 4, 5):
        assert a.on_save(LESSONS, lessons_bytes(n), now=at(n)).status == "written"
    files = version_files(a, LESSONS)
    assert len(files) == 3
    for f in files:
        assert f.stat().st_mode & 0o777 == 0o444, "a version is mode 0444"
    lines = [m for m in manifest(a) if m["kind"] == "version"]
    assert [m["seq"] for m in manifest(a)] == [1, 2, 3], "the manifest's seq has a gap"
    assert [m["summary"]["resolved"] for m in lines] == [3, 4, 5]
    for m in lines:
        assert m["file"].split("-")[1].startswith(m["sha256"][:20]), "the file name carries the checksum"
        assert m["parsed"] is True and m["reason"] == "save"


def test_a_version_holds_the_exact_bytes_written(data):
    a = make(data)
    body = lessons_bytes(7)
    a.on_save(LESSONS, body, now=at(0))
    assert version_files(a, LESSONS)[0].read_bytes() == body


def test_a_naive_stamp_was_written_to_the_manifest(data):
    a = make(data)
    out = a.on_save(LESSONS, lessons_bytes(2), now=dt.datetime(2026, 11, 22, 13, 0))      # no zone
    assert out.status == "error" and "zone" in out.detail
    assert not a.manifest_path.exists() and version_files(a, LESSONS) == [], "a naive time wrote something"
    a.on_save(LESSONS, lessons_bytes(2), now=at(0))
    for m in manifest(a):
        assert dt.datetime.fromisoformat(m["captured_at"]).tzinfo is not None


def test_a_clock_that_went_backwards_made_an_old_version_the_newest(data):
    a = make(data)
    a.on_save(LESSONS, lessons_bytes(3), now=at(60))
    a.on_save(LESSONS, lessons_bytes(4), now=at(0))              # the host clock stepped back an hour
    versions = a.versions(LESSONS)
    assert [v["summary"]["resolved"] for v in versions] == [3, 4], "the later save sorted before the earlier one"
    assert versions[1]["captured_at"] > versions[0]["captured_at"]
    (data / LESSONS).unlink(missing_ok=True)
    make(data).restore_missing(now=at(120))
    assert (data / LESSONS).read_bytes() == lessons_bytes(4), "an older version was restored because the clock went back"


def test_the_archive_dated_a_day_by_the_utc_date(data):
    a = make(data)
    late = dt.datetime(2026, 11, 23, 2, 34, tzinfo=dt.UTC)            # 21:34 ET on 22 Nov: the UTC date is already 23 Nov
    a.on_save(LESSONS, lessons_bytes(2), now=late)
    assert [m["market_date"] for m in manifest(a)] == ["2026-11-22"]


def test_a_corrupt_new_file_never_counted_as_a_good_version(data):
    a = make(data)
    a.on_save(LESSONS, lessons_bytes(3), now=at(0))
    bad = a.on_save(LESSONS, b'{"resolved": [', now=at(1))
    assert bad.status == "quarantined"
    assert len(a.versions(LESSONS)) == 1
    q = list((a.root / "quarantine" / LESSONS).iterdir())
    assert len(q) == 1
    # the same bad bytes again do not pile up
    a.on_save(LESSONS, b'{"resolved": [', now=at(2))
    assert len(list((a.root / "quarantine" / LESSONS).iterdir())) == 1


def test_a_shorter_lessons_file_became_a_good_version(data):
    a = make(data)
    a.on_save(LESSONS, lessons_bytes(5), now=at(0))
    out = a.on_save(LESSONS, lessons_bytes(2), now=at(1))
    assert out.status == "quarantined", "fewer resolved lessons than the newest good version is an anomaly"
    assert [v["summary"]["resolved"] for v in a.versions(LESSONS)] == [5]
    q = [m for m in manifest(a) if m["kind"] == "quarantine"]
    assert q and "5" in q[0]["why"]


def test_two_sweeps_interleaved_in_the_manifest(data):
    a = make(data)
    a.on_save(LESSONS, lessons_bytes(2), now=at(0))
    fd = os.open(a.root / ".lock", os.O_RDWR)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)             # another process holds the writer's lock
        other = make(data)
        out = other.on_save(LESSONS, lessons_bytes(9), now=at(1))
        assert out.status == "skipped", "a second writer wrote while the first held the lock"
        assert len(manifest(a)) == 1
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)
    assert make(data).on_save(LESSONS, lessons_bytes(9), now=at(2)).status == "written"
    assert [m["seq"] for m in manifest(a)] == [1, 2]


def test_a_crash_between_the_version_and_the_manifest_lost_the_version(data):
    a = make(data)
    a.on_save(LESSONS, lessons_bytes(2), now=at(0))
    body = lessons_bytes(3)
    sha = sa.hashlib.sha256(body).hexdigest()
    folder = a.root / "versions" / LESSONS
    orphan = folder / f"{at(1).strftime(sa._STAMP)}-{sha[:20]}.json"
    orphan.write_bytes(body)                                       # the version file made it; the manifest line did not
    fake = folder / f"{at(2).strftime(sa._STAMP)}-{'0' * 20}.json"
    fake.write_bytes(lessons_bytes(4))                             # a name that does not carry its own checksum
    (folder / ".left.tmp").write_bytes(b"half")
    b = make(data)
    b.on_save(LESSONS, lessons_bytes(5), now=at(3))
    names = [v["file"] for v in b.versions(LESSONS)]
    assert orphan.name in names, "the orphan version was not adopted"
    assert fake.name not in names, "a file whose name does not match its checksum was adopted"
    assert not (folder / ".left.tmp").exists(), "a leftover temp file was kept"
    assert any(m["kind"] == "adopted" for m in manifest(b))


def test_a_save_that_failed_to_archive_stopped_the_save_at_the_archive(data, monkeypatch, caplog):
    a = make(data)
    monkeypatch.setattr(a, "_write_new_file", lambda *x, **k: (_ for _ in ()).throw(OSError("disk is full")))
    for _ in range(3):
        out = a.on_save(LESSONS, lessons_bytes(2), now=at(0))
        assert out.status == "error"
    warnings = [r for r in caplog.records if "could not capture" in r.getMessage()]
    assert len(warnings) == 1, "one WARNING an hour per cause, not one per save"


def test_an_unusable_archive_folder_raised_in_the_save(data, caplog):
    (data / sa.ARCHIVE_DIRNAME).write_text("a regular file where the folder should be")
    a = make(data)
    out = a.on_save(LESSONS, lessons_bytes(2), now=at(0))
    assert out.status == "skipped"
    assert a.status()["broken"]
    swept = a.sweep(now=at(1))                                     # a sweep on a broken archive: no raise, nothing written
    assert (swept.written == [] and not swept.errors) or swept.skipped


def test_a_secret_file_was_archived(data):
    for t in tracked_for():
        assert not sa.looks_secret(t.name), f"{t.name} looks like a credential file"
    (data / "rules").mkdir()
    (data / "rules" / "registry_log.jsonl").write_text('{"a": 1}\n')
    (data / "rules" / "token.json").write_text("{}")
    (data / "rules" / "api_key.json").write_text("{}")
    (data / "rules" / "notes.txt").write_text("x")
    (data / ".env").write_text("SECRET=1")
    (data / "tbot.sqlite3").write_bytes(b"ledger")
    a = make(data)
    a.sweep(now=at(0))
    a.daily_set(dt.datetime(2026, 11, 22, 23, 0, tzinfo=dt.UTC))
    assert a.tracked(".env") is None and a.tracked("tbot.sqlite3") is None and a.tracked("rules/token.json") is None
    assert a.tracked("rules/registry_log.jsonl") is not None
    archived = {m["name"] for m in manifest(a) if m["kind"] == "version"}
    assert archived == {"rules/registry_log.jsonl"}, archived
    assert a.tracked("rules/deeper/x.json") is None and a.tracked("../x.json") is None


# ------------------------------------------------------------------ the sweep and the daily set
def test_the_registered_rule_files_were_not_in_the_archive(data):
    """The 8 registered rules live in `rules/registered/` (write-once, named by their checksum in the registry log). A lost one is a
    `RegistryDamaged` at the next nightly run, and nothing else holds a copy. They are captured once each and put back when missing."""
    registered = data / "rules" / "registered"
    registered.mkdir(parents=True)
    name = "long_term@inverse.v1." + "5e8420dd9e5a2add90b80e72b83b590ea76202487e82236162e993a435ab284b" + ".json"
    (registered / name).write_text('{"rule_id": "long_term@inverse"}')
    (registered / "notes.txt").write_text("not a rule")
    (data / "rules" / "registry_log.jsonl").write_text('{"event": "registered"}\n')
    a = make(data)
    assert a.tracked(f"rules/registered/{name}") is not None
    assert a.tracked("rules/registered/deeper/x.json") is None and a.tracked("rules/registered/token.json") is None
    out = a.sweep(now=at(0))
    assert sorted(out.written) == sorted([f"rules/registered/{name}", "rules/registry_log.jsonl"])
    (registered / name).unlink()
    report = make(data).restore_missing(now=at(5))
    assert (registered / name).read_text() == '{"rule_id": "long_term@inverse"}'
    assert (registered / name).stat().st_mode & 0o777 == 0o444, "a registered rule is write-once: mode 0444, as the registry makes it"
    assert [i.name for i in others(report)] == [f"rules/registered/{name}"]


def test_the_sweep_wrote_a_version_only_when_a_file_changed(data):
    (data / "trials.json").write_text('{"a": 1}')
    (data / "opening_drive.json").write_text('{"2026-11-20": {"fires": 1}}')
    a = make(data)
    first = a.sweep(now=at(0))
    assert sorted(first.written) == ["opening_drive.json", "trials.json"]
    second = a.sweep(now=at(1))
    assert second.written == []
    (data / "trials.json").write_text('{"a": 2}')
    third = a.sweep(now=at(2))
    assert third.written == ["trials.json"]
    (data / "trials.json").write_text('{"a": 2}')                   # rewritten with the same bytes: a new mtime, no new version
    os.utime(data / "trials.json", (time.time() + 5, time.time() + 5))
    assert a.sweep(now=at(3)).written == []
    assert len(a.versions("trials.json")) == 2


def test_the_archive_copied_the_lab_journal_every_cycle(data):
    journal = data / "lab_events.jsonl"
    journal.write_text('{"e": 1}\n{"e": 2}\n{"e": 3')                # the last line is torn
    (data / "trials.json").write_text("{}")
    a = make(data)
    swept = a.sweep(now=at(0))
    assert "lab_events.jsonl" not in swept.written, "the journal is a daily copy, never a per-cycle one"
    before = dt.datetime(2026, 11, 22, 20, 0, tzinfo=dt.UTC)         # 15:00 ET
    assert a.daily_set(before).skipped == "before the daily-set time"
    assert a.versions("lab_events.jsonl") == []
    after = dt.datetime(2026, 11, 22, 21, 31, tzinfo=dt.UTC)         # 16:31 ET
    out = a.daily_set(after)
    assert out.written == ["lab_events.jsonl"]
    v = a.versions("lab_events.jsonl")[0]
    assert v["file"].endswith(".jsonl.gz") and v["parsed"] is True
    body = gzip.decompress((a.root / "versions" / "lab_events.jsonl" / v["file"]).read_bytes()).decode()
    assert body == '{"e": 1}\n{"e": 2}\n', "a torn last line was copied"
    assert a.daily_set(after + dt.timedelta(minutes=5)).written == [], "the daily set ran twice on one date"
    assert any(m["kind"] == "daily_set" and m["market_date"] == "2026-11-22" for m in manifest(a))
    journal.write_text('{"e": 1}\n{"e": 2}\n{"e": 3}\n')
    nxt = a.daily_set(after + dt.timedelta(days=1))
    assert nxt.written == ["lab_events.jsonl"]


def test_a_sqlite_file_was_copied_with_the_live_file_open(data):
    db = data / "rule_loop.sqlite3"
    con = sqlite3.connect(db)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("CREATE TABLE t (x INTEGER)")
    con.executemany("INSERT INTO t VALUES (?)", [(i,) for i in range(50)])
    con.commit()                                                   # left OPEN: the nightly loop's connection
    a = make(data)
    out = a.daily_set(dt.datetime(2026, 11, 22, 22, 0, tzinfo=dt.UTC))
    assert "rule_loop.sqlite3" in out.written
    v = a.versions("rule_loop.sqlite3")[0]
    copy = data / "copy.sqlite3"
    copy.write_bytes((a.root / "versions" / "rule_loop.sqlite3" / v["file"]).read_bytes())
    check = sqlite3.connect(copy)
    assert check.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 50
    check.close()
    assert con.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 50, "the source was changed"
    con.close()
    # a 0-byte file is not a database: skipped (a second data folder, so the copy above stays unique)
    zero = data / "zero"
    zero.mkdir()
    (zero / "rule_loop.sqlite3").write_bytes(b"")
    assert "rule_loop.sqlite3" not in make(zero).daily_set(dt.datetime(2026, 11, 22, 22, 0, tzinfo=dt.UTC)).written


def test_the_sidecar_files_left_the_allow_list_with_the_model_layer(data):
    """D12 (25 Nov 2026): the twelve sidecar names, the policy flag and the constant that named them are gone."""
    (data / "llm_board.json").write_text("{}")
    a = make(data)
    assert a.tracked("llm_board.json") is None
    assert not hasattr(sa, "ARCHIVE_SIDECAR_FILES")
    assert not hasattr(ArchivePolicy(), "include_sidecar")
    assert all(t.group != "sidecar" for t in tracked_for())
    assert not any(t.name.startswith("llm") or t.name in ("council_nightly.json", "daily_review_nightly.json")
                   for t in tracked_for())


def test_the_final_sweep_at_shutdown_blocked_the_exit(data, monkeypatch):
    for name in ("trials.json", "opening_drive.json", "macd_rsi.json", "long_term.json", "calibration.json"):
        (data / name).write_text("{}")
    a = make(data)
    real = a.capture_file

    def slow(*args, **kwargs):
        time.sleep(0.4)
        return real(*args, **kwargs)

    monkeypatch.setattr(a, "capture_file", slow)
    started = time.monotonic()
    out = a.sweep(now=at(0), reason="close", budget_s=sa.FINAL_SWEEP_BUDGET_S)
    assert time.monotonic() - started < sa.FINAL_SWEEP_BUDGET_S + 0.6
    assert out.out_of_time and len(out.written) < 5
    assert sa.FINAL_SWEEP_BUDGET_S == 1.0


def test_the_free_disk_floor_skipped_archiving_and_never_blocked(data):
    a = make(data, policy=ArchivePolicy(free_disk_floor_bytes=1 << 60))
    out = a.on_save(LESSONS, lessons_bytes(2), now=at(0))
    assert out.status == "skipped" and not a.manifest_path.exists()


# ------------------------------------------------------------------ the boot restore (R1 to R7)
def seed(data, *counts: int, start: int = 0) -> StateArchive:
    a = make(data)
    for i, n in enumerate(counts):
        a.on_save(LESSONS, lessons_bytes(n), now=at(start + i))
    return a


def test_both_lessons_files_deleted_restarted_the_bot_from_zero(data):
    a = seed(data, 3, 4, 5)
    (data / LESSONS).write_bytes(lessons_bytes(5))
    (data / "lessons.json.bak").write_bytes(lessons_bytes(4))
    (data / LESSONS).unlink()
    (data / "lessons.json.bak").unlink()
    report = make(data).restore_missing(now=at(30))
    assert report.lessons_restored and report.lock_cause is None
    assert (data / LESSONS).read_bytes() == lessons_bytes(5), "the newest good version was not put back"
    assert (data / LESSONS).stat().st_mode & 0o777 == 0o600
    item = next(i for i in report.items if i.action == "restored")
    assert item.name == LESSONS and item.resolved == 5 and item.age_s is not None
    assert [m["kind"] for m in manifest(a)][-1] == "restore"


def test_a_corrupt_archived_version_was_restored(data):
    a = seed(data, 3, 4, 5)
    newest = version_files(a, LESSONS)[-1]
    os.chmod(newest, 0o644)
    newest.write_bytes(b'{"resolved": [')                           # damaged after it was written
    report = make(data).restore_missing(now=at(30))
    assert (data / LESSONS).read_bytes() == lessons_bytes(4), "the damaged newest version was used"
    assert report.lock_cause and "older archived version" in report.lock_cause, (
        "an older version was restored and the drive lock stayed open")


def test_an_archived_version_whose_checksum_did_not_match_was_restored(data):
    a = seed(data, 3, 4, 5)
    newest = version_files(a, LESSONS)[-1]
    os.chmod(newest, 0o644)
    newest.write_bytes(lessons_bytes(50))                          # valid JSON, edited in place: the checksum must catch it
    report = make(data).restore_missing(now=at(30))
    assert (data / LESSONS).read_bytes() == lessons_bytes(4)
    assert report.lock_cause


def test_a_restore_from_an_older_version_left_the_drive_lock_open(data):
    a = seed(data, 3, 4)
    os.chmod(version_files(a, LESSONS)[-1], 0o644)
    version_files(a, LESSONS)[-1].unlink()
    report = make(data).restore_missing(now=at(30))
    assert report.lock_cause, "the restored version is not the newest manifest entry: the lock must fail closed"
    assert report.lessons_restored


def test_a_restore_by_command_of_an_older_version_flags_the_lock_once(data):
    a = seed(data, 3, 4, 5)
    (data / LESSONS).write_bytes(lessons_bytes(5))
    older = a.versions(LESSONS)[0]["file"]
    out = a.restore_version(LESSONS, older, apply=True, now=at(40))
    assert out["ok"] and out["applied"] and out["older"]
    assert (data / LESSONS).read_bytes() == lessons_bytes(3)
    first = make(data).restore_missing(now=at(50))
    assert first.lock_cause and "restored by command" in first.lock_cause
    second = make(data).restore_missing(now=at(60))
    assert second.lock_cause is None, "the note was repeated at every boot"


def test_a_deliberate_rollback_to_fewer_lessons_was_flagged_at_every_boot(data):
    """The operator restores an older, shorter version on purpose. The count floor restarts there: no R7 at every boot, and the
    saves after it are good versions, not anomalies."""
    a = seed(data, 3, 4, 5)
    (data / LESSONS).write_bytes(lessons_bytes(5))
    older = a.versions(LESSONS)[0]["file"]
    assert a.restore_version(LESSONS, older, apply=True, now=at(40))["applied"]
    boot = make(data).restore_missing(now=at(50))
    assert [i.action for i in boot.items if i.action == "behind_archive"] == [], "a deliberate roll-back was called a short file"
    after = make(data)
    assert after.on_save(LESSONS, lessons_bytes(3, extra={"a": 1}), now=at(51)).status == "written"
    assert after.on_save(LESSONS, lessons_bytes(4, extra={"a": 1}), now=at(52)).status == "written"
    # the old, longer versions are still there for the restore command
    assert len(after.versions(LESSONS)) == 5
    # but the floor is the lower of the two only until something is captured after the restore
    assert after.on_save(LESSONS, lessons_bytes(2, extra={"b": 1}), now=at(53)).status == "quarantined"


def test_a_restore_overwrote_without_archiving_the_replaced_copy(data):
    a = seed(data, 3, 4, 5)
    working = lessons_bytes(4, extra={"hand": "edit"})
    (data / LESSONS).write_bytes(working)
    dry = a.restore_version(LESSONS, None, apply=False, now=at(40))
    assert dry["ok"] and not dry["applied"] and (data / LESSONS).read_bytes() == working, "a dry run wrote"
    out = a.restore_version(LESSONS, None, apply=True, now=at(41))
    assert out["applied"] and (data / LESSONS).read_bytes() == lessons_bytes(5)
    kept = list((a.root / "quarantine" / LESSONS).iterdir())
    assert len(kept) == 1 and kept[0].read_bytes() == working, "the copy the restore replaced was not archived first"
    q = [m for m in manifest(a) if m["kind"] == "quarantine"]
    assert q[-1]["reason"] == "replaced_by_restore"
    assert not out["older"]


def test_an_emptied_lessons_file_that_still_parsed_was_called_a_first_start(data):
    a = seed(data, 3, 4, 5)
    (data / LESSONS).write_bytes(lessons_bytes(0, mark=False))
    report = make(data).restore_missing(now=at(30))
    assert (data / LESSONS).read_bytes() == lessons_bytes(0, mark=False), "an emptied file was overwritten by itself (Q6 says: wait for the command)"
    assert report.lock_cause and "shorter than the archive" in report.lock_cause
    assert [i.action for i in report.items] == ["behind_archive"]
    assert not report.lessons_restored
    # one line of the constant restores it by itself, and keeps the damaged copy first
    auto = make(data, policy=ArchivePolicy(restore_parseable_automatically=True)).restore_missing(now=at(31))
    assert (data / LESSONS).read_bytes() == lessons_bytes(5) and auto.lessons_restored
    assert any(m["kind"] == "quarantine" and m["reason"] == "shorter_than_archive" for m in manifest(a))


def test_a_valid_working_file_is_never_touched(data):
    seed(data, 3, 4)
    (data / LESSONS).write_bytes(lessons_bytes(6))                 # longer than the archive: normal
    report = make(data).restore_missing(now=at(30))
    assert report.items == [] and report.lock_cause is None
    assert (data / LESSONS).read_bytes() == lessons_bytes(6)


def test_the_damaged_working_file_was_overwritten_without_being_kept(data):
    seed(data, 3, 4, 5)
    (data / LESSONS).write_bytes(b'{"resolved": [{"decision_')
    report = make(data).restore_missing(now=at(30))
    assert (data / LESSONS).read_bytes() == lessons_bytes(5)
    assert [i.action for i in report.items][:2] == ["quarantined_damaged", "restored"]
    kept = list((make(data).root / "quarantine" / LESSONS).iterdir())
    assert kept and kept[0].read_bytes() == b'{"resolved": [{"decision_'


def test_a_stale_backup_was_preferred_over_a_fresher_archived_version(data):
    # Fix round 2 (VERIFY-1, V-1): this test first deferred to a 2-lesson backup beside a 5-lesson archive. A backup SHORTER than the
    # archive, or without a mark the archive holds, is no longer trusted (`tests/test_state_archive_fix_round_2.py`). The intent stays for a
    # backup that is NOT shorter and keeps the mark: newer than the archive, it is a save the archive did not take, and `load` reads it.
    seed(data, 3, 4, 5)
    bak = data / "lessons.json.bak"
    bak.write_bytes(lessons_bytes(6))
    os.utime(bak, (time.time() + 3600, time.time() + 3600))        # the backup is newer than the newest archived version
    report = make(data).restore_missing(now=at(30))
    assert [i.action for i in report.items] == ["left_to_bak"]
    assert not (data / LESSONS).exists(), "the archive restored over a newer backup"
    os.utime(bak, (1_000_000_000, 1_000_000_000))                  # an OLD backup: the fresher archived version wins
    report = make(data).restore_missing(now=at(31))
    assert report.lessons_restored and (data / LESSONS).read_bytes() == lessons_bytes(5)


def test_the_stamped_hand_backups_were_used_as_a_restore_source(data):
    hand = data / "lessons.json.bak.20260918-112104"
    hand.write_bytes(lessons_bytes(16, mark=False))
    # no archive, no ledger fills: a first start; the hand copy is never used
    report = make(data).restore_missing(lambda: (0, []), now=at(0))
    assert report.first_start and not (data / LESSONS).exists()
    assert "hand copies exist and are not used" in report.items[0].detail
    # an archive exists: it is used, and the ERROR names the hand copies
    a = seed(data, 3, 4)
    report = make(data).restore_missing(lambda: (0, []), now=at(30))
    assert (data / LESSONS).read_bytes() == lessons_bytes(4)
    assert "not used" in report.items[0].detail and "predate the drive mark" in report.items[0].detail
    assert a is not None


def test_a_hand_copy_bak_stamp_was_restored(data):
    """The stamped hand copies (`lessons.json.bak.<stamp>`, 18 Sep) are not the `.bak` and are never a restore source, even when they
    are newer than every archived version: they predate the drive mark."""
    seed(data, 3, 4)
    hand = data / "lessons.json.bak.20260918-112104"
    hand.write_bytes(lessons_bytes(16, mark=False))
    os.utime(hand, (time.time() + 7200, time.time() + 7200))       # newer than the archive
    report = make(data).restore_missing(lambda: (0, []), now=at(30))
    assert (data / LESSONS).read_bytes() == lessons_bytes(4), "a stamped hand copy was used (or preferred) as a restore source"
    assert [i.action for i in report.items] == ["restored"]
    assert hand.read_bytes() == lessons_bytes(16, mark=False), "the hand copy was changed"


def test_an_empty_lessons_file_was_restored_automatically(data):
    """Q6: a file that PARSES but holds nothing (`{}`, an empty resolved list) is not put back by itself. A file that does not parse
    (zero bytes, a torn write) is damaged and is (R3, after the damaged copy is kept)."""
    seed(data, 3, 4, 5)
    for empty in (b"{}", json.dumps({"resolved": []}).encode()):
        (data / LESSONS).write_bytes(empty)
        report = make(data).restore_missing(now=at(30))
        assert (data / LESSONS).read_bytes() == empty, "a parseable empty file was restored automatically"
        assert report.lock_cause and not report.lessons_restored
    (data / LESSONS).write_bytes(b"")
    report = make(data).restore_missing(now=at(31))
    assert (data / LESSONS).read_bytes() == lessons_bytes(5) and report.lessons_restored
    assert list((data / "learning-archive" / "quarantine" / LESSONS).iterdir()), "the zero-byte file was not kept first"


def test_the_drive_got_its_prior_back_when_the_whole_data_folder_was_empty_but_the_ledger_held_fills(data):
    a = make(data)
    report = a.restore_missing(lambda: (12, ["opening_drive", "long_term"]), now=at(0))
    assert report.lock_cause and "12 real fill(s)" in report.lock_cause and "not a first start" in report.lock_cause
    assert not report.first_start
    # nothing in the ledger: a genuine first start, and the drive keeps learning from its prior
    clean = make(data).restore_missing(lambda: (0, []), now=at(1))
    assert clean.first_start and clean.lock_cause is None
    # the ledger could not be read: NOT a first start. Fix round 1 (S3, 22 Nov 2026): this line used to say "unknown is not a loss" and
    # assert `first_start`; section 2 of CLAUDE.md and the W3-DRIVELOCK entry say a lock that cannot read its state fails closed, and a
    # ledger that cannot answer is the one case where the code cannot tell a first start from a lost record. The cost of the closed
    # answer is a held shadow strategy.
    def broken():
        raise RuntimeError("no such table: fill")
    unknown = make(data).restore_missing(broken, now=at(2))
    assert unknown.lock_cause and not unknown.first_start
    # no witness given at all (a test-only call; `app._restore_state_archive` always passes one)
    assert make(data).restore_missing(now=at(3)).first_start


def test_the_ledger_witness_answer_follows_the_named_constant(data):
    witness = lambda: (3, ["opening_drive"])                       # noqa: E731
    off = make(data, policy=ArchivePolicy(ledger_witness_fails_closed=False)).restore_missing(witness, now=at(0))
    assert off.lock_cause is None and [i.action for i in off.items] == ["ledger_witness"]
    assert sa.LEDGER_WITNESS_FAILS_CLOSED is True
    assert make(data).restore_missing(witness, now=at(1)).lock_cause


def test_a_deleted_halt_latch_read_as_never_armed(data):
    latch = data / "losing_streak_halt.json"
    latch.write_text(json.dumps({"halted": True, "reason": "two losing days"}))
    a = make(data)
    a.sweep(now=at(0))
    latch.unlink()
    report = make(data).restore_missing(now=at(1))
    assert json.loads(latch.read_text())["halted"] is True, "a missing latch was read as never armed"
    assert [i.action for i in others(report)] == ["restored"]
    # a latch that EXISTS but cannot be read is not touched (R3b: today's fail-closed behaviour)
    latch.write_text("{not json")
    assert others(make(data).restore_missing(now=at(2))) == []
    assert latch.read_text() == "{not json"


def test_a_file_deleted_on_purpose_was_restored_for_ever(data):
    f = data / "opening_drive.json"
    f.write_text("{}")
    a = make(data)
    a.sweep(now=at(0))
    f.unlink()
    assert a.forget("opening_drive.json", apply=False)["applied"] is False
    assert a.forget("opening_drive.json", apply=True)["applied"] is True
    assert others(make(data).restore_missing(now=at(1))) == [] and not f.exists()
    f.write_text('{"x": 1}')                                       # a NEWER version is restorable again
    a2 = make(data)
    a2.sweep(now=at(2))
    f.unlink()
    assert [i.action for i in others(make(data).restore_missing(now=at(3)))] == ["restored"]


def test_the_lab_journal_was_restored_from_its_daily_copy(data):
    journal = data / "lab_events.jsonl"
    journal.write_text('{"e": 1}\n{"e": 2}\n')
    a = make(data)
    a.daily_set(dt.datetime(2026, 11, 22, 22, 0, tzinfo=dt.UTC))
    journal.unlink()
    report = make(data).restore_missing(now=at(600))
    assert journal.read_text() == '{"e": 1}\n{"e": 2}\n' and [i.action for i in others(report)] == ["restored"]


def test_a_command_only_file_is_restored_by_command_only(data):
    """Was ``test_the_sidecar_files_are_restored_by_command_only`` (the model sidecar's boards, removed on 25 Nov 2026,
    D12). The same rule holds for the settings copy: restored only by the operator's command."""
    board = data / "config_cache.json"
    board.write_text('{"a": 1}')
    a = make(data)
    a.daily_set(dt.datetime(2026, 11, 22, 22, 0, tzinfo=dt.UTC))
    board.unlink()
    assert others(make(data).restore_missing(now=at(600))) == [], "a command-only file was restored by itself"
    out = make(data).restore_version("config_cache.json", None, apply=True, now=at(601))
    assert out["applied"] and board.read_text() == '{"a": 1}'


def test_a_reporting_style_plan_wrote_nothing(data):
    seed(data, 3, 4)
    (data / LESSONS).unlink(missing_ok=True)
    before = sorted(p.name for p in data.rglob("*"))
    report = make(data).restore_missing(now=at(30), plan_only=True)
    assert [i.action for i in report.items] == ["would_restore"]
    assert sorted(p.name for p in data.rglob("*")) == before and not (data / LESSONS).exists()


def test_a_naive_clock_failed_the_boot_restore(data):
    report = make(data).restore_missing(now=dt.datetime(2026, 11, 22, 13, 0))
    # Fix round 2 (VERIFY-1, V-2): the refused naive clock still restores nothing, and since lessons.json is missing here the failed
    # restore now holds the drive (one `restore_failed` item and a lock flag), where it first said nothing.
    assert report.errors and [i.action for i in report.items] == ["restore_failed"] and report.lock_cause


# ------------------------------------------------------------------ retention
def test_the_archive_grew_without_limit(data):
    a = make(data)
    start = dt.datetime(2026, 7, 1, 15, 0, tzinfo=dt.UTC)
    days = 150
    for d in range(days):
        for k in range(3):
            stamp = start + dt.timedelta(days=d, minutes=10 * k)
            a.capture(a.tracked("trials.json"), json.dumps({"day": d, "k": k}).encode(), reason="sweep", now=stamp)
    today = start + dt.timedelta(days=days - 1, hours=8)
    assert len(a.versions("trials.json")) == days * 3
    removed = a.prune(today, apply=True)["trials.json"]
    left = a.versions("trials.json")
    assert len(left) == days * 3 - len(removed)
    bound = sa.RETAIN_NEWEST_PER_NAME + 3 * (sa.RETAIN_RECENT_EASTERN_DAYS + 1) + sa.RETAIN_DAILY_KEEP_DAYS + 1
    assert len(left) <= bound, f"{len(left)} versions kept, the rules allow {bound}"
    today_et = today.astimezone(sa.ET).date()
    recent = {v["file"] for v in left if v["market_date"] >= (today_et - dt.timedelta(days=14)).isoformat()}
    assert len(recent) >= 3 * 14, "a version of the last 14 days was removed"
    older = [v for v in left if v["market_date"] < (today_et - dt.timedelta(days=14)).isoformat()]
    days_kept = [v["market_date"] for v in older]
    assert len(days_kept) == len(set(days_kept)), "an older day kept more than its last version"
    for v in left:
        assert (a.root / "versions" / "trials.json" / v["file"]).exists()
    for gone in removed:
        assert not (a.root / "versions" / "trials.json" / gone).exists()
    assert sum(1 for m in manifest(a) if m["kind"] == "prune") == len(removed)
    assert a.verify()["problems"] == [], a.verify()


def test_the_six_defaults_are_the_operators_and_each_is_one_constant():
    assert sa.OFF_MACHINE_COPY is None
    assert (sa.RETAIN_NEWEST_PER_NAME, sa.RETAIN_RECENT_EASTERN_DAYS, sa.RETAIN_DAILY_KEEP_DAYS, sa.RETAIN_DAILY_COPIES) == (30, 14, 120, 30)
    assert sa.LEDGER_WITNESS_FAILS_CLOSED is True
    assert sa.LOCK_VERSIONS_WITH_IMMUTABLE_FLAG is True
    assert not hasattr(sa, "ARCHIVE_SIDECAR_FILES")     # D12 (25 Nov 2026)
    assert sa.RESTORE_DAMAGED_BUT_PARSEABLE_AUTOMATICALLY is False
    assert sa.DAILY_SET_FROM_ET.hour == 16 and sa.DAILY_SET_FROM_ET.minute == 30
    p = ArchivePolicy()
    assert (p.retain_newest, p.retain_recent_days, p.retain_daily_keep_days, p.retain_daily_copies) == (30, 14, 120, 30)
    assert p.size_cap_bytes == 1 << 30 and p.free_disk_floor_bytes == 5 << 30


def test_retention_deleted_the_last_good_version(data):
    a = make(data, policy=ArchivePolicy(retain_newest=3, retain_recent_days=0, retain_daily_keep_days=0))
    tr = a.tracked("trials.json")
    start = dt.datetime(2026, 1, 1, 15, 0, tzinfo=dt.UTC)
    for i in range(6):
        a.capture(tr, json.dumps({"i": i}).encode(), reason="sweep", now=start + dt.timedelta(days=i))
    for i in range(40):                                              # a flood of corrupt files
        a.capture(tr, b"{broken" + str(i).encode(), reason="sweep", now=start + dt.timedelta(days=10, minutes=i))
    now = start + dt.timedelta(days=60)
    a.prune(now, apply=True)
    assert len(a.versions("trials.json")) == 3, "never below the newest N good versions"
    assert [v["file"] for v in a.versions("trials.json")] == sorted(v["file"] for v in a.versions("trials.json"))
    assert len(list((a.root / "quarantine" / "trials.json").iterdir())) <= 3, "quarantine grew without limit"
    # the version a restore named is kept, even if it is old
    first = a.versions("trials.json")[0]["file"]
    out = a.restore_version("trials.json", first, apply=True, now=now)
    assert out["ok"]
    for i in range(6, 12):
        a.capture(tr, json.dumps({"i": i}).encode(), reason="sweep", now=start + dt.timedelta(days=70 + i))
    a.prune(start + dt.timedelta(days=100), apply=True)
    assert first in {v["file"] for v in a.versions("trials.json")}, "the version a restore named was pruned"
    # the newest version failing its check blocks the prune of that name
    newest = a.versions("trials.json")[-1]["file"]
    path = a.root / "versions" / "trials.json" / newest
    os.chmod(path, 0o644)
    path.write_bytes(b"{")
    before = len(a.versions("trials.json"))
    a.prune(start + dt.timedelta(days=200), apply=True)
    assert len(a.versions("trials.json")) == before, "a prune ran while the newest version failed its check"


def test_a_prune_dry_run_removed_nothing(data):
    a = make(data, policy=ArchivePolicy(retain_newest=2, retain_recent_days=0, retain_daily_keep_days=0))
    tr = a.tracked("trials.json")
    for i in range(5):
        a.capture(tr, json.dumps({"i": i}).encode(), reason="sweep", now=dt.datetime(2026, 1, 1 + i, 15, tzinfo=dt.UTC))
    dry = a.prune(dt.datetime(2026, 6, 1, tzinfo=dt.UTC), apply=False)
    assert len(dry["trials.json"]) == 3 and len(a.versions("trials.json")) == 5


def test_daily_copies_keep_the_newest_thirty(data):
    a = make(data)
    journal = data / "lab_events.jsonl"
    for d in range(40):
        journal.write_text(json.dumps({"day": d}) + "\n")
        a.daily_set(dt.datetime(2026, 10, 1, 22, 0, tzinfo=dt.UTC) + dt.timedelta(days=d))
    assert len(a.versions("lab_events.jsonl")) <= sa.RETAIN_DAILY_COPIES, "daily copies grew past the newest 30"
    assert len(a.versions("lab_events.jsonl")) == 30


def test_the_size_cap_stopped_lab_journal_copies_first(data):
    a = make(data, policy=ArchivePolicy(size_cap_bytes=10))
    (data / "lab_events.jsonl").write_text('{"e": 1}\n')
    (data / "config_cache.json").write_text('{"a": 1}')              # D12: was the sidecar's llm_board.json
    a.on_save(LESSONS, lessons_bytes(2), now=at(0))                  # fills the cap
    out = a.daily_set(dt.datetime(2026, 11, 22, 22, 0, tzinfo=dt.UTC))
    assert "lab_events.jsonl" not in out.written and "config_cache.json" in out.written


def test_verify_finds_a_gap_a_change_and_a_missing_file(data):
    a = seed(data, 3, 4, 5)
    assert a.verify()["problems"] == []
    files = version_files(a, LESSONS)
    os.chmod(files[0], 0o644)
    files[0].write_bytes(lessons_bytes(99))
    files[1].unlink()
    problems = a.verify()["problems"]
    assert len(problems) == 2 and any("checksum" in p for p in problems)


def test_status_says_what_the_page_and_the_boot_line_read(data):
    a = seed(data, 3, 4)
    (data / LESSONS).write_bytes(lessons_bytes(4))
    s = a.status(at(5))
    assert s["enabled"] and s["names"] == 1 and s["versions"] == 2 and s["bytes"] > 0
    assert s["newest_lessons_reason"] == "save" and s["off_machine"] is None
    assert s["locked"].startswith("mode 0444 only")
    assert s["newest_lessons_age_s"] == 4 * 60
    written = at(1).timestamp()
    os.utime(data / LESSONS, (written, written))                    # the working file was written when its newest version was
    assert a.status(at(5))["stale"] is False
    os.utime(data / LESSONS, (written + 7200, written + 7200))
    assert a.status(at(5))["stale"] is True, "a working file newer than its newest version is stale"
    assert a.status(at(-30))["newest_lessons_age_s"] is None, "a negative age (the clock moved) must read unknown, not zero"
