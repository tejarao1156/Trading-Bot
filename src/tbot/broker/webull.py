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
:attr:`_unsettled` and refused a second placement **until the venue resolves
it**. That last clause used to read "for the rest of the session", and it was
literally true: nothing in this file could ever take an id out of the register,
so ``reconcile`` logged the same ERROR once a minute for the rest of the day
about an order the venue had already cancelled, and the decision it belonged to
could not be re-proposed. :meth:`WebullBroker._settle_unsettled` is what closes
that: every reconcile already reads the open book and the order history, and it
now checks them against the register instead of only shouting about it.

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

--------------------------------------------------------------------------
The standing sell
--------------------------------------------------------------------------

:meth:`WebullBroker.protect`, :meth:`~WebullBroker.reprice_protection`,
:meth:`~WebullBroker.release_protection` and
:meth:`~WebullBroker.protection_state` place and maintain **one venue-resident
protective sell per open position**, so a position still closes when this
machine does not. Every exit in ``tbot.risk.exits`` is a rule this process
evaluates in memory once a cycle; today nothing at all closes a position if the
process stops.

They are the one part of this file that is *not* shaped like :meth:`submit`, and
the header above that section says which four of its properties are deliberately
inverted. The short version: ``submit`` exists to leave nothing working at the
venue, and this exists to leave exactly one thing working.

**None of them is on the** :class:`~tbot.broker.base.Broker` **ABC**, on the
precedent :class:`~tbot.broker.base.VenueHealth` sets: a broker with them is on
the far side of a socket, and a broker without them *is this process*. A
protective order inside ``SimulatedBroker`` would not survive this process dying
and must not pretend to, so the simulator, the Strategy Lab and every backtest
are untouched and the engine duck-types ``hasattr(broker, "protect")``.

Everything ships behind ``config.DEFAULTS["protective_orders_enabled"]``, which
is ``False``, and every method is a no-op returning
:attr:`~tbot.broker.base.ProtectionState.NONE` while it is off -- no request of
any kind, not a cheaper one.

What is not done, and what this docstring once got wrong, stated rather than
papered over:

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
* **Orders have been placed through this adapter, and this paragraph said
  they had not.** It read "No order has ever been placed" after six TSLA calls
  were bought here on 2026-09-21 (``app.py``), after three ``STOP_LOSS_LIMIT``
  standing sells rested at the venue that evening, and after FILLED and
  CANCELLED rows were read back on 2026-09-22
  (``tests/test_unsettled_ghost_clears.py``). The row shape is now measured,
  not assumed: ``tests/test_the_venue_nests_the_order_one_level_below_the_row.py``
  holds the venue's own bytes, and the first reading of them found every reader
  looking one level too high. What is still read through alias lists is
  anything no captured row has shown, and a status word or fill field outside
  them is treated as non-terminal and unfilled -- never as a fill.
* **The caller landed, and this paragraph used to say it had not.** It read
  "nothing calls the standing sell yet" long after ``Engine._place_protection``
  (``engine.py:2410``) began calling :meth:`protect`, from two sites in
  ``tick``. A stale comment asserting a feature is inert is worse than no
  comment: it invites an operator to flip the config believing nothing will
  happen. Armed on 2026-09-18 at the operator's request, with the book flat.

  What arming actually does: a DAY stop-limit rests at the venue for each open
  position, priced off ``-stop_fraction`` of ``max(entry, mark)`` -- the same
  50% ``should_exit`` cuts at, so the venue-resident order and the in-process
  rule are one policy expressed twice. The reference RATCHETS and never falls,
  so a position that has run has its stop pulled up behind it.

  No order had been placed through this adapter when it was armed. The live
  standing sells of 2026-09-21 are what closed that, and they are also what
  showed ``protection_from_rows`` answering ``UNKNOWN`` for orders that were
  resting -- the measurement mattered.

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
import os
import re
import time
from collections import OrderedDict
from collections.abc import Callable, Iterable, Mapping
from collections.abc import Set as AbstractSet
from dataclasses import dataclass, replace
from decimal import Decimal
from typing import Any

from tbot.broker.base import (
    Broker,
    BrokerError,
    Fill,
    OrderStatus,
    PlacedOrder,
    Protection,
    ProtectionState,
    VenueHealth,
    order_records,
    protection_from_rows,
    protective_client_order_id,
    resting_sell_on,
)
from tbot.broker.fees import SCHEDULES, schedule_for
from tbot.compute.repricer import round_to_tick
from tbot.compute.timeto import market_date
from tbot.data.chain import OptionQuote, occ_symbol, parse_occ_symbol
from tbot.market_calendar import ET, is_trading_day, session_for
from tbot.risk.order import Leg, OrderIntent, OrderType, Side

__all__ = [
    "ACCOUNT_FIGURES_MAX_AGE_S",
    "CLEAR_ABSENT_UNSETTLED_ENV",
    "LEGACY_TRADING_ENV_NAMES",
    "LIVE_ACCOUNT_ID_ENV",
    "LIVE_APP_KEY_ENV",
    "LIVE_APP_SECRET_ENV",
    "LIVE_ENDPOINT",
    "LIVE_ENDPOINTS",
    "LIVE_PROTECTIVE_VENUE_BUDGET_LIMIT",
    "LIVE_PROTECTIVE_VENUE_BUDGET_WINDOW_S",
    "LIVE_VENUE_LABEL",
    "MAX_BOOK_PAGES",
    "PAPER_ACCOUNT_ID_ENV",
    "PAPER_APP_KEY_ENV",
    "PAPER_APP_SECRET_ENV",
    "PAPER_ENDPOINTS",
    "PAPER_ENDPOINT_ENV",
    "PAPER_REGION_ENV",
    "PROTECTIVE_ORDERS_KEY",
    "PROTECTIVE_ORDER_TYPE",
    "PROTECTIVE_REFUSAL_COOLDOWN_S",
    "PROTECTIVE_TIME_IN_FORCE",
    "PROTECTIVE_VENUE_BUDGET_LIMIT_60S",
    "UNSETTLED_ABSENT_CONFIRMATIONS",
    "UNSETTLED_REPEAT_EVERY",
    "VENUE",
    "WEBULL_SESSION_SCOPED_PROTECTIVE_COID_KEY",
    "WEBULL_TRUE_LEG_QUANTITY_KEY",
    "AccountFigures",
    "WebullBroker",
    "clear_absent_unsettled_armed",
    "client_order_id",
    "legacy_trading_env_names_present",
    "protective_orders_armed",
    "webull_armed",
    "webull_credentials",
    "webull_live_credentials",
    "webull_session_scoped_protective_coid_enabled",
    "webull_true_leg_quantity_enabled",
]

log = logging.getLogger(__name__)

VENUE = "webull"

DEFAULT_ENDPOINT = "api.sandbox.webull.com"
DEFAULT_REGION = "us"

PAPER_ENDPOINTS = frozenset({DEFAULT_ENDPOINT})
"""The only hosts this adapter will send an order to. Paper, and nothing else.

``webull_armed`` is read before ``load_dotenv`` so that no file can point this
system at a real market -- and ``WEBULL_ENDPOINT`` was read after it, off the
merged environment, and passed to ``add_endpoint`` unchecked. One line in
``.env`` moved a host-armed paper bot onto ``api.webull.com``; the registry row
says ``real_money=False``, so ``TBOT_ALLOW_REAL_MONEY`` was never asked either.
A real-money host belongs here only by a reviewed change to this line, never by
a file.
"""

LIVE_ENDPOINT = "api.webull.com"
LIVE_ENDPOINTS = frozenset({LIVE_ENDPOINT})
"""The one host the live row may send an order to. **Reviewed separately from**
:data:`PAPER_ENDPOINTS` (design RM-E, row I24), and the two sets must stay
disjoint: a host in both is a paper adapter that can trade real money.

**UNVERIFIED as the production trading host** (design section 8). It is
documented only in docstrings (the market-data reader, ``registry.py``), and
the read-only production probe of design section 6.3 is what confirms it. It is
the same host the market-data reader uses, which is why the data reader holds no
``TradeClient`` and no account id.

Nothing constructs an adapter on this set except the live registry row (RM-D),
which is not built yet. The default for ``WebullBroker(allowed_endpoints=...)``
is :data:`PAPER_ENDPOINTS`, so a host that is only in this set is refused
unless the caller names this set, and the caller may name only this set or the
paper one -- never a union, never a third host.
"""

LIVE_VENUE_LABEL = "webull-live"
"""The fill-venue label of the live row (design section 2.3). Provenance never
blends: real-money fills are recorded under this label and the paper adapter
records ``webull``. Spelled the same as ``tbot.money.DEFAULT_LIVE_VENUE``, which
cannot import this package; a test pins the two together.
"""

_EARLIEST_FEE_DATE = min(s.effective_from for s in SCHEDULES)
"""The first day any fee schedule this system holds is in force.

A fill time before it cannot be priced -- ``schedule_for`` raises -- so
``_filled_at`` treats one as unreadable rather than letting it through.
"""

_LATEST_PLAUSIBLE_FILL_DATE = dt.date(2100, 1, 1)
"""The far side of the sanity window ``_filled_at`` will accept a fill in.

Symmetric with ``_EARLIEST_FEE_DATE``, and deliberately absolute rather than
measured against "now": nothing that reads this file's own clock is fed into
this comparison, because the caller's own reference timestamp is not
reliably current. It exists for one failure mode -- ``_filled_at``'s only
seconds-vs-milliseconds test is ``epoch > 1e11``, and a raw epoch between
1e10 and 1e11 fails it the dangerous way: read as *seconds* it lands around
the year 2286, past ``_EARLIEST_FEE_DATE`` and so uncaught by that guard
either. 2100 is chosen wide enough that it will not need revisiting for this
bot's operating lifetime and narrow enough that it rejects every value this
mistake can produce by a margin of well over a century.
"""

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

TIMING_KEPT = 256
"""How many orders' timing (:meth:`WebullBroker.order_timing`) the adapter keeps in memory, newest
last. The ledger row, written when the order is recorded, is the durable copy; this only has to last
from the end of ``submit`` to the engine's ``on_order`` call, and across a later settle (PAPER-3)."""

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

MAX_BOOK_PAGES = 5
"""How many pages of one book read are followed before the read is refused.

``list_order_open`` and ``list_order_history`` are paginated: the SDK says the
``pagination_key`` is "not returned on the last page"
(``trade/v3/order_operation_v3.py``). One call each read page one and called it
the whole book, so a resting sell on page two read as absent -- the answer that
licenses a second sell -- and a fill there was never discovered.

**The spelling of the key in the body is the SDK's parameter name, not a
measured byte.** No live answer has yet had a second page; one page has held 71
rows. A body without the key is read exactly as before, in one call, so a wrong
guess costs nothing the old reader did not already lose.

Five, and past it the read is **unreadable**, not short: a book whose sixth page
was never seen is not a book with nothing on its sixth page. Each page is a
round trip against a cycle whose budget this module already rations, and an
account of this size has never had more than a handful of open orders.

**Unreadable does not mean the pages already read are thrown away.**
:meth:`WebullBroker._read_book` raises :class:`_BookOverrun`, carrying the rows
of every page it did follow, and the two callers use that on purpose
differently. The open-book read (``reconcile``, ``_read_open_rows``) still
answers as fully unreadable -- ``resting_sell_on_contract`` needs a *complete*
book to say a contract has no standing sell, and a partial one that happens to
be missing the one page with the order on it is exactly the gap that licenses a
second sell. The history read is discovery, not a gate: a fill on page one is a
fill whether or not page six was ever reached, so ``reconcile`` keeps the rows
`_BookOverrun` carries and only sets ``history_ok`` to ``False`` -- which is
already the code for "do not treat silence as absence" that a skipped or failed
history read produces. Found by review of REST-1 (BLIND-RUN-REST survivor 4,
recheck): the first cut of this fix raised past the cap on both reads and threw
every row away, including page one, which regressed a live account whose
history was proven still growing on 2026-09-22/23 -- strictly worse than the
one-page read it replaced.

``start_time`` is **not** passed to ``list_order_history``, although an
unsettled order older than the venue's default window would be missed without
it. Its format (``yyyy-MM-dd'T'HH:mm:ss.SSSZ`` per the SDK) has never been sent
to this venue, and a wrong one is an HTTP 417 on every cycle -- a history read
that never succeeds, which is strictly worse than the gap it would close.
"""


class _BookOverrun(BrokerError):
    """A book read stopped at :data:`MAX_BOOK_PAGES`, carrying what it read.

    Not a plain :class:`BrokerError`: a caller for whom the pages already
    followed are still worth something (history, which is discovery, not a
    gate) needs them back. A caller for whom nothing short of the whole book
    will do (the open book, which proves absence) can still treat this like
    any other unreadable result -- it *is* one, via inheritance.
    """

    def __init__(self, message: str, rows: list[Mapping[str, Any]]) -> None:
        super().__init__(message)
        self.rows = rows


UNSETTLED_ABSENT_CONFIRMATIONS = 3
"""How many conclusive reads in a row before an unsettled id is declared gone.

An id enters :attr:`WebullBroker._unsettled` when the place, the poll *and* the
cancel all failed, and until 2026-09-22 nothing could ever take one out again.
This is the count that lets one out, and it is deliberately hard to satisfy.

A **conclusive** read is one cycle in which ``list_order_open`` *and*
``list_order_history`` both answered and neither mentioned the id -- under the
client-order-id fields this adapter reads, and under any other field name too
(:func:`_mentions`). Either endpoint alone is not evidence, and the live case
proves it: ``ccb1f0c88676e11d445d341b92fdddd7`` was absent from the open book
all morning on 2026-09-22 because it had been **cancelled**, and
``get_order_detail`` answered HTTP 200 CANCELLED for it throughout. An
open-book-only reading would have declared a settled order missing.

Three of those, at one reconcile a cycle, is about three minutes of the venue
saying nothing on two independent endpoints. The asymmetry is deliberate and it
points away from money: declaring a *live* order dead makes the desk place a
duplicate, which is strictly worse than the stale alarm this resolves. A venue
that is briefly unreachable resets the count to zero rather than advancing it --
unknown is not absent.
"""

UNSETTLED_REPEAT_EVERY = 10
"""Reconciles between repeats of an unresolved order's reminder.

The line this replaces was an ERROR on **every** reconcile, which is once a
cycle, which is once a minute, for ever: 72 identical ERROR lines for one
cancelled order between 11:04 and 12:16 on 2026-09-22, and 176 across the three
ids that have ever been in the register. An ERROR that repeats every 60 seconds
is how 56,669 warnings came to go unread in this repository. Severity that cries
wolf is a defect in its own right, so the first sighting keeps its ERROR --
``submit`` logs it at the moment it happens, which is the moment it matters --
and what follows is a periodic WARNING.

Ten reconciles is about ten minutes: often enough that an operator scrolling a
session's log cannot miss it, rare enough that it does not train anyone to skip
the word ERROR.
"""

CLEAR_ABSENT_UNSETTLED_ENV = "TBOT_WEBULL_CLEAR_ABSENT_UNSETTLED"
"""The one switch this feature has, and it arms only the speculative half.

Two halves, and they carry different risk, so only one of them is switched.

**Settling against the venue's own terminal record is not switched and ships
on.** When ``list_order_open`` or ``list_order_history`` returns the order and
that row says FILLED, CANCELLED, REJECTED or EXPIRED, the venue has answered the
question the register exists to hold open. Believing it is this repository's
standing rule -- "reconcile with the venue before any new decision; the venue is
authoritative about what exists" -- and it cannot produce a duplicate, because
the settled order is written through :meth:`WebullBroker._recover`, which files
the decision in ``_recovered``; a later ``submit`` under the same idempotency
key therefore goes to :meth:`WebullBroker._recovered_answer` rather than placing
anything. It is a guard against a fake state, not a new capability, so it is a
safety default.

The switch is published where the count is. ``_note_health`` appends
``(clearing armed)`` or ``(clearing off)`` beside the register count, so
``/api/webull`` and the venue panel say whether an edit to the plist reached the
process -- a read path before a write path, and the failure it guards against is
the one that dropped ``TBOT_ALLOW_WEBULL`` on 2026-09-21.

**Declaring an order the venue never mentions DEAD is switched, and ships off.**
That one is an inference from silence. If it is wrong the adapter forgets a real
working order and the desk places a duplicate -- strictly worse than the alarm
it cures. So it arrives disarmed, as the PRD requires of a new capability, and
arming or rolling it back is an environment change rather than a code change.

Read off ``os.environ`` at the point of use. Unlike :func:`webull_armed` this
one may come from ``.env``: it is not a switch that points this system at a
market -- the venue is already armed by the time it is consulted -- so it is an
ordinary setting rather than a host action.
"""


def clear_absent_unsettled_armed(env: Mapping[str, str]) -> bool:
    """Is the operator asking for absent orders to be declared dead?

    Absent means off, and off means the register keeps the id and keeps saying
    so. Truthiness follows :func:`webull_armed` exactly, so there is one
    spelling of "on" in this system.
    """
    return env.get(CLEAR_ABSENT_UNSETTLED_ENV, "").strip().lower() in (
        "1", "true", "yes")


RECONCILED_KEY_PREFIX = "webull-reconciled"
"""The idempotency key an order carries when the *venue* is what found it.

One spelling, in one place, because two producers of this string is how the key
a fill is booked under comes to change mid-flight. It is prefixed so it can
never collide with an engine key -- those look like ``entry|2026-09-22|...#0``
-- and ``Engine._fill_key_base`` only ever sees it on an order marked
``discovered``, which is the flag that sends it through the ledger join.
"""


def _strike_text(strike: float) -> str:
    """A strike as the venue's ``strike_price``: every digit, no exponent.

    Not ``f"{strike:g}"``, which keeps six significant digits and sent 1037.125
    as ``"1037.12"`` -- past a round-trip guard that checks the parsed float,
    not this string. ``str`` of a float is its shortest exact repr, and an OCC
    strike is whole thousandths, so nothing here rounds. 360.0 is still
    ``"360"`` and 2.5 still ``"2.5"``, the shapes the venue has accepted.
    """
    return format(Decimal(str(strike)).normalize(), "f")


def _reconciled_key(coid: str) -> str:
    """The venue-anchored key for a client order id."""
    return f"{RECONCILED_KEY_PREFIX}:{coid}"


@dataclass
class _Unsettled:
    """What this process remembers about an order whose fate it never learned.

    ``_unsettled`` itself stays a ``set[str]`` of client order ids, because that
    is what :meth:`WebullBroker.submit` consults and what
    ``tests/test_protective_adapter.py`` asserts the protective path leaves
    untouched. This carries what is needed to *resolve* one, and every field
    exists because something below reads it.

    ``intent`` and ``idempotency_key`` are the engine's own, captured at the
    moment the order was lost, and they are what makes a settlement a real order
    rather than a stranger's. Without them the venue's row can only be read
    through :meth:`WebullBroker._describe_foreign`, whose intent is a
    placeholder with a one-cent limit and NaN quotes -- so a partial fill
    recovered that way carries no ``spread_at_fill`` and the engine has to
    estimate the friction it crossed. With them the fill is priced against the
    book the decision was actually made against, which is the only spread that
    describes it.

    ``submitted_at`` is the stamp the order was placed under, kept so a
    recovered fill is dated by the decision rather than by the cycle that found
    it.
    """

    intent: OrderIntent | None
    idempotency_key: str | None
    submitted_at: dt.datetime
    reconciles: int = 0
    """How many reconciles have looked at this id. Drives the periodic line."""

    absences: int = 0
    """Consecutive conclusive reads in which the venue did not mention it.

    Reset to zero by anything short of conclusive -- a failed or skipped history
    read, a row that names the id under a field this adapter cannot parse, or
    the venue reporting the order at all. Counting up on an inconclusive cycle
    is how an unreachable venue would come to look like an absent order.
    """


_HEALTH_DETAIL_CHARS = 180
"""How much of a liveness failure reaches the panel.

`VenueStatus.detail` is clipped to 200 by `app._venue_status` and rendered on
one line beside the chip, so anything past this is invisible anyway. 180 leaves
room for the prefix `reconcile: ` that the other writer adds.
"""

_BALANCE_REFRESH_S = 300.0
"""How stale the venue's own balance may be before it is asked for again.

Five minutes. It is display-only -- nothing decides on it -- and it moves only
when we trade, so asking every cycle would put a second network round trip on
the critical path before every tick to refresh a number no rule reads.
"""

ACCOUNT_FIGURES_MAX_AGE_S = 2 * _BALANCE_REFRESH_S
"""How old the venue's account figures may be before they count as unknown:
twice the refresh interval, 600 seconds (design section 4.3). A reading older
than this was not refreshed when it should have been, so it says nothing about
the account now."""

_BUYING_POWER_FIELDS: tuple[str, ...] = ("day_buying_power",)
"""The balance-body fields read as buying power. Only ``day_buying_power`` has
ever been observed (the sandbox, 2026-09-14). ``total_cash_balance`` is
deliberately **not** here: it is a display figure (the sandbox holds
$1,000,000 of it against a $1,000 mandate), not a statement of what may be
spent. Whether production reports settled or option buying power under another
name is UNVERIFIED (design section 8) and is what the read-only probe decides.
"""

_MAINTENANCE_EXCESS_FIELDS: tuple[str, ...] = ()
_ACCOUNT_TYPE_FIELDS: tuple[str, ...] = ()
"""Field names for the maintenance-excess figure and the account type. **Empty
on purpose:** no such field has been seen in any response (design section 8),
and a guessed name that happened to exist under another meaning would be
invented data. Empty means these two figures are unknown, always, and on the
live row an unknown figure is ``0.0``, so a margin account the venue cannot
describe never enters. The names are filled in by a reviewed change after the
read-only production probe reports them.
"""


@dataclass(frozen=True)
class AccountFigures:
    """What the venue said about the account, and what was not said.

    Every field arrives from the balance body :meth:`WebullBroker._refresh_balance`
    already fetches -- no request of its own. **These may reach a rule only
    through ``min()`` against the ledger's own figure, never as a basis for
    sizing** (design section 4.3): the sandbox reports $4,000,000 of buying
    power against a $1,000 mandate.

    ``buying_power`` and ``maintenance_excess`` carry the row's
    ``unknown_figure`` when the venue did not report them, or reported them too
    long ago: ``None`` on the sandbox row (the ledger figure alone decides,
    today's behaviour) and ``0.0`` on the live row ("unknown is not room").
    The ``*_known`` flags say which it was, so a refusal can state that the
    venue did not report the figure rather than that it reported zero.
    ``maintenance_excess`` may be negative: that is a real deficit and is
    carried as one.

    ``read_at`` is the wall-clock time the figures were fetched, or ``None``
    when no trustworthy reading exists (never read, last read failed, nothing
    reported, or stale).
    """

    buying_power: float | None
    maintenance_excess: float | None
    account_type: str | None
    buying_power_known: bool
    maintenance_excess_known: bool
    read_at: dt.datetime | None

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

_FINISHED = frozenset({OrderStatus.CANCELLED, OrderStatus.REJECTED,
                       OrderStatus.EXPIRED})
"""The terminal statuses other than FILLED, which has its own guard."""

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

PROTECTIVE_ORDER_TYPE = "STOP_LOSS_LIMIT"
"""The order type the standing sell is placed as, and why it is this one.

**Documented, never measured.** Webull's option order types are LIMIT,
STOP_LOSS and STOP_LOSS_LIMIT, with MARKET and TRAILING_STOP_LOSS unsupported on
options; whether *this* account accepts any of them is unverified, because no
order of any type has ever been placed through this adapter.

Not a STOP_LOSS, because this venue accepts no market order on an option at all,
and because an unbounded exit on a book whose options under $0.25 have a median
spread of 100% of mid is not a protective order, it is a donation.

The spelling is the enum's **name** rather than its description. The installed
SDK's ``trade/common/order_type.py`` declares ``STOP_LOSS_LIMIT = (4, "STOP LOSS
LIMIT")`` on an ``EasyEnum`` whose ``__str__`` returns ``self.name`` and whose
``from_string`` matches on ``item.name`` -- so the wire word is the underscored
one, and the spaced string is a human description, the way ``OrderTIF.DAY`` is
``(1, "order day")``. That enum is on the deprecated v1 path in any case; the v3
path this module uses is a dict passthrough that validates nothing, which is why
this is stated as evidence read out of the SDK rather than as a fact about the
endpoint.
"""

PROTECTIVE_TIME_IN_FORCE = "DAY"
"""A sell on an option can only be DAY here; GTC is buy-side only.

Documented, not measured, and it is also what this module would choose anyway:
``_order_payload`` already refuses GTC on every order, because a limit that
outlives the session is a position acted on by a decision nobody made today.

The consequence is stated rather than hidden: **the standing sell expires at the
close and has to be replaced the next morning.** It protects the session and the
hours after it that this process may not be running for; it does not protect an
overnight gap after the venue has cancelled it. Nothing in this repository can
fix that, and pretending otherwise would be the worse failure.
"""

PROTECTIVE_VENUE_BUDGET_LIMIT_60S = 30
"""Calls a single protective endpoint may make in a rolling 60 seconds.

The sandbox figure (F2: "Orders — Trading/Query", fetched from
``developer.webull.com/apis/docs/rate-limits.md``): 30 per endpoint per 60
seconds per app key, and a 429 rejects the request outright, with repeated
429s risking a temporary IP-level block. Production's own numbers are tighter
on the endpoints that matter here -- open orders and order detail are 2 calls
per 2 seconds -- which is exactly why this budget exists rather than a
comment: a burst of *optional* calls (a trail ratchet's own confirmation read)
must not be able to spend the room an *exit* needs on the same endpoint this
same minute. Sandbox is the default because sandbox is what this adapter talks
to; a production deployment passes its own tighter figure through
``protective_venue_budget_limit_60s``.
"""

LIVE_PROTECTIVE_VENUE_BUDGET_LIMIT = 2
LIVE_PROTECTIVE_VENUE_BUDGET_WINDOW_S = 2.0
"""The production request budget: **2 calls per 2 seconds** per endpoint, the
figure the paragraph above quotes for open orders and order detail.

Expressed as a limit and its own short window (``protective_venue_budget_limit_60s``
and ``protective_venue_budget_window_s``), not re-scaled into a 60-second count.
Scaled up it would be 60 a minute -- looser than the sandbox's 30 -- and would
allow exactly the two-second burst production rejects with a 429. **UNVERIFIED**
(design section 8): documented, not measured; the read-only probe confirms it.
The adapter applies it itself whenever it is built for the live host
(``allowed_endpoints=LIVE_ENDPOINTS``): the two budget keywords are ignored
there, so a live adapter cannot be given the sandbox's looser figure by
omission. For the paper set the keywords keep their sandbox defaults, so the
paper adapter is unchanged.
"""

_VENUE_BUDGET_OPTIONAL_THRESHOLD = 0.70
"""Share of an endpoint's rolling budget an optional call may still spend.

Once at or past this, an optional (non risk-reducing) call refuses itself
rather than being sent: "Optional calls (trail ratchets) are refused once an
endpoint is >= 70% used." A risk-reducing call -- a cancel, a quantity-down
replace, an exit's own confirmation -- never consults this at all.
"""


class _VenueBudget:
    """A rolling 60-second call count per venue endpoint, kept so an
    **optional** call can refuse itself before it spends the room a
    **risk-reducing** one will need this same minute.

    Named after the mistake it fixes: adding a genuine read-back confirmation
    to the trailing-stop ratchet (see :meth:`WebullBroker.reprice_protection`,
    ``confirm_by_detail``) means the ratchet now calls ``get_order_detail`` --
    the exact endpoint an exit's own release also has to read, to confirm a
    cancelled generation is truly gone (F13, DESIGN-exits-v2 §1.6). Production
    limits that endpoint to 2 calls per 2 seconds. A ratchet that spent that
    budget confirming a stop it was only ever going to *raise* would leave an
    exit unable to confirm the cancel it needs to release the lot -- the exit
    the position's actual money depends on, starved by an optimisation. Test:
    ``test_a_trail_ratchet_spent_the_budget_an_exit_needed``.

    Endpoints are named by the caller (``"detail"``, ``"replace"``, ...) and
    tracked independently, because the venue's own limits are per endpoint
    (F2): a ratchet's replace calls have nothing to do with an exit's cancel
    calls, and only the endpoints an optional and a risk-reducing caller
    actually share are worth this bookkeeping at all.

    The clock is injected (``monotonic``), never ``time.monotonic`` read
    directly, so a test can drive it without a real sixty seconds of wall
    time -- the same pattern :class:`WebullBroker` already uses for its own
    ``monotonic``.
    """

    def __init__(self, *, limit: int = PROTECTIVE_VENUE_BUDGET_LIMIT_60S,
                window_s: float = 60.0,
                monotonic: Callable[[], float] = time.monotonic) -> None:
        self._limit = max(int(limit), 0)
        self._window_s = float(window_s)
        self._monotonic = monotonic
        self._calls: dict[str, list[float]] = {}

    def _prune(self, endpoint: str) -> list[float]:
        now = self._monotonic()
        calls = [t for t in self._calls.get(endpoint, ())
                 if now - t < self._window_s]
        self._calls[endpoint] = calls
        return calls

    def used_fraction(self, endpoint: str) -> float:
        """How much of this endpoint's rolling budget is spent, 0.0 to 1.0+.

        ``0.0`` when the limit is not a positive number: a budget of zero
        cannot be "70% used" in any way that means anything, and reading it as
        always-exhausted would refuse every optional call for ever rather than
        the one cycle a real limit of zero would call for.
        """
        if self._limit <= 0:
            return 0.0
        return len(self._prune(endpoint)) / self._limit

    def remaining(self, endpoint: str) -> int:
        """Calls this endpoint's rolling window still has room for. Never negative.

        The counterpart of :meth:`used_fraction` in whole calls, for a caller that must know
        whether one more operation of a KNOWN worst-case size fits (the held-position watch's
        sale: ``WebullBroker.order_query_state``). Zero for a limit that is not a positive
        number, because a budget of zero has no room.
        """
        if self._limit <= 0:
            return 0
        return max(self._limit - len(self._prune(endpoint)), 0)

    def record(self, endpoint: str) -> None:
        """One more call against ``endpoint``, counted from now."""
        self._prune(endpoint).append(self._monotonic())

    def allow(self, endpoint: str, *, risk_reducing: bool) -> bool:
        """May a call against ``endpoint`` be made right now?

        ``True`` unconditionally for a risk-reducing call -- a cancel, a
        quantity-down replace, an exit's own confirmation -- because the venue
        is never asked to hold back the one kind of call that can only reduce
        what is at risk. ``True`` for an optional call only below
        :data:`_VENUE_BUDGET_OPTIONAL_THRESHOLD` of this endpoint's rolling
        budget, so a burst of ratchets backs off before it can starve
        something that actually needed the room.
        """
        if risk_reducing:
            return True
        return self.used_fraction(endpoint) < _VENUE_BUDGET_OPTIONAL_THRESHOLD


