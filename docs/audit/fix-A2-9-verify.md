# Independent verification of fix A2-9 (commit ea89c6c)

Target: `survivors[11]` in `docs/audit/BLIND-RUN-A-2026-09-22.json` (unit engine-2, a verification gap). If `occ_symbol` at the engine's `_run_exits` -> `should_exit` call is blanked or dropped, the trend-aware hold is silently disabled, and no test noticed.

Verifier worktree: `.claude/worktrees/wf_b82cd86a-f33-52`, HEAD detached at `ea89c6c`. Parent: `617604c`. `base_tsla` is `820fe21`.

**Where this file is.** The task asked for these notes in the main checkout's `docs/audit/`. The worktree-isolation guard refused writes outside the worktree, so they are in this worktree's `docs/audit/fix-A2-9-verify.md`. Copy the file across if it is wanted there.

## Summary

| check | result |
|---|---|
| What the commit changes | one new test file only: `tests/test_a_blank_contract_silently_disabled_the_trend_hold_in_the_engine.py` (+234 lines). **No `src/` change.** |
| ruff check src tests scripts | "All checks passed!", exit 0 |
| Full suite (junit XML) | tests=3941, failures=0, errors=0, skipped=9. `<testcase>` elements counted: 3941, 0 failures, 0 errors. Exit 0. |
| Added tests | 6 |
| Tests that fail under at least one mutation | **6 of 6** |
| Decorative tests | **0** |
| Named test fails with the defect reinstated (`occ_symbol=""`) | yes |
| Live-ledger replay: `rebuild_portfolio`, then `build()` | **OK / OK**. Cash 957.75, 0 open, realised -40.00, reserve 110.03. Matches live `/api/account` to the cent. |
| New `raise` statements, or new callers on boot/replay paths | none. The commit contains no source code. |
| Merge with base_tsla | `git merge-tree --write-tree base_tsla ea89c6c` is clean (exit 0). The new file plus `test_trend_aware_hold.py` pass on `base_tsla`'s sources: all 28 dots, no F. |
| **safe_to_merge** | **true** |

## 1. Lint and suite

- `.venv/bin/python -m ruff check src tests scripts` printed "All checks passed!" and exited 0.
- The suite was run as `.venv/bin/python -m pytest -q -p no:randomly -p no:cacheprovider --junitxml=<scratch>/a2-9-ea89c6c/full_a29.xml`, with the worktree as cwd.
  - Root attributes: tests=3941, failures=0, errors=0, skipped=9, time 183.5s.
  - Counting the `<testcase>` elements gives the same result: 3941 cases, 0 failure, 0 error, 9 skipped.
  - All 6 cases from the new file are in the XML.
- **Harness note: my first suite run is discarded.** The session scratchpad root is shared with other concurrent verifiers. My `full.log`, `full.xml`, `defs.txt` and `mutate.py` there were overwritten by another agent. That run's output was not used. Every number above comes from a rerun whose files sat in a unique subdirectory (`a2-9-ea89c6c/`).

## 2. Mutation testing of every added test

Method:
1. Apply one mutation to `src/tbot/engine.py` or `src/tbot/risk/exits.py`.
2. Run only the new test file with junit output and list the failing cases.
3. Restore the file byte for byte. Every run printed `restored: True`, and `git status --porcelain` was empty afterwards.

These mutations are my own set. They include the survivor's exact mutation and the commit's six claimed mutations, which were re-run rather than trusted.

| # | mutation | failing cases (of 6) |
|---|---|---|
| 0 | control (no change) | 0 |
| M1 | **defect reinstated**: `occ_symbol=""` at the `_run_exits` call site | 3: call-hold, put-hold, through-tick |
| M2 | the `occ_symbol` argument deleted (falls back to the `""` default) | 3: call-hold, put-hold, through-tick |
| M3 | `occ_symbol` hard-coded to a call's symbol | 2: put-hold, put-against-rising |
| M4 | `trend=None` at the call site | 3: call-hold, put-hold, through-tick |
| M5 | the trend's sign lost (`abs(...)`) | 2: put-hold, call-against-falling |
| M6 | `tick` no longer notes the spot into `spot_trail` | 1: through-tick |
| M7 | `trend_favours` always True | 3: call-against-falling, put-against-rising, empty-trail-restart |
| M8 | a `None` trend treated as favourable | 1: empty-trail-restart |
| M9 | the call and put directions swapped in `trend_favours` | 5: every test except empty-trail-restart |
| M10 | `_run_exits` stops writing `last_exit_look` (the reader) | 6: all |

What each test is killed by:

| test | killed by |
|---|---|
| `test_a_call_riding_a_rising_underlying_is_held_past_the_clock_by_the_engine` | M1 M2 M4 M9 M10 |
| `test_a_put_riding_a_falling_underlying_is_held_past_the_clock_by_the_engine` | M1 M2 M3 M4 M5 M9 M10 |
| `test_a_call_against_a_falling_underlying_is_still_sold_on_the_clock` | M5 M7 M9 M10 |
| `test_a_put_against_a_rising_underlying_is_still_sold_on_the_clock` | M3 M7 M9 M10 |
| `test_an_empty_trail_after_a_restart_sells_on_the_clock_in_the_engine` | M7 M8 M10 |
| `test_the_trend_hold_reaches_the_desk_through_tick` | M1 M2 M4 M6 M9 M10 |

