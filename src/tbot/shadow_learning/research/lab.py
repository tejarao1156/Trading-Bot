"""The Strategy Lab: several books, one market, one set of rules for judging them.

The bot decides one way. That is a sample of one, and a two-week run produces
perhaps thirty outcomes from it — which is exactly the sample floor, from a
single configuration, with nothing to compare it against. The readiness gate can
then only say "not yet", and it will still be saying it a month later, because
nothing in the run distinguishes *this* configuration failing from *any*
configuration failing.

So the lab runs the same instant of market data through several books at once.
Each has its own capital, its own economics and its own portfolio, and every one
is graded by the same `assess_readiness`. What differs between them is the
strategy; what does not differ is the data, the exit engine, the risk rules or
the standard of proof.

**The pipeline, and it is the PRD's:**

    one chain fetch -> one shared MarketView -> fanned out to every book
      -> per-book signal -> per-book Portfolio -> the shared should_exit
      -> append-only event log -> leaderboard + readiness

Three things about that shape are deliberate.

*One fetch, one view.* The gamma flip reprices the book at 25 spot levels for
each of four expiry floors and the volatility surface walks every quotable
contract; doing that per book multiplies the expensive half of the cycle by the
number of books. Worse, books reading separately-computed views are not running
the same experiment. `MarketView` is built once and shared frozen.

*One exit engine.* `should_exit` is shared and each book supplies its own
`ExitRules`. A book with its own exit code would be testing its exit code. It is
shared down to its arguments: the lab passes `sellable_mark` exactly as
`engine.py` does, because for a while it did not, and `should_exit` then took
its documented fallback and stopped every lab book on the **mid** while the desk
stopped on the bid -- half a spread later, on the one comparison the funding
decision rests on. `test_the_lab_and_the_desk_close_on_the_same_predicate` reads
both call sites rather than trusting this paragraph.

*One ladder.* `run_cycle` takes the capability level and refuses **entries**
below L3, exactly as the desk does, while exits run at every level for the
reason exits always do. The level is written on each entry and carried on
`LabTrade`, so a fortnight collected while a critical feed was dead can be
subtracted from a verdict instead of being read as a market.

*Append-only rows.* See `lab_journal`; rewriting a whole JSON file each cycle is
quadratic in a run measured in thousands of rows.

**Twenty-four books: twelve that wait for a market state and twelve that wait
for a clock.** The first twelve are `SIGNAL_BOOKS` and are described below. The
second twelve are `SCHEDULED_BOOKS`, and they exist because the first twelve
were correctly, structurally silent: the live desk opened one position a day for
four consecutive sessions, `Regime.direction` is strict by design and must stay
so, news clusters are single-source, and the only strategy in this repository
with any record at all is the Opening Drive -- which fires on a clock. A
scheduled book produces an observation every session instead of every few weeks,
and it is a falsifiable claim rather than a shortcut: "buy a 0.30-delta call at
09:46 and hold it an hour" is either worth its own round trip or it is not.

Nothing about *execution* is loosened for them. What is loosened is what gates
entry, which is the line `lab_gates.NEVER_LOOSENED` draws and a test reads. The
price of the change is stated on every row they produce: `BookSpec.trigger`, a
``trigger`` field on the journal and on `LabTrade`, and a reading carried by
``"clock"`` -- so a clock entry can never later be quoted as a rule that
predicted something. See `lab_schedule` for the once-a-session rule and
`MAX_SCHEDULED_PER_INSTANT` for what is and is not claimed about independence.

**Three economics and nine strategies.** The three below vary
tenor, cost cap, hold and target together and all run the desk's own direction.
The other nine hold `C_middle`'s economics fixed and vary the *rule* that
supplies the direction, in mirror pairs -- see `BOOKS` and
`shadow_learning/research/lab_signals.py`. Splitting it that way is what lets the leaderboard
say which half moved a number: a book that varied both would be two experiments
at once.

**Why these three economics.** Measured on the live Cboe chain, 2026-09-08,
spot $356.55 against 21-day realised volatility of 48.8%, which puts a one-sigma
hourly move at $4.30:

| Book | Tenor | Cap | Candidates | Median cost | Hold | Decay over it | Target needs |
|---|---|---|---|---|---|---|---|
| A short | 1-7d | $400 | 38 | $166 | 2.0h | 6.3% | 0.87 sigma |
| C middle | 8-21d | $700 | 45 | $310 | 3.5h | 4.4% | 0.79 sigma |
| B long | 22-45d | $1,000 | 55 | $418 | 4.0h | 2.5% | 0.77 sigma |

Book A is the control: it is the live bot's economics, a two-hour hold against a
symmetric 50% target and stop. The other two exist because of the row that made
the per-contract cap worth raising in the first place — decay runs 11.6% of
premium a day at 1-7 days and 2.3% at 22-45, a factor of five, while the
round-trip spread only moves from $9 to $15. Time, not the spread, is what this
book pays for, and the two-hour hold was derived for the fastest-decaying corner
of it.

The targets are not chosen to be equal; they are chosen so the *difficulty* is
comparable. A +50% target on a 25-day contract needs 2.04 sigma inside two
hours, against 0.87 on a 2-day one — the same rule meaning two completely
different bets. Lengthening the hold and lowering the target brings all three to
between 0.77 and 0.87 sigma, so what the leaderboard compares is which tenor
delivers a reachable target, not which book was set an impossible one. The hold
is bounded from the other side too: it has to be short enough that the clock
can fire before the bell, which is what put book B at four hours rather than
six. Both
targets stay symmetric with their stops, so break-even stays a fair coin at 50%
rather than drifting to the 64-87% the earlier asymmetric geometry required.

**Every book counts toward N.** Each distinct configuration is registered in
`TrialRegistry`, and the readiness gate widens its interval by the count. A lab
that tries twelve strategies and reports the best without saying it tried twelve
is the overfitting this repository has already documented: at ten trials the
expected best in-sample Sharpe from pure noise is 7.90.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import logging
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import ClassVar

from tbot.broker.base import Fill
from tbot.broker.simulator import SimulatedBroker
from tbot.compute.decision import ContractSignal, apply_volatility, rank_contracts
from tbot.compute.gex import GammaRegime
from tbot.compute.marketview import MarketView
from tbot.compute.repricer import reprice
from tbot.market_calendar import ET
from tbot.ops.health import Level
from tbot.research.metrics import MIN_SAMPLE, Metrics, TradeResult, compute_metrics
from tbot.research.readiness import Readiness, assess_readiness
from tbot.research.strategy import (
    Category,
    Evaluation,
    Horizon,
    StrategySpec,
    Verdict,
    diversity_check,
)
from tbot.research.strategy import eliminate as eliminate_weak
from tbot.research.strategy import rank as rank_survivors
from tbot.research.trials import TrialRegistry
from tbot.risk.exits import (
    ExitReason,
    ExitRules,
    SpotTrail,
    exit_limit,
    sellable_mark,
    should_exit,
    too_late_to_open,
    trading_hours_between,
)
from tbot.risk.order import AccountState, Leg, OrderIntent, Side
from tbot.risk.portfolio import Portfolio
from tbot.risk.rules import RuleContext, evaluate
from tbot.shadow_learning.research.lab_gates import EXPLORE, LIVE, SCHEDULED, LabGates, gates_for
from tbot.shadow_learning.research.lab_heartbeat import (
    BUCKET_SECONDS,
    BookBeat,
    Heartbeat,
    bucket_key,
    cycles_recorded,
    summarise,
)
from tbot.shadow_learning.research.lab_heartbeat import sentence as hb_sentence
from tbot.shadow_learning.research.lab_journal import LabJournal
from tbot.shadow_learning.research.lab_schedule import ScheduledEntry
from tbot.shadow_learning.research.lab_signals import reading_for

log = logging.getLogger(__name__)

__all__ = [
    "BOOKS",
    "MAX_SCHEDULED_PER_INSTANT",
    "SCHEDULED_BOOKS",
    "SIGNAL_BOOKS",
    "BookSpec",
    "BookStanding",
    "LabBook",
    "LabTrade",
    "StrategyLab",
    "reachability",
]

LAB_GATES = EXPLORE.name
"""Which gate profile every book in `BOOKS` runs on, named once.

A constant rather than a literal repeated twelve times, so switching the roster
back to the live bar is one edit and a grep finds every book it moves. It is
still written out on each book -- see `BookSpec.gates` -- because the profile is
part of the configuration's identity and a book that inherited it silently could
change experiment without changing its trial key.
"""

BOOK_CAPITAL = 5_000.0
"""Capital each book is given, and it is the same for every book on purpose.

It has to clear R2 before anything else: no position may exceed 25% of equity,
so a book holding a $400 contract needs $1,600 of equity and one holding an
$800 contract needs $3,200. At $1,000 of capital the 25% ceiling is $250 and a
$400 contract is refused before it is ever scored — the book would look
disciplined and would in fact be prevented.

$5,000 puts the ceiling at $1,250, which clears the most expensive book's
$1,000 per-contract cap with room, so R2 binds on none of them, and that is
what makes the control a control: the books differ in their tenor and holding
rules or in their direction rule, and in nothing else that could explain a
difference in outcome.

**It is NOT the live account's figure, and this docstring used to say it was.**
The float is $500 (`config.py:74`, and the live `config_cache.json` confirms
it in force), so the desk's own per-contract ceiling is
`min(max_cost_per_contract, capital x max_position_fraction)` =
min($250, $250) = **$250**. The lab's own table above gives median candidate
costs of $166 for A_short, $310 for C_middle and $418 for B_long: two of the
three economics trade contracts the desk cannot buy at all, and all twelve
scheduled books run a $1,000 cap.

Setting this figure from the float instead would be the wrong correction --
every book's ceiling would collapse to the same $250 and the tenor axis would
be measuring R2 rather than tenor, which is exactly the contamination the
paragraph above exists to prevent. The honest fix is to keep the books funded
and to say on the row when a book's economics are outside what the desk could
execute: see `BookStanding.executable_by_the_desk`, which makes a book the
float could not fund NOT READY and names the ceiling in the failure. A
validated strategy the account cannot execute is not a validated strategy.

The same gap reaches the drawdown limit, and it is stated rather than fixed
here: a book is judged against 30% of its own $5,000, which is $1,500 -- three
times the entire live float. A book that draws down $1,400 on the way to a
clean record passes that condition at 28% while describing a path that would
have wiped the real account out nearly three times. `executable_by_the_desk`
refuses that book for its contract size; nothing here claims its drawdown path
was survivable on $500.

**And the verdict now says all of that out loud.** Keeping the books funded was
the right call and leaving the consequence in this docstring was not: the figure
that matters is handed to the risk engine by `BookSpec.config`, and
`lab_gates.NEVER_LOOSENED` names ``capital`` untouchable while watching only the
gate profile, which never touches it. `LabBook.readiness` reads
``spec.config(live_config)`` -- the dict `evaluate` is actually given -- and
names every figure of the four that is above the desk's own, with the ratio and
with the $1,500 drawdown limit spelled out. A book may be richer than the desk.
It may not be richer than the desk *silently*.
"""


_SIGNAL_RULES: dict[str, tuple[Category, str]] = {
    "conviction": (
        Category.MULTI_FACTOR,
        "the desk's own reading -- news resolved to a direction, else the "
        "structural read, else the chart -- combined with the chart path by "
        "the desk's rule, taking whichever path scores higher, but under the "
        "lab's own chart cap: uncapped while learning mode is on, where the "
        "desk caps the chart below its bar with money at risk, so this book "
        "can act on chart-only cycles the desk refuses"),
    "momentum": (
        Category.MOMENTUM,
        "the chart's own direction with momentum and extension agreeing: "
        "rising and overbought, or falling and oversold"),
    "mean_reversion": (
        Category.MEAN_REVERSION,
        "RSI at or below 30 reading up and RSI at or above 70 reading down, "
        "scored by how far into the extreme it sits"),
    "macd_cross": (
        Category.TREND,
        "a MACD histogram that has just changed sign, taken in the direction "
        "of the cross and scored by the size of the turn"),
    "negative_gamma": (
        Category.GAMMA,
        "the same chart direction, taken only while spot is below the "
        "zero-gamma flip and dealer hedging runs with the move"),
    "clock": (
        Category.SCHEDULE,
        "the clock alone: the side is declared by the book and the entry is "
        "taken at a fixed time of session, so no market state selected it"),
    "rsi_macd_loose": (
        Category.TREND,
        "RSI at or below 35 or at or above 65 with a fresh MACD histogram "
        "cross agreeing in direction -- the live macd_rsi rule's own logic, "
        "loosened from its 30/70 band, and without its ADX-flatness filter "
        "(Regime carries no ADX value)"),
    "momentum_wall_avoid": (
        Category.GAMMA,
        "D_momentum's own chart direction, refused whenever spot sits inside "
        "the gamma flip's own measured uncertainty band -- using the gamma "
        "level to avoid a wall rather than to call a direction"),
}
"""Each signal's Arena category and the sentence that describes what it reads.

