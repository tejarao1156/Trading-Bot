# EX-B verification (DESIGN-exits-v2 §7 group G-B: the adapter)

Verifier: an independent agent. It did not write this code and ran it rather than reading the author's report.
- Commit under test: `3fbc70da74aa60dba0d163adb5a4ce04e0de05e3`, detached in the verifier's own worktree.
- Its parent is `base_tsla` = `bea9100`.
- Date: 2026-09-24, about 21:30 ET.

This file was meant for the main checkout's `docs/audit/fix-EX-B-verify.md`. Worktree isolation refused that write, so it is in the verifier's worktree at the same relative path, and it is the only file left there.

## Verdict: SAFE TO MERGE, with open items that must be settled before G-C wires any of this

| check | result |
|---|---|
| `ruff check src tests scripts` | **clean** ("All checks passed!") |
| Full suite, counted from `--junitxml` | **5926 tests, 0 failures, 0 errors, 10 skipped** (329 s) |
| New tests | 8, in `tests/test_webull_protective_generations.py`. The names match the §7 G-B list exactly |
| Mutation proof | **8 of 8 genuine, 0 decorative.** 12 mutations were run and every one failed its named test |
| Switch OFF | Unchanged in every trading sense: 0 venue calls from any gated method. One cosmetic difference: the gen-0 id string is different (see N1) |
| Webull DATA credentials to an order call | **No path.** The diff touches no data code, and it adds no SDK import |
| Ledger replay on one `mode=ro` copy | **ok**: cash 934.5101 and 0 open lots. That matches live `/api/account` (934.5100552) to the cent. The copy was deleted |
| Merge-blocking findings | **0** |
| Must be fixed before G-C calls these methods | N2, N3, N4 |

## 0. What changed (`git diff --numstat base_tsla...3fbc70d`)

| file | +/- | change |
|---|---|---|
| `src/tbot/broker/base.py` | +42/-11 | `protective_client_order_id(..., gen=0)` now digests `...\|g{gen}` and rejects a negative gen |
| `src/tbot/broker/webull.py` | +540/-29 | See the list below this table |
| `tests/test_webull_protective_generations.py` | +347 (new) | 8 tests. The fake venue is imported from `tests/test_protective_adapter.py` |

The `webull.py` changes:
- `_VenueBudget` and `PROTECTIVE_VENUE_BUDGET_LIMIT_60S = 30`.
- A `gen` kwarg on `protect`, `reprice_protection`, `release_protection` and `protection_state`.
- `protect` makes one open-list read instead of two.
- `reprice_protection(confirm_by_detail=False)`.
- New methods:
  - `cancel_protective`, which is not gated by the switch;
  - `lot_is_clear`, which asks both read paths;
  - `adopt_protection`, which scans gen 0 to `max_gen` over one shared read;
  - `protective_order_detail(risk_reducing=...)`, which is Path 2 and is budget-gated;
  - `last_open_rows()`, a cache written by `_read_open_rows` and by `reconcile`.

## 1. Lint and full suite (step 1)

- `ruff check src tests scripts`: clean.
- The suite ran as `PYTHONPATH=src .venv/bin/python -m pytest -q -p no:randomly --junitxml=...` from the worktree. Parsed from the XML: `tests=5926 failures=0 errors=0 skipped=10`.
- The 8 new cases ran and passed. They pass `gen=`, which the base code does not accept, so the run imported the worktree's `src` and not the main checkout.
- Note for later verifiers: a bare `.venv/bin/python -c "import tbot"` run from the worktree resolves to the **main checkout's** `src`, because of the editable install. Only pytest's `pythonpath=["src"]` or an explicit `PYTHONPATH=src` makes it import the worktree's code.

## 2. Mutation proof (step 2)

Each mutation was applied to a sandbox copy of `src` and `tests`, only the named test was run, and the file was then restored. The real worktree was never mutated while the suite was running.

| test | mutation (the defect put back) | result |
|---|---|---|
| `test_a_cancelled_protective_id_was_reused_and_the_venue_refused_it` | drop `\|g{gen}` from the digest (the F3 defect) | FAILS |
| same | `protect` ignores `gen` and always digests gen 0 | FAILS |
| `test_two_resting_sells_on_one_lot_went_short` | turn off the contract backstop (`if resting:` → `if False:`) | FAILS |
| `test_a_replace_was_confirmed_on_the_http_status_alone` | always return the echoed replace body | FAILS |
| `test_the_open_order_list_was_read_once_per_position_per_cycle` | put back `protect`'s second open-list read | FAILS |
| same | `_read_open_rows` stops writing the cache | FAILS |
| `test_a_trail_ratchet_spent_the_budget_an_exit_needed` | the budget never refuses an optional call | FAILS |
| same | the budget also refuses risk-reducing calls | FAILS |
| `test_a_restarted_process_could_not_find_its_own_second_generation_stop` | adoption scans gen 0 only | FAILS |
| same | adoption reads the open book once per generation | FAILS |
| `test_the_two_read_paths_disagreed_and_the_lot_was_called_clear` | clear on Path 1 alone (skip the detail loop) | FAILS |
| `test_a_disarmed_adapter_could_not_withdraw_its_own_stop` | `cancel_protective` honours the switch | FAILS |

