"""The Tesla chart's route, Part P2 (7 Dec 2026): ``GET /api/tsla_chart`` (and its namespaced twin ``/api/paper_trading/tsla_chart``).

The route is thin: it reads what the loop published (``view.minute_tape`` and ``view.gate_inputs``) and the ledger's gate notes and fills on the private
read-only connection, once per published view, and hands both to ``tsla_chart_view``. These tests run the REAL app (``create_app``) over a real-schema
ledger in a temporary folder, at a frozen instant, on the recorded tape of Tue 24 Nov 2026 (``tests/_tsla_chart_support``). No network, no live data folder.
"""
from __future__ import annotations

import datetime as dt
import json
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from freezegun import freeze_time

from tbot.engine import CycleResult
from tbot.ops.health import Level
from tbot.web.api import DashboardState, create_app
from tests._tsla_chart_support import DAY, at, ledger, world
from tests.eod_review_fixture import add_rejection

ROOT = Path(__file__).resolve().parents[1]
NOW = at(DAY, "10:15") + dt.timedelta(seconds=45)


def _state(tmp_path, *, hhmm="10:15", with_ledger=True, with_inputs=True, config=None, notes=()):
    _view, tape, inp, fin = world(DAY, hhmm, with_inputs=with_inputs)
    Path(tmp_path).mkdir(parents=True, exist_ok=True)
    state = DashboardState()
    state.config = {"long_term_enabled": True, "long_term_entry_gate": "multi_tf", "cycle_seconds": 60} if config is None else config
    state.minute_tape = tape
    state.gate_inputs = inp
    if with_ledger:
        conn, _path = ledger(tmp_path)
        for when, code, detail in notes:
            add_rejection(conn, at=when, code=code, detail=detail)
        state.conn = conn
    state.publish_cycle(CycleResult(at=fin, level=Level.L4_FULL, market_open=True), marks={}, snapshot=None, clusters=[])
    return state, fin


def _get(client, path="/api/tsla_chart", when=NOW):
    with freeze_time(when):
        return client.get(path)


def _client(state):
    return TestClient(create_app(state))


# ----------------------------------------------------------------------------------------------------------------------- the route exists and answers
def test_the_chart_route_was_not_served(tmp_path):
    state, _fin = _state(tmp_path)
    c = _client(state)
    for path in ("/api/tsla_chart", "/api/paper_trading/tsla_chart"):
        r = _get(c, path)
        assert r.status_code == 200, f"{path} answered {r.status_code}"
        assert r.json()["available"] is True, r.json()


def test_the_namespaced_path_served_another_payload(tmp_path):
    state, _fin = _state(tmp_path)
    c = _client(state)
    assert _get(c, "/api/tsla_chart").json() == _get(c, "/api/paper_trading/tsla_chart").json()


def test_the_chart_route_was_a_write_route(tmp_path):
    """Read only (CLAUDE.md section 7): the route answers GET and nothing else."""
    state, _fin = _state(tmp_path)
    c = _client(state)
    for method in ("post", "put", "delete", "patch"):
        assert getattr(c, method)("/api/tsla_chart").status_code == 405, method
        assert getattr(c, method)("/api/paper_trading/tsla_chart").status_code == 405, method


def test_the_chart_route_was_not_classified_in_the_namespace():
    from tbot.web import api_namespace as ns

    assert ns.API_NAMESPACE["/api/tsla_chart"] == ns.PAPER_TRADING
    assert list(ns.API_NAMESPACE)[-1] == "/api/tsla_chart", "the brief puts the entry last"
    assert ns.namespaced_path("/api/tsla_chart") == "/api/paper_trading/tsla_chart"


def test_the_route_payload_differed_from_the_server_builders_output(tmp_path):
    """The golden was made from this very input (the tape of 24 Nov up to 10:15, the gate's prepared inputs); every key the route adds to the builder's output is
    the cycle's clock, and the series are the builder's own."""
    state, _fin = _state(tmp_path)
    got = _get(_client(state)).json()
    gold = json.loads((ROOT / "tests" / "fixtures" / "tsla_chart_payload_2026_12_07.json").read_text())
    for key in ("timeframes", "session", "a_signal", "inputs", "verdict_now", "open_px", "trigger_up", "trigger_down", "window", "bars_mode", "newest_bar_end", "tape_at"):
        assert got[key] == gold[key], key
    assert got["cycle_at"] == got["tape_at"] and got["cycle_seconds"] == 60.0
    assert got["gate"]["read"] is True and got["fills"]["read"] is True, "an empty ledger is read, and says nothing happened"
    assert got["gate"]["marks"] == [] and got["fills"]["marks"] == []


