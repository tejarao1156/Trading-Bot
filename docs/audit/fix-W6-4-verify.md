# Independent verification: fix group W6-4

Commit under test: `f9dde555b94c9dfac811c7f6239d102c1978d08c` — "Refuse OPRA
slices that are not one session, and pin two untested guards", checked out
detached in my own worktree
(`/Users/tejaraognadra/Documents/GitHub/https:/github.com/tejarao1156/Trading-Bot.git/.claude/worktrees/wf_2d53f486-b0c-7`).

Claims to fix `docs/audit/BLIND-RUN-BCD-W6.json` survivors at flat list
positions [33, 34, 36, 37]. Those positions decode to `unit: "backtest"`,
per-unit index [18, 19, 21, 22] — all four in
`src/tbot/research/opra_cache.py`:
- [33] decorative test: `MinuteQuote.two_sided` crossed-quote clause had no
  regression test.
- [34] decorative test: `opra_sessions`'s cbbo-1m schema filter had no
  regression test.
- [36] real defect: a cbbo-1m slice spanning more than one session was keyed
  only by its first row's Eastern date, so the later session(s) it also
  covered were replayed twice alongside the single-day file.
- [37] real defect: two disjoint same-day slices (e.g. AM/PM pulls) were
  compared only on (span, size); the narrower one was dropped silently and
  the wider one alone was reported as "the session".

Files touched by the commit: `src/tbot/research/opra_cache.py`,
`tests/test_opra_cache.py`. Nothing else.

## 1. ruff and full suite

```
ruff check src tests scripts
All checks passed!
```

Full suite, run for real via `--junitxml`, not read from a summary line:

```
python -m pytest -q -p no:randomly --junitxml=.../junit-w64.xml
```

Result (from the junit XML `testsuite` attributes, the actual counting
mechanism, not a printed "X passed" line):

```
tests=4514 failures=0 errors=0 skipped=9
exit code 0
```

130 tests the author's commit message claimed green (`test_opra_cache`,
`test_intraday_exit_replay`, `test_option_book_replay`, `test_opra_symbols`,
`test_an_absent_vendor_figure_was_stored_as_a_vendor_zero`) are a subset of
this 4514; the author's commit message explicitly flagged the full suite as
NOT verified on their host (SIGSTOPped twice). I ran it here to completion:
green, 0 failures, 0 errors.

## 2. Mutation-testing every test the commit added

Four new tests in `tests/test_opra_cache.py`. For each, I reinstated the
exact defect the commit describes, ran only that test, confirmed it failed
for the right reason, then restored the original code and reconfirmed green.
`git diff --stat` was empty after every restore (verified after each of the
four), and is empty now.

1. **`test_a_crossed_quote_has_no_mid_and_is_never_ranked_first`**
   Mutation: `MinuteQuote.two_sided` → drop `and self.ask >= self.bid`.
   Result: FAILED — `assert not crossed.two_sided` → `AssertionError: assert
   not True`. Restored: PASSED.
   Genuine guard.

2. **`test_an_ohlcv_slice_is_never_listed_as_an_opra_session`**
   Mutation: in `opra_sessions`, `if sl.schema != "cbbo-1m":` → `if False:`.
   Result: FAILED — `assert list(sessions) == [dt.date(2026, 9, 16)]` picked
   up the ohlcv slice as an extra session, `2024-09-17` from its own header
   row leaking in. Restored: PASSED.
   Genuine guard.

3. **`test_a_multi_session_slice_is_not_replayed_twice_beside_the_single_day_files`**
   Mutation: removed the `if market_date(sl.last_ts) != day: ... continue`
   refusal entirely (reverting to keying solely by `session_date`, the
   pre-fix behaviour).
   Result: FAILED — the two-day slice reappeared as an extra entry,
   `{date(2026,9,15): 'two_days.bin'}`, beside the expected two. Restored:
   PASSED.
   Genuine guard.

4. **`test_two_disjoint_slices_of_one_session_do_not_silently_drop_half_the_day`**
   Mutation: removed the `outside`/nested check (`best[day] = widest`
   unconditionally, the pre-fix widest-wins rule).
   Result: FAILED — `pm.bin` alone was kept as 2026-09-16's session, an extra
   key the test does not expect (`am.bin` silently dropped, exactly the
   defect being guarded against). Restored: PASSED.
   Genuine guard.

