# PID — TSLA options bot, end to end

_Rewritten Thu 2026-09-24 ~20:05 ET. This is read-only research, and this file is the only one changed. Branch `base_tsla`, HEAD **`69d6407`** (W6-12 merged 19:51 ET). The live bot is PID 94066, started 16:08 ET on commit `edd98cd`. Every claim cites a file:line, ledger query, log line, API read, commit or source document. Anything not checked is marked **UNVERIFIED**. Nothing here is a profit claim. At n<30 the answer is INSUFFICIENT and is never rounded up to a finding (CLAUDE.md §5)._

**The operator's words, which bind this plan:** "don't miss anything; strict validations; no gaps; main aim is to make money and it has to work."
Read with CLAUDE.md §8, that means **maximum expectancy under strict risk caps, measured out of sample**. "Makes money" is declared only after **≥ 30 trades** on the released code have been measured (§8A gate 10 and the post-session gate).

**Reading order.** §1 goal · §2 last week · §3 done · §4 now · **§4A waiting on live data (now unblocked)** · §4B open items not blocked on data · §4C side findings · §5 gaps · §6 REMOVE/ENHANCE · §7 architecture · §8 execution plan · **§8A STRICT RELEASE GATE** · **§8B Exits v2** · **§8C controlled replay harness** · §9 risks · §10 operator.

**Source keys used in the tables.**
- LDB = `LIVE-DATA-BACKLOG.md`
- CAT = `LIVE-DATA-BACKLOG-catalogue.md`
- DOC = `LIVE-DATA-BACKLOG-docs-cluster.md`
- BAR = `BEFORE-AFTER-REPLAY.md`, and BAR-R is its Independent review
- UI = `UI-LINE-BY-LINE.md`
- ENV = `ENV-AND-DATA-SOURCES.md`
- DWB = `DESIGN-webull-primary-chain.md`
- WDC = `webull-data-capabilities.md`
- WAT = `webull-api-terms.md`
- DX2 = `DESIGN-exits-v2.md`
- TS = `tracker_state.json` `new_to_verify`
- TR#n = TRACKER.md plan step n

---

## 1. Goal and definition of done

**Goal.** The product works like last Friday's, plus what real-time Webull data adds. Every verified gap is closed end to end, what is no longer needed is removed, and every release is refused unless a script proves it safe.

| # | criterion | how it is measured | today |
|---|---|---|---|
| D1 | Paper trading **at the Webull sandbox only**. The simulator never stands in. | `fill.venue`=`webull` for every row since the restart. The sandbox-host-only invariant (DWB §11.1) and gate 11. | ✅ running process: 0 non-Webull fills since 16:08 (TR invariants). ❌ **A restart on HEAD cannot arm Webull** (P1). |
| D2 | Option prices come from **real-time Webull**, with Cboe as a measured standby. | `/api/blockers` shows `webull_chain` chosen. Gate 5: <1% stale in-session cycles. | ❌ `webull_chain` has 0 importers in `app.py` (grep, 69d6407). The production entitlement shows `delay_minutes` 0.0 (WDC 23:22 UTC). **In-session age is UNVERIFIED** (the probe ran after the close). |
| D3 | One frozen feed cannot stop trading. | Group ladder (P4). Drill: Cboe dead + Webull healthy keeps the level ≥ L3. | ❌ 9/23 lost a whole session and 9/24 lost 4h13m. |
| D4 | Every verified gap is closed, or deferred with a reason. | `RECONCILIATION.md` has 0 unmapped. 550 vs 567 is settled (gate 1). | 🔄 |
| D5 | The dashboard is truthful. | UI re-audit has 0 open findings. Per-field reader test. Gate 8. | 🔄 6 verified gaps, 0 WRONG_DATA (UI). |
| D6 | The armed venue **and the git SHA** are on the ledger every cycle. | `heartbeat`/`capability_event` rows > 0, carrying venue and SHA. Gate 7. | ❌ 0 rows. The SHA is never logged (BAR §1). |
| D7 | No regression against old code, **by controlled replay**. | §8C harness, gate 10. | ❌ No controlled replay exists (BAR, BAR-R). The only tool is exits-only and optimistic. |
| D8 | Merge gates green. | ruff, full suite, live-ledger replay to the cent. | ✅ W6-12: 5,872 tests, 0 failures, cash $934.51 (TRACKER log 19:51 ET). |
| D9 | **Every restart passes the 11-gate STRICT RELEASE GATE** (§8A). Any FAIL or NOT_CHECKED refuses the restart. | `scripts/release_gate.py` exit code, with its evidence file. | ❌ The script does not exist (`ls scripts/release_gate.py`: no such file). TR#32 is scheduled. |
| D10 | **Exits are protected.** Every held lot has one confirmed resting stop, or explicitly declared in-process cover with a bounded deadlock. | `/api/protection` verdict (DX2 §4.3). Gate 9. | ❌ The verdict field does not exist yet. Protective orders are off (`config.py:460`). |
| D11 | Money is judged only on **≥ 30 measured trades** of released code. | Post-session gate, round trips since the release SHA. | INSUFFICIENT. Audit-era code has 2 trips (BAR-R). |

---

## 2. Last week in one page (Fri 9/18 – Thu 9/24), corrected by BAR-R

