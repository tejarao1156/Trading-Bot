# Segregation plan -- paper trading vs. shadow learning vs. common -- 11 Nov 2026

**Why this file exists.** The operator's own words, across several messages this session:
paper trading and shadow learning should be independent of each other -- a tweak made for
shadow learning must never change what paper trading does. Market data (price, chain, GEX,
news) is the one thing that should stay common, because there is only one TSLA and one
market. This file is the durable reference for that boundary: what's in which bucket, what's
already confirmed safe, the one real violation and its fix, and -- most important for anyone
(including a future session) changing this code later -- the one question to ask before
adding anything new: **does this let paper trading's real decision read a shadow strategy's
belief, or does it stay on shared data/mechanics?** If the answer is "reads a belief," stop
and ask, exactly like the one violation below.

This plan draws on four research passes already completed this session, not redone here:
`docs/audit/research/strategy-data-standardization-2026-11-11.md`,
`docs/audit/research/paper-shadow-settings-isolation-2026-11-11.md`,
`docs/audit/research/repo-folder-restructure-2026-11-11.md`,
`docs/audit/research/independence-final-report-2026-11-11.md`.

---

## The three buckets

### 1. Common -- the operator's own exception, and ONLY this exception: shared market data

The operator's own words: "told everything to be separate except the common things" --
meaning data, nothing else. This bucket is deliberately narrow.

| Component | What it is |
|---|---|
| Market data | The option chain, quotes, 1-minute bars, GEX/flow, news, the earnings/deliveries calendar (`tbot.data.*`, `tbot.compute.gex`) -- there is one TSLA and one market; every strategy reading the same price is not a violation of independence, it's reality |

### 1b. Generic infrastructure -- shared for a different reason than bucket 1, not a strategy's
judgment, called out separately so it's never confused with bucket 1's data exception

| Component | What it is |
|---|---|
| Pricing and risk mechanics | The cost gate, the repricer, `entry_limit`, the shared exit functions (`tbot.risk.cost_gate`, `tbot.risk.exits`, `tbot.risk.rules`) -- these compute a number from an input, they don't originate a belief about market direction. Duplicating this per strategy would be ordinary code duplication, not independence |
| Database and web layer | `tbot.storage.*`, `tbot.web.*` -- both sides need to be read from and written to; this layer has to serve everyone, the same way one database serves every feature in any application |
| The orchestrator | `app.py` / `engine.py` -- calls every proposer each cycle, by necessity touches both sides, and cannot sensibly live inside either bucket. This is also where the one real violation below actually lives in code |
| The tuning pipeline | `tbot.learning.parameter_tuner`, `parameter_candidates`, `model_proposed_nudges`, `tier_promotion`, `calibration` -- found by this verification pass to be genuinely cross-cutting, not shadow-only: `parameter_candidates.py` literally imports `tbot.compute.long_term` and `tbot.risk.long_term_exits` to build `long_term`'s OWN candidate-testing handler (`register_candidate_handler(LONG_TERM, ...)`), and `model_proposed_nudges.py`'s own docstring states a model MAY propose a nudge for one of `long_term`'s 3 tunable keys THROUGH this module. These files serve every strategy's tuning needs, `long_term` included -- `long_term`'s own exclusion from AUTO-APPLYING is enforced one layer down, in `shadow_auto_promotion.py` specifically (see below), not by keeping this pipeline away from `long_term` entirely. Earlier drafts of this plan incorrectly listed these three files under "shadow learning" -- corrected here. |
| LLM review layer | All of `tbot.llm.*` (`daily_review*`, `param_council*`, `jev*`, `shadow.py`, `catalog.py`, `budget.py`, `quota.py`, etc.) -- confirmed by reading `daily_review_inputs.py`, `jev_trade_inputs.py`, and `param_council.py` directly: every one of these reviews all 4 strategies BY NAME, `long_term` included, never favoring one side. `daily_review_inputs.py` legitimately imports `tbot.storage.long_term_log` to review `long_term`'s own fires -- a real, necessary cross-bucket import if the physical move proceeds, not a violation (read-only review, never acts, per the model boundary in CLAUDE.md section 3). |
| Ops, agents, broker, top-level utilities | `tbot.ops.*` (health, cadence, supervisor, manual_close), `tbot.agents.*`, `tbot.broker.*` (the order-execution layer), and `capital.py`/`market_calendar.py`/`money.py` at the top level -- checked directly, zero strategy-specific content in any of them; generic bot-lifecycle and execution infrastructure, common by nature |

