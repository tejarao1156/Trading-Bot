"""PROFIT-TURN, the chart-reading exit: a rung that is switched on has to be able to fire.

The operator, 13 Oct 2026, about 13:20 ET, in his own words: "It has to look into the graphs it has
to look into graphs and everything before it makes trade that is what I'm trying to say and it
doesn't have to be a hard 50% we will never reach 50 percent so whenever you think it is going up
and if you think that it's going down you have to sell it". (One early message put the exit at
the moment it might go up, where every later message said down; it was read as down.)
``ExitReason.TREND`` and ``donchian_trend_verdict`` were
written, tested and switched off on 24 Sep; the wiring audit of 13 Oct found that switching
``ExitRules.trend_mode`` to "act" alone was a SILENT NO-OP on base_tsla 9e5245d: no production code set
the mode, no key existed, the engine never built a verdict and never passed ``trend_verdict=``, and
the bar source had no caller. A rung that is switched on and cannot fire is the outcome the operator
has been burned by twice in one day.

What is built: the key ``exit_trend_mode`` ("act" on paper, "off" pinned on prod), the producer
(``Engine._trend_verdict``, fed by ``Engine.fetch_bars`` = the Webull bar book the drive reads), and
the guards the rung already had (profit-only, a closed bar at least 60 s old, an unreadable or stale
book never fires it and never raises). What is NOT claimed: the repository's 2,014-session study
found reversal exits worse than a plain hold, and the exit replay found no MACD or RSI exit robust;
the operator decided anyway and this is built to be measured.

Every test is named after the mistake it prevents.
"""
from __future__ import annotations

import ast
import dataclasses
import datetime as dt
import inspect
import json
import logging
import os
import pathlib
from dataclasses import replace

import pytest

from tbot.config import DEFAULTS, PROD_PINNED, load_config, standing_rollback_rows
from tbot.data.bars import Bar, BarSeries
from tbot.risk.exits import ExitReason, ExitRules, should_exit
from tbot.storage import config_sync
from tbot.storage.config_sync import apply_overlay
from tbot.storage.config_table import validate_overlay
from tests.test_exits_and_marks import _engine
from tests.test_profit_turn import (
    E_OCC,
    E_T0,
    OLD,
    PROD,
    SRC,
    Rig,
    _at,
    _q,
)

KEY = "exit_trend_mode"
ACT = replace(OLD, trend_mode="act")


@pytest.fixture(autouse=True)
def _no_tbot_environment(monkeypatch):
    for name in list(os.environ):
        if name.startswith("TBOT_"):
            monkeypatch.delenv(name)


# ------------------------------------------------------------------------------ the chart
def _bars(closes_by_minute: dict[dt.datetime, float]) -> BarSeries:
    """A 1-minute series, ``ts`` the bar's OPEN (the vendor convention ``Bar`` documents)."""
    rows = [Bar(ts=ts, open=c, high=c, low=c, close=c, volume=1000.0)
            for ts, c in sorted(closes_by_minute.items())]
    return BarSeries("TSLA", "1m", rows)


def _falling_chart(*, last: dt.datetime | None = None, flat: float = 350.0) -> BarSeries:
    """Flat at 350 from 10:30 through 10:57, then 349.0 (a new 10-bar low) at 10:58 and 348.5 at
    10:59 -- the lot is a CALL filled at 10:48, so eleven post-entry bars and an adverse edge."""
    start = E_T0 - dt.timedelta(minutes=18)                  # 10:30
    closes = {start + dt.timedelta(minutes=i): flat for i in range(28)}       # 10:30 .. 10:57
    closes[start + dt.timedelta(minutes=28)] = flat - 1.0                      # 10:58
    closes[start + dt.timedelta(minutes=29)] = flat - 1.5                      # 10:59
    series = _bars(closes)
    if last is not None:
        series = BarSeries("TSLA", "1m", [b for b in series.bars if b.ts <= last])
    return series


