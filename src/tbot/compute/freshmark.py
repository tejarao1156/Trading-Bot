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

**The correction slides a mark. It does not age it.** That is the second half of
the arithmetic and it was missing, and for a long time nothing stopped the
first-order line above being applied to a gap it was never measured against.
Measured 2026-09-14 on a real contract -- TSLA $365 call, expiry 2026-09-18,
Friday's closing book against Monday's opening spot, reconstructed exactly from
this repository's own :func:`tbot.compute.greeks.bs_price` at 37.4% implied
volatility and reproduced by :mod:`tests.test_freshmark`::

    Friday recorded mid                            $7.925
      spot move -$5.30 via delta 0.5261            -2.788
      gamma convexity  0.5 * 0.021 * 5.30^2        +0.295
      weekend decay + higher order (2.73 days)     -1.616
      fair value at Monday's open                  $3.816
      what the first-order line alone says         $5.137
                               too high by $132 a contract, 35%

Decay beat convexity better than five to one, and the line published the number
as five seconds old. Three things follow, and each is a measurement rather than
a preference.

*The convexity term is now carried, because it is free and it is exact.* The
error the first-order line omits scales with the **square** of the move, so it
is nothing where the correction was measured and everything outside it. Measured
per contract on the contract above: $0.25 of move costs $0, $2.50 costs $7,
$5.30 costs $29 and $10.00 costs $105. The term that removes it is one
multiplication, and the quote's own gamma pays for it -- the *book's* gamma,
never a modelled one, because the delta it sits beside came from the same book
and mixing a vendor delta with a solved gamma would mix two sources inside one
snapshot.

*There is now a ceiling on the move, and past it the mark is refused.* With
convexity carried, the residual of a second-order correction against exact
Black-Scholes stays inside ``MATERIAL_DOLLARS`` up to :data:`MAX_MOVE` for every
contract in the traded delta band, and passes it immediately after. Past that
the binding error is not the order of the expansion at all: it is the static
volatility this module has no way to observe. A 1.4% fall in the underlying is a
volatility event, vega on the contract above is $20 a contract per volatility
point, and Monday's implied volatility is simply not in Friday's book.

*There is now a ceiling on the age of the book, and past it the mark is
refused.* A correction that ages nothing is only honest while the ageing it
omits is immaterial, which is what a 915-second book buys it and nothing else
does. See :data:`MAX_BOOK_AGE_S` for the measured decay ladder.

**What this module refuses to invent.** Monday's implied volatility is
unobservable from Friday's book, and the stock fell, so real volatility probably
*rose*: $3.816 is a lower bound taken under static volatility. Weekend theta is
not full calendar decay either, because the market discounts days it is closed,
so the $162 a contract of decay above is an upper bound. The honest answer is a
range, and picking a point inside a range the data does not determine is exactly
the "missing data must never become invented data" mistake. So the correction
refuses, and the caller gets the recorded mid back carrying the book's own age
-- wrong, but wrong and visibly stale, which is a thing a caller can act on.
"""

from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass

from tbot.market_calendar import ET, session_for

__all__ = [
    "LINEAR_MOVE_MAX",
    "MATERIAL_DOLLARS",
    "MAX_BOOK_AGE_S",
    "MAX_MOVE",
    "MAX_SPOT_DISAGREEMENT",
    "MIN_MOVE",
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

WARMUP_MINUTES = 30.0
"""Minutes after the open before any mark is shifted.

The book does not reach the session until open+15 -- measured, 136 usable
contracts until 09:45:33 ET and 2,196 one minute later -- and the opening quotes
are the widest and least reliable of the day.
"""

MATERIAL_DOLLARS = 15.0
"""Dollars a contract at which an omitted term stops being a rounding error.

Not a new number and not a preference: it is the **bottom** of this repository's
own measured round-trip friction budget, $15-46, the figure every cost gate is
calibrated against and the yardstick this module's own opening paragraph already
uses ("wrong by more than the entire $15-46 round-trip friction budget"). The
bottom rather than the top, because a threshold justified by the widest spread
in the book would let the tightest contracts carry error that dwarfs their own
cost of trading.

