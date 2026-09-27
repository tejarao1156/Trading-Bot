# W4-3 independent verification — bc753ce

Verifier: independent, did not author the fix. Checked out `bc753ce` detached in worktree
`.claude/worktrees/wf_cd197cf6-52c-45`. Claimed target: `survivors[2]` of
`docs/audit/BLIND-RUN-BCD-W4.json` (unit storage-config-mirror, OPERATIONAL): RELATIONS
judged on the rows before an env pin or prod's ceiling moved one half of an accepted pair,
leaving an empty opening-drive window with no log line.

Location note: the requested path in the shared checkout
(`<repo>/docs/audit/fix-W4-3-verify.md`) was refused by the worktree-isolation guard, so
these notes are in this worktree at the same relative path. Nothing else in the worktree
was changed.

## Verdict

| check | result |
|---|---|
| `ruff check src tests scripts` | **All checks passed** |
| Full suite (`--junitxml`, `-p no:randomly`) | **4284 tests, 0 failures, 0 errors, 9 skipped** (exit 0, 407.8 s) |
| Tests added | 7, all in `tests/test_relations_were_checked_before_the_environment_and_the_profile_had_their_say.py` |
| Mutation-proven | **7 of 7** (0 decorative) |
| Call path `tbot.app:main` to the fix | traced, reached on every boot |
| Boot replay on a one-time copy of the live ledger | **ok** |
| Merge into current `base_tsla` (32fa71d) | `git merge-tree` clean, file-disjoint from what base_tsla gained since the branch point 1940b0b |
| Blocking issues open | 0 |
| **safe_to_merge** | **true** |

## 1. Diff under test

`git diff base_tsla...bc753ce`: two files.
- `src/tbot/storage/config_sync.py`: +47/-1. `apply_overlay` now ends
  `merged = enforce_profile(merged, env); return _keep_orderings(merged, config, offered, env)`.
  `offered` is the set of rows that survived the env-pin drop (or all rows if reconciliation
  itself failed). `_keep_orderings` runs `config_table._check_relations` on
  `{k: merged[k] for k in offered}` against the fully merged config. Any refused key goes
  back to the pre-table `config[key]`, is logged at WARNING with the same complaint text,
  and the profile is re-enforced. Everything is inside `try/except Exception`. On error it
  logs "could not re-check ..." and returns the merged config. It never raises.
- The new test file: 7 tests.

Branch base is 1940b0b. `base_tsla` has since gained W4-1 and W5-2. None of the files they
touched is either of the two files here. `git merge-tree --write-tree base_tsla bc753ce`
returned a tree with no conflicts. `base_tsla`'s `app.py:4023` still calls
`apply_overlay(config, settings.load(config), env=env)` unchanged.

## 2. Suite and lint (measured)

- `ruff check src tests scripts` printed "All checks passed!".
- Full suite, counted from the junit XML rather than the summary line: `tests=4284 failures=0
  errors=0 skipped=9`. The 7 new tests are among them. No test failed or errored.

## 3. Mutation proof (each test run with the defect reinstated)

Done on a throwaway copy of the worktree's `src` plus the test file and conftest. Each
mutant was applied to `config_sync.py`, then the 7 tests were run and the file restored.
Baseline before: 7 pass. After restoring: 7 pass. The copy was then deleted.

| mutant | tests that FAILED |
|---|---|
| M1 defect reinstated: `apply_overlay` returns without the recheck | env-start, env-end, prod-clamp, non-strict-env, never-raises |
| M2 over-eager: every offered key reverted | still-in-order-kept, every-relation-no-rows-refused |
| M3 over-eager: non-strict pairs judged strictly in the recheck | every-relation-no-rows-refused |
| M4 only the drive pair rechecked | non-strict-env |
| M5 guard removed, exception escapes | never-raises |
| M6 guard discards the table on error | never-raises |
| M7 guard silent on error | never-raises |
| M8 refusal not logged | env-start, env-end, prod-clamp |
| M9 refused key popped instead of reverted to standing value | env-start, env-end, prod-clamp, non-strict-env |
| M10 no `enforce_profile` after reverting | none (see note) |
| M11 recheck before `enforce_profile` (prod clamp escapes) | prod-clamp |

Per test:
- `test_an_env_pinned_drive_start_above_a_row_end_was_merged_into_an_empty_window`: killed by M1, M8, M9. **Guards.**
- `test_an_env_pinned_drive_end_below_a_row_start_was_merged_into_an_empty_window`: killed by M1, M8, M9. **Guards.**
- `test_prod_clamping_the_drive_end_below_a_row_start_was_merged_into_an_empty_window`: killed by M1, M8, M9, M11. **Guards.**
- `test_a_non_strict_relation_broken_by_an_env_pin_is_refused_too`: killed by M1, M4, M9. **Guards.**
- `test_a_drive_window_still_in_order_after_the_env_and_profile_is_kept_as_asked` (requirement zero): killed by M2. **Guards.**
- `test_every_relation_holds_in_a_default_merge_with_no_rows_refused` (requirement zero): killed by M2, M3. **Guards.**
- `test_the_recheck_never_raises_on_a_value_it_cannot_compare`: killed by M1, M5, M6, M7. **Guards.**

7 of 7 genuinely guard. 0 are decorative.

Note on M10, which no test killed: the refusal path reverts to values from `config`. In
production that is `load_config(env)` output, which is already profile-enforced, and the
profile is taken from the environment, not from rows. So the second `enforce_profile` is a
no-op on every production input I could construct. I treat M10 as an equivalent mutant,
not a missing test. Non-blocking.

