# WB-3 independent verification, round 2 (G3 shared logic, §2, §9-D1/D2)

Commit under test: `226610e59b15c5b4fbb6325cc8f4b36970994ecf`, checked out detached in the verifier's own worktree (`wf_ad7afca2-571-3`).
- It is a merge of `base_tsla` (`33bfeb8`, through REST-5) into the WB-3 fix branch. `git merge-base HEAD base_tsla` = `33bfeb8` = `base_tsla`, so it descends from the current base.
- Branch commits: `9e8b65c` (build), `54bd44d` (review fix), `6c92b2e` (merge), `eb89676` (round-1 verifier fixes B1/B2/B3), `226610e` (merge).
- Files changed against `base_tsla`: `src/tbot/compute/confidence.py`, `src/tbot/data/chain_router.py`, `src/tbot/ops/health.py`, 5 new test files, and 1 modified test file (`tests/test_the_cross_check_never_reached_its_partner.py`). These are all files G3 owns. No `app.py`, no `webull_quotes.py`, no new imports.
- **Where this note lives.** The harness refuses writes to the shared checkout, so this note is in the verifier's worktree at `docs/audit/fix-WB-3-verify.md`. The shared checkout's `docs/audit/fix-WB-3-verify.md` still holds the round-1 notes, which are identical to `fix-WB-3-verify.round1.md`. Copy this file over it.

## Verdict: SAFE TO MERGE (0 blocking findings)

| check | result |
|---|---|
| `ruff check src tests scripts` | "All checks passed!", exit 0 |
| Full suite, counted from junit XML | **5,579 tests, 0 failures, 0 errors, 10 skipped**, 191.8 s, pytest exit 0 |
| New tests | 28 new, plus 2 existing tests modified |
| Mutation-proven | **28 of 28 new tests are genuine, 0 decorative.** The 2 modified tests still catch their original defect. |
| Matches design §2 / §6-G3 / §9-D1/D2 | yes (§3) |
| Switch off (live configuration), behaviour unchanged | **yes, measured.** A base-vs-new differential gave 3,000/3,000 identical ladder results, 200/200 identical router selections on the live fetcher shape, and 200/200 identical `assess_data` results on unstamped books (§3). |
| Path from Webull DATA credentials to an order call | none added (§4) |
| Live-ledger replay on a single `mode=ro` copy | **ok.** `rebuild_portfolio` gave cash 769.64 and 1 position. `build()` gave cash 769.64 and 1 position. The copy is deleted. |

---

## 1. Lint and suite (measured)

- `ruff check src tests scripts` exited 0.
- The full suite ran from the worktree with `.venv/bin/python -m pytest -q -p no:randomly --junitxml=…`.
  - Parsing the XML: 5,579 `<testcase>`, 0 `<failure>`, 0 `<error>`, 10 `<skipped>`. The suite header agrees: tests=5579, failures=0, errors=0, skipped=10.
- `pyproject.toml` sets `pythonpath = ["src", "."]`. I checked that the worktree's own `src/tbot` is the one imported.

## 2. Mutation testing

**Method.**
- The tree was rsync'd to the scratchpad, and every mutant was applied to that copy, never to the worktree.
- For each mutant I applied one exact-string edit (the string had to occur exactly once), then ran the five new WB-3 files, the modified file, `tests/test_chain_router.py` and `tests/test_health.py` (91 tests), and restored the file.
- The baseline run of those 91 tests: 0 failures.

### Kill matrix (new tests)

