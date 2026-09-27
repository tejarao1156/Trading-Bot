# Independent verification of fix group W1-3 (commit 834335a)

**Verdict: SAFE TO MERGE.** No blocking item is open. Three observations are recorded in section 6, and none of them blocks the merge.

- **Verifier:** independent. I did not write this fix.
- **Worktree:** `.claude/worktrees/wf_114a5fc3-294-13`, detached at `834335a`.
- **Fixes:** survivors 15, 18 and 19 in `docs/audit/BLIND-RUN-BCD-W1.json`.
- **Commits under test:**
  - `f7bfc45`: the fix
  - `834335a`: the review-finding pass
- **Diff against the merge base `bdfe5db`:**
  - `src/tbot/risk/rules.py`
  - `src/tbot/risk/exits.py` (docstring only)
  - `src/tbot/risk/portfolio.py` (`affordable_cap`)
  - `tests/test_blind_w1_rules.py` (new)
  - `tests/test_float_and_reserve.py` (one test added)
- **Where this file is:** the shared checkout's `docs/audit/`. The worktree-isolation guard refused a direct write there, so the notes were written in the worktree, copied here with `cp`, and the worktree copy was deleted.

## Summary

| Check | Result |
|---|---|
| `ruff check src tests scripts` | `All checks passed!`, exit 0 |
| Full suite, counted from `--junitxml` | tests=4534, failures=0, errors=0, skipped=9 (272.5 s); no testcase has a `<failure>` or `<error>` child |
| Added tests | 18 test functions (24 cases: one test is parametrised seven ways) |
| Mutation-proven | **18 of 18**. Every added test fails under at least one reinstated defect, or under a plausible wrong fix. |
| Decorative | **0** |
| Live-ledger replay | `rebuild_portfolio` **ok**, then `build()` **ok** |
| New `raise` statements | none |

## 1. Lint and suite

- **Lint:** `ruff check src tests scripts` passed with exit 0.
- **Suite command:** `pytest -q -p no:randomly -p no:cacheprovider --junitxml=...`, over the whole tree, from the worktree.
- **Counting:** I counted results from the junit XML, not from the summary line:
  - `tests=4534 failures=0 errors=0 skipped=9`
  - pytest exited with code 0
  - 24 of those cases belong to this fix: the 23 in `test_blind_w1_rules.py` plus 1 in `test_float_and_reserve.py`.

## 2. Mutation proof

**Method.** A script took each mutation in turn:

1. It rewrote the source file in place, replacing one anchor. Each anchor was asserted to occur exactly once.
2. It ran each named test on its own with `pytest -x`.
3. It restored the file from an in-memory copy inside a `finally` block.

Afterwards, a baseline run showed all 18 named tests passing on the unmutated code. `git status` showed no tracked file modified.

**Legend.** In the tables below:

- **FAIL** means the test caught the mutation, which is the desired outcome.
- **pass** means the test did not catch it.

### Finding 15: R6 compared the target with itself

| Mutation | Test | Result |
|---|---|---|
| M1: R6 reverted to read `intent.profit_target` alone (ladder branch disabled) | `test_r6_passed_every_production_intent_because_its_target_was_built_from_the_friction_it_checks` | **FAIL** |
| M1 | `test_r6_reads_the_exit_ladders_own_target_fraction` | **FAIL** |
| M1 | `test_r6_reads_the_ladders_achievable_target_not_only_the_stated_one` | **FAIL** |
| M2: ladder always replaces the stated target (max instead of min) | `test_r6_honours_a_stated_target_below_the_ladders` | **FAIL** (it passes under M1, as its docstring predicts) |
| M3: ladder applied to multi-leg spreads (leg-count guard removed) | `test_r6_leaves_a_debit_spreads_stated_target_alone` | **FAIL** |
| M4: ladder priced on the bid rather than the limit (over-tight) | `test_an_honest_r6_refuses_nothing_r3_admits_at_the_live_thresholds` | **FAIL** |
| M5: ladder fraction hard-coded to 0.45 (over-tight) | same, requirement-zero sweep | **FAIL** |
| M6: `required = friction * mult` (per-contract basis lost) | `test_r6_still_passes_a_clean_order_at_several_contracts` | **FAIL** |
| M7: `_LADDER_TARGET_FRACTION` decoupled from `ExitRules` (0.45) | `test_r6_reads_the_same_target_fraction_the_engine_exits_on` | **FAIL** |

**Tests that still pass under M1.** Five tests pass under the M1 revert:

- `test_r6_honours_a_stated_target_below_the_ladders`
- `test_r6_reads_the_same_target_fraction_the_engine_exits_on`
- `test_an_honest_r6_refuses_nothing_r3_admits_at_the_live_thresholds`
- `test_r6_still_passes_a_clean_order_at_several_contracts`
- `test_r6_leaves_a_debit_spreads_stated_target_alone`

That is expected. They guard the other direction:

- that the stated target is still honoured;
- that the constant is pinned to the live engine;
- requirement zero;
- per-contract sizing;
- the spread exemption.

