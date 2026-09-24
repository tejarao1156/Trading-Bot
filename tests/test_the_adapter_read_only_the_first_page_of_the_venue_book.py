"""The adapter read page one of a paginated book and called it the whole book.

The SDK's ``list_order_open(account_id, pagination_key=None)`` and
``list_order_history(account_id, start_time, end_time, pagination_key)`` are
paginated, and the key is "not returned on the last page"
(``webull/trade/trade/v3/order_operation_v3.py``). The adapter made one call to
each and never looked for a key, so an open order or a filled one on page two
did not exist for it: a resting sell there read as absent (a second standing
sell beside it), and a fill there was never discovered.

**What is not measured.** No live response has been captured with more than one
page, so the *spelling* of the key in the body is taken from the SDK's parameter
name (``pagination_key``) and not from a venue byte. A body without it is read
exactly as before -- one call -- which is asserted below, so a wrong guess about
the spelling costs nothing beyond what the old reader already lost.

Found by audit, BLIND-RUN-REST survivor 4 (W7#4). Graded COSMETIC: the live book
is flat and a single page has held 71 rows.
"""
from tbot.broker.webull import MAX_BOOK_PAGES, WebullBroker
from tests.test_the_venue_nests_the_order_one_level_below_the_row import (
    CREDS,
    LIVE_FILLED_BUY,
    LIVE_STOPS,
    READ_AT,
    Resp,
    live_row,
)


class PagedVenue:
    """Answers each read from a list of pages, following the key it handed out."""

    def __init__(self, *, open_pages, history_pages=None):
        self.open_pages = open_pages
        self.history_pages = history_pages or [{"data": []}]
        self.open_keys: list = []
        self.history_keys: list = []

    @staticmethod
    def _page(pages, key):
        index = 0 if key is None else int(key.rsplit("-", 1)[1])
        return Resp(pages[min(index, len(pages) - 1)])

    def list_order_open(self, account_id, pagination_key=None):
        self.open_keys.append(pagination_key)
        return self._page(self.open_pages, pagination_key)

    def list_order_history(self, account_id, pagination_key=None, **kw):
        self.history_keys.append(pagination_key)
        return self._page(self.history_pages, pagination_key)


def adapter(venue) -> WebullBroker:
    ticks = iter(range(10_000))
    return WebullBroker(**CREDS, orders=venue, clock=lambda: READ_AT,
                        monotonic=lambda: float(next(ticks)),
                        sleep=lambda _s: None)


def _stop(i: int) -> dict:
    coid, strike, stop, limit, _occ = LIVE_STOPS[i]
    return live_row(coid, strike, stop, limit)


def test_the_adapter_read_only_the_first_page_of_the_venue_book():
    occ_on_page_two = LIVE_STOPS[1][4]
    venue = PagedVenue(open_pages=[
        {"data": [_stop(0)], "pagination_key": "page-1"},
        {"data": [_stop(1)]},
    ])
    b = adapter(venue)

    assert b.resting_sell_on_contract(occ_on_page_two) is True, \
        "a resting sell on page two read as absent"
    assert venue.open_keys == [None, "page-1"]


def test_a_fill_on_the_second_page_of_history_was_never_discovered():
    venue = PagedVenue(
        open_pages=[{"data": []}],
        history_pages=[
            {"data": [_stop(0)], "pagination_key": "page-1"},
            {"data": [LIVE_FILLED_BUY]},
        ])
    found = adapter(venue).reconcile()

    coids = {o.order_id for o in found}
    assert LIVE_FILLED_BUY["client_order_id"] in coids, \
        "a filled order on page two of the history was never seen"
    assert venue.history_keys == [None, "page-1"]


def test_a_book_with_no_key_is_still_one_call():
    """The live shape: ``{"data": [...]}`` and nothing else. One round trip."""
    venue = PagedVenue(open_pages=[{"data": [_stop(0)]}])
    rows, ok = adapter(venue)._read_open_rows()
    assert ok is True and len(rows) == 1
    assert venue.open_keys == [None]


def test_a_book_longer_than_the_page_cap_is_unread_not_short():
    """Past the cap the book is incomplete, and an incomplete book is not an
    empty remainder: it answers ``(None, False)`` like any unreadable one."""
    pages = [{"data": [_stop(0)], "pagination_key": f"page-{i + 1}"}
             for i in range(MAX_BOOK_PAGES + 5)]
    venue = PagedVenue(open_pages=pages)
    assert adapter(venue)._read_open_rows() == (None, False)
    assert len(venue.open_keys) == MAX_BOOK_PAGES


def test_a_history_past_the_page_cap_lost_the_pages_it_did_read():
    """Survivor 4, recheck. The first cut of this fix raised past the page
    cap on the history read exactly like the open-book read, which threw away
    *every* row it had collected -- pages one through five included -- rather
    than only the pages past the cap it never reached. A fill on page one is
    real regardless of what is on page six; only ``history_ok`` may go False,
    never the rows already in hand, because the old one-page-only reader would
    still have found this fill and the new one must not do worse.
    """
    fill_page = {"data": [LIVE_FILLED_BUY], "pagination_key": "page-1"}
    filler_pages = [{"data": [_stop(0)], "pagination_key": f"page-{i + 2}"}
                    for i in range(MAX_BOOK_PAGES + 3)]
    venue = PagedVenue(open_pages=[{"data": []}],
                       history_pages=[fill_page, *filler_pages])

    found = adapter(venue).reconcile()

    coids = {o.order_id for o in found}
    assert LIVE_FILLED_BUY["client_order_id"] in coids, \
        "a fill on the first page of history was thrown away because a " \
        "later page ran past the page cap"
    assert len(venue.history_keys) == MAX_BOOK_PAGES


def test_a_key_the_venue_repeats_does_not_loop():
    venue = PagedVenue(open_pages=[
        {"data": [_stop(0)], "pagination_key": "page-1"},
        {"data": [_stop(1)], "pagination_key": "page-1"},
    ])
    rows, ok = adapter(venue)._read_open_rows()
    assert ok is True and len(rows) == 2
    assert venue.open_keys == [None, "page-1"]
