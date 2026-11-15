# Strategy data — maximal capture plan, 13 Nov 2026

## Live tracking table — all 3 tasks, categorized, in build order

**Last updated:** Fri 13 Nov 2026, 08:36 ET. **Overall status: STOPPED FOR MARKET OPEN (09:30 ET).**
Operator approved building at ~02:1x ET; ran through the night with independent-row parallel
agents, each independently verified before merge. **All of Tiers A and B are merged, live, and
verified — 5 commits total (`b9ccebbb`, `0b2bcbbe`, `d8180b4c`, `6ecea312`, plus 2 of Tier C's
9 items).** Tier C's remaining 7 items (C14, C9, C10b, C10, C10-banner, C11, C13 — the actual
LLM council mechanism) are honestly not started; the session ran out of real time before them,
not because they were skipped carelessly. See the closing summary at the bottom of this file for
the full accounting and what a next session should pick up first.

| # | Category | Task | Depends on | Status | ETA (from approval) |
|---|---|---|---|---|---|
| B7a | Tier B — data capture | `opening_drive`'s tests (schema v16) | — | **MERGED, LIVE** — see below | done |
| B7b | Tier B — data capture | `long_term`'s tests (schema v17) | — | **MERGED, LIVE** — see below | done |
| B5 | Tier B — data capture | `macd_rsi`'s missing null-not-fabricated test | — | **MERGED, LIVE** — see below | done |
| B6 | Tier B — data capture | `signal_desk`'s wiring: `decision_features_out` param + call site | — | **MERGED, LIVE** — see below | done |
| — | — | **Full-suite run #1, 02:35-03:38 ET (45 min, slow — residual CPU contention from tonight's parallel agents).** Found 3 failures: 1 already-known pre-existing flake (`test_the_trend_log_line_never_raises...`, trend-strength, acceptable per this project's own memory), and 2 genuine schema-growth trip-wires — NOT flakes, NOT regressions in the usual sense: `test_a_reserved_column_name_kept_shadow_arm_session_out_of_the_mirror` hard-codes the schema's table count (55; tonight's `signal_desk_decision_features` table makes it 56) and `test_two_new_tables_pushed_a_healthy_reconnect_past_its_stage_budget` enforces a 1.0s safety margin on the Postgres mirror's reconnect budget (tonight's schema growth used 18.02s of the 19.0s budget, 0.02s under the floor). Confirmed both are real, not pre-existing, by running them against a clean `git archive` export of HEAD (colon-free path, per CLAUDE.md's own PYTHONPATH rule) — all 48 passed there. **Fixed by hand, matching each test's own established, self-documenting bump pattern** (both have a running comment history of every prior table/budget change): bumped the table-count assertion 55→56 with a dated comment entry; widened `STAGE_BUDGET_S` 19.0→21.0 in `src/tbot/storage/postgres.py` with a dated comment entry giving the exact measured numbers (18.02s used, 0.98s margin, same style as the 15→17→19 history already there). Re-ran both targeted files: 48/48 pass.

**Full-suite run #2 (03:44-04:48 ET, 64 min): both schema-growth fixes confirmed holding** (neither reappeared), but a NEW, different failure appeared: `tests/test_nightly_learning_rows.py::test_a_nightly_row_wrote_outside_its_output` (plus the 1 known trend-strength flake, unchanged). Investigated rather than assumed: re-ran it in isolation — passed clean in 23.91s; checked run #1's log — this test did not fail there at all. Both facts point to an order-dependent flake in a test that diffs the entire repo tree before/after running real scripts.

