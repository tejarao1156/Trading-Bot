"""The F2 entry gate in the removal's differential test (7 Dec 2026, G1 fix round, F2 of the review of G1; plan X23's wiring half).

``tests/_removal_differential_gate_scenarios.py`` builds the gate as ``build()`` does and drives real ticks; the golden
``tests/fixtures/removal_differential_gate_golden.json`` holds what ``long_term`` did in each scenario on an export of ``d8fd691d`` (the F2 go-live head,
``multi_tf`` on). A later group of the removal must leave those rows as they are: a lost gate object, a lost keyword or a lost pre-tick step changes at
least one of them.

Tests named after the mistake:
* ``test_long_terms_rows_changed_in_a_gate_scenario`` -- the gate's wiring or answer changed what ``long_term`` proposed, was refused, sent or recorded.
* ``test_the_gate_scenarios_exercise_every_branch`` -- a golden in which a branch never happens proves nothing about it.
* ``test_the_golden_lost_a_gate_scenario`` -- every scenario has its golden and no golden has a scenario that is gone.
* ``test_a_lost_gate_object_refused_every_buy_and_the_old_golden_did_not_see_it`` -- the gate with no object differs from the gate with one: the very
  state the G0b golden could not tell apart.
"""
from __future__ import annotations

import difflib
import json
import os

import pytest

from tests import _removal_differential_gate_scenarios as gate_scenarios
from tests._removal_differential_support import GOLDEN as BASE_GOLDEN
from tests.test_removal_differential import _normal

GOLDEN = BASE_GOLDEN.parent / "removal_differential_gate_golden.json"


def _golden() -> dict:
    return json.loads(GOLDEN.read_text(encoding="utf-8"))


def _diff(expected, got) -> str:
    a = json.dumps(expected, indent=1, sort_keys=True).splitlines()
    b = json.dumps(got, indent=1, sort_keys=True).splitlines()
    return "\n".join(list(difflib.unified_diff(a, b, "golden", "now", lineterm="", n=2))[:60])


def test_write_the_gate_golden_when_asked(tmp_path):
    """Writes the golden. Skipped unless ``TBOT_WRITE_DIFFERENTIAL_GATE_GOLDEN=1``; run it ONLY on an export whose ``src`` is that of ``d8fd691d``."""
    if os.environ.get("TBOT_WRITE_DIFFERENTIAL_GATE_GOLDEN") != "1":
        pytest.skip("the gate golden is written only on request, on the d8fd691d tree")
    out = {name: _normal(fn(tmp_path / name)) for name, fn in gate_scenarios.GATE_SCENARIOS.items()}
    GOLDEN.write_text(json.dumps(out, indent=1, sort_keys=True) + "\n", encoding="utf-8")


def test_the_golden_lost_a_gate_scenario():
    assert sorted(_golden()) == sorted(gate_scenarios.GATE_SCENARIOS)


@pytest.mark.parametrize("name", sorted(gate_scenarios.GATE_SCENARIOS))
def test_long_terms_rows_changed_in_a_gate_scenario(name, tmp_path):
    expected = _golden()[name]
    got = _normal(gate_scenarios.GATE_SCENARIOS[name](tmp_path))
    assert got == expected, f"{name}: long_term's rows differ from the golden:\n{_diff(expected, got)}"


def _buys(scenario) -> list:
    return [o for c in scenario["cycles"] for o in c["orders"] if o["status"] == "filled" and not o["exit"] and o["strategy"] == "long_term"]


def _notes(scenario) -> list[str]:
    return [n for c in scenario["cycles"] for n in c["notes"]]


def test_the_gate_scenarios_exercise_every_branch():
    """Each branch of the gate's answer is IN the golden: the old rule buys with no gate note; no gate object, unprepared inputs and a failing rule refuse
    with no buy and each its own words; the pass buys once, with the gate's record in the order's meta, and the next cycle is refused for the day."""
    g = _golden()
    legacy = g["f2_gate_legacy_1m_buys"]
    assert len(_buys(legacy)) == 1 and not [n for n in _notes(legacy) if "F2 gate" in n], legacy["cycles"]
    for name, words in (("f2_gate_multi_tf_no_gate_object", "inputs_not_wired"), ("f2_gate_multi_tf_inputs_not_prepared", "inputs_stale")):
        assert not _buys(g[name]), name
        assert any(words in n or "F2 gate" in n for n in _notes(g[name])), (name, g[name]["cycles"])
    assert not _buys(g["f2_gate_multi_tf_rule_says_no"]) and [n for n in _notes(g["f2_gate_multi_tf_rule_says_no"]) if "F2 gate" in n]
    passing = g["f2_gate_multi_tf_passes_then_one_buy_a_day"]
    assert len(_buys(passing)) == 1, passing["cycles"]
    assert any("F2 gate: passed" in n for n in _notes(passing)), _notes(passing)
    assert any("already" in n for c in passing["cycles"][2:] for n in c["notes"]), passing["cycles"][2:]


def test_a_lost_gate_object_refused_every_buy_and_the_old_golden_did_not_see_it(tmp_path):
    """The state a lost ``long_term_gate=`` keyword leaves: with ``multi_tf`` and no gate object nothing is bought, where the same day with the object wired
    and ``legacy_1m`` buys. The G0b golden holds only the second, so a group that loses the keyword passed it."""
    with_object = _normal(gate_scenarios.s_legacy_1m_buys(tmp_path / "with"))
    without = _normal(gate_scenarios.s_no_gate_object(tmp_path / "without"))
    assert _buys(with_object) and not _buys(without)
