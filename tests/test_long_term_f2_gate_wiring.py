"""The F2 gate where it is wired (G-W, 6 Dec 2026): through the REAL ``app._long_term_intents``, the pre-tick step, the ``get_regime`` hook, the
note lists, the refusal codes and the order sites.

Mistakes guarded: a ``long_term`` buy built without the gate saying buy; the gate called from a second place; the inputs prepared or the daily
closes fetched INSIDE the tick; the gate's refusal filed as "nothing worth buying" or its fault drawn quiet; an order site added; the old rule
changed when the gate is off; a prod profile running the gate.
"""
from __future__ import annotations

import ast
import dataclasses
import datetime as dt
import json
import pathlib
import re
import sys

import pytest

import tbot.app as app_module
from tbot.app import _long_term_intents, _refusal_code
from tbot.config import load_config
from tbot.data.chain import ChainSnapshot
from tbot.engine import ROUTINE_CYCLE_NOTES, CycleResult
from tbot.market_calendar import ET, session_for
from tbot.ops.health import Level
from tbot.paper_trading.compute import long_term_entry_gate as gate
from tbot.paper_trading.storage.long_term_log import LongTermLog
from tbot.web.api import _SYNTHETIC_REFUSALS, NORMAL_CYCLE_NOTES, DashboardState
from tests import _long_term_f2_gate_support as sup
from tests.test_long_term_bought_whatever_direction_the_opening_drive_read import StubBarStage
from tests.test_risk_rules import quote

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "tbot"
APP = SRC / "app.py"
PASS_DAY = dt.date(2026, 11, 24)
PASS_SIDE = "down"          # the rule says put at 10:15; long_term's own direction read says down on that tape


def _quotes(day):
    expiry = day + dt.timedelta(days=28)
    return [quote(occ_symbol=f"TSLA{expiry:%y%m%d}C00410000", expiry=expiry, strike=410.0, right="C", delta=0.35, bid=4.00, ask=4.10),
            quote(occ_symbol=f"TSLA{expiry:%y%m%d}P00390000", expiry=expiry, strike=390.0, right="P", delta=-0.35, bid=4.00, ask=4.10)]


@pytest.fixture(scope="module")
def pass_cycle():
    rt, loader = sup.runtime_for(PASS_DAY)
    hit = sup.run_day(PASS_DAY, rt=rt, loader=loader, direction_for=(PASS_SIDE,))[0]
    return rt, hit[3], hit[4]


def _run(rt, fin, tape, *, mode="multi_tf", bar_mode="on", fires_log=None, enabled="true", day=PASS_DAY):
    config = {**load_config({"TBOT_LONG_TERM_ENABLED": enabled}), "long_term_entry_gate": mode}
    state = DashboardState()
    result = CycleResult(at=fin, level=Level.L4_FULL, market_open=True)
    snapshot = ChainSnapshot(source="webull_chain", snapshot_ts=fin, ingest_ts=fin, spot=400.0, quotes=_quotes(day))
    stage = StubBarStage(tape, mode=bar_mode)
    intents = _long_term_intents(snapshot, result, config=config, state=state, log=fires_log or LongTermLog(path=None), asof=day,
                                 bar_stage=stage, long_term_gate=rt)
    return intents, result


# ------------------------------------------------------------------------------------------ the proposer
def test_a_long_term_buy_was_made_without_a_passing_verdict_through_the_proposer(pass_cycle):
    rt, fin, tape = pass_cycle
    intents, result = _run(rt, fin, tape)
    assert len(intents) == 1 and intents[0].meta["strategy"] == "long_term"
    rule = intents[0].meta["long_term"]["rule"]
    assert rule["passed"] is True and rule["version"] == "F2-v1" and rule["side"] == "put" and rule["d5a_variant"] == "F2-d"
    json.dumps(intents[0].meta, allow_nan=False, default=str)
    assert any(e.startswith("long_term: F2 gate: passed") for e in result.errors) and any("long_term: proposed" in e for e in result.errors)
    # no runtime: no buy, with the reason as a note
    none_intents, none_result = _run(None, fin, tape)
    assert none_intents == [] and any(e.startswith("long_term: F2 gate: inputs_not_wired") for e in none_result.errors)
    # a cycle that does not pass (the bar book is not `on`; a stale cycle clock)
    off_intents, off_result = _run(rt, fin, tape, bar_mode="shadow")
    assert off_intents == [] and any("F2 gate: bars_off" in e for e in off_result.errors)
    stale_intents, stale_result = _run(rt, fin + dt.timedelta(minutes=10), tape)
    assert stale_intents == [] and any("F2 gate: stale_bar" in e for e in stale_result.errors)


