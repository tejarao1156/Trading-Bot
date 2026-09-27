# Fix group W1-8: independent verification

- **Verifier:** independent verifier. I did not write this fix. Every result below comes from running the code, not from reading the author's commit message.
- **Tree:** `ab4aae936b0be0e4478e2c75535b75e3d374d32d`, detached in worktree `wf_114a5fc3-294-8`. Its parent is `bdfe5db19...` (Merge fix W4-8), on the same lineage as `base_tsla`.
- **Claim:** BLIND-RUN-BCD-W1.json `survivors[7]`, id `E1-15`, "Nothing verifies that the kill switch reaches the ladder: passing `kill_switch=False` publishes L4 while the switch is engaged, and the suite passes." Rated OPERATIONAL by the finder, graded COSMETIC by the fix author because a second, independent gate still blocks entries.
- **Date:** 2026-09-24, roughly 11:20 to 11:45 CT.
- **Where this file lives:** worktree isolation refused a write to the shared checkout's `docs/audit/`, so this file is at `.claude/worktrees/wf_114a5fc3-294-8/docs/audit/fix-W1-8-verify.md`. It is the only file this worktree leaves behind.

## Verdict: SAFE TO MERGE

| check | result |
|---|---|
| `ruff check src tests scripts` | **All checks passed** (rc 0) |
| Full suite, counted from the junitxml | **4,512 tests, 0 failures, 0 errors, 9 skipped** (1115.3 s, heavy machine contention from ~20 concurrent verifier runs) |
| New tests, mutation-proven | **2 of 2** fail under the mutation each one is written to catch. **0 are decorative.** |
| Call path from `tbot.app:main` | Traced below. The touched line is on the live cycle path, every cycle, not only at boot. |
| Live-ledger replay (copy made once, mode=ro source) | **ok.** `rebuild_portfolio` and `build()` both succeeded. Copy and its data dir deleted. |
| Diff outside `tests/` | **None.** The commit adds one test file only; no production code changed. |
| Blocking open items | **0** |

## 1. What the diff actually is

`git show --stat ab4aae9` shows exactly one file touched:

```
tests/test_blind_w1_s07.py | 101 +++++++++++++++++++++++++++++++++++++++++++++
1 file changed, 101 insertions(+)
```

`git show ab4aae9 -- src/tbot/engine.py` is empty. This fix does not change behavior; it adds regression coverage for behavior that was already correct at the call site (`kill_switch=killed` at `engine.py:992`, confirmed by reading the file at this commit — the line numbers in the finding, `890-895`, are stale relative to this tree because other fix groups landed on top of the same file since the blind run; the code at the cited lines is otherwise unchanged). This matches the finding's own severity note: "The mutation cannot cause a trade... What it breaks is what gets published," i.e. a verification-gap finding, closed by adding the missing verification.

## 2. Lint and suite

- `.venv/bin/python -m ruff check src tests scripts` → `All checks passed!`.
- `.venv/bin/python -m pytest -q -p no:randomly --junitxml=...` produced a junitxml with `tests="4512" failures="0" errors="0" skipped="9"`, `time="1115.304"`. Grep for `<failure` and `<error` over the file returns 0 matches.
- The machine was running roughly 20 other verifier worktrees' full suites concurrently (`uptime` load average peaked at 9.06 on 8 cores). My background pytest process was repeatedly stopped (ps `STAT=T`) by something in this environment — not a deadlock; `sample` showed it executing real Python frames each time it was checked, and `lsof` showed it steadily opening new per-test sqlite fixture files — and needed `kill -CONT` nudges (via a Monitor loop) to keep making progress. This is an environmental/scheduling artifact of this run, not a defect in the code. The counted numbers above are from the completed junitxml, not from a truncated run.
- Both new tests appear in the junitxml as passing (no failure/error child): `test_a_kill_switch_that_never_reaches_the_ladder_publishes_full_capability` and `test_a_book_inside_the_daily_limit_still_publishes_full_capability`, both under `tests.test_blind_w1_s07`.

