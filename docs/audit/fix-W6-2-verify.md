# Independent verification: fix W6-2

Commit verified: `ad52a6382b3d2718206190529b7556ced842b267` (detached checkout
from `bdfe5db`, which descends from `base_tsla`).

Claims to fix survivors 16, 17, 28, 29, 30, 39 from
`docs/audit/BLIND-RUN-BCD-W6.json`. Files touched:
`src/tbot/research/trials.py`, `src/tbot/research/strategy.py`,
`src/tbot/research/metrics.py`, `tests/test_trials.py`,
`tests/test_research.py`.

This review ran the code; it did not take the commit message's own account of
itself as evidence. Findings below are what was actually observed running
each check.

## 1. ruff

```
ruff check src tests scripts
All checks passed!
```

Clean.

## 2. Full suite (junit-counted)

```
.venv/bin/python -m pytest -q -p no:randomly --junitxml=...
```

junit root attributes: `tests="4524" failures="0" errors="0" skipped="9"`.

Matches the commit message's own claimed numbers exactly (4524 / 0 / 0 / 9).
No failures, no errors, no collection problems.

## 3. Mutation-testing every test the commit added or changed

Method: for each defect, hand-reverted only the lines that fix it (via `Edit`,
verified against `git diff`), ran the specific new/changed test(s), confirmed
they fail with the defect reinstated, then `git checkout -- <file>` to restore
exactly (confirmed via `git status --porcelain --ignored`, which shows nothing
but ignored `__pycache__`/`.ruff_cache`/`.pytest_cache` dirs before, between,
and after every mutation).

**Survivor 16 — unreadable registry overwritten by the next `record()`.**
Reverted `save()` to drop the `load_failed` guard.
`test_an_unreadable_registry_is_not_overwritten_by_the_next_record` FAILED
(`assert True is False`, i.e. `save()` returned `True` and clobbered the torn
file) with the defect reinstated. Restored, test passes again. **Genuinely
guards.**

**Survivor 17 — JSON of the wrong shape loaded as-is.**
Reverted `load()` to drop the `isinstance(data, dict)` / row-shape check.
`test_a_registry_that_is_json_but_not_an_object_of_rows_does_not_crash_startup`
(parametrized over `[1,2,3]`, `null`, `"text"`, `42`, `{"k": 1}`) — all 5 cases
FAILED with the defect reinstated: `TypeError: object of type 'int' has no
len()` for the scalar payloads, `assert 1 == 0` for `{"k": 1}` (loaded as one
row instead of being rejected). Restored, all 5 pass again. **Genuinely
guards**, and confirms the commit message's claim that this crashes `.n`
(and would crash `StrategyLab.build`, which calls `record()` next) for
malformed-but-valid JSON.

**Survivor 39 — `verdict()` benchmarked a per-observation Sharpe at variance
1.0.**
Reverted `verdict()` to call `expected_max_sharpe_from_noise(self.n)` /
`deflated_sharpe(observed_sharpe, self.n, n_observations)` without pairing
`sharpe_estimate_variance`.
`test_verdict_compares_a_per_observation_sharpe_against_a_benchmark_in_the_same_units`
FAILED (`assert 2.276 == 0.13457135945812357 ± 0.001`) with the defect
reinstated. Restored, passes again. **Genuinely guards.**

Note: the *other*, pre-existing test touching this path,
`test_the_verdict_reports_the_benchmark_the_result_has_to_beat` (edited in
this commit to use `observed_sharpe=0.1` instead of `1.2`), still PASSED under
the same reinstated defect — `2.276 > 0.1` and `deflated_sharpe < 0.95` hold
either way, so that particular assertion set does not discriminate the
variance-pairing bug. It is not the test named after the mistake (that is the
one above, which does discriminate it), so this is not treated as a decorative
regression test, but it is worth recording: if the dedicated test above were
ever deleted, this one would not catch the regression's reappearance.

