# REST3-13 independent verification

- **Commit verified:** `749ca9239becf296308c5521db8f5e83769d6596`, "Fix REST3
  survivor data-feeds#14: Databento arming was correct by line order alone",
  checked out `--detach` on top of `1495cc8` (parent: `dd74f84faffe687bde4c8d4844329bbe8a51d494`).
- **Claim matched against source of truth:** `docs/audit/BLIND-RUN-REST3.json`
  `survivors[32]` has `"rest2_index": 32`, `"id": "data-feeds#14"`,
  `"final": "COSMETIC"`, title "Moving `_open(config)` above the
  `allow_databento` check, or any new caller that builds `DatabentoClient`
  directly, arms spending from a `.env` key alone." — matches the commit
  message's claim exactly.

## 1. Static checks

| check | result |
|---|---|
| `ruff check src tests scripts` | **clean** ("All checks passed!") |
| Full suite, `pytest -q -p no:randomly --junitxml` | **5932 tests, 0 failures, 0 errors, 10 skipped**, 279.9s |

Both numbers match what the commit message claims. Run in the foreground and
waited out (this machine had several other verifier/build agents running
pytest concurrently, so it took a few minutes; the process never went to
`STAT=T` and was not touched).

## 2. Mutation-proving the six new tests

File: `tests/test_databento_spending_armed_by_line_order_alone.py`.

**Method A — revert the two touched source files to the parent commit
(`dd74f84`) and run the whole new test file against the pre-fix code.** This
is the direct test of "does this test detect the absence of the fix":

```
git checkout dd74f84faffe687bde4c8d4844329bbe8a51d494 -- src/tbot/data/databento.py src/tbot/data/databento_cli.py
pytest tests/test_databento_spending_armed_by_line_order_alone.py -v
```

Result: **4 failed, 2 passed.**

