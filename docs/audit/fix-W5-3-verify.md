# Fix W5-3: independent verification

> **Location note.** The orchestrator asked for these notes at the shared-checkout path, `<repo>/docs/audit/fix-W5-3-verify.md`. This agent is isolated to its own worktree, and the tool refused that write. The notes are therefore in the worktree copy, `.claude/worktrees/wf_dab13733-e67-13/docs/audit/fix-W5-3-verify.md`. Copy the file across if it belongs in the main checkout.

- **Commit verified:** `e21d34c` (detached), whose parent is `1940b0b`.
- **Claimed target:** `survivors[13]` in `docs/audit/BLIND-RUN-BCD-W5.json`. That entry is unit api-1, index 15, `defect_class: decorative-test`, severity COSMETIC. It says the Eastern-date conversion and the naive-timestamp refusal in `_readiness_view.entry_date` (`src/tbot/web/api.py:1854-1856`) had no test that would fail if either one regressed.
- **Diff:** `tests/test_readiness.py`, +76 lines, adding 2 test functions. **No file under `src/` changed.** The diff adds no `raise`.
- **Verdict:** **safe_to_merge = true**, with 0 blocking items open.

| check | result |
|---|---|
| `ruff check src tests scripts` | `All checks passed!`, exit 0 |
| Full suite (junitxml) | `tests="4279" failures="0" errors="0" skipped="9"`. I counted 4,279 `<testcase>` elements, 0 `<failure>` and 0 `<error>`. Time 367 s. |
| Added tests that fail with their defect put back | **2 of 2** |
| Added tests that pass with the defect in place (decorative) | **0** |
| Live-ledger replay: `rebuild_portfolio`, then `build()` | **ok / ok** |
| Tree after cleanup | `git status --porcelain --ignored` shows only this notes file |

## 1. Lint and suite

- I ran the suite from this worktree with `-p no:randomly -p no:cacheprovider --junitxml`.
- `pyproject.toml` sets `pythonpath = ["src", "."]`, so pytest imports the worktree's `src`. Without that setting, the venv would import the main checkout's `src`. The replay script asserted the import path separately (section 4).
- Both new tests are in the junit output under `tests.test_readiness`, and both passed.

## 2. Mutation proof

I ran both tests on unmutated code first: 2 passed. For each mutation below I edited `src/tbot/web/api.py`, ran the tests, then restored the file with `git checkout`.

**M1: date by UTC.** Line 1856 `return at.astimezone(ET).date()` becomes `return at.date()`. This is the audit's own mutation.
- `test_an_evening_decision_is_not_dated_to_the_next_utc_day` **FAILED** at `assert 1 == 2`, with the message "a 21:34 Eastern decision was dated to the next UTC day...".
- I also checked the test's second half separately, because it catches the error in the opposite direction:
  - Under M1, the one-session pair (10:00 ET and 20:30 ET on 9 Sep) gives `trading_days = 2`.
  - Restored, the same pair gives 1.
  - So the second assertion guards on its own, and a regression that only split sessions would still be caught.
- `test_a_naive_entry_time_is_undated_not_guessed_into_a_zone` passed under M1. That is expected: M1 leaves the naive-timestamp check in place.

**M2: drop the naive refusal.** Line 1854 `or at.tzinfo is None` is removed.
- `test_a_naive_entry_time_is_undated_not_guessed_into_a_zone` **FAILED** at `assert 0 == 1` on `undated`.
- I ran it three ways: the machine's own zone (America/Chicago, CDT), `TZ=UTC` and `TZ=America/New_York`. It failed in all three.
- So the guard does not depend on the host's time zone. The test asserts `undated == 1` whatever zone `astimezone` assumes for the naive value.
- The evening test passed under M2, as expected.

**Result:** each named test fails when its own defect is put back, so 2 of 2 guard and 0 are decorative.

**Both directions (requirement zero):**
- The naive test has an aware twin that is counted (`trades == 2`, `trading_days == 1`). So the guard is shown not to refuse a correctly stamped entry.
- The evening test covers both directions: two sessions merged into one, and one session split into two.

## 3. Call path from `tbot.app:main`

1. `main` (`app.py:4779`) with `--serve` calls `_serve` (`app.py:5064`).
2. `_serve` calls `uvicorn.run(create_app(app.dashboard))` (`app.py:5087`).
3. The route `GET /api/learning` (`web/api.py`, around line 5146) calls `_readiness_view(state)` in both of its branches (lines 5153 and 5160).
4. `_readiness_view` defines `entry_date`, which is called from `_from_reflection` (line 1926).
5. `_readiness_view` gets its inputs from two places:
   - `dashboard.learning_loop` is set at `app.py:4753` in `build()` and again at `app.py:1977` after each settle.
   - `dashboard.conn` is set at `app.py:4577`.

**Scope note, not a finding against this change.** `entry_date` runs only on the branch where `join.available` is false, meaning no ledger is attached. The live process attaches the ledger connection, so live readiness dates trips by `opened_on` from the round-trip join. The tested code is the fallback path. The commit message says this itself, under "venue".

**Upstream and downstream, checked against the code:**
- **Writer:** `LearningLoop.record` (`learning/loop.py:222`) sets `_entry[did]["at"] = now` from the cycle, on every decision.
- **Reader:** `_readiness_view` feeds `/api/learning` `readiness`, which the dashboard draws in its readiness panel.
- **Restart:** `save` writes `at` with `isoformat()` (`loop.py:1386`) and `load` restores it with `fromisoformat` (`loop.py:1530`), so the offset survives the restart.
- **Venue:** not per-venue.

**Boot and replay:** no source changed and no `raise` was added, so `rebuild_portfolio` and `build()` cannot be affected by this change. I replayed both anyway (section 4).

## 4. Live-ledger replay

1. **Copy.** I copied `~/.trading-bot/tbot.sqlite3` once, from a `mode=ro` URI connection via `.backup()`, into `<worktree>/w53_replay_data/`. The copy was 122,339,328 bytes.
2. **Import check.** The script asserted that `tbot.__file__` is under this worktree's `src/`, and the assertion held.
3. **`rebuild_portfolio(conn, 1000.0)`** returned cash **$957.7500342** with **0 open** positions. **ok.**
4. **`build({TBOT_DATA_DIR: copy dir, TBOT_DRY_RUN: true})`:**
   - It returned an `Application`.
   - It logged `replayed 46 fills from the ledger: cash $957.75, 0 open`.
   - The broker was `StrandedBookBroker`, with `DESK HALTED AT BOOT`. That is the designed boot guard for a Webull ledger with no credentials; the worktree has no `.env`.
   - **ok.**
5. **Readiness on the built app.** `_readiness_view(app.dashboard)` returned without raising. It showed trades 0, because the copy directory has no `lessons.json`.
6. **Cross-check against the live bot.** A read-only `curl :8787/api/account` gave cash 957.7500342, which matches the replay to the cent.
7. **Cleanup.** I deleted the copy and its directory.

## 5. Safety and cleanup

- I did not restart or touch the live bot and made no call to the venue.
- I did not edit `.env` or any plist.
- I restored both source mutations and confirmed with `git status --porcelain`.
- I removed the `__pycache__` and `.ruff_cache` directories I created, and my scratch files (the junit xml and two probe scripts). The only file left in the worktree is this notes file.
