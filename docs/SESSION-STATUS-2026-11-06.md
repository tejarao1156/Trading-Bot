# Status — 6-9 Nov 2026

🟢 Done · 🟠 Needs attention / in progress · 🔴 Not started / needs your decision

**Updated 2026-11-09 15:30 ET.** One line per item, status only. The full
write-up for every 🟢 row below — what it was, why it was built that way, the
exact commits, every bug found and fixed along the way — lives in
[`docs/SESSION-STATUS-2026-11-06-DETAIL.md`](SESSION-STATUS-2026-11-06-DETAIL.md),
never pruned, only appended to. This file is safe to leave open; it updates
whenever asked and nothing else writes to it.

## Standing instruction, 9 Nov ~11:00 ET

The operator's own words, this session: build everything now, do not deploy/merge any
of it; once the market closes, synthesize the gaps the research passes below actually
found, fix them in the code, then **merge one at a time with a full regression between
each** (this repo's own existing convention — nothing new). Governs every item below
until he says otherwise.

## In flight right now (background, not merged)

| # | Item | Status |
|---|---|---|
| B1 | Daily council review expanded: full trade/shadow-prediction/GEX-flow-chain data per strategy, open discussion not 2 closed questions, per-trade "why did this fire" angle, yesterday's verdict fed back as context | 🟢 Complete and verified — 2 commits (`a8569a40` feature, `fdd3c992` a real regression found+fixed: a guard test caught the new `shadow_decision_features` read as unreviewed, added a justified `ADVISORY_READERS` category rather than silencing the check), full suite green across the whole daily_review/shadow/jev/param_council/llm_gate/model_layer family, branch `daily-review-expand-2026-11-09`. **NOT merged/pushed/restarted** — held for tonight's post-close pass as instructed. `signal_desk` deliberately out of scope (no existing fire-log reader). |
| R1 | Research: TSLA/trade data storage completeness | 🟢 Done — `docs/audit/research/data-storage-completeness-2026-11-09.md`. Biggest find: a real, confirmed-live bug, not just a gap — see `bing_news` row below. Also: `flow_interval`/GEX-by-strike have 0 historical rows (no writer existed before last night's `MarketDetailLog`); `signal_desk`/`long_term` have zero structured raw-feature capture (not just thin — confirmed by grep); no stored per-strategy rollup anywhere (always recomputed); no FK chain from decision -> prediction -> fill -> postmortem, matched by convention across 4 tables instead. One thing confirmed already done well: entry/exit Greeks + IV in the postmortem are real and honestly refused when unreadable, never guessed. |
| R2 | Research: LLM council/daily-review feedback loop | 🟢 Done — `docs/audit/research/llm-council-feedback-loop-2026-11-09.md`. Results ARE stored (3 of 4 boards retain 90d/500/300 entries) but nothing reads a board's own past verdict back in — every day starts cold. Model boundary confirmed intact: the council's verdict has zero effect on `shadow_auto_promotion` today. Surprise: Jev's main board keeps only 1 day / 48 entries by design — needs your explicit call if "track improvement" should cover it too. 5 ranked recommendations, none loosening any existing rule. |
| B2 | Trace + fix the `opening_drive` shadow-recording silence and `long_term`'s missing Greeks (the TOP PRIORITY item below) | 🟢 Complete and independently verified — commit `77fe2689`, branch `worktree-agent-a7c1dfdd81b3c5d10`. **NOT merged/pushed/restarted** — ready for the 16:05 ET post-close pass. Full writeup in the row below. |
| B3 | Manual close (operator asked for a dashboard "Sell" button + post-sale bookkeeping). **Conflicts with CLAUDE.md §7** (dashboard read-only, enforced by `tests/test_no_control_exists_anywhere_on_the_page.py`) — flagged before building; operator chose: no button, a CLI script (`python -m tbot.ops.manual_close`, config_sync-style) writes a request row, the live engine's own normal exit pipeline (same `ExitDecision`/`OrderIntent`/`exit_limit` path every other exit uses, new `ExitReason.OPERATOR_MANUAL`) picks it up and closes the position for real — no second order-submission path. Separately, bookkeeping: every closed position (not just manual ones) keeps recording bid/ask/mark for a bounded window after close, read-only on the existing trade-detail fetch, so you can see whether the sale was well-timed. 🟠 Building now (background, isolated worktree) — **money-path change, flagged for extra scrutiny before merge**, not part of the already-scheduled 16:05 cron's original scope (it predates this request) — I'll review and queue it myself once it reports back. |

## Needs your attention right now

| Item | Status |
|---|---|
| OCC-redaction check against existing code | 🟢 Checked and closed — `jev_trade_view.py` explicitly never puts `occ_symbol`/strike/spot in model-facing text (only as an internal board key); `daily_review*.py`/`param_council_inputs.py` have zero `occ_symbol` references at all. The existing code was already safe by construction, not by luck; `redact()`'s gap only mattered for B1's brand-new data paths, which it already fixed. |
| `bing_news` dedup bug | 🟢 Fixed and verified (commit `3b9ae45e`, branch `worktree-agent-afe52d65d4c60f727`, NOT merged/pushed). Real cause differed from the original guess: a Sept-24 fix (`_stable_link_id`) already existed and still works fine — `bing_news` started emitting a `<guid>` element that just restates the same volatile wrapped link, and `parse_rss`'s old `<guid>`-first priority let it win before the stable-unwrap ever ran, silently reopening the old defect. Confirmed live: 19,005 rows since the Sept 24 fix collapsed to 1,047 distinct titles (18.2x). Checked every other source's rows-per-title ratio — only `bing_news` was affected. Did NOT touch the ~84k existing duplicate rows on disk — forward-fix only, that deletion is your call. |
| `webull_chain` flapping at the open (24-89% coverage, below its 90% floor) | 🟠 Unresolved — documented one-line rollback ready (set `SNAPSHOT_REQUESTS_PER_60S`/`LISTING_REQUESTS_PER_60S` back to 48 in `src/tbot/data/webull_chain.py`, restart); asked twice, no answer yet |
| 21 of 146 research-brief files confirmed safe to delete (~564 KB) | 🔴 Your decision — nothing deleted; list in `docs/audit/research/cleanup-triage-2026-11-08.md` |
| Phase 4 — paper-trading promotion pop-up for `long_term` | 🔴 Designed, not started — waits on real `long_term` sandbox results |
| **TOP PRIORITY** — `long_term` missing Greeks, `opening_drive` recording zero `shadow_decision_features` rows | 🟢 Found, fixed, independently re-verified — **real cause was not the "long_term crowds the top-5" hypothesis**: `_opening_drive_intents` computes `earned_confidence` and does `return []` *before* `select_contract` ever runs whenever confidence is below the acting threshold — no `OrderIntent` is ever built, so `record_forward_cycle` has nothing to see. Live evidence: confidence was below threshold every cycle today (e.g. 0.19 vs 0.33), for 11 straight days, while the chart-gate line proves the drive was still being evaluated the whole time. Fix stages a record-only `ConfidenceRefusalBatch` right after the `return []` (never before, never affecting it) — mirrors the existing `LEARN-RICH-SHADOW` pattern, capped at 100 rows/day. One-line fix for `long_term`: it never built a `"greeks"` dict in its own `OrderIntent` meta, unlike every other proposer; added the same `vega_known`/`iv_known`-guarded shape. **`macd_rsi`'s own near-silence (1 row ever) is a separate, likely-benign cause — returns `[]` on line 1 when no crossover fired at all, i.e. "nothing to evaluate," not "refused." Not fixed, flagged for whoever's tracking that.** I independently re-ran the 7 touched/new test files myself in the worktree (confirmed `tbot.__file__` actually resolved to the worktree's own `src`, not the main checkout — the colon-in-path PYTHONPATH trap this repo has hit before): 144 passed, 0 failed. `ruff check` clean on every touched file. Commit `77fe2689`, branch `worktree-agent-a7c1dfdd81b3c5d10`, **not merged/pushed/restarted** — ready for the 16:05 ET post-close pass. Live effect (whether `shadow_prediction` actually starts filling again) is unverified until it's merged and the bot restarts. |
| ~6 leftover git worktrees holding superseded draft copies of merged work | 🟠 Confirmed superseded, pruning queued for the scheduled 16:05 ET post-close pass |
| `market_detail_log` (GEX/flow/chain, written every cycle) has no reader | 🔴 Honest write-only state, not a bug — needs a consumer whenever that's wanted |
| `globe_newswire` dead (403, circuit open) | 🔴 Looks like a host-side block, not transient — needs a look, non-critical |

## This session's builds — all 🟢 done, full account in the detail file

| # | Item |
|---|---|
| 0-6 | Tonight's 6-group push (8 Nov): opening-drive measured-target fn, the shared parameter-candidate framework + all 4 strategy handlers, the AI council backend, the LLM Council + Data dashboard tabs |
| RF-1/RF-2/S4/Jev-ADV/Council-Q | Backlog push #2 (8-9 Nov): raw-feature tracing into `strategy_space`, `strategy_space`'s own shadow-record gap, the VRP shadow arm, Jev's per-trade advisory, council's 5-question debate |
| 1-8 | Backlog push #3 (9 Nov, operator's 8-item list): shadow auto-promotion at a 5-trade floor (`long_term` excluded 3 ways), daily end-of-day council review, day-to-day data retention, per-trade advisory panel sizing, the research write-up |
| — | Council's 3 real paid models (deepseek/glm/minimax) replacing the free catalogue as primary |
| — | Push → `origin/base_tsla` (`7c7b32c8`), restart (06:36 ET), full live-verification of every new endpoint and panel |

## Approved plan — AI-reviewed, self-testing parameter tuning

| Phase | Item | Status |
|---|---|---|
| 0 | Real measured-target method, `opening_drive` | 🟢 Done |
| 1 | AI council | 🟢 Done |
| 2 | Safe testing, all 4 strategies | 🟢 Done |
| 3 | Shadow auto-promotes itself | 🟢 Done — floor is 5 trades (operator's own 9 Nov choice) |
| 4 | Paper-trading promotion pop-up | 🔴 Designed, not started — waits on Phase 2's real `long_term` results |

## Deferred — paused by the operator's own decision, not queued

- 🔴 Paper → real/production Webull account promotion — explicitly next week's conversation.
- 🔴 Full codebase restructure/modularization — never actually requested.
- 🔴 Whether TSLA-only is worth revisiting (S5) — needs the operator's own decision, not code.

## Everything else, shipped and verified earlier

🟢 Raw-feature capture · 🟢 Per-trade parameter readout · 🟢 Per-strategy
"Changes" column · 🟢 TRADE-LEARNING-LOOP Phase 3 nightly caller · 🟢
Audit-driven fixes A1-A6 + S2/S3 · 🟢 Strategy Space (18 signals, its own
page) · 🟢 Tier-promotion gate · 🟢 Per-strategy boxes (potential/open/
closed/all, win/loss trend) · 🟢 Strategy Lab 27-book roster + all-trades
list · 🟢 Shadow P&L panel · 🟢 Cloudflare tunnel · 🟢 Full-system audit

Full detail for every item above:
[`docs/SESSION-STATUS-2026-11-06-DETAIL.md`](SESSION-STATUS-2026-11-06-DETAIL.md).
