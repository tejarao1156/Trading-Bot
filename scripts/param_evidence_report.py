#!/usr/bin/env python
"""Parameter evidence, phase 1: what each real ``long_term`` lot did while held and after it was sold.

**Seen data, not evidence.** Every number this script prints comes from lots the operator has
already looked at. It describes them. It tests nothing, fits nothing and proposes no value: a
parameter learned from these lots would be learned from the same rows it was judged on. The report
says so at its top, states ``n``, and prints the word INSUFFICIENT while the count is under the
floors of CLAUDE.md section 5 (30 independent observations, 15 sessions; both imported, never
retyped). Nothing here is bot-loaded: no engine, rule or setting reads this file or its output.

For every closed lot in ``trade_postmortem`` (``strategy = 'long_term'``, one method version, rows
of two versions are never pooled) it reports:

* **while held** -- the best and the worst recorded printed bid, with the time (Eastern) and the
  ask beside each, so a bid that sat on a wide market can be seen as such;
* **after the exit** -- the highest and the lowest recorded printed bid over the rest of the exit
  session and the next two trading days (exchange calendar, never a hard-coded list), capped at
  the contract's own expiry moment, with the sale price beside them.

**Inputs, all read-only.** The live ledger is opened as ``file:<path>?mode=ro`` with ``uri=True``
and then ``PRAGMA query_only = 1``: the script cannot write it, and ``mode=ro`` never creates a file
that is missing. The other two inputs are plain files read from disk: the held-watch record
(``<data dir>/held_watch/<Eastern date>.jsonl``, one line per 5-second tick) and the recorded option
book (parquet, read with ``tbot.research.option_book_replay.iter_book_snapshots``, the module's one
reader; each row is placed at the instant it was true, ``BookQuote.effective_at``, never at capture
time).

**What counts as a recorded printed bid.** A finite bid above zero on a quote that is fresh: the
venue stamped it and its age is known and at most ``ExitRules.trail_max_quote_age_s`` (30 s, read
from the dataclass field, not retyped). An unstamped, stale, future-stamped, one-sided, zero or
absent bid is counted by name and never used. Unknown is not zero. The two sources are never pooled:
every row names its source (``held_watch``, or ``option_book:<source>``) and each is reported on its
own.

**Modelled, kept apart.** One column, "modelled intrinsic", is the intrinsic value of the contract
at the recorded TSLA print of the same instant (call: spot minus strike; put: strike minus spot;
never below zero). It is a model, a floor under any bid, and is never a price anyone offered. It is
printed in its own column, labelled, and is empty where no spot was recorded. No other modelled
number appears anywhere. A lot or a day with no recorded bid reads "no recorded bid": nothing is
filled in, interpolated or carried forward.

**Refusals.** The output is never written under the data folder (``~/.trading-bot``, the
``TBOT_DATA_DIR`` folder, ``--data-dir``, and the folders of the three inputs; symbolic links are
resolved first). A naive timestamp in an input is counted and skipped, not read as UTC. The window
of a lot that runs past the end of the recording is labelled partial with the instant the recording
ends.

Usage::

    python scripts/param_evidence_report.py [--db FILE] [--out FILE]
        [--watch-dir DIR] [--book-dir DIR] [--data-dir DIR]
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import sqlite3
import sys
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tbot.compute.timeto import expiry_moment, market_date
from tbot.data.chain import parse_occ_symbol
from tbot.market_calendar import ET, is_trading_day, session_for
from tbot.research.metrics import MIN_SAMPLE
from tbot.research.option_book_replay import iter_book_snapshots, observations_for
from tbot.research.readiness import MIN_TRADING_DAYS
from tbot.risk.exits import ExitRules

__all__ = [
    "FRESH_AGE_S",
    "HEADLINE",
    "Extreme",
    "Lot",
    "OutputRefused",
    "Print",
    "Window",
    "build_report",
    "evidence_label",
    "extremes",
    "in_regular_session",
    "intrinsic",
    "load_book_prints",
    "load_lots",
    "load_watch_prints",
    "main",
    "median",
    "open_readonly",
    "refuse_output_under",
    "run",
    "session_after",
    "windows_for",
]

HEADLINE = "seen data, not evidence"
STRATEGY = "long_term"
METHOD_VERSION = "pm1"
POST_EXIT_SESSIONS = 2
FRESH_AGE_S: float = ExitRules.__dataclass_fields__["trail_max_quote_age_s"].default
"""The freshness bound of a printed bid: the dataclass field's own default, read without building
an ``ExitRules`` (building one reads the config)."""

WATCH_SOURCE = "held_watch"
BOOK_SOURCE_PREFIX = "option_book:"
NO_BID = "no recorded bid"
DEFAULT_OUT = Path.home() / "tbot-wt" / "reports" / "param-evidence-2026-11-18.md"


class OutputRefused(RuntimeError):
    """The output path is under a folder this script must never write to."""


# --------------------------------------------------------------------------- data
@dataclass(frozen=True)
class Print:
    """One recorded printed bid at one instant, with the ask and the TSLA print beside it."""

    at: dt.datetime
    bid: float
    ask: float | None
    spot: float | None
    source: str


@dataclass(frozen=True)
class Lot:
    """One closed ``long_term`` round trip, as the ledger recorded it."""

    postmortem_id: int
    occ: str
    right: str
    strike: float
    expiry: dt.date
    quantity: int
    opened_at: dt.datetime
    closed_at: dt.datetime
    status: str
    paid: float | None
    sold: float | None
    net: float | None

    @property
    def entry_day(self) -> dt.date:
        return market_date(self.opened_at)

    @property
    def exit_day(self) -> dt.date:
        return market_date(self.closed_at)


@dataclass(frozen=True)
class Window:
    """A stretch of time to look in, and the sessions it touches."""

    start: dt.datetime
    end: dt.datetime
    sessions: tuple[dt.date, ...]
    capped_by_expiry: bool = False


@dataclass(frozen=True)
class Extreme:
    bid: float
    ask: float | None
    at: dt.datetime
    spot: float | None


@dataclass
class Coverage:
    """What one source held, counted, so a missing day is said and not guessed."""

    label: str
    days_with_data: set[dt.date] = field(default_factory=set)
    days_without_file: list[dt.date] = field(default_factory=list)
    ticks: int = 0
    """Held-watch ticks read (a tick holds one quote per asked contract). Zero for the book."""
    quotes: int = 0
    """Contract-level quotes examined, of the contracts this report asks about."""
    prints: int = 0
    not_fresh: int = 0
    no_answer: int = 0
    outside_session: int = 0
    naive_or_torn: int = 0
    last_at: dt.datetime | None = None


def in_regular_session(at: dt.datetime) -> bool:
    """Whether an instant falls inside a regular exchange session (half-open ``[open, close)``).

    Equity options trade the regular session only. A book row stamped 07:30 ET is a quote nobody
    could sell into (measured on this host: one-sided or 0.01 bids on 8.00 asks), so it is counted
    and left out of every extreme.
    """
    session = session_for(market_date(at))
    return session is not None and session.open <= at < session.close


# --------------------------------------------------------------------------- the three doors
def open_readonly(path: str | Path) -> sqlite3.Connection:
    """The ledger, opened so it cannot be written (and never created if missing).

    ``as_uri()`` percent-encodes the path: an unencoded ``#`` in it ended the URI there, lost
    ``?mode=ro`` and let SQLite create a different, empty read-write file (the same trap
    ``option_book_replay.load_ledger_round_trips`` records).
    """
    resolved = Path(path).resolve()
    conn = sqlite3.connect(f"{resolved.as_uri()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only = 1")
    return conn


def refuse_output_under(out: str | Path, protected: Iterable[str | Path]) -> Path:
    """Return the resolved output path, or raise ``OutputRefused`` when it is under a protected
    folder (symbolic links followed on both sides)."""
    target = Path(out).expanduser().resolve()
    for folder in protected:
        root = Path(folder).expanduser().resolve()
        if target == root or root in target.parents:
            raise OutputRefused(
                f"refusing to write {target}: it is under {root}, a data folder this script "
                f"only reads")
    if target.is_dir():
        raise OutputRefused(f"refusing to write {target}: it is a directory")
    return target



def _wanted_path(value: str | Path | None, default: Path) -> Path:
    return Path(value).expanduser() if value else default


def _aware(text: object) -> dt.datetime | None:
    """A timezone-aware instant from an ISO string, or ``None`` (naive and malformed alike)."""
    if not isinstance(text, str):
        return None
    try:
        ts = dt.datetime.fromisoformat(text)
    except ValueError:
        return None
    if ts.tzinfo is None:
        return None
    return ts.astimezone(ET)


def _num(x: object) -> float | None:
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        return None
    value = float(x)
    return value if math.isfinite(value) else None


def _weighted_price(conn: sqlite3.Connection, order_id: str) -> float | None:
    """The quantity-weighted fill price of one order, or ``None`` when no fill row exists."""
    rows = conn.execute(
        "SELECT qty, price FROM fill WHERE order_id = ?", (order_id,)).fetchall()
    total = sum(abs(r["qty"]) for r in rows)
    if not rows or total <= 0:
        return None
    return sum(abs(r["qty"]) * r["price"] for r in rows) / total


def load_lots(conn: sqlite3.Connection, *, strategy: str = STRATEGY,
              method_version: str = METHOD_VERSION) -> tuple[list[Lot], int]:
    """Closed lots of one strategy at one method version, and how many other-version rows exist.

    Rows of another ``method_version`` are counted and left out: two versions are never pooled.
    A row whose stamps are naive or unreadable is left out too and cannot reach a figure.
    """
    rows = conn.execute(
        "SELECT id, occ_symbol, quantity, opened_at, closed_at, status, net, "
        "entry_order_id, exit_order_id, method_version "
        "FROM trade_postmortem WHERE strategy = ? ORDER BY opened_at, id", (strategy,)).fetchall()
    lots: list[Lot] = []
    other_versions = 0
    for r in rows:
        if r["method_version"] != method_version:
            other_versions += 1
            continue
        opened, closed = _aware(r["opened_at"]), _aware(r["closed_at"])
        if opened is None or closed is None or closed < opened:
            continue
        _root, expiry, right, strike = parse_occ_symbol(r["occ_symbol"])
        lots.append(Lot(
            postmortem_id=int(r["id"]), occ=r["occ_symbol"], right=right, strike=strike,
            expiry=expiry, quantity=int(r["quantity"]), opened_at=opened, closed_at=closed,
            status=str(r["status"]), paid=_weighted_price(conn, r["entry_order_id"]),
            sold=_weighted_price(conn, r["exit_order_id"]), net=_num(r["net"])))
    return lots, other_versions


def load_watch_prints(watch_dir: str | Path, days: Iterable[dt.date], symbols: Iterable[str], *,
                      fresh_age_s: float = FRESH_AGE_S,
                      ) -> tuple[dict[str, list[Print]], Coverage]:
    """The fresh printed bids of the held-watch record, per contract, and what the record held.

    One file per Eastern date. A tick line stamped without a timezone is counted and skipped. A
    contract the venue did not answer (every field null) is counted ``no_answer``; a bid that is
    present but unstamped, stale or future is counted ``not_fresh``. Neither becomes a price.
    """
    wanted = set(symbols)
    out: dict[str, list[Print]] = {s: [] for s in wanted}
    cov = Coverage(label=WATCH_SOURCE)
    for day in sorted(set(days)):
        path = Path(watch_dir) / f"{day.isoformat()}.jsonl"
        if not path.is_file():
            cov.days_without_file.append(day)
            continue
        cov.days_with_data.add(day)
        with path.open(encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    tick = json.loads(line)
                except ValueError:
                    cov.naive_or_torn += 1
                    continue
                if not isinstance(tick, dict) or tick.get("kind") != "tick":
                    continue
                at = _aware(tick.get("ts"))
                if at is None:
                    cov.naive_or_torn += 1
                    continue
                cov.ticks += 1
                if cov.last_at is None or at > cov.last_at:
                    cov.last_at = at
                spot_block = tick.get("spot")
                spot = _num(spot_block.get("price")) if isinstance(spot_block, dict) else None
                for c in tick.get("contracts") or []:
                    if not isinstance(c, dict) or c.get("occ") not in wanted:
                        continue
                    cov.quotes += 1
                    bid = _num(c.get("bid"))
                    if bid is None:
                        cov.no_answer += 1
                        continue
                    if not in_regular_session(at):
                        cov.outside_session += 1
                        continue
                    age = _num(c.get("quote_age_s"))
                    fresh = (c.get("stamp") == "stamped" and age is not None
                             and 0.0 <= age <= fresh_age_s and bid > 0.0)
                    if not fresh:
                        cov.not_fresh += 1
                        continue
                    cov.prints += 1
                    out[c["occ"]].append(Print(at=at, bid=bid, ask=_num(c.get("ask")),
                                               spot=spot, source=WATCH_SOURCE))
    for prints in out.values():
        prints.sort(key=lambda p: p.at)
    return out, cov


def load_book_prints(book_dir: str | Path, symbols: Sequence[str], start: dt.date, end: dt.date, *,
                     fresh_age_s: float = FRESH_AGE_S,
                     ) -> tuple[dict[str, dict[str, list[Print]]], dict[str, Coverage], int, int]:
    """The fresh printed bids of the recorded book: ``{source: {contract: [Print]}}``.

    Read with the replay module's own reader and placed at ``BookQuote.effective_at``. A row with
    no ``data_age_s`` cannot be placed on a clock and is refused; a row that is one-sided, has no
    bid above zero, or has no known quote age of at most ``fresh_age_s`` is counted ``not_fresh``.
    Returns the prints, one coverage per source, the number of unreadable files and the number of
    rows that could not be placed on a clock.
    """
    skipped: list[tuple[dt.date, Path]] = []
    snaps = list(iter_book_snapshots(book_dir, symbols=list(symbols), start=start, end=end,
                                     skipped=skipped))
    by_source: dict[str, dict[str, list[Print]]] = {}
    coverage: dict[str, Coverage] = {}
    unplaced = 0
    for symbol in symbols:
        placed = observations_for(snaps, symbol)
        for obs in placed.observations:
            quote = obs.quote
            label = BOOK_SOURCE_PREFIX + quote.source
            cov = coverage.setdefault(label, Coverage(label=label))
            cov.quotes += 1
            at = obs.at.astimezone(ET)
            cov.days_with_data.add(market_date(at))
            if cov.last_at is None or at > cov.last_at:
                cov.last_at = at
            if not in_regular_session(at):
                cov.outside_session += 1
                continue
            age = quote.quote_age_s
            fresh = (quote.two_sided and quote.bid is not None and quote.bid > 0.0
                     and age is not None and 0.0 <= age <= fresh_age_s)
            if not fresh:
                cov.not_fresh += 1
                continue
            cov.prints += 1
            by_source.setdefault(label, {}).setdefault(symbol, []).append(
                Print(at=at, bid=float(quote.bid), ask=quote.ask,
                      spot=quote.spot, source=label))
        unplaced += placed.undateable + placed.out_of_order
    return by_source, coverage, len(skipped), unplaced


# --------------------------------------------------------------------------- windows
def session_after(day: dt.date, count: int = 1) -> dt.date:
    """The trading day ``count`` sessions after ``day``, by the exchange calendar."""
    current = day
    for _ in range(count):
        current += dt.timedelta(days=1)
        for _guard in range(14):
            if is_trading_day(current):
                break
            current += dt.timedelta(days=1)
        else:  # pragma: no cover - the calendar always has a session within 14 days
            raise RuntimeError(f"no trading day within 14 days of {current}")
    return current


def _sessions(first: dt.date, last: dt.date) -> tuple[dt.date, ...]:
    out, day = [], first
    while day <= last:
        if is_trading_day(day):
            out.append(day)
        day += dt.timedelta(days=1)
    return tuple(out)


def windows_for(lot: Lot, post_sessions: int = POST_EXIT_SESSIONS) -> tuple[Window, Window]:
    """``(held, after)``: held is opened to closed; after is the exit to the close of session
    ``exit day + post_sessions``. Both stop at the contract's own expiry moment."""
    expiry_at = expiry_moment(lot.expiry).astimezone(ET)
    held_end = min(lot.closed_at, expiry_at)
    held = Window(start=lot.opened_at, end=held_end,
                  sessions=_sessions(lot.entry_day, market_date(held_end)),
                  capped_by_expiry=lot.closed_at > expiry_at)
    last_day = session_after(lot.exit_day, post_sessions)
    after_end = session_for(last_day).close.astimezone(ET)  # type: ignore[union-attr]
    capped = after_end > expiry_at
    after = Window(start=lot.closed_at, end=min(after_end, expiry_at),
                   sessions=_sessions(lot.exit_day, last_day), capped_by_expiry=capped)
    return held, after


