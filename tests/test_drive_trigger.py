"""DRIVE-TRIGGER (13 Oct 2026): the opening drive's trigger is 0.15% on paper, and the re-entry gap
is one minute.

The operator, on the trigger: "That 0.3% is too much, right? That will make you a lot of money.
You have to understand where will that move. Before it moves, you have to buy." and "I don't want
it to move after it moved." On the gap he asked that the thirty-minute wait between one fire and
the next be removed.

What is built (paper account only, enforced; prod keeps 0.30% and thirty minutes):

* ``opening_drive_move_threshold`` 0.0030 -> 0.0015. The measured fact is that on 13 Oct the
  0.30% trigger was crossed by the first five-minute bar and the first order came at 12:59
  because the contract funnel found no contract, so an earlier trigger moves a fire by minutes
  and may add noise entries. No edge is claimed.
* ``drive_refire_min_gap_min`` 30.0 -> 1.0. One minute, the floor, never zero: zero deletes the
  time half of the guard against one reading bought twice (15 Sep 2026). The MOVE half stands.
* The signal desk no longer reads that key: it has its own (``signal_desk_refire_min_gap_min``,
  30), because it has no move half to lean on.

Every test below is named after the mistake it prevents and was proved red by reinstating that
mistake (the commands and outputs are in the hand-off report).
"""
from __future__ import annotations

import ast
import datetime as dt
import json
import logging
import os
from pathlib import Path

import pytest

