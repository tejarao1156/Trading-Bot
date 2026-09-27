# Fix A2-12: independent verification

- **Commit verified:** `dae799451f700c3cc7051a01dd71ac735da2eb58`, "Test the signal desk's order of consideration by running propose, not by copying it".
- **Parent:** `617604c`.
- **Claims to fix:** `survivors[53]` of `docs/audit/BLIND-RUN-A-2026-09-22.json`. That survivor is a decorative-test gap on the proposer's two sort sites. No test executed the `signal_desk_intents` sort, and a cost-first key survived the full suite.
- **Verifier:** independent. I did not write this fix. Everything below is from running the code. I did not rely on the author's report.
- **Where this file is:** the worktree copy. The harness blocked writes to the shared checkout's `docs/audit/fix-A2-12-verify.md`, so the notes are at `.claude/worktrees/wf_b82cd86a-f33-53/docs/audit/fix-A2-12-verify.md`.

## Verdict

**SAFE TO MERGE.** Blocking issues open: 0.

## Summary

| Check | Result |
|---|---|
| Scope of the change | Tests only. One new file, `tests/test_the_signal_desk_sort_is_executed_not_reimplemented.py`, 200 lines. `src/` is untouched. |
| `ruff check src tests scripts` | Passed |
| Full suite (junitxml) | 3941 tests, 0 failures, 0 errors, 9 skipped (one of them an xfail). 178 s. |
| New test cases | 6 (5 functions, one parametrised ×2). All 6 ran and passed in the full run. |
| Mutation-proven | 6 of 6 |
| Decorative | 0 |
| New `raise` statements | None. No `src/` change, so no boot or replay path is affected. |
| Live-ledger replay | `rebuild_portfolio` OK, `build()` OK. Cash matches live `/api/account` to the cent. |
| Also checked against `base_tsla` (`820fe21`) | The new tests pass there too, and the kill matrix is identical. |

## 1. Lint and full suite

- **Command,** run from the worktree: `.venv/bin/python -m pytest -q -p no:randomly -p no:cacheprovider --junitxml=...`
- **How pytest imports the code:** `pyproject.toml` sets `pythonpath = ["src", "."]`, so pytest imports the worktree's `src` and not the main checkout's editable install.
  - Plain `python -c "import tbot"` resolves to the main checkout.
- **Counts,** parsed from the junitxml by iterating every `testcase`. The count agrees with the suite attributes: tests=3941, failures=0, errors=0, skipped=9.
- **pytest-randomly** is not installed in this venv, so `-p no:randomly` changes nothing.
- **Order independence:** the new file also passes when run on its own and as a `-k` subset.
- **Lint:** `ruff check src tests scripts` printed "All checks passed!"

## 2. Mutation proof

### Method

- Mutations ran in a **sandbox copy** of `src/`, `tests/`, `scripts/` and `pyproject.toml` inside the worktree (`_vsb/`, since deleted). The real tree was never edited.
- Each mutation is an exact string replacement in `src/tbot/app.py`, asserted to match exactly once.
- For each mutation:
  1. Run the new file and `tests/test_rank_by_expectancy.py`.
  2. Parse the junitxml.
  3. Restore `app.py`.
- At the end, the file is asserted byte-identical to the original.
- **Baseline:** all 6 new cases pass, and all 7 cases of `test_rank_by_expectancy.py` pass.

The two sort sites:

- **FIRST** is `app.py:3434-3435`: `signal_desk_intents.sort(key=lambda i: (_hit_rate_needed(i), _round_trip_cost(i)))`
- **FINAL** is `app.py:3718`: `intents.sort(key=lambda i: (_hit_rate_needed(i), _round_trip_cost(i)))`

### Mutations and which new cases fail

| # | Mutation | New cases that FAIL |
|---|---|---|
| M1 | FIRST key → `(_round_trip_cost, _hit_rate_needed)` (cost first) | T1, T3, T5[order0], T5[order1] |
| M2 | FIRST sort deleted | T1, T2, T3, T5[order0] |
| M3 | Both keys cost first. **This is exactly the audit's surviving mutation.** | T1, T3, T4, T5[order0], T5[order1] |
| M4 | FINAL key only → cost first | T4 |
| M5 | FINAL sort deleted | T4 |
| M6 | FIRST key → delta descending (requirement zero, the other direction) | T2, T3 |
| M7 | `_hit_rate_needed` returns `0.0` for a missing delta (unknown treated as the favourable value) | T3 |
| M8 | FIRST key drops the `_round_trip_cost` tie-break | T3 |
| M9 | FIRST sort reversed | T1, T2, T3, T5[order0], T5[order1] |

Test names used in the table:

- **T1:** `test_on_a_no_thesis_cycle_the_desk_offers_the_live_contract_first`
- **T2:** `test_a_high_delta_contract_that_costs_too_much_is_not_offered_first`
- **T3:** `test_a_desk_candidate_with_no_delta_is_offered_last_not_first`
- **T4:** `test_on_a_news_cycle_the_final_sort_offers_the_live_desk_contract_first`
- **T5:** `test_the_early_return_order_does_not_depend_on_the_order_the_desk_lists[order0|order1]`

### What the matrix shows

