"""The reachable range of a ``long_term`` buy, through the REAL proposer (REACHABLE-RANGE, option B, 26 Nov 2026).

Driven through ``app._long_term_intents`` with the harness of ``tests/test_long_term_entry_record_wiring.py``. The mistakes they guard:
the group changing what ``long_term`` buys (an order, a limit, a note), a fault in it (or in the engine's own flatten window it is
handed) costing the live intent or another group, a flatten window that is not the engine's, a second ask of the bar book, a record
version that moved (INV-04 reads any other version as broken), a switch that does not switch, and a new order site.
"""
from __future__ import annotations

import ast
import dataclasses
import datetime as dt
import json
import logging
import pathlib

import pytest

import tbot.app as app_module
import tbot.paper_trading.compute.long_term_entry_record as record_module
from tbot.app import _long_term_intents
from tbot.config import load_config
from tbot.data.chain import ChainSnapshot
from tbot.engine import CycleResult
from tbot.market_calendar import ET
from tbot.ops.health import Level
from tbot.paper_trading.storage.long_term_log import LongTermLog
from tbot.risk.exits import ExitRules, event_aware_rules
from tbot.web.api import DashboardState
from tests.test_long_term_bought_whatever_direction_the_opening_drive_read import AT, DAY, tape
from tests.test_long_term_entry_record_wiring import (
    KEY,
    _drive,
    _History,
    _macd,
    _view,
    _without_record,
)
from tests.test_risk_rules import quote

ROOT = pathlib.Path(__file__).resolve().parents[1]
APP = ROOT / "src" / "tbot" / "app.py"
RULES = ExitRules(expiry_close_before_end_min=30.0, cycle_seconds=60.0)


def _quotes(day: dt.date):
    expiry = day + dt.timedelta(days=28)
    return [quote(occ_symbol=f"TSLA{expiry:%y%m%d}C00410000", expiry=expiry, strike=410.0, right="C", delta=0.35, bid=4.00, ask=4.10),
            quote(occ_symbol=f"TSLA{expiry:%y%m%d}P00390000", expiry=expiry, strike=390.0, right="P", delta=-0.35, bid=4.00, ask=4.10)]


def _run(*, day=DAY, at=AT, last=401.0, overrides=None, stage=None, drive=None, view=None, macd=None, history=None, exit_rules=RULES):
    config = {**load_config({"TBOT_LONG_TERM_ENABLED": "true"}), **(overrides or {})}
    state = DashboardState()
    if drive is not None:
        state.opening_drive = drive
    result = CycleResult(at=at, level=Level.L4_FULL, market_open=True)
    stage = stage if stage is not None else tape(day, at, last)
    snapshot = ChainSnapshot(source="webull_chain", snapshot_ts=at, ingest_ts=at, spot=400.0, quotes=_quotes(day))
    intents = _long_term_intents(snapshot, result, config=config, state=state, log=LongTermLog(path=None), asof=day, bar_stage=stage,
                                 view=view, macd_cycle=macd, iv_history=history, exit_rules=exit_rules)
    return intents, result, stage


def _without_reach(intent):
    lt = dict(intent.meta["long_term"])
    record = dict(lt["entry_record"])
    record.pop("reach", None)
    lt["entry_record"] = record
    return dataclasses.replace(intent, meta={**intent.meta, "long_term": lt})


def _reach(intents) -> dict:
    return intents[0].meta["long_term"]["entry_record"]["reach"]


FIXTURES = [
    dict(stage=None, drive=_drive(direction="down")),                                   # tape up, drive down
    dict(stage=None, drive=None),
    dict(last=399.0, drive=_drive(direction="up")),                                     # tape down, drive up: buys the put
    dict(last=401.0, drive=_drive(), view=_view(), macd=_macd(), history=_History()),   # every reading handed in
    dict(last=400.2, drive=_drive()),                                                   # inside the threshold: no order
]


def test_the_reach_group_changed_what_long_term_bought(monkeypatch):
    """Same intents, same notes, with the reach group on and off, with the whole record on and off, and with the engine's rules handed in or
    not, under every fixture of the entry record's own differential: the one difference is the ``reach`` key."""
    for fx in FIXTURES:
        on, on_result, _ = _run(**fx)
        with monkeypatch.context() as m:
            m.setattr(record_module, "REACH_GROUP_ENABLED", False)
            off, off_result, _ = _run(**fx)
        record_off, record_off_result, _ = _run(overrides={KEY: False}, **fx)
        unhanded, unhanded_result, _ = _run(exit_rules=None, **fx)
        assert [i.meta["long_term"]["entry_record"].get("reach") is not None for i in on] == [True] * len(on), fx
        assert all("reach" not in i.meta["long_term"]["entry_record"] for i in off), fx
        assert [_without_reach(i) for i in on] == off, fx
        assert on_result.errors == off_result.errors == record_off_result.errors == unhanded_result.errors, fx
        assert [_without_record(i) for i in on] == record_off, fx
        assert [_without_reach(i) for i in unhanded] == off, fx
        assert all("entry_record" not in i.meta["long_term"] for i in record_off)


