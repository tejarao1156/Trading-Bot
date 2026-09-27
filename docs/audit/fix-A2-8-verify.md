# Verification of fix group A2-8 (commit 5eff142)

Target: `survivors[83]` in `docs/audit/BLIND-RUN-A-2026-09-22.json`. It is a COSMETIC documentation mismatch in `src/tbot/compute/conviction.py` `chart_path`: the comment said "70 -> 0.50 rising to 90 -> 0.90", but the formula `min(0.90, 0.20 + |rsi-50|/50*0.90)` scores 0.56 at RSI 70 and 30, and reaches its 0.90 cap at RSI ~88.9.

Verifier: independent. I did not write the fix. I checked out 5eff142 detached in worktree `wf_b82cd86a-f33-61` and ran everything below myself. I did not rely on the author's commit message.

Note on location: this isolated agent is not permitted to write into the shared checkout. These notes were therefore written to the worktree copy, `.claude/worktrees/wf_b82cd86a-f33-61/docs/audit/fix-A2-8-verify.md`, and not to the requested `docs/audit/fix-A2-8-verify.md` in the main checkout. Move the file across if it belongs there.

## Summary

| check | result |
|---|---|
| Fix base (merge-base with `base_tsla`) | 617604c. `base_tsla` has since moved to e2471d5, so this branch is not rebased onto it. The merge must still run the regression. |
| Diff vs base | `src/tbot/compute/conviction.py`: comment only. 1 line removed, 4 added, no executable line changed. New file `tests/test_conviction_chart_strength_doc.py` (3 tests). |
| `ruff check src tests scripts` | All checks passed, exit 0 |
| Full suite (junitxml) | tests=3938 failures=0 errors=0 skipped=9. A separate count of `<testcase>` elements also gives 3938. |
| Tests added | 3 |
| Mutation-proven (fail with the defect reinstated) | 3 of 3 |
| Decorative | 0 |
| New `raise` statements | none |
| Live-ledger replay: `rebuild_portfolio`, then `build()` | ok / ok. Cash 957.75, realised -40.00, reserve 110.03. Matches live `/api/account` to the cent. |
| safe_to_merge | true |

## 1. Lint and suite

- **Interpreter:** `.venv/bin/python` (3.12).
  - Plain `import tbot` from the venv resolves to the MAIN checkout's `src` through the editable install.
  - Under pytest, `pyproject` sets `pythonpath = ["src", "."]`. A probe test run under pytest showed `tbot.compute.conviction` loaded from this worktree's `src`, so the suite and the mutations tested the fix's code.
- **Command:** `pytest -q -p no:randomly -p no:cacheprovider --junitxml=...`
- **Result:** the junit root reports 3938 tests, 0 failures, 0 errors and 9 skipped. The testcase element count agrees.
- **ruff:** clean.

## 2. Mutation testing

- **Method:** a script rewrote `src/tbot/compute/conviction.py` once per mutation. For each one it ran only `tests/test_conviction_chart_strength_doc.py` with junit output and read the pass/fail status of each case from the XML.
- **Restore:** the original bytes were written back in a `finally` block. The script printed `restored True`, and `git status --porcelain` was empty afterwards.

| mutation | at_rsi_70_matches_documented | cap_onset_matches_documented | comment_said_050_at_rsi_70_... |
|---|---|---|---|
| **M1: defect reinstated** (the old comment line put back verbatim) | FAIL | FAIL | FAIL |
| M2: code only, 0.20 -> 0.14 (comment left correct) | FAIL | FAIL | FAIL |
| M3: joint drift (code 0.14 and the comment rewritten to match) | pass | pass | FAIL |
| M4: the ramp comment deleted | FAIL | FAIL | FAIL |
| M5: code only, cap 0.90 -> 0.95 | pass | FAIL | FAIL |
| M6: RSI-absent default 0.50 -> 0.40 | pass | pass | FAIL |

- **The defect:** all three tests fail when it is reinstated (M1).
  - The named test `test_chart_strength_comment_said_050_at_rsi_70_where_the_code_scores_056` fails under M1.
  - Its two consistency companions also fail under M1.
- **The named test is not redundant.** It is the only test that catches M3 (the comment and the code drift together) and M6.
- **Deletion is guarded.** Deleting the comment (M4) fails every test, so a consistency check cannot pass vacuously.
- **Count:** 3 genuine guards and 0 decorative tests.
- **Author's claim:** the commit message says the earlier behaviour-pin test was decorative and was replaced. I confirmed that no test in the committed file passes under M1.