def extremes(prints: Iterable[Print], start: dt.datetime, end: dt.datetime, *,
             after_start: bool = False) -> tuple[int, Extreme | None, Extreme | None]:
    """``(n, best, worst)`` of the prints inside the window. Ties go to the earlier print.
    ``after_start`` makes the start exclusive (a bid at the very instant of the sale is the sale's
    own, not the path after it)."""
    inside = [p for p in prints
              if (p.at > start if after_start else p.at >= start) and p.at <= end]
    if not inside:
        return 0, None, None
    best = max(inside, key=lambda p: (p.bid, -p.at.timestamp()))
    worst = min(inside, key=lambda p: (p.bid, p.at.timestamp()))
    return (len(inside), Extreme(best.bid, best.ask, best.at, best.spot),
            Extreme(worst.bid, worst.ask, worst.at, worst.spot))


def intrinsic(right: str, strike: float, spot: float | None) -> float | None:
    """Modelled: the intrinsic value at a recorded TSLA print, or ``None`` with no print."""
    if spot is None or not math.isfinite(spot):
        return None
    return max(0.0, spot - strike) if right == "C" else max(0.0, strike - spot)


def evidence_label(n_lots: int, n_entry_days: int) -> tuple[bool, str]:
    """``(insufficient, sentence)`` against the floors of CLAUDE.md section 5."""
    insufficient = n_lots < MIN_SAMPLE or n_entry_days < MIN_TRADING_DAYS
    if insufficient:
        return True, (
            f"**INSUFFICIENT.** n = {n_lots} lots on {n_entry_days} entry days; the floors are "
            f"{MIN_SAMPLE} independent observations and {MIN_TRADING_DAYS} sessions. Lots bought "
            f"on one day share one price path, so the independent unit is the entry day, not the "
            f"lot. Nothing below is a finding.")
    return False, (
        f"n = {n_lots} lots on {n_entry_days} entry days meets the count floors "
        f"({MIN_SAMPLE} and {MIN_TRADING_DAYS}). That is a count, not a test. These lots are "
        f"still seen data: a number read from them is not evidence.")


