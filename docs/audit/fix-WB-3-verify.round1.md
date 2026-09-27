# WB-3 independent verification (G3 shared logic, §2, §9-D1/D2)

Commit under test: `54bd44dcaf192439c4b63beee4ad41c5581972ba` (detached, in the verifier's own worktree).
Its merge-base with `base_tsla` is `3da8cfe`; `base_tsla` has since moved to `4bdf5c6`, so a rebase or re-verify is needed before merge regardless.
Files changed: `src/tbot/compute/confidence.py`, `src/tbot/data/chain_router.py`, `src/tbot/ops/health.py`, 5 new test files, 1 modified test file. These are exactly the files G3 owns.

Note: the harness would not let this agent write into the shared checkout. These notes are therefore at
`.claude/worktrees/wf_e7bed07f-3e0-13/docs/audit/fix-WB-3-verify.md`, and they are the only file left in that worktree.

## Verdict: NOT SAFE TO MERGE (3 blocking findings open)

The suite and lint are green, the replay is ok, and with the switch off the change is inert. But the §9-D2 ranking mode does not implement D2 ("the router picks the better measured book"). Its review fix is also incomplete, and the §2 L4 reason string was never built. All three live in files G3 owns. G4 owns only `app.py`, so if these merge as they are, no later group can fix them.

| check | result |
|---|---|
| `ruff check src tests scripts` | All checks passed, exit 0 |
| Full suite (counted from junit XML) | tests=5249, failures=0, errors=0, skipped=12, 297 s |
| New tests | 21 new, plus 2 existing tests modified |
| Mutation-proven | 20 of the 21 new tests; 1 decorative |
| Switch off, behaviour unchanged | yes (see §3) |
| Path from Webull DATA credentials to any order call | none added (see §4) |
| Live-ledger replay | `rebuild_portfolio` ok, `build()` ok |

## 1. Lint and suite

- `ruff check src tests scripts` exited 0.
- The full suite ran from the worktree with `pytest -q -p no:randomly --junitxml=...`.
- Counts come from the XML: tests=5249, failures=0, errors=0, skipped=12.
- A probe test confirmed that under pytest `tbot` resolves to this worktree's `src/`, not the main checkout's.

## 2. Mutation proof: each defect reinstated in an isolated copy, named tests run, then restored

| mutant (defect reinstated) | tests that FAILED |
|---|---|
| M1 `critical_dead` ignores the group | dead_standby_did_not_hold..., group_rule_is_symmetric... |
| M2 impaired ignores the group (old ladder rule) | dead_standby..., degraded_standby..., symmetric... |
| M3 `group=None` treated as one shared group | ungrouped_critical..., ungrouped_non_critical..., healthy_source_with_no_group... |
| M3d dead peers cover each other (group never dead) | group_still_shuts_the_desk_when_every_member_is_dead |
| M3e a lone group member counts as covered | a_group_with_no_other_member_registered_behaves_as_ungrouped |
| M4 no age-gap check in `_cross_check` | a_realtime_book_was_charged..., gap_check_reads_the_same_ceiling_age... |
| M4c gap check refuses every pair | two_books_at_the_same_delayed_floor..., gap_check..., and both modified cross_check_never_reached tests |
| M5 whole-book oldest stamp scored (old code) | a_wing_row_nobody_can_buy_aged_the_whole_book |
| M5b freshest in-band stamp instead of oldest | the_oldest_in_band_stamp_is_read_not_the_freshest |
| M5c empty band has no fallback | an_empty_band_falls_back_to_the_whole_books_oldest_stamp |
| M5d in-band stamps ignored | wing_row..., a_stale_stamp_inside_the_band_still_binds, oldest_in_band... |
| M6a `rank_every_cycle` ignored (first-past-the-bar always) | turning_it_on_asks_every_fetcher_and_picks_the_best |
| M6b cross-check does not reuse the snapshot (double fetch) | rank_every_cycle_did_not_double_fetch_the_losing_source |
| M6e default flipped to True | default_reproduces..., worse_first_listed..., off_still_matches_the_pinned_cross_check_cadence |

**Surviving mutants: no test fails.**

- **M6c:** in rank mode, keep the first candidate instead of the best.
- **M6f:** drop quality from the rank.
- **M6g:** pick the LOWEST quality among ties.

  Nothing tests that ranking picks the better book. `test_turning_it_on_asks_every_fetcher_and_picks_the_best` asserts only that both fetchers were asked, never which one was chosen.
- **M6d:** a ranked winner is always flagged `below_bar=True`. Nothing asserts that a winner which clears the bar is not flagged.
- **M3b:** a DEGRADED peer lifts `group_impaired`, where the design says only a HEALTHY one may.
- **M3c:** an UNKNOWN (never-asked) peer counts as alive for `critical_dead`. This matters. A registered but never-answering `webull_chain` would then cover a dead Cboe and open the desk. The code is correct today, but the rule is unguarded.
- **M4b:** the gap is computed on the raw `data_age_s` instead of the ceiling age. `test_the_gap_check_reads_the_same_ceiling_age_the_ranking_used` still fails under M4, so it is genuine, but its stated claim about ceiling versus raw age is not proven.

**Decorative, 1:** `test_a_source_below_the_bar_ranked_on_measured_quality_when_asked_every_cycle`.

- It passes under M6a (flag ignored) and under M6c (rank mode keeps the first).
- Its `stale_first` book is 1,500 s old. That is past the 1,200 s ceiling, so it is never a ranked candidate at all.
- The test therefore pins pre-existing below-bar behaviour, not the new mode.

**The 2 modified existing tests** (`test_the_cross_check_never_reached_its_partner.py`):

- Both still pass, and both still fail under M4c, so they still exercise a real cross-check.
- The fixture change is justified by the new gap rule.
- The comment's arithmetic is wrong. It says `now` moves "399s earlier", giving 1,210 s, with the books "60s apart". The code uses 359 s, which gives 1,250 s and a 70 s gap. It still clears both gates.

## 3. Design conformance, and switch off

**Matches the design:**

- `SourceHealth.group`.
- `critical_dead` is dead only when no member of the group is HEALTHY or DEGRADED.
- `group_impaired` is impaired only when no member of the group is HEALTHY.
- Single-member and ungrouped sources behave as before.
- `CROSS_CHECK_MAX_AGE_GAP_S = 120` on ceiling ages.
- Band-scoped measured age falls back to the whole book when the band is empty.

**Switch off, proven by running it:**

- The only thing that turns the group rule or the ranking mode on is G4 wiring, which does not exist yet.
- `app.py` is unchanged by this diff. It registers sources with no `group=`, and it builds `ChainRouter(...)` without `rank_every_cycle`, so the default is `False`.
- On the replayed `build()`: 29 sources, 0 grouped. `critical_dead` and `group_impaired` equal the old expressions exactly. The ladder target was `L4 "all observed sources healthy"` (at boot every source is UNKNOWN).
- The off-state tests (`test_the_default_reproduces_first_past_the_bar_exactly`, `test_off_still_matches_the_pinned_cross_check_cadence` and `test_a_group_with_no_other_member_registered_behaves_as_ungrouped`) are all mutation-proven.

**Two always-on changes, and whether they are inert live:**

- **Cross-check age gap.** Inert live. I read `/api/blockers` read-only: `nasdaq_chain` and `yahoo_chain` are "not asked (switched off)", so the cross-check has no partner.
- **Band-scoped measured age in `assess_data`.** This changes a score only when a vendor-stamped row outside the band is older than both the in-band stamps and the assumed age.
  - Today only the Webull quote overlay stamps rows.
  - `/api/blockers` mentions no Webull, and the chain attempt says "age assumed". So the overlay appears to be unarmed, but **I did not verify this directly**.
  - The ledger replay does not go through `assess_data`.

**Blocking findings:**

- **B1. The §9-D2 ranking picks by tradeable count before measured quality.**
  - The rank tuple is `(clears_bar, tradeable>=min, tradeable, score)`.
  - Probe with `rank_every_cycle=True`: a 3 s-old book scoring 0.96 with 349 tradeable LOST to a 300 s-old book scoring 0.873 with 350 tradeable. `chosen=cboe_delayed`.
  - With equal tradeable counts it picked correctly, in both list orders.
  - The design lets hot coverage go down to 0.90, and Webull selects on an estimated delta. So a one-contract difference is the normal case, and a delayed Cboe book would routinely beat a real-time Webull book whenever both clear the bar.
  - D2 says "the router picks the better measured book".
  - No test guards the choice (M6c, M6f and M6g all survive).
- **B2. The WB-3 review fix is incomplete: in rank mode a failed loser is still asked twice per cycle.**
  - `asked_this_cycle` records only non-empty snapshots.
  - Probe counts for a loser that raised `TimeoutError`, returned `None`, or raised `SourceNotDue("breaker open")`: 1 call with the flag off, **2 calls with it on**, in every case.
  - A timing-out Cboe therefore pays its timeout twice inside one cycle's budget.
  - The docstring claims "`_cross_check` never asks it again this cycle", which is false for failures.
- **B3. The §2 L4 reason string was not built.**
  - The design says a dead standby "appears in the L4 reason string ('standby down: cboe_delayed')".
  - Probe: Cboe DEAD (critical, grouped) and Webull HEALTHY gives `(L4_FULL, 'all observed sources healthy')`.
  - That is a false statement on the operator's view, against CLAUDE.md §7 ("stale data is always visibly stale").
  - It is a reporting defect, not a money defect. It is blocking only because `health.py` belongs to G3 and no later group owns it.

**Non-blocking observations:**

- **N1. The 120 s gap may suppress the delayed-Webull-versus-Cboe comparison the design says is kept.**
  - The old test comment recorded a live pair at 900 s against 1,150 s, a 250 s gap. That pair would now be skipped.
  - Cboe's live age right now is about 1,004 s.
  - Whether a ~905 s Webull stays within 120 s of Cboe is unmeasured. It belongs in §7-M9.
- **N2. Measurement mislabelled.** The `CROSS_CHECK_MAX_AGE_GAP_S` docstring and the new test's module docstring say "Cboe measured 901-915s in the sandbox". The design attributes 901-915 s to the delayed **Webull** sandbox. This is a provenance mislabel.
- **N3. New raise path in `assess_data`, theoretical.**
  - It now calls `snap.ingest_ts` directly on the stamped in-band path, where the old code used `getattr(snap, "measured_age_s", None)`.
  - Only a stand-in snapshot with no `ingest_ts` but stamped, in-band, real quotes could raise here.
  - No such caller was found (`chain_router`, `marketview`, `web/api.py`), and the full suite is green.

## 4. Call path, and the Webull safety invariant

- `tbot.app:main` → `build()` → `ChainRouter(fetchers=[cboe, nasdaq, yahoo], publish_chosen, count_tradeable)` (app.py:4621) and `registry.register(...)` (app.py:2170, no group).
- The changed modules import only stdlib, `tbot.compute.*`, `tbot.data.chain`, `tbot.config`, `tbot.data.events` and `tbot.market_calendar`. None imports `webull`, `tbot.broker` or `webull_quotes`.
- `app.py`, `tbot/broker/*` and `webull_quotes.py` are untouched by the diff.
- The existing AST safety tests in `tests/test_webull_quotes.py` passed in the full run.
- No path from Webull DATA credentials to an order call is added.
- No new `raise` statement exists in the changed source. The ladder and the router paths are arithmetic over existing state.

## 5. Live-ledger replay

1. **Copy.** `~/.trading-bot/tbot.sqlite3` was copied ONCE, opened as `mode=ro` and read through `sqlite3.backup`, into the worktree: 148,652,032 bytes. `tbot.__file__` was asserted to be under the worktree.
2. **`rebuild_portfolio(db.connect(copy), 1000.0)`: ok.** Cash 769.6350342, 1 open.
3. **`build({TBOT_DATA_DIR: copy dir, TBOT_DRY_RUN: "true"})`: ok.**
   - It returned an `Application` and logged "replayed 48 fills from the ledger: cash $769.64, 1 open".
   - The pre-existing ERROR about 3 cross-venue simulator fills appeared, as on earlier verifications.
4. **Cleanup.** The copy was deleted. The replay path (`storage/trades.py`) imports none of the changed modules, so the replay is identical by construction.

## 6. Hygiene

- The live bot was only read, through read-only `GET /api/health`, `/api/status` and `/api/blockers`.
- `.env`, the plists and the launchd job were not touched.
- No order was placed, cancelled, amended or previewed.
- Every verifier file was deleted from the worktree: mutation copy, probes, junit, ledger copy and caches.
- This notes file is the only file left. HEAD is `54bd44d`.

## 7. What must change before merge

- **B1.** Among books that clear the bar, rank on measured quality (score), not raw tradeable count. Add a test in which a fresher book with one fewer tradeable contract wins, and in which list order does not matter.
- **B2.** Record every fetcher attempted in the ranking loop, failures included, so `_cross_check` never re-asks one that raised, returned `None`, or was not due. Extend the double-fetch test to all three cases.
- **B3.** Build the L4 reason string "standby down: <name>" when a grouped critical source is DEAD but covered, with a test.
- **Also:**
  - Replace the decorative below-bar test.
  - Add tests that kill M3b, M3c, M6d and M4b.
  - Fix the N2 provenance label and the modified test's comment arithmetic.
