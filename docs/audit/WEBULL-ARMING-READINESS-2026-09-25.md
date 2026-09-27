# Webull real-time chain: arming readiness, 2026-09-25

Synthesis of four independent read-only audits (prices, orders, health, gates).
Two refuters checked every serious finding. A finding appears below only if both
refuters, or a majority, said it holds, and it carries the refuters' corrected
severity and blocking call. Where the two refuters split, this says so.

Written 01:50 ET. Branch `base_tsla`, HEAD `2e9d3c0`. The audits read `528d0f5`
and `0ed9b7d`. I checked the gap with `git diff --stat 528d0f5 2e9d3c0 -- src scripts`.
It touches only `app.py`, in the learning `_learn` sources and the proposer's
`news_sources` meta, plus `learning/*`. Nothing changed in `webull_*`,
`chain_router`, `repricer`, `exits`, `engine` or `broker`. If anything merges
before 06:15, repeat that check against the SHA the 06:20 test boot loads.

---

## 1. Verdict

**ARM AT ~10:00 IF THE GATES PASS.** No surviving finding shows a place where
arming moves money wrongly. The order path cannot reach the production data key:
the paper host is enforced in the constructor, orders are LIMIT/DAY/qty 1, and
protective orders stay off. If the chain dies, the bot falls back to the Cboe
book it trades on today. Everything that blocks arming is either a `.env` line or
a measurement, and none of it needs code, so the 06:15-16:05 merge hold does not
stand in the way.

A NO-GO at 10:02 is a real possibility. The pre-open preview missed M3 (hot
coverage 0.886 against a 0.99 gate) and M5. Those numbers were taken after hours
and are below the sample floor, so they are not findings, but they give no
comfort either.

---

## 2. Findings that block arming

| # | Finding | Severity | Fix | Can it land before the open? |
|---|---|---|---|---|
| B1 | `.env:43` reads `WEBULL_DATA_ENDPOINT=api.webull.com      # only if y`. `endpoint_problem()` (webull_quotes.py:278-329) rejects any `#`, and `WebullQuotes.from_env()` then returns None (webull_quotes.py:997-1010). `app.py:5083-5098` leaves `webull_chain_builder=None`, so `TBOT_WEBULL_CHAIN=1` would silently arm nothing. `TBOT_WEBULL_QUOTES=1` is already a no-op today. I re-checked at 01:48 ET: the `#` is still on the line. Refuter 2 found the matching ERROR on every boot from 2026-09-19 to 2026-09-24 16:08 ET in `logs/tbot.err.log`. | OPERATIONAL. Both refuters say it holds and blocks. | The operator edits `.env` (plan step E1): the line must be exactly `WEBULL_DATA_ENDPOINT=api.webull.com`, with any note on its own line above. | **Yes.** This is config, not code, so the merge hold does not apply. It takes effect at the next restart: the 07:00 kickstart if done before 07:00, otherwise the arming restart. |
| B2 | The design's mandatory gate has not run: at least 30 **in-session** cycles of `scripts/measure_webull_chain.py`, every M1-M7 bar passing (DESIGN §7; RUNBOOK §2 "Do not arm this blind"). The only data is a 3-cycle **pre-open** run (`docs/audit/webull-chain-measure-preopen-2026-09-25.json`, 1 cycle with a snapshot), which is below the floor and is not a finding. | OPERATIONAL. Both refuters say it holds and blocks until the run passes. It does not block the whole day. | No fix is needed. pid 48083 is alive: it sleeps until 09:30:30 ET, then runs `--cycles 30 --interval-s 60 --output docs/audit/webull-chain-measure-inses-2026-09-25.json` with `WEBULL_DATA_ENDPOINT=api.webull.com` on its own command line, so B1 does not affect it (`load_dotenv` never overwrites an existing variable, postgres.py:504-520). It should finish at about 10:01-10:03. | Not before the open. At the earliest it clears around 10:02. |
| B3 | **The refuters split on this one.** Design §7 M3 says: "If an answered row can **omit** `bid` rather than send 0, arming is blocked." `quote_from_snapshot` returns None when bid or ask is missing (webull_quotes.py:548-551). An answered no-bid row therefore looks exactly like an unanswered one, and a held contract falls back to an older mark. The measurement tool admits it cannot tell the two apart (field `m3_no_bid_rows_not_separable_from_unanswered`). I found no recorded evidence in `docs/audit` of how Webull represents a no-bid contract. | Both refuters say it holds. Refuter 1: MEDIUM, blocks, because the design gate is undecided and undecided is not passed. Refuter 2: LOW, does not block, because coverage misses in the same direction either way and the held-quote fallback is logged (engine.py:4629). The finder called it MONEY; neither refuter traced an order, so it is not MONEY. | Look at one raw in-session `get_option_snapshot` payload that contains a zero-bid wing contract, read-only, and record whether `bid` is present as 0 or missing. This audit was forbidden to call Webull, so it has not been done. | Yes, and no code is needed: it is one request after 09:30. If it is still undecided at 10:02, design §7 says NO-GO. Overriding that is the operator's call, and the reason must be written down. |