import tbot
from tbot.app import _report_drive_trigger, build
from tbot.config import (
    CHART_GATE_PINNED,
    DEFAULTS,
    DRIVE_PROD_FLOORS,
    DRIVE_REFIRE_GAP_PROD,
    DRIVE_TRIGGER_PROD,
    DRIVE_TRIGGER_RANGES,
    DRIVE_TRIGGER_ROLLBACK,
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
from tbot.shadow_learning.research import entry_arms
from tbot.storage import config_sync
from tbot.storage.config_sync import apply_overlay, remedy_for
from tbot.storage.config_table import BOUNDS, validate_overlay
from tests.chart_gate_tape import NOW, find_cut
from tests.legacy_drive_trigger import LEGACY_DRIVE_TRIGGER
from tests.test_chart_gate import DAY, _chart, _drive_bars, _read
from tests.test_config_sync import _Rows, _Table

TRIGGER = "opening_drive_move_threshold"
GAP = "drive_refire_min_gap_min"
DESK = "signal_desk_refire_min_gap_min"
PROD = {"TBOT_PROFILE": "prod"}
ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "tbot"
NO_GATE = {CHART_GATE_KEY: False}


@pytest.fixture(autouse=True)
def _no_tbot_environment(monkeypatch):
    for name in list(os.environ):
        if name.startswith("TBOT_"):
            monkeypatch.delenv(name)


def test_the_code_under_test_is_this_checkout():
    """The venv is an editable install of the MAIN checkout; a worktree's pytest must import its
    own ``src``, or every red and green below is a statement about another tree."""
    assert Path(tbot.__file__).resolve().is_relative_to(SRC.resolve().parent), tbot.__file__


@pytest.fixture()
def cfg():
    """The shipped paper configuration, fifteen fires a day, the full window."""
    return load_config({}) | {"opening_drive_max_fires_per_day": 15,
                              "opening_drive_end_min": 360.0}


def _bars_for(move: float):
    """A drive series whose newest print is ``move`` from a 400.00 open."""
    return _drive_bars(open_px=400.0, last_px=400.0 * (1.0 + move))


def _fired(move: float, minutes_ago: float) -> OpeningDriveLog:
    log = OpeningDriveLog(path=None)
    log.record(DAY, occ_symbol="TSLA261014C00380000", direction="up" if move > 0 else "down",
               move=move, at=NOW - dt.timedelta(minutes=minutes_ago))
    return log


# =========================================================================================
# the trigger
# =========================================================================================
def test_the_trigger_default_was_still_the_point_three_percent_the_operator_called_too_much(cfg):
    """A move of +0.20% from the open: the 0.30% trigger refused it; the shipped one fires."""
    assert DEFAULTS[TRIGGER] == 0.0015
    paper = load_config(env={})
    assert paper[TRIGGER] == 0.0015 and paper["profile"] == "paper"

    fires = _read(cfg | NO_GATE, None, series=_bars_for(0.0020))
    assert fires.fires is True, fires.why
    assert "+/-0.15%" in fires.why, fires.why

    # the mistake as it was: the same inputs under the 0.30% rule are refused
    old = _read(cfg | NO_GATE | {TRIGGER: 0.0030}, None, series=_bars_for(0.0020))
    assert old.fires is False
    assert "inside the +/-0.30% threshold" in old.why, old.why

    # the boundary is included, and a hair under it is not
    assert _read(cfg | NO_GATE, None, series=_bars_for(0.0015)).fires is True
    assert _read(cfg | NO_GATE, None, series=_bars_for(0.0014)).fires is False

    # the way back is a legal value at both doors
    assert DRIVE_TRIGGER_RANGES[TRIGGER][0] <= 0.0030 <= DRIVE_TRIGGER_RANGES[TRIGGER][1]
    accepted, complaints = validate_overlay({TRIGGER: 0.0030}, dict(DEFAULTS))
    assert accepted == {TRIGGER: 0.0030} and not complaints
    assert load_config(env={"TBOT_OPENING_DRIVE_MOVE_THRESHOLD": "0.003"})[TRIGGER] == 0.003


def test_the_trigger_and_the_gap_had_one_range_declared_for_two_doors():
    """One declaration, two doors (the QUICK-PROFIT ranges' rule): a drift between them is how a
    value is legal by one road and refused by the other."""
    for key in (TRIGGER, GAP, DESK):
        assert ENV_RANGES[key] == BOUNDS[key] == DRIVE_TRIGGER_RANGES[key], key
    assert DRIVE_TRIGGER_RANGES[GAP][0] == 1.0, "zero is no guard, and is outside on purpose"
    assert DRIVE_TRIGGER_RANGES[TRIGGER] == (0.0005, 0.05)


PROD_DOORS = ["loader default", "real-money credentials", "environment line", "settings row",
              "build"]


def _through(door: str, key: str, asked: float, tmp_path) -> float:
    """The value ``key`` ends up with when a prod profile is asked for ``asked`` by ``door``."""
    env_name = f"TBOT_{key.upper()}"
    if door == "loader default":
        return load_config(env=dict(PROD))[key]
    if door == "real-money credentials":
        got = load_config(env={"TBOT_PROFILE": "paper", "HOOD_USERNAME": "set"})
        assert got["profile"] == "prod"
        return got[key]
    if door == "environment line":
        return load_config(env={**PROD, env_name: str(asked)})[key]
    if door == "settings row":
        return apply_overlay(load_config(env=dict(PROD)), {key: asked}, env=dict(PROD))[key]
    assert door == "build"
    (tmp_path / "config_cache.json").write_text(json.dumps({key: asked}))
    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true", **PROD,
                 env_name: str(asked)})
    try:
        return app.config[key]
    finally:
        app.close()


@pytest.mark.parametrize("door", PROD_DOORS)
def test_a_prod_profile_ran_the_paper_trigger_through_each_door(door, tmp_path):
    """A prod profile, or any real-money venue's credentials, may not run a trigger under 0.30%,
    whatever the source says: the earlier trigger is the paper account's own decision."""
    got = _through(door, TRIGGER, 0.0015, tmp_path)
    assert got == DRIVE_TRIGGER_PROD == 0.0030, f"{door}: prod ran a trigger of {got!r}"


@pytest.mark.parametrize("door", PROD_DOORS)
@pytest.mark.parametrize("key", [GAP, DESK])
def test_a_prod_profile_ran_the_one_minute_refire_gap(door, key, tmp_path):
    """The same, for the re-entry gap: a longer gap is the safer one, so prod's is a FLOOR of
    thirty, and the paper account's one minute reaches prod by no door."""
    got = _through(door, key, 1.0, tmp_path)
    assert got == DRIVE_REFIRE_GAP_PROD == 30.0, f"{door}: prod ran a {key} of {got!r}"


