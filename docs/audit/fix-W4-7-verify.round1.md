# Fix group W4-7: independent verification

- **Commit verified:** `40685d0`, detached, in worktree `wf_cd197cf6-52c-48`. It is two commits on top of `1940b0b`: `03d6dd7` and `40685d0`.
- **Claims to fix:** survivors 19, 31, 32 and 33 in `docs/audit/BLIND-RUN-BCD-W4.json`.
- **Files changed:**
  - `src/tbot/config.py`
  - `tests/test_env_values_that_mean_nothing.py` (new)
  - `tests/test_prod_profile.py`
  - `tests/test_float_and_reserve.py`
  - `tests/test_the_simulator_filled_against_sizes_and_charged_costs_it_never_saw.py`
- **Method:** I ran the code and did not read the author's report.
- **Where this file is.** The harness blocked writes to the shared checkout from this isolated worktree. This note is therefore written at the same relative path inside the worktree. Copy it to the main checkout's `docs/audit/` if it is wanted there.

## Verdict

**NOT SAFE TO MERGE: 1 blocking finding is open (B1 below).**

Everything I was asked to run passed:

| check | result |
|---|---|
| `ruff check src tests scripts` | All checks passed |
| Full suite (counted from `--junitxml`) | **4,320 tests, 0 failures, 0 errors, 9 skipped** (1,064 s) |
| Tests added or changed | 17 test functions. **17 fail when their defect is put back; 0 are decorative** |
| Call path from `tbot.app:main` | traced (section 3) |
| Boot replay on a one-time copy of the live ledger | **ok**: `rebuild_portfolio` ok and `build()` ok, cash $957.75, which matches the live `/api/account` |
| Effective configuration on this host, before vs after | **identical** on both the paper and prod profiles; no new ERROR lines |

The one thing that fails is the fix's own central invariant, when checked on the keys it left out. It is a regression that this change introduces (B1).

## 1. Lint and suite

- **Lint:** `ruff check src tests scripts` printed "All checks passed!".
- **Suite command:** `pytest -q -p no:randomly -p no:cacheprovider --junitxml=vtmp/w47-full.xml`.
- **Suite result:** testsuite `tests=4320 failures=0 errors=0 skipped=9`. I counted the `<testcase>` elements directly and there are 4,320.
- **One restart.** My first run shared a junit path in the shared scratchpad with another agent's run (worktree `-49`). I stopped my own run (TaskStop on my own task) and started again with a path unique to this worktree. The numbers above come from that second run.
- **Import check.** pytest imports `tbot` from the worktree `src` because of `pythonpath = ["src", "."]` in pyproject. Standalone probes had to insert that path explicitly: `PYTHONPATH` cannot carry this repo's path, because the path contains `https:`.

## 2. Mutation proof

**Sandbox.** I copied `src/`, `tests/` and `pyproject.toml` to `vtmp/mut`. For each mutation I made one edit, ran all four touched test files, recorded which tests failed, and restored the file. A throwaway file reproduced the **old** brake guard (the pre-fix body that reads `LIVE`), so I could show it was decorative.

**Baseline.** 130 tests, 0 failed. After all mutations were restored: 130, 0 failed.

