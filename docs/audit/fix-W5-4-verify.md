# Fix W5-4: independent verification

**Verdict: safe_to_merge = true.** There are 0 blocking items.

- **Commit verified:** `6265a2d`, detached. Its parent is `1940b0b`, which is `base_tsla`.
- **Target:** `survivors[14]` in `docs/audit/BLIND-RUN-BCD-W5.json`. That entry is unit `api-1`, index 16, class `decorative-test`, severity COSMETIC. It says `NORMAL_CYCLE_NOTES` in `src/tbot/web/api.py` holds two signal-desk patterns, and no test guards the note/crash split on `/api/cycles`.
- **Change:** test only. `tests/test_web.py` gains 64 lines: one helper, `_signal_desk_entries`, and one test:
  `test_a_signal_desk_crash_is_not_hidden_as_a_grey_note_nor_its_routine_report_painted_red`
- **Production code:** no change under `src/`. The diff adds no `raise`.

| check | result |
|---|---|
| `ruff check src tests scripts` | **All checks passed!** (exit 0) |
| Full suite, counted from `--junitxml` (`-p no:randomly -p no:cacheprovider`) | **4,278 tests, 0 failures, 0 errors, 9 skipped** (479.3 s). 4,278 `<testcase>` elements, and the new test is among them and green. |
| Author's claim | 4,278 / 0 / 0 / 9. **Reproduced exactly.** |
| Added tests that fail with the defect reinstated | **1 of 1.** It failed under 12 of 12 mutations. |
| Decorative added tests | **0** |
| Call path from `tbot.app:main` | Traced (section 3) |
| Live-ledger replay: `rebuild_portfolio`, then `build()` | **ok / ok**. Cash $957.75, 0 open. |
| New `raise` statements | none. The diff is test-only. |

## 1. Lint and full suite

- `ruff check src tests scripts`: `All checks passed!`, exit 0.
- `pytest -q -p no:randomly -p no:cacheprovider --junitxml=...` over the whole tree:
  - junit reported `tests=4278 failures=0 errors=0 skipped=9 time=479.335`
  - no testcase had a `<failure>` or `<error>` child

## 2. Mutation proof

**Method:**
1. Copy `src/`, `tests/` and `pyproject.toml` into a scratch directory, so the full-suite run was not disturbed.
2. Apply one textual mutation.
3. Run only the named test.
4. Record the exit code and the first `E` line.
5. Restore the file.

pytest's `pythonpath = ["src", "."]` resolves inside the copy, so every mutation hit the code the test imported.

**Results:**