## 3. Call path from `tbot.app:main` to the fixed code

The fix changes no executable line, so runtime behaviour on this path cannot change. The path is recorded here for completeness.

**Main path:**

- `tbot.app:main` (app.py:4779)
- `build()` (app.py:4923)
- `Application` constructed with `propose=_make_proposer(config, dashboard, drive_log)` (app.py:4704)
- `_run_loop` / `_serve` (app.py:4961-4963)
- `_supervised` -> `app.run(max_cycles=...)` (app.py:5039)
- `Application.run` -> `run_once` (app.py:954)
- `self.engine.tick(at)` -> `self.propose(snapshot, clusters, result)` (engine.py:1242)
- the `propose` closure (app.py:3140)
- `rank_contracts(...)` (app.py:3506; decision.py:738)
- `score_contract(...)` (decision.py:773)
- `chart_path(regime)` (decision.py:588)
- `conviction.chart_path`, which holds the edited comment (conviction.py:300)

**Lab path:**

- `run_once` -> `_run_lab` (app.py:1336)
- `lab.run_cycle`
- `lab_signals`, which calls `chart_path(view.chart, cap=chart_cap)` (lab_signals.py:170) and `chart_path(view.chart)` (lab_signals.py:204)

**Other places the survivor named:**

- The survivor also cited `research/lab_signals.py:80`. At this commit that docstring states the formula itself and gives no numeric anchors, so it carries no wrong anchor. A grep of `src` and `scripts` for the old anchor text returned nothing.
- `lab_signals.py:241` mentions RSI 70 and 90 without stating scores.

**Upstream, downstream, restart and venue:**

- No writer, reader, persisted value or per-venue input is changed. The edit is a comment.
- The new test reads the comment through `inspect.getsource(chart_path)`. It runs only in the test suite and is never imported by the app.
- No `raise` was added, and no boot, replay, rebuild or write path is touched.

## 4. Live-ledger replay

**Setup**

- `~/.trading-bot/tbot.sqlite3` was opened `?mode=ro` and copied **once** into `<worktree>/replay_data/` with the sqlite backup API (120,610,816 bytes).
- `TBOT_DATA_DIR` pointed at the copy, and I asserted that `sqlite_path` resolved to it.
- `TBOT_ALLOW_WEBULL` and `OPENROUTER_API_KEY` were empty, and `app._WEBULL_ARMED_AT_START` was set to False.
- `socket.connect`, `connect_ex` and `create_connection` were blocked.
- The worktree has no `.env`.
- I asserted that `tbot.__file__` was inside this worktree.

**Results**

- **`rebuild_portfolio`: ok.** Cash 957.7500342, realised_pnl -40.00, reserve 110.0309.
- **`build()`: ok.** It logged "replayed 46 fills from the ledger: cash $957.75, 0 open". Engine portfolio cash was 957.7500342, and `close()` returned cleanly.
- **Expected ERROR lines.** "replay skipped 3 cross-venue fill(s)" and "DESK HALTED AT BOOT" also appeared. Both are expected with the venue disarmed, both were already recorded by earlier verifiers, and neither comes from this change.
- **Live comparison.** A read-only `curl http://127.0.0.1:8787/api/account` returned cash 957.7500341999998, reserve 110.0308971999998 and realised_pnl -40.00000000000004. The replay agrees to the cent.

**Cleanup**

- The ledger copy was deleted.

## 5. Hygiene

- **Worktree:** the ledger copy, `.ruff_cache`, the `__pycache__` directories and the scratch outputs were all deleted. Apart from this notes file, `git status --porcelain --ignored` in the worktree is empty at 5eff142.
- **Live bot:** it was not touched, apart from the one read-only GET.
- **Orders:** none were placed, cancelled, amended or previewed.
- **Git:** no branch was moved and nothing was merged or pushed.

## Verdict

**safe_to_merge: true.**

- The change is a comment plus three mutation-proven tests.
- Lint and the full suite are green.
- The production-ledger replay boots and matches the live book to the cent.
- **Merge caveat:** the fix base is 617604c, not the current `base_tsla` (e2471d5). The one-at-a-time merge must re-run the full suite after merging.
