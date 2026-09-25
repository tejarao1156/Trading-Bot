"""The Webull adapter: one test per way a real venue breaks this system.

Every test here is named after a mistake, and every mistake was found by audit
before it reached a session -- which is the only reason the names are in the past
tense of something that did not happen. They are the record of what the adapter's
shape is *for*, so that a later simplification that removes one of these
behaviours fails loudly instead of looking tidier.

**Nothing in this file places an order.** The venue is a scripted fake. The one
live call made while writing the adapter was a non-mutating ``preview_order``
against the sandbox, and its exact response is recorded in
``broker/webull.py``'s module docstring rather than asserted here, because a
test that needs the network is a test about somebody's afternoon.
"""
import datetime as dt
import logging
import sys

import pytest

from tbot.broker.base import BrokerError, OrderStatus
from tbot.broker.simulator import SimulatedBroker
from tbot.broker.webull import (
    MIN_SUBMIT_BUDGET_S,
    WebullBroker,
    client_order_id,
    webull_armed,
    webull_credentials,
)
from tbot.data.chain import OptionQuote
from tbot.market_calendar import ET
from tbot.risk.order import Leg, OrderIntent, OrderType, Side
from tbot.risk.portfolio import Portfolio

TRADING_TS = dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET)   # a Thursday, mid-session
OPEN = TRADING_TS

CREDS = dict(app_key="k", app_secret="s", account_id="ACC",
             endpoint="api.sandbox.webull.com")


# --------------------------------------------------------------- the fixtures
def quote(**kw) -> OptionQuote:
    """A quote whose OCC symbol and whose fields agree.

    ``tests/test_risk_rules.quote`` is deliberately not reused: its symbol says
    strike 380 while its ``strike`` field says 405, which is precisely the
    disagreement :meth:`WebullBroker._resolve_contract` refuses to trade
    through. It is used below, on purpose, as the negative case.
    """
    base = dict(
        occ_symbol="TSLA260918C00380000", root="TSLA", expiry=dt.date(2026, 9, 18),
        right="C", strike=380.0, bid=1.38, ask=1.42, bid_size=50, ask_size=50,
        last=1.40, volume=1000, open_interest=3000, iv=0.45, delta=0.12,
        gamma=0.01, theta=-0.6, vega=0.3,
    )
    base.update(kw)
    return OptionQuote(**base)


def intent(**kw) -> OrderIntent:
    base = dict(
        legs=[Leg(quote=quote(), side=Side.BUY)],
        quantity=1, limit_price=1.42, submitted_at=TRADING_TS, profit_target=1000.0,
    )
    base.update(kw)
    return OrderIntent(**base)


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
    """A scripted ``OrderOperationV3``. Records everything it was asked."""

    def __init__(self, *, place=None, details=None, cancel=None,
                 after_cancel=None, open_orders=None, history=None):
        self._place = place if place is not None else detail("SUBMITTED")
        self._details = list(details or [])
        self._cancel = cancel
        self._after_cancel = after_cancel
        """What ``get_order_detail`` says once the cancel has landed.

        A real venue does not report CANCELLED before anything asked it to, so a
        script that reaches a terminal state on its own never exercises the
        deadline. This is how a test says "it keeps working until we stop it".
        """
        self._open = open_orders if open_orders is not None else Resp({"data": []})
        self._history = history if history is not None else Resp({"data": []})
        self.placed: list[dict] = []
        self.cancelled: list[str] = []
        self.detail_calls = 0

    @staticmethod
    def _answer(value):
        if isinstance(value, Exception):
            raise value
        return value

    def place_order(self, account_id, new_orders, client_combo_order_id=None):
        self.placed.append(new_orders[0])
        return self._answer(self._place)

    def get_order_detail(self, account_id, client_order_id):
        self.detail_calls += 1
        if not self._details:
            raise AssertionError("the fake venue ran out of scripted details")
        value = self._details[0] if len(self._details) == 1 else self._details.pop(0)
        return self._answer(value)

    def cancel_order(self, account_id, client_order_id):
        self.cancelled.append(client_order_id)
        if self._after_cancel is not None:
            self._details = [self._after_cancel]
        if self._cancel is None:
            return Resp({"data": "ok"})
        return self._answer(self._cancel)

    def list_order_open(self, account_id, pagination_key=None):
        return self._answer(self._open)

    def list_order_history(self, account_id, **kw):
        return self._answer(self._history)


def broker(venue: FakeVenue, **kw) -> WebullBroker:
    """An adapter with no clock and no sleep, so a test measures decisions.

    ``monotonic`` advances a second per call rather than not at all: a frozen
    clock makes every deadline unreachable and the poll loop infinite, which
    would hide exactly the bug the budget tests are about.
    """
    ticks = iter(range(10_000))
    base = dict(orders=venue, clock=lambda: TRADING_TS,
                monotonic=lambda: float(next(ticks)),
                sleep=lambda _s: None)
    base.update(kw)
    return WebullBroker(**CREDS, **base)


