"""Backtest the option-buying rules over real TSLA history, with modelled prices.

The operator asked for at least a thousand trades over five years before any
feature goes live, so that right and wrong trades can be told apart from
evidence rather than from argument. That is the correct instinct and this module
answers it -- but it has to be honest about what it can and cannot use.

**What is real here.** Every underlying price. Dated daily open/high/low/close
and volume for TSLA straight from the same permitted source the bot already
polls, 2,513 sessions covering ten years. Every signal is computed from those
prices and from nothing else.

**What is modelled, and never presented otherwise.** The option prices. Five
years of historical option chains carrying bid, ask and greeks do not exist for
free -- not from Cboe's delayed feed, which publishes only the current session,
nor from Nasdaq, nor from any source this project is permitted to use. So each
contract is priced with Black-Scholes at an implied volatility drawn from the
measured term structure below, and the bid-ask is modelled from the measured
spread table below. Every trade this module produces carries
``provenance="modelled"``, and the standing rule that modelled prices are never
quoted as recorded ones is what that field exists to enforce.

**The measured inputs.** Both tables were read off the real 2026-09-03 capture,
4,505 two-sided quotes:

Median spread as a share of mid, by premium -- this is the term that decides
everything for a $5,000 account::

    < $0.25   100.0%      $2.00-4.00   11.4%
    $0.25-0.50 55.2%      $4.00-8.00   10.9%
    $0.50-1.00 42.3%      $8.00+        3.4%
    $1.00-2.00 18.5%

At-the-money implied volatility by days to expiry::

    0-1 dte   0.727      8-21 dte  0.446      46-120 dte  0.454
    1-7 dte   0.713      22-45 dte 0.432

**The biases, stated before the results rather than after.**

*Implied volatility is anchored to one day.* The term structure above was
measured on a single session and is scaled here by the ratio of trailing
realised volatility then and at each point in history, which is a proxy and not
a measurement. A period when implied ran far above realised -- a crash, an
earnings run-up -- is priced too cheaply here, and buying options looks better
than it was.

*Daily bars, not five-minute.* The live chart path reads MACD and RSI on
five-minute bars. History at that resolution is not available from a permitted
source, so this tests the *daily* form of the same rules. A result here is
evidence about the rule, not about the live implementation of it.

*A modelled spread is a median, and a real fill is a draw.* The table gives the
middle of a distribution whose 90th percentile is far worse -- 177.8% against
100.0% in the cheapest bucket. Costs here are therefore optimistic for any
strategy that trades cheap contracts, which is most of what this account can
afford.

*No early exercise, no assignment, no halts, no dividends.* TSLA pays none, but
the first three happen.

Given all of that, a positive result here is a reason to keep measuring, never a
reason to trade. A negative result is much stronger evidence, because every bias
above points the same way -- toward flattering the strategy.
"""

from __future__ import annotations

import datetime as dt
import math
import statistics
from dataclasses import dataclass, field

from tbot.compute.greeks import bs_price

__all__ = [
    "ATM_IV_BY_DTE",
    "SPREAD_BY_PREMIUM",
    "BacktestResult",
    "ModelledTrade",
    "modelled_iv",
    "modelled_spread_fraction",
    "run_backtest",
]

SPREAD_BY_PREMIUM: tuple[tuple[float, float], ...] = (
    (0.25, 1.000),
    (0.50, 0.552),
    (1.00, 0.423),
    (2.00, 0.185),
    (4.00, 0.114),
    (8.00, 0.109),
    (float("inf"), 0.034),
)
"""Median bid-ask as a share of mid, by premium. Measured, not assumed.

Read from 4,505 two-sided quotes in the 2026-09-03 capture. The first row is the
one that matters most and is the least intuitive: an option quoted under $0.25
has a spread equal to **the whole of its mid price**. Buying and selling one
costs 100% of what it is worth, which is why a cheap contract is not a cheap
trade, and why cost has to be checked before anything else about a candidate.
"""

