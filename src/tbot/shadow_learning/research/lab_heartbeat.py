"""Every book, every cycle, says what it did -- so "0 trades" becomes a diagnosis.

The lab could not tell two completely different failures apart, and the operator
hit the difference. ``_record_skip`` had exactly two callers, ``"repricer"`` and
``"rested"``, and both fire only *after* a signal exists. A book whose rule had
no view wrote nothing at all. So a session that produced no trades looked
identical whether the books had examined a thousand contracts and refused every
one, or the lab had never been called.

Measured on the live journal, 2026-09-14: **12 rows for a whole session**, all
``{"event":"skip","why":"repricer"}``, stamped 09:35-09:39 ET, and silence
afterwards. Nothing in the file distinguishes "no book qualified after 09:39"
from "the lab stopped running at 09:39", and the second is the failure this
repository already has a rule about -- a clean exit is a failure, and because
nothing raised, nothing looked wrong. Supervise for silence, not only for
exceptions.

So every book records an outcome on every cycle. Exactly one, chosen by the
precedence in :data:`OUTCOMES`, with the reason and the numbers behind it.

**The volume, and what is done about it.** Twenty-four books over a 390-cycle
session is about 9,400 rows a day into an append-only file that is read back in
full at every start -- it was 4,700 at twelve books, and the scheduled roster
doubled it. Over a two-week run that is 131,000 rows, and the cost is not the
disk: it is that the entries and closes the leaderboard is rebuilt from would be
buried under fifty times their number in heartbeats, and `lab_journal`'s own
docstring is already about exactly this arithmetic.

The rows are therefore **aggregated into five-minute buckets**, one row per book
per bucket, written when the bucket closes. That bounds a session at 24 x 78 =
1,872 rows -- a fifth of the raw count -- while losing no count: every cycle is
still in ``cycles``, and every outcome is still in ``outcomes``.

The ratio is what matters and it does not move with the roster: a book added is
78 rows a session rather than 390, whatever the roster is. The absolute figures
above are restated when the count changes, because a stated measurement that
silently goes stale is the failure this file exists to end in the other
direction.

Five minutes rather than fifteen for two measured reasons. It is the cadence of
the five-minute bars the chart is read from, so the heartbeat can never be
coarser than the input whose changes it exists to explain -- a book that went
quiet when RSI moved would otherwise be indistinguishable from one that went
quiet a bar earlier. And a crash loses at most the open bucket, so the exposure
is five minutes rather than fifteen; the append-only file is written from a live
loop, and a truncated tail is exactly the artefact a crash produces here.

**Absence is the signal.** A bucket with no row means the lab did not run in it.
A bucket whose row says ``{"no_signal": 5}`` means it ran five times and no rule
had a view. That is the distinction the operator was missing, and it is readable
straight off the file with no interpretation.

**Idempotent on a natural key**, like every other row in this journal: the key
is the book, the bucket and the first cycle this process folded into it, and
the row is appended once, when the bucket is closed by the first cycle of the
next one. A retry, a restart mid-write or a replay of the same instants is the
same key and cannot produce a second row.

The first cycle is in the key because a restart can land inside a bucket that
was already written. A graceful stop flushes the open bucket, and the key used
to be the book and the bucket alone -- so a process restarted inside the same
five minutes wrote its row on a key the journal already held, the append was
refused, and every cycle after the restart vanished, a ``traded`` and an
``error`` among them. Measured on the live journal: 67 open rows against a
heartbeat that said 62, the five missing entries all in buckets a restart had
split. Two segments of one bucket are two rows, and :func:`summarise` adds
them like any other two rows. Each row carries ``first`` beside ``ts`` so a
bucket that covers only its last minute -- the survivor of a crash that lost
the rest -- says so instead of reading as five minutes of coverage.

**Read from another thread.** ``/api/lab`` is a sync endpoint, so it runs in a
server worker thread while the trading loop's thread records beats. Reading the
open buckets while ``record`` added keys raised ``dictionary changed size
during iteration`` 98 times in two seconds in a probe: a 500 from the panel, or
a false "no heartbeat recorded yet". :class:`Heartbeat` holds one lock across
every read and write of its open buckets; the loop only ever waits for a reader
to copy at most one row per book.

**Replay is pure.** Nothing here is read back into a portfolio; a beat row is a
record of a decision *not* taken. :func:`summarise` reads rows and calls nothing.
"""

from __future__ import annotations

import datetime as dt
import threading
from collections import Counter
from dataclasses import dataclass, field

