Research complete. All 26 target files read in full (or fully skimmed for docs/research/*.md), every candidate item verified against live source code under src/tbot/ and scripts/ by 8 parallel sub-agents. Full structured findings below, organized by file in the order requested. Two cross-cutting facts recur across nearly every file and materially affect the "does real-time Webull data unblock it" answers, so I state them once up front rather than repeating in every item:

CROSS-CUTTING FINDING #1 — the wiring gap: A full real-time primary-chain builder (`src/tbot/data/webull_chain.py`, ~1,575 lines, tested, built as "WB-2") exists and is NOT imported or called anywhere in `src/tbot/app.py` or `src/tbot/data/chain_router.py` (confirmed by grep: zero hits). `app.py:4905-4909` still constructs `ChainRouter(fetchers=[("cboe_delayed",...), ("nasdaq_chain",...), ("yahoo_chain",...)])` — no Webull entry. `docs/audit/DESIGN-webull-primary-chain.md` (dated today, 2026-09-24) is the architect's own proposal to wire this in and states plainly "It contains no code and makes no commits." This is this repo's own named failure pattern ("a component that is built, tested and never called is not a feature").

CROSS-CUTTING FINDING #2 — the live bug: A separate, lighter-weight "quote overlay" (`src/tbot/data/webull_quotes.py`) IS wired into the live cycle (`app.py:4915-4990`, called at `app.py:5078`) and fills bid/ask sizes, quote_time, and greeks onto the ~20 candidate contracts under consideration each cycle. It is armed (`TBOT_WEBULL_QUOTES=1` in `.env`) with real, non-placeholder production credentials (35/32-char key/secret). BUT `.env:43` still reads `WEBULL_DATA_ENDPOINT=api.webull.com      # only if y` — a malformed value (the trailing inline comment is read as literal text, a known bug pattern the code's own `endpoint_problem()` function at `webull_quotes.py:245-298` is written to catch). `from_env()` (`webull_quotes.py:730-745`) detects this and returns `None`, so as of the last direct `.env` read during this research, the overlay path is armed-but-disabled by this one-line config defect. A freshly-run live capability probe (`docs/audit/webull-data-capabilities.md`, 2026-09-24 23:22 UTC, against `api.webull.com` directly) independently confirmed the production entitlement itself is real and live: `Declared delay_minutes: [0.0]`, bid/ask sizes on 10/10 contracts — so the entitlement question the docs raised is empirically answered YES; only the wiring/config is what's lagging.

No streaming/MQTT client exists anywhere in `src/tbot` (confirmed by grep across all 8 sub-tasks) — polling only, `cycle_seconds=60`.

================================================================================
FILE: docs/PRD-databento-realtime-and-today.md — 21 data-blocked, 5 non-data-blocked
================================================================================

DATA-BLOCKED:

1. ID: none. Live OPRA entitlement absent — live gateway answers "A live data license is required to access OPRA.PILLAR." Loc: 44-47. Why: no purchased live-data licence. Unblock: No — different vendor (Databento), unrelated to Webull. Code: not-built (`databento.py` only speaks to `hist.databento.com`; no live/streaming client; SDK's live module not present).

2. ID: none. No CRAM handshake / DBN decoder / live subscriber exists even if entitled. Loc: 48-57. Why: never built. Unblock: No. Code: not-built (no mqtt/websocket/streaming module anywhere in src/tbot).

3. ID: none. Databento historical cannot substitute for live — publishes on a day boundary, current session never exists in it. Loc: 58-60. Unblock: No — vendor structural fact, not code. Code: N/A.

4. ID: Red #1 (board). Option bid/ask 15-min delayed, verdict "FIXABLE WITH MONEY." Loc: 75. Unblock: Partly — vendor side now resolved (Webull delay_minutes:0 confirmed live) but the code path routing decisions through it (`webull_chain.py`) is unwired (Cross-cutting #1). The narrower per-candidate overlay IS wired (Cross-cutting #2). Code: partly-built.

5. ID: Red #2 (board) / T11. Chain age ASSUMED at 900s (`measured=False`) on every snapshot; blocked on Webull creds returning 401 and a `.env` endpoint bug. Loc: 76, 425-451. Unblock: Partly — 401/credential blocker resolved; but the `.env:43` malformed-endpoint bug is (per Cross-cutting #2) still present, and book-level `age_is_measured` can only flip True once `webull_chain` (unwired, Finding #1) stamps every row — `chain.py:764-781` explicitly: overlay "never all of them." Per-candidate measured age IS live (`chain.py:222,305-351,808-813`; R9 at `risk/rules.py:577-579`). Code: partly-built / exists-but-off at book level, wired at candidate level.

6. ID: Red #3 (board) / T6. "Greeks only 69%" believed data-fixable. Loc: 77, 291-320. Unblock: N/A — confirmed NOT a data gap; was a scoring bug conflating gamma coverage with OI coverage over the whole 2,293-contract book including untradeable contracts; coverage inside the tradeable band was already 100%. Code: built — `compute/confidence.py` now reports separate `greek_coverage` (226-230,489) and `positionable_share` (331,339,582).

7. ID: Red #4 (board) / T5. Exit edge unproven at 0.51σ; board proposed buying Databento history. Loc: 78, 255-287. Unblock: No, and not needed — PRD's own finding: existing parquet replays 11/13 round trips for $0, no purchase needed either way. Sample still below 30-floor regardless of feed. Code: built (`research/intraday_exit_replay.py:163-167,570` calls the live `risk/exits.py::should_exit` directly).

8. ID: Red #5 (board). Open interest T-1, "CANNOT BE FIXED — confirmed" (OPRA disseminates OI once, ~06:30 ET). Loc: 79. Unblock: No — structural OPRA fact, applies to Webull too (Webull relays the same OI cadence). Code: N/A, market-structure fact.

9. ID: Red #6 (board) / T9. GEX measures yesterday's positions (same root cause as #8); provenance label (`oi_asof`) separately fixable. Loc: 80, 369-399. Unblock (positions): No. Unblock (provenance): N/A, pure code fix unrelated to Webull. Code: built — `schema.sql:120` has `oi_asof`; `compute/gex.py:555-773,1243` threads it; served `web/api.py:4917`, rendered `web/static/index.html:3069`.

10. ID: none. Production REST 401 / MQTT "Invalid AppKey," verdict "FIXABLE WITH MONEY." Loc: 84. Unblock: Partly — REST 401 now resolved; no MQTT client was ever built or appears needed. Code: not-built (no mqtt client anywhere).

11. ID: T7. Vega leg of trade attribution fabricated `$0.00` instead of "unmeasured" (no internal vega solver; free/delayed feeds never had a value to mark known). Loc: 324-346. Unblock: Partly-relevant (Webull supplies vega directly, but the shipped fix is vendor-independent). Code: built — `compute/greeks.py:39-41,137,185` now exports `bs_vega`; `data/nasdaq_chain.py:662-716` solves it and sets `vega_known=True`.

12. ID: T12. `bs_vega` did not exist in `greeks.py` — root cause of #11. Loc: 455-471. Unblock: No relation to Webull, internal compute gap. Code: built (see #11).

13. ID: T8. Unknown/missing gamma rendered to dashboard as `$0` GEX instead of `None`. Loc: 350-365. Unblock: Partly (Webull reduces frequency of missing gamma; fix itself vendor-independent). Code: built — `compute/contracts.py:174` gates on `q.open_interest_known` (note: PRD proposed gating on `q.gamma > 0` — code diverges slightly from the literal proposal but achieves the same "unknown ≠ zero" outcome).

14-21. ID: Menu rows A–H — a costed Databento historical-purchase menu, each its own priced item, none yet bought: (14) Menu A — `definition` data for 3 owned sessions, $0.025 (partly-built: `research/opra_cache.py` now exists and reads the sessions, but whether the definition purchase itself was made is not visible from code); (15) Menu B — `cbbo-1m`+`definition` for 09-14, $0.285, not-built; (16) Menu C — `statistics`, one day, $0.263, to check OI vintage, not-built (moot per #8's structural fact); (17) Menu D — stratified 10-session purchase, ~$3.40, not-built; (18) Menu E — `cbbo-1s` whole chain, $10.38, explicitly "Do not buy," not-built; (19) Menu F — fill-quality realism data, $6.91-12.25, explicitly "Defer," not-built; (20) Menu G — `ohlcv-1m` whole chain, $3.26, "not a substitute for quotes," not-built; (21) Menu H — Databento OPRA Standard live, $199/mo, not-built (same gap as items 1-2). All: Unblock = No, Databento-specific, a different vendor from Webull.

NON-DATA-BLOCKED:
A. "Statistical significance," board row, "FIXABLE WITH TIME — only." Loc:85. Sample-size/learning-integrity floor, not data.
B. `INGEST_SLOW`×667 (news poll starved by chain-fetch overrun), kept off list. Loc:512-516. Blocked on engineering complexity/concurrency risk.
C. `DISCOVERY_SKIPPED`×49. Loc:517-520. Needs a design decision on deferred reconciliation.
D. `protective_orders_enabled: False`. Loc:521-524. Deliberate risk-policy choice, belongs to operator.
E. T14 — `databento_budget_usd` left at $100 not raised to $125 credit ceiling. Loc:493-506. Deliberate spend-guard decision.

================================================================================
FILE: docs/PRD-decision-loop.md — 1 data-blocked, 2 non-data-blocked
================================================================================

DATA-BLOCKED:
1. ID: none. §3.3 Pricing: fair value computed off the delayed option chain, band artificially widened to cover staleness (a 15-min-old quote on a delta-0.50 contract wrong by ~$103). Loc: 211-223. Why: the chain in use is 15-min delayed so pricing can't trust it directly. Unblock: Partly — the module (`compute/repricer.py`) is already fully parametric in measured staleness (`age_min`, `staleness_sigmas` at lines 479,509) so no code change is needed there; it is entirely blocked on Cross-cutting Finding #1 (upstream chain not yet real-time). Code: exists (fully built, correctly parameterized), currently starved of real-time input — `compute/repricer.py:211,230,259,372-522`.

NON-DATA-BLOCKED:
a. §2.3 Precedent — a class with <30 observations returns a neutral factor of 1.00. Loc:96-101. Statistical sample-floor policy. Code: `learning/precedent.py:38`, `TRUST_PRECEDENT=30`.
b. §2.4 Chart — `CHART_CAP_WHEN_LIVE=0.60` caps origination strength while trading real money, lifts only in learning mode pending 30 graded outcomes. Loc:110-120. Learning-integrity readiness gate. Code: `compute/conviction.py:117,59,150,270`.

================================================================================
FILE: docs/PRD-feature-integration.md — 2 data-blocked, 4 non-data-blocked
================================================================================

DATA-BLOCKED:
1. ID: none. Five years of 5-minute historical bars for backtesting. Loc:183. Why: "Not available free. Yahoo caps 5-minute history at ~85 days... needs Alpaca credentials." Unblock: No — Webull is forward/live-only, cannot backfill years of history; still needs Alpaca or another historical-bar vendor. Code: not-built — `data/bars.py:1-45` has only `StockAnalysisIntradayClient` and `YahooBarClient` (`MAX_RANGE["5m"]="60d"`, line 44); no Alpaca client anywhere in `src/` or `scripts/`.
2. ID: none. Historical event study (news-event vs price-move). Loc:184. Why: "Blocked on the above" (item 1). Unblock: No, same unresolved dependency. Code: not-built.

NON-DATA-BLOCKED:
a. Supabase Postgres — local SQLite only, Postgres a mirror by design. Loc:185. Resilience/architecture policy.
b. React/Next.js dashboard — scope/engineering choice, vanilla HTML/JS instead. Loc:186.
c. LLM agent panel — built and tested, zero call sites; deterministic path decides everything (model-boundary policy). Loc:187.
d. "Measured edge for any signal" — none yet; every other weight is a prior awaiting outcomes (learning-integrity, not data). Loc:188.

================================================================================
FILE: docs/PRD-fixes-today.md — 0 data-blocked, 5 non-data-blocked
================================================================================
No item in this file is gated on data delay/missingness/paid-feed status. Content is risk-cap bugs, evidence-corruption bugs, news-fetcher wiring.

NON-DATA-BLOCKED (§5, "What I will NOT fix, and why," lines 165-171):
a. Learning-rate formula — "It is correct." b. Sample floor of 30 — lowering it "would manufacture an edge from noise." c. The 0.40 trade bar — "your instruction, and it is a risk control." d. The exit ladder — "changing it mid-measurement destroys the comparison." e. Anything to make it trade more — evidence discipline, "Only news moves it."

================================================================================
FILE: docs/PRD-learned-confidence.md — 0 data-blocked, 5 non-data-blocked
================================================================================
Nothing here is gated on market-data quality; it's about which learning record gates confidence.

NON-DATA-BLOCKED (§4, lines 106-124): a. No new score — avoid a second implementation. b. No asserted confidence presented as probability — honesty rule. c. No trading change in this PRD — scope. d. No profit claim — honesty rule. e. Sample-floor gate itself (n<30 → "learning, N of 30") — statistical policy.

================================================================================
FILE: docs/PRD-potential-buys.md — 0 data-blocked, 4 non-data-blocked
================================================================================
NON-DATA-BLOCKED (§4, lines 61-65, 130-145): a. Must not become a second path to trading — interface/risk-architecture rule. b. Must not present unvalidated hit rate below 30 observations — sample-floor policy. c. Must not show what cannot be bought — affordability/risk policy. d. CHART trigger's "down" leg, built then removed 2026-09-09 — gated on measured evidence (no edge found), not data.

================================================================================
FILE: docs/PRD-shock-detector.md — 4 data-blocked, 3 non-data-blocked
================================================================================

DATA-BLOCKED:
1. ID: "Phase B." Buy real historical OPRA quotes for 30 regime-stratified shock dates (~$8.70 Databento purchase) to test whether a precursor-bar straddle clears cost. Loc:123-127. Unblock: No — Webull is forward-only, cannot retroactively supply quotes for past shock dates; still needs the Databento historical purchase. Code: not-built (`research/opra_cache.py` has only 3 generic sessions, none tagged to the 30 shock dates; `opra_symbols.py` — contract-identity mapping never purchased).
2. ID: "Phase C." Trade straddles, conditional on Phase B. Loc:129-131. Unblock: No (dependency chain). Code: not-built (`grep -rn straddle` → nothing).
3. ID: none (edge case 1). "The 15-minute chain" — option book ~900s stale during a shock while underlying moved ~$11; "may make Phase C unbuildable until real-time data lands." Loc:156-159. Unblock: Partly — staleness itself is solvable now in principle, but Webull isn't yet armed as primary chain source (Cross-cutting #1) and Phase C trading logic doesn't exist regardless (only Phase A, record-only, is built). Code: partly-built/exists-but-off.
4. ID: none (edge case 7). "Size is not there... requires the quote sizes that arrive only with the Webull feed." Loc:170-171. Unblock: Yes, generally — bid_size/ask_size are read/populated live via the overlay (`data/webull_quotes.py`, carried through `data/chain.py`, consumed by `broker/simulator.py` and `broker/webull.py`). But `compute/shock.py::read_shock` never reads sizes at all, and no Phase B/C code exists to use sizes for shock-specific sizing. Code: partly-built — capability unblocked, feature not built.

NON-DATA-BLOCKED:
a. "Do not build the directional trade" — §7 — measured statistical failure (42.5-47.2% vs 53% needed). b. Phase A "must not trade" — §2 — no directional/conditional edge measured. c. Thin-sample caution, ~30-51 events/year, needs ~2 years to clear 30-observation floor — edge case 12, lines 180-181.

================================================================================
FILE: docs/PRD-state-of-the-system.md — 9 data-blocked, 1 non-data-blocked
================================================================================

DATA-BLOCKED:
1. ID: none. Tradier Brokerage real-time-options adoption ($0 Lite + $0 OPRA absorbed, per-side bid_date/ask_date). Loc:165,201. Unblock: Partly — Webull now supplies live non-delayed bid/ask/sizes/greeks/IV/quote_time, covering most of the need, but not Tradier's specific per-side bid_date/ask_date (Webull's schema has only one `quote_time` field, `data/chain.py:222`). Code: not-built (no Tradier integration anywhere).
2. ID: none. Databento live OPRA streaming, $199/mo, no live licence + no client/decoder. Loc:168. Unblock: No, and now moot (Webull covers the live role). Code: partly-built, historical-only (`data/databento.py:1-15`: "nothing here should ever be wired into a cycle").
3. ID: none. IBKR real-time-options route, rejected on throughput (100 lines vs 2,293-contract book = 4.3% coverage). Loc:166. Unblock: No/irrelevant now — Webull gives full-book coverage without IBKR's ceiling; rejection was throughput not freshness. Code: not-built.
4. ID: none. marketdata.app subscription, $30-75/mo, "viable second choice," not adopted. Loc:167. Unblock: No/moot, superseded by Webull. Code: not-built despite a live unused credential — `.env` sets `MARKETDATA_API_TOKEN`/`TBOT_ALLOW_MARKETDATA=1` but `grep -rn MARKETDATA src` returns zero matches anywhere in `src/tbot` (config exists, nothing built).
5. ID: none. The Webull OpenAPI real-time-data route itself — PRD's own verdict "Closed," attributed to a 21-char placeholder credential misread as a structural 401 plus a docs reading saying consumer subscription can't reach OpenAPI. Loc:107,169. Unblock: Yes, materially superseded — `.env` now has a real 32-char key, `TBOT_WEBULL_QUOTES=1` armed, and `docs/audit/DESIGN-webull-primary-chain.md` §10 documents the entitlement carrying over. Code: partly-built/exists-but-partially-armed (overlay live per Cross-cutting #2; primary-chain replacement built but unwired per Cross-cutting #1).
6. ID: none (§7, "CANNOT BE FIXED"). "Option quotes 15 min delayed... every free feed is delayed by rule" (OPRA licensing). Loc:185. Unblock: Yes in principle, now that a paid non-display entitlement exists — the table's premise assumed none existed. Code: same as item 5.
7. ID: none (§7). "Open interest is T-1." Loc:186. Unblock: No — structural/vendor-independent; corroborated by a live paid OPRA-statistics probe finding $0 of OI-message bytes across the regular session (companion PRD §2 row 5). Code: not code-fixable, market-structure fact.
8. ID: none (§7). "GEX measures yesterday's positions" — follows from item 7. Loc:187. Unblock: No, same reasoning. Code: `oi_asof` provenance labeling exists (`compute/gex.py`) but the underlying OI value is always T-1 regardless of feed.
9. ID: none (§7). "Statistical significance by effort — only more trades: ~30 over 15 trading days." Loc:189. Unblock: No — Webull improves data quality, not trade count/elapsed time.

NON-DATA-BLOCKED:
a. Ten weighted news sources have no fetcher, incl. 3 of 4 tier-one sources. Loc:95. Engineering-time gap — sources are free/available, nobody wrote the fetcher code.

================================================================================
FILE: docs/PRD-today-with-what-we-have.md — 5 data-blocked, 1 non-data-blocked
================================================================================

DATA-BLOCKED:
1. ID: none. "Option data is not real-time" — the plan's central premise; every downstream item scoped around a 15-min-delayed chain. Loc:11-24,189. Why: "OPRA licenses real-time, and no amount of code changes that." Unblock: Partly — real-time OPRA-licensed data is now reachable (verified live), but the live loop doesn't yet consume it via the primary path (Cross-cutting #1/#2). Code: exists-but-off/not fully wired.
2. ID: B1. "Wire quote_time for the contracts under consideration, so age_is_measured becomes True." Loc:124,127-129,179-181. Unblock: Partly — mechanism exists in both the overlay and full builder, currently non-functional in the live loop per Cross-cutting #2's endpoint bug and #1's unwired builder. Code: exists-but-off — `data/webull_quotes.py:694-750`, `data/webull_chain.py` (unwired).
3. ID: B2. "Fill the greek gap, 69% → 100%, from the same call." Loc:125. Unblock: Partly, same blocker as #2. Code: exists-but-off — `data/webull_quotes.py:694-750`, `data/quote_overlay.py:327`, called from `app.py:4920,4966` but reader currently returns None.
4. ID: A1/A2/A3. "Real intraday option quotes for the exit backtest" — replace modelled Black-Scholes prices and daily bars with real intraday quotes/1-min bars. Loc:75-101,109-118. Why: `research/option_backtest.py` uses modelled prices + daily bars; fix proposed is a Databento intraday-bar loader — a different vendor than Webull. Unblock: No/partly at best — scoped to Databento, not Webull; Webull can't backfill historical intraday option-quote record. Code: partly-built, blocked on Databento's own licence (`data/databento.py:1-13`), and `research/intraday_exit_replay.py` (via `scripts/replay_exit_edge.py`) refuses for want of a contract-identity map.
5. ID: none (edge case 10). Databento excluded from the live trading cycle by design (194 min behind live, fatal for trading). Loc:162-164,194-195. Unblock: No — Databento-specific, unrelated to Webull. Code: exists-but-off by design (`data/databento.py:1-16`).

NON-DATA-BLOCKED:
a. Edge case #13 — "stays disarmed by default. Arming is a host action." Loc:171-173. Deployment/host-safety policy. Code: `data/webull_quotes.py:82-85`.

================================================================================
FILE: docs/PRD-venue-reconciliation.md — 0 data-blocked, 3 non-data-blocked
================================================================================
Zero hits tied to market-data delay/availability — entirely about broker/venue bookkeeping.

NON-DATA-BLOCKED:
a. Gap 1 — headline P&L blends simulator and real-venue results (violates provenance-separation rule). Loc:25-51,201-203. Engineering/provenance fix needed, not data. (Note: current `web/api.py` shows substantial tier-separation logic already present, e.g. lines ~2315-2425,2857 — likely addressed since this PRD.)
b. Gap 2 — fee model understates real per-contract fee by 33%. Loc:54-72,201-202. Gated on whether the venue's fill export exposes a per-fill fee field — order/broker-metadata question, not data delay.
c. Gap 3 — 26 cancelled orders at the venue recorded nowhere in the book. Loc:76-101,202. Engineering time to wire submit/cancel path — table already exists.

================================================================================
FILE: docs/PRD-webull-market-data.md — 8 data-blocked, 4 non-data-blocked
================================================================================

DATA-BLOCKED:
1. ID: none. Production is "a locked door" — real-time data requires production credentials the account's sandbox keys couldn't reach. Loc:96-110. Unblock: Yes — `.env` now holds production-length credentials; live probe (2026-09-24 23:22 UTC) confirms success with `delay_minutes:[0.0]`. Code: built — `data/webull_quotes.py:77-83,150-260,695-745`.
2. ID: none. `delay_minutes` still read 15 at time of writing; entitlement not active; test needed market hours. Loc:112-118. Unblock: Yes — resolved, `delay_minutes:[0.0]` declared explicitly by vendor field. Code: N/A, resolved operationally.
3. ID: none. No discovery endpoint for entitlement (`/app/subscriptions/list` → 404); only test is to enable and read `delay_minutes`. Loc:120-134. Unblock: Yes — answered empirically (production reports 0). Code: N/A.
4. ID: E4 (per REQUIREMENTS.md, disputed here). "Every-1-minute option data," REQUIREMENTS.md calls it BLOCKED on E3; this PRD says it's not blocked, works now free, 15-min delayed. Loc:144-166 (cf. REQUIREMENTS.md:137-140,164,171, still reading BLOCKED). Unblock: N/A to "real-time" specifically — point is it was never actually blocked even on delayed data. Code: not-built — `grep -rln "option_bars|option_history_bars|OptionBar"` returns nothing anywhere in `src/tbot/`; REQUIREMENTS.md itself remains uncorrected.
5. ID: work-item 2 (table). "Measure Webull vs the chain, in session, recording both" — status "needs a session." Loc:301. Unblock: Yes — session now exists (`docs/audit/webull-data-capabilities.md`, `docs/audit/DESIGN-webull-primary-chain.md` F1-F13, dated today). Code: N/A/measurement (scripts `scripts/measure_webull_chain.py`, `scripts/compare_webull_chain.py` — built).
6. ID: work-item 3. "Operator: OPRA questionnaire, read delay_minutes in session." Loc:302. Unblock: Yes — resolved. Code: N/A, operator action.
7. ID: work-item 4. "Operator: production data credentials." Loc:303. Unblock: Yes — now in `.env`, confirmed working. Code: N/A, operator/credential action.
8. ID: work-items 5 & 6. "Wire sizes into the candidate path" / "give R9 a measured age" — both explicitly gated on item 5 (in-session comparison) first. Loc:304-305. Unblock: Yes, and already done. Code: built and wired — `app.py:4915-4990,5078`; R9 reads via `data/chain.py:222,305-351,808-813`, `risk/rules.py:577-579`. Caveat: measures age only for the ~20 candidate contracts, not the whole 2,212-contract book — matches PRD's own scoped design.

NON-DATA-BLOCKED:
a. The full option chain (2,212 contracts) cannot be replaced by Webull — 20-symbol batch cap forces 111 requests/cycle (25.6s of a 60s budget). Loc:19-72. Explicit verdict "the chain, no" — measured infrastructure/rate-limit capacity + scope decision, not missing data.
b. Deliberately did not probe the account's daily-quota limit further. Loc:47-49. Risk-management decision (didn't want to risk tripping quota on live account).
c. "Sizes end one-lot-only trading" — explicitly corrected as FALSE; one-lot sizing is a deliberate risk-policy decision (`compute/decision.py:718-722`, `quantity=1`). Loc:214-221.
d. `WebullQuotes` ships disarmed by default (`TBOT_WEBULL_QUOTES` must be explicit). Loc:255-258. Deliberate safety/scope pattern, not data gate (now armed in `.env`).

================================================================================
FILE: docs/PRD-weekend-fixes.md — 4 data-blocked, 6 non-data-blocked
================================================================================

DATA-BLOCKED:
1. ID: none (value-of-fix table). Fully real-time option chain priced as top remaining data-quality lever: "real-time chain (needs OPRA)." Loc:55. Unblock: Partly — Webull is an already-available route to the same real-time chain and a purpose-built module exists, but it's not called from the live path (Cross-cutting #1). Code: partly-built.
2. ID: B1. Fill greek/size/timestamp gap from Webull data, 69%→100% greek coverage. Loc:152,203-209,259,285. Why: "the adapter exists, is tested and is wired to nothing." Unblock: Yes. Code: exists-but-off (armed by explicit env switch, a deliberate gate) — `app.build` constructs `WebullQuotes.from_env`, `app.py:4914-4919`, `apply_quote_overlay` `app.py:4965`.
3. ID: B2. Restore cross-source agreement — `sources_agreeing`/`cross_source_error` stuck at single-source default 0.85 (+0.030 data quality if fixed). Loc:153,203-207,263,285. Unblock: Yes — independent of Webull, a Cboe/Nasdaq comparison bug. Code: built and wired unconditionally — `data/chain_router.py:1-28,314,902`, `app.py:2416-2417`.
4. ID: none (§3, "Explicitly NOT doing"). Blanket deferral of "anything needing production credentials" for the weekend-fix window. Loc:185-186,3. Unblock: Yes — this is exactly the condition the task's background says is now resolved; concrete remaining work is items 1 and 2 above (chain wiring, overlay arming). Code: N/A, blanket scope note.

NON-DATA-BLOCKED:
a. Lowering 40% acting threshold — refused as risk policy. Loc:175-177. b. Touching the exits — refused to protect a working profitable rule/sample comparability. Loc:178-181. c. Changing the corroboration formula — refused as integrity/anti-fabrication policy. Loc:182-183. d. "Recovering the msn origins" — scope decision. Loc:184. e. Re-scoring three inflated lessons — refused on learning-integrity/sample-floor grounds (n=4 vs floor 30). Loc:187-189. f. A2 "Add independent outlets" — cancelled on topical-coverage/arithmetic-bar finding, not timeliness. Loc:137,233,266,301-305.

================================================================================
FILE: docs/PRD.md — 7 data-blocked, 7 non-data-blocked
================================================================================

DATA-BLOCKED:
1. ID: none (§0 table item 1). Alpaca paper API key/secret — was to unlock 5-year 5-min bars, option snapshots, paper execution. Loc:19,805,813. Unblock: Partly — Webull removes the data half (chain snapshots, real-time equity) but not "paper execution" or 5-year historical backfill. Code: not-built/superseded — zero Alpaca client anywhere (`grep` confirms only credential-redaction prefixes remain, `app.py:2461,2471,2547,5472`); chain now comes from cboe/nasdaq/yahoo (`app.py:4905-4909`); PRD's promised 5-year bars still absent today (`bars.py` tops out ~60 days).
2. ID: none (§1.3 pt 1). Stated irreducible limit: free options 15-min delayed, free equity ~2.5% of volume (IEX); system deliberately doesn't compete on latency. Loc:54-59. Unblock: Partly — options-delay half removable once chain source is real-time (Cross-cutting #1); equity-volume half already superseded in code but via a different non-Webull real-time consensus (stockanalysis.com + pyth.network — `data/spot.py` has zero Webull references). Code: partly-built.
3. ID: none (§5.1 table). "Alpaca real-time equity — IEX feed" — specific planned source, needs key, capped at ~2.5% volume. Loc:254. Unblock: N/A/superseded — this design was abandoned, not unblocked; Alpaca/IEX appears nowhere as a live client. Code: not-built.
4. ID: none (§6.5). Options-flow trade-side classification (lift-the-offer vs hit-the-bid) explicitly not computed — module "never guesses." Loc:380-381. Why: "not available from delayed aggregate data." Unblock: Partly — real-time tick-level data with contemporaneous bid/ask + quote_time (Webull now provides) is the structural prerequisite, but no classification logic exists yet and would need to be written, plus the chain is still snapshot-polled not trade-tick-streamed. Code: not-built — `compute/flow.py:1-10` docstring still states side classification unavailable; `grep -rn "aggressor|trade_side" src/tbot` → zero hits.
5. ID: R8 (§7.2). "Limit orders only, never market" — rationale given: "delayed data makes market orders unpriceable." Loc:438,394. Unblock: No — even with real-time data this stays enforced, for two further independent reasons found live: it's also a standing CLAUDE.md risk-policy invariant, AND the venue itself structurally rejects market orders on options regardless of freshness. Code: exists, fully built and actively enforced, not expected to change — `risk/order.py:22`, `risk/rules.py:522-524` (R8), `broker/webull.py:1353-1356,584-593`.
6. ID: none (§0 table item 4). FRED API key — macro regime context, optional. Loc:22. Unblock: No — unrelated to Webull, still needs a FRED key. Code: not-built — zero FRED integration anywhere.
7. ID: none (§0 table item 5). Reddit OAuth app — sentiment corroboration source. Loc:23. Unblock: No — unrelated to Webull; has since regressed further. Code: not-built and actively removed — `data/sources.py:9-15`: "no Reddit spec and no FRED spec in NEWS_SOURCES... Both are gone."

NON-DATA-BLOCKED:
a. Supabase project — Postgres mirror/multi-machine, infra decision. Loc:20. b. OpenRouter API key — LLM agent layer, model access not market data. Loc:21. c. Paper account settings confirmation — ops confirmation. Loc:24. d. Whether the Mac stays awake — operational/environment decision. Loc:25. e. Out-of-scope bullets (naked shorts, real money, non-TSLA, paid feeds, sub-second execution) — business/risk scope boundaries. Loc:103-107. f. Cboe delayed quotes off by default — gated for ToS/legal reasons ("automated extraction prohibited"), not the 15-min delay itself. Loc:251. g. Strategy Arena scaled to 30-40 (not 100) — statistical/scope decision on trade cadence. Loc:590-592.

================================================================================
FILE: docs/REQUIREMENTS.md — 4 data-blocked, 9 non-data-blocked
================================================================================

DATA-BLOCKED:
1. ID: E2. Databento real-time feed — "$199/month minimum, no live licence on this account." Loc:136. Unblock: Partly — the need is now met by Webull instead; Databento itself remains paid-blocked and unused (`data/databento.py:1-9`). Code: exists-but-off for Databento (spend-capped, never wired by design). Webull substitute: exists-but-off (Cross-cutting #2).
2. ID: E3. Webull market data as a source. Loc:137,140-143,164,171. Why: at time of writing, "SCHEDULED end of week 21 Sep" — not yet integrated. Unblock: Yes — this is the item the task background says has now arrived. Code: exists-but-off — `data/webull_chain.py`, `data/webull_quotes.py`, `broker/webull.py` all exist and are wired at various levels (overlay level per Cross-cutting #2); arms only via env switches, both currently gated as described.
3. ID: E4. Every-1-minute option data (chain freshness) — "BLOCKED on E3... chain is 15 min stale; delay_minutes:15 is the field that would change." Loc:138. Unblock: Yes, per today's live probe (`delay_minutes:[0.0]`). Code: exists-but-off — `data/webull_chain.py:47-58` (staleness rule), `data/webull_quotes.py:18-33` (`quote_age_for` feeding R9), gated behind the same disarmed switches.
4. ID: B5. News-driven pump/dump trading — "BLOCKED on C1... untestable while no news history exists." Loc:89. Note: proximate blocker C1 (news persistence) is an engineering gap (no writer), not data-availability — B5 itself doesn't depend on real-time price/options data. Listed here only to keep the dependency chain visible; substantively a non-data block (see below). Real-time Webull data does NOT unblock it.

NON-DATA-BLOCKED:
a. A3/A4 — learned confidence gate not wired (two graded records exist, only one gates anything) — architecture/wiring defect. Loc:24-25,28-77. b. A5 — "scale when confidence above 80%" WON'T WORK, highest ever recorded is 0.76, score 5x overconfident — measured statistical finding. Loc:26. c. C1 — news persistence writer, "no writer existed anywhere in src/, ~486 headlines/cycle discarded" — pure engineering-time gap (headlines were already arriving live). Loc:106. [Note: a later sub-agent verified this is now DONE — `storage/news_store.py` has INSERT statements, called from `app.py:1836`.] d. B5 (root cause) — same as C1. Loc:89. e. B1 — detect sudden pump/dump mid-session, OPEN, genuine scope gap in `opening_drive`. Loc:85. f. B2/B3/B4 — buy/fade the shock, WON'T WORK, measured and refused on historical price data that was fully available — statistical finding. Loc:86-88. g. C3 — trade on breaking news, OPEN, "single-source stories cap at ~0.225 by design... speed vs safety, current setting chooses safety" — risk-policy decision. Loc:108. h. D3 — resting protective sell at venue, BLOCKED: "armed on this host; venue answered none. Deferred to prod by the operator" — deployment-readiness decision. Loc:122,125-127. i. D4 — adaptive target, OPEN: "the one exit dimension tested came back flat" — measured null result. Loc:123.

================================================================================
FILE: docs/SETUP.md — 2 data-blocked, 6 non-data-blocked (2 more borderline, see note)
================================================================================

DATA-BLOCKED:
1. ID: none. Historical event study needing years of 5-minute bars. Loc:57-58,257. Why: "no Alpaca integration was built; bars come from Yahoo, capped at ~85 days." Unblock: No — needs an Alpaca adapter or equivalent historical-bars source, a different need than real-time streaming. Code: not-built — no Alpaca client/fetcher/broker anywhere in `src/`; confirmed still current at `web/api.py:305-307` ("historical event study," PLANNED, "blocked on five years of 5-minute bars").
2. ID: none. Paper-fill validation probe ("Does a paper limit order fill near the repriced estimate?"). Loc:260. Why: "Not yet answerable — no venue is connected." Unblock: Partly — a live venue (`broker/webull.py`) now exists and can `preview_order`; underlying need was venue connection, not price data specifically. Code: partly-built — `broker/webull.py` is a full order adapter (verified `1418-3320`); `SPEC-adaptive-resting-exit.md` records `preview_order` actually probed live on 2026-09-21.

NON-DATA-BLOCKED:
a. Yahoo sources off (`TBOT_ALLOW_YAHOO`) — robots.txt/ToS, "every Yahoo source ships off... turning it on is a ToS decision the operator makes." Disables MACD, RSI, regime read, opening drive, realised-vol baseline. Loc:62-67. NOT a data-quality issue — Yahoo's data itself is fine, it's legal.
b. Alpaca adapter not built (broker side) — general unbuilt engineering work. Loc:43-46,55-58.
c. Reddit/FRED credentials — declared but disabled until credentials arrive, never actually requested/wired (borderline; not counted as data-availability deferral by the sub-agent). Loc:35.
d. Docker "does not solve" list (IP reputation, no instance lock, backup discipline, Mac-sleep) — infra/ops. Loc:162-206.
e. `day_trade_policy` dead config — declared, consulted by nothing — scope/engineering. Loc:217-219.
f. `parquet_dir`/option-book writer — now DONE, noted only as not a live deferral. Loc:233-247.

================================================================================
FILE: docs/SPEC-adaptive-resting-exit.md — 3 data-blocked, 2 non-data-blocked
================================================================================

DATA-BLOCKED:
1. ID: none. Build-order step 3: "Amend on a corrected mark — raise when evidence extends, move nearer when momentum fades." Gate: "needs live underlying." Loc:100,75-91. Why: stale/delayed spot feed meant amending a resting order off it would ratchet to a price that never existed (measured: bot's mark $0.945/$1.14 vs real price ~$1.10/$0.90). Unblock: Yes — real-time stock snapshot/tick data is exactly the named gate, now live (`docs/audit/webull-data-capabilities.md:48-51,90-96`: stock_snapshot, stock_tick, stock_quotes_depth all return live). Code: exists-but-off — full ratchet mechanism built and wired: `broker/webull.py:2120-2201` (`reprice_protection`, refuses to widen a stop), called from `engine.py:3427` inside the per-position protective-order loop (`engine.py:3380-3430`). Gated behind `protective_orders_enabled` (`config.py:460`, default False) and explicitly disarmed per `docs/BUILD-STATUS.md:9` ("protective orders: off ← disarmed tonight so the 09:30 deadlock cannot recur" — an operational reason, not data, as of most recent status).
2. ID: none. Build-order step 4: "Two legs + cancel-on-fill, only if divergence can be made loud." Gate: "after 3." Loc:101. Unblock: Indirectly yes once step 3's data need is met, but sequencing not a direct data block. Code: not-built — no second-leg-plus-cancel-on-fill logic exists.
3. ID: none. Trailing-stop design ("why it waits for live data, in one measurement"). Loc:165-172. Why: same stale-mark problem as item 1 (at 10:14 the bot displayed $1.14 while real price was $0.90). Unblock: Yes, same reasoning as item 1 (same underlying mechanism). Code: exists-but-off — same code as item 1, "never walk the stop down" rule at `broker/webull.py:2178-2186`.

NON-DATA-BLOCKED:
a. The no-OCO constraint / one-resting-order-at-a-time decision — venue will hold two resting sells but won't link them ("a naked short this codebase cannot close"). Loc:54-72. Venue-API-limitation/risk-policy decision.
b. Requirement zero (off by default, one switch, read-path-before-write-path). Loc:103-105. Deliberate rollout-safety discipline.

================================================================================
FILE: docs/PLAN-shock-trading.md — 2 data-blocked, 2 non-data-blocked
================================================================================

DATA-BLOCKED:
1. ID: none (§4.3 item 1). "The 15-minute chain" — option prices 900s stale; underlying moves ~$11 in a shock while book says nothing; "may make the feature unbuildable until real-time data lands." Loc:172-175. Unblock: Yes — delay_minutes now measured at 0. Code: exists-but-off — same chain-freshness machinery as REQUIREMENTS E4, disarmed by default; no shock-detector module itself exists in `src/` (`shock_event`/`shock_detector` grep → nothing beyond doc references).
2. ID: none (§4.3 item 7). "Size is not there. bid_size 4 means four... requires the quote sizes that only arrive with the Webull feed." Loc:192-194. Unblock: Yes — confirmed live, 10/10 contracts have both bid/ask sizes. Code: partly-built — `data/webull_quotes.py:9-16` wired into general fill-size realism, but no shock-specific sizing logic exists because the shock-trading feature itself was refused on the evidence (§5, "Do not build the shock trader yet").

NON-DATA-BLOCKED:
a. News persistence (Phase 0, items 0.1-0.4) — "no writer was ever built," an engineering gap explicitly self-named as the "built, tested, never called" pattern (news feed itself already delivers live). Loc:100-113. [Note: subsequently confirmed DONE elsewhere — `storage/news_store.py`.]
b. §4.3 items 2-6,8-14 (halts, feed-glitch-vs-shock, splits, detection-latency, spread-at-moment, limit-orders-only, slippage, backtest rigor, sample floor, false-positive cost, survivorship, IV crush) — required-handling/statistical-rigor requirements for a hypothetical future feature, not deferrals due to missing data. Loc:176-215. c. Overall shock-trading verdict — "Do not build yet... measured at 42.5-47% against a 53% requirement" — statistical refusal on fully-available historical data. Loc:219-224.

================================================================================
FILE: docs/edge-cases.md — 0 data-blocked, 2 non-data-blocked
================================================================================
This is a forward-looking QA/spec catalogue (183 numbered EC items, EC-01 through EC-120 individually checked plus a 63-case summary) — describes required handling for conditions the system must always guard against, not features deferred pending better data. Several (EC-25 stale-200, EC-27 OI-discontinuity, EC-40 delayed-feed-holiday, EC-104's "spot mismatch between real-time price and delayed greeks") are about handling delayed/partial data robustly, not a feature blocked pending data.

NON-DATA-BLOCKED:
a. EC-103 — Google News robots.txt crawl, "opt-in only, at most every 5 minutes... assert the opt-in gate defaults off." Loc:171. ToS/robots.txt (legal), not data.
b. EC-104 — Cboe IP-block risk, "switchable, off by default... Alpaca snapshots as the legitimate primary." Loc:172. ToS/automated-extraction risk (legal/operational).

================================================================================
FILE: docs/AUDIT-2026-09-09.md — 1 data-blocked, 4 non-data-blocked
================================================================================

DATA-BLOCKED:
1. ID: none. Historical event study (PLANNED row). Loc:283-285. Why: "blocked on five years of five-minute bars that Yahoo caps at ~85 days." Unblock: No — needs deep historical bars, not real-time options data; Webull entitlement does nothing for backfill depth. Code: not-built — confirmed current at `web/api.py:305-307` unchanged since audit.

NON-DATA-BLOCKED:
a. No Alpaca broker/news integration — scope/roadmap, no data reason given. Loc:274-282. b. Thirteen config keys declared and read by nothing — design/scope reasons given. Loc:256-272. c. No parquet archival (as of the audit, now closed 2026-09-16) — tied to Supabase plan/engineering time. Loc:303-307. d. Reflection horizon (`DEFAULT_HORIZON_MIN=60`) grades trades at halfway point of longer holds — "flagged rather than silently adjusted," engineering complexity not data. Loc:321-346.

================================================================================
FILE: docs/AUDIT-2026-09-18.md — 1 data-blocked, 0 non-data-blocked
================================================================================

DATA-BLOCKED:
1. ID: none. Databento never called by the live cycle loop; all spend is manual backfill. Loc:202-203. Unblock: No/Partly — Webull can substitute for what a live Databento feed would have done, but that's a separate integration; Databento's own "no live licence" gap is untouched. Code: partly-built — `data/databento.py`/`databento_cli.py` exist, used only by research/backtest modules; `grep` of `app.py` for "databento" → zero hits.

No non-data-blocked items met the bar in this file (several apparent gaps shown in the doc itself to be correct-by-design; open todos without a stated "blocked because X" reason were excluded).

================================================================================
FILE: docs/ANSWER-does-staleness-matter.md — 4 data-blocked, 1 non-data-blocked
================================================================================

DATA-BLOCKED:
1. ID: none. Entry-side quote-freshness correction — only the EXIT path was corrected by freshmark; entry limits struck off the raw 900s-old book, worth a measured $25.29/contract. Loc:237-241,262-271. Unblock: N/A — fixed by engineering, not new data. Code: NOW BUILT — `compute/marketview.py:30-80,487,598,647` — both entry and exit now apply the freshmark correction. (Was previously exists-but-off, confirmed now fixed.)
2. ID: none. Freshmark's correction disables itself above a $4.00 15-minute underlying move (`MAX_MOVE`), reverting to a loose bound exactly when error is largest (median $33, p90 $90.50). Loc:273-279,366. Unblock: Structurally yes if quotes were genuinely real-time, but production Webull access has its own separate blocker (item 3 below); today the answer is no/not yet — doc itself frames the practical fix as "engineering only." Code: exists, unchanged — `compute/freshmark.py: MAX_MOVE=4.00 (305), BOUND_PAST_MAX_MOVE=True (407)`.
3. ID: none. Real-time OPRA quotes — "the only real fix" — unbuilt. Loc:364. Why: "$199/month, plus a live client, CRAM handshake and DBN decoder that do not exist." Unblock: Partly — Webull's real-time feed is a plausible cheaper substitute for the named $199/mo Databento product, but as literally stated (Databento's CRAM/DBN protocol) this remains unbought. Code: not-built.
4. ID: none. Measuring actual quote delay (`age_is_measured`) instead of asserting constant 900s. Loc:367. Why: "blocked by Webull HTTP 401." Unblock: Yes — production credentials/entitlement now available, resolving the named blocker. Code: exists-but-off in the sense of env-gated — built and actively called (`data/quote_overlay.py:447-467`, `data/chain.py:764,769-784`, `app.py:4905-4989`), active once the deployment's environment carries the credentials.

NON-DATA-BLOCKED:
a. R3's liquidity gate not consulting `open_interest_known`, refusing ~25% of quoted Nasdaq rows on a fabricated zero. Loc:328-334,368. Explicitly labeled "engineering only" — a bug where code failed to consult a flag that already existed. Code state: NOW FIXED — `risk/rules.py:262,300` (`r3_liquidity_gate` now checks `open_interest_known`).

================================================================================
FILE: docs/REPORT-data-sources-2026-09-18.md — 5 data-blocked, 3 non-data-blocked
================================================================================

DATA-BLOCKED:
1. ID: none. R9's quote-freshness gate had fired 0 times in 1,512 cycles — never had a true timestamp to evaluate. Loc:90-92. Unblock: Yes — quote_overlay now stamps real ages R9 can read. Code: exists and wired, env-gated — `risk/rules.py:530-579` (`r9_quote_freshness`), fed by `app.py:4905-4989`.
2. ID: E4. "1-minute option bars" — "REQUIREMENTS.md lists this as BLOCKED. It is not blocked — it works now, free." Loc:95-97 (cf. REQUIREMENTS.md:138). Unblock: report itself claims Yes as of 09-18 (technically obtainable free). Code: NOT-BUILT regardless — `grep` of `webull_quotes.py`/`webull_chain.py` for bars/minute finds no function fetching option 1-minute bars; the capability was asserted feasible but never implemented.
3. ID: none. Replacing the full option chain (2,212 contracts) with Webull REST snapshots is impossible at the sandbox tier's 20-symbols-per-request cap (would need 111 requests/cycle, 25.6s of a 60s budget). Loc:111-123. Unblock: Partly — a full solution (`WebullChainBuilder`, tiered batching) has since been built (Cross-cutting #1) but has zero callers anywhere in `src/tbot` (confirmed by grep; `app.py:4905-4911` still lists only cboe/nasdaq/yahoo). `data/chain.py:774-782` even documents webull_chain by name as the intended fix but not wired in. Code: partly-built (fully built, not called).
4. ID: none. Webull MQTT streaming — "the path that could replace the chain... genuinely real-time... tested and blocked" (rc 104, "Invalid AppKey," plus production-credential/OPRA-entitlement blocker). Loc:125-127,131-168. Unblock: Task background states production credentials and a streaming client are now available, which would resolve the named blocker — but code state: NOT-BUILT. No Webull streaming/MQTT client anywhere in `src/tbot` or `scripts/`.
5. ID: none. The Webull quote reader itself was "wired to nothing" (commit ae8c7db); table shows "Webull snapshot | built, disarmed." Loc:243,44. Unblock: Yes — now resolved. Code: exists and wired — `WebullQuotes` called every cycle (`app.py:4919-4989`), `WebullBroker` is a live order-placing subclass (`broker/webull.py:945`); `app.py` comments (306-311) record real fills: "six TSLA calls bought at Webull on 2026-09-21."

NON-DATA-BLOCKED:
a. One-lot-only trading (`quantity=1` hardcoded) — doc explicitly refutes a data-blocked reading: "'Sizes end one-lot-only trading.' False... deliberately." Loc:100-105. Sizing/scoring policy choice. Code: `compute/decision.py:722`.
b. News corroboration threshold is the actual binding constraint on trading, not data quality — "Real-time data does not unblock trading. This does" — even with perfect data best contract reaches only 15% against a 40% bar. Loc:178-189. Corroboration/editorial-diversity policy.
c. Sample-floor gate on learned lessons — three inflated lessons at n=4 against floor of 30. Loc:212-213. Standing learning-integrity policy.

================================================================================
FILE: docs/strategy-arena-guide.md — 1 data-blocked, 2 non-data-blocked
================================================================================

DATA-BLOCKED:
1. ID: none (§14 table row). Pure historical backtesting on 100% recorded (non-modelled) option-chain prices not adopted; a four-tier provenance-labelling system built as substitute so modelled/recorded prices are never blended. Loc:490. Why: "No free historical option chains exist; modelled prices must never be mixed with recorded ones." Unblock: Partly — live Webull snapshots let new data be recorded going forward, but supply no retroactive backfill of past option chains; still needs a licensed historical options feed. Databento confirmed still absent for this purpose (`data/databento.py:3-12`: no live licence; even historical OPRA.PILLAR lags 194 min). Code: partly-built — four-tier provenance fully built and used (`research/metrics.py:144-150`, `research/lab.py:1516,1600`, `learning/reflection.py:158`, `research/intraday_exit_replay.py:1539,1670-1671`, `storage/db.py:806`), but retiring the "modelled" tier is not built and structurally can't be yet.

NON-DATA-BLOCKED:
a. "100 strategies | start with 30-40" — gated on trade frequency/statistical sample size, not data. Loc:487. b. "Weighted score ranks finalists, plus a minimum-sample gate" — gated on sample-size/risk policy. Loc:489.

================================================================================
FILE: docs/tradingagents-reference.md — 0 data-blocked, 0 non-data-blocked
================================================================================
Nothing relevant. This is a fidelity-checked architecture reference for the upstream (external, third-party) TauricResearch/TradingAgents repo — every "no greeks/no options/stale/delayed" statement describes the upstream framework's own limitations, not this project's own deferred features. §12 "What we deliberately do not take" (320-328) lists permanent architecture choices, none gated on data availability.

================================================================================
FILE: docs/specs/spec-supervision/SPEC.md — 2 data-blocked, 9 non-data-blocked
================================================================================

DATA-BLOCKED:
1. ID: CAP-7. "Configuration that disables a data path fails loudly at boot" — a malformed/placeholder credential for the Webull real-time quotes path should be refused at startup with fix named, instead of silently disabling the measured data path. Loc:63-65. Unblock: N/A directly (supervision guard), but its target is exactly the live-data problem. Code: partly-built — endpoint half built (`endpoint_problem()` at `data/webull_quotes.py:245-298`, `from_env()` logs actionable error at `730-745`); key half not built to the same standard — `from_env()` (712-725) only checks bare presence, no placeholder-shape detection, matching the doc's own "not yet for the keys" caveat.
2. ID: none (last Open Question). Whether `WEBULL_DATA_ENDPOINT` should even point at `api.webull.com` (production trading host) vs `data-api.webull.com` (quotes) is unresolved; fixing only the syntax could arm the wrong host. Loc:118. Unblock: No — this open question is precisely what stands between the project and a working real-time quotes path; needs an operator decision. Code: exists-but-off, verified live — `.env:43` still reads the exact defect described (Cross-cutting #2); `endpoint_problem()`/`from_env()` still catch it and return None; the quotes overlay is armed (`TBOT_WEBULL_QUOTES=1`) but disabled by this exact unresolved question.

NON-DATA-BLOCKED (9): a. No phone/email delivery — operator preference/scope. Loc:88. b. No acting from the dashboard — architecture/risk-policy invariant. Loc:89. c. No change to any trading rule/threshold/strategy/sizing — scope decision. Loc:90. d. No log aggregation/metrics/alerting SaaS — cost/infra constraint ("zero-cost is a project constraint"). Loc:91. e. Not a fix for the unauthenticated tunnel — security/infra, explicitly out of scope. Loc:92. f. Not a second implementation of the venue guard — engineering/process decision. Loc:93. g. Open Question: exact cycle count for "certainly not transient" (CAP-2) — deferred pending a threshold measurement, not data. Loc:115. h. Open Question: should CAP-3's ladder govern existing log.error calls — deferred on engineering-time/scope grounds (re-grading 347 sites too large a change). Loc:116. i. Open Question: does CAP-10 still need building given CAP-1 — engineering cost/benefit judgment. Loc:117.

================================================================================
FILE: docs/specs/spec-supervision/failure-modes.md — 2 data-blocked, 4 non-data-blocked
================================================================================

DATA-BLOCKED:
1. #15. "WEBULL_DATA_ENDPOINT carries a trailing # comment inside the value, so measured quotes are OFF." Loc:39. Why: "16 boot errors in the live log; the value may also be the wrong host." Unblock: No — this row IS the mechanism currently disabling real-time Webull quotes (Cross-cutting #2). Code: exists-but-off, confirmed still true — `.env:43` identical broken value; `endpoint_problem()`/`from_env()` (`data/webull_quotes.py:245-298,730-745`) still detect it and return None every cycle.
2. #16. "WEBULL_DATA_APP_KEY/_SECRET are still 21- and 24-char placeholders," which "fail silently rather than at boot." Loc:40. Unblock: This specific defect appears RESOLVED in the current environment — `.env` now shows a 35-char key and 32-char secret, matching the working trading pair's pattern, not the 21/24-char placeholders described. Code: partly-built — credentials themselves look fixed (config, not code), but the boot-time detection code this failure asked for is still not built — `from_env()` (`webull_quotes.py:712-725`) only checks presence, not shape/length, so a future regression to a placeholder would go uncaught (same gap noted under SPEC.md CAP-7 above).

NON-DATA-BLOCKED (4): a. #12 — `_deferred_exit_cycles` written and cleared but never read (counted to 244, escalated on none) — wiring/engineering gap. Loc:36. b. #13 — no notification path exists anywhere in src/ (61MB log, 347 unread ERROR) — missing feature, engineering scope. Loc:37. c. #14 — nothing proves supervision itself is alive — missing feature, engineering. Loc:38. d. #17 — Cloudflare tunnel has no authentication, declared a non-goal here — security/infra, explicitly deferred. Loc:46.

Note from sub-agent: as of the direct `.env` read during this research, this specific Webull quotes overlay path is still disabled by the unfixed `.env:43` config defect and the SPEC.md open question about which host is correct (line 118) is still unanswered — flagged rather than assumed resolved, since "whatever real-time Webull data the trading loop is actually consuming right now must be coming through a different path than this overlay."

================================================================================
FILES: docs/research/*.md (13 files) — 0 data-blocked, 0 non-data-blocked
================================================================================
All 13 files read/skimmed. None contain an instance of THIS project deciding to defer/gate/disable/leave-half-built a feature of its own code specifically because of delayed/missing market data. Per file: README.md (index, nothing relevant), alpaca-paper-trading-for-us-equity-options-tsla.md (vendor research on Alpaca's own limits, not this project's decisions), backtesting-tsla-option-strategies-with-zero-paid-data.md (vendor comparison), free-historical-news-archives-5-years-back-with-minute-level.md (news-source research), free-legitimate-sources-of-tsla-tesla-moving-news-and-sentim.md (news/sentiment source research), free-sources-of-5-years-of-5-minute-or-1-minute-historical-o.md (OHLCV vendor research), free-us-option-chain-data-sources-for-tsla-quotes-oi-volume-.md (options-chain vendor research), indicator-edge-measured.md (MACD/RSI exclusion is a statistical finding, not a data-availability gate — does not qualify), openrouter-free-models-and-zero-cost-rate-limit-aware-llm-mo.md (LLM-provider research), supabase-free-tier-as-system-of-record-for-a-real-time-tsla-.md (Supabase platform research), tradingagents-claims.md (comparative research about a separate external framework, not this project's own codebase — confirmed this project lives under `src/tbot/`, the file's citations are all to a different `tradingagents/` package), us-equity-options-market-rules-and-edge-cases-a-rule-enforci.md (regulatory/market-structure research with forward-looking recommendations, not records of past deferrals).

================================================================================
FINAL COUNT SUMMARY
================================================================================
Total data-blocked items found: 88
Total non-data-blocked items found: 94 (96 if two borderline SETUP.md items are counted)

Breakdown by file (data-blocked / non-data-blocked):
- docs/PRD-databento-realtime-and-today.md: 21 / 5
- docs/PRD-decision-loop.md: 1 / 2
- docs/PRD-feature-integration.md: 2 / 4
- docs/PRD-fixes-today.md: 0 / 5
- docs/PRD-learned-confidence.md: 0 / 5
- docs/PRD-potential-buys.md: 0 / 4
- docs/PRD-shock-detector.md: 4 / 3
- docs/PRD-state-of-the-system.md: 9 / 1
- docs/PRD-today-with-what-we-have.md: 5 / 1
- docs/PRD-venue-reconciliation.md: 0 / 3
- docs/PRD-webull-market-data.md: 8 / 4
- docs/PRD-weekend-fixes.md: 4 / 6
- docs/PRD.md: 7 / 7
- docs/REQUIREMENTS.md: 4 / 9
- docs/SETUP.md: 2 / 6 (or 8)
- docs/SPEC-adaptive-resting-exit.md: 3 / 2
- docs/PLAN-shock-trading.md: 2 / 2
- docs/edge-cases.md: 0 / 2
- docs/AUDIT-2026-09-09.md: 1 / 4
- docs/AUDIT-2026-09-18.md: 1 / 0
- docs/ANSWER-does-staleness-matter.md: 4 / 1
- docs/REPORT-data-sources-2026-09-18.md: 5 / 3
- docs/strategy-arena-guide.md: 1 / 2
- docs/tradingagents-reference.md: 0 / 0
- docs/specs/spec-supervision/SPEC.md: 2 / 9
- docs/specs/spec-supervision/failure-modes.md: 2 / 4
- docs/research/*.md (13 files): 0 / 0

The single most consequential fact across every file: real-time, OPRA-licensed, delay-0 Webull data is now genuinely reachable with the account's credentials (independently verified live today via `docs/audit/webull-data-capabilities.md`), but the live trading loop is not yet consuming it as a primary source — blocked by exactly two concrete, fixable things: (1) the full `webull_chain.py` primary-chain builder is built and tested but never imported/called by `app.py`/`chain_router.py`, and (2) the lighter "quote overlay" that IS wired into the live cycle is disabled by a one-line `.env:43` config defect (`WEBULL_DATA_ENDPOINT=api.webull.com      # only if y`, trailing comment read as literal text).