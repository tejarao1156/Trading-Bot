# Independent verification: fix group W6-3

Commit under test: `162675bbe2c32ddd8c440156580f67ae4be76939` ("Fix W6-3 review
findings: mutation-proof the exit-price test, un-vacuous the cost-gate test,
wire run_backtest/sweep into a real caller"), on top of its parent
`a0100931eb69ef44041d2ee067cec80c1b29170d` ("Backtests stop inventing an edge:
live cost gate, next-open exits, expiry settlement, cash cap"). Together these
two commits are the full W6-3 fix group, claiming survivors
[18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 31, 32] from
`docs/audit/BLIND-RUN-BCD-W6.json`.

Verified by running the code, not by reading the author's report. Worktree:
`.claude/worktrees/wf_2d53f486-b0c-44`, checked out detached at the commit
above. Python: the repo's `.venv/bin/python`.

## 1. ruff + full suite

```
.venv/bin/python -m ruff check src tests scripts
```
→ **All checks passed.**

```
.venv/bin/python -m pytest -q -p no:randomly --junitxml=...
```
Parsed from the junitxml `<testsuite>` element (never a summary line):

```
tests=4531 failures=0 errors=0 skipped=9
```

Matches the commit message's claim (4531 tests, 0 failures, 0 errors, 9
skipped) exactly.

## 2. Mutation-proving every test this commit touched or added

For each, the defect was reinstated in the working tree, the named test was
run alone and confirmed to FAIL, then the file was restored (`git diff
--stat` confirmed empty / `git status --porcelain` clean before moving on).

1. **`test_target_and_stop_fill_at_the_close_that_triggered_them`**
   (`tests/test_option_backtest.py`) — the exact finding from the second
   review: the test used to check only *where* a triggered exit is labelled,
   not what it is priced at.
   Reinstated defect: in `run_backtest` (`src/tbot/research/option_backtest.py`),
   replaced
   `exit_mid = _price(nxt.o, strike, left_next, modelled_iv(...), right)`
   with `exit_mid = mid_j` (price the fill at the triggering close instead of
   the next bar's open).
   Result: **test FAILED** —
   `AssertionError: the exit must be priced at the next bar's open and dte,
   not the triggering bar's own close` (`1.7756... == 1.6723... ± 1e-9`
   comparison failed). Genuinely guards; not decorative.
   Restored, confirmed `git diff --stat` empty.

2. **`test_cost_gate_divided_by_target_gain_admits_trades_live_r6_refuses`**
   (`tests/test_option_backtest.py`) — the second MAJOR finding: the old test
   looped `_live_r6_allows` over `strict.trades`, which is empty at the
   function's own defaults, so the check ran over nothing.
   Reinstated defect: cost-gate condition changed from
   `round_trip > target * max_cost_share` back to
   `round_trip > entry_mid * 100.0 * (1 / target_gain) * max_cost_share`
   (the original divide-by-target_gain defect).
   Result: **test FAILED** — `assert strict.trades == [] and
   strict.skipped_cost_gate > 0` failed with 263 trades present (the gate
   admitted trades it should have refused at max_cost_share=0.10). Genuinely
   guards.
   Restored, confirmed clean.

3. **`test_run_backtest_and_sweep_have_a_caller_outside_the_test_suite`**
   (`tests/test_run_option_backtest_script.py`, new) — the finding-27
   regression guard.
   Reinstated defect: in `scripts/run_option_backtest.py`, rewrote the two
   call sites so the grep pattern (`\brun_backtest\s*\(` / `\bsweep\s*\(`)
   no longer matches while the script still calls the same functions
   (`_rb = run_backtest; res = _rb(...)` and `_sw = sweep; out = _sw(...)`) —
   i.e. simulated "the caller quietly stopped being visible as a caller."
   Result: **test FAILED** — `assert callers` failed with `callers == []`.
   Also independently confirmed the blunter mutation (moving the whole
   script out of `scripts/`) breaks test collection with
   `FileNotFoundError`, i.e. the test file cannot even load without the
   script existing. Genuinely guards.
   Restored, confirmed clean.

4. **`test_backtester_still_has_no_caller_and_that_is_a_stated_decision`**
   (`tests/test_run_option_backtest_script.py`, new).
   Reinstated defect: appended a dummy `Backtester(None)` call inside
   `src/tbot/research/lab.py` (a file already on `app.py`'s import path).
   Result: **test FAILED** — `assert hits == []` failed with
   `['src/tbot/research/lab.py']`. Genuinely guards.
   Restored via `git checkout -- src/tbot/research/lab.py`, confirmed clean.

**Mutation-proven: 4/4.** No decorative tests found among the ones this
group added or rewrote.

(The parent commit `a010093` also claims "all 15 new tests fail on the
original source" for the rest of the W6-3 fix; I did not re-mutate all 15 —
out of scope for what `162675b`'s review-findings commit specifically
touched — but spot-checked the two it explicitly rewrote plus the two it
added, all four above, and the full suite (which includes the other 13)
stayed green throughout at the current source.)

## 3. Call-path trace from `tbot.app:main`

Grepped for importers of `run_backtest`/`sweep`/`Backtester` across `src/`
and `scripts/`:

- `scripts/run_option_backtest.py` — the new CLI entry point. Calls
  `run_backtest` and `sweep`. **Not imported by anything in `src/`** — it is
  a standalone, manually-invoked script (`python scripts/run_option_backtest.py
  --history ...`), never wired into `tbot.app.build`, `main`, the cycle loop,
  or `rebuild_portfolio`. Confirmed: `grep -rn "run_option_backtest"
  src/tbot/` → no hits.
- `src/tbot/research/readiness.py` and `src/tbot/research/trials.py` import
  `option_backtest` only for `_normal_quantile`, a helper unrelated to
  `run_backtest`/`sweep`. `trials.TrialRegistry` is imported by `app.py`
  (line 128), but it does not call either function — confirmed by grep.
- `src/tbot/research/lab.py` (`StrategyLab`, imported by `app.py` line 127)
  does not call `run_backtest`, `sweep`, or `Backtester` — confirmed by grep
  (0 hits before the mutation test in step 2.4 above; the mutation added and
  then removed one).
- `Backtester` (`src/tbot/research/backtest.py`) has no caller anywhere in
  `src/` or `scripts/` outside its own module — confirmed by the same grep
  used by `test_backtester_still_has_no_caller_and_that_is_a_stated_decision`,
  and this is the documented, deliberate decision (not a gap): the module's
  docstring and the test both say why (avoiding a second decide/fill engine
  that could drift from `option_book_replay.py`'s `ExitLadder`-based replay).

**Conclusion:** neither `run_backtest`/`sweep` (now called only from the new
manual script) nor `Backtester` (still called from nowhere, by design) sits
on the boot path, the cycle path, or the replay path. The two `raise
LookAheadError` sites added in the parent commit (`backtest.py:162,319`) are
both inside `Backtester`, which is unreachable from `tbot.app:main` →
`build()` → the trading loop, and unreachable from `rebuild_portfolio`. This
group's commit message states the same conclusion; the grep and the mutation
test both reproduce it independently. This is exactly the class of near-miss
CLAUDE.md's W6-3 preamble warns about, and here it was traced and is guarded
by a test that fails the build if it stops being true.

No new `raise` was added by `162675b` itself (the review-fixes commit) —
confirmed: `git show 162675b | grep -E '^\+.*raise[^_a-zA-Z]'` → no output.

## 4. Live-ledger replay

Live ledger copied **once**, read-only source:

```python
src = sqlite3.connect('file:~/.trading-bot/tbot.sqlite3?mode=ro', uri=True)
dst = sqlite3.connect('replay_ledger/tbot.sqlite3')
src.backup(dst)
```

- `rebuild_portfolio(connect(copy), 1000.0)`: **ok** — cash **934.51**, 15
  positions. Logged (did not raise) a "replay skipped 3 cross-venue fill(s)"
  reconciliation notice for 3 simulator fills against webull-held lots —
  expected, informational, matches the "a cycle never raises" contract.
- `tbot.app.build(env={"TBOT_DATA_DIR": <copy_dir>, "TBOT_DRY_RUN": "1"})`:
  **ok** — returned a live `Application` object, no exception. Logged the
  same reconciliation notice plus the expected "DESK HALTED AT BOOT" error
  (webull-held lots, no venue adapter armed in this replay) — matches the
  documented `_desk_broker` halt behavior for a book that describes a real
  venue when no adapter is present, not a defect.

Copy deleted immediately after (`rm -rf replay_ledger`). Confirmed via
`git status --porcelain --ignored` (post-cleanup of test/build `__pycache__`,
`.pytest_cache`, `.ruff_cache`) that the worktree shows no changes.

**Result: ok, not failed.**

## 5. Safety checklist

- Live ledger opened only via `mode=ro` URI as the copy source; copied once;
  copy deleted before finishing.
- No order placed, cancelled, amended, or previewed at Webull.
- `launchd ai.wybe.tbot` never touched; only a read-only `curl` to
  `/api/health` (200, before and after).
- No `.env` or plist edited.
- No merge, rebase onto `base_tsla`, or push. Worktree stayed on the detached
  commit throughout.
- `git status --porcelain --ignored` at the end shows only this new file
  (`docs/audit/fix-W6-3-verify.md`) as an addition; all probe files (ledger
  copy, `__pycache__`, `.pytest_cache`, `.ruff_cache`) were removed.

## Verdict

**safe_to_merge = true.**

- ruff clean.
- Full suite: 4531 tests, 0 failures, 0 errors, 9 skipped — matches the
  commit's own claim, verified by junitxml, not a summary line.
- All 4 tests this commit added/rewrote are mutation-proven (fail under the
  named reinstated defect, pass at HEAD); none decorative.
- Call-path traced from `tbot.app:main`: neither engine sits on the boot,
  cycle, or replay path. `Backtester`'s new `raise` sites are unreachable
  from any of those paths, and this is enforced by a build-failing test, not
  just documented.
- Live-ledger replay (`rebuild_portfolio` then `build()`) against a
  read-only-sourced, once-copied, then-deleted copy of the real ledger: ok
  both ways, no exception, expected halt/reconciliation logging only.