def test_the_reach_group_carried_numbers_through_the_proposer():
    """At 10:00 ET on Tue 10 Nov 2026 with 29 flat bars and a last close of 401: numbers, the engine's own flatten window and sale."""
    intents, _, _ = _run(drive=_drive(), view=_view(), macd=_macd(), history=_History())
    out = _reach(intents)
    assert out["sale_at"] == "2026-11-10T15:40:00-05:00" and out["flatten_min"] == 20.0 and out["minutes_left"] == pytest.approx(340.0)
    assert out["sigma_n"] == 29 and out["sigma_1m"] is not None and out["sigma_1m"] > 0.0
    assert out["why"] is None and out["model"] in ("delta_gamma", "delta_only")
    assert out["target_reach_ratio"] is not None
    record = intents[0].meta["long_term"]["entry_record"]
    assert record["v"] == 1 and set(record) == {"v", "at", "basis", "tape", "needed", "iv", "readings", "reach"}
    json.dumps(record, allow_nan=False)


def test_the_proposer_without_the_engines_rules_guessed_a_window():
    """A caller that hands no rules (every existing direct call of ``_long_term_intents``) gets no time-based number: it does not assume 20."""
    intents, _, _ = _run(exit_rules=None)
    out = _reach(intents)
    assert out["why"] and "flatten window was not handed" in out["why"]
    assert out["minutes_left"] is None and out["sale_at"] is None and out["reach_move_usd"] is None


def test_the_record_was_given_a_flatten_window_other_than_the_engines():
    """``_long_term_intents(..., exit_rules=R)`` hands the record ``event_aware_rules(at, R).close_before_end_min``: 20 on a normal day, 30 on
    the eve of a Tesla release (Thu 31 Dec 2026), and the 13:00 close of Fri 27 Nov 2026 gives a sale at 12:40. A rules object with another
    window is used as handed (the record keeps no window of its own)."""
    cases = [(DAY, AT, 20.0, "2026-11-10T15:40:00-05:00", 340.0),
             (dt.date(2026, 12, 31), dt.datetime(2026, 12, 31, 10, 0, tzinfo=ET), 30.0, "2026-12-31T15:30:00-05:00", 330.0),
             (dt.date(2026, 11, 27), dt.datetime(2026, 11, 27, 10, 0, tzinfo=ET), 20.0, "2026-11-27T12:40:00-05:00", 160.0)]
    for day, at, window, sale, minutes in cases:
        intents, result, _ = _run(day=day, at=at)
        assert len(intents) == 1, (day, result.errors)
        out = _reach(intents)
        assert event_aware_rules(at, RULES).close_before_end_min == window
        assert out["flatten_min"] == window and out["sale_at"] == sale and out["minutes_left"] == pytest.approx(minutes), (day, out)
    odd = dataclasses.replace(RULES, close_before_end_min=25.0)
    intents, _, _ = _run(exit_rules=odd)
    assert _reach(intents)["flatten_min"] == 25.0 and _reach(intents)["sale_at"] == "2026-11-10T15:35:00-05:00"


def _function(tree: ast.Module, name: str) -> ast.FunctionDef:
    return next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == name)


def _keyword(call: ast.Call, name: str):
    return next((k.value for k in call.keywords if k.arg == name), None)


def test_the_record_and_the_engine_were_handed_different_exit_rules():
    """The SAME ``exit_rules`` object goes to the engine and to the proposer, so the two flatten windows are equal by construction: ``build``
    assigns ``exit_rules`` once and passes that name to ``Engine(...)`` and to ``_make_proposer(...)``."""
    tree = ast.parse(APP.read_text())
    build = _function(tree, "build")
    assigned = [n for n in ast.walk(build)
                if (isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "exit_rules" for t in n.targets))
                or (isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name) and n.target.id == "exit_rules")]
    assert len(assigned) == 1 and isinstance(assigned[0].value, ast.Call) and ast.unparse(assigned[0].value.func) == "ExitRules"
    calls = {ast.unparse(n.func): n for n in ast.walk(build) if isinstance(n, ast.Call) and ast.unparse(n.func) in ("Engine", "_make_proposer")}
    assert set(calls) == {"Engine", "_make_proposer"}
    for name, call in calls.items():
        value = _keyword(call, "exit_rules")
        assert isinstance(value, ast.Name) and value.id == "exit_rules", f"{name} does not get the one exit_rules object"