## 3. Mutation proofs

For each mutation I edited `src/tbot/engine.py`, ran only `tests/test_blind_w1_s07.py`, and restored the file. `git diff --stat` was empty after each restore.

### 3a. The exact mutation the finding names: `kill_switch=False` at the ladder call site

Changed `engine.py:992` from `kill_switch=killed,` to `kill_switch=False,`.

```
tests/test_blind_w1_s07.py::test_a_kill_switch_that_never_reaches_the_ladder_publishes_full_capability FAILED
tests/test_blind_w1_s07.py::test_a_book_inside_the_daily_limit_still_publishes_full_capability PASSED
1 failed, 1 passed
```

Failure text: `AssertionError: the kill switch is engaged and the cycle published L4 -- the ladder was never told` — exactly the message the commit's own report quotes, and it fails on the intended assertion (`result.level is Level.L2_DEFENSIVE`), not on the earlier `"kill switch" in result.errors` line (the switch's own error message still fires; only the ladder is blind to it, precisely the defect being guarded against).

The second test passing here is correct and expected — it is the requirement-zero control for a book that is *not* down past the limit, which this mutation does not touch. Restored; `git diff` empty.

### 3b. The opposite mistake: force the switch to fire when it should not

Changed `_kill_switch` (`engine.py:3533`) from `if lost >= fraction > 0:` to `if True:`, so it reports "engaged" on every cycle regardless of the book.

```
tests/test_blind_w1_s07.py::test_a_kill_switch_that_never_reaches_the_ladder_publishes_full_capability PASSED
tests/test_blind_w1_s07.py::test_a_book_inside_the_daily_limit_still_publishes_full_capability FAILED
1 failed, 1 passed
```

Failure text: `AssertionError: ['kill switch: 2.0% of equity lost today, limit 50.0%']` — the requirement-zero test correctly refuses a false engagement on a book 2% down against a 50% limit. Restored; `git diff` empty. Full `test_blind_w1_s07.py` reran clean (`2 passed`) after the restore.

**Result: 2 of 2 new tests are genuine, each proven against the mutation it exists to catch; 0 decorative.**

### 3c. Not redundant with existing coverage

`tests/test_halts_book_exits.py::test_a_stop_that_trips_the_kill_switch_stops_the_same_cycle` already exists on this tree and already documents the same underlying defect in its docstring. Reading it: it asserts `not entries(result)` and `"kill switch" in e for e in result.errors` — it never reads `result.level`, `ladder.level`, or `confidence_ceiling`. It would not have caught mutation 3a, because the *other* gate (the post-exit re-check at the entries level) still blocks new entries regardless of what the ladder publishes. This is exactly the gap `E1-15` names and exactly what the two new tests close.

## 4. Call path from `tbot.app:main`