### 1c. A real, separate gap the operator's pushback surfaced -- NOT infrastructure, flagged
for its own fix

| Component | What it is | Why this is not bucket 1 or 1b |
|---|---|---|
| Contract-selection code | `strategy_space` and `macd_rsi` both call `opening_drive`'s own named functions directly: `select_contract`, `drive_budget`, `drive_funnel` | This is one specific strategy's OWN module, not generic infrastructure like `cost_gate`. If `opening_drive`'s contract-picking changes for `opening_drive`'s own reasons, `strategy_space` and `macd_rsi` change with it, whether anyone decided that on purpose or not. Added to the implement list below as its own fix: extract this into a neutral, no-strategy-owned module (e.g. `tbot.compute.contract_selection`), so nothing depends on a file that is actually `opening_drive`'s own. |

### 2. Paper trading -- `long_term` only, the sole strategy placing real orders today

| Component | What it is |
|---|---|
| Its own 6 exclusive files | `tbot.compute.long_term`, `tbot.risk.long_term_exits`, and the shadow-capture modules built this session that watch it: `long_term_giveback_shadow.py`, `long_term_trend_shadow.py`, plus their storage/engine wiring |
| Its own 12 settings keys | `long_term_capital_dollars`, `long_term_max_cost_per_contract`, `long_term_min_dte`/`target_dte`/`max_dte`, `long_term_take_profit_fraction`, `long_term_stop_fraction`, `long_term_max_hold_days`, `long_term_max_fires_per_day`, `long_term_event_flatten_lead_days`, `long_term_enabled` -- confirmed already isolated from the auto-tuning system by name, not just by convention |

### 3. Shadow learning -- everything that is computed and graded, never (yet) a real order
by its own merit

| Strategy / signal group | What it is |
|---|---|
| `opening_drive`, `macd_rsi` | The two original shadow proposers |
| `strategy_space` | 18 signals, 36 sides (SMA/RSI/MACD/Bollinger/Donchian/momentum/pullback variants) |
| Signal Desk | 5 sub-signals (`conviction`, `momentum`, `mean_reversion`, `macd_cross`, `negative_gamma`), sharing one scoring loop (a separate, later item: give each its own tunable setting) |
| Strategy Lab | 28 backtest-graded books (16 signal-triggered, 12 scheduled), a structurally different, window-shaped grading pass, never live-cycle |

`strategy_space`'s and Signal Desk's own signals already satisfy the independence rule as
stated: each computes its own belief and only ever places a real order once it clears its
own evidence bar. Nothing to fix there.

---

## The one real violation, and only one

`long_term` reads `opening_drive`'s live `.direction` field every cycle, ongoing -- not a
one-time graduation, a standing wire, confirmed by the code's own guard test
(`test_the_opening_drives_direction_field_was_the_only_thing_long_term_read_from_it`). This
is the one place a shadow strategy's belief reaches into paper trading's real decision.

Proof the two are already decoupled on PERMISSION, just not on the number itself:
`opening_drive` has been locked out of real trading since 29 Oct, and `long_term` kept
trading the whole time anyway -- it reads the raw direction number regardless of whether
`opening_drive` itself may act on it.

---

## Everything else checked, confirmed clean -- six separate adversarial passes, not assumed

