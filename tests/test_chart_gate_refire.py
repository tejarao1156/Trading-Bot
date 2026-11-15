"""CHART-GATE (13 Oct 2026), the re-fire half: a re-entry is a NEW signal or it is not.

Two things are held here, both found on the live log of 13 Oct 2026:

* **The re-fire rule was symmetric.** The first call fired at +1.04% from the open, the move
  FADED to +0.64%, ``abs(0.64 - 1.04)`` = 0.40% cleared the 0.30% bar, and a second call was
  bought while the first was down $26 and the stock was sliding. A fade toward the open on the
  side already traded is momentum draining, not a new signal. ``drive_refire_directional``
  (paper True, prod False) makes the move condition one-sided; a move across the open is a
  reversal and stays a new signal.
* **More trades means a smaller change, only on a chart that agrees.** The standing condition
  (``drive_refire_min_move_change``, 0.30%, never declared before today) and the paper key
  ``drive_refire_min_move_change_when_chart_agrees`` (0.15%) -- used ONLY when the chart gate is on
  and has just passed. Everything else (the fifteen-fire cap, R7, the cost gate, the cool-off after
  a profitable sale, one position per contract) is untouched and shown to still bind.

What this does not claim: that a re-entry has a positive expectancy. The 55-trade record (net
-$545, 20% winners) says what each trade has been worth; the cap and the cost gate bound the
downside, and more fires from one direction is the operator's explicit request.
"""
from __future__ import annotations

import ast
import datetime as dt
import json
import logging
from pathlib import Path

import pytest

from tbot.app import build
from tbot.config import (
    CHART_GATE_PINNED,
    CHART_GATE_RANGES,
    DEFAULTS,
    ENV_RANGES,
    load_config,
    standing_rollback_rows,
)
from tbot.shadow_learning.compute.opening_drive import (
    CHART_GATE_KEY,
    CHART_REFIRE_GAP_KEY,
    DIRECTIONAL_KEY,
    MOVE_CHANGE_AGREES_KEY,
    MOVE_CHANGE_KEY,
    OpeningDriveLog,
)
from tbot.storage import config_sync
from tbot.storage.config_sync import apply_overlay, remedy_for
from tbot.storage.config_table import BOUNDS, validate_overlay
from tests.chart_gate_tape import NOW, find_cut
from tests.legacy_drive_trigger import LEGACY_DRIVE_TRIGGER
from tests.legacy_entry_horizon import LEGACY_ENTRY_HORIZON
from tests.legacy_friday import LEGACY_FRIDAY
from tests.test_chart_gate import DAY, _chart, _drive_bars, _read
from tests.test_quick_profit_fix_rollback import _Rows, _Table

PROD = {"TBOT_PROFILE": "prod"}
SRC = Path(__file__).resolve().parents[1] / "src" / "tbot"


@pytest.fixture(autouse=True)
def _no_tbot_environment(monkeypatch):
    import os
    for name in list(os.environ):
        if name.startswith("TBOT_"):
            monkeypatch.delenv(name)


@pytest.fixture()
def cfg():
    """The shipped paper configuration with fifteen fires a day and the drive's own horizon.

    ``chart_gate_mode`` is ``veto`` ON PURPOSE (the paper default is ``record``): these tests are
    about the re-fire rule beside the gate that refuses; ``test_chart_gate_record_mode.py`` holds
    what ``record`` does to the same re-entries."""
    # Pinned to the thirty-minute base gap (and the 0.30% trigger) this file was written on, ON
    # PURPOSE (13 Oct 2026, DRIVE-TRIGGER): its subject is the chart-agrees gap of ten SHORTENING
    # the base and the sentences that name each condition. The one-minute base gap, where the
    # chart-agrees number is moot, is `tests/test_drive_trigger.py`.
    return load_config({}) | LEGACY_FRIDAY | {"opening_drive_max_fires_per_day": 15,
                              "opening_drive_end_min": 360.0, "chart_gate_mode": "veto",
                              **LEGACY_ENTRY_HORIZON, **LEGACY_DRIVE_TRIGGER}


