"""PM-B reads the pre-market view; its 'pending PM-B' dead-symbol baseline lines must be gone.

The existing ``test_a_pending_wiring_entry_outlived_its_owner`` reads only the ``G-<x>``
kind, so four ``pending PM-B`` lines would have outlived the group that owned them without
anything noticing -- the same gap ``test_a_pending_pm_c_line_outlived_its_owner`` closed for
PM-C. ``build_view``, ``PremarketView``, ``TodayView`` and ``InputView`` are now reached from
``tbot.web.api`` (``GET /api/premarket``), and the validator agrees.
"""
from __future__ import annotations

import importlib.util
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
BASELINE = ROOT / "scripts" / "dead_symbols_baseline.txt"
PM_B = {"tbot.learning.premarket:InputView", "tbot.learning.premarket:PremarketView",
        "tbot.learning.premarket:TodayView", "tbot.learning.premarket:build_view"}


def test_a_pending_pm_b_line_outlived_its_owner():
    text = BASELINE.read_text()
    assert "pending PM-B" not in text, "a 'pending PM-B' line is still in the baseline"
    assert "belong to PM-B" not in text, "the comment still says PM-B owns the view"
    listed = {ln.split()[0] for ln in text.splitlines()
              if ln.startswith("tbot.") and ".premarket:" in ln}
    assert not (listed & PM_B), f"PM-B symbols still listed as dead: {sorted(listed & PM_B)}"
    # The permanent PM-A line is not PM-B's to remove.
    assert "tbot.compute.premarket:params_fingerprint" in listed


def test_a_symbol_pm_b_reads_was_still_dead_to_the_validator():
    """The other direction: the validator's own call graph reaches all four from the entry
    points. If the route's call to ``build_view`` went, the baseline line would be needed again
    and this names it."""
    spec = importlib.util.spec_from_file_location(
        "validate_requirements", ROOT / "scripts" / "validate_requirements.py")
    validator = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("validate_requirements", validator)
    spec.loader.exec_module(validator)
    graph = validator.CallGraph.build(validator.SRC, validator.PACKAGE)
    ops = tuple(validator.ENTRY_POINTS) + validator.script_called_symbols(
        graph, validator.SCRIPTS, validator.ENTRY_POINTS)
    dead = {s.node_id for s in graph.reachable(ops).dead_symbols()}
    still_dead = sorted(PM_B & dead)
    assert not still_dead, (
        f"unreached from the entry points, and no longer in the baseline: {still_dead}")
