"""EXV-1.5, .6 and .7: generation identity, a burned generation, two sells.

DESIGN-exits-v2-prereqs.md §EXV-1.5 (EX-B N1: the gen-0 id changed and an
order the old code placed must not read as a stranger's), §EXV-1.6 (EX-B N2:
a burned generation must not block the lot forever) and §EXV-1.7 (EX-B N3:
two working sells on one lot are never hidden behind one quiet adoption).
"""
import datetime as dt
import logging

from tbot.broker.base import ProtectionState, protective_client_order_id
from tbot.broker.webull import VENUE, WebullBroker, _legacy_protective_client_order_id
from tbot.market_calendar import ET

TRADING_TS = dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET)
OPENED_AT = dt.datetime(2026, 9, 2, 10, 15, tzinfo=ET)
OCC = "TSLA260918C00380000"

CREDS = dict(app_key="k", app_secret="s", account_id="ACC",
             endpoint="api.sandbox.webull.com")


class Resp:
    def __init__(self, body, status_code: int = 200):
        self.status_code = status_code
        self._body = body

    def json(self):
        return self._body


class _NotPresentError(Exception):
    """Duck-types the SDK's ``ServerException`` for HTTP 417 "Order not
    present" -- the answer measured for ``get_order_detail`` on an id the
    venue has never held."""

    def __init__(self, msg: str = "Order not present"):
        super().__init__(msg)
        self._msg = msg

    def get_error_msg(self):
        return self._msg


class FakeVenue:
    def __init__(self, *, open_orders=None, details=None):
        self._open = open_orders if open_orders is not None else Resp({"data": []})
        self._details = details or {}   # coid -> Resp | Exception

    def list_order_open(self, account_id, pagination_key=None):
        return self._open

    def get_order_detail(self, account_id, client_order_id):
        value = self._details.get(client_order_id)
        if value is None:
            raise AssertionError(f"no scripted detail for {client_order_id}")
        if isinstance(value, Exception):
            raise value
        return value


def broker(venue: FakeVenue | None = None, **kw) -> WebullBroker:
    ticks = iter(range(10_000))
    base = dict(orders=venue or FakeVenue(), clock=lambda: TRADING_TS,
                monotonic=lambda: float(next(ticks)), sleep=lambda _s: None)
    base.update(kw)
    return WebullBroker(**CREDS, **base)


# --------------------------------------------------------------- EXV-1.5
def test_a_stop_placed_by_the_old_code_was_read_as_a_strangers_order():
    """A standing sell resting under the pre-generation id must be found by
    ``adopt_protection``, not read as absent or foreign.
    """
    legacy_id = _legacy_protective_client_order_id(VENUE, OCC, OPENED_AT)
    rows = [{"client_order_id": legacy_id, "order_status": "SUBMITTED",
            "order_type": "STOP_LOSS_LIMIT", "stop_price": "1.00",
            "limit_price": "0.90", "quantity": "2"}]
    b = broker(protective_orders_enabled=True)

    reading = b.adopt_protection(OCC, OPENED_AT, max_gen=0, open_rows=rows)

    assert reading.state is ProtectionState.WORKING, (
        "a resting sell placed by the pre-generation code, under its own "
        "id, was not recognised as this position's protection")
    assert reading.client_order_id == legacy_id


def test_the_new_gen0_id_still_wins_when_only_it_is_resting():
    """The positive case: a resting sell under the *new* gen-0 id is found,
    exactly as before this section."""
    gen0_id = protective_client_order_id(VENUE, OCC, OPENED_AT, 0)
    rows = [{"client_order_id": gen0_id, "order_status": "SUBMITTED"}]
    b = broker(protective_orders_enabled=True)

    reading = b.adopt_protection(OCC, OPENED_AT, max_gen=0, open_rows=rows)

    assert reading.state is ProtectionState.WORKING
    assert reading.client_order_id == gen0_id