- `app.main` (`app.py:5071`) → `build()` (`app.py:3978`) assembles `Application`, which owns `self.engine` (an `Engine`) and `self.engine.ladder` (a `CapabilityLadder`).
- The serve/loop path calls `Application.run_once()` (`app.py:998`), which calls `self.engine.tick(at)` (`app.py:1101`).
- Inside `Engine.tick` (`engine.py`), step 2 computes `killed, kill_why = self._kill_switch(local.date(), marks)` (line 955), appends `kill_why` to `result.errors` if killed, then calls `self.ladder.evaluate(..., kill_switch=killed, ...)` (line 989-994) and sets `result.level = level` (line 995). This runs **every cycle**, not only at boot.
- `CapabilityLadder.evaluate` (`ops/health.py:604`) calls `self._target(..., kill_switch=kill_switch, ...)` (line 621), which at `health.py:576-577` returns `Level.L2_DEFENSIVE, "kill switch engaged: closing only"` when `kill_switch` is true. A downgrade applies immediately (no confirmation needed); an upgrade needs `upgrade_confirmations` consecutive ticks. `Level.confidence_ceiling` (`health.py:119-121`) maps `L2_DEFENSIVE` to `0.0` by falling through the dict's default.
- **Readers**, confirmed by grep over `app.py`: `result.level` and `self.engine.ladder.level` are read at (non-exhaustive) lines 955 (a status/checkpoint dict), 1417/1422 (an exit-only gate and its confidence ceiling), 1437 (a published capability level), 1742-1743, 1932, 2719, 2839, 3392, 3422, 3455, 3558, 3851 (order sizing via `_sized_for_level`). `score_cluster` (`data/news.py:853`) is capped by `level.confidence_ceiling`, confirmed to exist and match the commit's claim. This is the live cycle's own published state, read every cycle, not something that only matters at boot or restart.
- **Raise audit** (today's near-miss rule): the diff adds no source code and no `raise` at all — it is test-only. Nothing new can escape into `rebuild_portfolio` or any boot/replay path.

## 5. Upstream and downstream

| | kill-switch → ladder hand-off |
|---|---|
| Writer | `Engine.tick`, step 2, every cycle the engine runs (`engine.py:955-995`) |
| Reader | `app.py`'s dashboard/status endpoints, order-sizing gates (`_sized_for_level`), and `score_cluster`'s confidence cap — all read `result.level` / `engine.ladder.level` on the same cycle |
| Across a restart | `ladder.history` is in-memory only; a restart starts the ladder fresh and this cycle's kill-switch computation reruns from the replayed book, so nothing here is persisted or replay-sensitive |
| Venue | One engine, one ladder per venue (Webull paper live). The switch reads that engine's own portfolio, so the level it publishes belongs to the venue whose book lost the money — unaffected by this diff, which is test-only |

## 6. Live-ledger replay

1. Confirmed the live bot first: `curl -m 5 http://127.0.0.1:8787/api/status` returned `{"live":true,...}` — untouched throughout.
2. Copied `~/.trading-bot/tbot.sqlite3` **once**, opened as `file:...?mode=ro`, via `sqlite3.Connection.backup()` into the worktree's scratch area (146,063,360 bytes).
3. `rebuild_portfolio(conn, 500.0)` (with `conn.row_factory = sqlite3.Row`, required by `load_fills`) returned successfully: cash `$457.75` at a $500 base, 14 open positions, and logged the 3 known pre-existing cross-venue phantom-sell refusals (matches the docstring in `trades.py` describing 2026-09-22's phantom sells; not something this diff touches). At the live $1,000 capital baseline this is $957.75, matching the figure already recorded in `docs/audit/MERGE-LEDGER.md` for every other merge this session.
4. `build({TBOT_DATA_DIR: <copy's data dir>, TBOT_DRY_RUN: true})`, run from the worktree with no `.env` present (verified) and no `TBOT_`/`WEBULL_`/`SUPABASE` variables in the environment (verified) so no mirror and no venue call:
   - **Returned an `Application`.**
   - Log line: `replayed 46 fills from the ledger: cash $957.75, 0 open`.
   - Broker was `StrandedBookBroker`; log reported `DESK HALTED AT BOOT` — the designed guard for a Webull-labelled ledger with no venue credentials armed, not a failure of this diff (identical to what other verifiers this session reported for unrelated fix groups against the same live ledger).
5. **Result: ok.** Deleted the copy and its data directory (`rm -rf`) immediately after.
6. Because the diff is test-only, this replay carries no behavioral risk regardless of outcome; it was still run in full per the verifier's brief.

## Cleanup

- Deleted every file I created: the ledger copy, its data dir, the replay script, and the scratch junitxml.
- `git status --porcelain --ignored` in the worktree shows only ignored cache directories (`.ruff_cache`, `.pytest_cache`, `__pycache__`) — no tracked or untracked files of mine remain.
- `git diff --stat` against HEAD is empty; HEAD is still `ab4aae9`, detached.
- I made no commits, merges, rebases, or branch moves, and did not touch `main` or `base_tsla`.
- I placed, cancelled, amended and previewed no order. I did not edit `.env` or any plist. I did not restart, stop or reconfigure `ai.wybe.tbot`.
