"""The opening drive's test variants (arms N0, L1, L2) recorded nothing while the confidence gate
refused the drive (feature F8, 24 Nov 2026; brief ``docs/audit/research/drive-arms-record-while-
refused-2026-11-24.md``).

``shadow_arm_session`` held 21 rows and the last was dated 29 Oct 2026. Since 29 Oct the drive's
earned confidence is under the acting bar, so on every fire ``_opening_drive_intents`` refused it
at the confidence gate, staged the what-if row and returned ``[]`` -- BEFORE ``_stage_arms``, which
sits further down, after ``select_contract``. The arms were built to measure what the friction
ceiling hides, and they recorded only while the drive was allowed to act. On 23 Nov the gate
refused 227 of 249 usable cycles and the arms table held nothing.

The fix is one wrapper, ``_stage_arms_for_refusal``, called in the refusal branch right after
``_stage_confidence_refusal`` and before ``return []``. Shadow rows only; never an order. Every
test is named after the mistake it prevents.
"""
from __future__ import annotations

import ast
import dataclasses
import datetime as dt
import logging
import pathlib

import pytest

import tbot.app as app_module
from tbot.app import _make_proposer, build
from tbot.compute.timeto import market_date
from tbot.data.bars import Bar, BarSeries
from tbot.engine import CycleResult
from tbot.learning.earned import earned_confidence
from tbot.learning.tier_promotion import compute_eligibility
from tbot.market_calendar import session_for
from tbot.ops.health import Level
from tbot.storage import shadow as shadow_db
from tests.legacy_chart_gate import LEGACY_NO_CHART_GATE
from tests.legacy_entry_horizon import LEGACY_ENTRY_HORIZON
from tests.legacy_friday import LEGACY_FRIDAY
from tests.test_learn_arms_shadow import AT, FRESH
from tests.test_opening_drive import DAY as DRIVE_DAY
from tests.test_opening_drive import (
    WINDOW,
    _application,
    _drive_orders,
    _series,
)
from tests.test_opening_drive import (
    drive_chain as drive_chain_fixture,  # noqa: F401 -- the fixture, under its own name
)

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "tbot"
ARMS = shadow_db.ARM_SIGNALS
REFUSE = {"learning_act_threshold": 0.60}      # the drive's prior 0.55 is under it: every fire is refused


def _build(tmp_path, **extra):
    a = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    a.config["opening_drive_budget_share"] = 0.5
    a.config.update(LEGACY_ENTRY_HORIZON)
    a.config.update(LEGACY_NO_CHART_GATE)
    a.config.update(LEGACY_FRIDAY)
    a.config.update(REFUSE)
    a.config.update(extra)
    return a


@pytest.fixture(autouse=True)
def _fresh_arms_fault_log():
    """The once-per-hour fault log is process state: every test starts and ends with it empty."""
    if hasattr(app_module, "_arms_fault_log"):
        app_module._arms_fault_log.clear()
    yield
    if hasattr(app_module, "_arms_fault_log"):
        app_module._arms_fault_log.clear()


@pytest.fixture()
def app(tmp_path):
    a = _build(tmp_path)
    yield a
    a.close()


def _cycle(app, snapshot, *, at=AT, up=True, cooled_off=None):
    """The real proposer on a +/-0.50% open (the drive fires) at clock ``at``."""
    session = session_for(at.date())
    app.dashboard.intraday = BarSeries("TSLA", "5m", [
        Bar(ts=session.open, open=400.0, high=402.0 if up else 400.0,
            low=400.0 if up else 398.0, close=402.0 if up else 398.0, volume=500_000)])
    app.dashboard.regime = None
    app.dashboard.daily_closes = []
    snap = dataclasses.replace(snapshot, ingest_ts=FRESH.astimezone(dt.UTC))
    propose = _make_proposer(app.config, app.dashboard, app.dashboard.opening_drive_log)
    result = CycleResult(at=at, level=Level.L4_FULL, market_open=True)
    if cooled_off:
        result.cooled_off = dict(cooled_off)
    intents = propose(snap, [], result)
    return intents, result, snap


