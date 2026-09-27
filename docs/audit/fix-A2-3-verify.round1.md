# Fix A2-3: independent verification

Commit under test: `a256b06` ("The drawdown clear undid itself on half-cent books, and a NaN switched the halt off"). Its parent is `4dc7d6e`.
It claims to fix survivors 34, 36 and 39 in `docs/audit/BLIND-RUN-A-2026-09-22.json`.
Verified 2026-09-23 in the worktree `.claude/worktrees/wf_b82cd86a-f33-45` at detached `a256b06`. I did not read the author's report.

## Verdict: NOT SAFE TO MERGE onto `base_tsla` as it stands

Checked on `a256b06` itself, everything passes:
- ruff is clean.
- The full suite is green.
- All 14 new test functions are mutation-proven.
- The live-ledger replay is OK and matches the live API to the cent.
- No new `raise` was added.

It fails when combined with the merge target:
- `a256b06` branches from `4dc7d6e`. `base_tsla` (`617604c`) is five merges ahead: A-1 through A-5.
- A read-only `git merge-tree --write-tree base_tsla a256b06` merges textually clean and gives tree `266cbf8`.
- **The full suite on that merged tree has 1 failure** (details in §1b).
- A rule in this repo is "merge ONE AT A TIME with a full regression between each". That regression is red, so this group cannot be merged until the two fixes are reconciled.

| check | result |
|---|---|
| `ruff check src tests scripts` at a256b06 | All checks passed (rc 0) |
| Full suite at a256b06 (junitxml) | **3,986 tests, 0 failures, 0 errors, 9 skipped** |
| New tests: mutation-proven / decorative | **14 / 0** test functions (87 parametrised ids) |
| Live ledger copy: `rebuild_portfolio` then `build()` | **ok / ok**, book matches `/api/account` to the cent |
| New `raise` statements in src | none (the one `raise` in the diff is inside a comment) |
| ruff on merged tree `266cbf8` | All checks passed |
| Full suite on merged tree `266cbf8` (junitxml) | **4,442 tests, 1 failure, 0 errors, 9 skipped** (BLOCKING) |

## 1. Lint and suite

- `ruff check src tests scripts` passes at `a256b06`.
- Suite command: `python -m pytest -q -p no:randomly --junitxml=...`, cwd = worktree, so `pythonpath = ["src", "."]` puts the worktree's `src` first.
- The counts were read from the junit XML, never from a summary line: tests=3986, failures=0, errors=0, skipped=9 (674 s).

### 1b. The merged tree (the blocker)

How the merged tree was built and run:
- `git merge-tree --write-tree base_tsla HEAD` gives tree `266cbf87a552021ea9592acdec1a123c03b4c6c8`, with no textual conflicts.
- It was extracted with `git archive` into scratch. No branch was moved, and nothing was merged or committed.
- `base_tsla` changed neither `src/tbot/config.py` nor `src/tbot/risk/drawdown.py` since `4dc7d6e`.
- Suite on the merged tree: tests=4442, failures=1, errors=0, skipped=9.

The failing test:

    tests/test_the_simulator_filled_against_sizes_and_charged_costs_it_never_saw.py
      ::test_a_nan_commission_in_config_never_becomes_a_fee
    monkeypatch.setenv("TBOT_COMMISSION_PER_CONTRACT", "nan")
    with pytest.raises(ValueError):
        commission_per_contract()        # Failed: DID NOT RAISE ValueError

Why it fails:
- That test came into `base_tsla` in `c3bfecd` ("Simulator: stop filling against sizes and charging costs it never saw", survivor 31). It requires a NaN commission from the environment to be **refused**: `fees._per_contract` raises `ValueError` on a non-finite value.
- A2-3's new `config._coerce` NaN branch replaces **every** float key's `nan` with the shipped default, logged at ERROR. So `load_config()` now hands `fees` a default of `0.0` instead of NaN, and the refusal never fires.
- I confirmed the cause:
  - The merged tree with only `src/tbot/config.py` swapped back to `base_tsla`'s version gives that file 25/25 passed.
  - With the merged `config.py` restored, it fails again.

What reconciling involves (a design decision, not mine to make):
- The two fixes disagree about what `TBOT_<float>=nan` should do.
- A-series 31 says refuse it: a cost is never silently assumed.
- A2-3 says fall back to the default, stated at ERROR, and never raise at boot.
- For the commission, the A2-3 fallback substitutes `0.0` (commission-free) for an operator's unreadable value. CLAUDE.md §2 prefers the conservative assumption to the optimistic one ("Unknown is not zero").
- Either narrow A2-3's `_coerce` NaN fallback, or change the base test. Whoever does it must again trace every caller of `commission_per_contract` / `schedule_for` for boot and replay reachability before keeping any raise.
- Then re-run the full suite on the merged tree.

