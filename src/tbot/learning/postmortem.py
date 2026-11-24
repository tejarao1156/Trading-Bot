"""Why a closed trade made or lost money, split into legs that add to the ledger.

**Display only.** Nothing that trades reads this module or the table it fills
(``tests/test_a_postmortem_row_was_written_twice_or_overwritten.py`` scans the
trading path for both names). It describes a trade that has already closed.

A closed Webull round trip is explained from the option book recorded at each
fill, by pure code. The legs are dollars to the holder of the whole position
(``100 x quantity`` shares); positive means made money::

    gross = move + decay + volatility + spread + venue_fill + unexplained

======================  ====================================================
move                    ``0.5 (delta_in + delta_out) (S_out - S_in) scale``
decay                   ``0.5 (theta_in + theta_out) (elapsed / 86,400) scale``
volatility              ``0.5 (vega_in + vega_out) (iv_out - iv_in) 100 scale``
spread                  ``-((ask_in - mid_in) + (mid_out - bid_out)) scale``
venue_fill              ``((ask_in - paid) + (sold - bid_out)) scale``
unexplained             ``(mid_out - mid_in) scale - (move + decay + vol)``
======================  ====================================================

``S`` is the stock's own print in the book row (``underlying_last``). Theta is
per CALENDAR day: measured on this vendor over 24 (day x hold) cells, the time
leg is 0.81-1.14 times vendor theta on a calendar clock, and the trading-day
clock double-counts intraday decay (median error growing from $0.36 at five
minutes to about $21 at five hours). OIC itself says there is no industry-wide
decay convention, so this is a property of the vendor to be re-measured, not
assumed.

**Unknown is None with a stated reason, never zero and never an estimate.** An
unknown leg stays inside ``unexplained`` and is never spread across the others
(rescaling the known legs to absorb it would invent a precision nobody
measured). A snapshot is usable only from its own timestamps, so a quote that
did not exist yet never prices a fill that already happened. **Each stamp is
compared with a stamp of its own clock (HOST-CLOCK, 24 Nov 2026).** The fill's
stamp is the VENDOR's clock. A ``webull_chain`` row has three stamps and they are
not one clock: ``quoted_at`` is the vendor's quote time, ``ingest_ts`` is the HOST's
(when the chain arrived), and ``snapshot_ts`` is the MEDIAN of the hot rows' vendor
quote times (``data/webull_chain.py``), so it is the vendor's too and sits about
18 s behind ``ingest_ts``; only a book with no vendor stamp at all falls back to
``snapshot_ts = ingest_ts``. With no send time the old rule holds: all three stamps
must be at or before the fill stamp, which is right for the two vendor stamps and
wrong for ``ingest_ts`` whenever the host clock leads the vendor's. On 23 Nov 2026 it
led by about 7.9 s, and the row an order was priced from, ingested before the send,
read as "later than the fill" and was refused. With the order's host SEND time
(:attr:`Fill.host_sent_at`): ``ingest_ts`` (host) must be at or before the send
time, ``quoted_at`` (vendor) at or before the vendor fill stamp, and ``snapshot_ts``
at or before the LATER of the two (it is the vendor's stamp, or the host's in the
fallback, so it is never refused for the other clock's lead; the ingest fence is the
one that says the row was in the bot's hands before the order went out). A host
stamp is never compared with a vendor stamp to REFUSE a row. Buy at the ask, sell at
the bid. A naive datetime is a programming error and raises; nothing else raises on
data.

No I/O, no clock, no network: data in, a :class:`PostMortem` out. Replay
(``rebuild_portfolio``) never calls it.
"""

from __future__ import annotations

import datetime as dt
import math
import re
import statistics
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from itertools import pairwise
from typing import Any

from tbot.compute.timeto import market_date, years_to_expiry
from tbot.learning.money_confidence import FLOOR_DAYS

__all__ = [
    "BOOK_SOURCE_FOR_VENUE",
    "COMPLETE",
    "DEFAULT_MAX_GAP_S",
    "METHOD_VERSION",
    "MIN_RETURNS",
    "NOISE_USD",
    "PARTIAL",
    "UNAVAILABLE",
    "UNEXPLAINED_P90_USD",
    "USE_HOST_SEND_TIME",
    "VALIDATED_MAX_HOLD_S",
    "BookRow",
    "Fill",
    "PostMortem",
    "aggregate",
    "bar_age_s_from_headline",
    "bundles",
    "entry_conditions",
    "explain",
    "pick_snapshot",
    "reading",
    "realised_vol_from_spots",
    "trip_keys",
    "usable_at",
]

