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
and both were right about their own population. **The floor of that band is now
0.08, R4's own entry floor, and not 0.30** -- at the $250 per-contract cap the
whole affordable book tops out at ``|delta|`` 0.2512, so a band starting at 0.30
was a defence that could not engage on a single position this account is able to
hold. :data:`SHIFT_DELTA_MIN` carries the re-measurement, including what in it
is measured and what is not.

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
    "BOUND_PAST_MAX_MOVE",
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
    "uncorrected_note",
]

SHIFT_DELTA_MIN = 0.08
SHIFT_DELTA_MAX = 0.65
"""The band where the correction is measured to work.

Inside 0.30-0.65: wins on 84.1% of observations. Across the whole book: 46.3%,
which is a coin flip. Applied only where it is known to help, never everywhere.

**The floor was 0.30 and the account it was fitted to no longer exists.** It was
set when ``max_cost_per_contract`` was $800, where ``config.py``'s own measured
table records the highest reachable ``|delta|`` as 0.646 -- band and buyable
universe matched almost exactly. The cap is now **$250**, that same table says
**0.356**, and at the $150 cap before it 0.255. Both numbers moved,
independently, and nothing checked that they still met.

Measured 2026-09-15 on this repository's own captured Cboe chain
(``tests/fixtures/tsla_chain_20260903.json.gz``, 4,720 contracts, spot
$372.805) through R3's own ``passes_liquidity``, R4's 0.08-0.65 entry band and
the $250 cap: **17 tradeable contracts, highest |delta| 0.2512, median 0.1278,
and 0 of 17 at or above 0.30**. The one live round trip on the ledger was a
``|delta|`` 0.1482 contract. So the defence measured at a 13x reduction in
wrong stop decisions could not engage on a single position this float is able
to hold, and said nothing about it: ``refusal_reason`` carries no delta term, so
``/api/freshness`` published ``correction_refused_because: null`` beside
``shifted_count: 0``.

**The floor is now the entry band's floor**, and the two reasons the old one
gave were re-measured on the book this account actually trades rather than
inherited:

*"Deep wings have unreliable deltas."* Not at 0.08-0.30 on a liquid book.
Against Black-Scholes at each quote's own published implied volatility, the
vendor's delta on all 17 affordable contracts agrees to a **median 0.0026 and a
maximum 0.0065** -- the same tolerance as the 0.30-0.65 band beside it (median
0.0020) -- and every one publishes a gamma.

*"Near-zero premium, below the cost gate."* Not at 0.08-0.30 either: those mids
run $0.80-$2.46. That description belongs to ``|delta| < 0.08``, which is 599
contracts on this fixture with a **median mid of $0.20** -- and which R3's $0.50
premium floor and R4's entry band already exclude. The 46.3% whole-book win rate
was measured on a population dominated by exactly those rows.

*What the arithmetic does below 0.30.* Same fixture, error against exact
Black-Scholes at constant volatility and time, at the measured p90
fifteen-minute drift of $2.11, dollars per contract::

                        stale mid        second-order correction
    liquid 0.08-0.30    median 39.17     median 0.42   p90 0.99   max 1.26
    liquid 0.30-0.65    median 96.32     median 0.44   p90 0.71   max 1.16

wins 100% of contracts in both bands. The uncorrected error below 0.30 is past
:data:`MATERIAL_DOLLARS` and past the top of the whole $15-46 round-trip
friction budget; the corrected one is four hundredths of it.

**What this is not.** It is not a re-measurement of the 84.1% out-of-sample win
rate below 0.30. That figure was scored against the market's own later print,
and it needs two chain captures 915 seconds apart; this repository holds one.
What is measured here is that the *arithmetic* is as sound below 0.30 as inside
it and that the two stated reasons for the old floor are properties of a
population the risk engine already refuses. The out-of-sample score below 0.30
remains unmeasured and is recorded as such rather than asserted.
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

$2.00 is the last whole quarter inside the floor. This is a rare path, and
widening :data:`SHIFT_DELTA_MIN` did not make it commoner: re-counted on this
repository's own captured chain rather than carried over, **1,266 of 1,266**
contracts in the 0.08-0.65 band publish a usable gamma beside their delta,
exactly as 653 of 653 do inside 0.30-0.65. A book that publishes a delta here
publishes a gamma with it.
"""

