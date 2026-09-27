# WB-4 independent verification (G4 wiring + design §11)

Verifier's notes, 2026-09-24. Commit under test: **`783fa86`** (detached HEAD in my own worktree), on top of `base_tsla` = `20b69fe`.
It has two commits: `f52cf8a` (the build) and `783fa86` (the review fix: the armed router still chose by list position).
I did not read the author's report. Everything below comes from running the code.

> **Where this file is.** The requested path was `<main checkout>/docs/audit/fix-WB-4-verify.md`. The worktree-isolation guard refused a write to the shared checkout, so the notes are in this worktree at `docs/audit/fix-WB-4-verify.md`, and nothing else in the worktree has changed. Copy the file across.

## Verdict: SAFE TO MERGE, with open non-blocking items

| check | result |
|---|---|
| `ruff check src tests scripts` | **clean** (exit 0) |
| Full suite, counted from `--junitxml` | **5,900 testcases, 0 failures, 0 errors, 10 skipped** (suite header agrees) |
| New or renamed test functions | 30 |
| Mutation-proven (fail with the defect reinstated) | **30 of 30** |
| Decorative (pass both ways) | **0** |
| Switch OFF: behaviour unchanged | **yes** for the live configuration (§3). One unconditional change is inert on this host (N5) |
| Path from Webull DATA credentials to any order call | **none** (§4) |
| Ledger replay on one `mode=ro` copy | **ok**: cash **934.51**, 0 open. This matches base src and live `/api/account` to the cent. The copy is deleted |
| Merge-blocking findings | **0** |

---

## 0. What changed (`git diff --numstat 20b69fe 783fa86`)

| file | +/- | change |
|---|---|---|
| `src/tbot/app.py` | +310/-59 | See the list below this table |
| `src/tbot/broker/webull.py` | +61/-5 | `webull_credentials` reads only `WEBULL_{APP_KEY,APP_SECRET,ACCOUNT_ID,ENDPOINT,REGION}_PAPER`; adds `LEGACY_TRADING_ENV_NAMES` and `legacy_trading_env_names_present` |
| `src/tbot/broker/registry.py` | +11/-3 | the error message names the `_PAPER` variables and notes any legacy names present |
| `docs/RUNBOOK-enable-webull-data.md` | +236/-212 | rewritten: arming checklist, every `.env` variable, standby switches, known G5 gap |
| `tests/test_webull_chain_wiring.py` | new, 10 tests | |
| `tests/test_standby_price_sources.py` | new, 9 tests | |
| `tests/test_paper_trading_reads_only_paper_names.py` | new, 9 tests | |
| `tests/test_a_file_could_point_the_paper_adapter_at_a_real_market.py` | +26/-7 | one test renamed to the §11.1 name, one added |
| `tests/test_broker_registry.py`, `tests/test_webull_broker.py` | small | credentials renamed to `_PAPER` |

What the `app.py` change does:
- `_register_sources(registry, env)` registers `cboe_delayed` with `group=CHAIN_GROUP`. It registers `webull_chain` (critical, grouped, `expected_gap_s=900`) only when armed.
- `WebullChainBuilder` is built and inserted into the router only when armed, with `rank_every_cycle=webull_chain_armed`.
- `_webull_chain` raises `SourceNotDue` when no builder was built.
- `_measure_quotes` skips a `webull_chain` book.
- Health `content_ts` is `now - age_s` for a measured book.
- New `_standby_on`, plus `TBOT_STANDBY_CBOE`, `TBOT_STANDBY_PYTH` and `TBOT_STANDBY_STOCKANALYSIS`.
- A boot WARNING when a legacy trading name is set.
- The `_PAPER` names are added to `PROMPT_SCRUBBED_ENV`.

## 1. Lint and full suite (step 1)

- `.venv/bin/python -m ruff check src tests scripts`: "All checks passed!", exit 0.
- `.venv/bin/python -m pytest -q -p no:randomly --junitxml=…`, run from the worktree:
  - Parsed XML: **5,900 `<testcase>`, 0 `<failure>`, 0 `<error>`, 10 `<skipped>`**, 325 s.
  - All 54 in-scope testcases pass: the four touched test files, with parametrisations.
  - `test_webull_quotes.py::test_exactly_one_place_in_the_live_path_reads_this_module` passes, as design §6/G4 requires. All four `test_webull_chain_suite_isolation.py` tests pass.