# --------------------------------------------------------------------------- formatting
def median(values: Sequence[float]) -> float:
    """The median: the middle value, or the mean of the two middle values when n is even.

    (The upper-middle element, ``sorted(x)[n // 2]``, is not the median of an even count; the
    first version of this report printed it under the word "middle".)
    """
    ordered = sorted(values)
    n = len(ordered)
    if n == 0:
        raise ValueError("the median of nothing")
    mid = n // 2
    return ordered[mid] if n % 2 else (ordered[mid - 1] + ordered[mid]) / 2.0


def _et(ts: dt.datetime | None) -> str:
    return "n/a" if ts is None else ts.astimezone(ET).strftime("%m-%d %H:%M:%S")


def _bid(e: Extreme | None) -> str:
    if e is None:
        return NO_BID
    ask = "no ask" if e.ask is None else f"{e.ask:.2f}"
    return f"{e.bid:.2f}/{ask}"


def _vs(e: Extreme | None, ref: float | None) -> str:
    if e is None or ref is None or ref <= 0.0:
        return "n/a"
    return f"{(e.bid - ref) / ref * 100.0:+.1f}%"


def _model(lot: Lot, a: Extreme | None, b: Extreme | None) -> str:
    if a is None or b is None:
        return "n/a"
    parts = []
    for e in (a, b):
        value = intrinsic(lot.right, lot.strike, e.spot)
        parts.append("n/a" if value is None else f"{value:.2f}")
    return " / ".join(parts)


