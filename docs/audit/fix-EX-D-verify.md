# Verify EX-D (exits-v2 §7 G-D storage): independent verifier

Commit under test: `ffac2832928ee66a72613fa98e5d8e26a74cc104` (parent `bea9100`), checked out detached in its own worktree.
Design: `docs/audit/DESIGN-exits-v2.md` §1.2, §1.8, §3.5, §7 (G-D), §8.
Every number below comes from a run made in this session. None is taken from the author's report.

**Where this file is.** The harness isolates this agent to its worktree and refused a write to the shared checkout's `docs/audit/fix-EX-D-verify.md`. This file is therefore at `.claude/worktrees/wf_7acb717d-7fd-16/docs/audit/fix-EX-D-verify.md`, untracked. Copy it to the shared path.

## Verdict: SAFE TO MERGE (0 blocking findings)

| check | result |
|---|---|
| `ruff check src tests scripts` | **clean** ("All checks passed!") |
| Full suite (`pytest -q -p no:randomly`, counted from `--junitxml`) | **5936 tests, 0 failures, 0 errors, 10 skipped**, 305 s |
| Tests added or changed by the commit | 19: 18 new, plus `test_postgres_mirror::test_the_real_schema_translates_without_leftovers` (count 12 → 13) |
| Mutation-proven (the defect was reinstated, the named test FAILED, the file was restored, and the test passed again) | **19 of 19**, from 22 mutations |
| Decorative | **0** |
| Switch OFF means unchanged behaviour | **yes**. G-D has no switch. The two production-reachable changes are inert on the real ledger: 0 of 122 `order_key_for` results differ from base, and the backfill result, cash and positions are identical |
| Path from Webull DATA credentials to an order call | **none**. The commit touches no broker, data, app or engine file |
| Ledger replay on one `mode=ro` copy | **ok**: cash **934.5101**, 0 non-zero positions, identical on base and head src. Live `/api/account` reads cash 934.5100552 with 0 open. The copy is deleted |

**Import-path caveat, handled.** The venv's editable install points at the **main checkout's** `src`. `PYTHONPATH` also splits on the `:` in `https:`. The first replay attempt therefore imported the main checkout. It was discarded, the copy was refreshed from the pristine backup, and the replay was re-run with a relative `PYTHONPATH=src`. Every result in this file prints `tbot.__file__` and names the worktree (or the base scratch copy). Pytest's own `pythonpath = ["src", "."]` was also confirmed to resolve to the worktree.

---

## 0. What changed (`git diff --stat bea9100 ffac283`)

| file | +/- |
|---|---|
| `src/tbot/storage/schema.sql` | +67: the `exit_shadow` table, natural key `UNIQUE(venue, occ_symbol, opened_at, rule, bar_ts)`, and two indexes |
| `src/tbot/storage/trades.py` | +277/-9: `PROTECTIVE_EVENT_TYPES`, `protective_base_key`, `record_protective_event`, `next_protective_generation`; `order_key_for` rebuilds the generation base key for a `kind=protective` row; `backfill_fill_limits` skips `kind=protective` |
| `tests/test_protective_event_log.py` | new, 13 tests |
| `tests/test_exit_shadow_schema.py` | new, 5 tests |
| `tests/test_postgres_mirror.py` | BIGSERIAL count 12 → 13 |

## 1. Lint and full suite

- `ruff check src tests scripts`: All checks passed.
- Full suite, counted from junit XML: `tests=5936 failures=0 errors=0 skipped=10`. Exit code 0.

## 2. Mutation proof: each defect reinstated and the named test run

The harness applied exactly one textual mutation. It asserted that the pattern matched **exactly once**, so a mutation that did nothing could not count as a pass. It then ran the named test clean, mutated and restored.

