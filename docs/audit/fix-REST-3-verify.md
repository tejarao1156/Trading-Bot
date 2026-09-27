# Independent verification: fix group REST-3 (commit a29fd0b)

- **Verified:** 2026-09-24, in worktree `wf_d2116be0-de7-3`, detached at `a29fd0bb7d7e`. Its parent is `bdfe5db`.
- **Claim:** fixes `survivors[67]` in `BLIND-RUN-REST.json`: TI-22, W7#67, final severity COSMETIC. That survivor is a non-strict xfail that hid `PlacedOrder.filled_quantity` summing signed fills.
- **Files changed:**
  - `pyproject.toml`: adds `xfail_strict = true`.
  - `src/tbot/broker/base.py`: adds `PlacedOrder.filled_units`, and `leaves_quantity` is now built on it.
  - `tests/test_broker.py`: the xfail test is replaced, and two tests are added.
- **Where this file is.** It was asked for at the main checkout's `docs/audit/fix-REST-3-verify.md`. This agent is isolated to its worktree, and a write to the shared checkout was refused. So the notes are in the worktree's `docs/audit/`, and the orchestrator needs to copy them across.

## Verdict

**SAFE TO MERGE.**

| Check | Result |
|---|---|
| `ruff check src tests scripts` | All checks passed (rc 0) |
| Full suite (junit, run twice) | tests=4512, failures=0, errors=0, skipped=8, xfail=0 |
| Tests added or rewritten | 3 |
| Tests that fail with their defect reinstated | 3 of 3 |
| Decorative tests | 0 |
| Traced from `tbot.app:main` | yes: log text only, no decision path |
| Boot replay on a live-ledger copy | ok: `rebuild_portfolio` ok, `build()` ok, cash matches live to the cent |
| Merge against current `base_tsla` | clean (`git merge-tree` reports no conflicts) |
| Blocking items | 0 |

## 1. Lint and suite

- `ruff check src tests scripts` printed "All checks passed!" with rc 0.
- The full suite ran with `pytest -q -p no:randomly --junitxml`.
- **Run 1.** The junit file was written to the shared scratchpad. Totals: tests=4512, failures=0, errors=0, skipped=8.
- **Run 2.** Another agent later wrote a file of the same name, so the suite was re-run with a junit path inside this worktree. Totals: tests=4512, failures=0, errors=0, skipped=8, time 186 s.
- All 8 skips are `pytest.skip`: network, live-host and record-dependent tests. There are no xfail entries.
- Both new test names appear in the junit file, and the old xfail name does not.

## 2. Mutation testing

The mutations were applied to the worktree files from an in-memory copy of the originals and restored after each run. Afterwards `git status` showed the tracked files unchanged.

| Mutation | spread test | SELL-2 test | xfail_strict test |
|---|---|---|---|
| none (baseline) | pass | pass | pass |
| M1: `filled_units` returns the signed `filled_quantity` (the defect) | **FAIL** | **FAIL** | pass |
| M2: drop `abs()` from the per-leg count | **FAIL** | **FAIL** | pass |
| M5: remove `xfail_strict = true` | pass | pass | **FAIL** |
| M6: `xfail_strict = false` | pass | pass | **FAIL** |

- **`test_a_non_strict_xfail_hid_a_filled_spread_reading_zero_units_filled`** genuinely guards. It fails under M1 and M2.
- **`test_a_partially_filled_sell_read_as_minus_one_unit_filled`** genuinely guards. It fails under M1 and M2.
- **`test_a_non_strict_xfail_could_neither_pass_nor_fail_the_suite`** genuinely guards. It fails under M5 and M6.
  - It pins configuration, so it was also checked for real effect with a probe file holding an xfail that passes.
  - With the commit's pyproject, the probe gave `FAILED ... [XPASS(strict)]` with rc 1.
  - With `xfail_strict` removed, the probe gave `X` with rc 0.
  - So the setting does turn a silent XPASS into a red build.

**Result:** 3 of 3 tests are mutation-proven. 0 are decorative.

**Behaviour the new tests do not cover but existing tests do.** These aspects were carried over from `leaves_quantity` and are not claimed as new.
- **M3: `max` instead of `min` over legs.** The three new tests pass. `test_a_partially_filled_sell_reported_more_left_than_it_was_sent_for.py::test_a_combo_with_one_leg_short_of_the_other_was_counted_as_filled` fails, because `leaves_quantity` now reads `filled_units`.
- **M4: ignore the leg ratio.** The three new tests pass. `...::test_a_ratio_leg_was_counted_in_contracts_not_in_units_of_the_order` fails.

**Refactor equivalence.** Old `leaves_quantity` and new `max(intent.quantity - filled_units, 0)` have identical arithmetic line for line. Both give `default=0` for no legs, so both return `intent.quantity` in that case. All existing `leaves_quantity` tests pass unchanged, in `test_broker.py`, `test_webull_broker.py` and the partially-filled-sell file.

