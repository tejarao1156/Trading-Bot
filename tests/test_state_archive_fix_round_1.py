"""LEARNING-ARCHIVE, fix round 1 (22 Nov 2026): the findings of the adversarial review (``REVIEW-1.md``), each as a test that fails before its fix.

S1 a restore gave a file the wrong mode. S2 the page said STALE after a save that changed nothing. S3 R4 opened the drive when the ledger could
not be asked. N1 one stuck version stopped the whole retention. N2 the restore ran before orphan adoption. N3 a bad archive beside a good
``.bak`` was silent. N4 the count floor did not restart after a boot restore. N5 sweep versions carried the cycle's start time. N6 the drive-lock boot
line came before the archive's say. N7 the daily set re-read the journal every cycle after a failure. N9 the blue-green test never read the script.
N10 the 120-day rule was not pinned. N14 a short write tore the manifest."""
from __future__ import annotations

import datetime as dt
import json
import logging
import os
import pwd
from pathlib import Path

import pytest

from tbot.ops import state_archive as sa
from tbot.ops.state_archive import LESSONS, ArchivePolicy
from tests.test_state_archive_core import (
    NOW,
    at,
    lessons_bytes,
    make,
    manifest,
    seed,
    version_files,
)

ET = sa.ET


@pytest.fixture
def data(tmp_path):
    d = tmp_path / "data"
    d.mkdir()
    return d


# ------------------------------------------------------------------ S1: the original mode
def test_a_restored_registry_log_came_back_read_only_and_the_nightly_loop_could_not_append(data):
    """The nightly loop (`rules.store._append_event`) opens the log with O_APPEND, which a 0444 file refuses. The restore gives the file its
    original mode; only the write-once `rules/registered/*` files are 0444."""
    from tbot.shadow_learning.rules import store

    root = data / "rules"
    store.log_refusal(root, source="test", rule_id=None, reason="first", now=NOW)
    log = root / "registry_log.jsonl"
    original = log.stat().st_mode & 0o777
    assert original & 0o200, "the premise: the registry log is writable"
    make(data).sweep(now=at(0))
    log.unlink()
    make(data).restore_missing(now=at(5))
    assert log.stat().st_mode & 0o777 == original, "the restored registry log has another mode than the original"
    store.log_refusal(root, source="test", rule_id=None, reason="second", now=at(10))       # the real append
    assert [e["reason"] for e in store.read_log(root)] == ["first", "second"]


def test_a_restored_file_came_back_with_the_wrong_mode(data):
    modes = {"trials.json": 0o600, "calibration.json": 0o644, "rules/trial_count.json": 0o644,
             "rules/registered/long_term@x.v1." + "a" * 64 + ".json": 0o444}
    for name, mode in modes.items():
        path = data / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{}")
        os.chmod(path, mode)
    a = make(data)
    a.sweep(now=at(0))
    for name in modes:
        (data / name).unlink()
    make(data).restore_missing(now=at(5))
    make(data).restore_version("calibration.json", None, apply=True, now=at(6))      # command-only name
    for name, mode in modes.items():
        assert (data / name).stat().st_mode & 0o777 == mode, f"{name} did not come back with mode {oct(mode)}"
    assert a.versions("trials.json")[0]["mode"] == "0600"


def test_an_old_manifest_line_with_no_mode_restored_a_writable_file_read_only(data):
    """A version captured before the mode was recorded: the default is 0600, and 0444 only for the registered rules."""
    a = make(data)
    (data / "opening_drive.json").write_text("{}")
    a.sweep(now=at(0))
    text = a.manifest_path.read_text()
    a.manifest_path.write_text("".join(json.dumps({k: v for k, v in json.loads(line).items() if k != "mode"}) + "\n"
                                       for line in text.splitlines()))
    (data / "opening_drive.json").unlink()
    make(data).restore_missing(now=at(5))
    assert (data / "opening_drive.json").stat().st_mode & 0o777 == 0o600


# ------------------------------------------------------------------ S2: stale
def _set_mtime(path: Path, when: dt.datetime) -> None:
    os.utime(path, (when.timestamp(), when.timestamp()))


