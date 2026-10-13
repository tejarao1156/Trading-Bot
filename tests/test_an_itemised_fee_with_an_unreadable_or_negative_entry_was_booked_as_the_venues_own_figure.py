"""FEE-ITEMISED-PARTIAL: an itemised fee with an unreadable or a negative entry
was booked as the venue's own figure.

**The defect (traced by a read-only audit, re-verified here before building).**
``_venue_itemised_total`` summed only the ``orders[i].fees`` entries that
``_number`` could read. An entry it could not read -- ``""``, ``"n/a"``, no
``actual_value`` at all, a ``nan`` or an ``inf``, or a bare value in place of an
object -- was skipped without a word, and a **negative** entry was added. What
was left was still booked ``fee_basis="venue_recorded"``, so a partial sum, or a
sum a sign error had pulled down (or below zero: a *credit*), was presented as
the venue's own total: cost understated, cash overstated, and the label said
"measured". ``_venue_reported_fees`` -- the reader that only writes the log --
already refused both, so the book and its own note disagreed about the same row.

**The fix.** Any entry that is unreadable or negative makes the whole
itemisation unknown (``None``), so the booking is never labelled
``venue_recorded``. An empty itemisation, a stated ``"0"`` and a fully readable
one are exactly as before.

**The floor (lead's decision, FEE-ITEMISED-PARTIAL round 2).** The fallback is
``max(schedule fee, the readable part)``, plus the configured commission rule
exactly as before (:func:`_commission_floored_fee`), labelled ``modelled``: the
sum of the entries the venue DID state is a known charge, and booking less than
it was the kind simulator CLAUDE.md section 4 forbids. An unreadable entry is
never booked as zero inside a recorded figure.

**The shape (round 2).** A record whose ``fees`` is present but not a list was
skipped by both readers, so a readable list in another record was booked as the
order's whole fee. It is unreadable now, in both readers.

Every test here is named after the mistake. The ones that end in ``counter_case``
are the over-correction guards: a rule that refused too much would pass the
others.
"""
import copy
import datetime as dt
import logging
import math
from collections.abc import Mapping

import pytest

from tbot.broker.base import OrderStatus, order_records
from tbot.broker.fees import schedule_for
from tbot.broker.webull import (
    WebullBroker,
    _number,
    _venue_itemised_fee,
    _venue_itemised_total,
    _venue_reported_fees,
)
from tbot.risk.order import Side
from tests.test_exv1_fill_epoch_and_fees import (
    SELL_ROW_EIGHT_CENTS,
    TRADING_TS,
    intent,
    live_shaped_row,
)
from tests.test_exv1_fill_epoch_and_fees import (
    broker as fill_broker,
)
from tests.test_the_venue_nests_the_order_one_level_below_the_row import (
    CREDS,
    LIVE_FILLED_BUY,
    READ_AT,
    FakeVenue,
)

COID = "f" * 32
FILLED_ON = dt.date(2026, 9, 21)     # LIVE_FILLED_BUY's own fill date
WEBULL_LOG = "tbot.broker.webull"

STEM = ("test_an_itemised_fee_with_an_unreadable_or_negative_entry_was_booked_"
        "as_the_venues_own_figure")
NO_SECOND = object()
"""Sentinel: the row carries no second order record."""


# ----------------------------------------------------------------- helpers
def entry(value, kind: str = "REGULATORY_FEE") -> dict:
    """One itemised fee entry in the venue's own spelling."""
    return {"type": kind, "actual_value": value}


def row_of(first, second=NO_SECOND, *, side: str = "BUY") -> dict:
    """The live row with ``orders[0].fees`` replaced by ``first``; with
    ``second`` a copy of that order record is appended carrying those fees (a
    combo holds more than one record and the venue's fee is additive across
    them). ``first`` and ``second`` are put in the ``fees`` slot as given, so a
    non-list shape can be placed there on purpose."""
    row = live_shaped_row([], side=side)
    row["orders"][0]["fees"] = copy.deepcopy(first)
    if second is not NO_SECOND:
        extra = copy.deepcopy(row["orders"][0])
        extra["fees"] = copy.deepcopy(second)
        row["orders"].append(extra)
    return row


def with_contracts(row: dict, n: int) -> dict:
    record = row["orders"][0]
    record["filled_quantity"] = str(n)
    record["total_quantity"] = str(n)
    record["legs"][0]["quantity"] = str(n)
    return row


