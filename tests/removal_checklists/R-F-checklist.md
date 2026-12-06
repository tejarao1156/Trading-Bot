# R-F: the checklist of kept tests whose pins move from group to group

Built by G0a on 6 Dec 2026 (plan R-F (5)). The search is `build_checklists.py` (a syntax-tree and text search over every test file of the tree; re-run on the merged head `294b32ed`: 2,188 hits in 437 files, 44 of them also read a kept file); its
output is `R-F-search-results.tsv` (every hit: category, file, line, group, text) and `R-F-files-by-group.tsv` (one row for each file with a hit; the last column says
whether the file also reads a kept file). The plan says plainly that the lists it names are what review found and are not complete: this is the full search, and R-G
(the two-tree check) finds what the search misses.

**How to read the search.** A hit in a test that a group DELETES with its code (for example a test of `tbot.shadow_learning.rules`) is not R-F work: the group deletes
the file. A hit in a test that STAYS (a `long_term` test, a kept guard, an entry test, a test that reads `CLAUDE.md`) is R-F work for the group named, and the edit must
pass on the rollback tree too. The search cannot tell the two apart for a file that tests a removed module and also stays; the "reads a kept file" column is the best marker
(a file that reads a kept file always stays). The 306 files with an import of a removed module at load are mostly the first kind.

## What G0a did (R-F (1) order sites, R-F (2) lazy reads, X12/X13)

