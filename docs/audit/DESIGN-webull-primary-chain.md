# DESIGN: Webull as the primary option-chain source

Architect's design, 2026-09-24, against `base_tsla` at `40e86d1`. It contains no code and makes no commits.
Line numbers are from that tree. W1, W3 and REST are merging, so the numbers will drift; the function names will not.
CLAUDE.md outranks this document. Section 8 lists the places where the operator's decisions press against a rule.

---

## 0. Facts this design rests on

Items marked **MEASURED** were measured in this session. Everything else is cited.

| # | fact | source |
|---|---|---|
| F1 | The live bot is at **L2**. `cboe_delayed` is DEAD and critical: `staleness_s` 135,949 (36,802 s of market time), `consecutive_failures` 0, so it answers 200 with frozen content. Its book claims 2,265 min. | MEASURED, read-only `GET /api/health` and `/api/blockers` |
| F2 | On the captured full Cboe book (`tests/fixtures/tsla_chain_20260903.json.gz`, 4,720 contracts): the trade band (abs(delta) 0.08-0.65, DTE ≤45) is **350** contracts, 18 requests. The research band (0.02-0.70, DTE ≤60) is **602**, 31 requests. The research band with both legs at every strike is **992**, 50 requests. Everything is 4,720, 236 requests. | MEASURED, scratchpad `universe_measure.py` |
| F3 | GEX on the same book: full book net **$734.6M**, flip **$343.53**. Research band, single leg: $448.7M (-39%), flip $356.10 (+$12.57). **Both legs: $607.8M (-17%), flip $342.14 (-$1.39).** The regime read was positive in all three. Parity spot agrees within $0.03 in all three. This is **one book (n=1): a sanity check, not a finding.** | MEASURED, same script |
| F4 | The split as designed in §1, on the same book: hot (single leg, abs(delta) 0.06-0.70, DTE ≤45) = **410**, 21 requests a cycle. Warm (the both-legs research universe minus hot) = **582**, 30 requests a sweep, which is 5 cycles at 6 a cycle. Total **28 requests a cycle**. | MEASURED, same script |
| F5 | Sandbox stock snapshot `quote_time` was 17:03:26.933Z against a probe start of 17:03:27.150Z, so ≤0.22 s old. Depth and tick stamps from the same run agree. **n=1, sandbox only.** | MEASURED, probe raw JSON |
| F6 | On the one liquid row, option `quote_time` (16:48:27.450Z) ≠ `last_trade_time` (16:48:29.749Z). That answers, for this row only, the open question at `webull_quotes.py:475-483`. Illiquid rows are unmeasured. | MEASURED, probe raw JSON |
| F7 | Listing page 1 held 1,000 rows but only 5 expiries (2026-12-18 to 2028-01-21). The near expiries are on later pages, so **the listing must be paged to the end.** | MEASURED, probe raw JSON |
| F8 | The SDK opens a new `requests.Session` per call (`webull/core/http/response.py:126`). `auto_retry` defaults to False, which means NO_RETRY_POLICY. With retries on, it would `time.sleep` inside the cycle (`webull/core/client.py:315-316`). | read |
| F9 | `robots.txt`: `api.webull.com` and `api.sandbox.webull.com` both return HTTP 404 `{"error_msg":"404 Route Not Found"}`. Access is by issued key, so the governing document is Webull's OpenAPI agreement. **I have not read it.** | MEASURED 2026-09-24 |
| F10 | **`nasdaq_tsla` is a news RSS feed** (`www.nasdaq.com/feed/rssoutbound`, `sources.py:1533-1540`), not a stock quote as the brief says. It duplicates no Webull data. | read, contradiction recorded |
| F11 | The data score `assess_data` = 0.35·freshness + 0.25·greeks + 0.20·quotable + 0.20·agreement (`confidence.py:527`). Freshness is 1 - age/1200. The measured age is the **oldest** stamped row in the whole book (`chain.py:734-749`, `confidence.py:473-493`). | read |
| F12 | `ChainRouter.fetch` is first-past-the-bar in list order: quality ≥0.70, two-sided ≥0.30, tradeable ≥20, inside the 1,200 s ceiling (`chain_router.py:622-704`). Only `fetch` attempts reach health (`app.py:4714-4793`). Cross-check fetches still write Cboe health through `fetch_chain` (`sources.py:2650-2651`). | read |
| F13 | L3's confidence ceiling is 0.75, which equals the act bar (`health.py:120-122`, `app.py:2189-2191`). **Any impaired source therefore stops trading in practice.** | read |

---

## 1. How the Webull ChainSnapshot is built each cycle