Not a blocker (refuted as one): "the chain is not armed on the live bot". Both
refuters rated this INFO. It is the expected pre-arm state, not an obstacle.

---

## 3. Surviving findings that do not block

These are ordered by severity. "Fix" is a code change, so none can go live before
16:05 ET today.

| # | Finding | Corrected severity | Evidence | Watch or fix |
|---|---|---|---|---|
| N1 | If Webull omits theta, the chain path turns it into `0.0` (webull_quotes.py:573). `should_exit` then charges no decay, and the THETA exit can never fire (exits.py:1591-1598). The overlay path keeps None (webull_quotes.py:638). The Cboe parser has the same defect (chain.py:1234), so Webull inherits it rather than introducing it. Two refuters reproduced it through the real parser: a missing theta gives HOLD, while None gives THETA at 1.2-1.5 h. | **LATENT MONEY.** The path is real, but there is no evidence Webull omits theta: the one captured row has -0.5023, and the Cboe book has 0 of 704,460 rows at zero. The damage is bounded by TIME (2.0 h), STOP and SESSION_END. | engine.py:2342-2343, webull_chain.py:685-698 | Fix after today: keep theta as None, with a regression test named after the mistake. Today: count the `webull_chain` rows in `option_book` where theta == 0 in the delta band (see §4 P9). |
| N2 | Pre-open hot coverage (0.886) was below the builder's 0.90 floor. In session the router may alternate between the Webull and Cboe books from cycle to cycle, so the mark and exit basis jump between two clocks. | OPERATIONAL | webull_chain.py:165; app.py:5148 `rank_every_cycle`; exits.py:1771-1774 only lowers a limit | Gate M3 (≥0.99) is the control for this. |
| N3 | The delayed-quote correction (`shift_marks`) still runs on a real-time book. It checks nothing about the book's freshness, and it fires whenever the Webull stock print and the book's parity spot differ by $0.25-$4.00. On a fresh book that gap is parity noise plus the few seconds between the two fetches, not staleness. Offline, it raised a buy limit from 1.23 to 1.29. It is dormant today because Cboe's underlying is as stale as its book, and arming wakes it. | OPERATIONAL | freshmark.py:718-786; webull_chain.py:864 vs :876; marketview.py:894-897; app.py:4689-4693 | Watch `/api/freshness` `shifted_count` (P8). Later, fix by requiring the spot and the print to be paired in time. |
| N4 | The repricer's fair-value band collapses to about half the spread + $0.20 when `data_age_s` ≈ 0. If Webull's `imp_vol` does not reproduce its own mid within that, entries are refused as "offered above fair value", while the same contract on a 900 s book would pass. This is designed and test-locked behaviour (tests/test_repricer.py:93-105). | OPERATIONAL. It fails safe: the bot trades less, never mis-trades. | repricer.py:377-378, 507-511; app.py:3014, 3053, 4114 | P10 |
| N5 | The data score takes the **single oldest** in-band row (confidence.py:512, 536, weight 0.35 at :568). One quiet row older than 1,200 s drops Webull to about 0.61, below the router's 0.70. What `quote_time` means in session is unknown. | OPERATIONAL | confidence.py; chain.py:808-866 | P3, P5 |
| N6 | If production rows still declare `delay_minutes=15`, the worse-of rule makes the whole book 900 s old. This fails safe, and the premise is weakly contradicted: a 2026-09-24 probe on the production key declared `[0.0]` (webull-data-capabilities.md:325-346). The measurement JSON does not record `delay_minutes`. | OPERATIONAL | webull_chain.py:1361-1423 | P3 (the "declared" value in the log line) |
| N7 | A held contract the chosen book fails to quote is back-filled from the last four published books (app.py:4727-4752, 4890-4896, 5032). That can be an older Cboe book, labelled `basis="recorded"` with its age. The exit-pricing history layer (engine.py:4060-4130) has no age bound of its own. The engine-memory layer is capped at 900 s. | OPERATIONAL | as cited | P11. Later: give layer 2 an explicit age bound. |
| N8 | Health registers `webull_chain` with `expected_gap_s=900` (app.py:2422). DEGRADED comes at 1,800 s and DEAD at 4,500 s, so a frozen feed reads healthy on the ladder for up to about 75 minutes. Prices are unaffected, because the router's `max_age_s=1200` ceiling (chain_router.py:443, 774) and R9 key on measured age. | OPERATIONAL | ops/health.py:384-406 | Tighten to the measured p90 after arming (design §7-M1). |
| N9 | The rate limiter is pinned at the sandbox figure, 24 requests per 60 s (webull_chain.py:191, 213). `app.py:5086-5093` passes no production figure, so the builder cannot use the 60/60 s production allowance. This is conservative: a shortfall means the book is refused and Cboe is used. | OPERATIONAL | as cited | Wire it from config later. |
| N10 | When Cboe wins, the overlay's request (one batch per cycle) goes through the shared reader but not through the builder's `_snapshot_limiter` (app.py:5151-5230, 5202). The "one rolling budget" comment at app.py:5176-5178 is only true inside the builder. The worst case is about 27 requests per 60 s, under both limits. | OPERATIONAL | webull_chain.py:743-744, 1177-1189 | None today. |
| N11 | Cross-process load: the live bot's reader and `measure_webull_chain.py` each keep their own in-memory limiter on the same `WEBULL_DATA_APP_KEY`, and no design gate covers the combination. Before arming, the load is the overlay (about 1 per cycle) plus the measurement (about 25): about 26 per 60 s. **If the measurement is run again after arming, the worst case is 24 + 24 = 48 per 60 s**, which is under the production 60, and a 429 opens the breaker and falls back to Cboe. | OPERATIONAL, not blocking (both refuters) | webull_chain.py:286-320; measure_webull_chain.py:322-323 | Do not run the measurement tool while the bot is armed. If M4 shows a breaker open, do not assume the tool alone caused it. |
| N12 | Both SDK clients would share `<cwd>/conf/token.txt`, because no code sets `token_dir`. This is dormant: `webull_trade_sdk.log` shows `_check_token_enable result is False` (2026-09-22). | OPERATIONAL | token_storage.py:48-86 | P13 |
| N13 | M2 as implemented mixes liquid and illiquid hot rows into one share (measure_webull_chain.py:242-253). The design's gate names illiquid rows specifically. | OPERATIONAL | as cited | Read M2 through the m1 p99 proxy (§4 G2), not through the share alone. |
| N14 | Cycle time inside the bot with `rank_every_cycle=True` (Cboe fetched in full every cycle) is not measured. The budget constants nest (6 s < 12 s < 15 s), and an overrun fails safe (engine.py:911-948; chain_router.py:722). | OPERATIONAL | as cited | P12 |
| N15 | If the chain dies mid-session, exits still fire. They are priced off Cboe, then history, then the remembered quote (at most 900 s), and they are never refused for staleness. | OPERATIONAL (a safety property, confirmed) | chain_router.py:716-760; engine.py:172, 4104-4183; exits.py:1477-1486 | None needed. |
| N16 | M8 (GEX against Cboe) is not measured anywhere, and by design §7 it is not gated until n ≥ 30. | OPERATIONAL | measure_webull_chain.py:461-464 | Record it as "not applied". |

