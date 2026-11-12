#!/usr/bin/env python
"""The nightly open-clock replay: would buying in the drive's direction early have paid?

An **analysis tool, off the trading path**. It reads the bot's own recorded
Webull option book (``parquet_dir``) and, read-only, the account history in the
ledger (``sqlite_path``, opened ``mode=ro``). It builds no broker client,
reaches no network, places, cancels, amends and previews nothing, and imports
nothing from the trading adapters. Run it after the close:

    python scripts/replay_open_clocks.py
    python scripts/replay_open_clocks.py --opens opens.json
    python scripts/replay_open_clocks.py --parquet DIR --sqlite FILE --start 2026-09-28

**The question.** The opening drive first buys at 09:46. The board's lesson 8
says the money may have been in the first minutes. Three recorded mornings said
"enter earlier" paid, and three mornings cannot be told from chance, so the
question is asked of every session the recorder captures, under a protocol that
was frozen *before* those sessions arrived so that no later session can be
chosen to fit. ``docs/audit/research/open-and-events.md`` section 4 item 1 is
the design; this file implements it and nothing else.

**The frozen protocol.**

* Signal: ``|last - official open| / open >= opening_drive_move_threshold`` (0.30% when this
  protocol was frozen; the shipped value is read, and printed in the report header) at the clock, on the
  snapshot's *own* real-time ``underlying_last``. One official open per date:
  the first value read after the 09:30 bar is final and is never revised in
  the run. A second value for the same date produces a sensitivity line, not a
  second run.
* Contract: ``tbot.shadow_learning.compute.opening_drive.select_contract``, **imported, not
  copied**. A reference prototype re-implemented it, and two copies of a rule is
  the defect ``tbot.research.option_book_replay`` documents. Budget: 25% of
  **buying power** at 09:30 (R2's cap), not of equity.
* Clocks 09:31, 09:35, 09:40, 09:46 ET. Holds 15, 45 and 120 minutes. A
  pessimistic arm adds one snapshot of delay on each leg.
* Fill: buy at the ask, sell at the bid, ``$0.05 + $0.07`` fees. A snapshot is
  usable only from its own ``ingest_ts``: a decision at a clock may act only on
  what this machine already held. An exit more than 150 s after its nominal time
  is **unresolved**, never zero. A session whose book has no snapshot inside
  the clock's minute is excluded and counted.
* Report per clock: sessions, total and mean net P&L, wins and a session-level
  bootstrap interval; ``INSUFFICIENT`` below the repository's sample floor
  (imported from ``tbot.research.metrics``, not retyped).

**The promotion rule is printed, never applied.** A clock is eligible for a
paper shadow only if, at ``n >= 30`` sessions, the mean 45-minute net P&L is
above zero with a 95% session-bootstrap lower bound above zero in the whole
sample *and* in each half of it, and the pessimistic arm is also above zero.
Otherwise the answer is "no edge shown". Nothing here promotes anything, and
nothing here says the drive has an edge at any clock.

**The four things.** Writer: ``OptionBookRecorder`` via
``Application._record_history``, once per 60-second cycle. Reader: this script,
run after the close. Across a restart: stateless, it recomputes from disk, so
there is nothing to lose. Venue: only ``webull_chain`` rows are used; a
snapshot from any other source is counted and ignored, never merged.

**What is not replayed, and what that does to the numbers.** The volatility
surface's RICH skip, the repriced limit, the later risk-engine gates and the
exit ladder's stop and trail are not replayed (fixed holds instead). The base
arm fills at the entry snapshot's own displayed ask, which flatters; the
pessimistic arm is the check on that. The recorded ``underlying_last`` is
fresher than the five-minute series the live drive read, so the signal is a
best case.

**Where the official open comes from.** The recorder does not store it, and
nothing durable does: the bot's own number survives only in the decision
rationale of the days it fired. So the open is read from ``--opens`` (a JSON map
``{"2026-09-28": 368.75}``) first, then from the rationale of the ledger's own
buys, earliest reading first. A date with no open is excluded and counted, not
estimated.

**A rationale-sourced open is a look-ahead, and the verdict knows it.** It exists
only on days the drive bought, at 09:46 or later. A session whose move faded
before then has no logged open and is dropped from the 09:31, 09:35 and 09:40
clocks, so the sessions that remain are those where the move persisted: chosen by
a print the early clock could not have seen, which can only flatter continuation.
Every trade therefore carries where its open came from, each clock's block says
so, and when the rule's numbers pass on a sample containing any open that is not
from ``--opens``, the verdict is ``withheld``, not ``rule satisfied``, and the run
exits ``SELECTED_EXIT`` (5), not 0. A sample that fails the rule is still "no
edge shown": selection cannot have hurt it. Exit codes: 0 only at the floor on an
unselected sample; 4 below the floor; 5 at the floor on a selected one; 6 when
``--opens`` is given but lacks a replayed session (the dates are named and no
result is printed: a partial file selects the sample by omission).

**Not built, and why.** A durable writer of the official open (one number per
session, written once the 09:30 bar is final) would remove the selection, but it
lives in ``src/`` (the recorder or the bar store) and this tool touches nothing
there. Until the architect decides it, the operator supplies ``--opens`` for every
recorded session, or the verdict stays withheld.
"""

from __future__ import annotations

import argparse
import bisect
import dataclasses
import datetime as dt
import json
import math
import re
import sqlite3
import sys
import urllib.parse
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tbot.config import load_config
from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.market_calendar import ET
from tbot.research.metrics import MIN_SAMPLE
from tbot.research.option_book_replay import (
    BookQuote,
    book_dates_on_disk,
    iter_book_snapshots,
)
from tbot.shadow_learning.compute.opening_drive import (
    _MOVE_EPS,
    DriveReading,
    drive_budget,
    select_contract,
)
from tbot.storage.option_book import load_option_book

