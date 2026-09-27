# Fix A2-10: independent verification

- **Verifier:** independent. I did not write this fix, and I did not rely on the author's report.
- **Commit under test:** `62551d9`, checked out detached in worktree `wf_b82cd86a-f33-62`.
- **Branch:** two commits on merge-base `617604c`:
  - `3d64fd5` adds `tests/test_the_hold_reason_write_was_guarded_only_by_a_grep.py`.
  - `62551d9` rewrites the engine half of `tests/test_trend_aware_hold.py::test_a_trend_extended_hold_is_explained_on_the_dashboard`.
- **Claimed target:** `survivors[12]` in `BLIND-RUN-A-2026-09-22.json` (engine-2, verification-gap, decorative-test).
  - The per-decision write `self.last_exit_look[pos.occ_symbol] = (str(decision.reason), decision.detail)` in `Engine._run_exits` was guarded only by a source grep.
  - That grep also matched both VENUE MISMATCH writes, so deleting the per-decision write left the full suite green.
- **Production code changed:** none. `git diff 617604c 62551d9 -- src` is empty. The change touches tests only, and no `raise` was added.
- **Where these notes are:** the harness refused a write to the shared checkout's `docs/audit/`, because this agent is isolated to its worktree. These notes are therefore in the worktree copy of `docs/audit/fix-A2-10-verify.md`.

## Summary

| check | result |
|---|---|
| `ruff check src tests scripts` | All checks passed, rc 0 |
| Full suite (junitxml root) | tests=3939, failures=0, errors=0, skipped=9 |
| Tests added or changed | 5 (4 new, 1 rewritten) |
| Mutation-proven | 5 of 5 |
| Decorative | 0 |
| Call path main -> fixed code | traced, see section 3 |
| Live-ledger replay: `rebuild_portfolio`, then `build()` | **OK / OK**. Cash 957.7500342, 0 open, realised -40.00. Matches live `/api/account` to the cent |
| Blocking issues open | 0 |
| **safe_to_merge** | **true** |

## 1. Lint and suite

- **Interpreter:** the repo's `.venv/bin/python` (3.12). The run used `-p no:randomly -p no:cacheprovider` and `PYTHONDONTWRITEBYTECODE=1`.
- **ruff:** `ruff check --no-cache src tests scripts` printed "All checks passed!" and exited 0.
- **Suite:** `pytest -q --junitxml=<scratchpad>/full.xml tests`. The junit root reports `tests=3939 failures=0 errors=0 skipped=9`.
- **Isolation and order:**
  - `tests/test_trend_aware_hold.py` alone: 19 passed. It imports fixtures from the new test module through `tests.` and resolves when run on its own.
  - The new file alone: 4 passed.
  - Both files together in reversed order: 23 passed.
  - `pytest-randomly` is not installed in this venv, so I could not test a shuffled order.

## 2. Mutation testing

**Method.** A script replaced one exact anchor in `src/tbot/engine.py` or `src/tbot/app.py`, asserting that the anchor occurs exactly once. It then ran the 4 new tests plus the rewritten test with `-rA`. Afterwards it restored the file byte for byte and asserted the restore. `git status --porcelain --ignored` was empty at the end.

| mutation | what it does | tests that FAIL |
|---|---|---|
| m1 | **defect reinstated**: the per-decision write (engine.py:2116-2117) deleted | all 5: new tests 1-4 and the rewritten dashboard test |
| m2 | always records `"hold"` whatever the decision | new test 4 (`test_a_closing_decision_is_recorded_as_well_as_a_hold`) |
| m3 | write moved inside `if not decision.should_close` (holds only) | new test 4 |
| m4 | write only when `should_close` (closes only) | new tests 1, 2, 3 and the rewritten dashboard test |
| m5 | detail replaced with `""` | new tests 1, 2, 3 and 4 |
| m6 | app.py:1143 carrier `self.dashboard.exit_looks = dict(self.engine.last_exit_look)` deleted | rewritten dashboard test only |

**Every test fails under at least one mutation:**

| test | killed by |
|---|---|
| `test_a_trend_extended_hold_records_its_reason_from_the_exit_stage_itself` | m1, m4, m5 |
| `test_the_positions_panel_serves_the_hold_reason_the_exit_stage_wrote` | m1, m4, m5 |
| `test_an_ordinary_hold_inside_the_clock_also_records_its_reason` | m1, m4, m5 |
| `test_a_closing_decision_is_recorded_as_well_as_a_hold` | m1, m2, m3, m5 |
| `test_trend_aware_hold.py::test_a_trend_extended_hold_is_explained_on_the_dashboard` | m1, m4, m6 |

- **The named regression:** the defect from `survivors[12]` is m1, and under it every added test fails. The survivor's own mutation no longer survives.
- **Genuine guards:** 5 of 5. **Decorative:** 0.
- **Both directions are covered:** a hold records `"hold"` (tests 1-3), and a close records its own reason rather than `"hold"` (test 4, via m2 and m3).

**Observations (not blocking):**