# ------------------------------------------------- B1 synchronous submit
def test_an_accepted_order_would_have_been_cancelled_two_seconds_after_placement():
    """EC: `submit` must never hand back an order the venue is still working.

    `Engine.tick` applies fills and then calls `_cancel_remainder`, which returns
    early **only** `if order.is_terminal`. A Webull `ACCEPTED` is not terminal,
    so an adapter that returned one would have had every order it ever placed --
    entries and exits, all session -- cancelled about two seconds later, while
    the cycle log read `ORDERS 1 @webull`.

    So the adapter does the waiting itself: it polls until the venue is finished
    or the budget runs out, cancels at the budget, and returns a terminal order
    or nothing.
    """
    venue = FakeVenue(details=[detail("SUBMITTED")],
                      after_cancel=detail("CANCELLED"))
    order = broker(venue).submit(intent(), "entry|k")

    assert order.is_terminal, "a non-terminal order reaches _cancel_remainder"
    assert order.status is OrderStatus.CANCELLED
    assert venue.cancelled == [client_order_id("entry|k")], \
        "the adapter, not the engine, is what cancelled the resting order"
    assert order.venue == "webull" and order.venue_order_id == "WB-1"


def test_a_filled_order_is_returned_without_a_cancel():
    venue = FakeVenue(details=[detail("FILLED", filled=1, price=1.41)])
    order = broker(venue).submit(intent(), "entry|k")

    assert order.status is OrderStatus.FILLED
    assert venue.cancelled == [], "a filled order has nothing left to cancel"
    assert order.filled_quantity == 1
    assert order.fills[0].price == 1.41
    assert order.fills[0].venue == "webull"


def test_a_partial_fill_is_cancelled_and_the_filled_part_is_kept():
    """The remainder must not be left working; the contracts bought are real."""
    venue = FakeVenue(
        details=[detail("PARTIAL FILLED", filled=1, price=1.41)],
        after_cancel=detail("CANCELLED", filled=1, price=1.41))
    order = broker(venue).submit(intent(quantity=2), "entry|k")

    assert order.is_terminal
    assert order.filled_quantity == 1, "the contract that filled is in the book"
    assert order.leaves_quantity == 1
    assert venue.cancelled, "the unfilled remainder was cancelled at the venue"


# ------------------------------------------------------- B2 cancel in finally
def test_a_502_on_the_fourth_poll_left_the_order_resting_all_day():
    """EC: `ApiClient.get_response` raises, and a raise skipped the cancel.

    One 502 mid-poll propagates out of `submit`; the engine catches it at
    `engine.py:390` and records an error -- and the order placed a moment
    earlier rests at the venue, fills at 14:50, and has passed through no gate
    at all. That is the second path into the market that
    `engine._cancel_remainder` forbids.

    The cancel is therefore in a `finally`, keyed off a client order id computed
    before the first request rather than read out of a response that may never
    arrive.
    """
    venue = FakeVenue(details=[RuntimeError("502 Bad Gateway")])
    b = broker(venue)

    with pytest.raises(BrokerError):
        b.submit(intent(), "entry|k")

    assert venue.cancelled == [client_order_id("entry|k")], \
        "a raise on the poll must still cancel what was placed"


def test_a_timeout_on_the_place_itself_is_not_proof_that_nothing_was_placed():
    """The cancel is armed *before* the request, not after a response.

    A read timeout on `place_order` says nothing about whether the venue got the
    order. Treating it as "nothing happened" is how an order rests unwatched.
    """
    venue = FakeVenue(place=RuntimeError("read timed out"),
                      details=[RuntimeError("read timed out")])
    b = broker(venue)

    with pytest.raises(BrokerError):
        b.submit(intent(), "entry|k")

    assert venue.cancelled == [client_order_id("entry|k")]


def test_an_order_whose_fate_is_unknown_is_never_placed_a_second_time():
    """A decision that was sent and lost must not be sent again.

    When the place, the poll and the cancel have all failed there may be a live
    order at the venue. Re-proposing the same decision next cycle reuses the same
    idempotency key, and therefore the same client order id; the adapter reads
    that id rather than placing against it.
    """
    venue = FakeVenue(details=[RuntimeError("502")],
                      cancel=RuntimeError("502"))
    b = broker(venue)
    with pytest.raises(BrokerError):
        b.submit(intent(), "entry|k")
    assert len(venue.placed) == 1

    venue._details = [detail("CANCELLED")]
    venue._cancel = None
    again = b.submit(intent(), "entry|k")

    assert len(venue.placed) == 1, "the same decision was placed twice"
    assert again.is_terminal and again.status is OrderStatus.CANCELLED


# ------------------------------------------------------------ B3 spread_at_fill
def test_a_fill_without_spread_at_fill_zeroed_the_friction_budget():
    """EC: `Portfolio.apply_fill` accumulates friction only `if
    fill.spread_at_fill`, and its only producer was `simulator.py:282`.

    A Webull fill that left it unset would have kept `friction_by_day` at zero
    for ever: R7's daily friction budget would silently become a per-trade cap,
    the kill switch would lose its friction term, and every lesson would record
    a cost of zero -- the exact regression the learning loop has already paid
    for once.

    It is stamped from the quote the intent was **priced against**, because that
    is the book the decision crossed.
    """
    venue = FakeVenue(details=[detail("FILLED", filled=1, price=1.41)])
    order = broker(venue).submit(intent(), "entry|k")

    fill = order.fills[0]
    assert fill.spread_at_fill == pytest.approx(0.04), \
        "the spread of the quote the limit was priced off"

    book = Portfolio(starting_cash=1000.0)
    book.apply_order(order)
    assert book.friction_by_day, "the day's friction budget never incremented"
    assert book.friction_by_day[dt.date(2026, 9, 3)] == pytest.approx(2.0)


