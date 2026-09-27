# Independent verification — fix group W3-10

Commit verified: `2cfd7f58a346d1ddeefc8256e6925601097b1d65` — "Guard the
correction key against digesting a withheld phantom lesson" (parent
`bdfe5db`, on top of the merged base through W4-8 / W4-11).

Claims to fix `docs/audit/BLIND-RUN-BCD-W3.json` `survivors[24]`
(`unit: learning-core`, `index: 15`, `location:
src/tbot/learning/loop.py:996-998`, `defect_class: decorative-test`,
`final_severity: COSMETIC`). Confirmed the entry in the JSON matches the
commit's own description exactly: mutating `_correction_key`'s second
argument from `usable` to `self.reflections.resolved` left the full suite
green.

I did not read or trust the commit message's own account of results. Every
number below was produced by running the code myself in this worktree.

## 1. What the diff actually is

```
git diff HEAD~1 HEAD --stat
tests/test_a_correction_key_that_digests_a_withheld_phantom_restates_an_unchanged_measurement.py | 189 +++++++++++++++++++++
1 file changed, 189 insertions(+)
```

One new test file. **No source file is touched.** `src/tbot/learning/loop.py`
is byte-identical to the parent commit. This matters for the near-miss
CLAUDE.md calls out tonight (a new raise escaping `rebuild_portfolio`): there
is no new raise here, no new code path, nothing for boot or replay to trip
over from this change. Confirmed by literally diffing the file before and
after this commit — only the test file appears.

## 2. ruff and the full suite

```
.venv/bin/python -m ruff check src tests scripts
All checks passed!
.venv/bin/python -m ruff check src tests scripts --statistics   (0 violations)
```

Full suite, `--junitxml`, counted from the XML (never from the summary
line):

```
tests 4513  failures 0  errors 0  skipped 9
```

(The commit message claims "3,890 passed, 0 failed" as of when it was
authored; the suite has grown since through other merged fix groups in this
same run — 4513 now, still 0 failures/errors. Not a discrepancy, just later
in the sequence.)

## 3. Mutation-proving the three new tests

All three live in the one new file. I reinstated the exact regression the
commit describes, ran the tests, confirmed the named ones fail, and restored
the file from a pre-mutation backup (`diff` confirmed byte-identical restore
each time; `git status --porcelain --ignored` shows nothing beyond ignored
cache dirs afterward).

**Mutation A** — `src/tbot/learning/loop.py:996`, changed
`self._correction_key(path, usable, net_by, ...)` to
`self._correction_key(path, self.reflections.resolved, net_by, ...)` (the
exact regression the audit found):

```
2 failed, 1 passed
FAILED test_a_correction_key_that_digests_a_withheld_phantom_restates_an_unchanged_measurement
FAILED test_a_phantom_lesson_resolving_does_not_move_the_correction_key
```

Both anchor tests fail under the reinstated defect, exactly as claimed. The
control test (`test_a_change_to_the_graded_trip_still_restates_the_record`)
still passes, because that mutation only affects evidence the measurement
withholds — the graded/control evidence is unaffected either way.

**Mutation B** — `_correction_key` body replaced with `return
"constant_mutation_B"` (a key that digests nothing, which the commit's
docstring says would trivially pass the two anchor tests for the wrong
reason):

```
1 failed, 2 passed
FAILED test_a_change_to_the_graded_trip_still_restates_the_record
```

Only the control fails, as it should — a key that never moves would let the
two anchors above pass for a bad reason, and this control is exactly what
catches that. The two anchor tests pass under this mutation (only one FAILED
line in a 3-test run).

**Verdict: all three tests are genuinely guarding, none are decorative.**
`tests_mutation_proven = 3`, `decorative_tests = 0`.

File restored from `/tmp/loop_w3_10_orig.py.bak` after each mutation; `diff`
against the backup was empty both times; backup and mutation scratch files
deleted afterward.

## 4. Call path, traced (not assumed)

