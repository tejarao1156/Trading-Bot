"""``scripts/rule_loop.py replay``: one session of the recorded book, replayed for named rules.

LEARNING-LOOP T3.1. The command is read-only on the live data folders (it is pointed at a
temporary copy here) and writes only under ``--out``. Every test is named after the mistake it
guards.
"""
from __future__ import annotations

import datetime as dt
import importlib.util
import io
import json
import sys
from pathlib import Path

import pytest

from tbot.market_calendar import ET
from tests._rule_loop_support import trial_rows
from tests._rule_replay_support import (
    SEED_DIR,
    chain,
    rising_open,
    write_bars,
    write_option_book,
)
from tests.test_rule_replay_session import D1, D2, EVERY, World, _open

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "rule_loop.py"
NOW = dt.datetime(2026, 11, 17, 16, 30, tzinfo=ET)


def _load_script():
    spec = importlib.util.spec_from_file_location("rule_loop_script_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


script = _load_script()


def _world(tmp_path) -> World:
    world = World(tmp_path)
    world.path(D2, rising_open() + [rising_open()[-1]] * 330)
    world.book(D2, EVERY)
    world.write()
    return world


def _run(tmp_path, world, *extra, now=NOW, session=D2):
    cache = tmp_path / "config_cache.json"
    cache.write_text(json.dumps(trial_rows()))        # the live seeds say the stop of 15% (24 Nov 2026): the freeze must carry that row
    out = io.StringIO()
    argv = ["--rules-root", str(tmp_path / "rules"), "--config-cache", str(cache),
            "--trials-json", str(tmp_path / "trials.json"),
            "replay", "--session", session.isoformat(), "--out", str(tmp_path / "loop"),
            "--book-root", str(world.root), "--data-dir", str(world.data), "--allow-gap", *extra]
    code = script.main(argv, env={}, now=now, out=out)
    return code, out.getvalue()


def test_the_replay_command_ran_a_seed_rule_and_wrote_its_result(tmp_path):
    world = _world(tmp_path)
    code, text = _run(tmp_path, world, "--file", str(SEED_DIR / "long_term@one_a_day.json"))
    assert code == 0, text
    assert "session 2026-11-16" in text and "long_term@one_a_day.v1." in text
    result = json.loads((tmp_path / "loop" / f"{D2.isoformat()}.replay.json").read_text())
    assert result["judged"] is True and len(result["rules"]) == 1
    assert (tmp_path / "loop" / "state.json").exists()


def test_the_replay_command_wrote_beside_the_data_it_reads(tmp_path):
    world = _world(tmp_path)
    before = {p for p in [*world.root.rglob("*"), *world.data.rglob("*")] if p.is_file()}
    _run(tmp_path, world, "--file", str(SEED_DIR / "long_term@one_a_day.json"))
    after = {p for p in [*world.root.rglob("*"), *world.data.rglob("*")] if p.is_file()}
    assert before == after


def test_the_replay_command_ran_a_rule_it_cannot_replay(tmp_path):
    world = _world(tmp_path)
    raw = json.loads((SEED_DIR / "macd_rsi@base.json").read_text())
    raw["rule_id"], raw["status_wanted"] = "macd_agree_two", "candidate"
    raw["exit"]["agree"] = 2
    path = tmp_path / "agree_two.json"
    path.write_text(json.dumps(raw))
    code, text = _run(tmp_path, world, "--file", str(path))
    assert code == 1 and "NOT REPLAYABLE" in text and "agree" in text
    assert not (tmp_path / "loop" / "state.json").exists()


def test_the_replay_command_ran_a_rule_nobody_registered(tmp_path):
    world = _world(tmp_path)
    (tmp_path / "rules").mkdir()
    code, text = _run(tmp_path, world, "--rule", "long_term@one_a_day")
    assert code == 1 and "is not registered" in text


def test_the_replay_command_ran_with_no_rule_asked(tmp_path):
    world = _world(tmp_path)
    code, text = _run(tmp_path, world)
    assert code == 2 and "name a rule" in text


def test_the_replay_command_started_while_the_files_were_being_compacted(tmp_path):
    world = _world(tmp_path)
    code, text = _run(tmp_path, world, "--file", str(SEED_DIR / "long_term@one_a_day.json"),
                      now=dt.datetime(2026, 11, 17, 6, 5, tzinfo=ET))
    assert code == 1 and "compacted" in text


def test_the_replay_command_replayed_a_session_with_no_book(tmp_path):
    world = World(tmp_path)
    world.path(D2, rising_open() + [rising_open()[-1]] * 330)
    world.write()                                     # bars, no option book
    code, text = _run(tmp_path, world, "--file", str(SEED_DIR / "long_term@one_a_day.json"))
    assert code == 1 and "REFUSED" in text


def test_the_replay_command_took_a_rule_file_that_does_not_validate(tmp_path):
    world = _world(tmp_path)
    path = tmp_path / "bad.json"
    path.write_text('{"rule_id": "x"}')
    code, text = _run(tmp_path, world, "--file", str(path))
    assert code == 1 and "REFUSED" in text


@pytest.mark.parametrize("flag", ["--rerun"])
def test_the_replay_command_rerun_of_a_session_changed_its_rows(tmp_path, flag):
    world = _world(tmp_path)
    rule = str(SEED_DIR / "long_term@one_a_day.json")
    assert _run(tmp_path, world, "--file", rule)[0] == 0
    path = tmp_path / "loop" / f"{D2.isoformat()}.replay.json"
    first = path.read_bytes()
    assert _run(tmp_path, world, "--file", rule)[0] == 1          # state is already past it
    assert _run(tmp_path, world, "--file", rule, flag)[0] == 0
    assert path.read_bytes() == first


def test_the_replay_command_rerun_of_an_old_session_did_not_say_it_left_the_latest_state(tmp_path):
    world = World(tmp_path)
    up = rising_open() + [rising_open()[-1]] * 330
    world.path(D1, up)
    world.path(D2, [up[-1]] * 390)
    world.book(D1, EVERY)
    world.book(D2, EVERY)
    world.write()
    rule = str(SEED_DIR / "long_term@one_a_day.json")
    assert _run(tmp_path, world, "--file", rule, session=D1)[0] == 0
    assert _run(tmp_path, world, "--file", rule, session=D2)[0] == 0
    latest = (tmp_path / "loop" / "state.json").read_bytes()
    code, text = _run(tmp_path, world, "--file", rule, "--rerun", session=D1)
    assert code == 0, text
    assert "state.json was left as it was" in text and D2.isoformat() in text
    assert (tmp_path / "loop" / "state.json").read_bytes() == latest


def test_the_replay_command_hid_why_a_rule_was_not_judged(tmp_path):
    # the rule's own lot loses its bid: the session is judged, the rule is not, and the output
    # says which, with the reason
    world = World(tmp_path)
    world.path(D2, rising_open() + [rising_open()[-1]] * 330)
    for m in EVERY:
        at = _open(D2) + dt.timedelta(minutes=m, seconds=2)
        rows = chain(at)
        if m > 60:
            rows = [q for q in rows if not (q.strike == 395.0 and q.right == "C"
                                            and q.expiry == dt.date(2026, 12, 18))]
        world.quotes += rows
    world.write()
    code, text = _run(tmp_path, world, "--file", str(SEED_DIR / "long_term@one_a_day.json"))
    assert code == 0, text
    assert "JUDGED" in text and "DEGRADED" not in text
    assert "not judged:" in text and "no bid fresh enough" in text


def test_the_replay_command_printed_a_late_final_session_as_a_normal_one(tmp_path):
    world = World(tmp_path)
    world.path(D2, rising_open() + [rising_open()[-1]] * 330)
    world.book(D2, EVERY)
    write_bars(world.data, {d: bars for d, bars in world.bars.items() if d != D2})
    write_bars(world.data, {D2: world.bars[D2]}, lag_s=20 * 3600.0)
    write_option_book(world.root, world.quotes)
    code, text = _run(tmp_path, world, "--file", str(SEED_DIR / "long_term@one_a_day.json"))
    assert code == 0, text
    assert text.count("[NOT POINT-IN-TIME]") == 2             # the session line and the rule line
    assert "NOT POINT-IN-TIME: this session's bars were recorded as final" in text
