# Independent verification — fix group REST-2

Commit under review: `d93f148` — "Webull adapter: three guards that a mutant
could remove with the suite green", checked out detached in my own worktree
(`.claude/worktrees/wf_d2116be0-de7-2`). Claims to fix REST survivors 59
(`TI-12`, index 59 = list index of `docs/audit/BLIND-RUN-REST.json` survivors),
63 (`TI-17`), 114 (`TI-11`).

## 0. Scope of the change

`git diff HEAD~1 HEAD --name-only` → **one file only**:
`tests/test_webull_broker.py` (+85 lines, 0 removed). No source file changed.
This matches the commit message's own claim ("No source changed and no raise
added, so no boot or replay caller is affected") — verified, not assumed.

Cross-checked the three claimed survivors directly against
`docs/audit/BLIND-RUN-REST.json` (`survivors` list, indices 59/63/114):

- index 59 → `TI-12`, `wb_round_nearest`, "The Webull 'rounded in the
  direction that fills' test uses prices where nearest equals the correct
  direction" — location `tests/test_webull_broker.py:642-665`, guarded code
  `webull.py:1342`.
- index 63 → `TI-17`, `wb_sell_fees`, "No test checks the fee on a Webull SELL
  fill" — guarded code `webull.py:1717-1718`.
- index 114 → `TI-11`, `wb_price_guard`, "The zero-price half of Webull's 'not
  a fill' guard has no test" — guarded code `webull.py:1700`.

All three match what the new tests target. No mismatch, no relabeled survivor.

## 1. ruff and full suite

```
.venv/bin/python -m ruff check src tests scripts
→ All checks passed!

.venv/bin/python -m pytest -q -p no:randomly --junitxml=...
→ tests=4515 failures=0 errors=0 skipped=9  (569s)
```

Counted from the junit XML `<testsuite>` attributes, not from a summary line.

## 2. Mutation-proving each new test

Reinstated each defect by hand in
`src/tbot/broker/webull.py` (the file the commit did **not** touch),
ran `tests/test_webull_broker.py`, confirmed the failure, then restored the
source and confirmed `git diff --stat src/tbot/broker/webull.py` was empty
after each round.

**a. `wb_round_nearest`** — line 1395, changed
`round_to_tick(intent.limit_price, "up" if buying else "down")` →
`round_to_tick(intent.limit_price, "nearest")`.
Result: exactly one failure,
`test_a_limit_rounded_to_the_nearest_tick_left_a_buy_a_cent_short`
(`assert sent(Side.BUY, 1.412) == "1.42"` → got `"1.41"`). All 46 other tests
in the file still passed. Restored; diff empty.

**b. `wb_sell_fees`** — lines 1816-1817, changed
```
fees = (sched.buy_fees(n) if leg.side is Side.BUY
        else sched.sell_fees(n, notional))
```
to unconditional `fees = sched.buy_fees(n)`.
Result: exactly one failure,
`test_a_sell_fill_was_costed_as_a_buy_and_dropped_taf_and_the_sec_fee`
(`0.1725 != 0.19108...`). All others passed. Restored; diff empty.

**c. `wb_price_guard`** — line 1799, dropped the `or price <= 0` clause.
Result: exactly the 3 parametrized cases of
`test_a_filled_row_priced_at_zero_was_booked_as_a_free_contract[0/0.0/-1.41]`
failed (junit: `tests=45 failures=3`, same test id, three params — no other
test in the file broke). Restored; diff empty.

Verdict: **all three new tests are mutation-proven, genuinely guarding, and
none is decorative.** Also confirmed the *positive* assertions inside the
zero-price test (the same row at $1.41 still books a FILLED fill) still pass
on real code, so the guard is not over-widened — the requirement-zero check
the commit message describes is real, not just claimed.

After all three rounds: `.venv/bin/python -m pytest -q tests/test_webull_broker.py`
→ 45 passed (0 failed), confirming the file is exactly as it was pre-mutation.

## 3. Call path, `tbot.app:main` → fixed code

Traced by grep + read, not assumed:

- `tbot.app:main` (app.py:5071) → `build()` (app.py:5215) constructs the
  broker (`WebullBroker(**creds, ...)` at app.py:282, only when
  `TBOT_ALLOW_WEBULL` and creds are present) and the `Engine` (app.py:4969)
  → `_run_loop(app, ...)` (app.py:5255) → `Application.run()` (app.py:1287)
  → `self.engine.tick(at)` (app.py:1101).