TRADEABLE_SPREAD_BY_PREMIUM: tuple[tuple[float, float], ...] = (
    (0.50, 1.000),
    (1.00, 0.119),
    (2.00, 0.086),
    (4.00, 0.072),
    (float("inf"), 0.072),
)
"""Median spread among contracts the bot is actually allowed to buy.

`SPREAD_BY_PREMIUM` is the average over the whole chain, and using it was an
error in the first run of this backtest -- it overstated cost by two to three
times. The chain average is dominated by 3,098 deep contracts and by far wings
nobody trades; the bot only ever buys what has volume, costs under $400, expires
inside 45 days and clears the $0.50 premium floor. On the 2026-09-03 capture that
is 188 contracts out of 4,505, and their spreads are far tighter:

    band        whole chain    what the bot may buy
    $0.50-1        42.3%              11.9%
    $1-2           18.5%               8.6%
    $2-4           11.4%               7.2%

Below the $0.50 floor the entry stays at 100% deliberately. Those contracts are
not tradeable under the current rules, and if the floor is ever lowered the cost
of doing so should be visible rather than interpolated away.

This correction flatters the strategy, which is exactly why it is stated as
prominently as the number it replaces. Both tables are kept so a result can say
which one produced it.
"""

ATM_IV_BY_DTE: tuple[tuple[int, float], ...] = (
    (1, 0.727),
    (7, 0.713),
    (21, 0.446),
    (45, 0.432),
    (120, 0.454),
)
"""At-the-money implied volatility by days to expiry, from the same capture.

The near-dated end is far higher than the rest -- 0.727 at a day against 0.432 at
a month -- which is the usual shape and not an artefact. Anything priced off the
front of this curve is expensive.
"""

REFERENCE_REALISED_VOL = 0.503
"""Trailing 21-day realised volatility on the capture date, annualised.

The anchor for scaling the implied curve through history: at a point where
realised volatility was half this, implied is taken to be about half too. A
proxy for the volatility environment, not a measurement of it, and the single
largest source of error in this module.
"""


@dataclass(frozen=True, slots=True)
class ModelledTrade:
    """One round trip. Prices modelled; the underlying move is real."""

    opened: dt.date
    closed: dt.date
    right: str
    strike: float
    expiry: dt.date
    dte_at_entry: int
    spot_in: float
    spot_out: float
    entry_mid: float
    exit_mid: float
    entry_fill: float
    exit_fill: float
    spread_cost: float
    fees: float
    carried_by: str
    reason: str
    provenance: str = "modelled"

    @property
    def gross(self) -> float:
        """Profit before costs, on one contract."""
        return (self.exit_mid - self.entry_mid) * 100.0

    @property
    def net(self) -> float:
        return (self.exit_fill - self.entry_fill) * 100.0 - self.fees

    @property
    def won(self) -> bool:
        return self.net > 0

    @property
    def was_right_directionally(self) -> bool:
        """Whether the view was right, regardless of whether it paid.

        Kept separate from ``won`` on purpose. The gap between them is the cost
        of trading, and that gap is the single most useful number this backtest
        produces for an account this size.
        """
        return self.gross > 0


