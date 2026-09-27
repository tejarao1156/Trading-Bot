# Independent verification: fix W6-5

Commit verified: `5a32b7882c93b1dbae3ed68cb3563e8ec2873085` (detached HEAD in
my own worktree), "Fix W6-5: contract identity is one-to-one in the vendor map
and the harness". Claims to fix `docs/audit/BLIND-RUN-BCD-W6.json` survivors
at flat-array positions 35 and 38 (`unit=backtest`, `index=20` and `index=23`
in that file's own numbering) — both in
`src/tbot/research/opra_symbols.py`:

- position 35: `build_symbol_map` kept whichever row came last when one
  `instrument_id` was defined as two different contracts (last-write-wins on
  identity), silently.
- position 38: `FixtureResolver.arbitrary` used `strike = 300 + i % 200` with
  `right = i % 2`, so ids `i` and `i+200` collided onto the same OCC symbol
  (non-injective fixture identity).

Diff touches exactly two files: `src/tbot/research/opra_symbols.py` (+33/-2)
and `tests/test_opra_symbols.py` (+68 new).

## Summary

| Check | Result |
|---|---|
| `ruff check src tests scripts` | **All checks passed!** |
| Full suite, junitxml | **4,513 tests, 0 failures, 0 errors, 9 skipped** (matches the commit message exactly) |
| Mutation proof, new tests | **3/3 genuine, 0 decorative** (2 catch the reinstated defects, 1 is a requirement-zero guard proven in both directions) |
| Call path from `tbot.app:main` | **Not reachable.** No boot/loop/replay path imports `opra_symbols`; only `scripts/replay_exit_edge.py` (operator CLI) and tests do. |
| Live-ledger replay (copy made once, mode=ro source) | **ok.** `rebuild_portfolio` and `build()` both succeeded; copy and every scratch file deleted afterward. |
| Blocking open items | **0** |

**safe_to_merge = true**

## 1. Lint and suite

```
.venv/bin/python -m ruff check src tests scripts
All checks passed!

.venv/bin/python -m pytest -q -p no:randomly --junitxml=<scratch>/junit-w65.xml
```
Parsed junitxml: `tests=4513 failures=0 errors=0 skipped=9`. This is the exact
number the commit message claims. I did not read the message before running
the suite; I compared afterward and they agree.

## 2. Mutation proofs

For each mutation: edited the source in place, ran the named test(s), captured
the failure, then `git checkout -- src/tbot/research/opra_symbols.py` to
restore. `git diff` was empty after every restore, and `git status --porcelain
--ignored` is empty now (only `__pycache__`/`.pytest_cache`/`.ruff_cache`
directories ever appeared, and those were deleted).

### 2a. `test_an_instrument_id_defined_as_two_contracts_was_kept_as_whichever_came_last`

Mutation: reinstated the original `mapping[iid] = identity.occ_symbol`
(drop the `setdefault` + conflict tracking entirely).

Result: **FAILS** as intended —
```
E       Failed: DID NOT RAISE ValueError
tests/test_opra_symbols.py:208: Failed
```
The other two new tests were unaffected by this mutation (both still passed),
which is correct since they exercise different code paths.

### 2b. `test_the_harness_identity_folded_every_two_hundredth_id_onto_one_contract`

Mutation: reverted `FixtureResolver.arbitrary`'s strike line from
`(300 + i) * 1000` back to `(300 + i % 200) * 1000`.

Result: **FAILS** as intended —
```
E       AssertionError: 4782 ids share a made-up contract with another id
E       assert 200 == 4982
tests/test_opra_symbols.py:253: AssertionError
```

### 2c. `test_the_same_contract_defined_once_per_session_still_builds_its_map` (requirement zero, both directions)

- Passes on the actual fixed code (confirmed in the full-suite run and in an
  isolated run of `tests/test_opra_symbols.py`, 14 passed).
- To prove it actually *guards* the "don't refuse a legitimate trade" direction
  and is not decorative, I additionally mutated the guard to be
  over-broad — `if iid in mapping:` instead of
  `if prev != identity.occ_symbol:` (i.e. flag every repeat, not only a
  genuine contradiction). Result: **FAILS** as intended —
```
E   ValueError: .../defs.csv: 5 rows define an instrument_id already
    defined as a different contract, first few: 1426063843 is both
    TSLA260918C00370000 and TSLA260918C00370000; ...
```
  This is exactly the CLAUDE.md "requirement zero" shape: a guard that could
  refuse a legitimate (repeated, non-contradictory) definition is proven, by a
  failing test, not to do so on the actual shipped code, and proven to *catch*
  it if the guard were made too aggressive.

**Tally: 3 new tests, 3 genuine (mutation-proven both ways where applicable), 0 decorative.**

## 3. Call path from `tbot.app:main`

- `src/tbot/app.py` imports from `tbot.research` only `lab.StrategyLab` and
  `trials.TrialRegistry`. Neither of those imports `opra_symbols`,
  `intraday_exit_replay`, or `option_book_replay` (checked with grep over both
  files — no hits).
- `src/tbot/engine.py` has zero references to `opra_symbols`,
  `intraday_exit_replay`, `option_book_replay`, or `replay_exit_edge`.
- Repo-wide, the only non-test importers of `opra_symbols` are:
  `src/tbot/research/intraday_exit_replay.py` (imports `ContractIdentity`,
  `SymbolResolver`) and `scripts/replay_exit_edge.py` (imports
  `build_symbol_map`, `FixtureResolver`, etc., behind `--build-map` /
  `--prove-pipeline-with-fixture-identity` CLI flags).
- `src/tbot/risk/order.py:193` and `src/tbot/risk/rules.py:879` mention
  `intraday_exit_replay` — confirmed by direct grep that both are **docstring
  prose only**, not imports.
- Conclusion: there is **no path** from `tbot.app:main` (boot, the trading
  loop, or ledger replay via `rebuild_portfolio`/`build()`) into
  `opra_symbols.py`. This is a research/operator-CLI-only module, matching the
  commit's own claim ("No cycle... the live bot does not read this module").
  The new `raise ValueError` on a conflicting definition can therefore only
  ever surface to `scripts/replay_exit_edge.py --build-map`, a one-shot
  operator command that already propagates this function's other
  `ValueError`s — it cannot recreate the launchd-restart-loop near-miss the
  task warned about.

## 4. Live-ledger replay

- Copied `~/.trading-bot/tbot.sqlite3` **once**, opened as `file:...?mode=ro`
  via `sqlite3.connect(..., uri=True)`, using the sqlite backup API into
  `<worktree>/.vtmp/replay_data/tbot.sqlite3` (151,527,424 bytes).
- Set `TBOT_DATA_DIR` to that copy's directory (asserted equal to
  `load_config()["sqlite_path"]`'s parent), left `TBOT_ALLOW_WEBULL` and
  `OPENROUTER_API_KEY` empty, and monkey-patched `socket.socket.connect` to
  raise, so any accidental outbound call would abort the probe rather than
  silently reach a venue. Asserted `tbot.__file__` resolves inside this
  worktree and `app._WEBULL_ARMED_AT_START is False` before calling `build()`.
- `rebuild_portfolio(conn, capital)`: **OK** — `cash=934.5100551999999`. (The
  live `/api/account` endpoint, read-only curl, reported the identical
  `934.5100551999999` at the same moment — the replay reproduces the live
  book to the cent.)
- `build()`: **OK**, returned an `Application`. Logged the expected
  informational/error lines given the venue is disarmed and this is a real
  venue-book ledger being replayed against a simulator-capable build: "no
  OPENROUTER_API_KEY... deterministic path decides", "replayed 50 fills from
  the ledger: cash $934.51, 0 open", "replay skipped 3 cross-venue fill(s)...
  reconcile by hand" (simulator fills that don't belong to this venue book —
  expected reconciliation refusal, not a crash), and "DESK HALTED AT BOOT"
  (expected: the venue isn't armed in this probe). None of these come from
  the diff under review — `opra_symbols.py` and its tests are the only files
  changed, and `build()` never imports that module.
- Live bot check: `curl http://127.0.0.1:8787/api/account` (read-only)
  succeeded and `launchctl list | grep ai.wybe.tbot` still shows the service
  running (pid present, exit status 0). No restart, stop, reconfigure, order,
  `.env` edit or plist edit was performed.
- Deleted the ledger copy and everything `build()` wrote into that directory
  (`mirror_queue.db`, `trials.json`) by removing the whole `.vtmp/` scratch
  directory immediately after the probe.

## 5. Hygiene

- `.pytest_cache/`, `.ruff_cache/`, and every `__pycache__/` created during
  this verification were deleted.
- `git status --porcelain --ignored` in this worktree is now empty.
- `git diff --stat` against the checked-out commit is empty — no source file
  was left modified.
- HEAD is still `5a32b78` detached; no branch was created, merged, rebased,
  or pushed.
- No order was placed, cancelled, amended, or previewed at Webull.

## Conclusion

Ruff clean, full suite green at the exact count the commit claims, all three
new regression tests are mutation-proven genuine guards (including the
requirement-zero direction), the changed code is unreachable from
`tbot.app:main`/boot/replay (so the new `raise` cannot recreate the
launchd-restart near-miss), and a real live-ledger replay through
`rebuild_portfolio` + `build()` succeeds and matches the live account to the
cent.

**safe_to_merge = true**
