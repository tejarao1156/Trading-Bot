# Fix W4-5: independent verification

- **Commit verified:** `feab151`, "Health rows say why; the all-or-nothing test now fails without its transaction".
- **Parent:** `1940b0b`. That is behind the current `base_tsla` (`3d91b9e`).
- **Claims to fix:** survivors 15 and 38 in `docs/audit/BLIND-RUN-BCD-W4.json`.
- **Worktree:** `.claude/worktrees/wf_cd197cf6-52c-37`, detached at `feab151`.
- **Verified:** 2026-09-23 by an independent verifier who did not write the fix. Everything below was run, not read from the author's report.
- **Where these notes are.** The task asked for `<repo>/docs/audit/fix-W4-5-verify.md`. The worktree-isolation guard refused writes to the shared checkout, so the notes are at the same relative path inside this worktree.

## Verdict: safe to merge

| Check | Result |
|---|---|
| `ruff check src tests scripts` | All checks passed (exit code 0) |
| Full suite, counted from junitxml | tests=4282, failures=0, errors=0, skipped=9 |
| Added or rewritten tests shown by mutation to catch their defect | 6 of 6 |
| Decorative tests | 0 |
| Boot replay on a copy of the live ledger | `rebuild_portfolio` ok, `build()` ok |
| Cross-check against the live bot | Matches to the cent |
| Merge onto current `base_tsla` (dry run with `git merge-tree`) | Clean, no conflicts |
| Blocking findings open | 0 |

## What changed

- **`src/tbot/storage/health_log.py`:** a new function `_why(health, now)`. The `detail` stored on each health transition now carries three things:
  - the failure text first, unchanged;
  - then what decided the status: the judged market-hours age against the cadence and the basis, or "sparse: judged on request success";
  - then the count of consecutive empty bodies, when it is not zero.
- **`staleness_s` is unchanged.** It still holds the wall-clock age.
- **`_why` never raises.** If it cannot compose a reason, it returns the failure text and the transition is still recorded.
- **Tests:** one new file with 5 tests. In `test_the_observability_tables_had_no_writer.py`, one test was rewritten and one assertion was loosened from `== "HTTP 503"` to `.startswith("HTTP 503")`.
- **Survivor 15 needed no production change.** The fix is the test: a trigger makes the second source's event insert fail part way through the write.

## 1. Lint and full suite

- **ruff:** `ruff check src tests scripts` printed "All checks passed!".
- **Suite command:** `.venv/bin/python -m pytest -q -p no:randomly -p no:cacheprovider --junitxml=...`, run from the worktree root.
- **junitxml totals:** tests=4282, failures=0, errors=0, skipped=9.
- **Which `src` the suite imports.** The venv's editable install points at the main checkout's `src`. The suite still imports the worktree's `src`, because `pyproject` sets `pythonpath=["src","."]`. I proved it: the main checkout's `health_log.py` has no `_why`, yet the 5 new tests that depend on it pass.

## 2. Mutation proof

- **Method:** one exact-string edit per mutant. The harness asserted that each anchor appeared exactly once.
- **Scoring:** a test counts as guarding only if pytest exited with code 1 (a test failure, not a collection error).
- **Restore:** after each mutant the file was restored byte for byte, and this was checked with `restored: True`.

| Mutant (defect put back) | Test | Result |
|---|---|---|
| M1: original defect, `detail = health.detail or None` | `test_a_weekend_healthy_row_did_not_say_its_age_was_judged_in_market_hours` | FAILS |
| M1 | `test_an_empty_body_degradation_recorded_no_cause` | FAILS |
| M1 | `test_a_sparse_feeds_empty_bodies_are_recorded_as_not_deciding_its_status` | FAILS |
| M1 | `test_the_failure_text_is_still_recorded_beside_the_reason` | FAILS |
| M10: judged age replaced by the wall clock | the weekend test | FAILS |
| M5: sparse branch disabled | the sparse test | FAILS |
| M6: empty-body count omitted | the empty-body test and the sparse test | both FAIL |
| M7: sparse feed told it "degrades at N" | the sparse test | FAILS |
| M8: failure text dropped | failure-text test and `test_an_outage_is_reviewable_after_it_has_recovered` | both FAIL |
| M9: failure text moved to the end | the same two tests | both FAIL |
| M2: `_why` try/except narrowed, so the exception reaches the outer guard | `test_a_reason_that_cannot_be_derived_does_not_cost_the_transition` | FAILS |
| M11: on a failure, return None instead of the failure text | the same test | FAILS |
| M3: `BEGIN IMMEDIATE` and `COMMIT` replaced by `pass` (survivor 15) | `test_the_all_or_nothing_test_passed_with_the_transaction_removed` | FAILS |
| M4: `ROLLBACK` replaced by `pass` | the same test | FAILS |

- **Expected passes, not failures.** Under M1, `..._does_not_cost_the_transition`, the all-or-nothing test and the outage test pass. That is correct: each guards a different defect, and each is killed by its own mutant (M2/M11, M3/M4 and M8/M9).
- **Every added or rewritten test function has at least one mutant that kills it.** That makes 6 mutation-proven tests and 0 decorative ones.
- **One modified test, not counted.** `test_an_outage_is_reviewable_after_it_has_recovered` is an existing test with a loosened assertion. It still catches the loss or reordering of the failure text.
- **Not re-run:** the audit's claim that the old `test_the_health_write_is_all_or_nothing` was decorative (29 of 29 passed with the transaction removed). That test is replaced by this commit, so the claim does not affect the merge.