def _arm_rows(conn):
    return [r for r in shadow_db.load_shadow_predictions(conn) if r.signal in ARMS]


def _refusal_errors(result):
    return [e for e in result.errors if "threshold this desk is acting at" in e]


# ====================================== the mistake: the refusal branch returned before the arms
def test_a_confidence_refused_drive_staged_no_arms(app, snapshot):
    """The real proposer, the drive fires and the confidence gate refuses it: the cycle returns no
    intent (as it always did) AND the arms are staged, and the real recorder writes their rows,
    each one a counterfactual that no order can come from."""
    intents, result, snap = _cycle(app, snapshot)
    assert [i for i in intents if (i.meta or {}).get("strategy") == "opening_drive"] == []
    assert _refusal_errors(result), "the premise: the gate refused the drive"
    assert app.dashboard.arms is not None, "the arms were not staged on a refused cycle"
    assert app.dashboard.arms.cycle_at == result.at
    app._record_shadow_loop(result, snap)
    rows = _arm_rows(app.conn)
    assert 1 <= len(rows) <= 3
    assert {r.signal for r in rows} <= set(ARMS)
    assert all(r.risk_allowed is False for r in rows)
    sessions = shadow_db.load_arm_sessions(app.conn)
    assert len(sessions) == len(rows)
    assert {v["right"] for v in sessions.values()} == {"C"}
    # the arm row carries the refused confidence, the number the drive's own what-if row carries
    refused = app.dashboard.confidence_refused
    assert refused is not None and all(r.confidence == pytest.approx(refused.confidence)
                                       for r in rows)


def test_a_confidence_refused_drive_staged_no_arms_through_the_application(
        tmp_path, drive_chain_fixture):  # noqa: F811
    """The same, from ``Application.run_once``: the drive fires on the drive chain, the gate refuses
    it, no order is sent, and the arms table holds a row where it held none."""
    series = _series(DRIVE_DAY, open_px=400.0, last_px=402.40)
    app = _application(tmp_path, drive_chain_fixture, series,
                       env={"TBOT_LEARNING_ACT_THRESHOLD": "0.60"})
    try:
        result = app.run_once(WINDOW)
        assert not _drive_orders(result) and any("0.60" in e for e in result.errors)
        assert app.dashboard.arms is not None
        assert len(_arm_rows(app.conn)) >= 1
        assert app.conn.execute("SELECT COUNT(*) FROM shadow_arm_session").fetchone()[0] >= 1
    finally:
        app.close()


def test_the_arms_were_staged_every_refused_cycle_not_once_per_session_and_direction(
        app, snapshot, monkeypatch):
    """A 75-cycle refused day must not look like 75 observations: five refused fires a minute apart
    look at the book ONCE and write one row per arm; the other direction later is its own look."""
    looks = []
    real = app_module.arm_picks
    monkeypatch.setattr(app_module, "arm_picks", lambda *a, **k: looks.append(1) or real(*a, **k))
    for k in range(5):
        _, result, snap = _cycle(app, snapshot, at=AT + dt.timedelta(minutes=k), up=True)
        assert _refusal_errors(result)
        app._record_shadow_loop(result, snap)
    assert len(looks) == 1, "the book was re-read on every refused cycle"
    rows = _arm_rows(app.conn)
    assert rows and len(rows) <= 3 and {r.right for r in rows} == {"C"}
    first = len(rows)
    for k in range(5, 8):
        _, result, snap = _cycle(app, snapshot, at=AT + dt.timedelta(minutes=k), up=False)
        app._record_shadow_loop(result, snap)
    assert len(looks) == 2
    assert {r.right for r in _arm_rows(app.conn)} == {"C", "P"}
    assert len(_arm_rows(app.conn)) <= 2 * 3 and len(_arm_rows(app.conn)) > first


