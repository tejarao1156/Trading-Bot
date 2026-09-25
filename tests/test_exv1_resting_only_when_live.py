"""EXV-1.2: "resting" is said only of a live protective row.

DESIGN-exits-v2-prereqs.md §EXV-1.2 (G-VENUE-1 item 3). ``_describe_foreign``
logged **every** row shaped like a standing sell at INFO as "a standing sell
... resting", on the strength of the order *type* alone -- but ``reconcile``
reaches a row from ``list_order_history`` too, where a CANCELLED or FILLED
protective order keeps showing up for a while after it stopped resting. An
operator reading that INFO line after a restart would believe a position was
covered when the venue's own status said it was not.

Log change only: nothing here asserts on booking or on ``PlacedOrder``.
"""
import datetime as dt
import logging

from tbot.broker.webull import WebullBroker
from tbot.market_calendar import ET

TRADING_TS = dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET)

CREDS = dict(app_key="k", app_secret="s", account_id="ACC",
             endpoint="api.sandbox.webull.com")


class Resp:
    def __init__(self, body, status_code: int = 200):
        self.status_code = status_code
        self._body = body

    def json(self):
        return self._body


def protective_row(status: str, *, coid: str = "deadbeefdeadbeefdeadbeefdeadbeef",
                   stop: str = "1.00", limit: str = "0.90",
                   quantity: str = "2") -> dict:
    """One row as ``list_order_open``/``list_order_history`` would carry a
    standing sell -- nested exactly as the live account was measured
    (``base.order_records``'s own docstring): the row, then ``orders``, then
    ``legs`` two levels down.
    """
    return {
        "client_order_id": coid,
        "orders": [{
            "order_status": status,
            "order_type": "STOP_LOSS_LIMIT",
            "stop_price": stop,
            "limit_price": limit,
            "total_quantity": quantity,
            "legs": [{
                "symbol": "TSLA", "strike_price": "380",
                "option_expire_date": "2026-09-18", "option_type": "CALL",
                "side": "SELL",
            }],
        }],
    }


class FakeVenue:
    def __init__(self, *, open_orders=None, history=None):
        self._open = open_orders if open_orders is not None else Resp({"data": []})
        self._history = history if history is not None else Resp({"data": []})

    def list_order_open(self, account_id, pagination_key=None):
        return self._open

    def list_order_history(self, account_id, **kw):
        return self._history


def broker(venue: FakeVenue, **kw) -> WebullBroker:
    ticks = iter(range(10_000))
    base = dict(orders=venue, clock=lambda: TRADING_TS,
                monotonic=lambda: float(next(ticks)), sleep=lambda _s: None,
                submit_budget_s=30.0)
    base.update(kw)
    return WebullBroker(**CREDS, **base)


def test_a_cancelled_standing_sell_was_logged_as_resting(caplog):
    """A CANCELLED protective row in history must not be reported "resting"."""
    venue = FakeVenue(history=Resp({"data": [protective_row("CANCELLED")]}))
    b = broker(venue)

    with caplog.at_level(logging.INFO, logger="tbot.broker.webull"):
        orders = b.reconcile()

    assert len(orders) == 1

    info_resting = [r for r in caplog.records
                    if r.levelno == logging.INFO and "resting" in r.message]
    assert not info_resting, (
        "a CANCELLED protective order must never be logged as resting at INFO: "
        f"{[r.message for r in info_resting]}")

    warnings = [r for r in caplog.records
               if r.levelno == logging.WARNING and "STOP_LOSS_LIMIT" in r.message]
    assert warnings, "the cancelled standing sell must be logged, at WARNING"
    assert "cancelled" in warnings[0].message.lower()
    assert "not resting" in warnings[0].message.lower() \
        or "NOT resting" in warnings[0].message


def test_a_working_standing_sell_is_still_logged_as_resting(caplog):
    """The positive case stays exactly as it was: a live row logs at INFO."""
    venue = FakeVenue(open_orders=Resp({"data": [protective_row("SUBMITTED")]}))
    b = broker(venue)

    with caplog.at_level(logging.INFO, logger="tbot.broker.webull"):
        b.reconcile()

    info_resting = [r for r in caplog.records
                    if r.levelno == logging.INFO and "resting" in r.message
                    and "standing sell" in r.message]
    assert info_resting, "a genuinely resting standing sell must still be logged"
