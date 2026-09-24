"""When a strategy has earned real money, and the honest answer is usually "not yet".

The operator's plan is virtual money, then a paper account, then real money. This
is the gate between those, and its whole value is that it says no by default and
gives a reason a person can check.

Eight conditions, all of which must hold. A stack of gates rather than a blended
score, because a score lets a strong showing on one axis buy its way past a
failure on another -- and the failures here are the ones that lose money:

**Thirty trades.** The standing floor. Below it a statistic is reported as
insufficient, never as a finding.

**Fifteen separate trading days.** Thirty trades in two sessions is one market
condition sampled thirty times, not thirty samples. This is the condition that
most often fails quietly, because trade count alone looks respectable.

**Net positive after every cost.** Commission, fees, and the spread actually
crossed. Measured on this chain, a day of theta costs three times the round-trip
spread, so "right more often than not and still losing money" is the common case
rather than the exception.

**A slippage haircut applied on top.** Modelled fills are a median and a real
fill is a draw; the 90th-percentile spread in the cheapest bucket is nearly twice
the median. A result that survives only at the median has not survived.

**Wilson's lower bound above the breakeven win rate**, not above 50%. Breakeven
depends on the payoff: at a 50% target against a 50% stop it is above half, and
the more the costs take the higher it climbs. Comparing to 50% would pass
strategies that lose money on every trade they win.

**Drawdown within its limit.** A path that would have been abandoned by a person
watching it is not a path the account survived.

**The most recent third still standing.** The chart rules returned +$238,827
across 2020-2021 and -$31,069 across 2025-2026; pooled, the total looks like an
edge and describes a market that no longer exists.

**A per-trade Sharpe above what the search alone produces.** The best of N
strategies whose true Sharpe is exactly zero has an expected in-sample Sharpe
that grows with N, so a result under that benchmark is what searching produces
from noise. This is the second place the trial count binds, and the one that
looks at the *size* of the edge rather than at how often it was right.

The trial count reaches both of those. It widens the Wilson bound through the
Sidak correction and it raises the noise benchmark, so a result selected from
thirty attempts is judged as the weaker claim it is. `TrialRegistry` holds the
count, and it counts abandoned configurations too.
"""

from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass, field

from tbot.research.metrics import MIN_SAMPLE, max_drawdown, wilson_interval
from tbot.research.trials import (
    deflated_sharpe,
    expected_max_sharpe_from_noise,
    sharpe_estimate_variance,
)

__all__ = [
    "MIN_TRADING_DAYS",
    "SLIPPAGE_HAIRCUT",
    "Readiness",
    "assess_readiness",
    "breakeven_win_rate",
    "trades_needed",
]

MIN_TRADING_DAYS = 15
"""Separate sessions required, not just trades.

Thirty trades in two sessions is one market condition sampled thirty times. This
is the condition that most often fails quietly, because a trade count on its own
looks respectable and says nothing about how many different days produced it.
"""

SLIPPAGE_HAIRCUT = 0.10
"""Extra cost charged on top of measured friction before judging.

Modelled fills use a median spread and a real fill is a draw from a distribution
whose 90th percentile is far worse -- 177.8% against 100.0% in the cheapest
bucket of the 2026-09-03 capture. A strategy that is profitable only at the
median has not shown it can pay for a bad day.
"""

MAX_DRAWDOWN = 0.30
"""Beyond this the path is one a person would have stopped, so the account did
not really survive it."""


def _moments(values: list[float]) -> tuple[float, float, float, float]:
    """Mean, population standard deviation, skew and kurtosis, in one pass.

    Sample skew and kurtosis rather than the normal assumption, because the
    payoff this account trades is neither. On this project's own 6,216-trade
    modelled backtest the top five trades produced 57% of all gross profit, and
    assuming normality flatters exactly that shape: the third and fourth moments
    are what make a Sharpe estimated from it as uncertain as it really is.
    """
    n = len(values)
    mean = sum(values) / n
    devs = [v - mean for v in values]
    m2 = sum(d * d for d in devs) / n
    sd = math.sqrt(m2)
    if sd <= 0:
        return mean, 0.0, 0.0, 3.0
    m3 = sum(d ** 3 for d in devs) / n
    m4 = sum(d ** 4 for d in devs) / n
    return mean, sd, m3 / sd ** 3, m4 / sd ** 4


