# Status — 6-8 Nov 2026

🟢 Done · 🟠 Running now · 🔴 Not started/not done

**Updated 2026-11-09 00:50 ET.** One line per item, status only. The full
write-up for every 🟢 row below — what it was, why it was built that way, the
exact commits — lives in
[`docs/SESSION-STATUS-2026-11-06-DETAIL.md`](SESSION-STATUS-2026-11-06-DETAIL.md),
never pruned. This file is safe to leave open; it updates whenever asked and
nothing else writes to it.

## Tonight's 6-group push

| # | Item | Status |
|---|---|---|
| 0 | Opening-drive measured-target fn | 🟢 Merged, clean full suite, pushed |
| 1 | Shared candidate framework + `opening_drive` handler | 🟢 Merged, clean full suite, pushed |
| 2 | `macd_rsi` candidate handler | 🟢 Merged, clean full suite, pushed |
| 3 | `strategy_space` candidate handler | 🟢 Merged, clean full suite, pushed |
| 4 | `long_term` candidate handler | 🟢 Merged, clean full suite, pushed (exit-side live-cycle wiring is a stated, documented gap) |
| 5 | AI council backend (LLM sidecar extension) | 🟢 Merged, clean full suite, pushed (model ids not yet filled in) |
| 6 | "LLM Council" tab + Data tab | 🟢 Merged, clean full suite, pushed |

## Right now — backlog push #2, live (started 8 Nov ~20:00 ET)

**One infra problem found and worked around tonight:** several new agent
worktrees got silently rooted on a commit from 19 Oct (3 weeks, ~175
commits stale) instead of the real current code — not a mistake by any
agent, an environment one. Caught it, and every relaunch since fast-
forwards itself onto the real tip before doing anything. RF-1 and RF-2's
agents each burned one extra cycle on this before landing clean;
everything below reflects the real, current result.

**Batch 1 (credential-fix + RF-3 + UI-8): 🟢 merged.** Committed as 4
commits (`551ef94c`, `53bba351`, `2ff6a7af`, `0780205b`), pushed to
`origin/base_tsla`. Bot confirmed flat (0 open trades, the one held
contract is `long_term`'s own multi-week hold, not a flatten failure),
restarted 23:38 ET, live-verified: `/api/parameter_proposals` responds
with real per-strategy demotion verdicts, `/api/market`'s new `chain`
field is populated (16 rows, 3 DTE). LLM sidecar started 23:40 ET, holds
its lock, reached `IDLE`/"no session today" — which requires the
credential check to have already passed, since the gate checks the key
before it checks for a session — so the fallback resolved correctly.
Full validation of the council actually firing waits for tomorrow's
market open; there's no session to review tonight.

**Batch 2 (RF-1 + RF-2 + S4): applied, suite running.** All three
reviewed individually, then dry-run merged together in a disposable
scratch worktree first — found and resolved one real conflict (RF-2 and
S4 both add an import line next to the same `strategy_space.live` import,
close enough that git's context matching couldn't reconcile them
automatically; fixed by hand, confirmed with a full targeted regression
in the scratch copy before touching the real tree). Now applied to the
main tree for real, ruff clean, import clean, full suite running.

| # | Item | Status |
|---|---|---|
| RF-1 | Trace raw features into `shadow_decision_features` | 🟢 Applied — `macd_rsi` was already fully wired (verified before building, no wasted work); built `strategy_space`'s own gap (`ss_strength`/`ss_bound`/`ss_mean`/`ss_sd`/`ss_n`/`ss_score`) |
| RF-2 | `strategy_space` never wrote into the shared shadow record | 🟢 Applied — `record_resolved_shadow_prediction`, `resolved=1` baked into the SQL literal so it's never observable mid-grade; 10 tests against a real `ShadowBook`. `/api/strategy_boxes` already reads this signal tag — a currently-empty dashboard section goes live once this merges |
| S4 | Standing shadow arm for volatility-selling | 🟢 Applied — the VRP study CLAUDE.md cites was searched for and genuinely isn't in this repo; built a labeled reconstruction, not a fake replica. AST-proven isolated both directions |
| Jev-ADV | Jev gives an advisory opinion on a trade candidate, logged, never gating | 🟢 Applied — read-only door into `shadow_prediction` (point-in-time gated on `cycle_at`), two closed questions reusing existing vocabulary (no new one), redaction verified by field inspection not docstring trust, runs only in the sidecar's own process/pass so it is structurally incapable of touching the main engine. Given the closest look of anything tonight; folded into batch 2's suite |
| Council-Q | Extend the daily council from 1 debate question to 5 | 🟠 Building — 3rd attempt after two worktree-infra failures, deep into its own verification pass |

**Suite #4 found 2 real regressions** (plus the known trend-strength
flake): `tests/test_jev_trade_advisory_wiring.py`'s own restart test
imported `ENV_FILENAME` from `tbot.llm.shadow` — removed by the
credential-fix commit earlier tonight, before Jev-ADV's agent even
started; it mirrored an old test pattern without checking the current
signature. Fixed: updated to the real 2-tuple `load_key(environ=...)`
signature. Separately, S4's own `leg_to_dict`/`load_structures` tripped
the dead-code guard — both genuinely unwired yet, honestly documented in
their own docstrings as "a future reader, not built yet" (the same
pattern `load_sizing_overlay` already set tonight). Fixed: added to
`scripts/dead_symbols_baseline.txt` with a "pending S4" tag, not forced
into a fake caller. Both confirmed fixed in isolation; suite #5 running
now with both fixes in.

