# Fix group A-5: independent verification

- **Where these notes are:** the requested path (`<repo>/docs/audit/fix-A-5-verify.md` in the shared checkout) was refused by the worktree-isolation guard. These notes are in the verifier worktree's copy at the same relative path. Copy them across when collecting results.
- **Commit verified:** `138ab4c` ("The ladder's ceiling bound one signal on the desk, and four others acted past it"), checked out detached in verifier worktree `wf_1d328f88-92d-11`.
- **Claims to fix:** `survivors[70]` in `docs/audit/BLIND-RUN-A-2026-09-22.json` (compute-decide, MONEY). The capability ladder's L3 confidence ceiling (0.75) reached only the `conviction` desk signal. momentum, mean_reversion and negative_gamma, plus their mirrors, scored and acted as if at L4.
- **Files touched:** `src/tbot/compute/signal_desk.py` (+25/-1) and a new `tests/test_signal_desk_ceiling.py` (5 tests).
- **Verified:** 2026-09-23, roughly 01:05-01:40 CST, by an independent verifier (not the author).

## Verdict

**SAFE TO MERGE.** All four required checks passed. No finding blocks the merge.

| check | result |
|---|---|
| ruff check src tests scripts | clean ("All checks passed!", exit 0) |
| full suite (junitxml) | **3,904 tests, 0 failures, 0 errors, 9 skipped**, 416 s |
| mutation proof | 5 of 5 new tests guard something; 0 decorative |
| call path from `tbot.app:main` | traced, and the fix is on the live cycle path |
| live-ledger replay (`rebuild_portfolio` then `build()`) | **ok** |

## 1. ruff and the full suite

- Command: `.venv/bin/python -m ruff check src tests scripts` gave "All checks passed!".
- The suite ran with `PYTHONPATH=src python -m pytest -q -p no:randomly -p no:cacheprovider --junitxml=...` from the worktree.
- `pyproject` also puts `src` first on the path. I confirmed the worktree's `tbot` was the one imported.
- The junitxml `testsuite` reported tests=3904, failures=0, errors=0, skipped=9. There were 3,904 `<testcase>` elements and none carried a failure or error.
- The 5 cases from `test_signal_desk_ceiling.py` are among them.
- This matches the author's figure of 3,904.

## 2. Mutation proof of every new test

### Method

- The work ran in an isolated copy of `src` and `tests` in the scratchpad, so the worktree was never edited while the suite was running.
- Script: `mutate_a5.py`. For each mutation it rewrote `signal_desk.py`, ran the new test file with per-test junitxml, and then restored the file.
- Control M0 (unmutated) passed 5/5. Every mutation failed at least one test. Together these show the copy was the code under test.

### Mutations

| mutation | degraded_cycle_acted_on_... | every_desk_signal_scores_... | does_not_refuse_full_capability | already_under_ceiling_untouched | held_below_bar_graded_as_acted_on |
|---|---|---|---|---|---|
| M0 control | pass | pass | pass | pass | pass |
| M1 full revert, the original defect | **FAIL** | **FAIL** | pass | pass | **FAIL** |
| M2 cap line removed, `cleared` kept | **FAIL** | **FAIL** | pass | pass | **FAIL** |
| M3 only `cleared` reverted | pass | pass | pass | pass | **FAIL** |
| M4 cap 0.75 at every level (over-restricts L4) | pass | pass | **FAIL** | pass | **FAIL** |
| M5 cap at level-0.1 (over-restricts L3) | pass | pass | pass | **FAIL** | pass |
| M6 fix also shrinks confidence at L3 | pass | pass | pass | **FAIL** | **FAIL** |

### What each test guards

- **Against the defect (M1).**
  - `test_a_degraded_cycle_acted_on_desk_signals_the_ceiling_held_below_the_bar`
  - `test_every_desk_signal_scores_under_the_same_ceiling_at_l3`
  - `test_a_reading_the_ceiling_held_below_the_bar_was_graded_as_acted_on`
  - M3 shows the last of these also guards the `cleared` / `acted_on` half of the fix on its own. The author said so, and this run reproduces it.
