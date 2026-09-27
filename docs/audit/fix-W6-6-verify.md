# Fix W6-6: independent verification

- **Commit verified:** `ce768a3` ("Fix W6-6: R17 release-window and expiry-boundary branches had no test guard"), checked out detached in a clean worktree.
- **Claims to fix:** `BLIND-RUN-BCD-W6.json` survivors[42] (TI-5) and survivors[43] (TI-6). Both are untested branches of `r17_no_premium_across_earnings`.
- **Diff:** `tests/test_risk_rules.py` +46 lines. It adds two tests and changes no source file.
- **Verdict: SAFE TO MERGE.**

Note on location: the worktree-isolation guard refused a write to the shared checkout's `docs/audit/`. This file is therefore at the same relative path inside the verifier's worktree (`.claude/worktrees/wf_2d53f486-b0c-62/docs/audit/fix-W6-6-verify.md`). Copy it to the main checkout's `docs/audit/` before you merge. It is the only file left in this worktree.

## Summary

| check | result |
|---|---|
| `ruff check src tests scripts` | exit 0, "All checks passed!" |
| Full suite (`--junitxml`, parsed) | 5,581 testcases, 0 failures, 0 errors, 10 skipped |
| New tests mutation-proven | **2 of 2**. 0 are decorative. |
| Other tests that kill the same mutants | none. With each mutant, the full suite fails on exactly one test: the named one. |
| Call path `tbot.app:main` to R17 | traced (§3) |
| Live-ledger replay (one `mode=ro` copy) | **ok**. `rebuild_portfolio` and `build()` both give cash 934.5101 and 0 open lots. The copy is deleted. |
| Merges onto `base_tsla` | cleanly. The `git merge-tree` result differs from `base_tsla` only by the same +46 lines. |
| New raise paths | none. No source changed. |

## 1. Lint and suite (measured)

- Ruff exited 0.
- I ran `.venv/bin/python -m pytest -q -p no:randomly --junitxml=…` from the worktree and parsed the XML.
  - It holds 5,581 `<testcase>`: 0 failure, 0 error, 10 skipped.
  - The testsuite attributes agree: tests=5581, failures=0, errors=0, skipped=10, time 201 s.
  - This matches the author's stated figure. I did not read the author's figure before counting.
- On the base: `src/tbot/risk/rules.py`, `src/tbot/data/events.py` and `tests/test_risk_rules.py` are byte-identical between `base_tsla` (488da63) and this commit's parent (edd98cd).
  - The diff shows nothing for those three paths.
  - The mutation results below therefore hold on `base_tsla` too.

## 2. Mutation testing

**Method:**
- I rsync'd the tree to the scratchpad and mutated only that copy. The worktree was never mutated.
- The pytest `pythonpath = ["src", "."]` setting puts the copy's `src` ahead of the editable install. The mutant failures prove the copy's code was imported, because the main checkout's `rules.py` was never touched.
- For each mutant I applied one exact-string replacement that occurs exactly once, ran the tests, and restored the bytes. I asserted the restore each time.
- Baseline: both new tests passed, and so did all of `tests/test_risk_rules.py`.

| mutant (defect reinstated in `src/tbot/risk/rules.py`) | T1 fomc_release_window | T2 expiring_on_the_announcement_date_itself | `test_risk_rules.py` whole file |
|---|---|---|---|
| M1 `if event is not None and event.kind == "macro":` becomes `if False:` (the TI-5 survivor) | **FAIL** | pass | FAIL (T1 only) |
| M2 `leg.quote.expiry >= announced_on` becomes `>` (the TI-6 survivor) | pass | **FAIL** | FAIL (T2 only) |
| M4 macro branch returns `Verdict.ok` before its `fail` | **FAIL** | pass | FAIL (T1 only) |
| M5 boundary moved to `announced_on + 1 day` | pass | **FAIL** | FAIL (T2 only) |
| M3 `announced_on = ev.when.date()` (UTC date, no Eastern conversion) | pass | pass | pass |

- **T1** `test_r17_refuses_a_new_position_inside_an_fomc_release_window` guards genuinely. It is killed by M1 and M4, and M2, M5 and M3 leave it green, so it is specific to the macro branch.
- **T2** `test_r17_refuses_a_contract_expiring_on_the_announcement_date_itself` guards genuinely. It is killed by M2 and M5, and M1 and M4 leave it green.
- **Full-suite confirmation.** I ran the whole suite once per survivor mutant, with junit parsed:
  - M1: 5,581 tests, 1 failed, `tests.test_risk_rules::test_r17_refuses_a_new_position_inside_an_fomc_release_window`.
  - M2: 5,581 tests, 1 failed, `tests.test_risk_rules::test_r17_refuses_a_contract_expiring_on_the_announcement_date_itself`.
  - A second run with both new tests deselected passed with rc 0 under each mutant. That reproduces the audit's "survived the full suite" finding: before this commit nothing guarded either branch.
