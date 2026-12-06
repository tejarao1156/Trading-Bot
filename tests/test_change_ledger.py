"""W3-REVIEW R3-1 (21 Nov 2026): the change ledger, named after the mistakes it exists to stop.

The operator, 21 Nov 2026, 19:23:24 ET: "whenever you are making these changes, make sure that it has to look like last
10 days trades and what all changes you made, so that you don't repeat the same, something like consider you made a change
a couple of days back ... which didn't work, so you shouldn't be writing the same thing". And line 7 (about 19:35 ET): "line
7: a" (one writer: the review writes the row first; one applier applies).

Today `config_sync --set` keeps only the latest value of a key and forgets the old one; nothing records WHY. The ledger is
an append-only JSONL file in the data folder: one line per change and one line per event.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pytest

from tbot.learning import change_ledger_door as door
from tbot.market_calendar import ET
from tbot.ops import change_ledger as ledger

REAL_CHANGE_LEDGER_DOOR = True          # tests/conftest.py stubs the door unless a module says this
AT = dt.datetime(2026, 11, 23, 17, 20, tzinfo=ET)


def _change(**over):
    base = {
        "change_id": "2026-11-23-macd_rsi-macd_rsi_rsi_low-1", "kind": "setting", "strategy": "macd_rsi",
        "key": "macd_rsi_rsi_low", "old": 44.3, "new": 45.0, "intent": "looser",
        "looser_sign": 1, "looser_sign_cite": "shadow_learning/compute/macd_rsi.py `call = (r.rsi <= profile.rsi_low`",
        "condition": "macd.rsi_band", "reason": "no practice trade; RSI inside the band on 70 of 77 bars",
        "expected_effect": "more bars reach the histogram test", "check_after_sessions": 1,
        "rollback": "python -m tbot.storage.config_sync --set macd_rsi_rsi_low=44.3",
        "evidence": {"label": "M", "n": 0}, "proposed_at": AT, "by": "daily_rule_review", "day": "2026-11-23",
    }
    base.update(over)
    return base


def test_a_change_was_written_before_its_ledger_row(tmp_path):
    """The row comes first. `written` needs a `planned` event, and `planned` needs the change row."""
    with pytest.raises(ledger.LedgerError):
        ledger.append_event(tmp_path, "nope", "planned", AT)
    ledger.append_change(tmp_path, _change())
    cid = _change()["change_id"]
    with pytest.raises(ledger.LedgerError):
        ledger.append_event(tmp_path, cid, "written", AT)                      # not planned yet
    ledger.append_event(tmp_path, cid, "planned", AT)
    ledger.append_event(tmp_path, cid, "written", AT + dt.timedelta(seconds=5))
    with pytest.raises(ledger.LedgerError):
        ledger.append_event(tmp_path, cid, "planned", AT)                      # no second plan after the write
    ledger.append_event(tmp_path, cid, "live", AT + dt.timedelta(hours=13))
    rows = door.read_ledger(tmp_path).rows
    assert [r.state for r in rows] == ["live"]


def test_the_ledger_forgot_the_changes_made_before_it_existed(tmp_path):
    """A seed row (`retro`) carries the old value, the new one and the operator's words with their time."""
    ledger.append_change(tmp_path, _change(
        change_id="seed-2026-11-21-macd_rsi_rsi_low", kind="retro", by="operator", old=45.0, new=44.3, intent="tighter",
        reason="his line 12, 21 Nov 2026, 19:00:26 ET: \"Okay, you can do it.\"", day="2026-11-21"))
    ledger.append_event(tmp_path, "seed-2026-11-21-macd_rsi_rsi_low", "planned", AT)
    ledger.append_event(tmp_path, "seed-2026-11-21-macd_rsi_rsi_low", "written", AT)
    (row,) = door.read_ledger(tmp_path).rows
    assert (row.kind, row.old, row.new, row.intent, row.by) == ("retro", 45.0, 44.3, "tighter", "operator")


def test_a_naive_stamp_was_written_to_the_ledger(tmp_path):
    with pytest.raises(ledger.LedgerError):
        ledger.append_change(tmp_path, _change(proposed_at=dt.datetime(2026, 11, 23, 17, 20)))
    ledger.append_change(tmp_path, _change())
    with pytest.raises(ledger.LedgerError):
        ledger.append_event(tmp_path, _change()["change_id"], "planned", dt.datetime(2026, 11, 23, 17, 20))
    assert door.read_ledger(tmp_path).rows[0].proposed_at == AT.astimezone(dt.UTC)


