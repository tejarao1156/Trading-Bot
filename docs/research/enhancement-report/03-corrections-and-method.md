# 03 Method, corrections, conflicts and open items

Date: Sunday 15 Nov 2026. Report only. No profit is promised. "[V int]" marks a read-only check by the integrator on 15 Nov.

## (a) Method

### The four stages

| Stage | Time (ET, 15 Nov) | Agents | Job | Output |
|---|---|---|---|---|
| 1 | 00:51 to 01:24 | 9: I1 data, I2 buy and predict, I3 sell, risk and crash, I4 learn and backtest (our repo and ledger); X1 crash and regime, X2 spreads, X3 prediction, X4 self-learning, X5 data sources (outside sources plus own data) | Find every gap and every outside idea | 9 raw reports with numbered gap IDs (I1-1, X5-4, ...) |
| 2 | 01:26 to 01:54 | 5: R1 qlib, R2 FinRL, R3 ML4T, R4 vectorbt, R5 quantstats | Read each repo at a fixed commit, read-only; hand-check formulas; compare with our code | 5 repo reports (R1-1 to R5-15) |
| 3 | 01:58 to 02:31 | 6 refuters: C1 money path and safety, C2 data, C3 learning and statistics, C4 prediction, crash and spreads, C5 outside repos and the 14 Nov first scan, C6 ledger and headline numbers | Re-derive every load-bearing claim from the primary source **before** reading the author's method | 6 challenge reports: a claim table, missed findings, number conflicts, changed recommendations, NOT VERIFIED |
| 4 | 02:35 to 02:59, then 03:10 to 03:27; review 03:28 to 03:45; fixes from 03:47 | 9 chapter writers (ch1 to ch9), 1 integrator, then 1 independent Opus reviewer | Apply the corrections; merge source IDs into Global IDs with a verdict; write files 00 to 03; then an independent review and a fix pass | 9 chapters; files 00 to 03; `review.md` |

In all, 31 agents ran, plus the orchestrator. The orchestrator used a mix of Claude Opus and Sonnet agents. The report files do not name each agent's model [NV per agent]. The integrator ran on Claude Opus 5.5.

### The rules every agent followed

- Report only. No repo file, setting or ledger row changed. Each agent wrote one report and one progress file in the scratch folder.
- The ledger was read with `sqlite3 -readonly` or Python `mode=ro`. Python ran with `-I`. Refuters did not import repo code or run outside code (C3, C5, C6 method sections).
- Web fetches used a neutral User-Agent (`Mozilla/5.0 (compatible; research-check)`), read robots.txt first, and sent no name, email or account id.
- Tags: [V] verified with a named source; [NV] not verified. Tiers: T1 own data, T2 primary source, T3 secondary, T4 reasoning. Refuters used verdicts CONFIRMED, PARTLY, REFUTED, UNVERIFIABLE and severity classes MONEY, SAFETY, STATISTICAL, REPORTING, DOC, NONE.
- Chapters used SURVIVED, CHANGED, NEW, DROPPED and DO, STUDY, SKIP. Each chapter mapped every source ID to a fate (KEPT, MERGED, BELONGS TO, DROPPED).
- CLAUDE.md applied throughout: paper only; shadow first; 30 independent observations; tiers never blended; the model boundary; the read-only dashboard; Eastern time.

### How claims were challenged

1. Each refuter took the claims of named reports and derived the number from the raw store (ledger, parquet book, bars, logs, vendor page, repo clone) first.
2. Only then did it read how the author got the number, and give a verdict and a severity.
3. It listed what the authors missed (section 3) and every number on which two reports disagree, with the right value and the cause (section 4).
4. The chapter writers used only corrected numbers. The integrator did no new research. It ran four read-only checks to settle conflicts (section c).

### Results of the challenge

| Report | Claims | Confirmed | Partly | Refuted | Unverifiable | Saved how |
|---|---|---|---|---|---|---|
| C1 | 45 | 32 | 6 | 6 | 1 | Saved by the orchestrator (the agent could not write files) |
| C2 | 44 | 26 | 11 | 5 | 2 | Written by the agent |
| C3 | 73 (+23 DO premises: 18, 3, 0, 2) | 56 | 13 | 2 | 2 | Written by the agent |
| C4 | 60 | 41 | 14 | 2 | 3 | Saved by the orchestrator (the agent did not write the file) |
| C5 | 77 (+20 first-scan statements: 14 wrong, misleading or overstated) | 64 | 9 | 1 | 3 | Written by the agent |
| C6 | 83 | 51 | 26 | 3 | 3 | Written by the agent |
| **All** | **382** | **270** | **79** | **19** | **14** | |

## (b) The top 30 corrections

Severity is the refuter's class. "Latent" means the path exists but nothing is exposed today.

