# HANDOFF: the desk's reading fates (feature F10, DESK-FATES), 24 Nov 2026

Branch `ll/p24-desk-fates` (from `c349e90f`), three commits: step 1 `ea4510a9` (the seam), step 2 `97553aec` (the desk and the
recorder), step 3 `9a123d0c` (the report). Built from `docs/audit/research/signal-desk-reading-fates-2026-11-24.md` (ends
`confident: yes`). Record only. **No `app.py` change, so no hunk file** (`hunks/app-py-desk-fates.patch` does not exist: the call
sites the brief named already pass `shadow_out`). No schema change, no setting, no pin, no order site. Not merged, not pushed, not
restarted. CLAUDE.md is not edited (a draft entry is in section 9).

## 1. What changed

Every directional reading of the signal desk (one row of `signal_desk_decision_features`, a mirror included) now gets ONE fate, a
code from a closed set (`signal_silence.FATE_CODES`, 21 codes). The count of a day is kept in the EXISTING table
`signal_desk_silence` under `code = 'fate:<fate>'`, with `signal` = the reading's tag (a mirror is `<name>_inverted`).

- **The seam (step 1, `ea4510a9`, first).** `signal_silence.load_day` leaves every `fate:` row out, so
  `eod_review.desk_silence_lines` and `rule_review.desk_conditions` print what they printed before (checked on the read-only copy
  of the 23 Nov ledger: 10 silence rows, 6 lines, byte for byte equal against `c349e90f`). In the same commit: `FATE_CODES`,
  `NO_CONTRACT_STAGES`, `record_fates`, `load_fate_day`, `FateRow`. A code outside the set is never written. Nothing writes a fate yet.
- **The desk (step 2, `signal_desk.py`).** A plain record `DeskFate(tag, fate_code, fate_text)` staged in `shadow_out` AFTER the
  silence entries (so the what-if views keep their order and rotation). Decided by the desk: `cleared_intent`, `cleared_held`,
  `cleared_no_contract`, `cleared_pricing_error`, `under_shadow_bar`, `no_contract:<stage>` (the furthest stage `_best_intent`
  reached) and `stage_fault`. `_best_intent` gets one optional parameter `why_out` that it only appends to. A reading whose
  what-if view is staged has no desk fate: the recorder decides it. Fates are decided only where the views are staged: `shadow_out`
  given, a shadow bar given, the money gate shut (no refusal).
- **The recorder (step 2, `learning/shadow.py`, `storage/shadow.py`).** `DeskShadowBatch.fates`; `stage_desk_shadow` adds
  `duplicate_contract_in_cycle` (naming the claimant) and `view_unreadable`; `record_desk_shadow` decides `row_written`,
  `row_updated`, `over_ceiling`, `displaced` (read from the F-19a attribution row through the new
  `storage.shadow.desk_view_displaced`: a failed write is not called displaced), `write_failed`, and counts the cycle in a `finally`
  (a row the loop never reached is `write_failed`, never absent). `DeskShadowStats.fate_cycles`.
