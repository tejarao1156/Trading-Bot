"""CHART-GATE, the record round (14 Oct 2026): the gate keeps READING the chart and RECORDING its
verdict on every drive read, and on paper it no longer REFUSES.

The operator, 13 Oct 2026, verbatim: *"If it is not able to buy, then there's an issue with your
thing, right?"* and *"I don't want it to move after it moved ... Before it moves, you have to
buy."* The measured record behind the decision (the builder's replay and the independent
verifier's re-derivation, in-sample and below the 30-window floor): the shipped gate proposed 36%
fewer entries (derived tier, 6.65 to 4.25 a session) and 51% fewer (recorded Webull tier, 5.89 to
2.89), vetoed 70% of the readable entries, refused every unreadable chart, and the entries it would
have PASSED did worse than the ones it would have vetoed. MACD "not shrinking" is a lagging
confirmation: it removes exactly the early entries the operator asked for. So the decision, made on
his words and not on a finding: ``chart_gate_mode`` is ``off | record | veto``, paper ``record``.

What is held here, each test named after the mistake it prevents:

* ``record`` never turns a fire into a refusal -- not a veto, not an unreadable chart -- and
  records the verdict anyway, on the reading, the order, the drive log row, the log and the page.
* ``veto`` is today's behaviour, one row away (``chart_gate_mode`` veto), and ``off`` reads
  nothing. ``chart_gate_enabled`` stays the master switch: a row at False still switches the gate
  off, in every mode.
* Prod keeps the mode key at ``veto`` whatever a row or a line says (it can never be ``record`` or
  ``off`` there), and the gate itself stays pinned OFF on prod as it was at 4453217.
* The faster re-entry is a speed-up on the RECORDED agreement and never a veto: with the chart
  agreeing the ten-minute gap applies in ``record``; with it not agreeing the standing gap does.
* The four findings of the independent verifier (D1, D2, F1, F2).

Profit is never promised: this is a decision on the operator's words, not a finding.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import json
import logging
from types import SimpleNamespace

import pytest

import tbot.app as app_mod
from tbot.config import (
    CHART_GATE_MODES,
    CHART_GATE_PINNED,
    CHART_GATE_RANGES,
    DEFAULTS,
    ENV_RANGES,
    load_config,
    standing_rollback_rows,
)
from tbot.data.bars import Bar, BarSeries
from tbot.shadow_learning.compute import opening_drive as od
from tbot.shadow_learning.compute.opening_drive import (
    CHART_GATE_KEY,
    CHART_MODE_KEY,
    CHART_MODES,
    ChartInput,
    OpeningDriveLog,
    chart_agreement,
    chart_gate_mode,
)
from tbot.storage import config_sync
from tbot.storage.config_sync import apply_overlay
from tbot.storage.config_table import BOUNDS, validate_overlay
from tests.chart_gate_tape import NOW, find_cut, tape
from tests.legacy_cost_gate import LEGACY_COST_GATE
from tests.legacy_entry_horizon import LEGACY_ENTRY_HORIZON
from tests.test_chart_gate import AT, DAY, _book_tape, _chart, _drive_bars, _propose, _read
from tests.test_quick_profit_fix_rollback import _Rows, _Table

PROD = {"TBOT_PROFILE": "prod"}
VETO = {CHART_MODE_KEY: "veto"}
THE_NUMBERS_THIS_FILE_WAS_WRITTEN_ON = {
    "opening_drive_move_threshold": 0.003, "drive_refire_min_gap_min": 30.0,
    "drive_refire_min_move_change": 0.003}
"""A 0.30% trigger, a thirty-minute base gap and a 0.30% change, stated rather than inherited.

Its figures are "+0.50% clears 0.30%" and a chart-agrees gap of ten SHORTENING a base of thirty. A
change to the shipped trigger or base gap (another group's decision, e.g. DRIVE-TRIGGER's) must not
silently turn these into tests of nothing; what ships is that group's own tests."""


@pytest.fixture(autouse=True)
def _no_tbot_environment(monkeypatch):
    import os
    for name in list(os.environ):
        if name.startswith("TBOT_"):
            monkeypatch.delenv(name)


@pytest.fixture()
def paper():
    """The shipped paper configuration: mode ``record``, the drive's own two-hour horizon."""
    cfg = load_config({}) | {"opening_drive_max_fires_per_day": 15,
                             "opening_drive_end_min": 360.0, **LEGACY_ENTRY_HORIZON,
                             **THE_NUMBERS_THIS_FILE_WAS_WRITTEN_ON}
    assert cfg[CHART_MODE_KEY] == "record" and cfg[CHART_GATE_KEY] is True
    return cfg


