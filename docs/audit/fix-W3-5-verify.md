# Fix W3-5 — independent verification

- **Target:** `eaab936`, a detached checkout in worktree `wf_5aa504c8-5ba-6`.
- **Merge-base with `base_tsla`:** `bdfe5db` ("Merge fix W4-8"). `base_tsla` has
  since advanced through many more merges (W4-11, W5-1, W3-2, A2-3, PRIORM-1,
  W3-1, ...), so `git diff base_tsla..eaab936 --stat` shows ~11,700 lines of
  apparent deletions across 79 files. That is **not** eaab936 reverting other
  fixes — it is base_tsla's later history not being on eaab936's branch. The
  single-commit diff that matters is `bdfe5db..eaab936`, and
  `git diff bdfe5db..base_tsla -- tests/test_freshmark.py` is empty, so this
  commit's one touched file has not diverged in base_tsla since eaab936's
  parent. The patch applies cleanly on top of current base_tsla.
- **Claims to fix:** `survivors[6]` of `docs/audit/BLIND-RUN-BCD-W3.json` — the
  `compute-price` unit, index 10 finding: `_usable`'s `spot > 0.0` guard in
  `src/tbot/compute/freshmark.py` was pinned only by a call-side test
  (`test_a_non_positive_book_spot_cannot_manufacture_a_price`), which is
  decorative because a call's slide on a non-positive book spot is favourable
  and stays `recorded` whether or not the guard exists. The real exposure is on
  a held **put**, where the guard removed lets a book spot of 0.0 come back
  `Mark(bound=True, value=0.0)`, which `should_exit` reads as UNPRICEABLE at
  immediate urgency.
- **Diff (`bdfe5db..eaab936`):** `tests/test_freshmark.py`, +30 lines, one new
  function only: `test_a_non_positive_book_spot_cannot_bound_a_held_put_to_zero`.
  **No production code changed. No `raise` added or removed.**

## Verdict

**SAFE TO MERGE.**

| check | result |
|---|---|
| `ruff check src tests scripts` | `All checks passed!` |
| Full suite (junitxml, at `eaab936`) | tests=4511, failures=0, errors=0, skipped=9 (693.6s) — matches the author's claimed count exactly |
| New test items | 1 (`test_a_non_positive_book_spot_cannot_bound_a_held_put_to_zero`, parametrised inline over 2 rights × 2 bad spots inside one function) |
| Mutation-proven | **1 of 1** — fails under both the full-defect mutant and the weakened-guard mutant; the pre-existing call-only test stays green under both |
| Decorative | **0** |
| Live-ledger replay | `rebuild_portfolio` **ok** (cash $957.75, 14 open positions); `build()` **ok** (`Application` returned) |
| New `raise` | **none** (test-only commit) |
| Blocking items open | 0 |

## 1. Lint and full suite

- **Lint:** `ruff check src tests scripts` at `eaab936` → `All checks passed!`.
  Re-ran again after restoring the file from mutation testing (see §2) →
  `All checks passed!`.