def test_the_gate_passed_a_put_and_long_term_bought_a_call_through_the_proposer(pass_cycle):
    """The gate and ``long_term``'s own read must agree: when they do not, nothing is bought (and nothing is built on the rule's say alone)."""
    rt, fin, tape = pass_cycle
    flipped = sup.series_of([dataclasses.replace(b, open=800.0 - b.open, high=800.0 - b.low, low=800.0 - b.high, close=800.0 - b.close)
                             for b in tape.bars])
    intents, result = _run(rt, fin, flipped)
    assert intents == []
    assert any(e.startswith("long_term: F2 gate: ") for e in result.errors)


def test_the_gate_ran_one_buy_a_day_cap_through_the_ledger_count(pass_cycle):
    rt, fin, tape = pass_cycle

    class Fires(LongTermLog):
        def fires_on(self, day):
            return 1

    intents, result = _run(rt, fin, tape, fires_log=Fires(path=None))
    assert intents == [] and any("already_bought_today" in e for e in result.errors)


def test_a_fault_in_the_gate_let_a_long_term_buy_through_the_proposer(pass_cycle, monkeypatch):
    rt, fin, tape = pass_cycle
    monkeypatch.setattr(gate.rule, "evaluate", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    intents, result = _run(rt, fin, tape)
    assert intents == [] and any(e.startswith("long_term: F2 GATE FAILED") for e in result.errors)
    assert not any(e.startswith("long_term: F2 gate: ") for e in result.errors)


def test_the_gate_off_did_not_give_todays_exact_behaviour_through_the_proposer():
    """``legacy_1m``: the intents and notes of five cycles equal the golden written on the BASE commit ``34d2eecf``
    (``python -m tests._long_term_f2_gate_golden``), field by field."""
    from tests import _long_term_f2_gate_golden as g

    golden = json.loads((ROOT / "tests" / "fixtures" / "long_term_f2_gate_off_golden.json").read_text())
    got = json.loads(json.dumps(g.scenarios(), sort_keys=True))
    assert set(got) == set(golden)
    for name in golden:
        assert got[name] == golden[name], name


def test_a_prod_profile_ran_the_entry_gate_or_bought():
    """``long_term`` is pinned off on a prod profile: the proposer returns nothing before the gate is asked (so the gate cannot run there)."""
    at = dt.datetime(2026, 11, 24, 10, 15, tzinfo=ET)
    config = {**load_config({"TBOT_PROFILE": "prod", "TBOT_LONG_TERM_ENABLED": "true"}), "long_term_entry_gate": "multi_tf"}
    assert config.get("long_term_enabled") is not True
    called = []
    state = DashboardState()
    result = CycleResult(at=at, level=Level.L4_FULL, market_open=True)
    snapshot = ChainSnapshot(source="webull_chain", snapshot_ts=at, ingest_ts=at, spot=400.0, quotes=_quotes(PASS_DAY))

    class Trap:
        mode = "on"

        def trading_series(self, *a, **k):
            called.append(1)

    assert _long_term_intents(snapshot, result, config=config, state=state, log=LongTermLog(path=None), asof=PASS_DAY, bar_stage=Trap()) == []
    assert not called and not result.errors


# ------------------------------------------------------------------------------------------ the structure
def _functions(path):
    tree = ast.parse(path.read_text())
    return tree, {n.name: n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}


def test_a_long_term_buy_could_be_built_outside_the_gated_proposer():
    """ONE dict in the source says ``"strategy": LONG_TERM`` (the entry intent), it sits in ``_long_term_intents``, and the gate is asked,
    and a refusal returns, BEFORE the order intent is constructed. ``entry_gate_verdict`` has ONE caller."""
    builders, callers = [], []
    for path in SRC.rglob("*.py"):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.Dict):
                for k, v in zip(node.keys, node.values, strict=True):
                    if isinstance(k, ast.Constant) and k.value == "strategy" and isinstance(v, ast.Name) and v.id == "LONG_TERM":
                        builders.append((path.name, node.lineno))
            if isinstance(node, ast.Call):
                f = node.func
                name = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else None
                if name == "entry_gate_verdict" and path.name != "long_term_entry_gate.py":
                    callers.append((path.name, node.lineno))
    assert [b[0] for b in builders] == ["app.py"] and len(builders) == 1, builders
    assert [c[0] for c in callers] == ["app.py"] and len(callers) == 1, callers
    _, fns = _functions(APP)
    fn = fns["_long_term_intents"]
    assert fn.lineno <= builders[0][1] <= fn.end_lineno and fn.lineno <= callers[0][1] <= fn.end_lineno
    intent_line = next(n.lineno for n in ast.walk(fn) if isinstance(n, ast.Call) and getattr(n.func, "id", None) == "OrderIntent")
    assert callers[0][1] < intent_line
    refusals = [n.lineno for n in ast.walk(fn) if isinstance(n, ast.If) and "gate.buy" in ast.unparse(n.test)
                and any(isinstance(b, ast.Return) for b in n.body)]
    assert refusals and refusals[0] < intent_line, "no `if not gate.buy: return []` before the order intent"
    picker = next(n.lineno for n in ast.walk(fn) if isinstance(n, ast.Call) and getattr(n.func, "id", None) == "long_term_pick_contract")
    assert callers[0][1] < picker


