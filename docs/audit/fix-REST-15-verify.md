# Fix group REST-15: independent verification

- **Commit verified:** `42f12394d14ccac23f2e6353d5b0274c34b9102b`, "Fix group REST-15: shared-connection readers take the lock; a touch carries its rule". Its merge-base with `base_tsla` is `e01f53e`.
- **Claims to fix:** survivors 128, 133 and 139 in `docs/audit/BLIND-RUN-REST.json`.
- **Method:** a detached checkout in my own worktree. I ran everything myself and did not read the author's report.
- **Verifier:** independent. I did not write this fix.
- **Where this file is:** the worktree isolation guard refused a write to the shared checkout's `docs/audit/`. These notes are therefore in the verifier's worktree at the same repo-relative path, `.claude/worktrees/wf_d2116be0-de7-41/docs/audit/fix-REST-15-verify.md`. Copy them across when collecting.

## Verdict: SAFE TO MERGE

| check | result |
|---|---|
| `ruff check src tests scripts` | `All checks passed!`, exit 0 |
| Full suite, counted from junit | **tests=5063, failures=0, errors=0, skipped=12**, 174.7 s. No testcase has a `<failure>` or `<error>` child. |
| New tests | 14 junit cases: 4 in the touch-rule file; 8 parametrised cases plus 2 in the lock file. One existing guard test in `test_dashboard_render.py` was widened. |
| Mutation-proven | **15 of 15**: all 14 new cases and the widened guard. Section 2 has the details. |
| Decorative | **0** |
| New `raise` statements in `src/` | none. The only `+` line matching `raise` is a comment. |
| Live-ledger replay | **ok**. Steps: `rebuild_portfolio` on the unmigrated copy, then `migrate` with the restatement, then `rebuild_portfolio`, then `build()`. Cash was $957.7500342 at every step, the same figure the live `/api/account` shows. |
| Blocking findings open | 0 |

## 1. Lint and suite

- `ruff check src tests scripts`: `All checks passed!`, exit 0.
- `pytest -q -p no:randomly -p no:cacheprovider --junitxml=...` ran over the whole tree.
  - junit `testsuite`: `tests=5063 failures=0 errors=0 skipped=12 time=174.738`.
  - The tests were counted by parsing the XML, not by reading the summary line.
- The replay script asserted that `tbot.__file__` resolved to this worktree's `src/` (it did, with `PYTHONPATH=src`). Without that, the editable install resolves to the main checkout, which I caught on my first attempt. For the suite and the mutations, pytest's `pythonpath = ["src", "."]` makes the worktree sources win. The mutation failures below confirm it.

## 2. Mutation proof

**Harness:** a script applied one textual mutation, ran only the named test in a subprocess with a 90 s kill, recorded the exit code and restored the file byte for byte. `git status` was clean afterwards.

| # | mutation (defect reinstated) | named test | result |
|---|---|---|---|
| M1 | `_decision_of_order` reads without `write_lock()` | `...outside_the_write_lock[ledger_join._decision_of_order]` | FAILS |
| M1 | same | `...[ledger_join.join_round_trips]` | FAILS |
| M1 | same | `test_a_reader_waits_while_another_thread_holds_the_lock` | FAILS |
| M1 | same | `test_every_shared_connection_read_in_the_request_path_is_under_the_write_lock` (the widened AST guard) | FAILS |
| M2 | `order_key_for` unlocked | `...[trades.order_key_for]` and the AST guard | both FAIL |
| M3 | `account_curve` unlocked | `...[trades.account_curve]` and the AST guard | both FAIL |
| M4 | `load_fills` unlocked | `...[trades.load_fills]` and the AST guard | both FAIL |
| M5 | `_book_dir_for_ledger` unlocked | `...[trades._book_dir_for_ledger]` and the AST guard | both FAIL |
| M6 | `db.has_column` unlocked | `...[db.has_column]` and the AST guard | both FAIL |
| M7 | `db.journal_mode` unlocked | `...[db.journal_mode]` and the AST guard | both FAIL |
| M8 | `_contract_id` unlocked | the AST guard | FAILS |
| M9 | the original survivor 133/139 defect: settle selects and updates only `touch_lookup_at IS NULL` | `test_a_touch_settled_under_the_superseded_rule_was_never_asked_again` | FAILS |
| M9 | same | `test_the_next_start_restates_an_old_rule_touch_through_migrate` | FAILS |
| M10 | the other direction: settle re-asks every fill on every start | `test_a_touch_settled_under_the_current_rule_is_never_asked_again` | FAILS |
| M10 | same | `test_a_touch_settled_under_the_superseded_rule_was_never_asked_again` | FAILS (its second pass is no longer a no-op) |
| M11 | `fill_residuals` blends the two rules (`current = True`) | `test_two_touch_definitions_were_served_in_one_column` | FAILS |
| M12 | `restated` is never counted | `test_a_touch_settled_under_the_superseded_rule_was_never_asked_again` | FAILS |
| M13 | settle writes the touch without a rule | the superseded, current-rule and two-definitions tests | all 3 FAIL |
| M15 | the write lock is made non-reentrant (`threading.Lock`) | `test_the_join_still_answers_the_same_under_the_lock` | FAILS (hung, killed at 90 s: the deadlock it exists to rule out) |
| whole | the four `src/` files reverted to `base_tsla`, new tests kept | all 14 new cases and the AST guard | 14 FAIL. `test_the_join_still_answers_the_same_under_the_lock` passes, as a requirement-zero test should on the old code. M15 proves that test. |