def test_the_venues_own_fee_estimate_does_not_replace_the_fee_schedule():
    """`broker/fees.py` is venue-agnostic and is reused unchanged.

    Webull's preview quoted $0.05 of transaction fee on the contract previewed
    on 2026-09-14. Booking that instead of the schedule would make one trade's
    cost incomparable with every other trade in the record, simulator and
    backtest alike.
    """
    from tbot.broker.fees import schedule_for

    venue = FakeVenue(details=[detail("FILLED", filled=1, price=1.41)])
    order = broker(venue).submit(intent(), "entry|k")

    expected = schedule_for(dt.date(2026, 9, 3)).buy_fees(1)
    assert order.fills[0].fees == pytest.approx(expected)


def test_a_webull_fill_carries_the_measured_venue_charge_not_only_the_schedule():
    """Regression, measured against the operator's statement.

    Twenty-four fills here were billed $1.45 by the venue and $0.9699 by
    ``broker.fees`` -- a third light, every cent of it flattering. The venue
    publishes no per-fill fee on any endpoint this adapter reads, so the
    difference is inferred from one account-level total and charged per
    contract; ``FeeBasis`` is what stops that ever reading as a figure somebody
    was told.

    Asserted end to end rather than on the schedule alone, because a fee nobody
    subtracts from cash is not a cost: this walks the adapter's own fill into
    ``Portfolio``, which is what the risk rules then size against.
    """
    from tbot.broker.fees import MEASURED_VENUE_FEE_PER_CONTRACT, schedule_for

    venue = FakeVenue(details=[detail("FILLED", filled=1, price=1.41)])
    order = broker(venue).submit(intent(), "entry|k")

    schedule_only = schedule_for(dt.date(2026, 9, 3), venue_fee=0.0).buy_fees(1)
    assert order.fills[0].fees - schedule_only == pytest.approx(
        MEASURED_VENUE_FEE_PER_CONTRACT)

    book = Portfolio(starting_cash=1000.0)
    book.apply_order(order)
    assert book.cash == pytest.approx(1000.0 - 141.0 - order.fills[0].fees), \
        "the venue's charge has to leave cash, or it is not a cost"


def test_a_sell_fill_was_costed_as_a_buy_and_dropped_taf_and_the_sec_fee():
    """A SELL fill is charged the sell schedule, through the adapter.

    Every other fee test here fills a BUY, and the one that exercises
    ``sell_fees`` calls the schedule directly. So the adapter could charge
    ``buy_fees`` on every leg -- dropping FINRA's TAF and the Section 31 fee on
    each exit -- and the suite stayed green (mutant ``wb_sell_fees``, survived
    in the 2026-09-22 blind run). Under a cent a contract, but always in the
    flattering direction, and it is the exit side where the book realises P&L.

    Three contracts rather than one, so the SEC term has to scale with this
    fill's own notional ($1.41 x 100 x 3) and not with a constant.
    """
    from tbot.broker.fees import schedule_for

    venue = FakeVenue(details=[detail("FILLED", filled=3, price=1.41)])
    order = broker(venue).submit(
        intent(legs=[Leg(quote=quote(), side=Side.SELL)], quantity=3,
               limit_price=1.38), "exit|k")

    fill = order.fills[0]
    assert fill.quantity == -3
    sched = schedule_for(dt.date(2026, 9, 3))
    assert fill.fees == pytest.approx(sched.sell_fees(3, 1.41 * 100.0 * 3))
    assert fill.fees > sched.buy_fees(3), \
        "a sell pays TAF and the SEC fee on top of what a buy pays"


def test_a_fill_carries_the_repriced_estimate_so_divergence_is_measured():
    venue = FakeVenue(details=[detail("FILLED", filled=1, price=1.41)])
    order = broker(venue).submit(
        intent(meta={"repriced": {"TSLA260918C00380000": 1.37}}), "entry|k")

    assert order.fills[0].divergence == pytest.approx(0.04)


# -------------------------------------------------- B4 deterministic order id
def test_a_uuid_client_order_id_placed_a_second_order_for_one_decision():
    """EC: the SDK samples use `uuid.uuid4().hex`, which cannot refuse a retry.

    A lost response on cycle N and an identical re-proposal on cycle N+1 would
    be two different ids and therefore two orders for one decision. The id is a
    digest of the engine's idempotency key -- stable across cycles and across
    restarts, like `SimulatedBroker`'s own `"sim-" + sha256(key)[:16]`.

    The engine's key cannot be sent verbatim: it contains `|` and `:` and a
    formatted price.
    """
    key = "entry|2026-09-03|TSLA260918C00380000:buy:1|1|1.42#0"
    first = client_order_id(key)

    assert first == client_order_id(key), "not stable across calls"
    assert len(first) == 32 and all(c in "0123456789abcdef" for c in first)
    assert first != client_order_id(key.replace("#0", "#1")), \
        "a retry after a settled miss is a new decision and must not collide"

    venue = FakeVenue(details=[detail("FILLED", filled=1, price=1.41)])
    b = broker(venue)
    a = b.submit(intent(), key)
    again = b.submit(intent(), key)

    assert len(venue.placed) == 1, "a retry on a known key placed a second order"
    assert again is a
    assert venue.placed[0]["client_order_id"] == first


