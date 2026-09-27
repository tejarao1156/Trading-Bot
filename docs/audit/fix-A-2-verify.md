# Fix group A-2: independent verification

- **Verifier:** independent, not the author of this fix.
- **Date:** 2026-09-23, about 02:00 ET.
- **Commit checked:** `245adeeefbf60205dd0efa4a28978c583154765f`, detached in worktree `wf_1d328f88-92d-1`.
- **Base:** `base_tsla` = `4dc7d6e`, which is the direct parent of the A-2 pair, so the base has not moved since the fix was cut.
- **Commits:**
  - `72d229d`: "A lost order settled by a re-submit was booked twice".
  - `245adee`: "A re-submit that found an unseen fill refused it and left it out of the book".
- **Claims to fix:** `survivors[13]` in `docs/audit/BLIND-RUN-A-2026-09-22.json`. That finding is `webull-1`, double-booking, MONEY: `_settle_unknown` filed a lost order through `_record`, so its fills were booked a second time under the engine's key after reconcile had already booked them under the venue's key.
- **Files changed:**
  - `src/tbot/broker/webull.py`: +83/-14.
  - `tests/test_settle_unknown_booked_twice.py`: new, 189 lines.
- **Where these notes are:** this file was written to the verifier's worktree copy of `docs/audit/`. The harness refused a write to the shared checkout path from an isolated worktree agent.

## Verdict: SAFE TO MERGE

| check | result |
|---|---|
| `ruff check src tests scripts` | `All checks passed!` |
| full suite (junitxml, `-p no:randomly`) | **3902 tests, 0 failures, 0 errors, 9 skipped** (158.3 s) |
| added tests mutation-proven | **3 of 3** |
| decorative tests | **0** |
| call path from `tbot.app:main` | traced, reachable (section 3) |
| live-ledger replay, `rebuild_portfolio` then `build()` | **ok** |
| blocking findings open | **0** |

## 1. Lint and suite

- **Ruff:** `ruff check src tests scripts` printed `All checks passed!`.
- **Suite:** `pytest -q -p no:randomly -p no:cacheprovider --junitxml=...`, run from the worktree. The run exited 0.
- **Count:** I counted the junitxml `<testcase>` elements myself; the `<testsuite>` attributes agree. Result: testcases=3902, failures=0, errors=0, skipped=9.

**Environment trap, recorded for the next verifier.** The venv has an editable install that points at the main checkout's `src`. A bare `python -c "import tbot"` run from a worktree imports the **main checkout**, not the worktree. `PYTHONPATH` cannot fix this, because the path contains `https:`, and the `:` splits it. Pytest is unaffected, since `pyproject` sets `pythonpath = ["src", "."]` and that inserts the worktree's `src` first. The mutation results below prove this empirically: the named tests flip with mutants written into the worktree file. Standalone scripts must `sys.path.insert(0, "<worktree>/src")`. The replay script did this and asserted `tbot.app.__file__` is under the worktree.

## 2. Mutation proof of every added test

Method: a script rewrote `src/tbot/broker/webull.py` in place, ran the named tests with junitxml, and restored the file byte-for-byte in a `finally`. It asserted equality after the restore, and `git diff HEAD` is empty afterwards. The baseline with no mutant: 3 of 3 pass.

| mutant | what it reinstates | `..._was_booked_twice` | `..._unseen_fill_left_it_out_of_the_book` | `..._seen_working_with_nothing_filled_lost_its_fill_on_resubmit` |
|---|---|---|---|---|
| `record_always` (`if True:` on the `_record` branch) | the original defect, pre-72d229d | **FAIL**: "book holds 2.0 ... assert 2.0 == 1.0" | pass | pass |
| whole `webull.py` from `4dc7d6e` | the original defect, verbatim | **FAIL**: same message, 2.0 vs 1.0 | pass | pass |
| `recover_always` (`if False:`) | 72d229d's over-correction | pass | **FAIL**: "refused, so the engine booked nothing" | **FAIL**: "refused as already booked" |
| whole `webull.py` from `72d229d` | 72d229d, verbatim | pass | **FAIL** | **FAIL** |
| `mark_on_emitted` (drop `described.fills and`) | marking on "reconcile emitted it" instead of "reconcile reported a fill" | pass | pass | **FAIL** |
| `no_mark_writer` (`add(coid)` becomes `pass`) | the writer never marks | **FAIL**: 2.0 vs 1.0 | pass | pass |
| `forget_keeps_mark` (drop the `discard` in `_forget_unsettled`) | the mark outlives the register entry | pass | pass | pass |

