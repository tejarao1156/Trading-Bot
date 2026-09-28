"""The venue published a per-fill fee and two docstrings said it never had.

``fees.MEASURED_VENUE_FEE_PER_CONTRACT`` and ``WebullBroker._fills_from_row``
both said no ``list_order_history``, ``list_order_open`` or ``get_order_detail``
row carries a per-fill fee, "so there is nothing to discard". The repository's
own recording of the venue's bytes says otherwise:
``LIVE_FILLED_BUY["orders"][0]["fees"]`` is ``REGULATORY_FEE 0.02`` plus
``CLEARING_FEE 0.03`` -- $0.05 on one contract, which is also the $0.05 the
2026-09-14 preview estimated. The book charged that fill $0.0575 from the
schedule (fill 32 in the live store) and nothing read the venue's figure.

What is fixed is the discarding. A separately merged fix (EXV-1) went further
than this one first did: ``_venue_itemised_fee`` now books the venue's own
figure directly, ``fee_basis="venue_recorded"``, whenever the row states one --
so *this* fill books $0.0500, not the schedule's $0.0575, and the "recorded
contradiction" this test originally proved (booked stays modelled, differs from
the venue) can no longer happen on a row this clean; it survives only for a
row the lenient booking reader can partly sum but the strict comparison reader
(``_venue_reported_fees``) refuses outright. ``_say_venue_fee`` still reads the
venue's figure and logs it every time, once per order (CLAUDE.md section 8):
the wording just tells the truth about which one paid for the fill now.

Found by audit, BLIND-RUN-REST survivors 6 and 126 (W7#6, A#25).
"""
import copy
import logging
import pathlib

import pytest

import tbot.broker.fees as fees_module
import tbot.broker.webull as webull_module
from tbot.broker.webull import WebullBroker, _venue_reported_fees
from tests.test_the_venue_nests_the_order_one_level_below_the_row import (
    CREDS,
    LIVE_FILLED_BUY,
    READ_AT,
    FakeVenue,
)

COID = LIVE_FILLED_BUY["client_order_id"]


def adapter(venue) -> WebullBroker:
    return WebullBroker(**CREDS, orders=venue, clock=lambda: READ_AT,
                        sleep=lambda _s: None)


def _fee_lines(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records
            if "reports fees" in r.getMessage()]


def test_the_venue_published_a_fee_and_the_adapter_said_none_was_published(
        caplog):
    assert _venue_reported_fees(LIVE_FILLED_BUY) == pytest.approx(0.05)

    caplog.set_level(logging.INFO, logger="tbot.broker.webull")
    b = adapter(FakeVenue(history=[LIVE_FILLED_BUY]))
    found = b.reconcile()
    fill = next(o for o in found if o.order_id == COID).fills[0]

    lines = _fee_lines(caplog)
    assert len(lines) == 1, "the venue's own fee was read and discarded"
    assert COID in lines[0] and "0.0500" in lines[0]
    # The booked figure is the venue's own, on a row this clean (EXV-1's
    # `_venue_itemised_fee` reads the same nesting `_venue_reported_fees`
    # does), not the schedule's $0.0575 this test originally expected.
    assert fill.fee_basis == "venue_recorded"
    assert fill.fees == pytest.approx(0.0500)


def test_the_venue_fee_is_said_once_per_order_not_once_per_cycle(caplog):
    caplog.set_level(logging.INFO, logger="tbot.broker.webull")
    b = adapter(FakeVenue(history=[LIVE_FILLED_BUY]))
    for _ in range(5):
        b.reconcile()
    assert len(_fee_lines(caplog)) == 1


def test_an_empty_fee_list_is_unknown_not_zero():
    """The resting rows carry ``"fees": []``. That is not a $0 fee."""
    row = copy.deepcopy(LIVE_FILLED_BUY)
    row["orders"][0]["fees"] = []
    assert _venue_reported_fees(row) is None
    row["orders"][0]["fees"] = [{"type": "REGULATORY_FEE", "actual_value": ""}]
    assert _venue_reported_fees(row) is None, \
        "an unreadable fee entry was summed as zero"


def test_no_docstring_still_says_there_is_nothing_to_discard():
    for module in (fees_module, webull_module):
        text = pathlib.Path(module.__file__).read_text()
        assert "there is nothing to discard" not in text
        assert "so nothing is being" not in text