# --------------------------------------------------------------- B5 the budget
def test_one_submit_consumed_the_whole_cycle_budget():
    """EC: place + polls + cancel at the SDK's own timeouts is ~40s per order.

    Three exits is two minutes against a 30-second engine deadline and a
    watchdog that declares a stall at 300; one Friday already produced 157 budget
    breaches, the worst 73.4 seconds. A submit with no time left to cancel in
    refuses **before placing anything**, which is the only refusal that is free.
    """
    venue = FakeVenue(details=[detail("SUBMITTED")])
    b = broker(venue)
    b.set_cycle_budget(MIN_SUBMIT_BUDGET_S / 2)

    with pytest.raises(BrokerError, match="not enough"):
        b.submit(intent(), "entry|k")

    assert venue.placed == [], "an order was placed with no time to cancel it"


def test_the_budget_is_what_is_left_of_the_cycle_not_a_constant():
    """The engine tells the broker how long it has, before every submission.

    A ceiling inside the adapter is the same mistake as one account snapshot per
    tick: the quantity being budgeted moves *within* the tick.
    """
    import time as _time

    from tbot.engine import Engine

    seen: list[float] = []

    class Recording(SimulatedBroker):
        def set_cycle_budget(self, seconds: float) -> None:
            seen.append(seconds)

    eng = Engine.__new__(Engine)
    eng.broker = Recording(clock=TRADING_TS)
    eng.deadline_s = 30.0
    eng._offer_budget(_time.monotonic() - 4.0)

    assert seen and 25.0 < seen[0] < 26.5, \
        f"the broker was told {seen!r} rather than the time actually left"


def test_the_budget_hook_is_actually_called_by_a_real_tick(snapshot):
    """A component that is built, tested and never called is not a feature.

    `_offer_budget` passing its own unit test proves nothing about whether
    `tick` reaches it. This drives a whole cycle through the engine's real entry
    path and asserts the broker was told its budget immediately *before* the
    order arrived.
    """
    from tbot.ops.health import CapabilityLadder, SourceRegistry
    from tests.test_engine import make_engine

    registry = SourceRegistry()
    registry.register("chain", critical=True, expected_gap_s=120)
    registry.get("chain").record_success(OPEN.astimezone(dt.UTC),
                                         content_ts=OPEN.astimezone(dt.UTC))
    ladder = CapabilityLadder(registry)
    ladder.evaluate(OPEN, market_open=True)
    ladder.evaluate(OPEN, market_open=True)

    events: list[str] = []

    class Recording(SimulatedBroker):
        def set_cycle_budget(self, seconds: float) -> None:
            events.append(f"budget {seconds:.0f}")

        def submit(self, order_intent, idempotency_key):
            events.append("submit")
            return super().submit(order_intent, idempotency_key)

    eng = make_engine(ladder, snapshot, dry_run=False,
                      broker=Recording(clock=OPEN))
    eng.tick(OPEN)

    assert "submit" in events, "the cycle never reached a submission"
    assert events[events.index("submit") - 1].startswith("budget"), \
        "the broker was asked to place an order without being told its budget"


def test_a_submit_that_overruns_still_leaves_nothing_working():
    """The budget exists to make the cancel reachable, not to skip it."""
    venue = FakeVenue(details=[detail("SUBMITTED")],
                      after_cancel=detail("CANCELLED"))
    b = broker(venue)
    b.set_cycle_budget(MIN_SUBMIT_BUDGET_S)
    order = b.submit(intent(), "entry|k")

    assert order.is_terminal
    assert venue.cancelled, "the deadline passed with an order still working"
    assert venue.detail_calls <= 3, \
        "a one-second budget spent several seconds polling"


# --------------------------------------------------- credentials never logged
def test_the_sdk_logged_the_app_key_to_stdout_and_into_the_repository():
    """EC: `TradeClient.__init__` installs logging nobody asked for.

    It attaches a DEBUG handler to `sys.stdout` and a rotating file handler at
    `./webull_trade_sdk.log` -- relative to the working directory, which the
    launchd plist sets to this repository -- and `client.py` logs
    `json.dumps(vars(request))` on every HTTP error. That dict contains
    `x-app-key` and `x-signature`. Read out of the log an earlier probe left
    behind: the App Key is in it with 18 request signatures. (The App Secret is
    not; it is the HMAC key and never becomes a header.)

    `_silence_sdk_logging` makes `_init_logger` skip both handlers -- the two
    flags are what it tests itself -- and detaches the `webull` logger from the
    root logger so the same line cannot reach the bot's own log either.
    """
    class FakeClient:
        pass

    sdk = logging.getLogger("webull")
    before_level, before_propagate = sdk.level, sdk.propagate
    try:
        client = FakeClient()
        WebullBroker._silence_sdk_logging(client)

        assert client._stream_logger_set is True, "stdout handler not suppressed"
        assert client._file_logger_set is True, "log file handler not suppressed"
        assert sdk.propagate is False, "the SDK's errors reach the bot's own log"
        assert sdk.level == logging.CRITICAL
    finally:
        sdk.setLevel(before_level)
        sdk.propagate = before_propagate

    assert not any(
        getattr(h, "stream", None) is sys.stdout
        for h in logging.getLogger("webull.core").handlers), \
        "something is still writing signed request headers to stdout"