Beside `lab_signals.SIGNALS` rather than inside it because these are the words a
result is read against, and `SIGNALS` holds the code the result came from. Both
are keyed by the same name, and `test_every_book_names_a_signal_that_exists`
already refuses a book naming one that is absent.
"""


def desk_ceiling(config: dict) -> float:
    """The most the live desk could ever pay for one contract, in dollars.

    Two caps, and the binding one is whichever is lower: `max_cost_per_contract`
    outright, and R2's `equity x max_position_fraction`. On the live float that
    is min($250, $500 x 0.50) = $250.

    Read from the config the engine is actually deciding with rather than from
    a literal, because that is the number that moved: the account was $5,000
    when the books were sized and has been $500 since 2026-09-14. A book whose
    per-contract cap is above this can post a clean record on contracts the
    desk cannot buy, and the leaderboard gave no sign -- the cap is in the
    book's spec, not in its verdict.
    """
    return min(float(config["max_cost_per_contract"]),
               float(config["capital"]) * float(config["max_position_fraction"]))


def _capability(level: object) -> str:
    """The ladder level as this module records it: ``"L4"``..``"L0"``, or ``""``.

    The enum, its value and its name are all accepted, because which of the
    three the application has in hand at the call site is not this module's
    business and a lab that only understood one of them would silently record
    ``""`` for the other two -- an unknown level, which is excluded from every
    verdict. Anything unrecognised is ``""`` on purpose: unknown is not the
    favourable value, and the *shape* of a caller's argument must never be able
    to turn a degraded session into a healthy record.
    """
    raw = getattr(level, "value", level)
    text = str(raw or "").strip().upper()
    for name in ("L4", "L3", "L2", "L1", "L0"):
        if text == name or text.startswith(f"{name}_"):
            return name
    return ""


def _may_open(level: str) -> bool:
    """Whether a book may take a NEW position at this level.

    Read off `health.Level` rather than restated, so the lab cannot drift from
    the ladder the desk obeys -- the two disagreeing about what L2 permits is
    exactly the parallel predicate this repository has paid for elsewhere.

    An unrecognised or absent level returns ``True``, which is the behaviour
    that stood before this gate existed: refusing every entry because the caller
    said nothing would replace a silent wrong answer with a silent stoppage, and
    the trade is stamped ``""`` and excluded from the verdict either way.
    """
    try:
        return Level(level).may_open
    except ValueError:
        return True


def _budget_for(cap: float, concurrent: int = 3,
                desk_budget: float | None = None) -> float:
    """The daily deployment budget R16 reads, derived rather than typed.

    R16 rejects an order that would take the deployed total past this, so a
    budget below the per-contract cap means no trade at the cap can ever be
    placed — the inconsistency `config.py` already carries a warning about,
    where the bot looks disciplined and is actually blocked. One contract at the
    cap per concurrent slot, which is the arithmetic the sentence "three
    contracts at the cap matches `max_concurrent_positions`" always intended and
    did not implement: it was a literal 3.0, so a book on the LIVE profile --
    whose concurrency is the desk's **1** -- was handed three times the budget
    its own slots could ever deploy.

    That mattered in exactly one place and it is the place that decides money. A
    book whose economics are the desk's own is the only kind that can reach
    READY, and until this it could not: its budget was $750 against the live
    $450 and the verdict refused it for an over-funding that was an artefact of
    this function rather than a property of the book. At three slots the value
    is unchanged, which is every book on today's roster.
    **Capped at the desk's own budget when one is supplied**, and the same
    artefact is why. Concurrency went 1 -> 5 on 2026-09-17, so this derived
    $250 x 5 = $1,250 against a live `daily_trading_budget` of $900, and the
    readiness verdict refused a book built on the desk's own economics for
    "handing the risk engine economics the live desk does not have". That is the
    $750-against-$450 failure in the paragraph above, recurring at new numbers
    the moment the slot count moved.

    A slot count is permission to hold several positions at once; it is not
    permission to deploy more premium in a day than the desk may. The desk caps
    the day at $900 because `daily_trading_budget * max_spread_fraction` has to
    stay under R7's friction budget, and that arithmetic does not move because
    the lab opened more slots.
    """
    derived = float(max(1, concurrent)) * cap
    if desk_budget is None:
        return derived
    # The per-contract cap is a FLOOR on the result, and it outranks the desk
    # ceiling. A budget below the cap means no trade at the cap can ever be
    # placed -- the inconsistency the paragraph above exists to prevent -- and
    # capping at the desk's $900 reintroduced it immediately for any book whose
    # own cap is larger. A book richer than the desk is refused by the readiness
    # verdict, which is the right place for that judgement; it is not made
    # un-runnable here by a budget it cannot spend.
    return max(float(cap), min(derived, float(desk_budget)))


@dataclass(frozen=True, slots=True)
class BookSpec:
    """One fully specified configuration. Declarative only.

    It holds rules and economics and has nowhere to put a result, which is the
    Arena guide's own most important rule enforced structurally: the model
    writes rules, the engine computes results, and the two must not blur.
    """

    book_id: str
    name: str
    dte_min: int
    dte_max: int
    max_cost_per_contract: float
    max_hold_hours: float
    target_fraction: float
    hypothesis: str
    origin: str = "hand"
    """``"hand"`` for the 24 books this module declares directly, ``"model"``
    for one that reached the registry through
    ``tbot.shadow_learning.learning.model_proposed_books.validate_proposal`` (audit
    2026-11-07 section 3.8). A description, like ``hypothesis`` and ``name``
    -- not in ``_IDENTITY`` -- because a model-proposed book that keeps the
    same rules is the same experiment whichever way it was authored; only
    *which rules* is part of the key. CLAUDE.md section 3 singles out
    model-authored books for extra scrutiny, and until this field existed a
    reader of the leaderboard could not tell a model-proposed book from a
    hand-authored one without cross-referencing book IDs against a separate,
    unexposed dump.
    """
    capital: float = BOOK_CAPITAL
    gates: str = "live"
    """Which entry-gate profile this book runs on, by name. See `lab_gates`.

    ``"live"`` is the default so that an omitted value means "the desk's own
    bar", and a book exploring on a looser one has to say so in its own
    declaration. That is not decoration: ``gates`` is in `_IDENTITY`, so the
    profile is part of the configuration's key, the registry counts a book on a
    looser bar as the different configuration it is, and the readiness gate
    widens every interval for it.

    Nothing in a profile can reach the live desk. `lab_gates.NEVER_LOOSENED`
    names the keys a profile may not contain -- the fill model, the fee
    schedule, R6, the desk's own threshold and cap, and the sample floor -- and
    a test reads that set rather than trusting this sentence.
    """

    act_threshold: float | None = None
    """This book's own bar, or ``None`` to take the gate profile's.

    ``None`` rather than a number, so that the bar and the profile cannot
    disagree. It used to be 0.55, which was **above the live desk's own 0.44**:
    the side desk that risks invented money against its own simulator was
    stricter than the desk that can reach a venue. Measured on the live Cboe
    chain of 2026-09-14 15:07 ET, no reading any lab signal can emit reached it
    -- the strongest, 0.90, scored 0.579 after `score_contract` closes its
    product with a 0.616 data factor, and a 0.55 bar admitted nothing at any
    strength. See `lab_gates` for the table.
    """

    signal: str = "conviction"
    """Which direction generator this book expresses, by name.

    Until this existed every book took its direction from the desk's own
    conviction model, so the lab's three books answered "which contract should
    this thesis buy" and could not answer "is this thesis worth anything" --
    there was only ever one thesis in the room. Nine of the twelve books now
    exist to answer the second question. See `shadow_learning/research/lab_signals.py` for the
    rules and for what each one measured before it was written down.
    """

    invert: bool = False
    """Express the opposite side at the same confidence, through the same gate.

    The direct test of "if it reliably loses, do the opposite". A mirror trades
    on exactly the cycles its parent trades, in the other direction, so the two
    differ on one variable.

    It is not free money and the arithmetic says so: both sides pay the spread
    and both pay theta, and a round trip on this chain costs about 2.8% of
    premium. The mirror of a book losing 2% is a book losing about 0.8%, not a
    book making 2%. Inversion pays only where the parent's loss exceeds the
    friction that produced it, which is what the readiness gate measures.
    """

    dte_aware: bool = False
    """Whether contract *selection* is reordered by how reachable the target is.

    Selection only. The factor never touches the confidence, so it cannot change
    whether the book trades, only which contract it picks. That keeps the trade
    counts comparable: a book that traded less often because of an extra
    multiplier would look different from the control for a reason that is not
    its tenor, and the leaderboard would be reading the multiplier.
    """

    schedule: ScheduledEntry | None = None
    """A clock trigger, or ``None`` for a book whose entry is a market state.

    When this is set the book is **clock-triggered**: the schedule decides
    whether it enters, the declared side decides which way, and no rule is
    consulted for either. Everything downstream of that decision is unchanged --
    the same funnel, the same risk engine, the same pessimistic simulator.

    Setting it is not free and the constraints are structural rather than
    conventional. ``signal`` must be ``"clock"`` and nothing else, because a
    scheduled book that also named a rule would be two triggers with no record
    of which one fired; ``invert`` must be False, because a schedule declares a
    side outright and inverting a declaration is just the other declaration
    written twice. Both are enforced in ``__post_init__``.

    See `lab_schedule` for why these books exist, and for the once-a-session
    rule that keeps a book's own observations from being one session's tape
    sampled repeatedly.
    """

    delta_min: float | None = None
    delta_max: float | None = None
    """This book's own delta band, or ``None`` to take the gate profile's.

    The moneyness axis. A 0.15-delta contract and a 0.55-delta one are not the
    same trade in any sense that matters -- the first is mostly extrinsic and
    needs a large move, the second tracks the underlying and costs several times
    as much -- and until now nothing in the lab could vary it, because the band
    arrived from the gate profile and the profile is shared.

    **It may only narrow the profile's band, never widen it**, and
    ``__post_init__`` raises rather than clamping. Widening would be a book
    quietly running on gates its profile does not describe, and clamping would
    run a different experiment under the declared name -- the failure
    `lab_schedule.ScheduledEntry.window` refuses in the other direction.
    """

    def __post_init__(self) -> None:
        """Refuse a configuration that could not be read back from its record.

        Every check here is about a book whose *description* and whose
        *behaviour* could come apart. A component that is built and never called
        is not a feature; a book that is declared one way and runs another is
        worse, because it produces evidence under the wrong name.
        """
        if (self.schedule is not None) != (self.signal == "clock"):
            raise ValueError(
                f"{self.book_id}: a schedule and the 'clock' signal go together "
                f"or neither does -- got schedule={self.schedule!r}, "
                f"signal={self.signal!r}")
        if self.schedule is not None and self.invert:
            raise ValueError(
                f"{self.book_id}: a scheduled book declares its side outright, "
                f"so inverting it is the other declaration written twice")
        g = self.gate_profile
        if self.delta_min is not None and self.delta_min < g.single_leg_delta_min:
            raise ValueError(
                f"{self.book_id}: delta floor {self.delta_min} is below the "
                f"'{g.name}' profile's {g.single_leg_delta_min}; a book may "
                f"narrow its band, never widen it")
        if self.delta_max is not None and self.delta_max > g.single_leg_delta_max:
            raise ValueError(
                f"{self.book_id}: delta ceiling {self.delta_max} is above the "
                f"'{g.name}' profile's {g.single_leg_delta_max}; a book may "
                f"narrow its band, never widen it")
        if (self.delta_min is not None and self.delta_max is not None
                and self.delta_min >= self.delta_max):
            raise ValueError(f"{self.book_id}: delta band is inverted")

    @property
    def trigger(self) -> str:
        """``"clock"`` or ``"signal"`` -- what decided that this book entered.

        The one word that has to travel with every result this book produces.
        A clock-triggered trade and a signal-triggered one at the same
        confidence are different evidence in exactly the way a trade at 0.30 and
        a trade at 0.44 are, and `LabTrade.act_threshold` already exists because
        of the second. This is the first, and it is stronger: a scheduled entry
        makes **no claim at all** about direction, so a record that did not say
        so could be read as a rule that predicted something.
        """
        return "clock" if self.schedule is not None else "signal"

    @property
    def effective_delta_min(self) -> float:
        return (self.delta_min if self.delta_min is not None
                else self.gate_profile.single_leg_delta_min)

    @property
    def effective_delta_max(self) -> float:
        return (self.delta_max if self.delta_max is not None
                else self.gate_profile.single_leg_delta_max)

    @property
    def gate_profile(self) -> LabGates:
        """The named profile, resolved. Raises on a name that does not exist."""
        return gates_for(self.gates)

    @property
    def bar(self) -> float:
        """The act threshold actually applied, from this book or its profile.

        One computer of the number, read everywhere it is needed, for the reason
        `apply_volatility`'s own docstring gives: ``rank_contracts`` and
        ``apply_volatility`` were once called at two different thresholds and a
        signal was scored "buy", re-weighted, and silently turned back to
        "hold" -- by exactly the range the run existed to explore.
        """
        if self.act_threshold is not None:
            return float(self.act_threshold)
        return self.gate_profile.act_threshold

    @property
    def is_exploring(self) -> bool:
        """Whether this book's bar is below the live desk's own.

        The fact that has to travel into the verdict. A book that only looked
        good because its bar was lower must not be readable as one that cleared
        the desk's.
        """
        return self.bar < LIVE.act_threshold or self.gates != LIVE.name

    @property
    def stop_fraction(self) -> float:
        """Symmetric with the target, always.

        With a 50% stop against a 50% target the break-even win rate is 50%, a
        fair coin. The measured alternative was the earlier geometry — a target
        of ten times friction against a stop of half the premium — whose
        break-even ran 64% to 87%, median 76%: the bot had to be right three
        times in four merely to stand still.
        """
        return self.target_fraction

    def exit_rules(self) -> ExitRules:
        return ExitRules(
            target_fraction=self.target_fraction,
            stop_fraction=self.stop_fraction,
            max_hold_hours=self.max_hold_hours,
        )

    def config(self, base: dict) -> dict:
        """The risk engine's config, with this book's economics and gates overlaid.

        The *rules* are the live ones — R2 through R18, unchanged — and so is
        everything that models a fill or charges for one. What this book sets
        are the thresholds those rules read: its capital and caps, and the entry
        gates its profile names.

        Two of those matter more than the rest and neither is about the lab's
        strategy. ``max_concurrent_positions`` is 1 on the live desk because a
        $500 float cannot fund a second position; inherited here it capped a
        book at two observations a session. ``daily_friction_budget_fraction``
        is then the rule that fires on precisely the day the first change was
        meant to produce. `lab_gates` carries the arithmetic for both.
        """
        cfg = self.gate_profile.config(
            {
                **base,
                "capital": self.capital,
                "max_cost_per_contract": self.max_cost_per_contract,
                "daily_trading_budget": _budget_for(
                    self.max_cost_per_contract,
                    self.gate_profile.max_concurrent_positions,
                    # Only the LIVE profile is held to the desk's own daily
                    # budget. That profile exists to BE the desk, so a budget it
                    # derives above the desk's is an artefact; every other
                    # profile is deliberately running economics the desk does
                    # not have, and the readiness verdict is where that is
                    # judged -- capping them here would quietly make a rich book
                    # un-runnable instead of refusing it out loud.
                    desk_budget=(base.get("daily_trading_budget")
                                 if self.gate_profile.name == "live" else None)),
            },
            target_fraction=self.target_fraction,
        )
        # Overlaid after the profile, so a book's own band narrows what the
        # profile admits rather than the other way round. Written into the
        # config rather than only passed to `affordable` because R4 reads these
        # keys too: a funnel and a risk rule disagreeing about the delta band is
        # the desync this repository has already paid for, where the proposer's
        # liquidity test disagreed with R3's and it proposed a rejected contract
        # on every tick.
        cfg["single_leg_delta_min"] = self.effective_delta_min
        cfg["single_leg_delta_max"] = self.effective_delta_max
        # QUICK-PROFIT (2026-10-05). R6's third term is the live ladder's quick-profit tier, and
        # only the live ladder takes it: a book exits on its own `exit_rules()`, which carry no
        # tier. Judging a book against a $12 aim it will never have would refuse every contract
        # with more than $3.00 of friction -- and the lab's contracts are $300-$900 premiums with
        # one-tick ($5) spreads -- so the whole lab would stop opening. Off here; the multiple
        # still tracks the desk's (see `lab_gates`).
        cfg["quick_profit_enabled"] = False
        return cfg

    # The parameters that define the experiment. Anything not here -- the name,
    # the hypothesis, whatever a later release adds to describe a book -- is a
    # description of the configuration rather than part of it.
    #
    # ``gates`` is here because a book run at a looser bar is a different
    # configuration, whatever else it shares with its old self. Leaving it out
    # would let the roster move to an explore profile under the keys the live
    # profile was registered with -- the search would have widened and N would
    # not have moved, which is the error `trial_key` already records in the
    # other direction.
    #
    # ``schedule``, ``delta_min`` and ``delta_max`` are here for the same
    # reason. A book moved from 09:46 to 14:30, or from a 0.30-delta band to a
    # 0.60-delta one, is a different bet with the same name, and two of the
    # roster's five axes are exactly those two fields. Leaving either out would
    # let the whole scheduled family register as one configuration, and N is
    # what the readiness gate widens every interval by.
    _IDENTITY = ("dte_min", "dte_max", "max_cost_per_contract", "max_hold_hours",
                 "target_fraction", "capital", "gates", "act_threshold",
                 "signal", "invert", "dte_aware", "schedule", "delta_min",
                 "delta_max")

    # LAB-CORE-13. Pinned literals, not `BookSpec.__dataclass_fields__[name]
    # .default`: a dataclass field's default is read fresh from the *current*
    # module every time it is asked, so comparing a book's value against it
    # moves whenever the constant behind it does. `capital`'s default is
    # `BOOK_CAPITAL`, and a book that leaves `capital` unset inherits whatever
    # that constant currently says -- so raising it edits every such book's
    # economics while its `trial_key()` string, which omits a field equal to
    # "the" default, stays byte-identical. That is the opposite of what the
    # docstring below promises: "raising a cap can never ride in under an old
    # book's name." A field's *true* identity default is the value the roster
    # was built to mean by "the default", frozen here independently of
    # whatever the constant currently reads -- so a future change to it is
    # exactly the new configuration it is, and shows up in every affected
    # book's key rather than nowhere. Changing one of these values is a
    # deliberate registry decision, not a side effect of editing a constant
    # three functions away.
    _IDENTITY_PINNED_DEFAULTS: ClassVar[dict[str, object]] = {
        "capital": 5_000.0,
        "gates": "live",
        "act_threshold": None,
        "signal": "conviction",
        "invert": False,
        "dte_aware": False,
        "schedule": None,
        "delta_min": None,
        "delta_max": None,
    }

    def trial_key(self) -> str:
        """The natural key this configuration is counted under in the registry.

        Not a hash of the record, because that counts a schema change as a
        search. Measured on the live registry, 2026-09-09: 45 rows for 42
        configurations, because `signal` and `invert` were added to `trial()`
        and the three books that already existed re-registered under a new
        hash. Neither field changed what those books did -- both spell out the
        behaviour they already had -- so N moved for a search nobody ran, and
        the readiness gate widened every book's interval for it.

        A parameter sitting at its declared default is therefore left out of the
        key: it did not change the experiment, so it cannot change its identity.
        A parameter that is actually set is included, so a changed hold, cap or
        signal counts as the new configuration it is. The required economics
        have no default (`_IDENTITY_PINNED_DEFAULTS` has no entry for them) and
        are always present, which is why raising a cap can never ride in under
        an old book's name -- see `_IDENTITY_PINNED_DEFAULTS` for why the same
        is now also true of `capital` and the rest of the fields that do have a
        default.
        """
        parts = []
        for name in self._IDENTITY:
            value = getattr(self, name)
            if name in self._IDENTITY_PINNED_DEFAULTS:
                if value == self._IDENTITY_PINNED_DEFAULTS[name]:
                    continue
            elif value == BookSpec.__dataclass_fields__[name].default:
                continue
            parts.append(f"{name}={value}")
        return f"strategy_lab:{self.book_id}:" + ",".join(parts)

    def trial(self) -> dict:
        """What gets registered as one configuration in the trial registry.

        The description that travels with `trial_key`. It may gain fields; the
        key may not gain them silently, which is the whole distinction.
        """
        return {
            "component": "strategy_lab",
            "book": self.book_id,
            "dte": [self.dte_min, self.dte_max],
            "max_cost_per_contract": self.max_cost_per_contract,
            "capital": self.capital,
            "max_hold_hours": self.max_hold_hours,
            "target_fraction": self.target_fraction,
            "gates": self.gates,
            "act_threshold": self.bar,
            "exploring": self.is_exploring,
            "dte_aware": self.dte_aware,
            "signal": self.signal,
            "invert": self.invert,
            "trigger": self.trigger,
            "schedule": (None if self.schedule is None
                         else self.schedule.describe()),
            "delta": [self.effective_delta_min, self.effective_delta_max],
        }

    def strategy_spec(self) -> StrategySpec:
        """The same book, in the Arena guide's specification form.

        Written out rather than summarised so `is_testable` can run the guide's
        checklist over it: a rule that cannot be falsified must not consume
        evaluation budget.

        It describes *this* book. Every book used to return one sentence -- "the
        shared conviction, flow, precedent, chart and data-quality product" --
        which was wrong three ways for eleven of the twelve. The conviction is
        not shared: each book runs the signal it names. The chart is not a
        second path: `_run_entries` passes ``regime=None``, so it never enters
        the product and its factor is a constant 1.0. Precedent is never
        supplied either, so that factor is 1.0 as well. And nothing recorded
        which books take the opposite side, so a rule and its mirror -- two
        books that must never agree -- described themselves identically.

        A specification that does not describe the strategy is worse than no
        specification, because it is what the result gets read against.
        """
        category, rule = _SIGNAL_RULES[self.signal]
        g = self.gate_profile
        if self.schedule is not None:
            # The hold belongs in the entry rule of a scheduled book, and only
            # of a scheduled book. For a rule-driven book the hold is the exit
            # policy applied to a position the rule chose; here the entry time
            # and the hold length *are* the hypothesis -- "buy at 09:46 and
            # hold an hour" is one claim, and three books that differ only in
            # how long they hold would otherwise register three identical entry
            # rules and be unreadable against each other.
            entry = (
                f"{self.schedule.describe()}, then hold it for "
                f"{self.max_hold_hours:.1f} trading hours. No market state is "
                f"read and no threshold is met: the clock is the entire entry "
                f"condition, and the scoring below only orders the contracts "
                f"the funnel already admitted. Within "
                f"{self.dte_min}-{self.dte_max} days to expiry, delta "
                f"{self.effective_delta_min:.2f}-{self.effective_delta_max:.2f} "
                f"and at or under ${self.max_cost_per_contract:.0f}"
            )
        else:
            entry = (
                f"buy one contract -- a call when the rule reads up, a put when "
                f"it reads down -- when {rule}, scaled by this contract's flow "
                f"and by data quality, reaches {self.bar:.2f}, within "
                f"{self.dte_min}-{self.dte_max} days to expiry and at or under "
                f"${self.max_cost_per_contract:.0f}"
            )
        if self.invert:
            entry = ("take the opposite side of the same reading at the same "
                     "confidence, through the same gate: " + entry)
        # Written from the profile rather than typed, because this sentence is
        # what a result gets read against and a hand-written copy of a threshold
        # goes stale silently. It already had: it said "at or under 5% of mid"
        # for every book while R6 held B_long to 2.5%.
        filters = (
            f"R3 liquidity on the {g.name} gate profile: premium at or above "
            f"${g.min_premium:.2f}, open interest at or above "
            f"{g.min_open_interest}, and bid-ask at or under "
            f"{self.target_fraction / 10.0:.2%} of mid -- R6's own ceiling for "
            f"a {self.target_fraction:.0%} target, so the liquidity gate and "
            f"the cost gate state one thing. Delta "
            f"{self.effective_delta_min:.2f}-{self.effective_delta_max:.2f}. "
            f"Scored on the one evidence path the rule above supplies: the "
            f"contract scorer is given no separate chart path and no "
            f"precedent, so both of those factors are 1.0 and the confidence "
            f"is the rule's own."
        )
        if self.schedule is not None:
            filters += (
                " THIS BOOK IS CLOCK-TRIGGERED: it enters once a session in "
                "its own window and is deliberately absent for the rest of the "
                "day, so its threshold is 0.00 because the threshold is not "
                "what admits it. Nothing here selected the direction, and the "
                "record carries trigger='clock' so no reader can take it for a "
                "rule that predicted something. Its money is invented, and the "
                "readiness gate refuses it as an answer about the live desk."
            )
        elif self.is_exploring:
            filters += (
                f" THIS BOOK EXPLORES: it acts at {self.bar:.2f} against the "
                f"live desk's {LIVE.act_threshold:.2f}, holds up to "
                f"{g.max_concurrent_positions} positions against the desk's "
                f"{LIVE.max_concurrent_positions}, and its money is invented. "
                f"Its record is not a record of what the desk would have done, "
                f"and the readiness gate refuses it on that ground."
            )
        if self.dte_aware:
            filters += (
                " Candidates are then reordered by reachability -- how many "
                "sigma of underlying movement the target needs inside the hold "
                "-- which changes which contract is picked and never the "
                "confidence, so it cannot change whether the book trades."
            )
        return StrategySpec(
            strategy_id=self.book_id,
            name=self.name,
            category=category,
            horizon=Horizon.INTRADAY,
            entry_rule=entry,
            exit_rule=(
                f"close at +{self.target_fraction:.0%} of premium, or after "
                f"{self.max_hold_hours:.1f} trading hours, or 20 minutes before "
                f"the close; never held overnight"
            ),
            stop_rule=f"close at -{self.stop_fraction:.0%} of premium",
            take_profit_rule=f"close at +{self.target_fraction:.0%} of premium",
            filters=filters,
            position_sizing=("one contract; size comes from the threshold being "
                             "cleared, not from how far above it the score sits"),
            when_not_to_trade=(
                ("outside this book's own entry window, after it has already "
                 "taken its one entry for the session, " if self.schedule
                 is not None else "")
                + "outside the regular session, inside an earnings blackout, "
                  "on a contract expiring today, or when data accuracy is "
                  "under 60%"),
            hypothesis=self.hypothesis,
            why_edge=self._why_edge(),
            main_risk=self._main_risk(),
            delta_min=self.effective_delta_min,
            delta_max=self.effective_delta_max,
            dte_min=self.dte_min,
            dte_max=self.dte_max,
            params={
                "gates": self.gates, "exploring": self.is_exploring,
                "signal": self.signal, "invert": self.invert,
                "dte_aware": self.dte_aware, "capital": self.capital,
                "max_cost_per_contract": self.max_cost_per_contract,
                "max_hold_hours": self.max_hold_hours,
                "target_fraction": self.target_fraction,
                "act_threshold": self.bar,
            },
        )

    def _why_edge(self) -> str:
        """What could make this particular book pay. Four claims, not one.

        The tenor argument belongs to the books that vary tenor. A strategy book
        holds C_middle's economics fixed and varies the rule, so its claim is
        about the rule; a mirror's claim is arithmetic about friction. One
        sentence covering all three said the wrong thing about eight books.
        """
        if self.schedule is not None:
            return ("nothing about direction, and that is the claim. If the "
                    "underlying's drift over this window is not reliably larger "
                    "than the round trip plus the decay the hold pays, this "
                    "book loses on most sessions and the run says so quickly -- "
                    "which is worth more than a rule that fires once a "
                    "fortnight and cannot be graded for six weeks. What could "
                    "make it pay is a time-of-day effect large enough to "
                    "survive its own friction, and the twelve scheduled books "
                    "differ in exactly the parameters such an effect would live "
                    "in: the minute, the side, the hold, the moneyness and the "
                    "tenor")
        if self.invert:
            return ("both sides pay the same spread and the same decay, so a "
                    "mirror pays only where its parent's loss is larger than "
                    "the round trip that produced it -- 2.8% of premium on this "
                    "chain. That is arithmetic rather than an opinion, and it is "
                    "what the readiness gate measures")
        if self.signal != "conviction":
            return ("the economics are C_middle's, unchanged, so the only thing "
                    "that can move this book's outcome is the direction rule. "
                    "Of 42 indicator rules measured on this symbol's own bars "
                    "exactly one cleared its interval once overlapping windows "
                    "were removed, which is what chance predicts at that count "
                    "-- so each rule is written down here to be graded and "
                    "killed rather than asserted")
        return ("decay runs 11.6% of premium a day at 1-7 days and 2.3% at "
                "22-45 while the round-trip spread only moves $9 to $15, so the "
                "tenor a directional view is expressed in should matter more "
                "than the spread paid for it")

    def _main_risk(self) -> str:
        if self.schedule is not None:
            return ("a clock entry has no view, so it pays the full round trip "
                    "and the whole hold's decay for a move it never predicted; "
                    "the expected outcome of every book here is a small loss "
                    "per session, and the run exists to find out whether any "
                    "minute of the day is an exception. One entry a session "
                    "also means thirty observations take thirty sessions, and "
                    "the twelve books share a tape, so their results are "
                    "correlated and are never pooled")
        if self.signal == "conviction" and not self.invert:
            return ("a longer hold buys a cheaper decay rate and pays for it "
                    "with exposure to a move it cannot exit; at these sample "
                    "sizes neither effect is separable from noise")
        return ("a rule measured on this symbol's own bars did not survive out "
                "of sample, and a mirror does not rescue it: both sides pay the "
                "2.8% round trip, so a pair can lose together. At these sample "
                "sizes neither result is separable from noise")


SIGNAL_BOOKS: tuple[BookSpec, ...] = (
    BookSpec(
        book_id="A_short",
        gates=LAB_GATES,
        name="Short-dated control",
        dte_min=1,
        dte_max=7,
        max_cost_per_contract=400.0,
        max_hold_hours=2.0,
        target_fraction=0.50,
        hypothesis=("the live bot's own economics, run unchanged so every other "
                    "book has something to be different from"),
    ),
    BookSpec(
        book_id="C_middle",
        gates=LAB_GATES,
        name="Middle tenor, reachability-ranked",
        dte_min=8,
        dte_max=21,
        max_cost_per_contract=700.0,
        max_hold_hours=3.5,
        target_fraction=0.35,
        dte_aware=True,
        hypothesis=("halving the decay rate is worth a smaller target if the "
                    "target stays reachable inside the hold"),
    ),
    BookSpec(
        book_id="B_long",
        gates=LAB_GATES,
        name="Longer-dated, DTE-aware",
        dte_min=22,
        dte_max=45,
        max_cost_per_contract=1_000.0,
        max_hold_hours=4.0,
        target_fraction=0.25,
        dte_aware=True,
        hypothesis=("at a fifth of the decay rate a directional view can be "
                    "given most of a session to be right, and a 25% target is "
                    "the largest one that stays inside a single session's "
                    "movement"),
    ),
    # ---------------------------------------------------------------------
    # The strategy books. Every one of these runs the *middle* economics --
    # C_middle's tenor, cap, hold and target, unchanged -- so the only thing
    # separating any two of them is the rule that supplies the direction. A
    # book that also varied its economics would be two experiments at once and
    # the leaderboard could not say which half moved the number.
    #
    # Each is paired with its mirror. That is the direct test of "if it
    # reliably loses, do the opposite", and the pair is what makes the answer
    # interpretable: a rule and its inverse trade the same cycles in opposite
    # directions, so the difference between their P&L is the direction, while
    # the sum of their losses is the friction both of them paid.
    #
    # `conviction` has no mirror of its own economics here because C_middle
    # already is it; `C_middle_inv` is that mirror.
    # ---------------------------------------------------------------------
    BookSpec(
        book_id="C_middle_inv",
        gates=LAB_GATES,
        name="Middle tenor, inverted",
        dte_min=8, dte_max=21, max_cost_per_contract=700.0,
        max_hold_hours=3.5, target_fraction=0.35, dte_aware=True,
        invert=True,
        hypothesis=("the desk's own conviction model, taken from the other "
                    "side: if the live path's direction is worse than a coin "
                    "by more than the round trip costs, this is the book that "
                    "shows it"),
    ),
    BookSpec(
        book_id="D_momentum",
        gates=LAB_GATES,
        name="Chart momentum",
        dte_min=8, dte_max=21, max_cost_per_contract=700.0,
        max_hold_hours=3.5, target_fraction=0.35, dte_aware=True,
        signal="momentum",
        hypothesis=("an extended move that is still extending continues far "
                    "enough, often enough, to pay for the spread; RSI>70 "
                    "continuing higher was the one rule of 42 that cleared its "
                    "interval, at 67.3% over 52 observations against a 48.7% "
                    "base, and it did not survive out of sample"),
    ),
    BookSpec(
        book_id="D_momentum_inv",
        gates=LAB_GATES,
        name="Chart momentum, inverted",
        dte_min=8, dte_max=21, max_cost_per_contract=700.0,
        max_hold_hours=3.5, target_fraction=0.35, dte_aware=True,
        signal="momentum", invert=True,
        hypothesis="fade the extended move instead of joining it",
    ),
    # E_meanrev / E_meanrev_inv removed 12 Nov 2026: the textbook "buy RSI 30, sell RSI 70"
    # rule and its mirror, both decisively eliminated (65 and 68 trades, -$2,548.93 and
    # -$185.31, Sharpe below the noise floor). Neither was a control -- a plain hypothesis
    # test, disproven on a real sample. See docs/LAYER-CLEANUP-PLAN-2026-11-12.md.
    BookSpec(
        book_id="F_macd",
        gates=LAB_GATES,
        name="MACD crossover",
        dte_min=8, dte_max=21, max_cost_per_contract=700.0,
        max_hold_hours=3.5, target_fraction=0.35, dte_aware=True,
        signal="macd_cross",
        hypothesis=("the histogram turning marks the start of a leg long "
                    "enough to pay for the spread; measured at 42.6% over 136 "
                    "five-minute and 48.1% over 160 hourly observations, both "
                    "below their base, which argues for the mirror"),
    ),
    BookSpec(
        book_id="F_macd_inv",
        gates=LAB_GATES,
        name="MACD crossover, inverted",
        dte_min=8, dte_max=21, max_cost_per_contract=700.0,
        max_hold_hours=3.5, target_fraction=0.35, dte_aware=True,
        signal="macd_cross", invert=True,
        hypothesis="fade the crossover, which is the side the measurement took",
    ),
    BookSpec(
        book_id="G_neggamma",
        gates=LAB_GATES,
        name="Momentum, only while dealers are short gamma",
        dte_min=8, dte_max=21, max_cost_per_contract=700.0,
        max_hold_hours=3.5, target_fraction=0.35, dte_aware=True,
        signal="negative_gamma",
        hypothesis=("below the zero-gamma level dealer hedging runs with the "
                    "move rather than against it, so the same chart read has "
                    "flow behind it; this is D_momentum with a regime filter "
                    "and the pair measures whether the filter is worth "
                    "anything"),
    ),
    BookSpec(
        book_id="G_neggamma_inv",
        gates=LAB_GATES,
        name="Short-gamma momentum, inverted",
        dte_min=8, dte_max=21, max_cost_per_contract=700.0,
        max_hold_hours=3.5, target_fraction=0.35, dte_aware=True,
        signal="negative_gamma", invert=True,
        hypothesis="fade the move the amplifying regime is supposed to extend",
    ),
    # -----------------------------------------------------------------------
    # FREQUENCY-SCALING (6 Nov 2026, operator request; docs/audit/research/
    # shadow-trade-frequency-scaling-2026-11-06.md). The operator asked
    # whether each shadow strategy can be scaled toward 5+ trades/day,
    # profitably. The research found the live desk's confidence bar
    # (`learning_act_threshold`, 0.33, tightened from 0.40 on 2 Nov) is the
    # binding constraint for `opening_drive`/`signal_desk` -- not fire caps,
    # which none of them are near -- and that `macd_rsi`'s near-total
    # silence (1 fire ever) may be its narrow RSI band rather than a market
    # condition. H_lowbar and the J_rsimacd_loose pair test these, isolated
    # one variable at a time, same discipline the rest of this roster
    # already follows. None of this reaches the live desk:
    # `lab_gates.NEVER_LOOSENED` still applies.
    # -----------------------------------------------------------------------
    BookSpec(
        book_id="H_lowbar",
        gates=LAB_GATES,
        name="Middle tenor, loosened confidence bar",
        dte_min=8, dte_max=21, max_cost_per_contract=700.0,
        max_hold_hours=3.5, target_fraction=0.35, dte_aware=True,
        signal="conviction", act_threshold=0.25,
        hypothesis=("identical to C_middle except the act threshold -- 0.25 "
                    "instead of EXPLORE's own 0.30 -- to test in isolation "
                    "whether a looser confidence bar raises fire frequency, "
                    "and whether it does so without giving back more in "
                    "quality than it adds in count (the frequency/quality "
                    "tradeoff this repo's own 29 Oct research found was real "
                    "but never measured directly on this lever)"),
    ),
    # A fourth variant -- a `long_term`-inspired multi-day hold at a looser
    # bar -- was investigated and deliberately NOT built here. Every book in
    # this family is flattened same-session by the shared exit rules
    # (`test_a_hold_longer_than_the_session_is_a_clock_that_never_fires`
    # requires every book's hold reach at least 30% of the session's
    # entries); there is no equivalent, in this generic mechanism, of
    # `long_term`'s own dedicated compute module and its specific exemption
    # from the overnight flatten. A book declaring a multi-day
    # `max_hold_hours` here would never actually hold multiple days -- it
    # would be flattened same-session like every other book, silently
    # testing nothing like what its own hypothesis claimed. Building a
    # genuine multi-day Lab variant would need a parallel structure to
    # `long_term`'s own, which is a materially larger task than a parameter
    # variant and is not done here.
    BookSpec(
        book_id="J_rsimacd_loose",
        gates=LAB_GATES,
        name="RSI+MACD agreement, loosened RSI band",
        dte_min=8, dte_max=21, max_cost_per_contract=700.0,
        max_hold_hours=3.5, target_fraction=0.35, dte_aware=True,
        signal="rsi_macd_loose",
        hypothesis=("the live `macd_rsi` strategy (RSI<=30/>=70 plus a fresh "
                    "MACD agreement plus an ADX-flatness filter) has fired "
                    "exactly once, ever. This book keeps the RSI+MACD-"
                    "agreement rule but loosens the band to 35/65, to test "
                    "whether the silence is a band problem rather than a "
                    "market-condition one. It cannot reproduce the ADX filter "
                    "(`Regime` carries no ADX value) -- stated here, not "
                    "hidden, in `lab_signals.rsi_macd_loose`'s own docstring "
                    "too"),
    ),
    BookSpec(
        book_id="J_rsimacd_loose_inv",
        gates=LAB_GATES,
        name="RSI+MACD agreement, loosened RSI band, inverted",
        dte_min=8, dte_max=21, max_cost_per_contract=700.0,
        max_hold_hours=3.5, target_fraction=0.35, dte_aware=True,
        signal="rsi_macd_loose", invert=True,
        hypothesis="fade the loosened-band RSI+MACD agreement rule instead of joining it",
    ),
    # -----------------------------------------------------------------------
    # GAMMA-WALL-AVOID (8 Nov 2026; docs/AUDIT-2026-11-07-full-system-review.md,
    # professional-practice comparison). `negative_gamma`/G_neggamma already
    # tests using the gamma flip to call a DIRECTION, and that measured weak
    # (T05, 3% credence). Nothing in this repo has tried the other use: AVOIDING
    # entries close to the flip as a pure risk control, regardless of which way
    # price is pointed. K_wallavoid is D_momentum with exactly that refusal
    # added, so the pair measures whether the avoidance is worth anything the
    # same way every other filtered/unfiltered pair in this roster does.
    # -----------------------------------------------------------------------
    BookSpec(
        book_id="K_wallavoid",
        gates=LAB_GATES,
        name="Chart momentum, refused near the gamma wall",
        dte_min=8, dte_max=21, max_cost_per_contract=700.0,
        max_hold_hours=3.5, target_fraction=0.35, dte_aware=True,
        signal="momentum_wall_avoid",
        hypothesis=("D_momentum's own rule, refused whenever spot sits inside "
                    "the gamma flip's own measured uncertainty band (or 0.5% "
                    "of spot, whichever is wider). The audit's professional-"
                    "practice comparison found this gamma data computed every "
                    "cycle and never used for anything but direction, which "
                    "already measured weak; this tests the other use -- "
                    "avoiding a level where price action is plausibly less "
                    "predictable, not calling which way it breaks"),
    ),
    BookSpec(
        book_id="K_wallavoid_inv",
        gates=LAB_GATES,
        name="Chart momentum, refused near the gamma wall, inverted",
        dte_min=8, dte_max=21, max_cost_per_contract=700.0,
        max_hold_hours=3.5, target_fraction=0.35, dte_aware=True,
        signal="momentum_wall_avoid", invert=True,
        hypothesis="fade the move the wall-avoiding filter still let through",
    ),
)
"""The roster. Book A is the control; B and C vary tenor, hold and target together.

