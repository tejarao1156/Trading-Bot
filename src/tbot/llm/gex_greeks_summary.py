"""Plain-English summaries of TSLA gamma exposure through a day, and of one contract's
Greeks at entry and at exit.

A future LLM council reads market state as words, never as a raw series. That is the
rule :mod:`tbot.llm.daily_review_inputs` already follows with its word buckets. This
module makes those words. It sends nothing, asks no model and writes nothing.

**The day-long gamma history already exists.** ``tbot.storage.history.record_snapshot``
writes one ``gex_levels`` row, and its ``chain_summary`` twin (spot and chain age), for
every chain snapshot the live cycle takes (``_record_history`` in ``tbot.app``). Read-only
on 13 Nov 2026: 13,866 rows since 13 Sep 2026; on 2 to 12 Nov, 30 to 311 rows inside each
session. This module reads those rows. It adds no recorder.

Two limits of that history, stated and not hidden:

* ``gex_levels`` stores no regime. The live read (``tbot.compute.gex.read_gamma_regime``)
  finds the flip under four near-expiry floors and calls the regime unknown when that
  band straddles spot. The recorded ``zero_gamma_level`` is one floor only. So this
  module says where spot sits against the recorded flip and what the sign of net GEX
  says. A spot within :data:`NEAR_FLIP_FRACTION` of the flip is "too close to call". The
  text never claims to be the live regime read.
* The rows are only as dense as the cycle that wrote them: one session (10 Nov 2026) had
  30 rows and gaps up to an hour. A checkpoint with no usable reading in the
  :data:`READING_LOOKBACK_S` before it says so. It is never filled in.

**The per-contract Greeks also exist.** ``tbot.storage.option_book`` records delta,
gamma, theta, vega and IV for every contract in its band, every snapshot, to Parquet, and
``load_option_book`` reads them back. This package may not import ``tbot.storage`` or
pandas (``tests/test_model_layer_import_boundary.py``). So
:func:`contract_greeks_at_entry_exit` takes the loader as an argument, and a caller
outside this package binds it::

    loader = functools.partial(load_option_book, config["parquet_dir"],
                               columns=list(GREEKS_COLUMNS))
    contract_greeks_at_entry_exit(occ_symbol, entry_at, exit_at, load_book=loader)

**Data honesty (CLAUDE.md section 2).** Unknown is ``None``, never 0.0:

* A chain older than :data:`STALE_AFTER_S`, or of unknown age, is left out and counted.
* A Greek the book flags as not solved (``iv_known``/``vega_known`` false), a non-finite
  value, and an exact 0.0 delta, gamma, theta or vega (the placeholder the chain parsers
  write for a value nobody published) are all unknown.
* An IV outside (0, 10) as a decimal is unknown (a unit error is possible), the same test
  the closed-trade attribution in ``tbot.learning`` applies to these columns.
* A reading describes a moment only if it was taken at or before that moment (point in
  time), and no more than :data:`READING_LOOKBACK_S` before it.
* Too little data gives :class:`InsufficientGexHistory` or :class:`InsufficientGreeks`,
  with the reason, never a guessed summary.

**What the text carries.** Real GEX dollars, spot, flip, walls and Greek values, because
the council brief asks for them. Never an OCC symbol: a contract is named by its expiry,
right and strike, so :func:`tbot.llm.client.leaks_account_state` has nothing to refuse.

WRITER / CYCLE: the live cycle writes ``gex_levels``/``chain_summary`` and the option book
once per chain snapshot (``_record_history`` in ``tbot.app``).
READER / VISIBLE: no caller yet. Built ahead of the council that will read it; nothing on
the trading path imports this module.
RESTART: stateless; nothing is cached across calls.
"""

from __future__ import annotations

import datetime as dt
import math
import re
import sqlite3
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from tbot.compute.timeto import market_date
from tbot.llm.jev_inputs import Ledger, Unreadable
from tbot.market_calendar import ET, session_for

__all__ = [
    "CHAIN_REQUIRED_COLUMNS",
    "CHECKPOINT_COUNT",
    "DEALER_SIGN_ASSUMPTION",
    "FLIP_SPAN_FRACTION",
    "GEX_REQUIRED_COLUMNS",
    "GREEKS_COLUMNS",
    "MIN_CHECKPOINTS",
    "NEAR_FLIP_FRACTION",
    "READING_LOOKBACK_S",
    "STALE_AFTER_S",
    "ContractGreeksSummary",
    "GexCheckpoint",
    "GexDaySummary",
    "GexHistoryDoor",
    "GexReading",
    "GreeksReading",
    "InsufficientGexHistory",
    "InsufficientGreeks",
    "Unreadable",
    "contract_greeks_at_entry_exit",
    "read_gex_day_summary",
    "summarize_contract_greeks",
    "summarize_gex_day",
]

GEX_LEVELS_TABLE = "gex_levels"
CHAIN_SUMMARY_TABLE = "chain_summary"