@dataclass
class BacktestResult:
    trades: list[ModelledTrade] = field(default_factory=list)
    sessions: int = 0
    signals: int = 0
    skipped_unaffordable: int = 0
    skipped_cost_gate: int = 0
    notes: list[str] = field(default_factory=list)

    def by_path(self) -> dict[str, dict]:
        """Per evidence path: n, directional accuracy, win rate, net.

        Directional accuracy and win rate are reported side by side because they
        answer different questions -- was the view right, and did the trade make
        money -- and on this universe they are far apart.
        """
        from tbot.research.metrics import MIN_SAMPLE, wilson_interval

        out: dict[str, dict] = {}
        groups: dict[str, list[ModelledTrade]] = {}
        for t in self.trades:
            groups.setdefault(t.carried_by, []).append(t)
        for path, rows in groups.items():
            if len(rows) < MIN_SAMPLE:
                # Below the floor a statistic is not a finding: eight winners
                # were reported 'positive' from the Wilson bound alone.
                out[path] = {"n": len(rows), "verdict": "insufficient",
                             "reason": f"{len(rows)} < {MIN_SAMPLE}"}
                continue
            wins = sum(1 for t in rows if t.won)
            right = sum(1 for t in rows if t.was_right_directionally)
            net = sum(t.net for t in rows)
            lo, hi = wilson_interval(wins, len(rows))
            out[path] = {
                "n": len(rows),
                "directional_accuracy": round(right / len(rows), 4),
                "win_rate": round(wins / len(rows), 4),
                "win_rate_ci": (round(lo, 4), round(hi, 4)),
                "net": round(net, 2),
                "net_per_trade": round(net / len(rows), 2),
                "gross_per_trade": round(
                    sum(t.gross for t in rows) / len(rows), 2),
                "cost_per_trade": round(
                    sum(t.spread_cost + t.fees for t in rows) / len(rows), 2),
                # Beating chance is not enough; it has to survive the spread.
                "verdict": "positive" if lo > 0.5 and net > 0 else "unproven",
            }
        return out


def modelled_spread_fraction(mid: float, *, tradeable_only: bool = True) -> float:
    """Bid-ask as a share of mid, from the measured tables.

    Defaults to the tradeable population, because that is the only population
    the bot can buy from and costing a strategy on contracts it may not touch
    measures a different strategy. Pass ``tradeable_only=False`` for the whole
    chain, which is the conservative bound.
    """
    table = (TRADEABLE_SPREAD_BY_PREMIUM if tradeable_only
             else SPREAD_BY_PREMIUM)
    for ceiling, frac in table:
        if mid < ceiling:
            return frac
    return table[-1][1]


IV_BETA = 0.45
"""How much implied volatility moves when realised volatility moves.

Not 1.0, and the difference matters more than anything else in this module.
Scaling implied proportionally with trailing realised was the first version, and
it produced a result driven by the pricing model rather than by the signal: split
by realised volatility at entry, the lowest quintile showed 59.2% directional
accuracy and a +$80 median while the highest showed 36.2% and -$141. That is not
a market fact. It is the mechanical consequence of pricing options cheaply
whenever the trailing window happened to be calm, so any subsequent move produced
a large percentage gain on a small premium.

Real implied volatility is far stickier than realised. It carries a persistent
premium over it, it mean-reverts to a longer-run level, and it does not halve
because the last month was quiet. A beta well under one is the standard finding,
and 0.45 is a deliberately conservative middle -- conservative meaning it keeps
options *more* expensive in calm periods, which is the direction that flatters
the strategy least.

This remains the largest modelling assumption here and it is not measured from
five years of implied data, because no such data is available free. Results are
therefore reported at several betas rather than at one.
"""


def modelled_iv(dte: int, realised_vol: float, beta: float = IV_BETA) -> float:
    """Implied volatility for a tenor, damped against the volatility environment.

    The curve's shape is measured. Its level moves with trailing realised
    volatility only partially -- see ``IV_BETA`` for why a proportional scaling
    made the pricing model, rather than the signal, produce the backtest's
    result. Clamped so neither a very quiet nor a very violent stretch can price
    an option at a level that manufactures a return out of a modelling choice.
    """
    base = ATM_IV_BY_DTE[-1][1]
    for ceiling, iv in ATM_IV_BY_DTE:
        if dte <= ceiling:
            base = iv
            break
    ratio = realised_vol / REFERENCE_REALISED_VOL if REFERENCE_REALISED_VOL else 1.0
    scale = 1.0 + beta * (max(0.35, min(2.5, ratio)) - 1.0)
    return max(0.15, min(2.5, base * scale))


