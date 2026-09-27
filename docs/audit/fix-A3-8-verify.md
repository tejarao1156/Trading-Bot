# Independent verification of fix group A3-8 (commit bad4c5a)

Target: `docs/audit/BLIND-RUN-A-2026-09-22.json`, survivors[55]. This is a
decorative-test finding. In `measured_quote_candidates` (src/tbot/app.py) the
ranked group and the blocked-by-unknown-OI group are interleaved. Replacing
that interleave with concatenation passed the whole suite.

Verifier worktree: `.claude/worktrees/wf_23c05409-b7f-33`, HEAD detached at bad4c5a.
The range verified is 617604c..bad4c5a (two commits, d0c8d67 and bad4c5a).

**Where this file is.** It was meant for the main checkout's `docs/audit/`, but
the harness refuses writes outside this agent's worktree. It therefore lives at
the same relative path inside the worktree.

## Summary

| check | result |
|---|---|
| Files changed | `tests/test_the_quote_overlay_is_reached_from_the_cycle.py` only (+111/-3). **No production source changed.** |
| ruff check src tests scripts | "All checks passed!", rc 0 |
| Full suite (junitxml) | **tests=3937, failures=0, errors=0, skipped=9**. The `<testcase>` count is also 3937, with 0 failure and 0 error elements. pytest rc 0 |
| Tests added or rewritten by the fix | 3 |
| Mutation-proven (each fails on the defect it is named for) | **3** |
| Decorative | **0** |
| Call path main to fixed code | traced, see section 3 |
| Live-ledger replay: rebuild_portfolio, then build() | **ok / ok**, and it matches the live /api/account to the cent |
| New `raise` statements | none (no source change) |
| **safe_to_merge** | **true** |

## 1. Lint and suite

- **ruff:** `.venv/bin/python -m ruff check src tests scripts` printed "All checks passed!" and exited 0.
- **Suite command:** `pytest -q -p no:randomly -p no:cacheprovider --junitxml=<scratchpad>/full.xml tests`, with cwd set to the worktree. The `pyproject` `pythonpath = ["src", "."]` puts the worktree's own `src` first.
- **Suite result:** exit code 0.
  - The junit root reports tests=3937, failures=0, errors=0, skipped=9.
  - Both new test names are present in the XML.
- **XML ownership check.** The scratchpad is shared with other sessions, and one of them also writes a file called `full.xml`. I therefore checked that this XML is mine:
  - Its `timestamp` is 2026-09-23T04:12:32-05:00.
  - My pytest process (PID 7482) started at 04:12:31.
  - It contains the two tests that exist only in this commit.
- **Consistency:** the numbers match the author's claim (3,937 / 0 / 0 / 9). I counted them myself from the XML rather than taking them from the commit message.

## 2. Mutation testing

**Method**

- `src` and `tests` were copied to a scratch directory, and each mutation was applied to the copy of `src/tbot/app.py`. This kept the full suite running in the worktree undisturbed.
- For each mutation I ran the four candidate-list tests with junit output and recorded the result for each test. The copy was then restored, and the scratch directory was deleted afterwards.
- The results change from one mutation to the next, which proves pytest imported the mutated copy.

**Results**

In the table, F means the test failed and P means it passed.

