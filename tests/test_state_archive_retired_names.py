"""LEARNING-ARCHIVE after D12 (fix round, 25 Nov 2026): the twelve names of the removed model sidecar are RETIRED, not unknown.

D12 took the sidecar's twelve boards and spend ledgers out of the archive's allow-list. The versions the archive already holds
are locked and stay as history. The first build said that `verify` "reports them as unlisted names and does not fail". It did
fail: `verify` put every name that is not on the allow-list into `problems`, so `python -m tbot.ops.state_archive verify` exited 1
for ever on the live archive. And `forget` refused them ("is not on the archive's allow-list"), so the one command the old text
named as the operator's way to set one aside could not run. `RETIRED_NAMES` is the frozen list of exactly those twelve names.

Each test runs on a scratch data folder, through the real archive code. A retired name's versions are made the way the old
build made them: by an archive whose allow-list still held the name (the allow-list is patched for that one object), then read
back by an archive with the real allow-list.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pytest

from tbot.ops import state_archive as sa
from tbot.ops.state_archive import LESSONS, RETIRED_NAMES, StateArchive, Tracked, main, tracked_for

NOW = dt.datetime(2026, 11, 22, 18, 0, 0, tzinfo=dt.UTC)

# The twelve names D12 removed from `_SIDECAR_DAILY` (read from `af6915bf:src/tbot/ops/state_archive.py`).
THE_TWELVE = frozenset({
    "council_nightly.json",
    "daily_review_nightly.json",
    "llm_board.json",
    "llm_trade_board.json",
    "llm_daily_review_board.json",
    "llm_daily_discussion_board.json",
    "llm_console_history.json",
    "llm.sqlite3",
    "llm_daily_review_paid.sqlite3",
    "llm_council_paid.sqlite3",
    "llm_quota.sqlite3",
    "llm_council_quota.sqlite3",
})


def make(data: Path, **kw) -> StateArchive:
    kw.setdefault("flags_enabled", lambda: False)
    return StateArchive(data, **kw)


def lessons_bytes(n: int) -> bytes:
    return json.dumps({"resolved": [{"decision_id": f"d{i}"} for i in range(n)], "pending": []}).encode()


def seed_old_build(data: Path, *, names=("llm_board.json", "council_nightly.json"), versions: int = 2) -> None:
    """Version files and manifest lines for retired names, written by the archive code with the old allow-list."""
    old = make(data)
    old._by_name = {**old._by_name, **{n: Tracked(n, "json", "daily", "command", group="sidecar") for n in names}}
    for name in names:
        for i in range(versions):
            old.on_save(name, json.dumps({"entries": list(range(i + 1))}).encode(), now=NOW + dt.timedelta(minutes=i))
    old.on_save(LESSONS, lessons_bytes(3), now=NOW)
    (data / LESSONS).write_bytes(lessons_bytes(3))


@pytest.fixture
def data(tmp_path):
    d = tmp_path / "data"
    d.mkdir()
    return d


def test_the_retired_list_was_not_the_twelve_names_d12_removed():
    assert RETIRED_NAMES == THE_TWELVE and isinstance(RETIRED_NAMES, frozenset)
    allowed = {t.name for t in tracked_for()}
    assert not (RETIRED_NAMES & allowed), "a retired name came back on the allow-list"
    assert not any(n.startswith("llm") and n in allowed for n in allowed)


def test_verify_failed_for_ever_on_the_versions_of_a_retired_sidecar_name(data, capsys):
    """The mistake: a name off the allow-list was a PROBLEM, so `verify` exited 1 on the live archive until someone deleted locked files."""
    seed_old_build(data)
    a = make(data)
    out = a.verify()
    assert out["problems"] == [], out
    assert out["retired"] == {"council_nightly.json": 2, "llm_board.json": 2}, out
    assert out["versions"] == 1, "the retired versions are reported apart, not counted as checked"
    assert main(["--data-dir", str(data), "verify"]) == 0
    printed = capsys.readouterr().out
    assert "0 problem(s)" in printed and "4 retired version(s)" in printed and "2 retired name(s)" in printed, printed


def test_verify_still_fails_for_a_name_that_is_neither_tracked_nor_retired(data, capsys):
    """The allow-list check is kept: only the twelve names are excused."""
    seed_old_build(data, names=("llm_board.json", "stray_file.json"))
    out = make(data).verify()
    assert out["problems"] == ["stray_file.json: not on the allow-list"], out
    assert "llm_board.json" in out["retired"] and "stray_file.json" not in out["retired"]
    assert main(["--data-dir", str(data), "verify"]) == 1
    assert "stray_file.json" in capsys.readouterr().out


def test_verify_still_fails_for_a_damaged_tracked_version_beside_retired_ones(data):
    seed_old_build(data)
    victim = next((data / "learning-archive" / "versions" / LESSONS).iterdir())
    victim.chmod(0o644)
    victim.write_bytes(b"{")
    out = make(data).verify()
    assert any(LESSONS in p for p in out["problems"]), out
    assert "llm_board.json" in out["retired"]


def test_forget_refused_a_retired_sidecar_name(data, capsys):
    """The mistake: the one command the old text named for setting a retired name aside said "not on the archive's allow-list"."""
    seed_old_build(data)
    a = make(data)
    dry = a.forget("llm_board.json")
    assert dry["ok"] is True and dry["applied"] is False and "retired" in dry["message"], dry
    done = a.forget("llm_board.json", apply=True)
    assert done["ok"] is True and done["applied"] is True and "retired" in done["message"], done
    last = [json.loads(x) for x in a.manifest_path.read_text().splitlines() if x.strip()][-1]
    assert last["kind"] == "forget" and last["name"] == "llm_board.json", last
    assert make(data).verify()["problems"] == [], "the forget line broke the manifest's seq run"
    # a name that is neither tracked nor retired is still refused
    assert a.forget("stray_file.json", apply=True)["ok"] is False
    # and through the command
    assert main(["--data-dir", str(data), "forget", "council_nightly.json"]) == 0
    assert "retired" in capsys.readouterr().out
    assert main(["--data-dir", str(data), "forget", "council_nightly.json", "--apply"]) == 0


def test_a_retired_name_was_swept_restored_or_pruned_by_the_new_code(data):
    """The other half of the contract: the new code ignores a retired name everywhere and still keeps its locked versions."""
    seed_old_build(data, names=("llm_board.json",), versions=40)
    before = sorted(p.name for p in (data / "learning-archive" / "versions" / "llm_board.json").iterdir())
    assert len(before) == 40
    a = make(data)
    (data / "llm_board.json").write_text("{}")                      # a working file the new code must not capture
    result = a.sweep(NOW + dt.timedelta(hours=1))
    daily = a.daily_set(dt.datetime(2026, 12, 30, 22, 0, tzinfo=dt.UTC))
    assert "llm_board.json" not in result.written and "llm_board.json" not in daily.written
    (data / "llm_board.json").unlink()                              # a missing one is not put back at boot either
    report = a.restore_missing()
    assert not (data / "llm_board.json").exists(), report
    removed = a.prune(dt.datetime(2027, 6, 1, 22, 0, tzinfo=dt.UTC), apply=True)
    assert "llm_board.json" not in removed, removed
    after = sorted(p.name for p in (data / "learning-archive" / "versions" / "llm_board.json").iterdir())
    assert after == before, "a retired name's versions were removed or added"
    assert make(data).archived_names().count("llm_board.json") == 1


def test_the_restore_command_said_a_retired_name_was_off_the_allow_list(data):
    """A retired name is still not written back by the command (nothing reads it); the reason now says what it is."""
    seed_old_build(data)
    out = make(data).restore_version("llm_board.json", apply=True)
    assert out["ok"] is False and "retired" in out["message"], out
    assert not (data / "llm_board.json").exists()
    assert make(data).restore_version("stray_file.json")["message"].endswith("is not on the archive's allow-list")


def test_the_retired_names_module_constant_is_exported():
    assert "RETIRED_NAMES" in sa.__all__