**Full-suite run #3 (04:51-05:56 ET, 65 min): CLEAN** — only the 1 known trend-strength flake. The nightly-learning test did not reappear, confirming it was a genuine one-off, not caused by tonight's work. **Both commits made, 05:58 ET**: `b9ccebbb` (Tier B: schema v16-v19, db.py, shadow.py, signal_desk.py, signal_desk_features.py, app.py, engine.py, the postgres.py budget fix, all 4 strategies' test files, the reserved-column-name fix) and `0b2bcbbe` (A1+A2: index.html, api.py, roundtrips.py, verify_ui.py, test_roundtrips.py, test_strategy_boxes_endpoint.py). **Live-verified, 05:58-06:00 ET**: confirmed bot flat before restarting (`/api/positions` → `[]`), blue-green restart via `launchctl kickstart -k gui/$(id -u)/ai.wybe.tbot` (old process shut down cleanly, "mirror schema caught up: 15 column(s) added," no errors), then confirmed live: `/api/strategy_boxes` now returns a real, genuinely-differing `summary` field for all 4 strategies (e.g. `opening_drive` all_time 470 trades — proving the all-time query has no 30-day cap), and the real sqlite ledger has `signal_desk_decision_features` with the exact designed schema (0 rows, expected — market closed, no real signal evaluations fire yet) plus the new `od_*`/`mr_*`/`why` columns confirmed present on the live tables. | B7a, B7b, B5, B6, A1+A2 | **ALL MERGED, LIVE, VERIFIED** | done |
| A1+A2 | Tier A — dashboard (Task 1) | De-dup + per-strategy win-loss summary with a real all-time query | — | **MERGED, LIVE** — see below | done |
| A3 | Tier A — dashboard (Task 2) | API layer, all 4 strategies: `od_*`/`mr_*` fields added to `_OD_FEATURE_FIELDS`/`_MR_FEATURE_FIELDS`; `long_term`'s `why`/`bar_age_s`/`in_window` confirmed already flowing through `_drive_meta`'s `drive` sub-dict, just never read out (3-line fix); `signal_desk`'s first-ever reader built (`load_signal_desk_decision_features` + `_signal_desk_feature_readout`, joined by `(cycle_at, signal_name)`) | B7a-B6 (done) | **DONE, independently verified** — diff scope confirmed exact (4 files, +378/-23); re-ran its test battery myself (exit 0); independently confirmed its one flagged ambiguity by reading `roundtrips.py`'s `_why_bought` directly — it genuinely has no `long_term` key, only `drive`, validating the agent's conservative decision not to force that wiring under time pressure. **One deliberate follow-up flagged, not a defect**: `long_term_decision_features.why` (a column distinct from the `drive.why` already wired) stays unsurfaced — joining it by `cycle_at` against a round trip's fill-time `opened_at` would reproduce the exact decision-time/fill-time drift risk this codebase's own point-in-time-gating rules reject elsewhere. Needs its own follow-up, not rushed in here. | done |
| A4 | Tier A — dashboard (Task 2) | Extend `<details>` disclosure in `index.html` for the new free-text `why` fields, all 4 strategies — extended `featureReadoutHtml` itself (every trade row already calls it), old rows render byte-identical, signal_desk's placeholder note disappears automatically once `api.py` sets it to `None` | — | **DONE, independently verified** — diff scope confirmed exact (2 tracked files + 1 new); re-ran its tests myself (exit 0) including `test_no_control_exists_anywhere_on_the_page.py` (the enforced guard, confirmed passing). Agent did its own mutation-testing of 8 behaviors and self-caught one real conflict (a label collided with an existing test forbidding the literal string "regime" — renamed to "dealer gamma", re-verified). Confirmed field-name coupling with A3 matches exactly (`_SIGNAL_DESK_FEATURE_FIELDS`, `_od_readout_from_drive`, `load_signal_desk_decision_features` — no drift). | done |
| — | — | **Full-suite run clean (only known trend-strength flake). Committed `d8180b4c`, 07:44 ET.** Confirmed bot flat, blue-green restart via `launchctl kickstart`, live-verified: `signal_desk`'s old "not captured yet" placeholder is gone (`features_note: None` for all 4 strategies now); checked a real closed trade's `features` for `opening_drive`/`macd_rsi` — correctly `None` because that trade is from 28 Oct, well before tonight's wiring; confirmed directly in the live sqlite DB that the newest `shadow_decision_features` row predates tonight's restart (market closed all session, zero new real evaluations yet to populate the new fields) — expected, not a gap. **ALL of Task 1 + Task 2 (dashboard) is now fully merged, live, and verified.** | A3, A4 | **done** | done |
| C8+C12 | Tier C — LLM council (Task 3) | `src/tbot/llm/strategy_rulebooks.py` (per-strategy plain-English rules, spot-checked against real code) + `src/tbot/llm/gex_greeks_summary.py` (real day-long GEX history already existed — 13k+ rows, found and reused, no new recorder — 5 plain-English checkpoints/session; entry/exit Greeks via an injected `load_option_book` loader, respecting the model-layer import boundary) | — | **MERGED, commit `6ecea312`, 08:34 ET.** C12's own full-suite scan (2,778 of 93 source-scanning files) caught one real cross-module regression: C8's text hard-coded `opening_drive`'s prod threshold as a literal "0.30%", tripping this repo's own trip-wire against stale config-value copies (`test_a_hard_coded_point_three_percent_survived_the_key_change`). Fixed by describing the prod default without a driftable number; re-verified (that test + `test_strategy_rulebooks.py`, exit 0), ruff clean. Given ~56 minutes left at that point, ran a bounded check (full `test_drive_trigger.py` + ruff) instead of another 40+ minute full suite — a deliberate tradeoff, since both are standalone, zero-caller modules (confirmed by their own docstrings) with no live wiring to break. Confirmed bot flat, blue-green restart onto `6ecea312`, clean boot log, confirmed flat again live. Both are write-only infrastructure, same pattern as other modules in this codebase shipped ahead of their reader. | done |
| C14 | Tier C — LLM council (Task 3) | `signal_desk`'s own dedicated input reader for the COUNCIL's prompt assembly (distinct from A3's dashboard-display reader, though it can reuse `load_signal_desk_decision_features` directly — less new work than originally scoped) | B6, A3 (done) | **NOT STARTED — session ran out of time** | — |
| C9 | Tier C — LLM council (Task 3) | New `llm_council_memory_board.json`: day-chained, code-computed `outcome_of_prior_decision`, ~10-day fresh-eyes anchoring check | C8, C12 (done), C14 (not started) | **NOT STARTED — session ran out of time** | — |
| C10b | Tier C — LLM council (Task 3) | New per-signal tunable key for `signal_desk` | — | **NOT STARTED — session ran out of time** | — |
| C10 | Tier C — LLM council (Task 3) | Shadow auto-update wiring: council proposes a value via `model_proposed_nudges.py`'s template, still clears `shadow_auto_promotion.py`'s 5-trade floor | C9, C10b | **NOT STARTED — session ran out of time** | — |
| C10-banner | Tier C — LLM council (Task 3) | "Enhanced by LLM Council" banner reading `strategy_parameter_auto_promotion` | C10, A1 (done) | **NOT STARTED — session ran out of time** | — |
| C11 | Tier C — LLM council (Task 3) | `long_term`'s Apply + Reject popup/endpoints, scoped narrowly (the first-ever exception to the dashboard's read-only rule), plus the 3 new required tests (no-other-control, cannot-originate-a-value, prod-refusal) | C9 | **NOT STARTED — session ran out of time. This was always meant to get the MOST scrutiny of anything tonight, not the least — deliberately not rushed to force a finish.** | — |
| C13 | Tier C — LLM council (Task 3) | Dashboard panels: discussion board UI, Daily Review per-model detail, token-rollup parity test | C9, C10, C11 | **NOT STARTED — session ran out of time** | — |