METHOD_VERSION = "pm1"
"""Rows of two method versions are never pooled.

It stays ``pm1`` through HOST-CLOCK (24 Nov 2026): the legs and their formulas did not change, and at least five
reads of ``trade_postmortem`` carry no method-version filter (``research/eod_review.py`` twice,
``shadow_learning/rules/research/parity.py``, ``llm/daily_review_inputs.py`` and the view ``long_term_trades`` in
``storage/db.py``; ``scripts/param_evidence_report.py`` reads the column and skips other versions), so a ``pm2``
would write a second row for every trip and each of them would count every trip twice."""

USE_HOST_SEND_TIME = True
"""The one-edit rollback of HOST-CLOCK (24 Nov 2026). True: a fill that carries its order's host send time
(:attr:`Fill.host_sent_at`) is judged by the send-time rule (see :func:`usable_at`). False: the send time is
ignored here and never read by the writer, and every fill is judged by the old rule, stamp against stamp.
A module constant: no setting, no ``TBOT_*`` variable. Display only (nothing that trades reads this module)."""

CALENDAR_DAY_S = 86_400.0
"""Theta is per calendar day on this vendor (measured, see the module docstring)."""

MULT = 100.0

NOISE_USD = 1.0
"""Per contract. A leg smaller than this is inside the measured noise floor.

Measured, not argued: the median |unexplained| of the same decomposition applied
to contracts nobody traded is $0.66-1.37 at every hold from 5 minutes to 5 hours
(24 day x hold cells over 4 Webull days, 41-76 contracts and 1,314-16,911
overlapping pairs per cell). A description of four days: re-measure before
changing it."""

UNEXPLAINED_P90_USD = 3.5
"""Per contract. Above this the unexplained line is itself worth a warning; the
largest p90 of |unexplained| over the 24 measured cells was $3.45."""

VALIDATED_MAX_HOLD_S = 300 * 60.0
"""The noise floor was measured on holds up to 300 minutes. Beyond that the legs
are shown, flagged ``partial``, not vouched for."""

DEFAULT_MAX_GAP_S = 120.0
"""Two cycles at the 60 s cadence: how long before a fill the quote may have been
true. The writer passes ``TOUCH_GAP_CYCLES x cycle_seconds()`` from
``storage.trades``, the rule the ledger's own touch uses; this default is only
the value for a caller that says nothing."""

MIN_RETURNS = 30
"""Thirty observations minimum (CLAUDE.md section 5): a realised volatility built
on fewer one-minute returns is a description, not a measurement."""

BOOK_SOURCE_FOR_VENUE = {"webull": "webull_chain"}
"""The only venue with a recorded book of its own prices. Sources are never
blended: a delayed Cboe/Nasdaq book is not the state of the market at a fill."""

COMPLETE = "complete"
PARTIAL = "partial"
UNAVAILABLE = "unavailable"


@dataclass(frozen=True, slots=True)
class BookRow:
    """The columns of ONE recorded option-book row that the post-mortem reads."""

    occ_symbol: str
    snapshot_ts: dt.datetime
    quoted_at: dt.datetime
    bid: float | None = None
    ask: float | None = None
    mid: float | None = None
    iv: float | None = None
    delta: float | None = None
    gamma: float | None = None
    theta: float | None = None
    vega: float | None = None
    underlying_last: float | None = None
    source: str = ""
    iv_known: bool | None = None
    vega_known: bool | None = None
    ingest_ts: dt.datetime | None = None


@dataclass(frozen=True, slots=True)
class Fill:
    """One execution as the ledger recorded it."""

    price: float
    fees: float
    at: dt.datetime
    """The fill's own stamp: the VENDOR's clock (``filled_time_at``)."""
    host_sent_at: dt.datetime | None = None
    """When this process sent the order, by the HOST's clock (``order_events`` payload
    ``timing.sent_at``). The earliest host instant the fill can have. ``None`` for an order this process
    did not send (a discovered one), an order recorded before the wave-2 go-live, the simulator, and a
    stamp the writer did not trust: the old rule then runs. Unknown is not a time."""


