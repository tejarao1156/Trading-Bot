# Fix W4-2: independent verification

**Commit verified:** `ec73ccb`, detached in a worktree. Its parent is `477c051`, and it branches from `1940b0b`.
**Claim:** it fixes survivors 1, 10, 12, 16 and 17 of `docs/audit/BLIND-RUN-BCD-W4.json`, which are audit indices 1, 10, 12, 17 and 18.
**Verifier:** independent. I did not write the fix. I ran every result below myself. I did not rely on the author's report.

## Summary

| check | result |
|---|---|
| `ruff check src tests scripts` | clean: "All checks passed!" |
| Full suite, counted from `--junitxml` (`-p no:randomly`) | **4315 tests, 0 failures, 0 errors, 9 skipped**, 421 s, rc=0 |
| New tests | 18 test functions, which expand to 38 parametrised items. All 38 pass on the fix. |
| Mutation-proven | **18 of 18 functions.** 37 of 38 items fail under at least one mutation. |
| Decorative | **0** |
| Call path traced from `tbot.app:main` | yes (see section 3) |
| Boot replay on a copy of the live ledger: `rebuild_portfolio`, then `build()` | **ok / ok** |
| Cross-check with the live bot (read-only `/api/account`) | cash 957.7500341999998 and realised -40.00000000000004. The replay matches to the cent. |
| Requirement zero, run against the live settings cache (66 rows) | 64 accepted and 2 refused (HOST_ONLY, both equal to their defaults). **The effective merged config is identical** to the pre-fix merge. |
| Blocking findings open | 0 |
| **safe_to_merge** | **true** |

## 1. What the diff changes

The diff runs from `1940b0b` to `ec73ccb` and covers 3 files. Two are source files, `src/tbot/storage/config_table.py` and a docstring in `src/tbot/broker/fees.py`. The third is one new test file, `tests/test_a_settings_row_the_reader_cannot_use_was_accepted.py`.

- **`FORMATS`** adds a per-key predicate for the text settings:
  - `expiry_no_open_after` must be `H:MM` or `HH:MM` and earlier than 16:00.
  - `account_type` must be `cash` or `margin`.
  - `profile` must be `paper` or `prod`.
  - `validate_overlay` applies these after the type check.
- **`HOST_ONLY`** covers `commission_per_contract` and `databento_budget_usd`. `validate_overlay` refuses a row for either key, with a complaint that names the `TBOT_*` variable. The keys are no longer seeded, and `purge_excluded` deletes their rows.
- **Integer settings.** A non-whole float is refused. A whole float such as `3.0` is stored as an `int`.
- **`seed`** skips any key whose loaded value differs from `tbot.config.DEFAULTS`. Before the fix it wrote this host's env or prod-clamped value into the shared table.
  - The commit message of the parent `477c051` still says seed "writes the built-in value". `ec73ccb` replaced that approach, and its docstring explains why. I verified the code at `ec73ccb`, not either commit message.
- **Nothing new raises.** `validate_overlay` still only appends complaints. `_clock` and the `FORMATS` lambdas only run on `str` values, because they sit behind the `isinstance(value, want)` branch plus an explicit `isinstance(value, str)`. `int(value)` runs only after `is_integer()` has returned True, so NaN and infinity never reach it.

## 2. Mutation testing

Method:

- A harness applied each mutation to the source file.
- It ran only the new test file with `--junitxml`, then restored the file from memory.
- `git status --porcelain` was clean afterwards, apart from my scratch directory.
- Imports came from the worktree `src`, through pytest's `pythonpath = ["src", "."]`. The mutations flipping tests prove this.
- Baseline: 38 of 38 pass.