Next: suite #5 clears → commit+push+restart → Council-Q merges last once
it lands.

## Backlog push #3 — 8 items confirmed by the operator, 9 Nov ~00:50 ET

Full detail and the operator's own words for each: `docs/TEJAS-REVIEW.md`.
One blocking question (how low the shadow-auto-promotion floor should go)
was asked and answered before any code was written: **5 trades**, his own
confirmed choice, not a guess.

| # | Item | Status |
|---|---|---|
| 1 | Tweak values tonight from prior trades | 🔴 Answered, not buildable — checked the real numbers, every strategy's own real function returns nothing to promote tonight (zero usable wins, not a floor problem) |
| 2 | Phase 3, shadow auto-promotion, end-of-day, 5-trade floor | 🟠 Building — the only thing in this system allowed to write a setting with no human approval; long_term structurally excluded, logged loudly, one-row rollback, dated CLAUDE.md entry required |
| 3 | Daily, end-of-day, per-strategy council review (why it traded or didn't, vs GEX/funnel data), token tracking | 🟢 Reviewed, approved, one real fix made — the funnel question now also fires at 2 trades, not just 0-1 (your own "one or two trades" example named 2 explicitly; the agent's first cut stopped at 1). 86/86 new tests, honest about a self-inflicted fork mishap it caught and fixed itself. Queued to apply |
| 4 | Store day-to-day data (trades/params already in UI — confirming what's real; GEX etc every ~30s going forward) | 🟠 Building — Part 1 confirms what already exists before Part 2 adds the new recorder |
| 5 | Paper = pop-up + reasoning, shadow = automatic, keep reviewing below the floor, just don't auto-act below it | 🟢 Confirmed, already the design — no new build |
| 6 | Per-trade advisory panel size | 🟢 Reviewed, approved — 4 free models (within the "3 or 4" range), majority-vote aggregation verified by hand, a real `Conviction.NONE` parsing bug self-caught before it shipped. Queued to apply after the single-opinion version commits |
| 7 | Two more debate angles: why so few/no trades, how to enhance | 🟢 Done — folded into item 3's daily review above, not a separate build |
| 8 | Research write-up of tonight's whole conversation, due tomorrow morning | 🟠 Starting now |

**Also built tonight, not in the original 8**: the council's 3 real paid
models (deepseek-v4.1-flash-1017, glm-5.3-flash, minimax-m3.1-flash),
replacing the free catalogue as primary after tonight's 0/8 free-model
finding. Reviewed in full — respects the existing locked test that
`gate.settle()` must stay a no-op for council tickets (books real cost on
its own separate ledger instead), real spend ceiling computed from real
pricing ($0.02/day, $0.50/month, ~4x headroom over worst case), JSON mode
enabled on evidence from tonight's own validation runs. Queued to apply.

Also done tonight, not part of the 8 but directly asked for: **real
(non-mocked) validation** of the Jev per-trade advisory feature — a
synthetic candidate, a real network call, a real pinned-model answer
(`verdict: unclear 0.24`, `conviction: medium 0.79`), written to a real
board, on temp files that touched nothing live. Council validation with a
real free model is next, same method.

## Approved plan — AI-reviewed, self-testing parameter tuning

| Phase | Item | Status |
|---|---|---|
| 0 | Real measured-target method, `opening_drive` | 🟢 Done (= task #0 above) |
| 1 | AI council | 🟢 Done (= task #5 above) |
| 2 | Safe testing, all 4 strategies | 🟢 Done (= tasks #1-4 above) |
| 3 | Shadow auto-promotes itself | 🟠 Building now — floor is **5 trades** (operator's own 9 Nov choice, down from the original 20), see backlog push #3 above |
| 4 | Paper-trading promotion pop-up | 🔴 Designed, not started — waits on Phase 2's real `long_term` results |

## Backlog

| # | Item | Status |
|---|---|---|
| UI-8 | Full options-chain detail / graphs beyond the Data tab's GEX + flow table | 🟢 Reviewed, see above — queued to commit |
| UI-9 | LLM sidecar actually running live | 🟠 Credential fix in suite #1, see above — close |
| UI-10 | Standing shadow research loop (model proposes book variants) | 🔴 Blocked on UI-9 |
| UI-11 | Scenario-aware learning for the strategy space | 🔴 Research question, lowest priority |
| S4 | Standing shadow arm for volatility-selling | 🟢 Reviewed, see above — queued for suite #2 |
| S5 | Whether TSLA-only is worth revisiting | 🔴 Needs the operator's answer, not a build |
| RF-1 | Trace `signal_desk`'s 5 generators to their raw numbers | 🟢 Reviewed, see above — queued for suite #2 |
| RF-2 | `strategy_space`'s separate-record gap (never writes `shadow_prediction`) | 🔴 Investigated, not built, see above — needs a fresh dispatch |
| RF-3 | Register the other 8 `register_measured_target` keys | 🟢 Reviewed, see above — queued to commit |
| Council-Q | Council's 1 question → 5 debate angles | 🟠 Building, see above |
| Items 1-8 | Backlog push #3, see table above | 🟠 Building, see above |

## Deferred — paused by the operator's own decision, not queued

- 🔴 Paper → real/production Webull account promotion — explicitly next week's conversation.
- 🔴 Full codebase restructure/modularization — never actually requested.
- 🔴 S5 above — needs the operator's own decision, not code.

## Everything else, shipped and verified

🟢 Raw-feature capture (queue #1) · 🟢 Per-trade parameter readout (queue #2)
· 🟢 Per-strategy "Changes" column (queue #3) · 🟢 TRADE-LEARNING-LOOP Phase 3
nightly caller (queue #4) · 🟢 Audit-driven fixes A1-A6 + S2/S3 ·
🟢 Strategy Space (18 signals, its own page) · 🟢 Tier-promotion gate ·
🟢 Per-strategy boxes (potential/open/closed/all, win/loss trend) ·
🟢 Strategy Lab 27-book roster + all-trades list · 🟢 Shadow P&L panel ·
🟢 Cloudflare tunnel · 🟢 Full-system audit (`docs/AUDIT-2026-11-07-full-system-review.md`)

Full detail for every item above:
[`docs/SESSION-STATUS-2026-11-06-DETAIL.md`](SESSION-STATUS-2026-11-06-DETAIL.md).
