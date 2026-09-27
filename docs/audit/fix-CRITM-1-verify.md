# Fix CRITM-1: independent verification

- **What was verified:** commit `a403b24`, checked out detached in worktree `wf_7044f0e6-73b-6`. Its parent is `cdd17aa`, and the base it builds on is `bdfe5db`.
- **The claim:** it fixes survivor 0 in `docs/audit/BLIND-RUN-BCD-CRITM.json`. That survivor is a lost entry being placed again one cent higher, beside itself.
- **Date:** 2026-09-23. I did not write this fix, and I ran every check below myself.
- **Where these notes are.** Worktree isolation refused a write to the shared checkout's `docs/audit/fix-CRITM-1-verify.md`, so this file is the worktree copy at that same relative path. Copy it across when merging.

| check | result |
|---|---|
| `ruff check src tests scripts` | `All checks passed!` |
| Full suite (junitxml, parsed) | **4520 tests, 0 failures, 0 errors, 9 skipped** |
| New tests proven by mutation | **10 of 10** fail when the defect they name is put back |
| Decorative tests | **0** |
| Call path from `tbot.app:main` to the fix | traced, and it is wired in (see section 3) |
| Boot replay on a one-time copy of the live ledger | **ok** (`rebuild_portfolio` ok, `build()` ok) |
| Blocking issues open | **0** |
| **safe_to_merge** | **true** |

## What changed (`git diff bdfe5db a403b24`)

- **`src/tbot/broker/webull.py`** gains two methods. Both read memory only and make no venue call.
  - **`WebullBroker.unsettled_legs()`** returns the set of (contract, side) pairs held by lost orders still in the unsettled register.
    - It counts only orders sent in the current market session, judged by `market_date` of `submitted_at`.
    - A stamp whose date cannot be read is counted, not skipped.
  - **`WebullBroker.rereads_rather_than_places(key)`** returns `client_order_id(key) in self._unsettled`.
- **`src/tbot/engine.py`**:
  - **`Engine._lost_order_on(intent, key)`** is new. It is asked once per candidate in the entry loop, after `_venue_refusal` and before `offered_this_tick.add`.
  - A candidate is let through when it is the lost decision's own key, because `submit` of that key only re-reads the order and never places.
  - Any other entry leg that matches a held (contract, side) is refused into `result.errors`.
  - A broker with no register (the simulator, or `StrandedBookBroker`) holds nothing back.
  - If the register cannot be read, the entry is held and the cycle continues without raising.
- **`tests/test_lost_entry_not_placed_again.py`** is a new file with 10 tests. They run the real Engine over the real WebullBroker against the scripted FakeVenue.

## 1. Lint and full suite

- **Lint.** `.venv/bin/python -m ruff check src tests scripts` printed `All checks passed!` (rc 0).
- **Suite.** I ran `.venv/bin/python -m pytest -q -p no:randomly -p no:cacheprovider --junitxml=...` over the whole worktree, with stdin redirected from `/dev/null`.
  - I parsed the XML with ElementTree. The testsuite reports tests=4520, failures=0, errors=0, skipped=9.
  - Counting the `<testcase>` elements gives the same numbers: 4520 cases, 0 failures, 0 errors, 9 skipped.
  - All 10 tests from the new file are present and passed.
- **An aborted first attempt.** My first background run was stopped by the shell (process state `T`, most likely because it read the terminal). I killed it and discarded its output, and I did not use any number from it. The figures above come from the rerun, which completed.

## 2. Mutation proof: every added test, each defect put back

**Method.**
- I copied `src`, `tests` and `pyproject.toml` to a scratch directory, and a driver script applied each mutation there.
- For each mutation it asserted that the edited text occurred exactly once, ran the new test file with `--junitxml`, and restored the original bytes in a `finally`.
- With no mutation applied, all 10 tests pass.

