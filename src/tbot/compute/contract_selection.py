"""Contract selection: the code that picks, sizes and explains one option contract.

**Why this module exists** (SEGREGATION-PLAN step 3, ``docs/SEGREGATION-PLAN-2026-11-11.md``,
bucket 1c; 11 Nov 2026). Three strategies pick their contract with the same code: the opening
drive, the strategy space and MACD/RSI. Each calls :func:`select_contract`, sizes the pick with
:func:`drive_budget`, explains an empty pick with :func:`drive_funnel`, and hands all three a
:class:`DriveReading`. That code lived in ``tbot/shadow_learning/compute/opening_drive.py``, the opening drive's
own module. So a change made there for the opening drive's own reasons also changed what the
other two strategies buy. This module belongs to no strategy. An edit to one strategy's file can
no longer move the others.

**Nothing changed but the file.** Every function, class and value here was moved from
``opening_drive.py`` byte for byte. ``opening_drive`` imports the names back, so an old import
still works and returns these same objects (the re-export pattern of ``storage.ledger_join``).
The names keep the word "drive" because they are the drive's rules: the strategy space and
MACD/RSI pick a contract exactly as the drive does. A rename is a separate change.

**Who calls it.** The opening drive's own module (``read_drive`` builds the reading;
``arm_picks`` reuses the stage tests), the cycle in ``tbot.app`` (the opening drive's and
MACD/RSI's proposers), the strategy space (live and its backtest), and the offline research and
learning tools that replay the drive's pick. Those tools are not named here on purpose: tests
hold that no trading-path file names them, by substring.

**It imports no strategy.** ``tests/test_the_other_strategies_picked_their_contract_with_the_
opening_drives_own_code.py`` holds that, by source and by a fresh interpreter. One import is read
by a type checker only: :class:`DriveReading` can carry the opening drive's chart verdict and
trend reading (every other strategy leaves both ``None``), so their two types are named under
``TYPE_CHECKING`` for the annotations. They are never imported at runtime.
"""

from __future__ import annotations

import datetime as dt
import logging
import math
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from tbot.compute.drive_next_best import drive_rich_band
from tbot.compute.volatility import FAIR_BAND, Richness, VolReading
from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.data.nasdaq_chain import ASSUMED_DELAY_S as ASSUMED_BOOK_DELAY_S
from tbot.market_calendar import ET, session_for
from tbot.risk.cost_gate import cost_gate, passes_cost_gate
from tbot.risk.exits import (
    SESSION_HOURS,
    ExitRules,
    daily_decay_fraction,
    entry_decay_horizon_hours,
)
from tbot.risk.rules import passes_liquidity

if TYPE_CHECKING:  # pragma: no cover - typing only, never imported at runtime
    from tbot.shadow_learning.compute.opening_drive import ChartVerdict, TrendStrengthReading

log = logging.getLogger(__name__)

__all__ = [
    "ASSUMED_BOOK_DELAY_S",
    "BUDGET_SHARE_KEY",
    "DEFAULT_BUDGET_SHARE",
    "MIN_DTE",
    "RULE_OF",
    "STAGES",
    "DriveFilter",
    "DriveFunnel",
    "DriveReading",
    "FunnelStage",
    "book_captured_at",
    "book_refusal",
    "drive_budget",
    "drive_funnel",
    "lab_budget",
    "liquidity_shortfall",
    "select_contract",
]


MIN_DTE = 1
"""Never the same-day expiry, even when it is the nearest one.

R18 refuses a 0DTE purchase outright -- measured at **-4.71% per trade against
other option trades, t=-10.09**, on 2.4 million verified retail round trips --
so a 0DTE proposal is a candidate spent on a contract that cannot pass. TSLA
lists an expiry every session, so "the nearest expiry" is 0DTE most days and
without this floor the strategy would propose all year and never place anything.
"""


@dataclass(frozen=True, slots=True)
class DriveReading:
    """What the clock and the tape said this cycle, and why it did or did not fire."""

    at: dt.datetime
    fires: bool
    in_window: bool
    direction: str                  # "up" | "down" | "none"
    move: float | None              # fraction of the official open; None when unknown
    session_open: float | None
    last: float | None
    why: str
    bar_age_s: float | None = None
    """Age of the bar the move was measured against, in seconds.

    Carried rather than only enforced. A bound answers "was this fresh enough";
    the operator's question is "how fresh was it". A drive that fires every day
    on an eleven-minute-old print is working differently from one that fires on
    a three-minute-old print, and a pass/fail threshold hides that completely.
    """
    chart: ChartVerdict | None = None
    """What the five-minute chart said about this move (CHART-GATE), or ``None`` when the gate
    was off or the move did not clear the threshold so the chart was never asked. Carried on the
    reading so ``state.opening_drive`` and the order's meta hold the numbers, not only the words
    in ``why``."""
    trend: TrendStrengthReading | None = None
    """ADX(14) off the same five-minute bars (TREND-STRENGTH, record-only, 29 Oct 2026), or
    ``None`` under the same conditions ``chart`` is -- computed alongside it, from the same
    series, and read by nothing live. See :func:`trend_strength_reading`."""

    def describe(self) -> str:
        if self.move is None:
            return f"opening drive: {self.why}"
        return f"opening drive {self.move:+.2%} from the open: {self.why}"


BUDGET_SHARE_KEY = "opening_drive_budget_share"
"""The config key for the drive's share of the desk's per-contract cap.

A NEW key, not the old ``opening_drive_max_cost_fraction``. A row in the
settings table outranks a default in ``config.py`` ("a row seeded from an old
default is never revisited", ``storage/config_sync.py``), and the live table
holds ``opening_drive_max_cost_fraction = 0.5``. Changing that default to 1.0
changed nothing on the running bot; a key with no stale row takes its default
at the next start. The old key is retired (no longer in ``DEFAULTS``), so its
row is refused with a complaint and nothing reads it.
"""

DEFAULT_BUDGET_SHARE = 1.0
"""What a config that does not carry the key reads as: the shipped default."""


def _budget_share(config: dict) -> float:
    """The drive's share of the desk's cap, never above 1.0.

    **Capped at 1.0 here as well as in the bounds.** The settings-row bound
    refuses a row above 1.0, but the environment is allowed more than a row
    (`config._refuse_meaningless`), and a share above 1.0 would be a drive
    budget above R2's per-position cap: orders the risk engine can only refuse.
    ``min(1.0, share)`` keeps a negative share as written (it refuses every
    contract, the tightest reading) and turns a NaN into 1.0, which is the
    desk's own cap and no looser than it.
    """
    return min(1.0, float(config.get(BUDGET_SHARE_KEY, DEFAULT_BUDGET_SHARE)))


def _sizing_capital(config: dict, float_in_force: float | None) -> float:
    """The capital the drive's declared desk cap is taken of: the larger of the configured
    ``capital`` and the float in force.

    **Never lower than the configured capital**, and a float that is not a finite positive number
    is no float: a drawn-down book is the live cap's business (``affordable_cap``, R2's own number,
    which :func:`drive_budget` takes the smaller of), not a second, lower declared budget. FRIDAY-
    MODE item 4 (19 Oct 2026): the drive and MACD/RSI sized from the CONFIGURED capital, so a
    deposit that put R2's cap at $1,500 left their budget at 0.40 x $1,000 = $400
    (``test_a_deposit_raised_r2s_cap_and_left_the_drives_budget_at_the_declared_float``).
    """
    capital = float(config["capital"])
    if (float_in_force is not None and not isinstance(float_in_force, bool)
            and isinstance(float_in_force, (int, float)) and math.isfinite(float_in_force)
            and float_in_force > capital):
        return float(float_in_force)
    return capital