:data:`MAX_MOVE`, :data:`MAX_BOOK_AGE_S` and :data:`LINEAR_MOVE_MAX` are all
derived from it by measurement rather than chosen. It is written once here
because three copies of a materiality floor is how one of them quietly stops
matching the other two.
"""

MIN_MOVE = 0.25
"""Dollars the underlying must have moved before anything is corrected.

Below this the correction is a wash or worse -- measured, it improves only
38.4% of contracts under $0.25 of move and its p90 error *rises* from $0.25 to
$0.29. It also relabels an unchanged mark as ``"shifted"``, which inverts
"stale data is always visibly stale" on the 18.7% of cycles that move less than
this.

Re-justified against the convexity term added alongside :data:`MAX_MOVE`: at
$0.25 the term the first-order line omits is **$0.2 a contract** at worst across
the traded band, four hundredths of the tightest tick this bot trades on, so
nothing about this floor changes and it stays where it was measured.
"""

LINEAR_MOVE_MAX = 2.00
"""Dollars of move past which a mark with no published gamma is not corrected.

Unknown is not zero. A quote whose gamma is absent, non-finite or the ``0.0``
that :meth:`ChainSnapshot.usable_for_gex` already documents as a stand-in for
"deep in the money or illiquid" cannot carry the convexity term, and the size of
the term it is missing is *unknown*, not small. It is corrected only while that
omission is bounded below :data:`MATERIAL_DOLLARS` by the move alone.

Measured 2026-09-14 with this repository's own :func:`greeks.bs_price`, worst
case over the traded delta band (calls and puts, 1-45 DTE, 30-60% implied), as
dollars per contract of first-order-only error::

    $1.00 ->  $3.5     $2.00 -> $13.9     $2.50 -> $21.7     $3.00 -> $31.2

$2.00 is the last whole quarter inside the floor. This is a rare path: in the
0.30-0.65 delta band a book that publishes a delta essentially always publishes
a gamma beside it.
"""

MAX_MOVE = 5.00
"""Dollars of move past which nothing is corrected, and the mark stays recorded.

The floor had no ceiling, and that is the hole tonight's $132 a contract fell
through: a band measured on fifteen-minute drifts, applied to a weekend gap.

Three measurements put it here, and the third is the binding one.

*The second-order residual.* With convexity carried, the residual of this
correction against exact Black-Scholes at constant time and volatility, worst
case over the traded delta band (calls and puts, 1-45 DTE, 30-60% implied),
in dollars per contract::

    $2.50 ->  $1.6    $5.00 -> $13.4    $5.30 -> $16.1    $6.00 -> $23.5

$5.00 is the last whole dollar inside :data:`MATERIAL_DOLLARS`; tonight's $5.30
is already past it.

*The population it was measured on.* The 84.1% win rate was measured on
fifteen-minute drifts whose live-against-book gap runs a median $0.64 and a p90
$2.11. $5.00 is roughly 2.4 times that p90 -- already well outside the sample
that produced the number this module is trusted on.

*The volatility this module cannot see.* Past the measured band the order of the
expansion stops being what breaks. A 1.4% fall in the underlying is a volatility
event, and the correction holds volatility fixed at whatever the stale book
solved. Vega on the contract in the module docstring is $20 a contract per
volatility point, so one or two points of volatility repricing swamps every
Taylor term above. Monday's implied volatility is not in Friday's book, it
cannot be inferred from it, and a correction that pretends otherwise is
inventing the one input it is missing.

Refusing is not free -- the recorded mid is wrong by the whole first-order term,
$279 a contract at tonight's move -- but it is wrong *and labelled*, carrying
the book's own age, so a caller can refuse it. A modelled mark stamped five
seconds old cannot be refused by anyone, because nothing about it says to.
"""

MAX_BOOK_AGE_S = 3600.0
"""Seconds of book age past which nothing is corrected.

The correction slides a mark to a new spot. It does not age the option, and an
option is worth less at Monday's close than at Monday's open. That is honest
only while the decay it omits is immaterial, which is a property of the
**915-second** book it was measured on and of nothing else.

Measured 2026-09-14 with :func:`greeks.bs_price`, worst case over the traded
delta band (1-45 DTE, 30-60% implied), as dollars per contract of decay a
correction that ages nothing silently omits::

      915s ->   $2.4      1800s ->   $4.8      3600s ->   $9.7
     7200s ->  $19.6     14400s ->  $40.2     86400s -> $365.8