**Result:** every added test fails with its defect reinstated, so none is decorative.

### Coverage gap (non-blocking)

**M14:** I deleted the `_add_column(conn, "fill", "touch_rule", "TEXT")` line in `_migrate_v8`.
- **What stays green:** the new test file and the **entire suite**, 5063 tests.
- **Why nothing notices:** every test builds a fresh store from `schema.sql`, which declares `touch_rule` itself. The migration tests that rebuild a v7 store drop exactly `RESIDUAL_COLUMNS`, which on purpose excludes `touch_rule`.
- **Why it matters:** the live ledger is exactly the existing-store case. It is at v8 with 20 fill columns and no `touch_rule`, so this line is the only thing that adds the column there.
- **What the replay shows:** the real code does add the column on a copy of the live ledger (section 4).
- **What would happen without the line:**
  - `settle_fill_touch` returns a reason and logs nothing, because `looked_up=0` and `restated=0`.
  - `fill_residuals` selects `NULL AS touch_rule`, so every touch reads as unasked.
  - `/api/webull` would lose all its touches.
  - That is reporting-only and conservative, not a money path.
- **Recommendation:** a follow-up test named for the mistake, for example `test_a_v8_store_without_touch_rule_never_got_the_column`. It would build a store, `ALTER TABLE fill DROP COLUMN touch_rule`, stamp an old-rule touch, `migrate`, and assert the column exists and the touch was restated.

## 3. Call path from `tbot.app:main`

**Boot and replay path:**
- `main` (app.py:5071) calls `build()` (app.py:5215).
- `build()` calls `connect(config["sqlite_path"])` and then `migrate(conn)` (app.py:3993).
- `migrate` calls `_migrate_v8` (db.py:884), which does three things:
  - `_add_column(fill, touch_rule)`, which goes through `has_column`, now under the lock.
  - `backfill_fill_limits`.
  - `settle_fill_touch(conn, parquet_dir=None)` (db.py:860). This is its **only** caller.
- `settle_fill_touch` calls `_book_dir_for_ledger` (under the lock). That resolves `parquet_dir` from `load_config()` and only when `sqlite_path` is this ledger. It then re-asks the old-rule fills and logs `schema v8: ... N of them restated`.
- `build()` then calls `rebuild_portfolio` (app.py:4947), which calls `load_fills` (the read is under the lock; the `has_column` probes go through the locked `has_column`).

**Loop path:**
- `Engine._fill_key_base` reaches `order_key_for` (app.py:4908), which is under the lock. The docstring's raise contract is unchanged, because taking a lock raises nothing.
- `learning/loop.py:767, 891, 1128, 1175, 1247` call `join_round_trips` on the worker thread. That calls `_decision_of_order` (ledger_join.py:168), under the lock.

**Web path:**
- `_serve` runs the loop in a thread and uvicorn in the foreground.
- `/api/learning` (api.py:5875) calls `_readiness_view` (api.py:2052), which calls `join_round_trips` (api.py:2245) on a threadpool thread. This is the cross-thread pairing behind survivor 128, and it is now serialised.
- `/api/webull` (api.py:4671) calls `fill_residuals` (api.py:3431), which feeds `residual_summary` (api.py:3541). A touch taken under a superseded rule is served as unasked rather than summed. `fill_residuals` is the only reader of the touch columns in `web/`, `app.py` and `learning/`. The one other hit in `api.py` (line 3495) reads a row that `fill_residuals` produced.

**Status print:** `account_curve` (app.py:5517), under the lock.

