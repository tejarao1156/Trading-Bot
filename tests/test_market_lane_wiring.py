"""F16 (24 Nov 2026): the market lane in the loop, the switch, the pin, the rollback row and the reach.

The lane is record only. It runs after the tick as a class-B tail step; it is off on a prod profile at
every door; its one row back survives a bare ``config_sync --apply``; the Switches page says what it is;
and nothing that trades can import it. Every test is named after the way it goes wrong and was proved red
by putting that mistake back (``HANDOFF.md``).

The mistakes: the lane running before the tick (a slow request in front of an exit); a raising lane
stopping the cycle; a lane forced with no room, or never forced; a prod profile, a mistyped profile or
real-money credentials running it; the boot saying nothing; a bare ``config_sync --apply`` deleting the
rollback row; a dead lane lowering the capability ladder (a registered source that is not healthy counts
as impaired and drops the ladder to L3, critical or not); the engine importing the lane.
"""
from __future__ import annotations

import ast
import datetime as dt
import json
import logging
import os
import subprocess
import sys
from pathlib import Path

import pytest
from macd_rsi_watch_support import FakeQuotes

import tbot
import tbot.app as app_module
from tbot.app import (
    TAIL_MAX_CONSECUTIVE_SKIPS,
    TAIL_NETWORK_MIN_ROOM_S,
    _build_market_lane,
    build,
)
from tbot.config import (
    DEFAULTS,
    MARKET_READING_PINNED,
    MARKET_READING_ROLLBACK,
    PROD_PINNED,
    enforce_profile,
    load_config,
    standing_rollback_rows,
)
from tbot.data.market_lane import MarketLane, MarketLaneGate
from tbot.ops.health import CapabilityLadder, Level, SourceRegistry
from tbot.storage import config_sync
from tbot.storage.config_sync import apply_overlay
from tbot.web import api as api_mod
from tests.test_cycle_tail_budget import Rig
from tests.test_quick_profit_fix_rollback import _Rows, _Table

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "tbot"
SWITCH = "market_reading_enabled"
PROD = {"TBOT_PROFILE": "prod"}


@pytest.fixture(autouse=True)
def _no_tbot_environment(monkeypatch):
    """This machine's own TBOT_ variables must not decide what a test reads. Not the suite's own
    ``TBOT_CHAIN_RATE_DIR`` (the conftest points it at a temporary folder, so that no test reads or
    writes the live bot's request window)."""
    for name in list(os.environ):
        if name.startswith("TBOT_") and name != "TBOT_CHAIN_RATE_DIR":
            monkeypatch.delenv(name)


@pytest.fixture()
def handler():
    """The application's own logger, because a caplog handler can be dropped by ``build``."""
    seen: list[logging.LogRecord] = []

    class _Keep(logging.Handler):
        def emit(self, record):
            seen.append(record)

    keep = _Keep(level=logging.DEBUG)
    app_module.log.addHandler(keep)
    old = app_module.log.level
    app_module.log.setLevel(logging.DEBUG)
    yield seen
    app_module.log.removeHandler(keep)
    app_module.log.setLevel(old)


def test_the_code_under_test_is_this_checkout():
    assert Path(tbot.__file__).resolve().is_relative_to(SRC.resolve().parent), tbot.__file__


# ============================================================================ the cycle
class _Lane:
    """A lane that records that it was called, and with how much room."""

    def __init__(self, calls: list) -> None:
        self.calls = calls
        self.rooms: list[float | None] = []

    def run_cycle(self, at, *, room_s=None):
        self.calls.append("lane.run_cycle")
        self.rooms.append(room_s)
        return {}


def _tick_spy(rig: Rig) -> None:
    real = rig.engine.tick

    def tick(at):
        rig.calls.append("tick")
        return real(at)

    rig.engine.tick = tick                          # type: ignore[method-assign]


def test_the_market_lane_ran_before_the_tick(monkeypatch):
    """The lane runs AFTER the tick, so a slow request can never sit in front of an exit or an entry,
    and after the watcher: the first call of each of the three, in ``run_once``."""
    rig = Rig(monkeypatch, tick_s=10.0)
    _tick_spy(rig)
    lane = _Lane(rig.calls)
    rig.app.market_lane = lane
    rig.cycle()
    assert "lane.run_cycle" in rig.calls, rig.calls
    order = [rig.calls.index(n) for n in ("tick", "_run_macd_rsi_watcher", "lane.run_cycle",
                                          "_settle_postmortems")]
    assert order == sorted(order), rig.calls
    # the room is handed through: a cycle of 60 s with a 10 s tick leaves about 47 s
    assert lane.rooms and lane.rooms[0] is not None and 40.0 < lane.rooms[0] < 48.0, lane.rooms


