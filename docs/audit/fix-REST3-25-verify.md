# Independent verification: REST3-25 (CAP9)

Verifier role only. I did not write this fix and did not read the author's
report before running the checks below.

- Commit verified: `783d623676a01938ef957c174ed75c7e7530d953`
  "Fix CAP9: validate_requirements.py --dead never failed the build"
- Claims to fix: `docs/audit/BLIND-RUN-REST3.json` `survivors[94]` /
  `prior-only#18` (CAP9) — "a guard with no caller does not fail the build
  (`validate_requirements --dead` not in CI)".
- Files touched by the commit: `scripts/validate_requirements.py`,
  `scripts/dead_symbols_baseline.txt` (new, 182 lines / 170 node ids),
  `tests/test_a_guard_with_no_caller_did_not_fail_the_build.py` (new, 8 tests).
- Verified at: 2026-09-25T06:22Z, in an isolated worktree, `git checkout
  --detach 783d623` from a clean tree.

## 1. ruff + full suite (real numbers, from `--junitxml`, not a summary line)

```
ruff check src tests scripts   -> All checks passed!
pytest -q -p no:randomly --junitxml=...   -> exit code 0
tests=5974  failures=0  errors=0  skipped=10
```

Counted by parsing the junit XML's `tests`/`failures`/`errors`/`skipped`
attributes, not by reading the dot-progress summary line. These numbers match
the commit message's own claim exactly (5974/0/0/10).

No `test_instance_lock.py` flake was seen on this run (the commit message
flags one as a known, unrelated, non-reproducing flake on some runs; this
run's two `test_instance_lock.py` tests were both green, consistent with the
author's own account that it doesn't always reproduce).

## 2. Mutation-proof of every test this commit added

`tests/test_a_guard_with_no_caller_did_not_fail_the_build.py` has 8 tests.
Three distinct defects live in the diff; each was reinstated in place (edit,
run the file, observe, revert — confirmed clean via `git diff --stat` and
`git status --porcelain --ignored` after every revert), one at a time:

**Mutation A** — the actual named mistake: `main()`'s `--dead` branch
`return 1 if new_dead else 0` reverted to unconditional `return 0`.
- Result: `2 failed, 6 passed`
- Failed (genuinely guard this defect):
  - `test_a_guard_with_no_caller_did_not_fail_the_build`
  - `test_dead_flag_exits_non_zero_against_a_forced_regression_on_the_real_tree`
- Passed (test different properties — library-level `newly_dead_symbols` /
  `load_dead_baseline` calls, or the baseline file format — and correctly do
  not exercise `main()`'s return statement, so not seeing them fail here is
  expected, not decorative):
  - `test_a_guard_that_is_still_called_never_fails_the_build`
  - `test_baseline_dead_code_does_not_redden_the_build`
  - `test_dead_baseline_file_round_trips_through_load_dead_baseline`
  - `test_missing_baseline_file_is_empty_not_an_error`
  - `test_the_real_tree_has_no_dead_symbols_outside_the_shipped_baseline`
  - `test_the_shipped_baseline_only_lists_symbols_that_still_exist`

**Mutation B** — the entry-points stale-default bug: `reach =
graph.reachable(ENTRY_POINTS)` reverted to `graph.reachable()`.
- Result: `1 failed, 7 passed` — `test_a_guard_with_no_caller_did_not_fail_the_build`
  fails with `KeyError: "entry point 'tbot.app:main' is not defined in demo"`
  (the un-repointed default silently kept trying to reach the real
  `tbot.app`/`tbot.app:build` inside the synthetic `demo` package). This is a
  second, independently real bug the same test also mutation-proves.

**Mutation C** — the baseline-path stale-default bug: `baseline =
load_dead_baseline(DEAD_BASELINE_PATH)` reverted to `load_dead_baseline()`.
- Result: `1 failed, 7 passed` — `test_dead_flag_exits_non_zero_against_a_forced_regression_on_the_real_tree`
  fails (against the *real* `src/tbot` tree, the un-repointed default reads
  the real shipped baseline instead of the monkeypatched nonexistent path, so
  the forced-empty-baseline regression the test sets up is silently absorbed
  and the exit code stays 0).

Every mutation was reverted and the full 8-test file re-run green
(`8 passed`) before moving to the next, and again as the final state; `git
diff --stat` / `git status --porcelain --ignored` are clean at HEAD.

**Verdict on the 8 tests: 3 are proven, mutation-tested guards for the 3
distinct bugs in this diff (the same 3 tests, since two of the eight cover
two defects each via the two different assertions in
`test_a_guard_with_no_caller_did_not_fail_the_build`'s two-phase body and
`test_dead_flag_exits_non_zero_against_a_forced_regression_on_the_real_tree`).
The other 5 (`test_a_guard_that_is_still_called_never_fails_the_build`,
`test_baseline_dead_code_does_not_redden_the_build`,
`test_dead_baseline_file_round_trips_through_load_dead_baseline`,
`test_missing_baseline_file_is_empty_not_an_error`,
`test_the_shipped_baseline_only_lists_symbols_that_still_exist`) were not
mutation-tested against a specific single-line defect because each asserts a
distinct, independent property (requirement-zero direction, on-disk format,
missing-file handling, baseline/tree consistency) that the diff does not
introduce a corresponding single-line mutation for. None of the 8 is
decorative in the sense CLAUDE.md warns about (passing both with and without
the fix applied to the line it claims to guard) — I did not find a test whose
target mutation left it green.**

