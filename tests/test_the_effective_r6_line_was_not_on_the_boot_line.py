"""L-C7 (20 Nov 2026 rule review, row 10): the effective R6 line for a ``long_term`` entry was nowhere.

The boot line and the Switches page say the cost gate's fixed ceiling: the quick-profit tier over the
multiple, $3.00. That line does not bind a ``long_term`` contract. R6 judges a ``long_term`` entry against
its OWN target (``cost_gate(long_term=True)``): ``long_term_take_profit_fraction`` of the premium, at
``target_friction_multiple``. The share of the premium a round trip may cost is therefore
``take_profit_fraction / multiple``: 3.75 percent at the shipped 15 percent and 4, which is the line that
refuses a $1,000 contract with a 5 percent spread. Nobody could read that number off the boot log.

``long_term_spread_line`` (``tbot.risk.cost_gate``) writes the same arithmetic out for display and
decides nothing. The tests hold it to ``cost_gate`` itself, on both sides of the line, so the two cannot
drift apart (the sibling guard ``test_the_cost_gate_line_was_computed_in_two_places`` still covers the five
sites that rank before R6).
"""
from __future__ import annotations

import logging

import pytest

from tbot.app import _report_cost_gate
from tbot.config import DEFAULTS, load_config
from tbot.risk.cost_gate import cost_gate, cost_gate_reading, long_term_spread_line


def test_the_effective_r6_line_was_not_on_the_boot_line(caplog):
    """The boot says the share of the premium, from the live configuration."""
    config = load_config({})
    with caplog.at_level(logging.INFO, logger="tbot"):
        _report_cost_gate(config, dict(config), {}, {})
    said = [r.getMessage() for r in caplog.records if "long_term R6 spread line" in r.getMessage()]
    assert len(said) == 1, [r.getMessage() for r in caplog.records]
    assert "3.75%" in said[0] and "15% take-profit" in said[0] and "multiple 4" in said[0], said[0]


def test_the_reading_carries_the_same_numbers():
    reading = cost_gate_reading(load_config({}), None)
    line = reading["long_term_spread_line"]
    assert line["fraction"] == pytest.approx(0.0375)
    assert line["take_profit_fraction"] == pytest.approx(0.15) and line["multiple"] == 4.0


@pytest.mark.parametrize("tp,mult", [(0.15, 4.0), (0.10, 4.0), (0.20, 3.0), (0.05, 10.0)])
def test_the_line_is_the_line_r6_applies(tp, mult):
    """Both sides of the line, through R6's own function: a round trip at the line passes, a cent over
    it does not. The premium is a $4.10 ask (a $410 contract)."""
    config = {**load_config({}), "long_term_take_profit_fraction": tp, "target_friction_multiple": mult}
    line = long_term_spread_line(config)["fraction"]
    assert line == pytest.approx(tp / mult)
    ask = 4.10
    premium = ask * 100.0
    target = tp * premium
    at = premium * line
    over = at + 0.05
    assert cost_gate(at, ask, config, stated_target=target, long_term=True).ok is True
    assert cost_gate(over, ask, config, stated_target=target, long_term=True).ok is False


@pytest.mark.parametrize("bad", [None, 0, -0.1, float("nan"), float("inf"), True, "0.15"])
def test_an_unreadable_take_profit_is_unknown_not_a_line(bad):
    """Unknown is not zero: the sentence says so and the fraction is None."""
    config = {**load_config({}), "long_term_take_profit_fraction": bad}
    line = long_term_spread_line(config)
    assert line["fraction"] is None and "unknown" in line["text"]


def test_a_zero_multiple_is_unknown_not_a_line():
    line = long_term_spread_line({**load_config({}), "target_friction_multiple": 0})
    assert line["fraction"] is None and "unknown" in line["text"]


def test_a_configuration_without_the_key_reads_the_shipped_default():
    """A hand-built configuration lacks the key: the shipped 15 percent, as every other reader of this
    key falls back."""
    line = long_term_spread_line({"target_friction_multiple": 4.0})
    assert line["fraction"] == pytest.approx(DEFAULTS["long_term_take_profit_fraction"] / 4.0)


def test_the_new_function_decides_nothing():
    """Structural: only the cost gate's own reading calls it (the boot report reads the reading dict's
    key); no rule, no proposer and no engine calls the function."""
    import pathlib

    root = pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot"
    users = sorted(str(p.relative_to(root)) for p in root.rglob("*.py")
                   if "long_term_spread_line(" in p.read_text() and p.name != "cost_gate.py")
    assert users == [], f"something besides the cost gate's own reading calls it: {users}"