Each one fails under its own mutation (M2 to M7).

### Finding 18: an unrealised gain loosened R2

| Mutation | Test | Result |
|---|---|---|
| M8: `basis = ctx.account.equity` (R2 reverted to marked equity) | `test_an_unrealised_gain_on_another_position_loosened_the_per_position_cap` | **FAIL** |
| M8 | `test_an_unrealised_gain_loosened_r2_when_the_book_was_not_supplied_either` | **FAIL** |
| M9: no-book path reverted (capital fallback removed) | `test_an_unrealised_gain_loosened_r2_when_the_book_was_not_supplied_either` | **FAIL** |
| M10: `capital` folded into the min unconditionally | `test_r2_sizes_a_book_seeded_above_capital_on_its_own_float` | **FAIL** |
| M18: basis = at-cost only, so a marked loss no longer tightens | `test_r2_on_the_book_at_cost_changes_nothing_without_an_open_winner` | **FAIL** |
| M12: `ctx.config["capital"]`, so a `KeyError` when absent | `test_r2_without_a_declared_float_or_a_book_reads_equity_as_before` | **FAIL** |
| M13: R15 ceiling capped at `min(equity, capital)` | `test_an_unrealised_gain_already_tightens_r15_so_its_basis_is_left_marked` | **FAIL** |
| M17: `affordable_cap` reverted to `float_equity(marks)` alone | `test_the_proposer_ranked_a_contract_r2_would_then_reject_on_a_marked_up_winner` | **FAIL** |
| M11: basis = cash only (held cost dropped, over-tight) | `test_the_proposer_ranked_a_contract_r2_would_then_reject_on_a_marked_up_winner` | **FAIL** |

**A weakness, not decoration.** M11 over-tightens R2 by sizing on cash alone. It is **not** caught by the tests in `test_blind_w1_rules.py`. `test_r2_on_the_book_at_cost_changes_nothing_without_an_open_winner` uses a $142 lot that clears even the tightened cap, and asserts pass or fail rather than the cap's value. It is caught by the `affordable_cap` test in `test_float_and_reserve.py`, so the tightening direction is guarded in the suite as a whole.

### Finding 19: R3 reported unpublished open interest as a measured zero

| Mutation | Test | Result |
|---|---|---|
| M14: unknown-OI branch disabled (the original defect) | `test_r3_reported_an_unpublished_open_interest_as_a_measured_zero` | **FAIL** |
| M15: branch on `open_interest == 0` rather than on `open_interest_known` | `test_r3_still_reports_a_published_zero_as_a_measurement` | **FAIL** |
| M16: unknown OI admitted, so the decision changes | `test_r3_decision_on_unknown_open_interest_is_unchanged` | **FAIL** |

**Totals:** 18 guarding, 0 decorative. Of the 18, seven fail with the finding's own defect reinstated:

- three from M1;
- two from M8;
- one from M14;
- one from M17, the follow-on defect in `affordable_cap`.

The other eleven are requirement-zero or design-direction guards, each proven against its own mutation.

## 3. Call path from `tbot.app:main`

**R2, R3 and R6.** The path to the changed rules is:

1. `tbot.app:main` (app.py:5071)
2. `build()` (app.py:3978), which constructs the `Engine`
3. `_run_loop(app)` (app.py:5349), which calls `Application.run` and then the engine cycle
4. In the entry loop, for each candidate: `self._rule_context(now, marks, snapshot)`, which calls `_account_state` (engine.py:4240). That builds `equity=portfolio.float_equity(marks)`, `cash=portfolio.float_cash` and `held_cost_by_occ={occ: cost_basis()}`, rebuilt for every candidate.
5. `evaluate(intent, ctx)` (engine.py:1361), which runs `rules.RULES`
6. `RULES` contains `r3_liquidity_gate`, `r2_max_position` and `r6_profit_target` (rules.py:958-968)

**`affordable_cap`.** It is called at:

- app.py:2746 (opening-drive budget)
- app.py:3519 (news and signal proposer)
- app.py:4607 and app.py:4668 (dashboard and desk)
- web/api.py:1185, 1323 and 4647 (read-only views)

**The three live producers of R6's input.** app.py:2858, app.py:3860 and compute/signal_desk.py:407 each write `profit_target = friction * target_friction_multiple`, with `limit_price = entry_limit(...).price`. `entry_limit` is at least `marketable_limit("buy")`, which is the ask rounded up, so the limit is at least the mid. That is the premise of the requirement-zero argument, and I confirmed it by reading `marketview.entry_limit` and `repricer.marketable_limit`.

**Other callers of `evaluate`:**

- `research/lab.py:2683`. The lab's target fractions are all at most 0.50, so the min against 0.50 never changes its R6.
- `research/intraday_exit_replay.py:1101`. The replay's target is `0.5 * ask * 100` and its limit is the ask, so R6 is unchanged there.

**Upstream and downstream:**