| # | new test | killed by (defect reinstated) |
|---|---|---|
| 1 | `test_a_dead_standby_did_not_hold_the_desk_shut_while_the_primary_was_healthy` | H1 `critical_dead` ignores group; H2 `group_impaired` ignores group |
| 2 | `test_a_degraded_standby_also_does_not_hold_the_desk_shut` | H2 |
| 3 | `test_the_group_rule_is_symmetric_a_dead_primary_is_covered_too` | H1, H2 |
| 4 | `test_the_group_still_shuts_the_desk_when_every_member_is_dead` | H5 any peer covers, even a dead one |
| 5 | `test_a_dead_standby_still_names_itself_in_the_l4_reason_string` | H6 `dead_but_covered` always empty (also H1, H2) |
| 6 | `test_a_healthy_group_names_no_standby_as_down` | H7 the L4 reason always appends "standby down" |
| 7 | `test_a_degraded_peer_does_not_excuse_a_source_from_the_impaired_list` | H3 a DEGRADED peer covers in `group_impaired` |
| 8 | `test_an_unknown_peer_does_not_cover_a_dead_critical_source` | H4 an UNKNOWN peer counts as alive (also H5) |
| 9 | `test_an_ungrouped_critical_source_still_shuts_the_desk_alone` | H8 `group_members` ignores group identity (also fails 7 tests in `test_health.py`) |
| 10 | `test_an_ungrouped_non_critical_source_still_caps_the_ladder_at_reduced` | H8 |
| 11 | `test_a_group_with_no_other_member_registered_behaves_as_ungrouped` | H9 a lone grouped member is treated as covered |
| 12 | `test_a_healthy_source_with_no_group_cannot_be_covered_out_of_the_impaired_list` | H8 |
| 13 | `test_a_realtime_book_was_charged_for_disagreeing_with_a_delayed_one` | R1 no age-gap check; R4 bound raised to 1,000 s |
| 14 | `test_two_books_at_the_same_delayed_floor_are_still_compared` | R3 gap check always skips |
| 15 | `test_the_gap_check_reads_the_same_ceiling_age_the_ranking_used` | R1, R3 |
| 16 | `test_the_gap_check_used_the_ceiling_age_not_the_raw_claim` | R2 gap on raw `data_age_s` instead of `_ceiling_age` |
| 17 | `test_a_wing_row_nobody_can_buy_aged_the_whole_book` | C1 whole-book oldest stamp (the pre-fix code); C4 |
| 18 | `test_a_stale_stamp_inside_the_band_still_binds` | C4 in-band stamps ignored |
| 19 | `test_an_empty_band_falls_back_to_the_whole_books_oldest_stamp` | C2 empty band gives no measurement |
| 20 | `test_the_oldest_in_band_stamp_is_read_not_the_freshest` | C3 `min` instead of `max`; C4 |
| 21 | `test_the_default_reproduces_first_past_the_bar_exactly` | K1 default `rank_every_cycle=True` |
| 22 | `test_a_worse_first_listed_source_is_not_even_ranked_against_a_better_one` | K1 (also R3) |
| 23 | `test_turning_it_on_asks_every_fetcher_and_picks_the_best` | K2 flag ignored, first-past-the-bar always |
| 24 | `test_off_still_matches_the_pinned_cross_check_cadence` | K1 (also R3) |
| 25 | `test_rank_every_cycle_did_not_double_fetch_the_losing_source` | K3 the answered snapshot is not reused by the cross-check |
| 26 | `test_rank_every_cycle_did_not_double_fetch_a_losing_source_that_failed` | K4a not-due loser not recorded; K4b raising loser not recorded; K4c `None` loser not recorded; K4d cross-check re-asks a `None` entry. Each is killed separately. |
| 27 | `test_a_source_below_the_bar_ranked_on_measured_quality_when_asked_every_cycle` | K6 keep the first candidate |
| 28 | `test_full_bar_clearers_are_ranked_by_measured_quality_not_tradeable_count` | K5 the pre-B1 tuple (tradeable before quality); K5b the base tuple; K6; K7 `below_bar` always True |

**Modified existing tests.**
- `test_the_cross_check_never_reached_a_partner_the_same_cycle_had_asked` and `test_the_missing_cross_check_cost_three_points_of_every_rating` were re-aged so that the partner sits within 120 s of Cboe.
- I reinstated their original defect: `Fetcher.get` drops the cached body on a not-due skip (`replay = None`, `fetch.py`). **Both fail.** They also fail under R3 and K6, so they still exercise the cross-check.
- The modification did not weaken them.

### Surviving mutants (test gaps, not code defects)

Each survivor was then run against the **full 5,579-test suite**, and each survived there too.

| mutant | what it means |
|---|---|
| K9: drop `clears_bar` from the head of the rank tuple | The docstring promises that in rank mode a source clearing the full bar always outranks one that does not. **No test pins that.** A probe confirms the code holds it: A (score 0.786, 95% two-sided, clears the bar) against B (score 0.808, 19.5% two-sided, fails the bar). The real code picks A in both list orders. The mutant picks B, flagged `below_bar`. Non-blocking, because the flag is off and nothing wires it yet. It should be pinned before G4 turns rank mode on (N2). |
| K8: report `rank[3]` (tradeable count) as quality | The reported `ChainSelection.quality` on the fallback path is untested anywhere. That gap already existed on base. This build moved the tuple and kept index 2 correct. The differential in §3 shows the live path's reported quality is byte-identical to base on 200/200 scenarios (N3). |
| H10: `group_members` treats any grouped source as a peer | Only one group exists in the design, so this is not reachable today (N8). |
| C5: median instead of max | This is equivalent on the two-row fixture, where `sorted[n//2]` is the max. It is not a meaningful survivor. |

## 3. Design conformance and switch-off equivalence

### Design (§2, §6-G3, §9-D1/D2)