- **M3 is out of scope, so it does not block.** Nothing in `tests/test_risk_rules.py` kills the UTC-date regression, because the fixture's next earnings entry is stamped before 19:00 ET and its UTC date equals its ET date. W6-6 does not claim that line. Whether another file guards it was not checked here. I note it as a possible follow-up only.

**Determinism of the new tests:**
- `ctx()` uses a fixed `TRADING_TS` of 2026-09-03 11:00 ET.
- T1 takes the first FOMC entry in `MACRO_SCHEDULE`: "FOMC statement Jan 28", 2026-01-28 14:00 ET, `kind='macro'`. It evaluates at that exact moment. I checked that `is_in_event_window` returns that macro event, not an earnings or deliveries blackout, so the test reaches the branch it names.
- T2 uses `TSLA_SCHEDULE`'s first earnings entry with an ET-converted date. The date is stable while the schedule is unchanged.
- Neither test reads the wall clock.

**Requirement zero (both directions):**
- The commit adds no guard and changes no production behaviour, so it cannot refuse a legitimate trade.
- The permissive direction of both branches was already pinned before this commit. `test_r17_allows_a_contract_that_expires_before_the_announcement` covers expiry. `test_the_fomc_window_does_not_reach_the_opening_drive`, `test_an_0830_release_window_closes_before_the_opening_bell` and `test_the_macro_calendar_does_not_eat_the_trading_year` in `tests/test_macro_calendar.py` cover the macro window. All were green in the full run.

## 3. Call path, from `tbot.app:main` to the code under test

1. `tbot.app:main` (app.py:5370) calls `build()` (app.py:5519).
2. Then `_serve(app, …)` or `_run_loop(app, …)` (app.py:5557-5558), then `_supervised(app)` (app.py:5692).
3. The supervised loop calls `app.run_once()` (app.py:1356).
4. `Application.run_once` calls `self.engine.tick(at)` (app.py:1144).
5. `Engine.tick` (engine.py:882) calls `evaluate(intent, ctx)` once per candidate (engine.py:1434), with a context recomputed per candidate.
6. `evaluate` (rules.py:980) iterates the default `RULES` (rules.py:958), which lists `r17_no_premium_across_earnings` (rules.py:972 in that list).
7. In R17, the macro branch is rules.py:855-871 and the boundary is rules.py:913.

Upstream and downstream:
- **Writer.** The hand-maintained `MACRO_SCHEDULE` and `TSLA_SCHEDULE` in `tbot.data.events`. R17 reads them on each call: `is_in_event_window` and `earnings_coverage` default to the module lists at call time.
- **Reader.** R17 runs inside every `evaluate` on the trading path. Its fail detail goes to the rejection log and `/api/refusals`.
- **Restart.** There is no state. The calendar is source.
- **Venue.** R17 is venue-agnostic.
- The commit changes none of these.

## 4. Live-ledger replay

- **Copy.** I made one copy through `sqlite3.connect("file:~/.trading-bot/tbot.sqlite3?mode=ro", uri=True).backup(...)` into `<worktree>/replay_ledger_w66/tbot.sqlite3` (152,899,584 bytes).
- **Import check.** The script asserted that `tbot` was imported from the worktree's `src`.
- **Environment.** No `TBOT_*`, `WEBULL_*`, `PG*` or `DATABASE_URL` variable was set, and the worktree has no `.env`.
- **`rebuild_portfolio(connect(copy), 1000.0)`: ok.**
  - Cash was 934.5101 across 15 symbol records, all at quantity 0, so the book is flat.
  - It logged the known cross-venue skip message for 3 simulator fills against Webull lots. That is existing behaviour and was not raised.
  - My first attempt passed a raw `sqlite3.connect` without the project's row factory. That was a harness error in my script, not in the code, and I reran on the same copy with `tbot.storage.db.connect`.
- **`tbot.app.build(env={"TBOT_DATA_DIR": copy_dir, "TBOT_DRY_RUN": "1"})`: ok.**
  - It logged "replayed 50 fills from the ledger: cash $934.51, 0 open".
  - The engine portfolio showed cash 934.5101, 15 records and 0 open.
  - It logged the expected ERROR "DESK HALTED AT BOOT", because there is no venue adapter in the replay. It did not raise.
- **Live check.** Read-only `GET /api/account` returned `cash 934.5100552`, which agrees to the cent.
- **Deleted.** `replay_ledger_w66/` was deleted after the replay. No order was placed, cancelled, amended or previewed. The live bot was not touched.

## 5. Housekeeping

- The scratch copy, the junit files and the replay scripts were deleted.
- `git clean -fdX` removed the ignored caches the suite created in the worktree.
- The only untracked file in the worktree is this notes file.
- HEAD is still the detached `ce768a3`. No branch was moved.
