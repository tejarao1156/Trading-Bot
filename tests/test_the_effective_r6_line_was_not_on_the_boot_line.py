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
from tbot.paper_trading.compute.long_term import profile_from_config
from tbot.risk.cost_gate import cost_gate, cost_gate_reading, long_term_spread_line
from tbot.risk.long_term_take_profit import TAKE_PROFIT_KEY, TAKE_PROFIT_RANGE, take_profit_fraction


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


OUT_OF_RANGE = [0.9, 0.0, 0, -0.1, None, float("nan"), float("inf"), True, "0.15", "abc", 0.04, 0.31]


@pytest.mark.parametrize("bad", OUT_OF_RANGE)
def test_the_boot_line_read_a_take_profit_r6_does_not_apply(bad):
    """M4 of the G2 review: the line was built from the RAW setting while R6 judges the entry against
    ``profile_from_config(config).take_profit_fraction``, which is the shipped 15 percent for a value outside
    0.05 to 0.30, for zero, negatives, None, strings and NaN. A raw 0.9 printed 22.50% for a line R6 holds at
    3.75%. The line is now built from the profile the entry is priced with, and R6 itself holds it on both
    sides: a round trip at the line passes, a cent over it does not, with the target built the way
    ``_long_term_intents`` builds it (``take_profit_fraction * ask * 100``)."""
    config = {**load_config({}), "long_term_take_profit_fraction": bad}
    applied = profile_from_config(config).take_profit_fraction
    assert applied == pytest.approx(0.15), "the premise: R6's input falls back to the shipped value"
    line = long_term_spread_line(config)
    assert line["fraction"] == pytest.approx(applied / config["target_friction_multiple"]) == pytest.approx(0.0375)
    ask = 4.10
    premium = ask * 100.0
    target = applied * ask * 100.0
    at = premium * line["fraction"]
    assert cost_gate(at, ask, config, stated_target=target, long_term=True).ok is True
    assert cost_gate(at + 0.05, ask, config, stated_target=target, long_term=True).ok is False


@pytest.mark.parametrize("bad", [0.9, 0.0, None, float("nan")])
def test_the_boot_log_and_the_reading_say_the_line_r6_applies(bad, caplog):
    """The two readers of the line (the boot log and the Switches payload's ``cost_gate`` reading) agree
    for the four values the reviewer named, and the sentence says the setting was not used."""
    config = {**load_config({}), "long_term_take_profit_fraction": bad}
    with caplog.at_level(logging.INFO, logger="tbot"):
        _report_cost_gate(config, dict(config), {}, {})
    said = [r.getMessage() for r in caplog.records if "long_term R6 spread line" in r.getMessage()]
    assert len(said) == 1 and "3.75%" in said[0], said
    assert "22.50%" not in said[0]
    reading = cost_gate_reading(config, None)["long_term_spread_line"]
    assert reading["fraction"] == pytest.approx(0.0375) and reading["text"] == said[0]
    assert "not used" in reading["text"], reading["text"]


def test_a_take_profit_in_range_says_nothing_about_a_fallback():
    line = long_term_spread_line({**load_config({}), "long_term_take_profit_fraction": 0.20})
    assert line["fraction"] == pytest.approx(0.05) and "not used" not in line["text"]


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


# ----------------------------------------- second fix round: one source for the value, no import of long_term
def _imports_of(path):
    """Every module an ``import`` or ``from ... import`` statement names, at any depth (function level too)."""
    import ast
    import pathlib

    tree = ast.parse(pathlib.Path(path).read_text())
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.append(node.module)
            names += [f"{node.module}.{a.name}" for a in node.names]
    return names


@pytest.mark.parametrize("module", ["tbot.risk.cost_gate", "tbot.risk.long_term_take_profit"])
def test_the_spread_line_reached_long_terms_module_through_an_import(module):
    """The verifier's blocking finding: M4's fix put a function-level import of
    ``tbot.paper_trading.compute.long_term`` into ``tbot.risk.cost_gate``. ``cost_gate`` is inside the import
    closure of ``tbot.engine`` and so of shadow auto-promotion and the model-proposed nudges, whose guards say
    they can never reach ``long_term``'s order path (three tests went red). Neither the cost gate nor the leaf
    module that holds the take-profit clamp may import anything under ``tbot.paper_trading``, at any depth."""
    import importlib

    path = importlib.import_module(module).__file__
    named = [n for n in _imports_of(path) if n.startswith("tbot.paper_trading")]
    assert named == [], f"{module} imports {named}"


@pytest.mark.parametrize("value", [*OUT_OF_RANGE, 0.05, 0.12, 0.30])
def test_the_profile_and_the_display_read_one_take_profit(value):
    """One source for the value: ``profile_from_config`` (which prices the entry) and the display both call
    the leaf's ``take_profit_fraction``, so they cannot give two numbers for one setting."""
    config = {**load_config({}), "long_term_take_profit_fraction": value}
    leaf = take_profit_fraction(config)
    assert profile_from_config(config).take_profit_fraction == leaf
    assert long_term_spread_line(config)["take_profit_fraction"] == leaf


def test_the_take_profit_range_has_one_home():
    """The leaf's range is the settings-row bound, the environment's bound and the profile reader's own lock."""
    from tbot.config import LONG_TERM_RANGES
    from tbot.paper_trading.compute import long_term as lt
    from tbot.storage.config_table import BOUNDS

    assert TAKE_PROFIT_KEY == "long_term_take_profit_fraction"
    assert TAKE_PROFIT_RANGE == LONG_TERM_RANGES[TAKE_PROFIT_KEY] == BOUNDS[TAKE_PROFIT_KEY] == lt._RANGES[TAKE_PROFIT_KEY]
    assert TAKE_PROFIT_RANGE == (0.05, 0.30)


def test_the_garbage_take_profit_is_still_reported_once_by_the_profile(caplog):
    """The error ``profile_from_config`` writes for a value it does not use is unchanged (same words, once per
    value), now that the clamp lives in the leaf."""
    from tbot.paper_trading.compute import long_term as lt

    lt._REPORTED.discard(("long_term_take_profit_fraction", repr(0.77)))
    config = {**load_config({}), "long_term_take_profit_fraction": 0.77}
    with caplog.at_level(logging.ERROR):
        profile_from_config(config)
        profile_from_config(config)
    said = [r.getMessage() for r in caplog.records if "long_term_take_profit_fraction=0.77" in r.getMessage()]
    assert len(said) == 1, said
    assert "is not a number from 0.05 to 0.3" in said[0] and "uses the shipped 0.15 instead" in said[0], said[0]