def fills(b, row, *, side=Side.BUY, coid=COID):
    return b._fills_from_row(copy.deepcopy(row), intent(side=side),
                             OrderStatus.FILLED, TRADING_TS, coid)


def schedule_fee(side: Side, n: int, price: float, commission: float | None = None):
    """The schedule's own fee, derived here from the schedule rather than read
    off the adapter."""
    sched = schedule_for(FILLED_ON, commission=commission or 0.0)
    return (sched.buy_fees(n) if side is Side.BUY
            else sched.sell_fees(n, price * 100.0 * n))


def the_defective_sum(row) -> float | None:
    """What the old reader booked for ``row``: every readable entry summed,
    every unreadable one skipped, every negative one added. ``None`` when it
    read no entry at all. This restates the MISTAKE so a case here can assert
    that it differs from the right answer -- a case the old rule would also
    have got right fails loudly instead of sitting green and decorative."""
    total, stated = 0.0, False
    for rec in order_records(row):
        entries = rec.get("fees")
        if not isinstance(entries, list):
            continue
        for e in entries:
            if not isinstance(e, Mapping):
                continue
            v = _number(e, ("actual_value",))
            if v is not None:
                total += v
                stated = True
    return total if stated else None


def the_readable_part(row) -> float | None:
    """The charges the venue DID state, stated independently of the adapter:
    every finite, non-negative ``actual_value`` of every entry of every list.
    ``None`` when there is none, or when their sum is not finite."""
    total, stated = 0.0, False
    for rec in order_records(row):
        entries = rec.get("fees")
        if not isinstance(entries, list):
            continue
        for e in entries:
            if not isinstance(e, Mapping):
                continue
            v = _number(e, ("actual_value",))
            if v is not None and v >= 0:
                total += v
                stated = True
    if not stated or not math.isfinite(total):
        return None
    return total


def expected_modelled_fee(row, side: Side, n: int, price: float,
                          commission: float | None = None) -> float:
    """The rule: ``max(schedule, readable part + commission x contracts)``, or
    just the schedule when the venue stated nothing usable."""
    schedule = schedule_fee(side, n, price, commission)
    readable = the_readable_part(row)
    if readable is None:
        return schedule
    return max(schedule, readable + (commission or 0.0) * n)


# ------------------------------------------------------------------- cases
# Each row is the live buy of one contract with the fee list below. The
# schedule's fee for it is $0.0575 and every readable part here is below it, so
# the booking is the schedule's own figure (the floor cases are further down).
UNREADABLE = {
    "empty_string_value": [entry("0.02"), entry("")],
    "text_value": [entry("0.02"), entry("n/a")],
    "no_actual_value_key": [entry("0.02"), {"type": "CLEARING_FEE"}],
    "null_value": [entry("0.02"), entry(None)],
    "nan_value": [entry("0.02"), entry("nan")],
    "infinite_value": [entry("0.02"), entry("inf")],
    "structured_value": [entry("0.02"), entry({"amount": "0.03"})],
    # An unreadable entry ahead of the live row's own $0.02 + $0.03 books
    # exactly the venue's $0.05, looking perfect.
    "unreadable_first_beside_the_live_pair": [entry("n/a"), entry("0.02"), entry("0.03")],
    "unreadable_in_the_middle": [entry("0.02"), entry(""), entry("0.03")],
    "a_bare_string_in_place_of_an_entry": [entry("0.02"), "0.03"],
    "a_bare_number_in_place_of_an_entry": [entry("0.02"), 0.03],
    "an_empty_object_in_place_of_an_entry": [entry("0.02"), {}],
    # Nothing readable at all: the old reader already fell back here, so only
    # the booking LINE can tell the two apart (tested below).
    "the_only_entry_unreadable": [entry("n/a")],
}

NEGATIVE = {
    "negative_beside_a_readable_entry": [entry("0.05"), entry("-0.02")],
    "negative_first": [entry("-0.01"), entry("0.04")],
    # The sum goes below zero: a fee booked as a credit.
    "a_negative_that_flips_the_sum_below_zero": [entry("0.02"), entry("-0.50")],
    "the_only_entry_negative": [entry("-0.05")],
}

BOTH = {
    "unreadable_then_negative": [entry("0.02"), entry("n/a"), entry("-0.01")],
    "negative_then_unreadable": [entry("-0.01"), entry(""), entry("0.04")],
}

