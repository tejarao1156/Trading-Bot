"""EXV-1.3 and EXV-1.4: a fill's own time, and its own fee, read honestly.

DESIGN-exits-v2-prereqs.md §EXV-1.3 (a venue fill epoch in 1e10-1e11 read as
seconds would date a fill in the year 2286) and §EXV-1.4 (the venue's own
itemised per-row fee, booked rather than modelled, the $0.08 row included).

**Every EXV-1.4 fee fixture that stands for a venue row is on the venue's
live nesting, ``orders[i].fees``** -- ``LIVE_FILLED_BUY`` itself, or
:func:`live_shaped_row`, which copies it and swaps only the nested ``fees``
list (and, for the sell, the side). That is the shape ``_venue_itemised_fee``
reads, and the only one the venue has been seen to send. Three of these
fixtures used to put ``fees`` at the top of the row instead, a shape
``order_records`` also accepts because it yields the row itself first; so
"an empty list is not a stated $0" and "a stated $0 is a measurement" were
proven only on a shape the venue never sends, and a reader that broke
either rule for the nested list alone passed every test (G-VENUE-2 round 2,
the independent verifier's R2-B1, mutants M2n and M0n).

The one deliberate exception is
``test_the_fee_reader_was_proven_only_on_a_shape_the_venue_never_sends``. It
puts an invented top-level ``"fee"`` field on the row on purpose, because
what it asserts is that this shape is *not* read as the venue's number.
"""
import copy
import datetime as dt

import pytest

from tbot.broker.base import Fill, OrderStatus
from tbot.broker.webull import WebullBroker
from tbot.data.chain import OptionQuote
from tbot.market_calendar import ET
from tbot.risk.order import Leg, OrderIntent, Side
from tests.test_the_venue_nests_the_order_one_level_below_the_row import (
    LIVE_FILLED_BUY,
)

TRADING_TS = dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET)

CREDS = dict(app_key="k", app_secret="s", account_id="ACC",
             endpoint="api.sandbox.webull.com")


def broker(**kw) -> WebullBroker:
    base = dict(orders=object(), clock=lambda: TRADING_TS)
    base.update(kw)
    return WebullBroker(**CREDS, **base)


def quote(**kw) -> OptionQuote:
    base = dict(
        occ_symbol="TSLA260918C00380000", root="TSLA",
        expiry=dt.date(2026, 9, 18), right="C", strike=380.0,
        bid=1.38, ask=1.42, bid_size=50, ask_size=50, last=1.40,
        volume=1000, open_interest=3000, iv=0.45, delta=0.12, gamma=0.01,
        theta=-0.6, vega=0.3,
    )
    base.update(kw)
    return OptionQuote(**base)


def intent(*, side: Side = Side.BUY, **kw) -> OrderIntent:
    base = dict(legs=[Leg(quote=quote(), side=side)], quantity=1,
                limit_price=1.42, submitted_at=TRADING_TS, profit_target=1000.0)
    base.update(kw)
    return OrderIntent(**base)


def live_shaped_row(fees: list, *, side: str = "BUY") -> dict:
    """``LIVE_FILLED_BUY`` -- the venue's own bytes -- with its nested
    ``orders[0].fees`` replaced by ``fees`` and nothing else moved.

    The fee stays exactly where the venue puts it, one level below the row;
    the row itself carries no ``fees`` key, so a reader that looks only at
    the top level finds nothing, and a reader that treats the nested list
    differently from a top-level one is exercised on the shape that matters.
    """
    row = copy.deepcopy(LIVE_FILLED_BUY)
    assert "fees" not in row, "the live row states its fee one level down"
    record = row["orders"][0]
    record["fees"] = copy.deepcopy(fees)
    if side != "BUY":
        record["side"] = side
        record["position_intent"] = f"{side}_TO_CLOSE"
        for leg in record["legs"]:
            leg["side"] = side
    return row


SELL_ROW_EIGHT_CENTS = live_shaped_row(
    [{"type": "REGULATORY_FEE", "actual_value": "0.05"},
     {"type": "CLEARING_FEE", "actual_value": "0.03"}], side="SELL")
"""The design's $0.08 row (DESIGN-S5 G-VENUE-2, DESIGN-exits-v2-prereqs
§EXV-1.4): a filled sell whose itemised fees sum to $0.08, nested as the
venue nests them. Neither entry alone is $0.08, and it is not the $0.05 of
``LIVE_FILLED_BUY``, so a reader that takes one entry, or a flat per-side
constant, cannot land on both rows by accident."""