__all__ = [
    "BOOK_CYCLE_UNIT",
    "BUCKET_SECONDS",
    "CYCLE_UNIT",
    "CYCLE_WORDS",
    "OUTCOMES",
    "BookBeat",
    "Heartbeat",
    "bucket_key",
    "cycles_recorded",
    "summarise",
]

BUCKET_SECONDS = 300.0
"""Five minutes. See the module docstring for why this number and not another."""


OUTCOMES: tuple[str, ...] = (
    "error",
    "traded",
    "exited",
    "refused",
    "below_bar",
    "no_candidate",
    "no_signal",
    "off_schedule",
    "already_fired",
    "no_chain",
    "flatten",
    "unrecorded",
)
"""Every outcome a book-cycle can have, strongest first.

Ordered because exactly one is recorded per book per cycle and the order is how
the winner is chosen. A cycle that both closed and opened reads ``traded``: the
entry is the decision under test, and the exit was taken by the shared rules.

* ``error`` -- the book raised. Recorded rather than raised on, because a cycle
  never raises, and a failing book that vanished from the record would be the
  silent failure this file exists to end.
* ``traded`` -- at least one position opened.
* ``exited`` -- at least one closed and none opened.
* ``refused`` -- the book had an actionable candidate and did not get it. The
  reason is in ``why``: the repricer's fair-value veto, a resting limit, or the
  risk rules with their codes.
* ``below_bar`` -- candidates were scored and none reached the act threshold.
  This is "did not qualify", and it carries the best score that *was* reached,
  so the distance to the bar is readable rather than inferred.
* ``no_candidate`` -- the rule had a view and no contract cleared tenor, cost,
  liquidity and delta.
* ``no_signal`` -- the rule had no view. Frequent and valid; never a default.
* ``off_schedule`` -- a clock-triggered book, outside its own entry window. By
  far the commonest outcome for a scheduled book and the one it would be
  easiest to leave unwritten: a book that fires in one ten-minute window is
  deliberately absent for the other 380 minutes, and absence that is not
  recorded is indistinguishable from a book that has stopped working. The
  reason names the window, so "it is 11:04 and this book fires at 09:46" is
  readable off the row.
* ``already_fired`` -- a clock-triggered book still inside its window, which
  has already taken its one entry for the session. Separate from
  ``off_schedule`` on purpose: the two are the difference between a schedule
  that has not come round and a schedule that has been honoured, and reporting
  the second as the first would hide the once-a-session rule that makes a
  scheduled book's observations independent of each other.
* ``no_chain`` -- the view carried no rows at all, so nothing was examined.
* ``flatten`` -- inside the session-end window, where entries are shut by the
  book's own rules. Exits still ran.
* ``unrecorded`` -- the starting value, and weakest on purpose. A beat that
  reaches the journal still saying this is a code path that ran and wrote
  nothing, which is a gap in the diagnosis rather than a state of the market,
  and it has to be visible as one.

  It is weakest because everything else must be able to replace it. The default
  used to be ``no_signal``, which ranks above ``no_chain`` and ``flatten`` --
  so `record` refused both, and every cycle inside the session-end flatten
  window was reported as "the rule had no view". Measured on a simulated 390-
  cycle session: 240 book-cycles, all twenty minutes of every book's flatten
  window, filed under the wrong reason. A default that outranks a real outcome
  is a default that overwrites it.
"""

_RANK = {name: i for i, name in enumerate(OUTCOMES)}


def bucket_key(at: dt.datetime, bucket_s: float = BUCKET_SECONDS) -> dt.datetime:
    """The start of the bucket ``at`` falls in, in UTC.

    Floored against the epoch rather than against the session, so two processes
    that started at different minutes agree on the boundaries and a restart
    cannot create a second, offset bucket for the same five minutes.
    """
    at = at.astimezone(dt.UTC)
    secs = int(at.timestamp())
    return dt.datetime.fromtimestamp(secs - secs % int(bucket_s), dt.UTC)