| # | mutation | named test | failing assertion |
|---|---|---|---|
| M0 | baseline, no mutation | **passes** | — |
| M1 | delete both desk patterns (the audit's own mutation) | **FAILS** | "routine report was painted as a failure" (paper and gated) |
| M2 | delete `"signal desk: "` only | **FAILS** | routine painted red (paper) |
| M3 | delete `"signal desk (paper-only"` only | **FAILS** | routine painted red (money-gated) |
| M4 | widen both patterns to `"signal desk"` | **FAILS** | "whole desk crashing was filed as a routine grey note" |
| M5 | widen only the first pattern to `"signal desk"` | **FAILS** | crash filed as grey note |
| M6 | `signal_desk.py` separator `": "` changed to `" - "` (producer drift) | **FAILS** | routine painted red |
| M7 | `app.py` crash reworded to `"signal desk: crashed: ..."` | **FAILS** | `crashed == [...]` equality |
| M8 | `_is_normal_cycle_note` always returns `False` | **FAILS** | routine painted red |
| M9 | `_is_normal_cycle_note` always returns `True` | **FAILS** | crash filed as grey note |
| M10 | `app.py` stops appending the crash note | **FAILS** | premise "one signal-desk entry" (0 == 1) |
| M11 | `signal_desk.py` gated prefix `"(paper-only"` changed to `"[paper-only"` | **FAILS** | routine painted red (gated) |
| M12 | crash reworded to `"signal desk (paper-only) crashed: ..."` | **FAILS** | `crashed == [...]` equality |

- M6, M7, M11 and M12 mutate the producers, not the pattern list. The test catches drift on either side, as the commit claims.
- After the run, every mutated file was restored from its in-memory backup, and the scratch copy was then deleted.

**Isolation of the new test:**
- I ran it under a `sys.addaudithook` plugin that watches `socket.connect`, write-mode `open`, any `open` under `~/.trading-bot`, and `sqlite3.connect`.
- It recorded **0 events** during the test call, which took 0.53 s.
- So the test makes no network call, writes nothing to disk and does not read the live data directory.
- Its `propose_signal_desk` patch is scoped to `monkeypatch`.

## 3. Call path from `tbot.app:main`

**Producer:**
- `main` (app.py:4779) calls `build()` (app.py:4923).
- `build` wires `propose=_make_proposer(config, dashboard, drive_log)` (app.py:4704) into the `Engine`.
- `app.run()` / `run_once()` calls `self.engine.tick(at)` (app.py:1057).
- `Engine.tick` calls `self.propose(snapshot, clusters, result)` (engine.py:1305).
- `_make_proposer`'s closure calls `propose_signal_desk(...)`:
  - When it returns, the routine note is `f"{prefix}: " + "; ".join(reports)`, where `prefix` is `"signal desk"` or `"signal desk (paper-only, money-gated: ...)"` (signal_desk.py:247-250).
  - When it raises, the `except` sets `"signal desk crashed: {type}"` (app.py:3317-3328).
  - Either way, `result.errors.append(signal_desk_note)` (app.py:3329-3330).

**Consumer:**
- `run_once` calls `self.dashboard.publish_cycle(result, ...)` (app.py:1120), which calls `record_cycle`, which appends to `state.cycles`.
- `/api/cycles` (api.py:5220) splits `c.errors` with `_is_normal_cycle_note` into `errors` and `notes` (api.py:5242-5243).
- The page fetches `/api/cycles?limit=30` (index.html:2513) and renders `c.errors` and `c.notes` separately (index.html:1014).

**What the test covers:** the test calls the real `_make_proposer` and the real `/api/cycles` handler. The only stage it skips is `Engine.tick` → `publish_cycle`, which it replaces with `state.record_cycle(cycle(errors=...))`. That stage passes `result.errors` through untouched.

**Upstream and downstream:**
- **Writer:** the proposer, once per trading-loop cycle.
- **Reader:** `/api/cycles`, then the dashboard cycle log.
- **Restart:** memory only. Nothing persists or replays.
- **Venue:** not per-venue. The paper and gated shapes are both exercised.

These agree with the commit message.

**Boot and replay:** there is no change under `src/`. `rebuild_portfolio` and `build()` cannot be affected by this diff. Section 4 confirms that empirically.

## 4. Live-ledger replay

1. **Copy.** I copied `~/.trading-bot/tbot.sqlite3` **once** into the worktree, using `sqlite3.connect("file:...?mode=ro", uri=True).backup(...)`. The copy was 122,269,696 bytes.
2. **Import check.** The script asserted that `tbot.__file__` resolves under this worktree's `src/`, and it did.
3. **`rebuild_portfolio(db.connect(copy), 1000.0)`:**
   - It returned.
   - Cash was **957.7500342**.
   - **Result: ok.**
   - My script's `count(*) from fills` probe failed on a wrong table name. That was my probe's error, not the code's, and it had no effect on the replay.
4. **`build({TBOT_DATA_DIR: <copy dir>, TBOT_DRY_RUN: "true"})`:**
   - Run from the worktree, which has only `.env.example`.
   - It **returned an `Application`**.
   - It logged `replayed 46 fills from the ledger: cash $957.75, 0 open`.
   - The broker was `StrandedBookBroker`, the designed boot guard for a Webull ledger without credentials.
   - Engine cash was 957.7500342.
   - **Result: ok.**
5. **Cross-check against the live bot.** A read-only `curl http://127.0.0.1:8787/api/account` from this sandbox returned HTTP 000, so the endpoint could not be reached from here. **The live cross-check was not verified.** The replay figure, $957.75, matches the one the A3-1 verifier recorded against the live bot earlier today.
6. **Cleanup.** The copy was deleted.

## 5. Non-blocking observations

1. **Two mutations fail on an equality with a literal, not on the red/grey split.** M7 and M12 fail on the premise `crashed == ["signal desk crashed: RuntimeError"]`. The split assertion never runs for them.
   - This is a hard-coded copy of the crash wording. A harmless rewording of the crash, for example `"signal desk failed: RuntimeError"`, would fail the test even though it still paints red.
   - Direction: brittle, never permissive. A dangerous rewording is also caught by this premise.
   - This does not make the test decorative.
2. **`pytest-randomly` is not installed in the venv.** `-p no:randomly` is therefore a no-op here. Order independence of the new test was not measured beyond the fixed-order full run.
3. **I did not live-run the dashboard against this change.** It is test-only, and the live bot runs `base_tsla` code, which has identical `src/`.

## 6. Hygiene

- No order was placed, cancelled, amended or previewed.
- The live bot was not touched.
- `.env` and plists were not touched.
- The live ledger was opened only with `mode=ro`, once.
- All scratch files were deleted: the mutation copy, the ledger copy, the junit xml and logs, the audit plugin and the scripts.
- After cleanup, `git status --porcelain --ignored` in the worktree shows only this notes file.
- The notes are written to the worktree copy of `docs/audit/fix-W5-4-verify.md`, because this agent is refused writes to the shared checkout.