PROTECTIVE_REFUSAL_COOLDOWN_S = 600.0
"""How long a standing sell the venue explicitly refused is not sent again.

A place answered 200 with a rejection body -- ``{"error_code": ...}`` -- read as
UNKNOWN with its reason unrecorded; the next cycle's open book showed nothing
under the id, and ``protect`` sent again, once a minute, all session. Ten
minutes rather than the session, because a refusal can be transient -- a
session boundary, a throttle -- and a position must not lose its standing sell
for the day on one of those; the in-process exits cover it meanwhile. Keyed by
the protective client order id, so it is per position. Memory only: a restart
forgets it and the first attempt after it is sent, which is the direction that
keeps a position protected.
"""

PROTECTIVE_ORDERS_KEY = "protective_orders_enabled"
"""The one config key that arms any of this. Off in ``DEFAULTS``.

Spelled here as well as there because ``config.ENV_OVERRIDES`` auto-generates
``TBOT_PROTECTIVE_ORDERS_ENABLED`` from the ``DEFAULTS`` key, and a name outside
that pattern is silently nothing: the operator sets it, the value is coerced,
stored and handed to the system, and no part of the system ever looks at it.
"""

_STOP_ORDER_TYPES = frozenset({
    "STOP_LOSS", "STOP_LOSS_LIMIT", "TRAILING_STOP_LOSS",
})
"""Venue order types that make a row a resting protective sell rather than a bid.

Read back so a standing sell discovered in the open book is *recognisable*. After
a restart the protective order is at the venue and not in ``self._orders``, so
``reconcile`` describes it through ``_describe_foreign`` -- the path built for an
order somebody else placed. Described without its order type and its stop it is
indistinguishable from a stranger's sell against our own position, which is the
one thing a reader has to be able to tell apart.

``TRAILING_STOP_LOSS`` is in the list although this adapter never sends one: the
question the list answers is "is this row a stop", and a trailing stop somebody
else placed is still a stop.
"""

_ORDER_TYPE_FIELDS = ("order_type", "orderType")
_STOP_PRICE_FIELDS = ("stop_price", "stopPrice", "aux_price", "auxPrice")
"""Where a resting stop's trigger might be, in the venue's spelling.

Candidates, because the row a resting STOP_LOSS_LIMIT produces has never been
seen. ``stop_price`` leads because it is the SDK's own spelling on the one path
that builds the field explicitly rather than passing a dict through
(``trade/request/palce_order_request.py:62-63``, the typo is the SDK's), and it
is the name both v1 ``place_order`` and v1 ``replace_order`` document it under.
Deliberately the same list ``base._PROTECTION_STOP_FIELDS`` reads, and that
duplication is the one this file's own ``_TERMINAL_STATUS`` already carries --
``base`` may not import an adapter.
"""

_CLIENT_ID_FIELDS = ("client_order_id", "clientOrderId")

_STATUS_FIELDS = ("order_status", "status", "orderStatus")
_ORDER_ID_FIELDS = ("order_id", "orderId", "id")
_FILLED_QTY_FIELDS = ("filled_quantity", "filledQuantity", "filled_qty",
                      "total_filled_quantity", "cumulative_quantity")
_FILLED_PRICE_FIELDS = ("avg_filled_price", "avgFilledPrice", "average_price",
                        "avg_price", "filled_price", "avgPrice")
_FILLED_TIME_FIELDS = ("filled_time_at", "filled_time", "filledTime",
                       "updated_time", "update_time", "last_filled_time")
"""``filled_time_at`` first: the live row carries it as a zoned ISO stamp
(``"2026-09-21T18:21:47.276Z"``) beside ``filled_time`` in epoch milliseconds,
and a stamp that names its own zone is the one that cannot be misread."""

_BOOK_CONTAINERS = ("orders", "data", "items", "order_list")
"""The wrappers a v3 answer carries its rows in, as ``_order_rows`` reads them."""

_ERROR_FIELDS = ("error_code", "code", "msg", "message")
"""Where a 200 that is really a refusal says so. ``_read_response`` reads the
same four on the submit path."""


def _itemised_entry_value(entry: Any) -> float | None:
    """One itemised fee entry's amount, or ``None`` when it is not usable.

    Usable is a finite, **non-negative** number in ``actual_value``. ``None``
    for everything else: a value that is empty, absent, text, ``nan`` or
    ``inf``; an entry that is not an object at all; and a negative amount, which
    is a sign error or a credit and in neither case a charge the venue made.
    One definition for the booking reader and for the line that explains the
    booking, so they cannot disagree about what "unusable" means.
    """
    if not isinstance(entry, Mapping):
        return None
    value = _number(entry, ("actual_value",))
    if value is None or value < 0:
        return None
    return value


def _itemised_fees_of(rec: Mapping[str, Any]) -> tuple[list[Any], bool]:
    """One record's itemised entries, and whether its ``fees`` field is unreadable.

    ``(entries, False)`` for a list. ``([], False)`` when the record states no
    charge: absent, ``null``, an empty object or string, or a bare zero -- the
    live row sends ``"commission": {}`` for "nothing" and an empty ``fees`` is
    the same word, and a bare zero hides no charge. ``([], True)`` for anything
    else that is not a list (a non-empty object, a string, a non-zero number):
    the venue stated *something* in the slot and it is not a shape this book
    reads, so it is unreadable exactly as an entry is
    (FEE-ITEMISED-PARTIAL, ``test_a_fees_field_that_was_not_a_list_was_skipped_
    beside_a_readable_one_and_booked_as_the_venues_own_figure``). Skipped, as it
    used to be, a readable list in another record was booked as the order's
    whole fee. One definition for both readers.
    """
    fees = rec.get("fees")
    if isinstance(fees, list):
        return fees, False
    if not fees:
        return [], False
    return [], True


def _venue_itemised_total(row: Mapping[str, Any]) -> float | None:
    """The sum of every itemised entry the row states, **unchecked**, or ``None``.

    The raw half of :func:`_venue_itemised_fee`, kept apart only so the booking's
    log line can tell "the row itemised nothing" from "the row itemised entries
    that do not add up to a number". Each entry is finite (:func:`_number`
    refuses the rest), but a *sum* of finite entries is not necessarily finite:
    two entries of ``"1e308"`` add to ``inf``. Nothing books this figure
    directly -- go through :func:`_venue_itemised_fee`.

    **``None`` when ANY entry is unusable** (FEE-ITEMISED-PARTIAL): unreadable,
    not an object, or negative (:func:`_itemised_entry_value`), or when a
    record's ``fees`` is present but not a list (:func:`_itemised_fees_of`).
    This used to skip the unreadable ones and add the negative ones, and the
    remainder was booked ``venue_recorded`` as though it were the venue's whole
    figure -- a partial sum, or one a sign error had dragged below zero,
    labelled as measured:
    ``test_an_itemised_fee_with_an_unreadable_or_negative_entry_was_booked_as_
    the_venues_own_figure``. An itemisation that cannot be read in full is
    unknown, and unknown is never labelled as the venue's. It is the same rule
    :func:`_venue_reported_fees` has always applied to the figure it only logs,
    so the book and its note now read one row one way.
    """
    total = 0.0
    stated = False
    for rec in order_records(row):
        entries, unreadable = _itemised_fees_of(rec)
        if unreadable:
            return None
        for entry in entries:
            value = _itemised_entry_value(entry)
            if value is None:
                return None
            total += value
            stated = True
    return total if stated else None


def _venue_itemised_entries_refused(row: Mapping[str, Any]) -> bool:
    """Did the row itemise something the book could not use?

    The booking line's other question. ``_venue_itemised_total`` answers
    ``None`` both for "the row itemised nothing" and for "an entry was
    unreadable or negative", and a line that calls the second one "itemised
    none" is false. Reads exactly what it reads, through the same
    :func:`_itemised_fees_of` and :func:`_itemised_entry_value`.
    """
    for rec in order_records(row):
        entries, unreadable = _itemised_fees_of(rec)
        if unreadable or any(_itemised_entry_value(e) is None for e in entries):
            return True
    return False


def _venue_itemised_readable_part(row: Mapping[str, Any]) -> float | None:
    """The sum of the charges the venue DID state in a row it half-itemised.

    Every finite, non-negative ``actual_value`` of every entry of every list,
    summed in the order the venue states them, or ``None`` when there is none or
    their sum is not finite. It is a **floor**, never a figure: the booking is
    ``max(schedule fee, this + commission x contracts)``, labelled ``modelled``,
    because part of the order's fee (the unreadable entries) is still unknown
    and is neither booked as zero nor presented as recorded
    (FEE-ITEMISED-PARTIAL, lead's decision). Only ever asked of a row
    :func:`_venue_itemised_entries_refused` has refused: a fully readable row is
    the venue's own figure and is booked as such.
    """
    total = 0.0
    stated = False
    for rec in order_records(row):
        entries, _ = _itemised_fees_of(rec)
        for entry in entries:
            value = _itemised_entry_value(entry)
            if value is not None:
                total += value
                stated = True
    if not stated or not math.isfinite(total):
        return None
    return total


def _venue_itemised_fee(row: Mapping[str, Any]) -> float | None:
    """The venue's own per-order fee, summed from the shape it actually sends.

    **Measured, not guessed** -- this replaced a guessed tuple of flat field
    names (``_VENUE_FEE_FIELDS``: ``"fee"``, ``"fees"``, ``"transaction_fee"``,
    ...) that was never checked against a real row and, on the one shape the
    venue is known to send, silently found nothing and fell back to the model
    on every live fill: ``test_the_fee_reader_was_proven_only_on_a_shape_the_
    venue_never_sends``.

    Webull states fees one level below the order, the same nesting
    :func:`order_records` already exists to read (CLAUDE.md's own lesson,
    "the development fixture was good data, so every test passed while the
    live path was unusable")::

        orders[i].fees = [{"type": "REGULATORY_FEE", "actual_value": "0.02"},
                          {"type": "CLEARING_FEE", "actual_value": "0.03"}]

    -- measured read-only on the live paper account, 2026-09-21
    (``LIVE_FILLED_BUY`` in
    ``tests/test_the_venue_nests_the_order_one_level_below_the_row.py``).

    Summed over ``rec["fees"]`` for **every** record :func:`order_records`
    yields, not just the first that carries one: a combo can hold more than
    one order record, and the venue's own fee is additive across them.

    An empty (or absent) ``fees`` list -- the row is unfilled, or the venue
    states no fee for it -- contributes nothing and is not read as a stated
    $0.00: only a record that actually itemises an entry counts as "the venue
    answered", so this returns ``None`` (fall back to the model, labelled)
    unless at least one entry was read. A stated entry of literal ``"0"`` is
    still a measurement and is kept, exactly as :func:`_deep_number` keeps a
    literal ``filled_quantity`` of ``"0"``.

    **A total that is not finite is not a fee (EXV-4a-FOLLOW-2).** Each entry is
    refused when it is not finite, but two entries of ``"1e308"`` are each
    finite and sum to ``inf``, which was booked as the order's fee,
    ``venue_recorded``. The sum is checked too: a figure that is not a number
    is unknown, and unknown falls back to the model, labelled -- never to a
    number made from it.

    **An itemisation with an unusable entry is not a fee either
    (FEE-ITEMISED-PARTIAL).** One entry that is unreadable, not an object, or
    negative -- or a ``fees`` that is present but not a list -- makes the whole
    figure unknown (:func:`_venue_itemised_total` returns ``None``), so it is
    never booked ``venue_recorded``. Summing what could be read booked a partial
    figure -- or a negative one -- as the venue's own: cost understated, cash
    overstated, and the label said measured. The booking falls back to the
    schedule, **floored at the readable part**
    (:func:`_venue_itemised_readable_part`): ``max(schedule fee, readable part +
    commission x contracts)``, labelled ``modelled``. Not here -- this returns
    ``None`` -- but in :meth:`WebullBroker._fills_from_row`.
    """
    total = _venue_itemised_total(row)
    if total is None or not math.isfinite(total):
        return None
    return total


def _venue_states_commission(row: Mapping[str, Any]) -> bool:
    """Does any record of this row carry a **non-empty** ``commission`` object?

    The live row sends ``"commission": {}`` beside ``fees`` (measured on
    ``LIVE_FILLED_BUY``). Empty is the venue saying nothing, not a stated
    $0.00. A non-empty object has never been observed, so its shape is not
    parsed (unknown is not zero, and nothing here is invented from it): this
    answers only whether the venue put *something* there, so the caller can say
    which of the two it is booking around. Either way a configured commission
    is not covered by ``_venue_itemised_fee``'s regulatory and clearing rows.
    """
    return any(isinstance(rec.get("commission"), Mapping)
               and bool(rec.get("commission"))
               for rec in order_records(row))


_FEE_SET_BY_SCHEDULE = "schedule"
_FEE_SET_BY_ITEMISED_PLUS_COMMISSION = "itemised_plus_commission"


def _commission_floored_fee(schedule_fee: float, itemised: float,
                            commission_per_contract: float,
                            contracts: float) -> tuple[float, str]:
    """The fee to book once a commission is configured, and which figure set it.

    ``max(schedule fee, itemised + commission x contracts)`` (EXV-4a-FOLLOW-2).
    The itemised rows are regulatory and clearing charges and the commission is
    not among them (:func:`_venue_states_commission`), so the venue's own
    figure and the configured commission are **added**, never alternatives:
    ``max(schedule, itemised)`` booked the venue's sum again with the commission
    missing whenever the venue's figure was the larger. Measured on the 88 live
    fills: all 20 venue-recorded sells booked below ``itemised + commission``,
    at a commission of 0.001 or 0.005 exactly the venue's $0.07.

    The schedule stays a floor under that sum because it carries every other
    modelled term too (a schedule above the sum is booked as it always was).
    Both figures are finite here: the schedule is built from validated costs,
    the commission is refused when not finite, and :func:`_venue_itemised_fee`
    refuses a non-finite total. On a tie the schedule is reported as the setter.
    One function for the booking and for the note that explains it
    (:meth:`WebullBroker._say_venue_fee`), so the two cannot disagree.

    **Also the floor for a half-itemised row (FEE-ITEMISED-PARTIAL).** ``itemised``
    is then the readable part (:func:`_venue_itemised_readable_part`, finite by
    construction) and the commission is added exactly as above; the caller
    labels the booking ``modelled`` either way.
    """
    with_commission = itemised + commission_per_contract * contracts
    if with_commission > schedule_fee:
        return with_commission, _FEE_SET_BY_ITEMISED_PLUS_COMMISSION
    return schedule_fee, _FEE_SET_BY_SCHEDULE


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


PAPER_APP_KEY_ENV = "WEBULL_APP_KEY_PAPER"
PAPER_APP_SECRET_ENV = "WEBULL_APP_SECRET_PAPER"
PAPER_ACCOUNT_ID_ENV = "WEBULL_ACCOUNT_ID_PAPER"
PAPER_ENDPOINT_ENV = "WEBULL_ENDPOINT_PAPER"
PAPER_REGION_ENV = "WEBULL_REGION_PAPER"
"""The only names the TRADING venue reads (design §11.1, 2026-09-24 evening).

The operator renamed these in ``.env`` to keep the paper venue's credentials
textually distinct from the market-data pair (``WEBULL_DATA_APP_KEY`` /
``WEBULL_DATA_APP_SECRET``, read only by the data-side reader module) and from
whatever a future funded venue would use. Before this rename, a key meant for
data could be pasted into the plain ``WEBULL_APP_KEY`` slot -- or a stale plain
name left over from an earlier ``.env`` -- and this adapter would trade on it
without anyone having chosen that. Reading ONLY the ``_PAPER`` names makes that
impossible: an operator who still has ``WEBULL_APP_KEY`` set gets a venue that
refuses to arm rather than one that arms on the wrong key.
"""

LEGACY_TRADING_ENV_NAMES: tuple[str, ...] = (
    "WEBULL_APP_KEY", "WEBULL_APP_SECRET", "WEBULL_ACCOUNT_ID", "WEBULL_ENDPOINT",
)
"""The plain names this venue used to read. NEVER read for trading again.

Kept as a named tuple, not re-typed at each call site, so
``legacy_trading_env_names_present`` and every test that pins this list read
the exact same four names.
"""


def legacy_trading_env_names_present(env: Mapping[str, str]) -> tuple[str, ...]:
    """Which legacy (pre-rename) trading names are set in ``env``, non-blank.

    Never used to build credentials -- :func:`webull_credentials` reads only
    the ``_PAPER`` names -- but a boot that finds one of these set is a boot
    where an operator's file still carries a name this adapter no longer
    trusts, and the resulting silence ("nothing looks wrong, because nothing
    reads it") is exactly the kind of failure this repository logs once at
    boot rather than lets go unremarked.
    """
    return tuple(n for n in LEGACY_TRADING_ENV_NAMES
                if str(env.get(n, "") or "").strip())


def webull_credentials(env: Mapping[str, str]) -> dict[str, str] | None:
    """Every credential, or ``None`` -- never a partial set.

    A missing secret is not a reason to try with the other three and find out
    from a 401. Unlike the arming switch this *does* read the merged
    environment, because a credential arriving from ``.env`` is the intended
    path.

    **Reads ONLY the ``_PAPER`` names** (design §11.1). The legacy plain names
    (``WEBULL_APP_KEY`` etc.) are never consulted here, however they are set --
    a stale or misdirected plain-name credential must not silently arm this
    adapter. ``legacy_trading_env_names_present`` is what a caller logs that
    fact with; this function stays pure and never logs.

    The returned values are never logged, never put in an exception message and
    never rendered. Only their presence is reportable.
    """
    key = (env.get(PAPER_APP_KEY_ENV) or "").strip()
    secret = (env.get(PAPER_APP_SECRET_ENV) or "").strip()
    account = (env.get(PAPER_ACCOUNT_ID_ENV) or "").strip()
    if not (key and secret and account):
        return None
    return {
        "app_key": key,
        "app_secret": secret,
        "account_id": account,
        # Strip *then* default: `or` ahead of `strip` turned a blank line into
        # the host "".
        "endpoint": (env.get(PAPER_ENDPOINT_ENV) or "").strip() or DEFAULT_ENDPOINT,
        "region": (env.get(PAPER_REGION_ENV) or "").strip() or DEFAULT_REGION,
    }


LIVE_APP_KEY_ENV = "WEBULL_APP_KEY_LIVE"
LIVE_APP_SECRET_ENV = "WEBULL_APP_SECRET_LIVE"
LIVE_ACCOUNT_ID_ENV = "WEBULL_ACCOUNT_ID_LIVE"
"""The only three names the LIVE row reads (design RM-E, row I27). The same
three ``tbot.money.LIVE_CREDENTIAL_NAMES`` copies out of ``venue-live.env`` into
the process environment; a test pins the two together. They are textually
distinct from the ``_PAPER`` names and from ``WEBULL_DATA_*``, so a key meant
for one venue cannot be pasted into another's slot. There is no endpoint or
region name: the live row's host is pinned in code (:data:`LIVE_ENDPOINTS`).
"""


def webull_live_credentials(env: Mapping[str, str]) -> dict[str, str] | None:
    """Every LIVE credential, or ``None`` -- never a partial set.

    The parallel of :func:`webull_credentials` and deliberately not a
    parameterisation of it: the paper reader reads no ``_LIVE`` name and this
    one reads no other name, so neither can be made to arm the other's venue by
    an environment that holds the wrong names. It reads the three
    ``WEBULL_*_LIVE`` names above and **nothing else** -- not ``_PAPER``, not
    ``WEBULL_DATA_*``, not the legacy plain names, and **not any endpoint or
    region variable**: the returned host is always :data:`LIVE_ENDPOINT` and the
    region is :data:`DEFAULT_REGION`, so a file cannot move the live row to
    another host (``test_a_file_pointed_the_live_reader_at_another_host``).

    The result builds a broker only when the caller also passes
    ``allowed_endpoints=LIVE_ENDPOINTS`` and ``venue_label=LIVE_VENUE_LABEL``;
    with the paper defaults the constructor refuses it. Nothing calls this yet
    (the live registry row, RM-D, does), and it is pure: it never logs, never
    mutates ``env`` and never puts a value in an exception message.
    """
    key = (env.get(LIVE_APP_KEY_ENV) or "").strip()
    secret = (env.get(LIVE_APP_SECRET_ENV) or "").strip()
    account = (env.get(LIVE_ACCOUNT_ID_ENV) or "").strip()
    if not (key and secret and account):
        return None
    return {
        "app_key": key,
        "app_secret": secret,
        "account_id": account,
        "endpoint": LIVE_ENDPOINT,
        "region": DEFAULT_REGION,
    }


def protective_orders_armed(config: Mapping[str, Any]) -> bool:
    """Is the standing sell switched on in this configuration?

    Read off the config dict rather than the environment, unlike
    :func:`webull_armed`, and the difference is deliberate. ``webull_armed``
    guards the *venue*: it must not be possible to point this system at a real
    market from a file, so it reads the process environment as it was before
    ``load_dotenv``. This guards a behaviour of a venue that has already been
    armed by that switch, so it is an ordinary setting and belongs with the
    others, where the settings table can show it and the operator can see what
    it is set to.

    Absent means off. A config that has never heard of the key is a config from
    before this feature existed, and the answer for one of those is not "place
    standing sells at the venue".
    """
    return bool(config.get(PROTECTIVE_ORDERS_KEY, False))


WEBULL_TRUE_LEG_QUANTITY_KEY = "webull_true_leg_quantity"
"""The switch for true per-leg order sizing (DESIGN-exits-v2-prereqs §EXV-1.1).
Off in every config today.

**Not yet a `config.DEFAULTS` key.** That addition belongs to exits v2 G-F,
which owns ``config.py``. Until it lands, :func:`webull_true_leg_quantity_enabled`
reads this key off whatever dict :func:`tbot.config.load_config` returns, and
that dict can never carry it: ``config.ENV_OVERRIDES`` is generated from
``DEFAULTS``, so a name outside that set is read by nothing and coerced by
nothing, exactly the way ``PROTECTIVE_ORDERS_KEY``'s own docstring already
describes for a key nobody wired up. The accessor is written now, against the
default, so that the day G-F adds this key to ``DEFAULTS`` this line starts
reading real values with no change here -- and until then the switch can only
ever read **False**, which is the whole of the requirement: off by default,
armed only by a deliberate later step.
"""


def webull_true_leg_quantity_enabled(config: Mapping[str, Any]) -> bool:
    """Does every option leg this adapter sends carry the true order size?

    **Why this defaults to, and today can only be, off.** Every order this
    adapter has ever measured against the sandbox names ``quantity`` on the
    leg as the leg's *ratio* (1 for a single-leg order), not the number of
    contracts the order is for -- inferred, never proven, from 8 of 8 orders
    placed while writing this file. If Webull actually multiplies the
    order-level quantity by the leg quantity when sizing a fill, a 3-lot sell
    sent with a leg quantity of 3 would be treated as 9 -- a naked short from
    the moment it filled. So this ships off, and the only thing that may turn
    it on is the **operator**, by hand, after placing one 2-lot paper order
    and reading back ``total_quantity == 2`` at the venue -- never a value an
    agent, a config default or a rollout could flip.

    Absent means off, the same rule :func:`protective_orders_armed` uses: a
    config that has never heard of this key is a config from before the
    feature existed, and the answer for one of those is "send what today
    sends".
    """
    return bool(config.get(WEBULL_TRUE_LEG_QUANTITY_KEY, False))


WEBULL_SESSION_SCOPED_PROTECTIVE_COID_KEY = "webull_session_scoped_protective_coid"
"""The switch for webull-2#8's fix. Off in every config today.

**The finding.** ``base.protective_client_order_id`` digests only
``(venue, occ_symbol, opened_at, gen)`` -- no session. The standing sell it
names is DAY, so it expires at the close, and neither caller in this
codebase advances ``gen`` between sessions (``engine.py`` always passes the
default, 0). The next session's re-protect of the same position -- or a
re-protect right after a release -- therefore recomputes the *identical* 32
characters and asks the venue to accept a ``client_order_id`` it may already
hold, EXPIRED or CANCELLED, from the session before. Whether Webull actually
refuses that reuse has never been observed (the finding's own triage note);
this switch removes the dependency on the answer, the same way ``gen`` itself
removed it for a same-session cancel-then-replace.

**Why a switch, not a default change.** ``base.protective_client_order_id``
is depended on verbatim, byte for byte, by tests and callers this file does
not own (``tests/test_protection_identity.py`` states outright that it "is a
pure function of (venue, OCC, opened_at, gen)"). Changing what a *placement*
is keyed under is a decision for the operator to arm, not a default this file
may flip alone -- the same posture :func:`webull_true_leg_quantity_enabled`
takes for a different inferred-not-proven venue behaviour.

**Not yet a `config.DEFAULTS` key**, for the same reason
:data:`WEBULL_TRUE_LEG_QUANTITY_KEY` is not: that addition belongs to the
group that owns ``config.py``. Absent means off.
"""


def webull_session_scoped_protective_coid_enabled(config: Mapping[str, Any]) -> bool:
    """Does the protective id this adapter places under fold in the session?

    Off by default: every placement continues to key on
    ``(venue, occ_symbol, opened_at, gen)`` alone, reproducing webull-2#8
    exactly as measured. Armed, :meth:`WebullBroker._protective_coid` also
    digests :func:`_protective_session` of the moment the id is computed --
    the close-aware session, not the bare Eastern calendar date -- so a
    re-protect on a later session, right after a release, or minutes after
    THIS SESSION's own close never recomputes the id a now-dead order from
    an earlier session was placed under. A calendar-date fold alone would
    still collide for hours after the close, before midnight arrives -- see
    ``test_a_same_day_post_close_reprotect_reused_the_id_the_close_had_just_expired``.
    See also ``test_a_protective_coid_was_reused_across_sessions``.
    """
    return bool(config.get(WEBULL_SESSION_SCOPED_PROTECTIVE_COID_KEY, False))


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


def _deep_text(row: Mapping[str, Any], fields: Iterable[str]) -> str | None:
    """:func:`_text`, reaching into the records this row nests.

    The walk is ``base.order_records`` -- deliberately the **same** walker the
    protective readers use, rather than a second copy of it in this file. The
    shape it descends is this venue's, and the comment beside ``base._text``
    already says what two parsers for one venue's rows cost: the bug shows up
    only on the row nobody tested, which is exactly how the nesting went unread
    for a day while every test passed.

    Outermost first, so a field the venue puts on the row wins over the same
    field on a leg. See :func:`base.order_records` for why that matters.
    """
    names = tuple(fields)
    for rec in order_records(row):
        value = _text(rec, names)
        if value is not None:
            return value
    return None


def _deep_number(row: Mapping[str, Any],
                 fields: Iterable[str]) -> float | None:
    """:func:`_number`, reaching into the records this row nests.

    Not ``base.number_of_row``: that one refuses zero and negatives because a
    stop price of nothing is a claim about money. This one keeps ``_number``'s
    rule -- any finite value, ``None`` for unreadable -- because a
    ``filled_quantity`` of ``"0"`` is a measurement and must stay one.
    """
    names = tuple(fields)
    for rec in order_records(row):
        value = _number(rec, names)
        if value is not None:
            return value
    return None


def _mentions(rows: Iterable[Any], coid: str) -> bool:
    """Does this client order id appear anywhere in these rows, under any name?

    The cruder question that no spelling can dodge, and it is here for the same
    reason ``protect``'s backstop asks it: matching on
    :data:`_CLIENT_ID_FIELDS` is matching on a *spelling*, and a row carrying
    our id under a field name outside that list reads as no match at all.

    Where the protective path pays for a false negative with a naked short,
    this one pays for it by declaring a live order dead and letting the desk
    place a duplicate. So the same asymmetry applies: a mention under any field
    name, at any depth, counts as the venue knowing about this order, and the
    absence counter is reset rather than advanced.

    The comparison is against whole string values rather than a substring
    search of the serialised body, so a client order id that happens to be a
    prefix of some other identifier cannot manufacture a mention.
    """
    needle = coid.strip().lower()
    stack: list[Any] = list(rows)
    while stack:
        item = stack.pop()
        if isinstance(item, Mapping):
            stack.extend(item.values())
        elif isinstance(item, (list, tuple)):
            stack.extend(item)
        elif isinstance(item, str) and item.strip().lower() == needle:
            return True
    return False


