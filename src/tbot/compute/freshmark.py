"""Correcting a delayed option mark to a live underlying, and saying so.

The option book this bot can afford is **exactly 15 minutes old**. That is not
an inference: measured 2026-09-09 four independent ways, all agreeing on a basin
of 900-960s with a minimum at 915s -- a lag fit against the tape (MAE $0.196 at
915s against $0.885 at zero), Cboe's own self-declared `data_age_s` of 919-920s
in this bot's ledger, the structural jump from 136 usable contracts to 2,196 at
exactly open plus fifteen minutes, and the point at which the correction below
stops improving. Meanwhile the running service reported a **median 57.6s**: a
sixteenfold understatement, because `nasdaq_chain` stamped the option book with
the underlying equity's real-time clock.

Fixing the *stamp* alone removes exactly **$0** of error. It only makes the bot
honest about a book it still cannot price against, and costs 0.26 of data
accuracy doing it. This module is the other half: it corrects the price, so the
honesty is affordable.

**The correction is one line of arithmetic.** A quote's mid was struck when the
underlying was at ``book_spot``; the underlying is now at ``live_spot``; to first
order the option has moved by its own delta times the difference::

    shifted = mid + delta * (live_spot - book_spot)

Measured against the market's own later print -- the book captured 915s later
*is* the recorded truth for the earlier instant, so this is scored out of sample
against recorded prices rather than against a model -- in the delta band the risk
engine actually trades (n=5,663):

    stale mid     median $30.00   mean $34.74   p90 $67.50
    delta-shift   median  $8.11   mean $11.05   p90 $21.75    wins 84.1%

The share of marks wrong by more than the **entire** $15-46 round-trip friction
budget falls from **30.9% to 2.7%**; in the ACT/LEAN band (delta 0.40-0.60) from
37.1% to 1.6%. Today the typical mark in the traded band is wrong by more than
the top of the friction budget; corrected, it is wrong by less than the bottom.

On the decision that costs money, scored against those recorded later prints::

    true P&L      stale fires    shifted fires    correct
       -52%          86.1%           99.5%       FIRE   <- stale misses a real breach
       -48%           8.5%            0.6%       hold   <- stale fires falsely
    wrong stop decisions, six levels:  4.36% -> 0.33%   (13x)

**Why not the full repricer.** `compute/repricer.py` re-solves implied
volatility and reprices through a 301-step binomial. Measured, it is *worse*:
$10.96 against the delta-shift's $8.11 in band, and on puts $20.83 against
$11.66 -- because `nasdaq_chain` solves IV by **European** inversion and the
repricer prices puts **American**, a model mismatch worth up to +$346 per
contract on deep ITM puts (see :func:`tbot.compute.repricer.reprice`). With that
made consistent the two methods are statistically indistinguishable, within
$0.35 at every DTE **including 0-2 DTE, where gamma was supposed to break the
linear shift and does not**. The surface, the re-solve and the binomial buy
nothing measurable and cost 7.61 ms per contract -- 16.5s to walk the book, on a
loop already running 20% of cycles over its 15s ingest budget. This is 0.49 ms
for the whole book.

**Three guards, each because the measurement demanded it.**

*Only inside the delta band.* Across the whole book the correction wins on just
46.3% of observations -- a coin flip. Inside 0.30-0.65 it wins on 84.1%. Deep
wings have unreliable deltas and near-zero premium, and shifting them adds noise
to numbers already below the cost gate. This is why two independent passes
disagreed about this method: one measured in the band and one across the book,
and both were right about their own population.

*Only when the live spot is trustworthy.* The correction is only as good as
``live_spot``. Injected error measured: $0.50 still beats doing nothing, **$1.00
is worse than doing nothing**, $2.00 is four times worse. Break-even is ~$0.75.
A modelled mark on a broken spot feed is worse than a stale recorded one, so the
spot must be corroborated every cycle rather than assumed -- two free real-time
sources agreeing to a median $0.01 is seven times inside tolerance, but only
while they still agree.

*Not in the first thirty minutes.* Before open+15 the book has not reached the
session at all -- 136 usable contracts against 2,196 after -- and the first
minutes carry the widest quotes and the least reliable deltas of the day.

**Provenance travels with the number.** A shifted mark is a *modelled* price and
this repository's standing rule is that a modelled price is never quoted as a
recorded one. :class:`Mark` carries its own basis and effective age so a caller
can refuse it, and so nothing downstream can mistake it for something the market
printed. It is legitimate for exit and stop decisions, which is where the 13x
lives. It must never reach realised P&L, a fill price, or the round-trip record:
those are recorded-price fields and the market, not this module, sets them.
"""

from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass

from tbot.market_calendar import ET, session_for

