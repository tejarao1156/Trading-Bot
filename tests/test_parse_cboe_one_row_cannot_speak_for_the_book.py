"""Four ways one Cboe row could lie about, or take down, the whole book.

Cboe is the only armed chain source, and ``parse_cboe`` is the only thing
between its JSON and every quote the bot prices, marks and records. Each test
below is named after a mistake that was reproduced against the parser as it
stood, and each has a partner proving the fix leaves a well-formed row exactly
as it was -- the captured 4,720-row book publishes every field these tests
remove, so none of these paths is exercised by the fixture.
"""
import json

import pytest

from tbot.data.chain import occ_symbol, parse_cboe
from tests.conftest import SNAP_ASOF, SNAP_INGEST

_GOOD = {
    "option": "TSLA260904C00380000", "bid": 1.40, "ask": 1.42,
    "bid_size": 12.0, "ask_size": 7.0,
    "volume": 10, "open_interest": 100, "iv": 0.45, "delta": 0.4,
    "gamma": 0.01, "theta": -0.5, "vega": 0.1,
}


def _parse(*rows):
    payload = {"timestamp": "2026-09-03 13:48:11",
               "data": {"current_price": 372.805, "close": 372.805,
                        "options": list(rows)}}
    return parse_cboe(json.dumps(payload), ingest_ts=SNAP_INGEST,
                      asof=SNAP_ASOF)


def _without(*keys, **changes):
    row = {k: v for k, v in _GOOD.items() if k not in keys}
    row.update(changes)
    return row


# ---------------------------------------------------------------------------
# 1. One malformed symbol raised AttributeError and discarded the whole book.
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("bad_row", [
    {"option": None},
    {"option": 380},
    {"option": ["TSLA260904C00380000"]},
    {},
    None,
    "TSLA260904C00380000",
], ids=["null-symbol", "numeric-symbol", "list-symbol", "no-symbol",
        "null-row", "bare-string-row"])
def test_one_malformed_cboe_row_does_not_discard_the_whole_book(bad_row):
    """The per-row ``except`` caught only ValueError. ``{"option": null}``
    reached ``_squeeze`` as None and raised AttributeError out of the parser,
    so the 4,700 good rows beside it were lost with it, the router recorded a
    Cboe failure every cycle the row persisted, and three of those make the
    only armed chain source DEAD. One bad row must cost one row."""
    snap = _parse(_GOOD, bad_row, dict(_GOOD, option="TSLA260904P00380000"))
    assert [q.occ_symbol for q in snap.quotes] == [
        "TSLA260904C00380000", "TSLA260904P00380000"]


# ---------------------------------------------------------------------------
# 2. An unpublished size became a displayed size of zero.
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("unpublished", [
    "absent", None, "", "--", float("nan")],
    ids=["absent", "null", "empty", "dashes", "nan"])
def test_an_unpublished_cboe_size_is_unknown_not_a_displayed_size_of_zero(
        unpublished):
    """``_f`` turned a missing size into 0.0, and ``sizes_known`` -- which is
    ``bid_size is not None and ask_size is not None`` -- then said True. The
    simulator caps a fill at the displayed size, so an unknown size became an
    unfillable quote, and the quote overlay refills only a size that is None,
    so nothing repaired it. Unknown is not zero."""
    if unpublished == "absent":
        row = _without("bid_size", "ask_size")
    else:
        row = _without(bid_size=unpublished, ask_size=unpublished)
    q = _parse(row).quotes[0]
    assert q.bid_size is None and q.ask_size is None
    assert not q.sizes_known


def test_an_unpublished_size_on_one_side_leaves_the_other_sides_figure():
    q = _parse(_without("bid_size")).quotes[0]
    assert q.bid_size is None
    assert q.ask_size == 7.0
    assert not q.sizes_known


def test_a_published_cboe_size_of_zero_is_still_a_measured_zero():
    """Requirement zero, the other direction: 215 rows of the capture publish a
    zero bid size, and a zero the vendor published means nobody is bidding.
    That must stay a known zero, not become 'unknown'."""
    q = _parse(_without(bid_size=0.0, ask_size=0)).quotes[0]
    assert q.bid_size == 0.0 and q.ask_size == 0.0
    assert q.sizes_known