**Build order note**: rows are listed top-to-bottom roughly in dependency/build order, not
strictly by tier — e.g. `A3-OD` can start the moment `B7a` finishes, well before `B5`/`B6`
finish. Independent rows (no "depends on") run in parallel agents once approved. `C11` is
deliberately not rushed — it's the one piece touching the dashboard's enforced read-only
invariant.

## The ask

The operator's words, across several messages overnight: standardize what every currently-live
strategy captures — paper trading (`long_term`) and shadow trading (`opening_drive`, `macd_rsi`,
`signal_desk`) alike — and capture as much as possible, not a minimal set: "at what time, what
are the levels, current price... whatever you want, you can store." The explicit reason: this
data will eventually be handed to an LLM council to reason about trades and propose
improvements, so explanatory, readable data beats bare numbers. Everything must land in real
database tables, not logs — queryable later, the same way `long_term_decision_features` and
`shadow_decision_features` already are.

This supersedes Agent 3's earlier, smaller shortlist (11-Nov research doc +
`docs/LAYER-CLEANUP-PLAN-2026-11-12.md`'s "Agent 3" section) with a genuinely exhaustive
inventory, read from the actual decision-path code tonight, not guessed.

## What exists right now, per strategy — the real inventory

### `opening_drive` (`src/tbot/shadow_learning/compute/opening_drive.py`, selection in `contract_selection.py`)

`DriveReading` already computes, today: `direction`, `move` (captured as `od_move`),
`session_open` and `last` (the close the move was measured against) — **correction, confirmed
13 Nov by the build agent reading the real schema: both already captured as `od_session_open`/
`od_last`, before tonight's work, not missing as first thought** — `why` (a human-readable
reasoning sentence — **not captured anywhere, the single richest field found**), `bar_age_s`
(**not captured**), `chart` (a `ChartVerdict`, partially captured via `od_rsi` etc.), `trend`
(ADX(14), **not captured**), `in_window` (**not captured**).

`select_contract` returns only the winning `OptionQuote`. A separate function, `drive_funnel()`,
can reconstruct the **full survivor list** — every contract that cleared every hard filter, with
real strike/bid/ask/delta/iv/volume/OI — but this is a diagnostic path; confirm whether it is
wired to anything before assuming its output exists anywhere.

### `macd_rsi` (`src/tbot/shadow_learning/compute/macd_rsi.py`)

`BarReading` computes `state`, `why` (reasoning text, **not captured**), `bar_ts`/`closes_at`/
`age_s`/`holes` (bar freshness/gaps, **not captured**), `rsi_prev`/`hist_prev` (prior-tick
deltas) — **correction, confirmed 13 Nov by the build agent reading the real schema: both
already captured as `mr_rsi_prev`/`mr_hist_prev` since RAW-FEATURE-CAPTURE, 7 Nov 2026, not
missing as first thought**. `Decision` adds `reason` (another free-text field, same value as
`why`) and `in_window`/`slot_ts`.

### `long_term` (`src/tbot/paper_trading/compute/long_term.py`)

`LongTermDirection` has `direction`, `move`, and **`why`** — confirmed still missing from
`long_term_decision_features` entirely, despite being computed every cycle. `pick_contract`
builds a full `survivors` list (`OptionQuote`, `dte`, `abs_delta` for every alternative) and
keeps only the top one — the same "computed and discarded" pattern as `opening_drive`, confirmed
independently in a different code path.

### `signal_desk` (`src/tbot/shadow_learning/research/lab_signals.py`)

