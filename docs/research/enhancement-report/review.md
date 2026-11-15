# Stage 4 review of the enhancement package

Reviewer: independent stage 4 reviewer. Date: Sunday 15 Nov 2026, 03:28 to 03:45 ET (clock read with `date`). Markets closed.
Scope: files 00 to 03 and ch1 to ch9 in `er/F/`, checked against C1 to C6, the ledger, the code and the host.
Method: read-only. `sqlite3 -readonly`, Python `-I` with `mode=ro`, `git status`, `ps`, `lsof`, `plutil`. One local HTTP GET to 127.0.0.1:8787 on two POST paths and one made-up path (a GET cannot run a POST handler). No request to any public URL. No repo file changed. Scratch scripts are in `scratchpad/rvscripts/`.

## 1 Verdict

1. **SHIP AFTER FIXES.** The numbers are mostly right. I recomputed 40 numbers. 38 match exactly. 2 differ by store drift or match rule (N-02, N-03).
2. **5 MUST-FIX items.** Three are about the dashboard write routes: they are live now, they are reachable through two public tunnels with no login, and the next restart is today (Sunday) 06:00 ET, not Monday.
3. One MUST-FIX is a model-boundary gap: the new `long_term` Apply route can write a model-sourced number to a live setting. G-021 does not cover it.
4. One MUST-FIX is a wrong headline: "`long_term` holds for weeks; 30 windows need about 120 weeks". Real lots lasted 0.1 to 69.4 hours.
5. Also 23 SHOULD-FIX and 8 NICE items. The register, roadmap and chapter IDs are consistent (259 IDs, 0 lost).

## 2 Defect table

Severity: MUST-FIX = wrong safety or money advice, or a wrong headline the operator will act on. SHOULD-FIX = wrong or stale detail, weak gate, or missing step. NICE = wording.

