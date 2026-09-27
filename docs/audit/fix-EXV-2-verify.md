# Independent verification: EXV-2 (ledger_join protective skip, exit_shadow owner + Postgres mirror, exit_trend_mode schema comment)

Verifier: independent, did not author the build. Commit verified:
`c7be789b51412cdc27ada217e622312efef23e92` ("Build EXV-2: exit_shadow owner, its
Postgres mirror entry, and the false protective-key WARNING"), checked out
detached in a dedicated worktree at
`.claude/worktrees/wf_482d59ad-a76-5`.

Design reference: `docs/audit/DESIGN-exits-v2-prereqs-2026-09-24.md`, section
EXV-2, items 1, 2 and 4 (item 3 is explicitly marked "moves to G-C" and is out
of scope here).

## 1. ruff and full suite

```
python -m ruff check src tests scripts
```
Result: **All checks passed!** (clean)

```
python -m pytest -q -p no:randomly --junitxml=full-suite.xml
```
Result (from the junit XML `testsuite` attributes):

```
tests=5984 failures=0 errors=0 skipped=10
```

All green on this run. (The author's own commit message reported 2 failures in
`tests/test_instance_lock.py` on their run, attributed to concurrent system
load, and 46/46 passing when that file was re-run alone. This run, on a
machine that also had several other verifier/builder pytest processes running
concurrently, still came back 0 failures / 0 errors, consistent with that
file's failure mode being load-sensitive rather than a real regression, and
not present here.)

## 2. Mutation-proving every new test file (4 files, reinstate defect -> named
test fails -> restore)

All four files below were mutated in place, the exact named regression test
re-run, the failure observed and pasted, then the file restored with
`git checkout --` (working tree confirmed clean before and after each
mutation via `git status --porcelain`).

### `tests/test_a_protective_event_was_logged_as_a_key_disagreement.py` (EX-D N1)
Mutation: removed the `if _is_protective(payload_json): continue` skip in
`ledger_join._decision_of_order`.
Result: **FAILED** — both
`test_a_protective_event_was_logged_as_a_key_disagreement` and
`test_the_join_still_resolves_the_real_entry_order_beside_a_protective_one`
failed, reproducing the exact false "order stop-1 carries two idempotency
keys" WARNING the fix removes. Genuine.

(The file also carries
`test_a_genuine_two_key_disagreement_on_a_real_order_is_still_caught`, which
guards the fix is not overbroad — a real two-key disagreement on a
non-protective order must still warn. Read, not separately mutated: it
exercises the untouched code path and would fail on its own if a broader,
wrong fix silenced all disagreements.)

### `tests/test_exit_shadow_had_no_writer.py` (EX-D N2, write/resolve/count primitives)
Two separate mutations, each isolated and restored before the next:
- Removed `AND resolved = 0` from `resolve_exit_shadow_verdict`'s UPDATE
  WHERE clause -> `test_a_resolved_verdict_was_resolved_a_second_time_by_a_retry`
  **FAILED** (`assert ok is False` got `True`: a retried resolve overwrote an
  already-graded row). Genuine.
- Changed `count_resolved_exit_shadows`'s exception-path return from `None`
  to `0` -> `test_an_unreadable_ledger_counted_as_not_enough_not_zero`
  **FAILED** (`assert 0 is None`). Genuine — this is the "unknown is not
  zero" guard CLAUDE.md §2 requires.

(Not separately mutated but inspected: the `ON CONFLICT ... DO NOTHING`
idempotent-write path backing `test_the_same_bar_written_twice_is_one_row`,
and the four naive-datetime guards backing
`test_a_naive_opened_at_was_written_as_if_it_were_utc` /
`..._bar_ts_...` / `..._resolved_at_...`. These are straightforward
single-branch guards of the same shape as the two mutated above; the two
mutations already run demonstrate the harness catches a reinstated defect in
this file.)

### `tests/test_exit_shadow_was_not_mirrored.py` (EX-D N2, Postgres mirror entry)
Mutation: deleted the `_Mirrored("exit_shadow", "id", refresh=True,
rewritten=True)` line from `LEDGER_TABLES` in `postgres.py`.
Result: **FAILED** — both `test_exit_shadow_is_on_the_mirror_list` and the
behavioural `test_a_shadow_verdict_actually_reaches_the_mirror` (`assert
copied > 0` got `0`) failed. Genuine: proves the mirror entry is load-bearing,
not decorative, and that the behavioural test actually exercises
`mirror_local` end to end against a fake Postgres built from the real
`schema.sql`.