| # | defect reinstated | test | clean / mutated / restored |
|---|---|---|---|
| M1 | generation counted from `accepted` (after the place) instead of the write-ahead `created` | `test_a_generation_was_written_after_the_place_it_named` | pass / **FAIL** / pass |
| M1b | generation count not scoped to `opened_at` | `..._scopes_to_the_lot` | pass / **FAIL** / pass |
| M2 | idempotency key built from `seq` | `test_the_protective_log_wrote_one_event_twice` | pass / **FAIL** / pass |
| M2b | `occurred_at` dropped from a repeatable event's key | `test_a_second_distinct_ratchet_is_not_absorbed_by_the_first` | pass / **FAIL** / pass |
| M3 | `kind=protective` skip removed from `backfill_fill_limits` | `test_a_protective_row_was_read_as_an_entry_limit` | pass / **FAIL** / pass |
| M4 | `order_key_for` returns the raw event-row key | `test_a_stop_that_filled_while_the_bot_was_down_was_booked_as_a_strangers_fill`, `test_a_stop_discovered_via_a_later_event_resolves_to_the_same_key` | pass / **FAIL** / pass (both) |
| M4b | `order_key_for` returns None for protective rows, so the fill falls to the `venue-fill` key | same two tests | pass / **FAIL** / pass (both) |
| M4c | non-protective path returns None | `test_an_entry_orders_key_is_unaffected_by_the_protective_change` | pass / **FAIL** / pass |
| M4d | an unknown id gets an invented key | `test_an_order_id_with_no_history_still_resolves_to_none` | pass / **FAIL** / pass |
| M6a | `protective_base_key` accepts a naive `opened_at` | `test_protective_base_key_refuses_a_naive_opened_at` | pass / **FAIL** / pass |
| M6b | `record_protective_event` accepts a naive `occurred_at` | `test_record_protective_event_refuses_a_naive_occurred_at` | pass / **FAIL** / pass |
| M6c | `record_protective_event` accepts `submitted` | `test_record_protective_event_refuses_an_unknown_event_type` | pass / **FAIL** / pass |
| M6d | `cancel_requested` removed from the `order_events` CHECK | `test_the_protective_event_type_is_in_the_order_events_check_list` | pass / **FAIL** / pass |
| M5a | `venue` removed from the `exit_shadow` key | `test_two_venues_on_the_same_bar_are_two_rows` | pass / **FAIL** / pass |
| M5b | `rule` removed from the key | `test_the_profit_only_and_loss_cut_variants_of_one_rule_do_not_collapse` | pass / **FAIL** / pass |
| M5c | no natural key at all | `test_the_same_bar_written_twice_is_one_shadow_row` | pass / **FAIL** / pass |
| M5d | `resolved DEFAULT 1` | `test_an_unresolved_row_carries_no_exit_price` | pass / **FAIL** / pass |
| M5e | `would_exit_price DEFAULT 0` | `test_an_unresolved_row_carries_no_exit_price` | pass / **FAIL** / pass |
| M7 | the table renamed away | `test_exit_shadow_table_exists` | pass / **ERROR** / pass (the fixture's `migrate` fails because the indexes name a missing table; still a failure) |
| M7b | `exit_shadow` id without AUTOINCREMENT | `test_the_real_schema_translates_without_leftovers` | pass / **FAIL** / pass |

**Result: 19 of 19 tests genuine and 0 decorative.** After the harness finished, `git status` showed no change to tracked files.

What two test names claim, stated precisely (not blocking):
- `test_a_generation_was_written_after_the_place_it_named` guards the **counting** half: `next_protective_generation` counts `created` rows. The **ordering** half, writing `created` before `place_order`, is engine code and belongs to G-C. G-C must keep a test with this name on the engine side.
- `test_a_stop_that_filled_..._strangers_fill`: before this change, `order_key_for` would *not* have produced a `venue-fill|` key for a protective order that had rows. It returned the lowest-`seq` row's own key, and that row never changes, because `seq` only grows. So the practical value of the base-key rebuild is **consistency with the key G-C books a protective fill under in-process**. G-C must book it as `f"{protective_base_key(...)}:{leg}"`, or a restart's rediscovery will not deduplicate. This is a cross-group contract and it needs a G-C test. Mutation M4b (skip protective rows, return None) does reproduce the literal stranger's-fill defect, and this test catches it.

## 3. Design conformance; switch OFF

- §1.2 write-ahead: the key is `protect|{venue}|{occ}|{opened_at}|g{gen}:created`, as designed. The payload `{"kind":"protective","occ","opened_at","gen","stop","limit","qty"}` is as designed, plus `high_water_mark` on a ratchet.
- **Deviation (justified):** `replaced` and `cancel_requested` add `:{occurred_at}` to the key. Without it, a second ratchet would collapse onto the first. M2b shows this.
- §1.2 Restart: `next_protective_generation` returns 1 + the highest `created` gen for (venue, occ, opened_at). It reads from disk every call.
- §1.2 reader audit: both named readers are handled. `order_key_for` resolves a protective row to the generation's base key; it does not skip it, which §1.2 "Restart" requires. `backfill_fill_limits` skips protective rows.
- §3.5 and §8, `exit_shadow`: the key is (venue, occ, opened_at, rule, bar_ts). §3.5 lists 4 columns and §8 adds venue. The row stays unresolved with NULL prices until it resolves.
- **Switch OFF:** no config key reaches G-D. `record_protective_event`, `next_protective_generation` and `exit_shadow` have **zero production callers** at this commit (grep over `src`). The only changes a running bot reaches:
  - `main → build (app.py:4312) → migrate (4368)`: creates `exit_shadow` (0 rows) and runs `_migrate_v8 → backfill_fill_limits`.
  - `build → Engine(known_order_key=_known_order_key)` (app.py:5542) `→ order_key_for` during fill discovery (`Engine._fill_key_base`, engine.py:1767).

  Measured on the real ledger copy:
  - 121 `order_events` rows; **0** payloads with a `kind` key.
  - `order_key_for` base (inlined) vs head over all 122 ids (121 + one unknown): **0 differ**.
  - Fills with a recovered limit: 53/53 on both.
  - `build()` cash and positions identical on base and head.
  - Test guard: `test_an_entry_orders_key_is_unaffected_by_the_protective_change` (proven by M4c).

## 4. Call path, and Webull DATA credentials

- `git diff --stat bea9100 ffac283 -- src/tbot/broker src/tbot/data src/tbot/app.py src/tbot/engine.py` is **empty**.
- G-D code makes no network calls and imports nothing from `broker/` except the existing `base` types.
- `TradeClient` is imported only in `src/tbot/broker/webull.py:1216`, the paper trading adapter. `src/tbot/data/webull_quotes.py` imports only `DataClient` (line 797).
- The path from DATA keys to any order call is unchanged by this commit, and no such path exists.

## 5. Ledger replay

- The live `~/.trading-bot/tbot.sqlite3` was opened **once**, `mode=ro`, and copied with the backup API (158,191,616 bytes) into `<worktree>/replay_ledger/pristine`. The head and base runs used file copies of that copy.
- The shell had no `TBOT_*` or `WEBULL_*` variables, and there is no `.env` in the worktree.
- **Head** src: `rebuild_portfolio(connect(copy), 1000.0)` gave cash **934.5101**, 0 non-zero positions. `tbot.app.build({"TBOT_DATA_DIR": copy, "TBOT_DRY_RUN": "1"})` was **ok**, with the same cash and 0 open. `exit_shadow` was created by migrate with 0 rows.
- **Base** src (a scratch copy of the tree with the parent's `trades.py` and `schema.sql`): identical cash and positions, and no `exit_shadow` table.
- Each boot logged the two known ERROR lines: 3 cross-venue simulator fills were skipped, and the desk halted at boot because no venue was armed. Neither run raised.
- Live `/api/account` (read-only GET): cash 934.5100552, `open_positions: 0`. **This matches to the cent.**
- **Copy deleted:** `rm -rf <worktree>/replay_ledger`, including `mirror_queue.db` and `trials.json`, which `build()` wrote beside it. Afterwards `git status --porcelain --ignored` was empty, apart from this notes file.

## 6. Findings

### Blocking: none

### Open, non-blocking. Settle N1 to N3 in G-C, before protective orders are armed

- **N1. Readers of `order_events` outside `trades.py` do not skip protective rows.** The design's audit named only two readers. Measured with 5 protective events on one order id:
  - `ledger_join._decision_of_order` logs **"order … carries two idempotency keys … the disagreement is recorded"** at WARNING, once for every protective event after the first, on every call from `/api/learning` and the settle paths. That is a false "finding" in the log.
    - It also maps the order to `…|g0:created`, which is not what `order_key_for` returns.
    - Traced: `join_round_trips` looks up only `trip.entry_order_id` (ledger_join.py:182), so no trade or P&L number changes. The effect is log noise only.
  - `roundtrips.order_details` shows a protective order with `limit_price: None, quantity: None` (the payload spells them `limit` and `qty`), under a status such as `cancelled`. The effect is on the dashboard display only.
  - `roundtrips._meta_by_order`, `learning.backfill._entry_meta` and `app._desk_fires_from_ledger` (which reads `qty > 0` only) are unaffected.
  - The files involved are not G-D's. The fix belongs to their owners before the first protective row is written.
- **N2. Built but never called at this commit.** `record_protective_event`, `next_protective_generation` and `exit_shadow` have zero production callers. The §7 sequence expects this (G-C wires them), but it is exactly the pattern CLAUDE.md warns about. There are also gaps no group owns:
  - no storage function writes, resolves or counts `exit_shadow` rows. G-D owns only the schema; G-C owns only `engine.py` and `ops/protection_acceptance.py`.
  - `storage/postgres.py` `_Mirrored` does not list `exit_shadow`, although §8 says "disk first, mirrored".
  - nothing reads the last confirmed stop, limit, qty or HWM back out of protective rows (§1.8 step 1).

  Assign an owner before G-C is called done.
- **N3. Contract wording.** The `record_protective_event` docstring says "Idempotent; never raises". It **does** raise `ValueError` for a naive `occurred_at` or `opened_at`, or an unknown `event_type`, and the tests assert those raises. It never raises on a `sqlite3.Error`. G-C must call it inside a guarded stage (a cycle never raises), or the docstring should be corrected.
- **N4.** A schema comment says "`act` refuses to arm (config default stays `shadow`)". Design §6 sets the `exit_trend_mode` default to `off`. The comment only.
- **N5.** The two test-name scopes described in §2 (the write order and the booking-key contract) must be carried into G-C's own tests.

## Commands (reproducible)

- Suite: `PYTHONPATH=src .venv/bin/python -m pytest -q -p no:randomly -p no:cacheprovider --junitxml=…/full.xml`
- Mutations: the harness `mutate.py` (session scratchpad). It applies one exact-match replacement, runs the named tests through junit, and restores from memory.
- Replay: `copy_ledger.py` (sqlite backup from `file:…?mode=ro`), then `replay.py` (inlined base `order_key_for` diff, `rebuild_portfolio`, `build`).