| ID | Task | File and place | What is wrong | Evidence | Severity | Corrected text or action |
|---|---|---|---|---|---|---|
| R-01 | E, A | 00 s1 line 16; 00 s2 CHECK 2; 00 s5.1 line 221 ("All are latent"); 01 G-002 ("routes only in the working tree", "not a bypass today"); 02 Phase 0 G-002 row and Q2; ch4 lines 73, 186, 220, 237; 03 (d) "Our own system" NV item | The package says the 3 POST routes "go live at the next 06:00 restart". They are **live now**. The running process (pid 77432, started Sat 14 Nov 16:02 ET) already serves them. | `curl` GET `http://127.0.0.1:8787/api/manual_close/TSLA000000C00000000/request` = **405**; GET `.../api/long_term/council_proposals/x/apply` = **405**; GET `.../api/route_that_does_not_exist_xyz` = **404**. 405 means "route exists, other method". Routes at `api.py:12822, 12832, 12838`; `git show HEAD:src/tbot/web/api.py` has 0 `@app.post` | MUST-FIX | 00 line 16: "Three dashboard POST routes are live now on the running process (verified 15 Nov, before 03:43 ET). They are not committed, and CLAUDE.md section 7 does not list them." Move the 03 NV item to "verified". Change "not a bypass today" to "live; exposure is latent only because 0 lots are open and 0 proposals are 'proposed'". |
| R-02 | E | 00 s2 CHECK 2 "Before Mon 16 Nov 06:00"; 01 G-002 gate "Before the 06:00 restart, Mon 16 Nov"; 02 Phase 0 G-002 and Q2 "Mon 16 Nov 06:00"; ch4:73 "go live Mon 16 Nov 06:00"; ch4:186 "Before 06:00 Mon"; ch4:237 | The restart job runs **every day**, weekends included. The next restart is **Sun 15 Nov 06:00 ET**. It loads the files changed after 16:02 Sat (for example `api.py` 23:54, `app.py` 23:51). | `plutil -p ~/Library/LaunchAgents/ai.wybe.tbot.morning-restart.plist`: `StartCalendarInterval` = Hour 6, Minute 0, no Weekday key. Boot log line `2026-11-14 06:00:43 ET INFO macd_rsi ON...` (a Saturday restart). `stat`: api.py 2026-11-14 23:54:56, app.py 23:51:10 | MUST-FIX | "A launchd job restarts the bot at 06:00 ET every day, weekends included. The next restart is Sun 15 Nov 06:00 ET. It will load every edit made since the 16:02 ET Saturday start." Put this item first in CHECK. |
| R-03 | E, C | 01 G-002 evidence "server binds 127.0.0.1" and risk "Low"; ch4:186 "a test whitelist, not a bypass today (127.0.0.1)"; no CHECK item; no register row | Two public tunnels forward to the dashboard port. The dashboard has no login. So the 127.0.0.1 bind gives no protection. Anyone with a tunnel URL can POST a sell request for a held lot, or apply a `long_term` setting. The package itself says in G-052 "the page is reachable by a public tunnel", which contradicts G-002. | `ps`: pid 1095 `cloudflared tunnel --url http://localhost:8787` (since Sat 7 Nov 19:48); pid 12584 `ngrok http 8787` (since Fri 6 Nov 09:17). `api.py:4414` "This page is served through a public tunnel with no authentication of its own"; `api.py:194` "No Host allow-list on purpose"; no auth or origin check in `_resolve_manual_close_request` (api.py:8295) or `_resolve_long_term_proposal` (api.py:8233) | MUST-FIX | New CHECK item 1: "Two public tunnels (cloudflared, ngrok) expose the dashboard with no login, and the dashboard now has 3 write routes. Before Mon 16 Nov 09:30 ET: stop both tunnels, or remove the 3 routes. Do not hold a `long_term` lot while both are true." New register row (P0, Interface/Security): "Authentication and CSRF protection before any write route; or no write route while a tunnel runs." Fix G-002 evidence and risk. |
| R-04 | D, E | 00 s3.6 "A dormant path lets a model-sourced number reach a live setting. No order can change today (all three are shadow)"; 01 G-021 ("Refuse auto-apply of any `source='model'` proposal"); 02 Phase 1B G-021; ch7 LEARN-3 | G-021 closes only the nightly auto-apply. A second apply path exists: the dashboard Apply route for `long_term`, the one strategy that places paper orders. It applies any `status='proposed'` row and never reads `source`. The nudge module says a model may propose `long_term` stop, target and DTE values. So a model-sourced stop fraction can reach `long_term` with one click, from a public URL (R-03). CLAUDE.md s3 says no model field may originate a threshold. | `src/tbot/learning/long_term_proposal_resolution.py:153-191` (checks key, status, staleness; no `source` check); `src/tbot/learning/model_proposed_nudges.py:69-76` ("A model MAY propose a nudge for one of `long_term`'s own three tunable keys (`long_term_stop_fraction`, `long_term_take_profit_fraction`, `long_term_target_dte`)"); `api.py:12822` | MUST-FIX | G-021: "Refuse any `source='model'` proposal on every apply path: the nightly auto-apply and the dashboard Apply route. Guard `test_a_model_sourced_proposal_is_never_applied_by_any_path`." 00 s3.6: "A dormant path lets a model-sourced number reach a live setting, including `long_term`, which places paper orders. Today no caller writes such a row." |
| R-05 | A, F | 00 s3.9 "Most important gap: `long_term` holds for weeks. 30 windows need about 120 weeks forward. Bought history is the only fast route." | Real `long_term` lots did not hold for weeks. The 12 trips lasted 0.1 to 69.4 hours. The roadmap's own row 1 says 30 windows need about 14 trading days at today's rate. The headline drives a $55 to $81 purchase on a false premise. | My query (RULE W FIFO on 158 Webull fills): `long_term` hold hours = 0.1, 0.1, 0.1, 0.7, 2.8, 2.9, 4.9, 5.0, 23.1, 23.8, 23.8, 69.4. 02 s7 row 1: "14 trading days: about Fri 4 Dec". C1 M1: "All 12 real lots left the band within 3 trading days" | MUST-FIX | "The design allows holds up to 45 days. Real lots lasted 0.1 to 69 hours, because the +15% and -20% exits hit fast. At today's rate, 30 windows take about 14 trading days, all in one regime. Bought history is the fast route only for month-long holds or for a second regime." |
| S-01 | A | ch4-sell.md:73; ch6-spreads.md:180; ch8-backtest.md:93 | Stale loop-outage start "19 Oct 16:02 ET". File 03 conflict 1 settles it as 19:36 ET, but the three chapters were not changed. | `host_gap.start_utc` = 2026-10-19T23:36:24Z = 19:36 EDT; `account_snapshot` has 214 rows from 20:02Z to 23:36Z on 19 Oct and 0 rows from 23:37Z on 19 Oct to 16:59Z on 22 Oct | SHOULD-FIX | "Loop down 19 Oct 19:36 ET to 22 Oct 13:00 ET (battery at 1%)." |
| S-02 | A, G | ch9-repos.md:160 (row H "36, 0.55") beside ch9:144 ("-3.6%") | File 03 conflict 4 says "Never pair 0.55 with -3.6%". ch9 still does. | C5 C58 (0.549 goes with 0.971); C3 C59 and C6 F4 (0.52 goes with 0.964) | SHOULD-FIX | Row H: "0.52 (16:00 close, deposit on its effective date), growth 0.964 (-3.6%), 37 sessions". |
| S-03 | F | 00 s1 line 14 "Direction cannot be predicted at a size that pays the cost" | Overclaim. The evidence is that no tested signal covered its cost. ch3 states it right. | ch3-predict.md:9 "No direction signal on TSLA has covered its cost at any horizon we tested" | SHOULD-FIX | "No tested direction signal covered its cost: 0 of 11 survived on 1,173 sessions." |
| S-04 | A, F | 00 s1 line 14 and s3.3 "HAR-RV beats the 21-day window"; ch3:10; ch3:150 "The bot's one volatility judgement uses the window HAR beat" | C4 C41 (PARTLY): HAR beat a 21-session mean of 5-minute intraday RV. The bot uses a 21-day close-to-close stdev. ch3:150 contradicts its own CHANGED cell. | C4 C41; `volatility.py:332, 406` per C4 | SHOULD-FIX | "HAR-RV beats a 21-session intraday-RV baseline (Holm p 0.0008, n=1,172). That baseline is similar to, not the same as, the bot's 21-day close-to-close window." Delete the last sentence of ch3:150 or reverse it. |
| S-05 | F | 00 s1 line 16 "Host sleep caused 65.8% of lost option-book minutes"; 02 Phase 0 G-004 "65.8% ... came from host absence" | The 65.8% bucket is "bot absent, asleep or halted (fewer than 135 cycles)". It includes VENUE HALTED days (2 and 12 Oct) and a macOS logout (9 Oct). | C2 s2.5 table and loss split | SHOULD-FIX | "Host absent (asleep, logged out) or venue halted: 65.8% of lost minutes." |
| S-06 | F | 00 s1 line 18 "A chain time-budget fix addresses 31.9% of lost minutes" | Overclaim. 31.9% is the share lost to chain refusals; a fix may recover part of it. | C2 s2.5; C2-11 | SHOULD-FIX | "Chain refusals caused 31.9% of lost minutes; a time-budget fix could recover up to that share." |
| S-07 | E, G | 00 s2 CHECK 3 "Rehearse once on a paper lot" | ch4:186 says "Rehearse once with `--dry-run`". A live rehearsal sells a real `long_term` lot early and puts a manual exit into the record that the 30-window rule will grade. | `src/tbot/ops/manual_close.py:187` has `--dry-run`; ch4-sell.md:186 | SHOULD-FIX | "Rehearse once now: `python -m tbot.ops.manual_close SYMBOL --dry-run`." |
| S-08 | E | 00 s2 CHECK 3 | No fallback. A manual close needs a quote (C1 M1 table). On 10-13 Nov the chain refused 80-92% of in-session cycles. | C1 M1 "a quote must exist"; C3 C35 refusal counts | SHOULD-FIX | Add: "Start by 14:00 ET (11:00 on a half day). If no fill by 15:00, close the lot in the Webull app, then reconcile the ledger before the next restart." |
| S-09 | E | 00 s2 CHECK 4; 02 check 4 | No command is given. The CLI value is JSON, so a bare `shadow` is refused. | `src/tbot/storage/config_sync.py:1209-1212` ("Each VALUE is JSON ... text needs its quotes") | SHOULD-FIX | "Command: `python -m tbot.storage.config_sync --set 'long_term_mode=\"shadow\"'`. It takes effect on the next cycle, no restart." (I confirmed that shadow keeps exits: `engine.py:2360-2369` says exit orders never reach the tier gate.) |
| S-10 | E | 00 s2 CHECK 2 "Decide: commit or revert the working tree" | A whole-tree revert discards 53 modified and 18 untracked files. That is not reversible. The exposure is 3 routes, not the tree. | `git status --porcelain`: 53 `M`, 18 `??` (15 Nov, before 03:43 ET) | SHOULD-FIX | "Do not revert the whole tree. Copy it first. Then either commit it through the merge gate, or remove only the 3 routes and the widened guard test." |
| S-11 | E | 00 s2 CHECK 10 "By when: Early January 2027"; 01 G-024 gate "Dates confirmed in January 2027" | The `long_term` event flatten reads the 2 Jan 2027 entry and acts from Wed 30 Dec 2026 (3 calendar days before). A date change must land before 30 Dec. | `src/tbot/paper_trading/risk/long_term_exits.py:158-171`; `src/tbot/data/events.py:532` (2027-01-02 09:01) and comment 278-288 | SHOULD-FIX | "Deliveries entry: decide before Tue 29 Dec 2026. Earnings entry (27 Jan): before Wed 13 Jan 2027." |
| S-12 | A, F | 00 s3.1 "No entry rule reads the event date"; ch2 BUY-12 "no entry code reads the event date" | False as written. R17 reads event dates for entries (earnings window; deliveries 30-minute window). The real gap is narrower. | `src/tbot/risk/rules.py:1209-1222`; `src/tbot/data/events.py:415-416` | SHOULD-FIX | "No `long_term` entry rule checks the 3-day event-flatten lead (R17 blocks deliveries for only 30 minutes)." |
| S-13 | A | 00 s3.5 "4.2 to 7.5 times"; 01 D-39 | Mixes C4's low end with X2's unverified high end. C4 measured 4.2, 4.4, 4.4 and 6.4. | C4 C49; ch2:159 already says "X2 4.8-7.5; C4 4.2-6.4" | SHOULD-FIX | "4.2 to 6.4 times (C4; X2 reported up to 7.5)". |
| S-14 | D | 02 s0 rule 5 "Nothing adapts below 30 independent windows over 15 sessions" | Stated as a standing rule. CLAUDE.md s5 records the operator's live 5-trade auto-promotion floor (9 Nov) and a 20-trade proposal floor. The package must not present its recommendation as the rule in force. | CLAUDE.md s5 SHADOW-AUTO-PROMOTE and TRADE-LEARNING-LOOP entries | SHOULD-FIX | "CLAUDE.md s5 sets 30. The operator's 9 Nov decision allows 5 for shadow promotion. G-041 asks him to choose. Until then, this plan uses 30 windows over 15 sessions for every new gate." |
| S-15 | D | 01 G-018; 02 Phase 1B G-018 | Phase 1B is "changes no decision", but the G-018 parser part feeds the contract picker. | 01 G-018 risk cell; C2 M11 (`webull_quotes.py:1389-1394`) | SHOULD-FIX | Move the parser part to Phase 1A, or add: "can change a pick when a vendor greek is missing (0.00% of rows today)". |
| S-16 | D | 01 G-023; 02 Phase 4 G-023 and Q26 "Any closed day" | The probe stops the bot. If a `long_term` lot is held, its exits stop too. A fill test needs market hours; a closed day allows only previews. | C1 M1 (exit paths need the loop); Webull order rules | SHOULD-FIX | Gate: "0 lots open. Previews on a closed day. The 1-lot fill test in a session, bot stopped, 0 lots open." |
| S-17 | D | 01 G-057 gate "Operator decides the constant" | The probe itself can cause a temporary IP block (vendor warning). A block that lasts into a session stops the chain and every exit. | C2-27 ("repeated 429 may bring a temporary IP block") | SHOULD-FIX | Gate: "Saturday only, 0 lots open, stop at the first 429, recheck access before Monday." |
| S-18 | F | 00 s3.1 to s3.9 tables | Most rows have no source ID (for example "Seven of eight real-time stops overshot ... (one by 8.8)", "20.4% of quotes were stale on 5 Nov"). The header only links chapters. | 00 lines 51-189 | SHOULD-FIX | Add the ID after each fact, as section 1 does (for example "(ch4 3.4; C4 M2)"). |
| S-19 | F | 00 s1 lines 11-20 | Hard for a non-specialist: "independent windows", "sign-flip p", "uncorrected t", "time-weighted return", "unit", "HAR", "gated subset", "fresh bid" have no plain meaning on the page. The glossary is in file 03. | 00 lines 11-20 | SHOULD-FIX | Add a 5-line box first: what the bot did, what lost, what made money, what is unsafe now, what to do today. Link the glossary. |
| S-20 | A | ch2-buy.md:10 "It is one trending week (TSLA 349 to 398)" | 7 sessions over two calendar weeks: one fall and one rebound. File 03 conflict 12 left the chapter unchanged. | C3 C66 ("spot 405 to 349 to 395"); my query: close dates 4, 5, 6, 9, 10, 11, 12 Nov | SHOULD-FIX | "Seven sessions, 4 to 12 Nov: one fall and one rebound of TSLA." |
| S-21 | A | ch8-backtest.md:96 "44 sessions, mostly thin" | 44 is the folder count, not sessions. | C6 H7 (40 weekdays + 4 weekend folders; 1 session at 390) | SHOULD-FIX | "44 folders (40 weekdays, 4 weekend); 31 sessions with in-session Webull snapshots." |
| S-22 | E | 03 (d) "Whether the running process ... already serves the POST routes" | Now settled (R-01). | GET 405 | SHOULD-FIX | Move to the verified list. |
| S-23 | E | 00 s2 CHECK list order | The time-critical items (R-02 restart today; R-03 tunnels) are not first. Item 1 (Webull app check) can wait to Monday 09:30. | R-02, R-03 | SHOULD-FIX | Order: (1) tunnels and routes (R-03), (2) restart today 06:00 (R-02), (3) venue check, (4) `mode=shadow` lever, then the rest. |
| N-01 | F | 00 s1 line 11 "Session sign-flip p is 0.078" | It is one-sided. | C3 C66; my enumeration of 7 session sums = 0.078125 | NICE | "one-sided sign-flip p 0.078 (7 sessions)". |
| N-02 | B | 00 s3.6 "831 refusals" | My text match gives 828. | `select count(*) from rejection where detail like '%opening drive''s 0.19 is below%'` = 828 (29 Oct 14:40Z to 13 Nov 17:37Z) | NICE | "about 830 refusals" and name the match rule. |
| N-03 | B | 00 s3.8 "6,368,857 rows" | Moving. Now 6,368,836 by file metadata (the weekend writer rewrote a 13 Nov file). | pyarrow metadata over 383 files | NICE | "about 6.37 million rows (the count moves on weekends; see CHECK 12)". |
| N-04 | F | 00 s1 line 11 "All the profit comes from `long_term`" | `mean_reversion` (+$228.67) and `macd_rsi` (+$5.88) also made money. | My query per strategy | NICE | "Without `long_term`, the other 67 trips lost -$458.57." |
| N-05 | F | 00 s3.6 "34% for a ladder-shaped payoff" | C3 says the 34% case is the worst case; at live win rates it is about 1%. | C3 C01, C03 | NICE | Add "(about 1% at today's live win rates)". |
| N-06 | D | 01 G-013 "rotate the 209 MB log" | launchd holds `tbot.err.log` open; a move keeps writes going to the moved file. | `ai.wybe.tbot.plist` StandardErrorPath | NICE | "Copy, then truncate in place." |
| N-07 | G | 01 s3.1 "P2 split verdicts: 2" | G-084 reads "STUDY, then DO"; that may be a third. | 01 line 101 | NICE | State the rule, or count 3. |
| N-08 | H | Style, 10 worst (word counts): ch1-data.md:75 (82); 03:83 (72); ch6-spreads.md:93 (66); ch6:148 (63); 00:225 (63); ch5-crash.md:160 (60); ch4-sell.md:140 (56); ch8-backtest.md:215 (54); ch4:78 (52); ch4:65 (50) | Each packs 5 to 10 facts into one sentence with semicolons. ASD-STE100 wants about 20 words or fewer. | My sentence-length scan | NICE | Split each into a numbered list or a 2-column table, one fact per line. |