## 2. Mutation testing (step 2)

**Method.**
- Each mutant is one exact-string edit. I checked that every anchor occurs exactly once.
- I applied the edit to the worktree file, ran the named tests with `-rf`, and restored the file from a byte copy.
- After all runs, `git diff` was empty and HEAD was still `783fa86`.
- The unmutated baseline for these tests is the green full suite in §1.

33 mutants: **32 killed, 1 survived** (A1c, discussed in N8).

| # | defect reinstated | tests that FAILED |
|---|---|---|
| A1a | webull fetcher inserted when unarmed | `test_an_unarmed_host_built_a_router_that_differs_from_today` |
| A1b | `webull_chain` registered when unarmed | `test_an_unarmed_host_built_a_router_that_differs_from_today`, `test_an_unarmed_host_registered_no_webull_chain_health_group` |
| A1c | builder constructed when unarmed (not inserted) | **survived**. The test supplies no reader, so no builder can be built either way (N8) |
| A2 | armed, but fetcher never inserted | `test_the_chain_switch_reached_nothing` |
| A2b | armed, but builder never constructed | `test_the_chain_switch_reached_nothing` |
| A3 | switched-off fetcher returns `None` instead of `SourceNotDue` | `test_the_chain_switch_armed_without_a_reader_raised_source_not_due` |
| A4 | `rank_every_cycle` argument dropped (list-position choice) | `test_the_armed_router_chose_webull_by_list_position_not_measured_quality` |
| A5 | `rank_every_cycle=True` unarmed | `test_an_unarmed_router_kept_first_past_the_bar` |
| A6 | `cboe_delayed` not grouped | `test_an_armed_host_grouped_cboe_and_webull_for_the_ladder`, `test_an_unarmed_host_registered_no_webull_chain_health_group` |
| A7 | `webull_chain` registered ungrouped | `test_an_armed_host_grouped_cboe_and_webull_for_the_ladder` |
| A8 | every `CHAIN_SOURCES` spec grouped | `test_an_ungrouped_source_was_pulled_into_the_chain_group_by_mistake` |
| A9 | overlay re-asks Webull about its own book | `test_the_overlay_asked_webull_about_its_own_book` |
| A10 | `liveness_ts` used as the content clock of a measured book | `test_a_live_stock_print_kept_a_frozen_option_feed_healthy` |
| B1 | `_standby_on` ignores every off spelling | `test_an_explicit_off_spelling_removed_a_standby` (all 6 params) |
| B2 | `_standby_on` flipped to the arming direction | `test_absent_or_unrecognised_kept_a_standby_on` |
| B3 | Cboe standby gate removed | `test_cboe_standby_off_removed_the_chain_source_entirely` |
| B4 | Cboe standby forced off | `test_cboe_standby_default_kept_todays_behaviour` |
| B5 | `pyth_source()` called regardless | `test_pyth_standby_off_removed_the_independent_spot_vote` |
| B6 | Pyth never constructed | `test_pyth_standby_default_kept_todays_behaviour` |
| B7 | stockanalysis flag always True | `test_stockanalysis_standby_off_removed_only_the_spot_vote` |
| B8 | stockanalysis flag always False | `test_stockanalysis_standby_default_kept_todays_behaviour` |
| B9a | `run_once` ignores the flag | `test_stockanalysis_standby_gate_reached_record_quote_spot[0-False]` |
| B9b | `run_once` never records the quote spot | `test_stockanalysis_standby_gate_reached_record_quote_spot[None-True]` |
| C1/D2 | `webull_credentials` reads the legacy plain names | `test_only_the_paper_names_build_credentials`, `test_a_legacy_webull_key_was_read_for_paper_trading`, `test_the_paper_host_the_live_bot_uses_still_builds` (3 params) |
| C2 | partial credential set accepted | `test_a_partial_paper_credential_set_builds_nothing` |
| C3 | DATA key falls back into the trading credentials | `test_the_data_keys_could_ever_reach_the_trading_venue` |
| C4 | `WEBULL_ENDPOINT` dropped from the legacy list | `test_legacy_trading_env_names_pins_the_exact_four`, `test_legacy_trading_env_names_present_names_every_one_set[legacy_env3]` |
| C5 | blank legacy value reported as present | `test_legacy_trading_env_names_present_ignores_blank_and_absent` |
| C6 | legacy key preferred over the `_PAPER` key | `test_a_legacy_name_present_alongside_the_paper_names_is_still_ignored` |
| C7 | no boot warning for legacy names | `test_legacy_webull_trading_keys_were_read_silently` |
| C8 | boot warning unconditional | `test_no_legacy_names_present_logs_nothing_about_them` |
| D1a | paper endpoint read from legacy `WEBULL_ENDPOINT` | `test_a_production_endpoint_in_the_paper_slot_armed_real_money_trading` (all 3 hosts), `test_a_file_could_point_the_registry_adapter_at_a_real_market` |
| D1b | `PAPER_ENDPOINTS` admits production hosts (the structural invariant) | `test_a_production_endpoint_in_the_paper_slot_armed_real_money_trading` |