**Global `xfail_strict` against current `base_tsla`.** `base_tsla` (41a3271) is 55 commits ahead of this commit's parent.
- At `base_tsla` there are 4 xfail markers in total.
- 3 already carry `strict=True`: `test_an_unknown_was_served_as_a_definite_answer.py:68`, `test_the_blockers_panel_measured_a_contract_the_desk_never_buys.py:71` and `test_the_mandate_panel_overstated_the_free_float.py:28`.
- The 4th is the `test_broker.py:398` marker that this commit removes.
- There are no imperative `pytest.xfail()` calls.
- So the global setting changes the outcome of no existing test after merge.
- `git merge-tree --write-tree base_tsla a29fd0b` merged cleanly, and `base_tsla` has not touched `base.py`, `test_broker.py` or `pyproject.toml` since `bdfe5db`.
- The full suite was not re-run on the merged tree. That run belongs to the merge step.

## 3. Call path from `tbot.app:main`

The call path:
- `tbot.app:main` (app.py:5071)
- `build()` (app.py:5210)
- `Application.run` / `run_once` (app.py:1287 / 998)
- `Engine.tick` (app.py:1101)
- then either of these two branches:
  - the entry path, `broker.submit`, then `_cancel_remainder(order, result)` (engine.py:1424)
  - `_run_exits` (engine.py:1158), then `_cancel_remainder(order)` (engine.py:2368)
- then `log.warning("cancelled %d of %d still working ...", order.leaves_quantity, ...)` (engine.py:2611-2613)
- then `PlacedOrder.leaves_quantity`
- then `PlacedOrder.filled_units`

What this path covers:
- **Only reader.** `grep` over `src/` finds no other reader of `filled_units` or `leaves_quantity`.
- **Log text only.** The value is used only in log text, after the cancel has already been sent, so it drives no decision, size or order.
- **`filled_quantity`** is unchanged, and so are its readers: the Webull adapter's `abs()` log lines and `test_boot_venue_guard`.
- **Replay and boot.** `storage/trades.py` and `app.py` do not read `filled_units`, `leaves_quantity` or `filled_quantity`, so `rebuild_portfolio` never touches the changed code.
- **No new `raise`.** The diff adds no `raise` anywhere, so no boot or replay path gains an exception.
- **Author's upstream/downstream statement matches the code:**
  - The writer is the fills on `PlacedOrder`.
  - The only reader is the `_cancel_remainder` warning.
  - The value is derived and never persisted, so a restart rebuilds the same value.
  - It is venue-agnostic.

## 4. Live-ledger replay

**Copy.**
- `~/.trading-bot/tbot.sqlite3` was opened with `mode=ro` and copied once into the worktree with the sqlite backup API.
- `lessons.json`, `calibration.json` and `opening_drive.json` were copied beside it.

**Isolation.**
- Socket `connect`, `create_connection` and `getaddrinfo` were blocked.
- `load_dotenv` was a no-op.
- `TBOT_*`, venue, database and LLM variables were stripped.
- `TBOT_DATA_DIR` pointed at the copy, with `TBOT_DRY_RUN=true`.
- `tbot` was asserted to be imported from this worktree's `src`, and `PlacedOrder.filled_units` was asserted to exist.

**First attempt: harness error.** The harness opened the copy with a plain `sqlite3.connect`, which has no row factory. `load_fills` then raised `TypeError: tuple indices must be integers`. That was a harness error, not a product error. The rerun used `tbot.storage.db.connect`, the same helper `build()` uses, against the same single copy (it was not re-copied).

**Results.**
- `rebuild_portfolio(conn, 1000.0)`: **ok**. Cash 957.7500341999998, realised -40.00.
- These match the live read-only `GET /api/account` (cash 957.7500341999998, realised_pnl -40.00000000000004) to the cent.
- `build()`: **ok** in 0.2 s, with no traceback.
- The only ERROR lines are the two known pre-existing ones:
  - "replay skipped 3 cross-venue fill(s)": the 2026-09-22 phantom sells, recorded and not raised.
  - "DESK HALTED AT BOOT": the harness has no venue adapter.
- The copy and every probe file were deleted afterwards.

## 5. Environment notes (not about the fix)

- **Stopped processes.** During the mutation run, one `pytest` child of this verifier sat in state `T` (stopped) for about 30 minutes. About 12 other pytest processes on the machine were in the same state. This verifier sent `SIGCONT` only to its own child processes. It did not touch the live bot (pid 25629), other agents' processes, launchd, `.env` or any plist.
- **Shared scratchpad.** The session scratchpad is shared with other agents. The file `scratchpad/full.xml` was later reused by another agent's run, so it was left in place. The `replay.py` that this verifier first wrote there was deleted by someone else before it was used; the replay harness was re-created inside the worktree and removed afterwards.
- **Cleanup.** Apart from this notes file, `git status --porcelain --ignored` in the worktree is empty. HEAD is still `a29fd0b`. No branch was moved, and nothing was merged or pushed. No order was placed, cancelled, amended or previewed.