## 3 Missing areas (task C)

Coverage of the operator's list is good: buying (ch2), selling (ch4), predicting (ch3), crashes (ch5), spreads in both meanings (ch6: multi-leg and bid-ask), self-learning (ch7), backtesting (ch8), data stored and data needed with costs (ch1), comparison with our code (every chapter has a "how it works today" section with file:line), and the five repos (ch9). The gaps below are areas a strong reviewer expects that nobody raised, or raised without a register row.

| Area | Why it matters here | Evidence | Severity |
|---|---|---|---|
| Dashboard security and credentials | Two public tunnels, no login, and 3 write routes live (R-01, R-03). The code also notes that the lock record can carry a key in its command line. No chapter has a security section. | `ps` (pids 1095, 12584); `api.py:194, 3176-3183, 4414` | MUST (covered by R-03) |
| Monitoring and push alerts | Every proposed signal (G-004 banner, G-005 report) lives on the dashboard. Nothing tells the operator when the loop dies, the host sleeps, the chain refuses, or a lot is blind. The 19 Oct outage ran 65.4 h unseen. | `host_gap` row 1; no alert code named in any chapter | SHOULD |
| Ledger against venue reconciliation | The only total check is internal (the account replays the same fills, C6 B2). No item compares fills, positions and cash with Webull's own records. One order (88ca40fa, 7 Oct) has no terminal event. | C6 B2; C1 M6 | SHOULD |
| Change control on the live tree | 53 modified and 18 untracked files run live with no merge gate (no ruff, no full suite, no verifier). The package treats it as a CLAUDE.md text question only. | `git status`; CLAUDE.md Working practice | SHOULD |
| Backup of the settings table | G-006 lists SQLite, parquet, bars, journals and JSON. The live settings (`bot_config`) are in Postgres and are not one of the 14 mirrored tables. A lost Postgres means every override reverts to defaults. | C2-19 (`config_table.py:985`) | SHOULD |
| Unsupervised helper processes on the bot host | A loop from 24 Sep (pid 57536) rewrites `docs/audit` every 90 s; the Jev sidecar, two tunnels and `caffeinate` run with no owner list. | `ps`; C1 M6 | NICE |
| Clock sync | Every rule depends on Eastern time; no check that the host clock is synced. | none found | NICE |
| "When can I run my first backtest?" | The operator's first words were about backtesting. ch8 gives the build order, but no date for the first usable result (G-056 is size L). | 02 s7 has no G-056 row | NICE |

