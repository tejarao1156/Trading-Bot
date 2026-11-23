"""LEARNING-ARCHIVE (22 Nov 2026), the boot path: ``build()`` restores before any loader reads a file, the loop hands every
save to the archive, a reporting process writes nothing, and the boot never fails because of the archive.

The research brief (``docs/audit/research/learning-state-versioned-archive-2026-11-22.md``, local only) and the CLAUDE.md entry
"Learning archive" say what each rule is for. These tests run the real ``build()`` on a temporary data folder.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import shutil
import sqlite3
import stat
import time
from pathlib import Path

import pytest

from tbot.app import build, main
from tbot.learning.earned import earned_confidence
from tbot.learning.loop import LearningLoop
from tbot.ops.state_archive import StateArchive
from tbot.shadow_learning.compute.opening_drive import OPENING_DRIVE_CONFIDENCE
from tests.test_drive_lock_loop import _loop, _recalibrate

PATH = "opening_drive"


def env(tmp_path: Path, **extra: str) -> dict[str, str]:
    return {"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true", **extra}


def seed_lessons(tmp_path: Path, n: int = 31, wins: int = 10) -> bytes:
    """A lessons file as the bot writes it: 31 graded windows, 10 right, and the judged mark."""
    lp = _loop(tmp_path, n, wins)
    _recalibrate(lp)
    assert lp.save()
    return (tmp_path / "lessons.json").read_bytes()


def gate(app) -> float:
    cal = app.learning.calibration
    row = ((cal.path_performance if cal is not None else None) or {}).get(PATH)
    mark = ((cal.judged_at_floor if cal is not None else None) or {}).get(PATH)
    cause = getattr(app.learning, "lock_unreadable", None)
    return earned_confidence(PATH, OPENING_DRIVE_CONFIDENCE, row, break_even=0.70, judged=mark,
                             judged_unreadable=cause).confidence


class _Logs(logging.Handler):
    """Records of the archive's two loggers. `build()` re-configures the root logger, which drops pytest's own capture handler, so
    the handler sits on the loggers themselves."""

    NAMES = ("tbot.ops.state_archive", "tbot.learning.state_archive_boot")

    def __init__(self) -> None:
        super().__init__(logging.DEBUG)
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)

    def text(self, level: int = logging.WARNING) -> str:
        return " | ".join(r.getMessage() for r in self.records if r.levelno >= level)


@pytest.fixture
def logs():
    handler = _Logs()
    loggers = [logging.getLogger(n) for n in _Logs.NAMES]
    before = [(lg, lg.level) for lg in loggers]
    for lg in loggers:
        lg.addHandler(handler)
        lg.setLevel(logging.DEBUG)
    yield handler
    for lg, level in before:
        lg.removeHandler(handler)
        lg.setLevel(level)


def archive_root(tmp_path: Path) -> Path:
    return tmp_path / "learning-archive"


def versions_of(tmp_path: Path, name: str) -> list[Path]:
    folder = archive_root(tmp_path) / "versions" / name.replace("/", "__")
    return sorted(folder.iterdir()) if folder.exists() else []


def insert_fill(db: Path, *, strategy: str | None, qty: int = 1, order_id: str = "o1") -> None:
    con = sqlite3.connect(db)
    con.execute("PRAGMA foreign_keys=OFF")
    payload = json.dumps({"meta": {"strategy": strategy}} if strategy else {"meta": {}})
    con.execute("INSERT INTO order_events (order_id, seq, event_type, payload_json, occurred_at, recorded_at, idempotency_key)"
                " VALUES (?, 1, 'filled', ?, '2026-11-20T15:00:00+00:00', '2026-11-20T15:00:00+00:00', ?)",
                (order_id, payload, f"oe-{order_id}"))
    con.execute("INSERT INTO fill (order_id, contract_id, qty, price, fees, filled_at, idempotency_key)"
                " VALUES (?, 1, ?, 1.0, 0.0, '2026-11-20T15:00:00+00:00', ?)", (order_id, qty, f"f-{order_id}"))
    con.commit()
    con.close()


# ------------------------------------------------------------------ the mistake itself
def test_both_lessons_files_deleted_restarted_the_bot_from_zero(tmp_path):
    seed_lessons(tmp_path)
    boot_one = build(env(tmp_path))
    assert gate(boot_one) < 0.33, "the premise: 31 windows, 10 right, the drive is refused"
    boot_one.close()
    assert versions_of(tmp_path, "lessons.json"), "the first boot archived nothing"
    (tmp_path / "lessons.json").unlink()
    (tmp_path / "lessons.json.bak").unlink()
    boot_two = build(env(tmp_path))
    try:
        assert (tmp_path / "lessons.json").exists(), "the deleted pair was not put back"
        assert boot_two.learning.restored_from
        assert boot_two.learning.calibration.judged_at_floor[PATH]["n"] == 31
        assert gate(boot_two) < 0.33, "the drive got its prior (0.55) back after the pair was deleted"
        assert boot_two.learning.lock_unreadable is None, "a restore of the newest good version holds nothing"
    finally:
        boot_two.close()


def test_the_control_without_the_archive_the_pair_deleted_returns_the_drive_to_its_prior(tmp_path):
    seed_lessons(tmp_path)
    build(env(tmp_path, TBOT_LEARNING_ARCHIVE_ENABLED="false")).close()
    assert not archive_root(tmp_path).exists(), "the switch off still made a folder"
    (tmp_path / "lessons.json").unlink()
    (tmp_path / "lessons.json.bak").unlink()
    app = build(env(tmp_path, TBOT_LEARNING_ARCHIVE_ENABLED="false"))
    try:
        assert app.state_archive is None and app.learning.archive is None
        assert gate(app) == OPENING_DRIVE_CONFIDENCE, "this is the mistake: a first start reads like a lost file"
    finally:
        app.close()


def test_the_drive_got_its_prior_back_when_the_whole_data_folder_was_empty_but_the_ledger_held_fills(tmp_path):
    seed_lessons(tmp_path)
    app = build(env(tmp_path))
    app.close()
    insert_fill(tmp_path / "tbot.sqlite3", strategy=PATH)
    insert_fill(tmp_path / "tbot.sqlite3", strategy="long_term", order_id="o2")
    insert_fill(tmp_path / "tbot.sqlite3", strategy=None, order_id="o3")           # an untagged fill is no witness
    insert_fill(tmp_path / "tbot.sqlite3", strategy=PATH, qty=-1, order_id="o4")   # a sale is no entry
    for name in ("lessons.json", "lessons.json.bak"):
        (tmp_path / name).unlink(missing_ok=True)
    shutil.rmtree(archive_root(tmp_path))
    lost = build(env(tmp_path))
    try:
        cause = lost.learning.lock_unreadable
        assert cause and "2 real fill(s) of 2 strategies" in cause and "not a first start" in cause, cause
        assert gate(lost) == 0.0, "the drive kept its prior although the ledger shows it traded"
    finally:
        lost.close()
    assert json.loads((tmp_path / "lessons.json").read_text()).get("lock_unreadable"), (
        "the flag was not saved with the lessons: a restart would open the lock")
    again = build(env(tmp_path))
    try:
        assert again.learning.lock_unreadable, "the closed lock opened at the next restart"
    finally:
        again.close()


def test_the_drive_lock_opened_after_a_restore_from_an_older_version(tmp_path):
    """The newest archived version is damaged, so an older one is put back. That one has no drive mark (10 windows, under the floor),
    so without the flag the drive would get its prior 0.55 back. The lock fails closed instead."""
    seed_lessons(tmp_path, 10, 3)
    build(env(tmp_path)).close()                                   # the archive holds the 10-lesson versions
    lp = _loop(tmp_path, 31, 10)
    _recalibrate(lp)
    assert lp.save()                                               # a later, longer file with the mark ...
    StateArchive(tmp_path, flags_enabled=lambda: False, lessons_path=tmp_path / "lessons.json").on_save(
        "lessons.json", (tmp_path / "lessons.json").read_bytes())  # ... captured as the newest version
    newest = versions_of(tmp_path, "lessons.json")[-1]
    newest.chmod(0o644)
    newest.write_bytes(b'{"resolved": [')                          # ... and then damaged
    for name in ("lessons.json", "lessons.json.bak"):
        (tmp_path / name).unlink(missing_ok=True)
    app = build(env(tmp_path))
    try:
        cause = app.learning.lock_unreadable
        assert cause and "older archived version" in cause, cause
        assert len(app.learning.reflections.resolved) == 10, "the older version was not the one restored"
        row = app.learning.calibration.path_performance.get(PATH)
        assert earned_confidence(PATH, OPENING_DRIVE_CONFIDENCE, row, break_even=0.70).confidence == OPENING_DRIVE_CONFIDENCE, (
            "the premise: without the flag the drive reads its prior")
        assert gate(app) == 0.0, "a restore from an older version left the drive lock open"
    finally:
        app.close()


def test_a_first_start_with_an_empty_ledger_stays_a_first_start(tmp_path, logs):
    app = build(env(tmp_path))
    try:
        assert app.learning.lock_unreadable is None
        assert gate(app) == OPENING_DRIVE_CONFIDENCE, "a new strategy must still be able to learn by trading"
        assert "first start" in logs.text()
    finally:
        app.close()


def test_an_emptied_lessons_file_that_still_parsed_was_called_a_first_start(tmp_path):
    seed_lessons(tmp_path)
    build(env(tmp_path)).close()
    (tmp_path / "lessons.json").write_text(json.dumps({"resolved": [], "observations": [], "pending": [], "entry": {},
                                                       "attributed": {}, "calibration": None}))
    app = build(env(tmp_path))
    try:
        cause = app.learning.lock_unreadable
        assert cause and "shorter than the archive" in cause, cause
        assert gate(app) == 0.0
        assert not app.learning.reflections.resolved, "Q6: an emptied file is not restored by itself"
    finally:
        app.close()
    assert versions_of(tmp_path, "lessons.json"), "the good versions are still there for the restore command"


def test_the_restore_ran_after_a_loader_had_read_the_file():
    """The restore sits right after the ledger opens, before every loader; a source scan so a move cannot reorder it."""
    text = Path(__file__).resolve().parents[1].joinpath("src/tbot/app.py").read_text()
    start = text.index("def build(")
    body = text[start:]
    restore = body.index("archive_restore = _restore_state_archive(")
    loaders = {name: body.index(name) for name in (
        "drive_log = OpeningDriveLog(", "trials = TrialRegistry(", "lab = StrategyLab.build(", "drawdown = DrawdownHalt(",
        "streak_halt = ConsecutiveLossHalt(", "restored = learning.load()", "long_term_log_obj = LongTermLog(",
        "macd_runtime = MacdRsiRuntime(")}
    late = {n: i for n, i in loaders.items() if i < restore}
    assert not late, f"a loader reads its file before the archive restore: {sorted(late)}"
    assert body.index("config = apply_overlay(") < restore, (
        "the archive is made before the settings overlay: its switch and dry_run would be read from the wrong configuration")
    assert body.index("learning.archive = state_archive") < body.index("restored = learning.load()"), (
        "the archive must be attached before load: a restatement saved there would not be captured")
    assert body.index("restored = learning.load()") < body.index("learning.note_state_restore(archive_restore)")
    assert body.index("learning.note_state_restore(archive_restore)") < body.index("state_archive.sweep(reason=\"boot\"")


def test_a_restore_flagged_the_lock_but_the_flag_never_reached_the_lessons_file(tmp_path):
    """After a restore the first cycle saves once, so a flag and a restored file reach disk (floor_marks_unsaved)."""
    lp = LearningLoop(path=tmp_path / "lessons.json")
    lp.note_state_restore(type("R", (), {"lock_cause": "a cause", "lessons_restored": False, "lessons_source": None})())
    assert lp.lock_unreadable == "a cause" and lp.floor_marks_unsaved is True
    lp2 = LearningLoop(path=tmp_path / "x.json")
    lp2.note_state_restore(type("R", (), {"lock_cause": None, "lessons_restored": True, "lessons_source": "v1.json"})())
    assert lp2.lock_unreadable is None and lp2.floor_marks_unsaved is True and lp2.restored_from == "v1.json"
    lp3 = LearningLoop(path=tmp_path / "y.json")
    lp3.note_state_restore(None)
    lp3.note_state_restore(type("R", (), {"lock_cause": None, "lessons_restored": False})())
    assert lp3.lock_unreadable is None and lp3.floor_marks_unsaved is False


# ------------------------------------------------------------------ the loop's hook
def test_a_save_handed_the_archive_the_exact_bytes(tmp_path):
    seen: list[tuple[str, bytes]] = []

    class Spy:
        def on_save(self, name, data):
            seen.append((name, data))

    lp = _loop(tmp_path, 3, 1)
    lp.archive = Spy()
    assert lp.save()
    assert seen == [("lessons.json", (tmp_path / "lessons.json").read_bytes())]


def test_a_save_that_failed_to_archive_stopped_the_save(tmp_path):
    class Broken:
        def on_save(self, name, data):
            raise OSError("the archive disk is gone")

    lp = _loop(tmp_path, 3, 1)
    lp.archive = Broken()
    assert lp.save() is True, "the archive failed the save"
    assert json.loads((tmp_path / "lessons.json").read_text())["resolved"]


def test_a_boot_with_an_unwritable_archive_folder_died(tmp_path, logs):
    seed_lessons(tmp_path)
    (tmp_path / "learning-archive").write_text("a regular file where the folder should be")
    app = build(env(tmp_path))
    try:
        assert app.learning.calibration.judged_at_floor[PATH]["n"] == 31, "the bot did not boot as it does today"
        assert app.learning.save() is True
        assert "cannot be used" in logs.text()
        app._run_state_archive(dt.datetime.now(dt.UTC))                       # a cycle step on a broken archive: no raise
    finally:
        app.close()


def test_a_boot_with_a_read_only_archive_folder_died(tmp_path):
    seed_lessons(tmp_path)
    build(env(tmp_path)).close()
    root = archive_root(tmp_path)
    locked = [root, root / "versions", root / "quarantine", *root.glob("versions/*"), *root.glob("quarantine/*")]
    for folder in locked:
        folder.chmod(0o500)                                       # nothing can be added anywhere in the archive
    (root / "MANIFEST.jsonl").chmod(0o400)
    try:
        before = sorted(p.name for p in root.rglob("*") if p.is_file())
        app = build(env(tmp_path))
        try:
            assert app.learning.save() is True
            (tmp_path / "macd_rsi.json").write_text('{"fires": {}}')
            app._run_state_archive(dt.datetime.now(dt.UTC))
            assert app.state_archive.status()["last_error"], "a folder that cannot be written was not reported"
        finally:
            app.close()
    finally:
        for folder in reversed(locked):
            folder.chmod(0o700)
        (root / "MANIFEST.jsonl").chmod(0o600)
    assert sorted(p.name for p in root.rglob("*") if p.is_file()) == before, "something was written into a read-only archive folder"


# ------------------------------------------------------------------ who may write
def test_a_reporting_process_wrote_an_archive_version(tmp_path):
    seed_lessons(tmp_path)
    app = build(env(tmp_path), read_only=True)
    try:
        assert app.state_archive is None and app.learning.archive is None
        assert app.dashboard.learning_archive is None
    finally:
        app.close()
    assert not archive_root(tmp_path).exists(), "a reporting process made the archive folder"
    # and with an archive already there, a reporting process changes no byte of it
    build(env(tmp_path)).close()
    before = {p: (p.stat().st_mtime_ns, p.stat().st_size) for p in archive_root(tmp_path).rglob("*") if p.is_file()}
    (tmp_path / "lessons.json").unlink()
    time.sleep(0.02)
    app = build(env(tmp_path), read_only=True)
    app.close()
    assert not (tmp_path / "lessons.json").exists(), "a reporting process restored a file"
    after = {p: (p.stat().st_mtime_ns, p.stat().st_size) for p in archive_root(tmp_path).rglob("*") if p.is_file()}
    assert after == before


def test_status_beside_the_service_changed_the_archive(tmp_path, monkeypatch):
    seed_lessons(tmp_path)
    build(env(tmp_path)).close()
    before = {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in archive_root(tmp_path).rglob("*") if p.is_file()}
    monkeypatch.setenv("TBOT_DATA_DIR", str(tmp_path))
    assert main(["--status"]) == 0
    after = {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in archive_root(tmp_path).rglob("*") if p.is_file()}
    assert after == before


def test_a_blue_green_candidate_wrote_the_live_archive(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / ".trading-bot").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    seed_lessons(scratch)
    app = build(env(scratch))
    app.close()
    assert archive_root(scratch).is_dir() and versions_of(scratch, "lessons.json")
    assert sorted(p.name for p in (home / ".trading-bot").iterdir()) == [], "the archive reached the home folder"
    assert app.state_archive.root == archive_root(scratch)


def test_a_dry_run_left_immutable_files_in_a_temp_folder(tmp_path, archive_flag_calls):
    seed_lessons(tmp_path)
    app = build(env(tmp_path))                                      # TBOT_DRY_RUN=true: a blue-green candidate, a test
    app.close()
    assert archive_flag_calls == [], "a dry run set an immutable flag"
    app = build(env(tmp_path))
    try:
        app.config["dry_run"] = False                               # the live bot
        (tmp_path / "opening_drive.json").write_text('{"2026-11-20": {"fires": 1}}')
        app._run_state_archive(dt.datetime(2026, 11, 22, 18, 0, tzinfo=dt.UTC))
        assert any(f == stat.UF_IMMUTABLE for _p, f in archive_flag_calls), "the live bot's versions are not locked"
        app.config["dry_run"] = True
    finally:
        app.close()


# ------------------------------------------------------------------ the cycle and the shutdown
def test_the_boot_sweep_and_the_cycle_step_and_the_final_sweep(tmp_path):
    seed_lessons(tmp_path)
    app = build(env(tmp_path))
    try:
        names = {m["name"] for m in map(json.loads, (archive_root(tmp_path) / "MANIFEST.jsonl").read_text().splitlines())
                 if m["kind"] == "version"}
        assert {"lessons.json", "trials.json"} <= names, "the boot sweep did not archive the state this boot started with"
        (tmp_path / "macd_rsi.json").write_text('{"fires": {"2026-11-20": 1}}')
        app._run_state_archive(dt.datetime(2026, 11, 22, 18, 0, tzinfo=dt.UTC))
        assert versions_of(tmp_path, "macd_rsi.json"), "the per-cycle sweep did not take a changed file"
        (tmp_path / "long_term.json").write_text('{"lots": {}}')
    finally:
        app.close()
    assert versions_of(tmp_path, "long_term.json"), "the shutdown sweep did not take a changed file"


def test_the_archive_step_is_a_class_o_step_after_the_tick():
    text = Path(__file__).resolve().parents[1].joinpath("src/tbot/app.py").read_text()
    block = text[text.index('with self._step("state_archive")'):][:600]
    assert '_tail_may_run("state_archive"' in block and "need=TAIL_LOCAL_MIN_ROOM_S" in block and "resumable=True" in block
    assert text.index('with self._step("big_moves_nightly")') < text.index('with self._step("state_archive")')
    assert "ARCHIVE_FINAL_SWEEP_BUDGET_S" in text[text.index("def close(self)"):][:3500]


def test_the_cycle_sweep_cost(tmp_path, capsys):
    seed_lessons(tmp_path)
    app = build(env(tmp_path))
    try:
        archive = app.state_archive
        now = dt.datetime(2026, 11, 22, 18, 0, tzinfo=dt.UTC)
        archive.sweep(now)
        runs = []
        for i in range(200):
            t = time.perf_counter()
            archive.sweep(now + dt.timedelta(seconds=i))
            runs.append(time.perf_counter() - t)
        runs.sort()
        median, worst = runs[len(runs) // 2], runs[-1]
        with capsys.disabled():
            print(f"\nstate archive: sweep with nothing changed, median {median * 1e3:.2f} ms, max {worst * 1e3:.2f} ms "
                  f"({len(archive._swept())} names)")
        assert median < 0.05, f"an unchanged sweep took {median * 1e3:.1f} ms"
        save_runs = []
        for _i in range(30):
            app.learning.save()                                      # identical bytes: the hook hashes and writes nothing
            t = time.perf_counter()
            app.learning.save()
            save_runs.append(time.perf_counter() - t)
        with capsys.disabled():
            print(f"state archive: LearningLoop.save with the hook on identical bytes, median {sorted(save_runs)[15] * 1e3:.2f} ms")
    finally:
        app.close()


def test_the_dashboard_reads_the_archive_the_loop_writes(tmp_path):
    seed_lessons(tmp_path)
    app = build(env(tmp_path))
    try:
        assert app.dashboard.learning_archive is app.state_archive
        status = app.dashboard.learning_archive.status()
        assert status["enabled"] and status["versions"] >= 2 and status["newest_lessons_age_s"] is not None
    finally:
        app.close()


def test_the_candidate_made_its_own_archive_in_its_scratch_folder(tmp_path):
    """The blue-green script copies only top-level *.json files (`tests/test_state_archive_fix_round_1.py` reads the real script). The candidate
    builds in its scratch folder with `dry_run` true: its archive is its own, it sets no flag, and the live archive is not touched."""
    live, scratch = tmp_path / "live", tmp_path / "scratch"
    live.mkdir()
    scratch.mkdir()
    seed_lessons(live)
    build(env(live)).close()
    live_manifest = (archive_root(live) / "MANIFEST.jsonl").read_bytes()
    for p in live.glob("*.json"):
        shutil.copy(p, scratch / p.name)
    assert not (scratch / "learning-archive").exists()
    candidate = build(env(scratch))
    candidate.close()
    assert versions_of(scratch, "lessons.json")
    assert candidate.state_archive.root == archive_root(scratch)
    assert (archive_root(live) / "MANIFEST.jsonl").read_bytes() == live_manifest, "the candidate wrote the live archive"


def test_the_old_hand_copies_are_named_when_the_pair_is_gone(tmp_path, logs):
    seed_lessons(tmp_path)
    build(env(tmp_path)).close()
    (tmp_path / "lessons.json.bak.20260918-112104").write_text(json.dumps({"resolved": [{"decision_id": "old"}]}))
    (tmp_path / "lessons.json").unlink()
    (tmp_path / "lessons.json.bak").unlink()
    app = build(env(tmp_path))
    try:
        msg = logs.text(logging.ERROR)
        assert "RESTORED lessons.json" in msg and "hand copies exist" in msg and "are not used" in msg
        assert len(app.learning.reflections.resolved) == 31, "a stamped hand copy was used"
    finally:
        app.close()