1. `test_the_positions_panel_serves_the_hold_reason_the_exit_stage_wrote` copies the dict itself, as `dict(eng.last_exit_look)`, rather than running `Application.run_once`.
   - It therefore does not guard the app.py carrier: m6 leaves it green.
   - The carrier is still guarded, but only by the pre-existing source-text assertion in the dashboard test (m6 kills it).
   - That assertion is a grep. A future edit could keep the text but make it unreachable. The survivor did not cover this, and this fix did not change it.
2. The api.py and index.html halves of the dashboard test are still substring checks, unchanged by this fix.
   - The `/api/positions` half is now also guarded behaviourally by new test 2, which reads the served row.
3. New test 2 asserts `hours_held > max_hold_hours`, and the endpoint measures `hours_held` against the wall clock (`dt.datetime.now(dt.UTC)`).
   - The fixture opens at 2026-09-22 10:00 ET, so the assertion holds for any wall clock after 12:00 ET that day.
   - It would fail only on a machine whose clock is set earlier.

## 3. Call path from `tbot.app:main`

**Writer**

1. `tbot.app:main` (app.py:4779).
2. `build()` (app.py:4923).
3. Either `app.run(max_cycles=...)` (app.py:5039, the loop thread under `--serve`) or `app.run_once()` (app.py:4958, `--once`).
4. `Application.run()` (app.py:1243) calls `run_once()` every cycle (app.py:1263).
5. `Application.run_once` (app.py:954) calls `self.engine.tick(at)` (app.py:1057).
6. `Engine.tick` (engine.py:797) calls `self._run_exits(now, marks, snapshot, started)` when `level.may_close` (engine.py:1095). That call sits inside a `try/except` that records `exits: ...` and does not raise.
7. `Engine._run_exits` (engine.py:2009) writes `self.last_exit_look[pos.occ_symbol] = (str(decision.reason), decision.detail)` for every open position (engine.py:2116-2117). This is the line under test.

**Reader**

1. `Application.run_once` copies the dict to `self.dashboard.exit_looks` (app.py:1143).
2. `/api/positions` reads `state.exit_looks` (api.py:3647) and serves `exit_reason` and `exit_detail` (api.py:3736-3737).
3. `index.html:2931` renders "held on trend".

**Upstream and downstream**

- **Writer and its cycle:** `_run_exits` runs once per open position on each tick's exit stage, on the 60s cycle.
- **Reader and where it is visible:** app.py copies the dict to the dashboard each cycle. `/api/positions` serves it, and the page shows it in the positions panel.
- **Across a restart:** the dict is held in memory only, so after `build()` it is empty. I observed `last_exit_look {}` and `dashboard.exit_looks {}` on the replay. The rows serve `exit_reason: null` until the first exit stage runs.
- **Which venue:** the dict is keyed by OCC symbol. A cross-venue refusal overwrites the entry with VENUE MISMATCH, which is guarded elsewhere.

**Raises:** no production code changed and no raise was added, so no boot, replay or rebuild path is affected.

## 4. Live-ledger replay

**Setup**

- `~/.trading-bot/tbot.sqlite3` was opened with `?mode=ro` and copied **once**, through the sqlite backup API, to `<worktree>/replay_data/tbot.sqlite3` (120,610,816 bytes).
- `TBOT_DATA_DIR` pointed at the copy. `sqlite_path` resolved inside the worktree, and I printed it to confirm.
- `TBOT_ALLOW_WEBULL` and `OPENROUTER_API_KEY` were set empty, and `app._WEBULL_ARMED_AT_START` was set to False.
- `socket.connect` and `socket.create_connection` were blocked.
- The harness asserted that `tbot.__file__` resolves inside this worktree.

**Results**

- **`rebuild_portfolio`: OK.** Cash 957.7500341999998, 0 open, realised -40.00000000000004.
- **`build()`: OK.** It logged "replayed 46 fills from the ledger: cash $957.75, 0 open".
  - It also logged the two ERROR lines previous verifiers recorded: "replay skipped 3 cross-venue fill(s)" and "DESK HALTED AT BOOT". The halt is expected with the venue disarmed.
  - Neither line comes from this change.
  - `engine.last_exit_look` and `dashboard.exit_looks` were both `{}` after `build()`.
- **It matches the live bot.** A read-only `curl /api/account` returned `cash 957.7500341999998` and `realised_pnl -40.00000000000004`, the same figures to the cent.
  - A read-only `curl /api/positions` returned `[]`, which is consistent with 0 open.

**Cleanup**

- `replay_data/` was **deleted** after the run.
- `ls -lt ~/.trading-bot` shows only the live bot's own writes.

## 5. Hygiene

- Every mutation was restored and the restore asserted. Before these notes were written, `git status --porcelain --ignored` in the worktree was empty. HEAD is detached at `62551d9`.
- Probe scripts and junit output stayed in the session scratchpad, outside the repo.
- The only file this verifier leaves in the worktree is this notes file.
- No order was placed, cancelled, amended or previewed. The live bot was not restarted or reconfigured. No branch was moved.
