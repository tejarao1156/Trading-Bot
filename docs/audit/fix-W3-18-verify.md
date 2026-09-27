# Independent verification — fix group W3-18

Commit verified: `e9136190d7324228971fbf99b5a2b7112ad1ecfa` — "Fix W3-18: shift_for_execution
invented a bar for an empty series", checked out detached in this verifier's own worktree.

Claim: `shift_for_execution([])` returned `[False]` instead of `[]` (survivors[47] in
`docs/audit/BLIND-RUN-BCD-W3.json`, `severity: COSMETIC`, `defect_class: never-called`).
Fix changes the return line in `src/tbot/compute/indicators.py` to
`[False, *signals[:-1]] if signals else []`, and adds
`tests/test_indicators_execution_shift_length.py` (2 tests).

## 1. ruff and full suite

- `ruff check src tests scripts` — **All checks passed.** Run both before and after
  the mutation test (see below); clean both times.
- Full suite via junitxml (`pytest -q -p no:randomly --junitxml=...`), parsed from the
  XML rather than the summary line:

  **tests: 4512, failures: 0, errors: 0, skipped: 9.**

  This matches the commit message's own claimed numbers exactly. Exit code 0.

Note on this run: the machine is running many other verifier/build agents' pytest
processes concurrently (confirmed via `ps aux`, a dozen+ concurrent `pytest` invocations
from other W3-*/REST*/M*-prefixed worktrees). Under that contention, backgrounded
processes piped through `| tail` were twice put into a stopped (`T`) state by job
control and had to be resumed with `kill -CONT`; this is a scheduling artifact, not a
test failure or hang, and is noted here as a working-practice observation for later
verifier runs on this box, not a finding against W3-18.

## 2. Mutation test of the new regression tests

Reinstated the pre-fix line in `src/tbot/compute/indicators.py`:

```python
return [False, *signals[:-1]]
```

Ran `tests/test_indicators_execution_shift_length.py` against the reinstated defect:

```
FAILED tests/test_indicators_execution_shift_length.py::test_execution_shift_of_an_empty_series_invented_a_bar
  assert [False] == []
FAILED tests/test_indicators_execution_shift_length.py::test_execution_shift_length_matches_input_for_every_short_series
  assert 1 == 0  (len(shift_for_execution([True] * 0)))
```

Both of the two new tests fail on the reinstated defect. Restored the fix line
(`... if signals else []`), reran `tests/test_indicators_execution_shift_length.py` plus
`tests/test_indicators.py` (the pre-existing test file for this module) — **19 passed**,
all green. `git diff` against HEAD shows no residual change (the file is byte-identical
to the committed fix after restore).

**Verdict: both new tests are genuinely guarding, mutation-proven. 0 decorative tests
out of 2 added.**

## 3. Call path trace from `tbot.app:main`

```
grep -rn "shift_for_execution" src tests scripts
```

Result: the function is defined and exported (`__all__`) in
`src/tbot/compute/indicators.py:170`. The only other references under `src/` are a
comment at `src/tbot/compute/regime.py:246` describing the next-bar-fill rule in prose —
not a call. No file under `scripts/` references it at all. `tbot.app:main` never imports
`indicators.shift_for_execution`, directly or transitively through any module it does
import (`regime.py`'s only mention is the comment).

This confirms the commit's own upstream/downstream section: **there is no caller under
`src/` or `scripts/`, in this or the prior commit.** The next-bar rule is separately
enforced on the live path by `read_regime` calling `series.regular_session().closed_only(now)`
(`src/tbot/compute/regime.py:248`), which drops the forming bar before any signal is
computed — a different, already-wired mechanism, unaffected by this fix. Confirmed by
reading that call site directly.

Because the fixed function has zero production callers, there is no boot-path or
live-cycle behavior this change can alter, and no risk to Requirement Zero (no guard
here can refuse — or newly admit — a live trade, because nothing live ever calls it).
The severity-COSMETIC / never-called classification in the blind-run finding is
consistent with what `grep` shows in this checkout.

## 4. Ledger replay (rebuild_portfolio, then build())

Per the safety rules: copied the live ledger **once**, from the `mode=ro` source, using
`sqlite3 "file:...?mode=ro" ".backup <dest>"` (a consistent snapshot copy, safe against
the live WAL writer) into this worktree's scratch area — never opened the live file
directly with a writable connection. Confirmed the copy held real rows (`fill`: 49 rows,
`decision`: 58 rows) before use.

Ran, in-process, against the copy only:

- `tbot.storage.trades.rebuild_portfolio(connect(copy_path), 25000.0)` — completed
  without raising. Logged 3 refused cross-venue fills (pre-existing 2026-09-22 phantom
  sells, a known/documented condition in `rebuild_portfolio`'s own docstring — refused
  and reported, not raised) and returned a `Portfolio` with cash and 14 open positions.
  **No traceback.**
- `tbot.app.build(env)` with `TBOT_SQLITE_PATH` pointed at the same copy and
  `TBOT_ALLOW_WEBULL` explicitly unset (confirmed absent from this shell's real
  environment too, so `_WEBULL_ARMED_AT_START` is `False` at import time — no live
  Webull adapter was constructed or contacted). `build()` ran its own internal
  `rebuild_portfolio` call, hit the same known cross-venue-fill condition, logged
  `DESK HALTED AT BOOT` (the documented, intentional halt-not-raise behavior for a
  book that shows venue-held lots with no venue adapter armed), and returned a
  fully constructed `Application` object. **No traceback, no exception escaped
  `build()`.**

**Result: ok.** This exercises exactly the near-miss class named in the task (a raise
escaping `rebuild_portfolio` or `build()` at boot) and confirms neither happens on a
real, current ledger snapshot with this fix applied. This is expected and unsurprising
given §3 — the change touches a function nothing in the boot/replay path calls — but it
was run rather than assumed.

Deleted the ledger copy (and its `-wal`/`-shm` siblings) immediately after use, from the
scratchpad directory it was copied into. Verified via `ls` that the scratch directory
holds only `replay.py` afterward.

## 5. Cleanup / disk

- Removed the ledger copy and sidecar files from the scratch dir.
- `git status --porcelain --ignored` in this worktree shows only ignored cache
  directories (`.pytest_cache`, `.ruff_cache`, `__pycache__`) — no stray tracked-file
  edits, no leftover probe files under the repo.
- The mutation-test edit to `src/tbot/compute/indicators.py` was reverted; `git diff`
  against HEAD is empty.

## Conclusion

- ruff: clean.
- Full suite: 4512 tests, 0 failures, 0 errors, 9 skipped — matches the author's
  claimed numbers.
- Both new regression tests are mutation-proven (fail on reinstated defect, pass on
  fix) — 0 of 2 decorative.
- Call path traced: `shift_for_execution` has no caller under `src/` or `scripts/`;
  the live next-bar rule is enforced elsewhere (`read_regime` / `closed_only`),
  unaffected by this change.
- Ledger replay (`rebuild_portfolio` then `build()`) against a real snapshot of the
  live ledger: **ok**, no raise escaped either call.

**safe_to_merge: true.**
