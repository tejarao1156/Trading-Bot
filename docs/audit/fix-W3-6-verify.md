# Fix W3-6: independent verification

**Verdict: safe_to_merge = true.** 0 blocking findings.

- **Commit verified:** `2288712` (`Fix W3-6: the below-intrinsic implied-vol test could not fail`), detached. Parent is `bdfe5db` (which chains back to `base_tsla`).
- **Target:** `survivors[9]` in `docs/audit/BLIND-RUN-BCD-W3.json` — array position 9, `unit: compute-price`, `index: 13`, `defect_class: decorative-test`, `severity: COSMETIC`. Location: `tests/test_greeks.py:41-45`, `test_implied_vol_returns_none_below_intrinsic`. The survivor entry: the test's first assertion ended in `is None or True` (cannot fail), and its input (`max(S-K-1,0)*0.5` with S=372.805 < K=375) priced an out-of-the-money call to 0.0, which only reaches the `price <= 0` guard — the below-intrinsic refusal at `greeks.py:328` was never exercised.
- **Change:** test-only. `git diff HEAD~1 HEAD -- tests/test_greeks.py`: 33 insertions, 4 deletions, one file. `git show --stat 2288712`: `tests/test_greeks.py | 37 +++++++++++++++++++++++++++++++++----`, no other file touched. No production code changed, no new `raise` added anywhere in the diff.

| check | result |
|---|---|
| `ruff check src tests scripts` | **All checks passed!** (exit 0) |
| Full suite, `--junitxml` (`-p no:randomly`) | **4,510 tests, 0 failures, 0 errors, 9 skipped** (648.974 s) |
| Author's claim in commit message | 4,510 / 0 / 0 / 9 skipped — **reproduced exactly** |
| New test present and green in junit | Yes — `tests.test_greeks::test_below_intrinsic_assert_ended_in_or_true_and_priced_nothing_below_intrinsic`, no `<failure>`/`<error>` child |
| Added tests that fail with the defect reinstated | **1 of 1** genuinely guards |
| Decorative added tests | **0** |
| Call path from `tbot.app:main` | Traced (section 3) — reached |
| Live-ledger replay: `rebuild_portfolio`, then `build()` | **ok / ok** |
| New `raise` statements | none — diff is test-only |

## 1. Lint and full suite

- `ruff check src tests scripts` → `All checks passed!`, exit 0.
- `.venv/bin/python -m pytest -q -p no:randomly --junitxml=./w36_full.xml` over the whole tree, run as a background task and watched to completion (not read from any prior report):
  - junit root: `errors="0" failures="0" skipped="9" tests="4510" time="648.974"`
  - No `<testcase>` in the junit XML has a `<failure>` or `<error>` child.
  - This matches the author's commit-message claim (4,510 tests, 0 failures, 0 errors, 9 skipped) exactly, independently reproduced.

## 2. Mutation proof (the one test the commit adds)

Only one test changed: `test_implied_vol_returns_none_below_intrinsic` was replaced by `test_below_intrinsic_assert_ended_in_or_true_and_priced_nothing_below_intrinsic`. No other test file was touched in the diff.

**Method:**
1. Backed up `src/tbot/compute/greeks.py`.
2. Edited `implied_vol` (greeks.py:328) to delete the below-intrinsic refusal:
   `if price <= floor or price >= ceiling: return None` → `if price >= ceiling: return None`.
3. Ran only the new test.
4. Restored the file from the git-tracked original; confirmed `git diff --stat` on the file was empty afterward.

**Result — mutant reinstated:**
```
FAILED tests/test_greeks.py::test_below_intrinsic_assert_ended_in_or_true_and_priced_nothing_below_intrinsic
AssertionError: assert 0.00010000000000000002 is None
 +  where 0.00010000000000000002 = implied_vol((0.99 * call_intrinsic), 372.805, 300.0, T, 'C', 0.04, vol_resolution=0.0)
```
The test fails at its very first assertion, exactly as the commit message's own mutation-proof claims (it reports the same defect class of failure, "with the same line deleted, the new test FAILS").

**Result — restored:** ran the same test alone: 1 passed, and `git diff` on `greeks.py` was empty (no accidental residual edit).

**Count: 1 test added, 1 genuinely mutation-proven, 0 decorative.**

I did not independently re-run the commit's other listed mutation targets (`price <= floor` deletion is the one this survivor is about and is the one reinstated above; the commit also references `bs_price(..., lo)`/vega-gate interactions in its docstring update, but the diff shows the docstring text existed already — see below). I consider the single reinstate-and-fail-and-restore cycle above sufficient mutation proof for the one code change this fix's test targets.

**Note on scope:** the extensive docstring in `greeks.py` describing prior refusals (2, 3, 4) and the `vol_resolution=0.0` argument already existed in the checked-out commit before my mutation and is unmodified by this diff (`git show --stat 2288712` shows zero lines changed in `greeks.py`). That correction to `implied_vol` itself was made in an earlier, already-merged fix, not this one. This commit only repairs the regression test that should have been guarding it.

## 3. Call path from `tbot.app:main`

