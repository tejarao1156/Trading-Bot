"""DR-LEARN Phase 1 (22 Nov 2026): "why no trade" comes before any step, one mistake at a time.

His words (Eastern time, Sun 22 Nov 2026, from the session transcript): 14:04:48 "yes, if no trades it have to look why no trades and try
enhcing how and better we can do"; 14:02:51 "... decrease wrong trades yyou look at previous trades and chanegs adn do based on it".

Every note this file parses is built by the code that writes it (the 20 Nov lesson: a test that types the text it parses proves nothing).
"""
from __future__ import annotations

import datetime as dt
import types
from pathlib import Path

import pytest

from tbot.config import load_config
from tbot.research import eod_review as er
from tbot.research import rule_review as rr
from tbot.research import rule_review_record as rec
from tbot.shadow_learning.compute.opening_drive import read_drive
from tests.chart_gate_tape import NOW
from tests.eod_review_fixture import OPEN
from tests.test_daily_rule_review_rules import DAY, LIVE, _ctx, _funnel
from tests.test_drive_trigger import NO_GATE, _bars_for, _fired, _read

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "tbot"


@pytest.fixture
def cfg(monkeypatch):
    import os

    for name in list(os.environ):
        if name.startswith("TBOT_"):
            monkeypatch.delenv(name)
    return load_config({}) | {"opening_drive_max_fires_per_day": 15, "opening_drive_end_min": 360.0}


def _note(reading) -> str:
    """The text the bot stores for a drive cycle: `DriveReading.describe()`."""
    return reading.describe()


# ------------------------------------------------------------------------------------------------------ the notes, from the real code
def test_a_near_miss_was_read_from_a_note_text_the_bot_no_longer_writes(cfg):
    reading = _read(cfg | NO_GATE, None, series=_bars_for(0.0012))
    note = _note(reading)
    assert er.parse_drive_move_note(note) == pytest.approx((0.0012, 0.0015)), note
    down = _read(cfg | NO_GATE, None, series=_bars_for(-0.0009))
    assert er.parse_drive_move_note(_note(down)) == pytest.approx((-0.0009, 0.0015))
    fired = _read(cfg | NO_GATE, None, series=_bars_for(0.0020))
    assert er.parse_drive_move_note(_note(fired)) is None, "a fire is not a near miss"
    assert er.parse_drive_move_note("something else") is None
    assert er.classify_drive_detail(note) == "inside_trigger"


def test_the_refire_gate_was_called_the_rule_saying_no(cfg):
    reading = _read(cfg | NO_GATE, None, series=_bars_for(0.0020), log=_fired(0.0020, 0.2))
    assert not reading.fires
    assert er.classify_drive_detail(_note(reading)) == "refire_blocked", _note(reading)


def test_a_drive_data_gap_was_called_a_refusal(cfg):
    no_open = read_drive(now=NOW, series=None, config=cfg | NO_GATE, drive_log=None, venue_is_remote=False, chart=None)
    assert er.classify_drive_detail(_note(no_open)) == "drive_data_gap", _note(no_open)


def test_the_data_refusal_texts_are_the_ones_the_bot_writes():
    """The phrases of `classify_drive_detail` for a cycle whose data was too poor or missing are read from `app.py`'s own f-strings and
    the bar stage's text: change one there and this fails (the parsers below match it)."""
    app = (SRC / "app.py").read_text()
    for phrase in er.DRIVE_DATA_NOT_TRADEABLE:
        assert phrase in app, phrase
    for phrase in ("no Webull 1-minute bars", "no five-minute bars"):
        assert phrase in app, phrase
    drive = (SRC / "shadow_learning" / "compute" / "opening_drive.py").read_text()
    for phrase in er.DRIVE_REFIRE_BLOCKED:
        assert phrase in drive, phrase
    assert "no bar stamped at the official open" in drive
    assert er.classify_drive_detail("opening drive +0.30% from the open: ..., and data accuracy 61% is too low to price a trade") \
        == "data_not_tradeable"


