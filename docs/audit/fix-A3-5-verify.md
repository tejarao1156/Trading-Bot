# Fix A3-5: independent verification

- **Commit under test:** `fd1e591`, "Opening drive: a hand-edited log row refuses its own date instead of emptying the whole proposer". Its parent is `617604c` (= `base_tsla`).
- **Claims to fix:** `survivors[72]` in `BLIND-RUN-A-2026-09-22.json`, unit compute-decide, class unhandled-exception, `src/tbot/compute/opening_drive.py`.
- **Diff:** `src/tbot/compute/opening_drive.py` (+55/-8) and the new file `tests/test_drive_log_malformed_row.py` (149 lines). No other file is touched, and `app.py` is not touched.
- **Verifier:** independent. I did not write this fix. Everything below comes from running the code, not from reading the author's report.
- **Date:** 2026-09-23.
- **Location of these notes:** worktree isolation refused a write to the main checkout's `docs/audit/`. These notes are therefore in the verifier worktree at `docs/audit/fix-A3-5-verify.md`, as an untracked file, and are the only file in that worktree's status.

## Verdict

| check | result |
|---|---|
| `ruff check src tests scripts` | clean ("All checks passed!") |
| Full suite, counted from the junitxml | **tests=3949, failures=0, errors=0, skipped=9** (240.5 s). 14 of these are the new tests. |
| Mutation proof of the new tests | 14 of 14 test nodes (6 functions) fail under at least one reinstated defect. 0 are decorative. |
| Call path from `tbot.app:main` | traced, and the fixed code is live on the proposer path and the fill path (§3) |
| Live-ledger replay: `rebuild_portfolio` then `build()` | **ok**. Both give cash 957.75 and float_equity 847.719137, which matches `/api/account` to the cent. |
| New `raise` statements | none. No `+` line in the source diff contains `raise`. The fix only removes raise paths. |
| Behaviour on real data | 1,056 `blocked()` cases on the live drive log: **0 differ** between base and fix |

**safe_to_merge: true.** No blocking item is open. One non-blocking residual is recorded in §6. It is not a regression.

## 1. Lint and suite

- Suite command: `.venv/bin/python -m pytest -q -p no:randomly -p no:cacheprovider --junitxml=...`, run from the worktree.
- `pyproject.toml` sets `pythonpath = ["src", "."]`, so pytest imports the worktree's `src`.
- Evidence that the run used the fixed code: the 14 new tests pass in it, and 12 of them fail against the base module (§2, M0). The main checkout's editable install resolves to the base code.
- Counts parsed from the junitxml root: tests 3949, failures 0, errors 0, skipped 9.
- `ruff check src tests scripts`: exit 0.

## 2. Mutation proof

Method:
- Each mutation was applied to a scratch copy of `src` (plus `pyproject.toml`, `tests/conftest.py` and the test file), never to the worktree.
- Only the new test file was run under each mutation, and failures were counted per test node from a junitxml.
- The copy was restored after every mutation.
- Baseline on the copy: 14 of 14 pass. After the final restore: 14 of 14 pass.

| mutation | failing nodes |
|---|---|
| M0: the whole base module (the shipped defect) | 12/14: malformed_row ×4, non_numeric_move ×4, non_finite_move ×2, recording_over_malformed ×2 |
| M1: `fires_on` non-dict guard removed | 6: malformed_row ×4, recording_over_malformed ×2 |
| M2: `blocked` non-dict guard removed | 4: malformed_row ×4 |
| M3: both non-dict guards removed | 6 |
| M4: `fires_on` non-dict row counted as 0 (free) | 6 |
| M5: `blocked` non-dict row permits (returns None) | 4: malformed_row ×4 |
| M6: `_recorded_move` bool check removed | 1: non_numeric_move[bool] |
| M7: `_recorded_move` isfinite check removed | 2: non_finite_move[NaN], [Infinity] |
| M8: `blocked` goes back to `float(prior)` | 6: non_numeric_move ×4, non_finite_move ×2 |
| M9: `record` uses truthiness (`if self.days.get(key)`) | 1: recording_over_malformed[null] |
| M10: `fires_on` reads a null row as absent | 2: malformed_row[null], recording_over_malformed[null] |
| M11: `blocked` reads a null row as absent | 1: malformed_row[null] |
| M12: the over-fix, where `load` rejects the whole file on any non-dict row | 7, including **a_malformed_row_on_another_date_does_not_retire_the_drive_today** |
| M13: `_recorded_move` always returns None (over-refusal) | 1: **a_well_formed_new_move_still_refires_after_the_fix** |
| M14: `_recorded_move` refuses numeric strings | 1: **a_well_formed_new_move_still_refires_after_the_fix** |

