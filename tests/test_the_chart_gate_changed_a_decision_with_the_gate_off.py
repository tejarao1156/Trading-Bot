"""The chart gate may not change the drive's decision when it is switched off.

``fixtures/chart_gate_off_golden_9e5245d.json.gz`` holds what ``read_drive`` returned at base_tsla
commit 9e5245d -- the commit BEFORE the gate -- over 3,686 scenarios built from one recorded
five-minute tape (``tests/chart_gate_scenarios.py``). This file passes at 9e5245d itself, which is
the proof the fixture is the old behaviour and not a description of the new one.

Two readings of "off" are held: the key present and False (what a rollback row says), and the
key absent (a hand-built configuration, which is how most of this suite builds one). Neither may
move a single field of a single scenario.

The selection side is held by the existing
``test_the_drive_selection_was_unchanged_by_the_funnel`` over the fifteen recorded chains: the
gate sits upstream of the contract choice and touches nothing in it.
"""
from __future__ import annotations

from tbot.compute.opening_drive import CHART_GATE_KEY, read_drive
from tests.chart_gate_scenarios import load_golden, outcome, scenarios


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


def test_a_decision_changed_when_the_chart_gate_was_added():
    """Gate key present and False: every field of every scenario is what 9e5245d returned.

    Mutations that fail it: evaluate the chart before the move-change condition and return its
    reason first, let the faster gap apply with the gate off, or add the verdict to ``why``
    unconditionally.
    """
    n, fired, differ, golden = _run(lambda c: {**c, CHART_GATE_KEY: False})
    assert n == len(golden) == 3686
    assert fired == sum(1 for v in golden.values() if v[0]) >= 1000, "the golden fires rarely"
    assert not differ, f"{len(differ)} of {n} decisions changed: {differ[:3]}"


def test_a_configuration_with_no_chart_keys_changed_a_decision():
    """The gate key ABSENT is no gate at all, and the other four chart keys are inert."""
    def strip(c):
        for k in list(c):
            if k.startswith("chart_gate_") or k == "drive_refire_gap_chart_agrees_min":
                del c[k]
        return c
    n, _fired, differ, _golden = _run(strip)
    assert n == 3686
    assert not differ, f"{len(differ)} of {n} decisions changed: {differ[:3]}"


def test_the_chart_keys_changed_a_decision_with_the_gate_off():
    """Gate off, every chart key set to its far end: still nothing moves."""
    n, _fired, differ, _golden = _run(lambda c: {
        **c, CHART_GATE_KEY: False, "chart_gate_rsi_ceiling": 60.0,
        "chart_gate_rsi_floor": 40.0, "chart_gate_ema_period": 5,
        "drive_refire_gap_chart_agrees_min": 5.0})
    assert n == 3686
    assert not differ, f"{len(differ)} of {n} decisions changed: {differ[:3]}"