- `main` (`app.py:5071`) → `build()` (`app.py:3978`, called at `app.py:5215`).
- `build()` wires the trading-cycle logic that calls `build_view(...)` at `app.py:2219`.
- `build_view` (`compute/marketview.py`) calls `build_surface(snapshot, asof)` at `marketview.py:867`.
- `repricer.build_surface` (`compute/repricer.py:125`) calls `implied_vol(q.mid, snap.spot, q.strike, t, q.right, ...)` at `repricer.py:177` for each quote in the chain — this is the function the fixed test guards.
- A second, independent producer: `data/nasdaq_chain.py:613` calls `implied_vol(mid, spot, strike, t, right, r)` directly while parsing a chain snapshot.
- Consumers of `implied_vol`'s `None` return: the quote's `iv_known` flag is left `False` and the point is dropped from the vol surface / GEX computation (`gex.py` calls `build_surface` at lines 505, 891, 1036) rather than a fabricated volatility entering gamma/greeks math that feeds `read_gamma_regime` and ultimately entry/exit decisions.

**Reached: yes.** `implied_vol` sits on the hot path from `main` → `build()` → every trading cycle's `build_view` → `build_surface`, and is also called directly by the Nasdaq chain parser. The test change restores real coverage of the below-intrinsic refusal on that path.

**Upstream and downstream (test-only change, so this is inherited from the already-merged code, not new):**
- **Writer:** `implied_vol`'s refusal fires inside `build_surface`/`nasdaq_chain._build`, every cycle a chain is parsed or a surface is rebuilt.
- **Reader:** a `None` becomes `iv_known=False` on the quote; downstream (GEX, greeks, the dashboard's chain view) treats it as unpriced rather than as a fabricated 500%/0% volatility.
- **Restart:** stateless — `implied_vol` is pure arithmetic recomputed from the stored snapshot on every call; nothing about its refusal persists or needs replay handling.
- **Venue:** none — the solver does not depend on which venue supplied the quote.

**Boot and replay implication:** since the diff touches only `tests/test_greeks.py` and adds no `raise`, there is no plausible path by which this change affects `rebuild_portfolio` or `build()` at boot. Section 4 confirms this empirically rather than just by inspection, per the workflow's standing rule to trace every caller of anything that could raise (nothing here does, but the check is done anyway).

## 4. Live-ledger replay

1. **Copy, once.** Opened the live ledger read-only: `sqlite3.connect("file:~/.trading-bot/tbot.sqlite3?mode=ro", uri=True)`, used the sqlite3 `.backup()` API to copy it into a directory *inside this worktree* (`w36_ledger_copy/tbot.sqlite3`, 145,395,712 bytes). Verified `tbot.__file__` resolved under this worktree's `src/` before touching anything, so the replay ran against this checked-out commit's code.
2. **`rebuild_portfolio(conn, 1000.0)`** (`storage/trades.py:662`): returned without raising. Cash **$957.7500341999998**, 14 open positions. **Result: ok.**
   - (First attempt in my own throwaway script failed on a `sqlite3.Row` row-factory omission in *my* script, not in the product code; fixed and re-ran against the same single copy before deleting it.)
3. **`build(env={"TBOT_DATA_DIR": <copy dir>, "TBOT_DRY_RUN": "true"})`** (`app.py:3978`): returned an `Application` without raising. Logged `replayed 46 fills from the ledger: cash $957.75, 0 open`, then correctly refused 3 cross-venue fills the simulator could not absorb into a Webull-held book, and halted the desk at boot via `StrandedBookBroker` (no Webull credentials in this worktree — the designed guard, not a crash). Engine cash matched: **$957.7500341999998**. **Result: ok.**
4. **Cleanup.** `w36_ledger_copy/` and its `tbot.sqlite3` were deleted immediately after step 3. `git status --porcelain --ignored` was empty afterward, and confirmed again after removing my own scratch helper scripts (`w36_replay.py`, `greeks_backup_w36.py`) and `__pycache__`/`.pytest_cache`/`.ruff_cache` directories generated during the run.
5. The live bot (launchd `ai.wybe.tbot`, port 8787) was never touched — no restart, no config edit, no order placed or previewed. The live ledger was opened `mode=ro` only, exactly once, and only through the backup API.

## 5. Conclusion

- Lint clean, full suite green with the exact numbers claimed (4,510/0/0/9 skipped).
- The one test the commit adds genuinely guards the below-intrinsic refusal: reinstating the deleted guard line makes it fail with the same assertion the commit message documents; restoring it passes. No decorative test in this diff.
- The fixed function sits on the live trading-cycle call path (`main` → `build()` → per-cycle `build_view` → `build_surface` → `implied_vol`), plus a second direct caller in the Nasdaq chain parser.
- No production code changed, no new `raise` introduced anywhere the diff touches, and empirically `rebuild_portfolio` + `build()` both complete without raising against a real copy of the live ledger.
- Worktree left clean: `git status --porcelain --ignored` shows nothing outstanding, ledger copy deleted, no stray files.

**safe_to_merge = true.**