# --------------------------------------------------------------- EXV-1.6
def test_a_burned_generation_left_the_lot_never_clear():
    """A generation number that was burned (advanced) but never actually sent
    answers "Order not present" on every retry; that must not block
    ``lot_is_clear`` for ever.
    """
    gen0_id = protective_client_order_id(VENUE, OCC, OPENED_AT, 0)
    gen1_id = protective_client_order_id(VENUE, OCC, OPENED_AT, 1)
    venue = FakeVenue(
        open_orders=Resp({"data": []}),
        details={
            gen0_id: Resp({"orders": [{"client_order_id": gen0_id,
                                       "order_status": "CANCELLED"}]}),
            gen1_id: _NotPresentError(),
        })
    b = broker(venue, protective_orders_enabled=True,
               protective_venue_budget_limit_60s=1000)

    # Only generation 0 was ever sent. The caller must say so: omitting the
    # set means "unknown" and fails closed (EXV-4 N1,
    # test_omitting_the_accepted_generations_cleared_a_lot).
    result = b.lot_is_clear(OCC, OPENED_AT, max_gen=1,
                            accepted_generations=frozenset({0}))

    assert result is True, (
        "a generation that was never sent must not hold the lot 'not clear' "
        f"forever (got {result!r})")


def test_a_not_present_reply_after_a_replace_licensed_a_second_sell():
    """A generation the caller knows was **accepted** by the venue (round 2
    N2's ``accepted_generations``) must never resolve TERMINAL on "Order not
    present" -- it must stay UNKNOWN and block the lot, never license a
    second protective sell on top of an order that may still genuinely be
    resting under an id this code merely failed to read.

    Before this fix, ``lot_is_clear`` applied 417-means-TERMINAL to *every*
    generation with no way to know which had actually been sent -- exactly
    the gap N2 in fix-EXV-1-round2-required.md names: '`lot_is_clear` takes
    the set of accepted generations from its caller, and applies
    417-means-TERMINAL only to generations not in that set.'
    """
    gen0_id = protective_client_order_id(VENUE, OCC, OPENED_AT, 0)
    gen1_id = protective_client_order_id(VENUE, OCC, OPENED_AT, 1)
    venue = FakeVenue(
        open_orders=Resp({"data": []}),
        details={
            gen0_id: Resp({"orders": [{"client_order_id": gen0_id,
                                       "order_status": "CANCELLED"}]}),
            gen1_id: _NotPresentError(),
        })
    b = broker(venue, protective_orders_enabled=True,
               protective_venue_budget_limit_60s=1000)

    result = b.lot_is_clear(OCC, OPENED_AT, max_gen=1,
                            accepted_generations=frozenset({1}))

    assert result is None, (
        f"generation 1 was declared accepted -- the venue was sent this "
        f"exact id -- and 'Order not present' on it must stay UNKNOWN, "
        f"never be read as TERMINAL and license a second sell (got "
        f"{result!r})")


def test_a_never_accepted_generation_still_clears_on_not_present():
    """The positive case for ``accepted_generations``: a generation the
    caller explicitly says was **never** accepted still resolves TERMINAL on
    "Order not present" and the lot still goes clear -- the burned-counter
    case N2 exists to fix in the first place must keep working once the
    parameter is wired in."""
    gen0_id = protective_client_order_id(VENUE, OCC, OPENED_AT, 0)
    gen1_id = protective_client_order_id(VENUE, OCC, OPENED_AT, 1)
    venue = FakeVenue(
        open_orders=Resp({"data": []}),
        details={
            gen0_id: Resp({"orders": [{"client_order_id": gen0_id,
                                       "order_status": "CANCELLED"}]}),
            gen1_id: _NotPresentError(),
        })
    b = broker(venue, protective_orders_enabled=True,
               protective_venue_budget_limit_60s=1000)

    result = b.lot_is_clear(OCC, OPENED_AT, max_gen=1,
                            accepted_generations=frozenset())

    assert result is True, (
        f"generation 1, explicitly declared never accepted, must still let "
        f"the lot go clear on 'Order not present' (got {result!r})")