MAX_MOVE = 4.00
"""Dollars of move past which nothing is **estimated**. See the bound below.

The floor had no ceiling, and that is the hole tonight's $132 a contract fell
through: a band measured on fifteen-minute drifts, applied to a weekend gap.

Three measurements put it here, and the third is the binding one.

*The second-order residual.* With convexity carried, the residual of this
correction against exact Black-Scholes at constant time and volatility, worst
case over the traded delta band (calls and puts, 1-45 DTE, 30-60% implied),
in dollars per contract::

    band            $2.50    $4.00    $4.50    $5.00    $5.30    $6.00
    0.30-0.65        $1.6     $6.7     $9.7    $13.4    $16.1    $23.5
    0.08-0.65        $1.9     $7.8    $11.1    $15.2    $18.1    $26.0

This was $5.00, the last whole dollar inside :data:`MATERIAL_DOLLARS` on the
0.30-0.65 band it was measured against. Widening :data:`SHIFT_DELTA_MIN` to the
entry band's floor widened the population it is a worst case over, and $5.00 is
$15.2 on the wider one -- past the floor, on a 1-DTE 30%-implied put at
``|delta|`` 0.106, a contract this float can and does buy. **$4.00 is the last
whole dollar inside the floor on the band actually corrected**, so the ceiling
moved with the band rather than being left behind at a number that no longer
described it. Re-derived rather than recalled, and
``test_the_second_order_residual_stays_inside_the_friction_floor_at_the_ceiling``
recomputes it from :func:`greeks.bs_price` on every run.

The $4.00 and $4.50 cells of the 0.30-0.65 row were the row below them, copied
up, until review recomputed them: printed as $7.8 and $11.1, they said the two
bands were *identical* where the wider one is materially worse, which reads as
evidence against the change they were quoted to justify. Both rows are now
recomputed cell by cell by
``test_the_ceiling_table_reports_the_band_it_was_measured_on``, on this
repository's own :func:`greeks.bs_price`, so a copied cell fails the build.
The grid is not what decides them: on a 200-700 strike grid every cell of both
rows is unchanged.

Tightening it is the safe direction on the side that fires a stop, and it is
rare on both: the p90 fifteen-minute drift is $2.11, so $4 and $5 are far out
in the same tail, and past the ceiling the adverse side is now bounded rather
than abandoned.

**What tightening costs, stated rather than implied.** Between $4.00 and $5.00
of *favourable* move the mark now reverts to the stale recorded mid where the
old ceiling applied the full second-order correction, and the bound
deliberately does not cover that side -- so the recorded mid is too LOW by up
to the first-order term. Two consequences, both real and neither hidden:

* a TARGET that would have fired in that window does not, and for a long-only
  buyer failing to take profit is a cost, not a conservatism;
* the entry path prices a candidate at ``max(row.cost, mark.value * 100)``
  (:meth:`marketview.ContractRow.entry_cost`), so with no correction it costs
  the candidate off the recorded book alone -- too cheap by the first-order
  term less the spread already inside ``row.cost``. At the affordable book's
  own ``|delta|`` ceiling of 0.2512 that term is **$100 at a $4.00 move and
  $126 at $5.00**. A gate reading a price that is too low is a loosening, and
  it is accepted here for one reason: the alternative is not a tighter gate
  but an *estimate measured to be $15.2 a contract wrong* on the band now
  corrected, which is inventing the number rather than refusing it. Raising
  the mark on the favourable side would tighten entry and loosen the exit at
  the same time, on one number both paths read, and the exit is where this
  module has an invariant it will not break: it may add an exit and never take
  one away.

The operator should know the window exists. It is a $4-$5 move against a book
inside the hour, roughly twice the p90 drift, and
``test_a_move_past_the_measured_band_is_refused_rather_than_extrapolated``
pins the behaviour on both sides.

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

**And no caller ever did refuse it, because no caller could.** That sentence was
written as though the exit path could read the label. It cannot: ``Engine.marks``
is a dict of bare floats, so ``basis`` and ``effective_age_s`` have no reader
there at all, and ``exits.py`` records that refusing to act on a stale mark was
measured and *rejected* (-$54,470). ``should_exit``'s UNPRICEABLE guard does not
fire either, because the number is perfectly finite and perfectly wrong. So the
one guard on a gap produced, measured on this repository's own ``should_exit``:
a $250 position, entry $2.20, delta 0.35, TSLA down $6.00, true value about
$0.32 -- and ``hold: +0%, held 0.3 trading hours``. The difference between a
-50% stop and the -85% it was really at is **$87, 17% of the entire float, on
one trade**. See :data:`BOUND_PAST_MAX_MOVE` for what happens there now.
"""

