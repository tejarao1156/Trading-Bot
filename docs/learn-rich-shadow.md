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

---

# Round 2: the ARMS (what the cost gate and the spread rule hide)

Status: built on top of 785a459, which is unchanged in behaviour (additions only). **RECORD-ONLY.**
It claims **nothing** about which contract type is better: it collects one graded observation per
arm per session toward the 30-session floor.

## 10. The problem, measured

`docs/audit/research/arms-replay-2026-10-14.md` (a read-only replay of 12 recorded fire sessions):
a $330 cap and unbounded delta bought the **same contract as the drive in 9 of 9 sessions**. What
decides the buy is the $3.00 friction ceiling (R6 / the cost gate: the $12 quick-profit tier over
multiple 4) plus the 5% spread rule (R3's `max_spread_fraction`), not the dollar cap: under the
ceiling a 5-9 DTE contract was eligible in 2 of 12 fire sessions and a 10+ DTE contract in 0 of 12
(60 and 90 eligible without it). The drive only ever sees far-OTM 1-2 DTE tickets (median |delta|
0.13, cost $81, decay 67% of premium a day). The operator wants to find the other deals; moving the
live ceiling is his section-4 decision and has **not** been made, so the evidence is collected
without moving it.

## 11. What it does

At the **first cycle on which the drive FIRES in a session, for a direction** (right C for up, P
for down), whether or not it buys anything, one shadow row per arm per `(market_date, right)`:

| arm | the contract |
|---|---|
| N0 | the nearest legal expiry (DTE >= 1, <= `max_dte`) that has a candidate, the highest \|delta\| inside the delta band |
| L1 | the same rule on the nearest expiry with 5-9 DTE |
| L2 | the same rule on the nearest expiry with >= 10 DTE |

**Lifted** (and recorded when the contract would have failed them): the cost gate (R6's friction
line), the spread rule (R3's predicate `passes_liquidity` with only its `max_spread_fraction` term
removed: a two-sided quote, the premium floor and the open-interest floor still bind) and the
rich-expiry skip. **Kept**, as the `DriveFilter`'s own named tests: the expiry window, the decay
ceiling, the side, the quote-after-open check, the delta band, the budget at the ask and at the
offered price, the held exclusion and the re-buy cool-off. (The brief lists the rich skip neither
as kept nor as lifted but asks for `RICH_SKIP` as a label, so it is lifted: stated, not hidden.)

Each row: signal `opening_drive_arm_N0` / `_L1` / `_L2`, `risk_allowed` 0, `refusing_rule` =
the lifted stages it would have failed, `;`-joined in the order `COST_GATE`, `SPREAD`,
`RICH_SKIP`, or `NONE` when it passes them all (then it is the kind of pick the drive itself
takes), `entry_price` the drive's own limit (`reprice` then `entry_limit(..., max_cost=budget)`,
the same pure functions: a contract the drive could not price is skipped and counted
`unpriced`, never given a number), `quantity` the ladder's size. Graded by the same
`resolve_due` at the same hold (the earlier of the hold and the flatten, at the recorded bid,
point-in-time). If an arm's contract is the one the drive selected, or another arm's, it is still
recorded under each arm, tagged `same_as` (`N0`, `L1`, ..., `DRIVE`: the contract
`select_contract` returned that cycle, which is what the drive proposes; an R-rule may still
refuse the order downstream).

### Where the measurements live, and two design facts to know

