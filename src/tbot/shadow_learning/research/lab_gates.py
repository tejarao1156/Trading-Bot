"""The Strategy Lab's own entry gates, and the line they are not allowed past.

The live desk's thresholds are sized for a $500 float that can reach a venue.
The lab is a side desk: its broker is the internal simulator, its money is
invented and nothing it does can place an order. Inheriting a real-money bar
therefore buys no safety at all -- it only buys silence, and silence is the one
thing this component exists to stop producing.

**The lab was stricter than the desk it was meant to explore around.** Measured
here rather than argued: ``BookSpec.act_threshold`` defaulted to 0.55 while the
live desk decides at ``learning_act_threshold`` 0.44. On the live Cboe chain of
2026-09-14 15:07 ET -- spot $360.75, 4,856 quotes, data accuracy 0.616 -- the
scored confidence of the *best* candidate in each book's band was:

| Signal strength | Best scored confidence | Clears 0.55 | Clears 0.30 |
|---|---|---|---|
| 0.5600 (RSI 30) | 0.360 | no | yes |
| 0.6134 (the reading this session's own journal recorded at 09:35) | 0.395 | no | yes |
| 0.7500 (a MACD crossover at full strength) | 0.483 | no | yes |
| 0.9000 (the chart path's own ceiling) | 0.579 | no | yes |

``score_contract`` closes its product with ``data_factor``, which was 0.616, so
**no reading the lab's signals can emit reaches 0.55 at this session's data
quality**. The bar was not selective, it was arithmetically unreachable -- the
same defect `config.py` records for the live desk, where "0.60 or 0.75 makes
trading arithmetically impossible" put the desk's own bar at 0.44.

**What is loosened, and what is not.** The dividing line is the one the
simulator draws. Everything that decides *whether a candidate is offered* is the
lab's to set. Everything that models *what happens when it is* stays exactly as
it is, because a kind simulator produces a strategy that dies on contact with a
venue, and a lab result that cannot predict a live one is not worth collecting.

So :data:`EXPLORE` moves entry gates only, and :data:`NEVER_LOOSENED` names the
keys it is forbidden to contain. ``test_the_lab_never_loosens_execution``
enforces that by reading this module rather than by convention.

**Measured, one gate at a time, on the same live chain.** Candidates surviving
tenor, cost, R3 and the delta band, *with R6 still applied*:

| Change from the live values | A_short | C_middle | B_long | total |
|---|---|---|---|---|
| live gates | 34 | 34 | 31 | **99** |
| ``min_premium`` 0.50 -> 0.25 | 34 | 34 | 31 | 99 |
| ``min_open_interest`` 200 -> 50 | 42 | 55 | 33 | 130 |
| ``min_open_interest`` 200 -> 10 | 44 | 60 | 33 | 137 |
| delta band 0.08-0.65 -> 0.05-0.80 | 37 | 42 | 35 | 114 |
| delta band 0.08-0.65 -> 0.03-0.90 | 37 | 43 | 35 | 115 |
| ``max_spread_fraction`` 5% -> 12% | 34 | 34 | 31 | 99 |
| all of the above | 60 | 74 | 37 | **171** |

Three of those rows decided a value:

*The premium floor is left alone.* Lowering it to $0.25 admits **zero** extra
candidates, because everything under $0.50 fails R6's spread ceiling anyway --
which is what `config.py` already says in words ("below $0.25 the median spread
is 100% of mid, which the spread filter rejects anyway") and what this
measurement says in numbers. A loosening that changes nothing is not a
loosening, it is a claim.

*The spread ceiling is tightened, not loosened.* Raising ``max_spread_fraction``
to 12% also admits zero, because R6 -- ``target_fraction * mid >= 10 * spread``,
i.e. ``spread_fraction <= target_fraction / 10`` -- is the binding cost gate and
it is stricter than R3 for every book. Leaving R3 above it would hand the
scorer candidates R6 then rejects, which is exactly the desync this repository
has already paid for: a proposer whose liquidity test disagreed with R3's
proposed a contract the risk engine rejected on every single tick. So the lab
sets R3's ceiling *to* R6's own, per book: 5.00% for A_short's 50% target,
3.50% for C_middle's 35% and 2.50% for B_long's 25%. Same candidate set, no
wasted slots.

*Open interest carries the loosening.* 200 -> 10 is +38 of the +72, and it is
the one that costs nothing in realism: open interest is a proxy for whether an
order can fill, and ``SimulatedBroker._available_size`` does not read it. The
simulator caps at the **displayed** ``ask_size``, assumes one contract when a
source publishes no size, crosses to the ask and charges fees the paper venue
does not. A thin contract is therefore modelled as thin whatever this gate says.

**A third profile, and it is not a looser bar.** :data:`SCHEDULED` carries an
``act_threshold`` of 0.0, which reads like the loosest gate in the file and is
not a gate at all: a scheduled book's entry is decided by a clock, so its
threshold is not what admits it and writing a number there would invent a
selectivity the book does not have. Everything that is *not* a threshold still
binds -- R3, R4's delta band, R6, the repricer's fair-value veto and every risk
rule -- and every execution key is untouched. See `lab_schedule` for why a
clock-triggered book exists and what it is and is not allowed to claim.

**R6 stays at ten times friction and that is deliberate.** Dropping it would
have taken the pool from 171 to 261. It is not dropped, because it is the one
gate whose loosening changes what the result *means* rather than how much of it
there is: a book that only trades contracts whose round trip exceeds a tenth of
its target is measuring friction, not its strategy, and thirty such observations
say nothing the friction table in `config.py` does not already say. Cost gates
everything, in the lab too.
"""

