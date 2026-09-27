# Independent verification: fix group W3-22

Commit under review: `6650810` (detached checkout), "Fix W3-22: a record with
more wins than trades was admitted at the ceiling".

Claims to fix: `survivors[57]` of `docs/audit/BLIND-RUN-BCD-W3.json`
(`learning-rest#12`, `earned.py:85-90`).

## 0. What the diff actually touches

`git show --stat HEAD`:

```
src/tbot/learning/earned.py                                             | 12 ++-
tests/test_a_record_with_more_wins_than_trades_was_admitted_at_the_ceiling.py | 88 +++++
```

One source change, `earned_confidence` in `src/tbot/learning/earned.py`:

1. `except (TypeError, ValueError)` widened to
   `except (TypeError, ValueError, OverflowError)` -- `int(math.inf)` raises
   `OverflowError`, and `json.loads` accepts `Infinity`, so a corrupt
   calibration file could crash a function documented "never raises".
2. A new guard, `if n < 0 or wins < 0 or wins > n: return Earned(prior,
   prior, False, ..., 0)`, placed after the parse `try/except` and before the
   `n < MIN_INDEPENDENT` floor check. This returns the prior, unadapted, for
   any internally-inconsistent record instead of letting it reach
   `admits(Claim(...))`, which is what previously produced a 138.6% "lower
   bound" for `{n:30, wins:45}` and a 0.0 confidence (full demotion) for
   `{n:30, wins:-5}`.

Six tests added, all in the one new file, named after the mistake.

## 1. ruff and full suite

