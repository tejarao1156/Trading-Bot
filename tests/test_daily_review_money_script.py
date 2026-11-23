"""The money verdict and the profit lock through the real `scripts/daily_rule_review.py` (22 Nov 2026).

His words (Eastern time, 22 Nov 2026, from the session transcript), 11:55:47: "you can check how market performed if that
st=rategy is working or not if working good else if not worked and you already made that change and it didnt work you can try in a
diffeent way. and if a rule is working and making money never mess it."

The unit tests build the practice by hand. These drive the SCRIPT on a small real-schema ledger in a temporary folder, over several
sessions, in the style of `test_daily_review_fix_round_script.py`: a verdict is written once, the first verdict is never rewritten,
an older reader of the ledger skips the new word, and the day file and the day JSON say the lock and the money.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import hashlib
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

from tbot.config import load_config
from tbot.learning import change_ledger_door as door
from tbot.ops import change_ledger as ledger
from tbot.research import rule_review as rr
from tbot.storage import config_sync
from tests.eod_review_fixture import add_prediction, add_rejection, fixture_log, make_ledger, seed
from tests.test_daily_review_fix_round_script import (
    FRI,
    KEY,
    MON,
    TUE,
    _apply_by_hand_on_friday,
    _at,
    _book,
    _rows,
    _run,
)
from tests.test_daily_rule_review_rules import _change

REAL_CHANGE_LEDGER_DOOR = True          # tests/conftest.py stubs the ledger door (an empty ledger) unless a module says this
ROOT = Path(__file__).resolve().parents[1]
WED = dt.date(2026, 11, 25)
BASE = "973d15e3"                                    # the live head before this build: its reader is the "older code"


def _verdict_events(data: Path, change_id: str) -> list:
    return [e for e in _rows(data)[change_id].events if e.event == "verdict"]


# ------------------------------------------------------------------------------------------------------ the money verdict, once
def _fill_drive(conn):
    for day in (FRI, MON, TUE):
        for i in range(5):                                      # the drive's move stayed inside its trigger, every day
            add_rejection(conn, at=_at(day, 10, 10 + i), code="NO_CANDIDATE",
                          detail="opening drive +0.14% from the open: +0.14% is inside the +/-0.15% threshold")
    # Monday: the drive's what-if trade, refused by the confidence gate, graded a LOSS
    add_prediction(conn, at=_at(MON, 10, 30), signal="opening_drive_confidence_refused", refusing_rule="CONFIDENCE_BELOW_THRESHOLD",
                   risk_allowed=False, right="C", resolve=("LOSS", -20.0))


@pytest.fixture
def drive(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    seed(make_ledger(root / "tbot.sqlite3"), _fill_drive)
    for day in (FRI, MON, TUE, WED):
        _book(root, day)
    return root


def _step_and_next_change(data: Path):
    """Friday: the review proposes a step and he applies it. Monday: it traded (first verdict `worked`), the money window is not
    closed. Monday evening: another change of the same strategy is written, so it is in force from Tuesday."""
    assert _run(data, FRI) == 0
    step = _apply_by_hand_on_friday(data)
    assert _run(data, MON) == 0
    cid = "hand-2026-11-23-rows"
    hand = _change(key="shadow_confidence_refusal_max_rows_per_day", strategy="opening_drive", old=100, new=400, intent="looser",
                   kind="hand", day=MON.isoformat(), cid=cid)
    ledger.append_change(data, hand)
    ledger.append_event(data, cid, "planned", _at(MON, 17, 35))
    ledger.append_event(data, cid, "written", _at(MON, 17, 36))
    return step


def test_a_money_verdict_was_written_twice(drive, capsys):
    step = _step_and_next_change(drive)
    first = [e.detail["verdict"] for e in _verdict_events(drive, step.change_id)]
    assert first == ["worked"], "Monday: it traded; the money window (1 session, no later change yet) is not closed: nothing is written"
    assert _run(drive, TUE) == 0, capsys.readouterr().out
    assert _run(drive, TUE) == 0
    assert _run(drive, WED) == 0
    words = [e.detail["verdict"] for e in _verdict_events(drive, step.change_id)]
    assert words == ["worked", "money_lost"], words
    money = [e for e in _verdict_events(drive, step.change_id) if e.detail["verdict"] in rr.MONEY_TERMINAL]
    assert len(money) == 1, "two later runs and a third day: one money event"
    detail = money[0].detail
    assert detail["basis"] == "money" and detail["session"] == MON.isoformat() and detail["window"] == [MON.isoformat(), MON.isoformat()]
    assert (detail["n_after"], detail["net_after"], detail["n_before"]) == (1, -20.0, 0)
    assert detail["fees"] == "before fees" and detail["trade_basis"] == "what-if" and detail["noise"] == "noisy"


def test_a_money_verdict_rewrote_the_first_verdict(drive):
    step = _step_and_next_change(drive)
    before = [e for e in _verdict_events(drive, step.change_id)]
    assert [e.detail["verdict"] for e in before] == ["worked"]
    _run(drive, TUE)
    after = _verdict_events(drive, step.change_id)
    assert after[0] == before[0], "the first verdict is byte for byte what it was: it is written once"
    assert after[1].detail["verdict"] == "money_lost" and after[1].at >= after[0].at


def test_a_money_lost_step_was_proposed_again_by_the_script(drive):
    """The block is real through the script: the drive has one lever (its trigger), and it lost money. No second step on it."""
    step = _step_and_next_change(drive)
    _run(drive, TUE)
    day = json.loads((drive / "rules-daily" / "2026-11-24.json").read_text())
    decision = next(s for s in day["strategies"] if s["strategy"] == "opening_drive")["decision"]
    assert decision["kind"] == "no_step" and any("lost money" in b for b in decision["blocked"]), decision
    mine = [r for r in _rows(drive).values() if r.kind == "setting" and r.day == TUE.isoformat()]
    assert mine == [] and step.key == KEY


def test_a_no_propose_run_wrote_a_money_verdict(drive):
    """`--no-propose` is a look, not a run: nothing is appended to the ledger, but the day file still shows the money verdict."""
    _step_and_next_change(drive)
    path = door.ledger_path(drive)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    script = importlib.util.spec_from_file_location("daily_rule_review_money_look", ROOT / "scripts" / "daily_rule_review.py")
    module = importlib.util.module_from_spec(script)
    script.loader.exec_module(module)
    rc = module.main(["--data-dir", str(drive), "--log", str(fixture_log(drive.parent)), "--date", TUE.isoformat(), "--no-propose"],
                     now=_at(TUE, 17, 20))
    assert rc == 0
    assert hashlib.sha256(path.read_bytes()).hexdigest() == digest, "the ledger did not change"
    text = (drive / "rules-daily" / "2026-11-24.md").read_text()
    assert "money_lost" in text


# ------------------------------------------------------------------------------------------------------ the older reader
def _old_module(tmp_path, monkeypatch):
    shown = subprocess.run(["git", "show", f"{BASE}:src/tbot/research/rule_review.py"], cwd=ROOT, capture_output=True, text=True,
                           timeout=30)
    if shown.returncode != 0:
        pytest.skip(f"the base {BASE} is not in this repository: {shown.stderr.strip()[:100]}")
    path = tmp_path / "rule_review_before_money.py"
    path.write_text(shown.stdout, encoding="utf-8")
    spec = importlib.util.spec_from_file_location("rule_review_before_money", path)
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "rule_review_before_money", module)       # a slots dataclass looks its module up by name
    spec.loader.exec_module(module)
    assert not hasattr(module, "MONEY_TERMINAL"), "this is the code from before the build"
    return module


def test_an_older_code_reader_failed_on_a_money_event(drive, tmp_path, monkeypatch):
    """The live bot's `config_sync` and the review of before this build read the same file. A new `verdict` word must not move
    either: the old code skips a word that is not in its `TERMINAL`, and the door counts it as a normal event."""
    old = _old_module(tmp_path, monkeypatch)
    step = _step_and_next_change(drive)
    base = load_config({"TBOT_DATA_DIR": str(drive)})
    rows, drifted = {step.key: step.new}, {step.key: (step.new, step.old)}
    acknowledged_before = config_sync._ledgered(base, rows, drifted)
    assert step.key in acknowledged_before, "the live bot's door reads the stepped row as deliberate (a real read, not the stub)"
    _run(drive, TUE)
    row = _rows(drive)[step.change_id]
    assert [e.detail["verdict"] for e in row.events if e.event == "verdict"] == ["worked", "money_lost"]
    stored = old._stored_terminal(row)
    assert stored is not None and stored.verdict == "worked" and stored.session == MON, "the old reader reads the first verdict"
    assert "money_lost" not in old.TERMINAL and "money_lost" not in old.FAILED
    ledger_rows = list(door.read_ledger(drive).rows)
    sessions = old.sessions_back(TUE)
    verdicts = old.judge_changes(ledger_rows, {}, sessions, TUE)
    assert verdicts[step.change_id].verdict == "worked", "the stored first verdict, whatever follows it"
    assert old._failed_in_window(ledger_rows, verdicts, sessions) == set(), "the old block does not know the new word: no failure to it"
    read = door.read_ledger(drive)
    assert read.bad_lines == 0 and read.complaint is None, "the door reads the new event as a normal one"
    assert config_sync._ledgered(base, rows, drifted) == acknowledged_before, "the bot-side door answers the same after the money event"


def test_the_bot_side_door_ignored_the_verdict_words():
    """`config_sync` reads state and kind only. The door's own text says it reads no verdict."""
    text = (ROOT / "src" / "tbot" / "learning" / "change_ledger_door.py").read_text()
    assert "verdict" in text and 'event == "verdict"' not in text, "the door never branches on a verdict"
    sync = (ROOT / "src" / "tbot" / "storage" / "config_sync.py").read_text()
    assert "money_ok" not in sync and "money_lost" not in sync and "\"verdict\"" not in sync