**Every one of the 30 new or renamed test functions fails on at least one reinstated defect. 30 genuine, 0 decorative.**

## 3. Design conformance, and switch OFF is unchanged (step 3)

**Measured: a build differential on the same ledger copy, base src (`20b69fe`) against head src (`783fa86`), switch unset.**

| | base | head (unarmed) |
|---|---|---|
| router fetchers | `[cboe_delayed, nasdaq_chain, yahoo_chain]` | identical |
| `rank_every_cycle` | False | False |
| chain registry | cboe critical; nasdaq and yahoo non-critical | identical, except that `cboe_delayed.group == "option_chain"`. `group_members("cboe_delayed") == []`, so G3's rule falls back to judging it alone, which is today's behaviour |
| `webull_chain` registered | no | no |
| broker at boot (no venue armed) | `StrandedBookBroker` | identical |
| ladder at boot | L0 | L0 |
| cash / open | 934.51 / none | identical |

**Armed** (`TBOT_WEBULL_CHAIN=1`, fake reader):
- fetchers are `[webull_chain, cboe_delayed, nasdaq_chain, yahoo_chain]` with `rank_every_cycle=True`.
- `webull_chain` is critical, `group="option_chain"`.
- This matches §2, §6/G4 and §9-D1/D2.

**Standby off** (all three `TBOT_STANDBY_*=0`): boot is ok, and Cboe's fetcher raises `SourceNotDue`, so Cboe is never asked. Pyth is never constructed, and the stockanalysis spot vote is gated in `run_once`. This matches §11.3, apart from N2.

**§11.1:**
- Trading reads only `_PAPER` names, and the legacy names get a boot WARNING.
- The sandbox-only invariant is structural: `PAPER_ENDPOINTS = frozenset({DEFAULT_ENDPOINT})`, proven by D1b. `_live_broker` and `_webull_sandbox` return `None` after an ERROR and never raise.
- The DATA keys build no trading credentials (C3).

**This host's `.env`.** I read only the variable names, never a value. The trading names present are `WEBULL_{APP_KEY,APP_SECRET,ACCOUNT_ID,ENDPOINT}_PAPER`, and no legacy plain name is present. The plist holds `TBOT_ALLOW_WEBULL`. A restart after merge therefore still arms the paper venue under the new names, so requirement zero holds for this host.

**Known, disclosed deviation** (runbook §7): the Nasdaq and Yahoo app.py wiring is not removed. Design §4 assigns that to G4; it is inert because both are ToS-disabled. G4's acceptance line "`/api/blockers` shows only `cboe_delayed`" therefore cannot hold until G5.

## 4. Call path from `tbot.app:main` and the safety invariant (step 4)

- **DATA path:** `main` → `build` → `WebullQuotes.from_env(env)` (`app.py:5069`), the only construction.
  - That object feeds exactly two consumers: `WebullChainBuilder(measured_quotes, …)` (`app.py:5086`, armed only) and `_measure_quotes` → `measured_quotes.overlays(...)`.
  - Both return `ChainSnapshot`s to the router and the engine. Neither receives nor returns a broker.