| mutation (defect reinstated) | named tests that failed |
|---|---|
| M0: `config.py` reverted wholesale to `1940b0b` | 11 test functions (34 cases): account type, both nan-commission tests, negative setting, sign typo on a limit (24 params), zero cycle, expiry cutoff, minus infinity, nan/inf, both prod clamp tests |
| M1: zero allowed for `cycle_seconds` | `test_a_zero_cycle_seconds_loaded_as_a_spin_loop` |
| M2: a negative limit is replaced by the default (the first version of this fix) | `test_a_sign_typo_on_a_limit_loosened_it_to_the_paper_default` (24/24 params), `test_a_sign_typo_on_a_drive_limit...`, `test_a_negative_setting_loaded_silently`, `test_minus_infinity...`, `test_nan_or_inf...`, `test_the_prod_clamp_..._through_the_environment` |
| M3: `-inf` kept as-is | `test_minus_infinity_on_a_limit_was_kept_and_turned_into_nan`, `test_nan_or_inf_loaded_as_a_number` |
| M4: NaN allowed through | `test_nan_or_inf_loaded_as_a_number`, `test_a_nan_commission_reached_the_fee_schedule_and_raised_at_fill_time`, `test_a_nan_commission_in_config_never_becomes_a_fee` |
| M5: a generic negative allowed through | `test_a_negative_setting_loaded_silently`, `test_a_zero_cycle_seconds...` |
| M6: account type not checked | `test_a_misspelt_account_type_read_as_margin` |
| M7: HH:MM not checked | `test_an_unparseable_expiry_cutoff_loaded_and_waited_for_r11` |
| M8: the refusal raises instead of logging | `test_a_refused_value_raised_at_boot`, plus 11 others |
| M9: zero refused on every key (over-refusal) | `test_a_meaning_check_refused_what_the_host_is_allowed_to_say`, `test_every_shipped_default_would_pass_its_own_meaning_check`, plus one existing test |
| M10: prod clamp reverted to `asked > ceiling` | `test_the_prod_clamp_let_nan_and_a_sign_typo_switch_the_brakes_off`, `test_the_prod_clamp_..._through_the_environment` |
| M11: prod clamp without the NaN arm | `test_the_prod_clamp_let_nan_and_a_sign_typo_switch_the_brakes_off` |
| M12: prod clamp treats zero as loose on every key | `test_the_prod_brake_clamp_refused_a_legitimately_tighter_brake`, plus 2 others |
| M13: prod kill ceiling 0.30 -> 0.20 | `test_the_brake_ordering_guard_overrode_the_shipped_values_it_claimed_to_check`, plus 2 existing tests |
| M14: paper `consecutive_loss_days` 0 | `test_the_brake_ordering_guard_...` **only** |
| M15: paper streak fraction 0.60 (above the kill switch) | `test_the_brake_ordering_guard_...` **only** |
| M16: drive limits removed from `_CEILINGS` | `test_a_sign_typo_on_a_drive_limit_loosened_it_to_the_paper_default` |

**The old brake guard.** It passed under M13, M14 and M15, which confirms survivor 32's claim that it was decorative. The new guard fails under all three.

**Result.** Every one of the 17 added or changed test functions failed under at least one reinstated defect. That is 17 genuine and 0 decorative.

**Requirement zero, both directions.**
- `test_a_meaning_check_refused_what_the_host_is_allowed_to_say` and `test_every_shipped_default...` fail under over-refusal (M9).
- `test_the_prod_brake_clamp_refused_a_legitimately_tighter_brake` fails under M12.
- `test_a_sign_typo_on_a_limit...` asserts that the clean candidate is **allowed** before it asserts that the typo refuses it.

## 3. Call path, and whether upstream and downstream are in sync

**Boot path:**

1. `tbot.app:main` (app.py:4779)
2. `app = build()` (app.py:4923)
3. `config = load_config(env)` (app.py:3735)
4. For each set `ENV_OVERRIDES` key: `_refuse_meaningless(env_name, key, _coerce(...))` (config.py:1275), then `enforce_profile(cfg, source)`
5. Later `apply_overlay(config, settings.load(config), env=env)` (app.py:3769), which ends in `enforce_profile(merged, env)` (config_sync.py:143/160). So the prod NaN/<=0 brake clamp also covers settings rows.

**Other callers of `load_config`.** I traced all of them, and none can newly raise:
- `fees.commission_per_contract` (fees.py:230)
- `ExitRules` default factories (exits.py:332/356)
- `config_sync` (290)
- `registry` (191, which passes bool keys only; those are unchanged)
- `losing_streak`, `drawdown`, `watchlist`, `trades`
- research and CLI modules

**Neither function raises.** `_refuse_meaningless` contains no `raise`. `enforce_profile` is wrapped in `try/except`. The `ConfigError` for a value that will not parse at all is unchanged. `test_a_refused_value_raised_at_boot` is mutation-proven (M8).

**Upstream and downstream:**
- **Writer:** the operator's environment (the launchd plist `EnvironmentVariables` and `.env`). It is read at process start by `build` and not on any cycle.
- **Readers:** risk rules R1, R2, R3, R5, R7, R9, R11, R15 and R16; `Engine._kill_switch`; `drawdown.float_state`; the opening drive; `fees`.
- **Visibility:** the refusal is visible **only** as an ERROR line in the bot's log. No dashboard endpoint serves it.
- **Restart:** nothing is persisted, and it is recomputed from the environment on every boot. `settings.seed(config)` seeds the cleaned value, never the refused one.
- **Venue:** configuration is per host. The profile is decided by real-money credentials in the environment, not by the venue that is asking.

**Live host, before vs after.** I built the host's effective environment from the plist plus `.env`. Only key names were printed, never values. Then I ran `load_config` from `1940b0b` and from `40685d0`, under paper and under `TBOT_PROFILE=prod`. There were **0 differing keys** and **0 new ERROR lines**. Merging changes nothing about how this host is configured today.

