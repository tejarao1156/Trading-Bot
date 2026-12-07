"""The decision cycle.

One tick of the whole system, written so that **every step can fail without
stopping the cycle**. That is the requirement this module exists to satisfy, and
it is why the structure is a sequence of guarded stages rather than a straight
line of calls.

The order matters:

1. Establish the session. Outside it, ingest and learning continue; trading does
   not run at all.
2. Ingest, recording health per source. Failures are recorded, never raised.
3. Recompute the capability level from that health.
4. Reconcile with the venue **before** any new decision, so a crash cannot
   produce a duplicate order -- and book whatever the venue reports that this
   ledger does not already hold. Every cycle, not once per process.
5. Only then consider trading, and only if the level permits it.

A cycle also has a deadline. Work that overruns is abandoned and recorded as
truncated rather than allowed to run into the next tick (EC-92).
"""

from __future__ import annotations

import contextlib
import datetime as dt
import logging
import math
import re
import sqlite3
import statistics
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, fields, replace
from typing import Any

from tbot.broker.base import (
    VENUE_UNKNOWN,
    Broker,
    BrokerError,
    Fill,
    OrderStatus,
    PlacedOrder,
    Protection,
    ProtectionState,
    protective_client_order_id,
)
from tbot.compute.timeto import expiry_moment, market_date
from tbot.config import (
    HELD_READ_MODES,
    LONG_TERM_ENTRY_READ_MODES,
    PAPER,
    PROD,
    paper_loss_halts_off,
    paper_r7_off,
)
from tbot.data.chain import ChainSnapshot, parse_occ_symbol
from tbot.data.events import (
    TSLA_SCHEDULE,
    deliveries_coverage,
    macro_schedule_coverage,
    next_scheduled,
    r17_span_lift_on,
)
from tbot.data.held_read import HeldRead, HeldReadResult, fresh_entry_quote, held_read_age_s
from tbot.data.news import NewsCluster, NewsItem, cluster_items, score_cluster
from tbot.learning.tier_promotion import promoted_strategies as _promoted_strategies
from tbot.learning.tier_promotion import strategy_group_of as _strategy_group_of
from tbot.market_calendar import ET, session_for
from tbot.ops.health import (
    VENUE_READING_MAX_AGE_S,
    CapabilityLadder,
    Level,
    venue_halt_reason,
)
from tbot.ops.hostclock import (
    STAGE_HOST_SLEEP_GAP,
    CycleWatch,
    HostClock,
    gap_threshold_s,
    real_host_clock,
    wake_between,
)
from tbot.paper_trading.risk import long_term_exits
from tbot.paper_trading.risk.long_term_gate_first import (
    GATE_FIRST_DEADLINE_MARGIN_S,
    GateFirstAlternatives,
    GateFirstLook,
    walk_alternatives,
)
from tbot.risk.drawdown import CLEAR_COMMAND, DrawdownHalt, float_state
from tbot.risk.exit_arms import (
    ARMS,
    INELIGIBLE_RESTART,
    ArmKey,
    ArmLot,
    ArmObservation,
    ArmState,
    evaluate_lots,
    giveback_step,
    lot_net,
    session_flatten_at,
)
from tbot.risk.exits import (
    COOLOFF_AFTER_PROFIT,
    COOLOFF_NEEDS_A_GAIN,
    MIN_TICK,
    ExitDecision,
    ExitReason,
    ExitRules,
    GivebackReading,
    MacdRsiExitVerdict,
    SpotTrail,
    TrendVerdict,
    desired_stop,
    donchian_trend_verdict,
    event_aware_rules,
    exit_concession_ticks,
    exit_limit,
    exit_retry_limit,
    fresh_printed_bid,
    giveback_look_text,
    profit_target_rules,
    sellable_mark,
    should_exit,
    too_late_to_open,
    trading_hours_between,
    trail_distance,
    trend_look_text,
    update_high_water_mark,
)
from tbot.risk.long_term_take_profit import take_profit_fraction
from tbot.risk.loser_cut import (
    PeakState,
    derive_peak_from_book,
    fresh_state,
)
from tbot.risk.loser_cut import observe as observe_peak
from tbot.risk.losing_streak import (
    CLEAR_COMMAND as STREAK_CLEAR_COMMAND,
)
from tbot.risk.losing_streak import (
    ConsecutiveLossHalt,
    losing_streak,
)
from tbot.risk.order import UNKNOWN_RIGHT, AccountState, Leg, OrderIntent, Side
from tbot.risk.portfolio import (
    Portfolio,
    Position,
    VenueMismatch,
    venues_disagree,
)
from tbot.risk.rules import LONG_TERM, RiskDecision, RuleContext, Verdict, evaluate
from tbot.storage import exit_shadow as shadow_store
from tbot.storage import position_price_snapshot as position_snapshot_store
from tbot.storage.db import write_lock

log = logging.getLogger(__name__)

# F4 (28 Oct 2026): the long-term strategy's own profit-sale reasons joined to the shared
# ladder's, so a sale this engine remembers for the re-buy cool-off is remembered whichever
# dispatch function decided it. Combined HERE, not inside either `tbot.risk.exits` or
# `tbot.paper_trading.risk.long_term_exits` -- the two modules must not import each other (long_term_exits
# already imports FROM exits; the reverse would cycle) -- and this module already imports both.
_ALL_COOLOFF_AFTER_PROFIT = COOLOFF_AFTER_PROFIT | long_term_exits.COOLOFF_AFTER_PROFIT
_ALL_COOLOFF_NEEDS_A_GAIN = COOLOFF_NEEDS_A_GAIN | long_term_exits.COOLOFF_NEEDS_A_GAIN
_ALL_GAIN_REASONS = _ALL_COOLOFF_AFTER_PROFIT
"""Mirrors ``tbot.risk.exits.GAIN_REASONS = COOLOFF_AFTER_PROFIT``'s own aliasing: one retry
check, one cool-off memory, the same set either way."""

__all__ = [
    "EXIT_BUDGET_FLOOR_S",
    "EXIT_RETRY_BUDGET_MAX_S",
    "EXIT_RETRY_MIN_LEFT_S",
    "PROTECTIVE_LIMIT_SLIP_FRACTION",
    "PROTECTIVE_ORDERS_KEY",
    "ROUTINE_CYCLE_NOTES",
    "ROUTINE_CYCLE_PATTERNS",
    "STALE_HELD_QUOTE_FINDING_S",
    "VENUE_FILL_KEY_PREFIX",
    "CycleResult",
    "Engine",
    "ExitRequote",
    "ExitResult",
    "HostSleptError",
    "ManualAttempt",
]


@dataclass(frozen=True, slots=True)
class ExitRequote:
    """One held contract's two-sided quote, read between an exit's first offer and its retry.

    What :attr:`Engine.exit_requote` returns. Four numbers and a stamp, because that is all an
    exit's price is made of (``exit_limit`` reads the bid); everything else about the contract
    -- its greeks, its expiry -- stays the cycle's own, so a requote moves the bid and nothing
    it was not asked to. ``quoted_at`` is the VENUE's stamp of the quote, timezone-aware, or
    ``None`` when the venue gave none: an unstamped answer is not known to be newer than the
    one it would replace, and is not used (unknown is not fresh).
    """

    bid: float
    ask: float
    bid_size: float | None
    ask_size: float | None
    quoted_at: dt.datetime | None


class HostSleptError(BrokerError):
    """Raised before an order is sent, because this cycle's clock cannot be trusted.

    A :class:`~tbot.broker.base.BrokerError` on purpose: it is the same kind of
    refusal the adapter already makes when there is no time left -- *nothing was
    sent* -- and every handler that treats a refused submit correctly already
    catches that. Never raised after a send; the only place it is raised is
    :meth:`Engine._offer_budget`, on :meth:`Engine._clear_to_send`'s word,
    immediately before one.
    """


# ------------------------------------------------------- the Sell button acts at once (N16)
_WORDS_MAX = 200
"""The most characters any sentence a Sell attempt carries to the page may have."""

_BRACKET = re.compile(r" \[(.*)\] @\S*(?: \(book .*\))?\s*$", re.S)
"""The outcome text inside the brackets of a line :meth:`Engine._log_exit` wrote."""

_RETRY_PREFIX = re.compile(
    r"^RETRY \d+ of \d+ at \$[0-9.]+ against .*? \(tick term \d+, the offer declined was "
    r"\$[0-9.]+\): (?P<rest>.*)$", re.S)
"""What :meth:`Engine._retry_exit_in_cycle` puts before the outcome of a retried offer."""


def _cap_words(text: str) -> str:
    """At most :data:`_WORDS_MAX` characters, with the cut shown."""
    return text if len(text) <= _WORDS_MAX else text[:_WORDS_MAX - 3] + "..."


def _bracket_text(line: str) -> str:
    """The outcome text of one exit line (``"{occ} {what} [{outcome}] @{venue}"``), else the line."""
    found = _BRACKET.search(line)
    return found.group(1) if found else line


def _outcome_kind(text: str) -> str:
    """``closed``, ``sent`` or ``failed`` for one outcome text, from the engine's own words.

    Only the exact words ``closed`` (the order sold what it asked), ``PARTIAL...`` and ``did not
    fill; cancelled`` (an order went out and part or none of it sold) say an order went to the
    venue. Everything else -- ``REFUSED``, ``NOT SENT``, ``no quote``, ``submit failed``, ``dry
    run``, ``no fresh read``, and any text nobody has seen before -- is ``failed``: unknown text is
    never read as a sale.
    """
    retried = _RETRY_PREFIX.match(text)
    if retried is not None:
        text = retried.group("rest")
    if text == "closed":
        return "closed"
    if text.startswith("PARTIAL") or text == "did not fill; cancelled":
        return "sent"
    return "failed"


def _judge_exit_lines(lines: list[str], *, still_open: bool | None) -> tuple[str, str]:
    """``(outcome, text)`` of what one lot's exit lines say, with the book's word on ``closed``.

    ``still_open`` is the BOOK's answer (``None`` when the caller has no book to ask): a lot that has
    left the book is ``closed`` whatever a line says (a stop or the venue may have sold it), and a
    line that says ``closed`` over a lot still in the book is only ``sent``: an order went out and
    the book did not take the sale. An order that went out counts even when a later line says the
    retry did not go.
    """
    parsed = [(_outcome_kind(text), text) for text in (_bracket_text(line) for line in lines)]
    offered = [(kind, text) for kind, text in parsed if kind != "failed"]
    if still_open is False:
        return "closed", (offered[-1][1] if offered else "left the book")
    if offered:
        kind, text = offered[-1]
        return ("sent" if kind == "closed" and still_open else kind), text
    return "failed", (parsed[-1][1] if parsed else "no exit line was written for it")


def _attempt_words(outcome: str, text: str, limit: float | None) -> str:
    """The sentence the page shows for one attempt: at most :data:`_WORDS_MAX` characters."""
    offer = f" at ${limit:.2f}" if limit is not None else ""
    if outcome == "closed":
        return _cap_words(f"sold; the offer was ${limit:.2f}" if limit is not None else "sold")
    if outcome == "sent":
        if text.startswith("PARTIAL"):
            head = text.split(";", 1)[0].removeprefix("PARTIAL: ")
            return _cap_words(f"{head}; the rest is still open (offered{offer})")
        if _outcome_kind(text) == "sent":
            return _cap_words(f"offered{offer}; not filled (cancelled)")
        return _cap_words(f"an order went out{offer} and the lot is still open")
    return _cap_words(text)


@dataclass(frozen=True, slots=True)
class ManualAttempt:
    """One attempt to sell a lot the operator asked to sell, from the exit-only pass or a cycle.

    N16 (20 Nov 2026). Kept in :attr:`Engine.manual_close_attempts` keyed by the OCC symbol, one
    entry per open lot, replaced by each attempt and dropped when the lot leaves the book. The app
    copies it to the dashboard state; the page shows ``words``. ``phase`` is ``sent`` (an order went
    to the venue and the lot is still open) or ``failed`` (nothing went, or the venue refused);
    a lot that closed has no attempt. ``at`` is aware, from the host's wall clock; ``limit`` is the
    last offer's limit or ``None``; ``words`` is at most 200 characters; ``lane`` says whether the
    pass (not a cycle) made it.
    """

    request_symbol: str
    phase: str
    at: dt.datetime
    lane: bool
    limit: float | None
    words: str


@dataclass(frozen=True, slots=True)
class ExitResult:
    """What :meth:`Engine.run_requested_exits` did for one requested lot (N16, 20 Nov 2026).

    ``outcome`` is ``closed`` (the lot is out of the book), ``sent`` (an order went out and the lot
    is still open) or ``failed`` (no order went, or the venue refused). ``words`` is at most 200
    characters. The instants are aware, from the host's wall clock, and ``None`` when that step did
    not happen: ``reconcile_at`` is when the reconcile returned (or failed), ``read_at`` when the
    read returned, ``order_at`` the moment just before the last offer was handed to the broker.
    ``read_requests`` is the number of option-snapshot requests the read really sent (0 when it was
    skipped); ``read_note`` is ``ok``, ``skipped: <why>`` or why this lot had no usable answer.
    """

    occ_symbol: str
    outcome: str
    words: str
    limit: float | None = None
    reconcile_ran: bool = False
    reconcile_at: dt.datetime | None = None
    read_requests: int = 0
    read_note: str = ""
    read_at: dt.datetime | None = None
    order_at: dt.datetime | None = None

    @classmethod
    def from_line(cls, line: str, *, still_open: bool | None = None, **fields: Any) -> ExitResult:
        """The result an exit line (:meth:`Engine._log_exit`'s text) says, as one pure function.

        ``still_open`` is the book's word on whether the lot is still held (see
        :func:`_judge_exit_lines`); the other fields are the pass's own timings.
        """
        outcome, text = _judge_exit_lines([line], still_open=still_open)
        occ = line.split(" ", 1)[0]
        return cls(occ_symbol=occ, outcome=outcome, words=_attempt_words(outcome, text, None),
                   **fields)


@dataclass(frozen=True, slots=True)
class _ReadTrace:
    """What the last in-cycle held read did, kept so the exit-only pass can report it (N16)."""

    requests: int
    skipped: str | None
    at: dt.datetime | None
    why: dict[str, str]
    """Per lot that was asked: why no usable answer came back (empty for a lot that did)."""
    ok: frozenset[str]
    """The lots whose answer was usable."""


PROTECTIVE_ORDERS_KEY = "protective_orders_enabled"
"""The one config key that arms the standing sell. ``False`` in ``DEFAULTS``.

**What the standing sell is for.** Every exit in :mod:`tbot.risk.exits` is a
rule this process evaluates in memory, once a cycle. Nothing closes a position
if the process is not running -- not a crash, not a deploy, not a laptop that
sleeps -- and the affordable universe this bot trades decays 9% to 94% a day,
half the premium to time alone in 0.5 to 5.3 days, towards an expiry that is
worthless because every contract under the cap is out of the money. A
venue-resident protective order is the one exit that does not need us alive.

Spelled here rather than imported, because the engine may not import an
adapter: ``tbot.broker.webull`` is one venue of several this ABC exists to
allow, and an engine that imported it would make the decision path depend on
which venue happens to be installed. The duplication is held in place by
``test_the_protective_config_key_never_drifts_from_the_adapter`` rather than by
memory -- the same arrangement ``base._PROTECTION_STATE_BY_WORD`` already uses
for the venue's status words, and for the same reason.

The spelling matters beyond tidiness: ``config.ENV_OVERRIDES`` auto-generates
``TBOT_PROTECTIVE_ORDERS_ENABLED`` from the ``DEFAULTS`` key, so a name outside
that pattern is *silently* nothing -- the operator sets it, the value is
coerced, stored and shown in the settings table, and no part of the system ever
looks at it.

Absent means off. A config that has never heard of the key is a config from
before this feature existed, and the answer for one of those is not "place
standing sells at the venue".
"""

PROTECTIVE_LIMIT_SLIP_FRACTION = 0.10
"""How far below its stop a protective limit sits when no spread can be read.

A STOP_LOSS_LIMIT and not a STOP_LOSS, because this venue accepts no market
order on an option at all -- and because an unbounded exit on a book whose
options under $0.25 have a median spread of 100% of mid is not a protective
order, it is a donation. So the order carries a limit, and the limit has to be
far enough below the trigger that the order actually fills when it converts.

The measured spread of the contract wins wherever there is one, and it may only
ever *widen* this gap, never narrow it: the book widens as it moves, and the
moment a protective stop fires is exactly the moment the quote that was
measured at entry is least like the quote that is there now. Under-slipping
does not lose a little money, it produces a converted limit resting above the
market -- an order that reports itself WORKING over a position nothing is
actually selling, which is the one failure strictly worse than having no
protective order at all, because nothing goes looking for it.

0.10 of the stop is a **bound, not an estimate**, in the same shape as
``ExitRules.assumed_daily_decay``. R6's ``max_spread_fraction`` is 0.05 of mid,
so the widest contract the risk engine will ever let this account own has a
spread of 5% of mid at entry, and cheaper contracts are wider: the 2026-09-10
live Cboe book, over the 139 contracts passing every risk filter, puts the half
spread at a median 0.88% of entry and a p90 of 1.39% -- a full spread of 2.78%
at the p90 -- while options under $0.25 run to 100% of mid. Two full
worst-permitted spreads is the widest gap that is still recognisably a limit.

**Widening it cannot book a worse price**, which is why the conservative
direction is down rather than up: a marketable sell fills at the best *bid*,
not at its own limit. ``exit_limit`` already carries the same reasoning and the
same measurement for the in-process exit.
"""

STRANDED_AFTER_CYCLES = 5
"""Consecutive open-session cycles of a bid-less quote before a position is
declared stranded rather than unpriceable.

The two are different facts with opposite remedies, and the ladder was told
only the first. "The feed did not price something" is a transient that should
freeze the desk. "Nobody is bidding for this contract" is a property of the
contract, it is permanent, and freezing on it shut the whole desk for the life
of the process -- no mark can ever be restored to a contract nobody bids on.

Five cycles rather than one because lifting the freeze is the loosening
direction. On the 60-second cadence that is five minutes, and the chain
refreshes every 120s, so the condition has to survive at least two independent
fetches of the book before it is believed. Counted only while the market is
open: after the bell a far out-of-the-money book routinely shows no bids at
all, and an overnight count would declare every held contract stranded by
morning.
"""

REMEMBERED_QUOTE_MAX_AGE_S = 900.0
"""How old the engine's own last-seen quote may be before it stops being used.

The exit path's quote fallback is ``app._publish``'s four-snapshot history, and
four is not enough. Counted over every ``chain_summary`` row in both live
ledgers, runs of consecutive *winning* snapshots carrying fewer than 500 usable
contracts against Cboe's 4,510-4,680: **13 cycles** from 2026-09-08T13:30:00Z
(the opening bell, on the one session in this record that held three positions
at once), 7 from 12:24:51Z, 7 from 12:03:47Z, and runs of exactly 4 on 09-09,
09-11 and 09-14 -- each of those three beginning five minutes before the
Opening Drive fires. Six runs of >= 4 in seven sessions, 104 narrow cycles in
total. From the fourth cycle of such a run every entry in the fallback is a
narrow book, and a held contract none of them carries has no quote anywhere in
the process: ``_run_exits`` logged "no quote to sell against" and closed
nothing, on every cycle, including a triggered stop and including the
session-end flatten.

So the engine keeps the last quote the chosen source printed for each contract
the **book holds** -- O(open positions), not O(chain) -- which survives the
snapshot history being flushed.

900 seconds because that is the delay the book already carries, measured four
ways: past it the exit would be priced off a book more than twice as stale as
the freshest one anybody has. It also covers the longest measured narrow run
(13 cycles at 60s) with room, and freshmark's own decay table puts the omitted
theta at $2.40 a contract at 915s against a $15-46 round trip. It is used for a
*spread* and a bid ceiling, never for a theta and never to decide whether a
position is priceable: a remembered quote can make a position sellable, and it
can neither relax a guard nor lift a freeze.
"""

STALE_HELD_QUOTE_FINDING_S = 300.0
"""How old an exit's own quote may get before it is a per-cycle finding.

DESIGN-webull-only-2026-09-27.md section 4.5 (gap F18) and section 4.6, closing
OPEN finding ``engine-3#6``: once Webull is the only chain source, a no-book
outage freezes the app's own cross-snapshot history (``_safe_held_quotes``,
wired to ``app.get_held_quotes``) exactly where it stood, and that layer's own
docstring gives no age bound at all -- it will go on handing back the same
frozen print for as long as no fresher snapshot ever re-quotes the contract.
This engine's own memory (:data:`REMEMBERED_QUOTE_MAX_AGE_S`) does expire, at
900s, but the history layer is consulted *first* (``_held_quote_map``), so a
long outage is priced off the frozen history the whole time, never off the
900s memory.

**This is visibility, not a ceiling** (design decision D1). Freshness may only
ever *add* an exit, never remove one -- refusing to act on a stale mark cost
-$54,470 over 139,000 replayed positions (F10, ``exits.py``) -- so no code here
withdraws a quote, a mark or an exit because of its age. What this bound does
is put a name on a condition that used to have none: once a held position's
exit quote came from the frozen history or this engine's own memory rather
than this cycle's own book, and that layer's own stamp says it is older than
this many seconds -- or carries no stamp at all, in which case "unknown is not
zero" counts it as older than the bound rather than as fresh -- every cycle it
stays that way is said out loud, the same way ``EXIT NOT FILLING`` is.

300s because it is the same horizon the D3 entry clamp uses
(``WEBULL_ENTRY_MAX_AGE_S``) and the same age at which the capability ladder
already reads a Webull-only book DEAD (health.py, 5x a 60s expected gap): a
position held past this point is being priced on data the rest of the system
has already stopped trusting for anything new.
"""

UNFILLED_EXIT_CYCLES = 3
"""Consecutive cycles an exit may be cancelled unfilled before it is a finding.

The non-fill was silent. ``_log_exit`` appends its line to ``closed`` whether
or not the order filled, ``CycleResult.summary`` prints ``EXITS n`` off
``len(self.exits)``, and ``result.exits`` has no other reader in the codebase
-- so a position whose stop fired, whose order came back ACCEPTED with zero
fills, and which was cancelled and re-placed identically on the next cycle,
reported one exit a cycle for ever and looked exactly like a position that was
being closed.

"A clean exit is a failure": the loop has to supervise for silence. Three
cycles rather than one because a single non-fill is ordinary -- the book moves
between the snapshot and the submit -- and three minutes at the 60-second
cadence is still well inside the 20-minute flatten window, so the finding
arrives while an operator can still act on it.
"""

EXIT_ARMS_REASON_MAX_AGE_S = 150.0
"""How old the real exit decision may be and still be named as the reason a lot
closed. Two cycles: a sell decided this cycle or last fills (or is cancelled and
re-placed) inside that. Older, or none, and the shadow row says ``unknown`` rather
than quote a reason that belonged to an earlier decision."""

EXIT_ARMS_OUTBOX_MAX = 400
"""The most shadow writes held back while the ledger cannot be written. The shadow
is evidence, never a reason to grow without bound; past this the oldest are
dropped, counted and said, and the arm that lost one decides again."""

EXIT_ARMS_FLUSH_BUDGET_S = 0.10
"""The most the exit-arms shadow's ledger work may add to ONE cycle, and it is spent
before the standing-sell upkeep and the entries run (EA-2-FOLLOW-1).

The shadow's flush waits for two locks and does a handful of statements. EA-2
waited for the first without limit and checked the cycle's deadline once, before
starting: another thread holding ``write_lock()`` for 2 s stretched a selling cycle
from 0.027 s to 2.012 s (``docs/audit/fix-EA-2-opus-review.md``, concern 1). Now one
budget covers all of it:

* the in-process ``write_lock()`` is waited for at most this long;
* SQLite's own write lock (``BEGIN IMMEDIATE``, taken once for the whole batch so
  no later statement can be made to wait) is waited for with the connection's
  ``busy_timeout`` lowered to what is left of the budget, and put back afterwards;
* the budget is checked before every write, and what is left over waits for the
  next cycle.

A flush that cannot start or finish is a **skipped** flush: counted
(:meth:`Engine.exit_arms_health`), said in the cycle's findings, and the held-back
writes are kept. The one thing no budget can interrupt is a single SQLite statement
already running once the batch's write lock is held; that is a local insert or update
of a few bytes and is the same call the real path's own ledger writes make."""

EXIT_BUDGET_FLOOR_S = 4.0
"""The least time a closing order is ever given, whatever the cycle has left.

An adapter refuses to place an order it cannot also cancel, and the engine was
handing it a budget computed as ``deadline_s - elapsed`` -- negative on any
overrun, clamped to zero, and so an outright refusal to close. Measured 27
times on 2026-09-14 against chain fetches of up to 37.6s on a 30s deadline:
every exit on those cycles was rejected before it reached the venue, stops
included.

Sized from what the adapter needs rather than picked: ``MIN_SUBMIT_BUDGET_S``
(1.0s) to place, plus ``CANCEL_RESERVE_S`` (2.5s) to cancel the remainder,
plus half a second of slack. Deliberately small -- it is a floor for an
overrunning cycle, not an allowance -- and an exit that runs the cycle four
seconds long is strictly better than a stop that is never sent.
"""

EXIT_RETRY_MIN_LEFT_S = 6.0
"""The least of the cycle's deadline that must remain for an in-cycle exit retry (EXIT-FILL).

A retry is never allowed to be the thing that overruns a cycle. It needs the adapter's
``EXIT_BUDGET_FLOOR_S`` (4.0 s: place, cancel, confirm) and two seconds of poll on top, because
a marketable order on the paper venue fills about 1 to 2.5 s after it is placed (an estimate: the
ledger holds no placement time; ``docs/exit-fill.md`` and ``entry-fill-rate-2026-10-13``): with
less than this the poll window is shorter than a fill takes and the order would be placed only to
be cancelled. Checked before the requote and again after it, so a slow read cannot spend the time
the order needed. Under it the exit waits for the next cycle, as it always did.
"""

EXIT_RETRY_BUDGET_MAX_S = 8.0
"""The longest a retry's submit may run: the adapter's own ceiling (``SUBMIT_BUDGET_S``, 8 s).

Held equal to it by ``test_the_retry_budget_ceiling_is_the_adapters`` (the engine may not import an
adapter). A retry is given the largest of 8, 6, 5 and 4 seconds (the floor, ``EXIT_BUDGET_FLOOR_S``)
whose WORST-CASE order-detail calls fit in the room the adapter says the venue's window has left
(``order_query_state``: 30 calls per 60 s on the sandbox, 2 per 2 s in production); with none that
fits there is no retry. A rejected call is a 429, and a 429 on the poll is an order whose fate is
unknown: the retry must never be the thing that exhausts the window.
"""

ENTRY_READ_MIN_LEFT_S = 8.0
"""The least of the cycle's deadline that must remain for the read before a ``long_term`` ENTRY
(LONG-TERM-ENTRY-READ, wave 3, plan row 16): the adapter's own submit ceiling (``SUBMIT_BUDGET_S``, 8 s), held
equal to :data:`EXIT_RETRY_BUDGET_MAX_S` by ``test_the_entry_read_room_is_the_adapters_submit_ceiling``. The read
may block for 5 s (2 s connect, 3 s read) and the order after it needs time to be placed, polled and cancelled;
under this the order goes off the chain row, as it did before the feature (a stated skip, never an error).
"""

LONG_TERM_ENTRY_RESENDS = 1
"""How many times a ``long_term`` entry that the venue finished CANCELLED with no fill is sent again in the same
cycle (LONG-TERM-ENTRY-READ, plan row 16, L-C2). One, pinned by ``test_the_resend_count_is_one``: not a dial. A
re-send needs :data:`EXIT_RETRY_MIN_LEFT_S` of the deadline before the new read and after it, and a submit
budget whose worst-case order-detail calls fit the sandbox window (:meth:`Engine._retry_submit_budget`): the
window is 30 calls per 60 s and a full-length cancelled order uses about 11 to 15 of them, so the re-send is often
refused, and each refusal says why (``long_term: re-send not sent``). It reverses the "cancelled, not chased" rule of
:meth:`Engine._cancel_remainder` for exactly this one case, with a limit that is no longer stale.
"""

VENUE_FILL_KEY_PREFIX = "venue-fill"
"""Namespace for the book key of a fill nobody here submitted.

A submitted fill is keyed on the *decision* --
``entry|2026-09-14|TSLA260916C00385000:buy:1|1|1.22#0:0`` -- and a
discovered fill has no decision to name: the venue knows a client order
id, which is a one-way digest of that key, and nothing can invert it.

So a fill that the ledger cannot resolve back to one of our own keys
(:func:`tbot.storage.trades.order_key_for`) is booked under
``"venue-fill|{venue}|{order id}|{leg}"`` instead. That string can never
collide with an engine key, which always begins ``entry|`` or ``exit|``
followed by a market date, and it is deterministic in the venue's own
identifier -- so the same fill discovered on ten consecutive cycles, and
again after a restart, is one fill.
"""


@dataclass(frozen=True, slots=True)
class DiscoveredBooking(PlacedOrder):
    """A discovered order as it is handed to the ledger: with the book's keys.

    ``record_order`` files each fill under
    ``"{idempotency_key}:{leg}:{quantity:g}"``, which is the key the submit
    path books under (``Portfolio.apply_order``). Discovery does not book
    under that key: it books the *delta* of a venue's cumulative fill under
    ``"{base}:{leg}:{cumulative}"`` (see :meth:`Engine._book_discovered`). The
    two disagreed, and on 2026-09-22 three refuters reproduced what that cost:
    PARTIAL_FILLED 1 of 2 then FILLED 2 of 2 wrote the second delta under the
    first's ``{base}:0``, where ``ON CONFLICT DO NOTHING`` dropped it -- the
    book held 2, the ledger 1 -- and any restart replayed ``{base}:0``, which
    ``_unbooked_deltas`` reads as "the whole cumulative is booked", so a
    remainder reported after the restart was never booked at all. Book 1,
    Webull 2, and exits sized off the book.

    So the keys the book actually used travel with the order, one per leg,
    ``None`` for a leg this booking did not apply. ``record_order`` writes
    exactly those, and ``rebuild_portfolio`` replays exactly what the live book
    holds. A subclass rather than a field on ``PlacedOrder`` because it is a
    fact about one booking, not about orders.
    """

    fill_keys: tuple[str | None, ...] = ()


_GATE_FIRST_FAULTS: set[str] = set()
"""The causes of a gate-first fault this process has already logged (``"<type>: <message>"``): one traceback per
cause per process, never one per cycle."""


_ENTRY_READ_FAULTS: set[str] = set()
"""The causes of an entry-read fault this process has already logged: one traceback per cause per process."""


@dataclass(frozen=True, slots=True)
class _EntryRead:
    """What :meth:`Engine._entry_read` decided for one ``long_term`` entry candidate (LONG-TERM-ENTRY-READ).

    ``action``: ``"book"`` send the chain row's own intent (``intent``, which may carry the ``entry_read``
    record), ``"fresh"`` send ``intent`` (priced off the read; ``decision`` and ``ctx`` are the rules' verdict on
    it), ``"refuse"`` send nothing (``decision`` is the refusal and ``intent`` the intent it was struck on).
    ``note`` is the routine text for ``result.errors``, ``fault`` the one non-routine text, ``why`` a plain reason,
    ``budget_s`` the submit budget a re-send was given, ``record`` the ``meta.long_term.entry_read`` dict."""

    action: str
    intent: OrderIntent
    record: dict
    decision: RiskDecision | None = None
    ctx: RuleContext | None = None
    note: str | None = None
    fault: str | None = None
    why: str | None = None
    budget_s: float | None = None


def _finite_or_none(value: object) -> float | None:
    """``value`` as a float when it is a finite number, else ``None`` (a record never carries NaN)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def _open_lot_right(occ_symbol: object) -> str:
    """The option right (``"C"`` or ``"P"``) of an open lot's contract, or ``UNKNOWN_RIGHT`` when its OCC symbol
    cannot be read (R22's input; unknown is not "no lot"). Never raises."""
    try:
        right = parse_occ_symbol(str(occ_symbol))[2]
    except Exception:
        return UNKNOWN_RIGHT
    return right if right in ("C", "P") else UNKNOWN_RIGHT


def _as_booked(order: PlacedOrder, base: str, fills: list[Fill],
               fill_keys: list[str | None]) -> DiscoveredBooking:
    """``order`` as discovery booked it: under ``base``, carrying its keys."""
    values = {f.name: getattr(order, f.name)
              for f in fields(PlacedOrder) if f.init}
    values.update(idempotency_key=base, fills=list(fills),
                  fill_keys=tuple(fill_keys))
    return DiscoveredBooking(**values)


ROUTINE_CYCLE_NOTES = (
    "inside the session-end flatten window",
    "signal desk: ",
    "signal desk (paper-only",
    # GA-B1 (21 Nov 2026): the notes the engine's own producers write on every healthy cycle. Each
    # stem is read off its producer by `tests/test_a_normal_cycle_note_was_drawn_red.py` (with
    # `ast`, not typed there), so a producer that changes its wording fails that test.
    "no news cluster above the",                  # compute/marketview.py, build_view
    "expiries read cheap only because of",        # compute/marketview.py, the realised-vol guard
    # shadow_learning/compute/opening_drive.py, the chart gate's record-only VETO note. Anchored on the
    # veto words and not on its closing "the drive goes ahead": the "chart could not be read" note ends
    # with the same words and is a feed gap, which stays a cycle error (review M5, 21 Nov 2026).
    "would have vetoed this",
    "long_term: proposed ",                       # app._long_term_intents, say()
    "long_term: not ordered, ",
    "long_term: no order, ",
    "long_term: no contract",
    # LONG-TERM-ENTRY-READ (wave 3, plan row 16): the four ROUTINE notes of the entry read and its one
    # re-send. Each stem is read off its producer (`Engine._entry_read`, `_resend_not_sent`) by
    # `tests/test_long_term_entry_read_notes.py` with `ast`, not typed there. The one FAULT text of the
    # feature, `ENTRY READ FAILED: ...`, is NOT here on purpose: a fault in our own code is drawn red.
    "long_term: entry read gave nothing, priced off the chain row",
    "long_term: refused on the fresh quote",
    "long_term: re-send after a cancel with no fill",
    "long_term: re-send not sent",
    # LONG-TERM-PROFIT-FLOOR (fix round, 24 Nov 2026): the pause after a floor sale. Read off its producer (the entry loop of
    # `Engine.tick`) by `tests/test_long_term_profit_floor_rebuy.py` with `ast`.
    "long_term: paused, a lot was sold by the profit floor",
    # LONG-TERM-STOP-COUNT (24 Nov 2026): the two notes of the stop gate (`Engine._long_term_stop_hold`, read in the entry loop of
    # `Engine.tick`), after the floor's stem, in the same order as `tbot.web.api.NORMAL_CYCLE_NOTES`. Read off the producer with `ast`
    # by `tests/test_long_term_stop_count.py`.
    "long_term: halted for the day, ",
    "long_term: paused, a lot was stopped out ",
    # G-W (6 Dec 2026): a refusal or a pass of the F2 entry gate (the entry-gate module's NOTE_PREFIX, after `long_term: `),
    # in the same order as the other list. The gate's fault text `F2 GATE FAILED` is NOT listed: red on purpose.
    "long_term: F2 gate: ",
)
"""Entries this engine puts on ``CycleResult.errors`` that are not failures.

``tick`` has one list to record on, so declining to open inside the
session-end flatten window (this module, below) lands beside a genuine
exception -- and that is the exit rules working exactly as designed, on every
cycle of the last twenty minutes of every session. ``summary()`` used to count
all of ``errors`` for its ``errors N`` token, so that token lit on every open-
market cycle: measured live, 60 of 60 recent cycles carried it, 16 of them
with ``errors: []`` underneath. An operator greps the log, not the API, and a
token that is never zero cannot be used as a signal.

Must be kept identical to ``tbot.web.api.NORMAL_CYCLE_NOTES``, which classifies
the same list for ``/api/cycles`` and cannot be imported here -- ``api.py``
imports :class:`CycleResult` from this module, so the reverse import would be
circular. Matched on the engine's own wording rather than on a code, because
the engine has no code to give: if either sentence ever changes without the
other, an entry goes back to being counted as an error, which is the safe
direction for the two lists to drift apart in.

The two ``"signal desk"`` patterns are the live signal desk's own
(:mod:`tbot.shadow_learning.compute.signal_desk`, appended by the injected ``propose``
callable), and they are its two ROUTINE, every-cycle shapes of "here is what
each signal read" rather than a fault. Both carry the trailing colon-and-space
or the open paren deliberately, so neither matches the desk's own outright
failure, worded differently on purpose -- ``"signal desk crashed: ..."`` --
so that one specific case still counts: the desk no longer working at all is
exactly the kind of thing this token should still light for.
"""

ROUTINE_CYCLE_PATTERNS = (
    r"^macd_rsi: (?:call|put) signal \S+: (?:no order|not ordered|proposed )",
)
r"""Routine notes that need a pattern, not a substring (GA-B1, 21 Nov 2026), as regular-expression
text, matched with ``re.search``.

The MACD/RSI proposer's account of each signal is ``macd_rsi: <call|put> signal <key>: not ordered, ...``
(or ``no order, ...`` or ``proposed ...``), where the key is an ISO stamp and the side
(``2026-11-20T10:31:00-05:00|call``: it HAS colons, so it is matched as ``\S+``, not ``[^:]+``). It shares
its ``macd_rsi: `` prefix with the proposer's own exception note, ``macd_rsi: <ExceptionName>: ...``, which
is a real fault and must stay an error. A substring on ``macd_rsi: `` would hide the fault; the pattern
needs the side, `` signal <key>: `` and one of the three routine verbs. Must be kept identical to
``tbot.web.api.NORMAL_CYCLE_PATTERNS`` (hunk H7)."""


def _is_routine_cycle_note(entry: str) -> bool:
    return (any(pattern in entry for pattern in ROUTINE_CYCLE_NOTES)
            or any(re.search(pattern, entry) for pattern in ROUTINE_CYCLE_PATTERNS))


@dataclass(frozen=True, slots=True)
class CoolOff:
    """A contract the entry loop will refuse on this tick because it was just closed.

    DRIVE-NEXT-BEST, round 2 (13 Oct 2026). After a profitable sale a contract sits on a
    ``reentry_after_profit_cooloff_minutes`` re-buy window, after a loss on the cooling-off
    window; the entry loop refuses it ("no entry in ...") and the cycle ends. A proposer that
    nominated it anyway spent its one nomination on a certain refusal while the next-best
    contract sat unexamined, so the engine publishes the answer BEFORE the proposer runs
    (:attr:`CycleResult.cooled_off`), computed by the very functions the entry loop asks.
    """

    kind: str
    """``"profit"`` (sold flat for a reason in ``COOLOFF_AFTER_PROFIT``) or ``"loss"``."""
    free_at: dt.datetime | None
    """When the contract is free again, an aware wall-clock time capped at the session's close,
    or ``None`` when it cannot be said (no session on the date)."""
    detail: str = ""


@dataclass(slots=True)
class CycleResult:
    """What one tick did. Everything is recorded, including doing nothing."""

    at: dt.datetime
    level: Level
    market_open: bool
    news_items: int = 0
    clusters: int = 0
    top_confidence: float = 0.0
    chain_contracts: int = 0
    candidates: int = 0
    decisions: list[RiskDecision] = field(default_factory=list)
    orders: list[PlacedOrder] = field(default_factory=list)
    exits: list[str] = field(default_factory=list)
    discovered: list[str] = field(default_factory=list)
    """What the venue reported that this process had not booked, one line each.

    Both outcomes: a fill taken into the book, and a fill the book refused. They
    share a list because they are one question -- "what does the venue know that
    we did not?" -- and separating them would let the refusals be rendered as a
    count while the interesting half is the sentence.

    Every line is also appended to :attr:`errors`, which is what
    ``app._record_refusals`` writes to the rejection table, so a discovery is
    durable rather than living in a list that dies with the process.
    """
    venue_mismatches: list[str] = field(default_factory=list)
    """Open positions this process's broker is not the venue for, one line each.

    The record of 2026-09-22, written while it is happening instead of
    reconstructed afterwards. A launchd edit dropped ``TBOT_ALLOW_WEBULL``, the
    process fell back to the in-process ``SimulatedBroker``, and for fourteen
    hours it held a book of Webull positions with nothing anywhere saying the
    two did not match. At 09:32:41 the theta exit fired and the simulator
    filled three sells the venue never saw.

    Every line is **also** appended to :attr:`errors`, exactly as
    :attr:`discovered` is and for the same reason: ``app._record_refusals``
    writes ``errors`` to the rejection table, so the finding is durable and
    reaches ``/api/blockers`` rather than living in a list that dies with the
    process. This field exists on top of that so :meth:`summary` can render it
    in capitals beside ``VENUE HALTED`` -- it is the same class of fact, a
    position that cannot be closed by the thing holding the book.

    Written once a cycle by :meth:`Engine._check_venue_interlock`, immediately
    after ``reconcile`` and before any exit or entry, because "reconcile with
    the venue before any new decision" is what it enforces.
    """
    errors: list[str] = field(default_factory=list)
    truncated: bool = False
    elapsed_s: float = 0.0
    venue_halt: str | None = None
    """Why the venue could not be reached on this cycle, or ``None``.

    Set when the desk was stopped because the venue is unreachable, which is the
    one condition that stops *exits* as well as entries. It is a separate field
    from ``errors`` because the dashboard has to alarm on it specifically: an
    open position during a halt stays open and cannot be closed, and a panel
    that renders that as one more grey line in a list of cycle errors is a panel
    that looks calm while a position is stranded.

    ``None`` for every broker that is this process. See
    :func:`tbot.ops.health.venue_halt_reason`.
    """
    drawdown_halt: str | None = None
    """Why no position was opened on this cycle, when the float is drawn down.

    A separate field from ``venue_halt`` because they are opposite failures and
    the difference is the whole point. The venue halt stops entries *and* exits,
    because the venue cannot be reached at all. This one stops entries only: the
    venue is reachable and the desk is choosing not to add risk, so the exit
    stage runs exactly as it would on any other cycle.

    Set on every cycle the halt stands, whether or not it was armed on this one,
    so the record of the session says the desk was shut rather than merely
    saying nothing was bought.
    """
    signal_readings: list[tuple[str, str, float, bool]] = field(default_factory=list)
    """``(tag, direction, confidence, cleared_the_bar)`` for every signal read.

    Including -- especially -- the readings BELOW the acting threshold, which are
    the overwhelming majority. They are claims about where the underlying goes
    next, and grading them costs nothing and risks nothing, which is how a bot
    making three round trips a day can still gather graded facts between
    trades.

    How many is a MEASURED number, and it is small. Readings arrive in bursts
    of consecutive one-minute cycles and overlap on the grading horizon, so
    only the non-overlapping ones count as independent. An earlier version of
    this docstring promised hundreds of independent facts from one
    session; that was a theoretical ceiling, never measured. On
    2026-09-28 ``/api/learning`` reported 39 observations in total, and no
    category was at its floor of 30 independent observations
    (``tbot.learning.learned_rate``; ``docs/audit/DESIGN-learning-speedup-
    2026-09-27.md`` F4-F5 measured the busiest tag at a handful a day). Below
    that floor a statistic is reported as insufficient, never as a finding.
    """

    signal_desk_features: list[dict] = field(default_factory=list)
    """One ``signal_desk_decision_features`` row-dict per directional ``signal_desk`` reading
    this cycle (SIGNAL-DESK-MAXIMAL-CAPTURE, 13 Nov 2026) -- the identical universe
    :attr:`signal_readings` already collects, filled in by
    :func:`tbot.shadow_learning.compute.signal_desk.propose_signal_desk`'s own
    ``decision_features_out`` parameter. Written once a cycle by
    ``Application._record_signal_readings`` through
    :func:`tbot.storage.signal_desk_features.record_signal_desk_decision_features`, keyed
    ``(cycle_at, signal_name)`` so two or more signals firing the same cycle each get their
    own row rather than one overwriting the other.
    """

    priced_candidates: list[tuple[OrderIntent, RiskDecision]] = field(default_factory=list)
    """Every candidate this cycle actually priced and ran through the risk
    rules, in ranked order, paired with the decision that was struck.

    Populated in the same loop that submits orders, from the same ``intent``
    and the same ``decision`` -- never a second, separate pricing pass. Read by
    ``tbot.learning.shadow`` from ``Application._record_shadow_loop`` (outside
    the ingest deadline, after this cycle has already decided) to record what
    the bot would do, including candidates the risk rules refused. It is not
    only the intents that became orders: ``decision.allowed`` says which of
    these were refused and by which rule, and that is exactly the distinction
    the shadow loop exists to keep.

    Every ``OrderIntent`` here, allowed or refused, so a component that reads
    only the traded ones would silently drop every refusal -- the same
    survivorship-bias mistake the option-book recorder was written to avoid at
    the contract level.
    """
    long_term_alternatives: GateFirstAlternatives | None = None
    """The alternatives to this cycle's live ``long_term`` pick, handed over by the proposer
    (``app._long_term_intents``) ONLY while the gate-first record is on (LONG-TERM-GATE-FIRST-SHADOW, wave 3,
    row 17), else ``None``. Consumed and RELEASED (set back to ``None``) by :meth:`Engine._gate_first_look`
    after the entry loop, so up to 41 intents with their quotes do not ride along on a result the dashboard
    keeps. Never in :attr:`priced_candidates`, :attr:`decisions` or :attr:`errors`."""
    long_term_gate_first: GateFirstLook | None = None
    """What a gate-first picker would have picked this cycle (the first contract, in the live picker's own rank
    order, that passes every risk rule), or ``None``: the record is off, no ``long_term`` candidate was priced,
    or the walk raised. RECORD ONLY: written by :meth:`Engine._gate_first_look` after the entry loop, read once
    by ``Application._record_shadow_loop``, which writes it to ``long_term_gate_first``. Nothing in the engine
    reads it back."""
    consecutive_loss_halt: str | None = None
    """Why no position was opened, when the bot has bled for N days running.

    Its own field beside ``drawdown_halt`` rather than folded into it, because
    they are different conditions with different remedies and different clear
    commands. One says "half the float is gone"; this one says "the float is
    not yet halved and the *shape* of the last two sessions says it is going
    to be". An operator who saw them as one line could not tell which command
    to run, and running the wrong one lifts nothing.

    Both stop entries and neither stops exits. See
    :mod:`tbot.risk.losing_streak`.
    """
    cooled_off: dict[str, CoolOff] = field(default_factory=dict)
    """``{occ: CoolOff}``: the contracts this cycle's entry loop will refuse for a re-buy
    cool-off (DRIVE-NEXT-BEST, round 2).

    *Writer:* :meth:`Engine.tick`, once, after the exits have run (a contract sold in this very
    tick is in it) and before ``propose``, from :meth:`Engine.cooled_off` at the tick's own
    clock. *Reader:* the opening drive's selection (``app._opening_drive_intents``), which
    removes these contracts from its candidate set BEFORE ranking. Not persisted: the engine's
    own memory behind it is seeded from the ledger at boot. Empty on a cycle that returns
    before the proposer, and for every proposer that does not read it.
    """

    @property
    def traded(self) -> bool:
        return bool(self.orders)

    @property
    def rejections(self) -> list[str]:
        return [code for d in self.decisions for code in d.reason_codes]

    @property
    def venues(self) -> list[str]:
        """Every venue this cycle's orders went to, sorted, without repeats.

        Usually exactly one. More than one is not something to average away:
        the operator's requirement is that a trade says where it happened, and
        a cycle that reports "webull" while one of its orders went somewhere
        else is a statement that is false about that order.
        """
        return sorted({o.venue or VENUE_UNKNOWN for o in self.orders})

    def summary(self) -> str:
        if not self.market_open:
            return f"{self.at:%H:%M:%S} {self.level}: market closed"
        bits = [
            f"{self.at:%H:%M:%S} {self.level}",
            f"news {self.news_items}/{self.clusters}",
            f"chain {self.chain_contracts}",
            f"cand {self.candidates}",
        ]
        if self.exits:
            bits.append(f"EXITS {len(self.exits)}")
        if self.discovered:
            # In capitals, like the halts. A fill arriving from the venue that
            # this process did not place is either a restart recovering itself
            # or something nobody here decided, and both are worth a glance at
            # the line rather than a number in a panel.
            bits.append(f"VENUE FILLS {len(self.discovered)}")
        if self.orders:
            # `ORDERS 2` was the entire record a trade left in the log: no
            # symbol, no price, and nothing saying which venue took it. The
            # venue is the operator's explicit ask, and `+` joins them when one
            # cycle spanned more than one rather than picking the first.
            bits.append(f"ORDERS {len(self.orders)} @{'+'.join(self.venues)}")
        elif self.rejections:
            bits.append("rejected " + ",".join(sorted(set(self.rejections))))
        if self.venue_halt:
            # First among the trailing flags and in capitals, because it is the
            # only one that means an open position cannot be closed.
            bits.append("VENUE HALTED")
        if self.venue_mismatches:
            # Beside it, and for the same reason: a position whose venue is not
            # this broker's cannot be closed by this process either, and the
            # failure is quieter -- the venue answers, the book looks healthy,
            # and the sell goes to the wrong place.
            bits.append(f"VENUE MISMATCH {len(self.venue_mismatches)}")
        if self.drawdown_halt:
            bits.append("DRAWDOWN HALT")
        if self.consecutive_loss_halt:
            bits.append("LOSING STREAK HALT")
        real_errors = [e for e in self.errors if not _is_routine_cycle_note(e)]
        if real_errors:
            bits.append(f"errors {len(real_errors)}")
        if self.truncated:
            bits.append("TRUNCATED")
        return "  ".join(bits)


def _no_fallback_quotes(_missing: list[str]) -> dict:
    """No fallback. An engine built without one behaves exactly as before."""
    return {}


TRAIL_SIGMA_MAX_RETURNS = 240
"""How many consecutive-minute returns :class:`MinuteSpotSigma` keeps.

Four hours' worth at one return a minute -- past :attr:`ExitRules.
max_hold_hours_ceiling` (4.0h), so no position this engine ever holds can
need a longer memory than this to have its whole life inside the sample.
Bounded rather than unbounded so a multi-day process does not grow this list
forever; the sample floor (:attr:`ExitRules.trail_min_sample`, 30) is by far
the more binding limit in practice.
"""


class MinuteSpotSigma:
    """The engine's own record of one 1-minute return per Eastern minute.

    DESIGN-live-trail-2026-09-28.md section S3: the live trail's ``sigma_1m``
    comes from this, never from the research replay's precomputed bars and
    never from :class:`SpotTrail`. ``SpotTrail`` answers "which way has the
    underlying moved over the last 15 minutes" and is fed every reading
    regardless of which calendar minute it fell in; it is also shared with
    the Strategy Lab (one copy of that predicate). This answers a different
    question -- "how noisy has one minute of this underlying been, in
    minutes that actually followed one another" -- and section S3 draws it
    from the live engine's own record alone.

    **Only a consecutive pair of minutes is ever differenced.** A gap of any
    length -- a missed cycle, an outage, the close, the overnight or weekend
    gap -- breaks the chain: the reading that follows a gap starts a new
    chain rather than being differenced against whatever was last seen
    before it. Counting a return across a gap would price a weekend's whole
    drift as one minute's noise and hand :func:`tbot.risk.exits.
    trail_distance` a number many times too large.

    **A source change breaks the chain too, exactly like a gap.** ``note``
    takes the book's own ``ChainSnapshot.source`` alongside the reading --
    the same tag :class:`SpotTrail` carries per point via :meth:`SpotTrail.
    tag_last`, added there for the identical reason (VAL-3 survivor 4:
    ``test_a_trend_straddling_a_webull_cboe_flip_extended_a_hold``).
    Differencing a real-time Webull print against the prior cycle's
    15-minute-delayed Cboe one (or the reverse) would price a stale book's
    whole delayed move as one minute's noise, many times the size a genuine
    one-minute return could be, and hand that manufactured volatility
    straight to :func:`tbot.risk.exits.trail_distance`. A reading with no
    source stated (``None`` -- a caller that has not been updated to pass
    one) is treated as matching whatever the chain's last source was, so a
    caller that never states a source keeps behaving exactly as it always
    did; a source change is only ever detected between two readings that
    both *state* one. See
    ``test_a_source_flip_counted_as_a_one_minute_return``.

    In memory only (sections S3 and S5): a restart starts the sample over at
    zero, and :meth:`sigma_1m` reports ``(None, 0)`` -- unknown, never zero
    -- until thirty consecutive-minute returns have been rebuilt, exactly
    the sample floor :func:`tbot.risk.exits.trail_distance` itself enforces.
    """

    __slots__ = ("_last_minute", "_last_price", "_last_source", "_returns")

    def __init__(self) -> None:
        self._last_minute: dt.datetime | None = None
        self._last_price: float | None = None
        self._last_source: str | None = None
        self._returns: list[float] = []

    def note(self, spot: object, now: dt.datetime, *,
            source: str | None = None) -> None:
        """Record one *fetched* spot reading -- never a reused one.

        The one caller, :meth:`Engine.tick`, notes this only on a cycle that
        actually fetched the chain, right beside where it feeds
        :attr:`Engine.spot_trail` -- re-noting a reused snapshot would count
        a flat, closed market as a dense run of zero-return minutes and
        manufacture a sigma of zero, which is the optimistic direction
        "unknown is not zero" forbids.

        Only the last reading inside a given Eastern minute counts: a second
        reading in the same minute (a faster cadence, or a retried cycle)
        updates the price kept for that minute rather than starting a new
        one, so it is never counted as its own return.

        ``source`` is ``ChainSnapshot.source`` (N1, fix-TRAIL-1-round2-
        required.md). Two *stated* sources that differ between the previous
        minute and this one break the chain exactly like a calendar gap --
        see the class docstring. ``None`` (no source stated) never itself
        counts as a change: it matches whatever the other side of the pair
        was, so a caller that does not pass one keeps the behaviour this
        class had before the parameter existed.
        """
        try:
            price = float(spot)                      # type: ignore[arg-type]
        except (TypeError, ValueError):
            return
        if price != price or price <= 0:              # NaN, zero, negative
            return
        minute = now.astimezone(ET).replace(second=0, microsecond=0)
        if self._last_minute is not None and minute == self._last_minute:
            self._last_price = price
            self._last_source = source
            return
        same_source = (self._last_source is None or source is None
                       or self._last_source == source)
        if (self._last_minute is not None and self._last_price is not None
                and self._last_price > 0 and same_source
                and minute == self._last_minute + dt.timedelta(minutes=1)):
            self._returns.append(math.log(price / self._last_price))
            if len(self._returns) > TRAIL_SIGMA_MAX_RETURNS:
                del self._returns[:-TRAIL_SIGMA_MAX_RETURNS]
        # else: not consecutive (a gap, a source flip, or this is the very
        # first reading)
        # -- the chain breaks here and starts fresh from this reading,
        # exactly what section S3 requires.
        self._last_minute = minute
        self._last_price = price
        self._last_source = source

    def sigma_1m(self) -> tuple[float | None, int]:
        """Sample stdev of the recorded 1-minute log returns, and the count.

        ``(None, n)`` below two returns -- unknown is not zero, and a single
        return has no spread to measure. The sample floor itself
        (:attr:`ExitRules.trail_min_sample`) is enforced by
        :func:`tbot.risk.exits.trail_distance`, not here, so this always
        reports the true count: freezing early would hide how close the
        sample is to clearing the floor.
        """
        n = len(self._returns)
        if n < 2:
            return None, n
        mean = sum(self._returns) / n
        variance = sum((x - mean) ** 2 for x in self._returns) / (n - 1)
        return math.sqrt(variance), n


@dataclass
class Engine:
    """Wires the pieces into one tick.

    Collaborators are injected as callables so the whole cycle can be exercised
    offline. Nothing here reaches the network directly.
    """

    ladder: CapabilityLadder
    portfolio: Portfolio
    broker: Broker
    config: dict
    fetch_news: Callable[[dt.datetime], list[NewsItem]]
    fetch_chain: Callable[[dt.datetime], ChainSnapshot | None]
    propose: Callable[[ChainSnapshot, list[NewsCluster], CycleResult], list[OrderIntent]]
    marks: Callable[[], dict[str, float]] = dict
    held_quotes: Callable[[list[str]], dict] = _no_fallback_quotes
    """Quotes for held contracts the winning snapshot does not carry.

    Defaults to nothing, so an engine constructed without it behaves exactly as
    before. See :meth:`_safe_held_quotes` for why the exit path needs it.
    """
    held_reads: Callable[[list[str]], HeldReadResult] | None = None
    """The in-cycle read of the held contracts that have no fresh chain quote, or ``None``.

    HELD-WATCH-ACT (17 Nov 2026, paper account only). ``None`` (the default, and every
    construction that does not name it: the tests, the lab, a replay, a reporting process, any
    host whose ``held_read_mode`` is ``off`` or pinned off) means the exit stage is exactly what it
    was. When wired (``app.build`` hands in a :class:`~tbot.data.webull_held_read.HeldReader`,
    only for a mode other than ``off`` and never on a prod profile), :meth:`_run_exits` asks it
    ONCE per cycle, just before the exit stage, for the ``long_term`` lots whose chain quote is
    missing or older than the exits' own fresh-bid bound, and in mode ``act`` prices those lots'
    exits off what comes back (:meth:`_held_read_picks`).

    **Writer:** the :class:`HeldReader`, which sends one batched request on the shared Webull
    reader and the shared request window. **Reader:** :meth:`_run_exits`, into the SAME
    ``long_term_exits.decide`` and the SAME order path as every other exit -- there is no second
    way to send an order. **Across a restart:** nothing is remembered and nothing needs to be: the
    first cycle's read asks again. **Which venue:** only a lot this broker is the venue for
    (:meth:`_venue_refusal`) is read.
    """
    entry_reads: Callable[[list[str]], HeldReadResult] | None = None
    """The in-cycle read a ``long_term`` ENTRY is priced off, or ``None`` (LONG-TERM-ENTRY-READ, wave 3, plan row 16).

    A SECOND :class:`~tbot.data.webull_held_read.HeldReader` (``app._build_entry_reader``), over the same Webull
    reader and the same option-snapshot window as :attr:`held_reads`, built apart so it does not depend on
    ``held_read_mode``. ``None`` (mode ``off``, a prod profile, a reporting process, no Webull reader, and every
    construction that does not name it: the tests, the lab, a replay) leaves the entry loop exactly as it was.
    **Writer:** the reader, one batched request for ONE contract, counted on the shared window before it is sent.
    **Reader:** :meth:`_entry_read`, once per allowed ``long_term`` candidate per cycle, into the same
    ``evaluate`` and the same ``broker.submit`` as every entry: there is no second way to send an order.
    **Across a restart:** nothing is remembered and nothing needs to be. **Venue:** a candidate whose book is
    the one named by :attr:`entry_read_book_source`, on a paper profile only."""
    entry_read_book_source: str | None = None
    """The name of the chain book an entry read is allowed for (``"webull_chain"``; ``app.build`` passes it: the
    engine may not import the reader). ``None`` means no read is allowed: a missing lock is off."""
    fetch_bars: Callable[[dt.datetime], Any] | None = None
    """The CLOSED 1-minute bars of the underlying the chart-reading exit reads, or ``None``.

    PROFIT-TURN (13 Oct 2026). A callable ``now -> BarSeries | None``: ``app.build`` hands in the
    Webull bar book's ``trading_series("1m", now)`` -- the book the opening drive already reads,
    no new provider and no new request -- and only while that book is the one that decides
    (mode ``on``). ``None`` (the default, and every construction that does not name it: the
    tests, the lab, a replay) means the rung has no chart to read and fires nothing. The engine
    re-applies what a trading reader must: regular session only, a bar closed only once its
    whole minute has passed, and a book more than one bar behind is no book
    (:meth:`_trend_closes`).
    """
    macd_rsi_exit: Callable[[Any, dt.datetime], MacdRsiExitVerdict | None] | None = None
    """The MACD/RSI strategy's reading of ONE held position, or ``None``: ``(position, now) ->
    MacdRsiExitVerdict | None``. The engine does not know a lot's origin; this hook does.

    MACD-RSI (18 Oct 2026); the four things CLAUDE.md asks be named. *Writer:* the app's producer
    closure (``tbot.app._macd_rsi_exit_hook``), called once per held position per cycle in the
    exit stage and only while ``ExitRules.macd_rsi_exit_enabled``; it answers ``None`` for a
    position another strategy opened. *Reader:* :meth:`_macd_rsi_verdict`, which hands the answer
    to ``should_exit(macd_rsi_exit=...)`` (the ``MACD_RSI`` rung fires on nothing else) and into
    the exit look (``last_exit_look``, hence ``/api/positions``' ``exit_detail``). *Across a
    restart:* nothing is kept -- the verdict is recomputed from the closed five-minute bars every
    cycle -- so a lot carried over a restart is read exactly as before it. *Which venue:* the hook
    is handed the position itself, which carries its venue and its own fill time. ``None`` (the
    default, and every construction that does not name it) means the rung has no producer and
    fires nothing. A hook that raises is "no verdict this cycle": it never stops the exit stage.
    """
    macd_rsi_take_profit: Callable[[Any], float | None] | None = None
    """The profit target, in dollars a contract, of ONE held position if the MACD/RSI strategy
    opened it, else ``None``: ``position -> float | None``. The engine does not know a lot's origin.

    MACD-RSI (18 Oct 2026; the operator: "if it sees $30 or $40, it has to sell it"); the four
    things CLAUDE.md asks be named. *Writer:* the app's closure over the same lot map as
    :attr:`macd_rsi_exit` (``tbot.app``), read once per held position per cycle in the exit stage.
    *Reader:* :meth:`_rules_for_position`, which gives THAT position's ``should_exit`` the existing
    quick-profit tier at this many dollars (``exits.profit_target_rules``) -- replacing the global
    tier for that lot only, with all its safeguards (a fresh quote, a PRINTED bid, the tick
    rounding; the reason is that tier's own and its detail names the dollars). *Across a restart:* nothing is kept; the
    app's map is rebuilt from the ledger and the target re-read every cycle. *Which venue:* the
    hook is handed the position, which carries its venue. ``None`` (the default, and every
    construction that does not name it) leaves every lot's rules exactly as they were; a hook
    that raises, or answers anything but a finite positive number, is ``None``; a PROD profile
    never consults it (the tier is paper-only, CLAUDE.md section 4).
    """
    exit_requote: Callable[[str], ExitRequote | None] | None = None
    """Re-read ONE held contract's quote for an in-cycle exit retry, or ``None``.

    EXIT-FILL (13 Oct 2026). ``app.build`` hands in a closure over the Webull chain builder's
    ``refresh`` (one batched option request, on the scan's own rate ledger, never waited for) and
    only while ``exit_retry_max_in_cycle`` is above zero and this is not a reporting process.
    ``None`` -- the default, and every construction that does not name it: the tests, the lab, a
    replay, a prod profile -- means a retry is priced off the cycle's own book. It never raises
    into the engine (a raise is caught and the cycle's book is used), and an answer that is one
    sided, crossed, unstamped or OLDER than the quote already in hand is not used.
    """
    long_term_lot: Callable[[Any], bool] | None = None
    """Is this held position the long-term strategy's own, or ``None``: ``position -> bool``.

    LONG-TERM (27 Oct 2026). The engine does not know a lot's origin; this hook does
    (``app.py``'s closure over ``tbot.paper_trading.storage.long_term_log.LongTermLog.lot_side``, ``True`` only
    when EVERY lot of the position was opened by this strategy). *Reader:* ``_run_exits``'s one
    dispatch branch -- ``True`` routes the position to ``tbot.paper_trading.risk.long_term_exits.decide``
    INSTEAD of ``should_exit``; ``False`` or ``None`` (the hook answering it, raising, or not
    being wired at all) takes the ``should_exit`` branch exactly as before, so a switched-off or
    hand-built process is byte for byte the engine that existed before this field.
    ``test_should_exit_was_not_changed_for_a_lot_the_long_term_strategy_did_not_open`` is the
    guard. A hook that raises is read as ``False``: it never stops the exit stage, and the
    conservative answer for "cannot tell" is the ordinary, heavily-tested path, not the new one.
    """
    long_term_trades_today_fn: Callable[[dt.datetime], int] | None = None
    """Entries the long-term strategy has filled today, or ``None``: ``now -> int``.

    LONG-TERM (27 Oct 2026). Read once per candidate inside :meth:`_account_state` (the same call
    every OTHER proposer's candidate already goes through -- CLAUDE.md section 4, "account state
    is recomputed for every candidate, never once per tick") and published as
    ``AccountState.long_term_trades_today``, R20's own input. ``None`` -- the default, and every
    construction that does not name it -- leaves that field at its dataclass default, 0, which a
    daily cap of 0 does not refuse (R20 is itself a no-op for any OTHER candidate, so this never
    matters for them). A hook that raises is read as 0: a producer failure must not manufacture a
    refusal nothing measured.
    """
    refresh_promoted_strategies: Callable[[], dict[str, str]] | None = None
    """Re-read every strategy's tier straight from the settings table, or ``None``.

    TIER-PROMOTION-LIVE (8 Nov 2026; audit 2026-11-07 section 3.1). ``promoted_strategies``
    previously read only ``self.config``, which is a boot-time snapshot: ``app.build`` applies
    the settings-table overlay exactly once, before an ``Engine`` is ever constructed, and
    nothing before this rebuilt it. So a demotion written to the settings table while this
    process was already running had no effect until the next restart -- the live risk gap the
    audit named, and the opposite of what the property's own docstring (before this change)
    implied. *Writer:* ``app.build``'s closure over the SAME ``settings``/``ConfigTable``
    instance and the SAME ``apply_overlay`` boot already calls, re-run fresh on every access
    rather than once. *Reader:* :attr:`promoted_strategies`, which prefers this hook's answer
    over ``self.config`` whenever the hook is present and succeeds. ``None`` -- the default,
    and every construction that does not name it: the tests, the lab, a replay -- falls back to
    the boot-time snapshot exactly as before this change, so nothing except the live process
    behaves differently. A hook that raises or returns something falsy is read as "no fresh
    answer available": the boot-time snapshot is used for that one access, never a crash.
    """
    deadline_s: float = 30.0
    closed_chain_poll_s: float = 900.0
    """How often to refetch the option book while the market is SHUT.

    Fifteen minutes, against every 60 seconds today. **Nothing has changed in
    between, and that is measurable rather than assumed.** On 2026-09-18 after
    the 16:00 close, eight consecutive snapshots carried the identical
    underlying -- `spot 364.37` on every one -- because the book is frozen and
    the open interest behind the gamma figures is T-1 anyway.

    So the loop was spending roughly 88,000 requests across a weekend, over 19
    hosts, to re-read a file that cannot move, in a repository whose rules
    already record two robots.txt breaches and a crawl-delay incident.

    The LAST snapshot is reused on a skipped cycle rather than passing `None`
    downstream, so the dashboard keeps showing the same (correct, frozen) book
    and no panel goes blank. `0` disables the backoff.

    News is deliberately NOT backed off: stories break overnight and at
    weekends, and news is the binding factor on every candidate. Backing off
    the chain gives news the whole ingest budget on a closed day, which is the
    opposite of the starvation that 666 INGEST_SLOW refusals recorded.
    """

    ingest_deadline_s: float = 15.0
    """How long ingest may have before the rest of it is skipped.

    The EC-92 deadline guarded order submission and nothing before it, so
    ingest ran unbudgeted and one slow feed could spend the whole 60-second
    cadence before a single gate had been evaluated. This repository has paid
    for that once already: a ``Crawl-delay: 600`` honoured with ``time.sleep``
    put 8 of 22 live cycles at 601 seconds against a 60-second budget, and
    because a failing stage is recorded rather than raised, nothing looked
    wrong.

    Fifteen seconds is a quarter of the cadence, which leaves the deadline its
    full 30 for the gates and the submit. A stage that has already blown the
    budget cannot be cancelled from here -- the call is in someone else's
    socket -- but the work *after* it can be skipped, which is the difference
    between one slow source costing a cycle and costing the whole tick.
    """
    dry_run: bool = True
    cycles: int = 0
    discovery_floor_s: float = 5.0
    """Cycle time that must remain before a *non-gating* reconcile is attempted.

    ``reconcile`` runs every cycle now rather than once per process, and against
    a remote venue that is two HTTP calls. The first cycle's reconcile is the
    gate and is never skipped -- without it the desk does not open at all -- but
    a later one is discovery, and discovery must never be the reason the exit
    stage does not run. Five seconds against a 30-second deadline, measured
    against calls whose slowest live response was 0.26s.
    """
    reconciled: bool = False
    last_snapshot: ChainSnapshot | None = None
    _last_chain_at: dt.datetime | None = field(default=None, repr=False)
    """When the book was last actually fetched. Only used by the closed-market
    backoff; a restart forgets it and refetches once, which is the safe way
    round."""
    spot_trail: SpotTrail = field(default_factory=SpotTrail)
    """The underlying's recent direction, for the exit's trend test.

    The same class the Strategy Lab uses, deliberately: two copies of the
    predicate an exit fires on is the discrepancy nobody investigates.
    """

    process_started_at: dt.datetime = field(
        default_factory=lambda: dt.datetime.now(dt.UTC), repr=False)
    """When this ``Engine`` object was constructed -- this process's boot
    moment.

    DESIGN-live-trail-2026-09-28.md section S5: the live trail applies only
    to positions opened at or after this instant. A position carried across
    a restart has no high-water mark this process ever measured, and
    rebuilding one from the position's current price would size a stop that
    can be *below* the level the previous process may already have been
    resting at -- the one direction ``update_high_water_mark`` and
    ``desired_stop`` must never move. Such a position keeps the fixed +50%
    target for the rest of its life, which is today's behaviour and the
    shorter, safer hold: it takes the profit rather than holding on a stop
    the running process never actually watched rise. See
    ``test_a_restart_lowered_the_trailing_stop``.
    """
    _minute_sigma: MinuteSpotSigma = field(
        default_factory=MinuteSpotSigma, repr=False)
    """This process's own 1-minute-return record of the underlying (section
    S3), fed only on a real chain fetch -- see ``tick``, next to
    ``spot_trail.note``.
    """
    _trail_hwm: dict[str, float] = field(default_factory=dict, repr=False)
    """Per-position high-water mark this process has confirmed (section S2).

    Never falls, and forgotten (popped) only once the position leaves the
    open book -- see ``_run_exits``'s per-cycle cleanup.
    """
    _trail_last_stop: dict[str, float] = field(default_factory=dict, repr=False)
    """Per-position last confirmed trailing stop (sections S2-S3), moved only
    by ``desired_stop`` -- which itself only ever holds or raises it.
    """
    _trail_prev_reading: dict[str, tuple[dt.datetime, float, float | None]] = field(
        default_factory=dict, repr=False)
    """Per-position ``(ts, sellable, quote_age_s)`` last fed to
    ``update_high_water_mark``, pairing consecutive readings so a one-cycle
    bid flash cannot raise the mark on its own (design section 2.3).
    """

    last_exit_look: dict[str, tuple[str, str]] = field(default_factory=dict)
    """``{occ_symbol: (reason, detail)}`` from the most recent exit check.

    Written so the dashboard can say *why* a position is still open. A position
    held past its own `max_hold_hours` otherwise looks on the page exactly like
    one that is not: the limit says 2.0, the hours say 3.1, and nothing explains
    the gap. Reading that as a stuck exit is the obvious conclusion and the
    wrong one.

    Not persisted. It describes this process's last look, and a stale reason
    served after a restart would be worse than no reason at all.
    """
    last_clusters: list[NewsCluster] = field(default_factory=list)
    exit_rules: ExitRules | None = field(default_factory=ExitRules)
    drawdown_halt: DrawdownHalt | None = None
    """The cumulative drawdown latch, or ``None`` for an engine without one.

    Optional so every existing construction -- the tests, the lab, a replay --
    behaves exactly as before, and so the halt is a deliberate wiring decision
    rather than something a Portfolio acquires by existing. ``app.build``
    supplies one pointed at the data directory; nothing else does.

    A component that is built, tested and never called is not a feature, so the
    call path is short and stated: ``build`` constructs it, ``tick`` reads it
    after exits and before the open gate, and
    ``python -m tbot.risk.drawdown --clear`` is the only thing that lifts it.
    """
    consecutive_loss_halt: ConsecutiveLossHalt | None = None
    """The consecutive-losing-days latch, or ``None`` for an engine without one.

    Optional for the same reason ``drawdown_halt`` is, and wired the same way:
    ``app.build`` constructs it pointed at the data directory, ``tick`` reads it
    after exits and before the open gate, and
    ``python -m tbot.risk.losing_streak --clear`` is the only thing that lifts
    it. Nothing else constructs one, and a component that is built, tested and
    never called is not a feature.
    """
    known_order_key: Callable[[str], str | None] | None = None
    """Ask the ledger which idempotency key a venue order was filed under.

    The join that stops venue fill discovery double-counting across a restart,
    and the one collaborator this feature needed that the engine did not have.

    A fill this engine submitted is booked under ``"{engine key}:{leg}"``. The
    same fill discovered at the venue a cycle later carries only the venue's own
    client order id, and that is a one-way SHA-256 digest of the engine key --
    so a discovered fill cannot reconstruct the key the book already holds it
    under, and a fresh key would book the position a second time. What does
    survive is the ledger: ``record_order`` writes the venue's identifier into
    ``order_events.order_id`` beside the key, and this callable reads it back.
    ``tbot.storage.trades.order_key_for`` is the implementation; ``app.build``
    wires it.

    ``None`` on an engine with no ledger -- the lab, a replay, every test that
    does not ask for one -- where there is no previous process to have recorded
    anything and a venue-anchored key is correct by default.

    It must **raise** rather than answer ``None`` when the ledger cannot be
    read. A clean miss and an unreadable ledger are opposite facts, and
    answering "not known" to both is exactly how the same fill gets booked
    twice; the engine refuses to book at all on a raise.
    """
    on_order: Callable[[PlacedOrder], None] | None = None
    """Called after every successful submit, entry and exit alike.

    The ledger has to see exits as well as entries or the replayed book would
    show every position still open. Kept as a hook rather than a direct storage
    call so the engine stays free of a persistence dependency and remains
    testable offline.
    """
    _attempts: dict[str, int] = field(default_factory=dict)
    """Attempts already spent per decision, the counter in the idempotency key.

    See :meth:`_idempotency_key`. Pruned when the market date turns over, since
    the date is part of what it counts.
    """
    _attempts_day: dt.date | None = None
    _lost_fresh_entries: dict[str, OrderIntent] = field(default_factory=dict, repr=False)
    """``long_term`` entries priced off a FRESH read whose ``submit`` raised "outcome unknown", keyed by their own
    idempotency key (LONG-TERM-ENTRY-READ, fix round 2 of 22 Nov 2026, verification B1).

    **Why.** The CRITM-1 backup road is the lost decision's OWN retry: the adapter keeps the order in its register
    under its key, and a submit under that key only re-reads it by id (books a fill, cancels a working order).
    ``_lost_order_on`` lets exactly that key through. An entry priced off a fresh read carries the key of the FRESH
    limit, but the next cycle's candidate is the chain row's, with the chain row's key, so the hold fired and the lost
    key was never offered: a lost order that filled and that the reconcile's history read did not list stayed out of
    the book (no stop, no 15:40 sale, not counted by R21). :meth:`_lost_fresh_retry` offers the lost decision's own
    intent under its own key instead. **Writer:** the submit exception handler of :meth:`tick`, for an entry whose read
    was used. **Reader:** :meth:`_lost_fresh_retry`. **Forgotten:** when a submit under the key returns an order, and
    lazily when the adapter no longer says it would only re-read that key (the reconcile settled it). Memory only: the
    adapter's register is memory too, so a restart loses both, as at 58e98316."""
    _spend_by_day: dict[dt.date, float] = field(default_factory=dict)
    """Premium paid to *open* positions, per Eastern market date.

    Counted as it is spent, because this is the only place the day's entry
    debits survive. The book cannot answer the question: ``avg_cost`` is zeroed
    when a position closes, so a figure derived from positions would refund the
    budget the moment a trade was exited. Measured on the live book for
    2026-09-08 -- three entries at $3.45, $3.45 and $6.15, $1,305 of a $1,600
    ``daily_trading_budget``, all closed by 12:27:58, after which
    ``equity - cash`` was $0 and the budget looked untouched.

    Fees are not in it. What R16 adds to this figure is ``intent.net_debit``,
    which is premium; the cost of trading is R7's budget and is measured
    separately.
    """
    _entries_by_day: dict[dt.date, int] = field(default_factory=dict)
    """Entries this process filled, per market date. See :meth:`trades_today`."""
    _unmeasured_days: set[dt.date] = field(default_factory=set)
    """Days whose spend belongs to a process that is gone. See :meth:`_observe_day`."""
    _last_held_quote: dict[str, tuple[dt.datetime, object, object]] = field(
        default_factory=dict)
    """The last quote the chosen source printed for each contract the book holds.

    Keyed by OCC, valued by the snapshot's own timestamp, the quote, and the
    snapshot's own ``source`` (VAL-3 review round 2: the source travels with
    the memory now, so a position later priced off this entry can be reported
    against the book that actually printed it rather than whatever book the
    cycle that *reads* the memory happens to have fetched -- see
    ``_remembered_quote`` and ``Engine._held_quote_map``'s ``book_by_symbol``).
    Bounded by the open book rather than by the chain -- it holds at most
    ``max_concurrent_positions`` entries -- and by
    :data:`REMEMBERED_QUOTE_MAX_AGE_S`. Empty after a restart, which is exactly
    the behaviour that stood before it existed.
    """
    _unpriceable_cycles: dict[str, int] = field(default_factory=dict)
    """Consecutive cycles a held contract has had no mark from anywhere.

    The ladder is told one thing -- "an open position cannot be priced" -- and
    it served that same generic sentence on the first cycle and on the
    thirteenth alike. One cycle is a source switch. Thirteen is the run
    measured from the opening bell on 2026-09-08, during which the desk
    proposed nothing, the position could not be sold and ``equity()`` carried
    it at cost. An operator cannot tell those apart from a level.
    """
    _expired_said: set[str] = field(default_factory=set)
    """Contracts whose expiry has already been shouted once.

    The line still reaches ``result.errors`` every cycle -- that is what keeps
    it in the rejection table and on the dashboard for as long as the husk is
    held -- but an ERROR repeated every sixty seconds for a session is how a
    log stops being read, which this repository has paid for once already.
    """
    _profit_taken_at: dict[str, dt.datetime] = field(default_factory=dict, repr=False)
    """Contracts this process sold, flat, for a reason in ``COOLOFF_AFTER_PROFIT``: occ -> when.

    The memory behind the profit cooling-off (QUICK-PROFIT-2, F10). *Writer:* ``_run_exits``,
    the cycle the sale closes the lot, and :meth:`seed_profit_taken` at boot from the ledger's
    own round trips. *Reader:* the entry loop in :meth:`tick`, through
    :meth:`_profit_cooloff`, which refuses a candidate on a contract in it for
    ``reentry_after_profit_cooloff_minutes`` of the same session. *Restart:* an in-memory map,
    so a restart would forget it; ``Application`` re-seeds it from the ledger. *Venue:* keyed
    by contract, and a contract is held at one venue.
    """
    _loser_peaks: dict[tuple[str, str, dt.datetime], PeakState] = field(
        default_factory=dict, repr=False)
    """What this process knows of each held lot's bids since its fill, for the loser cut.

    STACK-1 / DYN-LITE; the four things CLAUDE.md asks be named. *Writer:*
    :meth:`_loser_cut_peak`, once per held long position per cycle in the exit stage, and only
    while ``loser_cut_enabled`` -- with the switch off nothing is read, kept or written, which is
    what ``test_loser_cut_off_changed_the_old_ladder`` pins. *Reader:* the same method's return
    value, handed to ``should_exit(peak_bid=...)``; the cut fires on nothing else. *Across a
    restart:* gone, and RE-DERIVED, not forgotten -- a lot opened before this process started has
    its peak read back from the recorded option book (:func:`tbot.risk.loser_cut.
    derive_peak_from_book`), and a path the book cannot bridge is "not established", on which the
    cut does not fire. *Which venue:* the key carries the position's own venue, its contract and
    its own fill time, so a re-opened contract or a lot at another venue never inherits a peak.
    """
    _giveback_states: dict[tuple[str, str, dt.datetime], ArmState] = field(
        default_factory=dict, repr=False)
    """What this process knows of each held position's bids since its fill, for the give-back rung.

    PROFIT-TURN (13 Oct 2026); the four things CLAUDE.md asks be named. *Writer:*
    :meth:`_giveback_reading`, once per held long position per cycle in the exit stage, through
    :func:`tbot.risk.exit_arms.giveback_step` -- and only while ``giveback_enabled``: with the
    switch off nothing is read, kept or written
    (``test_a_giveback_switch_off_left_state_behind``). *Reader:* the same method's return value,
    handed to ``should_exit(giveback=...)`` (the rung fires on nothing else) and rendered into
    ``last_exit_look`` -- hence ``/api/positions``' ``exit_detail`` -- as armed / not armed, the
    peak and the price a sale waits for. *Across a restart:* gone, and NOT re-derived: a lot
    opened before this process started has no measured bid path, so the latched gate cannot be
    known and the rung does not apply to it (it says so in the look; every other rung still
    does). The loser cut re-derives its peak from the recorded book; this rung does not, by
    decision, and a restart mid-position therefore costs that lot its give-back. *Which venue:*
    the key carries the position's own venue, its contract and its fill time, so a re-opened
    contract or a lot at another venue never inherits a peak.
    """
    _profit_floor_peaks: dict[tuple[str, str, dt.datetime], float | None] = field(
        default_factory=dict, repr=False)
    """What this process knows of each held ``long_term`` lot's bids since its fill, for the profit floor.

    LONG-TERM-PROFIT-FLOOR (24 Nov 2026); the four things CLAUDE.md asks be named. *Writer:*
    :meth:`_profit_floor_reading`, once per held ``long_term`` lot per cycle in the exit stage (never for another strategy's
    lot, never for a lot a manual Sell is selling), through :func:`tbot.paper_trading.risk.long_term_exits.next_floor_peak`:
    the highest FRESH PRINTED bid seen, off the very quote, sellable and age ``decide`` gets, so a held read arms a lot like a
    chain quote and a stale or modelled bid arms nothing. Only while the floor is on AND the profile is exactly ``paper``:
    with the switch off nothing is read, kept or written (``test_a_floor_state_was_kept_with_the_switch_off``). *Reader:* the
    same method's return value, handed to ``decide(floor_peak=...)`` and into the lot's exit snapshot (the parameter-candidate
    test), the exit look and the manual-Sell verdict line (read only). *Across a restart:* gone, and NOT re-derived: a lot is
    "not armed" until a fresh printed bid reaches the arm level in THIS process, which is the safe default (today's rules, never
    an extra sale); the recorded option book lacks the held-read bids (it misses exactly the two lots of 23 Nov) and a guard
    forbids a decision to read ``position_price_snapshot``. A lot opened before this process started is logged once at INFO.
    The give-back rung has the same gap. *Which venue:* the key carries the position's own venue, its contract and its fill
    time (the key of the loser cut's and the give-back's memories), so a re-opened contract or a lot at another venue never
    inherits a peak. The value is the highest bid, or ``None`` while this process has seen no fresh printed bid for the lot.
    """
    _stop_readings: dict[tuple[str, str, dt.datetime], tuple[float | None, bool]] = field(
        default_factory=dict, repr=False)
    """What this process knows of each held ``long_term`` lot's fresh bids, for the stop's second reading.

    LONG-TERM-STOP-2READINGS (27 Nov 2026); the four things CLAUDE.md asks be named. *Writer:* :meth:`_stop_reading`, once per held
    ``long_term`` lot per cycle in the exit stage (never for another strategy's lot, never for a lot a manual Sell is selling), through
    :func:`tbot.paper_trading.risk.long_term_exits.next_stop_reading`: the last FRESH PRINTED bid seen, off the very quote, sellable and
    age ``decide`` gets. A stale cycle writes nothing (it neither counts nor resets). Only while ``long_term_stop_second_reading`` is
    exactly ``True`` AND the profile is exactly ``paper`` AND the configuration's reader says the rule is on (the hard line above the
    stop): otherwise nothing is read, kept or written, so a switched-off process DECIDES exactly as the engine that existed before (its exit
    snapshot carries two more keys, `stop_previous_bid` None and `stop_memory` False).
    *Reader:* the same method's return value, handed to ``decide(stop_previous_bid=..., stop_memory=...)`` and into the lot's exit
    snapshot (the parameter-candidate test); the manual-Sell verdict line reads it and writes nothing. *Across a restart:* gone, and
    NOT re-derived: a lot opened before this process started has no measured reading path, so it gets the PLAIN stop (sold at the first
    fresh reading at or under the line: the safe direction for a loss), said once at INFO; nothing is written to the ledger and a guard
    forbids a decision to read ``position_price_snapshot``. *Which venue:* the key carries the position's own venue, its contract and
    its fill time (the key of the floor's memory), so a re-opened contract or a lot at another venue never inherits a reading. The
    value is ``(the previous fresh bid or None, whether the memory applies to this lot)``.
    """
    _profit_floor_sales: dict[str, dt.datetime] = field(default_factory=dict, repr=False)
    """The contracts this process sold by the profit floor, and when (LONG-TERM-PROFIT-FLOOR, fix round, 24 Nov 2026).

    *Writer:* ``_run_exits`` and the in-cycle retry, the cycle a floor sale closes the lot (beside ``_profit_taken_at``, which holds the
    SAME contract back for ``reentry_after_profit_cooloff_minutes`` whatever the result: ``long_term_exits.REBUY_HOLD_ANY_RESULT``), and
    :meth:`seed_profit_floor_sales` at boot from the ledger's own round trips. *Reader:* :meth:`_profit_floor_pause_left` (no new
    ``long_term`` entry, any contract, for ``long_term_profit_floor_pause_min`` trading minutes after the LATEST of these, same session
    only) and the wording of the re-buy refusal. *Restart:* an in-memory map, re-seeded from the ledger. *Venue:* keyed by contract.
    """
    _stale_sale_logged: set[tuple[str, dt.date]] = field(default_factory=set, repr=False)
    """The ``(contract, Eastern date)`` pairs for which the close sale off an old print has already said so at ERROR
    (LONG-TERM-SESSION-END-STALE, 24 Nov 2026), so the operator reads ONE line for a lot and day and the order meta and the exit line
    carry every attempt. *Writer:* :meth:`_note_stale_close_sale`, in the exit stage, the first cycle the rung fires for the lot that
    day. *Reader:* the same method. *Restart:* memory only: a restart in the lead says the line again once (the sale itself is
    stateless). *Venue:* keyed by contract only; the rung sells only a lot this broker holds (``_venue_refusal``)."""
    _long_term_stops: dict[tuple[str, dt.datetime], dt.datetime] = field(default_factory=dict, repr=False)
    """The ``long_term_stop`` sales this process saw close a lot, and when (LONG-TERM-STOP-COUNT, 24 Nov 2026), keyed by the lot:
    ``(contract, the lot's open time)`` -> the time of the sale.

    *Writer:* :meth:`_note_stop_sale`, called by ``_run_exits`` and by the in-cycle retry the cycle a stop sale leaves the lot flat
    (exits run before entries, so a stop counted in a cycle binds that cycle's entries), and :meth:`seed_long_term_stops` at boot from the
    ledger's own round trips. The key makes one lot one stop however many times the exit and its retry write it, and two lots stopped in
    one cycle count 2. *Reader:* :meth:`_long_term_stop_hold` (no new ``long_term`` entry once ``long_term_max_stops_per_day`` stops
    closed lots on the Eastern day, or for ``long_term_pause_after_stop_min`` trading minutes after the latest one, same session only;
    both 0 = off). *Restart:* an in-memory map, re-seeded from the ledger (a read that fails seeds nothing: the halt is off for the rest
    of the day, the same direction as the floor pause's seed, said at WARNING). *Venue:* not told apart (one venue trades ``long_term``).
    Only exactly ``long_term_stop`` is a stop: not a manual Sell, the same-day sale, the profit floor, the target, the max hold or the
    event flatten. The map is written whatever the two keys say (it is a record of what was sold, and a key set at the next restart
    must find today's stops); only the reader looks at the keys.
    """
    _trend_bars_cache: tuple[dt.datetime, list, str] | None = field(default=None, repr=False)
    """``(cycle clock, closed 1-minute closes, why none)`` for the chart-reading exit: the bars
    are read once a cycle, not once a position (:meth:`_trend_closes`).

    PROFIT-TURN, the four things CLAUDE.md asks be named. *Writer:* ``fetch_bars`` (the Webull
    bar book the drive reads, refreshed once a cycle by ``_BarStage.refresh`` before the exit
    stage), read here once per cycle. *Reader:* :meth:`_trend_verdict`, which hands
    ``donchian_trend_verdict``'s answer to ``should_exit(trend_verdict=...)``, and the exit look
    (``exit_detail``). *Across a restart:* nothing is lost -- the verdict is recomputed from the
    closed bars since the lot's own fill, and the bar book re-seeds itself from disk -- so a lot
    carried over a restart is read exactly as before it; the first ten bars after a fill are
    the only window with no verdict. *Which venue:* the bars are the underlying's, one series
    for every position; a position's own fill time bounds which bars count.
    """
    _unfilled_exit_cycles: dict[str, int] = field(default_factory=dict)
    """Consecutive cycles a position's exit came back with no fill.

    See :data:`UNFILLED_EXIT_CYCLES`. Reset the moment an exit fills, and
    dropped when the position leaves the book.
    """
    protection: dict[str, Protection] = field(default_factory=dict)
    """What the venue said about each open position's standing sell, this cycle.

    Keyed by OCC symbol, **rebuilt from scratch every cycle** and cached across
    none of them. A protective order is a fact about the venue's book at one
    instant and nothing else; a reading kept from the last cycle would be an
    assertion that an order is still resting, made on evidence that has since
    expired. ``Protection.read_at`` carries when the venue answered.

    Empty while the feature is off, while the bot is in dry run, and for every
    broker that has no ``protect`` method -- which is every broker except a real
    venue adapter. That is what makes this whole feature inert by default.

    The four things this repository asks be named before a feature is called
    finished:

    * **Writer and its cadence.** :meth:`_refresh_protection`, once per cycle,
      immediately after ``reconcile`` and before the exit stage, plus
      :meth:`_arm_protection` and :meth:`_maintain_protection`, which overwrite
      the entry for a position they have just acted on.
    * **Reader, and where it is visible.** :meth:`_release_before_exit` reads it
      to decide whether an exit may be submitted at all, and
      :meth:`_maintain_protection` reads it to decide whether to place, amend
      or do nothing. Everything an operator needs is pushed to
      ``CycleResult.errors``, which ``app._record_refusals`` writes to the
      rejection table and the dashboard renders.
    * **Across a restart.** Gone, and that is correct: it is rebuilt from the
      venue on the first successful reconcile of the new process, and the id it
      is rebuilt under is a pure function of the position
      (:func:`tbot.broker.base.protective_client_order_id`), so the new process
      computes the same 32 characters and finds its own order waiting.
    * **Which venue is asking.** The id digests ``broker.venue``, and
      ``Protection.venue`` carries the answer back, so a second venue's book
      can never be read as this one's.
    """

    _protected_since: dict[str, dt.datetime] = field(default_factory=dict)
    """OCC -> the ``opened_at`` a standing sell was placed under, while it rests.

    The address book for :meth:`_maintain_protection`'s release-on-close pass.
    ``release_protection`` needs the position's ``opened_at`` to recompute the
    id, and a position that has left the book has also left
    ``portfolio.open_positions`` -- so by the time the release is needed there
    is nowhere else to read it from.

    Written when a placement comes back WORKING and when a read finds one
    working (which is how a restarted process re-adopts the order it left
    behind), and dropped the moment the venue confirms the order is gone.

    In memory, and lost on a restart. The consequence is stated rather than
    hidden: a position that closes while this process is *down* leaves its
    standing sell resting until the venue expires it at the close, because the
    order is DAY. ``reconcile`` reports it -- ``webull._describe_foreign`` logs
    a resting stop under its own name rather than as a stranger's order -- so it
    is visible; it is not automatically withdrawn, and nothing here pretends
    otherwise.
    """

    _late_venue_findings: list[str] = field(default_factory=list)
    """Venue mismatches that surfaced **after** an order had been submitted.

    ``_run_exits`` is handed no ``CycleResult`` -- it returns the exit lines and
    nothing else -- so a refusal raised from inside it has nowhere durable to
    go. This is the queue, and :meth:`exit_findings` is the drain: ``tick``
    already extends ``result.errors`` with what that method returns, which is
    what puts a sentence in the rejection table and on ``/api/blockers``.

    It should always be empty. Reaching it means ``broker.venue`` said one
    thing and the fills it produced said another, so the pre-submit interlock
    passed and ``Portfolio.apply_order`` still refused -- an order placed
    somewhere this book cannot account for. Drained on read, because it is a
    report of one event rather than a condition that persists.
    """

    _deferred_exit_cycles: dict[str, int] = field(default_factory=dict)
    """Consecutive cycles an exit was held back by the protective interlock.

    The sibling of :attr:`_unfilled_exit_cycles`, and it exists for the same
    reason: "a clean exit is a failure -- supervise for silence, not only for
    exceptions". An exit that is never *submitted* leaves no order, so nothing
    in the non-fill counter can ever see it, and the sentence it writes to
    ``CycleResult.exits`` is read for a length and by nothing else.

    Reset the moment an exit is allowed through, and dropped when the position
    leaves the book. Read by :meth:`exit_findings`.
    """

    _unsent_exit_cycles: dict[str, tuple[int, str]] = field(default_factory=dict)
    """Consecutive cycles the rules wanted out and no sell reached the venue.

    The third sibling of :attr:`_unfilled_exit_cycles` and
    :attr:`_deferred_exit_cycles`, for the routes neither of them sees: no
    quote to build the sell from, a ``submit`` that raised, and an exit held
    back because an earlier one's fate is unknown (see
    :attr:`_exit_outcome_unknown`). Each of those wrote one ``log.info`` line
    through ``_log_exit`` and nothing else -- a triggered stop that could not be
    sent repeated every cycle while ``last_exit_look`` showed the ordinary rule
    reason, as though it were being handled (BLIND-RUN-A 2026-09-22,
    survivor 6).

    OCC -> (count, the latest reason). Any cycle on which the position takes
    another branch ends the run, so the count is honestly consecutive. Dropped
    when the position leaves the book. **Across a restart:** gone, and
    rebuilt from zero -- the condition, if it persists, is found again within
    :data:`UNFILLED_EXIT_CYCLES` cycles. **Reader:** :meth:`exit_findings`,
    once a cycle into ``result.errors`` -- the rejection table,
    ``/api/blockers`` and ``shadow.DESK_BLOCKED_MARKERS``, which matches the
    ``EXIT NOT SENT`` it writes.
    """

    _exit_outcome_unknown: set[str] = field(default_factory=set)
    """Contracts whose last exit ``submit`` raised, until the venue is clear.

    ``WebullBroker.submit`` raises "was sent and its outcome is unknown" when
    the place, every poll and the cancel all fail, and that order may still be
    working. Its refusal of a second placement is per client order id, and the
    exit key carries the limit, so a one-cent move in the bid is a new id: a
    second SELL_TO_CLOSE went out beside the first. With the standing-sell
    switch off -- the live state -- ``_release_before_exit`` returned at once
    and the contract-level question was never asked (BLIND-RUN-A 2026-09-22,
    survivor 3). It now asks it through ``_orphaned_sell_on_the_lot``, but
    lets the exit go on an unreadable book and skips contracts in here, which
    is why this gate still exists: after an unknown outcome, unreadable waits.

    So a contract in here is not sold again until ``resting_sell_on_contract``
    positively says no sell rests on it. Any exception marks it, including a
    refusal that sent nothing: the cost of that is one read of the open book on
    the next exit, and a false negative is a naked short. A broker with no such
    read is this process, and nothing it placed outlives a raise.

    **Asked after the protective release, not before it.** With the standing
    sell armed, the same cycle's maintain stage re-places the stop after the
    failed submit. A gate asked before the release read that stop, the bot's
    own, as the lost exit, and it never reached the release that withdraws it.
    That refused every later exit on the contract, including SESSION_END,
    until the close (review of fix A3-1). After a confirmed release, whatever
    still rests is not ours to address.

    Memory only. **Across a restart** the adapter's own unsettled register is
    lost as well, and the order it described reaches this book through
    ``reconcile`` as a discovered one; a still-working order after a restart is
    not covered here, and that is stated rather than implied.
    """

    manual_close_requested: frozenset[str] = field(default_factory=frozenset, repr=False)
    """OCC symbols the operator asked, via ``python -m tbot.ops.manual_close``, to be closed now.

    OPERATOR-MANUAL-CLOSE (9 Nov 2026, paper account only). *Writer:* ``Application``, once per
    cycle, BEFORE the exit stage runs (and, since N16 on 20 Nov 2026, again just before each
    exit-only pass, and through :attr:`manual_close_refresh` at the top of a cycle's exit stage):
    it reads every ``status='pending'`` row of
    ``manual_close_request`` through its own DB connection (``Engine`` holds none) and sets this
    attribute whole -- never mutated in place, so a cycle that reads it mid-iteration never sees
    a half-built set. *Reader:* :meth:`_run_exits`, at the top of each position's own handling,
    before either the trail/give-back/chart-reading rungs or ``should_exit`` itself run: a
    symbol in this set short-circuits straight to ``ExitDecision(ExitReason.OPERATOR_MANUAL, ...,
    urgency="immediate")`` and falls into the exact same order-building code every other exit
    reason already uses -- never a second, parallel way to submit a sell order. *Across a
    restart:* gone, and rebuilt from the still-``pending`` row on the next cycle after boot --
    the request is not lost, only re-read. *Which venue:* keyed by OCC symbol only, matching
    ``manual_close_request``'s own natural key; a position management sees is already filtered to
    its own venue upstream. Empty (the default, and every construction that does not name it)
    changes no decision: this is the same "a component with no caller is not a feature, and no
    caller is reachable until `Application` is wired" property every other operator override in
    this file already carries at its default.
    """
    manual_close_attempts: dict[str, ManualAttempt] = field(default_factory=dict, repr=False)
    """What the last attempt to sell each requested lot did (N16, 20 Nov 2026), by OCC symbol.

    *Writer:* this engine, after every attempt to sell a lot named in :attr:`manual_close_requested`,
    whether made by :meth:`run_requested_exits` (``lane`` true) or by a cycle's exit stage; one entry
    per open lot, replaced by each attempt, dropped when the lot leaves the book (a lot that closed
    has none). *Reader:* ``Application`` copies it to the dashboard state after each pass and each
    cycle, and ``/api/positions`` shows ``manual_close_state``, ``manual_close_detail`` from it.
    *Across a restart:* gone, and nothing needs it: the request row is still ``pending`` on disk and
    the first pass after a restart is refused (``reconciled`` is false) so the first cycle sells it.
    *Which venue:* only a lot this broker is the venue for is ever attempted.
    """
    manual_close_refresh: Callable[[], None] | None = field(default=None, repr=False)
    """Re-reads the pending Sell requests into :attr:`manual_close_requested`, or ``None`` (N16).

    Set by ``Application`` and called at the top of a CYCLE's exit stage (never in the pass, which
    its caller has refreshed), only while the fast lane is on, inside a ``try``: a click that landed
    after the cycle's pre-tick pickup is sold by this cycle's exit stage and not by the next one.
    """
    _last_read_trace: _ReadTrace | None = field(default=None, repr=False)
    """What the last :meth:`_held_read_picks` did, for the pass's report; ``None`` before one ran."""
    _manual_verdict_noted: dict[str, dt.datetime | None] = field(default_factory=dict, repr=False)
    """Contract -> the ``opened_at`` of the lot whose rule verdict was already logged beside its manual
    Sell (L-C6): one line per lot, however many attempts the sale takes."""
    _manual_sent: dict[str, tuple[float | None, dt.datetime]] = field(default_factory=dict,
                                                                      repr=False)
    """For a requested lot: the limit and the wall instant of the last offer handed to the broker."""
    exit_arms_enabled: bool = False
    """The exit-arms SHADOW switch (``config["exit_arms_enabled"]``, EA-2).

    ``False`` -- the default, for every construction that does not name it --
    skips :meth:`_exit_arms_step` and :meth:`_exit_arms_settle` before either
    touches anything, so the engine decides and sends orders exactly as it did
    before the feature existed (``test_the_exit_arms_switched_off_changed_nothing``).
    ``True`` evaluates four pre-registered exit rules per held lot against the
    snapshot and quote ``should_exit`` used and records the first would-fire; it
    never places, cancels, amends or previews an order and changes no decision.

    The four things CLAUDE.md asks be named. *Writer:* ``_exit_arms_step`` on
    every 60-second cycle for every held lot, flushed after the exit loop by
    ``_exit_arms_settle``. *Reader:* ``/api/exit_arms`` and its page panel
    (EA-4; not built yet -- until then the rows are readable only in the ledger).
    *Across a restart:* lots are rebuilt from fills (``Position.lots``); the time
    arms stay valid, the high-water arms are ``ineligible_restart`` for any lot
    opened before this process. *Venue:* every key carries the lot's venue and
    only the report's ``webull`` rows are graded.
    """
    exit_shadow_conn: sqlite3.Connection | None = field(default=None, repr=False)
    """Where shadow rows go (the ledger connection ``app.build`` already holds),
    or ``None`` -- the lab, a replay and every test that does not ask for one --
    where the arms are evaluated and nothing is written."""
    position_snapshot_conn: sqlite3.Connection | None = field(default=None, repr=False)
    """Where ``position_price_snapshot`` rows go (the same ledger connection ``app.build``
    already holds), or ``None`` -- the lab, a replay and every test that does not ask for one --
    where :meth:`_record_position_price_snapshot` is a no-op. RECORD ONLY: this connection is
    never read from inside the engine; see ``tbot.storage.position_price_snapshot``."""
    _arm_states: dict[ArmKey, ArmState] = field(default_factory=dict, repr=False)
    """Per-lot, per-arm memory, keyed ``(venue, occ, lot fill time, arm)``. Never
    the position's: a second lot of a held contract starts with its own clock and
    its own high-water mark. In memory only -- a restart empties it, and that is
    why the high-water arms are ineligible for a lot opened before the process."""
    _arm_lots: dict[tuple, ArmLot] = field(default_factory=dict, repr=False)
    """Every lot the step has seen and not yet seen close, keyed ``(venue, occ,
    fill time)``. A key that stops being held is a lot that closed."""
    _arm_done: dict[ArmKey, str] = field(default_factory=dict, repr=False)
    """Arms already decided for a lot (``fired`` or ``ineligible``), so only the
    first would-fire is ever written and a still-true arm costs nothing."""
    _arm_pending: dict[ArmKey, dt.datetime] = field(default_factory=dict, repr=False)
    """Fired verdicts awaiting the NEXT observation's bid, with when they fired."""
    _arm_real_exit: dict[str, tuple[str, dt.datetime]] = field(
        default_factory=dict, repr=False)
    """The last real decision to close each contract: ``(reason, when)``."""
    _arm_outbox: list[tuple] = field(default_factory=list, repr=False)
    """Shadow writes decided inside the exit loop and carried out after it, so
    no real sell ever waits on a ledger write the shadow wanted."""
    _arm_swept: bool = field(default=False, repr=False)
    _arm_failure_said: set[str] = field(default_factory=set, repr=False)
    _arm_skipped_cycles: int = field(default=0, repr=False)
    _arm_skip_streak: int = field(default=0, repr=False)
    _arm_ops_written: int = field(default=0, repr=False)
    _arm_ops_dropped: int = field(default=0, repr=False)
    _arm_last_skip: str | None = field(default=None, repr=False)
    """The flush's own books (EA-2-FOLLOW-1): cycles whose ledger work was skipped
    (in all, and in a row), writes carried out, writes dropped past the outbox cap,
    and why the last skip happened. Memory only; read through
    :meth:`exit_arms_health` and, each time a skip streak begins or a write is
    dropped, in the cycle's findings -- which is what reaches the rejection log."""

    _r7_exempt_friction: dict[dt.date, float] = field(default_factory=dict, repr=False)
    """PAPER-LOSS-HALTS-OFF (review fix 1, 18 Nov 2026): the friction a ``long_term`` order's fills
    added to the book's day tally (``Portfolio.friction_by_day``), by Eastern day -- entry AND exit
    halves of every ``long_term`` lot. While R7 is off for ``long_term`` on paper it is taken out of
    the ``friction_spent_today`` the OTHER strategies' R7 reads, so a ``long_term`` round trip that
    R7 no longer judges cannot use up their budget (and turn their candidates into R7 refusals,
    which would drop them out of every learner that reads ``risk_allowed``). Mirrors F1 for R16.
    Filled by :meth:`_book_order` as each order is booked, and seeded at boot from the ledger's
    ``long_term_fills`` view (:meth:`seed_r7_exempt_friction`). Never decides a long_term order."""
    _long_term_opened: set[tuple[str, dt.datetime]] = field(default_factory=set, repr=False)
    """``(contract, opening fill instant)`` of every ``long_term`` entry this engine has charged
    (live, in :meth:`_record_entry`) or been told of at the restart seed
    (:meth:`seed_long_term_entries`). :meth:`_opened_on` skips a position opened by one of these,
    OPEN OR CLOSED (M-2, 21 Nov 2026): the ``long_term_lot`` hook answers only for an open lot, and
    the book keeps a closed position with its ``opened_at``, so a closed ``long_term`` round trip
    counted in R16's trade count for the other proposers. Memory only: a restart rebuilds it from
    the ledger's ``long_term_fills`` view."""
    _paper_halt_readings: dict[str, bool] = field(default_factory=dict, repr=False)
    """PAPER-LOSS-HALTS-OFF: for each loss halt, whether its last reading (taken while the switch is
    off) was past its limit, so the log says it when that CHANGES and not every cycle. A log
    helper's memory only; it never decides anything and is never persisted."""
    _exit_stage_findings: list[str] = field(default_factory=list)
    """Conditions the exit stage found this cycle, drained by :meth:`exit_findings`.

    The same queue shape as :attr:`_late_venue_findings`, for findings that are
    re-established every cycle they hold rather than events: a ``BOOK SHORT``
    is appended on each cycle the book is short and drained on each read.
    """

    _long_term_exit_snapshots: dict[str, dict[str, object]] = field(
        default_factory=dict, repr=False)
    """TRADE-LEARNING-LOOP Phase 4 wiring fix (9 Nov 2026): the real exit-side inputs
    :meth:`_run_exits` already computed THIS cycle for each ``long_term`` lot it
    processed, keyed by contract (OCC symbol) -- ``occ_symbol``/``entry_price``/``quantity``/``mark``/
    ``sellable``/``opened_at``/``expiry``/``printed_bid``/``quote_age_s``/``next_event_date``/
    ``real_exit_reason`` -- re-established every cycle (reset to ``{}`` at the top of
    :meth:`tick` and of :meth:`_run_exits`, filled only inside the ``is_long_term`` branch), never
    accumulated across cycles.

    **One entry per open lot (PAPER-5, 21 Nov 2026).** This was one dict that each lot overwrote,
    under a comment that said at most one ``long_term`` lot is ever open. It is not true: 5 of the 15
    entries on 19 and 20 Nov were bought with another lot open, so only the lot processed last was
    ever offered to the candidate test. The one reader is :meth:`long_term_exit_snapshots`.

    Before this existed, these were local variables inside :meth:`_run_exits`'s own
    per-position loop, read by nothing outside it: ``Application._run_parameter_candidates``
    had no way to hand the ``long_term`` candidate handler (``tbot.learning.
    parameter_candidates._long_term_candidate_handler``) real exit-side context, so that
    handler's exit-side test (``_long_term_exit_candidate``) was a documented no-op (see that
    module's own comment, "Wiring (not done by this build, stated plainly rather than
    rushed)". :meth:`long_term_exit_snapshots` is the reader -- a plain accessor, read
    once per cycle by ``Application._build_long_term_candidate_context``, never written to
    from outside this class. Read-only data about a decision ALREADY MADE this cycle; nothing
    here can change which contract is held or what price it sells at.
    """

    _long_term_giveback_shadow: dict[tuple[str, str, dt.datetime], dict[str, object]] = field(
        default_factory=dict, repr=False)
    """LONG-TERM-GIVEBACK-SHADOW (10 Nov 2026): the real give-back reading
    (:func:`tbot.risk.exit_arms.giveback_step`, via :meth:`_giveback_reading`) THIS cycle
    already computed for EACH ``long_term`` lot it processed -- one entry per lot, keyed
    ``(venue, occ_symbol, opened_at)`` like the rung's own memory (:attr:`_giveback_states`) --
    ``occ_symbol``/``opened_at``/``venue``/``price_paid``/``quantity``/``reading`` (a
    :class:`tbot.risk.exits.GivebackReading`). One slot held ONE lot until 24 Nov 2026
    (feature F7, D1): the second lot of the loop overwrote the first, so the first lot's row
    stopped moving. Re-established every cycle (reset to ``{}``
    at the top of :meth:`tick`, filled only inside the ``is_long_term`` branch of
    :meth:`_run_exits`), never accumulated across cycles -- the identical pattern
    :attr:`_long_term_exit_snapshots` already established.

    Before this existed, :meth:`_giveback_reading`'s own return value was computed (it has no
    strategy check; ``giveback_enabled`` is position-generic) and then discarded for a
    ``long_term`` lot, because ``long_term_exits.decide`` never reads it -- confirmed live:
    two real calls on 9 Nov 2026 peaked at +$40/+$35 and closed at -$110/-$100 with nothing
    selling them. :meth:`long_term_giveback_shadows` is the one reader, read once per cycle by
    ``Application``, which persists it as evidence via
    ``tbot.paper_trading.learning.long_term_giveback_shadow.record_giveback_shadow_reading`` -- never fed
    back into this or any other decision.
    """

    _long_term_trend_shadow: dict[tuple[str, str, dt.datetime], dict[str, object]] = field(
        default_factory=dict, repr=False)
    """LONG-TERM-TREND-SHADOW (11 Nov 2026): the real chart-reading verdict
    (:func:`tbot.risk.exits.donchian_trend_verdict`, via :meth:`_trend_verdict`) THIS cycle
    already computed for EACH ``long_term`` lot it processed -- one entry per lot, keyed
    ``(venue, occ_symbol, opened_at)`` (one slot held one lot until 24 Nov 2026, feature F7, D1) --
    ``occ_symbol``/``opened_at``/``venue``/``price_paid``/``quantity``/``verdict``/``sellable``
    (the cycle's mark) and, since F7 D2, ``fresh_bid`` (that mark as a bid the real ladder could
    sell at: ``None`` when the quote is older than 30 s or unstamped) and ``quote_age_s``.
    Re-established every cycle (reset to ``{}`` at the top of :meth:`tick`,
    filled only inside the ``is_long_term`` branch of :meth:`_run_exits`), never accumulated
    across cycles -- the identical pattern :attr:`_long_term_giveback_shadow` already
    established.

    Before this existed, :meth:`_trend_verdict`'s own return value was computed (it has no
    strategy check once ``trend_mode`` is on) and then discarded for a ``long_term`` lot,
    because ``long_term_exits.decide`` has zero trend logic on either side, by design.
    :meth:`long_term_trend_shadows` is the one reader, read once per cycle by ``Application``,
    which persists it as evidence via
    ``tbot.paper_trading.learning.long_term_trend_shadow.record_trend_shadow_reading`` -- never fed back
    into this or any other decision. Unlike the give-back shadow, this one is NOT blind across
    a restart: ``donchian_trend_verdict`` needs only bar history since ``opened_at``, not a
    running high-water mark this process itself must have observed first.
    """

    _no_bid_cycles: dict[str, int] = field(default_factory=dict)
    """Consecutive open-session cycles a held contract has had no bid.

    The counter behind :meth:`_mark_the_unsellable`, and it is a counter rather
    than a flag because lifting the freeze is the loosening direction: one
    cycle of a one-sided print must not be enough to decide a contract is
    unsellable. Reset the moment the contract is priced again, or the quote
    stops being a clean no-bid.
    """

    _venue_answered_last_cycle: bool = False
    """Whether the venue's own reading said it was reachable on the last tick.

    The confirmation half of the L0 release in :meth:`tick`. A ladder can sit
    at ``L0_HALTED`` on an open market with a reachable venue for no reason but
    its own upgrade hysteresis -- the first cycle after the bell, or a held
    contract whose mark flaps so the pending target never repeats -- and that
    is not a halt. The release lets reconcile, exits and the standing sells run
    then, but only once the venue has answered on **two** consecutive cycles,
    so a venue that has just come back is still held one cycle exactly as
    ``CapabilityLadder.evaluate`` holds it.

    **Writer:** ``tick``, every cycle, open or shut, straight after
    ``_venue_halt``. **Reader:** ``tick``, the same cycle, at the halt return.
    **Across a restart:** ``False``, so the first cycle of a new process is held
    exactly as it always was -- unknown is not a yes. **Which venue:** whatever
    ``self.broker`` is; a broker that publishes no reading (the simulator) is
    this process and always answers.
    """

    host_clock: HostClock | None = None
    """Both clocks, read together, for the host-sleep guard (OPS-D1).

    ``None`` is the real pair (UTC wall time and ``time.monotonic``). A callable
    so a test can put a machine to sleep -- wall clock +600 s, monotonic +2 s --
    without sleeping. See :mod:`tbot.ops.hostclock`, which says what the guard
    is for and what it is not.

    **Writer:** :meth:`begin_cycle`, called first thing by the loop
    (``Application.run_once``), and :meth:`_open_watch` for a bare ``tick``.
    **Readers:** :meth:`_stale_cycle` at the stage boundaries, and
    :meth:`_clear_to_send` immediately before every order. **Across a restart:**
    nothing is carried and nothing needs to be -- a new process reconciles
    before its first decision anyway. **Which venue:** none; a sleep is a
    property of the host, not of an account.
    """
    _armed_watch: CycleWatch | None = field(default=None, repr=False)
    """The stopwatch the loop started for the tick it is about to run."""
    _watch: CycleWatch | None = field(default=None, repr=False)
    """The stopwatch of the tick in progress; ``None`` outside one, and then
    every guard below reads "nothing seen" and the engine behaves as before."""
    _watch_result: CycleResult | None = field(default=None, repr=False)
    """The tick in progress's own result, so a refusal made deep inside a stage
    can say so in the cycle record without a ``result`` argument threaded
    through every caller."""
    _last_look: tuple[dt.datetime, float] | None = field(default=None, repr=False)
    """The last point at which both clocks were read together (the last cycle
    start, or the moment a sleep was found): what a wake *between* cycles is
    measured from."""
    _wake_note: str | None = field(default=None, repr=False)
    """A sleep found between cycles, waiting to be written into the next
    tick's record. Consumed by :meth:`_open_watch`."""
    _guard_refused: set[str] = field(default_factory=set, repr=False)
    """Contracts whose exit the clock guard held back before the interlock, this
    cycle. Read and cleared by :meth:`_forgive_refused_exits`, so a refusal that
    sent nothing is not later reported as a standing sell that would not come
    off (``EXIT NOT SENT: ... could not be confirmed withdrawn``)."""

    # ------------------------------------------------------------------ tick
    def tick(self, now: dt.datetime) -> CycleResult:
        started = time.monotonic()
        local = now.astimezone(ET)
        session = session_for(local.date())
        market_open = session is not None and session.contains(local)

        result = CycleResult(at=local, level=self.ladder.level, market_open=market_open)
        self.cycles += 1
        # Re-established every cycle, not just inside `_run_exits` (INTEGRATION-AUDIT-9NOV,
        # found 9 Nov 2026): `_run_exits` only runs `if acting.may_close`, so a cycle where
        # that gate is False -- the real repro was 21:00 ET, well after the close -- would
        # otherwise keep serving a STALE snapshot from whenever `_run_exits` last actually
        # ran, through `long_term_exit_snapshots()`, to anything that reads it (the parameter-
        # candidate handler). Reset here, unconditionally, so "this cycle has no fresh
        # snapshot" is always the honest default; `_run_exits` resets it again at its own
        # top, which is harmless and keeps that function correct standing alone.
        self._long_term_exit_snapshots = {}
        # LONG-TERM-GIVEBACK-SHADOW: the same reset, for the same reason -- a cycle where
        # `_run_exits` does not run (market closed) must not keep serving a stale reading.
        self._long_term_giveback_shadow = {}
        # LONG-TERM-TREND-SHADOW: the same reset, for the same reason.
        self._long_term_trend_shadow = {}
        # This cycle's two stopwatches (OPS-D1). Claimed here, from the loop,
        # where the clock it holds was made: see `tbot.ops.hostclock` for why a
        # monotonic budget cannot see the host sleep and the wall clock can.
        self._open_watch(now, result)

        # The attempt counters are per session, because the session is part of
        # what they count. Dropped on the turnover so a process that runs for
        # months does not carry every decision it has ever made.
        today = market_date(now)
        if self._attempts_day != today:
            self._attempts.clear()
            self._attempts_day = today

        # 1. Ingest, on a budget. Always runs, even outside the session, so
        #    learning and the event study keep receiving data on a closed day.
        #
        #    The chain goes first because every price in the system comes from
        #    it -- the limit, the greeks, the marks and every exit -- while news
        #    only modulates a thesis. So when the ingest budget is gone it is
        #    the news poll that is dropped, not the book. The order used to be
        #    the other way round, and with nothing timing either of them a slow
        #    feed could take the whole cadence before a gate had been evaluated.
        snapshot: ChainSnapshot | None = None
        fetched_chain = False
        if self._chain_due(now, market_open=market_open):
            fetched_chain = True
            try:
                snapshot = self.fetch_chain(now)
            except Exception as exc:
                result.errors.append(f"chain: {type(exc).__name__}: {exc}")
        else:
            # The market is shut and the book cannot have moved. Reuse the last
            # one rather than passing `None` down: a skipped fetch must not
            # blank the page or make the cycle look like a chain failure.
            snapshot = self.last_snapshot

        news: list[NewsItem] = []
        # Whether the poller actually answered this cycle. A skip or a raise
        # leaves `last_clusters` as the last world that was read -- see step 3.
        news_read = False
        spent = time.monotonic() - started
        if spent > self.ingest_deadline_s:
            # Skipped, not failed, and said out loud. The poller is **not**
            # called, so nothing replays here: this cycle's proposal has no
            # news thesis, which is the conservative direction, and
            # `last_clusters` keeps the last world that was read rather than
            # being overwritten with an empty one (step 3).
            result.errors.append(
                f"ingest over budget: the chain took {spent:.1f}s against a "
                f"{self.ingest_deadline_s:.0f}s ingest budget, so news was not "
                f"polled this cycle")
        else:
            try:
                news = self.fetch_news(now)
                news_read = True
            except Exception as exc:
                result.errors.append(f"news: {type(exc).__name__}: {exc}")
            spent = time.monotonic() - started
            if spent > self.ingest_deadline_s:
                result.errors.append(
                    f"ingest over budget: {spent:.1f}s against "
                    f"{self.ingest_deadline_s:.0f}s")

        result.news_items = len(news)
        result.chain_contracts = len(snapshot.quotes) if snapshot else 0
        # A cycle that slept through its own ingest holds a clock and a book
        # that are both old, and what it fetched after waking is stamped with
        # the clock it went to sleep on. Nothing below may be believed, not
        # even the spot trail, which would record the post-wake price at the
        # pre-sleep time. See `_stale_cycle`.
        if self._stale_cycle(result, "after the ingest"):
            result.elapsed_s = time.monotonic() - started
            return result
        if snapshot is not None and fetched_chain:
            # Only on a real fetch. Re-noting a reused snapshot would fill the
            # spot trail with copies of one price and make a flat weekend look
            # like a dense, calm market to anything reading the trail.
            self.last_snapshot = snapshot
            self.spot_trail.note(snapshot.spot, now)
            # DESIGN-live-trail-2026-09-28.md section S3: fed on exactly the
            # same "a real fetch, never a reused one" condition as the line
            # above, for the same reason -- re-noting a reused snapshot on a
            # closed or backed-off cycle would count a flat market as a run
            # of zero-return minutes and manufacture volatility from nothing.
            self._minute_sigma.note(snapshot.spot, now, source=snapshot.source)
            # VAL-3 survivor 4: tagged with the book's own source, as a
            # second statement rather than a `source=` kwarg on the call
            # above, so `test_both_call_sites_measure_a_trend_and_hand_it_
            # to_the_exit` (tests/test_trend_aware_hold.py) keeps finding the
            # exact call it greps the source for. `trend()` refuses to
            # difference a real-time reading against a 15-minute-delayed one
            # inside the same window; see `SpotTrail.trend` and `tag_last`.
            self.spot_trail.tag_last(snapshot.source)
            self._last_chain_at = now

        # 2. Capability level, from live health plus what we can price.
        marks = self._safe_marks(result)
        # A held contract nobody bids on is priced at nothing before anything
        # else reads the book. See `_mark_the_unsellable`: carrying it at what
        # was paid for it is the optimistic reading of absent data, and it is
        # what let a desk that had lost 24% of its float report 0.0%.
        marks, stranded = self._mark_the_unsellable(
            marks, snapshot, market_open=market_open)
        result.errors.extend(stranded)
        # And a contract that is past its expiry, for the same reason reached
        # by a different route: no book will ever quote it again, so freezing
        # on it freezes for ever while equity carries it at what was paid.
        # Run whatever the session, because the dashboard has to carry an
        # honest equity overnight and through a weekend, which is exactly when
        # an operator has time to act on it.
        marks, expired = self._mark_the_expired(marks, now)
        result.errors.extend(expired)
        unpriceable = self.portfolio.unpriceable(marks)
        # The kill switch. `kill_switch_daily_loss_fraction` had been declared
        # since the first version and passed to the ladder by nobody, so the
        # parameter existed, the config key existed, and the control could never
        # engage. Now it is computed from the book every cycle.
        killed, kill_why = self._kill_switch(local.date(), marks)
        if killed:
            result.errors.append(kill_why)
        # The cumulative drawdown halt, read and armed here rather than at the
        # gate it controls. The float does not move while the market is shut, so
        # the answer is the same either way -- but recording it on every cycle
        # means the dashboard carries the numbers overnight and through a
        # weekend, which is exactly when an operator has time to act on them.
        result.drawdown_halt = self._drawdown_gate(marks, result)
        if result.drawdown_halt:
            result.errors.append(result.drawdown_halt)
        # The consecutive-losing-days halt, read and armed on the same cycle and
        # for the same reason. It reads nothing but the book's own
        # `realised_by_day`, so it needs no marks and gives the same answer
        # overnight, at a weekend and mid-session -- which is what makes the
        # numbers still be on the dashboard on Sunday when an operator has time
        # to act on them.
        result.consecutive_loss_halt = self._consecutive_loss_gate()
        if result.consecutive_loss_halt:
            result.errors.append(result.consecutive_loss_halt)
        # The calendar-exhaustion alarm for the two halves of the scheduled-
        # event calendar that no refusal rule reads: deliveries (R17's
        # spanning check is earnings-only on purpose -- extending it cost 11
        # of 13 candidates in a live session, see r17_no_premium_across_
        # earnings's own docstring) and the macro releases (a day-granularity
        # halt there costs 41% of the trading year, see MACRO_NOTE). Neither
        # `deliveries_coverage` nor `macro_schedule_coverage` refuses a single
        # order -- see their own docstrings, and
        # test_macro_schedule_running_out_does_not_change_what_r17_refuses --
        # but until this call existed the two functions had no caller outside
        # the test suite: well-tested, pure, and invisible to the actual
        # running process, the same defect `earnings_coverage` had before
        # 2026-09-15. Recorded here, every cycle, open or shut, exactly like
        # the kill switch and the two halts just above -- "unknown is not
        # zero" applies to a hand-maintained calendar exactly as it applies to
        # a data feed, and an exhausted calendar must be visibly exhausted,
        # not silently quiet.
        for coverage, calendar_name in (
            (deliveries_coverage(now), "deliveries"),
            (macro_schedule_coverage(now), "macro"),
        ):
            if not coverage.covered:
                result.errors.append(f"{calendar_name} calendar: {coverage.gap}")
        # The venue's own last self-report, read and never re-taken. The loop
        # takes exactly one liveness round trip per cycle, immediately before
        # this tick, and a second one from in here would double the request rate
        # at the venue for no more information -- the same reasoning that keeps
        # the spot poll in `run_once` rather than in `get_marks`.
        halt = self._venue_halt(now)
        # Recorded as *this cycle's* halt only when it is the operative one.
        # Outside the session the desk is shut for a reason that is not the
        # venue, and a panel that blamed a closed market on a venue outage
        # would be stating a false cause -- on the one panel whose whole job is
        # to be believed when it alarms. The venue's reachability is still
        # published every cycle through `VenueStatus`, which is where "is
        # Webull working" is answered at 3am.
        result.venue_halt = halt if market_open else None
        # Two consecutive answers, or the hysteresis release below does not
        # apply. See `_venue_answered_last_cycle`.
        venue_confirmed = halt is None and self._venue_answered_last_cycle
        self._venue_answered_last_cycle = halt is None
        level = self.ladder.evaluate(
            now, market_open=market_open,
            has_unpriceable_position=bool(unpriceable),
            kill_switch=killed,
            venue_halt=halt,
        )
        result.level = level
        if unpriceable:
            result.errors.append(self._unpriceable_notice(unpriceable))
        else:
            self._unpriceable_cycles.clear()

        # 3. Score the news regardless of level, so a halted bot still learns.
        clusters = cluster_items(news)
        # Published only when the poller answered. On a skipped or failed poll
        # this was overwritten with `[]`, so the dashboard and the Strategy Lab
        # were handed an empty news world on every degraded cycle and recorded
        # it as a quiet one. The world last read is kept instead, and it is
        # visibly stale: the cycle's own errors say news was not polled, and
        # every item carries its own published time. This cycle's proposal and
        # `result.clusters` still use what this cycle read -- nothing.
        if news_read:
            self.last_clusters = clusters
        result.clusters = len(clusters)
        if clusters:
            result.top_confidence = max(
                score_cluster(c, now, ceiling=level.confidence_ceiling).confidence
                for c in clusters
            )

        # 3a. Does this process's broker actually hold what the book says?
        #
        #     **Before the halt return, deliberately, and before any decision.**
        #     Every gate below this line stops the desk trading; none of them
        #     changes where a position is. On 2026-09-21 the process swapped
        #     brokers at 19:17, and of the fourteen hours that followed all but
        #     the last three minutes were a shut market or a pre-bell cycle --
        #     exactly the cycles that return above. A check placed after them
        #     would have said nothing until 09:32:41, which is the moment the
        #     sale went out.
        #
        #     It needs nothing from the venue: it compares the book's own
        #     labels against `broker.venue`, which is a local attribute of the
        #     object this process is about to place orders through. So it costs
        #     no round trip and is correct on a cycle where reconcile never ran.
        #
        #     It reports. It does not repair: re-booking a position is a new
        #     decision the risk engine never approved, and a stage that
        #     silently re-created positions would be a second path to a book
        #     the risk rules never sized.
        self._check_venue_interlock(result)

        # L0 on an open market, with a venue that has answered on this cycle
        # and the one before, is the ladder's upgrade hysteresis and nothing
        # else. `is_halted` means "a shut market, or a venue that cannot be
        # reached", and this is neither -- yet the return below was keyed on
        # the level, not the cause, so the first cycle of every session skipped
        # reconcile, exits and the standing sells, and a held contract whose
        # mark flapped between cycles (target L4, then L1, then L4: never two
        # identical upgrades in a row) kept them skipped for as long as it
        # flapped, with nothing in the cycle record.
        #
        # Released to what L1_FROZEN permits -- reconcile, exits, protection,
        # **no new risk** -- because the confirmation the ladder is waiting for
        # is a confirmation to *open*, and closing is never gated on that.
        # `result.level` still reports the ladder's L0: that is its reading.
        hysteresis_hold = (market_open and level.is_halted and venue_confirmed)
        acting = Level.L1_FROZEN if hysteresis_hold else level
        if hysteresis_hold:
            set_by = ""
            try:
                if self.ladder.history:
                    set_by = f" (it was set by: {self.ladder.history[-1][2]})"
            except Exception:
                set_by = ""
            result.errors.append(
                f"{level.value} forbids opening while the ladder confirms its "
                f"way up{set_by}; the market is open and the venue answers, so "
                f"reconcile, exits and standing sells run this cycle and "
                f"nothing is opened until the upgrade is confirmed")

        if not market_open or acting.is_halted:
            # A halted desk says so, loudly, and names what is stranded by it.
            #
            # This return was silent, which is right for a closed market -- the
            # market being shut is not a refusal, it is the absence of a
            # question -- and wrong for a venue that has gone away, because then
            # there are open positions that cannot be closed and nothing else
            # in the cycle record would say so.
            if result.venue_halt:
                result.errors.append(self._halt_notice(halt, marks))
                log.error("%s", result.errors[-1])
            result.elapsed_s = time.monotonic() - started
            return result

        # 4. Reconcile before deciding anything. A crash must never produce a
        #    duplicate order (EC-71) -- and what the venue reports is **read**.
        #
        #    This was `self.broker.reconcile()`: a bare expression statement,
        #    the list thrown away, run once per process behind `if not
        #    self.reconciled`. Two consequences, and both were silent.
        #
        #    A fill the bot did not itself submit could never enter the book. An
        #    order whose outcome `submit` failed to establish, an order left
        #    working by a process that has since died, an execution a human
        #    caused at the venue: the adapter could see every one of them and
        #    had nowhere to put them. "Reconcile with the venue before any new
        #    decision" was unenforceable from the day it was written.
        #
        #    And once per process is the wrong cadence for the question. The
        #    venue fills between our cycles, not between our restarts.
        #
        #    So: every cycle, before exits and before entries, and the result is
        #    booked. The *first* reconcile keeps its old meaning exactly -- it is
        #    the gate, and a failure returns the cycle without trading. A later
        #    one is discovery, and a failure there leaves the book as it was and
        #    records why, because a venue hiccup on cycle 200 must not be able
        #    to stop the exit stage from closing a position.
        first_reconcile = not self.reconciled
        found: list[PlacedOrder] = []
        reconciled_now = False
        left = self.deadline_s - (time.monotonic() - started)
        if first_reconcile or left >= self.discovery_floor_s:
            try:
                # Before the call, like every submit. The adapter drops the
                # order-history read when there is not enough left to pay for
                # it, which is the difference between discovery seeing less on
                # one cycle and the cycle overrunning.
                self._offer_budget(started, sending=False)
                found = list(self.broker.reconcile() or [])
                self.reconciled = True
                reconciled_now = True
            except Exception as exc:
                result.errors.append(f"reconcile: {type(exc).__name__}: {exc}")
                if first_reconcile:
                    result.elapsed_s = time.monotonic() - started
                    return result
                found = []
        else:
            result.errors.append(
                f"discovery skipped: {left:.1f}s left of the "
                f"{self.deadline_s:.0f}s deadline, under the "
                f"{self.discovery_floor_s:.0f}s floor; the venue was not asked "
                f"what executed and the book is unchanged")

        # Never raises. A cycle never raises, and the stage whose job is to
        # discover a position we did not know about is the last one that may
        # take the cycle down with it.
        try:
            self._book_discovered(found, result, now, snapshot)
        except Exception as exc:
            log.exception("venue fill discovery failed; the book is unchanged")
            result.errors.append(f"discovery: {type(exc).__name__}: {exc}")

        # What the venue holds is now booked, and that is true whatever the
        # clock says. What this cycle was about to *do* about it was decided on
        # a clock and a book that a sleep may have just made old.
        if self._stale_cycle(result, "after the venue was reconciled"):
            result.elapsed_s = time.monotonic() - started
            return result

        # 4a. What the venue says is standing against each open position.
        #
        #     Built from **this** cycle's reconcile and from nothing else, and
        #     acted on only where that reconcile actually succeeded. A cycle
        #     whose reconcile raised, or whose reconcile the discovery floor
        #     skipped, reads UNKNOWN for every position and asks the venue
        #     nothing further.
        #
        #     That asymmetry is the whole of it. ``reconcile`` had already to be
        #     made to *raise* rather than return an empty list, because
        #     "returning an empty list on a network error would declare the
        #     venue empty". Here the empty answer does not open a position -- it
        #     says *this position is naked*, and the only sane response to naked
        #     is to place a protective sell, on top of the one that is very
        #     possibly already resting. One long contract with two sells against
        #     it is a naked short the moment the first fills, which is strictly
        #     worse than the unprotected position it was trying to fix.
        #
        #     Before the exits, because the exit interlock reads it: an exit
        #     must release the standing sell before submitting its own.
        #
        #     A no-op -- not one request, not a cheaper one -- while the switch
        #     is off, while the bot is in dry run, or against any broker that is
        #     this process rather than a socket. See :meth:`_protective_venue`.
        try:
            self._refresh_protection(now, result, reconciled=reconciled_now)
        except Exception as exc:
            # A cycle never raises, and the stage that decides whether a
            # *second* sell may be placed is the last one allowed to take the
            # loop down: an empty map reads UNKNOWN everywhere, which places,
            # amends and cancels nothing.
            log.exception("the protection map could not be built; every "
                          "position reads UNKNOWN for this cycle")
            self.protection = {}
            result.errors.append(f"protection: {type(exc).__name__}: {exc}")

        # 5. Exits, before anything else and before the may_open gate.
        #
        # Two orderings matter here and both were wrong.
        #
        # Exits must run *before* entries, because an exit must never be blocked
        # by a budget or trade-count limit meant to restrain new risk. Refusing
        # to close a position because the day's trade limit was reached is how a
        # small loss becomes the whole position.
        #
        # Exits must also run when the system is degraded. ``may_open`` is a
        # gate on taking *new* risk; closing is how risk is reduced, so it is
        # gated on ``may_close`` instead. A bot that loses a data feed and can
        # therefore no longer sell what it already holds has the failure exactly
        # backwards.
        if acting.may_close:
            try:
                result.exits = self._run_exits(now, marks, snapshot, started)
            except Exception as exc:
                result.errors.append(f"exits: {type(exc).__name__}: {exc}")
            # An exit that is placed and cancelled unfilled every cycle looked
            # identical to one that closed the position: `_log_exit` writes its
            # line either way and `summary()` counts the lines. Supervise for
            # silence, not only for exceptions.
            try:
                result.errors.extend(self.exit_findings())
            except Exception:
                log.exception("the unfilled-exit count could not be read; "
                              "trading is unaffected")

            # 5a. The standing sell, maintained. **After the exits, never
            #     before.**
            #
            #     An exit that has just closed a position must not race a
            #     reprice. Run first, this stage would ratchet -- or re-place --
            #     a protective sell on a lot the same cycle is about to sell,
            #     and the order it left behind would be a naked short seconds
            #     later, resting at a venue with nothing watching it. Run last,
            #     it reads a book the exits have already emptied and has
            #     nothing to do.
            #
            #     Inside ``may_close`` with the exits, and that costs nothing:
            #     every level except ``L0_HALTED`` answers True, and L0 returns
            #     the cycle two hundred lines above this -- unless it is only
            #     the ladder's hysteresis, when ``acting`` is L1. What it buys is that
            #     placing a closing order at the venue is gated exactly where
            #     closing a position in this process is, rather than in a second
            #     place that could drift away from it.
            #
            #     Not running this stage cancels nothing -- a resting order goes
            #     on resting -- which is what keeps it consistent with the rule
            #     that no halt, gate or budget may take a protective order off.
            try:
                # Placing, amending and cancelling a standing sell are orders
                # priced off this cycle's book; a cycle that slept through the
                # exit stage maintains none of them (OPS-D1).
                if not self._stale_cycle(
                        result, "after the exits and before the standing sells"):
                    self._maintain_protection(now, marks, snapshot, result)
            except Exception as exc:
                log.exception("the standing sells could not be maintained; "
                              "in-process exits are unaffected")
                result.errors.append(f"protection: {type(exc).__name__}: {exc}")

        # A sleep during the exit stage -- a submit polls the venue for up to
        # the cycle budget, in monotonic seconds -- leaves a cycle with a stale
        # clock about to open a position on it. No entry is built on one.
        if self._stale_cycle(result, "before the entry stage"):
            result.elapsed_s = time.monotonic() - started
            return result

        # 5b. The approval gate. **After the exits, deliberately.**
        #
        # A halted desk may not add risk and must still be able to shed it. The
        # exit stage above has already run on this cycle and is gated on
        # `may_close` alone, so nothing here can reach it -- which is the whole
        # distinction from the venue halt, where the venue is unreachable and an
        # exit cannot be sent at all. Here the venue is reachable and the desk
        # is choosing not to buy.
        #
        # A recorded refusal, never an exception: a cycle never raises, and a
        # halt that took the loop down would be a second outage rather than a
        # control. The reason names the remedy, because a warning that names a
        # problem and not its remedy gets read once.
        #
        # Two conditions share this gate and neither is folded into the other.
        # The drawdown halt asks how much of the float is gone; the streak halt
        # asks what shape the last few sessions were. Both wait for a person and
        # each has its own command, so `result` carries them as two fields and
        # the refusal log files them under two codes -- an operator who cannot
        # tell which halt they have cannot tell which command lifts it.
        #
        # **Recomputed here, not read from step 2.** All three loss brakes were
        # struck from the book as it stood *before* the exit stage, and the
        # exit stage is the only thing in a cycle that can realise a loss:
        # `_run_exits` calls `portfolio.apply_order` synchronously. So on the
        # one cycle where a stop takes the desk across a line, every brake
        # still read "clear" and the entry loop below ran. Executed against the
        # real Portfolio, float_state and losing_streak: a $500 float with $134
        # of older realised loss and one position opened today at $2.28 read
        # `breached` False and a 0.0% day at step 2; the -69% stop then
        # realised -$158, which is realised float equity $208.00 against a
        # $250.00 halt level and a 76.0% day against a 50% kill switch -- and
        # the gate, reading the two strings computed 140 lines earlier, let a
        # fresh $104 contract through, 50% of everything left, sixty seconds
        # before the latch armed.
        #
        # CLAUDE.md's "account state is recomputed for every candidate, never
        # once per tick" was being honoured for cash and friction and violated
        # for the three controls whose job is to stop trading altogether. The
        # step-2 reading is kept: it is what the dashboard carries overnight
        # and through a weekend, and it is the only one a closed market or a
        # halted ladder ever reaches, because both return before the exits.
        pre_exit_drawdown = result.drawdown_halt
        pre_exit_streak = result.consecutive_loss_halt
        result.drawdown_halt = self._drawdown_gate(marks, result)
        # Appended only where the halt is *new* on this reading. A halt that
        # was already standing at step 2 has already been recorded, and the
        # same refusal twice in one cycle's errors is two rows in the rejection
        # table for one fact.
        if result.drawdown_halt and pre_exit_drawdown is None:
            result.errors.append(result.drawdown_halt)
        result.consecutive_loss_halt = self._consecutive_loss_gate()
        if result.consecutive_loss_halt and pre_exit_streak is None:
            result.errors.append(result.consecutive_loss_halt)
        if result.drawdown_halt or result.consecutive_loss_halt:
            result.elapsed_s = time.monotonic() - started
            return result

        # The kill switch, on the same footing and for the same reason. It is
        # not re-fed to the ladder: `CapabilityLadder.evaluate` counts
        # consecutive confirmations on the way *up*, so a second call inside
        # one cycle would advance that counter on evidence from one moment.
        # The level published for this cycle stays the one struck at step 2 --
        # and is labelled by this refusal, which names the switch outright.
        killed_now, kill_now_why = self._kill_switch(local.date(), marks)
        if killed_now:
            if not killed:
                # New on this reading, so say both the measurement and what it
                # was that moved. A switch that was already engaged at step 2
                # has already put the ladder at L2_DEFENSIVE and is reported by
                # the refusal below; repeating it here would file one fact
                # twice and claim the exits caused it.
                result.errors.append(kill_now_why)
                result.errors.append(
                    "the kill switch engaged on this cycle's own exits; no new "
                    "position is opened today")
            result.elapsed_s = time.monotonic() - started
            return result

        if not level.may_open or snapshot is None:
            # Say why, every time.
            #
            # This return was silent. `_record_refusals` writes a row only when
            # a cycle reports something, so a refusal here produced no row, no
            # log line and nothing in `/api/blockers` -- the desk was shut and
            # the only evidence was an absence of orders, which is exactly what
            # a considered decision not to trade looks like. A dead critical
            # source pins the ladder at L2_DEFENSIVE, whose `may_open` is False,
            # and that state can persist for a whole morning.
            #
            # A hysteresis hold has already said why, above, and the ladder's
            # last reason ("market closed") would name a cause that no longer
            # holds.
            if not (hysteresis_hold and snapshot is not None):
                result.errors.append(self._why_not_opening(level, snapshot))
            result.elapsed_s = time.monotonic() - started
            return result

        # Nothing is opened inside the flatten window. Exits run before entries
        # in this same tick, so a position bought here is sold by the next one
        # for SESSION_END -- a full round trip of spread to hold a contract for
        # under twenty minutes, with the outcome decided by the clock rather
        # than by the thesis that bought it.
        if too_late_to_open(now, self._rules_at(now)):
            result.errors.append(
                "inside the session-end flatten window; no new positions")
            result.elapsed_s = time.monotonic() - started
            return result

        # What the entry loop below WILL refuse for a re-buy cool-off, said before anything is
        # proposed (DRIVE-NEXT-BEST, round 2): exits have run, so a contract sold in this very
        # tick is in it, and the answer is the loop's own (`_cooling_off`, `_profit_cooloff`) at
        # this tick's clock. A proposer that ranks only what the engine will take reads it.
        result.cooled_off = self.cooled_off(now)

        # 6. Propose, gate, and only then submit.
        try:
            intents = self.propose(snapshot, clusters, result)
        except Exception as exc:
            result.errors.append(f"propose: {type(exc).__name__}: {exc}")
            intents = []
        result.candidates = len(intents)

        # The volatility term structure R10 evaluates on, read once per cycle
        # off the same snapshot every candidate is priced from, and only where
        # there is something to judge -- it is a pass over the whole book, and
        # a cycle with no candidate has no rule to feed. See
        # :meth:`_term_structure`.
        term = self._term_structure(snapshot, local.date()) if intents else None

        # Keys already offered to the venue THIS tick, so a second candidate
        # describing the identical decision is never submitted twice inside
        # one cycle -- see the note where it is checked, below.
        offered_this_tick: set[str] = set()
        # LONG-TERM-ENTRY-READ (wave 3, plan row 16): the contracts a `long_term` entry has been offered on THIS
        # tick while the entry read is on. A fresh limit can differ from another proposer's identical decision,
        # so the key alone no longer says "the same contract twice"; only used while the mode is not `off`.
        offered_long_term_occs: set[str] = set()
        # A list, so a re-send of a cancelled `long_term` entry can be queued at its end and then taken
        # through every gate below as the loop's own next candidate (design E of the brief).
        intents = list(intents)
        if self._lost_fresh_entries:
            self._prune_lost_fresh_entries()
        # LONG-TERM-GATE-FIRST-SHADOW (wave 3): the first priced `long_term` candidate, with the very decision and
        # rule context its verdict was struck on, for the record after the loop. Read-only: see `_gate_first_look`.
        gate_first_seed = None

        for n, intent in enumerate(intents):
            if time.monotonic() - started > self.deadline_s:
                # Every intent the deadline stopped us reaching leaves a
                # rejection behind. It used to leave one boolean and nothing
                # else: the refusal log -- which on a session with no fills is
                # the entire dataset -- showed three candidates and one
                # decision, with nothing saying what became of the other two.
                # "Nothing qualified" and "we ran out of time" are different
                # facts and looked identical, and only one of them is a reason
                # to raise the deadline.
                self._record_truncation(result, intents[n:], started)
                break
            # Nothing the market has just falsified is bought straight back.
            # Recomputed per candidate like the account state beside it, and
            # for the same reason: an entry that fills changes the answer.
            cooling = self._cooling_off(now)
            held_back = [leg.quote.occ_symbol for leg in intent.legs
                         if leg.quote.occ_symbol in cooling]
            if held_back:
                occ = held_back[0]
                result.errors.append(
                    f"no entry in {occ}: its last round trip closed down "
                    f"${abs(cooling[occ][1]):,.2f} and it was stopped out "
                    f"{cooling[occ][0]:.2f} trading hours ago, inside the "
                    f"{self._cooldown_hours():.1f}-hour cooling-off window")
                continue
            # A contract just sold for a profit is not bought straight back at the ask:
            # exits run before entries in this very tick, and the spread is paid again for
            # the same thesis. Same shape as the loss cooling-off above and recomputed per
            # candidate for the same reason.
            sold = self._profit_cooloff(now)
            sold_back = [leg.quote.occ_symbol for leg in intent.legs
                         if leg.quote.occ_symbol in sold]
            if sold_back:
                occ = sold_back[0]
                result.errors.append(
                    f"no entry in {occ}: it was {self._rebuy_word(occ)} {sold[occ]:.0f} trading "
                    f"minutes ago, inside the "
                    f"{self._profit_cooloff_minutes():.0f}-minute window in which buying it "
                    f"back pays the spread again for the same thesis")
                continue
            # LONG-TERM-SAME-DAY (18 Nov 2026): while the same-day rule is on, no NEW long_term
            # entry in the last `LONG_TERM_LAST_ENTRY_BUFFER_MIN` minutes before the flatten: a lot
            # bought at 15:35 would be sold minutes later for a round trip of spread. Per intent
            # (the strategy read from the intent's own tag, never a guess), because the engine's
            # whole-tick gate above runs before `propose` and cannot tell one proposer from
            # another. A refused candidate is dropped before `priced_candidates`, so it leaves
            # no `long_term_prediction` row; the refusal is said in `result.errors`.
            if (_strategy_group_of(intent.meta.get("strategy")) == LONG_TERM
                    and long_term_exits.too_late_for_a_long_term_entry(
                        now, self._rules_at(now), self.config)):
                result.errors.append(
                    f"no entry in {intent.legs[0].quote.occ_symbol}: a long_term lot is sold "
                    f"the day it is bought, and the flatten window opens too soon "
                    f"({long_term_exits.LONG_TERM_LAST_ENTRY_BUFFER_MIN} minutes of margin "
                    f"before it), so the lot would be sold within minutes of its purchase")
                continue
            # LONG-TERM-PROFIT-FLOOR (fix round, 24 Nov 2026): after a floor sale NO new long_term entry, any contract and any side, for
            # `long_term_profit_floor_pause_min` trading minutes. Without it every floor sale was answered, in its own cycle, by an
            # entry in the neighbouring strike (the sold contract itself is held by the re-buy hold above). Per intent, the strategy read
            # from the intent's own tag; a refused candidate is dropped before `priced_candidates`, so it leaves no `long_term_prediction`
            # row; said in `result.errors` as a routine note.
            if _strategy_group_of(intent.meta.get("strategy")) == LONG_TERM:
                paused = self._profit_floor_pause_left(now)
                if paused is not None:
                    result.errors.append(
                        f"long_term: paused, a lot was sold by the profit floor {paused[0]:.0f} trading minutes ago; no new "
                        f"long_term entry (any contract, any side) until {paused[1]:.0f} trading minutes have passed "
                        f"(no entry in {intent.legs[0].quote.occ_symbol})")
                    continue
            # LONG-TERM-STOP-COUNT (24 Nov 2026): no new long_term entry once `long_term_max_stops_per_day` stops have closed lots on the
            # Eastern day, or for `long_term_pause_after_stop_min` trading minutes after the latest stop. Both are 0 (off) as shipped. Per
            # intent, the strategy read from the intent's own tag; a refused candidate is dropped before `priced_candidates` (no
            # `long_term_prediction` row, `risk_allowed` keeps its meaning) and said in `result.errors` as a routine note. Exits run before
            # this loop and are never held back by it.
            if _strategy_group_of(intent.meta.get("strategy")) == LONG_TERM:
                stop_hold = self._long_term_stop_hold(now)
                if stop_hold is not None:
                    result.errors.append(f"{stop_hold[1]} (no entry in {intent.legs[0].quote.occ_symbol})")
                    continue
            # Recomputed for every candidate, not once per tick. Cash, buying
            # power and the day's friction all move as orders fill, so a single
            # snapshot of account state would let a whole tick's worth of trades
            # through on a budget that only had room for one.
            #
            # The engine's clock is authoritative, and it is stamped *before*
            # evaluation. A proposer's own timestamp comes from whenever its
            # data was fetched, which would make the session gate judge the
            # wrong moment and would book the fill on the wrong day near
            # midnight, detaching it from the budget it should count against.
            intent = replace(intent, submitted_at=now)
            # PAPER-LOSS-HALTS-OFF: the tier of a would-be R7-exempt candidate is read ONCE here,
            # for R7's predicate below and for the submission gate further down, so the two
            # cannot disagree about one candidate (`promoted_strategies` re-reads the settings
            # table). Any other candidate reads it at the gate, as it always did.
            # R17-SPAN-LIFT (7 Dec 2026): the same single read serves the spanning lift's predicate, so R7's and R17's exemptions cannot disagree about
            # the tier of one candidate either.
            tier_blocked = (self._tier_blocks_submission(intent)
                            if self._r7_off_candidate(intent) or self._r17_span_lift_candidate(intent) else None)
            ctx = self._rule_context(now, marks, snapshot, term=term, intent=intent,
                                     tier_blocked=tier_blocked)
            decision = evaluate(intent, ctx)
            # LONG-TERM-ENTRY-READ: a re-send is the SAME decision taken again (its pair is already in
            # `priced_candidates`, and it replaces that pair below), so it adds no decision and no pair here.
            is_long_term = (intent.meta or {}).get("strategy") == LONG_TERM
            resend = is_long_term and isinstance((intent.meta or {}).get("entry_resend"), dict)
            if not resend:
                result.decisions.append(decision)
                # Kept whether or not the risk rules allowed it, and before the
                # `not decision.allowed` branch below -- a refusal is exactly the
                # observation the shadow loop wants, not one to be dropped here
                # and reconstructed later from a rejection code with no intent
                # beside it.
                result.priced_candidates.append((intent, decision))
                if gate_first_seed is None and is_long_term:
                    gate_first_seed = (intent, decision, ctx)
            if resend and not decision.allowed:
                self._resend_not_sent(
                    result, intent.legs[0].quote.occ_symbol,
                    f"the chain row's decision now refuses it ({';'.join(decision.reason_codes)})")
            if not decision.allowed:
                continue
            # TIER-PROMOTION (5 Nov 2026): a shadow-tier strategy's candidate is still priced,
            # still risk-evaluated and still recorded above with its TRUE decision -- the shadow
            # loop grades it exactly as if nothing here had changed -- it is simply never handed
            # to the venue. Checked AFTER `decision.allowed` (so a candidate that would have been
            # refused anyway is recorded as refused, not as "blocked by tier") and BEFORE
            # `dry_run` (a dry run must not mask which candidates the tier itself would have
            # stopped). An intent for an open real position's own protective/exit order never
            # reaches this loop at all -- see `_run_exits` -- so a strategy demoted mid-session
            # still exits for real every lot it already holds.
            if (tier_blocked if tier_blocked is not None
                    else self._tier_blocks_submission(intent)):
                continue
            if self.dry_run:
                continue
            key = self._idempotency_key(intent, now)
            if key in offered_this_tick:
                # Two proposers can describe the identical decision -- most
                # often the news path and the live signal desk's own
                # `conviction` (the desk's own reading, scored on its own
                # evidence: it is often *the same* reading). `_idempotency_key`
                # is deliberately built from the session, the contracts, the
                # size and the limit, and nothing about which proposer asked
                # -- "what identifies a decision" -- so a second candidate on
                # the identical key is not a second decision, it is the same
                # one asked twice inside one cycle. `Portfolio.apply_order`
                # would refuse the duplicate fill anyway (idempotent on this
                # same key), but not before `self.broker.submit` had already
                # returned the first candidate's own order object a second
                # time -- so `result.orders` carried the same fill twice, and
                # whichever candidate's belief the learning loop recorded
                # second was silently attributed to nothing (recording is
                # idempotent on the decision id too, and returns False rather
                # than overwriting). Skipped here, before the venue and the
                # ledger see it at all, so a fill is counted once and
                # attributed to whichever candidate reached it first -- the
                # one ranked best by the same ordering that chose it.
                result.errors.append(
                    f"{intent.legs[0].quote.occ_symbol}: an earlier candidate "
                    f"this cycle already asked for the identical contract, "
                    f"size and limit; not submitted a second time")
                continue
            # An entry, too. A new position opens wherever it fills, so this
            # can only bite when the book *already* holds the contract
            # somewhere else -- buying 2 more at the simulator against 3 held
            # at Webull. That is the branch `apply_fill` used to answer with a
            # `"webull+simulator"` label and a weighted-average cost struck
            # across two books, and there is no price that is true of both.
            entry_mismatch = next(
                (why for leg in intent.legs
                 if (why := self._venue_refusal(leg.quote.occ_symbol))
                 is not None), None)
            if entry_mismatch is not None:
                result.errors.append(entry_mismatch)
                log.error("%s", entry_mismatch)
                continue
            # **Not beside an entry whose fate is unknown.** The entry twin of
            # `_exit_outcome_unknown`. See `_lost_order_on`. Asked per
            # candidate, after the one before it may have just been lost. The
            # key goes with it: the lost decision's own retry is the adapter's
            # read by id, not a second order, and is let through.
            lost = self._lost_order_on(intent, key)
            lost_retry = False
            if lost is not None:
                # LONG-TERM-ENTRY-READ fix round 2 (verification B1): a candidate held beside a lost entry that
                # was priced off a fresh read is the trigger for the lost decision's OWN retry, under its own key
                # (the adapter only re-reads it and places nothing), as it is for an entry priced off the chain row.
                retry = self._lost_fresh_retry(intent, offered_this_tick)
                if retry is None:
                    result.errors.append(lost)
                    log.warning("%s", lost)
                    continue
                key, intent = retry
                lost_retry = True
                # One decision, one lot (re-verification R2-N1): the retry runs with the entry read off, so the
                # contract guard below never sees it. Once the re-read settles the lost order the register is empty
                # and a second candidate on this contract in this cycle is no longer held; it would read a fresh
                # price, get a new key and buy another lot. The contract is marked as offered, as every read entry's is.
                offered_long_term_occs.add(intent.legs[0].quote.occ_symbol)
                log.info("entry read: %s is held beside a lost entry priced off a fresh read; offering that lost "
                         "decision's own key so the adapter re-reads it (it places nothing)",
                         intent.legs[0].quote.occ_symbol)
            # LONG-TERM-ENTRY-READ (wave 3, plan row 16, L-C1): the price of a `long_term` entry is the ask of a
            # FRESH read of the picked contract, judged again by every rule, not the chain row's ask (a warm row
            # is up to minutes old). Only for a candidate every rule already allowed on the chain row, after the
            # tier, dry-run, same-key, venue and lost-order checks above, so the read can only REMOVE an entry the
            # book allowed and a candidate that was going nowhere sends no request. A failed read leaves the
            # order exactly as it was (line 58): the chain row's own intent goes. `_entry_read` never raises.
            book_intent = intent
            entry_mode = self._entry_read_mode() if is_long_term and not lost_retry else "off"
            entry_read: _EntryRead | None = None
            resend_budget_s: float | None = None
            if (entry_mode != "off" and not resend
                    and book_intent.legs[0].quote.occ_symbol in offered_long_term_occs):
                # A fresh limit makes the key differ from another candidate's identical decision, so the key
                # alone no longer says "the same contract twice": by contract, and before any request is spent.
                result.errors.append(
                    f"{book_intent.legs[0].quote.occ_symbol}: an earlier candidate this cycle already asked "
                    f"for the same contract; not submitted a second time")
                continue
            if entry_mode != "off":
                def judge_fresh(fresh, _at=now, _marks=marks, _snap=snapshot, _term=term, _blocked=tier_blocked):
                    # The rules on the FRESH price, on an account state built NOW for this candidate (never the
                    # one the chain row's verdict was struck on). It sits here, inside the candidate loop, on
                    # purpose: `tests/test_a_per_contract_cap_that_only_capped_one_order.py` fails the build for
                    # a rule context built outside a loop. The loop variables are bound as defaults (B023).
                    fresh_ctx = self._rule_context(_at, _marks, _snap, term=_term, intent=fresh,
                                                   tier_blocked=_blocked)
                    return evaluate(fresh, fresh_ctx), fresh_ctx

                entry_read = self._entry_read(
                    intent, snapshot, now, judge_fresh, started, mode=entry_mode,
                    resend=resend, was_reread=self._entry_is_a_reread(key))
                if entry_read.fault:
                    result.errors.append(entry_read.fault)
                if entry_read.note:
                    result.errors.append(entry_read.note)
                if resend and entry_read.action != "fresh":
                    self._resend_not_sent(result, book_intent.legs[0].quote.occ_symbol,
                                          entry_read.why or "the new read gave nothing to send")
                    continue
                if entry_read.action == "refuse":
                    # The refusal is the decision actually taken: it replaces the chain row's pair, so the
                    # prediction row and the refusal rows say what the rules decided on the fresh quote.
                    # (A fault after the read has no decision to file: the chain row's pair stays.)
                    if entry_read.decision is not None:
                        self._replace_priced_pair(result, entry_read.intent, entry_read.decision)
                        result.decisions.append(entry_read.decision)
                        if gate_first_seed is not None and gate_first_seed[0] is book_intent:
                            gate_first_seed = (entry_read.intent, entry_read.decision, gate_first_seed[2])
                    continue
                intent = entry_read.intent
                if entry_read.action == "fresh":
                    decision, ctx, resend_budget_s = entry_read.decision, entry_read.ctx, entry_read.budget_s
                    self._replace_priced_pair(result, intent, decision)
                    result.decisions.append(decision)
                    if not resend and gate_first_seed is not None and gate_first_seed[0] is book_intent:
                        gate_first_seed = (intent, decision, ctx)
                    # The limit moved, so the decision's identity did: the key, the same-tick and the lost-order
                    # checks are asked again on what will actually be sent. The lost-order check is by
                    # CONTRACT, and its one exception (the lost decision's own retry) needs the same key, which
                    # a re-struck limit no longer has: a re-priced entry beside a lost order is held.
                    key = self._idempotency_key(intent, now)
                    if key in offered_this_tick:
                        result.errors.append(
                            f"{intent.legs[0].quote.occ_symbol}: an earlier candidate this cycle already asked "
                            f"for the identical contract, size and limit; not submitted a second time")
                        continue
                    lost = self._lost_order_on(intent, key)
                    if lost is not None:
                        result.errors.append(lost)
                        log.warning("%s", lost)
                        continue
                offered_long_term_occs.add(book_intent.legs[0].quote.occ_symbol)
                if resend and entry_read.action == "fresh":
                    result.errors.append(
                        f"long_term: re-send after a cancel with no fill: {intent.legs[0].quote.occ_symbol}: "
                        f"first limit ${float(intent.meta['long_term']['entry_read'].get('first_limit') or 0.0):.2f}, "
                        f"new read ask ${intent.limit_price:.2f}, {resend_budget_s or 0.0:g} s of submit budget")
            # Marked before the attempt, not after: the outcome of the
            # attempt below is unknown until it returns (a timeout may have
            # reached the venue despite raising), and a second candidate on
            # this same key must not race it either way.
            offered_this_tick.add(key)
            try:
                self._offer_budget(started)
                if resend_budget_s is not None:
                    # The size the order-detail window was checked for (the exit retry's own rule):
                    # `_offer_budget` has just handed the adapter the whole of what the cycle has left.
                    self.broker.set_cycle_budget(resend_budget_s)
                order = self.broker.submit(intent, key)
                self._lost_fresh_entries.pop(key, None)       # the venue answered for this decision: nothing is lost
                # Before the book is touched, so what is recorded is what the
                # venue is left holding rather than what it briefly held.
                order = self._cancel_remainder(order, result)
                self._attempt_settled(key, order)
                # Only an order that did something is this cycle's order.
                # `result.orders` is what `summary()` prints as `ORDERS n`,
                # what `traded` reads and what `app._record_refusals` files as
                # a `buy` decision -- and it was appended unconditionally, so
                # a venue refusing every entry read as a desk that was trading,
                # and an identical re-proposal after a filled-and-closed round
                # trip reported the morning's FILLED order again on every
                # cycle. The book, the ledger and the protection below still
                # see every order exactly as before: each is idempotent on the
                # fill key, and this changes what is *reported*, not what is
                # booked.
                unreported = self._not_this_cycles_order(order)
                if unreported is None:
                    result.orders.append(order)
                else:
                    result.errors.append(unreported)
                # Before the book is touched: what this order spent has to be
                # counted while `_observe_day` can still tell an inherited
                # position from the one about to be added.
                self._record_entry(order, now)
                self._book_order(order, r7_exempt=(
                    (order.intent.meta or {}).get("strategy") == LONG_TERM))
                self._record(order)
                # The standing sell goes on the lot on the cycle that bought
                # it, not the next one. **After the book, deliberately**: the
                # protective order covers the whole held quantity, and the only
                # place the held quantity is known is the position the fill has
                # just created -- an order's own `intent.quantity` is what was
                # asked for, and a partial fill makes those two different
                # numbers. Selling the size that was asked for rather than the
                # size that arrived is a naked short of the difference.
                #
                # Waiting a cycle sounds harmless and is not: the gap is a
                # whole cadence, sixty seconds live, and the cycle that opened
                # a position is exactly the one that can end in a crash, a
                # deploy or a laptop lid.
                stale = self._stale_cycle(
                    result, "after the entry and before its standing sell")
                if not stale:
                    self._arm_protection(order, now, result)
                # LONG-TERM-ENTRY-READ (plan row 16, L-C2): ONE re-send of a CONFIRMED cancel with no fill,
                # queued as the loop's own next candidate so it goes through every gate again. After the
                # first order is recorded, so a failure of the queueing can lose nothing, and never in a
                # cycle the host slept in (the clock guard has just said so).
                if entry_read is not None and not resend and not stale:
                    queued = self._queue_entry_resend(order, book_intent, intent, entry_read.record,
                                                      started, result, mode=entry_mode)
                    if queued is not None:
                        intents.append(queued)
            except Exception as exc:
                # The outcome is unknown, so the key is not retired: the next
                # cycle's identical proposal reuses it and the venue returns the
                # order it already has instead of opening a second position.
                #
                # Not for the clock guard's own refusal (OPS-D1): nothing was
                # sent, and the cycle's record already carries it once, under
                # its stage name and with the seconds.
                if not isinstance(exc, HostSleptError):
                    result.errors.append(
                        f"submit: {type(exc).__name__}: {exc}")
                    if entry_read is not None and entry_read.action == "fresh":
                        # Remembered whole, under its own key, for `_lost_fresh_retry` (verification B1).
                        self._lost_fresh_entries[key] = intent

        self._gate_first_look(gate_first_seed, result, now, started)
        result.elapsed_s = time.monotonic() - started
        return result

    # ------------------------------------------------- host sleep (OPS-D1)
    def begin_cycle(self, now: dt.datetime) -> None:
        """Start this cycle's two stopwatches. The loop's first act of a cycle.

        Called by ``Application.run_once`` at the instant it makes the clock it
        will hand to :meth:`tick` -- not from inside ``tick``, because the stages
        that run before it (rates, the chart, the spot poll, the venue check)
        are network calls too, and a machine that slept in one of them arrives
        at ``tick`` holding a clock that is already old.

        It also does the second half of the guard: the look *between* cycles.
        If the wall clock has moved on by more than three cadences since the
        last cycle began and the monotonic clock saw almost none of it, the
        host was asleep while no cycle was running. No single cycle can see
        that, and what it leaves behind is a book, a set of marks and a list of
        what the venue holds that are all from before the sleep. The next
        decision is therefore taken through the engine's own first-reconcile
        gate (``reconciled = False``), the one every restart already goes
        through, and the finding is written into that cycle's record.

        Never raises: a clock that cannot be read leaves the engine behaving
        exactly as it did before this guard existed.
        """
        try:
            clock = self.host_clock or real_host_clock
            config = getattr(self, "config", None)
            limit = gap_threshold_s(config)
            watch = CycleWatch(clock, now, limit)
            self._armed_watch = watch
            look = (watch.wall0, watch.mono0)
            previous, self._last_look = self._last_look, look
            if previous is None:
                return
            cadence = float((config or {}).get("cycle_seconds") or 60.0)
            wake = wake_between(previous, look, cadence_s=cadence,
                                threshold_s=limit)
            if wake is None:
                return
            self.reconciled = False
            self._wake_note = (
                f"{STAGE_HOST_SLEEP_GAP}: the host slept {wake.slept_s:.0f}s "
                f"between cycles (consecutive cycle starts were "
                f"{wake.wall_gap_s:.0f}s apart on the wall clock and "
                f"{wake.mono_gap_s:.0f}s on the monotonic clock; the cadence "
                f"is {cadence:.0f}s and the limit {limit:.0f}s). The book, "
                f"the marks and the venue's order list held from before the "
                f"sleep are not trusted: this cycle reconciles with the venue "
                f"before it decides anything")
            log.error("%s", self._wake_note)
        except Exception:
            log.exception("the host clock guard could not start this cycle's "
                          "stopwatch; the cycle goes on without it")

    def _open_watch(self, now: dt.datetime, result: CycleResult) -> None:
        """Claim the stopwatch the loop armed for this tick, or start one now.

        A tick the loop did not arm (a test, a replay, ``--once``) is measured
        from its own start, which is still all of the cycle it controls. A
        stopwatch armed for a different clock is not reused: it measured some
        other cycle. Never raises.
        """
        try:
            armed, self._armed_watch = self._armed_watch, None
            if armed is None or armed.cycle_now != now:
                armed = CycleWatch(self.host_clock or real_host_clock, now,
                                   gap_threshold_s(getattr(self, "config", None)))
            self._watch = armed
            self._watch_result = result
            note, self._wake_note = self._wake_note, None
            if note is not None:
                result.errors.append(note)
        except Exception:
            self._watch = None
            self._watch_result = None
            log.exception("the host clock guard could not open this cycle's "
                          "stopwatch; the cycle goes on without it")

    def _declare_stale(self, note: str, *, slept: bool) -> None:
        """Write a refusal into the cycle record, once, and arrange the recovery.

        **Loud, not silent.** The sentence goes in ``result.errors`` -- which is
        what ``/api/cycles`` serves and ``app._record_refusals`` files in the
        rejection table, so it survives a restart and reaches the page -- and
        in the log at ERROR. The cycle's level reads ``L0_HALTED`` for the
        record: nothing may be sent this cycle, which is what that level means,
        and learning reads the level of a cycle to exclude a period the system
        was degraded in. The ladder itself is not touched; the next cycle
        evaluates it from live health as always. (Only the cycle that slept is
        marked: the cycle after a wake is healthy, on a fresh clock after a
        reconcile, and an entry it opens is not stamped impaired at birth.)

        **Recovery is the existing path.** ``reconciled = False`` makes the next
        tick take the gate that every restart takes: the venue is asked what
        exists before any decision, on a fresh clock from the loop.
        """
        watch, result = self._watch, self._watch_result
        if watch is None or result is None:
            return
        first = not (watch.said if slept else watch.session_said)
        if slept:
            watch.said = True
        else:
            watch.session_said = True
        if not first:
            return
        result.errors.append(note)
        result.level = Level.L0_HALTED
        if slept:
            self.reconciled = False
            # Counted from here, so the next cycle's look between starts does
            # not find the same sleep a second time.
            with contextlib.suppress(Exception):
                self._last_look = watch.clock()
        log.error("%s", note)

    def _stale_cycle(self, result: CycleResult, where: str) -> bool:
        """Has this cycle slept? The stage boundary's question; never raises.

        ``True`` means the caller must stop and return the result as it
        stands: nothing is sent, nothing is opened, and the record already says
        why. ``False`` is a pair of clock reads and a subtraction, and every
        cycle that has not slept goes straight through.

        The caller passes ``result`` for symmetry and for the test that reads
        the signature; the finding is written to the tick's own result
        (:attr:`_watch_result`), which is the same object.
        """
        watch = self._watch
        if watch is None:
            return False
        try:
            note = watch.sleep_note(where)
            if note is None:
                return False
            self._declare_stale(note, slept=True)
            return True
        except Exception:
            log.exception("the host clock guard failed at %s; the cycle goes "
                          "on as it would have without it", where)
            return False

    def _clear_to_send(self, now: dt.datetime | None = None) -> str | None:
        """The sentence that stops an order, or ``None`` if it may go.

        Two refusals, both made **before anything is sent**, which is the only
        kind of refusal that costs nothing:

        * the cycle slept (:meth:`CycleWatch.sleep_note`): its clock and every
          price it holds are old by the sleep;
        * the exchange is not open at the wall clock *now* -- the cycle's clock
          moved on by the real elapsed time (:meth:`CycleWatch.session_note`).
          This is "session end is judged at the moment of sending": a flatten
          built at 15:47 for "13 min to close" and held thirteen minutes by a
          hung call reaches the venue at 16:00:06, after the bell.

        ``now`` is the clock of the stage asking. When it is given and is not
        the clock of the tick in progress, the stage is being driven directly
        (a test, a tool) and is not part of the cycle this stopwatch measures;
        it is cleared, as it was before the guard existed.

        Never raises. A guard that fails reads as "clear": the cost of a guard
        bug must never be an exit that does not go.
        """
        watch = self._watch
        if watch is None:
            return None
        if now is not None and now != watch.cycle_now:
            return None
        try:
            note = watch.sleep_note("immediately before an order was sent")
            if note is not None:
                self._declare_stale(note, slept=True)
                return note
            note = watch.session_note()
            if note is not None:
                self._declare_stale(note, slept=False)
                return note
        except Exception:
            log.exception("the host clock guard failed before an order; the "
                          "order is judged as it would have been without it")
        return None

    def _forgive_refused_exits(self) -> None:
        """An exit the clock guard refused was never sent, so nothing is unknown.

        ``_run_exits`` treats every raise out of ``broker.submit`` as an exit
        whose outcome is unknown: it marks the contract, and the next cycle
        will not send a second sell until the venue has said nothing rests on
        it. That is right for a place that timed out and wrong for a refusal
        made *before* the place -- it would hold a flatten back a cycle, and
        longer if the venue's open orders cannot be read, because of an order
        that does not exist. The guard's own exception names itself in the
        record the stage left, so the mark is lifted for exactly those
        contracts and no others. A real submit that raised stays marked.

        The same goes for an exit the guard held back *before* the interlock,
        which the stage counts as one held by a standing sell that would not
        come off: that count is dropped for the contracts the guard named.
        """
        refused = getattr(self, "_guard_refused", None)
        if refused:
            for occ in list(refused):
                self._deferred_exit_cycles.pop(occ, None)
            refused.clear()
        for occ, (_, why) in list(self._unsent_exit_cycles.items()):
            if HostSleptError.__name__ in why:
                self._unsent_exit_cycles.pop(occ, None)
                self._exit_outcome_unknown.discard(occ)

    # ------------------------------------------------------ venue discovery
    def _book_discovered(self, orders: list[PlacedOrder], result: CycleResult,
                         now: dt.datetime, snapshot: ChainSnapshot | None) -> None:
        """Book what the venue says executed and this ledger does not hold.

        The stage that gives ``reconcile`` a consequence. It reads the list the
        cycle just asked for and writes the fills on it through **the same two
        paths a submitted fill takes** -- ``Portfolio.apply_fill`` and, by way
        of :meth:`_record`, ``storage.trades.record_order`` -- so the book, the
        ledger, ``realised_by_day``, ``friction_by_day`` and the venue label all
        move together, and a restart replays the result identically.

        **Idempotency is the whole game**, and it is a property of the key
        rather than of a check. See :meth:`_fill_key_base`.

        Three refusals, and each one says so out loud rather than dropping a
        row:

        * A sell of a contract this book does not hold. ``apply_fill`` refuses
          it anyway -- the opening branch would credit the proceeds and record
          an uncovered short, which R12 forbids and which has unbounded loss --
          but a refusal buried in an ERROR log is not a report. It is a finding:
          the venue executed something nobody here decided, or the book has
          drifted, and either needs a person.
        * A sell larger than the position, for the same reason. Booking it would
          close the position and open a short with the remainder.
        * A fill whose timestamp has no zone, which belongs to no session and
          therefore to no day's budget.

        **All of an order's new fills are booked, or none are.** A partially
        booked order would leave the ledger and the book disagreeing about an
        order that is one row in ``order_events``, and this venue places
        single-leg orders only (``WebullBroker._order_payload``), so in practice
        this is one fill.
        """
        if not orders:
            return
        # Lazy, and for the whole batch at once. Lazy because the ordinary cycle
        # discovers nothing and must not pay the held-quote fallback for it; for
        # the whole batch because a book built from one order's contracts and
        # then reused would have priced the second order's contract off a dict
        # that had never been asked about it, and reported its spread as
        # unavailable while the snapshot was carrying it.
        quotes: dict | None = None
        for order in orders:
            if not order.fills:
                # Nothing to BOOK -- and that is all this guard is entitled to
                # decide. It used to `continue` past the ledger as well, so a
                # cancelled standing sell, a rejected entry and an entry lost
                # at place never reached `on_order`: four venue orders on the
                # live ledger had no `order_events` row (AC-1, G-VENUE-2b).
                self._record_fill_less(order)
                continue
            base, unresolved = self._fill_key_base(order)
            if base is None:
                self._finding(result, unresolved)
                continue
            # The venue reports a **cumulative** filled quantity per leg, so
            # "have I seen `{base}:{i}`" is the wrong question. Buy 2, one
            # fills inside the cycle, the cancel times out, the remainder fills
            # a minute later: every later reconcile reports the order FILLED
            # 2 of 2, leg 0 is already booked under `{base}:0`, and the larger
            # cumulative was dropped down the `continue` below -- the branch
            # documented as "the ordinary case, and the one that must stay
            # silent". The book held 1, the venue held 2, `_run_exits` sold the
            # book's quantity, and one contract stayed at the venue for the
            # rest of its life against a measured 27%-a-day decay, with no log
            # line, no finding, no rejection row and no alarm.
            #
            # So: book the **delta**, under a key qualified by the cumulative
            # it brings the leg to. `{base}:{i}:{cumulative}` keeps the old
            # key's idempotency -- the same report twice still collides -- and
            # lets a genuinely larger execution through exactly once.
            pending = self._unbooked_deltas(base, order)
            if not pending:
                # The ordinary case, and the one that must stay silent: the
                # venue is reporting an order this process placed and already
                # booked. The key collided, which is the whole design working.
                continue
            refusals = [why for _i, f in pending
                        if (why := self._unbookable(order, f)) is not None]
            if refusals:
                for why in refusals:
                    self._finding(result, why)
                continue
            if quotes is None:
                quotes = self._discovery_quotes(
                    snapshot,
                    [f.occ_symbol for o in orders for f in o.fills])
            fills = list(order.fills)
            for i, f in pending:
                fills[i] = self._with_a_spread(order, f, quotes, result)
            # Before the book is touched, exactly as the submit path does it, so
            # `_observe_day` still sees what an earlier process left rather than
            # what this fill is about to add. The day comes from the *fill* and
            # not from the clock: `list_order_history` can report an order from
            # a previous session, and charging that against today's budget would
            # spend a day that is already over.
            #
            # One order is one trade however many reconciles it takes to fill.
            # Asked before anything below books, so "anything of this order
            # already in the book" still means an earlier cycle's booking.
            first_booking = not any(
                self.portfolio.booked_under(f"{base}:{i}")
                for i in range(len(order.fills)))
            self._charge_discovered_entry(pending, now,
                                          count_trade=first_booking)
            fill_keys: list[str | None] = [None] * len(fills)
            # A discovered fill of THIS process's own long_term order (the order keeps its intent)
            # adds to the R7-exempt tally like a submitted one; a venue order with no readable tag
            # is not exempt (the stricter direction).
            exempt = (getattr(getattr(order, "intent", None), "meta", None) or {}
                      ).get("strategy") == LONG_TERM
            before = dict(self.portfolio.friction_by_day) if exempt else None
            for i, _f in pending:
                # Qualified by the cumulative this leg reaches, so a later,
                # larger execution on the same leg is a different key.
                key = f"{base}:{i}:{abs(order.fills[i].quantity):g}"
                if self.portfolio.apply_fill(fills[i], fill_key=key):
                    fill_keys[i] = key
                    self._note_discovery(result, order, fills[i], key)
            if before is not None:
                self._note_r7_exempt_friction(before)
            if any(fill_keys):
                # Filed under the keys the book used, and only the legs it
                # applied. The ledger used to write every leg under the
                # unqualified "{base}:{leg}", so a remainder's row collided
                # with the partial's and a replay could not rebuild this book.
                # See `DiscoveredBooking`.
                self._record(_as_booked(order, base, fills, fill_keys))

    def _record_fill_less(self, order: PlacedOrder) -> None:
        """Give a venue order that filled nothing its ``order_events`` row.

        "Every venue order gets an ``order_events`` row" is a promise about the
        ledger, and booking a fill is a different act: this touches neither the
        book, the day's spend, the trade count nor the learning list. It hands
        the order to ``on_order`` -- ``record_order`` in ``app.build`` -- which
        writes the event and, having no fills, nothing else.

        **Only an order the ledger has never heard of.** ``known_order_key``
        answers from ``order_events.order_id``. A row already there -- this
        process wrote it at submission, or it is the lifecycle of a protective
        stop -- is the record, and a second ``seq``-0 row for the same
        ``order_id`` would violate ``UNIQUE(order_id, seq)`` and be reported by
        ``_on_order`` as an unrecorded book on every cycle. That answer also
        makes the write once per order rather than once per cycle, though the
        venue re-reports the day's history every cycle.

        **Filed under the key a later fill will resolve to.** A discovered
        order's row is keyed on the venue-anchored key ``_fill_key_base`` would
        return for it, and an order this process placed on its own key, so if
        the same order fills later ``known_order_key`` returns this row's key
        and the fill books under it, exactly once, across a restart.

        A ledger that cannot be asked records nothing and says so; the order is
        reported again next cycle. Never raises: called from the discovery
        stage, which must not cost the cycle.
        """
        if self.on_order is None:
            return
        try:
            if (self.known_order_key is not None
                    and self.known_order_key(order.order_id) is not None):
                return
            key = (order.idempotency_key if not order.discovered
                   else f"{VENUE_FILL_KEY_PREFIX}|"
                        f"{order.venue or VENUE_UNKNOWN}|{order.order_id}")
            self._record(_as_booked(order, key, [], []))
        except Exception as exc:
            log.warning("venue order %s (%s) filled nothing and could not be "
                        "recorded this cycle (%s: %s); it is retried next cycle",
                        order.order_id, order.status, type(exc).__name__, exc)

    def _unbooked_deltas(self, base: str,
                         order: PlacedOrder) -> list[tuple[int, Fill]]:
        """Each leg's *new* quantity since this book last saw it, as a fill.

        The venue's fill carries the cumulative filled quantity for its leg.
        This subtracts whatever is already booked under that leg and returns a
        fill for the difference, or nothing when there is none.

        Two key shapes are read, because a book rebuilt from a ledger written
        before this change holds the old unqualified ``{base}:{i}``. That key
        is treated as the whole of whatever it booked, which is what it was.
        """
        out: list[tuple[int, Fill]] = []
        for i, f in enumerate(order.fills):
            cumulative = abs(f.quantity)
            booked = 0.0
            for key in self.portfolio.booked_under(f"{base}:{i}"):
                tail = key[len(f"{base}:{i}"):]
                if tail == "":
                    # The pre-change key. It booked this leg once, for whatever
                    # the venue was reporting at the time, and nothing recorded
                    # how much. Treated as the full cumulative then known, which
                    # is the conservative reading: it can only *under*-book the
                    # delta, never double-book a quantity.
                    booked = max(booked, cumulative)
                elif tail.startswith(":"):
                    try:
                        booked = max(booked, abs(float(tail[1:])))
                    except ValueError:
                        # A key shape nobody wrote. Reported by being ignored
                        # rather than parsed into a number that is not there.
                        log.warning("unparseable discovery key %r; ignored", key)
            delta = cumulative - booked
            if delta <= 0:
                continue
            # A whole number of contracts is an ``int``. ``booked`` starts as
            # a float and key tails parse as floats, so this delta was always
            # one -- ``2 - 0.0`` is ``2.0`` -- and it flowed into
            # ``Position.quantity`` and then into the exit's
            # ``OrderIntent.quantity``, which the venue payload spells with
            # ``str()``: a sell of "2.0" contracts, and an exit key spelled
            # ``|2.0|`` live against ``|2|`` after a restart, which is two
            # client order ids for one decision (BLIND-RUN-A 2026-09-22,
            # survivor 4). A fractional delta is left exactly as it was: no
            # listed option trades in fractions, and rounding a quantity the
            # venue reported would be inventing one.
            if float(delta).is_integer():
                delta = int(delta)
            sign = 1 if f.quantity > 0 else -1
            out.append((i, replace(f, quantity=sign * delta)))
        return out

    def _fill_key_base(self, order: PlacedOrder) -> tuple[str | None, str]:
        """The key an order's fills are booked under, or why it cannot be had.

        Three cases, and the middle one is the one that matters.

        **An order this process placed** comes back from ``reconcile`` carrying
        the engine's own idempotency key, because the adapter looked it up in
        the map it has held since it placed it. ``"{that key}:{leg}"`` is
        character-for-character the key the submit path used, so the same fill
        submitted and then discovered collides by construction.

        **An order a previous process placed** comes back ``discovered``, with a
        synthetic key, because that map died with the process. The ledger is
        what survived: ``order_events.order_id`` holds the venue's own client
        order id and the row beside it holds the key the fills were filed under.
        Resolving through it is what makes a restart's rediscovery a no-op
        rather than a second position.

        **An order nobody here has a record of** -- a fill this process lost
        track of and never recorded, or something a human did at the venue --
        gets a venue-anchored key of its own. See
        :data:`VENUE_FILL_KEY_PREFIX`.

        Returns ``(None, why)`` when the ledger could not be *read*, which is
        not the same as a miss: minting a fresh key against an unreadable ledger
        is precisely how a fill already in the book gets booked a second time.
        Nothing is booked from that order on that cycle and the reason is
        reported.
        """
        if not order.discovered:
            return order.idempotency_key, ""
        venue = order.venue or VENUE_UNKNOWN
        if self.known_order_key is not None:
            try:
                known = self.known_order_key(order.order_id)
            except Exception as exc:
                return None, (
                    f"the venue reports order {order.order_id} at {venue} and "
                    f"the ledger could not be asked what key it was filed "
                    f"under ({type(exc).__name__}: {exc}); nothing is booked "
                    f"from it this cycle, because a fresh key against an "
                    f"unreadable ledger would double-count a position")
            if known:
                return known, ""
        return f"{VENUE_FILL_KEY_PREFIX}|{venue}|{order.order_id}", ""

    def _unbookable(self, order: PlacedOrder, fill: Fill) -> str | None:
        """Why this book will not take this fill, or ``None``.

        Checked *before* ``apply_fill`` rather than inferred from its return
        value, because that method answers "already applied" and "refused" with
        the same ``False`` and the two could not be more different.
        """
        where = f"{order.venue or VENUE_UNKNOWN} order {order.order_id}"
        if fill.filled_at.tzinfo is None:
            return (f"{where} reports a fill of {fill.occ_symbol} with a naive "
                    f"timestamp ({fill.filled_at.isoformat()}); it belongs to "
                    f"no session, so it is not booked")
        if fill.quantity == 0 or not (fill.price > 0):
            return (f"{where} reports a fill of {fill.occ_symbol} with quantity "
                    f"{fill.quantity} at {fill.price!r}; it is not booked")
        pos = self.portfolio.positions.get(fill.occ_symbol)
        held = pos.quantity if pos is not None else 0
        if fill.quantity < 0:
            if held <= 0:
                return (f"{where} reports a SELL of {abs(fill.quantity)} "
                        f"{fill.occ_symbol} at ${fill.price:.2f} and this book "
                        f"holds {held}. It is NOT booked and it is NOT dropped: "
                        f"applying it would invent an uncovered short, and "
                        f"discarding it would hide a real execution. Reconcile "
                        f"the position by hand.")
            if abs(fill.quantity) > held:
                return (f"{where} reports a SELL of {abs(fill.quantity)} "
                        f"{fill.occ_symbol} at ${fill.price:.2f} against a "
                        f"position of {held}. It is NOT booked: the excess "
                        f"would close the position and open a short with the "
                        f"remainder. Reconcile by hand.")
        # Last, and on purpose. A fill that is oversized *and* from the wrong
        # venue is both, and the size is the more specific finding -- it names
        # a quantity an operator can act on, where this names a configuration.
        # Ordering it after also keeps the two refusals above saying exactly
        # what they said before, so a book whose provenance was never recorded
        # reads no differently than it did.
        #
        # Reported here rather than caught from `apply_fill`, which raises: a
        # raise mid-batch would take the discovery stage down and leave the
        # remaining orders unexamined. Same reasoning as the two above.
        if held != 0 and pos is not None and venues_disagree(pos.venue,
                                                             fill.venue):
            return (f"{where} reports a fill of {fill.quantity:+g} "
                    f"{fill.occ_symbol} at ${fill.price:.2f} against a "
                    f"position of {held} this book holds at "
                    f"{pos.venue or VENUE_UNKNOWN}. It is NOT booked: two "
                    f"venues cannot both be where one position is, and "
                    f"averaging a cost across them would be true of neither. "
                    f"Reconcile by hand.")
        return None

    def _discovery_quotes(self, snapshot: ChainSnapshot | None,
                          symbols: list[str]) -> dict:
        """The current book for contracts a discovered fill names.

        The cycle's own snapshot first, then the held-quote fallback for
        anything it does not carry -- the same two sources, in the same order,
        that the exit stage prices against. Not a blend: the chosen source wins
        wherever it has a quote and the fallback only fills a gap.
        """
        by_symbol: dict = {}
        if snapshot is not None:
            by_symbol = {q.occ_symbol: q for q in snapshot.quotes}
        missing = [s for s in dict.fromkeys(symbols) if s not in by_symbol]
        if missing:
            for occ, quote in self._safe_held_quotes(missing).items():
                by_symbol.setdefault(occ, quote)
        return by_symbol

    def _with_a_spread(self, order: PlacedOrder, fill: Fill, quotes: dict,
                       result: CycleResult) -> Fill:
        """Give a discovered fill a friction figure, labelled as an estimate.

        ``Portfolio.apply_fill`` accumulates the day's friction only ``if
        fill.spread_at_fill``. A fill this process did not submit has none --
        the quote it was priced against belonged to a decision made somewhere
        else -- and leaving it unset silently zeroes R7's daily friction budget
        and the kill switch's friction term for that trade.

        Zero is forbidden and unknown is not zero, so the live chain's current
        quote for the same contract is used and ``Fill.spread_estimated`` is set
        on it. That flag is the whole licence for doing this: it travels into
        the ledger, survives a replay, and stops the number ever being read back
        as the spread that was actually crossed. It is **not** that spread. It
        is today's spread on the same contract, which is the nearest honest
        thing available and is stated as such.

        When no quote can be found the figure stays unset and the shortfall is
        reported, because a friction budget quietly missing a trade is the
        failure this is all about.
        """
        if fill.spread_at_fill is not None:
            return fill
        quote = quotes.get(fill.occ_symbol)
        spread = getattr(quote, "spread", None) if quote is not None else None
        if spread is None or spread < 0:
            self._finding(result, (
                f"{fill.occ_symbol} was discovered at "
                f"{order.venue or VENUE_UNKNOWN} and no current quote could be "
                f"found for it, so the spread it crossed is unknown and is left "
                f"unset rather than zeroed. The day's friction is understated "
                f"by this trade."))
            return fill
        log.warning("%s was discovered at %s with no spread of its own; the "
                    "current book's $%.2f is used as an ESTIMATE and is "
                    "labelled as one",
                    fill.occ_symbol, order.venue or VENUE_UNKNOWN, spread)
        return replace(fill, spread_at_fill=float(spread), spread_estimated=True)

    def _charge_discovered_entry(self, pending: list[tuple[int, Fill]],
                                 now: dt.datetime, *,
                                 count_trade: bool = True) -> None:
        """Charge a discovered *entry* against the day it was actually spent.

        R16's daily budget and the trade count restrain new risk, and a position
        opened by a process that is gone is new risk this one has inherited. The
        day is the fill's own Eastern date rather than ``now``: the venue's
        history can report an order from a previous session, and charging that
        against today's budget would spend a day that is already over.

        ``count_trade`` is ``False`` for an order this book has already booked
        part of. The spend is per contract and is charged on every delta; the
        trade count is per *order*, and charging it per delta counted a buy of
        2 that filled 1 then 2 across two reconciles as two trades, closing the
        daily trade limit early by one per growth (BLIND-RUN-A 2026-09-22,
        survivor 9).
        """
        debit = sum(f.price * 100.0 * f.quantity for _i, f in pending
                    if f.quantity > 0)
        if debit <= 0:
            return
        day = next((market_date(f.filled_at) for _i, f in pending
                    if f.quantity > 0), market_date(now))
        self._charge_entry(debit, day, count_trade=count_trade)

    def _note_discovery(self, result: CycleResult, order: PlacedOrder,
                        fill: Fill, key: str) -> None:
        side = "BOUGHT" if fill.quantity > 0 else "SOLD"
        estimated = " with an ESTIMATED spread" if fill.spread_estimated else ""
        line = (f"VENUE FILL: {order.venue or VENUE_UNKNOWN} {side} "
                f"{abs(fill.quantity)} {fill.occ_symbol} at ${fill.price:.2f} "
                f"on {fill.filled_at.isoformat()} under order "
                f"{order.order_id}; booked as {key}{estimated}")
        result.discovered.append(line)
        result.errors.append(line)
        log.warning("%s", line)

    @staticmethod
    def _finding(result: CycleResult, why: str) -> None:
        """A discovery this book would not take. Reported, never dropped."""
        line = f"VENUE FILL: {why}"
        result.discovered.append(line)
        result.errors.append(line)
        log.error("%s", line)

    # ------------------------------------------------- the venue interlock
    #
    # **The rule: this process may only sell what the venue it is wired to is
    # actually holding.** Not "should", not "normally" -- structurally, on
    # every path that can reach a broker, before anything is submitted and
    # again before anything is booked.
    #
    # It exists because on 2026-09-22 nothing did. A launchd plist edit at
    # 18:16 the previous evening removed `TBOT_PROTECTIVE_ORDERS_ENABLED`, and
    # the bootout/bootstrap that applied it also dropped `TBOT_ALLOW_WEBULL`,
    # which had never been in the plist and had been living in the environment
    # the old process inherited. From 19:17 the process ran the in-process
    # `SimulatedBroker` while the book held positions opened at Webull. The
    # ladder read L4. Reconcile ran and found nothing, because the simulator
    # has nothing to find. The dashboard was green.
    #
    # At 09:32:41 the theta exit fired on three positions and
    # `SimulatedBroker.submit` filled all three -- it has no holding check of
    # any kind, and correctly so: it is a market model, not a custodian. The
    # book went flat, the venue never received a sell, and six contracts
    # expiring 2026-09-25 were left at Webull with nothing watching them while
    # every cap afterwards sized against a book that was $586 light.
    #
    # A grep of this file for `pos.venue|position.venue|.venue !=|.venue ==`
    # returned no matches before this section existed. The only comparison
    # anywhere was in `Portfolio.apply_fill`, it ran on the *adding* branch
    # only, and all it did was build a `"webull+simulator"` label.
    #
    # Three gates, because one is a single point of failure:
    #
    # * :meth:`_check_venue_interlock`, once a cycle after reconcile, names
    #   every stranded position whether or not anything wants to trade it.
    # * :meth:`_venue_refusal`, on the entry and exit paths, refuses before
    #   `broker.submit` is reached at all -- and on the standing-sell path,
    #   before `protect` or `reprice_protection`, which place and amend sells
    #   too and were the one route it did not cover.
    # * `Portfolio.apply_fill`, which raises rather than book a fill whose
    #   venue is not the position's, so a broker that lies about its own name
    #   still cannot write a phantom close.
    def _venue_refusal(self, occ_symbol: str) -> str | None:
        """Why this process may not trade this contract, or ``None``.

        ``None`` is the ordinary answer and the fast one: nothing held, or the
        position's venue and this broker's agree, or either is unknown.
        Unknown is not a mismatch -- see :func:`tbot.risk.portfolio.venues_disagree`
        for why a position replayed off a pre-venue ledger must not become
        unsellable -- but it is not silent either: the sentence `_log_exit`
        writes already names ``unknown`` wherever that is what the provenance
        is.

        **Which venue is asking** is `self.broker.venue`, read at the moment of
        asking rather than from anything cached, because the whole failure is
        that the broker changed underneath a book that did not.
        """
        pos = self.portfolio.positions.get(occ_symbol)
        if pos is None or pos.quantity == 0:
            return None
        mine = getattr(self.broker, "venue", None)
        if not venues_disagree(pos.venue, mine):
            return None
        return self._mismatch_sentence(pos, mine)

    @staticmethod
    def _mismatch_sentence(pos: Position, mine: str | None) -> str:
        """The finding, with **both** numbers and **both** venue names in it.

        The venue is authoritative about what exists, so the sentence says what
        the book claims and what this process is wired to, and does not
        pretend to settle it: re-booking a position is a new decision the risk
        engine never approved, and this code does not take it.
        """
        return (
            f"VENUE MISMATCH: the book holds {pos.quantity} {pos.occ_symbol} "
            f"stamped at {pos.venue or VENUE_UNKNOWN}, and the broker this "
            f"process is wired to is {mine or VENUE_UNKNOWN}. No order for "
            f"this contract is submitted and no fill for it is booked while "
            f"the two disagree: a sell placed at {mine or VENUE_UNKNOWN} would "
            f"empty the book and leave the contract at "
            f"{pos.venue or VENUE_UNKNOWN} with nothing watching it. The venue "
            f"is authoritative about what exists; the book is not corrected "
            f"here, because re-booking a position is a decision the risk "
            f"engine never approved. Repair the broker this process runs "
            f"against, or close the position at "
            f"{pos.venue or VENUE_UNKNOWN} by hand.")

    def _check_venue_interlock(self, result: CycleResult) -> None:
        """Name every open position this broker is not the venue for.

        Run **once a cycle, after reconcile and before any exit or entry**,
        which is where "reconcile with the venue before any new decision"
        puts it. Not only where an exit fires: the fourteen hours between the
        plist edit and 09:32:41 were fourteen hours in which nothing wanted to
        trade and the book and the broker had already parted company. A check
        that only runs at the moment of the sale reports the disaster; this one
        reports the condition.

        The four things this repository asks be named:

        * **Writer and its cadence.** This method, once per :meth:`tick`, on
          every cycle, gated by nothing.
        * **Reader, and where it is visible.** ``CycleResult.errors``, which
          ``app._record_refusals`` writes to the rejection table and
          ``/api/blockers`` renders; ``CycleResult.venue_mismatches``, which
          :meth:`CycleResult.summary` prints in capitals into the cycle log
          line beside ``VENUE HALTED``.
        * **Across a restart.** Nothing is kept. It is recomputed from the
          book and from ``broker.venue`` on the first cycle of the new process,
          which is the only honest cadence for it -- the failure being caught
          *is* a restart with a different broker, so a remembered answer would
          be the previous process's.
        * **Which venue is asking.** ``self.broker.venue``, read here rather
          than passed in, and named in the sentence next to the book's own
          label so the two can be compared by eye.

        Never raises. A cycle never raises, and the stage whose job is to
        report that something is wrong is the last one that may take the loop
        down with it.
        """
        try:
            for pos in self.portfolio.open_positions:
                why = self._venue_refusal(pos.occ_symbol)
                if why is None:
                    continue
                result.venue_mismatches.append(why)
                result.errors.append(why)
                log.error("%s", why)
        except Exception as exc:
            log.exception("the venue interlock could not be evaluated")
            result.errors.append(
                f"venue interlock: {type(exc).__name__}: {exc}")

    # ---------------------------------------------------------------- venue
    def _venue_halt(self, now: dt.datetime) -> str | None:
        """Why the venue cannot be reached, from its own last reading.

        **This never calls the venue.** ``last_health`` is a cached attribute,
        published by the one liveness round trip the trading loop takes per
        cycle, and an adapter that does not have it is one that cannot go away.
        A call from here would be a second request per cycle at best and, on the
        cycle where the venue is already timing out, six more seconds spent
        discovering what the loop discovered a moment ago.

        Never raises. A halt that could itself fail the cycle would be a new way
        to stop the bot rather than a control on it, and the failure mode it
        would produce -- an exception on the path that decides whether it is
        safe to trade -- is the worst-shaped one in this file.
        """
        try:
            return venue_halt_reason(
                getattr(self.broker, "last_health", None), now,
                max_age_s=self._venue_reading_max_age())
        except Exception:
            log.exception("the venue halt check failed; the desk is shut for "
                          "this cycle, because an unreadable answer about "
                          "whether the venue is there is not a yes")
            return "the venue halt check itself failed; treating that as unreachable"

    def _venue_reading_max_age(self) -> float:
        """How stale a reading may be here, against *this* bot's cadence.

        A constant alone was a trap. The reading is refreshed once per cycle, so
        an operator who raised ``cycle_seconds`` past the constant would have
        had every reading arrive already expired and the desk halted for ever --
        with the panel reporting a venue that was answering perfectly well. A
        control that a configuration change can silently weld shut is not a
        control.

        Five cycles, floored at the shared constant. Five because the ladder
        already tolerates a missed observation or two and the alternative -- one
        or two cycles -- would halt on a single slow poll.
        """
        try:
            cadence = float(self.config.get("cycle_seconds", 60.0))
        except (TypeError, ValueError):
            cadence = 60.0
        return max(VENUE_READING_MAX_AGE_S, 5.0 * max(cadence, 0.0))

    def _halt_notice(self, halt: str, marks: dict[str, float]) -> str:
        """One sentence an operator can act on, with the exposure in it.

        The dangerous case is not the halt, it is the position inside it. It
        stays open, it cannot be closed, and nothing this process can do will
        change that until the venue comes back -- so the line says the symbol,
        the quantity and the cost basis rather than a count, and it says the
        consequence in words rather than leaving it to be inferred from a level.
        """
        venue = getattr(self.broker, "venue", None) or VENUE_UNKNOWN
        head = (f"VENUE HALTED: {venue} is unreachable ({halt}). No order is "
                f"attempted this cycle -- entries and exits alike.")
        try:
            held = list(self.portfolio.open_positions)
        except Exception:
            held = []
        if not held:
            return head + " Nothing is open, so nothing is stranded."
        at_risk = []
        for pos in held:
            try:
                basis = pos.cost_basis()
            except Exception:
                basis = None
            mark = marks.get(pos.occ_symbol)
            at_risk.append(
                f"{pos.occ_symbol} x{pos.quantity} "
                f"cost {'unknown' if basis is None else f'${basis:,.2f}'}"
                f"{'' if mark is None else f' mark ${mark:,.2f}'}")
        return (f"{head} {len(at_risk)} open position(s) CANNOT BE CLOSED "
                f"while it is down: " + "; ".join(at_risk))

    # ------------------------------------------------------------ truncation
    def _record_truncation(self, result: CycleResult,
                           dropped: list[OrderIntent], started: float) -> None:
        """Say which candidates the deadline cost, one rejection each.

        ``TRUNCATED`` is a synthetic rule code rather than a real rule, the
        same shape ``NO_CANDIDATE`` already uses in ``app._record_refusals``,
        which writes one row per failing verdict. Counting them is how an
        operator learns whether the 30-second deadline is generous or whether
        the tail of the ranking is never being examined at all -- and the
        ranking is ordered by cheapest friction, so what a truncation drops is
        systematically the most expensive candidates, not a random sample.
        """
        result.truncated = True
        elapsed = time.monotonic() - started
        for intent in dropped:
            legs = "+".join(leg.quote.occ_symbol for leg in intent.legs)
            result.decisions.append(RiskDecision(
                allowed=False,
                verdicts=[Verdict.fail(
                    "TRUNCATED",
                    f"{legs} never evaluated: {elapsed:.1f}s past the "
                    f"{self.deadline_s:.0f}s cycle deadline")],
            ))
        log.warning("cycle truncated at %.1fs; %d candidate(s) never evaluated",
                    elapsed, len(dropped))

    # ------------------------------------------------------------------ exits
    def _offer_budget(self, started: float | None, *,
                      floor: float | None = None, sending: bool = True) -> None:
        """Tell the broker how much of this cycle is left, before it is spent.

        A no-op for the simulator, which does no I/O. It matters for a venue on
        the other side of a socket: a submit late in a crowded cycle has less
        time than one early in an empty cycle, and only the engine knows the
        difference. Guarded because a broker that fails to *take* a budget must
        not be able to stop the order that was about to be gated.

        ``started`` is ``None`` when the exit path is driven directly by a test
        rather than by :meth:`tick`; the broker then keeps its own ceiling.

        ``floor`` is the least the caller will accept, and it exists because
        **an overrun was turning a budget into a refusal to close**. On a cycle
        where the ingest had already spent the whole deadline this returned a
        negative number, the adapter clamped it to 0.0, and ``submit`` raised
        before placing anything -- so every exit was refused at the venue,
        including a stop. Measured 27 times on 2026-09-14, against chain
        fetches of up to 37.6s on a 30s deadline.

        Entries truncate when the cycle runs long, which is correct: not taking
        a new position is a smaller harm than taking one badly. Closing is the
        opposite, and the repository's standing rule says so -- *closing is how
        risk is reduced, so it is never gated on the permission to take new
        risk*. An exit that runs the cycle eight seconds long is strictly
        better than a stop that is never sent.

        **It is also the last gate before an order (OPS-D1).** Called
        immediately before every ``broker.submit`` -- entries and exits alike
        -- it raises :class:`HostSleptError` when the cycle's clock cannot be
        trusted (the host slept in it, or it has run past the bell), so that
        nothing is sent. A floor does not override that: an exit priced and
        timed on a clock that is no longer true is not the stop this docstring
        is protecting. ``sending=False`` is for the one call that is not before
        an order, the reconcile's.
        """
        if started is None:
            return
        left = self.deadline_s - (time.monotonic() - started)
        if floor is not None:
            left = max(left, float(floor))
        try:
            self.broker.set_cycle_budget(left)
        except Exception:
            log.exception("broker refused a cycle budget; the submit goes ahead "
                          "on whatever ceiling it has of its own")
        # The last thing before the order: the one line every submit passes
        # through, entries and exits alike, and the one a stage cannot skip.
        # Reconcile calls this too and sends nothing, so it says `sending`. A
        # direct drive of the exit stage (`started is None`) has returned above
        # and has no cycle's clock to be stale.
        if sending:
            why = self._clear_to_send()
            if why is not None:
                raise HostSleptError(why)

    def _trail_step(self, pos, *, now: dt.datetime, quote, mark: float | None,
                    sellable: float | None, spot: float | None,
                    quote_age_s: float | None, sigma_1m: float | None,
                    sigma_1m_sample_count: int,
                    ) -> tuple[float | None, bool]:
        """This cycle's trailing stop for ``pos``, and whether it was
        freshly sized this cycle -- DESIGN-live-trail-2026-09-28.md sections
        S2-S4.

        Mirrors ``tbot.research.intraday_exit_replay.ExitLadder.observe``'s
        own trail block line for line: the same three functions
        (``update_high_water_mark``, ``trail_distance``, ``desired_stop``),
        in the same order, with the same "freeze, never guess" contract --
        because that one implementation is what section S2 requires the live
        engine and the research replay to share. See
        ``test_the_live_trail_and_the_replay_trail_agree_on_identical_inputs``.

        ``(None, False)`` -- no trail at all this cycle -- while the switch
        is off, or while this position was opened by an earlier process
        (section S5: a restart loses the high-water mark, and such a
        position keeps the fixed target for the rest of its life rather
        than a trail rebuilt lower than the one that was lost).

        While ``sellable`` cannot be read this cycle (a one-sided or crossed
        quote, or none at all), the high-water mark is left untouched -- the
        same gate ``ExitLadder.observe`` applies before it will touch its own
        state -- but N2 (fix-TRAIL-1-round2-required.md, counter-case C):
        **the last confirmed stop is still returned**, never dropped to
        ``None``, so ``should_exit`` can fire TRAIL on the same mark fallback
        STOP already uses (see ``should_exit``'s own ``fire_price``). Design
        section S2: "firing uses whatever quote exists, stale or not, exactly
        as STOP does." The second element is always ``False`` in this state
        -- nothing was freshly sized, so TARGET must come back for as long as
        the quote stays unreadable (S4 counter-case C). See
        ``test_a_one_sided_quote_switched_off_the_trailing_stop``.

        The second element of the pair is ``True`` only on a cycle whose own
        ``trail_distance`` call accepted every one of its inputs -- never
        merely because a trail is active from an earlier cycle. Section S4
        reads this to decide whether TARGET may be suppressed this cycle:
        an active trail that is *frozen* this cycle (a feed gap, a stale
        quote, a spread gone wide) must give TARGET back, because an
        un-raisable trail must not be what keeps a spiking winner open with
        no exit able to act on new information.
        """
        r = self.exit_rules or ExitRules()
        occ = pos.occ_symbol
        if not r.trailing_enabled:
            return None, False
        if pos.opened_at is None or pos.opened_at < self.process_started_at:
            return None, False
        if not (sellable is not None and math.isfinite(sellable)
                and sellable > 0):
            # N2: the high-water mark is not touched -- there is no fresh
            # reading to pair it against -- but whatever stop this process
            # last confirmed is still returned, never dropped, so a firing
            # rule can still act on it. Nothing is sized this cycle, so the
            # second element stays False.
            return self._trail_last_stop.get(occ), False
        prior_hwm = self._trail_hwm.get(occ, pos.avg_cost)
        prev = self._trail_prev_reading.get(occ)
        hwm = update_high_water_mark(
            prior_hwm=prior_hwm,
            entry_price=pos.avg_cost,
            previous=None if prev is None else (prev[0], prev[1]),
            current=(now, sellable),
            previous_quote_age_s=None if prev is None else prev[2],
            current_quote_age_s=quote_age_s,
            rules=r,
        )
        self._trail_hwm[occ] = hwm
        self._trail_prev_reading[occ] = (now, sellable, quote_age_s)
        abs_delta = None if quote is None else getattr(quote, "delta", None)
        spread = None if quote is None else getattr(quote, "spread", None)
        # A quote is two-sided exactly where it has a usable ``spread`` --
        # `OptionQuote.spread` is itself `None` on a one-sided, crossed or
        # non-finite quote (see `tbot.data.chain.OptionQuote.mid`), the same
        # condition this needs. `quote is None` (nothing quoted this
        # position at all this cycle) reads as unknown, never as "known
        # two-sided" -- `trail_distance` freezes on `one_sided=None` exactly
        # as it does on `True`.
        one_sided = None if quote is None else spread is None
        distance = trail_distance(
            abs_delta=None if abs_delta is None else abs(abs_delta),
            spot=spot,
            sigma_1m=sigma_1m,
            sigma_1m_sample_count=sigma_1m_sample_count,
            spread=spread,
            mid=mark,
            hwm=hwm,
            quote_age_s=quote_age_s,
            one_sided=one_sided,
            rules=r,
        )
        base_stop = pos.avg_cost * (1.0 - r.stop_fraction)
        desired = desired_stop(
            hwm=hwm,
            entry_price=pos.avg_cost,
            base_stop=base_stop,
            last_confirmed_stop=self._trail_last_stop.get(occ),
            distance=distance,
        )
        if desired is not None:
            # `desired_stop` already floors at `last_confirmed_stop`, so
            # this can only ever hold or raise it (section 2.3).
            self._trail_last_stop[occ] = desired
        return self._trail_last_stop.get(occ), distance is not None

    def _trail_look_text(self, pos, *, trail_stop: float | None,
                         trail_sized: bool) -> str:
        """One line of trail provenance for ``last_exit_look`` (section S6):
        active / frozen / not eligible, and why; the high-water mark; the
        stop.

        Called only while ``rules.trailing_enabled`` is ``True`` -- with the
        switch off ``last_exit_look`` is left exactly as it was before this
        feature existed (Requirement Zero). See
        ``test_the_switch_off_left_the_exit_look_exactly_as_before``.
        """
        if pos.opened_at is None or pos.opened_at < self.process_started_at:
            return "trail: not eligible (opened before this process started)"
        hwm = self._trail_hwm.get(pos.occ_symbol)
        if trail_stop is None:
            if hwm is None:
                return "trail: not yet active (no sizable reading yet)"
            return (f"trail: not yet active, high-water mark {hwm:.2f} "
                    f"(has not cleared entry plus the sizing distance)")
        state = "active" if trail_sized else "frozen (last reading kept)"
        hwm_text = f"{hwm:.2f}" if hwm is not None else "unknown"
        return f"trail: {state}, high-water mark {hwm_text}, stop {trail_stop:.2f}"

    def _loser_cut_peak(self, pos, *, now: dt.datetime, quote,
                        quote_age_s: float | None) -> float | None:
        """The highest readable printed bid ``pos`` has had since its fill, or ``None``.

        The writer and the reader of the loser cut's memory (STACK-1 / DYN-LITE; see
        :mod:`tbot.risk.loser_cut` for why it is not just a number in a dict). ``None`` means
        "do not cut", and it means it in five different ways, each said where it happens:

        * the switch is off -- **nothing is read, kept or written**, so a switch-off process is
          byte for byte the engine that existed before this;
        * the position is not a long lot with a known fill time;
        * the book holds a short anywhere (a spread's other leg, or a ledger inconsistency the
          exit stage refuses to manage): this lot is not a single leg this rule may sell alone;
        * the path since the fill is not established: a restart the recorded book could not
          bridge, or a stretch of more than five minutes this process did not read;
        * nothing readable has been printed yet.

        A lot opened by THIS process is watched from its fill. A lot opened before it started
        has its peak re-derived once from the recorded option book, which is what makes a
        restart not forget that a lot was once up $6. Never raises: a failure here is
        "unknown", and the real exit stage runs exactly as it would without the cut.
        """
        rules = self.exit_rules
        if rules is None or not rules.loser_cut_enabled:
            return None
        try:
            if pos.quantity <= 0 or pos.opened_at is None:
                return None
            if any(p.quantity < 0 for p in self.portfolio.open_positions):
                return None
            key = (pos.venue or VENUE_UNKNOWN, pos.occ_symbol, pos.opened_at)
            state = self._loser_peaks.get(key)
            if state is None:
                if pos.opened_at >= self.process_started_at:
                    state = fresh_state(pos.opened_at)
                else:
                    state = self._loser_cut_reseed(pos, now, rules)
            before = state.established
            state = observe_peak(
                state, now=now, bid=None if quote is None else getattr(quote, "bid", None),
                age_s=quote_age_s, max_age_s=rules.trail_max_quote_age_s)
            if before and not state.established:
                log.warning("loser cut: the path of %s since its fill is no longer "
                            "established (%s); the cut will not fire on this lot",
                            pos.occ_symbol, state.why)
            self._loser_peaks[key] = state
            return state.peak if state.established else None
        except Exception:
            log.exception("loser cut: the peak of %s could not be read; the cut will not fire "
                          "on it this cycle", getattr(pos, "occ_symbol", "?"))
            return None

    def _loser_cut_reseed(self, pos, now: dt.datetime, rules: ExitRules) -> PeakState:
        """A lot this process did not open: its peak, re-read from the recorded option book.

        Once per lot per process. The book is written by ``Application._record_history`` after
        every cycle, so it holds the bids the previous process saw. A book that cannot be read,
        or one with a hole, comes back "not established" and the cut then declines the lot.
        """
        from tbot.storage.option_book import load_option_book

        state = derive_peak_from_book(
            self.config.get("parquet_dir"), pos.occ_symbol, since=pos.opened_at, until=now,
            max_age_s=rules.trail_max_quote_age_s, loader=load_option_book)
        if state.established:
            log.info("loser cut: %s was opened before this process started; its highest "
                     "readable bid since the fill, $%.2f, was re-derived from the recorded "
                     "option book", pos.occ_symbol, state.peak if state.peak is not None else 0.0)
        else:
            log.warning("loser cut: %s was opened before this process started and its peak "
                        "could not be re-derived (%s); the cut will not fire on this lot",
                        pos.occ_symbol, state.why)
        return state

    def _giveback_reading(self, pos, *, now: dt.datetime, sellable: float | None, quote,
                          quote_age_s: float | None) -> GivebackReading | None:
        """This cycle's give-back verdict for ``pos``, or ``None`` when the rung is not in play.

        The writer and the reader of the rung's memory (PROFIT-TURN; see :attr:`_giveback_states`).
        One call per held long position per cycle, BEFORE ``should_exit``, whichever rung then
        sells: the memory has to see every reading, not only the ones on which nothing else fires.
        ``None`` means "no give-back this cycle" and it means it three ways, each said where it
        happens: the switch is off (**nothing is read, kept or written**, so a switched-off
        process is byte for byte the engine that existed before this), the position is not a
        single long leg with a known fill time (a short anywhere in the book is not a leg this
        rule may sell alone), or the step raised. A reading that exists but is ``fired=None`` is
        a different thing -- unknown, said in its ``why`` -- and sells nothing either.

        Never raises: a failure here is "unknown", and the real exit stage runs exactly as it
        would without the rung.
        """
        rules = self.exit_rules
        if rules is None or not rules.giveback_enabled:
            return None
        try:
            if pos.quantity <= 0 or pos.opened_at is None or not (pos.avg_cost > 0.0):
                return None
            if any(p.quantity < 0 for p in self.portfolio.open_positions):
                return None
            key = (pos.venue or VENUE_UNKNOWN, pos.occ_symbol, pos.opened_at)
            state, reading = giveback_step(
                self._giveback_states.get(key), price_paid=pos.avg_cost,
                opened_at=pos.opened_at, now=now, sellable=sellable,
                printed_bid=None if quote is None else getattr(quote, "bid", None),
                quote_age_s=quote_age_s, gate_dollars=rules.giveback_gate_dollars,
                fraction=rules.giveback_fraction,
                process_started_at=self.process_started_at, rules=rules)
            self._giveback_states[key] = state
            return reading
        except Exception:
            log.exception("giveback: the step failed for %s; the rung will not fire on it this "
                          "cycle and every other exit rule still runs",
                          getattr(pos, "occ_symbol", "?"))
            return None

    def _profit_floor_reading(self, pos, *, sellable: float | None, quote, quote_age_s: float | None,
                              update: bool = True) -> tuple[float | None, str | None]:
        """``(floor_peak, look_text)`` for a held ``long_term`` lot: its highest fresh printed bid since the fill, and the
        sentence the exit look carries. ``(None, None)`` when the floor is not in play, and it means it four ways, each said
        where it happens: the switch is not exactly ``True`` or the profile is not exactly ``paper`` (**nothing is read, kept or
        written**, so a switched-off process is byte for byte the engine that existed before this: the second lock behind the
        pin), the configuration's reader says the floor is off (a level not below the arm, a number out of range), the lot is
        not a long lot with a known fill time and a price paid, or the step raised.

        ``update=False`` reads the memory as it stands and writes nothing: the line beside a manual Sell asks the strategy's
        own rules what they would have said and observes nothing. The peak is ``None`` for a lot this process has seen no
        fresh printed bid of (a restart, or a quote that was stale): unknown is not armed. Never raises: a failure here is
        "unknown", and the real exit stage runs exactly as it would without the floor."""
        try:
            cfg = self.config
            if not (cfg.get("long_term_profit_floor_enabled") is True and cfg.get("profile") == PAPER):
                return None, None
            if pos.quantity <= 0 or pos.opened_at is None or not (pos.avg_cost > 0.0):
                return None, None
            prof = long_term_exits.profit_floor_profile(cfg)
            if not prof.profit_floor_enabled:
                return None, None
            key = (pos.venue or VENUE_UNKNOWN, pos.occ_symbol, pos.opened_at)
            peak = self._profit_floor_peaks.get(key)
            if update:
                if key not in self._profit_floor_peaks and pos.opened_at < self.process_started_at:
                    log.info("profit floor: %s was opened before this process started; whether it was armed is unknown, "
                             "so it is not armed until a fresh printed bid reaches the arm level", pos.occ_symbol)
                peak = long_term_exits.next_floor_peak(
                    peak, sellable, None if quote is None else getattr(quote, "bid", None), quote_age_s)
                self._profit_floor_peaks[key] = peak
            return peak, long_term_exits.profit_floor_look_text(peak, pos.avg_cost, prof)
        except Exception:
            log.exception("profit floor: the reading failed for %s; the floor will not act on it this cycle and every "
                          "other exit rule still runs", getattr(pos, "occ_symbol", "?"))
            return None, None

    def _stop_reading(self, pos, *, sellable: float | None, quote, quote_age_s: float | None,
                      update: bool = True) -> tuple[float | None, bool]:
        """``(previous_fresh_bid, memory_applies)`` for a held ``long_term`` lot: the stop's second reading
        (LONG-TERM-STOP-2READINGS). ``(None, False)`` is the PLAIN stop, and it means it five ways, each said where it happens: the
        switch is not exactly ``True`` or the profile is not exactly ``paper`` (**nothing is read, kept or written**: the second
        lock behind the pin), the configuration's reader says the rule is off (a hard line not above the stop), the lot is not a long
        lot with a known fill time and a price paid, the lot was opened before this process started (no measured reading path: said
        once at INFO, nothing kept), or the step raised.

        With ``update`` (the live exit stage) the memory is overwritten with THIS cycle's fresh bid and the PREVIOUS value is what is
        returned, so ``decide`` never judges a reading against itself; the new value is a function of the very quote, sellable and
        age ``decide`` gets, and a stale cycle leaves the memory as it was. ``update=False`` reads what stands and writes nothing: the
        line beside a manual Sell asks the strategy's own rules what they would have said and observes nothing. Never raises: a
        failure here is the plain stop, and the real exit stage runs exactly as it would without the rule."""
        try:
            cfg = self.config
            if not (cfg.get("long_term_stop_second_reading") is True and cfg.get("profile") == PAPER):
                return None, False
            if pos.quantity <= 0 or pos.opened_at is None or not (pos.avg_cost > 0.0):
                return None, False
            if not long_term_exits.profit_floor_profile(cfg).stop_second_reading:
                return None, False
            key = (pos.venue or VENUE_UNKNOWN, pos.occ_symbol, pos.opened_at)
            known = self._stop_readings.get(key)
            if known is None:
                if pos.opened_at < self.process_started_at:
                    if update:
                        self._stop_readings[key] = (None, False)
                        log.info("stop second reading: %s was opened before this process started; its fresh readings so far are "
                                 "unknown, so the plain stop applies to it (sold at the first fresh reading at or under the line)",
                                 pos.occ_symbol)
                    return None, False
                known = (None, True)
            if not known[1]:
                return None, False
            previous = known[0]
            if update:
                self._stop_readings[key] = (long_term_exits.next_stop_reading(
                    previous, sellable, None if quote is None else getattr(quote, "bid", None), quote_age_s), True)
            return previous, True
        except Exception:
            log.exception("stop second reading: the reading failed for %s; the plain stop applies this cycle and every other exit "
                          "rule still runs", getattr(pos, "occ_symbol", "?"))
            return None, False

    def _trend_closes(self, now: dt.datetime) -> tuple[list[tuple[dt.datetime, float]], str]:
        """The closed 1-minute closes the chart-reading exit may read, oldest first, and why not.

        ``([], why)`` is the answer whenever there is no chart to read, and every such answer
        withholds the rung rather than guess: no bar source wired, no usable series, no closed
        regular-session bar, or a book more than one bar behind (the design's ``missed_bars <=
        1``: a vendor that has stopped advancing still answers 200, and a stale chart is not a
        trend). A bar counts only once its whole minute has passed (``closed_only``), because a
        forming bar is the same-bar fill in another costume. Never raises: a failing read is "no
        chart this cycle" and the ladder runs without it.
        """
        cached = self._trend_bars_cache
        if cached is not None and cached[0] == now:
            return cached[1], cached[2]
        closes: list[tuple[dt.datetime, float]] = []
        why = "no bar source is wired to the exit stage"
        fetch = self.fetch_bars
        if fetch is not None:
            try:
                series = fetch(now)
                if series is None:
                    why = "the 1-minute bar book has no usable series this cycle"
                else:
                    closed = series.regular_session().closed_only(now)
                    behind = closed.missed_bars(now)
                    if not closed.bars:
                        why = "no closed regular-session 1-minute bar yet"
                    elif behind > 1:
                        why = (f"the newest closed 1-minute bar is {behind} bars behind "
                               f"(more than one)")
                    else:
                        closes = sorted(
                            ((b.ts, float(b.close)) for b in closed.bars
                             if math.isfinite(b.close) and b.close > 0.0),
                            key=lambda r: r[0])
                        why = "" if closes else "no usable close among the closed bars"
            except Exception:
                log.exception("trend: reading the 1-minute bars failed; the chart-reading "
                              "exit has no chart this cycle and every other rule still runs")
                closes, why = [], "reading the 1-minute bars failed"
        self._trend_bars_cache = (now, closes, why)
        return closes, why

    def _trend_verdict(self, pos, *, now: dt.datetime) -> TrendVerdict | None:
        """``donchian_trend_verdict`` for ``pos`` on this cycle's closed bars, or ``None``.

        The producer ``ExitRules.trend_mode`` never had (the wiring audit's DEAD item 1): until
        13 Oct 2026 ``trend_verdict`` was passed by nobody in production, so the mode was a
        switch wired to nothing. ``None`` means "the rung is not in play" -- the mode is
        ``off``, the position is not a single long leg with a known fill, or the step raised.
        A verdict that exists with ``fired=False`` is the other thing: no chart, too few bars
        since the entry, or no adverse edge, said in its ``reason``. Never raises.
        """
        rules = self.exit_rules
        if rules is None or rules.trend_mode == "off":
            return None
        try:
            if pos.quantity <= 0 or pos.opened_at is None:
                return None
            closes, why = self._trend_closes(now)
            if not closes:
                return TrendVerdict(False, reason=f"no chart to read: {why}")
            return donchian_trend_verdict(
                occ_symbol=pos.occ_symbol, closes=closes, opened_at=pos.opened_at, rules=rules)
        except Exception:
            log.exception("trend: the verdict failed for %s; the chart-reading exit will not "
                          "fire on it this cycle and every other rule still runs",
                          getattr(pos, "occ_symbol", "?"))
            return None

    def _trend_shadow_fresh_bid(self, sellable: float | None, quote, quote_age_s: float | None) -> float | None:
        """The bid the trend SHADOW may price its counterfactual sale on (F7, D2, 24 Nov 2026), or ``None``.

        :func:`tbot.risk.exits.fresh_printed_bid`, the function the give-back rung and the real
        ``long_term`` target already use: the lower of the sellable bid and the printed bid, ``None`` when
        the quote is older than ``trail_max_quote_age_s`` (30 s), unstamped, or not a finite positive
        number. Never raises -- a fault is "no price" and logged: this sits inside the exit stage's own
        per-position ``try``, and a record must never be able to skip a real exit.
        """
        try:
            return fresh_printed_bid(sellable, None if quote is None else getattr(quote, "bid", None),
                                     quote_age_s, self.exit_rules or ExitRules())
        except Exception:
            log.exception("trend shadow: the fresh bid could not be read; the counterfactual sale is "
                          "not priced this cycle and every real exit rule still runs")
            return None

    def _macd_rsi_verdict(self, pos, *, now: dt.datetime) -> MacdRsiExitVerdict | None:
        """The MACD/RSI strategy's verdict for ``pos`` this cycle, or ``None`` when it is not in play.

        The reader of :attr:`macd_rsi_exit` (MACD-RSI, 18 Oct 2026). ``None`` means "no indicator
        exit for this position" and means it four ways, each said where it happens: no hook is
        wired, no exit rules, the switch is off (**nothing is read, kept or written -- the hook is
        not even called**, so a switched-off process is byte for byte the engine that existed
        before this), or the hook answered ``None`` (a lot another strategy opened) or answered
        something that is not a :class:`MacdRsiExitVerdict`. A verdict that exists with
        ``fired=False`` or ``fired=None`` is a different thing -- read and not reversing, or
        unreadable -- and sells nothing either.

        Never raises: a producer that fails is "no verdict this cycle", logged, and the real exit
        stage -- every other rung, the stop above all -- runs exactly as it would without it.
        """
        rules = self.exit_rules
        hook = self.macd_rsi_exit
        if hook is None or rules is None or not rules.macd_rsi_exit_enabled:
            return None
        try:
            verdict = hook(pos, now)
        except Exception:
            log.exception("macd_rsi exit: the producer failed for %s; the indicator exit will not "
                          "fire on it this cycle and every other exit rule still runs",
                          getattr(pos, "occ_symbol", "?"))
            return None
        return verdict if isinstance(verdict, MacdRsiExitVerdict) else None

    def _is_long_term_lot(self, pos) -> bool:
        """Is ``pos`` a position the long-term strategy opened (LONG-TERM, 27 Oct 2026)?

        The reader of :attr:`long_term_lot`. ``False`` with no hook wired (the strategy off, or
        a hand-built engine -- the tests, the lab, a replay) and ``False`` when the hook raises:
        the conservative answer for "cannot tell" is the ordinary ``should_exit`` path, never the
        new one. This is what :meth:`_run_exits` reads to decide which function manages a held
        position this cycle, so a switched-off process dispatches every position through
        ``should_exit`` exactly as it always has.
        """
        hook = self.long_term_lot
        if hook is None:
            return False
        try:
            return bool(hook(pos))
        except Exception:
            log.exception("long-term lot producer failed for %s; managed by the ordinary "
                          "exit ladder this cycle", getattr(pos, "occ_symbol", "?"))
            return False

    def _counts_in_the_long_term_envelope(self, pos) -> bool:
        """Does ``pos`` count toward R21's envelope on the cost of the open ``long_term`` lots?

        Like :meth:`_is_long_term_lot`, except for a hook that RAISES (PAPER-5, 21 Nov 2026). For the
        exit dispatch "cannot tell" is the ordinary ladder; for a cap on what is committed it is the
        lot counted: reading a lot the engine could not classify as zero cost is unknown read as zero,
        and R15 counts it anyway. A hook that answers False (another strategy's lot) stays out, and
        with no hook wired (the strategy off) nothing counts. The stricter reading acts only on a fault,
        and only toward refusing a ``long_term`` entry."""
        hook = self.long_term_lot
        if hook is None:
            return False
        try:
            return bool(hook(pos))
        except Exception:
            log.exception("long-term lot producer failed for %s; its cost is counted in the "
                          "long_term envelope this candidate (unknown is not zero)",
                          getattr(pos, "occ_symbol", "?"))
            return True

    def flatten_window_min(self, now: dt.datetime) -> float:
        """The session-end flatten window in minutes before the close at ``now``: the exit
        ladder's own ``close_before_end_min``, lengthened by the release-aware rules
        (:meth:`_rules_at`: 20 normally, 30 on the two days before a release and on the day of an
        after-the-close release). The one reading the
        long-term exit (:func:`tbot.paper_trading.risk.long_term_exits.decide`) and the
        parameter-candidate test of it (``Application._build_long_term_candidate_context``) share,
        so a hypothetical ``long_term`` lot is sold at the minute the live lot would be
        (LONG-TERM-SAME-DAY). Never raises (``_rules_at`` logs and falls back)."""
        return (self._rules_at(now) or ExitRules()).close_before_end_min

    def _stale_sale_window_min(self) -> float | None:
        """The lead in minutes the exit stage hands ``long_term_exits.decide`` for the close sale off an old print, or ``None``.

        LONG-TERM-SESSION-END-STALE (24 Nov 2026). Two locks, the profit floor's pattern: the key is exactly ``True`` (the reader
        of :func:`tbot.paper_trading.risk.long_term_exits.stale_sale_before_end_min`; a value that is not a bool, or a missing
        key, reads OFF) AND the profile is exactly ``paper`` (so a prod profile, a missing profile or ``"Paper "`` never passes the
        window, whatever the key says). The configuration is the boot snapshot: a settings row needs a restart. Never raises."""
        try:
            cfg = self.config
            if cfg.get("profile") != PAPER:
                return None
            return long_term_exits.stale_sale_before_end_min(cfg)
        except Exception:
            log.exception("the close sale off an old print could not read its switch; it is OFF this cycle")
            return None

    def _note_stale_close_sale(self, pos, decision, now: dt.datetime) -> None:
        """One ERROR line, the first cycle the close sale off an old print is DECIDED for a lot on an Eastern day. Never raises.

        It is written right after ``decide``, before the exit loop's own checks (the dry run, the interlocks, the venue), so it says the lot is
        DUE to be offered and never that an order was sent: a later cycle that does send writes no second line (the exit line and the order's
        meta carry every attempt). The key is the contract AND the Eastern date, so a second lot has its own line (``test_a_second_lot_was_swallowed_by_the_once_a_day_error_key``)."""
        try:
            key = (pos.occ_symbol, now.astimezone(ET).date())
            if key in self._stale_sale_logged:
                return
            self._stale_sale_logged.add(key)
            log.error(
                "long_term session end on an OLD print: %s is due for its same day sale and has no fresh printed bid, so it is due to be "
                "offered for sale off the last known bid (the exit loop's own checks still apply: a dry run, a sell resting on the contract, "
                "an earlier order whose outcome is unknown or a venue mismatch send nothing this cycle; every attempt is in the exit line "
                "and the order's meta). The offer is a limit under the old bid, the venue fills at its own bid, a sale that does not fill "
                "leaves the lot overnight, and the next cycles offer lower. %s", pos.occ_symbol, decision.detail)
        except Exception:
            log.exception("the close sale off an old print could not be logged for %s",
                          getattr(pos, "occ_symbol", "?"))

    def long_term_exit_snapshots(self) -> dict[str, dict[str, object]]:
        """The real exit-side inputs :meth:`_run_exits` computed THIS cycle for EVERY ``long_term``
        lot it processed, by contract (PAPER-5, 21 Nov 2026); ``{}`` when no ``long_term`` lot was
        processed this cycle (the strategy off, nothing held, or ``_run_exits`` itself never ran --
        see :attr:`_long_term_exit_snapshots`'s own docstring).

        Copies: a plain accessor, never a mutation, so nothing that reads it can change what the
        engine kept. Called from ``Application._build_long_term_candidate_context``, which hands one
        context per lot to ``tbot.learning.parameter_candidates``'s ``long_term`` candidate handler.
        """
        return {occ: dict(snap) for occ, snap in self._long_term_exit_snapshots.items()}

    def long_term_giveback_shadows(self) -> list[dict[str, object]]:
        """The real give-back reading (:class:`tbot.risk.exits.GivebackReading`, already
        computed by :meth:`_giveback_reading`) THIS cycle held for EACH ``long_term`` lot it
        processed, oldest lot first -- an empty list when there was none this cycle: the switch
        off, nothing held, or no ``long_term`` lot processed at all. (An unreadable reading is
        still returned, with ``fired=None`` inside it.) See :attr:`_long_term_giveback_shadow`'s
        own docstring.

        The ONE public reader (LONG-TERM-GIVEBACK-SHADOW, 10 Nov 2026; one record per lot since
        24 Nov 2026, feature F7) -- a plain accessor, never a mutation: it returns copies. Plural
        on purpose: the singular name returned one dict or ``None``, and a changed return type
        under an old name would hide the change from every caller. Called from ``Application``,
        which persists each entry via
        ``tbot.paper_trading.learning.long_term_giveback_shadow.record_giveback_shadow_reading`` --
        never fed back into any decision.
        """
        return self._long_term_shadow_list(self._long_term_giveback_shadow)

    def long_term_trend_shadows(self) -> list[dict[str, object]]:
        """The real chart-reading verdict (:class:`tbot.risk.exits.TrendVerdict`, already
        computed by :meth:`_trend_verdict`) THIS cycle held for EACH ``long_term`` lot it
        processed, oldest lot first -- an empty list when there was none this cycle: the mode
        off, nothing held, or no ``long_term`` lot processed at all. See
        :attr:`_long_term_trend_shadow`'s own docstring.

        The ONE public reader (LONG-TERM-TREND-SHADOW, 11 Nov 2026; one record per lot since
        24 Nov 2026, feature F7) -- a plain accessor, never a mutation: it returns copies. Called
        from ``Application``, which persists each entry via
        ``tbot.paper_trading.learning.long_term_trend_shadow.record_trend_shadow_reading`` -- never
        fed back into any decision.
        """
        return self._long_term_shadow_list(self._long_term_trend_shadow)

    @staticmethod
    def _long_term_shadow_list(slots: dict[tuple[str, str, dt.datetime], dict[str, object]]
                               ) -> list[dict[str, object]]:
        """Copies of a shadow slot's entries, oldest ``opened_at`` first (the contract breaks a tie)."""
        return [dict(entry) for entry in sorted(
            slots.values(), key=lambda e: (e["opened_at"], str(e["occ_symbol"])))]

    @staticmethod
    def _next_tesla_event_date(now: dt.datetime) -> dt.date | None:
        """The next known Tesla earnings or deliveries date on or after ``now``, or ``None``.

        LONG-TERM (27 Oct 2026). The SAME calendar R17 reads (``tbot.data.events.
        TSLA_SCHEDULE``), reused rather than reinvented, for the long-term exit's continuing
        event-flatten check (B3.3): a multi-week hold can live through MORE than one event
        boundary, so this is read every cycle the lot is held, not only at entry. ``None`` when
        the calendar holds nothing from here on (an exhausted calendar; already alarmed
        separately, see ``deliveries_coverage``/``macro_schedule_coverage`` in ``tick``). Never
        raises: the exit function treats ``None`` as "no known date", not as "safe forever".
        """
        try:
            event = next_scheduled(now, schedule=list(TSLA_SCHEDULE))
        except Exception:
            log.exception("could not read the Tesla event calendar for the long-term exit")
            return None
        return event.when.astimezone(ET).date() if event is not None else None

    def _rules_for_position(self, pos, *, now: dt.datetime, quote) -> ExitRules | None:
        """The rules ``should_exit`` runs on for ``pos`` this cycle: :meth:`_rules_at`, and for the
        MACD/RSI strategy's own lot only, with its profit target in place of the global tier.

        MACD-RSI take-profit (see :attr:`macd_rsi_take_profit`). The hook answers a dollar target
        for the strategy's lots and ``None`` for every other, and
        :func:`~tbot.risk.exits.profit_target_rules` applies it:

        * ``None`` (no hook, a lot that is not the strategy's, a hook that raised, an answer that
          is not a finite positive number, a prod profile): the rules are EXACTLY
          :meth:`_rules_at`'s -- the same object, byte for byte the engine that existed before;
        * a target on a TWO-SIDED quote: the existing quick-profit tier switched on at that many
          dollars for this lot only, so the lot sells at the price paid + the target through the
          tier's own bid function and every safeguard it carries; the global tier does not apply
          to it;
        * a target on a quote with no ask (missing, non-finite or not positive): the tier is
          switched OFF for this lot this cycle -- no target sale on a one-sided book, and the
          global tier must not sell a lot whose target is higher. The stop, the flatten, the hold
          ceiling and the indicator exit are unchanged.

        Never raises: a hook that fails is "no override this cycle" and the exit stage runs
        exactly as it would without it.
        """
        rules = self._rules_at(now)
        hook = self.macd_rsi_take_profit
        if hook is None or rules is None or self.config.get("profile") == PROD:
            return rules
        try:
            target = hook(pos)
        except Exception:
            log.exception("macd_rsi take-profit: the producer failed for %s; the lot keeps the "
                          "ordinary rules this cycle and every exit rule still runs",
                          getattr(pos, "occ_symbol", "?"))
            return rules
        return profit_target_rules(rules, target, None if quote is None else getattr(quote, "ask", None))

    def _rules_at(self, now: dt.datetime) -> ExitRules | None:
        """``exit_rules`` with the release-aware session-end flatten (R17D-B).

        Two days before a deliveries or earnings release the flatten starts ten
        minutes earlier; every other day this returns ``self.exit_rules`` itself.
        Used by both the exit side (``should_exit``) and the entry side
        (``too_late_to_open``) so a position is never opened inside the window
        that would sell it on the next tick. A cycle never raises: if the
        calendar lookup fails the unchanged rules apply and the failure is
        logged.
        """
        if self.exit_rules is None:
            return None
        try:
            return event_aware_rules(now, self.exit_rules)
        except Exception:
            log.exception("release-aware flatten lookup failed; the normal "
                          "flatten lead applies this cycle")
            return self.exit_rules

    # ------------------------------------------------------------ exit arms
    @staticmethod
    def _arm_venue(pos, lot) -> str | None:
        """The venue a lot is graded under: its own fill's, else its position's.

        ``None`` when neither is a named venue. A fill that did not say where it
        executed is a fill the position's interlock already accepted at the
        position's venue (``venues_disagree`` treats unknown as no disagreement),
        so the position's label is the evidence; with neither, the lot is not
        graded -- unknown is not the simulator.
        """
        for label in (lot.venue, pos.venue):
            if label and label != VENUE_UNKNOWN:
                return label
        return None

    def _arm_lots_of(self, pos) -> list[ArmLot]:
        """``pos``'s lots as the arms see them: one per distinct (venue, fill time).

        A lot with no usable fill time is skipped, never given the position's
        clock or ``now``. A repeated (venue, fill time) -- two partial fills in
        one instant -- is one lot here, the first kept, because the table's key
        cannot tell them apart.
        """
        right = pos.occ_symbol[-9:-8].upper() if len(pos.occ_symbol) >= 9 else ""
        seen: dict[tuple, ArmLot] = {}
        for lot in pos.lots:
            venue = self._arm_venue(pos, lot)
            if (venue is None or lot.filled_at is None or lot.quantity <= 0
                    or not (lot.price > 0)):
                continue
            key = (venue, pos.occ_symbol, lot.filled_at)
            if key not in seen:
                seen[key] = ArmLot(venue=venue, occ=pos.occ_symbol, right=right,
                                   opened_at=lot.filled_at, price=lot.price,
                                   qty=lot.quantity)
        return list(seen.values())

    def _exit_arms_step(self, pos, *, now: dt.datetime, snapshot, sellable: float | None,
                        quote_age_s: float | None, decision) -> None:
        """Grade this position's lots against the four pre-registered exit arms.

        **Shadow only.** Called after ``should_exit`` with the very ``sellable``
        and ``quote_age_s`` it used. It decides nothing and sends nothing: it
        updates in-memory per-lot state and queues ledger writes that
        :meth:`_exit_arms_settle` carries out *after* the exit loop, so even a
        slow ledger cannot delay a real sell. Pure computation here; the caller
        wraps it in its own ``try`` (a failing stage is recorded, the real sell
        still goes).

        Per lot, never per position: state is keyed ``(venue, occ, the lot's own
        fill time, arm)``. First would-fire only; the arm is then ``done``. A lot
        opened before this process started is ``ineligible_restart`` for the
        high-water arms (GB30C, MOM3) and written once as such; HOLD arms derive
        from the fill time and stay valid. The session-end flatten wins: no arm
        is evaluated at or after the flatten moment.
        """
        rules = self.exit_rules or ExitRules()
        occ = pos.occ_symbol
        if decision.should_close:
            self._arm_real_exit[occ] = (str(decision.reason), now)
        else:
            self._arm_real_exit.pop(occ, None)
        lots = self._arm_lots_of(pos)
        if not lots:
            return
        for al in lots:
            self._arm_lots.setdefault((al.venue, al.occ, al.opened_at), al)

        bid_ok = (sellable is not None and math.isfinite(sellable) and sellable > 0
                  and quote_age_s is not None and math.isfinite(quote_age_s)
                  and 0 <= quote_age_s <= rules.trail_max_quote_age_s)
        # A fired verdict is priced at the NEXT observation's bid: this cycle's
        # for any arm that fired on an earlier cycle, never the firing cycle's.
        if bid_ok:
            for key, fired_at in list(self._arm_pending.items()):
                if key.occ == occ and fired_at < now:
                    self._arm_outbox.append(("price", key, now, float(sellable)))
                    del self._arm_pending[key]

        flat_at = session_flatten_at(now, rules)
        if flat_at is not None and now >= flat_at:
            return

        # The underlying's earlier print, only when this process can vouch for
        # the whole stretch (not after a restart, an outage or a source flip).
        history: tuple = ()
        if self.spot_trail.change_over(now) is not None:
            earlier = self.spot_trail.earlier_reading(now)
            history = (earlier,) if earlier is not None else ()
        for venue in dict.fromkeys(al.venue for al in lots):
            obs = ArmObservation(
                venue=venue, occ=occ, at=now,
                sellable=sellable,
                quote_age_s=quote_age_s,
                underlying=getattr(snapshot, "spot", None), spot_history=history)
            self._arm_states, steps = evaluate_lots(
                tuple(ARMS.values()), [al for al in lots if al.venue == venue], obs,
                self._arm_states, process_started_at=self.process_started_at,
                rules=rules)
            for key, step in steps:
                if key in self._arm_done:
                    continue
                al = self._arm_lots[(key.venue, key.occ, key.opened_at)]
                if step.status == INELIGIBLE_RESTART:
                    self._arm_done[key] = "ineligible"
                    if self.exit_shadow_conn is not None:
                        self._arm_outbox.append(("ineligible", key, al, now))
                elif step.fired:
                    self._arm_done[key] = "fired"
                    self._arm_pending[key] = now
                    if self.exit_shadow_conn is not None:
                        self._arm_outbox.append(
                            ("fire", key, al, now, step.bid_at_signal))
                    else:
                        self._arm_pending.pop(key, None)

    def _exit_arms_settle(self, now: dt.datetime, started: float | None) -> None:
        """After the exit loop: resolve lots that closed, then flush shadow writes.

        A lot is closed when its key is no longer among the book's lots (a sell
        consumed it first-in-first-out, or the position went flat); its rows are
        resolved with the real exit's reason. Writes go out here and nowhere
        earlier, and are held to the next cycle if this one is already over its
        deadline: the shadow never costs the real path time.
        """
        held: set[tuple] = set()
        for pos in self.portfolio.open_positions:
            for al in self._arm_lots_of(pos):
                held.add((al.venue, al.occ, al.opened_at))
        for key in [k for k in self._arm_lots if k not in held]:
            al = self._arm_lots.pop(key)
            reason, at = self._arm_real_exit.get(al.occ, ("unknown", None))
            if at is None or (now - at).total_seconds() > EXIT_ARMS_REASON_MAX_AGE_S:
                reason = "unknown"
            if self.exit_shadow_conn is not None:
                self._arm_outbox.append(("resolve", al, reason, now))
            for arm in ARMS:
                k = ArmKey(al.venue, al.occ, al.opened_at, arm)
                self._arm_states.pop(k, None)
                self._arm_done.pop(k, None)
                self._arm_pending.pop(k, None)
        for occ in [o for o in self._arm_real_exit
                    if o not in {p.occ_symbol for p in self.portfolio.open_positions}]:
            if all(k[1] != occ for k in self._arm_lots):
                self._arm_real_exit.pop(occ, None)
        conn = self.exit_shadow_conn
        if conn is None:
            self._arm_outbox.clear()
            return
        sweep_due = not self._arm_swept and self.reconciled
        if not self._arm_outbox and not sweep_due:
            # Nothing to write: the ledger is not asked for anything, so a lock
            # somebody else holds costs this cycle nothing and is not a skip.
            self._arm_skip_streak = 0
            return
        reason = self._exit_arms_flush(conn, now, held, started)
        if reason is None:
            self._arm_skip_streak = 0
        else:
            self._exit_arms_skipped(reason)

    def _exit_arms_flush(self, conn: sqlite3.Connection, now: dt.datetime,
                         held: set[tuple], started: float | None) -> str | None:
        """Carry out the held-back shadow writes inside :data:`EXIT_ARMS_FLUSH_BUDGET_S`.

        Returns ``None`` when everything due was written, else the reason some of it
        was not (the writes that were not done stay in the outbox). Never raises.
        The cycle's own deadline is honoured as before and is now one more reason to
        wait, not the only check.
        """
        if started is not None and (time.monotonic() - started) > self.deadline_s:
            return "the cycle was over its deadline"
        began = time.monotonic()
        lock = write_lock()
        if not lock.acquire(timeout=EXIT_ARMS_FLUSH_BUDGET_S):
            return (f"the ledger lock was held elsewhere for "
                    f"{EXIT_ARMS_FLUSH_BUDGET_S:.2f}s")
        try:
            patience = None
            try:
                if conn.in_transaction:
                    return "another statement had the ledger mid-transaction"
                patience = int(conn.execute("PRAGMA busy_timeout").fetchone()[0])
                left_ms = max(1, int((EXIT_ARMS_FLUSH_BUDGET_S
                                      - (time.monotonic() - began)) * 1000))
                conn.execute(f"PRAGMA busy_timeout = {left_ms}")
                conn.execute("BEGIN IMMEDIATE")
            except sqlite3.OperationalError as exc:
                if "lock" in str(exc).lower() or "busy" in str(exc).lower():
                    return (f"the database write lock was held elsewhere for "
                            f"{EXIT_ARMS_FLUSH_BUDGET_S:.2f}s")
                self._exit_arms_unwritable("begin", exc)
                return None
            except Exception as exc:
                self._exit_arms_unwritable("begin", exc)
                return None
            finally:
                if patience is not None:
                    try:
                        conn.execute(f"PRAGMA busy_timeout = {patience}")
                    except Exception:
                        log.exception("exit arms: the ledger's busy timeout could "
                                      "not be put back")
            return self._exit_arms_write_batch(conn, now, held, began)
        finally:
            lock.release()

    def _exit_arms_unwritable(self, where: str, exc: Exception) -> None:
        """The ledger cannot be written at all (a closed connection, say): the
        outbox is emptied as it always was on a failed write, but the arms that
        lost a row decide again once there is a ledger to write to."""
        log.exception("exit arms: the ledger could not be written; the real exits "
                      "are unaffected")
        self._exit_arms_failed(f"write {where}", exc)
        ops, self._arm_outbox = self._arm_outbox, []
        for op in ops:
            self._exit_arms_forget(op)

    def _exit_arms_write_batch(self, conn: sqlite3.Connection, now: dt.datetime,
                               held: set[tuple], began: float) -> str | None:
        """Inside the lock and the open transaction: write until the budget is spent."""
        ops, self._arm_outbox = self._arm_outbox, []
        reason: str | None = None
        attempted = ok = 0
        swept_here = False
        for i, op in enumerate(ops):
            if time.monotonic() - began > EXIT_ARMS_FLUSH_BUDGET_S:
                reason = (f"the ledger was slow: {i} of {len(ops)} shadow write(s) "
                          f"fitted in {EXIT_ARMS_FLUSH_BUDGET_S:.2f}s")
                self._arm_outbox = ops[i:] + self._arm_outbox
                break
            attempted = i + 1
            try:
                self._exit_arms_apply(conn, op)
                ok += 1
            except Exception as exc:
                log.exception("exit arms: a shadow write failed; the real exits "
                              "are unaffected")
                self._exit_arms_failed(f"write {op[0]}", exc)
        if reason is None and not self._arm_swept and self.reconciled:
            if time.monotonic() - began > EXIT_ARMS_FLUSH_BUDGET_S:
                reason = "the orphan sweep waited for the next cycle's budget"
            else:
                self._arm_swept = swept_here = True
                try:
                    self._exit_arms_sweep(conn, now, held)
                except Exception as exc:
                    log.exception("exit arms: the orphan sweep failed")
                    self._exit_arms_failed("sweep", exc)
        try:
            conn.execute("COMMIT")
        except Exception as exc:
            # Nothing of this batch reached the ledger. Every write is idempotent on
            # its natural key, so the whole batch is simply tried again next cycle.
            log.exception("exit arms: the shadow batch could not be committed")
            try:
                conn.execute("ROLLBACK")
            except Exception:
                log.exception("exit arms: the shadow batch could not be rolled back")
            self._arm_outbox = ops[:attempted] + self._arm_outbox
            if swept_here:
                self._arm_swept = False
            return f"the shadow batch could not be committed ({type(exc).__name__})"
        self._arm_ops_written += ok
        return reason

    def _exit_arms_forget(self, op: tuple) -> None:
        """A write that will never be made: let its arm decide again rather than
        believe it already did. (``price`` and ``resolve`` carry no decision state.)"""
        if op[0] in ("fire", "ineligible"):
            key = op[1]
            self._arm_done.pop(key, None)
            self._arm_pending.pop(key, None)

    def _exit_arms_skipped(self, reason: str) -> None:
        """Count a flush that did not finish, cap what is waiting, and say so.

        The outbox is capped at :data:`EXIT_ARMS_OUTBOX_MAX`; the oldest writes past
        it are dropped, counted, and their arms are made to decide again. A skip is
        said in the cycle's findings when a streak begins and whenever a write is
        dropped, so a long lock is one line and a loss is never silent.
        """
        self._arm_skipped_cycles += 1
        self._arm_skip_streak += 1
        self._arm_last_skip = reason
        dropped = 0
        if len(self._arm_outbox) > EXIT_ARMS_OUTBOX_MAX:
            dropped = len(self._arm_outbox) - EXIT_ARMS_OUTBOX_MAX
            for op in self._arm_outbox[:dropped]:
                self._exit_arms_forget(op)
            del self._arm_outbox[:dropped]
            self._arm_ops_dropped += dropped
            log.warning("exit arms: %d shadow write(s) dropped; the outbox was full",
                        dropped)
        if self._arm_skip_streak == 1 or dropped:
            books = self.exit_arms_health()
            tail = (f"; {dropped} oldest write(s) dropped, their arms will decide "
                    f"again" if dropped else "")
            self._exit_stage_findings.append(
                f"EXIT ARMS SKIPPED its ledger writes this cycle ({reason}); "
                f"{books['ops_pending']} held for the next cycle, "
                f"{books['cycles_skipped']} cycle(s) skipped in all, "
                f"{books['ops_dropped']} write(s) dropped in all{tail}. The shadow "
                f"is evidence only and every real exit ran first.")

    def exit_arms_health(self) -> dict[str, object]:
        """The shadow's own books, for a reader that wants more than the findings.

        ``cycles_skipped`` (in all) and ``skip_streak`` (in a row) count cycles whose
        ledger work was not done; ``ops_pending`` is what is waiting; ``ops_written``
        and ``ops_dropped`` are what was carried out and what the outbox cap cost.
        Memory only: a restart starts them at zero, and the ledger rows themselves
        are the durable record. Never raises.
        """
        return {
            "enabled": bool(self.exit_arms_enabled),
            "cycles_skipped": self._arm_skipped_cycles,
            "skip_streak": self._arm_skip_streak,
            "ops_pending": len(self._arm_outbox),
            "ops_written": self._arm_ops_written,
            "ops_dropped": self._arm_ops_dropped,
            "last_skip": self._arm_last_skip,
            "flush_budget_s": EXIT_ARMS_FLUSH_BUDGET_S,
        }

    def _exit_arms_failed(self, where: str, exc: Exception) -> None:
        """Record a shadow failure once per kind, in the findings the operator reads."""
        tag = f"{where}:{type(exc).__name__}"
        if tag in self._arm_failure_said:
            return
        self._arm_failure_said.add(tag)
        self._exit_stage_findings.append(
            f"EXIT ARMS FAILED ({where}: {type(exc).__name__}: {exc}); the shadow "
            f"is evidence only and every real exit still ran this cycle.")

    def _exit_arms_apply(self, conn: sqlite3.Connection, op: tuple) -> None:
        kind = op[0]
        if kind == "fire":
            _, key, al, now, bid = op
            iso = al.opened_at.isoformat()
            if any(r.venue == al.venue and r.opened_at == iso and r.rule == key.arm
                   for r in shadow_store.load_exit_shadow(conn, occ_symbol=al.occ)):
                # A verdict from an earlier process stands (first would-fire
                # only); its price, if it has one, is not ours to move.
                self._arm_pending.pop(key, None)
                return
            ok = shadow_store.record_exit_shadow_verdict(
                conn, venue=al.venue, occ_symbol=al.occ, opened_at=al.opened_at,
                rule=key.arm, bar_ts=al.opened_at, signal_at=now,
                avg_cost=al.price, qty=al.qty, bid_at_signal=bid)
            if not ok:
                # Not written: let the arm decide again rather than lose it.
                self._arm_done.pop(key, None)
                self._arm_pending.pop(key, None)
        elif kind == "ineligible":
            _, key, al, now = op
            ok = shadow_store.record_exit_shadow_ineligible(
                conn, venue=al.venue, occ_symbol=al.occ, opened_at=al.opened_at,
                rule=key.arm, recorded_for=now, avg_cost=al.price, qty=al.qty)
            if not ok:
                self._arm_done.pop(key, None)
        elif kind == "price":
            _, key, now, bid = op
            shadow_store.price_exit_shadow_verdict(
                conn, venue=key.venue, occ_symbol=key.occ, opened_at=key.opened_at,
                rule=key.arm, bar_ts=key.opened_at, would_exit_at=now,
                would_exit_price=bid)
        elif kind == "resolve":
            _, al, reason, now = op
            iso = al.opened_at.isoformat()
            for row in shadow_store.load_exit_shadow(conn, occ_symbol=al.occ):
                if (row.venue != al.venue or row.opened_at != iso or row.resolved
                        or row.rule not in ARMS):
                    continue
                self._exit_arms_resolve_row(conn, row, reason, now)

    @staticmethod
    def _exit_arms_resolve_row(conn: sqlite3.Connection, row, reason: str,
                               now: dt.datetime) -> None:
        net = lot_net(row.avg_cost, row.would_exit_price, row.qty)
        pct = (None if net is None
               else net / (row.avg_cost * 100.0 * row.qty))
        shadow_store.resolve_exit_shadow_verdict(
            conn, venue=row.venue, occ_symbol=row.occ_symbol,
            opened_at=dt.datetime.fromisoformat(row.opened_at), rule=row.rule,
            bar_ts=dt.datetime.fromisoformat(row.bar_ts), resolved_at=now,
            exit_reason=reason, pnl_dollars=net, pnl_pct=pct)

    def _exit_arms_sweep(self, conn: sqlite3.Connection, now: dt.datetime,
                         held: set[tuple]) -> None:
        """Once per process, after the first reconcile: resolve shadow rows whose lot
        is no longer in the book.

        A lot that closed while this process was down never reaches
        ``_exit_arms_settle`` as a key that disappeared, and its rows would stay
        unresolved for ever. The book is authoritative about what is held (it is
        rebuilt from the ledger and reconciled with the venue before the exit
        stage), so a row whose lot is absent from it is closed, reason stated as
        unwatched.
        """
        held_iso = {(v, o, at.isoformat()) for v, o, at in held}
        for row in shadow_store.load_exit_shadow(conn):
            if (row.resolved or row.rule not in ARMS
                    or (row.venue, row.occ_symbol, row.opened_at) in held_iso):
                continue
            self._exit_arms_resolve_row(conn, row, "closed_while_unwatched", now)

    def _record_position_price_snapshot(self, pos, *, now: dt.datetime, quote,
                                        mark: float | None,
                                        quote_age_s: float | None) -> None:
        """RECORD ONLY: one row of this lot's bid/ask/mark for this cycle, written to
        ``position_price_snapshot`` and read by nothing that trades.

        Reuses the exact ``quote``/``mark`` :func:`should_exit` was just handed for this
        position this cycle -- no second fetch, no second source. A missing connection (the
        lab, a replay, most tests) means nothing is written. A missing ``opened_at`` (a
        position replayed off a ledger written before that column existed) means nothing is
        written rather than a guessed key -- never an invented natural key.
        """
        if self.position_snapshot_conn is None or pos.opened_at is None:
            return
        position_snapshot_store.record_snapshot(
            self.position_snapshot_conn,
            cycle_at=now,
            venue=pos.venue or VENUE_UNKNOWN,
            occ_symbol=pos.occ_symbol,
            opened_at=pos.opened_at,
            bid=(None if quote is None else getattr(quote, "bid", None)),
            ask=(None if quote is None else getattr(quote, "ask", None)),
            mark=mark,
            quote_age_s=quote_age_s,
        )

    def _run_exits(self, now: dt.datetime, marks: dict[str, float],
                   snapshot: ChainSnapshot | None,
                   started: float | None = None, *, only: frozenset[str] | None = None,
                   lane: bool = False) -> list[str]:
        """Close what should be closed. Never gated by the entry rules.

        ``only`` and ``lane`` are for the exit-only pass (:meth:`run_requested_exits`, N16, 20 Nov
        2026) and nothing else: ``only`` limits the loop to those symbols (every other lot keeps its
        counters, its memory and its findings), and ``lane`` says this is not a cycle -- the in-cycle
        read of the named lots is FORCED, and a lot with no usable read is skipped with no order,
        never sold off an older book quote. The defaults are every caller's behaviour as it was.

        Before this existed the engine only ever bought. Every position was held
        to expiry, and since the affordable universe is entirely out of the
        money, expiry means zero. Measured on the same universe: not one
        contract decays slower than 9% a day, and the median at 1-7 days is 27%,
        so a position left alone loses half its premium to time within days
        without the stock moving at all.
        """
        if self.exit_rules is None:
            return []
        # TRADE-LEARNING-LOOP Phase 4 wiring fix: re-established every cycle this method
        # actually runs, never carried over from a prior one -- a cycle that holds no
        # long_term lot (or never reaches the is_long_term branch below) must report "no
        # exit-side context this cycle", never a stale position's data.
        # Not in the exit-only pass (N16): it runs between cycles, and must not blank what the last
        # cycle left for the app to read back. The pass sells only requested (manual) lots, which
        # never reach the long_term branch that fills these.
        if not lane:
            self._long_term_exit_snapshots = {}
            self._long_term_giveback_shadow = {}
            self._long_term_trend_shadow = {}
            # N16 (T0): a click that landed after the cycle's pre-tick pickup is sold by THIS exit
            # stage. Before the held read below, which reads the set. Never raises.
            if self.manual_close_refresh is not None and self._fast_lane_on():
                try:
                    self.manual_close_refresh()
                except Exception:
                    log.exception("manual close: refreshing the request set at the top of the exit "
                                  "stage failed; the stage goes on with the set it had")
        manual_at_start = [p.occ_symbol for p in self.portfolio.open_positions
                           if p.occ_symbol in self.manual_close_requested
                           and (only is None or p.occ_symbol in only)]
        closed: list[str] = []
        # A held contract this cycle's source does not quote is still a held
        # contract, and it is the one most in need of an exit.
        #
        # `marks` already falls back across recent snapshots, so the position
        # stays priceable, the ladder stays L4 and the dashboard reads healthy.
        # The *quote* did not fall back, and the quote is what the sell order is
        # built from -- so `should_exit` fired, found no quote, logged "no quote
        # to sell against" and closed nothing, every cycle, for as long as the
        # narrow source kept winning. A position could sit through its stop
        # with nothing anywhere reporting a problem.
        #
        # This is not a blend. The chosen source wins wherever it has a quote;
        # the fallback only fills a gap, and only for contracts the book holds.
        from_memory: set[str] = set()
        book_by_symbol: dict[str, str | None] = {}
        age_by_symbol: dict[str, float] = {}
        by_symbol = self._held_quote_map(snapshot, now, remembered=from_memory,
                                         book_by_symbol=book_by_symbol,
                                         age_by_symbol=age_by_symbol, quiet=lane)
        # HELD-WATCH-ACT (17 Nov 2026): a `long_term` lot with no fresh chain quote is priced off
        # ONE read of its own contract sent right here, before any exit is decided -- both its
        # quote AND its mark come from that read (never a stale level beside a fresh spread), the
        # exit decision below is the same `long_term_exits.decide` and the order path below is the
        # same one, and with the mode `off`, no wiring, or no lot short of a fresh quote this is a
        # no-op (`held_picks` empty, `exit_marks` IS `marks`).
        #
        # How old the quote each held lot would be sold off is, computed ONCE here and read twice:
        # by the held read's "is this lot short of a fresh quote" test just below and by the
        # per-position loop. (It used to be computed inside the loop; it is here so the one
        # `quote_age_for` call this stage makes stays in this function, where the structural guard
        # `test_every_exit_in_the_tree_reads_the_whole_book_age_of_an_unstamped_row` classifies it.)
        # `quote_age_s` mirrors `age_by_symbol`'s own rule (`_held_quote_map`'s docstring): a
        # history/remembered answer reads the age already computed for it (an unstamped one as
        # "unknown", never as fresh); this cycle's own fresh snapshot quote reads its age through
        # `ChainSnapshot.quote_age_for`, the *per-contract*, worse-of-book-and-vendor-stamp age --
        # never the book's flat `data_age_s` alone, which is the exact spelling
        # `test_every_order_intent_in_the_tree_reads_the_per_contract_age` refuses anywhere in this
        # tree (it is what left R9 unable to ever read a real measurement); and no quote at all this
        # cycle -- the position dropped out of every layer -- is unknown too, never assumed fresh off
        # the book it is not in.
        #
        # **Per lot, as it always was.** This used to run inside the per-position `try` below, so a
        # malformed quote (a naive stamp, say) skipped that ONE lot's exit check and every other lot
        # went on. Moved up here it must keep that isolation (the adversarial review of 18 Nov 2026,
        # F2: one bad quote took the exit stage down, mode `off` included). So the age is computed
        # per lot in its own `try`; a lot whose age cannot be computed is "unknown" (`None`: no
        # fresh read, no sale off it), is logged, and its exception is kept in `age_errors` and
        # re-raised at the original spot in the loop -- inside the per-position `try` -- so it is
        # skipped exactly as it was, and its line says why.
        quote_ages: dict[str, float | None] = {}
        age_errors: dict[str, Exception] = {}
        for held_lot in self.portfolio.open_positions:
            held_occ = held_lot.occ_symbol
            try:
                held_quote = by_symbol.get(held_occ)
                if held_occ in age_by_symbol:
                    _quote_age = age_by_symbol[held_occ]
                    quote_ages[held_occ] = None if math.isinf(_quote_age) else _quote_age
                elif snapshot is not None and held_quote is not None:
                    # A SELL never acts on an age inferred from neighbours: an
                    # unstamped row keeps the whole book's oldest stamp
                    # (DATA-AGE-BAND), the band reading is for entries only.
                    quote_ages[held_occ] = snapshot.quote_age_for(
                        held_quote, unstamped_scope="whole_book")
                else:
                    quote_ages[held_occ] = None
            except Exception as exc:
                log.exception("the age of the quote held for %s could not be computed; this lot's "
                              "exit check is skipped this cycle, every other lot goes on", held_occ)
                quote_ages[held_occ] = None
                age_errors[held_occ] = exc
        # The read is a network call and new code: it must never take the stage down either. On
        # any failure there is no pick, the cycle says so, and every lot is priced as it was.
        try:
            held_picks = self._held_read_picks(now, by_symbol, quote_ages, age_by_symbol,
                                               book_by_symbol, from_memory, restrict=only,
                                               force=(only or frozenset()) if lane else frozenset())
        except Exception as exc:
            log.exception("held read: picking the lots to read raised; every lot is priced off "
                          "what it had this cycle")
            self._exit_stage_findings.append(
                f"HELD READ FAILED: choosing and reading the held lots raised "
                f"{type(exc).__name__}; no lot was priced off a read this cycle.")
            self._last_read_trace = _ReadTrace(
                0, None, self._wall_now(),
                {occ: f"choosing and reading raised {type(exc).__name__}"
                 for occ in (only or ())}, frozenset())
            held_picks = {}
        exit_marks = marks
        if held_picks:
            exit_marks = {**marks, **{occ: pick.mark for occ, pick in held_picks.items()}}
        # VAL-3 survivor 2: an exit line said what fired and what it fired on,
        # never how old the book behind it was. After Webull is armed,
        # `snapshot.source` flips between `webull_chain` (seconds old,
        # measured) and `cboe_delayed` (900s, assumed) cycle to cycle, and
        # neither `_log_exit`'s line nor the order this stage submits said
        # which -- an operator reading a stop fire could not tell a real-time
        # book from a 15-minute-old fallback.
        #
        # `book` (below) is the *cycle's* book, used only where a line has no
        # specific position's quote to point to (BOOK SHORT, before any quote
        # lookup; "no quote to sell against", where by definition no book --
        # fresh, history or remembered -- had anything for this contract).
        # Every line that prices an exit off an actual quote uses
        # `book_by_symbol[pos.occ_symbol]` instead (VAL-3 review round 2):
        # `_held_quote_map` fills it per position from whichever layer
        # actually answered that position, so a contract priced off this
        # engine's own remembered print of an *older, differently-sourced*
        # book is reported against that memory's own source and age, never
        # against this cycle's fresh, unrelated snapshot. Before this, `book`
        # was computed once here from the chain-level snapshot and handed to
        # every position regardless of which layer priced it -- so a position
        # answered from a 900-second-old memory of `cboe_delayed` was logged
        # and recorded as fired on this cycle's fresh `webull_chain` book,
        # defeating the exact operator-visibility guarantee survivor 2 exists
        # to provide. Reporting only in both cases -- nothing below reads
        # either `book` or `book_by_symbol` to decide whether or at what price
        # an exit fires.
        book = self._exit_book_provenance(snapshot)
        # F18 / G1-G2 (WO-G, design section 4.5 gap F18 and section 4.6),
        # closing OPEN finding engine-3#6: a sibling of "EXIT NOT FILLING",
        # for the other silent failure mode -- not a sell that will not go
        # out, but a sell that *would* go out priced off a book nobody has
        # checked the age of. `age_by_symbol` is filled only for a position
        # the history or the remembered layer answered, never one this
        # cycle's own snapshot quoted directly (whose own age is already on
        # the exit line through `book_by_symbol`'s fresh-book string and on
        # the header through the capability ladder). This is visibility, not
        # a ceiling (decision D1): nothing here withholds, delays or reprices
        # an exit -- the position is still evaluated and sold exactly as it
        # would be without this loop -- it only names a condition that used
        # to have no name at all.
        for pos in self.portfolio.open_positions:
            if only is not None and pos.occ_symbol not in only:
                continue
            age = age_by_symbol.get(pos.occ_symbol)
            if age is None or age <= STALE_HELD_QUOTE_FINDING_S:
                continue
            price_desc = ("a quote of unknown age (unstamped)" if math.isinf(age)
                         else f"a quote {age:.0f}s old")
            from_where = book_by_symbol.get(pos.occ_symbol) or "an unstamped print"
            self._exit_stage_findings.append(
                f"HELD ON A STALE BOOK: {pos.occ_symbol} is marked and would "
                f"be sold off {price_desc} ({from_where}), not this cycle's "
                f"own book.")
        # A position that has left the book stops being counted for non-fills,
        # and for exits the protective interlock held back.
        held_now = {p.occ_symbol for p in self.portfolio.open_positions}
        for occ in [o for o in self._unfilled_exit_cycles if o not in held_now]:
            self._unfilled_exit_cycles.pop(occ, None)
        for occ in [o for o in self._deferred_exit_cycles if o not in held_now]:
            self._deferred_exit_cycles.pop(occ, None)
        for occ in [o for o in self._unsent_exit_cycles if o not in held_now]:
            self._unsent_exit_cycles.pop(occ, None)
        self._exit_outcome_unknown &= held_now
        # N16: an attempt to sell a lot, and the offer it last made, mean nothing once the lot has
        # left the book (sold by this request, a stop or the venue): a re-buy of the same contract
        # starts clean.
        for occ in [o for o in self.manual_close_attempts if o not in held_now]:
            self.manual_close_attempts.pop(occ, None)
        for occ in [o for o in self._manual_sent if o not in held_now]:
            self._manual_sent.pop(occ, None)
        # The trail's own per-position state (section S2), forgotten the same
        # way and for the same reason: a contract that leaves the book and is
        # later reopened -- the same OCC symbol, a new lot -- must start with
        # no high-water mark and no resting stop from the position that just
        # closed, never one inherited from it.
        for occ in [o for o in self._trail_hwm if o not in held_now]:
            self._trail_hwm.pop(occ, None)
        for occ in [o for o in self._trail_last_stop if o not in held_now]:
            self._trail_last_stop.pop(occ, None)
        for occ in [o for o in self._trail_prev_reading if o not in held_now]:
            self._trail_prev_reading.pop(occ, None)
        # The loser cut's per-lot memory (STACK-1), forgotten the same way: a contract that
        # leaves the book and is bought again is a NEW lot with its own fill time, and must not
        # inherit the peak of the one that closed.
        held_lots = {(p.venue or VENUE_UNKNOWN, p.occ_symbol, p.opened_at)
                     for p in self.portfolio.open_positions}
        for lot_key in [k for k in self._loser_peaks if k not in held_lots]:
            self._loser_peaks.pop(lot_key, None)
        # The give-back rung's memory (PROFIT-TURN), forgotten the same way and for the same
        # reason: a re-opened contract is a new lot and starts with no peak.
        for lot_key in [k for k in self._giveback_states if k not in held_lots]:
            self._giveback_states.pop(lot_key, None)
        # The profit floor's memory (LONG-TERM-PROFIT-FLOOR), forgotten the same way and for the same reason.
        for lot_key in [k for k in self._profit_floor_peaks if k not in held_lots]:
            self._profit_floor_peaks.pop(lot_key, None)
        # The stop's second-reading memory (LONG-TERM-STOP-2READINGS), forgotten the same way and for the same reason.
        for lot_key in [k for k in self._stop_readings if k not in held_lots]:
            self._stop_readings.pop(lot_key, None)
        for pos in list(self.portfolio.open_positions):
            if only is not None and pos.occ_symbol not in only:
                continue                    # N16: not a lot the pass was asked about: untouched
            if lane:
                # N16: NO ORDER from the pass off anything but a read of this very contract. A lot
                # with no usable read is skipped here, BEFORE the counters below are popped: a pass
                # that sent nothing leaves the cycle's counts as they were (review E4). The read's AGE
                # is tested later, at the decision (below), because the sale is decided at that
                # instant, not when the read arrived. A lot nobody asked to sell is never decided by
                # the pass, whatever a caller passed in `only` (review E9): the full ladder is not
                # the pass's to run.
                if pos.occ_symbol not in self.manual_close_requested:
                    continue
                lane_pick = held_picks.get(pos.occ_symbol)
                if lane_pick is None:
                    self._lane_no_read(pos, closed, book_by_symbol.get(pos.occ_symbol, book))
                    continue
            # Per position, not per stage.
            #
            # This loop was unguarded, so one position whose quote is malformed
            # -- a non-finite bid, an OCC the parser cannot read -- raised out
            # of it and `tick` caught the whole thing as "exits: ValueError".
            # Every *other* position then went unmanaged for that cycle,
            # including ones sitting on a stop.
            #
            # The engine already states this for the cycle as a whole: a failing
            # stage is recorded and the loop continues. It has to hold per
            # position too, because the exit stage exists precisely for when
            # things are going wrong.
            #
            # **Each run counter counts its own branch, consecutively.** Taken
            # off here and put back only by the branch it counts, so any other
            # outcome for this position this cycle ends the run. The interlock's
            # counter used to be reset only by a successful release or the
            # position leaving the book, so "EXIT NOT SENT ... the rules want
            # out of it" went on being served every cycle after the rules said
            # hold (BLIND-RUN-A 2026-09-22, survivor 8).
            held_back = self._deferred_exit_cycles.pop(pos.occ_symbol, 0)
            unsent_run = self._unsent_exit_cycles.pop(pos.occ_symbol, (0, ""))
            unsent = unsent_run[0]
            # N16 (review E2): the limit and instant of the last offer belong to THIS attempt. Cleared
            # at the start of every attempt, cycle or pass, so one that sends nothing (held back by
            # the unknown-outcome guard, no quote, a refusal) never reports an earlier offer.
            self._manual_sent.pop(pos.occ_symbol, None)
            try:
                if pos.quantity < 0:
                    # **This bot only ever sells to close.** A short in this
                    # book is a ledger inconsistency -- an over-sell replayed
                    # by `rebuild_portfolio`, whose `apply_fill` opens the
                    # other side with the remainder -- and never a position to
                    # manage. `should_exit` read it as a long, a gain on the
                    # short fired as a stop, and a SELL of abs(quantity) went
                    # out: the book went from -1 to -2 and the line said
                    # "closed" (BLIND-RUN-A 2026-09-22, survivor 2). Nothing
                    # is evaluated and nothing is sent; it is said every cycle
                    # it stands.
                    short = (
                        f"BOOK SHORT: this book holds {pos.quantity} "
                        f"{pos.occ_symbol} at {pos.venue or VENUE_UNKNOWN}. "
                        f"This bot only sells to close, so no exit is "
                        f"evaluated or sent against it; reconcile the "
                        f"position by hand against the venue, which is "
                        f"authoritative about what exists.")
                    self.last_exit_look[pos.occ_symbol] = ("BOOK SHORT", short)
                    self._exit_stage_findings.append(short)
                    self._log_exit(closed, pos, None,
                                   "REFUSED: BOOK SHORT; this bot only sells "
                                   "to close", book=book)
                    continue
                quote = by_symbol.get(pos.occ_symbol)
                mark = exit_marks.get(pos.occ_symbol)
                # Computed once and used twice, which is the whole point.
                #
                # This was built for the trigger and thrown away, and
                # `exit_limit` was handed the raw quote -- so the decision moved
                # to the corrected mark while the order rested at the 900s bid.
                # With `crossing=1.0` the simulator's recorded sell price is
                # exactly that bid, so the exit filled only when the underlying
                # had *not* fallen since the book was captured, which is the
                # exact complement of when a stop fires. Measured on
                # TSLA260914C00370000: STOP at -56%, limit $2.15, fill priced
                # at $1.009, ACCEPTED with zero fills, re-placed every cycle.
                sellable = sellable_mark(mark, quote)
                # DESIGN-live-trail-2026-09-28.md section S2: the live trail
                # is computed every cycle, for every open position that
                # reaches this point, through the exact functions the
                # research replay's `ExitLadder.observe` calls -- one
                # implementation. `quote_age_s` is the age computed above, in
                # `quote_ages` (see the comment there).
                held_pick = held_picks.get(pos.occ_symbol)
                if held_pick is not None:
                    # HELD-WATCH-ACT: the age of the venue's own stamp at THIS instant, the one
                    # the decision is made at -- not at the instant the read was received, and
                    # not at the cycle's start. `None` (no stamp, a stamp ahead of the clock)
                    # is "no age", which every exit rule reads as stale: no sale.
                    quote_age_s = held_read_age_s(held_pick, self._wall_now())
                else:
                    if pos.occ_symbol in age_errors:
                        # The age of this lot's quote could not be computed above: the exit check
                        # for THIS lot raises here, as it did when the age was computed here, and
                        # the per-position handler below skips it and says why.
                        raise age_errors[pos.occ_symbol]
                    quote_age_s = quote_ages.get(pos.occ_symbol)
                # RECORD ONLY: this cycle's bid/ask/mark for this lot, off the exact
                # `quote`/`mark` the exit decision below is about to use -- there was no
                # stored price between a position's entry and its exit before this. Its own
                # try, like `_exit_arms_step` below: a storage failure here must never skip
                # or alter the real exit decision for this position.
                try:
                    self._record_position_price_snapshot(
                        pos, now=now, quote=quote, mark=mark, quote_age_s=quote_age_s)
                except Exception:
                    log.exception("position price snapshot failed for %s; the real exit is "
                                  "unaffected", pos.occ_symbol)
                sigma_1m, sigma_1m_n = self._minute_sigma.sigma_1m()
                # N4 (fix-TRAIL-1-round2-required.md): the trail's own try
                # block, separate from the one around the rest of this
                # position's exit handling below. Before this, an exception
                # anywhere in sizing the trail (the only reachable one today
                # is a naive timestamp reaching `update_high_water_mark`; see
                # `Portfolio.apply_fill`'s own refusal of one) was caught by
                # the *outer* per-position `try` and logged as "exit check
                # raised", which skips `should_exit` entirely for that
                # position that cycle -- STOP included. CLAUDE.md: a failing
                # stage is recorded and the loop continues; a trail that
                # cannot be sized this cycle must fall back to "no trail",
                # never to "no exit management at all". See
                # ``test_a_trail_error_skipped_the_stop_loss``.
                floor_look = None           # LONG-TERM-PROFIT-FLOOR: the sentence for the exit look, set below for a long_term lot
                manual_close = pos.occ_symbol in self.manual_close_requested
                if manual_close:
                    # OPERATOR-MANUAL-CLOSE: the operator asked, via
                    # `python -m tbot.ops.manual_close`, for this exact lot to be
                    # closed right now -- never an automated rule's own verdict, so
                    # it skips every rung above (trail, give-back, chart-reading,
                    # MACD/RSI) and BOTH of the strategies' own exit paths below --
                    # `long_term_exits.decide` for a long_term lot, `should_exit` for
                    # every other one -- entirely, and falls straight into the SAME
                    # downstream order-building code every other exit reason already
                    # uses below -- never a second, parallel way to submit a sell
                    # order. Checked BEFORE the `is_long_term` branch so a manual
                    # close pre-empts both of its arms, not just one. See
                    # `Engine.manual_close_requested` and
                    # `test_manual_close_short_circuits_should_exit`,
                    # `test_manual_close_short_circuits_a_long_term_lot`.
                    trail_stop, trail_sized = None, False
                    giveback_reading = None
                    trend_verdict = None
                    macd_rsi_verdict = None
                    decision = ExitDecision(
                        ExitReason.OPERATOR_MANUAL,
                        "operator requested a manual close via tbot.ops.manual_close",
                        urgency="immediate")
                    # L-C6: what the strategy's own rules would have said, as ONE log line (record only).
                    self._note_rules_verdict_beside_manual_sale(
                        pos, now=now, mark=mark, sellable=sellable, quote=quote,
                        quote_age_s=quote_age_s)
                    if lane:
                        # N16: the age is measured at the instant the decision is made (HELD-WATCH-ACT).
                        # The check at the head of the loop came BEFORE this lot's position-price
                        # snapshot write (a blocking ledger insert) and the rest of this iteration; this
                        # is the same test, taken here. A refusal puts the counters popped at the head
                        # back exactly as they were: a pass that sent nothing leaves them alone (E4).
                        decision_stale = self._lane_stale_why(
                            held_read_age_s(held_pick, self._wall_now()))
                        if decision_stale is not None:
                            if held_back:
                                self._deferred_exit_cycles[pos.occ_symbol] = held_back
                            if unsent:
                                self._unsent_exit_cycles[pos.occ_symbol] = unsent_run
                            self._lane_no_read(pos, closed, book_by_symbol.get(pos.occ_symbol, book),
                                               why=decision_stale)
                            continue
                    if (not lane and quote is not None and held_pick is None
                            and (quote_age_s is None
                                 or quote_age_s > float(self.exit_rules.trail_max_quote_age_s))):
                        # N16, reporting only: the manual rung tests no age (19 Nov 12:02, a quote
                        # 119 s old), so a cycle that sells a requested lot off an old book says so.
                        age_text = ("of unknown age" if quote_age_s is None
                                    else f"{quote_age_s:.0f}s old")
                        self._exit_stage_findings.append(
                            f"MANUAL SALE: {pos.occ_symbol} is priced off a quote {age_text}, "
                            f"older than the {self.exit_rules.trail_max_quote_age_s:.0f}s the exit "
                            f"rules accept for a sale, because no read of the contract was taken "
                            f"this cycle.")
                else:
                    try:
                        trail_stop, trail_sized = self._trail_step(
                            pos, now=now, quote=quote, mark=mark,
                            sellable=sellable,
                            spot=getattr(snapshot, "spot", None),
                            quote_age_s=quote_age_s, sigma_1m=sigma_1m,
                            sigma_1m_sample_count=sigma_1m_n)
                    except Exception as exc:
                        log.exception("trail sizing failed for %s; every other "
                                      "exit rule still runs this cycle",
                                      pos.occ_symbol)
                        self._exit_stage_findings.append(
                            f"TRAIL SIZING FAILED: {pos.occ_symbol} "
                            f"({type(exc).__name__}: {exc}); STOP and every "
                            f"other exit rule still ran this cycle with no "
                            f"trail.")
                        trail_stop, trail_sized = None, False
                    # PROFIT-TURN: the give-back rung's verdict for this cycle, computed BEFORE
                    # `should_exit` so the memory sees every reading whichever rung then sells.
                    # `None` while the switch is off -- nothing read, kept or written.
                    giveback_reading = self._giveback_reading(
                        pos, now=now, sellable=sellable, quote=quote, quote_age_s=quote_age_s)
                    # PROFIT-TURN: the chart-reading exit's verdict, built from the closed
                    # 1-minute bars the drive already reads. `None` while `trend_mode` is "off".
                    trend_verdict = self._trend_verdict(pos, now=now)
                    # MACD-RSI: the strategy's own reading of THIS lot, from the app's hook, which
                    # alone knows who opened it. `None` while the switch is off (the hook is not
                    # called), for a lot another strategy opened, and when the producer fails.
                    macd_rsi_verdict = self._macd_rsi_verdict(pos, now=now)
                    # LONG-TERM (27 Oct 2026): a lot this strategy opened is routed to its OWN,
                    # wholly separate exit function -- never `should_exit` -- see
                    # `tbot.paper_trading.risk.long_term_exits`'s own docstring for why (its step 4, "nothing in
                    # this universe is carried overnight", is unconditional for every OTHER
                    # strategy and must stay that way). `is_long_term` is `False` for every other
                    # position (no hook wired, the hook answering `False`, or the hook raising), so
                    # the `else` branch below calls `should_exit` with precisely the arguments it
                    # received before this change existed -- zero change for any existing strategy
                    # (`test_should_exit_was_not_changed_for_a_lot_the_long_term_strategy_did_not_open`).
                    is_long_term = self._is_long_term_lot(pos)
                    if is_long_term:
                        # LONG-TERM-PROFIT-FLOOR: this lot's highest fresh printed bid since the fill, off the SAME quote,
                        # sellable and age `decide` gets below. `(None, None)` while the floor is off or the profile is not paper.
                        floor_peak, floor_look = self._profit_floor_reading(
                            pos, sellable=sellable, quote=quote, quote_age_s=quote_age_s)
                        # LONG-TERM-STOP-2READINGS: the previous fresh bid of this lot and whether the memory applies to it; the
                        # memory is overwritten with this cycle's bid in the same call, AFTER the previous value is taken.
                        stop_previous, stop_applies = self._stop_reading(
                            pos, sellable=sellable, quote=quote, quote_age_s=quote_age_s)
                        decision = long_term_exits.decide(
                            now=now, entry_price=pos.avg_cost, mark=mark, sellable=sellable,
                            opened_at=pos.opened_at,
                            expiry=quote.expiry if quote else _expiry_from_occ(pos.occ_symbol),
                            config=self.config, next_event_date=self._next_tesla_event_date(now),
                            printed_bid=(None if quote is None else getattr(quote, "bid", None)),
                            quote_age_s=quote_age_s,
                            # LONG-TERM-SAME-DAY (18 Nov 2026): the flatten window in minutes
                            # before the close, from the SAME release-aware rules the shared
                            # ladder and the entry gate read (`_rules_at`: 20 normally, 30 on the
                            # two days before a release and on the report day; the close itself is the exchange
                            # calendar's, so a half day flattens at 12:40). Never a literal.
                            close_before_end_min=self.flatten_window_min(now),
                            floor_peak=floor_peak,
                            # LONG-TERM-SESSION-END-STALE (24 Nov 2026): the lead for the close sale off the LAST KNOWN
                            # bid, or None (off). Only this call passes it: the manual-Sell verdict line, the replays and
                            # the parameter-candidate test keep the fresh-only verdict.
                            stale_sale_before_end_min=self._stale_sale_window_min(),
                            stop_previous_bid=stop_previous,
                            stop_memory=stop_applies,
                        )
                        if decision.reason is long_term_exits.LongTermExitReason.SESSION_END_STALE:
                            self._note_stale_close_sale(pos, decision, now)
                        # TRADE-LEARNING-LOOP Phase 4 wiring fix (9 Nov 2026): the real
                        # exit-side inputs the decision above was just computed from, kept
                        # for `Application._build_long_term_candidate_context` to read back
                        # this same cycle -- see `_long_term_exit_snapshots`'s own docstring.
                        # More than one long_term lot can be open at once (5 of 15 entries on
                        # 19-20 Nov were bought with another lot open; R21 caps the open COST,
                        # not the count), so one snapshot per lot, keyed by contract (PAPER-5,
                        # 21 Nov 2026). The comment that stood here said at most one lot is ever
                        # open and a second would overwrite the first, which is what happened.
                        self._long_term_exit_snapshots[pos.occ_symbol] = {
                            "occ_symbol": pos.occ_symbol,
                            "entry_price": pos.avg_cost,
                            "quantity": pos.quantity,
                            "mark": mark,
                            "sellable": sellable,
                            "opened_at": pos.opened_at,
                            "expiry": quote.expiry if quote else _expiry_from_occ(
                                pos.occ_symbol),
                            "printed_bid": (None if quote is None
                                           else getattr(quote, "bid", None)),
                            "quote_age_s": quote_age_s,
                            "next_event_date": self._next_tesla_event_date(now),
                            "real_exit_reason": str(decision.reason),
                            "floor_peak": floor_peak,
                            "stop_previous_bid": stop_previous,
                            "stop_memory": stop_applies,
                        }
                        # LONG-TERM-GIVEBACK-SHADOW (10 Nov 2026): `giveback_reading` above was
                        # already computed by `_giveback_reading` (it has no strategy check)
                        # and was about to be discarded, since `decision` came from
                        # `long_term_exits.decide` and never reads it. Captured here, read back
                        # once per cycle by `Application` via `long_term_giveback_shadows()`, and
                        # persisted as evidence only -- never fed into `decision` above or any
                        # other real choice. `None` when the switch is off (nothing read,
                        # kept or written -- same as `_giveback_reading` itself).
                        if giveback_reading is not None:
                            self._long_term_giveback_shadow[
                                (pos.venue or VENUE_UNKNOWN, pos.occ_symbol, pos.opened_at)] = {
                                "occ_symbol": pos.occ_symbol,
                                "opened_at": pos.opened_at,
                                "venue": pos.venue or VENUE_UNKNOWN,
                                "price_paid": pos.avg_cost,
                                "quantity": pos.quantity,
                                "reading": giveback_reading,
                            }
                        # LONG-TERM-TREND-SHADOW (11 Nov 2026): `trend_verdict` above was
                        # already computed by `_trend_verdict` (it has no strategy check once
                        # `trend_mode` is on) and was about to be discarded, since `decision`
                        # came from `long_term_exits.decide` and never reads it. Captured
                        # here, read back once per cycle by `Application` via
                        # `long_term_trend_shadows()`, and persisted as evidence only -- never
                        # fed into `decision` above or any other real choice. `None` when the
                        # mode is off (nothing read, kept or written -- same as
                        # `_trend_verdict` itself).
                        if trend_verdict is not None:
                            self._long_term_trend_shadow[
                                (pos.venue or VENUE_UNKNOWN, pos.occ_symbol, pos.opened_at)] = {
                                "occ_symbol": pos.occ_symbol,
                                "opened_at": pos.opened_at,
                                "venue": pos.venue or VENUE_UNKNOWN,
                                "price_paid": pos.avg_cost,
                                "quantity": pos.quantity,
                                "verdict": trend_verdict,
                                "sellable": sellable,
                                # F7 D2: the counterfactual sale may be priced only on a bid the real
                                # ladder could sell at; `None` is "no price" and the recorder then
                                # latches nothing. Never raises: this is a record, not a decision.
                                "fresh_bid": self._trend_shadow_fresh_bid(sellable, quote, quote_age_s),
                                "quote_age_s": quote_age_s,
                            }
                    else:
                        decision = should_exit(
                        now=now,
                        entry_price=pos.avg_cost,
                        mark=mark,
                        # A stop is a sell, so it is measured against a price the
                        # position can be sold at rather than against the mid,
                        # which is a price nobody is offering. The quote is already
                        # in hand here -- it is the same one `exit_limit` prices
                        # the order off two lines below -- so the trigger and the
                        # limit now come from one book instead of two views of it.
                        #
                        # `None` when the quote is missing or unreadable, and the
                        # rules then fall back to the mark. A contract that has
                        # dropped out of the snapshot is the one most in need of an
                        # exit, so an absent spread must never be what stops one.
                        sellable=sellable,
                        # What lets a working position outlive the stopwatch. Every
                        # money rule above is unaffected: the trend is consulted
                        # only after the stop, the target, the decay budget, the
                        # session-end flatten and expiry have all declined to fire.
                        occ_symbol=pos.occ_symbol,
                        trend=self.spot_trail.trend(now),
                        opened_at=pos.opened_at or now,
                        expiry=quote.expiry if quote else _expiry_from_occ(pos.occ_symbol),
                        # A remembered quote supplies a spread and a bid ceiling
                        # and deliberately **not** a theta, so the decay guard is
                        # left exactly as tight as it was before the memory
                        # existed. ``assumed_daily_decay`` is the measured worst
                        # case at 118.8% a day and reaches the 20% budget after
                        # 1.09 trading hours against a 2.0h clock, and its own
                        # reasoning names this case: "every position whose contract
                        # has dropped out of the cycle's snapshot arrives here with
                        # no theta, and a contract that has dropped out of the
                        # chain is the one most in need of managing". The memory
                        # was added so such a position can be *sold*; charging it a
                        # gentler decay because a quarter-hour-old book once
                        # published a theta would be weakening a refusal as a side
                        # effect of restoring an execution.
                        theta=(None if pos.occ_symbol in from_memory
                               else (quote.theta if quote else None)),
                        trail_stop=trail_stop,
                        trail_sized_this_cycle=trail_sized,
                        # What the quick-profit tier needs to know about the price it is
                        # asked to sell into, and nothing else reads: how OLD the quote
                        # behind `sellable` is (the same `quote_age_s` the trail's raise
                        # gate and the exit arms read: unknown counts as stale), and the
                        # bid the BOOK PRINTED, which is what `exit_limit` strikes the
                        # order at -- `sellable` can be a freshmark-shifted mark the book
                        # never printed. QUICK-PROFIT-2: this was computed above and never
                        # passed, so a +$12 "profit" sold off a bid nobody had seen in
                        # forty minutes, and off a modelled bid the order could not book.
                        quote_age_s=quote_age_s,
                        printed_bid=(None if quote is None else getattr(quote, "bid", None)),
                        # The highest readable PRINTED bid this lot has had since its own fill,
                        # or None when that path is not established (STACK-1). Read by the loser
                        # cut and by nothing else; None while the switch is off, so nothing is
                        # read or kept. See `_loser_cut_peak`.
                        peak_bid=self._loser_cut_peak(
                            pos, now=now, quote=quote, quote_age_s=quote_age_s),
                        # The give-back rung's verdict (PROFIT-TURN), read by GIVEBACK and by
                        # nothing else; `None` while the switch is off.
                        giveback=giveback_reading,
                        # The chart-reading exit's verdict (PROFIT-TURN), read by TREND and by
                        # nothing else. `trend=` above is a different thing: the hold-extension
                        # float. Without this argument `trend_mode="act"` was a silent no-op.
                        trend_verdict=trend_verdict,
                        # The MACD/RSI strategy's verdict for this lot (MACD-RSI), read by
                        # MACD_RSI and by nothing else; `None` unless the switch is on and the lot
                        # is the strategy's own.
                        macd_rsi_exit=macd_rsi_verdict,
                        # The ordinary rules, or for the MACD/RSI strategy's own lot only the
                        # quick-profit tier at that strategy's dollar target in place of the global
                        # one (MACD-RSI take-profit); identical to `_rules_at(now)` for any other lot.
                        rules=self._rules_for_position(pos, now=now, quote=quote),
                    )
                if decision.reason is ExitReason.TRAIL:
                    # Section S6: every TRAIL exit's detail records the
                    # high-water mark, the stop and the sellable it fired on
                    # (the last two are already in `decision.detail`, from
                    # `should_exit` itself) and whether the old +target level
                    # was ever reached during the hold -- derivable, never
                    # invented, from the high-water mark this process
                    # actually measured: the mark only ever ratchets up, so
                    # it reached the target level at some point during the
                    # hold if and only if it is at or above it now.
                    _hwm = self._trail_hwm.get(pos.occ_symbol)
                    _target = pos.avg_cost * (1.0 + (self.exit_rules or ExitRules()).target_fraction)
                    if _hwm is None:
                        _trail_extra = " -- high-water mark unknown"
                    else:
                        _reached = "reached" if _hwm >= _target else "never reached"
                        _trail_extra = (
                            f" -- high-water mark {_hwm:.2f}, the "
                            f"{(self.exit_rules or ExitRules()).target_fraction:+.0%} "
                            f"target (${_target:.2f}) was {_reached} during "
                            f"the hold")
                    decision = replace(decision, detail=decision.detail + _trail_extra)
                if self.exit_rules is not None and self.exit_rules.trailing_enabled:
                    # Requirement Zero: this second element of the tuple is
                    # enriched only while the switch is on, so a switch-off
                    # process's `last_exit_look` is untouched by this feature
                    # -- see `test_the_switch_off_left_the_exit_look_exactly_as_before`.
                    self.last_exit_look[pos.occ_symbol] = (
                        str(decision.reason),
                        decision.detail + " | " + self._trail_look_text(
                            pos, trail_stop=trail_stop, trail_sized=trail_sized))
                else:
                    self.last_exit_look[pos.occ_symbol] = (
                        str(decision.reason), decision.detail)
                if held_pick is not None:
                    # HELD-WATCH-ACT: where the operator looks (`/api/positions` serves this text
                    # as `exit_detail`), say what the decision above was priced off.
                    reason_text, detail_text = self.last_exit_look[pos.occ_symbol]
                    self.last_exit_look[pos.occ_symbol] = (
                        reason_text,
                        detail_text + " | priced off " + (book_by_symbol.get(pos.occ_symbol)
                                                          or "an in-cycle held read"))
                if ((giveback_reading is not None or trend_verdict is not None
                        or macd_rsi_verdict is not None)
                        and not decision.should_close and self.exit_rules is not None):
                    # The reader of the give-back and chart-reading rungs' work (PROFIT-TURN):
                    # `/api/positions` serves `last_exit_look`'s text as `exit_detail`, so
                    # whether the give-back gate is armed, the peak and the price a sale waits
                    # for, and what the closed 1-minute bars say, are said where the operator
                    # looks. Only while a switch is on and the lot is still held: a sale says
                    # what it needs to in its own detail.
                    reason_text, detail_text = self.last_exit_look[pos.occ_symbol]
                    if giveback_reading is not None:
                        detail_text += " | " + giveback_look_text(
                            giveback_reading, paid=pos.avg_cost,
                            gate_dollars=self.exit_rules.giveback_gate_dollars)
                    if trend_verdict is not None:
                        detail_text += " | " + trend_look_text(
                            trend_verdict, mode=self.exit_rules.trend_mode)
                    if macd_rsi_verdict is not None:
                        detail_text += " | macd_rsi: " + macd_rsi_verdict.reason
                    self.last_exit_look[pos.occ_symbol] = (reason_text, detail_text)
                if floor_look is not None and not decision.should_close:
                    # LONG-TERM-PROFIT-FLOOR: armed or not, and the prices, where the operator looks (`exit_detail`). After
                    # the HOLD head, which is untouched: the page's "cannot be sold now" alert reads only the text before the
                    # first " | ".
                    reason_text, detail_text = self.last_exit_look[pos.occ_symbol]
                    self.last_exit_look[pos.occ_symbol] = (reason_text, detail_text + " | " + floor_look)
                if self.exit_arms_enabled:
                    # EA-2: the shadow, after the real decision and before the
                    # sell, in its OWN try. It is pure computation (its ledger
                    # writes wait until the loop is over), it reads the very
                    # `sellable` and `quote_age_s` `should_exit` used, and a
                    # failure here is recorded while the sell goes out anyway.
                    # Skipped before touching anything when the switch is off.
                    try:
                        self._exit_arms_step(
                            pos, now=now, snapshot=snapshot, sellable=sellable,
                            quote_age_s=quote_age_s, decision=decision)
                    except Exception as exc:
                        log.exception("exit arms step failed for %s; the real "
                                      "exit is unaffected", pos.occ_symbol)
                        self._exit_arms_failed(f"step {pos.occ_symbol}", exc)
                if not decision.should_close:
                    # The rules no longer want out of this one, so any run of
                    # unfilled exits behind it is over. Without this the
                    # finding would go on being served after the condition
                    # cleared, which is how an alarm stops being read.
                    self._unfilled_exit_cycles.pop(pos.occ_symbol, None)
                    continue
                if quote is None:
                    # Nothing to price the exit against. Recorded rather than
                    # silently skipped: an unclosable position is a real problem.
                    # And counted, because recorded was not read. See
                    # `_unsent_exit_cycles`.
                    self._unsent_exit_cycles[pos.occ_symbol] = (
                        unsent + 1, "no quote to sell against")
                    self._log_exit(closed, pos, decision,
                                   "no quote to sell against", book=book)
                    continue
                # This position's own book, from whichever layer actually
                # answered it -- never the cycle's, which is only correct for
                # a contract the cycle's own chosen snapshot quoted directly.
                # See `_held_quote_map`'s `book_by_symbol` and the comment
                # above `book`'s own assignment. Every line and the order
                # itself, from here to the end of this position's handling,
                # uses this rather than `book`.
                exit_book = book_by_symbol.get(pos.occ_symbol)
                intent = OrderIntent(
                    legs=[Leg(quote=quote, side=Side.SELL)],
                    quantity=abs(pos.quantity),
                    # Lowered once per consecutive cycle the venue declined
                    # this exit. The limit was rebuilt from the same 900s-old
                    # book every cycle as though the last offer had not been
                    # refused: 22 cancelled exits on 2026-09-22 before one
                    # filled 10c lower (PREMORTEM 2026-09-23 #3). Zero until
                    # the venue has declined one, so a first offer is priced
                    # exactly as it always was.
                    # EXIT-FILL: `concession_ticks` is the FIRST offer's margin under the
                    # printed bid (zero unless the rules carry a count: a bare `ExitRules()`
                    # and a prod profile are 0). See `exit_concession_ticks`.
                    limit_price=exit_limit(
                        quote, decision.urgency, sellable=sellable,
                        unfilled=self._unfilled_exit_cycles.get(
                            pos.occ_symbol, 0),
                        concession_ticks=exit_concession_ticks(
                            decision.reason, self.exit_rules.first_concession_ticks)),
                    submitted_at=now,
                    # `exit_book` rides on the recorded order (`record_order`
                    # writes `intent.meta` whole into
                    # `order_events.payload_json`) so the same provenance the
                    # log line carries survives a restart and a ledger replay,
                    # not only this cycle's stdout.
                    # `printed_bid` and `concession_ticks` are the two facts a later study of
                    # unfilled exits was missing (the ledger kept the limit and not the bid it
                    # was struck from): with them every order says how far under the book it was.
                    meta={"exit": True, "reason": str(decision.reason),
                          "detail": decision.detail, "book": exit_book,
                          "printed_bid": getattr(quote, "bid", None),
                          "concession_ticks": exit_concession_ticks(
                              decision.reason, self.exit_rules.first_concession_ticks)},
                )
                if self.dry_run:
                    self._log_exit(closed, pos, decision, "dry run",
                                   book=exit_book)
                    continue
                # **This process may not sell what its broker is not holding.**
                #
                # Before the protective release, before the budget, before
                # `submit`: the order is never offered to anything. At 09:32:41
                # on 2026-09-22 this branch did not exist, `SimulatedBroker`
                # filled three sells of contracts resting at Webull, and
                # `apply_fill` recorded the closes under `venue="webull"`
                # because its only venue comparison ran on the other branch.
                #
                # Refusing leaves the position open, which is the recoverable
                # outcome: it is still at the venue that holds it, it is still
                # covered by whatever is standing there, and the reason is in
                # the rejection table and in the cycle line every sixty seconds
                # until an operator fixes the broker. Selling it here is the
                # unrecoverable one -- the book goes flat and the contract is
                # orphaned with nothing watching it.
                mismatch = self._venue_refusal(pos.occ_symbol)
                if mismatch is not None:
                    self.last_exit_look[pos.occ_symbol] = (
                        "VENUE MISMATCH", mismatch)
                    self._log_exit(
                        closed, pos, decision,
                        f"REFUSED: held at {pos.venue or VENUE_UNKNOWN}, this "
                        f"process is wired to "
                        f"{getattr(self.broker, 'venue', None) or VENUE_UNKNOWN}",
                        venue=pos.venue, book=exit_book)
                    continue
                # **The standing sell comes off before ours goes on.**
                #
                # A venue-resident STOP_LOSS_LIMIT and this exit are two sells
                # against one long contract. Both are live; one fills; the
                # other is now a naked short of an option the account does not
                # own, at a venue, with nothing watching. That is strictly
                # worse than every outcome the exit was trying to avoid, and it
                # is the case that killed four designs of this feature.
                #
                # So the order of operations is release, confirm, *then*
                # submit -- and a release the venue will not confirm stops the
                # exit for this cycle. A position held one more cycle is
                # recoverable and is still covered by the protective order that
                # would not go away; a naked short is neither.
                blocked = self._release_before_exit(pos, now)
                if blocked is not None:
                    # Counted, because an exit that is never submitted leaves
                    # no order for `_count_the_non_fill` to see. See
                    # `_deferred_exit_cycles`.
                    self._deferred_exit_cycles[pos.occ_symbol] = held_back + 1
                    self._log_exit(closed, pos, decision, blocked, book=exit_book)
                    continue
                # **Not beside an exit whose fate is unknown.** See
                # `_exit_outcome_unknown`.
                #
                # AFTER the release, never before it. With the standing sell
                # armed, the protective stage re-places the stop on the same
                # cycle an exit submit raises. Asked before the release, "does
                # any sell rest on this contract" then read the bot's OWN stop
                # as the lost exit, refused, and never reached the release
                # that would take the stop off -- so every later exit on the
                # contract, SESSION_END included, was refused for the rest of
                # the session (review of fix A3-1). After the release, our
                # stop has been withdrawn and confirmed gone, so any sell
                # still resting is one this process cannot address. Asked in
                # every mode, not only with the switch off: a position with no
                # protective identity leaves the release without a lot check.
                if pos.occ_symbol in self._exit_outcome_unknown:
                    resting = self._resting_on_contract(self.broker,
                                                        pos.occ_symbol)
                    # **"Not resting" is not "safe".** A lost exit that
                    # actually FILLED at the venue is not resting either --
                    # nothing rests on a contract that has already been sold
                    # -- so clearing on `resting is False` alone read a fill
                    # as a cancel and sent a second SELL_TO_CLOSE for a lot
                    # the venue no longer held (BLIND-RUN-REST2, survivor 98).
                    # The adapter's own register of decisions whose outcome
                    # is unknown -- the one `_lost_order_on` already reads
                    # for entries -- is asked here too, about the SELL side,
                    # and it only shrinks once this cycle's `reconcile`
                    # (which runs before this stage every cycle) has settled
                    # the order and booked whatever it filled.
                    unresolved = self._sell_leg_unresolved(self.broker,
                                                           pos.occ_symbol)
                    if resting is False and not unresolved:
                        self._exit_outcome_unknown.discard(pos.occ_symbol)
                    else:
                        if resting:
                            why = "the venue still shows a sell resting on it"
                        elif resting is None:
                            why = "the venue's open orders could not be read"
                        else:
                            why = (
                                "the adapter's own register of unresolved "
                                "decisions still names this contract -- most "
                                "likely because the lost sell filled and "
                                "reconcile has not yet booked it")
                        waiting = (
                            "an earlier exit on this contract raised at submit "
                            "and its outcome is unknown, and " + why
                            + "; no second sell is sent beside one that may "
                            "still be live")
                        self._unsent_exit_cycles[pos.occ_symbol] = (
                            unsent + 1, waiting)
                        self._log_exit(closed, pos, decision,
                                       f"NOT SENT: {waiting}", book=exit_book)
                        continue
                key = self._idempotency_key(intent, now, kind="exit",
                                            round_trip=pos.opened_at)
                try:
                    # A floor, not the remaining cycle. See `_offer_budget`:
                    # an exit is never refused for want of time, because the
                    # alternative is a stop that does not get sent.
                    self._offer_budget(started, floor=EXIT_BUDGET_FLOOR_S)
                    if manual_close:
                        self._manual_sent[pos.occ_symbol] = (intent.limit_price, self._wall_now())
                    order = self.broker.submit(intent, key)
                    order = self._cancel_remainder(order)
                    self._attempt_settled(key, order)
                    # Asked before booking, and asked by key rather than read
                    # off `apply_order`'s count, which is also 0 for a fill the
                    # book *refused* -- a sell the venue really executed, which
                    # must never be retried as though it had not happened.
                    #
                    # By prefix, not by the bare unqualified key: `apply_order`
                    # books under `"{key}:{i}:{quantity:g}"` now, and a prefix
                    # match still finds a fill booked under the pre-qualifier
                    # key a replayed ledger may carry. See `Portfolio.apply_order`.
                    already_held = bool(order.fills) and all(
                        self.portfolio.booked_under(
                            f"{order.idempotency_key}:{i}")
                        for i in range(len(order.fills)))
                    # **Always called, `already_held` or not.** `already_held`
                    # is a coarse check -- "does any key with this leg's prefix
                    # exist", true the moment *any* fraction of it is booked,
                    # never mind how much -- and using it to *skip*
                    # `apply_order` could lose a fill: a leg already booked
                    # part-way, whose order this cycle reports a *larger*
                    # cumulative under the very same id, read `already_held`
                    # True from the coarse check alone and the larger
                    # cumulative was never booked (BLIND-RUN-DEFERRED,
                    # REST2-1b#33). `apply_order`'s own dedup is by *prefix*,
                    # through `booked_delta` -- the identical rule
                    # `Engine._unbooked_deltas` and `storage.trades.record_order`
                    # use, not the exact-key match an earlier version of this
                    # comment claimed -- so calling it unconditionally is safe:
                    # a leg already fully covered contributes a delta of zero
                    # and nothing is applied twice, while a leg only partly
                    # covered still books what is actually missing. See
                    # `Portfolio.apply_order`.
                    booked = self._book_order(order, r7_exempt=self._is_long_term_lot(pos))
                    self._record(order)
                    # `already_held` alone is not enough to call this cycle a
                    # non-fill. It is the coarse "any fraction of this leg's
                    # prefix was ever booked" check above, and the exact case
                    # it is coarse about -- a partially-booked leg whose order
                    # this cycle reports a *larger* cumulative under the same
                    # id -- is the one REST2-1b#33 fixed `apply_order` to
                    # book correctly. `apply_order`'s own return is the
                    # precise answer: how many legs it just booked something
                    # new for. When that is zero, `already_held` really did
                    # mean nothing moved, and the branch below is correct.
                    # When it is not, `apply_order` just booked a real fill
                    # -- possibly the one that closed the position -- and
                    # counting it as a non-fill would report a closed
                    # position as still open and at risk (the exact false
                    # "EXIT NOT FILLING" / DESK_BLOCKED_MARKERS marker this
                    # regression guards).
                    if already_held and not booked:
                        # Fills, and every one already in this book: the
                        # broker answered with an order it had under this key,
                        # and nothing was sold. That read "closed" and cleared
                        # the EXIT NOT FILLING counter while the position
                        # stayed open. It is a non-fill, and the key is spent
                        # so the next cycle is a new decision that reaches the
                        # venue. Nothing is resubmitted here.
                        self._retire_attempt(key)
                        self._count_the_non_fill(pos.occ_symbol,
                                                 replace(order, fills=[]))
                        self._log_exit(
                            closed, pos, decision,
                            "NOT SENT: the venue returned an order this book "
                            f"already holds ({order.order_id}); the position "
                            "is still open and the exit is re-proposed next "
                            "cycle", venue=order.venue, book=exit_book)
                        continue
                    self._count_the_non_fill(pos.occ_symbol, order)
                    self._log_exit(closed, pos, decision,
                                   self._exit_outcome(order),
                                   venue=order.venue, book=exit_book)
                    if (decision.reason in _ALL_COOLOFF_AFTER_PROFIT
                            or decision.reason in long_term_exits.REBUY_HOLD_ANY_RESULT):
                        # Remembered only once the lot is flat: an order that is still
                        # resting leaves the position open, and nothing can be bought
                        # back that is still held.
                        after = self.portfolio.positions.get(pos.occ_symbol)
                        if after is not None and not after.is_open:
                            # A reason that is a gain only when the round trip was one
                            # (GIVEBACK: a gap down from the peak is sold under the price paid)
                            # is not filed as a profit sale when it realised a loss: the loss
                            # cooling-off holds it, for its longer window.
                            lost = (decision.reason in _ALL_COOLOFF_NEEDS_A_GAIN
                                    and (after.last_round_trip or 0.0) < 0.0)
                            if not lost:
                                self._profit_taken_at[pos.occ_symbol] = now
                                self._note_floor_sale(decision.reason, pos.occ_symbol, now)
                    # LONG-TERM-STOP-COUNT: a `long_term_stop` sale that left the lot flat is one stop. A manual Sell, the same-day sale,
                    # the floor and the rest are not stops (the writer asks for the exact reason). Never raises.
                    self._note_stop_sale(decision.reason, self.portfolio.positions.get(pos.occ_symbol), now)
                    # EXIT-FILL: the venue declined this offer at the deadline. Offer it again,
                    # once, inside this cycle, rather than wait a minute. Never raises.
                    self._retry_exit_in_cycle(
                        pos, decision=decision, first=intent, order=order, quote=quote,
                        sellable=sellable, started=started, now=now, closed=closed,
                        exit_book=exit_book)
                except VenueMismatch as exc:
                    # The third gate, and the only one that can fire after an
                    # order has actually been placed. `broker.venue` passed the
                    # pre-submit check and the fills it returned named a
                    # different venue, which means this process has just sent an
                    # order somewhere its book cannot account for. Nothing is
                    # booked -- `apply_order` refuses the whole order rather
                    # than half of it -- and the sentence goes somewhere durable
                    # rather than into a log line nobody reads.
                    self._late_venue_findings.append(f"VENUE MISMATCH: {exc}")
                    self.last_exit_look[pos.occ_symbol] = (
                        "VENUE MISMATCH", str(exc))
                    log.error("%s", exc)
                    self._log_exit(closed, pos, decision,
                                   "submitted and NOT booked: the fill named "
                                   f"{exc.fill_venue} and the position is held "
                                   f"at {exc.held_at}",
                                   venue=getattr(self.broker, "venue", None),
                                   book=exit_book)
                except Exception as exc:
                    # The venue the submission was *attempted* at, which is the
                    # one that refused it. The position's own venue answers a
                    # different question here and would name the wrong party if
                    # the two ever differed.
                    #
                    # The message, not only the class. The adapter raises three
                    # different BrokerErrors here -- no time left and nothing
                    # sent; an earlier order may still be live; the decision
                    # already filled -- and their remedies are opposite. The
                    # sibling branch below and the entry path already kept it
                    # (BLIND-RUN-A 2026-09-22, survivor 10).
                    failed = f"submit failed: {type(exc).__name__}: {exc}"
                    self._exit_outcome_unknown.add(pos.occ_symbol)
                    self._unsent_exit_cycles[pos.occ_symbol] = (unsent + 1,
                                                                failed)
                    self._log_exit(closed, pos, decision, failed,
                                   venue=getattr(self.broker, "venue", None),
                                   book=exit_book)
            except Exception as exc:
                log.exception("exit check failed for %s; other positions "
                              "continue", pos.occ_symbol)
                # `exit_book` may not have been assigned yet -- the exit check
                # itself, before any quote was even looked at, can be what
                # raised. `book_by_symbol` still answers correctly for this
                # position if a quote *was* found before the raise; the
                # cycle's own `book` is the only fact left otherwise.
                self._log_exit(closed, pos, None,
                               f"exit check raised: {type(exc).__name__}: {exc}",
                               book=book_by_symbol.get(pos.occ_symbol, book))
        if not lane:
            # N16: what each requested lot's attempt did, for the page. (The pass records its own
            # in `run_requested_exits`, which knows the lots it skipped before the loop.)
            self._note_manual_attempts(closed, manual_at_start, lane=False)
        if self.exit_arms_enabled and not lane:
            # After every sell of this cycle has gone out: resolve the lots that
            # closed and carry out the shadow's writes. Never raises.
            # (Not in the exit-only pass: the next cycle's settle finds the closed lot in the
            # book it reads, and the shadow never costs a requested sale time.)
            try:
                self._exit_arms_settle(now, started)
            except Exception as exc:
                log.exception("exit arms settle failed; the real exits are "
                              "unaffected")
                self._exit_arms_failed("settle", exc)
        return closed

    # ------------------------------------------------ the exit-only pass (N16, 20 Nov 2026)
    def _still_in_book(self, occ: str) -> bool:
        """Is ``occ`` an open position in this book, whichever side?"""
        pos = self.portfolio.positions.get(occ)
        return pos is not None and pos.is_open

    def _is_open_long(self, occ: str) -> bool:
        pos = self.portfolio.positions.get(occ)
        return pos is not None and pos.is_open and pos.quantity > 0

    def _note_manual_attempt(self, occ: str, outcome: str, words: str, *, lane: bool,
                             limit: float | None) -> None:
        """Record one attempt for the page (:class:`ManualAttempt`); a lot that closed has none."""
        if outcome == "closed":
            self.manual_close_attempts.pop(occ, None)
            return
        self.manual_close_attempts[occ] = ManualAttempt(
            request_symbol=occ, phase="sent" if outcome == "sent" else "failed",
            at=self._wall_now(), lane=lane, limit=limit, words=_cap_words(words))

    def _manual_verdict(self, occ: str, lines: list[str]) -> tuple[str, str]:
        """``(outcome, words)`` for one requested lot, from the exit lines it wrote and the book."""
        outcome, text = _judge_exit_lines(lines, still_open=self._still_in_book(occ))
        sent = self._manual_sent.get(occ)
        return outcome, _attempt_words(outcome, text, sent[0] if sent else None)

    def _note_manual_attempts(self, lines: list[str], occs: list[str], *, lane: bool) -> None:
        """After a cycle's exit loop: what each requested lot's attempt did. Never raises."""
        try:
            for occ in occs:
                mine = [line for line in lines if line.split(" ", 1)[0] == occ]
                if not mine:
                    continue
                outcome, words = self._manual_verdict(occ, mine)
                sent = self._manual_sent.get(occ)
                self._note_manual_attempt(occ, outcome, words, lane=lane,
                                          limit=sent[0] if sent else None)
        except Exception:
            log.exception("manual close: the attempt could not be recorded; the sale is "
                          "unaffected")

    def _lane_stale_why(self, age_s: float | None) -> str | None:
        """Why a read is too old to sell off at this instant, or ``None`` when it is not. ``age_s`` is
        :func:`held_read_age_s` at the instant asked; ``None`` (no stamp, a stamp ahead of the clock)
        is no age, which reads as stale: unknown is not fresh."""
        bound = float(self.exit_rules.trail_max_quote_age_s)
        if age_s is not None and age_s <= bound:
            return None
        return (f"the read is {'of unknown age' if age_s is None else f'{age_s:.0f}s old'} at the "
                f"moment of the sale, past the {bound:.0f}s the exits accept")

    def _lane_no_read(self, pos, closed: list[str], book: str | None, *,
                      why: str | None = None) -> None:
        """The pass has no fresh read of this lot: no order, and the line says why. ``why`` is given
        when the read exists but is too old at the moment of the sale; else it is the read's own."""
        occ = pos.occ_symbol
        trace = self._last_read_trace
        if why is None and trace is not None:
            why = trace.why.get(occ) or (f"nothing was asked ({trace.skipped})"
                                         if trace.skipped else None)
        self._manual_sent.pop(occ, None)
        why = why or "no read was taken for it"
        log.info("manual close lane: no fresh read for %s (%s); it is not sold from the pass now; "
                 "the next cycle decides it", occ, why)
        self._log_exit(closed, pos, None, f"no fresh read: {why}", venue=pos.venue, book=book)

    def _lane_refusal(self, now: dt.datetime) -> str | None:
        """Why the exit-only pass may not run at all right now, or ``None``. The first that fails.

        Strict, and every one a sentence the page can show: the switch, the paper profile and
        ``manual_close_enabled`` (:meth:`_fast_lane_on`, asked as three questions so the page can
        say which), a held read in ``act`` mode (a price from a read that decides nothing is a
        contradiction), not a dry run, a venue that has been reconciled since the last restart or
        host sleep, the exchange's regular session, a capability level that may close, and a venue
        that is reachable. It never calls ``ladder.evaluate`` (stateful hysteresis): it reads the
        level the last cycle set.
        """
        cfg = self.config
        if getattr(now, "tzinfo", None) is None:
            return "the time given to the pass has no time zone"
        if cfg.get("manual_close_fast_lane") is not True:
            return "the quick lane is off (manual_close_fast_lane)"
        if cfg.get("profile") != PAPER:
            return "the quick lane runs on the paper profile only"
        if cfg.get("manual_close_enabled") is not True:
            return "manual close is off (manual_close_enabled)"
        if self.held_reads is None:
            return "no held read is wired, so the quick lane has no price"
        mode = self._held_read_mode()
        if mode != "act":
            return f"the held read is {mode}, not act, so the quick lane has no price"
        if self.dry_run:
            return "dry run: nothing is sent"
        if self.exit_rules is None:
            return "no exit rules are wired"
        if not self.reconciled:
            return ("the venue has not been reconciled since the last restart or host sleep; "
                    "the next cycle does that first")
        if not self._in_session(now):
            return "the market is not in its regular session"
        level = getattr(self.ladder, "level", None)
        if not (isinstance(level, Level) and level.may_close):
            return f"the capability level is {level}: nothing may be sent"
        halt = self._venue_halt(now)
        if halt is not None:
            return f"the venue is halted: {halt}"
        return None

    def _lane_lot_refusal(self, occ: str) -> str | None:
        """Why the pass may not sell this symbol, or ``None``: it must be named by a pending request
        handed to the engine, be an open LONG lot in this book, and be held at this broker's venue."""
        if occ not in self.manual_close_requested:
            return "no pending Sell request for it is handed to the engine"
        if not self._is_open_long(occ):
            return "it is not an open long lot in this book"
        return self._venue_refusal(occ)

    def _lane_result(self, occ: str, outcome: str, words: str, *, limit: float | None = None,
                     order_at: dt.datetime | None = None, trace: _ReadTrace | None = None,
                     reconcile_ran: bool = False,
                     reconcile_at: dt.datetime | None = None) -> ExitResult:
        """One lot's :class:`ExitResult`, with the read's numbers from ``trace`` (if one was taken)."""
        if trace is None:
            requests, note, read_at = 0, "no read was made", None
        else:
            requests, read_at = trace.requests, trace.at
            if occ in trace.ok:
                note = "ok"
            elif trace.skipped:
                note = f"skipped: {trace.skipped}"
            else:
                note = trace.why.get(occ, "no usable answer")
        return ExitResult(
            occ_symbol=occ, outcome=outcome, words=_cap_words(words), limit=limit,
            reconcile_ran=reconcile_ran, reconcile_at=reconcile_at, read_requests=requests,
            read_note=_cap_words(note), read_at=read_at, order_at=order_at)

    def _lane_failed(self, occ: str, words: str) -> ExitResult:
        """The pass sent nothing for ``occ``: say why on its attempt (if it is held) and result."""
        if self._still_in_book(occ):
            self._note_manual_attempt(occ, "failed", words, lane=True, limit=None)
        return self._lane_result(occ, "failed", words)

    def run_requested_exits(self, now: dt.datetime,
                            occ_symbols: Iterable[str]) -> list[ExitResult]:
        """Sell the lots the operator asked to sell, now, without a cycle (N16, 20 Nov 2026).

        The Sell button's fast lane. On 19 Nov 2026 three real sales waited 25 to 47 s for the next
        cycle and 12 to 17 s inside it (the chain read, the news, the reconcile); the 12:02 sale was
        struck from a quote 119 s old. This is an exit-only pass: the reconcile (the venue is
        authoritative about what exists), ONE forced held-contract read, then
        :meth:`_run_exits` for those lots -- the same decision (``OPERATOR_MANUAL``, urgency
        immediate), the same ``exit_limit`` and concession, the same ``broker.submit``, the same
        guards (``_exit_outcome_unknown``, the release before the exit, the venue interlock, the
        idempotency key). It has NO order code of its own (a test fails the build if this body
        contains ``.submit(``, ``OrderIntent(`` or a broker import) and NO entry code.

        **Not a cycle.** No ``begin_cycle``, no cycle count, no cadence look, no chain, no news, no
        proposer, no ladder evaluation: the next cycle keeps its deadline and may start late by the
        length of the pass. The pass arms its OWN stopwatch (:class:`CycleWatch`) and restores the
        cycle's in ``finally``: ``_clear_to_send`` reads ``self._watch``, which belongs to the last
        cycle, and a stale one would blame a host sleep in the idle gap on a finished cycle.

        **No fresh read, no order.** A lot whose forced read is skipped (a breaker, a full window),
        unanswered, stamped over 30 s ago at the instant of the decision, unstamped or one-sided is
        NOT sold from the pass, whatever its book quote says; the attempt says why and the request
        stays ``pending``, so the next cycle sells it as it always did.

        **The caller** (``Application``, the loop's own thread, never inside a tick) has refreshed
        :attr:`manual_close_requested` from the request table just before: a symbol is sold only if
        it is BOTH in ``occ_symbols`` and in that set, an open long lot here, at this venue. Gates
        (:meth:`_lane_refusal`) end the pass with every symbol ``failed`` and a stated reason.

        Returns one :class:`ExitResult` per distinct symbol, in the order given. Never raises
        (``BaseException`` excepted); the attempts are in :attr:`manual_close_attempts`.
        """
        wanted = list(dict.fromkeys(occ_symbols))
        if not wanted:
            return []
        try:
            refusal = self._lane_refusal(now)
            if refusal is not None:
                return [self._lane_failed(occ, refusal) for occ in wanted]
            results: dict[str, ExitResult] = {}
            lots: list[str] = []
            for occ in wanted:
                why = self._lane_lot_refusal(occ)
                if why is None:
                    lots.append(occ)
                else:
                    results[occ] = self._lane_failed(occ, why)
            if lots:
                results.update(self._lane_run(now, lots))
            return [results[occ] for occ in wanted]
        except Exception as exc:
            log.exception("the exit-only pass failed; the next cycle sells the request as before")
            return [self._lane_failed(occ, f"the pass raised {type(exc).__name__}: {exc}")
                    for occ in wanted]

    def _note_rules_verdict_beside_manual_sale(self, pos, *, now: dt.datetime, mark: float | None,
                                               sellable: float | None, quote,
                                               quote_age_s: float | None) -> None:
        """L-C6 (20 Nov 2026, record only): write ONE line saying what the strategy's own exit rules
        would have decided for a ``long_term`` lot the operator is selling by hand, so a later reader
        can tell a Sell that cut a winner short from one that beat the stop (the 20 Nov review had
        3 Sells and no way to say what the rule would have done).

        The line is the verdict of :func:`tbot.paper_trading.risk.long_term_exits.decide`, called with
        the inputs the non-manual branch gives it, on the data this sale is priced from (a read the
        pass took, or the cycle's quote). It decides nothing: the manual rung's decision was built before
        this runs and is never replaced, a fault here is a DEBUG line and the sale goes on, and a lot of
        another strategy gets no line (``should_exit`` takes inputs this branch does not compute). One
        line per lot (:attr:`_manual_verdict_noted`), not per attempt. It is NOT the ``manual close lane:``
        timing line, whose pinned format is untouched. Never raises."""
        try:
            if not self._is_long_term_lot(pos):
                return
            if self._manual_verdict_noted.get(pos.occ_symbol, "unset") == pos.opened_at:
                return
            self._manual_verdict_noted[pos.occ_symbol] = pos.opened_at
            stop_previous, stop_applies = self._stop_reading(pos, sellable=sellable, quote=quote,
                                                             quote_age_s=quote_age_s, update=False)
            would = long_term_exits.decide(
                now=now, entry_price=pos.avg_cost, mark=mark, sellable=sellable,
                opened_at=pos.opened_at,
                expiry=quote.expiry if quote else _expiry_from_occ(pos.occ_symbol),
                config=self.config, next_event_date=self._next_tesla_event_date(now),
                printed_bid=(None if quote is None else getattr(quote, "bid", None)),
                quote_age_s=quote_age_s, close_before_end_min=self.flatten_window_min(now),
                floor_peak=self._profit_floor_reading(pos, sellable=sellable, quote=quote,
                                                      quote_age_s=quote_age_s, update=False)[0],
                stop_previous_bid=stop_previous, stop_memory=stop_applies)
            log.info("manual close rule verdict: %s: the strategy's own rules would say %s (%s). The "
                     "operator's Sell is what runs; this line is a record and nothing was decided "
                     "from it.", pos.occ_symbol, would.reason, " ".join(str(would.detail).split())[:160])
        except Exception:
            log.debug("the rule verdict beside a manual Sell could not be computed", exc_info=True)

    def _lane_run(self, now: dt.datetime, lots: list[str]) -> dict[str, ExitResult]:
        """The pass's own stopwatch around :meth:`_lane_body`; restored in ``finally``."""
        saved = (self._watch, self._watch_result)
        stub = CycleResult(at=now.astimezone(ET), level=self.ladder.level, market_open=True)
        started = time.monotonic()
        findings_from = len(self._exit_stage_findings)
        try:
            try:
                self._watch = CycleWatch(self.host_clock or real_host_clock, now,
                                         gap_threshold_s(self.config))
            except Exception:
                self._watch = None
                log.exception("the host clock guard could not start the exit-only pass's "
                              "stopwatch; the pass goes on without it")
            self._watch_result = stub
            return self._lane_body(now, lots, started, stub)
        finally:
            self._watch, self._watch_result = saved
            # What the pass found outside any cycle's record: the venue findings of its reconcile
            # (a fill nobody here decided, a stale clock) go to the NEXT cycle's record, as every
            # late venue finding does; the exit stage's own findings are logged here and dropped
            # (the attempts carry the reason), so they do not read as the next cycle's.
            self._late_venue_findings.extend(stub.errors)
            self._forgive_refused_exits()
            findings = self._exit_stage_findings[findings_from:]
            del self._exit_stage_findings[findings_from:]
            for finding in findings:
                log.warning("manual close lane: %s", finding)

    def _lane_body(self, now: dt.datetime, lots: list[str], started: float,
                   stub: CycleResult) -> dict[str, ExitResult]:
        """Steps 4, 4a and 5 of :meth:`tick` for ``lots`` only: reconcile, read, exit."""
        reconciled_now = False
        found: list[PlacedOrder] = []
        try:
            self._offer_budget(started, sending=False)
            found = list(self.broker.reconcile() or [])
            reconciled_now = True
        except Exception as exc:
            # As tick does for every reconcile after the first: a finding, and the pass goes on,
            # because a venue hiccup must not be able to stop a requested sale.
            log.exception("the exit-only pass's reconcile failed; the pass goes on")
            self._late_venue_findings.append(f"reconcile: {type(exc).__name__}: {exc}")
        timing = {"reconcile_ran": reconciled_now, "reconcile_at": self._wall_now()}
        try:
            self._book_discovered(found, stub, now, self.last_snapshot)
        except Exception as exc:
            log.exception("venue fill discovery failed in the exit-only pass; the book is unchanged")
            stub.errors.append(f"discovery: {type(exc).__name__}: {exc}")
        if self._stale_cycle(stub, "after the venue was reconciled"):
            return {occ: self._lane_result(
                occ, "failed", "the host slept while the pass ran: nothing was sent, and the next "
                "cycle reconciles with the venue first", **timing) for occ in lots}
        try:
            self._refresh_protection(now, stub, reconciled=reconciled_now)
        except Exception as exc:
            log.exception("the protection map could not be built in the exit-only pass")
            self.protection = {}
            stub.errors.append(f"protection: {type(exc).__name__}: {exc}")
        out: dict[str, ExitResult] = {}
        # What the venue reported may have closed a lot (a stop, a sale by hand): it needs no order.
        for occ in [o for o in lots if not self._still_in_book(o)]:
            out[occ] = self._lane_result(
                occ, "closed", "it left the book while the venue was reconciled: no order was sent",
                **timing)
        remaining: list[str] = []
        for occ in lots:
            if occ in out:
                continue
            why = self._lane_lot_refusal(occ)
            if why is None:
                remaining.append(occ)
            else:
                out[occ] = self._lane_failed(occ, why)
        if not remaining:
            return out
        self._last_read_trace = None
        for occ in remaining:
            self._manual_sent.pop(occ, None)
        try:
            lines = self._run_exits(now, {}, self.last_snapshot, started,
                                    only=frozenset(remaining), lane=True)
        except Exception as exc:
            log.exception("the exit stage raised inside the exit-only pass")
            lines = [f"{occ} not evaluated [exit stage raised {type(exc).__name__}] @-"
                     for occ in remaining]
        trace = self._last_read_trace
        for occ in remaining:
            mine = [line for line in lines if line.split(" ", 1)[0] == occ]
            outcome, words = self._manual_verdict(occ, mine)
            sent = self._manual_sent.get(occ)
            limit, order_at = sent if sent else (None, None)
            self._note_manual_attempt(occ, outcome, words, lane=True, limit=limit)
            out[occ] = self._lane_result(occ, outcome, words, limit=limit, order_at=order_at,
                                         trace=trace, **timing)
            if outcome == "closed":
                self._manual_sent.pop(occ, None)
        return out

    def _unpriceable_notice(self, unpriceable: list[str]) -> str:
        """Which contracts have no mark, and for how many cycles.

        The line was ``unpriceable: TSLA...`` and it said the same thing on the
        first cycle and on the thirteenth. What an operator needs is the run
        length, because that is what separates a source switch from the state
        measured at the 2026-09-08 opening bell -- 13 consecutive winning
        snapshots carrying 96 usable contracts against Cboe's 4,510, during
        which no entry was proposed, a triggered stop could not be sent and
        ``equity()`` carried the position at what was paid for it.

        Never raises: a sentence that could fail the cycle would be a new way
        to stop trading rather than a record of one.
        """
        try:
            named = set(unpriceable)
            for occ in [o for o in self._unpriceable_cycles if o not in named]:
                self._unpriceable_cycles.pop(occ, None)
            parts = []
            for occ in sorted(named):
                n = self._unpriceable_cycles.get(occ, 0) + 1
                self._unpriceable_cycles[occ] = n
                parts.append(f"{occ} ({n} consecutive cycle(s))")
            return ("unpriceable: no book in this process quotes " +
                    ", ".join(parts) +
                    ". It cannot be sold and no entry is proposed while it is "
                    "held.")
        except Exception as exc:
            return f"unpriceable: {', '.join(unpriceable)} ({type(exc).__name__})"

    def _count_the_non_fill(self, occ: str, order: PlacedOrder) -> None:
        """Keep score of exits that were placed and came back with nothing.

        One non-fill is ordinary: the book moves between the snapshot and the
        submit, the remainder is cancelled, and the exit is re-proposed next
        cycle from the position that is still open. A *run* of them is a
        position that cannot be closed, and nothing counted them -- see
        :data:`UNFILLED_EXIT_CYCLES`.
        """
        if order.fills:
            self._unfilled_exit_cycles.pop(occ, None)
            return
        self._unfilled_exit_cycles[occ] = self._unfilled_exit_cycles.get(occ, 0) + 1

    def _requoted(self, occ: str, quote):
        """``(quote, True)`` with the freshest usable bid and ask, else ``(quote, False)``.

        Asks :attr:`exit_requote` for ONE contract and takes the answer only if it is a real
        two-sided market (finite, positive bid, ask at or above it) the venue STAMPED, and the
        stamp is not older than the quote already in hand: an answer that cannot be shown to be
        newer is the same book again, and a bid read from an older book must never price an order
        the cycle's own, newer book would have priced higher or lower. Everything else about the
        contract stays the cycle's (`dataclasses.replace`). Never raises. Not called without the
        time for it: the caller has checked `EXIT_RETRY_MIN_LEFT_S`.
        """
        ask = self.exit_requote
        if ask is None:
            return quote, False
        try:
            got = ask(occ)
        except Exception:
            log.exception("the exit requote for %s raised; the retry is priced off this "
                          "cycle's own book", occ)
            return quote, False
        try:
            if got is None:
                return quote, False
            bid, offer = float(got.bid), float(got.ask)
            if not (math.isfinite(bid) and math.isfinite(offer) and bid > 0.0 and offer >= bid):
                return quote, False
            stamp = got.quoted_at
            if stamp is None or stamp.tzinfo is None:
                return quote, False
            held = getattr(quote, "quoted_at", None)
            if held is not None and held.tzinfo is not None and stamp < held:
                return quote, False
            return replace(quote, bid=bid, ask=offer, bid_size=got.bid_size,
                           ask_size=got.ask_size, quoted_at=stamp), True
        except Exception:
            log.exception("the exit requote for %s could not be read; the retry is priced "
                          "off this cycle's own book", occ)
            return quote, False

    def _retry_submit_budget(self, left: float) -> tuple[bool, float | None, str]:
        """``(go, budget_s, why)``: the submit budget a retry may be given, or that it may not go.

        The venue's order endpoints are metered (30 detail reads per 60 s on the sandbox, 2 per 2
        s in production) and a held-position watch tick refuses to send unless the adapter says
        its worst case fits. A retry spends the same window, so it asks the same question of the
        same reading (``order_query_state``, duck-typed: the simulator has no window and the
        question is skipped, as it was for the first offer). The budget is the largest of
        :data:`EXIT_RETRY_BUDGET_MAX_S`, 6, 5 and :data:`EXIT_BUDGET_FLOOR_S` seconds, no more than
        the cycle has left, whose worst case fits; an adapter that cannot answer is not room.
        """
        # Asked by ATTRIBUTE after a presence test, not by `getattr(.., "name")`: the dead-symbol
        # guard sees an attribute reference and cannot see a string.
        if not callable(getattr(self.broker, "order_query_state", None)):
            return True, None, ""
        top = min(float(left), EXIT_RETRY_BUDGET_MAX_S)
        smallest_worst = None
        room = 0
        for candidate in sorted({top, 6.0, 5.0, EXIT_BUDGET_FLOOR_S}, reverse=True):
            if candidate > top or candidate < EXIT_BUDGET_FLOOR_S:
                continue
            try:
                room, worst = self.broker.order_query_state(candidate)
            except Exception:
                log.exception("the adapter could not say how much of the order-detail window is "
                              "left; no in-cycle retry")
                return False, None, "the venue's order-detail window could not be read"
            smallest_worst = worst
            if room >= worst:
                return True, candidate, ""
        return (False, None,
                f"the venue's order-detail window has room for {room} more calls and the "
                f"smallest retry can make {smallest_worst}")

    def _retry_exit_in_cycle(self, pos, *, decision, first: OrderIntent, order: PlacedOrder,
                             quote, sellable: float | None, started: float | None,
                             now: dt.datetime, closed: list[str],
                             exit_book: str | None, watch_tick: bool = False) -> None:
        """Offer an exit the venue declined at the deadline once more, inside this cycle.

        EXIT-FILL (13 Oct 2026). On 13 Oct the +$12 tier fired twice on a fresh printed bid,
        both sells were struck at that bid and cancelled at the 5.5 s deadline, and the next
        offer was a cycle -- a minute -- later, when the bid had fallen $0.05 to $0.30: the lot
        was sold at $1.12, -$14. This is the retry that does not wait the minute. At most
        :attr:`ExitRules.retry_max_in_cycle` (0 to 2, prod 0) extra offers per position per
        cycle; it is a no-op at 0, in dry run and when the cycle's clock was not given.

        **``watch_tick`` is the 60-second cycle's retry and not the watch's.** A held-position
        watch tick (HELD-WATCH-B) has its own attempt budget and send path and is itself
        re-run five seconds later, so it passes ``watch_tick=True`` and nothing is retried inside
        it: a second offer from the same tick would be an attempt that budget never counted.

        **Never two live sells on one lot.** A retry is only made after ALL of these, asked in
        this order, each refusal ending it (the exit then waits for the next cycle, exactly as
        it always did):

        1. the previous order came back from ``submit`` TERMINAL, CANCELLED, with no fill and no
           venue refusal. ``submit`` never returns a non-terminal order: it cancels and polls
           until the venue says terminal, and RAISES when it cannot (that raise is the
           first attempt's handler -- ``_exit_outcome_unknown`` -- and never reaches here);
        2. the lot is still open in this book;
        3. the cycle has :data:`EXIT_RETRY_MIN_LEFT_S` of its deadline left, before the requote
           and after it, and the venue's order-detail window has room for the retry's worst case
           (:meth:`_retry_submit_budget`, the reading a held-position watch tick is gated on):
           the retry is given the largest submit budget that fits, never a whole 8 s it cannot
           afford;
        4. :meth:`_release_before_exit` is asked AGAIN (the standing protective sell, the clock
           guard, and the contract-level "nothing else rests" read);
        5. nothing of ours is unresolved on this contract's SELL side
           (:meth:`_sell_leg_unresolved`), and the venue says -- positively, ``False``, not
           ``None`` -- that no sell rests on it (:meth:`_resting_on_contract`). The keying is
           the contract and the side, the lost-order block's own.

        **A retry is a different decision.** Its limit is strictly under the declined one (an
        offer is never repeated), so :meth:`_idempotency_key` gives it its own key; it is
        recorded as its own order with ``retry_in_cycle`` and ``concession_ticks`` in its meta.
        The offer is the freshest printed bid where a reader exists (:meth:`_requoted`) and the
        cycle's own book otherwise, ``first_concession_ticks`` further down per attempt and
        never lower than the per-unfilled ladder's. A rung that sells a GAIN is not retried
        into a fresh bid under the price paid (the give-back rung's own condition): that sale
        would be a loss the rung did not decide, and the next cycle re-decides. A retry that
        fills is booked exactly as the first attempt's would be; one that does not leaves the
        unfilled-cycle count where the cycle put it (a cycle is one count, however many offers).
        Exits are not cost-gated (closing is how risk is reduced), so there is no gate to re-run.
        Never raises.
        """
        occ = pos.occ_symbol
        rules = self.exit_rules
        try:
            wanted = getattr(rules, "retry_max_in_cycle", 0)
            if (rules is None or self.dry_run or started is None or watch_tick
                    or isinstance(wanted, bool) or not isinstance(wanted, int) or wanted <= 0):
                return
            wanted = min(wanted, 2)
            previous = order
            for attempt in range(1, wanted + 1):
                if (not previous.is_terminal or previous.fills
                        or previous.status is not OrderStatus.CANCELLED
                        or previous.reject_reason):
                    return
                held = self.portfolio.positions.get(occ)
                if held is None or not held.is_open:
                    return
                left = self.deadline_s - (time.monotonic() - started)
                if left < EXIT_RETRY_MIN_LEFT_S:
                    log.info("exit retry for %s skipped: %.1fs of the %.0fs cycle left, under "
                             "the %.1fs it needs", occ, left, self.deadline_s,
                             EXIT_RETRY_MIN_LEFT_S)
                    return
                use, fresh = self._requoted(occ, quote)
                left = self.deadline_s - (time.monotonic() - started)
                if left < EXIT_RETRY_MIN_LEFT_S:
                    log.info("exit retry for %s skipped: the requote left %.1fs of the cycle, "
                             "under the %.1fs it needs", occ, left, EXIT_RETRY_MIN_LEFT_S)
                    return
                if decision.reason in _ALL_GAIN_REASONS:
                    bid = getattr(use, "bid", None)
                    readable = bid is not None and math.isfinite(bid)
                    if not readable or round(bid, 4) < round(pos.avg_cost, 4):
                        seen = f"${bid:.2f}" if readable else "unreadable"
                        self._log_exit(
                            closed, pos, decision,
                            f"RETRY {attempt} not sent: the freshest printed bid ({seen}) is "
                            f"not at or above the ${pos.avg_cost:.2f} paid, and a "
                            f"{decision.reason} sells a gain; the next cycle re-decides",
                            book=exit_book)
                        return
                ticks = exit_concession_ticks(decision.reason, rules.first_concession_ticks,
                                              attempt)
                # The cycle's count already holds this cycle's first decline; a second retry has
                # been declined once more than that. The ladder deepens per DECLINED OFFER, the
                # cycle counter (the alarm's) per cycle.
                limit = exit_retry_limit(
                    use, decision.urgency, declined=previous.intent.limit_price,
                    sellable=None if fresh else sellable,
                    unfilled=self._unfilled_exit_cycles.get(occ, 0) + (attempt - 1),
                    concession_ticks=ticks)
                if limit is None:
                    # Nothing lower to offer (the declined offer is already at the minimum
                    # tick, or no bid is readable): the same offer again is the one the venue
                    # just declined, and it is re-proposed next cycle from a new book.
                    return
                # The first offer's own intent, repriced -- never a second construction of a
                # SELL leg (a test holds the engine to exactly one): same contract, same side,
                # same size, a new quote, limit and meta.
                intent = replace(
                    first,
                    legs=[replace(first.legs[0], quote=use)],
                    limit_price=limit,
                    meta={**dict(first.meta or {}),
                          "printed_bid": getattr(use, "bid", None),
                          "concession_ticks": ticks, "retry_in_cycle": attempt,
                          "requoted": fresh,
                          "requote_quoted_at": (use.quoted_at.isoformat() if fresh else None)},
                )
                go, budget, why_not = self._retry_submit_budget(left)
                if not go:
                    self._log_exit(closed, pos, decision,
                                   f"RETRY {attempt} not sent: {why_not}", book=exit_book)
                    return
                blocked = self._release_before_exit(pos, now)
                if blocked is not None:
                    self._log_exit(closed, pos, decision,
                                   f"RETRY {attempt} not sent: {blocked}", book=exit_book)
                    return
                if occ in self._exit_outcome_unknown:
                    return
                resting = self._resting_on_contract(self.broker, occ)
                if resting is not False or self._sell_leg_unresolved(self.broker, occ):
                    why = ("the venue's open orders could not be read" if resting is None
                           else "a sell still rests on the contract, or the adapter's own "
                                "register of unresolved decisions names it")
                    self._log_exit(
                        closed, pos, decision,
                        f"RETRY {attempt} not sent: {why}; no second sell is sent beside one "
                        f"that may still be live", book=exit_book)
                    return
                key = self._idempotency_key(intent, now, kind="exit", round_trip=pos.opened_at)
                try:
                    self._offer_budget(started, floor=EXIT_BUDGET_FLOOR_S)
                    if budget is not None:
                        # The size the window was checked for: `_offer_budget` has just handed
                        # the adapter the whole of what the cycle has left (its ceiling, 8 s).
                        self.broker.set_cycle_budget(budget)
                    if occ in self.manual_close_requested:
                        self._manual_sent[occ] = (limit, self._wall_now())      # N16
                    sent = self.broker.submit(intent, key)
                    sent = self._cancel_remainder(sent)
                    self._attempt_settled(key, sent)
                    already_held = bool(sent.fills) and all(
                        self.portfolio.booked_under(f"{sent.idempotency_key}:{i}")
                        for i in range(len(sent.fills)))
                    booked = self._book_order(sent, r7_exempt=self._is_long_term_lot(pos))
                    self._record(sent)
                    if already_held and not booked:
                        self._retire_attempt(key)
                        self._log_exit(
                            closed, pos, decision,
                            f"RETRY {attempt} NOT SENT: the venue returned an order this book "
                            f"already holds ({sent.order_id})", venue=sent.venue, book=exit_book)
                        return
                except VenueMismatch as exc:
                    self._late_venue_findings.append(f"VENUE MISMATCH: {exc}")
                    self.last_exit_look[occ] = ("VENUE MISMATCH", str(exc))
                    log.error("%s", exc)
                    self._log_exit(closed, pos, decision,
                                   f"RETRY {attempt} submitted and NOT booked: the fill named "
                                   f"{exc.fill_venue} and the position is held at "
                                   f"{exc.held_at}", venue=getattr(self.broker, "venue", None),
                                   book=exit_book)
                    return
                except Exception as exc:
                    failed = f"submit failed: {type(exc).__name__}: {exc}"
                    self._exit_outcome_unknown.add(occ)
                    unsent = self._unsent_exit_cycles.get(occ, (0, ""))[0]
                    self._unsent_exit_cycles[occ] = (unsent + 1, failed)
                    self._log_exit(closed, pos, decision, f"RETRY {attempt} {failed}",
                                   venue=getattr(self.broker, "venue", None), book=exit_book)
                    return
                if sent.fills:
                    # Sold, wholly or partly: the run of declines is over.
                    self._unfilled_exit_cycles.pop(occ, None)
                self._log_exit(
                    closed, pos, decision,
                    f"RETRY {attempt} of {wanted} at ${limit:.2f} against the "
                    f"{'freshly read' if fresh else 'cycle'} bid ${use.bid:.2f} "
                    f"(tick term {ticks}, the offer declined was ${previous.intent.limit_price:.2f}): "
                    f"{self._exit_outcome(sent)}", venue=sent.venue, book=exit_book)
                if sent.fills:
                    if (decision.reason in _ALL_COOLOFF_AFTER_PROFIT
                            or decision.reason in long_term_exits.REBUY_HOLD_ANY_RESULT):
                        after = self.portfolio.positions.get(occ)
                        if after is not None and not after.is_open:
                            lost = (decision.reason in _ALL_COOLOFF_NEEDS_A_GAIN
                                    and (after.last_round_trip or 0.0) < 0.0)
                            if not lost:
                                self._profit_taken_at[occ] = now
                                self._note_floor_sale(decision.reason, occ, now)
                    # LONG-TERM-STOP-COUNT: a retry that fills a stop sale is the stop (the key keeps one lot one stop).
                    self._note_stop_sale(decision.reason, self.portfolio.positions.get(occ), now)
                    return
                previous = sent
        except Exception:
            log.exception("the in-cycle exit retry for %s failed; the exit is re-proposed "
                          "next cycle", occ)

    def exit_findings(self) -> list[str]:
        """What the exit stage found that ``result.exits`` cannot carry.

        Two conditions -- an exit placed and unfilled for too long, and one
        held back by the protective interlock -- plus the drain for any venue
        mismatch that surfaced after a submit (:attr:`_late_venue_findings`).

        Read once a cycle by :meth:`tick` into ``result.errors``, which is what
        puts a sentence in the rejection table and on the dashboard. A count
        that nothing reads would be the defect this repository keeps paying for
        -- ``result.exits`` already had no reader beyond a length.
        """
        out: list[str] = []
        # Before the counters below are read: a send the clock guard refused is
        # neither an unknown outcome nor a run of "not sent" cycles.
        self._forgive_refused_exits()
        # Drained, not copied: see `_late_venue_findings`. One event, reported
        # once, on the cycle it happened.
        out.extend(self._late_venue_findings)
        self._late_venue_findings.clear()
        out.extend(self._exit_stage_findings)
        self._exit_stage_findings.clear()
        for occ, n in sorted(self._unfilled_exit_cycles.items()):
            if n < UNFILLED_EXIT_CYCLES:
                continue
            out.append(
                f"EXIT NOT FILLING: {occ} has had an exit order placed and "
                f"cancelled unfilled on {n} consecutive cycles. The rules have "
                f"decided to be out of this position and the venue is not "
                f"taking the offer; it is still open and still at risk.")
        for occ, n in sorted(self._deferred_exit_cycles.items()):
            if n < UNFILLED_EXIT_CYCLES:
                continue
            # The same failure by the other route, and it is quieter: no order
            # was ever placed, so the non-fill counter above cannot see it.
            out.append(
                f"EXIT NOT SENT: {occ} has had its exit held back on {n} "
                f"consecutive cycles because the standing sell at the venue "
                f"could not be confirmed withdrawn. The position is still "
                f"covered by that protective order and by nothing else, and "
                f"the rules want out of it.")
        for occ, (n, why) in sorted(self._unsent_exit_cycles.items()):
            if n < UNFILLED_EXIT_CYCLES:
                continue
            # The third route, and the quietest: no order, no interlock, one
            # log.info line a cycle. "EXIT NOT SENT" on purpose -- it is the
            # phrase `shadow.DESK_BLOCKED_MARKERS` reads as "the desk wanted
            # out and could not get out", which is exactly this.
            out.append(
                f"EXIT NOT SENT: {occ} -- the rules want out of it and no sell "
                f"has reached the venue on {n} consecutive cycles. Latest "
                f"reason: {why}. It is still open and still at risk.")
        return out

    @staticmethod
    def _exit_outcome(order: PlacedOrder) -> str:
        """What became of one exit, in the venue's own words where it has any.

        This was ``"closed" if order.fills else "did not fill; cancelled"``,
        and the second half was a false description of the case that matters
        most. A sell of a contract with no bid comes back REJECTED with
        ``reject_reason`` "... has no two-sided quote" -- the venue refusing an
        order it cannot price -- and it was recorded with a phrase that reads
        like an ordinary resting limit, on a position that can never be sold,
        every cycle, while the reject reason was never surfaced anywhere.

        A rejection and a cancelled remainder are different facts with
        different remedies, so they are different sentences.
        """
        if order.fills:
            # By quantity, not by the presence of a fill. A 2-lot stop that
            # sold 1 and had the remainder cancelled read "closed" with the
            # book still holding 1 (BLIND-RUN-A 2026-09-22, survivor 7).
            sold = sum(abs(f.quantity) for f in order.fills)
            asked = order.intent.quantity
            if asked and sold < asked:
                return (f"PARTIAL: {sold:g} of {asked} sold; the remainder was "
                        f"cancelled and the rest of the position is still "
                        f"open")
            return "closed"
        if order.reject_reason:
            return f"REFUSED by the venue: {order.reject_reason}"
        return "did not fill; cancelled"

    def _cancel_remainder(self, order: PlacedOrder,
                          result: CycleResult | None = None) -> PlacedOrder:
        """Leave nothing working at the venue when the cycle ends.

        A partially filled order leaves a remainder live at the broker. Nothing
        re-submitted it and nothing cancelled it, so it vanished from the bot's
        view while the venue went on working it: the book said one contract, the
        venue said one filled and one working, and the disagreement was
        permanent because the order never appeared in a decision again.

        **Cancelled, not chased.** The risk engine sized and approved that order
        against account state at one instant, and cash, the day's friction and
        the position count all move as orders fill. A remainder still resting can
        fill at any later moment -- after the kill switch has tripped, after the
        friction budget is exhausted, after the position cap is reached -- and it
        would have passed through no gate at all. That is a second path into the
        market that bypasses the risk engine, which is the same thing the
        read-only dashboard rule forbids.

        Chasing it is worse than waiting a cycle, and waiting a cycle is cheap.
        The limit came from a snapshot that is already stale within the cycle, so
        re-sending it aims at a market that has moved. Measured decay is 8.61% of
        premium a day, which over a 390-minute session is about 0.02% a minute,
        against a 2.8% round-trip spread: one cycle of delay costs under a
        hundredth of one crossing. Nothing is abandoned by cancelling either --
        entries are re-proposed next cycle through every gate, and exits are
        re-proposed from the position that is still open, at the bid current
        then.

        A cancel that fails is recorded, never raised. The venue is authoritative
        and ``reconcile`` will find the order after any restart.
        """
        if order.is_terminal:
            return order
        try:
            cancelled = self.broker.cancel(order.order_id)
        except Exception as exc:
            note = f"cancel {order.order_id}: {type(exc).__name__}: {exc}"
            if result is not None:
                result.errors.append(note)
            log.warning("remainder left working at the venue: %s", note)
            return order
        log.warning("cancelled %d of %d still working on %s after a %s",
                    order.leaves_quantity, order.intent.quantity,
                    order.order_id, order.status)
        return cancelled

    def _record(self, order: PlacedOrder) -> None:
        """Hand the order to the ledger. A bookkeeping failure never stops a cycle."""
        if self.on_order is None:
            return
        try:
            self.on_order(order)
        except Exception:
            log.exception("order not recorded; trading unaffected")

    @staticmethod
    def _log_exit(sink: list[str], pos, decision, outcome: str,
                  venue: str | None = None, book: str | None = None) -> None:
        """Record one exit, and say it out loud.

        `decision` is None when the exit check itself raised, which is the one
        case where there is no decision to describe. The position still has to
        appear in the record: a position that could not be evaluated is exactly
        the one an operator needs to see.

        **The venue is named.** `venue` is the venue that executed the order
        where there is an order, and the venue the position is held at where
        there is not -- a dry run, a missing quote, a submission that failed.
        Both answer the one question the line is being extended to answer, and
        `VENUE_UNKNOWN` is what a position replayed off a pre-venue ledger
        reads as rather than a guess.

        **The book is named too (VAL-3 survivor 2).** `book` is
        `_exit_book_provenance(snapshot)` from the caller's own cycle --
        `"webull_chain 2s measured"` or `"cboe_delayed 900s assumed"` -- so a
        reader of a stop line can tell a real-time fire from one made on a
        15-minute-old fallback without cross-referencing the chain-router log
        by timestamp. `None` (the default, kept for the two direct-call sites
        in `tests/test_venue_identity.py` that predate this field and pass no
        book) omits the fragment rather than printing a guess; every call from
        `_run_exits` passes one explicitly. Reporting only: this string is
        never read by `should_exit`, `exit_limit` or anything that decides
        whether or at what price a sell goes out, so a source flip changes
        what the line says, never what the exit does.

        **It reaches the log.** These sentences went into `CycleResult.exits`,
        which is read for a count in `summary()` and by nothing else: the rule
        that fired, the numbers it fired on, the outcome and now the venue were
        assembled every time an exit was considered and then discarded. Logging
        here rather than at the call sites means no branch can be added later
        that records an exit without saying so, and it is cheap -- this runs
        only when a position actually triggered, which on the live tape is a
        handful of lines a session.
        """
        what = decision.describe() if decision is not None else "not evaluated"
        at = venue or getattr(pos, "venue", None) or VENUE_UNKNOWN
        line = f"{pos.occ_symbol} {what} [{outcome}] @{at}"
        if book:
            line += f" (book {book})"
        sink.append(line)
        log.info("exit: %s", line)

    @staticmethod
    def _exit_book_provenance(snapshot: ChainSnapshot | None) -> str | None:
        """How old and from where the book behind this cycle's exits was.

        VAL-3 survivor 2. `_run_exits` receives `snapshot: ChainSnapshot |
        None` and, before this fix, never read `snapshot.source`,
        `snapshot.data_age_s` or `snapshot.age_is_measured` -- all three
        already in scope where every exit is decided. After Webull is armed
        the router can hand this stage `webull_chain` one cycle (seconds old,
        measured) and `cboe_delayed` the next (900s, assumed, on a fallback),
        and neither the log line nor the recorded order said which, so an
        operator reading a fired stop could not tell a real-time decision from
        one made on a 15-minute-old book.

        Returns `None` when no chain reached this cycle at all -- `_run_exits`
        still runs off remembered quotes and marks in that case, off no book
        whatsoever, and that is a fact worth the line staying silent about
        rather than inventing a source for. Otherwise the format is fixed and
        greppable: `"{source} {age_s:.0f}s {measured|assumed}"`.

        Reporting only, and it has to stay that way: nothing downstream reads
        this string, so a wrong or missing return value can degrade what an
        operator can tell from the log, never whether or at what price a stop
        fires.
        """
        if snapshot is None:
            return None
        basis = "measured" if snapshot.age_is_measured else "assumed"
        return f"{snapshot.source} {snapshot.data_age_s:.0f}s {basis}"

    # ------------------------------------------------------- the standing sell
    #
    # One venue-resident STOP_LOSS_LIMIT / SELL_TO_CLOSE / whole held quantity /
    # DAY per open position, and it is that position's **only** sell order at
    # the venue at any instant.
    #
    # Everything below is a no-op while the feature is off, while the bot is in
    # dry run, or against a broker that has no `protect` method -- which is
    # every broker except a real venue adapter. `SimulatedBroker`, the Strategy
    # Lab and every backtest are untouched by design: a protective order inside
    # the simulator would not survive this process dying, and must not pretend
    # to.
    #
    # Two rules run through all of it and neither is negotiable.
    #
    # **Unknown is never none.** An unreadable or skipped read yields
    # `ProtectionState.UNKNOWN`, which places, amends and cancels nothing. NONE
    # says "this position is naked", and the cure for naked is to place a sell
    # -- on top of the one already resting.
    #
    # **No halt, gate or budget may cancel a protective order.** They all gate
    # OPENING. A SELL_TO_CLOSE at the venue is the risk reduction they exist to
    # permit, and a halt that withdrew the standing sells would take the desk's
    # protection off at exactly the moment it decided things were going badly.
    # Nothing here is passed a cycle budget either, for the same reason
    # `EXIT_BUDGET_FLOOR_S` exists: an exit is never refused for want of time,
    # and this is the exit that outlives the process.
    def protection_readings(self) -> dict[str, Protection]:
        """This cycle's standing-sell readings, for the dashboard. Public.

        The **reader** is ``/api/protection``, through
        ``DashboardState.protection``; the **writer** is
        ``Application.run_once``, once a cycle, beside the other per-cycle
        publishes. Both halves are named here because this endpoint has already
        been the other kind of component: the field was declared with its shape
        and its reasoning, the panel rendered it, the page polled it -- and
        nothing anywhere assigned it, so every request took the "nothing has
        published" path for ever. ``test_the_protection_panel_reads_a_state_the_
        loop_writes`` fails the build rather than asking anyone to remember.

        A **copy**, because the loop writes this map on the next cycle while the
        server thread reads it, and handing out the live dictionary would let a
        request land mid-rebuild and see a book that never existed.

        An empty dict is not ``None``. Empty means this cycle published and had
        nothing to say -- the feature is off, the broker cannot hold a standing
        sell, or nothing is open -- and the panel renders every open position as
        UNKNOWN on it, which is the truth. ``None`` means nothing has published
        at all, and the two must stay distinguishable.

        Nothing survives a cycle: :meth:`_refresh_protection` rebuilds the map
        from scratch, so a reading here was established on the cycle it is
        served from and is aged against ``PROTECTION_READING_MAX_AGE_S`` on the
        way out regardless.
        """
        return dict(self.protection)

    def _protective_venue(self):
        """The broker, when it can hold a standing sell. Otherwise ``None``.

        Three conditions, and every one of them is a reason to do **nothing at
        all** rather than something cheaper.

        * The switch. Off in ``DEFAULTS`` and off until an operator turns it on,
          because no order of any type has ever been placed through this
          repository's venue adapter: that options accept STOP_LOSS_LIMIT, that
          a sell on an option can only be DAY, and that MARKET is unsupported
          are *documented and not measured*. See :data:`PROTECTIVE_ORDERS_KEY`.
        * ``dry_run``. A standing sell is an order at a venue, and dry run means
          no order of any kind. Not reading either: the question costs a round
          trip and its answer is known.
        * The four methods. Duck-typed on the precedent ``health`` sets
          (``base.py``): a broker that has them is on the far side of a socket;
          a broker that has none **is this process**, and is reachable exactly
          when the loop asking the question is running.

        All four are asked for rather than only ``protect``, which the
        specification names. A venue that could place a standing sell but not
        read or release one would be worse than one that can do neither: the
        release is what stops an exit resting beside it.
        """
        if self.dry_run:
            return None
        if not bool(self.config.get(PROTECTIVE_ORDERS_KEY, False)):
            return None
        broker = self.broker
        for name in ("protect", "reprice_protection", "release_protection",
                     "protection_state"):
            if not callable(getattr(broker, name, None)):
                return None
        return broker

    def _protective_id(self, broker, occ_symbol: str,
                       opened_at: dt.datetime | None) -> str | None:
        """The one id this position's standing sell is ever placed under.

        ``None`` when it cannot be computed, which happens for exactly one
        reason: the book has no timezone-aware ``opened_at`` for the position.
        The id digests that stamp's *spelling*, so a naive one read back as
        Eastern would give one position two identities and two standing sells;
        :func:`tbot.broker.base.protective_client_order_id` raises rather than
        guess, and a position that reaches here without a zone is one replayed
        off a ledger written before the column existed.

        Such a position is managed by this process's own exits alone. That is
        recorded out loud rather than silently tolerated -- see
        :meth:`_refresh_protection`.
        """
        if opened_at is None or opened_at.tzinfo is None:
            return None
        if opened_at.utcoffset() is None:
            return None
        try:
            return protective_client_order_id(
                getattr(broker, "venue", None) or VENUE_UNKNOWN,
                occ_symbol, opened_at)
        except ValueError:
            return None

    def _unread(self, coid: str | None, now: dt.datetime, broker) -> Protection:
        """The reading for a question that was not answered on this cycle.

        ``UNKNOWN`` with no numbers on it. A price published beside a state that
        was not read off a row is a number something downstream would ratchet
        against, on no evidence that the order it describes exists.
        """
        return Protection(client_order_id=coid or "",
                          state=ProtectionState.UNKNOWN,
                          venue=getattr(broker, "venue", None) or VENUE_UNKNOWN,
                          read_at=now)

    def _refresh_protection(self, now: dt.datetime, result: CycleResult, *,
                            reconciled: bool) -> None:
        """Rebuild :attr:`protection` from this cycle's reconcile. (a)

        ``reconciled`` is whether *this* cycle's ``reconcile`` actually
        returned. When it did not -- it raised, or the discovery floor skipped
        it -- the venue is not asked anything further and every held position
        reads UNKNOWN. A call that was not made is not an empty venue, and an
        empty venue here would be a position declared naked.

        Rebuilt rather than updated, so nothing survives a cycle in which it was
        not re-established. A stale WORKING would say a position is protected on
        evidence that has expired, which is the reading that lets an exit rest
        beside an order nobody confirmed is gone.

        **What it costs.** One venue read per open position per cycle, and
        ``max_concurrent_positions`` is 1, so on the live configuration that is
        one extra ``list_order_open`` on a cycle that already makes two. The
        adapter's ``protection_state`` takes the cycle's already-read open rows
        as an argument for the day the engine can supply them; ``reconcile``
        does not hand its rows back, so it cannot yet, and one read is spent
        rather than inventing a private path into the adapter. It is spent only
        on cycles that reconciled, which is the same budget gate discovery
        already runs behind.
        """
        broker = self._protective_venue()
        self.protection = {}
        if broker is None:
            return
        for pos in list(self.portfolio.open_positions):
            occ = pos.occ_symbol
            coid = self._protective_id(broker, pos.occ_symbol, pos.opened_at)
            if coid is None:
                self.protection[occ] = self._unread(None, now, broker)
                result.errors.append(
                    f"NO STANDING SELL for {occ}: the book carries no "
                    f"timezone-aware opening time for it, so the one id its "
                    f"protective order would be placed under cannot be "
                    f"computed. This position is closed by this process's own "
                    f"exits alone, and by nothing at all if this process stops.")
                continue
            if not reconciled:
                # Deliberately without asking. The venue was already found
                # unreachable, or was never asked, on this cycle.
                self.protection[occ] = self._unread(coid, now, broker)
                continue
            try:
                reading = broker.protection_state(occ, pos.opened_at)
            except Exception as exc:
                self.protection[occ] = self._unread(coid, now, broker)
                result.errors.append(
                    f"the standing sell for {occ} could not be read "
                    f"({type(exc).__name__}: {exc}); it reads UNKNOWN, which "
                    f"places, amends and cancels nothing")
                continue
            self.protection[occ] = reading
            if reading.is_protected:
                # How a restarted process re-adopts the order it left behind:
                # the id is a function of the position, so the new process
                # computes the same 32 characters and finds its own sell.
                self._protected_since[occ] = pos.opened_at

    def _read_protection(self, broker, pos, now: dt.datetime,
                         result: CycleResult) -> Protection:
        """Ask the venue about one position, here and now. Failure is UNKNOWN.

        For the position the cycle has just opened, and for no other. The map
        :meth:`_refresh_protection` builds is a fact about the book as it stood
        before the entry loop ran, so a position bought this cycle is simply not
        in it -- and :meth:`_protection_of` answers UNKNOWN for anything it does
        not hold, which is the right answer to an unasked question and the wrong
        one to ask a placement about. One position, one read, on the cycle that
        bought it.

        Never raises, and never anything but UNKNOWN when it could not ask: an
        unreadable venue is not an unprotected position.

        **What it costs, stated rather than buried.** One extra
        ``list_order_open`` on the cycle that opens a position, and only on that
        cycle: ``protect`` reads the open book itself, so the engine's read is a
        second one. It is spent because the alternative is the thing this method
        exists to stop -- handing the whole question to the adapter and placing
        on whatever it answers. ``max_concurrent_positions`` is 1 and entries
        are rare, so this is one additional round trip on the small minority of
        cycles that buy anything.
        """
        try:
            return broker.protection_state(pos.occ_symbol, pos.opened_at)
        except Exception as exc:
            result.errors.append(
                f"the standing sell for {pos.occ_symbol} could not be read "
                f"({type(exc).__name__}: {exc}); it reads UNKNOWN, which "
                f"places, amends and cancels nothing")
            return self._unread(
                self._protective_id(broker, pos.occ_symbol, pos.opened_at),
                now, broker)

    def _protection_of(self, broker, pos, now: dt.datetime) -> Protection:
        """This cycle's reading for one position. Absence reads UNKNOWN.

        Never NONE by default. A position missing from the map is a question
        that was not answered -- ``_run_exits`` can be driven directly by a test
        with no map at all -- and the answer to an unanswered question is the
        one that forbids placing a second sell, not the one that invites it.
        """
        known = self.protection.get(pos.occ_symbol)
        if known is not None:
            return known
        return self._unread(
            self._protective_id(broker, pos.occ_symbol, pos.opened_at),
            now, broker)

    def _protective_prices(self, pos, mark: float | None,
                           quote) -> tuple[float, float] | None:
        """The stop and the limit for one position's standing sell.

        **The stop, not the target.** A late take-profit is self-correcting --
        the position is still worth something and the next cycle sells it. A
        late stop is not, which is the whole asymmetry this feature is built on.

        The stop is the exit rules' own: ``-stop_fraction`` of the reference
        price, the same 50% ``should_exit`` cuts at, so the venue-resident order
        and the in-process rule are one policy expressed twice rather than two
        policies.

        The reference **ratchets and never falls**: ``max(entry, mark)``. A
        position that has doubled has its stop at break-even rather than at half
        of what was paid. Two things make that safe to compute from the current
        mark rather than from a high-water mark this process would have to
        remember:

        * the resting stop at the venue *is* the high-water mark, and it
          survives a restart, so a retrace produces a desired stop below what is
          resting and :meth:`_maintain_one` simply leaves it alone;
        * the adapter refuses a downward replace independently, so a bug here
          costs a refusal rather than a widened loss.

        It can only ever tighten. ``max(entry, mark) >= entry``, so the venue's
        stop is never looser than the rule this process would fire on. It can be
        *tighter*, which means the standing sell may close a position the
        in-process rules would still have held -- stated rather than hidden,
        and accepted, because not losing outranks making.

        ``None`` when there is no honest number: a non-finite or non-positive
        entry price, or a stop that lands below one tick. A stop of a cent is
        not a stop, and placing one would report a position protected while
        offering the contract away.

        **Which price the venue triggers this stop on is unverified.** Nothing
        in this repository has measured whether Webull fires an option stop on
        the last trade, the bid or the mid, and no order of any type has ever
        been placed through this adapter. The in-process rule measures its stop
        on ``sellable_mark`` -- the bid -- and a venue triggering on a last
        trade or a mid would fire slightly later than that. The difference is
        named here rather than assumed away, and it is the reason the standing
        sell is a floor under the in-process exits rather than a replacement for
        them.
        """
        rules = self.exit_rules or ExitRules()
        entry = pos.avg_cost
        if entry is None or not math.isfinite(entry) or entry <= 0:
            return None
        reference = float(entry)
        if mark is not None and math.isfinite(mark) and mark > reference:
            reference = float(mark)
        stop = reference * (1.0 - float(rules.stop_fraction))
        if not math.isfinite(stop) or stop < MIN_TICK:
            return None
        # A bound when nothing was measured, and the measurement only ever
        # widens it. See :data:`PROTECTIVE_LIMIT_SLIP_FRACTION`.
        slip = PROTECTIVE_LIMIT_SLIP_FRACTION * stop
        spread = getattr(quote, "spread", None) if quote is not None else None
        if spread is not None and math.isfinite(spread) and spread > slip:
            slip = float(spread)
        limit = max(MIN_TICK, stop - max(slip, MIN_TICK))
        return stop, limit

    def _arm_protection(self, order: PlacedOrder, now: dt.datetime,
                        result: CycleResult) -> None:
        """Put a standing sell on a lot the cycle has just bought. (b)

        Never raises. A protective order that could not be placed leaves the
        position exactly as it was before this feature existed -- managed by
        the in-process exits -- and taking the cycle down over it would turn one
        missing order into an outage.
        """
        broker = self._protective_venue()
        if broker is None or not order.fills:
            return
        for occ in sorted({f.occ_symbol for f in order.fills}):
            try:
                pos = self.portfolio.positions.get(occ)
                if pos is None or not pos.is_open or pos.quantity <= 0:
                    # A short leg is not protected by a SELL_TO_CLOSE, and
                    # ``risk.order`` refuses a naked short in the first place.
                    continue
                quote = next((leg.quote for leg in order.intent.legs
                              if leg.quote.occ_symbol == occ), None)
                self._place_protection(broker, pos, now, result, quote=quote,
                                       mark=None, standing=None)
            except Exception as exc:
                log.exception("the standing sell for %s could not be placed; "
                              "the position is managed by the in-process exits "
                              "alone", occ)
                result.errors.append(
                    f"NO STANDING SELL for {occ}: {type(exc).__name__}: {exc}")

    def _place_protection(self, broker, pos, now: dt.datetime,
                          result: CycleResult, *, quote, mark,
                          standing: Protection | None) -> None:
        """One placement, and a sentence when there is not one.

        The quantity is the **whole held position**, read off the book rather
        than off the intent: a partial fill makes "what was asked for" and "what
        arrived" two different numbers, and a protective order sized on the
        first would sell contracts the account does not own.

        **Nothing is placed without consulting something first**, and that is
        what this method was sent back for. Both callers used to arrive here and
        hand the question straight to the adapter, which matched the venue's
        open orders on the client order id -- a *spelling*. The adapter now asks
        ``resting_sell_on`` underneath that, which is the right place for the
        last line of defence and the wrong place for the only one: its own
        docstring names its false negative, a row carrying the contract under a
        field name it does not read, and no order of any type has ever been
        placed through this adapter, so the row a resting STOP_LOSS_LIMIT
        produces has never been seen.

        So two questions are asked here, in this order, and either one refuses:

        1. **One contract, one identity.** ``_protected_since`` is this
           process's own record of which position it has a sell resting for.
           ``protective_client_order_id`` digests ``opened_at``, and
           ``Portfolio.apply_fill`` *resets* ``opened_at`` when a flat contract
           is bought again -- so one contract acquires a second identity by the
           ordinary route, the venue read under the new id answers NONE, and
           NONE is the state that licenses placing. The old order is still
           resting. :meth:`_maintain_protection` releases that identity first;
           until it confirms, nothing new goes on this contract.
        2. **The venue's own answer, for this position, on this cycle.**
           ``standing`` is the reading the caller already holds --
           :meth:`_maintain_one` has this cycle's, and passes it rather than
           spending a second round trip. ``None`` means the caller has no
           reading, which is the arming path: the map was built before this
           position existed, so a missing entry there reads UNKNOWN and would
           refuse for ever. That path reads the venue for this one position
           instead, and a read that fails is UNKNOWN and places nothing.
        """
        occ = pos.occ_symbol
        if occ in self._exit_outcome_unknown:
            # An exit on this contract raised at submit this cycle -- or an
            # earlier one still not resolved -- and its outcome is not known.
            # It may have FILLED without this process learning of it yet.
            # `_maintain_protection` runs after the exit stage every cycle
            # (see :meth:`tick`), and the release this process's own exit
            # already performed before submitting means `standing.may_place`
            # can read True here on the very same cycle the submit raised:
            # the venue positively shows nothing resting, because the old
            # stop is gone and the new sell -- if it went through -- does
            # not rest either. Placing a fresh STOP_LOSS_LIMIT SELL_TO_CLOSE
            # on the strength of that alone rests a sell on a lot the venue
            # may have already sold (BLIND-RUN-REST2, survivor 99). Left
            # unprotected for the cycle instead: recoverable, and the
            # in-process exits still watch the position; a naked short is
            # neither. Lifts the moment reconcile settles the order and
            # `_exit_outcome_unknown` drops the contract.
            result.errors.append(
                f"NO STANDING SELL for {occ}: an earlier exit on this "
                f"contract raised at submit and its outcome is unknown; no "
                f"standing sell is placed beside one that may still be live")
            return
        if pos.quantity <= 0:
            # A SELL_TO_CLOSE against a lot this book is short is a second
            # short. `_arm_protection` always skipped this; `_maintain_one`
            # did not, and asked the venue for a sell of abs(-1) on a replayed
            # over-sell (BLIND-RUN-A 2026-09-22, survivor 2). The exit stage
            # names the BOOK SHORT every cycle it stands.
            result.errors.append(
                f"NO STANDING SELL for {occ}: the book holds {pos.quantity}, "
                f"and this bot only sells to close.")
            return
        if self._venue_refusal(occ) is not None:
            # **The third submit path, and it had no venue check.** Entries and
            # exits refuse before `submit` when the lot is held somewhere this
            # broker is not; `protect` did not, so in the same cycle the
            # interlock said "no order for this contract is submitted" a
            # STOP_LOSS_LIMIT sell was placed at a venue that does not hold
            # the lot (BLIND-RUN-A 2026-09-22, survivor 5). The VENUE MISMATCH
            # line itself is already in this cycle's record.
            result.errors.append(
                f"NO STANDING SELL for {occ}: the lot is held at "
                f"{pos.venue or VENUE_UNKNOWN} and this process is wired to "
                f"{getattr(broker, 'venue', None) or VENUE_UNKNOWN}; a "
                f"standing sell goes only to the venue that holds the lot.")
            return
        coid = self._protective_id(broker, pos.occ_symbol, pos.opened_at)
        if coid is None:
            return
        held_under = self._protected_since.get(occ)
        if held_under is not None and held_under != pos.opened_at:
            result.errors.append(
                f"NO STANDING SELL for {occ}: this process has a sell resting "
                f"at the venue under the identity this contract had at "
                f"{held_under.isoformat()}, and the position it holds now "
                f"opened at {pos.opened_at.isoformat()}. One contract has one "
                f"identity: the old order is asked to cancel every cycle until "
                f"the venue confirms it, and nothing new is placed until then, "
                f"because two sells on one lot is a short of an option the "
                f"account does not own.")
            return
        if standing is None:
            standing = self._read_protection(broker, pos, now, result)
        if not standing.may_place:
            # WORKING, FILLED or UNKNOWN. None of the three licenses a
            # placement, and only the venue's positive "I am holding nothing"
            # does. ``_maintain_one`` handles the three on a held position; the
            # arming path can only report them.
            if standing.state is ProtectionState.WORKING:
                self._protected_since.setdefault(occ, pos.opened_at)
            result.errors.append(
                f"NO STANDING SELL placed for {occ}: the venue says the "
                f"standing sell under {standing.client_order_id or 'no id'} is "
                f"{standing.state}, which is not the positive 'nothing is "
                f"resting' that licenses placing one.")
            return
        prices = self._protective_prices(pos, mark, quote)
        if prices is None:
            result.errors.append(
                f"NO STANDING SELL for {occ}: no honest stop can be computed "
                f"for it (average cost {pos.avg_cost!r}); nothing is placed "
                f"rather than a price being invented")
            return
        stop, limit = prices
        # The last line before a standing sell is placed (OPS-D1). Placing one is
        # an order priced off this cycle's book, and the venue reads above can
        # be where a host falls asleep: the stage-boundary check was made before
        # them. Nothing is sent, and the cycle's record already says why
        # (`_clear_to_send` writes it, once); the next cycle, on a fresh clock
        # and a reconcile, finds the lot unprotected and places it.
        if self._clear_to_send(now) is not None:
            return
        reading = broker.protect(occ, abs(pos.quantity), pos.opened_at,
                                 stop, limit)
        self.protection[occ] = reading
        if reading.is_protected:
            self._protected_since[occ] = pos.opened_at
            log.warning("a standing sell is resting at %s for %s: %d contract(s), "
                        "stop %.2f, limit %.2f, DAY. It closes this position "
                        "whether or not this process is running, until the "
                        "close.", reading.venue, occ, abs(pos.quantity), stop,
                        limit)
            return
        if reading.state is ProtectionState.FILLED:
            # Not a failure and not a placement: the venue is saying this
            # position's protection has already executed.
            self._protected_since.pop(occ, None)
            return
        result.errors.append(
            f"NO STANDING SELL for {occ}: the venue answered {reading.state} "
            f"to a placement under {reading.client_order_id or 'no id'}. The "
            f"position is closed by this process's own exits alone, and by "
            f"nothing at all if this process stops.")

    def _maintain_protection(self, now: dt.datetime, marks: dict[str, float],
                             snapshot: ChainSnapshot | None,
                             result: CycleResult) -> None:
        """Keep exactly one standing sell on every open lot, and none on any
        other. (c) and (e)

        Runs **after** the exits, never before. See the call site in
        :meth:`tick`.

        Two passes, in this order:

        1. **Release what no longer has a position of its own.** A protection
           whose position has left the book is a sell on a lot nobody holds -- a
           naked short waiting to fill. The position can leave by a route the
           exit interlock never sees: a fill discovered at the venue, a close
           somebody made by hand, the standing sell itself executing.

           And a protection whose *identity* no longer matches the position on
           the book is the same thing wearing a disguise.
           ``protective_client_order_id`` digests ``opened_at``, which
           ``Portfolio.apply_fill`` resets when a flat contract is bought again
           -- so a contract closed and re-bought is a held position whose sell
           is resting under the identity before it, addressable only by that old
           stamp. Skipping it because the contract is open again would leave
           that order at the venue with nothing ever asking about it, and leave
           the new position permanently unprotectable behind the refusal in
           :meth:`_place_protection`. It is released here, under the stamp it
           was placed with, and the contract can be armed again on the first
           cycle the venue confirms.
        2. **Arm or ratchet.** A position the venue positively reports nothing
           resting against gets one placed; a position with one resting has its
           stop raised if the rules now want it higher, and is otherwise left
           exactly alone.

        Per position rather than per stage, like the exit loop above it: one
        position whose contract cannot be read must not take the other
        positions' protection down with it.
        """
        broker = self._protective_venue()
        if broker is None:
            return
        open_by_occ = {p.occ_symbol: p for p in self.portfolio.open_positions}

        for occ, opened_at in sorted(self._protected_since.items()):
            held = open_by_occ.get(occ)
            if held is not None and held.opened_at == opened_at:
                continue
            # The two cases differ in what the sell is resting *on*, and an
            # operator who cannot tell them apart cannot tell whether a position
            # is unprotected or a phantom short is waiting to fill.
            whose = ("A SELL IS RESTING ON A LOT NOBODY HOLDS"
                     if held is None else
                     f"A SELL IS RESTING ON {occ} UNDER THE IDENTITY IT HAD AT "
                     f"{opened_at.isoformat()}, AND THE POSITION HELD NOW "
                     f"OPENED AT {held.opened_at.isoformat()}")
            # A cancel is a send (OPS-D1): one on a clock that cannot be trusted
            # is not made, and neither is any later one this pass. The identity
            # stays in `_protected_since`, so the next cycle asks again.
            if self._clear_to_send(now) is not None:
                break
            try:
                reading = broker.release_protection(occ, opened_at)
            except Exception as exc:
                if held is None:
                    self.protection[occ] = self._unread(
                        self._protective_id(broker, occ, opened_at), now,
                        broker)
                result.errors.append(
                    f"{whose}: the standing sell for {occ} could not be "
                    f"withdrawn ({type(exc).__name__}: {exc}); it is asked "
                    f"again next cycle, and the venue expires it at the close "
                    f"either way")
                continue
            if held is None and reading.state in (ProtectionState.WORKING,
                                                  ProtectionState.UNKNOWN):
                # Published, because an order still resting on a lot nobody
                # holds is the one row ``/api/protection`` exists to show, and a
                # cycle that wrote it only into the error list would leave the
                # panel showing nothing at all.
                #
                # Two bounds, and both matter. Only WORKING and UNKNOWN: a
                # confirmed release answers NONE or TERMINAL, and writing that
                # would leave a reading for a contract this cycle established
                # nothing is standing on, which is how the map starts
                # accumulating rather than being rebuilt. And only when the
                # contract is **not held**: this reading is about the identity
                # the position *used* to have, and filing it under the contract
                # would tell :meth:`_maintain_one` that the position it holds
                # now is protected by an order it cannot address.
                self.protection[occ] = reading
            if reading.may_place:
                # NONE or TERMINAL: the venue has positively said it is holding
                # nothing under this id. The only answer that retires it.
                self._protected_since.pop(occ, None)
                continue
            if reading.state is ProtectionState.FILLED:
                # The sell executed. Whatever it was resting on, it is finished
                # and there is nothing left to cancel; the fill reaches the book
                # through ``reconcile``.
                self._protected_since.pop(occ, None)
                result.errors.append(
                    f"the standing sell for {occ} has FILLED at the venue "
                    f"rather than cancelling; the contract has been sold and "
                    f"this book learns of it through reconcile.")
                continue
            # WORKING, or UNKNOWN. **Kept either way**, and UNKNOWN is the one
            # that used to be dropped: `is_protected` is True for WORKING alone,
            # so a cancel the venue did not answer retired the record and left
            # a sell that may be resting on a lot with nothing ever asking about
            # it again. `may_place` and `is_protected` are deliberately not each
            # other's negation, and this is one of the places that matters.
            result.errors.append(
                f"{whose}: the venue answered {reading.state} to the cancel of "
                f"the standing sell for {occ}. It is asked again next cycle; if "
                f"it fills it is a short of an option the account no longer "
                f"owns.")

        if not open_by_occ:
            return
        quotes = self._held_quote_map(snapshot, now)
        for occ, pos in sorted(open_by_occ.items()):
            try:
                self._maintain_one(broker, pos, now, result,
                                   mark=marks.get(occ), quote=quotes.get(occ))
            except Exception as exc:
                log.exception("the standing sell for %s could not be "
                              "maintained; other positions continue", occ)
                result.errors.append(
                    f"the standing sell for {occ} could not be maintained: "
                    f"{type(exc).__name__}: {exc}")

    def _maintain_one(self, broker, pos, now: dt.datetime, result: CycleResult,
                      *, mark: float | None, quote) -> None:
        """Place, ratchet, or -- most of the time -- do nothing."""
        occ = pos.occ_symbol
        standing = self._protection_of(broker, pos, now)

        if standing.state is ProtectionState.FILLED:
            self._protected_since.pop(occ, None)
            result.errors.append(
                f"the standing sell for {occ} has FILLED at the venue: the "
                f"position is closed or closing and this book does not know it "
                f"yet. Nothing further is placed under that id, and the fill "
                f"reaches the book through reconcile.")
            return
        if standing.state is ProtectionState.UNKNOWN:
            result.errors.append(
                f"the standing sell for {occ} reads UNKNOWN this cycle, so "
                f"nothing is placed, amended or cancelled. Whether this "
                f"position is protected at the venue is not known right now.")
            return

        if standing.may_place:
            # NONE or TERMINAL: the venue has positively said nothing is
            # resting under this id. This is also the ordinary path on the
            # first cycle of a new session -- the order is DAY, so the venue
            # cancelled it at yesterday's close and it has to be replaced.
            #
            # This cycle's reading is handed on rather than a second one being
            # asked for: it was taken in the same breath as ``reconcile``, and
            # one venue read per open position per cycle is the whole cost this
            # feature was costed at.
            self._place_protection(broker, pos, now, result, quote=quote,
                                   mark=mark, standing=standing)
            return

        # WORKING. Includes a partial fill, which is why nothing below resizes.
        self._protected_since.setdefault(occ, pos.opened_at)
        held = abs(pos.quantity)
        if standing.quantity is not None and standing.quantity != held:
            result.errors.append(
                f"the standing sell for {occ} covers {standing.quantity} "
                f"contract(s) against {held} held. It is left alone: a replace "
                f"carries the resting size and cancelling to re-place would "
                f"leave the position naked in between, which is the failure "
                f"this order exists to remove.")
            # Left alone in full, not only in its quantity. Falling through to
            # the ratchet below would amend the stop on an order this process
            # has just said it does not understand the size of -- a decision
            # about an order whose shape is unverified, on the strength of a
            # mark for a quantity that may not be what is actually resting.
            # (BLIND-RUN-DEFERRED, engine-3#9.)
            return
        prices = self._protective_prices(pos, mark, quote)
        if prices is None:
            return
        stop, limit = prices
        if standing.stop_price is None:
            # The one downward walk no gate below this can catch: the adapter's
            # own guard is `stop_price is not None and stop < stop_price`, which
            # is False on an unreadable number. Widening a stop is a decision to
            # risk more and nothing here is entitled to make it, so the order
            # stays exactly where it is -- which is the right thing to lose.
            result.errors.append(
                f"the venue publishes no resting stop for the standing sell on "
                f"{occ}, so it is not repriced: a replace computed against an "
                f"unreadable stop could walk it down without anything noticing.")
            return
        if stop <= standing.stop_price + MIN_TICK / 2.0:
            # Already at or above where the rules want it. A replace that
            # changes nothing is a round trip and a chance for the order to come
            # back rejected rather than amended.
            return
        if self._venue_refusal(occ) is not None:
            # Amending a sell is sending one. Same gate as `_place_protection`,
            # and the order is left exactly where it rests.
            result.errors.append(
                f"the standing sell for {occ} is not repriced: the lot is held "
                f"at {pos.venue or VENUE_UNKNOWN} and this process is wired to "
                f"{getattr(broker, 'venue', None) or VENUE_UNKNOWN}.")
            return
        # Amending a sell is sending one, on a stop computed from this cycle's
        # mark (OPS-D1). A sleep after the stage boundary -- in the held-quote
        # fallback just above, say -- must not become a replace priced from a
        # book that is no longer true. The order stays where it rests.
        if self._clear_to_send(now) is not None:
            return
        reading = broker.reprice_protection(occ, pos.opened_at, stop, limit)
        self.protection[occ] = reading
        if reading.is_protected:
            log.warning("the standing sell for %s ratcheted from a stop of "
                        "%.2f to %.2f", occ, standing.stop_price, stop)
            return
        result.errors.append(
            f"the standing sell for {occ} did not ratchet: the venue answered "
            f"{reading.state}. The stop stays where it was.")

    def _release_before_exit(self, pos, now: dt.datetime) -> str | None:
        """Take the standing sell off the lot before this process sells it. (d)

        ``None`` means the exit may go ahead. A sentence means it may not, and
        the sentence is what ``_log_exit`` records.

        The only answer that releases the exit is the venue positively saying
        nothing is resting under this position's id. ``UNKNOWN`` does not, and
        neither does a cancel that was sent and not confirmed: an unconfirmed
        cancel leaves a sell that can still fill beside our own, and two sells
        against one long contract is a naked short the moment the first fills.

        Refusing to submit an exit is the dangerous direction in every other
        part of this engine, and it is bounded here. It happens only while this
        feature is armed, only for a position that has a protective order the
        venue will not withdraw -- so the position is not unmanaged, it is
        managed by the very order that is in the way -- and only for one cycle
        at a time. A run of them is a finding: see
        :attr:`_deferred_exit_cycles`.

        **The worst case is stated rather than hidden.** ``SESSION_END`` comes
        through this gate like every other reason, so a venue that will not
        confirm the cancel through the flatten window carries the position
        overnight, and the standing sell is a DAY order the venue then expires
        at the close. That is a real cost and it is the lesser one: an option
        held long has its premium as its worst case, while two sells against one
        long contract is a *short* option -- unbounded, at a venue, discovered
        the next morning. Not losing outranks making.

        **Every identity, not only this position's.** The map this reads is
        keyed by the id computed from the position's *current* ``opened_at``,
        and ``Portfolio.apply_fill`` resets that stamp when a flat contract is
        bought again. A contract closed, left with a sell the venue would not
        cancel, and bought back therefore reads NONE under its new id while the
        old order is still resting -- and NONE is the answer that lets the exit
        go ahead. That is the interlock defeated by a stamp.
        ``_protected_since`` is what this process actually knows, so any
        identity recorded there is withdrawn first, under the stamp it was
        placed with, and the exit waits if the venue will not let go of it.
        """
        # Before anything is cancelled or sent for this exit (OPS-D1). The
        # release below is itself a cancel priced off this cycle's book, and an
        # exit that is going to be refused at the send must not first take the
        # standing sell off the lot. The sentence comes back as the exit's
        # outcome, exactly as the interlock's own refusals do, so it needs no
        # new path through `_run_exits` and leaves `_exit_outcome_unknown`
        # alone: nothing was sent, so no outcome is unknown.
        stale = self._clear_to_send(now)
        if stale is not None:
            getattr(self, "_guard_refused", set()).add(pos.occ_symbol)
            return stale
        broker = self._protective_venue()
        if broker is None:
            return self._orphaned_sell_on_the_lot(pos.occ_symbol)
        occ = pos.occ_symbol
        recorded = self._protected_since.get(occ)
        if recorded is not None and recorded != pos.opened_at:
            # Not published into the map: this reading is about the identity the
            # contract *used* to have, and filing it under the contract would
            # tell the rest of the cycle that the position held now is protected
            # by an order nothing can address.
            blocked = self._withdraw(broker, occ, recorded, publish=False,
                                     now=now)
            if blocked is not None:
                return blocked
        standing = self._protection_of(broker, pos, now)
        if not standing.client_order_id:
            # No protective identity could be computed for this position, so
            # this process has never placed a standing sell against it and
            # cannot address one. Blocking the exit here would strand a
            # position that is both unprotected *and* unsellable, which is
            # strictly worse than every case this interlock exists for.
            # `_refresh_protection` has already said so in the cycle record.
            return None
        if standing.may_place:
            # NONE or TERMINAL under THIS identity -- which is not the same as
            # nothing resting on the lot, and the difference is a naked short.
            #
            # `protective_client_order_id` digests `opened_at`, and
            # `Portfolio.apply_fill` RESETS `opened_at` when a flat contract is
            # bought again, so one contract acquires a second identity by the
            # ordinary route. A restart loses `_protected_since` altogether.
            # Either way this reads NONE under the current id while a sell
            # placed under the previous one is still working, and waving the
            # exit through here puts our SELL_TO_CLOSE beside it. Both live on
            # a one-lot: the first fills, `Portfolio.apply_fill` refuses the
            # second, and the venue and the book diverge permanently.
            #
            # `protect()` already refuses on this question. The exit has to ask
            # it too, with the same asymmetry -- a false positive delays one
            # exit by a cycle and says why; a false negative is the short.
            return self._nothing_else_rests(broker, occ)
        blocked = self._withdraw(broker, occ, pos.opened_at, publish=True,
                                 now=now)
        # And even when OUR identity is confirmed gone, ask the lot itself.
        # Reaching here means the cancel was sent and confirmed *for this id*;
        # a sell under any other id is untouched by it, and `_withdraw` re-reads
        # under the same id that could not see it in the first place.
        return blocked if blocked is not None else self._nothing_else_rests(
            broker, occ)

    def _orphaned_sell_on_the_lot(self, occ: str) -> str | None:
        """With the standing sell switched off: is a sell still resting here?

        ``_release_before_exit`` used to return ``None`` the moment
        ``_protective_venue()`` did, which is every cycle the switch is off. But
        the switch is a *process* setting and a protective sell is a DAY order
        at the venue: turn the feature off and restart mid-session, and the stop
        the armed process placed is still resting while this one sends its
        SELL_TO_CLOSE beside it. One fills; the other is a naked short. With
        the switch off ``_maintain_protection`` returns early too, so nothing
        in this process would ever release it.

        So the lot is asked the crude question -- any sell, by any id -- and
        the exit waits **only on a positive answer**. That is deliberately
        looser than the armed path, which also waits on an unreadable book:
        with the switch off this process places no standing sell, the orphan is
        the rare case, and holding every exit on a failed open-order read would
        strand exits on a desk that has never used the feature. A read that
        fails is logged and the exit goes, which is what it did before.

        ``None`` in dry run (no exit is sent, so nothing is asked) and for a
        broker with no such read (the simulator: nothing it placed can outlive
        this process). One ``list_order_open`` round trip per exit attempt at
        Webull, which is the cost of the question.
        """
        if self.dry_run:
            return None
        if occ in self._exit_outcome_unknown:
            # The gate straight after this one asks the same question of the
            # same lot, more strictly (an unreadable book waits there), and
            # names the right suspect: our own lost exit, not an orphaned stop.
            return None
        ask = getattr(self.broker, "resting_sell_on_contract", None)
        if not callable(ask):
            return None
        try:
            resting = ask(occ)
        except Exception as exc:
            log.warning("the venue could not say whether a sell rests on %s "
                        "(%s); standing sells are switched off, so the exit "
                        "goes ahead", occ, type(exc).__name__)
            return None
        if resting is True:
            return (f"a sell is already resting on {occ} at the venue -- most "
                    f"likely a standing sell left by a process that had "
                    f"{PROTECTIVE_ORDERS_KEY} on -- and with it off this "
                    f"process will not withdraw it; the exit waits rather than "
                    f"put a second sell on the lot. Cancel it at the venue, or "
                    f"turn {PROTECTIVE_ORDERS_KEY} back on so it is released")
        if resting is None:
            log.warning("the venue's open orders could not be read for %s; "
                        "standing sells are switched off, so the exit goes "
                        "ahead", occ)
        return None

    def _nothing_else_rests(self, broker, occ: str) -> str | None:
        """``None`` when the lot is clear. A sentence when it is not, or unknown.

        The cruder question, asked of the contract rather than of an identity.
        Every id-keyed reading above answers about ONE client order id -- the
        one digested from this position's ``opened_at`` -- so a sell resting
        under any other id reads as nothing at all, and NONE is the answer that
        releases the exit.

        Two ordinary routes produce a second identity on one contract:
        ``Portfolio.apply_fill`` resets ``opened_at`` when a flat contract is
        bought back, and a restart loses ``_protected_since`` entirely. After a
        restart there is no record to withdraw, so this is the only thing
        standing between an exit and a second live sell on a one-lot -- which
        ``Portfolio.apply_fill`` refuses to book, leaving the venue and this
        book permanently and silently disagreed.

        ``protect()`` has always refused on this question. The exit asks it with
        the same asymmetry: a false positive delays one exit by a cycle and says
        why; a false negative is a naked short.
        """
        resting = self._resting_on_contract(broker, occ)
        if resting is None:
            return (f"the venue's open orders could not be read, so it is not "
                    f"known whether a standing sell is resting on {occ}; the "
                    f"exit waits rather than risk a second sell")
        if resting:
            return (f"a sell this process cannot address is resting on {occ} "
                    f"-- most likely placed under an identity this position no "
                    f"longer has; the exit waits rather than put a second sell "
                    f"on the lot")
        return None

    def _lost_order_on(self, intent: OrderIntent,
                       key: str | None = None) -> str | None:
        """Why this entry may not go out beside a lost order, or ``None``.

        ``WebullBroker.submit`` raises "was sent and its outcome is unknown"
        when the place reached the venue and every poll and the cancel failed.
        The adapter refuses to place **that decision** again, and a decision is
        its client order id -- a digest of a key carrying the limit. The next
        cycle's re-proposal of the same contract one cent higher was a new id,
        so it went out: measured against the real adapter, limits 1.01 and 1.02
        both placed, two DAY BUYs resting on one contract. The book holds
        neither, so R2, R15 and R16 sized the second as though the first did
        not exist, and both can fill (BLIND-RUN-BCD-CRITM, survivor 0). The
        exit path had its twin closed as ``_exit_outcome_unknown``; the entry
        path had no contract-level question at all.

        So an entry leg whose contract **and side** match a leg of an order the
        adapter still holds in its unsettled register is not sent. Side, because
        a BUY beside a possibly-live SELL is not a duplicate and the exit path
        already answers for lost sells. The hold lasts exactly as long as the
        register holds the order: the reconcile that opens every cycle settles
        it off the venue's own row, and if the lost order filled, those fills
        are booked by ``_book_discovered`` before this is asked -- so the caps
        see them.

        **Writer:** ``WebullBroker._remember_unsettled``, from ``submit`` on
        this stage and the exit stage; emptied by ``reconcile`` every cycle.
        **Reader:** this, per candidate, into ``result.errors``, which
        ``App._record_refusals`` writes to the rejection table beside the
        cooling-off and venue-refusal lines. **Across a restart:** the register is
        memory and is lost; a lost order that filled reaches the book through
        ``reconcile`` as a discovered one, and one still *working* after a
        restart is not covered here, stated rather than implied. **Venue:** the
        question is asked of ``self.broker``, the one adapter this entry would
        be submitted to. A broker with no register -- the simulator -- is this
        process, loses nothing, and holds nothing back.

        **Except the lost decision itself.** ``key`` is this candidate's
        idempotency key. When the adapter says ``submit`` of that key can only
        re-read the lost order (``rereads_rather_than_places``: its client
        order id is the one in the register), it is let through. That retry
        places nothing -- the adapter reads the order by id, books a fill it
        finds, cancels it if it is still working, or raises -- and it is the
        engine's only road into that read. Reconcile's history read is the
        first page only, is skipped on a short budget and can fail, so holding
        this retry too left a filled lost order out of the book (0 against 1)
        and a working one uncancelled, measured over the scripted venue
        (CRITM-1 review). Every *other* key on the leg is still held.

        Never raises. A register that cannot be read holds the entry: an entry
        is optional, and unknown is not "nothing lost".
        """
        ask = getattr(self.broker, "unsettled_legs", None)
        if ask is None:
            return None
        try:
            rereads = getattr(self.broker, "rereads_rather_than_places", None)
            if key is not None and rereads is not None and rereads(key):
                return None
            lost = ask()
            for leg in intent.legs:
                occ = leg.quote.occ_symbol.replace(" ", "").upper()
                if (occ, leg.side) in lost:
                    return (f"no entry in {leg.quote.occ_symbol}: an earlier "
                            f"{leg.side.value.upper()} on this contract was "
                            f"sent and its outcome is unknown, and the venue "
                            f"has not yet settled it; no second order is sent "
                            f"beside one that may still be live. It lifts on "
                            f"the reconcile that reads the venue's answer")
        except Exception as exc:
            log.exception("the adapter's register of lost orders could not be "
                          "read")
            first = ", ".join(str(getattr(getattr(leg, "quote", None),
                                          "occ_symbol", "?"))
                              for leg in (getattr(intent, "legs", None) or []))
            return (f"no entry in {first or '?'}: the adapter's register of orders "
                    f"whose outcome is unknown could not be read "
                    f"({type(exc).__name__}: {exc}); nothing is sent beside "
                    f"an order that may still be live")
        return None

    @staticmethod
    def _resting_on_contract(broker, occ: str) -> bool | None:
        """Ask the venue the cruder question, or ``None`` if it cannot answer.

        Duck-typed like the rest of the protective surface: a broker with no
        such method **is this process**, and a simulated order cannot outlive
        it, so there is nothing to collide with and the exit proceeds.
        """
        ask = getattr(broker, "resting_sell_on_contract", None)
        if ask is None:
            return False
        try:
            return ask(occ)
        except Exception:
            log.exception("the venue could not be asked what rests on %s; the "
                          "exit waits rather than risk a second sell", occ)
            return None

    @staticmethod
    def _sell_leg_unresolved(broker, occ: str) -> bool:
        """True while the adapter's own lost-order register still names this
        contract's SELL, whatever :meth:`_resting_on_contract` answers about
        orders resting right now.

        The two questions are not the same. "Nothing is resting" is true both
        of a lost exit the venue never received and of one that FILLED --
        an executed sell does not rest either -- and the gate above used to
        treat both as safe to retry, sending a second SELL_TO_CLOSE for a lot
        already sold (BLIND-RUN-REST2, survivor 98). This asks the register
        that already answers the identical question for entries
        (:meth:`_lost_order_on` reads it as ``unsettled_legs``), about the
        SELL side of the same contract. It is read from memory, never calls
        the venue, and shrinks only when this cycle's ``reconcile`` -- which
        runs before the exit stage every cycle, see :meth:`tick` -- has
        settled the order and booked whatever it filled.

        ``False`` for a broker with no such register: the simulator is this
        process, so nothing it placed can outlive a raise, and there is
        nothing to collide with. A register that cannot be read is treated as
        still unresolved -- unknown is not "safe" -- and logged rather than
        raised.
        """
        ask = getattr(broker, "unsettled_legs", None)
        if ask is None:
            return False
        try:
            return (occ, Side.SELL) in ask()
        except Exception:
            log.exception("the adapter's register of unresolved decisions "
                          "could not be read while asking about %s; treated "
                          "as still unresolved", occ)
            return True

    def _withdraw(self, broker, occ: str, opened_at: dt.datetime, *,
                  publish: bool, now: dt.datetime | None = None) -> str | None:
        """Cancel one identity's standing sell. ``None`` once it is gone.

        A sentence otherwise, and the sentence is the exit's reason for waiting.
        Only ``may_place`` -- the venue positively saying it holds nothing --
        counts as gone: an unconfirmed cancel leaves a sell that can still fill
        beside ours, and ``UNKNOWN`` is not a "no".

        ``now`` is the clock of the exit stage that asked (OPS-D1): the cancel
        is refused, with the clock guard's own sentence as the reason the exit
        waits, when that clock cannot be trusted. Nothing is cancelled for an
        exit that is going to be refused at the send.
        """
        stale = self._clear_to_send(now)
        if stale is not None:
            # The exit stage counts this as an exit held by a standing sell that
            # would not come off; it was held by the clock. Named for
            # `_forgive_refused_exits`, as the pre-interlock refusal is.
            getattr(self, "_guard_refused", set()).add(occ)
            return stale
        try:
            released = broker.release_protection(occ, opened_at)
        except Exception as exc:
            return (f"the standing sell could not be withdrawn "
                    f"({type(exc).__name__}: {exc}); no exit is submitted this "
                    f"cycle, because a sell beside one that may still be "
                    f"resting is a naked short after the first fills")
        if publish:
            self.protection[occ] = released
        if released.state is ProtectionState.FILLED:
            self._forget_identity(occ, opened_at)
            return ("the standing sell has already FILLED; the position is "
                    "closing at the venue and a second sell would be short an "
                    "option the account no longer owns")
        if released.may_place:
            self._forget_identity(occ, opened_at)
            return None
        return (f"the standing sell is still resting at the venue "
                f"({released.state}); the exit waits a cycle rather than "
                f"joining it")

    def _forget_identity(self, occ: str, opened_at: dt.datetime) -> None:
        """Retire the record for one identity, and only for that one.

        A contract can have a sell recorded under a stamp that is no longer the
        position's, and clearing the entry blind would drop a record of an order
        still resting at the venue on the strength of an answer about a
        different one.
        """
        if self._protected_since.get(occ) == opened_at:
            self._protected_since.pop(occ, None)

    # ----------------------------------------------------------------- utils
    def _kill_switch(self, day, marks) -> tuple[bool, str]:
        """Halt for the day once realised losses cross the configured share.

        Realised only, and deliberately. An unrealised drawdown on an open
        option position is normal and reverses routinely; halting on it would
        stop the bot at the worst moment of every ordinary trade. What cannot
        reverse is money already closed out, and friction already paid.

        Never raises: a kill switch that could itself fail the cycle would be a
        new way to stop trading rather than a control on it.
        """
        try:
            fraction = float(self.config.get("kill_switch_daily_loss_fraction", 0.05))
            # Float equity, not equity. A day's loss has to be measured against
            # the money that was at risk that day, and swept profit is not:
            # counting it would make the same dollar loss read as a smaller
            # fraction every time the reserve grew, so the switch would loosen
            # exactly as the account accumulated profit it is forbidden to
            # trade. At a $500 float with a $1,000 reserve the daily brake would
            # be sized off $1,500 the bot may never touch.
            #
            # The lower of marked and at-cost, never marked alone. The realised
            # loss this switch measures does not move with a mark, but this
            # denominator did: an open leg marked up past its cost inflates
            # `float_equity(marks)`, so the same realised loss divides down to
            # a smaller fraction the moment an unrelated position is having a
            # good day -- and past the halt at $500/-$150/30%, a mark of $2.51
            # on a $1.00 leg released the switch outright with the loss
            # unchanged (BLIND-RUN-DEFERRED, test-integrity#0). An unrealised
            # *loss* still has to tighten the switch immediately, which is
            # `float_equity`'s own conservative direction and the `min` keeps
            # it: only a gain is blocked from loosening the brake.
            equity = min(self.portfolio.float_equity(marks),
                        self.portfolio.float_equity({}))
            lost = self.portfolio.day_loss_fraction(day, equity=equity)
            past = lost >= fraction > 0
            reading = (f"kill switch: {lost:.1%} of equity lost today, "
                       f"limit {fraction:.1%}")
            if paper_loss_halts_off(self.config):
                # PAPER-LOSS-HALTS-OFF: the reading is taken and said in the log, and nothing
                # halts: not "killed" for the ladder (L2_DEFENSIVE), not a cycle error (which
                # `record_rejection` would turn into a refusal row).
                self._note_off_reading("kill_switch", past, reading)
                return False, ""
            if past:
                return True, reading
        except Exception:
            return False, ""
        return False, ""

    def _drawdown_gate(self, marks, result: CycleResult | None = None) -> str | None:
        """Latch the cumulative halt if the float is breached, and report it.

        Returns why no position may be opened, or ``None``. It is a string on
        **every** cycle the halt stands, not only the one that armed it: a
        session record that showed the halt once and then went quiet would read
        as though the desk had recovered, and this is the one refusal no later
        cycle will lift on its own.

        The numbers travel inside that sentence rather than in a field of their
        own, and that is deliberate. `_record_refusals` writes the message to
        the rejection table and `summary()` puts it in the log, so the split at
        the moment of refusal is durable; a separate structured field would have
        had no reader, and the live split is served fresh by `/api/drawdown`
        straight off the book.

        Never raises, and a failure here does **not** open the desk. An engine
        with no latch wired is the only case that returns no halt on an error,
        and that is the pre-existing behaviour of an engine that was never given
        one. With a latch present, a read that fails reports as halted, because
        :meth:`DrawdownHalt.record` treats an unreadable file as a standing halt
        -- putting money back in the market on the strength of a file nobody
        could read is the one outcome worth refusing.
        """
        if self.drawdown_halt is None:
            # A real configuration -- the lab, a replay, every test that does
            # not ask for one -- and not a halt that failed to fire.
            return None
        if paper_loss_halts_off(self.config):
            return self._drawdown_reading_only(marks)
        try:
            state = float_state(self.portfolio, self.config, marks)
            # `breached` first. `arm` refuses an undrawn book as well, and both
            # checks exist because the version without either shut a whole $500
            # float on its first cycle at 0.0% drawdown and wrote the latch to
            # disk, so every later run started halted.
            if state.breached:
                self.drawdown_halt.arm(state, dt.datetime.now(dt.UTC))
            else:
                # The other end of the same episode. An acknowledgement that
                # never expires turns one operator clear into a permanently
                # lower halt level, so the moment the book is back above the
                # halt level the clear has done its job and stops applying.
                self.drawdown_halt.expire_acknowledgement(state)
            record = self.drawdown_halt.record()
        except Exception as exc:
            log.exception("the drawdown halt could not be read")
            return (f"DRAWDOWN HALT: the float split or the halt file could "
                    f"not be read ({type(exc).__name__}: {exc}); no position "
                    f"is opened until it can be. {CLEAR_COMMAND}")
        if not record.halted:
            if state.breached and result is not None:
                # **Said out loud on every cycle it stands.** While an
                # acknowledgement holds, this gate returns None -- correctly,
                # or the clear would be a no-op -- and the consequence was that
                # `result.drawdown_halt` was empty, nothing reached the
                # rejection table and the dashboard's halt field stayed blank,
                # while `/api/drawdown` served the same cycle's `float_state`
                # with `breached: true`. Two panels contradicting each other,
                # permanently, with no explanation. The desk trading a breached
                # book on a person's say-so is a fact the record has to carry.
                arms = ("the ordinary halt level"
                        if record.resume_below is None
                        else f"${record.resume_below:,.2f}")
                line = (f"DRAWDOWN ACKNOWLEDGED: the book is still breached "
                        f"({state.describe()}) and trading continues because "
                        f"{record.cleared_by or 'an operator'} cleared the halt "
                        f"at {record.cleared_at}. It arms again below {arms}.")
                # **Once per cycle.** `tick` asks this gate at step 2 and again
                # after the exits, both with `result`, and each call appended,
                # so one fact was two cycle errors and two log lines. The
                # later reading replaces the earlier one in place: it is the
                # book after the exits, which is the one the entry gate used.
                earlier = [i for i, e in enumerate(result.errors)
                           if e.startswith("DRAWDOWN ACKNOWLEDGED:")]
                if earlier:
                    result.errors[earlier[0]] = line
                else:
                    result.errors.append(line)
            return None
        return (f"DRAWDOWN HALT: {record.reason or state.describe()} "
                f"(now: {state.describe()})")

    def _consecutive_loss_gate(self) -> str | None:
        """Latch the losing-streak halt if the run is there, and report it.

        The same shape as :meth:`_drawdown_gate`, deliberately: a string on
        **every** cycle the halt stands rather than only the one that armed it,
        because a session record that showed a halt once and then went quiet
        reads as though the desk had recovered, and no later cycle lifts this.

        It takes no ``marks``. The streak is read entirely off
        ``Portfolio.realised_by_day``, which is closed-out money and cannot
        move on a quote -- so unlike the drawdown split there is no marked
        figure to report beside it and no gap between the two readings to
        explain. That is also why it gives the same answer on a Sunday.

        Never raises, and a failure here does **not** open the desk. An engine
        with no latch wired is the only case that returns no halt on an error,
        which is the pre-existing behaviour of an engine that was never given
        one. With a latch present, a read that fails reports as halted, because
        :meth:`ConsecutiveLossHalt.record` treats an unreadable file as a
        standing halt.
        """
        if self.consecutive_loss_halt is None:
            return None
        if paper_loss_halts_off(self.config):
            return self._streak_reading_only()
        try:
            streak = losing_streak(self.portfolio, self.config)
            # `breached` first. `arm` refuses an unqualified streak as well, and
            # both checks exist because the drawdown halt shipped with neither
            # and shut a whole undrawn $500 float on its first cycle.
            if streak.breached:
                self.consecutive_loss_halt.arm(streak, dt.datetime.now(dt.UTC))
            else:
                # The other end of the episode, as `_drawdown_gate` has it.
                # While the halt stands exits still run, and one that closes in
                # profit breaks the streak -- after which `arm` is never called
                # again, and it was the only thing that retried a write the
                # data directory refused. A halt held in memory then never
                # reached disk and a restart lifted it.
                self.consecutive_loss_halt.land_pending()
            record = self.consecutive_loss_halt.record()
        except Exception as exc:
            log.exception("the consecutive losing days halt could not be read")
            return (f"LOSING STREAK HALT: the streak or the halt file could "
                    f"not be read ({type(exc).__name__}: {exc}); no position "
                    f"is opened until it can be. {STREAK_CLEAR_COMMAND}")
        if not record.halted:
            return None
        # A short "now" clause rather than the whole reading again. The armed
        # reason already carries the days and the remedy, and this line is cut
        # at 400 characters in the rejection table -- the drawdown gate can
        # afford to restate its split because the marked and realised figures
        # genuinely differ, and here there is no second reading to give. What a
        # later cycle *can* add is that the run has grown since it armed.
        return (f"LOSING STREAK HALT: {record.reason or streak.describe()} "
                f"(now: {len(streak.days)} day(s), "
                f"${streak.total_lost:,.2f} lost)")

    def _note_off_reading(self, name: str, past: bool, text: str) -> None:
        """Say, in the log only, a loss halt's reading taken while its switch is OFF on paper.

        INFO, and only when the answer to "is it past its limit?" CHANGES (and the first time it is
        past): a reading that was said every cycle would be 390 lines a session of something that
        halts nothing. Never an entry in ``result.errors``: ``record_rejection`` turns those into
        refusal rows, and a reading is not a refusal (``test_a_halt_reading_became_a_refusal_row``).
        """
        last = self._paper_halt_readings.get(name)
        self._paper_halt_readings[name] = past
        if past and last is not True:
            log.info("paper loss halts are OFF on paper, so the %s is only a reading and halts "
                     "nothing: %s", name.replace("_", " "), text)
        elif not past and last is True:
            log.info("paper loss halts are OFF on paper: the %s reading is back inside its limit "
                     "(%s)", name.replace("_", " "), text)

    def _drawdown_reading_only(self, marks) -> None:
        """The cumulative drawdown halt while ``paper_loss_halts_enabled`` is False: the reading,
        and no halt. It does not arm and writes no latch; a latch file already armed is ignored
        (and obeyed again the moment the switch is True). ``expire_acknowledgement`` keeps
        running, so an acknowledgement does not outlive its episode while the halt is off. Never
        raises and never returns a halt: an unreadable float split is logged, not a refusal."""
        try:
            state = float_state(self.portfolio, self.config, marks)
            if not state.breached:
                self.drawdown_halt.expire_acknowledgement(state)
            self._note_off_reading("drawdown_halt", bool(state.breached),
                                   f"DRAWDOWN: {state.describe()}")
        except Exception:
            log.exception("the drawdown reading could not be taken (the halt is off on paper)")
        return None

    def _streak_reading_only(self) -> None:
        """The losing-streak halt while the switch is False: the reading, and no halt, no arm, no
        latch write (not even ``land_pending``, which retries a latch write). Never raises."""
        try:
            streak = losing_streak(self.portfolio, self.config)
            self._note_off_reading(
                "losing_streak_halt", bool(streak.breached),
                f"LOSING STREAK: {len(streak.days)} day(s), ${streak.total_lost:,.2f} lost")
        except Exception:
            log.exception("the losing-streak reading could not be taken (the halt is off on paper)")
        return None

    def _wall_now(self) -> dt.datetime:
        """The host's wall clock (aware), through the same pair the sleep guard reads, so a test
        steers it without sleeping. Never the cycle's ``now``: that is when the cycle started."""
        return (self.host_clock or real_host_clock)()[0]

    def _held_read_mode(self) -> str:
        """``act``, ``shadow`` or ``off``: what this process does with an in-cycle held read.

        Strict on purpose, at the engine as well as at the doors that already validate it
        (:data:`tbot.config.HELD_READ_MODES`): only the exact lower-case string ``act`` or
        ``shadow`` counts, a missing or unreadable value is ``off``, and a prod profile is ``off``
        whatever the dict says -- the pin (``HELD_READ_PINNED``) is applied at every door, and this
        is the second lock behind them.
        """
        if self.held_reads is None or self.config.get("profile") == PROD:
            return "off"
        mode = self.config.get("held_read_mode")
        if type(mode) is str and mode in HELD_READ_MODES and mode != "off":
            return mode
        return "off"

    def _fast_lane_on(self) -> bool:
        """Is the Sell button's fast lane on for this process (N16, 20 Nov 2026)?

        Strict on purpose, at the engine as well as at the doors that already validate it
        (``MANUAL_CLOSE_FAST_LANE_PINNED``): the switch and ``manual_close_enabled`` must each BE
        ``True`` (a ``1`` or ``"true"`` is not), and the profile must BE ``paper`` (a missing,
        mistyped or ``prod`` profile is not). It covers the pass, the top-of-exit-stage refresh and
        the in-cycle read of a Sell lot; with it false each is exactly what it was before N16.
        """
        cfg = self.config
        return (cfg.get("manual_close_fast_lane") is True
                and cfg.get("manual_close_enabled") is True
                and cfg.get("profile") == PAPER)

    @staticmethod
    def _read_is_two_sided(read: HeldRead) -> bool:
        """Does the read's quote carry a real two-sided market (a finite bid above zero, an ask at
        or above it)? ``HeldReader`` only gives a mark for one; the engine does not take that on
        trust for a SALE, because a SELL limit is struck off this bid."""
        quote = getattr(read, "quote", None)
        bid, ask = getattr(quote, "bid", None), getattr(quote, "ask", None)
        return (isinstance(bid, (int, float)) and isinstance(ask, (int, float))
                and math.isfinite(bid) and math.isfinite(ask) and bid > 0.0 and ask >= bid)

    def _held_read_picks(self, now: dt.datetime, by_symbol: dict,
                         quote_ages: dict[str, float | None], age_by_symbol: dict[str, float],
                         book_by_symbol: dict[str, str | None],
                         from_memory: set[str], *, restrict: frozenset[str] | None = None,
                         force: frozenset[str] = frozenset()) -> dict[str, HeldRead]:
        """Read the held contracts this cycle's book has no fresh quote for; return the usable ones.

        HELD-WATCH-ACT (17 Nov 2026). ``{}`` -- and nothing asked, nothing logged, nothing
        changed -- with the mode ``off`` or no reader wired, outside the exchange's session, and
        when every ``long_term`` lot already has a chain quote within the exits' own fresh-bid
        bound (``ExitRules.trail_max_quote_age_s``): a healthy cycle spends no request on this.

        **Which lots.** An open LONG lot the ``long_term`` strategy opened, at a venue this broker
        is the venue for (:meth:`_venue_refusal`), whose quote is missing or older than the bound.
        No other strategy's lot is read: their exit ladder is untouched by this change -- except a
        lot with a pending Sell request (N16), while the fast lane is on and the mode is ``act``.
        ``restrict`` limits the read to those symbols and ``force`` reads them whatever age their
        book quote has: the exit-only pass passes both (:meth:`run_requested_exits`).

        **What a usable read is.** The venue answered two-sided, stamped, with the stamp no more
        than :data:`~tbot.data.held_read.MAX_STAMP_AHEAD_S` ahead of the clock, and its age NOW is
        within the bound. Anything else is a stated gap in the cycle's findings and the lot is
        priced as it was: no sale off a price nobody can date.

        **One source per lot.** For a usable read this fills ``by_symbol`` (the quote the sell is
        priced off) and ``book_by_symbol`` (its provenance) from the read, drops the lot from the
        history/remembered bookkeeping (``age_by_symbol``, ``from_memory``: it is no longer priced
        off them), and the caller takes the MARK from the same read -- never a stale mark beside a
        fresh spread, which fires a false stop.

        In ``shadow`` the request is sent and logged and NOTHING is changed.
        """
        mode = self._held_read_mode()
        self._last_read_trace = None
        if mode == "off" or self.exit_rules is None or not self._in_session(now):
            return {}
        bound = float(self.exit_rules.trail_max_quote_age_s)
        # A Sell lot of ANY strategy is read like a long_term lot, but only while the fast lane is on
        # and the read decides something (`act`): in `shadow` no request is spent on a price nobody
        # sells off.
        sell_lots = (self.manual_close_requested
                     if mode == "act" and self._fast_lane_on() else frozenset())
        needing: list[str] = []
        for pos in self.portfolio.open_positions:
            if restrict is not None and pos.occ_symbol not in restrict:
                continue
            if pos.quantity <= 0:
                continue
            forced = pos.occ_symbol in force
            if not (forced or pos.occ_symbol in sell_lots or self._is_long_term_lot(pos)):
                continue
            if self._venue_refusal(pos.occ_symbol) is not None:
                continue
            quote = by_symbol.get(pos.occ_symbol)
            age = quote_ages.get(pos.occ_symbol)
            if not forced and quote is not None and age is not None and 0.0 <= age <= bound:
                continue                        # the book already has a fresh quote for it
            needing.append(pos.occ_symbol)
        if not needing:
            return {}
        try:
            result = self.held_reads(sorted(set(needing)))
        except Exception as exc:                # the reader never raises; a fake might
            log.exception("held read: the reader raised; the exit stage prices off what it had")
            self._exit_stage_findings.append(
                f"HELD READ FAILED: the in-cycle read of {', '.join(sorted(set(needing)))} "
                f"raised {type(exc).__name__}; no lot was priced off it this cycle.")
            self._last_read_trace = _ReadTrace(
                0, None, self._wall_now(),
                {occ: f"the reader raised {type(exc).__name__}" for occ in set(needing)},
                frozenset())
            return {}
        wall_now = self._wall_now()
        picks: dict[str, HeldRead] = {}
        whys: dict[str, str] = {}
        for occ in sorted(set(needing)):
            read = result.reads.get(occ)
            # A read is used for a lot only if the quote in it IS that lot's contract. The order is
            # built from the read's quote and `broker.submit` takes the symbol off the quote, so a
            # read filed under one contract but quoting another would send a SELL of the OTHER
            # one. `HeldReader` cannot produce this (it keys by the venue row's own symbol and
            # refuses a mismatch); this is the engine's own lock behind it (verifier note N1).
            if read is not None and (read.occ_symbol != occ or (
                    read.quote is not None and read.quote.occ_symbol != occ)):
                log.warning("held read: the read filed under %s names %s (its quote is for %s); "
                            "no sale off it", occ, read.occ_symbol,
                            getattr(read.quote, "occ_symbol", None))
                self._exit_stage_findings.append(
                    f"HELD READ: the read filed under {occ} is for another contract "
                    f"({getattr(read.quote, 'occ_symbol', None) or read.occ_symbol}); it was not "
                    f"used and {occ} is held this cycle.")
                whys[occ] = (f"the read is for another contract "
                             f"({getattr(read.quote, 'occ_symbol', None) or read.occ_symbol})")
                continue
            age = held_read_age_s(read, wall_now)
            if age is not None and age <= bound and self._read_is_two_sided(read):
                picks[occ] = read
                continue
            if result.skipped is not None:
                why = f"nothing was asked ({result.skipped})"
            elif read is None:
                why = "the venue did not answer for it"
            elif read.gap is not None:
                why = read.gap
            elif age is None:
                why = ("the quote's stamp is missing, or is ahead of this machine's clock by more "
                       "than the bound, so its age is unknown")
            elif age > bound:
                why = f"its stamp is {age:.0f}s old, past the {bound:.0f}s the exits accept"
            else:
                why = "its quote is not two-sided (no bid above zero, or the ask is under it)"
            whys[occ] = why
            tag = "HELD READ" if mode == "act" else "HELD READ (shadow, decides nothing)"
            if occ in force:
                self._exit_stage_findings.append(
                    f"{tag}: {occ} is a requested Sell and the read sent for it gave nothing "
                    f"to sell on ({why}).")
            else:
                self._exit_stage_findings.append(
                    f"{tag}: {occ} has no fresh chain quote and the in-cycle read gave nothing "
                    f"to sell on ({why}).")
        log.info("held read (%s): %d lot(s) short of a fresh quote, %d request(s), %s ms, %d "
                 "usable%s", mode, len(set(needing)), result.requests,
                 "-" if result.latency_ms is None else f"{result.latency_ms:.0f}",
                 len(picks), "" if result.skipped is None else f"; skipped: {result.skipped}")
        self._last_read_trace = _ReadTrace(
            int(result.requests or 0), result.skipped, wall_now, whys, frozenset(picks))
        if mode != "act":
            return {}
        # Worked out first, applied after: nothing below can raise, so the four dicts are never
        # left changed for some lots and not others.
        labels: dict[str, str] = {}
        for occ, read in picks.items():
            age = held_read_age_s(read, wall_now)
            labels[occ] = (f"webull held read {age:.0f}s measured"
                           if age is not None else "webull held read")
        for occ, read in picks.items():
            by_symbol[occ] = read.quote
            age_by_symbol.pop(occ, None)
            from_memory.discard(occ)
            book_by_symbol[occ] = labels[occ]
        return picks

    @staticmethod
    def _in_session(now: dt.datetime) -> bool:
        """Is ``now`` inside the exchange's regular session (from the calendar, the Eastern date,
        half-open ``[open, close)``)? The one question the in-cycle read asks of the clock: it
        reads nothing outside the session, where the quotes are frozen and nothing is sold."""
        local = now.astimezone(ET)
        session = session_for(local.date())
        return session is not None and session.contains(local)

    def _held_quote_map(self, snapshot: ChainSnapshot | None,
                        now: dt.datetime | None = None, *,
                        allow_remembered: bool = True,
                        remembered: set[str] | None = None,
                        book_by_symbol: dict[str, str | None] | None = None,
                        age_by_symbol: dict[str, float] | None = None,
                        quiet: bool = False
                        ) -> dict:
        """This cycle's quote for every contract the book holds, if there is one.

        One implementation, two call sites: the classification at step 2 and
        the exit stage at step 5. They ask at different moments -- venue fill
        discovery runs between them and can add a position -- so each asks for
        itself rather than sharing one map, but the *rule* for finding a quote
        lives here. Two copies of that rule is exactly the parallel predicate
        this repository has paid for before.

        The chosen source wins wherever it has a quote; the app's snapshot
        history fills a gap; and only then this engine's own memory of the last
        quote the chosen source printed for the contract. Never a blend: a
        price is taken from exactly one book, and each layer is consulted only
        where the one above it is silent.

        **Why a third layer.** The history is bounded at four snapshots and the
        live ledgers hold runs of 7 and 13 consecutive narrow winners, so from
        the fourth cycle of such a run every entry in it is a book that does
        not carry the held contract. The exit stage then had nothing to build a
        sell order from and closed nothing -- through a stop, and through the
        session-end flatten, after which the position is carried overnight. See
        :data:`REMEMBERED_QUOTE_MAX_AGE_S`.

        ``allow_remembered=False`` is for the one caller that must not have
        *any* non-fresh reading -- not this engine's own memory, and not the
        history layer either. Writing a position down to $0.00 in
        ``_mark_the_unsellable`` lifts the L1 freeze, which is the loosening
        direction, and it is reached by counting five consecutive cycles of a
        bid-less quote. Both fallback layers can hand back the very same quote
        object on every call -- neither layer drops it for being old, by
        design (see :data:`STALE_HELD_QUOTE_FINDING_S`) -- so either one, left
        ungated, lets one reading be counted five times: "a rule that asks the
        same frozen book the same question four times learns nothing from the
        repetition." That caller sees only books fetched this cycle, in full
        (BLIND-RUN-DEFERRED, engine-3#5).

        ``remembered`` is filled with the symbols answered from memory, because
        a caller has to be able to charge them differently. See ``_run_exits``:
        a remembered quote supplies a *spread* and a bid, and deliberately not
        a theta.

        ``book_by_symbol``, when given, is filled with **this specific
        position's** book provenance -- never the cycle's, which is only true
        for a contract this cycle's own chosen snapshot actually quoted (VAL-3
        review round 2, survivor 2 recheck). Before this, the exit stage
        computed provenance once per cycle from the chain-level snapshot and
        stamped every exit with it regardless of which layer actually
        answered a given contract, so a position priced off this engine's own
        900-second-old memory of a *different* source's book was logged and
        recorded as though the current cycle's fresh, different-source book
        had fired it. Three distinct answers, one per layer:
        - the fresh snapshot: the cycle's own ``"{source} {age}s
          measured|assumed"`` -- the only case that answer was ever right for;
        - the app's bounded snapshot history (``_safe_held_quotes``):
          ``"history quoted {age:.0f}s ago"`` -- that layer states no source
          of its own (OPEN finding ``engine-3#6``: it has none to state), but
          every ``Quote`` it hands back carries the vendor's own
          ``quoted_at`` stamp, so the *age* is real and the label reads it
          from there, never from "now" and never from this cycle's own book.
          ``None`` only when the quote itself carries no stamp -- unknown is
          not zero, and it is not this cycle's book either;
        - this engine's own remembered quote: the *remembered* source and age
          (``"{source} {age}s remembered"``), computed by
          :meth:`_remembered_quote` from what was actually stored, not from
          whatever snapshot this cycle happened to fetch.

        ``age_by_symbol``, when given, is filled **only** for a position
        answered by the history or the remembered layer -- never for one this
        cycle's own snapshot quoted directly, whose own age is already
        visible through ``book_by_symbol``'s fresh-book string and through
        the capability ladder. It is how :meth:`_run_exits` finds what
        :data:`STALE_HELD_QUOTE_FINDING_S` measures against, in seconds, with
        ``float("inf")`` for an unstamped history quote -- "unknown is not
        zero" means unstamped must count as older than any bound, never as
        fresh enough to pass one silently.
        """
        by_symbol = ({q.occ_symbol: q for q in snapshot.quotes}
                     if snapshot is not None else {})
        held = [p.occ_symbol for p in self.portfolio.open_positions]
        missing = [occ for occ in held if occ not in by_symbol]
        out = {occ: by_symbol[occ] for occ in held if occ in by_symbol}
        if book_by_symbol is not None:
            fresh_book = (self._exit_book_provenance(snapshot)
                         if snapshot is not None else None)
            for occ in out:
                book_by_symbol[occ] = fresh_book
        # Two different instants, and conflating them is how a memory stops
        # expiring. `stamp` is how old the *quote* is -- the snapshot's own
        # timestamp, never "now" -- and `clock` is the moment the age is
        # measured from. Computed here, before the history layer is asked,
        # so both fallback layers age their answers off the one clock this
        # cycle actually has, rather than off "now" read twice.
        stamp = getattr(snapshot, "snapshot_ts", None)
        source = getattr(snapshot, "source", None)
        clock = now or stamp
        if missing and allow_remembered:
            for occ, hist_quote in self._safe_held_quotes(missing, quiet=quiet).items():
                out.setdefault(occ, hist_quote)
                age = self._history_quote_age_s(hist_quote, clock)
                if book_by_symbol is not None:
                    # The history layer states no source of its own -- see
                    # the docstring above -- but the quote's own vendor stamp
                    # gives a real age wherever one was recorded.
                    book_by_symbol.setdefault(
                        occ, None if math.isinf(age)
                        else f"history quoted {age:.0f}s ago")
                if age_by_symbol is not None:
                    age_by_symbol.setdefault(occ, age)
        self._remember_held_quotes(by_symbol, held, stamp, source)
        if allow_remembered:
            for occ in held:
                if occ in out:
                    continue
                remembered_entry = self._remembered_quote(occ, clock)
                if remembered_entry is not None:
                    quote, remembered_book, remembered_age = remembered_entry
                    out[occ] = quote
                    if remembered is not None:
                        remembered.add(occ)
                    if book_by_symbol is not None:
                        book_by_symbol[occ] = remembered_book
                    if age_by_symbol is not None:
                        age_by_symbol[occ] = remembered_age
        return out

    @staticmethod
    def _history_quote_age_s(quote: object, clock: dt.datetime | None) -> float:
        """How old the history layer's own vendor stamp is, now.

        F12 / G1 (WO-G, DESIGN-webull-only-2026-09-27.md section 4.5),
        closing OPEN finding ``engine-3#6``: the history layer
        (``_safe_held_quotes``, wired to ``app.get_held_quotes``) carries no
        clock of its own, but every ``Quote`` it hands back is the same
        object a chain parser built, and every parser stamps ``quoted_at``
        from the vendor's own print. Reporting only -- the one reader is
        :meth:`_held_quote_map`'s ``book_by_symbol`` label and
        :meth:`_run_exits`'s stale-held finding, and neither decides whether
        or at what price an exit fires.

        Returns ``float("inf")`` -- never ``None`` -- when the quote carries
        no stamp of its own, the caller has no clock to measure from, or the
        clock and the stamp cannot be subtracted (a naive datetime slipping
        through, for instance). "Unknown is not zero": the one reader compares
        this to a bound, and an unstamped quote must read as **older** than
        any bound, never as fresh enough to pass one silently. A negative
        result -- a clock that went backwards -- is not evidence about the
        quote's age either, so it reads the same way.
        """
        quoted_at = getattr(quote, "quoted_at", None)
        if quoted_at is None or clock is None:
            return float("inf")
        try:
            age = (clock - quoted_at).total_seconds()
        except TypeError:
            return float("inf")
        return age if age >= 0.0 else float("inf")

    def _remember_held_quotes(self, by_symbol: dict, held: list[str],
                              stamp: dt.datetime | None,
                              source: str | None = None) -> None:
        """Keep the chosen source's last print for each held contract.

        Only the winning snapshot is remembered, and stamped with that
        snapshot's own timestamp rather than with the wall clock. A quote
        handed back by ``held_quotes`` came from a book whose age this engine
        cannot see, and stamping either one "now" would be the optimistic
        reading of an unknown age that "unknown is not zero" forbids -- the
        memory would then be a quarter of an hour younger than the paper it is
        printed on, and on a stalled feed it would never expire at all.

        ``source`` is the snapshot's own ``source`` (``snapshot.source``),
        remembered alongside the quote (VAL-3 review round 2) so a later
        cycle that prices an exit off this memory can say which book actually
        printed it, rather than which book *that* cycle happened to fetch.
        ``by_symbol`` only ever holds quotes from one snapshot per call --
        this cycle's chosen source -- so one ``source`` for the whole call is
        correct, never a blend.
        """
        # Bounded by the open book: a contract that is no longer held is
        # forgotten, so this can never grow past the position cap. Done first
        # and unconditionally, so a cycle with no snapshot still prunes.
        still_held = set(held)
        for occ in [o for o in self._last_held_quote if o not in still_held]:
            self._last_held_quote.pop(occ, None)
        if stamp is None:
            return
        for occ in held:
            quote = by_symbol.get(occ)
            if quote is not None:
                self._last_held_quote[occ] = (stamp, quote, source)

    def _remembered_quote(self, occ: str, clock: dt.datetime | None):
        """The last print for ``occ``, its book and its age, or ``None`` if too old.

        Returns ``(quote, book, age_s)`` where ``book`` is
        ``"{source} {age:.0f}s remembered"`` -- the source this print
        actually came from and how old it is *now*, never the current
        cycle's own book (VAL-3 review round 2) -- or ``None`` for ``book``
        when no source was recorded for this entry (a memory written before
        this field existed cannot state one, and inventing one would be the
        exact mistake this fix closes). ``age_s`` is the same number
        ``book`` is built from, for :meth:`_run_exits`'s stale-held finding
        (:data:`STALE_HELD_QUOTE_FINDING_S`), which needs it whether or not
        a source was ever recorded.

        Never raises. A timestamp that cannot be subtracted is an unknown age,
        and an unknown age is too old -- this sits inside the exit stage, and
        an exception here would cost every position its exit for the cycle.
        """
        entry = self._last_held_quote.get(occ)
        if entry is None or clock is None:
            return None
        seen, quote, source = entry
        try:
            age = (clock - seen).total_seconds()
        except TypeError:
            self._last_held_quote.pop(occ, None)
            return None
        if age < 0.0 or age > REMEMBERED_QUOTE_MAX_AGE_S:
            # Dropped rather than kept and ignored, so the memory cannot hold a
            # price nobody will ever use again. A negative age is a clock that
            # went backwards, which is not evidence about a quote either.
            self._last_held_quote.pop(occ, None)
            return None
        log.warning("%s is quoted by no book this cycle; the exit is priced "
                    "off this engine's own last print for it, %.0fs old",
                    occ, age)
        book = f"{source} {age:.0f}s remembered" if source else None
        return quote, book, age

    def _mark_the_unsellable(self, marks: dict[str, float],
                             snapshot: ChainSnapshot | None, *,
                             market_open: bool) -> tuple[dict[str, float], list[str]]:
        """Price a held contract nobody bids on at nothing, and say so.

        Returns the marks to use for this cycle and a line per stranded
        position. Never raises.

        **The trap this exists to open.** A zero or crossed bid makes
        ``OptionQuote.mid`` None, so ``get_marks`` produces no mark and its
        four-snapshot fallback finds the same zero bid; ``Portfolio.unpriceable``
        then names the position, the ladder returns ``L1_FROZEN`` and
        ``may_open`` is False -- for the rest of the process's life, because
        nothing can restore a mark to a contract nobody bids on. Meanwhile
        ``Portfolio.equity`` priced it at ``avg_cost``, so a $500 float holding
        a worthless $122 contract reported $500.00 of equity, $250 above its
        own halt level, and the drawdown halt never fired. Executed end to end:
        six cycles of `level=L1 ... errors=['unpriceable: ...', 'L1 forbids
        opening: an open position cannot be priced']`, position still held,
        `may_open` False, and it never changes. The desk had lost 24% of the
        float, reported 0%, and had stopped trading.

        This is not exotic on this universe. The affordable book is entirely
        far out of the money -- measured max |delta| 0.2512 at the $250 cap --
        and a bid collapsing to 0.00 after an adverse move is ordinary.

        **Two facts, told apart by the quote itself.** A finite bid at or below
        zero *with a finite positive ask* is a live, one-sided market: the feed
        is answering about this contract and nobody is bidding. Anything else
        -- no quote at all, a non-finite field, a crossed book, an ask that is
        itself missing -- is a data failure, stays unpriceable, and freezes the
        desk exactly as before. Loosening the freeze for the second case would
        be trading blind.

        **Zero is not invention.** A long option is sold at the bid, so what a
        bid-less contract can be sold for is nothing; ``exit_limit`` already
        offers one tick for the same reason. Carrying it at the ask it was
        bought at is the optimistic reading of absent data that "unknown is not
        zero" forbids, and the conservative assumption is stated here and in
        the cycle record rather than left silent. Only the *marked* reading
        moves: ``Portfolio.equity()`` with no marks at all is the realised,
        at-cost reading the cumulative halt and the sweep trip on, and writing
        a position down there would let one bad print latch the desk shut until
        a human noticed.
        """
        out = dict(marks)
        lines: list[str] = []
        new: list[bool] = []
        try:
            # **Long only.** A5-1's BOOK SHORT stays in the book with no exit
            # sent against it, and this stage's zero mark is honest for a
            # long -- "sold at the bid" is a floor under what a long is
            # worth. For a negative-quantity position it is the opposite: a
            # short's mark is a liability, `Portfolio.equity` adds
            # `mark * 100 * quantity` with `quantity` negative, and writing
            # that mark down to zero *erases* the liability rather than
            # floors it -- an optimistic invention of exactly the kind
            # "unknown is not zero" forbids. Measured: a 1-lot short at
            # $1.00 stranded for 5 cycles inflated equity by the full $100
            # cost basis and lifted the L1 freeze the short is supposed to
            # hold in place until a person reconciles it (BLIND-RUN-REST2,
            # survivor 102). A short stays unpriceable -- and the desk stays
            # frozen -- until a real quote or a human resolves it.
            unpriced = {p.occ_symbol: p for p in self.portfolio.open_positions
                        if out.get(p.occ_symbol) is None and p.quantity > 0}
            # A contract that has a mark again, or is no longer held, starts
            # from zero the next time it loses one.
            for occ in [o for o in self._no_bid_cycles if o not in unpriced]:
                self._no_bid_cycles.pop(occ, None)
            if not market_open:
                # Outside the session the count is not kept at all: a far
                # out-of-the-money book routinely shows no bids after the bell,
                # and counting those would declare every held contract
                # stranded by morning.
                self._no_bid_cycles.clear()
                return out, lines
            if not unpriced:
                # The ordinary cycle, and it costs nothing -- no quote is
                # fetched and no counter moves.
                return out, lines
            # No remembered quote here, deliberately: see `_held_quote_map`.
            # Stranding writes the position down and lifts the freeze, and that
            # has to be decided on a book fetched this cycle.
            quotes = self._held_quote_map(snapshot, allow_remembered=False)
            for occ, pos in unpriced.items():
                if not self._is_bidless(quotes.get(occ)):
                    # No quote, a non-finite field, a crossed book or a missing
                    # ask: a data failure rather than an absent bid, so the
                    # count is dropped and the position stays unpriceable,
                    # which is what freezes the desk.
                    self._no_bid_cycles.pop(occ, None)
                    continue
                n = self._no_bid_cycles.get(occ, 0) + 1
                self._no_bid_cycles[occ] = n
                if n < STRANDED_AFTER_CYCLES:
                    continue
                out[occ] = 0.0
                # Loud once, on the cycle it becomes true, and then recorded
                # rather than shouted. The line still goes into `result.errors`
                # every cycle -- that is what puts it in the rejection table
                # and on the dashboard for as long as the position is held --
                # but an ERROR repeated every sixty seconds for a session is
                # how a log stops being read, which this repository has paid
                # for once already with a settings row.
                first = n == STRANDED_AFTER_CYCLES
                quote = quotes.get(occ)
                ask = getattr(quote, "ask", None)
                new.append(first)
                lines.append(
                    f"STRANDED: {occ} has had no bid for {n} consecutive "
                    f"cycles (offered at ${ask:.2f}), so it cannot be sold and "
                    f"the venue rejects every exit -- 'has no two-sided "
                    f"quote'. It is carried at $0.00 rather than at the "
                    f"${pos.avg_cost:.2f} it was bought at, and it holds one "
                    f"of the {self.config.get('max_concurrent_positions', 1)} "
                    f"position slot(s) until somebody bids.")
        except Exception as exc:
            # A classification that could fail the cycle would be a new way to
            # stop trading rather than a control on it.
            log.exception("the stranded-position check failed; marks are "
                          "unchanged")
            lines.append(f"stranded check: {type(exc).__name__}: {exc}")
            return dict(marks), lines
        for line, first in zip(lines, new, strict=False):
            if first:
                log.error("%s", line)
            else:
                log.warning("%s", line)
        return out, lines

    def _mark_the_expired(self, marks: dict[str, float],
                          now: dt.datetime) -> tuple[dict[str, float], list[str]]:
        """Price a held contract that is past its expiry at nothing, and say so.

        Returns the marks to use for this cycle and a line per expired
        position. Never raises.

        **The sibling of ``_mark_the_unsellable``, and the trigger is a date
        rather than a print.** A contract past its expiry has dropped out of
        the chain for good: both mark producers skip a quote with no mid, and
        no snapshot on any later cycle will ever carry it again. So
        ``Portfolio.unpriceable`` named it every cycle, the ladder returned
        L1_FROZEN, ``may_open`` was False, and nothing this process could do
        would ever clear it -- the desk stopped proposing entries for the life
        of the process on a condition no feed could fix. ``ExitReason.EXPIRY``
        "already expired" could not be reached either, because the unpriceable
        guard in ``should_exit`` ran first and an expired contract is
        unmarkable by construction.

        The half that costs money is the other one. ``Portfolio.equity`` prices
        a position with no mark at ``avg_cost``, so a $500 float holding a $228
        husk reported **$499.96** of equity against $271.96 of real cash, and
        the kill switch, the drawdown halt and ``affordable_cap`` all kept
        sizing off money that was gone. That is the same measured failure
        ``_mark_the_unsellable`` was written for -- a desk that had lost 24% of
        its float reporting 0% -- reached by a second route.

        **Zero is not invention.** A long option that reached its expiry
        unexercised is worth nothing, and this universe is entirely far out of
        the money by construction: measured max |delta| 0.2512 at the $250 cap.
        If one ever did expire in the money the account holds shares and the
        true equity is *higher*, so the error runs the conservative way --
        every gate sized off equity tightens, never loosens. The assumption is
        stated in the cycle record rather than left silent.

        **No cycle counter, unlike the stranding.** Five cycles are required
        there because a one-sided print might flicker. An expiry cannot: it is
        a comparison against the exchange calendar, it gives the same answer on
        every cycle for ever, and waiting five minutes to agree with a calendar
        would only extend the window in which equity is overstated.

        **The moment, not the date.** ``expiry_moment`` is that session's
        close, which is 16:00 Eastern and on a half day is not -- 2026 has
        exactly two 13:00 closes. A date comparison would carry the husk at
        cost from the bell until midnight on its own expiry day, which is the
        overnight this whole module exists to avoid, and would be three hours
        late twice a year.

        **Whatever the mark says.** An expired contract can still carry one,
        back-filled out of a snapshot taken before it expired. A price for a
        contract that no longer exists is not evidence about it, so the
        write-off does not defer to it -- and the direction is the conservative
        one, since overriding a stale positive mark with zero can only lower
        equity.
        """
        out = dict(marks)
        lines: list[str] = []
        first: list[bool] = []
        held = {p.occ_symbol for p in self.portfolio.open_positions}
        self._expired_said &= held
        try:
            for pos in list(self.portfolio.open_positions):
                occ = pos.occ_symbol
                try:
                    expiry = _expiry_from_occ(occ)
                    stopped = expiry_moment(expiry)
                except Exception:
                    # An OCC this parser cannot read is a data failure, and a
                    # data failure keeps the desk frozen rather than writing a
                    # position off on a date nobody could establish.
                    continue
                if now < stopped:
                    continue
                out[occ] = 0.0
                first.append(occ not in self._expired_said)
                self._expired_said.add(occ)
                ago = (now - stopped).total_seconds() / 3600.0
                lines.append(
                    f"EXPIRED: {occ} stopped trading at "
                    f"{stopped.astimezone(ET):%Y-%m-%d %H:%M} ET, {ago:.1f}h "
                    f"ago, and no book will ever quote it again. It is carried "
                    f"at $0.00 rather than at the ${pos.avg_cost:.2f} it was "
                    f"bought at, so the kill switch and the drawdown halt see "
                    f"the loss -- and it still holds one of the "
                    f"{self.config.get('max_concurrent_positions', 1)} "
                    f"position slot(s) until it is written off the book.")
        except Exception as exc:
            # A classification that could fail the cycle would be a new way to
            # stop trading rather than a control on it.
            log.exception("the expired-position check failed; marks are "
                          "unchanged")
            return dict(marks), [f"expired check: {type(exc).__name__}: {exc}"]
        for line, loud in zip(lines, first, strict=False):
            if loud:
                log.error("%s", line)
            else:
                log.warning("%s", line)
        return out, lines

    @staticmethod
    def _is_bidless(quote) -> bool:
        """A live one-sided market: somebody is offering, nobody is bidding.

        Deliberately narrow. A crossed or non-finite quote is a broken feed and
        an absent ask means the book is not being quoted at all; neither is
        evidence about what this contract is worth, and both keep the desk
        frozen. A bid at exactly zero against a real ask is evidence.
        """
        if quote is None:
            return False
        bid, ask = getattr(quote, "bid", None), getattr(quote, "ask", None)
        if bid is None or ask is None:
            return False
        try:
            if not (math.isfinite(bid) and math.isfinite(ask)):
                return False
        except TypeError:
            return False
        return bid <= 0.0 < ask

    def _cooldown_hours(self) -> float:
        """How long a contract that closed down is left alone, in trading hours.

        ``max_hold_hours`` by default, because that is the horizon the thesis
        was sized for: a position is bought expecting to know inside two
        trading hours whether it was right, so re-buying the same contract
        before that window has elapsed is re-running a question the market has
        already answered.

        Read through ``config.get`` so an operator override has somewhere to
        land, but ``reentry_cooldown_hours`` is **not** in ``config.DEFAULTS``
        -- adding it there is the operator's decision and not this module's,
        and until it is there is no ``TBOT_`` override for it. Recorded in
        docs/gaps.md rather than silently defaulted.
        """
        fallback = self.exit_rules.max_hold_hours if self.exit_rules else 2.0
        try:
            return float(self.config.get("reentry_cooldown_hours", fallback))
        except (TypeError, ValueError):
            return float(fallback)

    def _profit_cooloff_minutes(self) -> float:
        """How long a contract sold for a profit is left alone, in trading minutes."""
        try:
            return float(self.config.get("reentry_after_profit_cooloff_minutes", 15.0))
        except (TypeError, ValueError):
            return 15.0

    def _profit_cooloff(self, now: dt.datetime) -> dict[str, float]:
        """Contracts sold flat for a profit inside the window: occ -> trading minutes ago.

        The mirror of :meth:`_cooling_off` for the close that realised a gain, and for the
        same reasons it is bounded the way it is: trading time from the exchange calendar,
        and **within one session only** (an overnight is not a thesis restarted by a night of
        repricing, and a sale at 15:55 must not hold the next morning's open). Never raises:
        a cooling-off that could fail the cycle would be a new way to stop trading.
        """
        try:
            window = self._profit_cooloff_minutes()
            if window <= 0 or not self._profit_taken_at:
                return {}
            today = market_date(now)
            out: dict[str, float] = {}
            for occ, at in list(self._profit_taken_at.items()):
                if at.tzinfo is None or market_date(at) != today:
                    continue
                minutes = trading_hours_between(at, now) * 60.0
                if minutes < window:
                    out[occ] = minutes
            return out
        except Exception:
            log.exception("the profit cooling-off check failed; no contract is held back "
                          "this cycle")
            return {}

    def cooled_off(self, now: dt.datetime) -> dict[str, CoolOff]:
        """The contracts the entry loop refuses at ``now`` for a re-buy cool-off, with when each
        is free again. Never raises (a failing check holds nothing back, as the two it wraps).

        **Exactly the loop's own rule, never looser.** It is built from
        :meth:`_cooling_off` (a close at a loss inside ``_cooldown_hours`` of the same session)
        and :meth:`_profit_cooloff` (a sale for a reason in ``COOLOFF_AFTER_PROFIT`` inside
        ``reentry_after_profit_cooloff_minutes``), the same two calls the entry loop makes per
        candidate, at the same clock. A contract on both is free when the LATER of the two ends.
        Both are same-session only, so a contract is never held back past the close, and the
        free-again time is capped there.
        """
        out: dict[str, CoolOff] = {}
        try:
            window_h = self._cooldown_hours()
            for occ, (held_h, pnl) in self._cooling_off(now).items():
                out[occ] = CoolOff(
                    "loss", self._free_again_at(now, max(window_h - held_h, 0.0) * 60.0),
                    f"closed down ${abs(pnl):,.2f} {held_h:.2f} trading hours ago, inside the "
                    f"{window_h:.1f}-hour cooling-off window")
            window_m = self._profit_cooloff_minutes()
            for occ, minutes in self._profit_cooloff(now).items():
                until = self._free_again_at(now, max(window_m - minutes, 0.0))
                prior = out.get(occ)
                if prior is not None and prior.free_at is not None and (
                        until is None or prior.free_at >= until):
                    continue                    # the loss window ends later: it governs
                out[occ] = CoolOff(
                    "profit", until,
                    f"{self._rebuy_word(occ)} {minutes:.0f} trading minutes ago, inside the "
                    f"{window_m:.0f}-minute re-buy window")
        except Exception:
            log.exception("could not list the contracts on a re-buy cool-off; none is "
                          "held back from the proposer this cycle (the entry loop still is)")
            return {}
        return out

    @staticmethod
    def _free_again_at(now: dt.datetime, minutes: float) -> dt.datetime | None:
        """``now`` plus ``minutes`` of trading time, capped at the session's close.

        Inside one session the trading clock is the wall clock (there is no mid-session break),
        so this is a plain addition; the cap is the bell, past which the same-session rule has
        already released the contract. ``None`` when ``now`` has no session to be capped by.
        """
        session = session_for(market_date(now))
        if session is None:
            return None
        return min(now + dt.timedelta(minutes=max(minutes, 0.0)), session.close)

    def _note_floor_sale(self, reason: object, occ: str, now: dt.datetime) -> None:
        """Remember that ``occ`` was just sold by the profit floor (for the pause and the wording), when ``reason`` is one of
        ``REBUY_HOLD_ANY_RESULT``. Same-session only: an earlier day's entries are dropped here, so the map stays as small as the day."""
        if reason not in long_term_exits.REBUY_HOLD_ANY_RESULT:
            return
        today = market_date(now)
        for old in [o for o, at in self._profit_floor_sales.items() if at.tzinfo is None or market_date(at) != today]:
            self._profit_floor_sales.pop(old, None)
        self._profit_floor_sales[occ] = now

    def _rebuy_word(self, occ: str) -> str:
        """How the re-buy refusal says why ``occ`` is held: a floor sale is not "sold for a profit"."""
        at = self._profit_floor_sales.get(occ)
        return "sold by the profit floor" if at is not None and at == self._profit_taken_at.get(occ) else "sold for a profit"

    def _profit_floor_pause_left(self, now: dt.datetime) -> tuple[float, float] | None:
        """``(trading minutes since the latest floor sale, the pause)`` while no new ``long_term`` entry may open, else ``None``.

        Active only while ``long_term_profit_floor_enabled`` is exactly ``True`` AND the profile is exactly ``paper`` (the second lock
        behind the pin, as the memory has it) and the pause is above 0 (``long_term_profit_floor_pause_min``; 0 is off); same
        session only (a night is not a thesis restarted, as the re-buy cool-offs have it); trading minutes from the exchange
        calendar. Never raises: a check that could fail the cycle would be a new way to stop trading, so a failure holds nothing."""
        try:
            cfg = self.config
            if not (cfg.get("long_term_profit_floor_enabled") is True and cfg.get("profile") == PAPER):
                return None
            if not self._profit_floor_sales:
                return None
            pause = long_term_exits.profit_floor_pause_min(cfg)
            if pause <= 0.0:
                return None
            today = market_date(now)
            latest = max((at for at in self._profit_floor_sales.values()
                          if at.tzinfo is not None and market_date(at) == today), default=None)
            if latest is None:
                return None
            minutes = trading_hours_between(latest, now) * 60.0
            return (minutes, pause) if minutes < pause else None
        except Exception:
            log.exception("the profit-floor pause check failed; no entry is held back by it this cycle")
            return None

    def seed_profit_floor_sales(self, sold: dict[str, dt.datetime]) -> None:
        """Tell the engine which contracts an earlier process sold by the profit floor, and when (a restart forgets
        :attr:`_profit_floor_sales`; ``Application`` rebuilds it from the ledger's round trips, as :meth:`seed_profit_taken` is rebuilt).
        Seeds the contract's re-buy hold too. Naive stamps are refused."""
        for occ, at in sold.items():
            if at.tzinfo is None:
                log.error("floor sale of %s has a naive close time; not seeded", occ)
                continue
            prior = self._profit_floor_sales.get(occ)
            if prior is None or prior < at:
                self._profit_floor_sales[occ] = at
        self.seed_profit_taken({o: a for o, a in sold.items() if a.tzinfo is not None})

    def _note_stop_sale(self, reason: object, after: object, now: dt.datetime) -> bool:
        """Count one stop when ``reason`` is exactly ``long_term_stop`` and the lot is flat after the sale; ``True`` when a new stop was
        counted (LONG-TERM-STOP-COUNT, 24 Nov 2026).

        ``after`` is the position as it stands after the sale (``None``, or a position still open, is a stop that did not fill: a resting
        order or a partial fill leaves the lot open, the next cycle decides again, and it counts when the last unit sells). The key is the
        lot, ``(contract, its open time)``, so the exit and its in-cycle retry never count one sale twice and two lots stopped in one
        cycle count 2; a lot with no recorded open time is keyed by the cycle's own clock. Other days' entries are dropped on every
        write, so the map stays as small as the day. Never raises: a fault here must not stop an exit."""
        try:
            if reason != long_term_exits.LongTermExitReason.STOP:
                return False
            if after is None or getattr(after, "is_open", True):
                return False
            if now.tzinfo is None:
                log.error("a long_term stop at %s has a naive clock; not counted", getattr(after, "occ_symbol", "?"))
                return False
            opened = getattr(after, "opened_at", None) or now
            key = (str(after.occ_symbol), opened)                                       # type: ignore[attr-defined]
            today = market_date(now)
            for old in [k for k, at in self._long_term_stops.items() if at.tzinfo is None or market_date(at) != today]:
                self._long_term_stops.pop(old, None)
            if key in self._long_term_stops:
                return False
            self._long_term_stops[key] = now
            return True
        except Exception:
            log.exception("the long_term stop count failed; the sale is unaffected and this stop is not counted")
            return False

    def _long_term_stop_hold(self, now: dt.datetime) -> tuple[str, str] | None:
        """``("count", note)`` or ``("pause", note)`` while no new ``long_term`` entry may open because of stops, else ``None``.

        LONG-TERM-STOP-COUNT (24 Nov 2026). The day's halt first: ``long_term_max_stops_per_day`` stops (0 is off) that closed lots on
        the Eastern date of ``now``; then the pause: ``long_term_pause_after_stop_min`` trading minutes (0 is off) after the LATEST stop of
        today, same session only (a night is not a thesis restarted), trading minutes from the exchange calendar. The note has no
        contract in it: the entry loop adds it. Never raises: a check that could fail the cycle would be a new way to stop trading, so a
        failure holds nothing."""
        try:
            if not self._long_term_stops:
                return None
            limit = long_term_exits.max_stops_per_day(self.config)
            pause = long_term_exits.pause_after_stop_min(self.config)
            if limit <= 0 and pause <= 0.0:
                return None
            today = market_date(now)
            stops = [at for at in self._long_term_stops.values() if at.tzinfo is not None and market_date(at) == today]
            if not stops:
                return None
            if limit > 0 and len(stops) >= limit:
                return ("count", f"long_term: halted for the day, {len(stops)} stop(s) today reached the limit of {limit} "
                                 f"(long_term_max_stops_per_day); no new long_term entry until the next session")
            if pause > 0.0:
                minutes = trading_hours_between(max(stops), now) * 60.0
                if minutes < pause:
                    return ("pause", f"long_term: paused, a lot was stopped out {math.floor(max(minutes, 0.0))} trading minutes ago; "
                                     f"no new long_term entry (any contract, any side) until {pause:g} trading minutes have passed")
            return None
        except Exception:
            log.exception("the long_term stop gate check failed; no entry is held back by it this cycle")
            return None

    def seed_long_term_stops(self, stops: dict[tuple[str, dt.datetime], dt.datetime]) -> None:
        """Tell the engine which lots an earlier process saw stopped out, and when (a restart forgets :attr:`_long_term_stops`;
        ``Application`` rebuilds it from the ledger's round trips). Keyed ``(contract, the lot's open time)`` -> the time of the sale.
        Idempotent; naive stamps are refused (a naive datetime is an error, not a default-to-UTC)."""
        for key, at in stops.items():
            if at.tzinfo is None:
                log.error("long_term stop of %s has a naive close time; not seeded", key[0] if key else "?")
                continue
            prior = self._long_term_stops.get(key)
            if prior is None or prior < at:
                self._long_term_stops[key] = at

    def seed_profit_taken(self, sold: dict[str, dt.datetime]) -> None:
        """Tell the engine which contracts an earlier process sold for a profit, and when.

        A restart forgets :attr:`_profit_taken_at`; ``Application`` rebuilds it from the
        ledger's own round trips (their ``why_sold`` reason and close time), the same way
        :meth:`seed_spend` rebuilds the day's spend. Naive stamps are refused: a naive
        datetime is an error, not a default-to-UTC.
        """
        for occ, at in sold.items():
            if at.tzinfo is None:
                log.error("profit sale of %s has a naive close time; not seeded", occ)
                continue
            prior = self._profit_taken_at.get(occ)
            if prior is None or prior < at:
                self._profit_taken_at[occ] = at

    def _cooling_off(self, now: dt.datetime) -> dict[str, tuple[float, float]]:
        """Contracts closed at a loss inside the window: occ -> (hours, loss).

        The withdrawal a stop did not make. ``_run_exits`` returns sentences
        into ``CycleResult.exits`` and the only consumer of that list is the
        summary line, so nothing in the entry path ever read what had just been
        closed: no rule takes a recently closed position, a stop reason or a
        realised loss, and ``max_concurrent_positions`` is 1 so the slot is
        free the moment the exit fills. Sixty seconds later the proposer ranks
        an unchanged chart against an unchanged news cluster on a chain that
        refreshes every 120s, produces the same ranking, and the desk re-buys
        the thesis the market has just falsified. Measured here, sharper than
        the report that found it: exits run before entries **inside one tick**,
        so the re-buy does not even wait for the next cycle.

        The window is trading hours, from the exchange calendar, so an
        overnight or a weekend does not age a cooldown that no session has
        passed through. The wall-clock prefilter is four days, which covers a
        long weekend and keeps this from walking the whole book.

        **Within one session only**, and that bound is deliberate rather than
        incidental. Nothing here is carried overnight, so every position is
        flattened at the bell for SESSION_END -- at a small loss more often
        than not, since the exit is decided by the clock. Measured against the
        calendar, a contract closed at 15:45 is only 0.25 trading hours old at
        the next open, so an unbounded window would refuse it for the first
        1.75 hours of the following session for a loss no thesis was falsified
        by. The failure this exists to stop is intraday re-entry into a move
        that has just gone against the position, and a night of repricing ends
        that.

        Never raises: a cooling-off period that could fail the cycle would be a
        new way to stop trading.
        """
        try:
            window = self._cooldown_hours()
            if window <= 0:
                return {}
            recent = self.portfolio.closed_at_a_loss_since(
                now - dt.timedelta(days=4))
            today = market_date(now)
            out: dict[str, tuple[float, float]] = {}
            for occ in recent:
                pos = self.portfolio.positions.get(occ)
                closed = getattr(pos, "closed_at", None)
                if pos is None or closed is None:
                    continue
                if closed.tzinfo is None:
                    # A naive close stamp belongs to no session; treated as
                    # this one, which refuses an entry rather than allowing it.
                    out[occ] = (0.0, float(pos.last_round_trip or 0.0))
                    continue
                if market_date(closed) != today:
                    continue
                held = trading_hours_between(closed, now)
                if held < window:
                    out[occ] = (held, float(pos.last_round_trip or 0.0))
            return out
        except Exception:
            log.exception("the re-entry cooling-off check failed; no contract "
                          "is held back this cycle")
            return {}

    def _term_structure(
        self, snapshot: ChainSnapshot | None, asof: dt.date,
    ) -> tuple[float | None, float | None,
              tuple[tuple[dt.date, float], ...] | None]:
        """Front and baseline at-the-money implied volatility, or two Nones.

        R10 is the general, data-driven backstop for an event the calendar does
        not know about -- a product event, an unscheduled catalyst, a macro
        print that has already repriced the front expiry -- and it had never
        evaluated anything. ``RuleContext.front_iv`` and ``baseline_iv``
        default to None, ``r10_event_guard`` short-circuits to PASS on the
        first line when either is missing, and neither of the two production
        producers supplied them. The rule therefore returned PASS for every
        order this system has ever evaluated, live and in all 24 lab books,
        with passing tests the whole time -- the exact shape CLAUDE.md names:
        a component that is built, tested and never called is not a feature.

        ``assess_volatility`` is the one implementation of "what is this
        expiry's at-the-money implied volatility", already used by the market
        view, and it is called here on the same snapshot every candidate is
        priced from rather than reimplemented. One call per cycle, over a book
        of about 4,800 quotes.

        The front is the nearest expiry; the baseline is the **median** of the
        next three, so one stale expiry cannot make a kink appear. Fewer than
        two expiries with a reading is not a term structure, and it returns
        ``None`` rather than a baseline drawn from the front itself -- unknown
        is not zero, and R10 then says out loud that it had nothing to judge.

        Measured on the captured 2026-09-03 Cboe book, which is the case R10's
        own docstring cites: front 72.6% against 44.6%, 45.5% and 43.3% behind
        it, a 28.0-point kink.

        **The third element is the full curve** -- every usable
        ``(expiry, implied)`` pair, ascending -- not only the front and the
        baseline. R10 used to judge every candidate against the *term
        structure's own* front expiry, which on a Monday is the 0DTE print
        nobody can buy; a Wednesday contract carrying a real, separately
        measured event premium sailed through a rule whose only question was
        "is your expiry within a day of today" (BLIND-RUN-REST2, survivor
        104). The curve lets R10 ask the sharper question instead: is *this
        candidate's own* reading kinked against what is priced behind it.
        One call already computes every reading; nothing extra is fetched.

        Never raises. A rule that cannot be evaluated is bad; a cycle that dies
        computing an input for one is worse.
        """
        if snapshot is None:
            return None, None, None
        try:
            from tbot.compute.volatility import assess_volatility, reading_dte

            # The same window the market view reads (`reading_dte`), so R10 judges a candidate
            # on the expiry's own reading when the traded window is past 45 days.
            readings = assess_volatility(
                snapshot, asof, max_dte=reading_dte(self.config.get("max_dte")))
            usable = [(e, r.implied) for e, r in sorted(readings.items())
                      if r.implied is not None and math.isfinite(r.implied)
                      and r.implied > 0]
            if len(usable) < 2:
                return None, None, None
            ivs = [iv for _e, iv in usable]
            curve = tuple(usable)
            return ivs[0], statistics.median(ivs[1:4]), curve
        except Exception as exc:
            log.warning("no volatility term structure this cycle (%s); R10 "
                        "will say it had none", type(exc).__name__)
            return None, None, None

    @property
    def promoted_strategies(self) -> dict[str, str]:
        """Every strategy's current tier (``"shadow"`` or ``"paper"``), read live from the
        settings table on every access when possible -- never a restart-only snapshot
        (TIER-PROMOTION, 5 Nov 2026; section 10 finding #8, section 11; TIER-PROMOTION-LIVE,
        8 Nov 2026, audit 2026-11-07 section 3.1).

        Tries :attr:`refresh_promoted_strategies` first -- ``app.build``'s closure that reruns
        the exact settings-table read and overlay boot used, so a demotion written to the table
        while this process is already running takes effect THIS cycle. Correction to the
        previous version of this docstring: a bare read of ``self.config`` is only a fresh read
        of the persisted tier immediately after a restart -- ``config`` is a boot-time snapshot
        that is never rebuilt without one, which is exactly the gap this hook closes. ``None``
        (the default, every test/lab/replay construction, and any failure of the hook itself)
        falls back to :attr:`config`, unchanged from before this change. See
        :func:`tbot.learning.tier_promotion.promoted_strategies`, the one function both paths
        delegate to -- the ONE mechanism section 10 finding #8 asked for, not a second table.
        """
        if self.refresh_promoted_strategies is not None:
            try:
                fresh = self.refresh_promoted_strategies()
            except Exception:
                log.exception(
                    "promoted_strategies: live settings re-read failed; using the boot-time "
                    "snapshot for this access")
            else:
                if fresh:
                    return fresh
        return _promoted_strategies(self.config)

    def _tier_blocks_submission(self, intent: OrderIntent) -> bool:
        """Is this intent's own strategy currently shadow-tier -- never submitted for real?

        Reads :attr:`promoted_strategies` fresh (never a stale value held across the loop),
        looks the intent's ``meta["strategy"]`` tag up through
        :func:`tbot.learning.tier_promotion.strategy_group_of` (the one place that knows
        signal_desk's five sub-signal tags all mean "signal_desk"), and returns ``True`` only
        for a RECOGNISED strategy group whose tier is ``"shadow"``.

        An intent this gate does not recognise -- no ``meta["strategy"]`` tag, or a tag none of
        the five known strategies claims -- is **not** touched: ``False``, unchanged behaviour,
        because this gate's whole job is demoting five NAMED strategies, not silently refusing
        a candidate source it was never told about.
        """
        group = _strategy_group_of(intent.meta.get("strategy"))
        if group is None:
            return False
        return self.promoted_strategies.get(group, "paper") != "paper"

    def _rule_context(
        self, now: dt.datetime, marks: dict[str, float],
        snapshot: ChainSnapshot | None,
        term: tuple[float | None, float | None,
                    tuple[tuple[dt.date, float], ...] | None] | None = None,
        intent: OrderIntent | None = None,
        tier_blocked: bool | None = None,
    ) -> RuleContext:
        """Everything the rules may consult, built in one place.

        One producer, so a field added to :class:`RuleContext` has exactly one
        place to be filled in and
        ``test_no_rule_context_producer_leaves_a_rule_unable_to_evaluate``
        fails the build when it is not.

        ``intent`` (PAPER-LOSS-HALTS-OFF, 18 Nov 2026) is optional so a caller that builds a context
        for no particular order (``tests/test_halts_book_exits.py``) is unchanged: it gets
        ``r7_enforced`` True. With an intent, R7 is NOT enforced (``r7_enforced`` False) for exactly
        one kind of candidate, the predicate of :meth:`_r7_off_candidate` plus a tier that is not
        shadow. ``tier_blocked`` is that tier read, taken once per candidate by the caller; absent,
        it is read here. A tier that cannot be told keeps R7 (fail closed).
        """
        front, baseline, curve = (
            term if term is not None
            else self._term_structure(snapshot, market_date(now)))
        r7_enforced = True
        if self._r7_off_candidate(intent):
            if tier_blocked is None:
                tier_blocked = self._tier_blocks_submission(intent)
            r7_enforced = tier_blocked is not False
        # R17-SPAN-LIFT (plan item L1, 7 Dec 2026): the spanning half of R17 is lifted only for a candidate that `_r17_span_lift_candidate` names AND whose tier
        # is not shadow (read once, as for R7). A tier that cannot be told keeps the block (fail closed).
        r17_span_lifted = False
        if self._r17_span_lift_candidate(intent):
            if tier_blocked is None:
                tier_blocked = self._tier_blocks_submission(intent)
            r17_span_lifted = tier_blocked is False
        return RuleContext(
            account=self._account_state(now, marks),
            config=self.config,
            now=now,
            asof=market_date(now),
            front_iv=front,
            baseline_iv=baseline,
            iv_curve=curve,
            r7_enforced=r7_enforced,
            r17_span_lifted=r17_span_lifted,
        )

    def _r17_span_lift_candidate(self, intent: OrderIntent | None) -> bool:
        """The part of the R17 spanning-lift predicate that needs no settings read (R17-SPAN-LIFT, plan item L1, 7 Dec 2026): the switch is on for a paper
        profile with the same-day sale and the same-day earnings mode (:func:`tbot.data.events.r17_span_lift_on`), the intent's ``meta["strategy"]`` is
        ``long_term`` (``meta`` may be None), every leg is a BUY, and the F2 gate's record is there: ``meta["long_term"]["rule"]`` is a non-empty dict (a buy
        under ``legacy_1m`` has none). The tier ("not shadow") is the other half, read by the caller. Another strategy, a sell and an untagged intent
        are never candidates, so they keep R17 as it is."""
        if intent is None or not r17_span_lift_on(self.config):
            return False
        meta = getattr(intent, "meta", None) or {}
        if meta.get("strategy") != LONG_TERM:
            return False
        legs = getattr(intent, "legs", None) or []
        if not legs or not all(leg.side is Side.BUY for leg in legs):
            return False
        long_term = meta.get("long_term")
        rule = long_term.get("rule") if isinstance(long_term, dict) else None
        return isinstance(rule, dict) and bool(rule)

    def _r7_off_candidate(self, intent: OrderIntent | None) -> bool:
        """The part of the R7-exemption predicate that needs no settings read: the switch is off
        on a paper profile (:func:`tbot.config.paper_r7_off`), the intent's ``meta["strategy"]`` is
        ``long_term`` (``meta`` may be None), and every leg is a buy. The tier ("not shadow") is
        the other half, read by the caller. A promoted ``opening_drive`` or ``macd_rsi`` and the
        untagged news path are never candidates, so they keep R7."""
        if intent is None or not paper_r7_off(self.config):
            return False
        meta = getattr(intent, "meta", None) or {}
        if meta.get("strategy") != LONG_TERM:
            return False
        legs = getattr(intent, "legs", None) or []
        return bool(legs) and all(leg.side is Side.BUY for leg in legs)

    def _safe_marks(self, result: CycleResult) -> dict[str, float]:
        try:
            return self.marks()
        except Exception as exc:
            result.errors.append(f"marks: {type(exc).__name__}: {exc}")
            return {}

    def _safe_held_quotes(self, missing: list[str], *, quiet: bool = False) -> dict:
        """Quotes for held contracts the current snapshot does not carry.

        Never raises. A fallback that could take down the exit stage would be
        worse than the gap it fills. ``quiet`` is for the exit-only pass (N16): it prices a requested
        lot off a forced read of its own and never off this fallback, so "held and quoted by no recent
        snapshot: it cannot be exited this cycle" would read as a fault on every Sell click, for lots
        the pass does not decide at all. The pass says what it means in its own words instead.
        """
        try:
            found = self.held_quotes(list(missing)) or {}
        except Exception as exc:
            log.warning("no fallback quotes this cycle: %s", type(exc).__name__)
            return {}
        out = {occ: q for occ, q in found.items() if occ in set(missing)}
        for occ in missing:
            if occ not in out and not quiet:
                log.warning("%s is held and quoted by no recent snapshot: it "
                            "cannot be exited this cycle", occ)
        return out

    def _why_not_opening(self, level: Level, snapshot) -> str:
        """The named constraint behind a cycle that opened nothing."""
        if snapshot is None:
            return "no chain snapshot this cycle: nothing to open against"
        why = ""
        try:
            if self.ladder.history:
                why = f": {self.ladder.history[-1][2]}"
        except Exception:
            why = ""
        return f"{level.value} forbids opening{why}"

    def seed_spend(self, day: dt.date, debit: float,
                   entries: int | None = None) -> None:
        """Tell the engine what an earlier process already spent on ``day``.

        ``entries`` is the number of entry ORDERS the ledger holds for the day,
        and it is the same restart problem in the other counter.
        :meth:`trades_today` is the larger of the book's count and this
        process's own, and the book's is per contract: re-enter one contract
        four times and the replayed book holds one position, so after a restart
        ``max_trades_per_day`` saw one trade where the ledger held four
        (AC-1, 2026-09-28). ``None`` -- a caller that only knows the spend --
        leaves the count exactly as it was. A count this process already holds
        is a lower bound and is never lowered by a seed.

        `_observe_day` marks a day unmeasured when the book already holds a
        position opened that day, on the reasoning that a restart should tighten
        R16 rather than hand back the budget. That reasoning only holds while
        those positions are still open: `Portfolio.positions` keeps closed
        entries with `avg_cost` zeroed, so once the exit rules have flattened
        the morning -- which they do within the configured hold -- `_opened_on`
        still finds them, the day is still marked unmeasured, and R16's
        `equity - cash` fallback measures **zero**. The whole daily budget came
        back, and the log said the gate had tightened.

        Measured on 2026-09-08: $1,305 of a $1,600 budget spent, every position
        closed by 12:27, and a restart after that point re-authorised the full
        $1,600. The session log holds nine forced restarts, so this is the
        normal case rather than the unlucky one.

        Seeding from the ledger is what makes the day measured again: the fills
        are on disk, they are the same fills `_note_entry` would have counted,
        and the natural key means replaying them cannot double-count.
        """
        self._unmeasured_days.discard(day)
        self._spend_by_day[day] = max(0.0, float(debit))
        if entries is not None:
            self._entries_by_day[day] = max(self._entries_by_day.get(day, 0),
                                            int(entries))

    def seed_long_term_entries(self, entries: Iterable[tuple[str, dt.datetime]]) -> None:
        """Tell the engine which entries were ``long_term``'s, from the ledger (M-2).

        ``entries`` are ``(contract, fill instant)`` pairs of ``long_term`` BUY fills, the same
        instant ``Position.opened_at`` carries when that fill opened the position. Added, never
        replaced; a naive instant names no session and is ignored (its position stays counted:
        the stricter reading). Called once at boot by ``app._seed_todays_spend`` beside
        :meth:`seed_spend`; a ledger that cannot be read seeds nothing and every closed lot counts.
        """
        for occ, at in entries:
            if isinstance(at, dt.datetime) and at.tzinfo is not None:
                self._long_term_opened.add((str(occ), at))

    def _account_state(self, now: dt.datetime, marks: dict[str, float]) -> AccountState:
        day = market_date(now)
        # **Float cash and float equity, never the book's own.**
        #
        # Every rule that sizes a position reads `AccountState.equity` -- R2's
        # per-position cap, R7's friction budget, R15's exposure ceiling, R1's
        # margin floor -- so a swept profit reaching this field would grow the
        # float by exactly the amount the sweep removed, and the model would be
        # defeated rather than bent. On the operator's own example that is the
        # difference between a $500 float and an $850 one after two winners.
        #
        # `cash` is reduced by the same reserve, and it has to be. Realised
        # profit lands in cash, so a reserve carved out of equity and left in
        # cash would be counted as swept and still be spendable -- and R15 and
        # R16 measure exposure as `equity - cash`, which only stays equal to the
        # marked value of the open positions while both sides move together.
        # Take it out of one and that difference becomes "positions minus
        # reserve", which understates exposure and can go negative.
        cash = self.portfolio.float_cash
        equity = self.portfolio.float_equity(marks)

        # Buying power and maintenance excess are two different broker facts,
        # and they were one expression -- `max(cash, 0.0)` -- passed twice, so
        # R14's second check could not fire unless its first already had.
        #
        # Derived apart now, and they still coincide, deliberately: a long
        # option has no loan value (Reg T grants it none under nine months, and
        # nothing here is held that long), so the maintenance requirement is
        # 100% of its market value and `equity - held_at_market` reduces to
        # cash -- to *float* cash now, on both sides, which is the reading that
        # keeps buying power from spending a reserve that has been swept out of
        # the float. That is a property of a fully paid long-premium book, not an
        # accident of the code, and it stops being true the moment the account
        # holds anything on margin -- at which point both figures must come
        # from the broker's own reported fields rather than from this book.
        #
        # The clamp is the part that was doing harm. Buying power keeps it:
        # nothing can be bought with a negative balance, and no power is not
        # negative power. Maintenance excess keeps its sign, because a deficit
        # reported as zero is a deficit nobody can see.
        #
        # Read **once**. `Portfolio.open_positions` is a fresh read of the
        # published book on every access, so two calls are two instants; the
        # three figures below have to describe the same one or the count, the
        # maintenance excess and the per-contract basis can disagree about a
        # fill that landed between them.
        open_positions = self.portfolio.open_positions
        held_at_market = sum(
            (p.avg_cost if marks.get(p.occ_symbol) is None else marks[p.occ_symbol])
            * 100.0 * p.quantity
            for p in open_positions
        )
        # What R2 needs to cap a *position* rather than an order. The count
        # beside it cannot do this job: positions are keyed on the contract, so
        # a sixth lot of one symbol is still one position, and R2 with nothing
        # but the count let a single contract reach 3.41x its own cap.
        #
        # `cost_basis()` is what the account paid, not the mark -- the same
        # unit as `intent.net_debit`, which is what R2 adds it to. Marking it
        # would let an unrealised loss hand back room to buy more of the thing
        # that is losing, which is the opposite of what a concentration cap is
        # for.
        #
        # This is inside `_account_state`, which the entry loop calls once per
        # candidate and never once per tick, so a lot that fills mid-cycle is
        # in this mapping before the next candidate is judged.
        held_cost_by_occ = {p.occ_symbol: p.cost_basis() for p in open_positions}
        # B3 (28 Oct 2026): the operator's "$2,000 at place" is an envelope on every
        # currently-open long-term lot TOGETHER, not on one contract, so it cannot be read off
        # `held_cost_by_occ` (keyed one symbol at a time) without summing it here -- read fresh
        # for every candidate, exactly like `held_cost_by_occ` itself, never cached once a cycle.
        # LONG-TERM-ONE-SIDE (wave 3, R22): the same lots, in the SAME pass, so the hook is asked once per lot
        # and the cost and the sides cannot describe two different sets of lots.
        long_term_costs: list[float] = []
        long_term_open_rights: set[str] = set()
        for p in open_positions:
            if self._counts_in_the_long_term_envelope(p):
                long_term_costs.append(p.cost_basis())
                long_term_open_rights.add(_open_lot_right(p.occ_symbol))
        long_term_open_cost = sum(long_term_costs)
        return AccountState(
            equity=equity,
            cash=cash,
            buying_power=max(cash, 0.0),
            account_type=self.config.get("account_type", "margin"),
            friction_spent_today=self._friction_other_strategies_see(day),
            open_positions=len(open_positions),
            maintenance_excess=equity - held_at_market,
            trades_today=self.trades_today(now),
            long_term_trades_today=self._long_term_trades_today(now),
            long_term_open_cost=long_term_open_cost,
            long_term_open_rights=frozenset(long_term_open_rights),
            spent_today=self.spent_today(now),
            held_cost_by_occ=held_cost_by_occ,
        )

    # ------------------------------------------------- LONG-TERM-ENTRY-READ (wave 3, plan row 16)
    def _entry_read_mode(self) -> str:
        """``shadow``, ``read``, ``read_resend`` or ``off``: what this process does with a read before a
        ``long_term`` entry.

        Strict on purpose, at the engine as well as at the doors that already validate it
        (:data:`tbot.config.LONG_TERM_ENTRY_READ_MODES`, ``LONG_TERM_ENTRY_READ_PINNED``): only the exact lower-case
        word counts, a missing or unreadable value is ``off``, no reader is ``off``, and anything but the exact
        profile ``paper`` is ``off`` (a missing, mistyped or ``prod`` profile): the second lock behind the pin.
        """
        if self.entry_reads is None or self.config.get("profile") != PAPER:
            return "off"
        mode = self.config.get("long_term_entry_read_mode")
        if type(mode) is str and mode in LONG_TERM_ENTRY_READ_MODES and mode != "off":
            return mode
        return "off"

    def _prune_lost_fresh_entries(self) -> None:
        """Forget the lost fresh entries the adapter no longer holds (the reconcile that opens the cycle settled them),
        so the memory of a settled order does not outlive it. Never raises: a fault leaves the memory as it was."""
        try:
            rereads = getattr(self.broker, "rereads_rather_than_places", None)
            for lost_key in list(self._lost_fresh_entries):
                if rereads is None or not rereads(lost_key):
                    self._lost_fresh_entries.pop(lost_key, None)
        except Exception:
            log.exception("entry read: the lost fresh entries could not be pruned")

    def _lost_fresh_retry(self, intent: OrderIntent, offered_this_tick: set[str]) -> tuple[str, OrderIntent] | None:
        """The lost decision to re-read in place of ``intent``, as ``(its key, its intent)``, or ``None``.

        Called by :meth:`tick` for a ``long_term`` BUY that :meth:`_lost_order_on` held. ``None`` unless this process
        sent an entry on the same contract priced off a fresh read and its ``submit`` raised "outcome unknown"
        (:attr:`_lost_fresh_entries`), the adapter still says that key would only be RE-READ
        (``rereads_rather_than_places``: nothing is placed), and the key was not already offered in this cycle. An
        entry whose key the adapter no longer holds (the reconcile settled it) is forgotten here. Entries priced off
        the chain row keep the old road (their key is the candidate's own: ``_lost_order_on`` lets it through).
        Never raises: a fault holds the candidate, as before."""
        try:
            if not self._lost_fresh_entries or (intent.meta or {}).get("strategy") != LONG_TERM:
                return None
            rereads = getattr(self.broker, "rereads_rather_than_places", None)
            if rereads is None:
                return None
            wanted = {leg.quote.occ_symbol.replace(" ", "").upper() for leg in intent.legs if leg.side is Side.BUY}
            for lost_key, lost_intent in list(self._lost_fresh_entries.items()):
                lost_occ = lost_intent.legs[0].quote.occ_symbol.replace(" ", "").upper()
                if lost_occ not in wanted:
                    continue
                if not rereads(lost_key):
                    self._lost_fresh_entries.pop(lost_key, None)      # settled: nothing left to re-read
                    continue
                if lost_key in offered_this_tick:
                    return None
                return lost_key, lost_intent
        except Exception:
            log.exception("entry read: the lost fresh entry could not be looked up; the candidate stays held")
        return None

    def _entry_is_a_reread(self, key: str) -> bool:
        """Would the adapter, asked to submit this key, only RE-READ a lost order of this very decision? Then
        the candidate goes exactly as it did before the feature, with no read and no new price: a re-struck
        limit has another key and would place a NEW order beside an order that may still be live. ``True`` on an
        adapter that cannot say (unknown is not "no lost order")."""
        ask = getattr(self.broker, "rereads_rather_than_places", None)
        if ask is None:
            return False
        try:
            return bool(ask(key))
        except Exception:
            log.exception("the adapter could not say whether this entry only re-reads a lost order")
            return True

    def _entry_read(self, intent: OrderIntent, snapshot: ChainSnapshot, now: dt.datetime,
                    judge: Callable[[OrderIntent], tuple[RiskDecision, RuleContext]], started: float, *,
                    mode: str, resend: bool, was_reread: bool) -> _EntryRead:
        """LONG-TERM-ENTRY-READ (wave 3, plan row 16, L-C1): read the picked contract once and price the entry
        off the answer, or say why not. Called by :meth:`tick` for a ``long_term`` candidate that every rule
        already allowed on the chain row. **Never raises.**

        ONE request for ONE contract through :attr:`entry_reads` (the shared option window, the shared breaker).
        The answer is judged by :func:`tbot.data.held_read.fresh_entry_quote` (two-sided, stamped, the stamp not
        ahead of the clock, at most the exits' 30 s old at THIS instant, for the SAME contract, newer than the
        chain row). Usable: a fresh quote is built (bid, ask, sizes and stamps from the read; open interest and
        greeks stay the book's), the intent is struck at the fresh ask with its target recomputed, and the whole
        rule set runs AGAIN on a fresh account state (R2, R3, R6, R9, R14, R15, R20, R21, R22 ... judge the price
        that will be paid). Allowed: ``fresh``. Refused: ``refuse``, with the rules' own verdict.

        Not usable (no answer, a breaker, a full window, a stamp too old or in the future, the wrong contract):
        ``book``, the chain row's own intent, as before the feature (the operator's line 58), with one routine
        note. The one answer that is not a failure: the venue answered, freshly, with NO two-sided market. That is
        evidence there is nothing to buy, so it is refused (``refuse``, R3's own words), never priced off the stale
        ask. ``shadow`` records all of it on the order's meta and decides nothing.

        **A re-send** (``resend``): the same, but a read that gives nothing, or a refusal, means no second order
        (a second order at a stale limit is what ``_cancel_remainder`` forbids), and the room and the order-detail
        window are checked again after the read. ``meta.long_term.entry_read`` says everything the decision
        rested on. A fault in this method's own code before a fresh intent exists falls back to the chain row and
        says ``ENTRY READ FAILED``; a fault after it refuses the entry (the order would go out unjudged).
        """
        occ = intent.legs[0].quote.occ_symbol
        book_q = intent.legs[0].quote
        meta = dict(intent.meta or {})
        marker = meta.pop("entry_resend", None) if resend else None
        lt = dict(meta["long_term"]) if isinstance(meta.get("long_term"), dict) else {}
        stamp = getattr(book_q, "quoted_at", None)
        record: dict = {
            "mode": mode, "attempt": 2 if resend else 1, "asked": False, "usable": False, "used": False,
            "why": None, "book_bid": _finite_or_none(book_q.bid), "book_ask": _finite_or_none(book_q.ask),
            "book_quote_age_s": _finite_or_none(intent.quote_age_s),
            "book_stamp": stamp.isoformat() if isinstance(stamp, dt.datetime) else None,
            "requests": 0, "latency_ms": None}
        if isinstance(marker, dict):
            record["resend_of"] = marker.get("of")
            record["first_limit"] = _finite_or_none(marker.get("first_limit"))
        fresh_intent: OrderIntent | None = None

        def with_record(base: OrderIntent) -> OrderIntent:
            return replace(base, meta={**meta, "long_term": {**lt, "entry_read": record}})

        def fallback(why: str, *, note: bool = True, fault: str | None = None) -> _EntryRead:
            record["why"] = why
            text = (f"long_term: entry read gave nothing, priced off the chain row: {occ}: {why}"
                    if note and mode != "shadow" and not resend and fault is None else None)
            return _EntryRead("book", with_record(intent), record, note=text, fault=fault, why=why)

        try:
            if was_reread:
                return fallback("the adapter would only re-read this decision's own lost order",
                                note=False)
            if (self.entry_read_book_source is None or snapshot is None
                    or snapshot.source != self.entry_read_book_source):
                return fallback("the book is not the Webull chain this read is allowed for")
            rules = self.exit_rules
            if rules is None:
                return fallback("no age bound is configured for a read")
            bound = float(rules.trail_max_quote_age_s)
            if not self._in_session(now):
                return fallback("the exchange is not in its regular session")
            need = EXIT_RETRY_MIN_LEFT_S if resend else ENTRY_READ_MIN_LEFT_S
            left = self.deadline_s - (time.monotonic() - started)
            if left < need:
                return fallback(f"{left:.1f}s of the {self.deadline_s:.0f}s cycle left, under the "
                                f"{need:.1f}s a read needs")
            try:
                got = self.entry_reads([occ])
            except Exception as exc:             # the reader never raises; a fake might
                cause = f"{type(exc).__name__}: {exc}"
                if cause not in _ENTRY_READ_FAULTS:
                    _ENTRY_READ_FAULTS.add(cause)
                    log.exception("entry read: the reader raised; the entry is priced off the chain row")
                return fallback(f"the reader raised {type(exc).__name__}",
                                fault=f"ENTRY READ FAILED: {occ}: the reader raised {type(exc).__name__}")
            wall_now = self._wall_now()
            reads = getattr(got, "reads", None)
            read = reads.get(occ) if hasattr(reads, "get") else None
            record["asked"] = bool(getattr(got, "requests", 0)) or read is not None
            record["requests"] = int(getattr(got, "requests", 0) or 0)
            record["latency_ms"] = _finite_or_none(getattr(got, "latency_ms", None))
            if read is not None:
                rq = getattr(read, "quote", None)
                received = getattr(read, "received_at", None)
                stamped = getattr(read, "stamp_at", None)
                record["fresh_bid"] = _finite_or_none(getattr(rq, "bid", None))
                record["fresh_ask"] = _finite_or_none(getattr(rq, "ask", None))
                record["fresh_stamp"] = stamped.isoformat() if isinstance(stamped, dt.datetime) else None
                record["received_at"] = received.isoformat() if isinstance(received, dt.datetime) else None
            verdict = fresh_entry_quote(book_q, read, wall_now, bound)
            record["fresh_age_s"] = _finite_or_none(verdict.age_s)
            log.info("entry read (%s%s): %s chain row ask %s (age %s) -> read ask %s (age %s), %d request(s), %s ms, "
                     "%s%s", mode, ", re-send" if resend else "", occ, record["book_ask"],
                     record["book_quote_age_s"], record.get("fresh_ask"), record["fresh_age_s"], record["requests"],
                     record["latency_ms"], verdict.status,
                     "" if verdict.status == "usable" else f": {verdict.why}")
            if verdict.status == "unusable":
                why = (f"nothing was asked ({got.skipped})"
                       if read is None and getattr(got, "skipped", None) else verdict.why)
                return fallback(why)
            if verdict.status == "no_market":
                record["why"] = verdict.why
                decision = RiskDecision(allowed=False, verdicts=[Verdict.fail("R3", f"{occ} {verdict.why}")])
                text = (None if mode == "shadow" or resend else
                        f"long_term: refused on the fresh quote: {occ}: {verdict.why}")
                if mode == "shadow":
                    record["fresh_allowed"], record["fresh_refusing"] = False, "R3"
                    return _EntryRead("book", with_record(intent), record, why=verdict.why)
                record["used"] = True
                return _EntryRead("refuse", with_record(intent), record, decision=decision, note=text,
                                  why=verdict.why)
            fq = verdict.quote
            record.update(usable=True, why="ok", drift=round(fq.ask - book_q.ask, 6),
                          used=mode != "shadow")
            cost = fq.ask * 100.0
            new_lt = {**lt, "cost": cost, "spread_fraction": fq.spread_fraction,
                      "quote_age_s": verdict.age_s, "quote_stamp": read.received_at.isoformat(),
                      "carried": False}
            fresh_intent = replace(
                intent, legs=[replace(intent.legs[0], quote=fq)], limit_price=fq.ask,
                profit_target=take_profit_fraction(self.config) * fq.ask * 100.0,
                quote_age_s=float(verdict.age_s),
                meta={**meta, "long_term": {**new_lt, "entry_read": record}})
            decision2, ctx2 = judge(fresh_intent)
            codes = ";".join(decision2.reason_codes)
            if mode == "shadow":
                record["fresh_allowed"] = bool(decision2.allowed)
                record["fresh_refusing"] = None if decision2.allowed else codes
                return _EntryRead("book", with_record(intent), record, why="recorded only")
            if not decision2.allowed:
                shown = (f"ask ${fq.ask:.2f} read at {read.received_at.astimezone(ET):%H:%M:%S} ET, "
                         f"chain row ask ${book_q.ask:.2f}, refused by {codes}")
                return _EntryRead(
                    "refuse", fresh_intent, record, decision=decision2, ctx=ctx2,
                    note=None if resend else f"long_term: refused on the fresh quote: {occ}: {shown}",
                    why=f"the fresh quote is refused by {codes}")
            budget: float | None = None
            if resend:
                left2 = self.deadline_s - (time.monotonic() - started)
                if left2 < EXIT_RETRY_MIN_LEFT_S:
                    return _EntryRead("book", intent, record,
                                      why=f"the read left {left2:.1f}s of the cycle, under the "
                                          f"{EXIT_RETRY_MIN_LEFT_S:.1f}s a re-send needs")
                go, budget, why_not = self._retry_submit_budget(left2)
                if not go:
                    return _EntryRead("book", intent, record, why=why_not)
            return _EntryRead("fresh", fresh_intent, record, decision=decision2, ctx=ctx2, budget_s=budget)
        except Exception as exc:
            cause = f"{type(exc).__name__}: {exc}"
            if cause not in _ENTRY_READ_FAULTS:
                _ENTRY_READ_FAULTS.add(cause)
                log.exception("entry read: %s", cause)
            text = f"ENTRY READ FAILED: {occ}: {type(exc).__name__}"
            record["why"] = f"a fault in the entry read ({type(exc).__name__})"
            if fresh_intent is not None:
                # A fresh intent exists and the rules could not judge it: the order would go out unjudged.
                return _EntryRead("refuse", fresh_intent, record, fault=text, why=record["why"])
            return _EntryRead("book", with_record(intent), record, fault=text, why=record["why"])

    def _replace_priced_pair(self, result: CycleResult, new_intent: OrderIntent, decision: RiskDecision) -> None:
        """Put ``(new_intent, decision)`` where this cycle's pair for the same ``long_term`` contract is, so the
        record of the cycle (the prediction row, the refusal rows) says the decision ACTUALLY taken. The pair is
        found by contract and strategy, newest first; with none, it is appended. Never raises."""
        try:
            occ = new_intent.legs[0].quote.occ_symbol
            for index in range(len(result.priced_candidates) - 1, -1, -1):
                old = result.priced_candidates[index][0]
                if ((old.meta or {}).get("strategy") == LONG_TERM
                        and old.legs[0].quote.occ_symbol == occ):
                    result.priced_candidates[index] = (new_intent, decision)
                    return
            result.priced_candidates.append((new_intent, decision))
        except Exception:
            log.exception("entry read: the priced pair could not be replaced; the chain row's pair stays")

    def _resend_not_sent(self, result: CycleResult, occ: str, why: str) -> None:
        """A re-send that was queued or considered and not sent: one routine note with the reason, and the log."""
        text = f"long_term: re-send not sent: {occ}: {why}"
        result.errors.append(text)
        log.info("%s", text)

    def _queue_entry_resend(self, order: PlacedOrder, book_intent: OrderIntent, sent_intent: OrderIntent,
                            record: dict, started: float, result: CycleResult, *, mode: str
                            ) -> OrderIntent | None:
        """LONG-TERM-ENTRY-READ (plan row 16, L-C2): the intent to send ONCE more after a ``long_term`` entry the
        venue finished CANCELLED with no fill, or ``None``. **Never raises.** It reverses "cancelled, not chased"
        (:meth:`_cancel_remainder`) for this one case, because the limit is struck from a fresh read.

        Returned only in mode ``read_resend`` and only when ALL hold, asked in this order (each refusal is a
        routine note ``long_term: re-send not sent: <why>``, except the first three, which are silent because
        nothing was cancelled): the first order came back TERMINAL, CANCELLED, with no fill and no venue
        refusal (a rejection, an expiry, a partial fill, an exception and an unconfirmed cancel never reach a
        re-send: ``submit`` raises for the last, and ``_lost_order_on`` holds the contract); this was the first
        attempt; it was priced off a usable fresh read; the cycle has :data:`EXIT_RETRY_MIN_LEFT_S` left; the
        venue's order-detail window can hold the smallest re-send (:meth:`_retry_submit_budget`, the reading
        the exit retry is gated on: the sandbox allows 30 calls per 60 s); and a SECOND LOOK at the first order
        (``broker.get_order``) still shows it terminal, CANCELLED, with no fill. The returned intent is the
        chain row's own intent with a marker; the loop takes it through every gate again (cool-offs, tier, a
        fresh account state, a new read, a new ``evaluate``, a new key, the lost-order check, the budget).
        At most :data:`LONG_TERM_ENTRY_RESENDS`: the marker makes a second pass a re-send, and a re-send never
        queues another."""
        try:
            if mode != "read_resend" or (book_intent.meta or {}).get("strategy") != LONG_TERM:
                return None
            if LONG_TERM_ENTRY_RESENDS < 1 or isinstance((book_intent.meta or {}).get("entry_resend"), dict):
                return None
            if (not order.is_terminal or order.fills or order.status is not OrderStatus.CANCELLED
                    or order.reject_reason):
                return None
            occ = book_intent.legs[0].quote.occ_symbol
            if not (record.get("used") is True and record.get("usable") is True):
                self._resend_not_sent(result, occ, "the first order was priced off the chain row, and a second "
                                                   "order at a stale limit is not sent")
                return None
            left = self.deadline_s - (time.monotonic() - started)
            if left < EXIT_RETRY_MIN_LEFT_S:
                self._resend_not_sent(result, occ, f"{left:.1f}s of the {self.deadline_s:.0f}s cycle left, "
                                                   f"under the {EXIT_RETRY_MIN_LEFT_S:.1f}s a re-send needs")
                return None
            go, _budget, why_not = self._retry_submit_budget(left)
            if not go:
                self._resend_not_sent(result, occ, why_not)
                return None
            try:
                again = self.broker.get_order(order.order_id)
            except Exception as exc:
                self._resend_not_sent(result, occ, f"the second look at the first order failed "
                                                   f"({type(exc).__name__})")
                return None
            if (again is None or not again.is_terminal or again.fills
                    or again.status is not OrderStatus.CANCELLED):
                shown = ("could not be read" if again is None else
                         again.status.value + (" and holding a fill" if again.fills else ""))
                self._resend_not_sent(result, occ, f"the second look shows the first order {shown}")
                return None
            return replace(book_intent, meta={**(book_intent.meta or {}),
                                              "entry_resend": {"of": order.order_id,
                                                               "first_limit": sent_intent.limit_price}})
        except Exception:
            log.exception("entry re-send: could not be queued; the next cycle re-proposes as it always did")
            return None

    def _gate_first_on(self) -> bool:
        """Is the gate-first record on for this process? Strict on purpose, at the engine as well as at the doors
        that already validate it (``config.LONG_TERM_GATE_FIRST_PINNED``): the switch must BE ``True`` (a ``1`` or
        ``"true"`` is not) and the profile must BE ``paper`` (a missing, mistyped or ``prod`` profile is not): the
        second lock behind the pin."""
        cfg = self.config
        return (cfg.get("long_term_gate_first_shadow_enabled") is True
                and cfg.get("profile") == PAPER)

    def _gate_first_look(self, seed, result: CycleResult, now: dt.datetime, started: float) -> None:
        """LONG-TERM-GATE-FIRST-SHADOW (wave 3, plan row 17): what would a gate-first picker have picked?

        Called ONCE, after the entry loop, by :meth:`tick`. ``seed`` is the first priced ``long_term``
        candidate with its decision and the :class:`RuleContext` the verdict was struck on, or ``None``. The
        alternatives the proposer ranked are walked in the live picker's own order with the SAME ``evaluate``
        on that SAME context (the alternatives are alternatives to one decision, so one account state is the
        true basis), each stamped with this cycle's clock as the live candidate was; the first allowed one, or
        why the walk stopped, becomes :attr:`CycleResult.long_term_gate_first`.

        **Never a decision.** Pure reads: no order, no key, no venue read, no write. Nothing goes into
        ``priced_candidates``, ``decisions`` or ``errors``, so no refusal row, no ``long_term_prediction`` row and
        no cycle text can come of an alternative. The carrier is always released first. **Never raises**: a fault
        logs its cause once per process and writes no partial record; the live decision was struck before this
        runs.
        """
        carrier, result.long_term_alternatives = result.long_term_alternatives, None
        if seed is None or carrier is None or not self._gate_first_on():
            return
        try:
            live, decision, ctx = seed
            picked, rank, examined, end, blockers = live, 1, 0, "skipped", {}
            if not decision.allowed:
                deadline_at = started + self.deadline_s - GATE_FIRST_DEADLINE_MARGIN_S
                outcome = walk_alternatives(
                    carrier.intents,
                    lambda alt: evaluate(replace(alt, submitted_at=now), ctx),
                    may_continue=lambda: time.monotonic() <= deadline_at)
                examined, end, blockers = outcome.n_examined, outcome.walk_end, outcome.blockers
                picked = None if outcome.first is None else carrier.intents[outcome.first]
                rank = None if outcome.first is None else outcome.first + 2
            quote = None if picked is None else picked.legs[0].quote
            meta = (picked.meta or {}).get("long_term") if picked is not None else None
            meta = meta if isinstance(meta, dict) else {}
            age = None if picked is None else picked.quote_age_s
            ask = None if quote is None else quote.ask
            tier, carried = meta.get("book_tier"), meta.get("carried")
            result.long_term_gate_first = GateFirstLook(
                cycle_at=result.at, market_date=market_date(result.at),
                direction=(live.meta or {}).get("direction"),
                live_occ=live.legs[0].quote.occ_symbol, live_allowed=bool(decision.allowed),
                live_refusing=None if decision.allowed else ";".join(decision.reason_codes),
                n_ranked=carrier.ranked_total, n_examined=examined,
                first_allowed_occ=None if quote is None else quote.occ_symbol,
                first_allowed_rank=rank,
                first_allowed_ask=ask if isinstance(ask, (int, float)) and math.isfinite(ask) else None,
                first_allowed_quote_age_s=(
                    float(age) if isinstance(age, (int, float)) and math.isfinite(age) else None),
                walk_end=end,
                first_allowed_book_tier=tier if isinstance(tier, str) else None,
                first_allowed_carried=carried if isinstance(carried, bool) else None,
                examined_blockers=dict(blockers))
        except Exception as exc:
            cause = f"{type(exc).__name__}: {exc}"
            if cause not in _GATE_FIRST_FAULTS:
                _GATE_FIRST_FAULTS.add(cause)
                log.exception("gate-first record: %s. The live decision is unchanged and no record is "
                              "written this cycle", cause)

    def _friction_other_strategies_see(self, day: dt.date) -> float:
        """The day's friction R7 compares a candidate's round trip against.

        The book's whole tally (``Portfolio.friction_spent``), less -- ONLY while
        ``paper_friction_budget_enabled`` is off on a paper profile (:func:`tbot.config.paper_r7_off`)
        -- the friction of the ``long_term`` lots R7 no longer judges (:attr:`_r7_exempt_friction`).
        With the switch on (the rollback, and every prod profile) this is exactly the old shared
        budget. Floored at zero: a tally that could not be matched to the book never makes the
        budget larger than the book's own."""
        spent = self.portfolio.friction_spent(day)
        if paper_r7_off(self.config):
            spent -= self._r7_exempt_friction.get(day, 0.0)
        return max(0.0, spent)

    def seed_r7_exempt_friction(self, day: dt.date, friction: float) -> None:
        """Tell the engine what an earlier process's ``long_term`` fills already added to ``day``'s
        friction tally (read from the ledger at boot, like :meth:`seed_spend`). Never lowers a tally
        this process already holds."""
        self._r7_exempt_friction[day] = max(self._r7_exempt_friction.get(day, 0.0),
                                            max(0.0, float(friction)))

    def _book_order(self, order: PlacedOrder, *, r7_exempt: bool) -> int:
        """``Portfolio.apply_order``, noting what it added to the day's friction tally when the
        order is a ``long_term`` one (``r7_exempt``): the difference in the book's tally, by day,
        so the figure is exactly what the book added, whatever the fills carried. Idempotent as
        ``apply_order`` is (a fill already booked adds nothing, so notes nothing)."""
        before = dict(self.portfolio.friction_by_day) if r7_exempt else None
        booked = self.portfolio.apply_order(order)
        if before is not None:
            self._note_r7_exempt_friction(before)
        return booked

    def _note_r7_exempt_friction(self, before: dict[dt.date, float]) -> None:
        after = self.portfolio.friction_by_day
        for day, total in after.items():
            added = total - before.get(day, 0.0)
            if added > 0.0:
                self._r7_exempt_friction[day] = self._r7_exempt_friction.get(day, 0.0) + added

    def _long_term_trades_today(self, now: dt.datetime) -> int:
        """R20's own counter (LONG-TERM, 27 Oct 2026): entries the long-term strategy has filled
        today, read fresh for every candidate exactly as :meth:`trades_today` already is.

        ``0`` with no hook wired (the strategy off, or a hand-built engine) and ``0`` on a
        producer that raises -- never a refusal nothing measured.
        """
        hook = self.long_term_trades_today_fn
        if hook is None:
            return 0
        try:
            value = hook(now)
        except Exception:
            log.exception("long-term trades-today producer failed; counted as 0 this candidate")
            return 0
        return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 \
            else 0

    # ---------------------------------------------------------- the day's spend
    def spent_today(self, now: dt.datetime) -> float | None:
        """Premium paid to open positions on this Eastern market date.

        What the operator's ``daily_trading_budget`` is about, and what R16 was
        missing: with nothing supplying it the rule fell back to
        ``equity - cash``, which is mark-to-market exposure. On the live book
        for 2026-09-08 that read $0 an hour after $1,305 of a $1,600 budget had
        been spent and closed, so the day's budget could be spent over again
        every time the exits ran.

        ``None`` when it cannot be measured -- see :meth:`_observe_day`. Unknown
        is not zero, and a zero here would hand back a whole budget nobody
        measured.
        """
        day = market_date(now)
        self._observe_day(day)
        if day in self._unmeasured_days:
            return None
        return self._spend_by_day.get(day, 0.0)

    def trades_today(self, now: dt.datetime) -> int:
        """Entries opened today, for the operator's trade-count limit.

        Two counts, and the larger, because neither is complete alone.

        The **book** count is positions whose ``opened_at`` is today. It
        survives a restart, since the book is replayed from the ledger, but
        positions are keyed by contract: buy a contract, exit it on the
        two-hour timer, buy it again, and the book still holds one position. On
        one underlying with a handful of affordable, liquid, in-band contracts,
        re-entering the same one the same session is ordinary, and counted that
        way ten round trips are one trade and ``max_trades_per_day`` cannot
        bind.

        The **process** count is entries this engine has filled today. It counts
        repeats correctly and knows nothing about what an earlier process did.

        The larger of the two is the best lower bound available here. A count
        that is right in both directions needs the day's entries in the store,
        which is where the ledger already writes; this is not it, and it is
        never smaller than what the book alone reported.

        Exits are deliberately not counted. The limit restrains new risk, and
        the exit path is not gated by it at all -- refusing to close a position
        because the day's trade count was reached is how a small loss becomes
        the whole position.
        """
        day = market_date(now)
        self._observe_day(day)
        return max(len(self._opened_on(day)), self._entries_by_day.get(day, 0))

    def _opened_on(self, day: dt.date) -> list[Position]:
        """Positions the book says were opened on ``day``, Eastern.

        **A long-term lot is excluded (F1 fix, 28 Oct 2026).** This feeds :meth:`trades_today`
        (the OTHER proposers' Friday-mode count) and :meth:`_observe_day` (which marks a day
        "unmeasured" for R16's budget when the book already holds something the process did
        not see fill) -- a long-term lot has its OWN counter (R20, ``LongTermLog.fires_on``)
        and must not be counted here twice, in EITHER direction: not as a Friday-mode trade
        the drive or MACD/RSI used up, and not as an "inherited position" that degrades R16's
        exposure measurement for them after a restart. ``self._is_long_term_lot`` is the SAME
        hook the exit dispatch already uses, so "is this lot long-term" has exactly one answer
        across this engine.
        """
        out = []
        for p in self.portfolio.positions.values():
            if self._is_long_term_lot(p):
                continue
            at = p.opened_at
            if at is None:
                continue
            if (p.occ_symbol, at) in self._long_term_opened:
                # A long_term position, OPEN OR CLOSED (M-2): the hook above answers for an open
                # lot only, and the book keeps a closed position with its `opened_at`.
                continue
            if at.tzinfo is None:
                # A naive stamp belongs to no session and cannot be assigned to
                # one. Counted as today's rather than dropped: that makes the
                # day's spend unknown and the trade count higher, and both are
                # the direction that restrains trading rather than loosens it.
                log.error("position %s has a naive opened_at (%s); counted "
                          "against today", p.occ_symbol, at)
                out.append(p)
            elif market_date(at) == day:
                out.append(p)
        return out

    def _chain_due(self, now: dt.datetime, *, market_open: bool) -> bool:
        """Should the option book be refetched this cycle?

        Always, while the market is open -- every price in the system comes from
        this book and a stale one is the most expensive thing here.

        While it is SHUT, at most every `closed_chain_poll_s`. The book is
        frozen: measured after the 2026-09-18 close, eight consecutive snapshots
        carried the identical `spot 364.37`, and the open interest behind the
        gamma figures is T-1 regardless. Re-reading it every sixty seconds spent
        ~88,000 requests across a weekend to learn nothing.

        Never raises: a backoff that could fail the cycle would be a new way to
        stop trading, so anything unexpected answers "yes, fetch".
        """
        try:
            if market_open:
                return True
            every = float(self.closed_chain_poll_s or 0.0)
            if every <= 0:
                return True
            last = self._last_chain_at
            if last is None:
                # First cycle of this process. Fetch once so the page has a
                # book and the ladder has something to assess.
                return True
            return (now - last).total_seconds() >= every
        except Exception:
            log.exception("chain backoff failed; fetching rather than skipping")
            return True

    def _observe_day(self, day: dt.date) -> None:
        """Open the day's spend ledger, or mark the day unmeasurable.

        The counter lives in memory, so it cannot see what an earlier process
        spent. If the book already shows a position opened today the first time
        this day is looked at, that money was spent by a process that is gone:
        the day is recorded as unmeasured, ``spent_today`` returns ``None``, and
        R16 keeps enforcing exposure while saying that is what it measured.

        A restart therefore tightens the gate rather than resetting it, which is
        the safe direction: the alternative is a fresh budget every crash.
        """
        if day in self._spend_by_day or day in self._unmeasured_days:
            return
        inherited = self._opened_on(day)
        if inherited:
            self._unmeasured_days.add(day)
            log.warning(
                "the book already holds %d position(s) opened on %s, from "
                "before this process started: today's spend is unknown, so "
                "R16 falls back to open exposure", len(inherited), day)
        else:
            self._spend_by_day[day] = 0.0

    def _record_entry(self, order: PlacedOrder, now: dt.datetime) -> None:
        """Charge a filled entry against the day, as it is spent.

        Called before the book is touched, so the day is opened while the book
        still shows what an earlier process left rather than what this order is
        about to add.

        An order that filled nothing spent nothing and is not a trade: an entry
        that never reached the market is re-proposed next cycle through every
        gate, and counting it would spend a budget on an order that does not
        exist.

        **Idempotent on the fill key, exactly as the book is.**
        ``_idempotency_key`` is deterministic in the market date, the legs, the
        size and the limit to two decimals, and ``_attempt_settled`` only
        advances the attempt counter when an order was terminal *without*
        fills. So a re-proposal that lands on an identical limit gets the
        already-filled order handed straight back by ``submit``;
        ``Portfolio.apply_order`` dedupes it away on the same keys, and this
        charged the day's spend and the trade count a second time for a
        position the book never opened. Two counters disagreeing with the book
        they are meant to describe, in the direction that shuts R16 and the
        trade limit early.

        This runs *before* ``apply_order``, so a fill the book already holds is
        by construction one that has been charged before.

        **A long-term fill (LONG-TERM, 27 Oct 2026; F1 fix, 28 Oct 2026) charges neither
        counter here.** R16's carve-out (``rules.r16_operator_limits``) already keeps the
        OTHER proposers' ``max_trades_per_day``/``daily_trading_budget`` from refusing a
        long-term candidate, and R20 (``ctx.account.long_term_trades_today``, read from
        ``tbot.paper_trading.storage.long_term_log.LongTermLog.fires_on``) is this strategy's OWN,
        independent daily cap -- but before this fix, the fill STILL ran through
        ``_charge_entry`` below and landed in ``_entries_by_day``/``_spend_by_day``, which
        feed ``AccountState.trades_today``/``spent_today``, which every OTHER proposer's R16
        check reads. An independent verifier's run (``docs/audit/fix-INTEGRATION-FINAL-
        verify.md``, F1) measured this directly: two $500 long-term fills left
        ``trades_today`` at 7 where only 5 drive fills had actually happened, costing the
        drive 2 of its 15 daily slots and 2 of 12 possible dollar-budget fills -- directly
        against the operator's stated reason for reverting the one-trade cap
        ("try multiple different strategies at a time"). The direction was always safe (it
        only ever restrained the OTHER proposers, never loosened anything), which is why the
        independent verifier rated it non-blocking rather than a blocking item -- but it was
        never what ``docs/long-term.md``, this engine's own module docstring and CLAUDE.md
        claimed ("a long-term fill does not consume... the other proposers' one trade a
        day, in either direction").
        """
        if (order.intent.meta or {}).get("strategy") == LONG_TERM:
            # Remembered before the early return (M-2): `_opened_on` skips this position even
            # after it is sold, which the `long_term_lot` hook (an OPEN lot only) cannot say.
            for f in order.fills:
                if f.quantity > 0 and isinstance(f.filled_at, dt.datetime):
                    self._long_term_opened.add((f.occ_symbol, f.filled_at))
            return
        # By prefix: `apply_order` books under `"{key}:{i}:{quantity:g}"` now,
        # not the bare `"{key}:{i}"`. See `Portfolio.apply_order`.
        debit = sum(f.price * 100.0 * f.quantity
                    for i, f in enumerate(order.fills)
                    if f.quantity > 0
                    and not self.portfolio.booked_under(
                        f"{order.idempotency_key}:{i}"))
        self._charge_entry(debit, market_date(now))

    def _charge_entry(self, debit: float, day: dt.date, *,
                      count_trade: bool = True) -> None:
        """Put one entry's premium on one Eastern day's ledger.

        Split out of :meth:`_record_entry` so venue fill discovery can charge a
        fill against the day it was actually filled rather than against the
        clock -- the venue's order history can report an order from a previous
        session, and spending today's budget on it would be an error in the
        loosening direction on whichever day it *did* belong to.
        """
        if debit <= 0:
            return
        self._observe_day(day)
        if count_trade:
            self._entries_by_day[day] = self._entries_by_day.get(day, 0) + 1
        if day not in self._unmeasured_days:
            self._spend_by_day[day] = self._spend_by_day.get(day, 0.0) + debit

    def _idempotency_key(self, intent: OrderIntent, now: dt.datetime, *,
                         kind: str = "entry",
                         round_trip: dt.datetime | None = None) -> str:
        """Deterministic from the decision, not from the clock.

        It used to carry the wall-clock minute, which made it inert. Cycles run
        at a fixed 60-second cadence, so consecutive ticks always fall in
        different minutes: one unchanged proposal produced 20 distinct keys
        across 20 cycles, the dedupe in ``Broker.submit`` was unreachable on the
        only path that reaches it, and the key could not prevent the duplicate
        it exists to prevent.

        What identifies a decision is the session it was made in, the contracts,
        the size and the limit. The session is the **market** date: at 21:34
        Eastern the UTC date is already tomorrow, so a UTC stamp would split one
        evening's trading in two.

        ``#n`` is the attempt. It is what separates a retry from a fresh
        decision, and without it the key would be too sticky to live with: an
        exit that does not reach the market is cancelled at the end of the cycle
        and re-proposed next cycle from the position that is still open, and if
        the bid has not moved that proposal is identical -- so a key derived
        from content alone would hand back the cancelled order for ever and the
        position could never be closed. See :meth:`_attempt_settled` for when it
        advances.

        The counter lives in memory and dies with the process, which is the
        behaviour a restart wants: after a crash between submitting and
        recording, the re-proposal reuses the key the lost order carried and the
        venue returns that order instead of creating a second one.

        ``round_trip`` is the ``opened_at`` of the position an exit closes. A
        filled exit keeps its key for the session, which is right for the
        position it closed and was wrong for the next one: buy, exit at $1.00,
        buy the same contract back, and the second stop at $1.00 carried the
        first's key, so ``submit`` handed back the morning's FILLED order and
        placed nothing, ``apply_order`` booked nothing, and the exit logged
        "closed" with the position still open (BLIND-RUN-A 2026-09-22,
        survivors 1 and 21). The opening fill's time is what separates the
        two, and it survives a restart: ``rebuild_portfolio`` replays the same
        opening fill and sets the same ``opened_at``, so a re-proposal after a
        crash still reuses the lost order's key. Normalised to UTC so a zone
        spelled differently on replay is the same instant and the same key.
        ``None`` -- a position replayed from a ledger that never recorded one
        -- leaves the key exactly as it was.
        """
        legs = "|".join(
            f"{leg.quote.occ_symbol}:{leg.side}:{leg.ratio}" for leg in intent.legs
        )
        decision = (f"{kind}|{market_date(now)}|{legs}"
                    f"|{intent.quantity}|{intent.limit_price:.2f}")
        if round_trip is not None:
            decision += f"|{round_trip.astimezone(dt.UTC).isoformat()}"
        return f"{decision}#{self._attempts.get(decision, 0)}"

    def _attempt_settled(self, key: str, order: PlacedOrder) -> None:
        """Retire the key when the venue finished with it and nothing filled.

        An order that filled, wholly or partly, has spent its decision: a
        content-identical proposal on a later cycle is the duplicate the key
        exists to refuse, so it must keep colliding.

        An order the venue finished *without* filling has spent nothing, and the
        next proposal is a new decision rather than a retry of that one.

        An order whose outcome is unknown -- ``submit`` raised, so there is no
        order to pass here at all -- retires nothing. That is precisely what
        makes the retry reuse the key.
        """
        if order.is_terminal and not order.fills:
            self._retire_attempt(key)

    def _not_this_cycles_order(self, order: PlacedOrder) -> str | None:
        """Why an entry ``submit`` returned is not an order placed this cycle.

        ``None`` means report it. A sentence means it goes to the cycle's
        errors instead of ``result.orders``. Two cases, and both leave the
        venue and the book exactly as they were:

        * **Finished with nothing filled** -- REJECTED, or cancelled unfilled.
          It bought nothing, so it is a refusal, and the venue's own
          ``reject_reason`` is the part an operator needs.
        * **Handed back by the venue's dedupe.** ``_attempt_settled`` keeps a
          filled decision's key for the session, so an identical re-proposal
          gets the already-filled order back and nothing is placed. Recognised
          by every one of its fills already being in the book under the key
          ``Portfolio.apply_order`` books it with. That is also why a fill lost
          to a crash still reports: the book does not hold it yet.

        Must be asked **before** ``apply_order``, and never raises: it sits
        inside the submit ``try``, where an exception would skip the booking
        of a real fill. A failure reports the order, which is what this code
        did before it existed.
        """
        try:
            occ = order.intent.legs[0].quote.occ_symbol
            if order.is_terminal and not order.fills:
                why = f": {order.reject_reason}" if order.reject_reason else ""
                return (f"{occ}: the entry filled nothing -- the venue "
                        f"finished it {order.status.value}{why}; nothing was "
                        f"bought")
            # By prefix, for the same reason as `_charge_the_entry` above:
            # `apply_order` books under a key qualified by quantity now.
            if order.fills and all(
                    self.portfolio.booked_under(f"{order.idempotency_key}:{i}")
                    for i in range(len(order.fills))):
                return (f"{occ}: not bought again -- this identical contract, "
                        f"size and limit already filled this session as order "
                        f"{order.order_id}, and the venue handed that order "
                        f"back; nothing was placed")
        except Exception:
            log.exception("could not classify the order submit returned; it "
                          "is reported as placed")
        return None

    def _retire_attempt(self, key: str) -> None:
        """Advance the attempt for ``key``'s decision, so the next key differs."""
        decision = key.rsplit("#", 1)[0]
        self._attempts[decision] = self._attempts.get(decision, 0) + 1


def _expiry_from_occ(symbol: str) -> dt.date:
    """Expiry from an OCC symbol, used when the chain no longer carries it.

    A contract can vanish from the snapshot while still being held — it is the
    delisted and the deep out-of-the-money ones that disappear first, which are
    exactly the positions most in need of an exit.
    """
    body = symbol[-15:]
    return dt.datetime.strptime(body[:6], "%y%m%d").date()
