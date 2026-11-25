"""Closed round trips, each carrying why it was opened and why it was closed.

The ledger already holds all of this and nothing read it back. ``fill`` has the
prices and the fees; ``order_events.payload_json`` has the belief the entry was
made on -- the headline, which evidence path carried it, the confidence, the
greeks at entry -- and, on the exit, the rule that fired and the sentence it
wrote. Six live fills carried it before this module existed, and there was no
way to see any of it.

A trade is only a lesson if you can say what you thought when you opened it and
what made you close it. This is the read model for that question.

**Paired first-in-first-out, per contract.** Two lots of one contract closed at
different prices are two round trips, not one averaged position: the repository
has already paid for the blended version, where ``open_meta`` keyed by symbol
was overwritten by the second entry and the closed trade carried the first
entry's price beside the second entry's confidence.

**An unmatched sell is reported, never dropped.** It means the ledger is missing
the buy that opened it -- a real disagreement with the venue -- and silently
discarding the row would hide exactly the thing reconciliation exists to find.

**Nothing here is derived twice.** Realised profit and loss is computed from the
recorded fill prices and the recorded fees, so it reconciles with the portfolio
by construction rather than by coincidence.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import logging
import math
import sqlite3
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from tbot.broker.base import SIMULATED_VENUES, VENUE_UNKNOWN
from tbot.market_calendar import ET
from tbot.research.pnl_summary import ONE_SESSION_WHY, PnlSummary, summarize
from tbot.risk.exits import trading_hours_between
from tbot.risk.portfolio import (
    is_positively_simulated,
    real_venues_named,
    venues_disagree,
)
from tbot.storage.db import has_column, stamp_order_key, write_lock

log = logging.getLogger(__name__)

# --------------------------------------------------------------- provenance
# Which tier a round trip's money belongs to, defined beside the type it
# describes. `storage.ledger_join` imports `RoundTrip` from here, so it cannot
# be the home of a function every reader of a round trip needs -- and this
# module's own `pnl_summary` is one of those readers.
#
# `ledger_join` re-exports all five names, so every existing import site is
# unchanged.

# `SIMULATED_VENUES` is defined in `tbot.broker.base` and imported above, so this
# module re-exports the SAME object rather than holding a second frozenset. Its
# docstring lives there, including the sentence that changed under Rule M: a
# venue wrongly called simulated no longer only costs evidence, it drops real
# money from the mandate.

RECORDED = "recorded"
"""Both halves filled at one real venue. The only tier live-money readiness may
be judged on, and the only one a venue statement can be checked against."""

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


# ------------------------------------------------------- the cross-venue artifact
CROSS_VENUE = "cross_venue"
"""WHY a `MIXED` trip is held out, in a word a reader can act on.

A tier name is not a reason. `MIXED` says the two halves disagree; it does not
say that one of them is an artifact of a mis-armed process rather than
something a market did, and an operator reading "mixed" on a panel has to go
and find that out.

MEASURED on the live store, read-only 2026-09-22. Yesterday 18:16 ET a launchd
plist edit removed `TBOT_PROTECTIVE_ORDERS_ENABLED`, and the bootout that
applied it also dropped `TBOT_ALLOW_WEBULL`, which had never been in the plist.
From 19:17 the process ran the in-process `SimulatedBroker` while the book held
six calls opened at Webull. At 09:32:41 the theta exit fired, `submit` filled
all three orders instantly, and the book went flat. **The venue never received
a sell and still holds the calls.** Six FIFO round trips carry
``entry_venue="webull"``, ``exit_venue="simulator"`` and a sale price nobody
paid.

That is not a venue disagreement of the ordinary kind -- it is half a trade
that did not happen. The word is on the round trip, on `/api/trades`'s row and
on `/api/pnl`'s tier, so it reaches a reader rather than sitting in a tier
filter nobody opens.

**Superseded that afternoon, and the pairing now says so.** The operator sold
all six at Webull between 13:28 and 13:52 ET. Once the lot's own venue has
closed it, the simulator's sell closed nothing: it is an ORPHAN carrying this
word as its ``reason``, and the Webull trip is recorded. A MIXED trip is left
only where nothing at the lot's own venue ever closed it. See
:func:`read_round_trips`.
"""

HELD_APART_REASONS = {
    CROSS_VENUE: (
        "entered at one venue and exited at another, so one half of the trade "
        "did not happen where the other did: an artifact of a mis-armed "
        "process, not a price any market paid"),
    SIMULATED: (
        "the venue was its own counterparty, so nothing here is evidence "
        "about whether a real fill was available"),
    UNKNOWN: (
        "the ledger recorded no venue for at least one half, and unknown is "
        "never resolved to the favourable value"),
}
"""One sentence per tier that is NOT the headline, so the record says why.

