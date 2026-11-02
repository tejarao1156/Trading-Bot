# Is it safe to trade this pattern with real money? — 28 Oct 2026

**Direct answer: no, not right now.** Not "risky but might work" — the
system's own live readiness check, which already exists in the code and
runs every cycle, says NOT READY, and the gap to "ready" is large, not
marginal.

This is not a judgment call. It is read from `/api/learning`'s own
`readiness` block, computed fresh as of this writing.

## The bar, and where we actually stand

| Check | Needed | Actual, right now | Clears? |
|---|---|---|---|
| Net profit after costs | positive | **-$291.49** | No |
| Win rate vs. breakeven | ≥ 56.6% | 29.3% (point estimate) | No |
| Win rate, worst-case read | ≥ 56.6% | 19.2% (Wilson lower bound) | No |
| Max drawdown | ≤ 30% | **48.5%** | No |
| Most recent 19 trades | not worse than average | lost $205.28 | No |
| Risk-adjusted return (Sharpe) | > 0.00 | -0.15 | No |

Every single check fails. None is close. This is measured on 58 of the
ledger's recorded round trips (7 more are excluded because the system was
degraded while they happened — a known, deliberate exclusion, not cherry-
picking in our favour).

## Why this bar exists, and why it isn't optional

This project's own standing rule: nothing adapts, and nothing gets trusted
with more money, below a 30-observation floor, and a result below that
floor is reported as insufficient, never as a finding. The readiness check
above already enforces that discipline mechanically — it is not something I
am applying on top; it is already running, unattended, every cycle.

The code also already treats real money as structurally different from
paper, not just a bigger number: every real-money venue's credentials get a
**separate, tighter, code-pinned ceiling** (`PROD_CEILINGS`, `PROD_PINNED`,
`LONG_TERM_PINNED`, `R17_PINNED`, and others) that a paper-mode change
cannot touch, each enforced by test. That architecture exists specifically
so a paper experiment can never silently reach real dollars.

## What would actually need to change before this is a different answer

Not "wait 10 days" by itself — wait until:

1. The readiness block above says **ready: true** (all six checks clear),
   measured on at least 30 trades per strategy being proposed for real
   money.
2. The failure is checked against the **most recent** window, not just the
   all-time average — a strategy that worked and then stopped is not an
   edge, by this project's own stated rule.
3. The result survives being re-measured after the fact, not just believed
   the first time it clears the bar (same discipline as the hold-horizon
   refute-only study described in `reading_prior.py` — one crossing proves
   nothing; it takes repeated, independent looks that agree).

Until then, the honest statement is: this is a paper experiment that is
currently losing money by a wide margin on every measure the system uses to
judge itself. "Safe" and "ready for real money" are not the same claim, and
right now neither is true for the second one.
