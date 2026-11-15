# Enhancement research: buying, selling, predicting, crashes, spreads, self-learning, backtesting and data

**Status: COMPLETE.** Written 15 Nov 2026 (Sunday, markets closed), final at 04:03 ET. **Report only. No code, setting, ledger row or dependency was changed. No profit is promised.**

The request (operator, 15 Nov 2026): "consider how we can enhance our product, write down all the points, all the ways we can enhance it, in terms of what data we are storing, what data we might need more, and how we can do it ... in terms of buying, in terms of selling, in terms of predicting. In terms of market crashes. Or option spread to buy. And self-learning. Backtesting ... Make sure you are 100% sure and you're making no mistakes, and you need to find all the gaps ... comparing with the existing code ... No code changes, only just report, detailed report."

The earlier first scan of the five repos is in `research.md` (14 Nov). 14 of its 20 checked statements were wrong, misleading or overstated: see `enhancement-report/ch9-repos.md` section 4.

## Where to read (all files are in `enhancement-report/`)

| Read | File |
|---|---|
| 1. Everything important on one screen (below) | this page |
| 2. Full executive summary, one section per topic | [00-executive-summary.md](enhancement-report/00-executive-summary.md) |
| 3. All gaps, ranked (113 rows, P0 to P3, plus 59 do-not rows) | [01-gap-register.md](enhancement-report/01-gap-register.md) |
| 4. Order of work, gates, evidence calendar, questions for you | [02-roadmap.md](enhancement-report/02-roadmap.md) |
| 5. What the challenge corrected, method, what is not verified | [03-corrections-and-method.md](enhancement-report/03-corrections-and-method.md) |
| 6. Chapters: [data](enhancement-report/ch1-data.md), [buying](enhancement-report/ch2-buy.md), [predicting](enhancement-report/ch3-predict.md), [selling](enhancement-report/ch4-sell.md), [crashes](enhancement-report/ch5-crash.md), [spreads](enhancement-report/ch6-spreads.md), [self-learning](enhancement-report/ch7-learn.md), [backtesting](enhancement-report/ch8-backtest.md), [the five repos](enhancement-report/ch9-repos.md) | `enhancement-report/ch*.md` |
| 7. Independent review of the package | [review.md](enhancement-report/review.md) |
| 8. Raw agent reports (evidence) | `enhancement-report/raw/` |

How it was made: 9 research agents on our system and outside sources, 5 source-level deep dives of the five repos, 6 independent refuters that re-derived 382 claims from raw data (270 held, 79 in part, 19 refuted, 14 unverifiable), 9 chapter writers, an integrator, and an independent Opus review (40 numbers recomputed, 38 exact). Details: file 03.

---

> **In plain words**
> 1. **What the bot did:** 79 paper round trips in TSLA options, 15 Sep to 12 Nov. Net result +$1,149.80.
> 2. **What lost:** the short-hold strategies: 67 trips, -$458.57 (`opening_drive` alone -$693.12 on 62 trips).
> 3. **What made money:** `long_term`: +$1,608.37 on 12 trips in 7 sessions. That is too few trades to prove a skill.
> 4. **What is unsafe now:** 3 dashboard write routes are live behind two public tunnels with no login. A restart at 06:00 ET today loads untested edits. A `long_term` lot has no sale on its expiry day.
> 5. **What to do today:** stop both tunnels or remove the 3 routes; decide about the working tree before 06:00 ET; then read section 2.

---

## 1 The bottom line

