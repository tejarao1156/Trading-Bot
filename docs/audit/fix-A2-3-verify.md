# Fix A2-3: independent verification (round on e8d68b8)

- Verifier: an independent agent that did not write the fix, working in its own worktree (`wf_05e2be87-44e-2`)
- Commit verified: `e8d68b8d3add56e52a614f9786350a0f1ac5cf79`, checked out detached. It is a merge of `a256b06` onto `bdfe5db`.
- Claims to fix: survivors 34, 36 and 39 in `docs/audit/BLIND-RUN-A-2026-09-22.json`, all in unit `risk-exits`
- Date: 2026-09-23

**Where this file is.** The worktree isolation guard refused a write to the shared-checkout path `docs/audit/fix-A2-3-verify.md`. That path already holds an earlier verification from 09:18, which I did not overwrite. These notes are in this worktree at the same relative path.

## Verdict: SAFE TO MERGE

| check | result |
|---|---|
| `ruff check src tests scripts` | `All checks passed!` |
| Full suite (junitxml, `-p no:randomly`) | 4603 tests, 0 failures, 0 errors, 9 skipped (900.8 s) |
| New tests | 4 files, 19 test functions, 93 test cases, none skipped |
| Mutation-proven | 19 of 19 functions fail under at least one reinstated defect or harmful mutation |
| Decorative | 0 |
| Live ledger replay (`rebuild_portfolio`, then `build()`) | ok |
| New code that raises on boot or replay paths | none |
| Merge onto current `base_tsla` (`43472bd`) | `git merge-tree --write-tree` is clean |

**Caveat.** The suite and the replay ran on `e8d68b8`, whose merge base is `bdfe5db`. `base_tsla` has since moved to `43472bd`. The textual merge is clean, but I did not run the suite on the merged tree. The merger's pre-merge regression run covers that.

## What changed (source)

- `src/tbot/config.py`
  - `_coerce`: a NaN float falls back to the default, logged at ERROR. The exception is keys in `NAN_REFUSED_DOWNSTREAM` (only `commission_per_contract`), which keep NaN so that `fees._cost` refuses it. That refusal already existed at base, from survivor 31 (`c3bfecd`, an ancestor of `bdfe5db`).
  - New `ENV_RANGES` / `_in_range`: `drawdown_halt_fraction` must lie in [0, 1]. Outside that range it falls back to the default at ERROR and never raises.
  - `enforce_profile`: the check is now `not asked <= ceiling`, so a NaN is clamped on prod.
- `src/tbot/risk/drawdown.py`
  - New `_halt_fraction` reader: any value outside [0, 1], or one that cannot be parsed, falls back to the default. On a prod config the fallback is `min(default, prod ceiling)`. It logs at ERROR and never raises.
  - `arm`: compares `round(realised_float_equity, 2) >= resume_below`. This fixes survivor 34.
  - `main`: when `resume_below is None` after a clear, it prints a WARNING instead of promising the desk is open. The exit code stays 0. This fixes survivor 39.
  - New module-level import of `DEFAULTS, PROD, PROD_CEILINGS` from `tbot.config`. `config` imports nothing from `tbot`, so this cannot create an import cycle.

## 1. Lint and suite

- `ruff check src tests scripts` printed `All checks passed!`.
- `pytest -q -p no:randomly -p no:cacheprovider --junitxml=...`. Numbers come from the junit XML: `tests=4603 failures=0 errors=0 skipped=9`, with 4603 `<testcase>` elements and none failed.

## 2. Mutation testing

Each defect was reinstated with a single exact string replacement, the named test was run, and the original file was restored. The four new files were green after every restore (21 passed).

