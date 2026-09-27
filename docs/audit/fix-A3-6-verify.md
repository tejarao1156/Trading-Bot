# Fix A3-6: independent verification

- **Commit under test:** `642c3e18c359a7c6cf4ba76fb7841f7396f92218` ("Unknown news timing passed silently as unscheduled; the reading now states it"). Its parent is `617604c`, which is `base_tsla`.
- **What it claims to fix:** `docs/audit/BLIND-RUN-A-2026-09-22.json` survivors[80]. That entry is compute-decide, unknown-as-zero, at `src/tbot/compute/confidence.py:630-644`, final severity COSMETIC.
- **Who verified it:** an independent agent in its own detached worktree. Every number below comes from commands run there, not from the author's report.
- **Diff:** 2 files, +104 lines.
  - `src/tbot/compute/confidence.py`: +18 lines, one `if timing == Timing.UNKNOWN: reasons.append(...)` block in `explain`.
  - `tests/test_unknown_timing_passed_silently_as_unscheduled.py`: a new file, +86 lines.

Note on location: the harness asked for these notes at the shared checkout's `docs/audit/fix-A3-6-verify.md`. This agent's worktree isolation refused writes outside the worktree, so the notes are at the same relative path inside the worktree: `.claude/worktrees/wf_23c05409-b7f-24/docs/audit/fix-A3-6-verify.md`.

## Verdict

| check | result |
|---|---|
| `ruff check src tests scripts` | **All checks passed** (exit 0) |
| Full suite, counted from `--junitxml` | **3,949 tests, 0 failures, 0 errors, 9 skipped** (212.9 s, `-p no:randomly`) |
| Mutation proof of the added tests | **All 4 test functions (14 of 14 parametrised cases) fail under at least one targeted mutation. 0 decorative.** |
| Call path from `tbot.app:main` | Traced. `build_view` reaches it every cycle, and so does `/api/news` |
| Live-ledger replay: `rebuild_portfolio`, then `build()` | **OK / OK**. Cash 957.75, 0 open, reserve 110.03. Matches live `/api/account` to the cent |
| New `raise` statements | **none** |
| **safe_to_merge** | **true** |

## 1. Lint and suite

- **Interpreter:** `.venv/bin/python` (3.12) with `PYTHONPATH=src`, and `pyproject` sets `pythonpath = ["src", "."]`.
  - The venv's default `import tbot` resolves to the MAIN checkout's `src`. A run outside pytest without `PYTHONPATH` would therefore test the wrong code.
  - The replay script asserted that `tbot.__file__` is inside this worktree.
- **ruff:** `ruff check src tests scripts` printed "All checks passed!" and exited 0.
- **Suite:** run as `pytest -q -p no:randomly -p no:cacheprovider --junitxml=...`.
  - The junit root reports `tests=3949 failures=0 errors=0 skipped=9`.
  - A separate count of `<testcase>` elements gives the same 3,949, with 0 failure and 0 error elements. Exit code 0.
- **Pinned equivalence test:** `tests/test_news.py::test_the_reclassified_classes_change_no_trading_behaviour` pins that UNKNOWN and UNSCHEDULED behave the same. It is untouched by the commit and it passes.

## 2. Mutation testing of every added test

Method: apply one mutation to `src/tbot/compute/confidence.py`, run only the new test file with junit output, and list the failing cases. Then restore the file byte for byte. Each run printed `restored: True` afterwards, and `git status --porcelain` was empty.

| mutation | failing cases (of 14) |
|---|---|
| control (no change) | 0 |
| **M1: defect reinstated** (the UNKNOWN block made dead with `if False:`) | 3: `test_unknown_timing_passed_silently_as_unscheduled[unknown0]`, `[unknown1]`, `test_an_unclassified_headline_states_its_timing_assumption_end_to_end` |
| M2: `is` instead of `==` (misses the string spelling `"unknown"`) | 1: `test_unknown_timing_passed_silently_as_unscheduled[unknown1]` |
| M3: over-enforce with a blocker and BLOCKED (requirement zero) | 8: every `test_stating_unknown_timing_changes_no_trade[...]` case |
| M4: over-enforce with the audit's proposed cap (NORMAL becomes SMALL, size at most 0.5) | 4: `test_stating_unknown_timing_changes_no_trade[up/down-0.8/0.95]`. The 0.45 and 0.65 bands are already WATCH or SMALL, so the cap changes nothing there. That is correct, not a gap. |
| M5: the line fires for every non-scheduled timing | 2: `test_known_timing_carries_no_unknown_timing_line[unscheduled0/1]` |
| M6: the line fires for every timing | 3: every `test_known_timing_carries_no_unknown_timing_line[...]` case |
| M7: the reason text loses "not known" | 2: `test_unknown_timing_passed_silently_as_unscheduled[unknown0/1]` |

- **The named regression test:** `test_unknown_timing_passed_silently_as_unscheduled` fails with the defect reinstated and passes with the fix.
- **Genuine guards:** 4 of 4 test functions. All 14 parametrised cases fail under at least one mutation (2 + 1 + 8 + 3).
- **Decorative tests: 0.**
- **Requirement zero is guarded in both directions:**
  - The line is present for unknown timing (M1, M2, M7).
  - The trade is unchanged (M3, M4).
  - Classified timings carry no such line (M5, M6).

