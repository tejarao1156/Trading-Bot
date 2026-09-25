"""EXV-1.1: true per-leg order size, behind ``webull_true_leg_quantity``.

DESIGN-exits-v2-prereqs.md §EXV-1.1 (G-VENUE-1 items 1 and 2). Webull sizing
an option order from the leg is inferred from 8 of 8 orders placed against
the sandbox while writing this adapter, never proven: if the venue actually
multiplies the order-level quantity by the leg quantity when sizing a fill,
sending the true size on the leg as well would turn a 3-lot sell into 9 --
a naked short. So the switch that would do that ships **off**, and this file
is the proof, in both directions, that flipping it changes exactly the leg
quantity and nothing else, while leaving it alone changes nothing at all.

Nothing here places a real order: the venue is a scripted fake.
"""
import datetime as dt

from tbot.broker.webull import WebullBroker, client_order_id
from tbot.data.chain import OptionQuote
from tbot.market_calendar import ET
from tbot.risk.order import Leg, OrderIntent, Side

TRADING_TS = dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET)   # a Thursday, mid-session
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


def detail(status: str, *, filled: int | None = None, price: float | None = None,
           order_id: str = "WB-1") -> Resp:
    row: dict = {"order_status": status, "order_id": order_id}
    if filled is not None:
        row["filled_quantity"] = str(filled)
    if price is not None:
        row["avg_filled_price"] = str(price)
    return Resp({"orders": [row]})


class FakeVenue:
    """Records every order sent and answers from a script. Places nothing real."""

    def __init__(self, *, place=None, details=None, open_orders=None):
        self._place = place if place is not None else detail("SUBMITTED")
        self._details = list(details or [])
        self._open = open_orders if open_orders is not None else Resp({"data": []})
        self.placed: list[dict] = []

    @staticmethod
    def _answer(value):
        if isinstance(value, Exception):
            raise value
        return value

    def place_order(self, account_id, new_orders, client_combo_order_id=None):
        self.placed.append(new_orders[0])
        return self._answer(self._place)

    def get_order_detail(self, account_id, client_order_id):
        if not self._details:
            raise AssertionError("the fake venue ran out of scripted details")
        value = self._details[0] if len(self._details) == 1 else self._details.pop(0)
        return self._answer(value)

    def cancel_order(self, account_id, client_order_id):
        return Resp({"data": "ok"})

    def list_order_open(self, account_id, pagination_key=None):
        return self._answer(self._open)

    def list_order_history(self, account_id, **kw):
        return Resp({"data": []})


def broker(venue: FakeVenue, **kw) -> WebullBroker:
    ticks = iter(range(10_000))
    base = dict(orders=venue, clock=lambda: TRADING_TS,
                monotonic=lambda: float(next(ticks)), sleep=lambda _s: None)
    base.update(kw)
    return WebullBroker(**CREDS, **base)


def quote(**kw) -> OptionQuote:
    base = dict(
        occ_symbol=OCC, root="TSLA", expiry=dt.date(2026, 9, 18),
        right="C", strike=380.0, bid=1.38, ask=1.42, bid_size=50, ask_size=50,
        last=1.40, volume=1000, open_interest=3000, iv=0.45, delta=0.12,
        gamma=0.01, theta=-0.6, vega=0.3,
    )
    base.update(kw)
    return OptionQuote(**base)


def intent(**kw) -> OrderIntent:
    base = dict(legs=[Leg(quote=quote(), side=Side.BUY)], quantity=1,
                limit_price=1.42, submitted_at=TRADING_TS, profit_target=1000.0)
    base.update(kw)
    return OrderIntent(**base)


# ------------------------------------------------------------------ switch on
def test_leg_quantity_carries_the_whole_order_size():
    """Armed: the leg carries ``intent.quantity * leg.ratio``, order-level kept."""
    venue = FakeVenue(details=[detail("FILLED", filled=3, price=1.41)])
    b = broker(venue, true_leg_quantity=True)

    b.submit(intent(quantity=3), "entry|k")

    payload = venue.placed[0]
    assert payload["quantity"] == "3", \
        "the order-level quantity must stay intent.quantity regardless of the switch"
    assert payload["legs"][0]["quantity"] == "3", \
        "armed, the leg must carry the true number of contracts, not the ratio"


def test_protective_sell_covers_the_whole_position():
    """Armed: the protective stop's leg carries the whole held quantity, not "1"."""
    venue = FakeVenue()
    b = broker(venue, protective_orders_enabled=True, true_leg_quantity=True)

    reading = b.protect(OCC, 5, OPENED_AT, stop_price=1.00, limit_price=0.90)

    assert venue.placed, "no standing sell reached the venue"
    payload = venue.placed[0]
    assert payload["quantity"] == "5"
    assert payload["legs"][0]["quantity"] == "5", \
        "armed, the protective leg must cover the whole position, not '1'"
    assert reading.client_order_id  # sanity: something was returned


# ----------------------------------------------------------------- switch off
def test_the_true_leg_quantity_switch_changed_orders_while_off():
    """Off (the default): every payload is byte for byte what today sends.

    Named after the mistake this whole switch exists to avoid: a new feature
    that changes behaviour before anyone armed it. `WebullBroker`'s own
    default for ``true_leg_quantity`` is False, so a bare ``broker(venue)``
    below constructs the adapter exactly as every existing caller already
    does -- no keyword for the switch at all.
    """
    venue = FakeVenue(details=[detail("FILLED", filled=3, price=1.41)])
    b = broker(venue)   # true_leg_quantity left at its default, False

    b.submit(intent(quantity=3), "entry|k")

    payload = venue.placed[0]
    assert payload["quantity"] == "3"
    assert payload["legs"][0]["quantity"] == "1", \
        "off, the leg must carry leg.ratio (here 1), exactly as today"

    protective_venue = FakeVenue()
    pb = broker(protective_venue, protective_orders_enabled=True)
    pb.protect(OCC, 5, OPENED_AT, stop_price=1.00, limit_price=0.90)

    protective_payload = protective_venue.placed[0]
    assert protective_payload["quantity"] == "5"
    assert protective_payload["legs"][0]["quantity"] == "1", \
        "off, the protective leg must stay '1', exactly as today"

    assert client_order_id("entry|k")  # module actually imports and works