@pytest.fixture()
def record_app(tmp_path):
    from tbot.app import build

    a = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    a.config["opening_drive_budget_share"] = 0.5
    a.config.update(LEGACY_COST_GATE)
    a.config.update(LEGACY_ENTRY_HORIZON)
    assert a.config[CHART_MODE_KEY] == "record"
    yield a
    a.close()


# =========================================================================================
# the mistakes the lead named: a gate that refused in record mode
# =========================================================================================
def test_a_vetoed_fire_was_refused_in_record_mode(paper):
    """+0.50% from the open and a falling five-minute chart: in ``record`` mode the drive FIRES.

    The verdict is a veto -- (a) and (b) fail, with their numbers -- and is recorded as one, marked
    ``record`` and not enforced; with the one row ``chart_gate_mode`` veto the very same inputs are
    refused, as they were at 4453217. The mirror (a put into a rising chart) is the same.
    """
    falling = find_cut("up", ("a", "b"))
    r = _read(paper, _chart(falling))
    assert r.fires is True and r.direction == "up", r.why
    assert r.chart is not None and r.chart.state == "veto" and r.chart.failed == ("a", "b")
    assert r.chart.mode == "record"
    assert "not enforced" in r.why and "would have vetoed" in r.why and "(a)" in r.why, r.why
    assert "clears +/-0.30%" in r.why, "the drive's own sentence is kept"
    rec = r.chart.record()
    assert rec["mode"] == "record" and rec["state"] == "veto" and rec["failed"] == ["a", "b"]
    json.dumps(rec)

    # the one row to the veto: the same inputs, refused as before
    strict = _read(paper | VETO, _chart(falling))
    assert strict.fires is False and strict.chart.mode == "veto" and strict.chart.state == "veto"
    assert "chart gate vetoed this up move" in strict.why and "not enforced" not in strict.why

    # a put into a rising chart
    rising = find_cut("down", ("a", "b"))
    put = _read(paper, _chart(rising), series=_drive_bars(last_px=398.0))
    assert put.fires is True and put.direction == "down" and put.chart.state == "veto"
    assert _read(paper | VETO, _chart(rising), series=_drive_bars(last_px=398.0)).fires is False


def test_a_vetoed_fire_was_refused_in_record_mode_through_the_proposer(record_app, snapshot):
    """The same, through the real proposer: the drive BUYS (an intent exists) with the verdict on
    its meta, nothing is filed as a chart refusal, and the chip says the chart disagreed and the
    drive went ahead."""
    from fastapi.testclient import TestClient

    from tbot.web.api import create_app

    app = record_app
    veto = find_cut("up", ("a", "b"))
    intents, result = _propose(app, snapshot, _book_tape(veto))
    assert len(intents) == 1, result.errors
    chart = intents[0].meta["drive"]["chart"]
    assert chart["state"] == "veto" and chart["mode"] == "record" and chart["failed"] == ["a", "b"]
    assert not [e for e in result.errors if "chart gate vetoed" in e], result.errors
    reading = app.dashboard.opening_drive
    assert reading.fires is True and "not enforced" in reading.why
    chip = TestClient(create_app(app.dashboard)).get("/api/opening_drive").json()
    assert chip["fires"] is True and "would have vetoed" in chip["why"]

    # the one row: the same book, now refused
    app.config[CHART_MODE_KEY] = "veto"
    app.dashboard.opening_drive_log.days.clear()
    intents, result = _propose(app, snapshot, _book_tape(veto), at=AT + dt.timedelta(seconds=1))
    assert intents == [] and any("chart gate vetoed" in e for e in result.errors), result.errors