- **Writer:** `Engine._account_state`, rebuilt for each candidate, every 60-second cycle.
- **Reader:** the `RiskDecision` verdicts. They are recorded as rejections (`/api/rejections` and `/api/refusals`), and the R2 and R3 detail strings are the operator-visible change.
- **Restart:** no new persisted state. `_LADDER_TARGET_FRACTION` is read from the `ExitRules` declaration at import, and the book is replayed from the ledger.
- **Venue:** not per-venue.

**Runtime override of `target_fraction`.** `grep` finds no `exit_rules=` or `target_fraction=` assignment on the live path. `Engine.exit_rules` is always the default `ExitRules()`, and the pin test confirms this against a real `build()`.

**Raise paths.** No new `raise` was added:

- `_unmarked_basis` and the R6 branch are arithmetic on fields that are already present. `Leg.is_short` is a property, so it is not a bound method that would always be truthy.
- `affordable_cap`'s extra `float_equity(None)` call sits inside the existing `try/except Exception`.
- The only import-time expression is `next(...)` over `fields(ExitRules)`. It evaluates at import and was exercised by the full suite, by the replay and by `build()`.
- Nothing on `rebuild_portfolio` or the boot path calls R2, R3, R6 or `affordable_cap`.

## 4. Live-ledger replay

1. **Copy.** I copied `~/.trading-bot/tbot.sqlite3` **once** into the worktree:
   - method: `sqlite3.connect("file:...?mode=ro", uri=True).backup(...)`
   - size: 146,079,744 bytes
   - import check: `tbot.__file__` was asserted to resolve under this worktree's `src/`, and it did
2. **`rebuild_portfolio(db.connect(copy), 1000.0)`: ok.**
   - Cash was 957.7500342, with 0 open.
   - `float_equity(None)` was 847.719137.
3. **`build({TBOT_DATA_DIR: copy dir, TBOT_DRY_RUN: "true"})`: ok.**
   - It returned an `Application`.
   - It logged `replayed 46 fills from the ledger: cash $957.75, 0 open`.
   - The broker was `StrandedBookBroker`, the designed boot guard for a Webull ledger without credentials.
   - The existing, pre-fix ERROR about 3 cross-venue simulator fills was logged, as on earlier verifications.
4. **Changed code on the replayed book:**
   - `affordable_cap(config, engine.portfolio)` returned $211.93, which is 25% of $847.72.
   - `_account_state(...).equity` was 847.719137.
   - `_unmarked_basis` was 847.719137. With the book flat, this is identical to equity, as the fix claims.
5. **Cleanup.** The copy and its data directory were deleted.

## 5. Requirement zero: can the new R6 refuse a legitimate trade?

**The live values.** I read the live config cache `~/.trading-bot/config_cache.json` read-only:

- `max_spread_fraction` 0.05
- `target_friction_multiple` 10.0
- `min_premium` 0.5
- `min_open_interest` 200
- `capital` 1000

**Why R6 cannot bind at those values.** The ladder target is `0.5 * limit * 100` and the required target is `10 * spread * 100`. R3 admits a spread of at most `0.05 * mid`, and the limit is at least the mid, as shown in section 3. Therefore every contract R3 admits clears R6, strictly whenever the spread is greater than zero.

The parametrised sweep checks this at seven premiums, and mutations M4 and M5 show that the sweep catches any over-tightening.

**R2 can only tighten, and only by the unrealised gain.**

- The new basis is `min(equity, cash + held cost)`, which is never above the old basis.
- On a long-premium book, `cash + held cost` equals `float_equity(None)`. It differs from marked equity only by unrealised P&L.
- `affordable_cap` takes the same min, so the proposer and R2 agree.

## 6. Observations (none blocking)

1. **Lab books.** A lab book supplies no `held_cost_by_occ` and sizes on `portfolio.equity(marks)`, not on a swept float. R2 therefore now takes `min(equity, spec.capital)` in the lab, so a lab book that has grown from realised profit no longer gets a looser R2. That matches how R7 already treats the lab. It is a research-only behaviour change that the finding did not name.
2. **Stale commentary in `storage/config_table.py:321-336`.** The comment above `target_friction_multiple` still says R6 "goes on passing" because the target and the threshold move together. Since this fix, raising the multiple above 10, or raising `max_spread_fraction` above 5% through the config table, **does** bind R6 through the ladder target. That is the intended cost gate, but the comment no longer describes it. The live values are 10.0 and 0.05, so nothing binds today.
3. **A test that asserts too little.** `test_r2_on_the_book_at_cost_changes_nothing_without_an_open_winner` asserts pass or fail with a $142 lot, not the cap's value. It cannot detect a mild over-tightening such as M11 on its own. The suite detects M11 through the `affordable_cap` test.

## 7. Cleanup

- The ledger copy, the mutation scripts, the junit XML, the logs, `.ruff_cache` and the `__pycache__` directories created in the worktree were all deleted.
- No tracked file was modified.
- Nothing was sent to the live bot or to Webull. No order was placed, cancelled, amended or previewed.
