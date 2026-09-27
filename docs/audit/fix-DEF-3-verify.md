# Independent verification: fix group DEF-3 (survivors[22], test-integrity#8)

Verifier role: did not write this fix, ran the code rather than trusting the
author's report. Checked out detached at `ff441a0a52d5aa304f8ec2d77c8c01eba098fe99`
("Fix DEF-3 round 2 (survivors[22], test-integrity#8): close the decorative
gap in the lock's own exit-code test"), merge-base with `aee1d6d` (tip of the
prior merged fix, DEF-5's predecessor chain). The full DEF-3 group is three
commits on top of `aee1d6d`:

- `654e880` DEF-3: close the untested restart half of `trades_today`
  (test-integrity#8) — adds `tests/test_deferred_wave_g22.py`, a wholly new
  file/test.
- `f3e7ff6` DEF-3 round 2: pin process ancestry so the launchd-vs-shell check
  is deterministic — modifies `tests/test_instance_lock.py` to pin
  `os.getppid`/`XPC_SERVICE_NAME` in two existing tests.
- `ff441a0` Fix DEF-3 round 2 (survivors[22], test-integrity#8): close the
  decorative gap in the lock's own exit-code test — rewrites
  `test_main_never_acquired_the_lock_so_two_bots_could_trade_one_account` to
  assert on `acquire_for_process` call count, the lock outcome, the first
  holder's on-disk record, and (via a `build` spy) that no cycle ran, instead
  of the exit code alone.

**No production code is touched anywhere in this group.** `git diff aee1d6d..ff441a0
--stat` shows only `tests/test_deferred_wave_g22.py` (new, 113 lines) and
`tests/test_instance_lock.py` (+113/-3). This is a pure coverage-closing fix:
the finding the group answers ("current code is correct, but nothing proved
it") is not a code defect, so there is nothing in `src/` to review for a
behavior change. That also means requirement zero ("nothing may degrade the
app") is satisfied by construction here — no runtime path changed.

## 1. ruff and full suite

```
ruff check src tests scripts   -> All checks passed!
pytest -q -p no:randomly --junitxml=...   -> 6024 tests, 0 errors, 0 failures, 10 skipped, 254.1s
```

Matches the author's claimed numbers exactly (6024/0/0/10). Full log and XML
were written to my scratchpad and are not part of this worktree's tracked
tree.

## 2. Mutation-proving every test this group added or rewrote

Two mutants, applied to the actual source (not a copy), test run, `git diff`
confirmed non-empty while the mutant was in, defect reverted, `git diff`
confirmed empty again afterward. Both were genuine edits to
`src/tbot/engine.py` / `src/tbot/app.py`, not edits inside the test files.

**Mutant A — `Engine.trades_today` returns only the process count**
(`src/tbot/engine.py`, the named finding's own defect: delete the book half).

```python
# was: return max(len(self._opened_on(day)), self._entries_by_day.get(day, 0))
return self._entries_by_day.get(day, 0)
```

`pytest tests/test_deferred_wave_g22.py` ->
`test_trades_today_survives_a_restart_by_counting_the_replayed_book` FAILED:
`assert 0 >= 2` ("a fresh process undercounted today's trades against the
replayed book"). Reverted; `pytest tests/test_deferred_wave_g22.py` -> 1
passed; `git diff src/tbot/engine.py` empty. This is the new test added in
this group and it is a genuine guard, not decorative.

**Mutant B — the round-2-named defect itself**, `main`'s lock call disabled
(`src/tbot/app.py`):

```python
# was: if trading_path:
if trading_path and False:
```

`pytest tests/test_instance_lock.py::test_main_never_acquired_the_lock_so_two_bots_could_trade_one_account`
FAILED in ~1s (no 159s live-network hit, confirming the `build` spy is
actually intercepting): `assert len(acquire_calls) == 1` ->
`assert 0 == 1` ("zero calls means the lock check was skipped entirely and 0
was returned by coincidence"). This is exactly the decorative gap the round-2
verifier (`docs/audit/fix-DEF-3-round2-required.md`, not read for this
verification, only its existence and title referenced from the commit
message) reported against the *old* body of this test, where `assert code ==
LOSER_EXIT_CODE` alone passed (0 == 0) even with the lock call fully disabled.
The rewritten test closes that gap: it now fails fast and for the right
reason. Reverted; that single test passes again; `git diff src/tbot/app.py`
empty.

I did not separately reinstate the "ancestry-hazard" mutant (`getppid` pin
4242 -> 1, drop `XPC_SERVICE_NAME`) that the commit message also claims this
test still catches — that mutant lives inside the test's own monkeypatching,
not in `src/`, and the two source-level mutants above are the ones that
matter for "is this fix real." I did confirm the pinning is present and that
the test file compiles/collects and runs green under the current, unpinned
ancestry of my own pytest process, so the pin is at minimum not breaking
anything live.

**Count: 1 test added, fully mutation-proven, genuine. 1 existing test
substantially rewritten to close a previously-decorative assertion, fully
mutation-proven against the named defect, genuine. 0 decorative.**

## 3. Call-path trace, `tbot.app:main` -> the code these tests guard

- `main()` (`src/tbot/app.py:5621`) computes `trading_path = args.serve or
  args.once or not (args.status or args.lab)` (line 5755), then at line
  5762-5768, if `trading_path`, calls `acquire_for_process(load_config()["data_dir"],
  wait_s=...)`. If `outcome.lock is None` it returns `outcome.exit_code`
  immediately — `build()` (line 5770) is never reached. This is exactly what
  the rewritten test now asserts directly (`build_spy.call_count == 0`,
  `stub_app.run_once.assert_not_called()`) instead of inferring it from an
  exit code that is ambiguous with a successful run.
- `build()` (`src/tbot/app.py:4312`) opens the ledger (`conn = connect(config["sqlite_path"])`,
  line 4367), reads it via `_read_ledger_at_boot(conn)` (line 5486, never
  raises by design) and replays it via `rebuild_portfolio(conn,
  float(config["capital"]), fills=boot_fills)` (line 5487,
  `src/tbot/storage/trades.py:994`) into the `Portfolio` the `Engine` trades
  from.
- `Engine.trades_today` (`src/tbot/engine.py:4726`) is called once per
  candidate from `Engine._account_state` (line 4700,
  `trades_today=self.trades_today(now)`), which builds the `AccountState` fed
  to risk rule R16 (`src/tbot/risk/rules.py:780`,
  `if max_trades and ctx.account.trades_today >= max_trades`). The book half
  of the max (`len(self._opened_on(day))`, positions from the replayed
  `Portfolio`) is exactly what Mutant A above deletes, and exactly what
  `rebuild_portfolio` at boot exists to populate before the first candidate
  is ever judged — so a restarted process, on cycle one, already has a
  correct `trades_today` without having filled anything itself.

Both fixed tests sit directly on this path: one on the lock gate that decides
whether `build()`/ledger replay/trading happens at all, the other on the
value `trades_today` that gate's downstream risk rule reads on every cycle
after a restart.

## 4. Live-ledger replay (boot path), copy deleted after

Copied the live ledger **once**, source opened `mode=ro`:

```
sqlite3 "file:/Users/tejaraognadra/.trading-bot/tbot.sqlite3?mode=ro" \
  ".backup '<scratchpad>/def3-ledger-copy.sqlite3'"
```

then moved the copy to `<scratchpad>/replay-dir/tbot.sqlite3` and pointed
`TBOT_DATA_DIR` at that directory only — the live `~/.trading-bot` tree was
never touched after the single `.backup` read.

Ran, in this worktree's checkout (the code under verification):

```python
config = load_config({"TBOT_DATA_DIR": REPLAY_DIR})
conn = connect(config["sqlite_path"])
portfolio = rebuild_portfolio(conn, float(config["capital"]))
# -> replayed 50 fills from the ledger: cash $934.51, 0 open (log)
# -> rebuild_portfolio OK: positions=15 cash=934.51
conn.close()
app = build({"TBOT_DATA_DIR": REPLAY_DIR, "TBOT_DRY_RUN": "true"}, read_only=True)
# -> build() OK: engine positions=15
app.close()
```

`rebuild_portfolio` completed without raising: 50 fills replayed, 3
cross-venue fills correctly skipped-and-logged rather than absorbed (the
`VenueMismatch` guard doing its job, not a bug), 15 open positions, $934.51
cash. `build()` then completed without raising and returned a real
`Application` with the same 15 positions on its engine's portfolio; it logged
`DESK HALTED AT BOOT` because this replay's `TBOT_DRY_RUN=true` simulator
broker doesn't match the ledger's real `webull` fills — that is the
venue-mismatch halt guard correctly refusing to let a simulator trade a real
book, not a crash or an unhandled raise. **No traceback, no exception
propagated out of either call.** This is the exact path the task's
"near-miss" warning names (a raise escaping `rebuild_portfolio`/boot replay) —
confirmed clean here, on today's real ledger, under this group's code.

Copy deleted immediately after:
`rm -rf <scratchpad>/replay-dir` — confirmed gone. Nothing under
`~/.trading-bot` was opened except the one read-only `.backup`.

## 5. Working tree left clean

`git status --porcelain --ignored` after all mutation tests were reverted
shows only ignored cache directories (`.pytest_cache`, `.ruff_cache`,
`__pycache__`) — no tracked file differs from `ff441a0`'s committed state.
`git diff` is empty.

## Verdict

- ruff: clean.
- Full suite: 6024 tests, 0 failures, 0 errors, 10 skipped — matches the
  author's claim exactly.
- Both tests this group added/substantially rewrote are mutation-proven
  against the defects they name: 2 genuine, 0 decorative.
- Call path traced end to end from `main` through the lock gate and through
  `build`'s ledger replay to `Engine.trades_today` and R16.
- Live ledger replay (`rebuild_portfolio` then `build()`) completed with no
  raise, on a fresh copy of today's real ledger; the copy is deleted.
- No production code changed by this group, so there is no behavior-change
  risk to weigh against requirement zero; the change is coverage-only.

**safe_to_merge: true**