@pytest.mark.parametrize("what", [
    "no_series", "empty", "one_bar", "stale_forty_minutes", "nan_close_in_history",
    "zero_close", "one_minute_series", "no_chart_input_at_all",
])
def test_an_unreadable_chart_refused_a_fire_in_record_mode(paper, what):
    """An unreadable chart is recorded as unreadable and does NOT refuse in ``record`` mode: the
    cause is named, the fire goes ahead, and in ``veto`` mode the same input is refused (the
    control, as at 4453217)."""
    good = find_cut("up", ())
    bars = list(tape(good, NOW).bars)
    chart: ChartInput | None
    if what == "no_series":
        chart = ChartInput(None, "webull", "the Webull book answered with no bars")
    elif what == "empty":
        chart = ChartInput(BarSeries("TSLA", "5m", []), "webull")
    elif what == "one_bar":
        chart = ChartInput(BarSeries("TSLA", "5m", bars[-1:]), "webull")
    elif what == "stale_forty_minutes":
        chart = _chart(good, until=NOW - dt.timedelta(minutes=40))
    elif what == "nan_close_in_history":
        bars[40] = dataclasses.replace(bars[40], close=float("nan"))
        chart = ChartInput(BarSeries("TSLA", "5m", bars), "webull")
    elif what == "zero_close":
        bars[-1] = dataclasses.replace(bars[-1], close=0.0)
        chart = ChartInput(BarSeries("TSLA", "5m", bars), "webull")
    elif what == "one_minute_series":
        chart = ChartInput(BarSeries("TSLA", "1m", bars), "webull")
    else:
        chart = None

    r = _read(paper, chart)
    assert r.fires is True and r.direction == "up", (what, r.why)
    assert r.chart is not None and r.chart.state == "unreadable" and r.chart.mode == "record"
    assert r.chart.failed == ()
    assert "could not be read" in r.why and "not enforced" in r.why, r.why
    assert r.chart.why in r.why

    strict = _read(paper | VETO, chart)
    assert strict.fires is False and strict.chart.state == "unreadable", what
    assert "so no entry is made" in strict.why


def test_the_gate_stopped_recording_in_record_mode(record_app, snapshot, caplog, tmp_path):
    """Record mode is a RECORDER: a verdict for every drive read the move clears the threshold on,
    pass, veto or unreadable, in the five places it is read from.

    1. ``DriveReading.chart`` (so ``state.opening_drive`` and the chip);
    2. the order's ``meta.drive.chart`` (``why_bought.drive.chart``);
    3. the drive log row (``opening_drive.json``), which survives a restart;
    4. one INFO line, ``chart_gate: ...``, per read -- including a re-fire that was blocked;
    5. ``/api/opening_drive`` ``why``.
    """
    app = record_app
    for label, closes in (("pass", find_cut("up", ())), ("veto", find_cut("up", ("a", "b")))):
        app.dashboard.opening_drive_log.days.clear()
        caplog.clear()
        with caplog.at_level(logging.INFO, logger="tbot.app"):
            intents, result = _propose(app, snapshot, _book_tape(closes))
        assert len(intents) == 1, (label, result.errors)
        assert app.dashboard.opening_drive.chart.state == label
        chart = intents[0].meta["drive"]["chart"]
        assert chart["state"] == label and chart["mode"] == "record" and chart["bars"] == len(closes)
        lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("chart_gate:")]
        assert len(lines) == 1, (label, lines)
        assert f"mode=record state={label}" in lines[0] and "dir=up" in lines[0], lines[0]
        assert "fires=1" in lines[0]

        log = OpeningDriveLog(path=tmp_path / f"drive-{label}.json")
        order = SimpleNamespace(intent=intents[0], fills=[object()], submitted_at=None)
        app_mod._note_opening_drive(log, order)
        row = OpeningDriveLog(path=tmp_path / f"drive-{label}.json").days[AT.date().isoformat()]
        assert row["chart"]["state"] == label and row["chart"]["mode"] == "record"

    # unreadable: still recorded, in the same places
    one = BarSeries("TSLA", "5m", [Bar(ts=_book_tape(find_cut("up", ())).bars[-1].ts, open=400.0,
                                       high=402.0, low=400.0, close=402.0, volume=5e5)])
    app.dashboard.opening_drive_log.days.clear()
    caplog.clear()
    with caplog.at_level(logging.INFO, logger="tbot.app"):
        intents, _ = _propose(app, snapshot, one, at=AT + dt.timedelta(seconds=1))
    assert len(intents) == 1
    assert intents[0].meta["drive"]["chart"]["state"] == "unreadable"
    assert any("mode=record state=unreadable" in r.getMessage() for r in caplog.records)

    # a re-fire blocked by the standing gap still leaves its verdict on the reading
    paper = load_config({}) | {"opening_drive_max_fires_per_day": 15, **LEGACY_ENTRY_HORIZON,
                               **THE_NUMBERS_THIS_FILE_WAS_WRITTEN_ON}
    log = OpeningDriveLog(path=None)
    log.record(DAY, occ_symbol="TSLA260909P00400000", direction="down", move=-0.0045,
               at=NOW - dt.timedelta(minutes=4))
    blocked = _read(paper, _chart(find_cut("up", ("a", "b"))), log=log)
    assert blocked.fires is False and "re-entry needs" in blocked.why
    assert blocked.chart is not None and blocked.chart.state == "veto"