def test_a_save_that_changed_nothing_turned_the_page_amber(data):
    a = make(data)
    body = lessons_bytes(3)
    a.on_save(LESSONS, body, now=NOW)
    working = data / LESSONS
    working.write_bytes(body)
    _set_mtime(working, NOW)
    later = NOW + dt.timedelta(hours=44)                            # a weekend, then a save with the same bytes
    working.write_bytes(body)
    _set_mtime(working, later)
    assert a.on_save(LESSONS, body, now=later).status == "unchanged"
    status = a.status(later + dt.timedelta(minutes=1))
    assert status["stale"] is False, "an identical-bytes save was called a save the archive did not take"


def test_a_quiet_restart_turned_the_page_amber(data):
    first = make(data)
    body = lessons_bytes(3)
    first.on_save(LESSONS, body, now=NOW)
    (data / LESSONS).write_bytes(body)
    restart = NOW + dt.timedelta(days=2)
    _set_mtime(data / LESSONS, restart)                             # the shutdown save rewrote the same bytes
    second = make(data)                                             # a new process: the boot sweep confirms the file
    second.sweep(now=restart, reason="boot")
    assert second.status(restart + dt.timedelta(seconds=30))["stale"] is False


def test_a_save_the_archive_never_took_was_not_stale(data):
    """The other direction still holds: a working file written with new bytes that nothing captured is stale."""
    a = make(data)
    a.on_save(LESSONS, lessons_bytes(3), now=NOW)
    (data / LESSONS).write_bytes(lessons_bytes(4))
    _set_mtime(data / LESSONS, NOW + dt.timedelta(hours=2))
    assert a.status(NOW + dt.timedelta(hours=2, minutes=1))["stale"] is True
    a.on_save(LESSONS, lessons_bytes(4), now=NOW + dt.timedelta(hours=2, minutes=2))
    assert a.status(NOW + dt.timedelta(hours=2, minutes=3))["stale"] is False


# ------------------------------------------------------------------ S3: R4 fails closed
def test_a_ledger_that_could_not_be_asked_was_called_a_first_start(data, caplog):
    def broken():
        raise RuntimeError("no such table: fill")

    with caplog.at_level(logging.ERROR, logger="tbot.ops.state_archive"):
        report = make(data).restore_missing(broken, now=at(0))
    assert report.lock_cause and "could not be asked" in report.lock_cause, "the lock stayed open"
    assert not report.first_start
    assert [i.action for i in report.items] == ["ledger_unreadable"]
    assert any(r.levelno == logging.ERROR and "ledger could not be asked" in r.getMessage() for r in caplog.records)
    # no witness given at all (a test-only call: `app._restore_state_archive` always passes one) is still a first start
    assert make(data).restore_missing(now=at(1)).first_start
    # the named constant: with the answer False the old, open reading stays available
    off = make(data, policy=ArchivePolicy(ledger_witness_fails_closed=False)).restore_missing(broken, now=at(2))
    assert off.lock_cause is None and off.first_start


# ------------------------------------------------------------------ N10: the 120-day rule
def test_the_last_version_of_each_day_rule_was_not_pinned(data):
    """Three versions a day for 150 days; only the 120-day rule (and the newest 3) may keep an older version. Remove the rule and only 3 stay."""
    a = make(data, policy=ArchivePolicy(retain_newest=3, retain_recent_days=0, retain_daily_keep_days=120))
    tr = a.tracked("trials.json")
    start = dt.datetime(2026, 1, 1, 15, 0, tzinfo=dt.UTC)
    days = 150
    for d in range(days):
        for k in range(3):
            a.capture(tr, json.dumps({"d": d, "k": k}).encode(), reason="sweep", now=start + dt.timedelta(days=d, minutes=10 * k))
    today = start + dt.timedelta(days=days - 1, hours=8)
    a.prune(today, apply=True)
    left = a.versions("trials.json")
    today_et = today.astimezone(ET).date()
    cut = (today_et - dt.timedelta(days=120)).isoformat()
    by_day: dict[str, list[dict]] = {}
    for v in left:
        by_day.setdefault(v["market_date"], []).append(v)
    expected_days = {(today_et - dt.timedelta(days=n)).isoformat() for n in range(0, 121)}
    assert expected_days <= set(by_day), "a day inside the 120-day window kept no version"
    assert all(day >= cut for day in by_day), "a version older than 120 days was kept"
    for day, versions in by_day.items():
        if day != today_et.isoformat():
            assert len(versions) == 1 and json.loads((a.root / "versions" / "trials.json" / versions[0]["file"]).read_text())["k"] == 2, (
                f"{day}: an older day keeps its LAST version and only that one")
    assert len(left) == 121 + 2, f"{len(left)} versions kept: one for each older day, and the newest 3 of today"