Keyed by the artifact name where there is one and by the tier name otherwise:
`CROSS_VENUE` is the reason `MIXED` exists in practice, and naming the tier
twice would be two places the sentence lives.
"""


NOT_COUNTED_WHY = (
    "simulated, not counted: this desk's ledger has recorded fills at a real "
    "venue, so a round trip with a simulated leg is kept as history and left "
    "out of the mandate book (a trip that straddles a simulated and a real "
    "venue is left out whole, because the book booked neither leg)")
"""Why `book_total.not_counted` lists trips beside the total instead of adding
them. One sentence, served verbatim by `/api/pnl`."""


def is_cross_venue(trip: RoundTrip) -> bool:
    """Whether this round trip's two halves executed at different venues.

    The ONE definition. `RoundTrip.venue` renders a mismatch as
    ``"webull->simulator"``, and a caller matching that string would be a
    second place the rule lives -- exactly the drift `SIMULATED_VENUES` was
    created to end, where `web.api` held ``{"simulator"}`` and the calibrator
    held five.

    Asked through `tier_of` rather than by re-comparing the two fields, so a
    trip with a MISSING venue on one half stays `UNKNOWN` and is never
    reported as a disagreement nobody observed. Unknown is not this finding.
    """
    return tier_of(trip) == MIXED


def cross_venue_note(trip: RoundTrip) -> str | None:
    """Why this round trip is an artifact, naming both halves, or ``None``.

    Both venues are in the sentence because naming one would be a false
    statement about the other half of the trade -- the same reason
    :attr:`RoundTrip.venue` refuses to collapse a mismatch to a single name.
    """
    if not is_cross_venue(trip):
        return None
    if (not trip.counts_toward_mandate
            and is_positively_simulated(trip.entry_venue)
            and not is_positively_simulated(trip.exit_venue)):
        # Rule M, the straddling trip: the book booked neither leg (booking the
        # real sell alone would record an uncovered short), and book_total
        # counts neither. The gap to the venue is named here rather than hidden.
        return (f"opened at {trip.entry_venue} and not counted, closed at "
                f"{trip.exit_venue}; the mandate book booked neither leg; "
                f"reconcile by hand")
    return (f"bought at {trip.entry_venue} and sold at {trip.exit_venue}: "
            f"{HELD_APART_REASONS[CROSS_VENUE]}")


def phantom_close_note(trip: RoundTrip) -> str | None:
    """Why the lesson for this trip's decision is not evidence, or ``None``.

    Separate from :func:`cross_venue_note` on purpose. That one is about the
    ROUND TRIP -- its two halves disagree, so its money is not money -- and
    renders on the trade's row. This one is about the LESSON: the trip is
    sound and recorded, but a foreign sell was booked against its lot first,
    and a lesson settles when the book goes flat. Folding the two together
    would mark a real Webull round trip "held apart" on the trades panel,
    which is false about the money; leaving this one out re-admitted six
    lessons priced by the simulator (review of e49813e, findings 1 and 2).
    """
    if not trip.phantom_close:
        return None
    return (f"a sell at another venue ({trip.phantom_close}) was booked "
            f"against this lot before {trip.entry_venue or VENUE_UNKNOWN} "
            f"closed it; the book went flat on that sell, so the lesson it "
            f"settled was priced by a sale nobody paid and is not evidence")


def artifact_of(trip: RoundTrip) -> str | None:
    """The named artifact on this round trip, or ``None`` when it is sound."""
    return CROSS_VENUE if is_cross_venue(trip) else None


CLOCK_NOTE_MIN_SHORT_MINUTES = 1.0
"""A lot is called cut short by its position's clock only when it was sold at least this
many minutes before its own limit. The same floor as ``risk.lot_clock.CUT_SHORT_MIN_MINUTES``
(a test pins the two equal); it is not imported, so a read model does not depend on the
census. A lot sold at 119.5 minutes of its own served its time."""


__all__ = [
    "CLOCK_NOTE_MIN_SHORT_MINUTES",
    "CROSS_VENUE",
    "HELD_APART_REASONS",
    "RoundTrip",
    "artifact_of",
    "cross_venue_note",
    "is_cross_venue",
    "load_round_trips",
    "order_details",
    "phantom_close_note",
    "pnl_summary",
    "read_round_trips",
    "strategy_window_counts",
]


@dataclass(frozen=True, slots=True)
class RoundTrip:
    """One buy matched to one sell, with the reasoning at both ends."""

    occ_symbol: str
    quantity: int
    entry_price: float
    exit_price: float
    entry_fees: float
    exit_fees: float
    opened_at: dt.datetime
    closed_at: dt.datetime
    why_bought: dict = field(default_factory=dict)
    why_sold: dict = field(default_factory=dict)
    entry_venue: str | None = None
    exit_venue: str | None = None
    """Where each half was executed, kept apart rather than averaged.

    `None` means the ledger row carried no venue -- written before the column
    existed -- and is reported as unknown rather than filled in. The two are
    separate fields for the same reason the entry and exit prices are: a round
    trip is two executions, and collapsing them into one label before anything
    has looked at them is how a disagreement becomes invisible.
    """

    entry_order_id: str | None = None
    exit_order_id: str | None = None
    """Our own order id for each half, so the submission can be found again.

    The fill says what executed; the order event says what was *offered* -- the
    limit, the status the order ended on, and the venue's own order id, which is
    the identifier Webull cancels and queries by. The pairing already had both
    ids in hand and dropped them, so nothing downstream could join a round trip
    back to the order that made it: `/api/webull` has to show the operator the
    limit and the venue's reference beside the fill, and re-pairing the fills a
    second time to recover them would be a second implementation of this
    module's matching rule.

    `None` when the ledger has no order event for that half.
    """

    phantom_close: str | None = None
    """The order id of a sell at ANOTHER venue that was booked against this
    lot while it was open, before its own venue closed it. ``None`` when no
    such sell touched it.

    It says nothing about this trip's money, which is what the lot's own venue
    paid on both halves, and it does not move the trip out of its tier. It is
    a fact about the DECISION: the book went flat on that foreign sell, which
    is what settles a lesson, so the lesson filed for this decision was priced
    by a sale nobody paid. MEASURED on the live store and a copy of
    ``lessons.json`` 2026-09-23: all six 09-21 Webull ``opening_drive`` lessons
    carry ``resolved_at`` 2026-09-22T13:32:41Z, the simulator's sell instant,
    and ``realised_pnl`` -24, -23, -23, +3, +3, +3 -- the simulator's prices.
    Pairing the real Webull sells made these trips RECORDED, and without this
    field nothing in the ledger said the lesson was still the phantom's: the
    learning loop re-admitted all six, three of them as wins where the venue
    paid one. See :func:`phantom_close_note`.
    """

    counts_toward_mandate: bool = True
    """Does this trip's money belong to the $1,000 mandate book? (Rule M.)

    ``False`` only for a trip read off a ledger that has recorded a fill at a
    real venue **and** has a positively simulated leg. A trip built by hand, and
    every trip on a ledger with no real venue, defaults to ``True`` -- so every
    test and reader that predates Rule M is unchanged. It does not move the trip
    out of its tier; it decides only whether ``pnl_summary``'s ``book_total``
    adds it, so ``book_total`` drops exactly the trips the replayed book did not
    book and still reconciles with ``/api/account`` to the cent.
    """

    lot_no: int | None = None
    """Which purchase of its position this lot was: 1 for the buy that opened the position (the
    quantity of one contract at one venue between two flat moments), 2 for the next buy, and
    so on. A buy of N contracts is N units of ONE purchase. ``None`` when the trip was built
    without it. LOT-CLOCK plan A4: ``Portfolio.apply_fill`` keeps the FIRST purchase's clock
    for the whole position, so a lot above 1 can be sold on an older lot's two hours."""

    position_opened_at: dt.datetime | None = None
    """When the position this lot belongs to was opened -- the opening purchase's fill time,
    the clock the exit ladder times the whole position by. ``None`` when that time is not
    known (the opening fill had no readable time): never replaced by this lot's own."""

    @property
    def venue(self) -> str | None:
        """The venue this round trip happened at, or a label naming both.

        `None` when neither half recorded one. When the two halves disagree the
        label is `"<entry>-><exit>"`: it cannot be mistaken for a venue name,
        and naming one of the two would be a false statement about the other
        half of the trade. Provenance travels with the result and tiers -- here,
        venues -- are never blended.
        """
        if self.entry_venue == self.exit_venue:
            return self.entry_venue
        return f"{self.entry_venue or VENUE_UNKNOWN}->{self.exit_venue or VENUE_UNKNOWN}"

    @property
    def opened_on(self) -> dt.date:
        """The market's date, which is Eastern and never UTC."""
        return self.opened_at.astimezone(ET).date()

    @property
    def closed_on(self) -> dt.date:
        return self.closed_at.astimezone(ET).date()

    @property
    def gross(self) -> float:
        """Before fees. The spread is already inside the fill prices."""
        return (self.exit_price - self.entry_price) * 100.0 * self.quantity

    @property
    def fees(self) -> float:
        return self.entry_fees + self.exit_fees

    @property
    def net(self) -> float:
        return self.gross - self.fees

    @property
    def held_minutes(self) -> float:
        return (self.closed_at - self.opened_at).total_seconds() / 60.0

    @property
    def won(self) -> bool:
        """Net of every cost, which is the only definition that means anything.

        A trade that made $9 gross and paid $10 of friction is a loss, and
        counting it as a win is how a strategy with no edge reports one.
        """
        return self.net > 0

    @property
    def own_age_trading_minutes(self) -> float | None:
        """This lot's own age at its sell fill, in TRADING minutes (the night and the weekend
        are not charged), or ``None`` when a stamp has no timezone. Never raises."""
        try:
            return round(trading_hours_between(self.opened_at, self.closed_at) * 60.0, 1)
        except (ValueError, TypeError):
            return None

    def clock_note(self, max_hold_hours: float | None) -> str | None:
        """A sentence when the position's clock sold this lot early, else ``None``.

        Only for an add-on (lot 2 or later) sold by the TIME rule at least
        :data:`CLOCK_NOTE_MIN_SHORT_MINUTES` before its OWN limit, because the rule counts
        the whole position from the first purchase while the trade table prints the lot's
        own hold beside a "closed by: time" that describes a different clock. ``None`` for
        every other sale, and ``None`` when the limit is not in hand: no limit is not a
        limit of two hours. The wording is built here so the page only draws it.
        """
        if (max_hold_hours is None or not math.isfinite(max_hold_hours)
                or not max_hold_hours > 0):
            return None
        if self.lot_no is None or self.lot_no < 2:
            return None
        if (self.why_sold or {}).get("reason") != "time":
            return None
        own = self.own_age_trading_minutes
        if own is None:
            return None
        limit_min = max_hold_hours * 60.0
        if limit_min - own < CLOCK_NOTE_MIN_SHORT_MINUTES:
            return None
        return (f"sold by its position's {max_hold_hours:.1f} h clock after {own:.0f} min "
                f"of its own {limit_min:.0f}")

    def as_row(self, *, max_hold_hours: float | None = None) -> dict:
        """The served row. ``max_hold_hours`` is the exit ladder's TIME limit as the engine
        runs it (the caller's to supply: this module reads no configuration); without it
        ``clock_note`` is ``None``."""
        return {
            "occ_symbol": self.occ_symbol,
            "quantity": self.quantity,
            "opened_at": self.opened_at.astimezone(ET).isoformat(),
            "closed_at": self.closed_at.astimezone(ET).isoformat(),
            "opened_on": self.opened_on.isoformat(),
            "closed_on": self.closed_on.isoformat(),
            "entry_price": round(self.entry_price, 4),
            "exit_price": round(self.exit_price, 4),
            "gross": round(self.gross, 2),
            "fees": round(self.fees, 4),
            "net": round(self.net, 2),
            "won": self.won,
            "held_minutes": round(self.held_minutes, 1),
            "why_bought": self.why_bought,
            "why_sold": self.why_sold,
            "venue": self.venue,
            "entry_venue": self.entry_venue,
            "exit_venue": self.exit_venue,
            "entry_order_id": self.entry_order_id,
            "exit_order_id": self.exit_order_id,
            # NAMED on the row, because the row is where a human looks first.
            # `venue` already rendered "webull->simulator" and a reader had to
            # know what that meant; these two say it. `None` on a sound trip,
            # never a reassuring empty string.
            "artifact": artifact_of(self),
            "why_held_apart": cross_venue_note(self),
            # LOT-CLOCK plan A4. After every field the row carried before, so the
            # legacy fields are byte-identical and in their old order.
            "lot_no": self.lot_no,
            "position_opened_at": (self.position_opened_at.astimezone(ET).isoformat()
                                   if self.position_opened_at is not None else None),
            "own_age_trading_minutes": self.own_age_trading_minutes,
            "clock_note": self.clock_note(max_hold_hours),
        }