SOURCE = "webull_chain"
"""The only venue read. Every other source's rows are counted and ignored."""

CLOCKS: tuple[str, ...] = ("09:31", "09:35", "09:40", "09:46")
HOLDS_MIN: tuple[int, ...] = (15, 45, 120)
PROMOTION_HOLD_MIN = 45
"""The hold the promotion rule is written on."""

BUY_FEE_USD = 0.05
SELL_FEE_USD = 0.07
"""The ledger's own per-contract figures, frozen into the protocol."""

MAX_EXIT_LAG_S = 150.0
"""An exit this long after its nominal time is unresolved, never zero.

Also the longest hop between two consecutive snapshots that a one-snapshot
delay may span: a delay across a recording hole is the hole, not a delay.
"""

ACCOUNT_MAX_AGE_S = 900.0
"""How stale the buying-power reading may be at 09:30 before the session is
excluded. The budget is 25% of a number; an old number is a different budget."""

BOOTSTRAP_RESAMPLES = 10_000
BOOTSTRAP_SEED = 20261001
"""Fixed, so the same book prints the same interval twice."""

INSUFFICIENT_EXIT = 4
"""Below the sample floor. Deliberately not 0: an insufficient run measured the
pipeline, not an edge, and a cron job reads an exit code and not a banner."""

SELECTED_EXIT = 5
"""At the sample floor, but at least one session's open came from a source that
exists only on days the drive later fired. Not 0 for the same reason."""

PARTIAL_OPENS_EXIT = 6
"""``--opens`` was given but does not cover every replayed session. Refused, not
concluded: the sessions left out are dropped from the clocks, so the sample that
remains is whichever the file happened to list, and every one of those would
still be tagged as unselected."""

OPEN_FROM_FILE = "opens file"
"""The operator's ``--opens`` map: supplied for a session whether or not the
drive fired, so it does not select the sample."""

OPEN_FROM_LEDGER = "ledger rationale"
"""The open the drive printed in the rationale of one of its own buys. It exists
only for a session the drive bought in, at 09:46 or later."""

OPEN_UNKNOWN = "unknown"

UNSELECTED_OPEN_SOURCES = frozenset({OPEN_FROM_FILE})
"""The only provenance that does not condition a session on a later print.
Anything else, including a source this code has never heard of, counts as
selected: the safe direction for a verdict is to withhold it."""

EXTRA_COLUMNS = ["source", "ingest_ts", "underlying_last", "root", "open_interest",
                 "iv", "gamma", "vega", "volume", "last"]
"""The columns ``select_contract`` needs that ``BookQuote`` does not carry."""

_ROUND_TRIP_FEES = BUY_FEE_USD + SELL_FEE_USD

# the drive's own rationale, e.g. "-1.58% from the 368.75 open clears +/-0.30%"
_OPEN_IN_RATIONALE = re.compile(r"from the (\d+(?:\.\d+)?) open clears")

STATUS_NO_SNAPSHOT = "no snapshot inside the clock's minute"
STATUS_NO_OPEN = "no official open for the date"
STATUS_NO_ACCOUNT = "no buying power read at 09:30"
STATUS_NO_LAST = "snapshot carries no underlying_last"
STATUS_INSIDE = "move inside the threshold"
STATUS_NO_CONTRACT = "signal, but no contract passes the drive's filters"
STATUS_TRADED = "traded"


# ----------------------------------------------------------------- the rule
def rule_config(share: float | None = None) -> dict:
    """The drive's configuration as shipped, with no environment overlaid.

    ``load_config({})`` is the defaults and nothing else, so the same code
    gives the same rule on every machine and on every night. A protocol frozen
    in advance cannot follow a settings row that someone changes tomorrow; the
    parameters in force are printed in every report so a drift is visible.
    ``share`` overrides the drive's budget share, which was 0.5 until
    2026-09-30 and is 1.0 now (needed to replay the real entries that were
    placed at half size).
    """
    cfg = load_config({})
    if share is not None:
        cfg["opening_drive_budget_share"] = float(share)
    return cfg


@dataclasses.dataclass(frozen=True, slots=True)
class AccountPoint:
    as_of: dt.datetime
    equity: float
    buying_power: float


def entry_budget(account: AccountPoint, cfg: Mapping) -> float:
    """What the drive may spend on one contract: its share of R2's cap.

    R2's cap is ``max_position_fraction`` of **buying power**. It is not a
    fraction of equity: on the recorded mornings equity ran $100-180 above
    buying power, and a cap taken from equity reproduced 5 of the 12 contracts
    the bot really bought where buying power reproduces 11.
    """
    return drive_budget(dict(cfg), live_cap=float(cfg["max_position_fraction"])
                        * account.buying_power)


def account_at(history: Sequence[AccountPoint], when: dt.datetime, *,
               max_age_s: float = ACCOUNT_MAX_AGE_S) -> AccountPoint | None:
    """The latest account reading at or before ``when``, if it is recent enough.

    ``history`` is sorted by ``as_of``. ``None`` when there is none or the
    newest is older than ``max_age_s``: unknown is not zero, and an old reading
    is not a reading of the morning.
    """
    if when.tzinfo is None:
        raise ValueError("account_at needs a timezone-aware time")
    stamps = [p.as_of for p in history]
    i = bisect.bisect_right(stamps, when)
    if i == 0:
        return None
    point = history[i - 1]
    if (when - point.as_of).total_seconds() > max_age_s:
        return None
    return point


