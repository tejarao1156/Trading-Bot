"""VOLUME-ADX-29-OCT: cumulative intraday volume versus "normal" at the same point in the
session -- research arithmetic for docs/audit/research/integration-design-volume-adx-2026-10-29.md
(an opening-range breakout gated on an unusually busy day), not yet wired into the live cycle.

Mirrors tests/test_premarket_volume_flag.py's own style and coverage exactly, because
``read_intraday_volume_flag``/``intraday_volume_baseline`` deliberately mirror
``read_premarket_volume_flag``/``premarket_volume_baseline``'s own discipline -- a different
question, the same "unknown is not zero" rules.
"""
from __future__ import annotations

import pytest

from tbot.compute.shock import (
    DEFAULT_INTRADAY_VOLUME_BASELINE_WINDOW,
    IntradayVolumeFlag,
    intraday_volume_baseline,
    read_intraday_volume_flag,
)

# ---------------------------------------------------------- the pure ratio

def test_a_known_ratio_is_computed_correctly():
    r = read_intraday_volume_flag(8_000_000.0, 1_000_000.0, threshold=8.0)
    assert r is not None
    assert r.ratio == pytest.approx(8.0)
    assert r.flagged is True


def test_a_ratio_just_under_the_threshold_is_not_flagged():
    r = read_intraday_volume_flag(7_990_000.0, 1_000_000.0, threshold=8.0)
    assert r is not None
    assert r.ratio == pytest.approx(7.99)
    assert r.flagged is False


def test_a_ratio_at_exactly_the_threshold_is_flagged():
    """>=, not >, so the boundary itself counts -- same rule as the premarket flag."""
    r = read_intraday_volume_flag(8_000_000.0, 1_000_000.0, threshold=8.0)
    assert r is not None and r.flagged is True


def test_a_custom_threshold_is_honoured():
    r = read_intraday_volume_flag(300.0, 100.0, threshold=2.0)
    assert r is not None and r.ratio == pytest.approx(3.0) and r.flagged is True


def test_normal_intraday_volume_is_not_flagged():
    r = read_intraday_volume_flag(1_100_000.0, 1_000_000.0, threshold=8.0)
    assert r is not None and r.ratio == pytest.approx(1.1) and r.flagged is False


@pytest.mark.parametrize("volume,baseline", [
    (None, 1_000_000.0),
    (1_000_000.0, None),
    (None, None),
    (0.0, 1_000_000.0),
    (-5.0, 1_000_000.0),
    (1_000_000.0, 0.0),
    (1_000_000.0, -1.0),
])
def test_unknown_is_not_zero_for_either_input(volume, baseline):
    """A missing or non-positive input yields None, never a ratio against an invented number."""
    assert read_intraday_volume_flag(volume, baseline, threshold=8.0) is None


def test_a_non_positive_threshold_is_refused():
    assert read_intraday_volume_flag(1_000_000.0, 1_000_000.0, threshold=0.0) is None
    assert read_intraday_volume_flag(1_000_000.0, 1_000_000.0, threshold=-1.0) is None


def test_flagged_is_a_property_of_ratio_and_threshold_only():
    """Cannot be constructed to disagree with its own ratio."""
    f = IntradayVolumeFlag(cumulative_volume=16.0, baseline_volume=2.0,
                           ratio=8.0, threshold=8.0)
    assert f.flagged is True


def test_describe_names_the_ratio_and_shares():
    r = read_intraday_volume_flag(8_000_000.0, 1_000_000.0, threshold=8.0)
    text = r.describe()
    assert "8.0x normal" in text and "FLAGGED" in text
    not_flagged = read_intraday_volume_flag(1_000_000.0, 1_000_000.0, threshold=8.0)
    assert "normal" in not_flagged.describe() and "FLAGGED" not in not_flagged.describe()


# ------------------------------------------------------------ the trailing baseline
def test_baseline_is_none_below_the_window():
    values = [1_000_000.0] * (DEFAULT_INTRADAY_VOLUME_BASELINE_WINDOW - 1)
    assert intraday_volume_baseline(values) is None


def test_baseline_is_the_mean_at_exactly_the_window():
    values = [1_000_000.0] * DEFAULT_INTRADAY_VOLUME_BASELINE_WINDOW
    assert intraday_volume_baseline(values) == pytest.approx(1_000_000.0)


def test_baseline_drops_missing_and_non_positive_entries_before_counting():
    """A zero or missing session volume is almost always a feed gap, not a quiet morning, and
    must not drag "normal" down -- it must not even count toward the window."""
    values = ([1_000_000.0] * DEFAULT_INTRADAY_VOLUME_BASELINE_WINDOW
              + [None, 0.0, -1.0])
    assert intraday_volume_baseline(values) == pytest.approx(1_000_000.0)

    thin = [1_000_000.0] * (DEFAULT_INTRADAY_VOLUME_BASELINE_WINDOW - 1) + [None, 0.0]
    assert intraday_volume_baseline(thin) is None


def test_baseline_order_does_not_matter():
    values = [900_000.0, 1_100_000.0] * (DEFAULT_INTRADAY_VOLUME_BASELINE_WINDOW // 2)
    forward = intraday_volume_baseline(values)
    backward = intraday_volume_baseline(list(reversed(values)))
    assert forward == pytest.approx(backward) == pytest.approx(1_000_000.0)


def test_a_custom_window_is_honoured():
    values = [500_000.0, 500_000.0, 500_000.0]
    assert intraday_volume_baseline(values, window=3) == pytest.approx(500_000.0)
    assert intraday_volume_baseline(values, window=4) is None