BOUND_PAST_MAX_MOVE = True
"""Past :data:`MAX_MOVE`, the correction stops estimating and starts bounding.

A flag rather than a silent behaviour because it names the distinction the rest
of this module rests on, and because turning it off has to be one edit rather
than a search for an arithmetic branch.

**The bound.** ``mid + delta * move``, first order only, is a *lower bound* on
the value of a long option after an adverse spot move at constant volatility and
time -- not an estimate of it. Gamma is positive for a long option, so the
convexity term the line omits is positive, so the true value is above the line.
Checked rather than argued: over the traded band (1-45 DTE, 30-60% implied,
calls and puts) at every adverse move from $3 to $12, the line is above the true
Black-Scholes value **zero times**, and it sits up to **$191 a contract** below
it. Loose, and loose in the one direction that is safe.
``test_the_bound_sits_under_the_true_value_at_every_move_in_the_band`` re-runs
it.

**Three restrictions, and each one is why this is not the extrapolation
:data:`MAX_MOVE` refuses.**

*Adverse only.* The bound is applied only where ``delta * move`` is negative,
so it can only ever **lower** a mark. It can therefore add a stop and it cannot
invent a target -- the invariant ``exits.py`` states for a freshness defence,
which "may add an exit and never take one away". A $6.00 move the other way is
still refused outright, because on that side the same arithmetic would fire a
TARGET at +68% on a number this module has never been scored against.

*First order only.* The convexity term is deliberately dropped even where the
book publishes a gamma. A second-order *estimate* past the ceiling is the thing
that was measured wrong; omitting the term makes the result more conservative,
never less, which is why :data:`LINEAR_MOVE_MAX` -- a ceiling on an estimate
whose omission is unbounded in an unknown direction -- does not apply here.

*The move ceiling must be the only refusal standing.* Every other guard refuses
for a reason the first-order line cannot answer, and the weekend gap that cost
$132 a contract was a $5.30 move **and** a 2.73-day book. Bounding on the move
alone would have put that $132 straight back. So an uncorroborated spot, a book
past :data:`MAX_BOOK_AGE_S`, a book captured before the bell, the opening warmup
and the closed session all still produce a recorded mark.

**What it costs where it is wrong.** The bound omits ``0.5 * gamma * move**2``,
so it can fire a stop slightly early -- $15 to $29 a contract on the position
above at a $5-$6 move, against a stale mark that reads ``+0%``. The alternative
is not a better number; it is no number.

**Where the bound reaches zero.** ``max(mid + delta*move, 0.0)``: an option is
never worth less than nothing, so zero is the honest floor and not an invention.
``should_exit`` reads a mark at or below zero as ``UNPRICEABLE`` with immediate
urgency, which closes the position -- the right action for a contract whose
first-order value is gone, under a label that says something else. Two things
follow for whoever owns those files: ``exits.py`` should name that case STOP
rather than UNPRICEABLE, and ``SimulatedBroker._corrected_mid`` requires a
strictly positive corrected mark, so at exactly zero the fill falls back to the
stale recorded book and flatters the paper result. Neither is fixed from here --
this module owns the number, not the two consumers of it -- and both are written
down so the next person reads them rather than rediscovers them.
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

    reason: str | None = None
    """Why this mark is **not** the measured correction, in words, or ``None``.

    ``refusal_reason`` answers for the *cycle* and has no delta term in it, so
    on a book where no held contract can reach :data:`SHIFT_DELTA_MIN` it
    returns ``None`` -- and the loop's "marks not corrected this cycle" line
    never printed while ``/api/freshness`` published
    ``correction_refused_because: null`` beside ``shifted_count: 0``. The
    operator read "the correction is available and nothing refused it" off a
    book where it was structurally unreachable. The per-contract half of that
    answer has to live on the contract, which is here.

    ``None`` on a corrected mark, because a mark that was corrected has nothing
    to explain. Set on a bounded one too: a bound is not the measured
    correction and says which guard put it there.

    It costs about **1.9 ms** on the whole-book walk the entry path takes --
    5.7-6.2 ms becoming 7.5-8.4 ms, median of 20 over the captured chain's
    4,720 quotes, three runs -- against a ``build_view`` of 175 ms and a
    15-second ingest budget, so roughly 1% of the step it sits in. Recorded
    rather than waved away, because this module already rejected a repricer on
    a timing measurement and a cost that is not written down is a cost nobody
    re-checks.
    """

    bound: bool = False
    """Whether :attr:`value` is a first-order **lower bound** rather than an
    estimate -- see :data:`BOUND_PAST_MAX_MOVE`.

    ``basis`` answers "recorded or modelled", which is the question the fill
    path and the provenance rule ask. This answers the finer one a stop cares
    about: whether the number is the correction that was measured to a win rate,
    or the one-directional floor that replaces it past :data:`MAX_MOVE`. A
    single "modelled" that meant both would make the two indistinguishable at
    exactly the moment they differ most.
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
    refusals = _refusals(
        book_spot=book_spot, live_spot=live_spot,
        spot_disagreement=spot_disagreement, live_spot_age_s=live_spot_age_s,
        now=now, book_age_s=book_age_s)
    return refusals[0][1] if refusals else None