| mutation | what it reinstates or breaks | tests that failed |
|---|---|---|
| M1 | Original defect: format check removed, so `isinstance` alone decides | malformed-cutoff ×8, cutoff-after-close ×3, `..._last_minute`, `uppercase_account_type` |
| M2 | Ceiling at the close removed, so `23:59` is accepted | cutoff-after-close ×3, `..._last_minute` |
| M3 | `account_type` format entry removed | `uppercase_account_type`, `every_text_setting_..._has_a_format` |
| M3b | `expiry_no_open_after` format entry removed | malformed ×8, after-close ×3, `..._last_minute`, `..._has_a_format` |
| M4 | Over-refusal: single-digit hour `9:30` refused | `every_cutoff_..._r11_can_read[9:30]` |
| M4b | Over-refusal: ceiling moved to 15:00, so the built-in `15:00` is refused | `r11_can_read[15:00]`, `[15:59]`, `..._last_minute`, `..._has_a_format`, plus the seed tests |
| M5 | Original defect: HOST_ONLY refusal removed | `commission_row_..._fees_charged_zero` ×2, `host_only_row_..._took_load_config` ×2, `negative_or_nan_commission` |
| M6 | `app.build` reads `config["commission_per_contract"]` after the overlay | `host_only_row_..._took_load_config[commission_per_contract]` |
| M19 | `app.build` reads `config.get("databento_budget_usd")` | `host_only_row_..._took_load_config[databento_budget_usd]` |
| M7 | Seed writes HOST_ONLY keys | `host_only_keys_are_neither_seeded_...`, `seeding_the_built_in_defaults_writes_exactly_them`, plus other seed tests |
| M8 | Purge omits HOST_ONLY | `host_only_keys_are_neither_seeded_nor_left_in_the_table` |
| M9 | `commission_per_contract` added to `NOT_YET_READ`, so the exclusion lists overlap | `the_exclusion_lists_do_not_overlap` |
| M10 | Original defect: seed writes the env-overlaid value | `host_env_override_was_seeded_...`, `prod_ceiling_is_not_seeded_...` |
| M11 | Intermediate `477c051` approach: seed writes the built-in value | `host_env_override_...`, `seeding_the_built_in_value_made_every_boot_...` ×3 |
| M12 | Seed skips every key | `seeding_the_built_in_defaults_writes_exactly_them` |
| M13 | The audit's own mutation: the three floors lowered to 0 | `lowering_a_floor_...` ×3 |
| M14 | Original defect: whole-number check removed | `fractional_position_count_...`, `whole_number_written_with_a_decimal_point_...` |
| M15 | Over-refusal: `3.0` refused | `whole_number_written_with_a_decimal_point_is_still_accepted` |
| M16 | Floor at 09:30, which is the shape of the audit's guard_snippet | `r11_can_read[00:00]` |
| M17 | Leading-zero hour refused | `r11_can_read[09:30]`, `[00:00]`, `..._last_minute` |

**Coverage by function.** Every one of the 18 test functions fails under at least one mutation that reinstates its named defect or its over-refusal twin.

- Each fix is guarded in both directions. The accept-side tests (`r11_can_read`, `whole_number_..._still_accepted`, `seeding_the_built_in_defaults_writes_exactly_them`) fail on over-refusal mutations.
- One item was not killed individually: `r11_can_read[12:00]`, a mid-session sample. Its function is mutation-proven, so I do not count it as decorative.
- `test_the_exclusion_lists_do_not_overlap` is a structural invariant on the new set, not a reinstated defect. M9 kills it.

**Result: 18 mutation-proven, 0 decorative.**

## 3. Call path and upstream/downstream

Path from the entry point:

- `tbot.app:main` (app.py:4779) → `app = build()` (app.py:4923)
  - → `ConfigTable.seed(config)` (app.py:3753). This only runs when the Postgres mirror is enabled and connects. It goes through `ensure` → `purge_excluded`, which deletes the HOST_ONLY, NEVER_SHARED, NOT_YET_READ and dead rows.
  - → `ConfigTable.load(config)` (app.py:3769) → `validate_overlay` → `config_sync.apply_overlay`, which produces the effective `config`.
- The engine context config then reaches the readers:
  - R11 `r11_expiry_discipline` at `risk/rules.py:512`, which parses `expiry_no_open_after`.
  - R1, which compares `account_type == "cash"`.
  - R15 `max_concurrent_positions`.
- `broker/fees.commission_per_contract()` and `data/databento_cli` read `load_config()` directly and never see the table. That is why they are HOST_ONLY.
- `config_sync.main`, the pre-deploy check, reads `table.load(config)`, so refused HOST_ONLY rows produce no drift.

The four questions:

- **Writer.** The rows are written by the operator or by `seed` at boot. Seed is `ON CONFLICT DO NOTHING`, so it is idempotent, and it now skips keys this host overrides.
- **Reader.** `validate_overlay` runs once per boot, inside `build`. Refusals are logged at WARNING. `ConfigTable.complaints` still has no reader beyond the log. That predates this change.
- **Restart.**
  - HOST_ONLY rows in Postgres are purged at the first boot with a mirror connection.
  - The local cache is rewritten from Postgres only when Postgres is reachable.
  - On the cache path the 2 HOST_ONLY rows are refused with 2 WARNING lines per boot. I observed exactly this in the replay. The effective values stay unchanged, because both rows equal their defaults.
- **Venue.** The settings are venue-agnostic, and no per-venue consumer is involved.

**Every caller of anything that could raise.** Nothing new raises. `validate_overlay` has three callers, and none of them is a replay path:

- `ConfigTable.load`, used by `build` and by `config_sync.main`.
- The tests.

`rebuild_portfolio` does not touch settings.

## 4. Replay on a copy of the live ledger

- **Copy.** `sqlite3.connect("file:~/.trading-bot/tbot.sqlite3?mode=ro", uri=True).backup(...)` into `<worktree>/.vtmp/replay/`. I also copied the live `config_cache.json` into that directory, so `build()` would run the new `validate_overlay` over the live rows on the local-cache path.
- **Disclosure: the ledger was copied twice.** My first run raised a `TypeError` in my own print statement: I called `open_positions()` on what is a property. That error was not in the code under test. The script's `finally` deleted that copy. The second run is the one reported here. The live file was opened `mode=ro` both times.
- **Isolation.**
  - Non-unix socket connects and DNS were blocked.
  - `load_dotenv` was a no-op.
  - `TBOT_*`, `WEBULL_*`, `DATABASE_*`, `PG*` and `HOOD_*` were removed from the environment.
  - `_WEBULL_ARMED_AT_START` was asserted False.
  - `tbot` was asserted to import from the worktree `src`.
- **`load_fills`:** 49 fills.
- **`rebuild_portfolio(conn, 1000.0)`:** cash 957.7500341999998, realised -40.00000000000004, 0 open. **ok.**
- **`build({TBOT_DATA_DIR, TBOT_SQLITE_PATH: copy, TBOT_DRY_RUN: "true"})`:** it returned an `Application`. **ok.**
  - Log: "64 settings loaded from local cache, 2 refused".
  - The 2 refusals were `commission_per_contract` and `databento_budget_usd`, each naming its `TBOT_*` variable.
  - Log: "replayed 46 fills from the ledger: cash $957.75, 0 open".
  - Effective values: `expiry_no_open_after` = `15:00`, `account_type` = `margin`, commission = 0.0, `max_concurrent_positions` = 5.
  - The known 3 cross-venue simulator fills were refused. This predates the change.
  - DESK HALTED AT BOOT came from `StrandedBookBroker`. That is the designed guard for an unarmed process on a Webull ledger.
- **Cross-check.** The first two read-only curls to `:8787` got no answer (HTTP 000). The third got 200. `/api/account` returned cash 957.7500341999998 and realised_pnl -40.00000000000004. **The replay matches to the cent.**
- **Cleanup.** The copy directory was deleted, and `copy removed: True` was printed for both runs.

## 5. Requirement zero, run against the live settings

I read `~/.trading-bot/config_cache.json` read-only: 66 rows. I ran them through both versions of `validate_overlay`, the `1940b0b` original loaded from `git show` and the fix, and merged each result with `apply_overlay`:

- Old: 66 accepted, 0 refused.
- New: 64 accepted, 2 refused. The refused rows are `commission_per_contract` = 0.0 (default 0.0) and `databento_budget_usd` = 100.0 (default 100.0).
- **Merged configs are identical: no differences.**
- The live text rows are `account_type` = `margin`, `expiry_no_open_after` = `15:00` and `profile` = `paper`. All three are accepted.
- No live integer setting holds a float.

## 6. Non-blocking observations

- **Base.** The commit sits on `1940b0b`, not on the current `base_tsla` tip (`32fa71d`). I verified the commit as given. The merge onto the tip needs its own full regression, as the merge-one-at-a-time rule requires.
- **Environment path not covered.** A malformed `TBOT_EXPIRY_NO_OPEN_AFTER` in the environment still reaches R11's parse unvalidated. `evaluate` is still outside a try. This predates the change and is out of this group's scope, which covers settings-table rows only. I note it for the board.
- **Seed skipping.** A key that a single-host deployment overrides is never seeded while the override stands. That is the author's documented intent, and the tests pin it in both directions.
- **Stale commit message.** The message of `477c051` describes an approach that `ec73ccb` replaced. The code and docstrings at HEAD are consistent with each other.
- **Where this file is.** The worktree isolation refused a write to the main checkout's `docs/audit/`. This notes file therefore sits in the verifier worktree at `.claude/worktrees/wf_cd197cf6-52c-46/docs/audit/fix-W4-2-verify.md`, as an untracked file.

## 7. What I left behind

- **Worktree.** I deleted the ledger copies, the settings-cache copy, the harness scripts, the logs and junitxml, and every `__pycache__` and `.ruff_cache` I created. HEAD is still detached at `ec73ccb`, with no source edits. This notes file is the only file left.
- **Git and the venue.** Nothing was committed, merged, rebased or pushed. No order was placed, cancelled, amended or previewed. The live bot was not touched beyond read-only GETs.