def test_a_prod_floor_is_a_floor_not_a_pin_and_reads_a_nan_as_the_floor():
    """The counter-case: a prod host may run a LATER trigger and a LONGER gap, and an unreadable
    number is never read as a loose one."""
    stricter = apply_overlay(load_config(env=dict(PROD)),
                             {TRIGGER: 0.005, GAP: 60.0, DESK: 90.0}, env=dict(PROD))
    assert (stricter[TRIGGER], stricter[GAP], stricter[DESK]) == (0.005, 60.0, 90.0)
    nan = apply_overlay(load_config(env=dict(PROD)),
                        {TRIGGER: float("nan"), GAP: float("nan")}, env=dict(PROD))
    assert nan[TRIGGER] == 0.0030 and nan[GAP] == 30.0
    assert set(DRIVE_PROD_FLOORS) == {TRIGGER, GAP, DESK}


def test_the_paper_account_kept_the_trigger_and_the_gap_it_was_given():
    """The counter-case: the floor is prod's. Paper ships 0.15% and one minute, and obeys a row
    and a line inside the bounds, which is how it is rolled back with no deploy."""
    paper = load_config(env={})
    assert (paper[TRIGGER], paper[GAP], paper[DESK]) == (0.0015, 1.0, 30.0)
    rolled = apply_overlay(paper, {TRIGGER: 0.0030, GAP: 30.0}, env={})
    assert rolled[TRIGGER] == 0.0030 and rolled[GAP] == 30.0
    line = load_config(env={"TBOT_DRIVE_REFIRE_MIN_GAP_MIN": "30",
                            "TBOT_OPENING_DRIVE_MOVE_THRESHOLD": "0.003"})
    assert line[GAP] == 30.0 and line[TRIGGER] == 0.003


# =========================================================================================
# the hard-coded copy
# =========================================================================================
DECLARED_POINT_THREE = {
    ("src/tbot/config.py", 4): (
        "DEFAULTS drive_refire_min_move_change (its own key), CHART_GATE_RANGES' upper bound of "
        "the chart-agrees change, DRIVE_REFIRE_MOVE_CHANGE_PROD and DRIVE_TRIGGER_PROD (prod's "
        "literals, deliberately not read from the shipped default)"),
    ("src/tbot/compute/premarket.py", 1): (
        "GAP_MIN: the pre-market predictor's own pre-registered gap threshold, declared "
        "independent of the drive's key in its docstring"),
}


def _point_three_literals() -> dict[str, list[int]]:
    """Every float constant 0.003 and every non-doc string naming 0.30% in ``src/tbot``."""
    found: dict[str, list[int]] = {}
    for path in sorted(SRC.rglob("*.py")):
        tree = ast.parse(path.read_text())
        docs = {id(n.value) for n in ast.walk(tree)
                if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)
                and isinstance(n.value.value, str)}
        rel = path.relative_to(ROOT).as_posix()
        for node in ast.walk(tree):
            if not isinstance(node, ast.Constant) or id(node) in docs:
                continue
            v = node.value
            if (isinstance(v, float) and v == 0.003) or (
                    isinstance(v, str) and ("0.30%" in v or "+/-0.3%" in v)):
                found.setdefault(rel, []).append(node.lineno)
    return found


def test_a_hard_coded_point_three_percent_survived_the_key_change():
    """The trigger lived in the code as the literal 0.0030 / 0.003 in nine places (a fallback in
    the drive, the entry-arm shadow, the open-basis record, a script's printed sentence), each a
    copy that stayed at 0.30% when the key moved. Every remaining literal is declared here, with
    its reason; a new one fails until somebody says why it may stand."""
    found = _point_three_literals()
    undeclared = {}
    for rel, lines in found.items():
        want = next((n for (p, n), _why in DECLARED_POINT_THREE.items() if p == rel), 0)
        if len(lines) != want:
            undeclared[rel] = (len(lines), want, lines)
    for (rel, n) in DECLARED_POINT_THREE:
        if rel not in found:
            undeclared[rel] = (0, n, [])
    assert not undeclared, (
        "a literal 0.003 / '0.30%' outside the declared list (path: found, declared, lines): "
        f"{undeclared}. A copy of the trigger is what is left behind when the key moves; read "
        "the key, or declare the literal in DECLARED_POINT_THREE with its reason")


