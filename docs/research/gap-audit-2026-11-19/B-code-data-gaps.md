# Gap audit B: code, data and operations gaps (19 Nov 2026)

Written 19 Nov 2026 about 16:05 ET by research agent B. Read-only audit. No file, setting or process was changed. Evidence time: 15:45-16:00 ET.
Labels: **M** = Measured (a number I read). **I** = Inferred (my reading of measured facts). **O** = Opinion.
Paths: `LOG` = `logs/tbot.err.log` (19 Nov lines only, 25,963 lines). `SC` = `logs/llm_sidecar.out.log`. Plan = `docs/PLAN-2026-11-19-EVENING-BUILD.md` (rows N1-N23, B1-B18, Q1-Q13, section 6).

## 0. Summary

| Item | Value |
|---|---|
| Gaps found | 22 rows below (B1-B22) |
| NEW (not in tonight's plan) | 15 (B1-B5, B8-B15, B20, B21; B3, B4, B10 and B21 are partly covered) |
| Already in the plan, or expected | 7 (B6, B7, B16, B17, B18, B19, B22) |
| Orange rows on the validation board | 36 = 29 checks + 7 legend rows. Of the 29: 10 waiting by design, 8 stale or flawed checks, 11 parked (carried) |
| Red rows | 4 (J09, J37, V19-data, W5): all 4 are known; 2 are waiting for the 16:15 review, 2 are the warm-age line |
| Tracebacks in `LOG` today | 0 |
| ERROR lines in `LOG` today | 10, all night time (00:57-01:15), all order host timeouts |

## 1. The gap table

Columns: impact = minutes, requests, dollars or "unknown". Plan = row that covers it, or NEW.

| ID | Area | Gap | Evidence | Impact | Plan | Suggested fix | Size | Risk of fix |
|---|---|---|---|---|---|---|---|---|
| B1 | Dashboard honesty | The cycle table paints information notes in red as "errors". Only 3 stems are on the allow-list. The common notes are not: "no news cluster above the 40% floor...", "N of N expiries read cheap only because of one day...", "opening drive -1.5% from the open...", "long_term: proposed TSLA... (direction down...)". Real errors ("ingest over budget", "no chain snapshot this cycle") look the same. This is the exact mistake the page comment at `index.html:1938-1946` says it fixed. | M: `src/tbot/web/api.py:337-340` (`NORMAL_CYCLE_NOTES` has 3 entries), `:370`, `:12855-12865`; `src/tbot/web/static/index.html:1973-1974` paints `errors[0]` with `var(--bad)`. Live `/api/cycles` (limit 30): 21 of 30 cycles have a non-empty `errors`; top texts 19x, 19x, 10x, 10x. `LOG`: cycle header says `errors 4` in 257 of 375 session cycles. | The operator sees red on 70% of cycles. A real fault is hidden. Unknown in minutes. | NEW (N6 fixes only 2 banners) | Add the 4 stems to `NORMAL_CYCLE_NOTES`, or have the engine write notes to its own list. Add a test: every note the engine writes in a replayed session is classed. | S | Low. Page lock tests pin markup, not this list. |
| B2 | Logs and config | The settings-drift detector logs 11 WARNING lines and "176 settings loaded from postgres" on every cycle. They are 3,355 of 6,265 WARNING lines (54%). Its advice "Clear it with: config_sync --apply X" is wrong for the rows the operator set on purpose on 18 Nov (nine lenient shadow rows). Tonight's B9 sets more rows by hand and adds more lines. Also `max_chain_staleness_s clamped from 1200s to 300s` is printed at every boot (a stale row). | M: `src/tbot/storage/config_sync.py:344` (the generic branch), `src/tbot/storage/config_table.py:1132`; `LOG`: 305 repeats of each of 11 keys; breakdown: settings 3,355, "cycle error" notes 1,380, webull timeouts 1,356, everything else 174. | A real warning is 2.8% of the WARNING lines. A person (or an agent) who follows the text clears a deliberate row. Unknown in minutes. | NEW | Log the drift list once per boot and when it changes. Add hand-set shadow rows to a "deliberate" set, like `standing_rollback_rows`, so the text says "kept on purpose". | S | Low. |
| B3 | Process: sidecar and other daemons | The sidecar (`scripts/llm_shadow.py --serve`, pid 18516, PPID 1) has no LaunchAgent. Only `ai.wybe.tbot` (KeepAlive) and `ai.wybe.tbot.morning-restart` (kickstart of the bot only) exist. A bot restart or a merge does not restart it, so it keeps old code. On 18 Nov 16:15 the daily review ran the OLD code and failed 3 times. After the 05:12 reboot nobody restarted it until 06:18:59, so the 04:00 council pass ran at 06:19. The board loops, the Webull monitor and the browser schedule are also plain background processes (monitor was down until 10:16). | M: `SC` lines 247-262 (traceback names `shadow.py` line 1658 `raise NoUsableDailyReviewPanel("no usable free model tonight")`); that line exists only in the code before commit `69fd761b` (`git show 69fd761b~1:src/tbot/llm/shadow.py`); fix commits 17 Nov 23:10 to 18 Nov 00:55; bot restart 18 Nov 14:22. `ps`: pid 18516 PPID 1, start 06:18:59. `~/Library/LaunchAgents/` list. `~/.trading-bot/daily_review_nightly.json` = failed, 3 attempts. Paid ledger last call 9 Nov. | One daily review lost (18 Nov) and the 04:00 council late. It recurs at each merge or reboot. | Partly: B16b says "restart bot + sidecar" by hand, tonight only | Add a sidecar LaunchAgent (the operator installs it; agents may not edit LaunchAgents). Write the code revision into `llm_board.json`. Add a board check "sidecar code revision equals HEAD". | S-M | Low. |
| B4 | Process: alerts and battery | No outbound alert exists anywhere. A search of `src/`, `scripts/` and `~/tbot-wt/*.py` for osascript, pushover, ntfy, smtplib, twilio and webhooks finds nothing. The page warns about battery only when a cycle is already late (`cadence.py:975-977`). Now: battery, lid open, healthy cadence, `cadence.message` is empty. | M: `/api/status` at 15:49: `power.state battery, charge 57, message ""`. `pmset -g batt` at 15:46: "56%; discharging; 4:59 remaining" = empty about 20:45 ET. `pmset -g log`: charge 100% at 10:17:52 on battery. Today's quiet events: 01:15-05:12 dark (explained: his flight, `docs/BUILD-STATUS.md:519`), daily review failed 17 and 18 Nov (found only by the board). | The build runs to about 23:51 and go-live is 22:30-23:15. The laptop dies about 20:45 without mains power. | Partly: Q1 asks for mains; B1/B16b gate on mains at start | A small launchd job (read-only) that sends a notification when: heartbeat older than 180 s in session, battery under 30% off mains, the review failed, the sidecar is absent. Add a low-battery sentence to `cadence.message`. | M | Low. |
| B5 | Sidecar: council panel | Each daily council pass (16 requests) gets one 403 and one 404 on every round, 3 days running. Two panel members always fail and are asked again every round, every day. `admit_council_call` never reads pause states, so nothing sets them aside. | M: `SC` counts per day: 17 Nov 403x16 404x16 429x5; 18 Nov 16/16/5; 19 Nov 15/16/3. `src/tbot/llm/gate.py:751-790`. Free quota ledger `llm_council_quota.sqlite3`: 64 requests on each of 16-19 Nov against a 50 a day allowance. | About 32 wasted calls a day and about 5 minutes of the 06:19-06:24 pass. No dollars (free). | NEW (L11 is the 64 against 50 only) | Quarantine a model id that returns 403 or 404 for the market date. Log which id. | S | Low. |
| B6 | Sidecar: clock gate | On 17, 18 and 19 Nov the model gate closed for the day: "host clock is 91 s / 78 s / 71 s from the provider's". It does not stop the council or the daily review (they skip pause states). Our own Webull stamp check says the host clock is within 0-2 s, so this is probably a measurement defect, not a clock error. | M: `SC` 17 Nov 04:03:56, 18 Nov 04:05:17, 19 Nov 06:24:29; `gate.py:69` (`SKEW_LIMIT_S = 60`), `:880-905`; `LOG` chain lines show `stock -0s..-2s`. I: cause. | Jev per-trade advice shut every day. | Covered: C25/C26 (on hold by his word) | Keep on hold. Add: the cause may be the measurement, not the clock. | S | Low. |
| B7 | Daily review check | The first run of the paid fallback is tonight 16:15. It has never run (paid ledger last call 9 Nov). The free pool is spent every day (64 of 50). So the review depends on the paid path alone. Board row V13 "spend under $0.10" says "no read-only check is defined yet". | M: `~/.trading-bot/llm_daily_review_paid.sqlite3` (12 calls, all 9 Nov), `llm_council_quota.sqlite3`, `docs/VERIFICATION-2026-11-18.md` row V13. | One review a day. | Covered: N12 / B8 (the 16:15 check). The V13 spend check is NEW and small | Define the V13 check (sum of `reserved_micro_usd` for today). | S | Low. |
| B8 | Board design | Some orange rows cannot turn green with today's code or checks. J02/W6: the council grades only "proposed" items, and the tuner returns "insufficient" for every key (CLAUDE.md section 5, TRADE-LEARNING-LOOP), so it waits for something that cannot happen. V12 and V13 have no check defined. J51/V19-browser tests "stale data is marked" while nothing is stale (0 stale marks). J12/W15 tests the watch path only ("the cycle mark was not tested"), and nothing is held now. | M: board rows J02, W6, J12, W15, J51, V19-browser; `docs/VERIFICATION-2026-11-18.md` V12, V13. | A feature can sit orange for ever and look "pending". | NEW | Give each such row a synthetic or replayed check, or mark it "cannot be checked". | S-M | Low. |
| B9 | Board hygiene | The hand-typed "Merged" and "Verified" columns are stale for at least 9 rows (J30-J35, J39, J41, J45, J49). They say "goes live with tonight's join" and J33/J34/J35 say "verifier started 23:15". The code has run since 06:17:57 (`LOG` 06:18:23 "same-day sale ON"; sale at 15:41:09; `scripts/eod_review.py` mtime 06:16). So money-path items 4, 5, 27 show green or orange with no recorded verdict. Also row O2/V14 showed a red "monitor process: exit 1" at 15:52 while the monitor ran (pid 44612) and its check passed at 15:53. | M: board lines 34-39, 43, 53; `docs/VERIFICATION-2026-11-18.md` V14; `ps`; `~/tbot-wt/check_v_rows.py monitor_up` printed "monitor running (pid 44612)". | A reader cannot tell what was verified. The go-live note at `docs/BUILD-STATUS.md:519` says the gates were required, but the board does not show their result. | NEW | Fill the columns from facts (git log, process start time) in the board script, not by hand. Find why O2 flaked. | S | Low. |
| B10 | Learning integrity | Tonight's end-of-day review (B7), shadow tuning rows (B9) and nightly loop (B10) run before the carried-row audit (B12b) and its fix (G-chain). 43% of session book rows are copies with a fresh `ingest_ts`; the warm band is 97.8% copies. `long_term` what-ifs trade 22-58 day contracts, which are in the warm band. The plan does not mark tonight's outputs as provisional. | M: `docs/research/frozen-quote-check-2026-11-19.md` lines 121 and 150 (49,799 of 115,668 pairs = 43%); the report's step 5 names the replay, Strategy Lab, `shadow_prediction` pricing and the review as readers; plan N22 (b) "fixes in later builds". | Wrong or old exit prices in the `long_term` what-if grades. Shadow arms on the hot band are less affected (hot rows are fresh). Unknown in dollars. | Partly: B12b is the audit. The labelling is NEW | Stamp tonight's review, loop report and tuning notes "provisional: priced from a book with 43% carried rows". Hold any B9 row that rests on `long_term` or warm-band what-if P&L until B12b reports. | S | Low. |
| B11 | Process: rules file | `CLAUDE.md` is 218,197 bytes (about 55,000 tokens). 270 test files mention it. Tonight's plan adds at least 10 more dated entries and one more pin test. The rules are buried in changelog entries. A text edit breaks tests. | M: `wc -c CLAUDE.md`; `grep -l CLAUDE.md tests/*.py` = 270; plan section 3, B16a text. | Every agent run pays 55,000 tokens; a rule can be missed. Unknown. | NEW | Keep the rules in `CLAUDE.md`; move dated entries to `docs/claude-md-history/` with one-line pointers; repoint the pin tests. | M | Medium (270 files). Do it on a quiet night. |
| B12 | Data: legacy marks and spot | "marks not corrected this cycle" is logged about 4 times per cycle (1,202 lines a day) by the fresh-mark code that was built for a 15-minute-delayed book (`src/tbot/data/spot.py` lines 1-12). The book is real time since 27 Sep. With pyth dead, spot has one source: "spot: stockanalysis ... (uncorroborated, one source)" 630 times. Spot and chain print agree to $0.10 median, $0.47 max (328 cycles). | M: `LOG` counts; `LOG` 10:21:32 shows 4 identical lines in one second. | Log noise and a small CPU cost. No wrong decision seen. | NEW (N14 only removes pyth) | Short-circuit the correction when the book is measured real time, or log once a cycle. Not tonight. | M | Medium (money-path marks). |
| B13 | Order venue | `api.sandbox.webull.com` (order and account host) timed out 10 times, 00:57-01:15, balance up to 302 s old. None in session. | M: `LOG` ERROR lines. | Unknown. No order was affected today (14 filled, 8 cancelled orders in `order_events`; cancels are limit not filled, not rejects). | NEW | Add a sandbox timeout count to the data monitor. Watch only. | S | Low. |
| B14 | Tests | The suite runs the whole session with paper loss halts ON and chain concurrency 1, unlike the live bot (halts OFF, 6 in flight). About 60 files build the config at import. Only 4 test files ask for the shipped defaults. This is documented, but it means most tests describe a desk that never halts and a reader that sends one request at a time. | M: `tests/conftest.py:88-130` (`ship_the_paper_loss_switches_on_for_the_old_suite`), `:1206-1219`; `grep -rl real_chain_concurrency\|real_paper_loss_switches tests` = 4. | A defect that shows only under the shipped defaults is found by 4 files. Unknown. | NEW | One canary test per area that runs under shipped defaults (a replayed session with halts off and 6 in flight). | S-M | Low. |
| B15 | Dashboard honesty | `/api/account` says fees are "venue rate, inferred ... one account-level figure across 24 fills" at $0.02 a contract. The cycle log says each fill's fee is summed from the venue's own itemised rows: $0.08 and $0.07 for one contract (15:41:09, 15:41:17). The label is stale. | M: `/api/account` `fee_basis`; `LOG` 15:41:09 and 15:41:17. | Cents. A wrong label, not a wrong book. | NEW | Read the label from the per-fill source. | S | Low. |
| B16 | News feeds | 6 of 29 feeds never produced content: `globe_newswire` dead (40 failures, HTTP 403) and 5 "unknown" (google_news, ir_tesla, reuters_business, yahoo_finance, yahoo_topstories). | M: `/api/health`. | Unknown. | Covered: section 6, "Dead feeds behind the capability level L3" | Brief, as carried. | S | Low. |
| B17 | Trading loop CPU | Bot CPU is 77% median, 85% p90, 102% max of one core (343 samples, 10:12-15:50). Cold routes cost 1-3 s inside the trading process: `/api/refusals` 3.2 s, `/api/all_trades` 1.5 s, `/api/data/positions` 1.4 s on first call. | M: `~/tbot-wt/cpu-2026-11-19.csv`; curl timings. | Headroom: little. | Covered: N9 / B12 | As planned. | - | - |
| B18 | Option data feed | 402 reads, 8,866 requests, 1,298 read timeouts = 14.6%. 46 pauses. 74% of reads have a warm-priority p90 over 300 s (median 424 s). 21% of reads (69 of 328) asked zero warm contracts. 0 rate-limit lines. | M: `LOG`; `~/tbot-wt/webull-quality/VERDICT-2026-11-19.txt` (328 of 375 usable minutes, 87%). | See plan. | Covered: N4, N5, N22, N23, Q5, Q9, Q11 | As planned. | - | - |
| B19 | Trading loop timing | 375 session cycles, 0 gaps over 61 s. Start to the L3 line: p50 15 s, p90 21 s, max 26 s. Start to the mirror finish: p50 18 s, p90 24 s, max 49 s of 60 s. Not a gap today. | M: `LOG` cycle lines. | - | Covered: N2, N3a for the tail | - | - | - |
| B20 | Entries and Sell path | Sell clicks waited 24, 33 and 44 s (request to apply). The 12:02 sale used a quote 119 s old. All covered. One item for agent C: four entry orders for the 350 put at limit 9.10 were cancelled in four minutes in a row (10:30:32-10:33:31), and two at 2.60 (14:34-14:35). The limit was not re-priced between tries. | M: `manual_close_request` rows 1-3; `LOG` 12:02:36; `LOG` "entry filled nothing" lines; `order_events` (8 cancelled, 14 filled today). | Missed entries. Unknown. | Covered: N16 (Sell). The repeated cancels are NEW (hand to C) | Agent C to judge: re-price or wait after a cancel. | S | Medium (money path). |
| B21 | Storage | `~/.trading-bot` is 25 GB: `databento_cache` 22.2 GB (`.bin` 14.6 GB + `.csv` 7.1 GB; D6 names only the 6.5-7 GB of csv copies), 3 large pre-change database copies in the top folder (244, 213 and 210 MB), `backups/` 2.3 GB. Free disk 144 GB (8% used). `LOG` is one append-only file of 232 MB, 3.9 MB a day, by design (`app.py:5258-5271`). `lab_events.jsonl` 30 MB. 589 local git branches (39 `ll/*`). Nothing fills the disk within a year. | M: `du`, `df`. | None now. | Partly: D6 (needs his word). Retention is NEW | One retention rule for the old database copies and the `.bin` files. Housekeeping on branches. | S | Low. |
| B22 | Go-live order | At 06:16:38 the old bot logged 7 "config row refused (postgres): no such setting" lines for rows written before the new code went live. It is fail-closed and harmless. Tonight's rows (N13 watcher row, B9) will do the same if set before the restart. | M: `LOG` 06:16:38. | None. | Expected | Set the rows after the restart, or accept the refusal lines. | - | - |

## 2. WARNING and ERROR types in `LOG` today (top 30)

Digits and symbols replaced by `N` / `OCC`. Total WARNING 6,265; ERROR 10.

| # | Count | Type (shortened) | Class | Plan row or comment |
|---|---|---|---|---|
| 1 | 1,298 | webull quotes: snapshot failed for N symbols (Read timed out, 3.0 s) | known gap | N4, N5, N23, Q11 |
| 2 | 319 | cycle error: no news cluster above the N% floor, no structural thesis, no chart direction | new gap | B1 (a note filed as an error) |
| 3 | 319 | cycle error: N of N expiries read cheap only because of one day in the N-session window | new gap | B1 |
| 4-14 | 305 each (11 types, 3,355 total) | `<key>`: the settings table says N, the built-in says N, the table wins. Clear it with... (macd_rsi x7, signal_desk x2, shadow_confidence_refusal_max_rows_per_day, news_cluster_enabled; plus "settings row for llm_enabled ignored") | new gap | B2 |
| 15 | 303 | cycle error: long_term: proposed OCC at $N (direction up or down) | new gap | B1 (a note) |
| 16 | 295 | cycle error: opening drive -N% from the open ... chart gate (record only) | new gap | B1 (a note) |
| 17 | 15 | cycle error: opening drive +N% (or -N% inside the threshold) ... chart gate / chart agrees | new gap | B1 |
| 18 | 52 | webull_chain: hot coverage N% below the N% floor; refusing the cycle | known gap | N4, N5, N23 |
| 19 | 51 | webull quotes: N consecutive timeouts; not asking again for Ns | known gap | N23 P1, Q11 |
| 20 | 47 | cycle error: no chain snapshot this cycle: nothing to open against | known gap | N4, N23 (result of 19) |
| 21 | 28 | cycle error: ingest over budget: 15.1-15.7 s against 15 s | partly known | N2/N3a (cycle tail); small overrun |
| 22 | 26 | cycle error: HELD READ: no fresh chain quote and the in-cycle read gave nothing (breaker open) | known gap | N23 P2 |
| 23 | 17 | webull_chain: measured stamp age and declared delay disagree | expected | all at night (stamps 8 h old); correct "worse-of" |
| 24 | 35 | news stage cap of 5 s reached; N of 20 feeds replayed their last parse | expected | degraded mode by design (4 times 11-14 of 20) |
| 25 | 15 | macd_rsi: call signal: no order, no contract after the cost gate ($5 vs $3) | known gap | section 6 item 20 (H7) |
| 26 | 18 | lesson entry ... split-venue (21 Sep lessons) | expected | re-logged at each of 3 boots |
| 27 | 8 | cycle error: OCC: the entry filled nothing, cancelled | new (for C) | B20 |
| 28 | 10 | ERROR webull is not answering (api.sandbox.webull.com, 2.0 s) | new gap | B13 (night only) |
| 29 | 6 | webull quotes: watch request failed (Read timed out) | known gap | N3b / N23 |
| 30 | 3+3+3 | boot lines: stop tighter than ladder; rich-expiry band; max_chain_staleness_s clamped | expected | per boot; the clamp row is stale (B2) |

Also seen: 7 "config row refused (postgres)" at 06:16:38 (B22), 3 "post-mortem skipped" at 01:02-01:13 (night; not verified whether it is retried), 123 "pyth returned 403" (known: N14).

## 3. The red rows (4)

| Row | Real gap? | Note |
|---|---|---|
| J09 / W5 | Waiting for the 16:15 run | The 18 Nov failure was the old code (B3). Tonight is the first run of the paid path. |
| J37 / V19-data | Real, known | Warm priority age: median of p90 = 424 s against 300 s. N5, N23 are the fix. Acceptance Fri (F0). |

## 4. The orange rows (36 = 29 checks + 7 legend rows): is each a real gap, waiting by design, or a stale check?

| Rows | Class | Why |
|---|---|---|
| J02, W6 | Waiting by design, but unreachable | All 12 proposals are "insufficient"; no measured-target method exists. See B8. |
| J12, W15 | Stale or flawed check | Checks the watch path only; nothing is held now (both lots sold 15:41). See B8. |
| J20, J32, J39, V19-loop | Waiting by design | The nightly LaunchAgent is not installed (Q6). `rule_loop/` does not exist. N8 runs it by hand. |
| J22 | Waiting by design | "validate" runs outside market hours. Not named in N8: confirm it is in B10. |
| J33, V19-same-day | Stale check | Both puts were sold by the same-day rule at 15:41:09 and 15:41:17. The row turns green at the next run. |
| J41, J45, V19-review | Waiting by design, plus stale text | The review is due after 16:10. "Merged" text is stale: the files were in the tree at 06:16 (B9). |
| J51, V19-browser | Flawed check | Cannot test "stale data is marked" while nothing is stale. See B8. |
| J60, J61, J63, J64, J65, J69, J70, J72 | Parked, carried | Each is in plan section 6 or the C/Q rows. |
| J62 | Parked | N15 and N17 cover it. |
| J66 | Stale row | The plan says "Closed: fixed by item 27"; the board still says "the rest is Thursday research". |
| J67, J68 | On hold by his word | C25/C26. |
| J71 | Stale | Webull streaming test: the web report says Webull has no option streaming; no plan row. Close it. |
| (not on this board) V12, V13 | No check defined | They are on `docs/VERIFICATION-2026-11-18.md`. See B7, B8. |
| 7 legend rows ("Live (on base_tsla)", "Staging K", T2.2-T2.6, T3.8, T4.x, T5.x, "Evening 9a...") | Not checks | They carry the orange mark but no check of their own. |

## 5. NEW gaps in order of impact

1. **B3** The sidecar has no supervisor and keeps old code after a merge or a reboot. It already cost one daily review (18 Nov).
2. **B4** No out-of-band alert, and no low-battery warning. The laptop is empty about 20:45 ET without mains power. The build and go-live run to 23:51.
3. **B1** The cycle table shows normal notes in red on 21 of 30 cycles. Real errors are hidden.
4. **B10** Tonight's review, loop and shadow tuning rows use a book where 43% of rows are carried copies, and they are not marked provisional.
5. **B2** 54% of all WARNING lines are one repeated settings message, and its advice would clear deliberate rows. Tonight adds more rows.
6. **B8** Board rows that cannot turn green (council "nothing to grade", checks that are undefined or cannot fail).
7. **B9** Stale hand-typed columns on the board hide which money-path items were verified; one flaky red (O2).
8. **B11** `CLAUDE.md` is 218 KB (about 55,000 tokens) and tonight adds more.
9. **B5** Two council panel members fail with 403 and 404 on every round, every day.
10. **B14** The test suite runs with halts ON and 1 request in flight; the live bot does neither.
11. **B20** Repeated cancelled entry orders at an unchanged limit (hand to C).
12. **B12, B13, B15, B21** Small: legacy mark code and one-source spot noise; night timeouts on the order host; a stale fee label; no retention rule for old copies.

## 6. Not verified

| Item | Why |
|---|---|
| Whether tonight's 16:15 daily review works with the paid fallback | It runs after I stop. Never run before (paid ledger last call 9 Nov). |
| Which two model ids return 403 and 404 | The sidecar log shows no ids. I did not read the catalog code. |
| Whether the host clock is really off by 71-91 s | I could not call a time server (no outside calls). The Webull stamp check suggests it is not. |
| Why the board's O2 check showed red at 15:52 | The check passes at 15:53. Cause not found. |
| Battery drain under build load | 8-11% an hour measured now; a test suite will raise it. The 20:45 time is the system's own estimate. |
| Whether "post-mortem skipped: the cycle has already used its 60 seconds" (3 times at night) is retried | Not traced. |
| Whether the 14 filled orders today equal the 4 + 2 trades in the plan | I did not reconcile fills. That is agent C's area. |
| Postgres speed per call | The host is remote (`54.70.143.232:6543` in the bot's sockets). Mirror step 2 s median, 5 s p90, 31 s max (measured); the settings read time is not logged separately. |
| Whether the page stays honest on stale marks when a lot is held | No lot is held; the browser checks cannot see it (B8). |