def test_the_market_lane_step_followed_the_watcher_in_the_source():
    import inspect
    import textwrap

    tree = ast.parse(textwrap.dedent(inspect.getsource(app_module.Application.run_once)))
    first: dict[str, int] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            first.setdefault(node.func.attr, node.lineno)
    order = ["tick", "_record_history", "_record_macd_rsi", "_run_macd_rsi_watcher",
             "_run_market_lane", "_settle_postmortems", "_record_observability", "_learn",
             "publish_cycle"]
    assert [n for n in order if n not in first] == []
    lines = [first[n] for n in order]
    assert lines == sorted(lines), {n: first[n] for n in order}


def test_a_market_lane_that_raised_stopped_the_cycle(monkeypatch, handler):
    rig = Rig(monkeypatch, tick_s=10.0)
    rig.app.market_lane = object()

    def boom(*a, **k):
        raise RuntimeError("the lane fell over")

    rig.app._run_market_lane = boom                 # type: ignore[method-assign]
    result = rig.cycle()
    assert result is not None
    for name in ("_settle_postmortems", "_record_observability", "_learn", "_mirror_ledger"):
        assert name in rig.calls, f"{name} was lost to a raising market lane"
    assert any("market lane failed" in r.getMessage() for r in handler)


def test_the_market_lane_ran_with_under_ten_seconds_left(monkeypatch):
    """A network step needs ``TAIL_NETWORK_MIN_ROOM_S`` of the cycle: with a 55 s tick (2 s of room
    after the reserve) the lane is skipped, and one with room runs."""
    late = Rig(monkeypatch, tick_s=55.0)
    lane = _Lane(late.calls)
    late.app.market_lane = lane
    late.cycle()
    assert "lane.run_cycle" not in late.calls, "the lane ran with 2 s of room"

    edge = 60.0 - app_module.TAIL_RESERVE_S - TAIL_NETWORK_MIN_ROOM_S
    ok = Rig(monkeypatch, tick_s=edge - 0.5)
    ok.app.market_lane = _Lane(ok.calls)
    ok.cycle()
    assert "lane.run_cycle" in ok.calls


def test_a_skipped_market_lane_was_never_forced(monkeypatch):
    """Resumable: skipped ``TAIL_MAX_CONSECUTIVE_SKIPS`` cycles in a row, then run on the next one
    (the next request asks for the minutes it missed, up to the venue's 1,200), and the count starts
    again. Without the force a host whose every tick is late would leave a hole in the tape for ever."""
    rig = Rig(monkeypatch, tick_s=58.0)
    rig.app.market_lane = _Lane(rig.calls)
    ran_on = []
    for n in range(1, TAIL_MAX_CONSECUTIVE_SKIPS + 3):
        rig.calls.clear()
        rig.cycle()
        if "lane.run_cycle" in rig.calls:
            ran_on.append(n)
    assert ran_on == [TAIL_MAX_CONSECUTIVE_SKIPS + 1], ran_on


def test_a_market_lane_streak_leaked_into_the_watchers(monkeypatch):
    """Each step keeps its own count of skips."""
    rig = Rig(monkeypatch, tick_s=58.0)
    rig.app.market_lane = _Lane(rig.calls)
    for _ in range(TAIL_MAX_CONSECUTIVE_SKIPS):
        rig.cycle()
    streaks = rig.app._tail_streaks
    assert streaks.get("market_lane") == TAIL_MAX_CONSECUTIVE_SKIPS
    assert streaks.get("market_lane") == streaks.get("watcher")      # both skipped in step, counted apart
    assert "market_lane" in streaks and "watcher" in streaks


def test_the_market_lane_step_was_missing_from_the_cycle_late_line(monkeypatch, handler):
    """A slow lane is named in the one ``cycle_late:`` line (the step name), as the watcher is."""
    rig = Rig(monkeypatch, tick_s=58.0)
    rig.app.market_lane = _Lane(rig.calls)
    rig.cycle()
    late = [r.getMessage() for r in handler if r.getMessage().startswith("cycle_late:")]
    assert late and "market_lane" in late[0], late