- **A store rule that was not in the brief.** `record_fates` counts a tag's fate ONCE per cycle whatever its code: when any fate row
  of `(day, tag)` has `last_at >= this cycle`, the cycle is already counted. Without it a replayed flush that reads a written row as
  `row_updated` would count the cycle twice under two codes. Cost: a cycle clock that goes BACKWARDS drops its fates (an undercount
  that the review's sum check shows).
- **The report (step 3).** `tbot.research.desk_fates` (new module) and three lines in `scripts/eod_review.py`. It prints: all tags
  (with a what-if row; attribution only; went to the real path; no row and no attribution, with the `no_contract` stages named),
  one line per tag, and a check: "add up to the day's readings: N of N" or "do not sum: X against Y", naming the cycles with the
  note `signal desk crashed` when there are any. A day with no fate rows says "none recorded ... not a measured zero". A cleared
  reading is never counted as silent. Nothing derives a step, a setting or a condition from it (`rule_review.desk_conditions` and
  `eod_review.desk_silence_lines` are not changed).

## 2. Where the code disagreed with the brief (said plainly)

1. **The reader is `tbot.research.desk_fates`, not a function of `eod_review.py`.** `tests/test_review_learns_claude_md_entry.py::
   test_the_stated_revert_order_did_not_apply` applies DR-LEARN's stated rollback order at HEAD and demands that `eod_review.py` is
   afterwards the text of `56a5c850`: any later edit of that file fails it (my first build edited it and that test failed). So
   `eod_review.py` is untouched, the module holds `desk_fate_lines`, `load_desk_fates`, `count_desk_readings`, and
   `scripts/eod_review.py` adds the lines to `DayReview.desk_silence` after the build (the review text prints them after the silence
   lines). The file list of the brief therefore changes: `eod_review.py` out, `desk_fates.py` and the script in. The test file of the
   review side is `tests/test_a_desk_fate_sum_did_not_match_the_readings.py` (the brief's one new file became two).
2. **`DeskFate` in `shadow_out` forces test-file edits** (the brief said the five named files stay unedited; they do, with one
   exception). The helper `_propose` of `tests/test_desk_shadow_bar.py` already took `DeskSilence` out of the list
   (`hasattr(e, "silence_code")`, S-C7's precedent); it now takes `DeskFate` out too (`or hasattr(e, "fate_code")`). Without that line
   10 tests of the file fail (they count views). No assertion of the file changed. Two more existing test files changed with their
   reasons: the class whitelist of `tests/test_desk_shadow_bar_cannot_reach_the_live_desk.py` names `DeskFate`; the pinned
   digest of `propose_signal_desk` in `tests/test_macd_rsi_wiring.py` is updated with a dated comment, as every earlier edit of that
   function did. The other four named files pass unedited.
3. **`stage_desk_shadow` returns `None` as before** (`not rows and not faults and not silence`), not "and not fates" as the brief
   said: `test_a_desk_view_with_no_priced_contract_became_a_row` pins `None` for a list of unreadable views. In production the desk
   always stages its silence entries beside its fates, so a batch of fates alone cannot occur; only a hand-made list of unreadable
   views loses its `view_unreadable` fates.
4. Fates are decided only when a shadow bar is given (the same conditions as the views), not "whenever `shadow_out` is given". The
   application passes `shadow_out` only with a bar, so nothing differs live.
5. The once-per-tag-per-cycle store rule is new (above). `under_shadow_bar` also carries the case "the shadow bar is not usable"
   (the text says so; unreachable live: `desk_shadow_bar` validates the bar). `stage_fault` also carries "a pick found no contract
   and no stage was noted" (a fault of the record).

## 3. Files

`src/tbot/storage/signal_silence.py`, `src/tbot/shadow_learning/compute/signal_desk.py`, `src/tbot/learning/shadow.py`,
`src/tbot/storage/shadow.py` (one read: `desk_view_displaced`), `src/tbot/research/desk_fates.py` (new),
`scripts/eod_review.py` (3 lines), `tests/test_a_desk_reading_left_no_row_and_no_reason.py` (new),
`tests/test_a_desk_fate_sum_did_not_match_the_readings.py` (new), `tests/test_desk_shadow_bar.py` (one helper line),
`tests/test_desk_shadow_bar_cannot_reach_the_live_desk.py` (one name), `tests/test_macd_rsi_wiring.py` (the digest and its comment).

## 4. Tests

Run from the worktree (`tbot.__file__` printed first: inside `~/tbot-wt/p24-desk-fates`), `nice -n 10`, on the final head `9a123d0c`.

- New: `tests/test_a_desk_reading_left_no_row_and_no_reason.py` (66 tests: the seam, the store, the desk and the recorder end to end,
  the closed set, the differential, the application path) and `tests/test_a_desk_fate_sum_did_not_match_the_readings.py` (10 tests:
  the report). Names after the mistake, among them the brief's: `test_a_desk_reading_left_no_row_and_no_reason`,
  `test_the_reading_fates_did_not_sum_to_the_days_readings` (432 cycles over 6 charts, 6 bar pairs, 3 row sets, 2 caps, held and
  not held: the fates of each cycle are exactly its readings, one per tag), `test_a_duplicate_view_in_a_cycle_was_dropped_with_no_fate`,
  `test_a_displaced_view_was_counted_as_no_contract`, `test_a_failed_write_was_counted_as_a_displaced_view`,
  `test_a_cleared_reading_was_counted_as_silent`, `test_a_fate_was_read_as_the_rule_saying_no`,
  `test_the_fate_record_changed_a_desk_intent_or_the_note` (6,048 desk calls, 3,024 pairs: intents, note, readings and decision
  features equal byte for byte with `shadow_out` given and not given, a prod profile among the configurations),
  `test_best_intent_with_a_reason_list_returned_another_pick` (about 720 picks) and
  `test_a_dropped_candidate_ended_the_walk_for_the_reason_list` (added: four calls on one chain, the first candidate failing at each
  stage in turn; the brief's grid has one call and one put, so it could not see a `continue` turned into a `return`),
  `test_a_replayed_cycle_counted_its_fates_twice`, `test_a_fate_code_outside_the_closed_set_was_written`,
  `test_a_cycle_where_the_desk_raised_broke_the_fate_sum_without_saying_so`,
  `test_the_review_printed_a_fate_sum_that_did_not_match_the_features_table`,
  `test_the_fate_record_added_an_order_site_or_a_config_key_to_the_desk` (AST).
  `test_every_fate_code_was_exercised` fails when a code of the closed set is produced by no scenario.
- Final run on `9a123d0c`, 211 files in three shards (every test file that names `signal_desk`, `signal_silence`, `desk_shadow`,
  `eod_review` or `desk_fates`; `tests/*cannot_reach*`, `*boundary*`, `*import*`; the content guards that read the changed modules:
  `test_a_legless_intent_raised_out_of_the_risk_gate`, `test_an_exit_was_aged_over_the_neighbours_of_an_unstamped_row`,
  `test_an_unknown_greek_is_not_a_confident_zero`, `test_iv_known_was_written_by_five_and_read_by_nobody`,
  `test_a_strategy_reads_a_key_its_fingerprint_does_not_hold`, `test_long_term_prediction_readers`, `test_learn_rich_shadow`,
  `test_nothing_reads_the_position_price_snapshot`, `test_night_21_nov_claude_md_entries`, `test_macd_rsi_wiring`):
  **1,688 + 1,381 + 1,254 = 4,323 passed, 5 skipped, 1 xfailed, 0 failed.** The full suite was not run (as told).
- `ruff check .` at the root: clean. `scripts/validate_requirements.py --dead`: exit 0, none of the new symbols listed.
- Two failures found by the first wide run and fixed: `test_macd_rsi_wiring.py::test_the_existing_proposers_were_edited_by_the_macd_rsi_build`
  (the pinned digest of `propose_signal_desk`, updated with its dated comment) and
  `test_review_learns_claude_md_entry.py::test_the_stated_revert_order_did_not_apply` (it applies DR-LEARN's rollback order at HEAD
  and demands that `eod_review.py` is then the text of `56a5c850`; a later edit of that file fails it, so the reader moved to its own
  module: section 2, item 1).
- **A note on the SIGTERM the coordinator named (about 03:52 ET, PID 87777):** the only runs of mine that were open at that time were
  two broad runs I stopped myself and did not use. Every result in this file comes from a run that ended with a pytest summary line,
  on the commit named, after that time. I did not use the folder `p24-mut`; my scratch work is in the session scratchpad and in a
  scratch clone there.
- Real data, read only (the copy of the 23 Nov ledger, `mode=ro` and `query_only`; no write): `count_desk_readings` reads 310
  readings; `desk_silence_lines` over its 10 silence rows is identical byte for byte between `c349e90f` and this build; the fate
  section says "none recorded ... not a measured zero" (no build wrote fates yet).

## 5. Mutation check

Each defect put back by an edit of the source file, the test named after it run (the control run first: it passes), the file
restored by `git checkout` (no stash). The run on the final head, `9a123d0c`: **30 of 30 killed.** Two of them survived their first
test and made me strengthen it: M5 (`continue` turned into `return` after a stage, with a reason list kept: the brief's grid has
one candidate a side, so the new multi-candidate test was added) and M14 (the money-gated case: the first version of the test never had
a held reading, the one fate decided before the gate is looked at).

| mutant | verdict | result |
|---|---|---|
| M1 the seam was left out: load_day returns the fate rows | KILLED | 2 failed in 4.20s |
| M2 a code outside the closed set was written | KILLED | 1 failed in 4.59s |
| M3 a replayed cycle counted twice (dedupe by code, as record_cycle does) | KILLED | 2 failed in 3.07s |
| M4 two fates for one tag of one cycle were both counted (first stands, removed) | KILLED | 1 failed in 3.42s |
| M5 the reason list changed the pick | KILLED | 1 failed, 6 passed in 3.74s |
| M6 a displaced view was counted as a failed write | KILLED | 1 failed in 3.35s |
| M7 a failed write was counted as a displaced view | KILLED | 1 failed in 4.20s |
| M8 a duplicate view was dropped with no fate | KILLED | 2 failed in 3.23s |
| M9 a cleared reading left no fate | KILLED | 1 failed in 3.68s |
| M10 the fate record changed the note | KILLED | 1 failed in 3.74s |
| M11 a reading under the shadow bar left no fate (sum broken) | KILLED | 2 failed in 3.64s |
| M12 a producer constant drifted from the closed set | KILLED | 1 failed in 2.91s |
| M13 the desk named a config key and an order site | KILLED | 1 failed in 3.05s |
| M14 a money-gated desk staged fates | KILLED | 1 failed in 3.38s |
| M15 a row the recorder never reached had no fate | KILLED | 2 failed in 3.08s |
| M16 a row over the ceiling left no fate | KILLED | 1 failed in 3.91s |
| M17 the nearest miss was the first stage, not the furthest | KILLED | 1 failed in 3.00s |
| M18 a fault in the fate count reached the cycle | KILLED | 1 failed in 3.27s |
| M19 the fates were counted only when the loop finished (not in a finally) | KILLED | 1 failed in 3.32s |
| M20 the fates were counted while the switch was off | KILLED | 1 failed in 3.31s |
| M21 a no-contract reading with no stage noted was filed as a stage | KILLED | 2 failed in 3.40s |
| M22 an unreadable view was dropped with no fate | KILLED | 1 failed in 4.19s |
| M23 the review printed a sum that did not match | KILLED | 1 failed in 4.92s |
| M24 a desk crash broke the sum without saying so | KILLED | 2 failed in 4.63s |
| M25 the review counted a cleared reading as silent | KILLED | 1 failed in 4.29s |
| M26 a day with no fates was a measured zero | KILLED | 1 failed, 1 passed in 4.69s |
| M27 the reason list changed the pick (a quantity that depends on the list) | KILLED | 1 failed in 3.86s |
| M28 the fate helper named an order type | KILLED | 1 failed in 3.87s |
| M29 the report left the fates out (the command does not add them) | KILLED | 1 failed in 4.00s |
| M30 a fate had no place in the review's grouping | KILLED | 1 failed in 4.06s |

## 6. Bot-loaded

Yes: `signal_desk.py`, `learning/shadow.py`, `storage/signal_silence.py`, `storage/shadow.py` are imported by the bot
(`desk_fates.py` and `scripts/eod_review.py` are a script path; the bot does not load them). Money path: no.
`propose_signal_desk` returns the same intents and the same note: the differential above. A fault in the record is swallowed
(`_note_fate`, `_why`, `_stage_fates` never raise; `_best_intent`'s only change is appends to a list it is given; the recorder
counts in a `finally` and `_count_fates` catches everything). Order sites: `OrderIntent(` once in `signal_desk.py`, as at the base
(an AST test); `broker.submit` is not named by any new code; the config keys the desk names are the same ten as at the base.
Cost, measured on a scratch ledger with the machine's load average at about 40 (so an upper bound): `record_fates` for 6 entries:
median 0.33 ms, p95 0.55 ms; the existing silence count for 5 entries: median 0.24 ms. The brief estimated at most 10 inserts a cycle;
the build adds one `SELECT max(last_at)` for each entry (an index prefix on `(day, signal)`). Table growth: at most about 10 tags x 21
codes rows a day. Deployment: a restart of the bot loads it; nothing to clear; no shared-Postgres change (the table is local).

## 7. Revert orders, tried on a scratch clone of this branch (git revert --no-commit, newest first)

| order | result |
|---|---|
| whole feature: `9a123d0c 97553aec ea4510a9` | clean; the tree equals `c349e90f` |
| keep the seam (the recommended partial rollback): `9a123d0c 97553aec` | clean; the tree equals `ea4510a9` |
| the report alone: `9a123d0c` | clean; the tree equals `97553aec` |
| the desk and the recorder alone: `97553aec` | clean (the report then prints "none recorded" for new days) |
| the seam alone: `ea4510a9` | CONFLICTS; and it must never be done while the producers stay |

**Never revert the seam (`ea4510a9`) first or alone:** with `fate:` rows in the table the old readers would print each as a silent
signal and `rule_review.desk_conditions` would count each as a `desk.silent_constant` condition. To remove the evidence: `DELETE FROM
signal_desk_silence WHERE code LIKE 'fate:%'` by hand with the bot stopped (tried on a scratch database: the silence rows stay, the
fate rows go). `signal_desk_shadow_bar_enabled` false stops the desk's what-if records and the fates together (a standing rollback
row). DR-LEARN's stated order still applies at this head and restores `eod_review.py` exactly (its entry test passes).

## 8. Not claimed

That a fate explains a reading: `no_contract:no_side_rows` says the side had no affordable, cost-gated contract; it does not say
whether the cap, the delta band or the friction line emptied it. That the 208 of 23 Nov split as the brief guessed (the codes will
measure it from the first session). That the fates change any result or rule. Per-reading detail: counts a day only; a reading is not
joined to its fate. A cycle where `propose_signal_desk` raises leaves readings with no fate (the report flags it when a `signal desk
crashed` row exists). A cycle clock that steps backwards drops that cycle's fates. A day before this build has none; the shadow
switch off, a missing shadow bar or a shut money gate records none ("none recorded", never zero). Nothing here has run in the live
bot or against a live ledger.

## 9. Draft CLAUDE.md entry (dated 24 Nov 2026; for the integrator; the quotations are to be checked against the transcript)

(Place: section 5, after the W2-RECORDS entry. The integrator fills the hashes of the join and the quotations are checked against the
session transcript at the join: the quotations below are copied from the research brief and the build brief, not re-read from the
transcript by this build.)

- **What became of each signal-desk reading: one fate per reading, counted per day (DESK-FATES, F10, 24 Nov 2026); record only; not
  locked to paper in code.** It extends S-C7 (`signal_desk_silence`, the W2-RECORDS entry) and F-19a (the attribution row) and
  adds no table, no column, no setting and no order site.

  **The operator's words (Eastern time).** 24 Nov 2026, 03:04:26 ET, answering the list the bot gave him that night (it held line
  E8 of the day digest, "Add codes (score under bar, no contract, cost refused). The codes must sum to 208 on today's data."):
  "I'm good with what all you suggested". Behind it, his words of 18 Nov 2026, 14:18 ET (DESK-SHADOW-BAR): "just write all the
  rules for this shadow trading. It should trade all day, with whatever data, whatever rules it can be, just add it. Doesn't matter if
  it lose or winning, so after one day we'll see all the rules." And of 20 Nov 2026, 13:43:45 ET (the daily review): "next you have
  to storage in the repo on what all gaps you found for that day and why did you take that rule what happends. it need to happen
  daily". **Readings, said plainly.** (1) "what all you suggested" is read as the bot's list of 24 Nov, of which F10 is one line; he
  named no code and no table. (2) The design is the research brief's default for its open questions: counts a day (no per-reading
  table, so no schema v25 and no question to the shared Postgres), kept in the existing table under the prefix `fate:`, the code
  names as the brief proposed. (3) Whether a later rule may read the `no_contract:*` codes as a condition with a lever (question 3 of
  the brief) is NOT decided and not built: nothing derives a step, a setting or a condition from a fate.

  **Why.** On 23 Nov the desk read 310 times. 48 readings had a what-if row, 54 an attribution row (the contract was held by the
  drive's refused row), and 208 had neither and no reason. S-C7 says why a SIGNAL read nothing; nothing said what became of a signal
  that read. The path from a reading to a row has seven places where it ended with no trace (the brief's section 3).

  **What changes.** (1) Every directional reading (one row of `signal_desk_decision_features`, a mirror included) gets exactly one
  fate, a code of the closed set `signal_silence.FATE_CODES` (21 codes). The desk decides `cleared_intent`, `cleared_held`,
  `cleared_no_contract`, `cleared_pricing_error`, `under_shadow_bar`, `no_contract:<stage>` and `stage_fault`; the recorder decides
  `duplicate_contract_in_cycle`, `view_unreadable`, `row_written`, `row_updated`, `over_ceiling`, `displaced` and `write_failed`. The
  `<stage>` of `no_contract` is the furthest stage any candidate of the desk's walk reached: `no_side_rows`, `no_actionable_score`,
  `over_cap`, `unpriced`, `limit_refused`, `friction_unknown`, `cost_gate_refused`, `qty_zero`. A cleared reading is not silent: it
  goes to the real path, where its row (if any) is written under the tag's own signal. (2) Counted per `(day, tag, fate)` in
  `signal_desk_silence` with `code = 'fate:<fate>'`; `signal_silence.load_day` leaves every `fate:` row out (the seam), so
  `eod_review.desk_silence_lines` and `rule_review.desk_conditions` read what they read before (checked on the 23 Nov ledger copy:
  byte for byte). A tag's fate counts once a cycle whatever its code: a replay that reads a written row as `row_updated` does not
  count the cycle again; a cycle clock that goes backwards drops its fates. (3) The desk stages a plain record `DeskFate` after its
  silence entries, only where it stages the what-if views (a shadow bar, the money gate shut: no refusal); `_best_intent` only
  appends the stage it reached to a list it is given. `propose_signal_desk` returns the same intents and the same note, and the
  readings and decision features are the same: a differential over 6,048 calls (the desk with and without the record) found no
  difference. (4) The recorder counts the cycle in a `finally`: a row it never reached is `write_failed`, never absent; `displaced`
  needs the F-19a attribution row (`storage.shadow.desk_view_displaced`), so a failed write is not called displaced. (5) The end-of-day
  report (`tbot.research.desk_fates.desk_fate_lines`, added by `scripts/eod_review.py` after the silence lines of section 3; a module of
  its own because DR-LEARN's stated rollback order must still restore `eod_review.py` exactly) prints the fates of all tags and of each tag and
  checks that they add up to the day's readings; when they do not it says "do not sum: X against Y" and names the cycles with the
  note `signal desk crashed` when there are any. A day with no fate rows says "none recorded ... not a measured zero".

  **Not claimed.** That a fate explains a reading: `no_contract:no_side_rows` says the side had no affordable, cost-gated contract,
  not whether the cap, the delta band or the friction line emptied it. That the 208 split as the brief guessed (about 188 no contract,
  at most 20 duplicates, none under the bar): the codes measure it from the first session. That the fates change any result or rule.
  A reading is not joined to its fate: the table holds counts a day. A cycle where `propose_signal_desk` raises leaves readings with
  no fate; a day before this build, a day the desk's what-if switch was off and a cycle with the money gate shut record none. Any edge.

  **Not locked to paper in code, said plainly.** The records have no setting and no pin of their own; what keeps them off real money
  is older: the desk's what-if switch is pinned off on a prod profile (`SIGNAL_DESK_SHADOW_BAR_PINNED`) and the recorder checks the
  paper profile again (`_is_paper_and_on`). Nothing here reaches an order, a limit, a size or a risk rule.

  **Rollback.** No settings row. `signal_desk_shadow_bar_enabled` false stops the desk's what-if records and the fates together (a
  standing rollback row), then a restart. By commit, newest first, each order tried on a scratch clone: the whole feature
  `git revert --no-commit 9a123d0c 97553aec ea4510a9` (clean; the tree equals `c349e90f`); the desk, the recorder and the report while
  KEEPING the seam `git revert --no-commit 9a123d0c 97553aec` (clean); the report alone `9a123d0c` (clean); the desk and the recorder
  alone `97553aec` (clean; the report then prints "none recorded" for new days). **Never revert `ea4510a9` (the seam) alone or before the others:** with `fate:` rows in the table the old
  readers would print each as a silent signal and count each as a `desk.silent_constant` condition. To remove the evidence:
  `DELETE FROM signal_desk_silence WHERE code LIKE 'fate:%'`, by hand, with the bot stopped. **Deployment:** restart the bot (the desk,
  the recorder and the store are bot-loaded); nothing to clear. First check after the first session: `SELECT signal, code, n FROM
  signal_desk_silence WHERE day = '<date>' AND code LIKE 'fate:%'`, and that the sum of `n` equals `SELECT count(*) FROM
  signal_desk_decision_features WHERE market_date = '<date>'` (the review prints the check).

  Files: `src/tbot/storage/signal_silence.py`, `src/tbot/shadow_learning/compute/signal_desk.py`, `src/tbot/learning/shadow.py`,
  `src/tbot/storage/shadow.py`, `src/tbot/research/desk_fates.py`, `scripts/eod_review.py`. Tests:
  `tests/test_a_desk_reading_left_no_row_and_no_reason.py`, `tests/test_a_desk_fate_sum_did_not_match_the_readings.py`; changed with the
  reason: `tests/test_desk_shadow_bar.py` (the helper takes `DeskFate` out of the staged list as it takes `DeskSilence` out),
  `tests/test_desk_shadow_bar_cannot_reach_the_live_desk.py` (the class whitelist names `DeskFate`) and `tests/test_macd_rsi_wiring.py` (the
  pinned digest of `propose_signal_desk`, with a dated comment, as every earlier edit of that function did). Tests named
  after the mistake: `test_a_desk_reading_left_no_row_and_no_reason`, `test_the_reading_fates_did_not_sum_to_the_days_readings`,
  `test_a_duplicate_view_in_a_cycle_was_dropped_with_no_fate`, `test_a_displaced_view_was_counted_as_no_contract`,
  `test_a_failed_write_was_counted_as_a_displaced_view`, `test_a_cleared_reading_was_counted_as_silent`,
  `test_a_fate_was_read_as_the_rule_saying_no`, `test_the_fate_record_changed_a_desk_intent_or_the_note`,
  `test_a_dropped_candidate_ended_the_walk_for_the_reason_list`, `test_a_replayed_cycle_counted_its_fates_twice`,
  `test_a_fate_code_outside_the_closed_set_was_written`, `test_a_cycle_where_the_desk_raised_broke_the_fate_sum_without_saying_so`,
  `test_the_review_printed_a_fate_sum_that_did_not_match_the_features_table`,
  `test_the_fate_record_added_an_order_site_or_a_config_key_to_the_desk`.