from __future__ import annotations

from dataclasses import dataclass

__all__ = ["EXPLORE", "LIVE", "NEVER_LOOSENED", "PROFILES", "SCHEDULED",
           "LabGates"]


NEVER_LOOSENED = frozenset({
    # --- how a fill is modelled. The simulator's pessimism is the reason a lab
    # result can predict a live one at all.
    "crossing", "respect_quote_size", "assumed_size_when_unknown",
    "partial_fill_ratio",
    # --- what a round trip costs. Charged in full, on invented money too.
    "fee_occ_per_contract", "fee_orf_per_contract",
    "fee_taf_per_contract_sell", "fee_sec_per_million_sell",
    "commission_per_contract",
    # --- R6. See the module docstring: cost gates everything.
    "target_friction_multiple",
    # --- the live desk's own bar and cap. The lab is a side desk and may not
    # reach into the desk it sits beside.
    "learning_act_threshold", "chart_cap", "capital",
    "drawdown_halt_fraction", "kill_switch_daily_loss_fraction",
    "consecutive_loss_day_fraction", "consecutive_loss_days",
    # --- the sample floor. The point is to reach thirty faster, never to
    # pretend thirty has been reached.
    "min_sample",
})
"""Config keys a gate profile may never set, and the reason it may not.

Read by test rather than trusted. The first two groups are execution: loosening
any of them makes a lab fill kinder than a venue fill, which is the one error
that turns a book with a record into a book with a fiction. The rest are the
live desk's and the learning gate's, which the lab has no business moving.
"""


