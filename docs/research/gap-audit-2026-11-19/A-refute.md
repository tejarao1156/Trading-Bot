# Gap audit, refuter of agent A: check of the asks ledger

Written 19 Nov 2026 about 16:20 ET by an independent refuter (read-only). Ledger checked: `docs/research/gap-audit-2026-11-19/A-asks-ledger.md`. Repository HEAD 0514e49d on base_tsla. Plan read: `docs/PLAN-2026-11-19-EVENING-BUILD.md` version 4 (ping 16:08 ET).

## Result in short

- The ledger is mostly right. Every quoted fragment in Tables 1, 2 and 3 is an exact copy of his words (checked by script against my own extraction of the transcript). Every time stamp I checked is right (UTC to America/New_York, EST).
- Nine of ten "done and live" rows have proof: a commit on base_tsla, a boot line of 19 Nov 06:18:23 and a setting in the config cache. One row (L16) is only partly live.
- The ledger has 7 real errors (section "Corrections" below). Two of its ten "mismatches" are not mismatches (B8, B9). Two asks are missed (section "Missed asks").
- N15 and N16 are not treated the same way for a reason the plan does not state (section "N15 against N16").

## How I checked

| Step | What I did |
|---|---|
| Transcript | Streamed `bac5f3c9...jsonl` (770 MB) line by line. Kept `user`, `queue-operation` and `queued_command` lines (origin kind "human"). Dropped task notifications, relayed agent messages, hourly validation prompts, two read-only watch prompts, two harness lines. Result: 151 messages typed by him from 18 Nov 00:00 to 19 Nov 15:43 ET (123 as user lines, 28 only as queued_command: the ledger's "28" is right). Also scanned sessions 82e387c9 (no message in the window) and cd9d8d7b (one message, 14:54:51). |
| Quotes | Split every quoted string of the ledger on " ... " and searched each fragment in my extraction. 0 fragments missing. |
| Code | `git branch --contains` for 15 commits (all on base_tsla and ll/m). `git log base_tsla..ll/<x>` for every ll branch. Boot lines of `logs/tbot.err.log` (filtered by date and keyword). `~/.trading-bot/config_cache.json` for 12 named keys. `~/.trading-bot/rules/registry_log.jsonl`. `ps`, `launchctl`, `lsof` for the process, the tunnel and the listen address. |
| Chat | Extracted every assistant text block since 18 Nov 00:00 (504 blocks) to read what he was told when. |
| Not done | No network call, so no `/api` read. The ledger files `~/.trading-bot/ledger.sqlite3` and `tbot.db` are 0 bytes, so I could not re-count what-if rows. Counts of what-if rows are from chat at 10:46:44 and are not re-measured. |

## Table A. Rows checked

Verdicts: CONFIRMED (ledger right), PARTLY (right in part, with a correction), REFUTED (ledger wrong).

### A1. Table 1 rows (39 of 57)

| Row | Verdict | Evidence | Correct status |
|---|---|---|---|
| L01 | CONFIRMED | Quote exact at 10:14:23, 10:16:05, 10:18:16. Chat 10:14:54, 10:17:27, 10:19:30 say what the ledger says (6 to 11 s, 72 s, 31 of 31 refusals by R7). | answered in chat only |
| L02 | CONFIRMED | Quote exact (10:23:39). Boot at 2026-11-18 14:23:27 (not 14:22). Config cache: `macd_rsi_rsi_low` 45.0, `macd_rsi_rsi_high` 55.0, `signal_desk_macd_cross_floor` 0.2, `shadow_confidence_refusal_max_rows_per_day` 400. Boot warning 06:18:18 says the table holds 400. Note: the row says "(+1 msg)" but I find no second message. | done and live |
| L03 | CONFIRMED | Commit 9466f6ba on base_tsla. Boot line 06:18:23 "long_term: same-day sale ON". Log 15:41:09 (TSLA261218P00335000 sold $7.65, +7.7%) and 15:41:17 (TSLA261218P00300000 sold $2.94, +9.7%), reason `long_term_session_end`. | done and live |
| L05 | CONFIRMED | Commit 7cabbfbb and ee7ec742 on base_tsla. Boot lines 06:18:23 "paper_loss_halts OFF on paper" and "paper_friction_budget OFF on paper". Config cache: both keys False. | done and live |
| L07 | CONFIRMED | No rule-loop LaunchAgent in `~/Library/LaunchAgents`. No `~/.trading-bot/rule_loop` folder. Plan v4 section 6 row "10 (phase 2)": carried to 20 Nov. Chat 20:52:14 starts "Partly." | carried to a later day |
| L09 | CONFIRMED | PushNotification calls found in the transcript: 18 Nov 12:52:53, 19 Nov 06:22:16 (also 18 Nov 09:49:55 and 14:04:02, not about "everything done"). | done (action) |
| L10 | CONFIRMED | BUILD-STATUS line 531 scopes it to Wed 18 Nov: that is the assistant's own scoping, never confirmed by him. His 19 Nov 12:01:30 and 15:36:49 words ("once the market closes ... start building") fit the after-close rule. | on hold (by the assistant's reading) |
| L12 | CONFIRMED | Restart log 2026-11-19 06:18:21 before the open. | done |
| L15 | CONFIRMED | Key `long_term_same_day_only` True in the cache. Small error: the ledger says the shadow copy `long_term@overnight` is "registered". It is a seed file (`rules/seed/long_term@overnight.json`). The 8 registered rules do not include it. | done and live |
| L16 | PARTLY | Nine lenient rows live (cache). Boot line 06:18:23 "desk_shadow_bar ON". Cap 400 live. But his words are "It should trade all day, with whatever data, whatever rules it can be". Item-30 report M1: 0 own graded trades of the three shadow strategies in 14 sessions. macd_rsi has 0 what-if rows (chat 10:46:44). The ledger itself lists this as mismatch B3. A row that is "done and live" and also "mismatch" is not "done". | partly live: what-if rows only for drive and desk; macd_rsi none; own trades none |
| L17 | CONFIRMED | Quote exact (14:18:18). The overrule rests on his 22:50:03 question (reading), as the ledger and BUILD-STATUS say. | overruled by a reading |
| L18 | CONFIRMED | Item 17 commits (51768bac, a33f3cd1) on base_tsla. `/api/all_trades` exists in `web/api.py` and `index.html`. The live bot started 06:18 on HEAD (src tree clean). Chat 10:46:44 shows what-if tables. Row time is the first message (14:32:24) but the quoted words are from 15:11:58. | done and live (phase 2 carried) |
| L19 | CONFIRMED | Quote exact in session cd9d8d7b at 14:54:51. `~/.cache/lm-studio` is gone. Disk 144 GB free. | done |
| L20 | PARTLY | Item 18 is on base_tsla (3d71ac82, 5d3810c3) but not bot-loaded and not scheduled (the ledger says so). His ask is that "by the end of the day, it has to consolidate". A script that needs a session is not that. | built, manual only |
| L22 | CONFIRMED | Log: manual closes 10:30:25, 11:00:29, 12:02:36. Chat 10:31:27: fill $10.15, +$99.86. | done (report); backlog SB-1 to SB-7 |
| L23 | PARTLY | CLAUDE.md exception (15cca1d2) is written. But his words are "it have to do it daily with what it got". The daily act is item 30 (row L36), not built. The ledger shows "done". | policy done; automatic act not built |
| L24 | CONFIRMED | `registry_log.jsonl`: 8 rules registered 2026-11-19 06:19:22 to 06:19:24, trial count after 87 to 94. They trade only when the loop runs (no loop folder). Note: his first ask for new rules is 14:53:33, not 20:58:31. | done (rules written); they do not trade |
| L25 | CONFIRMED | `ps`: no ngrok, no cloudflared. `lsof`: bot listens on 127.0.0.1:8787 only. | done |
| L26 | CONFIRMED | Plan v4 section 6 row 14 "Partly N15 and N17". Q12 has no build by default. | carried to a later day |
| L27 | CONFIRMED | `ps`: `agy --hub` PID 1174 started 05:13. Plan rows B0 and D17 exist. | in tonight's plan |
| L28 | PARTLY | Hold is right (22:27:53 and 22:42:34 quotes exact). But the evidence "branches ll/clk and ll/jev parked" is wrong: `git log base_tsla..ll/clk` and `base_tsla..ll/jev` are both empty. Both tips (fcef0c2c, 58429b4f) are already on base_tsla and are not Jev code (a plan-docs commit and a held-watch test). The 18 Nov plan row CLK says "builders stopped". No Jev build exists. | on hold; nothing built |
| L29 | CONFIRMED | Quotes exact (22:13:11 and 23:16:13). Chat 23:16:45: "probably Thursday evening". Plan v4 Q7 moves it after N20. | carried (late against what he was told) |
| L30 | CONFIRMED | Quotes exact (23:13:30, 23:16:45). Row time 22:44:38 is the first message of the group; the quoted words are 29 minutes later. | answered in chat; open part is A1 |
| L31 | CONFIRMED | Quote exact (22:50:03). Items 4 and 5 live since 06:18:23. | done and live |
| L32 | CONFIRMED | Chat 22:55:40 says every shadow rule is a trial. | answered in chat only |
| L33 | CONFIRMED | `~/tbot-wt/reports/browser-check`, `verify-loop-2026-11-19.log`, `browser_schedule.py` exist. Board file "Updated 15:57 ET" with 4 red rows (J09, J37, V19-data, W5). | done |
| L34 | CONFIRMED | Boot lines carry "ET". `date` reads EST. Plan v4 B16b gate. | done and live |
| L36 | CONFIRMED | Chat 00:28:39 asks "Shall I add...". Chat 00:32:21 records "item 30, for Thursday evening". Plan v4 Q2. See B1. | carried to a later day |
| L37 | CONFIRMED | `~/tbot-wt/saved-2026-11-19` 608 MB and `RESUME-2026-11-19.md` exist. | done |
| L40 | CONFIRMED | HEAD 0514e49d. Bot PID 18397 started 06:17. Boot 06:18:21. Push at 06:22:16. Item 19's verifier was cut short; plan row B19v re-runs it. | done and live |
| L41 | CONFIRMED | `launchctl list`: ai.wybe.tbot PID 18397. `lsof`: listening. | done and live |
| L45 | PARTLY | Chat 10:24:29 starts "Good, so you found it." He found the button within one minute and used it three times (log 10:30, 11:00, 12:02). The ledger (B2) says "the button he could not find". That is stale. The open part is only the second button (SB-1) and the speed. | answered in chat; second button open (Q13) |
| L47 | CONFIRMED | Removal plan v7 header: READY 13:06, 21 of 21 stand-in tests. Boot line 06:18:24 shows the SPY/QQQ watcher still ON. | in tonight's plan |
| L49 | PARTLY | Row is right but misses what he was told. Chat 11:58:44: "**Plan: item N15, built tonight after the close.** Make that rule act for paper long_term, kept off on real money, with the full review and an independent verifier." See "N15 against N16". | in tonight's plan, but the build is now his decision (Q12) |
| L50 | CONFIRMED | Plan v4 N16, Q13, row B5. Q13 default: p50 at most 6 s and max at most 12 s. | in tonight's plan |
| L52 | CONFIRMED | Plan v4 N20, Q3: build Fri 20 Nov, first rows Mon 23 Nov. | carried to a later day |
| L55 | CONFIRMED | Plan v4 N23, N22, Q9, Q10, Q11. His ask (add to plan for tonight, research) is met. See B8. | in tonight's plan |
| L56 | CONFIRMED | Quote exact (15:36:49, queued_command only). | in force |
| L57 | CONFIRMED | Quote exact (15:43:07). Plan v4 rows GA, GA1 to GA3. | in tonight's plan |