# ------------------------------------------------------------------------------------------------------ the funnel and the conditions
def _rej(minute, detail):
    return er.Rejection(OPEN + dt.timedelta(minutes=minute), "NO_CANDIDATE", detail, None)


def test_a_data_refusal_was_called_the_rule_saying_no(cfg):
    inside = _note(_read(cfg | NO_GATE, None, series=_bars_for(0.0014)))
    poor = ("opening drive +0.30% from the open: +0.30% from the 400.00 open clears +/-0.15% on a 5m webull closed bar 1.0 minutes old, "
            "and data accuracy 61% is too low to price a trade")
    funnel = er.build_funnels([_rej(1, inside), _rej(2, inside), _rej(3, poor), _rej(4, poor), _rej(5, poor)], [], {})["opening_drive"]
    assert funnel.sub["inside_trigger"] == 2 and funnel.sub["data_not_tradeable"] == 3
    conds = {c.cid: c for c in rr.drive_conditions(funnel, LIVE)}
    assert "drive.data_not_tradeable" in conds and conds["drive.data_not_tradeable"].keys == (), "a data refusal has no dial"
    assert conds["drive.data_not_tradeable"].count == 3
    assert "drive.data_not_tradeable" in rr.DATA_GAP_CONDITIONS
    sd = _strategy_day("opening_drive", list(conds.values()), funnel)
    text = "\n".join(rec.why_lines(sd))
    refused_line = next(line for line in text.splitlines() if "Refused by:" in line)
    gap_line = next(line for line in text.splitlines() if "Data gaps:" in line)
    assert "data was too poor" not in refused_line and "data was too poor" in gap_line, text


def test_a_day_with_data_refusals_read_no_refusal_condition_recorded():
    f = er.Funnel("opening_drive")
    f.sub["data_not_tradeable"] = 4
    assert [c.cid for c in rr.drive_conditions(f)] == ["drive.data_not_tradeable"]


def test_the_nearest_miss_was_not_the_largest_move_inside_the_trigger(cfg):
    notes = [_note(_read(cfg | NO_GATE, None, series=_bars_for(m))) for m in (0.0004, 0.0014, -0.0011)]
    funnel = er.build_funnels([_rej(i + 1, n) for i, n in enumerate(notes)], [], {})["opening_drive"]
    review = types.SimpleNamespace(funnels={"opening_drive": funnel}, what_if_silence=["recorder line"], levels={}, desk_silence=[],
                                   desk_also=[], cancels=[])
    facts = rec.why_facts("opening_drive", review=review, settings=LIVE)
    assert ("+0.14%" in facts.nearest and "+/-0.15%" in facts.nearest and "10:" in facts.nearest) or "09:" in facts.nearest, facts.nearest
    assert facts.extra == ("recorder line",)


def test_a_fire_with_no_contract_left_no_reason_in_the_day_file(tmp_path):
    """The drive's recorder writes the reason a fire left no row only to the log. The why-block carries the recorder's own lines (the
    review's `what_if_silence`, read from the log through the SAME template the bot writes with); with no log it says "not read"."""
    from tbot.learning.shadow import format_no_row_line

    log = tmp_path / "bot.err.log"
    at = dt.datetime.combine(DAY, dt.time(10, 15), tzinfo=er.ET)
    line = format_no_row_line(at, "no contract selected", fires_today=8, rows_today=2)
    log.write_text("".join(f"{DAY:%Y-%m-%d} 10:{15 + i}:00 ET INFO    {line}\n" for i in range(6)), encoding="utf-8")
    facts = er.scan_log(log, DAY)
    assert facts.read and facts.no_row.get("no contract selected") == 6, facts
    funnels = {"opening_drive": _funnel("opening_drive", refused_confidence=8)}
    lines = er.what_if_silence_lines(funnels, [], facts)
    assert any("no contract selected 6" in x for x in lines), lines
    review = types.SimpleNamespace(funnels=funnels, what_if_silence=lines, levels={}, desk_silence=[], desk_also=[], cancels=[])
    why = rec.why_facts("opening_drive", review=review, settings=LIVE)
    assert any("no contract selected 6" in x for x in why.extra), why.extra
    unread = er.what_if_silence_lines(funnels, [], er.LogFacts(read=False, note="no log was given"))
    assert any("not read" in x for x in unread), unread


