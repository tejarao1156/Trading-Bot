"""The removal's differential test (``docs/PLAN-2026-12-05-REMOVE-UNWANTED.md``, "The differential test"; built in G0, run in every group G1 to G11).

``tests/_removal_differential_support.py`` builds the REAL proposer and a REAL engine on a fake clock, with the live settings (the 194 rows of Step 0's
copy); ``tests/_removal_differential_scenarios.py`` drives them; the golden ``tests/fixtures/removal_differential_golden.json`` holds what ``long_term``
did in each scenario on an export of ``34d2eecf``. A group that removes a proposer must leave ``long_term``'s rows as they are.

The golden is written ONLY on a tree whose ``src`` is that of ``34d2eecf``, by running this file with ``TBOT_WRITE_DIFFERENTIAL_GOLDEN=1``.

Tests named after the mistake:
* ``test_long_terms_rows_changed_in_a_scenario`` -- a removal changed what ``long_term`` proposed, was refused, sent, sold or recorded.
* ``test_the_golden_held_no_long_term_buy_or_sale`` -- a golden with no ``long_term`` buy that was sent, or no sale, proves nothing.
* ``test_a_scenario_sent_an_order_for_another_strategy`` -- the scenarios must not send a drive, MACD/RSI, desk or news order.
* ``test_the_golden_lost_a_scenario`` -- every scenario has its golden, and no golden has a scenario that is gone.
* ``test_the_settings_fixture_was_not_the_194_rows`` -- the settings are the live ones (the stop rule and the +5% floor).
* ``test_a_fault_in_the_drive_cost_long_term_its_cycle`` and ``test_a_stand_in_for_a_news_buy_took_the_room_of_a_long_term_buy`` -- the two intended changes of
  the removal's "Effect on trading" row (a fault in the drive's code, and an open position of another strategy, change what ``long_term`` can buy in that cycle).
  They hold on the base and say what changes; each adapts when its cause is gone (the drive's function removed in G9).
"""
from __future__ import annotations

import difflib
import json
import os

import pytest

import tbot.app as app_module
from tests import _removal_differential_scenarios as scenarios
from tests import _removal_differential_support as support

GOLDEN = support.GOLDEN


def _normal(value) -> dict:
    """The value as the golden stores it: JSON, sorted keys, floats as written."""
    return json.loads(json.dumps(value, default=str, sort_keys=True))


def _golden() -> dict:
    return json.loads(GOLDEN.read_text(encoding="utf-8"))


def _first_difference(expected, got) -> str:
    a = json.dumps(expected, indent=1, sort_keys=True).splitlines()
    b = json.dumps(got, indent=1, sort_keys=True).splitlines()
    return "\n".join(list(difflib.unified_diff(a, b, "golden", "now", lineterm="", n=2))[:60])


def test_write_the_golden_when_asked(tmp_path):
    """Writes the golden. Skipped unless ``TBOT_WRITE_DIFFERENTIAL_GOLDEN=1``; run it ONLY on an export whose ``src`` is that of ``34d2eecf``."""
    if os.environ.get("TBOT_WRITE_DIFFERENTIAL_GOLDEN") != "1":
        pytest.skip("the golden is written only on request, on the 34d2eecf tree")
    out = {name: _normal(fn(tmp_path / name)) for name, fn in scenarios.SCENARIOS.items()}
    GOLDEN.write_text(json.dumps(out, indent=1, sort_keys=True) + "\n", encoding="utf-8")


def test_the_golden_lost_a_scenario():
    golden = _golden()
    assert sorted(golden) == sorted(scenarios.SCENARIOS), "the golden and the scenarios must name the same scenarios"


def test_the_settings_fixture_was_not_the_194_rows():
    rows = json.loads(support.SETTINGS_FIXTURE.read_text(encoding="utf-8"))
    assert len(rows) == 194
    assert rows["long_term_stop_fraction"] == 0.1 and rows["long_term_profit_floor_level"] == 0.05
    assert rows["long_term_mode"] == "act"


@pytest.mark.parametrize("name", sorted(scenarios.SCENARIOS))
def test_long_terms_rows_changed_in_a_scenario(name, tmp_path):
    expected = _golden()[name]
    got = _normal(scenarios.SCENARIOS[name](tmp_path))
    assert got == expected, f"{name}: long_term's rows differ from the golden:\n{_first_difference(expected, got)}"