def test_a_cycle_with_no_lane_called_one(monkeypatch):
    rig = Rig(monkeypatch, tick_s=10.0)
    assert rig.app.market_lane is None
    rig.cycle()
    assert "lane.run_cycle" not in rig.calls
    assert rig.app._tail_streaks.get("market_lane", 0) == 0


# ====================================================================== the capability ladder
def test_a_dead_market_lane_changed_the_capability_level(tmp_path):
    """The brief asked for a non-critical ``market_bars`` health row so that a dead lane would not
    lower the capability level. A registered source that is not HEALTHY or UNKNOWN is *impaired* whether
    or not it is critical: the ladder drops to L3, which caps confidence at 0.75 for every strategy,
    ``long_term``'s real paper trades included. So the lane registers nothing. This test holds both
    halves: the premise (a registered non-critical dead source lowers the level), and the lane
    (running dead for hours leaves the registry and the level alone)."""
    now = dt.datetime(2026, 11, 24, 15, 0, tzinfo=dt.UTC)
    healthy = SourceRegistry()
    row = healthy.register("webull_chain", critical=True, expected_gap_s=60.0)
    row.record_success(now, content_ts=now)

    # the premise
    with_row = SourceRegistry()
    with_row.register("webull_chain", critical=True, expected_gap_s=60.0).record_success(
        now, content_ts=now)
    dead = with_row.register("market_bars", critical=False, expected_gap_s=120.0, sparse=False)
    for _ in range(6):
        dead.record_failure(now, "no answer")
    ladder = CapabilityLadder(with_row)
    for _ in range(3):
        ladder.evaluate(now, market_open=True)
    assert ladder.level is Level.L3_REDUCED, "the premise changed: re-read the brief's health row"

    # the lane: dead for hours, and the registry and the ladder are as they were
    class _Dead:
        def market_bars_fetch(self, *a, **k):
            return None

        def market_bars_breaker_reason(self):
            return None

    lane = MarketLane(quotes=_Dead(), recorder=None,
                      gate=MarketLaneGate(tmp_path / "rate"))
    for k in range(10):
        lane.run_cycle(dt.datetime(2026, 11, 24, 15, 0, tzinfo=dt.UTC) + dt.timedelta(minutes=k))
    assert set(healthy.sources) == {"webull_chain"}
    ladder2 = CapabilityLadder(healthy)
    for _ in range(3):
        ladder2.evaluate(now, market_open=True)
    assert ladder2.level is Level.L4_FULL
    # and the source of the registration in the app is not the lane
    tree = ast.parse((SRC / "data" / "market_lane.py").read_text())
    calls = {n.func.attr for n in ast.walk(tree)
             if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
    assert "register" not in calls and "record_failure" not in calls
    imported = {a.name for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom))
                for a in n.names}
    assert "SourceRegistry" not in imported and "SourceHealth" not in imported


# ==================================================================== the boot line, the reasons
class _Quotes:
    def market_bars_fetch(self, *a, **k): ...

    def market_bars_breaker_reason(self):
        return None

    def bar_breaker_reason(self):
        return None


class _Stage:
    def __init__(self, mode: str) -> None:
        self.mode = mode


def _cfg(tmp_path, **kw) -> dict:
    return {"market_reading_enabled": True, "data_dir": str(tmp_path), **kw}


def test_the_boot_never_reported_the_market_lane(tmp_path, handler):
    """On and off, the boot says it, with the reason: a lane that is silently absent is the defect."""
    lane = _build_market_lane(_cfg(tmp_path), _Quotes(), None, _Stage("on"),
                              read_only=False, env={})
    assert isinstance(lane, MarketLane)
    text = [r.getMessage() for r in handler if r.getMessage().startswith("market lane:")]
    assert len(text) == 1 and text[0].startswith("market lane: ON, record only"), text
    for needle in ("places no order", "SPY and QQQ", "ONE batched request", "8 s wall",
                   "its own breaker", "TSLA-only", "NOT a measured edge",
                   "set market_reading_enabled to false, then restart"):
        assert needle in text[0], needle

    cases = [
        (dict(cfg=_cfg(tmp_path, market_reading_enabled=False)), "market_reading_enabled is not true"),
        (dict(cfg=_cfg(tmp_path), read_only=True), "reporting process"),
        (dict(cfg=_cfg(tmp_path), env=PROD), "prod profile"),
        (dict(cfg=_cfg(tmp_path), quotes=None), "no Webull data reader"),
        (dict(cfg=_cfg(tmp_path), stage=_Stage("off")), "TBOT_WEBULL_BARS is off"),
        (dict(cfg=_cfg(tmp_path), quotes=object()), "no market lane"),
        (dict(cfg={"market_reading_enabled": True}), "no data folder"),
    ]
    for kw, why in cases:
        handler.clear()
        got = _build_market_lane(
            kw["cfg"], kw["quotes"] if "quotes" in kw else _Quotes(), None,
            kw.get("stage", _Stage("on")), read_only=kw.get("read_only", False),
            env=kw.get("env", {}))
        assert got is None, why
        said = [r.getMessage() for r in handler if r.getMessage().startswith("market lane:")]
        assert len(said) == 1 and said[0].startswith("market lane: OFF (") and why in said[0], said