Every hold has to be shorter than the session usually left when the book opens,
or it is not a holding rule. The session runs 09:30 to 16:00 Eastern and the
books flatten twenty minutes before the close, so a position may be opened
across 370 minutes; a hold of ``h`` hours can only fire from the first
``370 - 60h`` of them. Book B's clock was six hours, which fits from eleven of
those minutes -- 2.97%, measured through the shared exit rules. `SESSION_END`
closed it on every other entry, so the parameter separating it from the middle
book did nothing, and the leaderboard was comparing two tenors rather than two
holds.

At four hours it reaches 35% of entries and still holds longer than either
other book, which is the ordering the tenors argue for.

Every book here waits for a market state, and that is why the lab was silent:
see `SCHEDULED_BOOKS` for the twelve that do not.
"""


# ---------------------------------------------------------------------------
# The scheduled books. Everything above waits for a market state; these wait
# for a clock. See `lab_schedule` for why, and for the once-a-session rule.
# ---------------------------------------------------------------------------

SCHEDULED_CAP = 1_000.0
"""Per-contract cap for every scheduled book, and one number for all twelve.

Constant across the roster on purpose: the cap is not one of the five axes, and
a book whose cap moved with its tenor would vary two things at once -- which is
what the three economics books above already do deliberately and what these
must not, because their whole value is that one parameter separates any two of
them.

$1,000 is the largest cap `BOOK_CAPITAL` supports without R2 binding: the
per-position ceiling is 25% of $5,000, which is $1,250, and a cap at the
ceiling would be refused the moment a losing session took equity below par.

Measured on the live Cboe chain of 2026-09-14 16:58 ET -- spot $359.60, 4,856
quotes, data accuracy 0.605, 912 rows in the view -- candidates surviving tenor,
cost, R3 and the delta band at this cap:

| dte   | delta       | calls | puts | cheapest call |
|-------|-------------|-------|------|---------------|
| 1-7   | 0.10-0.20   | 9     | 8    | $70           |
| 1-7   | 0.25-0.45   | 11    | 10   | $186          |
| 8-21  | 0.10-0.20   | 13    | 10   | $126          |
| 8-21  | 0.25-0.45   | 12    | 11   | $390          |
| 8-21  | 0.45-0.60   | 4     | 3    | $758          |
| 22-45 | 0.25-0.45   | 8     | 5    | $642          |

Two rows decided a value. The high-delta band is **0.45-0.60 and not
0.55-0.75**: at 0.55-0.75 this cap admits *zero* contracts at 8-21 days, and a
book with no candidate on the day it was written is a book that would have
recorded ``no_candidate`` for a session and looked like a market condition. And
the anchor's tenor stays at 8-21 because 22-45 at a 0.25-0.45 delta only reaches
8 calls here and 1 at a $700 cap -- the band is thin at the long end, which is
itself the finding the tenor axis exists to expose.

The thin row is stated rather than hidden: 4 candidates is few, and on a quieter
chain that band can reach zero. It is recorded as ``no_candidate`` when it does,
which is the visible outcome rather than the silent one.
"""

SCHEDULED_TARGET = 0.35
"""Profit target and stop for every scheduled book, symmetric as always.

C_middle's number, taken unchanged so the scheduled family is comparable with
the tenor books rather than being a third set of economics nobody can line up.
It also fixes R6's spread ceiling at ``0.35 / 10`` -- 3.5% of mid -- for all
twelve at once, so the liquidity gate and the cost gate state one thing across
the whole roster.
"""

SCHEDULED_DTE = (8, 21)
SCHEDULED_DELTA = (0.25, 0.45)
SCHEDULED_HOLD = 1.0
"""The anchor's contract band and hold: 8-21 days, around 0.30 delta, one hour.

This is the operator's own sentence -- "buying a 0.30-delta call at 09:46 and
holding two hours" -- with the hold shortened to one hour so that the *same*
hold fits from every entry time on the roster. A position may be opened across
the 370 minutes from the bell to the flatten window; a one-hour hold still fires
its TIME exit from an entry at 14:30 (300 + 60 = 360), where two hours would be
closed by SESSION_END from anything past 11:40 and the time-of-day axis would
have been comparing four different exit reasons.

0.25-0.45 rather than a point at 0.30 because a chain does not publish a
contract at exactly 0.30 delta, and a band is what `affordable` and R4 both
read.
"""

MAX_SCHEDULED_PER_INSTANT = 3
"""How many scheduled books may share one entry minute and one side.

**This is the correlation decision, written where it binds.** Twelve books
firing in one minute would be one market event recorded twelve times, and the
readiness gate's Wilson interval assumes the observations in it are separate
draws. Three is what the design requires and not one more: an axis is a control
plus two arms, so the moneyness axis is three books at 11:00 and the tenor axis
is three books at 12:30.

Three is also the point at which the roster still spreads: twelve books at six
distinct (minute, side) instants -- 09:46 call x3, 09:46 put, 11:00 call x3,
12:30 call x3, 14:30 call, 14:30 put.

What this rule does **not** claim is that twelve scheduled observations in one
session are twelve independent draws. They are not. They are twelve positions in
one day's tape, and three existing mechanisms carry that rather than a new one:

* every book is a separate configuration in `TrialRegistry`, so N rises and the
  Sidak-widened bound and the noise benchmark move for **every** book;
* `StrategyLab.diversity` measures the realised daily-return correlation
  between every pair and names any pair at or above 0.8 as one strategy in two
  costumes;
* `assess_readiness` is computed per book and never pools them, and
  `MIN_TRADING_DAYS` is 15 -- which, at one entry a session, means a book's
  thirty trades must come from thirty different sessions.