@dataclass(frozen=True, slots=True)
class PostMortem:
    """One closed round trip, explained or not, with every reason it is not."""

    status: str                      # complete | partial | unavailable
    why: tuple[str, ...]             # every reason a leg or the whole is unknown
    quantity: int
    gross: float                     # (sold - paid) x 100 x quantity, from the ledger's prices
    fees: float
    net: float
    move_usd: float | None = None
    volatility_usd: float | None = None
    decay_usd: float | None = None
    spread_usd: float | None = None
    venue_fill_usd: float | None = None
    unexplained_usd: float | None = None
    """What is left: the change in mid the Greeks did not explain PLUS the dollars
    of any leg that is None. Never smaller than the truth, never spread."""
    identity_error: float | None = None
    d_mid: float | None = None
    spot_in: float | None = None
    spot_out: float | None = None
    iv_in: float | None = None
    iv_out: float | None = None
    delta_in: float | None = None
    gamma_in: float | None = None
    theta_in: float | None = None
    vega_in: float | None = None
    """The entry-time raw Greek reading (RAW-GREEKS-DAILY-REVIEW, 9 Nov 2026) --
    never estimated, never spread like a leg: ``None`` exactly when the entry
    book row did not carry it, the same ``_num``-is-None-safe pattern ``iv_in``
    above already uses. Display only, like every other field here: nothing that
    trades reads this value. Exit-side companions (``delta_out``/``gamma_out``/
    ``theta_out``/``vega_out``) are deliberately not added: the one caller that
    reads these (the daily review's open discussion) only ever asks for the
    reading AT ENTRY ("what made this fire"), never a mid-trip or exit Greek."""
    mid_in: float | None = None
    mid_out: float | None = None
    elapsed_book_s: float | None = None
    entry_gap_s: float | None = None
    exit_gap_s: float | None = None
    entry_snapshot_ts: dt.datetime | None = None
    exit_snapshot_ts: dt.datetime | None = None
    entry_quoted_at: dt.datetime | None = None
    exit_quoted_at: dt.datetime | None = None
    book_source: str | None = None
    same_snapshot: bool = False


# ------------------------------------------------------------------ plumbing
def _aware(t: dt.datetime, name: str) -> None:
    if t.tzinfo is None:
        raise ValueError(
            f"{name} is a naive datetime: a timestamp is timezone-aware or it is an error")


def _num(x: Any) -> float | None:
    """A finite float, or None. Unknown is not zero."""
    if x is None or isinstance(x, bool):
        return None
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def trip_keys(trips: Iterable[Any]) -> list[str]:
    """``"<entry_order_id>><exit_order_id>#<n>"`` per trip: deterministic, restart-proof.

    ``n`` counts repeats of the same order pair in list order. Two lots of one
    order closed by one sell are two trips with the same pair, and a key without
    the ordinal made the second collide with the first and vanish.
    """
    seen: Counter[str] = Counter()
    out: list[str] = []
    for trip in trips:
        entry = getattr(trip, "entry_order_id", None) or "unknown"
        exit_ = getattr(trip, "exit_order_id", None) or "unknown"
        base = f"{entry}>{exit_}"
        out.append(f"{base}#{seen[base]}")
        seen[base] += 1
    return out


def _uses_send_time(host_sent_at: dt.datetime | None) -> bool:
    """Is the send-time rule in force for a fill that carries this send time?

    True only with a send time AND :data:`USE_HOST_SEND_TIME` (the rollback). One place decides it, so
    :func:`usable_at` and the wording of :func:`explain`'s refusals cannot disagree.
    """
    return host_sent_at is not None and USE_HOST_SEND_TIME


def usable_at(row: BookRow, fill_at: dt.datetime, host_sent_at: dt.datetime | None = None) -> bool:
    """Point-in-time: could this row have been known when the order was filled?

    **Without a send time (the old rule, unchanged).** All three of the row's own
    timestamps must be at or before the fill: when the snapshot was taken, when the
    quote was true, and when the row was ingested. A row failing any one of them did
    not exist yet. That is right only while the host clock and the vendor's agree,
    because ``fill_at`` is the vendor's stamp and two of the row's three are the host's.

    **With ``host_sent_at`` (HOST-CLOCK, 24 Nov 2026): each stamp against a stamp of its
    own clock.** ``ingest_ts`` (the HOST's clock) must be at or before ``host_sent_at`` (the
    host's); ``quoted_at`` (the vendor's) at or before ``fill_at`` (the vendor's). A row
    ingested before the order was sent was in the bot's hands when it sent the order, so
    nothing in it can come from after the fill; a row ingested between the send and the
    fill is left out, which is stricter than "at or before the fill" and the right way
    round. ``snapshot_ts`` is the vendor's median quote time on a ``webull_chain`` row
    (and the host's ``ingest_ts`` only in the no-vendor-stamp fallback), so it may pass
    against EITHER clock: at or before ``max(host_sent_at, fill_at)``. The first build
    compared it with the host send time alone, and a host clock more than about 20 s SLOW
    refused the cycle's own row (review of 24 Nov, finding 1). An ``ingest_ts`` of None
    passes, as before.
    """
    _aware(fill_at, "fill_at")
    _aware(row.snapshot_ts, "snapshot_ts")
    _aware(row.quoted_at, "quoted_at")
    if _uses_send_time(host_sent_at):
        _aware(host_sent_at, "host_sent_at")
        if row.ingest_ts is not None:
            _aware(row.ingest_ts, "ingest_ts")
            if row.ingest_ts > host_sent_at:
                return False
        return row.snapshot_ts <= max(host_sent_at, fill_at) and row.quoted_at <= fill_at
    if row.ingest_ts is not None:
        _aware(row.ingest_ts, "ingest_ts")
        if row.ingest_ts > fill_at:
            return False
    return row.snapshot_ts <= fill_at and row.quoted_at <= fill_at