class _Feed:
    """A ``fetch_bars`` that counts how often it is asked and may be told to fail."""

    def __init__(self, series, *, boom: bool = False):
        self.series, self.boom, self.calls = series, boom, 0

    def __call__(self, now):
        self.calls += 1
        if self.boom:
            raise RuntimeError("the bar feed blew up")
        return self.series


def _run(rig, ks, bid=1.22):
    return [rig.cycle(k, bid) for k in ks]


# ================================================================== the named regressions
def test_a_trend_mode_switch_with_no_verdict_producer_was_a_noop(tmp_path):
    """The audit's DEAD item 1. Three states of the same switch, through the real exit stage:

    * ``trend_mode="act"`` with the producer wired (a bar feed whose closed bars break the
      10-bar channel against a call that is IN PROFIT): the lot is sold, reason ``trend``;
    * ``trend_mode="act"`` and NO bar source: nothing fires, and the exit look says the rung had
      no chart to read (a rung that cannot fire says so);
    * ``trend_mode="off"`` with the bars present: not even read.

    And the structural half: the engine's one ``should_exit`` call passes ``trend_verdict``
    from ``donchian_trend_verdict``, and ``app.build`` sets ``trend_mode`` from configuration and
    hands the engine a ``fetch_bars``."""
    feed = _Feed(_falling_chart())
    rig = Rig(tmp_path / "act", rules=ACT, fetch_bars=feed)
    lines = _run(rig, range(1, 12))
    assert all(line == [] for line in lines[:10]), lines          # under eleven bars: no verdict
    assert len(lines[10]) == 1 and "trend" in lines[10][0] and "[closed]" in lines[10][0], lines
    assert rig.sold()[0].meta["reason"] == "trend" and feed.calls >= 11

    blind = Rig(tmp_path / "blind", rules=ACT, fetch_bars=None)
    assert all(line == [] for line in _run(blind, range(1, 13)))
    look = blind.engine.last_exit_look[E_OCC][1]
    assert "trend (act)" in look and "no chart to read" in look, look
    assert blind.sold() == []

    off_feed = _Feed(_falling_chart())
    off = Rig(tmp_path / "off", rules=OLD, fetch_bars=off_feed)
    assert all(line == [] for line in _run(off, range(1, 13)))
    assert off_feed.calls == 0, "the bars were read while the mode was off"
    assert "trend" not in off.engine.last_exit_look[E_OCC][1]

    # structural: a producer exists in the engine, and the build supplies both ends
    engine_tree = ast.parse((SRC / "engine.py").read_text())
    calls = [n for n in ast.walk(engine_tree)
             if isinstance(n, ast.Call) and getattr(n.func, "id", None) == "should_exit"]
    assert len(calls) == 1, "the engine calls should_exit from more than one place"
    kw = {k.arg: k.value for k in calls[0].keywords}
    assert "trend_verdict" in kw and not isinstance(kw["trend_verdict"], ast.Constant)
    called = {getattr(n.func, "id", None) for n in ast.walk(engine_tree) if isinstance(n, ast.Call)}
    assert "donchian_trend_verdict" in called
    app_tree = ast.parse((SRC / "app.py").read_text())
    rules_calls = [n for n in ast.walk(app_tree)
                   if isinstance(n, ast.Call) and getattr(n.func, "id", None) == "ExitRules"]
    assert any("trend_mode" in {k.arg for k in c.keywords} for c in rules_calls)
    engine_calls = [n for n in ast.walk(app_tree)
                    if isinstance(n, ast.Call) and getattr(n.func, "id", None) == "Engine"]
    assert any("fetch_bars" in {k.arg for k in c.keywords} for c in engine_calls)