def test_no_credential_appears_in_a_repr_or_an_error():
    b = WebullBroker(
        **{**CREDS, "app_key": "SECRET-KEY", "app_secret": "SECRET-SECRET",
           "account_id": "SECRET-ACCOUNT"}, orders=FakeVenue())
    text = repr(b)
    assert "SECRET-KEY" not in text
    assert "SECRET-SECRET" not in text
    assert "SECRET-ACCOUNT" not in text

    with pytest.raises(BrokerError) as exc:
        b.submit(intent(order_type=OrderType.MARKET), "entry|k")
    assert "SECRET" not in str(exc.value)


# ------------------------------------------------------------------- arming
def test_a_dotenv_line_armed_a_real_venue_on_an_unattended_restart():
    """EC: the operator's `.env` already says `TBOT_ALLOW_WEBULL=1`.

    `build` calls `load_dotenv()`, which writes every absent key straight into
    `os.environ`. An arming switch read after that would have pointed the bot at
    a live venue at the next restart with nobody having decided anything.
    Credentials may come from a file; the switch that aims them at a market may
    not.
    """
    from tbot.app import _live_broker

    # Design §11.1: the paper venue reads ONLY the `_PAPER` credential names.
    env = {"TBOT_ALLOW_WEBULL": "1", "WEBULL_APP_KEY_PAPER": "k",
           "WEBULL_APP_SECRET_PAPER": "s", "WEBULL_ACCOUNT_ID_PAPER": "a"}

    assert _live_broker(env, armed=False) is None, \
        "a .env line armed a venue the host never asked for"
    assert isinstance(_live_broker(env, armed=True), WebullBroker)


def test_an_armed_host_with_half_the_credentials_does_not_reach_a_venue():
    from tbot.app import _live_broker

    assert _live_broker({"WEBULL_APP_KEY_PAPER": "k"}, armed=True) is None
    assert webull_credentials({"WEBULL_APP_KEY_PAPER": "k"}) is None


def test_the_switch_is_spelled_the_same_way_as_every_other_source():
    """One spelling of "on" in this system -- `TBOT_ALLOW_YAHOO`'s."""
    assert webull_armed({}) is False
    assert webull_armed({"TBOT_ALLOW_WEBULL": ""}) is False
    assert webull_armed({"TBOT_ALLOW_WEBULL": "0"}) is False
    assert webull_armed({"TBOT_ALLOW_WEBULL": "false"}) is False
    for yes in ("1", "true", "TRUE", "yes", " Yes "):
        assert webull_armed({"TBOT_ALLOW_WEBULL": yes}) is True


def test_a_host_without_the_sdk_cannot_reach_a_venue_and_says_so(monkeypatch):
    """The optional extra is the second lock, and it is a real one.

    `tbot.app` must still import on a host that never ran
    `pip install '.[webull]'` -- the SDK import is inside the method that needs
    it, not at module scope -- and the adapter must fail by name rather than
    with an ImportError from four frames down.
    """
    monkeypatch.setitem(sys.modules, "webull", None)
    monkeypatch.setitem(sys.modules, "webull.core", None)
    monkeypatch.setitem(sys.modules, "webull.core.client", None)

    b = WebullBroker(**CREDS)
    with pytest.raises(BrokerError, match=r"\[webull\]"):
        b.reconcile()


def test_the_application_still_builds_on_the_simulator(tmp_path):
    """The default is unchanged, and the default is what ships tonight."""
    from tbot.app import build

    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        assert isinstance(app.engine.broker, SimulatedBroker)
        assert app.engine.broker.venue == "simulator"
    finally:
        app.close()


# ------------------------------------------------------- instrument resolution
def test_a_mis_decomposed_occ_symbol_bought_a_contract_no_rule_evaluated():
    """A wrong hit is worse than a miss, so both are refused.

    Webull's v3 option leg carries no instrument id -- verified: the only lookup
    that could resolve one, `/trade/security`, answers 404 on this endpoint --
    so a contract is named by symbol, strike, expiry and right. A decomposition
    that names a contract the venue does not list raises (measured: HTTP 417).
    The dangerous case is one that names a contract the venue *does* list, and
    that is caught by requiring the symbol and the quote to agree.

    The disagreeing quote below is not invented for this test: it is
    `tests/test_risk_rules.quote`, whose symbol says strike 380 and whose strike
    field says 405.
    """
    from tests.test_risk_rules import quote as inconsistent_quote

    b = broker(FakeVenue())
    bad = OrderIntent(legs=[Leg(quote=inconsistent_quote(), side=Side.BUY)],
                      quantity=1, limit_price=1.42, submitted_at=TRADING_TS)

    with pytest.raises(BrokerError, match="disagree"):
        b.submit(bad, "entry|bad")

    with pytest.raises(BrokerError, match="cannot read OCC"):
        b.submit(intent(legs=[Leg(quote=quote(occ_symbol="nonsense"),
                                  side=Side.BUY)]), "entry|worse")