def lab_budget(config: dict, float_in_force: float | None = None) -> float:
    """The most the drive may spend on one contract.

    ``float_in_force`` is the mandate the book is running on (``Portfolio.float_amount``: the
    configured capital plus the capital ledger's events). Given, the declared desk cap is taken of
    the larger of it and ``capital`` (:func:`_sizing_capital`); ``None`` is the declared capital
    alone, byte for byte what this returned before the argument existed. The live call sites pass it
    (FRIDAY-MODE item 4); research tools that replay a recorded day do not, on purpose.

    ``opening_drive_budget_share`` of the desk's per-contract cap: **100% by
    default** (operator-approved 2026-09-30), so $250 on the declared $1,000
    float, which is exactly R2's cap and no more. It used to be half, and on a
    $764.44 float that was $95.55, a budget at which the drive found no put all
    of a Wednesday (0-2 contracts pass its other filters; at $191.11, 8-10
    do). The desk cap itself is the tighter of the 25% per-position rule and
    the operator's dollar limit, so both stay binding: **no risk limit is
    loosened.** R2 still refuses any order above 25% of the float, and
    :func:`_budget_share` never lets the share exceed 1.0.
    """
    desk = min(_sizing_capital(config, float_in_force) * float(config["max_position_fraction"]),
               float(config.get("max_cost_per_contract", 1e9)))
    return desk * _budget_share(config)


def drive_budget(config: dict, live_cap: float | None = None,
                 float_in_force: float | None = None) -> float:
    """The drive's budget against what THIS account can pay: the same share.

    ``live_cap`` is the desk's per-contract cap measured on live float equity
    (``affordable_cap``, the number R2 sizes off). The drive takes
    ``opening_drive_budget_share`` of it, exactly as :func:`lab_budget` takes
    that share of the declared desk cap, and the tighter of the two wins.
    At the default share of 1.0 that is ``min(lab_budget, affordable_cap)``:
    $250 at the declared float, $191.11 at a $764.44 float -- R2's own cap in
    both cases, never above it.

    **The share applies to both, so a share below 1.0 still means a lab path
    smaller than the desk in a drawdown.** The first composition was
    ``min(lab_budget, affordable_cap)`` with a half-size ``lab_budget``, and on
    a $400 float that is ``min($125, $100)`` -- the desk's WHOLE live cap, handed
    to the path precisely when the account is drawn down. Share-consistent, a
    0.5 share gives $50 on that float. The mechanism is unchanged; only the
    shipped share moved.

    ``lab_budget`` is the first argument to ``min`` so a NaN ``live_cap`` falls
    back to it: ``min`` keeps its first argument unless a later one is strictly
    less, and nothing is strictly less than NaN. At the declared float the two
    agree and this is ``lab_budget`` exactly.
    """
    lab = lab_budget(config, float_in_force)
    if live_cap is None:
        return lab
    return min(lab, float(live_cap) * _budget_share(config))


def _is_unmeasured(vols: dict[dt.date, VolReading] | None, expiry: dt.date) -> bool:
    """Is there a surface, and does it hold NO reading for this expiry?

    ``vols`` is ``None`` when the caller supplied no surface at all (a replay or a research
    tool, which ask for no volatility judgement); that is not unmeasured. A mapping, ``{}``
    included, is the live cycle's surface: an expiry missing from it was not measured.

    **Unknown is not zero** (CLAUDE.md section 2). Until FRIDAY-MODE (19 Oct 2026) the
    answer to "is this expiry rich" for an expiry with no reading was No, so an expiry past
    the surface's 45-day window passed the skip *because nobody had measured it*, not because
    it was fair (``test_an_expiry_past_45_days_had_no_volatility_reading_and_passed_as_not_rich``).
    The surface is now read to the traded window (``volatility.reading_dte``), so the readings
    exist; the expiry that still has none is refused, by name.
    """
    return vols is not None and expiry not in vols


def _is_rich(vols: dict[dt.date, VolReading] | None, expiry: dt.date,
             band: float = FAIR_BAND) -> bool:
    """Does the surface say this expiry is priced above how the stock moves?

    ``False`` for an expiry with no reading: this function answers only "is a measured expiry
    rich", and :attr:`VolReading.buyer_factor` answers an ``UNKNOWN`` reading the same way (the
    neutral 1.0, "because an absent reading is not evidence against the trade"). **Whether an
    expiry with no reading may be bought is not decided here.** It used to be, by this False,
    and a far expiry passed unmeasured; :func:`_is_unmeasured` and :meth:`DriveFilter.not_rich`
    now refuse it by name. A reading that exists but has no realised baseline is still UNKNOWN
    richness and is still not refused: that is a missing baseline, not a missing expiry.

    ``band`` is the drive's own line (:func:`tbot.compute.drive_next_best.drive_rich_band`,
    DRIVE-NEXT-BEST): the premium, in fractions of volatility, above which THIS path skips an
    expiry. At the shared :data:`~tbot.compute.volatility.FAIR_BAND` it is exactly the old
    answer (``richness is RICH``, which is ``premium > FAIR_BAND``). Above it, an expiry is
    still skipped only when the surface calls it RICH **and** its premium is over the band: the
    band can only RELAX the skip, never tighten it, and a RICH reading whose premium cannot be
    read is still skipped (unknown is not the permissive answer).
    """
    reading = vols.get(expiry) if vols else None
    if reading is None:
        return False
    if getattr(reading, "richness", None) is not Richness.RICH:
        return False
    if not band > FAIR_BAND:
        return True
    premium = getattr(reading, "premium", None)
    if (isinstance(premium, bool) or not isinstance(premium, (int, float))
            or not math.isfinite(premium)):
        return True
    return premium > band


def _a_row_carries_the_books_own_stamp(snapshot: ChainSnapshot) -> bool:
    """Whether the time the book took as its own is a stamp some row carries.

    **Any stamped row is not enough.** ``webull_chain`` builds ``quotes`` from
    this cycle's hot answers PLUS a warm cache of rows stamped by EARLIER cycles
    (kept up to 900 s, with only a slice of the ~580 warm symbols refreshed each
    cycle). If the vendor ever dropped the stamps on the hot rows, the builder
    would fall back to ``snapshot_ts = ingest_ts``, and one old cached stamp
    would still say "a row is stamped" about a book whose own age was never
    measured (Opus review of DRIVE-EARLY-FOLLOW, K1: one contract, limit 1.09,
    traced to an order at 09:31:50).

    Every measured branch of the builder sets ``snapshot_ts`` to the median of
    the quotable hot rows' vendor quote times, which is one of those times, and
    ``_stamped`` copies that time onto the row's ``quoted_at``. The fallback
    sets it to the ingest time, which no vendor stamp equals. So a book is
    MEASURED when some row's ``quoted_at`` IS the book's time, and UNMEASURED
    however many rows carry older stamps. (If the one row that supplied the
    median was dropped from ``quotes`` as non-standard, another row seldom shares
    its instant and the book reads as unmeasured: that costs a refusal, never an
    order.)

    ``False`` for a book with no rows, no time, or no attribute to read: absent
    evidence is not evidence that an age was measured. A naive ``quoted_at``
    never equals an aware time, so it cannot vouch for the book either.
    """
    anchor = getattr(snapshot, "snapshot_ts", None)
    if not isinstance(anchor, dt.datetime) or anchor.tzinfo is None:
        return False
    return any(getattr(q, "quoted_at", None) == anchor
               for q in (getattr(snapshot, "quotes", None) or ()))


