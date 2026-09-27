# Fix A2-2: independent verification

- **Verifier:** independent. I did not write this fix.
- **Commit verified:** `2371558`, checked out detached in worktree `wf_b82cd86a-f33-57`.
- **What it claims to fix:** survivors [26, 27] in `BLIND-RUN-A-2026-09-22.json`, both in `src/tbot/broker/registry.py`.
  - **#26:** the arm and real-money switches were armed by any non-blank value, including `=false` and `=0`. The standing-sell parse also disagreed with `load_config` about `on`.
  - **#27:** the registry is dead code, and its build path is untested.
- **Commits on top of fork point `4dc7d6e`:**
  - `8cc5291` The venue registry read "false" as yes, and armed from .env
  - `2371558` The registry wiring scan read nothing when run from tests/
- **Files touched:** `src/tbot/broker/registry.py` (+157/-58) and `tests/test_broker_registry.py` (+273). Nothing else changed.

**Where this file is.** The prompt asked for these notes at the shared-checkout path `docs/audit/fix-A2-2-verify.md`. The worktree isolation refused that write, so the notes are in this worktree at the same relative path. The file is untracked and is the only change in the worktree. Copy it across when collecting results.

## Verdict

| check | result |
|---|---|
| `ruff check src tests scripts` | All checks passed. |
| Full suite (counted from the junitxml) | 3957 tests, 0 failures, 0 errors, 9 skipped. `rc=0`. |
| Registry test file in the full run | 75 cases. None failed, errored or was skipped. |
| Regression tests mutation-proven | 9 of 9 tests that were added or materially changed. 0 decorative. |
| New `raise` in `src` | None. The only `+` line containing "raise" is a docstring. |
| Call path from `tbot.app:main` to the fixed code | **None.** The registry is imported by nothing in `src` or `scripts`. This is declared and pinned by tests. |
| Live-ledger replay: `rebuild_portfolio`, then `build()` | **OK / OK.** Cash 957.7500341999998, which matches live `/api/account` to the cent. |
| Merge against the current `base_tsla` (`2b7ecf0`) | `git merge-tree` resolves cleanly with no conflicts. `base_tsla` has not changed either touched file since the fork. |
| Blocking issues open | 0 |
| **safe_to_merge** | **true** |

## 1. Lint and full suite

- **Command:** `.venv/bin/python -m pytest -q -p no:randomly --junitxml=<worktree>/vout/full.xml`, run from the worktree.
- pytest runs the worktree's `src` because `pyproject.toml` sets `pythonpath = ["src", "."]`.
- **Counts,** by walking every `testcase` element in the junitxml:
  - 3957 cases, 0 with a `failure` child, 0 with an `error` child, 9 with a `skipped` child.
  - The `testsuite` attributes agree: tests=3957, failures=0, errors=0, skipped=9.
- **Lint:** `ruff check src tests scripts` printed "All checks passed!" and exited 0.

## 2. Mutation proof

### Method

- Mutations ran in a **sandbox copy** (`src/`, `scripts/`, `pyproject.toml`, `tests/test_broker_registry.py` and `tests/conftest.py`) inside the worktree, so the real tree was never edited while the full suite ran.
- Each mutation is a string replacement that must match exactly once. After each one, the named test(s) run, the junitxml is parsed, and the file is restored.
- Baseline: all 60 cases of the 9 tests pass.
- After every mutation was restored, all 60 cases passed again.

### Results

| # | Mutation (the defect put back) | Named test | Result |
|---|---|---|---|
| M1 | Arm check back to "not blank" | `test_an_arm_switch_written_false_arms_the_venue` | 11 of 18 cases FAIL |
| M2 | Real-money check back to "not blank" | `test_refusing_real_money_with_zero_consents_to_it` | 11 of 18 FAIL |
| M3 | Standing-sell parse back to `in ("1","true","yes")`, with no `load_config` | `test_protective_on_arms_the_config_but_not_the_adapter_the_registry_builds` | 6 of 18 FAIL |
| M4 | `protective_orders_enabled=` dropped from the `WebullBroker(...)` call | `test_dropping_the_protective_switch_from_the_registry_fails_nothing` | 1 of 1 FAIL |
| M4 | (same mutation) | `..._protective_on_arms_the_config_...` | 14 of 18 FAIL |
| M5 | Refusal logs promise "The simulator trades." again | `test_a_refused_venue_promises_that_the_simulator_trades` | FAIL |
| M5 | (same mutation) | `test_an_unknown_venue_says_what_it_knows` (assertion changed) | FAIL |
| M6 | Switches read from the merged `env` (`host_env = env`) | `test_an_arming_switch_read_after_load_dotenv_arms_the_venue` | FAIL |
| M6b | Only real-money consent read from the merged `env` | same | FAIL |
| M6c | `host_env` given a default of `None`, falling back to `env` | same | FAIL |
| M7 | A script file calls `broker_from_env` | `test_the_registry_is_wired_somewhere_nobody_checked` | FAIL |
| M8 | `app.py` mentions `broker_from_env` | `test_the_registry_is_not_wired_into_the_live_path_yet` | FAIL |
| M8 | (same mutation) | `test_the_registry_is_wired_somewhere_nobody_checked` | FAIL |

### M9: reverting commit 2371558

`ROOT` was changed back to the cwd-relative `pathlib.Path(".")`, a script was wired, and pytest ran from `tests/`.

- **Anchored (as committed):** the scan caught the wiring. The message was "the registry is now wired in at ['scripts/__mut_wire.py']".
- **Relative (defect reinstated):** the scan test failed loudly with "the scan read 0 files from ." instead of passing. The `app.py` pin raised FileNotFoundError.
- **Restored, no wiring, run from `tests/`:** passes.