# Mirrored from tbot.storage.schema.sql, because this package may not import
# tbot.storage. tests/test_gex_greeks_summary.py holds them against the real schema.
GEX_REQUIRED_COLUMNS = frozenset({
    "snapshot_key", "snapshot_ts", "total_gex", "call_gex", "put_gex",
    "zero_gamma_level", "call_wall", "put_wall", "source", "oi_asof"})
CHAIN_REQUIRED_COLUMNS = frozenset({"snapshot_key", "spot", "data_age_s"})

GREEKS_COLUMNS = (
    "snapshot_ts", "delta", "gamma", "theta", "vega", "iv", "iv_known", "vega_known",
    "greeks_source", "source", "data_age_s")
"""The option-book columns :func:`summarize_contract_greeks` reads. ``load_option_book``
adds ``occ_symbol`` itself. A test holds every name against the real Parquet schema."""

STALE_AFTER_S = 300.0
"""The oldest a chain may be and still count as a reading of its own moment.

Restates (does not import) ``tbot.app.WEBULL_ENTRY_MAX_AGE_S``: the live bot will not
license a new entry against a chain older than this, so a summary does not describe one
as current either. A test holds the two equal."""

READING_LOOKBACK_S = 900.0
"""How far before a moment a reading may lie and still describe it.

Set from the 90th percentile of the gap between recorded readings, not the median
(CLAUDE.md section 2). Measured read-only on ``gex_levels`` for the nine sessions of 2 to
12 Nov 2026: median gap 1.0 to 7.0 minutes, 90th percentile 2 to 11 minutes on eight
sessions and 28 minutes on the ninth (10 Nov, 30 rows). Fifteen minutes is above the
90th percentile on eight of nine sessions; on the sparse one, the gaps are stated. The
option book is written by the same call, so it has the same gaps."""

CHECKPOINT_COUNT = 5
"""Checkpoints through the session: 5 minutes after the open, 5 minutes before the
close, and three spaced evenly between."""

MIN_CHECKPOINTS = 3
"""Fewer filled checkpoints than this is :class:`InsufficientGexHistory`, not a day."""

_CHECKPOINT_EDGE = dt.timedelta(minutes=5)

NEAR_FLIP_FRACTION = 0.01
"""Spot closer to the recorded flip than this fraction of spot is "too close to call".

One recorded flip has no band. On 2026-09-04 the four-floor band spanned $351.41 to
$354.28 at spot $353.25 (``tbot.compute.gex.GammaRegime``'s own docstring), which is
0.8% of spot. A side named inside that width would be a guess."""

FLIP_SPAN_FRACTION = 0.12
"""The span either side of spot the recorded flip was searched over. Restates the
default ``span`` of ``tbot.compute.gex.gamma_profile``; a test holds the two equal."""

DEALER_SIGN_ASSUMPTION = (
    "calls positive, puts negative, which assumes dealers are long calls and "
    "short puts from customer flow; real dealer positioning is unobservable by "
    "anyone, and on a single name heavy covered-call selling or put hedging can "
    "invert it"
)
"""Restates ``tbot.compute.gex.DEALER_SIGN_ASSUMPTION`` word for word. A test holds the
two equal, so the stated model cannot drift from the one that made the numbers."""

_OCC_RE = re.compile(r"^([A-Z]{1,6})(\d{6})([CP])(\d{8})$")

_PLACEHOLDER_ZERO_GREEKS = ("delta", "gamma", "theta", "vega")
_GREEK_NAMES = {"delta": "Delta", "gamma": "Gamma", "theta": "Theta", "vega": "Vega",
                "iv": "Implied volatility"}


# ------------------------------------------------------------------ shared helpers
def _finite(value: object) -> float | None:
    """A finite float, or ``None``. Booleans are not numbers here."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    out = float(value)
    return out if math.isfinite(out) else None


def _aware_iso(text: object) -> dt.datetime | None:
    """An aware datetime from ISO text, or ``None``. A naive stamp is not a time."""
    if not isinstance(text, str):
        return None
    try:
        parsed = dt.datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def _aware_value(value: object) -> dt.datetime | None:
    """An aware datetime from a datetime (a pandas Timestamp is one) or ISO text."""
    if isinstance(value, dt.datetime):
        to_py = getattr(value, "to_pydatetime", None)   # a pandas Timestamp
        if callable(to_py):
            try:
                value = to_py()
            except (TypeError, ValueError):
                return None
        try:
            return value if value.tzinfo is not None and value.utcoffset() is not None else None
        except (TypeError, ValueError):            # pandas NaT
            return None
    return _aware_iso(value)


def _flag(value: object) -> bool | None:
    """``True``/``False`` for a recorded flag, ``None`` when nothing was recorded."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and math.isfinite(float(value)):
        return bool(value)
    if hasattr(value, "item"):                      # numpy.bool_
        try:
            return _flag(value.item())
        except (TypeError, ValueError):
            return None
    return None