def _sent(golden: dict):
    for name, scenario in golden.items():
        for cycle in scenario["cycles"]:
            for order in cycle["orders"]:
                yield name, order
        for cycle in scenario.get("after_restart", {}).get("cycles", []):
            for order in cycle["orders"]:
                yield name, order


def test_the_golden_held_no_long_term_buy_or_sale():
    orders = [o for _n, o in _sent(_golden()) if o["status"] == "filled" or o["filled"]]
    buys = [o for o in orders if not o["exit"] and o["strategy"] == "long_term"]
    sales = [o for o in orders if o["exit"]]
    assert buys, "no long_term buy was sent in any scenario"
    assert sales, "no sale was sent in any scenario"
    reasons = {o["reason"] for o in sales}
    for needed in ("long_term_target", "long_term_stop", "long_term_profit_floor", "long_term_session_end"):
        assert needed in reasons, (needed, sorted(str(r) for r in reasons))


def test_a_scenario_sent_an_order_for_another_strategy():
    """No scenario sends a drive, MACD/RSI, desk or news ORDER (a shadow strategy's tier holds it). The untagged-lot scenario sells lots opened elsewhere
    (their strategy is 'None'); that is the only place a name other than long_term appears, and only on a sale."""
    for name, order in _sent(_golden()):
        if not order["exit"]:
            assert order["strategy"] == "long_term", (name, order)
        else:
            assert order["strategy"] in ("long_term", "None"), (name, order)


def test_a_fault_in_the_drive_cost_long_term_its_cycle(tmp_path, monkeypatch):
    """INTENDED CHANGE of G9 (the plan's "Effect on trading"). On the base, ``_opening_drive_intents`` runs in ``propose`` with no ``try``: a fault in the drive's
    code fails the whole proposer, so ``long_term`` proposes and buys nothing that minute and the cycle's errors name the fault. Once the drive is removed the cause
    cannot happen and the same cycle buys (this test then checks that the buy goes out)."""
    def boom(*_a, **_k):
        raise RuntimeError("the drive's code failed")

    world = support.build_world(tmp_path)
    has_drive = hasattr(app_module, "_opening_drive_intents")
    if has_drive:
        monkeypatch.setattr(app_module, "_opening_drive_intents", boom)
    with support.patched_engine_time(world):
        result = support.cycle(world, support.at(support.NORMAL_DAY, 10, 0))
    buys = [o for o in world.venue.placed.values() if not (o.intent.meta or {}).get("exit")]
    if has_drive:
        assert not buys, "long_term bought in a cycle in which the drive's code raised (the base drops it)"
        assert any("the drive's code failed" in str(e) for e in result.errors), [str(e)[:120] for e in result.errors]
    else:
        assert len(buys) == 1 and (buys[0].intent.meta or {}).get("strategy") == "long_term"


def test_a_stand_in_for_a_news_buy_took_the_room_of_a_long_term_buy(tmp_path):
    """INTENDED CHANGE of G3 and G2 (the plan's "Effect on trading"). R1, R14 and R15 count every open position, so an open lot that another strategy bought (a news
    buy, until G3; a desk mirror buy, until G2) takes room that a later ``long_term`` buy then lacks. The stand-in is an untagged lot of $840 on a $1,000 book:
    ``long_term``'s candidate is refused by R14 or R15; with no such lot the same candidate is allowed and bought."""
    with_lot = support.build_world(tmp_path / "with", lots=({"strike": 430.0, "right": "C", "paid": 8.40, "tagged": False},))
    with support.patched_engine_time(with_lot):
        support.cycle(with_lot, support.at(support.NORMAL_DAY, 10, 0))
    refused = [v for out in with_lot.outcomes for v in out["verdicts"] if not v["allowed"]]
    assert refused and any(f.startswith(("R14", "R15")) for v in refused for f in v["failures"]), with_lot.outcomes[0]["verdicts"]
    assert not [o for out in with_lot.outcomes for o in out["orders"]], "a long_term buy was sent beside a lot that took its room"
    without = support.build_world(tmp_path / "without")
    with support.patched_engine_time(without):
        support.cycle(without, support.at(support.NORMAL_DAY, 10, 0))
    assert [o for out in without.outcomes for o in out["orders"] if not o["exit"]], "the same candidate was not bought on a book with room"