def test_the_scripts_printed_a_threshold_that_was_not_the_one_they_ran():
    """``scripts/backfill_opening_drive.py`` printed "+/-0.30% threshold" beside a replay run at
    ``--threshold``, default the shipped key. Its sentence reads the number it ran."""
    text = (ROOT / "scripts" / "backfill_opening_drive.py").read_text()
    assert "+/-0.30%" not in text
    assert "threshold:.2%" in text


def test_the_entry_arm_registry_hash_moved_with_the_trigger():
    """A declared consequence, not an accident: the shadow reads the shipped defaults and its
    registry hashes the trigger and the re-entry numbers, so a changed default is a new registry
    and never pools with output made under the old one (``entry_arms.protocol``'s own rule)."""
    new = load_config({})
    old = {**new, **LEGACY_DRIVE_TRIGGER}
    assert entry_arms.registry_hash(new) != entry_arms.registry_hash(old)
    assert entry_arms.timing_registry_hash(new) != entry_arms.timing_registry_hash(old)
    fire = entry_arms.protocol(new)["fire"]
    assert fire["threshold"] == 0.0015 and fire["refire_gap_min"] == 1.0
    assert fire["refire_move_change"] == 0.003, "the re-fire's own number, declared"


# =========================================================================================
# the re-fire rule, and what it did not follow
# =========================================================================================
def test_the_refire_rule_moved_with_the_trigger_without_being_declared(cfg):
    """The re-fire's move change fell back to the trigger until its key was declared, so a row
    that moved the trigger alone moved the re-fire with it. It is its own number: 0.30% (0.15%
    when the chart agrees) whatever the trigger is, and a configuration that does not name it
    reads the DECLARED default, never the trigger."""
    assert DEFAULTS[MOVE_CHANGE_KEY] == 0.003 and DEFAULTS[MOVE_CHANGE_AGREES_KEY] == 0.0015

    # fired at +0.20% forty minutes ago; now +0.40%: extended by 0.20%, short of 0.30%
    log = _fired(0.0020, minutes_ago=40)
    series = _bars_for(0.0040)
    shipped = _read(cfg | NO_GATE, None, series=series, log=log)
    assert shipped.fires is False
    assert "0.30%" in shipped.why, shipped.why

    # the trigger moved alone, in either direction: the re-fire verdict and its number are the same
    for trigger in (0.0010, 0.0030):
        moved = _read(cfg | NO_GATE | {TRIGGER: trigger}, None, series=series, log=log)
        assert moved.fires is False and "0.30%" in moved.why, (trigger, moved.why)

    # a hand-built configuration that names the trigger and not the re-fire key
    bare = {k: v for k, v in (cfg | NO_GATE).items() if k != MOVE_CHANGE_KEY}
    bare[TRIGGER] = 0.0015
    unnamed = _read(bare, None, series=series, log=log)
    assert unnamed.fires is False and "0.30%" in unnamed.why, (
        "the re-fire took the trigger's 0.15% because its own key was not named: " + unnamed.why)


def test_the_refire_change_is_declared_where_the_operator_reads_it(cfg):
    """The boot line carries the re-fire's own change beside the trigger, so a trigger that moved
    is never read as a re-fire that moved."""
    line = _report_drive_trigger(cfg, dict(cfg), {}, {})
    assert "drive_refire_min_move_change=0.003" in line, line
    assert "A re-entry needs the move to have changed by 0.30%" in line, line