def _num(value: object) -> float | None:
    """A finite float, or ``None``. A null and a NaN both mean unknown."""
    if value is None:
        return None
    try:
        out = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def to_option_quote(q: BookQuote, extra: Mapping[str, object] | None) -> OptionQuote:
    """One recorded row as the ``OptionQuote`` ``select_contract`` reads.

    Unknown stays unknown. A missing price, delta, open interest or volatility
    becomes NaN, which every comparison in the drive's filters refuses; a
    missing theta stays ``None``, which the drive's own decay test reads as
    "charge it at the assumed rate" and so refuses too. Nothing absent becomes
    a zero or an optimistic number.
    """
    extra = extra or {}
    nan = float("nan")

    def f(v: object) -> float:
        n = _num(v)
        return nan if n is None else n

    root = extra.get("root")
    if not isinstance(root, str) or not root:
        root = q.occ_symbol[:-15]
    volume = _num(extra.get("volume"))
    oi = _num(extra.get("open_interest"))
    iv = _num(extra.get("iv"))
    vega = _num(extra.get("vega"))
    return OptionQuote(
        occ_symbol=q.occ_symbol, root=root, expiry=q.expiry, right=q.right,
        strike=q.strike, bid=f(q.bid), ask=f(q.ask),
        bid_size=q.bid_size, ask_size=q.ask_size,
        last=f(extra.get("last")), volume=f(volume), open_interest=f(oi),
        iv=f(iv), delta=f(q.delta), gamma=f(extra.get("gamma")),
        theta=_num(q.theta),                         # None stays None
        vega=f(vega),
        volume_known=volume is not None, open_interest_known=oi is not None,
        iv_known=iv is not None, vega_known=vega is not None,
    )


def pick_contract(quotes: Sequence[OptionQuote], *, direction: str, move: float,
                  official_open: float, last: float, asof: dt.date,
                  budget: float, cfg: Mapping, at: dt.datetime,
                  ingest_ts: dt.datetime) -> OptionQuote | None:
    """The contract the drive would buy: ``select_contract``, called, not copied."""
    snapshot = ChainSnapshot(source=SOURCE, snapshot_ts=ingest_ts, ingest_ts=ingest_ts,
                             spot=last, quotes=list(quotes))
    reading = DriveReading(at=at, fires=True, in_window=True, direction=direction,
                           move=move, session_open=official_open, last=last,
                           why="open-clock replay")
    return select_contract(snapshot, reading, asof=asof, config=dict(cfg),
                           budget=budget)


# ------------------------------------------------------------------ the book
@dataclasses.dataclass(frozen=True, slots=True)
class Snap:
    """One recorded ``webull_chain`` capture, placed on the clock it was held on."""

    key: str
    taken_at: dt.datetime
    ingest_ts: dt.datetime
    """When this machine received it. The only moment a decision may use it."""

    underlying_last: float | None
    """This snapshot's own real-time print, never a later one."""

    quotes: Mapping[str, BookQuote]


@dataclasses.dataclass(slots=True)
class Extras:
    """The selection fields ``BookQuote`` does not carry, by snapshot."""

    frame: object
    by_key: dict[str, object]

    def rows(self, key: str) -> dict[str, dict]:
        idx = self.by_key.get(key)
        if idx is None:
            return {}
        sub = self.frame.iloc[idx]                      # type: ignore[attr-defined]
        return {r["occ_symbol"]: r for r in sub.to_dict("records")}


@dataclasses.dataclass(slots=True)
class DayBook:
    day: dt.date
    snaps: list[Snap]
    extras: Extras | None
    foreign_snapshots: int = 0
    """Snapshots of any other source: counted, never merged."""

    undated_snapshots: int = 0
    unreadable_files: int = 0

    @property
    def ingests(self) -> list[dt.datetime]:
        return [s.ingest_ts for s in self.snaps]


def _snapshot_ingest(quotes: Mapping[str, BookQuote]) -> dt.datetime | None:
    stamps = [q.ingest_ts for q in quotes.values() if q.ingest_ts is not None]
    return min(stamps) if stamps else None


def load_day_book(parquet_dir: str | Path, day: dt.date) -> DayBook | None:
    """One Eastern session of recorded ``webull_chain`` snapshots, or ``None``.

    The timeline and the quotes come from ``iter_book_snapshots`` (which
    de-duplicates, refuses a snapshot that mixes sources and keeps going past an
    unreadable file); the selection fields come from ``load_option_book``. Both
    read the same files with the same natural-key de-duplication, so a row means
    the same thing in each.
    """
    skipped: list[tuple[dt.date, Path]] = []
    snaps: list[Snap] = []
    foreign = 0
    undated = 0
    raw = list(iter_book_snapshots(parquet_dir, start=day, end=day, skipped=skipped))
    for bs in raw:
        if bs.source != SOURCE:
            foreign += 1
            continue
        ingest = _snapshot_ingest(bs.quotes)
        if ingest is None:
            undated += 1
            continue
        snaps.append(Snap(key=bs.snapshot_key, taken_at=bs.taken_at, ingest_ts=ingest,
                          underlying_last=None, quotes=bs.quotes))
    if not snaps:
        return None

    frame = load_option_book(parquet_dir, day, day, columns=EXTRA_COLUMNS)
    frame = frame[frame["source"] == SOURCE].reset_index(drop=True)
    lasts = frame.groupby("snapshot_key")["underlying_last"].first()
    snaps = [dataclasses.replace(s, underlying_last=_num(lasts.get(s.key))) for s in snaps]
    snaps.sort(key=lambda s: (s.ingest_ts, s.key))
    extras = Extras(frame=frame, by_key=dict(frame.groupby("snapshot_key").indices))
    return DayBook(day=day, snaps=snaps, extras=extras, foreign_snapshots=foreign,
                   undated_snapshots=undated, unreadable_files=len(skipped))


def clock_index(book: DayBook, hhmm: str) -> int | None:
    """The first snapshot this machine **held** inside the clock's Eastern minute.

    By ``ingest_ts``, not ``snapshot_ts``: a capture stamped 09:35:58 that
    arrived at 09:36:04 was not in hand at 09:35, and a decision at the 09:35
    clock cannot act on it.
    """
    h, m = (int(x) for x in hhmm.split(":"))
    lo = dt.datetime.combine(book.day, dt.time(h, m), tzinfo=ET)
    hi = lo + dt.timedelta(minutes=1)
    i = bisect.bisect_left(book.ingests, lo)
    if i < len(book.snaps) and book.snaps[i].ingest_ts < hi:
        return i
    return None