def _meta_by_order(conn: sqlite3.Connection) -> dict[str, dict]:
    """The intent metadata recorded against each order, by order id.

    Read from the newest event per order. An order that was accepted and later
    filled has two rows and the later one is the one that describes what
    happened.
    """
    out: dict[str, dict] = {}
    # Its own lock, not its caller's. `write_lock()` is reentrant, so this is
    # safe from `load_round_trips`, which already holds it, *and* from any
    # future caller that does not -- which is the point. A reader whose safety
    # depends on what an ancestor did is a reader that will be called unsafely.
    with write_lock():
        try:
            rows = conn.execute(
                "SELECT order_id, payload_json FROM order_events ORDER BY event_id"
            ).fetchall()
        except sqlite3.Error as exc:
            log.warning("could not read order events: %s", exc)
            return out
    for row in rows:
        if len(row) != 2:
            log.warning("order_events row has %d columns, expected 2; skipped",
                        len(row))
            continue
        order_id, payload = row
        try:
            meta = (json.loads(payload) or {}).get("meta") or {}
        except (TypeError, ValueError):
            continue
        if meta:
            out[order_id] = meta
    return out


def order_details(conn: sqlite3.Connection) -> dict[str, dict]:
    """What was *submitted* for each order, as the ledger recorded it.

    The fill answers "what executed"; this answers "what was offered, and what
    does the venue call it". Both are needed to show a trade honestly: a limit
    and a fill that differ is the repricer working, and the venue's own order id
    is the only handle the operator (or ``reconcile``) has on the order at the
    venue -- it dies with the process if it is only ever held in memory.

    Read from the newest event per order, like :func:`_meta_by_order`: an order
    that was accepted and later filled has two rows and the later one describes
    what happened.

    The ``venue`` column is asked for rather than assumed, because this reader
    is pointed at archived ledgers written before that column existed. A missing
    column raises, and raising here would blank the panel rather than say the
    provenance is unknown.
    """
    out: dict[str, dict] = {}
    # Under the write lock, exactly like `load_round_trips` below and for the
    # same measured reason: the trading loop and every web request drive the
    # *same* connection object, because `connect()` opens with
    # `check_same_thread=False`. Two live 500s on 2026-09-14 came out of that
    # -- an IndexError from a torn PRAGMA row, then a ValueError unpacking an
    # empty row out of a seven-column SELECT -- and this reader has the same
    # shape and was missed. It is reached from `/api/webull`, so the moment it
    # tears is the moment a fill is landing.
    with write_lock():
        venue_col = ("venue" if has_column(conn, "order_events", "venue")
                     else "NULL AS venue")
        try:
            rows = conn.execute(
                f"""SELECT order_id, event_type, payload_json, occurred_at,
                          {venue_col}
                      FROM order_events ORDER BY event_id"""
            ).fetchall()
        except sqlite3.Error as exc:
            log.warning("could not read order events: %s", exc)
            return out
    for row in rows:
        if len(row) != 5:
            # Reported, not unpacked. An exception here reaches the handler and
            # 500s the venue panel, which is the failure this guard exists to
            # stop -- the guard `load_round_trips` already carries.
            log.warning("order_events row has %d columns, expected 5; skipped",
                        len(row))
            continue
        order_id, event_type, payload, occurred_at, venue = row
        try:
            data = json.loads(payload) or {}
        except (TypeError, ValueError):
            data = {}
        if not isinstance(data, dict):
            data = {}
        out[order_id] = {
            # The event the order ended on -- 'filled', 'partially_filled',
            # 'rejected', 'cancelled', 'accepted'. Passed through in the
            # ledger's own vocabulary rather than re-worded here.
            "status": event_type,
            "limit_price": data.get("limit_price"),
            "quantity": data.get("quantity"),
            "venue": data.get("venue") or venue,
            "venue_order_id": data.get("venue_order_id"),
            "reject_reason": data.get("reject_reason"),
            "submitted_at": occurred_at,
        }
    return out


