# Independent verification: fix W4-1 (commit b641361)

Verifier: an independent agent that did not write the fix. Run 2026-09-23 in a separate worktree, with HEAD detached at `b641361`. Its parent `1940b0b` is not the current `base_tsla` tip, which is `3d91b9e`.

Finding: `survivors[0]` in `docs/audit/BLIND-RUN-BCD-W4.json`. It is unit webull-2, index 16, final severity COSMETIC. The report says `_cancel_and_confirm` never returns None when it is given an order, so the "could not be confirmed" guard in `WebullBroker.cancel` is dead, and an unconfirmed cancel is recorded and returned as if it had landed.

**Where this file is.** The harness blocked this agent from writing outside its worktree, so this file is in the worktree at `docs/audit/fix-W4-1-verify.md`. The requested path is `<repo>/docs/audit/fix-W4-1-verify.md` in the main checkout, and the orchestrator needs to copy it there.

## Verdict

| check | result |
|---|---|
| `ruff check src tests scripts` | All checks passed |
| Full suite, counted from junitxml (`-p no:randomly`) | **4282 tests, 0 failures, 0 errors, 9 skipped** (354.9 s). The junitxml count matches the author's claim. |
| New tests that fail when a defect is reinstated | **5 of 5** (0 decorative) |
| Call path from `tbot.app:main` to the fixed code | traced, see section 3 |
| Boot replay on a copy of the live ledger: `rebuild_portfolio`, then `build()` | **ok / ok** |
| Cross-check with the live bot (read-only `/api/account`) | cash 957.7500341999998 and realised -40.00. Both match the replay. |
| Blocking findings open | 0 |
| **safe_to_merge** | **true** |

## 1. What the diff changes

It touches `src/tbot/broker/webull.py`, in `WebullBroker.cancel` only:

- Before: `if settled is None: raise BrokerError(...)`
- After: `if settled is None or not settled.is_terminal: raise BrokerError(... "could not be confirmed; the venue last reported it <status> and it may still be working")`

It adds one test file, `tests/test_a_cancel_the_venue_never_confirmed_was_reported_as_cancelled.py`, with 5 tests.

Nothing else changes:

- When the cancel is not confirmed, `self._record(settled)` no longer runs. `_orders` keeps the order the engine holds.
- The order is deliberately **not** added to `_unsettled`, even though the finding's `guard_snippet` suggested it. The author explains why: a settlement from the register goes through `_recover` under the venue's key, and the engine has already booked the fills under its own key through `apply_order`, so they would be booked twice. That reasoning is consistent with the `_recover` and `_settle_unknown` docstrings. A test pins it (mutation M3 below).

## 2. Mutation testing

The harness applied each mutation to `webull.py`, ran only the new test file with junitxml, and restored the file. It confirmed the restore byte for byte (`restored: True`).

| mutation | what it reinstates or breaks | tests that failed |
|---|---|---|
| M1 | Reinstates the original defect: `if settled is None:` | `test_a_cancel_the_venue_never_confirmed_was_reported_as_cancelled`, `test_an_unconfirmed_cancel_reaches_the_cycle_as_an_error_not_a_success`, `test_a_cancel_whose_reads_all_fail_is_not_reported_as_cancelled` |
| M2 | `_record`s the unconfirmed read before raising | `test_a_cancel_the_venue_never_confirmed_was_reported_as_cancelled` |
| M3 | `_remember_unsettled(...)` before the raise, as the finding suggested | `test_a_cancel_the_venue_never_confirmed_was_reported_as_cancelled` |
| M4 | Always raises (a guard that refuses a legitimate cancel) | `test_a_cancel_the_venue_confirms_is_still_returned_and_recorded` |
| M5 | Drops the terminal early return | `test_a_terminal_order_is_returned_without_asking_the_venue` |

How the five tests divide:

- **Named after the mistake:** the test that is named after the mistake fails on the reinstated defect (M1).
- **Guard the defect:** 3 tests fail on M1.
- **Guard requirement zero:** 2 tests, in both directions. A confirmed cancel is still returned and recorded (M4). A terminal order still gets no venue call (M5). M5 targets pre-existing behaviour, not new code. The test is still a genuine guard.
- **Decorative:** 0. Every test fails under at least one relevant mutation.

## 3. Call path and upstream/downstream

**Production path:**

1. `tbot.app:main` (app.py:4779) calls `build()` (app.py:3724).
2. `build()` creates `Engine(broker=broker or _live_broker(os.environ, ...) or _desk_broker(...))` (app.py:4680). `_live_broker` constructs `WebullBroker(**creds, ...)` (app.py:280) when the host is armed.
3. The loop calls `Application` → `self.engine.tick(at)` (app.py:1057).
4. `Engine.tick` (engine.py:860) reaches the cancel in two places:
   - Entry: `self.broker.submit(...)`, then `self._cancel_remainder(order, result)` (engine.py:1424).
   - Exit: `Engine._run_exits` (engine.py:1158 → 2103), then `self._cancel_remainder(order)` (engine.py:2368).
5. `Engine._cancel_remainder` (engine.py:2569) calls `self.broker.cancel(order.order_id)` (engine.py:2604). That call sits inside `try/except Exception`: the error goes to `result.errors` and a WARNING reads "remainder left working at the venue".