There is one new module, **`src/tbot/data/webull_chain.py`**. It is a pure builder. It imports no `webull.*` SDK and no `tbot.broker`. Its source must not contain the string `webull_quotes`, because `tests/test_webull_quotes.py:255-285` allows only `app.py` to read that module, and that test stays as it is. The builder takes a *reader* by duck type (the protocol is in §6/G2). All network access with DATA keys stays in `webull_quotes.py`, where the AST safety tests already apply.

**Universe (the listing).** `reader.list_contracts("TSLA", pagination_key)` pages through the listing until no key comes back (F7).
- **Kept:** `root_symbol == "TSLA"`, `def_type == "STANDARD"`, multiplier 100, status LISTING, and `expiration_date ≥ market_date(now)` using the Eastern date.
- **Persisted:** `data_dir/webull_listing.json` holds `market_date`, `fetched_at` and the rows. It is written to a temp file and renamed atomically.
- **Reused** after a restart when it has the same market date and is less than `LISTING_MAX_AGE_S = 4 h` old.
- **Cold (no usable listing):** fetch every page in one cycle inside the budget. That is about 5 pages at 0.5-0.8 s. If the budget runs out first, raise `SourceNotDue("webull listing loading: page k")`. Nothing is wrong with the source, so the attempt is recorded as not asked, not as a failure.
- **Warm refresh:** at most 2 pages a cycle, while the old listing keeps serving. The new listing is swapped in only when it is complete.
- A new market date is loaded on that date's first *due* cycle. Out of session the closed-market backoff (`engine.py:888`) lets that happen before the open, so the open does not pay for it.
- The SDK's `start_date`, `end_date` and `strike_price_*` filters exist, but their documented meaning is contradictory. They are not relied on.

**Which contracts are quoted.** A deterministic function `select_universe(listing, ref_spot, atm_iv_by_expiry, now, held, band)` produces two tiers:
- **Hot, asked every cycle:** the held open positions first, then contracts with 0 ≤ DTE ≤ `max_dte` (45, `config.py:323`) and estimated abs(delta) in **[0.06, 0.70]**. That is the traded band 0.08-0.65 (`config.py:313-314`) plus a margin for delta drift between cycles. It is ordered by DTE, then closeness to spot, then symbol. 410 contracts on the fixture, 21 requests (F4).
- **Warm, swept:** both legs of every (expiry, strike) where either leg has estimated abs(delta) in [0.02, 0.70] and DTE ≤60. That is the recorded research band (`config.py:904-906`), widened to both legs because GEX needs the in-the-money legs (F3). Hot contracts are excluded. `WARM_REQUESTS_PER_CYCLE = 6` batches go per cycle, stalest first, so a full sweep takes about 5 cycles, roughly 5 minutes (F4).
- **Delta estimate:** use the last Webull vendor delta for the contract if it is under 10 min old. Otherwise compute a Black-Scholes delta (`tbot.compute.greeks`) at `ref_spot`, using that expiry's median at-the-money IV from the last Webull book. On a cold start use a constant `COLD_IV` that is **chosen by measurement on the fixture** (G2 acceptance), not from memory. Code computes this; no model is involved.
- **Reference spot:** the Webull stock snapshot. If that fails, use the previous Webull book's spot for selection only, provided it is under 5 min old. Otherwise raise `SourceNotDue`.

**Batching and rate.** Symbols go in chunks of 20; the reader already chunks (`webull_quotes.py:713`).
- Requests are **serial**, with no threads in v1. The SDK's thread safety is unverified, and the budget below fits serial calls.
- Per cycle: 1 stock request, 21 hot, up to 6 warm, and listing pages only when due. That is 28 requests on the fixture, or 3.1-6.5 s at the measured 110-231 ms per 20-symbol request. At the worst measured latency the tail of the warm batches is simply not asked that cycle.
- `BUDGET_S = 6.0` wall clock. It is checked **before** each request, never after, as in `chain_router.py:626`.
- The budget fits inside the router's 12 s deadline, leaving at least 5 s for the Cboe standby, and inside the 15 s ingest budget alongside news at 5 s (`engine.py:528`, `config.py:420`).
- A per-cycle memo means a second `fetch(now)` with the same `now` asks nothing. The router's cross-check would otherwise re-ask Webull within the same cycle.