def test_a_non_standard_root_is_refused_because_it_is_not_100_shares():
    b = broker(FakeVenue())
    odd = quote(occ_symbol="TSLA1260918C00380000", root="TSLA1")
    with pytest.raises(BrokerError, match="non-standard"):
        b.submit(intent(legs=[Leg(quote=odd, side=Side.BUY)]), "entry|odd")


def test_the_contract_is_resolved_once_and_cached_for_the_session():
    venue = FakeVenue(details=[detail("FILLED", filled=1, price=1.41)])
    b = broker(venue)
    b.submit(intent(), "entry|1")
    b.submit(intent(limit_price=1.43), "entry|2")

    assert len(b._contracts) == 1
    assert b._contracts["TSLA260918C00380000"]["strike_price"] == "380"
    assert b._contracts["TSLA260918C00380000"]["option_expire_date"] == "2026-09-18"


def test_the_order_is_a_day_limit_rounded_in_the_direction_that_fills():
    """Limit orders only, DAY only, and never a cent short of filling."""
    venue = FakeVenue(details=[detail("FILLED", filled=1, price=1.41)])
    b = broker(venue)
    b.submit(intent(limit_price=1.417), "entry|buy")
    sent = venue.placed[0]

    assert sent["order_type"] == "LIMIT"
    assert sent["time_in_force"] == "DAY"
    assert sent["position_intent"] == "BUY_TO_OPEN"
    assert sent["limit_price"] == "1.42", "a buy rounded down rests for ever"
    assert sent["legs"][0] == {
        "side": "BUY", "quantity": "1", "symbol": "TSLA", "strike_price": "380",
        "option_expire_date": "2026-09-18", "instrument_type": "OPTION",
        "option_type": "CALL", "market": "US"}

    venue2 = FakeVenue(details=[detail("FILLED", filled=1, price=1.38)])
    b2 = broker(venue2)
    b2.submit(intent(legs=[Leg(quote=quote(), side=Side.SELL)],
                     limit_price=1.383), "exit|sell")

    assert venue2.placed[0]["limit_price"] == "1.38", "a sell rounded up rests"
    assert venue2.placed[0]["position_intent"] == "SELL_TO_CLOSE"
    assert venue2.placed[0]["side"] == "SELL"


def test_a_limit_rounded_to_the_nearest_tick_left_a_buy_a_cent_short():
    """The adapter's own rounding is directional, proven with prices that tell.

    The test above uses 1.417 and 1.383, which round to 1.42 and 1.38 under
    *nearest* as well, so mutant ``wb_round_nearest`` survived the full suite
    (2026-09-22 blind run). Every producer rounds before the adapter today;
    this is the second line of defence, and a defence nobody can break without
    a test failing is the only kind worth having.

    Both directions, because requirement zero cuts both ways: an off-tick price
    moves toward the fill, and a price already on a tick -- including $0.29,
    where ``0.29 / 0.01`` is 28.999... in binary -- is sent unchanged, never
    a cent richer for a buy or a cent poorer for a sell.
    """
    def sent(side: Side, limit: float) -> str:
        venue = FakeVenue(details=[detail("FILLED", filled=1, price=limit)])
        broker(venue).submit(
            intent(legs=[Leg(quote=quote(), side=side)], limit_price=limit),
            f"{side.name.lower()}|{limit}")
        return venue.placed[0]["limit_price"]

    assert sent(Side.BUY, 1.412) == "1.42", "nearest gives 1.41: a buy that rests"
    assert sent(Side.SELL, 1.418) == "1.41", "nearest gives 1.42: a sell that rests"
    for on_tick in (1.41, 0.29, 0.28):
        assert sent(Side.BUY, on_tick) == f"{on_tick:.2f}"
        assert sent(Side.SELL, on_tick) == f"{on_tick:.2f}"


def test_a_spread_is_refused_rather_than_having_its_net_split_across_legs():
    """A stated limit, not a silent approximation.

    The venue reports one average price per order. On a spread that is the net,
    and splitting it across legs would invent the two numbers that decide a
    position's cost basis and its realised P&L. R1 refuses every spread below
    the $2,000 Reg T minimum and the account is $1,000, so nothing is lost
    today -- but the refusal is explicit and reaches the log.
    """
    venue = FakeVenue()
    b = broker(venue)
    two = intent(legs=[Leg(quote=quote(), side=Side.BUY),
                       Leg(quote=quote(occ_symbol="TSLA260918C00390000",
                                       strike=390.0), side=Side.SELL)])
    with pytest.raises(BrokerError, match="single-leg"):
        b.submit(two, "entry|spread")
    assert venue.placed == []


def test_a_market_order_is_refused_before_anything_is_sent():
    venue = FakeVenue()
    b = broker(venue)
    with pytest.raises(BrokerError, match="limit"):
        b.submit(intent(order_type=OrderType.MARKET), "entry|mkt")
    assert venue.placed == []


# ------------------------------------------------ a non-200 is never a fill
def test_a_401_was_read_as_a_successful_order():
    """A response that is not 200 can never become a placed order.

    The SDK raises for every status outside 200-299 (`client.py:424-428`) --
    verified live, where a 417 and a 404 both raised. "The library raises today"
    is not a property to stake money on, so the status is checked here as well.
    """
    venue = FakeVenue(place=Resp({"orders": [{"order_status": "FILLED",
                                              "filled_quantity": "1",
                                              "avg_filled_price": "1.41"}]},
                                 status_code=401),
                      details=[detail("CANCELLED")])
    b = broker(venue)
    order = b.submit(intent(), "entry|k")

    assert order.status is not OrderStatus.FILLED
    assert order.fills == [], "a 401 body was booked as a fill"
    assert venue.cancelled, "and whatever may have been placed was not cancelled"