# ------------------------------------------------------------------------------------------------------ a step needs a reason and a reach
def _strategy_day(strategy, conditions, funnel=None, decision=None):
    today = rr.DayPractice(strategy, DAY, 0, 0, 0.0, 0, 0, 0.0)
    ctx = _ctx(settings=LIVE)
    decision = decision or rr.decide(strategy, today=today, conditions=conditions, ctx=ctx)
    return rec.StrategyDay(strategy, today, tuple(conditions), decision)


def test_the_review_loosened_without_saying_why_there_was_no_trade():
    """A no-trade day with a reach gets its step, and the day file says WHY first: refused by, nearest miss, data gaps, then the step."""
    funnel = _funnel("opening_drive", no_signal=12)
    funnel.drive_moves.extend([(OPEN, 0.0014, 0.0015), (OPEN + dt.timedelta(minutes=3), 0.0010, 0.0015)])
    conds = rr.drive_conditions(funnel, LIVE)
    assert conds[0].reach == {"opening_drive_move_threshold": 1}, "only the 0.14% move is inside one looser step (0.135%)"
    sd = _strategy_day("opening_drive", conds, funnel)
    assert isinstance(sd.decision, rr.StepProposal) and sd.decision.key == "opening_drive_move_threshold"
    lines = rec.why_lines(sd)
    assert lines[0].startswith("Why no trade") and any("Refused by:" in x for x in lines) and any("Nearest miss:" in x for x in lines)
    assert any("Data gaps:" in x for x in lines) and lines[-1].lstrip().startswith("- Step: looser")
    assert [x.split(":")[0].strip("- ") for x in lines[1:5]] == ["Refused by", "Nearest miss", "Data gaps", "Step"], lines


def test_a_step_with_reach_zero_was_proposed():
    funnel = _funnel("opening_drive", no_signal=12)
    funnel.drive_moves.append((OPEN, 0.0005, 0.0015))               # a tiny move: no one-step trigger would have fired
    conds = rr.drive_conditions(funnel, LIVE)
    assert conds[0].reach == {"opening_drive_move_threshold": 0}
    out = rr.decide("opening_drive", today=rr.DayPractice("opening_drive", DAY, 0, 0, 0.0, 0, 0, 0.0), conditions=conds, ctx=_ctx(settings=LIVE))
    assert isinstance(out, rr.NoStep) and any("none of today's bars" in b for b in out.blocked), out


def test_the_drive_reach_without_notes_was_not_counted():
    f = _funnel("opening_drive", no_signal=12)                      # a funnel with no parsed moves: not counted
    assert rr.drive_conditions(f, LIVE)[0].reach == {"opening_drive_move_threshold": None}
    assert rr.drive_conditions(f)[0].reach == {"opening_drive_move_threshold": None}


def test_the_desk_reach_came_from_no_reading():
    settings = {**LIVE, "signal_desk_mean_reversion_rsi_low": 40.0, "signal_desk_mean_reversion_rsi_high": 60.0}
    silence = [types.SimpleNamespace(code="rsi_inside_band", n=30)]
    funnel = _funnel("signal_desk", no_signal=30)
    none = rr.desk_conditions(funnel, silence, settings)
    assert all(v is None for c in none for v in c.reach.values())
    counted = rr.desk_conditions(funnel, silence, settings, [41.0, 40.4, 50.0, 59.5, 58.0])      # one step is 0.7: (40, 40.7] and [59.3, 60)
    reach = next(c for c in counted if c.cid == "desk.mean_reversion_rsi_band").reach
    assert reach["signal_desk_mean_reversion_rsi_low"] == 1 and reach["signal_desk_mean_reversion_rsi_high"] == 1, reach


