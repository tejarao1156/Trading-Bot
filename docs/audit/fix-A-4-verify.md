# Fix group A-4: independent verification

- Verified commit: `5e79345`, detached in a separate worktree. Group = `7b26f33` (fix and tests) + `5e79345` (test repair). Parent is `4dc7d6e`, which is the current `base_tsla`.
- Claims to fix: `survivors[69]` in `BLIND-RUN-A-2026-09-22.json`, rated MONEY. `lab_signals.mean_reversion` and `macd_cross` built their readings with `explain()` without passing `carried_by`, so both took the `"news"` default. As a result `combine_paths`' chart cap never held them.
- Verifier: independent. I did not write this fix. Run on 2026-09-23 between about 01:00 and 02:05 CST.

Where these notes are: the harness refused writes to the shared checkout, so they are in the verifier's worktree copy of `docs/audit/fix-A-4-verify.md` (`.claude/worktrees/wf_1d328f88-92d-2/docs/audit/`). The orchestrator may copy them to the requested path.

## Verdict: SAFE TO MERGE

Every check below was run, and none failed.

## 0. What changed (from `git diff 4dc7d6e 5e79345`)

- `src/tbot/research/lab_signals.py`: added `carried_by="chart"` to the `explain()` call in `mean_reversion` and in `macd_cross`, plus comments. Nothing else in the code changed: no new raise, no new branch, no signature change.
- `tests/test_lab_signal_provenance.py`: new file, 3 test functions, 8 parametrised cases.

## 1. Lint and full suite

- `ruff check src tests scripts`: **All checks passed** (exit 0).
- Full suite, run with `-p no:randomly` and counted from the junitxml (I did not read the summary line):
  - **3,907 tests, 0 failures, 0 errors, 9 skipped**, 149.5 s.
  - That matches the author's claim of 3,907.
  - All 8 `test_lab_signal_provenance` cases are in the xml and passed.
- Import check: the venv's editable install resolves `tbot` to the MAIN checkout's `src`. pytest's `pythonpath=["src", "."]` puts the worktree's `src` first, so the suite ran against this worktree's code. I set `PYTHONPATH=src` as well. My replay probe asserts the import path. It rejected the first run because that run was missing `PYTHONPATH`, and I re-ran it correctly.

## 2. Mutation proof (my own harness, outcomes read from junitxml)

Method: apply each mutant to `lab_signals.py`, run the new test file, restore. After every run, `git status` was clean.

| Mutant | What it does | Cases failing (of 8) |
|---|---|---|
| BASELINE | the fix as committed | 0 |
| **M0** | defect reinstated in both functions (`carried_by` removed) | **8** (every case) |
| M0a | defect reinstated in `mean_reversion` only | 4, all the mean_reversion cases |
| M0b | defect reinstated in `macd_cross` only | 4, all the macd_cross cases |
| M1a | over-fix: `mean_reversion` returns None | 4, including the two-direction test |
| M1b | over-fix: `macd_cross` returns None | 4, including the two-direction test |
| M2a | over-fix: `mean_reversion` strength clipped to 0.32 at the source | 2, including the two-direction test |
| M2b | over-fix: `macd_cross` strength clipped to 0.32 at the source | 2, including the two-direction test |
| M3 | both functions labelled `"structure"` instead | 4, only the label test |

Under M3 the cap tests still pass, because `"structure"` also maps to the chart instrument and is therefore still capped.

- **Genuinely guarding: 3 of 3 test functions (8 of 8 cases).** Every case fails when its own function's defect is reinstated.
- **Decorative: 0.**
- `test_the_chart_cap_is_the_only_thing_that_stops_a_chart_rule` checks requirement zero in both directions:
  - It fails for the defect.
  - It fails for both kinds of over-fix: switching the rule off, and clipping it at the source.
- These outcomes match the author's mutation table in the `5e79345` message.

## 3. Call path from `tbot.app:main` (traced in source)

1. `main()` (app.py:4702) calls `app = build()` (app.py:4846).
2. `build()` constructs `Engine(propose=_make_proposer(config, dashboard, drive_log))` (app.py:4627).
3. `_make_proposer` computes `chart_cap, act_threshold = decision_levels(config)` (app.py:3061).
   - `decision_levels` calls `effective_chart_cap(live_money=not dry_run, ...)` (app.py:3024).
   - The result is 0.32 whenever `dry_run` is off, against a 0.40 bar.