def test_the_gate_notes_of_the_ledger_never_reached_the_payload(tmp_path):
    """The gate's notes (rejection rows of the code LONG_TERM_F2_GATE) become the ticks; the route reads them for the tape's own session."""
    notes = [(at(DAY, "10:00") + dt.timedelta(seconds=38), "LONG_TERM_F2_GATE", "long_term: F2 gate: before_0950 (t 09:59 call, move +0.20%)"),
             (at(DAY, "10:05") + dt.timedelta(seconds=38), "LONG_TERM_F2_GATE", "long_term: F2 gate: passed (t 10:04 call, move +0.31%, D2 middle)"),
             (at(DAY - dt.timedelta(days=1), "10:05") + dt.timedelta(seconds=38), "LONG_TERM_F2_GATE", "long_term: F2 gate: passed (t 10:04 call, move +0.31%, D2 middle)")]
    state, _fin = _state(tmp_path, notes=notes)
    got = _get(_client(state)).json()
    marks = got["gate"]["marks"]
    assert [m["code"] for m in marks] == ["before_0950", "passed"], "only the tape's own session, in time order"
    assert marks[1]["kind"] == "pass" and marks[0]["kind"] == "window"
    assert marks[1]["t"].startswith("2026-11-24T10:04:00"), "the bar END the gate judged, as an ISO instant"


# ----------------------------------------------------------------------------------------------------------------------- once per published view
def test_the_chart_was_built_once_for_each_request(tmp_path, monkeypatch):
    """Two polls inside one cycle (or two browser tabs) cost one computation; a new published view costs another."""
    from tbot.paper_trading.web import tsla_chart_view as chart

    calls = {"core": 0, "ledger": 0}
    real_core, real_ledger = chart.chart_core, chart.read_chart_ledger

    def core(*a, **k):
        calls["core"] += 1
        return real_core(*a, **k)

    def led(*a, **k):
        calls["ledger"] += 1
        return real_ledger(*a, **k)

    monkeypatch.setattr(chart, "chart_core", core)
    monkeypatch.setattr(chart, "read_chart_ledger", led)
    state, fin = _state(tmp_path)
    c = _client(state)
    first = _get(c, when=NOW).json()
    second = _get(c, when=NOW + dt.timedelta(seconds=5)).json()
    assert calls == {"core": 1, "ledger": 1}, calls
    assert second["tape_age_s"] == pytest.approx(first["tape_age_s"] + 5.0), "the age is worked out for each request, never cached"
    state.publish_cycle(CycleResult(at=fin + dt.timedelta(minutes=1), level=Level.L4_FULL, market_open=True), marks={}, snapshot=None, clusters=[])
    _get(c, when=NOW + dt.timedelta(seconds=70))
    assert calls == {"core": 2, "ledger": 2}, "a new published view is a new computation"


def test_the_chart_day_was_the_request_clock_and_not_the_tape(tmp_path, monkeypatch):
    """The chart's day is the Eastern date of the newest bar of the published tape. A request the next evening, or on the weekend, for a view that has not changed
    (the loop has not published a new one) is the same computation: keyed by the request's own market date the cache missed and the ledger was read again on
    every day change (the first mutant run's survivor M29)."""
    from tbot.paper_trading.web import tsla_chart_view as chart

    calls = {"core": 0}
    real_core = chart.chart_core

    def core(*a, **k):
        calls["core"] += 1
        return real_core(*a, **k)

    monkeypatch.setattr(chart, "chart_core", core)
    state, _fin = _state(tmp_path)
    c = _client(state)
    _get(c, when=NOW)
    for days in (1, 2, 4):
        got = _get(c, when=NOW + dt.timedelta(days=days)).json()
        assert got["available"] is True and got["session"]["date"] == DAY.isoformat(), "the session of the tape, whatever day it is asked on"
    assert calls == {"core": 1}, "the chart was rebuilt because the request's date changed, though the published view did not"


def test_a_failed_ledger_read_was_cached_as_a_good_one(tmp_path, monkeypatch):
    """A ledger that cannot be read is said (`read: false` with its reason), the chart still draws, and the failure is retried on the next request."""
    from tbot.paper_trading.web import tsla_chart_view as chart

    calls = {"core": 0}
    real_core = chart.chart_core

    def core(*a, **k):
        calls["core"] += 1
        return real_core(*a, **k)

    monkeypatch.setattr(chart, "chart_core", core)
    state, _fin = _state(tmp_path, with_ledger=False)
    c = _client(state)
    got = _get(c).json()
    assert got["available"] is True and got["timeframes"]["1"]["end"], "the bars do not depend on the ledger"
    assert got["gate"]["read"] is False and "ledger" in got["gate"]["why"], got["gate"]
    assert got["fills"]["read"] is False and got["fills"]["marks"] == []
    _get(c)
    assert calls["core"] == 2, "a failed read is not kept"


