# The 100 AI Trading Strategies Arena — structured reference

Source: "I Built 100 AI Trading Strategies And Made Them Compete", by @seb.ai
([Google Doc](https://docs.google.com/document/d/14kCaQ5zcW7XOd7PlRAZKeh0-Km9AhrpiBW-LbigERGo/mobilebasic)),
retrieved 2026-09-03. The document labels itself simulated / paper-trading research, not
financial advice, and repeats that backtests can overfit and past performance does not predict
future results.

This file records the method faithfully so the Trading-Bot implementation can follow it. Where
the guide's assumptions do not survive contact with real TSLA options data, the divergence is
noted in a **Adaptation** block rather than silently changed. See `PRD.md` for what we actually
build.

---

## 1. The core idea

Instead of betting on one strategy, generate many rule-based strategy concepts and put every one
through an identical evaluation, so comparison is fair. Then remove the weak ones systematically
rather than by gut feeling.

Every strategy is evaluated with the same historical data, the same assumptions, the same fee and
slippage model, the same performance metrics, and the same risk rules.

**The pipeline**

```
100 strategy ideas
  -> backtest all 100
  -> remove weak ones
  -> stress test survivors
  -> rank results
  -> top finalists
  -> forward paper test
```

The guide's own illustrative funnel: 100 strategies enter, 24 survive backtesting, 10 survive
stress testing, 5 become finalists.

---

## 2. Step 1 — build 100 different rule sets

Strategies must be meaningfully different from each other, or you are testing one idea a hundred
times. The guide spreads them across ten categories:

| | |
|---|---|
| Momentum | Trend following |
| Breakout | Mean reversion |
| Volatility | Moving average |
| Relative strength index | Moving average convergence divergence |
| Volume | Multi-factor |

### The generation prompt (verbatim from the guide)

```
You are my quantitative strategy research assistant.

Generate 100 UNIQUE rule-based trading strategy concepts
for educational backtesting.

Do not create vague strategies. Every strategy must have:

STRATEGY ID:
STRATEGY NAME:
CATEGORY:
MARKET:
TIMEFRAME:
ENTRY RULE:
EXIT RULE:
STOP RULE:
TAKE-PROFIT RULE:
FILTERS:
POSITION SIZING LOGIC:
WHEN NOT TO TRADE:
HYPOTHESIS:
WHY THIS MIGHT HAVE AN EDGE:
MAIN RISK:

Make the strategies meaningfully different from each other.
Do not claim any strategy is profitable.
Do not use future information. Do not use look-ahead bias.
```

### The specification form

Before a strategy can be tested it must be fully specified:

```
STRATEGY ID:          ASSET:                TIMEFRAME:
LONG / SHORT:         ENTRY CONDITION 1:    ENTRY CONDITION 2:
ENTRY CONDITION 3:    EXIT CONDITION:       STOP LOSS:
TARGET:               POSITION SIZE:        MAX OPEN POSITIONS:
SESSION FILTER:       MARKET REGIME FILTER: FEES:
SLIPPAGE:
```

### Testability checklist

- [ ] Rules are objective
- [ ] No subjective language
- [ ] No future data
- [ ] Entry is defined
- [ ] Exit is defined
- [ ] Risk is defined
- [ ] Fees included
- [ ] Slippage included
- [ ] Strategy can be coded

**Adaptation for options.** The guide's form assumes a directional instrument. An options
strategy needs four more fields: contract selection rule (delta or moneyness band), expiry
selection rule (days to expiry band), maximum acceptable bid-ask as a fraction of mid, and
minimum open interest. Without these the same "rule" can mean a $95 lottery ticket or a $1,973
near-the-money contract. See PRD section 7.

---

## 3. Step 2 — backtest all 100

A backtest replays a strategy's rules against past price data. The guide is explicit that it is a
filter, not a guarantee. Metrics tracked for every strategy:

| | |
|---|---|
| Total return | Compound annual growth rate, where appropriate |
| Win rate | Average win |
| Average loss | Profit factor |
| Maximum drawdown | Sharpe or another risk-adjusted metric |
| Number of trades | Expectancy |

### The backtest review prompt (verbatim)

```
You are my backtest review assistant.
I will provide historical backtest results.

For each strategy return:

STRATEGY ID:
TOTAL RETURN:
MAX DRAWDOWN:
WIN RATE:
PROFIT FACTOR:
EXPECTANCY:
NUMBER OF TRADES:
AVERAGE WIN:
AVERAGE LOSS:
RISK-ADJUSTED PERFORMANCE:
CONSISTENCY:
POTENTIAL OVERFITTING FLAGS:
DATA QUALITY FLAGS:
FINAL NOTES:

Do not assume high return means high quality.
Pay special attention to risk, sample size, and robustness.
```

---

## 4. Quality control — bad backtests create fake winners

The guide names eight failure modes:

| | |
|---|---|
| Look-ahead bias | Survivorship bias |
| Overfitting | Data snooping |
| Too few trades | Ignoring fees |
| Ignoring slippage | Curve fitting |

### Backtest quality checklist

- [ ] No future information used
- [ ] Fees included
- [ ] Slippage included
- [ ] Enough trades
- [ ] Multiple market periods
- [ ] No parameter tuning on full dataset
- [ ] Train / test split used
- [ ] Out-of-sample data preserved

> "A beautiful equity curve can still be a bad strategy."

---

## 5. Step 3 — remove the weak ones

Sample elimination criteria; the guide instructs you to set your own thresholds. Remove if:

- Negative expectancy
- Profit factor below threshold
- Drawdown above threshold
- Too few trades
- Extremely unstable results
- Depends on one unusual period
- Clearly overfit
- Breaks when fees are added

### The elimination judge prompt (verbatim)

```
You are my strategy elimination judge.
Review the backtest results and classify each strategy:

KEEP   REVIEW   ELIMINATE

Evaluate:

EXPECTANCY
DRAWDOWN
SAMPLE SIZE
PROFIT FACTOR
CONSISTENCY
ROBUSTNESS
FEE SENSITIVITY
OVERFITTING RISK

Return:

STRATEGY ID:
VERDICT:
TOP REASON:
RISK FLAGS:
WHAT WOULD NEED TO IMPROVE:

Do not rank strategies only by return.
```

---

## 6. Step 4 — try to break the survivors

Stress-test each survivor against conditions it has not seen:

| | |
|---|---|
| Market crash | High volatility |
| Low volatility | Trending market |
| Sideways market | Losing streak |
| Higher fees | Higher slippage |
| Delayed execution | Parameter changes |
| Different assets | Different time periods |

### The stress-test prompt (verbatim)

```
You are my strategy stress-test analyst.
Evaluate this strategy under multiple adverse scenarios.

Test:

1. Higher fees
2. Higher slippage
3. Lower win rate
4. Larger losing streak
5. Higher volatility
6. Lower volatility
7. Different market regime
8. Delayed entries
9. Parameter variation
10. Out-of-sample period

Return:

STRESS TEST:
PASSED:
FAILED:
MOST FRAGILE ASSUMPTION:
BIGGEST RISK:
ROBUSTNESS SCORE:
WHAT BREAKS THE STRATEGY:
WHAT REMAINS STABLE:

Do not claim robustness if the evidence is weak.
```

**Adaptation.** For TSLA options, "higher fees" is the weakest of these tests: measured
regulatory fees are $0.09 to $0.12 per single-leg round trip against $20 to $45 of bid-ask
friction. The stress that matters is **wider spreads**, not higher fees. Our stress lab replaces
the fee sweep with a spread-widening sweep and keeps the fee sweep as a formality.

---

## 7. Sequence risk — Monte Carlo

Reshuffle the order of backtested trades thousands of times to see how much the result depends on
the luck of sequence rather than on edge. Track:

| | |
|---|---|
| Maximum expected drawdown range | Losing streak range |
| Equity dispersion | Risk of ruin |
| Outcome distribution | |

The guide notes: simulation does not predict the future, it helps you understand uncertainty.

---

## 8. Step 5 — rank the survivors

Sample weights, adjustable:

| Factor | Weight |
|---|---|
| Performance | 30% |
| Risk-adjusted return | 25% |
| Consistency | 20% |
| Drawdown control | 15% |
| Robustness | 10% |

```
TOTAL SCORE = Performance x 0.30
            + Risk x 0.25
            + Consistency x 0.20
            + Drawdown x 0.15
            + Robustness x 0.10
```

### The ranking prompt (verbatim)

```
You are my strategy ranking analyst.
Rank these surviving strategies using the scoring framework
below. Do not rank by total return alone.

Evaluate:

PERFORMANCE
RISK-ADJUSTED RETURN
DRAWDOWN
CONSISTENCY
ROBUSTNESS
SAMPLE SIZE

Return:

RANK:
STRATEGY:
CATEGORY:
PERFORMANCE SCORE:
RISK SCORE:
CONSISTENCY SCORE:
DRAWDOWN SCORE:
ROBUSTNESS SCORE:
OVERALL SCORE:
BIGGEST STRENGTH:
BIGGEST WEAKNESS:

Clearly flag when two strategies are statistically too similar
to confidently separate.
```

Sample leaderboard shape: rank, bot id, category, score. The guide's illustrative top five run
from 84.2 down to 75.8.

---

## 9. Sanity check — the top five should not be the same bot

If five finalists behave identically they are one strategy wearing five costumes. Review return
correlation, signal correlation, market exposure, timeframe, strategy type, drawdown timing.

### The diversity prompt (verbatim)

```
Compare these finalist strategies for overlap.

Return:

HIGHLY CORRELATED PAIRS:
DUPLICATE LOGIC:
SHARED RISKS:
UNIQUE STRATEGIES:
DIVERSIFICATION SCORE:
WHICH STRATEGIES ADD SOMETHING DIFFERENT:

Do not assume diversification automatically reduces all risk.
```

---

## 10. Steps 6 and 7 — finalists and forward paper testing

Backtesting does not mean a strategy is ready for real money. Finalists enter forward paper
testing on data they have never seen, and **the rules are not changed once results start
appearing**. That is the entire point of the step.

Track: signals, fills, slippage, fees, win/loss, drawdown, rule violations, and the
live-versus-backtest difference.

### Paper-test record template

```
DATE:              BOT:               SIGNAL:
ENTRY:             EXIT:              EXPECTED RESULT:
ACTUAL PAPER RESULT:                  SLIPPAGE:
RULE FOLLOWED:     NOTES:
```

### Weekly review prompt (verbatim)

```
Analyze this week's forward paper-test results.
Compare each bot against its historical backtest.

Return:

BOT:
BACKTEST EXPECTATION:
FORWARD RESULT:
DIFFERENCE:
BIGGEST CHANGE:
RISK FLAG:
CONTINUE / WATCH / PAUSE:

Do not draw strong conclusions from a small number of trades.
```

Ongoing tracking gives every bot a report card: bot, date, trades, win rate, expectancy,
drawdown, notes.

---

## 11. The guide's suggested build

Recommended stack: Python, pandas and numpy, a reputable backtesting framework
(`backtesting.py`, `vectorbt` or similar), matplotlib for charts, SQLite or CSV for results.

Starter project structure:

```
/data  /strategies  /backtests  /results  /risk_tests  /reports
main.py  config.py  README.md
```

The guide's master build prompt asks for an application with eight features: strategy library,
backtest engine, elimination engine, risk lab, leaderboard, finalists, journal, dashboard. It
specifies the dashboard aesthetic: black background, bright orange accents, white typography, a
subtle technical grid, a heads-up-display trading-lab feel, thin borders, minimal clutter, with
panels for the 100-strategy visualisation, backtest cards, an elimination funnel, a stress-test
chamber, a leaderboard and a finalists panel.

It also states hard constraints: use sample data by default, label generated results as sample,
never fabricate live prices, never present backtest data as live performance, no brokerage
execution, no live-money trading, keep API keys in environment variables.

---

## 12. The single most important rule in the document

> "Never ask the AI to invent backtest results. AI creates the rules. The backtesting engine
> calculates the results. Those are two separate jobs — don't let them blur together."

This is the principle the Trading-Bot architecture is built around. Language models generate
hypotheses, classify news, and write reflections. Deterministic code computes every price, fill,
fee, metric and decision. No number a model produces is ever treated as a measurement.

---

## 13. Getting-started checklist (verbatim list)

- [ ] Choose historical dataset
- [ ] Create strategy rules
- [ ] Generate 100 concepts
- [ ] Convert concepts into code
- [ ] Backtest every strategy
- [ ] Include fees
- [ ] Include slippage
- [ ] Save every result
- [ ] Eliminate weak strategies
- [ ] Stress-test survivors
- [ ] Check overfitting
- [ ] Rank survivors
- [ ] Check correlation
- [ ] Select finalists
- [ ] Forward paper test
- [ ] Journal everything
- [ ] Review results

---

## 14. Where we diverge, and why

| Guide says | We do | Reason |
|---|---|---|
| 100 strategies | Start with 30 to 40, grow only if sample size supports it | With 1-2 trades a day, 100 strategies cannot each accumulate a usable sample. Multiple testing across 100 variants destroys significance |
| Stress-test higher fees | Stress-test wider spreads | Measured: fees are $0.09-0.12 per round trip, spreads are $20-45 |
| Weighted score ranks finalists | Same weights, plus a minimum-sample gate | A score computed on 8 trades is noise; we refuse to rank below a sample floor |
| Backtest on historical data | Four data tiers, each labelled | No free historical option chains exist; modelled prices must never be mixed with recorded ones |
| Take-profit as a fixed target | Target derived as 10x measured round-trip friction | A fixed $50-100 target loses 15-46% of itself to the bid-ask |

Every one of these divergences is evidenced in `PRD.md` and the plan's appendices.