MOVE_CEILING = "move_ceiling"
"""The one refusal :data:`BOUND_PAST_MAX_MOVE` is allowed to replace.

Named rather than matched on its sentence, because a refusal identified by its
own prose is a refusal that changes meaning the next time the prose is edited.
"""


def _refusals(*, book_spot: float | None, live_spot: float | None,
              spot_disagreement: float | None, live_spot_age_s: float | None,
              now: dt.datetime,
              book_age_s: float | None = None) -> list[tuple[str, str]]:
    """Every guard that refuses this cycle, as ``(name, sentence)``, in order.

    :func:`refusal_reason` is the first sentence of this and nothing else, so
    the operator still reads one reason rather than a list. The **list** exists
    because one caller has to ask a question the first sentence cannot answer:
    is the move ceiling the *only* thing standing? :data:`BOUND_PAST_MAX_MOVE`
    may replace that refusal and no other, and the $132-a-contract weekend gap
    was a move past the ceiling **and** a 2.73-day book -- so a bound taken on
    the first sentence alone would have reinstated it.

    Order is the order of the guards themselves, most fundamental first, and
    every absent or non-finite input lands on the refusing side. The move
    clauses are skipped rather than computed when either spot is unusable,
    which is what the short-circuiting version did implicitly.
    """
    out: list[tuple[str, str]] = []
    if not _usable(book_spot):
        out.append(("book_spot",
                    "the book publishes no usable spot to measure a move from"))
    if not _usable(live_spot):
        out.append(("live_spot",
                    "there is no live underlying price to correct towards"))
    if spot_disagreement is None or not math.isfinite(spot_disagreement):
        out.append(("uncorroborated",
                    "the live spot is uncorroborated: no second real-time "
                    "source agreed with it, and a modelled mark on an "
                    "unchecked spot is worse than a stale one"))
    elif spot_disagreement > MAX_SPOT_DISAGREEMENT:
        out.append(("spot_disagreement",
                    f"the two spot sources disagree by ${spot_disagreement:.2f}, "
                    f"past the ${MAX_SPOT_DISAGREEMENT:.2f} measured break-even"))
    if live_spot_age_s is None or not math.isfinite(live_spot_age_s):
        out.append(("live_spot_clock",
                    "the live print carries no usable clock, so its age is "
                    "unknown"))
    if book_age_s is not None:
        if not math.isfinite(book_age_s):
            out.append(("book_clock",
                        "the book carries no usable clock, so its own age is "
                        "unknown and the decay this correction omits cannot be "
                        "bounded"))
        elif book_age_s > MAX_BOOK_AGE_S:
            out.append(("book_age",
                        f"the book is {book_age_s / 60.0:.0f} minutes old, past "
                        f"the {MAX_BOOK_AGE_S / 60.0:.0f}-minute ceiling: this "
                        f"correction slides a mark to a new spot and does not "
                        f"age it, and past that the decay it omits passes "
                        f"${MATERIAL_DOLLARS:.0f} a contract"))
    if _usable(book_spot) and _usable(live_spot):
        move = live_spot - book_spot
        if abs(move) < MIN_MOVE:
            out.append(("min_move",
                        f"the book and the underlying differ by ${move:+.2f}, "
                        f"under the ${MIN_MOVE:.2f} minimum move"))
        elif abs(move) > MAX_MOVE:
            out.append((MOVE_CEILING,
                        f"the book and the underlying differ by ${move:+.2f}, "
                        f"past the ${MAX_MOVE:.2f} ceiling this correction was "
                        f"measured inside: a move that size reprices "
                        f"volatility, and the volatility it repriced to is not "
                        f"in this book"))
    window = _window_reason(now, book_age_s)
    if window is not None:
        out.append(("window", window))
    return out


