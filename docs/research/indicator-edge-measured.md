# Do MACD and RSI actually predict TSLA? Measured, 2026-09-04

**Answer: no, not as standalone signals. One rule out of 42 survived, which is
what chance alone predicts.**

This was measured because the operator asked for MACD and RSI to drive
decisions, and the repository rule is that anything added needs evidence that it
works. The evidence says these two do not work the way they are usually used.

## Method

- Free Yahoo bars: 4,626 five-minute bars (85 days) and 5,085 hourly bars
  (3 years, 2023-10-09 to 2026-09-04).
- Signal on a bar's **close**, return measured from the **next** bar's open.
  No same-bar fills.
- Up-rate compared against the **unconditional base rate** over the same
  windows. Without that comparison the numbers are meaningless.
- Wilson 95% intervals on the up-rate.

## First pass, overlapping windows — looked excellent

| Rule | 5m, 12 bars ahead | Verdict |
|---|---|---|
| RSI > 70 | 65.9% up vs 50.2% base, n=343 | apparent EDGE |
| RSI > 75 | 68.0% up vs 50.2% base, n=181 | apparent EDGE |
| RSI < 25 | 40.0% up vs 50.2% base, n=140 | apparent INVERSE |
| MACD crosses up | 44.4% up, n=169 | none |

## Second pass, non-overlapping windows — almost all of it vanished

Overlapping forward returns are autocorrelated. Consecutive signals share most
of their holding period, so they are close to the same observation counted many
times, and a Wilson interval computed on them is far too narrow. Taking each
signal only after the previous holding period has closed:

| Rule | n before | n after | Result |
|---|---|---|---|
| RSI > 70 (5m) | 343 | **52** | 67.3%, CI [53.8%, 78.5%] — survives |
| RSI > 75 (5m) | 181 | **32** | 65.6%, CI [48.3%, 79.6%] — not significant |
| RSI < 30 (5m) | 267 | **50** | 56.0%, CI [42.3%, 68.8%] — not significant |
| RSI < 30 (1h) | 366 | **80** | 58.8%, CI [47.8%, 68.9%] — not significant |
| RSI > 75 (1h) | 209 | **47** | 59.6%, CI [45.3%, 72.4%] — not significant |
| MACD crosses up (5m) | 169 | 136 | 42.6% — **below base** |
| MACD crosses up (1h) | 175 | 160 | 48.1% — **below base** |
| MACD crosses down (1h) | 175 | 165 | 43.6% — **below base** |

The sample fell by 85% and every interval widened to cover the base rate.

## Third pass, out of sample — nothing survived

Fitting on the first half and testing on the second left every RSI rule below
the 30-observation floor, and both MACD rules still not significant.

## Findings

1. **MACD has no measurable edge on TSLA at any horizon or timeframe tested.**
   Every histogram cross came in at or below the base rate. Crosses up produced
   42.6% (5m) and 48.1% (1h) against bases near 50%. This is the clearest result
   in the study.
2. **RSI mean reversion — buying oversold — is not supported.** RSI < 30 was
   *inverse* on 5-minute bars under overlapping windows and merely
   not-significant once corrected.
3. **One rule survived**: RSI > 70 on 5-minute bars over 12 bars, n=52. With
   roughly 42 rules tested, about two false positives at 95% are expected by
   chance, so a single survivor is exactly the null result.
4. **The two timeframes contradicted each other** on oversold, which is the
   signature of a fragile finding rather than a real effect.

## What this changes in the design

**MACD and RSI must not be allowed to originate a trade.** There is no evidence
they can. They remain a bounded filter on direction, which is what the code
already did — that design is now evidence-backed rather than assumed.

This is not a claim that indicators are useless. It is a claim that *these naive
threshold rules, alone, on this data* show nothing. Conditional use, such as RSI
given an event class or as entry timing on a view formed elsewhere, is untested
and remains open.

## Limits, stated plainly

- 85 days of 5-minute bars is one market regime, not a sample of regimes. Five
  years needs Alpaca credentials; Yahoo caps 5-minute history at 60-85 days.
- Even 3 years of hourly gives only ~564 independent 8-bar windows.
- This measures underlying direction, not option profit and loss. Volatility and
  theta are not in it, and both work against a buyer.
- No transaction costs. Including them makes every result worse.

## Reproduce

`docs/research/scripts/` — the study is two scripts, one for the raw pass and
one for the three stress attacks.