def book_captured_at(snapshot: ChainSnapshot) -> dt.datetime | None:
    """When the book in hand was captured, or ``None`` when it cannot be said.

    **Why this exists.** The drive used to start 16 minutes after the open, and
    that number was coupled to the chain's declared 900-second delay by
    arithmetic and by nothing else (the setting's floor was 15 for exactly
    that): at open+14 the freshest content of a 15-minute-delayed book is
    stamped one minute *before* the bell, which is the previous session's last
    book wearing today's timestamp. Measured, all nine opening-window books of
    that era were 100.0% identical, mid for mid, to the previous session's
    last. The start is now 09:31, so the protection cannot be a number of
    minutes in a settings row. It is the point-in-time fact it always stood
    for: **was the book in hand captured after the official open?**

    Two kinds of source, told apart by what they claim about their own age:

    * A source that stamps its own capture (Webull: the median of its rows'
      vendor quote times; ``publisher_stamped`` true, or ``age_basis`` set when
      a declared delay was worse than the stamp). Its age is MEASURED, so the
      capture is ``ingest_ts - data_age_s``, and never later than its own
      ``snapshot_ts``.
    * A source whose age is only ASSUMED (``publisher_stamped`` false, no
      ``age_basis``: Nasdaq, Cboe, Yahoo). Its claimed ``assumed_delay_s`` is
      not trusted below the delay the old floor was written against,
      :data:`ASSUMED_BOOK_DELAY_S` (900 s), so a book that claims no delay but
      measured none is still treated as 15 minutes behind. The old arithmetic
      floor is kept for exactly these sources and is therefore not weakened.

    **``age_basis`` alone is not a measurement.** ``webull_chain`` also sets
    ``age_basis="declared_delay"`` in its no-stamp fallback: ``snapshot_ts`` is
    the ingest time, ``publisher_stamped`` is false and ``assumed_delay_s`` is
    the vendor's DECLARED delay, which the production feed states as 0 s. Read as
    measured, that book was "captured at ingest" and the floor did not apply
    (Opus review of DRIVE-EARLY, C1). The vendor has never sent one (every
    recorded in-session Webull row is stamped), but the guard may not rely on
    that, so a book counts as measured only if the time it took as its own is a
    vendor stamp that at least one row actually carries
    (:func:`_a_row_carries_the_books_own_stamp`). A row stamped by an EARLIER
    cycle and kept in the warm cache does not count: it measures that row, not
    this book (Opus review of DRIVE-EARLY-FOLLOW, K1). A book that is not
    measured has the floor applied exactly as a source that states no basis.

    ``None`` when either timestamp is missing or naive: a book that cannot say
    when it was struck is not allowed to be today's. Unknown is not zero.
    """
    ingest = getattr(snapshot, "ingest_ts", None)
    stamp = getattr(snapshot, "snapshot_ts", None)
    for moment in (ingest, stamp):
        if not isinstance(moment, dt.datetime) or moment.tzinfo is None:
            return None
    try:
        age = float(snapshot.data_age_s)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(age) or age < 0.0:
        return None
    stamped = bool(snapshot.publisher_stamped)
    if not stamped and (snapshot.age_basis is None
                        or not _a_row_carries_the_books_own_stamp(snapshot)):
        age = max(age, ASSUMED_BOOK_DELAY_S)
    captured = ingest - dt.timedelta(seconds=age)
    if stamped:
        captured = min(captured, stamp)
    return captured


def book_refusal(snapshot: ChainSnapshot, reading: DriveReading) -> str | None:
    """Why this book may not price an entry at ``reading.at``, or ``None``.

    The drive may enter from 09:31, so the question the old 09:46 start answered
    by arithmetic is asked of the book itself: captured at or after the official
    open of the decision's own session, or refused. See :func:`book_captured_at`.
    The words name both clocks, because "no contract in the band" is what the
    caller would otherwise say about a book that was never eligible.
    """
    session = session_for(reading.at.astimezone(ET).date())
    if session is None:
        return ("there is no session on the decision's date, so there is no "
                "official open to hold the book's capture time against")
    captured = book_captured_at(snapshot)
    if captured is None:
        return ("the book carries no usable capture time (a missing or naive "
                "timestamp), so it cannot be shown to be today's")
    opened = session.open.astimezone(ET)
    if captured < opened:
        return (f"the book was captured at {captured.astimezone(ET):%H:%M:%S} ET, "
                f"before the official open at {opened:%H:%M} ET: it is the "
                f"previous session's book wearing today's timestamp")
    return None


def _row_predates_open(quote: OptionQuote, opened: dt.datetime) -> bool:
    """Whether this ROW's own venue quote time is before the official open.

    A book can be stamped after the bell as a whole (its median row is) while a
    contract not updated since yesterday still carries last session's quote
    time. ``None`` is not "before": an unstamped row is judged by the book,
    which is what every source but Webull ships. A naive stamp cannot be shown
    to be after the bell and counts as before it.
    """
    at = getattr(quote, "quoted_at", None)
    if at is None:
        return False
    if not isinstance(at, dt.datetime) or at.tzinfo is None:
        return True
    return at < opened


STAGES: tuple[str, ...] = ("window", "rich", "decay", "side", "open", "delta",
                           "liquidity", "budget", "offered", "cost", "held", "cooloff")
"""The hard constraints ``select_contract`` applies to every contract, **in the order it
applies them**, by name.

Nearest expiry first is how a contract is *chosen*; these are how a contract is
*admitted*, and the order is part of the contract: the funnel in :func:`drive_funnel`
counts survivors in this order, and ``offered`` (the caller's pricing function) is
asked only of a contract that survived every stage before ``offered``.

``held`` is LAST on purpose (DRIVE-NEXT-BEST): a contract the book already holds is removed
from the candidate set, and it is the last stage so that "removed by ``held``" means exactly
"a contract that passed every other rule and was not bought because it is already held" --
which is the sentence the page prints when the only candidate is a lot the book carries. With
nothing held it removes nothing and the funnel's text is the text it always was.

``cooloff`` is after it for the same reason (DRIVE-NEXT-BEST, round 2): a contract the engine
will refuse this tick because it was just sold -- for a profit (a 15-trading-minute re-buy
window) or at a loss (the cooling-off window) -- is not a candidate. It is the same arithmetic as
the engine's own (``Engine.cooled_off`` calls ``_cooling_off`` and ``_profit_cooloff``), applied
before ranking: the drive nominated the top-ranked cooled-off contract, the engine refused it,
and the cycle ended (7 to 14 cycles an hour on the recorded mornings)."""

RULE_OF: dict[str, str] = {"offered": "budget"}
"""Stages that are one RULE applied twice. The lab budget is tested against the recorded ask
(``budget``) and again against the price the contract would actually be offered at
(``offered``); a contract over budget at its ask is nearly always over it at its offer too, and
lifting "the budget" lifts both. Counting them as two refusals would make the budget unable to
ever be the only rule that refused a contract."""


def liquidity_shortfall(q: OptionQuote, config: dict) -> str | None:
    """The first part of R3's test this quote fails, or ``None`` when it passes.

    Written for the sentence that explains a refusal, so that "the liquidity gate" can say
    WHICH of its four terms refused. It follows :func:`tbot.risk.rules.passes_liquidity`
    term for term and in its order; ``test_the_liquidity_reason_drifted_from_the_gate``
    holds the two together over a grid, because a reason that disagrees with the gate it
    explains is worse than none.
    """
    mid = q.mid
    if mid is None or mid <= 0:
        return "no two-sided quote"
    if mid < config["min_premium"]:
        return "premium under the floor"
    frac = q.spread_fraction
    if frac is None or frac > config["max_spread_fraction"]:
        return "spread over the limit"
    if not q.open_interest >= config["min_open_interest"]:
        return "open interest under the floor"
    return None