def test_a_prod_profile_ran_the_chart_gate_in_record_mode(tmp_path):
    """Record mode is paper's. A prod profile (or any real-money venue's credentials, which force
    it) holds the mode key at ``veto`` whatever a row or a line says, through all three doors --
    and its EFFECTIVE mode is ``off``, exactly as at 4453217: the gate's own pin (the enabled
    switch) stays False and the drive does not run on prod at all.

    What prod was: ``CHART_GATE_PINNED`` held ``chart_gate_enabled`` False (and four more keys).
    It never ran the gate in ``veto`` either -- it never ran the drive. The new key is pinned at
    the strict value so that no door can make prod ``record``; it changes no decision there.
    """
    assert CHART_GATE_PINNED[CHART_MODE_KEY] == "veto"
    assert CHART_GATE_PINNED[CHART_GATE_KEY] is False
    for bad in CHART_GATE_MODES:
        # (1) the loader: the profile alone
        prod = load_config(env=dict(PROD))
        assert prod[CHART_MODE_KEY] == "veto" and chart_gate_mode(prod) == "off"
        # a real-money venue's credentials force prod whatever TBOT_PROFILE says
        venue = load_config(env={"TBOT_PROFILE": "paper", "HOOD_USERNAME": "set"})
        assert venue["profile"] == "prod" and venue[CHART_MODE_KEY] == "veto"
        assert chart_gate_mode(venue) == "off"
        # (2) the environment door, applied after the profile's pin
        asked = load_config(env={**PROD, "TBOT_CHART_GATE_MODE": bad,
                                 "TBOT_CHART_GATE_ENABLED": "true"})
        assert asked[CHART_MODE_KEY] == "veto" and asked[CHART_GATE_KEY] is False
        assert chart_gate_mode(asked) == "off"
        # (3) the settings-row door, applied after the environment AND after the table
        merged = apply_overlay(prod, {CHART_MODE_KEY: bad, CHART_GATE_KEY: True},
                               env=dict(PROD))
        assert merged[CHART_MODE_KEY] == "veto" and chart_gate_mode(merged) == "off"
    # (4) through the boot, with the paper values in the cache and in the environment
    from tbot.app import build

    (tmp_path / "config_cache.json").write_text(json.dumps({CHART_MODE_KEY: "record"}))
    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true", **PROD,
                 "TBOT_CHART_GATE_MODE": "record"})
    try:
        assert app.config[CHART_MODE_KEY] == "veto" and chart_gate_mode(app.config) == "off"
    finally:
        app.close()


def test_a_chart_gate_enabled_false_row_did_not_switch_the_gate_off(paper):
    """``chart_gate_enabled`` stays the master switch: the rollback row of 4453217 (a False row)
    must still switch the gate off, in EVERY mode -- no two keys that can disagree silently. The
    relation is one function, ``chart_gate_mode``: enabled False is ``off`` whatever the mode says.
    """
    assert chart_gate_mode(paper) == "record"
    for mode in CHART_MODES:
        cfg = paper | {CHART_GATE_KEY: False, CHART_MODE_KEY: mode}
        assert chart_gate_mode(cfg) == "off", mode
        r = _read(cfg, _chart(find_cut("up", ("a", "b"))))
        assert r.chart is None and r.fires is True, (mode, r.why)     # no read at all
    # through the settings-row door, exactly as the operator would roll back
    merged = apply_overlay(load_config(env={}), {CHART_GATE_KEY: False}, env={})
    assert chart_gate_mode(merged) == "off"
    # and the row is KEPT by the sync tool, with the mode rows beside it
    config = load_config(env={})
    rows = {CHART_GATE_KEY: False, CHART_MODE_KEY: "veto"}
    assert {CHART_GATE_KEY, CHART_MODE_KEY} <= standing_rollback_rows(config, rows)
    assert CHART_MODE_KEY in standing_rollback_rows(config, {CHART_MODE_KEY: "off"})
    mirror = _Rows(dict(rows))
    code = config_sync.main(["--apply"], table=_Table(mirror=mirror), overlay=dict(rows))
    assert mirror.deleted == [] and code == 0, mirror.deleted

    # the boot says so
    from tests.test_quick_profit_fix_ceiling import _boot

    lines = [r.getMessage() for r in _boot(rows={CHART_GATE_KEY: False}) if r.levelno == 20
             and r.getMessage().startswith("chart gate")]
    assert len(lines) == 1 and lines[0].startswith("chart gate OFF"), lines