Per test function, the mutations that fail it:

| test function | nodes | failed by |
|---|---|---|
| `test_a_malformed_drive_log_row_refuses_the_drive_and_does_not_crash_the_proposer` | 4 | M0–M5, M10, M11, M12 |
| `test_a_non_numeric_recorded_move_refuses_rather_than_raises` | 4 | M0, M6 (the bool node), M8 |
| `test_a_non_finite_recorded_move_is_not_read_as_a_new_signal` | 2 | M0, M7, M8 |
| `test_a_malformed_row_on_another_date_does_not_retire_the_drive_today` | 1 | M12. It is a requirement-zero test and passes on the base code, as it should. |
| `test_a_well_formed_new_move_still_refires_after_the_fix` | 1 | M13, M14. It is a requirement-zero test and passes on the base code, as it should. |
| `test_recording_a_fill_over_a_malformed_row_repairs_it_rather_than_raising` | 2 | M0, M1, M3, M4, M9, M10 |

- **Genuine: 14 of 14 nodes. Decorative: 0.**
- The guard is tested in both directions:
  - Refusal is held by the four refusal tests.
  - Non-degradation is held by `another_date` (one damaged historical row must not retire the strategy) and by `well_formed_new_move` (a legitimate re-fire still passes, including a numeric-string move).

## 3. Call path from `tbot.app:main`

`main` (app.py:4779) → `build()` (app.py:4923, def at 3724):
- `OpeningDriveLog(path=data_dir/"opening_drive.json")` is built at app.py:4557, and `load()` runs in `__post_init__`.
- `_make_proposer(config, dashboard, drive_log)` is passed to the engine as `propose=` at app.py:4704.
- `_on_order` (app.py:4607) is passed as `on_order=`.

**Proposer path, once per 60 s tick:**
1. `Engine` tick, `self.propose(...)` at engine.py:1242. It is inside `try/except Exception`, which on any error clears `intents = []`.
2. The proposer calls `_opening_drive_intents` at app.py:3237. This call is outside the proposer's only try.
3. That calls `read_drive(...)` at app.py:2542.
4. `read_drive` calls `drive_log.blocked(...)` at opening_drive.py:723.
5. `blocked` reaches the new non-dict guard, then `fires_on` with its non-dict guard, then `_recorded_move`.

**Fill path:**
1. `Engine._record` calls `on_order` at engine.py:2422, inside try/except that logs "order not recorded".
2. `_on_order` calls `_note_opening_drive` (app.py:2833).
3. That calls `drive_log.record(...)`, which reaches `fires_on` and the new membership test.

**Other readers:**
- `fired_on` and `last_fire` have no caller in `src`.
- `dashboard.opening_drive_log` is assigned, but nothing in `web/api.py` reads its rows.
- The dashboard sees the drive through `state.opening_drive = reading` (app.py:2549). The refusal text reaches `result.errors` through `reading.describe()` when in the window.

**Boot and replay:**
- `rebuild_portfolio` (storage/trades.py:590) does not touch the drive log.
- `build()` only constructs and loads it.
- The fix adds no raise, so no boot or replay caller can newly traceback.