def test_a_restart_in_a_refused_session_wrote_the_arms_twice(tmp_path, snapshot):
    """After a restart the process has forgotten it already looked: it stages the session again on
    its next refused fire, and the table's own key (market date, signal, right) writes it once."""
    first = _build(tmp_path)
    _, result, snap = _cycle(first, snapshot)
    first._record_shadow_loop(result, snap)
    before = [(r.signal, r.occ_symbol, r.right) for r in _arm_rows(first.conn)]
    sessions = first.conn.execute("SELECT COUNT(*) FROM shadow_arm_session").fetchone()[0]
    assert before and sessions == len(before)
    first.close()

    second = _build(tmp_path)                                  # the restarted process
    try:
        assert second.dashboard.arm_sessions_done == set(), "the premise: the process forgot"
        _, result2, snap2 = _cycle(second, snapshot, at=AT + dt.timedelta(minutes=7))
        assert second.dashboard.arms is not None, "the restarted process did not stage again"
        second._record_shadow_loop(result2, snap2)
        after = [(r.signal, r.occ_symbol, r.right) for r in _arm_rows(second.conn)]
        assert sorted(after) == sorted(before), "the arms were written twice after a restart"
        assert second.conn.execute("SELECT COUNT(*) FROM shadow_arm_session").fetchone()[0] == sessions
    finally:
        second.close()


# ====================================== the branch must still refuse, whatever the arms do
def test_the_refusal_branch_still_returned_no_intent_after_the_arms_were_staged(
        tmp_path, snapshot, monkeypatch):
    """The gate's own return: the proposer's whole intent list, the cycle's errors and the chip the
    operator reads are the same with the arms staged, with the arms switched off and with the
    wrapper forced to raise."""
    def run(label, *, enabled=True, boom=False):
        a = _build(tmp_path / label, shadow_arms_enabled=enabled)
        try:
            with pytest.MonkeyPatch.context() as m:
                if boom:
                    def raising(*args, **kwargs):
                        raise RuntimeError("staging blew up")
                    m.setattr(app_module, "arm_picks", raising)
                intents, result, _ = _cycle(a, snapshot)
            return ([repr(i) for i in intents], list(result.errors), a.dashboard.opening_drive.why,
                    a.dashboard.arms is not None)
        finally:
            a.close()

    on = run("on")
    off = run("off", enabled=False)
    boom = run("boom", boom=True)
    assert on[3] is True and off[3] is False and boom[3] is False, (on[3], off[3], boom[3])
    assert on[:3] == off[:3] == boom[:3]
    assert [i for i in on[0] if "opening_drive" in i] == []
    assert any("threshold this desk is acting at" in e for e in on[1])


def test_a_fault_while_staging_the_arms_in_the_refusal_branch_raised_out_of_the_proposer(
        app, snapshot, monkeypatch, caplog):
    """A cycle never raises: a fault anywhere inside the wrapper -- before the arms are asked
    for (the budget, the held book, the float), inside them, or in the call itself -- logs a
    warning and costs only the arms."""
    for name in ("arm_picks", "drive_budget", "held_contracts", "_float_in_force", "_stage_arms"):
        app.dashboard.arm_sessions_done.clear()
        app.dashboard.arms = None
        app_module._arms_fault_log.clear()
        caplog.clear()
        with pytest.MonkeyPatch.context() as m:
            def raising(*args, _name=name, **kwargs):
                raise ValueError(f"{_name} blew up")
            m.setattr(app_module, name, raising)
            with caplog.at_level(logging.WARNING, logger="tbot.app"):
                intents, result, _ = _cycle(app, snapshot)
        assert [i for i in intents if (i.meta or {}).get("strategy") == "opening_drive"] == [], name
        assert _refusal_errors(result), name
        assert app.dashboard.arms is None, name
        assert app.dashboard.arm_sessions_done == set(), (
            f"a failed look was recorded as taken ({name})")
        assert any("could not stage the arms" in r.getMessage() for r in caplog.records), name