- **Suite:** `pytest -q -p no:randomly --junitxml=.../w35_eaab936.xml` over the
  whole tree at `eaab936`.
  - junit root: `tests="4511" failures="0" errors="0" skipped="9" time="693.632"`.
  - This is the exact figure the commit message claims ("Suite: 4511 tests, 0
    failures, 0 errors, 9 skipped").
  - Note this run was on `eaab936`'s own (older) tree, per the harness's
    instruction to check out that commit. It is not the tree that will result
    from actually merging this single-file commit onto current `base_tsla`
    (which now has ~4,700+ tests from the later merges); the tests-count match
    against the author's own claim is evidence the two are consistent, not a
    substitute for a full-suite run against `base_tsla` at merge time, which
    the merge step should still do.

## 2. Mutation proof

The commit's own claim is two mutants, both against `_usable` in
`src/tbot/compute/freshmark.py:612-620`:

```python
def _usable(spot: float | None) -> bool:
    return spot is not None and math.isfinite(spot) and spot > 0.0
```

**Method:** backed up the file (`md5` recorded before/after), edited the one
line, ran only `tests/test_freshmark.py -k non_positive_book_spot -rA`,
restored from the backup, confirmed the restored `md5` matched and
`git status --porcelain` was clean.

### M1 — full defect reinstated: `spot is not None and math.isfinite(spot)` (drop `and spot > 0.0`)

- `test_a_non_positive_book_spot_cannot_manufacture_a_price` (the old, call-only
  test): **PASSED** — confirms it is decorative under this mutant, exactly as
  the survivor finding said.
- `test_a_non_positive_book_spot_cannot_bound_a_held_put_to_zero` (the new
  test): **FAILED**, at `P, book_spot 0.0`:
  ```
  AssertionError: P at book_spot 0.0 was corrected against:
  Mark(value=0.0, basis='shifted', ..., bound=True)
  assert 'shifted' == 'recorded'
  ```
  This reproduces the exact consequence the commit describes: a held put's
  mark comes back bound to 0.0 at immediate urgency instead of staying
  `recorded`.

### M2 — weakened guard: `spot is not None and math.isfinite(spot) and spot >= 0.0`

- Old call-only test: **PASSED** (still decorative).
- New test: **FAILED**, same signature, at `P, book_spot 0.0` (0.0 satisfies
  `>= 0.0` so the guard still lets the zero spot through as "usable"; -1.0
  would still be refused, but the loop's first failing case at 0.0 is enough
  to fail the test).

### Tally

- 1 of 1 new test item is mutation-proven in both directions tested.
- 0 decorative.
- No requirement-zero (over-strict) mutant was tested, because the new test
  makes no over-strict claim beyond what the pre-existing test suite already
  covers for positive, finite spots — the guard shape (`is not None and
  isfinite and > 0.0`) is unchanged; only the regression coverage for the put
  side was added. I did not find a plausible "guard too strict" mutation this
  new test could wrongly kill beyond what the untouched production line
  already permits.

**Restoration verified:** `md5` of `freshmark.py` after restore
(`67cfbc60f0d2089039c7fed39f6a2c2a`) matched the pre-mutation `md5`, and
`git status --porcelain` showed no diff on the file afterward.

## 3. Call path from `tbot.app:main` to the fixed code

No production code changed, so there is no new behavior to trace — the
guarded function (`_usable`, called from `_refusals` and `shift_marks`) is
unchanged. What matters here is that the code this test protects is actually
on the live path, which I confirmed by grep:

1. `main` (app.py:5071) → `build()` (app.py:3978) → the trading loop.
2. `shift_marks` is imported at `app.py:61` and called at `app.py:4269`
   (held-book marks feeding `should_exit`) and from
   `compute/marketview.py:893` inside `build_view` (the engine's own view of
   the book, used every cycle).
3. `shift_marks` (`freshmark.py:823`) calls `_refusals`, which calls `_usable`
   on both `book_spot` and `live_spot` (`freshmark.py:738, 741, 770`).
4. `api.py:3865-3898` also reads through `shift_marks` for the dashboard
   freshness panel, so the same function is both a decision-path and a
   display-path reader.

This confirms the guarded function is reachable from both a real held-position
exit decision and the dashboard, matching the commit's own "Upstream and
downstream" section.

**Raise audit:** the diff adds no `raise`, removes no `raise`, and touches only
a test file. `_usable`'s own behavior (return `True`/`False`, never raise) is
unchanged. No boot or replay caller is affected by this commit, independent of
what the ledger replay in §4 shows.

## 4. Live-ledger replay

1. **Copy.** Copied `~/.trading-bot/tbot.sqlite3` **once**, read-only source
   (`sqlite3.connect("file:...?mode=ro", uri=True).backup(...)`), into
   `<worktree>/replay_copy_w35/tbot.sqlite3` (145,432,576 bytes). Verified the
   imported `tbot` module resolved to the worktree's `src/`, not the main
   checkout's, before touching anything.
2. **`rebuild_portfolio(tbot.storage.db.connect(copy), 1000.0)`:**
   - Returned. Cash **$957.7500341999998**, 14 open positions.
   - **Result: ok.**
   - (My first attempt used a bare `sqlite3.connect()` without the project's
     row-factory wrapper and hit a `TypeError` indexing a plain tuple by
     column name — that was a bug in my own probe script, not in
     `rebuild_portfolio`; switching to `tbot.storage.db.connect` fixed it, and
     `build()`'s own internal call to the same function succeeded on the very
     first run, before I even fixed the probe.)
3. **`build({"TBOT_DATA_DIR": <copy dir>})`:**
   - Returned an `Application`.
   - Logged `replayed 46 fills from the ledger: cash $957.75, 0 open`, matching
     the cash figure other verifiers recorded today for this same ledger.
   - **Result: ok.**
   - Two `ERROR` lines were logged, both pre-existing, designed boot guards
     unrelated to this diff (which touches only `freshmark.py`'s test file):
     - "replay skipped 3 cross-venue fill(s) ... reconcile by hand"
     - "DESK HALTED AT BOOT"
4. **Cleanup.** Deleted `replay_copy_w35/` (including `mirror_queue.db` and
   `trials.json` that `build()` created inside it).

## 5. Cleanup

- Deleted: the ledger copy directory, all `__pycache__` directories created in
  the worktree, `.ruff_cache`, `.pytest_cache`.
- `freshmark.py` is byte-identical to `eaab936`'s version (md5-verified).
- The worktree is detached at `eaab936`, with no tracked edits.
- `git status --porcelain --ignored` in the worktree shows only this note as
  untracked.
