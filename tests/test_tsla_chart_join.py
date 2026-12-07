"""The Tesla chart, the join of Part S (the server) and Part P1 (the page block) on the head `53eb019f` (7 Dec 2026, evening).

Part P1 was written and tested against a HAND payload (`tests/fixtures/tsla_chart_payload_hand_2026_12_07.json`); Part S writes the real one (the golden,
`tests/fixtures/tsla_chart_payload_2026_12_07.json`). The two were never run against each other. Every test here feeds the page block the SERVER's
payload and names the mistake that the join made: a key the block reads and the server does not write, or a key written in another shape.

The page tests run the page's own script in node (``tests/page_harness.run_page``).
"""
from __future__ import annotations

import copy
import datetime as dt
import re

from tests._tsla_chart_fixture import load_payload
from tests.page_harness import js, run_page


def golden() -> dict:
    return copy.deepcopy(load_payload())


def run(body: str, tmp_path, payload=None, tz: str = "Asia/Tokyo"):
    p = golden() if payload is None else payload
    return run_page(f"__responses={js({})};\nconst P={js(p)};\n{body}", tmp_path=tmp_path, tz=tz)


# ----------------------------------------------------------------------------- the server did not write what the block reads
def test_the_payload_had_no_cycle_at_or_cycle_seconds():
    """The block's redraw key reads `cycle_at` and its staleness rule reads `cycle_seconds`; the server wrote neither, so the key never changed with a cycle
    and "the bot's last cycle was N min ago" could never be said."""
    p = golden()
    assert p["cycle_at"] == p["tape_at"], "the cycle's clock is the tape's clock"
    assert p["cycle_seconds"] == 60.0
    assert p["cycle_age_s"] == p["tape_age_s"]


def test_the_payload_of_an_unavailable_chart_carried_cycle_keys_it_does_not_have():
    """`available: false` says why and nothing else: no cycle key, no session (unknown is absent, never zero)."""
    from tbot.paper_trading.web import tsla_chart_view as v

    out = v.tsla_chart_payload(type("V", (), {"minute_tape": None, "gate_inputs": None})(), dt.datetime(2026, 12, 7, 10, 0, tzinfo=dt.UTC), None)
    assert out["available"] is False and "cycle_at" not in out and out["why"]


def test_the_inputs_had_a_label_where_the_block_drew_a_number_and_no_d5a():
    """The head line read `inputs.d2` as a number (`tcNum`), and the server writes the label ("middle"); `d5a`, `r20` and `r20_median` were never written."""
    p = golden()
    i = p["inputs"]
    assert i["d2"] in ("low", "middle", "high") and i["d5a"] in ("narrow", "normal", "wide", "unknown")
    assert "r20" in i and "r20_median" in i and isinstance(i["d5a_dates"], list)


def test_a_head_line_drew_the_d2_label_as_a_dash(tmp_path):
    out = run("""__out={line:tcHeadLines(P)};""", tmp_path)
    assert f"D2 {golden()['inputs']['d2']}" in out["line"], out["line"]
    assert "D2 —" not in out["line"], "the label was read as a number and drawn as a dash"
    assert f"D5a {golden()['inputs']['d5a']}" in out["line"], out["line"]


def test_the_head_line_drew_a_number_where_the_label_was_unknown(tmp_path):
    p = golden()
    p["inputs"]["d2"] = None
    p["inputs"]["d5a"] = None
    out = run("""__out={line:tcHeadLines(P)};""", tmp_path, p)
    assert "D2 unknown" in out["line"] and "D5a unknown" in out["line"], out["line"]
    assert "NaN" not in out["line"] and "null" not in out["line"]


def test_a_gate_mark_t_that_was_an_iso_stamp_placed_the_tick_at_the_cycle(tmp_path):
    """Part S writes the bar END a gate decision judged as an ISO instant (`2026-11-24T09:39:00-05:00`); the block read only `HH:MM`, found no match and put
    every tick at its cycle, up to a minute late, on the wrong candle."""
    p = golden()
    mark = p["gate"]["marks"][0]
    assert re.match(r"\d{4}-\d\d-\d\dT09:39:00-05:00", mark["t"]) and mark["at"] > mark["t"]
    out = run("""
const m=P.gate.marks[0], ms=tcMarkMs(m,P.session);
const hhmm=Object.assign({},m,{t:"09:39"});
__out={got:ms,want:Date.parse("2026-11-24T09:39:00-05:00"),atCycle:Date.parse(m.at),hhmm:tcMarkMs(hhmm,P.session),none:tcMarkMs(Object.assign({},m,{t:null}),P.session),
  junk:tcMarkMs(Object.assign({},m,{t:"later"}),P.session)};""", tmp_path, p)
    assert out["got"] == out["want"] != out["atCycle"], out
    assert out["hhmm"] == out["want"], "an HH:MM text must still place the tick"
    assert out["none"] == out["atCycle"] and out["junk"] == out["atCycle"], "no usable t: the tick is at its cycle"


