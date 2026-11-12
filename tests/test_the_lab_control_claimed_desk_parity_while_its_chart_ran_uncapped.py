"""The lab's control book said it combined "exactly as the desk combines it".

It combines by the desk's rule but under the lab's own chart cap, and those are
not the same number on the live configuration. The live service runs with
``dry_run`` False (read-only ``/api/status``), so the desk caps every chart read
at ``effective_chart_cap(live_money=True)`` -- at most 0.35 -- while
``app.py`` builds the lab with ``chart_cap=1.0`` whenever ``learning_mode`` is
on, deliberately, because the lab's broker is the internal simulator. So the
``C_middle`` "conviction" control can clear on chart-only cycles the desk
refuses, and a record labelled "exactly as the desk" was read as evidence about
the desk's rule.

The behaviour is deliberate and unchanged here. What was wrong was the claim,
and the default that let a caller get the uncapped chart without saying so.
"""
from __future__ import annotations

import inspect
from types import SimpleNamespace

import pytest

from tbot.compute.confidence import explain
from tbot.compute.conviction import effective_chart_cap
from tbot.compute.regime import Extension, Momentum, Regime
from tbot.shadow_learning.research import lab_signals
from tbot.shadow_learning.research.lab import _SIGNAL_RULES, BOOKS

ACT = 0.40
DESK_CAP = effective_chart_cap(act_threshold=ACT, live_money=True)


def _chart_only_view() -> SimpleNamespace:
    """A chart-carried reading and a hot chart: the case the caps split on."""
    chart = Regime(momentum=Momentum.RISING, extension=Extension.OVERBOUGHT,
                   rsi=82.0, macd_line=1.0, macd_signal=0.5,
                   macd_histogram=0.5, bars_used=370, just_crossed=None,
                   notes=())
    reading = explain(0.20, direction="up", timing="unscheduled",
                      components={}, sources=["chart"], carried_by="chart")
    return SimpleNamespace(reading=reading, chart=chart)


def test_the_lab_and_the_desk_caps_really_do_split_the_same_chart_only_cycle():
    """The divergence the docstring must not deny, measured rather than asserted."""
    view = _chart_only_view()
    lab = lab_signals.conviction(view, chart_cap=1.0)
    desk = lab_signals.conviction(view, chart_cap=DESK_CAP)
    assert DESK_CAP <= 0.35
    assert lab is not None and lab.confidence >= ACT
    assert desk is None or desk.confidence < ACT, (
        "the fixture must be one the desk refuses and the uncapped lab clears")


def test_the_conviction_control_claimed_to_combine_exactly_as_the_desk_while_its_chart_ran_uncapped():
    """Every place the control describes itself must stop claiming parity."""
    spec_rule = next(b for b in BOOKS if b.signal == "conviction"
                     and not b.invert).strategy_spec().entry_rule
    texts = {
        "lab_signals.conviction docstring": lab_signals.conviction.__doc__ or "",
        "lab._SIGNAL_RULES['conviction']": _SIGNAL_RULES["conviction"][1],
        "C_middle strategy_spec entry rule": spec_rule,
    }
    for where, text in texts.items():
        flat = " ".join(text.split()).lower()
        assert "exactly as the desk" not in flat, (
            f"{where} still claims desk parity it does not have")
        assert "chart cap" in flat or "uncapped" in flat, (
            f"{where} does not say the chart cap is the lab's, not the desk's")


def test_the_conviction_signal_defaulted_its_chart_cap_to_uncapped():
    """A caller that forgets the cap must fail loudly, not run uncapped.

    The only production caller, `reading_for`, always passes it: the lab passes
    its own `chart_cap` and the signal desk passes `decision_levels`' cap.
    """
    param = inspect.signature(lab_signals.conviction).parameters["chart_cap"]
    assert param.kind is inspect.Parameter.KEYWORD_ONLY
    assert param.default is inspect.Parameter.empty, (
        f"conviction() defaults chart_cap to {param.default!r}")
    with pytest.raises(TypeError):
        lab_signals.conviction(_chart_only_view())


@pytest.mark.parametrize("cap", [1.0, DESK_CAP])
def test_reading_for_still_hands_the_callers_cap_to_the_control(cap):
    """Requirement zero: the required keyword changes no reading anyone gets."""
    view = _chart_only_view()
    via_registry = lab_signals.reading_for(view, "conviction", chart_cap=cap)
    direct = lab_signals.conviction(view, chart_cap=cap)
    assert via_registry == direct