For `forget_keeps_mark` I also ran `test_unsettled_ghost_clears.py` and `test_webull_broker.py`: 71 tests, 0 fail.

Each of the three added tests fails, with its own named assertion, against the defect it is named after. **Genuine: 3. Decorative: 0.** Every failure landed on the money assertion (held quantity, or a refused order), never on an incidental line.

**Unguarded line, non-blocking.** No test covers `self._discovered_with_fills.discard(coid)` in `_forget_unsettled`. A stale mark only matters if the same coid re-enters `_unsettled`. That cannot happen after `_record` (`_by_key` returns first) or after `_recover` (`_recovered` returns first). It is reachable only after an armed absent-clear followed by a second lost placement of the same key: a double-rare path, and the line is present and correct.

**Removed tests.** The commit says `test_a_lost_order_that_filled_nothing_was_refused_on_resubmit` was decorative, and that its behaviour is covered by `tests/test_webull_broker.py::test_an_order_whose_fate_is_unknown_is_never_placed_a_second_time`. That test exists and passes. I did not re-prove that the removed test was decorative, because it is no longer in the tree.

## 3. Call path from `tbot.app:main` to the fixed code

**Construction and loop:**

- `tbot.app:main` (app.py:4702) calls `build()` (app.py:3647). Webull construction happens at app.py:278: `WebullBroker(**creds, protective_orders_enabled=...)`.
- `main` then calls `_run_loop(app)` (app.py:4886 / 4980), or `_serve`. That leads to `Application.run` (app.py:1241), then `Application.run_once` (app.py:952), then `self.engine.tick(at)` (app.py:1055).

**Inside `Engine.tick`:**

- **Writer:** engine.py:982 `found = list(self.broker.reconcile() or [])`. This runs every cycle, before exits and entries.
  - `WebullBroker.reconcile` runs `_settle_unsettled` first. Then, in its emit loop, `_describe_foreign` runs for an id still in `_unsettled`. If that id carries a fill, reconcile adds it to `_discovered_with_fills` (webull.py:2596-2600).
  - The same `found` list goes into `Engine._book_discovered` (engine.py:1002) in the same cycle, which books the fill under `venue-fill|webull|<coid>`.
  - `reconcile()` has exactly one production caller, engine.py:982 (grep over `src` and `scripts`). So a mark is never written by a reconcile whose output goes unbooked, unless the discovery stage itself fails (P3 below).
- **Reader:** the entry loop calls `self.broker.submit(intent, key)` (engine.py:1322). The exits stage calls it too (`_run_exits`, engine.py:1059 leading to 2163).
  - `WebullBroker.submit` reaches `coid in self._unsettled` (webull.py:1390), then `_settle_unknown` (webull.py:1479), which reads the mark at webull.py:1521.
  - When the id is marked, it goes to `_recover` plus `_recovered_answer`, which raises BrokerError, "decision is spent". When it is not marked, it goes to `_record` and returns under the engine key, and `Portfolio.apply_order` runs at engine.py:1332.
- **The raise:** the only exception out of the new branch is the pre-existing `_recovered_answer` BrokerError. Both production callers of `submit` sit inside `except Exception`: engine.py:1348 for entries, and the exits `submit failed` handler.
  - `grep '\.submit('` over `src` finds only engine.py:1322, engine.py:2163 and `research/lab.py`, whose lab books are simulators.
  - No boot or replay path reaches `submit`. `rebuild_portfolio` replays fills only, confirmed by the replay in section 4.
