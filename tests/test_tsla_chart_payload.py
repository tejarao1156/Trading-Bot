"""The payload of the Tesla chart (Part S, 7 Dec 2026): ``tsla_chart_view`` builds one JSON-safe dict from the published tape, the gate's inputs and the ledger.

The view is pure but for ONE function that reads the ledger (``read_chart_ledger``, SELECT only). It reuses the F2 rule's own code for every number. Each test is
named after the mistake it prevents. Tapes are the bot's own recorded bars (``tests/fixtures/multi_tf``); the ledger is a real-schema ledger in a temporary folder.
Nothing reads the live folder.
"""
from __future__ import annotations

import ast
import datetime as dt
import json
import re
from pathlib import Path

import pytest

from tbot.data.bars import Bar
from tbot.market_calendar import ET, session_for
from tbot.paper_trading.compute import long_term_entry_gate as gate
from tbot.paper_trading.compute import multi_tf_rule as rule
from tests import _long_term_f2_gate_support as gsup
from tests import _multi_tf_support as H
from tests._daily_invariants_support import OCC_A, lot, stop_order
from tests._tsla_chart_support import (
    DAY,
    GOLDEN,
    HALF,
    HOLE_DAY,
    at,
    cycle_view,
    ledger,
    minute_tape,
    read_only,
    runtime,
    view_mod,
    world,
)

ROOT = Path(__file__).resolve().parents[1]
VIEW_PATH = ROOT / "src" / "tbot" / "paper_trading" / "web" / "tsla_chart_view.py"
MIN = dt.timedelta(minutes=1)
KS = (1, 5, 10, 15, 30)
NOW_OFFSET = dt.timedelta(seconds=25)


def core_of(view, reads=None, **kw):
    return view_mod().chart_core(view, reads, **kw)


def payload_of(view, fin, reads=None, **kw):
    return view_mod().tsla_chart_payload(view, fin + NOW_OFFSET, reads, **kw)


def _json_safe(obj):
    json.dumps(obj, allow_nan=False)


# --------------------------------------------------------------------------------------------------- the bars
def test_the_chart_drew_a_forming_bar():
    """A bar whose end is after the tape's cycle clock is not served (the bot's tape holds final bars only, and the chart does not trust that alone)."""
    s = session_for(DAY)
    forming = Bar(ts=at(DAY, "10:15") + dt.timedelta(seconds=5), open=400.0, high=401.0, low=399.0, close=400.5, volume=5.0)
    view, _tape, _inp, fin = world(DAY, "10:15", extra_after=[forming])
    core = core_of(view)
    assert core["available"] is True
    assert dt.datetime.fromisoformat(core["newest_bar_end"]) <= fin
    for k in KS:
        ends = core["timeframes"][str(k)]["end"]
        assert ends and dt.datetime.fromisoformat(ends[-1]) <= fin, k
    assert core["session"]["open"] == s.open.isoformat()


def test_the_chart_read_other_minutes_than_the_gate():
    """A spy on ``rule.evaluate`` inside a REAL ``entry_gate_verdict``: the chart's today bars equal the gate's, on a tape with pre-market, overnight and yesterday bars
    in it."""
    prev = max(d for d in H.days() if d < DAY)
    pre = [Bar(ts=at(DAY, "08:00") + i * MIN, open=399.0, high=399.5, low=398.5, close=399.2, volume=10.0) for i in range(60)]
    yesterday = list(gsup.cycle_at(prev, at(prev, "16:00")).bars)
    view, tape, _inp, fin = world(DAY, "10:15", extra_before=[*yesterday, *pre])
    seen: list[list[Bar]] = []
    real = rule.evaluate

    def spy(today, *a, **k):
        seen.append(list(today))
        return real(today, *a, **k)

    rule.evaluate = spy
    try:
        rt, _ = runtime(DAY)
        gate.entry_gate_verdict({"long_term_entry_gate": "multi_tf"}, rt, bar_mode="on", series=gsup.series_of(tape.bars), at=fin, direction="down",
                                fires_today=lambda: 0)
        core_of(view)
    finally:
        rule.evaluate = real
    assert len(seen) == 2, "the gate and the chart each call the rule once"
    gate_today, chart_today = seen
    assert chart_today == gate_today and chart_today
    assert all(b.ts.astimezone(ET).date() == DAY and b.is_regular_session for b in chart_today)


def test_the_chart_used_another_prior_set_than_the_gate():
    """An identity check (``is``): the series, the checks and the verdict are all given the very tuple the gate's inputs hold, so the rule's memo of the prior sessions is hit
    (a second tuple would be a second set of sessions)."""
    view, _tape, inp, _fin = world(DAY, "10:15")
    got: dict[str, list] = {"series": [], "evaluate": [], "readings": []}
    real = (rule.timeframe_series, rule.evaluate, rule.timeframe_readings)

    def mk(name, fn, pos):
        def spy(*a, **k):
            got[name].append(a[pos])
            return fn(*a, **k)
        return spy

    rule.timeframe_series, rule.evaluate, rule.timeframe_readings = (mk("series", real[0], 1), mk("evaluate", real[1], 1), mk("readings", real[2], 1))
    try:
        core_of(view)
    finally:
        rule.timeframe_series, rule.evaluate, rule.timeframe_readings = real
    for name in got:
        assert got[name], name
        assert all(p is inp.prior for p in got[name]), name