def _money(x: float | None) -> str:
    return "n/a" if x is None else f"{x:+,.2f}"


def _price(x: float | None) -> str:
    return "no fill row" if x is None else f"{x:.2f}"


def _lot_name(lot: Lot) -> str:
    return f"{lot.postmortem_id} {lot.occ}"


def _source_labels(watch: Mapping[str, list[Print]],
                   book: Mapping[str, Mapping[str, list[Print]]],
                   book_cov: Mapping[str, Coverage]) -> list[str]:
    labels = [WATCH_SOURCE]
    names = sorted(set(book_cov) | set(book))
    labels.extend(names or [BOOK_SOURCE_PREFIX + "webull_chain"])
    return labels


def _prints_of(source: str, occ: str, watch: Mapping[str, list[Print]],
               book: Mapping[str, Mapping[str, list[Print]]]) -> list[Print]:
    if source == WATCH_SOURCE:
        return watch.get(occ, [])
    return list(book.get(source, {}).get(occ, []))


def _coverage_note(cov: Coverage | None, window: Window, n: int) -> str:
    """Whether the window runs past the end of what this source recorded, and whether it holds
    any print at all (a source can reach the window's end and still have nothing in it)."""
    if cov is None or cov.last_at is None:
        return "source recorded nothing"
    head = "no print in the window; " if n == 0 else ""
    if window.end > cov.last_at:
        return (f"{head}partial: recording ends {_et(cov.last_at)} ET, window ends "
                f"{_et(window.end)} ET")
    return f"{head}recording reaches the window end"