@dataclass
class BookBeat:
    """What one book did on one cycle. Filled in as the cycle runs.

    Mutable and short-lived: `StrategyLab.run_cycle` makes one per book, the
    exit and entry paths write to it, and the heartbeat folds it into a bucket.
    It is never stored.
    """

    book_id: str
    outcome: str = "unrecorded"
    """Weakest by default, so every real outcome can replace it. See
    :data:`OUTCOMES`: a default that outranks a real outcome overwrites it."""

    why: str = ""
    """One sentence naming the true constraint. Not a category -- the category
    is ``outcome`` -- but the specific thing that bound, so the panel can say
    which of the ways of having no view actually happened."""

    candidates: int = 0
    """Contracts through tenor, cost, liquidity and the delta band."""

    scored: int = 0
    actionable: int = 0
    best_confidence: float | None = None
    """The highest scored confidence reached this cycle, or ``None`` if nothing
    was scored. ``None`` rather than 0.0: nothing scored is not a score of
    zero, and the panel must not report it as one."""

    bar: float = 0.0
    """The act threshold this book was judged against, carried so the distance
    between ``best_confidence`` and the bar needs no lookup."""

    codes: tuple[str, ...] = ()
    """Risk rule codes, when ``outcome`` is ``refused`` for a risk reason."""

    opened: int = 0
    closed: int = 0

    def record(self, outcome: str, why: str = "") -> None:
        """Set the outcome if it outranks whatever is already there.

        Precedence rather than last-write-wins, so the order the cycle happens
        to run its stages in cannot change what gets reported.
        """
        if outcome not in _RANK:
            raise ValueError(f"unknown lab outcome {outcome!r}")
        if _RANK[outcome] <= _RANK[self.outcome]:
            self.outcome, self.why = outcome, why


@dataclass
class _Bucket:
    """One book's counts over one five-minute window."""

    book_id: str
    start: dt.datetime
    gates: str
    bar: float
    cycles: int = 0
    outcomes: Counter = field(default_factory=Counter)
    why: Counter = field(default_factory=Counter)
    codes: Counter = field(default_factory=Counter)
    """Per cycle, like ``outcomes`` and ``why`` -- not a set. A set collapsed a
    code that refused on five cycles of the bucket to one membership, so the
    row's own ``codes`` count silently meant something different from every
    other count beside it. See ``test_heartbeat_codes_counted_buckets_not_cycles``."""
    candidates: int = 0
    scored: int = 0
    actionable: int = 0
    best_confidence: float | None = None
    opened: int = 0
    closed: int = 0
    first: dt.datetime | None = None
    last: dt.datetime | None = None

    def add(self, beat: BookBeat, at: dt.datetime) -> None:
        self.cycles += 1
        self.outcomes[beat.outcome] += 1
        if beat.why:
            self.why[beat.why] += 1
        for code in beat.codes:
            self.codes[code] += 1
        # The maximum, not the sum. The same contracts are re-examined every
        # cycle, so summing would report one candidate seen sixty times as sixty
        # candidates -- a number that grows with the clock rather than with the
        # market.
        self.candidates = max(self.candidates, beat.candidates)
        self.scored = max(self.scored, beat.scored)
        self.actionable = max(self.actionable, beat.actionable)
        if beat.best_confidence is not None:
            self.best_confidence = (beat.best_confidence
                                    if self.best_confidence is None
                                    else max(self.best_confidence,
                                             beat.best_confidence))
        # Sums, because these are events rather than states.
        self.opened += beat.opened
        self.closed += beat.closed
        if self.first is None:
            self.first = at
        self.last = at

    def row(self) -> dict:
        first = self.first or self.start
        return {
            # The first cycle is in the key, so a process restarted inside a
            # bucket that was already flushed writes its own segment instead of
            # being refused on the earlier one's key. See the module docstring.
            "key": (f"{self.book_id}|beat|{self.start:%Y%m%dT%H%M}"
                    f"|{first.astimezone(dt.UTC):%H%M%S%f}"),
            "event": "beat",
            "book": self.book_id,
            "first": first.isoformat(),
            "ts": (self.last or self.start).isoformat(),
            "bucket": f"{self.start:%Y%m%dT%H%M}",
            "bucket_s": int(BUCKET_SECONDS),
            "cycles": self.cycles,
            "outcomes": dict(self.outcomes),
            # Bounded: the three commonest reasons, because a risk refusal's
            # sentence carries its codes and a book can meet several in one
            # window. The counts above are complete either way.
            "why": dict(self.why.most_common(3)),
            # A per-code count, like `outcomes` and `why` above it -- not a
            # deduplicated list. See `codes` on `_Bucket`.
            "codes": dict(self.codes),
            "candidates": self.candidates,
            "scored": self.scored,
            "actionable": self.actionable,
            "best_confidence": self.best_confidence,
            "bar": self.bar,
            "gates": self.gates,
            "opened": self.opened,
            "closed": self.closed,
        }