### A2. Table 2 rows (4 of 17)

| Row | Verdict | Evidence | Correct status |
|---|---|---|---|
| T2-1 | CONFIRMED | Quote exact (15:36:49). Plan v4 header and master row GO. | in force |
| T2-3 | CONFIRMED | Quotes exact at 22:27:53 and 22:42:34. | in force |
| T2-12 | CONFIRMED | Quote exact (19 Nov 00:53:28). | in force |
| T2-15 | CONFIRMED | Both fragments exact. Small slip: the ledger lists the times as "11:24:23 / 12:01:30" but the quotes come in the reverse order (first fragment is from 12:01:30). | in force |

### A3. Table 3, rows A1 to A3 (no row anywhere)

| Row | Verdict | Evidence | Correct status |
|---|---|---|---|
| A1 | PARTLY | A row does exist. 18 Nov plan line 515: "Phase 3 (later): the AI proposer and the council's 'why no trade' (T4.x)". The ledger quotes it as line 513. Chat 23:17:03 told him "This is already planned". Plan v4 section 6 does not carry it by name (row 11 says "T5.6, the automatic pause, and others"). The ask is also Claude's own question at 23:17:03 and 23:18:14 ("Do you want me to add step 2 to the plan"). He never answered (his next message, 23:19:33, is about validation). | row exists in the 18 Nov plan; dropped from plan v4 section 6; open question to him |
| A2 | PARTLY | Chat 22:55:40 has the promise: "every evening the daily review compares each shadow rule with what paper did that day. When one keeps beating paper, I bring it to you". I found it. No row builds it (grep of plan v4 and the 18 Nov plan: no hit). But it is a promise by Claude. His own words at 22:55:17 ("if something is trail skip and just have it in shadow") are a rule, not a request for a comparison. | gap in a promise made to him; not an operator ask |
| A3 | CONFIRMED | Plan v4 lines 45 and 114 only. Low severity. | open, low |