def _fired(move: float, minutes_ago: float, *, fires: int = 1) -> OpeningDriveLog:
    log = OpeningDriveLog(path=None)
    for i in range(fires):
        log.record(DAY, occ_symbol="TSLA261014C00380000",
                   direction="up" if move > 0 else "down", move=move,
                   at=NOW - dt.timedelta(minutes=minutes_ago + i))
    return log


def _bars_for(move: float):
    """A drive series whose newest print is ``move`` from a 400.00 open."""
    return _drive_bars(open_px=400.0, last_px=400.0 * (1.0 + move))


NO_GATE = {CHART_GATE_KEY: False}


# =========================================================================================
# the mistake: a fade was a new signal
# =========================================================================================
def test_a_fading_move_was_taken_for_a_new_signal_and_bought_again(cfg):
    """The 13 Oct 2026 numbers: fired at +1.04%, the move is now +0.64%, direction up.

    The change is 0.40%, over the 0.30% bar, so the symmetric rule bought a second call into
    a falling stock. One-sided, it is momentum draining toward the open: refused, and the
    sentence says FADED with both numbers.
    """
    log = _fired(0.0104, minutes_ago=45)
    series = _bars_for(0.0064)

    one_sided = _read(cfg | NO_GATE, None, series=series, log=log)
    assert one_sided.fires is False
    assert "faded" in one_sided.why, one_sided.why
    assert "+0.64%" in one_sided.why and "+1.04%" in one_sided.why, one_sided.why
    assert "not a new signal" in one_sided.why

    # the mistake as it was: the symmetric rule bought it
    old = _read(cfg | NO_GATE | {DIRECTIONAL_KEY: False}, None, series=series, log=log)
    assert old.fires is True and old.direction == "up"

    # the mirror: a put fired at -1.04% and the move faded to -0.64%
    put_log = _fired(-0.0104, minutes_ago=45)
    faded_put = _read(cfg | NO_GATE, None, series=_bars_for(-0.0064), log=put_log)
    assert faded_put.fires is False and "faded" in faded_put.why
    assert _read(cfg | NO_GATE | {DIRECTIONAL_KEY: False}, None, series=_bars_for(-0.0064),
                 log=put_log).fires is True

    # and a fade with the chart gate ON and agreeing is still a fade: the chart does not make
    # momentum that drained into momentum that did not
    agree = find_cut("up", ())
    gated = _read(cfg, _chart(agree), series=series, log=log)
    assert gated.fires is False and "faded" in gated.why, gated.why


def test_a_continuing_move_still_refired(cfg):
    """The counter-case, both sides: fired at +0.50% and the move extended to +0.85% (0.35%
    further from the open) is a new signal; so is -0.50% to -0.85% for a put."""
    up = _read(cfg | NO_GATE, None, series=_bars_for(0.0085), log=_fired(0.0050, 45))
    assert up.fires is True and up.direction == "up"
    down = _read(cfg | NO_GATE, None, series=_bars_for(-0.0085), log=_fired(-0.0050, 45))
    assert down.fires is True and down.direction == "down"

    # an extension that is not enough is said so, in its own words (not "faded")
    short = _read(cfg | NO_GATE, None, series=_bars_for(0.0065), log=_fired(0.0050, 45))
    assert short.fires is False
    assert "extended by only 0.15%" in short.why and "0.30%" in short.why, short.why
    assert "faded" not in short.why

    # exactly the bar is enough (the boundary belongs to the signal, as the threshold's does)
    edge = _read(cfg | NO_GATE, None, series=_bars_for(0.0080), log=_fired(0.0050, 45))
    assert edge.fires is True