| mutation (defect reinstated) | test | result |
|---|---|---|
| M1 `arm` compares unrounded equity (survivor 34) | `test_a_clear_rearmed_on_the_half_cent_it_was_rounded_to` | FAILS |
| M1 | `test_a_clear_on_a_book_with_fractional_fees_held_through_the_engine` | FAILS |
| M1b `arm` over-lenient (+2 cents) | `test_the_acknowledgement_still_arms_on_a_book_that_really_fell` | FAILS |
| M2 CLI always promises an open desk (survivor 39) | `test_a_clear_with_no_armed_state_told_the_operator_the_desk_was_open` | FAILS |
| M2 | `test_a_clear_of_a_hand_edited_record_with_no_state_said_the_same` | FAILS |
| M2b CLI always warns | `test_an_ordinary_clear_still_says_the_desk_may_open` | FAILS |
| M3 `_coerce` NaN passthrough (survivor 36) | `test_a_nan_in_any_float_setting_reached_the_bot_as_a_number` | FAILS |
| M3 | `test_a_nan_in_another_float_key_still_falls_back` | FAILS |
| M3 | `test_a_nan_or_negative_halt_fraction_switched_the_drawdown_halt_off` | passes (see note a) |
| M4 env range check removed (survivor 36) | `test_a_nan_or_negative_halt_fraction_switched_the_drawdown_halt_off` | FAILS |
| M4 | `test_a_nan_or_negative_halt_fraction_walked_under_the_prod_ceiling` | FAILS |
| M4b range made exclusive (over-strict) | `test_every_legitimate_halt_fraction_is_left_exactly_as_the_operator_set_it` | FAILS |
| M4b | `test_prod_still_takes_a_tighter_value_and_the_off_switch` | FAILS |
| M5 clamp reverted to `asked > ceiling` | `test_a_nan_ceiling_key_slipped_under_the_prod_clamp` | FAILS |
| M6 reader reverted to plain `float(...)` | `test_float_state_read_an_invalid_fraction_as_no_halt` | FAILS |
| M6b reader loses the prod fallback | `test_float_state_read_an_invalid_fraction_as_no_halt` | FAILS |
| M6c reader refuses zero (over-strict) | `test_every_legitimate_halt_fraction_is_left_exactly_as_the_operator_set_it` | FAILS |
| M7 NaN commission falls back to 0.0 (free trading) | `test_a_nan_commission_fell_back_to_free_trading` | FAILS |
| M7 | `test_a_nan_commission_is_refused_where_it_is_priced` | FAILS |
| M8 `NAN_REFUSED_DOWNSTREAM` emptied | `test_every_zero_cost_default_is_refused_rather_than_assumed` | FAILS |
| M8 | `test_a_nan_commission_fell_back_to_free_trading` | FAILS |
| M9 a zero fraction halts at the full float (undrawn desk shut) | `test_a_whole_book_does_not_halt_under_any_valid_fraction` | FAILS |
| M10 commission refusal branch fires for every value | `test_a_real_commission_is_still_charged_exactly` | FAILS |
| M10b commission zeroed for every value | `test_a_real_commission_is_still_charged_exactly` | FAILS |

Notes:

- **(a) Layered defence, not decoration.** With only M3 applied, the `nan` inputs to the halt-fraction test still fall back, because `_in_range` also refuses NaN (`low <= nan` is False). The same test fails under M4. Likewise, the `[nan]` case of `walked_under_the_prod_ceiling` passes when only the range check is removed, but the function fails on `[-inf]`.
- **`test_a_whole_book_does_not_halt_under_any_valid_fraction`** passes under M6, M6c and M9b (fallback 0.0), because none of those shuts an undrawn desk. It is a requirement-zero guard. It fails under M9, the mutation that actually shuts a whole $500 float, so it genuinely guards that property.
- **Whole-file reversion.** Both source files were reverted to `bdfe5db` with the new tests in place:
  - The two drawdown-clear files fail on exactly 211.2678, 211.2650001, 211.29999999999998, the engine path, and both no-armed-state CLI paths.
  - The two config files fail to collect, because `NAN_REFUSED_DOWNSTREAM` does not exist at base. Their per-mutation results above are the evidence for those two files.

Count: 19 test functions, 19 mutation-proven, 0 decorative.

## 3. Call path from `tbot.app:main`