Realised net by ET entry date, recorded tier, from `load_round_trips` (BAR-R #3):

| ET entry date | code that was actually running (BAR-R #1, #5) | trips | realised net | notes |
|---|---|---|---|---|
| **Fri 9/18** | `1ff0438` 06:00:16–10:40:25 ET, then hot-swapped every 10–40 min (`de2377a` 10:40, `94ffa83` 11:49, `5615a0d` 12:11 …) | 8 | **+$281.35** | Four winners carry the window (+$74.92, +$88.92, +$76.92, +$108.92). 6 of the 8 entries (09:54–10:24) came from `1ff0438`, about +$287. Some exits (10:49–10:57) ran after the swap. Whether those were resting orders from `1ff0438` is **UNVERIFIED**. |
| **Mon 9/21** | `e7c80ca` (boot 06:00:16), then `252d4c5` (11:39:09). This is **106 commits past `1ff0438`**, **not OLD**. | 6 | **−$82.72** | All 6 were held overnight and closed Tue on the theta rule. 592 `EXIT NOT SENT/FILLING` warnings came from the 9/21 deadlock (DX2 F6: 244/198/129 blocked cycles, −$53). 19:17 restart without Webull, so the simulator stood in (`tbot.err.log:441735`). |
| **Tue 9/22** | `fddf0f6`, `ed50297` (13:27) and `f66ed1b` (14:49). This is pre-audit code: the first `Merge fix` landed 9/23 02:34 ET. | 4 | **−$63.48** | 3 phantom simulator exit fills at 09:32:41. Webull re-armed at 09:47:56. (The earlier PID's "about −$146 on the day" is Mon+Tue by exit day: −82.72 − 63.48 = −146.20.) |
| Wed 9/23 | audit-era code | 0 | — | `cboe_delayed` was frozen for about 27 h. **618** rejections by ET date (BAR-R #6; BAR's 933 does not reproduce): `LEVEL_SHUT` 311, `NO_CANDIDATE` 292. **No option-book partition exists.** An L4 run on the stale chain at the open is claimed (TR#22/25) and is **UNVERIFIED**. |
| **Thu 9/24** | audit-era code (`edd98cd` from 16:08) | 2 | **−$23.24** | Idle until Cboe recovered at 13:43 ET, so 4h13m were lost. The option book was recorded **only from 13:41:26 ET** (BAR-R). Close $934.51, flat. `fill` and `/api/pnl` agree to the cent. |

Twenty trips net **+$111.91** (sum of the rows). The bot's full Webull record is **−$0.41 over 24 trips**, and the 2 trips outside the book booked −$104.16 (BAR-R #8). **Far below the floor of 30. Not a finding about any version.**

**What we missed, now including BAR-R:**
1. No record of the armed broker: `heartbeat`/`capability_event` have 0 rows.
2. Single point of failure on the option chain, which cost 1 session plus 4h13m.
3. The exit deadlock happened twice (592/20/1 warnings). It is mitigated by protective orders being off. The root cause parser is fixed (DX2 F6: `base.py:748-860`), but that is **not live-proven**.
4. The per-order cap let one position compound. Fixed in `3148018`.
5. Health read "healthy" on a 3.4 h-old book.
6. Monitoring watches were cut off by buffering (**UNVERIFIED**).
7. **OLD was hot-swapped under the running process Fri–Mon.** It is an editable install of this checkout, and the source moved under launchd about 17 times on Friday.
8. **The bot never logs its git SHA.** Code identity had to be rebuilt from reflog-to-boot-line timing (BAR §1, BAR-R #1).
9. **Mon–Tue venue/book divergence.** `webull: 1 order(s) from this session were never settled and are not in the book: d38037d2…` repeated every cycle from Mon 14:17:40 to Tue 13:26:41 ET. That is 103 of 115 Mon and 142 of 151 Tue ERROR lines (BAR-R #4). **Not checked against the venue.**
10. **Recording gaps.** No book for 9/23, and 9/24 has none before 13:41 ET (BAR §2).
11. **The only replay tool is exits-only and optimistic.** It fills at the bid with no size cap and carries a 900 s information advantage (median $6, p90 $22, max $82 a contract, n=1,644). It ends in its own `NO FINDING: mixed_sources` (BAR-R #2).

---

## 3. Done since Monday

| measure | value | source |
|---|---|---|
| First-parent commits since 9/21 | about 152. `Merge fix` commits reached 137 by `20b69fe`. W6-12 is `69d6407`. | `git log`, MERGE-LEDGER |
| Diff `1ff0438 → 20b69fe` | 497 files, +122,317/−2,508. src is **+36,135** on a 57,874-line OLD src, with only 2,212 deleted. Tests +70,473, docs +11,408. Test files 104 → 395 (BAR-R #9). **Not a "full rewrite".** | BAR-R |
| Verified findings | **550**: MONEY 18 · OPERATIONAL 208 · COSMETIC 324. 104 killed, 94 dropped. | TRACKER funnel 19:58 |
| MONEY | **18/18 LIVE** (CRITM-1 `af45f07`, PRIORM-1 `dee1d60`) | TR#2 |
| Fix status | LIVE 359 · MERGED 86 · deferred 85 · VERIFIED SAFE 15 · planned 5 · in review 5 · no fix 12 = **567** against a funnel of **550** (P16) | TRACKER 19:58 |
| Merged, not live | **23** (`git log --first-parent edd98cd..base_tsla`) | git, 20:0x ET |
| Suite | 5,872 tests, 0 failures, ruff clean, replay cash $934.51 | TRACKER log 19:51 |
| Designs written | DWB (Webull primary chain) · **DX2 (Exits v2, written)** · DESIGN-controlled-replay **not written** (TR#33 running) | `ls docs/audit` |

---

## 4. Current state (~20:05 ET Thu)

- **Process.** PID 94066, `edd98cd`, `live=true`, `L0` after hours, profile paper, `dry_run=false`.
  - The plist carries `TBOT_ALLOW_WEBULL=1` and `TBOT_DRY_RUN=false` (ENV correction, ~19:10 ET). **ENV §1a and §(a) are wrong** where they say the plist is empty and `dry_run=True`.
  - The plist has a `KeepAlive` key. Its contents were not read, so a crash restart is plausible, and that restart would run **HEAD**, not `edd98cd` (R10).
- **Book.** Flat, cash **$934.51**. 53 fills: 48 Webull and 5 simulator (9/22 window).
- **Chain.** `cboe_delayed` is the only source asked. Nasdaq and Yahoo are "not asked" (ToS/robots).
- **Webull data.**
  - The overlay is **OFF**: `.env:43` `WEBULL_DATA_ENDPOINT=api.webull.com      # only if y` fails `endpoint_problem()` (`webull_quotes.py:245`), so `from_env()` returns None.
  - The production key **is entitled**. At 23:22 UTC, option snapshot 10/10 rows, `delay_minutes` [0.0], sizes on 10/10, ≤20 symbols per request (50 → 417). Stock snapshot, depth, tick and multi-symbol 1-min bars all returned 200. Option 1-min bars and tick returned 200. The single-symbol stock-bar path returns 404 (WDC).
  - The measured quote age was 12,177 s, **because the market was closed**. **In-session real-time age is UNVERIFIED** until Fri 09:35 ET (TR#26).
- **Trading credentials.** `.env` holds only `*_PAPER` names (mtime 18:51 ET). `src/tbot` has **0 `_PAPER` readers** (grep at 69d6407), and `broker/webull.py:706-718` reads unsuffixed names. **A restart on HEAD cannot arm Webull** (P1). The boot guard should then halt rather than simulate (TR invariant "boot guard armed"). That is **UNVERIFIED on the current `.env`**.
- **WB-4** (`f52cf8a`) is **not** an ancestor of HEAD (`git merge-base --is-ancestor`, checked 20:0x ET). It lives only on worktree branches.
- **Running:** TR#9 (W4-7 r2), #14, #15, #16, #23 (REST pass 2, 113 findings, 0 MONEY), #26 (WB-4), #33 (controlled-replay design). **Scheduled:** #28, #30, #31, #32, #34.

---

## 4A. Waiting on live data — now unblocked (every item, deduped, all sources kept)

Code state is as the source verified it. **Status**: 🟢 unblocked, needs only wiring or measurement · 🟡 partly · 🔴 not unblocked by Webull · ⚫ never (structural).

| # | item | sources | code state | status | still needs | order |
|---|---|---|---|---|---|---|
| L1 | **Webull as primary option chain** (`WebullChainBuilder`, hot/warm bands) | LDB §1 · CAT A1 · DOC PRD-databento Red#1/#2/T11, PRD-state #5/#6, PRD-today #1, PRD-weekend #1, REQUIREMENTS E3/E4, REPORT-data #3, PRD-webull non-data (a) "chain, no" (superseded by tiered builder), PLAN-shock §4.3#1 · DWB §6-§7 | built (WB-1 `538f8bd`, WB-2 `d9644fc`, WB-3 `9e8b65c`); **0 importers**; WB-4 unmerged | 🟡 delay label 0 measured; in-session age UNVERIFIED | `.env:43`; M1–M9 on ≥30 in-session cycles (`scripts/measure_webull_chain.py`, read-only, outside the bot); rebase+merge WB-4; gated restart; arm `TBOT_WEBULL_CHAIN` only after §7 passes | 1 |
| L2 | **Quote overlay** (sizes, greeks, IV, OI, `quote_time`) → **R9 measured age** | LDB §2 · CAT A9 · DOC PRD-today B1/B2, PRD-webull #8, PRD-weekend B1, REPORT-data #1/#5, ANSWER #4, REQUIREMENTS E4 | wired (`app.py:4913-4990`, `:5078`; `chain.py:725-860`; `rules.py:530-579`); **dark on `.env:43`** | 🟢 | `.env:43` + gated restart. **Expected behaviour change:** R9 has fired on **0 of 5,025** historical rejections. It will start refusing stale candidates, so watch its rate. The overlay covers only about 20 scored contracts. | 1 (free) |
| L3 | **Adaptive resting stop and trailing stop** (ratchet up only, amend by `replace_order`) | LDB §3 · CAT B6 · DOC SPEC-adaptive steps 3 + trailing, REQUIREMENTS D3, PRD-databento (D) · BACKLOG §0/T1–T3 (`fddf0f6`, `4966962`) · zephyr B4–B6/C1 | **exists, switched off**: `protective_orders_enabled=False` (`config.py:460`); ratchet `0.5·max(entry, mark)` (`engine.py:3020,3053-3060`) trails the **delayed** mark; `reprice_protection` refuses to widen (`webull.py:2120-2208`); **no `quote_time` vs wall-clock check** (`grep quote_time engine.py` = 0) | 🟡 | **Exits v2** (§8B): freeze on quotes older than 30 s, the acceptance run, vol-scaled trail at breakeven | 5 |
| L4 | Two legs + cancel-on-fill | SPEC step 4 · CAT B4 · LDB §3 | not built; Webull rejects OCO (DX2 F5) | 🔴 by venue design | Replaced by the DX2 **one resting sell per lot** rule; two-leg stays deferred | — |
| L5 | Ratcheting take-profit (B5); resting TP limit (B2) | CAT B5, B2 · DX2 D3 | not built; code calls a late TP "self-correcting" (CAT) | 🟡 not data-gated | DX2 keeps TARGET +50%. Replay arm "V1 without TARGET"; decide at ≥30 trailing lifecycles | after 5 |
| L6 | **Webull 1-min bars** (stock + option); a second bar source; VWAP | LDB §4 · CAT J6 VWAP · DOC REQUIREMENTS E4 (still says BLOCKED, never was), REPORT-data #2, PRD-webull #4 · DWB D4 · STATUS-BOARD SB-W4 · ENV:130 · VALIDATION "Hole 2" | **not built**; money paths read only StockAnalysis 5-min (`app.py:3161`) | 🟢 data proven (WDC: multi-symbol path OK, single-symbol 404) | DX2 **G-E** `stock_bars` (after WB-4); register as the second bar source for opening_drive/signal_desk; VWAP later | 5 |
| L7 | MQTT streaming | LDB §5 · DOC PRD-databento #10, REPORT-data #4 · SB-W6 | **not built** (0 `mqtt` hits) | 🟡 | Scope only after L1–L3 are measured live. Subscribe limit 60/60 s in production (WAT §1) | LATER |
| L8 | **Second independent spot source** | LDB §8 · CAT A2 · zephyr A2 | **CONTRADICTION.** LDB: Webull is excluded from `RotatingSpot` (DWB §3, "a source vouching for itself"); Finnhub status UNVERIFIED. CAT: "append Webull stock ticks to RotatingSpot" (`app.py:4344-4351`, Pyth only). ENV lists Pyth + StockAnalysis. | 🟡 | Settle by code read (S10). Decision stands per DWB §3/§11.3: Webull is the book's underlying and Pyth is the independent veto | S10 |
| L9 | freshmark delayed-quote correction | CAT A7 · DOC ANSWER #1 (entry side now built, `marketview.py:30-80`), ANSWER #2 (`MAX_MOVE=4.00` turns it off above a $4 move, `freshmark.py:305,407`) | exists, `underlying_realtime=False` (`chain.py:1258`) | 🟢 becomes unnecessary | **REMOVE after 2 clean Webull sessions** (§6) | 6 |
| L10 | `sources_agreeing` / data_factor / `cross_source_error` | CAT A10 · DOC PRD-weekend B2 | computed (`chain_router.py:314-320`), stuck at 1 / 0.85 | 🟢 | WB-4 + DWB §9 D2 (rank both every cycle) | 3 |
| L11 | Flow side classification | CAT I7 · DOC PRD §6.5 | proxy only (`compute/flow.py:23-25`); 0 `aggressor`/`trade_side` hits | 🟡 | Logic not written; data is snapshot-polled, not ticks | LATER |
| L12 | Repricer staleness band | DOC PRD-decision-loop §3.3 | built, parametric in age (`repricer.py:372-522`) | 🟢 | Nothing. It narrows by itself once L1 feeds real ages | 3 |
| L13 | Book-level `age_is_measured` | DOC PRD-databento T11/Red#2 | overlay stamps are never the whole book (`chain.py:764-781`) | 🟢 | L1 stamps every row | 3 |
| L14 | Shock detector sizes and the 15-min chain | DOC PRD-shock edge cases 1/7, PLAN-shock §4.3#1/#7 | Phase A record-only; `read_shock` ignores sizes | 🔴 feature refused on evidence (42.5–47.2% vs 53% needed) | Nothing. Stays not built | never |
| L15 | Gamma scalping / delta-neutral / dispersion | LDB §6 · CAT J6 | not built | 🔴 needs multi-leg (I2, shelved) | — | LATER |
| L16 | **Delayed-fallback defect in merged WB-2** | LDB §1 · `fix-WB-2-verify.md:201-214` | `WARM_MAX_AGE_S=900`, `DELTA_CACHE_MAX_AGE_S=600` pruned **100% of warm rows** on 901–915 s data (GEX −43%, 11/350 trade-band contracts dropped) | 🟢 latent | A regression test for the delayed path **before WB-5** (Cboe standby exercises it) | 4 |
| L17 | Placeholder-key boot detection (CAP-7 / FM#16 / CAT G2) and "which data host" | DOC SPEC-supervision CAP-7 + open question, failure-modes #15/#16 | endpoint `#` caught; key **shape not** checked (`webull_quotes.py:712-725`) | 🟢 | Add a key-shape check. The host question is decided by DWB §11.2: `api.webull.com` for data keys. `data-api.webull.com:1883` is the MQTT host (WAT §4) | 7 |
| L18 | Paper-fill validation ("does a limit fill near the estimate?") | DOC SETUP:260 | venue connected; `preview_order` probed 9/21 | 🟡 | DX2 acceptance run + §8C harness fill-model check. Paper fills are Webull's own simulation (DX2 M-P) | 5 |
| L19 | Webull **production trading** keys | CAT last row · DWB §11.1 | withheld by policy | 🔴 by policy | Only after a protective order is placed **and read back live**. The paper-only invariant (gate 11) forbids it in this plan | never here |
| L20 | M8: GEX from the Webull book vs full Cboe | LDB Part 2 · DWB §7 | n=1 | 🟡 | ≥30 before gating on it | S11 |
| L21 | **Sandbox inherits real time** | WAT §3 ("sandbox … upgraded to real-time") | — | UNVERIFIED | Re-probe with sandbox keys in session. The 22:49 UTC sandbox probe showed delay 15, before the entitlement activated at 23:22 | S5a |
| L22 | Not unblocked by Webull: Databento live OPRA/CRAM/DBN ($199/mo); Menu A–H purchases; 5-year 5-min bars (Alpaca) and the event study; shock Phase B/C; real intraday quotes for the exit backtest (PRD-today A1–A3); retiring the "modelled" tier; Tradier/IBKR/marketdata.app (superseded); FRED/Reddit (removed) | LDB §7 · DOC PRD-databento #1–3,#14–21, PRD-feature #1/#2, SETUP #1, AUDIT-09-09, AUDIT-09-18, PRD #1/#3/#6/#7, strategy-arena, PRD-state #1–4 | not built / historical only (`databento.py:1-18`, "never wired into a cycle") | 🔴 | Nothing in this plan. Webull is forward-only | — |
| L23 | **Structural, never fixable:** OI is T-1 by OCC clearing, so GEX is T-1. R8 limit-only stays (the venue also rejects market orders on options) | LDB Part 2 · CAT · DOC Red#5/#6, PRD-state #7/#8, PRD R8 | `gex.py:185-203`; `oi_asof` labelled; `rules.py:522-524` | ⚫ | — | — |
| L24 | Built already, listed so it is not redone: vega (`bs_vega`, T7/T12), greek coverage (T6 was a scoring bug), unknown gamma is not $0 (T8), R3 honours `open_interest_known`, news persistence C1 (`storage/news_store.py`) | DOC | built | ✅ | Confirm in S10 re-audit | — |

**Order across §4A:**
1. `.env:43` (L2).
2. Fri read-only M1–M9 (L1, L21).
3. WB-4 (L1, L10, L12, L13).
4. L16 test, then WB-5.
5. Exits v2 (L3, L6 via G-E, L5 arm, L18).
6. Remove L9 after 2 clean sessions.
7. L17.
8. LATER: L7, L11, L15.

---

## 4B. Open items NOT blocked on data (every item, with source)

| # | item | source | state | disposition |
|---|---|---|---|---|
| N1 | Position cap: raise 25% or enforce it | LDB Part 2; RESUME-HERE; MISSING-INPUTS §1 | operator policy | deferred; cap stays |
| N2 | Prod cutover (profile flip, loss control 0.30) | LDB; DEVLOG | not done | **out of scope**: paper only (gate 11) |
| N3 | `quantity=1` (`decision.py:722`); conviction sizing rejected; Kelly (C4) blocked on the 30-obs floor; T3 partial exits need qty>1 | LDB; CAT C1/C2/C4; DOC PRD-webull (c), REPORT (a) | by design | stays 1 until ≥30 outcomes |
| N4 | Multi-leg/spreads (I2), multi-symbol (I1), news-driven entries (I4), sentiment (I6) | LDB; CAT | shelved | deferred |
| N5 | BLOCK-D learning items: 3 pre-ledger trades need a broker statement; shadow-scoring lag; no evidence-gate base rate; `reflection` empty pending decision | LDB; `BLOCK-D-WHAT-IS-MISSING.md` §1–§7 | open | S10 (with P15) |
| N6 | Standing-sell order-status alias list misses an observed Webull shape | LDB; BACKLOG §2 | parser bug | **Exits v2 G-B** (money path) |
| N7 | `capability_event` has no writer (`schema.sql:452`) | LDB; MISSING-block-c §1 | not built | S5 (P5) |
| N8 | ToS: Nasdaq off, Yahoo chain hard-off (remove), `nasdaq_halts` ToS unread, Tradier agreement unread (moot), **Webull OpenAPI agreement text unread**, Non-Professional status for a bot unresolved, OPRA Non-display price unknown, FAQ "300/60 s" vs table 60/60 s per endpoint | LDB; DOC BLOCK-A; WAT §1-§3; DWB F9/D6 | open | P37; operator reads the portal agreement (§10) |
| N9 | Sample floors: readiness 16/30 trades and 7/15 days; exit edge n=11; opening-reprice n=145 over 9 snapshots/2 days (about 7 more opens, ~10-01); learning 28/30; precedent `TRUST_PRECEDENT=30`; `CHART_CAP_WHEN_LIVE=0.60` | LDB; CAT D1; DOC PRD-decision-loop (a)(b); NOTE-live-trading-readiness; PENDING §5 | time-gated | report INSUFFICIENT |
| N10 | Dead scaffolding: `TBOT_ALLOW_MARKETDATA`/`MARKETDATA_API_TOKEN` (0 readers); `source_alpaca_enabled=True` with no fetcher (`news.py:185`); `day_trade_policy` read by nothing; 13 unread config keys; LLM agent panel has 0 call sites | ENV; LDB; DOC SETUP (e), AUDIT-09-09 (b), PRD-feature (c) | dead | §6 REMOVE / S10 |
| N11 | UI completeness: 188 of 987 served fields unread (E1); `chain_attempts` unrendered; per-row friction/spread not drawn (E5); endpoint-level reader test is **per endpoint, not per field** | LDB; CAT E1/E5; UI Notes | open | S4 plus a per-field test |
| N12 | News breadth: corroboration ceiling 0.30–0.36 needs a second tier-one outlet; 10 weighted sources have no fetcher (3 of 4 tier-one); halt timestamp TZ unconfirmed; empty-body tolerance unmeasured | LDB; DOC PRD-state (a), REPORT (b); BLOCK-A §1–§7 | open | S10. **This, not data, is the binding constraint on entries** (REPORT-data (b): best contract 15% vs a 40% bar) |
| N13 | `PROMOTED_PATHS` promotion gate (J5.1) | CAT; `conviction.py:57` | not built | needed only before real money, so deferred |
| N14 | `learned_rate` gates nothing (J5.4; only importer `web/api.py:3636`); learned-confidence gate not wired (A3/A4) | CAT; DOC REQUIREMENTS (a) | wiring gap | S10: trace the call path |
| N15 | GEX reaches only the non-trading proposer (`app.py:3990`) | CAT J6 | wiring gap | S10 decision (ENHANCE or document) |
| N16 | Exit-deadlock escalation: alert after 3 cycles but **no notification path**; `_deferred_exit_cycles` written and never read (FM#12); nothing proves supervision is alive (FM#14) | CAT B7/G1; DOC failure-modes #12/#13/#14 | partly | DX2 §1.6 bound (FAULT, entries refused) + S5 |
| N17 | Session-end flatten verification (B8) | CAT | partly | DX2 §1.7 + gate 3 |
| N18 | Option-book replay offline only (D3); warnings severity ladder (G3); corrections log (H2) | CAT | not built | S10 |
| N19 | J5.2/3/5/7/8: inversion switch, lab→live promotion, limit-vs-fill residual column, friction re-derivation, capability_event persistence | CAT | **UNVERIFIED** (not code-checked) | S10 must code-verify each |
| N20 | Flatten/arm/approve from the page (F2–F4) | CAT | not built **by design** (read-only, enforced by test) | never |
| N21 | 0DTE (I3) refused: −4.71%/trade, t=−10.09, assignment risk (R18/R11, MIN_DTE=1) | CAT | by evidence | never |
| N22 | `INGEST_SLOW`×667 (news poll starved by chain overrun); `DISCOVERY_SKIPPED`×49; Databento budget $100 vs the $125 credit | DOC PRD-databento (B)(C)(E) | open | S10 (INGEST_SLOW bears on cycle time, P10) |
| N23 | Venue reconciliation: headline P&L blends simulator and venue (likely addressed, **UNVERIFIED**); fee model understates the per-contract fee by 33%; 26 venue-cancelled orders recorded nowhere | DOC PRD-venue-reconciliation | open | gate 3 must cover fees and cancels; S10 |
| N24 | Pump/dump mid-session detection (B1) open; C3 breaking-news speed vs safety; D4 adaptive target measured flat; B2–B4 shock trades WON'T WORK | DOC REQUIREMENTS | policy/evidence | deferred with reason |
| N25 | Reflection horizon 60 min grades at half of longer holds | DOC AUDIT-09-09 (d) | flagged | S10 with P15 |
| N26 | Supervision spec open questions (CAP-2 cycle count, CAP-3 over 347 log.error sites, CAP-10 need); no phone/email delivery; the tunnel is unauthenticated (FM#17) | DOC SPEC-supervision | open | S10; the tunnel is under TR#20 (operator) |
| N27 | Docs that contradict the code: REQUIREMENTS.md E4 "BLOCKED"; PRD-state "Webull route Closed"; `docs/gaps.md` stale; `BUILD-STATUS.md` stale since 9/22; ENV plist claim; BAR §3 "pessimistic" | DOC; ENV correction; BAR-R #2 | stale | S10 doc refresh (P18) |

**Plan-vs-code discrepancies, recorded rather than resolved silently:**
- B6 trailing is built and gated by a switch, not by data.
- B5 is unbuilt, and that is not a data gate.
- L8 is Webull-in-rotation vs excluded.
- The T6 greek gap was a scoring bug.
- PRD-webull's "20-symbol cap makes the chain impossible" is superseded by the tiered builder (410 hot / 21 requests; DWB F4).
- ENV said the plist was empty; it is not.
- BAR called the replay tool pessimistic; it is optimistic.
- BAR's 933 rejections on 9/23 is really 618 by ET date.
- BAR's clock times are wrong: `de2377a` was at 10:40, not 09:40.

---

## 4C. Side findings waiting on verification (TS `new_to_verify` + TR#34)

| # | claim | source | claimed severity | plan |
|---|---|---|---|---|
| V1 | A venue fill epoch in 1e10–1e11 is read as **seconds**, which dates the fill in the years 2286–5138. It does not fall back and does not raise. | TS `NEW-epoch-1e10`, REST-recheck-14-1 | ungraded, so treat as OPERATIONAL until graded; could misdate a fill on the money path | Adversarial verification. If it survives, fix with test `test_a_millisecond_epoch_dated_a_fill_in_the_year_2286`. Opus verdict (broker = money path). |
| V2 | The desk report prints the **raw** `reading.confidence` beside "(<act_threshold)", while `cleared` uses the **capped** `_actable()`. So "momentum: up 0.61 (<0.40)" appears. Seen 11×. The gate is correct. | TS `SIDE-2026-09-23-desk-report`, `signal_desk.py:225-227` | COSMETIC | S4 with the UI group: print the capped value and the cap reason |
| V3 | `test_venue_identity.py::test_a_concurrent_reader_tore_a_pragma_row_and_returned_500` failed once in a full-suite gate and passed 11/11 alone. A timing-dependent guard can pass with the defect present. | TS `SIDE-flaky-venue-identity` | OPERATIONAL | Make it deterministic, then mutation-check it |
| V4 | **Tests, worktrees and scripts can load the operator's real `.env`** (`find_dotenv` walks upward). `conftest.py` autouse fixtures blank `OPENROUTER_API_KEY` (:75), `SUPABASE_DB_URL`/`SERVICE_KEY` (:341-342) and the Webull switches and data keys (:79-230). **Grep finds no blanking of `DATABENTO`, `MARKETDATA_API_TOKEN` or `PYTH`.** | TS `SIDE-tests-load-real-credentials`; grep `tests/conftest.py` | OPERATIONAL (a paid API reachable from tests) | **Before the replay harness is built:** blank every credential and endpoint. Test `test_the_suite_could_write_to_the_production_mirror` plus `test_a_test_could_spend_the_databento_budget`. |
| V5 | Mon–Tue "order never settled, not in the book" `d38037d2…` for about 23 h | BAR-R #4; TR#34(1) | **MONEY candidate, UNVERIFIED.** Book-vs-venue divergence on the live money path; the ledger fill count may not equal the venue's. | Read-only Webull order-history check. If it diverges, fix, and gate 3 must catch it |
| V6 | Recording absent on 9/23 and before 13:41 ET on 9/24 | BAR §2; TR#34(2) | OPERATIONAL (evidence) | S5: record every cycle, including degraded ones, with a stale flag; gate 6 |
| V7 | The bot never logs its git SHA | BAR §1; TR#34(3) | OPERATIONAL (evidence) | S5: boot line + heartbeat carry SHA + dirty flag; gate 7 |
| V8 | The only replay tool is exits-only and optimistic | BAR-R #2; TR#34(4) | evidence integrity | §8C; relabel the tool output "pipeline check" |

---

## 5. Open gaps, prioritised (updated)

Severity: **MONEY** can lose or misstate money · **SAFETY** wrong venue or wrong data · **OPERATIONAL** stops or degrades the bot or its evidence · **COSMETIC** display or wording.
Harsh-severity rule (CLAUDE.md BMAD §2c): a reporting bug is not a money bug unless a traced decision shows it.

| ID | gap | severity | source | fix step | status |
|---|---|---|---|---|---|
| P1 | `.env` holds only `*_PAPER` trading keys and the code reads unsuffixed names, so **a restart cannot arm Webull** | SAFETY (blocks restart) | `.env` names; `webull.py:692,706-718`; 0 `_PAPER` readers | S2 WB-4 + test `test_paper_keys_renamed_in_env_still_arm_the_sandbox` + gate 11 | 🔄 WB-4 building |
| P2 | `.env:43` `#` turns the data overlay off | OPERATIONAL | `webull_quotes.py:245-270`; WDC 23:03 UTC | S1 operator | 🙋 |
| P3 | `webull_chain` is not in the router | OPERATIONAL (SPOF: 1.5 sessions lost) | `app.py:4905-4908`; 0 importers | S2 | 🔄 |
| P4 | Ladder group not passed | OPERATIONAL | `ops/health.py:140-168`; `_register_sources` | S2 + drill | 🔄 |
| P5 | Armed venue not recorded (`heartbeat`/`capability_event` 0 rows, no writer) | SAFETY | live ro; `schema.sql:452` | S5 | ❌ |
| P6 | The exit deadlock root cause is not live-proven. Protective orders are off | MONEY | DX2 F6; `BUILD-STATUS.md:14` | S9 Exits v2 (§8B) | 🗓️ design written |
| P7 | **23** merged commits are not live | OPERATIONAL | `git log edd98cd..base_tsla` | S7, **gated** | 🗓️ |
| P8 | W6-12 refused twice | — | TRACKER log | **closed**: merged `69d6407` 19:51 ET | ✅ |
| P9 | REST pass 2 (113, 0 MONEY) incl. the L4-on-stale-chain report and the reconcile "resting" mislabel | OPERATIONAL (L4 item SAFETY) | `BLIND-RUN-REST2.json`; TR#23 | S3 | 🔄 |
| P10 | 6 UI gaps. **Cycle duration is shown nowhere** (UI#2; the Crawl-delay failure mode). Also the Odds 2-h horizon (UI#1), the learning summary/obs/updated_at (UI#3), no-fallback reason/`chain_attempts` (UI#4), `halt_basis` (UI#5), and the session chip after the close (UI#6) | OPERATIONAL (#2) / COSMETIC | UI rows 1–6 | S4 | 🗓️ TR#31 |
| P11 | `cboe_delayed`, Pyth and StockAnalysis have no switch | OPERATIONAL | `sources.py:1727-1731`; ENV synthesis | S2 `TBOT_STANDBY_*` | 🔄 |
| P12 | nasdaq/yahoo chain network clients still present (ToS/robots) | COSMETIC | `sources.py:1699-1758` | S8 WB-5 | 🗓️ |
| P13 | `TBOT_ALLOW_MARKETDATA`/token have 0 readers | COSMETIC | ENV | S8 + unread-switch boot warning | ❌ |
| P14 | Health "healthy" on a 3.4 h-old book (a 200 is not health) | OPERATIONAL | `/api/health` vs `/api/blockers` | S10; test `test_a_fresh_file_holding_yesterdays_quotes_is_not_healthy` | ❌ |
| P15 | `reflection` 0 rows: unwired or below the floor (28/30)? | OPERATIONAL (**UNVERIFIED**) | UI#3; N5; N25 | S10: trace the writer | ❌ |
| P16 | Fix totals 567 vs funnel 550 | COSMETIC (evidence) | TRACKER 19:58 | S10; **gate 1 requires it** | ❌ |
| P17 | 85 deferred, 12 unstarted, 3 REOPENED | mixed, 0 MONEY | RECONCILIATION | S10 | ❌ |
| P18 | Stale docs (N27) | COSMETIC | §4B N27 | S10 | ❌ |
| P19 | `quantity=1`, no `PROMOTED_PATHS`, no resting TP/cancel-on-fill | deferred by design | N3, N13, L4, L5 | — | deferred |
| **P20** | **No controlled OLD-vs-NEW replay.** Gate 10 cannot pass | OPERATIONAL (release-blocking) | BAR; BAR-R | S6 (§8C) | 🔄 design TR#33 |
| **P21** | **Option-book recording gaps** (9/23 absent; 9/24 from 13:41 ET) | OPERATIONAL (evidence) | BAR §2; V6 | S5 | ❌ |
| **P22** | **Git SHA never logged** | OPERATIONAL (evidence) | BAR §1; V7 | S5 | ❌ |
| **P23** | **Mon–Tue venue/book divergence** `d38037d2` | **MONEY candidate, UNVERIFIED** | BAR-R #4; V5 | S5b read-only check; gate 3 | ❌ |
| **P24** | Replay tool mislabelled pessimistic | COSMETIC (evidence) | BAR-R #2 | S6: relabel | ❌ |
| **P25** | **`release_gate.py` does not exist** | OPERATIONAL (release-blocking) | `ls scripts/` | S0 (§8A) | ❌ TR#32 |
| **P26** | Exits v2 not built; the trailing ratchet trails a delayed mark | MONEY | DX2 F10; L3 | S9 | 🗓️ |
| **P27** | Desk report shows raw, not capped, confidence | COSMETIC | V2 | S4 | ❌ |
| **P28** | Fill epoch 1e10–1e11 read as seconds | OPERATIONAL until graded (money path) | V1 | S3b, Opus verdict | ❌ unverified |
| **P29** | Flaky `venue_identity` concurrency test | OPERATIONAL | V3 | S3b | ❌ |
| **P30** | **Tests can reach paid APIs**: Databento, marketdata and Pyth keys not blanked | OPERATIONAL | V4; grep conftest | **S3b before S6** | ❌ |
| **P31** | **A launchd crash restart bypasses the release gate.** The editable install loads the **working-tree HEAD**. `KeepAlive` is present (contents not read). On HEAD that means no Webull arm, and the boot guard should halt (**UNVERIFIED**) | SAFETY | plist `KeepAlive` key; BAR §1 | S0: gate `tbot` boot itself on the last PASS evidence for its SHA (refuse to trade otherwise) | ❌ |
| **P32** | Delayed-fallback warm-sweep/delta-cache defect (L16) | OPERATIONAL | `fix-WB-2-verify.md:201-214` | S2/S8 test before WB-5 | ❌ |
| **P33** | Placeholder data keys not detected at boot (L17) | OPERATIONAL | CAP-7; FM#16 | S5 | ❌ |
| **P34** | R9 will start rejecting once stamps flow (0 of 5,025 so far) | expected change, watch it | LDB §2 | S7 post-restart watch; post-session gate reports the R9 rate | — |
| **P35** | Standing-sell status alias list misses a Webull shape (N6) | MONEY (protective path) | BACKLOG §2 | S9 G-B | ❌ |
| **P36** | Money paths depend on one 5-min bar vendor. Webull 1-min bars not built (L6) | OPERATIONAL (SPOF) | VALIDATION Hole 2; `app.py:3161` | S9 G-E, then register as a second source | ❌ |
| **P37** | Webull ToS/agreement unread; Non-Professional status for a bot unresolved; aggregate limit (FAQ 300/60 s) unreconciled | OPERATIONAL (legal) | WAT §1-§2; DWB F9/D6 | §10 operator reads the portal agreement; keep ≤ per-endpoint limits | 🙋 |
| **P38** | ENV doc wrong on the plist and `dry_run` | COSMETIC (evidence) | ENV correction | S10: fix the doc | ❌ |
| **P39** | UI per-field reader test missing (188/987 fields unread; the endpoint test cannot catch it) | OPERATIONAL (truthfulness) | UI Notes; N11 | S4 test `test_a_served_field_the_operator_acts_on_has_no_reader` | ❌ |

---

## 6. REMOVE and ENHANCE (updated)

### REMOVE now (S8 / WB-5, after WB-4 is live, **after the L16/P32 test**, and after REST merges `news.py`)

| item | why | evidence |
|---|---|---|
| `yahoo_chain` network client + `SourceSpec` | robots blanket Disallow; hard-off with no switch | `sources.py:1699-1710`; ENV |
| `nasdaq_chain` network client + `SourceSpec`. **Keep** `parse_nasdaq`/`quotes_struck_at` (19 recorded fills replay against it) | nasdaq.com terms; robots `Disallow: /` | `sources.py:1732-1758`; UI refuted #1 (19× nasdaq_chain) |
| `TBOT_ALLOW_MARKETDATA` / `MARKETDATA_API_TOKEN` | 0 readers; a switch pointing at nothing | ENV |
| `source_alpaca_enabled` (default True, no fetcher) | self-described orphan | `news.py:185`; ENV |
| `day_trade_policy` and the 13 unread config keys (after S10 confirms each) | read by nothing | DOC SETUP (e), AUDIT-09-09 (b) |
| `nasdaq_tsla` news RSS | **DWB §9 D3 decided it STAYS** (news, duplicates nothing). The earlier PID row "remove with REST" is **withdrawn**. Revisit only on a ToS ruling. | DWB §9 D3 |

### REMOVE only after ≥ 2 clean Webull sessions and M1–M9 PASS (S11)

| item | end state |
|---|---|
| freshmark delayed-quote correction (L9) | Removed from the price path when the book is real-time. Kept for the Cboe-standby path if it is still chosen, and decided on measurement |
| `cboe_delayed` | **Standby, never deleted** (`TBOT_STANDBY_CBOE`, default ON, ranked every cycle per DWB §9 D2) |
| Pyth | **Keep** as the independent spot veto |
| StockAnalysis bars/spot, Yahoo bars | Decide after Webull bars (L6) run as a second source; never leave a single bar vendor |

### KEEP
20 news feeds (Webull has no news), `nasdaq_halts` (its ToS is unread: N8), Databento (historical only, never blended), and every offline parser used by replays.

### ENHANCE (what real-time Webull enables), in build order

1. Real bid/ask **sizes**, measured instead of assumed (L2). The CLAUDE.md §2 failure goes away.
2. **Per-contract quote age** feeds R9 (L2, L13). Watch the R9 rate (P34).
3. Hot/warm banding within limits: **60/60 s per endpoint in production, 30/60 s in sandbox, ≤20 symbols per snapshot** (WAT §1; WDC). The aggregate limit is unreconciled (P37).
4. Group-aware ladder (P4) and cross-source agreement (L10).
5. **Exits v2** (§8B): resting stop-limit, ratchet-up trail on fresh quotes only, trend exit on Webull 1-min bars.
6. Webull 1-min stock bars as the **second bar vendor** for opening_drive/signal_desk (P36), then VWAP (CAT J6).
7. Repricer band narrows by itself (L12).
8. LATER: MQTT (L7), flow side classification (L11), feeding GEX to the trading proposer (N15; a wiring decision, not data).

---

## 7. Architecture

### CURRENT (verified; live on `edd98cd`)

```mermaid
flowchart LR
    PLIST["launchd plist: TBOT_ALLOW_WEBULL, TBOT_DRY_RUN, KeepAlive"] --> BUILD["app.py build"]
    ENV[".env: only PAPER trading names, data endpoint broken at line 43"] --> BUILD
    BUILD --> APP["Application cycle, editable install of the working tree"]
    CBOE["cboe_delayed, always on, 900s"] --> ROUTER["chain_router: cboe, nasdaq off, yahoo off"]
    ROUTER --> SNAP["ChainSnapshot"]
    WCHAIN["webull_chain.py: built, 0 importers"]
    WBQ["WebullQuotes overlay: OFF"] --> SNAP
    NEWS["news x20 + nasdaq_halts"] --> VIEW["marketview"]
    SPOT["RotatingSpot"] --> VIEW
    SABARS["StockAnalysis 5-min bars, single vendor"] --> VIEW
    SNAP --> VIEW
    VIEW --> PROP["proposer"]
    PROP --> RULES["risk rules r1 to r18, R9 starved"]
    RULES --> ENGINE["engine run_cycle"]
    ENGINE --> LADDER["ladder, no groups"]
    ENGINE --> LB["app live broker via webull_armed, registry.py not wired"]
    LB --> WB["broker/webull reads UNSUFFIXED keys"]
    ENGINE --> PROT["protective orders OFF, ratchet trails delayed mark"]
    WB --> LEDGER["sqlite ledger"]
    ENGINE --> REC["option-book recorder: gaps 9/23, 9/24 AM"]
    LEDGER --> PG["Postgres mirror"]
    LEDGER --> API["web/api GET only"]
    API --> UI["dashboard: no cycle time"]
    LEDGER -.->|"heartbeat, capability_event: 0 rows, no git SHA"| GAP["no venue or code identity record"]
    REPLAY["replay_recorded_book_exits: exits only, optimistic"] -.-> LEDGER
```

### TARGET (after S0–S11)

```mermaid
flowchart LR
    GATE["release_gate.py: 11 gates, refuse on FAIL or NOT_CHECKED"] --> BOOT["blue-green boot + SHA evidence check"]
    PLIST["plist TBOT_ALLOW_WEBULL"] --> BOOT
    ENV[".env PAPER trading keys + real DATA keys + TBOT_STANDBY switches"] --> BOOT
    BOOT --> APP["Application cycle, logs git SHA"]
    WREAD["WebullQuotes reader, one breaker, per-endpoint budget"] --> WCHAIN["webull_chain hot and warm bands"]
    WREAD --> BARS["Webull 1-min stock bars, closed only"]
    WCHAIN --> ROUTER["chain_router: rank both every cycle by measured quality"]
    CBOE["cboe_delayed standby"] --> ROUTER
    ROUTER --> SNAP["ChainSnapshot, one source, never mixed, per-row age"]
    WREAD --> SNAP
    NEWS["news + nasdaq_halts"] --> VIEW["marketview"]
    PYTH["Pyth independent veto"] --> VIEW
    SABARS["StockAnalysis bars, second vendor"] --> VIEW
    BARS --> VIEW
    SNAP --> VIEW
    VIEW --> PROP["proposer"]
    PROP --> RULES["risk rules, R9 on real ages"]
    RULES --> ENGINE["engine run_cycle"]
    ENGINE --> LADDER["ladder: group option_chain"]
    ENGINE --> BRK["broker/webull: PAPER keys, sandbox host only"]
    BARS --> EXITS["Exits v2: exits.py trail + trend, one copy"]
    EXITS --> ENGINE
    ENGINE --> PROT["protective STOP_LOSS_LIMIT, one per lot, gen id, replace-only ratchet"]
    PROT --> BRK
    PROT --> VERDICT["protection verdict: OFF, PROBATION, PROTECTED, DEGRADED, FAULT"]
    BRK --> LEDGER["sqlite ledger + order_events write-ahead"]
    ENGINE --> HB["heartbeat + capability_event: venue, level, elapsed_s, SHA"]
    HB --> LEDGER
    ENGINE --> REC["recorder: every cycle incl. degraded, stale flagged"]
    VERDICT --> LEDGER
    LEDGER --> PG["Postgres mirror"]
    LEDGER --> API["web/api GET only"]
    API --> UI["dashboard: cycle time, horizons, staleness, protection verdict"]
    REC --> HARN["controlled replay harness: OLD and NEW arms, one pessimistic fill model"]
    HARN --> GATE
    LEDGER --> GATE
```

### Components (current → target, with owner step)

| component | files | current → target | step |
|---|---|---|---|
| release gate | new `scripts/release_gate.py` (+ boot-side SHA evidence check) | none → 11 gates, evidence JSON per SHA | S0 |
| entry, cycle | `app.py`, `engine.py` | + SHA log, heartbeat, capability_event | S5 |
| ladder | `ops/health.py` | wire `group="option_chain"` | S2 |
| chain router | `data/chain_router.py`, `app.py:4905` | + `webull_chain`, rank both; drop nasdaq/yahoo | S2, S8 |
| Webull reader | `data/webull_quotes.py` | + `stock_bars` (G-E), key-shape boot check | S9, S5 |
| Webull chain | `data/webull_chain.py` | unwired → primary; delayed-path test | S2 |
| recorder | `storage/option_book.py` + caller | gaps → every cycle, stale flag | S5 |
| exits | `risk/exits.py` (G-A), `engine.py` + `ops/protection_acceptance.py` (G-C) | switch-off ratchet → Exits v2 | S9 |
| broker | `broker/webull.py`, `broker/base.py` (G-B) | `_PAPER` + sandbox invariant (WB-4); gen ids, two read paths, `_VenueBudget`, alias list | S2, S9 |
| storage | `storage/schema.sql`, `storage/trades.py` (G-D) | + `exit_shadow`, protective event writer | S9 |
| replay | `research/intraday_exit_replay.py`, `option_book_replay.py` (G-R); new harness | exits-only optimistic → controlled two-arm | S6, S9 |
| tests infra | `tests/conftest.py` | blank **every** credential | S3b |
| dashboard | `web/api.py`, `web/static/index.html` | 6 UI fixes + verdict panel (G-G) + per-field reader test | S4, S9 |
| learning | `learning/loop.py`, `calibration.py` | trace the reflection writer | S10 |

---

## 8. Execution plan (owners, gates, order)

**Owners.** **Opus** designs and gives the verdict on every money-path merge (broker, engine, exits, risk, portfolio, storage/trades). **Sonnet** builds. An **independent verifier** reinstates each defect and confirms the named test fails. Merges go **one at a time**, file-disjoint, through `safe_merge` (verifier safe, clean merge, ruff, full suite, live-ledger replay to the cent). `app.py` belongs to one group at a time (WB-4, then G-F).

**T0 = Thu 2026-09-24 20:05 ET.** ETAs are estimates.

| step | what | closes | owner | gate to pass | ETA |
|---|---|---|---|---|---|
| **S0** | **Build `scripts/release_gate.py`** (§8A): 11 gates, pre-restart and post-session modes, evidence JSON keyed by SHA. Plus the boot-side check: `tbot` refuses to arm the venue unless a PASS evidence file exists for its own SHA (P31). | P25, P31 | Opus design (gate definitions), Sonnet build, Opus verdict | Each gate has a test that fails on a seeded defect (e.g. `test_a_restart_went_ahead_with_a_gate_not_checked`, `test_a_crash_restart_traded_code_no_gate_had_passed`). Dry run against the live state prints the expected FAILs (§8A "today"). | T0+4–8 h |
| S1 | **Operator fixes `.env:43`** | P2 | operator | `grep -c '#'` on that line = 0; the next boot shows no `WEBULL_DATA_ENDPOINT` error | before S5a |
| S2 | **WB-4** rebased onto `69d6407`: `_PAPER` names, sandbox-only invariant, `webull_chain` in the router, `group="option_chain"`, `TBOT_STANDBY_*`, **L16 delayed-path test** | P1, P3, P4, P11, P32 | Sonnet build, **Opus verdict** | Mutation-proven tests incl. `test_a_production_endpoint_in_the_paper_slot_armed_real_money_trading`, `test_the_data_keys_could_ever_reach_the_trading_venue`. Blue-green boot on the current `.env` shows Webull armed. Drill: Cboe dead + Webull healthy keeps ≥ L3. | T0+3–8 h |
| S3 | REST pass 2 (113) and W4-7 r2 | P9 | Sonnet, Opus on money paths | safe_merge each | T0+4–10 h |
| **S3b** | **Side-finding group**: blank every credential in conftest (**first**, before S6); deterministic venue_identity test; verify and fix the epoch misread | P30, P29, P28 | Sonnet build; Opus verdict on P28 | `test_the_suite_could_write_to_the_production_mirror`, `test_a_test_could_spend_the_databento_budget`; the V1 verifier verdict | T0+2–5 h |
| S4 | **UI group**: the 6 UI gaps (cycle time first), V2 capped confidence, per-field reader test | P10, P27, P39 | Sonnet, Opus verdict | UI re-audit has 0 open; `test_web` read-only green | T0+6–10 h |
| **S5** | **Observability group**: SHA at boot + heartbeat (venue, armed, level, elapsed_s, SHA) every cycle; capability_event on level change; recorder writes every cycle incl. degraded; key-shape boot check | P5, P21, P22, P33 | Sonnet, Opus verdict | Rows > 0 after 1 cycle; mutation removes each writer → named test fails; recorder test `test_a_degraded_session_left_no_book_to_replay` | T0+6–12 h |
| **S5a** | **Fri 09:35 ET read-only measurement** (no restart needed): `scripts/measure_webull_chain.py` on the **production data keys** for **≥ 30 in-session cycles** (M1–M9) + a sandbox re-probe (L21) | L1, L21 (evidence for gate 5) | script; Opus reads the result | M1 real-time p90 ≤ 30 s, M3 hot coverage ≥ 0.99, M4 0×429, p90 fetch ≤ 6 s. Whether the script works while `.env:43` is broken is **UNVERIFIED**, so S1 is its prerequisite | Fri 09:35–10:10 ET |
| **S5b** | **Read-only venue check of `d38037d2`** (Mon–Tue divergence) against Webull order history | P23 | Sonnet read-only, Opus verdict | Ledger fills = venue fills for 9/21–22, or a fix group is opened | Fri |
| **S6** | **Controlled replay harness** (§8C): Opus design (TR#33, in progress) → Sonnet build → Opus adversarial review → verifier | P20, P24 | Opus / Sonnet / Opus | Harness **reproduces the recorded ledger to the cent** on a NEW-arm session before any comparison; pre-registered plan committed first | design Fri; build Fri–Sat |
| **S7** | **Gated blue-green restart while flat**: picks up 23+ merges, WB-4, S3b–S5 | P7 | orchestrator | **`release_gate.py --pre-restart` = PASS on all 11** (§8A). Never after 09:00 ET or while holding. | **earliest Sat 9/26–Sun 9/27** (gate 10 needs S6; gate 5 needs S5a) |
| S8 | **WB-5** removals + unread-switch boot warning | P12, P13 | Sonnet, Opus verdict | L16 test green; replay of 19 Nasdaq-priced fills passes; `/api/health` loses 3 rows | after S7 |
| **S9** | **Exits v2** (§8B): G-A → (G-R ∥ G-B ∥ G-D ∥ G-E) → G-C → G-F → G-G; then the arming order | P6, P26, P35, P36 | Opus design (done: DX2), Sonnet build, **Opus verdict on every group** (all money path) | Per-group tests named after mistakes (DX2 §7); the replay may only **reject** defaults; acceptance run A0–A9 PASS before any trail | build from Sat; arm base stop no earlier than the week of 9/28 |
| S10 | **Final line-by-line re-audit** (TR#28) incl. P14–P18, P38, N5/N14/N15/N18/N19/N22/N23/N25/N27, L8 settle | P14–P18, P38 | Sonnet finders, Opus adversarial | Every finding mapped, 0 unmapped, 550/567 settled (gate 1) | Sat–Sun |
| S11 | After ≥ 2 clean Webull sessions + M1–M9 on ≥ 30 cycles: Cboe standby-only decision, L9 removal, bars decision | L9, L20 | Opus decision | Measured p90 age, coverage, 429 rate | earliest Tue 9/29 |
| S12 | **Post-session gate every trading day**; re-run the controlled replay on new sessions; `bmad-retrospective` | D7, D11 | script; Sonnet measure, Opus review | "Makes money" only at ≥ 30 released-code round trips. Below that: INSUFFICIENT | daily; retro after S11 |

**Hard stops.**
1. **No restart without `release_gate.py` PASS.** A consequence stated plainly: **Fri 9/25 trades on `edd98cd`** (Cboe book, overlay off, no WB-4, no W6 fixes). This is the operator's strict rule applied, and it matches last Friday's data shape.
2. No restart after 09:00 ET or while holding positions.
3. If the process crashes, launchd loads HEAD (P31). Until S0's boot-side check exists, the boot guard is the only defence (**UNVERIFIED on the current `.env`**).

---

## 8A. STRICT RELEASE GATE (TR#32; script-enforced; `scripts/release_gate.py`, not yet built)

**Rule.**
- `--pre-restart` runs before every restart. **Any FAIL or NOT_CHECKED refuses the restart.** There is no override flag; a restart without a PASS is a defect (P31).
- `--post-session` runs after every trading day, and its FAIL opens a fix step.
- Every run writes `docs/audit/release-gate/<sha>-<mode>-<ts>.json` with the raw evidence.
- **"Makes money" is never a gate outcome.** It is declared only after **≥ 30 released-code trades** have been measured, and even then only as measured expectancy with its SE, out of sample.

| # | gate | PASS when (measured, not claimed) | how | today (expected) |
|---|---|---|---|---|
| 1 | **Findings closed** | 0 MONEY open. Every verified finding is LIVE in the candidate SHA, or deferred with a written reason. `RECONCILIATION` has 0 unmapped. Funnel total = status total (P16). §4C items graded. | parse TRACKER/RECONCILIATION/`tracker_state.json` | FAIL (567 ≠ 550; V1–V8 open) |
| 2 | **Merges proven** | Every commit in `live_sha..candidate` is a `Merge fix` with a MERGE-LEDGER chain (verifier commit = merged commit, safe, mutation-proven, suite, replay), or a doc-only commit | git + MERGE-LEDGER | PASS likely for the 23 (**UNVERIFIED** until run) |
| 3 | **Book = venue to the cent** | Ledger positions, qty, cash and realised = the Webull account + order history, read-only. 0 unsettled ids. Fees reconcile (N23). V5 resolved. | read-only venue calls + ledger `mode=ro` | NOT_CHECKED (V5 open) |
| 4 | **No tracebacks** | 0 `Traceback` since boot in `tbot.err.log`; blue-green boot 0; the 60 undated ASGI tracebacks attributed | log scan with ET dates | NOT_CHECKED |
| 5 | **Real-time data** | **< 1% stale in-session cycles.** A stale cycle is one where the chosen book's measured hot-row p90 age is > 30 s (DWB M1), or no book was chosen. Pre-restart evidence is S5a's ≥ 30-cycle measurement of the candidate path; post-session evidence is the live cycles. | `chain_summary`/heartbeat; `measure_webull_chain.py` output | FAIL (Cboe 900 s; WB-4 unmerged) |
| 6 | **Recording complete** | Option-book partitions cover every in-session cycle 09:30–16:00 ET (13:00 on early closes, from the exchange calendar), with no gap > 2 cycles; degraded cycles are recorded with a stale flag | parquet census vs heartbeat | FAIL (9/23 absent, 9/24 AM) |
| 7 | **Code version logged** | The boot line carries SHA + dirty=0. The SHA equals the candidate. The heartbeat carries it. The working tree is clean. | log + ledger | FAIL (P22) |
| 8 | **Dashboard truthful** | UI re-audit has 0 open findings. The per-field reader test and the read-only test are green. Stale data is shown stale (a dead-feed drill). | test suite + drill | FAIL (6 open) |
| 9 | **Exits protected** | Every held lot is PROTECTED (DX2 §4.3), **or** protective is declared OFF on the page with 0 resting sells not in the book and no exit held back > 3 cycles. 0 FAULT. | `/api/protection` + venue open orders | NOT_CHECKED (verdict field not built) |
| 10 | **No regression vs old** | The §8C harness is validated (it reproduces the ledger to the cent) and the NEW arm is **not rejected** by the pre-registered rule vs OLD. At n < 30 the expectancy result is reported INSUFFICIENT, which is **not a PASS of "better"**; the gate passes on "not rejected + validated harness". | harness output JSON | NOT_CHECKED (no harness) |
| 11 | **Paper only** | The trading endpoint is a Webull **sandbox** host (structural invariant); 0 non-Webull fills; no production trading key on the host; `test_a_production_endpoint_in_the_paper_slot_armed_real_money_trading` green | config + ledger + test | FAIL on HEAD (P1) until WB-4 |

**Post-session additions:** R9 rejection rate (P34), the cycle-time p50/p95 against the 60 s budget, FAULT count, trades since release, and realised with a clustered SE (reported INSUFFICIENT under 30).

---

## 8B. Exits v2 (DX2, written 2026-09-24; TR#30)

**What exists today, switched off.**
- `protective_orders_enabled=False` (`config.py:460`).
- A standing STOP_LOSS_LIMIT path (`engine.py:2764-3751`, `webull.py:1989-2557`).
- A ratchet `0.5·max(entry, mark)` that **trails the delayed mark** (`engine.py:3053-3060`), which is the phantom-high risk.
- `reprice_protection` refuses to widen (`webull.py:2120-2208`).
- There is no `quote_time` freshness check.

**The design, in brief.**
1. **One resting sell per lot.** Either the protective DAY `STOP_LOSS_LIMIT` for the whole held quantity, or one in-process exit limit. Never both, and never two (DX2 §1.1). The venue accepts two, which would be a naked short.
2. **Generation in the client order id** (`…|g{gen}`), written to `order_events` **before** place (write-ahead). This fixes the id-reuse unknown (F3). Restart adopts by generation (§1.2, §1.8).
3. **Prices.** Base stop = avg_cost × 0.50. Limit = stop − max(10%, spread, 1 tick). The stop rounds up and the limit rounds down. A marketable stop is never sent; the in-process exit fires instead.
4. **Ratchet by atomic `replace` only.** Cancel-then-place is the fallback (at most once per 5 min) only if acceptance A4 shows replace fails. **Exits always cancel → confirm on two read paths → submit** (§1.5).
5. **Two read paths**: the open-order list once per cycle, and order detail by id. **Deadlock bound**: 3 cycles, then FAULT, a red banner and **entries refused** (the 9/21 lesson; §1.6).
6. **Trailing stop** (`exit_trailing_enabled`, off):
   - D = max(2.0·σ_opt(15 min), 2·spread, 0.10·HWM).
   - Active only once it locks in ≥ breakeven.
   - The HWM moves on the lesser of two fresh sellables ≤ 90 s apart.
   - A replace needs a step ≥ max(2 ticks, 0.25·D), ≥ 120 s apart, and budget.
   - **It freezes (never loosens) on quotes unstamped or older than 30 s**, one-sided quotes, unknown delta, < 30 returns, a non-WORKING state, or a short budget. **On today's Cboe book it is frozen by construction.**
   - Firing never waits on freshness (F11).
7. **Trend exit** (`exit_trend_mode` off/shadow/act):
   - TR-DON(10) on **closed** Webull 1-min TSLA bars (G-E). Signal on the close, act on the next bar.
   - **Profit-only.** `act` refuses below **30 resolved `exit_shadow` rows**.
8. **Acceptance run before arming** (A0–A9, inside the live bot on paper, 10:00–15:00 ET):
   - place → hold → refuse lower → replace up → **restart and adopt** → cancel and confirm → id-reuse probe → gen1 → exit.
   - Raw rows are saved per adapter hash. **Any failure latches FAULT and is not retried automatically.**
   - `exit_trailing_enabled` refuses to arm without a PASS for the running hash.
9. **Replay may only reject defaults.** Pre-registered in `docs/audit/EXITS-V2-REPLAY-PLAN.json`: sessions 9/21–22 main, 9/16–18 one source per session, 9/24 excluded, 9/23 a gap. Ask/bid fills on the next observation. Reported INSUFFICIENT at n < 30.
10. **Switches, all off:** `protective_orders_enabled`, `protective_acceptance_run`, `exit_trailing_enabled`, `exit_trend_mode`, `protective_exit_by_amend`.
    **Arming order:**
    1. Merge.
    2. Restart disarmed (verdict OFF).
    3. Webull M1–M5.
    4. Acceptance.
    5. Base stop for ≥ 30 clean lifecycles with trend in shadow.
    6. Trail.
    7. Trend act after 30 shadow rows.
    8. E1 optional.

**Build groups** (file-disjoint, DX2 §7):

| group | files | depends on |
|---|---|---|
| G-A | `risk/exits.py` | — |
| G-R | replay files + `scripts/replay_exits_v2.py` | G-A |
| G-B | `broker/webull.py`, `broker/base.py`; also closes P35's alias list | — |
| G-D | `storage/schema.sql`, `storage/trades.py` | — |
| G-E | `data/webull_quotes.py` `stock_bars` | **WB-4** |
| G-C | `engine.py`, `ops/protection_acceptance.py` | G-A, G-B, G-D |
| G-F | `app.py`, `config.py` | G-C, G-E, WB-4, REST2 |
| G-G | `web/api.py`, `index.html` | G-F |

All groups are money path: **Opus verdict on each.**

**Operator decisions (DX2 §10), with recommendations.** These are adopted unless the operator says otherwise.
- D1: the operator buys 1 lot by hand in the paper app to start the acceptance run. Otherwise wait for an organic lot.
- D2: profit-only trend in act; the loss-cut runs in shadow.
- D3: keep TARGET +50%.
- D4: FAULT refuses entries.
- D5: atomic replace for the ratchet.

**Not verified** (DX2 §9):
- whether replace works on option stop-limits (A4);
- id reuse after a cancel (A7);
- a type change to LIMIT (A9);
- **which price the venue triggers on** (M-T, ≥ 30 triggers);
- production in-session quote age;
- noise figures from 2 sessions at 60 s sampling.

---

## 8C. Controlled replay harness (TR#33) — **design in progress**

`docs/audit/DESIGN-controlled-replay.md` **does not exist** (`ls`, 20:0x ET). What follows are the requirements that design must meet, drawn from BAR §4 and BAR-R. It is not the design.

**Arms.**
- **OLD** = the code that actually traded, **pinned per trade** from boot lines and the reflog:
  - `1ff0438` Fri 06:00–10:40 ET;
  - `e7c80ca`/`252d4c5` Mon;
  - `fddf0f6`/`ed50297`/`f66ed1b` Tue.
  - Friday's early window is the only true "old" sample (6 entries). Mon–Tue is pre-audit, post-weekend code.
- **NEW** = the candidate SHA.
- Each arm runs in its own worktree and venv, and never shares the live `.venv` or database.

**Inputs.**
- Only recorded partitions:
  - 9/18: **one source per session**, because it mixes nasdaq 598,976 and cboe 85,128 rows;
  - 9/21 and 9/22: cboe only;
  - 9/24: PM only.
  - 9/23 has none and is recorded as a gap.
- **Visibility is gated on `ingest_ts`, not `snapshot_ts`.** p90 is 100–180 s later, so anything else is lookahead.
- **Live's own delay is reproduced** (the 900 s freshness handicap).
- Spot, bars and news come from the same clock.
- Each arm gets a **point-in-time** lessons/learning store (no future leak, CLAUDE.md §5).
- Degraded periods are excluded.

**Fill model.** One pessimistic model shared by both arms:
- buy at the ask, sell at the bid, filled on the **next** observation;
- capped at displayed size, with `None` size handled identically in both arms (bid size is known on 14 of 23 fills);
- fees charged;
- partial fills.

**Validation before any comparison.** The NEW arm on a session it actually traded must **reproduce the recorded ledger to the cent**. Otherwise the harness is wrong and gate 10 is NOT_CHECKED.

**Prerequisites.**
- S3b credential blanking, because the harness runs inside the repo (V4).
- The pre-registered plan is committed before the run.
- Provenance tier labels travel with every number and are never blended.

**Output and decision.**
- Paired per-session tables: entries, refusals by rule, fills, net, p05/worst, clustered SE.
- At n < 30 the verdict is **INSUFFICIENT**, and the harness may only **reject** NEW (worse p05/worst in most sessions, or mean below by > 1 clustered SE).
- The existing `replay_recorded_book_exits.py` output ($+52 at n=23, exit code 4, `NO FINDING`) is relabelled a **pipeline check**.

**Tests named after the mistakes:**
- `test_the_harness_saw_a_row_before_it_was_ingested`
- `test_the_two_arms_filled_on_different_models`
- `test_old_code_read_lessons_learned_after_its_session`
- `test_a_session_blended_two_chain_sources`
- `test_the_harness_could_not_reproduce_the_recorded_ledger`

Owners: Opus design → Sonnet build → Opus adversarial review → independent verifier.

---

## 9. Risks and what is not verified

- **R1 SAFETY: a restart before WB-4 cannot arm Webull.** The boot guard should refuse, but it is **UNVERIFIED on today's `.env`**.
- **R2: production real-time in session is UNVERIFIED.** Only the delay label (0.0) and after-hours stamps were measured. The FAQ's 300/60 s is unreconciled with 60/60 s per endpoint. The price of the Non-display entitlement was not found (WAT).
- **R3 MONEY: the exit deadlock root cause is not live-proven.** It becomes covered by the DX2 acceptance run and bound.
- **R4:** the 9/23 L4-on-stale-chain window rests only on the tracker's own report.
- **R5:** money judgement is impossible at this sample size. 20 trips net +$111.91 on mixed code (full Webull record −$0.41 over 24). Friday alone carries it. **Not a finding.**
- **R6:** `reflection` is empty (P15).
- **R7:** 567 vs 550 (P16).
- **R8:** quota windows can cost in-flight work, and the ETAs assume none.
- **R9:** credential rotation and the unauthenticated tunnel wait on the operator (TR#20). Not a blocker for paper.
- **R10 SAFETY: a crash restart runs HEAD and bypasses the gate** (P31).
- **R11: the strict gate delays real-time trading to Mon 9/28 at the earliest.** Friday runs on `edd98cd`. This is accepted as the operator's rule, not hidden.
- **R12:** Webull OpenAPI agreement text unread; Non-Professional status for an automated bot unresolved (P37).
- **R13:** tests can reach paid APIs (P30).
- **R14 MONEY candidate:** Mon–Tue book/venue divergence unverified (P23).
- **R15:** R9 will begin refusing trades once stamps flow (P34). That is correct behaviour, but it will change trade count.
- **R16:** the §4A L8 contradiction (spot rotation) is unresolved until S10.
- **Not re-checked in this pass:** whether REST pass 2, WB-4 or W4-7 finished after 20:05 ET; the contents of the plist `KeepAlive`; the 60 undated ASGI tracebacks; the §4B N19 items; the ENV claim that `TBOT_DATA_DIR` in `.env` has no effect.

---

## 10. Operator actions

1. **Required.** Make `.env` **line 43** read exactly `WEBULL_DATA_ENDPOINT=api.webull.com`, with nothing after it. Move the comment to its own line above. This also unblocks S5a's Friday measurement.
2. Optional, to start Exits v2 acceptance sooner: buy **1 cheap in-band TSLA contract by hand in the Webull paper app** once §8B arming step 4 is reached (DX2 D1).
3. Optional, for P37: read the OpenAPI agreement shown in the Webull portal, which is not published on developer.webull.com, and note anything on automated use or quote storage.
4. Outstanding from TR#20: rotate the Supabase, OpenRouter and Cloudflare keys, and authenticate the tunnel. Not a blocker for paper.

Nothing else is needed from the operator. Every other step is automated and gated by §8A.