def _held_gaps(prints: Sequence[Print], held: Window) -> str:
    """The sessions of a hold in which the source has no print inside the hold."""
    have = {market_date(p.at) for p in prints if held.start <= p.at <= held.end}
    missing = [d.isoformat() for d in held.sessions if d not in have]
    if not missing:
        return f"a print in each of {len(held.sessions)} session(s)"
    return "no recorded bid on: " + ", ".join(missing)


# --------------------------------------------------------------------------- the report
def build_report(lots: Sequence[Lot], watch: Mapping[str, list[Print]], watch_cov: Coverage,
                 book: Mapping[str, Mapping[str, list[Print]]],
                 book_cov: Mapping[str, Coverage], *, other_versions: int = 0,
                 skipped_book_files: int = 0, unplaced_book_rows: int = 0,
                 db_note: str = "",
                 now: dt.datetime | None = None,
                 post_sessions: int = POST_EXIT_SESSIONS) -> str:
    """The markdown report. Pure: it reads nothing and writes nothing."""
    now = (now or dt.datetime.now(ET)).astimezone(ET)
    entry_days = {lot.entry_day for lot in lots}
    _insufficient, label_sentence = evidence_label(len(lots), len(entry_days))
    sources = _source_labels(watch, book, book_cov)
    cov_of = {WATCH_SOURCE: watch_cov, **book_cov}
    out: list[str] = []
    w = out.append

    w(f"# Parameter evidence: what the real `{STRATEGY}` lots did while held and after the sale")
    w("")
    w(f"**{HEADLINE.capitalize()}.** {label_sentence}")
    w("")
    w(f"Generated {now.strftime('%Y-%m-%d %H:%M:%S')} ET by `scripts/param_evidence_report.py` "
      f"(phase 1 of item 10; read-only; nothing the bot loads). n = {len(lots)} lots, "
      f"{len(entry_days)} entry days.")
    w("")
    w("## 1. How to read this")
    w("")
    w("| Term | Meaning |")
    w("|---|---|")
    w(f"| recorded printed bid | a bid above zero on a quote the venue stamped, whose age is "
      f"known and at most {FRESH_AGE_S:.0f} s. A bid that is unstamped, stale, one-sided, zero or "
      f"absent is counted in section 5 and never used |")
    w("| source | `held_watch` = the 5-second held-position record; `option_book:<source>` = the "
      "recorded option book (about one row a minute, placed at the instant it was true). The two "
      "are never pooled: each has its own row |")
    w("| regular session | only prints inside an exchange session (09:30 to the close, the "
      "calendar's own close on a half day) are used; a quote stamped before the open is counted "
      "and left out |")
    w("| bid/ask | the bid at that instant and the ask beside it, so a bid on a wide market shows "
      "as one |")
    w("| held_watch after the sale | the held-watch reads only while a lot is open, so it holds no "
      "bid after the exit: the after-exit path comes from the recorded book alone |")
    w("| vs paid, vs sold | the bid against the lot's own fill price (ledger `fill` rows) |")
    w("| modelled intrinsic | MODELLED, not recorded: the intrinsic value at the recorded TSLA "
      "print of the same instant (call: spot minus strike; put: strike minus spot; not below 0). "
      "A floor under any bid, never a price anyone offered. `n/a` where no spot was recorded |")
    w(f"| {NO_BID} | nothing in the source covers that window. Nothing is filled in or carried "
      f"over |")
    w(f"| window, after the exit | from the sale to the close of the session {post_sessions} "
      f"trading days after the exit date (exchange calendar), capped at the contract's expiry |")
    w("")

    if other_versions:
        w(f"{other_versions} `trade_postmortem` row(s) of another method version are left out "
          f"(two versions are never pooled).")
        w("")

    w("## 2. The lots (ledger facts)")
    w("")
    w("| Lot (postmortem id, contract) | Qty | Opened (ET) | Closed (ET) | Status | Paid | Sold | "
      "Real net $ | Source |")
    w("|---|---|---|---|---|---|---|---|---|")
    for lot in lots:
        w(f"| {_lot_name(lot)} | {lot.quantity} | {_et(lot.opened_at)} | {_et(lot.closed_at)} | "
          f"{lot.status} | {_price(lot.paid)} | {_price(lot.sold)} | {_money(lot.net)} | "
          f"trade_postmortem {METHOD_VERSION}; fill |")
    w("")
    w(f"Total real net of these {len(lots)} lots: {_money(sum(lot.net or 0.0 for lot in lots))} "
      f"(sum of the ledger rows above; seen data).")
    w("")

    held_rows: list[str] = []
    after_rows: list[str] = []
    session_rows: list[str] = []
    held_best: dict[int, dict[str, Extreme | None]] = {}
    held_gap_text: dict[int, dict[str, str]] = {}
    best_vs_paid: dict[str, list[float]] = {src: [] for src in sources}
    high_after_vs_sold: dict[str, list[float]] = {src: [] for src in sources}
    for lot in lots:
        held, after = windows_for(lot, post_sessions)
        for source in sources:
            prints = _prints_of(source, lot.occ, watch, book)
            cov = cov_of.get(source)
            n, best, worst = extremes(prints, held.start, held.end)
            held_best.setdefault(lot.postmortem_id, {})[source] = best
            held_gap_text.setdefault(lot.postmortem_id, {})[source] = _held_gaps(prints, held)
            held_rows.append(
                f"| {_lot_name(lot)} | {source} | {n} | {_bid(best)} | {_et(best.at) if best else 'n/a'} | "
                f"{_vs(best, lot.paid)} | {_bid(worst)} | {_et(worst.at) if worst else 'n/a'} | "
                f"{_vs(worst, lot.paid)} | {_model(lot, best, worst)} | "
                f"{_held_gaps(prints, held)} |")
            if best is not None and lot.paid:
                best_vs_paid[source].append((best.bid - lot.paid) / lot.paid * 100.0)
            n2, hi, lo = extremes(prints, after.start, after.end, after_start=True)
            note = _coverage_note(cov, after, n2)
            if after.capped_by_expiry:
                note += "; window capped at expiry"
            after_rows.append(
                f"| {_lot_name(lot)} | {source} | {_et(after.end)} | {n2} | {_bid(hi)} | "
                f"{_et(hi.at) if hi else 'n/a'} | {_vs(hi, lot.sold)} | {_bid(lo)} | "
                f"{_et(lo.at) if lo else 'n/a'} | {_vs(lo, lot.sold)} | {_model(lot, hi, lo)} | "
                f"{note} |")
            if hi is not None and lot.sold:
                high_after_vs_sold[source].append((hi.bid - lot.sold) / lot.sold * 100.0)
            for day in after.sessions:
                day_start = max(after.start, session_for(day).open.astimezone(ET))  # type: ignore[union-attr]
                day_end = min(after.end, session_for(day).close.astimezone(ET))  # type: ignore[union-attr]
                if day_end <= day_start:
                    continue
                dn, dhi, dlo = extremes(prints, day_start, day_end, after_start=True)
                session_rows.append(
                    f"| {_lot_name(lot)} | {day.isoformat()} | {source} | {dn} | {_bid(dhi)} | "
                    f"{_bid(dlo)} |")

    w("## 3. While held: the best and the worst recorded printed bid")
    w("")
    w("| Lot | Source | n | Best bid/ask | at (ET) | vs paid | Worst bid/ask | at (ET) | vs paid | "
      "Modelled intrinsic, best / worst | Coverage of the hold |")
    w("|---|---|---|---|---|---|---|---|---|---|---|")
    out.extend(held_rows)
    w("")
    w("n = recorded printed bids inside the hold. The first bid after the fill and the last "
      "before the sale count; a bid at one instant is one point, so the best and worst are the "
      "highest and lowest of what was recorded, not of what the market did between prints.")
    w("")
    for lot in lots:
        if lot.sold is None:
            continue
        bests = held_best.get(lot.postmortem_id, {})
        recorded = {src: e.bid for src, e in bests.items() if e is not None}
        if recorded and lot.sold > max(recorded.values()):
            seen = "; ".join(f"{src} {bid:.2f}" for src, bid in sorted(recorded.items()))
            gaps = "; ".join(f"{src}: {text}" for src, text in
                             sorted(held_gap_text.get(lot.postmortem_id, {}).items())
                             if text.startswith("no recorded bid"))
            w(f"* **Lot {_lot_name(lot)} sold at {lot.sold:.2f}, above the best recorded bid of "
              f"every source while held ({seen}).** The sale is a ledger fill; a bid at that "
              f"level existed and was not recorded. The record is incomplete for this hold"
              f"{' (' + gaps + ')' if gaps else ''}. Its best and worst above are not the hold's "
              f"best and worst.")
        elif not recorded:
            w(f"* Lot {_lot_name(lot)}: no recorded bid in any source while held; the sale "
              f"({lot.sold:.2f}) cannot be set beside one.")
    w("")

    w("## 4. After the exit: the highest and the lowest recorded printed bid")
    w("")
    w("| Lot | Source | Window ends (ET) | n | High bid/ask | at (ET) | vs sold | Low bid/ask | "
      "at (ET) | vs sold | Modelled intrinsic, high / low | Coverage |")
    w("|---|---|---|---|---|---|---|---|---|---|---|---|")
    out.extend(after_rows)
    w("")
    w("The high is the maximum of the recorded bids in the window and \"vs sold\" sets it beside one "
      "price, the sale. A maximum over many prints exceeds a single price more often than not, so "
      "it is biased upward by construction. It is not what a better exit would have earned: no "
      "exit sells at the maximum of a path it has not yet seen.")
    w("")
    w("### 4a. By session")
    w("")
    w("| Lot | Session | Source | n | High bid/ask | Low bid/ask |")
    w("|---|---|---|---|---|---|")
    out.extend(session_rows)
    w("")

    w("## 5. What the sources held (coverage, counted)")
    w("")
    w("| Source | Ticks read (watch only) | Quotes examined | Fresh printed bids used | "
      "Not fresh (counted, unused) | No answer | Outside the regular session (unused) | "
      "Refused (naive stamp, torn line) | Last recorded (ET) |")
    w("|---|---|---|---|---|---|---|---|---|")
    for source in sources:
        c = cov_of.get(source)
        if c is None:
            w(f"| {source} | n/a | 0 | 0 | 0 | 0 | 0 | 0 | none |")
            continue
        ticks = str(c.ticks) if source == WATCH_SOURCE else "n/a"
        w(f"| {source} | {ticks} | {c.quotes} | {c.prints} | {c.not_fresh} | {c.no_answer} | "
          f"{c.outside_session} | {c.naive_or_torn} | {_et(c.last_at)} |")
    if watch_cov.days_without_file:
        days = ", ".join(d.isoformat() for d in watch_cov.days_without_file)
        w("")
        w(f"No held-watch file for: {days}. A lot held on such a day has no `held_watch` bid for "
          f"it.")
    if skipped_book_files:
        w("")
        w(f"{skipped_book_files} recorded-book file(s) could not be read and were skipped.")
    if unplaced_book_rows:
        w("")
        w(f"{unplaced_book_rows} recorded-book row(s) had no stated age or did not advance the "
          f"clock and were refused (never placed at capture time).")
    w("")

    w("## 6. Counts, descriptive only")
    w("")
    w(f"* n = {len(lots)} lots on {len(entry_days)} entry days.")
    no_watch = sum(1 for lot in lots if not watch.get(lot.occ))
    w(f"* Lots with no `held_watch` print at all (any day): {no_watch} of {len(lots)}.")
    for source in sources:
        for what, data, ref in (
                ("best recorded bid while held, against paid", best_vs_paid[source], "paid"),
                ("highest recorded bid after the sale, against sold",
                 high_after_vs_sold[source], "sold")):
            if not data:
                w(f"* `{source}`, {what}: {NO_BID}.")
                continue
            ordered = sorted(data)
            note = ""
            if ref == "sold":
                note = (f"; above the sale price on {sum(1 for x in ordered if x > 0.0)}. That "
                        f"count sets a window MAXIMUM beside a single price, so it is biased "
                        f"upward by construction and says nothing about a better exit. Some "
                        f"windows are partial: see section 4's coverage column")
            w(f"* `{source}`, {what}: lowest {ordered[0]:+.1f}%, median "
              f"{median(ordered):+.1f}%, highest {ordered[-1]:+.1f}% "
              f"(n = {len(ordered)} lots{note}).")
    w("")
    w("## 7. What this report is not")
    w("")
    w("* It is not a test. No hypothesis is stated, no p-value or interval is computed, and "
      "nothing is fitted.")
    w("* It proposes no parameter. A target, stop or give-back chosen from these rows would be "
      "chosen from the lots that suggested it.")
    w("* The pre-registered arms (`docs/research/arms-preregistration-2026-11-18.md`) are judged "
      "on sessions after their registration, not on these lots.")
    w("* A bid is one side of a market. The ask beside it is shown; a sale at the bid is not "
      "free of slippage, and the exit fill is the ledger's, not this report's.")
    if db_note:
        w("")
        w(f"_Inputs: {db_note}_")
    w("")
    return "\n".join(out)