def test_every_row_of_the_capture_keeps_its_published_sizes(snapshot, chain_payload):
    by_sym = {r["option"]: r for r in chain_payload["data"]["options"]}
    assert all(q.sizes_known for q in snapshot.quotes)
    assert all(q.bid_size == by_sym[q.occ_symbol]["bid_size"]
               and q.ask_size == by_sym[q.occ_symbol]["ask_size"]
               for q in snapshot.quotes)


# ---------------------------------------------------------------------------
# 3. An unpublished greek was recorded as a vendor zero.
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("missing", [
    ("delta",), ("gamma",), ("theta",), ("delta", "gamma")])
def test_an_unpublished_cboe_greek_is_not_recorded_as_a_vendor_zero(missing):
    """``iv`` and ``vega`` each carried a ``_known`` flag; delta, gamma and
    theta did not, so a row missing them stored 0.0 under a snapshot that says
    ``greeks_source="vendor"`` -- a number the vendor never published, on a
    record whose whole point is that a modelled number never reads as a
    recorded one. The conservative zero stays; the flag says what it is."""
    q = _parse(_without(*missing)).quotes[0]
    assert not q.greeks_known
    for g in missing:
        assert getattr(q, g) == 0.0, "the conservative substitute is unchanged"
    assert q.iv_known and q.vega_known


def test_a_nan_cboe_greek_is_not_a_published_one():
    q = _parse(_without(gamma=float("nan"))).quotes[0]
    assert not q.greeks_known and q.gamma == 0.0


def test_a_cboe_row_with_every_greek_published_says_so(snapshot):
    """The other direction: a published zero delta is still a published delta,
    and every row of the capture publishes all three."""
    assert _parse(_GOOD).quotes[0].greeks_known
    assert _parse(_without(delta=0.0, gamma=0.0, theta=0.0)).quotes[0].greeks_known
    assert all(q.greeks_known for q in snapshot.quotes)


# ---------------------------------------------------------------------------
# 4. A padded vendor symbol was stored with its padding.
# ---------------------------------------------------------------------------

def test_a_padded_cboe_symbol_is_stored_in_the_one_canonical_spelling():
    """``_squeeze`` let the canonical 21-character OCC form *parse*, but the
    row stored the vendor's raw string, spaces and all. ``occ_symbol`` records
    that the two spellings are two different contracts everywhere above the
    adapter -- Portfolio keys, the ledger's contract row, snapshot overlap --
    so a held ``TSLA260904C00380000`` would have found no mark in a book keyed
    ``TSLA  260904C00380000``."""
    q = _parse(_without(option="TSLA  260904C00380000")).quotes[0]
    assert q.occ_symbol == "TSLA260904C00380000"
    assert q.occ_symbol == occ_symbol(q.root, q.expiry, q.right, q.strike)


def test_a_padded_cboe_book_names_the_same_contracts_as_an_unpadded_one(
        chain_bytes, snapshot):
    payload = json.loads(chain_bytes)
    for row in payload["data"]["options"]:
        row["option"] = row["option"][:4].ljust(6) + row["option"][4:]
    padded = parse_cboe(json.dumps(payload), ingest_ts=SNAP_INGEST,
                        asof=SNAP_ASOF)
    assert [q.occ_symbol for q in padded.quotes] == [
        q.occ_symbol for q in snapshot.quotes]


def test_an_unpadded_cboe_symbol_is_stored_exactly_as_sent(snapshot, chain_payload):
    """The other direction: the spelling already on disk and in the live
    ledger is the vendor's own, and it must not move by one character."""
    sent = {r["option"] for r in chain_payload["data"]["options"]}
    assert {q.occ_symbol for q in snapshot.quotes} <= sent
    assert all(q.occ_symbol == occ_symbol(q.root, q.expiry, q.right, q.strike)
               for q in snapshot.quotes)