- **Restart:** `_discovered_with_fills` is memory-only, like `_unsettled`. After a restart the order reaches the book through `_describe_foreign`, and `_fill_key_base` resolves the key through the ledger (`known_order_key`).
  - Marked road: the engine's `_record(booked)` filed it under `venue-fill|webull|<coid>`.
  - Unmarked road: it was filed under the engine key.
  - Either way the ledger join dedupes it.
- **Venue:** Webull only. The simulator has no `_settle_unknown`.

## 4. Live-ledger replay

- **The copy:** `~/.trading-bot/tbot.sqlite3` was opened `mode=ro` and copied **once** with the sqlite backup API into `<worktree>/_a2v_replay/` (119,054,336 bytes). No `.env` was loaded: `load_dotenv` was patched to a no-op on both import sites, and every `TBOT_`/`WEBULL`/`SUPABASE`/PG env var was dropped. A `SimulatedBroker` was injected into `build()`. The script asserted that `load_config` resolved `sqlite_path` to the copy.
- **`rebuild_portfolio(connect(copy), capital)`: OK.** It read 49 fill rows, cash $957.75, 0 open.
- **`build(env, broker=SimulatedBroker())`: OK.** The Application was built. It logged "replayed 46 fills from the ledger: cash $957.75, 0 open" plus the pre-existing ERROR line "replay skipped 3 cross-venue fill(s)" for the 2026-09-22 simulator sells. That line is recorded and skipped, not raised, and is unrelated to A-2. rc=0.
- **Cleanup:** the copy and its data dir (`-shm`, `-wal`, `mirror_queue.db`, `trials.json`) were deleted immediately after, and I confirmed they were gone.

## 5. Extra probes (temporary test file, deleted)

These used the real fixtures: `lost_order`, `FakeVenue`, and `Book`, which is the real `Engine._book_discovered` over a real `Portfolio`.

- **P1, the remainder when history lists it.** Lose qty 2. Reconcile reports PARTIAL 1/2, and the book holds 1. The re-submit reads FILLED 2/2 and refuses (returns None). History then lists FILLED 2/2, and the next three reconciles hold 2.0, 2.0, 2.0. The seen keys are `venue-fill|...:0:1` and `...:0:2`, one identity. A second submit refuses again, and no placement is made. **Correct.**
- **P2, the remainder while history is silent.** The book holds 1.0 on three reconciles while the venue holds 2. This is exactly the "Known remainder" that 245adee's message declares. It is not a regression: the base held 3 against 2 here, and 72d229d behaved identically. **Non-blocking, disclosed by the author.**
- **P3, a failed discovery stage.** Reconcile marks the id, but the engine never booked, because `_book_discovered` raised or refused that cycle. The re-submit reads CANCELLED 1/2 and refuses, so the book holds 0. Once history lists it, the book holds 1, correct.
  - The base code would have booked this case at once through `_record` and `apply_order`. So in this double-failure case (the discovery stage fails on the marking cycle, and history never lists the order afterwards) the fix under-counts where the base did not.
  - `_settle_one` already has the same property, and the order has just been cancelled, so it sits at the top of the first history page on the next cycle.
  - **Non-blocking residual, rated PLAUSIBLE and rare.** A follow-up could set the mark only after the engine confirms a booking, which is a cross-layer change.

**Test-fidelity note.** The added tests drive `submit` and then `Portfolio.apply_order` through a helper (`_as_the_engine_would`), not a full `Engine.tick`. That skips `_cancel_remainder`, `_attempt_settled` and `_record_entry`. For a terminal order none of those change the held quantity, so the helper exercises the step where the double booking happened. It does not prove the per-day budget accounting.

## 6. Hygiene

- Live bot untouched: no restart, no `.env` or plist edit, no Webull call.
- The live ledger was opened read-only only.
- The probe test, the `__pycache__` directories and `.ruff_cache` were removed from the worktree. `git diff HEAD` is empty. The only file left in the worktree beyond commit `245adee` is these notes.
- Scratch scripts live in the session scratchpad under `a2v/`.