# Each exit reason the ladder can return, with the ExitRules switch that arms it and the
# `should_exit` inputs only its rung reads. A reason that is not here fails the scan below.
_PRODUCERS = {
    ExitReason.TARGET: (None, ()),
    ExitReason.STOP: (None, ()),
    ExitReason.THETA: (None, ("theta",)),
    ExitReason.TIME: (None, ()),
    ExitReason.SESSION_END: (None, ()),
    ExitReason.EXPIRY: (None, ()),
    ExitReason.UNPRICEABLE: (None, ()),
    ExitReason.HOLD: (None, ()),
    ExitReason.QUICK_PROFIT: ("quick_profit_enabled", ("quote_age_s", "printed_bid")),
    ExitReason.TRAIL: ("trailing_enabled", ("trail_stop", "trail_sized_this_cycle")),
    ExitReason.TREND: ("trend_mode", ("trend_verdict",)),
    ExitReason.LOSER_CUT: ("loser_cut_enabled", ("peak_bid",)),
    ExitReason.GIVEBACK: ("giveback_enabled", ("giveback",)),
    # MACD-RSI (18 Oct 2026): the switch is set by app.build from a configuration key and the
    # engine's one should_exit call passes the verdict its `_macd_rsi_verdict` producer built.
    ExitReason.MACD_RSI: ("macd_rsi_exit_enabled", ("macd_rsi_exit",)),
}

# OPERATOR-MANUAL-CLOSE (9 Nov 2026): `should_exit` never returns this reason, by design.
# `Engine._run_exits` constructs `ExitDecision(ExitReason.OPERATOR_MANUAL, ...)` directly,
# before `should_exit` (or `long_term_exits.decide`) is even called for that position -- the
# same short circuit that pre-empts `long_term_exits.decide` for a long_term lot. It therefore
# has no switch and no `should_exit` input in `should_exit`'s own sense, and is excluded BY
# NAME from both exhaustive scans below, matching `tests/test_exits.py`'s own
# `NOT_PRODUCED_BY_SHOULD_EXIT`.
_NOT_PRODUCED_BY_SHOULD_EXIT = frozenset({ExitReason.OPERATOR_MANUAL})


def test_every_exit_reason_the_ladder_can_return_has_a_production_producer():
    """The scan that would have caught TREND: for every reason ``should_exit`` can return, the
    switch that arms its rung is set by ``app.build`` from configuration (not a literal, not
    absent), and every input only that rung reads is passed by the engine's one ``should_exit``
    call from something other than a constant. A new ``ExitReason`` with no entry in the table
    above fails the build rather than asking anyone to remember -- the shape of
    ``test_every_endpoint_the_api_serves_has_a_reader_in_the_page``."""
    assert set(_PRODUCERS) | _NOT_PRODUCED_BY_SHOULD_EXIT == set(ExitReason), (
        "an exit reason with no declared producer: "
        f"{set(ExitReason) ^ (set(_PRODUCERS) | _NOT_PRODUCED_BY_SHOULD_EXIT)}")

    # every reason should_exit can return is one of the enum (a scan of the function itself)
    tree = ast.parse(inspect.getsource(should_exit))
    named = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)
             and isinstance(n.value, ast.Name) and n.value.id == "ExitReason"}
    assert named <= {r.name for r in ExitReason}
    not_produced_names = {r.name for r in _NOT_PRODUCED_BY_SHOULD_EXIT}
    assert {r.name for r in ExitReason} - named == not_produced_names, (
        "a reason the enum declares that should_exit never returns, beyond the documented "
        "exception above")

    app_tree = ast.parse((SRC / "app.py").read_text())
    build_rules = [n for n in ast.walk(app_tree)
                   if isinstance(n, ast.Call) and getattr(n.func, "id", None) == "ExitRules"
                   and any(k.arg == "stop_fraction" for k in n.keywords)]
    assert len(build_rules) == 1, "app.build must construct the engine's ExitRules in one place"
    set_by_app = {k.arg: k.value for k in build_rules[0].keywords}

    engine_tree = ast.parse((SRC / "engine.py").read_text())
    calls = [n for n in ast.walk(engine_tree)
             if isinstance(n, ast.Call) and getattr(n.func, "id", None) == "should_exit"]
    assert len(calls) == 1
    passed = {k.arg: k.value for k in calls[0].keywords}

    field_names = {f.name for f in dataclasses.fields(ExitRules)}
    for reason, (switch, inputs) in _PRODUCERS.items():
        if switch is not None:
            assert switch in field_names, (reason, switch)
            assert switch in set_by_app, f"{reason}: app.build never sets ExitRules.{switch}"
            assert not isinstance(set_by_app[switch], ast.Constant), (
                f"{reason}: ExitRules.{switch} is a literal in app.build, not a configuration key")
        for name in inputs:
            assert name in passed, f"{reason}: the engine never passes should_exit({name}=...)"
            assert not isinstance(passed[name], ast.Constant), (
                f"{reason}: should_exit({name}=...) is a constant at the engine's call site")

    # and the parameters of should_exit that no reason above claims are a short, declared list:
    # an optional input added tomorrow and passed by nobody fails here.
    params = {p.name for p in inspect.signature(should_exit).parameters.values()
              if p.default is not inspect.Parameter.empty}
    claimed = {n for _sw, ins in _PRODUCERS.values() for n in ins}
    unclaimed = params - claimed - {"rules", "occ_symbol", "trend", "qty", "exit_fees", "theta",
                                    "sellable"}
    assert unclaimed == set(), f"optional should_exit inputs no reason claims: {unclaimed}"
    for name in ("sellable", "trend", "occ_symbol", "rules"):
        assert name in passed, f"the engine never passes should_exit({name}=...)"


