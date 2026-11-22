"""The trade ledger: the event log the portfolio is rebuilt from.

`Portfolio`'s own docstring promises *"Account state derived from fills…
everything else is replayed, so two portfolios fed the same fills are
identical."* Nothing replayed them. `Portfolio(starting_cash=…)` was constructed
fresh on every start, no fill was ever written to disk, `Portfolio.replay` had no
caller, and the simulator's `reconcile()` returned its own in-memory dict — empty
after a process restart, and discarded by the engine anyway.

So **every restart silently reset the book to its starting cash and zero
positions.** The service log shows six real process restarts across four days
while `checkpoint.json` reported `"restarts": 0`, because the checkpoint stored a
*count* of open positions rather than the positions. For a run whose product is
the collected data, one crash erased the evidence.

This module closes that. Every fill is written as an event, and the portfolio is
replayed from those events at startup. Two properties make it safe:

**Idempotent on a natural key.** Each fill carries `"{order idempotency key}:{leg
index}"`, so a retried cycle, a duplicate submit, or a replay running twice
cannot produce a second position. This is the same discipline `storage/history.py`
already uses for chain snapshots.

**Replay is pure.** Rebuilding state re-applies fills to a `Portfolio` and does
nothing else — it submits no order and calls no model. That is a standing rule
here, and it is what makes restart recovery safe to run unconditionally at boot.

Writes never raise. A ledger failure is recorded and the cycle continues, because
a cycle that dies on a bookkeeping error is worse than one that trades with an
incomplete log — but note the asymmetry deliberately: the write is best-effort,
while the *read* at startup is authoritative.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import math
import sqlite3
from collections.abc import Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from tbot.broker.base import VENUE_UNKNOWN, Fill, PlacedOrder, booked_delta
from tbot.compute.timeto import market_date
from tbot.storage.capital import (
    CapitalEvent,
    applied_of,
    date_disagreement,
    judge,
    load_capital_events,
)
from tbot.storage.db import (
    NO_CANDIDATE,
    REJECTION_KEY,
    STAGE_ERROR,
    cycle_seconds,
    has_column,
    instant_sort_key,
    looks_like_a_raised_stage,
    note_unusable_stamp,
    stamp_order_key,
    utcnow_iso,
    write_lock,
)

log = logging.getLogger(__name__)

__all__ = [
    "PROTECTIVE_EVENT_TYPES",
    "RESIDUAL_COLUMNS",
    "TOUCH_RULE",
    "TouchSettlement",
    "account_curve",
    "backfill_fill_limits",
    "fill_residuals",
    "limit_placed_by_us",
    "load_fills",
    "next_protective_generation",
    "order_key_for",
    "protective_base_key",
    "rebuild_portfolio",
    "record_account_snapshot",
    "record_decision",
    "record_order",
    "record_protective_event",
    "record_rejection",
    "residual_of",
    "residual_summary",
    "settle_fill_touch",
]

RESIDUAL_COLUMNS: tuple[str, ...] = (
    "limit_price",
    "limit_residual",
    "touch_price",
    "touch_residual",
    "touch_asof",
    "touch_source",
    "touch_gap_s",
    "touch_lookup_at",
)
"""The columns :func:`tbot.storage.db._migrate_v8` adds to ``fill``.

Named once because four readers need the list -- the writer, the backfill, the
settlement and the API -- and four spellings of it is four places for one of
them to be forgotten. That is not hypothetical here: ``fill.venue`` was written
by ``record_order`` and not selected by ``load_fills``, so every replayed fill
came off disk claiming the simulator had executed it.
"""

TOUCH_RULE = "quoted_at"
"""The rule the stored touch was matched under, written on every row it settles.

``quoted_at``: a fill is matched to the book row whose quotes were TRUE nearest
the fill instant, ``snapshot_ts - assumed_delay_s``. The rule before it matched
on ``snapshot_ts`` itself and wrote no rule at all, so a NULL ``touch_rule``
beside a non-NULL ``touch_lookup_at`` names that superseded rule. Measured on a
copy of the live ledger: 45 of its 49 fills get a different touch under this
rule, fill 12 moving from 1.81 to 0.78.