def _why_bought(meta: dict) -> dict:
    """The belief the entry was made on, in the words it was recorded in.

    Every field is passed through rather than summarised. A summary written here
    would be a second opinion about a decision the engine already explained, and
    the two would drift.
    """
    return {
        "headline": meta.get("headline") or "—",
        "carried_by": meta.get("carried_by") or "unknown",
        "confidence": meta.get("confidence"),
        "event_class": meta.get("event_class"),
        "agreement": meta.get("agreement"),
        "strategy": meta.get("strategy"),
        "factors": meta.get("factors") or {},
        "greeks": meta.get("greeks") or {},
        "repriced": meta.get("repriced") or {},
        "drive": meta.get("drive"),
        "agent": meta.get("agent"),
    }


def _why_sold(meta: dict) -> dict:
    """The exit rule that fired and the sentence it wrote.

    ``reason`` is the rule -- target, stop, time, theta, expiry, session end --
    and ``detail`` is that rule's own account of the numbers it fired on, such
    as "+52% against a +50% target". Both come from the exit engine; neither is
    reconstructed here.
    """
    return {
        "reason": meta.get("reason") or "unknown",
        "detail": meta.get("detail") or "",
    }


def _as_datetime(value: object) -> dt.datetime | None:
    """A stored stamp as a datetime, or ``None`` when it cannot be one.

    Never raises and never guesses. SQLite does not enforce column types, so a
    column declared TEXT can hold a NULL, an int or a float, and
    ``fromisoformat`` raises ``TypeError`` on every one of them.
    """
    if isinstance(value, dt.datetime):
        return value
    if not isinstance(value, str):
        return None
    try:
        return dt.datetime.fromisoformat(value)
    except ValueError:
        return None


def _stamp_order_key(row: Any) -> tuple[int, Any]:
    """Sort key for one ledger row of :func:`read_round_trips`: the INSTANT its
    ``filled_at`` (column 4) names. Never raises -- a row shaped some other way,
    or a stamp that is naive or not a timestamp, is undated and is placed by
    what the fill did (``db.instant_sort_key``)."""
    try:
        value = row[4]
    except (IndexError, KeyError, TypeError):
        value = None
    try:
        who = f"order {row[0]}"
    except (IndexError, KeyError, TypeError):
        who = "a ledger row"
    try:
        quantity = row[1]
    except (IndexError, KeyError, TypeError):
        quantity = None
    return stamp_order_key("read_round_trips", who, value, quantity)


def load_round_trips(conn: sqlite3.Connection) -> tuple[list[RoundTrip], list[dict]]:
    """Every closed round trip, oldest first, and any unmatched sells.

    Returns ``(trips, orphans)``. An orphan is a sell with no recorded buy: the
    ledger disagrees with the venue about what was open, which is a finding
    rather than a row to drop.

    Never raises on an unreadable ledger: it logs and returns ``([], [])``,
    because its direct callers are dashboard handlers that must not 500. A
    caller that has to tell "no trades" from "could not read" -- every caller
    that turns the answer into money -- uses :func:`read_round_trips`.
    """
    read = read_round_trips(conn)
    return read if read is not None else ([], [])