**8 of 8 tests are genuine and 0 are decorative.** Two caveats:
- `test_two_resting_sells_on_one_lot_went_short` guards the contract backstop, which existed before this commit. What is new is the multi-generation framing of that check, not the backstop itself.
- Part of `test_the_open_order_list_...` asserts that `protection_state(open_rows=rows)` makes no fresh read, and that behaviour predates this commit. The `protect` double-read part and the cache part are new, and each was proven by its own mutation.

## 3. Design conformance and switch OFF (step 3)

### Switch OFF

- Probe P6, with the same fake venue and the adapter disarmed: `protect`, `reprice_protection`, `release_protection`, `protection_state` and `adopt_protection` all return NONE. The venue saw **0** open-list reads, 0 places, 0 replaces, 0 cancels and 0 detail reads.
- Nothing outside `webull.py` calls a new method: grep across `src` and `scripts` for `adopt_protection`, `lot_is_clear`, `cancel_protective`, `last_open_rows` and `protective_order_detail` finds nothing.
- The engine's existing calls (engine.py:2942, 2982, 3206, 3284, 3427, 3722) pass no `gen`, so they get the default of 0.
- The only switch-off side effect is that `reconcile` and `_read_open_rows` now also store their rows in memory. No call was added.
- The existing disarmed tests in `tests/test_protective_adapter.py` pass.

### Conformance to §1 and §7 G-B

- All 8 named tests from §7 exist, and each guards the mistake it is named after.
- §1.2 id shape: `|g{gen}` is appended to the same digest, as designed.
- §1.6 two read paths: implemented in `lot_is_clear`, but see N2.
- §1.8 adoption, case (a): implemented. Case (c), two or more sells, is not surfaced; see N3.
- §1.9 `cancel_protective` works while disarmed and never cancels on an unreadable book, as designed.
- §1.10 budget: only partly implemented; see N4.
- Honestly scoped: nothing in the engine advances `gen` yet. That is G-C's file, so in the live call path the F3 reuse still exists (engine.py:3375 re-places under gen 0). **G-B supplies the capability, and F3 is not fixed end to end until G-C wires it.** It is harmless today because the switch is off.

## 4. Call path and credentials (step 4)

The call chain from `tbot.app:main` is `build()`, then the Webull branch of broker construction (app.py:281-306), then `WebullBroker(**webull_credentials(env), protective_orders_enabled=protective)`. `registry._webull_sandbox` (registry.py:148-210) builds it the same way.
- `webull_credentials` reads only the `*_PAPER` names (WB-4).
- Every new venue call (`get_order_detail`, `cancel_order`, `list_order_open`) goes through `self._api()`. That is the `TradeClient.order_v3` built at webull.py:1356-1373 with the connect and read timeouts, on the PAPER app key.
- The data path, `src/tbot/data/webull_quotes.py`, imports only `webull.data.data_client.DataClient` and is untouched by this diff.
- The diff adds no import of `webull.*` or `TradeClient` anywhere.
- **No path runs from Webull DATA credentials to any order call.**
- Pre-existing and not new: the adapter relies on the SDK client's timeouts and has no per-host breaker of its own. The new calls inherit exactly the same protection as the old ones.

## 5. Ledger replay (step 5): ok

- The live ledger was opened **once**, as `sqlite3.connect("file:~/.trading-bot/tbot.sqlite3?mode=ro", uri=True)`, and copied with the backup API into `<worktree>/replay_ledger/tbot.sqlite3` (158,294,016 bytes).
- The shell had no `TBOT_*` or `WEBULL_*` variables, and the worktree had no `.env`.
- `rebuild_portfolio(connect(copy), 1000.0)` gave cash **934.5101** and 15 position entries, **0 of them with nonzero quantity**.
- `tbot.app.build({"TBOT_DATA_DIR": copy_dir, "TBOT_DRY_RUN": "1"})` returned **ok** (`Application`). It logged "replayed 50 fills from the ledger: cash $934.51, 0 open".
- It also logged the two expected ERROR lines: the 3 known cross-venue fills were skipped, and the desk halted at boot because no venue was armed. Nothing raised.
- Live `/api/account` (read-only curl) reports cash 934.5100552, which matches to the cent. Live `/api/protection` reports `armed:false` with no rows, and `/api/positions` returns `[]`.
- **The copy was deleted:** `rm -rf <worktree>/replay_ledger`, including the `trials.json` and `mirror_queue.db` that `build()` wrote beside it.