def _et(at: dt.datetime) -> str:
    return at.astimezone(ET).strftime("%H:%M ET")


def _et_dated(at: dt.datetime) -> str:
    return at.astimezone(ET).strftime("%Y-%m-%d %H:%M ET")


def _gap_words(seconds: float) -> str:
    if seconds < 90:
        return f"{round(seconds)} s"
    return f"{round(seconds / 60)} min"


def _money_m(value: float) -> str:
    """Signed dollars in millions, e.g. ``+$303M`` or ``-$4.2M``."""
    sign = "+" if value > 0 else "-" if value < 0 else ""
    size = abs(value) / 1e6
    return f"{sign}${size:,.1f}M" if size < 10 else f"{sign}${size:,.0f}M"


def _change_words(before: float, after: float) -> str:
    """How the SIZE of a value moved between two readings, in words."""
    ratio = abs(after) / abs(before)
    if ratio >= 2.5:
        return f"rose about {ratio:.1f}-fold"
    if ratio >= 1.75:
        return "roughly doubled"
    if ratio >= 1.10:
        return f"rose by about {round((ratio - 1) * 100)}%"
    if ratio > 1 / 1.10:
        return "barely changed, within 10%"
    if ratio <= 0.6:
        return f"fell to about {round(ratio * 100)}% of its entry size"
    return f"fell by about {round((1 - ratio) * 100)}%"


# ===================================================================== gamma, by day
@dataclass(frozen=True, slots=True)
class GexReading:
    """One recorded gamma reading: a ``gex_levels`` row with its chain's spot and age.

    ``net_gex``/``call_gex``/``put_gex`` are dollars per 1% move under
    :data:`DEALER_SIGN_ASSUMPTION`. ``flip`` is ``None`` when no flip lay within
    :data:`FLIP_SPAN_FRACTION` of spot, which is a real answer, not a gap.
    """

    at: dt.datetime
    net_gex: float | None
    call_gex: float | None
    put_gex: float | None
    flip: float | None
    spot: float | None
    call_wall: float | None
    put_wall: float | None
    source: str | None
    oi_asof: dt.date | None
    data_age_s: float | None

    def __post_init__(self) -> None:
        if self.at.tzinfo is None:
            raise ValueError("GexReading.at must be timezone-aware")


def _usable(reading: GexReading) -> str | None:
    """Why a reading cannot describe its moment, or ``None`` when it can."""
    if reading.data_age_s is None or reading.data_age_s < 0:
        return "age"
    if reading.data_age_s > STALE_AFTER_S:
        return "stale"
    if reading.net_gex is None or reading.spot is None or reading.spot <= 0:
        return "incomplete"
    return None


@dataclass(frozen=True, slots=True)
class GexCheckpoint:
    """One checkpoint of the day: its instant, the reading used (or ``None``), and the
    sentence. ``reading`` is ``None`` when no usable reading lay in the
    :data:`READING_LOOKBACK_S` before ``at``; the sentence then says so."""

    at: dt.datetime
    reading: GexReading | None
    text: str


@dataclass(frozen=True, slots=True)
class GexDaySummary:
    """How gamma exposure moved through one session, as plain-English lines.

    ``lines`` is the checkpoints, then one line for the whole session, then the
    caveats. ``text`` is the same lines joined, ready for a prompt.
    """

    day: dt.date
    checkpoints: tuple[GexCheckpoint, ...]
    lines: tuple[str, ...]
    text: str
    readings_seen: int
    readings_usable: int


@dataclass(frozen=True, slots=True)
class InsufficientGexHistory:
    """Too little recorded gamma data to describe ``day``. Nothing is estimated."""

    day: dt.date
    reason: str
    readings_seen: int
    readings_usable: int
    text: str


def _checkpoint_times(open_: dt.datetime, close: dt.datetime) -> list[dt.datetime]:
    first, last = open_ + _CHECKPOINT_EDGE, close - _CHECKPOINT_EDGE
    step = (last - first) / (CHECKPOINT_COUNT - 1)
    return [first + step * i for i in range(CHECKPOINT_COUNT)]


def _latest_before(readings: Sequence[GexReading], at: dt.datetime) -> GexReading | None:
    """The newest reading at or before ``at`` and no older than the lookback."""
    best: GexReading | None = None
    for r in readings:
        if r.at > at or (at - r.at).total_seconds() > READING_LOOKBACK_S:
            continue
        if best is None or r.at > best.at:
            best = r
    return best


def _side(reading: GexReading) -> str:
    """``above``, ``below``, ``near`` or ``no_flip``: where spot sits against the flip."""
    if reading.flip is None or reading.spot is None:
        return "no_flip"
    distance = (reading.spot - reading.flip) / reading.spot
    if abs(distance) < NEAR_FLIP_FRACTION:
        return "near"
    return "above" if distance > 0 else "below"