@pytest.mark.parametrize("fault", ["arm_picks", "drive_budget"])
def test_a_persistent_fault_in_the_arms_logged_a_traceback_on_every_refused_cycle(
        app, snapshot, monkeypatch, caplog, fault):
    """A fault that repeats (one odd quote that raises inside ``arm_picks``, a pricing bug, a book the wrapper cannot read) is not
    a taken look, so it repeats on every refused cycle: about 230 warnings a day with a traceback each. The first one keeps its
    traceback; the later ones are one line an hour with a count."""
    clock = [5000.0]
    monkeypatch.setattr(app_module, "_arms_fault_clock", lambda: clock[0])

    def raising(*args, **kwargs):
        raise ValueError("one odd quote")
    monkeypatch.setattr(app_module, fault, raising)

    def lines():
        return [r for r in caplog.records if "could not stage the arms" in r.getMessage()]

    with caplog.at_level(logging.WARNING, logger="tbot.app"):
        for k in range(5):
            _, result, _ = _cycle(app, snapshot, at=AT + dt.timedelta(minutes=k))
            assert _refusal_errors(result)
            clock[0] += 60.0
        assert len(lines()) == 1, "a persistent fault logged on every refused cycle"
        assert lines()[0].exc_info is not None and "one odd quote" in repr(lines()[0].exc_info[1])
        _cycle(app, snapshot, at=AT + dt.timedelta(minutes=5))
        assert len(lines()) == 1, "the hour had not passed"
        clock[0] += 3600.0
        _cycle(app, snapshot, at=AT + dt.timedelta(minutes=6))
        assert len(lines()) == 2
        again = lines()[1]
        assert again.exc_info is None and "6 such faults" in again.getMessage()
        assert "ValueError" in again.getMessage()
        _cycle(app, snapshot, at=AT + dt.timedelta(minutes=7))
        assert len(lines()) == 2
    assert app.dashboard.arms is None and app.dashboard.arm_sessions_done == set()


def test_one_fault_of_the_arms_hid_another_with_a_different_cause(app, snapshot, monkeypatch, caplog):
    """The once-an-hour rule is per place: a fault inside ``arm_picks`` does not silence a later fault of the wrapper's own reads
    (the first of each place keeps its traceback)."""
    real = app_module.arm_picks

    def raising(*args, **kwargs):
        raise ValueError("one odd quote")
    with caplog.at_level(logging.WARNING, logger="tbot.app"):
        monkeypatch.setattr(app_module, "arm_picks", raising)
        _cycle(app, snapshot, at=AT)
        monkeypatch.setattr(app_module, "arm_picks", real)
        monkeypatch.setattr(app_module, "drive_budget", raising)
        _cycle(app, snapshot, at=AT + dt.timedelta(minutes=1))
    lines = [r for r in caplog.records if "could not stage the arms" in r.getMessage()]
    assert len(lines) == 2 and all(r.exc_info is not None for r in lines)
    assert "refused cycle" not in lines[0].getMessage() and "refused cycle" in lines[1].getMessage()


def test_a_malformed_call_raised_out_of_the_refusal_arms_wrapper():
    """Called directly with inputs no cycle would hand it, the wrapper returns ``None`` and stages
    nothing: its ``try`` covers the whole body, the first read of the configuration included."""
    state = app_module.DashboardState()
    assert app_module._stage_arms_for_refusal(
        state, reading=None, snapshot=None, result=None, config=None, confidence=0.4,
        asof=dt.date(2026, 9, 3), view=None, surface=None) is None
    assert state.arms is None and state.arm_sessions_done == set()


def test_the_refusal_branch_arms_were_priced_on_another_clock_than_the_main_path(
        app, snapshot, monkeypatch):
    """``now`` for ``reprice`` is the main path's ``snapshot.ingest_ts``, not the refusal what-if's
    ``result.at``: every repricing the arms ask for in the refusal branch carries it. The two
    clocks are 15 minutes apart here, so a wrapper that took the other one fails."""
    seen = {"inside": False, "now": []}
    real_reprice, real_arm = app_module.reprice, app_module.arm_picks

    def spy_reprice(*args, **kwargs):
        if seen["inside"]:
            seen["now"].append(kwargs.get("now"))
        return real_reprice(*args, **kwargs)

    def spy_arm(*args, **kwargs):
        seen["inside"] = True
        try:
            return real_arm(*args, **kwargs)
        finally:
            seen["inside"] = False

    monkeypatch.setattr(app_module, "reprice", spy_reprice)
    monkeypatch.setattr(app_module, "arm_picks", spy_arm)
    _, result, snap = _cycle(app, snapshot)
    assert snap.ingest_ts != result.at
    assert seen["now"], "the guard is vacuous: the arms priced nothing"
    assert set(seen["now"]) == {snap.ingest_ts}, set(seen["now"])