| # | Claim (source) | Wrong value or statement | Right value or statement | Who corrected | Severity |
|---|---|---|---|---|---|
| 1 | `long_term` expiry risk (brief; I3 F26) | 7 of 12 lots may expire Fri 27 Nov | 0 lots open; all 12 closed 4-12 Nov; no new lot can take 27 Nov (min DTE 14); exposure $0; the code gap is latent from Mon 30 Nov or Fri 4 Dec | C1 C02, M1 | NONE today; SAFETY latent |
| 2 | Expiry fix (I3-1) | Refuse a `long_term` entry whose expiry is inside the hold window | It refuses every pick of 45 DTE or less; use only an expiry-day sale timed from the close | C1 C06 | Design error |
| 3 | Rollback (CLAUDE.md LONG-TERM) | `long_term_enabled=false` is the safe rollback | It hands held lots to the shared ladder; TIME or THETA sells them on cycle 1; use `long_term_mode=shadow` | C1 M3 | SAFETY |
| 4 | R9 chain-age limit (I2 F16(4)) | 1,200 s, "100 times" the feed | 300 s after the boot clamp; about 27 times p99 | C1 C12 | STATISTICAL |
| 5 | 10 Nov drawdown (I3 F25, F26) | -$728.50 at the open (09:30) | The trough was 08:30 ET, a pre-open mark on a stale book; at 09:30 unrealised -$587.50; booked -$360.26 | C1 C18 | REPORTING |
| 6 | September stops (I3 F21) | -14% and 0% stop fills came from averaged lots | qty 1 each; decided at -60% and -55% on the stale delayed book; fills printed better | C1 C30 | REPORTING |
| 7 | Sharpe quotes (R1, R4, R5) | One "Sharpe": -7.68 (35 trips), -6.137 (56), +2.23 (80) | The unit is wrong (per trip, population sd, times sqrt 252). Today: drive 63 trips -6.87, 62 Webull -6.53, all 80 +2.23; by unit 0.085 to 3.18; the sign depends on the sample | C5 N2, C58; C3 C61 | REPORTING (latent) |
| 8 | Webull cap (X5-1) | Raise to 300/60 s for a denser book, free | The limiter never bound; a sequential 10 s budget did, with request time doubled (0.19 to 0.38-0.48 s) | C2-28, C2-11 | STATISTICAL |
| 9 | VIX capture (I1-7) | DO: poll the Cboe delayed JSON, 8 calls a cycle | The repo's own note quotes "STRICTLY PROHIBITED ... AUTO-EXTRACTION"; the host answers 307 | C2-37 | DOC (terms) |
| 10 | History cost (X5-4) | "$31 to $50 buys multi-week history" | $55 to $81 for both parts; the guard may count $67 | C2-33 | STATISTICAL |
| 11 | Databento spend (I1, I4) | "settled $32.03"; "$1.60 per GB" | The guard counts $33.00; vendor-quote basis $26.40; no bill is recorded; $2.00 per GiB | C2-17, C2-31, M4 | REPORTING |
| 12 | Disk (X5) | 26% used | The data volume is 93% used, 32 GiB free (X5 read the system volume) | C2 section 4 | REPORTING |
| 13 | Last four sessions (I4) | 39, 90, 87, 44 snapshots | 30, 81, 71, 32 in session (I4 counted all hours) | C2 section 4; C6 #23 | REPORTING |
| 14 | Dense days (X3) | 15 of 38 dates at 300+ minutes | 13 Webull days (11 at 90%+); 9 at 370+; the 15 pools two delayed-tier days | C2-07; C4 C38 | REPORTING |
| 15 | MAE/MFE (CLAUDE.md:796; first scan G09) | "Not stored; record it first" | Paths are stored (2,319 rows, 14 lots); no value is computed; a test bans readers inside `src/tbot` | C2-24; C5 C72 | DOC |
| 16 | Floor claim (I2 F4) | "35 independent windows pass the floor"; "2.3 standard errors" | 14 delayed + 21 real-time windows, each below 30; t -1.91 on 35 windows, uncorrected | C6 C3, C4 | STATISTICAL |
| 17 | X4's t | t -2.86 | -1.78 on 20 windows (`complete` subset); the trip-level t counts overlapping trips as independent | C6 #8 | STATISTICAL |
| 18 | Fills (I2 F8) | "No partial fills" | 15 exit orders of 2 or 3 contracts booked 1 contract per fill, 18-29 Sep | C6 A7, M1 | STATISTICAL |
| 19 | 22 Sep closes | "6 manual closes" | 6 bot theta exits after a venue incident | C6 C15 | REPORTING |
| 20 | `long_term` record (X4) | 7 trips, 4 sessions, p 0.053 | 12 trips on 7 sessions, +$1,608.37; 7 is the `complete` subset; session sign-flip p 0.078 | C3 section 4; C6 #10 | REPORTING |
| 21 | Lab net (I4) | -$15,265.40 | -$15,265.66; -$10,619.15 on 19 streams without the 4 subset books | C3 C17, M4 | REPORTING |
| 22 | W3 and M3 harness (R1, R4) | "The code is gone" | It survives in two subagent transcripts; only `grid.npz` and the outputs are gone | C3 C51 | DOC |
| 23 | 5-trade gate (X4-1, I4-3) | "2.8% to 7.6%" or "0.34" alone; urgent | 3-8% (symmetric or skewed), 34% (ladder shape), about 1% at live means; 9-17% over nightly looks; no order can change today | C3 C01-C06, M3 | STATISTICAL (latent) |
| 24 | Registry writes (R4) | A big sweep takes "hours" | About 17 to 20 minutes; the real risks are stale-writer erasure and N inflation | C3 C48 | STATISTICAL |
| 25 | Time-weighted return (R5) | -2.9% | -3.6% (0.9639, 37 sessions, 16:00 close); -2.9% needs a start-of-day deposit rule | C6 #17; C3 C59 | REPORTING |
| 26 | macd_cross (X3) | The up-cross rate "may be a timing artifact" | Not an artifact: a regrade equals live; the live rows are a gated subset (77.4% vs 41.5%); all crosses give 50.0% | C4 C37, M3 | STATISTICAL |
| 27 | SPY and QQQ tapes (X3 F1) | "Held" | Bought ($2.48, 18 requests); all 18 cache files are missing | C4 C42, M5 | REPORTING |
| 28 | PRD precursor (X1) | 2020-09-01 raw volume ratio 22.9x; adjusted 4.6x | 15.58x raw; 4.25x adjusted; 9 and 7 flags in 1,999 sessions; the flag does not fire | C4 C06-C08 | STATISTICAL |
| 29 | VIX lift (X1) | "Near 1.8 to 2.0" | 1.3 to 3.0 (VIX 25: 1.99); it raises the odds of a big day, not of a loss, and gives no direction | C4 C10 | STATISTICAL |
| 30 | 21 Oct hole (X1) | Cause unrecorded; the stock path is complete | Host asleep on battery (1%); loop down 19 Oct 19:36 ET to 22 Oct 13:00 ET; the 20-22 Oct bars are a 22 Oct backfill | C4 M1; ledger [V int] | SAFETY (exposure only; no open position) |