def _net_sign_word(net: float) -> str:
    return "positive" if net > 0 else "negative" if net < 0 else "flat"


def _checkpoint_sentence(at: dt.datetime, r: GexReading,
                         previous: GexCheckpoint | None) -> str:
    net = r.net_gex if r.net_gex is not None else 0.0      # usable readings only
    spot = r.spot if r.spot is not None else 0.0
    head = _et(at) if abs((at - r.at).total_seconds()) < 60 else (
        f"{_et(at)} (latest reading {_et(r.at)})")
    parts = [f"{head}: net GEX {_money_m(net)} per 1% move"]
    legs = [f"{name} {_money_m(v)}" for name, v in (("calls", r.call_gex), ("puts", r.put_gex))
            if v is not None]
    if legs:
        parts[0] += f" ({', '.join(legs)})"
    parts[0] += "."
    side = _side(r)
    net_word = _net_sign_word(net)
    if side == "no_flip":
        parts.append(
            f"No flip level was found within {FLIP_SPAN_FRACTION:.0%} of spot ${spot:.2f}, "
            f"so the side of the flip cannot be stated; net GEX alone reads {net_word}.")
    else:
        flip = r.flip if r.flip is not None else 0.0
        pct = abs(spot - flip) / spot
        if side == "near":
            where = "above" if spot >= flip else "below"
            parts.append(
                f"Spot ${spot:.2f} is {pct:.1%} {where} the recorded flip at ${flip:.2f}, "
                f"within {NEAR_FLIP_FRACTION:.0%}: too close to call a side from one flip "
                f"estimate; net GEX reads {net_word}.")
        else:
            effect = ("dealer hedging tends to damp moves" if side == "above"
                      else "dealer hedging tends to extend moves")
            flip_says = "positive" if side == "above" else "negative"
            if net_word == flip_says:
                agree = f"net GEX is {net_word} too, so both measures agree"
            else:
                agree = (f"but net GEX is {net_word}, which says otherwise; the two "
                         f"measures disagree, so the regime is not determined")
            parts.append(
                f"Spot ${spot:.2f} is {pct:.1%} {side} the recorded flip at ${flip:.2f}, "
                f"where {effect}; {agree}.")
    if r.call_wall is not None or r.put_wall is not None:
        call = f"call wall ${r.call_wall:g}" if r.call_wall is not None else "no call wall"
        put = f"put wall ${r.put_wall:g}" if r.put_wall is not None else "no put wall"
        parts.append(f"Front-expiry {call}, {put}.")
    before = previous.reading if previous is not None else None
    if previous is not None and before is not None and before.net_gex is not None \
            and before.spot is not None:
        d_net = net - before.net_gex
        d_spot = spot - before.spot
        net_move = ("was unchanged" if d_net == 0 else
                    f"{'rose' if d_net > 0 else 'fell'} {_money_m(abs(d_net)).lstrip('+')}")
        spot_move = ("was unchanged" if abs(d_spot) < 0.005 else
                     f"{'rose' if d_spot > 0 else 'fell'} ${abs(d_spot):.2f}")
        parts.append(f"Since the {_et(previous.at)} checkpoint, net GEX {net_move} and spot "
                     f"{spot_move}.")
    return " ".join(parts)


def _day_line(used: Sequence[GexReading]) -> str:
    nets = [r.net_gex for r in used if r.net_gex is not None]
    sides = [_side(r) for r in used]
    counts = {name: sides.count(name) for name in ("above", "below", "near", "no_flip")}
    return (
        f"Across {len(used)} usable readings from {_et(used[0].at)} to {_et(used[-1].at)}, "
        f"net GEX ranged from {_money_m(min(nets))} to {_money_m(max(nets))}. Spot was "
        f"above the recorded flip in {counts['above']}, below it in {counts['below']}, "
        f"within {NEAR_FLIP_FRACTION:.0%} of it in {counts['near']}, and no flip was found "
        f"in {counts['no_flip']}.")


def _caveats(used: Sequence[GexReading], excluded: Mapping[str, int]) -> list[str]:
    out: list[str] = []
    left_out = sum(excluded.values())
    if left_out:
        why = []
        if excluded.get("stale"):
            why.append(f"{excluded['stale']} from a chain older than {STALE_AFTER_S:.0f} s")
        if excluded.get("age"):
            why.append(f"{excluded['age']} with no recorded chain age")
        if excluded.get("incomplete"):
            why.append(f"{excluded['incomplete']} with no spot or no net GEX")
        out.append(f"{left_out} recorded readings in the session were left out: "
                   f"{', '.join(why)}.")
    vintages = sorted({r.oi_asof for r in used if r.oi_asof is not None})
    if vintages:
        dates = ", ".join(d.isoformat() for d in vintages)
        out.append(f"Open interest behind these figures is as of the {dates} close; it is "
                   f"published once a day, so positions opened today are not in it.")
    else:
        out.append("The open interest behind these figures has no recorded date; it is "
                   "published once a day, so positions opened today are not in it.")
    out.append(f"The dealer sign is a model, not an observation: {DEALER_SIGN_ASSUMPTION}.")
    out.append("The recorded flip uses one near-expiry convention; the live regime read "
               "uses four and can call a reading unknown where this summary names a side.")
    sources = sorted({r.source for r in used if r.source})
    if len(sources) > 1:
        out.append(f"Readings come from more than one chain source ({', '.join(sources)}); "
                   f"their levels are not directly comparable.")
    return out