def read_signal(snap: Snap, official_open: float, threshold: float
                ) -> tuple[str | None, float | None]:
    """``(direction, move)`` from this snapshot's own print against the open.

    Point in time: nothing but ``snap`` is read, so a print that arrived after
    the snapshot cannot move the signal. ``direction`` is ``None`` when the move
    is inside the threshold, and both are ``None`` when the snapshot carries no
    print (unknown is not zero).
    """
    if snap.underlying_last is None or official_open <= 0:
        return None, None
    move = (snap.underlying_last - official_open) / official_open
    if abs(move) + _MOVE_EPS < threshold:
        return None, move
    return ("up" if move > 0 else "down"), move


# ------------------------------------------------------------------ outcomes
@dataclasses.dataclass(frozen=True, slots=True)
class Leg:
    """One hold on one arm. ``pnl`` is ``None`` for an unresolved exit, never 0."""

    pnl: float | None
    exit_bid: float | None
    why: str = ""


def _bid(snap: Snap, symbol: str) -> float | None:
    q = snap.quotes.get(symbol)
    return None if q is None else _num(q.bid)


def _hop_ok(snaps: Sequence[Snap], a: int, b: int) -> bool:
    return all((snaps[m].ingest_ts - snaps[m - 1].ingest_ts).total_seconds()
               <= MAX_EXIT_LAG_S for m in range(a + 1, b + 1))


def value_exit(book: DayBook, i_entry: int, symbol: str, ask_entry: float,
               hold_min: int, *, delay_snaps: int = 0) -> Leg:
    """Sell at the bid of the first snapshot held at or after entry + hold.

    ``i_entry`` is the snapshot the buy is priced on. ``delay_snaps`` adds that
    many snapshots of delay to the *sale*; the buy's own delay is the caller
    choosing a later ``i_entry``. The sale is unresolved, not zero, when the
    first snapshot at or after the nominal exit is more than 150 s late (a
    recording hole), when a delay snapshot sits across such a hole, or when the
    contract is absent from the snapshot and the next three.

    A bid of exactly zero is a quote: the position had no bid and is valued at
    zero, flagged. A missing bid is not a zero bid.
    """
    snaps = book.snaps
    nominal = snaps[i_entry].ingest_ts + dt.timedelta(minutes=hold_min)
    j = bisect.bisect_left(book.ingests, nominal)
    if j >= len(snaps):
        return Leg(None, None, "unresolved: the recording ends before the exit time")
    lag = (snaps[j].ingest_ts - nominal).total_seconds()
    if lag > MAX_EXIT_LAG_S:
        return Leg(None, None, f"unresolved: recording gap, next snapshot is {lag:.0f}s "
                               f"after the exit time")
    k = j + delay_snaps
    if k >= len(snaps) or not _hop_ok(snaps, j, k):
        return Leg(None, None, "unresolved: the delay snapshot is missing or across a "
                               "recording gap")
    note = ""
    for step in range(4):
        idx = k + step
        if idx >= len(snaps) or not _hop_ok(snaps, k, idx):
            break
        bid = _bid(snaps[idx], symbol)
        if bid is not None:
            if step:
                note = f"contract absent at the exit snapshot; used +{step} snapshot(s)"
            if bid <= 0:
                note = (note + "; " if note else "") + "bid is 0: valued at 0"
            return Leg((bid - ask_entry) * 100.0 - _ROUND_TRIP_FEES, bid, note)
    return Leg(None, None, "unresolved: contract absent for 3 further snapshots, "
                           "not counted as zero")


@dataclasses.dataclass(frozen=True, slots=True)
class Trade:
    day: dt.date
    clock: str
    direction: str
    move: float
    official_open: float
    underlying: float
    symbol: str
    delta: float
    ask: float
    bid: float
    budget: float
    entered_at: dt.datetime
    base: Mapping[int, Leg]
    pess: Mapping[int, Leg]
    open_source: str = OPEN_UNKNOWN
    """Where ``official_open`` was read from. Travels to the verdict."""


@dataclasses.dataclass(frozen=True, slots=True)
class ClockResult:
    day: dt.date
    clock: str
    status: str
    trade: Trade | None = None


def _chain_for(book: DayBook, i: int) -> list[OptionQuote]:
    snap = book.snaps[i]
    extra = book.extras.rows(snap.key) if book.extras is not None else {}
    return [to_option_quote(q, extra.get(sym)) for sym, q in snap.quotes.items()]