@dataclass(frozen=True, slots=True)
class DriveFilter:
    """Every hard constraint of :func:`select_contract` as a named pure test, built once.

    **One definition of "a contract the drive may buy".** The selection loop and the
    funnel that explains an empty selection (:func:`drive_funnel`) both ask this object, so
    the sentence the operator reads cannot drift from the decision: the refusal was once
    explained by a hand-written sentence naming four rules and omitting the fifth that
    bound (13 Oct 2026, 44 books, the decay ceiling).

    Each ``*_ok`` method is ``True`` when the contract PASSES that stage and none has a
    side effect. :meth:`refusals` applies them in :data:`STAGES` order and stops after
    ``limit`` failures, so ``limit=1`` is exactly the short-circuit the loop always was:
    ``offered`` is asked once per contract, and only of a contract that passed every
    stage before it.
    """

    right: str
    asof: dt.date
    max_dte: int
    vols: dict[dt.date, VolReading] | None
    decay_ceiling: float
    assumed_decay: float
    opened: dt.datetime
    delta_lo: float
    delta_hi: float
    config: dict
    budget: float
    offered: Callable[[OptionQuote], float | None] | None
    held: frozenset[str] = frozenset()
    """OCC symbols of the contracts the book already holds (DRIVE-NEXT-BEST): the last stage
    removes them from the candidate set. Empty by default, which is the selection as it was."""
    cooled: Mapping[str, object] = field(default_factory=dict)
    """``{occ: CoolOff}`` for the contracts the engine will refuse this tick for a re-buy
    cool-off (``CycleResult.cooled_off``, the engine's own reading at the cycle's clock). Values
    are read by attribute (``until``, ``kind``). Empty by default: the selection as it was."""
    rich_band: float = FAIR_BAND
    """How many volatility points over realised an expiry may be priced before it is skipped as
    rich: the drive's own line (``drive_rich_band``), the shared :data:`FAIR_BAND` by default."""

    @classmethod
    def build(cls, reading: DriveReading, *, asof: dt.date, config: dict,
              vols: dict[dt.date, VolReading] | None, budget: float | None,
              offered: Callable[[OptionQuote], float | None] | None,
              held: Collection[str] | None = None,
              cooled_off: Mapping[str, object] | None = None,
              float_in_force: float | None = None) -> DriveFilter:
        """The constants of one selection. ``reading`` must be a firing reading.

        ``float_in_force`` (FRIDAY-MODE item 4) is the book's mandate, handed to
        :func:`lab_budget` so the budget the caller computed with it
        (:func:`drive_budget`) is not clamped back to the declared capital here.

        ``cooled_off`` is the engine's ``{occ: CoolOff}`` for this cycle; ``None`` and empty are
        the selection as before the argument existed.

        ``held`` is the set of OCC symbols the book already holds
        (:func:`tbot.compute.drive_next_best.held_contracts`); ``None`` and empty are the same
        selection as before the argument existed."""
        opened = session_for(reading.at.astimezone(ET).date()).open  # type: ignore[union-attr]
        right = "C" if reading.direction == "up" else "P"
        # `lab_budget` FIRST: `min` keeps its first argument unless a later one is
        # strictly less, so a NaN from a broken equity read falls back to the lab
        # budget rather than admitting every ask (`ask * 100 > nan` is False).
        budget = (lab_budget(config, float_in_force) if budget is None
                  else min(lab_budget(config, float_in_force), float(budget)))

        # The decay ceiling the desk path already enforces, derived from the exit
        # ladder rather than chosen: a position held the full `max_hold_hours`
        # spends at most `max_hold_hours / SESSION_HOURS` of one day's theta, so a
        # contract decaying faster than `theta_budget * SESSION_HOURS /
        # max_hold_hours` has spent its whole budget before the clock runs out.
        #
        # **This path had no theta test at all, and it is the path that has placed
        # every real order this bot has ever sent.** `app.py` computes exactly this
        # ceiling and drops candidates above it before ranking, but `drive_intents`
        # is built and returned before that loop, and this function ended on
        # `min(affordable)` -- it takes the nearest expiry on purpose.
        #
        # Measured on the live ledger, where all nine entry decisions carry
        # `"strategy": "opening_drive"`: seven were struck at 95-97% of premium a
        # day against a 65% ceiling twenty lines away in another file. The
        # 2026-09-15 fill that lost $39 carried theta -0.938 on a $0.97 premium --
        # 96.7% a day. Replayed over this repository's own five-session tape,
        # 1-DTE expectancy is -$7.75 a trade against -$0.56 at 6-8 DTE.
        #
        # It is not an edge and must not be described as one. It stops the account
        # bleeding out before it reaches the thirty observations that would show
        # whether an edge exists.
        #
        # The horizon is the `entry_decay_horizon_hours` setting, NOT the ladder's
        # `max_hold_hours` (QUICK-PROFIT, 2026-10-05: an exit setting must not move entries as
        # a side effect). One hour by default since 13 Oct 2026 (a 130% a day ceiling; the
        # operator: "Even short trades with profits are good"), two on a prod profile and for
        # a configuration that names none (65%); see `tbot.risk.exits.entry_decay_horizon_
        # hours`. The signal desk reads the same function (`app._candidate_universe`'s call
        # site).
        rules = ExitRules()
        decay_ceiling = (float(config.get("theta_budget", rules.theta_budget))
                         * SESSION_HOURS
                         / max(entry_decay_horizon_hours(config), 1e-9))
        return cls(
            right=right, asof=asof, max_dte=int(config.get("max_dte", 45)),
            vols=vols, decay_ceiling=decay_ceiling,
            assumed_decay=rules.assumed_daily_decay, opened=opened,
            delta_lo=float(config["single_leg_delta_min"]),
            delta_hi=float(config["single_leg_delta_max"]),
            config=config, budget=budget, offered=offered,
            held=frozenset(held or ()), rich_band=drive_rich_band(config),
            cooled=dict(cooled_off or {}))

    # ------------------------------------------------------------- the stages
    def in_window(self, q: OptionQuote) -> bool:
        return MIN_DTE <= (q.expiry - self.asof).days <= self.max_dte

    def not_rich(self, q: OptionQuote) -> bool:
        # An expiry the surface has no reading for is refused, by name (FRIDAY-MODE item 6).
        if _is_unmeasured(self.vols, q.expiry):
            return False
        # The drive's own band, NOT the shared FAIR_BAND the desk and the page read: at its
        # default the two are the same number and this is `richness is RICH` exactly.
        return not _is_rich(self.vols, q.expiry, self.rich_band)

    def decay_per_day(self, q: OptionQuote) -> float:
        """Fraction of its premium this contract loses to time in a day.

        Unknown is not zero, and zero is the permissive answer here: a missing or
        non-negative theta is charged at the rate the exit ladder will manage the
        position under, which is over the ceiling and therefore refused. The desk
        path reasons identically. This is the rate REPORTED for an unreadable contract
        (the assumed one); whether it is REFUSED is :meth:`decay_is_unreadable`.
        """
        decay = daily_decay_fraction(q.theta, q.mid)
        return self.assumed_decay if decay is None else decay

    def decay_is_unreadable(self, q: OptionQuote) -> bool:
        """True when ``q`` has no usable theta or mid: refused at ANY ceiling.

        **At any horizon, not by arithmetic.** "Over the ceiling" was true because 118.8% a
        day (`assumed_daily_decay`) sits over 65%. A one-hour horizon makes the ceiling 130%,
        which that same comparison would NOT refuse -- every contract with no theta would have
        been admitted by a change that only meant to move the horizon (four tests named it:
        `test_an_unreadable_theta_is_refused_rather_than_read_as_free`). The rule is the
        refusal, so it is the refusal; at two hours the answer is the one the comparison gave.

        **And NaN is unreadable.** `theta >= 0.0` and `abs(nan) / mid > ceiling` are both
        False for NaN, so a contract with a NaN theta (or a NaN mid) passed this stage as a
        slow one and was PICKED at 96% a day. "Unreadable" is decided in one function,
        `tbot.risk.exits.daily_decay_fraction`, which the desk's candidate universe asks
        too: `test_a_nan_theta_passed_the_decay_ceiling`.
        """
        return daily_decay_fraction(q.theta, q.mid) is None

    def slow_enough(self, q: OptionQuote) -> bool:
        return (not self.decay_is_unreadable(q)
                and not self.decay_per_day(q) > self.decay_ceiling)

    def right_side(self, q: OptionQuote) -> bool:
        return not (q.right != self.right or not q.is_standard)

    def quoted_since_open(self, q: OptionQuote) -> bool:
        return not _row_predates_open(q, self.opened)

    def in_delta_band(self, q: OptionQuote) -> bool:
        return self.delta_lo <= abs(q.delta) <= self.delta_hi

    def liquid(self, q: OptionQuote) -> bool:
        return passes_liquidity(q, self.config)

    def fits_at_ask(self, q: OptionQuote) -> bool:
        # The ask, not the mid. The mid is what the contract is worth and the
        # ask is what it costs, and a budget checked against the cheaper of the
        # two is a budget that is exceeded on every fill.
        return not q.ask * 100.0 > self.budget

    def price_of(self, q: OptionQuote) -> float | None:
        """The per-share limit ``q`` would be offered at, or ``None`` when the caller
        has no price for it (then it is judged on its recorded ask, as before)."""
        return None if self.offered is None else self.offered(q)

    def fits_at_offer(self, price: float | None) -> bool:
        # And the price actually offered, which is what the account pays. A
        # non-finite price is refused: `nan * 100 > budget` is False and would
        # admit it.
        return price is None or (math.isfinite(price)
                                 and not price * 100.0 > self.budget)

    def not_held(self, q: OptionQuote) -> bool:
        # A contract the book already holds is not a candidate for a SECOND lot (DRIVE-NEXT-BEST).
        # R2 caps a POSITION (held + new), the drive re-nominated the same top-delta contract
        # after every fill and R2 then refused it: four times on 13 Oct, three of them a re-buy
        # of a lot already held at a loss, each spending the one nomination on a certain
        # refusal while the second-best contract that passed everything went unexamined.
        # "Rank only what you can buy" is applied here, before anything is ranked, and it goes
        # further than R2 on purpose: a second lot of one OCC is the same bet in double size
        # (the 15 Sep stacking defect), so a held contract is excluded whether or not a second
        # lot would fit the cap. R2 itself is untouched and still the authority.
        return q.occ_symbol not in self.held

    def not_cooled_off(self, q: OptionQuote) -> bool:
        # A contract the ENGINE will refuse this tick is not a candidate (DRIVE-NEXT-BEST round
        # 2). After a profitable sale a contract sits on a 15-trading-minute re-buy window, after
        # a loss on the cooling-off window; the drive excluded held contracts and not these, so
        # it nominated the top-ranked cooled-off contract, the engine refused it ("no entry in
        # ...: it was sold for a profit 4 trading minutes ago") and the cycle ended with a
        # second-best contract that passed everything unexamined. The set is the engine's own
        # answer at the cycle's clock (`Engine.cooled_off`, built from the very functions the
        # entry loop asks), so this is never looser than the refusal it anticipates.
        return q.occ_symbol not in self.cooled

    def clears_cost_gate(self, q: OptionQuote, price: float | None) -> bool:
        # R6's friction line, a HARD constraint like every one above, applied before
        # anything is ranked (QUICK-PROFIT-2, F3; CLAUDE.md "rank only what you can buy").
        # The cost gate refuses a contract whose round-trip friction is over the smaller of
        # the quick-profit tier and the ladder's +50% of its premium, over the multiple, and
        # on the opening drive it removed 14 to 53 percent of the contracts R3 admits. The
        # ranking takes the HIGHEST DELTA, which is the widest dollar spread in the
        # band: it picked a contract R6 then refused, and proposed the same refusal every
        # cycle while one that passes sat unexamined -- 21 percent of drive cycles at a
        # $130 budget and 61 percent at $250. The very arithmetic R6 runs
        # (`tbot.risk.cost_gate`), on the limit the contract would be offered at when the
        # caller priced it (`offered`) and on its ask otherwise (a lower bound, so never
        # looser than R6). Last, after `offered`, so the caller's `priced` list still holds
        # every contract that reached the price test and the refusal can be explained.
        return passes_cost_gate(q.round_trip_friction(), q.ask, self.config,
                                limit_price=price)

    # ----------------------------------------------------------- the sequence
    def refusals(self, q: OptionQuote, *, limit: int = 1) -> list[str]:
        """The stages ``q`` fails, in :data:`STAGES` order, stopping once ``limit``
        distinct RULES have refused it (:data:`RULE_OF`: the budget is one rule applied to
        the ask and again to the offered price).

        ``[]`` means the contract is admitted. With ``limit=1`` a stage after the first
        failure is never evaluated -- which is what keeps ``offered`` from being asked
        about a contract that was already refused, and the caller's ``priced`` list
        exactly what it was.
        """
        out: list[str] = []
        rules: set[str] = set()

        def failed(stage: str, passed: bool) -> bool:
            if not passed:
                out.append(stage)
                rules.add(RULE_OF.get(stage, stage))
            return len(rules) >= limit

        if failed("window", self.in_window(q)):
            return out
        if failed("rich", self.not_rich(q)):
            return out
        if failed("decay", self.slow_enough(q)):
            return out
        if failed("side", self.right_side(q)):
            return out
        if failed("open", self.quoted_since_open(q)):
            return out
        if failed("delta", self.in_delta_band(q)):
            return out
        if failed("liquidity", self.liquid(q)):
            return out
        if failed("budget", self.fits_at_ask(q)):
            return out
        price = self.price_of(q)
        if failed("offered", self.fits_at_offer(price)):
            return out
        if failed("cost", self.clears_cost_gate(q, price)):
            return out
        # Last, so a contract removed here passed every other rule (see STAGES). It was priced
        # first, which is why the caller's `priced` record leaves a held contract out.
        if failed("held", self.not_held(q)):
            return out
        failed("cooloff", self.not_cooled_off(q))
        return out