# (first record's fees, second record's fees): the bad entry sits in one record
# and the readable ones in the other.
ANOTHER_RECORD = {
    "unreadable_in_the_second_record": ([entry("0.02"), entry("0.03")], [entry("")]),
    "negative_in_the_second_record": ([entry("0.02"), entry("0.03")], [entry("-0.01")]),
    "unreadable_in_the_first_record": ([entry("n/a")], [entry("0.02"), entry("0.03")]),
    "negative_in_the_first_record": ([entry("-0.01")], [entry("0.02"), entry("0.03")]),
}

# ``fees`` present but not a list. Both readers used to skip it, so a readable
# list in another record was booked as the order's whole fee.
NON_LIST = {
    "a_string_beside_a_readable_list": ([entry("0.02"), entry("0.03")], "0.05"),
    "an_object_beside_a_readable_list": (
        [entry("0.02"), entry("0.03")], {"REGULATORY_FEE": "0.05"}),
    "a_number_beside_a_readable_list": ([entry("0.02"), entry("0.03")], 0.05),
    "a_string_in_the_first_record": ("0.05", [entry("0.02"), entry("0.03")]),
    "a_non_list_alone": ("0.05", NO_SECOND),
}

# The readable part exceeds the schedule's fee: the floor decides the booking.
FLOOR = {
    "unreadable_beside_an_eight_cent_pair": (
        [entry("0.05"), entry("0.03", "CLEARING_FEE"), entry("n/a")], NO_SECOND),
    "negative_beside_an_eight_cent_pair": (
        [entry("0.05"), entry("0.03", "CLEARING_FEE"), entry("-0.01")], NO_SECOND),
    "unreadable_in_the_second_record": (
        [entry("0.05"), entry("0.03", "CLEARING_FEE")], [entry("")]),
    "negative_in_the_second_record": (
        [entry("0.05"), entry("0.03", "CLEARING_FEE")], [entry("-0.01")]),
    "a_non_list_in_the_second_record": (
        [entry("0.05"), entry("0.03", "CLEARING_FEE")], "0.02"),
}


def refused_rows() -> dict[str, dict]:
    """Every row whose itemisation must be unknown, by case name."""
    rows: dict[str, dict] = {}
    for table in (UNREADABLE, NEGATIVE, BOTH):
        for name, entries in table.items():
            rows[name] = row_of(entries)
    for name, (first, second) in ANOTHER_RECORD.items():
        rows[name] = row_of(first, second)
    for name, (first, second) in NON_LIST.items():
        rows[name] = row_of(first, second)
    for name, (first, second) in FLOOR.items():
        rows[f"floor_{name}"] = row_of(first, second)
    return rows


def readable_rows() -> dict[str, dict]:
    """Rows that are fully readable and non-negative, or itemise nothing."""
    pair = [entry("0.02"), entry("0.03")]
    return {
        "the_live_buy": copy.deepcopy(LIVE_FILLED_BUY),
        "the_eight_cent_sell": copy.deepcopy(SELL_ROW_EIGHT_CENTS),
        "two_records_both_readable": row_of(
            pair, [entry("0.01", "CLEARING_FEE")]),
        "a_stated_zero": row_of([entry("0"), entry("0.00", "CLEARING_FEE")]),
        "an_empty_list": row_of([]),
        "no_fees_key": _without_fees(row_of([])),
        "a_null_fees": _with_fees(row_of([]), None),
        # A second record that says nothing does not refuse the first.
        "readable_beside_a_null": row_of(pair, None),
        "readable_beside_an_empty_list": row_of(pair, []),
        "readable_beside_an_empty_object": row_of(pair, {}),
        "readable_beside_an_empty_string": row_of(pair, ""),
        "readable_beside_a_bare_zero": row_of(pair, 0),
    }


def _without_fees(row: dict) -> dict:
    row["orders"][0].pop("fees")
    return row


def _with_fees(row: dict, value) -> dict:
    row["orders"][0]["fees"] = value
    return row


