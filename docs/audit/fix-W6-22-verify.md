# Independent verification — fix group W6-22

Commit under review: `4394175` ("Fix W6-22 review: stop crediting config
divergence to the wrong mechanism"), on top of parent `b49f14c` ("Fix W6-22:
effective_config credited a TBOT_* pin or a prod ceiling clamp to the
cache"). Both are confined to `scripts/validate_requirements.py` and
`tests/test_validate_requirements.py`. Verified by running the code, not by
reading the author's report. `git checkout --detach 4394175` in my own
worktree; worktree left clean afterward (`git status --porcelain --ignored`
shows only the standard git-ignored cache directories).

## 1. ruff and full suite (real numbers, from `--junitxml`)

- `ruff check src tests scripts` → **All checks passed.**
- Full suite, `python -m pytest -q -p no:randomly --junitxml=...`:
  parsed the XML directly (`testsuite tests="5584" failures="0" errors="0"
  skipped="10"`, and grep confirmed zero `<failure>`/`<error>` elements
  anywhere in the file — not just the summary line). **5584 passed, 0
  failed, 0 errors, 10 skipped.** Matches the author's claimed numbers.

## 2. Mutation-proof of the three new regression tests

All three tests live in `tests/test_validate_requirements.py` and exercise
`scripts/validate_requirements.py::effective_config` /
`_env_with_dotenv`:

- `test_a_relations_refusal_on_paper_is_not_credited_to_a_prod_ceiling_clamp`
- `test_a_tbot_pin_set_only_in_dot_env_was_invisible_to_effective_config`
- `test_env_with_dotenv_reads_dot_env_without_leaking_it_into_os_environ`

Procedure: copied the post-fix `scripts/validate_requirements.py` aside,
overwrote the working file with the pre-fix version from parent commit
`b49f14c` (`git show b49f14c:scripts/validate_requirements.py`), ran the
three tests, then restored the post-fix file from the saved copy (verified
`git status --porcelain` was clean after, i.e. byte-identical restore — no
`git checkout` needed since I never touched the index).

Result with the defect reinstated: **all three tests genuinely FAIL**, each
for the reason the commit message claims:

- `test_a_relations_refusal_on_paper_...`: FAILED (pre-fix code has no
  `RELATIONS`-vs-`PROD_CEILINGS` distinguishing path at all, so the
  `single_leg_delta_min`/`max` divergence would have been mislabelled).
- `test_a_tbot_pin_set_only_in_dot_env_...`: `AssertionError: the bot runs
  at the .env pin (42.0), not the cache's 999.0, but effective_config
  reported 999.0` — the pre-fix code never merges `.env`, exactly the
  claimed defect.
- `test_env_with_dotenv_reads_dot_env_...`: `AttributeError: module
  'validate_requirements' has no attribute '_env_with_dotenv'` — the
  helper does not exist pre-fix.

After restoring the post-fix file, all three pass again (3 passed, 0
failed). **3 of 3 new tests are genuinely mutation-proven regression
guards; 0 decorative.**

## 3. Call-path trace from `tbot.app:main`

`grep -rn "validate_requirements" --include=*.py --include=*.plist
--include=*.sh --include=*.toml --include=*.cfg .` (whole worktree) returns
only the script itself, its own test file, and one comment-only mention in
`tests/test_protective_probe.py` (`` ``test_validate_requirements`` does it
this way`` — prose, not an import). `grep -rn "validate_requirements"
src/` is empty. `grep -n "^def main" src/tbot/app.py` finds `main` at
line 5370; nothing in `src/tbot/app.py` or anywhere under `src/tbot/`
imports `scripts.validate_requirements` or its module. The script is a
standalone operator/CI diagnostic invoked by a human or CI, not by the
running bot. **Confirmed: this change cannot reach `tbot.app:main`, boot,
or replay.** This matters given tonight's near-miss (a raise that escaped
`rebuild_portfolio` at boot) — but this fix has no path there to escape
from.

## 4. Live ledger replay (`rebuild_portfolio` then `build()`)

Copied `~/.trading-bot/tbot.sqlite3` (opened read-only as the source) ONCE
into my worktree's scratch area, then ran a script that inserted the
worktree's own `src` onto `sys.path` (matching `pyproject.toml`'s
`pythonpath = ["src", "."]`, confirmed this resolves to the worktree copy,
not the shared `.venv`'s editable-install path, by checking `tbot.__file__`
under both a bare `python -c` and the `sys.path`-primed script) and pointed
`TBOT_DATA_DIR` at the copy:

- Phase 1, `rebuild_portfolio(conn, 1000.0)` (pure replay, no `fills=`
  override so it reads the ledger itself): **OK** — `cash=934.51`,
  `positions=15`, no exception.
- Phase 2, `tbot.app.build(env=..., read_only=True)`: **OK** — returned an
  `Application` instance, no traceback. The log shows the real desk-safety
  path firing as designed: 50 fills replayed from the ledger
  (`cash $934.51, 0 open` at the raw replay step), 3 cross-venue fills
  correctly refused and reported for manual reconciliation (simulator
  fills against a book the ledger says is held at Webull), and the desk
  halting at boot because no venue adapter was armed in this read-only
  replay environment — exactly the documented, tested behavior of
  `_desk_broker`, not a crash. `close()` on the built `Application` also
  succeeded.
- Deleted the copied ledger and the replay script immediately after
  (`rm -rf` the scratch ledger dir); confirmed it no longer exists.

**Replay: ok.** No new exception anywhere in either phase — the near-miss
pattern (a raise escaping `rebuild_portfolio` at boot) does not recur here,
consistent with §3: this fix touches no file on that call path.

## 5. Verdict

- ruff clean, full suite 5584/0/0/10 (real numbers, parsed from XML).
- All 3 new tests are mutation-proven (fail on reinstated defect, pass on
  restore) — 0 decorative.
- Call path traced: `scripts/validate_requirements.py` is unreachable from
  `tbot.app:main`; confined to an operator/CI diagnostic tool.
- Live-ledger replay (`rebuild_portfolio` + `build()`) succeeded with no
  exception; ledger copy deleted afterward.
- Worktree left clean (`git status --porcelain --ignored` shows only
  standard ignored cache dirs).

**safe_to_merge = true**