## 3. Call path from `tbot.app:main`

**Writer**

- `main` → `_run_loop` / `_serve` → `Application.run` (app.py:1243) → `run_once` (954).
- `run_once` calls `_record_observability(at)` inside a `try/except Exception` (1074-1077).
- `_record_observability` calls `record_source_health(self.conn, self.registry, now)` inside its own `try/except` (1474-1477).
- `record_source_health` calls `_why(health, now)` only for a source whose status changed. That call sits inside the function's outer `try/except Exception`, which returns `[]`.
- `main --once` reaches `run_once` the same way (4958).

**Reader**

- `main --status` → `_print_status` → `outages(app.conn, limit=10)` prints `-- {detail}` (5250-5260).
- Nothing else in `src` reads `source_health` or `source_health_event`. `grep` shows no reader in `web/api.py`, the dashboard page or the Postgres mirror.

**Callers**

- `record_source_health` has exactly 1 caller in `src` or `scripts`: app.py:1475.
- `_why` has 1 caller: health_log.py:212.
- No boot path, replay path, `rebuild_portfolio` or `build()` reaches either one.

**New raises:** none. `_why` catches `Exception`.

**Purity**

- `staleness_s`, `effective_staleness_s` and `staleness_basis` (ops/health.py:219-330) assign no attribute of `self`, so `_why` changes no state.
- The event row's natural key `(source, at)` and its conflict handling are unchanged, so writes stay idempotent. `detail` depends only on `health` and `now`.

**Merged with the current base.** `git merge-tree --write-tree base_tsla feab151` gave the clean tree `8a6466b`. Between `1940b0b` and `base_tsla`, only `app.py` changed among the touched and neighbouring files. In the merged tree the caller (app.py:1519) and the reader (5542-5548) are both present and unchanged.

## 4. Replay on a copy of the live ledger

1. **Copy.** I copied the ledger once through `sqlite3.connect("file:~/.trading-bot/tbot.sqlite3?mode=ro", uri=True).backup(...)` into `<worktree>/_w45v_replay/`. The copy was 122,621,952 bytes.
2. **Isolation.**
   - Non-unix sockets and DNS were blocked in-process.
   - `WEBULL*`, `TBOT_*`, `SUPABASE*`, `DATABASE_URL` and `PG*` were removed from the environment.
   - `load_dotenv` was replaced with a no-op.
   - `_WEBULL_ARMED_AT_START` was False.
   - The script asserted that `tbot` imported from the worktree `src` and that `health_log._why` exists.
3. **`rebuild_portfolio(conn, 1000.0)`: ok.**
   - Cash 957.7500342, realised -40.00, 0 open. `positions` holds 14 keys, all closed lots at zero quantity; `open_positions` filters them out.
   - It logged the known 3 cross-venue simulator fills as refused. That was already the case before this commit.
   - The copy held 22 `source_health` rows and 473 event rows.
4. **`build({TBOT_DATA_DIR: copy, TBOT_DRY_RUN: true})`: ok.**
   - The log read "replayed 46 fills from the ledger: cash $957.75, 0 open".
   - The broker was `StrandedBookBroker`, with DESK HALTED AT BOOT. That is the designed guard for an unarmed Webull ledger.
5. **The fixed code on the real registry.**
   - `_why` was called on all 29 registered sources and none raised.
     - The 9 sparse sources returned "sparse: judged on request success, not content age".
     - The 20 non-sparse sources returned the basis "no content has been read from this source yet".
   - `record_source_health` on the copy wrote `[]`. Nothing had been polled, so no status changed.
   - `_print_status` rendered the source-health section from the existing rows without error.
6. **Cross-check.** A read-only `curl :8787/api/account` returned cash 957.7500341999998, realised_pnl -40.00000000000004 and open_positions 0. **The replay matches to the cent.**
7. **Cleanup.** The script deleted the copy directory in `finally` and printed `copy removed: True`.

## 5. Non-blocking observations

- **Some rows may state the empty-body cause twice.** On the live ledger, one existing motley_fool `degraded` row already carries "HTTP 200 carried no readable records (763 bytes), 3 in a row". So some live paths do set `detail` for empty bodies. After this commit such a row reads that text followed by "3 consecutive empty bodies (degrades at 3)". The repetition is cosmetic.
- **The commit sits behind `base_tsla`.** It merges clean, and its caller and reader are intact in the merged tree. I did not run the full suite on the merged tree; the merge-one-at-a-time regression covers that.
- **Old rows are not backfilled.** The author declared this. Transitions written before this commit keep the old `detail`.
- **Scratchpad housekeeping.** The session scratchpad is shared with other agents. My first two writes, `mutate.py` and `suite.sh`, landed on files of the same names that already existed and overwrote them. Every later file used a `w45v_` prefix. I deleted all the files I wrote.
- **What I left behind.**
  - This notes file is the only file left in the worktree.
  - Nothing was committed, merged or pushed.
  - No branch was moved, and HEAD is still detached at `feab151`.
  - Nothing was placed, cancelled, amended or previewed at Webull.
  - The live bot was not touched; the only contact was read-only curl.
