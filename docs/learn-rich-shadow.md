# LEARN-RICH-SHADOW: the learning loop is no longer silent on the days the bot refuses most

Status: built and tested on `worktree-learn-rich-shadow` (base `base_tsla` b33e3ca). **RECORD-ONLY.**
It places no order, builds no intent, imports no broker, adds no request to any venue and
moves no decision, price, size or refusal. It collects evidence and **claims nothing**: below
the 30-observation floor nothing adapts and nothing is reported as a finding.

## 1. The problem, measured (14 Oct 2026)

The operator, on paper money: "You need to find the ways to trade and make money or learn
from it ... fast forward the trading activity, to learn more things. That didn't happen."

* `shadow_prediction` had **zero** rows for 14 Oct (newest `market_date` 2026-10-13;
  `exit_shadow` the same; `/api/shadow` `last_recorded_age_s` about 80,000).
* Cause, traced: `learning.shadow.record_forward_cycle` records `result.priced_candidates`,
  which `Engine.tick` appends to inside its loop over the intents the proposer **produced**.
  On a cycle where the opening drive fired and the rich-expiry skip removed every contract
  (75+ consecutive cycles that day, about 1,060 contracts reaching that stage) the proposer
  returned no intent, `priced_candidates` was empty and nothing was recorded. The learning
  loop sat downstream of the very filter that refuses, so on the days the bot refused most it
  learned least.
* The question nobody can answer while the filter hides the contracts: for a one-hour scalp,
  do contracts that read RICH (premium over the 21-day realised baseline above the drive's
  band) lose more than in-band ones?

## 2. What it does

On a cycle where the opening drive **fired** and `select_contract` returned **no contract**
(and the funnel agrees that nothing survived), it records the top `shadow_loop_top_n` (5)
contracts that pass **every drive stage except the rich-expiry skip** (window, decay, side,
open, delta, liquidity, budget, offered/priced, cost gate, held, cool-off), ranked as the
drive ranks (nearest expiry, then highest |delta|, ties on the symbol: the drive's own
`max(..., key=(abs(delta), occ_symbol))`), each at the limit the drive would have offered
(`reprice` then `entry_limit(..., max_cost=budget)`, the lines the real pick goes through
three screens below), as rows of the **same** `shadow_prediction` table through the **same**
writer (`storage.shadow.record_shadow_candidate`), so the existing resolver
(`resolve_due`: exit at the end of the hold or the session flatten, whichever is first,
sold at the **bid**, point-in-time on the recorded book) grades them with no new grading
code.

Each row is tagged so no report can confuse it with anything the bot proposed:

| column | value |
|---|---|
| `signal` | `opening_drive_rich_lifted` (never `opening_drive`) |
| `risk_allowed` | 0 |
| `refusing_rule` | `RICH_SKIP` (a name nothing in `tbot.risk` can emit; a test holds that) |
| `entry_price` | the drive's own limit, `quantity` the ladder's size for the level |
| `rank` | 1-based position among the **priceable** lifted contracts, in the drive's order |

