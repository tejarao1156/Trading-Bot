"""Potential buys: the trades that are not justified yet, and what would justify them.

The bot answers one question — should I trade right now — and answers "no"
almost every time. That is honest and useless to look at, because a blank screen
cannot distinguish "nothing is close" from "everything is one headline away".

Measured on the live chain, 2026-09-04 at spot $351.55: of 31 affordable
contracts inside the delta band, **23 would clear the 75% threshold if a strong
story broke**. Live news was at 39% and those contracts needed 85%. So the
system was not idle, it was loaded, and the missing input was identifiable and
measurable. That is what this module surfaces.

A watch names the *single binding constraint* on a contract, the level or
confidence that would release it, and the probability of that happening taken
from the option's own implied volatility — never from a fitted model, so the
list can never claim a move is likelier than the market prices it.

That probability is measured over the window the exit rules allow the position
to be held, which is two trading hours, and not over the life of the option. The
distinction is the difference between a panel that is useful and one that is
merely encouraging: a 3% move at 40% implied is 82% likely to be touched before
a 39-day expiry and 3.5% likely inside the hold, and the panel used to print the
82%.

This module proposes nothing and places nothing. It is a reading, like the rest
of the dashboard, and the risk engine remains the only route to an order.
"""

from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass, field
from enum import StrEnum
from functools import lru_cache

from tbot.compute.contracts import ContractRow
from tbot.compute.decision import ACT_THRESHOLD, ContractSignal
from tbot.compute.gex import Walls
from tbot.compute.timeto import market_date
from tbot.compute.volatility import Richness, VolReading
from tbot.config import load_config
from tbot.market_calendar import session_for
from tbot.risk.cost_gate import passes_cost_gate
from tbot.risk.exits import ExitRules
from tbot.risk.rules import passes_liquidity

__all__ = [
    "Trigger",
    "Watch",
    "build_watchlist",
    "hold_horizon_years",
    "touch_probability",
    "trading_hours_in_year",
]

MIN_SAMPLE = 30          # the repository's standing floor for any statistic


@lru_cache(maxsize=8)
def trading_hours_in_year(year: int) -> float:
    """Hours the market is open in ``year``, taken from the exchange calendar.

    The underlying only moves while the market is open, so an hour of holding is
    an hour of session and not an hour of wall clock. Counted from the calendar
    rather than assumed: 2026 has 251 sessions and 1,625.5 hours, two of them
    13:00 closes, where the usual 252 full sessions would give 1,638.

    The figure is checkable against the exits module. At 40% implied, one hour is
    a 0.99% one-sigma move, $3.50 on a $353 underlying, and risk/exits.py
    measured the one-sigma hourly move at $3.49. Both modules are on one clock.
    """
    day = dt.date(year, 1, 1)
    hours = 0.0
    while day.year == year:
        session = session_for(day)
        if session is not None:
            hours += session.minutes / 60.0
        day += dt.timedelta(days=1)
    return hours


def hold_horizon_years(
    years_to_expiry: float, *, hold_hours: float | None = None,
    year: int | None = None,
) -> float:
    """How long this position will really be open, in years: the shorter of the
    exit rules' hold limit and the life the contract has left.

    The hold limit is read from :class:`ExitRules` rather than restated here.
    Restating it would let the panel and the engine drift apart the first time
    the limit moved, which is the same class of defect as quoting odds to expiry
    for a position that is closed within two hours.
    """
    hours = ExitRules().max_hold_hours if hold_hours is None else hold_hours
    if year is None:
        year = market_date(dt.datetime.now(dt.UTC)).year
    return min(years_to_expiry, hours / trading_hours_in_year(year))


class Trigger(StrEnum):
    """Why this trade is not justified yet.

    Kept distinct rather than collapsed into one score, because the reasons are
    genuinely different and the useful one would be hidden. Measured today the
    binding constraint was NEWS, not PRICE, and a list showing only price
    triggers would have been silent about it.
    """

    PRICE = "price"                # the underlying has to move first
    NEWS = "news"                  # the story is real but thin
    VOLATILITY = "volatility"      # the option is too expensive to buy
    CHART = "chart"                # direction is not confirmed
    READY = "ready"                # nothing is missing; it is actionable now
    BLOCKED = "blocked"            # a hard stop none of the above releases