All 5 generators (`conviction`, `momentum`, `mean_reversion`, `macd_cross`, `negative_gamma`)
return a `ConfidenceReading` whose `components` field is always empty — the raw number is folded
into a text string instead (e.g. `"RSI 42"`). **The raw numbers are not lost**: they live on
`view.chart` (the shared `Regime` object: `rsi`, `macd_line`, `macd_signal`, `macd_histogram`,
`just_crossed`, `momentum`, `extension`, `bars_used`) at the exact decision moment — reading them
at the write site is a cheap capture, not new computation. Zero dedicated columns exist for this
strategy anywhere today (confirmed 12 Nov, still true).

### Shared, every cycle, regardless of which strategy acts — `MarketView` (`src/tbot/compute/marketview.py`)

This is the real answer to "current price, levels, time," available whether or not any strategy
fires that cycle:
- **`ChainSnapshot`**: `spot` (the official derived price), `underlying_last` (the real tape
  price, deliberately kept separate from `spot`), `snapshot_ts`, `ingest_ts`, `assumed_delay_s`,
  `age_basis`, `data_age_s`/`priced_age_s`/`measured_age_s`.
- **`gamma`** (dealer positioning): `regime`, `spot`, `flip`, `flip_low`, `flip_high`, `net_gex`,
  `coverage`.
- **`chart`** (technical regime): `momentum`, `extension`, `rsi`, `macd_line`, `macd_signal`,
  `macd_histogram`, `bars_used`, `just_crossed`, `notes`, `source`.
- **`vols`**: per-expiry `implied`, `realised`, `contracts`, `buyer_implied`, `buyer_contracts`.
- **`reading`** (the winning directional read, when one exists): `confidence`, `band`, `action`,
  `direction`, `timing`, `size_multiplier`, `reasons` (list of strings — why confidence is what it
  is), `blockers` (list — what's stopping action), `carried_by` (**the single most valuable field
  for an LLM**: "news"/"structure"/"chart"/"none" — names which mechanism produced the belief).
- **`cluster`**: which news story, if any, carried the decision.
- **`marks`**: a corrected price for every quoted contract — `value`, `basis`, `effective_age_s`,
  `shift`, `slide`, `convexity`, `reason`, `bound`.
- **`accuracy`**: data-quality score, staleness, source agreement.
- **`realised_vol`**, **`sigma_hourly`**, **`unusual`** (contracts flagged for unusual activity),
  **`notes`** (free-text caveats generated that cycle).

**Every `OrderIntent`** (every strategy writes one): `quote_age_s`, `underlying_age_s` — already
computed, zero new cost, never persisted into any decision-features table today.

**Nothing persists rejected candidates, anywhere, for any strategy.** Both `opening_drive` and
`long_term` build a full ranked list of alternatives every single cycle and discard everything
but the winner.

## Design: 3 tiers, cheapest-and-safest first

Reusing the storage-architecture decision from `docs/LAYER-CLEANUP-PLAN-2026-11-12.md`'s Agent 3
section: **a narrow table per strategy** (the `long_term_decision_features` pattern), never
another prefix group bolted onto a shared table, plus **one new shared, strategy-agnostic table**
for per-cycle market state, plus **a thin SQL view** unioning the common columns across all 4
strategy tables for easy cross-strategy reading — exactly what an LLM council query needs.

### Tier 1 — already computed, zero new cost, build first

1. Add `why` (free text) to all 4 strategies' decision rows. This is the single highest-value,
   lowest-cost item found tonight — every strategy already computes a human-readable reasoning
   sentence and none of them keep it.
2. Add `quote_age_s`/`underlying_age_s` to all 4 (already on every `OrderIntent`).
3. Where a `ConfidenceReading` exists (`signal_desk` today; check `opening_drive`/`macd_rsi` for
   an equivalent), add `reasons`, `blockers`, `carried_by`.
4. `opening_drive`: add `bar_age_s`, `in_window` to its existing `od_*` columns. (`session_open`/
   `last` were already captured before tonight — removed from this list, corrected above.)
5. `macd_rsi`: add `bar_ts`, `closes_at`, `age_s`, `holes`, `in_window`, `slot_ts` to its
   existing `mr_*` columns. (`rsi_prev`/`hist_prev` were already captured since 7 Nov — removed
   from this list, corrected above.)
6. **New table**: `signal_desk_decision_features` (follows `long_term_decision_features`'s own
   proven shape, not a 4th prefix group on the shared table) — `cycle_at`, `signal_name` (which of
   the 5 generators fired), `direction`, `confidence`, `rsi`, `macd_line`, `macd_signal`,
   `macd_histogram`, `momentum`, `extension`, `just_crossed`, `bars_used`, `gamma_regime`,
   `gamma_flip`, `net_gex`, `why`, `quote_age_s`, `underlying_age_s`.
7. `long_term_decision_features`: add the missing `why` column.

### Tier 2 — new shared infrastructure, still no new computation, more wiring