def test_a_refused_cycles_arms_differed_from_the_arms_the_main_path_stages(tmp_path, snapshot):
    """The same book, the same fire: the arms staged while the drive is refused name the same
    contracts at the same limits as the arms staged when the drive is allowed to act, so the two
    series can be read together."""
    def staged(label, **extra):
        a = _build(tmp_path / label, **extra)
        try:
            _, result, _ = _cycle(a, snapshot)
            assert a.dashboard.arms is not None, label
            return [(r.arm, r.quote.occ_symbol, round(r.limit_price, 4), r.same_as)
                    for r in a.dashboard.arms.rows], result
        finally:
            a.close()

    refused, r1 = staged("refused")
    acting, r2 = staged("acting", learning_act_threshold=0.33)
    assert _refusal_errors(r1) and not _refusal_errors(r2)
    assert refused and acting, "the guard is vacuous: no arm priced a contract"
    # `same_as` may differ where the main path names the contract it really chose; the arms do not
    assert [row[:3] for row in refused] == [row[:3] for row in acting]


# ====================================== the lock, the tier gate and the earn-back path do not move
def test_the_drive_lock_or_the_tier_gate_moved_when_the_arms_were_staged(
        tmp_path, drive_chain_fixture):  # noqa: F811
    """Differential through ``Application.run_once`` with the drive in ``act`` mode and the gate
    refusing it: arms on and arms off send the same orders (none), write the same cycle errors and
    leave ``earned_confidence`` and the opening-drive record where they were."""
    def run(label, enabled):
        series = _series(DRIVE_DAY, open_px=400.0, last_px=402.40)
        a = _application(tmp_path / label, drive_chain_fixture, series,
                         env={"TBOT_LEARNING_ACT_THRESHOLD": "0.60",
                              "TBOT_SHADOW_ARMS_ENABLED": "true" if enabled else "false"})
        try:
            result = a.run_once(WINDOW)
            calib = getattr(a.dashboard, "calibration", None)
            earned = earned_confidence(
                app_module.OPENING_DRIVE, app_module.OPENING_DRIVE_CONFIDENCE,
                ((calib.path_performance or {}).get(app_module.OPENING_DRIVE)
                 if calib is not None else None),
                break_even=float(a.config.get("drive_break_even", 0.70)),
                judged=((getattr(calib, "judged_at_floor", None) or {}).get(
                    app_module.OPENING_DRIVE) if calib is not None else None))
            own = compute_eligibility(a.conn, "opening_drive", now=WINDOW)
            return ([repr(o.intent) for o in result.orders],
                    [e for e in result.errors if e.startswith("opening drive")],
                    (earned.confidence, earned.reason), repr(own),
                    a.dashboard.arms is not None)
        finally:
            a.close()

    on, off = run("on", True), run("off", False)
    assert on[4] is True and off[4] is False
    assert on[:4] == off[:4]
    assert on[0] == []


def test_the_arms_were_staged_twice_when_the_drive_was_allowed_to_act(app, snapshot, monkeypatch):
    """The earn-back override lets the drive act with the same low confidence: the cycle then takes
    the main path, which stages the arms once. The refusal branch is not run, so no cycle looks
    twice (and the key would make a second look a no-op anyway)."""
    calls = []
    real = app_module._stage_arms
    monkeypatch.setattr(app_module, "_stage_arms", lambda *a, **k: calls.append(1) or real(*a, **k))
    app.config["opening_drive_earn_back_override"] = True
    _, result, _ = _cycle(app, snapshot)
    assert not _refusal_errors(result), "the premise: the override let the drive act"
    assert len(calls) == 1
    assert app.dashboard.arms is not None