- `Engine.tick` (engine.py) calls `self.broker.reconcile()` at boot and each
  cycle (engine.py:1081) and `self.broker.submit(intent, key)` on both the
  entry path (engine.py:1421) and the exit path, `_run_exits`
  (engine.py:2367).
- `WebullBroker.submit` reaches `_order_payload` (webull.py:1347), which
  contains the rounding guard at line 1395 (mutant a), and
  `_fills_from_row` (webull.py:1755), which contains the price guard at line
  1799 (mutant c) and the fee split at lines 1816-1817 (mutant b).

This matches the writer/reader trace the commit message itself states
(`_order_payload`/`_fills_from_row`, reached from `submit()` on every cycle
and from `reconcile()` at boot). I did not just read that claim — I
independently found the same call chain by grep before comparing.

Since no source line changed, no new caller of anything is introduced; this
is purely additional test coverage on an existing, already-live code path.

## 4. Ledger replay

Copied `~/.trading-bot/tbot.sqlite3` **once**, opened as `mode=ro` on the
source side, via `sqlite3.Connection.backup()` into a private scratch file
(never touched the live file for writing). Live bot (`launchd ai.wybe.tbot`,
port 8787) was left running throughout; only used a read-only `curl` to
`/api/health` beforehand to confirm it was up, and never sent it any command.

Ran, in this worktree's venv:

1. `rebuild_portfolio(conn, starting_cash=1000.0)` on the copy →
   **OK**: returned a `Portfolio` with cash `957.7500341999998`, replayed 46
   fills from the ledger, 0 open positions (log: "replayed 46 fills from the
   ledger: cash $957.75, 0 open").
2. `tbot.app.build(env)` pointed at the same copy (`TBOT_SQLITE_PATH` /
   `TBOT_DATA_DIR` overridden to the scratch copy, no Webull credentials in
   `env`) → **OK**: returned an `Application` instance, no traceback.

`build()` logged `DESK HALTED AT BOOT` and refused to let a simulator trade
over a book the ledger says is held at Webull, plus "replay skipped 3
cross-venue fill(s) ... reconcile by hand" for 3 rows where a `simulator`
fill in the ledger was checked against a `webull`-held position. This is
**expected, correct behaviour** — it is the "reconcile with the venue before
any new decision" / "venue is authoritative" guard working exactly as
designed (I did not construct a Webull broker in this replay, deliberately,
per the safety rules above forbidding contact with the live venue), not an
exception and not a crash. No stage raised; both calls returned normally.

Deleted the ledger copy and the scratch data dir immediately after
(`ledger-copy.sqlite3`, `data_dir_replay/`); confirmed gone.

**boot_replay_on_ledger_copy: ok**

## 5. Requirement zero / "nothing may degrade the app"

All three tests assert *both* directions:
- rounding test asserts on-tick prices ($1.41, $0.29, $0.28) are sent
  **unchanged** on both BUY and SELL, not just that off-tick prices move.
- zero-price test asserts the identical row at $1.41 (a real, positive
  price) still books a FILLED fill with `price == 1.41`, alongside the
  `price <= 0` rows being refused.
- sell-fee test doesn't touch the BUY path at all; existing BUY fee tests
  (`test_a_webull_fill_carries_the_measured_venue_charge_not_only_the_schedule`
  etc.) still pass unmodified, confirmed in the full 4515-test run.

No source changed, so there is no way this change can newly refuse a
legitimate trade — it only adds coverage to guards that were already live.

## Cleanup / disk

Deleted every scratch file I created (`copy_ledger.py`, `replay_check.py`,
`junit-full.xml`, `junit-mutant3.xml`, `ledger-copy.sqlite3`,
`data_dir_replay/`) and all pycache/ruff/pytest cache dirs the runs left in
the worktree. `git status --porcelain --ignored` in the worktree is now
empty. Never restarted, stopped, reconfigured, or sent any write/order
request to the live bot; never opened the live ledger except via
`mode=ro` for the one backup copy, which is now deleted.

## Verdict

**safe_to_merge = true.**

- ruff clean, full suite 4515/4515 green, 0 errors.
- All 3 new tests are real, mutation-proven regression tests, each failing
  only when its named mutant is reinstated, and none is decorative.
- Call path from `main` to the guarded code is live and traced, not assumed.
- No source line changed, so no new caller and no boot/replay risk — the
  near-miss lesson (a new raise on the replay path) does not apply here
  because nothing new raises.
- Ledger replay (`rebuild_portfolio` then `build()`) both completed without
  exception against a real copy of the live ledger.
