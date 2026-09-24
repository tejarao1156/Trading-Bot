"""Entries triggered by the clock, so a book produces an observation every session.

**Why this exists, measured rather than argued.** The live desk opened one
position a day for four consecutive sessions, and the learning floor is thirty
trades across fifteen separate days. At one a day the floor is six weeks away,
and the only strategy in the repository with any record at all is the Opening
Drive -- which fires on a *clock*, not on a market state. Everything else waits
for an extreme: `Regime.direction` is strict by design, news clusters are
single-source and sit at their floor, and the MACD histogram turns on a handful
of bars a week. Those books are correct to be silent, and their silence is the
reason nothing is learned.

A schedule is not a way around that. It is a different, falsifiable claim:
*"buying a 0.30-delta call at 09:46 and holding an hour pays for its own
spread"* is a hypothesis with a number attached, and it generates an observation
on every session the market is open instead of on the few where an indicator is
at an extreme. It is exactly the kind of claim the readiness gate was built to
kill, and it cannot be killed until it has been run.

**What the clock decides, and what it does not.** The schedule decides *whether*
the book enters. It decides nothing else. Which contract is bought still comes
from the shared funnel -- tenor, cost cap, R3 liquidity, R6's cost gate, the
delta band, the flow ranking, the repricer's fair-value veto and every risk
rule -- and the fill is the simulator's pessimistic one, crossing the spread,
capped at displayed size and charged the real fee schedule. Nothing about
execution is loosened here; see `lab_gates.NEVER_LOOSENED`, which a test reads.

**One entry per book per session, and this is the independence rule.** The
readiness gate's Wilson interval assumes the trades in it are separate draws.
Twelve scheduled books firing inside one minute would be one market event
recorded twelve times, and a book allowed to re-enter every cycle of its window
would reach thirty "observations" in three sessions of the same afternoon.

So a scheduled book fires **at most once a session**, which forces a book's own
thirty trades to come from thirty different sessions -- comfortably past
`MIN_TRADING_DAYS`. Across books the instant is capped, not separated: at most
`lab.MAX_SCHEDULED_PER_INSTANT` (three) scheduled books may share an entry
minute *and* a side, and books that do share one must differ in the order they
would place or in how long they hold it, because two books buying the same
contract at the same instant with the same hold are one trade written down
twice. The roster uses the cap -- three call books each at 09:46, 11:00 and
12:30 -- so those are three positions on one instant, not three instants.

What is **not** claimed is that twelve scheduled observations in one session are
twelve independent draws. They are not; they are twelve positions in one day's
tape. Three existing mechanisms carry that, and none of them is new here:
`TrialRegistry` counts every book as a configuration so the Sidak-widened bound
and the noise benchmark move for all of them, `StrategyLab.diversity` measures
the realised correlation between every pair of books and names any pair above
0.8 as one strategy in two costumes, and `assess_readiness` is computed per book
and never pools them. See `docs` in `lab.py` for how that reads on the board.

**The window, and why it is not a single minute.** The lab runs on the trading
loop's cycle, which ticks about once a minute and skips a cycle whenever the
chain fetch fails or returns the same snapshot twice. A one-minute window would
therefore be missed on any session with a single hiccup, and a book that is
absent for an unrecorded reason is the silence this whole subsystem exists to
end. The window is ten minutes wide and the book fires on the first cycle inside
it that clears every other gate; the entry minute actually taken is recorded on
the trade, so a run can be read back to the instant rather than to the intent.

**Minutes after the open, not a wall-clock time.** 09:46 is 16 minutes into a
normal session and 16 minutes into a 13:00 early close as well, while a
hard-coded "09:46 ET" would mean something different on a half day. The
consequence is stated rather than hidden: a book scheduled 300 minutes after the
open has no window at all on a 13:00 close, because the session is 210 minutes
long -- and `too_late_to_open` would already have refused it. 2026 has exactly
two such sessions. On both, the afternoon books record ``off_schedule`` or
``flatten`` and do not trade, which is the correct outcome and a visible one.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from tbot.market_calendar import ET, session_for

__all__ = ["DEFAULT_WINDOW_MINUTES", "ScheduledEntry"]


DEFAULT_WINDOW_MINUTES = 10
"""How long a scheduled window stays open, in minutes.