def read_round_trips(
        conn: sqlite3.Connection) -> tuple[list[RoundTrip], list[dict]] | None:
    """:func:`load_round_trips`, or ``None`` when the ledger could not be read.

    **Unknown is not zero.** ``load_round_trips`` answers an unreadable ledger
    with ``([], [])``, and ``join_round_trips`` took that at its word and
    reported ``available=True`` with no trips -- so a missing table, a closed
    connection or a disk error reached readiness and the learning loop as "no
    ledgered money" rather than "the money is unknown" (BLIND-RUN-A 2026-09-22,
    survivor 61). ``None`` is the signal, RETURNED rather than raised: a raise
    here would reach every dashboard handler that reads this module.

    **Paired by the venue the replay uses.** First-in-first-out per contract,
    but a sell closes only a lot its own venue could have held -- the rule
    :func:`tbot.risk.portfolio.venues_disagree` applies when
    ``rebuild_portfolio`` replays the same fills at boot. Pairing by contract
    alone made the two readers of one ledger disagree. MEASURED on the live
    store, read-only 2026-09-23: the replayed book was flat, while this reader
    paired six Webull buys with the three 09:32:41 simulator sells (six MIXED
    trips, -$61.72, at prices nobody paid) and reported all six real Webull
    sells that closed them that afternoon as "a sell with no recorded buy".
    The real round trips were in no tier at all (survivor 59).

    A sell whose venue disagrees with every lot open at that moment is held
    until the whole ledger is read. If nothing ever closed the lot, the
    foreign sell is the only close it has and is paired with it as a ``MIXED``
    trip -- held apart, never recorded. Orphaning it instead would leave that
    decision with no round trip at all, and a lesson with no round trip is
    graded on its own venue.

    If the lot's own venue closed it later, the foreign sell closed nothing
    and is an orphan named ``cross_venue``, and the trip is recorded at the
    lot's venue. **That is not the end of it for learning.** The book went
    flat on the foreign sell first, and a lesson settles when the book goes
    flat, so the lesson of the lot FIFO would have handed that sell was priced
    by it. The trip carries the sell's order id as
    :attr:`RoundTrip.phantom_close`, and ``cross_venue_artifacts`` withholds
    the lesson by that. An earlier version of this fix said "the fallback
    keeps that guard"; it kept it only while the venue never closed the lot,
    and on the live ledger the venue closed all six (review of e49813e).

    Unknown is not a disagreement: a lot or a sell with no recorded venue
    pairs exactly as before, and lands in the ``UNKNOWN`` tier.
    """
    # Asked rather than assumed: this reader is pointed at archived ledgers, and
    # a missing column would be caught below as "could not read the trade
    # ledger" and blank both `/api/trades` and `/api/pnl`.
    # Under the connection lock, and this is not belt-and-braces. `connect`
    # opens with `check_same_thread=False` so the trading loop and a web request
    # run on the SAME connection object; WAL lets separate connections overlap,
    # but one connection's cursor state is shared, and two threads driving it at
    # once returns torn rows. Measured on the live service at 11:29 on
    # 2026-09-14: `ValueError: not enough values to unpack (expected 7, got 0)`
    # -- an EMPTY row out of a seven-column SELECT, straight out of the handler,
    # 500ing `/api/pnl` and `/api/trades`. `fetchall()` alone did not close it,
    # because the tearing is inside the statement rather than around it.
    with write_lock():
        venue_col = ("f.venue" if has_column(conn, "fill", "venue")
                     else "NULL AS venue")
        try:
            rows = conn.execute(
                f"""SELECT f.order_id, f.qty, f.price, f.fees, f.filled_at,
                          {venue_col}, c.occ_symbol
                     FROM fill f
                     JOIN option_contract c ON c.contract_id = f.contract_id
                 ORDER BY f.fill_id"""
            ).fetchall()
        except sqlite3.Error as exc:
            log.warning("could not read the trade ledger: %s", exc)
            return None
        meta = _meta_by_order(conn)
    # Paired in the order the fills HAPPENED. This was `ORDER BY f.filled_at`,
    # a TEXT sort, which is chronological only while every stamp is spelled in
    # one offset: `10:45:00-04:00` (14:45 UTC) sorts before `14:30:00+00:00`, so
    # a sell was paired before the buy it closed and reported as a sell with no
    # recorded buy. Sorted on the parsed instant, stable over `fill_id` (the SQL
    # order above). A stamp that names no instant is placed by what the fill
    # did -- an undated buy before the dated rows (it may be the one that
    # opened the position), an undated sell after them -- never by a time it
    # does not have (see `db.instant_sort_key`). The stored spelling is not
    # touched.
    rows = sorted(rows, key=_stamp_order_key)
    # Rule M. Whether this is a real desk's ledger is a fact about EVERY row --
    # the same question `rebuild_portfolio` asks of the same fills -- so it is
    # asked of the whole read before any trip is paired. A trip with a
    # positively simulated leg on such a ledger is history: it is still paired,
    # tiered and shown, but `pnl_summary` does not add it to `book_total`,
    # because the replayed book did not book it.
    real_desk = bool(real_venues_named(r[5] for r in rows if len(r) == 7))
    # A lot is (price, fees, opened_at, meta, venue, order_id, row index,
    # serial, lot number, position opened at). The row index is the ledger's
    # own order, and it is how the cross-venue pass below asks "was this lot
    # open when that sell happened". The serial names ONE contract of a fill,
    # so the pass can say which lot a foreign sell was booked against after
    # that lot has been closed. The last two are LOT-CLOCK plan A4: which
    # purchase of its position the lot was, and the position's own open time.
    open_lots: dict[str, list[tuple]] = {}
    serial = 0
    # A position is the quantity of one contract at one venue between two flat
    # moments (the census's definition, and ``Portfolio.apply_fill``'s):
    # [units held, opened_at or None, purchases so far]. Tracked apart from the
    # pairing above, which is by contract and may hold a foreign sell back, so
    # a lot's number never depends on which sell later closed it.
    positions: dict[tuple, list] = {}

    def _track(venue, occ, qty: int, at):
        """Apply one fill to its position; a buy returns (lot number, position open)."""
        state = positions.get((venue, occ))
        if qty > 0:
            if state is None or state[0] <= 0:
                state = positions[(venue, occ)] = [0, at, 0]
            state[0] += qty
            state[2] += 1
            return state[2], state[1]
        if state is not None:
            state[0] = max(0, state[0] - abs(qty))
        return None, None
    # Filed under (row index, contract number) and sorted at the end, so a trip
    # paired in the cross-venue pass still comes out in the order its sell
    # happened -- oldest first, as before. The lot's serial rides along so a
    # trip can be marked once the pass knows a phantom sell shadowed it.
    trips: list[tuple[tuple[int, int], int, RoundTrip]] = []
    orphans: list[tuple[tuple[int, int], dict]] = []
    # Sells whose venue matched no lot open at that moment, held until the
    # whole ledger has been read.
    foreign: list[tuple] = []

    def _trip(lot: tuple, occ, price, fees, at, venue, order_id) -> RoundTrip:
        (e_price, e_fees, e_at, e_meta, e_venue, e_order, _row, _serial,
         e_lot, e_position) = lot
        return RoundTrip(
            occ_symbol=occ, quantity=1,
            entry_price=e_price, exit_price=price,
            entry_fees=e_fees, exit_fees=fees,
            opened_at=e_at, closed_at=at,
            why_bought=_why_bought(e_meta),
            why_sold=_why_sold(meta.get(order_id, {})),
            entry_venue=e_venue, exit_venue=venue,
            entry_order_id=e_order, exit_order_id=order_id,
            lot_no=e_lot, position_opened_at=e_position,
            counts_toward_mandate=not (
                real_desk and (is_positively_simulated(e_venue)
                               or is_positively_simulated(venue))),
        )

    for i, row in enumerate(rows):
        if len(row) != 7:
            # A shape nobody wrote is a shape nobody can read. Reported, not
            # unpacked: an exception here reaches the handler and blanks the
            # panel, which is the failure this guard exists to stop.
            log.warning("ledger row has %d columns, expected 7; skipped",
                        len(row))
            continue
        order_id, qty, price, fees, filled_at, venue, occ = row
        # One unparseable stamp used to take the whole endpoint down with it.
        # `/api/pnl` and `/api/trades` both read this, so a single bad row
        # returned 500 and blanked two panels -- and it did, three times on
        # 2026-09-13/14 with `TypeError: fromisoformat: argument must be str`.
        # SQLite is untyped: a column declared TEXT holds whatever was written
        # to it, so a NULL or a stray float arrives here as one. A row that
        # cannot be dated is not a row to guess a date for; it is reported as
        # an orphan, which is the same treatment a sell with no buy gets and
        # for the same reason -- the ledger disagreeing with itself is a
        # finding, not a row to drop in silence.
        at = _as_datetime(filled_at)
        if at is None:
            log.warning("fill on %s has an unusable filled_at (%r); recorded "
                        "as an orphan rather than dated by guesswork",
                        occ, filled_at)
            # It still moved the position: a buy without a time opens one whose
            # open time is UNKNOWN (never the next buy's), a sell without one
            # still reduces it.
            with contextlib.suppress(TypeError, ValueError):
                _track(venue, occ, int(qty), None)
            orphans.append(((i, 0), {
                "occ_symbol": occ, "order_id": order_id,
                "quantity": int(qty) if qty is not None else 0,
                "price": price, "fees": fees, "venue": venue,
                "reason": "unusable filled_at",
            }))
            continue
        qty = int(qty)
        lot_no, position_at = _track(venue, occ, qty, at)
        if qty > 0:
            # One lot per contract, so a two-lot fill is two lots and each is
            # matched separately. The fees are split evenly across them: the
            # venue charges per contract, so an even split is the charge and
            # not an allocation.
            for _ in range(qty):
                open_lots.setdefault(occ, []).append(
                    (price, fees / qty, at, meta.get(order_id, {}), venue,
                     order_id, i, serial, lot_no, position_at))
                serial += 1
            continue
        for n in range(abs(qty)):
            lots = open_lots.get(occ) or []
            if not lots:
                orphans.append(((i, n), {
                    "occ_symbol": occ, "order_id": order_id,
                    "closed_at": at.astimezone(ET).isoformat(),
                    "price": price, "venue": venue,
                    "note": "a sell with no recorded buy; the ledger and the "
                            "venue disagree about what was open",
                }))
                continue
            # The oldest lot THIS SELL'S VENUE could have held -- not simply
            # the oldest lot, which is the pairing the book replay refuses.
            k = next((j for j, lot in enumerate(lots)
                      if not venues_disagree(lot[4], venue)), None)
            if k is None:
                foreign.append((i, n, occ, order_id, price, fees / abs(qty),
                                at, venue, sorted({lot[4] for lot in lots}),
                                [lot[7] for lot in lots]))
                continue
            lot = lots.pop(k)
            trips.append(((i, n), lot[7], _trip(lot, occ, price,
                                                fees / abs(qty), at, venue,
                                                order_id)))

    # Lots a foreign sell has already been counted against, oldest first --
    # paired with it as a MIXED trip, or shadowed by it below. One sold
    # contract accounts for one lot, never two.
    taken: set[int] = set()
    shadowed: dict[int, str] = {}
    for (i, n, occ, order_id, price, fees, at, venue, held_at,
         open_then) in foreign:
        # Only a lot that was already open when this sell happened, and that
        # nothing at its own venue ever closed.
        lots = open_lots.get(occ) or []
        k = next((j for j, lot in enumerate(lots) if lot[6] < i), None)
        if k is not None:
            lot = lots.pop(k)
            taken.add(lot[7])
            trips.append(((i, n), lot[7], _trip(lot, occ, price, fees, at,
                                                venue, order_id)))
            continue
        # Its own venue closed every lot this sell could have closed, so the
        # sell closed nothing and is an orphan. But the BOOK went flat on it
        # first, and a lesson settles when the book goes flat: the lesson of
        # the lot FIFO would have handed it -- the oldest one open at that
        # moment and not already accounted for -- was priced by this sale.
        # That is the lot the merged guard held apart as MIXED, and it is
        # still held apart from LEARNING, by name, through `phantom_close`.
        # Without this the six live lessons came back as graded evidence the
        # moment their real Webull sells paired (review of e49813e).
        victim = next((s_ for s_ in open_then if s_ not in taken), None)
        if victim is not None:
            taken.add(victim)
            shadowed[victim] = order_id
        orphans.append(((i, n), {
            "occ_symbol": occ, "order_id": order_id,
            "closed_at": at.astimezone(ET).isoformat(),
            "price": price, "venue": venue,
            "reason": CROSS_VENUE, "held_at": held_at,
            "note": (f"a sell at {venue or VENUE_UNKNOWN} against lots held "
                     f"at {', '.join(held_at)}, which that venue closed "
                     f"itself; the replayed book refuses this fill too"),
        }))

    trips.sort(key=lambda row: row[0])
    orphans.sort(key=lambda pair: pair[0])
    return ([replace(t, phantom_close=shadowed[lot]) if lot in shadowed else t
             for _, lot, t in trips],
            [o for _, o in orphans])