def test_a_second_write_of_one_change_duplicated_the_row(tmp_path):
    """Every write is idempotent on its natural key (CLAUDE.md section 6): the same change again is a no-op; the same id
    with other content is refused, never a second row."""
    ledger.append_change(tmp_path, _change())
    ledger.append_change(tmp_path, _change())
    assert len(door.read_ledger(tmp_path).rows) == 1
    with pytest.raises(ledger.LedgerError):
        ledger.append_change(tmp_path, _change(new=44.6))
    assert len(Path(door.ledger_path(tmp_path)).read_text().splitlines()) == 1


def test_a_reversal_deleted_the_record(tmp_path):
    cid = _change()["change_id"]
    ledger.append_change(tmp_path, _change())
    for event in ("planned", "written", "live"):
        ledger.append_event(tmp_path, cid, event, AT)
    ledger.append_event(tmp_path, cid, "reversed", AT + dt.timedelta(days=1), {"by": "operator"})
    (row,) = door.read_ledger(tmp_path).rows
    assert row.state == "reversed" and [e.event for e in row.events] == ["planned", "written", "live", "reversed"]
    assert len(Path(door.ledger_path(tmp_path)).read_text().splitlines()) == 5, "nothing was deleted"


def test_the_ledger_wrote_under_the_real_data_folder(tmp_path, monkeypatch):
    """The path is injected. A call with no folder is an error, never `~/.trading-bot`."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    with pytest.raises(ledger.LedgerError):
        ledger.append_change(None, _change())
    with pytest.raises(ledger.LedgerError):
        ledger.append_change("", _change())
    assert not (tmp_path / "home").exists()
    assert door.read_ledger(None).rows == () and door.read_ledger("").rows == ()


def test_a_bad_line_stopped_the_whole_ledger(tmp_path):
    """The door never raises. A line that is not JSON is counted and skipped; the rest still reads; the complaint says so."""
    ledger.append_change(tmp_path, _change())
    with open(door.ledger_path(tmp_path), "a", encoding="utf-8") as fh:
        fh.write("{not json\n")
        fh.write(json.dumps({"type": "event", "change_id": "ghost", "event": "written", "at": AT.isoformat()}) + "\n")
    read = door.read_ledger(tmp_path)
    assert len(read.rows) == 1 and read.bad_lines == 2 and read.complaint


def test_the_door_read_a_changed_file_from_its_cache(tmp_path):
    ledger.append_change(tmp_path, _change())
    assert len(door.read_ledger(tmp_path).rows) == 1
    ledger.append_change(tmp_path, _change(change_id="2026-11-23-signal_desk-signal_desk_macd_cross_floor-1",
                                           strategy="signal_desk", key="signal_desk_macd_cross_floor",
                                           old=0.2, new=0.214))
    assert len(door.read_ledger(tmp_path).rows) == 2, "the cache must follow the file's size and time"


def test_the_ledger_module_reached_the_live_desk():
    """The writer and the door import the standard library and nothing of the trading code."""
    import ast
    from pathlib import Path as P

    root = P(door.__file__).resolve().parents[1]
    for module in (root / "learning" / "change_ledger_door.py", root / "ops" / "change_ledger.py"):
        for node in ast.walk(ast.parse(module.read_text())):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module]
            for name in names:
                assert not name.startswith("tbot") or name == "tbot.learning.change_ledger_door", (module.name, name)


def test_the_acknowledged_row_is_the_latest_written_or_live_value_only(tmp_path):
    first = _change()
    second = _change(change_id="2026-11-24-macd_rsi-macd_rsi_rsi_low-1", old=45.0, new=43.6, intent="tighter",
                     proposed_at=AT + dt.timedelta(days=1))
    for change, written in ((first, AT), (second, AT + dt.timedelta(days=1))):
        ledger.append_change(tmp_path, change)
        ledger.append_event(tmp_path, change["change_id"], "planned", written)
        ledger.append_event(tmp_path, change["change_id"], "written", written)
    acks, complaint = door.acknowledged_rows(tmp_path)
    assert complaint is None and acks["macd_rsi_rsi_low"].value == 43.6, "the older value is not acknowledged any more"
    pending = _change(change_id="2026-11-25-macd_rsi-macd_rsi_rsi_low-1", old=43.6, new=42.9,
                      proposed_at=AT + dt.timedelta(days=2))
    ledger.append_change(tmp_path, pending)
    ledger.append_event(tmp_path, pending["change_id"], "planned", AT + dt.timedelta(days=2))
    acks, _ = door.acknowledged_rows(tmp_path)
    assert acks["macd_rsi_rsi_low"].value == 43.6, "a planned (not written) row acknowledges nothing"
    ledger.append_event(tmp_path, pending["change_id"], "abandoned", AT + dt.timedelta(days=2))
    acks, _ = door.acknowledged_rows(tmp_path)
    assert acks["macd_rsi_rsi_low"].value == 43.6
