# Fix W5-2: independent verification

- **Commit verified:** `3d6456e7a2ca1143a54a756206f93e83d58baf7f` (detached). Its merge-base with `base_tsla` is `3d91b9e`, the current tip of `base_tsla`.
- **What it claims to fix:** survivors 42 and 60 in `docs/audit/BLIND-RUN-BCD-W5.json`.
- **Who verified it:** an independent verifier. I did not write this fix. I ran the code and did not rely on the author's report.
- **Where this file lives:** the harness refused a write to the shared checkout's `docs/audit/` from this isolated worktree. This file is therefore the worktree copy at the same repo-relative path, `docs/audit/fix-W5-2-verify.md`.

## Verdict

| check | result |
|---|---|
| `ruff check src tests scripts` | All checks passed (exit 0) |
| Full suite, counted from `--junitxml` | **4350 tests, 0 failures, 0 errors, 9 skipped** (369 s) |
| New tests | 7 |
| New tests mutation-proven | **7 of 7** |
| Decorative tests | **0** |
| Boot replay on a one-time copy of the live ledger | **ok** |
| Blocking issues open | **0** |
| **safe_to_merge** | **true** |

## What changed

Four files differ from `base_tsla`:

- **`src/tbot/web/buystate.py`**
  - `buy_state` has one new guard: `if conf >= threshold and not signal.is_actionable`. It returns CLOSE, never BUYING.
  - The CLOSE and NO `why` strings no longer claim that a volatility re-weight could carry a score over the bar.
  - The `VOLATILITY_CEILING` docstring was reworded.
- **`src/tbot/web/static/index.html`**: the CLOSE line of the `buyLegend` legend was reworded.
- **`tests/test_buystate.py`**: one docstring changed. No assertion changed.
- **`tests/test_buystate_engine_agreement.py`**: new file with 7 tests.

## 1. Lint and full suite

- **Lint.** `.venv/bin/python -m ruff check src tests scripts` printed `All checks passed!` and exited 0.
- **Suite.** I ran `.venv/bin/python -m pytest -q -p no:randomly --junitxml=...` over the whole tree.
  - The testsuite element reports tests=4350, failures=0, errors=0, skipped=9.
  - The file holds 4350 `<testcase>` elements. Seven of them are from `test_buystate_engine_agreement`.
  - pytest exited 0.

## 2. Mutation proof

**How the mutants were run.**

- Each mutant ran in an isolated copy of `src/`, `pyproject.toml` and the two buystate test files. That copy imported `tbot` from its own `src`.
- The working tree was never mutated while the full suite ran.
- **Baseline:** all 24 tests in the two files passed.
- **Restore check:** each mutant was restored after its run, and after the last one all 24 tests passed again.

**Results.**

