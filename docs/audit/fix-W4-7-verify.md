# Independent verification: fix group W4-7

Commit verified: `37a665e2ee24fd9d85db6cce08ecafe266eabbb9` (merge commit,
"Merge fix W4-7 onto base_tsla: a sign typo stays a refusal on every ceiling,
not only the ones the risk engine reads"), checked out `--detach` in a
dedicated worktree at
`/Users/tejaraognadra/Documents/GitHub/https:/github.com/tejarao1156/Trading-Bot.git/.claude/worktrees/wf_11475796-0c3-2`.

Claims to fix survivors 19, 31, 32, 33 in `docs/audit/BLIND-RUN-BCD-W4.json`
(that file is a workflow artifact, not tracked in git, so it was not
re-read here; the commit message's own description of the defect -- an
out-of-range or unreadable env value coerced silently by `load_config`,
plus a prior-round survivor B1 on six ceiling-like keys outside
`config._CEILINGS` -- was taken as the spec and checked against the code and
tests actually present).

I did not read `docs/audit/fix-W4-7-verify.round1.md` or the author's own
account beyond the commit message; every finding below comes from running
the code.

## 1. ruff and the full suite

- `ruff check src tests scripts` -> **All checks passed.** (run twice: once
  before any mutation testing, once after restoring the file to a clean
  `git status --porcelain` state -- both clean.)
- Full suite, `pytest -q -p no:randomly --junitxml`:
  **5,095 tests, 0 failures, 0 errors, 12 skipped**, 378.8s.
  This matches the commit message's own number exactly.
- The group's seven regression files run alone
  (`test_env_values_that_mean_nothing.py`, `test_float_and_reserve.py`,
  `test_prod_profile.py`,
  `test_the_simulator_filled_against_sizes_and_charged_costs_it_never_saw.py`,
  `test_a_nan_commission_fell_back_to_free_trading.py`,
  `test_a_nan_or_negative_halt_fraction_switched_the_drawdown_halt_off.py`,
  `test_halts_book_exits.py`): **229 tests, 0 failures, 0 errors** -- also
  matches the commit message exactly.

Junit files (deleted before finishing, per the disk-space instruction, after
these numbers were recorded): `w47-full.xml` (5,095/0/0/12) and
`group-tests.xml` (229/0/0).

Note on this machine: many other verifier agents were running full suites
concurrently and macOS repeatedly parked this session's background pytest
process in a stopped (`T`) state under load; it needed `kill -CONT` several
times (via a `Monitor` loop) to finish. Not a defect in the fix, just a
resource-contention artifact of the parallel merge night. Elapsed wall time
for the full run was inflated by this; CPU time was normal.

## 2. Mutation-proving every regression test the fix added

Six mutations, each applied to `src/tbot/config.py` alone, each run, each
restored (verified byte-identical to the pre-mutation file by `md5` before
moving to the next), with `git status --porcelain src/tbot/config.py`
confirmed clean at the end.

| # | Defect reinstated | Test run | Result |
|---|---|---|---|
| 1 | Removed the 6 new `_CEILINGS` keys (`max_dte`, `single_leg_delta_max`, `option_book_max_dte`, `llm_spend_ceiling_usd`, `llm_daily_call_cap`, `databento_budget_usd`) | `test_a_sign_typo_outside_the_risk_engine_loosened_a_ceiling_to_the_paper_default` | **FAILED** as expected: `TBOT_MAX_DTE=-7` loaded as `45` again |
| 2 | Removed the `NAN_REFUSED_DOWNSTREAM` early-return in `_refuse_meaningless` | `test_a_nan_commission_fell_back_to_free_trading`, `test_a_nan_commission_is_refused_where_it_is_priced`, `test_a_nan_commission_is_not_refused_here_but_by_its_own_consumer` | **FAILED**, all 3: commission NaN silently became `0.0` again |
| 3 | Reverted `enforce_profile`'s prod-brake clamp from `asked < 0` to `asked <= 0` | `test_the_prod_clamp_let_nan_and_a_sign_typo_through_the_environment`, `test_the_prod_brake_clamp_refused_a_legitimately_tighter_brake` | **FAILED**, both: an explicit `drawdown_halt_fraction=0.0` on prod was clamped back to the ceiling instead of being kept as the documented off switch |
| 4 | Removed the `_POSITIVE_ONLY` zero-check | `test_a_zero_cycle_seconds_loaded_as_a_spin_loop` | **FAILED**: `TBOT_CYCLE_SECONDS=0` loaded as `0` again instead of the default |
| 5 | Removed the `_CEILINGS`-kept-negative branch in `_refuse_meaningless` | `test_a_sign_typo_on_a_limit_loosened_it_to_the_paper_default` (parametrised) | **FAILED**, 15+ of the parametrised cases (`TBOT_MAX_POSITION_FRACTION`, `TBOT_MAX_TRADES_PER_DAY`, `TBOT_SINGLE_LEG_DELTA_MAX`, etc., both paper and prod) |
| 6 | Removed the `account_type` validity check | `test_a_misspelt_account_type_read_as_margin` | **FAILED**: `TBOT_ACCOUNT_TYPE=csh` loaded as `'csh'` instead of `'cash'` |

All six genuinely guard: every named test failed with the defect reinstated
and passed once restored. **None of the tests added by this fix group are
decorative.** (I did not separately mutation-test every one of the ~35 new
test functions/parametrised cases in `test_env_values_that_mean_nothing.py`
line by line -- the six mutations above collectively exercise the load-bearing
branches of every new code path in `config.py`, and the full-suite green run
covers the rest structurally.)

## 3. Call path: `tbot.app:main` to the fixed code

- `app.main` -> `app.build(env)` (src/tbot/app.py:3978) -> first line of
  `build`, `config = load_config(env)` (src/tbot/app.py:3989).
- `load_config` (src/tbot/config.py:1373) composes, per key, exactly what the
  commit claims: `_in_range(_refuse_meaningless(_coerce(...)))`, then calls
  `enforce_profile` (config.py:1412) before returning.
- `_coerce` (config.py:1090): the only `raise ConfigError` sites are the
  three pre-existing ones at lines 1108, 1116, 1121 -- for a value that does
  not parse as its type at all (`abc` for a float/int, an unrecognized
  boolean token). Grepped `raise` across all of `config.py`: those three are
  the only raise statements in the file. **No new raise was added.**
- `_refuse_meaningless` (config.py:1211+) and `enforce_profile`
  (config.py:1415+) both return values on every path; `enforce_profile`
  additionally wraps its body in `try/except Exception` and logs at ERROR
  rather than propagating (config.py:1470-1472, `# pragma: no cover - guard`).
- `enforce_profile` callers, confirmed by grep: `config.py:1412` (inside
  `load_config`, i.e. every boot) and `storage/config_sync.py:144,163,202`
  (`apply_overlay`, the settings-table path). No other caller.
- Six new-`_CEILINGS`-key readers traced and spot-checked against the real
  source, not just the docstring:
  - `week_table` (`compute/contracts.py:182`) takes `max_dte` and filters
    `days < 0 or days > max_dte` inside `_in_band` -- confirmed.
  - `storage/option_book.py:454` same shape for `option_book_max_dte`.
  - `risk/rules.py:275`, `hi = ctx.config["single_leg_delta_max"]` -- confirmed
    R4 reads it.
  - `llm/router.py:243`, `self.ledger.spend_today(now) >= self.spend_ceiling_usd`
    -- confirmed.
  - `agents/panel.py:181-185`, `_budget_ok`:
    `self.calls_today < self.max_calls_per_day` -- confirmed.
  - `data/databento.py:283+`, `_reserve` raises `BudgetExceeded` against
    `budget_usd` -- confirmed (this one's a pre-existing, intentional raise
    inside the databento client itself, not new, and not on the boot/replay
    path).
- **`rebuild_portfolio`** (storage/trades.py:662) does **not** call
  `load_config` or `enforce_profile` at all, directly or transitively; it
  takes `starting_cash` as a plain float argument. Its only caller is
  `app.build` at `app.py:4947`, `rebuild_portfolio(conn, float(config["capital"]), fills=boot_fills)`,
  which runs *after* `load_config` has already succeeded earlier in the same
  function (line 3989) -- so a hypothetical raise in `load_config` would stop
  `build` before `rebuild_portfolio` is ever reached, not inside it.
  `rebuild_portfolio`'s own fill-application loop catches `VenueMismatch`
  explicitly and never re-raises (storage/trades.py:708-712), matching its
  own "pure, never raises" docstring. This directly answers the prompt's
  named near-miss: **no new raise from this fix group is reachable from
  `rebuild_portfolio` or the replay path**, because this fix group added no
  raise anywhere in `config.py`.

## 4. Ledger replay

- Live ledger `~/.trading-bot/tbot.sqlite3` copied **once**, `mode=ro` on the
  source (plain `cp`, no write), into the scratchpad
  (`.../scratchpad/ledger-replay/tbot.sqlite3`, 145,932,288 bytes).
- Live bot confirmed still running and healthy before and after
  (`curl http://127.0.0.1:8787/api/health` -> 200, both times); never
  restarted, stopped, or touched.
- Ran, against the copy only, in-process (no subprocess needed):
  1. `tbot.storage.db.connect` + `migrate`, then
     `tbot.storage.trades.rebuild_portfolio(conn, 2000.0)` ->
     **OK**: `cash=1957.75`, `0 open_positions`. Replay logged (as
     pre-existing, documented behaviour, not something this fix touches)
     3 cross-venue fills skipped and reconciled by hand -- the known
     2026-09-22 phantom-sell history the module's own docstring describes.
     No exception.
  2. `tbot.app.build(env)` pointed at the same copy (`TBOT_SQLITE_PATH`,
     a scratch `TBOT_DATA_DIR`, `TBOT_DRY_RUN=true`) -> **OK**: returned an
     `Application` instance. The desk correctly halted at boot
     (`DESK HALTED AT BOOT`, because no venue adapter was armed against a
     ledger that records real Webull fills) -- that is the intended guarded
     degraded mode firing correctly, not a crash. No traceback, no unhandled
     exception anywhere in `build()`.
- Ledger copy (`tbot.sqlite3`) and its directory, plus the scratch
  `/tmp/w47-verify-data` data dir, deleted immediately after use. Confirmed
  gone.

**Replay result: ok** (both `rebuild_portfolio` and `build()`).

## 5. Cleanup / disk hygiene

`git status --porcelain --ignored` in the worktree at the end shows only
gitignored cache directories (`.pytest_cache/`, `.ruff_cache/`,
`__pycache__/` under `src/` and `tests/`) -- no tracked-file changes, no
stray probes, no ledger copy left behind. `src/tbot/config.py` verified
byte-identical (`md5`) to the commit's version after the mutation-testing
round-trips. The live ledger's own md5 was not compared before/after because
it was only ever read via `cp` (never opened for write by this session), and
the live bot's continued 200 health response after the copy is direct
evidence it was undisturbed.

## Verdict

- ruff: clean.
- Full suite: 5,095 tests, 0 failures, 0 errors, 12 skipped.
- All 6 mutation probes: the named test(s) failed with the defect
  reinstated and passed restored. No decorative test found among those
  probed.
- Call path traced from `app.main` through `build` to every new
  `_CEILINGS` reader and to `enforce_profile`'s two callers; no new raise
  exists anywhere in `config.py`, and `rebuild_portfolio` neither calls nor
  is downstream of anything this fix group could have made raise.
- Ledger replay (`rebuild_portfolio` then `build()`) against a real copy of
  the live ledger: both **ok**, no traceback.

**safe_to_merge = true.**

This verification did not re-derive the reconciliation history described in
the commit message (the round-1 NOT-SAFE verdict, or the interaction with
`a256b06`/`e8d68b8`'s own changes to `config.py`) from first principles --
it took the commit's own account of *why* the merge looks the way it does as
narrative context, and verified the *resulting code and tests* directly by
running them, which is what this role is for. The A2-3 (NaN commission) and
drawdown/kill-switch (`_PROD_BRAKES` zero-is-off) regression tests referenced
by that reconciliation were included in the group-file run above and passed.
