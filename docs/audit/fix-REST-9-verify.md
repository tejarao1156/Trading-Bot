# Independent verification: fix REST-9 (TI-19)

Verifier worktree: `.claude/worktrees/wf_d2116be0-de7-38`
Commit verified: `b15249af3846a89d4033eb5595f7cc82f96bb6df` (`git checkout --detach b15249a`)
Parent: `9436851` (Merge fix REST-3). Diff against parent: `tests/test_end_to_end.py` only, confirmed with
`git diff --name-only HEAD~1 HEAD`.

Survivor claimed fixed: `docs/audit/BLIND-RUN-REST.json` `survivors[64]`, id `TI-19`,
"Five end-to-end seam tests skip instead of failing when the fixture opens nothing"
(`tests/test_end_to_end.py:157,181,201,220,236`). Verified this is the same finding the
commit addresses (guard snippet, locations and title match).

## 1. ruff and full suite (real numbers, via --junitxml)

- `ruff check src tests scripts`: **All checks passed** (clean).
- Full suite: `pytest -q -p no:randomly --junitxml=...`. Machine was extremely
  loaded (dozens of concurrent pytest runs from other parallel verifier
  agents sharing this box; the process spent long stretches in a stopped
  state under job-control pressure and needed `kill -CONT` to resume twice).
  Parsed the resulting **junitxml** (never a summary line):
  - `tests=4565, failures=0, errors=0, skipped=9`
  - Targeted run of `tests/test_end_to_end.py` alone (also via junitxml):
    `tests=17, failures=0, errors=0, skipped=0`.
  - All 9 skips in the full run were inspected individually: 7 need
    `--network` (unrelated network-only tests) and 2 read
    `"the live ledger has moved on (23 trips, not 13)"` in
    `tests/test_the_stated_reasons_match_what_the_code_does.py`. **None are in
    `test_end_to_end.py`.** This matches the commit's own claim exactly
    (4565 tests, 0/0/9, none of the 9 in test_end_to_end.py).

## 2. Mutation-proving every added test

The commit adds one parametrized regression test,
`test_seam_tests_skip_instead_of_failing_when_the_fixture_opens_nothing`,
covering 5 seams. For each of the 5, I reinstated the original
`if not X: pytest.skip(...)` defect in place of the new `assert`, ran that
one parametrized case, confirmed it **FAILED**, then restored the file with
`git checkout -- tests/test_end_to_end.py` before moving to the next (never
more than one mutation live at a time; `git status --porcelain` on the file
was clean before and after every mutation).

| seam | mutation reinstated | result |
|---|---|---|
| `test_a_strong_story_produces_an_order_carrying_every_factor` | `if not result.orders: pytest.skip(...)` | **FAILED** (guard caught the skip, as designed) |
| `test_a_position_is_eventually_closed_rather_than_held_to_zero` | `if opened == 0: pytest.skip(...)` | **FAILED** |
| `test_exits_are_attempted_even_when_the_bot_may_not_open` | `if not app.engine.portfolio.open_positions: pytest.skip(...)` | **FAILED** |
| `test_a_fill_becomes_a_recorded_belief` | `if not filled: pytest.skip(...)` | **FAILED** |
| `test_lessons_survive_a_restart` | `if resolved == 0: pytest.skip(...)` | **FAILED** |

All 5 genuinely guard the mistake named in the commit title. **Zero decorative
tests** among the ones added (a decorative test would have passed both with
and without the defect; none did).

I also verified the guard's patch target is real, not a decoy: `tbot/engine.py`
does `from tbot.risk.rules import ... evaluate` (module-level name) and calls
`evaluate(intent, ctx)` at line 1361, so
`monkeypatch.setattr(engine_mod, "evaluate", ...)` in the new test correctly
intercepts the real risk-evaluation call the seams exercise.

## 3. Call path traced from `tbot.app:main`