**Assembling the book.** Every field comes from Webull alone.
```
source            "webull_chain"   (not "webull_quotes": that string is the overlay's stored field-source id)
ingest_ts         wall clock when the last hot batch returned (aware UTC), not the cycle start
snapshot_ts       min(median quote_time of quotable HOT rows, ingest_ts - declared_delay_s)
                  -> worse of measured and declared; a contradiction > 60 s is logged
publisher_stamped True; assumed_delay_s 0.0      -> age_is_measured True, calendar floor inert (market_calendar.py:399)
quotes            hot rows from this cycle + warm rows from the sweep cache; EVERY row keeps its own
                  OptionQuote.quoted_at = venue quote_time (never restamped); field_sources empty
spot              parity.implied_spot(hot quotes, at the book's instant, reference=stock price);
                  if parity refuses: stock price only when the book's median age <= 60 s, else NO book
underlying_last   Webull stock snapshot price; underlying_last_ts its quote_time
underlying_realtime  age <= spot.MAX_PYTH_STAMP_AGE_S (30 s) -> True; older -> False; unstamped -> None
greeks_source     "vendor"; solved_rates {}; greeks_solved_at None
```
**R9 applies per contract.** `quote_age_for` takes the worse of `data_age_s` (the median) and each row's own stamp (`chain.py:751-810`). A fresh row is never scored younger than the median, and a stale row carries its own age. `OrderIntent.quote_age_s` already reads this value. Nothing in `storage/*` needs to change: the option book already writes `quoted_at`, `source` and `age_is_measured` (`option_book.py:249-299`).

**Partial failure.** No source is ever mixed into the book.
- A failed batch leaves its contracts absent. The gap is never filled from Cboe or from an older book.
- Hot coverage = hot rows answered and readable ÷ hot rows asked. **Below 0.90, the builder returns `None`** and logs a reason ("hot coverage 61%"). The router records the failure and asks Cboe.
- Warm rows older than `WARM_MAX_AGE_S = 900 s` are dropped, not shown.
- An open breaker raises `SourceNotDue("<host>: breaker open")`, following the `_cboe` pattern at `app.py:4487-4498`, so a skipped cycle earns no failure history.
- A listing failure falls back to the last complete listing. If no listing exists at all, the fetch fails honestly.
- Each cycle logs one line: requests, seconds, hot and warm coverage, measured versus declared age, stock age. **The log is the reader** for that line, following the precedent at `app.py:4683-4694`.

---

## 2. Router: Webull versus the Cboe standby, and health

**Selection.** The router fetchers become `[("webull_chain", …), ("cboe_delayed", _cboe)]` when armed, and `[("cboe_delayed", _cboe)]` when disarmed.
- The router itself is not changed. Webull wins only if it clears the measured bar on every cycle: quality, two-sided share, tradeable ≥20, and the 1,200 s ceiling.
- If it does not, Cboe is asked, and the best measured source wins. If both are past the ceiling, the freshest is used and flagged.
- Cboe is not asked when Webull clears the bar. It is still asked by the cross-check, at most once per 600 s.
- This conflicts with CLAUDE.md in a way the operator should see; see §8-D2.

**How a delayed Webull compares with a real-time one.** Both are judged by the same measured age.
- **Real-time** (production, unmeasured): age is a few seconds, so freshness is about 1.0 and the score is about 0.97.
- **Delayed** (sandbox measured 901-915 s): the score is about 0.71. That is right at the 0.70 bar, so some cycles fall **below the bar**. Cboe is then asked, and Webull still wins whenever Cboe is frozen or past the ceiling.
- **Past 1,200 s:** it cannot win (ceiling), and R9 refuses entries.

**Cross-check fix (G3).** Comparing a 3-second-old Webull book with a 900-second Cboe book measures 15 minutes of market movement, not a disagreement between sources. Charging that to the agreement term would zero it. Change `_cross_check` so that no agreement is recorded when the two books' ceiling ages differ by more than `CROSS_CHECK_MAX_AGE_GAP_S = 120 s`. This follows the existing past-ceiling skip at `chain_router.py:883-890`. A delayed Webull against Cboe is still compared.

**Data score fix (G3).** Warm rows can be up to 5 minutes older than hot rows. Under F11 the oldest stamp ages the whole book's score, even though no warm row can be bought. Score the measured age over the **tradeable band**, as the greek term already is (PRD T6, `confidence.py:398-405`). Fall back to the whole book when the band is empty. Warm rows keep their stamps for R9 and for the research record.

**Health.** In `get_chain`:
- For a source whose book is **measured** (`attempt.age_measured`), `content_ts = now - age_s`, which is the option quotes' own median stamp.
- Otherwise, today's rule stays: `liveness_ts` or `now - age_s` (`app.py:4760-4791`).
- Without this change, a live **stock** print would keep a frozen **option** feed reading healthy.
- `webull_chain` is registered only when armed, with `expected_gap_s = 900`. That is the only cadence measured so far (sandbox). It is tightened to the measured 90th percentile after arming (§7-M1).