def pick_snapshot(rows: Iterable[BookRow], occ: str, fill_at: dt.datetime,
                  host_sent_at: dt.datetime | None = None) -> BookRow | None:
    """The latest row of ``occ`` knowable at the fill, or None when there is none.

    Stricter than the ledger's nearest-in-time touch, which could in principle
    pick a quote stamped after the fill. ``host_sent_at`` (HOST-CLOCK) is handed
    to :func:`usable_at`; the pick among the usable rows is unchanged: the latest.
    """
    usable = [r for r in rows if r.occ_symbol == occ and usable_at(r, fill_at, host_sent_at)]
    if not usable:
        return None
    return max(usable, key=lambda r: (r.snapshot_ts, r.quoted_at))


# ------------------------------------------------------------------ the split
def _refusal(side: str, row: BookRow, fill: Fill) -> str:
    """Why ``row`` could not have priced ``fill``, in words that name the clock that refused it.

    The old rule's sentence is kept to the letter (the guard test of the point-in-time rule pins it).
    With a send time the refusal is one of three different facts (the vendor's quote stamp, the host's ingest
    stamp, the snapshot stamp), and saying "later than the fill" for them would send a reader to the wrong clock.
    """
    if not _uses_send_time(fill.host_sent_at):
        return f"the {side} row is later than the {side} fill: refused (point-in-time)"
    if row.quoted_at > fill.at:
        return f"the {side} row's quote is stamped after the {side} fill: refused (point-in-time)"
    if row.ingest_ts is not None and fill.host_sent_at is not None and row.ingest_ts > fill.host_sent_at:
        return (f"the {side} row was written after the {side} order was sent "
                f"(by the host's own clock): refused (point-in-time)")
    return (f"the {side} row's snapshot stamp is after both the {side} order's send time and its fill: "
            f"refused (point-in-time)")