@dataclass(frozen=True, slots=True)
class LabGates:
    """One profile of entry gates, named, with every value stated.

    Declarative. It holds thresholds and has nowhere to put a result, for the
    same reason :class:`~tbot.shadow_learning.research.lab.BookSpec` does not.
    """

    name: str

    act_threshold: float
    """The scored confidence a candidate must reach before the book acts.

    The live desk's is ``learning_act_threshold`` 0.44 and is untouched by this
    file. See the module docstring for why 0.55 could not be reached at all.
    """

    single_leg_delta_min: float
    single_leg_delta_max: float
    min_open_interest: int
    min_premium: float

    max_concurrent_positions: int
    """How many positions one book may hold at once.

    The live value is **1**, and at a $500 float that is right: a position is
    capped at $250 and total exposure at 60% of the float, so a second position
    would ask for $500 against a $300 ceiling and R15 would refuse it.

    Inherited into the lab it is the single largest brake on how fast learning
    accumulates, and it has nothing to do with the lab's own arithmetic. A book
    holds for up to 3.5 hours and may open across the 370 minutes from the bell
    to the flatten window, so one slot allows at most **two** observations a
    session. Three slots allow six. Each is still priced, filled and charged
    independently by the simulator, so this multiplies the sample without
    flattering any part of it.

    Three rather than more, so it stays consistent with ``_budget_for``, which
    sets each book's daily deployment budget at three contracts at its cap --
    a comment in that function claimed it matched ``max_concurrent_positions``
    and had not matched it since the float became $500.
    """

    max_total_exposure_fraction: float
    daily_friction_budget_fraction: float
    """The day's bid-ask spend, as a fraction of the book's own equity.

    At the live 5% a $5,000 book may spend $250 a session. Three concurrent
    slots turning over twice at the measured $15-46 a round trip reaches
    $90-$276, so the live fraction fires on exactly the day the concurrency
    change was meant to produce -- silently, looking like discipline. It is the
    same contradiction `config.py` records between ``daily_trading_budget`` and
    R7 and it is resolved the same way: the budget is set above what the other
    limits permit rather than equal to it.
    """

    def config(self, base: dict, *, target_fraction: float) -> dict:
        """``base`` with this profile's entry gates overlaid.

        ``max_spread_fraction`` is derived from the book's own target rather
        than typed, so R3 and R6 state one thing. See the module docstring.
        """
        multiple = float(base.get("target_friction_multiple", 10.0))
        spread_ceiling = target_fraction / multiple if multiple > 0 else \
            float(base["max_spread_fraction"])
        return {
            **base,
            "single_leg_delta_min": self.single_leg_delta_min,
            "single_leg_delta_max": self.single_leg_delta_max,
            "min_open_interest": self.min_open_interest,
            "min_premium": self.min_premium,
            "max_spread_fraction": min(float(base["max_spread_fraction"]),
                                       spread_ceiling),
            "max_concurrent_positions": self.max_concurrent_positions,
            "max_total_exposure_fraction": self.max_total_exposure_fraction,
            "daily_friction_budget_fraction": self.daily_friction_budget_fraction,
        }

    def describe(self) -> str:
        return (f"{self.name}: act {self.act_threshold:.2f}, delta "
                f"{self.single_leg_delta_min:.2f}-{self.single_leg_delta_max:.2f}, "
                f"OI >= {self.min_open_interest}, premium >= "
                f"${self.min_premium:.2f}, {self.max_concurrent_positions} "
                f"concurrent, friction budget "
                f"{self.daily_friction_budget_fraction:.0%}")


LIVE = LabGates(
    name="live",
    # The desk's own numbers, so a book declaring `gates="live"` is the control
    # for the loosening itself rather than a second thing that changed.
    # Updated deliberately with the desk, 2026-09-17, on three values that had
    # drifted: act 0.44 -> 0.40, concurrent 1 -> 5, exposure 0.60 -> 0.95.
    # Updated again, 2026-11-02 (SENSITIVITY-1102): act 0.40 -> 0.33, tracking
    # `config.DEFAULTS["learning_act_threshold"]`'s own further step. Not 0.30
    # (the desk's new value would otherwise have been that): 0.30 is
    # `EXPLORE.act_threshold` below, and a `LIVE` equal to `EXPLORE` would
    # erase the strict inequality `test_the_lab_never_loosens_execution`
    # asserts (`EXPLORE.act_threshold < LIVE.act_threshold`) -- so the desk's
    # own step was chosen (by the operator, told of this exact collision) to
    # land at 0.33, clear of this file's own floor by a real margin.
    # `test_the_live_lab_profile_drift_detector_checked_two_of_eight_gates` is
    # the drift detector: it compares every field below with `config.DEFAULTS`
    # itself, not with literals. (The earlier detector checked two of the eight,
    # so exposure 0.60 or OI 150 here left the lab suite green.) Editing the
    # desk therefore forces a decision here rather than
    # leaving the lab's "live" control quietly describing a desk that no longer
    # exists. A frozen comparison is only honest while somebody is told it froze.
    act_threshold=0.33,
    single_leg_delta_min=0.08,
    single_leg_delta_max=0.65,
    min_open_interest=200,
    min_premium=0.50,
    max_concurrent_positions=5,
    max_total_exposure_fraction=0.95,
    daily_friction_budget_fraction=0.05,
)
"""The live desk's entry gates, restated so a lab book can be run on them.

Restated rather than read from config on purpose: this is the *comparison*, and
a comparison that moves when the operator edits the desk is not one. The desk's
own config is never written to from here.
"""

