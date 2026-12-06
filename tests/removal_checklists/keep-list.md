# The keep list (plan, "Undo": the closed list of files the rollback tree keeps in their G0 / removal form)

Built by G0a on 6 Dec 2026 from the plan's Undo section, by `grep` and the import graph (`build_checklists.py`). The rollback tree is
`git restore --source=34d2eecf` of the whole tree EXCEPT these files. The list is closed only at PRE (a reverted test that fails on the rollback tree joins it).
A file below that does not exist yet is built by the group named in the last column.

| # | File or folder | What it is | Built by |
|---|---|---|---|
| 1 | `src/tbot/research/paper_changes.py` | the change table, with the removal's rows (the rollback keeps the rows) | G0a does not edit it; each group adds its pending row; PRE and the go-live stamp them |
| 2 | the 15 pinned entry tests (X13): `tests/test_cache_boot_warning_claude_md_entry.py`, `test_decision_rows_claude_md_entry.py`, `test_evening_arms_claude_md_entry.py`, `test_monday_rules_claude_md_entry.py`, `test_more_tesla_warm_batches_claude_md_entry.py`, `test_money_figures_claude_md_entry.py`, `test_reachable_range_claude_md_entry.py`, `test_remove_pyth_claude_md_entry.py`, `test_remove_spy_qqq_claude_md_entry.py`, `test_stall_tracer_off_claude_md_entry.py`, `test_take_profit_shadow_claude_md_entry.py`, `test_night_quote_claude_md_entry.py`, `test_ui_layout_c_group1_claude_md_entry.py`, `test_replay_r7_claude_md_entry.py`, `test_daily_invariants_claude_md_entry.py` | the tests whose revert order is applied at a pinned anchor (`ORDER_AT`; the 15th pins `ENTRY_COMMITS`) | G0a (this branch) |
| 3 | the 9 self-checks of X13: the test `test_the_order_test_was_tried_at_head_and_not_at_the_commit_that_last_edited_the_test` (named `test_the_revert_order_was_tried_at_head_and_not_at_the_commit_that_last_edited_the_test` in the half-day file) in `tests/test_evening_arms_claude_md_entry.py`, `test_half_day_rehearsal_claude_md_entry.py`, `test_monday_rules_claude_md_entry.py`, `test_more_tesla_warm_batches_claude_md_entry.py`, `test_night_quote_claude_md_entry.py`, `test_remove_spy_qqq_claude_md_entry.py`, `test_remove_pyth_claude_md_entry.py`, `test_take_profit_shadow_claude_md_entry.py` and `test_ui_layout_c_group1_claude_md_entry.py`. `test_half_day_rehearsal_claude_md_entry.py` is the one of the nine that is not among the 15 pinned files, so it joins the keep list for its self-check | each reads the pinned anchor, not the last edit | G0a |
| 4 | `tests/test_the_entry_tests_pin_their_revert_anchors.py` | the guard of rows 2 and 3 | G0a |
| 5 | `tests/test_paper_change_rows.py`, `tests/_paper_change_support.py` (`SEED_IDS`) | the whole-table row checks (X12): the exact id set, the pending set, the last listed commit | G0a; each group appends its row id; the go-live commit and the undo edit the stamps |
| 6 | `tests/test_paper_changes.py` and `tests/test_evening_arms_fix_round_1_part_b.py` in their G0 form | limited to the 14 seed ids (X12) | G0a |
| 7 | the removed-names list `tests/fixtures/removed_with_the_removal_of_5_dec_2026.json`, the three older lists, `tests/_model_layer_removed.py` (the helper), `tests/test_the_removed_names_list.py` | the list and its lazy-read helpers (`exists_or_removed`, `read_unless_removed`, `import_unless_removed`, `import_if_present`) | G0a starts it (empty); each group appends |
| 8 | `tests/test_pyth_is_gone.py` | its importer check is a list, not a count (the plan's `:603-611` change) | G0a (the `:603-611` part); G4 edits `:449-463` under R-F (2) |
| 9 | `tests/_order_sites.py`, `tests/test_order_sites_site_pin.py` | the SITE pin of the order sites of `app.py` and `engine.py` (R-F (1)) and its test | G0a |
| 10 | the differential test, its helper and golden; X19's runner and reference; X23's and X25's tests and support files (all in their G0 form) | the new checks of G0b | G0b |
| 11 | `CLAUDE.md` with the removal's entry; the removal's entry test; every test that reads `CLAUDE.md` and was edited to accept a dated note | the entry and its notes | PRE; each group that writes a figure's dated note (R-F (1)) |
| 12 | `docs/rules-snapshot/` | Step 0: the saved rules, settings, rule files and review skill (byte for byte) | G0a |
| 13 | `tests/removal_checklists/` | this folder (R-F's checklist, R-G's lists, the keep list, the generator) | G0a |

The kept tests that G0a edited under R-F (2) for a lazy read are NOT on the keep list: they pass on both trees, so the rollback may restore them to the
`34d2eecf` form. They are `test_learning_loop_claude_md_entry.py`, `test_night_21_nov_claude_md_entries.py`,
`test_review_learns_claude_md_entry.py`, and the order-site edits in 16 more files (`tests/_order_sites.py` is the one file they import). Restoring a file to
`34d2eecf` form on the rollback tree is correct only while the file's own checks hold on the old code, which they do (the old code is back).
Question for the coordinator: if a restored `34d2eecf` form of these files must also be on the keep list (to keep the lazy reads and the site pin on the rollback tree), say so; the list grows by those paths.
