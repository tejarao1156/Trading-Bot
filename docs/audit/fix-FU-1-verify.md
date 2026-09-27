# FU-1 independent verification (F1: scan-derived credential blanking fixture)

Verifier's notes, 2026-09-24 ~21:50 ET. Commit under test: **`9690385`** (detached HEAD in my own
worktree, `.claude/worktrees/wf_7551ec15-57b-10`), on top of `bea9100` (tip of `base_tsla` at the
time this group branched). Two commits in scope: `b6a8c3e` (F1 build) and `9690385` (the review
fix for two findings raised on F1 itself). I did not read `docs/audit/DESIGN-followups-2026-09-24.md`'s
author report before running anything, and I did not read any other verifier's report on this group.
Everything below comes from running the code myself.

> **Where this file is.** The requested path was `<main checkout>/docs/audit/fix-FU-1-verify.md`.
> The worktree-isolation guard refused a direct `Write` to that shared-checkout path (confirmed by
> trying it), the same thing the WB-4 verifier records hitting. These notes are therefore at this
> path inside my own worktree; nothing else in the worktree changed. Copy the file across.

## Verdict: SAFE TO MERGE

| check | result |
|---|---|
| `ruff check src tests scripts` | **clean** ("All checks passed!", exit 0) |
| Full suite, counted from `--junitxml` | **5,926 testcases, 0 failures, 0 errors, 10 skipped**, 465.0s |
| New test functions in scope (F1 + its review fix) | 8 |
| Mutation-proven (fail with the defect reinstated) | **8 of 8** |
| Decorative (pass both mutated and unmutated) | **0** |
| Files changed | `tests/conftest.py`, `tests/test_the_suite_could_reach_paid_and_live_services.py` only — **no `src/tbot` change** |
| Switch OFF / requirement zero | **not applicable** — this group adds no runtime switch; it only changes what the test suite blanks. Confirmed by diff: zero lines touched outside `tests/` |
| Path from Webull DATA credentials to any order call | **none**, and unchanged by this build (no `src/tbot` file in the diff) |
| Ledger replay on one `mode=ro` copy | **ok**: `rebuild_portfolio` cash **$934.51**, 0 open; `build()` against the same copy completes without raising (halts safely at boot on the known 2026-09-22 cross-venue fills — a designed guard, not a crash). Copy deleted before finishing |
| Merge-blocking findings | **0** |

---

## 0. What changed

```
git diff --stat bea9100 9690385
 tests/conftest.py                                                    | 183 +++++++++
 tests/test_the_suite_could_reach_paid_and_live_services.py           | 294 +++++++++
 2 files changed, 477 insertions(+)
```

Two commits:
- `b6a8c3e` — the F1 build: `credential_shaped_env_names_read_under()` (an AST scan of every
  string literal under `src/tbot` for a name shaped like `*_KEY`/`*_SECRET`/`*_TOKEN`/`*_URL`/
  `*_ENDPOINT`/`*_ACCOUNT_ID*`/`TBOT_ALLOW_*`), a two-name hand-kept exception list
  (`DATABENTO`, `PYTH`, which the scan cannot find by shape), and a new autouse fixture
  `_no_ambient_credential_the_code_reads` that blanks the union to `""` for every test. Four
  tests.
- `9690385` — the review fix for two findings against `b6a8c3e` itself: `TBOT_PROTECTIVE_ORDERS_
  ENABLED` and other `TBOT_<KEY>` names are generated at runtime by `config.py`'s
  `ENV_OVERRIDES = {f"TBOT_{key.upper()}": key for key in DEFAULTS}` dict-comprehension — never a
  literal string anywhere in `src/tbot` — so the AST scan is structurally blind to the whole
  class. Adds `config_derived_env_override_names()`, which reads `tbot.config.ENV_OVERRIDES`/
  `DEFAULTS` directly and blanks every generated name that is either credential-shaped or ships
  `False` by default (the general form of "arming is a host action, never a shipped default").
  Four more tests, including one (`test_a_credential_shaped_config_key_stays_overridable_in_tests`)
  named after the mistake the *first* version of this exact fix made: blanking the whole
  `ENV_OVERRIDES` set unconditionally, which silently defeated
  `tests/test_app.py::test_build_writes_the_operators_dotenv_into_the_process_environment`.

**No file under `src/tbot` is touched.** This is a test-infrastructure-only change.

## 1. Lint and full suite

- `.venv/bin/python -m ruff check src tests scripts`: `All checks passed!`, exit 0.
- `.venv/bin/python -m pytest -q -p no:randomly --junitxml=…`, run from this worktree, started
  before any of my mutation edits (timestamp `2026-09-24T20:40:13`, i.e. before the edits below,
  which started ~21:40+ after several earlier tool-call delays):
  - Parsed XML: `<testsuite … errors="0" failures="0" skipped="10" tests="5926" time="465.020">`.
  - All 8 new/changed testcases in `tests.test_the_suite_could_reach_paid_and_live_services` are
    present and none appear among the (zero) failures.
