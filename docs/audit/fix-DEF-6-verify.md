# DEF-6 independent verification, round 2 (BLIND-RUN-DEFERRED survivor 32)

- Commit verified: `a44692c` ("DEF-6: guard record_order's delta-vs-cumulative fill booking with a mutation-proven test"). Its parent is `b0f484b`.
- Verifier worktree: `.claude/worktrees/wf_710ae9c6-860-2`, checked out with `git checkout --detach a44692c`.
- Date: 2026-09-25, about 00:05 to 00:25 ET.

Where this file is: the harness refused a write to the shared checkout path `docs/audit/fix-DEF-6-verify.md`, because this agent is isolated to its worktree. So this file is in the verifier's worktree, uncommitted. The shared-checkout file of the same name holds **round 1's** notes, from 2026-09-24 22:06. Round 1 found nothing committed to verify. I left that file unchanged.

## Verdict: SAFE TO MERGE

| check | result |
|---|---|
| What the diff changes | One new file, `tests/test_the_ledger_booked_a_cumulative_fill_twice_on_replay.py` (+96 lines). **No production code changed.** `git diff b0f484b a44692c --stat` lists only that file. |
| `ruff check src tests scripts` at a44692c | All checks passed |
| Full suite at a44692c (counted from `--junitxml`) | **6057 tests, 0 failures, 0 errors, 10 skipped**, 266.8 s |
| Trial merge onto current `base_tsla` (`528d0f5`) | `git merge-tree` is clean. `trades.py`, `broker/base.py`, `risk/order.py` and `tests/test_risk_rules.py` are byte-identical between a44692c and 528d0f5. |
| Full suite on the trial tree (528d0f5 plus the new file) | **6149 tests, 0 failures, 0 errors, 10 skipped**, 261.5 s. ruff is clean. |
| Tests added | 2 |
| Mutation-proven | **2 of 2** |
| Decorative | 0 |
| New raise on any path | none (no production code changed) |
| Ledger replay (mode=ro copy, then `rebuild_portfolio`, then `build()`) | **ok** |
| Blocking open | 0 |

## 1. Lint and suite

- I ran `ruff check src tests scripts` with the venv python: All checks passed.
- I ran `pytest -q -p no:randomly --junitxml=...`. The run also had `-x` and `-p no:cacheprovider`. `-x` had no effect because nothing failed; every one of the 6057 `<testcase>` elements ran.
  - The XML reports tests=6057, failures=0, errors=0, skipped=10.
  - Both new tests appear in the XML with no failure child.
- I repeated the suite on the trial-merge tree: base_tsla `528d0f5` with the new file added. The XML reports tests=6149, failures=0, errors=0, skipped=10.
- No test failed that could have been a timing flake.

## 2. Mutation testing

Every mutant was applied to `src/tbot/storage/trades.py::record_order`. For each one I ran the new test file, then restored the original bytes and confirmed the restore by comparison. I ran the set twice: once at a44692c and once on the trial-merge tree. Both runs gave identical results.

| mutant | change | test 1: `test_the_ledger_booked_a_cumulative_fill_twice_on_replay` | test 2: `test_a_repeated_report_of_the_same_cumulative_books_nothing_new` |
|---|---|---|---|
| **M1: the survivor's exact defect** | `write_qty = sign * delta` becomes `write_qty = fill.quantity` | **FAILS**: "the venue filled 2 of this order and the ledger booked 3" | passes |
| M2 | removed `if delta_result is None: continue` | passes | **FAILS**: a TypeError escapes `record_order` on a repeated report |
| M3 | the existing-key lookup is blind to qualified keys (`base + ":%"` becomes `base`) | **FAILS** | passes |
| M4 | the fill key is not qualified by the cumulative (`fill_key = base`) | **FAILS**: the remainder is dropped | passes |
| M5 | the fill key drifts with the existing-row count, so it is not deterministic | **FAILS** | **FAILS** |
| M6 | `ON CONFLICT DO NOTHING` removed from the fill INSERT | passes | passes |
| M7 | the sign is dropped (`write_qty = delta`) | passes | passes |

How to read the table:

- **Test 1 guards the survivor's defect.** It fails under M1 with a message that names the doubling. It also catches the two neighbouring key and lookup regressions, M3 and M4.
- **Test 2 guards its own stated property:** a steady-state re-report books nothing new. It fails under M2 and M5, which are the ways a repeat report could write or raise. It passes under M1, which is correct, because an unchanged cumulative has a delta equal to the cumulative on the first write.
- **M6 and M7 are outside this group's claim.** A repeated identical report returns `None` from `booked_delta` before the INSERT runs, so M6 is never reached. Both tests only buy, so the sign in M7 never matters. Neither test claims to guard these. I record them as scope, not as decoration.
- **Is the new test the only guard?** With M1 in place, I ran every other test file that references `record_order`, `booked_delta`, `rebuild_portfolio` or `on_order`: 49 files and 652 tests. All passed (0 failures, 0 errors, 1 skipped). So nothing else in the suite catches M1, which confirms the survivor's claim. Test 1 is the only guard.

## 3. Call path from `tbot.app:main` to the guarded code

**Writer (every trading cycle):**

1. `tbot.app:main` (app.py:5621) calls `app = build(read_only=not trading_path)` at app.py:5770.
2. `build` (app.py:4312) defines `_on_order` (app.py:5415) and passes it as `Engine(on_order=_on_order)` at app.py:5541.
3. Three loops lead to `Application.run_once` (app.py:1072), which calls `self.engine.tick(at)` at app.py:1176:
   - the service loop, `_supervised`, which calls `app.run` (app.py:5943 to 5967);
   - `Application.run` (app.py:1362);
   - `--once`, which calls `app.run_once()` (app.py:5805).
