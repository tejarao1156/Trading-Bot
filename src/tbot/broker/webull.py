"""The Webull adapter — the first venue in this system that is not us.

Everything above this file already works: the risk rules, the budget, the kill
switch and the ledger have been exercised for weeks against
:class:`~tbot.broker.simulator.SimulatedBroker`. What changes here is only that
the counterparty is real, and every difference between a real venue and the
simulator is a way for those invariants to stop holding *silently*.

This module is therefore written around five specific failures, each of which
was found by audit before it could be paid for, and each of which has a
regression test named after it in ``tests/test_webull_broker.py``.

**It ships disarmed.** ``app.build`` constructs it only when
``TBOT_ALLOW_WEBULL`` is truthy *in the real process environment* and every
credential is present; see :func:`webull_armed` for why ``.env`` deliberately
does not count. Without ``pip install '.[webull]'`` the SDK is not importable at
all, which is a second, physical lock on the same door.

--------------------------------------------------------------------------
The five things a real venue does that the simulator never did
--------------------------------------------------------------------------

**1. It accepts asynchronously.** ``SimulatedBroker.submit`` returns a fill or a
rejection; there is no state in between. Webull returns ``ACCEPTED`` and works
the order. :meth:`Engine.tick` applies fills immediately and then calls
``_cancel_remainder``, which returns early **only** when the order is terminal
-- so an adapter that returned an accepted order would have every one of its
orders cancelled about two seconds after placement, all session, while the log
line read ``ORDERS 1 @webull``. So :meth:`submit` places, polls until the venue
says terminal or the budget runs out, cancels at the budget, and **never returns
a non-terminal order**. That is not a workaround: it is what the engine already
does to every unfilled order, and repository policy is never to chase a resting
limit.

**2. Its client raises.** ``ApiClient.get_response`` raises ``ServerException``
for any status outside 200-299. One 502 on the fourth poll would therefore
propagate out of ``submit``, the engine would catch it at ``engine.py:390`` and
record an error -- and the order placed a moment earlier would rest at the venue
all day and fill at 14:50 having passed through no gate at all. That is the
"second path into the market that bypasses the risk engine" that
``engine._cancel_remainder`` exists to forbid. The cancel is therefore in a
``finally``, keyed off a client order id computed **before** the first request,
and an order whose fate could not be established is remembered in
:attr:`_unsettled` and refused a second placement for the rest of the session.

**3. It supplies no spread.** ``Portfolio.apply_fill`` accumulates the day's
friction only ``if fill.spread_at_fill`` -- whose one and only producer was the
simulator. A Webull fill without it would leave ``friction_by_day`` at zero, R7's
daily friction budget would degenerate into a per-trade cap, the kill switch
would lose its friction term, and every lesson would record a cost of zero. The
spread is therefore stamped from the quote the intent was *priced against*, which
is the only spread that describes the decision.

**4. It has no idea what our idempotency key is.** The SDK samples use
``uuid.uuid4().hex``, which would destroy the anti-duplicate invariant outright:
a lost response on cycle N followed by an identical re-proposal on N+1 would
place a second order. The engine's key contains ``|`` and ``:`` and embeds the
limit price, so it is neither usable verbatim nor stable across a re-quote.
:func:`client_order_id` digests it -- deterministic across cycles and across
restarts, 32 hex characters like the samples -- exactly mirroring
``SimulatedBroker``'s own ``"sim-" + sha256(key)[:16]``.

**5. It is on the far side of a socket.** SDK defaults are a 10-second read
timeout, ``auto_retry=False``, and a blocking ``time.sleep`` between retries.
Place plus polls plus cancel at those defaults is ~40 seconds for one order and
two minutes for three exits, against an engine deadline of 30 seconds and a
watchdog that declares a stall at 300. The client is constructed with
``connect_timeout=2, timeout=4`` (``client.py:85-86``, honoured by
``_get_request_read_timeout``/``_get_request_connect_timeout``) and every submit
is bounded by :meth:`set_cycle_budget`, which the engine feeds from the time
actually left in the cycle rather than from a constant.

--------------------------------------------------------------------------
What was measured, and when
--------------------------------------------------------------------------

Against ``api.sandbox.webull.com`` with the operator's credentials on
2026-09-14, account ``Individual Margin`` (``INDIVIDUAL_MARGIN``, MARGIN):

* ``preview_order`` -- non-mutating -- for TSLA 2026-09-18 370 CALL, BUY_TO_OPEN,
  LIMIT 1.00, DAY, quantity 1, returned HTTP 200 and
  ``{"estimated_cost": "100", "estimated_transaction_fee": "0.05",
  "currency": "USD"}``. ``estimated_cost`` is 100x the limit, which fixes
  ``limit_price`` as dollars per share and not per contract.
* The same preview with a strike that does not exist returned **HTTP 417**,
  ``OPENAPI_PARAM_ERR``, ``"invalid market,symbol,option_type,strike_price,
  option_expire_date"``. A contract the venue does not list cannot be placed
  silently; it raises.
* ``list_order_open`` -> ``{"data": []}``; ``list_order_history`` ->
  ``{"data": []}``; ``get_order_detail`` on an unknown id -> HTTP 417
  ``"Order not present"``.
* ``list_order_executions`` -> **HTTP 404**. The SDK's own docstring says that
  endpoint is "currently supported only for Webull HK", and the US endpoint
  agrees. :meth:`reconcile` therefore asks ``list_order_open`` and
  ``list_order_history``, and does not make a call that is known to fail.
* ``get_trade_security_detail`` -> **HTTP 404** on this endpoint, so there is no
  instrument lookup to resolve an OCC symbol through. The v3 option leg does not
  want one: it addresses a contract by symbol, strike, expiry and right. See
  :meth:`_leg_payload` for what guards the decomposition instead.
* ``robots.txt`` on ``api.sandbox.webull.com``, ``api.webull.com`` and
  ``developer.webull.com`` -- checked before writing this, as the standing rule
  requires -- is 404 on all three: nothing is disallowed. This is in any case an
  authenticated API the operator holds credentials for, not a crawl.

* The adapter itself was run against the sandbox: ``reconcile()`` returned zero
  orders in 0.52s including client construction, twice, and afterwards the
  working directory contained no ``conf/`` and no ``webull_trade_sdk.log``, and
  the bot's own log at INFO contained neither App Key, App Secret nor account id.
* ``scripts/webull_preview.py`` -- which builds its body with this module's own
  :meth:`WebullBroker._order_payload` rather than a hand-written one, so what is
  previewed is what would be placed -- previewed TSLA 2026-09-18 400 CALL at 1.00
  and got the same HTTP 200 and the same estimated cost, with
  ``list_order_open`` still ``{"data": []}`` afterwards. So the exact request
  this adapter emits is one the venue accepts, and the preview really is
  non-mutating.
* ``app.build()`` from a shell with no ``TBOT_ALLOW_WEBULL`` in its environment,
  against the operator's real ``.env`` -- which does contain
  ``TBOT_ALLOW_WEBULL=1`` -- chose ``SimulatedBroker`` and logged why. With the
  variable exported, the same call chose this adapter and reconciled against the
  venue. Both directions are wired, and the default is the simulator.

Three gaps, stated rather than papered over:

* **Single-leg orders only.** The venue reports one average price per order, and
  splitting a net across the legs of a spread would invent a cost basis. A
  multi-leg intent is refused before anything is sent. R1 already refuses every
  spread below the $2,000 Reg T floor and the account is $1,000, so the engine
  builds single legs anyway -- but the day that changes, this is the refusal to
  come back to, with a live multi-leg fill in hand.
* **An order this process sent and then lost track of is now booked, on the
  cycle after the venue admits it filled.** If the place, the poll and the
  cancel all fail, :meth:`submit` raises, logs at ERROR with the client order
  id, and refuses to place that decision again this session. It used to end
  there: the `Broker` interface had no way to hand a fill back on a later cycle
  and :meth:`Engine.tick` discarded what ``reconcile`` returned, so such a fill
  could never enter the book at all. ``Engine._book_discovered`` now takes it,
  through the same ``Portfolio.apply_fill`` and ``record_order`` a submitted
  fill goes through. What is still *not* recovered is the spread that order
  crossed -- see :meth:`_describe_foreign`.
* **No order has ever been placed through this adapter.** Every fill-shaped path
  below is exercised only against mocks. The field names the venue uses for a
  working order's status and its fills are read through alias lists rather than
  from an observed response, and anything unrecognised is treated as
  non-terminal and unfilled -- never as a fill. The first live order is the
  measurement that closes this, and it should be watched by a human.

One residual leak, stated rather than fixed. ``urllib3.connectionpool`` logs the
request URL at DEBUG, and the account id is a query parameter, so an operator who
turns the whole process to DEBUG will see it. The bot runs at INFO
(``app.configure_logging``), where it does not appear, and silencing another
library's logger process-wide would blind the six data sources that share it. An
account id is an identifier and not an authenticator: it opens nothing without
the App Key and Secret, and those are suppressed at every level.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import logging
import math
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import replace
from typing import Any

from tbot.broker.base import (
    Broker,
    BrokerError,
    Fill,
    OrderStatus,
    PlacedOrder,
    VenueHealth,
)
from tbot.broker.fees import schedule_for
from tbot.compute.repricer import round_to_tick
from tbot.compute.timeto import market_date
from tbot.data.chain import OptionQuote, occ_symbol, parse_occ_symbol
from tbot.risk.order import Leg, OrderIntent, OrderType, Side

__all__ = [
    "VENUE",
    "WebullBroker",
    "client_order_id",
    "webull_armed",
    "webull_credentials",
]

log = logging.getLogger(__name__)

VENUE = "webull"

DEFAULT_ENDPOINT = "api.sandbox.webull.com"
DEFAULT_REGION = "us"

CONNECT_TIMEOUT_S = 2.0
READ_TIMEOUT_S = 4.0
"""Deliberately far below the SDK's 5/10 defaults (``client.py:68-69``).