| mutation (the defect put back) | tests that FAIL |
|---|---|
| M0: hold removed entirely (`lost = None`; the original survivor-0 defect) | cent_higher, next_candidate_in_one_cycle, venue_then_cancelled, unreadable_register, same_key_exemption_still_holds |
| M1: same-key exemption removed (the `cdd17aa` defect) | same_key_retry…lost_fill_stayed_out_of_the_book, same_key_retry…working_lost_entry_was_never_cancelled |
| M2: held by contract only, side ignored | lost_sell_does_not_hold_back_a_buy |
| M3: no session bound on the register | ghost_lost_yesterday_does_not_hold_its_contract_today |
| M4: every entry held whenever anything is lost | does_not_hold_back_a_different_contract, lost_sell_does_not_hold_back_a_buy |
| M5: fail-open when the register cannot be read | unreadable_register_…holds_the_entry_not_the_cycle |
| M6: the hold is sticky and never lifts | venue_then_cancelled_frees_its_contract |
| M7: adapter `rereads_rather_than_places` over-broad (`bool(self._unsettled)`) | cent_higher, next_candidate_in_one_cycle, venue_then_cancelled, same_key_exemption_still_holds |
| M8: engine exempts any key while anything is lost | cent_higher, next_candidate_in_one_cycle, venue_then_cancelled, same_key_exemption_still_holds |

- **Result.** Every one of the 10 tests fails under at least one mutation, and in each case it is the mutation that matches the test's name. That is **10 mutation-proven and 0 decorative**.
- **Both directions of requirement zero are covered:**
  - **Legitimate trades still go through.** The tests for a different contract, the opposite side, yesterday's ghost order and an order the venue then cancelled catch every over-broad hold (M2, M3, M4, M6).
  - **The duplicate is still refused.** The tests for one cent higher, a second candidate in the same cycle, and a different limit beside the lost order catch every under-broad hold (M0, M7, M8).
- **The review's parent claim holds.** Under M0 (no hold at all) the two same-key-retry tests pass. The retry path therefore works without a hold, and only the `cdd17aa` version of the hold broke it.

## 3. Call path and every caller of the new code

**The path, from `main` down to the new methods:**
1. `tbot.app:main` runs `build()`.
2. `build()` constructs `Engine(broker=broker or _live_broker(...) or _desk_broker(...))` at app.py:4969.
3. `_live_broker` returns a plain `WebullBroker` (app.py:282). No wrapper class exists: a grep of `src` finds only `SimulatedBroker`, `StrandedBookBroker` and `WebullBroker`, and nothing reassigns `engine.broker`.
4. `main` then runs `_serve` or `_run_loop`, and the supervisor calls `Application.run_once`, which calls `self.engine.tick(at)` (app.py:1101).
5. In the entry loop of `Engine.tick`, `self._lost_order_on(intent, key)` is called (engine.py:1419).
6. That calls `self.broker.rereads_rather_than_places(key)`, then `self.broker.unsettled_legs()`.

**Other callers.** A grep for `unsettled_legs`, `rereads_rather_than_places` and `_lost_order_on` finds no other caller in `src`.
- Boot, `rebuild_portfolio`, `build()` and replay never reach any of them.
- Nothing new raises: `_lost_order_on` catches every exception and turns it into a refusal string.
- The entry `submit` at engine.py:1431 is the only one this gate covers. The exit `submit` at engine.py:2377 is untouched, and the survivor was about entries only.
- `research/lab.py` submits to its own simulated books, which have no `unsettled_legs`.

**The exempted retry places nothing.** I checked this in `WebullBroker.submit`, lines 1418-1461.
- A key whose client order id is in `_unsettled` goes to `_settle_unknown` (read by id, then cancel and confirm), or it raises `BrokerError`.
- It never reaches `place_order`. `_by_key` and `_recovered` are checked before that branch.