# ------------------------------------------------------------------ N1: prune goes on
def test_one_stuck_version_stopped_the_retention_of_every_name(data, monkeypatch):
    a = make(data, policy=ArchivePolicy(retain_newest=2, retain_recent_days=0, retain_daily_keep_days=0))
    for name in ("trials.json", "macd_rsi.json"):
        tr = a.tracked(name)
        for i in range(6):
            a.capture(tr, json.dumps({"i": i, "name": name}).encode(), reason="sweep", now=dt.datetime(2026, 1, 1 + i, 15, tzinfo=dt.UTC))
    stuck = a.versions("macd_rsi.json")[0]["file"]
    real = sa._clear_user_flags

    def cannot_clear(path):
        return False if Path(path).name == stuck else real(path)

    monkeypatch.setattr(sa, "_clear_user_flags", cannot_clear)
    removed = a.prune(dt.datetime(2026, 6, 1, tzinfo=dt.UTC), apply=True)
    assert len(a.versions("trials.json")) == 2, "a stuck file of another name stopped this name's retention"
    assert stuck not in removed.get("macd_rsi.json", []), "the result says a file was removed that was not"
    assert stuck in {v["file"] for v in a.versions("macd_rsi.json")}
    assert len(a.versions("macd_rsi.json")) == 2 + 1, "the other old versions of the same name were not removed"
    assert (a.root / "versions" / "macd_rsi.json" / stuck).exists()
    assert sum(1 for m in manifest(a) if m["kind"] == "prune") == 4 + 3, "a prune line was written for a file that stayed"


# ------------------------------------------------------------------ N2: adoption before restore
def test_the_restore_ran_before_orphan_adoption_and_a_lost_manifest_hid_the_archive(data):
    a = seed(data, 3, 4, 5)
    a.manifest_path.unlink()                                          # the manifest is lost; the version files are on disk
    report = make(data).restore_missing(lambda: (9, ["opening_drive"]), now=at(30))
    assert (data / LESSONS).read_bytes() == lessons_bytes(5), "a lost manifest hid the newest version from the restore"
    assert report.lessons_restored and report.lock_cause is None, "the ledger witness decided although the archive was there"
    assert any(m["kind"] == "adopted" for m in manifest(make(data)))


def test_a_version_the_crash_left_without_its_manifest_line_was_skipped_by_the_restore(data):
    a = seed(data, 3, 4)
    body = lessons_bytes(5)
    sha = sa.hashlib.sha256(body).hexdigest()
    (a.root / "versions" / LESSONS / f"{at(2).strftime(sa._STAMP)}-{sha[:20]}.json").write_bytes(body)   # the newest, with no line
    report = make(data).restore_missing(now=at(30))
    assert (data / LESSONS).read_bytes() == body, "an older version was put back beside a newer orphan"
    assert report.lock_cause is None, "no R5 flag is due: the newest version was restored"


def test_a_restore_on_a_data_folder_with_no_archive_made_the_folder(data):
    report = make(data).restore_missing(lambda: (0, []), now=at(0))
    assert report.first_start and not (data / sa.ARCHIVE_DIRNAME).exists(), "a boot with no archive created the folder at restore time"


# ------------------------------------------------------------------ N3: a bad archive beside a good .bak
def test_every_archived_version_failed_and_the_boot_said_nothing_because_the_bak_parsed(data):
    a = seed(data, 3, 4)
    for f in version_files(a, LESSONS):
        os.chmod(f, 0o644)
        f.write_bytes(b"{")
    (data / "lessons.json.bak").write_bytes(lessons_bytes(4))
    report = make(data).restore_missing(now=at(30))
    assert [i.action for i in report.items] == ["archive_unusable"], "an archive that went bad was not reported"
    assert report.lock_cause is None, "the loader reads the good backup: no lock flag"
    assert not (data / LESSONS).exists()