- **Every one of the 6 new cases fails under at least one mutation of the defect it names.** 6 genuine, 0 decorative.
- **T4 is killed by M4 and M5 even though FIRST is intact.** Its `_Unsorted` list subclass does defeat the first sort, so the final sort is guarded on its own. That was the gap the second audit voter found at `app.py:3641` (now 3718).
- **T2 is the "both directions" test.** It is killed by a delta-first key (M6) and passes under cost-first. So the fix does not simply swap one bad key for another.
- **T5[order1] is not killed by deleting the sort (M2).** Its input is already in the right order, so by design only an inverted key catches it. It is still killed by M1, M3 and M9, so it is not decorative. Deletion is caught by its sibling T5[order0] and by T1.
- **Every case in `tests/test_rank_by_expectancy.py` stayed green under all nine mutations,** including M7. That confirms the audit's point that the old file does not guard the ordering.
  - Its `test_a_contract_with_no_delta_sorts_last_not_first` greps for text that M7 leaves in place.
  - The new T3 now covers that behaviour by execution.
  - This is outside this group's diff. I note it for the record; it does not block.

### Re-run on `base_tsla`

- `base_tsla` has moved since the parent. `820fe21` adds the M1-1 and A3-6 merges, which touch `polarity.py`, `confidence.py` and `opening_drive.py`.
- T4 drives a news story through polarity, so I overlaid the 7 files that differ between `617604c` and `base_tsla` onto the sandbox and re-ran.
- **Result:**
  - The new file, `test_polarity_reads_what_the_headline_says.py` and `test_entry_selection.py` all pass: 71 cases.
  - The full M1–M9 matrix produced the identical kill pattern.
  - T4's premise (`state.signals_at is not None`, meaning the news path reaches the final sort) still holds on `base_tsla`.

## 3. Call path from `tbot.app:main` to the guarded code

1. `tbot.app:main` (`app.py:4779`) calls `build()` (`app.py:4923`).
2. `build()` constructs the Engine with `propose=_make_proposer(config, dashboard, drive_log)` (`app.py:4704`).
3. The `--serve` path runs a worker thread: `run()` → `app.run()` (`app.py:1243`). It loops over `run_once()` (`app.py:954`).
   - The `--once` path calls `app.run_once()` directly (`app.py:4958`).
4. `run_once` calls `self.engine.tick(at)` (`app.py:1057`).
5. `Engine.tick` (`engine.py:797`) calls `intents = self.propose(snapshot, clusters, result)` inside `try/except` (`engine.py:1242`).
   - It then walks `intents` in order (`engine.py:1259`, `for n, intent in enumerate(intents)`), so the order decides which intent is offered to the one open slot first.
6. `propose()` (`app.py:3140`) has two sort sites:
   - **FIRST** (`app.py:3434`) orders the desk's intents. On the three early returns (`app.py:3443`, `3476`, `3497`) it alone decides their order.
   - **FINAL** (`app.py:3718`) orders news intents and desk intents together on the full news path.

The tests call the real closure returned by `_make_proposer`. They inject candidates only at `app.propose_signal_desk`, which is the name `propose` looks up. So the real sort code runs.

## 4. Upstream and downstream

- **Writer and cycle:** `propose_signal_desk` produces the input, once per engine tick, inside `propose`.
- **Reader and where it is visible:** `Engine.tick` reads the output in order, on every cycle. Downstream it shows up as `result.candidates` and as the orders and rejections on the dashboard.
- **Across a restart:** the sort is stateless. The change is tests only, so nothing persists and nothing replays differently.
- **Which venue is asking:** not applicable. The ordering is venue-independent, and the change touches no venue-specific code.
- **New raises:** none. The diff has no `src/` line, so no boot, replay or live stage can gain a raise.

## 5. Live-ledger replay

### How the replay was run

- `~/.trading-bot/tbot.sqlite3` was opened `mode=ro` and copied **once** into the worktree with the sqlite backup API. The copy was 120,426,496 bytes.
- Environment for the run:
  - `TBOT_DATA_DIR` and `TBOT_SQLITE_PATH` pointed at the copy.
  - `TBOT_ALLOW_WEBULL` and `OPENROUTER_API_KEY` were set present-but-empty.
  - `app._WEBULL_ARMED_AT_START` was forced to `False`.
  - The working directory was the worktree, which has no `.env`.
- `tbot` was asserted to import from the worktree's `src`.
- `socket.connect` and `create_connection` were blocked. **0 connection attempts** were recorded.

### Results

- **`rebuild_portfolio`: OK.** Cash 957.7500341999998.
- **`build()`: OK.**
  - The log says "replayed 46 fills from the ledger: cash $957.75, 0 open".
  - Two messages appeared that were already there before this change, and neither involves it:
    - "replay skipped 3 cross-venue fill(s)"
    - "DESK HALTED AT BOOT", which is expected with the venue disarmed.
- **The book matches the live bot to the cent.** A read-only `curl http://127.0.0.1:8787/api/account` returned cash 957.7500341999998, float_equity 847.719137 and open_positions 0.
- **Cleanup:** the copy and its side files (`_ledger_copy/`) were deleted.
- **Overall replay result: ok.**

## 6. Hygiene

- The live bot was not restarted, stopped or reconfigured. No order was placed, cancelled, amended or previewed. `.env` and the plist were not touched.
- I deleted the sandbox copy (`_vsb/`), the ledger copy, `__pycache__` and `.ruff_cache`.
- The worktree is at `dae7994`, detached, with no edits to tracked files. The only untracked path is this notes file.
- My scratch scripts were removed.
- The shared scratchpad also held a `replay.py` that another session rewrote during this run. It is theirs and I left it in place.