def test_a_read_that_failed_inside_the_ledger_reader_was_cached_for_the_life_of_the_view(tmp_path, monkeypatch):
    """Chart fix round 1, note 4(b). ``read_chart_ledger`` swallows a failed statement and returns ``gate_ok=False``, so ``_ro_read`` said "ok" and the chart was
    cached with "the gate's rows could not be read" until the loop published a new view. A read that failed in either half is retried at the next request."""
    from tbot.paper_trading.web import tsla_chart_view as chart

    calls = {"gate": 0, "core": 0}
    real_core = chart.chart_core

    def boom(*_a, **_k):
        calls["gate"] += 1
        raise RuntimeError("database is locked")

    def core(*a, **k):
        calls["core"] += 1
        return real_core(*a, **k)

    monkeypatch.setattr(chart, "_gate_rows", boom)
    monkeypatch.setattr(chart, "chart_core", core)
    state, _fin = _state(tmp_path)
    c = _client(state)
    got = _get(c).json()
    assert got["gate"]["read"] is False and "RuntimeError" in got["gate"]["why"], got["gate"]
    _get(c)
    assert calls["core"] == 2 and calls["gate"] == 2, ("a failed read inside the ledger reader was kept", calls)


# ----------------------------------------------------------------------------------------------------------------------- unknown is said, never an empty chart
def test_a_cycle_with_no_tape_served_an_empty_chart_or_a_500():
    state = DashboardState()
    state.publish_cycle(CycleResult(at=NOW, level=Level.L4_FULL, market_open=True), marks={}, snapshot=None, clusters=[])
    r = _get(_client(state))
    assert r.status_code == 200
    body = r.json()
    assert body["available"] is False and "tape" in body["why"]
    assert "timeframes" not in body and "session" not in body


def test_a_bot_with_the_gate_off_drew_indicators_it_never_prepared(tmp_path):
    state, _fin = _state(tmp_path, with_inputs=False, config={"long_term_enabled": False, "long_term_entry_gate": "multi_tf", "cycle_seconds": 60})
    got = _get(_client(state)).json()
    assert got["available"] is True
    assert got["inputs"]["available"] is False and "long_term is off" in got["inputs"]["why"]
    assert got["timeframes"]["5"]["available"] is False and got["timeframes"]["5"]["why"]
    assert got["timeframes"]["5"]["end"], "the bars still draw; only the indicators are withheld"


def test_the_route_raised_when_the_view_builder_raised(tmp_path, monkeypatch):
    """A request never raises: a fault is `available: false` with its reason, status 200."""
    from tbot.paper_trading.web import tsla_chart_view as chart

    def boom(*_a, **_k):
        raise RuntimeError("planted")

    monkeypatch.setattr(chart, "chart_window", boom)
    state, _fin = _state(tmp_path)
    r = _get(_client(state))
    assert r.status_code == 200
    body = r.json()
    assert body["available"] is False and "RuntimeError" in body["why"]


def test_the_route_read_the_configured_cycle_for_its_stale_rule(tmp_path):
    """The loop's cadence is configurable: a tape 100 s old is current at 60 s cycles (under three cycles) and stale at 30 s cycles."""
    when = NOW + dt.timedelta(seconds=75)          # the cycle clock is 10:15:20; the request is 10:17:00: 100 s of cycle age
    s60, _ = _state(tmp_path / "a", config={"long_term_enabled": True, "long_term_entry_gate": "multi_tf", "cycle_seconds": 60})
    s30, _ = _state(tmp_path / "b", config={"long_term_enabled": True, "long_term_entry_gate": "multi_tf", "cycle_seconds": 30})
    a, b = _get(_client(s60), when=when).json(), _get(_client(s30), when=when).json()
    assert a["cycle_seconds"] == 60.0 and b["cycle_seconds"] == 30.0
    assert a["cycle_age_s"] == b["cycle_age_s"] == 100.0
    assert b["stale"] is True and "cycles" in b["stale_why"]
    assert "cycles" not in (a["stale_why"] or ""), "100 s is under three 60-second cycles"


def test_a_cycle_that_stopped_was_not_said_to_be_stale(tmp_path):
    """In session, a tape published 6 minutes ago is stale and the payload says so (the page prints it; the age is the request's)."""
    state, _fin = _state(tmp_path)
    got = _get(_client(state), when=NOW + dt.timedelta(minutes=6)).json()
    assert got["stale"] is True and got["stale_why"], got
    assert got["cycle_age_s"] > 300


# ----------------------------------------------------------------------------------------------------------------------- the web layer stays free of the gate
def test_the_web_layer_imported_the_gate_at_start():
    """The route imports the chart module when it runs; `tbot.web.api` itself must not load the gate (a guard keeps the web layer off the order path)."""
    code = ("import sys; import tbot.web.api; "
            "bad=[m for m in ('tbot.paper_trading.compute.long_term_entry_gate','tbot.paper_trading.web.tsla_chart_view') if m in sys.modules]; "
            "print(bad)")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=str(ROOT), timeout=120,
                         env={"PYTHONPATH": str(ROOT / "src"), "PATH": "/usr/bin:/bin"})
    assert out.returncode == 0, out.stderr[-800:]
    assert out.stdout.strip() == "[]", out.stdout