def explain(*, quantity: int, entry: Fill, exit: Fill, e: BookRow | None,
            x: BookRow | None, max_gap_s: float = DEFAULT_MAX_GAP_S) -> PostMortem:
    """Split one closed round trip's gross into its causes.

    ``e`` and ``x`` are the book rows at the entry and exit fills (see
    :func:`pick_snapshot`). Each fill may carry its order's host send time
    (:attr:`Fill.host_sent_at`), which both the picker and this function's own
    point-in-time re-check then use. The quote's age (the gap ceiling) is the
    vendor's quote stamp against the vendor's fill stamp, whatever the send time
    says. Never raises on data; raises ``ValueError`` only for a naive datetime.
    """
    _aware(entry.at, "entry.at")
    _aware(exit.at, "exit.at")
    try:
        q = int(quantity)
    except (TypeError, ValueError):
        q = 0
    scale = MULT * max(q, 1)
    gross = (exit.price - entry.price) * scale
    fees = entry.fees + exit.fees
    why: list[str] = []

    def unavailable(reason: str) -> PostMortem:
        return PostMortem(status=UNAVAILABLE, why=tuple([*why, reason]), quantity=q,
                          gross=gross, fees=fees, net=gross - fees)

    if q < 1:
        return unavailable("the quantity is not a positive whole number")
    if e is None:
        return unavailable("no usable book row at the entry fill (none recorded at or before it)")
    if x is None:
        return unavailable("no usable book row at the exit fill (none recorded at or before it)")
    # The picker asked this already; a caller that builds the rows itself is asked again, and the answer
    # must be the same one, so each fill hands over ITS OWN send time (HOST-CLOCK).
    if not usable_at(e, entry.at, entry.host_sent_at):
        return unavailable(_refusal("entry", e, entry))
    if not usable_at(x, exit.at, exit.host_sent_at):
        return unavailable(_refusal("exit", x, exit))
    if e.source != x.source:
        return unavailable(f"entry and exit rows come from different sources "
                           f"({e.source!r}, {x.source!r}): never blended")
    # Measured from when the quote was TRUE (quoted_at), the rule the ledger's
    # own touch uses, not from when the row was written.
    entry_gap = (entry.at - e.quoted_at).total_seconds()
    exit_gap = (exit.at - x.quoted_at).total_seconds()
    if entry_gap > max_gap_s or exit_gap > max_gap_s:
        return unavailable(f"the nearest earlier quote is {max(entry_gap, exit_gap):.0f}s "
                           f"before the fill, over the {max_gap_s:.0f}s ceiling")

    e_bid, e_ask, e_mid = _num(e.bid), _num(e.ask), _num(e.mid)
    x_bid, x_ask, x_mid = _num(x.bid), _num(x.ask), _num(x.mid)
    if (None in (e_bid, e_ask, e_mid, x_bid, x_ask, x_mid)
            or e_bid <= 0 or x_bid <= 0 or e_bid > e_ask or x_bid > x_ask
            or e_mid <= 0 or x_mid <= 0):
        return unavailable("a one-sided, crossed or zero quote at an end: no mid, so no split")

    d_mid = (x_mid - e_mid) * scale
    spread = -((e_ask - e_mid) + (x_mid - x_bid)) * scale
    venue_fill = ((e_ask - entry.price) + (exit.price - x_bid)) * scale

    elapsed_s = (x.quoted_at - e.quoted_at).total_seconds()
    if elapsed_s < 0:
        return unavailable("the exit quote is older than the entry quote")
    same_snapshot = e.snapshot_ts == x.snapshot_ts

    s_in, s_out = _num(e.underlying_last), _num(x.underlying_last)
    d_in, d_out = _num(e.delta), _num(x.delta)
    t_in, t_out = _num(e.theta), _num(x.theta)
    v_in, v_out = _num(e.vega), _num(x.vega)
    i_in, i_out = _num(e.iv), _num(x.iv)
    g_in = _num(e.gamma)       # entry-only (RAW-GREEKS-DAILY-REVIEW): no exit leg uses it

    move = decay = vol = None
    if s_in is None or s_out is None:
        why.append("the stock's own print is missing at an end: the move leg is unknown")
    elif d_in is None or d_out is None:
        why.append("delta is missing at an end: the move leg is unknown")
    else:
        move = 0.5 * (d_in + d_out) * (s_out - s_in) * scale
    if t_in is None or t_out is None:
        why.append("theta is missing at an end: the decay leg is unknown")
    else:
        decay = 0.5 * (t_in + t_out) * (elapsed_s / CALENDAR_DAY_S) * scale
    placeholder = any(f is False for f in (e.iv_known, x.iv_known, e.vega_known, x.vega_known))
    unit_bad = any(v is not None and not 0.0 < v < 10.0 for v in (i_in, i_out))
    if unit_bad:
        why.append("iv is outside (0, 10) as a decimal: a unit error is possible, "
                   "so the volatility leg is unknown")
    elif placeholder:
        why.append("the vendor flagged iv/vega as not solved at an end (a placeholder zero): "
                   "the volatility leg is unknown")
    elif i_in is None or i_out is None or v_in is None or v_out is None:
        why.append("iv or vega is missing at an end: the volatility leg is unknown")
    else:
        vol = 0.5 * (v_in + v_out) * (i_out - i_in) * 100.0 * scale
    if same_snapshot:
        # Nothing can be measured between one snapshot and itself. Zero would be
        # a measurement; None is the truth.
        why.append("entry and exit fell inside one recorded snapshot: no move, decay or "
                   "volatility change can be measured")
        move = decay = vol = None
    if elapsed_s > VALIDATED_MAX_HOLD_S:
        why.append("outside the validated hold range (300 minutes): shown, not vouched for")

    explained = sum(v for v in (move, decay, vol) if v is not None)
    unexplained = d_mid - explained          # includes the dollars of any unknown leg
    complete = (None not in (move, decay, vol) and not same_snapshot
                and elapsed_s <= VALIDATED_MAX_HOLD_S)
    identity = gross - (explained + spread + venue_fill + unexplained)
    return PostMortem(
        status=COMPLETE if complete else PARTIAL, why=tuple(why), quantity=q,
        gross=gross, fees=fees, net=gross - fees,
        move_usd=move, volatility_usd=vol, decay_usd=decay, spread_usd=spread,
        venue_fill_usd=venue_fill, unexplained_usd=unexplained, identity_error=identity,
        d_mid=d_mid, spot_in=s_in, spot_out=s_out, iv_in=i_in, iv_out=i_out,
        delta_in=d_in, gamma_in=g_in, theta_in=t_in, vega_in=v_in,
        mid_in=e_mid, mid_out=x_mid, elapsed_book_s=elapsed_s,
        entry_gap_s=entry_gap, exit_gap_s=exit_gap,
        entry_snapshot_ts=e.snapshot_ts, exit_snapshot_ts=x.snapshot_ts,
        entry_quoted_at=e.quoted_at, exit_quoted_at=x.quoted_at,
        book_source=e.source or None, same_snapshot=same_snapshot)