One submit is a place, some polls and a cancel. At the SDK defaults that is
about forty seconds of worst case for a single order and two minutes for three
exits, against a 30-second engine deadline and 157 budget breaches already
measured on one Friday, the worst of them 73.4 seconds. Four seconds is longer
than every live call measured against the sandbox on 2026-09-14 -- the slowest
was 0.26s -- by a factor of fifteen.
"""

SUBMIT_BUDGET_S = 8.0
"""How long one submit may take when the caller has not said otherwise.

A ceiling, not an allowance: :meth:`set_cycle_budget` lowers it to whatever is
actually left in the cycle, and the engine calls that before every submit.
"""

MIN_SUBMIT_BUDGET_S = 1.0
"""Below this there is no point starting: there would be no time to cancel.

A submit asked to run with less than this refuses *before placing anything*,
which is the only refusal that is free.
"""

CANCEL_RESERVE_S = 2.5
"""Time held back from the budget so the cancel can always be sent.

The whole point of the deadline is that nothing is left working at the venue. A
budget spent entirely on polling would reach the deadline with no time left to
act on it, which is the failure it exists to prevent.

**It is sized on measured latency, not on the timeout ceiling, and that is a
stated trade.** Every live call to the sandbox on 2026-09-14 returned in 0.11 to
0.26 seconds, so 2.5s is ten reserve-sized round trips. The *ceiling* is
different arithmetic: connect 2 + read 4 is six seconds a call, so a cancel plus
its confirming read could in principle take twelve, and one submit could then
run to roughly ``budget + 12``. Reserving twelve instead would leave an 8-second
budget with no time to poll in at all, which trades a rare overrun for never
seeing a fill.

What bounds the pathological case is not this number but the two things around
it: :meth:`WebullBroker.set_cycle_budget` shrinks with the cycle, so the second
slow submit is refused before it is placed rather than run, and the engine's own
deadline stops the candidate loop. Worst case on a 30-second engine deadline is
two overrunning submits and about 41 seconds, inside a 60-second cadence and
well inside the watchdog's 300.
"""

RECONCILE_HISTORY_BUDGET_S = 3.0
"""Time that must be left before ``reconcile`` also asks for order history.

``reconcile`` now runs on **every** cycle rather than once per process, because
that is what makes a fill the bot did not submit findable at all. Two calls a
cycle against a venue whose slowest measured response on 2026-09-14 was 0.26s is
cheap -- but the *ceiling* is connect 2 + read 4 per call, and one Friday of
live running produced 157 budget breaches, the worst 73.4 seconds against 15.

So the two calls are ranked rather than both made unconditionally.
``list_order_open`` is the gate and the health probe and is always sent.
``list_order_history`` is where a *filled* order shows up -- a terminal order is
not an open one -- so it is where discovery actually looks, and it is skipped
when there is not enough of the cycle left to pay for it. A cycle that skips it
sees less and says so; a cycle that spends its whole budget here sees nothing at
all, because the exits never run.
"""

_HEALTH_DETAIL_CHARS = 180

_BALANCE_REFRESH_S = 300.0
"""How stale the venue's own balance may be before it is asked for again.

Five minutes. It is display-only -- nothing decides on it -- and it moves only
when we trade, so asking every cycle would put a second network round trip on
the critical path before every tick to refresh a number no rule reads.
"""
"""How much of a liveness failure reaches the panel.

`VenueStatus.detail` is clipped to 200 by `app._venue_status` and rendered on
one line beside the chip, so anything past this is invisible anyway. 180 leaves
room for the prefix `reconcile: ` that the other writer adds.
"""

POLL_INTERVAL_S = 0.35
"""Gap between polls of an accepted order.

This is a ``sleep`` inside the trading loop, which this repository has a rule
against -- ``Crawl-delay: 600`` honoured with ``time.sleep`` once stopped the
whole loop for ten minutes. The rule is about waiting on *somebody else's*
schedule. This waits on our own order, is bounded by the submit budget above,
and the alternative is to spin on the venue's rate limit.
"""


# --------------------------------------------------------------- venue words
_TERMINAL_STATUS = {
    "FILLED": OrderStatus.FILLED,
    "CANCELLED": OrderStatus.CANCELLED,
    "CANCELED": OrderStatus.CANCELLED,
    "CANCELLED_ALL": OrderStatus.CANCELLED,
    "FAILED": OrderStatus.REJECTED,
    "REJECTED": OrderStatus.REJECTED,
    "EXPIRED": OrderStatus.EXPIRED,
}
"""Venue words that mean *the venue is finished with this order*.