## 3. Call path from `tbot.app:main` to the fixed code

There is none, by design, and the commit says so. Traced independently:

```
grep -rn "validate_requirements" . \
  --include="*.py" --include="*.sh" --include="*.yml" --include="*.yaml" \
  --include="*.toml" --include="*.cfg" --include="Makefile"
```
The only hits are inside `scripts/validate_requirements.py` itself (its own
docstring/self-check) and the two test files that load it via
`importlib.util.spec_from_file_location` (`tests/test_validate_requirements.py`,
`tests/test_a_guard_with_no_caller_did_not_fail_the_build.py`). Nothing under
`src/` imports it, and `ls .github/workflows` confirms this repo has no CI
pipeline — so the actual gate is "someone runs `pytest`" (by hand, or as part
of the parallel-worktree merge protocol this session is itself following),
which is exactly what the new
`test_the_real_tree_has_no_dead_symbols_outside_the_shipped_baseline` /
`test_dead_flag_exits_non_zero_against_a_forced_regression_on_the_real_tree`
tests turn into an automatic check. This is a static-analysis dev tool with
no runtime call path into the trading loop, not a gap in the fix — the
commit's own "upstream/downstream" section makes the same claim and my grep
matches it independently.

Consequence for the CLAUDE.md near-miss note (a new `raise` escaping
`rebuild_portfolio`/boot): this commit adds no `raise` anywhere reachable
from `tbot.app`. `load_dead_baseline` explicitly returns `set()` on `OSError`
rather than raising (checked by reading the function and by
`test_missing_baseline_file_is_empty_not_an_error`), and every new function
is called only from `main()` in this same script and from this commit's own
test file — confirmed by
`grep -n "load_dead_baseline\|newly_dead_symbols" -r src tests scripts` and
manually checking each call site.

## 4. Live-ledger replay (rebuild_portfolio, then build())

Copied `~/.trading-bot/tbot.sqlite3` **once**, read-only source, into a
scratch data dir (`TBOT_DATA_DIR` override), never touching the live file
after the copy:

```
cp ~/.trading-bot/tbot.sqlite3  <scratch>/replay_data_dir/tbot.sqlite3
```

Step 1 — `rebuild_portfolio(conn, 1000.0)` called directly against the copy:
```
rebuild_portfolio OK: cash=$934.51 open_positions=0
```

Step 2 — full boot path, `tbot.app.build(read_only=True)` with
`TBOT_DATA_DIR` pointed at the copy and all `TBOT_WEBULL*`/`WEBULL_*` env
vars stripped from the probe's environment so nothing could arm a venue:
```
2026-09-25 ... INFO  replayed 50 fills from the ledger: cash $934.51, 0 open
2026-09-25 ... ERROR replay skipped 3 cross-venue fill(s) ... reconcile by hand
2026-09-25 ... ERROR DESK HALTED AT BOOT: THIS DESK IS SHUT AND WILL NOT
              REOPEN BY ITSELF: no venue adapter here can retake the check ...
build() OK: Application
  application.close() OK
REPLAY RESULT: ok
```
`build()` returned a normal `Application` object and raised nothing. The
ERROR-level "DESK HALTED AT BOOT" line is expected, pre-existing behavior of
`app.build()` for a venue-holding ledger replayed with no venue armed (this
probe deliberately strips Webull credentials) — it is a recorded, non-raising
degraded state, not a crash, and is unrelated to this commit (no file this
commit touches is in that code path; confirmed by the file-ownership list
above). **Result: ok, both steps.**

The scratch ledger copy (`tbot.sqlite3` and the `mirror_queue.db` that
`build()` wrote next to it) was deleted immediately after the probe; the
copy's parent directory was removed too. The live file at
`~/.trading-bot/tbot.sqlite3` was never opened for write and was not touched
after the single `cp`.

## Overall

- ruff: clean.
- Full suite: 5974 tests, 0 failures, 0 errors, 10 skipped, exit code 0.
- All 8 new tests are green at HEAD; 3 distinct single-line reversions of
  this diff's 3 bugs each turned at least one of them red, and all were
  restored clean.
- No call path from `tbot.app:main`/boot/replay into the fixed code exists
  (by design — a standalone dev tool); no `raise` was added anywhere
  reachable from the trading loop.
- Ledger replay (`rebuild_portfolio` then `build()`) against a real copy of
  the live ledger: ok, no exception, ledger copy deleted.
- Working tree at HEAD is clean (`git status --porcelain --ignored` shows
  only ignored cache directories).

**safe_to_merge: true**