__all__ = [
    "MAX_SPOT_DISAGREEMENT",
    "SHIFT_DELTA_MAX",
    "SHIFT_DELTA_MIN",
    "WARMUP_MINUTES",
    "Mark",
    "refusal_reason",
    "shift_marks",
]

SHIFT_DELTA_MIN = 0.30
SHIFT_DELTA_MAX = 0.65
"""The band where the correction is measured to work.

Inside: wins on 84.1% of observations. Across the whole book: 46.3%, which is a
coin flip. Applied only where it is known to help, never everywhere.
"""

MAX_SPOT_DISAGREEMENT = 0.75
"""Dollars of disagreement between spot sources above which nothing is shifted.

Measured break-even. At $0.50 of spot error the correction still beats the stale
mid; at $1.00 it is worse than doing nothing; at $2.00 it is four times worse.
Unknown is not zero: with no corroborating source the caller passes ``None`` and
gets recorded marks back.
"""

MIN_MOVE = 0.25
"""Dollars the underlying must have moved before anything is corrected.

Below this the correction is a wash or worse -- measured, it improves only
38.4% of contracts under $0.25 of move and its p90 error *rises* from $0.25 to
$0.29. It also relabels an unchanged mark as ``"shifted"``, which inverts
"stale data is always visibly stale" on the 18.7% of cycles that move less than
this.
"""

WARMUP_MINUTES = 30.0
"""Minutes after the open before any mark is shifted.

The book does not reach the session until open+15 -- measured, 136 usable
contracts until 09:45:33 ET and 2,196 one minute later -- and the opening quotes
are the widest and least reliable of the day.
"""


@dataclass(frozen=True, slots=True)
class Mark:
    """One contract's mark, with where it came from attached.

    A bare ``float`` cannot say whether it was printed by the market or produced
    by a model, and the same number feeds the exit rules, ``equity`` and the kill
    switch. Carrying the basis is what keeps "provenance travels with every
    result" enforceable at the point it matters.
    """

    value: float
    basis: str
    """``"recorded"`` -- the book's own mid. ``"shifted"`` -- modelled."""

    effective_age_s: float
    """How old this number really is.

    For a recorded mark, the book's age. For a shifted one, the age of the
    *spot* it was corrected to, because that is what now sets its level.
    """

    shift: float = 0.0
    """Dollars the mark was moved. Zero for a recorded mark."""

    recorded: float = 0.0
    """The book's own mid, always, whatever ``value`` holds.

    Both are carried so a consumer picks the basis it is entitled to rather than
    being handed one silently. The exit path needs this: its *trigger* may use a
    modelled value, but its *fill* is priced off the recorded bid, and a trigger
    that is corrected while the fill is not makes the error one-sided.

    Measured on a live book at the p90 fifteen-minute move: the corrected mark
    fires a stop the recorded mid would not, the simulator then fills at the
    900s bid $12.95 while the true live bid is $11.95, and the paper result is
    flattered by **$99.59 per contract** -- on a real venue the order simply
    would not fill. That is $25.82 at the median move and up to 24% of this
    account's entire realised record, booked into the round-trip history the
    learning loop needs thirty clean observations of.
    """

    @property
    def is_modelled(self) -> bool:
        return self.basis != "recorded"


def _usable(spot: float | None) -> bool:
    """A spot that can be corrected against: finite and strictly positive.

    `book_spot` was guarded on ``is None`` alone, and Cboe's parser can produce
    exactly ``0.0`` from a missing `current_price`. Measured: a book spot of
    zero against a live 370 turns a $5.00 mid into **$190.00** -- $18,500 on one
    contract -- because the move it computes is the entire price of the stock.
    """
    return spot is not None and math.isfinite(spot) and spot > 0.0


def _window_reason(now: dt.datetime) -> str | None:
    """Why the clock forbids correcting right now, in words, or ``None``.

    Split out of the boolean it used to be so that the refusal can be *said*
    rather than merely taken. The three cases want three different operator
    readings -- no session at all, the opening warmup, and the frozen book
    after the close -- and a single ``True`` collapsed them into silence.
    """
    local = now.astimezone(ET)
    session = session_for(local.date())
    if session is None:
        return "the exchange is closed today, so there is no session to correct into"
    if local >= session.close:
        # Symmetric with the open, and it was missing. Options stop trading at
        # the close while the stock does not, so after 16:00 -- or 13:00 on a
        # half day, which the calendar already knows -- the book is frozen and
        # the underlying keeps moving. Shifting against that difference prices
        # a move the option could not have participated in. Measured exposure
        # before this guard: 16:00 to midnight every weekday, ~480 cycles.
        return (f"options stopped trading at {session.close:%H:%M} Eastern, so "
                f"the book is frozen while the underlying keeps moving")
    elapsed = (local - session.open).total_seconds() / 60.0
    if elapsed < WARMUP_MINUTES:
        return (f"{WARMUP_MINUTES - elapsed:.0f} minutes still to run of the "
                f"{WARMUP_MINUTES:.0f}-minute opening warmup")
    return None