# =========================================================================================
# the gap
# =========================================================================================
def test_the_refire_gap_default_was_still_thirty_minutes_after_the_operator_asked_to_remove_it(
        cfg):
    """Fired at +0.50% two minutes ago, the move is +0.90% now (an extension of 0.40%, over the
    0.30% a re-entry needs with the gate off): one minute of gap lets it through; the thirty
    minutes it had refuse it for the clock."""
    assert DEFAULTS[GAP] == 1.0 and load_config(env={})[GAP] == 1.0
    log = _fired(0.0050, minutes_ago=2)
    series = _bars_for(0.0090)
    now = _read(cfg | NO_GATE, None, series=series, log=log)
    assert now.fires is True, now.why

    old = _read(cfg | NO_GATE | LEGACY_DRIVE_TRIGGER, None, series=series, log=log)
    assert old.fires is False and "30m" in old.why, old.why

    # half a minute is not a fresh one-minute bar
    soon = _read(cfg | NO_GATE, None, series=series, log=_fired(0.0050, minutes_ago=0.5))
    assert soon.fires is False and "needs 1m" in soon.why, soon.why

    # and the same move again, a minute later, is still the same signal
    same = _read(cfg | NO_GATE, None, series=_bars_for(0.0052), log=_fired(0.0050, 5))
    assert same.fires is False and "extended by only" in same.why, same.why
    sym = _read(cfg | NO_GATE | {DIRECTIONAL_KEY: False}, None, series=_bars_for(0.0052),
                log=_fired(0.0050, 5))
    assert sym.fires is False and "same signal" in sym.why, sym.why


def test_the_refire_gap_was_set_to_zero_and_deleted_the_double_size_guard(cfg, caplog):
    """Zero is not "no gap", it is no guard: ``blocked`` tests ``min_gap_min > 0`` before it
    measures anything, so a gap of 0 fires again on the very next read of a move that extended,
    the 15 Sep 2026 defect (one-minute cycles firing on one reading, the first trade in double
    size). One minute is the floor at every door."""
    assert DRIVE_TRIGGER_RANGES[GAP][0] > 0.0
    # the environment door: refused, and the shipped one minute stands
    with caplog.at_level(logging.ERROR, logger="tbot.config"):
        env = load_config(env={"TBOT_DRIVE_REFIRE_MIN_GAP_MIN": "0"})
    assert env[GAP] == DEFAULTS[GAP] == 1.0, "a gap of 0 was obeyed from the environment"
    assert any(GAP.upper() in r.getMessage() or "DRIVE_REFIRE_MIN_GAP_MIN" in r.getMessage()
               for r in caplog.records)
    # the settings-row door
    for bad in (0.0, 0.5, -1.0, float("nan")):
        accepted, complaints = validate_overlay({GAP: bad}, dict(DEFAULTS))
        assert GAP not in accepted and complaints, f"a row of {bad} was accepted"
    # what a gap of zero would have let through, so the test says what the bound is FOR
    log = _fired(0.0050, minutes_ago=10 / 60)
    series = _bars_for(0.0090)
    guarded = _read(cfg | NO_GATE, None, series=series, log=log)
    assert guarded.fires is False and "needs 1m" in guarded.why, guarded.why
    unguarded = _read(cfg | NO_GATE | {GAP: 0.0}, None, series=series, log=log)
    assert unguarded.fires is True, "(the defect as it was: ten seconds after a fire)"


def test_the_chart_agrees_gap_lengthened_the_base_gap(cfg):
    """With the base gap at one minute, the chart-agrees gap (ten) must never REPLACE it: the
    drive takes the smaller of the two, so a chart that agrees only ever shortens a wait."""
    agree = find_cut("up", ())
    conf = cfg | {CHART_REFIRE_GAP_KEY: 10.0, DIRECTIONAL_KEY: False}
    assert conf[GAP] == 1.0 and conf[CHART_GATE_KEY] is True
    log = _fired(0.0050, minutes_ago=2)
    series = _bars_for(0.0090)
    two = _read(conf, _chart(agree), series=series, log=log)
    assert two.fires is True, ("the chart-agrees gap of 10 lengthened a base gap of 1: "
                               + two.why)
    # and the chart-agrees gap still SHORTENS a longer base: 10 under thirty, as CHART-GATE built
    longer = _read(conf | {GAP: 30.0}, _chart(agree), series=series,
                   log=_fired(0.0050, minutes_ago=12))
    assert longer.fires is True, longer.why
    still = _read(conf | {GAP: 30.0}, _chart(agree), series=series,
                  log=_fired(0.0050, minutes_ago=5))
    assert still.fires is False and "needs 10m" in still.why, still.why