def summarize_gex_day(readings: Sequence[GexReading],
                      day: dt.date) -> GexDaySummary | InsufficientGexHistory:
    """3 to 5 plain-English checkpoints of how gamma exposure moved through ``day``.

    ``day`` is the Eastern market date. Only readings inside that day's session
    (exchange calendar, early closes included) are read. Each checkpoint uses the newest
    usable reading at or before it, no older than :data:`READING_LOOKBACK_S`. A
    checkpoint with none says so. Fewer than :data:`MIN_CHECKPOINTS` filled checkpoints
    returns :class:`InsufficientGexHistory`.

    Meant to run after the close. Run earlier, a checkpoint the session has not reached
    has no reading and says so, like any other gap.
    """
    session = session_for(day)
    if session is None:
        return InsufficientGexHistory(
            day, "NOT_A_TRADING_DAY", 0, 0,
            f"{day.isoformat()} was not a trading session, so there is no gamma day to "
            f"summarise.")
    inside = sorted((r for r in readings if session.open <= r.at <= session.close),
                    key=lambda r: r.at)
    excluded: dict[str, int] = {}
    used: list[GexReading] = []
    for r in inside:
        why = _usable(r)
        if why is None:
            used.append(r)
        else:
            excluded[why] = excluded.get(why, 0) + 1
    if not used:
        return InsufficientGexHistory(
            day, "NO_USABLE_READINGS", len(inside), 0,
            f"No usable gamma reading was recorded in the {day.isoformat()} session "
            f"({len(inside)} recorded, none fresh and complete). Nothing is estimated.")
    checkpoints: list[GexCheckpoint] = []
    previous: GexCheckpoint | None = None
    for at in _checkpoint_times(session.open, session.close):
        r = _latest_before(used, at)
        if r is None:
            checkpoints.append(GexCheckpoint(at, None, (
                f"{_et(at)}: no usable gamma reading in the {READING_LOOKBACK_S / 60:.0f} "
                f"minutes before this time; nothing is estimated.")))
            continue
        checkpoints.append(GexCheckpoint(at, r, _checkpoint_sentence(at, r, previous)))
        previous = checkpoints[-1]
    filled = sum(1 for c in checkpoints if c.reading is not None)
    if filled < MIN_CHECKPOINTS:
        return InsufficientGexHistory(
            day, "TOO_FEW_CHECKPOINTS", len(inside), len(used),
            f"Not enough recorded gamma readings to summarise {day.isoformat()}: {filled} "
            f"of {CHECKPOINT_COUNT} checkpoints had a usable reading in the "
            f"{READING_LOOKBACK_S / 60:.0f} minutes before them (minimum "
            f"{MIN_CHECKPOINTS}). Nothing is estimated.")
    lines = (*(c.text for c in checkpoints), _day_line(used), *_caveats(used, excluded))
    return GexDaySummary(day, tuple(checkpoints), lines, "\n".join(lines),
                         len(inside), len(used))