# ------------------------------------------------------------------ N4: the count floor after a boot restore
def test_a_boot_restore_from_an_older_version_quarantined_every_later_save(data):
    a = seed(data, 3, 4, 5)
    newest = version_files(a, LESSONS)[-1]
    os.chmod(newest, 0o644)
    newest.write_bytes(b"{")
    report = make(data).restore_missing(now=at(30))
    assert report.lock_cause and (data / LESSONS).read_bytes() == lessons_bytes(4)
    after = make(data)
    assert after.on_save(LESSONS, lessons_bytes(4, extra={"x": 1}), now=at(31)).status == "written", (
        "a save at the restored count was quarantined: the floor is still the count of the damaged version")
    assert after.on_save(LESSONS, lessons_bytes(2, extra={"y": 1}), now=at(32)).status == "quarantined", "the floor must still catch a real drop"
    again = make(data).restore_missing(now=at(40))
    assert [i.action for i in again.items if i.action == "behind_archive"] == [], "R7 fired at the next boot for the restored count"


def test_forget_could_not_move_the_floor_for_a_deliberate_shorter_file(data):
    a = seed(data, 3, 4, 5)
    assert a.on_save(LESSONS, lessons_bytes(2), now=at(10)).status == "quarantined"
    assert a.forget(LESSONS, apply=True)["applied"]
    assert make(data).on_save(LESSONS, lessons_bytes(2, extra={"z": 1}), now=at(11)).status == "written", "forget left the old floor in place"


# ------------------------------------------------------------------ N7: the daily set after a failure
def test_the_daily_set_reread_the_journal_every_cycle_after_a_failure(data, monkeypatch):
    (data / "lab_events.jsonl").write_text('{"e": 1}\n')
    a = make(data, policy=ArchivePolicy(free_disk_floor_bytes=1 << 60))
    reads: list[str] = []
    real = a._read_source
    monkeypatch.setattr(a, "_read_source", lambda t: (reads.append(t.name), real(t))[1])
    first = dt.datetime(2026, 11, 22, 22, 0, tzinfo=dt.UTC)
    for minutes in range(5):
        a.daily_set(first + dt.timedelta(minutes=minutes))
    assert "lab_events.jsonl" not in reads, "the journal was read and compressed before the disk floor was looked at"
    b = make(data)
    calls = []
    monkeypatch.setattr(b, "capture_file", lambda t, **kw: (calls.append(t.name), sa.CaptureResult(t.name, "error", detail="x"))[1])
    for minutes in range(5):
        b.daily_set(first + dt.timedelta(minutes=minutes))
    assert calls.count("lab_events.jsonl") == 1, "a failed name was retried at every cycle instead of once an hour"


# ------------------------------------------------------------------ N14: a short write
def test_a_short_write_tore_the_manifest(data, monkeypatch):
    a = make(data)
    a.on_save(LESSONS, lessons_bytes(2), now=at(0))
    real = os.write

    def short(fd, data_):
        return real(fd, data_[:7]) if len(data_) > 7 else real(fd, data_)

    monkeypatch.setattr(sa.os, "write", short)
    a.on_save(LESSONS, lessons_bytes(3), now=at(1))
    monkeypatch.setattr(sa.os, "write", real)
    assert [m["seq"] for m in manifest(a)] == [1, 2], "a short write left a torn line"


def test_a_torn_manifest_line_swallowed_the_next_record(data):
    a = make(data)
    a.on_save(LESSONS, lessons_bytes(2), now=at(0))
    with a.manifest_path.open("ab") as fh:
        fh.write(b'{"seq":2,"kind":"vers')                          # a torn tail, no newline
    b = make(data)
    assert b.on_save(LESSONS, lessons_bytes(3), now=at(1)).status == "written"
    kinds = [json.loads(line).get("kind") for line in a.manifest_path.read_text().splitlines() if line.strip().endswith("}")]
    assert kinds.count("version") == 2, "the new record was glued to the torn fragment and lost at the next replay"
    assert len(make(data).versions(LESSONS)) == 2