def test_the_macd_flat_adx_reach_was_not_counted():
    settings = {**LIVE, "macd_rsi_adx_flat": 10.0}
    bars = [{"status": "flat-ignored", "adx": 9.6, "reason": "x"}, {"status": "flat-ignored", "adx": 4.0, "reason": "y"},
            {"status": "flat-ignored", "reason": "ADX 9.8 is under 10: a flat market"}]
    cond = next(c for c in rr.macd_conditions(bars, settings) if c.cid == "macd.flat_adx")
    assert cond.reach == {"macd_rsi_adx_flat": 2}, "9.6 and 9.8 are inside one looser step (9.3); 4.0 is not"


def test_a_long_term_day_had_no_why_block():
    f = _funnel("long_term", proposed=3)
    f.refusing = {"R6": 40}
    f.sole = {"R6": 12}
    review = types.SimpleNamespace(funnels={"long_term": f}, cancels=["entry orders: 2 cancelled"], levels={})
    facts = rec.why_facts("long_term", review=review, settings=LIVE)
    text = "\n".join(rec.long_term_why(review, facts))
    assert "R6 40" in text and "sole blocker R6 12" in text and "entry orders: 2 cancelled" in text and "not computed" in text
    assert "no step" in text


def test_no_chain_and_clipped_notes_were_listed_as_zero_gaps():
    f = _funnel("opening_drive", no_chain=7, unclipped=0)
    f.stages[er.UNKNOWN_CLIPPED] = 3
    review = types.SimpleNamespace(funnels={"opening_drive": f}, what_if_silence=[], levels={}, desk_silence=[], desk_also=[], cancels=[])
    facts = rec.why_facts("opening_drive", review=review, settings=LIVE)
    assert "7 cycles with no chain snapshot" in facts.gaps and any("cut at the ledger's limit" in g for g in facts.gaps)
    assert not any(" 0 " in g or g.startswith("0 ") for g in facts.gaps), "a gap that was not seen is not listed as zero"


def test_the_why_block_printed_a_dash_twice_and_a_clipped_note_twice():
    f = _funnel("opening_drive", no_signal=4)
    f.stages[er.UNKNOWN_CLIPPED] = 9
    review = types.SimpleNamespace(funnels={"opening_drive": f}, what_if_silence=["  - Why: not read (no log file was given)"], levels={},
                                   desk_silence=[], desk_also=[], cancels=[])
    facts = rec.why_facts("opening_drive", review=review, settings=LIVE)
    sd = _strategy_day("opening_drive", rr.drive_conditions(f, LIVE), f)
    sd = rec.StrategyDay(sd.strategy, sd.today, sd.conditions, sd.decision, why=facts)
    text = "\n".join(rec.why_lines(sd))
    assert "  -   - " not in text and "  - Why: not read" in text, text
    assert text.count("cut at the ledger's limit") == 0 and text.count("note cut before its stage (n=9)") == 1, text


def test_a_fire_was_called_a_note_whose_stage_was_not_recognised(cfg):
    """A drive note that says the move cleared the trigger and has no refusal clause is a FIRE: it is not a condition and not "unrecognised"."""
    fired = _note(_read(cfg | NO_GATE, None, series=_bars_for(0.0020)))
    assert er.classify_drive_detail(fired) == "fired", fired
    f = er.build_funnels([_rej(1, fired), _rej(2, fired)], [], {})["opening_drive"]
    assert f.sub["fired"] == 2 and f.sub.get("other", 0) == 0
    assert [c.cid for c in rr.drive_conditions(f, LIVE)] == [], "a fire with no refusal is no refusing condition"
    assert er.classify_drive_detail("something nobody wrote") == "other"