What is **not** recorded (stated, not hidden): a cycle where the drive bought something (the
survivors were not empty), a cycle where the drive did not fire, a book refused whole by
`book_refusal` (it was not today's), a contract the drive could not have priced
(`reprice`/`entry_limit` returned `None`, or NaN: counted as `unpriced`, never given a number),
and a cycle on which the ladder sizes the order to nothing.

### Premium and band: where they live, and why

The expiry's premium over realised and the drive's band are in a **sibling table,
`shadow_prediction_context`** (`CREATE TABLE IF NOT EXISTS` in `schema.sql`, joined on the
prediction's own `(cycle_at, occ_symbol)` UTC key), written by the **same function** and in
the same lock (`record_shadow_candidate(..., context=...)`), only when the prediction itself
was written. `rich_premium` (NULL when the surface gave none, never 0.0), `rich_band`,
`richness`, `limit_basis` (`recorded` or `shifted`: a modelled limit is never quoted as a
recorded one) and `limit_shift`.

Why not columns on `shadow_prediction`: the migration path exists (`_add_column`), but that
table is the one the whole learning record is read from; an `ALTER` plus a version bump would
sit on the hot path of every other signal, and the dashboard process and `shadow_report.py`
may open a ledger a different build wrote. A sibling table changes no statement the existing
writer runs (a test holds that an annotation that cannot be written never costs the
prediction), needs no `SCHEMA_VERSION` bump (the `capital_event` precedent) and can annotate
any signal's row later without touching the hot table. It is local disk only, like the table
it describes; it is not on `LEDGER_TABLES`, as `shadow_prediction` is not.

## 3. Writer, reader, restart (CLAUDE.md "upstream and downstream")

* **Writer.** `app._stage_rich_lifted`, called from `_opening_drive_intents` after the
  refusal sentence and the chip are built and before the (still empty) return, on the 60-second
  cycle on which the drive fired. It parks one `RichLiftedBatch` on `state.rich_lifted`
  (cleared at the top of every drive read; stamped with the cycle's clock). After the tick,
  `Application._record_shadow_loop` (the same place the real candidates are written, after
  them) calls `learning.shadow.record_rich_lifted`, which writes through
  `record_shadow_candidate`. The staging is wrapped; the recorder never raises; neither can
  cost a cycle. Order is held by an AST test: select, then funnel, then stage; real
  candidates, then lifted, then grading.
* **Reader.** `/api/shadow` serves a `rich_lifted` block **beside**, never inside,
  `by_signal`; the Top picks panel draws it on its own line (`renderShadow`, held by a
  page-harness test); `scripts/shadow_report.py` prints it as its own block marked
  COUNTERFACTUAL with rows per market date; `resolve_due` grades it.
* **Restart.** Rows and context are on disk; resolution resumes from `pending_predictions`;
  the per-day ceiling is counted **from the table** (so a restart does not reset it); a replay
  of a cycle already on disk is an update of its row and disturbs no resolution (tested across
  a real close and re-open of the file). The staged batch lives in process memory for one
  cycle (a restart loses at most the cycle in flight). The recorder's counters are in-process,
  reset by a restart, and the page says so.
* **Per venue.** Nothing consumes it per venue: it uses only the cycle's own chain
  (`spot_source` is stored on every row) and adds no request to any venue. It records on any
  profile; on a prod profile `drive_rich_band` pins the shared +5 line, so the band stored is
  the one that decided.

## 4. Bounds, switches, rollback

* Per cycle: `shadow_loop_top_n` (5) rows. Per Eastern market date: `shadow_rich_lifted_max_rows_per_day`
  (600) NEW rows (read from the table; an update of a held row is not new; the day is the
  market's, not UTC's: a 21:34 ET cycle is still that day).
* **Default ON** with `shadow_rich_lifted_enabled` (record-only features ship ON). A NEW key on
  purpose: a stale settings row cannot outrank it. `shadow_loop_enabled` false turns this off
  with the rest of the loop. The Switches page shows the row with its description.
* Rollback needs no deploy: `shadow_rich_lifted_enabled` false (or
  `TBOT_SHADOW_RICH_LIFTED_ENABLED=false`) and a restart. Rows already written stay and are still
  graded.
* No clear-by-name step is needed at deployment (new keys, no old row).

## 5. Every reader of `shadow_prediction`, and what each does with the counterfactual

`tests/test_learn_rich_shadow.py::test_a_new_reader_of_shadow_prediction_decided_nothing_about_the_lifted_rows`
lists the files that read the table and **fails the build** for a new one until its author
decides; the learning that adapts (`learning/calibration`, lessons, learned rates, the
reading prior) was checked and does **not** read it (the same test asserts that).

| reader | how it treats `opening_drive_rich_lifted` | held by |
|---|---|---|
| `storage.shadow.graded_by_signal` | groups by signal: its own entry; the `opening_drive` record is byte-identical with and without it | `..._leaked_into_the_opening_drive_shadow_statistics` |
| `/api/shadow` `by_signal` | **excluded by name**; served in `rich_lifted` instead | same |
| `/api/shadow` `refused_by_risk` | excluded by name (a skip is not a risk rule) | same, mutants M11 |
| `/api/shadow` `last_recorded_*` | excludes it (the age of the newest REAL candidate); the block has its own | same, mutant M12 |
| `/api/shadow` `excluded_rows` | the drive's signals only | same |
| `/api/shadow` waiting/due/overdue | **includes** it: it is the grader's queue, and these rows are graded by it | `..._never_queued_for_the_grader` |
| `scripts/shadow_report.py` | per-signal block of its own, COUNTERFACTUAL banner, rows per market date, `INSUFFICIENT` below the floor; `--signal opening_drive` never shows it | same |
| `pending_predictions` / `resolve_due` | grade it (intended) | resolution tests |
| `normalise_prediction_timestamps` | signal-agnostic (restamps to UTC) | existing |
| calibration / lessons / learned rate / reading prior | do not read the table | the inventory test |

Floor and independence: `n` (rows), `sessions` (market dates), `effective_n` (non-overlapping
hold windows) are served together; the verdict is `insufficient` below 30 windows with **no
win/loss split on the wire**, never a finding (tested at 5 windows of 40 rows and at 36).

## 6. Evidence: what it writes on the 14 Oct 10:47 ET recorded book

(619 rows, spot 368.88, paper defaults: band +9, one-hour entry horizon, budget $137.95,
the 21-day realised baseline 29.3% as in the operator-visible figure; read-only copy; harness
outside the repo.) `select_contract` returns `None` on both sides. Funnel: "0 left after the
rich-expiry skip (607 reached it; least rich: 19 Oct is +9.8 pts over realised, the band is
+9)"; **7** calls and **5** puts pass every other stage.

Calls (drive up), 5 of 7 written (all `recorded` limits; each "only the skip refused" per
`DriveFilter.refusals`):

| rank | contract | DTE | delta | bid/ask | limit | theta/day | spread | friction | premium |
|---|---|---|---|---|---|---|---|---|---|
| 1 | TSLA261016C00385000 | 2 | +0.157 | 1.20/1.21 | 1.21 | 65% | 0.8% | $1.00 | +11.6 |
| 2 | TSLA261016C00387500 | 2 | +0.124 | 0.90/0.91 | 0.91 | 70% | 1.1% | $1.00 | +11.6 |
| 3 | TSLA261016C00390000 | 2 | +0.098 | 0.68/0.69 | 0.69 | 75% | 1.5% | $1.00 | +11.6 |
| 4 | TSLA261019C00387500 | 5 | +0.154 | 1.31/1.33 | 1.33 | 29% | 1.5% | $2.00 | +9.8 |
| 5 | TSLA261019C00390000 | 5 | +0.124 | 1.02/1.04 | 1.04 | 32% | 1.9% | $2.00 | +9.8 |

Puts (drive down), 5 of 5 written: `TSLA261016P00352500` 1.09 (-0.136), `...P00350000` 0.82,
`...P00347500` 0.63, `TSLA261019P00350000` 1.15, `TSLA261023P00325000` 1.34 (DTE 9, premium
+22.7). All inside the $3.00 friction ceiling and the 130%-a-day decay ceiling.

They resolve against a later recorded cycle in
`test_the_lifted_rows_were_graded_at_the_wrong_instant` (a fabricated later book: graded at the
bid, at the earlier of the hold and the flatten).

## 7. Proof that nothing a trading path reads moved

* **AST diff against b33e3ca** (`ast.dump` of every top-level def and class method):
  `select_contract`, `DriveFilter` and every method of it, `_is_rich`, `STAGES`, `RULE_OF`,
  `read_drive`, `book_refusal`, `lab_budget`, `drive_budget` are **unchanged**. Changed in
  `opening_drive.py`: `DriveFunnel` (one trailing field with a default: `rich_alone`),
  `drive_funnel` (one keyword in its return), `__all__`; added `rank_like_the_drive`. In
  `learning/shadow.py`: `record_forward_cycle` and every other existing def are unchanged
  (additions and `__all__` only); `storage/shadow.py` gains `candidate_columns` (the contract
  columns with `vega_known` / `iv_known` applied, one function for the new writer rather
  than a second copy of the long call) and the optional `context` argument. In
  `app.py`: `_opening_drive_intents` (two statements added: the clear at the top, the call
  before the empty return), `Application._record_shadow_loop` (a guarded block); added
  `_stage_rich_lifted`. The only deleted lines in those two files are an import widened and
  the funnel's return line.
* **Differential, base against head, over seeded surfaces**: see section 8.
* `tests/test_the_drive_selection_was_unchanged_by_the_funnel.py` (1,200 frozen picks from
  43f05cf) and the funnel tests pass unchanged.
* The drive's real proposer with the switch ON, OFF and with the staging forced to raise buys
  the same intents (compared whole), writes the same sentence and the same chip
  (`test_the_recorder_changed_what_the_drive_bought`).

## 8. Results

### Tests

`tests/test_learn_rich_shadow.py`: 26 tests, all named after the mistake they prevent
(`test_the_shadow_loop_wrote_nothing_on_a_day_the_rich_skip_removed_every_contract`,
`test_a_lifted_candidate_was_recorded_as_an_order_the_bot_placed`,
`test_the_rich_lifted_rows_leaked_into_the_opening_drive_shadow_statistics`,
`test_a_restart_duplicated_the_lifted_rows`, `test_the_recorder_changed_what_the_drive_bought`,
`test_a_recorder_failure_stopped_the_cycle`, `test_the_daily_row_ceiling`,
`test_the_lifted_rows_were_graded_at_the_wrong_instant`, and the rest). The seeded-surface test
runs 2,700 surfaces (15 recorded chains x calls and puts x 90 seeds).

### Differentials (outside pytest, scratch HOME, no network)

* **Base b33e3ca `opening_drive.py` against head, 3,600 seeded surfaces** (15 recorded chains x
  calls and puts x 120 seeds; seeded volatility surface with absent / FAIR / RICH expiries,
  budget, decay horizon, rich band, offered price, held set): the pick is the same on
  3,600 of 3,600; the exact sequence of contracts `offered` was asked about is the same on
  3,600 of 3,600 (selection and funnel); the funnel (both sentences, stage counts, survivors,
  alone items, first-zero, detail strings) is the same on 3,600 of 3,600. 2,411 picks, 1,189
  empty selections, of which 606 had at least one contract refused by the skip alone (the
  rows the recorder would write).
* **The real proposer, switch OFF / ON / staging forced to raise, 240 seeded cases** (the
  Cboe capture; realised volatility calm / none / random walk, side, budget share, entry
  horizon, cost tier, rich band, top-N): the drive's intents (whole), the cycle's drive errors
  and the chip's sentence are identical across the three on 240 of 240; the drive bought on
  56 and bought nothing on 184; rows were staged on 106 cases with the switch ON and on none
  with it OFF.

### Mutation testing (27 minimal edits, each restored with `git checkout --` and the file's
sha256 compared; the harness is outside the repo)

All 27 are killed by the file. Three survived the first pass and the tests were then
strengthened: M01 (tie-break on the symbol reversed: killed by
`test_a_lifted_tie_was_broken_the_other_way_from_the_drive`), M22 (candidates priced in book
order: killed by `test_the_staged_rows_were_not_in_the_drives_order`, on puts, where a symbol
sort and the drive's order are opposite), M25 (the recorder counters' "since this process
started" disclosure dropped from the page: killed by the same page test).

| mutant | killed by |
|---|---|
| M01 tie-break on the symbol reversed | `test_a_lifted_tie_was_broken_the_other_way_from_the_drive` |
| M02 highest delta across expiries | `test_the_lifted_rank_one_was_not_what_the_drive_would_pick` |
| M03 `rich_alone` = everything the skip removed | `test_the_lifted_rank_one_was_not_what_the_drive_would_pick` |
| M04 counterfactual is risk-allowed | `test_the_shadow_loop_wrote_nothing_on_a_day_the_rich_skip_removed_every_contract` |
| M05 no refusing rule | same |
| M06 written under `opening_drive` (blended) | same |
| M07 ceiling off by one | `test_the_daily_row_ceiling` |
| M08 replay of a held row blocked at the ceiling | `test_the_daily_row_ceiling` |
| M09 writer ignores `shadow_loop_top_n` | `test_the_daily_row_ceiling` |
| M10 an unpriceable contract recorded | `test_an_unpriced_lifted_contract_was_recorded_at_an_invented_price` |
| M11 skip counted as a risk refusal | `test_the_rich_lifted_rows_leaked_into_the_opening_drive_shadow_statistics` |
| M12 last-recorded moved by a counterfactual | same |
| M13 counterfactual a row of `by_signal` | same |
| M14 a batch from another cycle written | `test_a_batch_from_another_cycle_was_written` |
| M15 batch not cleared at the top of the drive read | `test_the_recorder_changed_what_the_drive_bought` |
| M16 funnel that disagrees with the selection recorded | `test_a_funnel_that_disagreed_with_the_selection_was_recorded` |
| M17 a recorder failure propagates | `test_a_recorder_failure_stopped_the_cycle` |
| M18 context never written | `test_a_restart_duplicated_the_lifted_rows` |
| M19 graded at cycle + hold, past the flatten | `test_the_lifted_rows_were_graded_at_the_wrong_instant` |
| M20 the day is the UTC date | `test_the_ceiling_counted_utc_days` |
| M21 absent premium stored as 0.0 | `test_an_unpriced_lifted_contract_was_recorded_at_an_invented_price` |
| M22 candidates in book order | `test_the_staged_rows_were_not_in_the_drives_order` |
| M23 switch ignored | `test_the_switches_were_ignored` |
| M24 report block not marked COUNTERFACTUAL | `test_the_rich_lifted_rows_leaked_into_the_opening_drive_shadow_statistics` |
| M25 page drops the counters' disclosure | `test_the_rich_lifted_block_had_no_reader_in_the_page` |
| M26 ships OFF | `test_the_shadow_loop_wrote_nothing_on_a_day_the_rich_skip_removed_every_contract` |
| M27 staged limit not under the drive's budget | `test_a_staged_limit_was_over_the_budget_the_drive_would_have_refused_it_at` |

### Suite

`ruff check src tests scripts` passes. The focused job (every test that walks `src/`, the
shadow / opening-drive / drive-next-best / drive-trigger / api / dashboard / switches / mirror /
schema / config tests, the dead-symbol guard, the endpoint-has-a-reader guard and the
no-contract-reason test: 150 files) is reported in `HANDOFF-REPORT.md`. **The full suite is
the merge gate's job and was not run here.**


## 9. Not claimed, not verified

* **No finding about rich contracts.** This only collects the evidence; a statistic below 30
  independent windows is insufficient. The 600-row day ceiling and the hour-long holds mean one
  refused day is a handful of windows, not thirty; the page says `n of 30`.
* **The comparison group is not recorded with a premium.** The bot's own `opening_drive` rows
  carry no premium (their expiry is recorded, and the surface of that cycle can be rebuilt from
  the option book). The sibling table can annotate them; that is a follow-up and is not built
  here. The recorder also does not record rich contracts on a cycle where the drive bought a
  farther, in-band expiry (the spec's trigger is "the selection returned none").
* Not run against the live ledger or any live process; nothing was restarted or merged. The
  full suite is the merge gate's job; this build ran ruff and the focused job listed in the
  hand-off report.
* Fills are not modelled beyond the resolver's: entry at the drive's limit, exit at the
  recorded bid; before fees; no partial fill, no queue. They are not fills.