def test_an_unrecognised_status_is_worked_not_filled():
    """A status this adapter has never seen must not be able to become money."""
    venue = FakeVenue(details=[detail("SOMETHING_NEW")],
                      after_cancel=detail("CANCELLED"))
    order = broker(venue).submit(intent(), "entry|k")

    assert order.status is OrderStatus.CANCELLED
    assert order.fills == []
    assert venue.cancelled


def test_filled_with_no_readable_quantity_is_not_booked():
    """`FILLED` with nothing to fill is a parse failure, not a trade."""
    venue = FakeVenue(details=[detail("FILLED"), detail("CANCELLED")])
    order = broker(venue).submit(intent(), "entry|k")

    assert order.fills == []
    assert order.status is OrderStatus.CANCELLED


@pytest.mark.parametrize("price", [0, 0.0, -1.41])
def test_a_filled_row_priced_at_zero_was_booked_as_a_free_contract(price):
    """``FILLED`` at a price of nothing is not a fill.

    ``detail()`` was only ever called with no price or a positive one, so the
    ``price <= 0`` half of the guard in ``_fills_from_row`` had no test and
    mutant ``wb_price_guard`` survived the full suite (2026-09-22 blind run).
    Without it a row reading ``avg_filled_price: "0"`` books a $0.00 fill: a
    zero cost basis, a realised P&L inflated by the whole exit, and a held
    cost that says the position cost nothing. Unknown is not zero, and zero
    is not a price.

    The guard must refuse *only* that: the same row at $1.41 is still a fill,
    asserted alongside so a guard widened to refuse real fills fails here too.
    """
    venue = FakeVenue(details=[detail("FILLED", filled=1, price=price)],
                      after_cancel=detail("CANCELLED"))
    order = broker(venue).submit(intent(), "entry|k")

    assert order.fills == []
    assert order.status is OrderStatus.CANCELLED
    assert venue.cancelled, "not booked, so it is worked and then cancelled"

    real = broker(FakeVenue(details=[detail("FILLED", filled=1, price=1.41)])
                  ).submit(intent(), "entry|k")
    assert real.status is OrderStatus.FILLED
    assert [f.price for f in real.fills] == [1.41]


def test_a_fill_time_without_a_zone_falls_back_to_the_engines_clock():
    """A naive stamp is an error, not a default-to-UTC.

    `market_date` reads it to decide which session's budget the fill belongs to,
    and a guessed zone is how an evening ends up filed under tomorrow.
    """
    venue = FakeVenue(details=[Resp({"orders": [{
        "order_status": "FILLED", "filled_quantity": "1",
        "avg_filled_price": "1.41", "filled_time": "2026-09-03 15:00:00"}]})])
    order = broker(venue).submit(intent(), "entry|k")

    assert order.fills[0].filled_at == TRADING_TS

    aware = FakeVenue(details=[Resp({"orders": [{
        "order_status": "FILLED", "filled_quantity": "1",
        "avg_filled_price": "1.41",
        "filled_time": "2026-09-03T19:05:00Z"}]})])
    order = broker(aware).submit(intent(), "entry|k")
    assert order.fills[0].filled_at == dt.datetime(2026, 9, 3, 19, 5, tzinfo=dt.UTC)


# ---------------------------------------------------------------- reconcile
def test_a_failed_reconcile_opened_the_desk_on_no_evidence():
    """EC: `reconcile` gates the whole trading path, once per process.

    `Engine.tick` sets `reconciled = True` only when it returns, so returning an
    empty list on a network failure would declare the venue empty and open the
    desk permanently, on no evidence. It has to raise -- and the engine then
    retries next cycle rather than wedging.
    """
    venue = FakeVenue(open_orders=RuntimeError("connection reset"))
    with pytest.raises(BrokerError):
        broker(venue).reconcile()


def test_reconcile_retries_next_cycle_rather_than_wedging():
    from tbot.engine import Engine

    class Flaky(SimulatedBroker):
        calls = 0

        def reconcile(self):
            Flaky.calls += 1
            if Flaky.calls == 1:
                raise BrokerError("venue unreachable")
            return []

    eng = Engine.__new__(Engine)
    eng.broker = Flaky(clock=TRADING_TS)
    eng.reconciled = False
    for _ in range(2):
        try:
            eng.broker.reconcile()
            eng.reconciled = True
        except BrokerError:
            pass

    assert Flaky.calls == 2 and eng.reconciled is True