def test_indicators_were_drawn_without_the_rules_inputs():
    """The gate's inputs are not prepared (or are for another date): the price is still served, every indicator is None with the reason, and the verdict says so. An
    indicator computed over today's closes alone would be a number the rule never reads."""
    view, tape, _inp, _fin = world(DAY, "10:15", with_inputs=False)
    core = core_of(view, long_term_enabled=False)
    assert core["available"] is True and core["inputs"]["available"] is False
    assert "long_term is off" in core["inputs"]["why"]
    for k in KS:
        t = core["timeframes"][str(k)]
        assert t["end"] and all(v is not None for v in t["c"])
        assert all(x is None for key in ("macd", "signal", "hist", "rsi") for x in t[key]), k
        assert t["now"]["hist"] is None and t["now"]["rsi"] is None and t["warmup"] is None
        assert t["available"] is False and t["why"]
    assert core["verdict_now"]["kind"] == "data" and core["verdict_now"]["reason"] == "inputs_unavailable"
    other = runtime(H.days()[-3])[1]                          # prepared for another date
    other_core = core_of(cycle_view(tape, other))
    assert other_core["inputs"]["available"] is False and "not for" in other_core["inputs"]["why"]
    assert all(x is None for x in other_core["timeframes"]["5"]["hist"])


def test_the_gate_mode_and_the_switch_were_named_in_the_reason():
    view, _tape, _inp, _fin = world(DAY, "10:15", with_inputs=False)
    assert "legacy_1m" in core_of(view, gate_mode="legacy_1m")["inputs"]["why"]
    assert "09:30" in core_of(view)["inputs"]["why"]


def test_an_unknown_indicator_was_drawn_as_zero():
    """A short history (the warm-up): the arrays carry None, ``warmup`` says how many closes there were against how many are needed, and no 0.0 stands in for a number."""
    _view, tape, inp, _fin = world(DAY, "10:15")
    short = type(inp)(inp.day, inp.prior[-3:], inp.d2, inp.info)             # three prior sessions only
    core = core_of(cycle_view(tape, short))
    t = core["timeframes"]["30"]
    assert t["hist"][-1] is None and t["rsi"][-1] is None
    assert t["warmup"] == {"have": t["warmup"]["have"], "need": 181} and 0 < t["warmup"]["have"] < 181
    assert "warm-up" in t["why"] and str(t["warmup"]["have"]) in t["why"]
    assert not any(x == 0.0 for key in ("macd", "signal", "hist", "rsi") for x in t[key] if x is not None)
    _json_safe(core)


def test_the_chart_indicators_differ_from_the_rules_readings_in_the_payload():
    """The ``now`` row of every timeframe equals ``timeframe_readings`` (the rule's own newest closed bar) exactly."""
    view, tape, inp, fin = world(DAY, "11:20")
    core = core_of(view)
    s = session_for(DAY)
    reads = rule.timeframe_readings(list(tape.bars), inp.prior, s.open, s.close, fin, 0, ks=KS)
    for rd in reads:
        now = core["timeframes"][str(rd.k)]["now"]
        assert now["end"] == rd.bar_end.isoformat()
        assert (now["close"], now["vwap"], now["hist"], now["rsi"]) == (rd.close, rd.vwap, rd.macd_hist, rd.rsi), rd.k