The within-book half is the one that can be fixed by construction, and it is:
see `lab_schedule` and `LabBook.fired_on`.
"""


def _scheduled(book_id: str, name: str, *, minute: int, side: str,
               hypothesis: str, hold: float = SCHEDULED_HOLD,
               delta: tuple[float, float] = SCHEDULED_DELTA,
               dte: tuple[int, int] = SCHEDULED_DTE) -> BookSpec:
    """One scheduled book, with the anchor's values for everything not named.

    A factory rather than twelve written-out declarations, and the reason is the
    experiment rather than the typing: the anchor is defined exactly once, so a
    reader can see at a glance that a book differs from it in the one argument
    it passes. Twelve hand-written copies is how a second parameter drifts into
    an axis without anybody noticing -- which is what
    ``test_every_scheduled_book_differs_from_its_control_in_one_place`` exists
    to catch, and a factory makes that test cheap rather than aspirational.
    """
    return BookSpec(
        book_id=book_id, name=name, gates=SCHEDULED.name, signal="clock",
        schedule=ScheduledEntry(minutes_after_open=minute, side=side),
        dte_min=dte[0], dte_max=dte[1],
        max_cost_per_contract=SCHEDULED_CAP,
        max_hold_hours=hold, target_fraction=SCHEDULED_TARGET,
        delta_min=delta[0], delta_max=delta[1], dte_aware=True,
        hypothesis=hypothesis)


SCHEDULED_BOOKS: tuple[BookSpec, ...] = (
    # --- the anchor, and the control for the side and hold axes -------------
    _scheduled(
        "K0946_call", "09:46 call, one hour", minute=16, side="C",
        hypothesis=("the operator's own sentence, made falsifiable: buying a "
                    "0.30-delta call sixteen minutes after the bell and holding "
                    "it an hour pays for its own round trip. It is the control "
                    "for every other scheduled book and it produces an "
                    "observation on every session rather than on the few where "
                    "an indicator is at an extreme")),
    # --- axis 1: the time of day. One variable: the minute. -----------------
    _scheduled(
        "K1100_call", "11:00 call, one hour", minute=90, side="C",
        hypothesis=("the opening auction's imbalance has cleared by 11:00 and "
                    "the session's range is mostly set, so an hour held here "
                    "should behave differently from the same hour held at the "
                    "open; it is also the control for the moneyness axis")),
    _scheduled(
        "K1230_call", "12:30 call, one hour", minute=180, side="C",
        hypothesis=("midday is the quietest hour of the session and decay is "
                    "charged at the same rate through it, so this is where a "
                    "clock entry should be at its worst; it is the control for "
                    "the tenor axis")),
    _scheduled(
        "K1430_call", "14:30 call, one hour", minute=300, side="C",
        hypothesis=("the last full hour before the flatten window carries the "
                    "closing auction's positioning, and a one-hour hold from "
                    "14:30 still fires its own clock at 15:30 rather than being "
                    "closed by the bell")),
    # --- axis 2: the side. The book has never bought a put. -----------------
    _scheduled(
        "K0946_put", "09:46 put, one hour", minute=16, side="P",
        hypothesis=("the whole downside is untested: every book this repository "
                    "has ever run buys calls, and the mirrors invert a reading "
                    "that on most days does not exist, so no put has ever been "
                    "bought. Paired with K0946_call at the same instant, the "
                    "difference between the two is the side and the sum of "
                    "their losses is the friction both paid")),
    _scheduled(
        "K1430_put", "14:30 put, one hour", minute=300, side="P",
        hypothesis=("the same untested side at the other end of the session, "
                    "paired with K1430_call. Two call/put pairs rather than one "
                    "so that a side effect can be told from a time-of-day "
                    "effect")),
    # --- axis 3: the hold. One variable: max_hold_hours. --------------------
    _scheduled(
        "K0946_call_hold30m", "09:46 call, half an hour", minute=16, side="C",
        hold=0.5,
        hypothesis=("half an hour of the opening drive and no more. Decay over "
                    "it is a sixth of what the three-hour book pays, and the "
                    "pair says whether the move or the theta dominates")),
    _scheduled(
        "K0946_call_hold3h", "09:46 call, three hours", minute=16, side="C",
        hold=3.0,
        hypothesis=("three hours from the open, which is the longest hold that "
                    "still fires its own clock from this entry. If the opening "
                    "direction persists, this is the book that captures it; if "
                    "it does not, this is the book that pays the most decay to "
                    "find out")),
    # --- axis 4: moneyness. One variable: the delta band. -------------------
    _scheduled(
        "K1100_call_delta15", "11:00 call, 0.15 delta", minute=90, side="C",
        delta=(0.10, 0.20),
        hypothesis=("a far out-of-the-money call is nearly all extrinsic value, "
                    "so it needs a large move and costs a fraction of the "
                    "money; measured on the live chain it is the cheapest band "
                    "available at $126 against $390 for the anchor's")),
    _scheduled(
        "K1100_call_delta50", "11:00 call, 0.50 delta", minute=90, side="C",
        delta=(0.45, 0.60),
        hypothesis=("a near-the-money call tracks the underlying roughly one "
                    "for two and carries the least extrinsic value per dollar "
                    "of delta, so if a clock entry can pay at all it should pay "
                    "here first. The band is thin at this cap -- 4 calls on the "
                    "live chain -- and a session with none is recorded as "
                    "no_candidate rather than as a market condition")),
    # --- axis 5: the tenor. One variable: the dte band. ---------------------
    _scheduled(
        "K1230_call_dte1_7", "12:30 call, 1-7 days", minute=180, side="C",
        dte=(1, 7),
        hypothesis=("decay runs 11.6% of premium a day at this tenor against "
                    "2.3% at a month, so an hour of it costs about 1.8% of the "
                    "premium; against that the contract carries the most gamma "
                    "on the board. This is the book where the two effects are "
                    "largest and most nearly cancel")),
    _scheduled(
        "K1230_call_dte22_45", "12:30 call, 22-45 days", minute=180, side="C",
        dte=(22, 45),
        hypothesis=("at a fifth of the decay rate an hour costs almost nothing "
                    "in time, and the contract moves least per dollar of "
                    "premium. If a clock entry's problem is decay this book is "
                    "the one that survives it; if the problem is that there is "
                    "no move to capture, this book shows that instead")),
)
"""Twelve clock-triggered books, five axes, one variable between any two.

Each axis has its control at its *own* entry time, which is what lets a result
be read at all: the moneyness books sit at 11:00 beside ``K1100_call`` and the
tenor books at 12:30 beside ``K1230_call``, so neither axis is confounded with
the time of day it happens to be measured at. The time-of-day axis is the four
calls at 09:46, 11:00, 12:30 and 14:30, which are identical in every other
parameter.

Expected observations per session: **twelve entries and twelve closes**, one per
book. Every entry minute plus its hold fits inside the session -- a position may
be opened across the 370 minutes from the bell to the flatten window, and the
latest exit on the roster is 15:30 from the 14:30 entry -- so no book's clock is
decoration the way ``B_long``'s six-hour hold once was.

What can reduce the count on a given session is stated rather than assumed: a
band with no candidate under the cap (measured at 4 calls for the 0.45-0.60
band, which can reach zero on a quieter chain), a repricer veto, a risk refusal,
a data feed below the accuracy floor, or a 13:00 early close, which removes the
12:30 and 14:30 books entirely. All five are recorded as their own heartbeat
outcome, so a session that produced fewer than twelve says which.
"""

BOOKS: tuple[BookSpec, ...] = SIGNAL_BOOKS + SCHEDULED_BOOKS
"""Every book the lab runs: twelve that wait for a market state and twelve that
wait for a clock.

The two halves answer different questions and are never evidence about each
other, so the distinction travels on every row rather than living in a comment:
`BookSpec.trigger`, the ``trigger`` field on every journal row and every
`LabTrade`, and the ``carried_by="clock"`` the reading itself is stamped with.
"""


MAX_OPENS_PER_CYCLE = 1
"""How many positions one book may open in a single cycle.

One, and this is the other half of raising `max_concurrent_positions`. Raising
the concurrency to three without this made every book fill all three slots on
the *first* cycle that produced a signal: measured through `_run_entries` on the
live Cboe chain of 2026-09-14, 36 positions opened across twelve books in one
tick, on adjacent strikes of the same expiry, at the same instant, from the same
reading.

Three fills in one second on three neighbouring contracts are not three
observations. They are one market condition sampled three times, which is
exactly what `assess_readiness` already refuses to treat as evidence -- and
worse here, because the sample floor would be reached three times faster by a
book that had learned nothing three times over.

One per cycle keeps every slot and spends them across the session instead: the
loop ticks every sixty seconds, so three slots still fill, at three different
instants, on three different readings. The concurrency buys sample size; this
keeps the sample independent.
"""

_MIN_DTE_FLOOR = 1
"""No book may reach a contract expiring today.

