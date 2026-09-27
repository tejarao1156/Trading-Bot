# Independent verification: fix group A2-14 (commit 1fad203)

- **Target:** BLIND-RUN-A-2026-09-22.json `survivors[68]`, unit storage-ledger, defect class `decorative-test`. No test reached the positive branch of `_book_dir_for_ledger` (src/tbot/storage/trades.py).
- **Commit:** 1fad203, parent 617604c. It adds one file, `tests/test_the_live_ledger_finds_its_own_option_book.py` (166 lines). It changes no source file and adds no `raise`.
- **Verifier:** independent. I ran the code in worktree `wf_b82cd86a-f33-59`, checked out with `git checkout --detach 1fad203`.
- **Where this file is:** the harness refused a write to the shared checkout's `docs/audit/`, so these notes are in the worktree copy of that path. It is the only file this verifier leaves behind.

## Verdict

| check | result |
|---|---|
| `ruff check src tests scripts` | All checks passed (exit 0) |
| Full suite, counted from junit XML | tests=3939, failures=0, errors=0, skipped=9. There are 3,939 `<testcase>` elements, and none has a failure or error. |
| Added tests | 4 |
| Tests mutation-proven | 4 of 4 |
| Decorative tests | 0 |
| New `raise` statements | none. The commit changes no source file. |
| Live-ledger replay: `rebuild_portfolio`, then `build()` | **ok / ok**. Cash is $957.75 with 0 open, which matches live `/api/account` to the cent. |
| **safe_to_merge** | **true** |

## 1. Lint and suite

- **Interpreter:** `.venv/bin/python` (3.12).
  - pytest imports the worktree's `src` because pyproject sets `pythonpath`. The mutation runs below prove this: each edit to the worktree's source changed the results.
- **`PYTHONPATH` caveat:** the repo path contains `https:`, so `PYTHONPATH=<absolute path>` is split at that colon and silently imports the MAIN checkout's `tbot`.
  - My first replay attempt caught this with an assertion on `tbot.__file__`, so nothing ran against the wrong code.
  - The replay harness therefore inserts `<worktree>/src` into `sys.path` directly.
- **Suite command:** `pytest -q -p no:randomly -p no:cacheprovider --junitxml=...`, exit 0, 178 s.
  - Root attributes: tests=3939, failures=0, errors=0, skipped=9.
  - The count of `<testcase>` elements agrees.
  - All four new tests are present in the XML.
- **Aborted first run:** my first run wrote its junit file to a scratchpad path that other agents share (`scratchpad/full.xml`). I killed it before it finished and reran into a private subdirectory. Only the second run's numbers are reported here.

## 2. Mutation testing of every added test

**Method**

- Apply one text mutation to the source.
- Run only the new test file with junit output and list the failing cases.
- Restore the file byte for byte. Every run printed `restored: True`.
- The file passed 4 of 4 both before and after the mutation series.