All four are real, mutation-proven regression tests — none are decorative.
After each mutate/restore cycle I reran the whole `test_opra_cache.py` file
(17 tests) green, and `git status --porcelain --ignored` was empty before
finishing (pycache/.pytest_cache/.ruff_cache cleaned up).

## 3. Call path from `tbot.app:main` to the fixed code

`src/tbot/app.py` has no reference anywhere to `opra_cache`,
`intraday_exit_replay`, or `option_book_replay` (grepped the whole file: zero
hits). Its only `tbot.research.*` imports are `tbot.research.lab`
(`StrategyLab`) and `tbot.research.trials` (`TrialRegistry`). I read
`lab.py`'s and `trials.py`'s own import lists directly — neither imports
`intraday_exit_replay` or `opra_cache`, and a repo-wide grep for those two
module names outside their own files turns up only two doc-comment mentions
(`src/tbot/risk/order.py:193`, `src/tbot/risk/rules.py:879`), not imports.

The only two callers of `opra_sessions` (the function this commit changes)
are:
- `src/tbot/research/intraday_exit_replay.py:1365`
  (`replay_cached_sessions`)
- `scripts/replay_exit_edge.py:96`

Neither is reachable from `main()` / `build()` / the boot path / the trading
loop. This confirms the commit's own "Upstream and downstream" note: writer
is `DatabentoClient`'s disk cache (armed manually, no cycle), reader is the
research replay script, no restart state, no venue. Changed code is
research-only and cannot affect a live decision.

## 4. Live-ledger replay

Copied `~/.trading-bot/tbot.sqlite3` **once**, opened at the source as
`mode=ro` (`sqlite3 "file:...?mode=ro" ".backup ..."`), into a scratch dir
inside my worktree (`.verify-scratch/data/tbot.sqlite3`, 151,457,792 bytes).

- `rebuild_portfolio(conn, 2000.0)` on the copy: completed without raising.
  Correctly reproduced the known 2026-09-22 cross-venue situation (3 phantom
  simulator sells against webull-held lots, refused and logged, not
  absorbed) — matches the behaviour already documented in
  `storage/trades.py`'s comments, not a new problem.
- `tbot.app.build({'TBOT_DATA_DIR': '.verify-scratch/data'})`: completed
  without raising. Internally calls `rebuild_portfolio` again (as `build`
  always does) — same 50 fills replayed, same 3 cross-venue fills refused
  and logged, correctly landed in `DESK HALTED AT BOOT` (expected, since no
  venue was armed against a ledger whose fills are stamped `webull`).
  `app.engine.portfolio` came back with `cash=934.51`, `open_positions=0`,
  no traceback anywhere in `build()`.

Result: **ok**, both `rebuild_portfolio` alone and the full `build()` path
replay this commit's version of the ledger cleanly. This commit does not
touch `app.py`, `storage/trades.py`, or any boot/replay path — it is a
sanity check on the branch as a whole, not a prediction from the diff, and
it came back clean.

Cleanup: deleted `.verify-scratch/` (including the ledger copy) before
finishing. `~/.trading-bot/tbot.sqlite3` was opened only via the `mode=ro`
URI for the one `.backup` and is confirmed unchanged (same size and mtime
after as noted before the backup). The live bot (`launchd ai.wybe.tbot`,
port 8787) was never touched — one read-only `curl` to `/api/health`
afterward showed it still serving normally. No order was placed, previewed,
cancelled or amended at Webull.

## 5. Working tree hygiene

`git status --porcelain --ignored` in my worktree shows nothing but this
verification file (added) — no stray edits, no leftover pycache, no leftover
scratch directory. `git diff` against `f9dde55` is empty for every source
file.

## Verdict

- ruff: clean.
- Full suite: 4514 tests, 0 failures, 0 errors (junitxml), exit code 0.
- All 4 new tests are genuine, mutation-proven guards (reinstate → fails;
  restore → passes) — 0 decorative.
- Call path traced: the changed code is unreachable from `main()`/boot; only
  a research script and one research module call it.
- Ledger replay (`rebuild_portfolio` then `build()`) against a one-time
  read-only copy of the live ledger: **ok**, no raise.
- No blocking findings.

**safe_to_merge = true**