def select_contract(snapshot: ChainSnapshot, reading: DriveReading, *,
                    asof: dt.date, config: dict,
                    vols: dict[dt.date, VolReading] | None = None,
                    budget: float | None = None,
                    offered: Callable[[OptionQuote], float | None] | None = None,
                    held: Collection[str] | None = None,
                    cooled_off: Mapping[str, object] | None = None,
                    float_in_force: float | None = None,
                    ) -> OptionQuote | None:
    """The one contract the lab may buy on this drive, or ``None``.

    ``float_in_force`` (FRIDAY-MODE item 4) is the book's mandate; see :func:`lab_budget`. The
    funnel and the arms take the same argument, so the sentence the operator reads is the
    decision's own arithmetic. ``None`` is the declared capital, as before.

    ``held`` (DRIVE-NEXT-BEST) is the OCC symbols the book already holds. A held contract is
    not a candidate for a second lot: it is removed from the candidate set before the highest
    delta is taken, so the drive proposes the best of the REST (the same expiry's next contract,
    or the next expiry's) and returns ``None`` when nothing else passes. It is a hard
    constraint applied before ranking, like every other: R2 would refuse ``held + new`` over
    the cap, and nominating it spent the drive's one proposal on a certain refusal while a
    contract it could add went unexamined. ``None`` and empty are the selection as it was.

    ``cooled_off`` (DRIVE-NEXT-BEST round 2) is the engine's ``{occ: CoolOff}`` for this cycle:
    the contracts it will refuse for a re-buy cool-off (sold for a profit inside the window, or
    closed at a loss inside the cooling-off). They are excluded the same way, as the stage after
    ``held``, so the drive proposes the best contract the engine will not turn away.

    ``offered`` returns the per-share limit a contract would ACTUALLY be offered
    at -- the corrected limit, which on a shifted mark is above the recorded
    ask -- and the budget is applied to that too, before anything is ranked.
    Checked only against the recorded ask, the drive ranked a contract whose
    shifted limit the caller then refused, and since the drive offers exactly
    one contract it traded nothing while a cheaper contract in the band would
    have fitted at its own shifted price. That is "rank only what you can buy"
    one step later in the pipeline. ``None`` from ``offered`` means the contract
    could not be priced here; it is judged on its recorded ask, as before, and
    the caller's own pricing gate still refuses it whole.

    ``budget`` can only TIGHTEN :func:`lab_budget`, never loosen it: the caller
    passes :func:`drive_budget` -- the lab's share of what the account can
    actually pay (``affordable_cap``, live float equity) -- and the tighter of
    the two is used. ``lab_budget`` alone is built
    from the declared capital, so on a drawn-down book it picked the one
    contract R2 then refused, and the drive -- which offers exactly one --
    traded nothing while a contract the account could buy sat in the band.

    Every hard constraint is applied **before** anything is compared: expiry
    floor and cap, side, liquidity, the delta band, the lab budget and **R6's
    friction line** (:func:`tbot.risk.cost_gate.passes_cost_gate`, the arithmetic the
    risk engine runs; QUICK-PROFIT-2). Ranking
    first and filtering afterwards is the mistake that once put contracts the
    account could never afford at the top of every list while 23 affordable ones
    went unexamined -- and, with the operator's lower cost multiple, put the
    widest-spread contract in the band at the top of every list for R6 to refuse
    on every cycle.

    Among what survives, the **highest delta** wins. That is not a preference
    for expensive contracts -- the budget has already excluded those -- it
    follows from the hold. R4's own measurement is that a delta-0.11 contract
    needs TSLA to move $4.61 to gain $50, and the exit ladder closes this
    position after two trading hours, against a one-sigma hourly move of $3.49.
    A target that needs more than the hold can plausibly deliver is not a target.

    Expiries are walked nearest-first and the first one with a tradeable
    contract wins, rather than the nearest one being taken and the strategy
    refusing when it happens to be illiquid. The nearest expiry is frequently
    the thinnest, and "propose nothing" is how a subsystem ends up built, tested
    and never called.

    ``vols`` is the term structure the view has already computed, and it is a
    hard constraint here like every other one: an expiry the surface calls RICH
    is skipped and the walk falls through to the next. Nothing between this
    function and the venue read implied volatility before it -- the desk path
    re-weights every scored candidate through :func:`apply_volatility` and this
    path never called it, R10 is inert because ``RuleContext`` is built without
    ``front_iv`` or ``baseline_iv``, and "TSLA lists an expiry every session",
    so a nearest-first walk bought the front of the curve every morning with no
    check on what it was paying.

    Re-measured here rather than argued, by replaying this repository's own
    2026-09-03 capture through this function with the shipped configuration
    (lab budget $125, delta band 0.08-0.65, ``MIN_DTE`` 1): it selects
    ``TSLA260904C00395000`` at an ask of **$1.19** -- one day to expiry, delta
    0.128, implied **82.8%**, which is **9.9 points above even its own expiry's
    72.9% at-the-money median** (strikes within 5% of the $372.81 spot), with
    theta at **95.8% of its $1.165 mid per day**. The exit ladder closes this
    position after about two trading hours, so nearly all of that premium is
    bought and never used. :mod:`tbot.compute.volatility`'s own measured table,
    taken one session later against 21-day realised of 43.1%, is the same shape:
    the zero-day expiry at **+19.4** points while every expiry from five days
    out was priced **3.4 to 8.8 points below** realised.

    A skip rather than a penalty, because there is no score here to penalise:
    this path's confidence is a policy constant, and multiplying a constant by a
    relative-value factor would dress it as a measurement. Falling through
    rather than refusing outright, because that same table says the front was
    rich while the rest of the curve was cheap.

    **What the skip costs, measured on that same capture, in both directions.**
    Re-run with the front expiry marked RICH, an ``up`` drive moves from
    ``TSLA260904C00395000`` (1 DTE, delta 0.1278, implied 82.8%, ask $1.19) to
    ``TSLA260909C00410000`` (6 DTE, delta 0.0914, implied 52.5%, ask $1.09),
    which is the intended effect. A ``down`` drive moves from
    ``TSLA260904P00355000`` to **nothing at all**. The entire affordable set on
    that book is seven contracts: five at 1 DTE -- and the only two puts among
    the seven are both in that five -- while the only two contracts further out,
    at 6 and 8 DTE, are both calls. So once the front is skipped there is no put
    left to express the direction, and on a book shaped like that one this
    strategy can take an up move and cannot take a down move. Refusing is the
    safe direction and nothing here is loosened to avoid it, but "the drive can
    no longer take a down move on a rich front" is a real cost of this change
    and is written down rather than left to be discovered live.

    **It also buys volatility cheapness with delta, and both sides move.** The
    highest-delta rule above is argued from the hold, and that argument does not
    stop applying here. On R4's own arithmetic -- a $50 gain needs roughly
    ``50 / (100 * delta)`` of underlying move at first order, which reproduces
    R4's quoted $4.61 at delta 0.1085 -- the contract given up needs **$3.91**
    and the one selected in its place needs **$5.47**, against a one-sigma
    hourly move of $3.49, so about $4.94 over the roughly two trading hours the
    exit ladder holds for. The replacement therefore needs *more* than a
    one-sigma two-hour move where the contract it replaces needed less, and its
    delta 0.0914 is below the 0.11 that same paragraph already calls marginal.
    Against that, the volatility saving is large and measured: 52.5% implied
    against 82.8%, on a contract whose theta was 95.8% of its mid per day. Both
    numbers are stated because only one of them was, and an argument that moves
    one side of a trade and reports one side of it is not a measurement.
    """
    if not reading.fires or reading.direction not in ("up", "down"):
        return None

    # **The book must be today's -- a hard constraint, before anything is
    # ranked.** The drive may enter from 09:31, which is inside the window in
    # which a delayed chain still holds the previous session's last book. A
    # refusal is logged, because the caller can only say "no contract in the
    # band" about a book that was never eligible.
    stale = book_refusal(snapshot, reading)
    if stale is not None:
        log.info("opening drive: no contract selected, %s", stale)
        return None
    flt = DriveFilter.build(reading, asof=asof, config=config, vols=vols,
                            budget=budget, offered=offered, held=held, cooled_off=cooled_off,
                            float_in_force=float_in_force)

    affordable: dict[dt.date, list[OptionQuote]] = {}
    for q in snapshot.quotes:
        # The named stages, in STAGES order, short-circuited at the first refusal. This is
        # the very object `drive_funnel` asks to explain an empty selection, so the
        # sentence the operator reads is this decision's own arithmetic and not a second
        # copy of it.
        if flt.refusals(q):
            continue
        affordable.setdefault(q.expiry, []).append(q)

    if not affordable:
        return None
    # Ties broken on the symbol so the same chain always produces the same
    # choice: a strategy that picks differently on a replay cannot be audited
    # against what it did live.
    nearest = min(affordable)
    return max(affordable[nearest], key=lambda q: (abs(q.delta), q.occ_symbol))


