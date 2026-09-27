# Fix W4-4: independent verification

- **Commit verified:** `c5542bc07f459570a10da9db50d46b4517cf8212`, "Fix W4-4: put_call_oi_ratio no longer counts open interest nobody published".
  - Its parent is `1940b0b`.
  - `base_tsla` has since moved to `3d91b9e`.
- **Claim:** it fixes `survivors[9]` in `docs/audit/BLIND-RUN-BCD-W4.json` (`storage-config-mirror`, `history.py:131-132, :145`).
- **Files changed:**
  - `src/tbot/storage/history.py` (+16/-3)
  - `tests/test_put_call_oi_ratio_never_counts_unpublished_open_interest.py` (new, 6 tests)
- **Worktree:** `.claude/worktrees/wf_cd197cf6-52c-35`, detached at the commit.
- **Where these notes live:** in the worktree's copy of `docs/audit/`. The harness refused a write to the shared checkout path from this isolated worktree.

## Verdict

| Check | Result |
|---|---|
| ruff check src tests scripts | All checks passed |
| Full suite (junitxml) | **tests=4283, failures=0, errors=0, skipped=9**. The xml has 4283 `<testcase>` elements, 6 of them the new file's. Time 452 s. |
| Tests added | 6 |
| Mutation-proven | **6 of 6** |
| Decorative | **0** |
| Call path from `tbot.app:main` | traced, reached on every cycle, cannot raise into the cycle |
| Boot replay on a ledger copy | `rebuild_portfolio` **ok**, `build()` **ok** |
| Merge against current `base_tsla` | `git merge-tree --write-tree base_tsla c5542bc` is clean. Neither `history.py` nor `data/chain.py` changed between `1940b0b` and `base_tsla`. |
| Blocking findings open | **0** |
| safe_to_merge | **true** |

## 1. Lint and full suite

- **ruff:** `.venv/bin/ruff check src tests scripts` printed "All checks passed!".
- **Suite command:** `.venv/bin/python -m pytest -q -p no:randomly -p no:cacheprovider --junitxml=<scratch>/w44.xml`, run from the worktree root.
- **junitxml totals:** tests 4283, failures 0, errors 0, skipped 9.
- **Right tree:** the six `put_call_oi_ratio` testcases appear in the xml. They exist only in this commit, which confirms the suite ran against this worktree.

## 2. Mutation proof

### How it was run

- **Harness:** each mutant is an exact-string edit to `src/tbot/storage/history.py`, and the harness asserted that the anchor appeared exactly once.
- **Scope:** all six named tests were run individually against every mutant. A result counts as FAIL only on pytest exit code 1.
- **Restore:** the file was restored byte-for-byte after each mutant, and the harness asserted equality.
- **Control:** the whole file passes on the fixed code, before and after the run.

`*` marks a test that was expected to fail under that mutant.

| Mutant | t1 all puts unpublished | t2 stand-in not counted | t3 NaN stand-in | t4 published zero kept | t5 partly published | t6 all calls unpublished |
|---|---|---|---|---|---|---|
| M1 original defect (both filters gone, old `if call_oi` guard) | FAIL* | FAIL* | FAIL* | pass | pass | pass |
| M2 filters kept, `puts and` guard removed | FAIL* | pass | pass | pass | pass | pass |
| M3 guard kept, both filters removed | FAIL* | FAIL* | FAIL* | pass | pass | pass |
| M3b put filter removed only | FAIL* | FAIL* | FAIL* | pass | pass | pass |
| M4 over-reach: a published zero treated as unknown | pass | pass | pass | FAIL* | pass | pass |
| M5 over-reach: ratio only when every row is published | pass | FAIL | FAIL | pass | FAIL* | pass |
| M6 call-side division guard dropped | pass | pass | pass | pass | pass | FAIL* |

**What each test proves:**

- **t1, t2, t3** catch the defect itself.
- **t4 and t5** are the requirement-zero guards against over-refusal:
  - Nulling a published zero is caught by t4.
  - Nulling a partly published book, which is the normal Nasdaq case, is caught by t5.
  - Both pass on the old code, which is correct: they guard the other direction.
- **t6** is the mirror guard. Dropping the call-side guard raises ZeroDivisionError inside `_chain_summary_row`. `record_snapshot` swallows that error and returns False, which the test's `assert record_snapshot(...) is True` catches.

**Result:** every test is killed by at least one mutant. **6 genuine, 0 decorative.** The author's own three mutation claims (original, guard-only, filter-only) reproduce exactly.

## 3. Call path and sync

### Call path

- `tbot.app:main` (app.py:4779) runs either `_serve` (with the web server; the loop is in the `tbot-loop` thread) or `_run_loop`. Both then run:
  1. `_supervised` → `Supervisor.supervise`
  2. `run()` → `Application.run`, the cycle loop at app.py:1243
  3. `run_once` (app.py:954)
  4. `self._record_history(result)` at app.py:1065, inside `try/except Exception`
  5. `record_snapshot(self.conn, snap, asof)` at app.py:1417
  6. `_chain_summary_row(snap, cycle_s)` at history.py:214, inside `try/except Exception`, which returns False
- `--once` reaches `run_once` directly.

### Raise safety