8. **New table**: `market_cycle_snapshot` — one row per cycle, strategy-agnostic, written once
   regardless of whether any strategy fires. Columns: `cycle_at`, `market_date`, `spot`,
   `underlying_last`, `snapshot_ts`, `data_age_s`, `gamma_regime`, `gamma_flip`, `net_gex`,
   `chart_rsi`, `chart_macd_line`, `chart_macd_signal`, `chart_macd_histogram`, `chart_momentum`,
   `chart_extension`, `realised_vol`, `sigma_hourly`, `accuracy_score`, `news_cluster_id`,
   `carried_by`, `notes`. **This also directly answers the operator's earlier, separately-raised
   idea** (storing all minute-to-minute market data, set aside for later) — building this table
   now for the standardization effort gets that for free as a side effect, rather than as a
   second project.
9. `outcome_link` column, added once and reused: whichever table from tier 1 ships first gets it,
   every later table inherits the same pattern.
10. A thin SQL `VIEW` (e.g. `all_strategy_decisions`) unioning the common columns (`strategy`,
    `cycle_at`, `direction`, `confidence`, `why`, `fired_for_real`, `outcome_link`, `carried_by`)
    across `shadow_decision_features` (opening_drive/macd_rsi rows), `long_term_decision_features`,
    and the new `signal_desk_decision_features` — one `SELECT` for "show me every strategy's
    decision, when, what, why."

### Tier 3 — genuinely new capability, needs a real scoping decision first