_NOT_HELD = "it is not in the held book, and only the held book is corrected"
_NO_DELTA = ("the book publishes no usable delta for it, so there is nothing "
             "to correct with")


def _out_of_band(delta: float) -> str:
    """Why a contract's own delta keeps it on the recorded mid.

    Built fresh each time rather than cached, and that is a measurement rather
    than an oversight. The entry path walks the whole book, so this runs about
    3,200 times a walk over only 89 distinct sentences -- an obvious candidate
    for ``lru_cache`` on the rounded delta. Measured on the captured chain
    (4,720 quotes, median of 20, three runs): 7.48/7.90/8.38 ms uncached
    against 7.61/7.66/8.27 ms cached. The cache is inside the run-to-run noise,
    so it buys nothing and it is not kept. What the reasons do cost is
    elsewhere -- the branching and the two extra fields on :class:`Mark` -- and
    that number is recorded on :attr:`Mark.reason`.
    """
    return (f"its delta of {delta:+.2f} is outside the "
            f"{SHIFT_DELTA_MIN:.2f}-{SHIFT_DELTA_MAX:.2f} band this "
            f"correction is measured inside")


def _recorded(mid: float, book_age_s: float, why: str | None) -> Mark:
    """The book's own mid, and the sentence that says why it stands.

    A free function rather than a closure over the loop below, because a
    closure that captures a loop variable is the shape this repository's linter
    refuses on sight -- correct here and one edit away from not being.
    """
    return Mark(value=mid, basis="recorded", effective_age_s=book_age_s,
                recorded=mid, reason=why)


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
    set and never has to guess why one is missing. **Every such mark carries
    the sentence that explains it** in :attr:`Mark.reason`, because "did not
    fire" and "could never fire" were indistinguishable from outside for every
    contract the cycle-level refusal had nothing to say about.

    The one exception to "a guard refuses, so the mark is recorded" is the move
    ceiling standing alone, where an adverse move produces a first-order lower
    bound instead -- see :data:`BOUND_PAST_MAX_MOVE`.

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
    refusals = _refusals(
        book_spot=book_spot, live_spot=live_spot,
        spot_disagreement=spot_disagreement,
        live_spot_age_s=live_spot_age_s, now=now,
        book_age_s=book_age_s)
    refuse = bool(refusals)
    refused_because = refusals[0][1] if refusals else None
    # The move ceiling standing **alone**. Every other guard refuses for a
    # reason a first-order line cannot answer, and the weekend gap that cost
    # $132 a contract was a $5.30 move *and* a 2.73-day book: bounding on the
    # move alone would have reinstated it. See `BOUND_PAST_MAX_MOVE`.
    bounding = (BOUND_PAST_MAX_MOVE and len(refusals) == 1
                and refusals[0][0] == MOVE_CEILING)

    for q in quotes:
        mid = getattr(q, "mid", None)
        if mid is None:
            continue
        occ = q.occ_symbol
        delta = getattr(q, "delta", None)

        # The refusals that cost nothing to take come first, because this walks
        # the whole book on the entry path -- 4,720 quotes -- and a contract
        # nobody holds needs neither a convexity term nor a sentence.
        if only is not None and occ not in only:
            out[occ] = _recorded(mid, book_age_s, _NOT_HELD)
            continue
        if delta is None or not math.isfinite(delta):
            out[occ] = _recorded(mid, book_age_s, _NO_DELTA)
            continue
        if not SHIFT_DELTA_MIN <= abs(delta) <= SHIFT_DELTA_MAX:
            out[occ] = _recorded(mid, book_age_s, _out_of_band(delta))
            continue

        if refuse:
            # Past the ceiling and nothing else wrong: the mark is bounded
            # rather than abandoned, in the adverse direction only, to first
            # order only. `BOUND_PAST_MAX_MOVE` carries the measurement and the
            # three restrictions; this is the arithmetic.
            slide = delta * move
            if not (bounding and slide < 0.0):
                out[occ] = _recorded(mid, book_age_s, refused_because)
                continue
            floor = max(mid + slide, 0.0)
            out[occ] = Mark(value=round(floor, 4), basis="shifted",
                            effective_age_s=live_spot_age_s,
                            shift=round(floor - mid, 4), recorded=mid,
                            slide=round(slide, 4), convexity=None,
                            reason=refused_because, bound=True)
            continue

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
        if convexity is None and abs(move) > LINEAR_MOVE_MAX:
            out[occ] = _recorded(
                mid, book_age_s,
                f"the book publishes no usable gamma for it and the "
                f"${move:+.2f} move is past the ${LINEAR_MOVE_MAX:.2f} ceiling "
                f"a first-order-only correction stays inside")
            continue

        slide = delta * move
        shifted = mid + slide + (convexity or 0.0)
        if shifted <= 0:
            # A correction that prices a contract at or below zero has left the
            # range where this expansion means anything. The recorded mid is
            # wrong but it is at least a price the market printed.
            out[occ] = _recorded(
                mid, book_age_s,
                f"the correction prices it at ${shifted:+.2f}, at or below "
                f"zero, where this expansion stops meaning anything")
            continue
        out[occ] = Mark(value=round(shifted, 4), basis="shifted",
                        effective_age_s=live_spot_age_s,
                        shift=round(shifted - mid, 4), recorded=mid,
                        slide=round(slide, 4),
                        convexity=(None if convexity is None
                                   else round(convexity, 4)))
    return out