def test_the_gate_ticks_sat_on_the_candle_the_gate_judged(tmp_path):
    """On the golden, every gate decision's tick is on the candle whose END is its `t` (1 minute), not on the cycle's candle."""
    out = run("""
const geo=tcGeo(false), xf=tcXFn(P.session,geo);
const html=tcSectionHtml(P,{tf:"1"});
const ticks=[...html.matchAll(/<rect class="tc-g tc-g-([a-z]+)" x="([\\d.]+)"/g)].map(m=>({kind:m[1],x:Number(m[2])+1}));
const iso=P.gate.marks.filter(m=>typeof m.t==="string");
const want=iso.map(m=>chR(xf(Date.parse(m.t)))), wrong=iso.map(m=>chR(xf(Math.floor(Date.parse(m.at)/60000)*60000)));
__out={ticks,want,wrong};""", tmp_path)
    xs = [round(t["x"], 2) for t in out["ticks"]]
    for w in out["want"]:
        assert round(w, 2) in xs, (w, xs)
    assert len(xs) == len({m["t"] for m in golden()["gate"]["marks"]}), "one tick for each judged bar"


def test_a_rule_record_was_drawn_as_object_object(tmp_path):
    """`fills.marks[].rule` is the record the gate stored on the buy (a table with the readings of every timeframe); the block printed it as a string."""
    p = golden()
    p["fills"]["marks"][0]["rule"] = {
        "version": "F2-v1", "passed": True, "reason": "candidate", "side": "call", "move": 0.0031,
        "readings": [{"k": 1, "bar_end": "2026-11-24T10:11:00-05:00", "close": 384.9, "vwap": 384.1, "macd_hist": 0.1234, "rsi": 61.24,
                      "above_open": True, "above_vwap": True, "macd": True, "rsi_ok": True},
                     {"k": 5, "bar_end": "2026-11-24T10:10:00-05:00", "close": 384.7, "vwap": 384.1, "macd_hist": 0.0456, "rsi": 58.0,
                      "above_open": True, "above_vwap": True, "macd": True, "rsi_ok": True}]}
    out = run("""
const geo=tcGeo(false), xf=tcXFn(P.session,geo), tfo=P.timeframes["5"];
const sy=chScaleY(chDomain(380,390,{pad:true,ticks:4}),14,254);
__out={html:tcFillMarks(P,tfo,5,xf,sy)};""", tmp_path, p)
    assert "[object Object]" not in out["html"], "the rule record was drawn as [object Object]"
    assert "F2 readings" in out["html"] and "1m" in out["html"] and "0.123" in out["html"] and "61.2" in out["html"], out["html"][:600]


def test_a_rule_record_with_a_hostile_string_reached_the_title_as_markup(tmp_path):
    p = golden()
    p["fills"]["marks"][0]["rule"] = {"readings": [{"k": "<img src=x onerror=alert(1)>", "macd_hist": 0.1, "rsi": 50}], "reason": "<img src=x onerror=alert(2)>"}
    out = run("""
const geo=tcGeo(false), xf=tcXFn(P.session,geo), sy=chScaleY(chDomain(380,390,{pad:true,ticks:4}),14,254);
__out={html:tcFillMarks(P,P.timeframes["5"],5,xf,sy)};""", tmp_path, p)
    assert "<img" not in out["html"], "a string of the rule record reached the page as markup"


def test_the_redraw_key_was_the_same_for_two_cycles(tmp_path):
    """Two cycles with the same newest bar differ in the gate's ticks and the fills; the key must tell them apart."""
    out = run("""
const a=JSON.parse(JSON.stringify(P)), b=JSON.parse(JSON.stringify(P));
b.cycle_at="2026-11-24T10:16:21-05:00";
__out={same:tcRedrawKey(a,"5c",false)===tcRedrawKey(P,"5c",false),differs:tcRedrawKey(a,"5c",false)!==tcRedrawKey(b,"5c",false),
 tf:tcRedrawKey(a,"15",false)!==tcRedrawKey(a,"5",false)};""", tmp_path)
    assert out["same"] and out["differs"] and out["tf"], out


def test_a_cycle_that_was_long_ago_was_not_said_to_be_stale(tmp_path):
    """With `cycle_seconds` missing the block could not say "the bot's last cycle was N min ago". On the server's payload it must."""
    p = golden()
    p["cycle_age_s"] = 420.0
    out = run("""__out={st:tcStale(P,Date.now()),line:tcSectionLine(P)};""", tmp_path, p)
    assert out["st"]["stale"] is True and "7 min ago" in out["st"]["why"], out
    assert out["line"]["cls"] == "warn"


def test_the_pass_prefix_of_the_chart_differed_from_the_blockers_pass_prefix():
    """The panel `Why no trade right now` and the chart both read the gate's note; they must agree on what a pass is."""
    from tbot.paper_trading.compute.long_term_entry_gate import NOTE_PREFIX
    from tbot.paper_trading.web import tsla_chart_view as v
    from tbot.web import api

    assert "long_term: " + NOTE_PREFIX + "passed" == api.F2_PASS_PREFIX
    note = "long_term: " + NOTE_PREFIX + "passed (t 10:12 call, move +0.31%, D2 middle)"
    got = v.parse_gate_note(note)
    assert got is not None and got.reason == "passed" and got.t_text == "10:12" and got.side == "call"
    assert v.gate_code_info("passed")[0] == "pass" and v.gate_code_info("candidate")[0] == "pass"
    assert api.F2_GATE_CODE == "LONG_TERM_F2_GATE"


def test_the_gate_kinds_the_server_writes_were_not_the_kinds_the_block_draws():
    """Every kind `gate_code_info` can return must be one the block maps to a colour class (pass, fault, data/unknown, anything else is grey)."""
    from tbot.paper_trading.web import tsla_chart_view as v

    mapped = {"pass", "fault", "data", "unknown"}
    grey = set(v.GATE_KINDS) - mapped
    assert grey == {"check", "calm", "no_side", "window", "bought", "mismatch"}, "a new kind needs a decision about its colour"