def test_the_arms_of_a_refused_cycle_lost_the_contract_the_drive_would_have_taken(
        tmp_path, snapshot, monkeypatch):
    """The arm rows say which arms name the contract the drive would have bought (``DRIVE`` in
    ``same_as``). In the refusal branch that contract is the one the what-if row names, handed to
    the arms as ``drive_occ``; with the what-if staged nothing, it is unknown (``None``), not a
    guess. The refused confidence is the arm row's confidence, and the budget is the drive's own."""
    seen = []
    real = app_module._stage_arms
    monkeypatch.setattr(app_module, "_stage_arms", lambda *a, **k: seen.append(k) or real(*a, **k))
    on = _build(tmp_path / "on")
    off = _build(tmp_path / "off", shadow_confidence_refusal_enabled=False)
    try:
        _cycle(on, snapshot)
        refused = on.dashboard.confidence_refused
        assert refused is not None and len(seen) == 1
        assert seen[0]["drive_occ"] == refused.quote.occ_symbol
        assert seen[0]["confidence"] == pytest.approx(refused.confidence)
        _cycle(off, snapshot)
        assert off.dashboard.confidence_refused is None and len(seen) == 2
        assert seen[1]["drive_occ"] is None
        assert seen[0]["budget"] == seen[1]["budget"] > 0
    finally:
        on.close()
        off.close()


def test_the_refusal_arms_named_a_contract_the_book_holds_or_the_engine_refuses(
        tmp_path, snapshot, monkeypatch):
    """The arms take the main path's exclusions: a contract the book already holds, and one the
    engine will refuse this tick for a re-buy cool-off, are handed to them and neither is named.
    The budget is the drive's own (``drive_budget`` on the cap R2 sizes off and the float in force)."""
    from tbot.broker.base import Fill
    from tbot.engine import CoolOff

    clean = _build(tmp_path / "clean")
    try:
        _cycle(clean, snapshot)
        picked = {r.quote.occ_symbol for r in clean.dashboard.arms.rows}
    finally:
        clean.close()
    assert picked, "the premise: the clean refused cycle staged an arm"
    target = sorted(picked)[0]

    seen = []
    real = app_module._stage_arms
    monkeypatch.setattr(app_module, "_stage_arms", lambda *a, **k: seen.append(k) or real(*a, **k))
    for label in ("held", "cooled"):
        a = _build(tmp_path / label)
        try:
            cooled = None
            if label == "held":
                a.dashboard.portfolio.apply_fill(
                    Fill(occ_symbol=target, quantity=1, price=1.0, fees=0.0, filled_at=AT,
                         venue="simulator"), fill_key="held")
            else:
                cooled = {target: CoolOff(kind="profit", free_at=None)}
            seen.clear()
            _cycle(a, snapshot, cooled_off=cooled)
            (kwargs,) = seen
            assert kwargs["held"] == (frozenset({target}) if label == "held" else frozenset()), label
            assert set(kwargs["cooled"]) == (set() if label == "held" else {target}), label
            want = app_module.drive_budget(
                a.config, app_module.affordable_cap(a.config, a.dashboard.portfolio, a.dashboard.marks),
                app_module._float_in_force(a.dashboard))
            assert kwargs["budget"] == want > 0, label
            named = ([r.quote.occ_symbol for r in a.dashboard.arms.rows]
                     if a.dashboard.arms is not None else [])
            assert target not in named, label
        finally:
            a.close()