1. The real record is 79 Webull round trips (15 Sep to 12 Nov), net +$1,149.80 after $9.20 of fees. `long_term` made +$1,608.37 on 12 trips, 9 independent windows, 7 sessions (4 to 12 Nov), in one fall and one rebound of TSLA. Without `long_term`, the other 67 trips lost -$458.57. The one-sided sign-flip p is 0.078 (7 sessions). Edge: **not shown** (T1; C6, C3 C66).
2. `opening_drive` lost -$693.12 on 62 trips. Its 35 windows mix two data tiers (14 delayed, 21 real time). Neither tier reaches the floor of 30. t is -1.91, uncorrected. A random-time buyer loses $4.58 a trade. Entry skill: **not shown** (T1; C6 C3, C4; LEDGER T02).
3. Money grew +$1,078 net of $1,000 of deposits, but the time-weighted return is -3.6%. The same record reads Sharpe 0.085 to 3.18 by the unit you pick. Per session it is 0.20 with a standard error of 0.18: not different from zero (C6 F4, C5 C58).
4. No tested direction signal covered its cost: 0 of 11 survived on 1,173 sessions (LEDGER T01). Only the size of the move has skill: HAR-RV beats a 21-session intraday-RV baseline (Holm p 0.0008, n = 1,172). That baseline is similar to, not the same as, the bot's 21-day close-to-close window (C4 C41). The live macd_cross up-cross rate (26 of 34) is an unexplained, gated subset; all crosses give 50.0% (ch3; C4 C37).
5. Biggest risks. All are latent today, because 0 lots are open (C1 C02). (a) A `long_term` lot has no expiry-day sale: one exercised call is about $38,990 of stock, 12.4 times equity (modelled). (b) The written rollback (`long_term_enabled=false`) sells every held lot at once. (c) On 10 to 12 Nov the `long_term` stop could see a fresh bid on only 7% to 21% of cycles, and the bot still bought 3 lots.
6. More risks. Three dashboard POST routes are live now on the running process (checked 15 Nov before 03:43 ET). They are not committed, and CLAUDE.md section 7 does not list them. Two public tunnels expose the dashboard with no login (review R-01, R-03). A restart runs at 06:00 ET every day; the next is Sun 15 Nov (R-02). One disk holds all the evidence; the newest ledger copy is from 11 Nov. Host absence (asleep, logged out) or a venue halt caused 65.8% of lost option-book minutes and lost the only earnings window (21 Oct) (C2 2.5).
7. Biggest opportunities are measurement, not edge: a per-session completeness report, decision-time capture with unknown as None, an as-of settings history, a backtest built from our own parts, and `long_term` graded on its own exit.
8. Cheap data wins: OPRA quotes for the lost 20 to 23 Oct window cost about $1.16 (ch1 DATA-6). Chain refusals caused 31.9% of lost minutes; a time-budget fix could recover up to that share (ch1 DATA-3). A higher Webull rate cap does not (C2-28).
9. The five outside repos: SKIP all as dependencies. Keep five design ideas only (ch9).
10. Confidence: six refuters tested 382 claims. 270 held, 79 held in part, 19 were refuted, 14 could not be checked. Nobody could check Webull paper behaviour at expiry, at a halt or for multi-leg orders.

---

## 2 CHECK THESE NOW

All times are Eastern (ET). Each item is an operator action. The choice is the operator's; this report changes nothing. Items 1 and 2 are due first.