def _realised_vol(closes: list[float], i: int, window: int = 21) -> float | None:
    """Annualised close-to-close volatility over the trailing window."""
    if i < window + 1:
        return None
    rets = [math.log(closes[j] / closes[j - 1])
            for j in range(i - window + 1, i + 1) if closes[j - 1] > 0]
    if len(rets) < window // 2:
        return None
    return statistics.pstdev(rets) * math.sqrt(252.0)


def _price(spot: float, strike: float, days: float, iv: float, right: str,
           r: float = 0.04) -> float:
    """Black-Scholes mid. Never negative, never below intrinsic."""
    t = max(days, 0.0) / 365.0
    if t <= 0:
        intrinsic = (spot - strike) if right == "C" else (strike - spot)
        return max(0.0, intrinsic)
    return max(0.0, bs_price(spot, strike, t, iv, right, r))


@dataclass(frozen=True, slots=True)
class _Bar:
    d: dt.date
    o: float
    h: float
    low: float
    c: float


def load_history(rows: list[dict]) -> list[_Bar]:
    """Dated daily bars, oldest first, from the permitted source's payload."""
    bars = [_Bar(dt.date.fromisoformat(r["t"]), float(r["o"]), float(r["h"]),
                 float(r["l"]), float(r["c"])) for r in rows]
    bars.sort(key=lambda b: b.d)
    return bars