def test_the_arms_waited_for_a_switch_that_is_not_theirs(tmp_path, snapshot):
    """Two independent keys: the arms' own switch stops them in the refusal branch, and the
    drive's what-if switch does not (the brief's open question 1: default yes)."""
    off = _build(tmp_path / "arms-off", shadow_arms_enabled=False)
    what_if_off = _build(tmp_path / "whatif-off", shadow_confidence_refusal_enabled=False)
    try:
        _cycle(off, snapshot)
        assert off.dashboard.arms is None and off.dashboard.arm_sessions_done == set()
        _, result, snap = _cycle(what_if_off, snapshot)
        assert what_if_off.dashboard.confidence_refused is None
        assert what_if_off.dashboard.arms is not None
        what_if_off._record_shadow_loop(result, snap)
        assert _arm_rows(what_if_off.conn)
        # the drive's own contract is unknown when its what-if row is off: no arm claims "DRIVE"
        assert all("DRIVE" not in r.same_as for r in what_if_off.dashboard.arms.rows)
    finally:
        off.close()
        what_if_off.close()


# ====================================== record only: no second path to an order
def _tree():
    return ast.parse((SRC / "app.py").read_text())


def _function(tree, name):
    return next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name)


def test_the_arms_in_the_refusal_branch_were_a_second_path_to_an_order():
    """The wrapper names no order, leg, side, submit or broker; the order sites of ``app.py`` are
    the base's (``broker.submit(`` 0, ``OrderIntent(`` 4); the arms are called from the refusal
    branch through the wrapper only, after the what-if and before ``return []``."""
    tree = _tree()
    wrapper = _function(tree, "_stage_arms_for_refusal")
    used = {n.id for n in ast.walk(wrapper) if isinstance(n, ast.Name)}
    used |= {n.attr for n in ast.walk(wrapper) if isinstance(n, ast.Attribute)}
    forbidden = {"OrderIntent", "Leg", "Side", "submit", "place_order", "Broker", "Verdict",
                 "RiskDecision", "evaluate"}
    assert not (used & forbidden), used & forbidden
    text = (SRC / "app.py").read_text()
    assert text.count("broker.submit(") == 0
    assert text.count("OrderIntent(") == 4

    drive = _function(tree, "_opening_drive_intents")
    arms_calls = [n for n in ast.walk(drive) if isinstance(n, ast.Call)
                  and getattr(n.func, "id", None) == "_stage_arms"]
    assert len(arms_calls) == 1, "the main path's one look at the arms moved or doubled"
    gate = next(n for n in ast.walk(drive) if isinstance(n, ast.If)
                and "act_threshold" in ast.unparse(n.test)
                and "earn_back_override" in ast.unparse(n.test))
    names = [getattr(c.func, "id", None) for stmt in gate.body for c in ast.walk(stmt)
             if isinstance(c, ast.Call)]
    assert names.count("_stage_arms_for_refusal") == 1
    assert names.index("_stage_confidence_refusal") < names.index("_stage_arms_for_refusal")
    assert isinstance(gate.body[-1], ast.Return) and ast.unparse(gate.body[-1]) == "return []"
    assert gate.body[-2].lineno < gate.body[-1].lineno
    assert "_stage_arms_for_refusal" in ast.unparse(gate.body[-2])


def test_the_arms_wrapper_read_the_drive_lock_or_the_tier_gate():
    """The wrapper reads no part of the drive's lock, its earned confidence, the tier gate or the
    earn-back override: it is handed the refused ``confidence`` and nothing else of the gate."""
    wrapper = _function(_tree(), "_stage_arms_for_refusal")
    body = wrapper.body[1:] if (wrapper.body and isinstance(wrapper.body[0], ast.Expr)
                                and isinstance(wrapper.body[0].value, ast.Constant)) else wrapper.body
    seen = set()
    for stmt in body:
        for n in ast.walk(stmt):
            if isinstance(n, ast.Name):
                seen.add(n.id)
            elif isinstance(n, ast.Attribute):
                seen.add(n.attr)
            elif isinstance(n, ast.Constant) and isinstance(n.value, str):
                seen.add(n.value)
    banned = {"earned_confidence", "judged_at_floor", "judged", "judged_unreadable",
              "lock_unreadable", "_drive_lock_unreadable", "_tier_blocks_submission",
              "opening_drive_earn_back_override", "opening_drive_mode", "calibration",
              "path_performance", "learning_loop", "decision_levels"}
    assert not (seen & banned), seen & banned


