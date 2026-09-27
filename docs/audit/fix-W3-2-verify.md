# Fix W3-2 — independent verification

- **Target:** `9482fe1`, a detached checkout in worktree `wf_3503bdc2-f65-9`.
- **Base:** `adf4f1c`.
- **Claims to fix:** `survivors[1]` of `docs/audit/BLIND-RUN-BCD-W3.json`. That is `compute-price` #1: `implied_vol` solved a NaN input to 500% volatility.
- **Diff (`adf4f1c..9482fe1`):**
  - `src/tbot/compute/greeks.py`, +13 lines. This is one guard at the top of `implied_vol`, plus its docstring and comment:
    `if not all(math.isfinite(x) for x in (price, s, k, t, r)): return None`
  - `tests/test_a_nan_input_was_solved_to_five_hundred_percent_volatility.py`, +176 lines. This file is new.
  - Commit `9482fe1` is test-only. It trims 11 decorative matrix items that an earlier revision had.

**Where this note lives.** The orchestrator asked for this note at the shared-checkout path `docs/audit/fix-W3-2-verify.md`. This agent is isolated to its worktree, and the write there was refused. So the note is at the same relative path inside the worktree.

## Verdict

**SAFE TO MERGE.**

| check | result |
|---|---|
| `ruff check src tests scripts` | `All checks passed!` |
| Full suite (junitxml) | tests=4671, failures=0, errors=0, skipped=9 (266 s) |
| New test items | 32 |
| Mutation-proven | **32 of 32** |
| Decorative | **0** |
| Live-ledger replay | `rebuild_portfolio` **ok**, `build()` **ok** |
| New `raise` | **none** |
| Blocking items open | 0 |

## 1. Lint and full suite

- **Lint:** `ruff check src tests scripts` printed `All checks passed!`.
- **Suite:** I ran `pytest -q -p no:randomly -p no:cacheprovider --junitxml=...` over the whole tree.
  - The junit root reported `tests=4671 failures=0 errors=0 skipped=9`.
  - I also counted the `<testcase>` elements: 4671, of which 0 had a `<failure>` or `<error>` child.
  - 32 of those testcases belong to the new file.
- **Import check:** pytest's `pythonpath = ["src", "."]` resolves to the worktree. A probe test printed `.../worktrees/wf_3503bdc2-f65-9/src/tbot/compute/greeks.py`.
  - Plain `python` from the venv imports the **main checkout's** `src` instead, which is not the code under review. Every out-of-pytest probe below therefore set `sys.path`/`PYTHONPATH` to the worktree's `src` and asserted where the module came from.

## 2. Mutation proof

**Method:**
1. Rewrite the guard line in `greeks.py` with a script that keeps the original text in memory.
2. Run the new test file with `-rA`.
3. Restore the original in a `finally` block.

`git status` was clean after each run.

### M0: the defect reinstated (`if False:` in place of the guard)

22 items fail:
- all 20 `test_a_nan_input_was_solved_to_five_hundred_percent_volatility[{C,P}-{nan-price,nan-s,nan-k,nan-t,nan-r,inf-t,inf-k,-inf-s,-inf-k,-inf-t}]`
- `test_an_infinite_put_spot_was_solved_to_five_hundred_percent_volatility`
- `test_a_nan_spot_gave_every_nasdaq_row_a_known_five_hundred_percent_volatility`

The consumer test fails for the stated reason. With the worktree's source and the guard disabled, `parse_nasdaq(..., spot=nan)` gave both rows `iv=5.0, iv_known=True, vega_known=True, gamma=nan, delta=nan`. With the guard, it gave `iv=0.0, iv_known=False, vega_known=False, gamma=0.0, delta=0.0`, and the mids were kept (9.70 and 11.10).

The other 10 items pass under M0. They are the requirement-zero direction: finite quotes must still solve. I mutation-tested them separately, against over-strict guards.

### Over-strict mutants (requirement zero)

| mutant guard | which requirement-zero items fail |
|---|---|
| `if True:`, which refuses everything | all 10: `finite_quote[{C,P}-{t0.1-r0.04,t0.1-r0,t0.1-r-0.005,t0-r0.04}]` and `finite_spot[r0.04,r0]` |
| `x > 0` over all five | `finite_quote[{C,P}-{t0.1-r0,t0.1-r-0.005,t0-r0.04}]`, `finite_spot[r0]` |
| `x >= 0` over all five | `finite_quote[{C,P}-t0.1-r-0.005]` |
| `isfinite and x != 0` | `finite_quote[{C,P}-{t0.1-r0,t0-r0.04}]`, `finite_spot[r0]` |
| `isfinite and x > 0`, with t omitted | `finite_quote[{C,P}-{t0.1-r0,t0.1-r-0.005}]`, `finite_spot[r0]`, and the six t items in the defect direction |

**Every one of the 10 requirement-zero items fails under at least one plausible wrong guard.**

### Under-strict mutants (the guard missing one field)

- The guard without `t` fails the 6 `{nan,inf,-inf}-t` items.
- The guard without `price` fails the 2 `nan-price` items.

### Tally

- 32 of 32 items fail under at least one mutant, and all pass on the real code.
- **Decorative: 0.**