- `webull_quotes.py` imports only `webull.core.client.ApiClient` and `webull.data.data_client.DataClient` (lazily, lines 796-797). There is no `TradeClient`, no `webull.trade` and no `tbot.broker`.
- `webull_chain.py` imports only stdlib, `tbot.compute.*`, `tbot.data.chain`, `tbot.data.chain_router` and `tbot.data.spot`.
- The existing AST safety tests are green in the full suite.
- **Trading path:** `build` → `_live_broker(env, armed=_WEBULL_ARMED_AT_START)`. Arming is read from the host env before dotenv.
  - `webull_credentials` reads only the `_PAPER` names. `WebullBroker` refuses any endpoint outside `PAPER_ENDPOINTS`.
  - No `WEBULL_DATA_*` read exists in `src/tbot/broker/*` (grep, and mutant C3).
- **No path from Webull DATA credentials to any order call exists at `783fa86`.**
- **Code that can raise.**
  - `_webull_chain` raises `SourceNotDue`, and `WebullChainBuilder.fetch` raises `SourceNotDue` or `ValueError`. `ChainRouter.fetch` catches `SourceNotDue` and `Exception` around every fetcher, so a cycle does not raise.
  - `WebullChainBuilder.__init__` does no I/O, so boot cannot raise from it.
  - The replay boots in the unarmed, armed and standby-off modes all completed without raising.
- **Rate budget when both switches are armed.** The builder caps itself at 24 snapshot requests per 60 s. The overlay adds at most 1 request per cycle (`limit=MAX_SYMBOLS_PER_REQUEST`) and skips a `webull_chain` book (A9). That is ≤25 against the sandbox's 30.

## 5. Ledger replay (step 5): **ok**

- The live ledger was opened **once**, as `sqlite3.connect("file:~/.trading-bot/tbot.sqlite3?mode=ro", uri=True)`, and copied with the backup API into `<worktree>/replay_ledger/tbot.sqlite3` (156,307,456 bytes).
- There were no `TBOT_*` or `WEBULL_*` variables in the shell, and no `.env` in the worktree (only `.env.example`).
- `rebuild_portfolio(connect(copy), 1000.0)`: **cash 934.5101, 0 open**, identical on base and head src.
- `tbot.app.build({"TBOT_DATA_DIR": copy_dir, "TBOT_DRY_RUN": "1"})`: **ok**, cash 934.5101, 0 open, on base and on head. It was also ok with head armed (fake reader), and with head standby-off.
- Each boot logged the two expected ERROR lines: the 3 known cross-venue fills were skipped, and the desk halted at boot because no venue was armed in the replay environment. None raised.
- Live `/api/account` (read-only curl) reports cash 934.5100552, which matches to the cent.
- **Copy deleted:** `rm -rf <worktree>/replay_ledger`, including `lessons.json`, `lessons.json.bak`, `trials.json` and `mirror_queue.db`, which `build()` wrote beside it.

## 6. Findings

### Merge-blocking: none

### Open, non-blocking. Settle N1 and N2 before anyone edits `.env` to arm or remove a source

- **N1. `TBOT_WEBULL_CHAIN=0` ARMS the chain.**
  - Measured: `armed_for({"TBOT_WEBULL_CHAIN": v})` returns `{"chain"}` for `"0"`, `"false"`, `"off"` and `"no"`. It arms on any non-empty string, a G1 decision in `webull_quotes.py`.
  - The runbook's table says "off" is the default. Its standby section, directly below, teaches that `0` removes a source. It never says that `=0` arms this switch; it only says "remove the variable".
  - This host's `.env` already carries `WEBULL_DATA_APP_KEY/SECRET/ENDPOINT` and `TBOT_WEBULL_QUOTES`. A `TBOT_WEBULL_CHAIN=0` line would therefore put Webull's book on the (paper) trading path before any §7 gate was measured.
  - Fix: one explicit runbook sentence, or make `armed_for` honour off spellings (a G1 file).