# ============================================================== the guards the rung already had
def test_a_trend_exit_sold_a_losing_position(tmp_path):
    """Profit-only, by design D2 (a loss-cut would be a second stop on the same noise): the same
    adverse edge, with the lot under its price paid, sells nothing."""
    rig = Rig(tmp_path, rules=ACT, fetch_bars=_Feed(_falling_chart()))
    assert all(line == [] for line in _run(rig, range(1, 13), bid=1.15))
    assert rig.sold() == []
    assert "adverse edge" in rig.engine.last_exit_look[E_OCC][1]


def test_a_forming_bar_fired_the_trend_exit(tmp_path):
    """A bar is closed only once its whole minute has passed: the 10:59 bar (the edge) is still
    forming at 10:59:00, and so is the one before it at 10:58:30. Fed a book whose newest
    adverse bar has not closed, the rung does not fire on it."""
    # the engine's cycle k=10 is 10:58: bars up to 10:57 are closed, 10:58 is forming
    rig = Rig(tmp_path, rules=ACT, fetch_bars=_Feed(_falling_chart()))
    assert all(line == [] for line in _run(rig, range(1, 11))), "fired on a forming bar"
    # one cycle later the 10:58 bar has closed and the edge is real
    assert rig.cycle(11, 1.22)


def test_a_stale_bar_book_fired_the_trend_exit(tmp_path):
    """A vendor that has stopped advancing still answers 200: bars whose newest closed bar is
    more than one bar behind are no chart, and fire nothing -- the book is judged on bar time."""
    stale = _falling_chart(last=E_T0 + dt.timedelta(minutes=8))        # newest bar 10:56
    rig = Rig(tmp_path, rules=ACT, fetch_bars=_Feed(stale))
    assert all(line == [] for line in _run(rig, range(1, 14)))
    assert "bars behind" in rig.engine.last_exit_look[E_OCC][1]


def test_the_bar_feed_raised_inside_the_exit_stage(tmp_path):
    """A cycle never raises: a bar book that blows up is 'no chart this cycle', the position is
    still managed (a stop at 50% sells it) and the failure is recorded."""
    rig = Rig(tmp_path, rules=ACT, fetch_bars=_Feed(None, boom=True))
    assert rig.cycle(1, 1.22) == []
    assert "reading the 1-minute bars failed" in rig.engine.last_exit_look[E_OCC][1]
    lines = rig.cycle(2, 0.55)
    assert lines and "stop" in lines[0], lines