One hour is the last round age inside :data:`MATERIAL_DOLLARS`, and two hours is
past it. It is also four times the age the correction was actually measured at,
which is as far as an unmeasured extrapolation should reach. During a session a
book older than this is a dead feed, not a slow one; the capability ladder is
the right place for that, and a mark corrector is not.

On the 2.73-day book that produced tonight's $132, this guard reads $162 a
contract of omitted decay on that contract alone and $559 at the worst of the
band -- and that $162 is an **upper** bound, because the market discounts days
it is closed and does not charge full calendar theta across a weekend. The
honest output is a range. This refuses rather than picking a point inside it.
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

    slide: float = 0.0
    """The first-order dollars: ``delta * move``. Zero for a recorded mark.

    Split out of :attr:`shift` rather than left implied in it. The two terms
    answer different questions and fail differently -- the slide is the whole
    correction's reason for existing, the convexity below is the term whose
    absence cost $132 a contract -- and a single total cannot say which of them
    a mark is leaning on.
    """

    convexity: float | None = None
    """The second-order dollars: ``0.5 * gamma * move**2``, or ``None``.

    ``None`` means the quote published no usable gamma, so the term is
    **unknown** rather than zero, and the mark is first order only. The
    distinction is not decorative: it is what :data:`LINEAR_MOVE_MAX` acts on,
    and reading the absent term as zero is precisely how a first-order line gets
    applied to a move it cannot survive.

    ``0.0`` is a real measurement: gamma was published and the move was small
    enough that the term rounds away.
    """

    @property
    def is_modelled(self) -> bool:
        return self.basis != "recorded"

    @property
    def is_second_order(self) -> bool:
        """Whether the convexity term is inside :attr:`value`.

        A first-order mark and a second-order one are different claims about
        the same contract, and at a $5 move they differ by $26 a contract. A
        caller that cares which it was handed can ask; nothing has to infer it
        from the arithmetic.
        """
        return self.convexity is not None


def _usable(spot: float | None) -> bool:
    """A spot that can be corrected against: finite and strictly positive.

    `book_spot` was guarded on ``is None`` alone, and Cboe's parser can produce
    exactly ``0.0`` from a missing `current_price`. Measured: a book spot of
    zero against a live 370 turns a $5.00 mid into **$190.00** -- $18,500 on one
    contract -- because the move it computes is the entire price of the stock.
    """
    return spot is not None and math.isfinite(spot) and spot > 0.0


