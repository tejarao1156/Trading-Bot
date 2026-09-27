# Fix W4-13: independent verification

- **Commit verified:** `db93cdf8ab4267bc0a4838d192edf03eebddddbe` ("Refuse naive shadow stamps; return degraded windows when unfiltered (W4-13)"). I checked it out detached in my own worktree and ran everything on it.
- **Parent:** `1940b0b`. base_tsla has moved on since then, to `3d91b9e` and then `cbfd3ae`.
- **Claims to fix:** survivors[39] and survivors[41] in `docs/audit/BLIND-RUN-BCD-W4.json`. These are storage-books #13 and #15, both triaged COSMETIC.
- **Verifier:** independent. I did not write this fix. Date: 2026-09-23.
- **Where these notes are:** the harness refused a write to the shared checkout, so this file is in the verifier worktree `.claude/worktrees/wf_cd197cf6-52c-40/docs/audit/`.

## Verdict: SAFE TO MERGE

| Check | Result |
|---|---|
| `ruff check src tests scripts` | All checks passed (rc 0) |
| Full suite (`--junitxml`), clean run | **tests=4287, failures=0, errors=0, skipped=9** (341.6 s) |
| Full suite, first run (under load) | 4287 tests, 1 failure, 0 errors. The failure was `test_news_to_trade_panel.py::test_the_rating_direction_and_band_are_the_ones_the_news_panel_published`, a recency-decay tolerance of 1e-6 exceeded by 3.5e-6 while my replay and mutation runs were competing for CPU. That test file passed 3/3 when run alone and in the clean full rerun. It does not touch any shadow code, so the failure is unrelated to this diff. |
| Tests added | 10, across 2 files |
| Mutation-proven | **10 of 10** (6 fail when the original defect is put back; 4 are guards in the other direction, each proven by an over-refusal mutation) |
| Decorative | **0** |
| Boot replay on a copy of the live ledger | rebuild_portfolio **ok**, build() **ok** |
| New `raise` introduced | none |

## 1. What the diff changes

The only production file touched is `src/tbot/storage/shadow.py`.

- **`record_shadow_candidate`:** a naive `cycle_at` or `resolve_after` is now logged and returns `False`. Before, it was stored as-is. Aware stamps are converted to UTC, as before.
- **`resolve_prediction`:** a naive `exit_at` is now logged and returns `False`. An aware `exit_at` is now stored in UTC; before, it was stored with whatever offset it arrived with.
- **`pending_predictions`:** a naive stored `resolve_after` is now logged and left pending. Before, it was guessed to be UTC and scored.
- **`graded_by_signal`:** `windows` is now always returned. `exclude_degraded` decides only whether the windows filter the rows.

None of the changes adds a `raise`. Every new refusal path is "log a warning, return False" or "log a warning and `continue`".

## 2. Mutation proof

**Method.** I copied `src/tbot` into a private directory and applied each mutation there. I ran the two new test files with `-o "pythonpath=<copy> ."` and read pass/fail per test from `--junitxml`. Afterwards I confirmed the copy's source was restored byte-for-byte, then deleted the copy. The worktree `src` was never edited.

**Reinstating the defect:**

| Mutation | Tests that FAILED |
|---|---|
| M1: original write path (convert only if aware; store naive as-is) | `test_a_naive_cycle_at_is_refused_rather_than_stored`, `test_a_naive_resolve_after_is_refused_rather_than_stored` |
| M2: original resolve path (no refusal, no UTC conversion) | `test_a_naive_exit_at_is_refused_rather_than_stored`, `test_an_eastern_exit_at_is_stored_in_utc_like_every_other_stamp` |
| M2b: remove only the naive-exit refusal | `test_a_naive_exit_at_is_refused_rather_than_stored` |
| M2c: remove only the exit_at UTC conversion | `test_an_eastern_exit_at_is_stored_in_utc_like_every_other_stamp` |
| M3: `pending_predictions` guesses naive as UTC again | `test_a_naive_resolve_after_is_left_pending_not_scored_as_utc` |
| M4: `graded_by_signal` returns `windows=()` when unfiltered | `test_the_unfiltered_report_still_shows_the_degraded_windows` |

**Other direction (requirement zero: the guard must not refuse legitimate stamps):**

| Mutation | Tests that FAILED |
|---|---|
| O1: record refuses aware non-UTC (Eastern) stamps | `test_an_aware_eastern_candidate_is_still_recorded_in_utc` (plus 4 others that depend on recording) |
| O2: resolve refuses everything | `test_a_utc_exit_at_from_the_option_book_is_still_resolved` (plus 3 others) |
| O3: `pending_predictions` drops aware rows too | `test_an_aware_due_row_is_still_returned_as_pending` |
| O4: the filter is never applied | `test_the_filtered_report_still_excludes_the_outage` |
| O5: resolve refuses non-UTC aware exit_at | `test_an_eastern_exit_at_is_stored_in_utc_like_every_other_stamp` |

Every one of the 10 new tests fails under at least one mutation targeted at the behaviour it names. None passes both ways.

## 3. Call path from `tbot.app:main`

1. `main` (app.py:4779) calls `_serve` or `_run_loop` (4963).
2. Both call `_supervised` (5015), which runs `Supervisor.supervise`, then `run()` (5033), then `Application.run` (1243).
3. `Application.run` calls `run_once` (954), which is wrapped in `try/except`.
4. `run_once` calls `self.engine.tick(at)`. `CycleResult.at` is `now.astimezone(ET)` (engine.py:862), so it is always aware.
5. `run_once` then calls `_record_history(result)` (1065), which is wrapped in `try/except`.
6. `_record_history` calls `_record_shadow_loop(result, snap)` (1429). That leads to two branches.