def replay_day(book: DayBook, *, official_open: float | None,
               account: AccountPoint | None, cfg: Mapping,
               clocks: Sequence[str] = CLOCKS,
               holds: Sequence[int] = HOLDS_MIN,
               open_source: str = OPEN_UNKNOWN) -> list[ClockResult]:
    """Every clock of one session, each with the reason it did or did not trade.

    ``open_source`` is where the official open was read from; it is stamped on
    every trade so the verdict can tell a sample that was selected by a later
    print from one that was not.
    """
    out: list[ClockResult] = []
    threshold = float(cfg["opening_drive_move_threshold"])
    budget = None if account is None else entry_budget(account, cfg)
    for hhmm in clocks:
        i = clock_index(book, hhmm)
        if i is None:
            out.append(ClockResult(book.day, hhmm, STATUS_NO_SNAPSHOT))
            continue
        if official_open is None:
            out.append(ClockResult(book.day, hhmm, STATUS_NO_OPEN))
            continue
        if budget is None:
            out.append(ClockResult(book.day, hhmm, STATUS_NO_ACCOUNT))
            continue
        snap = book.snaps[i]
        direction, move = read_signal(snap, official_open, threshold)
        if move is None:
            out.append(ClockResult(book.day, hhmm, STATUS_NO_LAST))
            continue
        if direction is None:
            out.append(ClockResult(book.day, hhmm, STATUS_INSIDE))
            continue
        chosen = pick_contract(
            _chain_for(book, i), direction=direction, move=move,
            official_open=official_open, last=float(snap.underlying_last),
            asof=book.day, budget=budget, cfg=cfg,
            at=snap.ingest_ts.astimezone(ET), ingest_ts=snap.ingest_ts)
        if chosen is None:
            out.append(ClockResult(book.day, hhmm, STATUS_NO_CONTRACT))
            continue
        ask = float(chosen.ask)
        base = {h: value_exit(book, i, chosen.occ_symbol, ask, h) for h in holds}
        pess = {h: _pessimistic(book, i, chosen.occ_symbol, h) for h in holds}
        out.append(ClockResult(book.day, hhmm, STATUS_TRADED, Trade(
            day=book.day, clock=hhmm, direction=direction, move=move,
            official_open=official_open, underlying=float(snap.underlying_last),
            symbol=chosen.occ_symbol, delta=float(chosen.delta), ask=ask,
            bid=float(chosen.bid), budget=budget, entered_at=snap.ingest_ts,
            base=base, pess=pess, open_source=open_source)))
    return out


def _pessimistic(book: DayBook, i: int, symbol: str, hold: int) -> Leg:
    """One snapshot of delay on each leg: buy at the next ask, sell one later."""
    snaps = book.snaps
    if i + 1 >= len(snaps) or not _hop_ok(snaps, i, i + 1):
        return Leg(None, None, "unresolved: no delayed entry snapshot inside a "
                               "recording-gap-free hop")
    q = snaps[i + 1].quotes.get(symbol)
    ask = None if q is None else _num(q.ask)
    if ask is None or ask <= 0:
        return Leg(None, None, "unresolved: contract not quoted at the delayed entry")
    return value_exit(book, i + 1, symbol, ask, hold, delay_snaps=1)


# --------------------------------------------------------------- the opens
def choose_open(candidates: Sequence[tuple[str, float]]
                ) -> tuple[tuple[str, float] | None, list[tuple[str, float]]]:
    """``(used, others)``: the first reading wins and is never revised.

    ``candidates`` are ``(provenance, open)`` in the order they were read. The
    others are returned only so a sensitivity line can show them; they are not
    a second run.
    """
    valid = [(src, px) for src, px in candidates if _num(px) is not None and px > 0]
    if not valid:
        return None, []
    used = valid[0]
    others: list[tuple[str, float]] = []
    for src, px in valid[1:]:
        # a reading is "other" only if it disagrees, and each value is shown once:
        # the drive logs its open on every fire, so the same figure arrives often
        if abs(px - used[1]) > 1e-9 and all(abs(px - o[1]) > 1e-9 for o in others):
            others.append((src, px))
    return used, others


def sensitivity_line(book: DayBook, used: tuple[str, float],
                     others: Sequence[tuple[str, float]], cfg: Mapping) -> list[str]:
    """What the other readings of the open would have changed, without a rerun."""
    threshold = float(cfg["opening_drive_move_threshold"])
    lines = []
    for src, alt in others:
        differ = []
        for hhmm in CLOCKS:
            i = clock_index(book, hhmm)
            if i is None:
                continue
            a = read_signal(book.snaps[i], used[1], threshold)[0]
            b = read_signal(book.snaps[i], alt, threshold)[0]
            if a != b:
                differ.append(f"{hhmm} ({a or 'no signal'} -> {b or 'no signal'})")
        lines.append(
            f"sensitivity {book.day}: used {used[1]:.2f} ({used[0]}); {src} read "
            f"{alt:.2f} ({(alt / used[1] - 1):+.2%}). Signal status would differ at: "
            f"{', '.join(differ) if differ else 'no clock'}. Not a second run.")
    return lines


def load_opens_file(path: str | Path | None) -> tuple[dict[dt.date, float], list[str]]:
    """``{date: open}`` from a JSON map, and what was ignored and why."""
    if path is None:
        return {}, []
    problems: list[str] = []
    out: dict[dt.date, float] = {}
    try:
        raw = json.loads(Path(path).read_text())
    except (OSError, ValueError) as exc:
        return {}, [f"opens file {path} unreadable ({type(exc).__name__}); ignored"]
    if not isinstance(raw, dict):
        return {}, [f"opens file {path} is not a JSON object; ignored"]
    for key, value in raw.items():
        try:
            day = dt.date.fromisoformat(str(key))
        except ValueError:
            problems.append(f"opens file: {key!r} is not an ISO date; ignored")
            continue
        px = _num(value)
        if px is None or px <= 0:
            problems.append(f"opens file: {key} has no usable open ({value!r}); ignored")
            continue
        out[day] = px
    return out, problems


def missing_opens(replayed: Sequence[dt.date], opens_file: Mapping[dt.date, float]
                  ) -> list[dt.date]:
    """The replayed sessions the operator's ``--opens`` map gives no usable open for.

    Only meaningful when ``--opens`` was supplied. The "opens file" provenance
    is the one that does not select the sample, and it earns that only if it
    covers EVERY session that was replayed: a file that lists some of them
    leaves the rest with no official open, so they drop out of the clocks and
    the sessions that remain were chosen by the file's author.
    """
    return sorted(d for d in set(replayed) if d not in opens_file)


def _ro_connect(path: str | Path) -> sqlite3.Connection:
    """The ledger, read-only. A study must not be able to write what it measures."""
    uri = "file:" + urllib.parse.quote(str(Path(path).resolve())) + "?mode=ro"
    return sqlite3.connect(uri, uri=True)


def _utc(text: str) -> dt.datetime:
    ts = dt.datetime.fromisoformat(text)
    if ts.tzinfo is None:
        raise ValueError(f"ledger timestamp {text!r} is naive")
    return ts.astimezone(dt.UTC)