def touch_probability(spot: float, level: float, iv: float, years: float) -> float | None:
    """Probability the underlying touches ``level`` within ``years``.

    ``years`` is a horizon, not an expiry. Passing time to expiry answers "will
    this level ever print before the contract dies", which is not the question a
    trade held for two hours is asking.

    The reflection principle for a driftless barrier:

        z = ln(L/S) / (sigma * sqrt(t)),  P(touch) = 2 * (1 - Phi(|z|))

    Taken from the contract's own implied volatility rather than a fitted model,
    deliberately. It means the watchlist cannot claim a move is more likely than
    the option's price already implies, which is the most common way a
    watchlist flatters itself.

    Returns ``None`` when it cannot be computed. Unknown is not zero, and it is
    certainly not a confident 50%.
    """
    if spot <= 0 or level <= 0 or iv <= 0 or years <= 0:
        return None
    z = abs(math.log(level / spot)) / (iv * math.sqrt(years))
    return min(1.0, 2.0 * (1.0 - 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))))


@dataclass(frozen=True, slots=True)
class Watch:
    """One contract, the single thing standing between it and a buy."""

    row: ContractRow
    trigger: Trigger
    detail: str
    confidence_if_triggered: float
    spot: float = 0.0
    level: float | None = None            # underlying price that releases it
    probability: float | None = None      # of touching it inside the hold window
    probability_to_expiry: float | None = None   # the same level, by expiry
    horizon_hours: float = ExitRules().max_hold_hours
    wall: float | None = None             # nearest gamma wall, as a target
    vol_note: str = ""
    precedent_note: str = ""
    sample: int = 0
    hit_rate: float | None = None
    theta: float | None = None            # per share per day, from the chain
    reasons: list[str] = field(default_factory=list)

    # ------------------------------------------------------------ time decay
    @property
    def decay_per_day(self) -> float | None:
        """Dollars lost per day to time alone, holding price still."""
        return abs(self.theta) * 100.0 if self.theta else None

    @property
    def decay_per_hour(self) -> float | None:
        """Per trading hour. A 6.5-hour session, not a 24-hour day."""
        d = self.decay_per_day
        return d / 6.5 if d else None

    @property
    def decay_fraction(self) -> float | None:
        """Share of the premium burned each day.

        The number that decides whether a watch is worth waiting on. Measured
        across the affordable universe on 2026-09-04: 94% a day at zero days to
        expiry, 27% at one to seven, 15% at eight to fourteen, and 9% at fifteen
        to thirty. Not one contract under the $150 cap decayed slower than 9%.
        """
        d = self.decay_per_day
        return d / self.row.cost if d and self.row.cost else None

    @property
    def days_to_half(self) -> float | None:
        """Days until decay alone takes half the premium."""
        f = self.decay_fraction
        return 0.5 / f if f else None

    @property
    def decay_note(self) -> str:
        f = self.decay_fraction
        if f is None:
            return "decay unknown"
        return (f"-${self.decay_per_day:.0f}/day ({f:.0%} of premium), "
                f"half gone in {self.days_to_half:.1f}d")

    @property
    def decay_beats_the_wait(self) -> bool:
        """Whether waiting for this trigger costs more than the trade is worth.

        A watch on a contract losing a third of its value a day is not a plan,
        it is a countdown. Surfaced rather than silently dropped, because the
        operator asked to see the decay.
        """
        f = self.decay_fraction
        return f is not None and f >= 0.25

    @property
    def is_validated(self) -> bool:
        """Whether the hit rate behind this rests on enough observations."""
        return self.sample >= MIN_SAMPLE and self.hit_rate is not None

    @property
    def rank_key(self) -> tuple:
        """Measured hit rate first where one exists, else confidence.

        The distinction is kept visible rather than blended, so an unvalidated
        watch can never outrank a measured one by accident.
        """
        return (0 if self.is_validated else 1,
                -(self.hit_rate or 0.0),
                -self.confidence_if_triggered)

    @property
    def move_required(self) -> float | None:
        if self.level is None or not self.spot:
            return None
        return (self.level - self.spot) / self.spot

    @property
    def target(self) -> str:
        """The price level this trade is aiming at, with the odds of reaching it.

        The odds are over the window the engine will hold this for, and the
        window is named in the string. Quoting them to expiry read 82% on a 3%
        move at 39 days where the two-hour answer is 3.5%, so the headline
        number on the panel was 23 times the odds of what the bot would do.
        """
        if self.wall is None:
            return "no gamma wall in this expiry"
        move = (self.wall - self.spot) / self.spot if self.spot else 0.0
        odds = (f", P~{self.probability:.0%} in {self.horizon_hours:.0f}h"
                if self.probability is not None else "")
        return f"${self.wall:.0f} ({move:+.1%}{odds})"

    def describe(self) -> str:
        side = "CALL" if self.row.right == "C" else "PUT"
        head = (f"{side} {self.row.strike:g} · {self.row.dte}d · ${self.row.cost:.0f}"
                f"  needs: {self.detail}")
        head += f"   -> {self.confidence_if_triggered:.0%} {self.direction}"
        if not self.is_validated:
            head += "  [unvalidated]"
        return head

    @property
    def direction(self) -> str:
        """Which way this contract profits.

        Confidence on its own is only half an answer: 80% confident of *what*?
        A call and a put on the same underlying at the same confidence are
        opposite trades, so the direction travels with the number everywhere it
        is displayed.
        """
        return "up" if self.row.right == "C" else "down"