# --------------------------------------------------------------- EXV-1.3
def test_a_millisecond_epoch_dated_a_fill_in_the_year_2286():
    """A raw epoch of 1e10, read as seconds because it is not ``> 1e11``,
    must not be accepted as a real fill time from centuries hence.

    ``_filled_at``'s only unit test is ``epoch > 1e11``: above it, divide by
    1000 (milliseconds); at or below it, treat the number as seconds
    outright. 1e10 seconds is the year 2286 -- past ``_EARLIEST_FEE_DATE``,
    so it is not caught by the "too early" guard either, and without a
    "too late" guard it would be accepted and used to price the fill's fee
    schedule and its ``market_date``.
    """
    b = broker()
    fallback = dt.datetime(2026, 9, 3, 15, 0, tzinfo=dt.UTC)

    parsed = b._filled_at({"filled_time": "10000000000"}, fallback)

    assert parsed == fallback, (
        f"a fill time of {parsed.isoformat()} was accepted; an epoch this "
        f"repository cannot disambiguate from a misread unit must fall back "
        f"to the engine's own clock, not be read as a date centuries away")


def test_an_ordinary_millisecond_fill_time_still_parses():
    """The positive case: today's live shape (13-digit milliseconds) is
    unaffected by the future-date guard."""
    b = broker()
    fallback = dt.datetime(2026, 9, 3, 15, 0, tzinfo=dt.UTC)
    # 2026-09-03 14:30:00 UTC in milliseconds.
    ms = str(int(dt.datetime(2026, 9, 3, 14, 30, tzinfo=dt.UTC).timestamp() * 1000))

    parsed = b._filled_at({"filled_time": ms}, fallback)

    assert parsed.year == 2026 and parsed.month == 9 and parsed.day == 3
    assert parsed != fallback


def test_a_genuine_second_epoch_within_todays_session_still_parses():
    """A plausible 10-digit *seconds* epoch (today, not 2286) is unaffected.

    **Was decorative.** Its only assertion used to be that the parsed date's
    year/month/day matched 2026-09-03 -- and ``fallback`` is *also*
    2026-09-03, so a mutation that silently made this read fall back (dividing
    a genuine seconds epoch by 1000 as if it were milliseconds, landing in
    1970 and tripping the "too early" guard) still passed: the fallback's own
    date happened to agree. Fixed by asserting against the exact instant and
    that the parse did not fall back at all, so a reader that returns
    ``fallback`` by any road is caught rather than agreeing by coincidence.
    """
    b = broker()
    fallback = dt.datetime(2026, 9, 3, 15, 0, tzinfo=dt.UTC)
    source = dt.datetime(2026, 9, 3, 14, 30, tzinfo=dt.UTC)
    seconds = str(int(source.timestamp()))

    parsed = b._filled_at({"filled_time": seconds}, fallback)

    assert parsed != fallback, (
        f"a genuine seconds epoch for {source.isoformat()} parsed to the "
        f"fallback instant {fallback.isoformat()} instead of its own value -- "
        f"the read fell back rather than actually parsing the epoch")
    assert parsed == source, (
        f"a genuine seconds epoch for {source.isoformat()} parsed to "
        f"{parsed.isoformat()} instead of the exact instant it names")


# --------------------------------------------------------------- EXV-1.4
def test_venue_row_fees_are_booked_not_modelled():
    """A row shaped exactly as the venue sends it books the venue's own
    itemised fee, not the schedule's model.

    ``LIVE_FILLED_BUY`` is the live paper account's own bytes (measured
    read-only, 2026-09-21): ``orders[0].fees = [{"type": "REGULATORY_FEE",
    "actual_value": "0.02"}, {"type": "CLEARING_FEE", "actual_value":
    "0.03"}]``, which sums to $0.05. A reader that looks for a top-level
    ``"fee"`` field -- the shape the venue never sends -- would find nothing
    on this row and silently fall back to the model instead.

    The design requires this test to include the $0.08 row
    (``SELL_ROW_EIGHT_CENTS``, a filled sell nested the same way), so both
    sides are covered here: a reader that booked a flat per-side constant
    labelled ``venue_recorded`` could match one of these rows at most.
    """
    b = broker()

    fills = b._fills_from_row(LIVE_FILLED_BUY, intent(),
                              OrderStatus.FILLED, TRADING_TS)

    assert len(fills) == 1
    assert fills[0].fees == pytest.approx(0.05), (
        f"the venue's own itemised fees on this row sum to $0.05 and were "
        f"not booked at that figure (got {fills[0].fees!r})")
    assert fills[0].fee_basis == "venue_recorded"

    sold = b._fills_from_row(SELL_ROW_EIGHT_CENTS, intent(side=Side.SELL),
                             OrderStatus.FILLED, TRADING_TS)

    assert len(sold) == 1
    assert sold[0].fees == pytest.approx(0.08), (
        f"the $0.08 sell row, nested under orders[0] as the venue sends it, "
        f"was not booked at the venue's own figure (got {sold[0].fees!r})")
    assert sold[0].fee_basis == "venue_recorded"