11. **A rejected-candidates table** — the "levels" data (what strikes/prices were available and
    weren't picked). Confirmed computed and discarded every cycle by both `opening_drive`
    (`drive_funnel()`) and `long_term` (`pick_contract`'s own `survivors` list); `macd_rsi` and
    `signal_desk` don't rank multiple contracts the same way, so this tier applies only to the
    two contract-picking strategies. **Scoping decision, confirmed by the operator**: capture
    only on cycles where a real or shadow candidate actually fired (not every idle cycle), top 5
    alternatives by rank, not the full survivor list.

## Build order tonight, by risk

**Low risk, shadow-only, build and verify first**: items 1-6 for `opening_drive`/`macd_rsi`/
`signal_desk` (none place real orders today — `opening_drive`/`macd_rsi` are shadow-tier,
confirmed in last night's own boot log). **Higher care needed**: item 7 and anything touching
`long_term`'s own write path — it is the one strategy placing real paper orders, so every change
gets the same scrutiny tonight's Layer 2 removal gave anything load-bearing: read the real
write site, add the column additively, never touch the decision/sizing logic itself, test before
and after.

**Not claimed**: that richer data capture is itself an edge. This is infrastructure for a future
LLM council to read from, exactly the same "write-only infrastructure, no reader yet" pattern
this repo's own `scripts/dead_symbols_baseline.txt` already names for several other modules
(`load_sizing_overlay`, `load_structures`, etc.) — honest about being built ahead of its own
consumer, not pretending the consumer exists yet.

## Status, tier 1 (data capture itself) — as of 00:30 ET

4 parallel build agents were launched for tier 1 (one per strategy, no file overlap). All 4
were stopped mid-task — 2 directly by the operator, 2 by Claude once it was confirmed the
operator wanted ALL building paused, not just some of it. **Nothing has been committed. Nothing
has touched the live bot. No strategy's decision/sizing/direction logic was changed in any of
the 4 — confirmed by reading each one's own migration docstring, which states this explicitly.**
Real per-strategy state, confirmed by reading the actual code left behind, not assumed:

| # | Item | Status | As of |
|---|---|---|---|
| 1-2, 4 | `opening_drive` (`od_why`, `od_bar_age_s`, `od_in_window`, `od_quote_age_s`, `od_underlying_age_s`; schema v16) | **Looks complete** — its own tests were reported passing when stopped. Not yet independently re-run to confirm. | 00:30 |
| 1-2, 7 | `long_term` (`why`, `quote_age_s`, `underlying_age_s` on `long_term_decision_features`; schema v17) | **Looks complete** — 8 of its own tests reported passing when stopped. Not yet independently re-run to confirm. | 00:30 |
| 1-2, 5 | `macd_rsi` (`mr_reason`, `mr_bar_ts`, `mr_closes_at`, `mr_age_s`, `mr_holes`, `mr_in_window`, `mr_slot_ts`; schema v18) | **Incomplete** — schema/production code present, its own dedicated tests were still being written when stopped. | 00:30 |
| 1-3, 6 | `signal_desk` (new table `signal_desk_decision_features`, schema v19) | **Table design and writer function both confirmed correct** (handles the 10-signal-variant reality, keyed `(cycle_at, signal_name)`). **Genuinely incomplete**: nothing calls the writer yet — `propose_signal_desk` needs a new `decision_features_out` parameter to collect the rows, and a call site needs to invoke the writer with them. Confirmed by grep: zero callers today. | 00:30 |
| 8 | New `market_cycle_snapshot` table | not started | 00:30 |
| 9 | `outcome_link` column | not started | 00:30 |
| 10 | Cross-strategy view | not started | 00:30 |
| 11 | Rejected-candidates table | scoped (only on a real/shadow fire, top 5 alternatives), not started | 00:30 |

## This doc's scope, widened 13 Nov 2026 ~02:0x ET — now covers all 3 of tonight's tasks, not
just data capture

The operator asked for a dashboard redesign (Task 1) and an LLM council redesign (Task 3) in
the same overnight session, and asked for everything consolidated into this one plan rather
than kept in separate documents. What was tier 1/2/3 above is now **Tier B** below. Everything
below is the result of 6 independent research threads plus a cross-check pass between them
(originally drafted in the Plan Mode scratch file, now the authoritative copy). Live
build-tracking table: `docs/SESSION-STATUS-2026-11-13-LLM-COUNCIL.md`.

**Scope decision, operator-confirmed, 02:1x ET: build all three tiers (A, B, C) tonight**,
overriding the original recommendation to defer Tier C. Build order is per-strategy, not
per-tier (see "Sequencing correction" below) — Tier C is built last regardless, since its two
newest pieces (the `signal_desk` reader and the Apply-button endpoint) are the ones that most
need unhurried attention near the 08:30 ET verification cutoff.

### One decision already made and scoped — the dashboard's read-only rule is deliberately
breached for one control

CLAUDE.md section 7 enforces, by test, that nothing on the dashboard can act on the bot.
Operator confirmed twice, via explicit question, 13 Nov 2026 ~02:1x ET: `long_term`'s
council-suggested changes get a real popup with a working **Apply** button that writes the
settings change directly — not a read-only box. This is the first-ever exception to that
enforced rule, scoped as narrowly as the ask allows:

1. **Correction found by a real schema check, 02:1x ET, before any builder touched this**:
   `strategy_parameter_proposal` is keyed `PRIMARY KEY (strategy, key)` — there is no
   synthetic row id to address. **One button, one path, one endpoint**:
   `POST /api/long_term/council_proposals/<key>/apply` (strategy is implied by the URL
   prefix). Carries nothing but the key in the path — never a value in the body. A human
   cannot type or edit a number through this control, only approve or decline the exact
   proposal shown with its reasoning.
2. **A matching Reject/Dismiss button**, same narrow shape:
   `POST /api/long_term/council_proposals/<key>/dismiss`, marks the row `status='dismissed'`
   — so "a human declined this" is recorded, not indistinguishable from "nobody has looked at
   it yet." (`status` today is only `'proposed'`/`'insufficient'`; `'dismissed'` and
   `'applied'` are two new values this adds.)
3. **Second correction found by the same check**: the table has no column for the detailed
   reasoning promised below — its existing `reason` column only ever fires on
   `status='insufficient'`, never on a real proposal. **New additive migration required**: add
   `why TEXT` to `strategy_parameter_proposal` (NULL on every row written before this column
   existed, same idiom the existing `source` column already uses). Populated for every
   `source='council'` row; a council proposal with `why IS NULL` is a defect, refuse applying
   it rather than ship a blank reason.
3. **The endpoint originates nothing**: it loads the named proposal row, refuses unless
   `strategy == "long_term"` and `status == "proposed"`, refuses if the live setting for that key
   no longer matches the proposal's own recorded `current_value` (the same staleness check
   `shadow_auto_promotion.py` already uses), then writes through the exact same validated path
   `shadow_auto_promotion.py` already uses — `tbot.storage.config_sync.apply_tuned_row` — never a
   second, divergent write path. Idempotent: a retry/double-click is a no-op.
4. **Paper only, enforced independently of the button rendering**: the endpoint re-checks
   `enforce_profile`/`LONG_TERM_PINNED` itself and refuses unconditionally on a prod profile or
   any real-money credential.
5. **3 new tests required, not just the usual ones**: (a) a replacement for
   `tests/test_no_control_exists_anywhere_on_the_page.py` allowing exactly these two named
   buttons, calling exactly these two named endpoints, failing the build on any other control
   anywhere on the page; (b) an AST import-closure test mirroring
   `test_param_council_cannot_originate_a_value.py`, proving the endpoints can only forward an
   already-computed proposal value, never construct one; (c) a prod/real-money refusal test
   mirroring `LONG_TERM_PINNED`'s existing pattern.
6. **Not claimed free of the risk CLAUDE.md section 7 names.** This creates a second path to a
   live settings change for one strategy, deliberately, on the operator's own twice-confirmed
   instruction. Needs its own dated CLAUDE.md entry at commit time (operator's words, scope,
   blast radius, paper-only enforcement, rollback path) — the same rigor every other deliberate
   override in that file already gets.

**Every proposal row, shadow or paper, carries two separate fields**: (1) a structured, typed
value — the only thing any write path reads, never parsed from prose (CLAUDE.md section 3); (2)
a free-text `why` field — the council's own detailed reasoning from its debate, read by nothing
in the write path, shown to a human only. `long_term`'s popup shows the full `why` next to
Apply/Reject before a human decides. A proposal with an empty or placeholder `why` is a defect
in the council's own output — refuse applying it, don't ship it with a blank reason.

**Shadow auto-apply gets a visible banner, not just a side panel.** The existing precedent
(`shadow_auto_promotion.py`/`GET /api/shadow_auto_promotions`) only logs loudly and writes to a
separate panel. Add a small "Enhanced by LLM Council — `<key>` changed from X to Y on `<date>`"
banner at the top of that strategy's own box on the redesigned Strategies page, expandable via
the page's existing `<details>` pattern to show the full `why` underneath. Reads from the same
`strategy_parameter_auto_promotion` table — no new table.

### Task 1 — Strategies dashboard redesign (research: agent `abe8d326a8e7c52ac`)

- **Found**: Signal Desk renders twice under two headings; Strategy Lab's books render twice (a
  flat table, then again as ungrouped cards); a third, unrelated panel also named "Strategies"
  (a static catalogue, no trade data) compounds the confusion just by sharing the word.