### A4. Table 3, rows B1 to B10 (mismatches): is the plan's reading fair?

| Row | Verdict | Evidence | Fair reading? |
|---|---|---|---|
| B1 | PARTLY | His words (19 Nov 00:32:09, said late on 18 Nov night): "we can builkd that tmw not today". Chat 00:32:21 recorded "Thursday evening". That is tonight, which equals his "tmw". Plan v4 Q2 reads it as "tonight, 19 Nov" and offers no silent default. So the ledger sentence "default build date is a day later than his words" is wrong for Q2 and B11. It is right for a stale line: plan N11 still says "Build Fri 20 Nov evening by default (Q2)", and chat 15:23:28 told him item 30 "builds Friday evening by default". N11 contradicts Q2. | Plan Q2 reading is fair. N11 text is stale and not fair. Fix N11. |
| B2 | PARTLY | "It has to be instant" against a target of p50 6 s, max 12 s: the gap is real and the plan says so (Q13). The plan also holds two targets: N16 says "Target under 5 s", Q13 says "estimate 5-7 s, not under 5 s" and the default is p50 at most 6 s. "The button he could not find" is stale (see L45). | Fair on speed (instant is not possible and the plan is honest). Not fair to say he cannot find the button. |
| B3 | CONFIRMED | Item-30 report M1 and M2: 0 own graded trades in 14 sessions; 8 of 10 signed keys at the loose end. Chat 10:46:44: drive 57, desk 41, long_term 59, macd_rsi 0 what-if rows. Plan v4 section 6 row 20: H5 and H7 "a brief if time allows". | Not fair: his ask is that shadow trades. |
| B4 | CONFIRMED | Plan v4 section 6 row 14 "Partly N15 and N17". Q12 default is no build. He asked three times: 18 Nov 21:08:02, 21:42:40, 19 Nov 11:57:05. See "N15 against N16" for what the ledger leaves out. | Not fair as a whole; fair for N15 only because of the evidence. |
| B5 | CONFIRMED | No LaunchAgent, no loop folder, 8 rules registered. Phase 2 moved from "Thursday night" to "20 Nov plan". His ask at 20:51:09 was "by tmw mng". | Not fair: two slips against his date. |
| B6 | PARTLY | His 12:26:45 message starts "Can you do a research on storing ..." and then says "I want minute to minute to be stored at 10:31". It is research and a want, not "store now". His own rule "give me report befor eadding" (21:09:55) supports a report first. Still: build Friday evening, first rows Monday, so 19 and 20 Nov are never stored. The record is record-only, so the delay is a capacity choice, not a risk choice. | Partly fair. A mismatch of date, not of meaning. |
| B7 | CONFIRMED | His "great great i want this" (23:16:13) came 38 s after chat 23:15:35, whose last section was finer storage (item 28). Chat 23:16:45: "probably Thursday evening". Plan v4 Q7 asks again and places it after N20. | Not fair: the plan moved a date it gave him. |
| B8 | REFUTED | His 14:06:50 words are a question ("So you're saying that if we fix that, we'll be getting the data all day without any issues."). Chat answered honestly (no promise). His ask 14:09:52 ("add this to the plan, that need to be go today evening, post market close ... do enough research") is met by N23 and N22. The row matches his words. What is missing is the result, and the plan states it cannot promise it (section 7). Also a number: the ledger says 16.8% of requests timed out. The data-coverage report says 16.9% (lines 18 and 61); 16.8% is a model row. | Fair. Not a mismatch. |
| B9 | REFUTED | His complaint (10:13:38): "I'm able to see trades, but the numbers I don't see any trades." The cause is a label: boxes count own trades only and all of the day's rows are what-ifs (chat 10:46:44). N7 relabels the boxes. The zero that remains is B3, so B9 is a duplicate of B3. | Fair. Not a separate mismatch. |
| B10 | PARTLY | See "N15 against N16". The flag is right on the plan's stated reason. It is wrong to say the two readings are the same style of words. | Outcome fair (evidence). Stated reason not fair. |

