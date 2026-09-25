"""The ledger's money, joined to the belief that produced it.

A reflection records what the bot thought and how the trade turned out. The
*how it turned out* half is the problem: ``Outcome.realised_pnl`` is read off
``Position.realised``, which is **one pool for the whole contract**. Three lots
of ``TSLA260928C00390000`` bought a minute apart each settled to the position's
entire +$241.00, so one result was booked three times.

Measured on the live store 2026-09-19, read-only:

* the reflection log's sixteen resolved rows sum to **$714.00**
* the fill ledger's thirteen FIFO round trips sum to **$103.95**
* ``/api/account`` reports equity **$1,103.9507** against a $1,000 float

The ledger and the account agree to the cent. The reflection log is the
outlier, and it was 6.8x high in the **loosening** direction -- the direction
that lets a gate say yes.

**The fix is not to stop reading reflections.** They carry the integrity
filtering that nothing else has: ``usable_for_learning``, ``costs_known``,
``provisional``, ``impaired``. "Periods when the system was degraded are
excluded" lives there and nowhere else, so swapping wholesale to round trips
would quietly re-admit every degraded period. The reflections stay the judge of
*which* trades count; the ledger becomes the source of *how much* each made.

**The join key already exists and needs no schema change.** ``app.py`` records a
decision as ``decision_id=order.idempotency_key`` (app.py:1205), and
``record_order`` writes that same string into ``order_events.idempotency_key``
(storage/trades.py:129). ``RoundTrip.entry_order_id`` is the ``order_id`` those
rows are filed under. Verified byte-identical on the live store:
``sim-892daa2b9952f3d2`` ->
``entry|2026-09-14|TSLA260916C00385000:buy:1|1|1.22#0``, and 13 of 13 trips
join to a distinct decision with no duplicate keys.

**Tiers are never blended.** A round trip executed by a venue that was its own
counterparty is not evidence about live money, and the round trip whose two
halves happened at different venues is not evidence about either one. Both are
reported in their own tier rather than averaged into a headline -- measured on
the live store, the +$103.95 all-tier figure is one simulator trip at -$65.08
beside twelve recorded trips at +$169.03.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from dataclasses import dataclass, field

from tbot.storage.db import write_lock
from tbot.storage.roundtrips import (
    MIXED,
    RECORDED,
    SIMULATED,
    SIMULATED_VENUES,
    UNKNOWN,
    RoundTrip,
    read_round_trips,
    tier_of,
)

log = logging.getLogger(__name__)

__all__ = [
    "MIXED",
    "RECORDED",
    "SIMULATED",
    "SIMULATED_VENUES",
    "UNKNOWN",
    "LedgerJoin",
    "join_round_trips",
    "tier_of",
]

# The five provenance names and `tier_of` now live in `storage.roundtrips`,
# beside the type they describe, and are re-exported here so every import site
# is unchanged. They moved because `pnl_summary` -- in `roundtrips` -- has to
# tier its own windows, and this module already imports `RoundTrip` from there:
# defining them here would have made the dependency circular, and a duplicate
# definition is what `SIMULATED_VENUES` was created to end.


@dataclass(frozen=True, slots=True)
class LedgerJoin:
    """Round trips keyed by the decision that opened them, and what did not join.

    ``available`` is False when there is no store to read or the read failed.
    It is a separate field rather than "``by_decision`` is empty", because a
    ledger with no trades and a ledger nobody could open are opposite facts and
    only one of them permits an honest zero.
    """

    available: bool
    by_decision: dict[str, RoundTrip] = field(default_factory=dict)
    unkeyed: list[RoundTrip] = field(default_factory=list)
    """Trips whose entry order carries no idempotency key, so no decision can
    be named for them. Reported, never guessed at."""

    orphans: list[dict] = field(default_factory=list)
    """Unmatched sells, straight from :func:`load_round_trips`."""

    @property
    def trips(self) -> list[RoundTrip]:
        """Every joined trip, in ledger order."""
        return list(self.by_decision.values())


def _decision_of_order(conn: sqlite3.Connection) -> dict[str, str] | None:
    """``{order_id: decision_id}``, from the key the order was filed under.

    ``None`` when ``order_events`` cannot be read, so the join can say the
    money is unknown rather than that every trip was unkeyed.

    ``order_events.idempotency_key`` is UNIQUE, and ``record_order`` writes one
    row per order carrying ``order.idempotency_key`` -- the same string
    ``app.py`` passes as ``decision_id``. The first row per order is taken and
    a disagreement is logged rather than silently resolved: two different keys
    on one order would mean the ledger has lost track of which decision placed
    it, which is a finding.

    **A protective stop's rows are never a decision to join, and never a
    disagreement either.** ``trades.record_protective_event`` (DESIGN-exits-v2.md
    §1.2) writes several ``order_events`` rows under ONE ``order_id`` --
    created, accepted, zero or more ratchets, then cancelled or filled -- and
    by ``protective_base_key``'s own design each carries a DIFFERENT
    ``idempotency_key`` (``"{base}:{event_type}[:{occurred_at}]"``) so the
    ratchet's history survives. That is not this order changing its mind about
    which decision opened it: a protective row answers "what is resting on
    this lot", never "what did this desk decide to buy or sell", and
    ``decision_id=order.idempotency_key`` (app.py:1205) is never set for one.
    Read generically, every armed protective stop logged a false "order ...
    carries two idempotency keys" WARNING on its very first ratchet, and the
    row that happened to be read first (``ORDER BY event_id``, not
    ``event_type``) could file the *stop's* ``created`` key as if it were the
    decision that opened the lot. Detected by payload, the same way
    :func:`trades.order_key_for` already tells a protective row apart: rows
    whose ``payload_json`` carries ``"kind": "protective"`` are skipped before
    either the mapping or the disagreement check ever sees them, so a
    protective stop's own lifecycle can never overwrite -- or be logged as
    disagreeing with -- the entry order's real decision id.
    """
    out: dict[str, str] = {}
    try:
        # Under the lock, like every reader of the shared connection. This one
        # is reached from `/api/learning` on a threadpool thread AND from the
        # loop's settle paths, so two copies of this exact statement can run on
        # one connection at once -- reproduced: rows back with 0 columns, joins
        # 84-296 of 300 orders short, and keys cross-wired between orders.
        with write_lock():
            rows = conn.execute(
                "SELECT order_id, idempotency_key, payload_json FROM "
                "order_events ORDER BY event_id"
            ).fetchall()
    except sqlite3.Error as exc:
        # ``None``, not ``{}``. An empty map would file every trip as unkeyed
        # and the join would still say it was available: unknown as zero.
        log.warning("could not read order keys for the ledger join: %s", exc)
        return None
    for row in rows:
        if len(row) != 3:
            log.warning("order_events row has %d columns, expected 3; skipped",
                        len(row))
            continue
        order_id, key, payload_json = row
        if not order_id or not key or not isinstance(key, str):
            continue
        if _is_protective(payload_json):
            continue
        prior = out.get(order_id)
        if prior is None:
            out[order_id] = key
        elif prior != key:
            log.warning("order %s carries two idempotency keys (%s, %s); the "
                        "first is kept and the disagreement is recorded",
                        order_id, prior, key)
    return out


def _is_protective(payload_json: str | None) -> bool:
    """Whether an ``order_events`` row's payload is a protective-stop event.

    Mirrors the guard :func:`trades.order_key_for` already applies (payload
    ``"kind": "protective"``), so this module and ``trades`` agree about which
    rows belong to the protective lifecycle rather than to an entry or exit
    decision. Never raises: a payload that fails to parse is not a protective
    row, it is an unreadable one, and the caller's existing "not a string" and
    "no such order" guards already treat that as ordinary data.
    """
    if not payload_json:
        return False
    try:
        data = json.loads(payload_json)
    except (TypeError, ValueError):
        return False
    return isinstance(data, dict) and data.get("kind") == "protective"


def join_round_trips(conn) -> LedgerJoin:
    """Every closed round trip, keyed by the decision id that opened it.

    Never raises. This is read from a dashboard handler and from the settle
    path, and a cycle never raises: a failing stage is recorded and the loop
    continues. An unreadable ledger comes back as ``available=False``, which
    every caller must treat as "the money is unknown" and never as "the money
    was zero".
    """
    if conn is None:
        return LedgerJoin(available=False)
    try:
        read = read_round_trips(conn)
        keys = _decision_of_order(conn)
    except Exception:                       # a cycle never raises
        log.exception("could not join the trade ledger to the decision log")
        return LedgerJoin(available=False)
    if read is None or keys is None:
        # Both readers log their own reason. What they returned used to be
        # ``[]`` and ``{}``, and this function reported that as an available
        # ledger holding nothing -- the opposite fact to the one observed.
        return LedgerJoin(available=False)
    trips, orphans = read

    lots: dict[str, list[RoundTrip]] = {}
    unkeyed: list[RoundTrip] = []
    for trip in trips:
        did = keys.get(trip.entry_order_id or "")
        if not did:
            unkeyed.append(trip)
            continue
        held = lots.setdefault(did, [])
        if held and held[0].entry_order_id != trip.entry_order_id:
            # One decision cannot have opened two ORDERS: the decision id IS
            # the order's idempotency key. Two here would mean the ledger holds
            # a duplicate, which is the thing idempotency exists to stop -- so
            # it is reported and the first order is kept rather than the later
            # one silently winning.
            log.warning("decision %s matches more than one round trip; the "
                        "first is kept and the duplicate is reported", did)
            unkeyed.append(trip)
            continue
        # Several trips from ONE entry order are not a duplicate. The pairing
        # is per contract, so a two-contract fill is two one-contract trips
        # that share this order id, and keeping only the first credited the
        # decision with half of what it made (survivor 60).
        held.append(trip)
    try:
        by_decision = {did: _one_decision(held) for did, held in lots.items()}
    except Exception:                       # a cycle never raises
        # `_one_decision` compares stamps, and SQLite will hand back a naive
        # one beside an aware one if that is what was written. This function
        # is called outside any `try` by the readiness view, so it must not
        # be the thing that raises.
        log.exception("could not total a decision's round trips")
        return LedgerJoin(available=False)
    return LedgerJoin(available=True, by_decision=by_decision,
                      unkeyed=unkeyed, orphans=list(orphans))


def _joined(values: list[str | None]) -> str | None:
    """One label for several halves: the value when they agree, every distinct
    value joined by ``+`` when they do not, and ``None`` if any is unknown.

    Unknown is never resolved to the favourable value, so one half with no
    venue makes the whole decision's venue unknown. ``+`` is the separator
    `venue_parts` already reads, so a disagreement stays a named disagreement
    and `tier_of` holds the trip apart as MIXED.
    """
    if any(v is None for v in values):
        return None
    distinct = sorted(set(values))
    return distinct[0] if len(distinct) == 1 else "+".join(distinct)


def _one_decision(trips: list[RoundTrip]) -> RoundTrip:
    """The round trips one entry order made, as ONE round trip of their size.

    Money is summed, never sampled: fees add, and the prices are the
    quantity-weighted means, so ``gross`` and ``net`` equal the sum over the
    lots. It opens at the first lot's entry and closes at the last lot's exit,
    because a decision's result is not known until its last contract is sold.
    Venues and exit order ids are joined rather than one being picked, since
    naming one half would be a false statement about the other.
    """
    if len(trips) == 1:
        return trips[0]
    qty = sum(t.quantity for t in trips)
    last = max(trips, key=lambda t: t.closed_at)
    entry_venue = _joined([t.entry_venue for t in trips])
    exit_venue = _joined([t.exit_venue for t in trips])
    if (len({(t.entry_venue, t.exit_venue) for t in trips}) > 1
            and entry_venue is not None and entry_venue == exit_venue):
        # Lots that disagree about where they happened can never add up to a
        # one-venue trip. Two identical "a+b" labels would read as one, so the
        # exit is stated unknown and the trip is held apart, never recorded.
        exit_venue = None
    return RoundTrip(
        occ_symbol=_joined([t.occ_symbol for t in trips]) or trips[0].occ_symbol,
        quantity=qty,
        entry_price=sum(t.entry_price * t.quantity for t in trips) / qty,
        exit_price=sum(t.exit_price * t.quantity for t in trips) / qty,
        entry_fees=sum(t.entry_fees for t in trips),
        exit_fees=sum(t.exit_fees for t in trips),
        opened_at=min(t.opened_at for t in trips),
        closed_at=last.closed_at,
        why_bought=trips[0].why_bought,
        why_sold=last.why_sold,
        entry_venue=entry_venue,
        exit_venue=exit_venue,
        entry_order_id=trips[0].entry_order_id,
        exit_order_id=_joined([t.exit_order_id for t in trips]),
        # ANY lot, not all of them. One phantom-shadowed contract is enough
        # for the book to have gone flat on a sale nobody paid, and `_joined`'s
        # "unknown if any is unknown" would read a sound lot's ``None`` as
        # "no phantom anywhere" -- the guard lost for a two-lot entry.
        phantom_close="+".join(sorted({t.phantom_close for t in trips
                                       if t.phantom_close})) or None,
    )
