# Independent verification — Fix W6-19

Commit under test: `47b49d0` — "replay_exit_edge exits 4, not 0, when a real
run publishes nothing" (survivors[84], `docs/audit/BLIND-RUN-BCD-W6.json`).
Verified in an isolated worktree, detached at `47b49d0`. Nothing in this
verification changed the live bot (`ai.wybe.tbot`, port 8787, Webull PAPER),
which was checked read-only (`GET /api/status`) before and after and is
untouched.

Files touched by the commit: `scripts/replay_exit_edge.py` (diff),
`tests/test_replay_exit_edge_exit_code.py` (new, 5 tests). Nothing in
`src/tbot` is touched.

## 1. ruff + full suite

- `ruff check src tests scripts` → **All checks passed!** (clean, as claimed).
- Full suite, `pytest -q -p no:randomly --junitxml=...`, counted from the
  junit XML's `<testsuite>` attributes (not from the summary line):
  **tests=4652, failures=0, errors=0, skipped=9**. Matches the commit
  message's numbers exactly. Exit code 0.

## 2. Mutation-proving every added test

`tests/test_replay_exit_edge_exit_code.py` adds 5 tests (one parametrized
×2 = 6 cases). I reinstated the pre-fix behavior three different ways in
`scripts/replay_exit_edge.py`, re-ran only
`tests/test_replay_exit_edge_exit_code.py tests/test_intraday_exit_replay.py`
after each mutation, confirmed the predicted tests (and only those) failed,
then restored the file from a saved copy and confirmed `git status
--porcelain --ignored` showed no diff on it before moving to the next
mutation.

**Mutation A — delete the whole new guard block** (restores the original
`return 3 if fixture else 0` fall-through, i.e. the actual pre-fix bug):
- FAILED (as predicted): `test_a_vendor_identity_run_below_the_sample_floor_never_exits_zero`,
  `test_a_run_whose_report_is_missing_never_exits_zero`,
  `test_an_unpublished_report_never_exits_zero_whatever_the_reason`
  — all three `0 == 4` assertion failures.
- PASSED (correctly untouched): `test_a_published_measurement_still_exits_zero`,
  both parametrizations of `test_the_fixture_harness_still_exits_three_whatever_its_report_says`,
  and everything in `test_intraday_exit_replay.py`.
- **Genuinely guards.** These three tests are the regression test for the
  named mistake and they catch it.

**Mutation B — drop the fixture exclusion** (`if not fixture and (...)` →
`if (...)`, i.e. the guard would also fire on the harness path):
- FAILED (as predicted): `test_the_fixture_harness_still_exits_three_whatever_its_report_says[False]`
  (published=False fixture run now exits 4 instead of 3) and the pre-existing
  `tests/test_intraday_exit_replay.py::test_the_run_prints_its_unfilled_exits_and_its_anomalies`.
- PASSED (correctly untouched): the `[True]` parametrization (a published
  fixture report still hits `return 3 if fixture else 0` unchanged by this
  particular mutation, exactly as the commit message describes), plus all the
  "never_exits_zero" and "still_exits_zero" tests.
- **Genuinely guards** the fixture/real-identity distinction.

**Mutation C — guard fires on every real run regardless of `published`**
(`if not fixture and (...)` → `if not fixture:`):
- FAILED (as predicted, exactly one test): `test_a_published_measurement_still_exits_zero`
  (`4 == 0`).
- Everything else passed.
- **Genuinely guards** Requirement Zero — a published measurement must still
  exit 0.

All 5 added tests (6 cases) are mutation-proven, not decorative. 0 decorative
tests found.

## 3. Call-path trace from `tbot.app:main`

- `grep -rn "replay_exit_edge" --include=*.py .` (whole repo): the only hits
  outside `scripts/replay_exit_edge.py` itself and the new/old test files are
  a cross-reference comment in `scripts/replay_recorded_book_exits.py` and a
  docstring example in `src/tbot/research/opra_symbols.py`. No import, no
  `subprocess`/`Popen` call, from anywhere in `src/tbot`.
- `grep -n "replay_exit_edge\|INSUFFICIENT_EXIT" src/tbot/app.py` → no hits.
- `tbot.app.build()` / `tbot.app.main()` do not import
  `tbot.research.intraday_exit_replay` or `scripts/replay_exit_edge.py`
  anywhere in their import chain (confirmed by reading `app.py`'s import
  block).
- Confirms the commit's own claim: this is a standalone operator script run
  by hand against the offline Databento cache, with **no scheduled cycle and
  no caller in the live trading path**. The exit-code change cannot reach
  boot, replay, or any live cycle.

## 4. Boot / replay against a copy of the live ledger

- Copied the live ledger **once**, read-only source → scratch destination,
  via `sqlite3 -readonly 'file:...tbot.sqlite3?mode=ro' '.backup ...'`
  (never opened the live file for writing).
- Ran, against the copy, with `TBOT_SQLITE_PATH`/`TBOT_DATA_DIR` pointed at
  the scratch copy and no Webull credentials in the environment:
  1. `tbot.storage.db.connect` + `migrate` + `tbot.storage.trades.rebuild_portfolio(conn, 1000.0)`
     → **OK**. Returned a `Portfolio` with cash `$934.51`, 15 closed
     positions, realised pnl `-$63.00`, matching the live book's own fill
     history. 3 cross-venue fills (simulator fills against a webull-held
     book) were logged and refused, not raised — this is
     `rebuild_portfolio`'s documented, tested cross-venue-fill behavior, not
     something W6-19 touches.
  2. `tbot.app.build(env=...)` → **OK**. Returned an `Application` instance.
     It logged `DESK HALTED AT BOOT` (no venue adapter armed to retake a book
     that records fills at `webull`) — this is the existing, intentional
     safe-boot behavior when a real venue-holding ledger is replayed without
     that venue's credentials; it is a logged halt, not an exception, and
     `build()` still returned successfully rather than raising.
- **No traceback anywhere.** Both steps report OK: `rebuild_portfolio` did
  not crash and `build()` did not crash, so nothing here reproduces or is at
  risk of the "new raise escapes rebuild_portfolio" near-miss the task
  described — and, per §3, this commit could not have caused that class of
  bug in any case since it touches no boot/replay path at all.
- Deleted the ledger copy, the scratch data dir, and the driver script
  immediately after. `git status --porcelain --ignored` in the worktree
  shows only ignored cache directories — no stray files, no tracked-file
  diffs.

## 5. Requirement zero (no legitimate trade/measurement degraded)

Tested both directions directly (§2, Mutation C and the base suite):
a published `MarginReport` still exits `0` (`test_a_published_measurement_still_exits_zero`
passes on the real code and is the one test that catches a regression in
that direction). The change is a single early `return` after all existing
printing; it adds no new `raise`, touches no ledger, and is unreachable from
any live/boot/replay path (§3), so it cannot degrade a real cycle.

## Verdict

- ruff: clean.
- Full suite: 4652 tests, 0 failures, 0 errors, 9 skipped, exit 0.
- 5/5 added tests (6 parametrized cases) are mutation-proven; 0 decorative.
- Call path: isolated operator script, no caller in `tbot.app` or any
  live/scheduled path.
- Ledger replay (`rebuild_portfolio` then `build()`) against a copy of the
  live ledger: both OK, no traceback.
- Live bot (port 8787) confirmed untouched before and after.

**safe_to_merge: true**