- **Nothing new can raise into the cycle.** The new code reads `q.open_interest_known`, a dataclass field with a default of True (chain.py:168), so every `OptionQuote` carries it.
- **Nothing new can raise into boot or replay.** `_chain_summary_row` has exactly one production caller, `record_snapshot`. No boot or replay path calls either one: `rebuild_portfolio` and `build` do not touch `history.py`.

### Writers upstream

The flag is set on every chain source:

- `nasdaq_chain.py:662`
- `yahoo_chain.py:157`
- `chain.py:1122`, the Cboe path
- `webull_quotes.py:375`
- `quote_overlay.py:335-337`, which flips the flag to True when Webull publishes an OI the chain lacked

The cycle that writes them is every trading cycle, through `engine.last_snapshot`.

### Readers downstream

- `chain_summary.put_call_oi_ratio`, a nullable REAL (db.py:428, schema.sql:97).
- The Postgres mirror, which copies the committed row column for column (`postgres.py` `mirror_local`).
- Offline scripts that read `chain_summary`. None of them reads this column.
- No web endpoint reads the stored ratio. The dashboard's `put_call_ratio` is a live volume ratio (`web/api.py:2291`), a different quantity.
- The "frozen-book diagnostic" at db.py:243 is a docstring, not a reader.
- The ratio is not on the decision path.

### Restart and venue

- **Across a restart:** the stored rows are durable and keyed idempotently by `snapshot_key`, and the write is unchanged. Rows already stored are not rewritten.
- **Venue:** not per-venue. The source column travels with the row.

## 4. Replay on a copy of the live ledger

1. **Copy.** I copied the ledger once with `sqlite3.connect("file:~/.trading-bot/tbot.sqlite3?mode=ro", uri=True).backup(...)` into `<worktree>/_w44v_replay/tbot.sqlite3`, 122,621,952 bytes.
2. **Isolation.**
   - Non-unix sockets and DNS were blocked in-process.
   - WEBULL, TBOT, SUPABASE and PG environment variables were removed.
   - `app.load_dotenv` was replaced with a no-op.
   - `_WEBULL_ARMED_AT_START` was False.
   - `tbot` was asserted to import from the worktree `src`.
3. **`rebuild_portfolio(conn, 1000.0)`: ok.**
   - Cash 957.7500342, realised -40.00.
   - It logged the 3 simulator-vs-webull cross-venue fills as refused. That is pre-existing and already known.
4. **`build({TBOT_DATA_DIR: copy, TBOT_DRY_RUN: true})`: ok.**
   - The Application returned, with the log line "replayed 46 fills from the ledger: cash $957.75, 0 open".
   - The broker was `StrandedBookBroker`, with DESK HALTED AT BOOT. That is the designed guard for an unarmed Webull ledger.
5. **Cleanup.** The copy directory was deleted in a `finally`, and I confirmed it is gone.
6. **Live cross-check: not verified.**
   - `curl http://127.0.0.1:8787/api/account` timed out at 30 s and again at 45 s, with HTTP 000. One earlier 5 s call returned 200 with an empty body.
   - The figures match the A3-4 verifier's live cross-check (cash 957.7500342, realised -40.00, 0 open), but I did not reconfirm them against the live process today.

## 5. Live data check (read-only, no ledger copy)

**Option-book Parquet.** I computed the old and new ratio formulas over every snapshot in `~/.trading-bot/parquet/option_book` (read-only):

- 230 files, 3,693 snapshots in total:
  - `cboe_delayed`: 988 snapshots, 619,314 rows, 0 with unpublished OI.
  - `nasdaq_chain`: 2,705 snapshots, 1,544,847 rows, 65,211 with unpublished OI.
- Old and new are equal on every snapshot. The maximum |old - new| is 0.0, and no snapshot changes between None and a number.
- Caveat: the option book stores a delta/DTE-filtered subset of each chain, so its ratio differs from the stored `chain_summary` value for the same key. This check shows the fix's behaviour on real rows, not a reproduction of the stored column.

**Live `chain_summary`**, read-only:

- 6,818 rows: `cboe_delayed` 1,397 and `nasdaq_chain` 5,421, dated 2026-09-13..09-23.
- 0 rows are NULL and 0 are 0.0.
- This matches the commit message. The defect is latent on live history, and the fix changes no stored value going forward on books like these.

## 6. Non-blocking observations

- **The severity is right.** The triage says COSMETIC/OPERATIONAL. The data is provenance data and does not reach a decision.
- **t3's scenario is hypothetical.** The NaN stand-in comes from `broker/webull.py:3141`, a venue-rebuilt leg. I found no path that puts such a leg into `engine.last_snapshot.quotes`. The test is still a valid guard of the flag's contract.
- **A published call with a NaN OI would still poison the sum.** That is out of scope: the flag would say "known", and no parser writes it.

## Cleanup

- Deleted everything created in the worktree: `__pycache__`, `.ruff_cache` and the ledger-copy directory. HEAD is unchanged at `c5542bc`. The only remaining untracked file is these notes.
- Deleted my scratch files: the w44 log, xml, harness, replay and ratio scripts.
- Two scratchpad files, `suite.sh` and `mutate.py`, were overwritten in the shared scratchpad by a concurrent agent. I left them in place for that agent.