def test_a_reversal_still_refired(cfg):
    """The counter-case across the open: fired up at +0.50%, the move is now -0.45% -- the other
    side of the open and past the trigger. A reversal is a new signal, as the rule always
    treated it; with the chart gate on it must also pass the chart."""
    log = _fired(0.0050, minutes_ago=45)
    series = _bars_for(-0.0045)
    plain = _read(cfg | NO_GATE, None, series=series, log=log)
    assert plain.fires is True and plain.direction == "down"

    rising = find_cut("down", ("a", "b"))        # a chart that is against a put
    vetoed = _read(cfg, _chart(rising), series=series, log=log)
    assert vetoed.fires is False and vetoed.chart.state == "veto"
    agrees = find_cut("down", ())
    ok = _read(cfg, _chart(agrees), series=series, log=log)
    assert ok.fires is True and ok.direction == "down" and ok.chart.state == "pass"


def test_a_restart_forgot_the_move_the_last_fire_was_taken_at(tmp_path):
    """The prior the directional rule reads is the drive log row's ``move``, which is on disk:
    a restart reads the same number back, so a fade is refused across one. A row whose move will
    not parse refuses (unknown is not the favourable value), and an unreadable file holds the
    drive off for the day -- none of those start the day fresh."""
    path = tmp_path / "opening_drive.json"
    first = OpeningDriveLog(path=path)
    first.record(DAY, occ_symbol="TSLA261014C00380000", direction="up", move=0.0104,
                 at=NOW - dt.timedelta(minutes=45))
    again = OpeningDriveLog(path=path)                      # the restart
    why = again.blocked(DAY, limit=15, move=0.0064, now=NOW, min_gap_min=30.0,
                        min_move_change=0.003, directional=True)
    assert why is not None and "faded" in why and "+1.04%" in why, why

    path.write_text(json.dumps({DAY.isoformat(): {
        "occ_symbol": "X", "direction": "up", "move": "n/a",
        "at": (NOW - dt.timedelta(minutes=45)).isoformat(), "fires": 1}}))
    odd = OpeningDriveLog(path=path).blocked(
        DAY, limit=15, move=0.0064, now=NOW, min_gap_min=30.0, min_move_change=0.003,
        directional=True)
    assert odd is not None and "will not parse" in odd

    path.write_text("{ not json")
    broken = OpeningDriveLog(path=path)
    assert broken.readable is False
    assert "unreadable" in broken.blocked(DAY, limit=15, move=0.0064, now=NOW,
                                          min_gap_min=30.0, min_move_change=0.003,
                                          directional=True)


# =========================================================================================
# the standing move change, declared; and the one that applies when the chart agrees
# =========================================================================================
def test_the_refire_move_change_was_read_by_the_drive_and_reachable_by_nothing():
    """A wiring audit (13 Oct 2026): ``drive_refire_min_move_change`` was read by ``read_drive``
    and ``shadow_learning.research.entry_arms`` and was not a declared key, so no ``TBOT_*`` line and no
    settings row could reach it. It is declared, at the value the reader fell back to (the
    trigger's, 0.003, then). It is its own number now: the trigger moved to 0.0015 on paper by the
    operator's decision (DRIVE-TRIGGER) and this one stayed, declared, at 0.003."""
    assert MOVE_CHANGE_KEY in DEFAULTS
    assert DEFAULTS[MOVE_CHANGE_KEY] == LEGACY_DRIVE_TRIGGER["opening_drive_move_threshold"] == 0.003
    assert load_config(env={"TBOT_DRIVE_REFIRE_MIN_MOVE_CHANGE": "0.004"})[MOVE_CHANGE_KEY] == 0.004
    accepted, complaints = validate_overlay({MOVE_CHANGE_KEY: 0.004}, dict(DEFAULTS))
    assert accepted == {MOVE_CHANGE_KEY: 0.004} and not complaints
    assert CHART_GATE_RANGES[MOVE_CHANGE_KEY] == (0.0005, 0.006)
    assert CHART_GATE_RANGES[MOVE_CHANGE_AGREES_KEY] == (0.0005, 0.003)