## 2. Mutation proof of every added test

The harness is a copy of the tree in scratch. It applies one textual mutation, runs the three new test files with junitxml, and restores. The baseline is 87/87 passing.

Each function below failed under at least one mutation. Functions marked "(both directions)" are requirement-zero tests: they pass on the pre-fix code by design and fail under an over-fix mutation.

| mutation (what was reinstated / broken) | failing ids | test functions that caught it |
|---|---|---|
| M34: `arm` compares the unrounded equity (defect reinstated) | 4 | `test_a_clear_rearmed_on_the_half_cent_it_was_rounded_to` [211.2678, 211.2650001, 211.29999999999998]; `test_a_clear_on_a_book_with_fractional_fees_held_through_the_engine` |
| M34 over-fix: two-cent tolerance | 4 | `test_the_acknowledgement_still_arms_on_a_book_that_really_fell` (all 4) (both directions) |
| M39: the unconditional "may open positions" line (defect reinstated) | 2 | `test_a_clear_with_no_armed_state_told_the_operator_the_desk_was_open`; `test_a_clear_of_a_hand_edited_record_with_no_state_said_the_same` |
| M39 over-fix: warn on every clear | 1 | `test_an_ordinary_clear_still_says_the_desk_may_open` (both directions) |
| M36: `_coerce` NaN branch removed | 37 | `test_a_nan_in_any_float_setting_reached_the_bot_as_a_number` (every float key except drawdown, which `_in_range` also covers) |
| M36: `_in_range` removed | 7 | `test_a_nan_or_negative_halt_fraction_switched_the_drawdown_halt_off` [-0.5,-inf,inf,1.5,8]; `..._walked_under_the_prod_ceiling` [-0.5,-inf] |
| M36: prod clamp back to `asked > ceiling` | 6 | `test_a_nan_ceiling_key_slipped_under_the_prod_clamp` (all 6 keys) |
| M36: `_halt_fraction` accepts anything | 5 | `test_float_state_read_an_invalid_fraction_as_no_halt` |
| M36: `_halt_fraction` prod fallback removed | 5 | `test_float_state_read_an_invalid_fraction_as_no_halt` |
| M36 over-fix: env range (0.05, 0.95) | 4 | `test_every_legitimate_halt_fraction_is_left_exactly_as_the_operator_set_it` [0, 0.0, 1]; `test_prod_still_takes_a_tighter_value_and_the_off_switch` [0] (both directions) |
| M36 over-fix: reader excludes 0 | 2 | `test_every_legitimate_...` [0, 0.0] |
| M36 over-fix: prod clamps every value | 2 | `test_prod_still_takes_a_tighter_value_and_the_off_switch` [0, 0.1] |
| M36 over-fix: zero means halt immediately | 3 | `test_a_whole_book_does_not_halt_under_any_valid_fraction`; `test_every_legitimate_...` [0, 0.0] |
| M36 over-fix: fallback is 0 (off) | 5 | `test_float_state_read_an_invalid_fraction_as_no_halt` |
| Full revert of both src files to `4dc7d6e` | 66 | all 9 defect-guarding functions fail; the 5 requirement-zero functions pass, as they should |

- Result: **14 of 14 test functions are mutation-proven, and 0 are decorative.**
- Some parametrised ids pass under every single mutation. They are controls or overlapping defence, not decoration:
  - The `nan`/`NaN` halt-fraction ids are covered twice, by `_coerce` and by `_in_range`. They fail on the full revert.
  - `[211.2634]` and `[130.0]` are no-trigger controls.
  - The prod `[1.5, 8, inf]` ids were already clamped before the fix.
  - The mid-range legitimate values are requirement-zero controls.

## 3. Call path from `tbot.app:main` (pyproject `tbot = "tbot.app:main"`)

Config (writer: every boot):
- `app.main` (app.py:4702) calls `build()` (4846).
- `build` calls `load_config(env)` (3658).
- `load_config` calls `_in_range(_coerce(...))` for each `TBOT_*`, then `enforce_profile` (config.py:1146-1153).
- `build` then calls `apply_overlay`, which calls `enforce_profile` again (config_sync.py:143/160).