def _median(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2.0


def _z_for_trials(n_trials: int) -> float:
    """The two-sided normal quantile at the Sidak-corrected significance level.

    One configuration keeps the usual 1.96. Thirty pushes it to about 3.1, which
    is close to the t >= 3.0 that Harvey, Liu and Zhu argue is the real bar once
    the number of trials in the published literature is counted -- and they were
    describing a literature, not one afternoon's parameter sweep.
    """
    from tbot.research.option_backtest import _normal_quantile

    k = max(1, int(n_trials))
    if k == 1:
        return 1.96
    alpha = 1.0 - 0.95 ** (1.0 / k)
    return _normal_quantile(1.0 - alpha / 2.0)


def breakeven_win_rate(avg_win: float, avg_loss: float, cost_per_trade: float = 0.0) -> float | None:
    """The win rate at which this payoff exactly breaks even.

    Compared against, rather than 50%, because 50% is only breakeven when wins
    and losses are the same size and trading is free. Neither holds here: the
    exit rules take profit at +50% and stop at -50%, and every round trip pays a
    spread. Judging against 50% would pass a strategy that loses money on every
    trade it wins.

    Returns None when the inputs cannot produce an answer -- no wins, no losses,
    or a payoff so poor that no win rate breaks even. None means "not
    determined", and the gate treats it as a failure rather than a pass.
    """
    win = abs(avg_win) - cost_per_trade
    loss = abs(avg_loss) + cost_per_trade
    if win <= 0 or loss <= 0:
        return None
    rate = loss / (win + loss)
    return rate if 0.0 < rate < 1.0 else None


@dataclass(frozen=True, slots=True)
class Readiness:
    """A verdict, and every reason behind it."""

    ready: bool
    trades: int
    trading_days: int
    win_rate: float | None
    wilson_low: float | None
    breakeven: float | None
    net_after_costs: float | None
    net_after_haircut: float | None
    max_drawdown: float | None
    n_trials: int
    sharpe: float | None = None
    """Per-trade Sharpe: mean net over its standard deviation, not annualised.

    Per trade rather than per year because it is compared against the noise
    benchmark, and that benchmark is the best of N draws of *this* statistic.
    Annualising one side of a comparison and not the other is how a benchmark
    stops meaning anything."""

    noise_benchmark: float | None = None
    """The per-trade Sharpe the search alone is expected to produce.

    Bailey et al.'s expected maximum over ``n_trials`` strategies whose true
    Sharpe is zero, in the same units as ``sharpe``. Zero at one trial: one try
    searches nothing."""

    deflated_sharpe: float | None = None
    """Probability the observed Sharpe beats that benchmark. Reported, not gated
    -- see the note in :func:`assess_readiness`."""

    failures: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def margin(self) -> float | None:
        """How far the bound clears breakeven. Thin margins are not verdicts."""
        if self.wilson_low is None or self.breakeven is None:
            return None
        return self.wilson_low - self.breakeven

    def summary(self) -> str:
        """One line, carrying its own caveats.

        A summary that says "READY" and leaves the qualifications to a field
        nobody reads is how a marginal, heavily-searched result gets quoted as a
        green light. Anything worth hesitating over belongs in the sentence.
        """
        if not self.ready:
            first = self.failures[0] if self.failures else "no evidence yet"
            return f"NOT READY: {first}"

        m = self.margin
        verdict = "READY" if (m is not None and m >= 0.05) else "READY, MARGINALLY"
        line = (f"{verdict} on {self.trades} trades across {self.trading_days} "
                f"days: {self.win_rate:.1%} against a {self.breakeven:.1%} "
                f"breakeven")
        if m is not None and m < 0.05:
            line += f", clearing it by only {m * 100:.1f} points"
        if self.n_trials > 1:
            line += f", chosen from {self.n_trials} configurations"
        return line


def assess_readiness(
    trades: list,
    *,
    n_trials: int = 1,
    min_trades: int = MIN_SAMPLE,
    min_days: int = MIN_TRADING_DAYS,
    haircut: float = SLIPPAGE_HAIRCUT,
    max_dd: float = MAX_DRAWDOWN,
    starting_capital: float,
    extra_failures: list[str] | None = None,
    extra_notes: list[str] | None = None,
) -> Readiness:
    """Judge whether a strategy has earned real money.

    ``trades`` are objects exposing ``net`` (after costs), ``opened`` (a date)
    and ``won``. Every condition must hold; each failure is named, because a
    verdict a person cannot check is not much better than no verdict.

    ``starting_capital`` has **no default, deliberately**. It used to be
    5,000.0 and the live desk's caller passed nothing, so the drawdown
    condition divided a $500 float's losses by the account as it stood two
    weeks earlier -- a tenfold error on the one condition whose job is to
    refuse "a path a person would have stopped". At that ratio the condition is
    not merely wrong, it is unreachable: losing the *entire* $500 float
    registers as a 10.0% drawdown against a 30% limit, so no path this account
    can produce could ever fail it, and `max_drawdown` was published on the
    panel at one tenth of its true value. An account size is a number that goes
    stale silently, so every caller now has to say which account it means.

    ``opened`` may be ``None`` on a trade whose entry time was never recorded.
    Such a trade still counts toward the sample, because its profit and loss
    was real, but it contributes to no trading day -- an undated trade cannot
    show that a separate market condition was sampled, and guessing a date for
    it is the invented data this repository refuses everywhere else. It is also
    sorted as the oldest, so it can never occupy the recent third.

    ``extra_failures`` are conditions the caller knows about and this function
    cannot see from the trades alone -- the Strategy Lab passes the one that
    matters, which is that a book ran on a looser bar than the desk. They are
    placed **first**, because ``summary()`` quotes ``failures[0]`` and a book
    that only looked good because its bar was lower must say so in the line
    anyone actually reads, not in a field nobody opens. They are otherwise
    ordinary failures: any one of them makes the verdict NOT READY.

    ``extra_notes`` are the other half of that: facts about the sample that
    change what the numbers below *mean* without themselves being a reason to
    refuse. The one that exists is the lab's, and it is the count of round trips
    removed from the sample because the system was degraded when they were
    taken. Removing them is right -- an outage is not a market condition -- and
    failing the book for having lived through one would be wrong, but a book
    reporting "0 trades against a floor of 30" while its leaderboard row shows
    40 is exactly the mysterious number this project keeps paying for. The note
    is what makes the subtraction readable.
    """
    n = len(trades)
    failures: list[str] = list(extra_failures or [])
    notes: list[str] = list(extra_notes or [])

    if n < min_trades:
        failures.append(
            f"{n} trades against a floor of {min_trades}; below the floor a "
            f"statistic is insufficient, not a finding")

    days = len({getattr(t, "opened", None) for t in trades} - {None})
    if days < min_days:
        failures.append(
            f"{days} trading days against a floor of {min_days}; {n} trades "
            f"across {days} days is one market condition sampled {n} times")

    if n == 0:
        return Readiness(ready=False, trades=0, trading_days=0, win_rate=None,
                         wilson_low=None, breakeven=None, net_after_costs=None,
                         net_after_haircut=None, max_drawdown=None,
                         n_trials=n_trials, failures=failures, notes=notes)

    wins = [t for t in trades if getattr(t, "won", False)]
    losses = [t for t in trades if not getattr(t, "won", False)]
    win_rate = len(wins) / n
    net = sum(getattr(t, "net", 0.0) for t in trades)

    # The haircut is charged against the gross the trades actually moved, so a
    # strategy whose edge is thinner than a bad fill fails here rather than in
    # production.
    gross = sum(abs(getattr(t, "net", 0.0)) for t in trades)
    net_haircut = net - gross * haircut

    if net <= 0:
        failures.append(f"net ${net:,.2f} after costs; profitable is the point")
    elif net_haircut <= 0:
        failures.append(
            f"net ${net:,.2f} survives costs but not a {haircut:.0%} slippage "
            f"haircut (${net_haircut:,.2f}); a median fill is not a real one")

    # Medians, not means, and this is the correction that matters most.
    #
    # The breakeven rate is computed from the same sample it is then used to
    # judge, so a payoff dominated by outliers *lowers the bar those outliers
    # are measured against*. Measured on this project's own 6,216-trade
    # backtest, the top five trades produced 57% of all gross profit; the mean
    # win they generate implies a 33.9% breakeven, which almost anything clears.
    # That is circular, and it passes exactly the strategies whose apparent edge
    # is a handful of lucky trades.
    #
    # The median win is what a typical trade actually returns, so a strategy has
    # to be right often enough to pay for its typical loss out of its typical
    # win -- not out of its best one.
    typical_win = _median([getattr(t, "net", 0.0) for t in wins])
    typical_loss = _median([abs(getattr(t, "net", 0.0)) for t in losses])
    breakeven = breakeven_win_rate(typical_win, typical_loss)

    # The interval widens with the number of configurations tried. Testing
    # thirty variants and reporting the best is not the same evidence as testing
    # one, and a 95% bound computed as though only one had been tried is the
    # single most common way an overfit result passes a gate.
    #
    # Sidak: a nominal 5% becomes 1 - 0.95 ** (1/k). At k = 30 that is 0.17%,
    # and the bound is computed at the z for that instead of 1.96.
    z = _z_for_trials(n_trials)
    lo, _ = wilson_interval(len(wins), n, z=z)
    if n_trials > 1:
        plain, _ = wilson_interval(len(wins), n)
        notes.append(
            f"bound widened from {plain:.1%} to {lo:.1%} for having tried "
            f"{n_trials} configurations")
    if breakeven is None:
        failures.append(
            "breakeven win rate is undetermined, so there is nothing to clear")
    elif lo <= breakeven:
        failures.append(
            f"Wilson lower bound {lo:.1%} does not clear the {breakeven:.1%} "
            f"breakeven win rate (point estimate {win_rate:.1%})")

    # How many trades this edge needs before a sample can resolve it, said
    # beside the verdict. `trades_needed` carried this argument since it was
    # written and nothing called it, so a READY on thirty trades never
    # mentioned that telling 60% from 50% takes about 194. A note rather than a
    # failure: the Wilson bound above is the gate, and a caveat that could
    # refuse a verdict would be a second, stricter gate nobody designed. Same
    # Sidak alpha as the bound, so a searched result is held to the same claim.
    if breakeven is not None and win_rate > breakeven:
        k = max(1, int(n_trials))
        needed = trades_needed(win_rate, breakeven,
                               alpha=1.0 - 0.95 ** (1.0 / k))
        if needed is not None and n < needed:
            notes.append(
                f"telling a {win_rate:.1%} win rate from the {breakeven:.1%} "
                f"breakeven takes about {needed:,} trades at 80% power; this "
                f"sample has {n}, so it can resolve only an edge larger than "
                f"the one it shows")

    # Drawdown is a fraction *of capital*, so the curve has to start at the
    # account's equity rather than at zero. Built from cumulative profit alone
    # it reported 0.0 for a book that lost $2,400 before recovering: with no
    # positive peak to fall from, `max_drawdown` has nothing to divide by, and
    # a run that would have halved the account measured as flawless.
    equity, running = [], float(starting_capital)
    for t in trades:
        running += getattr(t, "net", 0.0)
        equity.append(running)
    dd = max_drawdown([starting_capital, *equity]) if equity else 0.0
    if dd > max_dd:
        failures.append(
            f"maximum drawdown {dd:.1%} beyond the {max_dd:.0%} limit; a path a "
            f"person would have stopped is not one the account survived")

    # The most recent third must also stand up. An edge that existed and then
    # stopped is the failure this project has already measured: the chart rules
    # returned +$238,827 across 2020-2021 and -$31,069 across 2025-2026, and
    # pooling the two produces a total that looks like an edge and describes a
    # market that no longer exists. The recent period is the one that resembles
    # tomorrow.
    #
    # A third rather than a half, so the window is long enough to mean something
    # while still being about the recent past.
    # `or dt.date.min` rather than `or 0`: an undated trade used to sort as the
    # integer zero, which compares fine against other zeros and raises
    # `TypeError: '<' not supported between 'datetime.date' and 'int'` the
    # moment one trade carries a date and another does not -- and a cycle never
    # raises, so the whole verdict would have been swallowed by the caller's
    # except and the panel would have read "readiness not computable". The
    # sentinel is a date, so a mixed sample orders, and it is the earliest one
    # there is, so an undated trade is treated as the oldest and can never
    # occupy the recent third it cannot be shown to belong to.
    ordered = sorted(trades,
                     key=lambda t: getattr(t, "opened", None) or dt.date.min)
    tail = ordered[-max(1, n // 3):]
    tail_net = sum(getattr(t, "net", 0.0) for t in tail)
    if len(tail) >= 10 and tail_net <= 0:
        failures.append(
            f"the most recent {len(tail)} trades lost ${abs(tail_net):,.2f}; an "
            f"edge that existed and then stopped is not an edge, and the recent "
            f"period is the one that resembles tomorrow")

    # The size of the edge is corrected for the search as well as the hit rate.
    #
    # The Sidak-widened bound above does this for how *often* the strategy is
    # right. It says nothing about how *large* the edge is, and that is the half
    # Bailey, Borwein, Lopez de Prado and Zhu wrote about: the best of N
    # strategies whose true Sharpe is exactly zero has an expected in-sample
    # Sharpe that grows with N, so a result under that benchmark is what
    # searching produces from noise and not evidence of anything. `trials.py`
    # had computed both the benchmark and the deflated Sharpe since it was
    # written, and nothing that decides anything had ever called either.
    #
    # Compared per trade, on both sides. The benchmark is the maximum of N draws
    # of this same statistic, and its spread is the sampling variance of one
    # Sharpe estimate -- 1.0 would say a per-trade Sharpe varies by a whole unit
    # between configurations, which at thirty trades puts the bar at 2.1 per
    # trade and refuses every record ever produced.
    sharpe = noise_bench = dsr = None
    nets = [getattr(t, "net", 0.0) for t in trades]
    mean_net, sd_net, skew, kurt = _moments(nets)
    if n >= 2 and sd_net > 0:
        sharpe = mean_net / sd_net
        variance = sharpe_estimate_variance(sharpe, n, skew=skew, kurtosis=kurt)
        noise_bench = expected_max_sharpe_from_noise(n_trials, variance=variance)
        dsr = deflated_sharpe(sharpe, n_trials, n, skew=skew, kurtosis=kurt,
                              variance=variance)
        if sharpe <= noise_bench:
            failures.append(
                f"per-trade Sharpe {sharpe:.2f} does not beat the {noise_bench:.2f} "
                f"the best of {n_trials} worthless configurations is expected to "
                f"reach; that is a search result, not an edge")
        elif n_trials > 1:
            # Reported rather than gated, and the reason is that the Wilson
            # bound above already carries the 95% requirement with the same
            # multiplicity correction applied to it. Demanding 95% twice on one
            # sample counts the correction twice; what is added here is the
            # comparison the hit rate cannot make, which is against the
            # magnitude a search alone produces.
            notes.append(
                f"per-trade Sharpe {sharpe:.2f} against a noise benchmark of "
                f"{noise_bench:.2f} at {n_trials} configurations; deflated "
                f"Sharpe {dsr:.2f}")

    if n_trials > 1:
        notes.append(
            f"selected from {n_trials} configurations; a result chosen from "
            f"many is a weaker claim than the same result from one")

    return Readiness(
        ready=not failures, trades=n, trading_days=days, win_rate=win_rate,
        wilson_low=lo, breakeven=breakeven, net_after_costs=round(net, 2),
        net_after_haircut=round(net_haircut, 2),
        max_drawdown=round(dd, 4), n_trials=n_trials,
        sharpe=None if sharpe is None else round(sharpe, 4),
        noise_benchmark=None if noise_bench is None else round(noise_bench, 4),
        deflated_sharpe=None if dsr is None else round(dsr, 4),
        failures=failures, notes=notes,
    )


def trades_needed(true_rate: float, baseline: float = 0.5,
                  power: float = 0.80, alpha: float = 0.05) -> int | None:
    """How many trades it takes to tell ``true_rate`` from ``baseline``.

    The arithmetic that decides what a two-week run can establish, and the
    answer is almost always "not this". At a true 55% against a 50% baseline it
    takes roughly 780 trades; at 52% it takes about 4,900. Thirty trades can
    only detect an edge so large that nobody would need statistics to see it.

    Returns None when no finite number of trades answers: a true rate equal to
    the baseline can never be told from it, and a rate outside (0, 1) is not a
    rate. It used to return 0 for both, which reads as "nothing to collect" --
    the opposite of "never detectable". Unknown is not zero.
    """
    from tbot.research.option_backtest import _normal_quantile

    if not 0 < true_rate < 1 or not 0 < baseline < 1 or true_rate == baseline:
        return None
    z_a = _normal_quantile(1.0 - alpha / 2.0)
    z_b = _normal_quantile(power)
    p0, p1 = baseline, true_rate
    num = (z_a * math.sqrt(p0 * (1 - p0)) + z_b * math.sqrt(p1 * (1 - p1))) ** 2
    return math.ceil(num / (p1 - p0) ** 2)
