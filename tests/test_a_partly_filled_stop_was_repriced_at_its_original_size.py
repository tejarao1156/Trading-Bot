"""A partly filled standing sell was ratcheted at the size it was placed for.

``reprice_protection``'s docstring promises that "an unpublished resting
quantity refuses", because a replace carries the whole order and a protective
order that has partly filled rests for less than it was placed for. Nothing
compared the filled quantity. ``standing.quantity`` is read from
``base._PROTECTION_QTY_FIELDS``, which is the order's size and deliberately not
a filled spelling, so a stop of 2 with 1 filled was replaced carrying ``"2"``.
If the venue reads a replace's quantity as the new open size, that is a sell of
2 against 1 held: short one option.

Refused now when the row positively reports contracts executed, or a partial
status word. A row that reports ``filled_quantity "0"`` -- which is what every
live resting stop carried on 2026-09-21 -- still ratchets; asserted below.

Found by audit, BLIND-RUN-REST survivor 8 (W7#8). Latent: protection is off.
"""
from tests.test_protective_adapter import (
    OCC,
    OPENED_AT,
    FakeVenue,
    Resp,
    broker,
    open_row,
)


def _ratchet(row) -> FakeVenue:
    venue = FakeVenue(open_orders=Resp({"data": [row]}))
    broker(venue).reprice_protection(OCC, OPENED_AT, 1.20, 1.10)
    return venue


def test_a_partly_filled_stop_was_repriced_at_its_original_size():
    venue = _ratchet(open_row(quantity="2", filled_quantity="1"))
    assert venue.replaced == [], \
        "a stop with 1 of 2 filled was replaced carrying the full 2"
    assert venue.placed == []


def test_a_stop_reported_partial_by_status_word_is_not_repriced():
    venue = _ratchet(open_row(status="PARTIAL_FILLED", quantity="2"))
    assert venue.replaced == []


def test_an_unfilled_stop_still_ratchets():
    """The other direction: the live resting row carries ``"0"`` filled."""
    venue = _ratchet(open_row(quantity="2", filled_quantity="0"))
    assert len(venue.replaced) == 1
    assert venue.replaced[0]["quantity"] == "2"
    assert venue.replaced[0]["stop_price"] == "1.20"


def test_one_read_of_the_open_book_serves_the_ratchet():
    """The guard reads the row it already has, not a second round trip."""
    venue = _ratchet(open_row(quantity="2", filled_quantity="0"))
    assert venue.open_calls == 1