def test_the_smaller_change_was_used_with_the_chart_gate_off_or_vetoing(cfg):
    """+0.50% fired, +0.70% now: a 0.20% extension. The chart-agrees value is 0.15%, so it
    passes -- but only when the gate is ON and the chart agrees. Gate off, or on and vetoing,
    or unreadable, the standing 0.30% applies and the sentence says 0.30%."""
    log = _fired(0.0050, minutes_ago=45)
    series = _bars_for(0.0070)
    agree = find_cut("up", ())
    veto = find_cut("up", ("a", "b"))

    on = _read(cfg, _chart(agree), series=series, log=log)
    assert on.fires is True and on.chart.state == "pass"

    off = _read(cfg | NO_GATE, None, series=series, log=log)
    assert off.fires is False and "0.30%" in off.why and "extended by only 0.20%" in off.why

    vetoed = _read(cfg, _chart(veto), series=series, log=log)
    assert vetoed.fires is False and vetoed.chart.state == "veto"
    short = _read(cfg, _chart(agree[:150]), series=series, log=log)
    assert short.fires is False and short.chart.state == "unreadable"

    # the key is read only through a passing chart: set to the standing value it is the old rule
    same = _read(cfg | {MOVE_CHANGE_AGREES_KEY: 0.003}, _chart(agree), series=series, log=log)
    assert same.fires is False and "0.30%" in same.why

    # and it can never be LARGER than the standing change: it only shortens a wait
    odd = _read(cfg | {MOVE_CHANGE_KEY: 0.001, MOVE_CHANGE_AGREES_KEY: 0.003}, _chart(agree),
                series=_bars_for(0.0055), log=log)
    assert odd.fires is False and "0.10%" in odd.why, odd.why


def test_a_refusal_said_one_condition_when_the_other_bound(cfg):
    """The re-entry has two conditions and the sentence must name the one that blocked, with its
    numbers: the gap says how long ago and how long it needs; the move says the move now, the
    move at the fire, and what a new signal needs."""
    agree = find_cut("up", ())
    # inside the gap, with a move that would have been new
    gap = _read(cfg, _chart(agree), series=_bars_for(0.0090), log=_fired(0.0050, minutes_ago=6))
    assert gap.fires is False
    assert "fired 6m ago" in gap.why and "re-entry needs 10m" in gap.why, gap.why
    # past the gap, with a move that is not
    move = _read(cfg, _chart(agree), series=_bars_for(0.0052), log=_fired(0.0050, minutes_ago=45))
    assert move.fires is False
    assert "+0.52%" in move.why and "+0.50%" in move.why and "0.15%" in move.why, move.why
    # the chart did not agree: the standing numbers, said as the standing numbers
    veto = find_cut("up", ("a", "b"))
    standing = _read(cfg, _chart(veto), series=_bars_for(0.0090), log=_fired(0.0050, 20))
    assert standing.fires is False and "re-entry needs 30m" in standing.why