def test_a_sell_rows_itemised_fees_sum_to_eight_cents():
    """A sell whose nested ``orders[0].fees`` entries sum to $0.08 -- the
    design's own figure -- is booked at the sum, not any single entry."""
    b = broker()

    fills = b._fills_from_row(SELL_ROW_EIGHT_CENTS, intent(side=Side.SELL),
                              OrderStatus.FILLED, TRADING_TS)

    assert fills[0].fees == pytest.approx(0.08), (
        f"booked {fills[0].fees!r}, not the $0.08 sum of the two itemised "
        f"entries ($0.05 + $0.03)")
    assert fills[0].fee_basis == "venue_recorded"


def test_a_row_with_no_stated_fee_still_falls_back_to_the_model():
    """An empty nested ``orders[0].fees`` list -- the venue stating none --
    falls back to the modelled schedule, labelled as such, never silence.

    The live venue does send ``fees: []`` at exactly this depth (every
    standing sell in
    ``tests/test_the_venue_nests_the_order_one_level_below_the_row.py``).
    A reader that took that nested empty list as a stated $0.00 would book a
    filled row at no cost and label the invented zero ``venue_recorded``.
    """
    from tbot.broker.fees import schedule_for

    b = broker()
    row = live_shaped_row([])

    fills = b._fills_from_row(row, intent(), OrderStatus.FILLED, TRADING_TS)

    expected = schedule_for(TRADING_TS.date()).buy_fees(1)
    assert fills[0].fee_basis == "modelled", (
        f"an empty nested fees list was read as the venue stating a fee "
        f"(booked {fills[0].fees!r} as {fills[0].fee_basis!r}); it states "
        f"none, so the model must price it, labelled")
    assert fills[0].fees == pytest.approx(expected)


def test_a_zero_venue_fee_is_booked_as_zero_not_modelled():
    """A ``fees`` list that itemises an entry of exactly $0.00 is a
    measurement, not an absence -- "unknown is not zero" cuts the other way
    too, and it must still be booked as ``venue_recorded``. The entry sits
    in ``orders[0].fees``, where the venue states it."""
    b = broker()
    row = live_shaped_row([{"type": "REGULATORY_FEE", "actual_value": "0"}])

    fills = b._fills_from_row(row, intent(), OrderStatus.FILLED, TRADING_TS)

    assert fills[0].fee_basis == "venue_recorded", (
        f"a nested fee stated as exactly $0.00 was treated as absent and "
        f"replaced by the model (booked {fills[0].fees!r} as "
        f"{fills[0].fee_basis!r})")
    assert fills[0].fees == 0.0


def test_a_stated_fee_is_never_blended_with_the_modelled_figure():
    """The row's own itemised fee replaces the model outright; it is never
    added to it."""
    from tbot.broker.fees import schedule_for

    b = broker()

    fills = b._fills_from_row(LIVE_FILLED_BUY, intent(),
                              OrderStatus.FILLED, TRADING_TS)

    modelled = schedule_for(TRADING_TS.date()).buy_fees(1)
    assert fills[0].fees == pytest.approx(0.05)
    assert fills[0].fees != pytest.approx(0.05 + modelled)
    assert isinstance(fills[0], Fill)


def test_the_fee_reader_was_proven_only_on_a_shape_the_venue_never_sends():
    """The pre-fix reader's own test passed on an invented top-level ``"fee"``
    field the venue never sends. That shape must now fall back to the model,
    not be read as the venue's number -- otherwise the reader is still only
    proven on fiction (CLAUDE.md §2: "the development fixture was good data,
    so every test passed while the live path was unusable").
    """
    from tbot.broker.fees import schedule_for

    b = broker()
    row = {
        "filled_quantity": "1", "avg_filled_price": "1.41",
        "filled_time": str(int(TRADING_TS.timestamp() * 1000)),
        "fee": "0.08",
    }

    fills = b._fills_from_row(row, intent(), OrderStatus.FILLED, TRADING_TS)

    expected = schedule_for(TRADING_TS.date()).buy_fees(1)
    assert fills[0].fees == pytest.approx(expected), (
        f"a top-level 'fee' field -- a shape the venue never sends -- was "
        f"read as the venue's own number (got {fills[0].fees!r}); only the "
        f"nested 'fees' list the venue actually sends may set fee_basis "
        f"'venue_recorded'")
    assert fills[0].fee_basis == "modelled"