def _grouped(rows: list[tuple[str, str | None]]) -> str:
    """``occ, occ: why`` groups, one per distinct sentence.

    Grouped rather than listed per contract because on a cycle-level refusal
    every held contract carries the *same* sentence, and a line that repeats a
    forty-word refusal once per position is a line that gets skimmed.
    """
    groups: dict[str, list[str]] = {}
    for occ, why in rows:
        groups.setdefault(why or "no reason recorded", []).append(occ)
    return "; ".join(f"{', '.join(sorted(occs))}: {why}"
                     for why, occs in sorted(groups.items(),
                                             key=lambda kv: sorted(kv[1])[0]))


def uncorrected_note(marks: dict[str, Mark], held) -> str | None:
    """What the held book is priced on, in words, or ``None``.

    The per-contract sibling of :func:`refusal_reason`, and it exists for the
    same measured reason. ``refusal_reason`` answers for the cycle and carries
    no delta term, so on a book where no held contract can reach
    :data:`SHIFT_DELTA_MIN` it returns ``None``: the loop's "marks not corrected
    this cycle" line never printed, and ``/api/freshness`` published
    ``correction_refused_because: null`` beside ``shifted_count: 0`` and
    ``acting_on: "recorded"``. An operator reading that panel was told the
    correction was available and that nothing had refused it, on a book where it
    was structurally unreachable -- for the whole of the era when the $250 cap
    could not buy a contract at ``|delta|`` 0.30.

    **Four groups, because the first version had two and over-reported the
    book with both of them.** Review found it counting a held contract that had
    no mark at all as corrected -- ``occ in marks`` was a condition of being
    *blind*, so absence fell into the corrected numerator -- and returning
    ``None`` on a whole book of bounded marks, because a bound carries
    ``basis="shifted"`` and the filter asked only whether a mark was modelled.
    Both are the same error as the one this function was written to remove: a
    report that flatters a book the exit rules are about to act on.

    So a held contract is on the **measured correction**, on a one-sided
    **bound** (:data:`BOUND_PAST_MAX_MOVE` -- modelled, but never the number
    the 84.1% was scored on), on a **recorded** mid -- this book's or, through
    the loop's fallback, an earlier one's -- or it has **no mark at all**. Only
    the first is silent.

    ``None`` when every held contract is on the measured correction, because a
    note that prints on a healthy cycle is a note nobody reads on a bad one.

    One computer of the answer, so the log line and anything that reports it
    cannot drift apart -- exactly the property ``refusal_reason`` was written to
    give the cycle-level refusal.
    """
    held = [occ for occ in held]
    if not held:
        return None
    corrected: list[str] = []
    bounded: list[tuple[str, str | None]] = []
    recorded: list[tuple[str, str | None]] = []
    unpriced: list[str] = []
    for occ in held:
        m = marks.get(occ)
        if m is None:
            unpriced.append(occ)
        elif not m.is_modelled:
            recorded.append((occ, m.reason))
        elif m.bound:
            bounded.append((occ, m.reason))
        else:
            corrected.append(occ)
    if len(corrected) == len(held):
        return None

    parts = [f"{len(corrected)} of {len(held)} held contracts are priced on "
             f"the measured correction"]
    if bounded:
        parts.append(f"{len(bounded)} on a one-sided lower bound rather than "
                     f"the correction -- {_grouped(bounded)}")
    if recorded:
        # "a recorded mid", not "the book's own": the loop's fallback prices a
        # held contract the chosen snapshot does not quote from an *earlier*
        # snapshot, and that mark is recorded too. Which book it came from is
        # in the contract's own sentence.
        parts.append(f"{len(recorded)} on a recorded mid -- "
                     f"{_grouped(recorded)}")
    if unpriced:
        parts.append(f"{len(unpriced)} with no mark at all this cycle -- "
                     f"{', '.join(sorted(unpriced))}")
    return "; ".join(parts)