class GexHistoryDoor:
    """A read-only door to the recorded gamma history. Holds no connection between calls.

    Reads through :meth:`tbot.llm.jev_inputs.Ledger.snapshot` (``mode=ro``,
    ``PRAGMA query_only=1``, a short connect timeout), so a busy or missing file is
    :class:`Unreadable` for this call, never a retry and never an exception.
    """

    def __init__(self, path: str | Path) -> None:
        self._ledger = Ledger(path)

    def readings(self, day: dt.date) -> list[GexReading] | Unreadable:
        """Every ``gex_levels`` row inside ``day``'s session, oldest first, with its
        chain's spot and age. ``[]`` for a day with no session.

        The window is the Eastern session, never a UTC date: from 19:00 ET the UTC date
        is already tomorrow. Rows are fetched on a padded date range and filtered on
        their parsed instants, so the offset a row was written with cannot move it. A
        row whose stamp cannot be read as an aware time is skipped.
        """
        session = session_for(day)
        if session is None:
            return []
        floor = (session.open.astimezone(dt.UTC) - dt.timedelta(days=1)).date().isoformat()
        ceiling = (session.close.astimezone(dt.UTC) + dt.timedelta(days=2)).date().isoformat()
        try:
            with self._ledger.snapshot() as conn:
                for table, required in ((GEX_LEVELS_TABLE, GEX_REQUIRED_COLUMNS),
                                        (CHAIN_SUMMARY_TABLE, CHAIN_REQUIRED_COLUMNS)):
                    have = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
                    missing = sorted(required - have)
                    if missing:
                        return Unreadable(f"COLUMN_MISSING {table}.{missing[0]}")
                rows = conn.execute(
                    f"SELECT g.snapshot_ts, g.total_gex, g.call_gex, g.put_gex, "
                    f"g.zero_gamma_level, g.call_wall, g.put_wall, g.source, g.oi_asof, "
                    f"c.spot, c.data_age_s "
                    f"FROM {GEX_LEVELS_TABLE} g LEFT JOIN {CHAIN_SUMMARY_TABLE} c "
                    f"ON c.snapshot_key = g.snapshot_key "
                    f"WHERE g.snapshot_ts >= ? AND g.snapshot_ts < ? "
                    f"ORDER BY g.snapshot_ts ASC", (floor, ceiling)).fetchall()
        except sqlite3.Error as exc:
            return Unreadable(f"GEX_UNREADABLE {type(exc).__name__}")
        out: list[GexReading] = []
        for (ts, total, call, put, flip, call_wall, put_wall, source, oi_asof,
             spot, age) in rows:
            at = _aware_iso(ts)
            if at is None or not session.open <= at <= session.close:
                continue
            vintage: dt.date | None = None
            if isinstance(oi_asof, str):
                try:
                    vintage = dt.date.fromisoformat(oi_asof)
                except ValueError:
                    vintage = None
            out.append(GexReading(
                at=at, net_gex=_finite(total), call_gex=_finite(call), put_gex=_finite(put),
                flip=_finite(flip), spot=_finite(spot), call_wall=_finite(call_wall),
                put_wall=_finite(put_wall),
                source=source if isinstance(source, str) and source else None,
                oi_asof=vintage, data_age_s=_finite(age)))
        out.sort(key=lambda r: r.at)
        return out


def read_gex_day_summary(ledger_path: str | Path, day: dt.date
                         ) -> GexDaySummary | InsufficientGexHistory | Unreadable:
    """Read ``day``'s recorded gamma history from the ledger and summarise it."""
    readings = GexHistoryDoor(ledger_path).readings(day)
    if isinstance(readings, Unreadable):
        return readings
    return summarize_gex_day(readings, day)


# ============================================================ one contract's Greeks
@dataclass(frozen=True, slots=True)
class GreeksReading:
    """One contract's recorded Greeks at one snapshot. ``None`` is unknown, never zero.

    ``theta`` is per calendar day and ``vega`` per volatility point, the units the
    closed-trade attribution in ``tbot.learning`` reads the same columns in. ``iv`` is a
    decimal.
    """

    at: dt.datetime
    delta: float | None
    gamma: float | None
    theta: float | None
    vega: float | None
    iv: float | None
    greeks_source: str | None
    source: str | None
    data_age_s: float | None

    def __post_init__(self) -> None:
        if self.at.tzinfo is None:
            raise ValueError("GreeksReading.at must be timezone-aware")


@dataclass(frozen=True, slots=True)
class ContractGreeksSummary:
    """A contract's Greeks at entry and at exit, and the change, in plain English.

    ``contract`` names it by expiry, right and strike (never the OCC symbol).
    """

    contract: str
    entry: GreeksReading
    exit: GreeksReading
    lines: tuple[str, ...]
    text: str


@dataclass(frozen=True, slots=True)
class InsufficientGreeks:
    """The Greeks at entry and exit cannot both be stated. Nothing is estimated.

    A side that WAS found is carried, so a caller can still say what is known.
    """

    reason: str
    contract: str | None
    entry: GreeksReading | None
    exit: GreeksReading | None
    text: str


BookLoader = Callable[..., object]
"""``load_book(start, end, occ_symbols=[...])``, returning ``load_option_book``'s
DataFrame, or any iterable of row mappings. Bind the root and columns first (see the
module docstring)."""


def _contract_label(occ_symbol: str) -> str | None:
    """``"TSLA 2026-11-20 call $400"`` from an OCC symbol, or ``None``."""
    match = _OCC_RE.match(occ_symbol)
    if match is None:
        return None
    root, date_part, right, strike_part = match.groups()
    try:
        expiry = dt.date(2000 + int(date_part[:2]), int(date_part[2:4]), int(date_part[4:6]))
    except ValueError:
        return None
    return (f"{root} {expiry.isoformat()} {'call' if right == 'C' else 'put'} "
            f"${int(strike_part) / 1000:g}")