4. `Engine.tick` (engine.py:883) calls `self._record(order)` from three places:
   - the entry submit path, engine.py:1531, right after `broker.submit(intent, key)` and `portfolio.apply_order`;
   - `_book_discovered`, engine.py:1670;
   - `_run_exits`, engine.py:2527.
5. `Engine._record` (engine.py:2765) wraps `self.on_order(order)` in `try/except Exception`.
6. `_on_order` calls `record_order(conn, order, underlying=...)` (app.py:5423). That reaches trades.py:288 and the `booked_as is None` branch, lines 365 to 380, which calls `booked_delta`.
7. A `sqlite3.Error` is logged, `False` is returned, and `_on_order` logs an ERROR, so a cycle never raises.

The same order can be re-reported at a larger cumulative through the entry path. On an identical re-proposal, `broker.submit(intent, key)` with the same key returns the venue's existing order. The comment at engine.py:1508 to 1514 records this happening: a FILLED order was reported again on every cycle. The exit path (2527) takes the same branch. Discovery (1670) sets `fill_keys` and takes the other branch, which this group does not touch.

**Reader (at boot):**

1. `build` calls `_read_ledger_at_boot(conn)`, which runs `load_fills(conn, strict=True)`.
2. It then calls `rebuild_portfolio(conn, capital, fills=boot_fills)` (app.py:5487).
3. The replayed book is the one the engine trades and sizes risk gates off. It is visible through `/api/account` and the positions panel.

**Across a restart:** the stored `fill.qty` rows are all that is replayed, and `rebuild_portfolio` sums them unconditionally. Test 1 drives the write and the replay together.

**Venue:** the test builds `venue="webull"` fills with a cumulative quantity, which is the shape `WebullBroker._fills_from_row` reports. The branch under test does not depend on the venue.

**Near-miss rule (new raises):** this group adds no production code, so no boot, replay or live caller can gain a raise.

## 4. Live-ledger replay

1. I opened `~/.trading-bot/tbot.sqlite3` **once**, with a `mode=ro` URI, and copied it with the SQLite backup API to `<worktree>/.vtmp/ledger/tbot.sqlite3` (163,319,808 bytes).
2. The script's environment:
   - It changed directory to the copy's folder, which has no `.env`.
   - It checked `os.environ` for `WEBULL*`, `PG*`, `DATABASE*` and `TBOT_*` before importing tbot. None were present.
   - `tbot` was imported from the worktree's `src`, which I confirmed from `tbot.__file__`.
3. `load_fills(strict=True)` returned 53 rows.
4. `rebuild_portfolio(connect(copy), 1000.0)`: **OK**, cash 934.51, 15 position entries, every one at quantity 0.
5. `build(env={TBOT_DATA_DIR, TBOT_SQLITE_PATH, TBOT_PROFILE=paper}, read_only=True)`: **OK, did not raise.**
   - The broker was `StrandedBookBroker`, so no venue was armed and no order was possible.
   - The replayed book had cash 934.51 and 0 open.
   - It logged "replayed 50 fills from the ledger: cash $934.51, 0 open".
   - It logged two ERROR lines, both expected and both identical to what the DEF-1 verifier recorded on the pre-change code: 3 cross-venue simulator fills were skipped, and the desk halted at boot because no venue was armed.
6. The live `/api/account` (one read-only curl) reports cash 934.5100552, which matches the replay to the cent.
7. In the copy, every one of the 53 fill rows belongs to a different order. The live ledger has never held a multi-row partial for one order. The scenario this test guards has not happened in production yet, so the test is prevention and does not repair existing data.
8. I then deleted the copy directory, together with the `mirror_queue.db`, `-shm` and `-wal` files that `build()` created beside it.

**boot_replay_on_ledger_copy: ok**

## 5. Observations (not blocking)

- **Scope of the new tests.** They cover only buy-side fills on the submit path, where `fill_keys is None`. A sign regression on sells (M7) and removing the fill INSERT's `ON CONFLICT` (M6) are not caught by these two tests. Both are outside survivor 32. They could be a follow-up if anyone wants them locked.
- **Round 1.** Round 1 verified an uncommitted copy of test 1 only. The committed file adds test 2, which I proved separately under M2 and M5.

## 6. Hygiene

- I did not stop, restart or reconfigure the live bot. The only request to it was one read-only curl to `/api/account`.
- I did not touch `.env` or any plist.
- I placed, cancelled, amended and previewed no order.
- I resumed no process.
- I moved no branch. The worktree went detached to `a44692c`, then to `base_tsla` (528d0f5) for the trial, then back to `a44692c`. I did no merge, rebase or push.
- I deleted:
  - the ledger copy and its siblings;
  - the trial copy of the test file;
  - the `__pycache__`, `.pytest_cache` and `.ruff_cache` directories;
  - my scratchpad files: the mutation scripts, replay script, junit XML and logs, all prefixed `def6_`.
- Other `*def6*` files in the shared scratchpad belong to another agent, and I left them alone.
- I briefly made a byte-identical backup of round 1's notes in the shared `docs/audit`. When the harness refused the shared-path write, I removed that backup again, so the shared checkout is as I found it.
- `git status --porcelain --ignored` in the worktree shows only this notes file.