def test_the_proposer_did_not_hand_the_exit_rules_on():
    """``_make_proposer`` takes ``exit_rules`` (default ``None``, so every existing caller runs unchanged) and its closure passes it to
    ``_long_term_intents``; ``_long_term_intents`` builds the callable from the engine's own release-aware rule and gives it to the record."""
    tree = ast.parse(APP.read_text())
    make = _function(tree, "_make_proposer")
    params = {a.arg: d for a, d in zip(make.args.kwonlyargs, make.args.kw_defaults, strict=True)}
    assert "exit_rules" in params and isinstance(params["exit_rules"], ast.Constant) and params["exit_rules"].value is None
    inner = [n for n in ast.walk(make) if isinstance(n, ast.Call) and ast.unparse(n.func) == "_long_term_intents"]
    assert len(inner) == 1
    handed = _keyword(inner[0], "exit_rules")
    # the closure assigns its own local ``exit_rules`` (decay arithmetic), so it must not read the parameter by that name
    assert isinstance(handed, ast.Name) and handed.id == "engine_exit_rules"
    alias = [n for n in make.body if isinstance(n, ast.Assign) and ast.unparse(n) == "engine_exit_rules = exit_rules"]
    assert len(alias) == 1, "the parameter is not bound to the closure's name before `propose` is defined"
    intents_fn = _function(tree, "_long_term_intents")
    assert "exit_rules" in {a.arg for a in intents_fn.args.args + intents_fn.args.kwonlyargs}
    source = ast.unparse(intents_fn)
    assert "event_aware_rules" in source and "close_before_end_min" in source and "flatten_min_of" in source
    record_calls = [n for n in ast.walk(intents_fn) if isinstance(n, ast.Call) and ast.unparse(n.func) == "entry_record_for"]
    assert len(record_calls) == 1 and _keyword(record_calls[0], "flatten_min_of") is not None


def test_a_fault_in_the_reach_group_cost_the_other_groups(monkeypatch, caplog):
    """The reach function, and the engine's own flatten window it is handed, each made to raise: the intent is returned as it would have been
    (minus the reach key), the other groups are written, ``reach`` says the fault, and the cause is logged once however many cycles hit it."""
    def boom(*_a, **_k):
        raise RuntimeError("boom")

    for module, attr in ((record_module, "reachable_range"), (app_module, "event_aware_rules")):
        monkeypatch.setattr(record_module, "_FAULTS_LOGGED", set())
        clean, _, _ = _run(drive=_drive(), view=_view(), macd=_macd(), history=_History())
        with monkeypatch.context() as m:
            m.setattr(module, attr, boom)
            caplog.clear()
            with caplog.at_level(logging.ERROR):
                hit, _, _ = _run(drive=_drive(), view=_view(), macd=_macd(), history=_History())
                again, _, _ = _run(drive=_drive(), view=_view(), macd=_macd(), history=_History())
        assert _reach(hit) == {"fault": "RuntimeError: boom"} == _reach(again), attr
        assert [_without_reach(i) for i in hit] == [_without_reach(i) for i in clean], attr
        record = hit[0].meta["long_term"]["entry_record"]
        assert record["tape"]["open_px"] is not None and record["needed"]["needed_target_usd"] is not None, attr
        assert record["iv"]["atm_iv_rank"] == 0.88 and record["readings"]["drive"]["state"] == "veto", attr
        assert len([r for r in caplog.records if "long_term entry record" in r.getMessage()]) == 1, f"{attr}: once per cause"


def test_the_reach_group_asked_the_bar_book_a_second_time():
    """The tape is the series the direction read used: one ask, at the cycle's own clock, group on or off."""
    for switch in (True, False):
        for rules in (RULES, None):
            _, _, stage = _run(overrides={KEY: switch}, drive=_drive(), exit_rules=rules)
            assert stage.asked == [("1m", AT)], (switch, rules, stage.asked)


def test_the_reach_group_was_built_from_a_second_tape():
    """The group reads the series the direction read used: hand the proposer a tape whose newest close and whose volatility are its own."""
    from tests.test_long_term_bought_whatever_direction_the_opening_drive_read import StubBarStage
    from tests.test_long_term_compute import one_minute_bars

    calm = StubBarStage(one_minute_bars(DAY, [400.0] * 29 + [403.25]))
    wild = StubBarStage(one_minute_bars(DAY, [400.0 + (-1) ** i * 2.0 for i in range(29)] + [403.25]))
    calm_out, wild_out = _reach(_run(stage=calm)[0]), _reach(_run(stage=wild)[0])
    assert wild_out["sigma_1m"] > 5 * calm_out["sigma_1m"] > 0.0