**Upstream and downstream:**
- **Writer:** `OpeningDriveLog.record`, on each drive fill, through `_on_order`. A hand edit is the only source of the malformed shapes.
- **Reader:** `blocked` and `fires_on`, from `read_drive`, on every in-window cycle (16–28 min after the open by default). The refusal is visible in the cycle's `errors` and in `state.opening_drive.why`.
- **Restart:** the file is reloaded by `load()`. A damaged row is refused for its own date only, and `record` overwrites it with a well-formed row. The count is carried as spent (`_UNCOUNTABLE + 1`) and never reset.
- **Venue:** there is one drive log per data directory, and it does not depend on the venue.

## 4. Live-ledger replay

How the copy was made and run:
- `~/.trading-bot/tbot.sqlite3` was opened `mode=ro` and copied **once** with the sqlite backup API into `<worktree>/.verify_tmp/data`, 120,356,864 bytes.
- The live `opening_drive.json` was copied from a read-only read, so that `build()` loads the real file through the fixed `load()`.
- `TBOT_DATA_DIR` pointed at the copy. `TBOT_ALLOW_WEBULL` and `OPENROUTER_API_KEY` were present but empty. `_WEBULL_ARMED_AT_START` was forced False. `socket.connect` was blocked, and 0 connects were attempted.
- On the first run, my harness opened the copy with a bare `sqlite3.connect`, with no `row_factory`. `rebuild_portfolio` then raised TypeError inside `load_fills`. That is a harness error, not a code error.
- The second run reused the same single copy and used the project's `tbot.storage.db.connect`. No second copy was made.

Results:
- **`rebuild_portfolio`: OK.** cash 957.75, float_equity 847.719137, 0 open lots with a nonzero quantity (14 zero-quantity entries).
- **`build()`: OK.** cash 957.75, float_equity 847.719137, 0 open. The drive log loaded with `readable=True` and 9 rows.
- Two messages appeared that do not come from this change:
  - "replay skipped 3 cross-venue fill(s)", which is pre-existing.
  - "DESK HALTED AT BOOT", which is expected with the venue disarmed.
- **The book matches the live API to the cent.** A read-only `GET /api/account` reported cash 957.7500342 and float_equity 847.719137.
- **Behaviour on the real drive log is unchanged.** Every date in the live file plus 2026-09-16 and 2026-09-23 was checked at 4 times of day × 8 moves (including None) × 3 limits: 1,056 `blocked()` calls. **0 differ** between the base module and the fix, and `fires_on` is identical on every row.
- The ledger copy and every other scratch file were **deleted**. Before these notes were written, `git status --porcelain --ignored` in the worktree was empty.

## 5. Probe of the survivor's own trigger (fix vs base)

| today's row | base | fix |
|---|---|---|
| `"fired"` (string) | AttributeError, and `record` also raises | refused: "not a record (str)". `record` repairs it with fires = spent+1. |
| `true` (bool) | AttributeError | refused, same as the string row |
| `move: "0.4%"` | ValueError | refused: "will not parse" |
| `move: 1e400` (inf) | **permitted (None)**: an unknown move read as new | refused |
| `{}` empty dict | refused. `record` resets fires to 1. | refused. `record` sets fires to 2 (conservative). |

## 6. Residual, not blocking

Two hand-edit shapes in the same class still raise **OverflowError**, which neither the pre-existing `except (TypeError, ValueError)` in `fires_on` nor the new `_recorded_move` catches:
- `"fires": Infinity` or `1e400`: `int(inf)` in `fires_on` raises. `blocked` raises, and so does `record`.
- `"move": <a 400-digit integer literal>`: `float(huge_int)` in `_recorded_move` raises.

Why I do not block on it:
- Both reproduce **identically on the base code**, so this is not a regression.
- Both need a deliberately absurd hand edit. `record` always writes an int count and a float or None move.
- Both are contained: `propose` is wrapped at engine.py:1242 and `on_order` at engine.py:2422, so a cycle never raises.
- Survivor 72's stated trigger (a string, list or other non-dict row, or a non-numeric move) is fully closed.

Suggested follow-up: add `OverflowError` to both except tuples, with a test named for it. That would make the new helper's docstring ("or `None` when it will not read as one") true for every JSON-representable value.