- `pyproject [project.scripts] tbot = "tbot.app:main"`
- `app.main` → `build()` (app.py:5216) → `load_config(env)` (app.py:3989) → `_coerce(..., key)` → `_in_range` → `enforce_profile` (config.py:1169-1177). This runs on every boot.
- `build` → `DrawdownHalt(data_dir / DRAWDOWN_FILE)` (app.py:4918) → Engine. Each cycle runs `Engine.tick` (engine.py:860) → `_drawdown_gate` (engine.py:963, 3540) → `float_state` → `_halt_fraction` (drawdown.py:197). When the book is breached, `DrawdownHalt.arm` runs the rounded comparison.
- Reader visible to the operator: `/api/drawdown` → `float_state(pf, state.config, marks)` (web/api.py:3448).
- `app.main --clear-halt` (app.py:5107) → `drawdown.main(["--clear"])` → the new WARNING branch. `python -m tbot.risk.drawdown --clear` reaches the same branch.
- Commission: `fees.commission_per_contract()` → `load_config()["commission_per_contract"]` → `set_commission_per_contract` → `_cost`, which raises on NaN. That raise is unchanged from base, where `_coerce` already returned NaN.

## 4. Boot and replay safety (the near-miss check)

- No new `raise` anywhere in the diff:
  - `_in_range` and `_coerce` fall back or pass through.
  - `_halt_fraction` catches `TypeError`/`ValueError` and falls back.
  - `arm`'s `round()` has the same NaN/None behaviour as the old comparison.
  - The CLI change is print-only, and the exit code is unchanged.
- `rebuild_portfolio` does not touch fee pricing: there is no `schedule_for` or commission reference in `storage/trades.py` or `risk/portfolio.py`.
- Live ledger replay. The copy was taken once with sqlite `backup` from a `mode=ro` source, into `<worktree>/a23tmp/`. Network was blocked, the `TBOT_*` and credential environment was stripped, and dotenv was stubbed.
  - **Run 1, default config** (the host's `.env` sets none of the touched keys):
    - `rebuild_portfolio` OK: 49 fills, cash 957.750034, 14 positions.
    - `build()` OK: `drawdown_halt_fraction 0.8`, commission 0.0, profile paper.
    - `float_state` matches the live `GET /api/drawdown` exactly: float 1000, reserve 110.03, equity 957.75, realised float equity 847.72, level 200.0, not breached.
    - No ERROR lines from the new code. RESULT ok.
  - **Run 2, adversarial config** (`TBOT_DRAWDOWN_HALT_FRACTION=-0.5`, `TBOT_COMMISSION_PER_CONTRACT=nan`):
    - `rebuild_portfolio` OK and `build()` OK.
    - The fraction fell back to 0.8, with the ERROR naming the variable. The commission stayed NaN, with the ERROR saying fees will be refused.
    - No traceback. RESULT ok.
  - Both copies were deleted, and the run confirmed the removal.

## 5. Upstream and downstream

- **Writer.** The operator's environment (`.env` or launchd), read by `load_config` once per process start inside `build`. The settings-table overlay is bounded separately by `config_table.BOUNDS` (0.05–0.95) and is unchanged.
- **Reader.** `Engine._drawdown_gate` on every cycle, and `/api/drawdown`, which the dashboard shows. The CLI reads the halt file.
- **Across a restart.** Config is recomputed from the environment. The halt file persists. A `resume_below` written before this fix is read correctly, because the rounding is applied on the read side in `arm`.
- **Venue.** The drawdown halt is per data directory, not per venue. The commission is host-level, as it was at base.

## 6. Non-blocking observations

- `_halt_fraction` logs at ERROR on every `float_state` call when the config holds an invalid fraction. `load_config` now prevents that, so it can only happen with a hand-built config dict.
- Rounding in `arm` gives the acknowledged book up to half a cent of leniency before it re-arms. That is negligible, and the "really fell" test bounds it at one cent.

## Cleanup

- The worktree source was restored with `git checkout HEAD --`.
- The ledger copies were removed.
- Scratch files, caches and the junit XML were deleted before return.
- The only remaining worktree change is this notes file.