**Capability ladder (G3).** `SourceHealth` gets a `group`. `cboe_delayed` and `webull_chain` both use `group="option_chain"`, and both are critical.
- A critical source counts as dead only when **no member of its group is alive** (HEALTHY or DEGRADED).
- A grouped source counts as impaired (L3) only when **no member of its group is HEALTHY**.
- A dead standby shows on `/api/health` and appears in the L4 reason string ("standby down: cboe_delayed"). It does not lower the level while a peer is healthy.
- Ungrouped sources and single-member groups behave exactly as today.
- **This is what lets the bot open again while Cboe is frozen (F1).** It is a trading-path change; see §8-D1.

---

## 3. Spot: decided by evidence

This tree gives spot two roles, and the question has to be answered for each.

1. **The book's own underlying** is the number marks are corrected toward (`correction_spot`, `chain.py:602-620`). It must come from the **same vendor** as the book (`app.py:4228-4235`). For a Webull book this is the **Webull stock snapshot**. It was measured at ≤0.22 s in the sandbox (F5, n=1). Pyth cannot fill this role: using it would mix sources inside the snapshot.
2. **The independent vote** is a veto only (`spot.py:21-26`, `app.py:4243-4249`). It is **Pyth**: live in production, median 0.49-0.56 s, worst 1.09 s over 13 polls (`spot.py:50-52`). With Pyth removed, the rotation is empty. `refusal_reason` then reads that as uncorroborated, and **no mark would ever be corrected**. Webull is **not** added to the rotation, because a source vouching for itself is a defect already named in `chain_router.py:752-758`.

**Decision:** Webull is primary for the book's own spot. Pyth stays as the independent check. It is not a duplicate and it is not a standby. On Cboe-standby cycles, `underlying_realtime=False` switches the correction off, exactly as today.

---

## 4. Removing nasdaq_chain, yahoo_chain and nasdaq_tsla

What is removed is the **connection**. Stored provenance strings (`"nasdaq_chain"` on about 1.5M recorded rows) are identifiers and are never renamed. The pure parsers stay, because tests, `scripts/measure_struck_at_drift.py` and the replay read recorded payloads.

| reference | action | what replaces the reader |
|---|---|---|
| `app.py:95,113` imports; `4040-4050` clients and enabled flags; `_yahoo` 4501-4520; `_nasdaq` 4522-4579; router entries 4623-4624 | delete (G4) | the router list from §2 |
| `sources.py:1699-1710` yahoo_chain spec, `1732-1758` nasdaq_chain spec, `184-191` `_nasdaq_allowed` | delete (G5) | health registry: `webull_chain` when armed |
| `sources.py:1533-1540` nasdaq_tsla (news RSS, F10) **together with** `news.py:131,191,465` | delete in one change (G5, **after REST merges**). `test_a_reliability_prior_for_a_source_with_no_fetcher` fails if only one side is removed. | nothing; it was disabled with read timeouts |
| `nasdaq_chain.py:973-1126` `nasdaq_allowed`, `NasdaqChainClient`, `_URL`, `_HEADERS`, `httpx` import | delete (G5). Keep `parse_nasdaq`, `quotes_struck_at`, `ASSUMED_DELAY_S`. | — |
| `yahoo_chain.py` (only `app.py` imports it in src) | delete the module and its dedicated tests (G5) | — |
| `spot.py:34-41,222-230` `nasdaq_allowed` and its docstring bullet | delete (G5) | — |
| `scripts/measure_quote_overlay_effect.py:87-95` (live Nasdaq fetch), `scripts/validate_requirements.py:1588`, `test_selfcheck.py` | remove the live-fetch path and the class-path reference (G5) | — |
| tests using the clients or `TBOT_ALLOW_NASDAQ`: `test_a_source_that_answers_is_not_a_source_we_are_permitted_to_call.py`, `test_yahoo_chain_edges_waiting_for_the_source_to_return.py`, `test_the_book_was_priced_at_the_instant_it_arrived.py` (client parts), `test_the_nasdaq_parser_hid_what_it_could_not_read.py` (client parts), `test_spot_rotation.py`, `test_pyth_spot.py`, `test_the_chain_router_vouched_for_what_it_never_compared.py`, `test_app.py`, `test_fetch.py`, `test_health.py`, `test_web.py` | delete the client and spec assertions. Keep the parser assertions. Replace them with the G5 guard test. | — |
| dashboard (`web/`) | only comments and prose name them (`api.py:264,3784`, `index.html:976-989`). No code change. The rows disappear because the registry no longer holds them. | `/api/health`, `/api/blockers` |

---

## 5. Switches, rollback and the safety invariant