def test_a_trend_verdict_was_lost_with_the_process(tmp_path):
    """Restart behaviour: the verdict is recomputed from the closed bars since the lot's own
    fill, and the bar book re-seeds from disk, so a lot carried across a restart is read exactly
    as before it. A NEW engine started after the fill sells on the same bars."""
    feed = _Feed(_falling_chart())
    rig = Rig(tmp_path, rules=ACT, fetch_bars=feed)
    assert all(line == [] for line in _run(rig, range(1, 6)))
    b = _engine(rig.pf, None, broker=rig.broker, exit_rules=ACT, config=rig.config,
                fetch_bars=feed, process_started_at=_at(5.5))
    from tbot.data.chain import ChainSnapshot
    when = _at(11)
    quoted = _q(1.22)
    snap = ChainSnapshot(source="cboe", snapshot_ts=when, ingest_ts=when, spot=353.0,
                         quotes=[quoted])
    lines = b._run_exits(when, marks={E_OCC: quoted.mid}, snapshot=snap)
    assert len(lines) == 1 and "trend" in lines[0], lines


def test_the_shadow_mode_sold_a_lot_it_only_meant_to_show(tmp_path):
    """``shadow`` computes and SHOWS the verdict and sells nothing, and says it is not acted on."""
    rig = Rig(tmp_path, rules=replace(OLD, trend_mode="shadow"), fetch_bars=_Feed(_falling_chart()))
    assert all(line == [] for line in _run(rig, range(1, 13)))
    assert rig.sold() == []
    assert "shadow, not acted on" in rig.engine.last_exit_look[E_OCC][1]


# =========================================================================== config and doors
def test_the_chart_reading_exit_default_was_not_act_on_paper():
    cfg = load_config(env={})
    assert cfg[KEY] == "act"
    assert ExitRules().trend_mode == "off"                    # the dataclass default is unchanged
    assert PROD_PINNED[KEY] == "off"


@pytest.mark.parametrize("asked", ["act", "shadow"])
def test_a_prod_host_ran_the_papers_chart_reading_exit(asked, tmp_path):
    """Three doors, as DECAY-HORIZON did: the loader (environment), a settings row, the boot."""
    assert load_config(env={**PROD, "TBOT_EXIT_TREND_MODE": asked})[KEY] == "off"
    venue = load_config(env={"TBOT_PROFILE": "paper", "HOOD_USERNAME": "set",
                             "TBOT_EXIT_TREND_MODE": asked})
    assert venue["profile"] == "prod" and venue[KEY] == "off"
    merged = apply_overlay(load_config(env=dict(PROD)), {KEY: asked}, env=dict(PROD))
    assert merged[KEY] == "off"

    from tbot import app as app_mod

    (tmp_path / "config_cache.json").write_text(json.dumps({KEY: asked}))
    app = app_mod.build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true", **PROD,
                         "TBOT_EXIT_TREND_MODE": asked})
    try:
        assert app.config[KEY] == "off"
        assert app.engine.exit_rules.trend_mode == "off"
    finally:
        app.close()


def test_the_paper_build_gave_the_engine_a_chart_reading_exit(tmp_path):
    """Through the boot, not the function: the engine's rules carry the mode from configuration,
    and the engine holds a bar source (it answers ``None`` while the bar book is not ``on``,
    which is a chart-less rung that says so, not a missing wire)."""
    from tbot import app as app_mod

    app = app_mod.build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        assert app.engine.exit_rules.trend_mode == app.config[KEY] == "act"
        assert callable(app.engine.fetch_bars)
        assert app.engine.fetch_bars(E_T0) is None            # bars are not 'on' in this build
    finally:
        app.close()


