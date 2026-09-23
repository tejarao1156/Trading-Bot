"""A standing sell the venue refused was sent again every cycle, reason unread.

``place_order`` answering HTTP 200 with a rejection body --
``{"error_code": "ORDER_TYPE_NOT_SUPPORTED", "message": ...}`` -- reached
``_protection_from_answer``, where ``_order_rows`` found no row, the only log
line said "answered with 0 order rows", and the state came back UNKNOWN. The
next cycle's open book showed nothing under the id, so ``protect`` sent again:
one refused order a minute, each logged as "a standing sell was sent", and the
venue's reason for refusing never written anywhere. ``STOP_LOSS_LIMIT``'s
acceptance on this account is documented as never measured, so this is the
first answer a live arming could get.

Now the refusal is read: its code is logged at ERROR, the answer is TERMINAL
(the venue has finished with that order), and the same position is not sent
again until :data:`PROTECTIVE_REFUSAL_COOLDOWN_S` has passed. A cooldown rather
than a session-long latch, because a refusal that is transient -- a session
boundary, a throttle -- must not leave a position without its standing sell for
the rest of the day; the in-process exits cover it meanwhile.

Found by audit, BLIND-RUN-REST survivor 10 (W7#10). Latent: protection is off.
"""
import datetime as dt
import logging

from tbot.broker.base import ProtectionState
from tbot.broker.webull import PROTECTIVE_REFUSAL_COOLDOWN_S, WebullBroker
from tests.test_protective_adapter import (
    COID,
    CREDS,
    OCC,
    OPENED_AT,
    TRADING_TS,
    FakeVenue,
    Resp,
)

REFUSAL = {"error_code": "ORDER_TYPE_NOT_SUPPORTED",
           "message": "stop loss limit is not supported for this account"}


class Clock:
    def __init__(self, at: dt.datetime):
        self.at = at

    def __call__(self) -> dt.datetime:
        return self.at


def _adapter(venue, clock) -> WebullBroker:
    ticks = iter(range(10_000))
    return WebullBroker(**CREDS, orders=venue, clock=clock,
                        monotonic=lambda: float(next(ticks)),
                        sleep=lambda _s: None, protective_orders_enabled=True)


def test_a_rejected_standing_sell_was_resent_every_cycle_without_its_reason(
        caplog):
    caplog.set_level(logging.INFO, logger="tbot.broker.webull")
    venue = FakeVenue(place=Resp(REFUSAL))
    clock = Clock(TRADING_TS)
    b = _adapter(venue, clock)

    first = b.protect(OCC, 1, OPENED_AT, stop_price=1.00, limit_price=0.90)
    assert first.state is ProtectionState.TERMINAL
    assert any("ORDER_TYPE_NOT_SUPPORTED" in r.getMessage()
               and r.levelno >= logging.ERROR for r in caplog.records), \
        "the venue's reason for refusing was never written down"

    for minute in range(1, 5):
        clock.at = TRADING_TS + dt.timedelta(minutes=minute)
        again = b.protect(OCC, 1, OPENED_AT, stop_price=1.00, limit_price=0.90)
        assert again.may_place is False
    assert len(venue.placed) == 1, \
        "a refused standing sell was sent again on every cycle"


def test_a_refused_standing_sell_is_tried_again_after_the_cooldown():
    """The other direction: the refusal does not disarm the position for the
    day."""
    venue = FakeVenue(place=Resp(REFUSAL))
    clock = Clock(TRADING_TS)
    b = _adapter(venue, clock)
    b.protect(OCC, 1, OPENED_AT, stop_price=1.00, limit_price=0.90)

    clock.at = TRADING_TS + dt.timedelta(seconds=PROTECTIVE_REFUSAL_COOLDOWN_S)
    venue._place = Resp({"data": [{"client_order_id": COID,
                                   "order_status": "SUBMITTED"}]})
    reading = b.protect(OCC, 1, OPENED_AT, stop_price=1.00, limit_price=0.90)
    assert len(venue.placed) == 2
    assert reading.state is ProtectionState.WORKING


def test_an_answer_with_no_rows_and_no_code_is_still_unknown():
    """Unchanged: silence is not a refusal, and it is not a placement."""
    venue = FakeVenue(place=Resp({"data": []}))
    b = _adapter(venue, Clock(TRADING_TS))
    reading = b.protect(OCC, 1, OPENED_AT, stop_price=1.00, limit_price=0.90)
    assert reading.state is ProtectionState.UNKNOWN
