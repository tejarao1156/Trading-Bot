"""A contract past its expiration moment has no exposure, and is not priced.

A snapshot taken after 16:00 Eastern on an expiry day still carries that day's
series until the vendor drops it overnight. ``years_to_expiry`` floors an
expired contract to one hour, ``priced_rows`` then floors that to
``MIN_DTE_DAYS``, and every expired contract was priced as if about 1.39 days
remained.

Measured on the 2026-09-03 capture re-stamped to 2026-09-04 21:00Z (17:00 ET),
after that Friday's series expired: net GEX $741.8M with the 09-04 rows, against
$377.4M without them -- about half the reading was contracts that no longer
existed. The live ``gex_levels`` history shows the same shape on 2026-09-21, an
expiry day, from 19:31Z through 01:42Z the next morning. It reaches
``gex_levels`` through ``storage/history.py`` and the dashboard through
``/api/market``.

The other direction matters as much: one minute before the close, the day's
series is alive and must stay in the reading.
"""

from __future__ import annotations

import dataclasses
import datetime as dt

import pytest

from tbot.compute.gex import compute_gex, gamma_profile, walls_for_expiry, zero_gamma_level

EXPIRY = dt.date(2026, 9, 4)
AFTER_CLOSE = dt.datetime(2026, 9, 4, 21, 0, tzinfo=dt.UTC)     # 17:00 ET
BEFORE_CLOSE = dt.datetime(2026, 9, 4, 19, 59, tzinfo=dt.UTC)   # 15:59 ET


def _at(snapshot, ts):
    return dataclasses.replace(snapshot, snapshot_ts=ts, ingest_ts=ts)


def _without_expiry(snap):
    return dataclasses.replace(snap, quotes=[q for q in snap.quotes if q.expiry != EXPIRY])


def test_an_expired_contract_carries_no_gamma_exposure_after_the_close(snapshot):
    late = _at(snapshot, AFTER_CLOSE)
    g = compute_gex(late)
    reference = compute_gex(_without_expiry(late))

    assert g.total == pytest.approx(reference.total)
    assert g.contracts_used == reference.contracts_used
    assert EXPIRY not in g.by_expiry
    # Counted, not silently dropped: 211 of the day's 270 rows carried open interest.
    assert g.detail is not None and g.detail.expired == 211
    assert "211 expired" in g.detail.describe()
    # Expired contracts are not a gap in the map, so the reading is not a floor
    # on their account.
    assert g.detail.positionable == reference.detail.positionable

    # The flip is read off the same population.
    asof = dt.date(2026, 9, 4)
    assert zero_gamma_level(gamma_profile(late, asof)) == pytest.approx(
        zero_gamma_level(gamma_profile(_without_expiry(late), asof)))

    # And the day's own walls no longer exist.
    w = walls_for_expiry(late, EXPIRY)
    assert w.call_wall is None and w.put_wall is None and w.net == 0.0


def test_a_contract_one_minute_before_the_close_is_still_priced(snapshot):
    """Requirement zero: the day's series is live until the close."""
    early = _at(snapshot, BEFORE_CLOSE)
    g = compute_gex(early)
    assert EXPIRY in g.by_expiry
    assert g.detail is not None and g.detail.expired == 0
    assert g.contracts_used == compute_gex(_without_expiry(early)).contracts_used + 211
    w = walls_for_expiry(early, EXPIRY)
    assert w.call_wall is not None and w.put_wall is not None