def _se_keys(s: PnlSummary) -> dict:
    """The standard-error keys of one money total, served beside its ``trades`` and ``net`` (MONEY-FIGURES, 25 Nov 2026, INV-11).

    ``mean`` is the net a lot. ``se`` counts the lots as independent draws and is ``None`` with a reason in ``se_why`` for a
    one-session window (the lots of one day are not independent) and below two lots; ``lower`` is the one-sided 95% t bound of
    that SE. ``se_sessions`` and ``lower_sessions`` are the session-clustered figures (CR1, the exit-arms formula; ``sessions - 1``
    degrees of freedom), present from two sessions. A reading, never a verdict: nothing reads these keys to decide."""
    return {
        "mean": None if s.mean is None else round(s.mean, 2),
        "se": None if s.se is None else round(s.se, 2),
        "lower": None if s.lower is None else round(s.lower, 2),
        "sessions": s.sessions,
        "se_sessions": None if s.se_sessions is None else round(s.se_sessions, 2),
        "lower_sessions": None if s.lower_sessions is None else round(s.lower_sessions, 2),
        "se_why": s.se_why,
    }


def _totals(rows: list[RoundTrip]) -> dict:
    """The flat arithmetic for one set of round trips. One tier, or none."""
    wins = [t for t in rows if t.won]
    return {
        "trades": len(rows),
        "wins": len(wins),
        "losses": len(rows) - len(wins),
        "win_rate": round(len(wins) / len(rows), 4) if rows else None,
        "gross": round(sum(t.gross for t in rows), 2),
        "fees": round(sum(t.fees for t in rows), 4),
        "net": round(sum(t.net for t in rows), 2),
        **_se_keys(summarize([t.net for t in rows], session_keys=[t.closed_on for t in rows], unit="lot")),
    }