def test_a_faster_reentry_was_refused_in_record_mode(paper):
    """The faster re-entry is a speed-up on the RECORDED agreement and never a veto.

    A fire is on record 15 minutes ago at -0.45% and the move is now +0.50%. Fifteen minutes is
    inside the standing thirty and outside the chart-agrees ten.

    * record + the chart agrees: the ten-minute gap applies -- it FIRES (record mode must not turn
      the speed-up off);
    * record + the chart does not agree (or cannot be read): the standing thirty applies, so the
      re-entry waits -- and the sentence says the GAP, never the chart, as the cause; at 45
      minutes it fires, because record never refuses;
    * veto + agrees: as before; off: thirty minutes, the chart is not read.
    """
    agree = find_cut("up", ())
    veto = find_cut("up", ("a", "b"))
    series = _drive_bars(last_px=402.0)

    def fired(minutes_ago: float) -> OpeningDriveLog:
        log = OpeningDriveLog(path=None)
        log.record(DAY, occ_symbol="TSLA260909P00400000", direction="down", move=-0.0045,
                   at=NOW - dt.timedelta(minutes=minutes_ago))
        return log

    on = _read(paper, _chart(agree), series=series, log=fired(15))
    assert on.fires is True and on.chart.state == "pass" and on.chart.mode == "record", on.why

    for chart in (_chart(veto), _chart(agree[:150]), None):
        slow = _read(paper, chart, series=series, log=fired(15))
        assert slow.fires is False, slow.why
        assert "re-entry needs 30m" in slow.why and "chart" not in slow.why.split("re-entry")[0]
        assert slow.chart is not None and slow.chart.state in ("veto", "unreadable")
        later = _read(paper, chart, series=series, log=fired(45))
        assert later.fires is True, "record mode refused a re-entry the standing gap allows"

    assert _read(paper | VETO, _chart(agree), series=series, log=fired(15)).fires is True
    off = _read(paper | {CHART_MODE_KEY: "off"}, _chart(agree), series=series, log=fired(15))
    assert off.fires is False and "re-entry needs 30m" in off.why and off.chart is None
    # the change the chart-agrees key shortens is the same speed-up, on the same agreement
    near = OpeningDriveLog(path=None)
    near.record(DAY, occ_symbol="TSLA260909C00400000", direction="up", move=0.0035,
                at=NOW - dt.timedelta(minutes=45))        # now +0.50%: an extension of 0.15%
    fast = _read(paper, _chart(agree), series=series, log=near)
    assert fast.fires is True, fast.why
    slow = _read(paper, _chart(veto), series=series, log=near)
    assert slow.fires is False and "0.30%" in slow.why, slow.why