EXPLORE = LabGates(
    name="explore",
    # 0.30, which is `config_table.BOUNDS`' own floor for a decision threshold:
    # the lowest bar this project will let an operator set on the desk, applied
    # to the side desk where no order can reach a venue. Below it the signals'
    # own 0.20 floor (`lab_signals._FLOOR`) would start clearing the bar, and a
    # book acting on a floor is a book acting on the absence of a view.
    act_threshold=0.30,
    # 0.05-0.80. The measured stop: 0.03-0.90 adds one further candidate across
    # all three bands, so the extra width buys nothing but a tail of contracts
    # needing implausible moves.
    single_leg_delta_min=0.05,
    single_leg_delta_max=0.80,
    # 10, not 0. Ten still refuses a contract with no interest at all -- a
    # strike nobody holds is one the exit path may find unquoted, and an
    # unclosable position is a real problem rather than an observation. 200 -> 10
    # is +38 candidates of the +72 total; 10 -> 0 is a further +3.
    min_open_interest=10,
    # Unchanged, and measured: lowering it to $0.25 admits zero.
    min_premium=0.50,
    max_concurrent_positions=3,
    # 0.90 of $5,000 is $4,500 against three positions at a $1,000 cap, so R15's
    # portfolio limb stops binding before the concurrency limb does. Below it the
    # two would contradict each other, which is the "limit that looks like
    # permission" this project has already had twice.
    max_total_exposure_fraction=0.90,
    daily_friction_budget_fraction=0.20,
)
"""Entry gates for a desk that risks invented money against its own simulator.

Every number above is either measured on the live chain (the docstring at the
top of this module carries the tables) or derived from another number here, and
none of them touches how a fill is priced.
"""

SCHEDULED = LabGates(
    name="scheduled",
    # Zero, and it is not a loosening of the bar -- it is the statement that
    # **this book's bar is not what gates it**. A scheduled book enters because
    # the clock says so; the score exists only to *order* the candidates the
    # funnel already admitted, and every contract in a scheduled book's band
    # receives the identical reading, so the ordering is entirely flow, the
    # volatility re-weighting and reachability.
    #
    # Written as 0.0 rather than as a small positive number because a small
    # positive number would be a threshold nobody could justify: there is no
    # measurement that says 0.05 or 0.12 is the right bar for a rule that is not
    # measuring anything. Zero says the truth, which is that the threshold is
    # not the gate here. What still gates is everything that is not a
    # threshold: `score_contract` blockers (no direction, data accuracy too low
    # to price a trade, friction not computable), R3, R6, R4's delta band, the
    # repricer's fair-value veto, and every risk rule.
    #
    # The consequence travels: `BookSpec.is_exploring` is true at any bar below
    # the desk's 0.44, so a scheduled book can never be READY, its record is
    # never readable as the desk's, and `cleared_live_bar` counts none of it.
    act_threshold=0.0,
    # The profile's band is the explore band; every scheduled book then narrows
    # it to the moneyness it is testing. A *narrower* band is a tightening, and
    # `BookSpec.delta_min`/`delta_max` may only tighten -- see its own note.
    single_leg_delta_min=0.05,
    single_leg_delta_max=0.80,
    min_open_interest=10,
    min_premium=0.50,
    # Three, the same as EXPLORE, and deliberately not 1 even though a book that
    # fires once a session holds at most one position. One would make a single
    # stuck position -- a contract that vanished from the snapshot, which is
    # what `_run_exits` records as ``stuck`` -- permanently fatal: the book
    # could never open again, and it would look like a book that stopped
    # qualifying rather than one that is jammed. Three degrades instead of
    # dying, and the once-a-session rule is what actually bounds the count.
    max_concurrent_positions=3,
    max_total_exposure_fraction=0.90,
    daily_friction_budget_fraction=0.20,
)
"""Entry gates for a book whose entry is decided by the clock.

Identical to :data:`EXPLORE` apart from the threshold, and the threshold is the
whole point: see the comment on ``act_threshold``. Nothing here touches how a
fill is priced -- `NEVER_LOOSENED` names those keys and a test reads the set.
"""

PROFILES: dict[str, LabGates] = {LIVE.name: LIVE, EXPLORE.name: EXPLORE,
                                 SCHEDULED.name: SCHEDULED}
"""Every profile a book may name, by name.

A registry rather than a chain of ``if``s, for the reason `lab_signals.SIGNALS`
gives: a book's gate profile is *data*, so it can be written into the trial key,
registered as a configuration and carried into the verdict. A name absent from
here raises rather than falling back to the live profile -- a book reporting
results under a bar it did not run on is the failure this whole file guards.
"""


def gates_for(name: str) -> LabGates:
    try:
        return PROFILES[name]
    except KeyError:
        raise KeyError(f"unknown lab gate profile {name!r}; "
                       f"known: {sorted(PROFILES)}") from None