| mutation (at app.py:2427-2432) | covers_both (rewritten) | concatenating_...starves (new) | crowded_blocked_...slots (new) | open_position (untouched) |
|---|---|---|---|---|
| baseline (the code as committed) | P | P | P | P |
| `for q in a + b` (the survivor's defect) | **F** | **F** | P | P |
| `for q in b + a` | **F** | **F** | **F** | P |
| `for q in sorted(a + b, key=near)` | **F** | **F** | P | P |
| blocked-first interleave | **F** | **F** | **F** | P |
| group 3 dropped (`b` never taken) | **F** | **F** | **F** | P |
| groups left unsorted (`a, b = list(ranked), list(blocked)`) | P | P | P | P |

**Per test**

- `test_the_candidate_list_covers_both_what_is_ranked_and_what_is_blocked` (rewritten).
  - Before this fix it passed under `a + b`; that was the survivor.
  - It now fails under the reinstated defect `a + b` and under every other ordering mutation. **Genuine.**
- `test_concatenating_ranked_before_blocked_starves_every_unknown_open_interest_row` (new). The book has 25 ranked rows and 1 blocked row, with limit 20.
  - It fails under `a + b`, which is the mistake it is named after.
  - It also fails under the other ordering mutations. **Genuine.**
- `test_a_crowded_blocked_group_does_not_take_the_slots_of_contracts_that_pass` (new). The book has 2 ranked rows and 25 blocked rows, with limit 20.
  - It is named for the opposite mistake: the blocked group put first. It fails under `b + a` and under the blocked-first interleave. **Genuine.**
  - It passes under `a + b` and `sorted(a + b)`. That is correct, because those orderings favour the ranked group and so cannot starve it.
  - This is the requirement-zero direction: a guard that over-corrects would starve the contracts that are about to be priced.

**Counts**

- 3 tests were touched by the fix, 3 are mutation-proven and 0 are decorative.
- Requirement zero is guarded in both directions: blocked rows are not starved, and ranked rows are not starved.

**Out of scope, not blocking**

- The "groups left unsorted" mutation passes every test.
- The docstring's promise that rows are "ranked inside each group by distance from spot" is therefore not pinned by a test that changes outcome. `_crowded_book` builds its quotes already in distance order.
- That promise is a different property from survivors[55], which is about the interleave versus concatenation. It is recorded here only so it is not lost. It is not a defect in this fix.

## 3. Call path from `tbot.app:main` to the fixed code

1. `main()` (app.py:4779) calls `app = build()` (about line 4842).
2. From there the path continues through `_run_loop()` (5057) or `_serve()`, then the supervisor, then `Application.run_once()` (954).
3. `run_once()` calls `self.engine.tick(at)` (1057).
4. `Engine.tick` (engine.py:797) calls `self.fetch_chain(now)` (engine.py:828). That call sits inside try/except, which records `chain:` errors, so a cycle never raises.
5. `fetch_chain` is wired as `fetch_chain=get_chain` in `build()` (app.py:4703).
6. `get_chain` (4450) calls `_measure_quotes(selection.snapshot)` (4533).
7. `_measure_quotes` (4387) calls `measured_quote_candidates(snap, config=..., cap=affordable_cap(...), asof=market_date(snap.snapshot_ts), held=...)` (4412). The result feeds `measured_quotes.overlays(symbols)` and then `apply_quote_overlay`.
   - This call is guarded: it returns early when `measured_quotes is None`, and it has a `try/except Exception` that returns the router's snapshot unchanged.

`measured_quote_candidates` has no other caller in `src`.

**Upstream and downstream**

- **Writer:** the chain router's snapshot, once per cycle through `engine.fetch_chain`.
- **Reader:** `WebullQuotes.overlays`, then the overlaid snapshot that `_publish` stores, then the dashboard's data-accuracy panel. The overlay report goes to the log.
- **Across a restart:** nothing is persisted. The list is recomputed deterministically from each cycle's book.
- **Venue:** the list is sized to the stamping source's cap of 20 symbols.

Because no production code changed, none of this behaviour changed. The fix only adds tests.

## 4. Live-ledger replay

**Setup**

- `~/.trading-bot/tbot.sqlite3` was opened with `?mode=ro` and copied **once** with the sqlite backup API into `<worktree>/replay_data/` (120,426,496 bytes).
- `TBOT_DATA_DIR` pointed at the copy, and the harness asserted that `load_config()["sqlite_path"]` resolved to it.
- `TBOT_ALLOW_WEBULL` and `OPENROUTER_API_KEY` were set to empty, and `app._WEBULL_ARMED_AT_START` was set to False.
- `socket.connect` and `create_connection` were blocked.
- The harness asserted that `tbot.__file__` is inside this worktree.
- The worktree has no `.env`.

**Results**

- **`rebuild_portfolio`: OK.** Cash 957.7500341999998, realised -40.00000000000004.
- **`build()`: OK.** It logged "replayed 46 fills from the ledger: cash $957.75, 0 open". Portfolio cash is 957.7500341999998.
  - It also logged two ERROR lines: "replay skipped 3 cross-venue fill(s)" and "DESK HALTED AT BOOT", the second because no venue adapter is armed.
  - The previous verifiers (A-3, A3-6) recorded the same messages. The halt is expected with the venue disarmed, and neither message comes from this change.
- **It matches the live bot.** A read-only `curl http://127.0.0.1:8787/api/account` returned cash 957.7500341999998, realised_pnl -40.00000000000004 and reserve 110.03. These agree with the replay to the cent.

**Where the replay wrote, and cleanup**

- The replay's writes (`mirror_queue.db`, `trials.json`) landed in the copy's directory, not in `~/.trading-bot`.
- The live `checkpoint.json` mtimes advance every minute, which is the bot's own cycle.
- `replay_data/` was **deleted** immediately after the run.

## 5. Hygiene

- The worktree source was never edited. Mutations ran on a scratch copy, which was then deleted.
- `.ruff_cache` and every `__pycache__` created by the runs were removed.
- `git status --porcelain --ignored` shows only this notes file.
- HEAD is still detached at bad4c5a, and no branch was moved.
- I deleted my own scratchpad files (the replay harness and the mutation copy).
- Some scratchpad file names (`suite.sh`, `mutate.py`, `full.log`, `full.xml`) were overwritten or reused by other concurrent sessions during this run. They were left in place, because another process holds `full.log` open.
- No order was placed, cancelled, amended or previewed. The live bot was not restarted or reconfigured, and `.env` and the plists were not touched.