def _greeks_from_row(row: Mapping[str, object]) -> GreeksReading | None:
    at = _aware_value(row.get("snapshot_ts"))
    if at is None:
        return None
    values = {name: _finite(row.get(name)) for name in _PLACEHOLDER_ZERO_GREEKS}
    for name in _PLACEHOLDER_ZERO_GREEKS:
        if values[name] == 0.0:                      # the parsers' unpublished stand-in
            values[name] = None
    if _flag(row.get("vega_known")) is False:
        values["vega"] = None
    iv = _finite(row.get("iv"))
    if _flag(row.get("iv_known")) is False or iv is None or not 0.0 < iv < 10.0:
        iv = None
    gsrc, src = row.get("greeks_source"), row.get("source")
    return GreeksReading(
        at=at, delta=values["delta"], gamma=values["gamma"], theta=values["theta"],
        vega=values["vega"], iv=iv,
        greeks_source=gsrc if isinstance(gsrc, str) and gsrc else None,
        source=src if isinstance(src, str) and src else None,
        data_age_s=_finite(row.get("data_age_s")))


def _point_at(readings: Sequence[GreeksReading], at: dt.datetime
              ) -> tuple[GreeksReading | None, bool]:
    """The newest fresh reading at or before ``at`` within the lookback, and whether
    any reading in that window was refused as stale or of unknown age."""
    best: GreeksReading | None = None
    refused = False
    for r in readings:
        if r.at > at or (at - r.at).total_seconds() > READING_LOOKBACK_S:
            continue
        if r.data_age_s is None or not 0 <= r.data_age_s <= STALE_AFTER_S:
            refused = True
            continue
        if best is None or r.at > best.at:
            best = r
    return best, refused


def _greek_line(name: str, before: float | None, after: float | None) -> str:
    if before is None or after is None:
        missing = " and ".join(side for side, v in (("entry", before), ("exit", after))
                               if v is None)
        return (f"{_GREEK_NAMES[name]}: not recorded at {missing} (unknown, not zero), so "
                f"no change is stated.")
    if name == "delta":
        words = _change_words(before, after)
        return (f"Delta went from {before:.2f} to {after:.2f} (its size {words}): about "
                f"${abs(after) * 100:.0f} a contract per $1 TSLA move at exit, against "
                f"${abs(before) * 100:.0f} at entry.")
    if name == "gamma":
        words = _change_words(before, after)
        return (f"Gamma went from {before:.4f} to {after:.4f} ({words}): delta moved about "
                f"{after:.3f} per $1 TSLA move at exit, against {before:.3f} at entry.")
    if name == "theta":
        words = _change_words(before, after)
        return (f"Theta went from {before:.2f} to {after:.2f} a day (time decay {words}): "
                f"about ${abs(after) * 100:.0f} a contract per day at exit, against "
                f"${abs(before) * 100:.0f} at entry.")
    if name == "vega":
        words = _change_words(before, after)
        return (f"Vega went from {before:.2f} to {after:.2f} ({words}): a 1-point move in "
                f"implied volatility was worth about ${abs(after) * 100:.0f} a contract at "
                f"exit, against ${abs(before) * 100:.0f} at entry.")
    return (f"Implied volatility went from {before:.1%} to {after:.1%} "
            f"({'up' if after > before else 'down' if after < before else 'unchanged'} "
            f"{abs(after - before) * 100:.1f} points).")


def _moment(label: str, reading: GreeksReading | None, at: dt.datetime, dated: bool) -> str:
    when = _et_dated if dated else _et
    if reading is None:
        return f"no {label} reading"
    gap = (at - reading.at).total_seconds()
    return (f"{label} reading {when(reading.at)} ({_gap_words(gap)} before {label} at "
            f"{when(at)})")