def _venue_reported_fees(row: Mapping[str, Any]) -> float | None:
    """The fee the venue itself reports on this order, or ``None``.

    The live ``list_order_history`` row carries it one level down, as
    ``orders[0].fees = [{"type": "REGULATORY_FEE", "actual_value": "0.02"},
    {"type": "CLEARING_FEE", "actual_value": "0.03"}]``
    (``tests/test_the_venue_nests_the_order_one_level_below_the_row.py``,
    ``LIVE_FILLED_BUY``). Two docstrings said no row ever carried one.

    ``None`` -- never ``0.0`` -- when no record has a non-empty ``fees`` list,
    which is what every resting order carries (``"fees": []``), or when any
    entry in it cannot be read as a non-negative number. Unknown is not zero,
    and a sum that silently skipped an unreadable entry would report a smaller
    fee than the venue did.

    ``None`` as well when the **sum** is not finite (two entries of ``"1e308"``
    are each finite and add to ``inf``), exactly as :func:`_venue_itemised_fee`
    refuses it: the two readers must agree that there is no usable figure, or
    the log reports a venue fee of ``$inf`` beside a booking that never used it.

    ``None`` too when a record's ``fees`` is present but not a list
    (:func:`_itemised_fees_of`): the readable list in another record is not the
    order's whole fee, and this reader used to skip the slot exactly as the
    booking reader did (FEE-ITEMISED-PARTIAL). Entries are judged by
    :func:`_itemised_entry_value`, the same function the booking reads.
    """
    total: float | None = None
    for rec in order_records(row):
        entries, unreadable = _itemised_fees_of(rec)
        if unreadable:
            return None
        for entry in entries:
            value = _itemised_entry_value(entry)
            if value is None:
                return None
            total = (total or 0.0) + value
    if total is not None and not math.isfinite(total):
        return None
    return total


def _status_of_row(row: Mapping[str, Any]) -> tuple[OrderStatus | None, str]:
    """This row's order status, and the venue word it was read from.

    ``(None, "")`` when no record anywhere in the row carries a status word at
    all, and ``(None, word)`` when a word was found that neither status table
    knows -- the caller distinguishes them in its log line and treats both as
    non-terminal.

    **Terminal only when every word found is terminal.** One order should carry
    one status, so a row with several is a combo or a venue this code has not
    met; and the direction the existing tables already point is the one that
    holds here too -- "a status this map does not hold is treated as working,
    which costs one cancel and never books a fill that did not happen". A row
    whose sub-order says CANCELLED beside one that says SUBMITTED is not a
    finished order, and reading it as one would leave a live sell at the venue
    with nothing in this process watching it.
    """
    words: list[str] = []
    for rec in order_records(row):
        word = _text(rec, _STATUS_FIELDS)
        if word:
            words.append(word.upper().replace("-", "_"))
    if not words:
        return None, ""
    working = [w for w in words if w not in _TERMINAL_STATUS]
    if working:
        word = working[0]
        return _WORKING_STATUS.get(word), word
    return _TERMINAL_STATUS[words[0]], words[0]


def _order_shape(row: Mapping[str, Any]) -> dict[str, Any]:
    """The venue's own order type and stop price, read back off one row.

    Three keys, and every one of them can be ``None`` or ``False`` on no
    evidence rather than on a guess:

    ``venue_order_type`` -- the word as the venue spelled it, normalised the way
    the status words are (upper case, hyphens and spaces to underscores), or
    ``None`` when the row does not say. ``None`` is not "LIMIT".

    ``venue_stop_price`` -- a positive finite trigger, or ``None``. A literal
    ``"0"`` reads as absent rather than as a price: no option stop is $0, and a
    venue that spells "no value" as zero must not be able to hand a ratchet a
    number to compare against.

    ``protective`` -- is this row a resting stop at all. ``False`` for a row
    whose type could not be read, because "we could not tell" must not be able
    to label a stranger's order as our protection.

    This exists because a discovered order that is really a standing sell used
    to be indistinguishable from a foreign one: ``_describe_foreign`` recorded
    the contract and the filled quantity and nothing about *what kind of order*
    it was, so the one order in this system that is supposed to be resting at
    the venue looked exactly like the one kind of order that should never be.
    """
    word = (_deep_text(row, _ORDER_TYPE_FIELDS) or "").upper()
    word = word.replace("-", "_").replace(" ", "_")
    stop = _deep_number(row, _STOP_PRICE_FIELDS)
    if stop is not None and (not math.isfinite(stop) or stop <= 0):
        stop = None
    return {
        "venue_order_type": word or None,
        "venue_stop_price": stop,
        "protective": word in _STOP_ORDER_TYPES,
    }


def _order_never_present(exc: Exception) -> bool:
    """Is this the venue's specific answer for an id it has never held?

    Measured 2026-09-14: ``get_order_detail`` on an unknown id answers HTTP
    417 with the error message ``"Order not present"`` -- not a transient
    failure and not a claim that might read differently on a retry. Named
    after the mistake it exists to fix (EX-B N2,
    ``test_a_burned_generation_left_the_lot_never_clear``): a generation
    number that was burned by a counter but never actually sent to the venue
    answers exactly this way on *every* retry, for ever, so
    :meth:`WebullBroker.lot_is_clear` reading it as ``UNKNOWN`` (its "ask
    again" state) would never let the lot go clear -- there is nothing that
    could ever become readable, because nothing was ever placed.

    Duck-typed against the installed SDK's ``ServerException``
    (``get_error_msg``) rather than importing the class, so a test can supply
    a plain object with the one method that matters and nothing else. Falls
    back to the exception's string form for anything that does not have it,
    because the one thing this function actually keys on is the message.

    Deliberately narrow: it matches on the venue's own words, not on a status
    code alone, because a code this file has not measured must not be read as
    a confident "nothing is there" -- that is exactly the asymmetry every
    other protective reading in this module already keeps.

    Matches only the measured phrase ``"order not present"``, not the bare
    substring ``"not present"``. An earlier version matched the bare
    substring, which is strictly broader than the one thing this file has
    ever measured: any unrelated venue error whose text happened to contain
    "not present" (an account- or field-level message, say) would have read
    as TERMINAL -- "nothing here" -- rather than UNKNOWN -- "ask again".
    Because TERMINAL generations are excluded from the naked-short guard the
    same way NONE ones are, that could let the engine believe a lot is clear
    and place a second protective sell while the first is still actually
    resting under an id this code merely failed to read: the exact
    two-live-sells hazard EX-B N3 exists to prevent, reached from the
    opposite direction. Regression test:
    ``test_an_unrelated_not_present_message_was_not_read_as_order_absence``.
    """
    getter = getattr(exc, "get_error_msg", None)
    msg = getter() if callable(getter) else None
    text = str(msg if msg else exc).strip().lower()
    return "order not present" in text


_CAUSE_CHARS = 200
"""How much of an exception reaches a log line and an order's event.

The rejection log keeps 400 characters of a detail and the order's own sentence
spends about 90 of them, so 200 is what fits whole. Clipped with an ellipsis,
never mid-word, for the reason ``_HEALTH_DETAIL_CHARS`` says: an SDK exception
wraps a urllib3 message wrapping a socket error, and a hard cut lands inside a
hostname."""

_URL_QUERY = re.compile(r"(https?://[^\s?#'\"<>]+)\?[^\s'\"<>]*", re.I)
"""A URL's query string, where a token or a signature would ride. The host and
the path are kept -- they are what makes the line useful -- and the query is
not."""

_CREDENTIAL_FIELD = re.compile(
    r"(?i)(\b(?:app[_-]?key|app[_-]?secret|x-app-key|x-signature|signature|"
    r"secret|token|access[_-]?token|api[_-]?key|authorization|password)"
    r"['\"]?\s*[=:]\s*['\"]?)"
    r"(?:(?:bearer|basic|digest)\s+)?[^\s,;&'\"}]+")
"""A credential-named field and its value, in ``k=v``, ``k: v`` and the quoted
``'k': 'v'`` of a dict's repr -- and a scheme word (``Bearer``, ``Basic``) is
part of the value, so the token after it goes with it."""

_BEARER = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-+/=]+")
"""A bearer credential in an echoed header that no field name introduced."""


def _failure_cause(exc: BaseException, secrets: Iterable[str | None] = ()) -> str:
    """What an exception said, for a log line and an order's event. Never raises.

    ``Class: message``, from the venue's own error message where the SDK's
    exception carries one (``get_error_msg``, as :func:`_order_never_present`
    reads it) and from ``str(exc)`` otherwise. **Redacted before it is
    clipped**, in this order: the exact secrets this adapter holds (the app
    key, the app secret, the account id), then any URL query string, then any
    credential-named field. A log line is a record that outlives the process
    and that people paste into tickets, and an exception raised by an HTTP
    client can echo a request, and the request carries the signature.

    This exists because ``submit`` chained the original exception with
    ``from failure`` and then printed only its own sentence. What the venue had
    actually answered at 16:00:06 on 6 Oct 2026 -- when a flatten went out
    after the bell and was never settled -- could not be read from anywhere
    afterwards. See ``test_the_unsettled_order_log_kept_the_original_exception``.
    """
    try:
        getter = getattr(exc, "get_error_msg", None)
        said = getter() if callable(getter) else None
        text = f"{type(exc).__name__}: {said if said else exc}"
        # Shapes first, exact secrets last: a replaced secret carries `<` and
        # `>`, which would end a URL's query match early and leave its tail.
        text = _URL_QUERY.sub(r"\1?<redacted>", text)
        text = _CREDENTIAL_FIELD.sub(r"\1<redacted>", text)
        text = _BEARER.sub("Bearer <redacted>", text)
        for secret in secrets:
            if isinstance(secret, str) and len(secret) >= 4:
                text = text.replace(secret, "<redacted>")
        text = " ".join(text.split())
        if len(text) > _CAUSE_CHARS:
            text = text[:_CAUSE_CHARS - 1].rstrip() + "…"
        return text
    except Exception:
        return f"{type(exc).__name__}: <unreadable>"


_UNSUPPLIED: Any = object()
""""The caller did not hand over a book" -- which is not "the book was empty".

:meth:`WebullBroker.protection_state` takes the open-order rows the cycle has
already read, so one ``list_order_open`` serves every open position instead of
one round trip each. That makes three answers possible and they must stay three:
rows supplied, no rows supplied (go and ask), and a read that was attempted and
did not answer (``None``, which is UNKNOWN). A default of ``None`` would have
collapsed the last two into one, and the collapse points the wrong way -- a
skipped read reported as an empty venue is a position declared naked, and the
cure for naked is to place a sell on top of the one already resting.
"""

_ADOPTION_PRECEDENCE = (
    ProtectionState.WORKING,
    ProtectionState.FILLED,
    ProtectionState.UNKNOWN,
    ProtectionState.TERMINAL,
    ProtectionState.NONE,
)
"""Which reading wins when :meth:`WebullBroker.adopt_protection` scans several
generations of one position's standing sell.

``WORKING`` first: that is the order actually resting, and finding it is the
whole point of the scan. ``FILLED`` next: the position closed, which
outranks a *different* generation reading ``NONE`` -- a generation that was
never placed says nothing about one that filled and left the open book.
``UNKNOWN`` before ``TERMINAL`` and ``NONE`` for the same reason
``base._PROTECTION_PRECEDENCE`` puts it ahead of a finished reading for one
row: a generation this scan could not read might be the one that is resting,
and the answer that must never come out of a scan holding an unreadable
generation is "nothing is resting anywhere". Only when every generation
genuinely answers ``NONE`` or ``TERMINAL`` does the scan return one of those.
"""


def _legacy_protective_client_order_id(venue: str, occ_symbol: str,
                                       opened_at: dt.datetime) -> str:
    """The id :meth:`WebullBroker.protect` computed for a position's first
    standing sell **before generations existed** -- EX-B N1.

    ``base.protective_client_order_id`` always digests a generation now, gen
    0 included: ``f"protect|{venue}|{occ}|{opened_at.isoformat()}|g0"``. Before
    the ``gen`` parameter was added (commit ``3fbc70d``), the same call
    digested ``f"protect|{venue}|{occ}|{opened_at.isoformat()}"`` -- no
    ``|g`` suffix at all -- for the position's *only* standing sell. Those are
    two different 32-character ids for what is, to an operator, the exact same
    order: a process that armed protection before this file learned
    generations placed a real, resting sell under the **old** digest, and
    every reader in this file that now asks about "generation 0" asks under
    the **new** one and finds nothing -- reading a real order as a stranger's,
    or as absent, forever.

    Reproduced here rather than imported, because it is not a generation that
    could be placed again: it is one specific historical spelling, kept only
    so :meth:`WebullBroker.adopt_protection` can ask about it once.
    """
    occ = "".join(occ_symbol.split()).upper()
    name = venue.strip()
    key = f"protect|{name}|{occ}|{opened_at.isoformat()}"
    return hashlib.sha256(key.encode()).hexdigest()[:32]


_MAX_SESSION_ROLL_DAYS = 10
"""How far forward :func:`_protective_session` searches for the next trading
day before giving up. Ten days covers the longest closure this calendar
produces -- Good Friday into a Monday is three days, Christmas against a
weekend is four -- the same bound :data:`tbot.market_calendar._MAX_CLOSED_LOOKBACK_DAYS`
uses for the mirror-image walk backward. Past it the loop still returns a
date (never ``None``): a placement that outlives this by ten calendar days is
already a data emergency this switch is not the place to raise on -- a cycle
never raises -- and any single, deterministic date recomputed the same way by
every process is enough to keep placements idempotent.
"""


def _protective_session(now: dt.datetime) -> dt.date:
    """Which trading session a protective placement made at ``now`` belongs to.

    **Not** ``market_date(now)`` alone -- that was the gap in webull-2#8's
    first cut. The standing sell this id names is DAY, so it dies at that
    session's *close* (16:00 Eastern, earlier on a half day), hours before
    the Eastern calendar date rolls over at midnight. A re-protect minutes
    after the close -- the very first cycle after the morning's DAY order
    expired -- still has the same ``market_date`` as the morning, so keying
    the session on the calendar date alone reproduces the exact reuse the
    fix exists to close, just hours sooner than "the next session".
    (``test_a_same_day_post_close_reprotect_reused_the_id_the_close_had_just_expired``.)

    So this is close-aware: while ``now`` falls inside a session that is
    still open (before its close), that session's own date is the key,
    unchanged from before. Once that session has closed -- or today never
    had one at all, a weekend or a holiday -- the key rolls forward to the
    next *trading* day, the same date a placement made after the bell
    already resolves under, so an evening re-protect and next morning's
    in-session one agree. Landing on a date ``session_for`` refuses (a
    naive "+1 calendar day") would silently re-introduce the same bug one
    step later, so the walk keeps advancing until it finds one
    (``test_a_weekend_and_holiday_rolled_forward_to_the_next_real_session``).

    Stateless and restart-safe, the same property :func:`market_date` and
    ``protective_client_order_id`` both need: every process recomputes this
    from its own clock and the shared exchange calendar, never from memory
    of what an earlier process decided.
    """
    local = now.astimezone(ET)
    today = local.date()
    session = session_for(today)
    if session is not None and local < session.close:
        return today
    probe = today + dt.timedelta(days=1)
    for _ in range(_MAX_SESSION_ROLL_DAYS):
        if is_trading_day(probe):
            return probe
        probe += dt.timedelta(days=1)
    return probe