def read_ledger(sqlite_path: str | Path
                ) -> tuple[list[AccountPoint], dict[dt.date, list[tuple[str, float]]]]:
    """Account history and the opens the drive logged, both read-only.

    The logged opens come from the rationale of the ledger's own buys, earliest
    first, per Eastern date. ``([], {})`` when the file cannot be read.
    """
    try:
        con = _ro_connect(sqlite_path)
    except sqlite3.Error:
        return [], {}
    try:
        accounts = [AccountPoint(_utc(a), float(e), float(b)) for a, e, b in con.execute(
            "select as_of, equity, buying_power from account_snapshot order by as_of")
            if e is not None and b is not None]
        logged: dict[dt.date, list[tuple[str, float]]] = {}
        for as_of, rationale in con.execute(
                "select as_of, rationale from decision where action = 'buy' "
                "order by as_of"):
            m = _OPEN_IN_RATIONALE.search(rationale or "")
            if not m:
                continue
            day = _utc(as_of).astimezone(ET).date()
            logged.setdefault(day, []).append((OPEN_FROM_LEDGER, float(m.group(1))))
        return accounts, logged
    except (sqlite3.Error, ValueError):
        return [], {}
    finally:
        con.close()


# -------------------------------------------------------------------- stats
def bootstrap_interval(values: Sequence[float], *, level: float = 0.95
                       ) -> tuple[float, float]:
    """A percentile interval for the mean, resampling whole sessions."""
    arr = np.asarray(values, dtype=float)
    rng = np.random.default_rng(BOOTSTRAP_SEED)
    idx = rng.integers(0, len(arr), size=(BOOTSTRAP_RESAMPLES, len(arr)))
    means = arr[idx].mean(axis=1)
    tail = (1.0 - level) / 2.0 * 100.0
    return (float(np.percentile(means, tail)), float(np.percentile(means, 100.0 - tail)))


@dataclasses.dataclass(frozen=True, slots=True)
class Summary:
    n: int
    total: float
    wins: int
    insufficient: bool
    mean: float | None
    interval: tuple[float, float] | None


def summarise(values: Sequence[float]) -> Summary:
    """The statistics, or ``INSUFFICIENT`` with only the counts and the sum.

    Below the sample floor the mean and the interval are not computed at all,
    so there is nothing to misread as a finding. The floor is imported.
    """
    n = len(values)
    total = float(sum(values))
    wins = sum(1 for v in values if v > 0)
    if n < MIN_SAMPLE:
        return Summary(n, total, wins, True, None, None)
    return Summary(n, total, wins, False, total / n, bootstrap_interval(values))


def _values(trades: Sequence[Trade], hold: int, arm: str) -> list[float]:
    out = []
    for t in trades:
        leg = (t.base if arm == "base" else t.pess)[hold]
        if leg.pnl is not None:
            out.append(leg.pnl)
    return out


def _unresolved(trades: Sequence[Trade], hold: int, arm: str) -> int:
    return sum(1 for t in trades
               if (t.base if arm == "base" else t.pess)[hold].pnl is None)


PROMOTION_RULE = (
    "Promotion rule (printed, not applied; nothing here promotes anything): a clock "
    f"is eligible for a paper shadow only if, at n >= {MIN_SAMPLE} sessions, the mean "
    f"{PROMOTION_HOLD_MIN}-minute net P&L is above zero with a 95% session-bootstrap "
    "lower bound above zero in the whole sample and in BOTH halves of it (split by "
    "date), and the pessimistic arm is also above zero. Otherwise: no edge shown.")


def is_selected(trades: Sequence[Trade]) -> bool:
    """Does any session in the 45-minute sample rest on a conditioned open?

    The drive logs its open only when it buys, at 09:46 or later. A session whose
    move faded before then has no logged open and is dropped, so a sample built
    from logged opens keeps the sessions where the move persisted: it is chosen by
    a print the early clocks could not have seen. Only an open supplied for the
    session regardless (``--opens``) leaves the sample unconditioned.
    """
    return any(t.open_source not in UNSELECTED_OPEN_SOURCES
               for t in trades if t.base[PROMOTION_HOLD_MIN].pnl is not None)


def promotion_check(trades: Sequence[Trade]) -> tuple[str, str]:
    """``(verdict, reason)`` for one clock. Informational only.

    verdict is ``INSUFFICIENT``, ``no edge shown``, ``withheld`` or ``rule
    satisfied``. The last is eligibility for an operator decision, not a claim
    of an edge. ``withheld`` is the rule's numbers passing on a sample that a
    later print selected (see :func:`is_selected`): that is the look-ahead the
    frozen protocol exists to prevent, so the verdict is not given. A sample
    that fails the rule is "no edge shown" either way: selection toward
    sessions where the move persisted can only flatter continuation, so there
    is nothing to withhold from a failure.
    """
    ordered = sorted(trades, key=lambda t: t.day)
    dated = [(t.day, t.base[PROMOTION_HOLD_MIN].pnl) for t in ordered]
    dated = [(d, v) for d, v in dated if v is not None]
    values = [v for _, v in dated]
    if len(values) < MIN_SAMPLE:
        return "INSUFFICIENT", (f"{len(values)} resolved session(s) at "
                                f"{PROMOTION_HOLD_MIN} minutes, floor {MIN_SAMPLE}")
    pess = _values(ordered, PROMOTION_HOLD_MIN, "pess")
    if len(pess) < MIN_SAMPLE:
        return "INSUFFICIENT", (f"pessimistic arm has {len(pess)} resolved session(s), "
                                f"floor {MIN_SAMPLE}")
    half = len(values) // 2
    parts = {"whole sample": values, "first half": values[:half],
             "second half": values[half:]}
    for name, part in parts.items():
        lo, _hi = bootstrap_interval(part)
        if not (float(np.mean(part)) > 0 and lo > 0):
            return "no edge shown", (f"{name}: mean {np.mean(part):+.2f}, 95% lower "
                                     f"bound {lo:+.2f} is not above zero")
    if not float(np.mean(pess)) > 0:
        return "no edge shown", f"pessimistic arm mean {np.mean(pess):+.2f} is not above zero"
    if is_selected(ordered):
        chosen = sum(1 for t in ordered if t.base[PROMOTION_HOLD_MIN].pnl is not None
                     and t.open_source not in UNSELECTED_OPEN_SOURCES)
        return "withheld", (
            f"the numbers pass, but {chosen} of {len(values)} sessions use an open read "
            "from the drive's own rationale, which exists only on days the drive later "
            "fired: the sample is selected by a print the clock could not have seen. "
            "Supply every session's official open with --opens to get a verdict")
    return "rule satisfied", ("eligible for an operator decision about a paper shadow; "
                              "this is not a claim of an edge")