def run_backtest(
    bars: list[_Bar],
    *,
    budget: float = 400.0,
    target_dte: int = 30,
    max_hold_days: int = 5,
    target_gain: float = 0.50,
    stop_loss: float = 0.35,
    rsi_high: float = 70.0,
    rsi_low: float = 30.0,
    fee_per_contract: float = 0.08,
    max_cost_share: float = 0.10,
    freeze_iv: bool = False,
    allow_overlap: bool = False,
    min_premium: float = 0.50,
    tradeable_spreads: bool = True,
    iv_beta: float = IV_BETA,
) -> BacktestResult:
    """Trade the chart rules over real price history at modelled option prices.

    **Signal on a bar's close, fill at the next bar's open.** Same-bar fills are
    the most common way a backtest invents an edge, and this one does not take
    them: the entry uses the *next* session's open, which is a price nobody knew
    when the signal fired.

    ``max_cost_share`` is the cost gate the live bot applies before anything
    else: a candidate whose round-trip friction exceeds this share of its target
    is refused. It is applied here too, and it is why so many signals produce no
    trade -- which is the point. A backtest that skips the gate measures a
    strategy the bot would never have run.

    The target is ``target_gain`` of the entry mid, in dollars, so at the
    defaults friction may be at most 5% of premium. Every tradeable spread band
    in `TRADEABLE_SPREAD_BY_PREMIUM` is wider than that (7.2% to 11.9%), so the
    defaults take **no trades**: a 50% target on a single leg does not clear ten
    times its own friction. That is the finding, not a malfunction, and
    ``skipped_cost_gate`` counts every refusal.

    ``freeze_iv`` holds implied volatility at its entry level for the life of the
    trade, and exists to answer a specific worry about this design. Marking a
    position with an implied volatility rescaled from *trailing* realised
    volatility means any large move raises the mark -- so a put during a violent
    rally can be marked up because volatility rose, and the position profits from
    being wrong. The trailing window is causally clean, but it still lets a
    modelling choice, rather than the direction of the bet, produce the return.
    Running both ways separates the two: whatever survives with the volatility
    pinned is attributable to direction.
    """
    from tbot.compute.indicators import macd as macd_of
    from tbot.compute.indicators import rsi as rsi_of

    closes = [b.c for b in bars]
    res = BacktestResult(sessions=len(bars))
    if len(closes) < 300:
        res.notes.append("not enough history to warm the indicators")
        return res
    if max_hold_days < 1:
        # A zero-day hold closes every trade on its entry bar at its entry mid:
        # a round trip whose exit nobody observed. Refuse to produce any.
        res.notes.append(f"max_hold_days={max_hold_days}: no exit can be observed")
        return res

    rsis = rsi_of(closes, warmup=250)
    m = macd_of(closes, warmup=250)
    hist = m.histogram

    open_until = -1          # no overlapping positions; one at a time
    for i in range(260, len(bars) - 1):
        if i <= open_until:
            continue
        r = rsis[i]
        h, hprev = hist[i], hist[i - 1]
        if r is None or h is None or hprev is None:
            continue

        # The chart path, in the same shape the live code uses: momentum and
        # extension must agree before a direction is claimed at all.
        rising = h > hprev
        if r >= rsi_high and rising:
            right, direction = "C", "up"
        elif r <= rsi_low and not rising:
            right, direction = "P", "down"
        else:
            continue
        res.signals += 1

        rv = _realised_vol(closes, i)
        if rv is None:
            continue

        entry_bar = bars[i + 1]                     # fill on the NEXT open
        spot_in = entry_bar.o
        expiry = entry_bar.d + dt.timedelta(days=target_dte)
        iv = modelled_iv(target_dte, rv, iv_beta)

        # Nearest strike on a $5 grid that the budget can actually reach. The
        # affordability test comes before the choice, never after it.
        strike = None
        for offset in range(0, 40):
            k = round((spot_in + (offset * 5 if right == "C" else -offset * 5)) / 5) * 5
            if k <= 0:
                # A put search walking down from a low spot runs off the bottom
                # of the strike ladder. There is no contract there.
                break
            mid = _price(spot_in, k, target_dte, iv, right)
            # The live premium floor, applied here too. Below it the spread is
            # the whole of the mid price, so a cheap contract is the most
            # expensive trade available -- and a backtest that buys them is not
            # measuring the strategy the bot runs.
            # Affordability is judged on the price actually paid -- mid plus
            # half the spread, plus the entry fee -- not on the mid. Checking
            # the mid bought 7 of 38 contracts for more than the budget.
            fill = mid * (1.0 + modelled_spread_fraction(
                mid, tradeable_only=tradeable_spreads) / 2.0)
            if min_premium <= mid and fill * 100.0 + fee_per_contract <= budget:
                strike, entry_mid = float(k), mid
                break
        if strike is None:
            res.skipped_unaffordable += 1
            continue

        frac = modelled_spread_fraction(entry_mid,
                                        tradeable_only=tradeable_spreads)
        half = entry_mid * frac / 2.0
        # Cross half the spread each way, as the live simulator does.
        entry_fill = entry_mid + half
        round_trip = half * 2 * 100.0 + fee_per_contract * 2
        # Live R6: friction at most a tenth of the dollar target. The target is
        # the gain the exit rule below waits for, `target_gain` of the entry
        # mid. This read `* (1 / target_gain)`, which at a 50% target allowed
        # friction of 20% of premium where the live rule allows 5% -- a gate
        # four times looser than the bot's -- and divided by zero at 0.
        target = entry_mid * 100.0 * target_gain
        if target <= 0 or round_trip > target * max_cost_share:
            res.skipped_cost_gate += 1
            continue

        # ---- hold, exiting on target, stop, or the clock
        # Signal on a close, fill on the next open -- for the exit as for the
        # entry. A target or stop seen on bar j's close fills at bar j+1's
        # open, so the whole hold window plus that one bar must exist. A trade
        # whose exit nobody could observe is not a trade.
        if i + 2 + max_hold_days > len(bars) - 1:
            res.notes.append(
                f"{entry_bar.d}: signal too close to the end of data to hold "
                f"{max_hold_days} sessions and fill an exit")
            continue
        exit_i, exit_mid, spot_out, reason = i + 1, entry_mid, spot_in, "time"
        for j in range(i + 2, i + 2 + max_hold_days):
            left = (expiry - bars[j].d).days
            rv_j = rv if freeze_iv else (_realised_vol(closes, j) or rv)
            iv_j = modelled_iv(max(left, 1), rv_j, iv_beta)
            mid_j = _price(bars[j].c, strike, left, iv_j, right)
            # A time exit is scheduled in advance, so it may fill on the
            # close it was scheduled for.
            exit_i, exit_mid, spot_out = j, mid_j, bars[j].c
            if mid_j >= entry_mid * (1 + target_gain):
                reason = "target"
            elif mid_j <= entry_mid * (1 - stop_loss):
                reason = "stop"
            else:
                continue
            # Triggered on this close: fill at the next session's open, at the
            # implied volatility known when the trigger fired.
            nxt = bars[j + 1]
            left_next = (expiry - nxt.d).days
            exit_i, spot_out = j + 1, nxt.o
            exit_mid = _price(nxt.o, strike, left_next,
                              modelled_iv(max(left_next, 1), rv_j, iv_beta), right)
            break

        exit_half = exit_mid * modelled_spread_fraction(
            exit_mid, tradeable_only=tradeable_spreads) / 2.0
        exit_fill = max(0.0, exit_mid - exit_half)
        res.trades.append(ModelledTrade(
            opened=entry_bar.d, closed=bars[exit_i].d, right=right,
            strike=strike, expiry=expiry, dte_at_entry=target_dte,
            spot_in=spot_in, spot_out=spot_out,
            entry_mid=entry_mid, exit_mid=exit_mid,
            entry_fill=entry_fill, exit_fill=exit_fill,
            spread_cost=round((half + exit_half) * 100.0, 2),
            fees=fee_per_contract * 2, carried_by="chart",
            reason=f"{direction} on RSI {r:.0f}, exit {reason}",
        ))
        if not allow_overlap:
            open_until = exit_i
    return res