* **`shadow_arm_session`** (a new sibling table, `CREATE TABLE IF NOT EXISTS`, no ALTER, no
  version bump, composite natural key so the mirror's BIGSERIAL count is unchanged): arm, DTE,
  |delta|, cost (limit x 100), spread dollars and spread / mid, friction dollars, the expiry's
  premium over realised and the drive's band, the stages failed, `same_as`, the fire move, the
  limit basis and the **true** cycle instant. Its primary key **is** the session key
  `(market_date, signal, right)`: it is claimed first, in the same lock as the prediction, so a
  restart on the same session, or a loop that fires seventy-five times, writes one row, not
  seventy-five (the independent unit is the SESSION). It is a separate table, not a unique index
  on `shadow_prediction`, because that table's key cannot be widened without a rebuild and it
  holds many rows per signal per day.
* **The prediction's `cycle_at` is the cycle's instant plus 1, 2 or 3 microseconds (N0, L1,
  L2).** `shadow_prediction` is unique on `(cycle_at, occ_symbol)`; two arms (or an arm and the
  drive's own candidate row, which `record_forward_cycle` writes at the cycle's own instant)
  routinely name the same contract on the same cycle, and the label is the point. The offset is
  deterministic (a replay writes the same instants), far below anything a reader resolves, and
  the true instant is in the session row. This is the one place the round deviates from
  "idempotent on `(cycle_at, occ_symbol)`" as written: it is idempotent on that key **and** on the
  session key.

### Once per session

The drive fires on every cycle of a morning; one session is one observation. The stager
(`app._stage_arms`) looks once per `(market date, direction)` per process
(`state.arm_sessions_done`; marked only after a batch was built), and the table's own key makes
a restart write once. "First cycle the drive fires" is the first firing cycle that reaches the
selection (a fire the data-quality or confidence gate refused before pricing is not a look); an
arm with no priceable contract that cycle is **missing** for the session (counted, shown), not
retried on a later cycle. After a process restart a session's arm that had nothing earlier may
take a later cycle's contract: stated, not claimed away.

### Bounds, switches

`shadow_arms_enabled` (default ON, a new key); `shadow_arms_max_rows_per_day` (default **6**:
3 arms x 2 directions, the most the session key can ever write in a day; a stated backstop,
read from the table). `shadow_loop_enabled` false turns the arms off with the rest of the loop.
Rollback needs no deploy: `shadow_arms_enabled` false (or `TBOT_SHADOW_ARMS_ENABLED=false`) and a
restart; rows already written stay and are graded. A cycle never raises: the stager and the
writer are wrapped, failures are logged once per cause and counted in `ArmStats`.

## 12. Writer, reader, restart

* **Writer.** `app._stage_arms`, called from `_opening_drive_intents` right after
  `select_contract` (whether or not it found anything) on the 60-second cycle of the first fire;
  parks one `ArmBatch` on `state.arms` (cleared at the top of every drive read, stamped with the
  cycle's clock). After the tick `Application._record_shadow_loop` writes it through
  `learning.shadow.record_arm_batch` -> `record_shadow_candidate`, after the real candidates and
  the rich-lifted rows and before the grading (AST-held order).
* **Reader.** `/api/shadow` `arms` block (one entry per arm, rows, market dates, last recorded,
  and a `result` read against the SESSION floor: `min(sessions, non-overlapping windows)`; below
  30 it is `insufficient` with **no** win/loss split on the wire); the Top picks panel draws one
  line per arm and the recorder's counters (labelled as this process's);
  `scripts/shadow_report.py` prints each arm as its own `ARM / COUNTERFACTUAL` block with the
  per-row measurements.
* **Restart.** Rows and session rows are on disk; resolution resumes; the session key and the
  day ceiling are read from the table; the staged batch lives one cycle in memory, the
  looked-at set and the counters are in-process (reset by a restart, said so on the page).
* **Per venue.** Nothing is per venue: only the cycle's own chain, no request to any venue
  (`spot_source` is stored on each row). Records on any profile; on a prod profile
  `drive_rich_band` pins the shared +5 line and the cost-gate constants are the prod ones, so
  what is labelled is what that profile's drive would have been refused by.

## 13. Every reader of `shadow_prediction`, extended

| reader | how it treats the three arm signals | held by |
|---|---|---|
| `graded_by_signal` | each arm its own entry; the `opening_drive` record is byte-identical with them present | `test_an_arm_row_leaked_into_the_opening_drive_statistics` |
| `/api/shadow` `by_signal`, `refused_by_risk`, `last_recorded_*`, `excluded_rows` | excluded **by name** (`COUNTERFACTUAL_SIGNALS`) | same |
| `/api/shadow` `arms` | a block of its own, read on sessions, `insufficient` below 30, no split | `test_an_arm_read_as_measured_before_thirty_sessions` |
| `scripts/shadow_report.py` | its own `ARM / COUNTERFACTUAL` block, INSUFFICIENT gate; `--signal opening_drive` never shows it | same as the first |
| calibration / lessons / learned rates / reading prior | do not read the table | the round-1 inventory test, extended to the new names |

## 14. Evidence: the arms on the 14 Oct 10:47 ET recorded book (shipped config)

Same read-only copy (619 rows, spot 368.88): cost ceiling $3.00 ($12 tier over multiple 4),
spread rule 5%, band +9, one-hour entry horizon, the drive's budget **$137.95** (the 13 Oct
figure; the budget the live process held at 10:47 on the 14th was not recorded in the copy),
realised 29.3%. `select_contract` returns None on both sides (the rich skip). 7 call and 5 put
candidates were priceable.