**Dropped (refuted):** "M9 is never surfaced". The refuters split, so there is
no majority. Refuter 1 showed that `ChainSelection.summary()`
(chain_router.py:324-339) appends `"<source> agrees to X% across N shared
contracts"`, and `/api/blockers` publishes that as the data factor's `why`
(web/api.py:5534, 5569). M9 also applies to delayed Webull only (design §7), and
the router suppresses the cross-check when two books' ages differ by more than
120 s (chain_router.py:1081). Against a 900 s Cboe book, a real-time Webull book
will usually show no agreement line at all, and that is expected.

**Author claims not put to refuters (the finders rated them NONE or cosmetic):**
- No import path runs from the data reader to any order call (AST closure; `tests/test_webull_chain_safety.py`).
- Trading reads only `*_PAPER` names, and `WebullBroker` refuses any host except `api.sandbox.webull.com` (webull.py:280, 1161-1168).
- Order type, TIF and size do not depend on the source.
- Protective orders stay off (config.py:460; live `/api/protection` shows `armed:false`).
- Limits round in the direction that fills (repricer.py:318; exits.py:1775).
- No Cboe number enters a Webull snapshot.
- Warm rows are repriced as if hot (cosmetic).

---

## 4. GO/NO-GO checklist for ~10:02 ET

### Before 09:30 (pre-conditions)

| # | Check | Pass | Source of the number |
|---|---|---|---|
| A1 | `.env:43` is fixed (B1) | The line has no `#`. After the 07:00 boot, `logs/tbot.err.log` has **no** new `WEBULL_DATA_ENDPOINT is not a hostname` ERROR, and the log has `measured quotes armed` (app.py:5143) | a log line |
| A2 | The code the 07:00 kickstart loaded is the code audited | `git diff --stat 528d0f5 <booted SHA> -- src/tbot/data src/tbot/risk src/tbot/broker src/tbot/compute src/tbot/engine.py` is empty, or was reviewed | git |
| A3 | pid 48083 is still alive at 09:30 and starts | Output file `docs/audit/webull-chain-measure-inses-2026-09-25.json` appears at about 10:01-10:03 | `ps -p 48083`; the file |
| A4 | `TBOT_WEBULL_CHAIN` is **not** in the launchd plist | PlistBuddy shows only `TBOT_ALLOW_WEBULL`, `TBOT_DATA_DIR`, `TBOT_DRY_RUN`, `PATH`. Arm through `.env` only: a plist value would override `.env` (postgres.py:504-520), and removing it from `.env` would then not disarm | the plist |