def test_a_generation_that_could_not_be_read_still_blocks_the_lot():
    """The negative case: a genuinely unreadable (not "not present") detail
    read must still refuse to call the lot clear."""
    gen0_id = protective_client_order_id(VENUE, OCC, OPENED_AT, 0)
    venue = FakeVenue(
        open_orders=Resp({"data": []}),
        details={gen0_id: TimeoutError("socket timed out")})
    b = broker(venue, protective_orders_enabled=True,
               protective_venue_budget_limit_60s=1000)

    result = b.lot_is_clear(OCC, OPENED_AT, max_gen=0)

    assert result is None, (
        "a transient failure reading a generation's detail must stay UNKNOWN, "
        f"not be waved through as clear (got {result!r})")


def test_an_unrelated_not_present_message_was_not_read_as_order_absence():
    """A venue error that happens to contain the bare substring "not present"
    -- but is not the measured "Order not present" answer for an id the
    venue has never held -- must stay UNKNOWN, not be read as TERMINAL.

    ``_order_never_present`` used to match any exception text containing the
    bare substring "not present", which is strictly broader than the one
    phrase this module has ever measured (HTTP 417, "Order not present",
    2026-09-14). An unrelated account- or field-level error such as "Account
    is not present for this session" would have been misread as proof the
    order was never sent, letting a lot that is genuinely unreadable go
    clear -- and risk a second protective sell landing on top of a first one
    still resting under an id this code merely failed to read.
    """
    gen0_id = protective_client_order_id(VENUE, OCC, OPENED_AT, 0)
    venue = FakeVenue(
        open_orders=Resp({"data": []}),
        details={gen0_id: _NotPresentError(
            "Account is not present for this session")})
    b = broker(venue, protective_orders_enabled=True,
               protective_venue_budget_limit_60s=1000)

    result = b.lot_is_clear(OCC, OPENED_AT, max_gen=0)

    assert result is None, (
        "an unrelated error that merely contains 'not present' must stay "
        f"UNKNOWN, not be waved through as clear (got {result!r})")


# --------------------------------------------------------------- EXV-1.7
def test_adoption_hid_two_resting_sells_on_one_lot(caplog):
    """Two generations resting at once must come back as a refusal, never as
    one quietly-chosen WORKING reading."""
    gen0_id = protective_client_order_id(VENUE, OCC, OPENED_AT, 0)
    gen1_id = protective_client_order_id(VENUE, OCC, OPENED_AT, 1)
    rows = [
        {"client_order_id": gen0_id, "order_status": "SUBMITTED"},
        {"client_order_id": gen1_id, "order_status": "SUBMITTED"},
    ]
    b = broker(protective_orders_enabled=True)

    with caplog.at_level(logging.ERROR, logger="tbot.broker.webull"):
        reading = b.adopt_protection(OCC, OPENED_AT, max_gen=1, open_rows=rows)

    assert reading.state is ProtectionState.UNKNOWN, (
        "two resting sells on one lot must never be quietly resolved to a "
        f"single WORKING reading (got {reading.state!r})")
    fault_logs = [r for r in caplog.records
                 if r.levelno == logging.ERROR and "FAULT" in r.message]
    assert fault_logs, "two resting sells on one lot must be logged as FAULT"
    assert gen0_id in fault_logs[0].message and gen1_id in fault_logs[0].message


def test_one_resting_generation_is_still_adopted_quietly():
    """The positive case: exactly one working generation adopts normally,
    with no FAULT."""
    gen1_id = protective_client_order_id(VENUE, OCC, OPENED_AT, 1)
    rows = [{"client_order_id": gen1_id, "order_status": "SUBMITTED"}]
    b = broker(protective_orders_enabled=True)

    reading = b.adopt_protection(OCC, OPENED_AT, max_gen=1, open_rows=rows)

    assert reading.state is ProtectionState.WORKING
    assert reading.client_order_id == gen1_id