### Both directions (requirement zero)

- The arm and real-money tests take `webull_armed` as their yardstick. `1`, `true`, `yes`, `TRUE` and ` Yes ` must still arm or consent. `on` must not, which matches `webull_armed`.
- The protective test takes `protective_orders_armed(load_config(...))` as its yardstick:
  - `1` and `on` must still build with `True`.
  - Spellings that `load_config` rejects (`maybe`, `   `) must not build.
- The recorder test proves `"1"` gives `True`, absent gives `False`, and the credentials travel with the switch.

### Tally

- **Genuinely guarding: 9.** That is 7 new test functions plus 2 materially changed ones: `test_the_registry_is_not_wired_into_the_live_path_yet`, now anchored on `ROOT`, and `test_an_unknown_venue_says_what_it_knows`.
- **Decorative: 0.**
- The other pre-existing tests were only switched over to the `_on_host` helper. They are not counted as added.

## 3. Call path from `tbot.app:main`

- A grep of `src/` and `scripts/` for `broker_from_env`, `broker.registry`, `broker import registry` and `_webull_sandbox` finds nothing outside `registry.py`. `tbot/broker/__init__.py` does not import it either.
- **No path runs from `main` to the fixed code.** The live venue path is:
  - `main` → `build()` → `_live_broker(os.environ, armed=_WEBULL_ARMED_AT_START, protective=protective_orders_armed(config))` (app.py:4609), then `or _desk_broker(...)`.
  - That path is untouched by this diff.
- **Consequences:**
  - The fix changes **no runtime behaviour** of the live bot. It cannot degrade a trade, a boot or a replay.
  - It hardens the module so that the documented wiring cannot reintroduce the two defects.
  - Being unwired is declared in the module docstring and pinned by two tests. The pin now scans every file in `src` and `scripts`, not only `app.py`.
- **Upstream/downstream, as CLAUDE.md asks:**
  - Writer: none. The host environment is read at the call.
  - Reader: none today.
  - Restart: stateless.
  - Venue: the only registered venue is `webull`, and it is not real money.
- **New import:** `registry.py` now imports `tbot.config` at module scope. `tbot.config` imports no `tbot` module, so there is no cycle. My replay harness also imported the module cleanly.
- **Raise tracing:**
  - `_webull_sandbox` catches `ConfigError` from `load_config` and returns `None`.
  - Any other exception from `load_config` is caught by the `except Exception` in `broker_from_env`.
  - So the "never raises" contract holds, and neither boot nor replay reaches this code.

## 4. Live-ledger replay

### How it was run

- `~/.trading-bot/tbot.sqlite3` was opened `mode=ro` and copied **once** into the worktree with the sqlite backup API. The copy was 120,475,648 bytes.
- Environment for the run:
  - `TBOT_*`, `WEBULL_*`, `PG*` and `OPENROUTER*` were cleared from the process environment.
  - `TBOT_DATA_DIR` and `TBOT_SQLITE_PATH` pointed at the copy's folder.
  - `TBOT_ALLOW_WEBULL` was set empty, and `app._WEBULL_ARMED_AT_START` was forced to False.
  - The working directory was the worktree, which has no `.env`.
- The worktree's `src` was put first on `sys.path`. I asserted that `tbot.__file__` was the worktree's.
- `socket.connect` and `create_connection` were blocked. 0 connection attempts were recorded.

### Results

- **`rebuild_portfolio`: OK.** Cash 957.7500341999998.
- **`build()`: OK.**
  - The log says "replayed 46 fills from the ledger: cash $957.75, 0 open".
  - Two messages appeared that predate this fix: "replay skipped 3 cross-venue fill(s)" and "DESK HALTED AT BOOT". The halt is expected with the venue disarmed. Neither involves this change.
- **The book matches the live bot to the cent.** A read-only `curl /api/account` returned `cash` 957.7500341999998.
- The copy, `mirror_queue.db` and `trials.json` were deleted.

## 5. Non-blocking notes (latent, because the module is unwired)

- **Settings-table overlay.**
  - The registry now parses the standing-sell switch with `load_config`, so it agrees on spelling.
  - But it reads only the environment key. The live `config` also passes through `apply_overlay(config, settings.load(config))` in `build`.
  - `protective_orders_enabled` is not listed in `NEVER_SHARED` or `NOT_YET_READ` in `config_table.py`, so a settings row can override it.
  - If the registry is ever wired, it should take the overlaid config value and not re-parse the environment. Otherwise a row set to true would publish `armed` while the adapter was built disarmed.
  - The docstring's line "The live path reads it as `protective_orders_armed(load_config(env))`" is true of the parse but not of where the value comes from.
  - No effect today: there is no caller. This should be a precondition of the wiring change.
- **What `None` means.** "`None` routes through `_desk_broker`" is documented, and the log text is pinned. The routing itself does not exist until wiring. The docstring correctly makes that a precondition of wiring.
- **Tree state.** The branch was built on `4dc7d6e` and has not been rebased onto `base_tsla`. This run did not test the merged tree. `merge-tree` is clean and the touched files are unchanged upstream, but the full regression still has to run after merging, as the protocol requires.

## Clean-up

- The ledger copy, the sandbox, the harness scripts, the junitxml files, the logs, `.ruff_cache`, `.pytest_cache` and `__pycache__` were all deleted.
- `git status --porcelain --ignored` showed nothing before this notes file was written.
- The worktree is left at detached `2371558`.
