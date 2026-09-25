#!/usr/bin/env python
"""The preview gate, and the probe that asks what this account actually accepts.

**It places nothing.** Every call it makes is a read or Webull's own
``preview_order``, which the venue documents as non-mutating and which was
verified as such on 2026-09-14: it returns an estimated cost and fee and creates
no order (``list_order_open`` stayed empty afterwards). ``place_order``,
``cancel_order`` and ``replace_order`` are never reached from this file, and
``tests/test_protective_probe.py`` fails the build if one ever is.

What it is for
--------------
``broker/webull.py`` has never placed an order. Its fill-shaped paths are
exercised only against mocks, and the field names a *working* order uses for its
status and its fills are read through alias lists rather than from an observed
response. This script is what turns that from a guess into a measurement without
risking money: it proves that the credentials sign, that the account answers,
that a real TSLA contract resolves, and that the exact order body the adapter
would place is one the venue accepts.

    python scripts/webull_preview.py                 # nearest Friday, near the money
    python scripts/webull_preview.py --occ TSLA260918C00380000 --limit 1.40

The probe: five previews, four of them new
------------------------------------------
Step 2 of the standing-sell build. A protective sell that rests at the venue --
so a position still closes when this machine does not -- needs an order type
this adapter has never sent. Three independent documents (Webull's options API
page, its Trading API FAQ, and its own reference client's ``constants.py``) say
options accept ``LIMIT``, ``STOP_LOSS`` and ``STOP_LOSS_LIMIT`` and do not
accept ``MARKET`` or ``TRAILING_STOP_LOSS``; the same pages say GTC is buy-side
only, so a protective SELL can only be DAY. **Zero of those claims have been
measured against this account.** The installed SDK cannot settle it either: its
typed order-type enum sits on the deprecated v1 path, while the v3 path this
repo uses is a dict passthrough that validates nothing. The server is the only
authority, and these five previews are how it is asked for the price of five
read-only round trips.

    P0  LIMIT / BUY_TO_OPEN / DAY            the body already accepted, the baseline
    P1  STOP_LOSS_LIMIT / SELL_TO_CLOSE      the question: can protection rest here?
    P2  P1 with position_intent=BUY_TO_OPEN  the control
    P3  LIMIT / SELL_TO_CLOSE / GTC          is the overnight gap a rule or a choice?
    P4  STOP_LOSS / SELL_TO_CLOSE / no limit the documented contradiction

P0 and P2 are what make the other three readable. Without P0 a refusal anywhere
says only that something about the credentials, the account or the contract has
moved. Without P2 an HTTP 417 on P1 cannot be told apart from "this account has
no position to close" -- and an uninterpretable result is worse than none.

P2 differs from P1 in ``position_intent`` and in nothing else, which is what
makes it a control and is asserted by test. It therefore carries ``side: SELL``
with ``BUY_TO_OPEN``, a combination the venue may object to on its own; that is
a third outcome and the reading below names it rather than folding it into an
answer about the order type.

Every body is built by ``WebullBroker._order_payload`` and then varied by a
declared set of fields, printed with the result. A hand-written second body
would be a parallel predicate: the leg construction, the OCC round-trip guard,
the non-standard-root refusal and the tick rounding all live in the adapter, and
previewing anything else would prove nothing about the order that would be sent.
``protect()``'s own builder, ``_protective_payload``, now exists, and P1 is
checked against it field for field before anything is sent (exit 7 on any
difference); the override tables below are what that check keeps honest.

Exit codes
----------
``0`` the run completed and the open-order book was provably identical before
and after. That alone licenses "nothing this run created is resting"; the
printed reading says "placed nothing" only when the order history was *also*
read at both ends and was identical, and says what was not compared when it was
not. ``1`` the baseline P0 was refused, so nothing below it is interpretable.
``2`` credentials are missing. ``3`` the open-order book could not be read at
one end, so "unchanged" cannot be claimed -- unknown is never zero and never
"nothing happened". ``4`` the open orders *or the order history* changed:
something was placed that nobody placed, which outranks every other outcome.
``5`` the prices, quantity or contract given cannot be built into the orders
this run previews, and nothing was sent. ``6`` a bot holds this data directory,
or whether one does could not be determined, and nothing was read or sent.
``7`` the stop probe no longer equals the body ``protect()`` sends, and nothing
was sent.

What "unchanged" is measured on
-------------------------------
Every page of ``list_order_open`` and every page of ``list_order_history``,
before and after, each reduced to identity and state. The open book alone was
not enough: an order that a preview created and that then filled, was rejected
or was cancelled between the two reads leaves no open row, and the script used
to print "placed nothing" over it. Order history is where a terminal order
shows up (``WebullBroker.reconcile`` reads it for the same reason). Positions
are **not** read: the position response has never been observed from this
account, so its identity fields would be guessed, and a fill that moves a
position is an order the history already carries.

A 200 is not an order list. A body that is not recognisably one of the shapes
the adapter has observed (``{"data": [...]}`` and its three siblings, or a bare
list of rows) makes that read UNKNOWN; it is never an empty book.

Not while the bot is running
----------------------------
The fingerprint covers every order on the account, so the launchd bot's own
DAY limits, placed and cancelled between the two reads, would read as a changed
book -- a false accusation against the venue -- or a bot cancel could mask an
order a preview created. The script therefore refuses, before any read or
preview, while ``<data_dir>/tbot.lock`` is held, and also when whether it is
held cannot be determined.

Reads ``WEBULL_APP_KEY_PAPER``, ``WEBULL_APP_SECRET_PAPER``,
``WEBULL_ACCOUNT_ID_PAPER`` and ``WEBULL_ENDPOINT_PAPER`` from the environment
or ``.env`` (via :func:`tbot.broker.webull.webull_credentials`, the one
reader -- design §11.1: trading reads only the ``_PAPER`` names). It never
prints any of them. ``TBOT_ALLOW_WEBULL`` is deliberately **not** consulted:
arming the trading loop and asking the venue a question by hand are different
decisions, and this is the one that has to come first.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from tbot.broker.base import BrokerError
from tbot.broker.webull import (
    _FILLED_QTY_FIELDS,
    _ORDER_ID_FIELDS,
    _STATUS_FIELDS,
    WebullBroker,
    _text,
    webull_credentials,
)
from tbot.compute.repricer import round_to_tick, tick_size
from tbot.compute.timeto import market_date
from tbot.config import load_config
from tbot.data.chain import OptionQuote, parse_occ_symbol
from tbot.ops import instance_lock
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.storage.postgres import load_dotenv

# The two bodies every probe is a variant of. Both come out of
# `_order_payload`; they differ only in the side of their single leg, which is
# what makes one an entry and the other a close.
BASE_ENTRY = "entry"
BASE_PROTECT = "protect"

ACCEPTED = "ACCEPTED"
REFUSED = "REFUSED"

BOOK_UNCHANGED = "UNCHANGED"
BOOK_CHANGED = "CHANGED"
BOOK_UNKNOWN = "UNKNOWN"
"""The open-order book before the probes against the book after them.