# ----------------------------------------------------- the mistake, booked
def assert_booked_modelled(fill, row, *, side=Side.BUY, n=1, commission=None):
    """Never the venue's own figure; never below the schedule; never below the
    charges the venue did state; exactly ``max(schedule, readable part)``."""
    want = expected_modelled_fee(row, side, n, fill.price, commission)
    schedule = schedule_fee(side, n, fill.price, commission)
    assert fill.fee_basis == "modelled", (
        f"booked fee_basis={fill.fee_basis!r} with fees={fill.fees!r}: an "
        "itemisation with an entry the book could not use was labelled as the "
        "venue's own figure")
    assert fill.fees == pytest.approx(want), (
        f"booked ${fill.fees!r}, not max(schedule ${schedule:.4f}, readable "
        f"part {the_readable_part(row)!r}) = ${want:.4f}; the defective sum "
        f"was {the_defective_sum(row)!r}")
    assert fill.fees >= 0, f"a fee of {fill.fees!r} was booked: a credit"
    assert fill.fees >= schedule - 1e-12
    readable = the_readable_part(row)
    if readable is not None:
        assert fill.fees >= readable - 1e-12, (
            f"booked ${fill.fees!r}, below the ${readable:.4f} the venue stated")


@pytest.mark.parametrize("name", sorted(UNREADABLE))
def test_an_itemised_fee_with_an_unreadable_or_negative_entry_was_booked_as_the_venues_own_figure_unreadable_entry(
        name):
    """``[0.02, "n/a"]`` booked $0.02 ``venue_recorded``: the unreadable entry
    was skipped and what was left was called the venue's total."""
    row = row_of(UNREADABLE[name])
    [fill] = fills(fill_broker(), row)
    assert_booked_modelled(fill, row)


@pytest.mark.parametrize("name", sorted(NEGATIVE))
def test_an_itemised_fee_with_an_unreadable_or_negative_entry_was_booked_as_the_venues_own_figure_negative_entry(
        name):
    """A negative entry was ADDED: ``[0.02, -0.50]`` booked ``-$0.48``, a
    credit, as the venue's own fee."""
    row = row_of(NEGATIVE[name])
    [fill] = fills(fill_broker(), row)
    assert_booked_modelled(fill, row)


@pytest.mark.parametrize("name", sorted(BOTH))
def test_an_itemised_fee_with_an_unreadable_or_negative_entry_was_booked_as_the_venues_own_figure_both(
        name):
    row = row_of(BOTH[name])
    [fill] = fills(fill_broker(), row)
    assert_booked_modelled(fill, row)


@pytest.mark.parametrize("name", sorted(ANOTHER_RECORD))
def test_an_itemised_fee_with_an_unreadable_or_negative_entry_was_booked_as_the_venues_own_figure_in_another_record(
        name):
    """A combo holds more than one order record and the venue's fee is additive
    across them. One record's bad entry makes the ORDER's figure unknown: the
    other record's readable rows are not the order's fee."""
    first, second = ANOTHER_RECORD[name]
    row = row_of(first, second)
    [fill] = fills(fill_broker(), row)
    assert_booked_modelled(fill, row)


def test_an_itemised_fee_with_an_unreadable_or_negative_entry_was_booked_as_the_venues_own_figure_on_a_three_contract_sell():
    """The sell branch prices off the notional and the per-contract count; the
    fallback is the schedule's own sell fee for all three contracts (the venue's
    $0.08 for one is below it), not the venue's partial figure."""
    row = with_contracts(
        row_of([entry("0.05"), entry("0.03"), entry("")], side="SELL"), 3)
    [fill] = fills(fill_broker(), row, side=Side.SELL)
    assert abs(fill.quantity) == 3
    assert_booked_modelled(fill, row, side=Side.SELL, n=3)
    assert fill.fees > the_readable_part(row), "premise: the schedule is the larger"


@pytest.mark.parametrize("commission", [0.01, 0.65])
@pytest.mark.parametrize("bad", [entry("n/a"), entry("-0.001")])
def test_an_itemised_fee_with_an_unreadable_or_negative_entry_was_booked_as_the_venues_own_figure_with_a_commission_configured(
        bad, commission, caplog):
    """With a commission configured the readable part is floored exactly as an
    itemised figure always was: ``max(schedule, readable + commission x n)``.
    The partial sum is not presented as the venue's own itemised figure."""
    row = row_of([entry("0.05"), entry("0.03", "CLEARING_FEE"), bad])
    b = fill_broker(commission_per_contract=commission)

    with caplog.at_level(logging.DEBUG, logger=WEBULL_LOG):
        [fill] = fills(b, row)

    assert_booked_modelled(fill, row, commission=commission)
    [line] = [r.getMessage() for r in caplog.records
              if r.name == WEBULL_LOG and "booked at" in r.getMessage()]
    assert "venue's itemised $" not in line, (
        "the booking line presented a partial sum as the venue's itemised figure")
    assert "venue-recorded, not modelled" not in line