### A5. Table 3C (other gaps), spot check

| Row | Verdict | Evidence | Correct status |
|---|---|---|---|
| C1 | CONFIRMED | `stat` of BUILD-STATUS.md: 19 Nov 01:09:20. "Needs you" block dated "Tue 13 Oct" (line 495). | as stated |
| C3 | CONFIRMED | Plan v4 line 290 (SB-4: tunnel "still exposes") against line 137 (row 41: no tunnel ran). `ps` finds none. | as stated |

### A6. The five "most important open asks" of the ledger summary

| # | Verdict | Evidence | Correction |
|---|---|---|---|
| 1 Shadow strategies place no trades | CONFIRMED | Item-30 report M1; chat 10:46:44; no row moves the bars (plan section 6 row 20). | Add that the dashboard paste of 10:15:50 shows macd_rsi "This week 0W / 1L (1)": that is the 18 Nov row that R7 refused (report M1), so the "0 own trades" and the dashboard differ by one refused row. |
| 2 Nothing learns or writes rules by itself | PARTLY | Loop not installed: confirmed. 8 rules: confirmed. Phase 2 slip: confirmed. A1 and A2 are weaker than shown (see A1, A2 above). | Say: "A1 row exists only in the 18 Nov plan; A2 is a promise by Claude, not an ask." |
| 3 Sell is not instant | CONFIRMED | Plan Q13; chat 12:01:43 promised a fix "in tonight's plan". | Drop "the Sell button he could not find". He found it at 10:24 and used it three times. |
| 4 Intelligent selling is not built | CONFIRMED | Plan Q12, N15, N17. | Add the 11:58:44 promise and the 15:34:04 reversal (next section). |
| 5 Data all day is not reached | CONFIRMED | Plan section 7; data-coverage report. | Change 16.8% to 16.9%. B8 is not a mismatch: the ask was met, the goal was never promised. |