### Gates from the in-session measurement JSON (design §7, applied literally)

| Gate | JSON key | Pass bar |
|---|---|---|
| G0 sample floor | `cycles_with_snapshot` (and `cycles_refused`) | ≥30 cycles with a snapshot, which means `cycles_refused == 0` on a 30-cycle run. Fewer is **insufficient**, and the answer is NO-GO or extend the run. Nothing is estimated. |
| G1 (M1) per-row age | `m1_hot_row_age_s.p90` | ≤30 s (real-time). Also expect p50 to be a few seconds and the ages to vary across rows. |
| G2 (M2) stale rows | `m1_hot_row_age_s.p99` as a proxy; also report `m2_quote_time_equals_last_trade_share_median` | p99 ≤1,200 s, which puts at most 1% of hot rows past 1,200 s, inside the ≤5% bar. If p99 >1,200 s, the share is somewhere between 1% and 10% and cannot be settled, so treat it as a fail. |
| G3 (M3) coverage | `m3_hot_coverage_median` | ≥0.99. Also report `m3_field_presence`. |
| G3b (M3) no-bid representation | none: the tool cannot measure it | B3: one raw payload shows a zero-bid contract with `bid` **present** (0). Missing, or not checked, is NO-GO by the design's wording unless the operator waives it in writing. |
| G4 (M4) load | `m4_seconds_per_cycle.p90`, `m4_breaker_open_cycles` | p90 ≤6.0 s **and** 0 breaker-open cycles (a 429 opens the breaker). Also report `m4_requests_per_cycle.p90`, expected about 25. |
| G5 (M5) stock print | `m5_stock_age_s.p90`, `m5_pyth_gap_usd_median`, `m5_pyth_gap_n` | Age p90 ≤30 s **and** median gap ≤$0.05 with n ≥30. The equity entitlement is unknown (pre-open p50 was 19,797 s). If the age fails, `underlying_realtime` is False and spot pairing can refuse books. |
| G6 (M6) listing | `m6_near_expiry_present`, `m6_listing_size_last` | `true`, and a listing size close to 4,668 |
| G7 (M7) parity | `m7_parity_gap_usd_median`, `m7_n` | Median ≤$0.10. Also note the gap's size: if it is regularly ≥$0.25, expect N3 to fire. |
| M8, M9 | none | Record them as "not applied": M8 is not gated below n = 30, and M9 is delayed-only. |

**GO** only if A1-A4 and G0-G7 all pass. Then the operator adds
`TBOT_WEBULL_CHAIN=1` to `.env`, and, **while flat**, runs the armed test boot
followed by the safe restart (plan E7). The runbook's restart is
`launchctl kickstart -k gui/501/ai.wybe.tbot`. Do not re-run the measurement
tool once the bot is armed (N11).

### First 10-30 minutes after arming (P = post-arm; any fail means roll back per §5)

| # | Check | Pass | Source |
|---|---|---|---|
| P1 | The source is registered | A `webull_chain` row exists, critical, group `option_chain`, status healthy | `GET /api/health` |
| P2 | Webull wins on measured quality | The `chain_attempts` entry `webull_chain: ... quality N%` is ≥70% and chosen, and the `data` factor's `why` begins `using webull_chain`, on consecutive cycles. Webull losing to Cboe for 5 or more consecutive cycles is a fail. | `GET /api/blockers` |
| P3 | Every cycle's log line | `webull_chain: hot a/b ... age Ns (measured_stamps: measured X, declared Y), stock Zs`. Pass: basis `measured_stamps`, age ≤30 s, declared `0s`/`none`, stock ≤30 s, a/b ≥0.99. `declared_delay`, or a WARNING about a contradiction over 60 s, means the book is being treated as 900 s old (N6). | log (webull_chain.py:1113) |
| P4 | No refused books | No `webull_chain: hot coverage X% ... below the` lines, or rare ones | log (webull_chain.py:939) |
| P5 | Fresh book | `book_age_s` <30, `book_age_is_measured` true, `underlying_last_is_realtime` true | `GET /api/freshness` |
| P6 | Trading venue unchanged | `/api/webull` shows connected on the sandbox venue and `halted:false`; `/api/protection` shows `armed:false` | API |
| P7 | No breaker | No breaker-open or 429 lines for the Webull reader; `/api/health` webull_chain not DEGRADED | log / `/api/health` |
| P8 | Spurious corrections (N3) | `shifted_count` == 0 on nearly every cycle. Log every cycle where it is >0, with `book_spot` and `underlying_last`. | `GET /api/freshness` |
| P9 | Theta present (N1) | 0 `webull_chain` rows in `option_book` (read-only) with theta == 0 inside the delta band | the parquet store, read-only |
| P10 | Fair-value refusals (N4) | No abnormal rate of `offered above fair value` compared with the pre-arm session | `/api/blockers` / cycle errors |
| P11 | Held-quote gaps (N7) | No `no mark for ... in any recent snapshot` (app.py:4832) and no `is held and quoted by no recent snapshot` (engine.py:4629) | log |
| P12 | Cycle time (N14) | Cycles are not running over the loop budget. I did not check which exact field reports this (UNVERIFIED). | cycle log |
| P13 | Token file (N12) | `conf/token.txt` does not appear in the repo root | `ls` |