def test_the_recorded_agreement_did_not_speed_up_the_reentry_at_the_shipped_numbers():
    """The merge of two decisions: DRIVE-TRIGGER (13 Oct) took the paper trigger to 0.15% and the
    base re-entry gap to one minute; this round made the gate ``record``. Together, on the SHIPPED
    paper numbers and nothing pinned: the base gap is one minute (so the chart-agrees gap of ten
    can only be moot, never longer), and what the recorded agreement still buys is the SMALLER
    move change -- a re-entry on an extension between the two numbers fires when the chart agrees
    and waits for the standing change when it does not (or cannot be read), in ``record`` mode.

    A mutant that takes the chart-agrees gap instead of the smaller of the two, or that gives the
    speed-up only to ``veto`` mode, fails here and in the DRIVE-TRIGGER test of the same gap.
    """
    cfg = load_config({}) | {"opening_drive_max_fires_per_day": 15,
                             "opening_drive_end_min": 360.0, **LEGACY_ENTRY_HORIZON}
    base_gap = cfg["drive_refire_min_gap_min"]
    standing = cfg[od.MOVE_CHANGE_KEY]
    agrees = cfg[od.MOVE_CHANGE_AGREES_KEY]
    if not agrees < standing:
        pytest.fail("the shipped paper numbers have no move-change speed-up any more "
                    f"({agrees} vs {standing}): this test has no subject; say so, do not skip")
    assert cfg[CHART_MODE_KEY] == "record" and cfg[CHART_GATE_KEY] is True
    assert base_gap < cfg[od.CHART_REFIRE_GAP_KEY], "the chart-agrees gap is no longer moot"

    first = 0.0030                                    # on record: a call, at +0.30% of the open
    extension = (standing + agrees) / 2                # between the two numbers
    series = _drive_bars(last_px=400.0 * (1.0 + first + extension))
    agree = find_cut("up", ())
    veto = find_cut("up", ("a", "b"))

    def fired(minutes_ago: float) -> OpeningDriveLog:
        log = OpeningDriveLog(path=None)
        log.record(DAY, occ_symbol="TSLA260909C00400000", direction="up", move=first,
                   at=NOW - dt.timedelta(minutes=minutes_ago))
        return log

    # five minutes after the first fire: past the one-minute gap, short of the chart-agrees ten
    on = _read(cfg, _chart(agree), series=series, log=fired(base_gap + 4))
    assert on.fires is True and on.chart.state == "pass" and on.chart.mode == "record", on.why
    for chart in (_chart(veto), _chart(agree[:150]), None):
        slow = _read(cfg, chart, series=series, log=fired(base_gap + 4))
        assert slow.fires is False, ("an extension under the standing change fired without the "
                                     "chart's agreement: " + slow.why)
        assert f"{standing:.2%}" in slow.why, slow.why
        # ...and it is the re-fire rule that waits, never the chart: record refuses nothing
        assert "chart gate" not in slow.why.split("re-entry")[0]
    # at the standing change it fires whatever the chart said, which is what record means
    wide_px = 400.0 * (1.0 + first + standing + 0.0005)
    wide = _read(cfg, _chart(veto), series=_drive_bars(last_px=wide_px), log=fired(base_gap + 4))
    assert wide.fires is True and wide.chart.state == "veto", wide.why


def test_the_chart_was_not_asked_on_a_move_between_the_new_trigger_and_the_old_one():
    """The chart is read on every move that clears the SHIPPED trigger, not the 0.30% it used to
    be: at 0.15% a +0.20% move is a fire, and a fire is what the gate reads the chart for.

    A reader that cleared the chart read against a literal 0.30% would let exactly these moves
    through in ``veto`` mode WITHOUT the gate ever looking (and record nothing in ``record``).
    """
    cfg = load_config({}) | {"opening_drive_max_fires_per_day": 15,
                             "opening_drive_end_min": 360.0, **LEGACY_ENTRY_HORIZON}
    trigger = cfg["opening_drive_move_threshold"]
    if not trigger < 0.0030:
        pytest.fail(f"the shipped trigger ({trigger}) is not under the old 0.30% any more: this "
                    "test has no subject; say so, do not skip")
    move = (trigger + 0.0030) / 2                       # above the new trigger, below the old
    series = _drive_bars(last_px=400.0 * (1.0 + move))
    falling = _chart(find_cut("up", ("a", "b")))

    rec = _read(cfg, falling, series=series)
    assert rec.fires is True and rec.chart is not None, rec.why
    assert rec.chart.state == "veto" and rec.chart.mode == "record" and "not enforced" in rec.why
    strict = _read(cfg | VETO, falling, series=series)
    assert strict.fires is False and strict.chart is not None and strict.chart.state == "veto", (
        f"a {move:+.2%} move fired in veto mode without the chart being asked: {strict.why}")
    nothing = _read(cfg | VETO, None, series=series)
    assert nothing.fires is False and nothing.chart.state == "unreadable", nothing.why


# =========================================================================================
# the mode, at its doors
# =========================================================================================
def test_the_mode_is_declared_bounded_and_described():
    """A text setting needs a format, a default and an environment line, and the effective mode is
    one function of the two keys (never two answers)."""
    assert DEFAULTS[CHART_MODE_KEY] == "record" and DEFAULTS[CHART_GATE_KEY] is True
    assert CHART_MODES == CHART_GATE_MODES == ("off", "record", "veto")
    for mode in CHART_MODES:
        accepted, complaints = validate_overlay({CHART_MODE_KEY: mode}, dict(DEFAULTS))
        assert accepted == {CHART_MODE_KEY: mode} and not complaints, (mode, complaints)
        assert load_config(env={"TBOT_CHART_GATE_MODE": mode})[CHART_MODE_KEY] == mode
    for bad in ("VETO", "observe", "", " veto", 1, True, None):
        accepted, complaints = validate_overlay({CHART_MODE_KEY: bad}, dict(DEFAULTS))
        assert CHART_MODE_KEY not in accepted and complaints, repr(bad)