# ------------------------------------------------------------------- the run
@dataclasses.dataclass(slots=True)
class Replay:
    results: list[ClockResult]
    days_on_disk: int
    days_replayed: list[dt.date]
    days_without_snapshots: list[dt.date]
    foreign_snapshots: int
    undated_snapshots: int
    unreadable_files: int
    open_sources: Counter
    sensitivity: list[str]
    notes: list[str]
    cfg: Mapping

    def trades(self, clock: str) -> list[Trade]:
        return [r.trade for r in self.results if r.clock == clock and r.trade is not None]

    def census(self, clock: str) -> Counter:
        return Counter(r.status for r in self.results if r.clock == clock)


def replay_sessions(parquet_dir: str | Path, *, accounts: Sequence[AccountPoint],
                    opens_file: Mapping[dt.date, float],
                    logged_opens: Mapping[dt.date, Sequence[tuple[str, float]]],
                    cfg: Mapping | None = None, start: dt.date | None = None,
                    end: dt.date | None = None) -> Replay:
    """Every recorded session, one official open each, one result per clock."""
    cfg = rule_config() if cfg is None else cfg
    on_disk = book_dates_on_disk(parquet_dir)
    results: list[ClockResult] = []
    replayed: list[dt.date] = []
    empty: list[dt.date] = []
    sources: Counter = Counter()
    sensitivity: list[str] = []
    notes: list[str] = []
    foreign = undated = unreadable = 0
    for day in on_disk:
        if (start and day < start) or (end and day > end):
            continue
        try:
            book = load_day_book(parquet_dir, day)
        except Exception as exc:
            # One corrupt session must not turn into "there is no research
            # data": it is named in the report and the others are still replayed.
            notes.append(f"{day}: could not be loaded ({type(exc).__name__}: {exc}); "
                         "excluded")
            empty.append(day)
            continue
        if book is None:
            empty.append(day)
            continue
        replayed.append(day)
        foreign += book.foreign_snapshots
        undated += book.undated_snapshots
        unreadable += book.unreadable_files
        candidates: list[tuple[str, float]] = []
        if day in opens_file:
            candidates.append((OPEN_FROM_FILE, opens_file[day]))
        candidates.extend(logged_opens.get(day, ()))
        used, others = choose_open(candidates)
        sources[used[0] if used else "none"] += 1
        if used:
            sensitivity.extend(sensitivity_line(book, used, others, cfg))
        at_open = dt.datetime.combine(day, dt.time(9, 30), tzinfo=ET)
        account = account_at(accounts, at_open)
        results.extend(replay_day(book, official_open=used[1] if used else None,
                                  account=account, cfg=cfg,
                                  open_source=used[0] if used else OPEN_UNKNOWN))
    return Replay(results=results, days_on_disk=len(on_disk), days_replayed=replayed,
                  days_without_snapshots=empty, foreign_snapshots=foreign,
                  undated_snapshots=undated, unreadable_files=unreadable,
                  open_sources=sources, sensitivity=sensitivity, notes=notes, cfg=cfg)


# ------------------------------------------------------------------- report
def _money(v: float) -> str:
    return f"{'-' if v < 0 else '+'}${abs(v):,.2f}"


def _row(label: str, s: Summary, unresolved: int) -> str:
    base = f"  {label:<18} n={s.n:<3d} total {_money(s.total):>10}  wins {s.wins}/{s.n}"
    if s.insufficient:
        tail = (f"  INSUFFICIENT (n={s.n} < {MIN_SAMPLE}): mean and interval withheld")
    else:
        lo, hi = s.interval  # type: ignore[misc]
        tail = (f"  mean {_money(s.mean)}  95% session-bootstrap interval "  # type: ignore[arg-type]
                f"[{_money(lo)}, {_money(hi)}]")
    return base + tail + (f"  unresolved {unresolved}" if unresolved else "")