@pytest.mark.parametrize("bad", [entry("n/a"), entry("-0.02")])
def test_an_itemised_fee_with_an_unreadable_or_negative_entry_was_booked_as_the_venues_own_figure_through_reconcile(
        bad):
    """The path the book actually reads the venue's history by: ``reconcile``
    answers the filled order, and its fill is what ``apply_fill`` charges. Not a
    direct call of ``_fills_from_row``, so a second route to the same booking
    cannot keep the old reading."""
    row = row_of([entry("0.02"), entry("0.03", "CLEARING_FEE"), bad])
    b = WebullBroker(**CREDS, orders=FakeVenue(history=[row]),
                     clock=lambda: READ_AT, sleep=lambda _s: None)

    found = b.reconcile()
    fill = next(o for o in found if o.order_id == row["client_order_id"]).fills[0]

    assert fill.fee_basis == "modelled"
    assert fill.fees == pytest.approx(schedule_fee(Side.BUY, 1, fill.price))
    assert fill.fees != pytest.approx(the_defective_sum(row))


# ------------------------------------------------- the readers, side by side
@pytest.mark.parametrize("name", sorted(refused_rows()))
def test_an_itemised_fee_with_an_unreadable_or_negative_entry_was_booked_as_the_venues_own_figure_by_the_total_reader(
        name):
    """``_venue_itemised_total`` is the one function every figure the book
    treats as the venue's own passes through. It states none for a row with a
    bad entry."""
    row = refused_rows()[name]
    assert _venue_itemised_total(row) is None
    assert _venue_itemised_fee(row) is None


@pytest.mark.parametrize("name", sorted(list(refused_rows()) + list(readable_rows())))
def test_an_itemised_fee_with_an_unreadable_or_negative_entry_was_booked_as_the_venues_own_figure_by_one_reader_and_refused_by_the_other(
        name):
    """The booking reader and the log reader read the same nesting and must
    agree on what the venue's figure is -- both ``None``, or the same number --
    or the log reports one fee beside a book that charged another."""
    row = {**refused_rows(), **readable_rows()}[name]
    booked = _venue_itemised_fee(row)
    said = _venue_reported_fees(row)
    assert (booked is None) == (said is None), (
        f"the book read {booked!r} and the log read {said!r} from one row")
    if booked is not None:
        assert booked == pytest.approx(said)


# ------------------------------------------------------------- the log line
@pytest.mark.parametrize("name", ["text_value", "negative_beside_a_readable_entry",
                                  "unreadable_then_negative",
                                  "the_only_entry_unreadable",
                                  "unreadable_in_the_second_record",
                                  "a_string_beside_a_readable_list",
                                  "floor_unreadable_beside_an_eight_cent_pair"])
def test_an_itemised_fee_with_an_unreadable_or_negative_entry_was_booked_as_the_venues_own_figure_and_the_booking_line_said_none_was_itemised(
        name, caplog):
    """The fallback line says "the venue's own row itemised none", which is
    false for a row that itemised an entry the book could not use. Say what
    happened (the same defect ``test_the_overflow_booking_line_called_a_non_
    finite_sum_a_row_that_itemised_none`` fixed for an overflowing sum)."""
    row = refused_rows()[name]
    with caplog.at_level(logging.DEBUG, logger=WEBULL_LOG):
        fills(fill_broker(), row)

    [line] = [r.getMessage() for r in caplog.records
              if r.name == WEBULL_LOG and "booked at" in r.getMessage()]
    assert "itemised none" not in line, line
    assert "unreadable or negative" in line, line
    assert "not finite" not in line, line
    assert "venue-recorded, not modelled" not in line, line


