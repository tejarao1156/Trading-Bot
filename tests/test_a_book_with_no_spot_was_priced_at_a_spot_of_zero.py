"""A Cboe book with no underlying price was carried as a book at spot zero.

``parse_cboe`` reads ``current_price`` for the spot and falls back to ``close``.
When both are absent, ``_f`` supplied its conservative zero, and the snapshot
went out with ``spot=0.0`` and 4,720 quotes. The comment beside the fallback
said "a zero spot is refused downstream by name" -- and exactly one reader,
``freshmark._usable``, did. The rest divide by it.

Measured on the 2026-09-03 capture with both fields removed: ``build_view``
raised ``ZeroDivisionError`` at ``repricer.build_surface``
(``math.log(q.strike / snap.spot)``), reached through
``marketview.build_view -> gex.read_gamma_regime``. The engine records that as
a propose-stage error, so no entry could open for as long as that book won the
router, and the dashboard kept the previous cycle's view with nothing saying
why. ``contracts.py`` and ``history.py`` divide by ``snap.spot`` too, so a guard
in the repricer alone would only move the traceback.

Unknown is not zero. A chain with no price for the stock is not a chain the
bot can price anything from, so the parser refuses it where the zero was
created, and the router -- which already catches a source's exception as that
source's failure and moves on -- takes the next source by measured quality.
The repricer keeps its own guard as well, because four other parsers build
snapshots and none of them is this file.
"""
from __future__ import annotations

import copy
import dataclasses
import datetime as dt
import json
import math

import pytest

from tbot.compute.repricer import build_surface, reprice
from tbot.data.chain import parse_cboe
from tbot.data.chain_router import ChainRouter
from tests.conftest import SNAP_ASOF, SNAP_INGEST


def _without(payload: dict, *keys: str) -> dict:
    out = copy.deepcopy(payload)
    for k in keys:
        out["data"].pop(k, None)
    return out


# --- the parser -----------------------------------------------------------


def test_a_payload_with_no_current_price_and_no_close_is_refused_not_spot_zero(
        chain_payload):
    """The mistake itself: absent price became ``spot=0.0`` on a live book."""
    bad = _without(chain_payload, "current_price", "close")
    with pytest.raises(ValueError, match="spot"):
        parse_cboe(bad, ingest_ts=SNAP_INGEST, asof=SNAP_ASOF)


@pytest.mark.parametrize("close", [0, "0", "", "--", "NaN", -1.0, None])
def test_a_close_that_is_not_a_price_does_not_become_the_spot(chain_payload, close):
    """Every spelling ``_f`` flattens to zero, and a negative close, which
    ``math.log`` would raise on instead."""
    bad = _without(chain_payload, "current_price")
    bad["data"]["close"] = close
    with pytest.raises(ValueError, match="spot"):
        parse_cboe(json.dumps(bad), ingest_ts=SNAP_INGEST, asof=SNAP_ASOF)


def test_close_still_stands_in_for_spot_when_only_current_price_is_missing(
        chain_payload):
    """Requirement zero, the other direction: the documented fallback survives.
    A book whose live field is missing but whose close is a price still parses,
    in full, at that close."""
    close = float(chain_payload["data"]["close"])
    assert close > 0, "fixture precondition: the capture carries a close"
    snap = parse_cboe(_without(chain_payload, "current_price"),
                      ingest_ts=SNAP_INGEST, asof=SNAP_ASOF)
    assert snap.spot == close
    assert snap.underlying_last is None
    assert len(snap.quotes) == 4720


def test_the_captured_book_parses_exactly_as_before(chain_payload):
    """The live shape is untouched: same spot, same 4,720 quotes."""
    snap = parse_cboe(chain_payload, ingest_ts=SNAP_INGEST, asof=SNAP_ASOF)
    assert snap.spot == float(chain_payload["data"]["current_price"])
    assert len(snap.quotes) == 4720


def test_the_router_takes_the_next_source_when_cboe_has_no_spot(
        chain_payload, snapshot):
    """Where the refusal lands. The router catches a source's exception as that
    source's failure -- it does not reach the cycle -- and the next source is
    chosen. Before the fix the zero-spot book was *returned*, and could win."""
    bad = _without(chain_payload, "current_price", "close")

    def cboe(now):
        return parse_cboe(bad, ingest_ts=now, asof=SNAP_ASOF)

    sel = ChainRouter(fetchers=[("cboe_delayed", cboe),
                                ("other", lambda _n: snapshot)]).fetch(SNAP_INGEST)
    assert sel.chosen == "other"
    assert sel.snapshot is not None and sel.snapshot.spot > 0
    failed = [a for a in sel.attempts if a.name == "cboe_delayed"]
    assert failed and failed[0].ok is False and not failed[0].skipped
    assert failed[0].error == "ValueError"


# --- the repricer, for snapshots this parser did not build ----------------


@pytest.mark.parametrize("spot", [0.0, -1.0, math.nan, math.inf])
def test_build_surface_at_a_spot_that_is_not_a_price_is_empty_not_a_zero_division(
        snapshot, spot):
    """Any other parser that lets a zero through must cost the surface, not the
    cycle. ``build_view`` reaches this through ``read_gamma_regime``."""
    bad = dataclasses.replace(snapshot, spot=spot)
    surface = build_surface(bad, SNAP_ASOF)
    assert len(surface) == 0 and surface.expiries == []


@pytest.mark.parametrize("spot", [0.0, -1.0, math.nan, math.inf])
def test_reprice_at_a_live_spot_that_is_not_a_price_returns_none_not_a_zero_division(
        snapshot, spot):
    """``None`` is reprice's existing word for "cannot price this"."""
    surface = build_surface(snapshot, SNAP_ASOF)
    q = next(q for q in snapshot.usable_for_repricing() if q.is_standard)
    assert reprice(q, surface=surface, live_spot=spot, asof=SNAP_ASOF,
                   staleness_s=900) is None


def test_the_repricer_guard_refuses_nothing_at_a_real_spot(snapshot):
    """Requirement zero: at the captured spot the surface and the repriced
    values are what they were -- the guard only binds on a non-price."""
    surface = build_surface(snapshot, SNAP_ASOF)
    assert len(surface) > 1000
    q = next(q for q in snapshot.usable_for_repricing() if q.is_standard)
    rp = reprice(q, surface=surface, live_spot=snapshot.spot, asof=SNAP_ASOF,
                 staleness_s=900,
                 now=dt.datetime(2026, 9, 3, 14, 0, tzinfo=dt.UTC))
    assert rp is not None and rp.theo > 0