- **Cross-check fix.**
  - `CROSS_CHECK_MAX_AGE_GAP_S = 120.0`.
  - No agreement is recorded when the two books' `_ceiling_age` differ by more than 120 s.
  - The check runs after the existing past-ceiling skip.
  - A delayed-vs-delayed pair (901 s vs 915 s) is still compared.
- **Data score fix.** The measured age is the oldest stamp inside the tradeable band. When the band is empty it falls back to the whole book. `ChainSnapshot.measured_age_s` is unchanged, and so are R9 and `quote_age_for`.
- **Ladder group (D1).**
  - `SourceHealth.group` and `register(group=)` exist.
  - Critical counts as dead only when no member of its group is HEALTHY or DEGRADED.
  - A grouped source counts as impaired only when no member is HEALTHY.
  - An UNKNOWN peer covers nothing.
  - A dead standby with a live peer yields `L4_FULL, "all observed sources healthy (standby down: cboe_delayed)"`.
  - Ungrouped sources and single-member groups use the base rule.
- **D2.** `rank_every_cycle` asks every fetcher, ranks on (clears bar, meets `min_tradeable`, score, tradeable), and never re-asks a fetcher inside the same `fetch`. It is off by default, and G4 is to set it. The whole snapshot always comes from the one chosen source.
- **Out of scope for G3, as the design assigns:** the `get_chain` `content_ts` change, the registration with `group="option_chain"`, and setting the flag all belong to G4 (`app.py`).

### Switch off: base vs this commit, same seeded scenarios, two processes

The probe is `diffprobe.py`, run once with `base_tsla`'s `src` and once with this commit's `src`.

| scenario set | cases | differ |
|---|---|---|
| Ladder `_target` + `critical_dead` on random registries: 1-8 sources, random critical/sparse/cadence, random success/failure histories, no `group` | 3,000 | **0** |
| Router, **live fetcher shape** `[cboe_delayed, nasdaq_chain (SourceNotDue), yahoo_chain (SourceNotDue)]`, Cboe aged 3-5,000 s, sometimes raising or returning None. Compared chosen, quality, below_bar, beyond_ceiling, attempts, agreement, sources_agreeing | 200 | **0** |
| `assess_data` on unstamped books (no `quoted_at`), mixed ages, delays and cross-source errors | 200 | **0** |
| Router with 2-3 sources **all answering** (NOT the live shape) | 300 | 178 |

**The live fetcher shape is the one running.** A read-only `GET /api/blockers` shows `cboe_delayed` at 68% quality, below the bar and used anyway. It also shows `nasdaq_chain: not asked (switched off: robots.txt …)` and the same for `yahoo_chain`. Live `/api/confidence` shows `measured_age_contracts: 0`, so no row carries a stamp. On that configuration the change is inert, and measured so.

The 178 multi-source differences split into two groups:
- **163 are the intended cross-check gap:** agreement is no longer recorded because the ceiling ages differ by more than 120 s. This is §2 G3, and the design places it in both modes.
- **15 are a changed below-bar fallback winner in default mode (N1).** An example: base picks f0 (score 0.625, 283 tradeable); this commit picks f1 (score 0.698, 160 tradeable). Both have at least `min_tradeable`. The B1 fix reordered the rank tuple for both modes, not only for rank mode.

## 4. Call path and the credentials-to-order question

- `tbot.app:main` → `build()` → `ChainRouter(fetchers=[("cboe_delayed", _cboe), ("nasdaq_chain", _nasdaq), ("yahoo_chain", _yahoo)], publish_chosen=…, count_tradeable=…)`.
  - `rank_every_cycle` is not passed, so it stays False.
  - `_register_sources` does not pass `group`.
  - `CapabilityLadder._target` is the only reader of `critical_dead`, `group_impaired` and `dead_but_covered`. A grep of `src/` finds no other consumer.
  - `assess_data` is called by the router, `marketview` and four `web/api.py` reads, all on real `ChainSnapshot` / `OptionQuote` objects. `OptionQuote` is a slots dataclass with `quoted_at`, so the new per-row reads cannot hit an AttributeError.
- **No new raise path.**
  - The band-scoped age is the same subtraction `ChainSnapshot.measured_age_s` already did, over a subset of the rows.
  - The new health methods use `.get`.
  - `_ceiling_age` is documented never to raise, and it is the only thing the gap line calls.
- **Imports.** `git diff base_tsla HEAD -- src` adds or removes no import lines. The three modules import only stdlib, `tbot.compute.*`, `tbot.config`, `tbot.data.chain`, `tbot.data.events` and `tbot.market_calendar`. None of them imports `webull`, `tbot.broker`, `webull_quotes` or `TradeClient`. This diff creates no path from Webull DATA credentials to any order call. The existing AST safety tests are green in the full suite.