def render_report(rp: Replay) -> str:
    cfg = rp.cfg
    lines = [
        "OPEN-CLOCK REPLAY. An analysis tool: it places, cancels, amends and previews no "
        "order and nothing here trades.",
        f"provenance: recorded {SOURCE} rows only; other sources are counted and never "
        "merged. Prices are quoted prices; none is modelled.",
        f"rule as shipped: delta {cfg['single_leg_delta_min']}-{cfg['single_leg_delta_max']}, "
        f"max {cfg['max_dte']} dte, min premium ${cfg['min_premium']}, spread <= "
        f"{cfg['max_spread_fraction']:.0%}, open interest >= {cfg['min_open_interest']}, "
        f"threshold {cfg['opening_drive_move_threshold']:.2%}, budget share "
        f"{cfg['opening_drive_budget_share']}, cap {cfg['max_position_fraction']:.0%} of "
        "buying power at 09:30 (not equity).",
        f"fill: buy at the ask, sell at the bid, ${BUY_FEE_USD:.2f} + ${SELL_FEE_USD:.2f} "
        f"fees; a snapshot is used only from its own ingest_ts; an exit over "
        f"{MAX_EXIT_LAG_S:.0f}s late is unresolved, never zero.",
        f"sessions: {rp.days_on_disk} date partition(s) on disk, "
        f"{len(rp.days_replayed)} with {SOURCE} snapshots"
        + (f" ({', '.join(d.isoformat() for d in rp.days_replayed)})"
           if rp.days_replayed else "")
        + f"; snapshots of another source ignored: {rp.foreign_snapshots}; undated: "
          f"{rp.undated_snapshots}; unreadable files: {rp.unreadable_files}.",
        "official opens used, by provenance: "
        + (", ".join(f"{k} {v}" for k, v in sorted(rp.open_sources.items())) or "none")
        + ". A rationale-sourced open exists only on days the drive fired: a sample "
          "that leans on them is selected by the drive's own signal.",
    ]
    lines.extend(rp.notes)
    for clock in CLOCKS:
        trades = rp.trades(clock)
        c = rp.census(clock)
        lines.append("")
        lines.append(f"CLOCK {clock} ET: {sum(c.values())} session(s) seen, "
                     f"{c[STATUS_TRADED]} traded.")
        excluded = [f"{k}: {v}" for k, v in sorted(c.items()) if k != STATUS_TRADED]
        lines.append("  not traded -- " + ("; ".join(excluded) if excluded else "none"))
        used = Counter(t.open_source for t in trades)
        lines.append("  opens in this sample: "
                     + (", ".join(f"{k} {v}" for k, v in sorted(used.items())) or "none")
                     + ("; a rationale-sourced open exists only on days the drive fired"
                        if any(k not in UNSELECTED_OPEN_SOURCES for k in used) else ""))
        for hold in HOLDS_MIN:
            lines.append(_row(f"{hold}m", summarise(_values(trades, hold, "base")),
                              _unresolved(trades, hold, "base")))
        lines.append(_row(f"{PROMOTION_HOLD_MIN}m pessimistic",
                          summarise(_values(trades, PROMOTION_HOLD_MIN, "pess")),
                          _unresolved(trades, PROMOTION_HOLD_MIN, "pess")))
        verdict, reason = promotion_check(trades)
        lines.append(f"  rule check (informational): {verdict} -- {reason}")
    lines.append("")
    lines.append(PROMOTION_RULE)
    if rp.sensitivity:
        lines.append("")
        lines.extend(rp.sensitivity)
    return "\n".join(lines)


# --------------------------------------------------------------------- main
def _date_arg(text: str) -> dt.date:
    return dt.date.fromisoformat(text)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--parquet", default=None,
                    help="parquet_dir holding option_book/ (default: config)")
    ap.add_argument("--sqlite", default=None,
                    help="the ledger, opened read-only (default: config)")
    ap.add_argument("--opens", default=None,
                    help='JSON map {"YYYY-MM-DD": official open}, read before the log')
    ap.add_argument("--start", type=_date_arg, default=None, help="first Eastern date")
    ap.add_argument("--end", type=_date_arg, default=None, help="last Eastern date")
    args = ap.parse_args(argv)

    cfg = load_config()
    parquet = Path(args.parquet or cfg["parquet_dir"])
    sqlite_path = Path(args.sqlite or cfg["sqlite_path"])

    if not book_dates_on_disk(parquet):
        print(f"option book: {parquet}/option_book -- no date partitions\n"
              "\nNO FINDING: the recorded option book is empty, so nothing can be "
              "replayed. Nothing is inferred from an absent file.")
        return INSUFFICIENT_EXIT

    accounts, logged = read_ledger(sqlite_path)
    opens_file, problems = load_opens_file(args.opens)
    rp = replay_sessions(parquet, accounts=accounts, opens_file=opens_file,
                         logged_opens=logged, start=args.start, end=args.end)
    rp.notes.extend(problems)
    if args.opens is not None:
        absent = missing_opens(rp.days_replayed, opens_file)
        if absent:
            # Before the report, not after: the per-clock rule check is itself a
            # verdict, and none may be printed on a sample the file selected.
            print(f"REFUSED: --opens {args.opens} gives no usable official open for "
                  f"{len(absent)} of {len(rp.days_replayed)} replayed session(s): "
                  + ", ".join(d.isoformat() for d in absent)
                  + ". A partial opens file leaves the sample chosen by the file, so "
                    "no result is printed. Supply every replayed session's official "
                    "open, or run without --opens.")
            for problem in problems:
                print(f"  {problem}")
            return PARTIAL_OPENS_EXIT
    if not accounts:
        rp.notes.append(f"ledger {sqlite_path}: no account history could be read "
                        "(read-only); every session is excluded for want of a budget.")
    print(render_report(rp))

    short = [c for c in CLOCKS
             if summarise(_values(rp.trades(c), PROMOTION_HOLD_MIN, "base")).insufficient]
    if short:
        print(f"\nVERDICT: INSUFFICIENT at clock(s) {', '.join(short)} against a floor of "
              f"{MIN_SAMPLE}. Refusing to conclude is the correct outcome at this sample "
              "size; this run measured the pipeline, not an edge.")
        return INSUFFICIENT_EXIT
    chosen = [c for c in CLOCKS if is_selected(rp.trades(c))]
    if chosen:
        print(f"\nVERDICT: WITHHELD at clock(s) {', '.join(chosen)}. Every clock is at the "
              f"sample floor of {MIN_SAMPLE}, but some sessions' opens come from the "
              "drive's own rationale, which exists only on days the drive fired. That "
              "sample is selected by a later print; no verdict is given on it. Supply "
              "every session's official open with --opens and run again.")
        return SELECTED_EXIT
    print(f"\nVERDICT: every clock is at or above the sample floor of {MIN_SAMPLE}. "
          "Read the rule check above; nothing has been promoted.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