**Upstream and downstream:**
- **Writer:** `settle_fill_touch`, run once per start inside `migrate`.
- **Reader:** `fill_residuals`, visible at `/api/webull`.
- **Across a restart:** the rule is stored on the row. The superseded touches are re-asked once and then never again (M10 and the replay's second pass both show this).
- **Venue:** this is per-fill and venue-agnostic. `fill.venue` travels in the same row.

**Deadlock and requirement zero:**
- `write_lock` is an `RLock`. Every newly locked reader is reached either with the lock already held (`_contract_id`, `_atomic`) or from a thread that holds nothing else.
- No reader waits on another thread while holding the lock.
- M15 proves the reentrancy test is real.
- No guard was added that could refuse a trade. `order_key_for` behaves the same way, only serialised.

## 4. Live-ledger replay

1. **Copy.** I copied `~/.trading-bot/tbot.sqlite3` **once** into the worktree with `sqlite3.connect("file:...?mode=ro", uri=True).backup(...)`. The copy was 146,939,904 bytes. The live file was opened only as `mode=ro`.
2. **Import check.** `tbot.__file__` was asserted to be under this worktree's `src/`.
3. **A. `rebuild_portfolio(connect(copy), 1000.0)` on the unmigrated copy (`touch_rule` absent):** it returned, with cash **957.7500342**. **ok**
   - It also logged the 3 known cross-venue refusals, which predate this fix.
4. **B. `migrate(conn, parquet_dir=~/.trading-bot/parquet)`, reading the live book only:** it returned v8, and `touch_rule` now exists. **ok**
   - It logged: `schema v8: asked the recorded book about 49 fills: 45 matched a snapshot, 4 are not covered by it, 0 left for the next start; 49 of them restated, having been settled under a superseded rule before 'quoted_at'`.
   - All 49 fills now carry `touch_rule='quoted_at'`.
   - 43 stored touch prices changed. Examples: fill 5 1.09 → 0.81, fill 6 0.93 → 0.59, fill 7 1.22 → 1.45 (fill 7 matches survivor 139's own measurement).
   - `residual_summary`: `touch_known=45`, `touch_unasked=0`, `touch_residual_usd=-18.0`, `limit_known=49`.
   - A second `settle_fill_touch` was a no-op: `looked_up=0`, `restated=0`, "every recorded fill has already been asked about".
5. **C. `rebuild_portfolio` after the migration:** cash **957.7500342**, unchanged by the migration. **ok**
6. **D. `build({TBOT_DATA_DIR: <copy dir>, TBOT_DRY_RUN: "true"})`:** it returned an `Application`. **ok**
   - It logged `replayed 46 fills from the ledger: cash $957.75, 0 open`.
   - It then halted at boot with `DESK HALTED AT BOOT`, the designed guard for a venue ledger with no venue armed.
   - Engine cash was 957.7500342.
7. **Cross-check.** A read-only `curl http://127.0.0.1:8787/api/account` returned HTTP 200 with `"cash":957.7500341999998`, which matches the replay to the cent.
8. **Cleanup.** The copy directory was deleted.

**What the next live restart will do:** `migrate` adds `touch_rule` to the live ledger. It restates the touches **only if** `_book_dir_for_ledger` resolves the live `parquet_dir`, which it does when the process's `TBOT_DATA_DIR` or `sqlite_path` is the live one. It logs the restatement once. Money is unaffected: cash was identical before and after the migration.

## 5. Non-blocking observations

1. **M14 coverage gap** (section 2). No test exercises adding `touch_rule` to an existing v8 store, which is the live ledger's case. The replay verified it empirically.
2. **A superseded fill with an unreadable or naive `filled_at`** is re-selected on every start and never updated. This matches the existing behaviour for NULL-lookup rows. It is a log line per start, not a fault.
3. **`TouchSettlement.restated` counts all 49 superseded fills,** including the 7 that were stamped "asked, not covered" under the old rule. That is accurate: they were re-asked.
4. **The Postgres mirror** will receive `touch_rule` through its `_add_missing_columns` path (`ALTER TABLE ... ADD COLUMN IF NOT EXISTS`), because `schema.sql` declares it. Whether the mirror propagates UPDATEs of already-mirrored fill rows was **not verified**. That question predates this fix, because touch settlement always updated rows in place.
5. **`db.journal_mode()`** has no production caller in `src/` today. It is locked anyway, and the test covers it.
6. **pytest-timeout is not installed,** so M15's hang was bounded by the harness's subprocess timeout.

## 6. Hygiene

- No order was placed, cancelled, amended or previewed.
- The live bot was not restarted or reconfigured.
- `.env` and the plists were untouched.
- The live ledger was opened only as `mode=ro`, and copied once.
- Every probe (the mutation harness, the replay script, the junit XML and log, the counter script), the ledger copy and the `__pycache__` and `.ruff_cache` directories were deleted from the worktree.
- `git status --porcelain --ignored` in the worktree shows only this notes file.
- The worktree is left detached at `42f1239`.