- **Genuine guards: 6. Decorative: 0.**
- **Requirement zero is covered in both directions:**
  - The hold is granted when the trend favours the position (the call/put hold tests).
  - It is refused when the trend is adverse (the two "still sold on the clock" tests) and when the trail is empty after a restart. Each of those also asserts that the engine actually closed on TIME.
- **Put coverage:** the put cases kill the hard-coded-call mutation (M3), which a call-only suite would miss.
- **Fixture sanity:** `_walk` asserts that the trail reads exactly the move it was fed. The tick test asserts `not result.errors` for each cycle, so a broken fixture fails loudly rather than passing vacuously.

## 3. Call path from `tbot.app:main` to the guarded code

1. `main` (app.py:4779) calls `build()` (app.py:3724). That builds the `Engine` (app.py:4680) and replays the book with `rebuild_portfolio` (app.py:4659).
2. Next comes `_serve` or `_run_loop`, which calls `_supervised`, which calls `Supervisor.supervise`. The supervisor calls the inner `run()` (app.py:5033), which calls `Application.run` (app.py:1243).
3. `Application.run` calls `run_once()` (app.py:954), which calls `self.engine.tick(at)` (app.py:1057).
4. `Engine.tick` (engine.py:797):
   - **Writer:** `self.spot_trail.note(snapshot.spot, now)` runs on each real chain fetch (engine.py:867), every cycle.
   - The exit stage runs `self._run_exits(now, marks, snapshot, started)` (engine.py:1095), gated on `level.may_close` and wrapped in try/except, so a cycle never raises.
5. `_run_exits` (engine.py:2009) calls `should_exit(... occ_symbol=pos.occ_symbol, trend=self.spot_trail.trend(now) ...)` (engine.py:2074-2095). That calls `trend_favours` (risk/exits.py:519).
6. **Reader:** `self.last_exit_look[occ] = (reason, detail)` (engine.py:2116) is copied to the dashboard as `exit_looks` (app.py:1143).

The four upstream/downstream questions:
- **Writer:** the ingest in `tick`, on each real fetch.
- **Reader:** `last_exit_look`, shown on the dashboard as `exit_looks`.
- **Across a restart:** the trail is in memory only. An empty trail yields `None`, which is not favourable, so the position falls back to the 2h clock. `test_an_empty_trail_after_a_restart_sells_on_the_clock_in_the_engine` pins that behaviour.
- **Venue:** the call site uses the book's own position symbol. No venue-specific branching is involved.

The new tests drive the production `_run_exits`, and in one case `tick`, with the engine's own `SpotTrail`. Nothing is stubbed between the writer and the reader.

## 4. Live-ledger replay

**Setup**

- `~/.trading-bot/tbot.sqlite3` was opened with `?mode=ro` and copied **once** into `<worktree>/replay_data/` using the sqlite backup API (120,410,112 bytes).
- `TBOT_DATA_DIR` pointed at the copy. I asserted that `sqlite_path` resolved inside the copy.
- `TBOT_ALLOW_WEBULL` and `OPENROUTER_API_KEY` were set but empty, and `app._WEBULL_ARMED_AT_START` was set to False.
- `socket.connect` and `create_connection` were blocked.
- I asserted that `tbot.__file__` is inside this worktree.

**Results**

- **`rebuild_portfolio`: OK.** Cash 957.7500342, 0 open, realised_pnl -40.00, fees_paid 2.24997, reserve 110.0308972.
- **`build()`: OK.** It logged "replayed 46 fills from the ledger: cash $957.75, 0 open".
  - Two ERROR lines also appeared: "replay skipped 3 cross-venue fill(s)" and "DESK HALTED AT BOOT". Both are expected with the venue disarmed, and prior verifiers recorded the same lines. This commit changes no source, so neither can come from it.
- **It matches the live bot.** A read-only `curl /api/account` returned cash 957.7500341999998, reserve 110.0308971999998, realised_pnl -40.00000000000004 and fees_paid 2.249965800000001. These agree with the replay to the cent.

**Cleanup:** `replay_data/` was deleted right after the run.

## 5. Hygiene and incidents

- The source files were restored after every mutation (byte comparison True).
- `__pycache__` and `.ruff_cache` were removed. `git status --porcelain --ignored` shows only this notes file.
- For the merge-compatibility run, I checked out `base_tsla` detached, wrote the test file temporarily, deleted it, and returned to `ea89c6c`. No branch was moved and no merge commit was made. `git merge-tree` only writes objects.
- **Incident, mine:** to stop my own stale wait loops, I ran `pkill -f "until grep -q"`. That pattern is not scoped to my own processes. It may also have killed a wait loop that another concurrent agent had started with the same shell idiom. It cannot touch the bot, the ledger or any test run. Any sibling verifier whose `until grep -q ...` wait died with exit 144 at about 04:22 local should re-arm its wait.
- My scratch directory `a2-9-ea89c6c/` in the session scratchpad was deleted. The files at the scratchpad root belong to, or were overwritten by, other agents and were left alone.
- No order was placed, cancelled, amended or previewed. The live bot was not restarted or reconfigured, and `.env` and the plists were not touched.