def test_an_unreadable_chart_gate_mode_was_read_as_a_mode(caplog):
    """A typed environment line that is not a mode is never read as the nearest one: it is refused
    at ERROR and the shipped default stands; the reader's own lock for a hand-built configuration
    is the STRICTEST reading, because nothing was shown about what was meant."""
    with caplog.at_level(logging.ERROR, logger="tbot.config"):
        assert load_config(env={"TBOT_CHART_GATE_MODE": "observe"})[CHART_MODE_KEY] == "record"
    assert any("TBOT_CHART_GATE_MODE" in r.getMessage() for r in caplog.records)
    assert load_config(env={"TBOT_CHART_GATE_MODE": " Veto "})[CHART_MODE_KEY] == "veto"

    base = {"profile": "paper", CHART_GATE_KEY: True}
    assert chart_gate_mode(base) == "veto", "a configuration naming no mode is the gate as it was"
    assert chart_gate_mode(base | {CHART_MODE_KEY: "record"}) == "record"
    assert chart_gate_mode(base | {CHART_MODE_KEY: "observe"}) == "veto"
    assert chart_gate_mode(base | {CHART_MODE_KEY: None}) == "veto"
    assert chart_gate_mode(base | {CHART_GATE_KEY: "yes"}) == "off"
    assert chart_gate_mode({CHART_GATE_KEY: True, CHART_MODE_KEY: "record"}) == "off", (
        "no profile named is prod, which never runs the gate")
    assert chart_gate_mode(base | {CHART_MODE_KEY: "off"}) == "off"
    assert not hasattr(od, "chart_gate_enabled"), (
        "a second reader of the same two keys has no caller and can say something else")


def test_the_switches_page_showed_one_key_of_two(tmp_path):
    """The gate is two keys, and the page lists one of them (the boolean). The row says the
    EFFECTIVE mode, read by the drive's own ``chart_gate_mode``, so what the page says and what the
    drive does cannot differ: RECORD on paper, VETO after the one row, OFF through the switch or on
    prod. And the page DRAWS it (``renderSwitches`` appends a row's ``detail``)."""
    from tbot.web import api as api_mod
    from tbot.web.api import DashboardState
    from tests.page_harness import js, run_page

    at = dt.datetime(2026, 10, 14, 12, 0, tzinfo=dt.UTC)

    def row(cfg) -> dict:
        body = api_mod._switches_payload(
            DashboardState(config={**cfg, "data_dir": str(tmp_path)}), at)
        return next(r for r in body["rows"] if r["name"] == "chart_gate_enabled"), body

    paper, body = row(load_config({}))
    assert paper["state"] == "ON" and "effective mode: RECORD" in paper["detail"], paper
    assert "chart_gate_mode='record'" in paper["detail"]
    assert "records the verdict" in paper["detail"].lower() or "RECORDS" in paper["detail"]
    assert "chart_gate_mode" in paper["what"] and "refuses nothing" in paper["what"]
    assert "effective mode: VETO" in row(load_config({}) | VETO)[0]["detail"]
    assert "effective mode: OFF" in row(load_config({}) | {CHART_GATE_KEY: False})[0]["detail"]
    prod = row(load_config(dict(PROD)))[0]
    assert prod["state"] == "OFF" and "effective mode: OFF" in prod["detail"], prod
    assert "chart_gate_mode='veto'" in prod["detail"]
    # the one-sided rule has a description too, not the placeholder
    directional = next(r for r in body["rows"] if r["name"] == "drive_refire_directional")
    assert "no description has been written" not in directional["what"]

    out = run_page(f"""
      renderSwitches({js(body)});
      __out={{html:__els['switches'].innerHTML}};
    """, tmp_path=tmp_path)
    assert "effective mode: RECORD" in out["html"], out