# ------------------------------------------------------------------ the funnel
_STAGE_LABEL = {
    "window": "the expiry window",
    "rich": "the rich-expiry skip",
    "decay": "the decay ceiling",
    "open": "the quote-after-open check",
    "delta": "the delta band",
    "liquidity": "the liquidity gate",
    "budget": "the lab budget",
    "offered": "the offered-price budget",
    "cost": "the cost gate",
    "held": "the already-held exclusion",
    "cooloff": "the re-buy cool-off exclusion",
}
"""How the stage that EMPTIED the funnel is named. A stage is named here only when it is the
one that took the count to zero, so "the delta band" or "the liquidity gate" in a refusal
means that stage was the binding one, never that it is merely on a list."""

_STAGE_SHORT = {
    "window": "window", "rich": "not rich", "decay": "decay", "open": "fresh",
    "delta": "delta", "liquidity": "liquid", "budget": "budget",
    "offered": "offer", "cost": "cost", "held": "not held",
    "cooloff": "not cooling off",
}
"""The survivor list's terse names, each followed by how many were LEFT after that stage. None
of them reads as an accusation: a stage with survivors is named by what passed it, and the
words "delta band" and "liquidity gate" are spent only on the stage that emptied the funnel."""

_ALONE_NAME = {
    "window": "expiry window", "rich": "rich-expiry skip", "decay": "decay ceiling",
    "open": "quote-after-open check", "delta": "delta limits", "budget": "lab budget",
    "offered": "offered price", "cost": "cost gate",
    "held": "already-held exclusion",
    "cooloff": "re-buy cool-off",
}
_SHORTFALL_NAME = {
    "no two-sided quote": "missing two-sided quote",
    "premium under the floor": "premium floor",
    "spread over the limit": "spread limit",
    "open interest under the floor": "open-interest floor",
}


@dataclass(frozen=True, slots=True)
class FunnelStage:
    """One stage of the selection, as counted over one book."""

    stage: str
    reached: int
    """Contracts that survived every earlier stage."""
    removed: int
    """Contracts this stage was the FIRST to refuse."""
    left: int
    """Contracts that survived this stage and every one before it."""
    alone: int
    """Contracts of the drive's side that fail this stage's rule and **no other**: lifting
    that one rule would have left them as candidates. Always 0 for ``side``, which is the
    direction and not a rule, and for ``offered``, which shares the lab budget's rule and
    reports under ``budget`` (:data:`RULE_OF`)."""
    detail: str | None
    """The nearest miss among the contracts this stage removed, in words."""