def test_the_entry_gate_added_an_order_site():
    counts = {f: (len(re.findall(r"broker\.submit\(", (SRC / f).read_text())), len(re.findall(r"OrderIntent\(", (SRC / f).read_text())))
              for f in ("engine.py", "app.py")}
    assert counts == {"engine.py": (3, 2), "app.py": (0, 4)}, counts
    text = (SRC / "paper_trading" / "compute" / "long_term_entry_gate.py").read_text()
    assert "OrderIntent" not in text and "submit(" not in text


def test_the_gate_used_a_second_source_or_sent_a_request():
    """The gate module imports no engine, broker, app or network library and opens no file: it reads what it is handed."""
    tree = ast.parse((SRC / "paper_trading" / "compute" / "long_term_entry_gate.py").read_text())
    names = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            names |= {a.name for a in n.names}
        elif isinstance(n, ast.ImportFrom):
            names.add(n.module or "")
    # An allow-list of exact module names (no package prefix is spelled, so no tuple of this file reads as covering a moved module).
    allowed = {"__future__", "datetime", "logging", "math", "threading", "collections.abc", "dataclasses", "typing",
               "tbot.compute.timeto", "tbot.data.bars", "tbot.market_calendar",
               "tbot.paper_trading.compute", "tbot.paper_trading.data"}
    assert names <= allowed, sorted(names - allowed)
    assert "open(" not in (SRC / "paper_trading" / "compute" / "long_term_entry_gate.py").read_text().replace("# ", "")


def test_the_prior_sessions_were_read_inside_the_tick():
    """The inputs are prepared by ``Application``'s own step BEFORE the tick; the proposer (which runs inside the tick) never reads a bar file
    or the daily closes: it only reads what is prepared."""
    _, fns = _functions(APP)
    run_once = fns["run_once"]
    prep = [n.lineno for n in ast.walk(run_once) if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "_prepare_long_term_gate"]
    tick = [n.lineno for n in ast.walk(run_once) if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "tick"
            and "engine" in ast.unparse(n.func)]
    assert prep and tick and prep[0] < tick[0], (prep, tick)
    for name in ("_long_term_intents", "_make_proposer"):
        attrs = {getattr(n.func, "attr", None) for n in ast.walk(fns[name]) if isinstance(n, ast.Call)}
        assert not attrs & {"prepare", "prior_sessions", "dated_closes", "note_daily_closes", "load_bars"}, (name, attrs)
    gate_text = ast.unparse(ast.parse((SRC / "paper_trading" / "compute" / "long_term_entry_gate.py").read_text()))
    verdict = next(n for n in ast.walk(ast.parse(gate_text)) if isinstance(n, ast.FunctionDef) and n.name == "_verdict")
    assert not {getattr(n.func, "attr", None) for n in ast.walk(verdict) if isinstance(n, ast.Call)} & {"prepare", "prior_sessions", "note_daily_closes"}