# ------------------------------------------------------------ counter-cases
@pytest.mark.parametrize("name,expected", [
    ("the_live_buy", 0.05),
    ("the_eight_cent_sell", 0.08),
    ("two_records_both_readable", 0.06),
    ("readable_beside_a_null", 0.05),
    ("readable_beside_an_empty_list", 0.05),
    ("readable_beside_an_empty_object", 0.05),
    ("readable_beside_an_empty_string", 0.05),
    ("readable_beside_a_bare_zero", 0.05),
])
def test_an_itemised_fee_with_an_unreadable_or_negative_entry_was_booked_as_the_venues_own_figure_counter_case_a_fully_readable_itemisation_is_still_the_venues_figure(
        name, expected):
    """Over-correction guard. A fully readable, non-negative itemisation is
    booked as the venue's own figure, exactly as before: the venue's sum, not
    the schedule's and not a floor, labelled ``venue_recorded`` -- also when it
    EXCEEDS the schedule (the eight-cent sell) and also beside a record whose
    ``fees`` says nothing (null, empty, a bare zero)."""
    row = readable_rows()[name]
    side = Side.SELL if name == "the_eight_cent_sell" else Side.BUY
    [fill] = fills(fill_broker(), row, side=side)

    assert fill.fee_basis == "venue_recorded"
    assert fill.fees == pytest.approx(expected)
    assert _venue_itemised_total(row) == pytest.approx(expected)
    assert _venue_itemised_fee(row) == pytest.approx(expected)


def test_an_itemised_fee_with_an_unreadable_or_negative_entry_was_booked_as_the_venues_own_figure_counter_case_the_sum_is_the_same_float_as_before():
    """The accumulation is unchanged: entries are added one by one from
    ``0.0``, in the order the venue states them, not through a compensated
    ``sum``/``fsum``. Ten entries of ``0.1`` add to ``0.9999999999999999`` that
    way and to ``1.0`` compensated, so a change of summation shows here, and the
    booked figure is the same float the book has always charged."""
    values = ["0.1"] * 10
    row = row_of([entry(v) for v in values])
    old_style = 0.0
    for v in values:
        old_style += float(v)
    assert old_style != 1.0, "premise: sequential and compensated sums must differ"
    assert _venue_itemised_total(row) == old_style


def test_an_itemised_fee_with_an_unreadable_or_negative_entry_was_booked_as_the_venues_own_figure_counter_case_a_stated_zero_is_still_a_measurement():
    """A literal ``"0"`` is the venue stating a fee of nothing, not an
    unreadable one: booked ``venue_recorded`` at $0.00, as before. A rule that
    refused ``value <= 0`` would fail this and not the cases above."""
    row = readable_rows()["a_stated_zero"]
    assert _venue_itemised_total(row) == 0.0
    [fill] = fills(fill_broker(), row)
    assert fill.fee_basis == "venue_recorded"
    assert fill.fees == 0.0


@pytest.mark.parametrize("name", ["an_empty_list", "no_fees_key", "a_null_fees"])
def test_an_itemised_fee_with_an_unreadable_or_negative_entry_was_booked_as_the_venues_own_figure_counter_case_an_empty_itemisation_behaves_as_before(
        name, caplog):
    """A row that itemises nothing states no fee: unknown, not $0.00. It falls
    back to the schedule, labelled modelled, and the line still says the row
    itemised none -- which is true of it. No floor: there is no readable part."""
    row = readable_rows()[name]
    assert _venue_itemised_total(row) is None
    assert _venue_itemised_fee(row) is None
    assert _venue_reported_fees(row) is None
    with caplog.at_level(logging.DEBUG, logger=WEBULL_LOG):
        [fill] = fills(fill_broker(), row)

    assert fill.fee_basis == "modelled"
    assert fill.fees == pytest.approx(schedule_fee(Side.BUY, 1, fill.price))
    [line] = [r.getMessage() for r in caplog.records
              if r.name == WEBULL_LOG and "booked at" in r.getMessage()]
    assert "itemised none" in line
    assert "unreadable or negative" not in line


def test_an_itemised_fee_with_an_unreadable_or_negative_entry_was_booked_as_the_venues_own_figure_counter_case_an_overflowing_sum_still_says_it_is_not_finite(
        caplog):
    """The fallback line has several honest wordings now. The sum of two
    readable entries that overflows is still "not finite", not "unreadable"."""
    row = row_of([entry("1e308"), entry("1e308", "CLEARING_FEE")])
    assert _venue_itemised_total(row) == math.inf
    with caplog.at_level(logging.DEBUG, logger=WEBULL_LOG):
        [fill] = fills(fill_broker(), row)

    assert fill.fee_basis == "modelled"
    [line] = [r.getMessage() for r in caplog.records
              if r.name == WEBULL_LOG and "booked at" in r.getMessage()]
    assert "not finite" in line
    assert "unreadable or negative" not in line
    assert "itemised none" not in line