Execution quality, sizing and risk budget, paper against live, disaster recovery (backups), cycle performance and CLAUDE.md drift are covered (G-077, G-059, G-084; G-061, G-067, D-14; G-003, G-023, G-105; G-006; G-046; G-008).

## 4 Checked and found correct

Recomputed by me, read-only, on `~/.trading-bot/tbot.sqlite3` at 03:30 to 03:45 ET unless stated. RULE W = FIFO per contract over the 158 Webull fills (as C6).

| # | Claim in the package | My result |
|---|---|---|
| 1 | 79 Webull round trips, 15 Sep to 12 Nov, 0 open lots | 79; first 2026-09-15, last 2026-11-12; 0 open |
| 2 | Net +$1,149.80 after $9.20 fees | +1,149.7995; fees 9.2005 |
| 3 | `long_term` 12 trips, +$1,608.37, 9 wins | 12, +1,608.37, 9 |
| 4 | 9 independent windows, 7 close sessions, 6 entry days | 9; 7 (4, 5, 6, 9, 10, 11, 12 Nov); 6 |
| 5 | Session sign-flip p 0.078 | 0.078125 (one-sided, 7 session sums) |
| 6 | `long_term` t about 2.0 on windows | 2.000 (9 windows); 2.253 on trips |
| 7 | `opening_drive` 62 trips, -$693.12, 15 wins, fees $7.12 | 62, -693.12, 15, 7.1212 |
| 8 | 35 windows = 14 delayed + 21 real-time; t -1.91; -2.08 real-time | 35; 14 (t -0.673) + 21 (t -2.081); t -1.912 |
| 9 | Shared ladder 67 trips -$458.57 | 62+4+1 = 67; -693.12 + 228.67 + 5.88 = -458.57 |
| 10 | Exit cells: time 26 / -$444.04 / 1 win; stop 10 / -$361.00; `long_term_stop` 3 / -$545.39; `long_term_target` 9 / +$2,153.76 | all match |
| 11 | Seven of eight real-time stops overshot 1.4 to 2.7 points, one by 8.8 | 2.7, 2.5, 2.1, 1.9, 8.8, 1.4, 1.7, 2.4 |
| 12 | Entry spread $18.33 (`long_term`) vs $2.76 (drive) | 0.1833 and 0.0276 a share |
| 13 | Entry fill 67% / 77% since 28 Sep | 12 of 18; 36 of 47 |
| 14 | 3 `long_term` lots bought 12 Nov | 3 |
| 15 | Exit-visible share 7%, 17%, 16%, 21%; oldest 3,512 s | 24/334, 51/296, 48/294, 37/176; max age 3,512 s |
| 16 | Per-session Sharpe 0.20 on 23 sessions | 0.201 (mean $49.99, sd $249.25) |
| 17 | Money +$1,078 net of $1,000 deposits | 3,149.80 - 1,071.61 - 1,000 = 1,078.19 |
| 18 | Time-weighted return -3.6% | 0.9639 over 37 sessions (16:00 close, deposit on effective date) |
| 19 | Max drawdown $708.48 | 708.48 (close order) |
| 20 | 10 Nov: -$728.50 at 08:30 ET, -$587.50 at 09:30 ET; peak $2,325.50 | 13:30Z -728.5; 14:30Z -587.5; peak 2,325.4995 at 14:57Z on 9 Nov |
| 21 | Equity $3,149.80, buying power $2,000, `position` 0 rows | 3,149.7995; 2,000.0; 0 |
| 22 | Deposits $520.25 (14 Oct) and $479.75 (4 Nov) | 52,025 and 47,975 cents |
| 23 | Lab 547 closes, -$15,265.66, 29 books, 23 traded | 547; -15,265.66; 29; 23 |
| 24 | -$10,619.15 without the 4 subset books; retired books -$2,734.22 on 133 closes | -10,619.15; -2,734.22 on 133 |
| 25 | Tuner 9 rows, all "insufficient"; candidates 0; auto-promotions 0; model books 0 | 9 insufficient; 0; 0; 0 |
| 26 | 6,462 of 13,650 in-session snapshots (47.3%); 13 sessions at 300+; 30, 81, 71, 32 on 10-13 Nov | 6,462 (47.34%); 13; 30, 81, 71, 32 (`chain_summary`, webull, 09:30-15:59 ET) |
| 27 | `host_gap` 29 rows, 42.2 in-session h, 65.4 h max, start 19:36 ET; 24 of 26 asleep gaps lid closed on battery | 29; 42.22; 65.4; 23:36:24Z; 24 of 26 |
| 28 | 214 snapshot rows 16:02-19:36 ET on 19 Oct | 214 |
| 29 | Databento guard $33.00 | 32.9959 by the guard formula |
| 30 | 57 tables, 262 MB, 44 folders | 57; 262,262,784 B; 44 |
| 31 | Feature rows 66 / 74 / 0; `shadow_prediction` 1,243; S4 56 rows on 7 dates; `position_price_snapshot` 2,319 rows on 14 lots; `manual_close_request` 0 | all match |
| 32 | Working tree 53 modified + 18 untracked; data disk 92-93% | 53 + 18; 92%, 36 GiB free |
| 33 | W3 and M3 code survives in two transcripts; 0 of 305 research notes in git | both files present (1,885,439 B and 1,555,271 B); `git ls-files docs/audit/research` = 0; 305 files |
| 34 | Challenge totals 382 = 270 + 79 + 19 + 14 | sums of C1-C6 headers match |
| 35 | Register: 105 rows, 211 IDs; do-not 59 rows, 56 IDs; 8 in both; 259 total | 105, 211, 59, 56, 8, 259 |
| 36 | Roadmap: Phase 0 5, Phase 1 4 + 32, Phase 2 11, Phase 3 23, Phase 4 30 | all match |
| 37 | Calendar dates in 02 s7 (Fri 4 Dec, Mon 14 Dec, Wed 30 Dec, Mon 11 Jan, Fri 22 Jan) | all match the trading-day count |
| 38 | Spot-check of 35 register rows against chapter rows (verdict, gate) | 35 of 35 agree |