## N15 against N16: is the plan consistent?

His two messages in full (copied from the transcript):

- 19 Nov 11:57:05 (queued_command): "Now you have seen, right? It reached almost something like 14.5 or something, the trade which is open. And it suddenly fell down. I want to avoid these kinds of things."
- 19 Nov 12:01:30 (user): "and I observed that cell is taking around 1 minute to sell. That will change a lot of priority. It has to be instant. How can we do that? Can you add that to the plan as well? What all you think, just add the plan. So that once the market closes, then we can start working on it."

What plan v4 says (master row 24, Q12, Q13): N15 "I read your 11:57:05 words as a wish, not a build order", so it builds only on his explicit Q12 answer and has no silent default. N16 "read as yes from your 12:01:30 words", and Q13 has a default that builds.

My finding: the ledger flag (B10) is fair, and the plan is not consistent in its stated reason. The result is defensible for a different reason that the plan does not give.

1. On the words alone, only 12:01:30 has an action ("add that to the plan", "start working on it"). 11:57:05 has none. That supports the plan.
2. But the same ask about selling on a fading gain is his third time. 18 Nov 21:08:02: "it shouldnt sell if it reaches 20% or 15% it have to be intelligent enought to understand ... what is happening for exampke it mihht go above 15% or 20% or if the market might go 14% profit 15% migh not touch you have to intelligent eniugh to understand and sell". 18 Nov 21:42:40: "cant we look the these values or graphs how how the price is going so that you can sell?". CLAUDE.md PROFIT-TURN also records his 13 Oct wish that a lot in profit is sold when it turns down. The ledger and the plan do not cite these.
3. Claude told him at 19 Nov 11:58:44: "**Plan: item N15, built tonight after the close.** Make that rule act for paper long_term, kept off on real money, with the full review and an independent verifier." He did not object (his next message is the Sell message). So he was told "build".
4. The reversal came at 19 Nov 15:34:04: "The N15 brief is in, and it brings evidence against the give-back rule as planned, so this one is your decision." Evidence: on 12 lots, no rule +$415 and every give-back setting less (+$25, +$65, +$360); agent C: +$447 cut to +$154 on 7 lots. That is the true reason for Q12. It is a good reason.
5. A second true reason, not stated: his own rule "give me report befor eadding" (18 Nov 21:09:55, T2-8) applies to selling logic. N16 is a latency fix, not selling logic.