def test_a_trend_mode_spelled_in_capitals_was_refused():
    """Case is not a typo on an environment line (the reading is normalised), only on a row."""
    assert load_config(env={"TBOT_EXIT_TREND_MODE": " ACT "})[KEY] == "act"
    accepted, complaints = validate_overlay({KEY: "ACT"}, dict(DEFAULTS))
    assert KEY not in accepted and complaints


@pytest.mark.parametrize("value", ["maybe", "acting", "1", "true", "on"])
def test_an_unreadable_trend_mode_was_obeyed(value, caplog):
    """A mode that is not off/shadow/act is refused: the settings table refuses the row, and an
    environment line reads as 'off' (the reading that can only sell less), said at ERROR."""
    with caplog.at_level(logging.ERROR, logger="tbot.config"):
        cfg = load_config(env={"TBOT_EXIT_TREND_MODE": value})
    assert cfg[KEY] == "off"
    assert any(r.levelno >= logging.ERROR and "TBOT_EXIT_TREND_MODE" in r.getMessage()
               for r in caplog.records)
    accepted, complaints = validate_overlay({KEY: value}, dict(DEFAULTS))
    assert KEY not in accepted and complaints


def test_the_trend_rollback_row_was_deleted_by_the_remedy_the_sync_tool_prints(capsys):
    """The way back is one row to SET ('off'): the built-in default ('act') is the paper
    decision, so a bare ``--apply`` that deleted it would re-seed 'act' and undo the rollback."""
    from tests.test_quick_profit_fix_rollback import _Rows, _Table

    rows = {KEY: "off"}
    config = load_config(env={})
    assert standing_rollback_rows(config, rows) == {KEY}
    mirror = _Rows(dict(rows))
    code = config_sync.main(["--apply"], table=_Table(mirror=mirror), overlay=dict(rows))
    text = capsys.readouterr().out
    assert mirror.deleted == [] and code == 0, (mirror.deleted, text)
    assert "kept on purpose" in text and "Clear it with" not in text, text


def test_the_boot_said_nothing_about_a_chart_reading_exit_that_could_not_fire():
    """A rung switched on that cannot fire is a false promise: with the Webull bar book not
    ``on`` the boot says, at ERROR, that the exit will fire NOTHING and names the two ways out;
    with the mode off it says only the mode."""
    from tests.test_quick_profit_fix_ceiling import _boot

    records = _boot()
    text = "\n".join(r.getMessage() for r in records if r.levelno >= logging.ERROR)
    assert "chart-reading exit will fire NOTHING" in text, text
    info = "\n".join(r.getMessage() for r in records)
    assert "chart-reading exit ON" in info and "exit_trend_mode='act'" in info
    assert "[default]" in info

    off = _boot(env={"TBOT_EXIT_TREND_MODE": "off"})
    assert not any("will fire NOTHING" in r.getMessage() for r in off)
    off_info = "\n".join(r.getMessage() for r in off)
    assert "chart-reading exit OFF" in off_info and "[environment]" in off_info

    prod = _boot(env=dict(PROD), rows={KEY: "act"})
    assert not any("will fire NOTHING" in r.getMessage() for r in prod)


def test_the_label_the_page_gave_a_trend_exit_promised_a_rung_that_could_not_fire():
    """The page's label for ``trend`` is true now (the rung has a producer); the scan keeps it
    that way: if the engine stops building a verdict, the label has to go."""
    html = (SRC / "web" / "static" / "index.html").read_text()
    assert "trend:\"trend turned against it\"" in html
    assert "giveback:" in html
    assert "trend_verdict=trend_verdict" in " ".join(
        (SRC / "engine.py").read_text().split())


def test_the_dead_symbol_baseline_still_listed_a_wired_symbol():
    """``donchian_trend_verdict`` has a production caller now; a baseline line that still says
    'pending G-C' is a stale entry the guard fails on."""
    baseline = (pathlib.Path(SRC).parents[1] / "scripts" / "dead_symbols_baseline.txt").read_text()
    assert "tbot.risk.exits:donchian_trend_verdict" not in baseline