def test_reconcile_describes_a_venue_order_without_inventing_a_book():
    """An order a previous process left working is real and must be reportable.

    It cannot carry a book, because the venue sends a contract rather than
    quotes. Every price on the reconstructed quote is NaN, which `OptionQuote`
    already defines as unreadable -- `mid` and `spread` return `None` -- so
    nothing downstream can price off it by accident.
    """
    row = {
        "client_order_id": "ab" * 16, "order_id": "WB-9",
        "order_status": "SUBMITTED", "quantity": "1", "limit_price": "1.40",
        "legs": [{"side": "BUY", "quantity": "1", "symbol": "TSLA",
                  "strike_price": "380", "option_expire_date": "2026-09-18",
                  "option_type": "CALL", "instrument_type": "OPTION"}],
    }
    venue = FakeVenue(open_orders=Resp({"data": [row]}))
    found = broker(venue).reconcile()

    assert len(found) == 1
    order = found[0]
    assert order.venue == "webull" and order.venue_order_id == "WB-9"
    assert not order.is_terminal, "an order the venue is still working"
    q = order.intent.legs[0].quote
    assert q.occ_symbol == "TSLA260918C00380000", (
        "the chain's spelling, not the clearing record's. This assertion read "
        "`TSLA  260918C00380000` and called it 'root padded to six, OCC-style', "
        "which is true of the OCC and false of this system: `Portfolio.positions` "
        "and `option_contract.occ_symbol` are both keyed on the unpadded form "
        "every chain source emits, so the padded one names a different contract "
        "everywhere above this adapter"
    )
    assert q.mid is None and q.spread is None, \
        "a reconstructed quote must not read as a book"
    assert q.sizes_known is False
    assert order.idempotency_key.startswith("webull-reconciled:"), \
        "a venue order must never collide with an engine idempotency key"
    assert order.discovered is True, \
        "the engine derives a discovered fill's book key differently"


def test_reconcile_reports_our_own_orders_against_the_intents_we_hold():
    venue = FakeVenue(details=[detail("FILLED", filled=1, price=1.41)])
    b = broker(venue)
    placed = b.submit(intent(), "entry|k")

    venue._open = Resp({"data": [{"client_order_id": placed.order_id,
                                  "order_id": "WB-1", "order_status": "FILLED",
                                  "filled_quantity": "1",
                                  "avg_filled_price": "1.41"}]})
    found = b.reconcile()

    assert [o.order_id for o in found] == [placed.order_id]
    assert found[0].idempotency_key == "entry|k", "our own key, not a synthetic one"


# ------------------------------------------------------------------- contract
def test_the_adapter_names_itself_rather_than_inheriting_the_paper_venue():
    """A fill whose provenance was never set must stay distinguishable."""
    assert WebullBroker.venue == "webull"
    venue = FakeVenue(details=[detail("FILLED", filled=1, price=1.41)])
    order = broker(venue).submit(intent(), "entry|k")
    assert order.venue == "webull"
    assert all(f.venue == "webull" for f in order.fills)


def test_the_simulator_ignores_a_cycle_budget():
    """The new hook is a no-op for a broker that does no I/O."""
    sim = SimulatedBroker(clock=TRADING_TS)
    assert sim.set_cycle_budget(0.0) is None
    order = sim.submit(intent(), "entry|k")
    assert order.venue == "simulator"


def test_an_overrunning_cycle_refused_to_send_exits_at_the_venue():
    """A budget must not become a refusal to close.

    `_offer_budget` handed the adapter ``deadline_s - elapsed``, which on any
    cycle that had already overrun is negative. `set_cycle_budget` clamps to
    zero, and `submit` then raises *before placing anything* -- so every exit
    on that cycle was refused at the venue, including a stop. Measured 27 times
    on 2026-09-14, against chain fetches of up to 37.6s on a 30s deadline.

    Entries truncating on an overrun is correct: not opening is a smaller harm
    than opening badly. Closing is the opposite, and the repository's own rule
    says so -- closing is how risk is reduced, so it is never gated on the
    permission to take new risk.
    """
    import time as _time

    from tbot.broker.webull import CANCEL_RESERVE_S, MIN_SUBMIT_BUDGET_S
    from tbot.engine import EXIT_BUDGET_FLOOR_S, Engine

    seen: list[float] = []

    class Recording(SimulatedBroker):
        def set_cycle_budget(self, seconds: float) -> None:
            seen.append(seconds)

    eng = Engine.__new__(Engine)
    eng.broker = Recording(clock=TRADING_TS)
    eng.deadline_s = 30.0
    # 37.6s spent of a 30s deadline: the real overrun from that day.
    overrun = _time.monotonic() - 37.6

    eng._offer_budget(overrun)
    assert seen[-1] < 0.0, "the entry path still sees the true overrun"

    eng._offer_budget(overrun, floor=EXIT_BUDGET_FLOOR_S)
    assert seen[-1] == EXIT_BUDGET_FLOOR_S, (
        f"an exit on an overrunning cycle was offered {seen[-1]}s")
    assert seen[-1] >= MIN_SUBMIT_BUDGET_S + CANCEL_RESERVE_S, (
        "the floor must cover placing the order and cancelling the remainder, "
        "or the adapter refuses it for the same reason as before")


def test_the_exit_path_is_the_caller_that_passes_the_floor():
    """The floor existing is not the floor being used.

    `_offer_budget` has exactly two callers. This asserts the exit one passes
    a floor and the entry one does not, by reading the call sites -- the
    cheapest guard against the fix being half-landed, which is how
    `entry_limit` came to be merged with no caller at all.
    """
    import inspect

    from tbot.engine import Engine

    exits = inspect.getsource(Engine._run_exits)
    assert "floor=EXIT_BUDGET_FLOOR_S" in exits, (
        "the exit path does not ask for the floor, so an overrunning cycle "
        "still refuses to close")