**Survivor 28 — `rank()` scored an eliminated book.**
Reverted `rank()`'s `eligible` filter to drop the `e.verdict is not
Verdict.ELIMINATE` clause. `test_ranking_does_not_score_an_eliminated_book`
FAILED (`['KEEP', 'GONE'] == ['KEEP']`) with the defect reinstated — the
eliminated book came back in the ranked list. Restored, passes again.
**Genuinely guards.**

**Survivor 29a — drawdown of exactly 0.0 scored as a 100% drawdown.**
Reverted the `draw = ...` line to `-(e.metrics.max_drawdown or 1.0)`.
`test_a_book_that_never_drew_down_scores_best_on_drawdown_not_worst` FAILED
(`'DIPS' == 'FLAT'`, i.e. the book with *some* drawdown outranked the one with
none) with the defect reinstated. Restored, passes again. **Genuinely
guards.**

**Survivor 29b — undefined Sharpe (`None`) scored as 0.0.**
Reverted the `risk = ...` line to `e.metrics.sharpe or 0.0` (dropping
`_risk_adjusted`). `test_an_undefined_sharpe_from_zero_variance_is_not_scored_as_zero`
FAILED (`'NOISY' == 'STEADY'`, i.e. the steady zero-variance winner ranked
below the noisy one) with the defect reinstated. Restored, passes again.
**Genuinely guards.**

**Survivor 30 — `Metrics.summary()` crashed on `profit_factor=None`.**
Reverted `summary()` to format `self.profit_factor:.2f` /
`self.max_drawdown:.1%` directly instead of the `pf`/`dd` `"n/a"` guards.
`test_summary_of_a_record_with_no_losing_trade_does_not_crash` FAILED
(`TypeError: unsupported format string passed to NoneType.__format__`) with
the defect reinstated. Restored, passes again. **Genuinely guards.**

**Dedup regression — a second `deflated_sharpe` in `metrics.py`.**
Re-added a stub `deflated_sharpe` function (and its `__all__` entry) to
`metrics.py`.
`test_metrics_has_no_second_deflated_sharpe_that_returns_a_sharpe_not_a_probability`
FAILED (`hasattr(metrics, "deflated_sharpe")` was `True`) with the duplicate
reinstated. Restored, passes again. **Genuinely guards.**

**Other-direction tests** (`test_a_readable_registry_still_persists_every_record`,
`test_summary_of_a_record_with_losses_still_prints_the_profit_factor`,
`test_ranking_still_scores_every_book_that_was_not_eliminated`) exist to prove
the fixes don't overcorrect — a fresh/good registry still saves, a record with
real losses still prints its profit factor, KEEP/REVIEW books with a full
sample are still ranked. These aren't mutation-testable against a single prior
defect (there is no historical bug they reinstate); they were read and their
assertions independently checked against the current (fixed) code by running
the suite, and all pass. Not counted as decorative — they are Requirement Zero
checks, the right kind of test for "a guard that could refuse a legitimate
trade must be proven not to."

**Tally:** 8 distinct defects/regressions each proven by a genuinely
discriminating test (16, 17 [5 parametrized cases], 28, 29a, 29b, 30, 39,
dedup). 0 decorative tests found (none passed with its named defect
reinstated). 3 additional "good path" tests independently confirmed passing,
not mutation-applicable.

## 4. Call-path trace, `tbot.app:main` -> fixed code

- `TrialRegistry(path=...)` is constructed exactly once, at
  `src/tbot/app.py:4846`, inside `build()` (app startup, reached from `main`
  via the CLI). `__post_init__` calls `self.load()` unconditionally.
- `load()`'s new shape-check (`isinstance(data, dict)` / row check) raises
  `ValueError` only *inside its own `try`*, caught by the same function's
  `except (OSError, ValueError)` — confirmed by reading the function body:
  the `raise ValueError(...)` for the wrong-shape case sits between the `try:`
  and the `except (OSError, ValueError) as exc:` that immediately follows it,
  in the same block. Nothing escapes `load()`, so nothing escapes
  `__post_init__`, so nothing escapes the `TrialRegistry(...)` constructor
  call at boot. Confirmed by the mutation tests above too: even with the
  check *removed* (defect reinstated), the failure mode was a downstream
  `TypeError`/`AssertionError` inside test code that calls `.n` and `.record()`
  explicitly — not a raise out of `load()` itself, which is consistent with
  the guard existing precisely to stop that downstream crash from reaching
  `StrategyLab.build()` (called right after, at `app.py:4857`, with no `try`
  around it).
- `save()`'s new `load_failed` short-circuit `return`s `False`; it does not
  raise. Its only caller is `record()`, which already ignores `save()`'s
  return value (`self.save()` as a bare statement) both before and after this
  change.
- `rank()`'s new `Verdict.ELIMINATE` filter and drawdown/Sharpe changes: `rank`
  is called from `StrategyLab.leaderboard` (grepped; not itself called from
  the live per-cycle trading path — `dashboard.n_trials` reads `trials.n`
  directly, not through `rank`). `lab.leaderboard` feeds `/api/lab` and the
  `app` CLI's `lab.report`. No boot-path or per-cycle-decision caller of
  `rank()` was found in `src/tbot/app.py`.
- `Metrics.summary()`'s `n/a` formatting: called from `Evaluation.summary()`
  and (per the commit's own trace, spot-checked) `lab.report`, printed by the
  `app` CLI — not on the per-cycle order path.
- `metrics.deflated_sharpe` deletion: confirmed by grep that
  `src/tbot/research/readiness.py` imports `deflated_sharpe`,
  `expected_max_sharpe_from_noise`, and `sharpe_estimate_variance` from
  `tbot.research.trials`, **not** from `tbot.research.metrics`. The deleted
  function in `metrics.py` had exactly one importer in the whole tree before
  this commit: its own now-deleted test in `test_research.py`. No production
  code imported `metrics.deflated_sharpe`.

No raise from this diff can escape `TrialRegistry.__post_init__`, `build()`'s
call to it, or any other boot/replay path. This is not merely the author's
claim — it was traced directly against the file on disk in this checkout, and
the mutation-testing above (which forced the exact defective code paths to
execute) never produced a raise out of `load()`/`save()` themselves, only
assertion/type failures at the point a test read the corrupted state — exactly
where the old code would have crashed `StrategyLab.build()` at boot with defect
17 reinstated, and exactly what this fix is for.

## 5. Ledger replay

- Copied `~/.trading-bot/tbot.sqlite3` (opened `mode=ro`) once, via
  `sqlite3.Connection.backup()`, into a scratch directory under this
  session's scratchpad (`.../scratchpad/w62_replay_data/tbot.sqlite3`).
- `rebuild_portfolio(conn, 2000.0)` on the copy: **OK**, no raise. Replayed to
  cash=$1934.51, 15 positions.
- `tbot.app.build({"TBOT_DATA_DIR": <scratch dir>})` against the same copy
  (no `TBOT_ALLOW_WEBULL`, so no venue adapter is constructed and nothing
  reaches Webull): **OK**, no raise. Logged (as designed, not a crash): 3
  cross-venue fills skipped and reported for hand reconciliation, and "DESK
  HALTED AT BOOT" because the ledger shows a real webull-held book and no
  venue adapter was armed in this process to retake the venue check — both
  are the existing, intentional boot-time guards described in `app.py`'s own
  comments (unrelated to this diff's files), not failures of this fix.
  `app.engine.portfolio`: cash=$934.51, 15 positions (different starting cash
  than the standalone call above only because `build()` uses the
  configuration's own `capital`, not the `2000.0` I passed by hand in step 1;
  not a discrepancy in the code).
- Deleted the copied ledger and the replay/copy scripts immediately after.
  `git status --porcelain --ignored` in the worktree shows nothing but the
  standard ignored `__pycache__`/`.ruff_cache`/`.pytest_cache` directories —
  no stray files, no ledger copy left behind.

**Result: ok.**

## 6. Overall

- ruff: clean.
- Full suite: 4524 tests, 0 failures, 0 errors, 9 skipped (junit-counted).
- Every test this commit added or changed was mutation-tested by hand:
  8 distinct defects/regressions each have a genuinely discriminating test;
  0 decorative tests found.
- Call path traced from `tbot.app:main` through `build()` to
  `TrialRegistry.__post_init__`/`load()`/`save()`, and through
  `StrategyLab.leaderboard`/`rank()`/`Metrics.summary()`; no raise from this
  diff can escape a boot or replay path, and none of the four numbers this
  fix touches (`rank`, `verdict`, `summary`, the registry read/write) sit on
  the live per-cycle order path today.
- Ledger replay (`rebuild_portfolio` then `build()`) against a one-time,
  read-only copy of the live ledger: ok, no raise. Copy deleted; worktree
  clean.

No blocking finding. **safe_to_merge = true.**