---

## 5. Rollback

**Automatic, first line.** A dead, stale (>1,200 s), rate-limited or thin (<0.90)
Webull book is dropped every cycle, and the router ranks Cboe instead
(chain_router.py:716-760, 774). Exits keep working on Cboe (N15). A cycle that
falls back is not a reason to roll back on its own.

**Manual, when P1-P13 fail repeatedly or the operator decides:**
1. The operator deletes **only** the `TBOT_WEBULL_CHAIN=1` line from `.env`. Keep the fixed line 43, the data credentials and `TBOT_WEBULL_QUOTES=1`: the overlay is independent and does not refresh bid/ask (quote_overlay.py:91). Do not touch the plist; A4 confirms the variable is not set there.
2. Restart, **flat if at all possible**: the same safe restart as arming (`launchctl kickstart -k gui/501/ai.wybe.tbot`, or `bluegreen_restart.py` per plan E7). If a position is open, restarting is still safe (the bot reconciles with the venue before any new decision), but because the router already falls back automatically, a held position is a reason to wait for flat rather than to rush.
3. Confirm: `/api/health` has **no** `webull_chain` row, and `/api/blockers` `chain_attempts` lists `cboe_delayed` as today. The runbook states that turning the flag off removes the source completely (`test_an_unarmed_host_built_a_router_that_differs_from_today`).

---

## 6. UNVERIFIED

- Everything that depends on the session itself. No in-session Webull row exists in this tree, and every live number above comes from a 3-cycle after-hours run:
  - what `quote_time` means during the session;
  - per-row age;
  - hot coverage;
  - the stock print age (the OPRA entitlement covers options; the equity entitlement is unknown);
  - the parity-versus-print gap, and so how often N3 fires;
  - whether Webull's `imp_vol` reproduces its own mid within about $0.20;
  - the production `delay_minutes` for today (the only evidence is `[0.0]` from a 2026-09-24 after-close probe).
- How Webull represents a no-bid contract (B3).
- Whether Webull ever omits theta (N1).
- Whether the paper venue fills a buy limit raised above the ask at the ask. The claim of price improvement (exits.py:1656, "16 of 22") concerns sells, and one refuter notes it was never checked against fill data.
- Whether Webull's rate limits (30 in sandbox, 60 in production) are still current. No re-fetch of Webull's terms was allowed.
- That TSLA follows the $0.01/$0.05 tick schedule. This was checked from memory only.
- Token-check state for the data app. The trade app shows `False` in its SDK log; the data app is inferred only from the absence of `conf/`.
- The location of `bluegreen_restart.py`. It is not inside this repo (searched to depth 6 under `~`), and plan E3 says it passed.
- Real in-bot cycle time with `rank_every_cycle=True`, and which field reports it.
- End-to-end behaviour of an armed live exit. No armed boot was run in session, and no order was placed.
- Whether the operator has read Webull's OpenAPI market-data terms, as design §10 requires.
- The offline examples in N3 and N4 (1.23 to 1.29; the band 0.671-1.126). The scratchpad scripts `rt_shift*.py` were not reproduced by the refuters. The mechanism was reproduced from the formulas.

---

## Addendum (orchestrator, after the synthesis): B3 answered by measurement

A read-only raw `get_option_snapshot` call on the production data key, via `workflows/scripts/b3_nobid_probe.py` (one
request, 14 contracts, no trade module loaded), was made after hours. Output:
`docs/audit/webull-nobid-probe-preopen-2026-09-25.json`.

- **A no-bid contract is sent with `bid` PRESENT as `"0.00"` and `bid_size` 0, never omitted.**
- 5 deep-OTM wings showed this: 0925 C470/C490/C510 and P270/P250.
- Every row carried the `bid` and `ask` keys.
- Design §7 M3's blocking condition ("an answered row can OMIT bid rather than send 0") is therefore **not met**, and
  B3 no longer blocks arming.