Code and host checks that hold:
- No DTE floor in `long_term_exits.decide`: only `days_left < 0` (`src/tbot/paper_trading/risk/long_term_exits.py:146-149`).
- The rollback trap: `long_term_lot` hook is built only when `long_term_enabled is True` (`app.py:11389-11390`).
- `long_term_mode=shadow` keeps exits: the tier gate sits only in the entry loop; exit orders never reach it (`engine.py:2360-2369`).
- `long_term` stop exits were offered 3 ticks under the bid (`order_events` meta `concession_ticks` 3 on all 3 stop orders).
- The stale-claim sweep found no surviving wrong version of: 27 Nov exposure, $40,000, 22.9x, 4.6x, $31 to $50, 1,200 s as the live limit, 2.3 standard errors, unlabelled 35 windows, 7 trips as the whole record, 8 trading days, the 09:30 trough, "MAE/MFE not stored" as a plan, "SPY and QQQ held", -$15,265.40, "no partial fills", the Webull cap as a fix, "hours" for the registry, "harness lost", qlib rank-IC or lag check, the vectorbt leakage sentence, "17 numeric PRs", 25 to 46, and the hold-window refusal. Each appears only as a labelled correction or in the do-not table.
- No statement lets a model or an outside library set a price or size; FinRL is skipped for that reason.

## 5 NOT VERIFIED

1. Whether the two tunnel URLs answer from outside. I did not send any request to a public URL.
2. Whether a POST would succeed through a tunnel today. I sent no POST.
3. TSLA -10.77% on 5 Nov and the 349-398 or 405-349-395 path. The bar `final` records I read carry no price field.
4. The trip-level Sharpe 2.23, the Mertens SE 0.18, PSR 0.87 and the 0.085 return-based Sharpe.
5. The 65.8% and 31.9% loss split (needs the 1.6 M-line log). I checked only that the bucket definition in C2 includes venue-halted days.
6. Webull paper behaviour at expiry, at a halt and for multi-leg orders (as the package says).
7. Every literature figure, vendor price, and the five repo clones. I did not re-read them.
8. Chapter text beyond the sweeps, the 35 spot-checked rows and the sections I quote above.
9. The exact rule behind "831 refusals" (I get 828 or 825 by text match).
10. Whether launchd runs the 06:00 job late if the Mac sleeps at 06:00 (macOS normally runs a missed calendar job on wake).
