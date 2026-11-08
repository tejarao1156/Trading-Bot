"""Parity for the two local mirrors ``tbot.llm.param_council`` keeps because the
model layer may not import ``tbot.storage`` or ``tbot.learning.tier_promotion``
(``tests/test_model_layer_import_boundary.py``).

**Both checks degrade to a documented no-op, never a false pass, while the
module they compare against does not exist in this worktree.** At the time this
file was written, a repository-wide search found no
``tbot.learning.tier_promotion`` anywhere here (a parallel group's build, landing
by a separate merge); ``tbot.storage.config_table.BOUNDS`` does exist today and
is checked for real. Once ``tier_promotion`` lands, this file's own skip
disappears and the parity check runs -- nothing about it needs to change by
hand.
"""
from __future__ import annotations

import pytest

from tbot.llm.param_council import HIGHER_STAKES_STRATEGIES, TUNABLE_BOUNDS_MIRROR


def test_bounds_mirror_matches_the_real_bounds_for_every_key_it_knows():
    """The real ``BOUNDS`` dict (confirmed present in this worktree) must agree
    with the mirror for every key the mirror declares. A key the mirror does NOT
    declare is allowed to differ from, or be absent from, BOUNDS -- the module
    says "range unknown" for those rather than guessing, and this test does not
    require every BOUNDS key to be mirrored, only every mirrored key to be
    correct."""
    from tbot.storage.config_table import BOUNDS

    assert TUNABLE_BOUNDS_MIRROR, "the mirror is empty; nothing to check"
    mismatches = []
    missing = []
    for key, bounds in TUNABLE_BOUNDS_MIRROR.items():
        if key not in BOUNDS:
            missing.append(key)
            continue
        if tuple(BOUNDS[key]) != tuple(bounds):
            mismatches.append((key, bounds, BOUNDS[key]))
    assert not missing, f"mirrored keys absent from the real BOUNDS: {missing}"
    assert not mismatches, f"mirror drifted from the real BOUNDS: {mismatches}"


def test_bounds_mirror_has_no_numeric_bound_with_a_non_positive_span():
    for key, (lo, hi) in TUNABLE_BOUNDS_MIRROR.items():
        assert hi > lo, key


def test_higher_stakes_strategies_matches_tier_promotion_naming_of_long_term():
    """Mirrors ``tbot.risk.jev_hook.NAMED_STRATEGY``'s own pattern: a cross-
    boundary constant is pinned locally and checked against the real one by a
    parity test that lives outside the model layer, able to import both sides.
    """
    try:
        from tbot.learning.tier_promotion import STRATEGY_TAGS
    except ModuleNotFoundError:
        pytest.skip(
            "tbot.learning.tier_promotion does not exist in this worktree yet "
            "(a parallel group's build); HIGHER_STAKES_STRATEGIES is pinned "
            "locally per the task brief and will be parity-checked for real "
            "once that module lands")
    # STRATEGY_TAGS's exact shape is not known ahead of that module landing; the
    # one thing this checks is that whatever names "long_term" there agrees with
    # the one name this module also calls higher-stakes.
    long_term_names = {str(k) for k in STRATEGY_TAGS} | {
        str(v) for v in STRATEGY_TAGS.values()} if isinstance(STRATEGY_TAGS, dict) else {
        str(v) for v in STRATEGY_TAGS}
    assert "long_term" in long_term_names
    assert frozenset({"long_term"}) == HIGHER_STAKES_STRATEGIES