- The sample was taken after hours. An in-session re-run is scheduled for 09:40 ET to confirm the representation
  while the market is open.
- **For N1:** each row also carries `theta`, `delay_minutes`, `quote_time` and `last_trade_time`.

---

## Delta review: 528d0f5 -> ee914a5 (booted 07:00 ET)

Written 07:10 ET. Two lenses reviewed the diff: prices/health and orders/exits. The
orchestrator then checked every load-bearing claim against `git show ee914a5:<file>`,
`/api/*` and `logs/`. The refuter lists came back empty (`checked: []`), so no finding
below has a refuter's vote. A finding survives only if the orchestrator reproduced it.
`git status --short src scripts` is empty, so the working tree matches ee914a5.

**Verdict: UNCHANGED. Arm at ~10:02 if the gates pass.** Nothing in the diff changes the
verdict, a GO/NO-GO bar, or the substance of N1-N16. Two things did change. A2 is now
satisfied by this review, and the cited line numbers have moved (listed below). One watch
item is added (N17). **Separately, and not caused by the diff, A1 fails at the 07:00
boot** (see "Status" below).

### Check text that changes

- **A2 (new text):** "`git diff --stat 528d0f5 ee914a5 -- src scripts` is 28 files and
  +2123/-219, and this delta review covers it: PASS. If the arming test boot loads any
  SHA other than ee914a5, run `git diff --stat ee914a5 <that SHA> -- src scripts`. It
  must be empty, or it must be reviewed." Sheet line 12 ("Nothing changed in ... engine
  or broker") is stale. The diff includes broker/webull.py +621, engine.py +24,
  risk/rules.py +24, data/chain_router.py +20, compute/confidence.py +30,
  ops/health.py +49 and web/api.py +229.
- **P2 (added sentence):** "Read the >=70% bar from the router's `chain_attempts`
  `quality N%`. Do not read it from the `data` factor's `value`. Do not change the
  delta/DTE band config on arming day (N17)."
- **Citations only, logic unchanged.** Each old line was confirmed to hold the same
  statement at the new line:
  - chain_router.py: 716-760 -> 732-776; 722 -> 738; 443 -> 459; 774 -> 790. These are
    cited in §5, N8, N14 and N15.
  - app.py: 5143 -> 5155 (A1 `measured quotes armed`); 2422 -> 2483 (N8
    `expected_gap_s=900.0`); 5083-5098 -> ~5160-5197 (builder); 5148 -> 5231
    (`rank_every_cycle`); `no mark for ... in any recent snapshot` is now 4844 (P11).
  - engine.py: +24 after line 1000. 4629 -> 4653 (P11); 2932 -> 2956 (protective gate).

### Surviving findings (orchestrator-verified; none is MONEY)

| # | Finding | Severity | Evidence |
|---|---|---|---|
| N17 (new watch) | The dashboard now scores data quality on the operator's configured band. `/api/blockers`, `/api/confidence` and the desk panel call `assess_data(snap, band=TradeableBand.from_config(config))`. The router still scores `DEFAULT_BAND`, because `build()` never passes `tradeable_band=` and the strict xfail `test_the_live_chain_router_is_never_given_a_tradeable_band` still xfails. The two bands are identical today, so today there is no divergence. If the band config is changed, the data factor shown in P2 and the router's source-selection quality can disagree. | OPERATIONAL (watch) | web/api.py@ee914a5:5607, 5652; chain_router.py@ee914a5:397 field, 782 call. `TradeableBand.from_config(load_config(env)) == DEFAULT_BAND` -> True (dte 1-45, \|delta\| 0.08-0.65). `.env` has no delta/DTE/band key. |
| D1 | R10 (DEF-2) can only refuse the same entries or fewer. The new baseline is the median of 3 of the IVs behind the candidate, and that is never below the 2nd-smallest of all of them. | INFO | risk/rules.py@ee914a5:640-676. The lens's brute force found 0 counter-examples in 145,291 curves (not re-run here). The argument was re-derived here. |
| D2 | EXV-1 metering only counts calls on submit, cancel and poll. The only calls that can refuse are the ratchet replace and the protective read-back, and both sit behind `protective_orders_enabled` (off; `/api/protection` `armed:false`). The 417 handling is protective-only. The true-leg switch key is absent from config, so it reads False. The registry's `load_config` refusal ignores `TBOT_WEBULL_CHAIN`, so the §5 rollback step 1 is unaffected. | INFO | broker/webull.py:724-741, 2759, 3468, 3484, 1705-1707; config.py:1386 |
| D3 | The capability ladder (ops/health.py:828-875) now confirms an upgrade during a flap. It applies the most conservative rung seen during the streak. Before, a flap kept it pinned. It does not touch the `webull_chain` registration, `expected_gap_s` or the DEGRADED/DEAD thresholds (N8 lines 384-406 are unchanged). | INFO | `git diff 528d0f5 ee914a5 -- src/tbot/ops/health.py` |
| D4 | DEF-1's calendar alarms only append to `result.errors`, and both calendars read covered today. exits.py, repricer.py, freshmark.py, webull_chain.py, webull_quotes.py and chain.py are unchanged, so N1, N3, N4, N6, N7, N9-N11 and N15 hold as written. | INFO | engine.py@ee914a5:1000-1025; `git diff --stat` |