Other corrections stand in the chapters:

1. The vectorbt leakage sentence exists (C5 C44).
2. FinRL turbulence is "today was big", not "no better than controls" (C4 C33).
3. Risk of ruin is off by 29 to 46 orders of magnitude, not 25 to 46 (C5 C48).
4. The earnings up share is 40.6%, not 47% (C4).
5. Days at 5/7/10% are 315/149/57 (C4 C01).
6. Orders a day are about 10 to 11, not 24 to 27 (C2-34).

## (c) Conflicts found between chapters

| # | Item | Chapter A | Chapter B | Resolution | Used in files 00-02 |
|---|---|---|---|---|---|
| 1 | Start of the 19-22 Oct loop outage | ch4 2.6, ch6 SPRD-4, ch8 3.5: 19 Oct 16:02 ET (from C4 M1) | ch1 2.3, ch5 3.5: 19 Oct 19:36 ET (ledger) | [V int] `host_gap.start_utc` = 2026-10-19T23:36:24Z (19:36 EDT); `account_snapshot` holds 214 rows between 16:02 and 19:36 ET. The loop ran to 19:36 ET. C4 M1 is wrong on the start. The session impact is the same (65.4 h wall, 16.51 h in session). ch4, ch6 and ch8 were corrected after the review (S-01) | 19:36 ET |
| 2 | Uncommitted files in the working tree | ch1 s7, ch2 NV6, ch4 2.6 (C1 M4): "53 modified files" (+1 untracked) | ch7 2, ch8 NV (C3, I4): "71 uncommitted files" | [V int] `git status --porcelain` at 03:02 ET: 53 modified + 18 untracked = 71. Both right; C1 listed one untracked file only | 53 modified + 18 untracked |
| 3 | Share of equity that can stay overnight | ch4 SELL-07, Q5: up to 63% (R21 allows $2,000 of $3,150) | ch5 CRASH-15, Q3: about 60% (R15 caps cost at 95% of the $2,000 float, $1,900) | Both caps apply to a `long_term` lot; the smaller binds: $1,900 / $3,149.80 = 60.3% [T4 on the chapters' facts]. 63% is the R21 envelope alone. Whether the float is exactly $2,000 is [NV] | about 60% |
| 4 | Sharpe row H (daily equity change, deposits removed) | ch8 3.3: 0.52, growth -3.6% | ch9 3.5: 0.55 (n = 36), while R5-3 quotes -3.6% | C5 C58: start-of-day deposit gives 0.549 and growth 0.971 (-2.9%); the other rule gives 0.515 and 0.964 (-3.6%). C3 C59: 0.52 and 0.964. C6 #17 picks 0.9639 at the 16:00 close. Never pair 0.55 with -3.6%. ch9 row H was corrected after the review (S-02) | -3.6% (Sharpe 0.52) |
| 5 | Sharpe row G | ch8: 0.085 | ch9: 0.09 | Rounding of the same C3 C58 value | 0.085 |
| 6 | PR-B overnight pairs | ch3 3.7: at most 33 (34 sessions minus 1, C2 M12) | ch8 4.3: at most 32 (C4) | C4 also says the OPRA ranges hold 34 weekdays against 33 sessions, not reconciled. 33 assumes all 34 sessions are consecutive. Not settled [NV]; both say "barely 30" | at most 32 [NV] |
| 7 | Alpha158 state group against HAR | ch9: R1-5 STUDY ("expect a null"; partly tested) | ch3: PRED-16 SKIP, "re-open if PRED-9 passes" | ch3 owns prediction and states the re-open condition; ch9 itself expects a null | SKIP now (D-16); re-open if G-079 passes |
| 8 | Turbulence lift on TSLA | ch3, ch5: 2.02 (C4 C33) | ch8, ch9: 2.03 (C5 C30) | Two refuters rebuilt it with slightly different trimming (C4: n = 32 after trimming the last 5 days). Same conclusion | about 2.0 |
| 9 | Stress sessions of OPRA on disk | ch5 CRASH-8: "30 distinct stress sessions"; ch8 BT-17: "30 stress files held" | ch6 SPRD-15: "28 usable stress files" | C2-18: 30 distinct historic sessions held. X1-5: 28 usable (2 have empty definition files; not re-checked by a refuter) | 30 held, 28 usable |
| 10 | Settled OPRA requests in 2026 | ch1 2.1: 19 requests | ch8 3.5: "49 settled cbbo-1m rows (18 in 2026)" | [V int] `databento_spend`, settled cbbo-1m by start year: 30 before 2026 + 19 in 2026 = 49. ch8's 18 is a slip. 34 unique 2026 sessions (C2 M12) | 19 |
| 11 | Window of the blind-exit measure | ch2 1.4, BUY-5: "10-13 Nov" | ch4 3.5, C1 M2 table: "10-12 Nov" | The four lots were held 10-12 Nov; the chain outage ran 10-13 Nov | lots 10-12 Nov; outage 10-13 Nov |
| 12 | TSLA path in the `long_term` week | ch2 3.1: "349 to 398" | ch7 3.1, ch8 3.2: "about 405 to 349 to about 395" | Not settled; no refuter gave the endpoint. No conclusion depends on it. After the review (S-20), ch2 says "seven sessions, 4 to 12 Nov: one fall and one rebound" | No endpoint quoted |
| 13 | Lab books that traded | ch3 3.4: 23 | ch2 3.4, ch7: 21 traded live | Not a conflict: 23 traded including 2 retired books; 21 among the 27 live books (C6 #19) | both, labelled |
| 14 | Webull orders a day | ch1 3.1: mean 11.3, max 40 (own recompute) | C2-34: mean 10.3, max 43 | Different Eastern-day rules; both far below the 390-a-day waiver line | "near 11 a day" |
| 15 | Disk use | ch1: 93%, 32 GiB free (C2, 02:20 ET) | ch1: 92%, 36 GiB free (own read, 02:36 ET) | Time drift on a live disk | 92-93% |
| 16 | 24 Dec close | ch4 2.2 and C1 C45: 13:00 close (calendar library) | Orchestrator brief: 24 Dec half day [NV] | The half day is from `pandas_market_calendars` 5.4.0; the NYSE page was not read; the 24 Dec expiry listing comes from the 13 Nov recorded book (ch4) | 13:00 close (library); NYSE page [NV] |

## (d) NOT VERIFIED, grouped

### Webull paper behaviour

- What paper does to an in-the-money long option at expiry: exercise to shares, or liquidation at the close (two Webull pages disagree; C1 C04).
- Whether a paper position can be closed during a halt (FAQ 662 covers live accounts; C1 C21).
- Multi-leg orders: net-credit sign, net tick, fill split across legs, how a combo closes, Preview of multi-leg, combo fees, the paper fill model, leg quantity above 1 lot, debit-spread buying power (C4 C58).
- Whether the venue split the 15 multi-lot exits of 18-29 Sep (C6 N1).
- Resting stop orders on options; fills in a fast market.
- The paper account's type (Cash or Margin) and option level; venue positions and buying power now; whether the float is exactly $2,000 (C4 C56).

### Webull API and terms

- Whether our key has the 300/60 s snapshot ceiling (C2 N1).
- Why request latency doubled after 2 Nov (C2 N2).
- Storage terms for recorded quotes (agreement unread); a halt or trading-status field; calendar entitlement; expired-contract option bars; tick, depth and futures endpoints.
- Whether a Mon 30 Nov expiry will be listed.

### Vendor pages and bills

- The Databento invoice and remaining credit; a per-request minimum; whether a 1-minute slice is billed by bytes or quoted at 10 times; plan tables and Plus and Unlimited prices; the scope of the 2.9% fee; sales tax (C2 N3 to N6).
- ThetaData terminal need; ORATS one chain-day per request; LiveVol, OptionMetrics and DataShop prices; Tradier live-data rules; the "design W" per-session figure (C2 N9).

### Terms and access

- Whether the Cboe CDN CSVs count as "Materials" under the Cboe terms (C2 N7).
- FRED VIXCLS terms and latency (C2 N8).
- SEC access terms; the OCC site (HTTP 403); robots for `cdn.cboe.com`.

### Exchange calendar and events

- The NYSE website calendar (only the library was used).
- The 24 Dec expiry listing; the 27 Jan 2027 earnings date; the 2 Jan 2027 deliveries date (a Saturday).
- TSLA LULD Tier 1 status; the 15-minute market-wide halt and its 15:25 cut-off.
- The investor-relations release time on 21 Oct (the 8-K acceptance time, 16:41 ET, is an upper bound).

### Install and runtime of the outside repos on Python 3.12

- qlib and FinRL installs; qlib with pandas 3 (PR #2402); quantstats with pandas 3.0.6; vectorbt with numpy 2.5.3 and numba 0.68.1 (the numpy cap); ML4T notebooks on 3.12; whether TSLA is in the ML4T AlgoSeek data.
- R4's RSI and MACD worked numbers; R3's K_eff 8.36 and DSR 0.069; the size of the FinRL fundamentals look-ahead; R2's out-of-sample flag split.
- A legal reading of the Commons Clause (not legal advice).

### Our own system

- Whether the running process (started 14 Nov 16:02) runs older code than the working tree in other places. (Verified by the stage 4 review: it already serves the 3 POST routes; a GET gives 405 on both write paths and 404 on a made-up path.)
- Postgres contents and current settings rows.
- Which process re-writes the 13 Nov partition on a closed weekend (C6 N2).
- Why the 10 Nov 08:30 mark sat $227 under the booked loss; the causes of the thin 2, 6, 9 and 12 Oct sessions; why quotes were stale on healthy days.
- Why `calibration.json` counts 49 `opening_drive` and 2 `long_term` lots (C6 N3); why `decision` has 114 rows against 145 entry orders; the 21.5% against 22.7% earn-back figures (C3 M8).
- FEC-0 build status; whether an entry requote exists (negative search only); whether `DIVERGENCES` covers R19 to R21; when `opening_drive_mode` became shadow; the cause of the other 6 impaired `long_term` lessons.
- Whether the 13 Nov capture build works on a live session; whether all 34 OPRA sessions of 2026 are in the cache; how the tape reaches `replay_tier`; transcript retention, and later edits to the W3 and M3 scripts.
- `position_price_snapshot` sessions: 7 Eastern or 8 UTC dates; the 23 Sep kill-switch denominator note; whether the dead-tables guard accepts a new table.

### Statistics and T4 arithmetic

- Disk volumes for history; the 21-session gap-fill cost; per-day storage figures; print counts for OPRA trades and TCBBO.
- The size of the candidate-thinning bias (only [SIM]); the nightly rate of 1.6 new windows; the payoff laws in C3's simulations.
- The parts of the program count of 1,034; K_eff; the macd_cross break-even (61.7% against 65.6% to 71.3%); PR-B pairs; whether PR-E's 279 sessions include the sealed year; the sds behind the PR-B and PR-D MDEs.
- "Friction of order 5% of debit" for W = 15-30 verticals; R6 pass rates under the `long_term` gate; ch4's stale-cycle counts (they use the stored bid); session counts since 2013 and 2023; the "177 lines" estimate; Sharpe rows E and F; the exact time-weighted growth (depends on the deposit rule).
- The roadmap dates in file 02 section 7 (T4 on the chapters' rates).

### Tape and research results not re-run by a refuter

- The 1- and 5-minute tape windows; the overnight-note figures; the PRD's 82% and 81%; the `exits.py` replay costs (-$54,470 and the persistence losses); gap-share percentages; p99 shock sizes.
- LEDGER T01, T05 and T10 counts; E26 (49.1%, n = 11,804); the hurdle table; H07; the I3 against X1 30-minute event multiples; the "+$3,004 modelled" on refused drive rows; X2 F13 to F16, the 4-45 DTE rows, W = 10 and W = 20; the directional shock continuation figures; the Tesla 10-K dividend sentence.

### From the stage 4 review (its section 5)

- Whether the two tunnel URLs answer from outside; whether a POST would succeed through a tunnel today. No request went to a public URL and no POST was sent.
- TSLA -10.77% on 5 Nov, and the 349-398 or 405-349-395 path: the bar `final` records the reviewer read carry no price field.
- The trip-level Sharpe 2.23, the SE 0.18, PSR 0.87 and the 0.085 return-based Sharpe.
- The 65.8% and 31.9% loss split (it needs the 1.6 M-line log); only the bucket definition was checked.
- The exact rule behind "831 refusals" (text matches give 828 or 825; the integrator also got 828).
- Whether launchd runs the 06:00 job late if the Mac sleeps at 06:00.
- Every literature figure, vendor price and repo clone; chapter text beyond the review's sweeps and its 35 spot-checked rows.

### Literature

- All effect sizes come from abstracts. Gao et al., Barbon-Buraschi and Dim et al. are secondary; de Silva et al. was not re-fetched. Kaminski-Lo, Israelov-Nielsen and Kritzman-Li are search summaries. Lo (2002), Bailey and Lopez de Prado, Harvey-Liu, Hesterberg, Holm and Benjamini-Hochberg were not re-fetched; formulas were checked against code and by simulation.

## (e) Process notes

### Stray files that agents wrote against the rules

| Agent | File | Size | Where | State now |
|---|---|---|---|---|
| I1 | `/tmp/ignore_resp_18974` (a `curl -o` body) | 194 B | /tmp | Absent [V int, 03:02 ET] |
| I3 | `I3-daily.json`, `I3-trips.json`, `I3-trips-webull.json` (derived numbers) | 560,604 B; 25,398 B; 23,495 B | scratch `er/` | Still present; scratch only |
| X1 | `/tmp/.x` (a `curl -o` body) | 204 KB | /tmp | Deleted at once by X1 |
| C2 | `/tmp/dev_null_not_used`; `er/C2-tmp-book.pkl`; `er/C2-tmp-changelog.txt`; four `er/C2-tmp-cboe-*.csv` | 169 B; 427 MB; 51 KB; 4 small files | /tmp and scratch | All absent [V int, 03:02 ET] |
| C5 | Empty probe folder `er/repos/quantstats_tmp_check` | 0 | scratch | Removed at once by C5 |
| R5 | One PDF (Lo 2002) saved by the WebFetch tool under `~/.claude/projects/.../tool-results/` | 397 KB | tool cache | Not made by hand; outside both repos |
| ch4 writer | `ch4_recompute.py`, `ch4_stale.py` | small | first in `er/F/`, then moved to `scratchpad/ch4-scratch/` | Scratch only |

In short: agents left scratch files against the rules; the ones in `/tmp` and the C2 and C5 files were deleted (absent at 03:02 ET); I3's three JSON files and the ch4 scripts remain, in scratch only. The stage 4 reviewer kept its scripts in `scratchpad/rvscripts/`.

The scratch root also holds `qs_*.py`, `tree.json` (14 Nov 23:54) and an empty `qr/` folder from earlier first-scan work; which agent wrote them is [NV]. Five repo clones sit in `er/repos/` (finrl, ml4t, qlib, quantstats, vectorbt). Nothing ran from them.

### Agents that could not write files

Two refuters, C1 and C4, could not write their reports (they ran read-only). The orchestrator saved each hand-back message as the file; the first line of each file says so. Their text is the agent's own. Per the orchestrator, these two were Opus or Sonnet agents; the files do not say which.

### Tool limits met

- No PDF renderer on the host (R5). theocc.com answered HTTP 403 (C1). The SEC host refused or was skipped for robots reasons (X1, X2; C4 made one request with the neutral header). The Databento portal needs a login (C2 N3). Some vendor pages are client-rendered shells (C2 N5). macOS has no `timeout` command (C5).
- Markets were closed, so nothing was checked on a live session.
- The bot ran during the work (pid 77432), so live counts drifted; the 13 Nov folder changed while agents read it. A pytest run (pid 26617) and a loop that rewrites `docs/audit/*.md` every 90 s (pid 57536) were seen on the host (C1 M6); neither touches money.

### What changed in the repo

- Every agent reports that it changed no repo file, setting or ledger row. ch4 notes that one read-only Python import may have written a `__pycache__` file.
- [V int, 03:02 ET] `git status` shows 53 modified and 18 untracked files. C3 saw 71 uncommitted files at about 02:00 ET, before the chapters ran, so the working-tree edits predate this work. The 3 POST routes are part of that working tree (C1 C24).
- Two untracked research files sit in the repo: `docs/research/research.md` (14 Nov 23:59, the first scan) and `docs/research/enhancement-report.md` (7,087 B, written 15 Nov 03:00 ET; the integrator did not write it and did not identify its writer [NV]).
- The integrator wrote only the four files 00 to 03 and `integrator-progress.txt` in `er/F/`, and ran read-only queries. In the fix pass it also edited chapters ch1 to ch9 in `er/F/` (scratch, not the repo).
- The stage 4 reviewer sent one local HTTP GET to 127.0.0.1:8787 on two POST paths and one made-up path. A GET cannot run a POST handler. It sent no request to a public URL. [V int, 03:47 ET] `git status` still shows 53 modified and 18 untracked files.

### Integrator checks

| Check | How | Result |
|---|---|---|
| Loop outage start | `sqlite3 -readonly`: `host_gap`, `account_snapshot` | 19 Oct 23:36:24Z (19:36 ET); 214 rows between 16:02 and 19:36 ET |
| Working-tree size | `git status --porcelain` | 53 M, 18 ?? at 03:02 ET |
| OPRA requests by year | `sqlite3 -readonly`: `databento_spend` | settled cbbo-1m: 30 before 2026, 19 in 2026 |
| Register completeness | Python `-I` over ch1-ch9 and file 01 (rerun after the review fixes) | 259 chapter IDs; 0 missing; 211 in the register; 56 in "Do not do"; 8 in both; 113 register rows (105 + 8 review rows); 59 do-not rows |
| Chapter verdicts after the fixes | Python `-I` over ch1-ch8 section 4 | 191 rows: 92 DO, 76 STUDY, 23 SKIP (unchanged); ch9 59 |
| Stage 1 and 2 source IDs | Python `-I`: every I1-I4, X1-X5, R1-R5 ID named in the raw reports, searched in ch1-ch9, 01 and 02 | 209 source IDs; 0 missing |
| Phase placement | Python `-I` over file 02 | 113 rows, each in one phase; G-016 and G-018 split by design |
| Restart plist | `plutil -p` (03:47 ET) | `StartCalendarInterval` Hour 6, Minute 0, no weekday key: every day; next Sun 15 Nov 06:00 ET |
| Helper processes | `ps` (03:47 ET) | pids 1095 (cloudflared), 12584 (ngrok), 57536 (`docs/audit` loop), 64787 (Jev sidecar), 18232 (`caffeinate -dim`), 77432 (bot) |
| Model filter on the Apply route | `grep source` in `long_term_proposal_resolution.py` | no `source` check in the code (one docstring mention only) |

## (f) Glossary

| Term | Meaning here |
|---|---|
| Window, independent window | One trade from entry fill to exit fill. Windows are kept only if each starts at or after the end of the last kept one (`learning/shadow.py:1341`). Overlapping trades count once. |
| Session | One regular trading day, 09:30 to 16:00 ET. |
| Floor of 30 | CLAUDE.md section 5: nothing adapts and no statistic is a finding below 30 independent observations. |
| Tier W, D, O, T, M | W Webull real time (from 28 Sep); D Cboe 15-minute delayed (16-28 Sep); O OPRA history bought from Databento; T the TSLA 1-minute tape (2018-2026); M modelled prices. Never blended. |
| T1, T2, T3, T4 | Evidence tiers: own data, primary source, secondary source, reasoning. |
| SURVIVED, CHANGED, NEW, DROPPED | What the challenge did to a stage-1 or stage-2 claim. |
| CONFIRMED, PARTLY, REFUTED, UNVERIFIABLE | A refuter's verdict on one claim. |
| DO, STUDY, SKIP | Build or fix; measure or decide first; do not do. |
| act, shadow | `act`: the strategy may place paper orders. `shadow`: it is computed and recorded but sends no order. Only `long_term` is `act` today. |
| R3, R6, R9, R15, R17, R21 | Risk rules: spread and open interest; the cost gate; chain age at entry (300 s); exposure cap; the event blackout; the `long_term` $2,000 envelope. |
| Exit-visible share | The share of cycles in which a held lot had a printed bid at most 30 s old, so the `long_term` exit could act. |
| Must-fill | An exit reason offered deeper under the bid (6 ticks, not 3) because it must fill. |
| L0 to L4 | The capability ladder. L0 blocks every order; L2 is close-only. |
| Wilson bound | A confidence bound for a win rate. |
| False KEEP | A gate passes a candidate whose true mean is zero. |
| MDE | Minimum detectable effect: the smallest edge a test can see at its n. |
| K, program K | The number of hypotheses tested, which sets the bar (z = 3.73 at K = 523). |
| PBO, DSR | Probability of backtest overfitting; deflated Sharpe ratio. At our n both are reports, never gates. |
| Holm, BHY | Corrections for many tests at once. |
| HAR-RV | A forecast of the size of the next move from past realised volatility. |
| MAE, MFE | Maximum adverse and favourable excursion of a held lot. |
| OPRA, cbbo-1m, `get_cost` | The US options quote feed; Databento's 1-minute best bid and offer; the free price-quote call before a purchase. |
| As-of read | Reading only what was known at the decision instant. |
| Design effect | How much overlap inflates a raw count (Lab books 2.17). |
| S4 | The short-premium multi-leg shadow arm (`_run_vrp_shadow`). |
| Tunnel | A program (cloudflared, ngrok) that makes a local web page reachable from the public internet. |

## (g) Stage 4 review

### What the reviewer did

An independent Opus reviewer read files 00 to 03 and the nine chapters on Sun 15 Nov, 03:28 to 03:45 ET. It worked read-only: `sqlite3 -readonly`, Python `-I`, `git status`, `ps`, `lsof`, `plutil`, and one local HTTP GET to 127.0.0.1:8787 on two POST paths and one made-up path. It sent nothing to a public URL and changed no repo file. Its report is `er/F/review.md`.

- It recomputed 40 numbers: 38 match exactly; 2 differ by store drift or match rule (N-02: 828 against 831 refusals; N-03: 6,368,836 against 6,368,857 book rows).
- It spot-checked 35 register rows against the chapters: 35 agree. It confirmed 259 IDs, 0 lost, and the roadmap phase counts.
- Verdict: SHIP AFTER FIXES. 5 MUST-FIX, 23 SHOULD-FIX, 8 NICE.
- The orchestrator confirmed the tunnel and route facts read-only. The integrator rechecked the restart plist with `plutil` at 03:47 ET: `StartCalendarInterval` Hour 6, Minute 0, no weekday key.

### The 5 MUST-FIX items and their fixes

| ID | Defect | Fix applied |
|---|---|---|
| R-01 | The package said the 3 POST routes "go live at the next 06:00 restart". They are live now. | 00 s1, CHECK 1-2, s5.1, s5.3, s6; 01 G-002; 02 Phase 0 and Q2; ch4 2.6, SELL-21, s7, Q7, s10; ch7 table; ch8 s10; 03 (d) moved to verified |
| R-02 | The restart was dated Mon 16 Nov. It runs every day; the next is Sun 15 Nov 06:00 ET. | 00 CHECK 2; 01 G-002, G-109; 02 rule 3, Phase 0, Q2; ch4 2.6, SELL-21, s7, Q7 |
| R-03 | Two public tunnels and no login make the 127.0.0.1 bind useless; G-002 said "Low" risk. | 00 CHECK 1 and the box; new row G-106 (P0); G-002 risk "High while a tunnel runs"; 02 Phase 0 and Q2a; ch4 SELL-21 |
| R-04 | G-021 covered only the nightly auto-apply; the live Apply route can apply a model-sourced `long_term` value. | G-021 widened to every apply path, moved to P0, new guard name; 00 s3.6; 02 Phase 1B; ch7 table, model-path row, LEARN-3 |
| R-05 | "`long_term` holds for weeks; 30 windows need about 120 weeks" was wrong: real lots lasted 0.1 to 69.4 hours. | 00 s3.9 and s6; 01 G-073; 02 Phase 4 G-073 and the s7 calendar; ch1 3.5 and DATA-7; ch8 3.5 and BT-16 |

### The SHOULD-FIX and NICE items

| ID | Fix applied |
|---|---|
| S-01 | Outage start 19:36 ET in ch4 2.6, ch6 SPRD-4, ch8 3.5 |
| S-02 | ch9 row H: 0.52 with -3.6%; 0.55 only with -2.9% |
| S-03 | 00 s1: "No tested direction signal covered its cost" |
| S-04 | 00 s1, s3.3; ch3 s1 and PRED-5: HAR beat an intraday-RV baseline, similar to but not the bot's window |
| S-05 | 00 s1, s3.8; 02 Phase 0 G-004: "host absent (asleep, logged out) or venue halted" |
| S-06 | 00 s1: "could recover up to that share" |
| S-07 | 00 CHECK 5; 02 Phase 0: rehearse with `--dry-run` |
| S-08 | 00 CHECK 5; 02 Phase 0: start by 14:00 (11:00 half day); app fallback after 15:00; reconcile |
| S-09 | 00 CHECK 4; 02 Phase 0: the exact `config_sync --set` command |
| S-10 | 00 CHECK 2; 01 G-002; 02 G-002 and G-109: never revert the whole tree |
| S-11 | 00 CHECK 11; 01 G-024, G-025; 02 Phase 0, 1A, Q25: decide before Tue 29 Dec 2026 and Wed 13 Jan 2027 |
| S-12 | 00 s3.1; ch2 BUY-12: no `long_term` entry rule checks the 3-day lead |
| S-13 | 00 s3.5; 01 D-39: 4.2 to 6.4 times (X2 up to 7.5) |
| S-14 | 02 rule 5; 01 header: CLAUDE.md s5 sets 30; the 9 Nov decision allows 5 for shadow promotion |
| S-15 | 01 G-018; 02 Phase 1A: the parser part can change a pick |
| S-16 | 01 G-023; 02 Phase 4 and Q26: 0 lots open; previews on a closed day; fill test in session |
| S-17 | 01 G-057; 02 Phase 4: Saturday probe, stop at the first 429, recheck before Monday |
| S-18 | 00 s3: a source ID after each fact |
| S-19 | 00: a 5-line plain box at the top; glossary link |
| S-20 | ch2 s1: "seven sessions, 4 to 12 Nov: one fall and one rebound" |
| S-21 | ch8 3.5: 44 folders, 31 sessions with in-session snapshots |
| S-22 | 03 (d): the POST-route item moved to verified |
| S-23 | 00 s2: CHECK reordered (tunnels, restart, venue, lever, manual close first) |
| N-01 | 00 s1: one-sided sign-flip p 0.078 (7 sessions) |
| N-02 | 00 s3.6: about 830 refusals, with the match rule |
| N-03 | 00 s3.8: about 6.37 million rows |
| N-04 | 00 s1 and box: without `long_term`, the other 67 trips lost -$458.57 |
| N-05 | 00 s3.6: about 1% at today's live win rates |
| N-06 | 01 G-013; 02 Phase 1B: copy, then truncate the log in place |
| N-07 | 01 G-084 verdict written "STUDY; then DO" and counted as split |
| N-08 | Long sentences split into lists or tables: ch1 2.4, ch4 2.4, 2.6, 2.7, 3.6, ch5 CRASH-24, ch6 3.1, 3.3, ch8 s9, 00 s5.2, 03 (b) |

### New register rows from the review's missing areas

| Row | Area | Priority | Phase |
|---|---|---|---|
| G-106 | Authentication and CSRF before any write route; no write route while a tunnel runs | P0 | 0 |
| G-107 | Push alerts for loop death, host sleep, chain refusals, blind lots | P1 | 1B |
| G-108 | Ledger-against-venue reconciliation (order 88ca40fa has no terminal event) | P1 | 1B |
| G-109 | Change control for the live working tree | P1 | 0 |
| G-110 | Backup of the Postgres settings rows | P1 | 1B |
| G-111 | Owner list for helper processes | P3 | 4 |
| G-112 | Host clock-sync check | P3 | 1B |
| G-113 | A dated plan for the first usable backtest result (02 s7 states what decides the date) | P1 | 2 |