# ------------------------------------------------------------------------------------------------------ the lock, through the script
def _fill_macd(losing_before: bool):
    def fill(conn):
        wins = {dt.date(2026, 11, 12): 40.0, dt.date(2026, 11, 13): 40.0, dt.date(2026, 11, 16): 40.0, dt.date(2026, 11, 17): 40.0}
        losses = {dt.date(2026, 11, 20): -10.0, dt.date(2026, 11, 23): -10.0, dt.date(2026, 11, 24): -10.0}
        early = {d: (-5.0 if losing_before else net) for d, net in wins.items()}
        for day, net in {**early, **losses}.items():
            add_prediction(conn, at=_at(day, 10, 0), signal="macd_rsi", risk_allowed=True, right="C",
                           resolve=("WIN" if net > 0 else "LOSS", net))
    return fill


@pytest.fixture(params=["in_profit", "not_in_profit"])
def macd(request, tmp_path):
    """MACD/RSI lost on each of its last three traded sessions (20, 23 and 24 Nov). Over the ten sessions it made +$130
    (earlier winners) or lost $50 (earlier small losers)."""
    root = tmp_path / "data"
    root.mkdir()
    seed(make_ledger(root / "tbot.sqlite3"), _fill_macd(losing_before=request.param == "not_in_profit"))
    _book(root, TUE)
    assert _run(root, TUE) == 0
    day = json.loads((root / "rules-daily" / "2026-11-24.json").read_text())
    md = (root / "rules-daily" / "2026-11-24.md").read_text()
    return request.param, day, md, root