def sweep(bars: list[_Bar], variants: list[dict]) -> dict:
    """Run a family of rule variants and correct for having run a family.

    One backtest of one parameterisation answers almost nothing: the parameters
    were chosen by someone who had already seen the data, and a single result
    cannot distinguish a real effect from the best of many quiet attempts. A
    sweep is honest about that -- it runs the whole family and then applies the
    correction that having run a family requires.

    The correction is Sidak: with ``k`` variants tested, a nominal 5% threshold
    becomes ``1 - 0.95 ** (1/k)``. At 24 variants that is 0.21%, so a variant has
    to be far more convincing on its own than it would need to be if it had been
    the only thing tried. This is the same discipline that reduced 42 indicator
    rules to one survivor.

    Returned per variant: trades, directional accuracy, win rate with a Wilson
    interval, net per trade, and whether the result clears the corrected bar.
    Also returned in aggregate, because the pooled sample is the one large enough
    to say anything at all.
    """
    from tbot.research.metrics import MIN_SAMPLE, wilson_interval

    rows: list[dict] = []
    all_trades: list[ModelledTrade] = []
    seen: set[tuple] = set()
    variant_trades = 0
    k = max(1, len(variants))
    alpha = 1.0 - 0.95 ** (1.0 / k)
    # Two-sided normal quantile for the corrected alpha, via a rational
    # approximation good to ~4.5e-4 -- ample for a significance boundary.
    z = _normal_quantile(1.0 - alpha / 2.0)

    for v in variants:
        res = run_backtest(bars, **v)
        n = len(res.trades)
        if n == 0:
            rows.append({**v, "n": 0, "verdict": "no trades"})
            continue
        # Every variant replays the same bars, so one entry recurs in every
        # variant that takes it. Pooling each copy counted three stop levels'
        # 38 trades as 114 and narrowed the interval by repetition. The pool
        # keeps one instance per contract entry -- the first variant's. Entries
        # that differ only slightly (another tenor, a day later) remain
        # correlated and are still pooled; this removes duplicates, not that.
        variant_trades += n
        for t in res.trades:
            key = (t.opened, t.right, t.strike, t.expiry)
            if key not in seen:
                seen.add(key)
                all_trades.append(t)
        if n < MIN_SAMPLE:
            rows.append({**v, "n": n, "verdict": "insufficient",
                         "reason": f"{n} < {MIN_SAMPLE}"})
            continue
        wins = sum(1 for t in res.trades if t.won)
        right = sum(1 for t in res.trades if t.was_right_directionally)
        net = sum(t.net for t in res.trades)
        lo, _ = wilson_interval(wins, n, z=z)
        rows.append({
            **v, "n": n,
            "directional_accuracy": round(right / n, 4),
            "win_rate": round(wins / n, 4),
            "corrected_ci_low": round(lo, 4),
            "net_per_trade": round(net / n, 2),
            "net": round(net, 2),
            # Beating chance at the corrected level AND making money after the
            # spread. Either alone is not a result.
            "verdict": "survives" if lo > 0.5 and net > 0 else "unproven",
        })

    pooled = _summarise(all_trades)
    pooled["variant_trades"] = variant_trades
    return {"variants": rows, "pooled": pooled, "tested": k,
            "corrected_alpha": round(alpha, 5)}


