"""The CLAUDE.md entry "Learning archive" (22 Nov 2026), held to his words and to the code.

These tests read text. They keep an edit from turning a quotation into a paraphrase, and they tie every claim about a file, a test, a
constant, a key, a pin or a rollback to the tree. The operator's two messages are compared with the session transcript (the JSONL of this
session) when it is on this machine; set TBOT_TRANSCRIPT to use another copy. Each test is named after the mistake it prevents."""
from __future__ import annotations

import json
import os
import pathlib
import re
import subprocess

import pytest

from tbot.ops import state_archive as sa
from tests._model_layer_removed import removed_path, removed_test

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLAUDE = (ROOT / "CLAUDE.md").read_text()
LEAD = "- **Learning archive: a locked, versioned copy of every strategy's learning state"
WORDS = (("13:20:06", "can we do it for all? have 2 to 3 copies, one is running copy and locked one which stores the versions of it. what say"),
         ("13:28:01", "cool creating new copy everytime thats great"))


def _flat(text: str) -> str:
    return " ".join(text.split())


def _entry() -> str:
    begin = CLAUDE.index(LEAD)
    after = CLAUDE.find("\n- **", begin + 1)
    end = CLAUDE.index("\n## 7. Interface", begin)
    return _flat(CLAUDE[begin:min(x for x in (after, end) if x != -1)])


def _raw_entry() -> str:
    begin = CLAUDE.index(LEAD)
    after = CLAUDE.find("\n- **", begin + 1)
    end = CLAUDE.index("\n## 7. Interface", begin)
    return CLAUDE[begin:min(x for x in (after, end) if x != -1)]


def test_the_entry_exists_in_section_6_and_before_section_7():
    assert CLAUDE.index("## 6. Failure and resilience") < CLAUDE.index(LEAD) < CLAUDE.index("## 7. Interface")


def test_a_quotation_of_his_was_edited_into_a_paraphrase():
    entry = _entry()
    for stamp, words in WORDS:
        assert f'{stamp} ET: "{words}"' in entry, f"his words of {stamp} ET are not in the entry as he wrote them"


def test_a_quotation_of_his_is_not_in_the_transcript():
    env = os.environ.get("TBOT_TRANSCRIPT")
    found = [pathlib.Path(env)] if env else sorted(pathlib.Path.home().glob(".claude/projects/*/bac5f3c9-f843-4f92-9562-e6d5652e3ae0.jsonl"))
    if not found or not found[0].exists():
        pytest.skip("the session transcript is not on this machine")
    from datetime import datetime
    from zoneinfo import ZoneInfo

    et = ZoneInfo("America/New_York")
    hits: dict[str, str] = {}
    for line in found[0].read_text(encoding="utf-8", errors="replace").splitlines():
        for stamp, words in WORDS:
            if words not in line:
                continue
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if record.get("type") != "user" or not record.get("timestamp"):
                continue
            moment = datetime.fromisoformat(record["timestamp"].replace("Z", "+00:00")).astimezone(et)
            if moment.strftime("%Y-%m-%d %H:%M:%S") == f"2026-11-22 {stamp}":
                hits[stamp] = words
    assert set(hits) == {s for s, _w in WORDS}, f"a quotation or its time is not in the transcript: {set(hits)}"


def test_the_entry_left_out_his_words_the_readings_or_the_limits():
    entry = _entry()
    for needle in ("**The operator's words (Eastern time, copied from the session transcript on 22 Nov 2026).**",
                   "**Readings, said plainly.**", "**The mistake it guards.**", "**What changes.**", "**Not claimed.**",
                   "**Not locked to paper in code, said plainly.**", "**Rollback.**", "**Deployment.**",
                   "no off-machine copy yet", "off-machine copy: none configured"):
        assert needle in entry or needle.replace("no off-machine", "NO off-machine") in entry, f"the entry has no {needle!r}"


def test_the_entry_promised_profit_or_an_edge():
    entry = _entry().lower()
    assert "that any edge exists" in entry and "changes no decision, order, limit or setting" in entry
    for bad in ("will make money", "guarantees", "improves profit", "raises the win rate"):
        assert bad not in entry


