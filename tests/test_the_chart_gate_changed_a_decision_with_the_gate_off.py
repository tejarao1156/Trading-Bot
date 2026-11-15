"""The chart gate and the one-sided re-fire may not change the drive's decision when off.

``fixtures/chart_gate_off_golden_9e5245d.json.gz`` holds what ``read_drive`` returned at base_tsla
commit 9e5245d -- the commit BEFORE the gate -- over 3,686 scenarios built from one recorded
five-minute tape (``tests/chart_gate_scenarios.py``). This file passes at 9e5245d itself, which is
the proof the fixture is the old behaviour and not a description of the new one.

Two readings of "off" are held: the keys present and False (what a rollback row says), and the
keys absent (a hand-built configuration, which is how most of this suite builds one). Neither may
move a single field of a single scenario.

Two things changed in what a ``load_config`` configuration CARRIES, and the test says so rather
than hiding them:

* ``drive_refire_directional`` is a paper key defaulting True, so "as 9e5245d" means the key False
  (the symmetric rule). Absent, it is False.
* ``drive_refire_min_move_change`` is now a declared key (0.003). At 9e5245d it was read with the
  move threshold as its fallback, so a configuration that moved the threshold to 0.01 and said
  nothing else re-fired on a 1.00% change; declared, it stays 0.003 unless a row moves it. On every
  shipped configuration (threshold 0.003) nothing differs; for the scenarios here that set the
  threshold to 0.01 the test sets the key to follow it, which is what 9e5245d did.

The selection side is held by the existing
``test_the_drive_selection_was_unchanged_by_the_funnel`` over the fifteen recorded chains: the
gate sits upstream of the contract choice and touches nothing in it.
"""
from __future__ import annotations

from tbot.config import DEFAULTS
from tbot.shadow_learning.compute.opening_drive import (
    CHART_GATE_KEY,
    CHART_MODE_KEY,
    DIRECTIONAL_KEY,
    MOVE_CHANGE_AGREES_KEY,
    MOVE_CHANGE_KEY,
    ChartInput,
    read_drive,
)
from tests.chart_gate_scenarios import load_golden, outcome, scenarios

NEW_KEYS = ("chart_gate_enabled", "chart_gate_rsi_ceiling", "chart_gate_rsi_floor",
            "chart_gate_ema_period", "drive_refire_gap_chart_agrees_min", MOVE_CHANGE_KEY,
            MOVE_CHANGE_AGREES_KEY, DIRECTIONAL_KEY)


def _run(transform):
    golden = load_golden()
    differ = []
    n = fired = 0
    for key, kwargs in scenarios():
        kwargs = dict(kwargs)
        kwargs["config"] = transform(dict(kwargs["config"]))
        got = outcome(read_drive(**kwargs))
        n += 1
        fired += bool(got[0])
        if got != golden[key]:
            differ.append((key, golden[key], got))
    return n, fired, differ, golden


def _as_9e5245d(c: dict) -> dict:
    """The configuration 9e5245d would have run: gate off, symmetric re-fire, and the re-fire
    move change following the threshold (its reader's fallback)."""
    return {**c, CHART_GATE_KEY: False, DIRECTIONAL_KEY: False,
            MOVE_CHANGE_KEY: c["opening_drive_move_threshold"]}


def test_a_decision_changed_when_the_chart_gate_was_added():
    """Gate off and the symmetric rule: every field of every scenario is what 9e5245d returned.

    Mutations that fail it: evaluate the chart before the move-change condition and return its
    reason first, let the faster gap apply with the gate off, or add the verdict to ``why``
    unconditionally.
    """
    n, fired, differ, golden = _run(_as_9e5245d)
    assert n == len(golden) == 3686
    assert fired == sum(1 for v in golden.values() if v[0]) >= 1000, "the golden fires rarely"
    assert not differ, f"{len(differ)} of {n} decisions changed: {differ[:3]}"


def test_a_configuration_with_no_chart_keys_changed_a_decision():
    """The new keys ABSENT is no gate and no directional rule at all."""
    def strip(c):
        for k in NEW_KEYS:
            c.pop(k, None)
        return c
    n, _fired, differ, _golden = _run(strip)
    assert n == 3686
    assert not differ, f"{len(differ)} of {n} decisions changed: {differ[:3]}"