## 5. Ledger replay

- The live ledger was copied **once**, via `sqlite3.connect("file:~/.trading-bot/tbot.sqlite3?mode=ro", uri=True).backup(...)`, into `<worktree>/replay_ledger/tbot.sqlite3` (149,983,232 bytes).
- It ran under `env -i HOME=… PATH=/usr/bin:/bin`: no `TBOT_*` or `WEBULL_*` in the environment, and only `.env.example` (no `.env`) in the worktree.
- This commit's src:
  - `rebuild_portfolio(connect(copy), 1000.0)`: **ok**, cash **769.64**, 1 position.
  - `tbot.app.build(env={"TBOT_DATA_DIR": copy_dir, "TBOT_DRY_RUN": "1"})`: **ok**, cash **769.64**, 1 position.
  - `build()` logged the expected ERROR "DESK HALTED AT BOOT" (lots at webull with a simulator adapter) and did not raise.
- The same copy (not a second one) replayed with `base_tsla`'s src: cash 769.64, 1 position `TSLA260928C00395000 x2`. This is identical.
- The live `/api/account` (read-only) reports cash 769.6350, which matches to the cent.
- **Copy deleted** (`rm -rf <worktree>/replay_ledger`).

## 6. Non-blocking findings (for the record and for G4)

- **N1. The default-mode claim is overstated.**
  - The `rank_every_cycle` docstring says: "with it off the router must behave exactly as it did before this field existed."
  - That is true for the live shape (only Cboe answers), measured at 200/200.
  - It is false for multiple answering sources: 15/300 below-bar fallbacks pick a different winner, because quality now ranks ahead of the raw tradeable count in both modes.
  - No test pins either order in default mode: the K5b base tuple survives every default-mode test.
  - It is inert in every planned configuration. Nasdaq and Yahoo are robots-disabled today and G5 deletes them. Once armed, G4 runs rank mode.
  - Recommend correcting the docstring, or restricting the reorder to rank mode.
- **N2. Rank mode's "a full-bar clearer always outranks a non-clearer" is untested** (K9 survives the full suite; the probe in §2 shows the property is real). Pin it before G4 arms rank mode.
- **N3. `ChainSelection.quality` on the fallback path is untested** (K8). This gap already existed on base. Today the value is correct, and identical to base on the live path.
- **N4. The 120 s gap against measured Cboe ages.**
  - The replay copy holds 1,472 recorded `cboe_delayed` `chain_summary.data_age_s` values: p10 916, p50 944, p90 1,049, p99 2,895, and 10.3% above 1,035 s.
  - A delayed Webull at the sandbox's measured 901-915 s would therefore skip the cross-check on roughly 1 cycle in 10.
  - A real-time Webull would never be cross-checked, so its agreement term stays at the single-source 0.85 (-0.030 on the data score).
  - This is what the design intends. It is stated here so that nobody reads the missing agreement clause as a fault once the switch is armed.
  - The removed test comment recorded a live Nasdaq 900 s vs Cboe 1,150 s pair. That gap of 250 s would now be refused.
- **N5. `group` is not serialised on `/api/health`** (that is `web/api.py`, not a G3 file). With G4 armed, a DEAD critical `cboe_delayed` row would show next to an L4 level, and only the ladder reason string ("standby down: cboe_delayed") explains why. G4 or the dashboard should expose `group` or a "covered" flag (CLAUDE.md §7).
- **N6. Band-scoped freshness with the existing overlay armed.**
  - The overlay (`TBOT_WEBULL_QUOTES`, a separate switch, not armed live) stamps held positions.
  - A held contract outside the band with a stale stamp no longer ages the book score.
  - R9's per-order `quote_age_for` is unchanged, so the order gate still sees it.
  - The design's acceptance line anticipates this ("inert without … out-of-band stamps").
- **N7. Dormant until G4.**
  - No `src` writer yet passes `group=` or sets `rank_every_cycle=True`.
  - The upstream/downstream check (writer, reader, restart, per-venue) has to be verified at G4, together with the `get_chain` `content_ts` change.
  - The registry is rebuilt at boot, so `group` needs no persistence across a restart.
- **N8.** Mutant H10 (isolation between groups) survives, because only one group exists.

## 7. Housekeeping

- The live bot was not touched. I made only read-only GETs to `/api/health`, `/api/confidence`, `/api/blockers`, `/api/status` and `/api/account`.
- No order was placed, cancelled, amended or previewed. No `.env` or plist was touched.
- No branch was moved, merged, rebased or pushed. The worktree is a clean detached `226610e`, apart from this note.
- Mutations, probes and both replay scripts ran from a scratchpad copy, which is deleted.