# ===================================================================== floor
FLOOR_STEM = ("test_the_schedule_fallback_for_a_partly_unreadable_itemisation_"
              "booked_below_the_readable_part_the_venue_stated")


@pytest.mark.parametrize("name", sorted(FLOOR))
def test_the_schedule_fallback_for_a_partly_unreadable_itemisation_booked_below_the_readable_part_the_venue_stated(
        name):
    """``[0.05, 0.03, "n/a"]`` on one contract: the venue stated $0.08 and the
    schedule's buy is $0.0575. Falling back to the schedule alone booked $0.0575,
    less than the venue is known to have charged. The booking is the readable
    part, labelled ``modelled`` (part of the figure is still an estimate), and
    the unreadable entry is not booked as zero inside a recorded figure."""
    first, second = FLOOR[name]
    row = row_of(first, second)
    [fill] = fills(fill_broker(), row)

    schedule = schedule_fee(Side.BUY, 1, fill.price)
    assert the_readable_part(row) == pytest.approx(0.08)
    assert schedule < 0.08, "premise: the schedule is below the readable part"
    assert fill.fee_basis == "modelled", (
        "the readable part of a partial itemisation was labelled as the "
        "venue's own recorded figure")
    assert fill.fees == pytest.approx(0.08)


def test_the_schedule_fallback_for_a_partly_unreadable_itemisation_booked_below_the_readable_part_the_venue_stated_on_a_sell():
    """The sell schedule is a different function of the notional; the floor is
    taken against it, not against the buy's."""
    row = row_of([entry("0.05"), entry("0.03", "CLEARING_FEE"), entry("")],
                 side="SELL")
    [fill] = fills(fill_broker(), row, side=Side.SELL)

    schedule = schedule_fee(Side.SELL, 1, fill.price)
    assert schedule < 0.08, "premise: the sell schedule is below the readable part"
    assert fill.fee_basis == "modelled"
    assert fill.fees == pytest.approx(0.08)


def test_the_schedule_fallback_for_a_partly_unreadable_itemisation_booked_below_the_readable_part_the_venue_stated_on_three_contracts():
    """One figure for the order: the readable part is the order's, not per
    contract, and is compared with the schedule's fee for all three."""
    row = with_contracts(
        row_of([entry("0.30"), entry("0.30", "CLEARING_FEE"), entry("n/a")]), 3)
    [fill] = fills(fill_broker(), row)

    assert abs(fill.quantity) == 3
    schedule = schedule_fee(Side.BUY, 3, fill.price)
    assert schedule < 0.60, "premise: the schedule for three is below the readable part"
    assert fill.fee_basis == "modelled"
    assert fill.fees == pytest.approx(0.60)


@pytest.mark.parametrize("commission", [0.01, 0.65])
def test_the_schedule_fallback_for_a_partly_unreadable_itemisation_booked_below_the_readable_part_the_venue_stated_with_a_commission(
        commission):
    """The configured commission is added exactly as it is to a recorded
    itemised figure: ``max(schedule, readable + commission x contracts)``. At
    0.01 the readable $0.08 plus it ($0.09) beats the schedule ($0.0675); at 0.65
    the sum ($0.73) still beats the schedule ($0.7075)."""
    row = row_of([entry("0.05"), entry("0.03", "CLEARING_FEE"), entry("n/a")])
    [fill] = fills(fill_broker(commission_per_contract=commission), row)

    schedule = schedule_fee(Side.BUY, 1, fill.price, commission)
    assert 0.08 + commission > schedule, "premise: the floor beats the schedule"
    assert fill.fee_basis == "modelled"
    assert fill.fees == pytest.approx(0.08 + commission)


def test_the_schedule_fallback_for_a_partly_unreadable_itemisation_booked_below_the_readable_part_the_venue_stated_but_the_schedule_wins_when_larger():
    """The floor is a floor: a readable part BELOW the schedule leaves the
    schedule's own figure (with the commission it carries). Over-correction
    guard against booking the readable part whenever one exists."""
    row = row_of([entry("0.02"), entry("n/a")])
    b = fill_broker(commission_per_contract=0.65)
    [fill] = fills(b, row)

    schedule = schedule_fee(Side.BUY, 1, fill.price, 0.65)
    assert schedule > 0.02 + 0.65, "premise: the schedule is the larger"
    assert fill.fee_basis == "modelled"
    assert fill.fees == pytest.approx(schedule)