- **`TBOT_WEBULL_CHAIN`** (new) is a host environment variable, read like `ARM_KEY` (`webull_quotes.py:163-169`), never a config-table row. When set, Webull is the first chain source.
- **`TBOT_WEBULL_QUOTES`** (existing) arms the overlay only, and its behaviour does not change.
- `WebullQuotes.from_env` builds **one** reader when **either** switch is set. A single function, `armed_for(env) -> frozenset({"quotes","chain"})`, in `webull_quotes.py`, is read both by `from_env` and by `app.py`, so one decision has one answer. `app.py` keeps exactly one `WebullQuotes.from_env(env)` (existing test). The overlay and the chain share that one instance, so there is **one per-host breaker**.
- **Defaults:** both switches unset. The endpoint defaults to the sandbox. Tunables are module constants in `webull_chain.py` (BUDGET_S 6.0, HOT_MIN_COVERAGE 0.90, WARM_REQUESTS_PER_CYCLE 6, WARM_MAX_AGE_S 900, LISTING_MAX_AGE_S 14,400, CROSS_CHECK_MAX_AGE_GAP_S 120 in the router). There are no new config keys. The band reuses existing keys.
- **Disarmed, the bot behaves exactly as today.** The fetchers are `[cboe]`, `webull_chain` is not registered, and the Cboe-only group gives the same ladder. The cross-check never had a working partner, since Nasdaq and Yahoo raise `SourceNotDue`, so nothing changes there. No stamps means `assess_data` is unchanged. The only visible difference is that the two "not asked (switched off)" rows leave `/api/blockers`.
- **Rollback:** unset `TBOT_WEBULL_CHAIN` and restart. It is a configuration change only. The G5 deletions are not reversible by configuration, but those sources are already off by law.
- **Safety invariant: nothing built from DATA keys can trade.**
  - The existing AST tests stay: no trade import, no order-method names, no `account_id` (`tests/test_webull_quotes.py:57-91`).
  - The new reader methods (`list_contracts`, `stock_snapshot`) live in `webull_quotes.py`, so those tests cover them.
  - New test: `webull_chain.py` imports no `webull` and no `tbot.broker`, defines no order-method names, and never names `webull_quotes`.
  - The reader pins `auto_retry=False` (F8).
  - The DATA keys never borrow `WEBULL_APP_KEY` (existing test).
  - The trading adapter still defaults to the sandbox (existing test).

---

## 6. Build groups (file-disjoint)

| grp | owns | depends on |
|---|---|---|
| **G1** reader | `src/tbot/data/webull_quotes.py`, `tests/test_webull_quotes.py`, new `tests/test_webull_reader_*.py` | nothing; starts now |
| **G2** builder | new `src/tbot/data/webull_chain.py`; `src/tbot/data/chain.py` (docstrings only: `quoted_at`, `has_vendor_stamp` and `stamped_quotes` now also describe a primary book that stamps its own rows); new `tests/test_webull_chain_*.py`; new `scripts/measure_webull_chain.py` | protocol below; starts now against a fake reader |
| **G3** shared logic | `src/tbot/data/chain_router.py`, `src/tbot/ops/health.py`, `src/tbot/compute/confidence.py`, their tests | nothing; starts now |
| **G4** wiring | `src/tbot/app.py` only, plus app-wiring tests; `docs/RUNBOOK-enable-webull-data.md` (arming checklist = §7) | **W1 merged**, and G1-G3 merged |
| **G5** removal sweep | `sources.py`, `nasdaq_chain.py`, `yahoo_chain.py`, `spot.py`, `news.py`, the scripts and tests in §4 | G4 merged **and REST merged** (for `news.py`) |

Merge one group at a time, with the full suite and the ledger replay between merges (CLAUDE.md §2b). Each group gets an adversarial reviewer, and a verifier who reinstates each defect and confirms that the named test fails.

**Reader protocol.** G2 codes against this and G1 implements it. Every method never raises. Once the breaker has opened, each returns empty at once without asking.
```
snapshot(symbols: list[str]) -> dict[str, Snapshot]                       # exists
list_contracts(underlying: str, pagination_key: str|None) -> (list[dict], str|None) | None
stock_snapshot(symbol: str) -> StockPrint(price, bid, ask, quote_time: aware|None) | None
breaker_reason() -> str | None                                             # "<host>: breaker open (Ns)"
```

**G1: write these tests first.**
- `test_a_rate_limited_venue_was_asked_again_in_the_same_cycle`: HTTP 429 opens the breaker at once; no sleep.
- `test_the_sdk_retry_policy_would_sleep_inside_the_cycle`: the ApiClient is built with `auto_retry=False`.
- `test_the_listing_page_key_was_dropped_so_near_expiries_were_never_listed`: uses the captured page 1 (F7).
- `test_the_stock_print_was_stamped_naive_or_read_as_zero`: `quote_time` becomes aware UTC; an absent value becomes None.
- `test_arming_the_chain_armed_the_overlay_too`: `armed_for` keeps the two switches separate; `from_env({})` is None.