## 3. Call path from `tbot.app:main`

    tbot.app:main (app.py:4779) -> build() (app.py:3724) -> Engine ... run loop
      -> cycle -> publish_view(state, snapshot, clusters, ...) (app.py:3154)
      -> build_view(...) (app.py:2169 -> compute/marketview.py:755)
      -> for each news cluster above NEWS_FLOOR with a clear direction:
         explain(score.confidence, direction=..., timing=classify_timing(cluster, now=at), ...)
         (marketview.py:905)
      -> confidence.explain: the new `if timing == Timing.UNKNOWN` block (confidence.py:~649)

- **Display path:** `/api/news` (web/api.py:4354) calls `explain(..., timing=classify_timing(...))` at api.py:4403. It serves `"reasons": reading.reasons` at api.py:4431.
- **Other callers of `explain`:** `research/lab_signals.py:253, 290, 371`, `web/api.py:4663`, and `marketview.py:329, 361` (structural and chart). All of them pass `timing="unscheduled"`, so the new line never fires for them. M5 and M6 show that the tests would catch it if it did.

### Upstream and downstream

- **Writer:** `classify_timing` (data/events.py:413) returns `Timing.UNKNOWN` for a class in neither timing set. It runs every cycle inside `build_view`, and on each `/api/news` request.
- **Reader on the trading path:** `ConfidenceReading.reasons`. `score_contract` (decision.py:566) copies `reading.blockers` but NOT `reading.reasons`. So the line does not reach `ContractSignal.reasons`, `/api/signals`, the ledger or any order. That matches the stated intent: "stated, not enforced".
- **Where the line is visible:**
  - It appears in the `reasons` field of each `/api/news` JSON row.
  - `web/static/index.html` does not render `reasons`; `newsCard` draws only `blockers[0]`.
  - The page already labels these stories through a separate "the classifier could not place" bucket (`#news-unknown`, index.html:2640-2657).
- **Live evidence:** a read-only curl of the live bot, which runs the old code, found 10 stories in the `unknown` bucket. None of their `reasons` lists has a timing line, so the gap exists live. After a restart onto this commit, the line would appear in the JSON.
- **Restart:** nothing is persisted. The reading is recomputed from clusters every cycle and on every request.
- **Venue:** it does not depend on the venue. It is an annotation on a news reading, and no venue asks for it.
- **Raises:** the added code is a StrEnum equality check and a list append. It cannot raise, including when `timing` is `None` or a plain string. No boot, replay or rebuild path calls `explain`.

## 4. Live-ledger replay

**Setup**

- `~/.trading-bot/tbot.sqlite3` was opened `?mode=ro` and copied **once** into `<worktree>/replay_data/` using the sqlite backup API (120,287,232 bytes). Harness reruns reused that single copy.
- The cwd was the worktree, so no `.env` was loaded.
- `TBOT_DATA_DIR` pointed at the copy's directory, so `sqlite_path` and `checkpoint.json` resolved there. This was asserted.
- `TBOT_ALLOW_WEBULL` and `OPENROUTER_API_KEY` were set but left empty, and `app._WEBULL_ARMED_AT_START` was set to False.
- `socket.connect` was blocked. No connections were attempted.

**Harness errors (mine, not the code's)**

- The first two runs failed because of mistakes in my harness. One used a raw `sqlite3.connect` without tbot's row factory. The other called a property as if it were a method.
- The third run used `tbot.storage.db.connect` and succeeded.

**Results**

- **`rebuild_portfolio`: OK.** Starting cash 1000.0, cash 957.7500342, 0 open, realised -40.00, fees 2.2500, reserve 110.0309.
- **`build()`: OK.** It logged "replayed 46 fills from the ledger: cash $957.75, 0 open".
  - Two ERROR messages also appeared: "replay skipped 3 cross-venue fill(s)" and "DESK HALTED AT BOOT". The halt is expected with the venue disarmed.
  - Both are the same messages the A-3 verifier recorded, and neither comes from this change.
- **It matches the live bot.** A read-only `curl /api/account` returned cash 957.7500341999998, reserve 110.0308971999998, float_equity 847.719137 and realised_pnl -40.00000000000004. These agree with the replay to the cent.

**Cleanup**

- The copy (`replay_data/`) was **deleted**.
- `ls -lt ~/.trading-bot` shows only the live bot's own cycle writes. The replay's checkpoint went into the copy's directory.

## 5. Hygiene

- The source file was restored after every mutation, and `git status --porcelain` shows no source change.
- The `__pycache__` and `.ruff_cache` directories created by the runs were removed.
- Probe scripts and junit XML files stayed in the session scratchpad, outside the repo.
- The only file this verifier leaves in the worktree is this notes file.
- No order was placed, cancelled, amended or previewed.
- The live bot was not restarted or reconfigured.
- No branch was moved. HEAD is detached at 642c3e1.