| mutation | where | failing cases (of 4) |
|---|---|---|
| A. `return None` as the first statement of `_book_dir_for_ledger` (the survivor's own mutation) | trades.py | the_live_ledger_finds...no_directory, settle_fill_touch_without_a_directory..., a_symlinked_data_dir... |
| B. drop both `.resolve()` calls | trades.py | a_symlinked_data_dir... |
| B2. compare the raw strings from `PRAGMA database_list` and config | trades.py | a_symlinked_data_dir... |
| C. skip the ownership comparison (`if False:`) | trades.py | a_copy_of_the_live_ledger_does_not_borrow... |
| D. `_migrate_v8` passes a nonexistent dir instead of None | db.py | the_live_ledger_finds...no_directory |
| E. return `data_dir` instead of `parquet_dir` | trades.py | the three positive tests |
| F. `_migrate_v8` never calls `settle_fill_touch` | db.py | the_live_ledger_finds...no_directory |

**Result per test.** Each test is killed by at least one mutation that it alone, or its group, is designed to catch. None passes under every mutation, so there are 4 guarding tests and 0 decorative ones.

- `test_the_live_ledger_finds_its_own_option_book_when_migrate_is_given_no_directory` is killed by A, D, E and F.
- `test_settle_fill_touch_without_a_directory_reads_the_configured_book` is killed by A and E.
- `test_a_symlinked_data_dir_is_still_the_same_ledger` is killed by A, B, B2 and E.
- `test_a_copy_of_the_live_ledger_does_not_borrow_its_option_book` is killed by C. This is the requirement-zero direction: a copy stays refused.

**Isolation.** The `data_dir` fixture sets `TBOT_DATA_DIR` to tmp and deletes `TBOT_SQLITE_PATH` and `TBOT_PARQUET_DIR`. The tests therefore cannot resolve to `~/.trading-bot`, and conftest's `_pristine_environment` restores `os.environ` afterwards.

**Clock.** The first test calls `migrate()` with the real clock. `FILLED_AT` is 2026-09-18, a past market date, so the "fill from today stays unasked" rule cannot flip it on any future run.

## 3. Call path from `tbot.app:main` to the guarded code

1. `tbot.app:main` takes the instance lock and then calls `build()` (app.py:4923).
2. `build()` calls `load_config(env)`, then `connect(config["sqlite_path"])`, then `migrate(conn)` with no `parquet_dir` (app.py:3735-3739).
3. `migrate` (db.py) calls `_migrate_v8(conn, parquet_dir=None)`.
4. `_migrate_v8` calls `settle_fill_touch(conn, parquet_dir=None)` in trades.py.
5. `settle_fill_touch` sets `root = _book_dir_for_ledger(conn)`, which is the branch these tests now cover.

**Order of operations.** `migrate` runs before `load_dotenv()` in `build`. `_book_dir_for_ledger` calls `load_config()` against `os.environ` at that same moment, so it sees the same environment `build()` used.

**Read-only probe of the live ledger.** I opened `~/.trading-bot/tbot.sqlite3` with `?mode=ro` against the worktree code, using the default environment with no `TBOT_*` variables set.

- `PRAGMA database_list` reports `/Users/tejaraognadra/.trading-bot/tbot.sqlite3`.
- `_book_dir_for_ledger` returns `/Users/tejaraognadra/.trading-bot/parquet`.
- The fill table has 49 fills: 49 have `touch_lookup_at` set and 42 have `touch_price`.

This matches the commit's claim that the positive branch works in production today.

**Upstream and downstream**

- **Writer:** `OptionBookRecorder.record` is called from `Application._record_history` once per cycle and writes the parquet book. Fills come from `record_order`.
- **Reader:** `settle_fill_touch` runs at each start through `migrate`. `fill_residuals` then serves the result on `/api/webull`, where the venue panel shows it.
- **Restart:** the restart is this measurement's cadence, and `touch_lookup_at` makes the answer final.
- **Venue:** the touch is recorded per fill, and each fill carries its venue.

**Raises.** No source changed, so no new raise can reach a boot or replay path.

## 4. Live-ledger replay

**Setup**

- I opened `~/.trading-bot/tbot.sqlite3` as `?mode=ro` and copied it **once** into `<worktree>/replay_data/` with the sqlite backup API (120,643,584 bytes).
- The cwd was the worktree, which has no `.env`.
- `TBOT_DATA_DIR` pointed at the copy's directory, and I asserted that `sqlite_path` resolved there.
- `TBOT_ALLOW_WEBULL` and `OPENROUTER_API_KEY` were set but empty, and `app._WEBULL_ARMED_AT_START` was set to False.
- `socket.connect`, `connect_ex` and `create_connection` were blocked.

**Results**

- **`rebuild_portfolio`: ok.** Cash is 957.7500341999998.
  - `_book_dir_for_ledger` on the copy returned `<worktree>/replay_data/parquet`. That directory does not exist, so the copy settles nothing and borrows no book.
- **`build()`: ok.** It logged "replayed 46 fills from the ledger: cash $957.75, 0 open".
  - Two ERROR lines also appeared: "replay skipped 3 cross-venue fill(s)" and "DESK HALTED AT BOOT". The halt is expected with the venue disarmed.
  - Earlier verifiers recorded the same two messages, and neither comes from this commit.
- **Matches the live bot:** a read-only `curl http://127.0.0.1:8787/api/account` returned cash 957.7500341999998 and reserve 110.0308971999998.

**Cleanup**

- I **deleted** `replay_data/`, which held the copy, `mirror_queue.db` and `trials.json`.
- `~/.trading-bot` shows only the live bot's own cycle writes.

## 5. Hygiene

- The source files were restored after every mutation.
- I removed the `__pycache__`, `.pytest_cache` and `.ruff_cache` directories that my first run created.
- `git status --porcelain --ignored` in the worktree shows only this notes file.
- Probe scripts, junit XML and logs were kept in a private scratchpad subdirectory and deleted at the end.
- No order was placed, cancelled, amended or previewed.
- The live bot was not restarted or reconfigured, and `.env` and the plist were not touched.