`tbot.app:main` → (no `--clear-halt`, ordinary boot) → `build()`
(`src/tbot/app.py:3978`) → `learning = LearningLoop(...)` →
`learning.load()` (`app.py:5025`) → inside `load()`, after
`_restore_calibration`, `self.restate_path_performance()`
(`loop.py:1540`) → inside that, `key = self._correction_key(path, usable,
net_by, ...)` (`loop.py:996-998`), where `usable` is the same list handed to
`grade_paths` two lines above it (`loop.py:977-981`).

Confirmed by `grep` for every caller of `restate_path_performance` in `src/`:
the only call sites are its own definition, its own docstring/comments, and
`loop.py:1540` inside `load()`. `load()`'s only caller in `src/` is
`app.py:5025`, inside `build()`. `build()` is what `main()` calls on an
ordinary boot.

No new raise was introduced (source is unchanged), so there is nothing new
to trace into `rebuild_portfolio` or any replay path — the near-miss this
repo is guarding against tonight does not apply to a test-only commit.

## 5. Ledger replay (rebuild_portfolio, then build())

Copied the live ledger **once**, read-only source, into a scratch data dir:

```
cp ~/.trading-bot/tbot.sqlite3 <scratch>/w3_10_replay_data/tbot.sqlite3
```

Verified no `WEBULL` env var was set before running (refuse-if-set guard),
forced `TBOT_DRY_RUN=1`, pointed `TBOT_DATA_DIR` at the copy, ran with this
worktree's `src/`:

```
=== step 1: rebuild_portfolio directly ===
sqlite_path: <scratch>/w3_10_replay_data/tbot.sqlite3
rebuild_portfolio OK: cash=957.75 open_positions=0
=== step 2: build() ===
build() OK: cash=957.75 open_positions=0 level=L0
broker type: StrandedBookBroker
=== REPLAY OK ===
```

`build()` logged three refused cross-venue fills at boot (phantom simulator
closes against webull-held lots — the same shape of artifact this very
commit's test fixtures model) and the desk halted at boot into
`StrandedBookBroker` at ladder level `L0`, because no venue adapter in this
env can retake the check. That is a defined degraded mode (CLAUDE.md §6,
"No single point of failure" / "the capability ladder declares one of five
levels"), not a crash — no traceback, no unhandled exception, `build()`
returned an `Application` object. **Replay: ok.**

Scratch data dir and the ledger copy were deleted immediately after
(`rm -rf <scratch>/w3_10_replay_data`); nothing was written back to
`~/.trading-bot/`.

## 6. Requirement zero / degrade check

This change adds no source code and no guard. It cannot refuse a legitimate
trade because it touches nothing on the trading path — `restate_path_performance`
does not gate `earned_confidence` (reads only `n`/`wins`), and this commit's
own docstring notes that correctly. Nothing to prove in both directions
beyond what the mutation tests already prove about the audit-trail
invariant itself.

## 7. Cleanup / disk

- `src/tbot/learning/loop.py` restored to the commit's original content
  (confirmed byte-identical via `diff`) after both mutation passes.
- `/tmp/loop_w3_10_orig.py.bak` deleted.
- Ledger copy and scratch replay data dir deleted.
- Probe files in the shared scratchpad (`pytest-w3-10.log`,
  `junit-w3-10.xml`, `w3_10_replay.py`) deleted.
- `git status --porcelain --ignored` in this worktree shows only ignored
  cache directories (`.pytest_cache/`, `.ruff_cache/`, `__pycache__/`) —
  nothing tracked was left dirty.
- Live bot at `ai.wybe.tbot` / port 8787 was never touched: only one
  read-only `curl` to `/api/status` was issued, no restart, no `.env` or
  plist edit, no order placed/cancelled/amended/previewed at Webull.

## Verdict

- ruff: clean (0 violations).
- Full suite: 4513 tests, 0 failures, 0 errors, 9 skipped.
- All 3 new tests are mutation-proven (genuinely guard); 0 decorative.
- Call path from `tbot.app:main` to the fixed code traced and confirmed live
  (via `load()` → `build()`, ordinary boot).
- Ledger replay (`rebuild_portfolio` then `build()`) against a one-time copy
  of the live ledger: ok, no exception, degraded mode entered as designed.
- No source change in this commit; nothing new to sync upstream/downstream.

**safe_to_merge = true**