| # | What | Why | By when | Evidence |
|---|---|---|---|---|
| 1 | Two public tunnels (cloudflared pid 1095, ngrok pid 12584) forward to the dashboard port 8787. The dashboard has no login. It now serves 3 write routes (`api.py:12822, 12832, 12838`), among them a manual-close sell request and the `long_term` Apply route. Choose one: stop both tunnels, or remove the 3 routes. Do not hold a `long_term` lot while both are true. | Anyone with a tunnel URL can send a sell request for a held lot, or apply a `long_term` setting. The 127.0.0.1 bind gives no protection through a tunnel. The exposure is latent only because 0 lots are open and 0 proposals are "proposed". | Now; at the latest before Mon 16 Nov 09:30 | Review R-01, R-03 (`ps`; `api.py:194, 4414`; GET gives 405 on both write paths, 404 on a made-up path); G-106, G-002 |
| 2 | A launchd job restarts the bot at 06:00 ET **every day**, weekends included [V int: `plutil`, 03:47 ET, no weekday key]. The next restart is **Sun 15 Nov 06:00 ET**. It loads every edit made since the 16:02 ET start on Sat 14 Nov (for example `api.py` 23:54, `app.py` 23:51). Do **not** revert the whole tree. Copy it first. Then either commit it through the merge gate, or remove only the 3 routes and the widened guard test. | 53 modified and 18 untracked files [V int, 03:02 ET] run live with no merge gate. A whole-tree revert discards them and cannot be undone. CLAUDE.md section 7 does not record the routes. | Before Sun 15 Nov 06:00 | Review R-02, S-10; C1 M4, C24; G-002, G-109 |
| 3 | In the Webull paper app, confirm 0 TSLA option positions and 0 working orders. | The ledger shows 0 open lots, but the venue is the authority (CLAUDE.md section 6). Venue positions are [NV]. | Before Mon 16 Nov 09:30 | C1 rec 1; ch4 Q1 |
| 4 | To stop `long_term`, use `python -m tbot.storage.config_sync --set 'long_term_mode="shadow"'`. It acts on the next cycle; no restart. Do **not** use `long_term_enabled=false`. | `enabled=false` hands held lots to the shared ladder; TIME or THETA sells them on the first cycle. `mode=shadow` stops entries and keeps the exit (`engine.py:2360-2369`). The value is JSON, so the quotes are needed (`config_sync.py:1209-1212`). | Now, and in CLAUDE.md text | C1 M3, C07; review S-09; ch4 SELL-04 (G-001) |
| 5 | Rehearse a manual close now: `python -m tbot.ops.manual_close SYMBOL --dry-run`. Until an expiry-day sale exists, close any `long_term` lot by hand on its expiry day. Start by 14:00 (11:00 on a half day). If no fill by 15:00 (12:00 on a half day [T4]), close the lot in the Webull app, then reconcile the ledger before the next restart. | No exit rule sells on expiry day. A manual close needs a quote, and on 10-13 Nov the chain refused 80-92% of in-session cycles. Manual close was never used live (0 rows). A live rehearsal would sell a real lot early. | Rehearse now. Exposure from Mon 30 Nov (if listed [NV]) or Fri 4 Dec. Half days 27 Nov and 24 Dec close 13:00 (calendar library). | C1 M1, C45; review S-07, S-08; ch4 SELL-01 (G-019) |
| 6 | Keep the Mac on AC power with the lid open in every session. | 24 of 26 asleep gaps were lid closed on battery; `caffeinate -dim` does not stop that. The 19-22 Oct gap (65.4 h) lost the only earnings window. | Every trading day | C2 M3; ch1 DATA-5 (G-004) |
| 7 | Each morning, check that the chain answers. If a lot is held and the chain refuses most cycles, think about `long_term_mode=shadow` to stop new entries. | On 10-13 Nov in-session snapshots were 30, 81, 71, 32 (198 to 311 on 2-9 Nov). Request time doubled against a 10 s budget; why is [NV]. | Every trading day until G-046 is decided | C1 M2; C2-11; ch2 BUY-5; ch4 SELL-05 |
| 8 | Copy the ledger and research files to a second disk now. | No scheduled backup; newest ledger copy 11 Nov. 0 of 305 research notes are in git. The settings rows in Postgres are not backed up either (G-110). | This week | C2-19, C3 M6; ch1 DATA-20 (G-006) |
| 9 | Ask for the W3 and M3 harness code to be copied out of the two session transcripts. | The code behind LEDGER W3 and M3 lives only there; a cleanup could prune it. | This week | C3 C51; ch8 BT-10 (G-007) |
| 10 | Do not raise `SNAPSHOT_REQUESTS_PER_60S` because of the Webull changelog. | The limiter never bound; our key's class is unproven; a 429 opens a 900 s breaker. | Standing | C2-27, C2-28; ch1 DATA-4 |
| 11 | Confirm the Q4 Tesla dates. `events.py` lists deliveries on Sat 2 Jan 2027 ("cannot be right"); earnings 27 Jan 2027 is unconfirmed. | The `long_term` event flatten reads these dates and acts 3 calendar days before: from Wed 30 Dec 2026 for the 2 Jan entry. | Deliveries entry: decide before Tue 29 Dec 2026. Earnings entry: before Wed 13 Jan 2027. | C1 C43; review S-11 (`long_term_exits.py:158-171`; `events.py:532`); ch4 SELL-10 (G-024) |
| 12 | Before any Databento purchase: get the free `get_cost` quote, and answer the questionnaire as a natural person. | A wrong answer may trigger the $2,000 OPRA Category 1 fee. | Before any buy | C2-34, C2 M4; ch1 DATA-24 (G-028) |
| 13 | Do not read the 13 Nov option-book folder point-in-time until its weekend writer is found. | A weekend writer re-recorded Friday's snapshot; duplicates rose from 272 to 575. | Before any replay of 13 Nov | C6 M2, C2 M8; ch1 DATA-19 (G-013) |