def test_the_prod_chart_agrees_gap_followed_the_shipped_base_gap():
    """``CHART_GATE_PINNED`` held ``DEFAULTS["drive_refire_min_gap_min"]`` as the prod value of the
    chart-agrees gap: a copy made at import time, correct only while the default was thirty. With
    the default at one minute it pinned prod to 1.0, a value its own range refuses."""
    assert CHART_GATE_PINNED[CHART_REFIRE_GAP_KEY] == DRIVE_REFIRE_GAP_PROD == 30.0
    assert CHART_GATE_PINNED[CHART_REFIRE_GAP_KEY] != DEFAULTS[GAP]


def test_the_signal_desk_regap_followed_the_drives_gap_without_being_declared():
    """The signal desk read ``drive_refire_min_gap_min``, so removing the drive's gap removed the
    desk's, and the desk has no move half to lean on: a tag whose reading stays up would be bought
    again every cycle. It reads its own key now, at the thirty minutes it ran."""
    assert DEFAULTS[DESK] == 30.0
    tree = ast.parse((SRC / "app.py").read_text())
    calls = [n for n in ast.walk(tree)
             if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "propose_signal_desk"]
    assert len(calls) == 1
    kw = next(k for k in calls[0].keywords if k.arg == "refire_min_gap_min")
    names = {n.value for n in ast.walk(kw.value) if isinstance(n, ast.Constant)
             and isinstance(n.value, str)}
    assert DESK in names and GAP not in names, names


# =========================================================================================
# a stale row, and the way back
# =========================================================================================
def test_a_stale_trigger_row_outranked_the_new_default_without_a_word(caplog, capsys, tmp_path):
    """Every settings table seeded before this change holds ``opening_drive_move_threshold``
    0.003, and a row outranks a default: the merge alone leaves the bot at 0.30% with a boot that
    says nothing. The boot names the row, what it means (a rollback or an earlier seeding: a
    value cannot say which) and the one command that clears it by name."""
    built_in = load_config(env={})
    rows = {TRIGGER: 0.0030, GAP: 30.0}
    merged = apply_overlay(built_in, rows, env={})
    assert merged[TRIGGER] == 0.0030, "(the row wins: that is what the table is for)"
    with caplog.at_level(logging.INFO, logger="tbot.app"):
        line = _report_drive_trigger(merged, built_in, rows, {})
    text = " ".join(r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING)
    for key in (TRIGGER, GAP):
        assert remedy_for(key) in text, text
    assert "NOT running the new value" in text and "cannot say which" in text, text
    assert "settings row" in line and "0.30%" in line, line

    # through the real boot: a cache row of the old value. `build` installs its own handler on
    # stderr (and replaces caplog's), so the boot is read where the operator reads it.
    capsys.readouterr()
    (tmp_path / "config_cache.json").write_text(json.dumps({TRIGGER: 0.0030}))
    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        assert app.config[TRIGGER] == 0.0030
    finally:
        app.close()
    err = capsys.readouterr().err
    warned = [ln for ln in err.splitlines()
              if " WARNING " in ln and "settings row " + TRIGGER + " holds 0.003" in ln
              and remedy_for(TRIGGER) in ln]
    assert warned, "the boot did not name the stale row and its by-name command:\n" + err
    assert any("drive trigger: the opening drive fires on a move of 0.30%" in ln
               for ln in err.splitlines()), "the boot line did not say the running value"

    # no row, no word: the counter-case
    caplog.clear()
    with caplog.at_level(logging.INFO, logger="tbot.app"):
        _report_drive_trigger(built_in, built_in, {}, {})
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]


def test_the_boot_line_said_the_value_its_source_and_what_was_measured(cfg):
    """The line names the trigger in percent with its source, and the measured fact in the words
    it was agreed in: no edge is claimed."""
    line = _report_drive_trigger(cfg, dict(cfg), {}, {})
    assert "fires on a move of 0.15% from the open [default]" in line, line
    for phrase in ("asked for an earlier trigger on 13 Oct",
                   "crossed by the first 5-minute bar",
                   "first order came at 12:59",
                   "no contract", "may add noise entries", "no edge is claimed"):
        assert phrase in line, (phrase, line)
    # what removing the gap lets happen, and what bounds it, in numbers from the configuration
    assert "pyramiding into strength" in line and "SAME direction" in line, line
    assert "position slots (R15)" in line and "trades a day (R16)" in line, line
    assert "each new 0.15% change in the move" in line, line