# ------------------------------------------------------------------ entry conditions
_BAR_AGE = re.compile(r"on an? (?:[A-Za-z0-9]+ )*?bar ([0-9]+(?:\.[0-9]+)?) minutes old")


def bar_age_s_from_headline(headline: str | None) -> float | None:
    """The drive's bar age, read back out of the sentence it was recorded in.

    The structured ``drive`` meta carries direction, move, session open and last
    but not the bar age; the headline does ("... clears +/-0.30% on a bar 6.9
    minutes old"). The noun may carry the feed ("on a webull 1m bar"), which the
    pattern tolerates. None when the sentence is not there.
    """
    if not headline or not isinstance(headline, str):
        return None
    m = _BAR_AGE.search(headline)
    return float(m.group(1)) * 60.0 if m else None


def realised_vol_from_spots(points: Iterable[tuple[dt.datetime, float]], *, minutes: float,
                            ending: dt.datetime,
                            annual_trading_seconds: float = 252.0 * 6.5 * 3600.0
                            ) -> tuple[float | None, int]:
    """Realised volatility of the stock over the ``minutes`` before ``ending``.

    ``points`` are (timestamp, spot), one per snapshot. Only points at or before
    ``ending`` are used (point-in-time). Returns ``(vol, n_returns)``; vol is None
    when fewer than two returns exist. Below :data:`MIN_RETURNS` the number is a
    description, not a measurement.
    """
    _aware(ending, "ending")
    lo = ending - dt.timedelta(minutes=minutes)
    pts = sorted(((t, p) for t, p in points if lo <= t <= ending and p and p > 0),
                 key=lambda tp: tp[0])
    sum_sq = secs = 0.0
    n = 0
    for (t0, p0), (t1, p1) in pairwise(pts):
        gap = (t1 - t0).total_seconds()
        if gap <= 0 or gap > 300:       # a gap over five minutes is not a one-minute return
            continue
        sum_sq += math.log(p1 / p0) ** 2
        secs += gap
        n += 1
    if secs <= 0 or n < 2:
        return None, n
    return math.sqrt(sum_sq / secs * annual_trading_seconds), n


def _pct(x: float | None) -> float | None:
    return None if x is None else x * 100.0