def _summarise(trades: list[ModelledTrade]) -> dict:
    from tbot.research.metrics import MIN_SAMPLE, wilson_interval

    n = len(trades)
    if n == 0:
        return {"n": 0, "insufficient": True, "reason": f"0 < {MIN_SAMPLE}"}
    if n < MIN_SAMPLE:
        return {"n": n, "insufficient": True, "reason": f"{n} < {MIN_SAMPLE}"}
    wins = sum(1 for t in trades if t.won)
    right = sum(1 for t in trades if t.was_right_directionally)
    gross = sorted(t.gross for t in trades)
    net_each = sorted(t.net for t in trades)
    total_net = sum(net_each)
    lo, hi = wilson_interval(wins, n)
    top = sum(gross[-5:])
    return {
        "n": n,
        "insufficient": False,
        "directional_accuracy": round(right / n, 4),
        "win_rate": round(wins / n, 4),
        "win_rate_ci": (round(lo, 4), round(hi, 4)),
        "median_net": round(net_each[n // 2], 2),
        "mean_net": round(total_net / n, 2),
        "net": round(total_net, 2),
        "mean_cost": round(sum(t.spread_cost + t.fees for t in trades) / n, 2),
        # How much of the whole result rests on a handful of trades. A mean
        # carried by five outliers is the payoff shape of buying options, not
        # evidence of a skill that will repeat.
        "top5_share_of_gross": (round(top / sum(gross), 4)
                                if sum(gross) > 0 else None),
    }


def _normal_quantile(p: float) -> float:
    """Inverse standard normal CDF (Acklam's rational approximation)."""
    if not 0.0 < p < 1.0:
        raise ValueError("p must be in (0, 1)")
    a = (-3.969683028665376e+01, 2.209460984245205e+02, -2.759285104469687e+02,
         1.383577518672690e+02, -3.066479806614716e+01, 2.506628277459239e+00)
    b = (-5.447609879822406e+01, 1.615858368580409e+02, -1.556989798598866e+02,
         6.680131188771972e+01, -1.328068155288572e+01)
    c = (-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e+00,
         -2.549732539343734e+00, 4.374664141464968e+00, 2.938163982698783e+00)
    d = (7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e+00,
         3.754408661907416e+00)
    plow, phigh = 0.02425, 1 - 0.02425
    if p < plow:
        q = math.sqrt(-2 * math.log(p))
        return (((((c[0]*q+c[1])*q+c[2])*q+c[3])*q+c[4])*q+c[5]) / \
               ((((d[0]*q+d[1])*q+d[2])*q+d[3])*q+1)
    if p > phigh:
        q = math.sqrt(-2 * math.log(1 - p))
        return -(((((c[0]*q+c[1])*q+c[2])*q+c[3])*q+c[4])*q+c[5]) / \
                ((((d[0]*q+d[1])*q+d[2])*q+d[3])*q+1)
    q = p - 0.5
    r = q * q
    return (((((a[0]*r+a[1])*r+a[2])*r+a[3])*r+a[4])*r+a[5])*q / \
           (((((b[0]*r+b[1])*r+b[2])*r+b[3])*r+b[4])*r+1)