The change is test-only (confirmed above: only `tests/test_end_to_end.py`
differs from the parent commit). No production code path was touched, so
there is no new call path from `main` to trace for a behavior change. What I
did trace, to check the commit's own "no raise added" claim and the fixture
wiring it depends on:

- `tbot.app:main` -> `build()` -> constructs `Engine`, whose `tick`/`run_once`
  the `app` fixture drives (same object the seam tests call).
- `Engine.evaluate` path: `tbot/engine.py` imports `evaluate` from
  `tbot.risk.rules` into its own module namespace and calls it at line 1361 --
  this is exactly what the new guard test monkeypatches, so the seam being
  "refused" in the guard test is a faithful simulation of a real all-reject
  risk engine, not a stub that bypasses the real call.
- `rebuild_portfolio` is called once, inside `build()` (`src/tbot/app.py:4947`),
  which is the boot/replay path named in the task's near-miss warning. This
  fix adds no `raise` anywhere in production code (it only replaces
  `pytest.skip` with `assert` inside a test file), so there is nothing new on
  that path to trace for an escaped exception. Confirmed by diff scope
  (section 0) and by the ledger replay in section 4 completing without a
  traceback.

## 4. Live ledger replay (rebuild_portfolio, then build())

- Copied the live ledger **once**, read-only source, via SQLite's backup API
  (`sqlite3.connect('file:...tbot.sqlite3?mode=ro', uri=True)` ->
  `.backup()`) into `/tmp/rest9-replay/tbot.sqlite3`. No write ever touched
  the live file; the live bot (`ai.wybe.tbot`, port 8787) was left untouched
  and was not restarted, stopped or reconfigured.
- `rebuild_portfolio(conn, 25000.0)` via `tbot.storage.db.connect` (which sets
  `row_factory` correctly, matching how the real boot path opens the
  connection): **OK** -- returned a portfolio with `open_positions=0`,
  `cash=$24,957.75`. It logged (not raised) 3 refused cross-venue fills,
  which is the existing "the venue is authoritative" guard working as
  designed, unrelated to this fix.
- `build({"TBOT_DATA_DIR": "/tmp/rest9-replay", "TBOT_DRY_RUN": "true"})`:
  **OK** -- completed with no exception/traceback. It correctly halted
  trading at boot ("DESK HALTED AT BOOT... this ledger records fills at
  webull... set TBOT_ALLOW_SIMULATOR_ON_VENUE_BOOK=1 to override"), which is
  the desk-broker safety check refusing to let a dry-run simulator trade
  against a book that records real Webull fills -- a deliberate halt, not a
  crash. `open_positions=0`, `cash=$957.75` (matches "replayed 46 fills from
  the ledger: cash $957.75, 0 open" in the log).
  This directly answers the task's near-miss concern: replay through the boot
  path did **not** raise.
- Deleted the copy afterward: `rm -rf /tmp/rest9-replay`, confirmed gone.

## 5. Cleanliness

- `git status --porcelain --ignored` in the worktree at the end: only
  ignored cache directories (`.pytest_cache`, `.ruff_cache`, `__pycache__`),
  no stray files, no uncommitted edits to tracked files. HEAD unchanged at
  `b15249a`.
- No probes, ledger copies or caches left behind; `/tmp/rest9-replay` removed.
- Live ledger opened only via `mode=ro`; never wrote to it. Live bot never
  touched, no order/preview/cancel/amend at Webull attempted.

## Verdict

**safe_to_merge = true**

- ruff clean.
- Full suite green via junitxml: 4565 tests, 0 failures, 0 errors, 9 skipped
  (all pre-existing, all unrelated to this file).
- All 5 added regression-test cases are mutation-proven: each fails when its
  named defect is reinstated, none are decorative.
- Change is test-only; traced and confirmed no production code, and
  specifically no new `raise`, was added on any path including boot/replay.
- Live-ledger replay through the actual boot path (`rebuild_portfolio` then
  `build()`) completes without raising.
- Worktree left clean; live ledger copy made read-only and deleted; live bot
  untouched.