def test_the_faster_refire_bypassed_the_daily_cap_or_the_cool_off(cfg):
    """The two relaxed keys at the very bottom of their bounds, the gate on and agreeing:
    everything that bounds the downside still binds.

    * The drive's own fifteen-fire cap refuses the sixteenth, at the smallest gap and change.
    * The relaxed keys are read by the drive and by nothing downstream: the engine, the risk
      rules, the cost gate and the exit ladder never see them, so they cannot loosen one.
    * Through ``Engine.tick``, with those keys in the configuration: a contract just sold for
      a profit is not bought back inside the cool-off; R16's daily trade count refuses the
      entry over the cap; R6's cost gate refuses a trade whose friction is over a quarter of
      its target; a contract already held is not bought a second time.
    """
    loosest = cfg | {CHART_REFIRE_GAP_KEY: 5.0, MOVE_CHANGE_AGREES_KEY: 0.0005}
    agree = find_cut("up", ())
    # fifteen fires on record, the last six minutes ago and one basis point away: only the cap
    capped = _fired(0.0050, minutes_ago=6, fires=15)
    r = _read(loosest, _chart(agree), series=_bars_for(0.0090), log=capped)
    assert r.fires is False and "already fired 15x" in r.why, r.why
    # fourteen on record: the same inputs fire, so the cap is what refused
    ok = _read(loosest, _chart(agree), series=_bars_for(0.0090),
               log=_fired(0.0050, minutes_ago=6, fires=14))
    assert ok.fires is True

    # (2) nothing downstream reads the new keys
    # (paper_trading/risk: long_term's own exits, moved out of risk/ by segregation F)
    downstream = [p for p in (SRC / "risk", SRC / "paper_trading" / "risk", SRC / "engine.py",
                              SRC / "broker")
                  for p in ([p] if p.is_file() else sorted(p.rglob("*.py")))]
    for path in downstream:
        text = path.read_text()
        for key in (CHART_REFIRE_GAP_KEY, MOVE_CHANGE_AGREES_KEY, MOVE_CHANGE_KEY,
                    CHART_GATE_KEY, DIRECTIONAL_KEY):
            assert f'"{key}"' not in text, f"{path.relative_to(SRC)} reads {key}"

    # (3) through the engine
    from tests.test_quick_profit_fix_cooloff import MIDDAY, OCC, OTHER, _scene

    eng, pf, _broker, _snap, _q = _scene((OCC, OTHER), config=dict(loosest))
    assert eng.config[CHART_GATE_KEY] is True and eng.config[CHART_REFIRE_GAP_KEY] == 5.0
    result = eng.tick(MIDDAY)
    bought = [o.intent.legs[0].quote.occ_symbol for o in result.orders]
    assert bought == [OTHER], (bought, result.errors)          # the cool-off held OCC back
    assert any("sold for a profit" in e for e in result.errors), result.errors
    assert OCC not in {p.occ_symbol for p in pf.open_positions}


def test_the_daily_trade_cap_and_the_cost_gate_still_bound_a_relaxed_drive():
    """R16's trade count and R6's cost gate, with the relaxed keys in the configuration: the
    second entry of a one-trade day is refused by R16, and a contract whose friction is over a
    quarter of its target is refused by R6 on a day with room to trade."""
    from tests.test_blind_w1_engine import (
        MIDDAY,
        buy_intent,
        engine,
        ladder_confirmed_up,
        snapshot_of,
    )
    from tests.test_risk_rules import quote

    at = MIDDAY
    fresh = at - dt.timedelta(seconds=5)

    def q(strike: int, bid: float, ask: float):
        return quote(occ_symbol=f"TSLA260918C00{strike}000", expiry=dt.date(2026, 9, 18),
                     bid=bid, ask=ask, last=(bid + ask) / 2, quoted_at=fresh)

    a, b = q(385, 1.30, 1.32), q(390, 1.30, 1.32)
    relaxed = {CHART_REFIRE_GAP_KEY: 5.0, MOVE_CHANGE_AGREES_KEY: 0.0005}

    def tick(config_over, *quotes):
        snap = snapshot_of(*quotes, at=at)
        eng = engine(ladder_confirmed_up(at), snap, now=at,
                     config=load_config(env={}) | LEGACY_FRIDAY | relaxed | config_over,
                     propose=lambda *_: [buy_intent(x, at) for x in quotes])
        result = eng.tick(at)
        rules = {v.rule for d in result.decisions for v in d.failures}
        return result, rules

    # two entries on a one-trade day: one fills, the other is R16's
    result, rules = tick({"max_trades_per_day": 1}, a, b)
    assert len(result.orders) == 1 and "R16" in rules, (result.orders, rules, result.errors)
    # the same two on a day with room: both are bought (so R16 is what refused above)
    result, rules = tick({"max_trades_per_day": 15, "max_concurrent_positions": 5}, a, b)
    assert len(result.orders) == 2 and "R16" not in rules, (result.orders, rules, result.errors)

    # a wide market is refused by the cost gate on a day with all the room in the world
    wide = q(395, 0.55, 1.45)
    result, rules = tick({"max_trades_per_day": 15, "max_concurrent_positions": 5}, wide)
    assert result.orders == [] and "R6" in rules, (result.orders, rules, result.errors)