Not one of :data:`RESIDUAL_COLUMNS` on purpose: those are v8's additive set
and the migration tests drop exactly that set to rebuild a v7 store.
"""


def _parse_occ(occ: str) -> tuple[str, dt.date, str, float]:
    """Split an OCC symbol into root, expiry, right and strike.

    The layout is fixed width from the right: 8 digits of strike in thousandths,
    one character for the right, six for the date. Parsing from the right rather
    than the left is what makes it safe for roots of differing length.
    """
    body = occ[-15:]
    root = occ[: len(occ) - 15] or "TSLA"
    expiry = dt.datetime.strptime(body[:6], "%y%m%d").date()
    right = body[6]
    strike = int(body[7:]) / 1000.0
    return root, expiry, right, strike


def _contract_id(conn: sqlite3.Connection, occ: str, underlying: str,
                 now: str) -> int | None:
    """Upsert the contract dimension row and return its id.

    The `fill` table references `option_contract`, so the dimension has to exist
    before a fill can be written. `last_seen` is refreshed on every touch, which
    makes the table double as a record of which contracts the bot has actually
    dealt in.
    """
    try:
        root, expiry, right, strike = _parse_occ(occ)
    except (ValueError, IndexError):
        log.warning("unparseable OCC symbol, fill not recorded: %s", occ)
        return None
    # Its one caller already holds the lock; taking it here too (it is
    # reentrant) keeps the invariant local rather than inherited.
    with write_lock():
        conn.execute(
            """INSERT INTO option_contract
                 (occ_symbol, underlying, expiry, strike, right, multiplier,
                  root_symbol, first_seen, last_seen)
               VALUES (?,?,?,?,?,?,?,?,?)
               ON CONFLICT(occ_symbol) DO UPDATE SET last_seen=excluded.last_seen""",
            (occ, underlying, expiry.isoformat(), strike, right, 100, root, now,
             now),
        )
        row = conn.execute(
            "SELECT contract_id FROM option_contract WHERE occ_symbol = ?",
            (occ,)
        ).fetchone()
    return int(row["contract_id"]) if row else None


# ------------------------------------------- the limit-versus-fill residual
#
# Every order this desk sends carries a limit and comes back with a fill, and
# until now nothing anywhere subtracted one from the other. Re-derived on the
# live ledger 2026-09-21 across its 32 recorded fills: 27 filled better than the
# limit that was placed, 5 filled exactly at it (fill_id 1, 2, 4, 25, 32) and
# none filled worse, for $784.00 in total. It is 27 of 32, not 32 of 32, and the
# five that landed at the limit are the reason a mean computed over "favourable
# fills" and a mean computed over "all fills" are different numbers.
#
# **The residual is not slippage, and this is the correction that matters.**
# `risk.exits.exit_limit`'s own docstring says it: *"A marketable sell fills at
# the best bid, not at the limit: on a venue the limit only decides whether the
# order executes ... this changes nothing about the money that comes back."*
# `entry.entry_limit` takes the worse -- the higher -- of the recorded and the
# corrected ask. So the limit is put deliberately *away* from the touch, and
# limit-minus-fill conflates two different things: where this code chose to put
# the limit, and what the venue actually gave us. Only the second is execution
# quality.
#
# That is why the touch is stored beside the limit. Measured on the same
# ledger, re-priced at the touch the recorded book actually shows -- ask for a
# buy, bid for a sell -- the 28 fills the book covers come to +$405.00 against
# the $729.00 those same fills show against their limits. Two populations, two
# references, two different numbers, and neither is the other.


def residual_of(quantity: int, reference: float | None,
                fill_price: float) -> float | None:
    """How much better than ``reference`` this fill was, per contract.

    The **one** definition of the sign, so the writer, the backfill, the
    settlement and every reader cannot disagree about it. Favourable is
    positive on both sides: a buy that filled *below* the reference and a sell
    that filled *above* it both come back positive, which is what makes the two
    sides summable at all.

    ``None`` when the reference is unknown, and that is the whole of rule 2
    here. An auditor named this exact defect before a line was written -- *"the
    residual column is added with a numeric default"* -- because a fill the
    venue discovered has no limit of ours at all, and `0.0` in that column
    reads as "filled exactly at the limit", which is a measurement. Five of the
    live ledger's 32 fills genuinely did fill exactly at the limit; a zero that
    means "we never placed one" is indistinguishable from them, and it drags
    every mean toward it.

    ``None`` also for ``quantity == 0``, which has no side and therefore no
    direction to be better in.
    """
    if reference is None or quantity == 0:
        return None
    return (reference - fill_price) if quantity > 0 else (fill_price - reference)


def limit_placed_by_us(order: PlacedOrder) -> float | None:
    """The limit **this desk** put on the venue, or ``None`` if there was none.

    ``PlacedOrder.intent.limit_price`` is not that number on every order, and
    reading it as though it were is the bug this function exists to stop.
    `WebullBroker._describe`, the only producer of ``discovered=True``, says so
    in its own docstring: *"What is invented on this path is the intent: the
    limit price falls back to a cent and the quantity to one, purely so the
    dataclass can be built ... Nothing may price off the intent of a discovered
    order."* The fallback is literally ``or 0.01``.

    So a discovered fill stores ``NULL``. Not the placeholder, and not the
    venue's own limit either where the row happens to carry one: the rule is
    categorical because the two cases are indistinguishable downstream, and a
    cent-priced buy would report a residual the size of the whole premium.

    A non-numeric or non-finite limit is ``None`` for the same reason -- a
    reference that cannot be subtracted is unknown, not zero.
    """
    if getattr(order, "discovered", False):
        return None
    limit = getattr(order.intent, "limit_price", None)
    try:
        value = float(limit)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


@contextmanager
def _atomic(conn: sqlite3.Connection, name: str):
    """A savepoint: everything inside commits together or rolls back together.

    A SAVEPOINT rather than ``BEGIN``, because this connection is shared and
    may already be inside a transaction -- a nested ``BEGIN`` raises, and a
    write refused for that would be a new way to lose an order. Outermost, a
    savepoint is its own transaction; nested, it rolls back only its own part.

    A failed rollback must not leave the shared connection stuck inside a
    transaction every later autocommit write would silently join, so an
    outermost savepoint that cannot be rolled back to is rolled back whole.
    """
    # Every statement under the (reentrant) lock. The one caller holds it
    # already; saying so here keeps the savepoint safe for the next one.
    outer = bool(getattr(conn, "in_transaction", False))
    with write_lock():
        conn.execute(f"SAVEPOINT {name}")
    try:
        yield
        with write_lock():
            conn.execute(f"RELEASE SAVEPOINT {name}")
    except BaseException:
        try:
            if getattr(conn, "in_transaction", False):
                with write_lock():
                    conn.execute(f"ROLLBACK TO SAVEPOINT {name}")
                    conn.execute(f"RELEASE SAVEPOINT {name}")
        except sqlite3.Error:
            if not outer and getattr(conn, "in_transaction", False):
                try:
                    with write_lock():
                        conn.execute("ROLLBACK")
                except sqlite3.Error:
                    log.exception("could not roll back a failed %s write",
                                  name)
        raise


def record_order(conn: sqlite3.Connection, order: PlacedOrder, *,
                 underlying: str = "TSLA", timing: Mapping[str, object] | None = None) -> bool:
    """Write one order and its fills. Idempotent; never raises.

    The order event and every fill go in under a single lock so a reader can
    never see fills belonging to an order that is not there yet.

    **The venue goes on both tables.** On the order because that is what was
    submitted where, and on each fill because that is what actually executed --
    and a partial filled at one venue and cancelled while another is being
    stood up must not have to be inferred from its parent. The venue's own order
    id rides on the event payload: it is the identifier a venue cancels and
    queries by, and holding it only in process memory loses it at exactly the
    restart that makes `reconcile` necessary.

    **``timing`` (PAPER-3, 21 Nov 2026) rides in the payload and never in ``occurred_at``.** The
    order's stamp column is the cycle's clock (``order.submitted_at``), because LEARN-3 pairs an entry
    order with its ``long_term`` prediction row by that stamp inside 2 s; the real send to the venue is
    7 to 17 s later. What the adapter knows about the order's real life (``sent_at``, ``terminal_at``,
    ``rested_s``, ``venue_status``, and for a cancel ``cancel_requested_at`` and ``cancel_cause``) is
    written as the payload's ``timing`` object beside ``meta``. ``None`` (the simulator, a discovered
    order, an old caller) writes no ``timing`` key: unknown is not a time. Record only: nothing reads it
    back into a decision.
    """
    now = utcnow_iso()
    try:
        # One savepoint around the event and every fill: all of it lands, or
        # none of it does, so a retry can land it whole. Autocommit alone left
        # the event committed and its fill missing when a later statement
        # failed -- `order_events=1, fill=0`, reproduced with a failing
        # trigger -- and `ON CONFLICT DO NOTHING` then kept the half.
        with write_lock(), _atomic(conn, "record_order"):
            conn.execute(
                """INSERT INTO order_events
                     (order_id, seq, event_type, payload_json, occurred_at,
                      recorded_at, idempotency_key, venue)
                   VALUES (?,?,?,?,?,?,?,?)
                   ON CONFLICT(idempotency_key) DO NOTHING""",
                (order.order_id, 0, _event_type(order),
                 json.dumps({
                     "quantity": order.intent.quantity,
                     "limit_price": order.intent.limit_price,
                     "reject_reason": order.reject_reason,
                     "venue": order.venue,
                     "venue_order_id": order.venue_order_id,
                     "meta": order.intent.meta,
                     **({"timing": dict(timing)} if timing else {}),
                 }, default=str),
                 order.submitted_at.isoformat(), now, order.idempotency_key,
                 order.venue),
            )
            limit_price = limit_placed_by_us(order)
            # The key each fill was booked under, and the quantity filed
            # beside it. `Portfolio.apply_order` books the submit path under
            # "{idempotency_key}:{leg}:{cumulative:g}" -- qualified by the
            # leg's cumulative fill quantity, so a later, larger cumulative on
            # the same leg is a different key rather than a silent collision
            # (BLIND-RUN-REST2, survivor 101) -- and this writer has to
            # compute the identical key for the identical fill, or the two
            # disagree about what "already booked" means the moment a restart
            # replays this row through `rebuild_portfolio`: the book would
            # hold the qualified key in memory, the ledger the bare one, and a
            # rebuilt portfolio applying the same order again would neither
            # recognise the old fill as booked (double-booking a re-applied
            # fill) nor let a genuinely larger cumulative through (dropping a
            # remainder) -- the two are compared as strings and must match by
            # construction, not by convention.
            #
            # **The row stores the delta, not the raw cumulative.** A venue's
            # fill carries the cumulative filled quantity for its leg
            # (`WebullBroker._fills_from_row`), so writing it as-is under a
            # cumulative-qualified key means a second row for the same order,
            # at a larger cumulative, records that whole larger number again --
            # `rebuild_portfolio` sums every row's `qty` unconditionally, so
            # 1-of-2 then 2-of-2 would replay as 3. `broker.base.booked_delta`
            # is asked the same question `Portfolio.apply_order` asks of the
            # in-memory book, here against this ledger's own already-written
            # keys for the base, so a bare pre-qualifier row (every fill on
            # record before this qualifier existed) is read as the whole
            # cumulative then known and only a genuinely new remainder is
            # written. Venue discovery already stores its delta this way and
            # says so on the order (`engine.DiscoveredBooking.fill_keys`);
            # writing its fills under the unqualified key dropped a
            # remainder's row onto the partial's and made a replay unable to
            # rebuild the book. `None` is a leg that booking did not apply
            # (nothing new to write) or that discovery did not apply, and
            # nothing is written for it.
            booked_as = getattr(order, "fill_keys", None)
            for i, fill in enumerate(order.fills):
                if booked_as is None:
                    base = f"{order.idempotency_key}:{i}"
                    cumulative = abs(fill.quantity)
                    existing = [row[0] for row in conn.execute(
                        "SELECT idempotency_key FROM fill WHERE "
                        "idempotency_key = ? OR idempotency_key LIKE ?",
                        (base, base + ":%"),
                    ).fetchall()]
                    delta_result = booked_delta(base, cumulative, existing)
                    if delta_result is None:
                        continue
                    delta, fill_key = delta_result
                    sign = 1 if fill.quantity > 0 else -1
                    write_qty = sign * delta
                else:
                    fill_key = booked_as[i] if i < len(booked_as) else None
                    if fill_key is None:
                        continue
                    write_qty = fill.quantity
                cid = _contract_id(conn, fill.occ_symbol, underlying, now)
                if cid is None:
                    continue
                conn.execute(
                    """INSERT INTO fill
                         (order_id, contract_id, qty, price, fees, spread_at_fill,
                          repriced_estimate, filled_at, idempotency_key, venue,
                          spread_estimated, limit_price, limit_residual,
                          fee_basis)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                       ON CONFLICT(idempotency_key) DO NOTHING""",
                    (order.order_id, cid, write_qty, fill.price, fill.fees,
                     fill.spread_at_fill, fill.repriced_estimate,
                     fill.filled_at.isoformat(),
                     fill_key, fill.venue,
                     # Stored so a replay cannot launder an estimate into a
                     # measurement. The column may not exist on an archived
                     # ledger opened by a script that never migrated, which is
                     # why the read side asks for it rather than assuming it.
                     int(bool(fill.spread_estimated)),
                     # What was offered, and how much better than it this fill
                     # was, written at the same instant as the fill rather than
                     # re-joined later. `None` on a venue-discovered order,
                     # where there is no limit of ours -- never 0.0. The touch
                     # is deliberately absent here: the option book for this
                     # cycle has not been written yet when this runs (the
                     # recorder is in `_record_history`, after `engine.tick`
                     # returns), so it is settled afterwards by
                     # `settle_fill_touch`.
                     limit_price, residual_of(write_qty, limit_price,
                                              fill.price),
                     # Where `fees` came from (G-VENUE-2b, schema v11):
                     # 'venue_recorded', 'modelled', or None when the producer
                     # said nothing -- the simulator never does, and its fills
                     # store NULL. Record-only: no number reads it. First write
                     # wins, like the row it sits on (ON CONFLICT above).
                     fill.fee_basis),
                )
        return True
    except sqlite3.IntegrityError as exc:
        # `UNIQUE (order_id, seq)` refuses a second row for one order filed under a SECOND key,
        # which `ON CONFLICT (idempotency_key)` above does not cover. Written twice with nothing
        # to add, that is the same fact on file already, not a failure (PAPER-1, 20 Nov 2026).
        on_file = _already_on_file(conn, order)
        if on_file is not None:
            log.info("order %s (%s) is already on file as %s under key %s; the second write, "
                     "under key %s, carries no fill and was skipped",
                     order.order_id, order.venue, _event_type(order), on_file,
                     order.idempotency_key)
            return True
        log.warning("order not recorded: %s", exc)
        return False
    except sqlite3.Error as exc:
        log.warning("order not recorded: %s", exc)
        return False


def _already_on_file(conn: sqlite3.Connection, order: PlacedOrder) -> str | None:
    """The key this order's event is already filed under, when a second write of it is the SAME
    fact and has nothing to add; ``None`` otherwise (the refusal stands). Never raises.

    The same fact means: the order carries NO fill (a fill the ledger could not file is the
    failure the caller must hear about, so an order with fills never counts), and the row already
    on file for this order id at ``seq`` 0 carries the same event word (a ledger that holds
    ``accepted`` for an order since cancelled is a stale row, and that write still fails). A read
    that cannot be made answers ``None``: unknown is not "already recorded".

    The live case (20 Nov 2026, 11:44): a buy whose cancel could not be confirmed was settled
    CANCELLED 0 of 1 a cycle later; ``reconcile`` filed it under the venue's key, then
    ``WebullBroker._recovered_answer`` handed the same order back under the engine's key.
    """
    if order.fills:
        return None
    try:
        with write_lock():
            row = conn.execute(
                "SELECT event_type, idempotency_key FROM order_events "
                "WHERE order_id = ? AND seq = 0", (order.order_id,)).fetchone()
    except sqlite3.Error:
        return None
    if row is None:
        return None
    event_type, key = (row[0], row[1]) if isinstance(row, tuple) else (
        row["event_type"], row["idempotency_key"])
    return str(key) if event_type == _event_type(order) else None


def order_key_for(conn: sqlite3.Connection, order_id: str) -> str | None:
    """The idempotency key this ledger already filed a venue order under.

    **The join that stops a discovered fill double-counting across a restart.**

    A fill the engine submits is booked under ``"{engine key}:{leg}"`` -- the
    key that names the *decision*, ``entry|2026-09-14|TSLA…|1|1.22#0``. The same
    fill discovered at the venue on a later cycle cannot reconstruct that: the
    venue knows only its client order id, which is a one-way SHA-256 digest of
    the engine key (``webull.client_order_id``), and after a restart the
    adapter's in-memory map is gone.

    What survives the restart is this ledger. ``record_order`` writes the
    venue's client order id into ``order_events.order_id`` -- that is what
    ``PlacedOrder.order_id`` is for a Webull order -- alongside the key the
    fills were filed under. So the venue's own identifier resolves back to our
    key here, the discovered fill lands on ``"{that key}:{leg}"``, and
    ``Portfolio.apply_fill`` and the ``ON CONFLICT DO NOTHING`` on
    ``fill.idempotency_key`` both refuse it as already present.

    **A protective stop's order id resolves to its base key, not its raw
    row.** DESIGN-exits-v2.md §1.2: a generation's lifecycle writes several
    ``order_events`` rows under one ``order_id`` (created, accepted, replaced
    zero or more times, then cancelled or filled), each with its own
    ``idempotency_key`` so the ratchet's history survives. ``ORDER BY seq
    LIMIT 1`` picks whichever of those happens to be recorded first for this
    id -- ordinarily ``created``, but a bot that came back up after the venue
    had already moved the order on (§1.4's UNKNOWN handling) may have only a
    later event on file. Returning that row's own ``idempotency_key`` as-is
    would book the fill under a key that names one *event*
    (``protect|…|g0:replaced:2026-09-24T14:03:00+00:00``) rather than the
    *generation* -- unique to that one row, useless for de-duplicating a fill
    discovered again next cycle. So a protective row is detected by its
    payload's ``"kind": "protective"`` and the generation's stable base key
    (:func:`protective_base_key`) is rebuilt from the payload's own ``occ``,
    ``opened_at`` and ``gen`` instead -- the same three values every event of
    that generation was written with, so it does not matter which one this
    query happened to land on. That is what lets a stop that filled while the
    process was down resolve to a **known** key here rather than falling
    through to ``engine.VENUE_FILL_KEY_PREFIX`` and being booked as if it
    were a stranger's order.

    ``None`` means this ledger has never heard of the order, which is a real
    answer: the fill is genuinely new and gets a venue-anchored key of its own.

    **Raises on a failed read**, and that asymmetry is the whole point. A clean
    miss and an unreadable ledger are opposite facts, and answering "not known"
    to both would mint a fresh key for a fill the book already holds and book
    the position twice. The caller refuses to book rather than guess.
    """
    # Under the lock: the shared connection is driven by the web threads too,
    # and a torn row here is an IndexError the caller reads as "unreadable".
    # Taking a lock raises nothing, so the raise contract above is unchanged.
    with write_lock():
        row = conn.execute(
            "SELECT idempotency_key, payload_json, venue FROM order_events "
            "WHERE order_id = ? ORDER BY seq LIMIT 1",
            (order_id,),
        ).fetchone()
    if row is None:
        return None
    if isinstance(row, tuple):
        key, payload_json, venue = row[0], row[1], row[2]
    else:
        key = row["idempotency_key"]
        payload_json = row["payload_json"]
        venue = row["venue"]
    if not key:
        return None
    key = str(key)
    try:
        data = json.loads(payload_json) if payload_json else {}
    except (TypeError, ValueError):
        data = {}
    if isinstance(data, dict) and data.get("kind") == "protective" and venue:
        try:
            opened_at = dt.datetime.fromisoformat(str(data["opened_at"]))
            base = protective_base_key(str(venue), str(data["occ"]),
                                       opened_at, int(data["gen"]))
        except (KeyError, TypeError, ValueError):
            pass
        else:
            return base
    return key


# --------------------------------------------- protective stop lifecycle (G-D)
#
# DESIGN-exits-v2.md §1.2. Every write-ahead, acceptance, ratchet, cancel and
# fill of a resting protective stop is one event here, keyed on the
# generation's own base key -- never the fill/entry namespace above, and
# never blended with it, because a protective row answers "what is resting on
# this lot" and an entry/exit row answers "what did this desk decide to buy
# or sell", and CLAUDE.md is explicit that tiers are never blended.

PROTECTIVE_EVENT_TYPES = frozenset({
    "created", "accepted", "replaced", "cancel_requested", "cancelled",
    "filled",
})
"""The protective lifecycle's own vocabulary -- a subset of the ``order_events``
CHECK list (``_EVENT_TYPES`` below), because a protective stop is never
``submitted``, ``partially_filled``, ``rejected`` or ``expired`` in this
desk's own words: the venue speaks those, but the engine's write-ahead speaks
only the six verbs §1.2 names.
"""

_PROTECTIVE_REPEATABLE = frozenset({"replaced", "cancel_requested"})
"""Event types a single generation may legitimately write more than once.

A stop ratchets many times over a lot's life, and a cancel may be re-asked
every cycle until it is confirmed (§1.5). ``created``, ``accepted``,
``cancelled`` and ``filled`` are each, by construction, a fact about a
generation that becomes true at most once.
"""


def protective_base_key(venue: str, occ_symbol: str, opened_at: dt.datetime,
                        gen: int) -> str:
    """The natural key namespace for one generation of a lot's protective stop.

    ``protect|{venue}|{occ_symbol}|{opened_at.isoformat()}|g{gen}`` -- the
    same digest *shape* as ``base.protective_client_order_id(venue, occ,
    opened_at, gen)``, deliberately not the same string. The venue's id is a
    one-way SHA-256 hash, chosen there so no order carries a price or a size
    in its identifier (§1.2); it cannot be read back into ``(venue, occ,
    opened_at, gen)`` after a restart. This string is built from exactly
    those four values instead, so it needs no lookup and no digest -- every
    ``record_protective_event`` row for this generation carries
    ``idempotency_key = "{base}:{event_type}[:{occurred_at}]"``, and a fill
    discovered on this generation's order id is booked under
    ``"{base}:{leg}"``, the same ``"{key}:{leg}"`` shape :func:`record_order`
    already uses for an entry or an exit.

    ``opened_at`` must be timezone-aware, for the same reason
    ``protective_client_order_id`` requires it: the digest -- and this string
    -- is of the *spelling* ``isoformat()`` produces, and a naive stamp that
    is later read back as Eastern would spell differently and silently name
    a second generation for the same lot.
    """
    if opened_at.tzinfo is None:
        raise ValueError(
            f"protective_base_key: opened_at must be timezone-aware, got "
            f"{opened_at!r}")
    return f"protect|{venue}|{occ_symbol}|{opened_at.isoformat()}|g{int(gen)}"


def record_protective_event(conn: sqlite3.Connection, *, venue: str,
                            occ_symbol: str, opened_at: dt.datetime,
                            gen: int, event_type: str, order_id: str,
                            occurred_at: dt.datetime,
                            stop: float | None = None,
                            limit: float | None = None,
                            qty: int | None = None,
                            high_water_mark: float | None = None) -> bool:
    """One event in a protective stop's lifecycle. Idempotent; never raises.

    **Write-ahead.** The caller writes ``event_type="created"`` under the
    client order id it is *about to* send, before ``place_order`` is called
    (§1.2). A crash between this write and the send only burns a generation
    number -- :func:`next_protective_generation` counts ``created`` rows, not
    ``accepted`` ones, so a generation the venue never got to confirm still
    counts as used and is never reissued under an id the venue may already
    hold (F3: a client order id "must be unique per account").

    **The natural key.** ``occurred_at`` is required, deliberately with no
    ``datetime.now()`` fallback inside this function: it is the caller's own
    decision instant, and *retrying the identical decision* must produce the
    identical key. For ``created``, ``accepted``, ``cancelled`` and
    ``filled`` -- each true of a generation at most once -- the key is
    ``"{base}:{event_type}"`` and a retry with a different ``occurred_at``
    still collapses, because none of those can honestly happen twice. For
    ``replaced`` and ``cancel_requested`` -- which a ratchet or a stuck
    cancel legitimately repeats -- ``occurred_at`` joins the key, so a retry
    of *this* attempt collapses onto it while the *next* ratchet, a genuinely
    new fact with its own timestamp, is not silently absorbed into the first.
    A key built from ``seq`` instead would get this backwards: ``seq`` is
    reassigned fresh on every call (see below), so a bare retry -- same
    event, same instant -- would mint a new row every time it was retried,
    which is the literal "wrote one event twice" this exists to prevent.

    **The row's own ``seq``** is ``1 + MAX(seq)`` already recorded for this
    ``order_id``, read and written under one savepoint so a concurrent
    caller on the same connection can never compute the same value twice.
    When the insert is a no-op (idempotency conflict), the computed ``seq``
    is simply unused -- ``order_events`` does not require it to be gapless,
    only unique per order id.

    **The payload** carries ``kind: "protective"`` plus ``occ``,
    ``opened_at`` and ``gen`` -- the three values :func:`order_key_for` and
    :func:`next_protective_generation` read back, so both are pure functions
    of what is on disk rather than of anything held only in process memory --
    and ``stop``, ``limit``, ``qty``, with ``high_water_mark`` added only
    when the caller passes one (a ratchet's payload; a cancel's does not need
    it). Every reader that scans ``order_events`` generically (today,
    :func:`backfill_fill_limits`) must skip a row whose ``kind`` is
    ``"protective"`` rather than trust that its own keys never collide with
    an entry order's -- the guard is on ``kind``, not on today's field names.
    """
    if event_type not in PROTECTIVE_EVENT_TYPES:
        raise ValueError(f"not a protective event type: {event_type!r}")
    if occurred_at.tzinfo is None:
        raise ValueError(
            "record_protective_event: occurred_at must be timezone-aware, "
            f"got {occurred_at!r}")
    base = protective_base_key(venue, occ_symbol, opened_at, gen)
    if event_type in _PROTECTIVE_REPEATABLE:
        idempotency_key = f"{base}:{event_type}:{occurred_at.isoformat()}"
    else:
        idempotency_key = f"{base}:{event_type}"
    payload: dict[str, object] = {
        "kind": "protective",
        "occ": occ_symbol,
        "opened_at": opened_at.isoformat(),
        "gen": int(gen),
        "stop": stop,
        "limit": limit,
        "qty": qty,
    }
    if high_water_mark is not None:
        payload["high_water_mark"] = high_water_mark
    now = utcnow_iso()
    try:
        with write_lock(), _atomic(conn, "record_protective_event"):
            row = conn.execute(
                "SELECT COALESCE(MAX(seq), -1) FROM order_events "
                "WHERE order_id = ?", (order_id,),
            ).fetchone()
            seq = int(row[0]) + 1
            conn.execute(
                """INSERT INTO order_events
                     (order_id, seq, event_type, payload_json, occurred_at,
                      recorded_at, idempotency_key, venue)
                   VALUES (?,?,?,?,?,?,?,?)
                   ON CONFLICT(idempotency_key) DO NOTHING""",
                (order_id, seq, event_type, json.dumps(payload, default=str),
                 occurred_at.isoformat(), now, idempotency_key, venue),
            )
        return True
    except sqlite3.Error as exc:
        log.warning("protective event not recorded: %s", exc)
        return False


def next_protective_generation(conn: sqlite3.Connection, venue: str,
                               occ_symbol: str,
                               opened_at: dt.datetime) -> int:
    """1 + the highest generation this ledger has write-ahead recorded for this lot.

    Counts only ``created`` rows, never ``accepted`` -- see
    :func:`record_protective_event`'s write-ahead note. A generation whose
    write landed but whose venue confirmation never came back (the process
    died between the two, or the read that would confirm it came back
    UNKNOWN) must still be treated as used: the id
    ``base.protective_client_order_id(venue, occ, opened_at, gen)`` computes
    for it is a pure function of those four values, so a restart that forgot
    the placement would recompute the exact same id and offer it to the venue
    a second time -- the collision F3 exists to prevent. Counting
    ``accepted`` rows instead would make that crash window the moment a
    generation number quietly becomes reusable, which is the mistake this
    function exists to not make.

    Reads ``order_events`` directly on every call, never a counter held in
    process memory, because the memory is exactly what a restart does not
    have.

    0 when this lot has never had a protective stop.
    """
    if opened_at.tzinfo is None:
        raise ValueError(
            "next_protective_generation: opened_at must be timezone-aware, "
            f"got {opened_at!r}")
    opened_iso = opened_at.isoformat()
    with write_lock():
        rows = conn.execute(
            "SELECT payload_json FROM order_events "
            "WHERE event_type = 'created' AND venue = ?", (venue,),
        ).fetchall()
    highest = -1
    for row in rows:
        payload = row[0] if isinstance(row, tuple) else row["payload_json"]
        try:
            data = json.loads(payload) if payload else {}
        except (TypeError, ValueError):
            continue
        if not isinstance(data, dict) or data.get("kind") != "protective":
            continue
        if (data.get("occ") != occ_symbol
                or data.get("opened_at") != opened_iso):
            continue
        try:
            gen = int(data["gen"])
        except (KeyError, TypeError, ValueError):
            continue
        highest = max(highest, gen)
    return highest + 1


_EVENT_TYPES = frozenset({
    "created", "submitted", "submission_unknown", "accepted",
    "partially_filled", "filled", "cancel_requested", "cancelled", "rejected",
    "expired", "replaced"})
"""The ``order_events.event_type`` CHECK vocabulary, word for word."""


def _event_type(order: PlacedOrder) -> str:
    """The ledger's word for the order's status -- its own word where it has one.

    Every ``OrderStatus`` value is already in the schema's CHECK list, so it is
    written as it is. This used to map by substring and fall through to
    ``'accepted'``, which filed ``submission_unknown``, ``created``,
    ``submitted`` and ``expired`` as accepted -- permanently, under ``ON
    CONFLICT DO NOTHING``. A status outside the vocabulary is not evidence the
    venue accepted anything, so it falls through to ``submission_unknown``.
    """
    status = str(getattr(order.status, "value", order.status)).lower()
    if status in _EVENT_TYPES:
        return status
    if "partial" in status:
        return "partially_filled"
    if "fill" in status:
        return "filled"
    if "reject" in status:
        return "rejected"
    if "cancel" in status:
        return "cancelled"
    log.warning("order %s has status %r, which the ledger has no word for; "
                "recorded as submission_unknown, not as accepted",
                getattr(order, "order_id", "?"), status)
    return "submission_unknown"


def record_decision(conn: sqlite3.Connection, *, decision_id: str,
                    as_of: dt.datetime, action: str, capability_level: str,
                    occ_symbol: str | None = None, qty: int | None = None,
                    limit_price: float | None = None,
                    confidence: float | None = None,
                    rationale: str = "", underlying: str = "TSLA") -> bool:
    """Record what was decided and why, whether or not it became an order.

    The refusals matter as much as the trades. A dry run's most informative
    artefact is the record of what it *would* have done and what stopped it, and
    that record has been living in a 200-deep in-memory ring that dies with the
    process — six times so far.
    """
    now = utcnow_iso()
    try:
        with write_lock():
            cid = (_contract_id(conn, occ_symbol, underlying, now)
                   if occ_symbol else None)
            conn.execute(
                """INSERT INTO decision
                     (decision_id, as_of, action, contract_id, qty, limit_price,
                      confidence, capability_level, rationale, recorded_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(decision_id) DO NOTHING""",
                (decision_id, as_of.isoformat(), action, cid, qty, limit_price,
                 confidence, capability_level, rationale, now),
            )
        return True
    except sqlite3.Error as exc:
        log.warning("decision not recorded: %s", exc)
        return False


def record_rejection(conn: sqlite3.Connection, *, as_of: dt.datetime,
                     rule_code: str, detail: str = "",
                     occ_symbol: str | None = None,
                     underlying: str = "TSLA") -> bool:
    """One rule refusal. Cheap to write and the densest signal a dry run has.

    **Idempotent on ``(as_of, rule_code, detail, contract_id)``**, which is the
    natural key this table went without while every other durable write here had
    one. Measured on the live ledger 2026-09-09: rule R15 held 102 rows for 14
    distinct refusals, because one portfolio-level verdict is emitted once per
    candidate and each emission was a new autoincrement row. Two processes
    against one ledger multiply that again and nothing would ever say so. The
    multiplicity is not recoverable information as long as the caller passes no
    contract: fifteen identical rows and one row written fifteen times are the
    same bytes. Passing ``occ_symbol`` restores per-contract granularity.

    **A crash is not a refusal.** ``NO_CANDIDATE`` is the code for "the cycle
    produced nothing", and a stage that raised was landing under it: 128 of the
    308 live ``NO_CANDIDATE`` rows were ``propose: AttributeError:
    'DashboardState' object has no attribute 'intraday'`` — a bug that ran for a
    session — sitting beside 162 considered refusals in the only durable record
    of why the bot did not trade. A parser failure must never be
    indistinguishable from a decision, so a raised stage is recorded as
    ``STAGE_ERROR`` with its detail intact. Only ``NO_CANDIDATE`` is
    reclassified: a named rule's own verdict keeps its rule code whatever it
    says, because the code is the finding there.
    """
    if rule_code == NO_CANDIDATE and looks_like_a_raised_stage(detail):
        rule_code = STAGE_ERROR
    now = utcnow_iso()
    try:
        with write_lock():
            cid = (_contract_id(conn, occ_symbol, underlying, now)
                   if occ_symbol else None)
            conn.execute(
                f"""INSERT INTO rejection (as_of, rule_code, detail, contract_id,
                                           recorded_at)
                    VALUES (?,?,?,?,?)
                    ON CONFLICT({REJECTION_KEY}) DO NOTHING""",
                (as_of.isoformat(), rule_code, detail, cid, now),
            )
        return True
    except sqlite3.Error as exc:
        log.warning("rejection not recorded: %s", exc)
        return False


def record_account_snapshot(conn: sqlite3.Connection, *, as_of: dt.datetime,
                            cash: float, equity: float, buying_power: float,
                            realized_pnl: float, unrealized_pnl: float,
                            friction_spent_today: float = 0.0) -> bool:
    """One durable reading of account state. Idempotent on ``as_of``.

    ``account_snapshot`` had a schema from the first commit and no writer: 0
    rows on the live ledger beside 3,057 chain snapshots on 2026-09-09. So the
    equity curve, the realised total and the day's friction lived only inside a
    process that has already died six times, and after a restart there was
    nothing to plot the run against — the fills can be replayed, but what the
    account was worth at 10:31 on a given morning cannot be.

    Re-recording the same instant overwrites rather than appends, so a retried
    cycle cannot put two different equities on one timestamp.
    """
    now = utcnow_iso()
    try:
        with write_lock():
            conn.execute(
                """INSERT INTO account_snapshot
                     (as_of, cash, equity, buying_power, realized_pnl,
                      unrealized_pnl, friction_spent_today, recorded_at)
                   VALUES (?,?,?,?,?,?,?,?)
                   ON CONFLICT(as_of) DO UPDATE SET
                     cash=excluded.cash, equity=excluded.equity,
                     buying_power=excluded.buying_power,
                     realized_pnl=excluded.realized_pnl,
                     unrealized_pnl=excluded.unrealized_pnl,
                     friction_spent_today=excluded.friction_spent_today,
                     recorded_at=excluded.recorded_at""",
                (as_of.isoformat(), float(cash), float(equity),
                 float(buying_power), float(realized_pnl),
                 float(unrealized_pnl), float(friction_spent_today), now),
            )
        return True
    except sqlite3.Error as exc:
        log.warning("account snapshot not recorded: %s", exc)
        return False


def account_curve(conn: sqlite3.Connection) -> tuple[int, dict | None, dict | None]:
    """Every recorded account reading, as ``(count, first, last)``.

    The reader half of :func:`record_account_snapshot`. A writer whose output
    can only be seen by opening a Python session is most of the way to a writer
    nobody reads -- the defect this table spent the whole project in -- so
    ``tbot --status`` prints the last reading and the span, and this is what it
    reads.

    **The ordering is done in Python, on purpose.** ``as_of`` is an ISO
    timestamp stored as TEXT, and this repository has been bitten three times
    by comparing those as text in SQL: ``'T'`` is 0x54 and ``' '`` is 0x20, so
    a floor written one way never matches a row written the other. It happens
    that every row here is written by one writer in one format, so an
    ``ORDER BY`` would in fact be chronological today -- and that is exactly
    the reasoning that was wrong the previous three times. Parsing the value
    costs nothing on a table this size and cannot be wrong.

    Never raises. A status print must never be the thing that fails.
    """
    try:
        # Drained under the lock, never iterated lazily across other threads.
        with write_lock():
            rows = [dict(r) for r in conn.execute(
                "SELECT as_of, cash, equity, buying_power, realized_pnl, "
                "unrealized_pnl, friction_spent_today FROM account_snapshot"
            ).fetchall()]
    except sqlite3.Error as exc:
        log.warning("could not read the account curve: %s", exc)
        return 0, None, None
    if not rows:
        return 0, None, None
    parsed = []
    for row in rows:
        try:
            parsed.append((dt.datetime.fromisoformat(row["as_of"]), row))
        except (TypeError, ValueError):
            # A row whose stamp cannot be read is reported as unorderable
            # rather than sorted to one end, where it would silently become
            # the "latest" reading.
            log.warning("account snapshot with an unreadable as_of: %r",
                        row.get("as_of"))
    if not parsed:
        return len(rows), None, None
    parsed.sort(key=lambda pair: pair[0])
    return len(rows), parsed[0][1], parsed[-1][1]


def load_fills(conn: sqlite3.Connection, *,
               strict: bool = False) -> list[tuple[str, str, Fill]]:
    """Every recorded fill, oldest first, with its order id and leg index.

    ``strict`` re-raises a failed read instead of answering ``[]``. The default
    stays lenient for the readers that only report, but ``[]`` means "no
    fills", and an unreadable ledger is not an empty one: a caller that DECIDES
    something from the answer -- today's R16 spend, which broker an unarmed
    desk gets -- asks strictly and handles the raise itself. Measured
    2026-09-22: a corrupt fill page booted a store holding six Webull fills
    onto a flat book and a ``SimulatedBroker``, with three WARNINGs as the only
    sign.

    Ordered by the INSTANT `filled_at` names, then `fill_id`, so a replay is
    deterministic even when several fills share a timestamp — which they do,
    because the engine stamps one submission time across a cycle.

    **The instant, not the spelling.** This was `ORDER BY f.filled_at`, a TEXT
    sort, which is chronological only while every stamp is written in one
    offset: `10:45:00-04:00` (14:45 UTC) sorts before `14:30:00+00:00`, so a
    sell replayed ahead of the buy it closes, the book refused it, and a
    restart booted a phantom open position and the sale's proceeds short. Every
    producer on record stamps `+00:00`, so it never fired; it needed one venue
    answering with another offset. The rows are read in `fill_id` order and
    sorted here on the parsed instant. The stored spelling is never rewritten:
    `broker.base.protective_client_order_id` hashes the spelling of a
    position's `opened_at`.

    **A stamp that names no instant never raises, at boot or anywhere.** A naive
    stamp is returned (the book then refuses it, as it always did) and placed by
    what the fill did, not by a time it does not have: an undated buy BEFORE
    every dated fill and an undated sell AFTER them (`db.instant_sort_key` says
    why, and why that cannot cost the book anything). A stamp that is not a
    timestamp at all cannot become a `Fill` and is left out, with one ERROR per
    process naming the row. `build()` is not inside any `try`.

    **The venue is read back.** `record_order` writes it, and a reader that
    dropped it left every fill coming off disk on `Fill.venue`'s default -- so a
    Webull execution replayed as a positive claim that the paper simulator had
    filled it, which is worse than no label at all. A restart is the only thing
    between a trade and that claim, and a restart happens on every deploy.

    A row whose venue is NULL, written before the column existed, reads as
    `VENUE_UNKNOWN`. Unknown provenance is not the simulator either.

    **The fee's provenance is read back the same way** (`fill.fee_basis`, v11):
    the label `WebullBroker._fills_from_row` stamped survives a restart and a
    replay, and a NULL -- a row written before the column, or a fill whose
    producer never said -- reads as `None`, never as "modelled".

    The column is *asked for* rather than assumed. An archived ledger opened by
    a script that never migrated would otherwise raise `sqlite3.Error` here, be
    caught below, and report a book of thousands of fills as a flat account --
    in silence, because a bookkeeping failure is logged and the cycle continues.
    """
    venue_col = "f.venue" if has_column(conn, "fill", "venue") else "NULL AS venue"
    est_col = ("f.spread_estimated" if has_column(conn, "fill", "spread_estimated")
               else "NULL AS spread_estimated")
    basis_col = ("f.fee_basis" if has_column(conn, "fill", "fee_basis")
                 else "NULL AS fee_basis")
    try:
        with write_lock():
            rows = conn.execute(
                f"""SELECT f.fill_id, f.order_id, f.qty, f.price, f.fees,
                          f.spread_at_fill, f.repriced_estimate, f.filled_at,
                          f.idempotency_key,
                          {venue_col}, {est_col}, {basis_col}, c.occ_symbol
                     FROM fill f
                     JOIN option_contract c ON c.contract_id = f.contract_id
                 ORDER BY f.fill_id"""
            ).fetchall()
    except sqlite3.Error as exc:
        if strict:
            raise
        log.warning("could not read the trade ledger: %s", exc)
        return []

    # Parse once, here, so a stamp that is not a timestamp is dealt with where
    # the row is still a row: it cannot become a `Fill`, and it must not raise.
    dated: list[tuple[sqlite3.Row, dt.datetime]] = []
    for r in rows:
        try:
            when = dt.datetime.fromisoformat(r["filled_at"])
        except (TypeError, ValueError):
            note_unusable_stamp("load_fills", f"fill {r['fill_id']} "
                                f"(order {r['order_id']})", r["filled_at"],
                                left_out=True)
            continue
        if when.tzinfo is None or when.utcoffset() is None:
            note_unusable_stamp("load_fills", f"fill {r['fill_id']} "
                                f"(order {r['order_id']})", r["filled_at"])
        dated.append((r, when))
    # Stable, so ties (and every stamp that names no instant) keep `fill_id`
    # order, which is what the SQL gave and what the old tie-break was.
    dated.sort(key=lambda pair: instant_sort_key(pair[1], pair[0]["qty"]))

    out: list[tuple[str, int, Fill]] = []
    for r, when in dated:
        key = r["idempotency_key"]
        out.append((
            r["order_id"], key,
            Fill(
                occ_symbol=r["occ_symbol"], quantity=int(r["qty"]),
                price=float(r["price"]), fees=float(r["fees"]),
                filled_at=when,
                spread_at_fill=r["spread_at_fill"],
                repriced_estimate=r["repriced_estimate"],
                venue=r["venue"] or VENUE_UNKNOWN,
                # NULL reads as False, and that is a proof rather than a
                # default: nothing could write an estimated spread before the
                # column existed. See `db._migrate_v5`.
                spread_estimated=bool(r["spread_estimated"]),
                # NULL stays None. A row written before v11 does not know where
                # its fee came from, and "modelled" would be a claim about it
                # made on no evidence (40 of the 88 live fills were the venue's
                # own figure). The column is asked for, like the two above.
                fee_basis=r["fee_basis"],
            ),
        ))
    return out


# ------------------------------- the cross-venue fills the replay is KNOWN to skip
#
# CP1-2. Replay refuses a fill reported by one venue against a position held at
# another (see `rebuild_portfolio`), and says so at ERROR on every boot. Three
# such fills are permanent history -- 2026-09-22's phantom simulator sells -- so
# the line fired at every boot for weeks with nothing anyone could do, and an
# alarm nobody can act on is read as wallpaper: the day a real new cross-venue
# fill lands it arrives in the same sentence. Hence a short, explicit list of
# the fills a person has looked at and accepted, and a report that keeps the two
# apart. **Reporting only**: which fills are skipped, and the book they leave,
# are decided before this list is read and never by it.

CROSS_VENUE_BASELINE_PATH = Path(__file__).with_name("cross_venue_baseline.tsv")


@dataclass(frozen=True)
class AcknowledgedFill:
    """One line of ``cross_venue_baseline.tsv``: a skipped fill someone accepted."""

    key: str                  # the ledger's natural key: `fill.idempotency_key`
    filled_on: str            # the fill's Eastern market date (ISO)
    acknowledged_on: str      # the day it was accepted (ISO)
    acknowledged_by: str      # who accepted it
    why: str                  # what it is and why skipping it is right


def load_cross_venue_baseline(path: Path | None = None) -> dict[str, AcknowledgedFill]:
    """The acknowledged cross-venue fills, by natural key. Never raises.

    The file is tab-separated, one fill per line, five fields::

        key <TAB> filled_on <TAB> acknowledged_on <TAB> acknowledged_by <TAB> why

    A line starting with ``#`` and a blank line are skipped (a key itself holds
    ``|`` and ``#``, so neither can be a field delimiter or a trailing comment).

    **A list that cannot be read acknowledges nothing**, which is more noise and
    never less: an unreadable or missing file, and every line that is not five
    non-empty tab-separated fields with two ISO dates and no stray padding, is
    skipped and named at WARNING, so each fill it would have covered stays an
    ERROR. ``build()`` is not inside any ``try``; a hand-edited file must not be
    able to stop the process, and a line that is not understood must not be
    guessed at -- and a key is matched whole, never by prefix.
    """
    path = CROSS_VENUE_BASELINE_PATH if path is None else path
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        log.warning("the cross-venue baseline %s could not be read (%s); no "
                    "skipped fill is acknowledged, so every one is reported as "
                    "NEW", path, exc)
        return {}
    out: dict[str, AcknowledgedFill] = {}
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        fields = line.split("\t")
        problem = None
        if len(fields) != 5:
            problem = f"{len(fields)} tab-separated field(s), not 5"
        elif any(not f or f != f.strip() for f in fields):
            problem = "an empty field, or one padded with whitespace"
        else:
            try:
                dt.date.fromisoformat(fields[1])
                dt.date.fromisoformat(fields[2])
            except ValueError:
                problem = "a date that is not YYYY-MM-DD"
        if problem is None and fields[0] in out:
            problem = "a key already acknowledged on an earlier line"
        if problem is not None:
            log.warning("%s line %d is not a usable acknowledgement (%s) and "
                        "was skipped: %.120r", path.name, number, problem, line)
            continue
        out[fields[0]] = AcknowledgedFill(*fields)
    return out


def _report_cross_venue_skips(refused: list[tuple[str | None, str, str]]) -> None:
    """Say what replay skipped: the known ones once at INFO, anything else ERROR.

    ``refused`` is ``(natural key, venue the fill reported, message)`` per
    skipped fill. The ERROR keeps the sentence it always had and gains the count
    of fills that are NOT on the list, and it lists only those -- so the three
    old ones are never re-listed to bury the fourth.
    """
    if not refused:
        return
    baseline = load_cross_venue_baseline()
    legacy = [r for r in refused if r[0] in baseline]
    new = [r for r in refused if r[0] not in baseline]
    if legacy:
        venues: dict[str, int] = {}
        for _key, venue, _msg in legacy:
            venues[venue] = venues.get(venue, 0) + 1
        days = sorted({baseline[k].filled_on for k, _v, _m in legacy})
        log.info(
            "replay: %d legacy cross-venue fill(s) acknowledged in %s, none "
            "absorbed into the book (%s; filled %s)", len(legacy),
            CROSS_VENUE_BASELINE_PATH.name,
            ", ".join(f"{n} reported by {v}" for v, n in venues.items()),
            days[0] if len(days) == 1 else f"{days[0]} to {days[-1]}")
    if new:
        # One line, not one per fill. A repeating wall of ERROR is how 56,669
        # warnings went unread here; the list is what is still unaccepted.
        log.error(
            "replay skipped %d cross-venue fill(s) (%d NEW, not in the "
            "acknowledged baseline %s; %d legacy acknowledged and logged at "
            "INFO); the book describes the venue holding each position and "
            "these were not absorbed into it -- reconcile by hand: %s",
            len(refused), len(new), CROSS_VENUE_BASELINE_PATH.name, len(legacy),
            " | ".join(f"{msg} [fill key {key}]" for key, _v, msg in new))


def _interleave(rows: list[tuple[str, str, Fill]],
                events: list[CapitalEvent]):
    """The fills in ledger order, each capital event placed before the first fill
    stamped at or after its instant.

    Yields ``("fill", row)`` and ``("event", event)``. ``events`` must already be
    sorted by instant and every one must carry an aware stamp (the caller passes
    only rows :func:`tbot.storage.capital.why_invalid` accepted). An event sorts
    BEFORE a fill at the same instant; events after the last fill follow it.

    Where an event falls among the fills cannot change the final cash, reserve or
    float -- all three kinds commute with fills under the sweep -- so this order is
    for determinism and for the per-day float, not for the book.
    """
    i = 0
    for row in rows:
        when = row[2].filled_at
        if when.tzinfo is not None:
            while i < len(events) and events[i].instant <= when:
                yield "event", events[i]
                i += 1
        yield "fill", row
    while i < len(events):
        yield "event", events[i]
        i += 1


def _whole_book_replay(rows: list[tuple[str, str, Fill]], starting_cash: float,
                       capital_events: list[CapitalEvent] | None = None):
    """The ledger replayed under the OLD rule: every fill counts, whatever its venue.

    A second pure replay of the same rows, used only to measure what Rule M
    excluded (the shift in cash, reserve and float equity; the simulated sells
    the old rule already refused as cross-venue). It writes nothing, calls
    nothing and is discarded.

    **It receives the same capital events as the counted book, and applies them
    unconditionally.** Without them the shifts would read as the deposit (a false
    Rule M WARNING on every boot). And unconditionally, because this book is a
    measuring instrument, not the mandate: its reserve is a different number from
    the counted book's (on the live ledger 110.03 against 175.11, because the
    14 Sep simulator loss sits before the 18 Sep peak), so a release the counted
    book legitimately made can exceed it. Refusing it here made the migration's
    own ``release-reserve 175.11`` read as a $175.11 shift in float equity, and
    letting the refusal escape would have crashed ``build()``, which no ``try``
    surrounds. The reserve may go negative here; the structural checks and the
    reserve refusal belong to the counted book alone, and ``capital_events`` is
    already the set that book accepted.

    Returns ``(portfolio, measures)``.
    """
    from tbot.risk.portfolio import Portfolio, VenueMismatch, is_positively_simulated

    # `_first_real_fill_reported=True`: this book is a measuring instrument, and
    # the mid-process ERROR ("the first real-venue fill ... they stop counting")
    # would fire on every boot, from a replay that is not live, about a
    # transition that has already happened.
    whole = Portfolio(starting_cash=starting_cash, _first_real_fill_reported=True)
    booked = trips = cross = 0
    net = 0.0
    touched: set[str] = set()
    cross_messages: list[str] = []
    cross_refused: list[tuple[str | None, str, str]] = []
    for what, item in _interleave(rows, list(capital_events or ())):
        if what == "event":
            try:
                whole.apply_capital_event(applied_of(item), enforce_reserve=False)
            except Exception:                    # a measuring instrument never raises
                log.exception("the Rule M measuring replay could not apply capital "
                              "event %s; its shifts may read it as a difference",
                              item.event_key)
            continue
        _order_id, key, fill = item
        simulated = is_positively_simulated(fill.venue)
        before = whole.positions.get(fill.occ_symbol)
        held_before = before.quantity if before is not None else 0
        realised_before = whole.realised_pnl
        try:
            done = whole.apply_fill(fill, fill_key=key)
        except VenueMismatch as exc:
            if simulated:
                cross += 1
                cross_messages.append(str(exc))
                # With the fill's natural key and the venue it reported, so the
                # boot report can tell an acknowledged fill from a new one.
                cross_refused.append((key, exc.fill_venue, str(exc)))
            continue
        if not done:
            continue
        if simulated:
            booked += 1
            net += (whole.realised_pnl - realised_before) - fill.fees
            touched.add(fill.occ_symbol)
        if whole.positions[fill.occ_symbol].quantity == 0:
            if held_before != 0 and fill.occ_symbol in touched:
                trips += 1
            touched.discard(fill.occ_symbol)
    return whole, {"booked": booked, "round_trips": trips, "net": net,
                   "cross_venue": cross, "cross_messages": cross_messages,
                   "cross_refused": cross_refused}


def rebuild_portfolio(conn: sqlite3.Connection, starting_cash: float, *,
                      fills: list[tuple[str, str, Fill]] | None = None,
                      as_of: dt.datetime | None = None,
                      capital_events: list[CapitalEvent] | None = None):
    """Replay the ledger into a fresh Portfolio.

    Pure: it applies fills and does nothing else — no order is submitted, no
    model is called. That is what makes it safe to run unconditionally at boot.

    **Capital events** (``capital_events``; docs/audit/research/capital-ledger.md)
    are the operator's deposits, withdrawals and reserve releases. They are
    merged into the fill stream by instant -- ``filled_at`` for a fill,
    ``recorded_at`` for an event, the event first at a tie -- and applied to the
    book beside the fills, so a restart rebuilds exactly the sizing base the
    running bot held. ``None`` reads the table here, leniently (an archived ledger
    with no such table replays as it always did); ``app.build`` passes the strict
    boot read, or ``[]`` when ``capital_events_enabled`` is off. A row that is
    structurally unacceptable (``storage.capital.why_invalid``) or a release larger
    than the reserve is SKIPPED, recorded in ``Portfolio.capital_refusals`` and
    named in one ERROR line -- never raised: ``build()`` is not inside any
    ``try``, and one bad row must not become a process launchd relaunches forever.
    The Rule M measuring replay is handed the events the counted book accepted
    and applies them unconditionally (see :func:`_whole_book_replay`).

    **Rule M: the mandate counts real-venue fills only** (DESIGN-webull-only-
    trades-2026-09-28 sections 2-3). On a ledger that has ever recorded a fill
    at a real venue, a fill whose venue is *positively* simulated is history:
    it is not booked here, the returned book is marked ``real_desk`` (so a live
    simulated fill is refused too, flat or not), and ``mandate_exclusion``
    records what was left out and what leaving it out did to cash, reserve and
    float equity -- also printed as one ``mandate:`` line. Nothing in the ledger
    is deleted or edited. A ledger that has never recorded a real-venue fill (a
    temporary store, a laptop) replays exactly as before and prints no line.

    **Skipped cross-venue fills are reported in two parts** (CP1-2). A fill
    reported by one venue against a position held at another is skipped, never
    absorbed. Those a person has acknowledged in ``cross_venue_baseline.tsv`` are
    named once at INFO; any other is still the one ERROR, with a count of how
    many are NEW. The list decides what is SAID and never what is skipped or
    booked: the book is identical with it present, absent or unreadable.

    A pure function of the rows: no environment, no clock (``as_of`` is a
    label, excluded from equality), so an armed and an unarmed restart rebuild
    the same book.

    ``fills`` is the ledger already read, so a caller that has to know whether
    the read succeeded (``app.build``) replays the very rows it judged rather
    than a second read that may disagree with the first. ``None`` reads here,
    leniently, exactly as before.

    Fill keys are the same `"{order}:{leg}:{quantity:g}"` the live path uses
    (`Portfolio.apply_order`), so replaying a ledger that already contains a
    fill the portfolio has seen is a no-op rather than a double count. This
    depends on `record_order` writing that exact shape for every ordinary
    order, not only for a venue-discovered one -- see the comment there.
    """
    from tbot.risk.portfolio import (
        CapitalEventRefused,
        MandateExclusion,
        Portfolio,
        VenueMismatch,
        is_positively_simulated,
        real_venues_named,
        signed_usd,
    )

    rows = list(load_fills(conn) if fills is None else fills)
    events_in = list(load_capital_events(conn) if (capital_events is None
                                                   and conn is not None)
                     else (capital_events or ()))
    judged = judge(events_in)
    capital_refused: dict[str, str] = {ev.event_key: why for ev, why in judged.refused}
    capital_applied = 0
    # A fact about the WHOLE ledger, asked once, before anything is booked, and
    # never from open positions (a real desk that has gone flat is still one).
    real_desk = bool(real_venues_named(f.venue for _o, _k, f in rows))
    pf = Portfolio(starting_cash=starting_cash, real_desk=real_desk)
    applied = 0
    # (natural key, venue the fill reported, message) per skipped fill. The key
    # and venue are carried so the boot report can tell a fill someone has
    # acknowledged from a new one (`_report_cross_venue_skips`); they change
    # nothing about which fills are skipped.
    refused: list[tuple[str | None, str, str]] = []
    excluded = 0
    excluded_lots: set[str] = set()      # contracts a simulated buy was left out of
    without_counted_lot = 0
    for what, item in _interleave(rows, list(judged.usable)):
        if what == "event":
            # The operator's act, in its place among the fills. A release larger
            # than the reserve is skipped and named, never raised (see the
            # docstring): `build()` has no `try` around this.
            try:
                if pf.apply_capital_event(applied_of(item)):
                    capital_applied += 1
            except CapitalEventRefused as exc:
                capital_refused[item.event_key] = str(exc)
            continue
        _order_id, key, fill = item
        if real_desk and is_positively_simulated(fill.venue):
            # Rule M: history, not the mandate. Recorded (the row stays in the
            # ledger, untouched), counted for the boot line, and never booked.
            excluded += 1
            if fill.quantity > 0:
                excluded_lots.add(fill.occ_symbol)
            continue
        if (real_desk and fill.quantity < 0 and fill.occ_symbol in excluded_lots
                and not pf.has_fill(key)):
            held = pf.positions.get(fill.occ_symbol)
            if held is None or held.quantity == 0:
                # A counted real fill whose lot was a simulated buy. The book
                # refuses it below as "a sell with no position" -- correct, since
                # booking the proceeds alone would record an uncovered short --
                # but that generic error never said WHY. Name it.
                without_counted_lot += 1
        # The stored key itself, which is already
        # "{idempotency_key}:{leg}:{quantity:g}" -- or, for a venue-discovered
        # delta, "{base}:{leg}:{cumulative}", the
        # key the live book used (`engine.DiscoveredBooking`).
        # Rebuilding it from the order id would reintroduce the per-process
        # counter the live path no longer uses, and the two sides would then
        # disagree about what has already been applied.
        #
        # **A cross-venue fill is recorded and skipped, never raised.**
        # `apply_fill` raises so a LIVE stage stops rather than booking a fill
        # from a venue that does not hold the position. Boot is not a live
        # stage. The ledger permanently contains 2026-09-22's three phantom
        # sells -- a recorded fill cannot be un-recorded -- and this replays
        # every fill ever written, so letting the raise escape turns one
        # historical contradiction into a process that cannot start: a
        # traceback out of `build()`, which is not inside any `try`, relaunched
        # by launchd every ThrottleInterval seconds, forever, with the very
        # positions the guard protects left unmanaged. Strictly worse than the
        # defect it guards.
        #
        # Skipping is also the same answer the guard gives live: the book keeps
        # describing the venue that holds the position and the foreign fill is
        # not absorbed into it. Replaying 2026-09-22 this way reconstructs the
        # contracts Webull is still holding, not the flat book the simulator
        # invented. Replay stays pure, and the stage has a degraded mode.
        try:
            if pf.apply_fill(fill, fill_key=key):
                applied += 1
        except VenueMismatch as exc:
            refused.append((key, exc.fill_venue, str(exc)))
    measured = None
    if real_desk:
        accepted = {c.event_key for c in pf.book.capital}
        whole, measured = _whole_book_replay(
            rows, starting_cash,
            [ev for ev in judged.usable if ev.event_key in accepted])
        # The simulated sells the OLD rule already refused as cross-venue keep
        # the words "cross-venue" in the boot record, and the one ERROR below.
        refused = measured["cross_refused"] + refused
        def cents(x: float) -> float:
            return round(float(x), 2) + 0.0          # never -0.0

        pf.mandate_exclusion = MandateExclusion(
            real_desk=True,
            fills=excluded,
            fills_booked_by_whole_book=measured["booked"],
            round_trips=measured["round_trips"],
            net=cents(measured["net"]),
            cross_venue_sells=measured["cross_venue"],
            real_fills_without_counted_lot=without_counted_lot,
            shift_cash=cents(pf.cash - whole.cash),
            shift_reserve=cents(pf.reserve - whole.reserve),
            shift_float_equity=cents(pf.float_equity(None)
                                     - whole.float_equity(None)),
            as_of=as_of or dt.datetime.now(dt.UTC),
        )
    else:
        pf.mandate_exclusion = MandateExclusion(
            real_desk=False, as_of=as_of or dt.datetime.now(dt.UTC))
    pf.capital_refusals = capital_refused
    if applied:
        log.info("replayed %d fills from the ledger: cash $%.2f, %d open",
                 applied, pf.cash, len(pf.open_positions))
    if capital_applied:
        log.info("replayed %d capital event(s): float $%.2f, reserve $%.2f, "
                 "cash $%.2f", capital_applied, pf.float_amount, pf.reserve, pf.cash)
    drifted = [w for w in (date_disagreement(ev) for ev in judged.usable) if w]
    if drifted:
        log.warning("%d capital event(s) carry an effective_date the exchange "
                    "calendar does not give; the calendar's date is used and the "
                    "cash is applied either way: %s", len(drifted), " | ".join(drifted))
    if capital_refused:
        # One line, not one per row: this is history that prints on every boot.
        log.error(
            "replay skipped %d capital event(s) -- the book is the book without "
            "them, so the sizing base may be wrong by their amount until the row "
            "is repaired: %s", len(capital_refused),
            " | ".join(f"{key}: {why}" for key, why in sorted(capital_refused.items())))
    if measured is not None:
        ex = pf.mandate_exclusion
        trips = ex.round_trips
        line = (
            f"mandate: counting real-venue fills only; {ex.fills} simulated "
            f"fill(s) recorded and not counted "
            f"({ex.fills_booked_by_whole_book} in {trips} round "
            f"trip{'' if trips == 1 else 's'}, net {signed_usd(ex.net)}; "
            f"{ex.cross_venue_sells} cross-venue sell(s) already refused; "
            f"{ex.real_fills_without_counted_lot} counted fill(s) with no "
            f"counted lot); vs counting them: cash {signed_usd(ex.shift_cash)}, "
            f"reserve {signed_usd(ex.shift_reserve)}, float equity "
            f"{signed_usd(ex.shift_float_equity)}")
        # INFO when the sizing basis did not move, WARNING when it did: a float
        # change is reported with its dollar amount, never silent.
        log.log(logging.INFO if ex.shift_float_equity == 0.0 else logging.WARNING,
                "%s", line)
    # One INFO line for the fills a person has acknowledged and one ERROR line,
    # naming how many are NEW, for any that are not. This is permanent history:
    # it prints on every boot for the life of the ledger, and a repeating wall
    # of ERROR is how 56,669 warnings went unread here (CP1-2).
    try:
        _report_cross_venue_skips(refused)
    except Exception:                    # a report must never be what stops a boot
        log.warning("the cross-venue skip report failed; reporting every "
                    "skipped fill as NEW", exc_info=True)
        if refused:
            log.error(
                "replay skipped %d cross-venue fill(s) (%d NEW, not in the "
                "acknowledged baseline; the list could not be applied); the "
                "book describes the venue holding each position and these "
                "were not absorbed into it -- reconcile by hand: %s",
                len(refused), len(refused),
                " | ".join(f"{msg} [fill key {key}]" for key, _v, msg in refused))
    return pf


# --------------------------------------------- filling in what was recorded
# before the columns existed, and what the book can still be asked about


def _residual_columns_present(conn: sqlite3.Connection) -> bool:
    """Whether this ledger has been migrated to v8. Asked, never assumed.

    Every function below is reached from a boot path and from a web request,
    and both of those are pointed at archived ledgers by real scripts. A
    missing column raises ``sqlite3.Error``, which the guards here turn into
    "nothing to report" -- so the question is asked once, out loud, instead of
    being inferred from a swallowed exception.
    """
    return all(has_column(conn, "fill", c) for c in RESIDUAL_COLUMNS)


def backfill_fill_limits(conn: sqlite3.Connection) -> int:
    """Give every already-recorded fill the limit its order was placed at.

    The live ledger held 32 real fills when this column was added and every one
    of them has a matching ``order_events`` row carrying the limit in its
    payload, so the number is *recovered*, never invented: this reads what the
    submit path already wrote down and joins it on ``fill.order_id``, which is
    the same string ``record_order`` put on both tables in the same
    transaction.

    **Idempotent, and by construction rather than by a flag.** It is a pure
    function of ``order_events``: run it twice, or on every start for the life
    of the store, and the second pass writes the value the first one did. It
    touches only rows whose ``limit_price`` is still NULL and only where the
    join actually yields a number, so a value already written -- by
    :func:`record_order` at fill time, or by an earlier pass -- is never
    overwritten, and a row that genuinely has no limit is never given one.

    **A reconciled order is left NULL.** ``record_order`` writes the intent's
    ``meta`` into the payload, and ``WebullBroker._describe`` stamps
    ``reconciled: True`` on exactly the orders it marks ``discovered`` -- the
    ones whose limit is the ``or 0.01`` placeholder. That marker is what
    survives into the ledger, so it is what this reads. Backfilling those from
    the payload would write the placeholder into the record permanently, which
    is what `_migrate_v6` refused to do for ``oi_asof`` and for the same
    reason.

    Returns the number of rows given a limit. Never raises: a ledger that
    cannot be read is reported as zero rows filled and the caller goes on.
    """
    if not _residual_columns_present(conn):
        return 0
    try:
        with write_lock():
            events = conn.execute(
                "SELECT order_id, payload_json FROM order_events ORDER BY event_id"
            ).fetchall()
            pending = conn.execute(
                "SELECT fill_id, order_id, qty, price FROM fill "
                "WHERE limit_price IS NULL"
            ).fetchall()
    except sqlite3.Error as exc:
        log.warning("could not read the ledger to backfill fill limits: %s", exc)
        return 0

    # Newest event per order wins, exactly as `roundtrips.order_details` reads
    # it: an order that was accepted and later filled has two rows and the
    # later one describes what happened.
    offered: dict[str, float | None] = {}
    for row in events:
        if len(row) != 2:
            log.warning("order_events row has %d columns, expected 2; skipped",
                        len(row))
            continue
        order_id, payload = row[0], row[1]
        try:
            data = json.loads(payload) or {}
        except (TypeError, ValueError):
            data = {}
        if not isinstance(data, dict):
            data = {}
        # G-D reader audit (DESIGN-exits-v2.md §1.2): a protective stop's row
        # is never an entry order and its "limit" is not "the limit an entry
        # was placed at" -- it is where the resting sell was set, which is a
        # different number for a different reason. The guard is on `kind`,
        # not on the two payloads happening to use different field names
        # today: `data.get("limit_price")` would return `None` for a
        # protective row as things are spelled now, but a reader that relies
        # on that is one field rename away from reading a stop's resting
        # price as if it were what this desk offered on an entry.
        if data.get("kind") == "protective":
            continue
        meta = data.get("meta")
        if isinstance(meta, dict) and meta.get("reconciled"):
            offered[order_id] = None
            continue
        try:
            value = float(data.get("limit_price"))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            offered[order_id] = None
            continue
        offered[order_id] = value if math.isfinite(value) else None

    updates = []
    for row in pending:
        limit = offered.get(row["order_id"])
        if limit is None:
            continue
        qty = int(row["qty"])
        updates.append((limit, residual_of(qty, limit, float(row["price"])),
                        int(row["fill_id"])))
    if not updates:
        return 0
    try:
        with write_lock():
            conn.executemany(
                "UPDATE fill SET limit_price = ?, limit_residual = ? "
                "WHERE fill_id = ? AND limit_price IS NULL", updates)
    except sqlite3.Error as exc:
        log.warning("could not backfill fill limits: %s", exc)
        return 0
    log.info("recovered the placed limit for %d recorded fills from the order "
             "events they were submitted under", len(updates))
    return len(updates)


TOUCH_GAP_CYCLES = 2.0
"""How far a book snapshot may sit from a fill and still be its touch.

Not a literal in seconds, for the reason ``DEFAULT_CYCLE_S`` is not one: the
option book is written once per cycle by ``OptionBookRecorder``, so "how close
can the nearest snapshot be" is a function of the cadence and of nothing else,
and a ``120`` typed here would go on meaning two cycles only while the cadence
stayed at sixty seconds. ``cycle_seconds()`` is what the loop actually
declared.

Two rather than one because the recorder runs *after* ``engine.tick`` returns,
so the snapshot nearest a fill may be the previous cycle's on one side and this
cycle's on the other. Measured on the live ledger's 28 covered fills the gaps
run 1 to 49 seconds, comfortably inside one cycle; the second is headroom for a
cycle that overran, and the gap itself is stored so no reader has to trust this
constant.
"""


@dataclass(frozen=True, slots=True)
class TouchSettlement:
    """What one pass of :func:`settle_fill_touch` actually did."""

    looked_up: int = 0
    resolved: int = 0
    uncovered: int = 0
    still_pending: int = 0
    reason: str = ""
    restated: int = 0
    """Of ``looked_up``, the fills that already carried an answer taken under
    a superseded :data:`TOUCH_RULE` and were asked again. A published figure
    that moves is said, never moved in silence."""

    def describe(self) -> str:
        if self.reason:
            return self.reason
        out = (f"asked the recorded book about {self.looked_up} fills: "
               f"{self.resolved} matched a snapshot, {self.uncovered} are not "
               f"covered by it, {self.still_pending} left for the next start")
        if self.restated:
            out += (f"; {self.restated} of them restated, having been settled "
                    f"under a superseded rule before {TOUCH_RULE!r}")
        return out


def _book_dir_for_ledger(conn: sqlite3.Connection) -> str | None:
    """The recorded option book belonging to **this** ledger, or ``None``.

    Not a guess at a sibling directory. ``load_config`` derives both
    ``sqlite_path`` and ``parquet_dir`` from the same ``data_dir``, so the two
    are tied together by asking the connection which file it is actually on
    (``PRAGMA database_list``) and comparing that with the ledger configuration
    names. They match: this is that store, and that is its book. They do not:
    this is a test database, an archived ledger, or a copy taken for analysis,
    and reading a *different* store's book into it would mix two sources inside
    one row -- which rule 2 forbids outright.

    ``None`` is therefore a real answer rather than a failure, and every caller
    treats it as "the touch stays unknown".
    """
    try:
        with write_lock():
            rows = conn.execute("PRAGMA database_list").fetchall()
    except sqlite3.Error:
        return None
    main = ""
    for row in rows:
        # Indexed by position for the reason `has_column` is: this is called on
        # connections opened elsewhere, and a plain tuple row raises TypeError
        # on a string subscript -- which is not a `sqlite3.Error` and so would
        # not be caught above.
        if len(row) > 2 and row[1] == "main":
            main = str(row[2] or "")
    if not main:
        # ":memory:" and a temporary database both answer with an empty file.
        return None
    from tbot.config import load_config

    cfg = load_config()
    try:
        if Path(main).resolve() != Path(str(cfg.get("sqlite_path") or "")).resolve():
            return None
    except (OSError, RuntimeError, ValueError):
        return None
    return str(cfg.get("parquet_dir") or "") or None


def settle_fill_touch(conn: sqlite3.Connection, *,
                      parquet_dir: str | Path | None = None,
                      now: dt.datetime | None = None,
                      max_gap_s: float | None = None) -> TouchSettlement:
    """Stamp each fill with the touch the recorded book shows at that instant.

    The touch is the price a marketable order of that side actually reaches:
    the **ask** for a buy, the **bid** for a sell. It is the reference that
    answers *what did the venue give us*, which is the question
    limit-minus-fill does not answer. ``exits.exit_limit`` puts a sell limit at
    the worse of the printed and the corrected bid and ``entry.entry_limit``
    takes the higher of the recorded and the corrected ask, so both limits sit
    away from the touch **on purpose**; storing both references is the only way
    the two can be told apart afterwards.

    **Why this is not done in :func:`record_order`.** The book for the cycle a
    fill happens in has not been written when the fill is recorded:
    ``OptionBookRecorder.record`` is called from ``Application._record_history``,
    which runs after ``engine.tick`` has returned. Asking at fill time would
    read the previous cycle's snapshot and call it the touch.

    **Its cadence is the restart.** ``db.migrate`` calls this and ``migrate``
    runs once per start, so a fill settles on the first start after the session
    that produced it. That is stated rather than hidden: the API reports how
    many fills have not been asked about, so a book that has not caught up
    reads as *unasked* rather than as *uncovered*.

    **Asked once, ever.** ``touch_lookup_at`` records that the book *was
    asked*, which is a different fact from ``touch_price``, which records what
    it said. Without the first, the fills the book will never cover -- the four
    live ones from 2026-09-14 and 2026-09-15, before the recorder existed --
    would be rescanned on every start for the life of the store, and, worse,
    "we asked and there is nothing" would be indistinguishable from "we have
    not asked yet". A fill from *today* whose day's book holds no snapshot past
    it is deliberately left unasked, so a restart seconds after a fill cannot
    freeze in a worse answer than tomorrow's would be.

    **Matched on when the quote was true, not when it arrived.** A row's quotes
    stood at ``snapshot_ts - assumed_delay_s``; ``touch_gap_s`` is measured
    from that instant, and ``touch_asof`` still names the row's ``snapshot_ts``
    so the row can be found again. A book any of whose files could not be read
    leaves that day's fills unasked rather than stamping them uncovered.

    **Asked once per rule, and the rule is on the row.** ``touch_rule`` names
    the rule each answer was taken under. When the rule changed to
    ``quoted_at`` every live fill had already been asked under the old one, and
    selecting only ``touch_lookup_at IS NULL`` would have kept 42 old-rule
    touches beside every new one in a single total for ever. So a fill whose
    rule is not :data:`TOUCH_RULE` is asked once more, the count is returned as
    ``restated``, and the current rule's answers are never asked again.

    Never raises. Returns what it did.
    """
    if not _residual_columns_present(conn):
        return TouchSettlement(reason="this ledger has no residual columns")
    if not has_column(conn, "fill", "touch_rule"):
        return TouchSettlement(
            reason="this ledger has no touch_rule column, so no touch can be "
                   "recorded with the rule it was matched under")
    root = parquet_dir if parquet_dir is not None else _book_dir_for_ledger(conn)
    if not root or not Path(root).exists():
        return TouchSettlement(
            reason="no recorded option book belongs to this ledger, so every "
                   "touch stays unknown")
    gap_ceiling = (float(max_gap_s) if max_gap_s is not None
                   else TOUCH_GAP_CYCLES * cycle_seconds())
    now = now or dt.datetime.now(dt.UTC)
    today = market_date(now)

    try:
        with write_lock():
            rows = conn.execute(
                """SELECT f.fill_id, f.qty, f.price, f.filled_at, c.occ_symbol,
                          f.touch_lookup_at
                     FROM fill f
                     JOIN option_contract c ON c.contract_id = f.contract_id
                    WHERE f.touch_lookup_at IS NULL OR f.touch_rule IS NOT ?""",
                (TOUCH_RULE,)
            ).fetchall()
    except sqlite3.Error as exc:
        log.warning("could not read the fills awaiting a touch: %s", exc)
        return TouchSettlement(reason=f"the ledger could not be read: {exc}")
    if not rows:
        return TouchSettlement(
            reason="every recorded fill has already been asked about")

    pending: list[tuple[int, int, float, dt.datetime, str, dt.date]] = []
    superseded = {int(row["fill_id"]) for row in rows
                  if row["touch_lookup_at"] is not None}
    for row in rows:
        try:
            stamp = dt.datetime.fromisoformat(row["filled_at"])
        except (TypeError, ValueError):
            log.warning("fill %s has an unreadable filled_at; the book cannot "
                        "be asked about it", row["fill_id"])
            continue
        if stamp.tzinfo is None:
            # A naive stamp is an error, not a default to UTC. It belongs to no
            # session, so no snapshot can be said to cover it.
            log.warning("fill %s carries a naive filled_at; skipped",
                        row["fill_id"])
            continue
        pending.append((int(row["fill_id"]), int(row["qty"]), float(row["price"]),
                        stamp, str(row["occ_symbol"]), market_date(stamp)))
    if not pending:
        return TouchSettlement(reason="no fill carries a usable fill instant")

    import pandas as pd

    from tbot.storage.option_book import load_option_book

    updates: list[tuple] = []
    left = 0
    stamped_now = utcnow_iso()
    for day in sorted({p[5] for p in pending}):
        try:
            book = load_option_book(root, start=day, end=day,
                                    columns=["occ_symbol", "bid", "ask",
                                             "snapshot_ts", "source",
                                             "assumed_delay_s"])
            skipped = list(book.attrs.get("skipped_files") or [])
            if skipped:
                # `load_option_book` skips an unreadable file rather than
                # raising, so without this the `except` below never fired and
                # a corrupt day was stamped "asked, not covered" for ever.
                raise OSError(f"{len(skipped)} unreadable file(s), first "
                              f"{skipped[0]}")
        except Exception as exc:
            # A book that cannot be read is a book that says nothing. It must
            # not take the boot down, and it must not be recorded as "asked".
            log.warning("the recorded book for %s could not be read (%s: %s); "
                        "those fills stay unasked", day, type(exc).__name__, exc)
            left += sum(1 for p in pending if p[5] == day)
            continue
        if len(book):
            # When the quotes on a row were TRUE, which for a delayed source
            # is not `snapshot_ts`: Nasdaq stamps the ingest and Cboe its file
            # header, and both declare `assumed_delay_s = 900`. Matching on
            # `snapshot_ts` served a quote fifteen minutes older than the fill
            # as its touch, with `touch_gap_s` in seconds. NULL is not "zero
            # delay by default": the schema writes NULL exactly when the age
            # was MEASURED, so `snapshot_ts` is then the true instant.
            delay = pd.to_timedelta(
                pd.to_numeric(book["assumed_delay_s"], errors="coerce")
                .fillna(0.0).clip(lower=0.0), unit="s")
            book = book.assign(quoted_at=book["snapshot_ts"] - delay)
        for fill_id, qty, price, stamp, occ, market_day in pending:
            if market_day != day:
                continue
            same = book[book["occ_symbol"] == occ] if len(book) else book
            moment = pd.Timestamp(stamp)
            after = bool(len(same)) and bool((same["quoted_at"] > moment).any())
            if day >= today and not after:
                # Today's session, and the book has recorded nothing past this
                # fill yet. Asking now would freeze in a snapshot from before
                # the fill while a nearer one is a cycle away.
                left += 1
                continue
            touch = residual = asof = source = signed_gap = None
            if len(same):
                delta = same["quoted_at"] - moment
                nearest = same.loc[delta.abs().idxmin()]
                seconds = (nearest["quoted_at"] - moment).total_seconds()
                if abs(seconds) <= gap_ceiling:
                    side = nearest["ask"] if qty > 0 else nearest["bid"]
                    try:
                        value = float(side)
                    except (TypeError, ValueError):
                        value = float("nan")
                    if math.isfinite(value) and value > 0:
                        # A one-sided or zero quote is not a touch, it is the
                        # absence of one -- and `0.0` there would make a fill
                        # look like it handed over the whole premium.
                        touch = value
                        residual = residual_of(qty, value, price)
                        asof = nearest["snapshot_ts"].to_pydatetime().isoformat()
                        source = str(nearest["source"] or "") or None
                        signed_gap = float(seconds)
            updates.append((touch, residual, asof, source, signed_gap,
                            stamped_now, TOUCH_RULE, fill_id, TOUCH_RULE))

    if not updates:
        return TouchSettlement(still_pending=left,
                               reason="no fill could be asked about yet")
    try:
        with write_lock():
            conn.executemany(
                """UPDATE fill
                      SET touch_price = ?, touch_residual = ?, touch_asof = ?,
                          touch_source = ?, touch_gap_s = ?, touch_lookup_at = ?,
                          touch_rule = ?
                    WHERE fill_id = ?
                      AND (touch_lookup_at IS NULL OR touch_rule IS NOT ?)""",
                updates)
    except sqlite3.Error as exc:
        log.warning("could not record the touch on %d fills: %s",
                    len(updates), exc)
        return TouchSettlement(reason=f"the touch could not be written: {exc}")
    resolved = sum(1 for u in updates if u[0] is not None)
    out = TouchSettlement(looked_up=len(updates), resolved=resolved,
                          uncovered=len(updates) - resolved, still_pending=left,
                          restated=sum(1 for u in updates
                                       if u[7] in superseded))
    log.info("fill touch: %s", out.describe())
    return out


# ------------------------------------------------------ reading it back out


def fill_residuals(conn: sqlite3.Connection) -> list[dict]:
    """Every recorded fill with both references it can be measured against.

    The read half of everything above, and the only one. ``limit_residual`` and
    ``touch_residual`` are read as stored rather than recomputed here, because
    two implementations of one subtraction is two answers -- and they are
    written by :func:`residual_of` and by nothing else, which is what makes
    reading them safe.

    Oldest first, on the INSTANT ``filled_at`` names then ``fill_id``, matching
    :func:`load_fills` so the two orderings cannot drift. ``filled_at`` is still
    returned exactly as stored.

    Every residual column is *asked for*. An archived ledger opened by a script
    that never migrated is a real case, and this reader is reached from a web
    request: selecting a column that is not there would 500 the venue panel.
    """
    if not _residual_columns_present(conn):
        return []
    # Asked for like every other column: a ledger migrated before it existed
    # holds no rule, and every touch on it is then one the current rule has
    # not produced.
    rule_col = ("f.touch_rule" if has_column(conn, "fill", "touch_rule")
                else "NULL AS touch_rule")
    basis_col = ("f.fee_basis" if has_column(conn, "fill", "fee_basis")
                 else "NULL AS fee_basis")
    try:
        with write_lock():
            rows = conn.execute(
                f"""SELECT f.fill_id, f.order_id, f.qty, f.price, f.fees,
                          f.filled_at, f.idempotency_key, f.venue,
                          f.limit_price, f.limit_residual, f.touch_price,
                          f.touch_residual, f.touch_asof, f.touch_source,
                          f.touch_gap_s, f.touch_lookup_at, {rule_col},
                          {basis_col}, c.occ_symbol
                     FROM fill f
                     JOIN option_contract c ON c.contract_id = f.contract_id
                 ORDER BY f.fill_id"""
            ).fetchall()
    except sqlite3.Error as exc:
        log.warning("could not read the fill residuals: %s", exc)
        return []

    # The instant, not the spelling -- see `load_fills`. Stable over `fill_id`.
    rows = sorted(rows, key=lambda r: stamp_order_key(
        "fill_residuals", f"fill {r['fill_id']} (order {r['order_id']})",
        r["filled_at"], r["qty"]))
    out = []
    for r in rows:
        qty = int(r["qty"])
        # A touch taken under a superseded rule is a different measurement,
        # and tiers are never blended: it reads as not yet asked under the rule
        # in force until the next start re-asks it, rather than being summed
        # into `/api/webull`'s total beside the current rule's answers.
        current = r["touch_rule"] == TOUCH_RULE
        out.append({
            "fill_id": int(r["fill_id"]),
            "order_id": r["order_id"],
            "fill_key": r["idempotency_key"],
            "occ_symbol": r["occ_symbol"],
            "side": "buy" if qty > 0 else "sell" if qty < 0 else "none",
            "quantity": qty,
            "fill": float(r["price"]),
            "fees": float(r["fees"]),
            # Where `fees` came from ('venue_recorded' or 'modelled'), as the
            # adapter stamped it; `None` for a row that never said (v11). The
            # dashboard's fills list reads it from here.
            "fee_basis": r["fee_basis"],
            "filled_at": r["filled_at"],
            "venue": r["venue"] or VENUE_UNKNOWN,
            # `None` throughout, never 0.0. A discovered fill has no limit of
            # ours and a fill the book does not cover has no touch, and both
            # have to stay tellable from a fill that landed exactly on one.
            "limit": r["limit_price"],
            "limit_residual": r["limit_residual"],
            "touch": r["touch_price"] if current else None,
            "touch_residual": r["touch_residual"] if current else None,
            "touch_asof": r["touch_asof"] if current else None,
            "touch_source": r["touch_source"] if current else None,
            "touch_gap_s": r["touch_gap_s"] if current else None,
            # Whether the book has been asked at all, which is a different fact
            # from what it said -- asked under the rule in force.
            "touch_asked": current and r["touch_lookup_at"] is not None,
            "touch_rule": r["touch_rule"],
        })
    return out


def _usd(value: float | None, quantity: int) -> float | None:
    """One residual in dollars: price units times the 100-share multiplier."""
    if value is None:
        return None
    return value * 100.0 * abs(quantity)


def residual_summary(rows: list[dict], *,
                     paired_contracts: dict[str, int] | None = None) -> dict:
    """Count and total the residuals, with every population named.

    **Three separations, each of which has already been got wrong here.**

    *Favourable is not "all".* On the live ledger 27 of 32 fills bettered their
    limit, 5 landed exactly on it and none landed worse. "32 of 32" is the
    reading that counts a zero residual as an improvement, so ``at_limit`` is
    its own count and cannot be folded into either side.

    *A mean over fills is not a total over a pairing.* The $729.00 separating
    the recorded net from the net re-priced at the limits covers the **26
    paired** fills of the 13 closed round trips. The per-side means -- $21.05
    over the buys, $29.54 over the sells -- cover all **32**, totalling
    $784.00. Two populations; quoting one beside the other without saying so is
    how a ratio gets published without its denominator.

    ``paired_contracts`` maps an order id to how many **contracts** of it a
    round trip consumed, and is spent oldest fill first. Contracts rather than
    orders because that is the granularity ``load_round_trips`` pairs at: it
    explodes a multi-contract fill into one lot per contract and matches each
    separately, so an order can be half closed and half open, and counting it
    as wholly one or the other would misattribute the money. Oldest first
    because that is the order the same function consumes the lots in.

    *Unknown is excluded, not averaged in.* ``limit_unknown`` counts the fills
    with no limit of ours; they are in no total and in no mean. The same for
    the touch, which additionally separates "the book was never asked" from
    "the book was asked and does not cover this".
    """
    unspent = dict(paired_contracts or {})
    out: dict = {
        "fills": len(rows),
        "limit_known": 0, "limit_unknown": 0,
        "favourable": 0, "at_limit": 0, "adverse": 0,
        "limit_residual_usd": 0.0,
        "paired_contracts": 0, "paired_residual_usd": 0.0,
        "unpaired_contracts": 0, "unpaired_residual_usd": 0.0,
        "buys": 0, "buy_residual_usd": 0.0,
        "sells": 0, "sell_residual_usd": 0.0,
        "touch_known": 0, "touch_uncovered": 0, "touch_unasked": 0,
        "touch_residual_usd": 0.0,
        "touch_sources": {},
    }
    for row in rows:
        qty = int(row.get("quantity") or 0)
        size = abs(qty)
        order_id = row.get("order_id")
        # Spent oldest fill first, which is the order `load_round_trips`
        # consumes the lots in. A contract can be paired once and once only.
        closed = min(int(unspent.get(order_id, 0)), size)
        if closed:
            unspent[order_id] = int(unspent.get(order_id, 0)) - closed
        # Counted whether or not the limit is known: a contract that a round
        # trip consumed is paired, and hiding the ones whose reference is
        # missing would make the two populations stop adding up to the book.
        out["paired_contracts"] += closed
        out["unpaired_contracts"] += size - closed
        resid = row.get("limit_residual")
        if row.get("limit") is None or resid is None:
            out["limit_unknown"] += 1
        else:
            out["limit_known"] += 1
            usd = _usd(float(resid), qty) or 0.0
            out["limit_residual_usd"] += usd
            if abs(float(resid)) < 1e-9:
                out["at_limit"] += 1
            elif float(resid) > 0:
                out["favourable"] += 1
            else:
                out["adverse"] += 1
            if size:
                out["paired_residual_usd"] += usd * closed / size
                out["unpaired_residual_usd"] += usd * (size - closed) / size
            if qty > 0:
                out["buys"] += 1
                out["buy_residual_usd"] += usd
            elif qty < 0:
                out["sells"] += 1
                out["sell_residual_usd"] += usd
        if row.get("touch") is None:
            if row.get("touch_asked"):
                out["touch_uncovered"] += 1
            else:
                out["touch_unasked"] += 1
        else:
            out["touch_known"] += 1
            out["touch_residual_usd"] += _usd(
                float(row.get("touch_residual") or 0.0), qty) or 0.0
            src = row.get("touch_source") or "unnamed"
            out["touch_sources"][src] = out["touch_sources"].get(src, 0) + 1

    for key in ("limit_residual_usd", "paired_residual_usd",
                "unpaired_residual_usd", "buy_residual_usd",
                "sell_residual_usd", "touch_residual_usd"):
        out[key] = round(out[key], 2)
    # A mean over an empty population is not zero: it does not exist, and
    # `None` is what says so. `money()` on the page already draws null as a
    # dash, while "$0.00 mean improvement" would read as a measurement.
    out["buy_residual_mean_usd"] = (
        round(out["buy_residual_usd"] / out["buys"], 2) if out["buys"] else None)
    out["sell_residual_mean_usd"] = (
        round(out["sell_residual_usd"] / out["sells"], 2) if out["sells"] else None)
    out["limit_residual_mean_usd"] = (
        round(out["limit_residual_usd"] / out["limit_known"], 2)
        if out["limit_known"] else None)
    out["touch_residual_mean_usd"] = (
        round(out["touch_residual_usd"] / out["touch_known"], 2)
        if out["touch_known"] else None)
    return out
