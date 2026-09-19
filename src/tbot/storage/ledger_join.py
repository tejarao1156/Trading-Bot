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

import logging
import sqlite3
from dataclasses import dataclass, field

from tbot.storage.roundtrips import RoundTrip, load_round_trips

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

SIMULATED_VENUES = frozenset({"simulator", "sim", "paper_sim", "backtest", "lab"})
"""Venues that were their own counterparty, in one place.

This set was spelled out twice -- ``web.api.SIMULATED_VENUES`` held
``{"simulator"}`` and ``calibration.calibrate`` held all five as a local -- so
the API and the calibrator could disagree about whether ``paper_sim`` was a
real fill. One definition, and the wider of the two, because a venue wrongly
called real is the failure that costs money and a venue wrongly called
simulated only costs evidence.
"""

RECORDED = "recorded"
"""Both halves filled at one real venue. The only tier live-money readiness may
be judged on."""

SIMULATED = "simulated"
"""Both halves at a venue that was its own counterparty."""

UNKNOWN = "unknown"
"""The ledger row carried no venue -- written before the column existed.
Unknown is not the favourable value, so this is its own tier and never folded
into the recorded one."""

MIXED = "mixed"
"""Entered at one venue and exited at another. Naming one of the two would be a
false statement about the other half of the trade."""


def tier_of(trip: RoundTrip) -> str:
    """Which provenance tier a round trip belongs to.

    Both halves are asked, not just :attr:`RoundTrip.venue`: that property
    already collapses a mismatch to ``"<entry>-><exit>"``, and a string match
    against that label would be a second place the rule lives.
    """
    entry = (trip.entry_venue or "").strip().lower()
    exit_ = (trip.exit_venue or "").strip().lower()
    if not entry or not exit_:
        return UNKNOWN
    if entry != exit_:
        return MIXED
    return SIMULATED if entry in SIMULATED_VENUES else RECORDED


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


def _decision_of_order(conn: sqlite3.Connection) -> dict[str, str]:
    """``{order_id: decision_id}``, from the key the order was filed under.

    ``order_events.idempotency_key`` is UNIQUE, and ``record_order`` writes one
    row per order carrying ``order.idempotency_key`` -- the same string
    ``app.py`` passes as ``decision_id``. The first row per order is taken and
    a disagreement is logged rather than silently resolved: two different keys
    on one order would mean the ledger has lost track of which decision placed
    it, which is a finding.
    """
    out: dict[str, str] = {}
    try:
        rows = conn.execute(
            "SELECT order_id, idempotency_key FROM order_events ORDER BY event_id"
        ).fetchall()
    except sqlite3.Error as exc:
        log.warning("could not read order keys for the ledger join: %s", exc)
        return out
    for row in rows:
        if len(row) != 2:
            log.warning("order_events row has %d columns, expected 2; skipped",
                        len(row))
            continue
        order_id, key = row
        if not order_id or not key or not isinstance(key, str):
            continue
        prior = out.get(order_id)
        if prior is None:
            out[order_id] = key
        elif prior != key:
            log.warning("order %s carries two idempotency keys (%s, %s); the "
                        "first is kept and the disagreement is recorded",
                        order_id, prior, key)
    return out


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
        trips, orphans = load_round_trips(conn)
        keys = _decision_of_order(conn)
    except Exception:                       # a cycle never raises
        log.exception("could not join the trade ledger to the decision log")
        return LedgerJoin(available=False)

    by_decision: dict[str, RoundTrip] = {}
    unkeyed: list[RoundTrip] = []
    for trip in trips:
        did = keys.get(trip.entry_order_id or "")
        if not did:
            unkeyed.append(trip)
            continue
        if did in by_decision:
            # One decision cannot have opened two round trips: the decision id
            # IS the order's idempotency key, and one order fills once. Two
            # here would mean the ledger holds a duplicate, which is the thing
            # idempotency exists to stop -- so it is reported and the first is
            # kept rather than the later one silently winning.
            log.warning("decision %s matches more than one round trip; the "
                        "first is kept and the duplicate is reported", did)
            unkeyed.append(trip)
            continue
        by_decision[did] = trip
    return LedgerJoin(available=True, by_decision=by_decision,
                      unkeyed=unkeyed, orphans=list(orphans))