| mutant (defect reinstated) | tests that FAILED |
|---|---|
| M1: remove the `is_actionable` guard (finding 42's defect) | `test_a_hold_lifted_over_the_bar_by_a_volatility_reweight_is_never_painted_buying`, `test_a_hold_that_reads_over_the_bar_only_after_rounding_is_never_painted_buying`, `test_buying_agrees_with_the_proposers_own_gate_on_every_published_signal`, `test_close_never_claims_a_volatility_reweight_could_carry_a_hold_over_the_bar`, `test_the_close_legend_does_not_define_close_as_only_under_the_bar` |
| M2: over-broad guard `if conf >= threshold:`, which withdraws BUYING from actionable signals (the requirement-zero direction) | `test_an_actionable_signal_over_the_bar_still_reads_buying`, `test_buying_agrees_with_the_proposers_own_gate_on_every_published_signal`, and 3 existing tests in `test_buystate.py` |
| M3: guard disabled (condition always False) | the same 5 tests as M1 |
| M4: old CLOSE server string, "within one volatility re-weight" (finding 60's defect) | `test_close_never_claims_a_volatility_reweight_could_carry_a_hold_over_the_bar` |
| M5: old NO server string, "out of reach of a favourable volatility read" | `test_close_never_claims_a_volatility_reweight_could_carry_a_hold_over_the_bar` |
| M6: old CLOSE legend line in `index.html` | `test_the_close_legend_never_claims_a_volatility_reweight_could_carry_a_row_over_the_bar`, `test_the_close_legend_does_not_define_close_as_only_under_the_bar` |
| M7: guard kept, but its explanation drops "never creates" | `test_close_never_claims_a_volatility_reweight_could_carry_a_hold_over_the_bar` |

**Per test.** Each of the 7 new tests fails under at least one mutant that reinstates the mistake it is named after. 7 are genuine, 0 are decorative.

**Requirement zero is tested in both directions.**

- **Withdrawal:** a lifted hold is no longer painted BUYING. M1 and M3 prove this.
- **Grant:** an actionable signal over the bar still reads BUYING with the engine's quantity. M2 proves this.
- **Both at once:** `test_buying_agrees_...` walks every factor from 0.70 to 1.10 across nine scores. It demands `(state == BUYING) == is_actionable` and fails under both M1 and M2.

**The guard cannot refuse a trade.** `BuyState` has exactly one consumer, `web/api.py:1254` (`_week_row`). Nothing on the order path reads it. The change affects dashboard labels only.

## 3. Call path from `tbot.app:main` to the fixed code

**Startup.**

1. `tbot.app:main` (app.py:5071) calls `build()` (app.py:5215).
2. `build()` wires `propose=_make_proposer(config, dashboard, ...)` (app.py:4994).
3. `main` then calls `_serve(app, ...)` (app.py:5253).
4. `_serve` (app.py:5356) runs `uvicorn.run(create_app(app.dashboard))` (app.py:5379) next to the trading loop.

**Writer (runs every trading cycle):** `_make_proposer`, then `propose`.

- `propose` clears the published signals (app.py:3374-3377).
- It applies `apply_volatility(signals, vols, act_threshold=act_threshold)` (app.py:3774).
- It publishes `state.signals = signals` and `state.signals_threshold = act_threshold` (app.py:3790-3792).
- The proposer's own gate is `if not sig.is_actionable: dropped["below threshold"]` (app.py:3816). The fixed code now reads that same predicate.

**Reader (runs on each dashboard request).**

1. `DashboardState.view` (api.py:947) builds a `CycleView` with `signals=tuple(state.signals)` (api.py:485).
2. `/api/potential` (api.py:3981) and `/api/contracts` (api.py:4466) call `_buy_context` (api.py:1297).
3. `_buy_context` takes its threshold from `view.signals_threshold`, which is the same `act_threshold` the engine used.
4. It calls `_week_row` (api.py:1246), which calls `buy_state` in `buystate.py`, where the fix lives.

**Where the reader is visible.**

- The contracts table and the potential box in `index.html`.
- CLOSE is in `CONSIDERED`, so a withdrawn row is still listed.
- The `buyLegend` line beside it now names the case where the engine holds a row that reads over the bar.

**Across a restart.** Published signals live only in memory and start empty. `buy_state` is pure and persists nothing, so there is nothing to replay.

**Which venue is asking.** Threshold and signals are per-process. `buy_state` makes no per-venue decision.

**Raise audit.**

- The new code adds no raise.
- `signal.is_actionable` is a property on `ContractSignal`.
- The only writers of `state.signals` are app.py:3374, which writes an empty list, and app.py:3790, which writes `apply_volatility` output (`ContractSignal`s).
- No boot or replay path imports or calls `buystate`.

## 4. Boot replay on a copy of the live ledger

1. **Copy.** I copied the ledger once from a `mode=ro` source via `sqlite3.backup` into `<worktree>/vtmp/ledger/tbot.sqlite3` (122,601,472 bytes).
2. **Isolation.**
   - Non-unix sockets and DNS were blocked in-process.
   - `TBOT_*` and venue environment variables were stripped.
   - `app.load_dotenv` was replaced with a no-op.
   - `_WEBULL_ARMED_AT_START` was False.
   - The script asserted that `tbot` was imported from the worktree `src`.
3. **Standalone `rebuild_portfolio(conn, 1000.0)`: raised, because of my harness.**
   - The error was `TypeError: tuple indices must be integers or slices, not str` inside `load_fills`.
   - My harness opened the copy with plain `sqlite3.connect`, which lacks the `sqlite3.Row` row factory that `tbot.storage.connect` sets. The fault is in the harness, not the code.
   - The copy had already been deleted, and the one-copy rule stopped me from making a second one. I did not rerun this call.
4. **`build({TBOT_DATA_DIR: copy dir, TBOT_DRY_RUN: true})`: ok.**
   - `build()` opens the copy through `connect`, then runs `_read_ledger_at_boot` and `rebuild_portfolio(conn, capital, fills=boot_fills)` (app.py:4946-4948).
   - It logged "replayed 46 fills from the ledger: cash $957.75, 0 open" and returned an `Application`.
   - It also logged the refusal of 3 cross-venue simulator fills, which was already known.
   - The broker came up in the "DESK HALTED AT BOOT" guard. That is the designed behaviour for an unarmed Webull ledger.
   - **So `rebuild_portfolio` itself ran ok on the copy, through the production boot path.**
5. **Cross-check.** A read-only `curl 127.0.0.1:8787/api/account` returned cash 957.7500341999998 and realised_pnl -40.00. This matches the replay's $957.75.
6. **Cleanup.** The script removed the copy directory and confirmed it was gone. The whole `vtmp/` directory was deleted afterwards.

This fix touches no ledger, storage or boot code, so the replay is unaffected by it, as expected.

## 5. Not verified

- **Live rendering of an over-the-bar CLOSE row.** I did not observe one on the live dashboard: a read-only `curl` to `/api/potential` timed out while the suite was loading the machine. The behaviour is proven by the engine-driven tests above, which go through `apply_volatility` itself, not by a live observation.
- **The page in a browser.** I did not render `index.html`. The legend was checked only by the regex-based tests.

## 6. Housekeeping

- I deleted everything I created: the mutation copy, logs, junitxml, scripts, the ledger copy, `__pycache__`, `.ruff_cache` and `.pytest_cache`.
- The only file left in the worktree is this notes file.
- HEAD is still detached at `3d6456e`.
- Nothing was committed, merged, rebased or pushed.
- The live bot was not touched beyond read-only curl.