@dataclass
class Heartbeat:
    """Folds per-cycle beats into per-bucket rows, and hands them back to be written.

    It writes nothing itself. `StrategyLab` owns the journal, and a component
    that both aggregates and appends would be two reasons to change one class.
    """

    bucket_s: float = BUCKET_SECONDS
    _open: dict[str, _Bucket] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False,
                                  compare=False)
    """Held across every read and write of ``_open``: the loop thread records
    while a server worker reads :meth:`pending`. See the module docstring."""

    def record(self, beat: BookBeat, at: dt.datetime, *, gates: str = "live"
               ) -> list[dict]:
        """Fold one beat in. Returns rows for any bucket this closed.

        A bucket is closed by the first cycle that lands after it, which is what
        makes the row written exactly once with final counts. The consequence is
        stated rather than hidden: the last bucket of a session is not written
        until the next cycle, so a process that stops mid-bucket loses up to
        five minutes of heartbeat. :meth:`flush` exists for the paths that know
        they are stopping.
        """
        start = bucket_key(at, self.bucket_s)
        done: list[dict] = []
        with self._lock:
            current = self._open.get(beat.book_id)
            if current is not None and current.start != start:
                done.append(current.row())
                current = None
            if current is None:
                current = _Bucket(book_id=beat.book_id, start=start,
                                  gates=gates, bar=beat.bar)
                self._open[beat.book_id] = current
            current.bar = beat.bar
            current.add(beat, at)
        return done

    def flush(self) -> list[dict]:
        """Close every open bucket. For a shutdown, a test, or a dry evaluation."""
        with self._lock:
            rows = [b.row() for b in self._open.values()]
            self._open.clear()
        return rows

    def pending(self) -> list[dict]:
        """The open buckets, as rows, without closing them. Pure.

        The panel reads this beside the written rows so the current five minutes
        are visible while they are still happening. A dashboard that only showed
        closed buckets would report the lab as idle for up to five minutes after
        every start, which is the same misreport in miniature.
        """
        with self._lock:
            return [b.row() for b in self._open.values()]


# --------------------------------------------------------------------- read
CYCLE_WORDS: dict[str, str] = {
    "traded": "opened a position",
    "exited": "closed a position and opened none",
}
"""How :func:`sentence` words the two outcomes that sound like trades.

S9 of the Shadow-tab fixes (22 Nov 2026). The Lab row of ``A_short`` showed TRADES 37
and, in its text, ``36 traded, 26 exited``. Those are cycle counts, one outcome per
book per cycle: a cycle that opens two positions counts once, and a cycle that both
closes and opens reads ``traded`` (see :data:`OUTCOMES`). The TRADES column counts
closed round trips. A reader took the two for one thing. The cause of 36 against 37 is
NOT a cycle that opened two positions: no book of that journal ever did. One open of
``A_short`` has no heartbeat row (its five-minute bucket was lost when a process stopped,
:meth:`Heartbeat.record`), so the cycle count is a lower bound (VERIFY-1 of this change,
note 2; corrected at the wave-4 join, 23 Nov 2026).

The words follow a unit, :data:`CYCLE_UNIT` for one book and :data:`BOOK_CYCLE_UNIT`
for the whole lab (fix round 1, REVIEW-1 F1). "a position" and not "one" (F2): a cycle
that closed three positions is an ``exited`` cycle too. "and opened none" is the
definition of ``exited``.
"""

CYCLE_UNIT: tuple[str, str] = ("cycle", "cycles")
"""``(singular, plural)``: the unit of an outcome count for ONE book (a Lab row)."""

BOOK_CYCLE_UNIT: tuple[str, str] = ("book-cycle", "book-cycles")
"""``(singular, plural)``: the unit of an outcome count summed over several books.

The header sentence (``/api/lab`` ``diagnosis``, the ``StrategyLab.report()`` header)
adds the outcome counts of every book, so two books that open in one cycle count 2. The
first build of S9 wrote "568 cycles opened a position" in the header of the 20 Nov
journal, where at most 192 cycles opened anything (REVIEW-1 F1).
"""


def cycles_recorded(rows: list[dict]) -> int:
    """How many lab cycles the journal actually records, across every restart.

    `/api/lab` reported ``cycles: 2`` on a session that had run hundreds,
    because ``StrategyLab.cycles`` is a per-process counter and the supervisor
    restarts. Counted per book and taken at the maximum, because every book runs
    on every cycle and a book added later would understate the run.
    """
    per_book: Counter = Counter()
    for row in rows:
        if row.get("event") == "beat":
            per_book[row.get("book", "")] += int(row.get("cycles", 0) or 0)
    return max(per_book.values(), default=0)