**G1 acceptance:** the existing AST and one-reader tests are unchanged and green. A sandbox probe through the new methods returns every listing page and a stamped stock print.

**G2: write these tests first.**
- `test_contracts_the_account_can_buy_were_left_out_of_the_quoted_band`: the fixture's cold selection ⊇ all 350 trade-band contracts.
- `test_a_held_contract_outside_the_band_went_unquoted`
- `test_a_wing_quote_from_five_minutes_ago_was_presented_as_this_cycles`: `quoted_at` is never restamped.
- `test_the_book_age_was_the_freshest_row_not_the_typical_one`
- `test_a_declared_fifteen_minute_delay_was_overruled_by_a_fresher_stamp`
- `test_a_delayed_book_was_paired_with_a_live_spot`
- `test_a_partial_answer_was_filled_from_another_source`: coverage below 0.90 gives None.
- `test_the_cross_check_asked_webull_twice_in_one_cycle`
- `test_an_open_breaker_was_recorded_as_a_failure`
- `test_a_slow_venue_spent_the_cycle`: no request is issued after `BUDGET_S`.
- `test_an_adjusted_series_entered_the_book`
- `test_the_listing_was_refetched_on_every_restart`
- `test_the_chain_builder_can_reach_neither_the_sdk_nor_the_broker`

**G2 acceptance:** a fake reader serves the fixture. Required results:
- Requests per cycle ≤ 1 + ceil(hot/20) + 6.
- After one full warm sweep, the flip is within **$2** of $343.53 and net GEX within **20%** of $734.6M (F3).
- Parity spot within $0.05 of $372.77.
- `COLD_IV` is chosen as the smallest value whose cold selection covers the trade band.

**G3: write these tests first.**
- `test_a_dead_standby_held_the_desk_shut_while_the_primary_was_healthy`
- `test_the_group_rule_changed_the_ladder_for_an_ungrouped_source`: regression; every existing health test stays unchanged.
- `test_a_realtime_book_was_charged_for_disagreeing_with_a_delayed_one`
- `test_a_wing_row_nobody_can_buy_aged_the_whole_book`

**G3 acceptance:** replaying the live registry (Cboe only) gives the same levels. The ledger replay is identical, because every change is inert without a second group member or out-of-band stamps.

**G4: write these tests first.**
- `test_an_unarmed_host_built_a_router_that_differs_from_today`: fetchers are `[cboe]`, no `webull_chain` in the registry, zero Webull construction.
- `test_the_chain_switch_reached_nothing`: armed, `fetchers[0]` is the builder's `fetch`.
- `test_a_live_stock_print_kept_a_frozen_option_feed_healthy`
- `test_the_overlay_asked_webull_about_its_own_book`: `_measure_quotes` returns a `webull_chain` book untouched.
- The existing `test_exactly_one_place_in_the_live_path_reads_this_module` stays green.

**G4 wiring:**
- `held` = open positions (`portfolio.open_positions`).
- The listing path is under `data_dir`.
- `_register_sources` passes `group="option_chain"` for `CHAIN_SOURCES`.

**G4 acceptance:** restart **disarmed**, and confirm the book to the cent. `/api/blockers` shows only `cboe_delayed`. The ladder is unchanged (L2 while Cboe is frozen).

**G5: write these tests first.**
- `test_a_forbidden_chain_host_is_still_reachable_from_src`: AST/grep check that no `api.nasdaq.com`, no Yahoo options URL and no `httpx` remain in the two modules, and no spec or `TBOT_ALLOW_NASDAQ` read remains.
- `test_a_removed_source_still_had_a_health_row`
- Add `nasdaq_tsla` to `REMOVED` in `test_a_reliability_prior_for_a_source_with_no_fetcher.py`.

**G5 acceptance:** suite and `ruff` green; after a restart the three rows are gone from `/api/health`.

---

## 7. Risks, and what to measure on the real keys before arming

Run `scripts/measure_webull_chain.py`, which is read-only and runs outside the bot, for **≥30 in-session cycles** (the sample floor). Arm only when every gate passes. Fix `.env` line 43 first (§8-D5).