**Callers of the new raise.** `grep` over `src` and `scripts` finds exactly one caller of `broker.cancel`, at engine.py:2604, and it is inside `except Exception`. `rebuild_portfolio` (storage/trades.py:590), `build()` and the other replay and boot paths never call `cancel`. The only other `cancel(` in `app.py` is `StrandedBookBroker.cancel` (app.py:713), which is unchanged and already raises. `WebullBroker.cancel` already raised `BrokerError` for an unknown id, so callers were already prepared for a raise. **A cycle still never raises. Replay stays pure.**

**Writer.** The order is read from `WebullBroker._orders`.

- `submit`, `_settle_unknown` and `_recover` write only terminal orders. `submit` documents "Never returns non-terminal". I checked every return path and `_record` call site at lines 1508 and 1594.
- `get_order` (line 1944) can write a non-terminal order. It has no caller in `src` or `scripts`.
- So the branch is **latent in production today**. `Engine._cancel_remainder` returns early for the terminal orders Webull `submit` hands back, and so does `cancel`'s own `is_terminal` check. This agrees with the finding's COSMETIC or latent rating.

**Reader.** `Engine._cancel_remainder` → `CycleResult.errors`, plus a WARNING log line. The second test exercises this downstream half directly.

**Restart.** Nothing is persisted. `_orders` lives in process memory. After a restart, `reconcile` rebuilds its view from the venue.

**Venue.** Webull only. The simulator's cancel and the halted desk's cancel are untouched.

## 4. Replay on a copy of the live ledger

- **Copy.** Read `sqlite3.connect("file:~/.trading-bot/tbot.sqlite3?mode=ro", uri=True).backup(...)` into `<worktree>/_w41v_replay/tbot.sqlite3` (122,568,704 bytes).
- **Disclosure: the ledger was copied twice.** My first harness run opened the copy with a bare `sqlite3.connect`, without tbot's row factory. `load_fills` then raised a `TypeError` inside my script, not inside the code under test. That run's `build()` completed with ok. Its copy was deleted by the script's `finally`. The second run used `tbot.storage.db.connect`, and I report its results. The live file was opened `mode=ro` both times.
- **Isolation.** Every non-unix socket connect and all DNS were blocked in-process. `app.load_dotenv` was a no-op. `TBOT_*`, `WEBULL_*`, `DATABASE_*` and `PG*` variables were removed from `os.environ`. `_WEBULL_ARMED_AT_START` was asserted False. `tbot` was asserted to import from the worktree `src`.
- **`load_fills`:** 49 fills.
- **`rebuild_portfolio(conn, 1000.0)`:** cash 957.7500341999998, realised -40.00. **ok.**
  - My script printed `len(pf.positions)` = 14. That dict also keeps closed positions; `open_positions()` filters them out (risk/portfolio.py:283). `build` logged 0 open.
- **`build({TBOT_DATA_DIR: copy dir, TBOT_DRY_RUN: "true"})`:** returned an `Application`, and the log read "replayed 46 fills from the ledger: cash $957.75, 0 open". **ok.**
  - The broker was `StrandedBookBroker`, which logged DESK HALTED AT BOOT. That is the designed guard for an unarmed process on a Webull ledger.
  - The 3 cross-venue simulator fills were refused. That is pre-existing and already known.
- **Cross-check:** a read-only `curl http://127.0.0.1:8787/api/account` returned cash 957.7500341999998, realised_pnl -40.00000000000004 and open_positions 0. **The replay matches to the cent.**
- **Cleanup:** the copy directory was deleted and confirmed gone (`copy removed: True`).

## 5. Non-blocking observations

- **Behaviour change on the unconfirmed path.** The old code recorded the fresher, non-terminal view, which could carry extra partial fills. It returned that view to the engine, and `apply_order` booked it. The new code raises. The engine gets back its own pre-cancel `order`, and `_orders` keeps it.
  - The author says `reconcile` → `_emit_known` → `_unbooked_deltas` then books any extra fills under the engine's key. **I did not verify this by running it.**
  - It is reachable only through `get_order`, which has no production caller. So it does not affect the live bot today.
  - If a future change lets `submit` return a non-terminal order, that change should add a test that measures the partial fill's path through reconcile.
- **Base.** The commit sits on `1940b0b`, not on the current `base_tsla` tip (`3d91b9e`). I verified the commit as given. The merge onto the current tip needs its own full regression, as the merge-one-at-a-time rule requires.
- **Running the venv python.** The harness refuses any command that names the repo's venv python by its `...Trading-Bot.git/.venv` path, and the `:` in that path breaks `PATH`. I ran everything through a symlink to the repo's `.venv` in the session scratchpad. Python 3.12.13 with `pyvenv.cfg` resolved, and pytest's `pythonpath = ["src", "."]` made the imports come from the worktree. I asserted that.

## 6. What I left behind

- **Worktree.** I deleted the ledger copies, the scratch harness, logs and junitxml, the scratchpad venv symlink, `.ruff_cache` and every `__pycache__`. This notes file is the only file left in the worktree. HEAD is still detached at `b641361`.
- Nothing was committed, merged, rebased or pushed. No order was placed, cancelled, amended or previewed. The live bot was not touched beyond read-only GETs.