``FAILED`` is the SDK's own spelling (``trade/common/order_status.py``) for what
this system calls REJECTED. Only what is written here is terminal. A status this
map does not hold is treated as working, which costs one cancel and never books
a fill that did not happen -- and that asymmetry is the point: a venue that adds
a status we have not seen must not be able to turn it into money.
"""

_WORKING_STATUS = {
    "SUBMITTED": OrderStatus.ACCEPTED,
    "ACCEPTED": OrderStatus.ACCEPTED,
    "PENDING": OrderStatus.ACCEPTED,
    "PENDING_SUBMIT": OrderStatus.ACCEPTED,
    "PENDING_CANCEL": OrderStatus.ACCEPTED,
    "QUEUED": OrderStatus.ACCEPTED,
    "NEW": OrderStatus.ACCEPTED,
    "WORKING": OrderStatus.ACCEPTED,
    "PARTIAL FILLED": OrderStatus.PARTIALLY_FILLED,
    "PARTIAL_FILLED": OrderStatus.PARTIALLY_FILLED,
    "PARTIALLY_FILLED": OrderStatus.PARTIALLY_FILLED,
}

_STATUS_FIELDS = ("order_status", "status", "orderStatus")
_ORDER_ID_FIELDS = ("order_id", "orderId", "id")
_FILLED_QTY_FIELDS = ("filled_quantity", "filledQuantity", "filled_qty",
                      "total_filled_quantity", "cumulative_quantity")
_FILLED_PRICE_FIELDS = ("avg_filled_price", "avgFilledPrice", "average_price",
                        "avg_price", "filled_price", "avgPrice")
_FILLED_TIME_FIELDS = ("filled_time", "filledTime", "updated_time",
                       "update_time", "last_filled_time")


# ------------------------------------------------------------------- arming
def webull_armed(env: Mapping[str, str]) -> bool:
    """Is the operator asking for the live venue, in *this* environment?

    ``env`` is passed in rather than read off ``os.environ`` on purpose, and
    ``app.build`` passes the process environment **as it was before**
    ``load_dotenv()`` ran. That distinction is the whole safety property, and it
    was found by reading the operator's own file rather than by reasoning:

        ``.env`` on this machine contains ``TBOT_ALLOW_WEBULL=1``.

    ``load_dotenv`` writes every absent key straight into ``os.environ`` -- that
    is how credentials reach a launchd process, and it is correct -- so an arming
    switch read after it would have put this adapter live on the operator's own
    service at the next restart, unattended, with no one having decided anything.
    Credentials may come from a file. **The switch that points them at a market
    may not.** Arming is a host action: ``launchctl setenv``, an
    ``EnvironmentVariables`` entry in the plist, or an ``export`` in the shell
    that starts the bot.

    Truthiness follows ``TBOT_ALLOW_YAHOO`` and ``TBOT_ALLOW_NASDAQ`` exactly
    (``data/sources.py:74``), so there is one spelling of "on" in this system.
    """
    return env.get("TBOT_ALLOW_WEBULL", "").strip().lower() in ("1", "true", "yes")


def webull_credentials(env: Mapping[str, str]) -> dict[str, str] | None:
    """Every credential, or ``None`` -- never a partial set.

    A missing secret is not a reason to try with the other three and find out
    from a 401. Unlike the arming switch this *does* read the merged
    environment, because a credential arriving from ``.env`` is the intended
    path.

    The returned values are never logged, never put in an exception message and
    never rendered. Only their presence is reportable.
    """
    key = (env.get("WEBULL_APP_KEY") or "").strip()
    secret = (env.get("WEBULL_APP_SECRET") or "").strip()
    account = (env.get("WEBULL_ACCOUNT_ID") or "").strip()
    if not (key and secret and account):
        return None
    return {
        "app_key": key,
        "app_secret": secret,
        "account_id": account,
        "endpoint": (env.get("WEBULL_ENDPOINT") or DEFAULT_ENDPOINT).strip(),
        "region": (env.get("WEBULL_REGION") or DEFAULT_REGION).strip(),
    }


def client_order_id(idempotency_key: str) -> str:
    """The venue's id for a decision: deterministic, and stable across restarts.

    32 hex characters, the shape the SDK samples use for
    ``client_order_id``. The samples get there with ``uuid.uuid4().hex``, which
    is a fresh value every call and therefore cannot refuse a duplicate: a lost
    response on one cycle and an identical re-proposal on the next would place a
    second order for one decision.

    A digest of the engine's key instead. The key already encodes the session,
    the contracts, the size, the limit and the attempt number, and it survives a
    process restart because none of those come from the clock or from a counter
    -- which is exactly the property that ``SimulatedBroker`` derives its own
    ``"sim-" + sha256(key)[:16]`` from, for the same reason.

    It is also why the engine's key cannot be sent verbatim: it contains ``|``
    and ``:`` and a formatted price, none of which belong in a venue identifier.
    """
    return hashlib.sha256(idempotency_key.encode()).hexdigest()[:32]


# -------------------------------------------------------------------- reading
def _text(row: Mapping[str, Any], fields: Iterable[str]) -> str | None:
    for f in fields:
        v = row.get(f)
        if v is None:
            continue
        s = str(v).strip()
        if s:
            return s
    return None


def _number(row: Mapping[str, Any], fields: Iterable[str]) -> float | None:
    """A finite number from the first field that holds one, or ``None``.

    ``None`` rather than ``0.0``. The venue sends its numbers as strings and an
    unparseable one is unknown, which is not the same as none filled -- and the
    difference decides whether a position exists.
    """
    for f in fields:
        v = row.get(f)
        if v is None or v == "":
            continue
        try:
            n = float(str(v).strip())
        except (TypeError, ValueError):
            continue
        if math.isfinite(n):
            return n
    return None


class WebullBroker(Broker):
    """Webull, behind the same interface the simulator implements.

    Construction is cheap and makes no network call. The SDK client is built on
    first use, because ``TradeClient.__init__`` performs a live request to
    ``/openapi/config`` and can raise -- and a venue that is unreachable at boot
    must not be able to stop ``app.build`` from returning an application.
    """

    venue = VENUE

    def __init__(
        self,
        *,
        app_key: str,
        app_secret: str,
        account_id: str,
        endpoint: str = DEFAULT_ENDPOINT,
        region: str = DEFAULT_REGION,
        symbol_market: str = "US",
        connect_timeout_s: float = CONNECT_TIMEOUT_S,
        read_timeout_s: float = READ_TIMEOUT_S,
        submit_budget_s: float = SUBMIT_BUDGET_S,
        cancel_reserve_s: float = CANCEL_RESERVE_S,
        poll_interval_s: float = POLL_INTERVAL_S,
        commission_per_contract: float | None = None,
        orders: Any = None,
        clock: Callable[[], dt.datetime] | None = None,
        monotonic: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ):
        if not (app_key and app_secret and account_id):
            raise BrokerError("webull: credentials are incomplete")
        self._app_key = app_key
        self._app_secret = app_secret
        self._account_id = account_id
        self._endpoint = endpoint
        self._region = region
        self._market = symbol_market
        self._connect_timeout_s = float(connect_timeout_s)
        self._read_timeout_s = float(read_timeout_s)
        self._submit_budget_s = float(submit_budget_s)
        self._cycle_budget_s = float(submit_budget_s)
        self._cancel_reserve_s = float(cancel_reserve_s)
        self._poll_interval_s = float(poll_interval_s)
        self.commission_per_contract = commission_per_contract
        self._orders_api = orders
        self._clock = clock
        self._monotonic = monotonic
        self._sleep = sleep
        self._sdk_client: Any = None
        self._account_api: Any = None
        self._balance: float | None = None
        self._balance_at: float | None = None

        self._orders: dict[str, PlacedOrder] = {}
        self._by_key: dict[str, str] = {}
        self._contracts: dict[str, dict[str, str]] = {}
        self._unsettled: set[str] = set()
        """Client order ids whose fate this process could not establish.

        An order gets in here when the place, the poll *and* the cancel all
        failed, which is the only state in which something may be working at the
        venue with nobody watching it. It is swept at the top of every submit and
        reported by :meth:`reconcile`, and while an id is in here a second
        placement of that decision is refused outright.
        """

        self._last_health: VenueHealth | None = None
        """The last liveness reading, and the only one anything downstream reads.

        Written by :meth:`health` and by :meth:`reconcile`, which are the two
        calls the trading loop makes that are unambiguous evidence either way.
        Deliberately **not** written by ``submit``, ``cancel`` or ``_poll``: a
        failure there is ambiguous -- HTTP 417 ``OPENAPI_PARAM_ERR`` for a
        strike the venue does not list is the venue answering perfectly well --
        and a liveness signal that fires on a rejected order would halt the desk
        for a bad contract.

        ``None`` until the first check. ``None`` never halts anything: see
        :func:`tbot.ops.health.venue_halt_reason`. The first cycle of a fresh
        process is protected by ``reconcile`` instead, which raises rather than
        returning an empty book.
        """

    def __repr__(self) -> str:          # pragma: no cover - diagnostics only
        return (f"WebullBroker(endpoint={self._endpoint!r}, region={self._region!r}, "
                f"account=<redacted>, credentials=<redacted>)")

    # -------------------------------------------------------------- plumbing
    def now(self) -> dt.datetime:
        return self._clock() if self._clock is not None else dt.datetime.now(dt.UTC)

    def set_cycle_budget(self, seconds: float) -> None:
        """How long the caller has left. Overrides the constructed ceiling.

        The engine calls this before every submit with the time actually
        remaining in the tick, so a submit late in a crowded cycle gets less than
        one early in an empty one. A constant here was the original plan and is
        wrong for the same reason a single account snapshot per tick was wrong:
        the quantity being budgeted moves *within* the tick.
        """
        self._cycle_budget_s = max(0.0, min(float(seconds), self._submit_budget_s))

    def _api(self) -> Any:
        """The SDK's v3 order operations, built once, lazily.

        ``OrderOperationV3`` is the only order API whose own docstrings claim US
        support; v2 and v1 name Webull HK and a list that does not include the
        US. Building it also configures the SDK's logging, which has to be shut
        off before anything is sent -- see :meth:`_silence_sdk_logging`.
        """
        if self._orders_api is not None:
            return self._orders_api
        try:
            from webull.core.client import ApiClient
            from webull.trade.trade_client import TradeClient
        except ImportError as exc:                     # pragma: no cover - env
            raise BrokerError(
                "webull: the SDK is not installed. This is deliberate: it is an "
                "optional extra, so a host that has not asked for the venue "
                "cannot reach it. `pip install '.[webull]'` to add it."
            ) from exc

        client = ApiClient(
            self._app_key, self._app_secret, self._region,
            connect_timeout=self._connect_timeout_s,
            timeout=self._read_timeout_s,
        )
        client.add_endpoint(self._region, self._endpoint)
        self._silence_sdk_logging(client)
        self._sdk_client = client
        self._orders_api = TradeClient(client).order_v3
        return self._orders_api

    def _accounts(self) -> Any:
        """The SDK's v2 account operations, built once, on the same client.

        Separate from :meth:`_api` because it is used for one display-only
        figure and must never become a dependency of the order path. It reuses
        the client :meth:`_api` built, so the SDK's logging is already silenced
        before anything is sent.
        """
        if self._account_api is not None:
            return self._account_api
        if self._sdk_client is None:
            self._api()                       # builds and silences the client
        from webull.trade.trade.v2.account_info_v2 import AccountV2
        self._account_api = AccountV2(self._sdk_client)
        return self._account_api

    def _refresh_balance(self) -> None:
        """The venue's own cash figure, for the panel only. Never for a rule.

        **This number must never reach a risk rule.** The sandbox account holds
        $1,000,000 against a $1,000 mandate: measured on 2026-09-14,
        ``total_cash_balance`` is exactly that, with ``day_buying_power``
        $4,000,000. R2 sizes a position at a fraction of equity, so this figure
        crossing into ``AccountState`` turns a $233 cap into $250,000. It is
        kept here, served under its own key, and rendered in its own box.

        Refreshed at most every :data:`_BALANCE_REFRESH_S`, not every cycle. It
        is display-only and moves only when we trade, so asking each minute
        would put a second network round trip on the critical path before every
        tick for a number nothing decides on.

        Never raises, and a failure does not disturb the health verdict: the
        venue answering ``list_order_open`` and not answering this is still a
        venue that is answering. The balance simply goes back to ``None``, which
        the panel renders as "not reported" rather than as $0.
        """
        now = self._monotonic()
        if (self._balance_at is not None
                and now - self._balance_at < _BALANCE_REFRESH_S):
            return
        self._balance_at = now
        try:
            body = self._body(
                self._accounts().get_account_balance(self._account_id))
            raw = (body or {}).get("total_cash_balance")
            self._balance = None if raw is None else float(raw)
        except Exception as exc:
            # Unknown is not zero, and it is emphatically not the mandate.
            self._balance = None
            log.info("webull balance unavailable (%s); the panel will say so",
                     type(exc).__name__)

    @staticmethod
    def _silence_sdk_logging(client: Any) -> None:
        """Stop the SDK writing our App Key to stdout and to the repository.

        Not a tidiness measure. ``TradeClient._init_logger`` attaches a **DEBUG**
        stream handler to ``sys.stdout`` and a rotating file handler at
        ``./webull_trade_sdk.log`` -- relative to the working directory, which
        the launchd plist sets to this repository -- unless the client already
        has one. ``client.py:360`` then logs ``json.dumps(vars(request))`` on
        every HTTP error, and that dict contains ``x-app-key`` and
        ``x-signature``.

        Verified by reading the log an earlier probe left in the scratchpad: the
        operator's App Key appears in clear text alongside eighteen request
        signatures. Measured on that 30,982-byte file: the App Key is present,
        the App Secret is not -- it never leaves the process, because it is the
        HMAC key rather than a header. That does not make the leak harmless: a
        key plus a valid signature is what an auth log should never carry, and
        it is written by default, to the repository, with nobody asking.
        ``.gitignore`` already refuses
        to track ``webull_*.log``, which stops it being committed and does
        nothing about it being written.

        Setting the two private flags is what ``_init_logger`` itself tests, so
        this suppresses both handlers rather than replacing one. The ``webull``
        logger is then silenced and detached from the root logger as well, so the
        same ERROR line cannot reach the bot's own log by propagation.
        """
        client._stream_logger_set = True
        client._file_logger_set = True
        sdk = logging.getLogger("webull")
        sdk.setLevel(logging.CRITICAL)
        sdk.propagate = False

    # ------------------------------------------------------------- contracts
    def _leg_payload(self, leg: Leg) -> dict[str, str]:
        """One option leg, as v3 wants it -- and two independent proofs of it.

        Webull's v3 option leg carries no instrument id. Verified against the
        sandbox on 2026-09-14: ``/trade/security``, the only lookup that could
        resolve one, answers 404 on this endpoint, and the leg the venue
        accepted named the contract by ``symbol``, ``strike_price``,
        ``option_expire_date`` and ``option_type``.

        So there is no id to mis-resolve, and the thing that *can* go wrong is
        the decomposition of the OCC symbol into those four fields. A
        mis-decomposition that names a contract the venue does not list raises --
        measured: HTTP 417, ``"invalid market,symbol,option_type,strike_price,
        option_expire_date"``. The dangerous one is a mis-decomposition that
        names a contract the venue *does* list, because that buys something no
        rule evaluated. Two guards, and the order is refused unless both hold:

        1. The symbol is decomposed with ``chain.parse_occ_symbol`` -- the same
           function the chain layer used to build it, never a second parser --
           and the four fields are re-encoded back into an OCC symbol which must
           equal the input exactly.
        2. Those fields must equal the ones already on ``leg.quote``, which the
           chain parsed independently at ingest. Two views of the contract have
           to agree before an order is sent.

        The result is cached per session, which is the OCC-to-contract cache the
        venue needs; a miss is a :class:`BrokerError` and never a guess.
        """
        occ = leg.quote.occ_symbol
        cached = self._contracts.get(occ)
        if cached is None:
            cached = self._resolve_contract(leg.quote)
            self._contracts[occ] = cached
        side = "BUY" if leg.side is Side.BUY else "SELL"
        return {**cached, "side": side, "quantity": str(leg.ratio)}

    def _resolve_contract(self, quote: OptionQuote) -> dict[str, str]:
        occ = quote.occ_symbol
        try:
            root, expiry, right, strike = parse_occ_symbol(occ)
        except ValueError as exc:
            raise BrokerError(f"webull: cannot read OCC symbol {occ!r}") from exc

        try:
            rebuilt = occ_symbol(root, expiry, right, strike)
        except ValueError as exc:
            raise BrokerError(
                f"webull: {occ!r} decomposes into fields that cannot be built "
                f"back into an OCC symbol ({exc})") from exc
        # The comparison stays space-insensitive even though both sides are now
        # canonical. Padding is layout rather than part of a root, and a symbol
        # arriving from an older ledger row may still carry it; what matters is
        # that nothing in this system *produces* two spellings any more.
        if rebuilt != occ.replace(" ", ""):
            raise BrokerError(
                f"webull: {occ!r} does not survive a round trip through the OCC "
                f"decomposition ({rebuilt!r}); refusing to name a contract this "
                f"code cannot reproduce")
        if (root != quote.root or expiry != quote.expiry or right != quote.right
                or abs(strike - quote.strike) > 1e-9):
            raise BrokerError(
                f"webull: {occ!r} decomposes to {root} {expiry} {right} {strike} "
                f"but the quote says {quote.root} {quote.expiry} {quote.right} "
                f"{quote.strike}; refusing to trade a contract two readings "
                f"disagree about")
        if not quote.is_standard:
            # A non-standard root (TSLA1 after a corporate action) does not
            # deliver 100 shares, so every price, size and cap computed above
            # this line describes a different instrument.
            raise BrokerError(
                f"webull: {occ!r} has a non-standard root {root!r}; its "
                f"deliverable is not 100 shares")
        return {
            "symbol": root,
            "strike_price": f"{strike:g}",
            "option_expire_date": expiry.isoformat(),
            "instrument_type": "OPTION",
            "option_type": "CALL" if right == "C" else "PUT",
            "market": self._market,
        }

    def _order_payload(self, intent: OrderIntent, coid: str) -> dict[str, Any]:
        """The whole order, built and validated before anything is sent.

        Every refusal in here happens with nothing at the venue, which is the
        only kind of refusal that costs nothing.
        """
        if intent.order_type is not OrderType.LIMIT:
            raise BrokerError(
                f"webull: {intent.order_type} is not a limit order. This venue is "
                f"only ever given limit orders; a market order has no price the "
                f"risk engine approved.")
        if intent.quantity <= 0:
            raise BrokerError(f"webull: refusing a quantity of {intent.quantity}")
        if not intent.legs:
            raise BrokerError("webull: an order with no legs")
        if len(intent.legs) > 1:
            # Refused before placing, and this is a *stated* limitation rather
            # than an oversight.
            #
            # The venue reports a filled order with one `avg_filled_price`. On a
            # spread that is the net, and splitting a net across legs needs a
            # rule this adapter has never seen the venue confirm -- so booking
            # one would be invented data on the two numbers that decide a
            # position's cost basis and its realised P&L. `option_strategy`
            # would also stop being SINGLE, and the leg ids the replace path
            # needs come back in a shape only a live multi-leg order can show.
            #
            # Nothing is lost today: R1 refuses every spread below the $2,000
            # Reg T minimum and the account is $1,000, so the engine builds
            # single legs only. When that changes, this refusal is the thing to
            # come back to, with a live multi-leg fill in hand.
            raise BrokerError(
                f"webull: this adapter places single-leg orders only, and this "
                f"one has {len(intent.legs)}. The venue reports one average "
                f"price per order, and attributing a net across legs is not a "
                f"rule that has been verified against it.")
        if not math.isfinite(intent.limit_price) or intent.limit_price <= 0:
            raise BrokerError(
                f"webull: limit price {intent.limit_price!r} is not a price")

        legs = [self._leg_payload(leg) for leg in intent.legs]
        buying = intent.legs[0].side is Side.BUY
        # Rounded in the direction that fills, again. The engine already does it
        # -- `round_to_tick` is idempotent for a price already on a tick -- and
        # doing it here as well costs nothing and means no arithmetic between
        # there and the socket can leave a buy limit a cent short, which is the
        # mistake that left orders resting for ever while the strategy believed
        # it was in the market.
        limit = round_to_tick(intent.limit_price, "up" if buying else "down")
        return {
            "client_order_id": coid,
            "combo_type": "NORMAL",
            "order_type": "LIMIT",
            "quantity": str(intent.quantity),
            "limit_price": f"{limit:.2f}",
            "option_strategy": "SINGLE",
            "side": "BUY" if buying else "SELL",
            # DAY, never GTC. A limit that outlives the session is a position
            # opened by a decision nobody made today, and `_cancel_remainder`
            # already says nothing is left working when a cycle ends.
            "time_in_force": "DAY",
            "entrust_type": "QTY",
            # The engine only ever buys to open and sells to close: entries come
            # from the proposer and exits from `_run_exits`, which iterates the
            # book. Derived from the leg rather than configured, so it cannot
            # drift away from what is actually being sent.
            "position_intent": "BUY_TO_OPEN" if buying else "SELL_TO_CLOSE",
            "legs": legs,
        }

    # ---------------------------------------------------------------- submit
    def submit(self, intent: OrderIntent, idempotency_key: str) -> PlacedOrder:
        """Place, watch, and leave nothing working. Never returns non-terminal.

        The shape is dictated by what the engine does next: it applies the fills
        and then calls ``_cancel_remainder``, which returns early only for a
        terminal order. An accepted-but-working order handed back from here would
        be cancelled about two seconds later, every time.
        """
        known = self._by_key.get(idempotency_key)
        if known is not None:
            # A retry after an unknown outcome returns the original order rather
            # than creating a second one (EC-71), exactly as the simulator does.
            return self._orders[known]

        coid = client_order_id(idempotency_key)
        ts = intent.submitted_at or self.now()

        if coid in self._unsettled:
            # This decision was already sent and its fate was never established.
            # Re-reading it is the only safe move: placing it again would be the
            # duplicate the whole idempotency scheme exists to refuse.
            settled = self._settle_unknown(coid, intent, idempotency_key, ts)
            if settled is not None:
                return settled
            raise BrokerError(
                f"webull: order {coid} may still be live at the venue and its "
                f"state cannot be read; refusing to place a second order for "
                f"this decision")

        payload = self._order_payload(intent, coid)   # raises before placing

        budget = self._cycle_budget_s
        if budget < MIN_SUBMIT_BUDGET_S:
            raise BrokerError(
                f"webull: {budget:.1f}s left in the cycle is not enough to place "
                f"an order and still cancel it; nothing was sent")
        deadline = self._monotonic() + budget
        poll_until = deadline - self._cancel_reserve_s

        order: PlacedOrder | None = None
        failure: Exception | None = None
        may_exist = False
        try:
            # Set *before* the call, not after. A timeout or a 502 on the place
            # itself is not evidence that nothing reached the venue, and an
            # order that exists with nobody watching it is precisely what the
            # `finally` below is for.
            may_exist = True
            resp = self._api().place_order(self._account_id, [payload])
            order = self._read_response(resp, intent, idempotency_key, coid, ts)
            while order is None or not order.is_terminal:
                if self._monotonic() >= poll_until:
                    break
                self._sleep(self._poll_interval_s)
                order = self._poll(coid, intent, idempotency_key, ts) or order
        except Exception as exc:
            failure = exc
        finally:
            if may_exist and (order is None or not order.is_terminal):
                order = self._cancel_and_confirm(
                    coid, intent, idempotency_key, ts, order, deadline)

        if order is not None and order.is_terminal:
            self._record(order)
            return order

        self._unsettled.add(coid)
        log.error(
            "webull order %s could not be settled: it was sent, it is not "
            "terminal, and the cancel did not confirm. It is NOT in the book. "
            "No further order will be placed for this decision this session.",
            coid)
        raise BrokerError(
            f"webull: order {coid} was sent and its outcome is unknown"
        ) from failure

    def _cancel_and_confirm(
        self, coid: str, intent: OrderIntent, key: str, ts: dt.datetime,
        order: PlacedOrder | None, deadline: float,
    ) -> PlacedOrder | None:
        """Cancel, then read until the venue agrees it is finished.

        Called from a ``finally``, so it must never raise: an exception here
        would replace whatever actually happened with a bookkeeping failure.

        The read afterwards is not optional. A cancel lands on an order that may
        have partially filled, and those contracts are real: returning the
        pre-cancel view would hand the book a position the venue does not have,
        or omit one it does.
        """
        try:
            self._api().cancel_order(self._account_id, coid)
        except Exception as exc:
            log.warning("webull cancel of %s failed: %s: %s",
                        coid, type(exc).__name__, exc)
        while True:
            fresh = self._poll(coid, intent, key, ts)
            if fresh is not None:
                order = fresh
                if order.is_terminal:
                    return order
            if self._monotonic() >= deadline:
                return order
            self._sleep(self._poll_interval_s)

    def _settle_unknown(self, coid: str, intent: OrderIntent, key: str,
                        ts: dt.datetime) -> PlacedOrder | None:
        """Try once more to find out what became of an order we lost track of."""
        order = self._poll(coid, intent, key, ts)
        if order is not None and order.is_terminal:
            self._unsettled.discard(coid)
            self._record(order)
            return order
        deadline = self._monotonic() + max(
            MIN_SUBMIT_BUDGET_S, min(self._cycle_budget_s, self._submit_budget_s))
        order = self._cancel_and_confirm(coid, intent, key, ts, order, deadline)
        if order is not None and order.is_terminal:
            self._unsettled.discard(coid)
            self._record(order)
            return order
        return None

    def _poll(self, coid: str, intent: OrderIntent, key: str,
              ts: dt.datetime) -> PlacedOrder | None:
        """One ``get_order_detail``. ``None`` when it could not be read.

        Never raises: a poll that fails is one missing observation, and the
        caller's deadline decides what to do about it. Raising here would take
        the cancel down with it.
        """
        try:
            resp = self._api().get_order_detail(self._account_id, coid)
        except Exception as exc:
            log.debug("webull poll of %s failed: %s: %s",
                      coid, type(exc).__name__, exc)
            return None
        try:
            return self._read_response(resp, intent, key, coid, ts)
        except BrokerError as exc:
            log.debug("webull poll of %s unreadable: %s", coid, exc)
            return None

    # ------------------------------------------------------------- responses
    def _read_response(self, resp: Any, intent: OrderIntent, key: str,
                       coid: str, ts: dt.datetime) -> PlacedOrder | None:
        """Turn one HTTP response into a :class:`PlacedOrder`, or refuse to.

        **A non-200 can never become a placed order.** The SDK raises for every
        status outside 200-299 (``client.py:424-428``), which was verified
        live -- a 417 and a 404 both raised rather than returning -- but "the
        library raises today" is not a property this file may depend on for
        whether money moved. So the status is checked here as well, and a body
        that carries an error code is a failure however it arrived.

        ``None`` means *the venue said nothing readable about this order*, which
        the caller treats as still working. It never means filled.
        """
        status_code = getattr(resp, "status_code", None)
        if status_code is not None and int(status_code) != 200:
            raise BrokerError(f"webull: HTTP {status_code} for order {coid}")
        try:
            body = resp.json()
        except Exception as exc:
            raise BrokerError(
                f"webull: unreadable response body for order {coid}") from exc
        rows = self._order_rows(body)
        if not rows:
            code = None
            if isinstance(body, Mapping):
                code = _text(body, ("error_code", "code", "msg", "message"))
            if code:
                raise BrokerError(f"webull: {code} for order {coid}")
            return None
        row = rows[0]
        return self._placed_from_row(row, intent, key, coid, ts)

    @staticmethod
    def _order_rows(body: Any) -> list[Mapping[str, Any]]:
        """Every order record in a v3 response, whatever it is wrapped in.

        Observed live: ``list_order_open`` and ``list_order_history`` return
        ``{"data": [...]}``; ``get_order_history`` returns a bare list; the
        SDK's own v3 sample reads ``get_order_detail`` as ``{"orders": [...]}``.
        All four shapes, and nothing invented to cover a fifth.
        """
        if isinstance(body, list):
            return [r for r in body if isinstance(r, Mapping)]
        if not isinstance(body, Mapping):
            return []
        for field in ("orders", "data", "items", "order_list"):
            value = body.get(field)
            if isinstance(value, list):
                return [r for r in value if isinstance(r, Mapping)]
            if isinstance(value, Mapping):
                return [value]
        if any(f in body for f in _STATUS_FIELDS) or any(
                f in body for f in _ORDER_ID_FIELDS):
            return [body]
        return []

    def _placed_from_row(self, row: Mapping[str, Any], intent: OrderIntent,
                         key: str, coid: str, ts: dt.datetime) -> PlacedOrder:
        word = (_text(row, _STATUS_FIELDS) or "").upper().replace("-", "_")
        status = _TERMINAL_STATUS.get(word) or _WORKING_STATUS.get(word)
        if status is None:
            if word:
                # Said out loud rather than guessed. A status this code does not
                # know is treated as working, so the order gets cancelled --
                # which is the conservative direction and costs one request.
                log.warning("webull order %s reports an unrecognised status %r; "
                            "treating it as still working", coid, word)
            status = OrderStatus.SUBMISSION_UNKNOWN
        fills = self._fills_from_row(row, intent, status, ts)
        if status is OrderStatus.FILLED and not fills:
            # FILLED with nothing readable to fill is not a fill. Downgraded so
            # the order stays non-terminal and gets cancelled, rather than
            # becoming a terminal order the book would record as a no-op.
            log.warning("webull order %s reports FILLED but publishes no "
                        "readable quantity or price; it is not booked", coid)
            status = OrderStatus.SUBMISSION_UNKNOWN
        return PlacedOrder(
            order_id=coid,
            idempotency_key=key,
            status=status,
            intent=intent,
            submitted_at=ts,
            fills=fills,
            reject_reason=_text(row, ("failure_reason", "reject_reason", "msg",
                                      "message")) if status is OrderStatus.REJECTED
            else None,
            venue=self.venue,
            venue_order_id=_text(row, _ORDER_ID_FIELDS),
        )

    def _fills_from_row(self, row: Mapping[str, Any], intent: OrderIntent,
                        status: OrderStatus, ts: dt.datetime) -> list[Fill]:
        """The fills this order has, priced and costed the way the book needs.

        Three things are attached here that the venue does not supply, and each
        exists because something above this line reads it:

        ``spread_at_fill`` comes from the quote the intent was **priced
        against**. ``Portfolio.apply_fill`` only accumulates ``friction_by_day``
        when this is set, and its only producer until now was the simulator. Left
        empty, R7's daily friction budget silently becomes a per-trade cap, the
        kill switch loses its friction term and every lesson records a cost of
        zero -- a regression this learning loop has already paid for once. The
        quote is the right source and not merely a convenient one: the decision
        was made against that book, so that is the spread the decision crossed.

        ``fees`` come from ``broker.fees``, which is venue-agnostic and reused
        unchanged. Webull's preview reports its own estimate -- $0.05 on the
        contract previewed on 2026-09-14 -- and it is deliberately *not* used:
        the whole record, backtest and simulator alike, is costed on that
        schedule, and mixing a venue's figure into it would make one trade's cost
        incomparable with every other.

        ``repriced_estimate`` is carried through so simulator-versus-venue
        divergence is measured from the first live fill rather than discovered
        at graduation.
        """
        quantity = _number(row, _FILLED_QTY_FIELDS)
        price = _number(row, _FILLED_PRICE_FIELDS)
        if quantity is None or price is None or quantity <= 0 or price <= 0:
            # Unknown is not zero, and it is certainly not a fill. An order the
            # venue says is working but whose numbers cannot be read has no
            # fills here, which leaves it non-terminal and gets it cancelled.
            return []
        contracts = int(quantity)
        if contracts <= 0:
            return []
        filled_at = self._filled_at(row, ts)
        sched = schedule_for(market_date(filled_at),
                             commission=self.commission_per_contract)
        repriced = intent.meta.get("repriced", {}) if intent.meta else {}
        fills: list[Fill] = []
        for leg in intent.legs:
            n = contracts * leg.ratio
            notional = price * 100.0 * n
            fees = (sched.buy_fees(n) if leg.side is Side.BUY
                    else sched.sell_fees(n, notional))
            fills.append(Fill(
                occ_symbol=leg.quote.occ_symbol,
                quantity=n if leg.side is Side.BUY else -n,
                price=price,
                fees=fees,
                filled_at=filled_at,
                spread_at_fill=leg.quote.spread,
                repriced_estimate=repriced.get(leg.quote.occ_symbol),
                venue=self.venue,
            ))
        return fills

    @staticmethod
    def _filled_at(row: Mapping[str, Any], fallback: dt.datetime) -> dt.datetime:
        """The venue's fill time, always timezone-aware.

        A naive stamp is an error, not a default-to-UTC: ``market_date`` reads
        this to decide which session's budget and which day's realised P&L the
        fill belongs to, and a guessed zone is how an evening ends up filed
        under tomorrow. Anything that cannot be read as an aware instant falls
        back to the engine's own clock, which is authoritative and known.
        """
        raw = _text(row, _FILLED_TIME_FIELDS)
        if not raw:
            return fallback
        text = raw.replace("Z", "+00:00")
        try:
            parsed = dt.datetime.fromisoformat(text)
        except ValueError:
            try:
                epoch = float(raw)
            except (TypeError, ValueError):
                return fallback
            # Milliseconds if it is far too large to be seconds.
            if epoch > 1e11:
                epoch /= 1000.0
            return dt.datetime.fromtimestamp(epoch, dt.UTC)
        if parsed.tzinfo is None:
            log.warning("webull sent a fill time with no zone (%r); the "
                        "engine's own clock is used instead", raw)
            return fallback
        return parsed

    # ---------------------------------------------------------------- cancel
    def cancel(self, order_id: str) -> PlacedOrder:
        """Cancel by our own id, which is the venue's ``client_order_id``.

        That identity is deliberate. ``Engine._cancel_remainder`` cancels by
        ``order.order_id``, and a mapping from ours to the venue's held only in
        process memory would die at exactly the moment it is needed.
        """
        order = self._orders.get(order_id)
        if order is None:
            raise BrokerError(f"webull: unknown order {order_id}")
        if order.is_terminal:
            return order
        deadline = self._monotonic() + max(
            MIN_SUBMIT_BUDGET_S, min(self._cycle_budget_s, self._submit_budget_s))
        settled = self._cancel_and_confirm(
            order_id, order.intent, order.idempotency_key,
            order.submitted_at, order, deadline)
        if settled is None:
            raise BrokerError(f"webull: cancel of {order_id} could not be confirmed")
        self._record(settled)
        return settled

    def get_order(self, order_id: str) -> PlacedOrder | None:
        """The venue's current view of an order this process placed.

        ``None`` for an id this process never placed: rebuilding a
        :class:`PlacedOrder` needs the intent it was placed from, and inventing
        one would put a made-up book into a real order. :meth:`reconcile` is the
        call that answers "what does the venue hold", and it says so honestly.
        """
        order = self._orders.get(order_id)
        if order is None:
            return None
        fresh = self._poll(order_id, order.intent, order.idempotency_key,
                           order.submitted_at)
        if fresh is None:
            return order
        self._record(fresh)
        return fresh

    # ---------------------------------------------------------------- health
    @property
    def last_health(self) -> VenueHealth | None:
        """The last reading taken, never a fresh call.

        This is what the engine reads to decide whether the desk is halted, and
        it is a plain attribute read on purpose: the decision must cost nothing
        and must never be able to block. The round trip behind it is
        :meth:`health`, taken once per cycle by the trading loop.
        """
        return self._last_health

    def health(self) -> VenueHealth:
        """One real, non-mutating round trip against the venue.

        **A 200 is not health, and a hostname that resolves is not either.** The
        probe is ``list_order_open`` on the operator's own account -- the same
        call :meth:`reconcile` makes first, so it adds no endpoint this adapter
        has not already exercised, and it is the weakest request that still
        proves every link in the chain: the socket opened, the App Key and the
        HMAC signature were accepted, the account id resolved, and the body
        parsed. Measured against ``api.sandbox.webull.com`` on 2026-09-14 it
        answered ``{"data": []}`` in 0.11-0.26s.

        It is **non-mutating**. Nothing here places, cancels or amends anything.

        **Never raises.** A reading has to be produced on every call, because
        the cached reading is what the halt is computed from and a call that
        raised would leave the previous -- possibly healthy -- one standing,
        which is the dead-venue-reads-alive failure this whole feature exists
        to prevent. A failure is therefore a ``VenueHealth(connected=False)``
        with the exception in ``detail``.

        **Called by the trading loop, once per cycle, and never from a request
        thread.** ``_serve`` runs the server and the loop in separate threads
        sharing only the dashboard state; a venue call per dashboard refresh
        would put a network round trip on the critical path of a 60-second
        cycle, and the page polls every five seconds.

        ``balance`` carries the **venue's own** cash, refreshed at most every
        :data:`_BALANCE_REFRESH_S` and never on the order path. It is for the
        panel alone: the account holds $1,000,000 against a $1,000 mandate, so
        a figure that crossed into a risk rule would size a position at
        $250,000 instead of $233. A balance that cannot be read stays ``None``,
        which the panel renders as "not reported" rather than as $0 -- the
        absent-bid-size mistake, against the one number that must never be
        confused with the mandate.
        """
        started = self._monotonic()
        try:
            self._body(self._api().list_order_open(self._account_id))
        except Exception as exc:
            return self._note_health(False, f"{type(exc).__name__}: {exc}")
        # After the verdict is decided, never before it: a balance that will
        # not load is not a venue that is down.
        self._refresh_balance()
        return self._note_health(
            True, f"list_order_open answered in "
                  f"{self._monotonic() - started:.2f}s")

    def _note_health(self, connected: bool, detail: str) -> VenueHealth:
        """Record what was just observed. One writer per observation.

        The detail is clipped to what a panel row can hold. It is clipped with
        an ellipsis rather than cut mid-token, because the live failure string
        is an SDK exception wrapping a urllib3 message wrapping a socket error
        and a hard cut lands in the middle of a hostname -- which reads as a
        mangled answer rather than as a long one.
        """
        if len(detail) > _HEALTH_DETAIL_CHARS:
            detail = detail[:_HEALTH_DETAIL_CHARS - 1].rstrip() + "\u2026"
        reading = VenueHealth(connected=connected, detail=detail,
                              checked_at=self.now(),
                              balance=self._balance,
                              account=self._account_id)
        self._last_health = reading
        if not connected:
            log.error("webull is not answering: %s", detail)
        return reading

    # ------------------------------------------------------------- reconcile
    def reconcile(self) -> list[PlacedOrder]:
        """Ask the venue what exists. Raises when it cannot be asked.

        Gates the whole trading path once per process (``engine.py:281-290``),
        and the supervisor clears the flag on every restart. The engine sets
        ``reconciled = True`` only when this returns, so a failure **must** be an
        exception: returning an empty list on a network error would declare the
        venue empty and open the desk on no evidence, permanently.

        ``list_order_open`` plus ``list_order_history``, and not
        ``list_order_executions``: that endpoint answered HTTP 404 on the US
        endpoint on 2026-09-14, and the SDK's own docstring says it is "currently
        supported only for Webull HK". A call that is known to fail is not
        diligence.
        """
        api = self._api()
        rows: list[Mapping[str, Any]] = []
        try:
            rows.extend(self._order_rows(
                self._body(api.list_order_open(self._account_id))))
        except Exception as exc:
            # Evidence, taken on the way past. A reconcile that cannot read the
            # venue's open orders is the same round trip `health` makes, and
            # letting it raise without recording what it saw would leave the
            # halt deciding on a reading older than the failure it is about.
            self._note_health(False, f"reconcile: {type(exc).__name__}: {exc}")
            raise BrokerError(
                f"webull: the venue's open orders could not be read: "
                f"{type(exc).__name__}: {exc}") from exc
        self._note_health(True, "reconcile read the venue's open orders")
        if self._cycle_budget_s >= RECONCILE_HISTORY_BUDGET_S:
            try:
                rows.extend(self._order_rows(
                    self._body(api.list_order_history(self._account_id))))
            except Exception as exc:
                # History is context, not the gate. Open orders are what decide
                # whether something is working right now, and those were read.
                log.warning("webull order history unreadable during reconcile: "
                            "%s: %s", type(exc).__name__, exc)
        else:
            # Said out loud. This is the call a *filled* order appears in, so a
            # cycle that skips it is a cycle in which discovery cannot find one
            # -- which is a gap worth a log line rather than a silent shortcut.
            log.warning("webull reconcile skipped order history: %.1fs of cycle "
                        "budget left against %.1fs needed; a fill this process "
                        "did not submit will not be found on this cycle",
                        self._cycle_budget_s, RECONCILE_HISTORY_BUDGET_S)

        out: list[PlacedOrder] = []
        seen: set[str] = set()
        for row in rows:
            coid = _text(row, ("client_order_id", "clientOrderId"))
            if coid is None or coid in seen:
                continue
            seen.add(coid)
            mine = self._orders.get(coid)
            if mine is not None:
                out.append(self._placed_from_row(
                    row, mine.intent, mine.idempotency_key, coid,
                    mine.submitted_at))
                continue
            described = self._describe_foreign(row, coid)
            if described is not None:
                out.append(described)
        if self._unsettled:
            log.error("webull: %d order(s) from this session were never "
                      "settled and are not in the book: %s",
                      len(self._unsettled), ", ".join(sorted(self._unsettled)))
        log.info("webull reconcile: the venue reports %d order(s)", len(out))
        return out

    @staticmethod
    def _body(resp: Any) -> Any:
        status_code = getattr(resp, "status_code", None)
        if status_code is not None and int(status_code) != 200:
            raise BrokerError(f"webull: HTTP {status_code}")
        return resp.json()

    def _describe_foreign(self, row: Mapping[str, Any],
                          coid: str) -> PlacedOrder | None:
        """An order this process did not place, described without inventing a book.

        It is real and the venue is authoritative about it, so it has to be
        reportable -- after a restart it is the only evidence that a previous
        process left something working. But a :class:`PlacedOrder` carries an
        :class:`OrderIntent`, an intent carries legs, and a leg carries an
        :class:`OptionQuote`; the venue sends a contract, not a book.

        So the contract is real and **every price field is NaN**, which
        ``OptionQuote`` already defines as unreadable: ``mid`` and ``spread``
        both return ``None`` rather than a number, and the size fields are
        ``None`` because unknown size is not zero. Nothing downstream can price
        off it by accident, and nothing had to be made up to say what exists.

        The idempotency key is prefixed so it can never collide with an engine
        key -- those look like ``entry|2026-09-14|...#0``.

        **The order must never be handed to ``Portfolio.apply_order``. Its
        fills may be, and are.** The distinction is the whole of venue fill
        discovery. What is invented on this path is the *intent*: the limit
        price falls back to a cent and the quantity to one, purely so the
        dataclass can be built. What comes off the venue's own row is the
        contract, the filled quantity, the average price and the fill time, and
        those are measurements. ``PlacedOrder.discovered`` says which kind of
        order this is, so ``Engine._book_discovered`` books the fills through
        the ordinary ``apply_fill`` path while nothing ever prices off the
        placeholder around them.

        One number is genuinely missing and is not invented here:
        ``spread_at_fill`` is ``None``, because ``leg.quote.spread`` is ``None``
        on a NaN quote. The engine estimates it from the live chain and labels
        it ``Fill.spread_estimated``; it is never stamped in this file, where
        there is nothing to stamp it from.
        """
        legs = self._legs_from_row(row)
        if not legs:
            log.warning("webull reports order %s in a shape this adapter cannot "
                        "read; it is counted as existing but not described", coid)
            return None
        limit = _number(row, ("limit_price", "limitPrice", "price")) or 0.01
        quantity = _number(row, ("quantity", "total_quantity", "qty")) or 1
        intent = OrderIntent(
            legs=legs,
            quantity=max(1, int(quantity)),
            limit_price=float(limit),
            submitted_at=self.now(),
            meta={"reconciled": True, "client_order_id": coid},
        )
        described = self._placed_from_row(
            row, intent, f"webull-reconciled:{coid}", coid, self.now())
        # Marked structurally rather than sniffed out of the key's prefix by a
        # caller. The engine derives a discovered fill's book key differently
        # from a submitted one, and a mistake in that derivation is a
        # double-counted position.
        return replace(described, discovered=True)

    def _legs_from_row(self, row: Mapping[str, Any]) -> list[Leg]:
        raw = row.get("legs")
        if not isinstance(raw, list):
            return []
        legs: list[Leg] = []
        for item in raw:
            if not isinstance(item, Mapping):
                return []
            symbol = _text(item, ("symbol", "ticker"))
            strike = _number(item, ("strike_price", "strikePrice"))
            expiry_raw = _text(item, ("option_expire_date", "optionExpireDate"))
            option_type = (_text(item, ("option_type", "optionType")) or "").upper()
            side = (_text(item, ("side",)) or "").upper()
            if not (symbol and strike and expiry_raw and option_type in ("CALL", "PUT")):
                return []
            try:
                expiry = dt.date.fromisoformat(expiry_raw)
            except ValueError:
                return []
            right = "C" if option_type == "CALL" else "P"
            try:
                # The canonical spelling, which is the chain's. It was the
                # padded one here, so a discovered fill named a contract that
                # was a different string from the one `Portfolio.positions` is
                # keyed on -- and a discovered sell of a position the book holds
                # would have been refused as "a sell with no position open".
                occ = occ_symbol(symbol, expiry, right, float(strike))
            except ValueError:
                return []
            legs.append(Leg(
                quote=OptionQuote(
                    occ_symbol=occ, root=symbol, expiry=expiry, right=right,
                    strike=float(strike),
                    bid=float("nan"), ask=float("nan"),
                    bid_size=None, ask_size=None,
                    last=float("nan"), volume=float("nan"),
                    open_interest=float("nan"), iv=float("nan"),
                    delta=float("nan"), gamma=float("nan"),
                    theta=float("nan"), vega=float("nan"),
                    volume_known=False, open_interest_known=False,
                ),
                side=Side.SELL if side == "SELL" else Side.BUY,
                ratio=max(1, int(_number(item, ("quantity", "qty")) or 1)),
            ))
        return legs

    # ----------------------------------------------------------------- utils
    def _record(self, order: PlacedOrder) -> None:
        self._orders[order.order_id] = order
        self._by_key[order.idempotency_key] = order.order_id
        self._unsettled.discard(order.order_id)