| Item | Plan reference | State |
|---|---|---|
| Order sites of `app.py` and `engine.py` as a site pin, in 16 kept files (the plan's examples and the rest found by search) and one helper | R-F (1) | DONE: `tests/_order_sites.py`, `tests/test_order_sites_site_pin.py`; the 16 files: `test_close_sale_holds_claude_md_entry.py`, `test_evening_arms_claude_md_entry.py`, `test_held_keep_trying_claude_md_entry.py`, `test_host_clock_alarm_wiring.py`, `test_long_term_entry_read.py`, `test_long_term_entry_resend_guards.py`, `test_long_term_first_entry.py`, `test_long_term_gate_first_shadow.py`, `test_long_term_profit_floor_engine.py`, `test_long_term_session_end_stale.py`, `test_long_term_session_end_stale_claude_md_entry.py`, `test_long_term_stop_gate_config.py`, `test_long_term_stop_second_reading.py`, `test_monday_rules_claude_md_entry.py`, `test_night_21_nov_claude_md_entries.py`, `test_reachable_range_claude_md_entry.py` |
| `test_held_keep_trying_hunks.py:114` (compares with `git show 973d15e3`) | R-F (1) | DONE: the site rule applied to both sides |
| `test_replay_r7_claude_md_entry.py:21-22`, `:100`, `:102` (imports `tbot.shadow_learning.rules` at load; G4) | R-F (2) | DONE (lazy; skips only for a listed module) |
| `test_decision_rows_claude_md_entry.py:208`, `:215-217`, `:219` (G10, G9) | R-F (2) | DONE |
| `test_night_21_nov_claude_md_entries.py:810` (`shadow_learning.rules.frozen`, G4) | R-F (2) | DONE (`import_if_present`) |
| `test_half_day_rehearsal_claude_md_entry.py:166-170` (named tests), `:186` (the Lab, G6) | R-F (2) | DONE |
| `test_learning_loop_claude_md_entry.py:119-120`, `:191-192`, `:245` (G4) | R-F (2) | DONE (`read_unless_removed`, `exists_or_removed`) |
| `test_remove_spy_qqq_claude_md_entry.py:302-303` (names functions of `test_spy_and_qqq_are_gone.py`, G4) | R-F (2) | DONE (named tests accept the removed-names list) |
| `test_review_learns_claude_md_entry.py` (B13: `promotion_freeze` import, README, skill, review_freeze, named tests) | R-F (2) | DONE (lazy; absent files accepted when on the list) |
| 14-row checks limited to the 14 seed ids; whole-table checks in `tests/test_paper_change_rows.py` | X12 | DONE |
| 15 revert anchors pinned, 9 self-checks rewritten, guard test | X13 | DONE |
| `test_pyth_is_gone.py:603-611` importer count becomes "the importers it finds are those the helper's text names" | Undo | DONE |
| `test_stall_tracer_off_claude_md_entry.py` quotation test reads `TBOT_TRANSCRIPT` | X20 | DONE (the home default skipped under the guarded runner) |

## What is left, by group (R-F (1) counts and R-F (3)): each group edits these in the same change as its figure

| File and line (at `34d2eecf`) | What it pins | Moves in | Edit |
|---|---|---|---|
| `test_remove_pyth_claude_md_entry.py:340-341` | 24 test functions and 41 collected items of `test_pyth_is_gone.py` (and the words "24 test functions", "41 items") | G4 (edits `test_pyth_is_gone.py:449-463`) | accept the figure of the entry or of a dated note, or pin the entry's own text; not edited in G0a (the figure moves only when the file does) |
| `test_remove_pyth_claude_md_entry.py:329-344` | `_collected_items()` runs pytest `--collect-only` on the file | same | same |
| `test_remove_spy_qqq_claude_md_entry.py:353-369` | 13 rehearsal readers, 8 SDK call sites in `webull_quotes.py`, the test count of `test_spy_and_qqq_are_gone.py` | G4, G6, G8 (readers 13 to 12, SDK sites 8 to 7), G11 | accept the figure of the entry or of its dated note, written in the group that changes it |
| `test_half_day_rehearsal_claude_md_entry.py:151-159` | 14 stages, 13 readers, 5 Thursday times, 169 reader cells | G8, G9 (about 10 stages, 12 readers, 130 stage cells, 156 reader cells) | accept the figure of the entry or of a dated note |
| `test_night_21_nov_claude_md_entries.py:818-819` | `len(ACKNOWLEDGED_SHADOW_ROWS) == 10` | G11 | accept any value the entry states |
| `test_ui_layout_c_group1_claude_md_entry.py:296-300` | the page reads 42 routes and not the eight stopped ones | G1, G3 | "every route the page reads is served, and none of the eight stopped routes is read" |
| `test_evening_arms_claude_md_entry.py:345-346`, `:409-426` | named tests read from the removed-names list | any group that deletes a named test | the list; no group adds a test function to the nine test files of the evening-comparison build (new tests go in new files) |
| `test_the_drive_arms_stayed_silent_while_the_confidence_gate_refused.py:527-528` | `OrderIntent(` 4 and `broker.submit(` 0 in `app.py` | G9 (this test is the drive's own and is deleted with the drive) | none: deleted |
| the 5 hits of "collected test items" and the 67 "count compared with a text, a list or another file" in `R-F-search-results.tsv` (category D) | most are `len(names) >= N` floors on names an entry lists, which accept growth but not loss | the group that deletes a test an entry names (it is then on the removed-names list) | the floors read `removed_test`; see the E rows for the named-test checks |
| the 29 hits of "named test function required" (category E) | `def {name}(` must be in a corpus | a group that deletes a test | each already accepts `removed_test` in the 11 files G0a edited; the rest (`test_bad_settings_copy`, `test_cache_boot_warning`, `test_capability_level`, `test_close_sale_holds`, `test_daily_invariants`, `test_daily_review_money`, `test_evening_20_nov`, `test_host_clock_alarm`, `test_long_term_stop*`, `test_money_figures`, `test_more_tesla`, `test_night_quote`, `test_opening_drive_arms`, `test_remove_pyth`, `test_stall_tracer`, `test_take_profit_shadow`, `test_what_if_ladder`) are edited by the group that deletes a test they name; each names tests of KEPT files today |

Category C (path of a removed file in a string, 77 hits), B (imports of a removed module or a test helper that goes, 1,892 hits) and F (a document or rule file of a
removed feature, 107 hits) are in the `.tsv`. The kept files among them (the `claude_md` tests and the review, rule-loop and state-archive tests that read removed paths) are
R-F (2) work for the group named in column 4 of the `.tsv`; G0a did the ones the plan named and the ones in the table above.

## Note 2: what a lazy read does to the other checks of the same test (said plainly, per file)

`import_unless_removed` and `read_unless_removed` call `pytest.skip`, which stops the WHOLE calling test. So once the module or file is removed, every check of that test
that comes after the call is not run (it is "skipped", not "passed"). `import_if_present` and `exists_or_removed` do not skip: the caller keeps its other checks. This is the
plan's wording for R-F (2) ("skips only when the path is on the removed-names list and absent"). Per file, as edited by G0a:

| File | Helper | What is lost once the thing is removed |
|---|---|---|
| `tests/test_replay_r7_claude_md_entry.py` (`:101-102`) | `import_unless_removed` (two imports in one test) | the whole test is skipped: its other checks (the replay's R7 predicate against the entry's words) are not run after G4 deletes `shadow_learning.rules`. The entry's other tests stay |
| `tests/test_learning_loop_claude_md_entry.py` (`:120`) | `read_unless_removed` | the test is skipped at the read of `replay.py`: the checks after it (and the reads of `report.py`, `nightly.py`, `scripts/rule_loop.py`, which are guarded separately) are not run after G4 |
| `tests/test_review_learns_claude_md_entry.py` (the README, `_readme()`) | `read_unless_removed` | each test that reads `docs/rules-daily/README.md` is skipped if G5 deletes it (it rewrites it, so this is not expected); the `promotion_freeze` import uses `import_if_present`, which keeps the other checks |
| `tests/test_half_day_rehearsal_claude_md_entry.py` (`:186`) | `import_if_present` | NOT a whole-test skip: only the check of the three Lab books is left out once G6 removes the Lab; the rest of the test runs |
| `tests/test_night_21_nov_claude_md_entries.py` (`:812`) | `import_if_present` | NOT a whole-test skip: only the `LIVE_ENTRY_MAX_AGE_S` check is left out once G4 removes `frozen` |
| `tests/test_decision_rows_claude_md_entry.py` | `exists_or_removed` and `removed_test` only | no skip: a listed file may be absent and a listed test may be missing; every check still runs |

Where the plan's wording is too weak for a file (the replay_r7 test, where one module in the middle of the test removes the rest), the group that deletes the module should split that
test in two (the part that reads the module, and the part that does not) in the same change, so the other checks keep running.

## Open points for the coordinator

1. The plan says "G0 lists them by grep and each gets the same site pin" for the order sites; G0a did the edit (16 files, one helper), because a later group that removes an
   `OrderIntent(` site would otherwise edit every one of them. If the coordinator wants those edits left to G3, G8 and G9, revert the commit that adds `tests/_order_sites.py`.
2. The counts of `test_remove_pyth_claude_md_entry.py`, `test_remove_spy_qqq_claude_md_entry.py`, `test_half_day_rehearsal_claude_md_entry.py`, `test_night_21_nov_claude_md_entries.py`
   (`ACKNOWLEDGED_SHADOW_ROWS`) and `test_ui_layout_c_group1_claude_md_entry.py` (the page's reads) are not edited in G0a: each accepts "the figure the entry or its dated note states",
   and the note is written in the group that changes the figure (the plan's rule). They pass today.
3. The "is gone" tests: no kept test checks that a file is gone (R-F). The search found none in the kept tests that G0a edited.