- **N2. §11.3 says "The dashboard/health shows each source's switch state." This is not implemented.**
  - Nothing in `web/` or `ops/` reads the standby switches; their state appears only in the boot-log WARNING.
  - A switched-off Cboe shows on `/api/blockers` as "not asked (no Cboe chain source enabled)", which does not name `TBOT_STANDBY_CBOE`.
  - With `TBOT_STANDBY_CBOE=0` and the chain unarmed, `cboe_delayed` stays registered critical and is never asked. It stays UNKNOWN, which neither `critical_dead` nor `group_impaired` counts, so the ladder does not reflect "no chain source at all".
  - No trade can result, because there is no snapshot and so nothing to propose or price. But stale data must be visibly stale (CLAUDE.md §7).
- **N3. §11.1 says scripts "move together"; two did not fully.**
  - `scripts/webull_preview.py:934` still prints "WEBULL_APP_KEY, WEBULL_APP_SECRET and WEBULL_ACCOUNT_ID must all be set". It reads the correct `_PAPER` names through `webull_credentials`, so only the message is wrong.
  - `scripts/compare_webull_chain.py:205-207` (`--use-trading-credentials`) reads the legacy plain names directly. It is a sandbox data probe and not an order path, but it no longer works on the renamed `.env`.

### Non-blocking, for the record

- **N4.** This host's `.env` holds `TBOT_ALLOW_WEBULL_PAPER`, a name nothing in `src` or `scripts` reads. The arm switch is `TBOT_ALLOW_WEBULL`, from the plist, and it is present. The legacy-name warning does not cover it and the runbook does not mention it, so an operator may believe it matters.
- **N5. The health content-clock change (`if attempt.age_measured:`) is not gated by the switch.**
  - It is inert on this host: Cboe is always `publisher_stamped=False` (`chain.py:1250`).
  - Only Nasdaq can produce a stamped book (`nasdaq_chain.py:902`), and Nasdaq is ToS-disabled here and removed by G5.
  - So "switch off = exactly as before" holds for the live configuration. It does not hold for a host with `TBOT_ALLOW_NASDAQ` set, where Nasdaq's content clock would change from `liveness_ts` to `now - age_s`. That is design §2's intended rule, but it is unconditional.
- **N6. The builder is built with its module default `SelectionBand`, not the config's band.**
  - Design G4 says "the band reuses existing keys", but `single_leg_delta_min/max` and `max_dte` are not passed.
  - The defaults match today's config (0.08-0.65 widened to 0.06-0.70, DTE ≤45).
  - If the config band is later widened, the hot tier will not follow. After arming, that is a "rank only what you can buy" risk.
- **N7.** `ChainSnapshot.age_basis` (WB-2 verifier N-a) still has no reader after G4 wired the builder in. This is provenance computed and read by nobody.
- **N8.** `test_an_unarmed_host_built_a_router_that_differs_from_today` claims "zero `WebullChainBuilder` construction". Mutant A1c (build the builder unarmed without inserting it) survives, because the test hands `build` no reader, so the claim holds vacuously. The test is still genuine through A1a and A1b. A spy on `WebullChainBuilder` with a reader present would prove the claim itself.
- **N9.** Carried from WB-2 (verifier P1 and P2, still open): on a delayed feed the warm sweep is pruned every cycle, and about 11 of 350 trade-band contracts are never asked. These are pre-arming blockers in G2's file, not WB-4's. The runbook's arming checklist does not mention them.

## 7. Hygiene

- The live bot was not restarted, stopped or reconfigured. The only contact was read-only `curl` to `/api/health`, `/api/status`, `/api/blockers` and `/api/account`.
- `.env` and the plist were read for variable **names** only, with `grep -o '^NAME='`. No value was printed or read, and neither file was edited.
- No order was placed, cancelled, amended or previewed. No Webull host was contacted.
- The ledger was copied once, `mode=ro`, and the copy was deleted.
- The mutation edits were restored byte-for-byte: `git diff` was empty afterwards and HEAD was `783fa86`. Caches were removed, and the scratchpad files (base and head src exports, harness, logs) were deleted.
- No merge, rebase or push was done, and no branch was moved. The only file left in the worktree is this one.