**Upstream and downstream:**
- **Writer:** `WebullBroker._remember_unsettled`, called from `submit` on the entry and exit stages of every cycle. The register is emptied by `reconcile` (`_settle_unsettled`) at the start of each cycle, and by `_record` and `_recover`.
- **Reader:** `Engine._lost_order_on`, once per entry candidate. Its output goes to `result.errors`, then `App._record_refusals`, then the `rejection` table and the "why not trading" panel.
- **Across a restart:** the register is memory only, so after a restart it is empty and holds nothing. A lost order that filled comes back through `reconcile`, which books it as a discovered fill. A lost order still *working* across a restart is not covered, and the docstring says so.
- **Venue:** the question is asked of `self.broker`, the same adapter the entry would be submitted to.

## 4. Boot replay on a copy of the live ledger

1. **Copy.** I copied `~/.trading-bot/tbot.sqlite3` once, opened as `file:...?mode=ro`, using `sqlite3.backup`. The copy went to `<worktree>/.verify/ledger/tbot.sqlite3` and was 130,191,360 bytes.
2. **Isolation.**
   - Non-unix sockets, `getaddrinfo` and `create_connection` were blocked in-process.
   - `TBOT_*`, `WEBULL_*`, `ALPACA_*`, `OPENROUTER_*`, `SUPABASE_*`, `DATABASE_*` and `PG*` variables were stripped before import.
   - `load_dotenv` was replaced with a no-op in both `tbot.app` and `tbot.storage.postgres`.
   - The harness asserted that `_WEBULL_ARMED_AT_START` was False and that `tbot` was imported from the worktree's `src`.
3. **`rebuild_portfolio(connect(copy), 1000.0)`: ok.** It returned cash 957.7500341999998 with 14 entries in `positions`.
4. **`build({TBOT_DATA_DIR: copy dir, TBOT_DRY_RUN: "true"})`: ok.**
   - It logged "replayed 46 fills from the ledger: cash $957.75, 0 open".
   - The broker was `StrandedBookBroker`, and it logged "DESK HALTED AT BOOT". That is the designed behaviour when the venue is not armed. The engine has `_lost_order_on`.
5. **Cross-check.** A read-only `curl http://127.0.0.1:8787/api/account` returned cash 957.7500341999998 and realised_pnl -40.00, which matches the replay.
6. **Cleanup.** The copy was removed in a `finally` block (`copy removed: True`), and the `.verify/` directory is gone.

## 5. Non-blocking observations

- **Refusal code.** The new refusal string begins "no entry in ...", so `_refusal_code` files it as `NO_CANDIDATE`, the same as the cooling-off refusal. It is not a separate code. This affects reporting only.
- **A ghost order holds its contract for the rest of the session.** A lost order the venue has no record of keeps its contract and side held until the session ends, because `CLEAR_ABSENT_UNSETTLED_ENV` is off. That is conservative: it can refuse entries, and it can never add an order.
- **What the bot did today (the user asked about no trades today).** I read the live store read-only, from `mode=ro` queries on `rejection` and `decision`. I did not verify beyond these rows.
  - **Decisions:** zero rows dated 2026-09-23.
  - **Lost orders:** zero refusals mention "outcome is unknown", so no lost order existed today.
  - **This fix is not in the running process** and could not have caused today's lack of trades.
  - **From 13:31 to 14:44 UTC** the refusals were NO_CANDIDATE:
    - no cluster or thesis cleared the floors;
    - desk conviction was below the 0.40 act threshold;
    - the opening drive stayed inside ±0.30%;
    - the expiry "cheapness" came from one outlier day.
  - **From 14:45 to 18:23 UTC** there were 217 `LEVEL_SHUT` rows reading "L2 forbids opening: critical source down: cboe_delayed (confirmed 2x)".

## 6. Housekeeping

- I deleted the scratch copy of `src` and `tests`, the mutation and replay scripts, the junitxml files and logs, the interpreter wrapper and the scratchpad helpers.
- I deleted the worktree's `.pytest_cache`, `.ruff_cache` and `__pycache__`.
- One stray file of mine (`.claude/worktrees/py`, a copied interpreter binary) was deleted right after I created it.
- The worktree is left detached at `a403b24`. Its only change is this notes file.
