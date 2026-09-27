# Independent verification: fix W3-17

Claim under test: fixes `survivors[46]` in `docs/audit/BLIND-RUN-BCD-W3.json`
(the short-chart note quoting "250" while the gate reading it is
`MIN_BARS=200`). Commit under review: `5158bb7` ("Fix W3-17: the short-chart
note quoted 250 bars while the gate is MIN_BARS=200"), checked out detached
in an isolated worktree. Not written by this session; verified by running the
code, not by reading the author's report.

## 1. ruff and full suite

```
ruff check src tests scripts   -> All checks passed!
```

Full suite, `pytest -q -p no:randomly --junitxml=...`, counted from the junit
XML `<testsuite>` attributes, not from a summary line:

```
tests=4512  failures=0  errors=0  skipped=9  time=574.7s
```

Matches the author's claimed numbers (4512 / 0 / 0 / 9 skipped) exactly.

## 2. Mutation-proving the added tests

`tests/test_regime_min_bars_note.py` adds two tests. Both were mutation-tested
by reinstating a defect in `src/tbot/compute/regime.py`, running the file's
tests, confirming the expected failure, then restoring the source to the
committed version (confirmed via `git --no-pager diff --stat` showing empty
before returning it to that state).

**Mutation A — reinstate the literal 250** (the actual mistake this fix
addresses): replaced the fixed `notes=[...]` f-string with the original
`notes=[f"only {len(closes)} bars; recursive indicators need 250 to
converge"]`.

Result:
```
test_the_short_chart_note_quoted_250_bars_when_the_gate_is_min_bars FAILED
  AssertionError: the operator is told a bar count other than the 200 the
  gate uses: 'chart unreadable: only 199 bars; recursive indicators need 250
  to converge'
  assert 200 in [199, 250]
test_the_gate_itself_is_unchanged_by_the_wording_fix PASSED (unaffected, as
  expected -- it guards the threshold, not the wording)
```
This test genuinely guards the named mistake. Not decorative.

**Mutation B — move the gate itself** (`len(closes) < MIN_BARS` ->
`<= MIN_BARS`), to check the second test is not decorative filler:

Result:
```
test_the_short_chart_note_quoted_250_bars_when_the_gate_is_min_bars PASSED
  (still names 200 bars correctly -- this test does not care where the gate
  sits, only what it says)
test_the_gate_itself_is_unchanged_by_the_wording_fix FAILED
  AssertionError: assert False
  where False = Regime(... bars_used=200 ...).is_known
```
This test genuinely guards Requirement Zero (the gate must not move). Not
decorative.

Both source mutations were reverted; `git --no-pager diff --stat` against
HEAD is empty and both tests pass green on the restored source.

**Verdict: 2 of 2 added tests are real regression tests, mutation-proven in
both directions asked for (gate-unchanged and wording-fixed). 0 decorative.**

## 3. Call path trace, `tbot.app:main` -> the fixed code

```
main() [app.py:5071]
  -> build(env)                         [app.py:3978]  (--once/--serve/loop all call build() first)
  -> _run_loop(app, ...) / app.run_once() / _serve(app, ...)
       Application.run_once()           [app.py:998]
         if dashboard.regime_reader is not None:
             dashboard.regime = dashboard.regime_reader()   [app.py:1021, inside try/except]
  -> dashboard.regime_reader == get_regime  (bound at build() time, app.py:4822)
       get_regime()                     [app.py:4100]
         return read_regime(series)     [app.py:4188]  <-- THE FIXED FUNCTION
```

`read_regime` is imported at `app.py:79` from `tbot.compute.regime`, and is
the function whose `notes=[...]` string was edited. The call at `run_once` is
wrapped in `try/except Exception` (app.py:1019-1035) which already existed
before this fix and is untouched by it, so this stays true to "a cycle never
raises" regardless of anything `read_regime` does.

**Downstream reader:** `GET /api/regime` [`web/api.py:5050`] serves
`state.view.regime.describe()` (`web/api.py:5074`) when `state.view.regime` is
not `None` — that value is exactly what `run_once` assigned from
`get_regime()`. The dashboard renders that `describe` field. Confirmed by
reading both files; no separate stub.

**Restart:** `Regime` is not persisted anywhere (grep for `regime` across
`src/tbot/storage/` found no writer table/file). `dashboard.regime` starts
`None` and is recomputed by the first post-restart cycle's `get_regime()`
call, so there is nothing for a restart or ledger replay to disagree with.

**Not in scope, correctly disclosed by the author:** `web/api.py:5061` still
hard-codes `"no chart read yet; needs 250 five-minute bars to converge"` on
the `r is None` (never-read-a-chart) branch — a different message on a
different, unfixed path in a file this group did not touch. Confirmed present
at that line; it is a pre-existing, separate defect the author named rather
than hid, not something this fix regresses.

**No raise was added.** Diffed the change: it is a string literal edit only,
inside the same early-return branch that already existed. No new exception
path was introduced, so this fix cannot be the near-miss pattern (a new raise
escaping `rebuild_portfolio` at boot). Confirmed directly in step 4 below as
well.

## 4. Ledger replay

Live ledger `~/.trading-bot/tbot.sqlite3` (146,812,928 bytes) was opened
**read-only** (`sqlite3 -readonly file:...`) and `.backup`'d exactly once into
a scratch copy outside the repo
(`$SCRATCHPAD/replay_data_dir/tbot.sqlite3`, `TBOT_DATA_DIR` pointed at that
directory so nothing under the live path was ever opened read-write).

Ran, against the copy only:

```
rebuild_portfolio(conn, 1000.0)
  -> OK: cash=957.7500341999998, positions=14
     (log: "replayed 46 fills from the ledger: cash $957.75, 0 open" plus the
      pre-existing, expected "3 cross-venue fill(s) ... reconcile by hand"
      ERROR log -- an existing, correct guard on this book, not a raise)

app.build(env={TBOT_DATA_DIR=..., TBOT_SQLITE_PATH=...})
  -> OK: returns Application
     (log: pre-existing "DESK HALTED AT BOOT" guard fired, as expected,
      because no venue adapter/credentials are armed in this isolated check
      -- that guard logs and halts gracefully, it does not raise)
  -> application.close() -> OK
```

Neither step raised. **Replay: ok.**

The scratch copy and its containing directory were deleted immediately after
(`rm -rf .../replay_data_dir`). The live ledger's size and mtime were
confirmed unchanged after the check (146,812,928 bytes, mtime 12:15,
predating this check) -- it was never opened for write.

## 5. Cleanup / disk

`git status --porcelain --ignored` in the worktree shows only ignored
`__pycache__` / `.pytest_cache` / `.ruff_cache` directories -- no tracked
changes, no stray files. All probe scripts and the ledger copy this session
created were deleted. No file in `~/.trading-bot/` was modified. No order was
placed, cancelled, amended or previewed at Webull; no `.env` or plist was
touched; the live launchd bot was never restarted or queried beyond nothing
(this check did not even curl it).

## Verdict

- ruff: clean.
- Full suite: 4512 tests, 0 failures, 0 errors, 9 skipped -- matches the
  author's claim.
- Both added tests are real, mutation-proven regression tests in the
  direction that matters (reinstating the literal 250) and in the
  Requirement-Zero direction (the gate must not move). Zero decorative.
- Call path traced end to end from `main` through `run_once` to
  `read_regime`, and downstream to `/api/regime` and the dashboard. The
  `try/except` around the call site predates this change and is untouched.
- No raise was added anywhere in the diff; this is a string-literal-only
  change inside an existing branch.
- Ledger replay (`rebuild_portfolio` then `build()`) against a real copy of
  the live ledger completed without raising.

**safe_to_merge = true**