Correct statement for the plan and the ledger: "N15 waits for his answer because the brief found evidence against it and because of his report-first rule. It is not a wish." Then the two rows are consistent. Today the text "read as a wish" is wrong beside the 11:58:44 promise. In silence, N16 builds and N15 does not. The GO message must say this in one line, or he may think N15 is built (his memory rule: a rule he states is built, not studied).

## Corrections to the ledger (summary)

| # | Where | Wrong | Right |
|---|---|---|---|
| 1 | L28, count line "Built but not live yet: 0 (the only parked builds are the Jev branches)" | Parked Jev branches ll/clk and ll/jev | Both branches hold no commit beyond base_tsla. Nothing was built. The count 0 is right; the reason is wrong. |
| 2 | L45, B2, summary 3 | "the button he could not find" | He found it at 10:24 and used it 3 times. |
| 3 | B8 and the plan N23 row | 16.8% (and 10.6% for 18 Nov) | Report: 16.9% (9.7% for 18 Nov). The plan row and the report disagree. |
| 4 | B1 | "default build date is a day later than his words" | Q2 and B11 have no default and read "tonight". Only N11 (stale) and chat 15:23:28 say Friday by default. |
| 5 | A1 | no row anywhere | Row in 18 Nov plan line 515 (ledger says 513). Not carried by name to plan v4. |
| 6 | L16 | done and live | partly live (own trades 0, macd_rsi no what-if rows) |
| 7 | B8, B9 | listed as mismatches | not mismatches (B9 duplicates B3; B8 is a goal, not a mismatch of the row) |
| 8 | Method line | "143 operator messages" | I find 151 (123 user lines, 28 queued-only). The 8 extra are mostly pings and two IDE-only lines. The asks are unaffected. |
| 9 | L18, L24, L30 | row times | They are the first message of a group; the quoted words are from later messages (15:11:58, 14:53:33 for the first rules ask, 23:13:30). Not an error, but a reader may think the quote is from the row time. |

## Missed asks

| Time (ET) | His exact words | Area | Status |
|---|---|---|---|
| 19 Nov 01:02:16 | "vs terminal advanced quotes., i am using openapi is it valid until 25th?" (after a pasted Webull page that says "Expire on 09/21/2027" for Nasdaq Basic Non-Display) | data feed | The plan has it: Q10(a), "is that the '25th'?". The ledger has no row (L38 covers only the price question at 01:03:09). His own action. |
| 18 Nov 16:41:43 | "did you add all things into build file and in the tabkle in that? if yes did you do research?" | process | Answered in chat at 16:42:57 ("Not fully until just now ..."; it found three stale rows and a missing item 19). No ledger row. Low severity. |

Not missed (checked): his 17 Nov 23:01:53 and 23:09:08 messages fall before the 18 Nov 00:00 window. No message after 15:43:07 ET (last read 16:15 ET). No AskUserQuestion prompt exists in the window, so no decision hides in a tool answer. No meta line hides a message of his.

## Counts

| Measure | Number |
|---|---|
| CONFIRMED | 48 |
| PARTLY | 13 |
| REFUTED | 2 (B8, B9 as mismatches) |
| MISSED | 2 |

Rows counted: 39 of Table 1, 4 of Table 2, 13 of Table 3 (A1-A3, B1-B10), 2 of Table 3C, 5 summary asks = 63 verdicts (48 + 13 + 2).

## Limits

- I did not read `.env` or any credential file. I read only 12 named keys of the config cache.
- No `/api` call. Live counts after 10:46 ET (what-if rows, graded rows) are not re-measured.
- I did not check Table 1 rows L04, L06, L08, L11, L13, L14, L21, L35, L38, L39, L42 to L44, L46, L48, L51, L53, L54 beyond their quotes (all exact) and times.