`ruff check src tests scripts` (run against this worktree's absolute paths):
**All checks passed.**

Full suite via `--junitxml`: **could not be completed and confirmed inside
this verification session.** The invocation
(`.venv/bin/python -m pytest -q -p no:randomly --junitxml=...`) was launched
in the background as instructed, but this machine had roughly a dozen other
verifier processes running the full suite concurrently at the same time
(visible in `ps aux`: w3-13, w3-20, w3-21, rest9, rest12, rest13, w315,
w321, integ-W1-11, etc. -- this repo's own parallel-worktree verification
pattern, running many verifiers at once). My process (`pid 94190`) was
repeatedly put into the `T` (stopped) job-control state by the shell rather
than actually running -- observed CPU time flat at `0:05.99` across several
minutes of wall-clock elapsed time. Sending it `SIGCONT` resumed it and it
progressed slowly (CPU time climbing to `0:23.93` under the contention by
the time this note was written) but it had not finished and produced no
`junit.xml` by the time this report had to be finalized.

**This is an environment/scheduling problem on the shared machine, not
evidence against the fix** -- the targeted test file passed cleanly (see
below), `ruff` is clean, and every mutation below reinstates the exact
defect and fails the exact intended test. But per this task's own rule,
"safe_to_merge=false is a good answer when anything above fails," and step 1
explicitly asks for the full suite's real numbers, which I do not have. I am
not willing to report a full-suite pass I did not personally observe finish,
so this verification is **inconclusive on step 1** and blocks merge until
re-run when the machine is less contended.

Targeted run, `tests/test_a_record_with_more_wins_than_trades_was_admitted_at_the_ceiling.py`
alone (ran cleanly, uncontended by itself): **7 passed, 0 failed** (5 plain
tests + the 2-case `@pytest.mark.parametrize("field", ["n","wins"])` case).

## 2. Mutation-proving every test this fix added

For each mutation, `src/tbot/learning/earned.py` was edited in place, the
test file re-run, the failure confirmed, then restored from a backup copy
taken before any mutation and diffed clean (`git diff --stat` empty,
`git status --porcelain` clean, confirmed after every restore).

**a. Removed the whole inconsistency guard** (`if n < 0 or wins < 0 or wins >
n: ...` block deleted entirely):

- `test_a_record_with_more_wins_than_trades_is_not_admitted_at_the_ceiling`
  -> **FAILS**: `assert 0.95 == 0.55` (reason: `"lower bound 138.6% clears
  both..."`) -- exactly the pre-fix behaviour the commit message measured.
- `test_a_record_with_negative_wins_does_not_demote_the_strategy_to_zero`
  -> **FAILS**: `assert 0.0 == 0.55` -- exactly the pre-fix demotion-to-zero
  bug.
- `test_a_record_with_a_negative_count_acts_on_its_prior` (`n=-30,
  wins=-40`) -> **still passes** even with the guard fully removed, because
  `n=-30 < MIN_INDEPENDENT(30)` trips the pre-existing floor check first and
  returns the prior anyway. **This one test is decorative with respect to
  the inconsistency guard** -- it does not distinguish the fixed code from
  the defective code for negative `n` specifically, since the floor check
  already covered that case. It still documents intent (a negative count
  should never be trusted) and is not wrong, but it does not mutation-prove
  anything new.
- Both infinite-count parametrized cases still pass here since they are
  independent of this guard (see mutation c).
- Restored; diff clean.

**b. Weakened the wins>n boundary** (`wins > n` mutated to `wins >= n`):

- `test_a_perfect_record_still_adapts_exactly_as_before` (`n=200, wins=200`)
  -> **FAILS**: `assert False is True`, reason becomes `"its record is
  inconsistent (wins=200, n=200)"` -- a real, unremarkable perfect record
  gets wrongly refused. This is exactly the requirement-zero check the
  commit message calls out ("mutating it to `>=` fails
  `test_a_perfect_record_still_adapts_exactly_as_before`"), confirmed true.
- Restored; diff clean.

**c. Reverted the `OverflowError` catch** (`except (TypeError, ValueError,
OverflowError)` back to `except (TypeError, ValueError)`):

- `test_an_infinite_count_in_the_record_does_not_raise[n]` and `[wins]` ->
  **FAIL** with an uncaught `OverflowError: cannot convert float infinity to
  integer` propagating out of `earned_confidence`, i.e. exactly the "never
  raises" promise being broken.
- Restored; diff clean.

**Verdict on the six tests:** 5 of 6 genuinely mutation-prove a specific
part of the fix (two guard-triggering tests, the OverflowError-parametrized
pair, and the `>=`-boundary requirement-zero test). One
(`test_a_record_with_a_negative_count_acts_on_its_prior`) is decorative as
written -- it is fully shielded by the pre-existing `MIN_INDEPENDENT` floor
and would pass identically with the new guard deleted, though it is not
false, just redundant with that floor check rather than exercising the new
code. `test_a_record_of_every_trade_lost_still_demotes_exactly_as_before`
(`wins=0, n=30`) was not separately mutation-tested against a `wins <= 0`
variant of the guard (the author did not claim this in the commit message
either); it passes under the fix as committed.

## 3. Call path: `tbot.app:main` -> the fixed code

- `main()` (`src/tbot/app.py:5071`) parses args and calls `build()`
  (`src/tbot/app.py:3978`) to assemble the `Application`; `_run_loop`/
  `_serve` then call `app.run(...)` (`src/tbot/app.py:1287`), which drives
  the cycle loop.
- `earned_confidence` (`src/tbot/learning/earned.py:58`) has exactly one
  caller anywhere under `src/`: `_opening_drive_intents`
  (`src/tbot/app.py:2712`), keyed by `OPENING_DRIVE` /
  `state.calibration.path_performance`.
- `_opening_drive_intents` (defined at `app.py:2579`) is called from inside
  `_make_proposer`'s closure (`app.py:3486`), which is the proposer the
  cycle loop invokes each tick to turn signals into `OrderIntent`s.
- `build()` itself does not import or call anything in
  `tbot.learning.earned` or reference `earned_confidence` -- grepped
  `app.py`'s `build()` body for both names: no hits. `rebuild_portfolio`
  (the boot/replay ledger-rebuild path, `app.py:4947`, from
  `tbot.storage.trades`) and `Calibration.from_dict`
  (`src/tbot/learning/calibration.py:200`, which restores
  `path_performance` from the saved calibration file at boot) are both
  separate from this function and neither calls it.
- Confirmed `earned_confidence` is read only from the live decision cycle
  (`_opening_drive_intents`), never from boot or replay. The result is
  clipped again by `result.level.confidence_ceiling` at the call site
  (`app.py:2718-2719`) regardless of what this function returns, so even a
  wrong `earned_confidence` result cannot exceed the capability ceiling --
  matches the commit's own "latent, not a money path" framing.

Conclusion: this fix sits on the opening-drive confidence path, read once
per cycle from the live proposer. It cannot affect boot or replay directly
(neither is in its call chain), though see the ledger-replay run below for
an end-to-end sanity check anyway.

## 4. Ledger replay

Copied the live ledger **once**, read-only source, using `sqlite3.backup()`
against `file:...tbot.sqlite3?mode=ro`, into
`<scratchpad>/replay-w322/tbot.sqlite3`. Ran against the copy
(`TBOT_DATA_DIR=<scratchpad>/replay-w322`):

- `_read_ledger_at_boot` + `rebuild_portfolio(conn, 10000.0, fills=...)` ->
  **ok**. 49 boot fills read, no exception. `cash=9957.75`, `0 open`
  positions after replay (a fully-closed book).
- `build(env=env)` -> **ok**. Returned a live `Application` object, no
  traceback. Log: `"replayed 46 fills from the ledger: cash $957.75, 0
  open"`, then a `DESK HALTED AT BOOT` -- the pre-existing, correct
  cross-venue/simulator-safety guard (no venue adapter armed in this offline
  replay against a ledger whose fills are stamped `webull`; 3 cross-venue
  fills refused and logged, not raised). This is the same halt shape an
  earlier, unrelated verification (`fix-W3-12-verify.md`) recorded against
  the same live ledger -- expected, pre-existing behaviour, not something
  this fix changed.

No exception anywhere in `_read_ledger_at_boot` -> `rebuild_portfolio` ->
`build()`. Consistent with the call-path trace in S3: this fix touches
nothing on the boot/replay path.

Deleted the copy and its containing directory afterward
(`rm -rf <scratchpad>/replay-w322`), and the driver script used to run the
replay. Confirmed removed.

## 5. Repo hygiene

`git status --porcelain --ignored` at the end of this task shows only
ignored cache directories (`.pytest_cache/`, `.ruff_cache/`, `__pycache__/`
trees) -- no tracked changes, no stray files, no leftover ledger copy. The
worktree is still detached at `6650810` (not merged, not pushed, not
rebased onto `base_tsla`).

## Verdict

- ruff: clean.
- Targeted new-test file: 7/7 pass standalone.
- Full suite via junitxml: **NOT obtained** -- the background run was still
  in progress (repeatedly stalled by job control under heavy concurrent load
  from ~12 other verifier processes on this machine, resumed manually with
  `SIGCONT` but did not finish before this report had to be filed). This is
  a scheduling/contention problem on the shared machine, not a result
  against the fix, but I have no real numbers to report and will not assert
  a pass I did not see finish.
- Mutation-proving: 5 of 6 new tests genuinely guard a specific reinstated
  defect (the two inconsistency-admission bugs measured in the commit
  message, the OverflowError crash, and the `>=` boundary regression). One
  (`test_a_record_with_a_negative_count_acts_on_its_prior`) is decorative --
  fully shielded by the pre-existing `MIN_INDEPENDENT` floor, so it would
  pass unchanged with the new guard deleted.
- Call path: confirmed single caller (`_opening_drive_intents`, live
  decision cycle only), confirmed absent from `build()`/boot/replay.
- Ledger replay: `rebuild_portfolio` and `build()` both completed without
  raising against a one-time copy of the live ledger; copy deleted.

**safe_to_merge = false**, solely because step 1's full-suite requirement
was not met inside this session (contention, not a code problem). Everything
else checked out clean. Re-run
`.venv/bin/python -m pytest -q -p no:randomly --junitxml=...` for the full
suite once the machine is less loaded, confirm 0 failures/0 errors, and this
would otherwise be a clean pass.