# =========================================================================================
# the verifier's small findings (docs/audit/fix-CHART-GATE-verify-CGVq7x.md, D1 D2 F1 F2)
# =========================================================================================
def test_a_chart_gate_range_was_narrowed_without_a_test():
    """D1. ``chart_gate_rsi_ceiling`` declared 60..80 instead of 60..90 failed no test: the
    declared interval of each number is a literal here, and both doors read it."""
    assert CHART_GATE_RANGES == {
        "chart_gate_rsi_ceiling": (60.0, 90.0),
        "chart_gate_rsi_floor": (10.0, 40.0),
        "chart_gate_ema_period": (5.0, 60.0),
        "drive_refire_gap_chart_agrees_min": (5.0, 60.0),
        "drive_refire_min_move_change": (0.0005, 0.006),
        "drive_refire_min_move_change_when_chart_agrees": (0.0005, 0.003),
    }
    for key, (low, high) in CHART_GATE_RANGES.items():
        assert ENV_RANGES[key] == BOUNDS[key] == (low, high), key
    # the top of the ceiling really is reachable by a row and a line, and nothing above it is
    accepted, _ = validate_overlay({"chart_gate_rsi_ceiling": 90.0}, dict(DEFAULTS))
    assert accepted == {"chart_gate_rsi_ceiling": 90.0}
    accepted, complaints = validate_overlay({"chart_gate_rsi_ceiling": 90.5}, dict(DEFAULTS))
    assert "chart_gate_rsi_ceiling" not in accepted and complaints
    assert load_config(env={"TBOT_CHART_GATE_RSI_CEILING": "90"})["chart_gate_rsi_ceiling"] == 90.0
    assert load_config(env={"TBOT_CHART_GATE_RSI_CEILING": "90.5"})[
        "chart_gate_rsi_ceiling"] == DEFAULTS["chart_gate_rsi_ceiling"]


def test_a_duplicate_or_swapped_bar_in_the_middle_was_read_as_a_chart(paper):
    """D2. The strictly-increasing-stamps check could be removed with its named test green: that
    test's duplicate and out-of-order cases sit at the TAIL, where the adjacency check refuses
    them too. A duplicate or a swapped pair in the MIDDLE of the series is a different defect --
    nothing else sees it -- and must be unreadable, not a chart."""
    good = find_cut("up", ())
    bars = list(tape(good, NOW).bars)
    duplicated = [*bars[:100], bars[100], *bars[100:]]
    swapped = list(bars)
    swapped[60], swapped[61] = swapped[61], swapped[60]
    for label, damaged in (("duplicate", duplicated), ("swapped", swapped)):
        v = chart_agreement(BarSeries("TSLA", "5m", damaged), "up", now=NOW, config=paper,
                            source="webull")
        assert v.state == "unreadable", (label, v.state, v.why)
        assert "order" in v.why and "duplicate" in v.why, v.why
    assert chart_agreement(BarSeries("TSLA", "5m", bars), "up", now=NOW, config=paper,
                           source="webull").state == "pass"


def test_a_zero_or_negative_close_was_read_as_a_number(paper):
    """F2. ``no usable close`` meant non-finite only: a 0.0 or a -5.0 close at the last, second,
    fifth, thirtieth or hundredth bar left 72 of 200 variants passing. A price is above zero;
    anything else is unreadable (CLAUDE.md section 2: missing data must never become invented
    data), at every position."""
    good = find_cut("up", ())
    base = list(tape(good, NOW).bars)
    for offset in (1, 2, 5, 30, 100):
        for bad in (0.0, -5.0):
            bars = list(base)
            bars[-offset] = dataclasses.replace(bars[-offset], close=bad)
            v = chart_agreement(BarSeries("TSLA", "5m", bars), "up", now=NOW, config=paper,
                                source="webull")
            assert v.state == "unreadable", (offset, bad, v.state)
            assert "usable close" in v.why, v.why
    assert chart_agreement(BarSeries("TSLA", "5m", base), "up", now=NOW, config=paper,
                           source="webull").state == "pass"


@pytest.mark.parametrize("label", ["", "5min", "300s", "m", "x5m"])
def test_an_unlabelled_series_with_a_naive_stamp_raised(paper, label):
    """F1. ``series.interval_s()`` ran before the naive-timestamp check; a label that is not
    ``<n>m`` makes it difference the stamps, and one naive stamp among aware ones raised
    ``TypeError`` out of a function whose contract is to refuse. The check for a naive stamp
    comes first, so it is unreadable, with the cause named, and never raises."""
    good = find_cut("up", ())
    bars = list(tape(good, NOW).bars)
    bars[-1] = dataclasses.replace(bars[-1], ts=bars[-1].ts.replace(tzinfo=None))
    v = chart_agreement(BarSeries("TSLA", label, bars), "up", now=NOW, config=paper,
                        source="webull")
    assert v.state == "unreadable" and "timezone" in v.why, v.why
    r = _read(paper, ChartInput(BarSeries("TSLA", label, bars), "webull"))
    assert r.fires is True and r.chart.state == "unreadable"      # record mode: recorded, no raise