def _strategy(day, name):
    return next(s for s in day["strategies"] if s["strategy"] == name)


def _section(md, name):
    start = md.index(f"### `{name}`")
    ends = [i for i in (md.find("\n### `", start + 1), md.find("\n## ", start + 1)) if i != -1]
    return md[start:min(ends)]


def test_the_script_stepped_a_strategy_in_profit(macd):
    """Three losing traded sessions, a net of +$130 over ten sessions: no step. Without the earlier winners, the step is taken."""
    case, day, _md, root = macd
    decision = _strategy(day, "macd_rsi")["decision"]
    steps = [r for r in _rows(root).values() if r.strategy == "macd_rsi" and r.kind == "setting"]
    if case == "in_profit":
        assert decision["kind"] == "no_step" and "profit lock" in decision["reason"], decision
        assert "lost on each of its last 3 traded sessions" in decision["reason"]
        assert steps == [], "no ledger row: nothing was proposed"
    else:
        # DR-LEARN fix round 1 (SHOULD-FIX-1): the losses are calls, so rule 6 aims at `macd_rsi_rsi_low`, his named 44.3, which the
        # review never steps in either direction. The profit lock is NOT why: the strategy reached rule 6 and the key check refused it.
        assert decision["kind"] == "no_step" and "profit lock" not in decision["reason"], decision
        assert "lost on each of its last 3 traded sessions" in decision["reason"] and "either direction" in decision["reason"], decision
        assert steps == [], "his named value: no ledger row"


def test_the_day_file_hid_the_profit_lock(macd):
    case, _day, md, _root = macd
    section = _section(md, "macd_rsi")
    assert "Profit lock" in section, section
    if case == "in_profit":
        for words in ("in profit", "+$130.00", "before fees", "own shadow", "n=7 independent", "the profit lock leaves its rules alone"):
            assert words in section, (words, section)
    else:
        assert "not in profit" in section and "-$50.00" in section, section
    assert "## 1b." in md and "before fees" in md[md.index("## 1b."):md.index("## 2.")], "the money of the look-back has its own section"
    assert "scripts/eod_review.py" in md and "does not know the profit lock" in md, "the older report is said not to decide"