@dataclass(frozen=True, slots=True)
class DriveFunnel:
    """What :func:`select_contract`'s stages left, stage by stage, for one book.

    Built by :func:`drive_funnel` from the SAME :class:`DriveFilter` the selection runs,
    so ``survivors`` is the candidate set the selection ranked and :attr:`first_zero` names
    the stage that emptied it. It is a record, not a decision: nothing here is read back by a
    trading path.
    """

    right: str
    rows: int
    unreadable: int
    max_dte: int
    budget: float
    stages: tuple[FunnelStage, ...]
    survivors: tuple[OptionQuote, ...]
    alone_items: tuple[tuple[str, int, str | None], ...]
    """``(rule, contracts, nearest miss)``, most contracts first: each is a rule whose
    removal ALONE would have left that many candidates."""
    rich_alone: tuple[OptionQuote, ...] = ()
    """The contracts of the drive's side that the rich-expiry skip refused **and no other
    rule did** (LEARN-RICH-SHADOW), in book order: exactly the quotes counted under ``rich`` in
    ``alone``. These are what the drive would have proposed with that one rule lifted. A
    record, not a decision: nothing on a trading path reads it, and it is empty by default,
    which is the funnel as it was. Rank them with :func:`rank_like_the_drive`."""

    @property
    def first_zero(self) -> str | None:
        """The first stage, in :data:`STAGES` order, after which nothing survives.

        ``None`` when something survives (the selection then has a candidate), and ``None``
        for a book with no contracts at all, which :meth:`lead` says in its own words."""
        if self.survivors or self.rows - self.unreadable <= 0:
            return None
        return next((s.stage for s in self.stages if s.left == 0), None)

    def lead(self) -> str:
        """The binding stage, first, in one clause: what the sentence leads with."""
        if self.rows - self.unreadable <= 0:
            return ("no contract: the chain held no contracts" if self.rows == 0
                    else f"no contract: all {self.rows} could not be read")
        zero = self.first_zero
        if zero is None:
            return "no contract passes the drive's filters"
        st = next(s for s in self.stages if s.stage == zero)
        if zero == "window":
            return (f"no contract: 0 of {st.reached} are inside "
                    f"{MIN_DTE}-{self.max_dte} DTE")
        if zero == "side":
            return (f"no contract: {st.reached} in the window and none is a "
                    f"standard {'call' if self.right == 'C' else 'put'}")
        if zero == "held":
            # Every contract that passed all ten other rules is one the book already holds
            # (DRIVE-NEXT-BEST). Said as that and not as a rule that bound, because nothing
            # is wrong with the contract: the drive does not buy a second lot of a contract
            # it carries, and there is no other candidate.
            which = f" ({st.detail})" if st.detail else ""
            only = ("the only candidate is already held" if st.removed == 1 else
                    f"all {st.removed} candidates are contracts the book already holds")
            return (f"no candidate: {only}{which}; the drive does not buy a second lot "
                    f"of a contract it holds, and nothing else passes its filters")
        if zero == "cooloff":
            # Every contract that passed all the other rules is one the engine will refuse this
            # tick because it was just sold (DRIVE-NEXT-BEST round 2): named with the time it
            # is free again, so the operator does not read a refusal as a broken filter.
            which = f" {st.detail}" if st.detail else ""
            only = ("the only candidate is" if st.removed == 1 else
                    f"all {st.removed} candidates are")
            return (f"no candidate: {only} on its re-buy cool-off{which}; the engine refuses "
                    f"a contract inside it, and nothing else passes the drive's filters")
        inner = f"{st.reached} reached it"
        if st.detail:
            inner += f"; {st.detail}"
        return f"no contract: 0 left after {_STAGE_LABEL[zero]} ({inner})"

    def _alone(self, *, detail: bool, items: int = 3) -> str:
        if not self.alone_items:
            return "no contract fails just one rule"
        parts = [f"{name} {n}" + (f" ({d})" if detail and d and i < 2 else "")
                 for i, (name, n, d) in enumerate(self.alone_items[:items])]
        return "candidates if lifted alone: " + ", ".join(parts)

    def _counts(self, *, skip_noops: bool) -> str:
        parts = []
        for s in self.stages:
            if s.stage in ("held", "cooloff") and s.removed == 0:
                # The stage exists only when the book holds something it could have removed;
                # with nothing held the counts are the counts they always were.
                continue
            if skip_noops and s.removed == 0 and s.stage != "window":
                continue
            short = (("calls" if self.right == "C" else "puts") if s.stage == "side"
                     else _STAGE_SHORT[s.stage])
            label = f"{short} {s.left}"
            if s.stage == "window" and self.unreadable:
                label += f" ({self.unreadable} unreadable)"
            parts.append(label)
            if s.left == 0:
                break
        return "left: " + ", ".join(parts)

    def compose(self, lead: str, max_chars: int) -> str:
        """``lead``, then what the funnel adds, never longer than ``max_chars``.

        The binding stage goes FIRST and is never dropped to make room: the refusal table
        clips a detail at 400 characters, and a clip that took the stage off the end of a
        sentence that opened with a list of counts is how the reader would be told a rule
        bound without being told which. What gives way, in order, is the count of stages
        that removed nothing, the third rule's figures, the second's, and last of all the
        counts. ``lead`` itself is returned whole when nothing fits beside it: a caller's
        own sentence is never cut here, the ledger's clip is the only thing that may take
        its tail.
        """
        full, lean = self._counts(skip_noops=False), self._counts(skip_noops=True)
        ladder = (
            (self._alone(detail=True), full),
            (self._alone(detail=True), lean),
            (self._alone(detail=True, items=2), lean),
            (self._alone(detail=False), lean),
            (self._alone(detail=False, items=1), lean),
            (self._alone(detail=False, items=1),),
        )
        for extra in ladder:
            text = "; ".join((lead, *extra))
            if len(text) <= max_chars:
                return text
        return lead

    def sentence(self, max_chars: int = 400) -> str:
        """The funnel's own sentence, binding stage first."""
        return self.compose(self.lead(), max_chars)


def _finite(x: object) -> bool:
    return isinstance(x, (int, float)) and math.isfinite(x)


