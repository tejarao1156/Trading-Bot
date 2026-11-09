# Kronos shadow signal: walk-forward backtest

Run at 2026-10-27T22:48:48.123820-04:00. Offline, read-only. No order was
placed; this script is never imported by the live application.

**NOT CLAIMED: any trading edge, any profit.** This measures a 5- and/or
15-minute-ahead candle forecast only, over 22 trading days of one ticker.
It says nothing about a multi-week horizon, which cannot be honestly
tested from the history that exists (see
`docs/audit/research/kronos-integration.md` section 5.2).

## Data

- 8220 point-in-time settled 1-minute TSLA bars,
  22 trading days, 2026-09-28 15:30:00-04:00 to 2026-10-27 15:59:00-04:00.
- Device used: `mps`.
- Degraded-day proxy (see `kronos_replay.py` module docstring for why this,
  not the live capability ladder, which this offline script cannot read):
  a day below 90% of its expected regular-session
  minute count is excluded wholesale.
  Excluded: {'2026-09-28': 0.077}.

## Results

| Horizon | Candidate windows | Graded (n) | Errored | Direction right % (model) | Direction right % (lazy) | Mean miss % (model) | Mean miss % (lazy) |
|---|---|---|---|---|---|---|---|
| 5 min | 1491 | 200 | 0 | 34.0% | 0.0% | 0.146% | 0.109% |
| 15 min | 483 | 200 | 0 | 43.0% | 0.0% | 0.292% | 0.177% |

`n` is the number of non-overlapping scored windows actually graded (a window
is skipped from grading, not estimated, when the forecast itself errored or no
resolving bar exists). "Non-overlapping" means the SCORED outcome period for
one window never shares a minute with another's; the lookback context windows
use to build their forecast is allowed to overlap, as stated in this script's
own module docstring.

## Honesty notes

- 22 trading days, one ticker, one short calendar stretch, one volatility
  regime. These are NOT 22 x (windows/day) independent observations of
  different market conditions -- CLAUDE.md section 5's own warning. Clearing
  the 30-observation floor here is a floor for REPORTING a
  number at all, not evidence the number generalises.
- No cost (spread, fees, slippage) is charged anywhere in this report: it
  compares a forecast CLOSE to a recorded CLOSE, nothing more. CLAUDE.md
  section 4's friction-ceiling rules are not applied because there is no
  trade here to apply them to.
- The model's own `sample_count=1` forecast is not deterministic (the sandbox
  run measured a $2.41 spread across 5 independent calls on one window); this
  report reflects ONE run's sampling, not an average over repeated calls.
- "Direction right % (lazy)" is near-structurally 0%: the lazy baseline always
  predicts "flat" (no change), and a continuous recorded price is almost never
  bit-for-bit equal to the prior close, so the lazy baseline can almost never be
  scored "right" on direction under this strict definition. A model beating 0%
  on this column is not evidence it beats the lazy baseline -- the MEAN MISS %
  columns are the fair comparison between the two, since both are scored the
  same way there.
- This file is overwritten by the next run of `kronos_replay.py`. It is not a
  historical record; `docs/audit/research/kronos-integration.md` is the
  decision record.
- At 5 minutes: the model's mean miss (0.146%) is WORSE than the lazy baseline's (0.109%). Stated plainly, not spun either way.
- At 15 minutes: the model's mean miss (0.292%) is WORSE than the lazy baseline's (0.177%). Stated plainly, not spun either way.