| side | arm | contract | DTE | \|delta\| | bid/ask | limit = cost | spread $ (of mid) | friction | decay/day | premium | stages failed |
|---|---|---|---|---|---|---|---|---|---|---|---|
| call | N0 | TSLA261016C00385000 | 2 | 0.157 | 1.20/1.21 | $121 | $1.00 (0.8%) | $1.00 | 65% | +11.6 | RICH_SKIP |
| call | L1 | TSLA261019C00387500 | 5 | 0.154 | 1.31/1.33 | $133 | $2.00 (1.5%) | $2.00 | 29% | +9.8 | RICH_SKIP |
| call | L2 | none priceable inside $137.95 | | | | | | | | | |
| put | N0 | TSLA261016P00352500 | 2 | 0.136 | 1.07/1.09 | $109 | $2.00 (1.9%) | $2.00 | 66% | +11.6 | RICH_SKIP |
| put | L1 | TSLA261019P00350000 | 5 | 0.129 | 1.12/1.15 | $115 | $3.00 (2.6%) | $3.00 | 30% | +9.8 | RICH_SKIP |
| put | L2 | none priceable inside $137.95 | | | | | | | | | |

At the shipped budget every arm that exists is refused by the rich skip **only**: at $137.95
the friction ceiling did not bind on this book (the 19 Oct put sits exactly at it). It binds
as soon as the budget is wider, which is the study's finding. The same book at a $250 budget
(sensitivity, not the shipped config): calls N0 `TSLA261016C00380000` $209, friction $4.00
(`COST_GATE;RICH_SKIP`), L1 `TSLA261019C00382500` 5 DTE $218, friction $7.00 (3.3% of mid)
(`COST_GATE;RICH_SKIP`), L2 `TSLA261030C00420000` 16 DTE $234, friction $9.00 (3.9%)
(`COST_GATE;RICH_SKIP`); puts N0 `TSLA261016P00360000` $250, friction $4.00, L1
`TSLA261019P00355000` $193, friction $7.00, L2 `TSLA261030P00325000` 16 DTE $216, friction
$13.00 (6.2% of mid: `COST_GATE;SPREAD;RICH_SKIP`).

**Against the brief's expectation** ("N0 = the $81 2-DTE put; L1 a 5 DTE contract with friction
around $6"): the study's $81 350P is the 09:31 entry snapshot of 14 Oct, not this 10:47 book. At
10:47 the highest-|delta| 2-DTE put inside $137.95 is the $109 352.5P (the 350P is the third-ranked
put); the L1 friction of about $6 is at the study's $250/$330 caps, where this book gives $7.00
(call) and $7.00 (put). Different book, different cap; not a disagreement about the rule.

## 15. Round 2 results

* **Tests** `tests/test_learn_arms_shadow.py`: 24 tests, named after the mistakes
  (`test_the_friction_ceiling_hid_every_longer_dated_contract_from_the_record`,
  `test_an_arm_was_recorded_every_cycle_not_once_per_session`,
  `test_an_arm_row_leaked_into_the_opening_drive_statistics`,
  `test_an_arm_was_priced_at_a_different_limit_than_the_drive_would_use`,
  `test_a_longer_dated_arm_took_a_zero_dte_expiry`,
  `test_the_arm_recorder_changed_what_the_drive_bought`, `test_a_restart_wrote_the_arm_twice`,
  and the rest). The seeded-surface tests run 2,700 and 2,100 surfaces.
* **AST against b33e3ca**: `select_contract`, `DriveFilter` and all its methods, `_is_rich`,
  `STAGES`, `RULE_OF` are byte-identical; round 2 adds `arm_picks`, `ArmPick`, `ArmCandidate`,
  `ArmResult` and the constants to `opening_drive.py`, `_stage_arms` and one statement each to
  `_opening_drive_intents` (the call after the selection; the clear at the top) and
  `_record_shadow_loop` in `app.py`; `learning/shadow.py` only adds; `storage/shadow.py` adds, and
  `record_shadow_candidate` gains one optional `arm_context` argument whose default (`None`)
  leaves every statement it ran as it was (the slot claim and its release are inside `if
  arm_context is not None` / `if claimed`).