R18 refuses to buy one — measured at -4.71% per trade against other option
trades, t=-10.09 — so a book whose band included it would spend its candidate
budget on contracts the risk engine rejects every cycle. That is the desync this
repository has already paid for: the proposer and R3 disagreed about liquidity
and proposed a rejected contract on every single tick.
"""


def reachability(
    row,
    quote,
    *,
    sigma_hourly: float | None,
    hold_hours: float,
    target_fraction: float,
) -> tuple[float, str]:
    """How many sigma of underlying movement this contract's target needs.

    Returns a bounded factor and the sentence explaining it, in the shape every
    other factor in this codebase uses.

    The arithmetic is one line of option algebra and it is what makes a tenor
    choice concrete. Over a hold of ``h`` trading hours the underlying moves one
    sigma of ``sigma_hourly * sqrt(h)``; the contract captures ``delta`` of that
    per share, so it gains ``delta * move * 100 / cost`` as a fraction of its own
    premium. Meanwhile it loses ``|theta| * h / 6.5 / premium`` to time whether
    or not the move happens. The target has to cover both.

    Measured on the live chain 2026-09-08 at a $4.30 one-sigma hour: a +50%
    target needs 0.87 sigma at 1-7 days, 1.40 at 8-21 and 2.04 at 22-45, inside
    the same two-hour hold. The same rule is three different bets, and the
    middle column is why the books do not share a target.

    An unmeasurable reachability returns the floor, not the neutral value. That
    is the conservative direction here and it is stated rather than silent: a
    contract whose delta or theta the source did not publish is one this cannot
    price the target of, and preferring it over one it can would be reading
    absent data as favourable.
    """
    if sigma_hourly is None:
        # All-or-nothing, so every contract in the book gets the same 1.0 and the
        # ordering is simply unchanged. Neutral is correct here where the floor
        # would not be: the missing input is the view's, not the contract's.
        return 1.0, "no volatility baseline, so reachability is not measured"
    delta, theta, premium = abs(quote.delta), abs(quote.theta), row.premium
    if delta <= 0 or premium <= 0:
        return 0.70, "no delta or premium published, so the target is unpriceable"
    move = delta * sigma_hourly * math.sqrt(hold_hours) * 100.0 / (premium * 100.0)
    if move <= 0:
        return 0.70, "the contract captures no measurable move"
    decay = theta * (hold_hours / 6.5) / premium if theta else 0.0
    sigmas = (target_fraction + decay) / move
    # Bounded 0.70 to 1.00, and never above 1.00: a selection preference must
    # not be able to promote a contract past its own evidence.
    factor = max(0.70, min(1.0, 1.0 - 0.15 * (sigmas - 1.0)))
    return factor, (f"+{target_fraction:.0%} needs {sigmas:.2f} sigma in "
                    f"{hold_hours:.1f}h, decay {decay:.1%}")


def _reorder_by_reachability(
    signals: list[ContractSignal], view: MarketView, spec: BookSpec
) -> list[ContractSignal]:
    """Prefer the contract whose target is reachable, without changing the score.

    Deliberately not folded into the confidence. Every other factor here is a
    multiplier on a number that then meets a threshold, and doing that would
    make a DTE-aware book trade *less often* than the control for a reason that
    is not its tenor — so a difference in trade count on the leaderboard would
    be measuring this function rather than the strategy. It reorders and records
    its reason; the threshold sees what it saw before.
    """
    scored: list[tuple[float, ContractSignal]] = []
    for sig in signals:
        quote = view.quote(sig.row.occ_symbol)
        if quote is None:
            scored.append((sig.confidence * 0.70, sig))
            continue
        factor, why = reachability(
            sig.row, quote, sigma_hourly=view.sigma_hourly,
            hold_hours=spec.max_hold_hours, target_fraction=spec.target_fraction)
        scored.append((sig.confidence * factor,
                       dataclasses.replace(sig, reasons=[*sig.reasons,
                                                         f"reachability {factor:.2f}x: {why}"])))
    scored.sort(key=lambda pair: -pair[0])
    return [sig for _, sig in scored]


@dataclass(frozen=True, slots=True)
class LabTrade:
    """One closed round trip in one book, net of every cost.

    ``net``, ``opened`` and ``won`` are the three attributes `assess_readiness`
    reads. They are named for it deliberately: the gate is the arbiter, and a
    book that had to be reshaped before it could be graded would be a book
    graded by something else.
    """

    book_id: str
    occ_symbol: str
    opened: dt.date
    opened_at: dt.datetime
    closed_at: dt.datetime
    entry_price: float
    exit_price: float
    quantity: int
    fees: float
    friction: float
    held_hours: float
    exit_reason: str
    dte: int
    delta: float
    carried_by: str
    confidence: float
    unusual: bool
    exit_fees: float = 0.0
    """The closing leg's fee alone. ``fees`` is the round trip's total.

    Both are recorded because replay needs the leg and the grade needs the
    round trip, and deriving one from the other requires the journal to hold
    both rows: it does not after a truncation, and it did not when the close
    leg was replayed with ``fees=0.0``. That refunded every book its exit fee
    on every restart -- small, one-directional, permanent, and landing on the
    cash balance the readiness gate reads as capital. A lab whose books get
    richer by being restarted is measuring the supervisor, not the strategy.
    """

    act_threshold: float = 0.0
    """The bar this trade actually cleared, carried on the trade itself.

    Provenance travels with the result, and a threshold is provenance: two
    trades at the same confidence are different evidence if one of them was
    taken at 0.30 and the other at the desk's 0.44. Without it a book's record
    could be read as the desk's record, which is the exact failure the
    ``provenance: "M"`` tier already guards on the price side.

    Zero on a row written before this field existed. Read that way by
    `LabBook.readiness`, which counts a trade as clearing the live bar only when
    the number it holds says so -- an unknown bar is never assumed to be the
    strict one.
    """

    gates: str = "live"
    """Which gate profile was in force. See `lab_gates`."""

    trigger: str = "signal"
    """What decided this entry: ``"signal"`` or ``"clock"``.

    Provenance travels with the result, and this is the strongest piece of it on
    the record. A clock-triggered trade makes **no claim about direction at
    all** -- the side was declared by the book, at a fixed minute, before the
    session started -- so pooling it with a trade a rule selected would be
    reading a schedule as a prediction.

    It is also the field that keeps ``act_threshold`` honest. A scheduled book
    records a bar of 0.0, and 0.0 already means "written before the bar was
    recorded" on an old row; without this the two would be indistinguishable.
    ``"signal"`` is the default for exactly that reason: a row written before
    this field existed came from a rule, because no scheduled book existed to
    write one.
    """

    capability_level: str = ""
    """The ladder level the system was at when this entry was taken.

    ``"L4"``, ``"L3"``, ``"L2"``, ``"L1"``, ``"L0"``, or ``""`` for a row
    written before the field existed or by a caller that did not state one.

    "Periods when the system was degraded are excluded. An outage is not a
    market condition." The live loop has honoured that since `Reflection` gained
    ``impaired = capability_level not in ("L4", "L3")``; the side desk that
    produces 100% of the go-live evidence had no equivalent, and a grep for
    ladder|Level|capability|degrad over the whole of lab.py returned zero hits.
    So at L2_DEFENSIVE -- the kill switch engaged, or a critical source dead --
    the desk refused every entry and recorded the refusal as an outage while the
    24 books kept opening against whatever marks were left, and each round trip
    landed in `book.trades` indistinguishable from a healthy one. Once it is in
    the journal, `replay()` restores it forever, and without this field there is
    nothing to exclude it by.

    ``""`` is read as "not known to be healthy" and excluded from the graded
    sample, never as L4: unknown is not the favourable value, which is the same
    reading `act_threshold`'s 0.0 gets two fields above.
    """

    scheduled_at: str = ""
    """The clock time this book was declared to fire at, ``""`` for a rule book.

    The *declared* minute, not the minute taken. The minute actually taken is
    ``opened_at``, and the two differ by however long the window waited for a
    cycle that cleared every other gate -- which is a measurement of the loop
    rather than of the strategy, and a record that carried only the intent could
    not show it.
    """

    repriced_theo: float | None = None
    """What the repricer thought the contract was worth at entry.

    Carried so the realised outcome can be read against the model that priced
    it. `Fill.divergence` measures the same thing on the fill; this keeps it on
    the trade, where the profit and loss is."""

    exit_spread: float | None = None
    """The closing quote's spread, ``fill.spread_at_fill`` off the exit leg.

    LAB-CORE-3. The close row never carried this, so ``replay()``'s closing
    ``Fill(spread_at_fill=row.get("spread"))`` (see :meth:`row`) always got
    ``None`` for a round trip's exit half, and ``Portfolio.apply_fill`` only
    books ``friction_by_day`` ``if fill.spread_at_fill`` -- so every replay
    silently dropped the exit half of every closed trade's friction. Measured:
    open at 10:30, TIME close at 13:00, ``StrategyLab.build`` from the same
    journal gave friction live $7.50 vs replayed $5.00 with cash identical.
    R7's daily friction budget is looser after every restart than it was
    before one, which a lab whose whole point is comparing runs to the desk
    cannot afford.
    """

    @property
    def gross(self) -> float:
        """Before fees. The spread is already inside the fill prices."""
        return (self.exit_price - self.entry_price) * 100.0 * self.quantity

    @property
    def net(self) -> float:
        return self.gross - self.fees

    @property
    def won(self) -> bool:
        return self.net > 0

    def as_result(self) -> TradeResult:
        """The metrics module's own record.

        Provenance is ``M``, modelled, and that is the weakest tier on purpose.
        The quotes are recorded and the fill is not: nobody crossed this spread.
        `compute_metrics` reports the weakest tier present, so a lab result can
        never be quoted as a recorded one.
        """
        return TradeResult(pnl=self.net, gross_pnl=self.gross,
                           friction=self.friction, fees=self.fees,
                           held_s=self.held_hours * 3600.0, provenance="M")

    def row(self) -> dict:
        return {
            "key": f"{self.book_id}|close|{self.occ_symbol}|{self.closed_at:%Y%m%dT%H%M}",
            "event": "close", "book": self.book_id, "ts": self.closed_at.isoformat(),
            "occ": self.occ_symbol, "opened_at": self.opened_at.isoformat(),
            "entry": self.entry_price, "exit": self.exit_price,
            "quantity": self.quantity, "fees": round(self.fees, 6),
            "exit_fees": round(self.exit_fees, 6),
            # LAB-CORE-3: without this key, replay's closing Fill always built
            # spread_at_fill=None, which Portfolio.apply_fill reads as "book no
            # friction for this fill" -- understating every restarted book's
            # friction_by_day by the exit half of every trade.
            "spread": self.exit_spread,
            "friction": round(self.friction, 4), "net": round(self.net, 2),
            "held_hours": round(self.held_hours, 3), "reason": self.exit_reason,
            "dte": self.dte, "delta": self.delta, "carried_by": self.carried_by,
            "confidence": self.confidence, "unusual": self.unusual,
            "theo": self.repriced_theo,
            "act_threshold": self.act_threshold, "gates": self.gates,
            "trigger": self.trigger, "scheduled_at": self.scheduled_at,
            "capability_level": self.capability_level,
        }

    @property
    def usable_for_learning(self) -> bool:
        """Whether this round trip may enter a readiness verdict.

        The same predicate the live loop applies to a `Reflection`, written out
        here rather than imported so the lab does not take a dependency on the
        learning package for one comparison -- and named identically so a reader
        who knows one knows the other. L4 and L3 are the levels at which the
        desk itself may open a position; everything below is an outage, and an
        outage is not a market condition.
        """
        return self.capability_level in ("L4", "L3")


@dataclass
class LabBook:
    """One book: its rules, its money, its positions, its closed trades."""

    spec: BookSpec
    portfolio: Portfolio
    broker: SimulatedBroker
    trades: list[LabTrade] = field(default_factory=list)
    open_meta: dict[str, dict] = field(default_factory=dict)
    """What was believed when each open position was entered, kept until it
    closes so the trade can be attributed rather than reconstructed."""

    _view: MarketView | None = field(default=None, repr=False, compare=False)
    """The view `run_cycle` is currently scoring this book against.

    LAB-CORE-6. Set once a cycle, before this book's exits and entries run, so
    :meth:`corrected_marks` -- bound to the broker at :meth:`build` -- can read
    it lazily at fill time, exactly as `app.py`'s own ``corrected_marks``
    lambda closes over its mutable ``latest`` dict rather than over one cycle's
    view. Not part of the book's identity: excluded from ``__eq__`` so two
    books holding the same trades still compare equal regardless of which
    cycle last touched them.
    """

    @classmethod
    def build(cls, spec: BookSpec) -> LabBook:
        book = cls(spec=spec, portfolio=Portfolio(starting_cash=spec.capital),
                   broker=SimulatedBroker())
        # LAB-CORE-6. Bound now so it is armed for every submit this book's
        # broker ever makes, and lazy -- `corrected_marks` is a callable, read
        # at fill time -- so it always reads *this* cycle's view rather than
        # whichever one was current when the book was built. Mirrors
        # `app.py`'s own `SimulatedBroker(corrected_marks=...)` construction:
        # same shape, same reason (`SimulatedBroker._fill_price` takes the
        # worse of the recorded and the corrected price, never the better),
        # fed from `MarketView.marks` -- which `build_view` computes
        # unconditionally for the lab as much as for the desk -- rather than
        # from the engine's `marks_detail`, which the lab does not have.
        book.broker.corrected_marks = book.corrected_marks
        return book

    def corrected_marks(self) -> dict[str, float]:
        """This cycle's freshness-shifted marks, for the broker's fill price.

        LAB-CORE-6. ``{}`` before the first cycle or if the view carried no
        correction -- `SimulatedBroker._corrected_mid` already reads a missing
        key as "nothing to correct with" and falls back to the recorded book,
        which is the safe reading here too. Only ``basis == "shifted"``: a
        ``"recorded"`` mark is a copy of the mid `_fill_price` already prices
        against, and handing it back as a "correction" would be modelling
        nothing while claiming to.
        """
        view = self._view
        if view is None:
            return {}
        return {occ: m.value for occ, m in view.marks.items()
                if getattr(m, "basis", "") == "shifted"}

    def equity(self, marks: dict[str, float]) -> float:
        return self.portfolio.equity(marks)

    def fired_on(self, day: dt.date) -> bool:
        """Whether this book has already taken an entry on ``day`` (Eastern).

        The once-a-session rule, and it is derived from the book's own state
        rather than held in a counter. That is what makes it survive a restart:
        the supervisor restarted six times in four days once, and a counter
        would have let every one of those restarts hand a scheduled book a
        second entry in the same window -- three sessions of one afternoon
        reaching the thirty-trade floor, which is precisely the sample the gate
        refuses to treat as evidence.

        Both an open position and a closed trade count, because a book that
        entered at 09:46 and exited at 10:46 has spent its entry for the day;
        looking only at open positions would let it re-enter at 10:47 inside a
        long window. The day is Eastern -- the market's date is never UTC.
        """
        if any(t.opened == day for t in self.trades):
            return True
        return any(p.opened_at is not None
                   and p.opened_at.astimezone(ET).date() == day
                   for p in self.portfolio.open_positions)

    def metrics(self) -> Metrics:
        """LAB-CORE-7: over the healthy subset, exactly as `readiness` grades.

        `taken_while_healthy`, not `self.trades`. "Periods when the system was
        degraded are excluded. An outage is not a market condition" (CLAUDE.md
        5) names a rule, not a suggestion for one reader alone: the live loop
        opened nothing below L3, so a trade recorded at L2/L1 or with no level
        at all measures a broken feed, not a strategy, and `metrics()` feeds
        the leaderboard's verdict, score and row order -- everywhere but
        `readiness()` itself used to grade the outage as the market.
        """
        return compute_metrics([t.as_result() for t in self.taken_while_healthy()],
                               starting_equity=self.spec.capital)

    def cleared_live_bar(self) -> list[LabTrade]:
        """The subset of this book's trades that would also have cleared the desk.

        The honest sub-sample. A book exploring at 0.30 collects the 0.30-0.44
        band as extra learning *and* keeps a clean, live-comparable record
        inside it, so loosening the bar costs the strict sample nothing -- it
        only adds evidence beside it.

        A trade whose recorded bar is 0.0 -- a row written before the field
        existed -- is excluded. Unknown is not the favourable value.

        LAB-CORE-7: also over `taken_while_healthy`, for the same reason
        `metrics` is -- see there. This row travels onto the leaderboard as
        `BookStanding.cleared_live_bar`, and a count that includes an outage's
        trades would overstate how much of the record the desk could actually
        have taken.
        """
        return [t for t in self.taken_while_healthy()
                if t.act_threshold >= LIVE.act_threshold > 0.0]

    def taken_while_healthy(self) -> list[LabTrade]:
        """The trades a readiness verdict may be computed from.

        "Periods when the system was degraded are excluded. An outage is not a
        market condition." A round trip opened at L2 or L1 measures a broken
        feed, and one whose level was never recorded cannot be shown to measure
        anything else -- unknown is not the favourable value, which is the same
        reading :meth:`cleared_live_bar` gives an unrecorded bar.

        Excluded from the sample rather than failing the book, which is how the
        live loop treats an impaired `Reflection`: an outage removes
        observations, it does not condemn a strategy. The count is reported in
        the verdict's notes, because a book showing "0 trades against a floor of
        30" beside a leaderboard row of 40 is exactly the mysterious number this
        project keeps paying for.
        """
        return [t for t in self.trades if t.usable_for_learning]

    def outside_the_judged_set(self) -> list[LabTrade]:
        """The trades that `metrics`, `cleared_live_bar` and `readiness` leave out.

        The exact complement of :meth:`taken_while_healthy`: a round trip taken
        below L3, or at a level that was never recorded. Unknown is not healthy,
        so a row from before the field existed is in this list.

        S8 of the Shadow-tab fixes (22 Nov 2026). `equity` is the whole
        portfolio, so it holds these trades; `metrics` (the TRADES and NET
        columns) does not. On the live page `K0946_call_hold30m` read TRADES 21,
        NET -$63.64 and EQUITY $5,111.27 on a $5,000 book, and nothing on the
        row said that a 22nd trade, net +$174.91, was the difference. For a book
        with no open position::

            equity - capital - metrics.total_pnl == sum(t.net for t in this list)

        (checked on a replay of the live journal: all 21 books that have trades,
        to the cent). `BookStanding` carries the count and the net of this list.
        """
        return [t for t in self.trades if not t.usable_for_learning]

    def readiness(self, *, n_trials: int,
                  live_config: dict | None = None) -> Readiness:
        """The same gate every book is graded by, plus everything about the book
        that the trades alone cannot show.

        ``live_config`` is the config the live engine is actually deciding with.
        Everything below is measured against it, because the gate's question is
        not "did this book make money" but "has this earned **real** money", and
        real money here is a $500 float. It replaced a bare ``desk_ceiling``
        float, which asked one of the four questions and defaulted to asking
        none: ``None`` used to mean "not asked" and passed, so a book cloned
        onto the live profile with forty winning trades on its own $700
        contracts returned ``ready=True, failures=[]`` and a summary line
        reading "READY on 40 trades across 40 days: 80.0% against a 30.0%
        breakeven". ``None`` is now a failure of its own. An account size is a
        number that goes stale silently, and not being told one is not a licence
        to assume it is fine.

        Four things are compared, and they are read off ``spec.config(live)`` --
        the dict the risk engine is actually handed -- rather than off the spec,
        because that is the door the guard was not watching.
        `lab_gates.NEVER_LOOSENED` names ``capital`` untouchable and a test reads
        the set, but `BookSpec.config` writes capital, the per-contract cap and
        the daily budget into the **base** dict before the profile is overlaid,
        so the profile moves none of them and the guard saw nothing. Executed
        against the live config: every one of the 24 books hands the engine
        capital $5,000 against $500, a cap of $400-$1,000 against $250, three
        concurrent positions against one, and a budget of $1,200-$3,000 against
        $450.

        Funding a book above the float is deliberate -- see `BOOK_CAPITAL`,
        where R2 binding on the expensive books would turn the tenor axis into a
        measurement of R2 -- and it is still disqualifying. A book may be richer
        than the desk; it may not be richer than the desk *silently*, and the
        same figures decide the drawdown limit: 30% of a book's own $5,000 is
        $1,500, three times the entire live float, so a path that would have
        wiped the account out nearly three times passes that condition at 28%.

        A book on an explore profile **cannot be READY**, and that is the point.
        The gate's question is "has this earned real money", and a record
        collected at a bar the desk does not use, with a concurrency the float
        cannot fund, is not an answer to it. Without this a book that only
        looked good because its bar was lower would read exactly like one that
        cleared the desk's -- which is how a loosening turns into a green light.

        The refusal is not the end of the road. The count of trades that *did*
        clear the live bar travels in the same failure line, so the operator can
        see how far the strict sub-sample is from the thirty-trade floor rather
        than having to take the refusal as a dead end.
        """
        graded = self.taken_while_healthy()
        excluded = len(self.trades) - len(graded)
        notes: list[str] = []
        if excluded:
            notes.append(
                f"{excluded} of this book's {len(self.trades)} round trips are "
                f"excluded from the verdict: they were opened while the system "
                f"was degraded -- the capability ladder below L3 -- or at a "
                f"level that was never recorded. An outage is not a market "
                f"condition, and a level that cannot be shown to have been "
                f"healthy is not assumed to have been. The {len(graded)} that "
                f"remain are the ones the leaderboard counts and grades")

        extra: list[str] = []
        # The trades' own trigger, not only today's roster. `LabTrade.trigger`
        # exists because "reading today's spec would relabel yesterday's record
        # the moment a book gained or lost a schedule", and this gate was the
        # last reader still doing exactly that: a book whose schedule is removed
        # in a roster edit keeps every clock-triggered round trip it ever took
        # and was graded as though a rule had chosen each one. The same hole
        # admits a *mixed* record, which is what the live gate has today -- four
        # resolved rows, all of them carried by the opening drive, pooled with
        # anything a rule selects and reported as one win rate.
        #
        # Counted over the whole record rather than over the graded subset: a
        # clock chose those entries whether or not the cycle that took them was
        # healthy, and a book whose clock trades were all excluded for an outage
        # would otherwise lose the larger caveat along with them.
        clock = [t for t in self.trades if t.trigger == "clock"]
        if self.spec.schedule is not None:
            # First, because `summary()` quotes `failures[0]` and this is the
            # one qualification that changes what the whole record means. A
            # book whose entries were chosen by a clock has measured a time of
            # day and an exit policy; it has not measured a view, and a line
            # that led with the bar instead would leave that to a field nobody
            # opens.
            extra.append(
                f"this book is CLOCK-TRIGGERED -- {self.spec.schedule.describe()} "
                f"-- so no market state selected any of these entries. Its "
                f"record measures the time of day and the exit rules, never a "
                f"rule that predicted a direction, and it can never be a reason "
                f"to let the live desk act")
        elif clock:
            extra.append(
                f"{len(clock)} of this book's {len(self.trades)} round trips "
                f"are CLOCK-TRIGGERED -- entered at a fixed minute, on a side "
                f"declared before the session, with no market state selecting "
                f"any of them -- and this book's spec no longer says so. A "
                f"clock and a rule are never pooled: a schedule read as a "
                f"prediction is a win rate about the time of day")
        if self.spec.is_exploring:
            # N4 (22 Nov 2026): `cleared_live_bar` counts the judged trades, so
            # the fraction divides by the judged count too -- the number the
            # TRADES column shows. It divided by `len(self.trades)` and read
            # "0 of 22" beside TRADES 21.
            strict = len(self.cleared_live_bar())
            extra.append(
                f"this book explores: it acts at {self.spec.bar:.2f} against "
                f"the desk's {LIVE.act_threshold:.2f} on the "
                f"'{self.spec.gates}' gate profile, so its record is not a "
                f"record of what the desk would have done. {strict} of "
                f"{len(graded)} of its judged trades also cleared the live bar")
        # Last in the list on purpose. `summary()` quotes ``failures[0]``, and
        # the qualifications above change what the record *means* -- a clock
        # chose the entries, or a looser bar admitted them. These do not: the
        # record means what it says, and the desk simply cannot execute it.
        # Putting them first would displace the larger caveat from the only line
        # most people read.
        if live_config is None:
            extra.append(
                "the desk this book is graded for was not supplied, so it is "
                "not known whether the float could fund a single one of these "
                "trades. A verdict that does not say which account it is about "
                "is not a verdict about an account")
        else:
            extra.extend(self._economics_failures(live_config))
        return assess_readiness(graded, n_trials=n_trials,
                                starting_capital=self.spec.capital,
                                extra_failures=extra, extra_notes=notes)

    def _economics_failures(self, live_config: dict) -> list[str]:
        """Every figure this book hands the risk engine that the desk's is under.

        Read off ``spec.config(live_config)`` rather than off the spec, because
        that dict is what `evaluate` actually reads and it is the door the guard
        was not watching -- `BookSpec.config` writes three of these four keys
        into the base dict *before* the gate profile is overlaid, so
        `lab_gates.NEVER_LOOSENED` and the test that reads it never saw them.

        The ratio travels with each one. "capital $5,000 against $500" is a
        fact; "10.0x" is the size of the thing the reader is being asked to
        discount, and a book at 1.1x and a book at 10x should not read the same.
        """
        try:
            cfg = self.spec.config(live_config)
        except Exception:                   # a verdict never raises
            log.exception("could not build %s's config to compare against the "
                          "desk's", self.spec.book_id)
            return ["this book's own economics could not be compared against "
                    "the desk's, so they are treated as unfundable"]
        ceiling = desk_ceiling(live_config)
        out: list[str] = []
        if self.spec.max_cost_per_contract > ceiling:
            out.append(
                f"the desk could not fund this book: it trades up to "
                f"${self.spec.max_cost_per_contract:,.0f} a contract against a "
                f"live ceiling of ${ceiling:,.0f}, which is the lower of "
                f"`max_cost_per_contract` and R2's share of the float. A "
                f"validated strategy the account cannot execute is not a "
                f"validated strategy")
        # `capital` first in this list, because it is the one the file declares
        # untouchable and the one whose ratio also silently scales the drawdown
        # limit the verdict is measured against.
        over = []
        for key in ("capital", "max_cost_per_contract",
                    "max_concurrent_positions", "daily_trading_budget"):
            try:
                mine, desk = float(cfg[key]), float(live_config[key])
            except (KeyError, TypeError, ValueError):
                continue
            if mine > desk:
                ratio = f"{mine / desk:.1f}x" if desk else "against nothing"
                over.append(f"{key} {mine:,.0f} against the desk's "
                            f"{desk:,.0f} ({ratio})")
        if over:
            out.append(
                "this book hands the risk engine economics the live desk does "
                "not have: " + "; ".join(over) + ". The drawdown limit moves "
                "with the first of those -- 30% of this book's own "
                f"${float(cfg.get('capital', self.spec.capital)):,.0f} is "
                f"${0.30 * float(cfg.get('capital', self.spec.capital)):,.0f}, "
                f"against a ${float(live_config['capital']):,.0f} float -- so "
                f"nothing here claims this path was survivable on the real "
                f"account")
        return out


def _signed_money(amount: float) -> str:
    """``+$173.70`` or ``-$76.30``: the sign in front of the dollar sign, always.

    The page writes money one way (S23 of the Shadow-tab fixes): ``-$17.68``, never
    ``$-17.68``.
    """
    return f"{'-' if amount < 0 else '+'}${abs(amount):,.2f}"


@dataclass(frozen=True, slots=True)
class BookStanding:
    """One row of the leaderboard, with the reason behind every number."""

    spec: BookSpec
    metrics: Metrics
    readiness: Readiness
    verdict: Verdict
    verdict_reasons: list[str]
    equity: float
    open_positions: int
    executable_by_the_desk: bool
    """Whether the live float could buy the contracts this book trades.

    ``spec.max_cost_per_contract <= desk_ceiling(config)`` -- see
    :func:`desk_ceiling`. No default, deliberately: a row that could silently
    inherit "yes" is a row that would go on saying yes after the float moved,
    which is the whole failure. The books were sized when the account was
    $5,000; it has been $500 since 2026-09-14, and at that size the desk's
    ceiling is $250 against median candidate costs of $310 for C_middle and
    $418 for B_long.

    A ``False`` here is also a readiness failure -- see
    :meth:`LabBook.readiness` -- so it reaches the verdict and not only the
    row. Both, because the two are read by different people: the failure line
    is what the dashboard shows, and the row is what the leaderboard prints.
    """

    score: float | None = None
    """The Arena's weighted score, or ``None`` below the sample floor.

    `rank` refuses to score a book with fewer than thirty trades, and that is
    the right refusal: a leaderboard mixing a 200-trade record with an 8-trade
    one is worse than no leaderboard, because the eye goes to the top row.
    """

    cleared_live_bar: int = 0
    """How many of this book's trades also cleared the live desk's bar.

    Carried on the row rather than recomputed by the reader, because it is the
    number that says what an explore book's record is worth as evidence about
    the desk. Zero on a book that is not exploring is not a defect -- see
    :attr:`is_exploring`, where the whole record already counts."""

    unjudged_trades: int = 0
    """How many closed trades of this book the row's ``metrics`` leave out.

    S8 (22 Nov 2026). ``metrics`` -- the TRADES and NET columns -- counts only
    the trades taken while the desk could act (L3 or L4); ``equity`` is the whole
    portfolio. This is the count of the difference, from
    :meth:`LabBook.outside_the_judged_set`. 0 is a measurement ("nothing left
    out"), and it is the default so every older call site still builds."""

    unjudged_net: float = 0.0
    """The realised net after fees, in dollars, of those trades.

    For a book with no open position, ``equity - capital - metrics.total_pnl``
    equals this, so the three figures of a Lab row reconcile. An open position's
    mark is NOT in it: this is closed trades only."""

    @property
    def is_exploring(self) -> bool:
        return self.spec.is_exploring

    def summary(self) -> str:
        head = (f"{self.spec.book_id:<9} {self.spec.dte_min:>2}-{self.spec.dte_max:<2}d "
                f"${self.spec.max_cost_per_contract:>6,.0f} cap  "
                f"{self.metrics.n_trades:>3} trades  "
                f"net ${self.metrics.total_pnl:>9,.2f}  "
                f"equity ${self.equity:>9,.2f}")
        if self.unjudged_trades:
            # The bridge between `net` and `equity` on the same line: these
            # trades are in the portfolio and not in the two figures before it.
            head += (f"  [{self.unjudged_trades} "
                     f"trade{'' if self.unjudged_trades == 1 else 's'} outside "
                     f"the judged set, net {_signed_money(self.unjudged_net)}]")
        if self.spec.schedule is not None:
            # Ahead of the bar, because it is the larger qualification: a bar of
            # 0.00 read on its own looks like the loosest book on the board,
            # when in fact the threshold is not what admitted it at all.
            head += (f"  [CLOCK {self.spec.schedule.clock()} "
                     f"{self.spec.schedule.side}, no view]")
        elif self.is_exploring:
            # On the row, not in a footnote. A leaderboard line that does not
            # say the bar was lower is a line that will be read as if it was
            # not.
            head += (f"  [{self.spec.gates} bar {self.spec.bar:.2f}, "
                     f"{self.cleared_live_bar} at the live bar]")
        if not self.executable_by_the_desk:
            # On the row rather than only in the verdict. A leaderboard line
            # that does not say the desk could not buy these contracts is a
            # line that will be read as if it could.
            head += (f"  [${self.spec.max_cost_per_contract:,.0f} a contract, "
                     f"above what the float can fund]")
        if self.score is not None:
            head += f"  score {self.score:.3f}"
        return f"{head}\n{'':11}{self.readiness.summary()}"


@dataclass
class StrategyLab:
    """Runs every book against one shared view, and grades them the same way.

    The lab always fills, unlike the engine, which defaults to ``dry_run``.
    There is no venue to protect: the broker is the internal simulator and the
    money is invented, so refusing to fill would produce a run in which nothing
    was ever learned about anything.
    """

    config: dict
    books: list[LabBook]
    journal: LabJournal
    registry: TrialRegistry | None = None
    chart_cap: float = 1.0
    cycles: int = 0
    """Cycles run **by this process**. See :attr:`cycles_run` for the whole run."""

    spot_trail: SpotTrail = field(default_factory=SpotTrail)
    """The underlying's recent direction, for the exit's trend test.

    The same class `Engine` holds, so the lab's exits consult the same trend the
    live desk does. One implementation and not two, because
    `test_the_lab_and_the_desk_close_on_the_same_predicate` exists precisely
    because a second copy of this predicate drifted once already.
    """

    heartbeat: Heartbeat = field(default_factory=Heartbeat)
    """Per-book, per-cycle outcomes, folded into five-minute rows.

    The component that turns "0 trades" into a diagnosis. See `lab_heartbeat`
    for the taxonomy, the volume arithmetic and why a bucket is five minutes.
    """

    @classmethod
    def build(cls, config: dict, *, specs: tuple[BookSpec, ...] = BOOKS,
              journal_path: Path | None = None,
              registry: TrialRegistry | None = None,
              now: dt.datetime | None = None,
              chart_cap: float = 1.0) -> StrategyLab:
        """Assemble the lab and register every configuration it will try.

        Registration happens here rather than when a book first trades, and the
        difference matters: a configuration that is evaluated and produces
        nothing still counts toward N. Those are exactly the ones a selective
        memory drops, and dropping them turns a search into a discovery.
        """
        lab = cls(config=config, books=[LabBook.build(s) for s in specs],
                  journal=LabJournal(path=journal_path), registry=registry,
                  chart_cap=chart_cap)
        if registry is not None:
            at = now or dt.datetime.now(dt.UTC)
            for spec in specs:
                registry.record(spec.trial(), now=at, outcome="lab",
                                key=spec.trial_key())
        lab.replay()
        return lab

    # ------------------------------------------------------------------ state
    @property
    def n_trials(self) -> int:
        """Configurations ever evaluated, never fewer than the books running."""
        registered = self.registry.n if self.registry is not None else 0
        return max(len(self.books), registered)

    @property
    def cycles_run(self) -> int:
        """Cycles this lab has run across every process, from the journal.

        ``cycles`` is a per-process counter and the supervisor restarts, so
        ``/api/lab`` reported ``cycles: 2`` for a session that had run hundreds
        -- understating the work done, which on a panel whose job is to explain
        an empty leaderboard is the opposite of what it is for.

        Recovered from the heartbeat rows, which are written on a natural key
        and therefore survive the restart. The open bucket is added from this
        process so the current five minutes are not missing from the count.
        """
        written = cycles_recorded(self.journal.rows)
        pending = max((int(r.get("cycles", 0) or 0)
                       for r in self.heartbeat.pending()), default=0)
        # `max` rather than a sum with `cycles`: a replayed journal already
        # contains this process's flushed buckets, so adding the counter would
        # double-count everything written since the start.
        return max(written + pending, self.cycles)

    def book(self, book_id: str) -> LabBook | None:
        return next((b for b in self.books if b.spec.book_id == book_id), None)

    def replay(self) -> int:
        """Rebuild every book from the journal. Pure: places nothing, calls nothing.

        Without this a restart makes the lab forget its positions while the
        journal still records them, and the leaderboard the readiness gate reads
        would then be computed from whatever fraction of the run happened since
        the last crash. The bot restarted six times in four days once, which is
        how that stops being hypothetical.
        """
        applied = 0
        skipped = 0
        for row in self.journal.rows:
            # One bad row must not stop the lab starting.
            #
            # `replay` is called from `build()`, so a raise here dies before the
            # process is up -- and under launchd's KeepAlive that is a
            # crash-loop: die, restart, read the same row, die. The journal is
            # append-only and written from a live loop, so a truncated line is
            # exactly the artefact a crash produces, and it would then prevent
            # recovery from it.
            #
            # Losing one row is a small, visible loss. Losing the history and
            # the ability to start is not.
            try:
                book = self.book(row.get("book", ""))
                if book is None:
                    continue
                if row.get("event") == "open":
                    fill = Fill(occ_symbol=row["occ"], quantity=int(row["quantity"]),
                                price=float(row["entry"]), fees=float(row["fees"]),
                                filled_at=dt.datetime.fromisoformat(row["ts"]),
                                spread_at_fill=row.get("spread"))
                    if book.portfolio.apply_fill(fill, fill_key=row["key"]):
                        book.open_meta[row["occ"]] = dict(row)
                        applied += 1
                elif row.get("event") == "close":
                    # The closing leg's own fee, not zero and not the round
                    # trip's total: the entry fee was already charged by the open
                    # row above, and charging it twice is the same error with the
                    # sign flipped.
                    fill = Fill(occ_symbol=row["occ"], quantity=-int(row["quantity"]),
                                price=float(row["exit"]),
                                fees=float(row.get("exit_fees", 0.0)),
                                filled_at=dt.datetime.fromisoformat(row["ts"]),
                                spread_at_fill=row.get("spread"))
                    if not book.portfolio.apply_fill(fill, fill_key=row["key"]):
                        # The book refused the closing fill, so this round trip
                        # is not one the book took, and grading it would put a
                        # profit on the leaderboard that no position produced.
                        #
                        # Two ways to get here, and neither is evidence. The
                        # `open` row was lost -- a truncated final line, or a
                        # malformed row the loop above skipped -- so
                        # `apply_fill` refuses a sell with nothing open and
                        # leaves cash untouched, while the trade used to be
                        # appended anyway with its full P&L. Or the `close` row
                        # is a duplicate, in which case the trade is already in
                        # the list from the first one and appending counts it
                        # twice.
                        #
                        # Recorded, never raised: the count is logged below so
                        # the leaderboard being short is readable rather than
                        # silent.
                        skipped += 1
                        log.warning("lab close row not graded, its opening fill "
                                    "was refused: %s", str(row)[:120])
                        continue
                    applied += 1
                    book.trades.append(_trade_from_row(row))
                    book.open_meta.pop(row["occ"], None)
            except Exception as exc:
                skipped += 1
                log.warning("lab journal row skipped (%s): %s",
                            type(exc).__name__, str(row)[:120])
        if skipped:
            log.error("%d journal row(s) could not be replayed and were "
                      "skipped; the leaderboard is short by that much", skipped)
        return applied

    # ------------------------------------------------------------------ cycle
    def run_cycle(self, view: MarketView, *, now: dt.datetime | None = None,
                  capability_level: str | None = None) -> dict:
        """One tick of every book against one view.

        Exits run before entries in every book, and they run whatever the
        entries do, because a budget or a trade-count limit exists to restrain
        *new* risk and closing is how risk is reduced. Refusing to close a
        position because the day's limit was reached is how a small loss becomes
        the whole position.

        ``capability_level`` is the ladder's declared level for this cycle --
        ``"L4"`` through ``"L0"``. Below L3 no book may **open**; every book
        still closes, which is the same asymmetry the paragraph above describes
        and the same one `health.may_close` encodes. It is written onto every
        entry taken, so a round trip carries the state of the system that took
        it into the readiness gate, and a degraded fortnight can be subtracted
        from a verdict instead of being read as a market.

        ``None`` means the caller did not state a level, and that is **not**
        read as healthy: entries proceed exactly as they did before this
        argument existed -- there was no gate at all until now, so refusing here
        would be a new refusal on a fact nobody supplied -- but the trade is
        stamped ``""`` and the readiness gate then declines to count it. The
        cost of an unwired caller is therefore a lab that collects no gradeable
        evidence, which is loud, rather than a lab that grades an outage, which
        is silent.

        Never raises. A failing book is recorded and the others continue, for
        the same reason a failing stage never stops the trading cycle.
        """
        at = now or view.now
        self.cycles += 1
        self.spot_trail.note(view.snapshot.spot if view.snapshot else None, at)
        # LAB-CORE-6. `view.marks`, not the raw `q.mid`: `build_view` runs
        # `shift_marks` unconditionally for every caller, the lab included
        # (see `MarketView.marks`'s own docstring), so a corrected value is
        # already sitting there for every quote that has a mid -- and a
        # ``"recorded"`` mark's value *is* that mid, so nothing changes for a
        # book with no correction to apply. Trading on the raw mid instead
        # measured the desk fills a stop kinder than the venue would: the
        # trigger and the fill were on different clocks, which is the failure
        # `exit_limit`'s own docstring is written around.
        marks = {sym: m.value for sym, m in view.marks.items()}
        report: dict = {"at": at, "books": {}}
        level = _capability(capability_level)
        for book in self.books:
            # LAB-CORE-6. Bound before this book's exits and entries run, so
            # `LabBook.corrected_marks` -- what its broker's fill price reads
            # -- sees this cycle's view rather than a stale or absent one.
            book._view = view
            # Made before the try, so a book that raises still has a beat to
            # record. A failing book that vanished from the heartbeat would be
            # the exact silence this record exists to end.
            beat = BookBeat(book_id=book.spec.book_id, bar=book.spec.bar)
            try:
                closed = self._run_exits(book, view, marks, at)
                opened = self._run_entries(book, view, marks, at, beat=beat,
                                           capability_level=level)
                beat.opened, beat.closed = len(opened), len(closed)
                if opened:
                    beat.record("traded", f"opened {len(opened)}")
                elif closed:
                    beat.record("exited", f"closed {len(closed)}")
            except Exception as exc:                       # never stops the lab
                log.exception("lab book %s failed this cycle", book.spec.book_id)
                beat.record("error", f"{type(exc).__name__}: {exc}")
                report["books"][book.spec.book_id] = {"error": f"{type(exc).__name__}: {exc}"}
                continue
            finally:
                # In `finally` rather than after the body, so the error path
                # records too. `_beat` never raises; see its own note.
                self._beat(book, beat, at)
            report["books"][book.spec.book_id] = {
                "opened": opened, "closed": closed,
                "outcome": beat.outcome, "why": beat.why,
                "open_positions": len(book.portfolio.open_positions),
                "equity": round(book.equity(marks), 2),
            }
        return report

    def _beat(self, book: LabBook, beat: BookBeat, at: dt.datetime) -> None:
        """Fold one book's outcome into the heartbeat and write closed buckets.

        Never raises, whatever the journal does. This is the record of why
        nothing happened; it must not become a reason nothing happens.
        """
        try:
            for row in self.heartbeat.record(beat, at, gates=book.spec.gates):
                self.journal.append(row)
        except Exception:
            log.exception("lab heartbeat not recorded for %s; this cycle will "
                          "be missing from the diagnosis", book.spec.book_id)

    def flush_heartbeat(self) -> int:
        """Close and write every open bucket. Returns how many rows were written.

        For a shutdown or a one-shot run. Without it a ``--once`` evaluation and
        the last bucket of a session are never written, and a session whose
        final five minutes are absent reads as a lab that stopped early --
        which is the misreport, in miniature.
        """
        n = 0
        try:
            for row in self.heartbeat.flush():
                if self.journal.append(row):
                    n += 1
        except Exception:
            log.exception("lab heartbeat flush failed")
        return n

    def _run_exits(self, book: LabBook, view: MarketView,
                   marks: dict[str, float], at: dt.datetime) -> list[str]:
        """Close what the shared rules say to close, at this book's thresholds."""
        rules = book.spec.exit_rules()
        closed: list[str] = []
        for pos in list(book.portfolio.open_positions):
            quote = view.quote(pos.occ_symbol)
            meta = book.open_meta.get(pos.occ_symbol, {})
            expiry = _expiry_of(quote, pos.occ_symbol)
            mark = marks.get(pos.occ_symbol)
            # Shared between the trigger and the limit, and it must be: see
            # `exit_limit`'s own docstring for the incident where the two used
            # different bases and a stop that had fired could never fill.
            sellable = sellable_mark(mark, quote)
            decision = should_exit(
                now=at, entry_price=pos.avg_cost, mark=mark,
                # The same predicate the desk closes on, identically to
                # `engine.py`. The lab passed `exit_limit`'s half of
                # `sellable_mark` and dropped the trigger half, so `should_exit`
                # took its documented fallback and measured every lab stop on
                # the **mid** while the live desk measures it on the bid -- a
                # stop that fires later by exactly half a spread, a median 0.88%
                # of entry and p90 1.39%. The dollar effect is tiny (231 of
                # 139,000 replayed decisions moved, $0.02 a position), which is
                # precisely why nobody would ever have found it as a
                # discrepancy: what it cost is that a lab book's win rate and
                # the desk's were not measured under the same stop rule, on the
                # one comparison the funding decision rests on.
                #
                # `sellable_mark`'s own docstring names this file as the reason
                # it lives beside `should_exit` rather than inside the engine,
                # and `test_the_lab_and_the_desk_close_on_the_same_predicate`
                # now reads both call sites rather than trusting that sentence.
                sellable=sellable,
                # The trend half of the same predicate. The engine consults the
                # underlying's recent direction before selling a position purely
                # because the clock ran out, and a lab that did not would grade
                # a different exit rule than the one that trades -- the exact
                # discrepancy the stop's price basis already cost this file once.
                # One `SpotTrail` class serves both so there is no second copy
                # to drift.
                occ_symbol=pos.occ_symbol,
                trend=self.spot_trail.trend(at),
                opened_at=pos.opened_at or at, expiry=expiry,
                theta=quote.theta if quote else None, rules=rules,
                # DESIGN-live-trail-2026-09-28.md is the live engine's own
                # feature (section: out of scope names the research replay,
                # never the lab), so these are the literal values
                # `should_exit` already assumed at every call site before
                # this parameter pair existed -- no trail, never sized.
                # Passed explicitly, rather than left to their defaults,
                # only so `test_the_lab_and_the_desk_close_on_the_same_
                # predicate` keeps reading this site as declining the same
                # keyword the desk was handed, rather than as a site that
                # fell behind it.
                trail_stop=None, trail_sized_this_cycle=False,
                # QUICK-PROFIT-2: the two facts the quick-profit tier reads, passed for the
                # same structural reason as the pair above. A lab book's `ExitRules` carry no
                # tier, so neither can change a lab decision; they are the lab's own quote's
                # per-contract age on the book it is judging and the bid that book printed,
                # the same two things the engine hands over.
                quote_age_s=(view.snapshot.quote_age_for(
                                 quote, unstamped_scope="whole_book")
                             if quote is not None else None),
                printed_bid=(quote.bid if quote is not None else None),
                # STACK-1: the loser cut's peak. A lab book's ``ExitRules`` carry no cut
                # (``loser_cut_enabled`` is False), and a lab book keeps no recorded bid path
                # to establish one from, so ``None`` -- unknown, never zero -- is the literal
                # truth, passed for the same structural reason as the keywords above.
                peak_bid=None,
                # PROFIT-TURN (13 Oct 2026): the give-back rung's verdict and the chart-reading
                # exit's verdict. A lab book's ``ExitRules`` carry neither (``giveback_enabled``
                # is False and ``trend_mode`` is "off"), and a lab book keeps no per-lot bid path
                # for the one nor a 1-minute bar book for the other, so ``None`` -- unknown, never
                # zero -- is the literal truth, passed for the same structural reason as the
                # keywords above: so the desk's call and the lab's stay one predicate.
                giveback=None, trend_verdict=None,
                # MACD-RSI (18 Oct 2026): the indicator exit's verdict. A lab book's ``ExitRules``
                # carry no such switch (``macd_rsi_exit_enabled`` is False) and a lab book has no
                # MACD/RSI lots, so ``None`` -- no verdict -- is the literal truth, passed for the
                # same structural reason as the keywords above.
                macd_rsi_exit=None)
            if not decision.should_close:
                continue
            if quote is None:
                if decision.reason == ExitReason.EXPIRY:
                    # LAB-CORE-1. Past its own expiry with no quote to price
                    # it, which is the position never coming back: no later
                    # cycle will ever see this contract in a snapshot again.
                    # Left as "stuck" forever, this position sat open at cost
                    # (`Portfolio.equity` falls back to `avg_cost` for an
                    # unmarked position), never in `book.trades`, holding one
                    # of R15's slots for the rest of the run. Settled here
                    # instead, at $0.00 -- the conservative reading CLAUDE.md 2
                    # requires ("a conservative assumption that is stated,
                    # never an optimistic one that is silent"): the contracts
                    # that vanish from a snapshot first are the delisted and
                    # the deep out-of-the-money, so a total loss is the honest
                    # default for one this file cannot re-price.
                    self._settle_unpriceable_expiry(book, pos, meta, at, decision)
                    closed.append(f"{pos.occ_symbol} settled expired, no quote")
                    continue
                # LAB-CORE-10. Bucketed like `_record_skip`/`_record_rejection`
                # rather than keyed on the minute: an unclosable position that
                # is not (yet) past expiry re-fires this branch every cycle for
                # as long as the quote stays missing, and a minute key wrote
                # one journal row per book per minute forever on an append-only
                # log the disk has no room for.
                self.journal.append({
                    "key": f"{book.spec.book_id}|stuck|{pos.occ_symbol}|{self._example_key(at)}",
                    "event": "stuck", "book": book.spec.book_id,
                    "ts": at.isoformat(), "occ": pos.occ_symbol,
                    "reason": decision.describe()})
                continue
            intent = OrderIntent(
                legs=[Leg(quote=quote, side=Side.SELL)], quantity=abs(pos.quantity),
                limit_price=exit_limit(quote, decision.urgency, sellable=sellable),
                submitted_at=at,
                meta={"exit": True, "reason": str(decision.reason)})
            order = book.broker.submit(
                intent, f"{book.spec.book_id}|exit|{pos.occ_symbol}|{at:%Y%m%dT%H%M}")
            if not order.fills:
                # LAB-CORE-0. A resting or refused exit is a real problem, not
                # a skip: the position is carried through the flatten and
                # overnight, at cost, with nothing in the journal to say an
                # exit was ever attempted. Bucketed like the "stuck" row above,
                # for the same reason.
                self.journal.append({
                    "key": f"{book.spec.book_id}|exit_rejected|{pos.occ_symbol}|{self._example_key(at)}",
                    "event": "exit_rejected", "book": book.spec.book_id,
                    "ts": at.isoformat(), "occ": pos.occ_symbol,
                    "reason": order.reject_reason or decision.describe()})
                continue
            entry_price, quantity = pos.avg_cost, abs(pos.quantity)
            book.portfolio.apply_order(order)
            fill = order.fills[0]
            trade = LabTrade(
                book_id=book.spec.book_id, occ_symbol=pos.occ_symbol,
                opened=(pos.opened_at or at).astimezone(ET).date(),
                opened_at=pos.opened_at or at, closed_at=at,
                entry_price=entry_price, exit_price=fill.price, quantity=quantity,
                fees=float(meta.get("fees", 0.0)) + order.total_fees,
                exit_fees=order.total_fees,
                friction=float(meta.get("friction", 0.0)),
                # LAB-CORE-3: the exit leg's own spread, so a replay can charge
                # the exit half of friction exactly as the live cycle did. See
                # `LabTrade.exit_spread`.
                exit_spread=fill.spread_at_fill,
                held_hours=trading_hours_between(pos.opened_at or at, at),
                exit_reason=str(decision.reason), dte=int(meta.get("dte", 0)),
                delta=float(meta.get("delta", 0.0)),
                carried_by=str(meta.get("carried_by", "unknown")),
                confidence=float(meta.get("confidence", 0.0)),
                unusual=bool(meta.get("unusual", False)),
                repriced_theo=meta.get("theo"),
                # From the open row, not from the spec: the bar the trade
                # actually cleared is the one that was in force when it was
                # opened, and reading today's spec would relabel yesterday's
                # record every time the profile changed.
                act_threshold=float(meta.get("act_threshold", 0.0) or 0.0),
                gates=str(meta.get("gates", "live")),
                # From the open row for the same reason the bar is: what
                # triggered the entry is a fact about the entry, and reading
                # today's spec would relabel yesterday's record the moment a
                # book gained or lost a schedule.
                trigger=str(meta.get("trigger", "signal")),
                scheduled_at=str(meta.get("scheduled_at", "")),
                # From the open row, like the bar and the trigger: the level
                # that matters is the one the *belief* was formed at, not the
                # one the exit happened to run under. A position opened at L4
                # and closed at L1 is a healthy observation whose exit was
                # awkward; reading the closing cycle's level would throw it away
                # and, worse, would keep an entry taken during an outage that
                # happened to close after the recovery.
                capability_level=_capability(meta.get("capability_level", "")),
            )
            book.trades.append(trade)
            book.open_meta.pop(pos.occ_symbol, None)
            self.journal.append(trade.row())
            closed.append(f"{pos.occ_symbol} {decision.describe()}")
        return closed

    def _settle_unpriceable_expiry(self, book: LabBook, pos, meta: dict,
                                   at: dt.datetime, decision) -> None:
        """Close a position that expired with no quote to sell it against.

        LAB-CORE-1. No venue is involved -- the lab's broker is the internal
        simulator -- and `SimulatedBroker.submit` refuses an order with no
        two-sided quote, so the ordinary sell path (`_run_exits` above) can
        never reach this contract. Settled directly through
        :meth:`Portfolio.apply_fill`, at $0.00: unknown is not zero everywhere
        else in this repository, but a settlement value is not a market
        reading, and $0.00 is the stated, conservative assumption for a
        contract that has dropped out of every snapshot past its own expiry --
        never the optimistic one of leaving it marked at cost forever.
        """
        quantity = abs(pos.quantity)
        fill = Fill(occ_symbol=pos.occ_symbol, quantity=-pos.quantity,
                    price=0.0, fees=0.0, filled_at=at, spread_at_fill=None,
                    venue="simulator")
        key = f"{book.spec.book_id}|expire|{pos.occ_symbol}|{at:%Y%m%dT%H%M}"
        if not book.portfolio.apply_fill(fill, fill_key=key):
            log.error("lab %s could not settle expired %s; left open",
                      book.spec.book_id, pos.occ_symbol)
            return
        trade = LabTrade(
            book_id=book.spec.book_id, occ_symbol=pos.occ_symbol,
            opened=(pos.opened_at or at).astimezone(ET).date(),
            opened_at=pos.opened_at or at, closed_at=at,
            entry_price=pos.avg_cost, exit_price=0.0, quantity=quantity,
            fees=float(meta.get("fees", 0.0)), exit_fees=0.0,
            friction=float(meta.get("friction", 0.0)),
            held_hours=trading_hours_between(pos.opened_at or at, at),
            exit_reason=str(decision.reason), dte=int(meta.get("dte", 0)),
            delta=float(meta.get("delta", 0.0)),
            carried_by=str(meta.get("carried_by", "unknown")),
            confidence=float(meta.get("confidence", 0.0)),
            unusual=bool(meta.get("unusual", False)),
            repriced_theo=meta.get("theo"),
            act_threshold=float(meta.get("act_threshold", 0.0) or 0.0),
            gates=str(meta.get("gates", "live")),
            trigger=str(meta.get("trigger", "signal")),
            scheduled_at=str(meta.get("scheduled_at", "")),
            capability_level=_capability(meta.get("capability_level", "")),
        )
        book.trades.append(trade)
        book.open_meta.pop(pos.occ_symbol, None)
        self.journal.append(trade.row())

    def _run_entries(self, book: LabBook, view: MarketView,
                     marks: dict[str, float], at: dt.datetime,
                     *, beat: BookBeat | None = None,
                     capability_level: str = "") -> list[str]:
        """Score, gate and fill this book's candidates.

        The hard constraints run first, in `MarketView.affordable`, and the
        account state is rebuilt for every candidate rather than once for the
        cycle: cash and the day's friction move as orders fill, and a single
        snapshot of account state once let six orders through on a budget with
        room for fewer.

        ``beat`` is the cycle's heartbeat for this book, and every early return
        below writes an outcome into it before taking. That is the whole point
        of it existing: each of these returns used to be indistinguishable from
        the others and from the lab never having run at all. It is optional so
        that a caller evaluating one book -- a test, a dry run -- need not
        construct one, and the returned list is unchanged either way.
        """
        beat = beat if beat is not None else BookBeat(book_id=book.spec.book_id,
                                                      bar=book.spec.bar)
        if not _may_open(capability_level):
            # The ladder, before anything else, because at L2 and L1 the
            # question is not which contract but whether this system is in a
            # state to form a belief at all.
            #
            # `_run_lab` is gated on `may_close`, which health.py grants to L4,
            # L3, L2_DEFENSIVE and L1_FROZEN. That is right for exits -- closing
            # is how risk is reduced -- but `run_cycle` runs entries too, and
            # they had no ladder gate of any kind. So on the cycle the kill
            # switch fires, and on the cycle an open position cannot be priced,
            # the desk refused every entry and recorded the refusal as an outage
            # while all 24 books opened against whatever marks were left. On
            # 2026-09-09 `yahoo_chain` read dead on 21 consecutive cycles; one
            # step worse is L2, and thirty round trips taken in one degraded
            # fortnight is a readiness verdict about a broken feed.
            #
            # Recorded as `refused` because that is the outcome taxonomy
            # `lab_heartbeat` publishes and a book that simply went quiet here
            # would be indistinguishable from one with no candidates. Exits have
            # already run this cycle and are untouched.
            beat.record("refused",
                        f"the capability ladder is at {capability_level}: the "
                        f"desk may manage and exit only, so no book may open")
            return []
        if not view.rows:
            beat.record("no_chain", "the view carried no contract rows at all")
            return []
        rules = book.spec.exit_rules()
        if too_late_to_open(at, rules):
            # Exits ran first in this same cycle, so anything opened now is sold
            # by the next tick for SESSION_END. A round trip of spread to hold a
            # contract for under twenty minutes is churn, and it would fill the
            # journal with outcomes the clock decided rather than the thesis.
            beat.record("flatten",
                        f"inside the flatten window for a "
                        f"{book.spec.max_hold_hours:.1f}h hold; exits still ran")
            return []
        schedule = book.spec.schedule
        if schedule is not None:
            # The clock, before anything expensive. A scheduled book is absent
            # for about 380 of the session's 390 minutes by design, and running
            # the funnel for it on every one of those cycles would be the waste
            # `MarketView` exists to remove -- twelve books filtering 900 rows
            # apiece for a decision the calendar already made.
            #
            # Both refusals are *recorded*, and they are recorded separately.
            # "This book fires at 09:46 and it is 11:04" and "this book fired at
            # 09:47 and has had its entry" are different facts, and a book that
            # wrote neither would be indistinguishable from one that has stopped
            # working -- a clean exit is a failure, and nothing raises.
            day = at.astimezone(ET).date()
            if not schedule.is_open(at):
                window = schedule.window(day)
                when = (f"{window[0]:%H:%M}-{window[1]:%H:%M} ET"
                        if window else
                        "no window at all on this session, which is shorter "
                        "than its declared minute")
                # The *window*, and deliberately not the current time. The
                # heartbeat counts these sentences, so a reason carrying the
                # clock is a different string on every cycle: 71 off_schedule
                # cycles produced 71 distinct reasons, none of which ever
                # reached `most_common(3)`, and the bucket reported the four
                # flatten cycles as the book's commonest reason instead. The
                # current time is already on the row's `ts` and in the bucket
                # key; what is not recoverable from those is which window the
                # book was waiting for.
                beat.record("off_schedule",
                            f"outside this book's entry window ({when})")
                return []
            if book.fired_on(day):
                beat.record("already_fired",
                            f"inside the window, and this book has already "
                            f"taken its one entry for {day}; one a session is "
                            f"what keeps its observations from being one "
                            f"session sampled repeatedly")
                return []
        cfg = book.spec.config(self.config)
        rows = view.affordable(
            config=cfg, max_cost=min(book.spec.max_cost_per_contract,
                                     book.spec.capital * cfg["max_position_fraction"]),
            dte_min=max(book.spec.dte_min, _MIN_DTE_FLOOR), dte_max=book.spec.dte_max,
            delta_min=cfg["single_leg_delta_min"], delta_max=cfg["single_leg_delta_max"])
        beat.candidates = len(rows)
        if not rows:
            beat.record("no_candidate",
                        f"no contract at {book.spec.dte_min}-{book.spec.dte_max} "
                        f"days under ${book.spec.max_cost_per_contract:,.0f} "
                        f"cleared the liquidity gate and the delta band")
            return []
        # This book's own direction, not the desk's. `conviction` is the
        # control: the desk's reading combined by the desk's rule, but under
        # this lab's `chart_cap`, which is not the desk's cap with money at
        # risk -- see `lab_signals.conviction`.
        reading = reading_for(view, book.spec.signal, invert=book.spec.invert,
                              chart_cap=self.chart_cap,
                              side=schedule.side if schedule else None)
        if reading is None:
            # The commonest outcome by far, and the one that was never written
            # down. Measured on the live chain 2026-09-14 15:07 ET with 302 real
            # news clusters: `view.reading` was None and all twelve books
            # returned here, so every threshold below was irrelevant. A lab that
            # records nothing on this path cannot tell that from not running.
            beat.record("no_signal", _no_view_reason(view, book.spec))
            return []

        # Only the side that expresses this book's view, and this is a hard
        # constraint applied BEFORE scoring rather than a preference inside it.
        #
        # `_run_entries` buys every actionable signal -- `Side.BUY`, always --
        # because a book expresses "down" by buying a put. Nothing enforced the
        # pairing. The only thing keeping a put out of an "up" book was
        # `_flow_factor`, which returns 0.35 for "a P does not express a up
        # view": a penalty, not a blocker. At the old 0.55 bar that penalty
        # happened to be fatal, so the bug was invisible; at an exploring bar it
        # is not. Measured through this method on the test chain the moment the
        # bar moved to 0.30: `C_middle` and `C_middle_inv` both held calls AND
        # puts, so a rule and its mirror took the same sides and the pair --
        # the thing that makes an inverted book interpretable -- measured
        # nothing.
        #
        # Rank only what you can buy. A contract this book would never express
        # its view with is not a candidate whose slot a tradeable one should
        # lose, and a 0.35 multiplier is not a gate.
        want = "C" if reading.direction == "up" else "P"
        rows = [r for r in rows if r.right == want]
        beat.candidates = len(rows)
        if not rows:
            beat.record("no_candidate",
                        f"the rule reads {reading.direction}, and no {want} in "
                        f"{book.spec.dte_min}-{book.spec.dte_max} days cleared "
                        f"the gates")
            return []

        # The chart is a second evidence path for the CONTROL book only.
        #
        # `score_contract` makes the reading it is given the news path and, when
        # a regime is supplied, appends `chart_path` as a second independent
        # one; `combine_paths` then takes the stronger. The lab's own signals
        # emit a floor of 0.20 (`lab_signals._FLOOR`) while `chart_path` scores
        # at least 0.56 whenever the chart has a direction at all -- so passing
        # the chart to every book meant the chart won every time, and every book
        # expressed it.
        #
        # Measured on 2026-09-08 through this method, at RSI 90 with the MACD
        # histogram crossed down: all twelve books bought the same call, all
        # four mirror pairs took the same side, and `E_meanrev` -- "sell
        # overbought" -- bought a call. Twelve arms running one strategy is not
        # a comparison, and a fortnight of it would have measured nothing.
        #
        # For a chart-derived signal it is worse than dilution: the book's
        # reading and `chart_path` are two readings of the same instrument, so
        # counting them as independent paths is the double count the conviction
        # model exists to avoid.
        #
        # No book gets it, including the control, and that is deliberate on a
        # second count: `build_view` already resolves news, then structure, then
        # the chart, so `view.reading` may itself *be* the chart read. Passing
        # the chart again would then count one instrument twice even for the
        # control. The live desk has the same shape and guards only the
        # *factor* (`"chart" in carried_by -> reg = 1.0`), not the path.
        #
        # Keeping it for the control alone was tried and is worse: `C_middle`
        # and `C_middle_inv` would then differ in two ways at once -- direction
        # and whether a chart path exists -- so they would not trade the same
        # cycles and the mirror would stop being interpretable. Inverting the
        # reading and then letting the chart override it back is not a mirror
        # at all; measured, the inverted control took the same side as its
        # parent.
        #
        # So the control book is "the desk's conviction reading, scored on its
        # own evidence". That is the right control for comparing signals, and
        # it is no longer bit-identical to the live desk, which is stated here
        # rather than left to be discovered.
        bar = book.spec.bar
        signals = rank_contracts(rows, reading, regime=None,
                                 data=view.accuracy, chart_cap=self.chart_cap,
                                 act_threshold=bar)
        signals = apply_volatility(signals, view.vols, act_threshold=bar)
        if book.spec.dte_aware:
            signals = _reorder_by_reachability(signals, view, book.spec)

        beat.scored = len(signals)
        beat.actionable = sum(1 for s in signals if s.is_actionable)
        beat.best_confidence = max((s.confidence for s in signals), default=None)
        if not beat.actionable:
            # "Did not qualify", and now it says by how much. A book reporting
            # zero trades beside a best score of 0.395 against a 0.30 bar is a
            # different diagnosis from the same zero beside a best of 0.12, and
            # the panel could make neither.
            best = beat.best_confidence
            beat.record(
                "below_bar",
                f"{len(signals)} contracts scored, best "
                f"{best:.3f} against a {bar:.2f} bar"
                if best is not None else
                f"{len(signals)} contracts scored and none reached "
                f"the {bar:.2f} bar")

        # The LIVE underlying, read once for the cycle, and never the book's
        # own spot.
        #
        # `reprice` is "stale surface, LIVE spot" -- its own docstring says so
        # -- and this call site passed `view.snapshot.spot`, which
        # `data/chain.py` documents as "derived from the option book by
        # put-call parity and therefore **exactly as old as the book -- 900
        # seconds**". Nasdaq's implied volatilities are solved from its own
        # mids at its own spot, so repricing that book at that same spot is an
        # identity: `theo` came back equal to the mid. Measured over every
        # entry this bot has ever made, the median |theo - book mid| was
        # **$0.031 a contract**, max $0.98 -- against the ~$103 of error the
        # module says a 15-minute-stale quote carries. With the band centred on
        # the stale mid, `marketable_limit`'s "the market is asking more than
        # this is worth" refusal was arithmetically unreachable.
        #
        # `correction_spot`, not `underlying_last`: a source that has measured
        # its own underlying as delayed as its book cannot contribute a live
        # spot whatever the two numbers happen to be. When it is None the
        # candidate is refused rather than falling back to `snapshot.spot` --
        # an unpriceable contract is refused, which is what the rest of this
        # system already does with one, and the alternative is the silent
        # fallback that produced the defect.
        live_spot = view.snapshot.correction_spot
        opened: list[str] = []
        held = {p.occ_symbol for p in book.portfolio.open_positions}
        for sig in signals:
            if not sig.is_actionable:
                continue
            if sig.row.occ_symbol in held:
                # One position per contract. Found on the live chain
                # 2026-09-08: book B bought TSLA261009C00385000 at 14:19 and
                # again at 14:20, giving a two-lot position whose `avg_cost` was
                # a blend of two entries while `open_meta` -- keyed by symbol --
                # had been overwritten by the second, so the closed trade
                # carried the first entry's price beside the second entry's
                # confidence, days to expiry and repriced value. That is not a
                # trade record, it is two trades averaged into one and then
                # labelled with half of each.
                #
                # R15 does not catch it: it counts distinct open positions, and
                # adding to one does not create another. The lab refuses instead
                # of averaging, because a book whose outcomes cannot be
                # attributed to the belief that opened them has nothing the
                # readiness gate can grade.
                continue
            quote = view.quote(sig.row.occ_symbol)
            if quote is None or quote.mid is None:
                continue
            friction = quote.round_trip_friction()
            if friction is None:
                continue
            if live_spot is None:
                # One exemplar and then stop: this refusal is a property of the
                # snapshot, not of the contract, so every remaining candidate
                # would write the same row. A book that goes quiet for this
                # reason has to be readable as that rather than as a book with
                # no candidates -- Cboe won 146 of 852 snapshots on one measured
                # day and declares its underlying as delayed as its own book.
                why = (view.snapshot.correction_unavailable_reason
                       or f"{view.snapshot.source} offers no live underlying")
                self._record_skip(book, sig, "no_live_spot", at, detail=why)
                beat.record("refused",
                            f"no live underlying to price against, so fair "
                            f"value cannot be computed: {why}")
                break
            # Priced exactly the way the live proposer prices: repriced against
            # the volatility surface, then the limit that actually reaches the
            # market. Taking the ask instead would have been more pessimistic on
            # price and less faithful on fills -- measured on the live chain
            # 2026-09-08, 54 of 60 candidates fill at the repriced limit and 6
            # rest, so a lab paying the ask would trade six contracts the live
            # bot never gets and would never record a resting order. The
            # difference between a book and the bot has to be the strategy, not
            # the plumbing.
            repriced = reprice(quote, surface=view.surface, live_spot=live_spot,
                               asof=view.asof, staleness_s=view.snapshot.data_age_s,
                               now=view.now)
            limit = repriced.marketable_limit("buy") if repriced else None
            if limit is None:
                # The market is asking above fair value, or the surface has no
                # volatility for this contract. Recorded rather than skipped
                # silently: the veto is not rare and it is not evenly spread.
                # Measured on the same chain at 09:45 ET, minutes after the open,
                # it refused all 60 of the busiest candidates -- Cboe was
                # publishing 32.03% implied volatility for a quote whose own mid
                # implied 51.6%, so the theo came out at $3.20 against a
                # $4.80/$4.85 market -- and by 10:10 the median gap was -1.1% and
                # it refused none of 170. A book that goes quiet for the first
                # half hour of every session should be readable as that, not as
                # a book that had no candidates.
                self._record_skip(book, sig, "repricer", at)
                beat.record("refused", "the repricer refused the offer: the "
                                       "market is asking above fair value")
                continue
            # The target R6 gates on is the one the exit rules will actually
            # take, not `friction * 10` restated as a target so the rule can
            # pass itself. Written out, R6 then says
            # ``target_fraction * mid >= 10 * spread``, which is
            # ``spread_fraction <= target_fraction / 10``: at most 5% of mid for
            # book A's 50% target, 3.5% for C's 35% and 2.5% for B's 25%. A
            # book taking a smaller profit has to pay a proportionally smaller
            # spread to reach it, which is the cost rule doing real work rather
            # than agreeing with itself.
            intent = OrderIntent(
                legs=[Leg(quote=quote, side=Side.BUY)], quantity=1,
                limit_price=limit, submitted_at=at,
                profit_target=book.spec.target_fraction * limit * 100.0,
                # The same worse-of the live path uses, so a backtest and
                # a session gate on the same number. Recorded books carry
                # no vendor stamp, so this is `data_age_s` on every row of
                # every book on disk today -- and stops being so silently
                # the moment one does.
                quote_age_s=view.snapshot.quote_age_for(quote),
                meta={"confidence": sig.confidence, "carried_by": sig.carried_by,
                      "repriced": {quote.occ_symbol: repriced.theo}})
            account = self._account_state(book, marks, at)
            decision = evaluate(intent, RuleContext(
                account=account, config=cfg, now=at, asof=at.astimezone(ET).date()))
            if not decision.allowed:
                self._record_rejection(book, sig, decision, at)
                codes = sorted(set(decision.reason_codes))
                beat.codes = tuple(sorted({*beat.codes, *codes}))
                beat.record("refused",
                            "the risk rules refused it: " + ", ".join(codes))
                continue
            order = book.broker.submit(
                intent,
                f"{book.spec.book_id}|open|{sig.row.occ_symbol}|{at:%Y%m%dT%H%M}")
            if not order.fills:
                # A resting order, and it must be recorded. The repriced limit
                # is the mid plus a quarter of the spread, rounded up a tick,
                # while the simulator fills a buy at the ask -- so the limit
                # lands short exactly when a quarter of the spread is a tick or
                # more, which is a spread of four ticks or wider. Measured on
                # the live chain 2026-09-08, 54 of 60 candidates filled and 6
                # rested; one that rested was a $8.90/$9.10 quote whose limit
                # came out at $9.05. A book whose orders all rest looks exactly
                # like a book with no candidates, and the difference is the
                # whole diagnosis.
                self._record_skip(book, sig, "rested", at,
                                  detail=f"limit {limit:.2f} vs ask {quote.ask:.2f}")
                beat.record("refused",
                            f"the order rested: limit {limit:.2f} against a "
                            f"{quote.ask:.2f} ask")
                continue
            if book.portfolio.apply_order(order) == 0:
                # The broker returned an order it had already filled. The
                # idempotency key is per minute and the lab can tick faster than
                # that, so the same intent is resubmitted and correctly refused.
                # The book is unchanged either way; without this the cycle report
                # counted it as a second entry, which is the duplicate the key
                # exists to keep out of the record.
                continue
            held.add(sig.row.occ_symbol)
            fill = order.fills[0]
            row = {
                "key": f"{book.spec.book_id}|open|{sig.row.occ_symbol}|{at:%Y%m%dT%H%M}",
                "event": "open", "book": book.spec.book_id, "ts": at.isoformat(),
                "occ": sig.row.occ_symbol, "entry": fill.price,
                "quantity": abs(fill.quantity), "fees": order.total_fees,
                "friction": friction, "spread": fill.spread_at_fill,
                "dte": sig.row.dte, "delta": quote.delta,
                "confidence": sig.confidence, "carried_by": sig.carried_by,
                "unusual": sig.row.occ_symbol in view.unusual,
                "theo": repriced.theo, "limit": limit,
                "spot": view.snapshot.spot,
                # Both spots, because `theo` means nothing without the price it
                # was struck at. The book's parity spot and the live print are
                # different numbers -- on 2026-09-14 they were 367.47 and
                # 360.83, $6.64 apart inside one intent -- and a row carrying
                # only one of them cannot be read back to say which.
                "live_spot": live_spot,
                # The bar this entry cleared, written on the entry. Provenance
                # travels with the result, and a threshold is provenance: the
                # same confidence is different evidence at 0.30 and at 0.44.
                "act_threshold": bar, "gates": book.spec.gates,
                # What decided the entry, written on the entry. A bar of 0.00
                # on a scheduled book is not a loose threshold that happened to
                # be cleared, it is a book whose threshold is not the gate --
                # and a row that recorded only the bar could not say which.
                "trigger": book.spec.trigger,
                "scheduled_at": (book.spec.schedule.clock()
                                 if book.spec.schedule else ""),
                # The state of the system that took this entry, written on the
                # entry. An outage is not a market condition, and the only place
                # that fact can be recovered from afterwards is the row: the
                # ladder's level is a property of the cycle, and by the time the
                # trade is graded the cycle is long gone. `""` when the caller
                # did not state one, which the gate reads as "not known to be
                # healthy" rather than as L4.
                "capability_level": capability_level,
            }
            book.open_meta[sig.row.occ_symbol] = row
            self.journal.append(row)
            opened.append(f"{sig.row.occ_symbol} @ {fill.price:.2f}")
            if len(opened) >= MAX_OPENS_PER_CYCLE:
                # One per cycle. See MAX_OPENS_PER_CYCLE: the remaining slots
                # are not lost, they are spent on later cycles against later
                # readings, which is what makes them separate observations.
                break
        return opened

    def _account_state(self, book: LabBook, marks: dict[str, float],
                       at: dt.datetime) -> AccountState:
        """Rebuilt for every candidate, from marks built once for the cycle.

        Recomputed per candidate because cash, exposure and the day's friction
        all move as orders fill, and a single snapshot of account state once let
        six orders through on a budget with room for fewer. The *marks* are the
        part that does not change inside a cycle, and building that dictionary
        out of 2,200 live quotes for each of a hundred candidates in each of
        twenty-four books is the same waste `MarketView` exists to remove.
        """
        equity = book.portfolio.equity(marks)
        day = at.astimezone(ET).date()
        return AccountState(
            equity=equity, cash=book.portfolio.cash,
            buying_power=max(book.portfolio.cash, 0.0),
            account_type=self.config.get("account_type", "margin"),
            friction_spent_today=book.portfolio.friction_spent(day),
            open_positions=len(book.portfolio.open_positions),
            maintenance_excess=max(book.portfolio.cash, 0.0),
            # LAB-CORE-5. `book.portfolio.positions` is keyed by contract, one
            # entry per occ_symbol, so a contract entered twice today (open,
            # close, reopen) held one dict entry and counted as one trade --
            # measured directly: 2 "open" journal rows on one contract today,
            # `trades_today` 1. Counted as entries instead: every closed round
            # trip opened today, from `book.trades` (an entry that has already
            # closed still counts, the same reasoning `Engine.trades_today`'s
            # own docstring gives), plus every position still open that was
            # opened today. The two are disjoint -- a trade only reaches
            # `book.trades` once it has closed -- so nothing here is counted
            # twice.
            trades_today=(
                sum(1 for t in book.trades if t.opened == day)
                + sum(1 for p in book.portfolio.open_positions
                      if p.opened_at is not None
                      and p.opened_at.astimezone(ET).date() == day)),
            # LAB-CORE-4. Never supplied before this, so R16's daily budget
            # (rules.py's `spent_today` arm) fell back to `equity - cash`,
            # mark-to-market exposure that a closed, profitable exit *shrinks*
            # -- an adversarial probe measured 12 entries and $3,660 spent in
            # one session against a $1,200 budget. Summed from the book's own
            # record rather than accumulated online: `LabBook` has no
            # restart-survival problem `Engine._spend_by_day` was built to
            # solve, because the whole book is rebuilt from the journal by
            # `replay()` on every start, so there is nothing an incremental
            # counter would know that this sum, read fresh every candidate,
            # does not.
            #
            # An approximation in one direction only: a position added to on a
            # *later* day than it was first opened has its whole
            # quantity-weighted `avg_cost` attributed to the day of that later
            # fill (`Position.entry_day`), not only the incremental premium the
            # add spent. That over-counts the add's day and under-counts
            # nothing, which is the safe direction for a budget gate -- and the
            # desk's own `spent_today` has no equivalent case, since R16 caps
            # `max_concurrent_positions` at what a book's economics can
            # actually hold and every book here closes well inside a session.
            spent_today=self._spent_today(book, day),
        )

    def _spent_today(self, book: LabBook, day: dt.date) -> float:
        """Premium paid to open positions on one Eastern market date.

        See the note on `spent_today` in :meth:`_account_state` for what this
        does and does not measure precisely.
        """
        spent = sum(
            p.cost_basis() for p in book.portfolio.open_positions
            if p.entry_day == day)
        spent += sum(
            t.entry_price * 100.0 * t.quantity
            for t in book.trades if t.opened == day)
        return spent

    def _example_key(self, at: dt.datetime) -> str:
        """The heartbeat bucket these exemplar rows are keyed on.

        They used to be keyed on the *minute*, which bounded them at three rows
        a book a minute -- fine while a book almost never had a candidate to
        refuse, and not fine once the gates explore. At the live bar a book
        reached an actionable candidate on almost no cycle; measured on the
        chain of 2026-09-14 the explore profile produced 187 actionable
        candidates across twelve books on a single tick, so every one of those
        books can now be refused on every cycle of a session: 3 reasons x 390
        cycles x 12 books is about 14,000 rows a day, fifteen times the
        heartbeat this release added to bound exactly that. The twelve scheduled
        books can only reach this path inside their own ten-minute windows, so
        they add about 3 x 10 x 12 = 360 a day rather than another 14,000 --
        but the bound is the bucket either way, which is why it holds without
        anybody having to check that arithmetic again.

        Keyed on the bucket instead, these become one exemplar per reason per
        book per five minutes -- the same cadence as the heartbeat, which is the
        right one: the beat carries the *counts* and these carry one contract to
        go and look at. A diagnostic that is denser than the thing it explains
        is not a diagnostic, it is a second log.
        """
        return f"{bucket_key(at, BUCKET_SECONDS):%Y%m%dT%H%M}"

    def _record_skip(self, book: LabBook, sig: ContractSignal, why: str,
                     at: dt.datetime, *, detail: str = "") -> None:
        """A candidate the book wanted and did not get. One exemplar a bucket.

        One row rather than one per candidate for the same reason the rejection
        log keeps one: a book can want two dozen contracts a cycle, and writing
        every near-identical refusal would bury the entries in a journal the
        leaderboard is rebuilt from.

        The *count* of these lives in the heartbeat, which is where a count
        belongs. This row exists to name a contract, so one is enough. See
        :meth:`_example_key`.
        """
        self.journal.append({
            "key": f"{book.spec.book_id}|skip|{why}|{self._example_key(at)}",
            "event": "skip", "book": book.spec.book_id, "ts": at.isoformat(),
            "occ": sig.row.occ_symbol, "confidence": sig.confidence, "why": why,
            "detail": detail,
        })

    def _record_rejection(self, book: LabBook, sig: ContractSignal,
                          decision, at: dt.datetime) -> None:
        """Why a book did nothing, kept per bucket rather than per candidate.

        A book that never trades looks identical to a book that is never
        offered anything, and the difference is the whole diagnosis. The counts
        and the rule codes are in the heartbeat; this names one contract that
        met them. See :meth:`_example_key`.
        """
        self.journal.append({
            "key": f"{book.spec.book_id}|reject|{self._example_key(at)}",
            "event": "reject", "book": book.spec.book_id, "ts": at.isoformat(),
            "occ": sig.row.occ_symbol, "confidence": sig.confidence,
            "codes": sorted(set(decision.reason_codes)),
        })

    # ------------------------------------------------------------ leaderboard
    def leaderboard(self, *, marks: dict[str, float] | None = None
                    ) -> list[BookStanding]:
        """Every book, graded by the same gate, best first.

        Ordering is by the Arena's weighted score where there is enough evidence
        to compute one, and by realised profit only as a fallback for books that
        are all still below the sample floor — with `Readiness` carried on every
        row so a leading position never reads as a verdict. At thirty trades
        from a fortnight nothing here is a finding, and `assess_readiness` says
        so in its own words rather than leaving it to a footnote.
        """
        marks = marks or {}
        n = self.n_trials
        # The desk's own per-contract ceiling, read from the config this lab is
        # running against. Asked here because this is the only place that holds
        # the live config: a book knows its own economics and cannot know
        # whether the float could fund them. `readiness` is handed the whole
        # config rather than this one number, because the cap is one of four
        # figures a book can exceed and passing only the cap is what let the
        # other three through unnamed.
        ceiling = desk_ceiling(self.config)
        evaluations: list[Evaluation] = []
        standings: dict[str, BookStanding] = {}
        for book in self.books:
            metrics = book.metrics()
            # S8: what `metrics` left out, so the row's TRADES, NET and EQUITY
            # reconcile. Read once; both fields come from the same list.
            outside = book.outside_the_judged_set()
            verdict, reasons = eliminate_weak(metrics)
            spec = book.spec.strategy_spec()
            evaluations.append(Evaluation(spec=spec, metrics=metrics,
                                          verdict=verdict, reasons=reasons))
            standings[book.spec.book_id] = BookStanding(
                spec=book.spec, metrics=metrics,
                readiness=book.readiness(n_trials=n, live_config=self.config),
                verdict=verdict,
                verdict_reasons=reasons, equity=book.equity(marks),
                open_positions=len(book.portfolio.open_positions),
                executable_by_the_desk=(
                    book.spec.max_cost_per_contract <= ceiling),
                cleared_live_bar=len(book.cleared_live_bar()),
                unjudged_trades=len(outside),
                unjudged_net=sum((t.net for t in outside), 0.0))

        ranked = rank_survivors(evaluations, min_sample=MIN_SAMPLE)
        if ranked:
            out = [dataclasses.replace(standings[e.spec.strategy_id], score=e.score)
                   for e in ranked]
            out += [s for k, s in standings.items()
                    if k not in {e.spec.strategy_id for e in ranked}]
            return out
        # Nothing has cleared the sample floor, so nothing is ranked. Ordering
        # by profit here would be the failure the sample floor exists to
        # prevent, one row lower down: on the live run of 2026-09-08 the book
        # that had not traded at all sat at the top on $0.00 while the two that
        # had were below it on small losses, and the eye goes to the top row.
        # Most evidence first instead, which is the only ordering that means
        # anything before thirty trades, and `report` says so in words.
        return sorted(standings.values(),
                      key=lambda s: (-s.metrics.n_trades, -s.metrics.total_pnl))

    def daily_returns(self) -> dict[str, list[float]]:
        """Each book's realised P&L by trading day, aligned across every book.

        Aligned on the union of the days *any* book realised something, because
        a correlation between two series measured over different days is not a
        correlation. A day on which a book closed nothing contributes 0.0, and
        that is a measurement rather than a filled-in blank: the book realised
        nothing that day. It is not the same as an absent quote, which stays
        `None` everywhere else in this repository.

        The day is the one the trade *closed* in Eastern, which is when the
        money moved.

        LAB-CORE-7: over each book's `taken_while_healthy` trades, not every
        trade it holds. `diversity()` correlates these series to find one
        strategy wearing two costumes, and an outage that hit every book at
        once -- a dead critical feed, the kill switch -- would otherwise read
        as the correlated *day* it is, not as the two strategies it is not.
        """
        days = sorted({t.closed_at.astimezone(ET).date()
                       for b in self.books for t in b.taken_while_healthy()})
        out: dict[str, list[float]] = {}
        for book in self.books:
            by_day: dict[dt.date, float] = {}
            for t in book.taken_while_healthy():
                d = t.closed_at.astimezone(ET).date()
                by_day[d] = by_day.get(d, 0.0) + t.net
            out[book.spec.book_id] = [by_day.get(d, 0.0) for d in days]
        return out

    def diversity(self, *, threshold: float = 0.8) -> dict:
        """Which books are one strategy wearing two costumes. Step 6 of the Arena.

        This roster is built out of mirror pairs and books that share one set of
        economics, so two arms being the same arm is the specific way it can
        stop being a comparison: eight books moving together are not eight
        strategies, and a leaderboard that ranks them as eight is how a
        portfolio concentrates risk while believing it has spread it. The lab
        had run without ever asking.

        The sample size travels with the answer. `correlation` refuses fewer
        than three points outright, and below the thirty-observation floor the
        result is reported as insufficient rather than as a finding -- a
        fortnight of sessions cannot establish that two books are the same, only
        that they have not yet been seen to differ.
        """
        returns = self.daily_returns()
        days = len(next(iter(returns.values()), []))
        return {
            "days": days,
            "threshold": threshold,
            "pairs": diversity_check(returns, threshold=threshold),
            "insufficient": days < MIN_SAMPLE,
        }

    def diagnosis(self) -> dict:
        """What the books actually did, from the heartbeat. Pure.

        The answer to "why zero trades", counted rather than guessed. Reads the
        written buckets and the open one together, so the current five minutes
        are not missing from a panel refreshed inside them.
        """
        return summarise([*self.journal.rows, *self.heartbeat.pending()])

    def book_diagnosis(self, book_id: str) -> dict:
        return summarise([*self.journal.rows, *self.heartbeat.pending()],
                         book_id=book_id)

    def report(self, *, marks: dict[str, float] | None = None) -> str:
        board = self.leaderboard(marks=marks)
        lines = [f"Strategy Lab -- {len(self.books)} books, "
                 f"{self.cycles_run} cycles recorded "
                 f"({self.cycles} in this process), "
                 f"N={self.n_trials} configurations counted"]
        # The diagnosis comes before the leaderboard, because on a run that has
        # traded nothing the leaderboard is twelve rows of zero and the reason
        # is the only content on the page.
        diag = self.diagnosis()
        bars = {b.spec.bar for b in self.books}
        lines.append("   " + hb_sentence(
            diag, books=len(self.books),
            bar=next(iter(bars)) if len(bars) == 1 else None))
        if not diag.get("cycles"):
            lines.append("   nothing is recorded for any book, which means the "
                         "lab has not run -- not that no book qualified")
        scheduled = [b for b in self.books if b.spec.schedule is not None]
        if scheduled:
            # The correlation statement, on the page rather than in a docstring.
            # Twelve rows of clock-triggered results read as twelve independent
            # observations unless the report says how many instants they came
            # from, and the number of instants is the thing that bounds how
            # much independent evidence a session can possibly contain.
            instants = {(b.spec.schedule.minutes_after_open, b.spec.schedule.side)
                        for b in scheduled}
            lines.append(
                f"   {len(scheduled)} book(s) CLOCK-TRIGGERED at "
                f"{len(instants)} distinct instant(s), one entry each a "
                f"session; observations sharing an instant are correlated and "
                f"are never pooled -- each book is graded alone and counted as "
                f"its own configuration")
        # Grouped by profile, and the scheduled books left out: they are counted
        # on their own line above, and lumping them in produced "24 books
        # EXPLORING on the 'explore' profile" for a roster where twelve of them
        # run 'scheduled'. The profile was read off the *first* exploring book,
        # which was correct while there was only one profile to read and became
        # a wrong sentence the moment there were two.
        by_profile: dict[str, list[LabBook]] = {}
        for book in self.books:
            if book.spec.is_exploring and book.spec.schedule is None:
                by_profile.setdefault(book.spec.gates, []).append(book)
        for name, books in sorted(by_profile.items()):
            g = books[0].spec.gate_profile
            lines.append(f"   {len(books)} book(s) EXPLORING on the "
                         f"'{name}' profile ({g.describe()}); their records "
                         f"are modelled and cannot be read as the desk's")
        if all(s.score is None for s in board):
            lines.append(f"   no book has reached the {MIN_SAMPLE}-trade floor; "
                         f"ordered by evidence, not by result")
        for i, standing in enumerate(board, 1):
            lines.append(f"{i}. {standing.summary()}")
            why = self.book_diagnosis(standing.spec.book_id)
            if why.get("cycles"):
                lines.append(f"{'':11}{hb_sentence(why, books=1, bar=standing.spec.bar)}")
        d = self.diversity()
        if d["days"]:
            head = (f"   {len(d['pairs'])} pair(s) move together at or above "
                    f"{d['threshold']:.2f} over {d['days']} day(s)")
            if d["insufficient"]:
                head += (f" -- insufficient, the floor is {MIN_SAMPLE} "
                         f"observations")
            lines.append(head)
            for a, b, c in d["pairs"]:
                lines.append(f"      {a} and {b} at {c:+.2f}: one strategy in "
                             f"two costumes unless the run separates them")
        return "\n".join(lines)


def _no_view_reason(view: MarketView, spec: BookSpec) -> str:
    """Which of the several ways of having no view actually happened.

    "No signal" is a category, not a diagnosis. Five rules can return ``None``
    and they do it for completely different reasons: the desk's own reading was
    absent, the chart is not at an extreme, the histogram did not turn, the
    gamma regime is wrong, or the data is not good enough to price anything.
    An operator told only "no signal" for four days cannot tell a book that is
    structurally near-unable to fire from a market that was simply quiet.

    Read off the view rather than inferred, and never a guess: where the reason
    cannot be established from what the view carries, this says so.
    """
    acc = view.accuracy
    if acc is None or not acc.is_tradeable:
        score = f"{acc.score:.0%}" if acc is not None else "unknown"
        return (f"data accuracy {score} is below the bar to price a trade, so "
                f"no rule may originate a view")
    chart = view.chart
    known = chart is not None and getattr(chart, "is_known", False)
    if not known:
        return "the chart is unreadable, so no chart-derived rule has a view"
    rsi = getattr(chart, "rsi", None)
    rsi_s = f"RSI {rsi:.0f}" if rsi is not None else "RSI unknown"
    if spec.signal == "conviction":
        return (f"no news cluster cleared the floor, no structural thesis, and "
                f"the chart reads '{getattr(chart, 'direction', 'unclear')}' "
                f"({rsi_s}), so the desk itself has no direction")
    if spec.signal == "mean_reversion":
        return f"{rsi_s} is not at or past 30/70"
    if spec.signal == "macd_cross":
        return "the MACD histogram did not change sign on this bar"
    if spec.signal == "negative_gamma":
        gamma = view.gamma
        if gamma is None or gamma.flip is None:
            return "no zero-gamma flip could be located, so the regime is unknown"
        if gamma.regime is not GammaRegime.NEGATIVE:
            return (f"dealers are {gamma.regime} gamma, and this rule trades "
                    f"only while they are short it")
        return (f"the regime allows it but the chart has no direction "
                f"({rsi_s}, momentum {getattr(chart, 'momentum', 'unknown')})")
    if spec.signal == "momentum":
        return (f"the chart is not both rising and overbought "
                f"({rsi_s}, momentum {getattr(chart, 'momentum', 'unknown')})")
    return f"the '{spec.signal}' rule returned no view"


def _expiry_of(quote, occ_symbol: str) -> dt.date:
    """The contract's expiry, from the quote or from its own symbol.

    A held contract can vanish from a snapshot, and it is the delisted and the
    deep out-of-the-money that go first -- exactly the positions most in need of
    an exit, so falling back to the symbol is what keeps them closable.
    """
    if quote is not None:
        return quote.expiry
    body = occ_symbol[-15:]
    return dt.datetime.strptime(body[:6], "%y%m%d").date()


def _trade_from_row(row: dict) -> LabTrade:
    """Rebuild one closed trade from its journal row. Pure."""
    opened_at = dt.datetime.fromisoformat(row["opened_at"])
    closed_at = dt.datetime.fromisoformat(row["ts"])
    return LabTrade(
        book_id=row["book"], occ_symbol=row["occ"],
        opened=opened_at.astimezone(ET).date(), opened_at=opened_at,
        closed_at=closed_at, entry_price=float(row["entry"]),
        exit_price=float(row["exit"]), quantity=int(row["quantity"]),
        fees=float(row.get("fees", 0.0)), friction=float(row.get("friction", 0.0)),
        held_hours=float(row.get("held_hours", 0.0)),
        exit_reason=str(row.get("reason", "")), dte=int(row.get("dte", 0)),
        delta=float(row.get("delta", 0.0)),
        carried_by=str(row.get("carried_by", "unknown")),
        confidence=float(row.get("confidence", 0.0)),
        unusual=bool(row.get("unusual", False)), repriced_theo=row.get("theo"),
        exit_fees=float(row.get("exit_fees", 0.0)),
        # Absent on a row written before this field existed; None there is the
        # truth, not a loss -- such a row's friction was never charged on
        # replay to begin with, and there is nothing left to recover from it.
        exit_spread=row.get("spread"),
        # Absent means "written before the bar was recorded", and that reads as
        # 0.0 -- an unknown bar, which `readiness` then refuses to count as
        # having cleared the live one. Unknown is not the favourable value.
        act_threshold=float(row.get("act_threshold", 0.0) or 0.0),
        gates=str(row.get("gates", "live")),
        # Absent means the row predates the field, and every row that predates
        # it came from a rule: no scheduled book existed to write one. So
        # "signal" is the correct reading of silence here rather than the
        # favourable one, which is the opposite of the case for `act_threshold`
        # directly above.
        trigger=str(row.get("trigger", "signal")),
        scheduled_at=str(row.get("scheduled_at", "")),
        # Absent means the row predates the field, and every such row was
        # written with no ladder gate in front of it -- so silence here is
        # "not known to be healthy" and the trade counts toward nothing. That
        # is the same reading `act_threshold` gets and the opposite of
        # `trigger`, and the difference is which way the unknown is safe: an
        # unrecorded bar and an unrecorded level are both refusals, while an
        # unrecorded trigger could only have come from a rule.
        capability_level=_capability(row.get("capability_level", "")),
    )