def test_the_market_lane_built_with_the_chain_and_bars_holds_wired(tmp_path):
    held = {"chain": None, "bars": None}

    class _Chain:
        def hold_reason(self):
            return held["chain"]

    class _Q(_Quotes):
        def bar_breaker_reason(self):
            return held["bars"]

    lane = _build_market_lane(_cfg(tmp_path), _Q(), _Chain(), _Stage("on"), read_only=False, env={})
    at = dt.datetime(2026, 11, 24, 15, 30, tzinfo=dt.UTC)
    assert lane.gate.check(at) is None
    held["chain"] = "breaker open"
    assert "the TSLA chain is held" in lane.gate.check(at)
    held["chain"], held["bars"] = None, "429"
    assert "the TSLA bars reader is held" in lane.gate.check(at)


def test_a_prod_host_booted_with_the_market_lane_on(tmp_path):
    """Through the boot, not the function."""
    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true", **PROD,
                 "TBOT_MARKET_READING_ENABLED": "true"})
    try:
        assert app.config["profile"] == "prod" and app.config[SWITCH] is False
        assert app.market_lane is None
    finally:
        app.close()


def test_a_paper_host_with_no_reader_built_no_lane(tmp_path):
    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        assert app.config[SWITCH] is True
        assert app.market_lane is None              # no Webull credentials in the suite: nothing to ask
    finally:
        app.close()


# ================================================================== built, and called
class _BuildReader(FakeQuotes):
    """The shared Webull reader as ``build`` wants it: the overlay, the TSLA bars, the watcher's lane and
    the market lane. It records every request the lane would send."""

    def __init__(self) -> None:
        super().__init__({})
        self.market_calls: list = []

    def overlays(self, symbols):
        return {}

    def stock_bars_fetch(self, symbol, count=200, *, now, end_time=None):
        return None

    def bar_breaker_reason(self):
        return None

    def market_bars_fetch(self, symbols, count=200, *, now):
        self.market_calls.append((tuple(symbols), count))
        return None

    def market_bars_breaker_reason(self):
        return None


def _boot(tmp_path, env=None, **kw):
    return build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "false", "TBOT_WEBULL_BARS": "on",
                  **(env or {})}, **kw)


def test_the_market_lane_was_built_and_never_called(tmp_path):
    """The call path from the entry point: ``build`` makes the lane and hands it to the application,
    ``run_once`` calls it exactly once, after the tick, inside its own ``try`` that logs and does not
    re-raise. A component that is built, tested and never called is not a feature."""
    import inspect
    import textwrap

    build_src = inspect.getsource(build)
    assert "_build_market_lane(" in build_src and "market_lane=market_lane" in build_src
    run = ast.parse(textwrap.dedent(inspect.getsource(app_module.Application.run_once)))
    calls = [(n.lineno, ast.unparse(n)) for n in ast.walk(run) if isinstance(n, ast.Call)]
    lane = [ln for ln, text in calls if text.startswith("self._run_market_lane(")]
    tick = [ln for ln, text in calls if ".tick(" in text]
    assert len(lane) == 1 and tick and lane[0] > max(tick), (lane, tick)
    tries = [n for n in ast.walk(run) if isinstance(n, ast.Try)
             and any(isinstance(c, ast.Call) and ast.unparse(c).startswith("self._run_market_lane(")
                     for b in n.body for c in ast.walk(b))]
    assert len(tries) == 1
    handler_ = tries[0].handlers[0]
    assert ast.unparse(handler_.type) == "Exception"
    assert not any(isinstance(n, ast.Raise) for n in ast.walk(handler_))
    assert "log.exception" in ast.unparse(handler_)
    method = ast.unparse(ast.parse(textwrap.dedent(inspect.getsource(app_module.Application._run_market_lane))))
    assert "lane.run_cycle(at)" in method and "if lane is not None" in method

    # and through the real build: the lane lands on the application with the reader's breaker wired
    reader = _BuildReader()
    app = _boot(tmp_path / "paper", quotes_source=reader)
    try:
        assert isinstance(app.market_lane, MarketLane)
        assert app.market_lane.gate._tsla_bars_hold == reader.bar_breaker_reason
        assert app.market_lane.gate._own_hold == reader.market_bars_breaker_reason
        assert app.macd_rsi_watcher is not None and app.market_lane is not app.macd_rsi_watcher
        assert reader.market_calls == [], "building the lane sent a request"
    finally:
        app.close()