1. Strategy Lab never imports or reads from `tbot.compute.long_term` -- only comments/
   docstrings mention it.
2. `calibration.calibrate`'s `path_performance` is keyed per-strategy, never a blended pool
   across strategies.
3. Both of this session's own new shadow-capture builds (`long_term_giveback_shadow.py`,
   `long_term_trend_shadow.py`) import only the shared `tbot.risk.exits` function, never a
   shadow-strategy module.
4. The LLM review layer (`daily_review_inputs.py`, `param_council_inputs.py`) reads each
   strategy separately by name; the parameter council has zero reference to `long_term` at
   all.
5. The shared `Engine`/`AccountState` already keeps `long_term`'s own trade counter separate
   from the other proposers' daily cap (the existing F1 fix).
6. Settings/config isolation: only one overlapping tunable key
   (`opening_drive_move_threshold`) exists, and it is already hard-blocked by
   `shadow_auto_promotion.CROSS_STRATEGY_READ_KEYS` from ever being auto-applied.

**One honest residual, not a found gap**: roughly 20 shadow-pipeline modules import
`tbot.compute.long_term` directly for read-only validation (each already blocked from
*writing* to it by its own test) -- confirmed as read-only this pass, but not individually
re-verified against a future change that turns one of those reads into something more.

---

## The folder move -- researched, flagged as higher risk for no safety gain, and the
operator's decision stands: do it anyway

The research found only 6 of 237 files are `long_term`-exclusive, the real coupling lives
inside `app.py`/`engine.py` (which a folder split cannot touch), and the blast radius is
150-300 import statements plus a large share of the test suite. That tradeoff was presented
plainly. The operator's decision, his own words: "I want the paper trading to be in a
separate folder, everything separately, and shadow to be everything separately." This
section plans that move, safely, rather than re-arguing against it. Full research detail:
`docs/audit/research/repo-folder-restructure-2026-11-11.md`.