# ------------------------------------------------------------------ N9: the real blue-green script
def test_the_blue_green_test_never_read_the_script():
    home = Path(pwd.getpwuid(os.getuid()).pw_dir)
    script = home / "tbot-wt" / "bluegreen_check_keep_log.py"
    if not script.exists():
        pytest.skip("the blue-green script is not on this machine")
    text = script.read_text()
    assert 'TBOT_DRY_RUN=true' in text and 'TBOT_DATA_DIR="{bg}"' in text, "the candidate must run dry on its own data folder"
    assert 'glob.glob(f"{DATA}/*.json")' in text and "shutil.copy(f, bg)" in text, "only top-level *.json files are copied"
    for bad in ("copytree", "copy2", "cp -a", "cp -R", "rsync", "copystat"):
        assert bad not in text, f"the script copies with {bad}: an immutable flag would be carried into the candidate's folder"
    assert "learning-archive" not in text


# ------------------------------------------------------------------ build level (N5, N6)
def _env(tmp_path, **extra):
    return {"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true", **extra}


def test_sweep_versions_carried_the_cycle_start_time(tmp_path):
    from tbot.app import build

    app = build(_env(tmp_path))
    try:
        (tmp_path / "macd_rsi.json").write_text('{"fires": {}}')
        app._run_state_archive(dt.datetime(2020, 1, 1, 12, 0, tzinfo=dt.UTC))     # a cycle clock far behind the wall clock
        stamp = dt.datetime.fromisoformat(app.state_archive.versions("macd_rsi.json")[-1]["captured_at"])
        assert stamp.year >= 2026, "the version was stamped with the cycle's start, not with the time it was captured"
    finally:
        app.close()


def test_the_drive_lock_boot_line_came_before_the_archive_could_flag_it():
    text = (Path(__file__).resolve().parents[1] / "src/tbot/app.py").read_text()
    body = text[text.index("def build("):]
    assert body.index("learning.note_state_restore(archive_restore)") < body.index("report_drive_lock(config, learning.calibration"), (
        "the drive-lock line says the lock is fine and the archive then says the drive is HELD")


def test_the_drive_lock_line_said_fine_when_the_archive_held_the_drive(tmp_path):
    """R4 end to end: nothing but the ledger shows fills. The ONE `drive lock:` line of this boot must already say the lock fails closed."""
    import sqlite3

    from tbot.app import build

    build(_env(tmp_path)).close()
    con = sqlite3.connect(tmp_path / "tbot.sqlite3")
    con.execute("PRAGMA foreign_keys=OFF")
    con.execute("INSERT INTO order_events (order_id, seq, event_type, payload_json, occurred_at, recorded_at, idempotency_key)"
                " VALUES ('o1', 1, 'filled', '{\"meta\": {\"strategy\": \"opening_drive\"}}', '2026-11-20T15:00:00+00:00',"
                " '2026-11-20T15:00:00+00:00', 'oe-1')")
    con.execute("INSERT INTO fill (order_id, contract_id, qty, price, fees, filled_at, idempotency_key)"
                " VALUES ('o1', 1, 1, 1.0, 0.0, '2026-11-20T15:00:00+00:00', 'f-1')")
    con.commit()
    con.close()
    import shutil

    for name in ("lessons.json", "lessons.json.bak"):
        (tmp_path / name).unlink(missing_ok=True)
    shutil.rmtree(tmp_path / "learning-archive")

    class Grab(logging.Handler):
        def __init__(self):
            super().__init__(logging.DEBUG)
            self.lines: list[str] = []

        def emit(self, record):
            self.lines.append(record.getMessage())

    grab = Grab()
    lg = logging.getLogger("tbot.learning.drive_lock_boot")
    lg.addHandler(grab)
    level = lg.level
    lg.setLevel(logging.DEBUG)
    try:
        app = build(_env(tmp_path))
        app.close()
    finally:
        lg.removeHandler(grab)
        lg.setLevel(level)
    assert len(grab.lines) == 1 and "fails closed" in grab.lines[0], grab.lines