## 6. Findings

### Merge-blocking: none

### N1. The gen-0 id changed, and the docstring says it did not (docs; a hazard during the switch-over)

- Measured with the fixture position:
  - pre-fix id `87816e22748cfe7962b37e6381835570`;
  - `protective_client_order_id(..., gen=0)` is now `080d42faf868de4276fd0c20d5f9cdbb`.
- The design asks for this (§1.2 appends `|g{gen}` to every generation). But `protect`'s docstring (webull.py around line 2228) says the default gen of 0 "keeps the id it always computed", and that is false.
- Consequence: a protective order placed by the old code and still resting when the new code starts would not be matched by id.
  - The contract backstop (`resting_sell_on`) would still refuse a second sell, so there is no double sell.
  - But the engine would read the order as foreign, and exits would wait on it: the 9/21 shape.
- It is harmless today, because the switch is off, there are no positions, and orders are DAY. **Do not merge or restart while a protective order rests under the old id.**
- Fix: correct the docstring. Optionally, have `adopt_protection` also try the legacy id.

### N2. `lot_is_clear` can never say "clear" for a generation that was never placed (must fix before G-C)

- The method asks Path 2 about every generation from 0 to `max_gen`, and any UNKNOWN makes the answer `None`.
- §1.2 says a crash between the write-ahead and the send "only burns a generation number". The venue has never heard of a burned generation, so its detail read errors or comes back empty, which is UNKNOWN.
- Probe P2:
  - `max_gen=1`, gen 0 CANCELLED, gen 1 detail raising "order not found": the result is `None`.
  - The same with an empty detail body: also `None`.
- If G-C passes `max_gen` = the highest recorded generation, one burned generation makes the lot permanently not-clear. Exits then wait for ever, which is exactly the 9/21 deadlock.
- The design says "every **live** generation". The method should take the explicit set of generations that were sent (from `order_events` 'accepted' or 'created'), or treat a not-found detail for a never-accepted generation as not live.

### N3. `adopt_protection` hides "two sells on one lot" (§1.8(c)) (must fix before G-C)

- Probe P3: gen 0 and gen 1 both WORKING. `adopt_protection` returns gen 0 WORKING and says nothing about a second sell.
- §1.8(c) requires FAULT, a cancel of every generation except the highest stop, and never a new place.
- It returns a single `Protection`, so a caller cannot see the second sell unless it also counts sells on the contract itself.
- Fix: return every WORKING generation, or a count, or UNKNOWN with a reason.

### N4. The §1.10 budget is only partly built (must fix before any optional ratchet is wired)

Four gaps:
- **Only one endpoint is metered.** Only `"detail"` is budgeted. The optional ratchet's own `replace_order` is not gated. Probe P4: with a limit of 1, five `reprice_protection` calls sent five replaces. The open-list, place and cancel calls are not counted either. §1.10 says optional calls are refused once *an endpoint* is ≥ 70% used.
- **Failed calls are not counted.** `record()` runs only after a successful call. Probe P5: six optional detail calls that each came back 429 were all sent against a limit of 2. F2 warns that repeated 429s risk an IP-level block. A 429 still used a slot.
- **The production limit is not wired.** `protective_venue_budget_limit_60s` is never passed by `app.py` or `registry.py`, so production would run on the sandbox figure of 30 per 60 s, not on 2 per 2 s.
- **Dead code.** `_last_open_rows_at` is written in three places and read nowhere, so a consumer of `last_open_rows()` cannot tell how old the cache is.

### Non-blocking, for the record

- **N5.** `lot_is_clear` is not gated by the switch. While disarmed it makes one open-list read and one detail read (probe P7). The calls are read-only and consistent with §1.9, but no test states it.
- **N6.** No new test states that the *new* methods make no venue call with the switch off. That was proven here by probe P6, not by the suite.
- **N7.** The test-file header says "every one was mutation-tested". This verification confirms that claim for all 8.

## 7. Cleanup

- Every file the verifier created in the worktree was removed: the mutation sandbox, the probes, the runner scripts, the junit XML, the ledger copy and the pytest, ruff and `__pycache__` caches. This notes file is the only exception.
- `git status --porcelain --ignored` shows only this file.
- Nothing was committed, merged, rebased or pushed.
- The live bot was not touched; only read-only GETs to `/api/protection`, `/api/positions` and `/api/account` were made.
- No order was placed, cancelled, amended or previewed. Every venue in every test and probe was the scripted `FakeVenue`.