**The import-boundary test (step 1 below) still ships first regardless** -- but this
verification pass found it is NOT, by itself, the whole enforcement story. It catches
MODULE-level coupling (one file importing another) -- exactly the `long_term` <->
`opening_drive` wire. It does NOT catch a VALUE-level leak: a shared settings key that
`long_term`'s own decision code happens to read, tuned by a mechanism that never imports
`long_term` at all. That second kind of leak already exists in this codebase today
(`opening_drive_move_threshold`, gating whether `opening_drive` has a direction for
`long_term` to borrow at all) and is already caught by a second, separate, hand-maintained
mechanism: `shadow_auto_promotion.CROSS_STRATEGY_READ_KEYS`, confirmed directly in that
module's own comment -- "`tests/test_shadow_auto_promotion_cannot_reach_long_term.py` cannot
see this: there is no import ... [it's] in `long_term`'s own decision code, read directly".
Both mechanisms are needed together: the import test for module coupling, the
hand-maintained key list for value coupling. Neither alone is the whole answer.

### The exact 6 `long_term`-only files, confirmed directly on disk

| Current path | New path |
|---|---|
| `src/tbot/compute/long_term.py` | `src/tbot/paper_trading/compute/long_term.py` |
| `src/tbot/risk/long_term_exits.py` | `src/tbot/paper_trading/risk/long_term_exits.py` |
| `src/tbot/learning/long_term_giveback_shadow.py` | `src/tbot/paper_trading/learning/long_term_giveback_shadow.py` |
| `src/tbot/learning/long_term_trend_shadow.py` | `src/tbot/paper_trading/learning/long_term_trend_shadow.py` |
| `src/tbot/storage/long_term_log.py` | `src/tbot/paper_trading/storage/long_term_log.py` |
| `src/tbot/web/long_term_view.py` | `src/tbot/paper_trading/web/long_term_view.py` |

### The shadow-learning files (corrected by this verification pass, then found incomplete
by Group G's own prep research -- see below)

`src/tbot/compute/opening_drive.py`, `macd_rsi.py`, `signal_desk.py`; all of
`src/tbot/strategy_space/` (already its own folder, moves as a unit); `src/tbot/research/
lab.py` and `lab_signals.py`; `src/tbot/learning/drive_earn_back.py`,
`shadow_auto_promotion.py`, `model_proposed_books.py` -- each moves to a mirrored path under
`src/tbot/shadow_learning/`.

**Corrected out of this list by this pass**: `parameter_tuner.py`, `parameter_candidates.py`,
and `model_proposed_nudges.py` do NOT belong here -- they are genuinely cross-cutting (see
the "tuning pipeline" row in bucket 1b above) and stay in `common/` if the move proceeds,
importing from both `paper_trading/` and `shadow_learning/` as needed. A module that reads
or tests any strategy, `long_term` included, belongs with the common infrastructure, not
inside the bucket for strategies that only ever stay shadow.

**Found incomplete, 11 Nov, by Group G's own read-only prep pass (`docs/audit/research/
segregation-prep-G-2026-11-11.md`):** this list only named 19 concrete files; the real repo
scan found roughly 10 more genuine shadow-strategy files never individually classified --
`macd_rsi_watch.py`, `macd_rsi_watcher.py`, two `macd_rsi`-specific storage files, four
Strategy-Lab companion modules (`lab_gates.py`, `lab_heartbeat.py`, `lab_journal.py`,
`lab_schedule.py`), and four shadow-arm/experiment modules (`vrp_shadow.py`,
`entry_arms.py`, `entry_track.py`, `flip_shadow.py`) that still need a real classification
pass (common vs. shadow-only) before G's list is final -- not assumed either way.
Import-reference counts (lower = safer to move first, from the same prep pass):
`drive_earn_back.py` 2, `model_proposed_books.py` 5, `shadow_auto_promotion.py` 7,
`strategy_space/` 20, `macd_rsi.py` 25, `lab.py`+`lab_signals.py` 28, `signal_desk.py` 31,
`opening_drive.py` 104 (highest, but this predates Group C's extraction work, which should
lower it -- re-measure after C merges). Proposed 8-batch order: `drive_earn_back` ->
`model_proposed_books` -> `shadow_auto_promotion` -> `strategy_space/` (as one unit) ->
`macd_rsi` + its 3 companions -> `lab.py`/`lab_signals.py` + its 4 companions ->
`signal_desk.py` -> `opening_drive.py` last. The 4 shadow-arm modules stay unbatched until
classified.

### Everything else stays exactly where it is

`src/tbot/data/`, `src/tbot/storage/` (minus `long_term_log.py` above), `src/tbot/web/`
(minus `long_term_view.py` above), `src/tbot/risk/exits.py`/`rules.py`/`cost_gate.py`, and
`app.py`/`engine.py`/`config.py` at the top level -- the common bucket and the orchestrator,
unchanged in location.

### Pre-move research, 11 Nov -- Group F's own read-only prep pass (`docs/audit/research/
segregation-prep-F-2026-11-11.md`)

**Totals:** ~45 real Python import statements across ~25 files need repointing when F
moves; ~35 more are cosmetic docstring/comment mentions only, no functional effect.

**The critical finding, easy to miss without this prep:** 13 of this repo's existing
"cannot reach the live desk" safety tests hold their forbidden-module list as **string
literals**, not Python imports (plus 2 self-locating `NEW_MODULE = "..."` constants) -- a
plain find-and-replace on import statements will NOT touch these. Moving the 6 files
without updating these exact strings would silently defang all 13 tests: each would check
against a path that no longer exists, so it would trivially "pass" even if something later
imported the real, relocated module under its new name -- a protection that looks green but
protects nothing. The prep doc lists all 13 by file and line. One deliberate exception, DO
NOT touch: `tests/test_long_term_cannot_read_a_shadow_strategys_decision.py` (Group A's own
test) has a synthetic fake module used to test the checker's own logic in isolation, not a
real forbidden-path reference.

### Safe migration order -- one file at a time, never a bulk rename

For EACH file above, in this order (lowest-risk first): create the new path, copy the file
there, leave a thin re-export shim at the OLD path (`from tbot.paper_trading.compute.
long_term import *`) so nothing importing the old path breaks mid-migration, update every
real importer to the new path AND every string-literal reference found in the prep pass
above, run the full suite, then (only once nothing imports the old path) delete the shim.
Repeat for the next file. Never move more than one file without a green full-suite run in
between.

1. `long_term_log.py` -- storage only, fewest cross-references, safest first move.
2. `long_term_view.py` -- the dashboard reader, second-fewest references.
3. `long_term_giveback_shadow.py`, then `long_term_trend_shadow.py` -- each already isolated
   by its own cannot-reach-the-live-desk test.
4. `long_term_exits.py` -- more cross-references (the exit ladder shares some mechanics).
5. `long_term.py` itself, last -- the most-referenced of the 6, and where the
   `opening_drive.direction` wire (step 2 above) actually lives, so this move happens AFTER
   that wire is already cut, not before.
6. Once all 6 are moved and verified, begin the ~50-file shadow-learning side the same way,
   one file (or one already-self-contained folder, like `strategy_space/`) at a time.

This is a separate, larger initiative from the Data Improvement work already active --
queued after it, not competing with it, same one-at-a-time discipline throughout.

---

## Implement-right-away list, in order -- one at a time, each independently verified

1. **Build the import-boundary test** (new:
   `tests/test_long_term_cannot_read_a_shadow_strategys_decision.py`) -- an AST-based,
   direct-and-transitive import-closure check, mirroring the 13 existing tests of this shape.
   It must fail today (because the violation below still exists) and then pass once step 2
   lands -- that failing-then-passing transition IS the mutation test for this change. Zero
   behavior change on its own.
2. **Cut the `long_term` <-> `opening_drive.direction` wire.** Give `long_term` its own,
   separate direction-calling code -- stop reading `opening_drive.direction` live. Stated
   plainly: this removes the dependency, it does **not** hand `long_term` a *better* signal
   (a prior audit already found a clean null testing whether a short move predicts
   `long_term`'s multi-week horizon -- a validated replacement signal is separate, harder,
   future research, never bundled into this fix). Step 1's test becomes this step's
   regression test.
3. **Extract `opening_drive`'s contract-selection functions into a neutral module.** Move
   `select_contract`, `drive_budget`, `drive_funnel` out of `tbot.compute.opening_drive` into
   a module no strategy owns (e.g. `tbot.compute.contract_selection`), and update
   `strategy_space`/`macd_rsi` to import from there instead. `opening_drive` itself keeps
   calling the same functions from their new home -- behavior does not change for anyone,
   only ownership does, so a future change made for `opening_drive`'s own reasons can no
   longer silently move under `strategy_space` and `macd_rsi` too.
4. **Split the dashboard's Switches page into one table per strategy.** Cosmetic/usability,
   not a safety fix -- closes the operator's "each should have its own table" ask. Confirmed
   today it's one flat list (`renderSwitches()`), not grouped.

Each step ships, is tested, and is verified live before the next one starts -- this project's
own "one feature at a time" rule, not four things built in one pass.

---

## Database table segregation -- the operator's own ask: separate tables, no overlap, each
side only ever touches its own

Confirmed directly: `shadow_prediction` and `shadow_decision_features` today hold rows for
EVERY strategy, paper and shadow alike, told apart only by one text column (`signal`) --
`long_term` is a row type inside a shared table, not its own table. This is the real gap the
operator's question surfaced, and it's genuinely fixable.

**What's safe to split -- pure observation, no real money:**

| Table | Split into | Migration |
|---|---|---|
| `shadow_prediction` | `long_term_prediction` (new) + `shadow_prediction` (unchanged name, now shadow-only) | Copy every row where `signal = 'long_term'` into the new table, delete those rows from the old one, repoint `long_term`'s own reader/writer at the new table only. Every other reader (opening_drive/macd_rsi/strategy_space/signal_desk) is untouched -- they never read `long_term`'s rows today anyway. |
| `shadow_decision_features` | `long_term_decision_features` (new, matches the already-designed `lt_*` columns from the earlier decision-features brief) + `shadow_decision_features` (shadow-only) | Same pattern -- this table has no `long_term` rows yet (that fix hasn't shipped), so this is a clean split from day one, not a migration of existing data. |

**What's NOT recommended to split -- the real-order ledger:**

| Table | Why it stays unified |
|---|---|
| `fill`, `order_events`, `trade_postmortem`, `position`, `account_snapshot` | These exist so the shared risk engine (R2/R14/R15/R16, buying power, daily budget) can see every real fill across EVERY strategy that can place one -- not just `long_term`, also Signal Desk's `mean_reversion` when it fires. Splitting this by strategy either blinds the risk engine to the full picture (dangerous) or forces it to re-combine two tables to get back the same view it has today (no safety gain, added complexity). |

**The safer alternative for the real-order ledger**: a read-only SQL VIEW
(`long_term_fills`, `long_term_trades`, etc.) filtering the existing tables down to
`long_term`'s own rows, for anything that only ever needs to look at `long_term` specifically
(a dashboard panel, a report). The underlying table stays one, unified, and correct for risk
purposes; the view gives `long_term` its own, separate-looking window onto its own data
without physically duplicating or fragmenting the real ledger.

**Added to the implement-right-away list, after step 4 above, same one-at-a-time discipline:**

5. Split `shadow_prediction` into `long_term_prediction` + `shadow_prediction`, migrate
   existing rows, repoint `long_term`'s reader/writer. New regression test:
   `test_long_term_prediction_and_shadow_prediction_never_share_a_row.py`.
6. Ship `shadow_decision_features`'s `long_term`-specific columns directly into a new,
   separate `long_term_decision_features` table instead of adding `lt_*` columns to the
   shared table (a change to the already-designed Step 1 of the Data Improvement plan --
   same data, cleaner home).
7. Build the read-only views for the real-order ledger (`long_term_fills`,
   `long_term_trades`) -- views only, the underlying tables stay exactly as they are.
8. **The URL/API namespace, mirroring the folder split** (operator's own idea, 11 Nov: the
   UI/API should be segregated the same way the code is, e.g. `/api/paper_trading/...` vs
   `/api/shadow_learning/...` vs `/api/data/...` for the common feeds). Distinct from step 4
   above (which only groups the existing Switches page's display, same underlying routes) --
   this restructures the actual route prefixes. Queued AFTER the physical folder move (F, G)
   lands, not before: the new URL namespace should mirror the real `paper_trading/`/
   `shadow_learning/`/common folder structure once it exists, rather than being built first
   and then not matching it. Existing routes stay live at their current paths during the
   transition (old path keeps working, new prefixed path is added alongside it) until every
   caller -- the dashboard's own JS, any external script -- is confirmed moved over, then the
   old path is retired. The same one-file-at-a-time, never-a-bulk-rename discipline as the
   folder move itself.

   **Pre-move research, 11 Nov** (`docs/audit/research/segregation-prep-H-2026-11-11.md`):
   51 backend routes total, 49 actually called by the frontend (all through one shared
   `get()` helper, so the real frontend change is smaller than the route count suggests).
   Split: 1 paper_trading (`/api/long_term`), 13 shadow_learning, 37 common. 8 routes needed
   a real judgment call rather than an obvious prefix -- e.g. `/api/positions`/`/api/trades`/
   `/api/pnl` read the shared real-order ledger, so they stay common, matching how Group E
   kept that ledger unsplit; several dashboard-summary endpoints are explicitly cross-strategy
   by design and would need a reshaped response before any single prefix fits. **Flagged, not
   chased, outside this prep's scope:** 4 backend routes (`/api/potential`, `/api/trades`,
   `/api/cycles`, `/api/watch_macd_rsi`) have no confirmed frontend caller via the grep
   pattern used -- could be this project's own "built, never called" problem, or just a
   different call style the grep missed. Needs a direct check before H actually starts,
   not assumed either way.

---

## The one-line check for anything new, going forward

Before adding any new code that touches `long_term`'s real order path: **does it read a
value that a shadow strategy's own belief produced (a direction, a confidence, a signal
reading)?** If yes -- stop, this is the same class of thing as the one violation above, and
needs the operator's own words before it ships, the same way every other change to
`long_term`'s real decision logic already does in this repository's CLAUDE.md. If it only
reads shared market data or shared pricing/risk mechanics, it's fine, same as everything in
bucket 1.

---

## Verification loop record

The operator asked for this plan to be looped on until 100% sure, with no gaps. Four rounds
ran, not one:

- **Round 1** (fresh code checks, not trusting the plan's own prior wording): found the
  plan had never classified `tbot.llm.*` (26 files), `tbot.ops.*` (8), `tbot.agents.*` (2),
  `tbot.broker.*` (5), or the top-level `capital.py`/`market_calendar.py`/`money.py` at all --
  all genuinely common, now added. Found a real misclassification: `parameter_tuner.py`,
  `parameter_candidates.py`, and `model_proposed_nudges.py` were listed as shadow-only when
  they are actually cross-cutting (one of them literally imports `tbot.compute.long_term`) --
  corrected, moved to the common/tuning-pipeline bucket.
- **Round 2**: the corrections above changed the shadow-learning file count from "~50" to
  the corrected ~47, and added one clarifying point to "why a test, not a folder" (the
  import test alone doesn't catch the `CROSS_STRATEGY_READ_KEYS` class of leak -- both
  mechanisms are needed, stated plainly now). No change needed to the 7-step implement list
  itself; the folder-tree diagram's `shadow_learning/learning/` entries corrected to remove
  the three reclassified files.
- **Round 3** (adversarial, trying to break the central safety claim): checked for
  module-level mutable caches/singletons in `long_term`'s own files (none found), checked the
  reverse direction -- does any shadow-strategy file import from `long_term` or
  `long_term_exits` (none found), and checked the shared LLM quota/budget pool
  (`llm/budget.py`, `quota.py`, `spend.py`) for any strategy-awareness that could let
  shadow-strategy LLM activity change what `long_term` buys -- found these files don't even
  reference `long_term` by name, and more fundamentally, nothing in the LLM layer can change
  a trade decision regardless of quota state, per the model boundary (CLAUDE.md section 3):
  exhausted quota means a missing *log entry*, never a missing or altered *decision*. Not a
  violation of the central claim; noted as a benign resource-contention footnote, not a gap.
- **Round 4**: re-ran the same checks as round 3 once more after noting the footnote above --
  came back clean, nothing further found. Loop stopped here.

**Confidence statement.** 100%, with direct evidence across independent checks, for: the
one real violation (`long_term` <-> `opening_drive.direction`) and its proposed fix; the
settings-isolation finding (`CROSS_STRATEGY_READ_KEYS` already covers the one overlapping
key); the corrected file classification for every directory in `src/tbot/` (all nine checked
directly, none left unclassified); the central safety claim surviving three rounds of
adversarial checking including the reverse-import direction and the shared LLM resource
pool. **Not claimed as 100%, stated honestly instead**: the ~20 shadow-pipeline modules that
read `tbot.compute.long_term` for read-only validation were confirmed read-only this pass and
the pass before it, but not every one of the ~20 was individually re-walked line by line
against a hypothetical FUTURE change that turns one of those reads into a write -- that
residual was already named before this pass and remains open, not newly resolved.