def strategy_window_counts(
        rows: Sequence[Any], *, now: dt.datetime,
        closed_on: Callable[[Any], dt.date | None],
        won: Callable[[Any], bool]) -> dict[str, dict[str, int]]:
    """Win/loss counts for today, this week, and all time, for ONE strategy's
    own resolved trades -- real round trips (``long_term``, the only strategy
    that places any) or a shadow strategy's own graded rows (``opening_drive``,
    ``macd_rsi``, ``signal_desk``), counted the same way regardless of which.

    The Strategies page had a ledger-wide today/week/all-time headline
    (:func:`pnl_summary`, via ``/api/pnl``) and a shadow-wide one
    (``/api/shadow_pnl``), and no per-strategy breakdown of either -- this is
    that breakdown, callable on whichever strategy's own already-filtered row
    set the caller has in hand (the SAME filter ``_long_term_box``/
    ``_shadow_strategy_box`` in ``web/api.py`` already apply for their own
    "potential/open/closed/all" boxes; this is never a second, divergent
    filter).

    Today and this week are the exact windows :func:`pnl_summary` already
    uses for its own headline -- the market's own date (CLAUDE.md section 1:
    never UTC) and the calendar week starting Monday -- so a reader comparing
    this per-strategy count against either ledger-wide panel is comparing the
    same "today" and the same "this week".

    **All time applies no date filter at all.** It is a genuinely separate
    count over every row ``rows`` carries, never the last 30-day slice a
    strategy's own box on the Strategies page serves under a similar name
    (``_strategy_boxes_payload``'s ``closed``/``all``) relabelled as "all
    time" -- that slice is windowed by design (TRADE-HISTORY-WINDOW, 7 Nov
    2026) and would silently understate a strategy that traded before it.

    ``closed_on``/``won`` are accessors, not an assumed shape, because a real
    :class:`RoundTrip` and a shadow strategy's own graded row (a plain dict)
    carry the same two facts under different names and types; this counts
    either without a second implementation of the day/week arithmetic for
    one of them.
    """
    today = now.astimezone(ET).date()
    monday = today - dt.timedelta(days=today.weekday())

    def count(rows_in: list) -> dict[str, int]:
        wins = sum(1 for r in rows_in if won(r))
        return {"trades": len(rows_in), "wins": wins, "losses": len(rows_in) - wins}

    dated = [(r, closed_on(r)) for r in rows]
    return {
        "today": count([r for r, d in dated if d == today]),
        "week": count([r for r, d in dated if d is not None and d >= monday]),
        "all_time": count(list(rows)),
    }


_NO_HEADLINE = {"trades": 0, "wins": None, "losses": None, "win_rate": None,
                "gross": None, "fees": None, "net": None,
                "mean": None, "se": None, "lower": None, "sessions": None, "se_sessions": None,
                "lower_sessions": None,
                "se_why": "no single-tier headline: tiers are never added, so there is no single total to give an SE"}
"""Several tiers and no recorded one: there is no single-tier headline to give,
and a sum across them is the thing this function exists to stop."""