@pytest.mark.parametrize("label", ["switched off", "a prod profile", "real-money credentials",
                                   "a reporting process", "the bar switch off", "no reader",
                                   "a reader without the lane"])
def test_the_market_lane_was_built_where_it_must_not_be(tmp_path, label):
    class NoLane:
        def overlays(self, symbols):
            return {}

        def stock_bars_fetch(self, symbol, count=200, *, now, end_time=None):
            return None

        def bar_breaker_reason(self):
            return None

    reader = _BuildReader()
    env, kw = {}, {"quotes_source": reader}
    if label == "switched off":
        env = {"TBOT_MARKET_READING_ENABLED": "false"}
    elif label == "a prod profile":
        env = {"TBOT_PROFILE": "prod"}
    elif label == "real-money credentials":
        env = {"IBKR_ACCOUNT": "set"}
    elif label == "a reporting process":
        kw["read_only"] = True
    elif label == "the bar switch off":
        env = {"TBOT_WEBULL_BARS": "off"}
    elif label == "no reader":
        kw = {}
    else:
        kw = {"quotes_source": NoLane()}
    app = _boot(tmp_path / label.replace(" ", "_"), env, **kw)
    try:
        assert app.market_lane is None, label
        assert reader.market_calls == []
    finally:
        app.close()


# ============================================================================== the pin
@pytest.mark.parametrize("asked", [True, False])
def test_the_prod_profile_ran_the_market_lane(asked):
    """A prod profile (``TBOT_PROFILE=prod``, a mistyped profile, or any real-money venue's
    credentials) runs the switch OFF through the loader, a settings row and the boot's own call,
    whatever a row or a line says, and a ``0`` or a string is replaced."""
    assert MARKET_READING_PINNED == {SWITCH: False}
    assert set(MARKET_READING_PINNED).isdisjoint(PROD_PINNED)
    for env in (dict(PROD), {"TBOT_PROFILE": "paper", "HOOD_USERNAME": "set"},
                {"TBOT_PROFILE": "paper", "IBKR_ACCOUNT": "set"}, {"TBOT_PROFILE": "production"}):
        cfg = load_config(env=env)
        assert cfg["profile"] == "prod" and cfg[SWITCH] is False, env
        line = {**env, "TBOT_MARKET_READING_ENABLED": str(asked).lower()}
        assert load_config(env=line)[SWITCH] is False, line
    paper = load_config(env={})
    merged = apply_overlay(paper, {SWITCH: asked}, env=dict(PROD))
    assert merged["profile"] == "prod" and merged[SWITCH] is False
    for odd in (1, 0, "true", "false", 1.0):
        assert enforce_profile({**paper, SWITCH: odd}, dict(PROD))[SWITCH] is False, odd


def test_the_paper_account_kept_the_market_lane_it_was_given():
    paper = load_config(env={})
    assert paper["profile"] == "paper" and paper[SWITCH] is True and DEFAULTS[SWITCH] is True
    assert apply_overlay(paper, {SWITCH: False}, env={})[SWITCH] is False
    assert load_config(env={"TBOT_MARKET_READING_ENABLED": "false"})[SWITCH] is False


def test_the_market_reading_rollback_row_was_deleted_by_the_remedy_the_sync_tool_prints(capsys):
    """The built-in default (ON) IS the paper decision, so the way back is a ROW at False, and a
    bare ``config_sync --apply`` deletes every row that disagrees with the default, which would
    re-seed ON and silently undo the rollback."""
    assert MARKET_READING_ROLLBACK == {SWITCH: False}
    config = load_config(env={})
    rows = {SWITCH: False}
    assert SWITCH in standing_rollback_rows(config, rows)
    mirror = _Rows(dict(rows))
    code = config_sync.main(["--apply"], table=_Table(mirror=mirror), overlay=dict(rows))
    text = capsys.readouterr().out
    assert mirror.deleted == [] and code == 0, (mirror.deleted, text)
    assert "kept on purpose" in text
    assert SWITCH not in standing_rollback_rows(config, {SWITCH: 0})      # judged with `is`