@dataclass(frozen=True, slots=True)
class _RowAsQuote:
    """A table row in the shape R3's own liquidity predicate reads.

    An adapter rather than a second copy of the rule. The one thing this
    repository has been bitten by twice is two implementations of one predicate
    drifting apart, so :func:`passes_liquidity` is imported and fed, never
    restated. ``spread_fraction`` is ``None`` on a row with no two-sided market
    and the predicate rejects that outright, which is also what keeps
    ``ContractRow.premium`` honest here: it falls back to *last* when there is
    no mid, and a row with no mid never reaches the premium test.
    """

    mid: float | None
    spread_fraction: float | None
    open_interest: float


def _is_buyable(row: ContractRow, config: dict) -> bool:
    """Could the bot ever buy this contract: R3's liquidity predicate AND R6's friction line.

    The second half is QUICK-PROFIT-2: a watch on a contract the cost gate refuses on every
    cycle is a panel waiting on a trade nothing can release -- the same defect the liquidity
    half was added for. ``tbot.risk.cost_gate.passes_cost_gate`` is the arithmetic R6 runs.
    """
    return (passes_liquidity(
        _RowAsQuote(row.premium, row.spread_fraction, row.open_interest), config)
        and passes_cost_gate(row.friction, row.ask, config))


def _releasable_confidence(sig: ContractSignal, trigger: Trigger) -> float:
    """Confidence once the binding constraint is released, not today's.

    The blocking factor is replaced by the best it can reach and the rest are
    held where they are. Showing the *current* confidence here would be
    misleading in the one way that matters: the whole point of the row is what
    the trade would be worth if the thing it is waiting for happened.

    Built from the same terms ``score_contract`` actually multiplies
    (decision.py:691, ``confidence = conviction.score * flow * prec * reg *
    gam * data_factor``): ``conviction_factor``, not the raw ``news_factor``
    -- the two differ sharply the moment a chart or structural read carries
    the trade, and ``ContractSignal.conviction_factor``'s own docstring says
    so -- and ``gamma_factor``, dropped here before. Using ``news_factor``
    meant a chart-carried signal with no headline at all (``news_factor``
    0.0, a real and common case: Tesla files an 8-K a median of 21 days
    apart) priced *every* trigger's release at exactly 0, regardless of what
    was actually blocking it (BLIND-RUN-REST3 compute-market#2).
    """
    base = (sig.conviction_factor * sig.flow_factor * sig.precedent_factor
            * sig.regime_factor * sig.gamma_factor * sig.data_factor)
    if trigger is Trigger.NEWS and sig.conviction_factor > 0:
        base = base / sig.conviction_factor * 1.0
    elif trigger is Trigger.VOLATILITY:
        base = base * 1.10              # a cheap option earns the buyer bonus
    elif trigger is Trigger.CHART and sig.regime_factor > 0:
        base = base / sig.regime_factor * 1.10
    return min(1.0, base)