def test_the_record_version_moved_and_inv04_read_every_order_as_broken():
    """The version stays 1: INV-04 (``daily_invariants``) reads any other version as a broken record. An entry order carrying a real ``reach``
    group beside the other four is held, not broken."""
    from tbot.research import daily_invariants as di
    from tests._daily_invariants_support import at, good_long_term

    assert record_module.ENTRY_RECORD_VERSION == 1
    intents, _, _ = _run(drive=_drive(), view=_view(), macd=_macd(), history=_History())
    record = json.loads(json.dumps(intents[0].meta["long_term"]["entry_record"], allow_nan=False))
    assert record["v"] == 1 and "reach" in record
    order = di.EntryOrder(order_id="o-reach", at=at(10, 0), event="filled", long_term=good_long_term(entry_record=record))
    result = di.judge_entry_orders(di.EntryOrders((order,), 0), day=at(10, 0).date(),
                                   settings={"cycle_seconds": 60, "long_term_entry_record_enabled": True})
    assert result.status == "held" and result.broken == 0, result.lines
    bumped = di.EntryOrder(order_id="o-v2", at=at(10, 0), event="filled", long_term=good_long_term(entry_record={**record, "v": 2}))
    broken = di.judge_entry_orders(di.EntryOrders((bumped,), 0), day=at(10, 0).date(),
                                   settings={"cycle_seconds": 60, "long_term_entry_record_enabled": True})
    assert broken.status != "held", "the premise of this test: a version other than 1 is read as broken"


def test_the_reach_switch_off_still_built_the_group(monkeypatch):
    """``REACH_GROUP_ENABLED = False`` is the one-edit rollback: no ``reach`` key on any record, every other group as it was."""
    monkeypatch.setattr(record_module, "REACH_GROUP_ENABLED", False)
    intents, _, _ = _run(drive=_drive(), view=_view(), macd=_macd(), history=_History())
    assert "reach" not in intents[0].meta["long_term"]["entry_record"]
    assert set(intents[0].meta["long_term"]["entry_record"]) == {"v", "at", "basis", "tape", "needed", "iv", "readings"}
    assert record_module.REACH_GROUP_ENABLED is False


def test_the_reach_group_added_no_order_site_or_setting():
    """The group is built from values the cycle holds: neither changed module names an order call, an ``OrderIntent`` or a settings key."""
    for name in ("src/tbot/paper_trading/compute/long_term_entry_record.py", "src/tbot/learning/long_term_entry_readings.py"):
        tree = ast.parse((ROOT / name).read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                called = ast.unparse(node.func)
                assert not called.endswith((".submit", "OrderIntent", ".place", ".cancel")), (name, called)
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                assert not node.value.startswith(("long_term_", "TBOT_")) or node.value == "long_term_entry_record_enabled", (name, node.value)


def test_the_proposer_shadowed_the_exit_rules_it_was_handed():
    """Through the REAL ``_make_proposer`` closure (not ``_long_term_intents`` called directly): ``propose`` assigns a local ``exit_rules`` of its
    own further down, so a closure that read the parameter by that name raised UnboundLocalError, the long_term proposer failed, and the cycle
    proposed no long_term order. The first build did exactly that (found by ``ruff`` F823, not by the tests above). The intent comes out, with the
    engine's own flatten window in its reach group."""
    config = load_config({"TBOT_LONG_TERM_ENABLED": "true"})
    result = CycleResult(at=AT, level=Level.L4_FULL, market_open=True)
    snapshot = ChainSnapshot(source="webull_chain", snapshot_ts=AT, ingest_ts=AT, spot=400.0, quotes=_quotes(DAY))
    odd = dataclasses.replace(RULES, close_before_end_min=25.0)
    propose = app_module._make_proposer(config, DashboardState(config=config), bar_stage=tape(DAY, AT, 401.0),
                                        long_term_log=LongTermLog(path=None), exit_rules=odd)
    intents = propose(snapshot, [], result)
    assert not [e for e in result.errors if "UnboundLocalError" in e or "long_term: the proposer raised" in e], result.errors
    ours = [i for i in intents if (i.meta or {}).get("strategy") == "long_term"]
    assert len(ours) == 1, result.errors
    out = ours[0].meta["long_term"]["entry_record"]["reach"]
    assert out["flatten_min"] == 25.0 and out["sale_at"] == "2026-11-10T15:35:00-05:00" and out["why"] is None
    bare = app_module._make_proposer(config, DashboardState(config=config), bar_stage=tape(DAY, AT, 401.0),
                                     long_term_log=LongTermLog(path=None))
    again = [i for i in bare(snapshot, [], CycleResult(at=AT, level=Level.L4_FULL, market_open=True))
             if (i.meta or {}).get("strategy") == "long_term"]
    assert len(again) == 1 and "flatten window was not handed" in again[0].meta["long_term"]["entry_record"]["reach"]["why"]