def _nearest_miss(flt: DriveFilter, stage: str, group: list[OptionQuote]) -> str | None:
    """The contract in ``group`` that came closest to passing ``stage``, in words.

    ``group`` holds contracts that fail ``stage``. ``None`` where there is nothing honest to
    say; a figure that cannot be computed is never replaced by a guess.
    """
    if not group:
        return None
    cfg = flt.config
    if stage == "window":
        return f"{len(group)} outside {MIN_DTE}-{flt.max_dte} DTE"
    if stage == "rich":
        # The least rich expiry among those skipped, against the DRIVE's own band (never the
        # shared FAIR_BAND: with the band widened the page would otherwise print a line the
        # drive is not applying). One expiry reads as the sentence the operator asked for --
        # "16 Oct is +7.8 pts over realised, the band is +5" -- and several say which is
        # the nearest to passing.
        rated = [(flt.vols[q.expiry].premium, q.expiry) for q in group
                 if flt.vols and q.expiry in flt.vols
                 and _finite(flt.vols[q.expiry].premium)]
        # An expiry the surface has NO reading for is refused by this stage too (FRIDAY-MODE
        # item 6), and it is said by name and apart from the rich ones: "no volatility reading
        # for 18 Dec" is a thin surface, not a price over the band, and the operator must be able
        # to tell the two apart.
        unmeasured = sorted({q.expiry for q in group if _is_unmeasured(flt.vols, q.expiry)})
        unread = (f"no volatility reading for "
                  f"{', '.join(f'{e:%d %b}' for e in unmeasured[:3])}"
                  + (f" and {len(unmeasured) - 3} more" if len(unmeasured) > 3 else "")
                  if unmeasured else None)
        if not rated:
            return unread
        premium, expiry = min(rated, key=lambda t: (t[0], t[1]))
        expiries = {e for _, e in rated}
        band = f"{flt.rich_band * 100:g}"
        head = "least rich: " if len(expiries) > 1 else ""
        sentence = (f"{head}{expiry:%d %b} is +{premium * 100:.1f} pts over realised, "
                    f"the band is +{band}")
        return f"{sentence}; {unread}" if unread else sentence
    if stage == "held":
        occs = sorted({q.occ_symbol for q in group})
        if not occs:
            return None
        shown = ", ".join(occs[:3]) + (f" and {len(occs) - 3} more" if len(occs) > 3 else "")
        return f"{shown} held"
    if stage == "cooloff":
        # Each contract with the reason and the time it is free again, the earliest first:
        # "until 10:41 ET (TSLA261014C00382500, sold for a profit)". `until` is the engine's
        # own wall-clock answer; absent, the sentence says only that it is cooling off.
        entries = []
        for q in group:
            c = flt.cooled.get(q.occ_symbol)
            until = getattr(c, "free_at", None)
            kind = {"profit": "sold for a profit", "loss": "closed at a loss"}.get(
                getattr(c, "kind", None), "just closed")
            entries.append((until, q.occ_symbol, kind))
        far = dt.datetime.max.replace(tzinfo=dt.UTC)
        entries.sort(key=lambda e: (not isinstance(e[0], dt.datetime),
                                    e[0] if isinstance(e[0], dt.datetime) else far, e[1]))
        until = entries[0][0]
        shown = ", ".join(f"{o}, {k}" for _, o, k in entries[:2])
        if len(entries) > 2:
            shown += f" and {len(entries) - 2} more"
        stamp = (f"until {until.astimezone(ET):%H:%M} ET "
                 if isinstance(until, dt.datetime) else "")
        return f"{stamp}({shown})"
    if stage == "decay":
        rated = [(flt.decay_per_day(q), q) for q in group
                 if _finite(flt.decay_per_day(q))]
        if not rated:
            return None
        rate, best = min(rated, key=lambda t: t[0])
        measured = not flt.decay_is_unreadable(best)
        if not measured and not rate > flt.decay_ceiling:
            # An unreadable theta is refused at any ceiling (DriveFilter.slow_enough), so a
            # charge under the ceiling must not read as though it had been compared and lost.
            return (f"theta unreadable, refused whatever the ceiling "
                    f"({flt.decay_ceiling:.0%} here)")
        return (f"{'slowest' if measured else 'theta unknown, charged'} {rate:.0%}/day "
                f"vs {flt.decay_ceiling:.0%}")
    if stage == "open":
        return f"{len(group)} quoted before the open"
    if stage == "delta":
        gaps = [(max(flt.delta_lo - abs(q.delta), abs(q.delta) - flt.delta_hi), q)
                for q in group if _finite(q.delta)]
        if not gaps:
            return None
        _, best = min(gaps, key=lambda t: t[0])
        return f"nearest {abs(best.delta):.2f} vs {flt.delta_lo:.2f}-{flt.delta_hi:.2f}"
    if stage == "liquidity":
        tally: dict[str, int] = {}
        for q in group:
            kind = liquidity_shortfall(q, cfg) or "liquidity"
            tally[kind] = tally.get(kind, 0) + 1
        words = {
            "no two-sided quote": "no two-sided quote",
            "premium under the floor": f"premium under ${float(cfg['min_premium']):.2f}",
            "spread over the limit":
                f"spread over {float(cfg['max_spread_fraction']):.0%}",
            "open interest under the floor":
                f"open interest under {float(cfg['min_open_interest']):.0f}",
        }
        return ", ".join(f"{words.get(k, k)} on {n}"
                         for k, n in sorted(tally.items(), key=lambda kv: -kv[1]))
    if stage in ("budget", "offered"):
        # One rule applied to the ask and to the offered price: what the contract costs
        # is the worse of the two, which is what the account would pay.
        costs: list[float] = []
        unusable = False
        for q in group:
            price = flt.price_of(q)
            if price is not None and not math.isfinite(price):
                unusable = True
                continue
            cost = max(q.ask, price) if price is not None and _finite(q.ask) else q.ask
            if _finite(cost):
                costs.append(cost)
        if not costs:
            return "an unusable offered price" if unusable else None
        return f"cheapest ${min(costs) * 100:,.0f} vs ${flt.budget:,.2f}"
    if stage == "cost":
        from tbot.compute.repricer import round_to_tick

        best_gate = None
        for q in group:
            friction = q.round_trip_friction()
            if friction is None or not math.isfinite(friction):
                continue
            price = flt.price_of(q)
            if price is None or not math.isfinite(price) or price <= 0.0:
                if not _finite(q.ask) or q.ask <= 0.0:
                    continue
                price = round_to_tick(float(q.ask), "up")
            gate = cost_gate(friction, price, cfg)
            if best_gate is None or friction < best_gate.friction:
                best_gate = gate
        if best_gate is None:
            return "friction unknown"
        return (f"lowest friction ${best_gate.friction:.2f} vs the "
                f"${best_gate.friction_ceiling:.2f} the gate admits")
    return None


def _alone_detail(flt: DriveFilter, stage: str, group: list[OptionQuote]) -> str | None:
    """The nearest miss among contracts ONLY ``stage`` refused: where the group is one
    kind of liquidity shortfall, its figure rather than a tally."""
    if stage != "liquidity":
        return _nearest_miss(flt, stage, group)
    cfg = flt.config
    kind = liquidity_shortfall(group[0], cfg)
    if kind == "spread over the limit":
        spreads = [q.spread_fraction for q in group if _finite(q.spread_fraction)]
        if spreads:
            return (f"tightest {min(spreads):.1%} vs "
                    f"{float(cfg['max_spread_fraction']):.0%}")
    if kind == "open interest under the floor":
        oi = [q.open_interest for q in group if _finite(q.open_interest)]
        if oi:
            return f"most {max(oi):,.0f} vs {float(cfg['min_open_interest']):.0f}"
    if kind == "premium under the floor":
        mids = [q.mid for q in group if q.mid is not None]
        if mids:
            return f"highest ${max(mids):.2f} vs ${float(cfg['min_premium']):.2f}"
    return None


def drive_funnel(snapshot: ChainSnapshot, reading: DriveReading, *,
                 asof: dt.date, config: dict,
                 vols: dict[dt.date, VolReading] | None = None,
                 budget: float | None = None,
                 offered: Callable[[OptionQuote], float | None] | None = None,
                 held: Collection[str] | None = None,
                 cooled_off: Mapping[str, object] | None = None,
                 float_in_force: float | None = None,
                 ) -> DriveFunnel | None:
    """Why :func:`select_contract` found nothing on this book: its own stages, counted.

    The arguments are ``select_contract``'s, and the stages are the same
    :class:`DriveFilter`'s, so ``survivors`` is the candidate set the selection would rank
    and an empty one is the selection's ``None``. ``None`` here when the drive does not fire
    or the book was refused whole (:func:`book_refusal`): those are not funnel questions, and
    the caller has its own sentence for each.

    **Every contract is judged on every stage until it has failed two**, which is what finds
    the rule that refused a contract alone. ``offered`` is therefore asked of contracts the
    selection never priced, so pass a pricing function with no side effects: the selection's
    own ``offered`` records what it was asked, and the refusal sentence reads that record.

    Read-only and bounded: one pass over the book, no network, no model, no order. A contract
    whose stages raise is counted as unreadable and the rest are still judged.
    """
    if not reading.fires or reading.direction not in ("up", "down"):
        return None
    if book_refusal(snapshot, reading) is not None:
        return None
    flt = DriveFilter.build(reading, asof=asof, config=config, vols=vols,
                            budget=budget, offered=offered, held=held, cooled_off=cooled_off,
                            float_in_force=float_in_force)

    removed: dict[str, list[OptionQuote]] = {s: [] for s in STAGES}
    alone: dict[str, list[OptionQuote]] = {s: [] for s in STAGES}
    survivors: list[OptionQuote] = []
    unreadable = 0
    for q in snapshot.quotes:
        try:
            failed = flt.refusals(q, limit=2)
        except Exception:
            unreadable += 1
            continue
        if not failed:
            survivors.append(q)
            continue
        removed[failed[0]].append(q)
        rules = {RULE_OF.get(s, s) for s in failed}
        if len(rules) == 1 and "side" not in rules:
            alone[next(iter(rules))].append(q)

    stages: list[FunnelStage] = []
    alive = len(snapshot.quotes) - unreadable
    for s in STAGES:
        group = removed[s]
        near = group if s == "side" else [q for q in group if flt.right_side(q)]
        stages.append(FunnelStage(
            stage=s, reached=alive, removed=len(group), left=alive - len(group),
            alone=len(alone[s]), detail=_nearest_miss(flt, s, near)))
        alive -= len(group)

    items: list[tuple[str, int, str | None]] = []
    for s in STAGES:
        group = alone[s]
        if not group:
            continue
        if s == "liquidity":
            kinds: dict[str, list[OptionQuote]] = {}
            for q in group:
                kinds.setdefault(liquidity_shortfall(q, flt.config) or "liquidity",
                                 []).append(q)
            for kind, qs in kinds.items():
                items.append((_SHORTFALL_NAME.get(kind, kind), len(qs),
                              _alone_detail(flt, s, qs)))
        else:
            items.append((_ALONE_NAME[s], len(group), _alone_detail(flt, s, group)))
    items.sort(key=lambda it: -it[1])          # stable: ties stay in stage order

    return DriveFunnel(
        right=flt.right, rows=len(snapshot.quotes), unreadable=unreadable,
        max_dte=flt.max_dte, budget=flt.budget, stages=tuple(stages),
        survivors=tuple(survivors), alone_items=tuple(items),
        rich_alone=tuple(alone["rich"]))