def pnl_summary(trips: list[RoundTrip], *, now: dt.datetime) -> dict:
    """Realised profit and loss today, this week, and over the whole record.

    Every window is measured on the **market's** date. At 21:34 Eastern the UTC
    date is already tomorrow, so a UTC "today" would show an empty day beside a
    session that had just closed.

    The week runs from Monday, because that is the trading week; a rolling seven
    days would move the boundary under the reader every time they looked.

    Open positions are deliberately absent. This is *realised* -- what the venue
    has actually paid -- and mixing it with marks would make the headline number
    move with a quote rather than with a decision.

    **The headline is ONE provenance tier, never a sum across tiers.** It used
    to be a straight sum of every round trip in the ledger, and MEASURED on the
    live store 2026-09-19, read-only, that headline -- ``all_time {trades: 13,
    net: 103.95}`` -- is one simulator round trip at **-$65.08** added to twelve
    recorded round trips at **+$169.03**. A simulator is its own counterparty,
    so its result is not evidence about whether a price was available; adding it
    to a venue's record states something about live money that nobody observed,
    and in this case it understated the venue by $65.08.

    ``tier`` names which tier the flat keys describe: the recorded tier whenever
    any recorded trip is in the window, otherwise the single tier present,
    otherwise ``None`` with the flat money keys unknown rather than summed.
    ``tiers`` carries every tier's own figures, and they are never added.

    ``book_total`` is the across-tier sum, kept and NAMED. It is the paper
    book's own arithmetic and it is what reconciles with ``/api/account``
    equity -- the two stores agreeing to the cent is how the reflection log was
    found to be the outlier in the first place. Dropping it would have replaced
    one silent disagreement with another; it says how many tiers it spans so no
    reader can take it for a venue's record.

    **Rule M: ``book_total`` is the MANDATE book, not every trip.** On a ledger
    that has recorded a fill at a real venue, a trip with a positively
    simulated leg (:attr:`RoundTrip.counts_toward_mandate` false) is left out of
    the total and listed in ``book_total["not_counted"]`` as ``{trades, net,
    tiers, why}`` -- beside it, never added. The replayed book books neither leg
    of a trip that straddles a simulated and a real venue, so ``book_total``
    counts neither, and ``book_total.net == equity - contributed`` still holds to
    the cent on a flat book. ``contributed`` is the starting capital plus money
    added minus money taken out (``Portfolio.contributed``); it was ``float``
    only while the float never moved. A deposit or a withdrawal is not trading
    profit, so it is in ``contributed`` and in no round trip. On a ledger with no real venue every trip counts and
    the ``not_counted`` key is absent, exactly as before.
    """
    today = now.astimezone(ET).date()
    monday = today - dt.timedelta(days=today.weekday())

    def window(since: dt.date | None) -> dict:
        rows = [t for t in trips if since is None or t.closed_on >= since]
        by_tier: dict[str, list[RoundTrip]] = {}
        for t in rows:
            by_tier.setdefault(tier_of(t), []).append(t)
        if RECORDED in by_tier:
            head = RECORDED
        elif len(by_tier) == 1:
            head = next(iter(by_tier))
        else:
            # Either nothing closed in this window, or several tiers and no
            # recorded one. Both give no single-tier headline; neither gives a
            # licence to add them together.
            head = None
        out = dict(_totals(by_tier[head]) if head else _NO_HEADLINE)
        out["tier"] = head
        out["tiers"] = [
            {"tier": name,
             "venues": sorted({t.venue or VENUE_UNKNOWN for t in rows_in}),
             # WHY it is held apart, beside the figures it is held apart
             # from. `held_apart` below already named WHICH tiers; a tier
             # name is not a reason, and `/api/pnl` serves this dict
             # verbatim, so the sentence reaches the page with no change
             # to the API layer. `None` on the tier that IS the headline:
             # it is not accused of anything.
             "artifact": CROSS_VENUE if name == MIXED else None,
             "why_held_apart": (None if name == head
                                else HELD_APART_REASONS.get(
                                    CROSS_VENUE if name == MIXED else name)),
             **_totals(rows_in)}
            for name, rows_in in sorted(by_tier.items())
        ]
        out["held_apart"] = [name for name in sorted(by_tier) if name != head]
        # Rule M: the mandate book's own arithmetic. A trip with a positively
        # simulated leg on a real desk's ledger is left out -- the replayed
        # book did not book it -- and LISTED beside the total, never added to
        # it. On a ledger with no real venue every trip counts, as before, and
        # the `not_counted` key is absent rather than zero-filled.
        counted = [t for t in rows if t.counts_toward_mandate]
        left_out = [t for t in rows if not t.counts_toward_mandate]
        out["book_total"] = {**_totals(counted),
                             "tiers": len({tier_of(t) for t in counted})}
        if left_out:
            out["book_total"]["not_counted"] = {
                "trades": len(left_out),
                "net": round(sum(t.net for t in left_out), 2),
                "tiers": sorted({tier_of(t) for t in left_out}),
                "why": NOT_COUNTED_WHY,
            }
        return out

    by_day: dict[str, dict] = {}
    for trip in trips:
        day = by_day.setdefault(trip.closed_on.isoformat(),
                                {"trades": 0, "wins": 0, "net": 0.0,
                                 "fees": 0.0, "gross": 0.0, "tiers": [],
                                 # A session row is ONE session: its lots are not independent draws, so it has no SE of
                                 # its own and says why (MONEY-FIGURES, INV-11).
                                 "se": None, "se_why": ONE_SESSION_WHY})
        day["trades"] += 1
        day["wins"] += int(trip.won)
        day["net"] = round(day["net"] + trip.net, 2)
        day["gross"] = round(day["gross"] + trip.gross, 2)
        day["fees"] = round(day["fees"] + trip.fees, 4)
        # A session's row is the book's own arithmetic for that day, so it says
        # which tiers it spans. A day that names more than one is a day whose
        # total is not a statement about any single venue.
        tier = tier_of(trip)
        if tier not in day["tiers"]:
            day["tiers"].append(tier)
    for day in by_day.values():
        day["tiers"].sort()
        day["tier"] = day["tiers"][0] if len(day["tiers"]) == 1 else None

    return {
        "asof": today.isoformat(),
        "today": window(today),
        "week": window(monday),
        "all_time": window(None),
        "week_starts": monday.isoformat(),
        "by_day": [{"day": d, **v} for d, v in sorted(by_day.items(), reverse=True)],
        # Stated, not implied. A win rate over three trades is a fact about
        # three trades, and the readiness gate will not report one below thirty.
        "sample_floor": 30,
    }