- **Requirement zero (both directions).** These two pass under the original defect by design, because they are the "does not over-refuse" direction. Each fails under an over-restricting mutation, so neither is decorative.
  - `test_the_ceiling_does_not_refuse_a_full_capability_trade` fails under M4 (a ceiling applied at L4).
  - `test_a_reading_already_under_the_ceiling_is_untouched_at_l3` fails under M5 and M6 (a cap tighter than the level's, or one that touches confidence).
- **Count:** 5 of 5 mutation-proven, 0 decorative.

## 3. Call path from `tbot.app:main` to the fixed code

1. `tbot.app:main` (app.py:4702) calls `build()` (around app.py:4846). In `--serve`, `_serve(app, ...)` runs the loop.
2. `build()` constructs `Engine(..., propose=_make_proposer(config, dashboard, drive_log), ...)` (app.py:4627).
3. On each cycle, `Engine` sets `level = self.ladder.evaluate(...)` and `result.level = level` (engine.py:890-896). This is the writer: the ladder is re-evaluated every 60-second cycle from live health.
4. Also on each cycle, `intents = self.propose(snapshot, clusters, result)` (engine.py:1206) runs inside `try/except`, and a raise becomes a `result.errors` entry.
5. `_make_proposer.propose` builds the view:
   - It calls `publish_view(..., confidence_ceiling=result.level.confidence_ceiling)` (app.py:3077). That is why `conviction` already carried the ceiling.
   - It then calls `propose_signal_desk(..., level=result.level, readings_out=result.signal_readings)` (app.py:3230), wrapped in its own `try/except`.
6. `propose_signal_desk` does four things:
   - It reads `level_ceiling = level.confidence_ceiling` (signal_desk.py:159).
   - For each live signal and its mirror, it lowers `reading.ceiling` to that level (lines 207-208).
   - It computes `cleared` against `min(confidence, ceiling)` (lines 209-210).
   - It hands the capped reading to `_best_intent`, then `rank_contracts`, then `decision._capped(..., reading.ceiling)` (decision.py:599).
7. **Readers.**
   - The intents go back to the engine's gate and submit loop.
   - The readings (tag, direction, uncapped confidence, cleared) are consumed by `Application._record_signal_readings` (app.py:1613-1620), which writes `signal_reading.acted_on=bool(cleared)`.
   - `propose_signal_desk` has exactly one production caller: app.py:3230.
8. **Boot and replay.** `rebuild_portfolio` and `build()` never reach `propose_signal_desk`. No `raise` was added. The only new statement that could throw is `dataclasses.replace`, and only if `reading_for` returned a non-dataclass. It always returns `ConfidenceReading` or `None`. Even then, the caller's `try` at app.py:3240 would contain it.
9. **Restart.** Nothing new is persisted. The ceiling is re-derived every cycle.
10. **Venue.** The ceiling does not depend on the venue. `venue_is_remote` still feeds only `real_money_refusal`, which is unchanged.

## 4. Live-ledger replay

### Procedure

- Script: `replay_a5.py`, run with cwd set to the worktree so `load_dotenv()` found no `.env`. That kept the Postgres mirror and Webull arming off. `TBOT_DATA_DIR` pointed at the copy.
- The ledger was copied **once** from `~/.trading-bot/tbot.sqlite3`, opened `mode=ro`, through the sqlite backup API: 119,193,600 bytes.

### Results

- **`rebuild_portfolio`: OK.** It replayed 46 fills, giving cash $957.75 and 0 open lots. The 3 known 2026-09-22 cross-venue simulator fills were logged and skipped, not raised.
- **`build()`: OK.** It returned an `Application` with the same book, cash $957.75.
  - It logged the expected "DESK HALTED AT BOOT" line. That is the venue-book guard refusing a simulator, because this replay process had no Webull armed, and it is correct behaviour.
  - It did not raise.
- **Result: ok.**

### Cleanup

- The `_replay_a5/` directory (ledger copy, `mirror_queue.db`, `lessons.json`, `trials.json`) was deleted right after the run.
- No order was placed, cancelled, amended or previewed. The live bot was not touched.

## 5. Extra evidence: before/after behavioural sweep (requirement zero)

### Method

- Scripts: `probe_sweep_test.py` and `sweep_a5.py`, run in an isolated copy that was deleted afterwards.
- The same fixture chain was swept under the **pre-fix** and the **fixed** `signal_desk.py`, across 406 cases:
  - RSI overbought 55-97 and oversold 5-44
  - bars {0.40 shipped, 0.30, 0.44, 0.60, 0.70, 0.75, 0.80}
  - L4_FULL and L3_REDUCED
  - the default `decision_levels` (chart_cap 1.0, bar 0.40)

### Results

| check | measured |
|---|---|
| L4_FULL outcomes (intents, scores, graded readings) | identical before and after in 203 of 203 cases |
| L3 intents the fix added | 0 |
| L3 scores the fix raised | 0 |
| L3 intents above 0.75 after the fix | 0 (190 before) |
| L3 intents removed | 84, all in cases where the pre-fix score exceeded the ceiling |
| L3 intents removed at the shipped default bar 0.40 | 0 of 29 cases |
| graded readings flipped `acted_on` True to False | 38, all at L3 |
| graded readings flipped False to True | 0 |
| recorded tag, direction or confidence changed | none |

## Observations (not blocking; not part of this fix's scope)

1. **Wider sweep.** The shipped default bar did not bite in any L3 case of this sweep, so on the default configuration the fix changes graded `acted_on` more often than it changes intents. That is what the commit message says. It is not a regression.
2. **Pre-existing `cleared` semantics.** `cleared` is still judged on the reading, not on the contract score `rank_contracts` produces. For example, a reading can clear while every contract scores under the bar. This predates the fix and the fix does not widen it.
3. **The lab has the same pattern.** `tbot.research.lab` (lab.py:2461) also calls `reading_for` and does not apply the level ceiling to lab books. The finding and this fix cover the live desk only. The lab is a paper experiment path. I note it here for the tracker and did not verify whether it matters.

## Hygiene

- The worktree ended at detached `138ab4c`, and `git status --porcelain --ignored` shows only this notes file: caches were removed, and the ledger copy and probe copies were deleted.
- Nothing was written to the shared checkout.