``UNKNOWN`` is a third state and not a shade of ``UNCHANGED``. A read that
failed is not evidence that nothing was placed, for the same reason
``reconcile`` raises rather than returning an empty list: "returning an empty
list on a network error would declare the venue empty and open the desk on no
evidence". Here the claim would be worse still -- a positive statement that this
script mutated nothing, made on a read that never came back.
"""

EXIT_OK = 0
EXIT_BASELINE_REFUSED = 1
EXIT_NO_CREDENTIALS = 2
EXIT_BOOK_UNKNOWN = 3
EXIT_BOOK_CHANGED = 4
EXIT_UNUSABLE_PRICES = 5
EXIT_BOT_RUNNING = 6
EXIT_PROBE_DRIFT = 7

BASELINE = "P0"

# The repo's own stop rule, used only to pick a plausible default trigger.
# `risk/exits.py` is the authority on what a stop *is*; this is a price for a
# preview, not a rule, and the operator can override it with --stop.
_DEFAULT_STOP_FRACTION = 0.5


@dataclass(frozen=True, slots=True)
class Probe:
    """One preview: a base body, a declared delta, and the question it answers.

    ``sets`` and ``drops`` are the *whole* difference from the base body, which
    ``probe_body`` enforces and a test asserts. That is the property that keeps
    "what is previewed is what would be placed" true: everything not named here
    came from the adapter.
    """

    name: str
    base: str
    question: str
    sets: Mapping[str, str] = field(default_factory=dict)
    drops: tuple[str, ...] = ()


def build_probes(stop_price: str) -> tuple[Probe, ...]:
    """The five previews, with the stop already formatted as the venue wants it.

    ``stop_price`` arrives as a string because that is what the body carries --
    ``_order_payload`` writes ``f"{limit:.2f}"`` -- and because a float here
    would be one more place for a price to pick up a rounding error between the
    tick grid and the socket.
    """
    return (
        Probe(
            name="P0", base=BASE_ENTRY,
            question="does this account still preview the body it accepted on 2026-09-14?",
        ),
        Probe(
            name="P1", base=BASE_PROTECT,
            question="does this account accept a protective STOP_LOSS_LIMIT sell to close?",
            sets={"order_type": "STOP_LOSS_LIMIT", "stop_price": stop_price},
        ),
        Probe(
            name="P2", base=BASE_PROTECT,
            question="the control: the same body, opening instead of closing",
            sets={"order_type": "STOP_LOSS_LIMIT", "stop_price": stop_price,
                  "position_intent": "BUY_TO_OPEN"},
        ),
        Probe(
            name="P3", base=BASE_PROTECT,
            question="is the overnight gap a venue constraint or our own decision?",
            sets={"time_in_force": "GTC"},
        ),
        Probe(
            name="P4", base=BASE_PROTECT,
            question="what does the venue do with STOP_LOSS and no limit price?",
            sets={"order_type": "STOP_LOSS", "stop_price": stop_price},
            drops=("limit_price",),
        ),
    )


def protective_prices(entry_limit: float, stop: float | None,
                      stop_limit: float | None) -> tuple[float, float]:
    """The trigger and the offer for a protective sell, on the tick grid.

    Rounded the way ``WebullBroker._protective_payload`` -- the body
    ``protect()`` sends -- rounds them, because previewing any other price
    proves nothing about the order that would rest. The offer rounds **down**,
    the direction that fills for a sell. The trigger rounds **up**, the
    direction that fires sooner. It used to round down as well, so ``--stop
    0.715`` previewed 0.71 while ``protect()`` would send 0.72. The defaults are
    a minus-50% trigger (half the entry, rounded down) and an offer one tick
    beneath the trigger; neither is a rule, and neither is read by anything but
    this script.

    Two refusals, both before anything is sent:

    * an offer *above* its own trigger is not a protective order. STOP_LOSS_LIMIT
      triggers and then offers, so on a sell an offer above the trigger can
      never fill at the moment it fires -- the order would rest unfilled by
      construction, which is protection that is decorative.
    * a price that is not a positive finite number is not a price -- checked
      on the entry limit too, and on both prices again **after** rounding,
      because ``0.004`` is positive and rounds to ``0.00``, and ``inf`` does
      not round at all (``OverflowError``). A preview refused for arithmetic
      would be recorded as the venue refusing the order *type*, which is the
      uninterpretable answer this whole step exists to avoid.

    Rounding matters for the same reason it matters in the engine: US options
    tick at $0.01 below $3.00 and $0.05 at or above (EC-19), and ``0.29 / 0.01``
    is 28.999999999999996 in binary floating point, which once took an on-tick
    $0.29 sell limit to $0.28.
    """
    _require_price("entry limit", entry_limit)
    if stop is None:
        stop = round_to_tick(entry_limit * _DEFAULT_STOP_FRACTION, "down")
    _require_price("stop", stop)
    stop = _require_price("stop", round_to_tick(stop, "up"))
    if stop_limit is None:
        stop_limit = round_to_tick(stop - tick_size(stop), "down")
    _require_price("stop limit", stop_limit)
    stop_limit = _require_price("stop limit", round_to_tick(stop_limit, "down"))
    if stop_limit > stop:
        raise ValueError(
            f"a protective sell cannot offer at {stop_limit:.2f} above its own "
            f"trigger at {stop:.2f}: it would rest unfilled the moment it fired")
    return stop, stop_limit


def _require_price(label: str, value: float) -> float:
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{label} {value!r} is not a price; nothing was sent")
    return value


def probe_body(bases: Mapping[str, Mapping[str, Any]], probe: Probe) -> dict[str, Any]:
    """The adapter's body, with this probe's declared delta applied and nothing else.

    A ``drop`` naming a field the payload no longer carries raises. The adapter
    is allowed to change shape; a probe that still edits a field that has gone
    is describing an order nobody sends any more, and it would silently succeed.
    """
    origin = bases[probe.base]
    body = dict(origin)
    for gone in probe.drops:
        if gone not in body:
            raise ValueError(
                f"{probe.name} drops {gone!r}, which the adapter's payload no "
                f"longer contains; this probe is describing an order shape that "
                f"does not exist")
        body.pop(gone)
    body.update(probe.sets)
    return body


@dataclass(frozen=True, slots=True)
class ProbeResult:
    probe: Probe
    sent: Mapping[str, Any]
    """The body that was previewed, kept rather than reconstructed.

    The table used to rebuild its columns from ``Probe.sets``, which meant every
    field the probe *inherited* from the adapter rendered as a dash -- so P4,
    whose entire question is that it carries no ``limit_price``, looked
    identical to the three rows that carry one. What the operator writes down in
    step 9 is what was asked, and a reconstruction is not a record of that.
    """
    outcome: str
    status_code: int | None
    """The venue's HTTP status, or ``None`` when the call never got one.

    ``None`` is not ``0``. A timeout and a 417 are different answers and the
    second one is the useful one.
    """
    detail: str
    response: Any = None


_COST_FIELDS = ("estimated_cost", "estimatedCost", "total_cost", "totalCost",
                "estimated_fee", "estimatedFee", "fee", "commission")


def _summarise(body: Any) -> str:
    """The few fields a preview is asked for, or the response, trimmed.

    A cost estimate is what a preview returns and the only part of it this
    script has a use for. Everything else is printed in full further up, so this
    is a table cell rather than a record.
    """
    if isinstance(body, Mapping):
        found = [f"{k}={body[k]}" for k in _COST_FIELDS if k in body]
        if found:
            return " ".join(found)
    text = json.dumps(body, default=str) if body is not None else ""
    return text[:96]


def run_probe(api: Any, account_id: str, body: Mapping[str, Any],
              probe: Probe) -> ProbeResult:
    """One preview. A refusal is a result and never ends the run.

    A 417 on the stop-limit is the single most likely outcome of this whole
    exercise, and it is the measurement. If it raised out of here the GTC
    question and the STOP_LOSS contradiction would go unasked, and the operator
    would have to go back to the venue to learn what one pass could have said.
    """
    sent = dict(body)
    try:
        resp = api.preview_order(account_id, [dict(sent)])
    except Exception as exc:
        return ProbeResult(probe, sent, REFUSED, None, f"{type(exc).__name__}: {exc}")
    raw = getattr(resp, "status_code", None)
    try:
        # int() OUTSIDE a try was a live trigger for the escape this function
        # exists to prevent: a venue that answers "200 OK" rather than 200
        # raises ValueError here, AFTER the preview has already been sent, and
        # the whole experiment unwinds without ever reading the book again.
        status = int(raw) if raw is not None else None
    except (TypeError, ValueError):
        status = None
    try:
        parsed = resp.json()
    except Exception as exc:
        return ProbeResult(probe, sent, REFUSED, status,
                           f"body unreadable: {type(exc).__name__}: {exc}")
    if status is not None and status != 200:
        # The venue answering "no" with a message is the most informative thing
        # it can do. `_body` refuses a non-200 for the same reason.
        return ProbeResult(probe, sent, REFUSED, status, _summarise(parsed), parsed)
    return ProbeResult(probe, sent, ACCEPTED, status, _summarise(parsed), parsed)


_ORDER_LIST_FIELDS = ("orders", "data", "items", "order_list")
"""The wrappers ``WebullBroker._order_rows`` knows, and no fifth."""

_MAX_PAGES = 50
"""More pages than this is a paging loop, or a book no hand-run preview should
be certifying; either way the read is UNKNOWN."""

_PAGING_WORDS = ("pagination", "next", "has_more", "hasmore")


def _is_order_list(body: Any) -> bool:
    """Whether a 200 body is recognisably an order list, empty or not.

    ``_order_rows`` answers ``[]`` for any mapping it does not recognise. Here
    that turned a ``{"code": "SESSION_EXPIRED"}`` on HTTP 200 into "no open
    orders" at both ends, and the script printed "this run placed nothing" on
    two reads that never returned an order list.
    """
    if isinstance(body, list):
        return all(isinstance(r, Mapping) for r in body)
    if not isinstance(body, Mapping):
        return False
    for key in _ORDER_LIST_FIELDS:
        value = body.get(key)
        if isinstance(value, list):
            return all(isinstance(r, Mapping) for r in value)
        if isinstance(value, Mapping):
            return True
    return False


def _next_page(body: Any) -> str | None:
    """The key for the next page, or ``None`` on the last one.

    The SDK documents ``pagination_key`` as coming "from the previous page
    response; not returned on the last page". Where in the response it sits has
    not been observed from this account -- every live read so far was a single
    empty page -- so it is read at the top level, and any *other* truthy
    paging-shaped field is a protocol this code cannot follow. That raises, and
    the read is UNKNOWN rather than a first page mistaken for the book.
    """
    if not isinstance(body, Mapping):
        return None
    for name, value in body.items():
        lowered = str(name).lower()
        if (name != "pagination_key" and value
                and any(word in lowered for word in _PAGING_WORDS)):
            raise ValueError(f"an unfamiliar paging field {name!r} is set")
    key = body.get("pagination_key")
    return str(key) if key else None


def _read_orders(broker: WebullBroker, label: str,
                 call: Any) -> list[Mapping[str, Any]] | None:
    """Every page of one order list, or ``None`` when any page is unreadable."""
    rows: list[Mapping[str, Any]] = []
    seen: set[str] = set()
    key: str | None = None
    try:
        for _ in range(_MAX_PAGES):
            body = broker._body(call(key))
            if not _is_order_list(body):
                shape = (sorted(map(str, body)) if isinstance(body, Mapping)
                         else type(body).__name__)
                print(f"  the {label} answered with something that is not an "
                      f"order list ({shape}): UNKNOWN, not empty")
                return None
            rows.extend(broker._order_rows(body))
            key = _next_page(body)
            if key is None:
                return rows
            if key in seen:
                print(f"  the {label} repeated a pagination key: UNKNOWN")
                return None
            seen.add(key)
    except Exception as exc:
        print(f"  the {label} could not be read: {type(exc).__name__}: {exc}")
        return None
    print(f"  the {label} ran past {_MAX_PAGES} pages: UNKNOWN")
    return None


def _fingerprint(rows: Sequence[Mapping[str, Any]]) -> tuple[str, ...]:
    out = []
    for row in rows:
        out.append("|".join((
            _text(row, ("client_order_id", "clientOrderId")) or "?",
            _text(row, _ORDER_ID_FIELDS) or "?",
            (_text(row, _STATUS_FIELDS) or "?").upper(),
            _text(row, _FILLED_QTY_FIELDS) or "?",
        )))
    return tuple(sorted(out))


def open_order_fingerprint(broker: WebullBroker,
                           account_id: str) -> tuple[str, ...] | None:
    """The venue's open orders, every page, reduced to what "unchanged" means.

    Identity and state, not the whole row: a venue is free to restamp an
    ``updated_time`` on a row nobody touched, and a fingerprint that moved for
    that would cry wolf on every run. A *new* order, or a fill on an existing
    one, moves this.

    Sorted, because a venue promises no row order.

    ``None`` is UNKNOWN and is never an empty tuple. An empty tuple is the
    positive claim that this account has no open orders.
    """
    def call(key: str | None) -> Any:
        # `_api()` inside the call, so a client that cannot be built is an
        # unreadable book rather than an exception out of the fingerprint.
        api = broker._api()
        if key is None:
            return api.list_order_open(account_id)
        return api.list_order_open(account_id, pagination_key=key)

    rows = _read_orders(broker, "open-order list", call)
    return None if rows is None else _fingerprint(rows)


def order_history_fingerprint(broker: WebullBroker,
                              account_id: str) -> tuple[str, ...] | None:
    """The order history, every page, fingerprinted like the open book.

    This is where an order that was placed and then filled, rejected or
    cancelled between the two reads shows up; the open book cannot see it.
    Called with no time window, exactly as ``reconcile`` calls it live.
    """
    def call(key: str | None) -> Any:
        api = broker._api()
        if key is None:
            return api.list_order_history(account_id)
        return api.list_order_history(account_id, pagination_key=key)

    rows = _read_orders(broker, "order history", call)
    return None if rows is None else _fingerprint(rows)


def compare_book(before: tuple[str, ...] | None,
                 after: tuple[str, ...] | None) -> str:
    if before is None or after is None:
        return BOOK_UNKNOWN
    return BOOK_UNCHANGED if before == after else BOOK_CHANGED


@dataclass(frozen=True, slots=True)
class Experiment:
    results: tuple[ProbeResult, ...]
    before: tuple[str, ...] | None
    after: tuple[str, ...] | None
    book: str
    history: str = BOOK_UNKNOWN
    """Order history, before against after. UNKNOWN withdraws "placed nothing"."""
    interrupted: str | None = None
    """What stopped the run early, or ``None`` when every probe answered."""


def run_experiment(broker: WebullBroker, account_id: str,
                   bases: Mapping[str, Mapping[str, Any]],
                   probes: Sequence[Probe]) -> Experiment:
    """Read the book, ask the five questions, read the book again.

    In that order, or not at all. Reading the open orders only afterwards would
    prove nothing: an account may have had an order resting before this started,
    and a probe that created one would look exactly the same.

    If the book cannot be read **before** the probes, none of them run. A
    preview is believed to be non-mutating and was measured as such once, but
    belief is not the standard here: an experiment whose control cannot be read
    is one whose result cannot be trusted in either direction, and not losing
    outranks making.
    """
    print("reading the venue's open orders before anything is asked ...")
    before = open_order_fingerprint(broker, account_id)
    if before is None:
        print("  refusing to probe: with no reading beforehand, an unchanged "
              "book afterwards would prove nothing. Nothing was sent.")
        return Experiment((), None, None, BOOK_UNKNOWN)
    print(f"  {len(before)} open order(s)")
    # Read, not gated on. An unreadable history leaves the open book's
    # comparison intact and withdraws only the broader "placed nothing" claim,
    # which `interpret` then says in so many words.
    history_before = order_history_fingerprint(broker, account_id)
    if history_before is not None:
        print(f"  {len(history_before)} order(s) in the history")

    api = broker._api()
    results: list[ProbeResult] = []
    current: Probe | None = None
    aborted: BaseException | None = None
    try:
        for probe in probes:
            current = probe
            body = probe_body(bases, probe)
            print(f"\n{probe.name}: {probe.question}")
            print(json.dumps(body, indent=2))
            result = run_probe(api, account_id, body, probe)
            print(f"  -> {result.outcome} "
                  f"{'HTTP ' + str(result.status_code) if result.status_code else ''} "
                  f"{result.detail}")
            results.append(result)
    except BaseException as exc:
        # Re-raised below, AFTER the verdict. Ctrl-C during a slow preview is a
        # BaseException, which run_probe deliberately does not catch.
        aborted = exc

    # ALWAYS, and this is the whole point of the block.
    #
    # Previews have already been sent by the time anything in that loop can
    # raise. Without this the second book read never happens, compare_book
    # never runs, and the operator gets a bare traceback instead of this
    # script's own verdict -- on the one question that outranks every other
    # here, which is whether the account changed. This used to be a `finally`,
    # which did read the book again and then let the exception carry the
    # reading away unprinted.
    #
    # "Unknown" is never "unchanged": a run that cannot read the book at one
    # end says so and exits non-zero, rather than reporting a clean comparison
    # it did not make.
    print("\nreading the venue's open orders and order history again ...")
    after = open_order_fingerprint(broker, account_id)
    history_after = order_history_fingerprint(broker, account_id)
    interrupted = None
    if aborted is not None:
        interrupted = (
            f"during {current.name if current is not None else 'setup'}, after "
            f"{len(results)} of {len(probes)} previews had answered: "
            f"{type(aborted).__name__}: {aborted}")
    exp = Experiment(tuple(results), before, after, compare_book(before, after),
                     compare_book(history_before, history_after), interrupted)
    if aborted is not None:
        print(f"\nTHE RUN WAS INTERRUPTED {interrupted}")
        print_verdict(exp)
        raise aborted
    return exp


def print_verdict(exp: Experiment) -> None:
    """The table and the reading, for a run that is not going to return."""
    print()
    print(render_table(exp))
    print()
    for line in interpret(exp):
        print(f"* {line}")


def _cell(body: Mapping[str, Any], key: str) -> str:
    value = body.get(key)
    return "-" if value is None else str(value)


def render_table(exp: Experiment) -> str:
    """Every probe, whichever way it came out.

    The refusals *are* the measurement. A table that printed only what succeeded
    would leave the impression that the missing rows were never asked, and step
    9 of this build is "write the measurements down" -- including whichever
    previews refused.
    """
    head = (f"{'probe':<6}{'order_type':<17}{'t.i.f.':<7}{'position_intent':<16}"
            f"{'stop':>7}{'limit':>7}  {'outcome':<9}{'http':<6}detail")
    lines = [head, "-" * len(head)]
    for r in exp.results:
        # Every column is read off the body that was actually previewed. A dash
        # means the field was absent from it, which for P4's limit price is the
        # question being asked rather than a gap in the table.
        lines.append(
            f"{r.probe.name:<6}{_cell(r.sent, 'order_type'):<17}"
            f"{_cell(r.sent, 'time_in_force'):<7}"
            f"{_cell(r.sent, 'position_intent'):<16}"
            f"{_cell(r.sent, 'stop_price'):>7}{_cell(r.sent, 'limit_price'):>7}  "
            f"{r.outcome:<9}"
            f"{(str(r.status_code) if r.status_code is not None else '-'):<6}"
            f"{r.detail}")
    lines.append("")
    lines.append("what each probe asked:")
    for r in exp.results:
        lines.append(f"  {r.probe.name}  {r.probe.question}")
    lines.append("")
    lines.append(f"open-order book across the run: {exp.book}")
    lines.append(f"order history across the run: {exp.history}")
    return "\n".join(lines)


def interpret(exp: Experiment) -> list[str]:
    """What the five answers together do and do not license.

    Written as a function rather than left to the reader because the whole point
    of the control is that P1 alone cannot be read, and a table of verdicts a
    week later is exactly where that gets forgotten.
    """
    lines: list[str] = []
    by_name = {r.probe.name: r for r in exp.results}
    baseline = by_name.get(BASELINE)

    if baseline is None or baseline.outcome != ACCEPTED:
        lines.append(
            f"{BASELINE}, the body this account accepted on 2026-09-14, did not "
            f"come back accepted: "
            f"{baseline.detail if baseline else 'it never ran'}. Nothing below "
            f"it is interpretable -- the credentials, the account or the "
            f"contract have moved, and every other refusal in this run is "
            f"explained by that before it is explained by anything else.")
    else:
        p1, p2 = by_name.get("P1"), by_name.get("P2")
        if p1 is not None and p1.outcome == ACCEPTED:
            lines.append(
                "P1 was accepted: this account previews a STOP_LOSS_LIMIT "
                "SELL_TO_CLOSE on an option. That is the venue accepting the "
                "request shape. It is not a fill, it is not a trigger "
                "semantic, and it is not permission to arm: preview_order "
                "returns a cost estimate, so whether the stop fires on the bid "
                "or on the last print is still unmeasured, and step 4 ships "
                "inert behind a flag that defaults to off.")
        elif p1 is not None and p2 is not None and p2.outcome == ACCEPTED:
            lines.append(
                "P1 was refused and the control P2 was accepted. The only "
                "difference between the two bodies is position_intent, so the "
                "order type is not the objection: the objection is the close "
                "intent -- most likely that this account has no position to "
                "close, which is a different fact from STOP_LOSS_LIMIT being "
                "unavailable. Re-run P1 while holding the contract before "
                "concluding anything.")
        elif p1 is not None:
            lines.append(
                "P1 and the control P2 were both refused while the baseline was "
                "accepted. The objection is the order type STOP_LOSS_LIMIT "
                "itself, or the stop_price field, and not the close intent. If "
                "that holds, the standing sell cannot be a stop at this venue "
                "and what remains is a resting take-profit -- worth building, "
                "but it must not be described as what was asked for.")
        if p2 is not None and p2.outcome == REFUSED and p1 is not None \
                and p1.outcome == ACCEPTED:
            lines.append(
                "P2 refused while P1 was accepted. That is the control failing "
                "rather than the experiment: it carries side=SELL with "
                "BUY_TO_OPEN, which the venue may object to on its own. It "
                "costs nothing here, because P1 already answered.")

        p3 = by_name.get("P3")
        if p3 is not None:
            lines.append(
                "P3 (GTC on a sell) was "
                + ("accepted, which contradicts the documentation that GTC is "
                   "buy-side only. Record the contradiction and settle it "
                   "empirically; do not widen the order's life on a preview."
                   if p3.outcome == ACCEPTED else
                   "refused, which is what the documentation says. A protective "
                   "sell is DAY, so a machine that dies at 10:00 is covered for "
                   "six hours and then holds the position overnight with "
                   "nothing on it."))
        p4 = by_name.get("P4")
        if p4 is not None:
            lines.append(
                "P4 (STOP_LOSS, no limit) was "
                + ("accepted, so the venue does take the order type its own "
                   "options page calls a triggered MARKET order on a page that "
                   "also says MARKET is unsupported. Accepting it is not a "
                   "reason to use it: an untriggered price is not a price the "
                   "risk engine approved."
                   if p4.outcome == ACCEPTED else
                   "refused, which settles the contradiction on that page in "
                   "favour of the sentence that says MARKET is unsupported."))

    if exp.interrupted is not None:
        lines.append(
            f"This run was INTERRUPTED {exp.interrupted}. The probe in flight "
            f"may have reached the venue; the readings below were taken after "
            f"it.")
    if exp.book == BOOK_CHANGED:
        lines.append(
            "THE OPEN-ORDER BOOK CHANGED ACROSS THIS RUN. Something rested that "
            "nobody placed, so preview_order is not what it is documented to "
            "be. Go and look at the account by hand now. Nothing else in this "
            "output matters until that is explained.")
    elif exp.book == BOOK_UNKNOWN:
        lines.append(
            "The open-order book could not be read at one end of this run, so "
            "it is UNKNOWN whether anything was placed -- which is not the same "
            "as nothing having been. Read the account by hand before treating "
            "any answer above as evidence.")
    elif exp.history == BOOK_CHANGED:
        lines.append(
            "THE ORDER HISTORY CHANGED ACROSS THIS RUN while the open orders "
            "did not: an order was placed and then filled, rejected or "
            "cancelled between the two reads. Go and look at the account's "
            "orders and positions by hand now. Nothing else in this output "
            "matters until that is explained.")
    elif exp.history == BOOK_UNKNOWN:
        lines.append(
            "The open-order book was identical before and after, so nothing "
            "this run could have created is resting. The order history could "
            "not be read at one end, so an order placed and then filled, "
            "rejected or cancelled between the reads is not ruled out: this "
            "run is not evidence that nothing was placed. Read the account's "
            "order history by hand.")
    else:
        lines.append(
            "The open orders and the order history were both identical before "
            "and after, so this run placed nothing.")
    return lines


def exit_code(exp: Experiment) -> int:
    """The book outranks the answers, because it is the part about money."""
    if exp.book == BOOK_CHANGED or exp.history == BOOK_CHANGED:
        return EXIT_BOOK_CHANGED
    if exp.book == BOOK_UNKNOWN:
        return EXIT_BOOK_UNKNOWN
    baseline = next((r for r in exp.results if r.probe.name == BASELINE), None)
    if baseline is None or baseline.outcome != ACCEPTED:
        return EXIT_BASELINE_REFUSED
    return EXIT_OK


def _default_occ() -> str:
    """A TSLA call at the nearest Friday, struck at a round number near spot.

    Only a default, and a deliberately crude one: the point of the gate is the
    request shape and the credentials, and a contract the venue does not list
    answers that just as usefully (HTTP 417, ``invalid ... strike_price,
    option_expire_date``) as one it does.
    """
    today = market_date(dt.datetime.now(dt.UTC))
    friday = today + dt.timedelta(days=(4 - today.weekday()) % 7 or 7)
    return f"TSLA{friday:%y%m%d}C00400000"


def _configured_data_dir() -> str | None:
    """The bot's data directory from the configuration, or ``None`` if unreadable."""
    try:
        return str(load_config()["data_dir"])
    except Exception as exc:
        print(f"  the configuration could not be read: {type(exc).__name__}: {exc}")
        return None