def _binding_constraint(
    sig: ContractSignal, vol: VolReading | None, regime_dir: str,
    *, act_threshold: float | None = None,
) -> tuple[Trigger, str]:
    """The single weakest link, not a list of everything imperfect.

    Naming one constraint is the point. A watch that says "news is thin, the
    chart disagrees and volatility is rich" tells the operator nothing they can
    act on or wait for.

    ``act_threshold`` is the bar the desk is deciding with. The news sentence
    used the module's ``ACT_THRESHOLD`` of 0.75 whatever the desk used, so on
    the live learning bar of 0.40 it told the operator a story needed nearly
    twice the confidence it did (BLIND-RUN-BCD-W5, survivor 52). ``None`` keeps
    the module default, so every caller that passes nothing is unchanged.
    """
    bar = ACT_THRESHOLD if act_threshold is None else float(act_threshold)
    if sig.is_actionable:
        return Trigger.READY, "nothing — actionable now"

    if sig.blockers and sig.direction in ("up", "down"):
        # A blocker beside a *resolved* direction is a hard stop none of the
        # checks below release: "risk reading blocked this," "friction not
        # computable from this quote," "data accuracy ... too low to price a
        # trade" (score_contract's own blocker list, decision.py). Falling
        # through to the vol/news/chart checks named a fixable-looking reason
        # -- "news at 40%" -- for a contract that a rising news score would
        # never unblock (BLIND-RUN-REST3 compute-market#2).
        #
        # "no clear direction" is deliberately excluded from this branch: that
        # blocker fires exactly when ``sig.direction`` is *not* resolved, and
        # the PRICE/CHART fallback below already names that condition and asks
        # for the thing that would resolve it -- a favourable move or the
        # chart agreeing. Routing it through BLOCKED too would collapse two
        # different states (no evidence has a view at all, vs. a view exists
        # but something else stops the trade) into one label.
        return Trigger.BLOCKED, sig.blockers[0]

    if vol is not None and vol.richness is Richness.RICH:
        # Richness is judged on `paid` (the richer of at-the-money and the
        # buyer's own band, never the cheaper -- see VolReading.paid), not on
        # `implied`, the at-the-money figure alone. Naming `implied` here could
        # print a sentence contradicting itself: "implied 42% to fall toward
        # realised 45%" when 42% is already below 45%, because the verdict was
        # actually driven by a buyer-band figure the operator never saw
        # (BLIND-RUN-BCD-W3, survivor 44 / compute-market#19).
        return (Trigger.VOLATILITY,
                f"implied {vol.paid:.0%} to fall toward realised {vol.realised:.0%}")

    # News is expressed as the confidence the *other* factors leave room for.
    others = (sig.flow_factor * sig.precedent_factor
              * sig.regime_factor * sig.data_factor)
    if others > 0:
        needed = bar / others
        if needed <= 1.0 and sig.news_factor < needed:
            return Trigger.NEWS, f"news at {needed:.0%} (now {sig.news_factor:.0%})"

    if regime_dir == "unclear":
        return Trigger.CHART, "momentum and RSI to agree on a direction"

    return Trigger.PRICE, "a favourable move in the underlying"