---


---

The per-topic sections, the five-repo verdicts, the confidence statement and the corrections to earlier statements are in the [executive summary](enhancement-report/00-executive-summary.md).

---

## Work log (final)

Last update: 2026-11-15 04:03 ET (final)

| Stage | ID | Item | Status | Updated (ET) |
|---|---|---|---|---|
| 1 Baseline (our system) | I1 | What data we store, and what we lack | **Reported** (52 KB, about 8,900 words) | 01:17 |
| 1 Baseline | I2 | How we buy and predict (incl. option structures) | **Reported** (33 KB, about 5,300 words) | 01:10 |
| 1 Baseline | I3 | How we sell, limit risk, handle a crash | **Reported** (58 KB, about 9,900 words) | 01:13 |
| 1 Baseline | I4 | How we learn and backtest | **Reported** (44 KB, about 6,900 words, 23 gaps) | 01:17 |
| 1 Outside research | X1 | Crash, tail risk, regime detection | **Reported** (47 KB, about 7,300 words) | 01:14 |
| 1 Outside research | X2 | Option spreads, Webull multi-leg support, bid-ask cost | **Reported** (35 KB, about 5,900 words). **Stage 1 is complete: 9 of 9 reports, 397 KB.** | 01:24 |
| 1 Outside research | X3 | Prediction and signals | **Reported** (43 KB, about 6,900 words; 6 new pre-registered tests PR-A to PR-F) | 01:18 |
| 1 Outside research | X4 | Self-learning and validation methods valid at our sample size | **Reported** (36 KB, about 5,200 words) | 01:16 |
| 1 Outside research | X5 | Data sources, cost, terms | **Reported** (49 KB, about 7,500 words) | 01:12 |
| 2 Repo deep dives | R1 | microsoft/qlib vs our code | **Reported** (48 KB, about 6,500 words, 11 enhancement points R1-1 to R1-11) | 01:47 |
| 2 Repo deep dives | R2 | AI4Finance-Foundation/FinRL vs our code | **Reported** (71 KB, about 11,700 words) | 01:54 |
| 2 Repo deep dives | R3 | stefan-jansen/machine-learning-for-trading vs our code | **Reported** (56 KB; our DSR matches the notebook: 0.4572 both) | 01:53 |
| 2 Repo deep dives | R4 | polakowo/vectorbt vs our code | **Reported** (49 KB, about 7,000 words) | 01:53 |
| 2 Repo deep dives | R5 | ranaroussi/quantstats vs our code | **Reported** (59 KB, about 9,000 words). The file is in `scratchpad/`, one folder above `er/` | 01:46 |
| 3 Challenge | C1 | Money-path and safety claims (I3, I2, side findings). Opus. Includes `long_term` expiry and exercise exposure | **Reported** (45 claims: 32 confirmed, 6 partly, 6 refuted, 1 unverifiable). **Corrects the 27 Nov alert: no `long_term` lot is open.** | 02:16 |
| 3 Challenge | C2 | Data claims (I1, X5): option-book thinness, Webull 300/60 s limit, Databento prices, backups | **Reported** (44 claims: 26 confirmed, 11 partly, 5 refuted, 2 unverifiable; no money or safety finding). Stray scratch files deleted | 02:28 |
| 3 Challenge | C3 | Learning and statistics claims (I4, X4, R3, R4, R1): re-run the 5-trade gate simulation, window counts | **Reported** (73 claims: 56 confirmed, 13 partly, 2 refuted, 2 unverifiable; no money path, no active safety failure; 2 new latent findings) | 02:28 |
| 3 Challenge | C4 | Prediction, crash and spread claims (X1, X3, X2, R2): re-measure tape tails, spread costs | **Reported** (60 claims: 41 confirmed, 14 partly, 2 refuted, 3 unverifiable; no money finding, 1 safety finding). Report saved by the orchestrator | 02:22 |
| 3 Challenge | C5 | Outside-repo claims (R1, R2, R4, R5, R3 defects): check each cited file and line | **Reported** (77 claims: 64 confirmed, 9 partly, 1 refuted, 3 unverifiable; plus 20 first-scan statements, of which 14 were wrong, misleading or overstated) | 02:25 |
| 3 Challenge | C6 | Ledger numbers: recompute every headline P&L, trip and window count from the database | **Reported** (83 claims: 51 confirmed, 26 partly, 3 refuted, 3 unverifiable; no money or safety finding; the errors are in sets, labels and statistics). **Stage 3 is complete: 6 of 6.** | 02:32 |
| 4 Final | F-1 | Chapter: data we store and data we need | **Written** (38 KB; 26 gaps DATA-1 to DATA-26) | 02:54 |
| 4 Final | F-2 | Chapter: buying | **Written** (38 KB; 23 gaps BUY-1 to BUY-23) | 02:54 |
| 4 Final | F-3 | Chapter: predicting | **Written** (39 KB; 25 items PRED-) | 02:54 |
| 4 Final | F-4 | Chapter: selling | **Written** (38 KB; 23 gaps SELL-01 to SELL-23) | 02:54 |
| 4 Final | F-5 | Chapter: market crashes and regimes | **Written** (38 KB; 24 gaps CRASH-) | 02:54 |
| 4 Final | F-6 | Chapter: option spreads and bid-ask cost | **Written** (38 KB; 20 gaps SPRD-1 to SPRD-20) | 02:54 |
| 4 Final | F-7 | Chapter: self-learning | **Written** (41 KB, about 6,160 words, 29 gap rows) | 02:43 |
| 4 Final | F-8 | Chapter: backtesting | **Written** (44 KB; 21 BT points). **All 9 chapters are written.** | 02:59 |
| 4 Final | F-9 | Chapter: the five repos, final verdicts, corrections to the 14 Nov scan | **Written** (38 KB; all 56 R-IDs mapped; 21 first-scan corrections) | 02:47 |
| 4 Final | F-10 | Opus integrator: executive summary, global gap register, roadmap, corrections list, operator actions | **Done**: 4 overview files; all 36 review items applied; register 113 rows (P0 20, P1 42, P2 28, P3 23; DO 61, STUDY 52) plus a 59-row do-not table; every G-ID resolves; all 209 source IDs present | 04:03 |
| 4 Final | F-11 | Source-ID coverage check (script) and independent Opus review | Coverage check done (209 of 209 source gap IDs present in a chapter). **Reviewed**: verdict ship after fixes (5 must-fix, 23 should-fix, 8 nice; 40 numbers recomputed, 38 exact). Fixes applied and re-checked by the orchestrator (links resolve; stale-claim sweep clean: remaining hits are labelled corrections) | 04:03 |
| 4 Final | F-12 | Assemble `enhancement-report.md` and appendix folder; delete timer | **Done**: report folder `docs/research/enhancement-report/` (overview files, 9 chapters, review, raw reports); this page is the entry; timer deleted | 04:03 |