- FAILED (correctly, against the un-fixed code — genuinely guard the named
  mistake):
  - `test_open_reads_arming_before_its_own_load_dotenv_call` — `ValueError:
    not enough values to unpack (expected 3, got 2)` (old `_open` returns a
    2-tuple).
  - `test_billable_refuses_a_client_built_disarmed` — `TypeError:
    DatabentoClient.__init__() got an unexpected keyword argument 'armed'`.
  - `test_fetch_refuses_a_key_that_only_dotenv_would_have_set` — old `_fetch`
    reads `os.environ` *after* `_open`'s `load_dotenv()` has already merged
    the fake `.env` in, so the check reads the wrong environment and the
    (real, in this test, faked-vendor) fetch proceeds; the test's own
    assertion on the resulting ledger row fails because the table the old
    code path never wrote to doesn't even exist for the assert to check
    against cleanly (`OperationalError: no such table: databento_spend` —
    i.e. it never got that far because it raised earlier on the missing
    `armed` unpack inside `_fetch`'s own call to `_open`).
  - `test_status_and_price_still_work_with_no_arming_state_at_all` — same
    2-vs-3 tuple unpack `ValueError` as above (this test calls `cli._open`
    directly).
- PASSED (correctly — these are "requirement zero" tests: a legitimately
  armed/unspecified caller must still work, and the pre-fix code has no guard
  at all, so of course it doesn't block them either):
  - `test_billable_still_spends_when_armed_is_unspecified`
  - `test_fetch_still_spends_when_the_host_itself_set_the_variable`

Restored the fixed files (`git reset HEAD -- <path>` after restoring the
edited content by hand; confirmed `git diff HEAD` empty for both files before
continuing).

**Method B — for the two "requirement zero" tests that Method A cannot
mutation-prove (nothing to revert to that breaks them), reinstated a
plausible *over-restrictive* version of the same guard and confirmed each
named test is the one that catches it, individually:**

1. `databento.py`: `if self._armed is False:` → `if not self._armed:` (also
   refuses the unspecified/`None` case). Ran the file:
   **`test_billable_still_spends_when_armed_is_unspecified` FAILED** (raises
   `DatabentoUnavailable`), the other 5 passed. Reverted (`mv *.bak` back,
   confirmed `git diff HEAD` empty).
2. `databento_cli.py`: `if not armed:` → `if armed:` (inverted sense) in
   `_fetch`. Ran the file: **`test_fetch_still_spends_when_the_host_itself_set_the_variable`
   FAILED** (`assert rc == 0` got `3` — a genuinely armed host was refused),
   and `test_fetch_refuses_a_key_that_only_dotenv_would_have_set` also failed
   (the inverted condition now lets the `.env`-only case through) — both
   correct. 4 passed. Reverted, confirmed `git diff HEAD` empty for both
   files (`git status --porcelain` clean before continuing).

**Conclusion: all 6 added tests are genuinely mutation-proven — none are
decorative.** Each one fails when its specific defect (the two original bugs,
plus the two "requirement zero" ways the fix itself could be written too
aggressively) is reinstated, and none of the six failed with the fix present
and unmutated.

## 3. Call-path trace: `tbot.app:main` → the fixed code

- `ast.parse`'d `src/tbot/app.py` and walked every `Import`/`ImportFrom` node:
  **zero** references to `databento` anywhere in the module (confirmed
  programmatically, not by eyeballing).
- Grepped every importer of `tbot.data.databento` / `tbot.data.databento_cli`
  across `src/`, `scripts/`, `research/`: only
  `src/tbot/research/opra_symbols.py`, `src/tbot/storage/config_table.py`
  (imports `databento_cli` only for its constant names, not `_open`/`_fetch`),
  and `databento.py`/`databento_cli.py` importing each other. `app.py` is not
  among them. The three other hits in `config.py`, `opra_symbols.py` and
  `opra_cache.py` that matched a looser grep are comments/docstrings, not
  imports (checked by hand).
- Grepped every constructor of `DatabentoClient(` across `src/` and `tests/`:
  the only one that passes `armed=` is `databento_cli._open` itself (`src/tbot/data/databento_cli.py:77`).
  No other caller in `src/` or `scripts/` constructs this class at all.
- The repo's own structural guard,
  `tests/test_databento_spend.py::test_nothing_in_the_trading_loop_imports_this_module`,
  asserts (by reading `app.py` and every file under `compute/` and
  `strategy/`) that none of them contain the string `"data.databento"`. This
  test is unchanged by the commit and passed in the full run above.
- Conclusion: `databento_cli._open`, `_fetch`, `_status`, `_price`, and
  `DatabentoClient.billable`'s new `armed` guard are reachable **only** from a
  manual invocation of `python -m tbot.data.databento_cli ...`. Nothing on the
  path from `tbot.app:main` (boot, the trading loop, or replay) imports this
  module, so the new `raise DatabentoUnavailable` inside `billable()` cannot
  fire during boot or `rebuild_portfolio`/`build()`. This is exactly what the
  near-miss in the task brief asks to check for, and it checks out.

## 4. Live-ledger replay

- Live bot confirmed running: `curl http://127.0.0.1:8787/api/status` →
  `"live":true"`, `"run_state":"live"`, paper profile, capital 1000.0.
- Copied `~/.trading-bot/tbot.sqlite3` **once**, source opened strictly
  `mode=ro` via a `sqlite3` URI connection, destination written with the
  sqlite backup API, into `<worktree>/_ledger_copy/tbot.sqlite3` (164,175,872
  bytes — matches the live file's size at copy time).
- Ran, in a fresh Python process with `sys.path` pointed at this worktree's
  `src/`, `TBOT_DATA_DIR` and `TBOT_SQLITE_PATH` set to the copy,
  `TBOT_ALLOW_WEBULL`/`OPENROUTER_API_KEY`/`TBOT_ALLOW_DATABENTO` forced
  empty, `app._WEBULL_ARMED_AT_START` forced `False`, and
  `socket.socket.connect` monkeypatched to raise (so any network attempt
  would show up as a failure, not silently succeed):
  1. `rebuild_portfolio(conn, 1000.0)` directly — **ok**. Cash
     `934.5100551999999`, 0 open positions.
  2. `tbot.app.build(env=env, read_only=True)` — **ok**. Log: "replayed 50
     fills from the ledger: cash $934.51, 0 open", followed by the expected
     (pre-existing, unrelated to this change) "replay skipped 3 cross-venue
     fill(s)" and "DESK HALTED AT BOOT" messages — both correct given the
     venue is deliberately disarmed for this replay.
  3. **0 network connection attempts** recorded by the blocked `socket.connect`.
- Cross-checked against the **live** bot: `curl http://127.0.0.1:8787/api/account`
  → `"cash":934.5100551999999`. **Matches the replay to the cent.**
- Deleted the copy (`rm -rf _ledger_copy`) immediately after. Confirmed with
  `git status --porcelain --ignored` that nothing but ignored `__pycache__`/
  cache directories remained, then removed those too.
- **Overall replay result: ok.**

## 5. Requirement zero — does the guard ever refuse a legitimate call?

- `armed` defaults to `None` (unguarded) in `DatabentoClient.__init__`, so
  every caller written before this parameter existed — `_status`, `_price`,
  and the entire pre-existing `tests/test_databento_spend.py` suite (which
  passed unmodified in the full run) — is unaffected.
  `test_billable_still_spends_when_armed_is_unspecified` and
  `test_status_and_price_still_work_with_no_arming_state_at_all` cover this
  directly, and both are mutation-proven above (§2, Method B item 1 and
  Method A respectively).
- A genuinely armed host (`TBOT_ALLOW_DATABENTO` set by the real process
  environment, not `.env`) still spends —
  `test_fetch_still_spends_when_the_host_itself_set_the_variable`, mutation-
  proven above (§2, Method B item 2).
- The new guard is reachable only from the manual CLI path (§3), so it cannot
  degrade the trading loop, boot, or replay — there is no legitimate trade or
  cycle for it to refuse in the first place.

## 6. Hygiene / safety

- Live bot (`ai.wybe.tbot`, port 8787) was never restarted, stopped or
  reconfigured; confirmed still `"live":true` after the replay. No order was
  placed, cancelled, amended or previewed at Webull.
- `~/.trading-bot/tbot.sqlite3` was opened only `mode=ro`; the writable copy
  lived under the worktree and was deleted before finishing.
- `.env` and the plist were not touched.
- No other agent's files, the shared scratchpad, or the git stash stack were
  touched. `git stash list` still shows only the pre-existing `stash@{0}` from
  before this session started.
- Working tree is clean and detached at `749ca92`; the only path this session
  adds is this notes file. `git status --porcelain --ignored` before writing
  this file showed nothing.

## Verdict

**safe_to_merge = true.**

- Ruff clean, full suite 5932/0/0/10-skipped, matching the commit's own
  numbers.
- All 6 regression tests are genuinely mutation-proven in both directions
  (fail when the two original defects are reinstated; fail when the fix is
  made over-restrictive in either of the two ways that would violate
  requirement zero; pass, unmutated, with the fix as committed).
- Traced from `tbot.app:main`: the new `raise` is unreachable from boot, the
  trading loop, or `rebuild_portfolio`/`build()` — confirmed both by grep and
  by the repo's own existing structural test, and confirmed empirically by
  actually running the live-ledger replay, which reached `ok`/`ok` and
  matched the live bot's cash to the cent with zero network calls.
