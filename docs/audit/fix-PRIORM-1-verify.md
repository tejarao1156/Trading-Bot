# Independent verification of fix PRIORM-1 (commit 75b5e77)

- **Target:** BLIND-RUN-BCD-PRIORM `survivors[0]` (P03, PREMORTEM 2026-09-23 #3, MONEY). The issue: every exit limit is priced off the roughly 15-minute-old `cboe_delayed` bid. When that bid sits above the live market, the order rests, is cancelled, and is offered again at the same price the next cycle.
- **Worktree:** `.claude/worktrees/wf_9435adfc-7c1-5`, detached at `75b5e77`.
- **Method:** I ran the code rather than reading the author's report.
- **Where these notes are:** the harness does not let this isolated agent write to the shared checkout's `docs/audit/`. The notes are therefore at the same relative path inside the worktree.

## Verdict: SAFE TO MERGE

| check | result |
|---|---|
| `ruff check src tests scripts` | All checks passed (rc 0) |
| Full suite, counted from the junitxml | **4517 tests, 0 failures, 0 errors, 9 skipped** (266.7 s). The 7 new tests are included. |
| Mutation proof of the new tests | **7 of 7 guard, 0 decorative**. I ran 11 mutants and each one was caught. |
| Call path from `tbot.app:main` to the fixed code | traced; the fixed code is reached every cycle (see section 3) |
| Boot replay on a one-time copy of the live ledger | **ok**. `rebuild_portfolio` ok and `build()` ok. |
| Blocking issues open | 0 |

## 1. Diff under test

The commit touches 3 files: `src/tbot/risk/exits.py`, `src/tbot/engine.py`, and one new test file (`tests/test_an_exit_priced_off_a_stale_bid_rested_above_the_market.py`).

**`src/tbot/risk/exits.py`**
- `exit_limit` gains `unfilled: int = 0`.
- The old limit is kept as `base`. If `unfilled` is a positive int that is not a bool, the limit becomes `max(MIN_TICK, round_to_tick(base * (1 - min(n*0.05, 0.50)), "down"))`.
- It adds two exported constants, `EXIT_CONCESSION_PER_UNFILLED` = 0.05 and `EXIT_CONCESSION_CAP` = 0.50.

**`src/tbot/engine.py`**
- `_run_exits` passes `unfilled=self._unfilled_exit_cycles.get(pos.occ_symbol, 0)`.
- No other line changed.
- `_unfilled_exit_cycles` already existed. `_count_the_non_fill` writes it, and it is reset in three places:
  - on any fill;
  - on a HOLD decision (engine.py:2254);
  - when the position leaves the book (engine.py:2136).

**`research/lab.py`** is unchanged. It still calls `exit_limit(quote, decision.urgency)`, so the lab gets no concession.

**No new raise.** The new branch is arithmetic on a finite `base`: the non-finite bid path returns `MIN_TICK` before it, and `round_to_tick` is given finite input.

## 2. Mutation proof

**Setup**
- I ran each mutation on a scratch copy of `src` and `tests`.
- I confirmed that `tbot` was imported from the copy (`tbot.__file__` printed the copy's path).
- The script applied each mutation, ran the new test file with junitxml, read which tests failed, and restored the file.
- After all mutations were restored, the baseline matched exactly (7/7 pass).

**Results**

| mutant | tests that FAILED |
|---|---|
| M1: engine passes no count (the defect as it was before) | re_offered_at_the_same_stale_bid, concession_ends_when_the_rules_stop_wanting_out |
| M2: `exit_limit` ignores the count | lowers_the_limit_once_per_unfilled_cycle, re_offered..., concession_ends..., capped_and_never_below_the_minimum_tick |
| M3: first offer discounted (`+1` shift and `< 0` guard) | lowers..., re_offered..., concession_ends..., first_exit_is_still_offered_at_the_book_bid |
| M4: no cap | capped_and_never_below_the_minimum_tick |
| M5: no tick floor | capped_and_never_below_the_minimum_tick |
| M6: counter survives a HOLD (pop removed at the HOLD branch) | concession_ends_when_the_rules_stop_wanting_out |
| M7: simulator books a sell at its limit | a_lower_exit_limit_books_no_worse_a_price_in_the_simulator |
| M8: lab passes a count | strategy_lab_prices_its_exits_without_a_concession |
| M9: concession rounded to nearest | lowers_the_limit_once_per_unfilled_cycle |
| M10: step one ahead, keeping the n=0 guard | lowers_the_limit_once_per_unfilled_cycle |
| M11: non-fill counter never incremented (writer severed) | re_offered..., concession_ends... |

Every one of the 7 tests fails under at least one realistic defect: **7 guarding, 0 decorative**.

**Note on the lab test.** `test_the_strategy_lab_prices_its_exits_without_a_concession` checks the lab's source text with `inspect.getsource`. It does guard (M8 fails it). It is brittle, though: a harmless reformat of that call in `lab.py` would fail it. That makes it a false alarm risk, not a safety risk.

## 3. Call path from `tbot.app:main`

1. `tbot.app.main` (app.py:5071) calls `app = build()` (app.py:5215).
2. The supervised `run()` (app.py:5325) calls `Application.run` (app.py:1287).
3. `Application.run` calls `self.run_once()` (app.py:998).
4. `run_once` calls `self.engine.tick(at)` (app.py:1101).
5. `Engine.tick` (engine.py:860) checks `level.may_close`, then calls `self._run_exits(now, marks, snapshot, started)` (engine.py:1158) inside a try/except that records the error. A cycle never raises.
6. `_run_exits` builds `OrderIntent(limit_price=exit_limit(..., unfilled=self._unfilled_exit_cycles.get(occ, 0)))` (engine.py:2275).
7. The order is sent with `broker.submit`, then `_cancel_remainder`, then `_count_the_non_fill` (engine.py:2406). That last call is the writer the next cycle reads from.

**Upstream and downstream**
- **Writer:** `_count_the_non_fill`, which runs once per exit submit in the 60 s exit stage.
- **Reader:** the next cycle's `exit_limit`.
- **Where it is visible:**
  - `limit_price` in `order_events`;
  - `EXIT NOT FILLING` in `exit_findings()`, which feeds `result.errors` and the rejection table.
- **Across a restart:** the count is held in memory only, and it was empty after `build()` in the replay (`_unfilled_exit_cycles == {}`). The first exit after a restart is priced at the book, and the concession builds up again.
- **Which venue:** the count is keyed by OCC, for the single broker this process is wired to. A mismatched venue is refused by `_venue_refusal` before submit, so it never increments the count.

**Boot and replay paths.** `rebuild_portfolio`, `build()` and replay never call `exit_limit`. `grep` finds only two callers: `engine._run_exits` and `lab._run_exits`.

## 4. Boot replay on a copy of the live ledger

1. **Copy.** I copied `~/.trading-bot/tbot.sqlite3` once, with the source opened as `file:...?mode=ro` and copied via `sqlite3.backup`. The copy went into the worktree (`vtmp/ledger/`) and was 130,617,344 bytes.
2. **Isolation.**
   - Non-unix sockets, `getaddrinfo` and `create_connection` were blocked.
   - `TBOT_*`, `WEBULL_*`, `ALPACA_*`, `OPENROUTER_*`, `SUPABASE_*`, `DATABASE_*` and `PG*` variables were stripped.
   - `load_dotenv` was replaced with a no-op in both `tbot.app` and `tbot.storage.postgres`.
   - The harness asserted that `_WEBULL_ARMED_AT_START` was False and that `tbot` was imported from the worktree's `src`.
3. **`rebuild_portfolio(connect(copy), 1000.0)`: ok.** Cash 957.7500341999998, 14 positions, 0 open.
4. **`build({TBOT_DATA_DIR: copy dir, TBOT_DRY_RUN: "true"})`: ok.**
   - It logged "replayed 46 fills from the ledger: cash $957.75, 0 open".
   - The broker was `StrandedBookBroker` and it logged "DESK HALTED AT BOOT". That is the designed behaviour when the venue is not armed.
   - It also logged "replay skipped 3 cross-venue fill(s)". That message comes from existing code and is not related to this diff.
   - The engine has `_unfilled_exit_cycles = {}`.
5. **Cross-check.** A read-only `curl http://127.0.0.1:8787/api/account` returned cash 957.7500341999998 and realised_pnl -40.00, which matches the replay.
6. **Cleanup.** The copy was removed in a `finally` block (`copy removed True`).

## 5. Checking the evidence the commit cites (read-only, `mode=ro`)

**The 2026-09-22 run.** Webull exit events in `order_events` for 2026-09-22 show THETA exits:
- 17:30:09Z to 17:51:14Z: **22 consecutive `cancelled`** events, with limits 1.03, 1.04, 1.04, 1.14, 1.08, 1.07, 1.07, 1.11, 1.08, 1.09, 1.09, 1.00, 1.02, 0.99, 0.99, 0.98, 0.98, 0.99, 0.99, 0.97, 0.97, 0.95.
- 17:52:14Z: `filled` at limit 0.93.

This matches the commit message and the premortem. These payloads carry the limit, not the fill price, so I did not check the commit's claim that 16 of 22 fills came above their limit.

**Webull rejections.** `order_events` holds 0 Webull `rejected` events (Webull has 64 cancelled and 44 filled), so the ledger contains no price-collar or deviation rejections.

## 6. Non-blocking observations (residual risk, not defects in the diff)

- **The concession lowers a price floor that used to exist.** The only thing that can cost money here is a transient lowball live bid. Before this change the exit rested at the book bid. Now, after n consecutive non-fills, it can sell at the live bid down to 50% below the book. That is the stated design and it is bounded by the cap. `EXIT NOT FILLING` still fires at 3.
- **Every non-fill counts, not only a price refusal.** `_count_the_non_fill` counts any exit that came back with no fills. That includes a REJECTED order and the "already held" path. A non-price rejection therefore also deepens the concession. For a marketable sell this changes whether it executes, not the price.
- **Possible Webull price-deviation check, not verified.** If Webull refuses sell limits far below the market, a large count left over from a recovered market could keep an exit rejected at the cap.
  - The count does reset on a HOLD, on a fill and when the position leaves the book, but not when the market recovers while the rules still want out.
  - No such rejection exists in the ledger. The adapter has no such handling.
  - I did not verify this, because doing so would mean placing orders, which is forbidden.
- **The lab source-text test is brittle** (see section 2).
- **The fill prices the concession would have achieved are not verified.** The commit says so itself: the live bid at those minutes was never recorded.

## 7. Housekeeping

- I deleted the scratch copy of `src` and `tests`, the mutation, replay and counting scripts, the junitxml and log files, the worktree's `.ruff_cache` and every `__pycache__`.
- Before these notes were written, `git status --porcelain --ignored` in the worktree printed nothing. This notes file is the worktree's only change.
- The worktree is left detached at `75b5e77`.
- The live ledger was only ever opened with `mode=ro`. Nothing was placed, cancelled, amended or previewed at Webull. The launchd service was not touched.
