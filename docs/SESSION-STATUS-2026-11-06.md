# Status — 6-9 Nov 2026

🟢 Done · 🟠 Running now · 🔴 Not started/not done

**Updated 2026-11-09 04:30 ET.** One line per item, status only. The full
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
| 2 | Phase 3, shadow auto-promotion, end-of-day, 5-trade floor | 🟢 Pushed to `origin/base_tsla`, restarted, live-verified — long_term structurally excluded 3 independent ways (AST import-closure + a runtime assertion proven to fire + the literal-string allowlist), writes through the exact human `config_sync --set` path, logged loudly (log.warning + permanent dashboard row), one-row rollback, dated CLAUDE.md entry in place. `/api/shadow_auto_promotions` responds `{"available":true,"promotions":[]}` on the restarted process — correctly empty, nothing has cleared 5 trades yet |
| 3 | Daily, end-of-day, per-strategy council review (why it traded or didn't, vs GEX/funnel data), token tracking | 🟢 Merged to `batch3-work` — found and fixed one real bug during verification: the new `/api/daily_review` poll had no fixture entry in `tests/ui7_routes.py`, so it 404'd on every real-browser page load and failed the entire UI-7/UI-3/UI-4 browser suite (not a product bug, a test-fixture gap) |
| 4 | Store day-to-day data (trades/params already in UI — confirming what's real; GEX etc every ~30s going forward) | 🟢 Merged to `batch3-work` — `MarketDetailLog` records GEX-by-strike/flow-top/near-the-money-chain once per cycle from the snapshot `/api/market` already has, no second fetch, no reader yet (honest write-only state, same precedent as RAW-FEATURE-CAPTURE) |
| 5 | Paper = pop-up + reasoning, shadow = automatic, keep reviewing below the floor, just don't auto-act below it | 🟢 Confirmed, already the design — no new build |
| 6 | Per-trade advisory panel size | 🟢 Merged to `batch3-work` — 4 free models, majority-vote aggregation |
| 7 | Two more debate angles: why so few/no trades, how to enhance | 🟢 Done — folded into item 3's daily review above, not a separate build |
| 8 | Research write-up of tonight's whole conversation, due tomorrow morning | 🟠 Writing now — this file plus `docs/TEJAS-REVIEW.md` |

**Also built tonight, not in the original 8**: the council's 3 real paid
models (deepseek-v4.1-flash-1017, glm-5.3-flash, minimax-m3.1-flash),
replacing the free catalogue as primary after tonight's 0/8 free-model
finding. Reviewed in full — respects the existing locked test that
`gate.settle()` must stay a no-op for council tickets (books real cost on
its own separate ledger instead), real spend ceiling computed from real
pricing ($0.02/day, $0.50/month, ~4x headroom over worst case), JSON mode
enabled on evidence from tonight's own validation runs. 🟢 Merged.

Also done tonight, not part of the 8 but directly asked for: **real
(non-mocked) validation** of the Jev per-trade advisory feature — a
synthetic candidate, a real network call, a real pinned-model answer
(`verdict: unclear 0.24`, `conviction: medium 0.79`), written to a real
board, on temp files that touched nothing live. Council validation with a
real free model is next, same method.

## Merge status, 06:40 ET — pushed, restarted, live-verified

Three independently-built pieces merged onto one local branch
(`batch3-work`, based on the pushed tip `5a8d8f6e`), each verified with its
own targeted tests + ruff before merging the next, conflicts resolved by
hand (all purely additive — two features adding their own line to the
same list, nothing contradictory):

1. Council-Q + council paid panel + Jev-advisory panel + daily review
   (commit `b5fb6c03`).
2. Shadow auto-promotion, Phase 3 (commit `7b97cee0`) — merge conflicts in
   `app.py` (two independent nightly-task hooks), a schema table-count
   assertion (46→47→**48**, both S4's and this one's new table), and a
   fetch-count assertion (both sides had independently computed **51** by
   adding one endpoint each on top of a shared 49-fetch baseline that
   already counted `/api/llm_council`; with all three new endpoints
   present together the real count is **52** — fixed).
3. Durable market-detail recorder (commit `a262e197`) — clean merge, no
   conflicts. One real bug caught before merging: my own `git commit` in
   that worktree ran without `git add -A` first, capturing a stale staged
   version and missing a real on-disk test fix (the test asserted on
   `volume_known=False`, but `compute_flow` *drops* an unknown-volume row
   entirely rather than nulling it, so the test could never pass as
   written — the agent had already found and fixed this on disk; amended
   the commit to capture it).

Two full suite runs on the fully-combined branch both came back clean
except for the one already-known, already-accepted pre-existing flake
(`tests/test_trend_strength_reading.py::test_the_trend_log_line_never_raises_when_the_reading_is_malformed`
— a `caplog` timing flake unrelated to tonight's work, confirmed by
reading `_log_trend_reading` directly, not a regression). One more bug
was found and fixed between the two runs: the new "Daily review rows"
panel had no entry in `scripts/verify_ui.py`'s panel-coverage list, so
the reverse-direction guard test failed (commit `980282ff`).

**Pushed** `batch3-work` → `origin/base_tsla` as a clean fast-forward
(`5a8d8f6e..980282ff`, 7 commits, no reconciliation needed — the remote
tip hadn't moved). **Restarted** the live bot via `launchctl kickstart`
at 06:36 ET (market still closed, pre-open; the one open position,
`TSLA261127C00380000`, is `long_term`'s known multi-week hold, same as
every prior restart tonight — not a flatten blocker). Boot log is clean:
no errors, all dials logged with their source, settings-table overrides
named. **Live-verified** on the restarted process (PID 63660):
- `/api/health` — 28 sources reporting.
- `/api/positions` — 1 open, reconciled correctly against the venue.
- `/api/shadow_auto_promotions` — `{"available":true,"promotions":[]}`.
- `/api/daily_review` — honestly `"not_produced"` (writes once a day,
  after close; nothing has run yet).
- `/api/llm_council` — honestly `"not_produced"` (same reason).
- `/api/parameter_proposals` — responds with real per-strategy sample
  counts (`opening_drive` 24, `macd_rsi` 1, `long_term` 4,
  `strategy_space` 0 — all still below the 30-trade floor).
- Dashboard HTML (`GET /`) — 200, and the new panel ids
  (`pane-llm-council`, `llm-rows`, `dr-rows`) are present in the served
  page.
- `market_detail_log`'s JSONL file has not appeared yet under
  `~/.trading-bot/market_detail/` — checked its own `record()` contract
  directly: it declines to write when `snap is None`, and pre-open with
  `webull_chain` cold (0 rows this cycle, confirmed in the boot log) that
  is exactly the documented no-op, not a bug. It should start writing
  once the chain has real rows after 09:30 ET.

**Not part of tonight's build — found during cleanup, needs your decision,
nothing deleted:** a triage of all 146 `docs/audit/research/*.md` files
found 21 (~564 KB) safe to delete (mostly 13-Oct blind-audit/postmortem
notes whose conclusions already live in CLAUDE.md), 125 to keep (many
cited by name as permanent evidence in `LEDGER-what-has-been-tried.md`/
`docs/BACKLOG.md`), and 5 unclear. Full list:
`docs/audit/research/cleanup-triage-2026-11-08.md`.

## Approved plan — AI-reviewed, self-testing parameter tuning

| Phase | Item | Status |
|---|---|---|
| 0 | Real measured-target method, `opening_drive` | 🟢 Done (= task #0 above) |
| 1 | AI council | 🟢 Done (= task #5 above) |
| 2 | Safe testing, all 4 strategies | 🟢 Done (= tasks #1-4 above) |
| 3 | Shadow auto-promotes itself | 🟢 Merged to `batch3-work` — floor is **5 trades** (operator's own 9 Nov choice, down from the original 20), see backlog push #3 above |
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