def build_watchlist(
    signals: list[ContractSignal],
    *,
    spot: float,
    walls: dict[dt.date, Walls] | None = None,
    vols: dict[dt.date, VolReading] | None = None,
    regime_direction: str = "unclear",
    years_to: dict[str, float] | None = None,
    thetas: dict[str, float] | None = None,
    outcomes: dict[str, tuple[int, float]] | None = None,
    limit: int = 25,
    hold_hours: float | None = None,
    asof: dt.date | None = None,
    config: dict | None = None,
    act_threshold: float | None = None,
) -> list[Watch]:
    """Turn scored contracts into watches, ranked by what is actually known.

    ``signals`` must already have passed the affordability, liquidity and delta
    gates. A watchlist topped by contracts the account cannot buy is the same
    bug that cost a full trading session once already.

    That sentence was a comment and not a check, and the caller did not honour
    it: the dashboard filtered on cost alone. Measured on the captured chain,
    2026-09-03: **9 of the 20 rows served** were contracts R3 rejects
    unconditionally -- mid under the $0.50 premium floor, spread above 5% of
    mid, or open interest under 200 -- so no headline at any confidence could
    ever have made them tradeable, and the panel whose job is naming what the
    bot is waiting for was waiting on contracts it can never buy.

    So the gate is enforced here, with R3's own predicate rather than a copy of
    it. ``config`` defaults to the loaded configuration, because a default of
    "no gate" is how this went unenforced in the first place; a caller that has
    the bot's config should pass it, and its keys win.

    ``years_to`` is time to expiry per contract. It is the *cap* on the horizon,
    not the horizon: the odds are computed over the window the exit rules allow,
    which is the shorter of the two on everything except a contract in its final
    hours.

    ``outcomes`` maps a trigger kind to ``(sample, hit_rate)`` from the learning
    loop. Below the 30-observation floor a kind is ranked by confidence and
    labelled unvalidated rather than being trusted.

    ``act_threshold`` is the bar in force, for the sentence that names what the
    news would have to reach; ``None`` is the module default. READY itself is
    ``sig.is_actionable``, decided by whoever ranked the signals -- the caller
    passes the same bar to ``rank_contracts``.
    """
    walls = walls or {}
    vols = vols or {}
    years_to = years_to or {}
    thetas = thetas or {}
    outcomes = outcomes or {}
    hold_hours = ExitRules().max_hold_hours if hold_hours is None else hold_hours
    year = (asof or market_date(dt.datetime.now(dt.UTC))).year
    gate = {**load_config(), **(config or {})}

    out: list[Watch] = []
    for sig in signals:
        row = sig.row
        if not _is_buyable(row, gate):
            continue
        vol = vols.get(row.expiry)
        trigger, detail = _binding_constraint(
            sig, vol, regime_direction, act_threshold=act_threshold)

        w = walls.get(row.expiry)
        wall = (w.call_wall if row.right == "C" else w.put_wall) if w else None
        # A call profits on a rise and a put on a fall, so a wall on the wrong
        # side of spot is not a release level for this contract -- it is a
        # decline shown as the target for a call, or a rally shown as the
        # target for a put. Refused here rather than displayed with a touch
        # probability attached (BLIND-RUN-BCD-W3, survivor 29 /
        # compute-market#3).
        if wall is not None and ((row.right == "C" and wall <= spot)
                                  or (row.right == "P" and wall >= spot)):
            wall = None

        level = probability = to_expiry = None
        if trigger is Trigger.PRICE and wall is not None:
            level = wall
            detail = f"TSLA ${level:.2f} ({(level - spot) / spot:+.1%})"

        # The nearest wall is a price level for every row, not only for the
        # rows whose binding constraint happens to be price. The operator asked
        # for "if it reaches this price": that target is real regardless of what
        # else the trade is waiting on.
        #
        # The headline probability is over the hold window, because that is the
        # only question the bot can act on. To expiry, a 3% move at 40% implied
        # reads 15% at one day and 82% at 39, and the engine would have closed
        # either position after two trading hours, where the honest answer is
        # 3.5%. The expiry figure is kept alongside rather than dropped: it is a
        # real number about the contract, it is just not a number about this
        # trade.
        if wall is not None:
            t = years_to.get(row.occ_symbol)
            if t and row.iv:
                horizon = hold_horizon_years(t, hold_hours=hold_hours, year=year)
                probability = touch_probability(spot, wall, row.iv, horizon)
                to_expiry = touch_probability(spot, wall, row.iv, t)

        sample, hit = outcomes.get(str(trigger), (0, None))
        out.append(Watch(
            row=row, trigger=trigger, detail=detail,
            confidence_if_triggered=_releasable_confidence(sig, trigger), spot=spot,
            level=level, probability=probability, probability_to_expiry=to_expiry,
            horizon_hours=hold_hours, wall=wall,
            vol_note=(vol.describe() if vol else ""),
            precedent_note="", sample=sample, hit_rate=hit,
            theta=thetas.get(row.occ_symbol),
            reasons=list(sig.reasons),
        ))

    out.sort(key=lambda x: x.rank_key)
    return out[:limit]


def build_two_sided_watchlist(
    rows: list[ContractRow],
    *,
    reading_up,
    reading_down,
    spot: float,
    rank_fn,
    limit: int = 25,
    **kw,
) -> list[Watch]:
    """Watches for both directions, merged and ranked together.

    Confidence is not a scalar, and treating it as one hid half the board. The
    caller used to supply a single directional reading, so the list could only
    ever contain calls or only puts, and whichever direction the caller happened
    to assume was the only one the operator could see.

    A call pays off on a rise and a put on a fall, so each contract is scored
    under the reading that matches what it actually pays off on. Both sides then
    compete in one ranking.
    """
    calls = [r for r in rows if r.right == "C"]
    puts = [r for r in rows if r.right == "P"]
    signals = rank_fn(calls, reading_up) + rank_fn(puts, reading_down)
    return build_watchlist(signals, spot=spot, limit=limit, **kw)