def test_the_daily_closes_were_fetched_inside_the_tick():
    """``dated_closes`` hands back the rows of the hourly fetch that is already made in ``get_regime``: ONE call in ``app.py``, and it is in
    ``get_regime``'s ``closes`` branch (the fetch is not made a second time)."""
    text = APP.read_text()
    assert len(re.findall(r"\.dated_closes\(", text)) == 1
    assert len(re.findall(r"daily_client\.closes\(", text)) == 1


def test_the_daily_closes_were_asked_twice_in_one_fetch():
    """The hook sits INSIDE ``if closes:`` of the one fetch and noted the SAME fetch's instant: no second request, ``dated_closes`` sends none."""
    _, fns = _functions(APP)
    build = fns["build"]
    regime = next(n for n in ast.walk(build) if isinstance(n, ast.FunctionDef) and n.name == "get_regime")
    hook = [n for n in ast.walk(regime) if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "note_daily_closes"]
    assert len(hook) == 1
    kw = {k.arg: ast.unparse(k.value) for k in hook[0].keywords}
    assert kw == {"fetched_at": "now_"}
    fetches = [n for n in ast.walk(regime) if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "closes"]
    assert len(fetches) == 1 and fetches[0].lineno < hook[0].lineno
    bars_src = (SRC / "data" / "bars.py").read_text()
    dated = bars_src[bars_src.index("def dated_closes"):bars_src.index("def closes")]
    assert not re.search(r"urlopen|httpx|requests|\.get\(|_fetch", dated)


def test_the_gate_inputs_were_wired_to_three_different_objects():
    """S4: the hook, the pre-tick step and the proposer are handed ONE ``EntryGateRuntime`` (the same name ``lt_gate`` in ``build``)."""
    _, fns = _functions(APP)
    build = fns["build"]
    text = ast.unparse(build)
    assert text.count("EntryGateRuntime(") == 1
    assert "long_term_gate=lt_gate" in text.replace(" ", "")                   # the Application field
    assert "long_term_gate=lt_gate" in ast.unparse(build).replace(" ", "")    # (the proposer's argument is the same name)
    assert len(re.findall(r"lt_gate\.note_daily_closes|lt_gate is not None", text)) >= 1
    assert len(re.findall(r"long_term_gate=lt_gate", text.replace(" ", ""))) == 2


# ------------------------------------------------------------------------------------------ the pre-tick step
def test_the_pre_tick_step_is_silent_unless_the_gate_is_on_and_long_term_is_on(pass_cycle):
    calls = []

    class RT:
        def prepare(self, at):
            calls.append(at)

    class App(app_module.Application):                 # a bare object: the step reads only these three names
        def __init__(self):
            pass

    for cfg, expect in (({"long_term_enabled": True, "long_term_entry_gate": "multi_tf"}, 1),
                        ({"long_term_enabled": True, "long_term_entry_gate": "legacy_1m"}, 0),
                        ({"long_term_enabled": False, "long_term_entry_gate": "multi_tf"}, 0),
                        ({"long_term_enabled": True}, 1)):
        calls.clear()
        a = App()
        a.long_term_gate, a.config = RT(), cfg
        a._prepare_long_term_gate(dt.datetime(2026, 11, 24, 10, 0, tzinfo=ET))
        assert len(calls) == expect, cfg
    a = App()
    a.long_term_gate, a.config = None, {"long_term_enabled": True}
    a._prepare_long_term_gate(dt.datetime(2026, 11, 24, 10, 0, tzinfo=ET))           # no gate object: silent
    a2 = App()

    class Bad:
        def prepare(self, at):
            raise RuntimeError("x")

    a2.long_term_gate, a2.config = Bad(), {"long_term_enabled": True}
    a2._prepare_long_term_gate(dt.datetime(2026, 11, 24, 10, 0, tzinfo=ET))          # never raises


