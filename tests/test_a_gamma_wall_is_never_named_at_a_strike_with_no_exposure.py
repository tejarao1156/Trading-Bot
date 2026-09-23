"""A call wall needs a call. A put wall needs a put.

``GexResult.call_wall`` was ``max(by_strike, key=call_gex)``. When no call in
the book could be priced, every ``call_gex`` is ``0.0``, ``max`` returns the
first element, and the call wall came out as the lowest strike in the book.
Measured on the 2026-09-03 capture with only its puts: ``call_wall=5.0`` with a
largest call exposure of $0.00. ``/api/market`` serves ``g.call_wall`` to the
dashboard, while ``walls_for_expiry`` on the same rows correctly returned
``None`` -- two wall computations in one module disagreeing on one book.
"""

from __future__ import annotations

import dataclasses

import pytest

from tbot.compute.gex import compute_gex


def _only(snapshot, right):
    return dataclasses.replace(
        snapshot, quotes=[q for q in snapshot.quotes if q.right == right])


def test_a_gamma_wall_is_never_named_at_a_strike_with_no_exposure(snapshot):
    puts_only = compute_gex(_only(snapshot, "P"))
    assert puts_only.call_total == 0.0, "precondition: no call exposure at all"
    assert puts_only.call_wall is None
    assert puts_only.put_wall is not None

    calls_only = compute_gex(_only(snapshot, "C"))
    assert calls_only.put_total == 0.0, "precondition: no put exposure at all"
    assert calls_only.put_wall is None
    assert calls_only.call_wall is not None


def test_a_named_wall_carries_real_exposure(snapshot):
    """Requirement zero: the whole book's walls are still found, and are real."""
    g = compute_gex(snapshot)
    by = {s.strike: s for s in g.by_strike}
    assert g.call_wall is not None and by[g.call_wall].call_gex > 0
    assert g.put_wall is not None and by[g.put_wall].put_gex < 0
    assert by[g.call_wall].call_gex == pytest.approx(max(s.call_gex for s in g.by_strike))
    assert by[g.put_wall].put_gex == pytest.approx(min(s.put_gex for s in g.by_strike))