def entry_conditions(*, meta: Mapping[str, Any] | None, e: BookRow | None,
                     spot_path: Iterable[tuple[dt.datetime, float]],
                     iv_path: Iterable[tuple[dt.datetime, float]],
                     expiry: dt.date | None) -> dict[str, Any]:
    """What was knowable when the trade was entered. None for anything unknown.

    Strategy-agnostic fields come from the book row and expiry; the drive-specific
    ones come from the entry order's ``meta`` and are None for any other strategy.
    Hindsight is not an entry condition: only data at or before the fill is read.
    The exit's reason and hold time are the caller's (they come from the ledger).
    """
    if e is not None:
        _aware(e.snapshot_ts, "snapshot_ts")
    meta = meta if isinstance(meta, Mapping) else {}
    drive =meta.get("drive") if isinstance(meta.get("drive"), Mapping) else {}
    greeks = meta.get("greeks") if isinstance(meta.get("greeks"), Mapping) else {}
    vol_meta = meta.get("volatility") if isinstance(meta.get("volatility"), Mapping) else {}

    move_seen = _num(drive.get("move"))
    session_open = _num(drive.get("session_open"))
    spot = _num(e.underlying_last) if e is not None else None
    move_at_fill = (spot / session_open - 1.0
                    if spot is not None and session_open and session_open > 0 else None)
    lag = ((move_seen - move_at_fill) * 100.0
           if move_seen is not None and move_at_fill is not None else None)

    delta = _num(greeks.get("delta"))
    if delta is None and e is not None:
        delta = _num(e.delta)
    iv = _num(e.iv) if e is not None else None
    mid = _num(e.mid) if e is not None else None
    bid, ask = (_num(e.bid), _num(e.ask)) if e is not None else (None, None)
    theta = _num(e.theta) if e is not None else None
    vega = _num(e.vega) if e is not None else None

    dte = years = None
    if e is not None and expiry is not None:
        dte = (expiry - market_date(e.snapshot_ts)).days
        years = years_to_expiry(e.snapshot_ts, expiry)

    realised = n_ret = None
    if e is not None:
        realised, n_ret = realised_vol_from_spots(spot_path, minutes=60.0, ending=e.snapshot_ts)
    iv_over_realised = (iv / realised if iv is not None and realised else None)

    own_n = 0
    iv_vs_own = None
    if e is not None and iv is not None:
        lo = e.snapshot_ts - dt.timedelta(minutes=60)
        prior = [v for t, v in iv_path
                 if lo <= t < e.snapshot_ts and (n := _num(v)) is not None and 0.0 < n < 10.0]
        own_n = len(prior)
        if prior:
            iv_vs_own = (iv - statistics.median(prior)) * 100.0

    premium = _num(vol_meta.get("premium"))
    return {
        "move_seen": move_seen,
        "session_open": session_open,
        "move_at_fill": move_at_fill,
        "move_lag_pp": lag,
        "bar_age_s": bar_age_s_from_headline(meta.get("headline")),
        "delta": delta,
        "dte_days": dte,
        "years_to_expiry": years,
        "iv": iv,
        "realised_1h": realised,
        "realised_n": n_ret,
        "realised_sufficient": (None if n_ret is None else n_ret >= MIN_RETURNS),
        "iv_over_realised_1h": iv_over_realised,
        "iv_minus_own_last_hour_pts": iv_vs_own,
        "own_last_hour_n": own_n,
        # The bot's own comparison, against a 21-DAY close-to-close figure: a slow measure.
        "bot_richness": vol_meta.get("richness") if isinstance(vol_meta.get("richness"), str) else None,
        "bot_premium_pts": _pct(premium),
        "theta_pct_of_mid_per_day": (abs(theta) / mid * 100.0
                                     if theta is not None and mid and mid > 0 else None),
        "spread_pct_of_mid": ((ask - bid) / mid * 100.0
                              if bid is not None and ask is not None and mid and mid > 0 else None),
        "move_exposure_per_1": (delta * MULT if delta is not None else None),
        "vol_exposure_per_pt": (vega * MULT if vega is not None else None),
    }


# ------------------------------------------------------------------ the reading
def bundles(pm: PostMortem) -> dict[str, float] | None:
    """The three convention-proof bundles, or None when any leg is unknown.

    The split between decay and volatility depends on the vendor's clock; their
    sum does not. Never a partial sum passed off as a whole.
    """
    if pm.status != COMPLETE:
        return None
    return {"move": pm.move_usd,
            "time_and_volatility": pm.decay_usd + pm.volatility_usd,
            "costs": pm.spread_usd - pm.fees}


def _usd(x: float) -> str:
    return f"${abs(x):,.2f}"


def reading(pm: PostMortem) -> str:
    """One deterministic sentence per closed trade. Dollars with cents, no forecast, no model."""
    if pm.status != COMPLETE:
        return "Not explained: " + ("; ".join(pm.why) or "no reason was recorded")
    noise = NOISE_USD * pm.quantity
    verdict = "Made" if pm.net > 0 else "Lost" if pm.net < 0 else "Broke even on"
    parts: list[tuple[float, str]] = []
    move, vol, decay = pm.move_usd, pm.volatility_usd, pm.decay_usd
    iv_points = (pm.iv_out - pm.iv_in) * 100.0
    if abs(move) >= noise:
        parts.append((abs(move), f"TSLA's move paid +{_usd(move)}" if move > 0
                      else f"TSLA moved against it, -{_usd(move)}"))
    if abs(vol) >= noise:
        parts.append((abs(vol), f"implied volatility {'fell' if iv_points < 0 else 'rose'} "
                                f"{abs(iv_points):.1f} points, {'-' if vol < 0 else '+'}{_usd(vol)}"))
    if abs(decay) >= noise:
        parts.append((abs(decay), f"time decay took {_usd(decay)}"))
    costs = pm.spread_usd - pm.fees
    if abs(costs) >= noise:
        parts.append((abs(costs), f"spread and fees {'took' if costs < 0 else 'gave'} {_usd(costs)}"))
    parts.sort(key=lambda p: -p[0])
    body = "; ".join(p[1] for p in parts) if parts else "every effect was inside the noise"
    tail = ""
    if abs(pm.venue_fill_usd) >= noise:
        tail += (f" The paper venue filled {_usd(pm.venue_fill_usd)} "
                 f"{'better' if pm.venue_fill_usd > 0 else 'worse'} than the quote.")
    if abs(pm.unexplained_usd) > UNEXPLAINED_P90_USD * pm.quantity:
        tail += f" Unexplained {_usd(pm.unexplained_usd)} is above the usual noise."
    return f"{verdict} {_usd(pm.net)}: {body}.{tail}"