# =========================================================================================
# prod, at every door, for the three new keys
# =========================================================================================
@pytest.mark.parametrize("key, paper, pinned", [
    (MOVE_CHANGE_KEY, 0.001, 0.003),
    (MOVE_CHANGE_AGREES_KEY, 0.001, 0.003),
    (DIRECTIONAL_KEY, True, False),
])
def test_a_prod_host_ran_the_papers_refire_rule(key, paper, pinned):
    """A prod profile (or any real-money venue's credentials, which force it) runs today's
    symmetric rule and today's 0.30%, through all three doors -- the loader, the environment and
    a settings row."""
    assert CHART_GATE_PINNED[key] == pinned
    prod = load_config(env=dict(PROD))
    assert prod[key] == pinned
    venue = load_config(env={"TBOT_PROFILE": "paper", "HOOD_USERNAME": "set"})
    assert venue["profile"] == "prod" and venue[key] == pinned
    line = f"TBOT_{key.upper()}"
    env_line = {**PROD, line: str(paper).lower() if isinstance(paper, bool) else str(paper)}
    assert load_config(env=env_line)[key] == pinned
    merged = apply_overlay(prod, {key: paper}, env=dict(PROD))
    assert merged[key] == pinned


def test_a_prod_host_booted_with_the_papers_refire_rule(tmp_path):
    """Through the boot: the configuration the application is BUILT with."""
    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true", **PROD,
                 "TBOT_DRIVE_REFIRE_DIRECTIONAL": "true",
                 "TBOT_DRIVE_REFIRE_MIN_MOVE_CHANGE_WHEN_CHART_AGREES": "0.001"})
    try:
        assert app.config[DIRECTIONAL_KEY] is False
        assert app.config[MOVE_CHANGE_AGREES_KEY] == 0.003
        assert app.config[MOVE_CHANGE_KEY] == 0.003
    finally:
        app.close()


def test_the_paper_account_kept_the_directional_rule_it_was_given():
    """The counter-case: paper ships one-sided and obeys a row, which is the way back."""
    paper = load_config(env={})
    assert paper[DIRECTIONAL_KEY] is True and paper[MOVE_CHANGE_AGREES_KEY] == 0.0015
    assert apply_overlay(paper, {DIRECTIONAL_KEY: False}, env={})[DIRECTIONAL_KEY] is False
    assert load_config(env={"TBOT_DRIVE_REFIRE_DIRECTIONAL": "false"})[DIRECTIONAL_KEY] is False


def test_the_symmetric_row_was_deleted_by_the_remedy_the_sync_tool_prints(capsys):
    """The way back is a ROW at False; ``config_sync``'s bare ``--apply`` would delete it as drift
    from the built-in default and silently re-seed one-sided (the QUICK-PROFIT-2 F9 mistake)."""
    rows = {DIRECTIONAL_KEY: False}
    config = load_config(env={})
    assert DIRECTIONAL_KEY in standing_rollback_rows(config, rows)
    mirror = _Rows(dict(rows))
    code = config_sync.main(["--apply"], table=_Table(mirror=mirror), overlay=dict(rows))
    text = capsys.readouterr().out
    assert mirror.deleted == [] and code == 0, (mirror.deleted, text)
    other = {MOVE_CHANGE_AGREES_KEY: 0.002}
    assert MOVE_CHANGE_AGREES_KEY not in standing_rollback_rows(config, other)
    lines = config_sync.describe(config_sync.drift(config, other))
    assert lines and remedy_for(MOVE_CHANGE_AGREES_KEY) in lines[0]


