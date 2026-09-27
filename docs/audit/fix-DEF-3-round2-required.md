# DEF-3, round 2: the instance-lock test that cannot see its own defect (orchestrator)

Start from commit `f3e7ff6`. Read `docs/audit/fix-DEF-3-verify.md` §2c in full. Keep everything this group already
proved: the `trades_today` restart fix, and the ancestry-determinism pins that fixed SIDE-instance-lock-env-dependent.

**Required.** `test_main_never_acquired_the_lock_so_two_bots_could_trade_one_account` must fail when `main` skips
the lock. The defect is `if trading_path and False:` around `acquire_for_process` in `app.py:main`. Today the test
passes under that defect, because a refused start and a normal `--once` run both return 0 (`LOSER_EXIT_CODE == 0`,
kept deliberately so launchd does not restart a loser).

- Assert on the thing that differs: the second process never got the lock, the first holder's record is unchanged,
  and no cycle ran (for example, `build` or `run_once` was never called; use a spy), not on the exit code alone.
- Keep `LOSER_EXIT_CODE == 0`, and keep `test_a_nonzero_loser_exit_became_a_launchd_restart_loop` green.
- The test must not run a real one-shot cycle against network sources under the defect. Stub what it needs, so the
  mutant fails fast instead of taking 159 s.
- Mutation-prove it with that exact defect, and with the ancestry-hazard mutant the verifier used.

Then ruff and the full suite, counted from junit.