| # | measure | gate |
|---|---|---|
| M1 | Per-row age (now - `quote_time`) on hot rows: p50/p90/p99; the declared `delay_minutes` values | Real-time: p90 ≤30 s. Delayed: p90 ≤1,200 s. Then set `expected_gap_s` from the measured p90. |
| M2 | The `quote_time` meaning on illiquid in-band rows: the share equal to `last_trade_time`, and the share >1,200 s in session | ≤5% of hot rows past 1,200 s. Otherwise the book fails R9 and the band data score. Stop and redesign. |
| M3 | Coverage: answered ÷ asked (hot and warm); rows with sizes, IV, greeks and OI present; **how a no-bid contract is represented** | Hot coverage ≥0.99. If an answered row can **omit** `bid` rather than send 0, arming is blocked: `quote_from_snapshot` drops it, so a held contract becomes a gap and `get_marks` back-fills an older mark. That is the husk defect (`app.py:4275-4295`). |
| M4 | Requests per cycle, p50/p90 latency per 20-symbol request, total fetch seconds, any 417/429 or rate header; requests per session (about 28 × 390 ≈ 10.9k) against **Webull's published limit (UNVERIFIED; read the OpenAPI docs)** | Fetch p90 ≤6 s; zero 429s |
| M5 | Stock print age distribution, and the median $ gap to Pyth | Age p90 ≤30 s; gap median ≤$0.05 |
| M6 | Listing: total contracts and pages, time taken, near expiries present | All expiries ≤60 DTE present |
| M7 | Parity spot against the stock price at the book's instant (delayed case) | Median diff ≤$0.10 |
| M8 | GEX and regime from the Webull book against full Cboe, once Cboe is live again (capture raw bodies) | Only n=1 exists today (F3), which is **insufficient, not a finding**. Report it; do not gate on it until n ≥30. |
| M9 | Agreement with Cboe (delayed Webull only), shared contracts ≥30 | Median mid diff reported |

**Risks, stated.**
- **(a)** The production entitlement's delay is unmeasured, and the whole freshness gain depends on it.
- **(b)** A delayed Webull sits at the 0.70 bar. Cboe gets asked often, and trades need everything else perfect.
- **(c)** The warm sweep is empty for about 5 min after a restart. GEX covers fewer wing rows then; it is held in memory, and this is stated.
- **(d)** The rate limit is unknown. A 429 opens the breaker, the cycle falls back to Cboe, and if Cboe is frozen the desk goes to L2. Every failure is a fall to today, never a guessed book.
- **(e)** Serial latency at the 231 ms worst case uses the whole 6 s. Coverage below 0.90 then returns None; it never produces a half book.
- **(f)** Market data and orders share `api.webull.com` in production. The only protection is structural (§5).

---

## 8. Needs the operator's decision

- **D1. Ladder group rule (§2).** With Webull healthy and Cboe dead, the level becomes **L4** instead of today's L2. The rule is symmetric: Cboe serving while Webull is dead is also L4, and the data score carries the 900 s delay. This is the change that re-enables opening. The alternative is asymmetric: primary down means L3, which in practice stops trading (F13). The recommendation is symmetric.
- **D2. "Primary" versus "choose by measured quality, never by list position."** The design keeps the router's first-past-the-bar rule. Webull is asked first, but it must clear the measured bar every cycle; otherwise the best measured source wins. The stricter reading is to fetch both every cycle and rank them. That would ask Cboe once a minute, which is cheap, but Cboe would no longer be silent. The recommendation is first-past-the-bar.
- **D3. `nasdaq_tsla` is a news feed, not a stock quote (F10).** It duplicates nothing from Webull. Removal is still justified by nasdaq.com's terms, but it has to wait for REST, because it must change together with `news.py`.
- **D4. Webull also serves 1-minute bars (probe).** The stockanalysis bars (5-minute and daily) and the Yahoo bar fallback duplicate that. This is out of scope here because `bars.py` belongs to REST. Decide it separately.
- **D5. `.env` line 43.** `WEBULL_DATA_ENDPOINT` still carries an inline comment, so `endpoint_problem` keeps the reader off. Put the bare `api.webull.com` on its own line when adding the keys, and set `TBOT_WEBULL_CHAIN=true` **only after §7 passes**. That host also takes real-money orders, so pointing a key at it is a deliberate act.
- **D6. Webull's OpenAPI market-data terms and rate limits are unread (F9, M4).** Confirm the real-time OPRA entitlement and the limits before arming.

## 9. Decisions taken (2026-09-24, before build) — builders follow THIS over §2/§4/§8 where they differ

- **D1 — YES.** Cboe and Webull form one `option_chain` requirement for the capability ladder: a healthy Webull
  book lifts the ladder even while Cboe is dead, and vice versa. The operator asked for Webull as primary.
- **D2 — rank BOTH every cycle by measured quality** (CLAUDE.md: never by position in a list). Webull and Cboe are
  each asked every cycle their own cadence allows; the router picks the better measured book. No "ask Webull first,
  fall back to Cboe" ordering. The whole snapshot comes from the chosen source (never mixed).