def refusal_reason(*, book_spot: float | None, live_spot: float | None,
                   spot_disagreement: float | None, live_spot_age_s: float | None,
                   now: dt.datetime) -> str | None:
    """Why nothing may be corrected this cycle, in words, or ``None`` if it may.

    :func:`shift_marks` computes its refusal by calling this, so the loop's
    decision and anything that reports the decision are one function and cannot
    drift apart.

    It exists because "the correction did not fire" and "the correction cannot
    fire" looked identical from outside: every mark came back
    ``basis="recorded"`` with no log line and no field, on the cycles where the
    source could never have supported it and on the cycles where the tape had
    simply not moved a quarter. A feature that is silently off is the defect,
    not the silence around it. This is the sentence the log line and the
    dashboard print.

    Order is the order of the guards themselves, most fundamental first, and
    every absent or non-finite input lands on the refusing side.
    """
    if not _usable(book_spot):
        return "the book publishes no usable spot to measure a move from"
    if not _usable(live_spot):
        return "there is no live underlying price to correct towards"
    if spot_disagreement is None or not math.isfinite(spot_disagreement):
        return ("the live spot is uncorroborated: no second real-time source "
                "agreed with it, and a modelled mark on an unchecked spot is "
                "worse than a stale one")
    if spot_disagreement > MAX_SPOT_DISAGREEMENT:
        return (f"the two spot sources disagree by ${spot_disagreement:.2f}, "
                f"past the ${MAX_SPOT_DISAGREEMENT:.2f} measured break-even")
    if live_spot_age_s is None or not math.isfinite(live_spot_age_s):
        return "the live print carries no usable clock, so its age is unknown"
    move = live_spot - book_spot
    if abs(move) < MIN_MOVE:
        return (f"the book and the underlying differ by ${move:+.2f}, under the "
                f"${MIN_MOVE:.2f} minimum move")
    return _window_reason(now)


def shift_marks(
    quotes,
    *,
    book_spot: float | None,
    live_spot: float | None,
    book_age_s: float,
    now: dt.datetime,
    spot_disagreement: float | None = None,
    only: set[str] | None = None,
    live_spot_age_s: float = 0.0,
) -> dict[str, Mark]:
    """Marks for ``quotes``, corrected to ``live_spot`` where that is sound.

    Every contract that has a mid gets a :class:`Mark`. Contracts outside the
    delta band, and every contract when a guard refuses, come back on their
    recorded mid with ``basis="recorded"`` -- so a caller always gets a complete
    set and never has to guess why one is missing.

    ``spot_disagreement`` is dollars between two independent real-time spot
    sources. ``None`` means uncorroborated, which is refused rather than assumed
    good: a modelled mark on a broken spot feed is worse than a stale one.

    ``only`` restricts the shift to named contracts -- the held book, in
    practice, since that is where a wrong mark fires a stop.
    """
    out: dict[str, Mark] = {}
    move = (0.0 if book_spot is None or live_spot is None
            else live_spot - book_spot)

    # Every guard is a refusal to model, and each is written so that a value
    # which is absent, non-finite or nonsensical lands on the refusing side.
    # NaN defeats an ordinary comparison -- `nan > 0.75` is False -- so the
    # finiteness of each input is asserted rather than inferred.
    refuse = refusal_reason(
        book_spot=book_spot, live_spot=live_spot,
        spot_disagreement=spot_disagreement,
        live_spot_age_s=live_spot_age_s, now=now) is not None

    for q in quotes:
        mid = getattr(q, "mid", None)
        if mid is None:
            continue
        occ = q.occ_symbol
        delta = getattr(q, "delta", None)
        eligible = (
            not refuse
            and delta is not None
            and SHIFT_DELTA_MIN <= abs(delta) <= SHIFT_DELTA_MAX
            and (only is None or occ in only)
        )
        if not eligible:
            out[occ] = Mark(value=mid, basis="recorded",
                            effective_age_s=book_age_s, recorded=mid)
            continue

        shifted = mid + delta * move
        if shifted <= 0:
            # A correction that prices a contract at or below zero has left the
            # range where a first-order shift means anything. The recorded mid
            # is wrong but it is at least a price the market printed.
            out[occ] = Mark(value=mid, basis="recorded",
                            effective_age_s=book_age_s, recorded=mid)
            continue
        out[occ] = Mark(value=round(shifted, 4), basis="shifted",
                        effective_age_s=live_spot_age_s,
                        shift=round(shifted - mid, 4), recorded=mid)
    return out