# ------------------------------------------------------------------------------------------ the notes and the codes
def test_the_gate_notes_were_drawn_red():
    """A refusal and a pass are routine (on BOTH lists, kept identical); the fault text is not and is a step that failed."""
    assert "long_term: " + gate.NOTE_PREFIX in ROUTINE_CYCLE_NOTES and "long_term: " + gate.NOTE_PREFIX in NORMAL_CYCLE_NOTES
    assert ROUTINE_CYCLE_NOTES == NORMAL_CYCLE_NOTES
    from tbot.engine import _is_routine_cycle_note
    assert _is_routine_cycle_note("long_term: F2 gate: tf5_fail:macd (t 10:15 down, move -0.20%)")
    assert not _is_routine_cycle_note("long_term: F2 GATE FAILED: RuntimeError: boom")
    assert not any(p in "long_term: F2 GATE FAILED" for p in ROUTINE_CYCLE_NOTES)


def test_a_gate_refusal_was_filed_as_nothing_worth_buying():
    assert _refusal_code("long_term: F2 gate: tf5_fail:macd (t 10:15)") == "LONG_TERM_F2_GATE"
    assert _refusal_code("long_term: F2 gate: passed (t 10:15)") == "LONG_TERM_F2_GATE"
    assert _refusal_code("long_term: F2 GATE FAILED: RuntimeError: boom") == "STAGE_ERROR"
    assert "LONG_TERM_F2_GATE" in _SYNTHETIC_REFUSALS and len(_SYNTHETIC_REFUSALS["LONG_TERM_F2_GATE"]) > 40
    assert _refusal_code("long_term: no contract: direction up") != "LONG_TERM_F2_GATE"


def test_the_review_filed_a_gate_refusal_as_other():
    from tbot.research.eod_review import classify_long_term

    assert classify_long_term("long_term: F2 gate: tf5_fail:macd (t 10:15)") == "f2_gate"
    assert classify_long_term("long_term: F2 gate: passed (t 10:15)") == "f2_passed"
    assert classify_long_term("long_term: F2 GATE FAILED: X") == "f2_fault"
    assert classify_long_term("long_term: proposed TSLA") == "proposed"
    assert classify_long_term("long_term: no contract x") == "no_contract"


def test_the_boot_never_said_which_rule_decides_the_buy(caplog):
    import logging

    from tbot.learning.long_term_entry_boot import report_long_term_entry_gate

    with caplog.at_level(logging.INFO):
        on = report_long_term_entry_gate({"long_term_entry_gate": "multi_tf"}, {"long_term_entry_gate": "multi_tf"}, {}, {})
        off = report_long_term_entry_gate({"long_term_entry_gate": "legacy_1m"}, {"long_term_entry_gate": "multi_tf"},
                                          {"long_term_entry_gate": "legacy_1m"}, {})
    assert len(on) == 1 and on[0].startswith("long_term entry gate: ON (multi_tf") and "long_term_mode to shadow" in on[0]
    assert "kept in memory only" in on[0] or ("in memory only" in on[0] and "a restart in session" in on[0])
    assert len(off) == 1 and off[0].startswith("long_term entry gate: OFF (legacy_1m") and "settings row" in off[0]
    assert report_long_term_entry_gate(None, None, None, None) == []                     # never raises
    assert [r for r in caplog.records if r.getMessage().startswith("long_term entry gate:")]
    text = APP.read_text()
    assert "report_long_term_entry_gate(config, _built_in, _settings_rows, _merged_env)" in text


