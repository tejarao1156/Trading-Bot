"""Parity for the local mirrors ``tbot.llm.param_council`` keeps because the
model layer may not import ``tbot.storage`` or ``tbot.learning.tier_promotion``
(``tests/test_model_layer_import_boundary.py``).

``tbot.learning.tier_promotion`` and ``tbot.paper_trading.compute.long_term``/
``tbot.shadow_learning.strategy_space`` landed in this worktree on 8 Nov 2026 (the base merge
this task's own Step 0 brought in), so every check below now runs for real,
never a documented no-op: ``TUNABLE_BOUNDS_MIRROR`` is checked against the real
``tbot.storage.config_table.BOUNDS`` for completeness (every one of
``tier_promotion.TUNABLE_KEYS``'s nine keys, not just the four this module
started with) as well as correctness, and ``HIGHER_STAKES_STRATEGIES`` against
the real ``STRATEGY_TAGS``.
"""
from __future__ import annotations

from tbot.llm.param_council import (
    HIGHER_STAKES_STRATEGIES,
    RELATED_SETTINGS_MIRROR,
    TUNABLE_BOUNDS_MIRROR,
)


def test_bounds_mirror_matches_the_real_bounds_for_every_key_it_knows():
    """The real ``BOUNDS`` dict must agree with the mirror for every key the
    mirror declares. A key the mirror does NOT declare is allowed to differ
    from, or be absent from, BOUNDS -- the module says "range unknown" for
    those rather than guessing, and this test does not require every BOUNDS
    key to be mirrored, only every mirrored key to be correct."""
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


def test_bounds_mirror_covers_every_tunable_key_now_that_tier_promotion_exists():
    """Completeness, not just correctness, now that the real module exists: the
    mirror should know a range for every one of ``tier_promotion.TUNABLE_KEYS``'s
    nine keys -- a gap here silently falls back to "an unknown share of its
    allowed range" in the magnitude question's own prompt text, which this test
    exists to catch rather than let drift unnoticed."""
    from tbot.learning.tier_promotion import TUNABLE_KEYS

    every_tunable_key = {key for keys in TUNABLE_KEYS.values() for key in keys}
    missing = sorted(every_tunable_key - set(TUNABLE_BOUNDS_MIRROR))
    assert not missing, f"tunable keys with no mirrored bound: {missing}"


def test_bounds_mirror_has_no_numeric_bound_with_a_non_positive_span():
    for key, (lo, hi) in TUNABLE_BOUNDS_MIRROR.items():
        assert hi > lo, key


def test_higher_stakes_strategies_matches_tier_promotion_naming_of_long_term():
    """Mirrors ``tbot.risk.jev_hook.NAMED_STRATEGY``'s own pattern: a cross-
    boundary constant is pinned locally and checked against the real one by a
    parity test that lives outside the model layer, able to import both sides.
    """
    from tbot.learning.tier_promotion import STRATEGY_TAGS

    assert "long_term" in STRATEGY_TAGS
    assert frozenset({"long_term"}) == HIGHER_STAKES_STRATEGIES


def test_related_settings_mirror_names_are_real_settings_keys():
    """Every name in :data:`RELATED_SETTINGS_MIRROR` (question 4's "other active
    settings" context) is a real, currently-shipped settings key -- never a
    typo or a retired dial silently sent to a model as though it still existed.
    """
    from tbot.config import DEFAULTS

    bad = []
    for strategy, names in RELATED_SETTINGS_MIRROR.items():
        for name in names:
            if name not in DEFAULTS:
                bad.append((strategy, name))
    assert not bad, f"related-settings names that are not real settings keys: {bad}"


def test_related_settings_mirror_never_names_a_tunable_key_as_its_own_strategys_other_setting():
    """A strategy's list exists to feed the conflict question about ITS OTHER
    dials; it would be a confusing (though not unsafe) question to ask whether
    a change conflicts with the very setting already named as under review, so
    none of the nine ``TUNABLE_KEYS`` appear in any strategy's own list here --
    :func:`tbot.llm.param_council.related_settings_for` also strips the key
    actually being reviewed at call time, as a second, independent guard."""
    from tbot.learning.tier_promotion import TUNABLE_KEYS

    for strategy, tunable in TUNABLE_KEYS.items():
        overlap = set(RELATED_SETTINGS_MIRROR.get(strategy, ())) & set(tunable)
        assert not overlap, f"{strategy}: {overlap}"