**Refuted and dropped:** the prices lens's claim that `ops/health.py` and `web/api.py`
"do not appear" in the diff is false. They do appear, at +49 and +229. Both were read
here (D3, N17), and neither changes a check. The M9 citation (web/api.py:5534, 5569) has
moved: `/api/blockers` now starts at web/api.py:5589.

### Status at 07:08 ET (not caused by the diff, and it blocks)

- **A1 FAILS at the 07:00 boot.** `.env:43` still reads
  `WEBULL_DATA_ENDPOINT=api.webull.com      # only if y`, and `.env` was last modified
  2026-09-24 17:51. `logs/tbot.err.log` has
  `2026-09-25 07:00:14 ET ERROR WEBULL_DATA_ENDPOINT is not a hostname`, and there is no
  `measured quotes armed` line today. B1 still holds. The operator must fix line 43
  before the arming test boot. A1 must then be re-read on that boot: no new ERROR, and
  `measured quotes armed` (app.py:5155) present. Without this fix, `TBOT_WEBULL_CHAIN=1`
  arms nothing.

### UNVERIFIED

- None of these findings was voted on by a refuter. The refuter output was empty.
- The live R10 refusal rate before and after DEF-2. The logs have no `priced behind it`
  lines.
- The ladder change under an armed, flapping `webull_chain`. No armed boot has run.
- Whether `_venue_itemised_fee` double-counts an order-level fee on a partially filled
  row that is read twice. This is not an arming question.
- The boot SHA is taken from the task statement and a clean working tree. No log line
  records the SHA.

## In-session measurement result (09:30:29-09:59:44 ET, 30 cycles, read-only)

Source: `docs/audit/webull-chain-measure-inses-2026-09-25.json`, scored against the
gate table in section 4 exactly as written.

| Gate | Measured | Bar | Verdict |
|---|---|---|---|
| G0 sample floor | 26 of 30 cycles produced a snapshot; **4 refused** | 0 refused | **FAIL** |
| G1 hot-row age | p50 0.0 s, p90 0.81 s, p99 1.56 s (n 11,173) | p90 ≤30 s | PASS |
| G2 stale rows | p99 1.56 s; quote_time = last_trade share 0.027 | p99 ≤1,200 s | PASS |
| G3 coverage | hot 1.0, warm 1.0 (median) | ≥0.99 | PASS |
| G3b no-bid shape | bid sent as `"0.00"`, never omitted (addendum above) | field present | PASS |
| G4 load | seconds per cycle p90 4.26, about 25 requests, 0 breaker-open cycles | p90 ≤6 s, 0 breaker | PASS |
| G5 stock print | age p90 0.595 s passes; "Pyth gap" median **$0.80** (n 26) | ≤$0.05, n ≥30 | **NOT CHECKED** (see below) |
| G6 listing | 5,142 contracts, near expiry present | present | PASS |
| G7 parity | median $0.044 | ≤$0.10 | PASS |

**The literal rule gives NO-GO**, because G0 fails and G5 is not checked.

**G0: why 4 cycles refused is not known.** The chain builder writes its refusal
reason only as a log warning, and the script's JSON has no field for it. This
run kept only the tail of the script's output, so the cycle numbers and reasons
are lost. The builder has five ways to refuse a cycle:
- hot coverage below the floor;
- an empty hot band;
- no quote stamp and no declared delay;
- parity refused with no stock print;
- parity refused with a hot book or print older than the pairing limit.

Whether the refusals fell in the first cycles, as a warm-up, or at random
points through the session was **not measured**.

**G5: the instrument compared Webull against the wrong reference.**
`scripts/measure_webull_chain.py::_pyth_underlying` reads `/api/market`'s
`realtime_spot`, which is `RotatingSpot.consensus()`: the **median of Pyth
and stockanalysis**. With two sources, that median is their midpoint. At
10:02 ET the dashboard served `realtime_sources ['pyth','stockanalysis']`,
`realtime_disagreement` **$0.66**, and `realtime_age_s` 9.8 s. So most of the
$0.80 can come from the two reference sources disagreeing with each other, not
from Webull. Webull's print against Pyth alone, at the same instant, is
**unmeasured**. A same-instant probe was attempted at 10:0x ET and was refused
by the session's permission guard, because it passed the Webull settings on the
command line. It was not retried.

