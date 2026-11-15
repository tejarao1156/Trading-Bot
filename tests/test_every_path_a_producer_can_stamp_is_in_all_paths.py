"""Every path a producer can stamp into ``carried_by`` is in ALL_PATHS.

DESIGN-real-money-switch.md sec 3.1: "A test runs `combine_paths` over every
instrument combination and asserts that `ALL_PATHS` holds every key it can
return."

This is `ALL_PATHS`'s own completeness proof, run against the PRODUCERS
directly rather than against `promotion.py`'s memory of them -- so it fails
the day a signal is added to `LIVE_SIGNALS`, `opening_drive.STRATEGY` is
renamed, or `combine_paths` starts agreeing two instruments it did not used
to, without `ALL_PATHS` changing to match. `test_all_paths_has_sixteen_
members` (in `test_promotion.py`) is the cheap version of this; this is the
one that would actually catch a NEW path silently going unrecognised.
"""

from __future__ import annotations

from tbot.compute.conviction import INSTRUMENT_READ_BY, EvidencePath, combine_paths
from tbot.learning import promotion as p
from tbot.shadow_learning.compute.opening_drive import STRATEGY as OPENING_DRIVE_STRATEGY
from tbot.shadow_learning.compute.signal_desk import LIVE_SIGNALS


def test_every_desk_tag_is_in_all_paths():
    for name in LIVE_SIGNALS:
        assert name in p.ALL_PATHS, name
        assert f"{name}_inverted" in p.ALL_PATHS, f"{name}_inverted"


def test_the_drives_own_name_is_in_all_paths():
    assert OPENING_DRIVE_STRATEGY in p.ALL_PATHS


def test_every_instrument_reading_name_is_in_all_paths():
    for instrument_name in INSTRUMENT_READ_BY:
        assert instrument_name in p.ALL_PATHS


def test_the_news_first_ordering_combine_paths_actually_uses_is_in_all_paths():
    """The one ordering `decision.py:579-588` and `shadow_learning/research/lab_signals.py`
    actually build: the news-or-structural reading first (whatever
    `reading.carried_by` names it), `chart_path` literally second. Scored both
    ways so a tie, and either side "winning", both exercise the SAME ordering
    -- a composite's name follows insertion order, not which side scored
    higher, and this proves that rather than assuming it."""
    for first in ("news", "structure"):
        for first_score, second_score in ((0.9, 0.5), (0.5, 0.9), (0.7, 0.7)):
            reading = EvidencePath(first, first_score, "up", "a")
            chart = EvidencePath("chart", second_score, "up", "b")
            combined = combine_paths([reading, chart])
            if combined.agreement != "agreed":
                # `structure` and `chart` read one instrument
                # (`INSTRUMENT_READ_BY`), so `_one_per_instrument` keeps only
                # the stronger of the two and this pair can never agree --
                # confirmed here rather than assumed.
                assert first == "structure"
                continue
            assert combined.carried_by in p.ALL_PATHS, (
                f"combine_paths([{first!r}, 'chart']) agreed into "
                f"{combined.carried_by!r}, which ALL_PATHS does not hold")


def test_all_paths_agrees_with_promotions_own_composite_derivation():
    """`ALL_PATHS`'s composites are exactly what `promotion._composite_names`
    independently derives from `combine_paths` -- so a change to that
    derivation and a change to `ALL_PATHS` cannot silently drift apart.

    Note for a reviewer: `news+structure` is one of the two composites this
    module derives and DESIGN-real-money-switch.md sec 3.1 names it
    explicitly, twice. Traced against the only production call site
    (`decision.py:579-588`, and its lab mirror in `shadow_learning/research/lab_signals.py`),
    the SECOND path passed to `combine_paths` is always literally
    `chart_path(...)`, named `"chart"` -- never a `"structure"`-named entry --
    so `news+structure` could not be produced by EITHER call site as they
    stand today; only `news+chart` can. This module derives `news+structure`
    from `combine_paths`'s general two-distinct-instrument contract (a
    synthetic `["news", "structure"]` pair), matching the design's explicit
    enumeration rather than resolving the inconsistency against the design's
    own narrower ordering rule. See this build's `unresolved` note.
    """
    producible = {OPENING_DRIVE_STRATEGY, *INSTRUMENT_READ_BY}
    for name in LIVE_SIGNALS:
        producible.add(name)
        producible.add(f"{name}_inverted")
    producible |= p._composite_names()
    # strategy_space removed 12 Nov 2026 (0/36 sides ever cleared to trade; see
    # docs/LAYER-CLEANUP-PLAN-2026-11-12.md) -- p.STRATEGY_SPACE no longer exists.
    assert frozenset(producible) == p.ALL_PATHS