def _sessioned_protective_client_order_id(venue: str, occ_symbol: str,
                                          opened_at: dt.datetime, gen: int,
                                          session: dt.date) -> str:
    """The id a standing sell is placed under **once the session is folded in**
    -- webull-2#8, behind :func:`webull_session_scoped_protective_coid_enabled`.

    ``sha256("protect|{venue}|{occ_symbol}|{opened_at}|g{gen}|s{session}")``,
    first 32 hex characters -- exactly :func:`base.protective_client_order_id`'s
    own shape, with one more input appended: the trading session (Eastern,
    close-aware -- see :func:`_protective_session`, its only caller) the id
    is being computed on. This function itself takes that session as a plain
    ``dt.date`` and does not decide how it was derived.

    Reproduced here, in this file, rather than folded into
    ``base.protective_client_order_id`` itself, for the reason
    :data:`WEBULL_SESSION_SCOPED_PROTECTIVE_COID_KEY`'s docstring gives: that
    function is depended on verbatim by callers and tests this file does not
    own. This one exists solely for :meth:`WebullBroker._protective_coid` to
    call when the switch is armed.

    **Stateless, restart-safe, on purpose** -- the same property
    ``protective_client_order_id`` itself documents needing. A process that
    restarts mid-session recomputes the same ``session`` from its own clock
    and finds the order it placed earlier that same day; a process starting a
    new session recomputes a *different* one, which is the entire fix: it
    never depends on remembering which id a previous, now-dead process used.

    Not given a docstring's worth of "what is deliberately absent" the way
    the base function has, because every one of those reasons (no price, no
    uuid) applies here unchanged -- this only adds one more fixed input.
    """
    occ = "".join(occ_symbol.split()).upper()
    name = venue.strip()
    key = (f"protect|{name}|{occ}|{opened_at.isoformat()}|g{gen}"
           f"|s{session.isoformat()}")
    return hashlib.sha256(key.encode()).hexdigest()[:32]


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
        venue_fee_per_contract: float | None = None,
        protective_orders_enabled: bool = False,
        protective_venue_budget_limit_60s: int = PROTECTIVE_VENUE_BUDGET_LIMIT_60S,
        true_leg_quantity: bool = False,
        session_scoped_protective_coid: bool = False,
        orders: Any = None,
        clock: Callable[[], dt.datetime] | None = None,
        monotonic: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        allowed_endpoints: AbstractSet[str] = PAPER_ENDPOINTS,
        venue_label: str = VENUE,
        unknown_figure: float | None = None,
        protective_venue_budget_window_s: float = 60.0,
    ):
        if not (app_key and app_secret and account_id):
            raise BrokerError("webull: credentials are incomplete")
        # RM-E: which market this instance may reach is a *value the caller
        # names*, and the caller may name only one of the two reviewed sets,
        # exactly -- not a union, not a subset, not a third host. The default is
        # the paper set, so nothing that predates the keyword changes.
        try:
            requested = frozenset(allowed_endpoints)
        except TypeError:
            requested = frozenset()
        if requested == PAPER_ENDPOINTS:
            allowed = PAPER_ENDPOINTS
        elif requested == LIVE_ENDPOINTS:
            allowed = LIVE_ENDPOINTS
        else:
            raise BrokerError(
                "webull: allowed_endpoints must be exactly the reviewed paper "
                "set or the reviewed live set; no other set of hosts is accepted")
        is_live = allowed is LIVE_ENDPOINTS
        label = venue_label.strip() if isinstance(venue_label, str) else ""
        if not label:
            raise BrokerError("webull: venue_label must be a non-blank string")
        if is_live and label != LIVE_VENUE_LABEL:
            raise BrokerError(
                f"webull: an adapter for the live host must stamp its fills "
                f"{LIVE_VENUE_LABEL!r}, not {label!r}; real-money fills recorded "
                f"under another label blend into the paper evidence")
        if not is_live and label == LIVE_VENUE_LABEL:
            raise BrokerError(
                f"webull: the paper adapter may not stamp its fills "
                f"{LIVE_VENUE_LABEL!r}; that label means real money")
        if unknown_figure is None:
            unknown: float | None = None
        elif (isinstance(unknown_figure, (int, float))
                and not isinstance(unknown_figure, bool)
                and unknown_figure == 0):
            unknown = 0.0
        else:
            raise BrokerError(
                "webull: unknown_figure must be None (the ledger figure alone "
                "decides) or 0.0 (an unreported figure is not room); any other "
                "value would be an optimistic assumption stated nowhere")
        if (not isinstance(protective_venue_budget_window_s, (int, float))
                or isinstance(protective_venue_budget_window_s, bool)
                or not math.isfinite(protective_venue_budget_window_s)
                or protective_venue_budget_window_s <= 0):
            raise BrokerError(
                "webull: protective_venue_budget_window_s must be a positive "
                "finite number; a zero window never counts a call and so never "
                "limits one")
        if is_live:
            # The live host is coupled to its money-safety values *here*, not
            # by every caller remembering to pass them (design 2.3 and 4.3):
            # an unreported figure is "not room" (0.0) and the request budget
            # is the production one. A caller can neither omit nor loosen
            # either; the sandbox defaults never reach the real-money host.
            unknown = 0.0
            budget_limit = LIVE_PROTECTIVE_VENUE_BUDGET_LIMIT
            budget_window_s = LIVE_PROTECTIVE_VENUE_BUDGET_WINDOW_S
        else:
            budget_limit = protective_venue_budget_limit_60s
            budget_window_s = float(protective_venue_budget_window_s)
        endpoint = (endpoint or "").strip().lower()
        if endpoint not in allowed:
            # Both constructors in `src` -- `app._live_broker` and
            # `registry._webull_sandbox` -- catch this, log it and return None,
            # so a refused host is a venue that stays off, not a failed boot.
            if is_live:
                raise BrokerError(
                    f"webull: endpoint {endpoint!r} is not the live host "
                    f"({', '.join(sorted(LIVE_ENDPOINTS))}); the live adapter "
                    f"reaches that host and no other")
            raise BrokerError(
                f"webull: endpoint {endpoint!r} is not a paper host "
                f"({', '.join(sorted(PAPER_ENDPOINTS))}); this adapter is "
                f"registered real_money=False and a file may not point it at "
                f"a real market")
        self.venue = label
        """What this adapter stamps on every order and fill: ``webull`` unless
        the live row names :data:`LIVE_VENUE_LABEL`. The class attribute
        :attr:`venue` is unchanged."""
        self._allowed_endpoints = allowed
        self._unknown_figure = unknown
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
        self.venue_fee_per_contract = venue_fee_per_contract
        """What this venue takes per contract beyond the published schedule.

        ``None`` is the measured figure, not nothing -- see
        ``fees.MEASURED_VENUE_FEE_PER_CONTRACT``, which was inferred from this
        account's own statement. The parameter exists so a second Webull
        account under a different agreement can be priced without moving the
        default, exactly as ``commission_per_contract`` already is.
        """
        self._protective_enabled = bool(protective_orders_enabled)
        """Is the standing sell armed on this adapter? Defaulted **off**.

        Defaulted rather than required, so every construction that predates the
        feature -- and every test that builds an adapter to exercise something
        else -- keeps the behaviour it had. ``app.build`` passes
        :func:`protective_orders_armed` of the loaded config, which is the only
        place the operator's switch is read.
        """

        self._venue_budget = _VenueBudget(
            limit=budget_limit,
            window_s=budget_window_s,
            monotonic=monotonic)
        """Rolling per-endpoint call counts, shared by every optional and
        risk-reducing protective call this adapter makes. See
        :class:`_VenueBudget`.
        """

        self._true_leg_quantity = bool(true_leg_quantity)
        """Send the true per-leg order size instead of the leg ratio?
        Defaulted **off**. See :data:`WEBULL_TRUE_LEG_QUANTITY_KEY` and
        :func:`webull_true_leg_quantity_enabled` for why this is not yet
        wired to any config key an operator can set, and
        ``test_the_true_leg_quantity_switch_changed_orders_while_off`` for the
        proof that every payload this adapter sends is unchanged while it is
        off.
        """

        self._session_scoped_protective_coid = bool(session_scoped_protective_coid)
        """Fold the session into the protective client_order_id? Defaulted
        **off** (webull-2#8). See
        :data:`WEBULL_SESSION_SCOPED_PROTECTIVE_COID_KEY`,
        :func:`webull_session_scoped_protective_coid_enabled` and
        :meth:`_protective_coid`. Off, :meth:`_protective_coid` returns
        exactly what ``base.protective_client_order_id`` always has --
        ``test_a_protective_coid_was_reused_across_sessions`` is the proof
        that nothing here changes while the switch is off.
        """

        self._last_open_rows: list[Mapping[str, Any]] | None = None
        self._last_open_rows_ok: bool = False
        """The most recent open-order list this process has read, cached so a
        cycle serving several positions can read it once. See
        :meth:`last_open_rows`, and the mistake this fixes:
        ``test_the_open_order_list_was_read_once_per_position_per_cycle``.
        """

        self._protective_filled: set[str] = set()
        """Protective ids this process has seen the venue report FILLED.

        A one-way latch, in memory, and a belt rather than braces. A filled
        standing sell means the position is closed or closing, so a second order
        under the same id would be a naked short -- and the book cannot be relied
        on to notice in time: that fill reaches it through ``reconcile``'s
        history read, which is skipped whenever the cycle budget is under
        ``RECONCILE_HISTORY_BUDGET_S``, and a filled order is not an open one, so
        the open-order read this feature uses stops mentioning it at all.

        It is a belt because a FILLED row may never be seen -- the order can
        leave the open book between two cycles -- and it dies with the process.
        What it costs is nothing, and what it buys is that the one window this
        design has, between the stop filling and the book learning of it, is
        closed for every position this process protected itself.
        """
        self._protective_refused: dict[str, tuple[dt.datetime, str]] = {}
        """Protective ids the venue explicitly refused, with when and why.

        Written by :meth:`_protection_from_answer` on a 200 that carries an
        error code and no row; read by :meth:`protect`, which does not send the
        same id again inside :data:`PROTECTIVE_REFUSAL_COOLDOWN_S`. Memory only.
        """
        self._executed_unpriced: set[str] = set()
        """Ids the venue reported finished with contracts executed and no price.

        Written by :meth:`_placed_from_row` -- on a poll inside ``submit`` or a
        reconcile -- when a finished word is held open because the fill cannot
        be priced. Read by ``submit``, which refuses a buy of any contract such
        an id names while it is still in ``_unsettled``: those contracts are at
        the venue and in no book. Dropped by :meth:`_forget_unsettled`.
        """
        self._venue_fee_said: set[str] = set()
        """Orders whose venue-reported fee has already been logged, so the
        history read that returns the same filled row every cycle says it once."""
        self._fill_fee_said: set[tuple[str, int]] = set()
        """``(order id, contracts filled)`` pairs whose per-fill fee line has
        been logged at INFO.

        Written by :meth:`_fills_from_row`, read by the same method, and only
        for a call that names its order. ``list_order_history`` returns every
        past fill again on every reconcile; this is what keeps that re-read at
        DEBUG (measured: ~215 INFO lines a minute on 79 old orders). The
        contract count is in the key so a partial fill that grows is a new
        fill and is said again. Memory only: after a restart each past fill is
        said once more, then goes quiet.
        """
        self._orders_api = orders
        self._clock = clock
        self._monotonic = monotonic
        self._sleep = sleep
        self._sdk_client: Any = None
        self._account_api: Any = None
        self._balance: float | None = None
        self._balance_at: float | None = None
        self._figure_buying_power: float | None = None
        self._figure_maintenance_excess: float | None = None
        self._figure_account_type: str | None = None
        self._figures_read_at: dt.datetime | None = None
        """The account figures from the last balance body, and when they were
        fetched (wall clock). Written only by :meth:`_refresh_balance`, read
        only by :meth:`account_figures`; see :class:`AccountFigures`."""
        self._balance_checked_at: dt.datetime | None = None
        """Wall clock, not :meth:`_monotonic`: when :attr:`_balance` was itself
        last fetched, for :attr:`tbot.broker.base.VenueHealth.balance_at`.
        ``_balance_at`` above is the refresh-gate clock and moves every
        :data:`_BALANCE_REFRESH_S`; this one moves only on an actual fetch, so a
        reading can say how old the figure is rather than how old the check was.
        """

        self._orders: dict[str, PlacedOrder] = {}
        self._by_key: dict[str, str] = {}
        self._timing: OrderedDict[str, dict[str, object]] = OrderedDict()
        """PAPER-3 (21 Nov 2026): what this process knows about each order's real life, by client order
        id, newest last, at most :data:`TIMING_KEPT` of them (memory only). Written by :meth:`submit` and
        :meth:`_settle_unknown`, read by :meth:`order_timing`. Record only."""
        self._contracts: dict[str, dict[str, str]] = {}
        self._unsettled: set[str] = set()
        """Client order ids whose fate this process could not establish.

        An order gets in here when the place, the poll *and* the cancel all
        failed, which is the only state in which something may be working at the
        venue with nobody watching it. It is swept at the top of every submit and
        while an id is in here a second placement of that decision is refused
        outright (:meth:`submit`, the ``coid in self._unsettled`` branch).

        **An entry can now leave.** It used to be a one-way door: nothing in
        this file ever removed an id except a successful re-read on a later
        submit of the identical decision, so :meth:`reconcile` logged the same
        ERROR once a cycle for the rest of the session while holding, in its own
        hand, the row that answered the question. See :meth:`_settle_unsettled`,
        which is where the rows it already read are finally consulted.
        """

        self._unsettled_context: dict[str, _Unsettled] = {}
        """What :meth:`_settle_unsettled` needs to resolve each id in the set.

        Kept beside ``_unsettled`` rather than inside it because ``_unsettled``
        is a ``set[str]`` that ``submit`` membership-tests and that
        ``tests/test_protective_adapter.py`` asserts stays empty through the
        protective path. Written only by :meth:`_remember_unsettled` and dropped
        only by :meth:`_forget_unsettled`, so the two can never disagree about
        what is outstanding.
        """

        self._discovered_with_fills: set[str] = set()
        """Unsettled ids whose fills ``reconcile`` has already reported.

        Written in :meth:`reconcile`: an id still in ``_unsettled`` that came
        back through :meth:`_describe_foreign` carrying a fill. Those fills
        went to ``Engine._book_discovered`` under the venue's key. Read by
        :meth:`_settle_unknown`, which files a settlement through
        :meth:`_recover` only for these ids and through :meth:`_record` for
        every other one. Dropped by :meth:`_forget_unsettled`, so it can never
        hold an id the register has let go. Memory only, like ``_unsettled``:
        after a restart neither exists, and the order reaches the book through
        :meth:`_describe_foreign`.
        """

        self._recovered: dict[str, str] = {}
        """Engine idempotency key -> client order id, for orders the *venue*
        settled after this process had lost them.

        Deliberately not ``_by_key``, and that distinction is a money one.
        ``_by_key`` is the map :meth:`submit` hands an order back from, and the
        engine books what ``submit`` returns through ``Portfolio.apply_order``
        under **the engine's own key**. An order recovered here has already
        reached the book the other way -- through ``reconcile`` and
        ``Engine._book_discovered``, under the venue's key -- so handing it back
        from ``submit`` would book the same contracts a second time. See
        :meth:`_recovered_answer` for what is handed back instead, and
        :meth:`_emit_known` for why the emitted identity never moves.

        In memory, like the register it replaces an entry in, and it dies with
        the process. A restart re-reads the venue and rediscovers the order
        through the ledger, which is the durable half.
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

    def order_query_state(self, budget_s: float) -> tuple[int, int]:
        """``(calls the order-detail window has left, the most one exit can make)``.

        For the held-position watch (HELD-WATCH-B), which sends an exit between cycles and must
        not start one the venue's own limit cannot hold: 30 per 60 s on the sandbox and 2 per
        2 s in production (``PROTECTIVE_VENUE_BUDGET_LIMIT_60S``,
        ``LIVE_PROTECTIVE_VENUE_BUDGET_LIMIT``). The second number is the arithmetic of
        :meth:`submit` for a budget of ``budget_s`` seconds: a poll every ``POLL_INTERVAL_S`` until
        the cancel reserve, the cancel's confirming reads, and three more for the standing-sell
        release and its re-arm. It is an upper bound, not an expectation: an exit that fills on
        the first poll makes one.

        Read from this adapter's own count of what it has sent, shared with every other optional
        and risk-reducing call it makes; another process on the same key is invisible to it.
        """
        window = max(float(budget_s) - self._cancel_reserve_s, 0.0)
        polls = math.ceil(window / self._poll_interval_s)
        confirms = math.ceil(self._cancel_reserve_s / self._poll_interval_s) + 1
        worst = polls + confirms + 3
        return self._venue_budget.remaining("detail"), worst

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

        The same body also yields the **account figures** (:class:`AccountFigures`,
        design section 4.3, RM-E): buying power, and the maintenance excess and
        account type once a probe has named their fields. Those may reach a rule
        **only through ``min()`` against the ledger's own figure, never as a
        basis for sizing** -- the sandbox's $4,000,000 of buying power ``min()``s
        to the float's cash, which is why it is harmless there, and an
        unreported figure is ``None`` on the sandbox row and ``0.0`` on the live
        row. ``total_cash_balance`` itself is still display-only.

        Refreshed at most every :data:`_BALANCE_REFRESH_S`, not every cycle. It
        is display-only and moves only when we trade, so asking each minute
        would put a second network round trip on the critical path before every
        tick for a number nothing decides on.

        Never raises, and a failure does not disturb the health verdict: the
        venue answering ``list_order_open`` and not answering this is still a
        venue that is answering. The balance simply goes back to ``None``, which
        the panel renders as "not reported" rather than as $0.

        ``float(raw)`` alone would accept the strings ``"nan"`` and ``"inf"``
        without raising -- unlike :func:`_number`, this module's other numeric
        reader, which requires ``math.isfinite``. A venue that ever sent one of
        those words would have had it published as a dollar balance. The same
        finiteness check applies here, so an unreadable venue number reads as
        ``None``, never as an invented NaN or infinity.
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
            if raw is None:
                value = None
            else:
                value = float(raw)
                if not math.isfinite(value):
                    raise ValueError(f"non-finite total_cash_balance {raw!r}")
            self._balance = value
            self._balance_checked_at = self.now() if value is not None else None
            self._store_account_figures(body or {})
        except Exception as exc:
            # Unknown is not zero, and it is emphatically not the mandate.
            self._balance = None
            self._balance_checked_at = None
            self._clear_account_figures()
            log.info("webull balance unavailable (%s); the panel will say so",
                     type(exc).__name__)

    def _clear_account_figures(self) -> None:
        self._figure_buying_power = None
        self._figure_maintenance_excess = None
        self._figure_account_type = None
        self._figures_read_at = None

    def _store_account_figures(self, body: Mapping[str, Any]) -> None:
        """Keep the account figures from the balance body just read (RM-E).

        The same body :meth:`_refresh_balance` was already handed, so there is
        no request of its own. A field that is absent, blank or not a finite
        number is unknown, never zero (:func:`_number` refuses NaN and
        infinity). ``read_at`` is set only when the venue reported at least one
        figure: a body that names none is not a reading.
        """
        try:
            buying_power = _number(body, _BUYING_POWER_FIELDS)
            maintenance = _number(body, _MAINTENANCE_EXCESS_FIELDS)
            account_type = _text(body, _ACCOUNT_TYPE_FIELDS)
            reported = (buying_power is not None or maintenance is not None
                        or account_type is not None)
            read_at = self.now() if reported else None
        except Exception as exc:
            # The display balance above must not be disturbed by this reading.
            self._clear_account_figures()
            log.info("webull account figures unreadable (%s)", type(exc).__name__)
            return
        self._figure_buying_power = buying_power
        self._figure_maintenance_excess = maintenance
        self._figure_account_type = (
            account_type.lower() if account_type is not None else None)
        self._figures_read_at = read_at

    def account_figures(self) -> AccountFigures:
        """What the venue last said about the account, with unknown made explicit.

        Reads the cache :meth:`_refresh_balance` fills; it asks nobody, and it
        never raises. A reading older than :data:`ACCOUNT_FIGURES_MAX_AGE_S`
        (or dated in the future, which a clock step can cause) is unknown, not
        stale-but-usable. The two numeric figures then take this adapter's
        ``unknown_figure``: ``None`` on the sandbox row, ``0.0`` on the live
        row, with the ``*_known`` flags saying that they were not reported.

        **Nothing calls this yet.** ``Engine._account_state`` is its intended
        reader (RM-G), which must combine it with the ledger's own figure through
        ``min()`` and never use it as a sizing basis. ``Broker.account_figures``
        does not exist in ``broker/base.py`` yet either -- that file is outside
        this group -- so the engine cannot ask a simulator for one.
        """
        unknown = AccountFigures(
            buying_power=self._unknown_figure,
            maintenance_excess=self._unknown_figure,
            account_type=None,
            buying_power_known=False,
            maintenance_excess_known=False,
            read_at=None)
        try:
            read_at = self._figures_read_at
            if read_at is None:
                return unknown
            age_s = (self.now() - read_at).total_seconds()
            if not 0.0 <= age_s <= ACCOUNT_FIGURES_MAX_AGE_S:
                return unknown
            buying_power = self._figure_buying_power
            maintenance = self._figure_maintenance_excess
            return AccountFigures(
                buying_power=(buying_power if buying_power is not None
                              else self._unknown_figure),
                maintenance_excess=(maintenance if maintenance is not None
                                    else self._unknown_figure),
                account_type=self._figure_account_type,
                buying_power_known=buying_power is not None,
                maintenance_excess_known=maintenance is not None,
                read_at=read_at)
        except Exception as exc:
            log.info("webull account figures unavailable (%s)",
                     type(exc).__name__)
            return unknown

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
    def _leg_payload(self, leg: Leg, *, order_quantity: int = 1) -> dict[str, str]:
        """One option leg, as v3 wants it -- and two independent proofs of it.

        ``order_quantity`` is the order's own size, used only when
        ``webull_true_leg_quantity`` is armed (see below); ``_order_payload``
        passes ``intent.quantity``. Defaulted to 1 -- inert while the switch
        is off, which is every existing caller, this adapter's own tests
        included -- so a caller that predates this parameter needs no
        change: ``test_the_true_leg_quantity_switch_changed_orders_while_off``
        is what actually pins the off-path payload; this default only keeps
        an older call site from having to know a parameter exists that does
        nothing for it.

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
        # `webull_true_leg_quantity` (off by default, DESIGN-exits-v2-prereqs
        # §EXV-1.1): while off, this is exactly `leg.ratio`, byte for byte
        # what every payload this adapter has ever sent already carried --
        # see ``test_the_true_leg_quantity_switch_changed_orders_while_off``.
        # While on, the leg carries the true number of contracts,
        # `order_quantity * leg.ratio`, because sizing an option order from
        # the leg alone -- rather than from `quantity` at the order level --
        # is inferred from 8 of 8 orders placed against the sandbox, never
        # proven; see the switch's own docstring for why this may only be
        # turned on by an operator's hand, never by an agent or a default.
        leg_quantity = (order_quantity * leg.ratio if self._true_leg_quantity
                        else leg.ratio)
        return {**cached, "side": side, "quantity": str(leg_quantity)}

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
            "strike_price": _strike_text(strike),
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

        legs = [self._leg_payload(leg, order_quantity=intent.quantity)
               for leg in intent.legs]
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

        recovered = self._recovered.get(idempotency_key)
        if recovered is not None:
            # This decision was sent, lost, and then answered by the venue on a
            # later reconcile. What may be handed back depends on whether
            # anything executed, and `_recovered_answer` is where that is
            # decided -- never a fresh placement, either way.
            return self._recovered_answer(idempotency_key, recovered)

        if coid in self._unsettled:
            # This decision was already sent and its fate was never established.
            # Re-reading it is the only safe move: placing it again would be the
            # duplicate the whole idempotency scheme exists to refuse.
            #
            # Dated by the decision that sent it, not by this retry: the engine
            # restamps `intent.submitted_at` every cycle, and `_settle_one` --
            # the reconcile road out of this same register -- already reads the
            # context. A retry hours later filed the order under its own clock.
            context = self._unsettled_context.get(coid)
            if context is not None and context.submitted_at is not None:
                ts = context.submitted_at
            settled = self._settle_unknown(coid, intent, idempotency_key, ts)
            if settled is not None:
                return settled
            raise BrokerError(
                f"webull: order {coid} may still be live at the venue and its "
                f"state cannot be read; refusing to place a second order for "
                f"this decision")

        payload = self._order_payload(intent, coid)   # raises before placing

        if intent.legs and intent.legs[0].side is Side.BUY:
            # A contract-level refusal, because the one above is per key and
            # the entry key embeds the limit. An order this process lost may
            # have executed at the venue -- the held-open case is CANCELLED
            # with a contract filled and no price -- and those contracts are in
            # no book. The next cycle's proposal of the same contract one cent
            # higher is a new key and a new id, and it went out as a second
            # BUY_TO_OPEN beside them. Buys only: a sell of the contract is an
            # exit, and an exit reduces what is at risk. Lifts the moment the
            # register lets the id go, which reconcile does on the venue's own
            # terminal record. Raised before anything is sent, into the
            # engine's entry `except`, which records it and moves on. Only on
            # the venue's word that contracts executed (`_unsettled_on`): an
            # order lost to a timeout carries no such evidence.
            blocking = self._unsettled_on(
                {leg.quote.occ_symbol for leg in intent.legs})
            if blocking:
                raise BrokerError(
                    f"webull: {', '.join(sorted(blocking.values()))} is named "
                    f"by order {', '.join(sorted(blocking))}, which this "
                    f"process sent and whose outcome is still unsettled; it "
                    f"may already hold that contract at the venue, so no "
                    f"second buy of it is placed until the venue settles it")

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
            # Count-only, never a gate: an entry or exit's own place is
            # mandatory and must always reach the venue. Metered so the
            # 'place' endpoint's rolling budget is not left undercounted by
            # the path every entry and every exit actually takes (round 2
            # B2 -- only the protective-only surface counted before this).
            self._venue_budget.record("place")
            self._note_timing(coid, stamp="sent_at")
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
                self._note_timing(
                    coid, stamp="cancel_requested_at",
                    cancel_cause=(
                        f"the place or a poll raised {type(failure).__name__}; cancelled so "
                        f"nothing is left working" if failure is not None else
                        f"no terminal status inside the submit budget ({budget:g} s less the "
                        f"{self._cancel_reserve_s:g} s kept for the cancel); cancelled so "
                        f"nothing is left working"))
                order = self._cancel_and_confirm(
                    coid, intent, idempotency_key, ts, order, deadline)

        if order is not None and order.is_terminal:
            self._finish_timing(coid, order)
            if failure is not None:
                # Handed back all the same: a timeout on the place is not proof
                # nothing landed, and this adapter cannot tell a place that did
                # from a venue refusing a repeated id -- an answer nobody has
                # measured. The exception is the only evidence of which, and it
                # was dropped here without a line.
                log.warning(
                    "webull: place of %s raised %s: %s, and the venue then "
                    "reported a %s order under that id; it is taken as this "
                    "placement's outcome", coid, type(failure).__name__,
                    failure, order.status)
            self._record(order)
            return order

        self._remember_unsettled(coid, intent, idempotency_key, ts)
        # The original exception, in the line and in the event. Chaining it with
        # `from failure` keeps it for a debugger and for nobody who reads a log
        # or the cycle's errors, and that is how what the venue answered at
        # 16:00:06 on 6 Oct 2026 was lost. `None` is a finding too: the order
        # was placed and polled without anything raising, and still never
        # reached a terminal state inside its budget.
        cause = (
            _failure_cause(failure, (self._app_key, self._app_secret,
                                     self._account_id))
            if failure is not None else
            "nothing raised; the order never reached a terminal state inside "
            "the budget and the cancel did not confirm")
        log.error(
            "webull order %s could not be settled: it was sent, it is not "
            "terminal, and the cancel did not confirm (cause: %s). It is NOT "
            "in the book. No further order will be placed for this decision "
            "until the venue resolves it; every reconcile from here asks.",
            coid, cause)
        raise BrokerError(
            f"webull: order {coid} was sent and its outcome is unknown "
            f"(cause: {cause})"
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
            # Count-only, never a gate: an exit's own cancel is
            # risk-reducing and mandatory (round 2 B2).
            self._venue_budget.record("cancel")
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
        """Try once more to find out what became of an order we lost track of.

        Which way a terminal answer is filed depends on one fact: has
        ``reconcile`` already reported a fill on this order? The book must take
        each order's fills under one key for the order's whole life.

        **It has** (``_discovered_with_fills``). The order was still working
        with a fill on an earlier cycle, so ``Engine._book_discovered`` booked
        that fill under ``venue-fill|webull|<coid>``. It is filed the way
        :meth:`_settle_one` files one: :meth:`_recover`, under the venue's key,
        answered through :meth:`_recovered_answer`, which refuses the decision
        as spent. The next reconcile books any remainder under the same venue
        key, deduplicated against what is already there. ``_record`` here
        returned the order under the engine's key, ``Portfolio.apply_order``
        booked the same fill again under ``<engine key>:0``, and the book held
        2 against 1 executed.

        **It has not.** No fill from this order is in the book under any key,
        and nothing guarantees a later reconcile will ever list it: the history
        read covers only the venue's default window and at most
        :data:`MAX_BOOK_PAGES` pages, it is skipped when the cycle budget is
        short, and it can fail. So it is filed with :meth:`_record` and handed
        back under the engine's key, and ``apply_order`` books it now, once.
        Every later reconcile emits it through :meth:`_emit_known` under that
        same key, so ``_unbooked_deltas`` finds nothing new. Routing this case
        through ``_recover`` as well refused the decision and left a filled
        contract out of the book until history happened to list it, and for
        ever if it never did. Both roads are measured in
        ``tests/test_settle_unknown_booked_twice.py``.

        ``None`` still means the venue could not be read.
        """
        order = self._poll(coid, intent, key, ts)
        if order is None or not order.is_terminal:
            deadline = self._monotonic() + max(
                MIN_SUBMIT_BUDGET_S,
                min(self._cycle_budget_s, self._submit_budget_s))
            order = self._cancel_and_confirm(coid, intent, key, ts, order,
                                             deadline)
        if order is None or not order.is_terminal:
            return None
        self._finish_timing(coid, order)
        if coid not in self._discovered_with_fills:
            self._record(order)
            return order
        context = self._unsettled_context.get(coid)
        self._recover(coid, key, replace(
            order, idempotency_key=_reconciled_key(coid), discovered=True,
            submitted_at=context.submitted_at if context is not None
            else order.submitted_at))
        return self._recovered_answer(key, coid)

    def _poll(self, coid: str, intent: OrderIntent, key: str,
              ts: dt.datetime) -> PlacedOrder | None:
        """One ``get_order_detail``. ``None`` when it could not be read.

        Never raises: a poll that fails is one missing observation, and the
        caller's deadline decides what to do about it. Raising here would take
        the cancel down with it.
        """
        try:
            # Count-only, never a gate: `_poll` is the entry/exit poll every
            # `submit` round trip makes, and it must be metered exactly like
            # the protective surface's own detail read (round 2 B2).
            self._venue_budget.record("detail")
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
        except Exception as exc:
            # Not a refusal this adapter wrote, so something in the row broke a
            # reader -- the fill time above was one. It is still one missing
            # observation, and it is said at WARNING because nobody listed it.
            log.warning("webull poll of %s unreadable: %s: %s",
                        coid, type(exc).__name__, exc)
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
                code = _text(body, _ERROR_FIELDS)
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
        status, word = _status_of_row(row)
        if status is None:
            if word:
                # Said out loud rather than guessed. A status this code does not
                # know is treated as working, so the order gets cancelled --
                # which is the conservative direction and costs one request.
                log.warning("webull order %s reports an unrecognised status %r; "
                            "treating it as still working", coid, word)
            status = OrderStatus.SUBMISSION_UNKNOWN
        fills = self._fills_from_row(row, intent, status, ts, coid)
        if status is OrderStatus.FILLED and not fills:
            # FILLED with nothing readable to fill is not a fill. Downgraded so
            # the order stays non-terminal and gets cancelled, rather than
            # becoming a terminal order the book would record as a no-op.
            log.warning("webull order %s reports FILLED but publishes no "
                        "readable quantity or price; it is not booked", coid)
            status = OrderStatus.SUBMISSION_UNKNOWN
        elif status in _FINISHED and not fills:
            # Any other finished word -- CANCELLED is the one reachable, and the
            # FILLED guard above produces it with its own cancel -- over a row
            # that *reports* contracts executed but no price to book them at.
            # The price missing is a reason not to book the fill; it is never
            # evidence that nothing filled. Left terminal, the engine retired
            # the key on "terminal, no fills" and bought the decision again
            # while the venue held a contract no book position managed. Held
            # unsettled instead, so every reconcile asks again and no second
            # order goes out. A quantity of "0", or none at all, is untouched:
            # that is the live CANCELLED row and it must still settle. See
            # tests/test_a_cancelled_row_that_reported_a_fill_was_booked_as_
            # nothing_executed.py.
            reported = _deep_number(row, _FILLED_QTY_FIELDS)
            if reported is not None and reported > 0:
                # Remembered by id: `submit` refuses a second buy of any
                # contract this order names while it stays unsettled.
                self._executed_unpriced.add(coid)
                log.warning("webull order %s reports %s with %g filled but "
                            "publishes no readable price; nothing is booked "
                            "and it is not treated as finished", coid,
                            word or status, reported)
                status = OrderStatus.SUBMISSION_UNKNOWN
        # The venue's own order type and stop, carried onto a **placeholder**
        # intent only. A reconciled intent is the one this adapter invented so
        # the dataclass could be built -- its limit price is a cent and its
        # quantity is one -- and until now it recorded nothing at all about what
        # kind of order the venue was actually holding. A standing sell read
        # back off the open book was therefore indistinguishable from a
        # stranger's sell against our own position.
        #
        # Never merged onto a real engine intent. That intent is the record of a
        # decision the risk engine made, and the venue's description of the order
        # is not part of it; writing the venue's words into it would let a later
        # reader take them for something a rule had approved.
        if intent.meta.get("reconciled"):
            intent = replace(intent, meta={**intent.meta, **_order_shape(row)})
        if fills and (status is OrderStatus.FILLED or status in _FINISHED):
            self._say_venue_fee(row, coid, fills)
        return PlacedOrder(
            order_id=coid,
            idempotency_key=key,
            status=status,
            intent=intent,
            submitted_at=ts,
            fills=fills,
            reject_reason=_deep_text(row, ("failure_reason", "reject_reason",
                                           "msg", "message"))
            if status is OrderStatus.REJECTED else None,
            venue=self.venue,
            venue_order_id=_deep_text(row, _ORDER_ID_FIELDS),
        )

    def _fills_from_row(self, row: Mapping[str, Any], intent: OrderIntent,
                        status: OrderStatus, ts: dt.datetime,
                        coid: str | None = None) -> list[Fill]:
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

        ``fees`` come from the venue's own itemised ``orders[i].fees`` rows
        when it states any, summed by :func:`_venue_itemised_fee`, and from
        ``broker.fees`` -- venue-agnostic, reused unchanged -- only when it
        does not.

        **Corrected twice.** This docstring first said no response read here
        carries a per-fill fee, on the strength of the SDK's 297 modules never
        containing the string "fee" and none of the three order endpoints
        this adapter reads ever having returned one. A row **has** since been
        seen to carry one -- the itemised ``fees`` array, DESIGN-exits-v2-
        prereqs §EXV-1.4, measured on ``LIVE_FILLED_BUY`` -- so that claim no
        longer holds. It was then read with a guessed flat field name
        (``_VENUE_FEE_FIELDS``, never checked against a real row) that never
        matched the venue's actual nesting and silently fell back to the
        model on every live fill while its own test passed on an invented
        top-level ``"fee"`` field. :func:`_venue_itemised_fee` reads the
        measured shape instead, which is what "unknown is not zero" demands
        the moment a number stops being unknown. Modelled and measured are
        never blended inside one fill: when the row itemises a fee this **is**
        the fee, in full, replacing every modelled term rather than adding to
        it, and the fill's ``fee_basis`` is stamped ``"venue_recorded"``; only
        when it states none does the schedule -- ``MEASURED_VENUE_FEE_PER_
        CONTRACT`` included, still **inferred**, from one account-level total
        across 24 fills and never read per fill -- price it as a fallback,
        stamped ``fee_basis="modelled"``, and each path says which one it
        took in the log. Historical fills already booked under the modelled
        figure are not rewritten: this only changes what a *new* fill is
        priced from.

        **A configured commission is added to the venue's itemised fee, not
        offered as an alternative to it (EXV-4 N3, EXV-4a-FOLLOW-2).** The
        itemised ``fees`` rows are regulatory and clearing charges; the row's
        ``commission`` object is empty on every live row seen
        (:func:`_venue_states_commission`) and has never been observed
        non-empty, so it is not parsed. When a commission above zero is
        configured -- on this adapter, or through the config key -- those rows
        are not the whole fee, and booking them ``venue_recorded`` left the
        commission out: ``test_a_configured_commission_was_dropped_by_the_
        venue_fee``. So the booking is ``modelled`` and its fee is
        ``max(schedule fee, the venue's itemised fee + commission x
        contracts)`` per leg (:func:`_commission_floored_fee`), with the reason
        and the figure that set it logged on the first read. History of the
        rule, because each step was wrong in a way the previous one could not
        see: the first version replaced the venue's figure with the schedule's
        outright, and the recorded $0.08 sell booked $0.0729 at a commission
        of 0.01 (``test_a_configured_commission_lowered_the_booked_fee``); the
        second booked ``max(schedule, itemised)``, which stopped that but
        still left the commission OUT whenever the venue's figure was the
        larger one -- all 20 venue-recorded live sells booked below itemised +
        commission when replayed with one, and at 0.001 or 0.005 exactly the
        venue's $0.07 (``test_a_configured_commission_was_dropped_when_the_
        venue_figure_was_larger``). The schedule remains a floor because it
        carries every other modelled term. With no commission configured (the
        paper default) none of this runs and the booking is unchanged to the
        byte.

        **A venue figure that is not a finite number is not used.** Two
        itemised entries of ``"1e308"`` sum to ``inf``; :func:`_venue_itemised_
        fee` refuses the total, and the fill falls back to the schedule,
        labelled ``modelled`` (``test_two_huge_venue_fee_entries_summed_to_
        infinity_and_were_booked``).

        **Nor is a partly-readable itemisation (FEE-ITEMISED-PARTIAL).** One
        entry that is unreadable or negative, or a ``fees`` that is present but
        not a list, makes the whole itemisation unknown, so it is never booked
        ``venue_recorded`` (``test_an_itemised_fee_with_an_unreadable_or_
        negative_entry_was_booked_as_the_venues_own_figure``). The booking is
        ``max(schedule fee, the readable part + commission x contracts)``,
        labelled ``modelled`` (:func:`_venue_itemised_readable_part`,
        :func:`_commission_floored_fee`): the charges the venue DID state are
        known, so the fee is never below them
        (``test_the_schedule_fallback_for_a_partly_unreadable_itemisation_
        booked_below_the_readable_part_the_venue_stated``), and the part it did
        not state is neither booked as zero nor called recorded. The line says
        which figure set it: the schedule fee, or the readable part when it
        exceeded the schedule. A commission object in the row is untouched, as
        it always was (:func:`_venue_states_commission`).

        ``fee_basis`` is persisted by the ledger (``fill.fee_basis``, schema
        v11), so what priced a fill is readable after a restart.

        **A multi-leg row gets no fills.** The venue reports one average price
        per order, which on a spread is the net; applying it to every leg
        invented a cost basis and a realised P&L for each. ``_order_payload``
        refuses to *place* one for exactly that reason, so only a spread placed
        by something else can reach this, through :meth:`_describe_foreign`: it
        is described, because it exists, and it books nothing.

        A second, independent reader, :func:`_venue_reported_fees`, sets the
        venue's own figure beside whichever one was actually booked -- once per
        order (:meth:`_say_venue_fee`) -- so the two paths' agreement is a
        checked fact rather than an assumption. Both refuse a ``fees`` list
        with an unreadable or negative entry outright rather than counting
        what they can (FEE-ITEMISED-PARTIAL: the booking reader used to be the
        more tolerant of the two and booked the partial sum as
        ``venue_recorded``), and both refuse a total that is not finite, so
        they now answer ``None`` together or the same number together.

        ``repriced_estimate`` is carried through so simulator-versus-venue
        divergence is measured from the first live fill rather than discovered
        at graduation.

        ``coid``, when given, is the order the row belongs to. The per-fill fee
        line is INFO the first time an ``(order, contracts filled)`` pair is
        read and DEBUG on every later read of it: the history endpoint returns
        every past fill each cycle, and an INFO line per re-read looked like a
        new trade each minute. A call without ``coid`` (a direct read) keeps
        INFO, having nothing to key on.
        """
        quantity = _deep_number(row, _FILLED_QTY_FIELDS)
        price = _deep_number(row, _FILLED_PRICE_FIELDS)
        if quantity is None or price is None or quantity <= 0 or price <= 0:
            # Unknown is not zero, and it is certainly not a fill. An order the
            # venue says is working but whose numbers cannot be read has no
            # fills here, which leaves it non-terminal and gets it cancelled.
            return []
        contracts = int(quantity)
        if contracts <= 0:
            return []
        if len(intent.legs) > 1:
            log.warning("webull: a multi-leg order reports %g filled at %s, "
                        "which is its net; the net cannot be split across %d "
                        "legs without inventing each leg's price, so it is "
                        "described and nothing is booked from it",
                        quantity, price, len(intent.legs))
            return []
        filled_at = self._filled_at(row, ts)
        sched = schedule_for(market_date(filled_at),
                             commission=self.commission_per_contract,
                             venue_fee=self.venue_fee_per_contract)
        repriced = intent.meta.get("repriced", {}) if intent.meta else {}
        # Read once, off the row, not per leg -- the venue publishes one fee
        # for the order, not one per leg. `_order_payload` already refuses
        # every multi-leg order at placement time for exactly this reason
        # ("the venue reports one average price per order, and attributing a
        # net across legs is not a rule that has been verified"); a
        # multi-leg row can only be reached here through `_describe_foreign`
        # (a stranger's combo), which this adapter never placed and cannot
        # attribute a single total fee across either, so the same total is
        # applied to each leg rather than invented split unevenly -- the
        # pessimistic direction, and the one that never silently discards a
        # fee the venue actually charged.
        venue_fee = _venue_itemised_fee(row)
        # FEE-ITEMISED-PARTIAL. A row that itemised an entry the book could not
        # use (unreadable, negative, or a `fees` that is not a list) has no
        # venue figure -- `venue_fee` is None -- but it is not a row that
        # itemised nothing: the entries it DID state are charges that were made.
        # They are a floor under the booking (never the booking: the rest of the
        # figure is unknown and is not booked as zero), and the label stays
        # `modelled` because part of the figure is still an estimate.
        refused = venue_fee is None and _venue_itemised_entries_refused(row)
        readable = _venue_itemised_readable_part(row) if refused else None
        # EXV-4 N3. `_venue_itemised_fee` sums only the regulatory and clearing
        # rows. When a commission is configured (here or through the config
        # key, whichever stamped `sched`) those rows are not the whole fee: the
        # commission lives in the row's `commission` object, which is empty on
        # every live row seen and unparsed when not. Booking the rows as
        # `venue_recorded` would drop the commission. So the booking is modelled
        # and labelled so: the larger of the schedule, which carries the
        # commission, and the venue's itemised figure PLUS the commission
        # (`_commission_floored_fee`). Never the itemised figure alone: the
        # commission is not in it, and `max(schedule, itemised)` booked the
        # venue's sum with the commission missing whenever that was the larger
        # (EXV-4a-FOLLOW-2). Inert at the paper default of no commission.
        itemised = venue_fee
        commission_unbooked = (venue_fee is not None
                               and sched.commission_per_contract > 0)
        if commission_unbooked:
            venue_fee = None
        say = log.info
        if coid is not None:
            seen = (coid, contracts)
            if seen in self._fill_fee_said:
                say = log.debug
            else:
                self._fill_fee_said.add(seen)
        fills: list[Fill] = []
        for leg in intent.legs:
            n = contracts * leg.ratio
            notional = price * 100.0 * n
            if venue_fee is not None:
                fees = venue_fee
                fee_basis = "venue_recorded"
                say(
                    "webull: fill for %s booked at $%.4f in fees, summed "
                    "from the venue's own itemised 'fees' rows "
                    "(venue-recorded, not modelled)", leg.quote.occ_symbol,
                    fees)
            else:
                fees = (sched.buy_fees(n) if leg.side is Side.BUY
                        else sched.sell_fees(n, notional))
                fee_basis = "modelled"
                if commission_unbooked:
                    # commission_unbooked implies a stated, finite itemised fee;
                    # the `or 0.0` only keeps the arithmetic and the log call
                    # from ever raising.
                    itemised = itemised or 0.0
                    schedule_fee = fees
                    fees, set_by = _commission_floored_fee(
                        schedule_fee, itemised, sched.commission_per_contract, n)
                    commission_says = (
                        "carries a commission object of a shape never "
                        "observed" if _venue_states_commission(row)
                        else "states no commission")
                    if set_by == _FEE_SET_BY_ITEMISED_PLUS_COMMISSION:
                        say(
                            "webull: fill for %s booked at $%.4f in fees, "
                            "modelled: the venue's itemised $%.4f plus the "
                            "configured commission of $%.4f a contract on "
                            "%g contract(s), which is above the fee "
                            "schedule's $%.4f -- the venue's row %s, so its "
                            "itemised fees alone are not the whole fee",
                            leg.quote.occ_symbol, fees, itemised,
                            sched.commission_per_contract, n, schedule_fee,
                            commission_says)
                    else:
                        say(
                            "webull: fill for %s booked at $%.4f in fees, "
                            "modelled from broker.fees: the fee schedule's "
                            "own figure, which is above the venue's itemised "
                            "$%.4f with the configured commission of $%.4f a "
                            "contract on %g contract(s) added ($%.4f) -- the "
                            "venue's row %s, so its itemised fees alone are "
                            "not the whole fee",
                            leg.quote.occ_symbol, fees, itemised,
                            sched.commission_per_contract, n,
                            itemised + sched.commission_per_contract * n,
                            commission_says)
                elif refused:
                    # An entry was stated that is unreadable or negative, or a
                    # `fees` that is not a list (FEE-ITEMISED-PARTIAL): the
                    # figure is incomplete or corrupt, which is not the same
                    # fact as the row itemising nothing, nor as a sum that
                    # overflows. The booking is the schedule fee, floored at
                    # the readable part plus the configured commission -- the
                    # same `_commission_floored_fee` a recorded itemised figure
                    # goes through, so the commission rule is exactly as
                    # before -- and is labelled `modelled`, never recorded.
                    schedule_fee = fees
                    set_by = _FEE_SET_BY_SCHEDULE
                    if readable is not None:
                        fees, set_by = _commission_floored_fee(
                            schedule_fee, readable,
                            sched.commission_per_contract, n)
                    if set_by == _FEE_SET_BY_ITEMISED_PLUS_COMMISSION:
                        plus = (
                            " plus the configured commission of "
                            f"${sched.commission_per_contract:.4f} a "
                            f"contract on {n:g} contract(s)"
                            if sched.commission_per_contract > 0 else "")
                        say(
                            "webull: fill for %s booked at $%.4f in fees, "
                            "modelled: the readable part of a partial "
                            "itemisation, which exceeded the schedule fee of "
                            "$%.4f ($%.4f stated by the venue%s) -- the "
                            "venue's own row itemised an entry that is "
                            "unreadable or negative, so the rest of its "
                            "figure is unknown, is not booked as zero, and "
                            "no venue figure is booked as recorded",
                            leg.quote.occ_symbol, fees, schedule_fee,
                            readable, plus)
                    else:
                        say(
                            "webull: fill for %s booked at $%.4f in fees, "
                            "modelled: the schedule fee -- the venue's own "
                            "row itemised an entry that is unreadable or "
                            "negative, so its figure is incomplete and no "
                            "venue figure is booked as recorded; %s",
                            leg.quote.occ_symbol, fees,
                            "nothing in it was readable" if readable is None
                            else f"the readable part, ${readable:.4f}, did "
                            "not exceed it")
                else:
                    unusable = _venue_itemised_total(row)
                    if unusable is not None:
                        # Entries were stated and do not add up to a number
                        # (`_venue_itemised_fee`): not the same fact as the
                        # row itemising nothing.
                        say(
                            "webull: fill for %s booked at $%.4f in fees, "
                            "modelled from broker.fees -- the venue's "
                            "itemised fees sum to %r, which is not finite, "
                            "so no venue figure is booked",
                            leg.quote.occ_symbol, fees, unusable)
                    else:
                        say(
                            "webull: fill for %s booked at $%.4f in fees, "
                            "modelled from broker.fees -- the venue's own row "
                            "itemised none", leg.quote.occ_symbol, fees)
            fills.append(Fill(
                occ_symbol=leg.quote.occ_symbol,
                quantity=n if leg.side is Side.BUY else -n,
                price=price,
                fees=fees,
                filled_at=filled_at,
                spread_at_fill=leg.quote.spread,
                repriced_estimate=repriced.get(leg.quote.occ_symbol),
                venue=self.venue,
                fee_basis=fee_basis,
            ))
        return fills

    def _say_venue_fee(self, row: Mapping[str, Any], coid: str,
                       fills: list[Fill]) -> None:
        """Set the venue's own fee beside the booked one, once per order.

        The reader is the log, at INFO, which is the level the bot runs at.
        Once, because ``list_order_history`` returns the same filled row on
        every cycle and a line repeated each minute is a line nobody reads.

        The wording depends on what was actually booked (``fills[0].fee_basis``,
        the same for every leg of one row -- see :meth:`_fills_from_row`).
        With no commission configured it is ``"venue_recorded"`` here: both
        readers walk the same ``fees`` nesting with the same per-entry parser,
        so whenever :func:`_venue_reported_fees` returns a figure (the guard
        just above), :func:`_venue_itemised_fee` -- which refuses the same
        entries and the same non-finite total since FEE-ITEMISED-PARTIAL --
        found the same one and it is what :meth:`_fills_from_row` booked.
        The ``"modelled"`` branch **is** reached once a commission is
        configured (EXV-4 N3): the row itemises a fee, and the booked figure is
        ``max(schedule fee, itemised + commission x contracts)``
        (EXV-4a-FOLLOW-2), labelled modelled. The line then names the figure
        that actually set it -- the fee schedule's own, or the venue's itemised
        sum plus the configured commission -- re-derived by
        :meth:`_fee_set_by` from the same rule, and states the difference. It
        used to say "from the fee schedule" whichever won, which was false
        whenever the venue's own sum (plus the commission) was the larger.
        Where the booked figure cannot be reproduced it claims no source. It is
        also the defensive check that were the two readers ever to diverge,
        this method would be quietly wrong instead of loudly so.
        """
        if coid in self._venue_fee_said:
            return
        reported = _venue_reported_fees(row)
        if reported is None:
            return
        self._venue_fee_said.add(coid)
        booked = sum(f.fees for f in fills)
        contracts = sum(abs(f.quantity) for f in fills)
        if fills and fills[0].fee_basis == "venue_recorded":
            log.info("webull order %s: the venue reports fees of $%.4f on %d "
                     "contract(s); the book charges the same figure, read "
                     "from this same row (venue-recorded, not modelled).",
                     coid, reported, contracts)
            return
        set_by = self._fee_set_by(fills, reported, booked)
        if set_by == _FEE_SET_BY_ITEMISED_PLUS_COMMISSION:
            log.info("webull order %s: the venue reports fees of $%.4f on %d "
                     "contract(s); the book charges $%.4f: that figure plus "
                     "the configured commission, which is above the fee "
                     "schedule's own (modelled, because the commission is "
                     "configured and not read from the venue). The booked "
                     "figure stands and the difference of $%+.4f is the "
                     "commission, recorded here, not reconciled.",
                     coid, reported, contracts, booked, booked - reported)
        elif set_by == _FEE_SET_BY_SCHEDULE:
            log.info("webull order %s: the venue reports fees of $%.4f on %d "
                     "contract(s); the book charges $%.4f from the fee "
                     "schedule, whose venue charge is inferred. The booked "
                     "figure stands and the difference of $%+.4f is recorded "
                     "here, not reconciled.", coid, reported, contracts,
                     booked, booked - reported)
        else:
            # The booked figure cannot be reproduced from the schedule and the
            # row, so no source is claimed for it: the line says so loudly
            # rather than guessing in either direction.
            log.info("webull order %s: the venue reports fees of $%.4f on %d "
                     "contract(s); the book charges $%.4f (modelled), a "
                     "figure this note could not reproduce from the "
                     "schedule and the row, so it does not say what set it. "
                     "The difference of $%+.4f is recorded here, not "
                     "reconciled.", coid, reported, contracts, booked,
                     booked - reported)

    def _fee_set_by(self, fills: list[Fill], reported: float,
                    booked: float) -> str | None:
        """Which figure set a modelled booking, re-derived, or ``None``.

        Re-derived from the same schedule and the same
        :func:`_commission_floored_fee` the booking used, so the note cannot
        drift from the rule. ``None`` -- claim nothing -- unless the re-derived
        fee reproduces what was booked, and on any error: this runs on the order
        read path and a log line must never be the thing that raises.
        """
        try:
            if len(fills) != 1:
                return None
            fill = fills[0]
            n = abs(fill.quantity)
            sched = schedule_for(market_date(fill.filled_at),
                                 commission=self.commission_per_contract,
                                 venue_fee=self.venue_fee_per_contract)
            if sched.commission_per_contract <= 0:
                return None
            schedule_fee = (sched.buy_fees(n) if fill.quantity > 0
                            else sched.sell_fees(n, fill.price * 100.0 * n))
            fee, set_by = _commission_floored_fee(
                schedule_fee, reported, sched.commission_per_contract, n)
            return set_by if abs(fee - booked) <= 1e-9 else None
        except Exception:
            log.debug("webull: could not re-derive what set the booked fee",
                      exc_info=True)
            return None

    @staticmethod
    def _filled_at(row: Mapping[str, Any], fallback: dt.datetime) -> dt.datetime:
        """The venue's fill time, always timezone-aware.

        A naive stamp is an error, not a default-to-UTC: ``market_date`` reads
        this to decide which session's budget and which day's realised P&L the
        fill belongs to, and a guessed zone is how an evening ends up filed
        under tomorrow. Anything that cannot be read as an aware instant falls
        back to the engine's own clock, which is authoritative and known.
        """
        raw = _deep_text(row, _FILLED_TIME_FIELDS)
        if not raw:
            return fallback
        text = raw.replace("Z", "+00:00")
        try:
            # **An all-digit stamp is an epoch, and it is read as one first.**
            # Python 3.12's `fromisoformat` accepts some 13-digit strings as a
            # basic-format date: "1789011261924" is 1789-01-12 19:24, naive, so
            # a live epoch-millisecond fill time fell to the "no zone" branch
            # and was replaced by the caller's clock -- about 1% of instants
            # through 2026, measured by the audit. A discovered fill was then
            # filed under the day it was found rather than the day it filled.
            if raw.strip().isdigit():
                raise ValueError("an epoch, not a calendar date")
            parsed = dt.datetime.fromisoformat(text)
        except ValueError:
            try:
                epoch = float(raw)
            except (TypeError, ValueError):
                return fallback
            # Milliseconds if it is far too large to be seconds.
            if epoch > 1e11:
                epoch /= 1000.0
            # **A number is not an instant until the calendar can hold it.**
            # "0" is 1970, a microsecond stamp is the year 58695, "nan" and
            # "inf" are not years at all -- and each one raised a ValueError or
            # OverflowError that no caller catches, out of `_poll` inside
            # `submit`'s `finally` and out of `reconcile`, which gates every
            # cycle after a restart. None has been seen live; the live stamp is
            # milliseconds and is read above. Unreadable means the engine's
            # clock, exactly as it already did for an unparseable string.
            if not math.isfinite(epoch) or epoch <= 0:
                return fallback
            try:
                parsed = dt.datetime.fromtimestamp(epoch, dt.UTC)
            except (ValueError, OverflowError, OSError):
                return fallback
        if parsed.tzinfo is None:
            log.warning("webull sent a fill time with no zone (%r); the "
                        "engine's own clock is used instead", raw)
            return fallback
        try:
            # The market's date, not the UTC one: that is what
            # `schedule_for(market_date(...))` is asked about next, and 02:00
            # UTC on New Year's Day is still the old year in New York.
            day: dt.date | None = market_date(parsed)
        except (ValueError, OverflowError):
            day = None
        if day is None or day < _EARLIEST_FEE_DATE:
            # A fill before the first fee schedule this system knows is a fill
            # it has no price for -- and no account that could have made it.
            log.warning("webull sent a fill time of %r, before any fee "
                        "schedule this system holds; the engine's own clock "
                        "is used instead", raw)
            return fallback
        if day > _LATEST_PLAUSIBLE_FILL_DATE:
            # Named after the mistake it fixes:
            # ``test_a_millisecond_epoch_dated_a_fill_in_the_year_2286``.
            # ``epoch > 1e11`` is the only test this function makes to decide
            # milliseconds from seconds, and a raw value between 1e10 and
            # 1e11 fails it in the dangerous direction: read as *seconds* it
            # is a date around the year 2286, which is well past
            # ``_EARLIEST_FEE_DATE`` and so sails straight through the guard
            # above and is accepted as a real fill.
            #
            # Checked against a fixed, absolute ceiling -- **not** against
            # ``fallback``. ``fallback`` is not reliably "now": the
            # unsettled-recovery path passes the *decision's own submission
            # stamp*, which can genuinely be a session or more before a fill
            # the venue reports later, and a fill dated even a day past that
            # stamp is completely ordinary, not evidence of a misread unit
            # (``test_a_recovered_fill_was_dated_by_the_cycle_that_found_it``,
            # which a relative "close to fallback" bound broke outright). A
            # bound decades wide, anchored to nothing that varies per call,
            # is what actually distinguishes "a fill dated next year" from
            # "a fill dated three centuries from now".
            log.warning("webull sent a fill time of %r, which parses to %s -- "
                        "past %s, the latest date this system will treat as a "
                        "real fill; the epoch unit was likely misread, and "
                        "the engine's own clock is used instead",
                        raw, parsed.isoformat(), _LATEST_PLAUSIBLE_FILL_DATE)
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
        # `not is_terminal`, not only `None`. `_cancel_and_confirm` returns the
        # last view it read when the deadline passes, and it is handed a real
        # order here, so it never returns None: the old `is None` guard was
        # dead, and a cancel the venue never confirmed came back as a working
        # order that `Engine._cancel_remainder` logged as "cancelled".
        #
        # Raised, and nothing else changes. `_cancel_remainder` catches it and
        # records it in the cycle's errors, which is its contract. `_orders`
        # keeps the order the engine holds, under the engine's key, so
        # `reconcile` goes on reporting it from the venue's row through
        # `_emit_known`. It is NOT put in the unsettled register: settling from
        # there goes through `_recover` under the venue's key, and the engine
        # has already booked this order's fills under its own, so the same
        # fills would be booked twice.
        if settled is None or not settled.is_terminal:
            raise BrokerError(
                f"webull: cancel of {order_id} could not be confirmed; the "
                f"venue last reported it "
                f"{settled.status.value if settled is not None else 'unreadable'}"
                f" and it may still be working")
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

    # -------------------------------------------------------- the standing sell
    #
    # One venue-resident protective sell per open position, so a position still
    # closes when this machine does not.
    #
    # **Why any of this exists.** Every exit in `tbot.risk.exits` is a rule this
    # process evaluates in memory, once a cycle. Nothing closes a position if
    # the process is not running: not a crash, not a deploy, not a laptop that
    # sleeps. The position stays open against a universe that decays 9% to 94% a
    # day -- half the premium to time alone in 0.5 to 5.3 days, before any
    # adverse move -- towards an expiry that is worthless, because every
    # contract under the $150 cap is out of the money.
    #
    # **Four deliberate differences from `submit`, and each is the opposite of
    # something `submit` does on purpose.**
    #
    # 1. `submit` polls to terminal and cancels in a `finally`, so that nothing
    #    is left working. These leave an order working: that is the feature.
    #    There is no poll loop and no cancel anywhere in `protect` or
    #    `reprice_protection`, and a cancel in a `finally` here would undo the
    #    whole thing on the cycle it was built.
    # 2. `submit` is identified by the engine's idempotency key, which embeds the
    #    limit price. The standing sell is identified by the *position*, so a
    #    ratchet amends one order rather than adding a second.
    # 3. `submit` refuses a second placement of a decision it lost track of.
    #    These refuse a second placement of a protection whose state is anything
    #    other than positively "nothing is resting under this id".
    # 4. `submit` raises when the outcome cannot be established. These return
    #    `ProtectionState.UNKNOWN`, which forbids placing, amending and
    #    cancelling alike, and leaves the next cycle to ask again.
    #
    # **None of these is on the `Broker` ABC**, on the precedent `health` sets.
    # A broker that has them is on the far side of a socket; a broker that has
    # none *is this process*, and a protective order inside the simulator would
    # not survive this process dying and must not pretend to. The engine
    # duck-types `hasattr(broker, "protect")`.
    #
    # **Nothing here is gated by a halt, a budget or a kill switch, and that is
    # not an oversight.** Every one of those gates OPENING. A SELL_TO_CLOSE at
    # the venue is the risk reduction they exist to permit, and a halt that
    # cancelled the standing sells would take the desk's protection off at
    # exactly the moment it decided things were going badly.
    def _protective_coid(self, occ_symbol: str, opened_at: dt.datetime,
                         gen: int = 0) -> str:
        """The id this process places/reads/amends/cancels THIS position's
        standing sell under -- the single place every protective method below
        computes it, so all of them agree on the same 32 characters.

        webull-2#8. Always computes ``base.protective_client_order_id`` first
        -- which validates ``venue``, ``occ_symbol``, ``opened_at`` and
        ``gen``, and raises on a naive ``opened_at`` -- so that validation
        fires whether the switch is armed or not, exactly as it always has.

        Off (the default), returns that id unchanged: byte for byte what
        every existing caller and test already computes and expects. Armed
        via :data:`WEBULL_SESSION_SCOPED_PROTECTIVE_COID_KEY`, folds in
        :func:`_protective_session` of ``self.now()`` through
        :func:`_sessioned_protective_client_order_id` -- the *close-aware*
        session, not the bare calendar date -- so a placement made after
        this position's DAY order has expired, same session close or a
        later calendar day alike, never recomputes the id that now-dead
        order was placed under. ``resting_sell_on`` remains the backstop
        against a duplicate under *any* spelling of the id, on either side of
        this switch, exactly as it already is for the gen/legacy split.
        """
        coid = protective_client_order_id(self.venue, occ_symbol, opened_at, gen)
        if not self._session_scoped_protective_coid:
            return coid
        return _sessioned_protective_client_order_id(
            self.venue, occ_symbol, opened_at, gen, _protective_session(self.now()))

    def protect(self, occ_symbol: str, quantity: int, opened_at: dt.datetime,
                stop_price: float | None,
                limit_price: float | None, *, gen: int = 0) -> Protection:
        """Place the standing sell and **leave it working at the venue**.

        The opposite of :meth:`submit`, in its own words: ``submit`` "places,
        polls until the venue says terminal or the budget runs out, cancels at
        the budget, and **never returns a non-terminal order**". This places one
        order and deliberately returns it **working** -- unpolled, uncancelled,
        and meant to still be there when this process is not. An order returned
        from here must never reach ``Engine._cancel_remainder``; it is a
        :class:`Protection` and not a :class:`PlacedOrder` precisely so that it
        cannot, because that method reads ``order_id``, ``is_terminal`` and
        ``intent`` and a ``Protection`` has none of them.

        **The stop rests, not the target.** A late take-profit is
        self-correcting -- the position is still worth something and the next
        cycle sells it. A late stop is not.

        Refuses, before anything is sent, when:

        * the feature is switched off -- then this is a no-op returning ``NONE``;
        * the quantity is not positive;
        * either price is missing, not finite, or not above zero;
        * the limit is above the stop, which is an order that can never fill and
          would report itself WORKING while the position was naked;
        * the OCC symbol cannot be reproduced, or names a non-standard root;
        * or the venue is not positively holding nothing under this id --
          including when it could not be asked, because the cure for "naked" is
          to place a sell, and doing that on top of one already resting leaves
          the account short an option it does not own after the first fills.

        Never raises for a venue failure. A place that timed out is not evidence
        that nothing reached the venue, so the answer is ``UNKNOWN``: it forbids
        placing a second one, and the next cycle's read of the open book settles
        it. Raising instead would take down the in-process exits that are the
        only protection there is while this one is being established.

        ``gen`` names which **generation** of this position's standing sell is
        being placed -- 0 for the first one, advancing by one on every later
        placement (never on a ratchet: see
        :func:`tbot.broker.base.protective_client_order_id`). The caller owns
        the counter; this method only digests whatever it is given. Defaulted
        to 0 so every caller that only ever places once needs no change.

        **Corrected (EX-B N1).** This paragraph used to claim that defaulting
        ``gen`` to 0 made every construction that predates the generation
        parameter "keep the id it always computed". That is false: before
        ``gen`` existed, the digest carried no ``|g`` suffix at all --
        ``f"protect|{venue}|{occ}|{opened_at.isoformat()}"`` -- and gen 0's
        digest today always appends ``|g0``. Those are two different
        32-character ids for the same position's first standing sell, so a
        process that armed protection before this parameter existed placed a
        real order under the **old** id, and every reader here that now asks
        about "generation 0" asks under the **new** one and finds nothing.
        :meth:`adopt_protection` is what closes that gap: it also asks about
        the pre-generation id (:func:`_legacy_protective_client_order_id`),
        so an order the old code placed is read as this position's own rather
        than as a stranger's or as absent. See
        ``test_a_stop_placed_by_the_old_code_was_read_as_a_strangers_order``.
        """
        coid = self._protective_coid(occ_symbol, opened_at, gen)
        # Computed before the switch is consulted, so a naive `opened_at` raises
        # whether the feature is armed or not. The id digests the *spelling* of
        # that stamp; an unzoned one read back as Eastern gives one position two
        # identities and two standing sells, and the day the switch is turned on
        # is not the day to discover it.
        if not self._protective_enabled:
            return self._disarmed(coid)

        if int(quantity) <= 0:
            return self._protective_refusal(
                coid, f"a quantity of {quantity!r} protects nothing")
        prices = self._protective_prices(coid, stop_price, limit_price)
        if prices is None:
            return self._reading(coid, ProtectionState.UNKNOWN)
        stop, limit = prices
        try:
            contract = self._protective_contract(occ_symbol)
        except BrokerError as exc:
            return self._protective_refusal(coid, str(exc))

        if coid in self._protective_filled:
            return self._protective_refusal(
                coid, "this protection has already filled; a second sell under "
                      "the same id would be short an option the account no "
                      "longer owns",
                state=ProtectionState.FILLED)

        refused = self._protective_refused.get(coid)
        if refused is not None:
            refused_at, reason = refused
            waited = (self.now() - refused_at).total_seconds()
            if waited < PROTECTIVE_REFUSAL_COOLDOWN_S:
                return self._protective_refusal(
                    coid, f"the venue refused this standing sell {waited:.0f}s "
                          f"ago ({reason}); it is not sent again until "
                          f"{PROTECTIVE_REFUSAL_COOLDOWN_S:.0f}s have passed")
            self._protective_refused.pop(coid, None)

        # ONE read of the open book serves both questions below. This used to
        # be two separate `list_order_open` round trips inside one `protect()`
        # call -- `protection_state` made its own, unsupplied, and then this
        # method made a second for the backstop -- which meant the open-order
        # list was read once *per position, per method call* rather than once
        # per cycle: `reconcile` already reads it once for the whole cycle
        # (see `last_open_rows`), and `_arm_protection` calling `protect` for
        # N new positions on one cycle would cost N-1 calls nobody needed,
        # against a production limit of 2 calls per 2 seconds on this exact
        # endpoint (F2). Test:
        # `test_the_open_order_list_was_read_once_per_position_per_cycle`.
        rows, read_ok = self._read_open_rows()
        standing = self.protection_state(occ_symbol, opened_at, open_rows=rows,
                                         gen=gen)
        if not standing.may_place:
            log.info("webull: no standing sell placed for %s; the venue says "
                     "%s", coid, standing.state)
            return standing

        # THE BACKSTOP, and it is not redundant with the check above.
        #
        # `protection_state` matches the venue's open orders on our client order
        # id, which is a digest of `protect|{venue}|{occ}|{opened_at}|g{gen}`.
        # Matching on it is matching on a *spelling*, and two things defeat a
        # spelling: the same instant handed in as `11:00-04:00` and
        # `15:00+00:00` digests to two different ids, and a row carrying our
        # own id under a field name outside `_PROTECTION_ID_FIELDS` reads as no
        # match at all. Either one yields state NONE, may_place True, and a
        # second full-size sell against a position that can only be sold once.
        #
        # Two resting sells on a one-lot is a naked short this codebase cannot
        # close -- `Portfolio.apply_fill` refuses the second sale, so the venue
        # and the book diverge permanently and silently. It is the failure that
        # killed all four designs considered before this one, and it must not
        # depend on getting a field name right. Test:
        # `test_two_resting_sells_on_one_lot_went_short`.
        #
        # So this asks the cruder question no spelling can dodge, and it is
        # deliberately asymmetric: a false positive costs one skipped protective
        # order and is reported; a false negative is a naked short.
        resting = resting_sell_on(occ_symbol, rows, ok=read_ok)
        if resting is None:
            return self._protective_refusal(
                coid, "the venue's open orders could not be read, and an "
                      "unread book is not an empty one; no standing sell was "
                      "placed",
                state=ProtectionState.UNKNOWN)
        if resting:
            return self._protective_refusal(
                coid, f"the venue is already holding a sell against "
                      f"{occ_symbol}; a second would be short an option the "
                      f"account does not own")

        payload = self._protective_payload(contract, coid, quantity, stop, limit)
        # Metered, never gated (EX-B N4): placing the standing sell is
        # mandatory -- it is the one exit that does not need this process
        # alive -- so `_VenueBudget` only ever counts this call, exactly like
        # `open_list` and `detail`'s risk-reducing reads, and counted before
        # the call resolves so a failure counts too.
        self._venue_budget.record("place")
        try:
            resp = self._api().place_order(self._account_id, [payload])
        except Exception as exc:
            # It may exist. `_unsettled` is deliberately not touched: that set
            # drives `submit`'s refusal to re-place a decision, and a protective
            # order needs no such register because its identity is a function of
            # the position. The next cycle computes the same 32 characters and
            # reads the open book under them.
            log.error("webull: the standing sell %s was sent and the venue did "
                      "not answer (%s: %s); it may be resting. Nothing further "
                      "will be placed for this position until a read succeeds.",
                      coid, type(exc).__name__, exc)
            return self._reading(coid, ProtectionState.UNKNOWN)
        reading = self._protection_from_answer(resp, coid, "place")
        # The payload's own numbers, not the arguments: both prices are rounded
        # on the way out, and a log line that reported the request rather than
        # what was sent is how a rounding bug stays invisible.
        log.warning("webull: a standing sell was sent for %s -- %s contracts, "
                    "stop %s, limit %s, DAY so it dies at the close. The venue "
                    "reports it %s.",
                    coid, payload["quantity"], payload["stop_price"],
                    payload["limit_price"], reading.state)
        return reading

    def reprice_protection(self, occ_symbol: str, opened_at: dt.datetime,
                           stop_price: float | None,
                           limit_price: float | None, *, gen: int = 0,
                           confirm_by_detail: bool = False) -> Protection:
        """Ratchet the resting stop, **and leave the order working**.

        Like :meth:`protect` and unlike :meth:`submit`, this returns a WORKING
        order on purpose and neither polls nor cancels.

        **One id, one atomic operation.** The venue's REPLACE endpoint, never
        cancel-then-place. Between a cancel and a place the position is naked,
        and if the place then fails it stays naked with nobody watching -- which
        is the failure this whole feature exists to remove, reintroduced by the
        act of tightening a stop. The client order id carries no price for
        exactly this reason: the same 32 characters address the order before and
        after the ratchet.

        Amends only an order the venue is positively holding. ``NONE`` and
        ``TERMINAL`` mean there is nothing to replace and are the caller's cue to
        call :meth:`protect`; ``UNKNOWN`` is nobody's cue to do anything.

        Two refusals beyond the obvious, both of which stop the ratchet and
        leave the stop where it is -- which is the right thing to lose:

        * **A stop is never walked down.** Raising a stop locks in more of a
          move; lowering one widens the loss the position may take. A transport
          that quietly does that on request is a gate that can be loosened from
          upstream without anyone deciding to, and on a live account the cost of
          a wrong trade outranks the cost of a missed one.
        * **An unpublished resting quantity refuses.** A replace carries the
          whole order, size included, and the size it must carry is what is
          *resting*, not what was sent. A protective order that has partially
          filled rests for less than it was placed for, and a replace that
          restored the original size would be selling contracts the account no
          longer owns. ``ProtectionState.WORKING`` covers a partial fill, so
          there is no way to tell the two apart from a status word alone.

        ``confirm_by_detail``, off by default so every existing caller keeps
        the behaviour it had, asks for a genuine **read-back** of the result
        rather than trusting the replace call's own response body.

        **The mistake this guards, named for the test that catches it:**
        ``test_a_replace_was_confirmed_on_the_http_status_alone``. A REST
        ``replace`` response that comes back HTTP 200 with a body that merely
        *echoes* the request is not evidence the amend was actually applied --
        F4 states plainly that whether replace even changes an option
        stop-limit's price fields has never been measured. Trusting that echo
        as the new resting state would report a stop as raised when the venue
        may have silently kept the old one. With ``confirm_by_detail=True``
        this method, once the replace call itself succeeds, asks a second and
        genuinely independent question -- :meth:`protective_order_detail`,
        Path 2 in the design's terms -- and returns *that* answer rather than
        the echo. A read-back that could not be made (the shared endpoint
        budget is tight, or the read itself fails) comes back ``UNKNOWN``
        rather than falling back to the untrusted echo, because an unconfirmed
        ratchet is exactly the case the next cycle's open-list read exists to
        settle.

        Left off, the echoed reading is still returned, exactly as before --
        this parameter is additive, and wiring a caller to set it is future
        work for the engine, not this adapter.
        """
        coid = self._protective_coid(occ_symbol, opened_at, gen)
        if not self._protective_enabled:
            return self._disarmed(coid)

        prices = self._protective_prices(coid, stop_price, limit_price)
        if prices is None:
            return self._reading(coid, ProtectionState.UNKNOWN)
        stop, limit = prices
        try:
            contract = self._protective_contract(occ_symbol)
        except BrokerError as exc:
            return self._protective_refusal(coid, str(exc))

        rows, read_ok = self._read_open_rows()
        standing = self.protection_state(occ_symbol, opened_at, gen=gen,
                                         open_rows=rows if read_ok else None)
        if not standing.is_protected:
            log.info("webull: nothing to reprice under %s; the venue says %s",
                     coid, standing.state)
            return standing
        partial = self._partly_filled(rows or [], coid)
        if partial is not None:
            # The docstring above promised this refusal and nothing enforced
            # it: `standing.quantity` is the order's size, not what rests, so a
            # stop of 2 with 1 filled was replaced carrying "2" -- a sell of 2
            # against 1 held if the venue takes a replace's quantity as the new
            # open size. Refused on positive evidence of a fill only: every live
            # resting stop carried `filled_quantity "0"` and must keep
            # ratcheting.
            log.warning(
                "webull: the standing sell %s has partly filled (%s); a "
                "replace carries the whole order's size, so it is not repriced "
                "and the stop stays where it is", coid, partial)
            return standing
        if standing.quantity is None:
            log.warning(
                "webull: the venue publishes no resting quantity for the "
                "standing sell %s, so it cannot be repriced without inventing "
                "the size of the account's protection. The stop stays where it "
                "is.", coid)
            return standing
        if standing.stop_price is not None and stop < standing.stop_price:
            log.error(
                "webull: refusing to move the standing sell %s from a stop of "
                "%.2f down to %.2f. A protective stop ratchets one way; "
                "widening one is a decision to risk more, and it is not a "
                "decision a transport makes. Release and place a new one if it "
                "is really meant.", coid, standing.stop_price, stop)
            return standing
        if (standing.stop_price is not None and standing.limit_price is not None
                and abs(standing.stop_price - stop) < 5e-4
                and abs(standing.limit_price - limit) < 5e-4):
            # A reprice that changes nothing is not sent. It is one round trip
            # per position per cycle against a venue that has already produced
            # 157 budget breaches in a session, and every replace is a chance
            # for the order to come back rejected instead of amended.
            return standing

        # Gated, unlike `place` and `cancel` above and below (EX-B N4): a
        # ratchet is optional -- the stop it tightens is already resting and
        # already protecting the position -- so it is the one call this
        # section's budget is allowed to refuse, named after the mistake it
        # fixes: `test_a_ratchet_replace_ignored_the_budget`. Before this, the
        # replace endpoint was spent with no budget check at all, which is
        # exactly the failure `_VenueBudget`'s own docstring describes for
        # `detail` -- an optimisation that can starve the exit sharing this
        # endpoint of the room it needs this same minute.
        if not self._venue_budget.allow("replace", risk_reducing=False):
            log.warning(
                "webull: the replace budget for %s is at or past its "
                "optional threshold; this ratchet is deferred rather than "
                "spending room an exit's own place or cancel may need this "
                "same minute. The stop stays where it is.", coid)
            return standing
        self._venue_budget.record("replace")
        payload = self._protective_payload(
            contract, coid, standing.quantity, stop, limit)
        try:
            resp = self._api().replace_order(self._account_id, [payload])
        except Exception as exc:
            log.error("webull: the ratchet of %s was sent and the venue did not "
                      "answer (%s: %s); the order that was resting may be "
                      "amended, unchanged, or gone.",
                      coid, type(exc).__name__, exc)
            return self._reading(coid, ProtectionState.UNKNOWN)
        echoed = self._protection_from_answer(resp, coid, "replace")
        if not confirm_by_detail:
            return echoed
        # The replace call itself answered -- but not with evidence, only with
        # an echo. `_protective_order_detail_by_id` is a second, independent
        # question, on a different endpoint (Path 2), and it is what this
        # method actually trusts. `risk_reducing=False`: a ratchet is optional,
        # so it is the caller this shared budget is allowed to refuse -- an
        # exit's own confirmation, always `risk_reducing=True`, is never held
        # back by it. See `_VenueBudget` and
        # `test_a_trail_ratchet_spent_the_budget_an_exit_needed`.
        #
        # `generation_accepted=True` (round 2 N2): the replace call above did
        # not raise, so the venue was just handed this exact id. A 417
        # "Order not present" on this read-back is therefore never TERMINAL
        # -- see `_protective_order_detail_by_id`.
        return self._protective_order_detail_by_id(
            coid, risk_reducing=False, generation_accepted=True)

    def release_protection(self, occ_symbol: str,
                           opened_at: dt.datetime, *,
                           gen: int = 0) -> Protection:
        """Withdraw the standing sell, and say so only once the venue agrees.

        Called when this process means to close the position itself. The order
        of operations is what matters: an unconfirmed cancel leaves a sell that
        can still fill beside our own, and two sells against one long contract
        is a naked short after the first fills. So the answer is what the open
        book says **after** the cancel -- a venue still reporting the order comes
        back WORKING, and the caller waits a cycle rather than selling into it.

        One read, not a poll loop. A ``PENDING_CANCEL`` is still ``WORKING``,
        which is the answer that makes the caller wait.

        Never cancels on ``UNKNOWN``. A cancel sent on no evidence is bad
        enough; the caller reading the answer as "unprotected, free to sell" is
        worse.

        This is the **armed** release, gated on ``protective_orders_enabled``
        like every other method here. See :meth:`cancel_protective` for the
        one that is not -- a cancel only ever reduces risk, so it must still be
        possible to withdraw an order this adapter placed while it was armed
        even after the switch has since been turned off.
        """
        coid = self._protective_coid(occ_symbol, opened_at, gen)
        if not self._protective_enabled:
            return self._disarmed(coid)

        standing = self.protection_state(occ_symbol, opened_at, gen=gen)
        if not standing.is_protected:
            return standing
        # Metered, never gated (EX-B N4): a cancel only ever reduces what is
        # at risk, so `_VenueBudget` counts it beside `place` and `open_list`
        # but never refuses it -- counted before the call resolves so a
        # failure counts too.
        self._venue_budget.record("cancel")
        try:
            self._api().cancel_order(self._account_id, coid)
        except Exception as exc:
            log.error("webull: the standing sell %s could not be cancelled "
                      "(%s: %s); it may still be resting, so the position must "
                      "not be sold on this cycle",
                      coid, type(exc).__name__, exc)
            return self._reading(coid, ProtectionState.UNKNOWN)
        confirmed = self.protection_state(occ_symbol, opened_at, gen=gen)
        if confirmed.is_protected:
            log.warning("webull: the standing sell %s was asked to cancel and "
                        "the venue still reports it %s; the position is not "
                        "free to sell yet", coid, confirmed.state)
            return confirmed
        if confirmed.may_place:
            # Gone from the open book is what a CANCELLED order looks like --
            # and what a FILLED one looks like too. A stop that executed between
            # the read above and the cancel read NONE here, `may_place`, and the
            # exit went out for contracts the stop had already sold. So the
            # venue is asked about this id, and its answer decides.
            return self._release_outcome(coid, confirmed)
        return confirmed

    def cancel_protective(self, occ_symbol: str, opened_at: dt.datetime, *,
                          gen: int = 0) -> Protection:
        """Withdraw one generation of a standing sell, **even while disarmed**.

        Named after the mistake it fixes:
        ``test_a_disarmed_adapter_could_not_withdraw_its_own_stop``. Every
        other protective method opens with ``if not self._protective_enabled:
        return self._disarmed(coid)`` -- a no-op, on purpose, because *placing*
        a standing sell is exactly the action the switch exists to gate. Before
        this method existed, :meth:`release_protection` opened the same way,
        which meant turning the switch off did not withdraw a single order:
        anything already resting from an earlier armed session stayed exactly
        where it was, covered only until its DAY order expired at the close,
        naked from the next session on, and there was nothing in the log to
        say so -- (DESIGN-exits-v2 §1.9): "the switch-off path only makes
        exits wait on an orphan and nothing ever withdraws it."

        A cancel can only ever reduce what is at risk, so it is the one
        protective action that must work whether the switch is on or off.
        This method therefore reads and writes the venue directly, bypassing
        :meth:`protection_state` and :meth:`release_protection`'s own switch
        check, but keeps every other safeguard those methods hold: it never
        cancels on an unreadable book, and it confirms the cancel against a
        fresh read before saying so, the same asymmetry
        :meth:`release_protection` uses armed.
        """
        coid = self._protective_coid(occ_symbol, opened_at, gen)
        standing = self._protection_by_id_ignoring_switch(coid)
        if not standing.is_protected:
            return standing
        # Metered, never gated -- see `release_protection`'s identical
        # comment. This is the same endpoint whether the switch that guards
        # *placing* is on or off; withdrawing is never optional here either.
        self._venue_budget.record("cancel")
        try:
            self._api().cancel_order(self._account_id, coid)
        except Exception as exc:
            log.error("webull: the standing sell %s could not be withdrawn "
                      "while disarmed (%s: %s); it may still be resting",
                      coid, type(exc).__name__, exc)
            return self._reading(coid, ProtectionState.UNKNOWN)
        confirmed = self._protection_by_id_ignoring_switch(coid)
        if confirmed.is_protected:
            log.warning("webull: %s was asked to cancel while disarmed and the "
                        "venue still reports it %s", coid, confirmed.state)
        return confirmed

    def _protection_by_id_ignoring_switch(self, coid: str) -> Protection:
        """One fresh reading of ``coid``, regardless of the switch.

        The primitive :meth:`cancel_protective` is built on. It duplicates the
        two lines of :meth:`protection_state`'s body that read the venue,
        rather than calling that method, because :meth:`protection_state`
        computes the id itself from ``(occ_symbol, opened_at, gen)`` and opens
        with the switch check this one method must not have.
        """
        read_at = self.now()
        rows, ok = self._read_open_rows()
        return self._latch(protection_from_rows(
            coid, rows, read_at, ok, venue=self.venue))

    def _release_outcome(self, coid: str, gone: Protection) -> Protection:
        """What became of a standing sell that has left the open book.

        FILLED -- or any contract executed, which a CANCELLED row with a fill
        also says -- is FILLED, and latched. A finished order with nothing
        executed is gone. A detail that still reports it working is UNKNOWN:
        two reads disagree, and the exit waits a cycle.

        A detail that cannot be read keeps the open book's answer, and that is
        a stated choice. UNKNOWN would hold the exit for one cycle and buy
        nothing: on the next cycle the order is absent from the open book, so
        :meth:`release_protection` returns before it cancels and the answer is
        ``NONE`` either way.
        """
        try:
            rows = self._order_rows(self._body(
                self._api().get_order_detail(self._account_id, coid)))
        except Exception as exc:
            log.warning("webull: the standing sell %s left the open book after "
                        "its cancel and could not be read by id (%s: %s); "
                        "taken as released on the open book's word",
                        coid, type(exc).__name__, exc)
            return gone
        want = coid.lower()
        mine = [r for r in rows
                if (_deep_text(r, _CLIENT_ID_FIELDS) or want).strip().lower()
                == want]
        if len(mine) != 1:
            log.warning("webull: the standing sell %s left the open book and "
                        "its detail answered %d matching row(s); taken as "
                        "released on the open book's word", coid, len(mine))
            return gone
        row = mine[0]
        status, word = _status_of_row(row)
        filled = _deep_number(row, _FILLED_QTY_FIELDS)
        if status is OrderStatus.FILLED or (filled is not None and filled > 0):
            log.warning("webull: the standing sell %s was asked to cancel and "
                        "the venue reports it %s with %s filled; the position "
                        "is closing at the venue and must not be sold again",
                        coid, word or status, "unreadable" if filled is None
                        else f"{filled:g}")
            return self._latch(self._reading(coid, ProtectionState.FILLED))
        if status in _FINISHED:
            return gone
        log.warning("webull: the standing sell %s is absent from the open book "
                    "but its detail reports %r; the position is not free to "
                    "sell yet", coid, word or "no status")
        return self._reading(coid, ProtectionState.UNKNOWN)

    def resting_sell_on_contract(self, occ_symbol: str) -> bool | None:
        """Is the venue holding **any** sell against this contract, by any id?

        ``True`` yes, ``False`` read successfully and none, ``None`` not
        readable. One ``list_order_open`` round trip.

        :meth:`protection_state` answers about ONE identity -- the client order
        id digested from this position's ``opened_at`` -- and that is the wrong
        question for the exit interlock. ``Portfolio.apply_fill`` resets
        ``opened_at`` when a flat contract is bought again, so one contract
        acquires a second identity by the ordinary route; and a restart loses
        ``_protected_since`` entirely. Either way the interlock reads ``NONE``
        under the current id, waves the exit through, and our
        ``SELL_TO_CLOSE`` goes on **beside** a protective sell that is still
        resting. Two live sells on one long contract is the single failure this
        whole feature exists to prevent, and the one ``Portfolio.apply_fill``
        cannot book.

        :meth:`protect` already refuses on this question. The exit path has to
        ask it too, with the same asymmetry: a false positive delays one exit
        by a cycle and says why; a false negative is a naked short.
        """
        rows, ok = self._read_open_rows()
        return resting_sell_on(occ_symbol, rows, ok=ok)

    def lot_is_clear(self, occ_symbol: str, opened_at: dt.datetime, *,
                     max_gen: int = 0, open_rows: Any = _UNSUPPLIED,
                     risk_reducing: bool = True,
                     accepted_generations: AbstractSet[int] | None = None,
                     ) -> bool | None:
        """Is it safe to say **nothing of ours** rests on this lot -- by
        *both* read paths, not one?

        Named after the mistake it fixes:
        ``test_the_two_read_paths_disagreed_and_the_lot_was_called_clear``.
        The design's own words for this question (DESIGN-exits-v2 §1.6):
        '"The lot is clear" requires both of these: every live generation
        reports CANCELLED, FILLED or EXPIRED on path 2; and
        ``resting_sell_on`` on a *fresh* path-1 read returns ``False``.' A
        caller that asked only :meth:`resting_sell_on_contract` (path 1, the
        open-order list) would call the lot clear the moment a cancelled
        generation drops off that list -- which can happen before the venue's
        order-detail endpoint (path 2) has caught up, on the 9/21 evidence
        this design is built against (F6): three ``STOP_LOSS_LIMIT`` orders the
        venue reported ``unknown`` for 22+ consecutive cycles while path 2
        still resolved them. Selling into a "clear" lot that path 2 still
        calls ``WORKING`` is exactly the naked-short risk every other method
        in this file exists to refuse.

        Returns ``True`` only when path 1 answers ``False`` (nothing of ours
        resting, by contract) **and** every generation ``0..max_gen`` answers
        something other than ``WORKING`` on path 2. Returns ``False`` when
        either path says something is resting, or the two paths disagree in a
        way that cannot license a sell. Returns ``None`` when either path
        could not be read at all -- never a guess in the reassuring direction.

        ``risk_reducing`` governs only the path-2 calls this makes (path 1 is
        never budget-gated: it is `reconcile`'s own read or a fresh one, never
        optional). Defaulted ``True`` because the caller of this method is, by
        construction, an exit deciding whether it may finally sell -- exactly
        the risk-reducing case :class:`_VenueBudget` never refuses.

        ``accepted_generations`` (round 2 N2): the set of generations the
        caller positively knows were sent and accepted by the venue -- from
        ``order_events`` accepted or created. Only a 417 "Order not present"
        for a generation **not** in this set is read as TERMINAL (EX-B N2's
        original case: a generation number a counter burned but that was
        never actually sent, which answers "not present" for ever and must
        not block the lot forever). A 417 for a generation that **is** in
        this set is read as UNKNOWN instead, because the venue was
        positively handed that exact id -- treating that answer as TERMINAL
        would tell this method the lot is naked and license a second
        protective sell on top of an order that may still genuinely be
        resting under an id this code merely failed to read, the EX-B N3
        two-live-sells hazard from the opposite direction.

        **Omitting the set fails closed (EXV-4 N1).** ``None`` -- the default
        -- means the caller did not say which generations were accepted, which
        is *unknown*, not "none": every generation then answers UNKNOWN on a
        417, so a lot with a burned counter reads ``None`` (ask again) rather
        than clear. Named after the mistake:
        ``test_omitting_the_accepted_generations_cleared_a_lot``. A caller
        that positively knows no generation was sent passes an explicit empty
        set (``frozenset()``) and gets the burned-counter behaviour EX-B N2
        wanted. This costs nothing today -- no caller in ``src/`` exists --
        and a future caller that forgets the set waits (fail closed) instead
        of selling twice.

        **Calling convention: only ``True`` is permission to sell.** ``None``
        is *never permission* -- it means "could not tell, ask again" (the set
        omitted, a path unreadable, a 417 for an accepted generation) -- and
        ``False`` means something rests. Write the check as
        ``if answer is True: sell``, never ``if answer is False: wait``,
        which would read ``None`` as a licence to sell. A lot that never had a stop answers
        ``None`` for ever when the set is omitted, so the caller passes the
        set from ``order_events`` and treats anything but ``True`` as wait
        (``test_omitting_the_accepted_generations_cleared_a_lot`` pins the
        ``None`` an omitted set returns).

        **Not gated by ``protective_orders_enabled`` (EX-B N5/N6), by
        decision rather than by oversight.** Every method that may *place* or
        *amend* a standing sell opens with ``if not self._protective_enabled:
        return self._disarmed(...)``, because placing is exactly what the
        switch exists to gate. This method and :meth:`protective_order_detail`
        never place, amend or cancel anything -- they only read -- so gating
        them would strand an operator who disarms the switch while a sell
        placed under an earlier, armed session is still resting: nothing
        could ever confirm it is gone, and :meth:`cancel_protective` already
        keeps exactly this door open for the same reason on the write side.
        See ``test_a_disarmed_adapter_made_a_venue_call_from_a_new_method``,
        which pins this as the intended behaviour for every method EX-B added
        rather than leaving it to be rediscovered as a bug.
        """
        if open_rows is _UNSUPPLIED:
            rows, ok = self._read_open_rows()
        else:
            rows, ok = open_rows, open_rows is not None
        path1 = resting_sell_on(occ_symbol, rows, ok=ok)
        if path1 is None:
            return None
        if path1:
            return False
        for gen in range(max(int(max_gen), 0) + 1):
            reading = self.protective_order_detail(
                occ_symbol, opened_at, gen=gen, risk_reducing=risk_reducing,
                generation_accepted=(accepted_generations is None
                                     or gen in accepted_generations))
            if reading.state is ProtectionState.WORKING:
                return False
            if reading.state is ProtectionState.UNKNOWN:
                return None
        return True

    def protection_state(self, occ_symbol: str, opened_at: dt.datetime,
                         open_rows: Any = _UNSUPPLIED, *,
                         gen: int = 0) -> Protection:
        """What the venue says about this position's standing sell, right now.

        ``open_rows`` is the cycle's already-read ``list_order_open`` rows, so
        one round trip serves every open position rather than one each. Omit it
        and this reads the venue itself -- and that read is cached; see
        :meth:`last_open_rows`. Pass ``None`` to say a read was attempted or
        skipped and did not answer -- which is ``UNKNOWN``, and is emphatically
        not the empty list.

        ``gen`` names which generation of the standing sell is being asked
        about. Defaulted to 0, the same as every other protective method, so
        an unmodified caller asks the same question it always did. A caller
        that does not know which generation is currently resting -- the
        situation right after a restart -- wants :meth:`adopt_protection`
        instead, which asks this same question across a range of generations.

        This reads the **open** book, which has one consequence that has to be
        said rather than discovered: a protection that has filled leaves the
        open book, so the next reading of it is ``NONE``. ``NONE`` licenses
        placing, and placing against a position whose stop has just filled is a
        naked short. Two things stand in the way, and both are deliberate: this
        process latches every FILLED it does see, in ``_protective_filled``, and
        refuses that id for the life of the process; and the caller may only ask
        about a position the venue itself still reports as held, established by
        ``reconcile`` on the same cycle. The window between the stop filling and
        ``reconcile``'s history read finding it is the one this design does not
        close on its own, and ``reconcile`` skips that read when the cycle budget
        is short.
        """
        coid = self._protective_coid(occ_symbol, opened_at, gen)
        if not self._protective_enabled:
            return self._disarmed(coid)

        read_at = self.now()
        if open_rows is _UNSUPPLIED:
            rows, ok = self._read_open_rows()
        else:
            rows, ok = open_rows, open_rows is not None
        return self._latch(protection_from_rows(
            coid, rows, read_at, ok, venue=self.venue))

    def adopt_protection(self, occ_symbol: str, opened_at: dt.datetime, *,
                         max_gen: int = 8,
                         open_rows: Any = _UNSUPPLIED) -> Protection:
        """Find this position's standing sell **without already knowing which
        generation is resting** -- the question a restart asks.

        Named after the mistake it fixes:
        ``test_a_restarted_process_could_not_find_its_own_second_generation_stop``.
        Before generations existed there was only ever one id to ask about, so
        asking :meth:`protection_state` with no arguments beyond the position
        was always the right question. With F3 fixed by giving every placement
        its own id (`base.protective_client_order_id`'s ``gen``), that stops
        being true: a process that crashed after its own ratchet-then-cancel
        replaced generation 0 with generation 1 restarts holding only the
        position's ``opened_at`` from the ledger, with no record yet of which
        generation is actually resting (that record is the engine's
        ``order_events`` write-ahead, not this adapter's). Asking about
        generation 0 alone reads CANCELLED -- true, and also the wrong
        question -- concludes the lot is naked, and is one :meth:`protect`
        call away from a second live sell beside the generation 1 stop that
        was resting the whole time.

        So this asks about every generation from 0 up to ``max_gen`` against
        **one** shared read of the open book (never one read per generation:
        that would reintroduce the mistake
        :meth:`protect`'s own fix guards), and returns the most informative
        answer across all of them, in this order: any generation reporting
        ``WORKING`` wins outright, because that is the order actually resting.
        Failing that, ``FILLED`` outranks everything else not resting, because
        it means the position closed rather than that nothing was ever placed.
        ``UNKNOWN`` outranks ``TERMINAL`` and ``NONE``, the same asymmetry
        :data:`tbot.broker.base._PROTECTION_PRECEDENCE` uses for one row: an
        unreadable generation might be the one that is resting, and the
        answer that must never come out of this scan is "nothing is there"
        when one generation could not be read. Only when every generation
        genuinely answers ``NONE`` or ``TERMINAL`` does this return one of
        those -- correctly saying the lot needs a fresh placement.

        ``max_gen`` is a scan bound, not a claim about how many generations
        exist; the engine's own ``order_events`` count (out of this adapter's
        scope) is the authoritative source once it is wired in. 8 is far past
        anything one DAY session's worth of ratchets and cancel/replace cycles
        should ever produce.

        **Also scans the legacy, pre-generation id** (EX-B N1,
        :func:`_legacy_protective_client_order_id`) alongside gen 0..``max_gen``,
        so a position whose first standing sell was placed before this file
        learned generations is found under the id it actually rests at,
        instead of reading as a stranger's order or as naked. See
        ``test_a_stop_placed_by_the_old_code_was_read_as_a_strangers_order``.

        **Refuses to pick quietly between two live sells** (EX-B N3): if more
        than one of the ids this scan asks about -- generations included, the
        legacy id included -- comes back ``WORKING`` at once, that is two
        resting sells on one lot, a naked short the instant the first one
        fills, and no precedence rule may choose one of them as "the" answer.
        This is logged as a FAULT and the reading returned is ``UNKNOWN``,
        which licenses nothing: not a further placement, not a sale. See
        ``test_adoption_hid_two_resting_sells_on_one_lot``.
        """
        placeholder = self._protective_coid(occ_symbol, opened_at, 0)
        if not self._protective_enabled:
            return self._disarmed(placeholder)
        if open_rows is _UNSUPPLIED:
            rows, ok = self._read_open_rows()
        else:
            rows, ok = open_rows, open_rows is not None
        if not ok or rows is None:
            return self._reading(placeholder, ProtectionState.UNKNOWN)

        readings = [self.protection_state(occ_symbol, opened_at,
                                          open_rows=rows, gen=g)
                   for g in range(max(int(max_gen), 0) + 1)]
        legacy_coid = _legacy_protective_client_order_id(
            self.venue, occ_symbol, opened_at)
        readings.append(self._latch(protection_from_rows(
            legacy_coid, rows, self.now(), True, venue=self.venue)))

        working = [r for r in readings if r.state is ProtectionState.WORKING]
        if len(working) > 1:
            ids = ", ".join(r.client_order_id for r in working)
            log.error(
                "webull: FAULT -- adopt_protection for %s opened %s found %d "
                "resting sells at once (%s). Two live sells on one lot is a "
                "naked short the moment the first fills, and no precedence "
                "rule may pick one of them quietly. Nothing is placed, "
                "amended or sold under this reading until a person cancels "
                "every id but one.", occ_symbol, opened_at.isoformat(),
                len(working), ids)
            return self._reading(placeholder, ProtectionState.UNKNOWN)

        for state in _ADOPTION_PRECEDENCE:
            for reading in readings:
                if reading.state is state:
                    return reading
        return readings[-1]

    # --------------------------------------------------- the protective plumbing
    @staticmethod
    def _partly_filled(rows: Iterable[Mapping[str, Any]],
                       coid: str) -> str | None:
        """Why this protective order is known to have partly filled, or ``None``.

        Positive evidence only -- a filled quantity above zero, or a partial
        status word -- because ``None`` here lets the ratchet go out, and the
        live resting row publishes ``filled_quantity "0"``.
        """
        want = coid.strip().lower()
        for row in rows:
            named = _deep_text(row, _CLIENT_ID_FIELDS)
            if named is None or named.strip().lower() != want:
                continue
            filled = _deep_number(row, _FILLED_QTY_FIELDS)
            if filled is not None and filled > 0:
                return f"{filled:g} filled"
            status, word = _status_of_row(row)
            if status is OrderStatus.PARTIALLY_FILLED:
                return f"the venue reports {word}"
        return None

    def _protective_payload(self, contract: Mapping[str, str], coid: str,
                            quantity: int, stop: float,
                            limit: float) -> dict[str, Any]:
        """The standing sell, built and validated before anything is sent.

        Every field is the same shape ``_order_payload`` sends -- same combo
        type, same entrust type, same single-leg strategy, same DAY -- with four
        differences and no fifth:

        * ``order_type`` is ``STOP_LOSS_LIMIT`` rather than ``LIMIT``;
        * ``stop_price`` is carried as well as ``limit_price``;
        * the side is ``SELL`` and the intent is ``SELL_TO_CLOSE``, always,
          because this order has no other purpose;
        * the order-level quantity is the **whole held position**, and the leg
          ratio is 1 -- exactly as a single-leg entry sends it -- unless
          ``webull_true_leg_quantity`` is armed, in which case the leg
          carries that same whole held quantity too, rather than "1". Off by
          default; see :data:`WEBULL_TRUE_LEG_QUANTITY_KEY`.

        Both prices are rounded, and in opposite directions. The limit rounds
        *down*, the direction that fills for a sell -- rounding a limit to the
        nearest tick once left orders resting for ever while the strategy
        believed it was in the market. The stop rounds *up*, which is the
        direction that fires sooner, because the tick this lands on decides how
        much of a move is given back before the exit is live and the answer that
        costs least is the tighter one. Rounding away from each other cannot
        break the invariant that the limit sits at or below the stop.
        """
        return {
            "client_order_id": coid,
            "combo_type": "NORMAL",
            "order_type": PROTECTIVE_ORDER_TYPE,
            "quantity": str(int(quantity)),
            "limit_price": f"{round_to_tick(limit, 'down'):.2f}",
            "stop_price": f"{round_to_tick(stop, 'up'):.2f}",
            "option_strategy": "SINGLE",
            "side": "SELL",
            "time_in_force": PROTECTIVE_TIME_IN_FORCE,
            "entrust_type": "QTY",
            "position_intent": "SELL_TO_CLOSE",
            "legs": [{**contract, "side": "SELL",
                     "quantity": (str(int(quantity))
                                 if self._true_leg_quantity else "1")}],
        }

    def _protective_contract(self, occ: str) -> dict[str, str]:
        """The four fields that name the contract, from an OCC symbol alone.

        ``_leg_payload`` gets two independent readings of a contract -- the OCC
        symbol and the ``OptionQuote`` the chain parsed at ingest -- and refuses
        to trade unless they agree. Here there is only a symbol, because the
        position this protects may have been opened by a process that is gone,
        and refusing to protect a restored position would disarm the feature at
        exactly the moment it is the only exit there is.

        So the round-trip guard is kept and the second reading is used when it
        happens to be available:

        1. The symbol is decomposed with ``chain.parse_occ_symbol`` -- the same
           function the chain used to build it, never a second parser -- and the
           four fields are re-encoded into an OCC symbol that must equal the
           input exactly.
        2. A non-standard root is refused. ``TSLA1`` after a corporate action
           does not deliver 100 shares, so every number that sized this position
           describes a different instrument.
        3. If this session already resolved the same symbol for an entry, the
           cached contract must match field for field.

        A mis-decomposition matters more here than on the entry path. There, it
        buys something no rule approved; here, it **sells** something -- and a
        SELL_TO_CLOSE of a contract the account does not hold is a naked short.
        """
        symbol = "".join(occ.split()).upper()
        try:
            root, expiry, right, strike = parse_occ_symbol(symbol)
        except ValueError as exc:
            raise BrokerError(
                f"webull: cannot read OCC symbol {occ!r}; refusing to place a "
                f"standing sell against a contract this code cannot name") from exc
        try:
            rebuilt = occ_symbol(root, expiry, right, strike)
        except ValueError as exc:
            raise BrokerError(
                f"webull: {occ!r} decomposes into fields that cannot be built "
                f"back into an OCC symbol ({exc})") from exc
        if rebuilt != symbol:
            raise BrokerError(
                f"webull: {occ!r} does not survive a round trip through the OCC "
                f"decomposition ({rebuilt!r}); refusing to sell a contract this "
                f"code cannot reproduce")
        if not root.isalpha():
            raise BrokerError(
                f"webull: {occ!r} has a non-standard root {root!r}; its "
                f"deliverable is not 100 shares")
        contract = {
            "symbol": root,
            "strike_price": _strike_text(strike),
            "option_expire_date": expiry.isoformat(),
            "instrument_type": "OPTION",
            "option_type": "CALL" if right == "C" else "PUT",
            "market": self._market,
        }
        cached = self._contracts.get(rebuilt)
        if cached is not None and cached != contract:
            raise BrokerError(
                f"webull: {occ!r} resolves to {contract} now and resolved to "
                f"{cached} when the position was opened; refusing to sell a "
                f"contract two readings disagree about")
        return contract

    def _protective_prices(self, coid: str, stop: float | None,
                           limit: float | None) -> tuple[float, float] | None:
        """The two prices, or ``None`` and a reason in the log.

        Unknown is not zero, and a $0 stop is not a stop: it is an instruction
        to sell the position for nothing. An absent bid size read as zero once
        made every order in this system unfillable, and the same error against a
        stop price gives the contract away.

        The limit must sit at or below the stop. A sell stop-limit whose limit
        is above its trigger can never fill -- the stop fires because the price
        fell *to* it, and the limit then asks for more than that -- and the
        venue would report it WORKING, so the panel and
        :meth:`protection_state` would both read "protected" over a naked
        position. That is strictly worse than having no protective order at all,
        because nothing goes looking for one.
        """
        checked: list[float] = []
        for name, value in (("stop", stop), ("limit", limit)):
            if value is None or not math.isfinite(value) or value <= 0:
                log.error("webull: no standing sell for %s -- the %s price is "
                          "%r, which is not a price. Unknown is not zero.",
                          coid, name, value)
                return None
            checked.append(float(value))
        stop_px, limit_px = checked
        if limit_px > stop_px:
            log.error("webull: no standing sell for %s -- a limit of %.2f above "
                      "a stop of %.2f is an order that can never fill, and it "
                      "would report itself working over a naked position",
                      coid, limit_px, stop_px)
            return None
        return stop_px, limit_px

    def last_open_rows(self) -> tuple[list[Mapping[str, Any]] | None, bool]:
        """The most recent open-order list this process has read. Never a
        fresh call.

        Written by :meth:`_read_open_rows` (every path through this adapter
        that reads the open book) and by :meth:`reconcile`'s own read of it,
        so this always reflects the latest attempt regardless of which method
        made it. Path 1 in the design's terms (DESIGN-exits-v2 §1.6):
        ``reconcile`` already reads ``list_order_open`` once a cycle, and a
        caller that wants to ask :meth:`protection_state` about several
        positions on the same cycle passes ``last_open_rows()[0]`` as
        ``open_rows`` to each one, rather than triggering a fresh read per
        position. See :meth:`protect`'s own fix for the mistake this exists to
        stop repeating,
        ``test_the_open_order_list_was_read_once_per_position_per_cycle``.

        ``(None, False)`` before anything has ever read the open book, which
        is the same shape a failed read leaves behind: a caller must not read
        the absence of a cache as an empty venue any more than it may read a
        failed call that way.
        """
        return self._last_open_rows, self._last_open_rows_ok

    def _read_open_rows(self) -> tuple[list[Mapping[str, Any]] | None, bool]:
        """The venue's open orders, or ``(None, False)``. Never an empty list.

        The same asymmetry ``reconcile`` is built on -- "returning an empty list
        on a network error would declare the venue empty" -- pointed at the
        thing that is worse here: an unreadable venue read as an unprotected
        position produces a second standing sell against a position that already
        has one.

        Every call, success or failure, updates :meth:`last_open_rows`'s cache
        -- this is the one place besides :meth:`reconcile` itself that reads
        this endpoint, so it is the one place besides ``reconcile`` that has to
        keep the cache honest.

        Metered against the ``open_list`` endpoint's rolling budget
        (EX-B N4), and unconditionally -- this read is mandatory (every
        caller here is either an exit deciding whether it may sell, or the
        backstop :meth:`protect` refuses to place on top of), so it is never
        refused for budget; it is only ever *counted*, the same way a
        risk-reducing call to :class:`_VenueBudget` always is. Counted
        **before** the call resolves, so a failure -- a 429 included -- is
        counted exactly like a success; a budget that only saw the calls that
        happened to work would undercount a venue in the middle of throttling
        this adapter, which is precisely when the count matters.
        """
        self._venue_budget.record("open_list")
        try:
            rows = self._read_book(self._open_page)
        except Exception as exc:
            log.error("webull: the venue's open orders could not be read while "
                      "checking a standing sell (%s: %s); the answer is UNKNOWN, "
                      "which places, amends and cancels nothing",
                      type(exc).__name__, exc)
            self._last_open_rows, self._last_open_rows_ok = None, False
            return None, False
        self._last_open_rows, self._last_open_rows_ok = rows, True
        return rows, True

    def _open_page(self, key: str | None) -> Any:
        """One page of ``list_order_open``; the first is asked exactly as before."""
        api = self._api()
        if key is None:
            return api.list_order_open(self._account_id)
        return api.list_order_open(self._account_id, pagination_key=key)

    def _history_page(self, key: str | None) -> Any:
        """One page of ``list_order_history``; no window is passed (see
        :data:`MAX_BOOK_PAGES` for why ``start_time`` is not)."""
        api = self._api()
        if key is None:
            return api.list_order_history(self._account_id)
        return api.list_order_history(self._account_id, pagination_key=key)

    def _read_book(self, fetch: Callable[[str | None], Any]
                   ) -> list[Mapping[str, Any]]:
        """Every row of one paginated book read, or :class:`BrokerError`.

        Raises when a page itself is unreadable -- a network failure or a body
        :meth:`_book_rows` does not recognise -- because a page that failed to
        parse cannot be trusted to say whether it, or anything after it, was
        empty. Stops (returns normally) on a page with no key, a page with no
        rows (an empty page cannot be hiding a later one worth a round trip),
        or a key it has already followed, which would otherwise loop.

        Past :data:`MAX_BOOK_PAGES` it raises :class:`_BookOverrun` instead of
        a plain :class:`BrokerError`, carrying every row the pages it *did*
        follow returned. Those pages answered; only the ones past the cap did
        not, and a caller for whom that partial answer is still useful
        (history) can read `.rows` off the exception instead of losing them.
        """
        rows: list[Mapping[str, Any]] = []
        key: str | None = None
        followed: set[str] = set()
        for _ in range(MAX_BOOK_PAGES):
            body = self._body(fetch(key))
            page = self._book_rows(body)
            rows.extend(page)
            nxt = (_text(body, ("pagination_key",))
                   if isinstance(body, Mapping) else None)
            if not nxt or not page or nxt in followed:
                return rows
            followed.add(nxt)
            key = nxt
        raise _BookOverrun(
            f"webull: the book runs past {MAX_BOOK_PAGES} pages; an unread "
            f"page is not an empty one, so the page cap is not treated as "
            f"the end of the book", rows)

    @classmethod
    def _book_rows(cls, body: Any) -> list[Mapping[str, Any]]:
        """The rows of a book read, or :class:`BrokerError` for a body that is
        not a book.

        ``_order_rows`` answers ``[]`` for any mapping it does not recognise,
        which is right for a response about one order and wrong for a book:
        a 200 carrying ``{"error_code": "SERVICE_UNAVAILABLE", ...}`` came back
        as a successful empty book, so the open book read ``([], True)``,
        ``reconcile`` published a healthy venue and counted a conclusive
        absence, and ``resting_sell_on_contract`` said no sell was resting.
        ``_read_response`` already refused this on the submit path.

        Empty is still empty when the venue says so in a shape it has used: a
        bare list, or a recognised wrapper -- ``{"data": []}`` is the live flat
        book, measured on 2026-09-14.
        """
        rows = cls._order_rows(body)
        if rows or isinstance(body, list):
            return rows
        if isinstance(body, Mapping) and any(
                isinstance(body.get(f), (list, Mapping))
                for f in _BOOK_CONTAINERS):
            return rows
        code = _text(body, _ERROR_FIELDS) if isinstance(body, Mapping) else None
        raise BrokerError(
            f"webull: the venue answered 200 with no book in it"
            f"{f' ({code})' if code else ''}; an unreadable book is not an "
            f"empty one")

    def _protection_from_answer(self, resp: Any, coid: str,
                                what: str) -> Protection:
        """What the venue's answer to a place or a replace says is resting now.

        Deliberately **not** ``WORKING`` on the strength of an HTTP 200. A body
        that says nothing readable about this order is not evidence that a sell
        is standing at the venue; it is an unanswered question, and ``UNKNOWN``
        forbids the same follow-on actions while telling the panel the truth.
        The next cycle reads the open book under the same id and settles it.

        The parsing is ``base.protection_from_rows`` rather than a second
        reader, with this order's id written onto the row first. That injection
        is safe only because the row is checked to be about *this* order, or to
        name no order at all -- an answer that names a different client order id
        is a venue answering about something else, and there is no reading of
        that which is worth guessing at.
        """
        unknown = self._reading(coid, ProtectionState.UNKNOWN)
        try:
            body = self._body(resp)
        except Exception as exc:
            log.error("webull: the %s of %s was not readable (%s: %s)",
                      what, coid, type(exc).__name__, exc)
            return unknown
        rows = self._order_rows(body)
        code = (_text(body, _ERROR_FIELDS)
                if not rows and isinstance(body, Mapping) else None)
        if code:
            # A 200 that is a refusal. Its reason was dropped here, the state
            # read UNKNOWN, the next open book showed nothing under the id, and
            # `protect` sent the same refused order again every cycle.
            if what != "place":
                # A refused *replace* says nothing about whether the order it
                # would have amended is still resting, so the state stays
                # UNKNOWN and the next open book settles it. Only the reason
                # is new.
                log.error("webull: the %s of the standing sell %s was refused "
                          "by the venue: %s. The order it would have amended "
                          "may still be resting.", what, coid, code)
                return unknown
            # A refused *place*: the venue has finished with this order, so
            # TERMINAL, and `protect` waits out the cooldown before sending
            # the same id again.
            log.error("webull: the place of the standing sell %s was refused "
                      "by the venue: %s. Not sent again for %.0fs; the "
                      "in-process exits are this position's protection "
                      "meanwhile.", coid, code, PROTECTIVE_REFUSAL_COOLDOWN_S)
            self._protective_refused[coid] = (self.now(), code)
            return self._reading(coid, ProtectionState.TERMINAL)
        if len(rows) != 1:
            log.warning("webull: the %s of %s answered with %d order rows; the "
                        "state of the standing sell is unknown until the open "
                        "book is read", what, coid, len(rows))
            return unknown
        row = rows[0]
        named = _deep_text(row, _CLIENT_ID_FIELDS)
        if named is not None and named.strip().lower() != coid.lower():
            log.error("webull: the %s of %s answered about order %s instead; "
                      "nothing is claimed about ours", what, coid, named)
            return unknown
        return self._latch(protection_from_rows(
            coid, [{**row, "client_order_id": coid}], self.now(), True,
            venue=self.venue))

    def protective_order_detail(self, occ_symbol: str, opened_at: dt.datetime,
                                *, gen: int = 0,
                                risk_reducing: bool = False,
                                generation_accepted: bool = False
                                ) -> Protection:
        """Path 2: read one generation's standing sell **straight from the
        venue, by its own id**, on ``get_order_detail`` -- never by trusting
        the response body of whatever call last touched it.

        This is the genuine read-back :meth:`reprice_protection`'s
        ``confirm_by_detail`` uses, and it is exposed on its own because the
        design's §1.6 needs it for a second purpose too: confirming, one
        generation at a time, that a cancelled order is truly gone before an
        exit may sell (see :meth:`lot_is_clear`).

        ``risk_reducing`` decides whether this call may be refused for budget.
        The venue's own limits put ``get_order_detail`` and
        ``list_order_open`` at 2 calls per 2 seconds in production (F2) --
        the tightest bucket this adapter touches -- and it is the same
        endpoint an optional ratchet confirmation and a risk-reducing exit
        confirmation would otherwise compete for. ``False`` (the default, for
        a ratchet) consults :class:`_VenueBudget` and refuses -- returning
        ``UNKNOWN`` without making the call -- once the endpoint is at or past
        70% used. ``True`` (for an exit's own confirmation, via
        :meth:`lot_is_clear`) is never refused: see
        ``test_a_trail_ratchet_spent_the_budget_an_exit_needed``.

        Never raises. A read that failed, or a body that named a different
        order, is ``UNKNOWN`` -- the same rule :meth:`_protection_from_answer`
        follows, because this is exactly that same kind of question asked on
        a different endpoint.

        **Not gated by ``protective_orders_enabled``**, for the same reason
        :meth:`lot_is_clear` is not -- see that method's docstring (EX-B
        N5/N6). A read can only inform, never place or amend, so it stays
        available while disarmed.

        ``generation_accepted`` (round 2 N2): ``True`` when the caller
        positively knows this exact generation was sent and accepted by the
        venue -- from ``order_events`` accepted or created, or because this
        call is itself a read-back right after this adapter's own REPLACE or
        placement succeeded. It changes only how a 417 "Order not present"
        answer is read: see :meth:`_protective_order_detail_by_id`.
        Defaulted ``False`` so every existing caller keeps the behaviour it
        had -- a generation nobody has vouched for is still read the way EX-B
        N2 always read a burned-but-never-sent one.
        """
        coid = self._protective_coid(occ_symbol, opened_at, gen)
        return self._protective_order_detail_by_id(
            coid, risk_reducing=risk_reducing,
            generation_accepted=generation_accepted)

    def _protective_order_detail_by_id(self, coid: str, *,
                                       risk_reducing: bool,
                                       generation_accepted: bool = False
                                       ) -> Protection:
        if not self._venue_budget.allow("detail", risk_reducing=risk_reducing):
            log.warning(
                "webull: the order-detail budget for %s is at or past its "
                "optional threshold; this confirmation is deferred rather "
                "than spending room an exit's own confirmation may need this "
                "same minute", coid)
            return self._reading(coid, ProtectionState.UNKNOWN)
        # Recorded before the call resolves, not after it succeeds (EX-B N4):
        # a failed call, a 429 included, is still a call the venue's own
        # rolling window charges this adapter for, and a budget that only
        # counted the ones that happened to work would undercount a venue in
        # the middle of throttling it -- the exact moment the count matters.
        self._venue_budget.record("detail")
        try:
            resp = self._api().get_order_detail(self._account_id, coid)
        except Exception as exc:
            if _order_never_present(exc):
                if generation_accepted:
                    # Round 2 N2. This exact generation is one the caller
                    # positively knows was sent and accepted -- typically a
                    # read-back right after this adapter's own REPLACE
                    # succeeded (`reprice_protection(confirm_by_detail=
                    # True)`), or a generation `order_events` recorded as
                    # accepted or created. A 417 for an id the venue was
                    # just handed is a read failure, not proof it was never
                    # sent: reading it as TERMINAL would tell the caller the
                    # lot is naked and licence a second protective sell on
                    # top of an order that may still genuinely be resting
                    # under an id this code merely failed to read -- the
                    # EX-B N3 two-live-sells hazard, reached from the
                    # opposite direction. Test:
                    # test_a_not_present_reply_after_a_replace_licensed_a_
                    # second_sell.
                    log.warning(
                        "webull: order detail for %s says the venue has "
                        "never held an order under this id (%s), but this "
                        "generation was accepted -- the venue was sent this "
                        "exact id. Read as UNKNOWN, not TERMINAL: TERMINAL "
                        "here would licence a second protective sell on a "
                        "lot that may still be covered", coid, exc)
                    return self._reading(coid, ProtectionState.UNKNOWN)
                # EX-B N2: a generation number that was **burned but never
                # sent** answers this way -- HTTP 417 "Order not present" --
                # on every single retry, for ever. Reading that as UNKNOWN
                # (`lot_is_clear`'s "ask again" state) blocks the lot from
                # ever going clear: there is nothing to become readable,
                # because nothing was ever placed. TERMINAL, not UNKNOWN --
                # the venue has positively answered, and what it has
                # answered is "nothing of yours is here", the same claim a
                # cancelled or expired order makes.
                log.info(
                    "webull: order detail for %s says the venue has never "
                    "held an order under this id (%s); a generation that was "
                    "never sent cannot be resting, so this reads as "
                    "TERMINAL rather than UNKNOWN and does not block "
                    "lot_is_clear for ever", coid, exc)
                return self._reading(coid, ProtectionState.TERMINAL)
            log.error("webull: order detail for %s could not be read (%s: "
                      "%s); the answer is UNKNOWN", coid, type(exc).__name__,
                      exc)
            return self._reading(coid, ProtectionState.UNKNOWN)
        try:
            body = self._body(resp)
        except Exception as exc:
            log.error("webull: order detail for %s was not readable (%s: %s)",
                      coid, type(exc).__name__, exc)
            return self._reading(coid, ProtectionState.UNKNOWN)
        rows = self._order_rows(body)
        if len(rows) != 1:
            log.warning("webull: order detail for %s answered with %d order "
                        "rows; the state is UNKNOWN until the open book is "
                        "read", coid, len(rows))
            return self._reading(coid, ProtectionState.UNKNOWN)
        row = rows[0]
        named = _deep_text(row, _CLIENT_ID_FIELDS)
        if named is not None and named.strip().lower() != coid.lower():
            log.error("webull: order detail for %s answered about order %s "
                      "instead; nothing is claimed about ours", coid, named)
            return self._reading(coid, ProtectionState.UNKNOWN)
        return self._latch(protection_from_rows(
            coid, [{**row, "client_order_id": coid}], self.now(), True,
            venue=self.venue))

    def _reading(self, coid: str, state: ProtectionState) -> Protection:
        """One protective reading with no numbers on it.

        Prices and quantity stay ``None``: a number published beside a state
        that was not read off a row is a number something downstream would
        ratchet against, on no evidence that the order it describes exists.
        """
        return Protection(client_order_id=coid, state=state, venue=self.venue,
                          read_at=self.now())

    def _disarmed(self, coid: str) -> Protection:
        """The answer every protective method gives while the switch is off.

        ``NONE`` rather than ``UNKNOWN``, and the choice is not the obvious one.
        ``NONE`` is the state that licenses placing an order, so handing it out
        without asking the venue looks exactly like the mistake this whole
        module is written against.

        It is safe here for one reason and only one: the single action ``NONE``
        licenses is :meth:`protect`, and :meth:`protect` refuses while the
        switch is off. The loop is therefore read ``NONE``, try to place, be
        refused, nothing sent -- and it is locked down by
        ``test_a_none_while_the_switch_is_off_cannot_become_a_placement`` rather
        than by this paragraph. ``UNKNOWN`` would be the honest answer the day
        anything else can act on it, and the test is what will notice.

        What it buys is that a disarmed bot says "this system is holding no
        standing sell for you", which is true, instead of "I could not find
        out", which is not.
        """
        return self._reading(coid, ProtectionState.NONE)

    def _protective_refusal(self, coid: str, why: str, *,
                            state: ProtectionState = ProtectionState.UNKNOWN
                            ) -> Protection:
        """Refuse before anything is sent, and say why out loud.

        ``UNKNOWN`` by default, because a refusal on bad input means the venue
        was never asked, and a caller must not read "I would not send that" as
        "the venue is holding nothing".
        """
        log.error("webull: no standing sell placed under %s -- %s", coid, why)
        return self._reading(coid, state)

    def _latch(self, reading: Protection) -> Protection:
        """Remember a protection this process has seen fill. One way only."""
        if reading.state is ProtectionState.FILLED:
            self._protective_filled.add(reading.client_order_id)
        return reading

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

        ``balance_at`` carries when that figure was itself last fetched, which
        can lag ``checked_at`` (stamped fresh on every call) by up to
        :data:`_BALANCE_REFRESH_S`. Without it a five-minute-old balance -- one
        a fill since moved -- sat beside a timestamp that said "now", with no
        way for a reader to tell the two apart.
        """
        started = self._monotonic()
        try:
            # Count-only, never a gate: health's own probe reads the same
            # endpoint reconcile's Path 1 does, and must be metered exactly
            # like that read is (round 2 B2).
            self._venue_budget.record("open_list")
            # One page, read as a book: a 200 with an error in it is not health.
            self._book_rows(self._body(
                self._api().list_order_open(self._account_id)))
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

        **The unsettled register rides along, and that is its only reader.**
        Until now the one place an outstanding order was visible was a log line,
        and a log line is not a read path: an operator looking at the dashboard
        while the bot silently refused to re-place a decision saw a green venue
        chip and nothing else. ``VenueHealth.detail`` is served by
        ``/api/webull`` and rendered beside that chip
        (``static/index.html``, ``det.textContent=w.detail``), so the count
        arrives where the question is asked. It is appended *after* the clip and
        the clip makes room for it, so a long SDK failure string can never push
        the register off the end of the line.

        **The balance's own age rides along too, for the same reason (A18,
        OPENW-1 recheck).** ``VenueHealth.balance_at`` records when
        :attr:`_balance` was actually fetched, but an independent review of
        that fix traced that the field reaches no reader: neither
        ``tbot.app.Application._venue_status`` nor ``tbot.web.api.VenueStatus``
        carries it, and wiring that in touches ``src/tbot/app.py`` and
        ``src/tbot/web/api.py``, both outside this file's file-disjoint build
        group. ``detail`` needs no such wire -- it already reaches
        ``/api/webull`` verbatim -- so the age (never the dollar figure: see
        :meth:`_refresh_balance` and
        ``test_the_venues_million_dollar_balance_never_reaches_a_risk_rule``)
        is folded in here instead. This closes the operational half of A18
        ("stale data is always visibly stale") through a surface this group
        can reach; the dedicated ``balance_at``-named field crossing into
        ``VenueStatus`` is a separate, still-open board item (A18-UI, after
        WO-D) that lives in ``src/tbot/app.py``/``src/tbot/web/api.py``,
        outside this file group, not claimed as fixed by this. (Round 3 of
        the OPENW-1 review removed the two strict-xfail placeholder tests
        that had tracked it in this test tree: a test that cannot fail with
        the defect reinstated is not a guard, and the unbuilt half is now
        tracked on the board instead.)
        """
        checked_at = self.now()
        register = ""
        if self._unsettled:
            # The switch rides with the count, because the count alone cannot
            # answer the question an operator actually asks of it. Arming
            # `TBOT_WEBULL_CLEAR_ABSENT_UNSETTLED` means editing the launchd
            # plist and reloading it, and a plist edited without a reload is
            # precisely how `TBOT_ALLOW_WEBULL` went missing on 2026-09-21 and
            # was not noticed until the next session. Without this the panel
            # reads identically armed and disarmed, and the only place the
            # switch state appeared was a WARNING emitted once every ten
            # reconciles.
            register = (f"; {len(self._unsettled)} order(s) unsettled"
                        f" (clearing "
                        f"{'armed' if clear_absent_unsettled_armed(os.environ) else 'off'})")
        balance_note = ""
        if self._balance is not None and self._balance_checked_at is not None:
            # Never the figure itself -- only how old it is. `checked_at` is
            # fresh on every call; the balance behind it can lag by up to
            # `_BALANCE_REFRESH_S`, and before this a reader of `detail` alone
            # (which is what `/api/webull` actually serves) had no way to tell.
            age_s = max(0.0,
                       (checked_at - self._balance_checked_at).total_seconds())
            balance_note = f"; balance checked {age_s:.0f}s ago"
        room = _HEALTH_DETAIL_CHARS - len(register) - len(balance_note)
        if len(detail) > room:
            detail = detail[:room - 1].rstrip() + "\u2026"
        detail += register + balance_note
        reading = VenueHealth(connected=connected, detail=detail,
                              checked_at=checked_at,
                              balance=self._balance,
                              balance_at=self._balance_checked_at,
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

        **This is Path 1** (DESIGN-exits-v2 §1.6): its own ``list_order_open``
        read is cached as :meth:`last_open_rows`, so a caller asking
        :meth:`protection_state` about several positions on this same cycle
        can pass that cache in as ``open_rows`` rather than triggering a fresh
        read per position -- see
        ``test_the_open_order_list_was_read_once_per_position_per_cycle``. The
        cache holds only this call's own open-order rows, never the merged
        open-plus-history list built below: history is where a *filled* order
        shows up, and mixing it into what ``protection_state`` reads would
        read a filled order as still resting.
        """
        self._api()
        rows: list[Mapping[str, Any]] = []
        history_ok = False
        # Metered against the same ``open_list`` budget `_read_open_rows`
        # uses (EX-B N4) -- one endpoint, one count, regardless of which
        # method made the call. Counted before the call resolves so a
        # failure, a 429 included, is counted exactly like a success, and
        # never gated: `reconcile`'s own read is the mandatory case the
        # design names outright -- it gates the whole trading path, so it is
        # never refused for budget, only counted.
        self._venue_budget.record("open_list")
        try:
            # Read as a book, every page: an error body on a 200 raises here
            # like a 502 does, rather than opening the desk on an empty list.
            open_rows = self._read_book(self._open_page)
        except Exception as exc:
            # Evidence, taken on the way past. A reconcile that cannot read the
            # venue's open orders is the same round trip `health` makes, and
            # letting it raise without recording what it saw would leave the
            # halt deciding on a reading older than the failure it is about.
            self._last_open_rows, self._last_open_rows_ok = None, False
            self._note_health(False, f"reconcile: {type(exc).__name__}: {exc}")
            raise BrokerError(
                f"webull: the venue's open orders could not be read: "
                f"{type(exc).__name__}: {exc}") from exc
        self._last_open_rows, self._last_open_rows_ok = open_rows, True
        rows.extend(open_rows)
        self._note_health(True, "reconcile read the venue's open orders")
        if self._cycle_budget_s >= RECONCILE_HISTORY_BUDGET_S:
            try:
                rows.extend(self._read_book(self._history_page))
                history_ok = True
            except _BookOverrun as exc:
                # Past the cap, not unread: the pages `_read_book` did follow
                # answered, and a fill on one of them is a fill regardless of
                # what is past page five. Discarding rows 1-5 because page 6
                # was never reached would make history discovery strictly
                # worse than the single-page read it replaced -- survivor 4,
                # recheck. `history_ok` stays False, which is already the
                # signal `_settle_unsettled_inner` reads as "silence here does
                # not mean absence": the incompleteness is recorded, not the
                # rows.
                rows.extend(exc.rows)
                log.warning("webull order history read stopped past %d pages "
                            "during reconcile; keeping the %d row(s) already "
                            "read, history_ok stays False: %s",
                            MAX_BOOK_PAGES, len(exc.rows), exc)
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

        # BEFORE the loop below, and that ordering is the whole of the fix.
        # An id this settles is written into `self._orders`, so the loop reaches
        # its row holding the engine's real intent -- a real limit, real quotes,
        # a real spread -- instead of `_describe_foreign`'s one-cent
        # placeholder. One reader builds the PlacedOrder, not two.
        #
        # What it must NOT change is the *identity* that order goes out under.
        # See `_emit_known`.
        self._settle_unsettled(rows, history_ok=history_ok)

        out: list[PlacedOrder] = []
        seen: set[str] = set()
        for row in rows:
            coid = _deep_text(row, _CLIENT_ID_FIELDS)
            if coid is None or coid in seen:
                continue
            seen.add(coid)
            mine = self._orders.get(coid)
            if mine is not None:
                out.append(self._emit_known(row, mine, coid))
                continue
            described = self._describe_foreign(row, coid)
            if described is not None:
                if described.fills and coid in self._unsettled:
                    # A lost order still working, with a fill the engine is
                    # about to book under the venue's key. `_settle_unknown`
                    # must not hand those contracts back under the engine's.
                    self._discovered_with_fills.add(coid)
                out.append(described)
        log.info("webull reconcile: the venue reports %d order(s)", len(out))
        return out

    def _emit_known(self, row: Mapping[str, Any], mine: PlacedOrder,
                    coid: str) -> PlacedOrder:
        """This order, under the identity it was **first** recorded under.

        **The key an order's fills are booked under must never change over that
        order's life**, and the first draft of the register broke that rule in
        the one place it is expensive. Measured, on this branch, against the
        commit it was cut from:

        * cycle 1, the venue reports the order PARTIAL_FILLED 1 of 2. It is not
          terminal, so it is not settled; the loop falls to
          :meth:`_describe_foreign` and the fill is booked under
          ``venue-fill|webull|<coid>:0:1``.
        * cycle 2, the venue reports it FILLED 2 of 2. It settles, and the loop
          emitted it as *ours* -- ``discovered=False``, the engine's own key.
          ``Engine._fill_key_base`` returns that key without consulting the
          ledger (``engine.py``, ``if not order.discovered``), so
          ``_unbooked_deltas`` has nothing to collide with and books the whole
          cumulative again.

        The venue executed 2 contracts; the book held 3. Then ``_run_exits`` and
        ``_arm_protection`` both size off the book, so the standing sell goes
        out for a quantity the account does not hold -- a naked short of the
        difference the moment it fills.

        So ``discovered`` and the key travel together and neither moves.
        ``mine.discovered`` is the record of how this order first reached the
        book: ``False`` for one ``submit`` placed and the engine already booked,
        ``True`` for one only the venue ever told us about. A recovered order is
        the second kind -- ``submit`` raised, so the engine never received it
        and ``apply_order`` never ran for it -- and saying so is not a
        compromise, it is the truth that makes the ledger join work across a
        restart.

        The *contents* are rebuilt from this cycle's row every time, which is
        how a growing cumulative fill reaches the book as a delta.
        """
        placed = self._placed_from_row(row, mine.intent, mine.idempotency_key,
                                       coid, mine.submitted_at)
        return replace(placed, discovered=True) if mine.discovered else placed

    # --------------------------------------------- the unsettled register
    def _settle_unsettled(self, rows: list[Mapping[str, Any]], *,
                          history_ok: bool) -> None:
        """Resolve what the venue's own rows say about every unsettled id.

        The gap this closes, stated plainly, because it cost a session:
        ``reconcile`` read the open book and the order history on every cycle,
        walked every row, and then logged

            ``N order(s) from this session were never settled``

        at ERROR -- **while holding the row that answered the question**. On
        2026-09-22 that was ``ccb1f0c88676e11d445d341b92fdddd7``, which
        ``get_order_detail`` reports as CANCELLED with 0 of 1 filled and which
        ``list_order_history`` returns on every single cycle. 72 identical ERROR
        lines in 72 minutes about an order the venue had finished with.

        Three outcomes, and each is a different thing to say:

        **The venue reports it, terminal.** It is settled. It is rebuilt from
        the engine's own intent -- so the fill carries the spread the decision
        was priced against -- under the *venue's* key and marked ``discovered``,
        and goes through :meth:`_recover`, which takes it out of the register
        and files the decision in ``_recovered``. The next submit of that
        decision therefore reaches :meth:`_recovered_answer` rather than the
        venue: it gets the terminal order back when nothing executed, so
        ``_attempt_settled`` retires the key and a genuinely new proposal goes
        through, and a refusal that says what filled when something did. Logged
        once, at WARNING: clearing a settled order is information, not an
        emergency.

        **The venue reports it, still working.** This is what the register is
        actually for -- a live order at the venue with nothing in this process
        watching it -- and it keeps its ERROR, every cycle, because it is the
        one case that deserves to shout. It is also **cancelled**, every cycle
        until the venue reports it finished: it used to be left working until
        the close with a log line asking for a person, although the cancel was
        the one thing ``submit`` had failed to do.

        **The venue does not mention it at all.** An inference, not a reading.
        It is counted rather than acted on: see
        :data:`UNSETTLED_ABSENT_CONFIRMATIONS` for what makes a cycle count and
        :data:`CLEAR_ABSENT_UNSETTLED_ENV` for the switch that must be armed
        before a count is allowed to clear anything. Disarmed -- the default --
        the id stays and says so on the periodic line.

        **Never raises.** It is called from ``reconcile``, whose failure returns
        the cycle without trading; a bookkeeping error in here must not be able
        to do that. A cycle never raises, and neither does a register.
        """
        if not self._unsettled:
            return
        try:
            self._settle_unsettled_inner(rows, history_ok=history_ok)
        except Exception:
            log.exception("webull: the unsettled register could not be "
                          "resolved this cycle; every id it holds stays held, "
                          "which is the conservative direction")

    def _settle_unsettled_inner(self, rows: list[Mapping[str, Any]], *,
                                history_ok: bool) -> None:
        by_id: dict[str, Mapping[str, Any]] = {}
        for row in rows:
            named = _deep_text(row, _CLIENT_ID_FIELDS)
            if named:
                # `setdefault`, and the open-book rows come first, so an order
                # the venue lists as open *and* carries in history reads as the
                # open one. That is the conservative reading: working beats
                # finished, and a still-working order keeps its alarm.
                by_id.setdefault(named.strip().lower(), row)
        armed = clear_absent_unsettled_armed(os.environ)

        for coid in sorted(self._unsettled):
            context = self._unsettled_context.get(coid)
            if context is None:
                # Defensive, and it forgets nothing: an id with no decision
                # beside it cannot be settled as ours, so it keeps its place in
                # the register and says why.
                context = _Unsettled(intent=None, idempotency_key=None,
                                     submitted_at=self.now())
                self._unsettled_context[coid] = context
            context.reconciles += 1

            row = by_id.get(coid)
            if row is not None:
                self._settle_one(coid, context, row)
                continue
            if _mentions(rows, coid):
                context.absences = 0
                self._still_unsettled(
                    coid, context,
                    "the venue's answer names it under a field this adapter "
                    "does not read, so no status could be taken from the row")
                continue
            if not history_ok:
                # Absence from the open book alone is not absence from the
                # venue: a cancelled order is exactly that, and it is the live
                # case. Unknown is not zero, so the count resets.
                context.absences = 0
                self._still_unsettled(
                    coid, context,
                    "the order history was not read on this cycle, and absence "
                    "from the open book alone is what a finished order looks "
                    "like")
                continue
            context.absences += 1
            if context.absences < UNSETTLED_ABSENT_CONFIRMATIONS:
                self._still_unsettled(
                    coid, context,
                    f"neither the open book nor the order history mentions it "
                    f"({context.absences} of {UNSETTLED_ABSENT_CONFIRMATIONS} "
                    f"conclusive reads)")
                continue
            if not armed:
                self._still_unsettled(
                    coid, context,
                    f"the venue has had no record of it for "
                    f"{context.absences} conclusive reads, which is enough to "
                    f"call it dead -- but {CLEAR_ABSENT_UNSETTLED_ENV} is not "
                    f"set, so it is kept")
                continue
            self._forget_unsettled(coid)
            log.warning(
                "webull: order %s is gone. Neither the open book nor the order "
                "history has mentioned it on %d consecutive reads in which both "
                "answered, so it never reached the venue or the venue has no "
                "record of it. It is cleared from the unsettled register and "
                "this decision may be proposed again. Nothing was booked: no "
                "fill was ever read for it.",
                coid, context.absences)

    def _settle_one(self, coid: str, context: _Unsettled,
                    row: Mapping[str, Any]) -> None:
        """One unsettled id, against the row the venue just returned for it."""
        status, word = _status_of_row(row)
        if context.intent is None or context.idempotency_key is None:
            # No decision to rebuild it from. Report what the venue says and
            # keep the id: a settlement that cannot name the order's own
            # idempotency key cannot say which decision is spent, and clearing
            # without that is how a second order for one decision gets placed.
            #
            # The count resets like every other branch in which the venue said
            # something. `_Unsettled.absences` documents that invariant and
            # this was the one branch that did not honour it: two silent cycles,
            # then the venue names the order, then one more silent cycle used to
            # reach three and declare it gone one cycle after it was seen.
            context.absences = 0
            self._still_unsettled(
                coid, context,
                f"the venue reports it as {word or status or 'unreadable'}, "
                f"but this process no longer holds the decision it was placed "
                f"under, so it cannot be recorded")
            return
        # Built under the VENUE's key and marked discovered, not under the
        # engine's. `submit` raised for this order, so the engine never received
        # it and `Portfolio.apply_order` never ran for it: every contract on it
        # reaches the book through `Engine._book_discovered`, which is the path
        # with the ledger join that survives a restart. See `_emit_known` for
        # the two-cycle sequence that made the alternative book a position twice.
        #
        # The engine's real *intent* is still what it is rebuilt from, and that
        # is the whole point of keeping the decision beside the id: the fill
        # carries `spread_at_fill` measured off the book the decision was priced
        # against, instead of the None a NaN placeholder quote produces.
        order = replace(
            self._placed_from_row(row, context.intent, _reconciled_key(coid),
                                  coid, context.submitted_at),
            discovered=True)
        if not order.is_terminal:
            context.absences = 0
            if word in _TERMINAL_STATUS:
                # A finished word held open by `_placed_from_row`: the venue
                # reports a fill it does not price. Not "still working", which
                # would send a person looking for a live order that is not there.
                log.error(
                    "webull: order %s is finished at the venue -- it reports "
                    "%s -- but its fill cannot be read: no price to book it at. "
                    "This process lost track of it, nothing is booked, and no "
                    "further order will be placed for that decision. This one "
                    "needs a person.", coid, word)
                return
            # Cancelled, which is the one thing `submit` failed to do for it.
            # Left alone, a DAY limit from a lost decision works until the
            # close and can fill after the kill switch or the budget has moved
            # -- the second path around the risk engine `_cancel_remainder`
            # exists to close. The id stays in the register: a later read that
            # shows it terminal settles it through `_recover`, with whatever
            # filled before the cancel landed. A cancel that fails is said and
            # changes nothing; the next reconcile asks again.
            try:
                self._api().cancel_order(self._account_id, coid)
                sent = "a cancel has been sent"
            except Exception as exc:
                sent = (f"the cancel failed ({type(exc).__name__}: {exc}) and "
                        f"is sent again on the next reconcile")
            log.error(
                "webull: order %s is STILL WORKING at the venue -- it reports "
                "%s -- and this process lost track of it; %s. No further order "
                "will be placed for that decision until the venue reports it "
                "finished.", coid, word or order.status, sent)
            return
        self._recover(coid, context.idempotency_key, order)
        log.warning(
            "webull: order %s is settled after %d reconcile(s) -- the venue's "
            "own record says %s with %g of %d filled. It is out of the "
            "unsettled register; %s",
            coid, context.reconciles, word or order.status,
            abs(order.filled_quantity), order.intent.quantity,
            "its fills are booked from the venue's own row and that decision "
            "is spent." if order.fills else
            "nothing executed, so a re-proposal of that decision now gets this "
            "order back rather than a refusal.")

    def _still_unsettled(self, coid: str, context: _Unsettled,
                         why: str) -> None:
        """Say that an id is still outstanding, at a cadence a reader survives.

        The first sighting is ``submit``'s own ERROR, logged at the moment the
        order was lost, which is when it is worth interrupting someone. What
        this adds is a periodic reminder at WARNING, once every
        :data:`UNSETTLED_REPEAT_EVERY` reconciles. The line it replaced was an
        ERROR on every one of them.
        """
        if context.reconciles % UNSETTLED_REPEAT_EVERY:
            return
        log.warning(
            "webull: order %s is still unsettled after %d reconcile(s): %s. No "
            "order will be placed for that decision while this stands.",
            coid, context.reconciles, why)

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
        limit = _deep_number(row, ("limit_price", "limitPrice", "price")) or 0.01
        # `total_quantity` leads `quantity` here, and the order matters now that
        # the read descends: the order record carries `total_quantity` and the
        # leg under it carries `quantity`, which on a combo is a ratio and not
        # the size of anything. `_deep_number` prefers the outer record, so the
        # order's own number wins whichever spelling it used.
        quantity = _deep_number(row, ("total_quantity", "quantity", "qty")) or 1
        shape = _order_shape(row)
        if shape["protective"]:
            # "Resting" only when the row's own status says so (EX-B/N-item,
            # DESIGN-exits-v2-prereqs §EXV-1.2). `reconcile` reaches this row
            # from `list_order_open` *and* `list_order_history` -- see
            # `reconcile`'s own docstring -- and a CANCELLED or FILLED
            # protective order shows up in history for a while after it
            # stopped resting. Logging every one of those at INFO as "a
            # standing sell ... resting" told an operator the position was
            # covered when it was not, on the strength of the order *type*
            # alone. Named after the mistake:
            # ``test_a_cancelled_standing_sell_was_logged_as_resting``.
            status, word = _status_of_row(row)
            stop_text = ("unreadable" if shape["venue_stop_price"] is None
                        else f"{shape['venue_stop_price']:.2f}")
            if status in (OrderStatus.ACCEPTED, OrderStatus.PARTIALLY_FILLED):
                # Said out loud, at INFO, because after a restart this is the
                # line that tells an operator the position was not naked
                # overnight.
                log.info("webull reports a resting %s under %s with a stop "
                         "of %s; it is a standing sell, not a foreign order",
                         shape["venue_order_type"], coid, stop_text)
            else:
                outcome = status.value if status is not None else (word or
                                                                    "unreadable")
                log.warning("webull reports a %s under %s with a stop of %s "
                            "-- the venue's own status is %s, so it is NOT "
                            "resting; the position is unprotected unless "
                            "something else is",
                            shape["venue_order_type"], coid, stop_text,
                            outcome)
        # The stop is **not** substituted for the missing limit. A stop price in
        # a limit field is a wrong label, and this repository's rule is that a
        # modelled or re-purposed number is never quoted as a recorded one; the
        # placeholder stays a visible placeholder and the real number travels
        # under its own name in the meta.
        intent = OrderIntent(
            legs=legs,
            quantity=max(1, int(quantity)),
            limit_price=float(limit),
            submitted_at=self.now(),
            meta={"reconciled": True, "client_order_id": coid, **shape},
        )
        described = self._placed_from_row(
            row, intent, _reconciled_key(coid), coid, self.now())
        # Marked structurally rather than sniffed out of the key's prefix by a
        # caller. The engine derives a discovered fill's book key differently
        # from a submitted one, and a mistake in that derivation is a
        # double-counted position.
        return replace(described, discovered=True)

    def _legs_from_row(self, row: Mapping[str, Any]) -> list[Leg]:
        """The contracts a venue row describes, or ``[]`` for unreadable.

        **The legs are two levels down, not at the top.** Measured against the
        live account on 2026-09-21: ``list_order_open`` and
        ``list_order_history`` answer ``row -> row["orders"][0] ->
        ...["legs"][0]``, so ``row.get("legs")`` was ``None`` on every real row
        and this returned ``[]`` for all 71 of them. ``_describe_foreign`` then
        returned ``None`` for each, and ``reconcile`` logged "the venue reports
        0 order(s)" over a book with 71 in it -- so **a fill this process did
        not submit could not be discovered at all**, 614 cycles of it in one
        day's log.

        Only a record's ``legs`` list is a candidate, never a record that merely
        looks leg-shaped. That distinction is the whole of the second half of
        the defect: the intermediate ``orders`` record carries ``symbol:
        "TSLA"`` -- the bare root -- and no option field whatever, so a reader
        that asked "does this record name part of a contract" got yes from the
        root and then failed the entire row on the missing strike, which is the
        very rule below. The rule is right; feeding it a wrapper was not.

        ``[]`` stays the answer for a row this code genuinely cannot read, and
        the caller still logs it and describes nothing. A half-read contract
        must never become an order.
        """
        raw: list[Any] = []
        for rec in order_records(row):
            found = rec.get("legs")
            if isinstance(found, list):
                raw.extend(found)
        if not raw:
            return []
        legs: list[Leg] = []
        for item in raw:
            if not isinstance(item, Mapping):
                return []
            symbol = _text(item, ("symbol", "ticker"))
            strike = _number(item, ("strike_price", "strikePrice"))
            expiry_raw = _text(item, ("option_expire_date", "optionExpireDate"))
            option_type = (_text(item, ("option_type", "optionType")) or "").upper()
            # The leg's own side, else the order's that encloses it -- never a
            # default. `else Side.BUY` read a leg that did not say as a buy, so
            # a discovered filled sell grew the book instead of closing it.
            # Nothing saying either way is a row this code cannot read.
            side = (_text(item, ("side",)) or _deep_text(row, ("side",))
                    or "").upper()
            if side not in ("BUY", "SELL"):
                return []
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
                    # A leg rebuilt from a venue order carries no
                    # market data at all: every number above is NaN and
                    # every flag that can say so says so, so a reader
                    # cannot take one for a quote anybody measured.
                    volume_known=False, open_interest_known=False,
                    iv_known=False, vega_known=False,
                ),
                side=Side.SELL if side == "SELL" else Side.BUY,  # checked above
                ratio=max(1, int(_number(item, ("quantity", "qty")) or 1)),
            ))
        return legs

    # ----------------------------------------------------------------- utils
    def _record(self, order: PlacedOrder) -> None:
        self._orders[order.order_id] = order
        self._by_key[order.idempotency_key] = order.order_id
        self._forget_unsettled(order.order_id)

    def _recover(self, coid: str, key: str, order: PlacedOrder) -> None:
        """File an order the venue settled after this process had lost it.

        Not :meth:`_record`, and the difference is the whole of the correction
        this fix makes. ``_record`` writes ``_by_key``, and ``_by_key`` is the
        map :meth:`submit` returns an order from -- after which the engine runs
        ``Portfolio.apply_order`` on it, booking its fills under **the engine's
        key**. A recovered order's fills reach the book the other way, through
        ``reconcile`` and ``Engine._book_discovered``, under the venue's key. A
        settlement that populated ``_by_key`` would therefore have put every
        contract on it into the book twice, one cycle apart, with nothing
        raising.

        So the order goes into ``_orders`` -- carrying the venue identity, which
        is what :meth:`_emit_known` keeps stable from here on -- and the
        *decision* it belongs to goes into ``_recovered``, which is what
        :meth:`submit` consults so it can still refuse to place a second order
        for it. Both halves of the old ``_record`` are kept; they are just kept
        in the two places that can each hold only what is true.
        """
        self._orders[coid] = order
        self._recovered[key] = coid
        self._forget_unsettled(coid)

    # ------------------------------------------------------------ order timing (PAPER-3)
    def _note_timing(self, coid: str, *, stamp: str | None = None, **fields: object) -> None:
        """Remember what happened to ``coid`` and when. ``stamp`` names a field to set to the adapter's
        own clock (ISO text), READ INSIDE the guard (review M7, 21 Nov 2026: the read used to be an
        argument at the call, outside it, and a clock that raised there stopped a cancel). A clock
        that cannot be read leaves the field out: unknown is not a time. Added to what is known,
        never replacing the send time; bounded by :data:`TIMING_KEPT`. Record only and never raises:
        a clock or a dict that failed must not touch a submit."""
        try:
            if stamp is not None:
                fields[stamp] = self.now().isoformat()
        except Exception:
            log.debug("order timing: the clock could not be read for %s", stamp, exc_info=True)
        try:
            entry = self._timing.get(coid)
            if entry is None:
                entry = self._timing[coid] = {}
                while len(self._timing) > TIMING_KEPT:
                    self._timing.popitem(last=False)
            else:
                self._timing.move_to_end(coid)
            for name, value in fields.items():
                if name == "sent_at" and "sent_at" in entry:
                    continue                    # the first send is THE send
                entry[name] = value
        except Exception:
            log.debug("order timing could not be noted for %s", coid, exc_info=True)

    def _finish_timing(self, coid: str, order: PlacedOrder) -> None:
        """The order reached a terminal state: note when this process saw it, the adapter's reading of
        the venue's last status, and how long it rested since the send. Never raises."""
        try:
            now = self.now()
            fields: dict[str, object] = {
                "terminal_at": now.isoformat(),
                "venue_status": str(getattr(order.status, "value", order.status)),
            }
            sent = (self._timing.get(coid) or {}).get("sent_at")
            if isinstance(sent, str):
                fields["rested_s"] = (now - dt.datetime.fromisoformat(sent)).total_seconds()
            self._note_timing(coid, **fields)
        except Exception:
            log.debug("order timing could not be finished for %s", coid, exc_info=True)

    def order_timing(self, order_id: str) -> dict[str, object] | None:
        """What this process knows about one order's real life, or ``None`` (PAPER-3, 21 Nov 2026).

        ``sent_at`` (the adapter's clock just before the place call), ``terminal_at`` (when it saw a
        terminal state), ``rested_s`` (the two apart), ``venue_status`` (the adapter's reading of the
        venue's last status) and, for an order the adapter cancelled, ``cancel_requested_at`` and
        ``cancel_cause``. A copy: nothing outside changes what is kept. ``None`` for an order this
        process never sent (a discovered one, after a restart): unknown is not a time. The ledger gets
        it through ``record_order(timing=...)``, in the payload, never in ``occurred_at``."""
        entry = self._timing.get(order_id)
        return dict(entry) if entry is not None else None

    def _recovered_answer(self, key: str, coid: str) -> PlacedOrder:
        """What ``submit`` may hand back for a decision the venue settled.

        **Nothing executed** -- CANCELLED 0 of 1, which is the live case
        (``ccb1f0c88676e11d445d341b92fdddd7`` on 2026-09-22) -- so the order is
        handed back under the engine's own key. ``apply_order`` books nothing
        from it, ``_attempt_settled`` retires the key because the venue finished
        with it without filling, and the next proposal of that decision goes
        through under ``#n+1``. That is the refusal this whole change was for.

        **Something executed**, and the answer has to be a refusal, because
        those contracts are already in the book: ``reconcile`` emitted the order
        and ``Engine._book_discovered`` applied its fills under the venue's key.
        Handing it back here would book them a second time under the engine's
        key -- one decision, two positions, and an over-sized standing sell
        against the difference. The decision is spent, which is exactly what
        ``_attempt_settled`` says about an order that filled, so refusing is not
        a gap in the fix; it is the fix.

        The refusal is not the old "may still be live at the venue and its state
        cannot be read" line. That one was true when nothing knew the outcome
        and is a lie now that the venue has answered, so it says what happened.

        **What this hands back is the idempotency path and is pinned**
        (``tests/test_a_recovered_cancelled_entry_was_recorded_twice_and_raised_a_false_error.py``).
        Handing a cancelled, nothing-filled order back under the engine's key means the engine
        files an order ``reconcile`` has already had filed under the venue's key. The ledger
        takes that second write as the same fact twice
        (:func:`tbot.storage.trades.record_order`, PAPER-1, 20 Nov 2026); this method is not
        changed to avoid it.
        """
        order = self._orders[coid]
        if order.fills:
            raise BrokerError(
                f"webull: order {coid} was lost by this process and the venue's "
                f"own record settled it as {order.status} with "
                f"{abs(order.filled_quantity):g} of {order.intent.quantity} "
                f"filled. Its fills reach the book through reconcile, under "
                f"the venue's key, which has already reported them, so handing "
                f"this order back would book them a second time. The "
                f"decision is spent; no second order is placed for it")
        return replace(order, idempotency_key=key, discovered=False)

    def _remember_unsettled(self, coid: str, intent: OrderIntent, key: str,
                            ts: dt.datetime) -> None:
        """Register an order whose fate was never established, with its decision.

        The decision travels with the id because that is what lets a later
        reconcile settle it as *ours*: the engine's own intent and idempotency
        key rebuild the real order off the venue's row, so a fill recovered that
        way books under the key the submit path would have used and carries the
        spread the decision was priced against.
        """
        self._unsettled.add(coid)
        self._unsettled_context[coid] = _Unsettled(
            intent=intent, idempotency_key=key, submitted_at=ts)

    def unsettled_legs(self) -> frozenset[tuple[str, Side]]:
        """Every (contract, side) a lost order of this process may still hold.

        The register refuses a second placement **of one decision**, and a
        decision is its client order id: a digest of a key that carries the
        limit. So a re-proposal of the same contract one cent higher was a new
        id, not in the register, and a second BUY went out beside the lost one
        -- two DAY limits resting, both able to fill, neither in the book the
        caps size from (BLIND-RUN-BCD-CRITM, survivor 0). This is the
        contract-level answer the engine's entry gate asks for.

        Read from memory; it never calls the venue. It shrinks exactly when the
        register does -- :meth:`_settle_unsettled` on the reconcile that opens
        every cycle, :meth:`_record` and :meth:`_recover` -- so a contract is
        held for as long as the order's fate is unknown and not a cycle longer.

        An id with no decision beside it (``_settle_unsettled_inner``'s
        defensive branch) names no contract and contributes nothing. That is
        stated, not hidden: ``_remember_unsettled`` writes both together and
        :meth:`_forget_unsettled` drops both, so the branch is unreachable
        without a bug, and holding every contract on it would close the desk.

        **Only this session's.** Every order goes out ``DAY``, so one lost in an
        earlier session cannot be resting now, and whatever it filled before
        the close is in the order history the reconcile reads. Without this
        bound a ghost -- an order the venue has no record of, one of the three
        ids ever lost live (``d38037d2...``, HTTP 417 "Order not present") --
        held its contract for the life of the process while
        :data:`CLEAR_ABSENT_UNSETTLED_ENV` is off, which it is. A stamp whose
        session cannot be read counts as this session's: unknown holds.
        """
        today = market_date(self.now())
        held: set[tuple[str, Side]] = set()
        for coid in self._unsettled:
            context = self._unsettled_context.get(coid)
            if context is None or context.intent is None:
                continue
            try:
                if market_date(context.submitted_at) < today:
                    continue
            except Exception:
                pass
            for leg in context.intent.legs:
                held.add((leg.quote.occ_symbol.replace(" ", "").upper(),
                          leg.side))
        return frozenset(held)

    def rereads_rather_than_places(self, idempotency_key: str) -> bool:
        """True when :meth:`submit` of this key can only re-read a lost order.

        The one decision :meth:`unsettled_legs` must not hold back is **the lost
        order itself**. ``submit`` of a key whose client order id is in the
        register never places anything: it reads the order by id
        (:meth:`_settle_unknown` -- ``get_order_detail``, then cancel and
        confirm) and hands back what the venue says, or raises. That read is
        the engine's only road to a lost order that filled while the history
        read does not list it, and to one still working that ought to be
        cancelled. The first version of the entry hold refused this retry with
        every other entry on the leg, and measured over the scripted venue the
        book held 0 against 1 filled, and a working lost order was never
        cancelled (CRITM-1 review).

        Read from memory; no venue call; never raises.
        """
        return client_order_id(idempotency_key) in self._unsettled

    def _unsettled_on(self, occs: set[str]) -> dict[str, str]:
        """Unsettled ids, reported executed, whose decision names a contract here.

        ``{client order id: contract}``. Only ids in ``_executed_unpriced`` --
        the venue said contracts executed -- and deliberately not every lost
        order. An order lost to a timeout has no evidence of execution, and
        ``tests/test_a_retried_lost_order_was_dated_by_the_retry.py`` and
        ``tests/test_unsettled_ghost_clears.py`` place a new decision on the
        same contract beside one; refusing those on no evidence would refuse a
        legitimate trade. The still-working ones are now cancelled by
        :meth:`_settle_one` instead. An id kept with no decision beside it names
        no contract and blocks nothing here.
        """
        wanted = {o.replace(" ", "").upper() for o in occs}
        out: dict[str, str] = {}
        for coid in self._unsettled & self._executed_unpriced:
            context = self._unsettled_context.get(coid)
            if context is None or context.intent is None:
                continue
            for leg in context.intent.legs:
                occ = leg.quote.occ_symbol.replace(" ", "").upper()
                if occ in wanted:
                    out[coid] = occ
        return out

    def _forget_unsettled(self, coid: str) -> None:
        """Drop an id from the register and from everything that tracks it.

        One remover for both structures. Two call sites removing from one and
        forgetting the other is how a register comes to disagree with itself.
        """
        self._unsettled.discard(coid)
        self._unsettled_context.pop(coid, None)
        self._discovered_with_fills.discard(coid)
        self._executed_unpriced.discard(coid)