Ten, and the number comes from how the loop actually behaves rather than from
taste. The lab is driven by `app._run_lab`, which returns without running when
the cycle fetched no chain or fetched the same snapshot twice; on the live run
of 2026-09-14 the loop's own budget is sixty seconds, so a window has to survive
several consecutive misses to be worth calling a schedule. Ten minutes tolerates
nine of them.

It is also short enough that the entry is still "mid-morning" rather than "some
time before lunch": ten minutes is two five-minute bars, the resolution the
chart itself is read at, so a scheduled entry can never drift further from its
declared time than the input the rest of the lab measures in.
"""


@dataclass(frozen=True, slots=True)
class ScheduledEntry:
    """A clock trigger: a time of session, a width, and the side to buy.

    Declarative only. It holds *when* and *which side*, and has nowhere to put a
    result -- the same rule `BookSpec` and `LabGates` already follow, for the
    same reason: the configuration writes rules and the engine computes results,
    and a type that can hold both blurs the two.

    ``side`` is ``"C"`` or ``"P"`` and it is the whole direction of the book.
    Nothing measures it, nothing can change it mid-session, and it is written
    into the record as a clock-triggered entry so no later reader can mistake it
    for a signal that predicted something.
    """

    minutes_after_open: int
    """Minutes from the session open, so a half day scales rather than breaks."""

    side: str = "C"
    """``"C"`` to buy a call, ``"P"`` to buy a put.

    A put book has never existed in this repository. Every book ever run has
    bought calls -- the mirrors invert the *reading*, which on a chain with no
    view produces no trade at all -- so the downside is completely untested, and
    a declared side is the only thing that tests it without waiting for a rule
    to read "down".
    """

    window_minutes: int = DEFAULT_WINDOW_MINUTES

    def __post_init__(self) -> None:
        if self.side not in ("C", "P"):
            raise ValueError(f"scheduled side must be 'C' or 'P', not {self.side!r}")
        if self.minutes_after_open < 0:
            raise ValueError("minutes_after_open must not be negative")
        if self.window_minutes <= 0:
            raise ValueError("a window of zero minutes is a schedule that "
                             "cannot fire; give it a width")

    # ------------------------------------------------------------------ read
    @property
    def direction(self) -> str:
        """The view this book expresses, in the vocabulary the scorer uses."""
        return "up" if self.side == "C" else "down"

    def clock(self) -> str:
        """The declared time on a normal 09:30 open, for reading, never for logic.

        A label. Every decision below is taken against the session's own open,
        which is what keeps a half day correct; this exists so a book id, a
        journal row and a leaderboard line can all name the same minute in the
        words the operator thinks in.
        """
        at = dt.datetime(2000, 1, 3, 9, 30) + dt.timedelta(
            minutes=self.minutes_after_open)
        return f"{at:%H:%M}"

    def window(self, day: dt.date) -> tuple[dt.datetime, dt.datetime] | None:
        """This schedule's open and close on ``day``, or ``None`` when it cannot fire.

        ``None`` on a day the market is shut, and also on a session too short to
        contain the declared minute -- a 13:00 early close is 210 minutes long,
        so a book scheduled at 300 has no window rather than a window past the
        bell. Absent, not silently clamped to the close: clamping would move the
        experiment to a different time of day and report it under the old name.
        """
        session = session_for(day)
        if session is None:
            return None
        opens = session.open + dt.timedelta(minutes=self.minutes_after_open)
        if opens >= session.close:
            return None
        closes = min(opens + dt.timedelta(minutes=self.window_minutes),
                     session.close)
        return opens, closes

    def is_open(self, now: dt.datetime) -> bool:
        """Whether ``now`` falls inside this schedule's window.

        ``now`` must be timezone-aware; a naive datetime is an error here rather
        than a default-to-UTC, because guessing the zone is how a session ends up
        an hour wrong -- and this function's entire job is a time of day.
        """
        if now.tzinfo is None:
            raise ValueError("a scheduled entry needs a timezone-aware clock; "
                             "a naive datetime is an error, not UTC")
        eastern = now.astimezone(ET)
        bounds = self.window(eastern.date())
        if bounds is None:
            return False
        opens, closes = bounds
        return opens <= eastern < closes

    def describe(self) -> str:
        """One sentence, in the words a result is read against."""
        side = "a call" if self.side == "C" else "a put"
        return (f"buy {side} at {self.clock()} Eastern "
                f"({self.minutes_after_open} minutes after the open), on the "
                f"first cycle inside a {self.window_minutes}-minute window, "
                f"once a session -- triggered by the clock and by nothing the "
                f"market did")