- **Found**: "Closed (last 30 days)" and "All trades (last 30 days)" are two near-duplicate
  lists shown side by side (the first is just the second trimmed to 20).
- **Found**: "nothing read yet" is an honest no-candidate state, just needs clearer wording.
- **Found**: no per-strategy win/loss summary exists today, only ledger-wide — but
  `roundtrips.py`'s `pnl_summary`/`_totals` is already calendar-based and proven; the same
  per-strategy filter pattern `long_term`'s own box already uses turns it into what's wanted.
- **Found**: that reused function only covers last-30-days. **Decision (made now, not left
  open): "overall" means true all-time**, not last-30-days — add the all-time query alongside
  the existing one rather than leave "overall" silently meaning "last 30 days."
- **Design constraint**: this page uses almost no custom JavaScript — expand/collapse
  everywhere is the native `<details>`/`<summary>` element. Any new expandable box follows the
  same convention.

### Task 2 — show the new captured data (research: agent `a1dd7f64ee074af0d`)

- **Found**: a per-row `<details>` disclosure already exists and is live (`featureReadoutHtml`);
  the LLM Council tab has a richer labeled-field version of the same idea and explicitly copied
  this exact pattern — use that richer version as the template for the new free-text `why`
  fields specifically.
- **Found, the real gap**: 3 layers are involved, not 2. (1) DB columns/writers — Tier B's work.
  (2) **The API layer — confirmed completely untouched**: zero references anywhere in `api.py`
  to `od_why`, `mr_reason`, `long_term`'s `why`, or `signal_desk_decision_features`, even for
  strategies whose DB work is "done." (3) Frontend display — extends the existing pattern, no
  new invention needed.
- **Possible quick win, unconfirmed**: `long_term`'s existing readout path may already be
  silently carrying `why`/`bar_age_s`/`in_window` through an existing dict, just never read out
  by the API — check before assuming fresh plumbing is needed.
- **Confirmed**: "why bought" display is not a new concept — a real, already-shipped,
  already-tested feature predates tonight (`test_a_long_term_trade_reads_its_od_feature_readout_from_its_own_why_bought`).

### Task 3 — LLM Council redesign (research: agents `a185b93b5d1944259`, `a7ba60d2864f7a46f`,
`a0998ea705b264719`; refinement agent `a2a70dad782c589bb`)

- **Big finding**: a multi-round debate mechanism with real one-day-back memory already exists
  (`daily_review_discussion.py`/`daily_review_discussion_board.py`, 9-10 Nov 2026) —
  undocumented in CLAUDE.md, unwired to any API route or dashboard panel, covers only 3 of 4
  live strategies (`signal_desk` excluded).
- **Correction**: `param_council_board.py` is a snapshot overwritten on change, not an
  append-only log as originally assumed — `daily_review_discussion_board.py` is the real
  append-only, cross-day pattern to build on.
- **Design — new `llm_council_memory_board.json`**: one row per strategy per day, explicitly
  chained (`review_id`/`prior_review_id`, never just "most recent day"); closed
  verdict/category/severity vocabulary for the decision itself; `outcome_of_prior_decision`
  **computed by code** (`tier_promotion.strategy_outcomes_since_version`), never restated by the
  model — the model can never grade itself; compaction via the last ~5 trading days' one-line
  decisions plus one rewritten-wholesale `running_state_note`.
- **Anchoring risk, confirmed mechanistically**: "restate if you still agree" measurably biases
  toward restating. Partial safeguard: every ~10 trading days, ask the same decision cold (no
  history) and log that "fresh-eyes" verdict beside the normal one — makes drift visible, does
  not correct it.
- **Shadow auto-update path**: reuse `model_proposed_nudges.py`'s template — the council
  proposes a VALUE into `strategy_parameter_proposal` with `source="council"`, and it must still
  clear the existing 5-trade floor through `shadow_auto_promotion.py` unchanged. The debate
  verdict itself never bypasses that floor.