def test_the_switches_page_said_nothing_about_the_market_lane():
    import re

    text = api_mod._SWITCH_WHAT.get(SWITCH, "")
    assert "no order" in text.lower() and "not a measured edge" in text.lower()
    assert "prod profile" in text and "SPY and QQQ" in text
    assert ";" not in text and "—" not in text
    for sentence in re.split(r"(?<=\.)\s+(?=[A-Z])", text.strip()):          # ASD-STE100 limits
        limit = 20 if sentence.startswith("To ") else 25
        assert len(sentence.split()) <= limit, (len(sentence.split()), sentence)
    assert not any(w in text.lower() for w in ("profitable", "makes money", "guaranteed"))
    now = dt.datetime(2026, 11, 24, 12, 0, tzinfo=dt.UTC)
    config = {**load_config(env={}), "data_dir": "/nonexistent-for-the-test"}
    body = api_mod._switches_payload(api_mod.DashboardState(config=config), now)
    row = {r["name"]: r for r in body["rows"] if r["kind"] == "config"}[SWITCH]
    assert row["state"] == "ON" and row["env"] == "TBOT_MARKET_READING_ENABLED"
    assert "no description" not in row["what"].lower()


def test_the_market_reading_key_has_no_reader_in_src():
    """Built and never called is not a feature: the switch is a string constant read in ``src``
    outside the file that declares it."""
    declared = {SRC / "config.py"}
    seen = False
    for path in SRC.rglob("*.py"):
        if path in declared:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and node.value == SWITCH:
                seen = True
    assert seen


# ============================================================================== the reach
def test_the_market_reading_reached_the_live_desk():
    """Nothing that trades imports the lane: only ``tbot.app`` wires it. Read as import statements
    over all of ``src``, and as the import closure of the engine in a fresh interpreter."""
    importers = set()
    for path in SRC.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                base = node.module or ""
                names = [base, *[f"{base}.{a.name}" for a in node.names]]
            if any(n == "tbot.data.market_lane" or n.startswith("tbot.data.market_lane.")
                   for n in names):
                importers.add(path.relative_to(SRC).as_posix())
    assert importers == {"app.py"}, importers

    code = ("import sys, json\n"
            "import tbot.engine, tbot.risk.rules, tbot.paper_trading.compute.long_term\n"
            "import tbot.shadow_learning.compute.signal_desk\n"
            "print(json.dumps(sorted(m for m in sys.modules if m.startswith('tbot.data.market_lane'))))\n")
    env = {**os.environ, "PYTHONPATH": str(SRC.parent)}
    out = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True,
                         env={k: v for k, v in env.items() if k in ("PATH", "HOME", "PYTHONPATH")},
                         cwd=str(ROOT), check=True)
    assert json.loads(out.stdout.strip().splitlines()[-1]) == [], out.stdout


def test_the_market_lane_guard_lists_disagreed():
    """The lane's lists and the watcher's lists are different lists: the lane asks SPY and QQQ in
    ``US_ETF``; the watcher's door stays TSLA and ``US_STOCK`` (N13)."""
    from tbot.data.watch_bars import SYMBOL_CATEGORY
    from tbot.data.webull_quotes import (
        MARKET_BARS_CATEGORY,
        MARKET_BARS_SYMBOLS,
        SHADOW_BARS_CATEGORIES,
        SHADOW_BARS_SYMBOLS,
    )
    from tbot.shadow_learning.compute.macd_rsi_watch import WATCHED_SYMBOLS

    assert set(MARKET_BARS_SYMBOLS).isdisjoint(SHADOW_BARS_SYMBOLS)
    assert MARKET_BARS_CATEGORY not in SHADOW_BARS_CATEGORIES
    assert WATCHED_SYMBOLS == ("TSLA",) and set(SYMBOL_CATEGORY) == {"TSLA"}
    for text_path in ("data/watch_bars.py", "shadow_learning/research/macd_rsi_watcher.py"):
        text = (SRC / text_path).read_text()
        assert "market_lane" not in text and "market_bars" not in text, text_path