# --------------------------------------------------------------------------- the entry point
def _stat_note(path: Path) -> tuple[int, int]:
    st = path.stat()
    return st.st_mtime_ns, st.st_size


def run(db_path: Path, out_path: Path, watch_dir: Path, book_dir: Path,
        protected: Sequence[Path], *, now: dt.datetime | None = None,
        post_sessions: int = POST_EXIT_SESSIONS) -> tuple[str, int]:
    """Read the three inputs, build the report, check the output path, write it. Returns the
    report text and the number of lots. Raises ``OutputRefused`` before anything is read."""
    target = refuse_output_under(out_path, [*protected, db_path.parent, watch_dir, book_dir])
    if not db_path.is_file():
        raise FileNotFoundError(f"no ledger at {db_path}")
    before = _stat_note(db_path)
    conn = open_readonly(db_path)
    try:
        lots, other_versions = load_lots(conn)
    finally:
        conn.close()
    symbols = sorted({lot.occ for lot in lots})
    days: set[dt.date] = set()
    last = dt.date.min
    for lot in lots:
        _held, after = windows_for(lot, post_sessions)
        days.update(after.sessions)
        days.update(_sessions(lot.entry_day, lot.exit_day))
        if after.sessions:
            last = max(last, after.sessions[-1])
    watch, watch_cov = load_watch_prints(watch_dir, days, symbols)
    book: dict[str, dict[str, list[Print]]] = {}
    book_cov: dict[str, Coverage] = {}
    skipped = unplaced = 0
    if lots:
        book, book_cov, skipped, unplaced = load_book_prints(
            book_dir, symbols, min(lot.entry_day for lot in lots), last)
    after_stat = _stat_note(db_path)
    changed = ("unchanged during the run" if after_stat == before else
               "changed during the run (the live bot writes this file; this script opened it "
               "read-only with query_only)")
    note = (f"ledger `{db_path}` opened `mode=ro` + `query_only` (file {changed}); held-watch "
            f"files from `{watch_dir}`; option book from `{book_dir}`; fresh-age bound "
            f"{FRESH_AGE_S:.0f} s; method version {METHOD_VERSION}.")
    text = build_report(lots, watch, watch_cov, book, book_cov, other_versions=other_versions,
                        skipped_book_files=skipped, unplaced_book_rows=unplaced,
                        db_note=note, now=now,
                        post_sessions=post_sessions)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, target)
    return text, len(lots)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    data_default = Path(os.environ.get("TBOT_DATA_DIR") or Path.home() / ".trading-bot")
    parser.add_argument("--db", type=Path, default=None,
                        help="the ledger (default: <data dir>/tbot.sqlite3)")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--watch-dir", type=Path, default=None)
    parser.add_argument("--book-dir", type=Path, default=None,
                        help="the parquet root that holds option_book/ (default: <data dir>/parquet)")
    parser.add_argument("--data-dir", type=Path, default=None,
                        help="the data folder (default: TBOT_DATA_DIR or ~/.trading-bot)")
    args = parser.parse_args(argv)
    data_dir = (args.data_dir or data_default).expanduser()
    db_path = _wanted_path(args.db, data_dir / "tbot.sqlite3")
    watch_dir = _wanted_path(args.watch_dir, data_dir / "held_watch")
    book_dir = _wanted_path(args.book_dir, data_dir / "parquet")
    protected = [data_dir, Path.home() / ".trading-bot", data_default]
    try:
        _text, n = run(db_path, args.out, watch_dir, book_dir, protected)
    except OutputRefused as exc:
        print(f"param_evidence_report: {exc}", file=sys.stderr)
        return 2
    except FileNotFoundError as exc:
        print(f"param_evidence_report: {exc}", file=sys.stderr)
        return 3
    print(f"param_evidence_report: wrote {args.out} ({n} lots; {HEADLINE})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