**Branch A:** `learning.shadow.record_forward_cycle` (app.py:1748, `try/except`) calls `storage.shadow.record_shadow_candidate` (learning/shadow.py:165).
- `cycle_at=result.at` is Eastern and aware.
- `resolve_after = result.at + hold` is aware.
- The refusal is therefore unreachable in production.

**Branch B:** `learning.shadow.resolve_due` (app.py:1759, `try/except`) calls `storage.shadow.pending_predictions` (learning/shadow.py:270), then `storage.shadow.resolve_prediction` (lines 323 and 336).
- `exit_at` is either `pred.resolve_after`, which is aware because `pending_predictions` no longer returns naive rows, or an option-book `snapshot_ts`.
- `snapshot_ts` is typed `pa.timestamp("us", tz="UTC")` (option_book.py:242). A naive series could not reach this call anyway, because the subtraction with an aware `resolve_after` above it would already have failed.
- `resolve_due` ignores the `False` return, which was already the case for database errors.

**`graded_by_signal`:** grep over `src` and `scripts` finds **no caller** at this commit or at base_tsla. It is a read-side helper with no reader today, as the audit's triage note said. The fix corrects what it returns but does not wire it in.

**Boot and replay paths:**
- `rebuild_portfolio`, `build` and `migrate` call none of the four changed functions.
- `normalise_prediction_timestamps` in `db.py` is unchanged.
- No new `raise` exists that could escape a boot or replay path.

**Upstream and downstream:**
- **Writer:** `record_forward_cycle`, which runs every cycle.
- **Readers:**
  - `resolve_due`, which runs every cycle.
  - `graded_by_signal`, which has no caller.
- **Across a restart:** rows persist in SQLite. A hand-edited naive row would remain pending permanently and log one WARNING per cycle. There are 0 such rows live.
- **Venue:** these functions are not per-venue.

## 4. Replay on a copy of the live ledger

1. **Copy.** I copied the ledger once: `sqlite3.connect("file:~/.trading-bot/tbot.sqlite3?mode=ro", uri=True).backup(...)` into `<worktree>/vtmp/replay/`, 122,621,952 bytes.
2. **Isolation.**
   - Non-unix sockets and DNS were blocked in-process.
   - `load_dotenv` was replaced with a no-op.
   - `_WEBULL_ARMED_AT_START` was False.
   - The script asserted that `tbot` imported from the worktree `src`.
3. **`load_fills`.** 49 fills.
4. **`rebuild_portfolio(conn, 1000.0)`.**
   - Cash 957.7500342, realised -40.00.
   - It logged 3 cross-venue simulator fills as refused. This is pre-existing and was reported by earlier verifiers.
   - **Result: ok.**
5. **The fixed code on the real record.**
   - `shadow_prediction` has 145 rows and 435 stamps, of which **0 are naive and 0 are non-UTC**. This matches the author's docstring claim.
   - 0 rows are unresolved, and `pending_predictions(now)` returned 0.
   - `graded_by_signal()`, filtered: 2 windows, 12 excluded, 145 rows read.
   - `graded_by_signal(exclude_degraded=False)`: **2 windows**, 0 excluded, 145 rows read. Before the fix this call returned 0 windows. Its describe() line now reads "0 excluded as degraded across 2 window(s)".
6. **`build({TBOT_DATA_DIR: copy dir, TBOT_DRY_RUN: true})`.**
   - Application returned. The log read "replayed 46 fills from the ledger: cash $957.75, 0 open".
   - The desk was halted at boot, which is the designed guard for an unarmed Webull ledger.
   - My script then raised an AttributeError on its own diagnostic line `app.broker`, *after* `build()` had returned. That is a verifier-script bug, not a product failure. It meant `app.close()` was not called before the process exited. I did not copy the ledger a second time to re-run it.
   - **Result: ok.**
7. **Cleanup.** The copy directory was removed in a `finally` block, and I confirmed it no longer exists.
8. **Live cross-check: not done.** A read-only `curl :8787/api/account` did not answer within 10-30 s on three attempts. launchd shows `ai.wybe.tbot` running (PID 19160), listening on 8787. I did not touch it. The replay figure of cash $957.75 and realised -40.00 matches the last verified figure in fix-A3-4-verify.md.

## 5. Merge notes (non-blocking)

- **Stale base.** The commit is built on `1940b0b`, while base_tsla is now `cbfd3ae`.
  - `git diff 1940b0b base_tsla` touches none of the files in this fix: `storage/shadow.py`, `learning/shadow.py`, or the two new tests.
  - The set of files calling the changed functions is identical in both trees.
  - A textually clean merge is therefore expected. The merger should still run the full regression after merging, as the process requires.
- **Log noise.** A naive `resolve_after` row, which can only come from a hand edit or a migration, is now held pending permanently and logs a WARNING every cycle. There are 0 such rows live, and the production writer cannot create one.
- **Dead code.** `learning.shadow.resolve_due`'s `TypeError` "mixed naive/aware" branch is now effectively unreachable, because naive rows are no longer returned. It is harmless.
- **No caller.** `graded_by_signal` still has no caller in `src` or `scripts`. That is a separate "built but never called" item and outside this group.

## 6. Housekeeping

- I deleted everything I created in the worktree: the ledger copy, the scripts, the junit XML files, the logs, the mutation source copy, `__pycache__` and `.ruff_cache`.
- The only remaining entry in `git status --porcelain --ignored` is this notes file.
- HEAD is still detached at `db93cdf`.
- Nothing was committed, merged, pushed or rebased.
- No order was placed, cancelled, amended or previewed at Webull.
- The live bot was not restarted or reconfigured.
- `.env` and the plist were not touched.
- I also removed the helper `py.sh` I had written to the session scratchpad.
