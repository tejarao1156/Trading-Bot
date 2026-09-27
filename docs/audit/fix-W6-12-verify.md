# Independent verification: fix group W6-12

Commit verified: `d34bb8b1aa6111736dbbdf8a34ae52ab38344a36`
"Fix W6-12 x W6-19: rebase the exit-code fixture onto the buy-limit fix"

This supersedes an earlier verification of `147aa3a` (the original W6-12 fix)
found in this same file path in the main checkout. `147aa3a` was refused at
the merge gate: verified safe on its own, it broke one test on today's
`base_tsla` once combined with W6-19
(`tests/test_replay_exit_edge_exit_code.py::
test_a_vendor_identity_run_below_the_sample_floor_never_exits_zero`). `d34bb8b`
is the rebase fix -- a one-line test-fixture change, no source change -- that
resolves the combination. `147aa3a` is an ancestor of `d34bb8b`
(`git merge-base --is-ancestor 147aa3a HEAD` -> true, via merge commit
`497a132`), so this verification covers both: the original 17-finding fix and
the rebase on top of it.

Claims to fix survivors[53..69] (unit `replay-exit`, index 0..16) of
`docs/audit/BLIND-RUN-BCD-W6.json`, all located in
`src/tbot/research/intraday_exit_replay.py`. Confirmed: read
`docs/audit/BLIND-RUN-BCD-W6.json` (from the main checkout -- this untracked
audit file is not part of the worktree's tracked history) and verified
`survivors[53..69]` are all `unit="replay-exit"`, `index=0..16`, all
`location` fields inside `src/tbot/research/intraday_exit_replay.py`.

Verified in an isolated worktree
(`.claude/worktrees/wf_9f62aeaa-e0f-2`) via `git checkout --detach
d34bb8b1aa6111736dbbdf8a34ae52ab38344a36`. I did not read any prior verifier's
report before running the checks below; every number comes from a real run in
this worktree.

## 1. ruff and the full suite

- `ruff check src tests scripts` -> **All checks passed!**
- Full suite, `.venv/bin/python -m pytest -q -p no:randomly --junitxml=...`:
  **5872 tests, 0 failures, 0 errors, 10 skipped**, wall time 283.1s. Counted
  from the junit XML `<testsuite>` attributes (`tests`, `failures`, `errors`,
  `skipped`), not from a tail of the console summary. This matches the
  commit's own claimed numbers exactly, and is higher than the 5597 the
  original `147aa3a` commit message reported, consistent with everything else
  merged onto `base_tsla` since.

## 2. Mutation-proving every test this fix group added or changed

### a. `d34bb8b`'s own diff (the rebase fix itself)

The commit touches exactly one file, `tests/test_replay_exit_edge_exit_code.py`,
changing the `_cache` fixture's minute-1 ask from `1.01` back to `1.00`
(flat against minute 0). No source file is touched by this commit.

Mutation test: reinstated the original fixture (`_row(1, 1, 0.99, 1.01)`), ran
`tests/test_replay_exit_edge_exit_code.py`:

```
F.....
FAILED test_a_vendor_identity_run_below_the_sample_floor_never_exits_zero
AssertionError: this must be the real-identity path
assert 'identity=vendor_map' in '...VERDICT: INSUFFICIENT...'
1 failed, 5 passed
```

This reproduces exactly the merge-gate failure the commit message describes.
Restored the flat-ask fixture; re-ran the file: `6 passed`. Genuine guard, not
decorative.

### b. The 17-finding source fix (`147aa3a`), re-verified independently at HEAD

`d34bb8b` carries `147aa3a`'s 292-line change to
`src/tbot/research/intraday_exit_replay.py` and its 378-line addition to
`tests/test_intraday_exit_replay.py` unmodified (confirmed no further diff to
either file between `147aa3a` and `d34bb8b` other than the merge and the
fixture commit). I re-ran the mutation proof at HEAD rather than trusting the
earlier verification: saved the current (fixed) source file, replaced it with
the pre-fix version (`git show edd98cd:src/tbot/research/intraday_exit_replay.py`,
`edd98cd` = `147aa3a`'s parent) while keeping the new tests, ran the whole
`tests/test_intraday_exit_replay.py`, then restored the fixed file and
confirmed the suite was green again.

Result with the pre-fix source reinstated: **18 of 20 new/changed tests
failed** (the correct outcome -- they caught the reinstated defect):

- `test_a_buy_limit_never_fills_above_the_price_it_was_approved_at` -- FAILED
- `test_the_live_decay_ceiling_filter_is_disclosed_as_a_divergence` -- FAILED
- `test_an_entry_never_fills_against_an_ask_with_nothing_displayed` -- FAILED
- `test_an_exit_never_fills_against_a_bid_with_nothing_displayed` -- FAILED
- `test_a_ladder_decision_taken_on_the_last_minute_is_never_filled_off_its_own_bar` -- FAILED
- `test_the_end_of_data_flatten_uses_the_last_two_sided_quote_not_the_last_minute` -- FAILED
- `test_unclosed_positions_are_carried_onto_the_published_report` -- FAILED
- `test_a_failed_sessions_own_config_and_day_are_excluded_from_the_report` -- FAILED
- `test_friction_spent_today_counts_what_this_minute_already_committed` -- FAILED
- `test_the_live_engine_gates_are_disclosed_as_a_divergence` -- FAILED
- `test_the_divergence_notes_theta_minutes_follow_the_runs_own_rules` -- FAILED
- `test_zero_trades_is_never_reported_as_a_fixture_identity_problem` -- FAILED
- `test_the_published_margin_labels_its_standard_error_as_win_rate_only` -- FAILED
- `test_the_break_even_floor_follows_the_ladders_own_target_and_stop_fractions` -- FAILED (`TypeError`: pre-fix `measure_break_even_floor` has no `rules` kwarg)
- `test_an_already_expired_identity_is_never_ranked` -- FAILED
- `test_the_fill_time_affordability_recheck_still_runs_as_defense_in_depth` -- FAILED (`ValueError`: structural text search, pre-fix code shape absent)
- `test_the_break_even_floor_needs_no_contract_identity_at_all` (pre-existing test, updated by this diff) -- FAILED
- `test_every_divergence_from_the_live_path_is_stated_on_the_result` (pre-existing test, updated by this diff) -- FAILED

Two tests **passed** even with the pre-fix source reinstated:
- `test_the_replay_books_day_counters_are_not_a_decoration`
- `test_the_eligible_universe_never_admits_a_zero_ask_size_quote`

This is expected, not decoration: both exercise code paths
(`_ReplayBook.fill`'s day counters, and the `ask_size` half of
`_price_eligible`) that were **already present, unchanged, in the pre-fix
file** -- confirmed by reading `edd98cd`'s copy of both functions directly.
The commit message itself labels these as "dedicated coverage" added for
prior mutation survivors in already-shipped code, not new behaviour from this
diff, so reverting only this commit's changes correctly leaves them passing.
They are not blank checks on the fix under review; they are legitimate
regression tests for pre-existing, unrelated code, and mutation-proving them
would require mutating `_price_eligible`/`_ReplayBook.fill` themselves, which
is out of scope for this fix group.

After the check, restored the fixed source file and confirmed
`tests/test_intraday_exit_replay.py` is green again (60 passed) and
`git status --porcelain` in the worktree is clean.

## 3. Call-path trace from `tbot.app:main`

- `grep -rln "intraday_exit_replay"` across `src/`, `scripts/`, `tests/`: the
  only importers are `scripts/replay_exit_edge.py` (an operator-run script),
  the module's own test files, and two files matched only in a *comment*
  (`src/tbot/risk/order.py:207`, `src/tbot/risk/rules.py:991` -- both merely
  describe this module as *a caller of theirs*, not the reverse; confirmed by
  reading both lines).
- `grep -n "^from tbot.research\|^import tbot.research" src/tbot/app.py`:
  only `tbot.research.lab.StrategyLab` and `tbot.research.trials.TrialRegistry`
  -- neither is `intraday_exit_replay`.
- No `engine*.py` file under `src/tbot` imports anything from `tbot.research`.
- Conclusion: `intraday_exit_replay.py` is unreachable from `tbot.app:main`,
  `build()`, or the trading loop. It is a research module driven solely by
  `scripts/replay_exit_edge.py`, run by an operator on demand against the
  on-disk cbbo-1m cache, matching the commit's own upstream/downstream claim
  -- verified independently here, not merely trusted.

## 4. Live-ledger replay (`rebuild_portfolio` then `build()`)

- Live bot left untouched throughout (no restart, stop, or reconfigure; no
  `.env` or plist edit).
- Copied `~/.trading-bot/tbot.sqlite3` **once**, read-only at the source
  (`sqlite3.connect("file:...?mode=ro", uri=True)` + `.backup()` to a fresh
  file in the scratchpad, to get a WAL-consistent snapshot without touching
  the live `-wal`/`-shm` sidecars).
- `tbot.storage.trades.rebuild_portfolio(conn, 30000.0)` on the copy (via
  `tbot.storage.db.connect`, matching how `build()` itself opens it): **ok** --
  replayed the ledger, `cash=$29934.51`, `open_positions=0`, `15` positions
  total, no exception.
- `tbot.app.build(env={"TBOT_SQLITE_PATH": copy, "TBOT_DATA_DIR": scratch_dir,
  "TBOT_SYMBOL": "TSLA"}, read_only=True)` -- deliberately no
  `TBOT_ALLOW_WEBULL` in the env dict passed (not read from the real `.env` at
  all, since `build()` uses the passed `env`, not `os.environ`, for
  configuration once `env` is not `None`), so no venue adapter is armed and no
  credentials are touched: **ok**, no traceback. It replayed 50 fills from the
  ledger ($934.51 cash, 0 open), logged an `ERROR`-level (not raised) notice
  that 3 cross-venue fills could not be absorbed and require manual
  reconciliation, then correctly halted the desk at boot as designed (`DESK
  HALTED AT BOOT: ... no venue adapter here can retake the check`) because
  this ledger records fills at a real venue (webull) and no adapter is armed
  in this environment. This is the intended, non-raising safety behaviour --
  exactly what CLAUDE.md's "reconcile with the venue before any new decision"
  and "a cycle never raises" rules require -- not a crash.
- **Result: ledger replay ok.**
- Deleted the copy immediately after (`rm` in the scratchpad, outside the
  repo). The live ledger's own size/mtime were never touched (only read via
  the `mode=ro` URI).

Note on the one boot-replay near-miss called out for this run: `d34bb8b`
introduces no new `raise` anywhere (its only change is a test fixture value),
and `147aa3a`'s changes are confirmed unreachable from `rebuild_portfolio` or
`build()` by the call-path trace above, so there is no path by which this fix
group could reproduce that failure mode.

## 5. Working tree hygiene

`git status --porcelain --ignored` in the worktree, both before writing this
file and again after, shows only gitignored `__pycache__`/`.pytest_cache`/
`.ruff_cache` directories -- no stray files, no probe scripts, no ledger copy
left behind. No file outside `docs/audit/fix-W6-12-verify.md` was modified by
this verification.

## Verdict

- ruff: clean.
- Full suite: 5872 tests, 0 failures, 0 errors, 10 skipped -- matches the
  commit's own claim exactly.
- The rebase's own fixture change is mutation-proven: reinstating the old
  fixture reproduces the exact merge-gate failure; the fix removes it.
- All 18 tests `147aa3a` added or changed for new behaviour are
  mutation-proven genuine guards (failed when the defect was reinstated); the
  2 tests covering already-existing, unmodified code passed as expected and
  are not evidence of decoration in this diff.
- Call path traced independently: the fixed module is unreachable from
  `tbot.app:main`, `build()`, or `rebuild_portfolio` -- research/operator-script
  only.
- Live-ledger replay (`rebuild_portfolio` then `build()`) against a one-time
  read-only copy of the real ledger: ok, no exception, expected boot-halt
  behaviour observed and explained. No new raise anywhere in this fix group,
  and it has no reachable path into boot or replay regardless.

**safe_to_merge = true**