def test_the_day_json_lost_its_money_keys(macd):
    case, day, _md, _root = macd
    s = _strategy(day, "macd_rsi")
    money = s["money"]
    assert money["ten_sessions"]["basis"] == "own" and money["ten_sessions"]["n"] == 7
    assert money["ten_sessions"]["net"] == (130.0 if case == "in_profit" else -50.0)
    assert money["ten_sessions"]["fees"] == "before fees" and money["ten_sessions"]["noise"] == "noisy"
    assert money["lock"]["locked"] is (case == "in_profit") and money["lock"]["in_profit"] is (case == "in_profit")
    last = s["window"][-1]
    assert last["day"] == "2026-11-24" and last["money"]["own_n"] == 1 and last["money"]["own_net"] == -10.0
    for other in ("opening_drive", "signal_desk"):
        assert "money" in _strategy(day, other) and _strategy(day, other)["money"]["ten_sessions"]["n"] == 0
    assert day["money_verdicts"] == {}, "no step of the window had a money window to judge"
    assert "a money verdict is not a finding" in day["not_claimed"]
    for key in ("day", "final", "finality", "quality", "sessions", "strategies", "verdicts", "code_items", "events"):
        assert key in day, "the JSON still holds every key it held before (additive)"


def test_the_lock_text_was_not_in_the_decision_of_a_day_that_did_not_trade(macd):
    """A strategy with no trade today still shows its lock figures (a locked strategy is not a quiet one)."""
    _case, day, md, _root = macd
    drive = _strategy(day, "opening_drive")
    assert drive["money"]["lock"]["in_profit"] is None or drive["money"]["lock"]["in_profit"] is False
    assert "Profit lock" in _section(md, "opening_drive")


def test_the_money_record_changed_the_first_verdict_counts(macd):
    """`practice_today`, `own_n` and `what_if_n` keep their meaning: they answer 'did it trade'."""
    _case, day, _md, _root = macd
    s = _strategy(day, "macd_rsi")
    assert s["practice_today"] == "own" and s["own_n"] == 1
    assert dataclasses.is_dataclass(rr.DayPractice) and "money" in {f.name for f in dataclasses.fields(rr.DayPractice)}


# ------------------------------------------------------------------------------------------------------ fix round 1 (review of 22 Nov 2026)
def test_the_day_file_hid_the_rollback_line_of_a_money_lost_step(drive):
    """F-4 (mutant A). README and CLAUDE.md say the day file shows the rollback line of a `money_lost` step and says the review never
    undoes a step. Nothing rendered it in a test."""
    step = _step_and_next_change(drive)
    _run(drive, TUE)
    md = (drive / "rules-daily" / "2026-11-24.md").read_text()
    assert f"`{step.change_id}` is `money_lost`" in md
    assert "The review never undoes a step" in md and "undoing it is his decision" in md
    assert f"`python -m tbot.storage.config_sync --set {step.key}=0.0015`" in md, "the rollback line of the step"


def test_the_week_lines_hid_the_money_verdict(tmp_path):
    """F-4 (mutant W). On the last session of a week the run prints each change of the week with its verdicts. The money verdict is
    one of them."""
    from tests.test_daily_review_money_verdict import _story

    per_day = {d: (2, 0, -30.0) for d in (dt.date(2026, 11, 17), dt.date(2026, 11, 18), dt.date(2026, 11, 19), FRI, dt.date(2026, 11, 23))}
    rows, practice, _sessions, verdicts, money = _story(tmp_path, per_day, changes=[_change(day="2026-11-16")])
    assert money[rows[0].change_id].verdict == "money_lost"
    script = importlib.util.spec_from_file_location("daily_rule_review_week", ROOT / "scripts" / "daily_rule_review.py")
    module = importlib.util.module_from_spec(script)
    script.loader.exec_module(module)
    lines = module._week_lines(FRI, practice, rows, verdicts, money)
    mine = [ln for ln in lines if f"`{rows[0].change_id}`" in ln]
    assert len(mine) == 1 and "worked (" in mine[0] and "; money: money_lost (" in mine[0], lines
    without = module._week_lines(FRI, practice, rows, verdicts, {})
    assert "money:" not in " ".join(without), "no money verdict, no money text"