def test_the_schedule_fallback_for_a_partly_unreadable_itemisation_booked_below_the_readable_part_the_venue_stated_not_an_overflowing_one():
    """A readable part that is not finite is not a floor: two entries of 1e308
    beside an unreadable one book the schedule, finite, labelled modelled."""
    row = row_of([entry("1e308"), entry("1e308", "CLEARING_FEE"), entry("n/a")])
    [fill] = fills(fill_broker(), row)

    assert math.isfinite(fill.fees), f"booked {fill.fees!r}"
    assert fill.fee_basis == "modelled"
    assert fill.fees == pytest.approx(schedule_fee(Side.BUY, 1, fill.price))


def test_the_schedule_fallback_for_a_partly_unreadable_itemisation_booked_below_the_readable_part_the_venue_stated_and_the_line_said_which(
        caplog):
    """Which figure set the fee is said, in both directions: the readable part
    when it exceeded the schedule, the schedule fee when it did not."""
    b = fill_broker()
    with caplog.at_level(logging.DEBUG, logger=WEBULL_LOG):
        fills(b, row_of([entry("0.05"), entry("0.03", "CLEARING_FEE"), entry("n/a")]),
              coid="a" * 32)
        fills(b, row_of([entry("0.02"), entry("n/a")]), coid="b" * 32)

    lines = [r.getMessage() for r in caplog.records
             if r.name == WEBULL_LOG and "booked at" in r.getMessage()]
    assert len(lines) == 2, lines
    floored, scheduled = lines
    assert ("the readable part of a partial itemisation, which exceeded "
            "the schedule") in floored, floored
    assert "$0.0800" in floored and "$0.0575" in floored, floored
    assert "itemised none" not in floored
    assert "schedule fee" in scheduled, scheduled
    assert "which exceeded" not in scheduled, scheduled
    assert "itemised none" not in scheduled


def test_the_schedule_fallback_for_a_partly_unreadable_itemisation_booked_below_the_readable_part_the_venue_stated_through_reconcile():
    """The route the book reads history by books the floor too."""
    row = row_of([entry("0.05"), entry("0.03", "CLEARING_FEE"), entry("n/a")])
    b = WebullBroker(**CREDS, orders=FakeVenue(history=[row]),
                     clock=lambda: READ_AT, sleep=lambda _s: None)

    found = b.reconcile()
    fill = next(o for o in found if o.order_id == row["client_order_id"]).fills[0]

    assert fill.fee_basis == "modelled"
    assert fill.fees == pytest.approx(0.08)


# ===================================================================== shape
SHAPE_STEM = ("test_a_fees_field_that_was_not_a_list_was_skipped_beside_a_readable_"
              "one_and_booked_as_the_venues_own_figure")


@pytest.mark.parametrize("name", sorted(NON_LIST))
def test_a_fees_field_that_was_not_a_list_was_skipped_beside_a_readable_one_and_booked_as_the_venues_own_figure(
        name):
    """Both readers skipped a record whose ``fees`` was not a list, so the
    readable list in the other record was booked as the order's whole fee,
    ``venue_recorded``. A ``fees`` that states something the book cannot read is
    unreadable like an entry is: the figure is unknown, both readers say so, and
    the booking is the schedule (floored at the readable part)."""
    row = refused_rows()[name]
    assert _venue_itemised_total(row) is None, "the booking reader skipped it"
    assert _venue_itemised_fee(row) is None
    assert _venue_reported_fees(row) is None, "the log reader skipped it"

    [fill] = fills(fill_broker(), row)
    assert_booked_modelled(fill, row)


def test_a_fees_field_that_was_not_a_list_was_skipped_beside_a_readable_one_and_booked_as_the_venues_own_figure_and_the_line_said_so(
        caplog):
    row = row_of([entry("0.05"), entry("0.03", "CLEARING_FEE")], "0.02")
    with caplog.at_level(logging.DEBUG, logger=WEBULL_LOG):
        [fill] = fills(fill_broker(), row)

    assert fill.fee_basis == "modelled"
    assert fill.fees == pytest.approx(0.08), "floored at the readable list"
    [line] = [r.getMessage() for r in caplog.records
              if r.name == WEBULL_LOG and "booked at" in r.getMessage()]
    assert "unreadable or negative" in line, line
    assert "itemised none" not in line, line