## 4. Boot replay on a copy of the live ledger

1. **Copy.** I copied the ledger once from a `mode=ro` URI source, using `sqlite3.backup`, into `vtmp/ledger/tbot.sqlite3` (122,863,616 bytes).
2. **Isolation:**
   - `TBOT_*` and venue/API environment variables were stripped.
   - Non-unix sockets and `getaddrinfo` were blocked in-process.
   - `app.load_dotenv` and `postgres.load_dotenv` were replaced with no-ops.
   - `_WEBULL_ARMED_AT_START` was False.
   - The script asserted that `tbot` was imported from the worktree `src` and that `_refuse_meaningless` was present.
3. **`rebuild_portfolio(connect(copy), 1000.0)`: ok.** Cash 957.75.
4. **`build({TBOT_DATA_DIR: copy dir, TBOT_DRY_RUN: "true"})`: ok.** It returned an `Application`. The log shows "replayed 46 fills from the ledger: cash $957.75, 0 open".
   - It also logged the known refusal of 3 cross-venue simulator fills.
   - It logged the designed "DESK HALTED AT BOOT" guard for an unarmed Webull ledger.
5. **Cross-check.** A read-only `curl 127.0.0.1:8787/api/account` returned cash 957.7500341999998. That matches the replay.
6. **Cleanup.** The copy directory was removed and confirmed gone in the script's `finally` block.

## 5. Open findings

### B1 (blocking, introduced by this change): a negative on a limit outside `_CEILINGS` is now replaced by a looser default

**The claim.** The `_CEILINGS` docstring says: *"Keys outside this set take the default on a negative, because there a negative is the LOOSE reading."* Commit `40685d0` exists to stop "a refusal that loosened". On these keys the claim is false.

**Measured.** I ran `load_config({var: raw})` at `1940b0b` and at `40685d0`:

| variable | before | after |
|---|---|---|
| `TBOT_MAX_DTE=-7` | -7 | 45 |
| `TBOT_SINGLE_LEG_DELTA_MAX=-0.3` | -0.3 | 0.65 |
| `TBOT_LLM_SPEND_CEILING_USD=-1` | -1.0 | 5.0 |
| `TBOT_LLM_DAILY_CALL_CAP=-1` | -1 | 45 |
| `TBOT_DATABENTO_BUDGET_USD=-10` | -10.0 | 100.0 |
| `TBOT_OPTION_BOOK_MAX_DTE=-1` | -1 | 60 |

**Each reader, traced.** In every case the negative refused everything before this change:
- **`max_dte`:** app.py:4359 `0 <= days <= max_dte` admits no contract. Now it admits up to 45 DTE, and prod does not clamp `max_dte`.
- **`llm_spend_ceiling_usd`:** router.py:243 `spend_today >= ceiling` skips every paid model. Now it allows $5 of paid spend.
- **`databento_budget_usd`:** databento.py `already + reserved > budget` refuses every request. Now it allows $100 of real data spend.

**How it happens.** This needs an operator sign typo. It is logged at ERROR, but the typo now fails open where it used to fail closed. That is the exact pattern the fix names as its own defect ("a refusal that loosened ... off one ERROR line"), and here it lands on real-money spend ceilings and on a prod trade filter.

**Repair.** Add each ceiling-like key to `_CEILINGS`, with its reader traced as the others were. Add the parametrised both-directions test. Correct the docstring.

### Non-blocking notes

- **Survivor 33 was documented, not built.** A config.py comment records that a prod floor of 0.75 would stop the opening drive (prior 0.55). No code and no test changed for it, which is correct for a comment-only resolution. I have not verified the 0.55 claim beyond reading the constant's name in the comment.
- **The recorded contradiction about the kill switch dividing by post-loss equity.** It was not run. I checked only the arithmetic: 240 / 760 = 0.316, which is ≥ 0.30, and float equity of 760 is above the 700 halt level. The claim holds arithmetically.
- **Settings rows** do not pass through `_refuse_meaningless`. Only the prod clamp covers them. This is out of scope for this group.

## Cleanup

- I deleted `vtmp/`, which held the sandbox, the replay script, the junit files and the ledger copy (already deleted).
- I deleted my scratchpad probes (`base_config.py`, `live_env_diff.py`, `neg_probe.py` and their bytecode).
- The only file left in the worktree is this note, and the worktree is detached at `40685d0`.