def summarize_contract_greeks(rows: Iterable[Mapping[str, object]], occ_symbol: str,
                              entry_at: dt.datetime, exit_at: dt.datetime, *,
                              skipped_files: Sequence[str] = ()
                              ) -> ContractGreeksSummary | InsufficientGreeks:
    """The contract's Greeks at entry and at exit, from recorded option-book rows.

    ``rows`` are option-book rows (``load_option_book(...).to_dict("records")`` or the
    same shape). Rows of any other contract are ignored. Each side uses the newest fresh
    reading at or before its moment, within :data:`READING_LOOKBACK_S`. ``skipped_files``
    is ``load_option_book``'s own ``attrs["skipped_files"]``: when a side is missing and a
    file was unreadable, the reason says the book was partly unreadable, not empty.
    """
    if entry_at.tzinfo is None or exit_at.tzinfo is None:
        return InsufficientGreeks("NAIVE_TIMESTAMP", None, None, None,
                             "Entry and exit times must carry a time zone; nothing is "
                             "stated.")
    contract = _contract_label(occ_symbol)
    if contract is None:
        return InsufficientGreeks("NOT_AN_OCC_SYMBOL", None, None, None,
                             "The contract could not be read as an OCC symbol; nothing "
                             "is stated.")
    if exit_at < entry_at:
        return InsufficientGreeks("EXIT_BEFORE_ENTRY", contract, None, None,
                             f"The exit time for {contract} is before its entry time; "
                             f"nothing is stated.")
    readings = [g for row in rows if row.get("occ_symbol") == occ_symbol
                and (g := _greeks_from_row(row)) is not None]
    entry, entry_refused = _point_at(readings, entry_at)
    exit_, exit_refused = _point_at(readings, exit_at)
    dated = market_date(entry_at) != market_date(exit_at)
    if entry is None or exit_ is None:
        side = ("NO_ENTRY_AND_EXIT_READING" if entry is None and exit_ is None
                else "NO_ENTRY_READING" if entry is None else "NO_EXIT_READING")
        notes = []
        if (entry is None and entry_refused) or (exit_ is None and exit_refused):
            notes.append(f"a reading in the window came from a chain older than "
                         f"{STALE_AFTER_S:.0f} s or of unknown age")
        if skipped_files:
            side += "_BOOK_PARTLY_UNREADABLE"
            notes.append(f"{len(skipped_files)} option-book file(s) could not be read")
        note = f" ({'; '.join(notes)})" if notes else ""
        missing = " and ".join(name for name, r in (("entry", entry), ("exit", exit_))
                               if r is None)
        return InsufficientGreeks(side, contract, entry, exit_, (
            f"No fresh recorded Greeks for {contract} in the "
            f"{READING_LOOKBACK_S / 60:.0f} minutes before {missing}{note}; the change "
            f"over the hold is not stated."))
    if entry.at == exit_.at:
        return InsufficientGreeks("SAME_SNAPSHOT", contract, entry, exit_, (
            f"Entry and exit of {contract} fall inside one recorded snapshot "
            f"({_et_dated(entry.at)}); no change can be measured."))
    lines = [
        f"{contract}: {_moment('entry', entry, entry_at, dated)}; "
        f"{_moment('exit', exit_, exit_at, dated)}.",
        *(_greek_line(name, getattr(entry, name), getattr(exit_, name))
          for name in ("delta", "gamma", "theta", "vega", "iv")),
    ]
    if entry.greeks_source != exit_.greeks_source:
        lines.append(f"Entry Greeks are {entry.greeks_source or 'of unstated origin'} and "
                     f"exit Greeks are {exit_.greeks_source or 'of unstated origin'}: the "
                     f"change mixes two models.")
    if entry.source != exit_.source:
        lines.append(f"Entry and exit readings come from different chain sources "
                     f"({entry.source or 'unstated'} and {exit_.source or 'unstated'}).")
    return ContractGreeksSummary(contract, entry, exit_, tuple(lines), "\n".join(lines))


def _rows_of(result: object) -> tuple[list[Mapping[str, object]], list[str]]:
    """Row mappings and skipped files from a loader's result.

    ``load_option_book`` returns a DataFrame. This package may not import pandas, so it
    is read by its own two methods: ``to_dict("records")`` and ``attrs``.
    """
    to_dict = getattr(result, "to_dict", None)
    if callable(to_dict):
        attrs = getattr(result, "attrs", None)
        skipped = attrs.get("skipped_files", []) if isinstance(attrs, dict) else []
        return list(to_dict("records")), [str(s) for s in skipped]
    if isinstance(result, Iterable):
        return [r for r in result if isinstance(r, Mapping)], []
    raise TypeError(f"the loader returned {type(result).__name__}, not rows")


def contract_greeks_at_entry_exit(occ_symbol: str, entry_at: dt.datetime,
                                  exit_at: dt.datetime, *, load_book: BookLoader
                                  ) -> ContractGreeksSummary | InsufficientGreeks:
    """Read the contract's recorded Greeks at entry and exit, and summarise the change.

    ``load_book`` is ``load_option_book`` with its root and :data:`GREEKS_COLUMNS` bound
    (see the module docstring). It is called once per side, for only the Eastern market
    dates that side's lookback window covers, filtered to this one contract, so a
    multi-week hold does not read the weeks between. A loader that raises is
    :class:`InsufficientGreeks`, never an exception into the caller.
    """
    if entry_at.tzinfo is None or exit_at.tzinfo is None:
        return summarize_contract_greeks((), occ_symbol, entry_at, exit_at)
    rows: list[Mapping[str, object]] = []
    skipped: list[str] = []
    lookback = dt.timedelta(seconds=READING_LOOKBACK_S)
    spans = sorted({(market_date(at - lookback), market_date(at)) for at in (entry_at, exit_at)})
    try:
        for start, end in spans:
            got, missed = _rows_of(load_book(start, end, occ_symbols=[occ_symbol]))
            rows.extend(got)
            skipped.extend(missed)
    except Exception as exc:                       # a summary never raises into its caller
        contract = _contract_label(occ_symbol)
        return InsufficientGreeks(f"BOOK_UNREADABLE {type(exc).__name__}", contract, None, None,
                             f"The option book could not be read for "
                             f"{contract or 'this contract'}; nothing is stated.")
    return summarize_contract_greeks(rows, occ_symbol, entry_at, exit_at,
                                     skipped_files=tuple(dict.fromkeys(skipped)))