@pytest.mark.parametrize("door", ["environment", "settings row"])
@pytest.mark.parametrize("key", [MOVE_CHANGE_KEY, MOVE_CHANGE_AGREES_KEY])
def test_an_out_of_range_refire_change_was_accepted(door, key, caplog):
    """0.00005 (a basis point: the same print re-read) and 0.05 (a 5% change: a re-entry that
    never comes) must not load as written by either door."""
    import logging

    low, high = CHART_GATE_RANGES[key]
    for value in (low / 2, high * 2, 0.0, -0.001, float("nan"), float("inf"), 5.0):
        if low <= value <= high:
            continue
        if door == "environment":
            with caplog.at_level(logging.ERROR, logger="tbot.config"):
                cfg = load_config(env={f"TBOT_{key.upper()}": str(value)})
            assert cfg[key] == DEFAULTS[key], f"{key}={value} was obeyed"
        else:
            accepted, complaints = validate_overlay({key: value}, dict(DEFAULTS))
            assert key not in accepted and complaints, (key, value)
    for value in (low, high, DEFAULTS[key]):
        accepted, complaints = validate_overlay({key: value}, dict(DEFAULTS))
        assert accepted == {key: value} and not complaints
    assert ENV_RANGES[key] == BOUNDS[key] == CHART_GATE_RANGES[key]


def test_the_boot_said_nothing_about_the_chart_gate():
    """A refusal is silent, so the boot says what the drive's gate and re-fire rule are, with
    the value and the source of every number -- and says a prod profile's pin as a pin."""
    from tests.test_quick_profit_fix_ceiling import _boot

    def lines(**kw):
        return [r.getMessage() for r in _boot(**kw) if r.levelno == logging.INFO
                and r.getMessage().startswith("chart gate")]

    got = lines(env={"TBOT_DRIVE_REFIRE_MIN_MOVE_CHANGE_WHEN_CHART_AGREES": "0.002"})
    assert len(got) == 1, got
    line = got[0]
    assert line.startswith("chart gate RECORD") and "one-sided" in line
    assert "refuses NOTHING" in line and "chart_gate_mode=" in line
    assert "drive_refire_min_move_change_when_chart_agrees=0.002 [environment" in line
    assert "chart_gate_enabled=True [default" in line
    assert "drive_refire_gap_chart_agrees_min=10.0 [default" in line
    assert "drive_refire_min_move_change=0.003 [default" in line

    row = lines(rows={"drive_refire_directional": False})
    assert len(row) == 1 and "symmetric" in row[0], row
    assert "drive_refire_directional=False [settings row" in row[0], row

    prod = lines(env={**PROD, "TBOT_CHART_GATE_ENABLED": "true"})
    assert len(prod) == 1, prod
    assert prod[0].startswith("chart gate OFF"), prod
    assert "pinned to False by the prod profile" in prod[0], prod
    assert "chart_gate_mode='veto'" in prod[0], prod
    assert "symmetric" in prod[0], prod


def test_every_chart_gate_key_has_a_declaration_a_bound_and_an_env_line():
    """Writer, reader and the two doors for each new key in one place: declared (``DEFAULTS``),
    bounded where a number (``BOUNDS``/``ENV_RANGES``), reachable from a ``TBOT_*`` line, and
    read by ``read_drive`` through its named constant."""
    from tbot.config import ENV_OVERRIDES

    tree = ast.parse((SRC / "shadow_learning" / "compute" / "opening_drive.py").read_text())
    consts = {t.id: n.value.value for n in tree.body if isinstance(n, ast.Assign)
              for t in n.targets if isinstance(t, ast.Name) and isinstance(n.value, ast.Constant)}
    for name, key in (("CHART_GATE_KEY", CHART_GATE_KEY),
                      ("CHART_REFIRE_GAP_KEY", CHART_REFIRE_GAP_KEY),
                      ("MOVE_CHANGE_KEY", MOVE_CHANGE_KEY),
                      ("MOVE_CHANGE_AGREES_KEY", MOVE_CHANGE_AGREES_KEY),
                      ("DIRECTIONAL_KEY", DIRECTIONAL_KEY)):
        assert consts[name] == key and key in DEFAULTS
        assert f"TBOT_{key.upper()}" in ENV_OVERRIDES
    for key in (CHART_REFIRE_GAP_KEY, MOVE_CHANGE_KEY, MOVE_CHANGE_AGREES_KEY):
        assert key in BOUNDS and key in ENV_RANGES