4. `Application.run` (app.py:1241) calls `run_once()`, which calls `Engine.tick` (engine.py:761). That calls `self.propose(snapshot, clusters, result)` (engine.py:1206), which is `propose()` inside `_make_proposer`.
5. `propose()` calls `propose_signal_desk(..., chart_cap=chart_cap, ...)` (app.py:3230). The call is wrapped in try/except.
6. `signal_desk.propose_signal_desk` calls `reading_for(view, name, invert=...)` (signal_desk.py:163), which calls `lab_signals.mean_reversion` or `macd_cross`. **This is the fixed code.**
7. From there: `_best_intent` → `rank_contracts(..., regime=None, chart_cap=chart_cap)` → `score_contract`.
   - `score_contract` builds `reading_path(name=reading.carried_by)` (decision.py:579-580), then `combine_paths(paths, chart_cap=chart_cap)`.
   - That is where the label now makes the cap bind.

There is a second caller. `build()` creates `StrategyLab.build(chart_cap=1.0 if learning_mode else CHART_CAP_WHEN_LIVE)` (app.py:4520-4523). Each cycle, `StrategyLab._run_entries` calls `reading_for` and then `rank_contracts(chart_cap=self.chart_cap)` (lab.py:2462, 2543).

- With learning mode on (cap 1.0), lab behaviour is unchanged.
- With learning mode off, the lab's mean_reversion and macd books are now capped, exactly like its momentum book.

The live bot reports `dry_run: false` on `/api/status` (read-only curl, 2026-09-23 about 01:10 CST), so the fixed path is the one that runs in production.

### Upstream and downstream

- **Writer:** the two lab_signals functions. They are called every 60-second trading cycle by the desk and every lab cycle by `StrategyLab`.
- **Readers of the label:**
  - `score_contract` / `combine_paths` (the cap).
  - `ContractSignal.carried_by`, which the lab journal and `LabTrade.carried_by` use.
  - The desk's order meta `carried_by` is the strategy tag (signal_desk.py:313). It is unchanged, so `calibration.path_performance` buckets and the reflection/`app.py:1883` path do not move.
- **Restart:** the reading is recomputed from the view every cycle and nothing about it is persisted or restored. Lab journal rows written before the fix keep `"news"`; history is not rewritten.
- **Venue:** the cap is venue-independent and comes from `dry_run`. The desk's `venue_is_remote` money gate is untouched.

## 4. Live-ledger replay

- Copied `~/.trading-bot/tbot.sqlite3` once into the worktree. The source was opened `mode=ro` and copied with the sqlite backup API, which includes the WAL (119,054,336 bytes).
- Ran against the worktree's `src`, with `SUPABASE_DB_URL` unset and no `.env` in the cwd:
  - **`rebuild_portfolio(connect(copy), 1000.0)`: OK.** Cash $957.75.
    - My first attempt used a raw `sqlite3.connect` without the project's `row_factory`. `load_fills` raised a TypeError inside my probe script, not in project code. I switched to `tbot.storage.db.connect`, which is what `build()` uses, and it passed.
  - **`build({"TBOT_DATA_DIR": copy_dir})`: OK.**
    - Replayed 46 fills: cash $957.75, 0 open.
    - The 3 known 2026-09-22 cross-venue simulator fills were skipped and logged. They were not raised.
    - Broker is `StrandedBookBroker`: the desk halted at boot as designed, because no venue was armed in the probe. No order was placed, cancelled or previewed.
  - Cash matches the $957.75 that `safe_merge` reported on the base.
- **Replay result: OK.** The copy and every file `build()` created beside it (`mirror_queue.db`, `trials.json`) were deleted.
- The fix adds no raise and touches no boot or replay path. `lab_signals` is not reached from `rebuild_portfolio`.

## 5. Notes that do not block

- **Deliberate behaviour change.** While `dry_run` is off, the desk's `mean_reversion`, `macd_cross` and their `_inverted` mirrors no longer propose on a chart-only reading that exceeds the 0.32 cap. Momentum already behaved this way. These are the trades the chart cap exists to refuse, and with no cap (1.0) both rules still propose at their pre-fix confidence. The tests check this, and M1/M2 prove it.
- **The audit's "better" suggestion was not taken:** make `carried_by` a required keyword on `explain()`. The remaining `explain()` callers that rely on the `"news"` default are `web/api.py:4403` (the news-cluster table) and `web/api.py:4663` (the watchlist's news-strength reading). Both genuinely are news, so neither is a live instance of this defect. The default is still a trap for the next chart-derived signal, and the tracker should keep it as a follow-up.
- **Cleanup:** I restored every file I edited and deleted every file I created (probes, junitxml, the ledger copy, the data dir files, `.ruff_cache`, `__pycache__`). The only thing left in the worktree is this notes file. The live bot was not touched: read-only curl only, no `.env` or plist edits.