def _tape_with_a_hole(day, hhmm, first, last):
    """The recorded tape with the minutes from ``first`` up to (not including) ``last`` removed (an interior hole: later bars exist)."""
    tape = minute_tape(day, at(day, hhmm) + dt.timedelta(seconds=20))
    lo, hi = at(day, first), at(day, last)
    keep = tuple(b for b in tape.bars if not (lo <= b.ts < hi))
    assert len(keep) == len(tape.bars) - int((hi - lo).total_seconds() // 60)
    return view_mod().MinuteTape(at=tape.at, bars=keep, reason=None, mode="on")


def test_a_filled_minute_was_drawn_as_a_real_bar():
    """A tape with ten minutes missing in the middle (10:41 to 10:50): the buckets over the hole say how many minutes were filled, and the series flags them."""
    tape = _tape_with_a_hole(DAY, "11:20", "10:41", "10:51")
    core = core_of(cycle_view(tape, runtime(DAY)[1]))
    five = core["timeframes"]["5"]
    assert sum(five["filled"]) == 10 and max(five["filled"]) <= 5
    assert len(five["rule_had_bar"]) == len(five["end"]) == len(five["filled"])
    assert any(f == 5 for f in five["filled"]), "a bucket entirely over the hole must say all five minutes were filled"
    assert sum(core["timeframes"]["1"]["filled"]) == 10


# --------------------------------------------------------------------------------------------------- the day, the clock, the unknowns
def test_the_chart_read_the_utc_date_in_the_evening():
    """The cycle clock is 20:30 ET: the UTC date is already the next day. The session is the bars' own Eastern date, the inputs match, and the indicators are drawn."""
    fin = at(DAY, "20:30")
    tape = minute_tape(DAY, at(DAY, "16:00") + MIN)
    tape = view_mod().MinuteTape(at=fin, bars=tape.bars, reason=None, mode="on")
    inp = runtime(DAY)[1]
    core = core_of(cycle_view(tape, inp))
    assert fin.astimezone(dt.UTC).date() == DAY + dt.timedelta(days=1)
    assert core["session"]["date"] == DAY.isoformat() and core["session"]["in_session"] is False
    assert core["timeframes"]["5"]["end"] and core["inputs"]["available"] is True
    assert core["timeframes"]["5"]["hist"][-1] is not None


def test_a_half_day_chart_ran_to_1600():
    """27 Nov 2026 closed at 13:00: the session, the F2 window and the last bucket end by the exchange calendar's own close, never a typed 16:00."""
    fin = at(HALF, "12:59") + dt.timedelta(seconds=20)
    tape = minute_tape(HALF, fin)
    core = core_of(cycle_view(tape, runtime(HALF)[1]))
    assert core["session"]["close"] == at(HALF, "13:00").isoformat()
    assert core["window"] == {"from": at(HALF, "09:50").isoformat(), "to": at(HALF, "12:30").isoformat()}
    assert dt.datetime.fromisoformat(core["timeframes"]["30"]["end"][-1]) <= at(HALF, "13:00")
    assert max(dt.datetime.fromisoformat(e) for e in core["timeframes"]["1"]["end"]) <= at(HALF, "13:00")


def test_a_timestamp_was_drawn_in_utc():
    """Every instant in the payload carries the Eastern offset (December: -05:00)."""
    view, _tape, _inp, fin = world(DAY, "10:15")
    out = payload_of(view, fin)
    texts = [out["tape_at"], out["newest_bar_end"], out["session"]["open"], out["session"]["close"], out["window"]["from"], out["window"]["to"],
             *out["timeframes"]["5"]["end"]]
    assert all(t.endswith("-05:00") for t in texts), [t for t in texts if not t.endswith("-05:00")]


def test_the_10_and_30_minute_views_were_called_part_of_the_rule():
    view, _tape, _inp, _fin = world(DAY, "10:15")
    tf = core_of(view)["timeframes"]
    assert {k: tf[k]["in_rule"] for k in tf} == {"1": True, "5": True, "10": False, "15": True, "30": False}
    assert tf["10"]["now"]["checks"] is None and tf["30"]["now"]["checks"] is None


def test_the_box_checks_were_derived_again_and_not_read_from_the_rule():
    """The four checks of 1, 5 and 15 minutes come from ``timeframe_readings(..., side, ks=DISPLAY_TIMEFRAMES)``: a spy proves the call and its arguments, and the
    served checks equal what it returned. With no side there are no checks."""
    view, _tape, _inp, _fin = world(DAY, "11:20")
    calls = []
    real = rule.timeframe_readings

    def spy(*a, **k):
        calls.append((a, k))
        return real(*a, **k)

    rule.timeframe_readings = spy
    try:
        core = core_of(view)
    finally:
        rule.timeframe_readings = real
    assert len(calls) == 1
    (args, kw) = calls[0]
    ks = kw.get("ks", args[6] if len(args) > 6 else None)
    assert tuple(ks) == rule.DISPLAY_TIMEFRAMES
    side = args[5]
    assert side == {"call": 1, "put": -1, None: 0}[core["a_signal"]["side"]]
    reads = real(*args, **kw)
    for rd in reads:
        got = core["timeframes"][str(rd.k)]["now"]["checks"]
        if rd.k in rule.RULE_TIMEFRAMES and args[5] != 0:
            assert got == {"above_open": rd.above_open, "above_vwap": rd.above_vwap, "macd": rd.macd, "rsi_ok": rd.rsi_ok}, rd.k
        else:
            assert got is None


def test_the_change_since_the_last_bar_was_computed_on_the_page_or_wrongly():
    """``prev`` is the previous bar of the same timeframe and ``change`` its difference, both served; the first bar has none."""
    view, _tape, _inp, _fin = world(DAY, "11:20")
    t = core_of(view)["timeframes"]["5"]
    now, prev, change = t["now"], t["now"]["prev"], t["now"]["change"]
    assert prev["end"] == t["end"][-2] and prev["hist"] == t["hist"][-2] and prev["rsi"] == t["rsi"][-2]
    assert change["hist"] == pytest.approx(now["hist"] - prev["hist"]) and change["rsi"] == pytest.approx(now["rsi"] - prev["rsi"])


def test_an_unknown_value_changed_by_a_number():
    """No change is served when either value is unknown (warm-up), and the other fields stay."""
    _view, tape, inp, _fin = world(DAY, "10:15")
    short = type(inp)(inp.day, inp.prior[-3:], inp.d2, inp.info)
    t = core_of(cycle_view(tape, short))["timeframes"]["30"]
    assert t["now"]["change"] is None or t["now"]["change"] == {"hist": None, "rsi": None}


def test_a_stale_chart_was_drawn_as_current():
    """In session, a newest bar older than the rule's own 120 s (or a cycle older than three) is STALE with the reason; out of session it is not stale, and the age is
    computed from the clock of the request, never frozen in a cached core."""
    view, _tape, _inp, fin = world(DAY, "10:15")
    core = core_of(view)
    fresh = view_mod().tsla_chart_payload(view, fin + dt.timedelta(seconds=30), None, core=core)
    assert fresh["stale"] is False and fresh["stale_why"] is None and fresh["session"]["in_session"] is True
    late = view_mod().tsla_chart_payload(view, fin + dt.timedelta(seconds=300), None, core=core)
    assert late["stale"] is True and "120" in late["stale_why"] and late["newest_bar_age_s"] > 120
    assert late["cycle_age_s"] > 180 and late["tape_age_s"] == late["cycle_age_s"]
    closed = view_mod().tsla_chart_payload(view, at(DAY, "17:30"), None, core=core)
    assert closed["session"]["in_session"] is False and closed["stale"] is False


def test_a_cached_core_was_computed_again():
    """Two payloads from one core call the rule once: the heavy part is computed per published view, only the ages per request."""
    view, _tape, _inp, fin = world(DAY, "10:15")
    n = {"series": 0}
    real = rule.timeframe_series

    def spy(*a, **k):
        n["series"] += 1
        return real(*a, **k)

    rule.timeframe_series = spy
    try:
        core = core_of(view)
        first = n["series"]
        view_mod().tsla_chart_payload(view, fin + NOW_OFFSET, None, core=core)
        view_mod().tsla_chart_payload(view, fin + 2 * NOW_OFFSET, None, core=core)
    finally:
        rule.timeframe_series = real
    assert first == 5 and n["series"] == 5


def test_the_payload_raised_instead_of_saying_why():
    """No tape, a tape with no bars, a tape of the wrong type, a closed day: ``available: false`` with a reason; never an exception."""
    m = view_mod()
    empty = cycle_view(None, None)
    out = m.tsla_chart_payload(empty, at(DAY, "10:15"), None)
    assert out["available"] is False and out["why"]
    no_bars = cycle_view(m.MinuteTape(at=at(DAY, "10:15"), bars=(), reason="the Webull bars could not be read (RuntimeError)", mode="on"), None)
    out = m.tsla_chart_payload(no_bars, at(DAY, "10:15"), None)
    assert out["available"] is False and "could not be read" in out["why"]
    for junk in ("a string", 42, object(), types_with_bars()):
        out = m.tsla_chart_payload(cycle_view(junk, None), at(DAY, "10:15"), None)
        assert out["available"] is False and out["why"]
    _json_safe(out)


def types_with_bars():
    class T:
        at = "not a time"
        bars = ("x", None)
        reason = None
        mode = "on"
    return T()


def test_a_naive_cycle_clock_was_read_as_a_zone():
    m = view_mod()
    bars = tuple(minute_tape(DAY, at(DAY, "10:15")).bars)
    naive = m.MinuteTape(at=dt.datetime(2026, 11, 24, 10, 15), bars=bars, reason=None, mode="on")
    out = m.tsla_chart_payload(cycle_view(naive, None), at(DAY, "10:16"), None)
    assert out["available"] is False and "time zone" in out["why"]


def test_the_payload_was_not_json_safe():
    view, _tape, _inp, fin = world(DAY, "11:20")
    _json_safe(payload_of(view, fin))
    holes = minute_tape(HOLE_DAY, at(HOLE_DAY, "15:58") + dt.timedelta(seconds=20))
    _json_safe(payload_of(cycle_view(holes, runtime(HOLE_DAY)[1]), at(HOLE_DAY, "15:58")))


def test_the_trigger_lines_and_the_window_were_typed():
    """The trigger prices are the rule's own threshold on the 09:30 open; the window is 09:50 to the close minus 30 minutes from the calendar."""
    view, tape, _inp, fin = world(DAY, "10:15")
    core = core_of(view)
    a = rule.a_signal(list(tape.bars), session_for(DAY).open, fin)
    open_px = core["open_px"]
    assert open_px == a.open_px == next(b.open for b in tape.bars if b.ts == at(DAY, "09:30"))
    assert core["trigger_up"] == pytest.approx(open_px * (1 + rule.MOVE_THRESHOLD)) and core["trigger_down"] == pytest.approx(open_px * (1 - rule.MOVE_THRESHOLD))
    assert core["window"] == {"from": at(DAY, "09:50").isoformat(), "to": at(DAY, "15:30").isoformat()}
    assert core["a_signal"] == {"side": {1: "call", -1: "put", 0: None}[a.side], "move": a.move, "t": a.t.isoformat()}


def test_the_verdict_now_was_a_second_rule():
    """``verdict_now`` is what ``rule.evaluate`` says with the same arguments the gate uses; its words come from the closed table."""
    view, tape, inp, fin = world(DAY, "11:20")
    core = core_of(view)
    s = session_for(DAY)
    v = rule.evaluate(list(tape.bars), inp.prior, s.open, s.close, fin, inp.d2.label)
    vn = core["verdict_now"]
    assert vn["reason"] == v.reason and vn["side"] == v.side_name and vn["words"]
    assert core["inputs"]["d2"] == inp.d2.label and core["inputs"]["indicator_dates"] == [d.isoformat() for d in v.indicator_dates]


def test_the_chart_series_disagreed_with_the_gap_max_series_on_a_clean_tape():
    """On a tape with no hole and every bar final at its end, the chart's rows equal ``gap_max_shadow.HistSeries`` points (histogram, RSI, close). On a tape with a hole the
    two differ ON PURPOSE: the practice copy says unknown where the chart says filled."""
    from tbot.research import gap_max_shadow as gm

    s = session_for(DAY)
    fin = at(DAY, "11:00") + dt.timedelta(seconds=20)
    inp = runtime(DAY)[1]
    bars = gsup.cycle_at(DAY, fin).bars
    finals = [gm.FinalBar(b, b.ts + MIN) for b in bars]            # an idealised cycle: every bar final at its own end
    for k in (5, 15):
        sr = rule.timeframe_series(list(bars), inp.prior, s.open, s.close, fin, k)
        hist = gm.HistSeries.build(finals, inp.prior, s.open, s.close, k)
        compared = 0
        for j, end in enumerate(sr.end):
            p = hist.by_end(end)
            assert p is not None and p.bar_end == end
            assert (p.hist, p.rsi, p.close) == (sr.hist[j], sr.rsi[j], sr.c[j]), (k, j)
            compared += 1
        assert compared >= 4
    holey = _tape_with_a_hole(DAY, "11:00", "10:21", "10:31")
    sr = rule.timeframe_series(list(holey.bars), inp.prior, s.open, s.close, fin, 5)
    assert sum(sr.filled) == 10 and all(v is not None for v in sr.c)
    p = gm.HistSeries.build([gm.FinalBar(b, b.ts + MIN) for b in holey.bars], inp.prior, s.open, s.close, 5).by_end(at(DAY, "10:30"))
    assert p is not None and p.hist is None, "the practice copy says unknown over a hole, where the chart says filled"


def test_the_golden_payload_moved():
    """The payload for a fixed recorded input equals the golden file field for field (builder B of the page block runs its tests on this file). Regenerate with
    ``python -m tests._tsla_chart_golden`` after a reviewed change."""
    from tests._tsla_chart_golden import golden_payload

    got = json.loads(json.dumps(golden_payload()))
    want = json.loads(GOLDEN.read_text())
    assert got == want


# --------------------------------------------------------------------------------------------------- the gate's notes
def _note(reason, t="10:31", side="put", extra=""):
    return f"long_term: F2 gate: {reason} (t {t} {side}, move -1.14%, 1m x:above_vwap, 5m ok, D2 high, D5a wide r20 3.75% median 2.35%, bar age 39s{extra})"


def test_a_gate_note_was_misread():
    """A round trip over the notes the REAL producer writes: the parser reads the reason, the bar time and the side back; a pass is a pass."""
    m = view_mod()
    n = m.parse_gate_note(_note("tf1_fail:above_vwap"))
    assert (n.reason, n.t_text, n.side, n.fault) == ("tf1_fail:above_vwap", "10:31", "put", False)
    assert m.parse_gate_note(_note("no_a_signal", side="no side")).side is None
    p = m.parse_gate_note("long_term: F2 gate: passed (passing cycle 1 of the day, first at 10:15; t 10:15 call, move +1.10%, 1m ok, 5m ok, 15m ok, D2 middle, bar age 20s)")
    assert (p.reason, p.t_text, p.side) == ("passed", "10:15", "call")
    bare = m.parse_gate_note("long_term: F2 gate: bars_off (the Webull bar book is 'shadow', not 'on')")
    assert bare.reason == "bars_off" and bare.t_text is None and bare.side is None
    assert m.parse_gate_note("long_term: proposed TSLA...") is None and m.parse_gate_note("") is None and m.parse_gate_note(None) is None


def test_a_gate_note_the_producer_writes_was_not_parsed_back():
    """Through the real ``entry_gate_verdict``: every reason it gives in a run over a recorded day parses back to the same reason, and the pass carries its side."""
    m = view_mod()
    rt, _ = runtime(DAY)
    s = session_for(DAY)
    seen = {}
    for hhmm in ("09:40", "09:55", "10:15", "12:00", "15:35"):
        fin = at(DAY, hhmm) + dt.timedelta(seconds=20)
        tape = gsup.cycle_at(DAY, fin)
        for direction in ("up", "down"):
            d = gate.entry_gate_verdict({"long_term_entry_gate": "multi_tf"}, rt, bar_mode="on", series=tape, at=fin, direction=direction, fires_today=lambda: 0)
            if d is not None and d.note:
                n = m.parse_gate_note("long_term: " + d.note)
                assert n is not None and n.reason == ("passed" if d.buy else d.reason), (d.reason, d.note)
                seen[d.reason] = n
    d = gate.entry_gate_verdict({"long_term_entry_gate": "multi_tf"}, rt, bar_mode="shadow", series=gsup.cycle_at(DAY, at(DAY, "10:15")), at=at(DAY, "10:15"),
                                direction="up", fires_today=lambda: 0)
    assert m.parse_gate_note("long_term: " + d.note).reason == "bars_off"
    assert len(seen) >= 2
    assert s


def _codes_the_gate_can_write():
    tree = ast.parse(Path(gate.__file__).read_text())
    codes = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = getattr(node.func, "id", getattr(node.func, "attr", ""))
            if name == "GateDecision" and len(node.args) >= 2 and isinstance(node.args[1], ast.Constant) and isinstance(node.args[1].value, str):
                codes.add(node.args[1].value)
            if name == "_note" and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                codes.add(node.args[0].value)
    return codes


def test_a_gate_code_had_no_kind_or_words():
    """Every code the gate and the rule can write has a kind and plain words in the closed table: the fixed reasons, the gate's own, every ``tf<k>_fail:<check>`` and the
    passes; a fault is a fault. A code the table does not know is ``unknown`` with its text, never a guess."""
    m = view_mod()
    codes = set(rule.REASONS_FIXED) | _codes_the_gate_can_write() | {"passed", "candidate"}
    codes |= {f"tf{k}_fail:{c}" for k in rule.RULE_TIMEFRAMES for c in (*rule.CHECKS, "no_bar")}
    assert {"bars_off", "inputs_stale", "side_mismatch", "already_bought_today", "d2_low", "stale_bar"} <= codes
    for code in sorted(codes):
        kind, words = m.gate_code_info(code)
        assert kind in m.GATE_KINDS and kind != "unknown" and words, code
    assert m.gate_code_info("fault:ValueError")[0] == "fault"
    kind, words = m.gate_code_info("a_new_reason")
    assert kind == "unknown" and "a_new_reason" in words


def test_the_gate_kinds_were_the_wrong_ones():
    m = view_mod()
    assert m.gate_code_info("passed")[0] == m.gate_code_info("candidate")[0] == "pass"
    assert m.gate_code_info("tf5_fail:macd")[0] == "check" and m.gate_code_info("tf1_fail:no_bar")[0] == "data"
    assert m.gate_code_info("d2_low")[0] == m.gate_code_info("d5a_narrow")[0] == "calm"
    assert m.gate_code_info("no_a_signal")[0] == "no_side"
    assert m.gate_code_info("before_0950")[0] == m.gate_code_info("after_cut")[0] == "window"
    assert m.gate_code_info("already_bought_today")[0] == "bought"
    for code in ("stale_bar", "d2_unknown", "d5a_unknown", "inputs_stale", "bars_off", "bars_unusable", "inputs_not_wired", "today_unusable", "no_0930_bar"):
        assert m.gate_code_info(code)[0] == "data", code


def test_the_gate_parser_used_another_prefix_than_the_gate():
    """The parser's prefixes ARE the gate's (imported, not typed), and the module holds no string literal of its own for them."""
    m = view_mod()
    assert m.NOTE_PREFIX is gate.NOTE_PREFIX and m.FAILED_PREFIX is gate.FAILED_PREFIX
    src = VIEW_PATH.read_text()
    literals = [n.value for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
    assert not any(v.startswith("F2 gate: ") or v.startswith("F2 GATE FAILED") for v in literals)
    notes = [_note("tf5_fail:rsi"), _note("d5a_narrow"), "long_term: " + gate.NOTE_PREFIX + "inputs_stale (the prepared inputs are not for today's date)"]
    assert [m.parse_gate_note(n).reason for n in notes] == ["tf5_fail:rsi", "d5a_narrow", "inputs_stale"]


def test_a_gate_fault_was_drawn_as_a_refusal(tmp_path):
    """A ``STAGE_ERROR`` row whose detail starts ``long_term: F2 GATE FAILED`` is a FAULT mark (never a check or a refusal); another stage's error row is not read."""
    from tests.eod_review_fixture import add_rejection

    conn, path = ledger(tmp_path)
    add_rejection(conn, at=at(DAY, "10:20"), code="STAGE_ERROR", detail="long_term: F2 GATE FAILED: RuntimeError: boom")
    add_rejection(conn, at=at(DAY, "10:21"), code="STAGE_ERROR", detail="long_term: F2 GATE FAILED: the rule raised (fault:ValueError)")
    add_rejection(conn, at=at(DAY, "10:22"), code="STAGE_ERROR", detail="the news stage raised")
    add_rejection(conn, at=at(DAY, "10:23"), code="LONG_TERM_F2_GATE", detail=_note("tf1_fail:above_vwap"))
    conn.close()
    s = session_for(DAY)
    reads = view_mod().read_chart_ledger(read_only(path), DAY, s.open, s.close)
    view, _tape, _inp, _fin = world(DAY, "10:30")
    gate_out = core_of(view, reads)["gate"]
    kinds = [m["kind"] for m in gate_out["marks"]]
    assert kinds == ["fault", "fault", "check"], kinds
    assert gate_out["counts"] == {"fault": 2, "check": 1}
    assert gate_out["marks"][0]["code"].startswith("fault") and gate_out["last"]["kind"] == "check"
    assert gate_out["read"] is True


def test_the_gate_rows_of_another_day_or_code_were_drawn(tmp_path):
    from tests.eod_review_fixture import add_rejection

    conn, path = ledger(tmp_path)
    add_rejection(conn, at=at(DAY, "10:20"), code="LONG_TERM_F2_GATE", detail=_note("tf1_fail:macd"))
    add_rejection(conn, at=at(DAY, "10:20"), code="NO_CANDIDATE", detail=_note("tf1_fail:macd"))
    add_rejection(conn, at=at(DAY, "09:29"), code="LONG_TERM_F2_GATE", detail=_note("before_0950"))             # before the open
    add_rejection(conn, at=at(DAY, "16:00"), code="LONG_TERM_F2_GATE", detail=_note("after_cut"))               # at the close
    add_rejection(conn, at=at(DAY, "10:20") - dt.timedelta(days=1), code="LONG_TERM_F2_GATE", detail=_note("d2_low"))
    conn.close()
    s = session_for(DAY)
    reads = view_mod().read_chart_ledger(read_only(path), DAY, s.open, s.close)
    view, _tape, _inp, _fin = world(DAY, "10:30")
    marks = core_of(view, reads)["gate"]["marks"]
    assert [m["code"] for m in marks] == ["tf1_fail:macd"]
    assert marks[0]["t"] == at(DAY, "10:31").isoformat() and marks[0]["side"] == "put"


def test_the_ledger_could_not_be_read_and_the_chart_said_nothing_happened(tmp_path):
    """An unreadable ledger is ``read: false`` with a reason, for the gate and for the fills: never an empty strip that looks like a quiet day."""
    m = view_mod()
    bad = m.read_chart_ledger(object(), DAY, session_for(DAY).open, session_for(DAY).close)
    assert bad.gate_ok is False and bad.fills_ok is False and bad.gate_why and bad.fills_why
    view, _tape, _inp, _fin = world(DAY, "10:30")
    out = core_of(view, bad)
    assert out["gate"]["read"] is False and out["gate"]["why"] and out["gate"]["marks"] == []
    assert out["fills"]["read"] is False and out["fills"]["why"]
    none = core_of(view, None)
    assert none["gate"]["read"] is False and none["fills"]["read"] is False


# --------------------------------------------------------------------------------------------------- the fills
def _ledger_with_fills(tmp_path):
    conn, path = ledger(tmp_path)
    opened = at(DAY, "10:20") + dt.timedelta(seconds=7)
    lot(conn, OCC_A, opened, price=8.00, order_id="buy-1")
    sold = stop_order(conn, when=at(DAY, "11:05"), occ=OCC_A, printed_bid=6.80, fill_price=6.80, order_id="sell-1", fill_delay_s=2.0)
    lot(conn, "TSLA261218P00350000", at(DAY, "13:10"), price=5.00, order_id="buy-2")             # a lot still held
    lot(conn, OCC_A, at(DAY, "13:40"), price=7.0, order_id="sim-buy", venue="simulator")
    conn.close()
    return path, sold


def test_a_simulator_fill_was_drawn_as_a_buy(tmp_path):
    path, _ = _ledger_with_fills(tmp_path)
    s = session_for(DAY)
    reads = view_mod().read_chart_ledger(read_only(path), DAY, s.open, s.close)
    view, _tape, _inp, _fin = world(DAY, "14:30")
    marks = core_of(view, reads)["fills"]["marks"]
    assert [m["occ"] for m in marks].count(OCC_A) == 2 and len(marks) == 3, marks
    assert not any(m["price"] == 7.0 for m in marks)


def test_a_held_lots_buy_had_no_mark(tmp_path):
    """The lot of 13:10 is still held: it has a BUY mark (the old chart drew closed round trips only) and no net."""
    path, _ = _ledger_with_fills(tmp_path)
    s = session_for(DAY)
    reads = view_mod().read_chart_ledger(read_only(path), DAY, s.open, s.close)
    view, _tape, _inp, _fin = world(DAY, "14:30")
    marks = core_of(view, reads)["fills"]["marks"]
    held = next(m for m in marks if m["occ"] == "TSLA261218P00350000")
    assert held["side"] == "buy" and held["price"] == 5.0 and held["net"] is None and held["reason"] is None
    assert "put" in held["contract_words"] and "350" in held["contract_words"]


def test_an_exit_with_no_trip_got_a_net_of_zero(tmp_path):
    """A sale the round-trip reader paired with its buy carries the trip's net; a sale with no buy on file carries ``None``: unknown, never 0."""
    path, _ = _ledger_with_fills(tmp_path)
    conn = read_only(path)
    s = session_for(DAY)
    reads = view_mod().read_chart_ledger(conn, DAY, s.open, s.close)
    view, _tape, _inp, _fin = world(DAY, "14:30")
    sell = next(m for m in core_of(view, reads)["fills"]["marks"] if m["side"] == "sell")
    from tbot.storage.roundtrips import read_round_trips

    trips, _orphans = read_round_trips(conn)
    assert sell["net"] == pytest.approx(sum(t.net for t in trips if t.exit_order_id == "sell-1")) and sell["net"] != 0.0
    assert sell["reason"] == "long_term_stop"
    conn.close()
    # a sale with no buy
    (tmp_path / "orphan").mkdir()
    conn2, path2 = ledger(tmp_path / "orphan")
    stop_order(conn2, when=at(DAY, "11:05"), occ=OCC_A, printed_bid=6.8, fill_price=6.8, order_id="sell-x", fill_delay_s=2.0)
    conn2.close()
    reads2 = view_mod().read_chart_ledger(read_only(path2), DAY, s.open, s.close)
    sell2 = next(m for m in core_of(view, reads2)["fills"]["marks"] if m["side"] == "sell")
    assert sell2["net"] is None


def test_the_f2_readings_at_a_buy_were_dropped(tmp_path):
    """A buy placed by the gate carries ``meta.long_term.rule`` (the readings at the buy); the mark serves it."""
    from tests._daily_invariants_support import _event, contract

    conn, path = ledger(tmp_path)
    when = at(DAY, "10:20")
    rec = {"version": "F2-v1", "passed": True, "side": "put", "t": at(DAY, "10:16").isoformat()}
    _event(conn, "buy-r", 0, "filled", {"quantity": 1, "limit_price": 8.0, "venue": "webull", "meta": {"strategy": "long_term", "long_term": {"rule": rec}}}, when, "webull")
    conn.execute("INSERT INTO fill (order_id, contract_id, qty, price, fees, filled_at, idempotency_key, venue) VALUES (?, ?, 1, 8.0, 0.65, ?, ?, ?)",
                 ("buy-r", contract(conn, OCC_A), when.astimezone(dt.UTC).isoformat(), "fill:buy-r", "webull"))
    conn.close()
    s = session_for(DAY)
    reads = view_mod().read_chart_ledger(read_only(path), DAY, s.open, s.close)
    view, _tape, _inp, _fin = world(DAY, "10:30")
    mark = core_of(view, reads)["fills"]["marks"][0]
    assert mark["rule"] == rec


def test_the_chart_wrote_to_the_ledger():
    """The view's only SQL is SELECT: no INSERT, UPDATE, DELETE, REPLACE, DROP, PRAGMA or CREATE statement in the module, and it opens no connection of its own."""
    text = VIEW_PATH.read_text()
    for word in ("INSERT", "UPDATE ", "DELETE", "REPLACE ", "DROP ", "CREATE ", "ALTER ", "PRAGMA", "commit(", "executescript", "sqlite3.connect"):
        assert word not in text, word
    assert len(re.findall(r"\bSELECT\b", text)) >= 3


def test_a_second_copy_of_macd_or_rsi_was_written():
    """The view holds no EMA or RSI formula and no indicator function of its own, and imports no indicator module (the numbers come from ``timeframe_series``)."""
    tree = ast.parse(VIEW_PATH.read_text())
    defs = {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    assert not defs & {"ema", "rsi", "macd", "sma", "wilder"}
    imports = {a.name for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names} | {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert "indicators" not in imports and "tbot.compute.indicators" not in imports
    for forbidden in ("avg_gain", "avg_loss", "(1.0 - k)", "Wilder", "100.0 - (100.0"):
        assert forbidden not in VIEW_PATH.read_text(), forbidden


def test_the_route_was_served_before_the_page_read_it():
    """Part S registered no route; Part P2 (7 Dec 2026) joins the route with the page that reads it: it is served at both paths, and the page's one read names it."""
    from tbot.web.api import DashboardState, create_app

    paths = {getattr(r, "path", "") for r in create_app(DashboardState()).routes}
    assert {"/api/tsla_chart", "/api/paper_trading/tsla_chart"} <= paths, sorted(p for p in paths if "tsla" in p)
    page = (Path(__file__).resolve().parents[1] / "src" / "tbot" / "web" / "static" / "index.html").read_text(encoding="utf-8")
    assert page.count('get("/api/paper_trading/tsla_chart")') == 1


def test_the_warm_up_number_drifted_from_the_indicators():
    """The view cannot import the indicators (a test forbids it), so its ``WARMUP_CLOSES`` is typed: it must stay ``MACD_WARMUP + 1`` (the first closes with a MACD value)."""
    from tbot.compute import indicators as ind

    assert view_mod().WARMUP_CLOSES == ind.MACD_WARMUP + 1 == 181
    closes = [100.0 + (i % 7) * 0.1 for i in range(181)]
    assert ind.macd(closes).histogram[179] is None and ind.macd(closes).histogram[180] is not None


# --------------------------------------------------------------------------- the plain words of the gate codes (7 Dec 2026, the coordinator's survivor `view_golden_word_changed`)
PINNED_CODE_WORDS = {
    'passed': ('pass', 'The rule said buy: every check held on the 1, 5 and 15 minute bars.'),
    'candidate': ('pass', 'The rule said buy: every check held on the 1, 5 and 15 minute bars.'),
    'before_0950': ('window', 'Too early: the rule starts at 09:50, 20 minutes after the open.'),
    'after_cut': ('window', 'Too late: the rule stops 30 minutes before the close.'),
    'outside_session': ('window', 'The exchange is not open: the gate says nothing.'),
    'no_0930_bar': ('data', 'There is no 09:30 bar yet, so the rule has nothing to read.'),
    'today_unusable': ('data', 'Too many minutes of today are missing (more than 10), so the rule does not read today.'),
    'stale_bar': ('data', 'The newest one-minute bar is older than 120 seconds, so the rule does not trust it.'),
    'd2_unknown': ('data', 'The volatility label of the last 20 days (D2) is not known, so the rule says no.'),
    'd2_low': ('calm', 'The last 20 days were calm (D2 low): the rule does not buy on a calm stretch.'),
    'd5a_unknown': ('data', 'The size of the first 20 minutes against the last 20 days (D5a) is not known, so the rule says no.'),
    'd5a_narrow': ('calm', 'The first 20 minutes were narrow against the last 20 days (D5a narrow): the rule does not buy.'),
    'no_a_signal': ('no_side', 'TSLA has not moved 0.15% from the open: the rule has no side.'),
    'inputs_not_wired': ('data', "The gate has no inputs object, so it cannot read the rule's history."),
    'bars_off': ('data', 'The Webull bar book is not on, so the gate has no bars.'),
    'bars_unusable': ('data', 'The bar book gave no usable one-minute series.'),
    'already_bought_today': ('bought', 'long_term has bought today: the rule allows one buy a day.'),
    'inputs_stale': ('data', "The prepared history is not for today's date, so the gate says no."),
    'side_mismatch': ('mismatch', "The rule's side and long_term's own direction read disagree, so there is no buy."),
}
"""The kind and the plain words of every reason code, typed here on purpose: a reworded refusal text is a change the operator reads, so it must fail a test and not pass
in silence (the golden holds only the codes of one morning)."""
PINNED_CHECK_WORDS = {
    "above_open": "the price is not on the side of the open that the trade needs",
    "above_vwap": "the price is not on the side of the day's VWAP that the trade needs",
    "macd": "the MACD histogram is not on the side that the trade needs",
    "rsi": "the RSI is not on the side of 50 that the trade needs",
}


def test_a_refusal_text_was_reworded_and_no_test_noticed():
    """Every reason code the rule or the gate writes keeps its kind and its plain words; a code the table does not know says so and names the code."""
    v = view_mod()
    assert set(v._FIXED) == set(PINNED_CODE_WORDS), sorted(set(v._FIXED) ^ set(PINNED_CODE_WORDS))
    for code, want in PINNED_CODE_WORDS.items():
        assert v.gate_code_info(code) == want, code
    assert v._CHECK_WORDS == PINNED_CHECK_WORDS
    for k in (1, 5, 15):
        for check, words in PINNED_CHECK_WORDS.items():
            assert v.gate_code_info(f"tf{k}_fail:{check}") == ("check", f"The {k}-minute bar failed a check: {words}.")
        assert v.gate_code_info(f"tf{k}_fail:no_bar") == ("data", f"The {k}-minute timeframe has no closed bar to read yet.")
    assert v.gate_code_info("fault:RuntimeError") == ("fault", "The gate raised an error (RuntimeError): there was no buy this cycle.")
    assert v.gate_code_info("what_is_this") == ("unknown", "The gate gave a reason this chart has no words for: what_is_this")


def test_the_verdict_now_used_a_label_of_its_own_and_not_the_gates_d2():
    """The coordinator's survivor `view_second_rule_for_the_verdict`: ``verdict_now`` must be the rule's answer for the D2 label the GATE prepared (``gate_inputs.d2``).
    With a typed label the verdict is the same on a day whose label is that one and wrong on every other. For each label the verdict equals ``rule.evaluate`` with that label,
    and at one clock at least two labels give two different verdicts (so a typed label cannot pass)."""
    import dataclasses

    s = session_for(DAY)
    differing = None
    for hhmm in ("09:55", "10:05", "10:12", "10:30", "11:00", "11:20", "12:00", "13:00"):
        _view, tape, inp, fin = world(DAY, hhmm)
        seen = {}
        for label in ("low", "middle", "high", "unknown"):
            d2 = dataclasses.replace(inp.d2, label=label)
            fake = dataclasses.replace(inp, d2=d2)
            core = core_of(cycle_view(tape, fake))
            want = rule.evaluate(list(tape.bars), fake.prior, s.open, s.close, fin, label)
            assert core["verdict_now"]["reason"] == want.reason, (hhmm, label, core["verdict_now"]["reason"], want.reason)
            assert core["inputs"]["d2"] == label
            seen[label] = want.reason
        if len(set(seen.values())) > 1:
            differing = (hhmm, seen)
    assert differing is not None, "no clock of the day made the D2 label change the verdict: the test could not tell a typed label from the gate's"
