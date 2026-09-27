# Independent verification: Fix W6-15

Commit under review: `2e1e4d2` — "Fix W6-15: the Cboe underlying probe
survives a bad 200 and pairs only the regular tape"

Claims to fix survivors[76, 77] in `docs/audit/BLIND-RUN-BCD-W6.json`
(`scripts/probe_cboe_underlying.py` — the Cboe-underlying-realtime tracking
probe, an operator-run measurement script, not part of the trading loop).

Verifier did not read the author's report before running the code. All
findings below are from direct execution in this worktree, checked out
detached at `2e1e4d2` (`git checkout --detach 2e1e4d2`).

## 1. ruff and full suite

```
.venv/bin/python -m ruff check src tests scripts
-> All checks passed!
```

Full suite via `--junitxml`, counted from the XML (not a summary line):

```
tests=4636  failures=0  errors=0  skipped=9
```

This matches the number the commit message claims (4636 tests, 0
failures/errors, 9 skipped).

## 2. Mutation-testing every test the commit added

`tests/test_probe_cboe_underlying.py` adds 14 test cases (including
parametrized variants) across three behavior groups. For each defect the
commit's message claims to guard, I reinstated the pre-fix code by hand,
re-ran the relevant test(s), confirmed failure, then restored the file from
an untouched copy (`diff` confirmed byte-identical restoration, and
`git status --porcelain` showed no diff against `2e1e4d2` afterward).

| # | Defect reinstated | Test(s) expected to fail | Result |
|---|---|---|---|
| 1 | Removed the inner `try/except` around `parse_cboe`/`implied_spot` in `_fetch_cboe` (back to the original unguarded code) | the 4 `test_a_cboe_200_that_is_not_a_chain_...` parametrized cases + `test_one_malformed_poll_no_longer_ends_the_collection_loop` | **FAILED as predicted** — `KeyError: 'data'` etc. raised out of `_fetch_cboe`, exactly the pre-fix behavior. All 5 tests failed. |
| 2 | `report()`: `paired = priced` (pairing filter removed entirely) | `test_a_stale_or_after_hours_live_print_was_paired_against_cboe_in_the_lag_fit` | **FAILED as predicted** — pairs 36 instead of 29. Only this test failed; the real-tape test still passed (correctly — no false positive). |
| 3 | `_live_is_regular_tape`: removed the `live_stale != "0"` check | same test | **FAILED** — pairs 30 instead of 29 (the stale row leaks back in). |
| 4 | `_live_is_regular_tape`: removed the `live_session in NOT_REGULAR_TAPE` check | same test | **FAILED** — pairs 33 instead of 29. |
| 5 | `_live_is_regular_tape`: removed the exchange-calendar `session_for`/`.contains` check (`return True` unconditionally after the first two checks) | same test | **FAILED** — pairs 31 instead of 29 (post-close rows leak back in). |
| 6 | Whitelist-only session label (`live_session.lower() != "open"` instead of the exclusion-list check) | `test_the_regular_session_filter_does_not_refuse_the_real_tape[Market open]` | **FAILED** — 0 of 30 paired instead of 30, confirming the test is load-bearing against a naive whitelist. (`open`/`Open` still matched under case-folding in this particular mutation, but `Market open` — the case the test exists to cover — failed cleanly.) |
| 7 | `collect()`: removed the `session_close` break condition | `test_a_run_past_the_close_kept_polling_after_the_session_ended` | **FAILED** — polling continued past the closed session (5 calls instead of 0). The companion "inside session" test still passed. |
| 8 | `collect()`: removed `interval = max(interval, MIN_INTERVAL_S)` | `test_a_zero_interval_polled_cboe_in_a_tight_loop` | **FAILED** — `min(sleeps) == 0.0`, i.e. a tight loop against `--interval 0`, exactly the pre-fix bug. |

**Conclusion: none of the 8 defects tested is decorative.** Every mutation
that removes a named guard makes exactly the test(s) named after it fail, and
no mutation caused an unrelated test to spuriously fail or an unrelated test
to spuriously pass. I did not find a test that passes both with and without
its guarded code (the pattern this repo has been burned by before).