- **D3 — `nasdaq_tsla` STAYS** (it is a news feed and duplicates nothing from Webull). Remove only the Nasdaq and
  Yahoo OPTION-CHAIN network clients per §4; keep the offline parsers used by replays.
- **D4 — out of scope** (bars belong to the REST wave; a follow-up).
- **D5/D6 — operator/.env and Webull API terms**: the switch ships OFF; arming waits for the §7 measurements on
  the real keys and a read of Webull's API terms and rate limits.

## 10. Webull's published limits (docs/audit/webull-api-terms.md, primary sources) — binding on G1/G2

- Rate limits are **per app_key per endpoint per 60 s: 30 in sandbox, 60 in production** (options snapshot,
  option-contract list, stock snapshot/quotes/bars). Exceeding returns HTTP 429; repeated excess "may result in
  temporary IP-level blocking". The builder must stay under the SANDBOX figure per endpoint per rolling 60 s
  (≤ 28 option-snapshot calls leaves no margin at 30: budget ≤ 24 per 60 s in sandbox, and read the limit from
  config so production can use more). A 429 opens the breaker at once (G1) — honoured by not asking, never by sleeping.
- The official snapshot schema documents NO delay field (only `quote_time`), although the sandbox returned
  `delay_minutes: 15`. Freshness must therefore come from `quote_time` vs the wall clock; `delay_minutes`, when
  present, is advisory only.
- Real-time needs the OpenAPI "OPRA Real-Time Non-display" entitlement (Webull Advanced Quotes Center); app/desktop
  subscriptions do not carry over. Per Webull, the sandbox upgrades automatically when production holds the
  entitlement — so real-time may arrive on the EXISTING sandbox keys, with no production key on this machine.
- **N1 (decided at WB-2 round 3):** book age = worse of measured median hot-row age and any declared delay; measured
  alone when no delay is declared. **N2:** an omitted vendor delta is unknown, never 0.0, and never demotes a contract.

## 11. Operator decisions, 2026-09-24 evening — builders follow THIS where it differs from earlier sections

**11.1 Paper trading reads only `_PAPER` names (the operator renamed them in `.env`).**
- The TRADING venue reads ONLY `WEBULL_APP_KEY_PAPER`, `WEBULL_APP_SECRET_PAPER`, `WEBULL_ACCOUNT_ID_PAPER`,
  `WEBULL_ENDPOINT_PAPER` (region: `WEBULL_REGION_PAPER`, default "us"). The legacy plain names
  (`WEBULL_APP_KEY`, `WEBULL_APP_SECRET`, `WEBULL_ACCOUNT_ID`, `WEBULL_ENDPOINT`) are NEVER used for trading; if
  present, log once at boot that they are ignored.
- **Paper-only invariant, structural:** the trading venue refuses to arm (desk halted, logged ERROR, no raise) unless
  the paper endpoint is a Webull SANDBOX host (`api.sandbox.webull.com`, or an explicit allow-list of sandbox hosts).
  No config can point trading at `api.webull.com`. Test named after the mistake, e.g.
  `test_a_production_endpoint_in_the_paper_slot_armed_real_money_trading`, and
  `test_the_data_keys_could_ever_reach_the_trading_venue` (they must not: data keys are read only by
  `tbot.data.webull_quotes`).
- The arm switch stays `TBOT_ALLOW_WEBULL` from the real process environment (launchd plist), unchanged.
- Every reader of these names (`broker/registry.py`, `broker/webull.py`, `app.py` incl. the boot checks near
  lines 229-271 and 2466, scripts that preview/probe the venue) moves together; the boot error messages name the
  `_PAPER` variables.

**11.2 Data uses the operator's REAL keys** via `WEBULL_DATA_APP_KEY/SECRET` + `WEBULL_DATA_ENDPOINT=api.webull.com`,
read only by `tbot.data.webull_quotes` (cannot trade). Unchanged from §5.

**11.3 Other price sources stay only behind a variable.** Webull is the primary price source (chain + spot). Every
other source of the same price data gets its own explicit switch in `.env`, read at construction in app.py:
`TBOT_STANDBY_CBOE` (Cboe option chain), `TBOT_STANDBY_PYTH` (Pyth spot), `TBOT_STANDBY_STOCKANALYSIS` (stockanalysis
spot), and the existing `TBOT_ALLOW_MARKETDATA` (marketdata.app). Default: standby ON (used only when Webull is not
the better measured source, per §9 D2 — CLAUDE.md no single point of failure); `0` removes that source entirely.
The dashboard/health shows each source's switch state. Nasdaq and Yahoo option-chain network clients are removed
outright (§4/§9 D3).