def test_the_chart_keys_changed_a_decision_with_the_gate_off():
    """Gate off, every key that is inert without it set to its far end: still nothing moves.
    (``drive_refire_min_move_change`` and ``drive_refire_directional`` are NOT inert -- they are
    the standing rule -- and stay at what 9e5245d ran.)"""
    n, _fired, differ, _golden = _run(lambda c: {
        **_as_9e5245d(c), "chart_gate_rsi_ceiling": 60.0, "chart_gate_rsi_floor": 40.0,
        "chart_gate_ema_period": 5.0, "drive_refire_gap_chart_agrees_min": 5.0,
        MOVE_CHANGE_AGREES_KEY: 0.0005})
    assert n == 3686
    assert not differ, f"{len(differ)} of {n} decisions changed: {differ[:3]}"


def test_the_declared_move_change_is_what_the_reader_fell_back_to():
    """On a shipped configuration the declared default IS the old fallback (the move threshold's
    own default, 0.003 then), so declaring it changed no number. The trigger has since moved to
    0.0015 on paper by decision (DRIVE-TRIGGER); the declared re-fire number did not follow it."""
    from tests.legacy_drive_trigger import LEGACY_DRIVE_TRIGGER
    assert DEFAULTS[MOVE_CHANGE_KEY] == LEGACY_DRIVE_TRIGGER["opening_drive_move_threshold"]


def test_a_decision_changed_when_the_mode_was_off_or_the_switch_was_false():
    """The mode key, off, is the gate off: the same 3,686 decisions as 9e5245d, with the switch
    ON and ``chart_gate_mode`` ``off`` -- and with the switch False and the mode ``veto``."""
    for over in ({CHART_GATE_KEY: True, CHART_MODE_KEY: "off"},
                 {CHART_GATE_KEY: False, CHART_MODE_KEY: "veto"}):
        n, _fired, differ, _golden = _run(lambda c, over=over: {**_as_9e5245d(c), **over})
        assert n == 3686
        assert not differ, f"{over}: {len(differ)} of {n} decisions changed: {differ[:3]}"


def test_record_mode_changed_a_decision():
    """``record`` reads the chart on every drive read the move clears the threshold on and
    refuses NOTHING: over the same 3,686 scenarios, with the recorded tape itself handed in as
    the chart (so most reads are readable and many are vetoes), every decision field is what
    9e5245d returned -- fires, direction, move, open, last, bar age, window. Only ``why`` may
    differ, and only on a fire, by the chart's sentence appended to the drive's own.

    The chart-agrees speed-up keys are set to the standing values here (a speed-up is a
    DIFFERENT decision by design and has its own test); nothing else is relaxed.
    """
    golden = load_golden()
    differ = []
    fired = vetoed_fires = recorded = 0
    for key, kwargs in scenarios():
        kwargs = dict(kwargs)
        c = _as_9e5245d(dict(kwargs["config"]))
        c.update({CHART_GATE_KEY: True, CHART_MODE_KEY: "record",
                  "drive_refire_gap_chart_agrees_min": c["drive_refire_min_gap_min"],
                  MOVE_CHANGE_AGREES_KEY: c["opening_drive_move_threshold"]})
        kwargs["config"] = c
        kwargs["chart"] = ChartInput(kwargs["series"], kwargs.get("source"))
        r = read_drive(**kwargs)
        want = golden[key]
        got = outcome(r)
        decision_fields = [i for i in range(len(got)) if i != 6]            # 6 is `why`
        same = all(got[i] == want[i] for i in decision_fields)
        if want[0]:                                                          # a fire
            same = same and got[6].startswith(want[6])
            fired += 1
            recorded += r.chart is not None
            vetoed_fires += r.chart is not None and r.chart.state != "pass"
        else:
            same = same and got[6] == want[6]
        if not same:
            differ.append((key, want, got))
    assert not differ, f"{len(differ)} decisions changed in record mode: {differ[:3]}"
    assert fired == sum(1 for v in golden.values() if v[0]) >= 1000
    assert recorded == fired, "a fire went unrecorded"
    assert vetoed_fires >= 50, "the scenarios never had a vetoed or unreadable chart on a fire"