def _window_reason(now: dt.datetime, book_age_s: float | None = None) -> str | None:
    """Why the clock forbids correcting right now, in words, or ``None``.

    Split out of the boolean it used to be so that the refusal can be *said*
    rather than merely taken. The three cases want three different operator
    readings -- no session at all, the opening warmup, and the frozen book
    after the close -- and a single ``True`` collapsed them into silence.

    ``book_age_s`` adds the fourth: a book captured *before this session opened*
    is a book from a session the option could not trade through, so the gap it
    would be corrected across contains a close. That is the general statement of
    the $132 in the module docstring, and :data:`MAX_BOOK_AGE_S` is only the
    numeric half of it -- between open+30 and open+60 a book can be inside the
    hour and still predate the bell.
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
    if book_age_s is not None and math.isfinite(book_age_s):
        # `now` stands in for the capture instant, which is what it is on the
        # live loop and what `data_age_s` is measured against. Under a replay
        # where `now` runs ahead of ingest this reads the book as *younger*
        # than it was, so the skew can only ever make this guard lenient --
        # never make it refuse a book it should have allowed.
        taken = local - dt.timedelta(seconds=max(book_age_s, 0.0))
        if taken < session.open:
            return (f"the book was captured at {taken:%H:%M} Eastern, before "
                    f"this session opened at {session.open:%H:%M}, so the gap "
                    f"it would be corrected across contains a close the option "
                    f"did not trade through")
    return None


def refusal_reason(*, book_spot: float | None, live_spot: float | None,
                   spot_disagreement: float | None, live_spot_age_s: float | None,
                   now: dt.datetime,
                   book_age_s: float | None = None) -> str | None:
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

    ``book_age_s`` is how old the option book is, and it is what the two
    ageing guards -- :data:`MAX_BOOK_AGE_S` and the session boundary in
    :func:`_window_reason` -- are read against. It is **optional only so that
    the callers that merely report this sentence keep working while they are
    wired**, and a caller that omits it gets an incomplete answer: the decision
    that moves money always includes these guards, because
    :func:`shift_marks` takes ``book_age_s`` as a required argument and always
    passes it here. A reporting caller that does not pass it will say the
    correction is live on a cycle where :func:`shift_marks` has refused it,
    which is the one direction of drift this pair of functions exists to
    prevent. Pass it.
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
    if book_age_s is not None:
        if not math.isfinite(book_age_s):
            return ("the book carries no usable clock, so its own age is "
                    "unknown and the decay this correction omits cannot be "
                    "bounded")
        if book_age_s > MAX_BOOK_AGE_S:
            return (f"the book is {book_age_s / 60.0:.0f} minutes old, past "
                    f"the {MAX_BOOK_AGE_S / 60.0:.0f}-minute ceiling: this "
                    f"correction slides a mark to a new spot and does not age "
                    f"it, and past that the decay it omits passes "
                    f"${MATERIAL_DOLLARS:.0f} a contract")
    move = live_spot - book_spot
    if abs(move) < MIN_MOVE:
        return (f"the book and the underlying differ by ${move:+.2f}, under the "
                f"${MIN_MOVE:.2f} minimum move")
    if abs(move) > MAX_MOVE:
        return (f"the book and the underlying differ by ${move:+.2f}, past the "
                f"${MAX_MOVE:.2f} ceiling this correction was measured inside: "
                f"a move that size reprices volatility, and the volatility it "
                f"repriced to is not in this book")
    return _window_reason(now, book_age_s)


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

    ``book_age_s`` is load-bearing rather than decorative. It is the age the
    recorded marks are labelled with *and* the input to the two ageing guards,
    because this correction moves a mark to a new spot without ageing the
    option at all -- see :data:`MAX_BOOK_AGE_S`.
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
        live_spot_age_s=live_spot_age_s, now=now,
        book_age_s=book_age_s) is not None

    for q in quotes:
        mid = getattr(q, "mid", None)
        if mid is None:
            continue
        occ = q.occ_symbol
        delta = getattr(q, "delta", None)
        # The *book's* gamma, beside the book's own delta, never one solved
        # here from the book's volatility: the two terms of one Taylor
        # expansion have to come from one snapshot, and mixing a vendor delta
        # with a modelled gamma is "never mix sources inside one snapshot" in
        # miniature. A gamma that is absent, non-finite or the `0.0` that
        # `usable_for_gex` already documents as a stand-in for "deep in the
        # money or illiquid" is UNKNOWN, not zero -- so the term is None and
        # the mark stays first order, inside `LINEAR_MOVE_MAX` only.
        gamma = getattr(q, "gamma", None)
        convexity = (
            0.5 * gamma * move * move
            if gamma is not None and math.isfinite(gamma) and gamma > 0.0
            else None)
        eligible = (
            not refuse
            and delta is not None
            and SHIFT_DELTA_MIN <= abs(delta) <= SHIFT_DELTA_MAX
            and (only is None or occ in only)
            and (convexity is not None or abs(move) <= LINEAR_MOVE_MAX)
        )
        if not eligible:
            out[occ] = Mark(value=mid, basis="recorded",
                            effective_age_s=book_age_s, recorded=mid)
            continue

        slide = delta * move
        shifted = mid + slide + (convexity or 0.0)
        if shifted <= 0:
            # A correction that prices a contract at or below zero has left the
            # range where this expansion means anything. The recorded mid is
            # wrong but it is at least a price the market printed.
            out[occ] = Mark(value=mid, basis="recorded",
                            effective_age_s=book_age_s, recorded=mid)
            continue
        out[occ] = Mark(value=round(shifted, 4), basis="shifted",
                        effective_age_s=live_spot_age_s,
                        shift=round(shifted - mid, 4), recorded=mid,
                        slide=round(slide, 4),
                        convexity=(None if convexity is None
                                   else round(convexity, 4)))
    return out