def bot_holding_the_account(data_dirs: Sequence[str | None]) -> str | None:
    """Why this run must not start, or ``None`` when no bot holds these directories.

    ``instance_lock.peek`` answers FREE, HELD or UNDETERMINED, and only FREE
    lets the run proceed: "I could not tell whether a bot is running" leads to
    the same false verdict as a bot that is, so it is refused the same way. A
    directory the configuration could not name is UNDETERMINED too.
    """
    for data_dir in dict.fromkeys(data_dirs):
        if data_dir is None:
            return "the data directory could not be determined"
        seen = instance_lock.peek(data_dir)
        if seen.state != instance_lock.FREE:
            return f"{data_dir}: {seen.describe()}"
    return None


@dataclass(frozen=True, slots=True)
class Bodies:
    bases: Mapping[str, Mapping[str, Any]]
    protective: Mapping[str, Any]
    """``_protective_payload``'s body -- what ``protect()`` would rest -- under
    the same client order id as the protect base. P1 must equal it."""


def build_bodies(broker: WebullBroker, occ: str, *, entry_limit: float,
                 stop: float, offer: float, quantity: int) -> Bodies:
    """The adapter's bodies for this run, built by the adapter and nobody else.

    ``_order_payload`` builds the two bases, so what is previewed is exactly
    what would be placed; a hand-written body here would be a parallel
    predicate and could drift from the one that trades. ``_protective_payload``
    builds the standing sell, and the stop probe is checked against it by
    :func:`drift_from_protect` -- the check whose absence let P1 preview a stop
    rounded the other way from the one ``protect()`` sends.

    The quote carries the contract and the operator's limit and nothing else:
    sizes are None because none were read, and the greeks are zero because
    they are not used to build an order. Nothing downstream sees it -- it
    exists only so ``_order_payload`` has the shape it takes in the engine.
    """
    root, expiry, right, strike = parse_occ_symbol(occ)

    def _quote(price: float) -> OptionQuote:
        return OptionQuote(
            occ_symbol=occ, root=root, expiry=expiry, right=right, strike=strike,
            bid=price, ask=price, bid_size=None, ask_size=None,
            last=price, volume=0.0, open_interest=0.0, iv=0.0,
            delta=0.0, gamma=0.0, theta=0.0, vega=0.0,
            volume_known=False, open_interest_known=False,
        )

    entry = OrderIntent(legs=[Leg(quote=_quote(entry_limit), side=Side.BUY)],
                        quantity=quantity, limit_price=entry_limit,
                        submitted_at=dt.datetime.now(dt.UTC))
    protect = OrderIntent(legs=[Leg(quote=_quote(offer), side=Side.SELL)],
                          quantity=quantity, limit_price=offer,
                          submitted_at=dt.datetime.now(dt.UTC))
    # Placeholder client order ids, 32 characters like every other one this
    # adapter sends. Deliberately *not* the sha256("protect|...") identity the
    # standing sell will use: that id names a real resting order against a real
    # position, and minting one here would put a string at the venue's preview
    # endpoint that a later reconcile could mistake for an order it placed.
    protect_coid = "protect" + "0" * 25
    bases = {
        BASE_ENTRY: broker._order_payload(entry, "preview" + "0" * 25),
        BASE_PROTECT: broker._order_payload(protect, protect_coid),
    }
    protective = broker._protective_payload(
        broker._protective_contract(occ), protect_coid, quantity, stop, offer)
    return Bodies(bases, protective)


