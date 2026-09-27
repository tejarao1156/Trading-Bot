# Independent verification: fix group REST-8

Commit verified: `0f8d80e9aee4971313b28c4ba9dc07d1c0c89c6d`
"Two risk-rule tests could not fail: R15's order debit and R3's short-leg exemption"
Claims to fix survivors [56, 57] (findings TI-7, TI-8) in `docs/audit/BLIND-RUN-REST.json`.
Parent: `bdfe5db` (Merge fix W4-8, itself independently verified).

Verifier worktree: `.claude/worktrees/wf_d2116be0-de7-34`, `git checkout --detach` onto
the commit above. Diff touches exactly one file, `tests/test_risk_rules.py`
(63 insertions, 4 deletions); no `src/` change. Confirmed with `git show --stat`.

## 1. ruff + full suite

- `ruff check src tests scripts` → **All checks passed!**
- Full suite, `.venv/bin/python -m pytest -q -p no:randomly --junitxml=...`:
  **4511 tests, 0 failures, 0 errors, 9 skipped.** (junit `testsuite` attrs:
  `errors="0" failures="0" skipped="9" tests="4511"`, time 399.8s). Machine was
  under heavy concurrent load from ~20 other pytest processes belonging to
  sibling verifier agents; run took ~6m40s wall clock but completed clean.

## 2. Mutation-proof, run independently (not trusting the commit's own log)

Confirmed both guarded lines in `src/tbot/risk/rules.py` match exactly what
the commit's docstrings describe, before mutating:

- R15 (line 636): `if deployed + intent.net_debit > ctx.account.equity * max_total:`
- R3 (line 246): `if not leg.is_short and mid < min_prem:`

**R15 mutant** — `deployed + intent.net_debit > ...` → `deployed > ...`:
- New test `test_r15_ignoring_the_arriving_orders_debit_lets_it_push_past_the_ceiling`
  → **FAILS**: `AssertionError: R15 let a $142 order through $100 of headroom
  under a 95% ceiling; got ['R16']` — reason_codes had only R16, exactly as the
  commit claims.
- Old test `test_r15_caps_total_deployed_capital` → **still PASSES** with the
  mutant in place, confirming it is genuinely blind to this defect (the 88%
  case).
- Restored via file backup; `git status --porcelain` / `git diff --stat` on
  `rules.py` clean afterward — no residual mutation.

**R3 mutant** — `if not leg.is_short and mid < min_prem:` → `if mid < min_prem:`:
- New test `test_r3_premium_floor_on_the_short_leg_would_refuse_every_wide_debit_spread`
  → **FAILS**: `AssertionError: R3 refused a spread whose only sub-floor leg is
  the short one: Verdict(rule='R3', passed=False, detail='TSLA260918C00400000
  premium $0.30 below $0.50')`.
- Ran the rest of the R3 tests plus `test_a_clean_wide_debit_spread_passes`
  together (`-k "r3 or test_a_clean_wide_debit_spread_passes"`, 7 selected) →
  6 pass, only the new test fails. Matches the commit's claim exactly.
- Restored via file backup; clean `git diff --stat` afterward.

**Verdict on tests added**: 2 of 2 are genuinely mutation-proven (fail with the
defect reinstated, pass on the clean tree). 0 decorative.

Also ran `tests/test_risk_rules.py` alone on the clean (restored) tree after
both mutation runs: **84 passed** — confirms the restore left no residue and
the file's own suite is internally consistent.

## 3. Call path traced, entry point to guarded code

- `tbot.app:main` (line 5071) → builds the desk, constructs `Engine(...)`
  around line 4969 in `app.py` (broker selection, portfolio, config, etc.).
- The per-cycle loop calls `self.engine.tick(now)` (`app.py:1101`).
- `Engine.tick` (`engine.py:860`) proposes candidates, then for each one
  (`engine.py:1361`) builds a fresh `RuleContext` via `self._rule_context(...)`
  and calls `decision = evaluate(intent, ctx)`.
- `evaluate` (`rules.py`) walks `RULES`, which includes both
  `r15_concurrent_exposure` (line 621, the guarded rule for TI-7) and
  `r3_liquidity_gate` (line 215, the guarded rule for TI-8).
- `RuleContext.account` comes from `Engine._account_state` (`engine.py:4240`),
  which computes `equity = self.portfolio.float_equity(marks)` and
  `cash = self.portfolio.float_cash` fresh every candidate — confirmed this
  matches the commit's "writer" claim, and its docstring explicitly says R15
  and R2 read `equity - cash` as exposure.
- Confirmed no other rule or code path was touched: `git show --stat` shows
  only the one test file changed.

This is a test-only commit; the call path exists because the *rule* (already
in `src/`) is live, not because this commit changed reachability. The change
here only makes the existing tests capable of catching a regression in that
already-live code.

## 4. Ledger replay (boot / replay path)

- Copied the live ledger **once**, read-only source, via
  `sqlite3 "file:$HOME/.trading-bot/tbot.sqlite3?mode=ro" ".backup '<scratch>/tbot.sqlite3'"`
  into a scratch dir outside the repo.
- `rebuild_portfolio(conn, starting_cash=5000.0)` → **ok**, no exception:
  `replayed 46 fills from the ledger: cash $957.75, 0 open`. It logged (not
  raised) `ERROR replay skipped 3 cross-venue fill(s)` for the known
  2026-09-22 phantom-sell history (`VenueMismatch` caught inside
  `rebuild_portfolio`, per its own documented behaviour) — this is
  pre-existing, correctly-guarded degraded-mode logging, not a new raise, and
  not something this commit touches (no `src/` change).
- `tbot.app.build(env=...)` pointed at the same copied ledger (`TBOT_DATA_DIR`
  / `TBOT_SQLITE_PATH`) → **ok**, no exception. Logged `DESK HALTED AT BOOT`
  (the documented degraded mode for a ledger whose fills belong to a real
  venue when no venue adapter is armed) and returned a built `Application`
  with `engine.cycles=0`. No traceback anywhere in stdout/stderr.
- **Boot replay on the ledger copy: ok.** Consistent with the prompt's
  near-miss warning being inapplicable here (test-only diff, no new raise, no
  `src/` change to any boot or replay path).
- Deleted the copied ledger directory immediately after
  (`rm -rf <scratch>/ledger_replay`); confirmed gone.

## 5. Worktree hygiene

- `git status --porcelain --ignored` in the verifier worktree at the end shows
  only `!!` (git-ignored) cache directories (`.pytest_cache/`, `.ruff_cache/`,
  `__pycache__/` under `src`/`tests`/`scripts`). No stray tracked or untracked
  file remains.
- Live bot (`launchd ai.wybe.tbot`, port 8787) was never touched: no curl, no
  order action, no `.env`/plist edit. Live ledger was opened only via a
  `mode=ro` URI for a single `.backup`, and the copy was deleted before
  finishing.

## Verdict

**safe_to_merge = true.**

- ruff clean, full suite 4511/4511 green (0 failures, 0 errors).
- Both new tests are mutation-proven in both directions (fail on defect,
  pass on clean code) by an independent re-run, not by trusting the commit's
  own log.
- Call path from `tbot.app:main` to the two guarded rules confirmed live.
- No `src/` change; nothing new introduced on the boot or replay path. Ledger
  replay (`rebuild_portfolio` + `build()`) against a real copy of the live
  ledger completed with no raise.
- Worktree left clean; live bot and live ledger untouched beyond one read-only
  backup, since deleted.