The author's claim that 11 matrix items were decorative is consistent with this. With the guard removed, every remaining defect-direction item fails, so none of them is pinned only by the older refusals.

## 3. Call path from `tbot.app:main`

The only live path to the fixed code is this chain:

1. `main` (app.py:5071)
2. `build()` (app.py:3978)
3. `app.run` (app.py:5331)
4. the cycle calls `get_chain` (app.py:4711)
5. `chain_router.fetch(now)` (app.py:4713)
6. the router's `("nasdaq_chain", _nasdaq)` entry (app.py:4522 and 4623)
7. `NasdaqChainClient.fetch` (nasdaq_chain.py:1026)
8. `parse_nasdaq` (nasdaq_chain.py:1065)
9. `_build` (nasdaq_chain.py:603)
10. `implied_vol` (nasdaq_chain.py:643)

**Other callers:**
- `repricer.build_surface` calls `implied_vol` only when `recompute=True`. That keyword has no caller in `src/` or `scripts/`, only in tests. The live callers are marketview.py:867 and gex.py:505, 891 and 1036, and all use the default `False`.
- `scripts/measure_struck_at_drift.py` is offline.

Both in-tree callers already treat `None` as a refusal. `_build` sets `iv_known`/`vega_known` to False and the greeks to 0.0 placeholders. `build_surface` does `or 0.0`, then skips the point on `iv <= 0`.

**Gate.** The Nasdaq source is gated off unless `TBOT_ALLOW_NASDAQ` is set (`nasdaq_enabled` at app.py:4049). A read-only `curl /api/health` shows `nasdaq_chain` with status `unknown` and "no content has been read from this source yet". So the fixed path is wired but dormant in the live bot today. This matches the triage note's reachability assessment.

**Upstream and downstream:**
- **Writer:** `NasdaqChainClient.fetch`, on the chain-router cycle, when the source is armed.
- **Reader:** `OptionQuote.iv`/`iv_known`/`gamma`, which `usable_for_gex` reads for the GEX profile and flip level shown on the dashboard.
- **Restart:** `implied_vol` is pure and stores nothing. Snapshots written after the fix carry `iv_known=False`, never 5.0.
- **Venue:** not per-venue. This is chain data.

**Raise audit:**
- The guard only returns `None`. It adds no raise.
- Inputs that previously raised `ValueError` out of `d1_d2` (`k=+inf`, `s=-inf`, `k=-inf`) now return `None`.
- A `None` argument raised `TypeError` before the fix and still does. I checked this empirically against `adf4f1c`'s `greeks.py` for all five fields.
- **No boot or replay path calls `implied_vol`.** `storage/option_book.py` mentions it only in a comment, and `rebuild_portfolio` does not reach it.

## 4. Live-ledger replay

1. **Copy.** I copied `~/.trading-bot/tbot.sqlite3` **once** into `<worktree>/replay_copy/`, via `sqlite3.connect("file:...?mode=ro", uri=True).backup(...)`. The copy was 130,854,912 bytes.
2. **Import check.** `tbot.__file__` was asserted to be under the worktree's `src/`.
3. **`rebuild_portfolio(db.connect(copy), 1000.0)`:**
   - It returned, with cash **957.7500342**.
   - **Result: ok.**
4. **`build({"TBOT_DATA_DIR": <copy dir>, "TBOT_DRY_RUN": "true"})`:**
   - It **returned an `Application`**.
   - It logged `replayed 46 fills from the ledger: cash $957.75, 0 open`.
   - Engine cash was 957.7500342.
   - **Result: ok.**
   - Two ERROR lines were logged, and both are the designed boot guards for a Webull ledger opened without venue credentials:
     - "replay skipped 3 cross-venue fill(s)"
     - "DESK HALTED AT BOOT"
   - They are unrelated to this diff, which touches only `implied_vol`.
   - $957.75 matches the figure prior verifiers recorded today.
5. **Cleanup.** `replay_copy/` was deleted, including the `mirror_queue.db` and `trials.json` that `build()` created there.

## 5. Scope notes (non-blocking)

- **Not changed:** the finding's guard snippet also proposed a finiteness check in `d1_d2`, and noted that `nasdaq_chain._num` accepts the tokens `'NaN'`/`'inf'`. The fix changes neither. I traced the effect on the reported consequence:
  - A NaN bid or ask makes `two_sided` False, so `mid` is None and nothing is solved.
  - An infinite ask gives `mid=inf`, and `implied_vol` returns None.
  - A NaN spot is now refused by the guard, so `iv` stays 0.0. The `iv > 0` branch that calls `bs_delta`/`bs_gamma` (and so `d1_d2`) is then never entered.
  - The reported route to an invented gamma is therefore closed at the solver.
  - `d1_d2` remains comparison-guarded for any other future caller that passes a NaN spot with a positive sigma. That was not part of the survivor's traced consequence.
- **Randomisation:** `-p no:randomly` was passed as instructed. Order independence was not measured beyond the fixed-order full run.

## 6. Cleanup

- Deleted: the ledger copy, `.ruff_cache`, every `__pycache__` in the worktree, and all scratchpad probes, junit XML and old-greeks copies.
- The worktree is detached at `9482fe1`, with no tracked edits.
- At the end, `git status --porcelain --ignored` showed only this note.