def drift_from_protect(bases: Mapping[str, Mapping[str, Any]],
                       probes: Sequence[Probe],
                       protective: Mapping[str, Any]) -> set[str]:
    """The fields in which P1 differs from the body ``protect()`` sends.

    Empty is the only answer that lets the run proceed. P1 is the question
    "does this account accept the standing sell", and it is only that question
    while it is that body; a difference in any field -- the stop's rounding
    direction was the first -- makes it a question about an order nobody sends.
    """
    p1 = next(p for p in probes if p.name == "P1")
    body = probe_body(bases, p1)
    return {k for k in set(body) | set(protective)
            if body.get(k) != protective.get(k)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--occ", default=None, help="OCC symbol to preview")
    ap.add_argument("--limit", type=float, default=1.00,
                    help="limit price per share for the entry body (default 1.00)")
    ap.add_argument("--stop", type=float, default=None,
                    help="protective trigger (default: half the entry limit, "
                         "rounded down to a tick)")
    ap.add_argument("--stop-limit", type=float, default=None,
                    help="what the triggered order offers at (default: one tick "
                         "below the stop)")
    ap.add_argument("--quantity", type=int, default=1)
    args = ap.parse_args(argv)

    # The data directory as the bot itself would resolve it: `app.build` reads
    # the configuration BEFORE `.env`, so read it both ways and check both.
    dirs = [_configured_data_dir()]
    load_dotenv()
    dirs.append(_configured_data_dir())
    creds = webull_credentials(os.environ)
    if creds is None:
        print("WEBULL_APP_KEY_PAPER, WEBULL_APP_SECRET_PAPER and "
              "WEBULL_ACCOUNT_ID_PAPER must all be set (in the environment or "
              "in .env). Nothing was sent.")
        return EXIT_NO_CREDENTIALS

    try:
        if args.quantity < 1:
            raise ValueError(f"quantity {args.quantity} is not an order size")
        stop, offer = protective_prices(args.limit, args.stop, args.stop_limit)
        occ = args.occ or _default_occ()
        root, expiry, right, strike = parse_occ_symbol(occ)
    except (ValueError, OverflowError) as exc:
        print(f"REFUSED before anything was sent: {exc}")
        return EXIT_UNUSABLE_PRICES

    # Before any read or preview. The fingerprint covers every order on the
    # account, so a bot trading it between the two reads makes the verdict a
    # statement about the bot rather than about preview_order.
    running = bot_holding_the_account(dirs)
    if running is not None:
        print(f"REFUSED before anything was read or sent: a bot may be trading "
              f"this account ({running}). Its own orders would move the book "
              f"this run compares. Stop it first, or run this where it is not.")
        return EXIT_BOT_RUNNING

    print(f"endpoint {creds['endpoint']}  region {creds['region']}  "
          f"account <redacted>")
    print(f"contract {occ}  =  {root} {expiry} {strike:g} "
          f"{'CALL' if right == 'C' else 'PUT'}")
    print(f"entry limit {args.limit:.2f}  protective stop {stop:.2f}  "
          f"offering at {offer:.2f}  quantity {args.quantity}")

    broker = WebullBroker(**creds)
    try:
        built = build_bodies(broker, occ, entry_limit=args.limit, stop=stop,
                             offer=offer, quantity=args.quantity)
    except (ValueError, OverflowError, BrokerError) as exc:
        print(f"REFUSED before anything was sent: {exc}")
        return EXIT_UNUSABLE_PRICES
    probes = build_probes(built.protective["stop_price"])
    drift = drift_from_protect(built.bases, probes, built.protective)
    if drift:
        print(f"REFUSED before anything was sent: the stop probe P1 differs from "
              f"the body protect() sends in {sorted(drift)}. Previewing it would "
              f"measure an order nobody places.")
        return EXIT_PROBE_DRIFT

    print("\nasking the venue to preview five bodies -- nothing is placed ...")
    exp = run_experiment(broker, creds["account_id"], built.bases, probes)
    print()
    print(render_table(exp))
    print()
    for line in interpret(exp):
        print(f"* {line}")
    print("\nArming is still a separate, deliberate act, and this run is not it: "
          "export TBOT_ALLOW_WEBULL=1 in the process that starts the bot, and "
          "the standing sell needs TBOT_PROTECTIVE_ORDERS_ENABLED as well.")
    return exit_code(exp)


if __name__ == "__main__":
    sys.exit(main())