# ------------------------------------------------------------------ aggregates
_LEG_KEYS = ("move_usd", "volatility_usd", "decay_usd", "spread_usd", "venue_fill_usd",
             "unexplained_usd", "fees", "net")


def _f(row: Mapping[str, Any], key: str) -> float:
    v = _num(row.get(key))
    return 0.0 if v is None else v


def aggregate(rows: Iterable[Mapping[str, Any]], *, floor_days: int = FLOOR_DAYS,
              bucket: Callable[[Mapping[str, Any]], bool] | None = None) -> dict[str, dict]:
    """Complete post-mortems by strategy, with the 30-trial floor applied.

    One observation is one Eastern market date per strategy (the MC-1 rule): the
    six trades of one Monday shared one move and are one observation, not six.
    ``floor_days`` defaults to the MC-1 floor and is imported, not retyped. Below
    it an entry is ``{"status": "insufficient", "n_days", "needed"}`` plus a
    *description* of the sums; a lesson sentence is produced only at or above it,
    in code, and says it describes past days and forecasts nothing.

    ``bucket`` restricts to a condition (a conditional lesson); the floor then
    counts the distinct dates INSIDE the bucket. Only ``complete`` rows count:
    a partial row has an unknown leg and cannot be summed into a bundle.
    """
    by_strategy: dict[str, list[Mapping[str, Any]]] = {}
    for row in rows:
        if not isinstance(row, Mapping) or row.get("status") != COMPLETE:
            continue
        if bucket is not None and not bucket(row):
            continue
        name = row.get("strategy") or "unattributed"
        by_strategy.setdefault(str(name), []).append(row)

    out: dict[str, dict] = {}
    for name, group in sorted(by_strategy.items()):
        days: dict[str, list[Mapping[str, Any]]] = {}
        for row in group:
            days.setdefault(str(row.get("market_date")), []).append(row)
        sums = {key: sum(_f(r, key) for r in group) for key in _LEG_KEYS}
        description = {
            "move": round(sums["move_usd"], 2),
            "volatility": round(sums["volatility_usd"], 2),
            "decay": round(sums["decay_usd"], 2),
            "spread": round(sums["spread_usd"], 2),
            "venue_fill": round(sums["venue_fill_usd"], 2),
            "unexplained": round(sums["unexplained_usd"], 2),
            "fees": round(-sums["fees"], 2),
            "net": round(sums["net"], 2),
            "net_at_the_quote": round(sums["net"] - sums["venue_fill_usd"], 2),
        }
        n_days = len(days)
        entry: dict[str, Any] = {
            "n_days": n_days, "n_trades": len(group), "floor_days": floor_days,
            "unit": "explained market dates", "description": description,
        }
        if n_days < floor_days:
            entry.update(status="insufficient", needed=floor_days - n_days, lesson=None)
        else:
            entry.update(status="sufficient", needed=0, lesson=_lesson(days, floor_days))
        out[name] = entry
    return out


def _lesson(days: dict[str, list[Mapping[str, Any]]], floor_days: int) -> str | None:
    """Share of losing days where time and volatility was the largest negative bundle.

    A statistic of the LOSING days, so the floor applies to them too: thirty days
    with seven losers is seven observations. None below it.
    """
    losing = []
    for rows in days.values():
        net = sum(_f(r, "net") for r in rows)
        if net < 0:
            parts = {
                "move": sum(_f(r, "move_usd") for r in rows),
                "time_and_volatility": sum(_f(r, "decay_usd") + _f(r, "volatility_usd")
                                           for r in rows),
                "costs": sum(_f(r, "spread_usd") - _f(r, "fees") for r in rows),
            }
            worst = min(parts, key=lambda k: parts[k])
            losing.append(worst if parts[worst] < 0 else None)
    if len(losing) < floor_days:
        return None
    hits = sum(1 for w in losing if w == "time_and_volatility")
    return (f"On {hits} of {len(losing)} losing days ({hits / len(losing):.0%}) time decay and "
            f"volatility together were the largest cost. This describes {len(days)} past "
            f"days and forecasts nothing.")