def test_the_replay_tool_fired_at_the_minute_the_move_crossed():
    """The evidence tool describes the REAL drive, so on a tape with a known answer it must fire
    where the arithmetic says: a minute close rising 0.05% a minute from a 400.00 open is 0.15%
    from the open once the 09:32 minute is final (09:33:10) and 0.30% at 09:36:10."""
    from tbot.data.bars import Bar
    from tbot.market_calendar import session_for
    from tests import drive_trigger_replay as rep

    session = session_for(DAY)
    minutes = [Bar(ts=session.open + dt.timedelta(minutes=i), open=400.0 * (1 + 0.0005 * i),
                   high=400.0 * (1 + 0.0005 * (i + 1)), low=400.0 * (1 + 0.0005 * i),
                   close=400.0 * (1 + 0.0005 * (i + 1)), volume=1e5) for i in range(30)]

    def first(trigger: float) -> list[str]:
        cfg = rep.config_for(trigger=trigger, gap=30.0, change=0.003, gate=False,
                             directional=False, fires_per_day=1)
        return [f"{f['at']:%H:%M}" for f in rep.simulate(DAY, minutes, cfg, chart_cache={})]

    assert first(0.0015) == ["09:33"]
    assert first(0.0030) == ["09:36"]


def test_a_prod_boot_said_the_papers_trigger_was_obeyed():
    """A prod host with the paper rows in its table runs 0.30% and thirty minutes, and the boot
    line says what was asked and what is running, never the asked value as obeyed."""
    built_in = load_config(env=dict(PROD))
    rows = {TRIGGER: 0.0015, GAP: 1.0}
    merged = apply_overlay(built_in, rows, env=dict(PROD))
    assert merged[TRIGGER] == 0.0030 and merged[GAP] == 30.0
    line = _report_drive_trigger(merged, built_in, rows, dict(PROD))
    assert "fires on a move of 0.30% from the open" in line, line
    assert "asked 0.0015, running 0.003" in line and "asked 1.0, running 30.0" in line, line
    assert "the re-entry gap is the standing 30 minutes" in line, line


def test_the_trigger_rollback_row_was_deleted_by_the_remedy_the_sync_tool_prints(capsys):
    """The built-in default IS the paper decision, so the way back is a ROW at the old value, and
    a bare ``--apply`` deletes every row that disagrees, re-seeding 0.15% under it. These two
    keys are OLD, so the same row is what an earlier seeding wrote: it is KEPT from a bare
    ``--apply``, never described as "kept on purpose, nothing to clear", the check exits non-zero
    while it stands, and naming it on the command line clears it."""
    rows = {TRIGGER: 0.0030, GAP: 30.0}
    config = load_config(env={})
    assert set(DRIVE_TRIGGER_ROLLBACK) == {TRIGGER, GAP}
    assert standing_rollback_rows(config, rows) == {TRIGGER, GAP}
    mirror = _Rows(dict(rows))
    code = config_sync.main(["--apply"], table=_Table(mirror=mirror), overlay=dict(rows))
    text = capsys.readouterr().out
    assert mirror.deleted == [], (mirror.deleted, text)
    assert code == 1, "the check must not be clean while a row of the old value stands"
    assert "kept on purpose" not in text, text
    assert "cannot say which" in text and remedy_for(TRIGGER) in text, text

    # naming it clears it: the operator going back to the new default, on purpose
    mirror = _Rows(dict(rows))
    code = config_sync.main(["--apply", TRIGGER], table=_Table(mirror=mirror),
                            overlay=dict(rows))
    capsys.readouterr()
    assert TRIGGER in mirror.deleted and GAP not in mirror.deleted, mirror.deleted

    # a row at some OTHER value is ordinary drift, cleared as ever
    other = {TRIGGER: 0.0020}
    assert TRIGGER not in standing_rollback_rows(config, other)
    lines = config_sync.describe(config_sync.drift(config, other))
    assert lines and remedy_for(TRIGGER) in lines[0] and "Clear it with" in lines[0]