I did not separately mutate `test_the_guard_still_reads_a_real_chain` (the
"other direction" for #1) or `test_the_interval_floor_leaves_the_default_cycle_alone`
(the "other direction" for #8) — these are Requirement Zero checks that the
guard must *not* over-refuse, and I confirmed by inspection plus the full
suite pass that they hold against the real (fixed) code; there is no
"defect" to reinstate for a not-too-strict check beyond what's already
covered above (over-narrowing the guard is exactly mutation #1, which was
tested).

## 3. Call path from `tbot.app:main` to the fixed code

```
grep -rn "probe_cboe_underlying" src tests scripts --include="*.py"
-> only self-references inside scripts/probe_cboe_underlying.py (its own
   docstring usage example) and tests/test_probe_cboe_underlying.py (which
   loads it via importlib.util.spec_from_file_location, not a normal import)
```

`scripts/probe_cboe_underlying.py` imports from `tbot.compute.parity`,
`tbot.data.chain`, `tbot.data.quote`, and `tbot.market_calendar` — it is a
**consumer** of `src/tbot`, never imported by anything under `src/`. Nothing
in `src/tbot/app.py` (or anywhere else in `src`) imports or calls
`probe_cboe_underlying`, `collect`, `report`, or `_fetch_cboe`. It runs only
via `python scripts/probe_cboe_underlying.py`, invoked by hand by an
operator, per its own docstring and `main()`.

This matches the commit message's claim exactly: "No raise was added. The
only caller of collect/report/_fetch_cboe is this script's main(); nothing
in src, tests or launchd imports it, so no boot or replay path can reach
it." I verified this by grep rather than trusting the claim, and confirm it
is correct — this fix cannot touch the boot or replay path, which is exactly
the class of near-miss the task brief called out.

## 4. Ledger replay (boot path), general regression check

Per the safety brief this is a general check for any new `raise` reaching
`rebuild_portfolio`/`build()`, independent of whether W6-15 itself touches
that path (it does not, per §3) — done because the brief specifically warned
about this failure mode tonight.

- Copied the live ledger **once**, via `sqlite3.Connection.backup()` from a
  `file:...?mode=ro` source connection (so the WAL is correctly consolidated
  rather than a raw `cp` that could miss in-WAL transactions), into a
  scratch data dir under the session scratchpad.
- Ran, against that copy only (`TBOT_DATA_DIR` pointed at the scratch dir,
  `TBOT_DRY_RUN=true`, no venue credentials — never touching the live
  ledger or Webull):
  1. `app._read_ledger_at_boot(conn)` then `app.rebuild_portfolio(conn, capital, fills=boot_fills)` — **ok**: `ledger_unreadable = None`, replayed 50 fills, cash $934.51, 15 positions.
  2. `app.build(env)` — **ok**: completed and returned an `Application` with a portfolio (cash $934.51 matching step 1).
- Neither call raised. The log shows an expected `DESK HALTED AT BOOT`
  message — this is the by-design cross-venue guard (`TBOT_ALLOW_SIMULATOR_ON_VENUE_BOOK`)
  refusing to let an unarmed simulator broker trade a book that records real
  Webull fills; it is a recorded halt, not an exception, and is the correct,
  intended behavior for a replay run without venue credentials.
- Deleted both the `mode=ro` backup copy and the scratch data dir
  immediately after the run. Confirmed via `git status --porcelain --ignored`
  in the worktree that nothing stray was left (only regenerable
  `__pycache__` dirs, which were also removed).

`boot_replay_on_ledger_copy = ok`.

## 5. Scope / blast radius

- Files touched: `scripts/probe_cboe_underlying.py` (119 +/-) and
  `tests/test_probe_cboe_underlying.py` (256 new lines, new file). No files
  under `src/` were touched by this commit.
- No new external data source or robots.txt concern — `cdn.cboe.com` is
  already used elsewhere in `src/tbot/data/{chain.py,chain_router.py,sources.py}`;
  this script already used it pre-fix.
- Nothing here writes to `~/.trading-bot` (confirmed by reading the script:
  it writes only to `--out`, default `/tmp/cboe_underlying_probe.csv`) and
  it places no orders — the module reads `StockAnalysisQuoteClient` and a
  Cboe URL fetch only, no broker object anywhere in the file.

## Verdict

- ruff: clean.
- Full suite: 4636 tests, 0 failures, 0 errors, 9 skipped — matches the
  commit's own claim, verified independently via junitxml.
- 8 of 8 mutation-tested defects: each reinstated defect made exactly its
  named test fail; no decorative tests found among those checked.
- Call path traced: confirmed unreachable from `tbot.app:main`, boot, or
  replay — this is a standalone operator script.
- Ledger replay (general regression check, not specific to this fix):
  `rebuild_portfolio` then `build()` against a copied live ledger — both ok,
  no raise.
- Live bot: never touched beyond one read-only `curl` to
  `http://127.0.0.1:8787/api/status` to confirm it was up; no order actions,
  no config edits, no restarts.
- Worktree left clean: `git status --porcelain --ignored` shows no stray
  files; both ledger copies deleted.

**safe_to_merge = true**