- This matches the author's own commit-message claim of "5926 tests, 0 failures, 0 errors" exactly.

## 2. Mutation testing (each mutant: edit, run, confirm named test(s) FAIL, restore from a byte
copy, confirm `git diff` is empty)

**Mutation 1** — comment out the `config_derived_env_override_names()` blanking loop in
`_no_ambient_credential_the_code_reads` (reinstates the state *before* the review fix commit):

| test | result |
|---|---|
| `test_the_protective_orders_arm_switch_was_not_blanked_in_tests` | **FAILED** — `TBOT_PROTECTIVE_ORDERS_ENABLED='live-value-not-a-test-value'` leaked through |
| `test_a_dynamically_generated_env_override_name_was_not_blanked_in_tests` | **FAILED** — `TBOT_SUPABASE_URL` leaked through |
| `test_a_false_default_config_key_arms_from_an_inherited_dotenv` | **FAILED** — `source_google_news_enabled` armed `True` from an inherited `.env` |

**Mutation 2** — reinstate the *first, broken* version of the review fix: make
`config_derived_env_override_names()` return `frozenset(ENV_OVERRIDES)` unconditionally (blank
everything, not just the credential-shaped/false-default subset):

| test | result |
|---|---|
| `test_a_credential_shaped_config_key_stays_overridable_in_tests` | **FAILED** — `TBOT_COMMISSION_PER_CONTRACT` was swept into the blanked set |
| `tests/test_app.py::test_build_writes_the_operators_dotenv_into_the_process_environment` | **FAILED** — `build()`'s own `.env` line no longer reached `os.environ` (`assert '' == '0.65'`) |

This reproduces, exactly, the regression the commit message says was found and reverted during
this build's own development — good sign that the author's account matches what the code actually
does.

**Mutation 3** — reinstate the pre-F1 state entirely: comment out both the AST-scan loop and the
`KNOWN_UNSHAPED_CREDENTIAL_ALIASES` loop (keep only the config-derived-names loop, which is
`9690385`'s own addition and orthogonal to what `b6a8c3e` added):

| test | result |
|---|---|
| `test_a_test_could_spend_the_databento_budget` | **FAILED** |
| `test_a_test_could_read_the_real_paper_trading_keys` | **FAILED** |
| `test_a_new_credential_name_was_not_blanked_in_tests` | **FAILED** — the `KNOWN_UNSHAPED_CREDENTIAL_ALIASES` assertion caught it |
| `test_the_suite_could_write_to_the_production_mirror` | **passed** (did not fail — see Mutation 4) |

**Mutation 4** — investigating the one survivor above: additionally disabled the *pre-existing*
`_never_the_operators_database` fixture (which already, independently, blanks `SUPABASE_DB_URL`
and `SUPABASE_SERVICE_KEY` unconditionally — nothing this build added):

| test | result |
|---|---|
| `test_the_suite_could_write_to_the_production_mirror` | **FAILED** — `SUPABASE_DB_URL` leaked through once *both* fixtures were disabled |

**Conclusion on the one apparent survivor**: not decorative, not vacuous — it is a real assertion
that genuinely fails when nothing blanks the name. It is currently defended twice (the pre-existing
hand-written fixture *and* the new scan, which also finds `SUPABASE_DB_URL`/`SUPABASE_SERVICE_KEY`
by shape), so disabling only the new code doesn't expose a gap today. The author's own `b6a8c3e`
commit message says the same thing explicitly: *"for the production-mirror test, both it and the
pre-existing one [must be disabled]"* to make it fail. This is belt-and-suspenders coverage, not a
defect — if the hand-written fixture is ever deleted (e.g. as "redundant" cleanup), this test is
what would catch that the scan-based one still holds. **8 of 8 tests mutation-proven; 0
decorative.**

After every mutation, `tests/conftest.py` was restored from a byte-identical backup and confirmed
via `git diff --stat -- tests/conftest.py` / `git diff -- tests/conftest.py | wc -l` == 0 lines
before proceeding to the next one. Final state: clean.

## 3. Design match and requirement zero (switch OFF unchanged)

The design (F1) asks for exactly what's here: one autouse fixture, derived from a source scan (not
a hand list), keeping every existing blanking and its reason. Confirmed:
- `credential_shaped_env_names_read_under(SRC_TBOT)` is a genuine `ast.walk` over every `.py` file
  under `src/tbot`, cached with `functools.cache`, matched against the design's own listed shapes.
- Every existing fixture (`_agent_layer_off_unless_a_test_asks`, `_the_suite_never_reaches_a_real_
  venue`, `_no_ambient_webull_data`, `_no_inherited_production_webull_reader`,
  `_never_the_operators_database`, etc.) is untouched — `git diff bea9100 9690385 -- tests/conftest.py`
  is purely additive (`+183` lines, `0` deleted) in the body I read.