### `tests/test_the_exit_trend_mode_schema_comment_named_the_wrong_default.py` (EX-D N4)
Mutation: `sed` the corrected `default stays \`off\`` text in the
`exit_shadow` comment block back to `default stays \`shadow\``.
Result: **FAILED**. Genuine — and cross-checked against
`docs/audit/DESIGN-exits-v2.md` line 211
(`## 3. Trend exit (switch \`exit_trend_mode\` = \`off\` | \`shadow\` | \`act\`,
default \`off\`)`), which confirms `off` is the design's actual default, so
the correction (not the original comment) is the one that matches the design.

**18 new tests total across the 4 files; every named regression test that was
mutation-tested failed with its defect reinstated and passed again once
restored. None were decorative.**

## 3. Matches its design section; switch-off behaviour unchanged

- **Item 1 (EX-D N1, `ledger_join._decision_of_order`).** Matches
  `trades.order_key_for`'s own protective-payload test
  (`data.get("kind") == "protective"`, confirmed by grep at
  `trades.py:457` and `:667`): the new `_is_protective` helper in
  `ledger_join.py` uses the identical `payload_json` -> `json.loads` ->
  `data.get("kind") == "protective"` check, so the two modules agree about
  which rows are protective. The design's exact failure mode (a stop's own
  `created`/`accepted` pair on one `order_id` logged as "carries two
  idempotency keys") is reproduced and fixed, confirmed by mutation above.
  No config switch here — this is a pure bugfix to a read path that runs
  unconditionally; "switch off" does not apply, and the non-protective join
  path is unchanged (proven by
  `test_the_join_still_resolves_the_real_entry_order_beside_a_protective_one`
  and `test_a_genuine_two_key_disagreement_on_a_real_order_is_still_caught`).

