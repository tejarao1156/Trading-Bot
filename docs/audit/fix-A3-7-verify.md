# Independent verification of fix group A3-7 (commit 906260a)

- Verifier worktree: `.claude/worktrees/wf_23c05409-b7f-29`, detached at `906260a`.
- Parent commit: `617604c`.
- Target: `survivors[54]` in `BLIND-RUN-A-2026-09-22.json`.
  - Unit: app-2, `src/tbot/app.py:2627-2628`, a decorative-test class.
  - The clamp `min(earned.confidence, level.confidence_ceiling)` in `_opening_drive_intents` was guarded by no test.
- Date: 2026-09-23.
- This file was written to the worktree copy of `docs/audit/`. The agent's isolation refused a write to the shared checkout's path.

## Verdict: SAFE TO MERGE

| check | result |
|---|---|
| `ruff check src tests scripts` | All checks passed |
| Full suite (junitxml, parsed) | tests=3936, failures=0, errors=0, skipped=9 |
| Tests added | 1: `tests/test_opening_drive.py::test_the_ladder_ceiling_on_the_drive_was_only_ever_tested_at_l4` |
| Mutation-proven | 1 of 1. It killed 5 of 5 mutants, 2 of them in the requirement-zero direction |
| Decorative | 0 |
| Production code changed | none. The diff is 71 added lines in one test file |
| New `raise` | none. There is no production diff, so no boot, replay or rebuild caller is exposed |
| Live-ledger replay, `rebuild_portfolio` then `build()` | **ok**. It matches the live `/api/account` to the cent |
| Blocking findings open | 0 |

## 1. Lint and suite

- The suite was run with `-m pytest -q -p no:randomly -p no:cacheprovider --junitxml=... tests` from the worktree.
- pyproject's `pythonpath = ["src", "."]` puts the worktree's `src` first under pytest.
- Two things confirm the worktree code was under test:
  - A bare `import tbot` outside pytest resolves to the main checkout's editable install. That is why the replay prepended the worktree path and asserted `tbot.__file__`.
  - Every mutation of the worktree's `app.py` below changed this test's outcome.
- The junitxml testsuite attributes are tests=3936, failures=0, errors=0, skipped=9, time 251 s. A count of the `<testcase>` elements agrees: 3936, with 0 failure, 0 error and 9 skipped.
- These numbers match the commit message's claim of 3,936 / 0 / 0 / 9.
- `ruff check src tests scripts` reports "All checks passed!" (rc 0).

## 2. Mutation proof

Method:
1. Each mutant replaced the exact three-line block at `src/tbot/app.py:2629-2631` (the clamp plus the threshold compare).
2. The named test was run alone.
3. The file was restored from an in-memory original inside a `finally` block.
4. After all mutants, the test passed on the restored file, and `git status --porcelain --ignored` was empty after cleanup.