## 4. Call path from `tbot.app:main`

1. `main()` is at app.py:4779 and calls `app = build()` at app.py:4923, after taking the data-dir lock.
2. `build()` (app.py:3724) runs `config = load_config(env)`, then builds `ConfigTable(...)`.
3. At app.py:3769 it runs `config = apply_overlay(config, settings.load(config), env=env)`.
   - `settings.load` (config_table.py:701) runs `validate_overlay`, which is the first RELATIONS judgement.
   - `apply_overlay` (config_sync.py) drops env-pinned rows, merges, runs `enforce_profile`, then calls `_keep_orderings`. This is the new code.
   - `_keep_orderings` calls `_check_relations` (config_table.py:500), which is the second judgement, on effective values.
4. The only other `apply_overlay` in `src/` is the unrelated `tbot.data.quote_overlay.apply_overlay`.
5. The config_sync CLI (`main`, config_sync.py:315) reports drift from `table.load` and does not merge. It is not a trading path.

Upstream and downstream:
- **Writer:** the settings table (Postgres rows, or `config_cache.json` locally). It is read once per process, at boot, inside `build()`.
- **Reader:** `app.config`. The drive window feeds `read_drive`, delta and width feed R4/R5, and the book band feeds `option_book`.
- **Visibility:** refusals appear only as WARNING log lines. This matches how `validate_overlay` refusals were already surfaced. `ConfigTable.complaints` is not read by the dashboard for either.
- **Across a restart:** it is re-judged at every boot. Nothing is persisted by this code, and the cache file is not rewritten by the recheck.
- **Venue:** venue-agnostic. It is configuration and runs before any broker is chosen.

What else can raise now: nothing new. `_keep_orderings` catches `Exception`. `_check_relations`
screens non-numbers with `_is_number`, and the never-raises test forces a `TypeError` through
it. No boot or replay path gained a raise.

## 5. Requirement zero against the live settings

The live `~/.trading-bot/config_cache.json` (66 rows, read only) went through
`load_config → validate_overlay → apply_overlay` on the fixed code under three environments:
- `{}`
- `{TBOT_PROFILE: prod}`
- `{TBOT_ALLOW_WEBULL: 1, TBOT_DRY_RUN: false}`

In every case there were 0 validate complaints and 0 recheck log lines. The result was
**identical, key for key**, to the pre-fix merge (rows minus pins, then `enforce_profile`).

The live plist sets only PATH, TBOT_ALLOW_WEBULL, TBOT_DATA_DIR and TBOT_DRY_RUN. `.env`
sets only TBOT_ALLOW_WEBULL, TBOT_ALLOW_MARKETDATA and TBOT_WEBULL_QUOTES. I read variable
names only. No RELATIONS key is pinned on this host, so the live bot's effective config is
unchanged by this fix.

## 6. Boot replay on a one-time copy of the live ledger

- **Copy:** made once with `sqlite3.backup` from a `mode=ro` URI into `<worktree>/vtmp/ledger/tbot.sqlite3` (122,662,912 bytes), plus a copy of `config_cache.json` so `build()` ran the new recheck on the real rows.
- **Isolation:**
  - `TBOT_*` and venue, DB and LLM environment variables were stripped.
  - Non-unix sockets and DNS were blocked.
  - `app.load_dotenv` was a no-op.
  - `_WEBULL_ARMED_AT_START` was False.
  - `tbot` was asserted to import from the worktree `src`.
- **Standalone `rebuild_portfolio(connect(copy), 1000.0)`: ok**, cash 957.7500341999998.
- **`build({TBOT_DATA_DIR: copy, TBOT_DRY_RUN: true})`: ok.**
  - It logged "66 settings loaded from local cache" and "replayed 46 fills from the ledger: cash $957.75, 0 open".
  - It also logged the already-known refusal of 3 cross-venue simulator fills and the designed "DESK HALTED AT BOOT" guard for an unarmed Webull ledger.
  - The effective relation keys were paper 16/360, 0.08/0.65, 15/30 and 0.02/0.70. These equal the live rows.
  - These rows also equal the built-in defaults, so the build output alone cannot show that nothing was refused. That evidence is §5, where the log was captured directly on the config_sync logger.
- **Cross-check:** read-only `GET 127.0.0.1:8787/api/account` returned cash 957.7500341999998 and realised_pnl -40.00. This matches the replay.
- **Cleanup:** the script deleted `vtmp/` and confirmed it was gone.

## 7. Non-blocking observations

- For a row the recheck later refuses, `apply_overlay` first logs the drift line ("... and
  the table wins"), then the refusal line. The log contradicts itself for that key. This is
  cosmetic. The refusal line comes second and names the rule.
- In the prod-clamp case both halves are refused ("both halves are refused because nothing
  here can tell which of the two was the mistake"), including an end row that the clamp had
  already overridden. The effective value is the same either way (end ≤ 28). Only the log
  names one extra key.
- M10 is an equivalent mutant (see §3).

## 8. Hygiene

- No order was placed, previewed, cancelled or amended. The live bot was not touched, and `.env` and the plists were not edited.
- The ledger was opened only as `mode=ro` and copied once. The copy has been deleted.
- My scratch files have been removed: suite XML and log, runner, replay harness, mutation copy.
- Worktree `__pycache__` and `.ruff_cache` created by these runs were removed.