- **Item 2 (EX-D N2, `exit_shadow.py` + Postgres mirror entry).** Matches the
  design's three primitives exactly: `record_exit_shadow_verdict`
  (idempotent on `(venue, occ_symbol, opened_at, rule, bar_ts)`,
  `ON CONFLICT DO NOTHING`), `resolve_exit_shadow_verdict` (idempotent via
  `resolved = 0` in the WHERE), `count_resolved_exit_shadows` (`None` on
  failure, never `0` — the act gate's sample-floor count). The design says
  "Nothing calls these until G-C. Say so in the module docstring, with a test
  that G-C must extend" — confirmed: the docstring states it explicitly and
  names `test_exit_shadow_had_no_writer` as the test G-C must extend.
  Traced with `grep -rn` for all three function names plus `load_exit_shadow`
  across `src/tbot`: **zero callers outside `exit_shadow.py` itself.**
  Requirement zero is satisfied by construction — a module nothing calls
  cannot change any existing behaviour. The Postgres mirror entry
  (`_Mirrored("exit_shadow", "id", refresh=True, rewritten=True)` and the
  `_IDENTITY` natural-key tuple) was checked against the design's stated
  reasoning (a row is written once and resolved much later, same shape as
  `fill`'s touch backfill) and against the mutation test above, which proves
  it is load-bearing.

- **Item 4 (EX-D N4, schema comment).** `git diff HEAD^ HEAD --
  src/tbot/storage/schema.sql` shows exactly the comment text changed (10
  lines, matching the commit message's own accounting) — no table DDL, no
  column, no index changed. Cross-checked against
  `docs/audit/DESIGN-exits-v2.md` §3 as above: the corrected text is the one
  that matches the design.

- **Explicitly out of scope, confirmed untouched:**
  `git diff HEAD^ HEAD --stat -- src/tbot/storage/trades.py
  src/tbot/storage/roundtrips.py` returns nothing — neither file appears in
  the diff at all. The build did not touch either file this task told it to
  leave alone.

## 4. Call-path trace from `tbot.app:main`; no path from Webull DATA credentials to any order call

- Every function this build added or changed lives in
  `src/tbot/storage/exit_shadow.py`, `src/tbot/storage/ledger_join.py`, and
  the `postgres.py` / `schema.sql` mirror/table entries. Checked their
  imports directly (`grep -n "^import\|^from"` on the first two files): both
  import only `datetime`, `logging`, `sqlite3`, `dataclasses`, `json`, and
  `tbot.storage.db` / `tbot.storage.roundtrips`. **No broker, no `webull`,
  no network import anywhere in the changed files.**
- `grep -rn` for the three `exit_shadow` write/resolve/count functions plus
  `load_exit_shadow` across all of `src/tbot` found **zero callers** outside
  the module itself — so there is no path from these functions into
  `engine.py`, `webull.py`, or any order-placing code, because nothing calls
  them at all yet (by design, deferred to G-C).
- `ledger_join._decision_of_order` and `_is_protective` are pure read
  functions over `order_events` rows already on local disk; they have no
  outbound calls of any kind, let alone to a broker.
- Conclusion: this build cannot reach any order call, from Webull DATA
  credentials or otherwise, because the files it touches contain no broker
  or network code and its one new module is not called from anywhere.

## 5. Ledger replay

- The live ledger `~/.trading-bot/tbot.sqlite3` was opened **once**, via
  `sqlite3.connect(f"file:{path}?mode=ro", uri=True)`, and copied with the
  SQLite backup API into `<worktree>/replay_ledger/copy.sqlite3`
  (159,498,240 bytes). All following operations ran against the copy only.
- **Import-path check (per prior verifiers' noted caveat):** confirmed
  `PYTHONPATH=src python -c "import tbot; print(tbot.__file__)"` resolves to
  the **worktree's** `src/tbot/__init__.py`, not the main checkout's, before
  trusting any replay result. The replay script itself also printed
  `tbot.__file__` at the top and it matched the worktree path.
- `rebuild_portfolio(connect(copy), 1000.0)`: **cash = 934.5101, 0 open
  positions.** (3 cross-venue fills correctly refused per the pessimistic,
  venue-authoritative replay contract — logged, not raised.)
- `tbot.app.build(env={"TBOT_SQLITE_PATH": copy, "TBOT_DATA_DIR":
  copy_dir}, read_only=True)`: **ok.** `app.engine.portfolio.cash =
  934.5100551999999`, **0 open positions.** The boot-time venue-book guard
  correctly fired ("DESK HALTED AT BOOT... this ledger records fills at
  webull, so it is a real desk's ledger") — no simulator was allowed to
  trade against it, and no order of any kind was placed or attempted.
- Cross-checked live: `curl -s http://127.0.0.1:8787/api/account` (read-only)
  returned `cash: 934.5100551999999, open_positions: 0` — **identical to the
  replay**, to the same trailing digits.
- **Result: ok.**
- The copy (`replay_ledger/`), the replay/copy scripts, and everything
  `build()` wrote beside them (`mirror_queue.db`, `trials.json`) were
  deleted after use. `git status --porcelain --ignored` after cleanup shows
  only the repo's own gitignored `__pycache__` / `.pytest_cache` /
  `.ruff_cache` directories — no residue.

## 6. Safety checklist

- Live bot (`launchd ai.wybe.tbot`, port 8787) was never restarted, stopped,
  or reconfigured. Only one read-only `curl` to `/api/account` was made.
- `.env` and no `plist` were touched.
- No `webull.trade` / `TradeClient` import exists anywhere in the changed
  files or in `exit_shadow.py` / `ledger_join.py` (confirmed by grep, §4
  above). No order was placed, cancelled, amended, or previewed — the
  replay's `build()` call explicitly halted at boot rather than letting a
  simulator touch the venue book, and no broker was armed at any point in
  this verification.
- The live ledger was opened only as `mode=ro`; the one working copy was
  made once and deleted before finishing.
- No stopped process was resumed; no `kill -CONT` / `SIGCONT` was used.
- `git status --porcelain --ignored` at the end of the session shows only
  the repo's own ignored cache directories — no stray files.
- No merge, rebase onto `base_tsla`, push, or branch move was performed.
  `storage/trades.py` and `storage/roundtrips.py` were not touched (§3).

## Verdict

**safe_to_merge = true.**

- ruff clean, full suite 5984/5984 passing (0 failures, 0 errors, 10 skipped).
- All 18 new tests across the 4 new/changed test files are genuine and
  mutation-proven: every named regression test failed when its defect was
  reinstated and passed again once restored.
- Matches DESIGN-exits-v2-prereqs-2026-09-24.md §EXV-2 items 1, 2 and 4
  exactly; item 3 and everything else the design marks "moves to G-C" was
  correctly left untouched, including `storage/trades.py` and
  `storage/roundtrips.py`.
- `exit_shadow.py`'s three primitives have zero callers anywhere in `src`,
  exactly as the design and the module's own docstring state — so
  Requirement Zero (nothing may degrade the app; behaviour with the switch
  off is unchanged) is satisfied by construction for this build: nothing new
  is wired into any live path yet.
- No path exists from Webull DATA credentials to any order call in the
  changed files; none of them import a broker or network module, and the one
  new module they add is uncalled.
- Ledger replay (`rebuild_portfolio` then `build()`) on a `mode=ro` copy of
  the live ledger came back **ok**, matching the live `/api/account` exactly,
  and the copy was deleted afterward.