def test_the_switches_page_said_nothing_of_the_entry_gate():
    from tbot.web import api

    assert set(api._mode_legal()["long_term_entry_gate"]) == {"multi_tf", "legacy_1m"}
    assert api._MODE_ROLLBACK["long_term_entry_gate"] is None
    assert "F2" in api._MODE_WHAT["long_term_entry_gate"] and "long_term_mode" in api._MODE_WHAT["long_term_entry_gate"]
    assert "long_term_entry_gate" in api._MODE_VALUE_SAYS


def test_the_log_inputs_line_matched_a_monitor_pattern(pass_cycle, caplog):
    """N13: the INFO line of the prepared inputs must match none of the data-quality monitor's patterns (the three chain lines, ``hot coverage``,
    ``cycle_late:``, a ``Timeout`` dump)."""
    import logging

    rt, _loader = sup.runtime_for(PASS_DAY)
    with caplog.at_level(logging.INFO):
        rt.prepare(session_for(PASS_DAY).open + dt.timedelta(seconds=5))
    lines = [r.getMessage() for r in caplog.records if "multi_tf gate inputs" in r.getMessage()]
    assert len(lines) == 1 and len(lines[0]) < 1000
    for pattern in (r"webull_chain:", r"hot coverage", r"cycle_late:", r"Timeout \(", r"option snapshots", r"HTTP Request", r"settings:"):
        assert not re.search(pattern, lines[0]), pattern
    rt.prepare(session_for(PASS_DAY).open + dt.timedelta(minutes=5))
    assert len([r for r in caplog.records if "multi_tf gate inputs" in r.getMessage()]) == 1          # once a day


def test_the_f2_gate_change_row_was_shipped_with_a_placeholder():
    """N7: a row of the change table that is NOT pending must not carry the placeholder instant (the go-live commit sets the real one)."""
    from tbot.research import paper_changes as pc

    rows = {c.id: c for c in pc.PAPER_CHANGES}
    for rid in ("long-term-off", "long-term-f2-gate"):
        assert rid in rows
    for c in pc.PAPER_CHANGES:
        if not c.pending:
            assert c.written_at != pc.PENDING_WRITTEN_AT, c.id
        else:
            assert c.written_at == pc.PENDING_WRITTEN_AT and c.commit is None, c.id
    f2 = rows["long-term-f2-gate"]
    assert f2.keys == {"long_term_enabled": (False, True), "long_term_max_fires_per_day": (10, 1),
                       "long_term_entry_gate": ("legacy_1m", "multi_tf"), "long_term_max_cost_per_contract": (1000, 700)}
    assert rows["long-term-off"].keys == {"long_term_enabled": (True, False)} and not rows["long-term-off"].pending
    # 7 Dec 2026 (the go-live commit): the row is live. Its instant is 06:16 ET, after the 06:00 launchd start, so the go-live boot loads it and that start does not.
    assert not f2.pending and f2.commit == "0b1c048f" and f2.written_at == dt.datetime(2026, 12, 7, 6, 16, 0, tzinfo=ET)
    assert pc.derive_live_from(f2, [dt.datetime(2026, 12, 7, 6, 0, tzinfo=ET)]) is None
    live = pc.derive_live_from(f2, [dt.datetime(2026, 12, 7, 6, 0, tzinfo=ET), dt.datetime(2026, 12, 7, 6, 31, tzinfo=ET)])
    assert live is not None and live.at == dt.datetime(2026, 12, 7, 6, 31, tzinfo=ET)
    assert pc.derive_live_from(rows["long-term-off"], [dt.datetime(2026, 12, 8, 6, 0, tzinfo=ET)]) is not None


def test_the_suite_ran_the_f2_gate_by_accident(real_long_term_entry_gate):
    """The suite holds the DEFAULT at ``legacy_1m`` unless a test asks; the shipped default is ``multi_tf``."""
    from tbot.config import DEFAULTS

    assert DEFAULTS["long_term_entry_gate"] == "multi_tf"


def test_the_suite_hold_is_the_old_rule_without_the_fixture():
    from tbot.config import DEFAULTS

    assert DEFAULTS["long_term_entry_gate"] == "legacy_1m" and "pytest" in sys.modules