**Two instrument defects, filed for the post-decision batch (plan step 52):**
- **MT-1:** M5 reads a two-source median and calls it Pyth.
- **MT-2:** a refused cycle leaves no reason in the report.

Each gets a regression test named after the mistake.

**A side question, being measured now:** does stockanalysis's regular-session
price lag Pyth? `_note_stockanalysis_spot` stamps it with the fetch time, not
the price's own time. A read-only sampler is taking 30 per-cycle readings of
`realtime_disagreement` into `docs/audit/spot-two-source-disagreement-2026-09-25.json`.

**What arming would mean on this evidence.** The router already chooses the
source per cycle by measured quality, and falls back to Cboe on any cycle
where the Webull chain refuses. A refused cycle therefore costs one cycle on
the delayed book. It does not cost a broken cycle. That is a statement about
the design; it is not a measurement of the armed bot. Arming is the operator's
decision, and it needs the operator's own `.env` edit. The arm-on-save watcher
and the P1-P13 post-arm checks in section 4 stay ready.

### Side question answered: the bot's two spot sources disagree routinely (10:05-10:34 ET, n = 30)

`docs/audit/spot-two-source-disagreement-2026-09-25.json`: `/api/market`
`realtime_disagreement` between Pyth and stockanalysis, sampled once per bot cycle.

| median | p75 | p90 | max | share > $0.05 | share > $0.25 |
|---|---|---|---|---|---|
| $0.125 | $0.32 | $0.665 | $1.05 | 73% | 37% |

- The freshest source's age: median 12.2 s, maximum 45.6 s.
- The M5 reference was a midpoint of these two sources. It was therefore unfit for a $0.05 bar on almost three cycles in four, independently of Webull. That confirms MT-1.
- The sample does **not** say which source is wrong. It measures only the spread between them. Pyth against Webull at the same instant is still unmeasured.
- For `freshmark`, which refuses to correct above `MAX_SPOT_DISAGREEMENT` = $0.75 (`compute/freshmark.py:233`): p90 sits just under that bar, and the maximum ($1.05) is above it.

## Sunday 2026-09-27: .env fixed, test boot, and the accuracy check at Friday's close

**`.env`.** At 18:08:38 ET line 43 reads `WEBULL_DATA_ENDPOINT=api.webull.com`, which the bot's own `endpoint_problem` accepts. Line 44 reads `TBOT_WEBULL_CHAIN=1`.

**Test boot (bluegreen_restart.py --check-only, 18:09-18:10 ET, HEAD ee914a5): PASSED.**
- It booted and ran 2 cycles.
- The venue was armed for orders only against sandbox.
- The ledger replayed 62 fills: cash $930.79, 0 open.
- All 12 of 12 endpoints returned 200.
- The Webull data key answered: the overlay asked 20 quotes and got 20, stamped at Friday's close.
- **The chain's first cycle refused**: "rolling 60s rate limit spent; 8 of 32 batches left unasked", with hot coverage 77% (480 of 624) against the 90% floor.
- The cause is `SNAPSHOT_REQUESTS_PER_60S = 24` (webull_chain.py:192). That figure is sized under the *sandbox* cap of 30. The data key is *production*, whose documented cap is 60. The module expects a caller to pass the production figure once the entitlement is confirmed (:201), and none does yet.
- A cold start picks its band from estimated deltas, which makes it wide. Later cycles use vendor deltas, which narrows it, and the module's own notes measure about 21 hot batches in steady state. So the refusals are expected to be start-up cycles only. That is an inference; the MT-2 fix will record it.

**The live restart has not happened.** `bluegreen_restart.py` was refused by the session's permission guard ("Production Deploy") and was not retried. The daily 07:00 ET kickstart (`ai.wybe.tbot.morning-restart`) reloads `.env` onto HEAD, so the chain arms at **Monday 07:00 ET** unless the operator runs the script sooner.

**Accuracy against Cboe at Friday's close** (`docs/audit/webull-vs-cboe-friday-close-2026-09-27.json`, taken 18:14 ET Sunday):
- **Asked:** 83 contracts, all with |delta| 0.06-0.70 and a non-zero bid, across the next 3 expiries.
- **Webull answered:** 83 of 83.
- **Agreement with Cboe:** bid, ask and last each **identical** on every contract. The absolute difference had a median, p90 and maximum of $0.00.
- **Webull stamps:** `quote_time` 15:59:59-16:00:02 ET Friday, and `delay_minutes` 0 on every row.
- **Limit of this check:** it shows the two sources hold the same OPRA close. It says nothing about in-session freshness, which Friday's run measured at p90 0.81 s.

**Stock print:**
- Webull $372.11, stamped 2026-09-25 20:00 ET, which is after-hours inclusive.
- Cboe $372.59, the 16:00 close.
- The gap is a difference of session, not an error.
