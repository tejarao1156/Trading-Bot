# UI line-by-line: independent verification

Date: 2026-09-24, about 19:36 ET (market closed). Checked against the live dashboard at
`http://127.0.0.1:8787` using GET requests only, and against `src/tbot/web/api.py` and
`src/tbot/web/static/index.html` at the current working tree. No repo files other than this
report were changed, and no orders, restarts or POSTs were made.

This pass checked nine findings. Six are real, some only in part, and severities were
lowered where the claim was bigger than the evidence. Three are refuted. **None of them is
WRONG_DATA:** no number on the page that the operator would act on is wrong. Every real
finding is information that is served but not shown, or wording that is misleading.

## Verified findings

| # | Panel | Field | Severity (verified) | Evidence | file:line |
|---|---|---|---|---|---|
| 1 | Potential buys (#watchlist) | `hold_horizon_hours`, `probability_note` (and `outcomes_note`) | MISSING (moderate) | The Odds column prints `x.probability`, which is the chance of touching the target **within 2 trading hours**. The live payload has `probability` 0.688 and `probability_to_expiry` 0.912 for TSLA260930C00405000. The column header just says "Odds". The caption under it is a fixed string ("the option's own implied probability of touching the level, not a forecast") that never mentions the 2-hour window. The server's `probability_note` says it ("...within the 2 trading hours the exit rules allow a position to be held, not by expiry"), but no code on the page reads it. So an operator can take a 2-hour touch probability for a probability to expiry. The number is correct; the missing piece is its horizon. | api.py:5354-5364 / index.html:644-646 (and header index.html:390-391) |
| 2 | Cycle log (#cycles) | `elapsed_s`, `top_confidence`, `news_items` | MISSING (low) | Live rows carry `elapsed_s`=1.46, `news_items`=516 and `top_confidence`=0.0. The row renderer draws only `at`, `level`, `clusters`, `candidates`, `orders` and `cycleDetail(c)` (errors, notes or rejections). The strings `elapsed`, `overrun` and `stage_budget` do not appear anywhere on the page, so **how long a cycle took is not visible anywhere**. This is the failure that happened in the Crawl-delay incident (601 s cycles against a 60 s budget). Heartbeat and idle time (`rs.idle_s`, index.html:1236) show whether the loop is alive, not how slow it is. | index.html:3454-3462 |
| 3 | What it has learned (#learning) | `summary` (when there are no adjustments), `observations`, `updated_at` | MISSING (low). Downgraded and narrowed. | The render code shows `lr.summary` **only** when `lr.adjustments.length > 0`. Right now `adjustments` is `[]`, so the page prints "nothing learned yet / thresholds adapt once 30 outcomes exist". It drops the live summary: "no adjustments yet: **28 observations**... 2 name(s) reached the source bucket that are not sources and were refused (opening_drive, signal_desk)". calibration.py:141-143 says that refusal message exists so a writer defect is visible, and the page hides it. `updated_at` is shown nowhere either. **Narrowing:** `is_learning` is exactly `bool(adjustments)` (calibration.py:136-137), and that is the branch the page already uses, so it *is* shown as "nothing learned yet". Every learned change to `source_weights`, `class_direction` or `model_error_abs` also creates an `Adjustment` (`source:X`, `class:X`, `repricer:model_error_abs`; calibration.py:678-684, 741-743), and the page draws adjustments. The 26 current `source_weights` are the priors. So the six-field claim is overstated: the real gap is the dropped summary, the observation count and the timestamp. | api.py:5888-5920 / index.html:3175-3182 |
| 4 | Why it is not trading / Book freshness | `blockers.chain_attempts` | MISSING (low). Downgraded. | It is true that `chain_attempts` has no reader in index.html. But the claim that "none of the why reaches any panel" is **false**. The `data` factor's `why` is drawn in #blockers (index.html:754) and in the n2t header (index.html:912), and it currently reads "using cboe_delayed at 69% quality -- BUT its book is 3.4h old, past the 20-minute ceiling, so no source is fresh enough to open on". What really goes unshown is **why there is no fallback**: `nasdaq_chain` and `yahoo_chain` are "not asked", switched off by a robots.txt blanket Disallow. The health table shows both as status `unknown` with an empty detail, and the words `robots`, `Disallow` and `not asked` do not appear on the page. | api.py:5679-5684 |
| 5 | Webull halt banner | `webull.halt_basis` | MISSING (low, dormant) | Written only at api.py:4744 from `_venue_halt` (api.py:2901-2911). It is `"cycle"` when the engine actually refused to send anything, and `"reading"` when the venue's last check did not answer, which may mean the loop itself has stopped. The halt banner shows only `halt_reason` and `halt_note` (index.html:1676-1677), so the banner cannot tell "the desk withheld orders" apart from "the venue looks down". It does not fire right now (`halted: false`, `halt_basis: null`). | index.html:1676-1677 |
| 6 | Header session chip (#c-session) | text | COSMETIC | Live `/api/status.session.close` is `2026-09-24T16:00:00-04:00` and `market_open` is false at 19:36 ET. `sessionChip` returns `market closed · closes 16:00` whether or not that close has already passed (index.html:958-959). On an early-close day after 13:00 it would still say "HALF DAY, closes 13:00" in warn colour. Before the open it would print the close instead of the next open. | index.html:949-960 |

## Refuted

- **Webull slippage "dropped" (#webullnote), MISSING. Refuted.** The prose that *is* drawn,
  `w.trades_note` (index.html:1800), contains every number the finding says is missing. The
  live text reads "39 of 53 recorded fills bettered the limit..., 14 filled exactly at it and 0
  filled worse, for $844.00 in total... Measured against that touch, the 48 fills ... come to
  $-18.00 (29x cboe_delayed, 19x nasdaq_chain). 5 fill(s) are outside the recorded book". That
  covers the favourable, at-limit and adverse counts, the limit residual, the touch residual and
  the `touch_sources` split. It also includes the per-side means. The only thing absent is a
  table, which is a layout choice and not missing data (api.py:3326-3406, 3549-3552).
- **#rejections blank when `{}`, COSMETIC. Refuted.** The empty case is handled at
  index.html:3435-3452. `rj==null` prints "/api/rejections did not answer". An empty `{}` with a
  binding factor prints "nothing was proposed, so nothing was rejected", then the binding
  factor, its value against the threshold, the verdict and the fix. With no binding factor it
  prints "nothing rejected". Lines 3288-3289 only fill the non-empty case. The finding read
  those lines and missed the fallback below them.
- **P&L chips reuse `chip dead`, COSMETIC. Refuted.** It is true that negative net P&L gets
  `className='chip dead'` (index.html:1284, not 1285). But the finding assumes red is kept only
  for "unreachable / stale / broken", and on this page it is not. `dead` is also used for level
  L0 (index.html:2763), a prod profile with unclamped limits (2415), a low data score (3096) and
  a missing venue (2779). The chip text ("DAY RECORDED -$23.24 · 2T") says plainly that it is a
  P&L, and red for a loss is the ordinary convention. There is no misreading that would lead to
  a wrong action.

## Notes

- Nothing found here breaks CLAUDE.md §7's rule that the dashboard is read-only, or the rule
  that the bot does not depend on the dashboard. Every finding is about display or display
  wiring.
- Findings 1 to 5 are all the same kind of gap: "served, computed, read by nobody". That is the
  pattern CLAUDE.md names. The existing endpoint-reader test works per endpoint, not per field,
  so it cannot catch any of them.