def test_the_entry_named_a_constant_the_archive_does_not_have():
    entry = _entry()
    expected = {"OFF_MACHINE_COPY": None, "RETAIN_NEWEST_PER_NAME": 30, "RETAIN_RECENT_EASTERN_DAYS": 14,
                "RETAIN_DAILY_KEEP_DAYS": 120, "RETAIN_DAILY_COPIES": 30, "LEDGER_WITNESS_FAILS_CLOSED": True,
                "LOCK_VERSIONS_WITH_IMMUTABLE_FLAG": True, "ARCHIVE_SIDECAR_FILES": True,
                "RESTORE_DAMAGED_BUT_PARSEABLE_AUTOMATICALLY": False}
    for name, value in expected.items():
        assert f"`{name} = {value}`" in entry, f"the entry does not state `{name} = {value}`"
        if name == "ARCHIVE_SIDECAR_FILES":
            # D12 (25 Nov 2026): the 12 sidecar names left the archive with the model layer, so the constant is gone.
            assert not hasattr(sa, name)
            continue
        assert getattr(sa, name) == value, f"the entry says {name} = {value}; the code holds {getattr(sa, name)}"
    for q in ("Q1", "Q2", "Q3", "Q4", "Q5", "Q6"):
        assert q + " " in entry


def test_the_entry_named_a_key_a_pin_or_a_row_the_code_does_not_have():
    from tbot import config

    assert config.DEFAULTS["learning_archive_enabled"] is True
    assert config.LEARNING_ARCHIVE_ROLLBACK == {"learning_archive_enabled": False}
    assert "learning_archive_enabled" in config.standing_rollback_rows({"profile": "paper"}, {"learning_archive_enabled": False}), (
        "a bare config_sync --apply would clear the rollback row")
    assert "learning_archive_enabled" not in config.standing_rollback_rows({"profile": "paper"}, {"learning_archive_enabled": True})
    entry = _entry()
    assert "`learning_archive_enabled`" in entry and "`LEARNING_ARCHIVE_ROLLBACK`" in entry
    for pin in ("PINNED",):
        assert "LEARNING_ARCHIVE_" + pin not in entry, "the entry names a pin that does not exist"
        assert not hasattr(config, "LEARNING_ARCHIVE_" + pin)


def test_the_entry_named_a_file_or_a_test_that_does_not_exist():
    raw = _raw_entry()
    block = raw[raw.index("Files:"):]
    files = set(re.findall(r"`((?:src|tests|scripts|docs)/[A-Za-z0-9_./-]+\.(?:py|html|md))`", block))
    assert len(files) >= 10
    for rel in sorted(files):
        if rel.startswith("docs/audit/"):
            continue
        assert (ROOT / rel).exists() or removed_path(rel), f"the entry names {rel}, which is not on the tree"
    sources = "\n".join(p.read_text() for p in sorted((ROOT / "tests").glob("test_state_archive*.py")))
    named = set(re.findall(r"`(test_[a-z0-9_]+)`", block))
    assert len(named) >= 25
    for test in sorted(named):
        assert f"def {test}(" in sources or removed_test(test), (
            f"the entry names {test}, which no state-archive test file defines")


def test_the_entry_said_the_archive_has_a_control_or_a_route():
    entry = _entry()
    assert "No new route, control or POST." in entry
    src = (ROOT / "src/tbot/web/api.py").read_text()
    assert "/api/learning_archive" not in src


def test_the_rollback_commits_do_not_exist():
    """Every commit the Rollback paragraph names is on this tree (skipped where there is no .git)."""
    raw = _raw_entry()
    paragraph = raw[raw.index("**Rollback.**"):raw.index("**Deployment.**")]
    hashes = re.findall(r"\b[0-9a-f]{8}\b", paragraph)
    if not (ROOT / ".git").exists():
        pytest.skip("no .git here: the rollback order is checked at a checkout")
    assert hashes, "the Rollback paragraph names no commit"
    for h in hashes:
        out = subprocess.run(["git", "-C", str(ROOT), "cat-file", "-t", h], capture_output=True, text=True)
        assert out.stdout.strip() == "commit", f"{h} is not a commit on this tree"