def summarise(rows: list[dict], *, book_id: str | None = None) -> dict:
    """Aggregate beat rows into the counts a panel can state in a sentence.

    Pure. ``rows`` are journal rows -- written buckets, and optionally the open
    ones from :meth:`Heartbeat.pending` -- and anything that is not a beat is
    ignored, so a caller can pass the whole journal.
    """
    outcomes: Counter = Counter()
    why: Counter = Counter()
    codes: Counter = Counter()
    cycles: Counter = Counter()
    opened = closed = 0
    best: float | None = None
    first: str | None = None
    last: str | None = None
    for row in rows:
        if row.get("event") != "beat":
            continue
        if book_id is not None and row.get("book") != book_id:
            continue
        cycles[row.get("book", "")] += int(row.get("cycles", 0) or 0)
        for name, n in (row.get("outcomes") or {}).items():
            outcomes[name] += int(n)
        for reason, n in (row.get("why") or {}).items():
            why[reason] += int(n)
        # `codes` rows written before this fix are a deduplicated list, one
        # membership per bucket regardless of how many cycles hit the code;
        # rows written since are a per-cycle count, like `outcomes`. The
        # journal is append-only and never rewritten, so both shapes are read
        # back forever -- a legacy row contributes what it actually states (at
        # most 1 per code), not an invented cycle count.
        row_codes = row.get("codes")
        if isinstance(row_codes, dict):
            for code, n in row_codes.items():
                codes[code] += int(n)
        else:
            for code in row_codes or ():
                codes[code] += 1
        opened += int(row.get("opened", 0) or 0)
        closed += int(row.get("closed", 0) or 0)
        b = row.get("best_confidence")
        if b is not None:
            best = float(b) if best is None else max(best, float(b))
        bucket = row.get("bucket")
        if bucket:
            first = bucket if first is None else min(first, bucket)
            last = bucket if last is None else max(last, bucket)
    return {
        "books": len(cycles),
        "cycles": max(cycles.values(), default=0),
        "book_cycles": sum(cycles.values()),
        "outcomes": dict(outcomes.most_common()),
        "why": dict(why.most_common(5)),
        "codes": dict(codes.most_common()),
        "opened": opened,
        "closed": closed,
        "best_confidence": best,
        "first_bucket": first,
        "last_bucket": last,
    }


def _outcome_text(name: str, n: int, unit: tuple[str, str] = CYCLE_UNIT) -> str:
    """``36 cycles opened a position`` for ``traded``; the plain ``940 refused`` for the rest.

    ``unit`` is :data:`CYCLE_UNIT` or :data:`BOOK_CYCLE_UNIT`.
    """
    words = CYCLE_WORDS.get(name)
    if words is None:
        return f"{n} {name}"
    return f"{n} {unit[0] if n == 1 else unit[1]} {words}"


def sentence(summary: dict, *, books: int, bar: float | None = None) -> str:
    """The one line the panel needs, built from counts rather than adjectives.

    "12 books, 340 cycles, 12 candidates, all refused by the repricer at the
    open, none since" -- rather than twelve zeros that mean nothing.

    ``N cycles`` is the number of cycles the lab ran (the most any one book ran).
    Each outcome count is one outcome per book per cycle (:data:`OUTCOMES`). For ONE
    book (``books == 1``, a Lab row) that is a count of cycles. For the whole lab (the
    header) :func:`summarise` adds the counts of every book, so it is a count of
    book-cycles: two books that open in one cycle count 2. ``traded`` and ``exited``
    are written with that unit, "cycles opened a position" or "book-cycles opened a
    position", "... closed a position and opened none" (:data:`CYCLE_WORDS`), because
    the Lab table's TRADES column counts closed round trips and the numbers differ.
    "cycles" is used only when ``books == 1`` AND the summary holds no more than one
    book: the journal is append-only, so a summary can hold the rows of a book that
    has left the roster. The other outcomes keep their bare word (``940 refused``).
    """
    cycles = summary.get("cycles", 0)
    if not cycles:
        return (f"{books} books, no cycle recorded: the lab has not run, which "
                f"is not the same as no book qualifying")
    outcomes = summary.get("outcomes") or {}
    parts = [f"{books} books", f"{cycles} cycles"]
    ordered = [(name, outcomes.get(name, 0)) for name in OUTCOMES
               if outcomes.get(name)]
    one_book = books == 1 and int(summary.get("books", 1) or 0) <= 1
    unit = CYCLE_UNIT if one_book else BOOK_CYCLE_UNIT
    parts.append(", ".join(_outcome_text(name, n, unit) for name, n in ordered))
    best = summary.get("best_confidence")
    if best is not None and bar is not None:
        parts.append(f"best score {best:.3f} against a {bar:.2f} bar")
    why = summary.get("why") or {}
    if why:
        top = next(iter(why))
        parts.append(f"most often: {top}")
    return "; ".join(parts)