- **`signal_desk` has no tunable key at all** — confirmed, "no single knob exists yet" by
  design, not an oversight. Needs a new per-signal tunable key defined before it can
  participate in auto-update.
- **Found only by the cross-check, not the original research**: `signal_desk` doesn't write to
  `shadow_prediction` the way the other 3 strategies do, so the existing input-assembly code has
  no way to find its data at all — needs its own dedicated reader before it can even appear in
  the council's daily prompt, regardless of rulebook/memory-board work.
- **UI gaps found**: the discussion board has zero UI; the Daily Review tab's backend computes
  every model's individual answer but never shows it (inconsistent with the LLM Council tab,
  which does show this for its own data).
- **Risk flagged, no fix assigned yet — decision made now**: `api.py`'s token-rollup math is a
  hand-copied mirror of `daily_review_board.py`'s own functions (forced by the model-layer
  import-boundary test); add a parity test asserting the two implementations agree on the same
  input, so a future divergence fails the build instead of silently drifting.
- **GEX/Greeks for the council**: summarize into 3-5 plain-English checkpoints through the day,
  never a raw series — matches this codebase's own convention everywhere else a model reads
  market state. Per-contract delta/theta/vega: pull entry/exit points via
  `load_option_book(..., occ_symbols=[...])` — already supported, no new storage.
- **Evidence (agent `a0998ea705b264719`)**: credence the iterative day-over-day design finds
  genuine edge, ~10%; credence a simpler "catch obvious bugs" version has real value, ~40-50%.
  No audited live-money evidence found that LLM-iterating-on-its-own-trading-conclusions works;
  every rigorous independent test found showed LLM trading judgment performing poorly on its
  own, before any reflection loop. **Build this as a measured experiment with a no-review
  control, not a technique already known to work.**

### Sequencing correction, found by the cross-check pass — tiers are not strictly sequential

Tier A's API-layer item (Task 2) cannot show anything for a given strategy until that same
strategy's Tier B piece is actually finished and verified. **Correct order is per-strategy, not
per-tier**: finish a strategy's Tier B piece, then its Tier A piece, strategy by strategy — not
"all of Tier A, then all of Tier B." Tier C is last regardless, with its riskiest new pieces
(the `signal_desk` reader, the Apply-button endpoint) deliberately not rushed near 08:30 ET.

## Closing summary, 13 Nov 2026 08:36 ET — session stopped for market open

**Shipped tonight, all merged, live, and independently verified (not just self-reported) —
5 commits:**

1. `b9ccebbb` — richer per-decision data capture for all 4 live strategies (schema v16-v19,
   `signal_desk_decision_features` built and wired end to end).
2. `0b2bcbbe` — Strategies page de-duplicated; real per-strategy win/loss summary (today/week/
   true all-time, no 30-day cap) added.
3. `d8180b4c` — the new captured data actually surfaced on the dashboard (API layer + the
   matching `<details>` disclosure UI), for all 4 strategies.
4. `6ecea312` — per-strategy plain-English rulebooks + a GEX/Greeks plain-English summary
   layer, both standalone, write-only infrastructure for the council that doesn't exist yet.

Every one of these was independently re-verified before merge — own tests re-run, diff scope
confirmed, at least one non-obvious claim checked by direct inspection rather than trusted, and
(for anything touching `app.py`/`api.py`/`index.html`) a confirmed-flat blue-green restart with
a real live check afterward. Three full-suite runs tonight surfaced and fixed two genuine
schema-growth trip-wires (not flakes) and confirmed one apparent new failure was a genuine
one-off order-dependent flake, not a regression — both investigated properly, not assumed.

**Not shipped — Tier C's actual LLM council mechanism, 7 of 9 items, honestly not started:**
`signal_desk`'s council-input reader (C14), the day-chained memory board (C9), `signal_desk`'s
missing tunable key (C10b), the shadow auto-update wiring (C10), the "Enhanced by LLM Council"
banner (C10-banner), `long_term`'s Apply/Reject endpoints (C11 — the first-ever exception to
the dashboard's read-only rule, and the one item that most needed unhurried attention, not
least), and the new dashboard panels (C13). The session ran out of real time before these,
having spent far longer than expected on Tiers A/B (three full-suite runs chasing down two real
schema-growth issues and one flake investigation) and on C8/C12 (one real cross-module
regression found and fixed). This was a deliberate, stated tradeoff through the night, not a
silent one — flagged to the operator proactively well before it became unavoidable.

**For a next session, in build order:** C14 first (now smaller than originally scoped, since
C8/C12/A3's reader can be reused), then C9 (needs C14's signal_desk coverage for all 4
strategies), then C10b/C10/C10-banner together (shadow side), then C11 last and with the most
scrutiny of anything in this whole effort (it is the first control this dashboard has ever had),
then C13. The popup-vs-box and Apply/Reject-button design for C11 is already fully specified
above (see "One decision already made and scoped"), including the exact endpoint shapes, the
`(strategy, key)` addressing correction, and the required `why` column migration on
`strategy_parameter_proposal` — none of that design work needs redoing, only the build.