Halt, every 60 s cycle:
- `build` creates `DrawdownHalt(data_dir/drawdown_halt.json)` (app.py:4561) and passes it in as `Engine(..., drawdown_halt=drawdown)` (4606).
- The loop runs `Application.run_once` (app.py:952, called from 1261 in the loop and 4881 for `--once`).
- `run_once` calls `engine.tick` (1055), which calls `_drawdown_gate` (engine.py:864/1144).
- `_drawdown_gate` calls `float_state` (3276), which calls `_halt_fraction`, then `DrawdownHalt.arm` (3282), which does the `round(..., 2) >= resume_below` compare.
- The gate body is inside `try/except Exception`, so a cycle cannot raise.

Readers:
- `/api/drawdown` calls `float_state` (web/api.py:3448).
- The `--status` print uses `drawdown_state` (app.py:5057, guarded).
- `losing_streak.ConsecutiveLossHalt` subclasses `DrawdownHalt` but overrides `arm` (losing_streak.py:384), so it is unaffected.

CLI:
- `app.main --clear-halt` (4738) calls `drawdown.main(["--clear"])` (4760).
- `drawdown.main` (drawdown.py:768) prints the new warning branch.
- `python -m tbot.risk.drawdown --clear` reaches the same function.

Restart and replay:
- `resume_below` persists in the halt file.
- The fix reads it at the cent in `arm`, so a record written before this commit is read correctly.
- `rebuild_portfolio` does not touch the changed code.
- `build` does reach `load_config` and `float_state`. Neither raises on any added path, and §4 exercised them.

Venue: there is one engine book and one halt file per `data_dir`. The halt is not per-venue.

## 4. Live-ledger replay (a256b06)

How it was run:
- `~/.trading-bot/tbot.sqlite3` was opened `mode=ro` and copied **once** with the sqlite backup API into `<worktree>/replay_tmp/`: 123,273,216 bytes.
- Environment: `TBOT_DATA_DIR`/`TBOT_SQLITE_PATH` pointed at the copy, `TBOT_ALLOW_WEBULL` and `OPENROUTER_API_KEY` present-but-empty, `_WEBULL_ARMED_AT_START=False`, `load_dotenv` stubbed, cwd = worktree (which has no `.env`), and `socket.connect` blocked. 0 connects were attempted.

Results:
- **`rebuild_portfolio`: ok.** cash 957.7500341999998, float_equity 847.719137, reserve 110.0308971999998, 0 open, halt level 200.0 (fraction 0.8), not breached.
- **`build()`: ok.** "replayed 46 fills", same cash, float equity and reserve, 0 open, halt record "not halted".
- Two pre-existing messages appeared, and neither comes from this change: the "replay skipped 3 cross-venue fill(s)" ERROR and "DESK HALTED AT BOOT" (the venue is disarmed in the replay).
- Read-only `/api/account` and `/api/drawdown` show cash 957.7500341999998, float_equity 847.719137, reserve 110.0308971999998, halt_fraction 0.8, halt_level 200.0. The replay matches to the cent.
- The copy (`replay_tmp/`) was deleted right after the run.

The replay was **not** repeated on the merged tree `266cbf8`: the ledger may be copied only once. Re-run it after the reconciliation in §1b.

## 5. Requirement zero on this host

- The live bot's WorkingDirectory is the main checkout, per plist.
- A count-only grep of `.env` for `TBOT_*` values of `nan`/`inf` gives 0. `TBOT_DRAWDOWN_HALT_FRACTION` is not set there.
- The same count on the launchd plist also gives 0.
- The live fraction is 0.8, the default and inside [0, 1].
- So neither `_coerce`'s NaN branch nor `_in_range` changes any value the running bot loads today. No `.env` or plist value was printed.
- The `resume_below` rounding only matters on a cleared record. The live halt file has `resume_below: null` and is not halted.

## 6. Not verified

- The merged tree's live-ledger replay (see §4).
- Behaviour on a real prod-profile host: none exists here. Prod was exercised only via `TBOT_PROFILE=prod` in the tests.

## Cleanup

These were deleted:
- the ledger copy
- the scratch mutation and merge trees
- the junit XML files and logs
- the private `.va23` link in the worktree
- the worktree's pycache and ruff/pytest caches

No source file was edited in the worktree. The mutations ran on a scratch copy.

Where this file is: the requested main-checkout path `docs/audit/fix-A2-3-verify.md`, with an identical copy in the verifier worktree `.claude/worktrees/wf_b82cd86a-f33-45/docs/audit/`.