* **Differentials** (outside pytest, scratch HOME, no network): base against head over 3,600
  seeded surfaces: same pick, same `offered` call sequence and same funnel on 3,600/3,600; the
  real proposer with the recorder (rich-lifted and arms) OFF / ON / forced to raise over 300
  seeded cases: intents, errors and chip identical on 300/300, arms staged on all 300 with it ON
  and none with it OFF; the drive bought on 65 and nothing on 235.
* **Mutants**: 30 new, **30 killed**; round 1's 27 re-run, **27 killed** (each minimal edit
  restored with `git checkout --` and sha256-compared). Three arm mutants survived the first
  pass and the tests were strengthened: A01 (window stage dropped: the arm ranges already exclude
  0 DTE, so a `max_dte` test was added), A14 (session slot returns True: a writer-level
  double-write test), A30 (the drive's contract not tagged `DRIVE` through the real proposer).

| mutant | killed by |
|---|---|
| A01 window stage dropped | `test_an_arm_took_an_expiry_beyond_the_drives_window` |
| A02 L1 reaches 12 DTE | `test_an_arm_pick_was_not_the_highest_delta_of_the_nearest_expiry_in_its_range` |
| A03 L2 starts at 8 DTE | `test_a_longer_dated_arm_took_a_zero_dte_expiry` |
| A04 farthest expiry, not nearest | `test_an_arm_was_priced_at_a_different_limit_than_the_drive_would_use` |
| A05 lowest \|delta\| | same |
| A06 delta band dropped | `test_the_friction_ceiling_hid_every_longer_dated_contract_from_the_record` |
| A07 held exclusion dropped | the seeded range / stage test |
| A08 liquidity dropped with the spread | `test_an_arm_was_recorded_every_cycle_not_once_per_session` |
| A09 budget at the offered price dropped | the seeded range / stage test |
| A10 spread label dropped | `test_the_friction_ceiling_hid_every_longer_dated_contract_from_the_record` |
| A11 cost-gate label inverted | same |
| A12 an unpriceable contract kept | `test_an_unpriced_arm_contract_was_recorded_at_an_invented_price` |
| A13 session key ignores the direction | `test_an_arm_was_recorded_every_cycle_not_once_per_session` |
| A14 slot claimed twice | `test_the_session_slot_was_not_the_writers_own_guard` |
| A15 duplicate pre-check dropped | `test_a_restart_wrote_the_arm_twice` |
| A16 one key instant for every arm | `test_an_arm_was_recorded_every_cycle_not_once_per_session` |
| A17 session never marked looked-at | same |
| A18 stager ignores the switch | `test_the_arm_recorder_changed_what_the_drive_bought` |
| A19 arms in `by_signal` | `test_an_arm_row_leaked_into_the_opening_drive_statistics` |
| A20 an arm counted as a risk refusal | same |
| A21 last-recorded moved by an arm | same |
| A22 measured on windows, not sessions | `test_an_arm_read_as_measured_before_thirty_sessions` |
| A23 an arm is risk-allowed | `test_the_arm_rows_were_graded_at_the_wrong_instant` |
| A24 lifted stages not named | same |
| A25 the drive's contract not tagged | `test_an_arm_that_named_the_drives_own_contract_was_dropped` |
| A26 drive budget not applied to the limit | `test_an_arm_limit_was_over_the_budget_the_drive_would_have_refused_it_at` |
| A27 page drops the arm counters' disclosure | `test_the_arms_block_had_no_reader_in_the_page` |
| A28 ships OFF | `test_an_arm_was_recorded_every_cycle_not_once_per_session` |
| A29 report block not marked | `test_an_arm_row_leaked_into_the_opening_drive_statistics` |
| A30 `drive_occ` never passed | `test_an_arm_was_priced_at_a_different_limit_than_the_drive_would_use` |

## 16. Round 2: not claimed, not verified

* **No finding about which contract type is better.** One graded observation per arm per
  session; 12 recorded sessions will not clear 30, and the hour-long hold, the direction and
  carry dominate (the study: a one-hour N0 lost in 5 of 6 resolved sessions, mostly direction and
  theta, not friction).
* **The budget the live process held at 10:47 on 14 Oct was not available**; $137.95 and $250
  are shown, not the live figure.
* The arms are priced from the cycle's own chain with the drive's pricing; no fill, no queue,
  before fees; the one-hour resolution is the resolver's.
* Not run on a live cycle: the real proposer on the Cboe capture and the recorded chains, the
  writer called directly; the order of the live path is held by an AST test.
* A session in which the first fire was refused by the data-quality or confidence gate before
  pricing is looked at on the next firing cycle, not on the first fire.