| mutant | what it reinstates | named test | failing assertion |
|---|---|---|---|
| M1 | clamp removed: `confidence = earned.confidence` (the survivor's exact defect) | **FAILS** | "an L3 cycle acted on 0.886, above the ladder's 0.75 ceiling" |
| M2 | clamp hard-coded to 0.75 regardless of level | **FAILS** | "the L4 control proposed nothing; ... 0.75 is below the 0.80 threshold" |
| M3 | ceiling refuses instead of holding: `return []` whenever the level's ceiling is below 1.0 (requirement zero) | **FAILS** | the L3 refusal message naming 0.75 and 0.80 is absent. The L3-default leg would also fail |
| M4 | threshold compared to the unclamped `earned.confidence` | **FAILS** | "an L3 cycle acted on 0.750, above the ladder's 0.75 ceiling" |
| M5 | clamp used only for the gate, with `meta["confidence"]` and the message carrying the unclamped value | **FAILS** | the refusal message reads 0.89, not 0.75 |

- The test genuinely guards the survivor's defect (M1).
- It also guards the defect in the opposite direction: a ceiling that refuses a legitimate trade (M2, M3). Its L4 control leg and its L3 default-threshold leg ("held at 0.75, not refused") are real assertions that each mutant trips. They are not ornaments.
- Counts: **1 guarding test, 0 decorative.**

Fixture sanity: the test asserts `earned > ceiling` up front. With the 30/30 record it computes earned = 0.886, which is above L3_REDUCED's 0.75. The test cannot pass vacuously if the fixture stops earning past the ceiling.

## 3. Call path from `tbot.app:main` to the fixed code

1. `tbot.app:main` (app.py:4779)
2. `build()` (app.py:4923)
3. `Engine(..., propose=_make_proposer(config, dashboard, drive_log), ...)` (app.py:4704)
4. `Application.run` / `--once` calls `self.engine.tick(at)` (app.py:1057)
5. `Engine.tick` (engine.py:797) builds `CycleResult(level=self.ladder.level, ...)` (engine.py:803). The level is recomputed from live health each cycle.
6. `self.propose(snapshot, clusters, result)` (engine.py:1242). It is wrapped in `except Exception`, so a cycle never raises.
7. The `propose` closure (app.py:3140) calls `_opening_drive_intents(snapshot, result, ...)` (app.py:3237), which runs whenever `drive_log is not None`.
8. The clamp itself: `confidence = min(earned.confidence, float(result.level.confidence_ceiling))` (app.py:2629-2630). The threshold compare follows at app.py:2631.

The path is wired from the entry point, and the code under test is live on every proposer cycle.

Upstream and downstream (production is unchanged, so these were checked, not modified):
- **Writer:** the input is `Calibration.path_performance["opening_drive"]`. The level comes from the ladder in `Engine.tick`, once per engine cycle.
- **Reader:** `_opening_drive_intents` on every proposer cycle.
  - The clamped value lands in `OrderIntent.meta["confidence"]`, as M5 demonstrates.
  - A refusal lands in `result.errors`.
- **Restart:** the level is recomputed on the first cycle and is not restored. Calibration is persisted separately. Neither is touched by this commit.
- **Venue:** the ceiling is per cycle level, not per venue.

## 4. Live-ledger replay

- `~/.trading-bot/tbot.sqlite3` was opened `mode=ro` (URI) and copied once, with the sqlite backup API, into `<worktree>/replay-a3-7/`. The copy was 120,373,248 bytes and includes WAL content.
- The run conditions were:
  - cwd was the worktree, which has no `.env`.
  - `TBOT_DATA_DIR` pointed at the copy's directory.
  - `TBOT_ALLOW_WEBULL` and `OPENROUTER_API_KEY` were set to empty.
  - `tbot.app._WEBULL_ARMED_AT_START` was forced False.
  - `socket.connect` and `create_connection` were blocked. Zero connection attempts were recorded.
  - `tbot.__file__` was asserted to resolve to the worktree.
- First attempt, a harness error on my side: I opened the copy with a bare `sqlite3.connect`, which has no Row factory. `load_fills` then hit `TypeError: tuple indices must be integers`. This is not a code defect: production `build()` uses `tbot.storage.db.connect`, and in that same run `build()` replayed the ledger successfully. I re-ran against the same single copy (no second copy) using the project's `connect()`:
  - **`rebuild_portfolio(conn, 1000.0)`: OK.** Cash 957.7500342, 0 open lots.
  - **`build()`: OK.** "replayed 46 fills from the ledger: cash $957.75, 0 open", level L0.
    - The "replay skipped 3 cross-venue fill(s)" error was logged. It predates this change and appears in the A-3 verification too.
    - "DESK HALTED AT BOOT" was also logged. It is expected with the venue disarmed. Neither message comes from this change.
- The live `/api/account` endpoint (read-only curl) reports cash 957.7500341999998, reserve 110.03, float_equity 847.719137 and 0 open positions. **The replay matches to the cent.**
- The copy directory was deleted afterwards, and its absence was confirmed.

## 5. Hygiene

- No order was placed, cancelled, amended or previewed.
- The live bot was not touched. Only read-only curls went to `/api/status` and `/api/account`.
- No `.env` or plist was edited.
- The worktree's `__pycache__`, `.ruff_cache` and `.pytest_cache` directories were removed. `git status --porcelain --ignored` was empty before this notes file was written.
- The session scratchpad directory is shared with concurrent verifier sessions:
  - My replay script was deleted.
  - `mutate.py` and `full.xml` had already been overwritten by another session (worktree -30). They were left alone rather than deleting another agent's working files.
  - My `app.py.orig` backup was already absent.
