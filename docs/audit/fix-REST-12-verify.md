# Independent verification — fix REST-12 (survivors[68])

Commit verified: `f14f4c5` — "Fix REST-12 (TI-23): the suite's venue disarm could
stop disarming without a sound"

Diff touches only `tests/conftest.py` (21 lines changed) and adds
`tests/test_the_venue_disarm_could_silently_patch_a_name_build_no_longer_reads.py`
(53 lines). No file under `src/` or `scripts/` is touched.

## 1. ruff and full suite

- `ruff check src tests scripts`: **All checks passed.**
- `pytest --collect-only -q`, summed by hand from the per-file counts each test
  module prints: **4641** tests collected, matching the commit message's claim.
- Full suite (`pytest -q -p no:randomly --junitxml=...`), parsed from the
  junitxml (never from a summary line): **4641 tests, 0 failures, 0 errors, 9
  skipped.** Exit code 0. Matches the commit message's claim exactly. (First
  attempt at this run stalled under heavy contention from ~10+ other verifier
  agents' concurrent pytest runs on this shared machine — CPU time barely
  advanced over several minutes; killed and re-ran, and the re-run made real
  progress and completed cleanly.)

## 2. Mutation-proving both new regression tests

Both tests live in
`tests/test_the_venue_disarm_could_silently_patch_a_name_build_no_longer_reads.py`
and both genuinely guard — neither is decorative.

**Baseline** (unmutated): both tests pass.
```
tests/test_the_venue_disarm_could_silently_patch_a_name_build_no_longer_reads.py ..  [100%]
```

**Test 1 — `test_the_venue_disarm_could_silently_patch_a_name_build_no_longer_reads`**

Mutation: reinstated the original defect in `tests/conftest.py`, changing
`monkeypatch.setattr(tbot.app, "_WEBULL_ARMED_AT_START", False)` back to
`monkeypatch.setattr(tbot.app, "_WEBULL_ARMED_AT_START", False, raising=False)`.

Result: test 1 **FAILS** as expected —
`Failed: DID NOT RAISE AttributeError` — while test 2 still passes (no
false-positive coupling). Restored the line; both tests pass again
(confirmed clean `git diff` afterward).

**Test 2 — `test_the_flag_the_suite_disarms_is_the_one_build_arms_the_venue_with`**

Mutation: in `src/tbot/app.py`, changed `build`'s broker wiring from
`armed=_WEBULL_ARMED_AT_START` to `armed=webull_armed(os.environ)` (simulating
`build` reading a locally recomputed flag instead of the module-level one the
suite's disarm patches — exactly the "new gate" scenario the test's own
docstring names).

Result: test 2 **FAILS** as expected —
`AssertionError: assert 'armed=_WEBULL_ARMED_AT_START' in '...'` — while test 1
still passes. Restored the line; `git diff --stat` and `git status --porcelain`
both empty afterward, confirming a clean revert.

Verdict: **2 of 2 new tests are mutation-proven guards. 0 decorative.**

## 3. Call-path trace: `tbot.app:main` → the fixed code

- `main()` (src/tbot/app.py:5071) parses args and, on the normal path, calls
  `build()`.
- `build()` (src/tbot/app.py:3978) reads `_WEBULL_ARMED_AT_START` (module-level
  constant, `src/tbot/app.py:217`, computed once at import from
  `webull_armed(os.environ)`, **before** `load_dotenv()` runs) and passes it at
  `armed=_WEBULL_ARMED_AT_START` into `_live_broker` (src/tbot/app.py:4974-4975).
- `_live_broker` (src/tbot/app.py:239) returns `None` immediately `if not armed`
  before it ever reads a credential — confirmed by reading the function body.
- The changed code — `disarm_the_venue()` in `tests/conftest.py` and the new
  test file — is reached only from two places:
  `grep -rln "disarm_the_venue" .` (excluding `.venv`) returns exactly
  `tests/conftest.py` (the autouse fixture body, and the definition) and
  `tests/test_the_venue_disarm_could_silently_patch_a_name_build_no_longer_reads.py`
  (the import and the one call inside test 1).
- `grep -rln "import tests" src scripts` (excluding `.venv`) returns nothing:
  **no file under `src/` or `scripts/` imports the `tests` package**, so
  `disarm_the_venue`'s `raising=True` (the new, louder failure mode) is
  unreachable from `main`, `build`, or any production path — it can only ever
  fire inside `pytest`, at fixture setup, in this repository's own test suite.
- Conclusion: the call path from `main` to `build` to `_live_broker` is
  **unchanged bit-for-bit** by this commit. The commit's claim that "no src/ or
  scripts/ imports tests/" checks out by direct grep, and requirement zero
  (nothing may degrade the live app) holds — this is a test-harness-only
  change.

## 4. Ledger replay — `rebuild_portfolio` then `build()`

Copied the live ledger **once**, from the read-only source
(`file:$HOME/.trading-bot/tbot.sqlite3?mode=ro`), via `sqlite3 .backup` into a
scratch file outside this worktree (this session's scratchpad directory, never
inside the repo working tree itself, never mode=rw against the live file). The
live bot (launchd `ai.wybe.tbot`) was not touched — no write, no restart, no
order.

Ran, against that copy only:

1. `rebuild_portfolio(conn, 1000.0)` directly — **ok**. Replayed 46 fills,
   ended at cash $957.75, 0 open positions, and logged (not raised) the 3
   known cross-venue fills it refuses to absorb — this is the documented,
   correct degraded behavior in `rebuild_portfolio`'s own docstring (skip and
   log, never raise), not a failure.
2. `tbot.app.build(env)` pointed at that same copy (`TBOT_SQLITE_PATH` to the
   copy, `TBOT_DATA_DIR` to an empty scratch dir, `TBOT_ALLOW_WEBULL=""` so
   nothing gets armed) — **ok**. Returned an `Application` with a
   `StrandedBookBroker` (the desk-halted-at-boot guard, because the ledger
   records fills at Webull and this unarmed process holds no venue adapter to
   retake the check) — this is the intended guard firing correctly, not a
   crash. No traceback in either step.

Both steps completed without raising. **Boot/replay path: ok.** The scratch
ledger copy was deleted after this check (see cleanup below).

## 5. Verdict

- ruff: clean.
- Full suite: 4641 tests, 0 failures, 0 errors, 9 skipped (junitxml, exit 0).
- Both new regression tests: mutation-proven, both directions, neither
  decorative.
- Call path traced: the new `raising=True` is reachable only from
  `pytest` fixture setup and the regression test itself — never from `main`,
  `build`, boot, or replay. No file under `src/` or `scripts/` imports `tests`.
- Ledger replay (`rebuild_portfolio` then `build()`) against a real copy of the
  live ledger: ok, no raise.
- Working tree: clean (`git status --porcelain` empty) after all mutation
  probes were reverted. No stray files left in the repo or worktree; the
  scratch ledger copy and replay data dir were deleted (outside the repo, in
  this session's scratchpad, never inside the worktree).

This is a test-harness-only change (`tests/conftest.py` + one new test file).
It does not touch any file under `src/` or `scripts/`, so it cannot degrade
the live app, boot, or replay by construction — confirmed rather than assumed,
by grepping for importers of `tests/` from production code and by running
`rebuild_portfolio`/`build()` against a real copy of the live ledger.

**safe_to_merge: true**