- `config_derived_env_override_names()` deliberately excludes ordinary override keys
  (`TBOT_COMMISSION_PER_CONTRACT` confirmed absent from its output at a REPL), matching the design's
  intent that `.env` still reaches non-credential, non-arm-switch settings through `build()`.

"Requirement zero" (off by default, switch OFF behaves exactly as before) does not apply in the
usual sense here: this build introduces no runtime feature switch. It only changes what a *test*
sees. There is no production code path for a switch to be off or on. I verified this is true by
diff, not by assumption: `git diff --stat bea9100 9690385` touches only the two files under
`tests/`.

## 4. Call path from `tbot.app:main` / Webull DATA credentials → order call

Not applicable to this build in the sense the harness template asks for a source-code trace: **no
file under `src/tbot` is part of this diff**, so no call path in the running application changed at
all. As a sanity check anyway (this invariant this group must not have broken, since it touched
nothing): grepped `src/tbot/data/webull_quotes.py` and `src/tbot/data/webull_chain.py` for any
`tbot.broker`/trade/order import — none found; `webull_chain.py`'s own module docstring states "no
`tbot.broker` import" as a design invariant. This build cannot have changed that, and didn't.

## 5. Ledger replay

Per the safety rules: the live ledger `~/.trading-bot/tbot.sqlite3` was opened **only** via
`sqlite3 "file:...?mode=ro" ".backup <copy>"` (a read-only connection issuing SQLite's own
`.backup`, which correctly folds in the WAL) into a scratch directory outside the worktree, exactly
once.

```
=== Step A: rebuild_portfolio directly against the copied ledger ===
loaded 53 fills from copied ledger
rebuild_portfolio ok: cash=$934.51 open_positions=0

=== Step B: build() against the copied ledger (data_dir isolated) ===
2026-09-24 21:49:47 ET INFO    no SUPABASE_DB_URL; running on local storage only
2026-09-24 21:49:47 ET INFO    no OPENROUTER_API_KEY; the agent layer stays off and the deterministic path decides
2026-09-24 21:49:47 ET INFO    replayed 50 fills from the ledger: cash $934.51, 0 open
2026-09-24 21:49:47 ET ERROR   replay skipped 3 cross-venue fill(s); ... reconcile by hand: ...
2026-09-24 21:49:47 ET ERROR   DESK HALTED AT BOOT: THIS DESK IS SHUT AND WILL NOT REOPEN BY ITSELF: no venue adapter here can retake the check. ...
build() ok: cash=$934.51 open_positions=0

RESULT: ok
```

`build()` was called with an explicit `env` dict (never `env=None`) so it never merged an ambient
`.env` — this worktree has no `.env` file at all (`git check-ignore -v .env` confirms `.gitignore`
excludes it, and `ls .env` found none), and the invoking shell had no credential-shaped variable
set (checked and printed a warning list at script start — the only hit was
`CLAUDE_CODE_MESSAGING_TOKEN`, a harness token, not a trading credential). `TBOT_DATA_DIR` pointed
at an isolated scratch directory holding only the copied `.sqlite3` file; `TBOT_ALLOW_WEBULL`,
`OPENROUTER_API_KEY`, the Webull DATA switches and `SUPABASE_*` were explicitly re-blanked in that
`env` dict as well, belt-and-suspenders.

Both `rebuild_portfolio` (called directly) and `build()` (which calls `rebuild_portfolio`
internally, at `app.py:5487`) completed without raising. `build()` reached a "DESK HALTED AT BOOT"
state — this is the pre-existing, already-documented cross-venue-fill guard (the ledger's own
2026-09-22 phantom-sell history this codebase's docstrings already describe) refusing to let an
unarmed simulator trade a book that describes real Webull-held lots. That is the guard working as
designed, not a crash, not a raise, and unrelated to this F1 change (F1 touches no `src/tbot`
file, so it cannot have caused or fixed this).

The copy and everything derived from it were deleted:
```
rm -rf <scratch>/replay_data
```
confirmed gone.

## 6. Notes / non-blocking observations

- `test_the_suite_could_write_to_the_production_mirror` currently duplicates coverage the
  pre-existing `_never_the_operators_database` fixture already provides (see Mutation 4). Not a
  defect — documented by the author, and it is exactly the test that would catch a future removal
  of that older fixture. No action needed.
- This group is unusually low-risk relative to most FU/WB/REST groups in this repo's history: it
  changes zero production code, so "requirement zero" and "trace the call path to an order call"
  are satisfied by the diff being empty outside `tests/`, not by behavioral reasoning about a
  switch.

## 7. Worktree hygiene

`git status --porcelain --ignored` at the end of this session shows only ignored cache directories
(`.pytest_cache/`, `.ruff_cache/`, `__pycache__/` under `scripts/` and various `src/tbot/*` and
`tests/`) and this notes file itself — no other file was left behind, no `.env` was touched, and
`tests/conftest.py` is byte-identical to `9690385`'s committed version (`git diff` empty).