def test_the_wrapper_lived_inside_the_refusal_branch_and_never_ahead_of_the_gate():
    """The call is inside the gate's own ``if`` and not before it: a drive the gate lets through
    (no refusal) never reaches the wrapper, so no cycle stages the arms twice."""
    drive = _function(_tree(), "_opening_drive_intents")
    gate = next(n for n in ast.walk(drive) if isinstance(n, ast.If)
                and "act_threshold" in ast.unparse(n.test)
                and "earn_back_override" in ast.unparse(n.test))
    inside = {id(c) for stmt in gate.body for c in ast.walk(stmt)}
    wrapper_calls = [n for n in ast.walk(drive) if isinstance(n, ast.Call)
                     and getattr(n.func, "id", None) == "_stage_arms_for_refusal"]
    assert len(wrapper_calls) == 1 and id(wrapper_calls[0]) in inside


# ====================================== the arm rows of a refused drive are not the drive's trades
def test_an_arm_row_of_a_refused_drive_was_counted_as_the_drives_own_trade(tmp_path, snapshot):
    """Arm rows now exist for sessions in which the drive was refused. Resolve every row the
    refused cycle wrote as a win: the drive's own statistics (``graded_by_signal`` and the
    eligibility of ``opening_drive``) are byte-for-byte what they are with the arms switched off."""
    def stats(label, enabled):
        a = _build(tmp_path / label, shadow_arms_enabled=enabled)
        try:
            _, result, snap = _cycle(a, snapshot)
            a._record_shadow_loop(result, snap)
            rows = shadow_db.load_shadow_predictions(a.conn)
            for r in rows:
                shadow_db.resolve_prediction(
                    a.conn, r.id, exit_at=r.resolve_after, exit_price=r.entry_price + 1.0,
                    exit_source="book", pnl_dollars=100.0, pnl_pct=0.8, resolution="WIN")
            n_arms = len([r for r in rows if r.signal in ARMS])
            own = next((x for x in shadow_db.graded_by_signal(a.conn).by_signal
                        if x.signal == "opening_drive"), None)
            elig = compute_eligibility(a.conn, "opening_drive", now=result.at + dt.timedelta(hours=3))
            return n_arms, repr(own), repr(elig)
        finally:
            a.close()

    n_on, own_on, elig_on = stats("on", True)
    n_off, own_off, elig_off = stats("off", False)
    assert n_on >= 1 and n_off == 0, "the premise: arm rows exist on one side only"
    assert own_on == own_off
    assert elig_on == elig_off
    assert market_date(AT) == dt.date(2026, 9, 3)


# ====================================== the way back: one row that a bare sync must not delete
def test_the_arms_rollback_row_was_deleted_by_the_remedy_the_sync_tool_prints(capsys):
    """The built-in default of ``shadow_arms_enabled`` is ``True``, so the documented way back is a ROW
    at ``False``: a bare ``config_sync --apply`` deletes every row that disagrees with the default,
    which re-seeds ``True`` under the operator's rollback. A row of ``True`` (or of ``0``) is not a
    rollback and is not kept. Open question 4 of the brief, default yes."""
    from tbot.config import DEFAULTS, SHADOW_ARMS_ROLLBACK, load_config, standing_rollback_rows
    from tbot.storage import config_sync
    from tests.test_config_sync import _Rows, _Table

    key = "shadow_arms_enabled"
    assert {key: False} == SHADOW_ARMS_ROLLBACK and DEFAULTS[key] is True
    config = load_config(env={})
    rows = {key: False}
    assert standing_rollback_rows(config, rows) == {key}
    mirror = _Rows(dict(rows))
    code = config_sync.main(["--apply"], table=_Table(mirror=mirror), overlay=dict(rows))
    text = capsys.readouterr().out
    assert mirror.deleted == [] and code == 0, (mirror.deleted, text)
    assert "kept on purpose" in text and "Clear it with" not in text, text
    for other in (True, 0, None, "false", 1):
        assert standing_rollback_rows(config, {key: other}) == frozenset(), other
