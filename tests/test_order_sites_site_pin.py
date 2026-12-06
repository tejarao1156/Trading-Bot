"""G0a of the 5 Dec 2026 removal (plan R-F (1)): the site pin of ``tests/_order_sites.py`` holds today, holds after each removal group, and can fail.

Each test is named after the mistake it catches: a kept test that pinned the TEXT count 4 would fail on the removal for the right reason and be edited in a way that
cannot pass on the rollback tree too; the site pin accepts the base (4 sites), each group's removal and the rollback, and refuses a new site.
"""
from __future__ import annotations

import pathlib

import pytest

from tests._order_sites import assert_order_sites, order_sites

ROOT = pathlib.Path(__file__).resolve().parents[1]
APP = (ROOT / "src" / "tbot" / "app.py").read_text()
ENGINE = (ROOT / "src" / "tbot" / "engine.py").read_text()


def _without_function(text: str, name: str) -> str:
    """The app text with the ``OrderIntent(`` calls of ``name`` renamed (as if its site was removed)."""
    lines = text.splitlines()
    import ast

    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            for number in range(node.lineno - 1, node.end_lineno):
                lines[number] = lines[number].replace("OrderIntent(", "NoIntent(")
    return "\n".join(lines)


def test_the_site_pin_failed_on_the_tree_it_was_written_for():
    sites = order_sites(APP)
    assert sites == {"_opening_drive_intents": 1, "_macd_rsi_intents": 1, "_long_term_intents": 1, "propose": 1}, sites
    assert_order_sites(ENGINE, APP)


@pytest.mark.parametrize("gone", [("_opening_drive_intents",), ("_macd_rsi_intents",), ("propose",),
                                  ("_opening_drive_intents", "_macd_rsi_intents", "propose")])
def test_the_site_pin_refused_a_tree_where_a_group_removed_its_site(gone):
    text = APP
    for name in gone:
        text = _without_function(text, name)
    assert_order_sites(ENGINE, text)          # a removed optional site is fine: G3, G8 and G9 delete them


def test_a_new_order_site_in_app_py_passed_the_pin():
    planted = APP + "\n\ndef _a_new_proposer(now):\n    return [OrderIntent(legs=[], quantity=1)]\n"
    with pytest.raises(AssertionError, match="a new order site"):
        assert_order_sites(ENGINE, planted)
    nested = APP + "\n\ndef _outer():\n    def _inner():\n        return OrderIntent(legs=[], quantity=1)\n    return _inner\n"
    with pytest.raises(AssertionError, match="_inner"):
        assert_order_sites(ENGINE, nested)
    module_level = APP + "\n\nOrderIntent(legs=[], quantity=1)\n"
    with pytest.raises(AssertionError, match="module-level"):
        assert_order_sites(ENGINE, module_level)


def test_a_second_site_in_an_optional_function_passed_the_pin():
    """A function that may lose its site (G3, G8, G9) may not gain one: two calls in ``propose`` fail, one passes."""
    one = "def _long_term_intents():\n    return OrderIntent(a)\n\ndef _make_proposer():\n    def propose():\n        return OrderIntent(b)\n"
    assert_order_sites(ENGINE, one)
    two = one + "    def other():\n        pass\n"
    assert_order_sites(ENGINE, two)
    doubled = one.replace("return OrderIntent(b)", "x = OrderIntent(b)\n        return OrderIntent(c)")
    with pytest.raises(AssertionError, match="propose holds 2"):
        assert_order_sites(ENGINE, doubled)


def test_long_term_lost_its_one_site_and_the_pin_passed():
    with pytest.raises(AssertionError, match="_long_term_intents must hold exactly one"):
        assert_order_sites(ENGINE, _without_function(APP, "_long_term_intents"))


def test_a_broker_submit_in_app_py_passed_the_pin():
    with pytest.raises(AssertionError, match=r"broker\.submit"):
        assert_order_sites(ENGINE, APP + "\n# self.broker.submit(intent)\n")


def test_an_engine_order_site_was_added_and_the_pin_passed():
    with pytest.raises(AssertionError, match=r"engine\.py"):
        assert_order_sites(ENGINE + "\n# OrderIntent(\n", APP)
    with pytest.raises(AssertionError, match=r"engine\.py"):
        assert_order_sites(ENGINE.replace("broker.submit(", "broker.sub(", 1), APP)
