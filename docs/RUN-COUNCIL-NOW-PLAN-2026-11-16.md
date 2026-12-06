# On-demand "Run Council Now" — full-context, cross-process trigger

Status: **IN PROGRESS.** Started 2026-11-15 22:53 ET. This file is the live
tracking doc per CLAUDE.md's own "Working practice" convention (a categorized
task/status/ETA table, pinged every 5 minutes while work is in progress).
Updated as each task actually completes — ETAs are cumulative absolute times
from the start, re-adjusted if real progress runs ahead or behind.

## Tracking box

| # | Task | Part | Status | ETA |
|---|---|---|---|---|
| 1 | Failing test: changed value appends to history table | A | ✅ Done (6 tests written, 5 fail RED for the right reason, 1 existing-behavior test passes) | 23:01 |
| 2 | Failing test: unchanged resubmission doesn't duplicate | A | ✅ Done (same file, task 1) | 23:06 |
| 3 | `schema.sql`: `strategy_parameter_proposal_history` table + migration + version bump | A | ✅ Done (schema v19→v20, `_migrate_v20`, migration tests GREEN) | 23:16 |
| 4 | Implement `record_proposal`'s history-append logic | A | ✅ Done | 23:26 |
| 5 | Implement `proposal_history_for` reader | A | ✅ Done | 23:34 |
| 6 | Targeted tests + `ruff check` (Part A) | A | ✅ Done (full `test_parameter_tuner.py` suite + new files, all green; ruff clean) | 23:42 |
| 7 | Failing tests: `run_now_request` storage module | B | ✅ Done (10 tests, RED: ModuleNotFoundError, correct) | 23:52 |
| 8 | `schema.sql`: `run_now_request` table + migration + version bump | B | ✅ Done (schema v20→v21, `_migrate_v21`) | 00:00 |
| 9 | Implement `src/tbot/storage/run_now_request.py` | B | ✅ Done (9 tests GREEN, ruff clean) | 00:10 |
| 10 | Failing test: `POST /api/run_now_request` endpoint | B | ✅ Done (8 tests, RED: 404, correct) | 00:18 |
| 11 | Implement the web route + `_resolve_run_now_request` | B | ✅ Done (8/8 GREEN, ruff clean, sibling endpoint suites unaffected) | 00:30 |
| 12 | Failing test: `parameter_tuner.maybe_run_nightly` bypass | B | ✅ Done (8 tests, self-caught a cursor-reset bug before it shipped — see note below) | 00:38 |
| 13 | Implement the tuner's bypass | B | ✅ Done (8/8 GREEN, full `test_parameter_tuner*`/`test_drive_earn_back*`/`test_shadow_auto_promotion` suites unaffected, ruff clean) | 00:48 |
| 14 | Failing test: `shadow_auto_promotion.maybe_run_nightly` bypass | B | ✅ Done (8 tests; also fixed the stale "opening_drive, macd_rsi" docstring found in review — confirmed live, 3-member set includes signal_desk) | 00:56 |
| 15 | Implement shadow-auto-promotion's bypass | B | ✅ Done (8/8 GREEN, long_term-exclusion AST test + full sibling suite unaffected, ruff clean) | 01:06 |
| 16 | Failing test: council bypass + race-condition wait-for-tuner | B | ✅ Done (also wrote `RunNowDoor`'s own 6 tests; caught and fixed a flawed first test design for the race condition — see note) | 01:18 |
| 17 | Implement `Shadow._ask_council`'s bypass + `RunNowDoor` | B | ✅ Done (CouncilOutcome schema 2→3, old files read as never-consumed; 6+6 GREEN, sibling council/daily-review gate suites + whole-package import-boundary test unaffected, ruff clean) | 01:33 |
| 18 | AST import-closure tests (Part B) | B | ✅ Done (5 tests, mirroring the parameter_tuner/shadow_auto_promotion pattern exactly; passed immediately — confirms the implementation already respected the boundary) | 01:43 |
| 19 | CLAUDE.md: RUN-NOW-TRIGGER entry | B | ✅ Done. Also caught and fixed a real implementation gap while writing it: `run_now_trigger_enabled` had been referenced throughout but never actually had a config default or a prod-profile pin — added both (`RUN_NOW_TRIGGER_PINNED`/`ROLLBACK`, wired into `enforce_profile` and `standing_rollback_rows`), with 3 new tests, before the entry could honestly claim it was "paper only, and enforced." | 01:58 |
| 20 | Targeted tests + `ruff check` (Part B) | B | ✅ Done. Broad sweep (`-k "config or enforce_profile or boot_line"`, ~hundreds of tests across the whole config surface) green, exit 0. | 02:08 |
| 21 | Confirm `signal_desk`'s own prediction-table name | C | ✅ Done — `prediction_table_for("signal_desk")` resolves to the SAME shared `shadow_prediction` table opening_drive/macd_rsi already use (filtered by `signal` column), confirmed to carry delta/gamma/theta/vega/iv. No special-casing needed. | 02:16 |
| 22 | Failing test: extended `ReviewInputsDoor` "last N trades" method | C | ✅ Done — **plan correction found here**: `trade_postmortem` carries REAL rows for all 4 live strategies (opening_drive/macd_rsi/signal_desk fire real paper trades too, not just long_term); `shadow_prediction` is for COUNTERFACTUAL evaluations only (when a strategy didn't actually trade), not real trade history. The planned "long_term via postmortem, shadow strategies via shadow_prediction" split was wrong — one uniform method covers all 4. | 02:26 |
| 23 | Implement the extended method | C | ✅ Done — `ReviewInputsDoor.recent_closed_trades(strategy, limit=8)`, refactored out of `closed_trades`'s existing row-building logic (same Greek columns, same entry-feature join), 5 new tests + 32 existing `test_daily_review_inputs.py` tests all GREEN, ruff clean. | 02:41 |
| 24 | Failing test: TSLA day-performance summary function | C | ✅ Done (4 tests) | 02:49 |
| 25 | Implement the TSLA day-performance function | C | ✅ Done — `ReviewInputsDoor.price_action`, mirrors `gex_series`'s exact algorithm on `chain_summary.spot`. 37/37 GREEN (daily_review_inputs full suite), ruff clean. | 03:01 |
| 26 | Failing test: `build_prompt`'s new full-context parameters | C | ✅ Done (9 tests: `decompose_occ`, `format_trade_line`, `strategy_trade_summary`, full embedding) | 03:11 |
| 27 | Implement `build_prompt` changes | C | ✅ Done. Also corrected the module's own docstring, which still claimed "never a dollar amount... never a contract" — now stale. 66/66 across the whole `param_council` suite incl. the output-schema safety test, ruff clean. `MAX_PROMPT_CHARS` raise deferred to task 34 (measure first). | 03:23 |
| 28 | Failing test: run-now click always gets a fresh review (dedup fix) | C | ✅ Done. Caught my own test bug mid-stream (wrong board filename) before blaming the implementation. | 03:31 |
| 29 | Implement the dedup-bypass fix | C | ✅ Done — `_run_council(..., force_fresh=run_now_pending)`. Also fixed 11 pre-existing sibling-file stub lambdas that needed the new kwarg (mechanical, not logic). 18/18 GREEN, ruff clean. | 03:39 |
| 30 | Failing test: `leaks_account_state` backstop on the council's send path | C | ✅ Done — also wired the FULL data assembly along the way (new `ProposalHistoryDoor`, `_council_full_context`: real trades for all 4 strategies + TSLA price action + redacted trend, into `build_prompt`). Confirmed the backstop's trigger is real (an OCC-shaped string), not theoretical. | 03:47 |
| 31 | Implement the backstop | C | ✅ Done. Full regression: 68/68 across every council/sidecar test file touched, plus the whole-package import-boundary test, all green, ruff clean. | 03:53 |
| 32 | Raise `council_paid_spend.py`'s cost ceiling + test | C | ✅ Done — $0.02→$0.10/day, $0.50→$2.50/month, matching `daily_review_paid_spend`'s tier exactly. Found and fixed 2 more pre-existing tests that broke at the new ceiling (one collided with an unrelated 100-calls-per-model cap; fixed by sizing test calls realistically rather than masking it). Also fixed a stale "300 completion tokens" claim in the cost-math docstring — real constant is 900. 10/10 + 38/38 broader sweep green, ruff clean. | 04:01 |
| 33 | CLAUDE.md: full-context override entry (with "Not claimed" line) | C | ✅ Done | 04:16 |
| 34 | Measure the real built prompt's size; adjust cap/ceiling if needed | C | ✅ Done early (combined with task 27/32) — measured 4207 unclipped chars / ~1982 tokens at true worst case; found and fixed a real truncation bug this exposed (the old 3600-char cap would have cut into the fixed JSON-schema instructions); raised `MAX_PROMPT_CHARS` to 5000 with real margin. | 04:26 |
| 35 | Targeted tests + `ruff check` (Part C) | C | ✅ Done — 94/94 across every Part C file + the whole-package import-boundary test, ruff clean across the board. **Part C fully complete.** | 04:36 |
| 36 | Failing test: widen `test_no_control_exists_anywhere_on_the_page.py` (4th button) | D | ✅ Done. Comprehensive widening: button/fetch counts 3→4, method cap 2→3, the lcActClick-scoped check, 2 renamed "4th→5th" mutation tests, 2 new parity tests. 27/27 green. | 04:46 |
| 37 | Implement the "Run Council Now" button + `lcActClick` branch | D | ✅ Done. Caught and fixed my own bug mid-build: a line-wrapped JS string broke the pinned markup's contiguous-substring match — fixed before it ever reached a test run as a mystery failure. | 04:56 |
| 38 | Fix the section's now-inaccurate "read-only" static copy | D | ✅ Done — also fixed `renderLlmCouncil`'s own JS note text ("recommends and applies nothing"), which the same change made inaccurate and which I would have missed if I'd only looked at the static HTML. | 05:01 |
| 39 | CLAUDE.md: section-7 entry for button #4 | D | ✅ Done — explicitly contrasted with the still-open gap for the first 3 buttons (not fixed here, flagged in the Monday checklist, left for the operator). | 05:11 |
| 40 | Targeted tests + `ruff check` (Part D) | D | ✅ Done. Found and fixed 2 more pre-existing test files with their OWN independent "pinned write routes" allowlists that needed the new route added (`test_protection_panel.py`'s mutating-route scan, plus 7 MORE test files across the whole suite with duplicated copies of the same allowlist pattern — `test_capital_command.py`, `test_capital_ui.py`, `test_end_to_end.py`, `test_float_and_reserve.py`, `test_held_watch_dashboard.py`, `test_losing_streak.py`, `test_web.py`). 13 files, 100+ tests, all green, ruff clean across the board. **Part D fully complete.** | 05:19 |
| 41 | Full suite run | Final | 🔄 In progress (task bey501d1p; an earlier launch was accidentally killed by my own over-broad `pkill`, caught and re-launched clean) | 05:29 |
| 42 | Manual live verification, outside market hours | Final | ⬜ Not started | 05:44 |
| 43 | Commit | Final | ⬜ Not started | 05:49 |

**Note on task 42's ETA**: it depends on the sidecar/main-bot's own real
cycle timing (30-90s polls), not just typing speed — the 05:44 estimate
assumes those cycles behave as documented; it'll be re-timed honestly against
what's actually observed, not forced to match the estimate.

## Context

The operator wants a button on the dashboard, near the LLM Council tab, that
runs the parameter-tuning pipeline (propose → council debate → apply) **on
demand** instead of waiting for its once-a-trading-day cadence. For shadow
strategies the result should auto-apply, exactly like the existing nightly
mechanism. For `long_term` (paper trading) it stays a manual Apply/Reject
decision, reusing the existing Feature 7 UI pattern.

**The shadow-strategy set, corrected.** `SHADOW_STRATEGIES`
(`src/tbot/shadow_learning/learning/shadow_auto_promotion.py:185`) is
`frozenset(tier_promotion.TUNABLE_KEYS) - {"long_term"}`, and
`tier_promotion.TUNABLE_KEYS` (`src/tbot/learning/tier_promotion.py:106-113`)
currently has 4 strategies — **the set is `{opening_drive, macd_rsi,
signal_desk}`** once `long_term` is excluded, confirmed independently by
`strategy_window_counts`'s own docstring (`src/tbot/storage/roundtrips.py:936-937`).
`strategy_space`, which CLAUDE.md's own (now-stale) SHADOW-AUTO-PROMOTE text
still names, was removed outright (`ac1b49af`). **`signal_desk` is in scope
everywhere "shadow strategies" appears below** — the auto-apply bypass, the
full-context trade formatter, and the CLAUDE.md entries all cover 3 shadow
strategies, not 2.

**Everything else that shaped this plan, in order:**

1. **Cross-process challenge.** The council debate runs in the sidecar
   process (`src/tbot/llm/shadow.py`); the proposal pass and shadow
   auto-promotion run in the main bot process (`src/tbot/app.py`).
   `src/tbot/llm/*` may never import
   `tbot.storage`/`tbot.learning`/`tbot.config`/`tbot.web`
   (`tests/test_model_layer_import_boundary.py`) — every door the sidecar has
   into the ledger is read-only by construction.
2. **A real, dated rule conflict, resolved by the operator.** CLAUDE.md's
   SHADOW-AUTO-PROMOTE entry states: *"shadow only, end-of-day cadence (never
   real-time, never per-trade)."* **Operator's decision: override it**,
   scoped to exactly this trigger — the 5-trade floor, the `long_term`
   exclusion, and the paper-only pin all stand; only the timing restriction
   lifts.
3. **A genuine data-loss gap, found and fixed.** `strategy_parameter_proposal`
   is `PRIMARY KEY (strategy, key)` — each pass overwrites the prior row.
   **Operator's decision: keep a full history**, fed back as a trend.
4. **Scope escalation, explicit and confirmed.** Full, real per-strategy
   trade detail (including options Greeks) and the day's real TSLA market
   performance, sent together, every time — an explicit override of
   `build_prompt`'s current redaction contract. **Not a novel override** —
   `daily_review_discussion.py` already carries an identical, dated 9 Nov
   2026 override for a different prompt; this plan reuses its proven
   pattern.
5. **Tool-calling considered and explicitly rejected** (`pinned.py`'s
   allow-list names `tools` as refused by name; `client.py:741-743` already
   flags any `tool_calls` reply as suspicious). Deferred to a conditional
   backlog item (see below).
6. **Cost ceiling resized** to `daily_review_paid_spend.py`'s own existing
   tier (`$0.10`/day, `$2.50`/month) for a prompt of this enriched shape.
7. **Honesty disclaimer, operator-confirmed.** Richer context and on-demand
   cadence make reviews more informed and more frequent, never more accurate
   — the proposed value is still computed by plain code from the same
   noise-disclosed sample floors (5/20/30 trades); for the shadow-apply path
   specifically, the council's verdict isn't even a gate on the decision.

**Verified twice before being written down here**: a full adversarial review
pass against the live code found 13 concrete problems in the first draft
(a missing third shadow strategy, a mis-attributed safety check, a Greeks
source that doesn't carry Greeks, a dedup bug that could make the button
silently do nothing, a real cross-process race condition, a missing leak-check
backstop, and several smaller precision fixes) — all fixed below, not left as
open questions. The two riskiest fixes (the race-condition wait, and the
`leaks_account_state` reuse) were then independently re-confirmed by reading
the live code directly: the sidecar and main bot do share the same `data_dir`
(both resolve it from `tbot.config`'s shared default), and
`leaks_account_state` is already imported into `shadow.py`.

## Plan

### A. Proposal history — never lose a recommendation (TDD)

- New table `strategy_parameter_proposal_history` (`src/tbot/storage/schema.sql`):
  append-only (`AUTOINCREMENT` id), same columns as
  `strategy_parameter_proposal`, no unique constraint on `(strategy, key)`.
- Schema versioning, following this repo's own convention: bump
  `SCHEMA_VERSION` in `src/tbot/storage/db.py` (currently 19) and add a
  dedicated `_migrate_vNN` function (mirroring `_migrate_v19`'s shape for
  `signal_desk_decision_features`). Confirmed NOT the 8-Nov
  `shadow_decision_features` failure mode (that bug was new columns on an
  existing table; a new table via `CREATE TABLE IF NOT EXISTS` is applied
  automatically on every boot) — the version-bump convention is followed
  anyway, since it's this repo's established practice for every schema
  change.
- `parameter_tuner.record_proposal` appends a new history row **only when**
  the computed value/status differs from the most recent existing history
  row for that `(strategy, key)` — mirrors the council's own
  `matches_reviewed_proposal` dedup idiom; an unchanged resubmission is a
  no-op on this table.
- Reader: `proposal_history_for(conn, strategy, key, *, limit=6)` — newest
  first.
- Tests: `tests/test_parameter_proposal_history.py` (changed value appends,
  unchanged resubmission does not duplicate, ordering/`limit`, the live
  `strategy_parameter_proposal` upsert is unaffected), plus the
  schema-migration test this repo's convention requires.

### B. The cross-process "run now" trigger

- New table `run_now_request` (`id, requested_at, reason, source`),
  append-only, no status column, no `AlreadyPending` refusal — a second click
  before the first is consumed is harmless (every downstream pass is already
  idempotent on its own natural key). Same schema-version-bump convention as
  Part A. New module `src/tbot/storage/run_now_request.py`, mirroring
  `tbot/storage/manual_close.py`'s shape.
- New web route `POST /api/run_now_request` → `_resolve_run_now_request`
  (`src/tbot/web/api.py`). Mirrors TWO existing handlers for two different
  reasons: the `active_profile() == PAPER` independent recheck is
  `_resolve_long_term_proposal`'s pattern (`api.py:8252-8258`) —
  `_resolve_manual_close_request` has no such check. The fresh-connection /
  `BEGIN IMMEDIATE`-transaction shape is `_resolve_manual_close_request`'s
  pattern (`api.py:8295-8361`). Never calls a model, never writes a proposal
  or settings row.
- Each of the three gates gets one new bypass condition, alongside (never
  replacing) its existing once-a-day check:
  - `parameter_tuner.maybe_run_nightly` (`src/tbot/learning/parameter_tuner.py`)
  - `shadow_auto_promotion.maybe_run_nightly`
    (`src/tbot/shadow_learning/learning/shadow_auto_promotion.py`)
  - `Shadow._ask_council` (`src/tbot/llm/shadow.py`)

  Each tracks its OWN "last consumed `run_now_request.id`" in its OWN
  already-existing nightly-state JSON file. None of the three ever bypasses
  its sample floor, the "is this a trading day" check, or the `long_term`
  exclusion — only the cadence check is bypassed.
- **Cross-process race, found and fixed.** The sidecar polls every 30-60s
  (`SESSION_INTERVAL_S`/`IDLE_INTERVAL_S`, `shadow.py:252-253`) independently
  of the main bot's own per-cycle timing. **Fix**: `_ask_council`'s bypass
  additionally requires that `parameter_tuner_nightly.json`'s own
  `last_run_now_request_id` has ALREADY reached this same id — read via a
  plain file read of that JSON path (file I/O, not an import — the sidecar
  already knows `data_dir`, confirmed shared with the main bot) — before
  treating the request as ready to review. If the tuner hasn't caught up
  yet, the council defers and checks again next poll. It does not need to
  wait for shadow_auto_promotion too, since that gate only acts on proposals
  the tuner already wrote.
- New sidecar door `src/tbot/llm/run_now_inputs.RunNowDoor` — read-only by
  construction, mirroring `param_council_inputs.ProposalDoor`.
- New CLAUDE.md entry (RUN-NOW-TRIGGER) in section 5: states it supersedes
  only the one "never real-time" line, names the current, correct 3-member
  shadow set, the paper-only pin (`RUN_NOW_TRIGGER_PINNED`), and a one-row
  rollback.
- Tests: `tests/test_run_now_request.py`, `tests/test_run_now_request_endpoint.py`
  (including the off-paper refusal case), `tests/test_run_now_request_cannot_reach_the_live_desk.py`
  (AST), `tests/test_run_now_inputs.py`, one `_run_now_bypass.py` file per
  gate, and `tests/test_council_waits_for_the_tuner_to_consume_the_same_request_first.py`
  (the race-condition fix).

### C. Full-context council prompt — corrected mapping to the real Greeks/trade data

- **`long_term`'s Greeks** come from `trade_postmortem`
  (`delta_in/gamma_in/theta_in/vega_in/iv_in`, `schema.sql:1267-1313`), NOT
  `RoundTrip.as_row()` (verified to have no Greek field at all) — already
  read by `daily_review_inputs.ReviewInputsDoor.closed_trades`
  (`daily_review_inputs.py:759-812`) via the `long_term_trades` view.
- **The 3 shadow strategies'** Greeks live on their own prediction row
  (mirroring `tbot.storage.shadow.PredictionRow`'s shape), read with new,
  locally-duplicated raw SQL (never by importing `PredictionRow`, which is
  under `tbot.storage`). **Confirm `signal_desk`'s own prediction table name
  first** (task #21) — likely mirroring `shadow_prediction`'s shape, added
  alongside its 13 Nov 2026 decision-features work.
- **Extend the existing `daily_review_inputs.ReviewInputsDoor`** — already
  imported and instantiated inside the sidecar (`shadow.py:122`, `:1536`) —
  with a new "last N trades trailing" method (its own `closed_trades` is
  day-scoped). `param_council_inputs.ProposalDoor` stays exactly as it is —
  deliberately narrow, no price/P&L/Greek column, not widened.
- Per-strategy summary line: trade/win/loss count, reusing
  `strategy_window_counts`'s existing `all_time` aggregate.
- What was proposed and why: the live `strategy_parameter_proposal` row plus,
  from Part A, up to the last 5-6 history rows for trend.
- **New TSLA day-performance function**: mirrors `gex_series`'s own
  min/max-over-the-day *algorithm* (`daily_review_inputs.py:727-757`), but
  reads `chain_summary.spot` instead of `gex_levels` (a different table, same
  algorithm) — open/high/low/last/% move vs. prior close. `gex_greeks_summary.py`
  has zero callers today; this plan does not depend on it.
- `param_council.build_prompt` gains new optional parameters. Raises the
  module's EXISTING local `MAX_PROMPT_CHARS = 3600` (`param_council.py:131`)
  — not adding a cap where none existed.
- **No change to the output schema** — `parse_reply`/`aggregate` and
  `tests/test_param_council_cannot_originate_a_value.py` stay untouched.
- **Dedup bug, found and fixed.** `_run_council` (`shadow.py:1312-1319`)
  skips calling any model whenever `matches_reviewed_proposal` finds the
  value unchanged since last reviewed, re-serving the old cached verdict. A
  run-now click for an unchanged key would otherwise silently do nothing.
  **Fix**: a run-now-triggered pass skips this dedup check entirely for that
  one pass, always asking fresh. The ordinary nightly cadence keeps the
  existing dedup protection.
- **Missing `leaks_account_state` backstop, found and fixed.**
  `_run_daily_review` already calls `leaks_account_state(prompt)` before
  sending (`shadow.py:1691-1696`); the council's own send path
  (`_post_council`) only calls `redact(...)`. **Fix**: add the identical
  backstop to `_review_one`/`_council_ask_panel`/`_post_council`.
- New CLAUDE.md entry mirroring `daily_review_discussion`'s 9 Nov 2026 entry:
  what changed, caps carried over, the one redaction nuance kept (OCC symbol
  decomposed, never sent whole), the cost-ceiling change, and the explicit
  **"Not claimed"** honesty line.
- Cost ceiling: `council_paid_spend.py`'s `DAY_CEILING_USD`/`MONTH_CEILING_USD`
  move from `0.02`/`0.50` to `0.10`/`2.50`.
- Tests: `tests/test_param_council_full_context_prompt.py`, extend
  `tests/test_council_paid_spend.py`, `tests/test_run_now_click_always_gets_a_fresh_panel_review.py`,
  `tests/test_council_prompt_leak_check.py`.

### D. The 4th dashboard button: "Run Council Now" — with its own documentation commitment

- Markup, built only inside a JS template function: `<button class="lc-act"
  data-action="run_now">Run Council Now</button>`, top of the existing "LLM
  Council" section (`index.html:1000-1016`).
- **That section's own static copy must be corrected.** It currently reads
  (`index.html:1013-1015`): "Read-only. The panel's verdict is advisory:
  nothing on this page... can change a live setting." — becomes false once a
  run-now-triggered shadow auto-apply can change a setting from this exact
  page. Update it to name the button as a documented exception.
- Wiring: extend `lcActClick` with a `verb==="run_now"` branch →
  `fetch("/api/run_now_request",{method:"POST"})`, no `data-key`.
  `.onclick=` count stays at exactly 2 (confirmed unchanged, no new onclick
  test needed).
- `tests/test_no_control_exists_anywhere_on_the_page.py` widening: current
  pins reconfirmed live (3 buttons, 3 fetches, 2 onclick). Add a 4th pinned
  markup constant and a 4th pinned fetch-args constant, raise both counts to
  4, add a "5th button" test and a "5th fetch" test (correctly named to
  mirror the raised cap).
- **New CLAUDE.md section-7 entry, committed to, not left undocumented** —
  unlike the 3 pre-existing buttons (a separate, already-flagged gap this
  plan does not retroactively fix), this plan documents its own new button
  properly: what it does, the request/apply path, the paper-only pin, a
  rollback.
- Status feedback: reuse the existing disable-on-click / write-result-text
  pattern. No spinner, no polling.

### Not in scope for this plan (flagged, not silently dropped)

- Backfilling CLAUDE.md section-7 entries for the 3 pre-existing buttons
  (Monday checklist item 19) — separate, already-flagged, not worsened by
  this plan.
- Wiring up `gex_greeks_summary.py`'s dead GEX checkpoints.
- Any true synchronous/instant click-to-result UI.

### Backlog (operator's own instruction): real-time/tool-calling, conditional

**Not built now.** Build static (Part C) first, ship it, and only revisit if:

- **Trigger 1 — size/cost wall.** The full-context prompt grows large enough
  to meaningfully strain the raised `$0.10`/day ceiling or a model's context
  limit.
- **Trigger 2 — observed, specific data gaps** the council's own verdicts
  repeatedly reference wanting, that vary too much call-to-call to include
  by default every time.

If either fires: `pinned.py`'s allow-list explicitly refuses `tools` by name;
`client.py:741-743` already flags `tool_calls` as suspicious; no multi-turn
loop exists anywhere in this codebase; the 3 paid models were only validated
for clean JSON, never tool-calling. `parse_reply`'s closed-vocabulary
contract and the spend ledger's multi-call-per-day aggregation would NOT need
to change — but a new loop driver with its own iteration cap, a new per-turn
`call_key` pattern, and fresh model-capability validation would all need to
be built from scratch.

## Verification

- TDD throughout: a failing regression test before each fix, named after the
  specific mistake it guards.
- `ruff check` on every touched/new file; targeted runs per part before the
  full suite; full suite zero new failures (the known orphaned-PID flake in
  `test_nightly_learning_rows.py` is pre-existing).
- **Measure, don't guess, the real prompt size once built** — run
  `estimate_tokens` against the actual assembled prompt for a realistic day
  before finalizing the cap/ceiling numbers; adjust either if the real
  figure is meaningfully off from the ~2,500-4,000-token projection.
- AST import-closure tests: `run_now_request` cannot reach the live order
  path; `run_now_inputs.RunNowDoor` never writes; re-run the whole-package
  `tbot.llm` import-boundary test to confirm the extended `ReviewInputsDoor`
  and new doors stay read-only.
- Schema-migration test for both new tables' version bump.
- Manual, outside market hours: click the button on paper, confirm (a) a
  `run_now_request` row appears, (b) the council's bypass correctly waits
  until the tuner's own cursor reaches the same id (race fix), (c) a run-now
  review happens even when the proposed value is unchanged (dedup fix), (d)
  the sidecar's logged prompt contains real numbers/Greeks/market summary,
  OCC symbols still decomposed, `leaks_account_state` proven to refuse a
  deliberately-crafted leaking test prompt, (e) a shadow-strategy auto-apply
  (across all 3) and/or a long_term Apply/Reject row appears correctly, (f)
  the raised cost ceiling is enforced correctly.
- Build outside 09:30-16:00 ET per CLAUDE.md's market-hours rule.
