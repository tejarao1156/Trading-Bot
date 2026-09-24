"""A book with nothing priceable must not publish a gamma flip.

``zero_gamma_level`` returned the first grid point whenever that point's net
exposure was exactly zero. A book in which no row can be priced -- every open
interest unpublished, no volatility anywhere -- has a profile that is ``0.0`` at
every point, so the "flip" came out as ``spot * 0.88`` under every floor.

Measured on the 2026-09-03 Cboe capture (spot $372.805) with the open interest
marked unpublished on all 4,720 rows: regime ``positive``, flip = flip_low =
flip_high = $328.07, net GEX $0, and the dashboard sentence read "positive
gamma: spot $372.81 is above the flip at $328.07 [$328.07-$328.07, 0.0% of
spot]". ``storage/history.py`` stored that level and ``/api/market`` served it
as ``gex.flip``. The number was invented from an empty input.

A zero at a grid point is still a real flip when the profile is nonzero
elsewhere -- that direction is pinned below, so the guard cannot swallow a
genuine touch.
"""

from __future__ import annotations

import dataclasses

from tbot.compute.gex import (
    GammaRegime,
    gamma_profile,
    read_gamma_regime,
    zero_gamma_level,
)
from tests.conftest import SNAP_ASOF


def _unpublished(snapshot):
    quotes = [dataclasses.replace(q, open_interest=0.0, open_interest_known=False)
              for q in snapshot.quotes]
    return dataclasses.replace(snapshot, quotes=quotes)


def test_an_empty_book_publishes_no_invented_gamma_flip(snapshot):
    empty = _unpublished(snapshot)

    # The history and /api/market path.
    profile = gamma_profile(empty, SNAP_ASOF)
    assert all(g == 0.0 for _, g in profile), "precondition: nothing is priceable"
    assert zero_gamma_level(profile) is None

    # The trading loop's path.
    read = read_gamma_regime(empty, SNAP_ASOF)
    assert read.regime is GammaRegime.UNKNOWN
    assert read.flip is None and read.flip_low is None and read.flip_high is None
    assert "328.07" not in read.describe()
    assert not read.is_certain


def test_an_all_zero_profile_has_no_zero_crossing():
    flat = [(300.0 + i, 0.0) for i in range(25)]
    assert zero_gamma_level(flat) is None


def test_a_zero_that_sits_between_opposite_signs_is_still_the_flip():
    """The other direction: a genuine touch at a grid point stays the answer."""
    profile = [(340.0, -5.0), (345.0, 0.0), (350.0, +5.0)]
    assert zero_gamma_level(profile) == 345.0


def test_the_recorded_book_still_finds_its_flip(snapshot):
    """Requirement zero: the guard must not remove a flip from a real book."""
    flip = zero_gamma_level(gamma_profile(snapshot, SNAP_ASOF))
    assert flip is not None
    assert snapshot.spot * 0.88 < flip < snapshot.spot * 1.12
