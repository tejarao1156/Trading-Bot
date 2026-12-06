# Fixes to be done: every gap you gave, one box each (24 Nov 2026)

Written Tue 24 Nov 2026, from 16:16 to 16:21 ET (clock read). Source: your text under the line "fixes that needed to be done:" in [strategies-full-report-2026-11-24.md](strategies-full-report-2026-11-24.md) (lines 2301 to 3556), "Trading Bot — Complete Gap Register and Resolutions (24 Nov 2026)". Nothing in the code, the settings or the bot was changed for this file.

**Your words (24 Nov 2026, chat):** "create a new file, go line by line, create a box and add. Under it, come down and add detailed description, whatever I gave you. Once everything you write in that file, go one by one. and understand it, map it to the application which we have, how we can enhance it. In the other box, how we can enhance it, right in that box, so that you don't miss anything." Then: "Once you added it, give me all the gaps. Give me the number ... Before you go on with the next research on this."

**State of this file.** Step 1 is done: every item has its box and your full text under it. Step 2 is done too: each of the 174 "How we can enhance it" boxes was filled one item at a time, in the order of the index, as you asked ("analyze one by one, add it to a file and take next one"), against the code at `20529576` and read-only queries of the ledger, the log and the recorded books (24 Nov 2026). Where a later box corrected an earlier one, the earlier box carries a line that says so (#24, #57). Nothing in the code or the settings was changed. Each box says what needs your word.

**How each item reads.** The first box is the item. Under it, "What you gave" holds your text for that item: the row of your table, your section 14 spec for it, and every other place in your text that names it (the decisions list, section 9, section 10, section 11, section 12, section 15). The second box, "How we can enhance it", is the mapping to the application.

## Count

| Group (your section) | IDs | Boxes |
|:--|:--|--:|
| Decisions only the operator can make | OD1 to OD11 | 11 |
| A. Signal | A1 to A12 | 12 |
| B. Trade construction | B1 to B13 | 13 |
| C. Sizing, stacking and risk | C1 to C10 | 10 |
| D. Data and infrastructure | D1 to D17 | 17 |
| E. Measurement and learning | E1 to E16 | 16 |
| F. Shadow strategies | F1 to F14 | 14 |
| G. Time bombs | G1 to G8 | 8 |
| H. Process | H1 to H6 | 6 |
| 10. Not verified | V1 to V9 | 9 |
| 12. Hard rules | R-A to R-J | 10 |
| 13.2 Architecture layers | L0 to L7 | 8 |
| 13.3 Build phases | Phase 0 to Phase 5 | 6 |
| 13.4 Specs | 7 specs | 7 |
| 13.5 Kill criteria | Kill 1 to Kill 5 | 5 |
| 13.6 Flat is a trade | 13.6 | 1 |
| 15.1 Invariants | INV-01 to INV-12 | 12 |
| 15.1 ops_incident and the same-mistake rule | 15.1 | 1 |
| 15.2 Nightly correction loop | 15.2 | 1 |
| 15.3 Error behaviours | 7 situations | 7 |
| **Gaps in your register (A to H)** | A1 to H6 | **96** |
| **All boxes in this file** | #1 to #174 | **174** |

Your text that is evidence or context, not an item, is copied in full in the [Reference](#reference) section at the end: how to use the document, section 0, section 9 (the evidence rule, the order, what is not a fix), section 10 (outside evidence), section 11 (12 losing lots, 7 what-if rows), section 12 (the bets that are not hard rules), 13.0, 13.1, 13.7, the section 14 rules, 15 and 15.4. Your section 14 specs sit inside the box of the row they belong to.

## Index


**Decisions only the operator can make**

1. [OD1 · Install the nightly loop and register control and arms](#item-1)
2. [OD2 · R17 narrowed to the 2-day report window; Q4 date by hand](#item-2)
3. [OD3 · Daily stop count (3 stops = done) on paper](#item-3)
4. [OD4 · One paper change per week, Sunday restart, pre-registered](#item-4)
5. [OD5 · Keep 15% as control and run @stop20 as an arm](#item-5)
6. [OD6 · Hold horizon for long_term](#item-6)
7. [OD7 · Drop opening_drive or keep it as the shadow control](#item-7)
8. [OD8 · Approve the Phase 1 backtester and the Phase 2 data pull](#item-8)
9. [OD9 · If Phase 1 says no, paper moves to shares/index](#item-9)
10. [OD10 · Approve the premium-selling research track](#item-10)
11. [OD11 · 'Flat by evidence' is a trade](#item-11)

**A. Signal (decides the sign of P&L)**

12. [A1 · Direction is a level against the open, not a trend](#item-12)
13. [A2 · The 0.15% threshold is noise-sized](#item-13)
14. [A3 · The open is the 09:30 bar's first print, not the official open](#item-14)
15. [A4 · After a gap the sign never flips; on chop it flips 4 times](#item-15)
16. [A5 · No late-in-the-move check (retire, do not rebuild)](#item-16)
17. [A6 · No market (SPY/QQQ) or gap input](#item-17)
18. [A7 · No IV or option-price check at entry](#item-18)
19. [A8 · Direction recomputed every cycle: lock the sign at entry](#item-19)
20. [A9 · One missing 09:30 bar disables the whole day](#item-20)
21. [A10 · 09:31 entries read the first candle: no entry before 09:45](#item-21)
22. [A11 · Threshold, window and age limit are constants, not settings](#item-22)
23. [A12 · First-hour readings already measured dead](#item-23)

**B. Trade construction (decides the EV given the signal)**

24. [B1 · Bought at the ask, judged on the bid: spread up front](#item-24)
25. [B2 · Target farther than the stop in TSLA terms](#item-25)
26. [B3 · Needs 54% wins; the signal gives about 50%](#item-26)
27. [B4 · 28-DTE contract for a hold under one day](#item-27)
28. [B5 · Fair-price model: -$21 to -$30 per lot with zero edge](#item-28)
29. [B6 · 15% stop is about $4 of TSLA: inside one-hour noise](#item-29)
30. [B7 · Stop is not must-fill: overshoot to -29% / -33%](#item-30)
31. [B8 · Exits decided once a minute; the 5 s watch only publishes](#item-31)
32. [B9 · Profit floor untested and confounded with the 15% stop](#item-32)
33. [B10 · Same-day sale with no fresh bid holds past the bell](#item-33)
34. [B11 · 15:40 exit on a 28-day contract: no hold thesis](#item-34)
35. [B12 · Floor retry can be sent below the price paid](#item-35)
36. [B13 · Picker ranks on DTE and delta, not spread or IV](#item-36)

**C. Sizing, stacking and risk**

37. [C1 · Same-side stacking (@one_lot)](#item-37)
38. [C2 · No pause after a stop](#item-38)
39. [C3 · Re-buy 5 s after a target sale](#item-39)
40. [C4 · No loss halt on paper (3 stops a day = done)](#item-40)
41. [C5 · R7 friction budget off for long_term](#item-41)
42. [C6 · Picker returns one pick, usually refused (gate-first)](#item-42)
43. [C7 · R22 lapses after a stop; the flipped sign buys the other side](#item-43)
44. [C8 · Operator manual Sells sit inside the record](#item-44)
45. [C9 · Sandbox fills are instant: no fill model in grades](#item-45)
46. [C10 · Capability L3 cannot reduce a one-contract buy](#item-46)

**D. Data and infrastructure**

47. [D1 · Under 90% hot coverage the whole book is refused](#item-47)
48. [D2 · One 401 or 429 opens the shared breaker for 900 s](#item-48)
49. [D3 · No total wall on a chain read](#item-49)
50. [D4 · Warm rows older than R9's 300 s](#item-50)
51. [D5 · The entry read runs after the rules (cannot rescue R9)](#item-51)
52. [D6 · Capability stuck at L3 since 5 Oct](#item-52)
53. [D7 · Only one spot source (Pyth 403)](#item-53)
54. [D8 · Open interest is T-1](#item-54)
55. [D9 · R9 spot-lag half can never fire](#item-55)
56. [D10 · Vendor rate limit unknown; 240/min cap is a guess](#item-56)
57. [D11 · Nothing watches the host clock](#item-57)
58. [D12 · 13:08:48 sandbox reconcile timeout unexplained](#item-58)
59. [D13 · 10:09 entry read for the 330 put with no order](#item-59)
60. [D14 · Profit-floor peak lost at restart](#item-60)
61. [D15 · Settings: Postgres first, cache fallback (split-brain)](#item-61)
62. [D16 · 06:00 restart not verified (21 Nov did not happen)](#item-62)
63. [D17 · Earnings, CPI and jobs calendar rows end](#item-63)

**E. Measurement and learning (why nothing can improve)**

64. [E1 · No forward test runs](#item-64)
65. [E2 · What-if grades are a flat one-hour hold at the bid](#item-65)
66. [E3 · No fee or slippage model in shadow](#item-66)
67. [E4 · Three long_term parameter versions in 5 days](#item-67)
68. [E5 · 15% stop and profit floor went live the same morning](#item-68)
69. [E6 · 15% against 20% stop cannot resolve by Friday](#item-69)
70. [E7 · +$968 is about one standard error from zero](#item-70)
71. [E8 · The trend-day split was chosen after the results](#item-71)
72. [E9 · Shadow rows are correlated: rows are not windows](#item-72)
73. [E10 · Lenient macd_rsi rows made it worse: revert](#item-73)
74. [E11 · The 44.3 against 45 change touched 0 of 23 signals](#item-74)
75. [E12 · Drive gate can never earn back](#item-75)
76. [E13 · Desk row loss to key collisions not re-measured](#item-76)
77. [E14 · lessons.json judges today's rule on October records](#item-77)
78. [E15 · Tuner reads one-hour grades](#item-78)
79. [E16 · 'Refusals helped' is an artifact of the wrong grade](#item-79)

**F. Shadow strategies (four strategies; one trades, three produce nothing)**

80. [F1 · signal_desk can never clear the 0.33 acting bar](#item-80)
81. [F2 · The chart has no 'down' leg](#item-81)
82. [F3 · Three of five desk signals share one trigger](#item-82)
83. [F4 · mean_reversion 45/55 is always on; mirror beats plain](#item-83)
84. [F5 · macd_rsi R6 uses the global $12 tier](#item-84)
85. [F6 · macd_rsi indicator exit never helps a loser](#item-85)
86. [F7 · macd_rsi shadow caps are dead](#item-86)
87. [F8 · opening_drive ladder is lopsided](#item-87)
88. [F9 · Drive re-fire limits inert in shadow](#item-88)
89. [F10 · What-if rows run no risk rule](#item-89)
90. [F11 · Drive half-day window not tied to the 13:00 close](#item-90)
91. [F12 · learned_15m has no stop: retire it](#item-91)
92. [F13 · macd_rsi is a reversal rule: last hour only, or retire](#item-92)
93. [F14 · opening_drive is the same bet as long_term](#item-93)

**G. Time bombs (dated)**

94. [G1 · R17 stops long_term 30 Dec - 22 Jan and from 27 Jan](#item-94)
95. [G2 · A bare config_sync --apply deletes the 0.15 stop row](#item-95)
96. [G3 · CPI calendar ends 10 Dec, jobs 4 Dec](#item-96)
97. [G4 · Fri 27 Nov half day not verified](#item-97)
98. [G5 · Text drift between docs, defaults and live](#item-98)
99. [G6 · Reviews written from memory, not the table](#item-99)
100. [G7 · Three numbers for one float](#item-100)
101. [G8 · Webull limit 300/60 s per endpoint; one shared breaker](#item-101)

**H. Process**

102. [H1 · 5 code waves, 24,208 unit tests, 0 money tests](#item-102)
103. [H2 · Rule decisions at 02:00-03:00](#item-103)
104. [H3 · 'Make it trade' against learning](#item-104)
105. [H4 · 'Never mess a working rule' cannot be applied](#item-105)
106. [H5 · The system reviews itself](#item-106)
107. [H6 · Approvals read from chat transcripts](#item-107)

**10. Not verified (needs the repo and ~/.trading-bot)**

108. [V1 · Independent read of every C claim against the code](#item-108)
109. [V2 · D12: the 13:08 sandbox reconcile timeout](#item-109)
110. [V3 · D13: the 10:09 entry read with no order](#item-110)
111. [V4 · D15 and D16: settings source at boot; launchd plist](#item-111)
112. [V5 · E7: recompute the standard error from the ledger](#item-112)
113. [V6 · E13: desk row-loss rate since the attribution table](#item-113)
114. [V7 · G7: which float number R21 and R15 read](#item-114)
115. [V8 · G8: which Webull endpoints each read uses; 401 against 429](#item-115)
116. [V9 · Did the 24 Nov 12:45 call close, and at what](#item-116)

**12. Hard rules to avoid future losses**

117. [R-A · No long_term entry before 09:45 or after 15:29](#item-117)
118. [R-B · Stop and session-end must-fill; the 5 s watch may sell](#item-118)
119. [R-C · Session-end sells on the last known bid at 15:50](#item-119)
120. [R-D · Sign locked at entry](#item-120)
121. [R-E · 3 long_term stops in a day = no more entries](#item-121)
122. [R-F · No entry while the held read pauses or the book is refused](#item-122)
123. [R-G · No entry when the spread is over 2% of mid](#item-123)
124. [R-H · Refuse to trade if the host clock is off by over 1 s](#item-124)
125. [R-I · R17 refuses only the 2-day report window](#item-125)
126. [R-J · One paper change per week, pre-registered](#item-126)

**13.2 Target architecture**

127. [L0 · L0 Data](#item-127)
128. [L1 · L1 Regime](#item-128)
129. [L2 · L2 Signal library](#item-129)
130. [L3 · L3 Instrument](#item-130)
131. [L4 · L4 Execution](#item-131)
132. [L5 · L5 Risk](#item-132)
133. [L6 · L6 Learning](#item-133)
134. [L7 · L7 Evaluation](#item-134)

**13.3 Phased build plan**

135. [Phase 0 · Stop the bleeding; make the record usable](#item-135)
136. [Phase 1 · The backtester](#item-136)
137. [Phase 2 · Data expansion](#item-137)
138. [Phase 3 · Signals with published support](#item-138)
139. [Phase 4 · Learning (bandit, then RL)](#item-139)
140. [Phase 5 · Premium-selling family](#item-140)

**13.4 Specs Claude Code needs**

141. [Spec · Backtester](#item-141)
142. [Spec · Fill model](#item-142)
143. [Spec · Option pricing bridge](#item-143)
144. [Spec · Regime features (L1)](#item-144)
145. [Spec · Edge ledger schema](#item-145)
146. [Spec · Bandit](#item-146)
147. [Spec · RL protocol (Phase 4 only)](#item-147)

**13.5 Kill criteria**

148. [Kill 1 · Phase 1 gate: no cell with lower bound > 0](#item-148)
149. [Kill 2 · Any paper arm: lower bound < 0 at 30](#item-149)
150. [Kill 3 · Any live strategy: lower bound < 0 at n = 60](#item-150)
151. [Kill 4 · RL fails to beat the bandit](#item-151)
152. [Kill 5 · Premium-selling: a day loses > 2% of float](#item-152)

**13.6 What 'trades in any circumstance' becomes**

153. [13.6 · Flat by evidence is a trade](#item-153)

**15.1 Operational errors**

154. [INV-01 · Every held lot has a bid at most 30 s old](#item-154)
155. [INV-02 · No long_term lot open after 16:00:30 ET](#item-155)
156. [INV-03 · Every stop sale filled within 2 cycles](#item-156)
157. [INV-04 · Every entry order has its why, entry record, stamp and open source](#item-157)
158. [INV-05 · Host clock offset under 1 s](#item-158)
159. [INV-06 · A boot line exists by 06:05 ET](#item-159)
160. [INV-07 · Chain read under the wall; no 429; breaker time under 300 s](#item-160)
161. [INV-08 · Every what-if row has pnl_ladder, fees, grader_version](#item-161)
162. [INV-09 · Settings loaded from Postgres, not the cache](#item-162)
163. [INV-10 · No two trading changes in one restart](#item-163)
164. [INV-11 · Every P&L figure on the page carries n and SE](#item-164)
165. [INV-12 · The registered control is unchanged](#item-165)
166. [15.1 · ops_incident table and the same-mistake rule](#item-166)

**15.2 Strategic errors**

167. [15.2 · Nightly correction loop (strategic errors)](#item-167)

**15.3 What the bot does during an error it cannot fix**

168. [15.3 · Held lot cannot be priced](#item-168)
169. [15.3 · Chain book refused](#item-169)
170. [15.3 · Clock bad](#item-170)
171. [15.3 · Calendar empty ahead](#item-171)
172. [15.3 · Nightly loop did not run](#item-172)
173. [15.3 · 3 stops already today](#item-173)
174. [15.3 · Rate limit hit](#item-174)


## Decisions only the operator can make

---

<a id="item-1"></a>

| **#1 · OD1** · Install the nightly loop and register control and arms |
|:--|
| Type: DECIDE (operator) · Linked: E1 |

**What you gave (detail)**

- **Decision:** Install the nightly loop and register the control and arms tonight
- **Default if no answer:** nothing runs; no evidence accrues
- **Row:** E1

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:** the loop is `scripts/rule_loop.py` (commands `register`, `nightly`, `status`, `approve`); the pin step is `scripts/registration_pin_step.py`; the nightly job is the template `docs/ops/ai.wybe.tbot.rule-loop-nightly.plist.template`, installed by the two commands in `docs/ops/README.md` (lines 57 and 63). The switch `rule_loop_enabled` (`src/tbot/config.py:2630`, default True, pinned False on prod) reads **True** in the live settings cache.
> - **State today (measured, read only, 24 Nov about 16:30 ET):**
>   - The nightly job is **not installed**. `~/Library/LaunchAgents/` holds no `ai.wybe.tbot.rule-loop-nightly.plist`, and `launchctl list` shows only `ai.wybe.tbot` and `ai.wybe.tbot.morning-restart`.
>   - The loop has **never run**. `~/.trading-bot/rule_loop.sqlite3` and `~/.trading-bot/rule_loop/` do not exist.
>   - The registry holds 8 rules, registered 19 Nov: 6 `long_term` observed rules and 2 `opening_drive` rules. It holds **0 controls**. The trial count is 94.
>   - `registration_pin_step.py --data-dir ~/.trading-bot check --report-only` gives **CHECK FAILED (24)**. Every one of the 15 files of the sitting WOULD REGISTER, and each arm differs from its control in one field. But the freeze moved in 7 keys against the 22 Nov fixture: the 5 new wave-5 keys, `long_term_stop_fraction` 0.2 to 0.15, and `market_reading_enabled`. No pin exists yet. After the sitting the registry would hold observed 13/20, controls 9, and a trial count of 100.
> - **Your text against the code:**
>   - You name the arms "@stop20, @one_lot, @dte21, @no_floor" (E1 spec). The prepared family is **@stop20, @one_lot, @floor_ride, @dte21** (K = 4, `docs/research/long-term-arms-preregistration-2026-11-24.md` line 55). No `@no_floor` file exists.
>   - The loop cannot test the live profit floor on or off. Its control `long_term@base` has **no** profit floor, because the rule vocabulary has no floor rung (CLAUDE.md REG-PREP, "The control has no profit floor"). See #32 (B9).
> - **Already built:** all the code and files: the 15 rule files, both pre-registrations, the pin-step script, the LaunchAgent template, the switch (CLAUDE.md LEARNING-LOOP, DRIVE-ARMS, REG-PREP). The three steps below are left.
> - **Enhancement (the order of the sitting):**
>   1. **Fix the freeze first.** Every settings row that moves before the sitting changes every hash. E10 (#73, revert the six lenient `macd_rsi` rows) and any shadow row of F1/F4/F5 move the `macd_rsi@base` and `signal_desk_*@base` hashes. So decide those rows first, or pin now and leave them until after the sitting.
>   2. **Pin step (Claude, outside 09:30-16:00):** run `fixture`, `pins` and `apply` with `--data-dir ~/.trading-bot`. Then write the dated addendum and the seal commit by hand. Then `check` must exit 0. This changes docs and one test fixture only, nothing the bot loads.
>   3. **Registration (you, in your terminal):** `python scripts/rule_loop.py register FILE` for the 15 files, in the order of the pin file: the nine controls first, then the 2 drive arms, then the 4 `long_term` arms. Agents never run `register` for you.
>   4. **Install the nightly job (you):** the two commands of `docs/ops/README.md`. It starts at 16:25 each day.
>   5. **Builder adds (your E1 spec, not built):** extend the boot line `tbot.learning.rule_loop_boot.report_rule_loop_switches` to read `rule_loop.sqlite3` read-only and print the number of registered rules and the time of the last nightly run, with an ERROR line when no run happened in 36 h.
> - **Tests (named after the mistake):** `test_the_boot_never_said_the_nightly_loop_had_not_run`, `test_a_loop_silent_for_36_hours_was_not_an_error`, `test_the_boot_line_opened_the_loop_database_for_writing`.
> - **Live check:** after the first evening, `~/.trading-bot/rule_loop/latest.json` holds the session date, and `python scripts/rule_loop.py status` lists 23 rules (9 controls). The boot line names the last run.
> - **Rollback:** `launchctl bootout gui/$(id -u)/ai.wybe.tbot.rule-loop-nightly`, then remove the plist (`docs/ops/README.md` lines 102-103). Or set `rule_loop_enabled` false. A registered rule is retired with a `retired` line, never deleted.
> - **Touches:** shadow and record only. The nightly writes only `rule_loop.sqlite3`, `rule_loop/` and `rules/`, and places no order. · **Needs his word:** yes. `register` and the LaunchAgent are your commands. The pin-step commit is docs and tests only.
> - **Depends on / order:** E10 (#73) and the other shadow-row decisions first, or after the sitting. This is the first item of your section 9 "Tonight".

---

<a id="item-2"></a>

| **#2 · OD2** · R17 narrowed to the 2-day report window; Q4 date by hand |
|:--|
| Type: DECIDE (operator) · Linked: G1 |

**What you gave (detail)**

- **Decision:** R17 narrowed to the 2-day report window now; Q4 date confirmed by hand 2-4 Jan
- **Default if no answer:** bot stops 30 Dec and everything is refused from 27 Jan
- **Row:** G1

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:** R17 is `r17_no_premium_across_earnings` (`src/tbot/risk/rules.py:1261`). The calendar is `TSLA_SCHEDULE` (`src/tbot/data/events.py`); the Q4 row is at line 618 (`Q4 2026 earnings`, Wed 27 Jan 2027 16:05 ET, unconfirmed, `blackout_days_before=3`). The mode key is `earnings_blackout_mode` (`config.py:1376`, paper `same_day`, pinned `full` on prod, `R17_PINNED`).
> - **What the code does (read):** R17 has three halves, applied in this order.
>   1. **The window.** Inside an earnings window (3 days before the report to 1 day after), same_day mode refuses only from 14:00 ET on the report day. Everything else in the window is open.
>   2. **Coverage.** When the calendar cannot answer (`earnings_coverage(now)` not covered), R17 refuses everything. `_schedule_coverage` will not step over an unconfirmed row that has passed, so this starts at Thu 28 Jan 2027 16:06 ET unless a person confirms the Q4 date.
>   3. **The spanning half.** A contract that expires on or after the next report day is refused. It is lifted only INSIDE the same_day window. So from Wed 30 Dec 2026 to Fri 22 Jan 2027 (16 sessions), the contract `long_term` picks (nearest 28 days, which lives through 27 Jan) is refused.
> - **Your text against the code:** agrees on both dates. One addition: the picker returns ONE contract (nearest 28 DTE). A 14 to 26-day contract that expires before the report would pass R17, but the picker never offers it (see C6, #42). This is why `long_term` stops on those 16 sessions.
> - **Your words behind it (copied from the transcript):** 22 Nov 2026, 13:42:54 ET: "we are not having overnight trades 1st, you are keep tracking on the stock price once the market opens you look into the data befor eyou buy, what is the issue. i dont want that rule to be there remove it it have to trade all year". 13:46:29 ET: "'for items 5 it will trade all year right". This is item 17 of the build plan's list (A7, "`long_term` through the report windows"), which waits for your word.
> - **Already built:** same-day mode for every report (W3-R17, 22 Nov). The 15:30 ET flatten on the two days before a report and on the report day. The January procedure, written in the `TSLA_SCHEDULE` docstring (`events.py:636-660`). The paper/prod pin.
> - **Enhancement (two parts):**
>   1. **The 30 Dec - 22 Jan stop. Two ways; choose one:**
>      - **(a) Your G1 spec:** a new mode value `window_only`. It refuses from 14:00 on the report day until the report, and refuses any contract that expires inside the 2 trading days after the report. It stops refusing a contract only because it spans the report.
>      - **(b) My suggestion, smaller:** keep the spanning half, and let `pick_contract` (`paper_trading/compute/long_term.py`) skip expiries on or after the next report day, so it picks a 14 to 26-day contract.
>      - Both let `long_term` trade those 16 sessions. (b) keeps the measured rule (premium held across a report, -11%) intact and changes only which contract is chosen. (a) removes the rule for `long_term`, which is same-day only, so no lot is held through a report unless a sale fails.
>   2. **The 27 Jan cliff.** Keep the refusal. Do the January procedure: a person reads the Q4 date on 2 to 4 Jan and replaces the row in place. Your spec says "with no earnings row ahead, refuse nothing and WARN daily". I do not recommend that part: a stale calendar would then pass silently (CLAUDE.md section 2, "unknown is not zero"). A louder alarm from 15 Dec is safer (see D17, #63).
> - **Tests (named after the mistake):** `test_long_term_could_not_buy_for_16_sessions_before_the_q4_report`, `test_the_picker_offered_a_contract_that_lives_through_the_report`, `test_a_prod_profile_ran_window_only` (for (a)), `test_a_stale_calendar_was_passed_silently`.
> - **Live check:** on 30 Dec 2026 the refusal rows of `long_term` carry no "lives through Q4 2026 earnings" text, and an entry order carries an expiry before 27 Jan 2027.
> - **Rollback:** (a) one row: `earnings_blackout_mode` back to `same_day` (standing rollback row). (b) a code revert of the picker change.
> - **Touches:** paper buys (it allows entries that are refused today). · **Needs his word:** yes, a paper change, and you choose (a) or (b). The Q4 date is a person's reading in January.
> - **Depends on / order:** must be live before Wed 30 Dec 2026. Linked: G1 (#94), R-I (#125), D17 (#63), C6 (#42).

---

<a id="item-3"></a>

| **#3 · OD3** · Daily stop count (3 stops = done) on paper |
|:--|
| Type: DECIDE (operator) · Linked: C4, R-E |

**What you gave (detail)**

- **Decision:** Daily stop count (3 stops = done) on paper, reversing the 18 Nov "never stop"
- **Default if no answer:** unbounded bad days; record not measurable
- **Row:** C4, R-E

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:** the three loss halts (kill switch, drawdown halt, two-losing-days halt) are in `src/tbot/engine.py` (`_kill_switch`, `_drawdown_gate`, `_consecutive_loss_gate`; around lines 8040-8260). On paper they only log, because `paper_loss_halts_enabled` is False (`config.py:1330`; pinned True on prod, `PAPER_LOSS_HALTS_PINNED`). **No count of stops per day exists anywhere.**
> - **Your words this would reverse (copied in CLAUDE.md PAPER-LOSS-HALTS-OFF):** 18 Nov 2026, 10:32 ET: "And other thing is that paper trading is just for trading, right? It shouldn't stop." 12:00 ET: "I've told you in paper trading we don't need to write all these rules, but maybe for the real money we can have these rules." A daily stop count stops new `long_term` entries for the rest of a day, so it needs your new word.
> - **The real record (ledger, read only, round trips by exit reason):**
>   - Stops per day: 4 Nov 1, 10 Nov 2, 18 Nov 2, 19 Nov 2, **23 Nov 3**, **24 Nov 4**.
>   - **23 Nov:** the third stop came at 13:36:45. The lot after it (13:38:49, session end) made **+$9.86**. A 3-stop rule loses that.
>   - **24 Nov:** the third stop came at 12:40:36. Two lots came after it: the 12:45 call (stopped at 15:02:53, **-$145.13**) and a put bought at 15:21:53 (session end 15:41:09, **-$40.13**). A 3-stop rule avoids **-$185.26**.
>   - **Both days: +$175.40.** That is hindsight, 2 days, before any effect on later fills. Under the floor of 30: "noisy".
> - **Your text against the code:** agrees. One note: C4 says the worst day is "about 10 fills x $900". The real cap is R20 (10 entries a day) and R21 ($2,000 of open cost at any moment). So the worst day is about 10 stops of about $150 to $300 each, plus overshoot.
> - **Already built:** a pattern to copy. The profit-floor pause (`engine.py:2791-2800`, `_profit_floor_pause_left` at 9085) already refuses new `long_term` entries for N minutes after a floor sale. After a restart it reads the day's sales back from the ledger (`seed_profit_floor_sales`). The daily stop count uses the same two parts.
> - **Enhancement:** a new setting `long_term_max_stops_per_day` (default 0 = off, so nothing changes until you set it). Then:
>   - The engine counts `long_term_stop` exits of the Eastern day: live from its own exits, and at boot from `long_term_trades` and `order_events`.
>   - When the count reaches the setting, the candidate loop refuses a new `long_term` entry with the note `long_term: N stops today; no new entry` (a routine note, not red). Exits are not touched.
>   - It is separate from `paper_loss_halts_enabled` and does not change it. Prod: pinned to 3, or left at 0 because `long_term` is off on prod; your choice.
> - **Tests (named after the mistake):** `test_a_fourth_stop_day_kept_buying`, `test_a_restart_forgot_the_stops_of_the_day`, `test_the_stop_count_blocked_an_exit`, `test_a_stop_of_yesterday_counted_today` (Eastern date), `test_an_operator_sell_at_a_loss_counted_as_a_stop`.
> - **Live check:** the refusal note on the day of the third stop. The evening review prints stops per day and the refusals that followed.
> - **Rollback:** one row to SET: `long_term_max_stops_per_day` 0, then a restart.
> - **Touches:** paper buys (refusal only). · **Needs his word:** yes. It reverses your 18 Nov "It shouldn't stop" for `long_term` entries, and paper settings change on your word, one at a time.
> - **Depends on / order:** none. Your text gives the reason as measurability ("one 10-stop day swamps 30 sessions of evidence"), not safety. Linked: C4 (#40), R-E (#121), 15.3 "3 stops already today" (#173).

---

<a id="item-4"></a>

| **#4 · OD4** · One paper change per week, Sunday restart, pre-registered |
|:--|
| Type: DECIDE (operator) · Linked: E4, E5, H1 |

**What you gave (detail)**

- **Decision:** One paper change per week, Sunday restart, pre-registered
- **Default if no answer:** confounded changes continue
- **Row:** E4, E5, H1

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:**
>   - **Restarts:** the morning restart is the LaunchAgent `ai.wybe.tbot.morning-restart`. It runs `launchctl kickstart -k gui/501/ai.wybe.tbot` at 06:00 **every day**, weekends included, and it loads whatever code and settings rows are on disk. Nothing checks how many changes a restart brings.
>   - **Versions:** `long_term`'s parameter version (`strategy_parameter_version`) moves only when `config_sync --set` writes a tunable key, or when a person bumps it by hand.
>   - **Change record:** the change ledger `src/tbot/ops/change_ledger.py` (kinds `setting`, `retro`, `hand`, `auto`) refuses a `setting` row for a key that is not on the shadow allow-list. So it cannot record a paper change.
> - **The real record (ledger, read only):** `long_term` has versions 2 (19 Nov 06:18 ET), 3 (22 Nov 09:12 ET) and 4 (24 Nov 03:05 ET, the 15% stop row). The profit floor went live at the 07:03 ET restart of 24 Nov with **no version of its own**, so version 4 holds two changes (E5, #68). `~/.trading-bot/change_ledger.jsonl` **does not exist**: no daily review has ever written a row.
> - **Your text against the code:** agrees. "Sunday restart" needs one fact: there is no Sunday restart today. The bot restarts every day at 06:00, and a change goes live at the first restart after it reaches disk.
> - **Already built:** your approval gate for shadow steps (`scripts/approve_shadow_steps.py`, DR-LEARN). The version bump on `config_sync --set`. The one-setting-at-a-time rule for paper (CLAUDE.md section 4). Nothing enforces "one paper change per week".
> - **Enhancement (three parts):**
>   1. **A paper change record.** `docs/CHANGE-LEDGER.md`, one row per paper-affecting change (a settings row, or bot-loaded code that changes a buy or a sell). Each row holds: the change, your one-line approval with its time, the decision rule written BEFORE the data (your section 9 evidence rule), the version it starts, and the day it is judged.
>   2. **A version bump at every go-live** that changes paper `long_term`: code too, not only settings rows. `tier_promotion.bump_parameter_version`, called once by the go-live step, with the row's text as the reason.
>   3. **A pre-restart check (your INV-10, #163).** Before a go-live restart, a script compares the change record with the commits and rows since the last restart, and refuses if two paper changes would land together. The daily 06:00 restart cannot run that check itself: it is a plain `launchctl kickstart`. So the rule is a process rule for go-lives: merges and paper rows land only on the weekend, and they reach the bot at the next morning restart.
> - **Tests (named after the mistake):** `test_two_paper_changes_landed_in_one_restart`, `test_a_paper_change_had_no_version_of_its_own`, `test_a_paper_change_had_no_decision_rule_written_before_the_data`.
> - **Live check:** `strategy_parameter_version` gains exactly one row per weekly change, and each row has a line in `docs/CHANGE-LEDGER.md`.
> - **Rollback:** a process rule. Stop using it. Nothing in the bot changes.
> - **Touches:** process and record. It slows paper changes down; it does not change a decision. · **Needs his word:** yes. It limits how fast your own paper changes go live (today they go live the next morning).
> - **Depends on / order:** none. Linked: E4 (#67), E5 (#68), H1 (#102), R-J (#126), INV-10 (#163).

---

<a id="item-5"></a>

| **#5 · OD5** · Keep 15% as control and run @stop20 as an arm |
|:--|
| Type: DECIDE (operator) · Linked: E6 |

**What you gave (detail)**

- **Decision:** Keep 15% as the control and run @stop20 as an arm, rather than deciding Friday
- **Default if no answer:** a 4-day coin flip decides a rule
- **Row:** E6

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:**
>   - **Paper:** the live stop is the settings row `long_term_stop_fraction` 0.15, written 24 Nov 03:05:51 ET (CLAUDE.md LONG-TERM-STOP-15). The built-in default is 0.20 (`config.py`). CLAUDE.md says you decide to keep or revert it after the Fri 27 Nov 13:00 close.
>   - **Loop:** the control `rules/seed/long_term@base.json` says `stop_fraction` 0.15 (line 29). The arm `rules/seed/long_term@stop20.json` says 0.20, with one field of difference (the pin-step check confirms it). Both are in the K = 4 family of `docs/research/long-term-arms-preregistration-2026-11-24.md`.
> - **What the arm can tell you, and when:**
>   - The pre-registration reads it at exactly two looks: the 30th and the 60th paired judged session. A judged session with no lot counts as 0.00.
>   - If you register tonight (#1), the first paired session is Wed 25 Nov. The 30th is **Mon 11 Jan 2027 at the earliest**, and later for each degraded session.
>   - Until then the arm says "insufficient". A 4-day sample cannot decide it on Friday: your E6 says the days split 2-2.
> - **Your text against the code:** agrees, with two notes.
>   - The loop's control has **no profit floor** (the vocabulary has no floor rung), so the arm compares 15% and 20% on the strategy WITHOUT the floor. The live strategy has the floor. The result describes the stop, not the live strategy as a whole.
>   - The loop replays at about one book snapshot a minute. The live stop reads fresh bids every cycle (and the held read every 5 s in the idle gap). A stop the replay misses between snapshots is a known limit of the replay (strategies report, Appendix B section 8).
> - **Already built:** the arm file, the pre-registration, and the evening table that prints 15% beside 20% on the same lots (F14 of wave 5, section 5b of the daily review; hindsight, before fees). It has not been run for 24 Nov yet: the daily review runs on your "run the checks".
> - **Enhancement:**
>   - No code. Decide now that Friday is **not** a decision day: paper stays at 0.15, and `@stop20` runs as the arm from the sitting (#1).
>   - If you prefer 20% on paper, that is a separate one-row change (`config_sync --set long_term_stop_fraction=0.2`), and the control and the arm must then be re-made before the sitting: the control must be the live rule.
> - **Tests (named after the mistake):** none new. The pre-registration tests already pin the looks, the level and the one-field difference (`tests/test_long_term_arms_preregistration.py`).
> - **Live check:** `python scripts/rule_loop.py status` lists `long_term@stop20` as registered. The nightly report shows its paired count growing.
> - **Rollback:** retire the arm with a `retired` line (never delete it).
> - **Touches:** shadow and record only (the loop). Paper stays at 0.15 unless you write a row. · **Needs his word:** yes. Keeping 0.15 past Friday is your decision (CLAUDE.md LONG-TERM-STOP-15). Registering the arm is your command.
> - **Depends on / order:** #1 (the sitting). Linked: E6 (#69), B6 (#29, the 15% stop is about $4 of TSLA).

---

<a id="item-6"></a>

| **#6 · OD6** · Hold horizon for long_term |
|:--|
| Type: DECIDE (operator) · Linked: B11 |

**What you gave (detail)**

- **Decision:** Hold horizon for long_term: 1 hour, to close, or last 30 min
- **Default if no answer:** DTE and target stay mismatched
- **Row:** B11

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:** the hold today is "to the close". `long_term` sells at +15%, at -15%, by the profit floor, or by the same-day sale from 15:40 ET (`long_term_exits.decide`; LONG-TERM-SAME-DAY). The contract is 14 to 90 days out, nearest 28 (`config.py:1846-1848`). A 45-day `long_term_max_hold_days` remains only as a backstop. No setting holds a planned horizon.
> - **The real record (ledger, read only; same-day era 19-24 Nov, 25 lots):**
>   - The median hold is **38 minutes** (shortest 8, longest 206). 15 lots were held under 60 minutes, 9 for 60 to 180, and 1 over 180.
>   - By exit: 9 stops (median 35 min, -$1,461.16), 6 targets (median 36 min, +$739.20), 5 same-day sales (median 61 min, +$102.35), 5 operator Sells (median 38 min, +$334.33).
>   - So the trade is already a one-hour trade in practice. It pays for a 28-day contract (your B4, #27).
> - **Your text against the code:** agrees. One addition: the three horizons you name differ in what they need.
>   - **"1 hour"**: a time exit at entry + 60 minutes.
>   - **"to close"**: today's rule.
>   - **"last 30 min"**: the published pattern (first half-hour to last half-hour) is at the INDEX level (your section 10, Gao et al.). It also needs an entry at about 15:30, and `long_term` refuses entries from 15:29 (the last-entry buffer) and sells from 15:40. So "last 30 min" is a different strategy, not a horizon of this one.
> - **Already built:** the rule vocabulary already has `exit.max_hold_minutes` (`shadow_learning/rules/schema.py:125`, 1 to 129,600). For a `long_term` rule the replay maps it to the max-hold rung (`interpret.py:734`). So **a 60-minute arm needs no code**: a seed `long_term@hold60` that differs from `long_term@base` in `exit.max_hold_minutes` only (370 to 60).
> - **Enhancement:**
>   - **Now:** keep "to close" on paper. Changing the horizon with no evidence is one more unmeasured change.
>   - **Measure it two ways:** (1) the Phase 1 backtester tests 1 h, to close and last 30 min (your section 9, step 11); (2) a loop arm `long_term@hold60`. That arm is a fifth arm, so it needs a new pre-registration and a new trial (K = 4 is closed, line 55 of the note), and it should join the sitting of #1 only if the note is amended before the pin step.
>   - **When you decide:** a setting `long_term_hold_horizon_min` (default 0 = off, the "to close" rule today). With a value, the max-hold rung of `long_term_exits.decide` sells at entry + N minutes off a fresh printed bid. The DTE then follows the horizon (B4, #27).
> - **Tests (named after the mistake):** `test_a_one_hour_trade_held_a_28_day_contract_to_the_close` (record), `test_the_hold_horizon_sold_off_a_stale_bid`, `test_the_hold_horizon_skipped_the_stop`.
> - **Live check:** for the arm, the nightly report's paired sessions. For a paper setting, the exit reason `long_term_max_hold` on lots held N minutes.
> - **Rollback:** the setting back to 0, then a restart. The arm is retired with a `retired` line.
> - **Touches:** shadow (the arm) now. Paper sells later, only on your word. · **Needs his word:** yes. It is your DECIDE row. The arm needs your `register`; a fifth arm also needs a dated amendment of the pre-registration.
> - **Depends on / order:** the backtester (Phase 1, #136), or 30 paired sessions of the arm. Linked: B11 (#34), B4 (#27), B2 (#25).

---

<a id="item-7"></a>

| **#7 · OD7** · Drop opening_drive or keep it as the shadow control |
|:--|
| Type: DECIDE (operator) · Linked: F14 |

**What you gave (detail)**

- **Decision:** Drop opening_drive (same bet as long_term) or keep it as the shadow control
- **Default if no answer:** two names, one bet
- **Row:** F14

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:**
>   - **long_term:** its direction is `read_direction` (`src/tbot/paper_trading/compute/long_term.py:415`), with constants at lines 127-137 (0.15%, from minute 1, to minute 360, bars at most 3 old).
>   - **The drive:** it reads `read_drive` (`src/tbot/shadow_learning/compute/opening_drive.py:1157`) with the setting `opening_drive_move_threshold` 0.0015 (`config.py:1473`). It is `opening_drive_mode` `shadow` and is refused by its own confidence gate (earned 0.1857 against the 0.33 bar; DRIVE-LOCK).
> - **Your text against the code:** agrees. The module's own docstring (`long_term.py`, about lines 22-37) says `read_direction` is "the SAME rule the drive's read applied on paper that day". It was copied from the drive on 11 Nov 2026 (SEGREGATION Group B) so that a drive change cannot move `long_term`. It says plainly "A decoupling, not a better signal". So the two strategies read one signal.
> - **What the drive adds today (ledger, read only):**
>   - **What-if rows** (`opening_drive_confidence_refused`): 100 (18 Nov), 260 (19 Nov), 14 (20 Nov), 150 (23 Nov), 260 (24 Nov). They are graded by the flat one-hour hold (your E2, #65).
>   - **Test variants N0, L1 and L2:** 2 rows each on 24 Nov, the first since 29 Oct (wave 5, F8).
>   - **The loop's `opening_drive@base` and its two arms** (`@adx20`, `@inverse`). These replay from the bar files and do not need the bot's drive at all.
>   - The drive reads the chain and the bar series the cycle already has, so it adds no market-data request of its own (inferred from the call path, not measured).
> - **Already built:** the drive lock (it cannot act); DRIVE-EARN-BACK (the override is the only way back); the loop files and their pre-registration (DRIVE-ARMS).
> - **Enhancement (your two choices):**
>   - **(a) Drop it:** one row, `opening_drive_enabled` false. This stops the drive's reading, its what-if rows and its test variants. Its records stay. The loop's `opening_drive@base` and arms can still be registered: they replay from bars.
>   - **(b) Keep it** as the shadow control. Its what-if rows are the same signal on a different contract (shorter-dated, friction-gated), so once E2 re-grades them with a real ladder (#65), they become the cheapest "same signal, other contract" record for your B4 (DTE, #27). Until E2 they measure a one-hour hold nobody runs.
>   - **My suggestion:** (b) until E2 is built, then decide. This is a suggestion, not evidence.
> - **Tests (named after the mistake):** none for (a): the switch exists, and its off state is tested. For (b): nothing new.
> - **Live check:** (a) the boot log shows the drive OFF, and the `shadow_prediction` rows of `opening_drive_*` stop the next session. (b) nothing changes.
> - **Rollback:** (a) `opening_drive_enabled` true, then a restart.
> - **Touches:** shadow only. The drive places no order (mode `shadow`, the lock, the tier gate). · **Needs his word:** yes, it is your DECIDE row. A shadow switch still needs your yes on the day's list.
> - **Depends on / order:** E2 (#65) if you choose (b). Linked: F14 (#93), E12 (#75), E9 (#72).

---

<a id="item-8"></a>

| **#8 · OD8** · Approve the Phase 1 backtester and the Phase 2 data pull |
|:--|
| Type: DECIDE (operator) · Linked: 13.3 |

**What you gave (detail)**

- **Decision:** Approve the Phase 1 backtester and the Phase 2 constituent data pull (Webull non-display bars)
- **Default if no answer:** no gate can be judged
- **Row:** 13.3

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now (the parts a Phase 1 backtester can reuse; read):**
>   - `src/tbot/research/backtest.py`: a snapshot-driven options backtester (signals on closed bars, fills on the next one).
>   - `src/tbot/research/option_backtest.py`: the option-buying rules over real TSLA history with MODELLED prices.
>   - `src/tbot/research/intraday_exit_replay.py`: the live exit ladder, minute by minute, on recorded quotes (`ExitLadder`, `_ReplayBook`, `_risk_verdict`).
>   - `src/tbot/research/option_book_replay.py`: the ladder over the bot's own recorded option book.
>   - `src/tbot/research/fair_price_null.py`: the fair-price null of wave 5 (F12).
>   - `src/tbot/research/strategy.py` and `metrics.py`: `eliminate`, `compute_metrics`.
>   - The rule loop's forward replay (`shadow_learning/rules/research/replay.py`).
> - **The data on disk (measured, read only):**
>   - The recorded option book: 51 days, 238 MB (`~/.trading-bot/parquet/option_book`).
>   - Bar files: 104, TSLA from 28 Sep 2026, plus SPY and QQQ since today (`~/.trading-bot/bars`).
>   - The Databento cache: 160 files, 22 GB (bought OPRA quotes and the long minute tape; what each file holds was not opened for this item).
>   - The bought-data guard is $100; the 17 Nov plan counts $33.00 spent and $67.00 left.
> - **Your text against the code:** "Build research/backtest/" from nothing is not needed. The replay engine, the ladder replay, the cost gate, the fees and the fair-price model exist. What does **not** exist, as your 13.4 asks:
>   - a walk-forward runner (train 12 months, test 1, roll);
>   - the regime features (L1, #128);
>   - an `edge_ledger` table (#145);
>   - a fill model calibrated on the paper fills (C9, #45);
>   - a shares instrument;
>   - a report of every configuration tried with a Holm or White correction.
>   - Also (inferred from the module docstrings, not opened): the 1,743-session tape is underlying bars only; option prices before 28 Sep 2026 exist only where OPRA quotes were bought, so most of the history needs your Black-Scholes bridge (MODELLED, ranking only, as your 13.4 says).
> - **Phase 2 data (your words: top-20 QQQ constituents, 1-min, Webull non-display bars):**
>   - The market lane (wave 5, F16) reads SPY and QQQ with ONE batched `get_batch_history_bar` a cycle, for exactly that pair (`src/tbot/data/market_lane.py`).
>   - 20 more symbols means a new lane or a wider list, about 1 to 2 more batched requests a cycle. That is a bot-loaded change with its own breaker and window, like F16.
>   - **Not known:** how far back Webull serves 1-minute bars per symbol (the lane asks 1,200 bars at most). So years of constituent history may need a bought source, and its price is not known until a free estimate (`python -m tbot.data.databento_cli price`; it needs the key and the network; you arm every purchase).
> - **Already built:** the pieces above, and the forward recording of SPY and QQQ since 24 Nov.
> - **Enhancement (what your yes would start):**
>   1. **Phase 1, research only, nothing the bot loads:** `src/tbot/research/backtest_wf.py` (walk-forward runner) over the existing replay pieces, plus the `edge_ledger` table in its OWN database (not the live ledger), plus the fill model (#45). Gate as you wrote it: reproduce the 37 real lots within fees first.
>   2. **Phase 2:** (a) a free price estimate for constituent history; (b) a forward constituent lane, built like F16 (record only, pinned off on prod, its own breaker).
> - **Tests (named after the mistake):** `test_the_backtest_used_a_bar_before_it_was_final`, `test_a_parameter_sweep_reported_no_count_of_configurations`, `test_a_modelled_price_enabled_a_rule`, `test_the_backtest_did_not_reproduce_the_37_real_lots`.
> - **Live check:** Phase 1: a report that matches the 37 real lots within fees. Phase 2: the lane's boot line and its bar files.
> - **Rollback:** Phase 1 is a research script and needs none. Phase 2: one row (a new `*_enabled` key), as F16.
> - **Touches:** research and record. Phase 2 adds market-data requests. · **Needs his word:** yes. Phase 1 is a build of about two weeks; Phase 2 adds load on the Webull key, and bought data needs your arming.
> - **Depends on / order:** C9 (#45) and E2 (#65) feed it. Linked: Phase 1 (#136), Phase 2 (#137), Backtester spec (#141), Kill 1 (#148), OD9 (#9).

---

<a id="item-9"></a>

| **#9 · OD9** · If Phase 1 says no, paper moves to shares/index |
|:--|
| Type: DECIDE (operator) · Linked: 13.5 |

**What you gave (detail)**

- **Decision:** Accept that if Phase 1 says no, paper moves to the shares/index track
- **Default if no answer:** long_term keeps trading a measured-negative trade
- **Row:** 13.5

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:** the whole order path is built for options only.
>   - `Leg.quote` is an `OptionQuote` (`src/tbot/risk/order.py:32-33`).
>   - The Webull adapter writes `"instrument_type": "OPTION"` in both order builders (`src/tbot/broker/webull.py:2710` and `:4751`).
>   - Every risk rule (R1 to R22) reads option fields: premium, delta, spread, expiry.
>   - The bot reads TSLA stock prices (the stock print, the bars) but has no path to buy or sell shares, TSLL or TSLS.
> - **Your text against the code:** agrees, with one fact to add. "Paper moves to the shares/index track" is not a settings change. It is a new instrument path end to end:
>   - a stock order builder in the adapter;
>   - an equity leg type;
>   - risk rules for a stock position (size by stop distance, as your L5 says, #132);
>   - an exit ladder in stock terms;
>   - fees for shares;
>   - the ledger and post-mortem for a non-option fill.
>   - Also (not known): whether the Webull paper sandbox accepts stock orders for this app key. It must be tested once, by hand, with the bot stopped.
>   - It reverses an earlier decision: the 17 Nov plan (section 6) lists "trading the stock" among the choices declined on 16 Nov. A yes needs a dated CLAUDE.md entry with your words.
> - **Already built:** nothing for shares. The record-only SPY and QQQ lane (F16) gives the index bars a backtest needs.
> - **Enhancement:**
>   - **Now:** your decision is a rule written before the data ("if Phase 1 says no, then shares/index"). Write it as kill criterion 1 (#148) in `docs/CHANGE-LEDGER.md` (#4), dated, so it is not argued later.
>   - **Then, in order:** (1) a shadow-only shares grader (your B4 spec already asks for `long_term@shares` in the grader); (2) only after the gate, a paper path with its own entry in CLAUDE.md, its own pin (off on prod), and a measured sandbox test of one stock order.
> - **Tests (named after the mistake):** `test_a_stock_order_went_through_an_option_rule`, `test_the_shares_grader_used_option_fees`, `test_a_prod_profile_could_send_a_stock_order`.
> - **Live check:** for the shadow grader, rows of the shares instrument beside the option rows for the same signal.
> - **Rollback:** the decision is a written rule; the shadow grader is record only.
> - **Touches:** today nothing. Later, a new paper instrument, which is a large money-path change. · **Needs his word:** yes, your DECIDE row. Each later step needs its own yes.
> - **Depends on / order:** Phase 1 (#136) and its gate (#148). Linked: L3 (#130), B4 (#27), OD8 (#8).

---

<a id="item-10"></a>

| **#10 · OD10** · Approve the premium-selling research track |
|:--|
| Type: DECIDE (operator) · Linked: 13.3 Phase 5 |

**What you gave (detail)**

- **Decision:** Approve the premium-selling research track as a separate family
- **Default if no answer:** the only documented options edge stays unused
- **Row:** 13.3 Phase 5

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:** a record-only premium-selling shadow already exists: `src/tbot/shadow_learning/research/vrp_shadow.py` (S4, 8 Nov 2026), table `vrp_shadow_structure`.
>   - It opens 8 standard short-premium structures on TSLA each session and closes them the SAME session.
>   - It prices them by crossing the bid and the ask (`bid_ask_cross_v1`).
>   - Its docstring says the same-day close forfeits the overnight theta and vega carry that a real premium-selling desk relies on.
> - **Its record (ledger, read only; 16 sessions, 9 to 24 Nov; 16 rows per structure, all resolved; `realized_pnl` sums as the table stores them, sizing not checked):**
>
>   | Structure | Kind | Wins | Sum |
>   |:--|:--|--:|--:|
>   | cash-secured put | undefined risk | 6 | +1,601 |
>   | short straddle | undefined risk | 6 | +1,230 |
>   | short strangle 25d | undefined risk | 4 | +786 |
>   | short strangle 16d | undefined risk | 5 | +606 |
>   | bear call spread | defined risk | 4 | -31 |
>   | iron condor | defined risk | 2 | -128 |
>   | bull put spread | defined risk | 1 | -290 |
>   | iron butterfly | defined risk | 1 | -1,810 |
>
>   - The undefined-risk ones won and the defined-risk ones lost, on 16 sessions, one regime, same-day, before fees. Under the floor of 30: "insufficient".
> - **Your text against the code:** agrees that the family is unused for trading. Two facts to add:
>   1. **It reverses two earlier decisions.** Your 16 Nov scope decision, as the 17 Nov plan records it (section 1), was TSLA single-leg long options only. The 17 Nov plan lists "SPY/QQQ, defined-risk structures, trading the stock" as declined on 16 Nov. A yes here needs a dated CLAUDE.md entry with your words.
>   2. **The evidence you cite (Carr and Wu) is about holding the premium over days.** The bot flattens every lot the same day. A premium family that holds overnight is a new exception to the same-day rule, with its own tail risk (your 13.3 Phase 5 asks for a separate risk model).
> - **Already built:** the shadow above (same-day only, TSLA only). R12 (`rules.py:918`) refuses an uncovered short leg, so a paper spread would pass R12 only if every short leg is covered. No path orders multi-leg spreads today (one leg per `long_term` order).
> - **Enhancement (if you say yes, research only first):**
>   1. A second shadow arm in `vrp_shadow.py` that holds defined-risk credit spreads on QQQ and SPY to their expiry or a stop, priced off the recorded chain (an SPY/QQQ option chain is not recorded today; only their bars are, so this needs a chain read first).
>   2. The backtester (#136) for the same structures, sized so a max-loss day is under 2% of the float.
>   3. Paper only after the gate of #136, with its own pin (off on prod).
> - **Tests (named after the mistake):** `test_a_short_leg_was_uncovered`, `test_a_spread_was_held_through_a_report`, `test_a_max_loss_day_was_over_2_percent_of_the_float`.
> - **Live check:** shadow rows of the new arm beside the 8 same-day structures.
> - **Rollback:** the arm's switch (record only).
> - **Touches:** research and shadow; later a new paper family. · **Needs his word:** yes, your DECIDE row; it reverses the 16 Nov scope.
> - **Depends on / order:** Phase 1 (#136); an SPY/QQQ option chain read. Linked: Phase 5 (#140), L3 (#130), Kill 5 (#152).

---

<a id="item-11"></a>

| **#11 · OD11** · 'Flat by evidence' is a trade |
|:--|
| Type: DECIDE (operator) · Linked: 13.6, H3 |

**What you gave (detail)**

- **Decision:** Accept this as the rule: "flat by evidence" is a trade; the bot does not have to trade every day
- **Default if no answer:** "make it trade" keeps generating cost, not data
- **Row:** 13.6, H3

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:** nothing in the bot forces a trade. `long_term` buys only when its direction reads up or down and every risk rule passes; on other cycles it is flat. The pressure to trade is in your rules for the review and in your words.
>   - **Daily review rule 4** (`docs/rules-daily/README.md` lines 37-45): "A shadow strategy with no trade gets a looser rule". Your words (21 Nov 2026, 19:40:04 ET): "every day check if traded or not if not change rules". Amended 22 Nov (DR-LEARN): a no-trade day must first say WHY, and loosens only a dial whose step would let at least one RECORDED near-miss through.
>   - **Your words on paper trading** (copied in CLAUDE.md): 21 Nov 2026, 19:47:11 ET: "anyway we look at all the values right it shouldnt stop trading it have to trade whateevr it is". 22 Nov 2026, 13:42:54 ET: "it have to trade all year" (#2).
> - **Your text against the code:** agrees. "Flat by evidence is a trade" changes YOUR rules, not the code. Two places would change:
>   1. **Rule 4** of the daily review. A day with no trade would no longer be a reason to loosen by itself. A loosen step would need evidence that the refused trades would have WON (DR-LEARN's `loosen_test` in `src/tbot/research/practice_splits.py` already asks that for the split list; rule 4's reach test asks only that a near-miss exists, not that it would have won).
>   2. **The words "it have to trade all year".** #2 (R17) stays a separate question: trading through the report window is about a calendar rule, not about trading when the signal says nothing.
> - **Already built:** the "why no trade" block in the daily review (DR-LEARN); the reach test (a loosen needs a recorded near-miss); the split list with its own `loosen_test`; the profit lock ("Not stopping it" stands: the lock leaves the rules alone).
> - **Enhancement (if you say yes):**
>   - **Rule 4:** a no-trade day loosens only when `loosen_test` passes for that dial (the near-miss windows are above the hurdle, n of at least 5 on 3 sessions). Otherwise the day file says "flat by evidence: no step".
>   - **The same sentence on the review and the page**, so a flat day is shown as a result and not as a fault.
>   - Code: `src/tbot/research/rule_review.py` (`decide`, the rule-4 branch) and the day-file text in `rule_review_record.py`. Review only; nothing the bot loads.
> - **Tests (named after the mistake):** `test_a_no_trade_day_loosened_a_dial_whose_near_misses_lost`, `test_a_flat_day_was_shown_as_a_fault`.
> - **Live check:** the day file of a no-trade day says "flat by evidence: no step" when the near-misses lost.
> - **Rollback:** a code revert of the review (nothing the bot loads).
> - **Touches:** the daily review (shadow steps only). · **Needs his word:** yes. It changes your rule 4 of 21 Nov and your words of 21 and 22 Nov.
> - **Depends on / order:** E2 (#65): until the what-if rows are graded by the real ladder, "the near-misses would have lost" is measured on the flat one-hour hold. Linked: 13.6 (#153), H3 (#104).

## A. Signal (decides the sign of P&L)

---

<a id="item-12"></a>

| **#12 · A1** · Direction is a level against the open, not a trend |
|:--|
| Type: ARM / DECIDE · Confidence: C $ · Linked: A4, A12 |

**What you gave (detail)**

- **Gap:** Direction = sign of (last closed close - 09:30 open), threshold 0.15%. A level, not a trend; cannot tell a day that keeps going from one that turns
- **Evidence:** Report 5.2; 23 Nov "up" 230/230 cycles; 24 Nov 4 flips
- **Confidence:** C $
- **Resolution:** Backtest first (1,743 tape sessions, option model, fees): level-vs-open vs opening-range breakout (15/30 min) vs VWAP side vs QQQ-relative vs do-nothing. Ship nothing until one beats do-nothing after costs, n >= 30 sessions. If none does: retire options on this signal
- **Type:** ARM / DECIDE
- **Spec (your section 14):** A1 / A4 / A12 — direction is a level, no edge. Where: src/tbot/strategies/long_term.py read_direction (report lines 415-511; threshold constant DIRECTION_MOVE_THRESHOLD at 127; _MOVE_EPS near 137). Now: returns up/down when |close - open09:30| / open >= 0.0015. Change: no edit to the rule itself in Phase 0. The rule becomes the control in the edge ledger (13.4). Phase 1 builds the backtester and runs the candidates against it. Only a candidate that passes the gate replaces it. Settings: none now. Tests: none now. Live check: none. Rollback: n/a. Class: none. Reason this is not a code change: the report already shows no price-bar filter beat it on 1,173 sessions; changing the rule by hand would be the same mistake again.
- **Also in your text:**
  - Section 9, next 2 weeks, step 11: The backtest (A1/A2/B4): 1,743 tape sessions, option model, fees, fill model. Candidates: level-vs-open (current), opening-range breakout 5/15/30 min, VWAP side, QQQ-relative, first-half-hour sign held to the last half-hour only (the one pattern with published support), do-nothing. Horizon: 1 h, to close, last 30 min. Instrument: options at 2/7/21/28 DTE, and shares. This decides whether long_term keeps trading options at all
  - Other rows or specs that name it: A4, A5, B3, B5, A12.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:** `read_direction` (`src/tbot/paper_trading/compute/long_term.py:415-511`); constants at lines 127-137. Read, the rule is:
>   - **Open:** the open of the one-minute bar stamped exactly at the official open (09:30).
>   - **Last price:** the close of the newest CLOSED bar of this session, at most 3 bars old.
>   - **Move:** last price minus open, over open.
>   - **Direction:** "up" when move ≥ +0.15%, "down" when move ≤ -0.15%, else none. Read only from minute 1 to minute 360 (09:31-15:30, or the early close).
>   - **Nothing else is read:** no trend, slope, volume, IV, market or gap. The docstring says "A decoupling, not a better signal" and "UNPROVEN".
> - **Your text against the code:** agrees, word for word. One point to add: the sign is re-read EVERY cycle (60 s). On a one-way day it holds 230 of 230 cycles (23 Nov). On chop it flips. That is A4 (#15) and A8 (#19).
> - **Already built (what can test alternatives today):**
>   - **The research ledger:** no first-hour reading predicts after minute 60 (1,743 sessions); 0 of 11 dead-family signals on 1,173 sessions (your A12, #23).
>   - **The rule loop:** 6 `long_term` rules were registered on 19 Nov as observed: `@inverse`, `@impulse_calls`, `@impulse_fade_puts`, `@range_high_calls`, `@range_low_calls`, `@vwap_above_calls`. Read from `~/.trading-bot/rules/registered/`, they are FILTERS on top of this same direction (base `long_term`), plus one flip. They are not other signals. They have never been replayed, because the loop never ran (#1).
>   - **Rule vocabulary 4** (wave 5) adds the 15- and 30-minute returns and the gap as features, for rule files only.
> - **Enhancement:**
>   1. **Your test, as you wrote it:** the Phase 1 backtester (#136) compares the current rule, opening-range breakout (5, 15, 30 min), VWAP side, QQQ-relative, first half-hour → last half-hour, and do-nothing, after costs, on shares and on options.
>      - The current rule must be the control, read by `read_direction` itself (not a copy), so the backtest tests the code that trades.
>      - Opening-range breakout, QQQ-relative and first half-hour → last half-hour are NOT in the rule vocabulary today. They need new features or a separate signal module in the backtester.
>   2. **Your decision after the gate (DECIDE):** if no candidate beats do-nothing after costs with n ≥ 30 sessions, stop trading options on this signal (your OD9, #9, and Kill 1, #148).
>   3. **Meanwhile:** start the loop (#1), so the 6 filters already registered get forward evidence at no cost.
> - **Tests (named after the mistake):** `test_the_backtest_control_was_a_copy_not_read_direction`, `test_an_alternative_signal_read_a_bar_before_it_closed`, `test_do_nothing_was_left_out_of_the_comparison`.
> - **Live check:** the backtester's report holds one row per (signal, horizon, instrument), each with n, mean after costs, SE and the count of configurations tried.
> - **Rollback:** research only; nothing to roll back.
> - **Touches:** research. A paper change only after the gate, on your word. · **Needs his word:** yes for the build (#8) and for the decision after the gate.
> - **Depends on / order:** #8 (OD8), C9 fill model (#45), E2 (#65). Linked: A2 (#13), A4 (#15), A12 (#23), section 9 step 11.

---

<a id="item-13"></a>

| **#13 · A2** · The 0.15% threshold is noise-sized |
|:--|
| Type: ARM · Confidence: H $ |

**What you gave (detail)**

- **Gap:** 0.15% of $380 = $0.57, less than one minute's noise; the sign is "on" within minutes on any day
- **Evidence:** 5.2; 12.1 "crossed in minutes on almost any day"
- **Confidence:** H $
- **Resolution:** Make the threshold a setting; backtest 0.5%, 1.0%, ATR-scaled
- **Type:** ARM
- **Spec (your section 14):** A2 — threshold is noise-sized. Where: long_term.py:127 (DIRECTION_MOVE_THRESHOLD = 0.0015). Change: read from a setting long_term_move_threshold (default 0.0015 so nothing changes), range 0.0010-0.0300, registered in src/tbot/config.py DEFAULTS with a range entry and in ACKNOWLEDGED_SHADOW_ROWS only if a shadow row is set. Tests: unit test that the setting is read and the default reproduces current behaviour on a recorded day (replay 24 Nov: same 5 entries). Live check: boot line prints the value. Rollback: delete the row; default is the old constant. Class: buys (no change at default).
- **Also in your text:**
  - Section 9, next 2 weeks, step 11: The backtest (A1/A2/B4): 1,743 tape sessions, option model, fees, fill model. Candidates: level-vs-open (current), opening-range breakout 5/15/30 min, VWAP side, QQQ-relative, first-half-hour sign held to the last half-hour only (the one pattern with published support), do-nothing. Horizon: 1 h, to close, last 30 min. Instrument: options at 2/7/21/28 DTE, and shares. This decides whether long_term keeps trading options at all
  - Section 11, the 12:45 call (24 Nov 12:45, 18 Dec 415C, -12.7% at 13:46): Bought at +0.21% from the open (the smallest possible signal) after a whipsaw Gap: A2. Enhancement: Threshold above noise. Status: ARM.
  - Section 11, what each enhancement would have done (19-24 Nov), Threshold above noise (A2): losers avoided or cut: the 12:45 call; winners lost: unknown; net: unknown; reading: Backtest
  - Section 12, 'Rules that are NOT hard rules (bets; arm first)': listed there.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:** `DIRECTION_MOVE_THRESHOLD = 0.0015` (`src/tbot/paper_trading/compute/long_term.py:127`), a module constant read by `read_direction` at line 503 (`if abs(move) + _MOVE_EPS < DIRECTION_MOVE_THRESHOLD`). It is pinned by `tests/test_long_term_compute.py::test_long_terms_own_direction_numbers_are_pinned`. It is not a setting: the module comment says making it a dial "is a separate decision for the operator".
> - **Measured for this item (hindsight; the bot's own 1-minute bar files of 9 to 24 Nov, 12 sessions; the rule replayed on the close of each closed bar from 09:31 to 15:30):**
>
>   | Day | Open → close | 0.15%: first / flips / on | 0.5%: first / flips / on | 1.0%: first / flips / on |
>   |:--|--:|:--|:--|:--|
>   | 13 Nov | -2.91% | 09:31 down / 2 / 100% | 09:31 down / 0 / 100% | 09:35 down / 0 / 99% |
>   | 16 Nov | -1.90% | 09:31 up / 3 / 99% | 09:34 down / 2 / 98% | 09:47 down / 0 / 96% |
>   | 18 Nov | -0.38% | 09:31 up / 7 / 91% | 09:31 up / 1 / 54% | 09:35 down / 0 / 24% |
>   | 20 Nov | -6.59% | 09:31 down / 2 / 97% | 09:31 down / 2 / 92% | 09:31 down / 0 / 88% |
>   | 23 Nov | +2.83% | 09:31 up / 0 / 100% | 09:31 up / 0 / 100% | 09:33 up / 0 / 99% |
>   | 24 Nov | +0.21% | 09:32 down / 8 / 73% | 09:34 up / 1 / 49% | 09:36 up / 1 / 28% |
>
>   - "On" is the share of minutes with a direction. "Flips" counts changes between up and down. The other 6 days had 0 to 1 flips at every level.
>   - At 0.15% the rule has a direction on 91% to 100% of minutes on 11 of 12 days.
>   - A higher level cuts the flips on choppy days (24 Nov: 8 → 1; 18 Nov: 7 → 0).
>   - **It changes nothing on 23 Nov** (the gap day: "up" from 09:31 to 09:33 at every level, 0 flips). On that day TSLA stayed above its open while it fell from its high, so a level rule of ANY size reads "up".
> - **Your text against the code:** agrees ($0.57 at $380). One addition: a higher level also makes every entry LATER in a move. Your A5 (#16) says entries are already late, so the two pull against each other. Only the backtest (#12) can weigh them.
> - **Already built:** nothing that varies the level. The rule loop has `move_from_open_pct` with grid points ±0.5 and ±1.0 (`shadow_learning/rules/vocabulary.py:215`). It is signed, so a both-sides arm (|move| ≥ 0.5%) needs either two files (calls and puts, two fields different from the control, which breaks the one-field rule) or a new absolute feature (vocabulary 5). It sits in the dead family "direction filters on tape", so an arm needs a `stated_reason`.
> - **Enhancement (your spec):** a setting `long_term_move_threshold` (default 0.0015, so nothing changes; bounds 0.0010 to 0.0300 in `storage/config_table.BOUNDS`), read by `read_direction` through `config`; the boot line prints it; the pinned test then pins the default, not the constant. Test the levels in the backtester (#12) and as a loop arm, not on paper first.
> - **Tests (named after the mistake):** `test_the_threshold_setting_was_ignored_by_read_direction`, `test_the_default_threshold_changed_a_recorded_day` (replay 24 Nov: the same 6 entries), `test_a_threshold_outside_its_bounds_was_accepted`.
> - **Live check:** the `long_term` boot line names the threshold and its source.
> - **Rollback:** delete the row (the default is today's 0.0015).
> - **Touches:** paper buys only if you set a row; none at the default. · **Needs his word:** yes for any value other than 0.0015 (a paper setting).
> - **Depends on / order:** A11 (#22) does the same for all four constants; do them together. Linked: A1 (#12), A5 (#16), the 12:45 call of 24 Nov (bought at +0.21%; section 11).

---

<a id="item-14"></a>

| **#14 · A3** · The open is the 09:30 bar's first print, not the official open |
|:--|
| Type: FIX · Confidence: C |

**What you gave (detail)**

- **Gap:** The "open" is the 09:30 bar's first print, off the vendor open by $0.11-$0.69 against a $1.10 trigger: half the trigger is noise
- **Evidence:** 6.8 item 2
- **Confidence:** C
- **Resolution:** Anchor on the exchange official open (or 1-min VWAP of the 09:30 bar)
- **Type:** FIX
- **Spec (your section 14):** A3 — bar-open vs official open. Where: long_term.py:481-484 (reads open of the bar stamped 09:30) and shadow_learning/compute/opening_drive.py:1038-1062. Now: the open is the first print of the 09:30 bar. Change: add official_open to the stock quote path (app.py stock quote, VERIFY which field Webull's snapshot carries for the session open; if none, use the 09:30 bar's VWAP = sum(price x volume)/sum(volume) from the 1-min bar if the bar book carries volume, VERIFY in webull_bars.py). read_direction uses official_open when present, else the current field, and records which in meta.long_term.open_source. Tests: unit test with a synthetic 09:30 bar where open != VWAP; replay 23 Nov and 24 Nov and diff the entries (expect 0-1 changes). Live check: open_source on every entry order. Rollback: setting long_term_open_source = bar_open. Class: buys.
- **Also in your text:**
  - Other rows or specs that name it: A6, A9.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:**
>   - **long_term:** `read_direction` takes the open of the bar stamped exactly at the official open (`src/tbot/paper_trading/compute/long_term.py:481-484`).
>   - **The drive:** it does the same (`official_open_price`, `src/tbot/shadow_learning/compute/opening_drive.py:1038`).
>   - **The vendor's open is ALREADY read:** `WebullQuotes` keeps the stock snapshot's `open` (`src/tbot/data/webull_quotes.py:3088`, `StockPrint.open`), and `vendor_open` / `vendor_open_reading` (lines 1240-1290) judge whether it is today's.
>   - **And recorded:** the drive writes both opens on every read as an INFO log line `open_basis:` (`OpenBasis`, "a record, never an input").
> - **Measured for this item (the bot log, read only; every `open_basis:` line):** 25 sessions from 14 Oct to 24 Nov 2026 have the line. **On every line of every one of them the difference is $0.00**: the 09:30 bar's open equals Webull's published open. Example, 24 Nov: bar 383.89, vendor 383.89.
> - **Your text against the code:** **out of date.**
>   - The $0.11 to $0.69 differences come from `docs/open-basis.md` (lines 11-16): four sessions, 29 Sep to 2 Oct 2026, with "one same-vendor capture taken next morning, no in-session capture of a vendor open at all" (its own words). The first `open_basis:` line in the current log is from 14 Oct.
>   - Since 14 Oct the two opens are the same number.
>   - The "$1.10 trigger" in that note is the drive's old 0.30% threshold. At today's 0.15% the trigger is about $0.56 to $0.62 (the `trigger=` field of the same lines).
>   - **Not verified:** that Webull's published open is the exchange's official opening-auction print. No other source was compared for this item.
> - **Already built:** both opens, read and recorded every drive read, since 14 Oct (`open_basis:`).
> - **Enhancement:**
>   - **No change of anchor is needed now.** The record shows no difference to fix.
>   - Keep the record. Also log it for `long_term`'s own reads (today only the drive's read writes `open_basis:`; if the drive is dropped, #7, the record stops).
>   - Use the vendor open as the FALLBACK when the 09:30 bar is missing (A9, #20), with `meta.long_term.open_source` on each entry order (your spec).
> - **Tests (named after the mistake):** `test_the_open_basis_record_stopped_when_the_drive_was_off`, `test_an_entry_did_not_say_which_open_it_measured_from`.
> - **Live check:** `grep open_basis logs/tbot.err.log` shows a line on each session day, also with the drive off.
> - **Rollback:** a record line only; a code revert.
> - **Touches:** record (and buys only through the A9 fallback). · **Needs his word:** yes, on your list (your rule of 22 Nov: no live change before your go-ahead), even for the record line, because the bot loads it. The A9 fallback also changes when `long_term` can buy.
> - **Depends on / order:** A9 (#20). Linked: #7 (OD7), INV-04 (#157).

---

<a id="item-15"></a>

| **#15 · A4** · After a gap the sign never flips; on chop it flips 4 times |
|:--|
| Type: - · Confidence: C $ · Linked: A1, A12 |

**What you gave (detail)**

- **Gap:** After a gap the sign never flips; on chop it flips 4x
- **Evidence:** 23 Nov; 24 Nov
- **Confidence:** C $
- **Resolution:** Same as A1
- **Type:** -
- **Spec (your section 14):** A1 / A4 / A12 — direction is a level, no edge. Where: src/tbot/strategies/long_term.py read_direction (report lines 415-511; threshold constant DIRECTION_MOVE_THRESHOLD at 127; _MOVE_EPS near 137). Now: returns up/down when |close - open09:30| / open >= 0.0015. Change: no edit to the rule itself in Phase 0. The rule becomes the control in the edge ledger (13.4). Phase 1 builds the backtester and runs the candidates against it. Only a candidate that passes the gate replaces it. Settings: none now. Tests: none now. Live check: none. Rollback: n/a. Class: none. Reason this is not a code change: the report already shows no price-bar filter beat it on 1,173 sessions; changing the rule by hand would be the same mistake again.
- **Also in your text:**
  - Other rows or specs that name it: A1, A12.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:** the same `read_direction` (`long_term.py:415-511`). It measures from the 09:30 open "never from the previous close (the overnight gap is not a move this session made)" (its docstring, gate 5). So the gap is invisible to the rule, and after a large gap the level stays on one side of the open for the whole day.
> - **Measured (the replay of #13, closed 1-minute bars, 09:31-15:30, at 0.15%):**
>   - **23 Nov** (gap +8.39% from the prior close): "up" from 09:31, **0 flips**, a direction on 100% of minutes.
>   - **24 Nov:** **8 flips** (at 09:34, 10:08, 12:45, 12:54, 12:57, 13:39, 14:16, 14:37), a direction on 73% of minutes; 6 of them by 13:47. Your "4 flips" (from the report) is a smaller count. The live rule reads once a cycle and some flips last about a minute, so a count from the live reads can be lower (inferred, not checked against the log).
>   - **18 Nov:** 7 flips. The other 9 days: 0 to 3.
> - **Your text against the code:** agrees. Your resolution is "Same as A1", so the build is #12 (the backtest) and the level question of #13.
> - **Already built:**
>   - Rule vocabulary 4 (wave 5) adds `gap_pct` (the 09:30 open over the previous session's last close) and the 15- and 30-minute returns as rule features. So a loop arm can test "no calls after a gap over X%" or "only when the last 15 minutes agree".
>   - Both sit in the dead family "direction filters on tape", so an arm needs a `stated_reason`. The ledger also lists "skipping gap days" as already tested (your section 9, "What is NOT a fix").
> - **Enhancement:**
>   - No paper change. The question "does the rule know a day that keeps going from one that turns?" is the backtest's (#12).
>   - For the loop, the cheapest test is one arm `long_term@ret15_agrees` (the last 15 minutes in the same direction as the move from the open), with one field more than the control. It needs a new pre-registration (K = 4 is closed) and your `register`.
> - **Tests (named after the mistake):** none for code. For an arm: `test_the_arm_differed_from_its_control_in_more_than_one_field` (exists in the arm tests).
> - **Live check:** the nightly report's paired sessions of the arm.
> - **Rollback:** retire the arm with a `retired` line.
> - **Touches:** shadow only. · **Needs his word:** yes, a new arm needs your `register` (and the pre-registration amended).
> - **Depends on / order:** #1, #12. Linked: A1 (#12), A2 (#13), A6 (#17).

---

<a id="item-16"></a>

| **#16 · A5** · No late-in-the-move check (retire, do not rebuild) |
|:--|
| Type: RETIRE · Confidence: C $ · Linked: A1, F5, G2 |

**What you gave (detail)**

- **Gap:** No "late in the move" check: buys at 65-72% of open-to-high; 24 Nov call 2 min before the high
- **Evidence:** App. B G2
- **Confidence:** C $
- **Resolution:** Extension cap already tested worse in 8 of 9 sets: do not rebuild it; retire A1 instead
- **Type:** RETIRE
- **Spec (your section 14):** A5 — late-in-move. No build. Record only: the entry record (F5, live) already stores "climb made". Phase 1 tests it as a feature. Class: none.
- **Also in your text:**
  - Section 11, lot 87 (19 Nov 12:18, 18 Dec 340P, -$195.13): Bought at -4.09% from the open, 12 min after the day's low (12:06); put IV at its peak; afternoon went flat Gap: A5, A7. Enhancement: Late-in-move check (tested dead); IV-rank gate. Status: Open (ARM).
  - Section 11, lot 104 (24 Nov 11:37, 24 Dec 330P, -$120.13): Bought while 105 was open and losing (stacking), 4 min before the day's low Gap: C1, A5. Enhancement: @one_lot. Status: ARM.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:** no rule in `long_term` reads where the price sits in the day's move. The entry RECORD does, since the wave-5 go-live (24 Nov, F5, `meta.long_term.entry_record.tape`: `from_open`, `high_so_far`, `low_so_far`, `off_high`, `off_low`, `range_pos`). It is record only; nothing that decides reads it (CLAUDE.md LONG-TERM-ENTRY-RECORD).
> - **Measured (ledger, read only; the 6 entry records of 24 Nov, the first day they exist):**
>
>   | Bought (ET) | Side | Move from open | Range position | Off the high | Chart momentum | Drive chart gate | IV rank | Net |
>   |:--|:--|--:|--:|--:|:--|:--|--:|--:|
>   | 09:34 | call | +0.59% | 0.95 | -0.08% | falling | veto | 0.76 | -185.13 |
>   | 10:14 | put | -0.17% | 0.29 | -1.76% | flat | pass | 0.88 | +149.86 |
>   | 10:28 | put | -1.60% | 0.02 | -3.16% | falling | pass | 0.87 | -85.12 |
>   | 11:37 | put | -2.03% | 0.02 | -3.59% | falling | veto | 0.92 | -120.13 |
>   | 12:45 | call | +0.21% | 0.63 | -1.38% | rising | veto | 0.81 | -145.13 |
>   | 15:21 | put | -0.50% | 0.44 | -2.08% | falling | veto | 0.85 | -40.13 |
>
>   - Two puts were bought at 2% of the day's range (the low), and both lost. The first call was bought at 95% of the range (the high), and it lost.
>   - One day and 6 lots: a description, not evidence.
> - **Your text against the code:** agrees. Your resolution (RETIRE: the extension cap was tested worse in 8 of 9 sets, do not rebuild it) matches the research ledger.
> - **Already built:**
>   - The live entry record above.
>   - The rule vocabulary feature `session_range_pos`.
>   - Two `long_term` rules registered 19 Nov that test exactly this question as filters: `long_term@range_high_calls` (calls only at range position ≥ 0.7) and `long_term@range_low_calls` (calls only at ≤ 0.3). They have never run, because the loop has not run (#1).
> - **Enhancement:**
>   - **No paper rule** (your RETIRE).
>   - Let the two registered range rules accrue forward evidence (start the loop, #1).
>   - In the Phase 1 backtester, test range position as a feature with the walk-forward protocol, counted as one configuration tried per grid point (your spec).
>   - Optional, record only: a column on the daily review's trade cards (`trade_book.py`) with the range position at entry. The record already exists; this only shows it.
> - **Tests (named after the mistake):** `test_the_trade_card_hid_the_range_position_the_entry_record_holds` (if the column is added).
> - **Live check:** the trade cards of the next review show the range position.
> - **Rollback:** none (record only).
> - **Touches:** record and shadow. · **Needs his word:** no for the record column. The loop rules are already registered; they need the loop installed (#1).
> - **Depends on / order:** #1. Linked: A1 (#12), A7 (#18), lot 87 and lot 104 (section 11, "A5").

---

<a id="item-17"></a>

| **#17 · A6** · No market (SPY/QQQ) or gap input |
|:--|
| Type: ARM · Confidence: C · Linked: A3 |

**What you gave (detail)**

- **Gap:** No market (SPY/QQQ) or gap input; market lane records only
- **Evidence:** 13 A3
- **Confidence:** C
- **Resolution:** QQQ-agrees arm only. 52-56% on 28 sessions is post hoc, not evidence
- **Type:** ARM
- **Spec (your section 14):** A6 — market input. Where: src/tbot/market_lane.py:5-145 (record only). Change in Phase 0: none. Phase 1: expose qqq_move_from_open and tsla_minus_beta_qqq as L1 regime features to the backtester. Phase 3: an arm long_term@qqq_agrees that refuses an entry when sign(QQQ move from open) != sign(direction). Tests: the arm's rule file + a unit test on a synthetic day. Live check: refusal rows with reason qqq_disagrees in the shadow table. Rollback: arm off. Class: shadow until the gate.
- **Also in your text:**
  - Section 9, arm order (one arm at a time, 30 sessions each): @one_lot (C1) -> @dte7 (B4) -> stock-terms stop/target (B2) -> @stop20 (E6) -> @floor_ride vs @no_floor (B9) -> QQQ-agrees (A6) -> IV-rank gate (A7).
  - Section 11, lot 83 (19 Nov 09:33, 4 Dec 410C, -$190.13): Bought 3 min after the open on a +1.61% gap; top was 09:35; reversed Gap: A10, A6. Enhancement: No entry before 09:45; gap-fade awareness. Status: Open.
  - Section 11, lot 98 (23 Nov 09:38, 18 Dec 420C, -$215.13): 8 min after the open, after a +8.39% gap plus +3.3% run; IV above every prior session at that clock; dipped to the stop in 14 min Gap: A10, A6, A7. Enhancement: No entry before 09:45; gap awareness; IV-rank gate. Status: Open.
  - Section 12, 'Rules that are NOT hard rules (bets; arm first)': listed there.
  - Other rows or specs that name it: A7.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:**
>   - **The market lane** (wave 5, F16, live since 24 Nov 07:03): `src/tbot/data/market_lane.py` reads SPY and QQQ one-minute bars with one batched request a cycle, record only. Nothing that trades reads it (CLAUDE.md, "A record-only market lane").
>   - **The gap:** the rule vocabulary has `gap_pct` (vocabulary 4). The live entry record stores `tape.gap` and `tape.prev_close` on every `long_term` buy (F5). `read_direction` reads neither.
> - **Measured (bar files, read only):**
>   - **24 Nov, the lane's first day:** 390 one-minute bars each for SPY and QQQ (09:30 to 15:59), files of about 0.51 MB each.
>   - **Older days:** the 20 and 23 Nov files were written as backfill at 09:31 on 24 Nov. Older SPY and QQQ files from the old watcher exist from 13 Oct to 19 Nov: 31 QQQ day files in all.
>   - **QQQ at each 24 Nov `long_term` buy** (QQQ move from its 09:30 open, on the last closed bar before the buy):
>
>     | Bought | Side | QQQ from open | Agrees | Net |
>     |:--|:--|--:|:--|--:|
>     | 09:34 | call | -0.34% | no | -185.13 |
>     | 10:14 | put | -0.15% | yes | +149.86 |
>     | 10:28 | put | -0.90% | yes | -85.12 |
>     | 11:37 | put | -1.23% | yes | -120.13 |
>     | 12:45 | call | +0.03% | yes | -145.13 |
>     | 15:21 | put | -0.70% | yes | -40.13 |
>
>   - A "QQQ agrees" filter would have skipped one loser (+$185.13) and kept 4 losers and the winner. One day: a description only.
> - **Your text against the code:** agrees. Your own reading is right: the 52% to 56% on 28 sessions (the direction review) is post hoc, not evidence.
> - **Already built:** the market lane (record), `gap_pct` and the 15- and 30-minute returns in rule vocabulary 4, the entry record's gap fields.
> - **Enhancement:**
>   - **No paper change.** For the loop, a QQQ feature needs a new vocabulary version (vocabulary 5: `qqq_move_from_open_pct`, read from the market lane's bar files, unknown when the lane yielded that minute), then one arm `long_term@qqq_agrees`. It needs a new pre-registration and your `register`.
>   - **For Phase 1:** the 31 days of QQQ and SPY bars on disk are enough for a first descriptive look, not for a gate (under the 30-session floor once degraded days are dropped, and one regime).
> - **Tests (named after the mistake):** `test_the_qqq_feature_read_a_minute_the_lane_never_answered`, `test_the_qqq_feature_read_a_bar_before_it_was_final`, `test_a_qqq_arm_reached_the_live_desk`.
> - **Live check:** the arm's paired sessions in the nightly report.
> - **Rollback:** retire the arm; the lane has its own row (`market_reading_enabled` false).
> - **Touches:** shadow and record only. · **Needs his word:** yes for a new arm (your `register`, a new pre-registration). The lane is already live on your list of 24 Nov.
> - **Depends on / order:** #1 (the loop). Linked: A1 (#12), A4 (#15), L0 (#127), L1 (#128), Phase 3 (#138).

---

<a id="item-18"></a>

| **#18 · A7** · No IV or option-price check at entry |
|:--|
| Type: ARM · Confidence: C $ · Linked: A6, F5, G4 |

**What you gave (detail)**

- **Gap:** No IV/option-price check at entry; IV fell after every Monday buy
- **Evidence:** App. B G4
- **Confidence:** C $
- **Resolution:** Refuse entry when IV rank > X; arm using the entry record now stored
- **Type:** ARM
- **Spec (your section 14):** A7 — IV check. Where: entry record meta.long_term.entry_record (F5) stores IV context (VERIFY the exact field name, report says "IV context" and "IV rank"). Change: Phase 1 feature; Phase 3 arm long_term@iv_rank_max refusing entries when IV rank at that clock > long_term_iv_rank_max (start 0.80). Tests/Live/Rollback as A6. Class: shadow.
- **Also in your text:**
  - Section 9, arm order (one arm at a time, 30 sessions each): @one_lot (C1) -> @dte7 (B4) -> stock-terms stop/target (B2) -> @stop20 (E6) -> @floor_ride vs @no_floor (B9) -> QQQ-agrees (A6) -> IV-rank gate (A7).
  - Section 11, lot 87 (19 Nov 12:18, 18 Dec 340P, -$195.13): Bought at -4.09% from the open, 12 min after the day's low (12:06); put IV at its peak; afternoon went flat Gap: A5, A7. Enhancement: Late-in-move check (tested dead); IV-rank gate. Status: Open (ARM).
  - Section 11, lot 98 (23 Nov 09:38, 18 Dec 420C, -$215.13): 8 min after the open, after a +8.39% gap plus +3.3% run; IV above every prior session at that clock; dipped to the stop in 14 min Gap: A10, A6, A7. Enhancement: No entry before 09:45; gap awareness; IV-rank gate. Status: Open.
  - Section 11, what each enhancement would have done (19-24 Nov), IV-rank gate (A7): losers avoided or cut: 98, 99, 100, 101 all above every prior session at that clock: about +$530; winners lost: unknown: Friday's puts also had rising IV; a gate may have refused them; net: unknown; reading: Needs the backtest with the IV record
  - Section 12, 'Rules that are NOT hard rules (bets; arm first)': listed there.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:** no rule in `long_term` reads IV. The entry RECORD does, since 24 Nov (F5): `meta.long_term.entry_record.iv` holds `atm_iv`, `atm_iv_rank` (its rank among earlier sessions at the same clock), `atm_iv_prior_n`, the call and put IV of R3's window and their gap. The rank is computed by `src/tbot/storage/chain_iv_history.py` (`rank`, line 151; 400 days of `chain_summary` back, read once a day). It is a rank of the INDEX (the recorder's ATM IV), not of the contract.
> - **Measured (ledger, read only):**
>   - `chain_summary` holds ATM IV on 55 session days, from 13 Sep 2026.
>   - **The 6 buys of 24 Nov had IV ranks 0.76, 0.875, 0.87, 0.92, 0.81, 0.85**, each against about 25 earlier sessions at that clock (`atm_iv_prior_n` 25 at 09:34).
>   - **A gate "refuse above 0.80"** on 24 Nov would have let only the 09:34 call (0.76, -$185.13) through. It would have refused the winner (10:14, +$149.86) and four losers (-$390.51). Net +$240.65 on one day, hindsight.
>   - Your 23 Nov reading (lots 98 to 101 all above every earlier session at that clock) comes from the 23 Nov review; the entry record did not exist yet that day.
> - **Your text against the code:** agrees. Two facts to add:
>   1. Under 30 earlier sessions the rank is a description (CLAUDE.md LONG-TERM-ENTRY-RECORD: 27 earlier sessions at 10:04 on 24 Nov; it passes 30 about Fri 27 Nov).
>   2. The rank is of the ATM index IV, so a gate on it refuses a whole high-IV DAY, not a dear contract.
> - **Already built:** the live record above; the contract-IV feature `iv` in the rule vocabulary (`bars+book`); the IV-rank history reader.
> - **Enhancement:**
>   - **No paper gate now.** Your arm `long_term@iv_rank_max` needs (a) a new vocabulary feature `atm_iv_rank` that the replay can compute point in time from `chain_summary` (vocabulary 5), (b) a new pre-registration and your `register`.
>   - **In Phase 1:** the backtester reads the same `chain_summary` history (55 days today) as a regime feature (L1, #128). That is too short for a gate; it grows one session a day.
> - **Tests (named after the mistake):** `test_the_iv_rank_used_a_session_after_the_decision`, `test_an_iv_rank_under_30_sessions_was_used_as_a_gate`, `test_the_iv_rank_feature_read_the_contract_iv_not_the_index_iv`.
> - **Live check:** the arm's paired sessions in the nightly report; the entry record's `atm_iv_prior_n` reaches 30.
> - **Rollback:** retire the arm.
> - **Touches:** shadow and record. · **Needs his word:** yes for the arm (new pre-registration, your `register`); a paper gate later needs its own yes.
> - **Depends on / order:** #1. Linked: A5 (#16), B13 (#36), L1 (#128), lots 87, 98 to 101 (section 11).

---

<a id="item-19"></a>

| **#19 · A8** · Direction recomputed every cycle: lock the sign at entry |
|:--|
| Type: FIX · Confidence: C · Linked: C2 |

**What you gave (detail)**

- **Gap:** Direction recomputed every cycle: the sign can flip during a lot's life and buy the other side next cycle
- **Evidence:** 5.2
- **Confidence:** C
- **Resolution:** Lock the sign at entry for the lot's life; the live sign gates new entries only
- **Type:** FIX
- **Spec (your section 14):** A8 — sign recomputed every cycle. Where: long_term.py read_direction is called each cycle in the proposer (app.py:9165). Change: store direction_at_entry on each lot in long_term.json (src/tbot/strategies/long_term.py lot record, VERIFY schema) and in order_events.meta.long_term. Exits do not read the live direction (they do not today, VERIFY). New entries still read the live direction. This spec is record-only unless combined with C2. Tests: unit test that a lot keeps its stored direction across a flip. Live check: field present on every lot. Rollback: none needed. Class: record.
- **Also in your text:** none.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:**
>   - `read_direction` is called once a cycle by the proposer (`tbot.app._long_term_intents`). It gates NEW entries only.
>   - The exits are `long_term_exits.decide` (`src/tbot/paper_trading/risk/long_term_exits.py`). **The word "direction" does not occur in that file:** the exits never read the live sign. A lot is sold by its own target, stop, floor, same-day sale, event flatten or max hold.
>   - **R22** (`r22_long_term_one_side`, `src/tbot/risk/rules.py:1132`; CLAUDE.md LONG-TERM-ONE-SIDE, live since 22 Nov) refuses a `long_term` call while a `long_term` put lot is open, and the reverse.
> - **Measured (ledger, read only):** **R22 refused 37 put candidates on 24 Nov**, from 12:54 to 15:02 ET, while the 12:45 call was open (the refusal text: "a long-term call lot is already open, so a long-term put is not bought beside it"). So a flip during a lot's life does not buy the other side today.
> - **Your text against the code:** **partly out of date.**
>   - "The sign can flip during a lot's life and buy the other side next cycle": R22 blocks that since 22 Nov, as the 37 refusals show.
>   - "Exits do not read the live direction (VERIFY)": verified, they do not.
>   - What is left is the time AFTER a lot is sold: then R22 no longer holds, and the flipped sign can buy the other side at the next cycle. That is C7 (#43), and C2 / C3 (#38, #39).
> - **Already built:** R22; exits independent of the sign. The side of each lot is in its order (`OCC` right) and the move at entry is in the entry record (`tape.from_open`), so the sign at entry is already recorded.
> - **Enhancement:**
>   - **No code is needed for the lock.** If you want the record field your spec names (`direction_at_entry` on the lot), it is one line in the entry meta, record only.
>   - The real question is the re-buy after a sale; see #38 (C2).
> - **Tests (named after the mistake):** existing: `test_a_put_was_bought_beside_a_held_call`, `test_a_flip_of_direction_while_a_lot_was_held_bought_the_other_side` (R22 tests). New only if the field is added: `test_an_entry_order_did_not_record_the_sign_it_was_bought_on`.
> - **Live check:** `SELECT count(*) FROM rejection WHERE rule_code='R22'` grows on days with a flip during a held lot (37 on 24 Nov).
> - **Rollback:** R22 has its own row: `long_term_one_side_only` false (not advised).
> - **Touches:** none new (record only if the field is added). · **Needs his word:** no.
> - **Depends on / order:** none. Linked: R-D (#120), C7 (#43), C2 (#38).

---

<a id="item-20"></a>

| **#20 · A9** · One missing 09:30 bar disables the whole day |
|:--|
| Type: FIX · Confidence: C · Linked: A3 |

**What you gave (detail)**

- **Gap:** One missing 09:30 bar disables the whole day
- **Evidence:** 5.10 item 2
- **Confidence:** C
- **Resolution:** Fall back to the official open
- **Type:** FIX
- **Spec (your section 14):** A9 — missing 09:30 bar. Where: long_term.py:481-484. Change: if the 09:30 bar is absent, use official_open (A3); if that is absent too, return no direction as now and write one WARNING line per day long_term: no 09:30 bar and no official open. Tests: unit test, both branches. Live check: the WARNING count per day on the review. Rollback: A3's setting. Class: buys.
- **Also in your text:** none.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:** `read_direction` (`long_term.py:481-484`): "no bar stamped at the official open, so there is no open to measure from" returns no direction. It is checked every cycle, so a late 09:30 bar stops the rule only UNTIL the bar arrives; only a bar that never arrives stops the whole day.
> - **Measured (the bot's TSLA bar files, 42 days from 28 Sep to 24 Nov, read only; the time each 09:30 bar was first written):**
>   - The 09:30 bar is **missing on 1 day** (28 Sep, the first day of the files).
>   - It came late on 14 days, **all in late September and October** (for example 12 Oct at 10:06, 15 Oct at 11:31, 20 to 22 Oct at 13:02 on 22 Oct). Those are days the bot was down or the host was asleep at the open (your section 3 and the host-sleep notes).
>   - **Since 2 Nov, on every session the 09:30 bar was first seen by 09:39.**
>   - The bot log holds the refusal text once, on 19 Oct.
> - **Your text against the code:** partly right. The rule is as you say, but "one missing 09:30 bar disables the whole day" happened once in 42 days, and not since 28 Sep. A late bar delays the rule; it does not disable the day.
> - **Already built:** the vendor's open is read from the Webull stock snapshot on every chain build and judged for today (`WebullQuotes.vendor_open`, `webull_quotes.py`; #14). Since 14 Oct it equals the bar open on every logged session.
> - **Enhancement (your spec, smaller than it reads):**
>   - In `read_direction`, when no 09:30 bar exists, use `vendor_open` if it is readable for today. Record which in `meta.long_term.open_source` (`bar_open` or `vendor_open`).
>   - If neither exists, refuse as now, and write one WARNING a day: `long_term: no 09:30 bar and no vendor open`.
>   - `read_direction` must get the vendor reading as an argument (it reads only the series today); the caller `_long_term_intents` already has the Webull reader.
> - **Tests (named after the mistake):** `test_a_missing_0930_bar_stopped_the_whole_day_while_the_vendor_open_was_known`, `test_a_vendor_open_from_yesterday_was_used_as_todays`, `test_an_entry_did_not_say_which_open_it_measured_from`.
> - **Live check:** `open_source` on every entry order; the WARNING count per day on the review.
> - **Rollback:** a setting `long_term_open_fallback` (default true after the build; false = today's behaviour).
> - **Touches:** paper buys (on the rare day the bar is missing). · **Needs his word:** yes (it changes when `long_term` can buy), though it acts about once in 42 days.
> - **Depends on / order:** #14 (A3). Linked: A10 (#21), INV-04 (#157).

---

<a id="item-21"></a>

| **#21 · A10** · 09:31 entries read the first candle: no entry before 09:45 |
|:--|
| Type: FIX · Confidence: C · Linked: R-A |

**What you gave (detail)**

- **Gap:** At 09:31 the "move" is the first candle's own body
- **Evidence:** 5.10 item 2
- **Confidence:** C
- **Resolution:** No entry before 09:45 (>= 15 final bars)
- **Type:** FIX
- **Spec (your section 14):** A10 — first-candle entries. Where: long_term.py:466-473 window constants (open + 1 min). Change: new setting long_term_first_entry_min default 1 (no change) range 1-60; hard rule R-A sets it to 15 on paper by operator decision (section 12). Tests: replay 19, 23, 24 Nov with 15: expect lots 83, 98, 102 absent, all others present. Live check: boot line; first entry time per day on the review >= 09:45. Rollback: set to 1. Class: buys.
- **Also in your text:**
  - Section 11, lot 83 (19 Nov 09:33, 4 Dec 410C, -$190.13): Bought 3 min after the open on a +1.61% gap; top was 09:35; reversed Gap: A10, A6. Enhancement: No entry before 09:45; gap-fade awareness. Status: Open.
  - Section 11, lot 98 (23 Nov 09:38, 18 Dec 420C, -$215.13): 8 min after the open, after a +8.39% gap plus +3.3% run; IV above every prior session at that clock; dipped to the stop in 14 min Gap: A10, A6, A7. Enhancement: No entry before 09:45; gap awareness; IV-rank gate. Status: Open.
  - Section 11, lot 102 (24 Nov 09:34, 18 Dec 415C, -$185.13): 4 min after the open, 2 min before the day's high; reversed Gap: A10. Enhancement: No entry before 09:45. Status: Open.
  - Section 11, what each enhancement would have done (19-24 Nov), No entry before 09:45 (A10): losers avoided or cut: 83, 98, 102: +$590; winners lost: none (no winner was bought before 09:45); net: +$590; reading: 3 of 3 early buys lost. But the 23 Nov review reports "waiting after the open" tested dead on 20 days. Both are tiny samples; register it as an arm, do not ship on this
  - Other rows or specs that name it: B4.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:**
>   - **Start:** `DIRECTION_FIRST_ENTRY_MIN = 1.0` (`long_term.py:130`), used at line 469 (`start = session.open + 1 minute`, so 09:31 on a full day). A constant, not a setting.
>   - **End:** the last-entry buffer (`LONG_TERM_LAST_ENTRY_BUFFER_MIN`, 10 minutes before the 15:40 flatten, so 15:29) already exists (CLAUDE.md LONG-TERM-SAME-DAY).
> - **Measured (ledger, read only; all 39 `long_term` round trips, 4 to 24 Nov):**
>   - **Bought before 09:45:** 6 lots, 3 wins, **-$100.81**.
>     - 5 Nov 09:32 (+$124.86), 5 Nov 09:39 (+$199.86) and 6 Nov 09:35 (+$164.86), all targets.
>     - 19 Nov 09:33 (-$190.13), 23 Nov 09:38 (-$215.13) and 24 Nov 09:34 (-$185.13), all stops.
>   - **Bought from 09:45:** 33 lots, 20 wins, **+$883.64**.
>   - "3 of 3 early buys lost" is true for the same-day era (19 to 24 Nov, -$590.39). On the whole record the early buys are 3 wins and 3 losses. n = 6: noisy either way.
> - **Your text against the code:** agrees on the code. Your own section 11 table says the same: the 23 Nov review reports "waiting after the open" tested dead on 20 days, and both samples are tiny, so register it as an arm and do not ship it on this. That conflicts with R-A (#117), which lists it as a hard rule to ship without an arm. One of the two must win; that is your call.
> - **Already built:** the 15:29 side of R-A. In the rule vocabulary, a rule's `entry.window` (minutes after the open) can already express "from minute 15" for a loop arm with ONE field changed (`long_term@after0945`).
> - **Enhancement (your spec):**
>   - A setting `long_term_first_entry_min` (default 1, so nothing changes; bounds 1 to 60) read by `read_direction` in place of the constant; the boot line prints it.
>   - **Two ways to use it:** (a) set 15 on paper by your decision (R-A); or (b) keep 1 on paper and register `long_term@after0945` as an arm.
>   - My suggestion is (b), because of the record above (early buys 3-3 overall) and the dead-family result. It is a suggestion, not evidence.
> - **Tests (named after the mistake):** `test_the_first_entry_minute_setting_was_ignored`, `test_the_default_changed_a_recorded_day` (replay 24 Nov: the same 6 entries at the default), `test_a_15_minute_start_still_bought_at_0934` (replay 19, 23, 24 Nov with 15: lots 83, 98, 102 absent, all others present).
> - **Live check:** the boot line names the minute; the first `long_term` entry time per day on the review.
> - **Rollback:** the setting back to 1, then a restart.
> - **Touches:** paper buys only if set above 1. · **Needs his word:** yes for any value above 1 (a paper setting), or your `register` for the arm.
> - **Depends on / order:** A11 (#22) does the four constants together. Linked: R-A (#117), lots 83, 98, 102 (section 11).

---

<a id="item-22"></a>

| **#22 · A11** · Threshold, window and age limit are constants, not settings |
|:--|
| Type: FIX · Confidence: C |

**What you gave (detail)**

- **Gap:** Threshold, window and age limit are constants, not settings; the module header says UNPROVEN
- **Evidence:** 5.2
- **Confidence:** C
- **Resolution:** Move to settings so arms can vary them
- **Type:** FIX
- **Spec (your section 14):** A11 — constants to settings. Where: long_term.py:114-140. Change: DIRECTION_MOVE_THRESHOLD, window start/end minutes, MAX_BAR_AGE (180 s) each become settings with defaults equal to the constants; config_sync knows them. Tests: default replay identical. Live check: boot line lists all four. Rollback: delete rows. Class: none at default.
- **Also in your text:** none.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:** four module constants in `src/tbot/paper_trading/compute/long_term.py:127-137`: `DIRECTION_MOVE_THRESHOLD` 0.0015, `DIRECTION_FIRST_ENTRY_MIN` 1.0, `DIRECTION_LAST_ENTRY_MIN` 360.0, `DIRECTION_MAX_BAR_AGE_BARS` 3 (three bars, 180 s on the one-minute tape). They are pinned exactly by `tests/test_long_term_compute.py:256-265` (`test_long_terms_own_direction_numbers_are_pinned`). The module comment says they are constants on purpose: a value the drive's tuning moves must never move `long_term`, and "making any of them a dial is a separate decision for the operator".
> - **Your text against the code:** agrees. One fact to add: "UNPROVEN" is the module's caveat about the multi-week horizon (`DIRECTION_SOURCE_CAVEAT`), not about the constants.
> - **Already built:** nothing. The rule loop already varies these per rule in its own files (`entry.window`, conditions on `move_from_open_pct`), without settings.
> - **Enhancement (your spec, with two rules it must keep):**
>   - Four NEW keys owned by `long_term`: `long_term_move_threshold`, `long_term_first_entry_min`, `long_term_last_entry_min`, `long_term_max_bar_age_bars`. Defaults equal to the constants, bounds in `storage/config_table.BOUNDS`, read by `read_direction` through `config`, printed on the boot line.
>   - **Rule 1:** never reuse the drive's keys (`opening_drive_move_threshold` and so on): that would bring back the coupling SEGREGATION Group B cut.
>   - **Rule 2:** **every new `DEFAULTS` key moves the rule loop's frozen configuration**, so every rule hash moves. Build this BEFORE the pin step of the registration sitting (#1), or after the sitting with a dated re-pin.
>   - The pinned test then pins the defaults (the same four numbers), not the constants.
> - **Tests (named after the mistake):** `test_a_long_term_direction_key_read_the_drives_setting`, `test_the_default_direction_settings_changed_a_recorded_day` (replay 19 to 24 Nov: the same entries), `test_a_direction_setting_outside_its_bounds_was_accepted`, `test_the_boot_line_hid_the_direction_settings`.
> - **Live check:** the `long_term` boot line lists the four values and their source.
> - **Rollback:** delete the rows (the defaults are today's numbers); the code change itself reverts by commit.
> - **Touches:** none at the defaults. A row changes paper buys. · **Needs his word:** yes. It changes no decision at the defaults, but it is code the bot loads, and your rule of 22 Nov (23:40:52 ET, "dont make any changes doreclty tell me what changes you are planning to make once i apoiorve go ahead") puts every live change on your list first. A row that changes a value is a paper setting: your word, one at a time.
> - **Depends on / order:** before the pin step of #1, or re-pin after. Linked: A2 (#13), A10 (#21), A1 (#12).

---

<a id="item-23"></a>

| **#23 · A12** · First-hour readings already measured dead |
|:--|
| Type: DECIDE · Confidence: C · Linked: A1, A4 |

**What you gave (detail)**

- **Gap:** Already measured dead end: no first-hour reading predicts after minute 60 (1,743 tape sessions, Holm p=1.0); dead families 0 of 11 signals on 1,173 sessions
- **Evidence:** App. B section 2
- **Confidence:** C
- **Resolution:** Accept it or change the horizon/instrument. Do not keep adding price-bar filters
- **Type:** DECIDE
- **Spec (your section 14):** A1 / A4 / A12 — direction is a level, no edge. Where: src/tbot/strategies/long_term.py read_direction (report lines 415-511; threshold constant DIRECTION_MOVE_THRESHOLD at 127; _MOVE_EPS near 137). Now: returns up/down when |close - open09:30| / open >= 0.0015. Change: no edit to the rule itself in Phase 0. The rule becomes the control in the edge ledger (13.4). Phase 1 builds the backtester and runs the candidates against it. Only a candidate that passes the gate replaces it. Settings: none now. Tests: none now. Live check: none. Rollback: n/a. Class: none. Reason this is not a code change: the report already shows no price-bar filter beat it on 1,173 sessions; changing the rule by hand would be the same mistake again.
- **Also in your text:**
  - Other rows or specs that name it: A1, A4.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:** the research ledger `docs/audit/research/LEDGER-what-has-been-tried.md` and its machine list `docs/audit/research/dead-families.json` (local only: `docs/audit/` is git-ignored). The list holds 9 dead families: `direction_filters_on_tape`, `macd_rsi_threshold_forms`, `price_bar_regime_classifiers`, `realised_volatility_regime`, `time_of_day_alone`, `longer_dated_itm_vertical_structures`, `passive_limit_orders`, `opening_drive_on_longer_contracts`, `exit_tuning_on_current_entries`. The rule loop refuses a rule in a dead family unless it carries a `stated_reason` (`shadow_learning/rules/vocabulary.py`, `DEAD_FAMILY_MATCH`).
> - **Your text against the code:** agrees. One tension to name: **wave 5 (24 Nov) added three more price-bar features** to the rule vocabulary (vocabulary 4: the 15- and 30-minute returns and the overnight gap). CLAUDE.md VOCABULARY-4 itself says they sit in `direction_filters_on_tape` and gives a prior of about 3 to 5% for one arm. That is the "keep adding price-bar filters" your A12 warns about. Nothing is registered on them yet.
> - **Already built:** the ledger, the dead-family list, the `stated_reason` gate, and the loop's one-field arm rule (each arm is one trial, counted).
> - **Enhancement (your DECIDE, two ways):**
>   - **(a) Accept it:** no new price-bar filter on `long_term`. The candidate arms #15 (`@ret15_agrees`), #13 (a level arm) and #16 (range) are then dropped. The registered range and VWAP filters of 19 Nov stay as they are (already counted as trials).
>   - **(b) Change the horizon or the instrument:** that is #6 (hold horizon), #27 (B4, DTE and shares), #9 (shares/index) and the Phase 1 backtester (#136).
>   - The two are not exclusive: (a) for filters, and (b) as the work.
>   - **Process:** add one line to the daily review and to the loop's intake so that a new arm in a dead family must name the family and its `stated_reason` in the day file. The gate exists; this makes it visible.
> - **Tests (named after the mistake):** existing: `test_a_gap_rule_escaped_the_dead_family_check`, `test_an_adx_rule_escaped_the_dead_family_check`. New if the review line is added: `test_a_dead_family_arm_was_proposed_with_no_stated_reason_on_the_day_file`.
> - **Live check:** the day file names the family of any proposed arm.
> - **Rollback:** none (a rule for proposals).
> - **Touches:** research and shadow proposals only. · **Needs his word:** yes, it is your DECIDE row.
> - **Depends on / order:** none. Linked: A1 (#12), A4 (#15), A5 (#16), H4 (#105).

## B. Trade construction (decides the EV given the signal)

---

<a id="item-24"></a>

| **#24 · B1** · Bought at the ask, judged on the bid: spread up front |
|:--|
| Type: FIX + ARM · Confidence: C $ · Linked: R-G |

**What you gave (detail)**

- **Gap:** Bought at ask, judged on bid; spread up to 3.75% of premium up front (R6 line = 15%/4)
- **Evidence:** 5.10 item 5; 4.2
- **Confidence:** C $
- **Resolution:** Judge target and stop on mid; tighten R3 spread cap to 2% of mid for long_term
- **Type:** FIX + ARM
- **Spec (your section 14):** B1 — spread up front; R6 line. Where: src/tbot/risk/rules.py R3 (328-353: spread <= 5% of mid) and R6 (risk/cost_gate.py:125-199, long_term branch: target 15% of ask => spread <= 3.75%). Change: new setting long_term_max_spread_fraction default 0.05 (no change), set to 0.02 on paper by decision (R-G). R6's long_term branch unchanged. Tests: unit test refusing a 3% spread at 0.02; replay 20 Nov to count how many of the 8 fills would have been refused (report it; expect few since Friday's spreads are not in the report, VERIFY). Live check: R3 refusal counts by reason. Rollback: 0.05. Class: buys.
- **Also in your text:**
  - Section 9, next 2 weeks, step 12: B1/B2/B13: stop and target in stock terms; rank picks by spread and IV rank. Arms
  - Other rows or specs that name it: B3, B5, C6.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:**
>   - **Entry price:** the buy is a limit at the ask of a fresh read (the entry read, `read_resend`).
>   - **Exit trigger:** `long_term_exits.decide` judges the target and the stop on the FRESH PRINTED BID (the lower of the sellable and the printed bid, at most 30 s old).
>   - **Spread caps:** R3 (`r3_liquidity_gate`, `src/tbot/risk/rules.py:356`) refuses a spread over `max_spread_fraction` (0.05 of the mid, `config.py:454`; the check is `quote.spread_fraction`, line 350). R6's `long_term` line allows a round trip of at most 3.75% of the premium (the 15% take-profit over the multiple of 4; CLAUDE.md G2 MONEY, L-C7).
> - **Measured (ledger, read only; `meta.long_term.spread_fraction` of each entry order; 30 of the 39 lots carry it, 12 to 24 Nov):** median **3.33%** of the mid, 90th percentile 3.73%, lowest 1.69%, highest 3.80%. **29 of the 30 were above 2%**, 22 above 3%.
> - **Your text against the code:** agrees on the mechanism. Two consequences your text does not state:
>   1. **A 2% cap (your B1 and R-G, #123) would have refused 29 of the 30 recorded entries.** All 8 winners of Friday 20 Nov had 2.9% to 3.8%. So R-G as written would stop `long_term` almost entirely. That may be the right answer (your OD9, flat is a trade), but it is not a "failure mode removed"; it is the strategy turned off.
>   2. **"Judge target and stop on the mid" changes the trade, not only the measure.** The sale still fills at the bid, about half the spread (1.7%) under the mid. So a 15% target judged on the mid sells at about +13.3% at the bid, and a 15% stop judged on the mid sells at about -16.7%. That makes the target nearer and the stop farther, a change of the bet (your ARM label is right).
> - **Already built:** R3 at 5%; the R6 line at 3.75% (shown on the Switches page); the fresh-read entry; the fair-price null in the daily review (F12), which charges the lot's own spread.
> - **Enhancement:**
>   - **Spread cap:** a setting `long_term_max_spread_fraction` (default 0.05, so nothing changes). First measure, then decide: register a loop arm with `instrument.spread_max` 2% (one field), or set it on paper by your decision knowing it stops most entries.
>   - **Mid-based exits:** an arm only (`exit` judged on the mid), never a paper change first.
>   - **Cheaper fills, a different lever:** an entry limit at the mid plus one tick, with a short wait, instead of the ask. Your 13.4 fill model assumes this. Today almost every entry fills because it is struck at the ask: on 23 and 24 Nov, 10 of 11 `long_term` entry orders filled; the 11th (24 Nov 15:02:45 ET) had "no terminal status inside the submit budget" and was cancelled (ledger, `order_events`). A mid limit saves about half the spread when it fills and misses some entries. That needs its own measurement on the paper venue. **Correction (later in this file, #128):** this idea is in the dead family `passive_limit_orders` (`docs/audit/research/dead-families.json`): the ledger's N3 test of passive-then-chase at the mid for 5 minutes measured -$5.11 a trade against a marketable order (90% session interval -7.13 to -3.29, 25 of 33 sessions negative). It reopens only with a new data tier (second-level NBBO quotes and a fill log). Do not build it as a paper change; at most a `stated_reason` arm.
> - **Tests (named after the mistake):** `test_a_two_percent_cap_refused_every_recorded_entry` (record), `test_the_spread_setting_was_ignored_by_r3_for_long_term`, `test_a_mid_judged_target_was_reported_as_15_percent`.
> - **Live check:** R3 refusal counts by reason on the review (`rejection.rule_code = 'R3'`).
> - **Rollback:** the setting back to 0.05; arms retire.
> - **Touches:** paper buys (the cap); paper sells (mid-based exits). · **Needs his word:** yes, both are paper settings; the arms need your `register`.
> - **Depends on / order:** C9 fill model (#45) for the mid-limit idea. Linked: R-G (#123), B2 (#25), B5 (#28), C6 (#42).

---

<a id="item-25"></a>

| **#25 · B2** · Target farther than the stop in TSLA terms |
|:--|
| Type: ARM · Confidence: C $ · Linked: B6, B11 |

**What you gave (detail)**

- **Gap:** Target needs $4.90-$6.89 of TSLA, stop $4.13-$5.20: P(stop first) about 55-58% under a random walk
- **Evidence:** 24 Nov entry records
- **Confidence:** C $
- **Resolution:** Set stop and target in stock-move terms (equal $ distance), not % of premium
- **Type:** ARM
- **Spec (your section 14):** B2 / B6 — stop and target in stock terms. Where: src/tbot/strategies/long_term_exits.py target rung 534-541, stop rung 542-546 (fractions long_term_take_profit_fraction, long_term_stop_fraction). Change (ARM, not live): new exit mode long_term_exit_mode = premium (now) | stock_move. In stock_move, at entry compute target_px = S0 +/- k_t x sigma_h and stop_px = S0 -/+ k_s x sigma_h where S0 is TSLA at entry, sigma_h = 20-day ATR scaled to the hold horizon (B11), k_t, k_s settings (start 1.0 / 1.0); the exit fires on the stock bar close crossing the level, then sells the option must-fill. Needs the lot to carry S0, target_px, stop_px (schema v25). Tests: unit tests on synthetic paths; replay all 23 same-day lots under both modes and print both P&L columns. Live check: the arm's shadow rows carry both exits. Rollback: mode premium. Class: sells (ARM).
- **Also in your text:**
  - Section 9, next 2 weeks, step 12: B1/B2/B13: stop and target in stock terms; rank picks by spread and IV rank. Arms
  - Section 9, arm order (one arm at a time, 30 sessions each): @one_lot (C1) -> @dte7 (B4) -> stock-terms stop/target (B2) -> @stop20 (E6) -> @floor_ride vs @no_floor (B9) -> QQQ-agrees (A6) -> IV-rank gate (A7).
  - Section 12, 'Rules that are NOT hard rules (bets; arm first)': listed there.
  - Other rows or specs that name it: B6, B11.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:** `long_term_exits.decide` (`src/tbot/paper_trading/risk/long_term_exits.py`). The target and the stop are fractions of the PRICE PAID (`long_term_take_profit_fraction` 0.15, `long_term_stop_fraction` 0.15 by the 24 Nov row), judged on the fresh printed BID. The entry record (F5) computes, for each buy, the TSLA move each one needs (`entry_record.needed`, delta-gamma, IV flat, no decay).
> - **Measured (ledger, read only; the 6 buys of 24 Nov):**
>
>   | Bought | Side | TSLA move for the target | TSLA move for the stop | Target ÷ stop | P(stop first), random walk |
>   |:--|:--|--:|--:|--:|--:|
>   | 09:34 | call | +4.90 | -4.13 | 1.19 | 54% |
>   | 10:14 | put | -5.76 | +5.20 | 1.11 | 53% |
>   | 10:28 | put | -6.21 | +4.36 | 1.42 | 59% |
>   | 11:37 | put | -6.89 | +5.13 | 1.34 | 57% |
>   | 12:45 | call | +5.37 | -3.59 | 1.50 | 60% |
>   | 15:21 | put | -6.75 | +4.71 | 1.43 | 59% |
>
>   - The last column is a ÷ (a + b), where a is the target distance and b the stop distance (a driftless random walk hits the nearer level first more often): a model, not a measured rate.
> - **Your text against the code:** agrees (53% to 60% today against your 55% to 58%). The cause, read from the record: **the spread**. Both levels are measured from the price PAID (the ask) but judged on the BID, which starts about 3% lower (#24). So the stop is about 3 points nearer and the target about 3 points farther in premium terms. Gamma works the other way (a favourable move gains faster) but is smaller here. So B2 is mostly B1 (#24).
> - **Already built:** the per-lot "needed" record (since 24 Nov) and the evening table of 15% against 20% (F14).
> - **Enhancement (your spec, ARM only):**
>   - A loop arm that sets both levels as equal TSLA moves at entry (`target_px = S0 + k x sigma_h`, `stop_px = S0 - k x sigma_h`, on the stock bar close, then the option is sold must-fill).
>   - The rule vocabulary has no stock-level exit today, so this needs a new rung kind (vocabulary 5) and a replay change. Your spec also names `long_term_exit_mode` and a schema v25 for paper; that is only for after the arm passes.
>   - **Cheaper alternative to measure first:** the same equal distances in PREMIUM terms measured from the MID at entry, not the ask. That removes the spread asymmetry with no stock-level rung (it overlaps #24's mid-based arm, so choose one of the two).
> - **Tests (named after the mistake):** `test_the_stock_level_exit_read_a_forming_bar`, `test_a_stock_level_stop_sold_off_a_stale_option_bid`, `test_the_replay_of_the_23_same_day_lots_printed_one_column_only`.
> - **Live check:** the arm's paired sessions in the nightly report.
> - **Rollback:** retire the arm.
> - **Touches:** shadow (the arm). Paper sells only after the gate and your word. · **Needs his word:** yes (a new pre-registration, your `register`).
> - **Depends on / order:** B11 / OD6 (the horizon gives sigma_h, #34, #6). Linked: B1 (#24), B3 (#26), B6 (#29), C9 (#45).

---

<a id="item-26"></a>

| **#26 · B3** · Needs 54% wins; the signal gives about 50% |
|:--|
| Type: - · Confidence: C $ · Linked: A1, B1 |

**What you gave (detail)**

- **Gap:** Required win rate 54% at avg win $147 / avg loss $173; the signal gives about 50%
- **Evidence:** 9.2
- **Confidence:** C $
- **Resolution:** Follows from A1 + B1
- **Type:** -
- **Spec (your section 14):** no spec for this row in section 14.
- **Also in your text:**
  - Section 11, lot 99 (23 Nov 10:04, 11 Dec 420C, -$150.13): Reached +11%, fell to the -20% stop Gap: B3 (no profit protection). Enhancement: Profit floor (arm +10%, sell at paid). Status: Built 24 Nov.
  - Section 11, lot 100 (23 Nov 10:11, 11 Dec 415C, -$175.13): Bought 7 min after lot 99 while 99 was open (stacking); reached +12%, fell to the stop Gap: C1, B3. Enhancement: @one_lot (skips it); profit floor (cuts it to about -$5). Status: Floor built; one_lot ARM.
  - Section 11, what each enhancement would have done (19-24 Nov), Profit floor (B3): losers avoided or cut: 99, 100: about +$305 (each ends about -$5 instead of -$150/-$175); winners lost: none on Friday (no lot fell back to paid); net: +$305; reading: Already live. Its cost shows up on days a lot dips to paid and then runs: not yet seen

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:** this is a result, not a rule. It follows from the entry (A1, #12), the spread (B1, #24) and the exit levels (B2, #25).
> - **Measured (ledger, read only; all `long_term` round trips to the 24 Nov close, after fees):**
>
>   | Set | Lots | Win rate | Average win | Average loss | Break-even win rate | Net | Mean ± SE per lot |
>   |:--|--:|--:|--:|--:|--:|--:|--:|
>   | All, 4 to 24 Nov | 39 | 59% | $147.39 | $162.94 | 52.5% | +$782.83 | +$20.07 ± $28.51 |
>   | All, without operator Sells | 34 | 56% | $159.76 | $172.46 | 51.9% | +$448.50 | +$13.19 ± $32.38 |
>   | Same-day era, 19 to 24 Nov | 25 | 56% | $88.30 | $138.31 | **61.0%** | -$285.28 | -$11.41 ± $25.41 |
>   | Same-day era, without operator Sells | 20 | 50% | $88.17 | $150.13 | **63.0%** | -$619.61 | -$30.98 ± $29.65 |
>
>   - The break-even win rate is average loss ÷ (average win + average loss).
>   - No mean is more than about 1.05 standard errors from zero: every set is "insufficient".
> - **Your text against the code:** agrees for the whole record (your 54% at $147 / $173 is the 37-lot version). **The same-day era is worse than your text says.** Its average win is $88, not $147, so it needs about 61% to 63% wins, and the rules-only record wins 50%. The same-day sale ends winners early: 5 lots sold at the session end made +$102 in all (#6).
> - **Already built:** the fair-price null (F12) in the daily review prints the modelled break-even drift per lot. The daily review prints wins, losses and the break-even (GA-C22).
> - **Enhancement:**
>   - **No rule of its own.** Add this table, with SE and n, to the daily review and the page (E7, #70), split by era (the 19 Nov break) and with operator Sells apart (C8, #44).
>   - The levers are #12, #24, #25 and #6, each measured as an arm first.
> - **Tests (named after the mistake):** `test_the_review_showed_a_win_rate_without_its_break_even`, `test_the_review_pooled_the_overnight_and_same_day_eras` (the 19 Nov break, CLAUDE.md LONG-TERM-SAME-DAY).
> - **Live check:** the review's table shows both eras with SE and n.
> - **Rollback:** a display change only.
> - **Touches:** record and display. · **Needs his word:** yes, on your list (it changes the review and the page).
> - **Depends on / order:** E7 (#70), C8 (#44). Linked: B1 (#24), B2 (#25), B5 (#28).

---

<a id="item-27"></a>

| **#27 · B4** · 28-DTE contract for a hold under one day |
|:--|
| Type: ARM · Confidence: C $ · Linked: A10 |

**What you gave (detail)**

- **Gap:** 28-DTE, delta 0.35 contract for a < 1-day hold: a month of IV and theta for an hour
- **Evidence:** 5.10 item 4; A10
- **Confidence:** C $
- **Resolution:** Arms: @dte21 (prepared), @dte7, @dte2. Also an arm on TSLA shares (or TSLL) with the same signal, to isolate signal from option friction
- **Type:** ARM
- **Spec (your section 14):** B4 — DTE mismatch. Where: long_term.py:593 (14-90 days), :613 (target 28). Already settings? VERIFY (long_term_min_dte, long_term_max_dte, long_term_target_dte are implied by the arm names @dte21; confirm keys in config.py). Change: none live; arms @dte21, @dte7, @dte2 registered; plus a shares arm: long_term@shares that buys 100 x delta-equivalent TSLA shares (or 1 TSLL share lot) instead of the option, graded by the same ladder on the stock price. Requires a shares instrument path in the shadow grader only (no live stock orders in Phase 0). Tests: grader unit tests. Live check: arm rows. Rollback: arms off. Class: shadow.
- **Also in your text:**
  - Section 9, next 2 weeks, step 11: The backtest (A1/A2/B4): 1,743 tape sessions, option model, fees, fill model. Candidates: level-vs-open (current), opening-range breakout 5/15/30 min, VWAP side, QQQ-relative, first-half-hour sign held to the last half-hour only (the one pattern with published support), do-nothing. Horizon: 1 h, to close, last 30 min. Instrument: options at 2/7/21/28 DTE, and shares. This decides whether long_term keeps trading options at all
  - Section 9, arm order (one arm at a time, 30 sessions each): @one_lot (C1) -> @dte7 (B4) -> stock-terms stop/target (B2) -> @stop20 (E6) -> @floor_ride vs @no_floor (B9) -> QQQ-agrees (A6) -> IV-rank gate (A7).
  - Section 12, 'Rules that are NOT hard rules (bets; arm first)': listed there.
  - Other rows or specs that name it: B5.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:** `long_term_min_dte` 14, `long_term_target_dte` 28, `long_term_max_dte` 90 (`config.py:1846-1848`). The picker ranks on nearness to 28 days, then to delta 0.35 (`pick_contract`). The settings bounds keep `long_term_target_dte` at 14 or more (`config_table.BOUNDS`), so a 7-day or 2-day target on paper needs a code change.
> - **Measured (the recorded option book of 24 Nov, read only; contracts with |delta| 0.25 to 0.45, in session, quote at most 60 s old, not carried; medians):**
>
>   | Days to expiry | Quotes | Spread ÷ mid | Premium | Decay ÷ premium, per day | Gamma ÷ premium |
>   |:--|--:|--:|--:|--:|--:|
>   | 0-2 | 2,415 | 2.5% | $320 | 89% | 0.0081 |
>   | 3-7 | 7,223 | 3.7% | $490 | 17% | 0.0035 |
>   | 8-14 | 17,697 | 10.1% | $810 | 7.8% | 0.0013 |
>   | 15-21 | 9,565 | 6.2% | $1,077 | 4.8% | 0.0007 |
>   | 22-35 | 4,280 | 4.8% | $1,040 | 3.6% | 0.0006 |
>   | 36-90 | 2,327 | 5.5% | $1,200 | 1.9% | 0.0004 |
>
>   - One day, one regime. Medians across all quotes; the picker's own picks are cheaper (median spread 3.3%, #24).
>   - The 8-14 row is wider than its neighbours on this day: not explained here.
> - **Your text against the code:** agrees on the mismatch. **The trade-off is two-sided, and the table shows both sides:**
>   - Shorter contracts give about 6 times the gamma per dollar (3-7 days against 22-35) and are cheaper.
>   - They also decay about 5 times faster per dollar (17% against 3.6% a day, about 2.6% against 0.55% per trading hour).
>   - So a one-hour hold on a 7-day contract pays about 2% more decay per hour, and gets more move per dollar. Your 13.1 note (shorter raises the cost share; 0DTE buyers lose) points the same way. Only a replay with the real path settles it.
> - **Already built:**
>   - The arm `long_term@dte21` (prepared, in the K = 4 family): `instrument.dte_min` 14, `dte_max` 21. Its only difference from the control is `dte_max` (pin-step check).
>   - R18 refuses 0DTE.
>   - The rule files allow any `dte_min` and `dte_max` inside `BOUNDS["max_dte"]`, so `@dte7` (3 to 7) and `@dte2` need no code: only new files, a new pre-registration and your `register`.
>   - A shares arm needs a shares grader (#9).
> - **Enhancement:**
>   - Register `@dte21` in the sitting (#1).
>   - Write `@dte7` as a NEW pre-registered arm only after `@dte21` reads its first look, so the family does not grow mid-test.
>   - Phase 1 (#136) tests 2, 7, 21 and 28 days and shares (your section 9 step 11).
>   - Decide the horizon first (#6), then the DTE that matches it.
> - **Tests (named after the mistake):** existing arm tests pin the one-field difference. New for a paper change: `test_a_target_dte_under_14_was_refused_by_the_bounds` (if the bound moves).
> - **Live check:** the nightly report's `@dte21` paired sessions.
> - **Rollback:** retire the arm; paper is unchanged.
> - **Touches:** shadow. Paper only after the gate and your word. · **Needs his word:** yes (your `register`; a paper DTE change is a setting, one at a time).
> - **Depends on / order:** #1, #6. Linked: B11 (#34), A10 (#21), OD9 (#9), Phase 1 (#136).

---

<a id="item-28"></a>

| **#28 · B5** · Fair-price model: -$21 to -$30 per lot with zero edge |
|:--|
| Type: - · Confidence: C $ · Linked: A1, B1, B4 |

**What you gave (detail)**

- **Gap:** Fair-price model: -$21 to -$30 per lot with zero edge
- **Evidence:** App. B 0.5
- **Confidence:** C $
- **Resolution:** Not a rule fix; it is the sum of A1 + B1 + B4
- **Type:** -
- **Spec (your section 14):** no spec for this row in section 14.
- **Also in your text:** none.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:** `src/tbot/research/fair_price_null.py` (F12, wave 5). For each paper lot it builds a MODELLED null: Black-Scholes at the IV of the entry mid, the rule's own target and stop, the lot's own spread and fees, on a fixed grid (no random numbers). It prints a range over four conventions, the break-even drift and the drift that happened. The daily review calls it (`scripts/daily_rule_review.py:365`, `_fair_price`) and writes it as section 1d of the day file.
> - **State today:** the review has not run since the build. `docs/rules-daily/` holds day files to 20 Nov only, so there is no section 1d for 23 or 24 Nov yet. Your -$21 to -$30 per lot comes from the direction review (Appendix B of the strategies report), measured on the ledger copy of 23 Nov.
> - **Your text against the code:** agrees. Your resolution ("not a rule fix; the sum of A1 + B1 + B4") is right. The model's own label: "MODELLED", "never added to a recorded figure", "a day is one window (insufficient)".
> - **What it means in dollars (arithmetic on your figure and #26):** at -$21 to -$30 a lot, 39 lots carry an expected -$820 to -$1,170 with no edge. The record is +$782.83, with a standard error of the sum of about $1,112 (39 × the $28.51 SE per lot): 0.7 SE above zero and 1.4 to 1.8 SE above that null. So the record leans above the null but cannot show an edge (neither gap reaches 2 SE).
> - **Already built:** the null, wired into the review.
> - **Enhancement:**
>   - Run the review (your "run the checks") so that section 1d exists for 23 and 24 Nov.
>   - Then add one line per strategy to the review: the sum of the null over all lots since the 19 Nov break, beside the recorded net, both with n and SE. Record and display only.
>   - Use the null as the benchmark of every arm comparison in the loop report as well (an arm must beat the control, and the control must be read against the null).
> - **Tests (named after the mistake):** `test_the_review_showed_a_net_without_its_fair_price_null`, `test_a_modelled_null_was_added_to_a_recorded_net`.
> - **Live check:** section 1d of the next day file; the per-strategy sum line.
> - **Rollback:** display only.
> - **Touches:** the daily review (a script) only. · **Needs his word:** yes, on your list for the review change; running the review is your "run the checks".
> - **Depends on / order:** none. Linked: B3 (#26), E7 (#70), A1 (#12), B1 (#24), B4 (#27).

---

<a id="item-29"></a>

| **#29 · B6** · 15% stop is about $4 of TSLA: inside one-hour noise |
|:--|
| Type: ARM · Confidence: H $ · Linked: B2, B11 |

**What you gave (detail)**

- **Gap:** 15% stop on a low-gamma contract = about $4 of TSLA; TSLA 1-hour 1-sigma is about $2.5-$3: stops hit by noise
- **Evidence:** App. B section 6
- **Confidence:** H $
- **Resolution:** Wider stop in stock terms, or shorter DTE (higher gamma)
- **Type:** ARM
- **Spec (your section 14):** B2 / B6 — stop and target in stock terms. Where: src/tbot/strategies/long_term_exits.py target rung 534-541, stop rung 542-546 (fractions long_term_take_profit_fraction, long_term_stop_fraction). Change (ARM, not live): new exit mode long_term_exit_mode = premium (now) | stock_move. In stock_move, at entry compute target_px = S0 +/- k_t x sigma_h and stop_px = S0 -/+ k_s x sigma_h where S0 is TSLA at entry, sigma_h = 20-day ATR scaled to the hold horizon (B11), k_t, k_s settings (start 1.0 / 1.0); the exit fires on the stock bar close crossing the level, then sells the option must-fill. Needs the lot to carry S0, target_px, stop_px (schema v25). Tests: unit tests on synthetic paths; replay all 23 same-day lots under both modes and print both P&L columns. Live check: the arm's shadow rows carry both exits. Rollback: mode premium. Class: sells (ARM).
- **Also in your text:**
  - Other rows or specs that name it: B2.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:** `long_term_stop_fraction` 0.15 (settings row of 24 Nov 03:05:51 ET; the built-in default 0.20), judged on the fresh printed bid by `long_term_exits.decide`. In TSLA terms the 24 Nov stops sat **$3.59 to $5.20** from the entry price (the entry records, #25).
> - **Measured (the bot's TSLA one-minute bars, 9 to 24 Nov, 12 sessions, 72 whole clock hours from 09:30 to 15:30; read only):**
>   - The standard deviation of the one-hour move is **$4.56**, but the median absolute move is **$1.22**. The distribution has heavy tails: most hours are quiet, and a few (the opening hour of gap or trend days) are very large. The robust one-sigma (median ÷ 0.674) is about $1.8.
>   - Inside an hour, the price went **$4.10 or more below** the hour's open in **17%** of hours, and $4.10 or more above it in 17%. At $3.60: 21% and 22%. At $5.00: 14% and 14%.
>   - **The real stops:** in the same-day era, 9 of 25 lots were stopped (#6). CLAUDE.md LONG-TERM-STOP-15 records the checker's replay of 19 to 23 Nov: 7 lots stopped at 15%, and 2 of them later reached +15%.
> - **Your text against the code:** partly right. "TSLA 1-hour 1-sigma about $2.5-$3" does not match these 12 days: the plain SD is $4.56 and the robust one is about $1.8, because the moves are heavy-tailed. The point stands in a different form: a $4 stop is touched inside about 1 hour in 6, and the touch is as likely up as down. With the stop nearer than the target (#25), the stop is hit first more often.
> - **Already built:** the arm `long_term@stop20` (#5) and the evening 15%-against-20% table (F14). The rule vocabulary has the stop as `exit.stop_fraction` only (premium terms). A stop in stock terms is B2's new rung (#25).
> - **Enhancement:**
>   - No paper change before the arm reads. Your two options are both arms:
>     - **(a) a wider stop:** `@stop20` exists; a stop in TSLA terms is #25;
>     - **(b) a shorter DTE**, more gamma per dollar: `@dte21` exists; `@dte7` later (#27).
>   - Add the measure above to the daily review, record only: for each stopped lot, how far TSLA went the other way in the next 60 minutes (the "stopped by noise" count). The 15%-against-20% table already does part of this.
> - **Tests (named after the mistake):** `test_the_review_counted_a_stop_as_noise_with_a_bar_after_the_hour`, `test_the_noise_count_read_a_forming_bar`.
> - **Live check:** the review's "stopped then reached the target within 60 minutes" count per day.
> - **Rollback:** display only (the arms retire).
> - **Touches:** record and shadow. · **Needs his word:** yes, on your list (the review change; the arms' `register`).
> - **Depends on / order:** #1, #25. Linked: E6 (#69), OD5 (#5), B4 (#27), B7 (#30).

---

<a id="item-30"></a>

| **#30 · B7** · Stop is not must-fill: overshoot to -29% / -33% |
|:--|
| Type: FIX · Confidence: C $ · Linked: R-B |

**What you gave (detail)**

- **Gap:** Stop offered 3 ticks under the bid, not must-fill; checked once a cycle on a bid up to 30 s old; overshoot to -29% / -33% seen
- **Evidence:** 5.7; 18 Nov
- **Confidence:** C $
- **Resolution:** Stop and session-end become must-fill (6 ticks, then the 5%-per-cycle ladder to 50%)
- **Type:** FIX
- **Spec (your section 14):** B7 — must-fill stop. Where: src/tbot/engine.py:5757-5788 and src/tbot/risk/exits.py:2862-3030 (sell price: bid - 3 ticks; must-fill = 6 ticks only for long_term_session_end). Change: the must-fill set becomes {long_term_session_end, long_term_stop, long_term_profit_floor}; the per-cycle lowering ladder (5% steps to 50%) unchanged; in-cycle retry count for these three = 2. Setting long_term_must_fill_reasons (list) so it is reversible. Tests: unit test that a stop sale is offered at bid - 6 ticks and retried twice; replay 23 Nov stops and show the modelled fill. Live check: order_events for stop sales show ticks_under = 6. Rollback: list back to [long_term_session_end]. Class: sells. Hard rule R-B.
- **Also in your text:**
  - Section 9, this week, step 6: B7/B8/B10: must-fill stop and session-end; the 5 s watch acts; session-end fires on the last known bid
  - Section 11, lot 9 Nov lots (2) (sold 10 Nov, calls held overnight, -$360.26): Overnight gap went against them Gap: B7. Enhancement: Same-day sale. Status: Fixed 19 Nov.
  - Section 11, lot 81, 82 (16 Nov 13:57, 14:58 -> 18 Nov 09:31, 4 Dec 360P, 350P, -$290.13, -$250.13): Held overnight; 17 Nov feed dead so stops could not act; sold at -29% / -33% instead of -20% Gap: B7, D1, B7 (must-fill). Enhancement: Same-day sale (fixed); held read keeps trying (fixed); must-fill stop (open). Status: 2 of 3 fixed.
  - Section 11, what each enhancement would have done (19-24 Nov), Must-fill stop + 5 s acting (B7/B8): losers avoided or cut: 81, 82 overshoot about +$180; 23 Nov overshoots about +$20; winners lost: none; net: +$200 (mostly the dead-feed pair); reading: Mechanical; ship it
  - Section 15.1, INV-03: Every stop sale filled within 2 cycles of its verdict (checked after close; action: ERROR with the lot and the ticks; feeds B7's calibration).

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:**
>   - **Must-fill set:** `MUST_FILL_REASONS` (`src/tbot/risk/exits.py:2862-2864`) holds the shared STOP, TRAIL, SESSION_END, EXPIRY, UNPRICEABLE and `long_term`'s own same-day sale. **`long_term_stop` is not a member** (lines 2869-2870 say so on purpose).
>   - **The offer:** the first offer of every exit is `exit_first_concession_ticks` 3 under the printed bid (`config.py:757`); a must-fill rung concedes twice that. One retry in the cycle (`exit_retry_max_in_cycle` 1).
>   - **The decision:** the stop is judged once a cycle (60 s) on a bid at most 30 s old, or on the held read (HELD-READ-EVERY-5S).
> - **Measured (ledger, read only; all 14 `long_term_stop` sales, 4 to 24 Nov; price paid, sale fill, the printed bid the decision saw):**
>   - **12 of the 14 stop sales filled at or ABOVE the printed bid of their decision** (for example 4 Nov: bid 6.75, sold 6.80). Two filled a little under it: 23 Nov lot 98 (bid 7.80, sold 7.70, 2 ticks) and 24 Nov lot 102 (bid 8.20, sold 8.15, 1 tick). The 3-tick offer is a marketable limit, and all 14 filled in their cycle.
>   - **The overshoot was the BID, not the order.** At the 20% stop the fills were -20.3% to -24.2% of the price paid, except the two overnight lots of 18 Nov (-29.3% and -33.1%: the dead-feed day, bids of 6.75 and 4.80 first seen at the open). At the 15% stop (24 Nov) they were -15.0%, -15.2%, -15.3% and -18.5%; the -18.5% lot's bid was already 8.20 (-18%) when the decision saw it.
> - **Your text against the code:** the code facts are right. **The cause is not.** Must-fill (6 ticks under, then the 5% ladder) offers lower on every sale and would have filled no more of them: all 14 already filled in their cycle. The loss beyond the level came from how late the decision saw the price (a gap between reads, the 18 Nov dead feed), and that is B8 (#31).
> - **Already built:** HELD-READ-EVERY-5S (22 Nov) keeps the held read trying through pauses (the 18 Nov case: the feed dead, the stop blind); the 5 s watch (it publishes only); the in-cycle retry.
> - **Enhancement:**
>   - **Do NOT make the stop must-fill now.** On the paper venue a marketable sell fills at the best bid, not at its limit (CLAUDE.md EXIT-FILL: 13 of 13 sells that filled under the printed bid filled above their limit), so must-fill would change these fills little, and it does not touch the measured cause. On a thin book it would sell lower.
>   - Fix the timing instead (#31).
>   - Keep a watch on it, record only: on the daily review, for each stop, the decision bid against the stop level and the fill (the overshoot split into "seen late" and "filled under the bid").
>   - Make it must-fill only if a stop sale ever fails to fill inside its cycle (the INV-03 check, #156, would show it).
> - **Tests (named after the mistake):** `test_a_stop_overshoot_was_blamed_on_the_order_while_the_bid_was_already_past_the_level` (review record), `test_a_must_fill_stop_sold_under_a_fill_the_touch_would_give` (if must-fill is ever built).
> - **Live check:** the review's per-stop line (decision bid, level, fill).
> - **Rollback:** display only.
> - **Touches:** record only (the advice is not to change the sale). · **Needs his word:** yes, on your list for the review line. Must-fill would be a paper change: your word.
> - **Depends on / order:** B8 (#31). Linked: R-B (#118), INV-03 (#156), lots 81 and 82 (section 11).

---

<a id="item-31"></a>

| **#31 · B8** · Exits decided once a minute; the 5 s watch only publishes |
|:--|
| Type: FIX · Confidence: C $ |

**What you gave (detail)**

- **Gap:** Exits decided about once a minute; the 5 s held-watch only publishes to the page
- **Evidence:** 5.7
- **Confidence:** C $
- **Resolution:** Let the 5 s watch act for stop, target and floor (it already has the price)
- **Type:** FIX
- **Spec (your section 14):** B8 — 5 s watch acts. Where: held_watch_mode publish path (report 3.3; engine.py:8325-8450 is the in-cycle held read; the 5 s watch lives in VERIFY app.py idle-gap loop). Change: new mode held_watch_mode = act: on each 5 s tick, for each long_term lot, run long_term_exits.decide with the tick's bid; if the verdict is stop, target, floor or session-end, enqueue a sale through the Sell fast lane (N16, manual_close_fast_lane path, VERIFY it accepts a non-operator reason) with reason unchanged. Guard: at most one sale enqueue per lot per 30 s; the 60 s engine tick remains authoritative for entries. Tests: unit test that a bid crossing the stop on a tick produces exactly one enqueue; a test that the engine tick does not double-sell a lot with a pending fast-lane sale (VERIFY the duplicate-key check covers it). Live check: order_events.meta.source = held_watch. Rollback: mode publish. Class: sells.
- **Also in your text:**
  - Section 9, this week, step 6: B7/B8/B10: must-fill stop and session-end; the 5 s watch acts; session-end fires on the last known bid
  - Section 11, what each enhancement would have done (19-24 Nov), Must-fill stop + 5 s acting (B7/B8): losers avoided or cut: 81, 82 overshoot about +$180; 23 Nov overshoots about +$20; winners lost: none; net: +$200 (mostly the dead-feed pair); reading: Mechanical; ship it
  - Section 15.3, Held lot cannot be priced: hold; try every 5 s; no new entries; sell on the first fresh bid if the stop or target is crossed; must-fill at 15:50 regardless (spec: D1, D2, B8, B10).

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:**
>   - **Cycle exits:** the exit stage runs once a cycle (60 s), with the in-cycle held read (`Engine._run_exits`, `held_read_mode` act).
>   - **The 5 s watch:** it ticks in the idle gap between cycles (about 5 to 6 reads a minute; `held_watch_mode` `publish`). It writes `~/.trading-bot/held_watch/<day>.jsonl` and the page. It never sells: `held_watch_mode: act` is reserved and refused, "act is not built yet" (CLAUDE.md HELD-WATCH-ACT and HELD-READ-EVERY-5S).
>   - **Your decision of 22 Nov 2026** (copied in CLAUDE.md HELD-READ-EVERY-5S): asked which way to build it, you wrote at 13:58:20 ET "go with your recommendation". The recommendation was one loop and no selling between cycles. The brief behind it measured about zero price gain on the 4 sales it could test, and that half of the first crossings last 30 s or less.
> - **Measured for this item (ledger and the watch files, read only; the 17 stop and target sales of 18 to 24 Nov; the first watch tick at or past the level before the sale, against the sale order):**
>   - **No watch tick before the sale:** 3 lots (87, 90, 96). The cycle saw the level first.
>   - **The usual lead:** 6 to 43 s (about one cycle) on 11 lots.
>   - **Long lags: three lots.** Lot 98 (23 Nov), 444 s. Lot 100 (23 Nov), 378 s. **Lot 102 (24 Nov), 1,391 s.**
>     - Lot 102's bid sat at $8.40 to $8.50 (the 15% level is $8.50) from 09:43:47 to 09:44:40, about one minute. Between two cycle reads, the cycle never saw it. The price came back, and the lot was stopped at 10:07 at $8.15 (-18.5%).
>   - **Selling at the first watch bid would have changed the 14 sales with a watch tick by about +$10 in all:** gains on lots 102 (+$35), 83 (+$30), 94 and 98 (+$10 each); losses on lots 82 (-$30), 103 (-$15), 91 and 99 (-$10 each), 81 and 92 (-$5 each). This assumes a fill at the watch bid, so it is idealized and hindsight.
>   - So the brief's "about zero" holds on this larger sample.
> - **Your text against the code:** agrees that the watch only publishes. Two facts to add:
>   1. It reverses your 22 Nov "go with your recommendation".
>   2. The measured gain is about zero. Acting on the watch changes WHICH lots sell (a one-minute dip like lot 102's would sell), not the average price.
> - **Already built:** the watch, its files, the fast lane (N16: a manual Sell is read and sold within seconds by an exit-only pass, `Engine.run_requested_exits`). The engine path for an exit-only pass exists; only the trigger is missing.
> - **Enhancement:**
>   - **Not now on paper.** If wanted, build it as a shadow mode first (your spec names `act`; this name is mine): `held_watch_mode: shadow_act` records "would sell now" on each watch tick that crosses a level, with no order. After 30 such events, compare the "would sell" price with the real sale (the same table as above, kept by the bot).
>   - A paper change only after that, and only with your new word (it reverses 22 Nov).
> - **Tests (named after the mistake):** `test_the_watch_shadow_sold_a_lot`, `test_a_one_tick_crossing_was_recorded_as_a_sale_signal_without_its_duration`, `test_the_watch_shadow_used_an_unstamped_quote`.
> - **Live check:** a `would_sell` row per crossing in the watch file; the review's comparison table.
> - **Rollback:** `held_watch_mode` back to `publish`.
> - **Touches:** record (shadow_act). Paper sells only after your word. · **Needs his word:** yes, it reverses your 22 Nov decision.
> - **Depends on / order:** none. Linked: B7 (#30), R-B (#118), 15.3 "Held lot cannot be priced" (#168), INV-01 (#154).

---

<a id="item-32"></a>

| **#32 · B9** · Profit floor untested and confounded with the 15% stop |
|:--|
| Type: ARM · Confidence: H $ · Linked: D14 |

**What you gave (detail)**

- **Gap:** Profit floor (24 Nov) sells at or under price paid, 3 ticks under, not must-fill: turns +10% winners into scratches; untested; went live the same morning as the 15% stop (confounded)
- **Evidence:** 5.7 rung 7a; 11A
- **Confidence:** H $
- **Resolution:** Freeze as-is this week; then register @floor_ride vs @no_floor as a proper arm
- **Type:** ARM
- **Spec (your section 14):** B9 — profit floor. Where: long_term_exits.py:579-587. Change: none live this week. Register @no_floor (floor off) as the arm against the live control. Add persistence (D14). Tests: as D14. Class: sells (ARM).
- **Also in your text:**
  - Section 9, arm order (one arm at a time, 30 sessions each): @one_lot (C1) -> @dte7 (B4) -> stock-terms stop/target (B2) -> @stop20 (E6) -> @floor_ride vs @no_floor (B9) -> QQQ-agrees (A6) -> IV-rank gate (A7).
  - Section 12, 'Rules that are NOT hard rules (bets; arm first)': listed there.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:**
>   - **The rung:** rung 7a of `long_term_exits.decide` (CLAUDE.md LONG-TERM-PROFIT-FLOOR), live since 24 Nov 07:03. It arms at +10% of the price paid on a fresh printed bid and sells at the first later fresh printed bid at or under the price paid. It pauses new `long_term` entries for 15 trading minutes after such a sale.
>   - **The memory:** the arming is held in the engine's memory only (`Engine._profit_floor_peaks`), and a restart forgets it (your D14, #60).
>   - **The loop:** its control `long_term@base` has **no** floor (the rule vocabulary has no floor rung; REG-PREP).
> - **Measured (first day, 24 Nov; the watch files and the ledger, read only):** only **one** of the 6 lots reached +10%: the 10:14 put (paid $8.95, peak watch bid $10.30, +15.1%), and it went on to its +15% target (+$149.86). The other 5 peaked at +6.5% or less. **No floor sale happened, and the floor changed no result on its first day.**
> - **Your text against the code:** agrees that it is untested and that it went live the same morning as the 15% stop (E5, #68). One fact changes your resolution: **"register @floor_ride vs @no_floor as a proper arm" cannot test the live floor.**
>   - The loop's control has no floor at all, so `@no_floor` is the control itself.
>   - `long_term@floor_ride` is a DIFFERENT rule: the vocabulary-2 floor and ride, arming at +12% and selling at +8%; or, from +15%, riding a turn. It is not the live +10% / break-even floor.
>   - So the loop can test "a floor of that shape" against "no floor", but never the live floor.
> - **Already built:** the floor, its boot line, its prod pin, its rollback row, the record-only exit look (`exit_detail`, "profit floor: armed ..."), and the brief's replay (CLAUDE.md: 19 same-day lots, +$225 with the 15% stop; the earlier overnight era says the opposite; hindsight, before fees).
> - **Enhancement:**
>   1. **Freeze this week:** nothing to do. The floor is on; it waits for the Friday decision with the stop (#5).
>   2. **To measure the LIVE floor:** a record-only line per lot on the daily review:
>      - whether the lot armed (peak fresh bid ≥ +10%);
>      - whether the floor sold it;
>      - what the lot would have done without the floor (the next rung that fires later on the recorded bids: target, stop or the same-day sale).
>      That is a replay of `decide` with the floor off on the lot's own recorded bids. It needs the arming to be recorded (D14, #60).
>   3. **To test it in the loop:** a new rung kind in the rule vocabulary that equals the live floor (vocabulary 5), then a new pre-registered arm. Until then, `@floor_ride` answers a different question.
> - **Tests (named after the mistake):** `test_the_review_had_no_line_for_a_floor_sale`, `test_the_floor_replay_used_a_bid_the_engine_never_saw`, `test_floor_ride_was_reported_as_the_live_floor`.
> - **Live check:** the review's floor lines; `long_term_profit_floor` exits in `order_events`.
> - **Rollback:** the floor's own row: `long_term_profit_floor_enabled` false.
> - **Touches:** record (the review line). Paper is unchanged. · **Needs his word:** yes, on your list for the review change; a floor change is a paper setting.
> - **Depends on / order:** D14 (#60). Linked: E5 (#68), OD5 (#5), lots 99 and 100 (section 11).

---

<a id="item-33"></a>

| **#33 · B10** · Same-day sale with no fresh bid holds past the bell |
|:--|
| Type: FIX · Confidence: C · Linked: R-C |

**What you gave (detail)**

- **Gap:** Same-day sale with no fresh bid holds: a lot can pass the bell
- **Evidence:** 5.10 item 13
- **Confidence:** C
- **Resolution:** Session-end fires on the last known bid at 15:50 regardless of age
- **Type:** FIX
- **Spec (your section 14):** B10 — session-end with stale bid. Where: long_term_exits.py:551-570 (needs a fresh bid; else holds). Change: if no fresh bid and clock >= close - 10 min, use the last known bid regardless of age, must-fill, reason long_term_session_end_stale. Tests: unit test both branches. Live check: count of lots open after 16:00 = 0. Rollback: setting long_term_session_end_stale_ok false. Class: sells. Hard rule R-C.
- **Also in your text:**
  - Section 9, this week, step 6: B7/B8/B10: must-fill stop and session-end; the 5 s watch acts; session-end fires on the last known bid
  - Section 15.1, INV-02: No long_term lot open after 16:00:30 ET (checked after close; action: ERROR; next-day review item; B10 path must fire at 15:50).
  - Section 15.3, Held lot cannot be priced: hold; try every 5 s; no new entries; sell on the first fresh bid if the stop or target is crossed; must-fill at 15:50 regardless (spec: D1, D2, B8, B10).

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:** the same-day sale is the last rung of `long_term_exits.decide` (LONG-TERM-SAME-DAY). From 15:40 ET (15:30 before a report; 12:40 on a 13:00 close) a due lot is sold at the first FRESH printed bid (at most 30 s old). With no fresh bid it HOLDS and says "same-day sale due, no fresh printed bid", asked again every cycle. The sale is a must-fill offer (`LONG_TERM_SESSION_END` is in `MUST_FILL_REASONS`). The held read keeps trying every 5 s in the idle gap (HELD-READ-EVERY-5S); after a 429 it waits 60 s, then 120, 300 and 900 s when 429s repeat.
> - **Measured (ledger and log, read only, 19 to 24 Nov):**
>   - **No `long_term` lot was carried past the bell** since the same-day rule (every lot opened since 19 Nov closed the same Eastern day).
>   - All 5 same-day sales went out between **15:40:12 and 15:41:14 ET**.
>   - The log never holds "same-day sale due, no fresh printed bid".
>   - So the failure your row names has not happened in 5 of 5 cases. It remains possible: a dead feed (17 Nov), repeated 429s (a 900 s wait covers the last 15 minutes), or the host asleep.
> - **Your text against the code:** agrees on the code. "Regardless of age" needs one limit: a sale off an old bid is still a LIMIT order. If the market moved down since that bid, it does not fill. If it moved up, it fills at the better bid. So the fallback helps only when the read is blind and the price is near the last bid; it cannot sell a lot whose market cannot be reached.
> - **Already built:** the fresh-bid rule; must-fill on the same-day sale; the held read that keeps trying; the 15:29 last-entry buffer, so no lot is bought inside the flatten window.
> - **Enhancement (your spec, with one change):**
>   - If no fresh bid exists at 15:50 ET (the calendar close minus 10 minutes), offer the lot at the newest known printed bid whatever its age, as `long_term_session_end_stale`, must-fill, with the retry ladder.
>   - Write one ERROR line naming the bid's age.
>   - Change from your spec: also send it at 15:55 at a lower step if the 15:50 offer did not fill (two tries before the bell).
>   - A setting `long_term_session_end_stale_ok` (default true after the build; false = today's rule).
> - **Tests (named after the mistake):** `test_a_lot_passed_the_bell_while_a_known_bid_existed`, `test_the_stale_session_end_fired_before_1550`, `test_the_stale_session_end_used_a_bid_from_yesterday`, `test_the_stale_session_end_sent_two_orders_for_one_lot`.
> - **Live check:** your INV-02 (#155): no `long_term` lot open after 16:00:30 ET; the count of `long_term_session_end_stale` sales (expected 0 on a normal day).
> - **Rollback:** the setting to false, then a restart.
> - **Touches:** paper sells (only on a blind afternoon). · **Needs his word:** yes, a paper change.
> - **Depends on / order:** none. Linked: R-C (#119), INV-02 (#155), 15.3 "Held lot cannot be priced" (#168).

---

<a id="item-34"></a>

| **#34 · B11** · 15:40 exit on a 28-day contract: no hold thesis |
|:--|
| Type: DECIDE · Confidence: H · Linked: B2, E2 |

**What you gave (detail)**

- **Gap:** 15:40 time exit on a 28-day instrument: no stated thesis for holding to 15:40 vs 1 hour
- **Evidence:** 5.1
- **Confidence:** H
- **Resolution:** Define the hold horizon explicitly, then pick DTE to match
- **Type:** DECIDE
- **Spec (your section 14):** B11 — hold horizon. DECIDE. When decided, long_term_hold_horizon_min becomes a setting read by B2's sigma_h and by the what-if grader (E2). Class: record until B2.
- **Also in your text:**
  - Decisions list, #6: Hold horizon for long_term: 1 hour, to close, or last 30 min (default if no answer: DTE and target stay mismatched; row: B11).
  - Other rows or specs that name it: B2, B6.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Same decision as #6 (OD6); see there** for the code, the measured hold times (median 38 minutes on the 25 same-day lots), the three horizons and the no-code loop arm `long_term@hold60`.
> - **What B11 adds:** your section 14 says the chosen horizon becomes ONE setting, `long_term_hold_horizon_min`, read by three users:
>   1. the exit (a time rung);
>   2. B2's sigma for the stock-terms levels (#25);
>   3. the what-if grader of E2 (#65), so a what-if is graded at the strategy's own horizon and not at a flat one hour.
>   - That makes it a shared input: decide it before #25 and #65 are built, or they each pick their own horizon.
> - **Your text against the code:** agrees. No setting holds a planned horizon today. The flat one-hour grade of the what-if rows (E2) is a horizon chosen by the grader, not by the strategy.
> - **Enhancement:** the setting (default 0 = "to the close", today's rule), with its three readers. At 0 the exit does nothing new; the grader and B2 then read "to the close".
> - **Tests (named after the mistake):** `test_the_grader_and_the_exit_used_two_different_horizons`, `test_a_zero_horizon_added_a_time_exit`.
> - **Live check:** the boot line names the horizon; the grader's rows carry the horizon they used.
> - **Rollback:** the setting to 0.
> - **Touches:** paper sells (only when set); record (the grader). · **Needs his word:** yes, your DECIDE row.
> - **Depends on / order:** decide before #25 and #65. Linked: OD6 (#6), B4 (#27), E2 (#65).

---

<a id="item-35"></a>

| **#35 · B12** · Floor retry can be sent below the price paid |
|:--|
| Type: FIX · Confidence: C |

**What you gave (detail)**

- **Gap:** Floor retry can be sent below price paid
- **Evidence:** 5.7
- **Confidence:** C
- **Resolution:** Floor retry floors at paid - 1 tick
- **Type:** FIX
- **Spec (your section 14):** B12 — floor retry below paid. Where: engine.py:5757-5788 retry logic ("a profit-floor retry can be" below paid). Change: floor the retry at paid - 1 tick. Tests: unit. Live check: no floor sale fills below paid - 1 tick. Rollback: flag. Class: sells.
- **Also in your text:** none.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:**
>   - **The guard:** the in-cycle retry of an exit (`Engine._retry_exit_in_cycle`, `src/tbot/engine.py` around line 6594-6610). For a GAIN reason (`_ALL_GAIN_REASONS`, line 166) it sends no retry when the freshest printed bid is under the price paid ("RETRY n not sent: the freshest printed bid ... is not at or above the ... paid").
>   - **The floor is kept out of it on purpose:** `REBUY_HOLD_ANY_RESULT` (`src/tbot/paper_trading/risk/long_term_exits.py:191-198`) says the floor is "Deliberately NOT in" the gain sets, because "a gain reason's in-cycle retry is not sent under the price paid, which is exactly where a floor sale is struck".
> - **What the floor does (read):** it sells at the first fresh bid AT OR UNDER the price paid, and the first offer is 3 ticks under that bid. So **the first offer is already 3 or more ticks under the price paid by design**. CLAUDE.md LONG-TERM-PROFIT-FLOOR: "A floor sale lands typically 1% to 3.5% of the price paid UNDER the level".
> - **Measured:** no floor sale has happened yet (first day 24 Nov; #32). Nothing to measure.
> - **Your text against the code:** the fact is right (a floor retry can go under the price paid). **The fix would break the floor.** A cap at "paid - 1 tick" sits ABOVE the floor's own FIRST offer (bid - 3 ticks, with bid ≤ paid). With the cap, a floor sale on a bid that gapped down would never be sent, and the lot would ride to the stop. That is the case the floor exists to stop.
> - **Already built:** the gain-retry guard; the floor's own 15-minute pause after a floor sale; the re-buy hold on the sold contract.
> - **Enhancement:**
>   - **Do not cap at paid - 1 tick.**
>   - If the aim is to limit how far under the level a floor sale may go, the matching control is a floor on the OFFER, measured from the level: for example no floor offer under `paid × (1 - long_term_profit_floor_max_slip)` (a new setting; default 1.0 = no limit, today's rule). Past that, the lot is left to the stop. This is a bet (it trades a smaller floor loss for a chance of the full stop), so it is an arm, not a fix.
>   - Record each floor sale's fill against the level on the review (with #32).
> - **Tests (named after the mistake):** `test_a_capped_floor_retry_left_the_lot_to_the_stop` (if a cap is ever built), `test_the_review_hid_how_far_under_the_level_a_floor_sale_filled`.
> - **Live check:** the review's floor lines (#32).
> - **Rollback:** the setting back to 1.0.
> - **Touches:** paper sells (only if a limit is set). · **Needs his word:** yes for any limit (a paper setting).
> - **Depends on / order:** #32. Linked: B9 (#32), D14 (#60).

---

<a id="item-36"></a>

| **#36 · B13** · Picker ranks on DTE and delta, not spread or IV |
|:--|
| Type: ARM · Confidence: C |

**What you gave (detail)**

- **Gap:** Picker ranks on DTE nearest 28 then delta nearest 0.35; spread, OI and IV do not rank
- **Evidence:** 5.3
- **Confidence:** C
- **Resolution:** Rank by (spread/mid) and IV rank after the DTE filter
- **Type:** ARM
- **Spec (your section 14):** B13 — picker ranking. Where: long_term.py:613 (rank by |DTE - 28| then |delta - 0.35|). Change (ARM): setting long_term_rank_mode = dte_delta (now) | cost: after the DTE and delta filters, rank by spread/mid ascending, then IV rank ascending, then |delta - 0.35|. Tests: unit on a synthetic chain. Live check: gate-first record shows the alternative. Rollback: mode. Class: buys (ARM).
- **Also in your text:**
  - Section 9, next 2 weeks, step 12: B1/B2/B13: stop and target in stock terms; rank picks by spread and IV rank. Arms

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:** `pick_contract` (`src/tbot/paper_trading/compute/long_term.py`).
>   - **Filters, in order, before any ranking:** right, 14 to 90 days, |delta| 0.08 to 0.65, R3's liquidity (spread ≤ 5% of mid, open interest ≥ 200, mid ≥ $0.50), cost ≤ $1,000 and the budget, not held, not cooled off.
>   - **The rank:** `survivors.sort(key=lambda t: (abs(t[1] - profile.target_dte), abs(t[2] - 0.35)))`, then the first. Spread, open interest and IV do not rank.
>   - **Already ranked elsewhere:** `rank_contracts` exists for the gate-first record (wave 3, record only).
> - **Measured for this item (the recorded option book of 24 Nov, read only; the same filters rebuilt at the snapshot just before each of the 6 buys):**
>   - **The rebuild picks the same contract as the bot in 6 of 6 cases**, so it matches the code.
>
>     | Buy | Survivors | Spread of the pick | Tightest survivor (any expiry) | Tightest, same expiry |
>     |:--|--:|--:|:--|:--|
>     | 09:34 call | 15 | 2.05% | 425C 18 Dec, 1.44% | the same |
>     | 10:14 put | 6 | 4.55% | 320P 15 Jan (52 d), 3.19% | 340P, 4.44% |
>     | 10:28 put | 7 | 3.64% | 305P 18 Dec, 3.03% | the same |
>     | 11:37 put | 5 | 3.17% | the pick itself | the pick itself |
>     | 12:45 call | 13 | 4.93% | 405C 11 Dec (17 d), 2.54% | 420C, 4.53% |
>     | 15:21 put | 12 | 3.60% | 300P 18 Dec, 3.25% | the same |
>
>   - A spread-first rank (any expiry) would have saved about 0.35 to 2.4 points of premium on 5 of 6 buys, about $3 to $23 a lot at these prices; inside the same expiry, 0.1 to 0.6 points.
>   - It mostly picks a FARTHER strike (smaller delta: 425C against 415C, 305P against 325P), so each lot moves less per dollar of TSLA. Hindsight, one day.
>   - The book spread is not the fill spread: the entry read prices off a fresh quote (#24).
> - **Your text against the code:** agrees. One caution on your spec ("rank by spread/mid, then IV rank, then |delta - 0.35|"): ranking by spread FIRST across 14 to 90 days drops the 28-day target and can choose a 52-day contract (10:14). And no per-contract "IV rank" exists in the code; only the index ATM IV rank does (#18).
> - **Already built:** `rank_contracts` (the ranked list the gate-first shadow records), and the gate-first table `long_term_gate_first`.
> - **Enhancement (ARM, as you wrote):**
>   - A setting `long_term_rank_mode` (`dte_delta` = today; `cost` = after the DTE and delta filters, keep the expiry nearest 28, then rank by spread ÷ mid, then by |delta - 0.35|).
>   - Keep the expiry first, so the bet stays the same and only the friction changes.
>   - Test it first as a loop arm: the rule vocabulary has no rank field today, so this is a vocabulary-5 field and a new pre-registration.
> - **Tests (named after the mistake):** `test_the_cost_rank_left_the_target_expiry`, `test_the_cost_rank_picked_a_contract_that_failed_a_filter`, `test_the_default_rank_changed_a_recorded_pick` (replay 24 Nov: the same 6 picks).
> - **Live check:** `meta.long_term.picker_rank` and the rank mode on each entry order.
> - **Rollback:** the setting back to `dte_delta`.
> - **Touches:** paper buys (which contract). · **Needs his word:** yes (a paper setting; the arm needs your `register`).
> - **Depends on / order:** C6 (#42). Linked: B1 (#24), A7 (#18).

## C. Sizing, stacking and risk

---

<a id="item-37"></a>

| **#37 · C1** · Same-side stacking (@one_lot) |
|:--|
| Type: ARM · Confidence: C $ |

**What you gave (detail)**

- **Gap:** Same-side stacking: one new lot per cycle while the sign holds, bounded only by R20/R21/R15/cash
- **Evidence:** 5.4; 23 Nov lot 3 bought 7 min after lot 2
- **Confidence:** C $
- **Resolution:** @one_lot: one open long_term lot at a time. Strongest candidate arm
- **Type:** ARM
- **Spec (your section 14):** C1 — one lot at a time (ARM @one_lot). Where: entry gates in src/tbot/engine.py:2748-2925 (loss cool-off, profit cool-off, last-entry buffer, floor pause, tier, same-key). Now: nothing refuses a second long_term lot while one is open except R22 (opposite side) and R21/R15 (money). Change: new gate after the floor pause: if long_term_max_open_lots (default 0 = unlimited; arm sets 1) > 0 and open long_term lots >= it, refuse with reason long_term_max_open_lots. Count open lots from the reconciled position book, not long_term.json (VERIFY which is authoritative after a restart; use the venue reconcile). Tests: unit test with 1 open lot and setting 1 refuses, setting 0 allows; replay 20, 23, 24 Nov and print which lots disappear (expect 92, 95, 97 on 20 Nov; 100 on 23 Nov; 104 on 24 Nov). Live check: refusal rows with that reason. Rollback: 0. Class: buys (ARM; the arm is the shadow copy, paper stays at 0 until the gate).
- **Also in your text:**
  - Section 9, arm order (one arm at a time, 30 sessions each): @one_lot (C1) -> @dte7 (B4) -> stock-terms stop/target (B2) -> @stop20 (E6) -> @floor_ride vs @no_floor (B9) -> QQQ-agrees (A6) -> IV-rank gate (A7).
  - Section 11, lot 100 (23 Nov 10:11, 11 Dec 415C, -$175.13): Bought 7 min after lot 99 while 99 was open (stacking); reached +12%, fell to the stop Gap: C1, B3. Enhancement: @one_lot (skips it); profit floor (cuts it to about -$5). Status: Floor built; one_lot ARM.
  - Section 11, lot 104 (24 Nov 11:37, 24 Dec 330P, -$120.13): Bought while 105 was open and losing (stacking), 4 min before the day's low Gap: C1, A5. Enhancement: @one_lot. Status: ARM.
  - Section 11, what each enhancement would have done (19-24 Nov), @one_lot (C1): losers avoided or cut: 100: +$175; 104: +$120; winners lost: Friday lots 92, 95, 97 overlapped an open lot: -$210; net: +$85; reading: Wins on chop, loses on trend: the same trade-off as the stop size. Needs the arm
  - Section 12, 'Rules that are NOT hard rules (bets; arm first)': listed there.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:** nothing limits the number of open `long_term` lots except money and counts:
>   - R20 (10 entries a day);
>   - R21 (the $2,000 envelope of open cost);
>   - R15 (open positions and deployed share);
>   - R14 (buying power);
>   - R22 (no OPPOSITE side, #19).
>   - A second lot on the same side is allowed. The candidate loop's gates (`src/tbot/engine.py`, the `long_term` branch around lines 2770-2800: the last-entry buffer, the floor pause) have no lot count.
> - **Measured (ledger, read only; all 39 round trips; a lot is "stacked" when another `long_term` lot was open at its buy):**
>
>   | Set | Lots | Wins | Net | Mean |
>   |:--|--:|--:|--:|--:|
>   | Stacked | 11 | 7 | **+$201.57** | +$18.3 |
>   | Alone | 28 | 16 | +$581.26 | +$20.8 |
>   | Stacked, same-day era | 7 | – | +$67.09 | – |
>
>   - All 11 stacked lots were on the SAME side as the open lot.
>   - The losers: 10 Nov (-$165.13), 16 Nov (-$250.13, the dead-feed pair), 23 Nov lot 100 (-$175.13), 24 Nov lot 104 (-$120.13).
>   - The winners: 12 Nov (+$324.87, +$224.87) and Friday 20 Nov (four lots, +$339.47).
> - **Your text against the code:** agrees on the code. On the evidence: stacked lots did NOT lose more than lone lots on this record. Your section 11 says the same for the same-day era (+$85 on 4 days: it wins on chop and loses on trend). So @one_lot is a bet, as you labelled it.
> - **Already built:** the arm `long_term@one_lot` (`risk.max_open_lots` 1; one field from the control; in the K = 4 family, #1).
> - **Enhancement:**
>   - Register `@one_lot` in the sitting (#1). No paper change before its looks.
>   - If it passes later, your spec's setting `long_term_max_open_lots` (default 0 = no limit) is the paper switch. Count the open lots from the reconciled book, not from `long_term.json`.
> - **Tests (named after the mistake):** `test_a_second_long_term_lot_was_bought_with_max_open_lots_1`, `test_the_lot_count_read_a_stale_file_after_a_restart`, `test_the_lot_cap_blocked_an_exit`.
> - **Live check:** the arm's paired sessions; later, refusal rows with reason `long_term_max_open_lots`.
> - **Rollback:** retire the arm; the setting back to 0.
> - **Touches:** shadow now; paper buys later. · **Needs his word:** yes (your `register`; a paper setting later).
> - **Depends on / order:** #1. Linked: C2 (#38), lots 100 and 104 (section 11).

---

<a id="item-38"></a>

| **#38 · C2** · No pause after a stop |
|:--|
| Type: FIX · Confidence: C $ · Linked: C3, C7, R-D |

**What you gave (detail)**

- **Gap:** No pause after a stop (only that contract cools off 1 h)
- **Evidence:** 23 Nov lot 4 bought 2 min after lot 3's stop
- **Confidence:** C $
- **Resolution:** 15-min no-entry after any long_term exit (generalize the floor-pause code)
- **Type:** FIX
- **Spec (your section 14):** C2 / C3 / C7 — no-entry after any exit. Where: engine.py:2796, 9085-9112 (15-min pause after a profit-floor sale). Now: the pause exists for floor sales only; loss cool-off (:2748, 8965-8984) and profit cool-off (:2763, 8986-9018) are per contract. Change: generalize the floor pause into long_term_post_exit_pause_min (default 0 = off; hard rule R-D/C2 sets 15 on paper by decision) applied after any long_term exit reason except long_term_session_end. Keep the per-contract cool-offs. Persist the last exit time in long_term.json so a restart does not clear it (VERIFY the floor pause already persists; report 5.9 says floor peaks are lost, pause not stated). Tests: unit test per reason; replay 24 Nov: lot 105 absent; replay 20 Nov: lots 91 and 93 absent (document the -$195 cost in the test's docstring so nobody "fixes" it later). Live check: refusal reason long_term_post_exit_pause. Rollback: 0. Class: buys. Note: section 11 shows this rule is net negative on the 4-day sample; it is listed as a hard rule only if the operator accepts that trade-off (decision 11 in the top table). Otherwise it is an ARM.
- **Also in your text:**
  - Section 9, this week, step 7: C2/C3/C7: 15-min no-entry after any long_term exit. This is the week's one paper change. Register it as an arm first if you prefer; otherwise ship it Sunday with a written decision rule
  - Section 11, what each enhancement would have done (19-24 Nov), 15-min no-entry after any exit (C2/C3): losers avoided or cut: 105: +$85; winners lost: Friday 91 (bought 2 s after 90's target) and 93 (1 s after 92's): -$195; net: -$110; reading: Negative on this sample. The re-buy-right-after-a-sale rule is what made Friday's 8-for-8. Do not ship without the arm
  - Section 12, 'Rules that are NOT hard rules (bets; arm first)': listed there.
  - Other rows or specs that name it: C3, C7, A8.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:**
>   - **After a stop:** only the SAME contract is held back. The loss cool-off is per contract (`closed_at_a_loss_since`), and so is the profit cool-off after a target (15 trading minutes, per contract).
>   - **After a profit-floor sale only:** a pause of ALL new `long_term` entries for 15 trading minutes (`src/tbot/engine.py:2791-2800`, `_profit_floor_pause_left` at 9085; LONG-TERM-PROFIT-FLOOR).
>   - No pause follows a stop, a target, a same-day sale or a manual Sell.
> - **Measured (ledger, read only; all 39 round trips; every buy made within 15 minutes after the most recent `long_term` sale, grouped by that sale's reason):**
>
>   | After a sale by | Buys | Wins | Net | Of which |
>   |:--|--:|--:|--:|:--|
>   | stop | 5 | 3 | **-$35.68** | 3 bought the OTHER side: +$99.86, +$149.86, -$145.13 |
>   | target | 8 | 4 | **-$166.05** | 3 re-bought 1 to 4 s after the sale: +$134.87, +$59.86, -$85.12 |
>   | operator Sell | 2 | 2 | +$229.73 | |
>   | all | 15 | 9 | **+$28.00** | |
>
>   - So a 15-minute pause after ANY exit would have removed +$28.00 on this record: about zero, slightly negative.
>   - After stops only: +$35.68 saved. After targets only: +$166.05 saved, but it removes Friday's two quick re-buys (+$194.73).
>   - Hindsight; it ignores what the bot would have bought later instead. n = 15: noisy.
> - **Your text against the code:** agrees on the code. Your own section 11 table says this pause is negative on the 4 same-day days (-$110, because Friday's re-buys won), and "Do not ship without the arm". That conflicts with your section 9 step 7 ("This is the week's one paper change ... otherwise ship it Sunday"). On the whole record it is about zero.
> - **Already built:** the per-contract cool-offs; the floor pause (the code to generalize, `long_term_profit_floor_pause_min`).
> - **Enhancement:**
>   - **An arm first:** `long_term@pause15` with one field. It needs a new rule field in the vocabulary (a pause after any exit; the replay has the per-rule book to apply it). A new pre-registration and your `register`.
>   - **If you still want it on paper this week:** your spec's setting `long_term_post_exit_pause_min` (default 0 = off), set to 15 by your decision, with the decision rule written first (your section 9 rule 2). The measured cost and gain are about even on the record.
> - **Tests (named after the mistake):** `test_a_buy_came_seconds_after_a_long_term_sale_with_the_pause_on`, `test_the_pause_blocked_an_exit`, `test_a_restart_forgot_the_last_exit_of_the_day` (seed from the ledger, as the floor pause does).
> - **Live check:** a routine note `long_term: paused N trading minutes after the <reason> sale of <contract>` on the cycles in the pause.
> - **Rollback:** the setting back to 0.
> - **Touches:** paper buys (refusal only). · **Needs his word:** yes (a paper setting).
> - **Depends on / order:** none. Linked: C3 (#39), C7 (#43), R-D (#120, the slip noted there), lot 105 (section 11).

---

<a id="item-39"></a>

| **#39 · C3** · Re-buy 5 s after a target sale |
|:--|
| Type: FIX · Confidence: C $ · Linked: C2, C7, R-D |

**What you gave (detail)**

- **Gap:** Re-buy 5 s after a target sale (profit cool-off is per contract)
- **Evidence:** 24 Nov 10:28:15, -$85.12
- **Confidence:** C $
- **Resolution:** Same as C2
- **Type:** FIX
- **Spec (your section 14):** C2 / C3 / C7 — no-entry after any exit. Where: engine.py:2796, 9085-9112 (15-min pause after a profit-floor sale). Now: the pause exists for floor sales only; loss cool-off (:2748, 8965-8984) and profit cool-off (:2763, 8986-9018) are per contract. Change: generalize the floor pause into long_term_post_exit_pause_min (default 0 = off; hard rule R-D/C2 sets 15 on paper by decision) applied after any long_term exit reason except long_term_session_end. Keep the per-contract cool-offs. Persist the last exit time in long_term.json so a restart does not clear it (VERIFY the floor pause already persists; report 5.9 says floor peaks are lost, pause not stated). Tests: unit test per reason; replay 24 Nov: lot 105 absent; replay 20 Nov: lots 91 and 93 absent (document the -$195 cost in the test's docstring so nobody "fixes" it later). Live check: refusal reason long_term_post_exit_pause. Rollback: 0. Class: buys. Note: section 11 shows this rule is net negative on the 4-day sample; it is listed as a hard rule only if the operator accepts that trade-off (decision 11 in the top table). Otherwise it is an ARM.
- **Also in your text:**
  - Section 9, this week, step 7: C2/C3/C7: 15-min no-entry after any long_term exit. This is the week's one paper change. Register it as an arm first if you prefer; otherwise ship it Sunday with a written decision rule
  - Section 11, lot 105 (24 Nov 10:28, 18 Dec 325P, -$85.12): Bought 5 s after lot 103 sold at its target; TSLA bottomed 11:41 then rose Gap: C3. Enhancement: 15-min no-entry after any exit. Status: Open.
  - Section 11, what each enhancement would have done (19-24 Nov), 15-min no-entry after any exit (C2/C3): losers avoided or cut: 105: +$85; winners lost: Friday 91 (bought 2 s after 90's target) and 93 (1 s after 92's): -$195; net: -$110; reading: Negative on this sample. The re-buy-right-after-a-sale rule is what made Friday's 8-for-8. Do not ship without the arm
  - Section 12, 'Rules that are NOT hard rules (bets; arm first)': listed there.
  - Other rows or specs that name it: C2, C7.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Same build as #38 (C2); see there** for the code (the profit cool-off is per contract) and the full table.
> - **What C3 adds (measured, ledger, read only):** three buys came 1 to 4 seconds after a `long_term` target sale, each on the same side:
>   - Fri 20 Nov, lot 91, 2 s after lot 90's target: **+$134.87**.
>   - Fri 20 Nov, lot 93, 1 s after lot 92's target: **+$59.86**.
>   - Tue 24 Nov, lot 105, 4 s after lot 103's target: **-$85.12**.
>   - Together **+$109.61**. A pause after a target would have removed them.
> - **Why it happens (read):** the target sale and the next entry run in the same cycle. Exits run first, then the entry loop sees a free envelope (R21) and the direction still on, and picks the nearest-28-day contract. The sold contract is held back by the profit cool-off, so ANOTHER contract is bought: 18 Dec 330P → 15 Jan 300P (lots 90 → 91), 18 Dec 300P → 4 Dec 335P (92 → 93), 18 Dec 350P → 18 Dec 325P (103 → 105).
> - **Your text against the code:** agrees. Your section 11 says the rule that re-buys right after a sale "is what made Friday's 8-for-8". The record above says the same: 2 of the 3 quick re-buys won.
> - **Already built:** the per-contract profit cool-off (`reentry_after_profit_cooloff_minutes`); the floor pause (after floor sales only).
> - **Enhancement:** none separate from #38. If an arm is built, one field "pause after a TARGET sale" can be tested apart from "pause after a STOP sale", since the record points opposite ways for the two (#38).
> - **Tests (named after the mistake):** `test_another_contract_was_bought_in_the_cycle_of_a_target_sale_with_the_pause_on` (if built).
> - **Live check:** as #38.
> - **Rollback:** as #38.
> - **Touches:** paper buys (refusal only, if built). · **Needs his word:** yes.
> - **Depends on / order:** #38. Linked: lots 91, 93, 105 (section 11, lot 105).

---

<a id="item-40"></a>

| **#40 · C4** · No loss halt on paper (3 stops a day = done) |
|:--|
| Type: DECIDE · Confidence: C · Linked: R-E |

**What you gave (detail)**

- **Gap:** No loss halt on paper: worst day about 10 fills x $900
- **Evidence:** 4.3 (operator decision 18 Nov)
- **Confidence:** C
- **Resolution:** 3 stops in a day = done for the day, paper included. Not for safety: for measurability (one 10-stop day swamps 30 sessions of evidence)
- **Type:** DECIDE
- **Spec (your section 14):** C4 — daily stop count. Where: engine.py:8044-8200 (kill switch, drawdown, losing-days; all return "not halted" on paper because paper_loss_halts_enabled False). Change: a new, separate gate long_term_max_stops_per_day (default 0 = off; set 3 by decision) counting long_term_stop fills today from the ledger (order_events where reason = long_term_stop and fill date = today ET); when reached, refuse new long_term entries with reason long_term_daily_stop_count; exits unaffected. It does not touch paper_loss_halts_enabled. Tests: unit; replay 23 Nov with 3: lot 101 absent (+$9.86 lost, note it). Live check: refusal reason; review prints stops per day. Rollback: 0. Class: buys. Hard rule R-E.
- **Also in your text:**
  - Decisions list, #3: Daily stop count (3 stops = done) on paper, reversing the 18 Nov "never stop" (default if no answer: unbounded bad days; record not measurable; row: C4, R-E).
  - Section 15.3, 3 stops already today: no entries; exits unaffected (spec: C4).
  - Other rows or specs that name it: C5.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Same build and decision as #3 (OD3); see there** for:
>   - the code (the three paper halts only log, `paper_loss_halts_enabled` False);
>   - your 18 Nov words this reverses;
>   - the record: 3 stops on 23 Nov, 4 on 24 Nov. A 3-stop rule gives -$9.86 on 23 Nov and +$185.26 on 24 Nov: +$175.40 in all, hindsight, 2 days;
>   - the setting `long_term_max_stops_per_day` (default 0 = off).
> - **What C4 adds:** your section 14 spec counts `long_term_stop` fills of the Eastern day from the ledger (`order_events` with reason `long_term_stop`). Measured, the reason sits in `order_events.payload_json → meta.reason` of the exit order, so the count is one ledger query and needs no new table. Seed it at boot from the same query, as the floor pause is seeded (`seed_profit_floor_sales`).
> - **Your text against the code:** agrees. The worst-day figure "about 10 fills x $900" is corrected in #3 (R20 and R21 bound it: about 10 stops of about $150 to $300 each).
> - **Tests, live check, rollback, touches:** as #3.
> - **Needs his word:** yes (#3).
> - **Linked:** OD3 (#3), R-E (#121), 15.3 "3 stops already today" (#173).

---

<a id="item-41"></a>

| **#41 · C5** · R7 friction budget off for long_term |
|:--|
| Type: - · Confidence: C · Linked: C4 |

**What you gave (detail)**

- **Gap:** R7 (friction budget) off for long_term
- **Evidence:** 4.1
- **Confidence:** C
- **Resolution:** Leave off if C4 is adopted
- **Type:** -
- **Spec (your section 14):** C5 — R7. No change.
- **Also in your text:** none.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:** R7 (the day's friction budget, `capital × daily_friction_budget_fraction` = $1,000 × 0.05 = **$50 a day**, `config.py:808`) is not enforced for a real-tier `long_term` buy on paper, because `paper_friction_budget_enabled` is False (`config.py:1331`; CLAUDE.md PAPER-LOSS-HALTS-OFF, 18 Nov). Its friction is also kept out of the shared tally that the other strategies' R7 reads. Prod is pinned True.
> - **Measured (ledger, read only; the post-mortem's spread leg and the fees, same-day era):**
>
>   | Day | Lots | Spread cost | Fees |
>   |:--|--:|--:|--:|
>   | 19 Nov | 7 | $150.00 | $0.91 |
>   | 20 Nov | 8 | $240.00 | $1.06 |
>   | 23 Nov | 4 | $37.50 | $0.53 |
>   | 24 Nov | 6 | $210.00 | $0.78 |
>
>   - The 23 Nov spread leg is low because three of its post-mortems were stored `unavailable` before the wave-5 clock fix (CLAUDE.md HOST-CLOCK); those rows were not rewritten.
>   - With R7 on, the $50 budget would allow one or two `long_term` round trips a day.
> - **Your text against the code:** agrees ("leave off if C4 is adopted"). One addition: with R7 off and no C4, nothing bounds the day's friction except R20 (10 entries a day): about $300 to $450 of spread on a 10-entry day.
> - **Already built:** R7, the switch, the separate friction tally for `long_term` (so its friction does not shrink the shadow strategies' budget).
> - **Enhancement:** no change. Decide C4 (#3 / #40) first. If you say no to C4, consider R7 back on for `long_term` (one row, `paper_friction_budget_enabled` true; it also turns R7 back on for the shared tally).
> - **Tests (named after the mistake):** none new (PAPER-LOSS-HALTS-OFF has them).
> - **Live check:** the review's friction line per day (spread + fees).
> - **Rollback:** the existing row.
> - **Touches:** paper buys only if the row changes. · **Needs his word:** yes for any change (a paper setting).
> - **Depends on / order:** #3. Linked: C4 (#40).

---

<a id="item-42"></a>

| **#42 · C6** · Picker returns one pick, usually refused (gate-first) |
|:--|
| Type: FIX · Confidence: C · Linked: B1 |

**What you gave (detail)**

- **Gap:** $2,000 float vs $1,000 contracts: R14/R15 refuse 85-95% of cycles; picker returns one pick, usually refused
- **Evidence:** 24 Nov R15 158 / R14 141 of 186
- **Confidence:** C
- **Resolution:** Gate-first picker: run R6/R9/R14/R15/R21 inside pick_contract and return the best allowed contract
- **Type:** FIX
- **Spec (your section 14):** C6 — gate-first picker. Where: long_term.py:559-614 pick_contract; the gate-first record already exists (wave 3, long_term_gate_first, record only). Change: setting long_term_picker_mode = one (now) | gate_first. In gate_first, pick_contract returns the ranked list (top 10); the proposer (app.py:9183-9188) runs the cheap rules in order R6-line (spread <= 3.75% of ask, or B1's setting), R9 (age), R21 (envelope), R15 (count/deployed), R14 (buying power) on each candidate using the same functions the engine uses (VERIFY they can be called outside the engine tick without side effects; if not, factor pure predicates out of rules.py) and proposes the first that passes. R17, R3, R22 and the rest still run in the engine as now. Tests: unit on a synthetic chain where the first pick fails R9 and the second passes; replay 24 Nov and count how many of the 181 refused cycles would have produced an allowed pick (report the number; expect it to be large, which is why this is a buys change and goes to paper only by decision). Live check: meta.long_term.picker_rank on each entry. Rollback: mode one. Class: buys.
- **Also in your text:**
  - Section 9, this week, step 10: C6: gate-first picker; C8: tag manual Sells; E7/E8: SE and n on every page

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:**
>   - **The live picker:** `pick_contract` returns ONE contract; the risk rules then judge it in the engine.
>   - **The shadow:** the gate-first shadow (CLAUDE.md LONG-TERM-GATE-FIRST-SHADOW, wave 3, live since 22 Nov) walks the picker's own rank order (`rank_contracts`) after a refusal. It records, in `long_term_gate_first`, the first contract every rule would allow (up to 40 examined).
>   - **Its rule:** "The live gate-first picker is NOT approved and NOT built" (its entry); it needs a new word after the shadow shows more than fills.
> - **Measured (ledger, read only):**
>   - **Picks allowed** (`long_term_prediction.risk_allowed`): 15 of 302 (19 Nov), 25 of 316 (20 Nov), 4 of 230 (23 Nov), 7 of 260 (24 Nov).
>   - **The rules named in the 24 Nov refusals:** R15 212, R14 195, R6 153, R22 37, R21 32. Money (R15 deployed share and R14 buying power) refuses most.
>   - **The gate-first walk, 23 and 24 Nov (490 cycles):** an allowed alternative was found on **172**, none on **307**, and 11 were skipped (the live pick was allowed). The found ones sat at rank 2 to 11.
>   - They are mostly CHEAPER, FARTHER contracts that fit the money left: on 24 Nov from 14:37 ET, `TSLA261218C00450000` and `C00455000` while the live pick (`C00415000`) was refused by R15 and R14.
> - **Your text against the code:** agrees on the mechanism. **Your type "FIX" does not match what it does.** A gate-first picker buys MORE lots, and buys a different instrument when money is short (far out-of-the-money calls at 450 to 455 against 415). That is a bet. CLAUDE.md records the in-sample replay of 19 to 20 Nov: **21 trades, -$117, against +$694** for the live picker on the same three days ("it buys more and not better").
> - **Already built:** the shadow walk and its table; `rank_contracts`; the end-of-day review reads the table.
> - **Enhancement:**
>   - **No paper change.** Grade the gate-first alternatives the way the live lots are graded (the real ladder, fees, fills: E2, #65), so the shadow can say whether its extra lots win.
>   - Only then, with your word, a paper setting `long_term_picker_mode` (`one` = today, `gate_first`).
>   - If money is the binding limit, the honest lever is the float or the per-contract cap, which are your settings (row 20 of the build plan is yours and held).
> - **Tests (named after the mistake):** existing: `test_the_gate_first_record_changed_an_order`, `test_a_gate_first_alternative_became_a_priced_candidate`. New for grading: `test_a_gate_first_alternative_was_graded_on_the_one_hour_hold`.
> - **Live check:** a graded column in `long_term_gate_first` or in the review's section on it.
> - **Rollback:** the shadow's own row `long_term_gate_first_shadow_enabled` false.
> - **Touches:** record now; paper buys only later and on your word. · **Needs his word:** yes.
> - **Depends on / order:** E2 (#65). Linked: B13 (#36), R15 and R14 (section 4 of the strategies report), row 20 of the build plan (held by you).

---

<a id="item-43"></a>

| **#43 · C7** · R22 lapses after a stop; the flipped sign buys the other side |
|:--|
| Type: FIX · Confidence: C $ · Linked: C2, C3, R-D |

**What you gave (detail)**

- **Gap:** R22 blocks the opposite side only while a lot is held; after a stop the flipped sign can buy the other side next cycle
- **Evidence:** 4.1
- **Confidence:** C $
- **Resolution:** Covered by C2
- **Type:** FIX
- **Spec (your section 14):** C2 / C3 / C7 — no-entry after any exit. Where: engine.py:2796, 9085-9112 (15-min pause after a profit-floor sale). Now: the pause exists for floor sales only; loss cool-off (:2748, 8965-8984) and profit cool-off (:2763, 8986-9018) are per contract. Change: generalize the floor pause into long_term_post_exit_pause_min (default 0 = off; hard rule R-D/C2 sets 15 on paper by decision) applied after any long_term exit reason except long_term_session_end. Keep the per-contract cool-offs. Persist the last exit time in long_term.json so a restart does not clear it (VERIFY the floor pause already persists; report 5.9 says floor peaks are lost, pause not stated). Tests: unit test per reason; replay 24 Nov: lot 105 absent; replay 20 Nov: lots 91 and 93 absent (document the -$195 cost in the test's docstring so nobody "fixes" it later). Live check: refusal reason long_term_post_exit_pause. Rollback: 0. Class: buys. Note: section 11 shows this rule is net negative on the 4-day sample; it is listed as a hard rule only if the operator accepts that trade-off (decision 11 in the top table). Otherwise it is an ARM.
- **Also in your text:**
  - Section 9, this week, step 7: C2/C3/C7: 15-min no-entry after any long_term exit. This is the week's one paper change. Register it as an arm first if you prefer; otherwise ship it Sunday with a written decision rule
  - Other rows or specs that name it: C2, C3.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:** R22 (`src/tbot/risk/rules.py:1132`) refuses the opposite side only while a `long_term` lot is OPEN (#19: 37 refusals on 24 Nov). Once the lot is sold, the next cycle may buy the other side if the direction flipped. After a stop only the sold contract is held back (the loss cool-off).
> - **Measured (ledger, read only; the buys within 15 minutes after a `long_term` STOP that were on the OTHER side, from #38):**
>   - Lot 84 (19 Nov): a put, 125 s after the call stop of lot 83: **+$99.86**.
>   - Lot 103 (24 Nov): a put, 424 s after the call stop of lot 102: **+$149.86**.
>   - Lot 106 (24 Nov): a call, 302 s after the put stop of lot 105: **-$145.13**.
>   - Together **+$104.59** on 3 lots. The flips after a stop won 2 of 3. n = 3: noisy.
> - **Your text against the code:** agrees on the mechanism ("covered by C2"). The record does not show the flip after a stop as a loss maker.
> - **Already built:** R22 while a lot is open; the per-contract loss cool-off.
> - **Enhancement:** none separate. It is covered by #38 (a pause after any exit), which on the record is about zero. If an arm is built, "no other side for N minutes after a stop" is a narrower field than a full pause, and could be tested apart.
> - **Tests (named after the mistake):** `test_the_other_side_was_bought_seconds_after_a_stop_with_the_rule_on` (if built).
> - **Live check, rollback, touches:** as #38.
> - **Needs his word:** yes (a paper setting, if built).
> - **Linked:** C2 (#38), A8 (#19), R-D (#120).

---

<a id="item-44"></a>

| **#44 · C8** · Operator manual Sells sit inside the record |
|:--|
| Type: FIX · Confidence: C |

**What you gave (detail)**

- **Gap:** 5 operator manual Sells (+$334) sit inside the 37-lot record
- **Evidence:** 9.2
- **Confidence:** C
- **Resolution:** Tag and exclude operator_manual from every strategy evaluation
- **Type:** FIX
- **Spec (your section 14):** C8 — exclude manual Sells. Where: evaluation scripts (docs/research/eod/ script, the daily review, the all-trades view; VERIFY paths in scripts/ or src/tbot/review/). Change: every P&L aggregate gets two columns, all and rules_only (exit reason != operator_manual); the ledger and arm comparisons use rules_only. Tests: a fixture with one manual lot. Live check: both columns on the review. Class: record.
- **Also in your text:**
  - Section 9, this week, step 10: C6: gate-first picker; C8: tag manual Sells; E7/E8: SE and n on every page
  - Section 11, lot 85 (19 Nov 10:46, 18 Dec 350P, -$20.13): Operator manual Sell 14 min later Gap: C8. Enhancement: Exclude manual Sells from evaluation. Status: Open.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:** every manual Sell is tagged: its exit order carries `meta.reason` = `operator_manual` (the Sell button and the fast lane, N16). Some readers already keep these lots apart; others do not.
>   - **Apart:**
>     - the learning loop's path table (`src/tbot/learning/calibration.py:821`, `manual`, `manual_net`, LEARN-4);
>     - the daily review's operator-Sell net and break-even (`src/tbot/research/eod_review.py:2490`, GA-C22);
>     - the 15%-against-20% table (`stop_pair.py:238`);
>     - the fair-price null (`fair_price_null.py:408`, it says a hand sale is not the rule's result).
>   - **Pooled** (no `operator_manual` in the code, read): the all-trades page (`web/trades_view.py`), the dashboard's strategy totals (`web/api.py`), the daily rule review's money sample and profit lock (`research/rule_review.py`), and the tuner and promotion counts (`learning/tier_promotion.py`).
> - **Measured (ledger, read only):**
>   - 5 operator Sells, all in the same-day era: 3 on 19 Nov, 2 on 20 Nov. Together **+$334.33**.
>   - Without them the whole record falls from +$782.83 (39 lots) to +$448.50 (34). The same-day era falls from -$285.28 to **-$619.61**, and its win rate from 56% to 50% (#26).
> - **Your text against the code:** agrees: the 37-lot record you cite holds 5 hand sales. One addition: the rule review's PROFIT LOCK (DR-MONEY) counts them, so a strategy could be "in profit" because of your own Sells. That lock reads shadow strategies only today, so `long_term` is not affected yet; the paper proposals of DR-LEARN read `long_term` lots.
> - **Already built:** the tag; four readers listed above.
> - **Enhancement:**
>   - One shared helper, `rules_only(rows)`, that drops `operator_manual` exits. Every P&L aggregate shows both columns, "all" and "rules only": the page totals, the review's money sample, the paper proposals, the tuner's `long_term` sample and the arm comparisons.
>   - Record and display only: no decision changes, except that judgements use "rules only".
> - **Tests (named after the mistake):** `test_a_hand_sale_was_counted_in_the_strategys_own_net`, `test_the_profit_lock_counted_an_operator_sell`, `test_the_page_showed_one_net_for_rules_and_hands`.
> - **Live check:** both columns on the review and on the page, with n.
> - **Rollback:** a code revert (display and judgement sample only).
> - **Touches:** record, display, and the shadow judgements of the review. · **Needs his word:** yes, on your list (it changes the page and the review).
> - **Depends on / order:** none. Linked: E7 (#70), B3 (#26), lot 85 (section 11).

---

<a id="item-45"></a>

| **#45 · C9** · Sandbox fills are instant: no fill model in grades |
|:--|
| Type: FIX · Confidence: H $ |

**What you gave (detail)**

- **Gap:** Sandbox fills: 9 of 9 entries filled instantly at the ask; live markets will not; stop offers 3 ticks under will not always fill
- **Evidence:** 5.6
- **Confidence:** H $
- **Resolution:** Fill model in all grades: entry ask + 1 tick, exit bid - 3 ticks, 50% of at-the-touch limits cancelled
- **Type:** FIX
- **Spec (your section 14):** C9 — fill model. Where: the what-if grader src/tbot/learning/shadow.py:1651-1790 (resolve_due) and long_term_prediction grading (5.8). Change: new module src/tbot/learning/fill_model.py with entry_fill(quote, side) -> (price, filled: bool) and exit_fill(quote, reason) -> price per 13.4; parameters in settings with the 13.4 defaults; a monthly calibration script that fits them to recorded paper fills (order_events with both the quote at submit and the fill). All graders call it. Tests: unit per branch; a calibration test on the 23-24 Nov fills (9 of 9 filled at ask: the model must not assume that; document the gap). Live check: grader rows carry fill_model_version. Class: record.
- **Also in your text:**
  - Section 9, this week, step 5: E2/E3/C9: re-grade every what-if with the real ladder, fees, fill model; re-grade history
  - Other rows or specs that name it: E2, E3, E15, E16.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:**
>   - **A fill model exists for simulated trades:** the internal simulator (`src/tbot/broker/simulator.py`), "conservative rather than flattering". Buys pay the displayed ask and sells receive the displayed bid; it caps at the quoted size; it makes partial fills; it charges fees; a limit that does not reach the market does not fill. The Strategy Lab grades its books with it.
>   - **The what-if grader does NOT use it:** `resolve_due` (`src/tbot/learning/shadow.py:1651`) grades a what-if row at the recorded bid of a later snapshot, before fees (your E2/E3, #65, #66).
> - **Measured (ledger, read only; the 25 `long_term` entries of 19 to 24 Nov):**
>   - **21 filled exactly at the ask the order was priced from, 4 below it, none above.**
>   - The 10 entries with the venue's own timing rested a median of **2.0 s**, at most 3.7 s.
>   - On 23 and 24 Nov, 10 of 11 entry orders filled; one was cancelled for "no terminal status inside the submit budget" (#24).
>   - The stops: all 14 sales filled in their cycle, 12 at or above the decision bid (#30).
>   - So the paper sandbox fills marketable limits at the touch, at once.
> - **Your text against the code:** agrees: the sandbox is generous, and the paper record has no slippage beyond the spread. One point to weigh in your 13.4 spec ("calibrate against the 2 weeks of recorded paper fills and re-fit monthly"): calibrating on these fills teaches the model the SANDBOX, which fills everything at the touch. A real venue will not. Fit it on the sandbox and you get an optimistic model.
> - **Already built:** the simulator's pessimistic model; the touch fields on every real fill (`fill.touch_price`, `touch_residual`, `limit_residual`: how far the fill was from the touch and from the limit).
> - **Enhancement:**
>   - **One shared fill function** for every grader: `src/tbot/learning/fill_model.py`, built on the simulator's rules (cross the spread, fees, no fill inside the quote), plus your 13.4 terms (a 1-tick entry slip and 3 ticks on a stop) as SETTINGS with a stated source.
>   - **Two rows per grade:** "sandbox fill" (as recorded) and "pessimistic fill" (the model). Do not calibrate the pessimistic one on the sandbox; record the sandbox's gap from it instead, per month, as evidence of how generous the venue is.
>   - The graders (E2) and the backtester (#136) call this one function.
> - **Tests (named after the mistake):** `test_a_grader_filled_a_what_if_at_the_mid`, `test_the_fill_model_was_fitted_to_the_sandbox`, `test_two_graders_used_two_fill_models`.
> - **Live check:** each grader row carries `fill_model_version` and both fill columns.
> - **Rollback:** record and grading only; a code revert.
> - **Touches:** record (the grades). · **Needs his word:** yes, on your list (the grader is in the bot; the tuner reads its rows).
> - **Depends on / order:** none; E2 (#65) uses it. Linked: E2 (#65), E3 (#66), Fill model spec (#142).

---

<a id="item-46"></a>

| **#46 · C10** · Capability L3 cannot reduce a one-contract buy |
|:--|
| Type: DECIDE · Confidence: C · Linked: D6 |

**What you gave (detail)**

- **Gap:** Capability L3 halves size, but long_term buys 1 contract so the ladder cannot reduce it; L2 stops it outright
- **Evidence:** 3.7
- **Confidence:** C
- **Resolution:** Accept, or give long_term a 0-size at L3 when D6 is fixed
- **Type:** DECIDE
- **Spec (your section 14):** C10 — capability ladder vs 1 contract. No change until D6.
- **Also in your text:** none.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:**
>   - **The levels:** `Level` in `src/tbot/ops/health.py:110-125`. L4 full size; L3 half size with a 0.75 confidence ceiling; L2 and below, no entries (`may_open` False, `size_multiplier` 0.0).
>   - **The sizing:** `sized_for_level` (`src/tbot/compute/decision.py:841-866`) floors the halved size at ONE contract while the level may open. Its docstring names the tension: "halving one gives zero, and taking that literally would turn a degraded-but-open level into a no-trade state".
>   - So at L3 a one-contract `long_term` buy stays one contract, and at L2 it is refused.
> - **Measured (ledger, read only; `capability_event`):**
>   - **No L4 since 5 Oct** (#52, #99).
>   - **Events since 18 Nov:** L3 is the working level (18 Nov 71 events, 19 Nov 47, 20 Nov 73, 23 Nov 56, 24 Nov 11). L2 came 2, 4 and **10** times on 18, 19 and 23 Nov. L0 events (4 or 5 a day) also appear.
>   - **The 23 Nov L2 events:** each is "critical source down: webull_chain", followed one minute later by "held at L2 until L3 is confirmed (1 of 2)". About 1 to 2 minutes each, at about 09:47, 10:07, 10:32, 11:20 and 14:13 ET. In those minutes no `long_term` entry was possible. The 10:32 one is the 401 spell of your D2 (#48).
> - **Your text against the code:** agrees: L3 cannot reduce one contract, and L2 stops it.
> - **Already built:** `sized_for_level` with its stated floor; L3 caps confidence at 0.75. Every `long_term` buy of this week happened at L3, so the ceiling did not stop it (inferred from the record; its gate was not traced for this item).
> - **Enhancement (your DECIDE):**
>   - **(a) Accept:** today's behaviour. L3 has no effect on `long_term`'s size; L2 blocks entries for minutes at a time.
>   - **(b) `long_term` takes 0 lots at L3:** this would have stopped `long_term` on every session since 5 Oct, because L3 is the normal level. It is only useful after D6 (#52) puts the ladder back at L4 on healthy days.
>   - My suggestion: (a) now. (b) can be decided after D6, once L4 is the normal level again.
> - **Tests (named after the mistake):** existing for `sized_for_level`. New for (b): `test_a_long_term_buy_went_out_at_l3_with_the_zero_size_rule_on`.
> - **Live check:** the review's line "minutes at L2 and L3 per day" (from `capability_event`).
> - **Rollback:** (b) would be a setting.
> - **Touches:** paper buys (only under (b)). · **Needs his word:** yes, your DECIDE row.
> - **Depends on / order:** D6 (#52). Linked: D2 (#48), G6 (#99).

## D. Data and infrastructure

---

<a id="item-47"></a>

| **#47 · D1** · Under 90% hot coverage the whole book is refused |
|:--|
| Type: FIX · Confidence: C |

**What you gave (detail)**

- **Gap:** Under 90% hot coverage the whole book is refused
- **Evidence:** 3.9 item 2; 17 Nov 22 of 390 min
- **Confidence:** C
- **Resolution:** Serve the partial book for held contracts; refuse only new entries
- **Type:** FIX
- **Spec (your section 14):** D1 — partial book for held contracts. Where: src/tbot/data/webull_chain.py:360, 2349-2370 (under 90% hot coverage: whole book refused). Change: on a refused read, still build a HeldOnlyBook from the rows that answered for held contracts (and only those); the exit stage may price from it; the entry stage sees "no book". Flag book_scope = held_only (the book_scope column exists since schema v23, VERIFY values). Tests: unit with 80% coverage and 2 held rows answered. Live check: cycles with book_scope = held_only > 0 on bad days; blind minutes = 0. Rollback: flag off. Class: sells.
- **Also in your text:**
  - Section 9, this week, step 8: D1-D7, D9-D11, D14, G8: data fixes, breaker per endpoint, clock check
  - Section 11, lot 81, 82 (16 Nov 13:57, 14:58 -> 18 Nov 09:31, 4 Dec 360P, 350P, -$290.13, -$250.13): Held overnight; 17 Nov feed dead so stops could not act; sold at -29% / -33% instead of -20% Gap: B7, D1, B7 (must-fill). Enhancement: Same-day sale (fixed); held read keeps trying (fixed); must-fill stop (open). Status: 2 of 3 fixed.
  - Section 15.3, Held lot cannot be priced: hold; try every 5 s; no new entries; sell on the first fresh bid if the stop or target is crossed; must-fill at 15:50 regardless (spec: D1, D2, B8, B10).
  - Section 15.3, Chain book refused: exits from the held-only book; no entries (spec: D1, R-F).

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:**
>   - **The floor:** `src/tbot/data/webull_chain.py` refuses the whole cycle's book when hot coverage is under 90% (log: "hot coverage N% ... below the 90% floor ...; refusing the cycle rather than shipping a partial book"). The cycle then has no chain snapshot: no entries, and the exits price off the previous book.
>   - **The held read since 18 Nov:** for a held `long_term` lot whose chain quote is missing or older than 30 s, the engine sends ONE batched read of the held contracts before the exit stage (HELD-WATCH-ACT, `held_read_mode` act), and since 22 Nov it keeps trying through pauses (HELD-READ-EVERY-5S).
>   - So a held lot's stop and target are priced off its own read on a refused cycle.
> - **Measured (the bot log, read only; refusals between 09:30 and 16:00 ET):**
>
>   | Day | In-session coverage refusals (minutes) |
>   |:--|--:|
>   | 18 Nov | 24 |
>   | 19 Nov | 47 |
>   | 20 Nov | 22 |
>   | 23 Nov | **96** |
>   | 24 Nov | 1 |
>
>   - The recorder shows 262 accepted session books on 23 Nov and 387 on 24 Nov (`chain_summary`, `session_phase` session; the column exists since 22 Nov).
>   - "HELD ON A STALE BOOK" appears 18 times in the log on 23 and 24 Nov.
> - **Your text against the code:** **partly out of date.** "Serve the partial book for held contracts" is what the held read does since 18 Nov, through a separate request: the exit stage is not blind on a refused cycle when the held read answers. Your evidence (17 Nov, 22 of 390 minutes) is from before it. What is left:
>   1. A refused cycle buys nothing (the 96 minutes of 23 Nov).
>   2. When the held read itself fails, the exit falls back to the stale book (the 18 log lines).
> - **Already built:** the held read (act), keep-trying, the 5 s watch, and the "HELD ON A STALE BOOK" finding.
> - **Enhancement:**
>   - **For exits:** nothing new is needed beyond D2 (#48: the held read's own pauses).
>   - **For entries:** your spec's `HeldOnlyBook` does not help entries ("the entry stage sees no book"). A partial book for entries would break the coverage rule on purpose (CLAUDE.md section 2: a source that answers is not a source that is usable; the 90% floor exists because partial books mislead every reader, the GEX and the IV surface among them).
>   - **What is cheaper:** the entry read (#51, D5) already re-prices the ONE contract an entry needs with a fresh read. So entries can run off the last ACCEPTED book's pick list plus a fresh entry read, inside a short age limit. That is a buys change and needs its own brief.
> - **Tests (named after the mistake):** `test_a_refused_cycle_priced_a_held_lot_off_a_stale_book_while_the_held_read_answered`, `test_a_partial_book_reached_the_gex_reader`.
> - **Live check:** the review's daily count of refused minutes and "HELD ON A STALE BOOK" lines (the INV-01 check, #154).
> - **Rollback:** a code revert.
> - **Touches:** data (and buys, for the entry idea). · **Needs his word:** yes (bot-loaded; the entry idea is a buys change).
> - **Depends on / order:** D2 (#48), D5 (#51). Linked: R-F (#122), 15.3 "Chain book refused" (#169), INV-01 (#154).

---

<a id="item-48"></a>

| **#48 · D2** · One 401 or 429 opens the shared breaker for 900 s |
|:--|
| Type: FIX · Confidence: C $ · Linked: D7 |

**What you gave (detail)**

- **Gap:** One 401 or 429 opens the shared breaker for 900 s; 34 blind minutes at Monday's high
- **Evidence:** 23 Nov 10:32
- **Confidence:** C $
- **Resolution:** 401: retry once after 5 s, then 60 s. 429: honour Retry-After, else 60 s. Never 900 s for the held read
- **Type:** FIX
- **Spec (your section 14):** D2 — 401/429 breaker. Where: src/tbot/data/webull_quotes.py:417-482 (3 failures open; 429/5xx/401/unknown = 900 s). Change: per-endpoint breakers (vendor limits are per endpoint, section 10) keyed by path; 429: wait 60 s (no documented Retry-After; if a header appears, honour it), then 120 s; 401/403: one retry after 5 s, then 60 s, and a token re-check call (VERIFY the OpenAPI token-check endpoint exists in the client; the vendor docs list POST /openapi/auth/token/check); 5xx: 30 s ladder as timeouts. 900 s never for the held read (D7). Settings: breaker_429_s, breaker_401_s, breaker_5xx_s. Tests: unit per status; a test that a 429 on the options snapshot does not open the stock bars breaker. Live check: breaker-open seconds per endpoint per day on the review. Rollback: settings back to 900. Class: data.
- **Also in your text:**
  - Section 15.1, INV-07: Chain read time < wall; 429 count = 0; breaker-open seconds per endpoint < 300 per day (checked after close; action: WARN; D2/D3/D10 calibration).
  - Section 15.3, Held lot cannot be priced: hold; try every 5 s; no new entries; sell on the first fresh bid if the stop or target is crossed; must-fill at 15:50 regardless (spec: D1, D2, B8, B10).
  - Section 15.3, Rate limit hit: per-endpoint back-off; other endpoints unaffected (spec: D2, D10).

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:** `src/tbot/data/webull_quotes.py`.
>   - **The SHARED breaker (scan, listing, stock print, entry read):** 3 failures in a row open it on a ladder (30 s, 60 s, ...). A 429, a 5xx, a 401 or an unknown failure opens it for **900 s**.
>   - **The HELD read, since 22 Nov** (HELD-READ-EVERY-5S, key `held_read_keep_trying` on): a timeout, a connection error or a 5xx holds nothing. A 429 waits 60 s (then 120, 300, 900 s if 429s repeat with no answer between). A 401 or 403 waits 60 s and draws the page red.
>   - **So "never 900 s for the held read" is already built.** The 900 s remains for the scan and the entry read.
> - **Measured (the bot log, read only):**
>   - **401 answers ever:** 2 lines on each of 1 Oct, 13 Oct and **23 Nov**.
>   - **429 answers ever:** 1 Oct and 13 Oct only, both scan bursts. **None since 13 Oct.**
>   - **23 Nov, minute by minute:**
>     - Up to 10:32:16 the held read priced both lots ("2 usable"), between short 30 s timeout pauses of the shared reader.
>     - **10:32:59:** a 401 on the held read. The shared reader opened for **900 s**; the held read waited 60 s.
>     - **10:34:43:** a second 401. The shared reader reset to 796 s.
>     - **10:38:14:** the held read priced both lots again ("2 usable"), and every few minutes after.
>     - So **the held lots were blind about 5 minutes** (10:33 to 10:38), and **the chain scan (all entries) about 15 minutes** (to about 10:48).
>     - Your "34 blind minutes" does not match the log for the held lots. It may count the L2 minutes of that morning as well (#46). Not checked further.
> - **Your text against the code:** **partly out of date** (the held read side is built). What is left is the SHARED side: one 401 stops the scan and every entry for 15 minutes, although on 23 Nov the venue answered again within about 5 minutes. The text of the 401 ("the credentials: no price check can work until the API key is fixed") was wrong that day (the key answered at 10:38); wave 5 F11 changed that text (now: "the bot does not know the cause").
> - **Already built:** the held read's own ladder (429) and 60 s hold (401); per-request outcome counting in send order (R4); the F11 text.
> - **Enhancement (the shared side only):**
>   - A 401 or 403 on the shared reader opens it on the held read's ladder (60 s, then 120, 300, 900 s while they repeat with no answer between), not 900 s at once.
>   - A 429 keeps 900 s on the shared reader (the vendor warns that repeated 429s can lead to a temporary IP block, your G8), with the held read's 60 s ladder unchanged.
>   - Your "per-endpoint breakers" are D10 / G8 (#56, #101).
> - **Tests (named after the mistake):** `test_one_401_closed_the_chain_scan_for_15_minutes`, `test_a_repeated_401_did_not_climb_the_ladder`, `test_a_429_shortened_the_shared_pause`.
> - **Live check:** INV-07's daily "breaker-open seconds per endpoint" on the review (#160).
> - **Rollback:** a module constant back to 900 s.
> - **Touches:** data. More requests in a refused-access spell: one every 60 s at first. · **Needs his word:** yes (bot-loaded; it changes the shared breaker R4 set).
> - **Depends on / order:** G8 (#101). Linked: D10 (#56), INV-07 (#160), 15.3 "Rate limit hit" (#174).

---

<a id="item-49"></a>

| **#49 · D3** · No total wall on a chain read |
|:--|
| Type: FIX · Confidence: C |

**What you gave (detail)**

- **Gap:** No total wall on a chain read (103.9 s seen; F-N4 cut)
- **Evidence:** 3.9 item 1
- **Confidence:** C
- **Resolution:** Rebuild F-N4 step 2: hard 12 s wall on the dispatcher
- **Type:** FIX
- **Spec (your section 14):** D3 — read wall. Where: webull_chain.py:1716, 1742 (dispatcher waits with no limit; F-N4 step 1 timing record is live). Change: F-N4 step 2 as designed: asyncio.wait_for (or the thread equivalent, VERIFY the concurrency model) around the whole read with chain_read_wall_s = 12; on expiry, keep the rows that answered, mark the book partial, log one line. Tests: unit with a slow fake endpoint. Live check: max chain read time per day <= 12.5 s. Rollback: wall = 0 (off). Class: data.
- **Also in your text:**
  - Section 15.1, INV-07: Chain read time < wall; 429 count = 0; breaker-open seconds per endpoint < 300 per day (checked after close; action: WARN; D2/D3/D10 calibration).

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:** `WebullChainBuilder._ask_parallel` (`src/tbot/data/webull_chain.py`).
>   - **The budget:** new requests stop after 10 s, but the dispatcher waits for the requests already in flight with no total time limit.
>   - **No wall:** the N4 wall was built, verified and CUT on 20 Nov (CLAUDE.md, "Webull chain, 20 Nov 2026": F-N4).
>   - **The record:** since 22 Nov, step 1 records the timing of every read (`CHAIN_TIMING_RECORD`, the line `webull_chain: snapshot timing: read Xs ...`), and a WARNING when the dispatcher's wait returns late because the process did not run.
> - **Measured (the timing lines, read only):**
>
>   | Day | Reads 09:30-16:00 | Median | Longest | Over 12 s |
>   |:--|--:|--:|--:|--:|
>   | 23 Nov | 358 | 10.3 s | 14.6 s | 65 |
>   | 24 Nov | 388 | 1.6 s | 10.4 s | 0 |
>
>   - **Outside the session on 24 Nov**, seven reads took 17 to 50 s, all between 03:54 and 04:20 ET. The same minutes hold WARNINGs "the dispatcher's wait returned 2.0 to 11.6 s late (... the process did not run for about that long)" and `cycle_late` lines up to 350 s. That was the night build's test load starving the process, not the vendor.
>   - The worst case on record is still 103.9 s (18 Nov 15:03 ET).
> - **Your text against the code:** agrees that nothing bounds a read. One caution on "a hard 12 s wall": on 23 Nov (a slow vendor day) 65 in-session reads took over 12 s and none over 15 s. A 12 s wall would have cut those 65 reads short, so more books would be partial, and more cycles would be refused by the 90% floor (#47). The wall is protection against a HANG, so it should sit above the slow-but-normal reads.
> - **Already built:** step 1 (the timing record); the late-wake WARNING; the `cycle_late:` line; the held read's own bounds.
> - **Enhancement (F-N4 step 2, with the record's numbers):**
>   - A wall at **20 s** from the start of the read: above every in-session read of 23 and 24 Nov, far under the 103.9 s hang.
>   - On expiry: keep the rows that answered, mark the book partial (it then meets the 90% floor like any other), abandon the in-flight requests, and log one line.
>   - The setting is a module constant `CHAIN_READ_WALL_S` (0 = off, the rollback).
>   - Take over the N4 branch's verified pieces (`ll/n-chain`, head `a2a08ba2`) only after a new review, because its first verifier found the breaker could open earlier than R4's send-order rule.
> - **Tests (named after the mistake):** `test_a_hung_request_held_the_chain_read_past_the_wall`, `test_the_wall_changed_r4s_send_order_counting`, `test_an_abandoned_request_was_counted_twice`.
> - **Live check:** INV-07 (#160): the longest read per day on the review stays under 20.5 s.
> - **Rollback:** `CHAIN_READ_WALL_S = 0`, then a restart.
> - **Touches:** data. · **Needs his word:** yes (bot-loaded; it changes R4's dispatcher).
> - **Depends on / order:** none. Linked: INV-07 (#160), D1 (#47).

---

<a id="item-50"></a>

| **#50 · D4** · Warm rows older than R9's 300 s |
|:--|
| Type: FIX · Confidence: C |

**What you gave (detail)**

- **Gap:** Warm rows exceed R9's 300 s (p90 318-487 s)
- **Evidence:** 3.9 item 3
- **Confidence:** C
- **Resolution:** Keep warm rows at most 300 s; drop the 900 s carry for long_term's window
- **Type:** FIX
- **Spec (your section 14):** D4 — warm rows over 300 s. Where: webull_chain.py:376-405 (warm rows kept 900 s, carried). Change: warm_carry_max_s = 300 for rows inside long_term's priority window, 900 elsewhere; R9 unchanged. Tests: unit. Live check: p90 age of priority rows <= 300 s. Rollback: 900. Class: data.
- **Also in your text:** none.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:** `src/tbot/data/webull_chain.py`.
>   - **The warm tier:** contracts more than 21 days out are read in a rotation, 6 warm batches a read. 4 of them go to `long_term`'s own window, stalest first (`WARM_PRIORITY_BATCHES` 4; N5).
>   - **The warm cache:** an earlier answer is carried up to `WARM_MAX_AGE_S` 900 s. Each carried row is marked `carried` with its `fetched_at` (N22 a).
>   - **R9:** it refuses a contract whose quote is older than 300 s.
> - **Measured (the `warm priority:` log lines of 09:30-16:00, read only; the 90th-percentile vendor-stamp age of `long_term`'s window rows, per read):**
>
>   | Day | Reads | Median p90 age | Reads with p90 over 300 s | R9 in the refused `long_term` picks |
>   |:--|--:|--:|--:|:--|
>   | 19 Nov | 340 | 423 s | 74% | 76 of 287 |
>   | 20 Nov | 367 | 248 s | 42% | 21 of 291 |
>   | 23 Nov | 260 | 318 s | 57% | 46 of 226 |
>   | 24 Nov | 387 | **64 s** | **0%** | **0 of 253** |
>
>   - The ages before 24 Nov include a host clock that ran about 8 s fast (fixed 24 Nov, CLAUDE.md HOST-CLOCK).
>   - 24 Nov was a fast vendor day: the in-session median chain read was 1.6 s against 10.3 s on 23 Nov (#49).
> - **Your text against the code:** agrees for 19, 20 and 23 Nov (your 318 to 487 s). On 24 Nov the problem did not occur. **The age depends on how fast Webull answers, day by day,** not only on the 900 s carry.
> - **Already built:** the 4/2 split (N5); P3 (contracts above the cost cap leave the priority class); the `carried` flag; the entry read (`read_resend`, row 16), which re-prices the chosen contract fresh before the buy. But it runs AFTER R9, so it cannot rescue a stale pick (D5, #51).
> - **Enhancement (your spec, with one change):**
>   - Your `warm_carry_max_s` 300 for the priority window drops a carried row older than 300 s from the book. The picker then chooses another contract instead of picking a row that R9 refuses (the picker returns ONE pick: a stale pick loses the whole cycle).
>   - **Change:** drop such rows from the `long_term` PICK only, not from the recorded book, the GEX or the surface (those readers read IV and open interest, not the quote age; the 18 Nov entry). That keeps every other reader unchanged.
>   - D5 (#51) is the other half: rescue the pick with a fresh read when R9 is the only refusal.
> - **Tests (named after the mistake):** `test_the_picker_chose_a_carried_row_r9_would_refuse`, `test_the_carry_limit_dropped_a_row_from_the_gex_reader`.
> - **Live check:** R9 in the refused `long_term` picks per day (the column above) on the review.
> - **Rollback:** the constant back to 900.
> - **Touches:** paper buys (which contract is picked). · **Needs his word:** yes (bot-loaded; it changes the pick).
> - **Depends on / order:** with D5 (#51). Linked: B13 (#36), C6 (#42).

---

<a id="item-51"></a>

| **#51 · D5** · The entry read runs after the rules (cannot rescue R9) |
|:--|
| Type: FIX · Confidence: C |

**What you gave (detail)**

- **Gap:** Entry read cannot rescue a stale row: it runs after the rules
- **Evidence:** 3.9 item 4
- **Confidence:** C
- **Resolution:** Run the entry read before R9
- **Type:** FIX
- **Spec (your section 14):** D5 — entry read before R9. Where: engine.py:9641 (entry read runs after the rules allowed the chain row) and 9566-9806. Change: when the only failing rule is R9 (age), run the entry read, and if it is usable re-run the rules on the fresh quote (the re-run path already exists). Guard: at most one such rescue per cycle; 8 s tick budget respected. Tests: unit with a 400 s row and a fresh read. Live check: entry_read.reason = r9_rescue count. Rollback: flag. Class: buys.
- **Also in your text:**
  - Other rows or specs that name it: D11.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:**
>   - **The order of steps:** the entry read (`Engine._entry_read`, row 16, LONG-TERM-ENTRY-READ, mode `read_resend`) runs only for a `long_term` candidate that EVERY rule allowed on the chain row. A pick refused by R9 (quote older than 300 s) gets no read.
>   - **After the read:** when the read is usable, every rule runs again on a fresh account state (`src/tbot/engine.py`, the entry-read branch; your reference "9566-9806" is that branch).
> - **Measured (ledger, read only; `long_term_prediction`, refused picks whose refusal was R9 ALONE):**
>
>   | Day | Refused by R9 alone | R9 among other rules |
>   |:--|--:|--:|
>   | 19 Nov | 10 | 66 |
>   | 20 Nov | 6 | 15 |
>   | 23 Nov | 0 | 46 |
>   | 24 Nov | 0 | 0 |
>
>   - The other refusals that came with R9 were mostly money (R15, R14, R21) and R6. A fresh read cannot fix those.
> - **Your text against the code:** agrees on the order. The size is small: a rescue would have reached 16 cycles in 4 days (10 on 19 Nov, 6 on 20 Nov), and none on 23 or 24 Nov. On some of those cycles the next minutes may have bought anyway.
> - **Already built:** the entry read and its re-run of all rules; the one-request-per-candidate cost; its own entry-path breaker (S2 of row 16).
> - **Enhancement (your spec):**
>   - When R9 is the ONLY failing rule, send the entry read, and if it is usable, run the rules again on the fresh quote, as the existing branch does. At most one such rescue a cycle, inside the cycle's 8 s room. Same request window, same breaker, no new request site.
>   - It is about 16 cycles in 4 days. Do it together with D4 (#50), which removes most stale picks before they are made.
> - **Tests (named after the mistake):** `test_a_pick_refused_by_r9_alone_was_never_read_fresh`, `test_the_rescue_bought_off_the_stale_row`, `test_the_rescue_ran_for_a_pick_that_r15_also_refused`.
> - **Live check:** a count of `entry_read.reason = r9_rescue` on the entry orders.
> - **Rollback:** a setting `long_term_entry_read_r9_rescue` (default false = today), or the mode row `long_term_entry_read_mode` set lower.
> - **Touches:** paper buys. · **Needs his word:** yes (it adds buys today refused).
> - **Depends on / order:** with D4 (#50). Linked: C6 (#42).

---

<a id="item-52"></a>

| **#52 · D6** · Capability stuck at L3 since 5 Oct |
|:--|
| Type: FIX · Confidence: C |

**What you gave (detail)**

- **Gap:** Capability stuck at L3 since 5 Oct because of news/NHTSA feeds that choose nothing on paper
- **Evidence:** 3.7
- **Confidence:** C
- **Resolution:** Drop non-deciding feeds from the ladder on paper
- **Type:** FIX
- **Spec (your section 14):** D6 — capability L3 from non-deciding feeds. Where: src/tbot/ops/health.py:800, 866-940. Change: setting capability_feeds_ignored_on_paper listing globe_newswire, nhtsa_model_3, nhtsa_model_y (and any feed with news_cluster_enabled False); those feeds still log health but do not lower the level. webull_chain stays critical. Tests: unit: with those feeds dead and the chain healthy, level = L4. Live check: boot line; capability_event shows L4 for the first time since 5 Oct. Rollback: empty list. Class: data.
- **Also in your text:**
  - Other rows or specs that name it: C10.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:** the capability ladder (`src/tbot/ops/health.py`; your reference 800 and 866-940 is the level computation). Any source in the health registry that is not healthy counts as "impaired" and lowers the level to L3. A critical source down (`webull_chain`) lowers it to L2.
> - **Measured (ledger, read only; `capability_event`):**
>   - **The last L4 was 5 Oct 2026 at 13:07 ET.**
>   - **24 Nov, every in-session event was L3**, and the reason named the same sources all day: `globe_newswire` in every one, plus `nhtsa_model_3` and `nhtsa_model_y` from 09:34, and at times `nhtsa_cybertruck`, `pr_newswire` and, for one minute, `webull_chain`.
>   - **None of those news and recall feeds decides anything on paper:** `news_cluster_enabled` is false on paper (an acknowledged row, SENSITIVITY-1102-NEWS: "Can you remove that news and just work on just the graphs?").
> - **What L3 changes today (read):**
>   - The size multiplier halves the quantity, but `sized_for_level` floors it at one contract (#46), so every one-lot buy is unchanged.
>   - The confidence ceiling is 0.75, above every acting bar in use (0.33). So L3 costs nothing in practice.
>   - What it does cost is the SIGNAL: the page shows "degraded" every day, so a real degradation cannot be told from normal.
> - **Your text against the code:** agrees on the cause. "Choose nothing on paper" is right for the news feeds. One fact to add: `globe_newswire` is the dead feed the 17 Nov plan already listed (T5.3, "the dead globe_newswire source"); it was never removed.
> - **Already built:** the ladder, its two-step confirm (L2 held until L3 is confirmed), the `capability_event` log, the page's level chip.
> - **Enhancement (your spec, with one change):**
>   - A setting `capability_feeds_ignored_on_paper` listing the feeds that decide nothing on paper (`globe_newswire`, the `nhtsa_*` feeds, and any feed whose only reader is the news cluster while `news_cluster_enabled` is false).
>   - They keep their health rows and lines but do not lower the level. `webull_chain` stays critical.
>   - **Change:** build the list from the code's own wiring (which sources feed a reader that is on) rather than by hand, so a feed that becomes used again is counted again by itself.
>   - Remove `globe_newswire` from the registry if it is dead for good (a separate, smaller change).
> - **Tests (named after the mistake):** `test_a_dead_news_feed_held_the_ladder_at_l3_with_news_off`, `test_the_chain_stopped_being_critical`, `test_a_feed_used_again_was_still_ignored`.
> - **Live check:** `capability_event` shows L4 on a healthy session for the first time since 5 Oct.
> - **Rollback:** the setting to an empty list.
> - **Touches:** data and display. The confidence ceiling rises to 1.0 at L4 (no acting bar is near it today). · **Needs his word:** yes (bot-loaded).
> - **Depends on / order:** none. Linked: C10 (#46), G6 (#99).

---

<a id="item-53"></a>

| **#53 · D7** · Only one spot source (Pyth 403) |
|:--|
| Type: FIX · Confidence: C |

**What you gave (detail)**

- **Gap:** One spot source (Pyth 403)
- **Evidence:** 3.6
- **Confidence:** C
- **Resolution:** Add the Webull stock quote as a second spot source
- **Type:** FIX
- **Spec (your section 14):** D7 — second spot source. Where: app.py spot step (3.6; stockanalysis, Pyth 403). Change: add the Webull stock snapshot (/market-data/stocks/snapshots/list, non-display 300/60 s, display 60/60 s: VERIFY which entitlement the key has) as a spot source; corroboration = two sources within 0.2%. Tests: unit. Live check: spot line says "corroborated". Class: data.
- **Also in your text:**
  - Other rows or specs that name it: D2, D9.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:**
>   - **The rotation:** `src/tbot/data/spot.py` asks spot sources in turn and takes the median of their last readings. `freshmark` refuses to correct a mark when two sources disagree by more than $0.75.
>   - **The sources:** `stockanalysis.com`, and Pyth as a standby (`TBOT_STANDBY_PYTH`, `src/tbot/app.py:11088`). The Pyth source fails: its breaker opened **135 times on 24 Nov** ("pyth breaker open for 300s after N failures").
>   - **N14 (20 Nov):** it changed only Pyth's warning text. Turning it off is the `.env` line `TBOT_STANDBY_PYTH=0`, which is yours to write (plan decision Q1). I do not read or write `.env`.
> - **Measured (the bot log, read only, 23 and 24 Nov):** **all 1,618 spot lines say "(uncorroborated, one source)"** (stockanalysis), and no line says corroborated. The bot has had ONE spot source on both days.
> - **Your text against the code:** agrees. One fact makes the fix cheap: the bot already reads the Webull TSLA stock snapshot on every chain build (`WebullQuotes.stock_snapshot` → `StockPrint` with `price`, `bid`, `ask`, `quote_time`, `open`; `webull_quotes.py:3075-3090`; on the non-display entitlement, as the chain). So a second source needs NO new request: it reads the print the cycle already has.
> - **Already built:** the rotation and the median; the stock print; its vendor-open check (#14); the `(uncorroborated, one source)` label.
> - **Enhancement:**
>   - A spot source `webull_stock_print` in `spot.py` that returns the cycle's own `StockPrint` (price, or the bid/ask mid) when its `quote_time` is no more than a few seconds old, and "no reading" otherwise. Never a request of its own.
>   - Corroboration = two sources within $0.75, the rule `freshmark` already uses (your spec says 0.2%, about $0.76 at $380: the same).
>   - Ask you to set `TBOT_STANDBY_PYTH=0` in `.env` (your action), so the failing source stops costing a breaker every few minutes.
> - **Tests (named after the mistake):** `test_the_stock_print_source_sent_a_request`, `test_a_stale_stock_print_corroborated_the_spot`, `test_the_spot_was_called_corroborated_with_one_source`.
> - **Live check:** the spot line says "corroborated" on most session cycles.
> - **Rollback:** remove the source from the rotation list (a constant).
> - **Touches:** data (marks, and R9's spot half, D9 #55). · **Needs his word:** yes (bot-loaded); the `.env` line is your own edit.
> - **Depends on / order:** none; D9 (#55) uses it. Linked: D9 (#55).

---

<a id="item-54"></a>

| **#54 · D8** · Open interest is T-1 |
|:--|
| Type: - · Confidence: C |

**What you gave (detail)**

- **Gap:** Open interest is T-1
- **Evidence:** 3.9 item 10
- **Confidence:** C
- **Resolution:** Accept; note it in R3's threshold
- **Type:** -
- **Spec (your section 14):** D8 no change.
- **Also in your text:** none.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:** open interest comes from the venue's book once a day, set by the clearing house overnight (T-1). R3 and the `long_term` picker require it to be KNOWN and at least `min_open_interest` 200 (`config.py:455`; `passes_long_term_liquidity`). An unknown value is refused, never read as zero. The recorded book carries `open_interest_known`.
> - **Your text against the code:** agrees ("accept; note it in R3's threshold"). It is a fact of the market, not a defect: no vendor has today's open interest during the session.
> - **Already built:** the known flag, the refusal of an unknown value, and the GEX and IV-surface readers already use the T-1 open interest knowingly (the 18 Nov chain entry).
> - **Enhancement:** text only. Add one sentence to R3's docstring and to the `min_open_interest` comment: "open interest is the previous session's close (T-1); a contract listed today or heavily traded today is judged on yesterday's number". No behaviour change.
> - **Tests (named after the mistake):** none (text).
> - **Live check:** none.
> - **Rollback:** none.
> - **Touches:** docs (a code comment). · **Needs his word:** yes, on your list like every change (it changes nothing the bot does).
> - **Depends on / order:** none. Linked: B1 (#24, R3's spread side).

---

<a id="item-55"></a>

| **#55 · D9** · R9 spot-lag half can never fire |
|:--|
| Type: FIX · Confidence: C · Linked: D7 |

**What you gave (detail)**

- **Gap:** R9 spot-lag half can never fire
- **Evidence:** 3.9 item 11
- **Confidence:** C
- **Resolution:** Remove or re-point at the stock print
- **Type:** FIX
- **Spec (your section 14):** D9 — R9 spot-lag. Where: rules.py:700-745. Change: compute spot lag from the stock print's own stamp (D7) instead of the book's; keep 120 s. Tests: unit. Class: data.
- **Also in your text:**
  - Section 9, this week, step 8: D1-D7, D9-D11, D14, G8: data fixes, breaker per endpoint, clock check

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:** `r9_quote_freshness` (`src/tbot/risk/rules.py:687`, the check at about lines 768-775). Two halves:
>   - **The relative half:** `lag = underlying_age_s - quote_age_s`. It fails when the spot is MORE than `max_underlying_staleness_s` OLDER than the book it prices.
>   - **The absolute half:** the quote's own age against `max_chain_staleness_s` (300 s).
>   - The spot age is set by `underlying_age_s(snapshot, state, at)` at each intent site (`src/tbot/app.py:8379, 8915, 9213, 10950`).
> - **Measured (ledger, read only):** **the relative half has NEVER refused anything.** `rejection` holds no R9 row with its text ("the spot is N s older than the book it prices") on any day. CLAUDE.md row 16 (LONG-TERM-ENTRY-READ) also notes that it "did not bind" on 18 to 20 Nov.
> - **Your text against the code:** agrees. **The reason (inferred from the call sites, not traced in full):** the spot and the book come from the same Webull chain build, with the spot read at or after the book's rows. So the spot is never older than the book by a margin. The half exists for the mixed-source case (a Nasdaq or Cboe book priced against an older bar), which the bot no longer runs (your decision of 27 Sep 2026 removed the Cboe delayed feed; the book is Webull only).
> - **Already built:** both halves; the NaN and infinity hardening; the one-signed rule stated in its docstring.
> - **Enhancement (choose one):**
>   - **(a) Leave it** as a guard for a future second book source. It costs nothing and refuses nothing today.
>   - **(b) Re-point it** at the spot that matters: when D7 (#53) adds the Webull stock print, compare the PRICING spot's own stamp with the decision clock (an absolute spot age), not the spot against the book.
>   - My suggestion: (a), plus one sentence in its docstring that it cannot fire on the Webull-only book. Re-pointing is a new rule and needs a reason first (no stale-spot loss is on record).
> - **Tests (named after the mistake):** none for (a). For (b): `test_a_spot_older_than_its_limit_priced_an_entry`.
> - **Live check:** none for (a).
> - **Rollback:** none for (a).
> - **Touches:** docs for (a); paper buys for (b). · **Needs his word:** yes, on your list (both are changes; (b) is a buys rule).
> - **Depends on / order:** D7 (#53) for (b). Linked: D7 (#53).

---

<a id="item-56"></a>

| **#56 · D10** · Vendor rate limit unknown; 240/min cap is a guess |
|:--|
| Type: FIX · Confidence: C |

**What you gave (detail)**

- **Gap:** Vendor rate limit unknown; cap 240/min is a guess
- **Evidence:** 3.9 item 8
- **Confidence:** C
- **Resolution:** Measure 429 rate per request rate; set cap from data
- **Type:** FIX
- **Spec (your section 14):** D10 — rate caps from the vendor table. Where: webull_chain.py:416, 547 (240 per 60 s shared). Change: per-endpoint caps from a table in config.py: options snapshot 300, options contracts list 60, stock bars non-display 300 (display 60), stock snapshot as above, all with a 0.8 safety factor; sandbox (api.sandbox.webull.com) trading endpoints 30/60 s where the table says so. Tests: unit on the limiter. Live check: 429 count per day = 0. Rollback: single 240 cap. Class: data.
- **Also in your text:**
  - Section 15.1, INV-07: Chain read time < wall; 429 count = 0; breaker-open seconds per endpoint < 300 per day (checked after close; action: WARN; D2/D3/D10 calibration).
  - Section 15.3, Rate limit hit: per-endpoint back-off; other endpoints unaffected (spec: D2, D10).
  - Other rows or specs that name it: G8.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:** `SNAPSHOT_REQUESTS_PER_60S = 240` and `LISTING_REQUESTS_PER_60S = 240` (`src/tbot/data/webull_chain.py:416` and `:547`), `CHAIN_CONCURRENCY = 6` (line 245), `CHAIN_RETRIES = 2` (line 299). These are module constants: no setting, no `TBOT_*` variable, no prod pin.
>   - **Your words of 17 Nov 2026, 15:41 ET (copied in CLAUDE.md):** "I'll get you the premium with that. Maybe you can hit multiple times and get most of the things right."
>   - **The evidence:** CLAUDE.md records Webull's documented 300 per 60 s per endpoint for the Non-Display tier (raised 17 Oct 2026), and your own Webull page showed 1,500 a minute (17 Nov 17:04 ET). The cap stays 240 "until a measured day with no 429 and the operator's word".
>   - **One rolling window** (and one ledger in `~/.trading-bot/webull-rate`) counts the scan, the held read, the watch and the entry read together.
> - **Measured (the 5 s watch's own record of the option window, read only):**
>
>   | Day | Watch ticks | Requests in the window: median | Highest |
>   |:--|--:|--:|--:|
>   | 20 Nov | 1,447 | 32 | 39 of 240 |
>   | 23 Nov | 1,860 | 30 | 37 of 240 |
>   | 24 Nov | 2,344 | 32 | 34 of 240 |
>
>   - **429 answers ever (log):** 1 Oct and 13 Oct only (scan bursts). None since, through 24 Nov. The 401s of 23 Nov are #48.
> - **Your text against the code:** "Vendor rate limit unknown; cap 240/min is a guess": partly out of date. The vendor's published limit is known (300 per 60 s per endpoint, your section 10). The cap is a deliberate 80% of it. **The bot uses about 13% to 16% of its own cap** (at most 39 of 240), so the cap does not bind and never has since R4.
> - **Already built:** the window and its ledger; the 429 stop of the dispatcher (item 13 of 18 Nov); the held read's own 429 ladder; R4's send-order breaker.
> - **Enhancement:**
>   - **Nothing needs the cap raised:** the bot uses under 40 a minute.
>   - Your "measure 429 rate per request rate" has its answer on record: 0 at 30 to 39 a minute for six weeks.
>   - What matters is that the limits are **per endpoint** (option snapshot 300, contract list 60, display bars 60 if used): that is G8 (#101). Keep one window per endpoint and the 0.8 factor.
>   - Add the window's daily high and the 429 count to the review (INV-07, #160) so a change in load is seen.
> - **Tests (named after the mistake):** `test_the_contract_list_shared_the_snapshot_window` (with G8).
> - **Live check:** the review's daily line "option window high N of 240; 429: 0".
> - **Rollback:** none (record) / G8's own.
> - **Touches:** data (record). · **Needs his word:** yes, on your list (the review line); any cap change is yours (CLAUDE.md section 2).
> - **Depends on / order:** G8 (#101). Linked: D2 (#48), INV-07 (#160).

---

<a id="item-57"></a>

| **#57 · D11** · Nothing watches the host clock |
|:--|
| Type: FIX · Confidence: H · Linked: D5, R-H |

**What you gave (detail)**

- **Gap:** Host clock drifted 7.9 s (fixed by hand 24 Nov); nothing watches for recurrence
- **Evidence:** 13 D5
- **Confidence:** H
- **Resolution:** Boot check: refuse to trade if sntp offset > 1 s; hourly alarm
- **Type:** FIX
- **Spec (your section 14):** D11 — clock check. Where: boot in src/tbot/app.py (VERIFY a startup hook) and the hourly review. Change: run sntp -t 2 time.apple.com (or ntpdate -q; VERIFY what the Mac has) at boot and hourly; offset > 1 s: log ERROR, set a clock_bad flag that the entry stage refuses on (reason host_clock), exits unaffected. Tests: unit with a fake offset. Live check: boot line prints the offset. Hard rule R-H. Class: buys (refusal only).
- **Also in your text:**
  - Section 15.3, Clock bad: no entries; exits unaffected (spec: D11).

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:** nothing in the bot reads the host clock's offset.
>   - **What exists:** since wave 5 (24 Nov, CLAUDE.md HOST-CLOCK) every post-mortem row records `conditions_json.clock`: `entry_host_lead_s` and `exit_host_lead_s` (send time minus the vendor's fill stamp, a LOWER bound of the host's lead).
>   - **What is not built:** "A clock alarm (`host_lead_s` over 2 s) is not built (brief Q2)".
>   - **macOS:** it has `/usr/bin/sntp`.
> - **Measured (read only):**
>   - `sntp -t 2 time.apple.com` at about 16:58 ET today: **+0.025 s** (the clock is right since you fixed it this morning).
>   - **The post-mortem host leads of 24 Nov:** -2.32 to -0.27 s on the 12 fills. Negative is the expected sign: the venue fills after the send.
>   - **On 23 Nov** the same measure read +5.4 to +7.1 s (the 7.9 s fast clock): **the record already shows a bad clock when it happens.**
> - **Your text against the code:** agrees that nothing watches. One addition: the bot already receives a vendor stamp on every quote (`quote_time`) and stamps its own receipt. The median of "receipt minus vendor stamp" per minute is a PASSIVE clock check that needs no new request; a fast host reads every quote as older than it is (by about 8 s on 23 Nov).
> - **Already built:** the per-fill host lead in the post-mortem; the quote ages in the watch files and the book.
> - **Enhancement (your spec, with one change):**
>   1. **At boot:** run `sntp -t 2 time.apple.com` once. Log the offset on the boot line. Above 1 s: an ERROR line, and the entry stage refuses `long_term` entries with the note `host clock off by N s` (exits are not touched).
>   2. **Change (passive check during the session):** instead of sntp every hour, compute each minute the median of (receipt - vendor `quote_time`) over the fresh chain rows. When it is above 3 s for 10 minutes, write one ERROR line and refuse entries until it falls back. No request is sent.
>   3. **Optional:** an sntp line every hour, but only outside the session (a request to Apple's time server; it sends no identity).
> - **Tests (named after the mistake):** `test_a_fast_host_clock_bought_for_an_hour_unseen`, `test_the_clock_check_blocked_an_exit`, `test_an_unreachable_time_server_stopped_the_boot`.
> - **Live check:** the boot line "host clock offset +0.0xx s (sntp)"; your INV-05 (#158).
> - **Rollback:** a setting `host_clock_check_enabled` false.
> - **Touches:** paper buys (refusal only, on a bad clock). · **Needs his word:** yes (bot-loaded; refuses entries).
> - **Depends on / order:** none. Linked: R-H (#124), INV-05 (#158), 15.3 "Clock bad" (#170).
> - **Corrected later in this file (#124):** item 2's threshold (median receipt minus vendor stamp above 3 s) is too tight: that median read 10 to 12 s on 19-20 Nov with a host lead of only about 1 to 3 s. Use the per-fill lead (our send time minus the vendor's fill stamp, above +1 s) instead; only a fast clock can make it positive.

---

<a id="item-58"></a>

| **#58 · D12** · 13:08:48 sandbox reconcile timeout unexplained |
|:--|
| Type: V · Confidence: V · Linked: D13, D15, D16 |

**What you gave (detail)**

- **Gap:** 13:08:48 sandbox reconcile timeout unexplained
- **Evidence:** 11, 24 Nov
- **Confidence:** V
- **Resolution:** Read the log
- **Type:** V
- **Spec (your section 14):** D12, D13, D15, D16 — VERIFY items. Procedure: D12: grep the log for 13:08:4 on 24 Nov, read 2 minutes around it, record the cause in docs/research/eod/2026-11-24.md. D13: SELECT * FROM order_events WHERE ts BETWEEN '2026-11-24 15:08' AND '2026-11-24 15:11' UTC plus the entry_read log lines; if the read happened and no order, find which gate refused and why it was not logged; fix the missing log line. D15: read the settings loader; add a boot line settings source = postgres|cache; alarm on cache. D16: launchctl print gui/$UID/ai.wybe.tbot.morning-restart; add a 06:05 check that a boot line exists, else alert.
- **Also in your text:**
  - Section 10, V2: D12 13:08 sandbox reconcile timeout (how to close: log).
  - Other rows or specs that name it: D13, D15, D16.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:** the reconcile with the venue runs at the start of every cycle (`Engine.tick` → `broker.reconcile()`, the open-orders and order-history reads on `api.sandbox.webull.com`). A failure is a cycle error, and the cycle goes on without new decisions on that venue's state.
> - **Closed from the log (read only; 24 Nov 13:08:33 to 13:09:41 ET):**
>   - **13:08:38:** three option-snapshot requests to the MARKET-DATA host (`api.webull.com`) timed out ("Read timed out. (read timeout=2.0)"). The shared reader paused 30 s, and the chain read covered 16% (refused).
>   - **13:08:45:** "news stage cap of 5.0s reached; 16 of 19 feeds replayed their last parse instead of answering" (cnbc, marketwatch, seeking_alpha and 13 more).
>   - **13:08:48:** the reconcile on the SANDBOX host (`api.sandbox.webull.com`) timed out the same way ("ERROR webull is not answering: reconcile: ... Read timed out").
>   - **13:09:41:** "webull reconcile: the venue reports 73 order(s)": the next cycle worked.
>   - **The cause (inferred):** two Webull hosts and 16 of 19 unrelated news hosts failed inside the same 10 seconds. That points to this machine's network for about one cycle, not to the sandbox. Nothing was bought or sold in that minute; lot 106 was held, and later stopped at 15:02.
>   - **How often:** the log holds reconcile failures on 6, 9 to 13, 16 and 24 Nov (1 to 5 lines a day).
> - **Your text against the code:** this V item is closed: the cause is in the log, and the effect was one cycle with no reconcile and no chain.
> - **Already built:** the cycle error line; reconcile before any decision; the 2 s and 3 s request timeouts; the news stage's 5 s cap with replay of the last parse.
> - **Enhancement:** record only. Write the cause into the day file (your spec: `docs/research/eod/2026-11-24.md`; the daily review's day file is `docs/rules-daily/<date>.md`). Optionally add one line to the cycle record when several unrelated hosts fail in the same cycle ("network-wide stall: N hosts"), so the next such minute names itself.
> - **Tests (named after the mistake):** `test_a_network_wide_stall_was_reported_as_one_vendor_down` (if the line is added).
> - **Live check:** the line on the next such minute.
> - **Rollback:** a log line only.
> - **Touches:** record. · **Needs his word:** yes, on your list for the line; the day-file note is a doc.
> - **Depends on / order:** none. Linked: V2 (#109), INV-07 (#160).

---

<a id="item-59"></a>

| **#59 · D13** · 10:09 entry read for the 330 put with no order |
|:--|
| Type: V · Confidence: V · Linked: D12, D15, D16 |

**What you gave (detail)**

- **Gap:** 10:09 entry read for the 18 Dec 330 put with no order; outcome unknown
- **Evidence:** 11, 24 Nov
- **Confidence:** V
- **Resolution:** Query order_events + log
- **Type:** V
- **Spec (your section 14):** D12, D13, D15, D16 — VERIFY items. Procedure: D12: grep the log for 13:08:4 on 24 Nov, read 2 minutes around it, record the cause in docs/research/eod/2026-11-24.md. D13: SELECT * FROM order_events WHERE ts BETWEEN '2026-11-24 15:08' AND '2026-11-24 15:11' UTC plus the entry_read log lines; if the read happened and no order, find which gate refused and why it was not logged; fix the missing log line. D15: read the settings loader; add a boot line settings source = postgres|cache; alarm on cache. D16: launchctl print gui/$UID/ai.wybe.tbot.morning-restart; add a 06:05 check that a boot line exists, else alert.
- **Also in your text:**
  - Section 10, V3: D13 10:09 entry read with no order (how to close: order_events, log).
  - Other rows or specs that name it: D12, D15, D16.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:** the entry read (`Engine._entry_read`, row 16) runs for a `long_term` candidate that every rule allowed on its chain row. Then **every risk rule runs again on the fresh quote**, and "a refusal there means no order, with the rules' own words" (CLAUDE.md LONG-TERM-ENTRY-READ).
> - **Closed from the log and the ledger (read only; the cycle that began 10:08:59 ET, 24 Nov):**
>   - **10:09:07** `entry read (read_resend): TSLA261218P00330000 chain row ask 5.25 (age 2.474507) -> read ask 5.25 (age 1.889495), 1 request(s), 137.09 ms, usable`.
>   - **The same second** the cycle line: `10:08:59 L3 news 530/344 chain 1215 cand 1 rejected R6`.
>   - **The ledger's `long_term_prediction` row** for that cycle: `TSLA261218P00330000`, `risk_allowed` 0, `refusing_rule` **R6**.
>   - **So:** the chain row passed, the fresh read was usable, and **R6 (the cost gate: friction above a quarter of the target) refused the FRESH quote.** No order was sent, as designed. The next minute R6 refused the 345P the same way ("target $116 a contract ... below 4x friction ($120)").
> - **Your text against the code:** this V item is closed. The outcome is known: a refusal by R6 after the fresh read. "If the read happened and no order, find which gate refused and why it was not logged": it WAS logged, but in two places that do not name each other. The entry-read line says "usable", and only the cycle line and the prediction row say R6.
> - **Already built:** the re-run of all rules on the fresh quote; the prediction row with the refusing rule; the cycle line.
> - **Enhancement (record only, your spec's last step):** make the entry-read line say what followed: `... usable; the rules on the fresh quote: refused by R6 (<its text>)` or `... usable; sent`. One log line per entry read. Nothing else changes.
> - **Tests (named after the mistake):** `test_an_entry_read_line_said_usable_and_hid_the_refusal_that_followed`.
> - **Live check:** the next entry read that is refused names its rule on its own line.
> - **Rollback:** a log line only.
> - **Touches:** record. · **Needs his word:** yes, on your list (a bot-loaded log line).
> - **Depends on / order:** none. Linked: V3 (#110), INV-04 (#157), B1 (#24, R6's line).

---

<a id="item-60"></a>

| **#60 · D14** · Profit-floor peak lost at restart |
|:--|
| Type: FIX · Confidence: C |

**What you gave (detail)**

- **Gap:** Profit-floor peak lost at restart (lot is "not armed" until +10% is seen again)
- **Evidence:** 5.9
- **Confidence:** C
- **Resolution:** Persist the peak per lot in the ledger
- **Type:** FIX
- **Spec (your section 14):** D14 — floor peak persistence. Where: long_term_exits.py:579-587 and the lot record. Change: write floor_armed_at, floor_peak_bid to the lot in long_term.json and the ledger on each change; read at boot. Tests: unit: arm, restart, still armed. Live check: field present. Class: sells.
- **Also in your text:**
  - Section 9, this week, step 8: D1-D7, D9-D11, D14, G8: data fixes, breaker per endpoint, clock check
  - Other rows or specs that name it: B9.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:**
>   - **The memory:** the floor's arming is held in memory only (`Engine._profit_floor_peaks`, keyed by venue, contract and fill time; CLAUDE.md LONG-TERM-PROFIT-FLOOR): "A restart forgets which lots were armed and does NOT work it out again". The boot line says so.
>   - **Why it is not rebuilt at boot:** the recorded option book lacks the held-read bids, and a guard forbids a decision to read `position_price_snapshot`. So a rebuild from records would read a different (staler) price than the engine saw.
> - **Measured (`capability_event`, read only; every process start since 18 Nov):** 18 starts. **Only one was in a session: Wed 18 Nov at 14:23:37 ET**, before the floor existed. Every start since then was outside the session (the 06:00 restart, go-lives at night or before the open). And since 19 Nov every `long_term` lot is sold the day it is bought, so **no lot is held across the normal 06:00 restart**.
> - **Your text against the code:** agrees on the code. The case arises only on a restart DURING a session with an armed lot open. That has not happened since the floor went live, and the go-live rules forbid it (restarts only while flat and outside 09:30-16:00 ET). A crash or a host sleep inside the session could still cause it.
> - **Already built:** the safe direction: a forgotten arming means the lot is not armed, so it follows today's rules (target, stop, same-day sale) and is never sold by mistake. The next fresh bid at +10% arms it again.
> - **Enhancement (your spec, smaller):**
>   - Write `floor_armed_at` and `floor_peak_bid` into the lot's record (the `long_term_exit_snapshots` row or the order meta) each time they change: record only.
>   - At boot, re-arm a lot only if its recorded peak came from the SAME source the engine reads (a fresh printed bid, with its stamp). Otherwise leave it unarmed, as now.
>   - This keeps the guard on `position_price_snapshot` intact.
> - **Tests (named after the mistake):** `test_a_restart_inside_the_session_disarmed_an_armed_lot` (with the record), `test_the_boot_rearmed_a_lot_from_a_price_the_engine_never_saw`.
> - **Live check:** the record field on each armed lot; after a test restart, the boot line names the lots it re-armed.
> - **Rollback:** the boot step's setting off (record stays).
> - **Touches:** paper sells (only after an in-session restart). · **Needs his word:** yes (bot-loaded).
> - **Depends on / order:** none. Linked: B9 (#32), B12 (#35).

---

<a id="item-61"></a>

| **#61 · D15** · Settings: Postgres first, cache fallback (split-brain) |
|:--|
| Type: V · Confidence: V · Linked: D12, D13, D16 |

**What you gave (detail)**

- **Gap:** Settings: Postgres first, local cache fallback: split-brain if Postgres is down at boot
- **Evidence:** 3.8
- **Confidence:** V
- **Resolution:** Boot line names the source; alarm on fallback
- **Type:** V
- **Spec (your section 14):** D12, D13, D15, D16 — VERIFY items. Procedure: D12: grep the log for 13:08:4 on 24 Nov, read 2 minutes around it, record the cause in docs/research/eod/2026-11-24.md. D13: SELECT * FROM order_events WHERE ts BETWEEN '2026-11-24 15:08' AND '2026-11-24 15:11' UTC plus the entry_read log lines; if the read happened and no order, find which gate refused and why it was not logged; fix the missing log line. D15: read the settings loader; add a boot line settings source = postgres|cache; alarm on cache. D16: launchctl print gui/$UID/ai.wybe.tbot.morning-restart; add a 06:05 check that a boot line exists, else alert.
- **Also in your text:**
  - Section 10, V4: D15 settings source at boot; D16 launchd plist (how to close: host).
  - Other rows or specs that name it: D12, D13, D16.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:** the settings load (`tbot.storage.config_table` and `config_sync.apply_overlay`) reads the shared Postgres settings table first, and the local cache `~/.trading-bot/config_cache.json` when Postgres cannot be read. It refreshes during the run (it ran about every cycle on the days below), and every load writes one INFO line `N settings loaded from postgres` or `N settings loaded from local cache`.
> - **Measured (the bot log, read only):**
>   - **19, 20, 23 and 24 Nov:** about 230 to 320 loads a day, all "from postgres" (176 settings on 19 and 20 Nov, 182 on 23 Nov, 188 on 24 Nov).
>   - **"from local cache"** appears only 4 times in the whole log: 17 Oct 07:15, 23 Oct 07:14, 30 Oct 06:00 (boots), and once more with no date on its line.
> - **Your text against the code:** **partly built.**
>   - "Boot line names the source": every load already names it.
>   - "Alarm on fallback": NOT built. The cache line is INFO, the same level as the normal line, so a boot on the cache looks like any other boot.
>   - The split-brain risk is real but narrow. The cache holds the last good copy, so a fallback runs on yesterday's rows, and a row changed in Postgres while it was down is missed until the next good load.
> - **Already built:** the source on every load line; the cache as a fallback; the row-by-row validation of the overlay.
> - **Enhancement:**
>   - Make "settings loaded from local cache" a WARNING with the cache's age (the time of its last write), and show it on the page's status strip while it lasts.
>   - On the next good Postgres load, log the rows that differ from the cache ("these N rows changed while the cache was in use").
>   - Your INV-09 (#162) is this check.
> - **Tests (named after the mistake):** `test_a_boot_on_the_settings_cache_looked_like_a_normal_boot`, `test_rows_changed_during_a_cache_spell_were_not_named`.
> - **Live check:** the WARNING on the next cache load (rare: last on 30 Oct).
> - **Rollback:** a log level and a strip item.
> - **Touches:** record and display. · **Needs his word:** yes, on your list (bot-loaded).
> - **Depends on / order:** none. Linked: V4 (#111), INV-09 (#162).

---

<a id="item-62"></a>

| **#62 · D16** · 06:00 restart not verified (21 Nov did not happen) |
|:--|
| Type: V · Confidence: V · Linked: D12, D13, D15 |

**What you gave (detail)**

- **Gap:** Launchd 06:00 restart plist not verified; 21 Nov the 06:00 restart did not happen (host asleep)
- **Evidence:** 3.1; 11 (21 Nov)
- **Confidence:** V
- **Resolution:** Verify the plist; alarm if no boot by 06:05
- **Type:** V
- **Spec (your section 14):** D12, D13, D15, D16 — VERIFY items. Procedure: D12: grep the log for 13:08:4 on 24 Nov, read 2 minutes around it, record the cause in docs/research/eod/2026-11-24.md. D13: SELECT * FROM order_events WHERE ts BETWEEN '2026-11-24 15:08' AND '2026-11-24 15:11' UTC plus the entry_read log lines; if the read happened and no order, find which gate refused and why it was not logged; fix the missing log line. D15: read the settings loader; add a boot line settings source = postgres|cache; alarm on cache. D16: launchctl print gui/$UID/ai.wybe.tbot.morning-restart; add a 06:05 check that a boot line exists, else alert.
- **Also in your text:**
  - Section 10, V4: D15 settings source at boot; D16 launchd plist (how to close: host).
  - Other rows or specs that name it: D12, D13, D15.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now (verified for this item):**
>   - **The agent:** `~/Library/LaunchAgents/ai.wybe.tbot.morning-restart.plist` runs `launchctl kickstart -k gui/501/ai.wybe.tbot` at 06:00 every day (a `StartCalendarInterval` of hour 6, minute 0, no weekday limit).
>   - **launchd says:** `state = active`, `runs = 3` since it was last loaded, `last exit code = 0`.
>   - **Its log** `logs/morning-restart.log` is empty: kickstart writes nothing.
>   - **Also loaded:** `com.wybe.caffeinate`.
> - **Measured (`capability_event` "process start", and the power log, read only):**
>   - **On time:** the bot started at 06:00 on 18, 19, 20, 22 and 23 Nov, and at **06:03:58 on 24 Nov**.
>   - **Missed: Sat 21 Nov.** The power log shows the host at 05:42:33 in "DarkWake from Deep Idle ... Using BATT (Charge:49%)": asleep on battery at 06:00. The bot started at **06:44:16**, when the host woke.
>   - So the plist works. **The 06:00 restart fails when the Mac is asleep**, the same cause as the lost sessions of October (host sleep).
> - **Your text against the code:** agrees that it can fail and that nothing alarms. The plist itself is right. The cause is the host's sleep, which no LaunchAgent can wake: launchd runs a missed calendar job after the wake, which is why 21 Nov started at 06:44.
> - **Already built:** the agent; `caffeinate` (it cannot keep a closed lid on battery awake); the boot line with its time.
> - **Enhancement:**
>   1. **Your action (a system setting, so yours):** keep the Mac on power with the lid open on trading days, or schedule a wake with `sudo pmset repeat wakeorpoweron MTWRF 05:55:00`. I do not change system settings.
>   2. **Record:** the page and the daily review show "last restart: HH:MM" and flag a trading day whose last restart is not between 05:55 and 06:15 ET. This is your INV-06 (#159) in a form that works when the host was asleep: it is checked when the host is awake again.
>   3. Write the kickstart's own time into `logs/morning-restart.log` (the plist can run `/bin/sh -c "date; launchctl kickstart ..."`). Changing the plist is your action (LaunchAgent edits are yours).
> - **Tests (named after the mistake):** `test_a_missed_0600_restart_was_not_shown_on_the_review`.
> - **Live check:** the review's restart line each morning.
> - **Rollback:** display only.
> - **Touches:** record and display; the host settings are yours. · **Needs his word:** yes (the plist and pmset are your actions; the display change is on your list).
> - **Depends on / order:** none. Linked: V4 (#111), INV-06 (#159).

---

<a id="item-63"></a>

| **#63 · D17** · Earnings, CPI and jobs calendar rows end |
|:--|
| Type: - · Confidence: C · Linked: G1, G3 |

**What you gave (detail)**

- **Gap:** Earnings calendar: Q4 2026 row unconfirmed; CPI/jobs rows end 10/4 Dec
- **Evidence:** 3.6
- **Confidence:** C
- **Resolution:** See G1, G3
- **Type:** -
- **Spec (your section 14):** D17 — calendar. Where: src/tbot/data/events.py:601-625. Change: add 2027 CPI and jobs rows (BLS schedule, VERIFY from bls.gov when building); Q4 2026 earnings row stays unconfirmed with a loud daily WARNING from 15 Dec until confirmed. Tests: unit that the alarm fires. Class: buys (R17 inputs). ‖ G3 / D17 — 2027 rows. As D17.
- **Also in your text:**
  - Other rows or specs that name it: G3.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:** `src/tbot/data/events.py`.
>   - **Macro calendar:** `MACRO_SCHEDULE` (line 430) holds FOMC rows for 2026 and 2027 (read from federalreserve.gov on 20 Nov), and CPI and jobs-report rows **for 2026 only**. Its comment (about lines 438-447) says: "bls.gov refused automated retrieval", and the coverage check "names the jobs calendar from 2026-12-04 08:30 ET and the CPI calendar from 2026-12-10 08:30 ET until a person reads the two BLS pages".
>   - **Tesla calendar:** `TSLA_SCHEDULE`; the Q4 2026 earnings row (line 618) is an unconfirmed estimate, with the January procedure in its docstring (#2).
> - **What happens if nothing is done (CLAUDE.md DATA-4):**
>   - **From Fri 4 Dec 2026 08:30 ET:** a `CALENDAR_STALE` line and a refusal row on EVERY cycle (about 8,640 extra WARNING lines over the 6 days to 10 Dec), `errors 1` on every cycle summary, and the calendar chip on the page. It refuses no order: it is an alarm.
>   - **From Wed 27 Jan 2027 16:05 ET:** R17 refuses every new position, because the Q4 row is unconfirmed (#2).
> - **Your text against the code:** agrees ("see G1, G3"). One fact about your spec ("add 2027 CPI and jobs rows, VERIFY from bls.gov when building"): the bot and its agents cannot read bls.gov (HTTP 403, 20 Nov), and the source rules need the reading person and date in each row. So a PERSON must read `bls.gov/schedule/news_release/cpi.htm` and `.../empsit.htm` in a browser and give the dates (or approve the Internet Archive route, the open decision of the 3 Oct brief).
> - **Already built:** the per-family coverage alarm (DATA-4); the FOMC rows to Nov 2027; the Q1 2027 Tesla estimates; the January procedure; the tests that name what a confirmed row must carry.
> - **Enhancement:**
>   1. **Before Fri 4 Dec:** you (or a person you name) read the two BLS pages, and I add the 2027 rows with your reading and its date in each source.
>   2. **Q4 earnings:** your spec's daily WARNING from 15 Dec until the row is confirmed, so the cliff is announced 6 weeks ahead. Today nothing warns before the first refused minute, because an unconfirmed row in the future counts as coverage.
>   3. Put both dates on the page's calendar chip now.
> - **Tests (named after the mistake):** existing DATA-4 and W3-CAL tests (they turn red at the January edit, as designed); new: `test_the_unconfirmed_q4_row_raised_no_warning_before_the_cliff`.
> - **Live check:** the WARNING from 15 Dec; no `CALENDAR_STALE` on 4 Dec once the rows exist.
> - **Rollback:** revert the rows (the alarm then returns, as designed).
> - **Touches:** paper buys (R17's input) and the alarm. · **Needs his word:** yes. The BLS dates need a person's reading, and the Internet Archive route is your open decision.
> - **Depends on / order:** a person's reading by Thu 3 Dec. Linked: G1 (#94), G3 (#96), OD2 (#2), 15.3 "Calendar empty ahead" (#171).

## E. Measurement and learning (why nothing can improve)

---

<a id="item-64"></a>

| **#64 · E1** · No forward test runs |
|:--|
| Type: DECIDE (operator runs it) · Confidence: C · Linked: E3 |

**What you gave (detail)**

- **Gap:** No forward test runs: nightly loop not installed, no control or arm registered, daily review never wrote a row
- **Evidence:** 13 E3; 14 item 1
- **Confidence:** C
- **Resolution:** Tonight: pin step, operator register, the two LaunchAgent commands. Highest-value single action
- **Type:** DECIDE (operator runs it)
- **Spec (your section 14):** E1 — install the loop and register. Where: the pin-step script and register command from wave 5 item 6 (docs/research/long-term-arms-preregistration-2026-11-24.md); the two LaunchAgent commands in docs/ops/README.md (VERIFY exact commands; do not invent them). Operator runs: (1) the pin step, (2) register for the control and @stop20, @one_lot, @dte21, @no_floor, (3) the two launchctl load commands. Builder adds: a boot-time check that prints the number of registered arms and the nightly job's last run time; an ERROR line if the loop has not run in 36 h. Live check: docs/BUILD-STATUS.md records the first nightly run; the daily review writes its first change row. Class: record.
- **Also in your text:**
  - Decisions list, #1: Install the nightly loop and register the control and arms tonight (default if no answer: nothing runs; no evidence accrues; row: E1).
  - Section 9, tonight, step 1: E1: pin step, operator register, two LaunchAgent commands (touches paper? no).
  - Section 15.3, Nightly loop did not run: ERROR at boot; trading continues on yesterday's settings; the review says so (spec: E1).
  - Other rows or specs that name it: E6.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Same build and decision as #1 (OD1); see there** for:
>   - the loop's state: never run, the nightly job not installed, 8 rules registered on 19 Nov, 0 controls;
>   - the pin-step check: CHECK FAILED (24): the freeze moved in 7 keys, and no pins exist yet;
>   - the 15 files of the sitting, your commands, and the order of the sitting.
> - **What E1 adds: the daily review has never run since wave 3.**
>   - `~/.trading-bot/change_ledger.jsonl` does not exist, and there is no `~/.trading-bot/rules-daily/` folder.
>   - The newest day files in `docs/rules-daily/` are for 19 and 20 Nov (written by hand, 20 to 23 Nov), so 23 and 24 Nov have none.
>   - So your "the daily review never wrote a row" is right. The review runs only on your "run the checks" (README rule; the operator starts it himself, 21 Nov 19:42:31 ET).
> - **Your text against the code:** agrees. Your spec lists the arms "@stop20, @one_lot, @dte21, @no_floor". The prepared family has `@floor_ride` in place of `@no_floor` (#1, #32).
> - **Enhancement (beyond #1):** your spec's builder item. Add to the boot line `tbot.learning.rule_loop_boot` the number of registered rules, the time of the last nightly run, and the date of the last daily-review day file, with an ERROR when the loop has not run in 36 hours on a trading week (read only; the loop database opened `mode=ro`).
> - **Tests (named after the mistake):** `test_the_boot_never_said_the_nightly_loop_had_not_run`, `test_the_boot_hid_that_no_daily_review_ran_this_week`.
> - **Live check:** the boot line; `docs/BUILD-STATUS.md` records the first nightly run.
> - **Rollback, touches:** as #1.
> - **Needs his word:** yes. The sitting and the LaunchAgent are your commands; "run the checks" is yours to say.
> - **Linked:** OD1 (#1), INV-12 (#165), 15.3 "Nightly loop did not run" (#172).

---

<a id="item-65"></a>

| **#65 · E2** · What-if grades are a flat one-hour hold at the bid |
|:--|
| Type: FIX · Confidence: C · Linked: C9, E3, E12, E15, E16 |

**What you gave (detail)**

- **Gap:** What-if grades are a flat 1-hour hold at the bid, before fees, no stop or target. Every shadow number in the report measures a strategy nobody runs
- **Evidence:** 6.5 C, 7.4, 8.4
- **Confidence:** C
- **Resolution:** Grade every what-if with the strategy's own ladder + fill model + fees; re-grade history
- **Type:** FIX
- **Spec (your section 14):** E2 / E3 / E15 / E16 — re-grade everything with the real ladder, fees and fills. Where: src/tbot/learning/shadow.py:1651-1790 (resolve_due: 1-hour hold at the recorded bid), long_term_prediction grading (5.8), the tuner's reader (7e1896bc LEARN-3, VERIFY module). Change: resolve_due gains a grader parameter: flat_1h (now, kept for comparison) and strategy_ladder. strategy_ladder walks the recorded position_price_snapshot-style bids from entry forward (the option book snapshots per minute, parquet/option_book) and applies the strategy's own decide function (long_term_exits.decide for long_term rows; should_exit for the others) at each snapshot with the fill model (C9) and a fees table; stops when an exit fires or at the session-end rung. Both grades are stored (pnl_flat_1h, pnl_ladder, fees, grader_version). The tuner, the earned-confidence reader (E12) and the edge ledger read pnl_ladder only. A one-off script re-grades every row since 10 Nov and writes a comparison table (flat vs ladder, by strategy) into the review. Tests: unit on a synthetic bid path that hits the stop at minute 7 (flat grade shows a different number); a test that a row with no snapshot within 60 s of a decision is marked modelled not measured. Live check: review shows both columns; grader_version on every new row. Rollback: grader = flat_1h. Class: record (but it changes every learning input).
- **Also in your text:**
  - Section 9, this week, step 5: E2/E3/C9: re-grade every what-if with the real ladder, fees, fill model; re-grade history
  - Other rows or specs that name it: E3, E15, E16, H3, B11, E12, E14.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:** `resolve_due` (`src/tbot/learning/shadow.py:1651`) grades both `shadow_prediction` and `long_term_prediction`.
>   - **The grade:** each row's exit is the BID of the recorded snapshot nearest its `resolve_after` (entry + `hold_hours`, 1.0 for `long_term`), inside a window from 120 s before to 900 s after (LEARN-5).
>   - **What it leaves out:** no stop, no target, no fee, no fill model. A WIN or LOSS is the sign of that dollar P&L.
>   - **Who reads the grades:** the tuner, tier promotion, earned confidence (`calibrate` reads real lessons; the promotion and demotion gates read these rows), the daily review's practice trades, and the dashboard.
> - **Measured for this item (ledger, read only; each real same-day `long_term` lot of 19 to 24 Nov matched to its own prediction row, same contract, within 2 s):**
>   - **25 lots matched, 24 graded** (lot 98 is UNKNOWN).
>   - **Sign:** the one-hour grade has the same sign as the real result on **20 of 24**. Different on 4: lot 88 (real +$39.87, graded -$20), lot 93 (+$59.86 / -$5), lot 100 (-$175.13 / +$25), lot 101 (+$9.86 / -$60).
>   - **Sum on the 24:** real **-$70.15** (after fees), graded **-$101.00** (before fees).
>   - **For `long_term` the flat one-hour grade is a fair proxy** on this sample, because its real hold is about an hour (median 38 minutes, #6).
>   - The large gap is for the SHADOW strategies, whose own ladders differ (the drive's +$12 / 4% quick profit and -25% stop; `macd_rsi`'s $30 target and indicator exit): their one-hour grade measures a trade nobody runs.
> - **Your text against the code:** agrees ("Every shadow number in the report measures a strategy nobody runs"). Add the nuance above: for `long_term` the gap is small on this sample (20 of 24 signs); for the shadow strategies it is not measured, and their records rest entirely on this grade.
> - **Already built:** LEARN-5's window; `graded_before_hold_ended`; the `long_term` lots' real post-mortems. Also the shared exit replay: `ExitLadder` in `research/intraday_exit_replay.py` already walks the live exit function over recorded quotes, minute by minute.
> - **Enhancement (your spec, built on the existing replay):**
>   - `resolve_due` gains a second grade, `strategy_ladder`. It walks the option book's snapshots from the entry forward with the strategy's OWN exit (`long_term_exits.decide`, or `should_exit` with the strategy's rules), the fill model (#45) and fees, using `ExitLadder` rather than new code.
>   - **Both grades are stored:** `pnl_flat_1h` (today's, kept), `pnl_ladder`, `fees`, `grader_version`. The learners read `pnl_ladder`.
>   - A one-off script re-grades every row since 10 Nov and prints flat against ladder by strategy.
>   - **Schema:** new columns on both prediction tables (a migration; the shared Postgres hold rule applies, RULES-10: your word for the shared copy).
> - **Tests (named after the mistake):** `test_a_what_if_that_hit_its_stop_at_minute_7_was_graded_at_minute_60`, `test_a_row_with_no_snapshot_near_a_decision_was_graded_as_measured`, `test_the_tuner_read_the_flat_grade`.
> - **Live check:** the review's table "flat against ladder, by strategy"; `grader_version` on every new row.
> - **Rollback:** the learners read `pnl_flat_1h` again (one setting); the columns stay.
> - **Touches:** record, but it changes every learning input. · **Needs his word:** yes (bot-loaded; a schema change; the shared Postgres needs your word).
> - **Depends on / order:** C9 (#45), the horizon (#6). Linked: E3 (#66), E15 (#78), E16 (#79), E12 (#75), F10 (#89).

---

<a id="item-66"></a>

| **#66 · E3** · No fee or slippage model in shadow |
|:--|
| Type: FIX · Confidence: C · Linked: C9, E2, E12, E15, E16 |

**What you gave (detail)**

- **Gap:** No fee or slippage model anywhere in shadow
- **Evidence:** 9
- **Confidence:** C
- **Resolution:** Part of E2
- **Type:** FIX
- **Spec (your section 14):** E2 / E3 / E15 / E16 — re-grade everything with the real ladder, fees and fills. Where: src/tbot/learning/shadow.py:1651-1790 (resolve_due: 1-hour hold at the recorded bid), long_term_prediction grading (5.8), the tuner's reader (7e1896bc LEARN-3, VERIFY module). Change: resolve_due gains a grader parameter: flat_1h (now, kept for comparison) and strategy_ladder. strategy_ladder walks the recorded position_price_snapshot-style bids from entry forward (the option book snapshots per minute, parquet/option_book) and applies the strategy's own decide function (long_term_exits.decide for long_term rows; should_exit for the others) at each snapshot with the fill model (C9) and a fees table; stops when an exit fires or at the session-end rung. Both grades are stored (pnl_flat_1h, pnl_ladder, fees, grader_version). The tuner, the earned-confidence reader (E12) and the edge ledger read pnl_ladder only. A one-off script re-grades every row since 10 Nov and writes a comparison table (flat vs ladder, by strategy) into the review. Tests: unit on a synthetic bid path that hits the stop at minute 7 (flat grade shows a different number); a test that a row with no snapshot within 60 s of a decision is marked modelled not measured. Live check: review shows both columns; grader_version on every new row. Rollback: grader = flat_1h. Class: record (but it changes every learning input).
- **Also in your text:**
  - Section 9, this week, step 5: E2/E3/C9: re-grade every what-if with the real ladder, fees, fill model; re-grade history
  - Other rows or specs that name it: E1, E2, E15, E16.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Same build as #65 (E2); see there.**
> - **What E3 adds (measured, ledger, read only):**
>   - **The spread IS in the what-if grade:** every `long_term_prediction` row since 19 Nov enters at the ASK (1,108 of 1,108), and 1,294 of 1,351 `shadow_prediction` rows do (13 enter at the mid). The grade exits at the BID. So a what-if pays the full spread, as a real lot does.
>   - **What is missing is the fee and any slippage beyond the touch.** The fee is small: the real `long_term` lots paid **$0.131 a round trip** on average (one contract). The sandbox showed no slippage past the touch on entries (#45).
> - **Your text against the code:** partly out of date. "No fee or slippage model anywhere in shadow": the spread, the largest cost (about 3.3% of the premium, #24), is already charged. The fee is about $0.13 a lot. Slippage past the touch is not measured on the paper venue, because it fills at the touch.
> - **Already built:** ask-in and bid-out grading; the simulator's fee table (`broker/simulator.py`); the real fees on every fill.
> - **Enhancement:** the fee and the fill model of #45 enter the ladder grade of #65. Also show the 13 mid-entered shadow rows by signal, and correct their entry to the ask (a grader that enters at the mid flatters itself; CLAUDE.md section 4, "the simulator is pessimistic by construction").
> - **Tests (named after the mistake):** `test_a_what_if_entered_at_the_mid`, `test_a_ladder_grade_left_out_the_fee`.
> - **Live check:** `fees` and `grader_version` on every new graded row.
> - **Rollback:** as #65.
> - **Touches:** record. · **Needs his word:** yes, with #65.
> - **Depends on / order:** #45, #65. Linked: C9 (#45).

---

<a id="item-67"></a>

| **#67 · E4** · Three long_term parameter versions in 5 days |
|:--|
| Type: DECIDE · Confidence: C · Linked: E5, H1 |

**What you gave (detail)**

- **Gap:** Three long_term parameter versions in 5 days (19, 22, 24 Nov): days are not comparable
- **Evidence:** 13 E4
- **Confidence:** C
- **Resolution:** One paper change per week, pre-registered; changes land only at the Sunday restart
- **Type:** DECIDE
- **Spec (your section 14):** E4 / E5 / H1 — one change per restart, one per week. Where: process + docs/BUILD-STATUS.md. Change: a CHANGE-LEDGER.md row is required for every restart that changes a trading setting or trading code: date, setting/commit, class, decision rule, who approved (one line, quoted), rollback. A pre-restart script refuses to restart if more than one row is dated for that restart with class in {buys, sells, price}. Tests: script unit. Class: process.
- **Also in your text:**
  - Decisions list, #4: One paper change per week, Sunday restart, pre-registered (default if no answer: confounded changes continue; row: E4, E5, H1).
  - Other rows or specs that name it: E5, H1.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Same decision as #4 (OD4); see there.**
> - **What E4 adds (measured, ledger, read only):** `strategy_parameter_version` for `long_term` holds version 2 (19 Nov 06:18 ET: the same-day sale and R7 off), version 3 (22 Nov 09:12 ET: the entry read, R22, the gate-first record) and version 4 (24 Nov 03:05 ET: the 15% stop row). Three versions in 5 trading days, as you wrote.
> - **What it costs, said plainly:** every reader that cuts at the version (the tuner, the promotion gate, the council's day count) restarts its count at each bump. So since 19 Nov no version has had more than 2 sessions of data: 19 and 20 Nov under v2, 23 Nov under v3, 24 Nov under v4.
> - **Your text against the code:** agrees.
> - **Enhancement:** as #4: one paper change a week, written in `docs/CHANGE-LEDGER.md` with its decision rule first, and a version bump per change (code changes too).
> - **Tests, live check, rollback, touches:** as #4.
> - **Needs his word:** yes (#4).
> - **Linked:** OD4 (#4), E5 (#68), R-J (#126).

---

<a id="item-68"></a>

| **#68 · E5** · 15% stop and profit floor went live the same morning |
|:--|
| Type: DECIDE · Confidence: C · Linked: E4, H1 |

**What you gave (detail)**

- **Gap:** 15% stop and profit floor went live the same morning: confounded
- **Evidence:** 11 (24 Nov)
- **Confidence:** C
- **Resolution:** Never two live changes in one restart
- **Type:** DECIDE
- **Spec (your section 14):** E4 / E5 / H1 — one change per restart, one per week. Where: process + docs/BUILD-STATUS.md. Change: a CHANGE-LEDGER.md row is required for every restart that changes a trading setting or trading code: date, setting/commit, class, decision rule, who approved (one line, quoted), rollback. A pre-restart script refuses to restart if more than one row is dated for that restart with class in {buys, sells, price}. Tests: script unit. Class: process.
- **Also in your text:**
  - Decisions list, #4: One paper change per week, Sunday restart, pre-registered (default if no answer: confounded changes continue; row: E4, E5, H1).
  - Other rows or specs that name it: E4, H1.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Same decision as #4 (OD4); see there**, and #32 (B9) for the floor itself.
> - **What E5 adds (measured):**
>   - **The timing:** the 15% stop row went live at the 06:00 restart of 24 Nov (written 03:05:51 ET). The profit floor went live with wave 5 at the 07:03 restart. Version 4 (03:05 ET) marks the stop only: the floor has no version of its own.
>   - **A fact that helps:** on 24 Nov the floor armed only ONE lot (the 10:14 put), and that lot went straight to its target (#32). So on 24 Nov the floor changed no result, and the day's outcome reflects the 15% stop, not the floor.
>   - On later days the two are mixed again whenever a lot arms.
> - **Your text against the code:** agrees on the mechanism. For 24 Nov alone the confound did not bite.
> - **Already built:** nothing that keeps two changes apart.
> - **Enhancement:** as #4 (never two paper changes in one restart, your INV-10, #163), and record per lot whether the floor armed (#32, #60), so a later reader can split the lots by "floor active" and "floor not active".
> - **Tests:** as #4 and #32.
> - **Needs his word:** yes (#4).
> - **Linked:** OD4 (#4), B9 (#32), E4 (#67), INV-10 (#163).

---

<a id="item-69"></a>

| **#69 · E6** · 15% against 20% stop cannot resolve by Friday |
|:--|
| Type: DECIDE · Confidence: C · Linked: E1 |

**What you gave (detail)**

- **Gap:** 15% vs 20% stop: 2-2 on 4 days; cannot resolve by Friday
- **Evidence:** 11A
- **Confidence:** C
- **Resolution:** Do not decide Friday. Keep 15% as control, register @stop20, 30 sessions
- **Type:** DECIDE
- **Spec (your section 14):** E6 — 15 vs 20. Operator decision. If the arm route is chosen: @stop20 registered (E1), paper stays 0.15. The evening table already prints both. Class: none.
- **Also in your text:**
  - Decisions list, #5: Keep 15% as the control and run @stop20 as an arm, rather than deciding Friday (default if no answer: a 4-day coin flip decides a rule; row: E6).
  - Section 9, arm order (one arm at a time, 30 sessions each): @one_lot (C1) -> @dte7 (B4) -> stock-terms stop/target (B2) -> @stop20 (E6) -> @floor_ride vs @no_floor (B9) -> QQQ-agrees (A6) -> IV-rank gate (A7).
  - Section 12, 'Rules that are NOT hard rules (bets; arm first)': listed there.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Same decision as #5 (OD5); see there** for:
>   - the settings row and the arm `long_term@stop20`;
>   - the looks at the 30th and 60th paired session (the 30th is Mon 11 Jan 2027 at the earliest);
>   - the loop's control having no profit floor.
> - **What E6 adds:**
>   - **The evening table that prints 15% beside 20% on the same lots** is `src/tbot/research/stop_pair.py` (F14, wave 5; section 5b of the daily review: hindsight, before fees, "a comparison, not a vote"). It has not run for 23 or 24 Nov, because the daily review has not run (#64).
>   - **The record so far** (CLAUDE.md LONG-TERM-STOP-15): the checker's replay of 19 to 23 Nov gave stop 15% +$371 against +$751 at 20% on the 18 same-day lots. Your text says the four days split 2-2.
>   - **The stops of 24 Nov** sold at -15.0% to -18.5% (#30). While they were held, two of the four 24 Nov stopped lots (104 and 106) never had a bid above the price paid (peaks -3.1% and -3.7%, #32). What their bids did after the stop, and so whether a 20% stop would have saved them, needs the replay.
> - **Your text against the code:** agrees. Do not decide Friday on 2.5 sessions.
> - **Enhancement:** none beyond #5. Run the review on your "run the checks" tonight, so section 5b exists for 24 Nov before Friday.
> - **Needs his word:** yes (#5; "run the checks" is yours).
> - **Linked:** OD5 (#5), B6 (#29), B7 (#30).

---

<a id="item-70"></a>

| **#70 · E7** · +$968 is about one standard error from zero |
|:--|
| Type: FIX · Confidence: H · Linked: E8 |

**What you gave (detail)**

- **Gap:** +$968 all-time is about 1 standard error (about $970) from zero
- **Evidence:** 9.2 (avg abs P&L about $160, n=37)
- **Confidence:** H
- **Resolution:** Show P&L with SE and n on every page and review
- **Type:** FIX
- **Spec (your section 14):** E7 / E8 — SE and n everywhere; no post-hoc splits. Where: the dashboard P&L panels, the daily review, the Strategy Lab. Change: a shared summarize_pnl(rows) -> {n, mean, se, lower90, upper90, hit_rate} in src/tbot/review/stats.py used by every panel; every figure renders as mean (n=…, SE=…); a review may only split by fields in a registered list (regime states from L1 once built; until then: day, strategy, exit reason, side). Tests: unit on a known sample. Class: record.
- **Also in your text:**
  - Section 9, this week, step 10: C6: gate-first picker; C8: tag manual Sells; E7/E8: SE and n on every page
  - Section 10, V5: E7 standard error: recompute from per-lot P&L in the ledger (how to close: trade_postmortem).
  - Other rows or specs that name it: E8.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:**
>   - **The one standard error on the page:** `_clustered_se` (`src/tbot/web/api.py:7378`), clustered on the session. It is used by ONE report only, the exit-arms report (`exit_arms_report`, line 7416).
>   - **The daily rule review** labels every money figure with its n and a noise word ("noisy" under 10, "still noisy" under 30, "less noisy" from 30; DR-MONEY), but prints no standard error.
>   - **The strategy totals of the page and the all-trades view** print a net with no SE.
> - **Measured (#26; ledger, read only; after fees):**
>   - All 39 `long_term` round trips: **+$782.83**, a mean of +$20.07 per lot with an SE of $28.51 (t = 0.70).
>   - The SE of the SUM is about $1,112.
>   - Without operator Sells: +$448.50 (34 lots, mean +$13.19 ± $32.38).
>   - The same-day era: -$285.28 (25 lots, mean -$11.41 ± $25.41).
>   - **Clustered by session** (12 trading days; a day's lots summed): a mean of +$65.24 a day with an SE of $139.17 (t = 0.47), so the SE of the total is about $1,670, not $1,112. Same-day era: 4 days, -$71.32 a day ± $294.85 (t = -0.24).
>   - Your "+$968 about 1 SE from zero" (37 lots, report of 13:47) is the same picture: **no figure is 2 SE from zero; clustered, none is even 1 SE.**
> - **Your text against the code:** agrees for the page and the review. One addition: the SE should be **clustered by session**, as `_clustered_se` already does. Lots of one day are not independent (Friday's 8 wins came from one trend), so a per-lot SE is too small.
> - **Already built:** `_clustered_se` (reuse it); the noise labels; the independent-window counting of the review.
> - **Enhancement (your E7/E8 spec):**
>   - **One shared helper** `summarize_pnl(rows)` returning n (lots), sessions, net, mean per lot, the session-clustered SE, and the noise word. Every money figure on the page, the review and the Strategy Lab shows "net ± SE (n lots, k sessions)".
>   - **The rules-only column** of #44 goes beside it.
>   - Your INV-11 (#164): a panel shows "n/a" rather than a bare number.
> - **Tests (named after the mistake):** `test_a_money_figure_was_shown_without_n_or_se`, `test_the_se_treated_lots_of_one_day_as_independent`, `test_a_net_under_2_se_was_labelled_a_finding`.
> - **Live check:** every net on the page carries "± SE (n, k)".
> - **Rollback:** display only.
> - **Touches:** display and record. · **Needs his word:** yes, on your list (the page and the review change).
> - **Depends on / order:** none. Linked: E8 (#71), INV-11 (#164), C8 (#44), B3 (#26), H4 (#105).

---

<a id="item-71"></a>

| **#71 · E8** · The trend-day split was chosen after the results |
|:--|
| Type: FIX · Confidence: C · Linked: E7 |

**What you gave (detail)**

- **Gap:** The trend-day split (6 vs 6) was chosen after seeing results
- **Evidence:** App. A section 3 (admitted)
- **Confidence:** C
- **Resolution:** Ban unregistered splits from reviews; pre-register any day-type classifier
- **Type:** FIX
- **Spec (your section 14):** E7 / E8 — SE and n everywhere; no post-hoc splits. Where: the dashboard P&L panels, the daily review, the Strategy Lab. Change: a shared summarize_pnl(rows) -> {n, mean, se, lower90, upper90, hit_rate} in src/tbot/review/stats.py used by every panel; every figure renders as mean (n=…, SE=…); a review may only split by fields in a registered list (regime states from L1 once built; until then: day, strategy, exit reason, side). Tests: unit on a known sample. Class: record.
- **Also in your text:**
  - Section 9, this week, step 10: C6: gate-first picker; C8: tag manual Sells; E7/E8: SE and n on every page
  - Other rows or specs that name it: E7.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:**
>   - **Inside the code, a split may step a shadow rule only if it is on a fixed list written BEFORE the data:** `SPLITS` in `src/tbot/research/practice_splits.py` (S1 to S11, DR-LEARN, 22 Nov). A test pins the list, and "the first split of the fixed order that passes wins", with "K = n splits tested" printed.
>   - **Outside the code, no rule binds:** the research notes and reports written by me and the agents (the "trend day / other day" split of `docs/research/why-friday-worked-2026-11-24.md` and section 12 of the strategies report) were chosen after looking at the days. The why-Friday report says so itself (your App. A section 3, "admitted").
> - **Your text against the code:** agrees for reports. One correction to the scope: the daily review's STEPS already obey your rule (the fixed list). What does not is free-written analysis, mine included.
> - **Already built:** the fixed split list and its test (DR-LEARN); the pre-registration notes of the loop's arms (DRIVE-ARMS, REG-PREP) with sealed files.
> - **Enhancement:**
>   1. **A rule for every written report** (for me and the agents), added to `docs/rules-daily/README.md` and the report template: a split by day type, time or reading that is not on `SPLITS` or a sealed pre-registration is labelled "post hoc (chosen after the data)" in its heading, and never feeds a step or a decision.
>   2. **The day-type classifier you ask for** (L1, #128): written and SEALED before its first use, like the arms' notes, with its definition (gap, range against ATR, trend ratio so far, QQQ agreement), its thresholds, and the date. It is judged forward, not on the 12 days already seen.
>   3. Mark the trend-day table of the strategies report (section 12) "post hoc" in place.
> - **Tests (named after the mistake):** `test_a_review_split_not_on_the_list_stepped_a_rule` (exists in spirit: `test_a_step_was_chosen_from_a_split_not_on_the_list`); new for the classifier: `test_the_day_type_classifier_changed_after_its_seal`.
> - **Live check:** reports carry the "post hoc" label; the classifier's note has a seal commit.
> - **Rollback:** a written rule; none in the bot.
> - **Touches:** process and research. · **Needs his word:** yes, on your list (it changes the README rules).
> - **Depends on / order:** L1 (#128). Linked: E7 (#70), H4 (#105), H5 (#106).

---

<a id="item-72"></a>

| **#72 · E9** · Shadow rows are correlated: rows are not windows |
|:--|
| Type: FIX · Confidence: C |

**What you gave (detail)**

- **Gap:** Shadow rows are strongly correlated (drive fires every cycle); rows are not windows
- **Evidence:** 6.8 item 1
- **Confidence:** C
- **Resolution:** Enforce the re-fire gap in shadow; grade windows only (already done)
- **Type:** FIX
- **Spec (your section 14):** E9 — correlated shadow rows. Where: OpeningDriveLog.blocked (opening_drive.py:849-929) counts real fills only (_note_opening_drive, app.py:8617). Change: in shadow mode, _note_opening_drive is also called for what-if rows so the re-fire limits apply; windows logic in the grader unchanged. Tests: unit: two fires 30 s apart in shadow, second blocked. Class: shadow.
- **Also in your text:**
  - Other rows or specs that name it: F9.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:**
>   - **The fire log counts real fills only:** the drive's re-fire limits (the gap between fires, the moves needed, the day's fire cap) read `OpeningDriveLog` (`blocked`, `src/tbot/shadow_learning/compute/opening_drive.py:821`). That log is written only by `_note_opening_drive` (`src/tbot/app.py:8617`, called at line 13523) when a REAL drive order fills.
>   - **So while the drive is refused** (it is, since 29 Oct), nothing ever counts as fired: the refused drive writes a what-if row (`opening_drive_confidence_refused`) on every cycle its reading clears the trigger, up to the day's ceiling. The ceiling is 400 by your 18 Nov settings row (built-in 100; DESK-SHADOW-BAR, "H2").
> - **Measured (ledger, read only; the drive's what-if rows against independent one-hour windows):**
>
>   | Day | Rows | Independent windows |
>   |:--|--:|--:|
>   | 18 Nov | 100 | 5 |
>   | 19 Nov | 260 | 6 |
>   | 20 Nov | 14 | 3 |
>   | 23 Nov | 150 | 6 |
>   | 24 Nov | 260 | 6 |
>
>   - So about 40 rows share one window: **rows are not trades.**
> - **Your text against the code:** agrees. Your "grade windows only (already done)" is right: the review, the money sample and the lock count independent windows, not rows (DR-MONEY, the `independent_rows` sweep).
> - **Already built:** window counting in every judging reader; the row ceiling; the arms (N0, L1, L2) are already one per session and side.
> - **Enhancement (your spec):**
>   - In shadow mode, write the what-if fires into the drive's fire log as "shadow fires" (a separate count beside the real fills), so the re-fire gap and the day's fire cap apply to what-if rows as they would to real fires. Then a what-if row is a fire the strategy would really make.
>   - The real-fill count used by the real gates must stay as it is (no shadow fire may block a real order).
>   - This needs its own brief: the fire log also feeds the drive's real gate when it is ever allowed to act.
> - **Tests (named after the mistake):** `test_two_what_if_fires_30_s_apart_were_both_recorded`, `test_a_shadow_fire_blocked_a_real_drive_order`.
> - **Live check:** the drive's what-if rows per day fall from about 260 to about the fires the drive's own limits allow (with a 1-minute gap on paper, up to about 15 a day).
> - **Rollback:** a setting `drive_shadow_fires_counted` false.
> - **Touches:** shadow. · **Needs his word:** yes (bot-loaded; a shadow change needs your yes on the day's list).
> - **Depends on / order:** none. Linked: F9 (#88), E2 (#65), OD7 (#7).

---

<a id="item-73"></a>

| **#73 · E10** · Lenient macd_rsi rows made it worse: revert |
|:--|
| Type: FIX (shadow) · Confidence: C |

**What you gave (detail)**

- **Gap:** Lenient macd_rsi rows (18 Nov) made it worse: 8 of 12 right before, 6 of 16 after
- **Evidence:** 9.3
- **Confidence:** C
- **Resolution:** Revert the six rows to defaults
- **Type:** FIX (shadow)
- **Spec (your section 14):** E10 — revert lenient rows. Operator word, then six config_sync --set calls back to defaults: macd_rsi_rsi_low 30, macd_rsi_rsi_high 70, macd_rsi_adx_flat 20, macd_rsi_last_signal_min 330, macd_rsi_cooloff_min 15, macd_rsi_max_fires_per_day 10; remove them from ACKNOWLEDGED_SHADOW_ROWS (config.py:4430-4442); desk signal_desk_mean_reversion_rsi_low/high back to 30/70 (config.py:1794-1795, 4442-4443). Live check: boot line prints the values. Class: shadow.
- **Also in your text:**
  - Section 9, tonight, step 4: E10: revert the six lenient macd_rsi rows (touches paper? shadow only).
  - Other rows or specs that name it: F4.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now (live settings cache against the built-in defaults, read 24 Nov evening):**
>
>   | Key | Live row | Default |
>   |:--|--:|--:|
>   | `macd_rsi_rsi_low` | 44.3 | 30.0 |
>   | `macd_rsi_rsi_high` | 55.0 | 70.0 |
>   | `macd_rsi_adx_flat` | 5.0 | 20.0 |
>   | `macd_rsi_cooloff_min` | 0.0 | 15.0 |
>   | `macd_rsi_last_signal_min` | 385.0 | 330.0 |
>   | `macd_rsi_max_fires_per_day` | 15 | 10 |
>   | `signal_desk_mean_reversion_rsi_low` | 45.0 | 30.0 |
>   | `signal_desk_mean_reversion_rsi_high` | 55.0 | 70.0 |
>
>   - All 8 rows are listed as deliberate in `ACKNOWLEDGED_SHADOW_ROWS` (`src/tbot/config.py:4435`), so the boot names them at INFO and a bare `config_sync --apply` keeps them.
> - **Whose words set them:**
>   - **18 Nov 2026, 14:18 ET:** "and just try making the rules more lenient so that it trades will know which is good and which is bad ..." (CLAUDE.md DESK-SHADOW-BAR).
>   - **21 Nov 2026, 19:00:26 ET**, for 44.3: "Okay, I approve 1. For the second question, I didn't understand it. and 12. Okay, you can do it." That makes **44.3 a value you named**, which the daily review never steps (DR-LEARN, `named_by_him_rows`).
> - **Your text against the code:** agrees on the rows (your evidence, section 9.3: 8 of 12 right before the loosening, 6 of 16 after). Two facts to weigh:
>   1. Reverting 44.3 reverses your own 21 Nov approval, so it needs your new word for that row by name.
>   2. **The loop's controls are frozen on the LIVE rows:** `macd_rsi@base` follows them (W3-LEARN L3-1), and so do the desk controls. Revert BEFORE the pin step of #1, or the sitting registers the lenient rules as controls.
> - **Already built:** the acknowledgement list; `config_sync --set` with a dry run and a version bump for tunable keys; the change ledger for shadow steps (#4).
> - **Enhancement (your spec, in this order):**
>   1. Your word for the 8 rows by name.
>   2. Dry run, then `python -m tbot.storage.config_sync --set <key>=<default>` for each row (or clear each by name). Each tunable key bumps `macd_rsi`'s parameter version.
>   3. Remove the 8 entries from `ACKNOWLEDGED_SHADOW_ROWS` (a code change), or leave them: an entry that no longer matches only writes one INFO line a boot.
>   4. Then the pin step and the sitting (#1).
> - **Tests (named after the mistake):** existing acknowledgement tests; new only if the list is edited: `test_a_reverted_row_was_still_acknowledged`.
> - **Live check:** the boot lines print the default values; `strategy_parameter_version` gains a `macd_rsi` row.
> - **Rollback:** set the old values back (the lenient values are in the table above).
> - **Touches:** shadow only (`macd_rsi` and the desk are shadow strategies). · **Needs his word:** yes, row by row; 44.3 is your own named value.
> - **Depends on / order:** before #1's pin step. Linked: F4 (#83), E11 (#74), OD1 (#1).

---

<a id="item-74"></a>

| **#74 · E11** · The 44.3 against 45 change touched 0 of 23 signals |
|:--|
| Type: - · Confidence: C |

**What you gave (detail)**

- **Gap:** The 44.3 vs 45 change touched 0 of 23 signals
- **Evidence:** 11A
- **Confidence:** C
- **Resolution:** Nothing; evidence that "change something" is not a method
- **Type:** -
- **Spec (your section 14):** no spec for this row in section 14.
- **Also in your text:** none.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:** the row `macd_rsi_rsi_low` 44.3 (was 45 from 18 Nov 14:19 ET), set at the wave-2 go-live on your words of 21 Nov 2026, 19:00:26 ET ("... and 12. Okay, you can do it."), against the bot's advice at the time ("too little data, one trade"; CLAUDE.md, the five overrides entry).
> - **The record:** CLAUDE.md says plainly: "Not claimed: any effect. On 20 Nov none of the 23 signals ever recorded had an RSI between 44.3 and 45." So the change could not have changed a single recorded signal. It moved `macd_rsi`'s parameter version, which restarts its learning window (#67).
> - **Your text against the code:** agrees: a change chosen with no signal in its range measures nothing and costs a version.
> - **Already built:** the daily review's reach test (DR-LEARN): a loosening step must let at least one RECORDED near-miss through. This exact case (reach 0) is what it refuses for the review's own steps. Your hand changes are not under that test.
> - **Enhancement:** a process line, no code. Before a shadow row is changed by hand, the change ledger (#4) records its reach (how many recorded signals the new value would have changed), and a change with reach 0 is shown as "changes nothing on the record" before your yes. The reach code exists in `practice_splits` and `rule_review` and can print it.
> - **Tests (named after the mistake):** `test_a_hand_change_with_reach_zero_was_proposed_without_saying_so` (if the line is added to the proposal text).
> - **Live check:** the proposal text of the next hand change shows its reach.
> - **Rollback:** none (process).
> - **Touches:** process. · **Needs his word:** yes, on your list.
> - **Depends on / order:** #4. Linked: E10 (#73), H2 (#103).

---

<a id="item-75"></a>

| **#75 · E12** · Drive gate can never earn back |
|:--|
| Type: FIX · Confidence: C · Linked: E2, E14 |

**What you gave (detail)**

- **Gap:** Drive gate reads only real fills, so it can never earn back; its prior spans two rule changes
- **Evidence:** 6.4, 6.8 item 14
- **Confidence:** C
- **Resolution:** Reset the drive's record at the next rule version; let correctly graded what-if windows count toward earn-back
- **Type:** FIX
- **Spec (your section 14):** E12 / E14 — drive earn-back and stale prior. Where: src/tbot/learning/earned.py:74, 108, 222-257, 277, 336-358; tier_promotion.py:98, 224-235, 508; ~/.trading-bot/lessons.json path_performance["opening_drive"]. Change: (a) path_performance keyed by (strategy, rule_version); a new rule version starts an empty record and the prior; (b) the earn-back readiness check counts ladder-graded what-if windows (E2) with signal = opening_drive as trades, with a flag counterfactual = true and a higher bar (n >= 60 windows instead of 30, same 80% / mean >= 0 rule, operator decision on the numbers); (c) the "drive lock" (earned.py:222-257) resets on a rule-version change. Tests: unit per branch. Live check: lessons.json has the version key; the readiness line in the review. Rollback: flag. Class: shadow.
- **Also in your text:**
  - Other rows or specs that name it: E2, E3, E15, E16, E14.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now (read):**
>   - **The gate:** the drive's gate (`Application._opening_drive_intents`) computes `earned_confidence` from `path_performance[OPENING_DRIVE]`, which `calibrate` builds from REAL resolved lessons only.
>   - **The lock:** DRIVE-LOCK (22 Nov) keeps the refusal judged at 31 windows (10 right) in `lessons.json`: earned 0.1857 against the 0.33 bar. A count under the floor does not return it to its prior.
>   - **The readiness:** DRIVE-EARN-BACK (`learning/drive_earn_back.py`) reads `shadow_prediction` rows of signal `opening_drive`. The refused drive writes `opening_drive_confidence_refused`, a COUNTERFACTUAL signal that no learner counts. CLAUDE.md DRIVE-LOCK says so: "drive_earn_back's readiness, which counts only those rows, cannot become eligible".
>   - **The only way back:** the row `opening_drive_earn_back_override`, set by you by hand.
> - **Measured:** the last `opening_drive` (own-signal) shadow row is dated 29 Oct 2026. The refused rows: 100 to 260 a day (#72), 5 to 6 independent windows a day.
> - **Your text against the code:** agrees: by design there is no path back except your override. One fact to weigh against "reset the drive's record at the next rule version": DRIVE-LOCK was built so that a count change (a new window rule, a lost record) could NOT give the drive its 0.55 prior back. A reset at a version bump is exactly that, by intent. It is a decision to reverse the lock's purpose, not a fix.
> - **Already built:** the lock, the earn-back readiness, the override, and the what-if record (graded by the flat hour, #65).
> - **Enhancement (two parts, both yours to decide):**
>   1. **Let correctly graded what-if WINDOWS count for earn-back**, after E2 (#65) gives them the drive's own ladder and fees. Counted apart from real lessons, with their own row in the path table, and judged by the same bar (`compute_eligibility`: 30 trades over 5 days, 80% wins, average ≥ $0). A what-if window is a recorded price, not a model, so CLAUDE.md section 5's provenance rule allows it if labelled "what-if (not filled)".
>   2. **A new rule version for the drive** (if you change its rules) starts a new path, so its old record does not judge the new rule. That is the versioned learning record of E14 (#77); it keeps the old path's refusal for the old rule.
>   - Note: your OD7 (#7) may drop the drive instead, which makes this moot.
> - **Tests (named after the mistake):** `test_a_what_if_window_counted_as_a_real_lesson`, `test_a_new_drive_version_inherited_the_old_refusal`, `test_the_earn_back_counted_a_flat_one_hour_grade`.
> - **Live check:** the readiness line shows the what-if windows apart from real ones.
> - **Rollback:** a setting that keeps the readiness on real rows only.
> - **Touches:** shadow and learning (it can let the drive act again later, which is paper). · **Needs his word:** yes (it changes the DRIVE-LOCK rule).
> - **Depends on / order:** E2 (#65), E14 (#77), OD7 (#7). Linked: E9 (#72).

---

<a id="item-76"></a>

| **#76 · E13** · Desk row loss to key collisions not re-measured |
|:--|
| Type: V · Confidence: V |

**What you gave (detail)**

- **Gap:** 37% of desk what-if rows lost to key collisions before the attribution table; not re-measured
- **Evidence:** 8.8 item 11
- **Confidence:** V
- **Resolution:** Re-measure since the fix
- **Type:** V
- **Spec (your section 14):** E13 — row loss. Procedure: SELECT date, count(*) FROM signal_desk_silence WHERE code = 'fate:displaced' GROUP BY date since the attribution table went live; if > 5% of attempts, fix the key to (cycle, strategy, contract); otherwise close. Class: record.
- **Also in your text:**
  - Section 10, V6: E13 row-loss rate since the attribution table (how to close: shadow_prediction).

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:**
>   - **The key:** `shadow_prediction` is unique on `(cycle_at, occ_symbol)`, and the desk writes last. When the drive's what-if row (or a `macd_rsi` row) already holds that contract in that cycle, the desk's row is not written.
>   - **The attribution (F-19a, W2-RECORDS):** it records the displaced desk signal in `shadow_prediction_also` (never graded).
>   - **The reading fates (F10, wave 5, live 24 Nov):** they count each desk reading's fate per day in `signal_desk_silence` (`fate:*`).
>   - **The key was kept narrow on purpose** (CLAUDE.md W2-RECORDS): "a second graded row would count one trade twice".
> - **Measured (ledger, read only):**
>   - **`shadow_prediction_also`:** 54 displaced desk rows on 23 Nov and **140 on 24 Nov**, held by `opening_drive_confidence_refused` (and on 24 Nov also by `macd_rsi`).
>   - **24 Nov fates:** `row_written` 393, `displaced` 140, `duplicate_contract_in_cycle` 43, `no_contract:no_side_rows` 46. **The sum, 622, equals the day's 622 desk readings** (the wave-5 check holds).
>   - **So 140 of the 576 readings that reached a contract (24%) lost their graded row.**
>   - The desk's rows that were written that day: `mean_reversion_below_bar` 239, its mirror 138, `macd_cross` 8 and its mirror 8.
> - **Your text against the code:** agrees, and your test ("if > 5% of attempts, fix the key") is met: 24% on 24 Nov. One fact against a plain fix: the old 37% was measured before F-19a; this is the first clean re-measure.
> - **Already built:** the attribution table; the fates; the review's "also" line (it counts the day's rows of the ten `*_below_bar` signals).
> - **Enhancement:**
>   - **(a) Widen the key** to `(cycle_at, occ_symbol, strategy)`. This is a schema change (a table rebuild, like v24), and EVERY reader of `shadow_prediction` that pairs rows by contract and cycle must be reviewed so that rows of two strategies are never added together. The W2-RECORDS worry is about readers that pool across strategies. It is held from the shared Postgres until your word.
>   - **(b) Smaller:** keep the key, and let the desk pick its NEXT best contract when its first is held (the drive's what-if row picked it first). That changes which contract the desk records, not the table.
>   - My suggestion: (b) first, because it needs no migration. Measure the displaced share again after it.
> - **Tests (named after the mistake):** `test_a_desk_what_if_lost_its_row_to_a_drive_row_on_the_same_contract`, `test_two_strategies_rows_were_added_in_one_reader` (for (a)).
> - **Live check:** the daily `fate:displaced` count falls (140 on 24 Nov).
> - **Rollback:** (a) a migration back is not possible (the rows stay); (b) a code revert.
> - **Touches:** shadow and record (and a schema change for (a)). · **Needs his word:** yes; (a) also needs your word for the shared Postgres.
> - **Depends on / order:** none. Linked: V6 (#113), F10 (#89).

---

<a id="item-77"></a>

| **#77 · E14** · lessons.json judges today's rule on October records |
|:--|
| Type: FIX · Confidence: C · Linked: E2, E12 |

**What you gave (detail)**

- **Gap:** lessons.json judges today's rule on October records
- **Evidence:** 6.4
- **Confidence:** C
- **Resolution:** Version the learning record with the rule version (archive exists; use it)
- **Type:** FIX
- **Spec (your section 14):** E12 / E14 — drive earn-back and stale prior. Where: src/tbot/learning/earned.py:74, 108, 222-257, 277, 336-358; tier_promotion.py:98, 224-235, 508; ~/.trading-bot/lessons.json path_performance["opening_drive"]. Change: (a) path_performance keyed by (strategy, rule_version); a new rule version starts an empty record and the prior; (b) the earn-back readiness check counts ladder-graded what-if windows (E2) with signal = opening_drive as trades, with a flag counterfactual = true and a higher bar (n >= 60 windows instead of 30, same 80% / mean >= 0 rule, operator decision on the numbers); (c) the "drive lock" (earned.py:222-257) resets on a rule-version change. Tests: unit per branch. Live check: lessons.json has the version key; the readiness line in the review. Rollback: flag. Class: shadow.
- **Also in your text:**
  - Other rows or specs that name it: E12.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:**
>   - **The path records:** `lessons.json` holds the real-fill lessons and, in `calibration.path_performance`, one record per path. `earned_confidence` reads that record (`src/tbot/learning/earned.py`).
>   - **No reset on a rule change:** a path is keyed by its NAME, not by its rule version. When a strategy's rules change, its old lessons keep judging it.
>   - **One exception:** `promotion.fingerprint_of` (`src/tbot/learning/promotion.py`) hashes the config keys a path reads (`PATH_KEYS`, built from `opening_drive.py`, `signal_desk.py`, `conviction.py`, `decision.py`). It is used only inside the promotion module; it does not reach `long_term` (not in the four modules) or `earned_confidence`.
> - **Measured (`lessons.json`, read only):**
>
>   | Path | Windows | Wins | Lots | Lessons | Impaired |
>   |:--|--:|--:|--:|--:|--:|
>   | `opening_drive` | 31 | 10 | 49 | 66 | 7 |
>   | `long_term` | 14 | 8 | 22 | 39 | 17 |
>   | `mean_reversion` | 1 | 0 | 4 | 4 | 0 |
>   | `macd_rsi` | 1 | 1 | 1 | 1 | 0 |
>
>   - `judged_at_floor` holds the drive's mark (31 windows, 10 right; DRIVE-LOCK).
>   - The drive's 31 windows are from before 29 Oct, under the rules of that time. `long_term`'s 14 windows mix the overnight era (to 18 Nov) and the same-day era.
> - **Your text against the code:** agrees. One addition: `strategy_parameter_version` exists (it cuts the tuner's and the promotion gate's samples, #67) but the real-fill learning record does not use it.
> - **Already built:** the learning archive (wave 4): every version of `lessons.json` is kept, locked. The parameter-version table. The DRIVE-LOCK mark (it would need a rule for a new version, #75).
> - **Enhancement (your spec):**
>   - Tag each lesson with the strategy's parameter version at its entry, and let `calibrate` build one record per (path, version) beside the pooled one.
>   - `earned_confidence` reads the CURRENT version's record, and below the floor it reads the prior. The DRIVE-LOCK mark stays attached to the version that earned it: a new version does not inherit a refusal (#75), but the same version cannot shed it by a count change.
>   - The archive keeps every old file, so nothing is lost.
> - **Tests (named after the mistake):** `test_a_new_rule_version_was_judged_on_the_old_versions_lessons`, `test_a_count_change_within_one_version_reopened_the_drive`, `test_a_lesson_had_no_version`.
> - **Live check:** `/api/learning` shows a record per version; the boot line names the version each path is judged on.
> - **Rollback:** `calibrate` reads the pooled record again (one setting).
> - **Touches:** learning (the drive's gate; `long_term` has no confidence gate on its buys). · **Needs his word:** yes (it changes how the drive lock works).
> - **Depends on / order:** with E12 (#75). Linked: E4 (#67), E12 (#75).

---

<a id="item-78"></a>

| **#78 · E15** · Tuner reads one-hour grades |
|:--|
| Type: FIX · Confidence: C · Linked: C9, E2, E3, E12, E16 |

**What you gave (detail)**

- **Gap:** Tuner reads one-hour grades, so it tunes toward the wrong strategy
- **Evidence:** 5.10 item 15
- **Confidence:** C
- **Resolution:** Part of E2; tuner reads the re-graded rows only
- **Type:** FIX
- **Spec (your section 14):** E2 / E3 / E15 / E16 — re-grade everything with the real ladder, fees and fills. Where: src/tbot/learning/shadow.py:1651-1790 (resolve_due: 1-hour hold at the recorded bid), long_term_prediction grading (5.8), the tuner's reader (7e1896bc LEARN-3, VERIFY module). Change: resolve_due gains a grader parameter: flat_1h (now, kept for comparison) and strategy_ladder. strategy_ladder walks the recorded position_price_snapshot-style bids from entry forward (the option book snapshots per minute, parquet/option_book) and applies the strategy's own decide function (long_term_exits.decide for long_term rows; should_exit for the others) at each snapshot with the fill model (C9) and a fees table; stops when an exit fires or at the session-end rung. Both grades are stored (pnl_flat_1h, pnl_ladder, fees, grader_version). The tuner, the earned-confidence reader (E12) and the edge ledger read pnl_ladder only. A one-off script re-grades every row since 10 Nov and writes a comparison table (flat vs ladder, by strategy) into the review. Tests: unit on a synthetic bid path that hits the stop at minute 7 (flat grade shows a different number); a test that a row with no snapshot within 60 s of a decision is marked modelled not measured. Live check: review shows both columns; grader_version on every new row. Rollback: grader = flat_1h. Class: record (but it changes every learning input).
- **Also in your text:**
  - Other rows or specs that name it: E2, E3, E16.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Same build as #65 (E2); see there.**
> - **What E15 adds (measured, ledger, read only):**
>   - **The tuner has never proposed a value:** all 12 rows of `strategy_parameter_proposal` are `insufficient`.
>     - `signal_desk` keys: "only 0 independent trade(s); needs 20".
>     - `long_term_target_dte`: "only 4 independent trade(s); needs 20 (1 what-if row(s) had no filled entry order ...)".
>   - `strategy_parameter_proposal_history` has 10 rows, the newest from 16 Nov.
>   - **Shadow auto-promotion has never written a row** (`strategy_parameter_auto_promotion` is empty).
>   - So the wrong grade has not moved a setting yet. It would, the day a strategy reaches 20 windows.
> - **Your text against the code:** agrees on the mechanism. Two facts:
>   1. For `long_term`, the tuner reads only rows whose entry FILLED (LEARN-3), and the one-hour grade agrees with the real result in sign on 20 of 24 recent lots (#65).
>   2. The TRADE-LEARNING-LOOP entry also says the tuner has "no measured-target method" for most keys, so even a full sample returns "insufficient" for them today.
> - **Already built:** the 20-window floor, LEARN-3's filled-entry rule, the version cut, the dead zone, and the `insufficient` reasons with counts.
> - **Enhancement:** the tuner and shadow auto-promotion read `pnl_ladder` once #65 exists (one reader change each). Until then, nothing to do: they are below their floors.
> - **Tests (named after the mistake):** `test_the_tuner_read_the_flat_grade` (with #65).
> - **Needs his word:** yes, with #65.
> - **Linked:** E2 (#65), E16 (#79).

---

<a id="item-79"></a>

| **#79 · E16** · 'Refusals helped' is an artifact of the wrong grade |
|:--|
| Type: FIX · Confidence: H · Linked: C9, E2, E3, E12, E15 |

**What you gave (detail)**

- **Gap:** long_term_prediction grades (one-hour) say allowed picks lost -$671 and refused picks lost -$120: the "refusals helped" reading is an artifact of the wrong grade
- **Evidence:** 9.2
- **Confidence:** H
- **Resolution:** Part of E2
- **Type:** FIX
- **Spec (your section 14):** E2 / E3 / E15 / E16 — re-grade everything with the real ladder, fees and fills. Where: src/tbot/learning/shadow.py:1651-1790 (resolve_due: 1-hour hold at the recorded bid), long_term_prediction grading (5.8), the tuner's reader (7e1896bc LEARN-3, VERIFY module). Change: resolve_due gains a grader parameter: flat_1h (now, kept for comparison) and strategy_ladder. strategy_ladder walks the recorded position_price_snapshot-style bids from entry forward (the option book snapshots per minute, parquet/option_book) and applies the strategy's own decide function (long_term_exits.decide for long_term rows; should_exit for the others) at each snapshot with the fill model (C9) and a fees table; stops when an exit fires or at the session-end rung. Both grades are stored (pnl_flat_1h, pnl_ladder, fees, grader_version). The tuner, the earned-confidence reader (E12) and the edge ledger read pnl_ladder only. A one-off script re-grades every row since 10 Nov and writes a comparison table (flat vs ladder, by strategy) into the review. Tests: unit on a synthetic bid path that hits the stop at minute 7 (flat grade shows a different number); a test that a row with no snapshot within 60 s of a decision is marked modelled not measured. Live check: review shows both columns; grader_version on every new row. Rollback: grader = flat_1h. Class: record (but it changes every learning input).
- **Also in your text:**
  - Other rows or specs that name it: E2, E3, E15.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:** `long_term_prediction` holds one row per cycle with a `long_term` pick, allowed or refused (`risk_allowed`, `refusing_rule`), graded by the flat one-hour hold (#65).
>   - The allowed rows match the real lots (the real entries came from them).
>   - The refused rows exist only as grades: they were never bought.
> - **Measured (ledger, read only; 19 to 24 Nov):**
>
>   | Picks | Rows (graded) | Sum of the rows' grades | Mean per row | Independent windows | Net of the windows | Wins (windows) |
>   |:--|--:|--:|--:|--:|--:|--:|
>   | Allowed | 51 (50) | +$1,543 | +$30.86 | 13 | **-$846** | 4 |
>   | Refused | 1,057 (1,044) | -$11,377 | -$10.90 | 24 | **-$235** | 12 |
>
>   - **By rows the allowed picks did far better; by independent windows they did worse.** The window sweep keeps the first row of each hour and drops the rest, so with few windows the answer depends on which rows it keeps (DR-MONEY measured the same fragility).
>   - For the allowed picks there is a better measure than the grade: **the real lots, -$285.28 after fees on 25 lots** (#26).
> - **Your text against the code:** agrees that the "refusals helped" reading is an artifact. The numbers above add a second reason: it flips sign with the counting method, so it is not evidence in either direction.
> - **Already built:** the rows, the window sweep in the readers, and the real post-mortems of the allowed lots.
> - **Enhancement:**
>   - With #65 (the ladder grade), compare allowed and refused picks only on ladder-graded WINDOWS, and for the allowed ones show the real lots beside their grade.
>   - Show both counts (rows and windows) in any report that uses this table, with n and SE (#70), so a sign that flips between them is seen at once.
>   - Do not use the comparison to judge a rule until each side has 30 windows (the refused side has 24, the allowed 13).
> - **Tests (named after the mistake):** `test_a_rows_count_and_a_windows_count_gave_opposite_signs_and_the_report_showed_one`, `test_an_allowed_pick_was_graded_while_its_real_lot_existed`.
> - **Live check:** the review's allowed/refused table with both counts.
> - **Rollback:** display only.
> - **Touches:** record. · **Needs his word:** yes, with #65.
> - **Depends on / order:** #65, #70. Linked: E2 (#65), C6 (#42).

## F. Shadow strategies (four strategies; one trades, three produce nothing)

---

<a id="item-80"></a>

| **#80 · F1** · signal_desk can never clear the 0.33 acting bar |
|:--|
| Type: FIX · Confidence: C |

**What you gave (detail)**

- **Gap:** signal_desk can never clear the 0.33 acting bar: chart cap 0.264, contract score bounded at 0.276
- **Evidence:** 8.3
- **Confidence:** C
- **Resolution:** Raise the chart cap to >= 0.40, or lower the shadow acting bar to 0.20
- **Type:** FIX
- **Spec (your section 14):** F1 — desk cannot clear. Where: src/compute/conviction.py:144-173 (effective chart cap = min(0.35, 0.80 x acting threshold) = 0.264), app.py:10281-10312, signal_desk.py:365-368, 469-488. Change: setting signal_desk_chart_cap_factor default 0.80 (no change); on paper set 1.25 so the effective cap = min(0.35, 0.4125) = 0.35 > 0.33; or lower learning_act_threshold for the desk alone via signal_desk_act_threshold = 0.20. Pick one (operator); the first keeps the global threshold intact. Tests: unit: a chart-carried reading of 0.34 clears. Live check: first fate:cleared_* rows ever. Rollback: 0.80. Class: shadow (the tier gate still blocks orders).
- **Also in your text:**
  - Section 9, this week, step 9: F1/F2/F5/F7/F9/F10: unblock the three shadow strategies so they produce correctly graded evidence
  - Other rows or specs that name it: F3.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:**
>   - **The cap:** `src/tbot/compute/conviction.py:102` `CHART_CAP_RATIO = 0.80`, and `effective_chart_cap` caps a chart-carried reading at 0.80 × the acting threshold (0.33 → **0.264**) whenever an order can reach a venue (not `dry_run`; paper counts). Its docstring: "Strictly below 1.0 is the whole content of it ... the chart cannot open a position on its own until the readiness gate has promoted it", with "1 of 42 indicator rules surviving over 4,626 five-minute bars" as the measurement behind it.
>   - **The contract score:** it multiplies the reading by flow, data quality and other factors (about half), so the desk's best contract score stays under the bar (DESK-SHADOW-BAR: 0 of 164 desk rows reached a contract on 18 Nov at 0.33).
>   - **The what-if bar (18 Nov):** a shadow bar of 0.08 records what-if rows `<tag>_below_bar`, counterfactual, excluded from every learner.
> - **Measured (ledger, read only):**
>   - **The desk's OWN signals** (`conviction`, `momentum`, `mean_reversion`, `macd_cross`, `negative_gamma` and their mirrors) have written **5 rows ever**, all `mean_reversion`, the last on 18 Sep 2026.
>   - **Its what-if rows** on 24 Nov: 393 written (`mean_reversion_below_bar` 239, its mirror 138, `macd_cross` 8 + 8), with about 5 independent windows a day (DESK-SHADOW-BAR).
> - **Your text against the code:** agrees: it can never clear. Two facts to weigh:
>   1. The cap is under the bar BY DESIGN, so the chart alone cannot open a position (a measured rule: the chart is a tiebreaker). Raising the factor to 1.25 removes that guarantee for every strategy that reads the cap, not only the desk.
>   2. The desk is already measured at a lower bar: its what-if rows. What they lack is standing: no learner counts them, and they are graded by the flat hour (#65).
> - **Already built:** the shadow bar and its what-if rows; the reading fates (F10); the tier gate (a shadow desk cannot order whatever its score).
> - **Enhancement (choose one):**
>   - **(a) Your second option, narrower:** a desk-only acting threshold for SHADOW mode (`signal_desk_shadow_act_threshold_counts`, i.e. the 0.08 bar), whose rows count as the desk's own record (signal names without `_below_bar`) while `signal_desk_mode` is `shadow`. The cap and the global 0.33 stay as they are. Orders stay impossible (tier gate).
>   - **(b) Your first option:** `signal_desk_chart_cap_factor` 1.25 (desk only, never the shared constant). It lets a chart-only reading clear 0.33 for the desk.
>   - My suggestion is (a): it changes only what is COUNTED, not the cap's guarantee, and it waits for the ladder grade (#65), so the desk is judged on its own exits.
> - **Tests (named after the mistake):** `test_a_chart_only_reading_cleared_the_shared_bar`, `test_a_desk_shadow_row_reached_an_order`, `test_the_desk_was_counted_on_the_flat_one_hour_grade`.
> - **Live check:** the desk's own rows appear (`signal_desk` in tier promotion); the fates show `cleared_*` for the first time.
> - **Rollback:** the setting off.
> - **Touches:** shadow and learning. · **Needs his word:** yes (a shadow change on your list).
> - **Depends on / order:** E2 (#65). Linked: F2 (#81), F3 (#82), F4 (#83).

---

<a id="item-81"></a>

| **#81 · F2** · The chart has no 'down' leg |
|:--|
| Type: FIX · Confidence: C |

**What you gave (detail)**

- **Gap:** The chart has no "down" leg: conviction, momentum, negative_gamma can only say "up"
- **Evidence:** 8.8 item 2
- **Confidence:** C
- **Resolution:** Give Regime.direction a down branch (FALLING + OVERSOLD)
- **Type:** FIX
- **Spec (your section 14):** F2 — no down leg. Where: src/compute/regime.py:138-142 (Regime.direction: "up" only when RISING and OVERBOUGHT). Change: return "down" when momentum is FALLING and the chart is OVERSOLD (mirror), else "unclear". Every caller that assumed only up/unclear must be checked (lab_signals.py:125-198, 201-231, 378-400; marketview.py:291-369). Tests: unit on a synthetic falling chart; a regression test that the structural reading can now be "down". Live check: signal_reading rows with direction down from conviction. Rollback: flag regime_down_leg_enabled. Class: shadow.
- **Also in your text:**
  - Section 9, this week, step 9: F1/F2/F5/F7/F9/F10: unblock the three shadow strategies so they produce correctly graded evidence
  - Other rows or specs that name it: F3.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:** `Regime.direction` (`src/tbot/compute/regime.py`, the `direction` property) returns "up" only for rising momentum with an overbought RSI, otherwise "unclear". **The down leg was REMOVED on purpose**, and its docstring says why:
>   - **The study:** the only rule that cleared its interval was "RSI > 70, 5m": 67.3% up over 52 independent observations against a 48.7% base. It did not survive out of sample.
>   - **The oversold side:** the row that justified "down" (RSI < 25: a 40% up-rate) used OVERLAPPING windows (n = 140), the sample the method discards. The method's own oversold row says the opposite: 56.0% up over 50 independent observations. So "down" was a direction the measurement contradicted.
>   - **The cost, written there:** `structural_reading` and `chart_only_reading` are "structurally long-only"; a down view has one route (a bearish news cluster), and the news is off on paper.
> - **Your text against the code:** **the code disagrees with your fix on evidence.** "Give Regime.direction a down branch (FALLING + OVERSOLD)" is exactly the rule that was removed because its only support was an overlapping-window sample, while the independent sample points UP after oversold (56.0% against 48.7%). Re-adding it brings back a direction the bot's own measurement contradicts. That the desk is "long-only" is a real cost, and the docstring names it; your remedy is the one the evidence ruled out.
> - **Already built:** the long-only chart; the inverted mirrors (`*_inverted`), which turn every desk reading into its opposite (the desk's down views exist as mirrors); `factor()` still penalises a down view against an oversold, falling chart.
> - **Enhancement:**
>   - **Not the FALLING + OVERSOLD leg.** If a down leg is wanted, the candidate with SOME support is the mirror of the one surviving rule: falling momentum with an RSI under 30 continuing LOWER, as a NEW hypothesis.
>   - Measure it first on the 8-year tape with independent windows, out of sample (the dead-family ledger: `price_bar_regime_classifiers`, so it needs a `stated_reason`).
>   - Only if it clears its interval out of sample, add it as a desk book (as the up rule is "a book and not a change to the desk"). Never as a change to `Regime.direction`, which every chart reader shares.
> - **Tests (named after the mistake):** existing tests of the long-only chart; new only with a book: `test_the_down_book_was_measured_on_overlapping_windows`.
> - **Live check:** none until a book exists.
> - **Rollback:** none.
> - **Touches:** research only. · **Needs his word:** yes, if a book is built.
> - **Depends on / order:** none. Linked: F1 (#80), F3 (#82), A12 (#23).

---

<a id="item-82"></a>

| **#82 · F3** · Three of five desk signals share one trigger |
|:--|
| Type: FIX · Confidence: C · Linked: F1, F2 |

**What you gave (detail)**

- **Gap:** Three of five desk signals share one trigger (RSI >= 70 + rising histogram)
- **Evidence:** 8.8 item 3
- **Confidence:** C
- **Resolution:** Drop two or make them distinct
- **Type:** FIX
- **Spec (your section 14):** F3 — shared trigger. Where: lab_signals.py:201-231 (momentum), 378-400 (negative_gamma -> momentum), conviction's chart path. Change: no code; after F1/F2 produce rows, the edge ledger will show whether the three are one signal; if their readings are identical on > 95% of cycles over 30 sessions, retire two. Class: shadow.
- **Also in your text:** none.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:** `src/tbot/shadow_learning/research/lab_signals.py`.
>   - `momentum` is "The chart alone, with momentum and extension agreeing": it fires only on `Regime.direction` "up" (rising AND overbought).
>   - `negative_gamma` falls back to the momentum reading (your lines 378-400).
>   - `conviction`'s chart path reads the same `Regime.direction`.
>   - So all three fire on one trigger: RSI over 70 with a rising chart.
> - **Measured (ledger, read only; `signal_desk_decision_features`, 19 to 24 Nov, 976 desk cycles; directional readings only):**
>
>   | Signal | Up | Down |
>   |:--|--:|--:|
>   | `conviction` | 13 | 0 |
>   | `momentum` | 13 | 0 |
>   | `macd_cross` | 55 | 61 |
>   | `mean_reversion` | 731 | 219 |
>   | `negative_gamma` | 0 | 0 |
>
>   - **`conviction` and `momentum` read in exactly the same 13 cycles, all "up", all on ONE day.** So for those two the overlap is total (13 of 13). `negative_gamma` gave no directional reading at all.
>   - (Each signal's `_inverted` mirror reads the same cycles the other way.)
> - **Your text against the code:** agrees. The record shows it more strongly than "share one trigger": over 4 sessions, two of them are one signal (13 of 13), and the third never spoke.
> - **Already built:** the decision-feature record per signal and cycle; the reading fates (F10).
> - **Enhancement (your spec, sooner):**
>   - Your rule ("identical on over 95% of cycles over 30 sessions, retire two") can be applied to the record as it grows. The review can print the overlap per pair of signals per day from `signal_desk_decision_features` (read only).
>   - With 13 of 13 in 4 sessions, it is already "identical" but on one day (noisy). Keep both until 30 sessions, then retire one if the overlap holds.
>   - `negative_gamma` needs its own check first: why it never gives a direction (a missing gamma regime, or the fallback never firing). That is a defect to trace, not a retirement.
> - **Tests (named after the mistake):** `test_the_review_hid_that_two_desk_signals_were_one`, `test_negative_gamma_never_read_a_direction` (the trace).
> - **Live check:** the review's per-pair overlap line.
> - **Rollback:** display only.
> - **Touches:** shadow and record. · **Needs his word:** yes, on your list (the review line); a retirement is a shadow change.
> - **Depends on / order:** none. Linked: F1 (#80), F2 (#81).

---

<a id="item-83"></a>

| **#83 · F4** · mean_reversion 45/55 is always on; mirror beats plain |
|:--|
| Type: FIX / ARM · Confidence: C · Linked: E10 |

**What you gave (detail)**

- **Gap:** mean_reversion at RSI 45/55 is almost always on; plain -$385 (17 windows), mirror +$299 (12): the strategy is the inverse of itself
- **Evidence:** 9.3
- **Confidence:** C
- **Resolution:** Revert bands to 30/70. If the mirror keeps beating plain after 30 windows, that is a trend signal: register it as one
- **Type:** FIX / ARM
- **Spec (your section 14):** F4 — mean-reversion bands. Part of E10 (desk rows back to 30/70). Then F4's second half is an ARM: signal_desk@mr_mirror_as_trend registers the mirror as its own signal name so it stops being a counterfactual. Where: src/storage/shadow.py:203-209, 227-228 (counterfactual names). Class: shadow.
- **Also in your text:** none.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:**
>   - **The signal:** `mean_reversion` in `src/tbot/shadow_learning/research/lab_signals.py` reads the chart RSI against `signal_desk_mean_reversion_rsi_low` / `_high`. The live rows are 45 and 55 (defaults 30 and 70; your 18 Nov "lenient" rows, #73).
>   - **The mirror:** the desk also writes the `_inverted` mirror (the opposite bet on the same contract).
> - **Measured (ledger, read only):**
>   - **How often it is on:** `mean_reversion` gave a direction on **950 of 976 desk cycles** from 19 to 24 Nov (731 up, 219 down): "almost always on" is right.
>   - **Its what-if rows, 19 to 24 Nov, by independent one-hour windows (flat one-hour grade, before fees):**
>
>     | Stream | Rows | Windows | Wins | Net |
>     |:--|--:|--:|--:|--:|
>     | plain (`mean_reversion_below_bar`) | 438 | 20 | 4 | **-$393** |
>     | mirror (`..._inverted_below_bar`) | 181 | 15 | 7 | **+$237** |
>
>   - Your text (-$385 on 17 windows, +$299 on 12) is the same picture one day earlier. Under 30 windows each: noisy.
> - **Your text against the code:** agrees. One fact to keep in view: the two streams are not independent bets. The mirror is the plain bet turned over on the same cycles, so "the mirror beats the plain" and "the plain loses" are one finding, not two.
> - **Already built:** the mirror rows; F13 of wave 5 (the review prints plain and mirror apart, with no pooled figure); the reading fates.
> - **Enhancement (your spec):**
>   1. Revert the bands to 30 / 70 with E10 (#73). Then the signal fires only at real extremes, so most of the 950 readings stop.
>   2. Your ARM: register the mirror as a signal of its own (`signal_desk@mr_mirror_as_trend`) so it stops being a counterfactual (your spec: `storage/shadow.py:203-209, 227-228`, the counterfactual names).
>      - Since the mirror of "buy the dip at RSI 45" is "follow the move", it is a trend signal, close to the dead family `direction_filters_on_tape`, so it needs a `stated_reason`.
>      - Judge it at 30 windows on the ladder grade (#65).
> - **Tests (named after the mistake):** `test_the_mirror_stream_was_counted_as_an_independent_second_finding`, `test_mean_reversion_fired_on_most_cycles_at_the_default_bands` (it should not).
> - **Live check:** the desk's `mean_reversion` readings per day fall after the revert.
> - **Rollback:** the rows back to 45 / 55.
> - **Touches:** shadow only. · **Needs his word:** yes, row by row (#73), and for the new signal.
> - **Depends on / order:** E10 (#73), E2 (#65). Linked: F1 (#80), F3 (#82).

---

<a id="item-84"></a>

| **#84 · F5** · macd_rsi R6 uses the global $12 tier |
|:--|
| Type: FIX · Confidence: C |

**What you gave (detail)**

- **Gap:** macd_rsi R6 uses the global $12 tier: 3-cent spread cap, 16 of 30 signals no-contract
- **Evidence:** 7.2
- **Confidence:** C
- **Resolution:** R6 reads the strategy's own $30 target
- **Type:** FIX
- **Spec (your section 14):** F5 — macd_rsi R6 tier. Where: risk/cost_gate.py:245-300 (quick-profit tier max($12, 4%)); docs/macd-rsi.md 3.6 documents the $12 choice as deliberate. Change: the cost gate takes the strategy's own target when the strategy declares one (macd_rsi_take_profit_dollars = 30): target = min(ladder +50%, max(own_target, 4% x price x 100)). Setting cost_gate_use_strategy_target default False (no change), True on paper for shadow strategies. Tests: unit: a 7-cent spread passes at $30 and fails at $12. Live check: macd_rsi_bar.best_outcome distribution shifts from no-contract to proposed. Rollback: False. Class: shadow.
- **Also in your text:**
  - Section 9, this week, step 9: F1/F2/F5/F7/F9/F10: unblock the three shadow strategies so they produce correctly graded evidence
  - Other rows or specs that name it: A5, A7.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:**
>   - **The cost gate:** `tbot.risk.cost_gate` refuses a contract whose friction exceeds a quarter of the target (multiple 4). It tests the SMALLEST of the stated target, the ladder's +50% and the $12 quick-profit tier (`quick_profit_dollars` 12.0, `config.py:533`), so the ceiling is **$3.00 a contract** for every shadow strategy. `macd_rsi`'s own take-profit is `macd_rsi_take_profit_dollars` 30.0 (`config.py:1779`), but R6 does not read it.
>   - **`docs/macd-rsi.md` section 3.6** records the $12 choice as deliberate.
> - **Measured (`macd_rsi_bar`, the furthest outcome of each signal bar ever, read only):**
>   - **30 signals:** `no-contract` 16, blocked by the capability level 10 (L2 6, L3 4), `proposed` 2, `filled` 1, dropped for age 1.
>   - **The three of 24 Nov** were all "0 left after the cost gate": the cheapest candidates had friction of **$7.00, $4.00 and $5.00** against the $3.00 the gate admits. With the $30 target the ceiling is $7.50, and all three would have passed.
>   - **A second defect, found here:** two of 23 Nov's `no-contract` rows say "the put signal's bar closed 302s ago" and "301s ago; a signal older than one bar (300s) is dropped". They missed by 1 to 2 seconds, so the cycle read the signal just after the one-bar limit (the cycle clock against the bar's close; the host clock ran about 8 s fast that day, CLAUDE.md HOST-CLOCK).
> - **Your text against the code:** agrees: 16 of 30 is right, and the 24 Nov cases are exactly your mechanism.
> - **Already built:** the strategy's own $30 target; the cost gate; the bar record with the gate's own reason ("candidates if lifted alone").
> - **Enhancement:**
>   1. **Your spec:** the cost gate takes the strategy's own target when the strategy declares one (`cost_gate_use_strategy_target`, default False, True on paper for shadow strategies only). `long_term` already has its own R6 line (15% / 4), so this changes only `macd_rsi` and the desk's what-ifs.
>   2. **The age drop (new):** compare the signal's age with the one-bar limit plus a small allowance (5 s), or read it at the bar's own close time rather than at the cycle clock. A signal 302 s old on a 300 s bar is one bar old in fact.
> - **Tests (named after the mistake):** `test_a_30_dollar_target_was_gated_against_the_12_dollar_tier`, `test_a_signal_two_seconds_past_its_bar_was_dropped`.
> - **Live check:** `macd_rsi_bar.best_outcome` moves from `no-contract` to `proposed` on such bars.
> - **Rollback:** the setting False; the allowance 0.
> - **Touches:** shadow only (`macd_rsi_mode` shadow). · **Needs his word:** yes (shadow changes; `docs/macd-rsi.md` records the $12 tier as a deliberate choice).
> - **Depends on / order:** none. Linked: F7 (#86), F13 (#92).

---

<a id="item-85"></a>

| **#85 · F6** · macd_rsi indicator exit never helps a loser |
|:--|
| Type: ARM · Confidence: C |

**What you gave (detail)**

- **Gap:** macd_rsi indicator exit never helps a loser
- **Evidence:** 7.3
- **Confidence:** C
- **Resolution:** Allow the indicator exit below price paid (it is a stop by another name)
- **Type:** ARM
- **Spec (your section 14):** F6 — indicator exit below paid (ARM). Where: macd_rsi.py:692-745 (only on a fresh bid above the price paid). Change: setting macd_rsi_indicator_exit_below_paid default False; arm sets True. Tests: unit. Class: shadow.
- **Also in your text:** none.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:** the profit gate is NOT in `shadow_learning/compute/macd_rsi.py:692-745`. `exit_reading` (line 692) only reads the chart and says "fired" or not. The gate "sell only above the price paid" is the `MACD_RSI` rung of `should_exit`, `src/tbot/risk/exits.py:2557-2569`: it sells only when the gain on a fresh printed bid is strictly above zero (`mr_gain > 0.0`). Rung order: STOP and GIVEBACK come before it, TRAIL, TREND and THETA after it (`exits.py:2288-2290`).
> - **Measured (ledger, read-only, 24 Nov 2026):** `macd_rsi` has 1 real fill ever (28 Oct 2026, 14:15 UTC) and 0 sales by `macd_rsi_exit`. It has 7 graded what-if rows ever (28 Oct to 24 Nov): 3 wins, 4 losses, +$236.00 before fees. `macd_rsi_mode` is `shadow`, so no real lot exists for the rung to act on.
> - **Your text against the code:** "never helps a loser" is true by design: the code comment (`exits.py:2553-2556`) says a reversal read on a lot that is not in profit "is the stop's and the clock's". Your spec points at the wrong file; the new switch would be read in `exits.py`, not in `macd_rsi.py`.
> - **What the change would and would not touch:** the what-if rows are graded by `resolve_due` at a fixed hold, not by the exit ladder. So this switch changes NO shadow row and no number on the Shadow tab. It acts only on (a) a real `macd_rsi` lot (none while the mode is `shadow`) and (b) the rule loop's replay of a `macd_rsi` rule, which already passes the verdict to `should_exit` (`shadow_learning/rules/research/replay.py:582-590`, `:945`).
> - **Already built:** the chart verdict, the fresh-bid test, the per-lot "closed after the fill" test, the prod pin (`macd_rsi_indicator_exit_enabled` False on prod, `config.py:3235`).
> - **Enhancement (as an arm, not a live change):** one new field on `ExitRules`, `macd_rsi_exit_below_paid` (default False), read only in the `MACD_RSI` rung: when True the `mr_gain > 0.0` test is dropped, so a fired verdict on a fresh printed bid sells at any gain or loss. Built through `exit_rules_from_config` and the live builder in `app.py` together (the drift test holds them equal). Then a rule-loop arm `macd_rsi@exit_below_paid`, one field from `macd_rsi@base`. That needs the field in the rule vocabulary (a new vocabulary version, a trial), a `stated_reason` (both "every MACD/RSI threshold form" and "exit tuning on the current entries" are dead families), and its own pre-registration.
> - **Power, said plainly:** `macd_rsi@base` sees about 23 signal bars in 22 sessions. An arm that differs only on losing lots that turn while held changes a few lots a month. 30 paired sessions with a changed lot is more than a year away. Expect "insufficient" through 2027.
> - **Tests (named after the mistake):** `test_the_indicator_exit_sold_below_paid_with_the_switch_off`; `test_the_below_paid_switch_reached_a_lot_of_another_strategy`; `test_the_below_paid_switch_sold_off_a_stale_or_modelled_bid`; `test_the_prod_profile_ran_the_below_paid_exit`; `test_the_live_and_the_replay_exit_rules_disagreed_on_the_below_paid_field`.
> - **Live check:** none possible while `macd_rsi_mode` is `shadow`. In the loop: the arm's lot table shows a `macd_rsi_exit` sale with a negative gain only on lots where the verdict fired.
> - **Rollback:** the switch false (a settings row), or retire the arm.
> - **Touches / needs his word:** `exits.py` is bot-loaded (the shared ladder of every strategy that is not `long_term`), so the field and its default go on his list (his 22 Nov rule). The arm itself is shadow research; its registration is his command.
> - **Depends on / order:** after the rule loop runs nightly (the LaunchAgent, his action) and after the first registration. Pairs with F13 (#92) and F5 (#84); E2 (#65) if it changes `macd_rsi`'s entries.

---

<a id="item-86"></a>

| **#86 · F7** · macd_rsi shadow caps are dead |
|:--|
| Type: FIX · Confidence: C |

**What you gave (detail)**

- **Gap:** macd_rsi shadow caps are dead: one signal re-proposed every cycle inside its 300 s
- **Evidence:** 7.1
- **Confidence:** C
- **Resolution:** Caps read the shadow log, not only real fills
- **Type:** FIX
- **Spec (your section 14):** F7 — dead shadow caps. Where: app.py:9303-9333 (caps read a log only real fills write). Change: in shadow mode, the fill log also records proposed rows for cap purposes (same key), so 15 fires/day, one open position and the cool-off bind in shadow. Tests: unit. Class: shadow.
- **Also in your text:**
  - Section 9, this week, step 9: F1/F2/F5/F7/F9/F10: unblock the three shadow strategies so they produce correctly graded evidence

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:** `app.py:9303-9333` is `_note_macd_rsi`, the ledger hook that feeds `MacdRsiLog` (`shadow_learning/storage/macd_rsi_log.py`). It writes only on a real FILL (`order.fills`). The gates that read the log are in `_macd_rsi_intents`, `app.py:8794-8808`: "this signal was already taken" (`has_taken`), the fires cap (`fires_on`), one open MACD/RSI position (`open_position`, read from the real portfolio), and the cool-off after a sale (`last_sale_at`). In `shadow` mode no order goes out, so no fill reaches the log, and all four gates pass on every cycle.
> - **Measured (ledger, read-only, 24 Nov 2026):** a signal is the newest closed five-minute bar, so it stays live for 300 s (a signal older than one bar is dropped). On 24 Nov two signals made four graded what-if rows:
>   - The bar of 10:45 ET (closed 10:50) was proposed at 10:53:07 (`TSLA261211C00430000`, -$64) and again at 10:54:07 on another contract (`TSLA261202C00420000`, -$31).
>   - The bar of 11:20 ET (closed 11:25) was proposed at 11:25:14 and again at 11:28:14 on the same contract (`TSLA261204C00400000`, +$150 and +$180).
>   - So 4 rows (+$235.00 before fees) record 2 decisions. With only "already taken" applied: 2 rows (-$64 + $150 = +$86). With all four caps applied as the live strategy would (one position at a time against the one-hour what-if hold): the 11:25 signal is blocked by the 10:53 lot (open to 11:53), so 1 row, -$64.
>   - All of `macd_rsi`'s record: 7 graded rows ever (3 win, 4 loss, +$236.00), 1 real fill (28 Oct 2026).
> - **Your text against the code:** confirmed. Today's live shadow rows also make two caps moot: `macd_rsi_cooloff_min` is 0 and `macd_rsi_max_fires_per_day` is 15 (the shadow rows of 18 Nov 2026, `ACKNOWLEDGED_SHADOW_ROWS`). The two gates that bite are "already taken" and "one open position".
> - **Already built:** the signal key (`decision.signal_key`), the log's durable file and its seed from the ledger, and the "older than one bar" drop.
> - **Enhancement:**
>   - A shadow half of the log: `MacdRsiLog.note_shadow_entry(day, signal_key, occ, cycle_at, resolve_after)`, kept in its own fields and never mixed with the real lots.
>   - It is written after the tick, in `_record_shadow_loop`, only for a `macd_rsi` candidate whose shadow row was WRITTEN by `shadow_loop.record_forward_cycle` with `risk_allowed` true. A refused real order fills nothing and is not taken, so a refused row is not taken either.
>   - While `macd_rsi_mode` is not `act`, `has_taken` and `fires_on` read real and shadow entries; `open_position` also counts a shadow lot whose `resolve_after` is still ahead; the cool-off starts at that lot's `resolve_after`.
>   - In `act` mode only the real fields count, as today.
> - **Tests (named after the mistake):**
>   - `test_one_macd_rsi_signal_was_recorded_as_two_what_if_trades`;
>   - `test_a_second_signal_was_recorded_while_the_first_what_if_lot_was_still_open`;
>   - `test_a_refused_what_if_row_was_counted_as_taken`;
>   - `test_a_shadow_entry_reached_the_real_lot_count_in_act_mode`;
>   - `test_the_shadow_cap_state_did_not_survive_a_restart`;
>   - `test_the_shadow_cap_changed_a_long_term_or_drive_decision`.
> - **Live check:** after the restart, on a day with a signal, `SELECT cycle_at, occ_symbol FROM shadow_prediction WHERE signal='macd_rsi' AND market_date='<day>'` holds one row per signal bar, and `macd_rsi_bar.outcome` of each later cycle in that bar reads `blocked:this signal was already taken`.
> - **Rollback:** no setting today. Give it one row to set, `macd_rsi_shadow_caps_enabled` false (paper only, pinned off on prod with the rest of `macd_rsi`).
> - **Said plainly:** this lowers the `macd_rsi` shadow count (4 rows to 1 or 2 on 24 Nov). That is the honest count. The what-if record before the restart that loads it keeps its duplicates; a reader must treat that restart as a break (no learner acts on `macd_rsi` today).
> - **Touches / needs his word:** `app.py` and `macd_rsi_log.py` are bot-loaded. It is a shadow-only change with no paper key, but under his 22 Nov rule it still goes on his list.
> - **Depends on / order:** none. It goes in the same build as F1, F2, F5, F9 and F10 (his section 9, step 9). Pairs with E2 (#65): the "open" window here is the one-hour what-if hold, not the live exit.

---

<a id="item-87"></a>

| **#87 · F8** · opening_drive ladder is lopsided |
|:--|
| Type: ARM · Confidence: C |

**What you gave (detail)**

- **Gap:** opening_drive ladder is lopsided (+$12 or 4% vs -25%): needs 68-81% wins
- **Evidence:** 6.8 item 5
- **Confidence:** C
- **Resolution:** Symmetric ladder (-12% / +12%) as an arm
- **Type:** ARM
- **Spec (your section 14):** F8 — drive ladder symmetry (ARM). Where: shared ladder exits.py:2125 rungs 5-7 (TARGET +50%, QUICK_PROFIT max($12, 4%), STOP -25%). Change: arm opening_drive@sym12 with QUICK_PROFIT = +12% and STOP = -12% via two settings scoped to the arm. Tests: unit. Class: shadow.
- **Also in your text:** none.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:** the shared ladder `should_exit` (`src/tbot/risk/exits.py`, defined at line 2125 in this build). The rungs your spec names: TARGET (+50%, read on the MARK), QUICK_PROFIT (`max($12, 4% of the price paid)` a contract, on a fresh printed bid), STOP (`stop_fraction` 0.25, on the bid; `config.py:721`).
> - **Your arithmetic, checked:** with a stop of 25% and a $12 take-profit, the break-even win rate before costs is 25P / (25P + 12), where P is the premium in dollars. At P = $1.00 it is 67.6%; at P = $2.00 it is 80.6%. So "68-81%" is the band for premiums of $1.00 to $2.00. The spread and fees push it higher.
> - **What "symmetric" buys, said plainly:** +12% / -12% has a break-even near 50% only before costs. TARGET reads the mark but sells at the bid, so a +12% mark sells for less than +12%; the stop sells at the bid less a concession, and often after an overshoot. The real break-even is above 50%. How far above depends on the spread share of each contract (not measured here).
> - **Two blockers in the rule loop (code at `20529576`):**
>   - **The arm cannot be written today.** In the rule vocabulary the target grid is `base, 0.05, 0.10, 0.15, 0.20, 0.25, 0.30, 0.40, 0.50` (`rules/vocabulary.py:137`), so 0.12 is refused. A fractional target sets `target_fraction` and leaves the $12 quick-profit tier ON (`rules/interpret.py:878-880`). For a $3.00 premium the tier ($12 = +4%) would sell long before +12%, so the arm would not be symmetric. It needs a new vocabulary version (a 0.12 grid value, and a field that turns the tier off while keeping a target); a new vocabulary version counts as a trial.
>   - **R6 changes the entries too.** The replay hands the rule's target to the intent (`rules/research/replay.py:839-844`), and R6 refuses a contract whose round-trip friction is above target / multiple (multiple 4). At +12% that is 3% of the premium: on a $1.00 contract, $3.00 of friction. A typical round trip (spread plus about $0.12 of fees) is more than that. So the arm would buy far fewer, and different, contracts than its control. The comparison would then measure the entry filter, not the exit. To test the exit alone, the arm must keep the control's R6 target (a replay change) and say so.
> - **Other limits:** the drive's what-if rows are graded at a flat one-hour hold at the bid (`resolve_due`), not through the ladder, so the Shadow tab cannot show this arm. Only the rule loop's replay can. "Exit tuning on the current entries" is a dead family: the arm needs a `stated_reason`. It differs from `opening_drive@base` in two fields (the stop and the target), so the one-field rule of the arms reader (`research/od_arms.py`) refuses it: it needs its own pre-registration, or two one-field arms.
> - **Already built:** `exit.stop_fraction` (bounds 0.10 to 0.50) and the target rung in the rule file; the replay of `opening_drive@base` through `should_exit`.
> - **Enhancement (an arm, shadow only):**
>   1. Vocabulary 5: `target` gains 0.12 and the exit block gains `quick_profit: off|base`.
>   2. A replay switch that keeps the control's R6 target for an exit-only arm.
>   3. The seed `opening_drive@sym12` with `stop_fraction` 0.12, `target` 0.12, `quick_profit` off and a stated reason.
>   4. A pre-registration that names the two fields as one idea, K, the looks and the kill rule (the pattern of `docs/research/opening-drive-arms-preregistration-2026-11-22.md`).
> - **Power:** about 1.5 independent drive windows a session. 30 paired sessions is about 6 weeks after registration, if the loop runs every night.
> - **Tests (named after the mistake):** `test_a_fractional_target_left_the_quick_profit_tier_on`; `test_an_exit_arm_changed_which_contracts_r6_admitted`; `test_a_v4_file_used_the_v5_quick_profit_field`; `test_a_registered_rule_hash_changed_after_vocabulary_5`.
> - **Live check:** none on paper. In the loop: the arm's lots and its control's lots are the same contracts at the same minutes, and only their exits differ.
> - **Rollback:** retire the arm. The vocabulary change is code (revert it).
> - **Touches / needs his word:** nothing the bot loads (the rules package is not imported by the bot). The pre-registration and the registration are his word and his command.
> - **Depends on / order:** the nightly loop running (his LaunchAgent) and the registration step of wave 5. It is cheaper to test F8 together with E2 (#65), which changes how what-ifs are graded.

---

<a id="item-88"></a>

| **#88 · F9** · Drive re-fire limits inert in shadow |
|:--|
| Type: FIX · Confidence: C · Linked: E9 |

**What you gave (detail)**

- **Gap:** Drive re-fire limits inert in shadow
- **Evidence:** 6.8 item 1
- **Confidence:** C
- **Resolution:** Enforce in shadow
- **Type:** FIX
- **Spec (your section 14):** F9 — re-fire in shadow. Same change as E9.
- **Also in your text:**
  - Section 9, this week, step 9: F1/F2/F5/F7/F9/F10: unblock the three shadow strategies so they produce correctly graded evidence

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Same change as E9 (#72).** The code, the measurement (about 40 what-if rows a window; 260 rows in 6 windows on 24 Nov), the tests, the rollback and the order are in box #72. This box adds only what #72 does not say.
> - **The limits that would bind, from the live settings (read-only, `~/.trading-bot/config_cache.json`, 24 Nov 2026):** `drive_refire_min_gap_min` 1.0, `drive_refire_min_move_change` 0.003 (0.0015 when the chart agrees), `drive_refire_directional` true, `opening_drive_max_fires_per_day` 15, and the what-if row ceiling `shadow_confidence_refusal_max_rows_per_day` 400. With the limits enforced in shadow, a day has at most 15 drive what-if rows, not 260. The move-change rule cuts further: a re-fire needs the move from the open to have grown by 0.3% (0.15% with the chart) since the last fire. How many of the 260 rows of 24 Nov pass that rule is NOT measured here: the row has no move column; the move is in the drive's note text.
> - **One design for two strategies:** F7 (#86) is the same defect for `macd_rsi` (its caps read a log that only real fills write). Build one pattern for both: a shadow half of each strategy's own log, written after the tick only for a what-if row that was written with `risk_allowed` true, read by the gates only while that strategy's mode is not `act`, never read by a real-order gate.
> - **What changes for the readers:** the drive's what-if count per day falls about 17 times. The review, the money sample and the profit lock already count independent windows (DR-MONEY), so their figures should move little. The arms (N0, L1, L2) are one per session and side already, unchanged. The rows written before the restart that loads it keep their repeats; a reader that counts rows must treat that restart as a break.
> - **Extra test for this box:** `test_the_drive_and_macd_rsi_shadow_fire_logs_disagreed_on_the_pattern` (both use one helper, so a fix in one reaches the other).
> - **Touches / needs his word:** as #72 (bot-loaded `app.py` and `opening_drive.py`; on his list).
> - **Depends on / order:** with #72, #86, and the rest of his section 9, step 9 (F1, F2, F5, F7, F9, F10).

---

<a id="item-89"></a>

| **#89 · F10** · What-if rows run no risk rule |
|:--|
| Type: FIX · Confidence: C |

**What you gave (detail)**

- **Gap:** What-if rows run no risk rule (all three)
- **Evidence:** 6.8 item 9, 8.8 item 8
- **Confidence:** C
- **Resolution:** Run R3, R9, R17 on what-if rows
- **Type:** FIX
- **Spec (your section 14):** F10 — risk rules on what-if rows. Where: learning/shadow.py:941-1010 (drive what-if), signal_desk.py:132-137 (desk what-if skips rules). Change: run R3, R9, R17, R18 on each what-if candidate; store the refusal in the row (risk_rule), keep the row, and let the grader exclude risk_rule != null rows from the ledger. Tests: unit. Class: shadow.
- **Also in your text:**
  - Section 9, this week, step 9: F1/F2/F5/F7/F9/F10: unblock the three shadow strategies so they produce correctly graded evidence

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:**
>   - **The drive's what-if:** `stage_confidence_refusal`, `src/tbot/learning/shadow.py:914` (your 941-1010 is inside it). It prices the contract with the drive's own pricing and stages a row. It runs no risk rule: the row's `risk_allowed` is 0 and its `refusing_rule` is the reason it is a what-if (`CONFIDENCE_BELOW_THRESHOLD`).
>   - **The desk's what-if:** the record `DeskShadowView`, `shadow_learning/compute/signal_desk.py:132` (your 132-137). It is not an `OrderIntent` and runs no rule; its row says `BELOW_SHADOW_BAR`.
>   - **`macd_rsi` is different:** it builds a real intent that the tier gate stops, so `evaluate` runs. One of its rows was refused by R7 (18 Nov).
> - **Measured (read-only, ledger and recorded option book, 18-24 Nov 2026; 1,440 what-if rows):**
>
>   | Rule | Test on the row | Rows it would refuse |
>   |:--|:--|--:|
>   | R3 two-sided | bid missing or 0, or ask under bid | 0 |
>   | R18 same-day expiry | `dte` 0 | 0 |
>   | R9 stale quote (300 s) | the contract's `quote_age_s` in the book at the row's cycle | 0 (p90 4 to 21 s; one row at 61 s, 24 Nov) |
>   | R17 event blackout | no Tesla report and no FOMC window from 18 to 24 Nov | 0 |
>
>   - So R3, R9, R17 and R18 on what-if rows change nothing on this week's data. The drive and the desk pick hot-band contracts, whose quotes are fresh.
>   - R17 starts to bite in the January report window (Sun 24 Jan 2027 onward), and R9 when the chain is degraded.
> - **The rules that would bind are the money rules:** R2 (position share), R6 (cost gate), R7 (the day's friction budget; still ON for the three shadow strategies), R14 (buying power), R15 (deployment), R16 (trades a day). On 17 Nov a priced `long_term` candidate was refused by R21, R14 and R15 while two lots held $1,745 of the $2,000; a drive what-if on such a day would be refused by R14 if it ran against the real account.
> - **The design question for you (a reading, not built):** should a what-if row be judged against the real paper account, as `macd_rsi`'s tier-blocked rows already are? If yes, the shadow record then depends on what `long_term` holds that day (a drive what-if is refused because `long_term` used the cash). If no, run only the rules that judge the contract itself (R3, R6, R9, R17, R18), not the account. My advice: the contract rules now (they cost nothing and are right), the account rules only with a statement that they couple the shadow record to `long_term`.
> - **Where to store the result:** `refusing_rule` already holds the what-if reason, and 12 files under `src/` and `scripts/` name it or the two what-if codes (among them `storage/shadow.py`, `llm/daily_review_inputs.py`, `learning/shadow.py`, `web/trades_view.py`, `research/trade_book.py`, `research/eod_review.py`, `web/api.py`, `scripts/shadow_report.py`).
>   - **Option A, no schema change:** append the rule with a semicolon, as the arms already do (`COST_GATE;SPREAD`). Every reader that tests equality must then read the first word.
>   - **Option B:** a new nullable column (`what_if_risk_rule`), a schema change v25, held from the shared Postgres until you say yes.
>   - Advice: A.
> - **"Let the grader exclude" — said plainly:** `resolve_due` grades every row. The exclusion belongs in the readers that judge (the money sample, the profit lock, the splits, the tuner), not in the grader. The row keeps its grade, so you can see what a refused what-if would have done.
> - **Already built:** `evaluate` (the one rule engine), the arms' joined refusal text, `macd_rsi`'s tier-blocked path.
> - **Tests (named after the mistake):** `test_a_what_if_row_on_a_one_sided_quote_was_graded_as_a_trade`; `test_a_what_if_inside_an_r17_window_counted_as_a_practice_trade`; `test_the_risk_check_on_a_what_if_changed_a_real_decision`; `test_a_reader_compared_the_joined_refusal_text_for_equality`.
> - **Live check:** on 18-24 Nov data the new code marks 0 rows (a no-op proof). The first rows it marks are expected in the January report window.
> - **Rollback:** a settings row, `what_if_risk_rules_enabled` false.
> - **Touches / needs his word:** `learning/shadow.py`, `signal_desk.py` and `app.py` are bot-loaded: on his list. The account-rule question above is his.
> - **Depends on / order:** with F1, F2, F5, F7 and F9 (his section 9, step 9). The cost-gate part overlaps F5 (#84).

---

<a id="item-90"></a>

| **#90 · F11** · Drive half-day window not tied to the 13:00 close |
|:--|
| Type: FIX · Confidence: C |

**What you gave (detail)**

- **Gap:** Drive half-day window not tied to the 13:00 close; a what-if inside the flatten is graded at once
- **Evidence:** 6.8 item 12
- **Confidence:** C
- **Resolution:** Tie the window end to the exchange close. Before Fri 27 Nov
- **Type:** FIX
- **Spec (your section 14):** F11 — half-day window. Where: opening_drive.py:1295-1301 (open + 360 min). Change: end = min(open + 360 min, session close - 20 min) using the exchange calendar (RULES-8, live 21 Nov). Tests: unit with a 13:00 close. Live check: Fri 27 Nov: no drive fire after 12:40. Class: shadow. Build before Thursday night.
- **Also in your text:**
  - Section 9, tonight, step 3: F11/G4: drive window tied to the exchange close; dry-run the early-close path (touches paper? no).
  - Other rows or specs that name it: G4.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:** the drive's window is `start = open + opening_drive_first_entry_min` and `end = open + opening_drive_end_min` (`shadow_learning/compute/opening_drive.py:1295-1298`). Paper runs `opening_drive_end_min` 360.0 (`config.py:1444`; the settings cache reads 360.0), so the window ends at 15:30 ET whatever the close is. On Fri 27 Nov 2026 the exchange calendar gives a 13:00 close (`session_for` checked: `close=13:00 ET`), so the drive's own reading says "in window" until 15:30.
> - **What the engine already does on that day (code at `20529576`, read and traced):**
>   1. The tick stops before any proposer when the market is closed (`engine.py:2122-2123`, `:2400`; `market_open` comes from the calendar). From 13:00 nothing is proposed.
>   2. Inside the flatten window the tick stops before `self.propose` (`engine.py:2689` against `:2703`). `too_late_to_open` measures from the calendar close (`risk/exits.py`, `_hours_until_close`) and is one cycle wider than the flatten. So from about 12:39 ET on 27 Nov no proposer runs.
>   3. A what-if row's due time is the earlier of its hold and the session flatten, from the calendar (`learning/shadow.py:204-235`): 12:40 on a 13:00 close. Measured on 24 Nov: the drive's last rows (15:26-15:29 ET) were all due at 15:40 ET and graded there.
> - **So, said plainly:** on 27 Nov the drive cannot fire, and cannot write a what-if, after about 12:39 ET. "A what-if inside the flatten is graded at once" can happen only for a candidate staged inside the window (the `max(at, ...)` branch of `_resolve_after`); the engine's gate keeps the proposer out of that window, so no such row is written. Your fix changes no order and no row. It makes the drive's own reading honest (it would say "outside the window" after 12:40, not "in window").
> - **One related gap found (not in your text):** `_resolve_after` caps at `close_before_end_min` from the configuration (20 minutes). The engine's real flatten is release-aware: 30 minutes on the two days before a release and on the day of an after-the-close release (`Engine.flatten_window_min`, `_rules_at`). On those days what-if rows from 15:00-15:29 are due at 15:40 while the ladder would have sold at 15:30. Hindsight grading 10 minutes late; no order involved.
> - **Already built:** the calendar close in the three gates above (RULES-8 for the bar sessions, live since 21 Nov).
> - **Enhancement:** `end = min(open + opening_drive_end_min, session.close - flatten_window)`, with the flatten read the way the engine reads it (release-aware), in `read_drive`. And `_resolve_after` takes the same release-aware flatten (one helper for both).
> - **Tests (named after the mistake):** `test_the_drive_window_ran_past_a_1300_close`; `test_a_what_if_was_due_after_the_release_aware_flatten`; `test_the_drive_window_end_used_the_utc_date`.
> - **Live check (Fri 27 Nov):** `SELECT max(time(cycle_at)) FROM shadow_prediction WHERE signal LIKE 'opening_drive%' AND market_date='2026-11-27'` is before 17:39 UTC (12:39 ET), and every row's `resolve_after` is at or before 17:40 UTC. Both hold with today's code; the check proves the gates, not the fix.
> - **Rollback:** revert the commit; no setting.
> - **Touches / needs his word:** `opening_drive.py` and `learning/shadow.py` are bot-loaded: on his list. It touches no paper key.
> - **Urgency, said plainly:** your note says "build before Thursday night". The engine's gates already protect 27 Nov, so the fix is not needed for that day. It can wait for the next build.
> - **Depends on / order:** G4 (#97) dry-runs the early-close path; do the two together.

---

<a id="item-91"></a>

| **#91 · F12** · learned_15m has no stop: retire it |
|:--|
| Type: RETIRE · Confidence: C |

**What you gave (detail)**

- **Gap:** learned_15m has no stop; its own label says it loses since 2023
- **Evidence:** 7.5, 7.6 item 9
- **Confidence:** C
- **Resolution:** Retire the profile
- **Type:** RETIRE
- **Spec (your section 14):** F12 — retire learned_15m. Where: macd_rsi_watch.py:596-600, macd_rsi_watcher.py:418-419. Change: setting macd_rsi_watch_learned_15m_enabled False; remove the unused macd_rsi_watch_stop_bp. Class: shadow.
- **Also in your text:** none.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:** the profile is `LEARNED_NAME = "learned_15m"`, `shadow_learning/compute/macd_rsi_watch.py:582`, with its label at `:596-600` (your reference is right). The watcher runs it in `_learned_cycle`, `shadow_learning/research/macd_rsi_watcher.py:395-419`. It reads the bot's own TSLA tape (no request to the vendor), keeps one shadow position at a time on the underlying, graded in basis points, and writes them to `~/.trading-bot/macd_rsi_watch/TSLA-<day>.jsonl`. The dashboard's MACD/RSI watch view shows it (`web/macd_rsi_watch_view.py`).
> - **Your two claims, checked:**
>   - "No stop": true and by design. `learned_spec` builds `ExitSpec(stop_bp=None, ...)` (`macd_rsi_watch.py:749-765`): "the study had none, so the record keeps the worst excursion instead". Its exits are the 15-minute RSI back over 50, the target, a 2-hour hold and the flatten.
>   - "Its own label says it loses since 2023": true. `LEARNED_LABEL` reads "+16.3 bp a trade (135 trades, interval -17.2 to +57.3, so it spans zero). It loses since 2023 (-38 bp)".
> - **Measured (its own day files, read-only, 19 Oct to 24 Nov 2026, 24 files):** 3 shadow trades ever.
>   - 5 Nov: target, +43.8 bp.
>   - 20 Nov: target, +18.6 bp.
>   - 20 Nov: 2-hour max hold, -134.2 bp (352.44 to 347.71, no stop).
>   - Total -71.8 bp on the underlying, before any option cost. Several other signals were blocked by "one position at a time" or the cool-off. Three trades are far under the floor of 30: this is a description, not a verdict.
> - **"Remove the unused `macd_rsi_watch_stop_bp`": true, with one note.** The key is read into the watch parameters (`macd_rsi_watch.py:175`), but only the base profile's exit uses it (`:476`), and the base profile's shadow trades no longer run: the watcher has one `_advance_shadow` call, the learned one (`macd_rsi_watcher.py:418`), since SPY and QQQ were removed (N13). The settings cache holds a row for it (`macd_rsi_watch_stop_bp` 15.0, and `macd_rsi_watch_target_bp` 15.0), so a removal is a reviewed code change plus a by-name clear of the row (the N13 precedent for the 12 inert dials).
> - **What retiring it costs, said plainly:** it sends no request and places nothing; it costs a few milliseconds a cycle and one line of the page. Retiring it removes a record nobody acts on. It is in the dead family "every MACD/RSI threshold form", so retiring it agrees with the ledger.
> - **Already built:** no switch for the profile alone. `macd_rsi_watch_enabled` false stops the whole watcher, TSLA's pre-market look included (not wanted).
> - **Enhancement:**
>   1. A new key `macd_rsi_watch_learned_enabled` (default False), read in `_learned_cycle`, with the boot line and the page saying "retired".
>   2. Keep the day files on disk; nothing deletes them.
>   3. In a later reviewed change, remove the profile code and the two inert watch dials, with a by-name clear of their rows.
> - **Tests (named after the mistake):** `test_a_retired_learned_profile_still_wrote_shadow_trades`; `test_retiring_the_learned_profile_stopped_the_premarket_look`; `test_the_page_showed_a_retired_profile_as_running`.
> - **Live check:** after the restart, the day file of the next session holds no line with `"profile": "learned_15m"`, and the `premarket` lines are still there.
> - **Rollback:** the key true, then a restart.
> - **Touches / needs his word:** `macd_rsi_watcher.py`, `config.py` and the view are bot-loaded: on his list. No paper key. The row clear, when the dials are removed, needs his word by name.
> - **Depends on / order:** none. If F13 (#92) retires `macd_rsi` as a whole, do both in one change.

---

<a id="item-92"></a>

| **#92 · F13** · macd_rsi is a reversal rule: last hour only, or retire |
|:--|
| Type: ARM · Confidence: C |

**What you gave (detail)**

- **Gap:** macd_rsi is a reversal rule (buys dips in a falling histogram): 0 of 5 right on the 20 Nov trend day. The literature finds end-of-day reversal in single stocks but not mid-day reversal
- **Evidence:** 10A, 20 Nov; see section 10
- **Confidence:** C
- **Resolution:** Test it only in the last hour, or retire
- **Type:** ARM
- **Spec (your section 14):** F13 — macd_rsi only in the last hour (ARM). Change: arm macd_rsi@last_hour with macd_rsi_first_signal_min = 330 and last_signal_min = 385 scoped to the arm. Class: shadow.
- **Also in your text:** none.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:** the signal window is `macd_rsi_first_signal_min` (built-in 5) to `macd_rsi_last_signal_min` (built-in 330; paper runs a shadow row of 385, `config.py:4440`, one of the rows of 18 Nov 14:19 ET). The rule itself is `evaluate_bars` in `shadow_learning/compute/macd_rsi.py`: a CALL when RSI is at or under the low line and the histogram is under zero and has just turned up (a dip that turns), a PUT the mirror.
> - **Your arm cannot be a settings row:** `macd_rsi_first_signal_min` is bounded 5 to 90 (`config.py:3190`), so 330 is refused by the validator. The arm must be a rule-loop file with its own entry time window (330 to 385 minutes), one field from `macd_rsi@base`.
> - **Measured (ledger, read-only; all 30 signal bars ever, 19 Oct to 24 Nov 2026; underlying return, signed by the side, before any option cost):**
>
>   | Signal bar closes (ET) | Signals | Right at 30 min | Sum at 30 min | Right at 60 min | Sum at 60 min |
>   |:--|--:|--:|--:|--:|--:|
>   | 09:30-11:00 | 16 | 7 of 16 | -322.4 bp | 6 of 16 | -495.1 bp |
>   | 11:00-15:00 | 11 | 7 of 11 | +113.5 bp | 6 of 11 | +52.5 bp |
>   | 15:00-16:00 | 3 | 0 of 1 | -2.2 bp | not gradable | — |
>
>   - Your "0 of 5 right on 20 Nov" is confirmed: the five graded signals of that day are all wrong at 30 and at 60 minutes (one more, at 15:40 ET, could not be graded).
>   - The last hour holds 3 signals in 30 sessions. A signal there cannot be graded at 60 minutes (past the close), and a what-if lot of the last hour is held only to the 15:40 flatten.
>   - All three cells are far under 30. The early cell is the worst, which is your point, but n = 16 settles nothing.
> - **What this means for the arm, said plainly:** at about 1 last-hour signal in 10 sessions, `macd_rsi@last_hour` would need about 300 sessions to reach 30 lots. Expect "insufficient" through 2027. The forward loop cannot answer this in time.
> - **The cheaper first step:** a tape screen (bars only, the 8-year TSLA tape to 16 Sep 2025, the final year sealed). The rule loop's own S1 stage is NOT built (`rules/research/gates.py:76`: "not available: needs T2.5"), so this is a one-off research script. It can replay the same rule with a last-hour window on about 2,000 sessions and give hundreds of windows in one run, labelled "seen data". The ledger's own earlier study of a near rule found no edge overall (+0.58 bp at 30 minutes, t +0.25; the MACD-RSI entry in CLAUDE.md section 4). Whether it was split by time of day is NOT checked here. "Time of day alone" and "every MACD/RSI threshold form" are both dead families: the arm needs a `stated_reason`.
> - **Your reading of the literature:** not checked here. Before it is cited as a reason, it needs its sources in the research brief.
> - **Retire, the other half of your resolution:** `macd_rsi` sends no order (`macd_rsi_mode` `shadow`). It costs the bot one proposer step a cycle, the watcher, and 7 graded what-if rows in a month. Retiring it is one row, `macd_rsi_enabled` false (its standing rollback row; keep the watcher's pre-market look separately). With F12 (#91), that would end every MACD/RSI rule in the bot.
> - **Enhancement:**
>   - (a) An S1 tape screen of `macd_rsi` with the window 330-385, against the same rule with 5-385, run once by hand and written to `docs/research/` with a pre-registered statistic.
>   - (b) Only if it passes: the seed `macd_rsi@last_hour` with the entry window 330-385, `origin: claude`, a stated reason, and its own pre-registration.
>   - (c) Otherwise, retire (`macd_rsi_enabled` false).
> - **Tests (named after the mistake):** `test_the_last_hour_arm_differed_from_its_control_in_more_than_the_window`; `test_a_last_hour_signal_was_graded_past_the_close`.
> - **Live check:** none on paper.
> - **Rollback:** retire the arm; the retire itself is one row (`macd_rsi_enabled` true to undo).
> - **Touches / needs his word:** the screen and the arm touch nothing the bot loads. Retiring `macd_rsi` is a shadow row: on his list.
> - **Depends on / order:** the screen is a new one-off script (S1 waits for T2.5, the cost surface); the arm needs the nightly loop and a registration. Decide together with F6 (#85), F7 (#86) and F12 (#91): if `macd_rsi` is retired, those three are moot.

---

<a id="item-93"></a>

| **#93 · F14** · opening_drive is the same bet as long_term |
|:--|
| Type: DECIDE · Confidence: C |

**What you gave (detail)**

- **Gap:** opening_drive shares long_term's direction rule: two strategies, one bet
- **Evidence:** 12.2
- **Confidence:** C
- **Resolution:** Keep one; the drive adds no information
- **Type:** DECIDE
- **Spec (your section 14):** F14 — drop or keep opening_drive. Operator decision; if dropped, opening_drive_enabled False and its what-if staging off; its record stays.
- **Also in your text:**
  - Decisions list, #7: Drop opening_drive (same bet as long_term) or keep it as the shadow control (default if no answer: two names, one bet; row: F14).

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:** `long_term` has its own direction rule, `read_direction` (`paper_trading/compute/long_term.py:415`), with its own pinned numbers: a move of 0.15% from the official open on a closed one-minute bar, from minute 1 to minute 360 or the early close (`DIRECTION_MOVE_THRESHOLD` 0.0015, `:127`; window `:130-136`). The drive's trigger is `opening_drive_move_threshold` 0.0015 on paper (`config.py:1473`) with the same open and the same window. They are two copies of one rule, not one function: `long_term` no longer reads the drive's `.direction` (the 27 Oct text of LONG-TERM said it did).
> - **Measured (ledger, read-only, 10-24 Nov 2026):** in 855 cycles where both wrote a row, `long_term`'s side (the right of its `long_term_prediction` contract) and the drive's side (its what-if row) were the same in **855 of 855**. Your "two strategies, one bet" is confirmed on the direction.
> - **What still differs, said plainly:**
>
>   | | `long_term` | `opening_drive` (what-if) |
>   |:--|:--|:--|
>   | Contract | 14-90 days, target 28, delta near 0.35, up to $1,000 | the drive's picker, short-dated, cheap |
>   | Exit | +15% target, -15% stop, profit floor, same-day sale | the shared ladder (+$12 or 4%, -25%), graded as a one-hour what-if |
>   | Gate | acts (real paper orders) | refused by its earned confidence since 29 Oct (31 windows, 10 right) |
>
>   - So the drive's record measures the same direction on a different contract and exit. It says nothing new about direction. It does say something about structure (short-dated and cheap, against 28 days).
> - **What turning it off would stop:** the drive's what-if rows, the drive's arms N0, L1 and L2 (ARMS-WHILE-REFUSED, wave 5), the drive panel's live reading, the drive's earn-back readiness line, and the evidence for split S1 of the daily review.
> - **What it would not stop:** `long_term` (its own rule; no import of the drive's reading) and the rule-loop arms `opening_drive@base`, `@adx20`, `@inverse` (they replay recorded bars and books; the live switch does not reach them).
> - **Already built:** `opening_drive_enabled` (a settings row), and the tier gate that keeps the drive at `shadow`.
> - **Options for your word:**
>   - **(a) Keep it as the structure control** (your decisions-list default): no change.
>   - **(b) Drop it:** `opening_drive_enabled` false (dry run first, then `config_sync --set`); its record stays on disk and in the ledger. The DRIVE-ARMS pre-registration then has no live twin, but the loop arms still run.
>   - **(c) Keep only the arms**, not the drive's own what-if rows: one existing row, `shadow_confidence_refusal_enabled` false. The two keys are independent: the arms are staged "whether or not `shadow_confidence_refusal_enabled` is on" (ARMS-WHILE-REFUSED, CLAUDE.md section 5).
>   - My advice: (a) until F8 (#87) and E2 (#65) are done. A structure control is only useful once its exit is graded the way a real lot is.
> - **Tests (named after the mistake), if (b):** `test_turning_the_drive_off_changed_long_terms_direction`; `test_turning_the_drive_off_stopped_the_rule_loop_arms`.
> - **Live check, if (b):** the next session has no `opening_drive*` row in `shadow_prediction`, and `long_term_prediction` rows appear as before.
> - **Rollback:** `opening_drive_enabled` true, then a restart.
> - **Touches / needs his word:** a shadow settings row; your decision #7.
> - **Depends on / order:** F8 (#87), E2 (#65), OD1-OD11 (#1-#11).

## G. Time bombs (dated)

---

<a id="item-94"></a>

| **#94 · G1** · R17 stops long_term 30 Dec - 22 Jan and from 27 Jan |
|:--|
| Type: DECIDE now · Confidence: C |

**What you gave (detail)**

- **Gap:** R17: no long_term entry 30 Dec 2026 to 22 Jan 2027 (a 28-day pick spans the Q4 report); every contract refused from 27 Jan 2027 16:05 unless the Q4 date is hand-confirmed
- **Fires:** 30 Dec; 27 Jan
- **Confidence:** C
- **Resolution:** Now: R17 refuses only the 2-day report window on paper, not every spanning contract. Jan 2-4: confirm the Q4 date from Tesla IR and set the row
- **Type:** DECIDE now
- **Spec (your section 14):** G1 — R17. Where: rules.py:1381, events.py:601-625, earnings_blackout_mode. Change: new mode value window_only: refuse entries from 14:00 on an after-close report day until the report, and refuse any contract expiring inside the 2 trading days after the report; stop refusing contracts merely because they span the report. With no earnings row ahead, refuse nothing and WARN daily (instead of refusing everything). Tests: unit for each branch and for the empty-calendar case. Live check: no refusals with reason R17 before 23 Jan 2027. Rollback: mode same_day. Class: buys. Operator decision; the report says the operator already asked for "it have to trade all year" (22 Nov 13:42:54).
- **Also in your text:**
  - Decisions list, #2: R17 narrowed to the 2-day report window now; Q4 date confirmed by hand 2-4 Jan (default if no answer: bot stops 30 Dec and everything is refused from 27 Jan; row: G1).
  - Section 9, tonight, step 2: G1: R17 narrowed to the report window; G2: pin the 0.15 row; G3: 2027 calendar rows (touches paper? G1 yes (refusal only)).
  - Section 15.3, Calendar empty ahead: WARN daily; trade (G1 window_only) (spec: G1).
  - Other rows or specs that name it: D17.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:** `r17_no_premium_across_earnings`, `src/tbot/risk/rules.py:1261` (your 1381 is inside it). Three halves:
>   - **The window:** in `same_day` mode, refuse from 14:00 ET on the report's own day until the report.
>   - **The blind calendar:** refuse everything when the earnings calendar cannot answer (`:1381-1395`).
>   - **The spanning half:** refuse any contract that expires on or after the report date (`:1427-1432`). It is lifted only INSIDE the report's window (`:1422-1426`).
>   - The Q4 row is `events.py:618` (unconfirmed, Wed 27 Jan 2027, 16:05).
> - **Your two dates, checked:**
>   - **From Wed 30 Dec 2026:** the picker aims at 28 days, so its pick expires after 27 Jan and R17 refuses it. That holds until the window opens on Sun 24 Jan. That is **16 sessions** (30 Dec to 22 Jan, counted from the exchange calendar).
>   - **From Wed 27 Jan 16:05:** the calendar walk cannot step over a passed unconfirmed row, so R17 refuses every position until a person confirms Q4 (W3-CAL, CLAUDE.md section 4).
>   - Both confirmed in the code.
> - **Your words exist, and they are wide:** 22 Nov 2026, 13:42:54 ET: "we are not having overnight trades 1st, you are keep tracking on the stock price once the market opens you look into the data befor eyou buy, what is the issue. i dont want that rule to be there remove it it have to trade all year"; 13:46:29 ET: "'for items 5 it will trade all year right". **Reading, said plainly:** "that rule" is read as the spanning half, because a same-day lot is never held across a report. Under your rule of 22 Nov 23:40:52 ET, the exact change still goes on the day's list for your yes.
> - **A cheaper fix the spec does not name — the picker:** `pick_contract` ranks by distance from 28 days and never asks R17, so it hands R17 a contract that R17 must refuse (CLAUDE.md working practice: "Rank only what you can buy"). A picker that skips an expiry on or after the next report date picks the 15 Jan or 22 Jan weekly instead. It is still at least 14 days out, so `long_term_min_dte` holds. That works while a 14-day contract can still expire before 27 Jan: entries up to Fri 8 Jan. It wins back **7 of the 16 sessions** (30 Dec to 8 Jan) and loosens no rule.
> - **The options, from narrow to wide:**
>
>   | Option | Sessions back (of 16) | What it loosens | Prod |
>   |:--|--:|:--|:--|
>   | (1) The picker skips spanning expiries | 7 | nothing | unchanged |
>   | (2) Lift the spanning half for a `long_term` lot that is sold the same day (paper; the same scope as the event-flatten exemption of R17-EVERY-REPORT) | 16 | a contract's life through a report, for a lot that is sold before the close | `full` |
>   | (3) Your `window_only` mode | 16 | as (2), for every strategy, and the blind-calendar refusal becomes a daily WARN | `full` |
>
>   - **My advice:** (1) now, and (2) with it if you want all 16 sessions.
>   - **Not the WARN-only part of (3):** "Missing data must never become invented data" (CLAUDE.md section 2). W3-CAL records that loosening the blind walk "needs his word and a risk review".
>   - The fix for the 27 Jan cliff is the Q4 confirmation from Tesla's release of 2-4 Jan (the procedure is in the docstring of `TSLA_SCHEDULE`). It turns seven named tests red on purpose (`JANUARY_EDIT_TURNS_RED`).
> - **Risk of (2), said plainly:** a lot whose same-day sale does not fill is carried overnight. Inside the 3-day lead the event flatten sells an earlier-day lot at its first fresh bid, before the report. The report day itself keeps the 14:00 cut-off. A lot carried across the report needs four things to fail together: no fill on the same day, no fresh bid at all the next day, inside the lead, then the report.
> - **Already built:** the same-day mode and its cut-off for every report (R17-EVERY-REPORT, wave 3), the event-flatten exemption for a lot opened today, prod pinned to `full` (`R17_PINNED`).
> - **Tests (named after the mistake):** `test_the_picker_handed_r17_a_contract_it_had_to_refuse`; `test_a_same_day_lot_was_refused_for_a_report_it_could_not_live_through`; `test_a_lot_opened_in_the_lead_was_carried_across_the_report`; `test_the_prod_profile_lost_the_spanning_half`; `test_an_empty_calendar_was_read_as_no_report`.
> - **Live check:**
>   - (1): from 30 Dec, `long_term` picks expiring on or before 22 Jan, and no R17 refusal names a 28-day contract before 9 Jan.
>   - (2): no R17 refusal before 23 Jan 2027 (your check).
> - **Rollback:**
>   - (1): a constant or key that sends the picker back to its old ranking.
>   - (2)/(3): one row, `earnings_blackout_mode` `full` or `same_day`.
> - **Touches / needs his word:** paper buys (R17 and the picker are on the money path). Each option needs its own yes; the code needs a brief, a review and a verifier before 30 Dec.
> - **Depends on / order:** G3 (#96), the 2027 calendar rows. The Q4 confirmation on 2-4 Jan is a separate hand step.

---

<a id="item-95"></a>

| **#95 · G2** · A bare config_sync --apply deletes the 0.15 stop row |
|:--|
| Type: FIX · Confidence: C |

**What you gave (detail)**

- **Gap:** A bare config_sync --apply deletes the 0.15 stop row
- **Fires:** any sync
- **Confidence:** C
- **Resolution:** Put 0.15 in DEFAULTS so sync is idempotent; or pin the row
- **Type:** FIX
- **Spec (your section 14):** G2 — config_sync deletes the 0.15 row. Where: config.py:1861 (default 0.20), config_sync --apply. Change: DEFAULTS long_term_stop_fraction = 0.15 and a CHANGE-LEDGER row; or a pinned_settings list that --apply never deletes. Tests: unit for --apply dry run. Class: process.
- **Also in your text:**
  - Section 9, tonight, step 2: G1: R17 narrowed to the report window; G2: pin the 0.15 row; G3: 2027 calendar rows (touches paper? G1 yes (refusal only)).
  - Other rows or specs that name it: A5.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it lives now:** `DEFAULTS["long_term_stop_fraction"]` is 0.20 (`config.py:1861`). The 0.15 is a settings row, written 24 Nov 2026 at 03:05:51 ET with `config_sync --set` (LONG-TERM-STOP-15, CLAUDE.md section 4). In `config_sync.main` a bare `--apply` clears every disagreeing row except `kept` = `standing_rollback_rows` + rows shadow auto-promotion wrote + rows the change ledger acknowledges (`storage/config_sync.py`, `main`, about lines 1393-1400). None of the three holds `long_term_stop_fraction`: it is not a rollback value of `LONG_TERM_ROLLBACK`, and the ledger path takes only shadow keys (`change_ledger_door.SHADOW_KEY_OWNERS`). **Your claim is confirmed in the code.**
> - **Measured (log, read-only):** on 24 Nov the bot wrote the warning for this row **267 times** (06:02:58 to 15:28:59 ET, one per settings refresh): "long_term_stop_fraction: the settings table says 0.15, the built-in configuration says 0.2, and the table wins. Clear it with: python -m tbot.storage.config_sync --apply long_term_stop_fraction". So the log also tells every reader to delete your trial value. That is the same kind of defect as SHADOW-AUTO-PROMOTE-STALE (10 Nov): a remedy text that deletes a deliberate row.
> - **"A5" in your cross-reference:** A5 (#16) cites "App. B G2", a different numbering of your appendix. It is not about `config_sync`.
> - **The two fixes you name, compared:**
>
>   | | DEFAULTS = 0.15 | A dated "set by the operator" list kept by `--apply` |
>   |:--|:--|:--|
>   | When | after your keep-or-revert decision (Fri 27 Nov) | now, for the trial |
>   | Ripple | every frozen rule hash moves (the freeze holds `DEFAULTS`): the opening-drive arms' pins and the long-term arms' pre-registration need their pin step again; `tests/test_long_term_config.py` pins 0.20 | none: the list is not part of the freeze |
>   | Effect on the trial | makes it permanent before you decide | keeps your row exactly as a row |
>
>   - **My advice:** the list now; DEFAULTS only if you keep 15% after Friday (and then in one change with the pin step).
> - **Enhancement:**
>   - `OPERATOR_SET_ROWS` in `config.py`, beside `ACKNOWLEDGED_SHADOW_ROWS`. Each entry is a key, its exact value, the date, and your words (here 24 Nov 2026, 03:04:26 ET, "Maybe let's have the stop loss of 15%, not 20%.").
>   - `standing_rollback_rows` keeps a row only while its value equals the entry exactly, judged with type.
>   - `describe` and `apply_overlay` say once per boot, at INFO, that the row is deliberate, and never print a deleting remedy for it.
>   - A row at any other value is warned about as today.
>   - Paper only: on a prod profile `long_term` is pinned off (`LONG_TERM_PINNED`), and the list does not keep a key a prod pin names.
> - **Tests (named after the mistake):** `test_a_bare_apply_deleted_the_operators_trial_stop`; `test_the_log_printed_a_remedy_that_deletes_a_deliberate_row`; `test_a_row_at_another_value_was_kept_as_deliberate`; `test_the_operator_list_kept_a_key_a_prod_pin_names`; `test_the_stop_trial_moved_the_frozen_rule_hashes`.
> - **Live check:** after the restart, `grep -c "WARNING long_term_stop_fraction" logs/tbot.err.log` stops growing (one INFO line at boot), and `python -m tbot.storage.config_sync` (no `--apply`; a dry run) lists the row under "not cleared, on purpose".
> - **Rollback:** delete the entry from the list (a code change), or set the row to 0.2 with `--set`. The trial's own rollback is unchanged.
> - **Until it is built:** the standing rule holds: never run a bare `config_sync --apply`; name every row to clear.
> - **Touches / needs his word:** `config.py` and `config_sync.py` are bot-loaded; the list protects a paper row: on his list.
> - **Depends on / order:** after this, his keep-or-revert decision on Fri 27 Nov after 13:00 ET.

---

<a id="item-96"></a>

| **#96 · G3** · CPI calendar ends 10 Dec, jobs 4 Dec |
|:--|
| Type: FIX · Confidence: C · Linked: D17 |

**What you gave (detail)**

- **Gap:** CPI calendar ends 10 Dec, jobs 4 Dec (alarm, not refusal)
- **Fires:** 4 Dec
- **Confidence:** C
- **Resolution:** Load the 2027 rows
- **Type:** FIX
- **Spec (your section 14):** G3 / D17 — 2027 rows. As D17.
- **Also in your text:**
  - Section 9, tonight, step 2: G1: R17 narrowed to the report window; G2: pin the 0.15 row; G3: 2027 calendar rows (touches paper? G1 yes (refusal only)).
  - Other rows or specs that name it: D17.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Same work as D17 (#63).** The code (`MACRO_SCHEDULE`, `data/events.py:430`, CPI and jobs rows for 2026 only), the dates (jobs alarm from Fri 4 Dec 2026 08:30 ET, CPI from Thu 10 Dec 08:30 ET), the reason the bot cannot add the rows itself (bls.gov answered HTTP 403 on 20 Nov; a person must read the two pages and the row must say who read it and when), the tests, the live check and the rollback are in box #63. This box adds only what #63 does not say.
> - **"Alarm, not refusal": confirmed, with the reason.** The CPI and jobs windows are 30 minutes either side of the 08:30 ET release (`_PREOPEN_BEFORE` and `_PREOPEN_AFTER`, `events.py:387-388`), so 08:00-09:00 ET, before the open. Missing 2027 rows therefore change no session minute of R17. What they cost is noise:
>   - from 4 Dec, a `CALENDAR_STALE:` line and a refusal row on every cycle (DATA-4 counts about 8,640 extra WARNING lines over the six days to 10 Dec, and the refusal table grows by the same);
>   - `errors 1` on every cycle summary, so the page's error count stops meaning anything;
>   - the flip shadow's sessions read `event_status_unknown` (record only).
> - **A fallback if no one reads the BLS pages by Thu 3 Dec (not in your text):** the alarm repeats every cycle for a family whose windows cannot touch the session. Make it say the same thing once a day instead (one WARNING at the first cycle of each Eastern day, and the refusal row once a day). The chip on the page stays. This follows your own 15.3 idea for an empty calendar ("WARN daily", #171). It loosens nothing: the alarm stays, only its repeat changes, and no rule reads the stale macro family.
> - **Tests (named after the mistake), for the fallback:** `test_a_premarket_family_alarm_wrote_a_line_every_cycle`; `test_the_daily_calendar_alarm_skipped_a_day`; `test_a_stale_family_with_a_session_window_was_quieted` (FOMC stays loud: its 13:30-15:30 window is inside the session).
> - **Live check for the fallback:** on Fri 4 Dec, `grep -c CALENDAR_STALE logs/tbot.err.log` grows by one, not about 390.
> - **Rollback:** the rows: revert them (the alarm comes back). The fallback: a constant back to "every cycle".
> - **Touches / needs his word:**
>   - The rows need a person's reading. Yours, or the Internet Archive route, which is your open decision of 3 Oct.
>   - The fallback changes `engine.py` (bot-loaded): on his list.
> - **Depends on / order:** with D17 (#63), before Thu 3 Dec evening. G1 (#94) for the Tesla side.

---

<a id="item-97"></a>

| **#97 · G4** · Fri 27 Nov half day not verified |
|:--|
| Type: FIX · Confidence: C · Linked: F11 |

**What you gave (detail)**

- **Gap:** Fri 27 Nov half day: drive window not tied to the 13:00 close; long_term cut-offs 12:29/12:40 unverified in a dry run
- **Fires:** 27 Nov
- **Confidence:** C
- **Resolution:** F11 + dry-run the early-close path Thursday night
- **Type:** FIX
- **Spec (your section 14):** G4 — half day. As F11 plus a dry run of long_term's 12:29/12:40 path with a fake calendar.
- **Also in your text:**
  - Section 9, tonight, step 3: F11/G4: drive window tied to the exchange close; dry-run the early-close path (touches paper? no).
  - Other rows or specs that name it: A7.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **The drive half (F11):** see box #90. The drive's own window runs to 15:30 on a 13:00 close, but the engine stops every proposer from 12:39 ET (the flatten window plus one cycle) and from 13:00 (market closed), both from the exchange calendar. No drive fire and no drive what-if row can happen after 12:39.
> - **The `long_term` half: already tested on the real date, and run again now.** Two existing tests use 27 Nov 2026 and the real calendar, not a fake one:
>   - `tests/test_long_term_same_day.py::test_the_flatten_time_was_a_literal_not_the_calendars_on_a_half_day`: through `Engine.tick`, a lot opened at 10:00 is HELD at 12:39 and sold as `long_term_session_end` at 12:40.
>   - `::test_the_late_entry_cutoff_on_a_release_eve_and_a_half_day`: no new `long_term` entry from 12:29:00 (allowed at 12:28:59).
>   - **Run on 24 Nov 2026 at about 17:30 ET** from a clean export of HEAD `20529576` (`tbot.__file__` printed from the export): **2 passed**.
> - **Dry run of the other gates (pure function calls on HEAD, 24 Nov 2026, read-only):**
>
>   | Gate on Fri 27 Nov | Result |
>   |:--|:--|
>   | `too_late_to_open` (every strategy) | False at 12:38:59, True at 12:39:00 |
>   | `read_direction` (`long_term`'s own rule) at 13:05 | no direction: "outside long_term's own 09:31-13:00 ET direction window" |
>   | `session_for(27 Nov)` | close 13:00 ET |
>
>   - So the `long_term` side has: no direction after 13:00, no entry from 12:29, the same-day sale from 12:40, and no proposer from 12:39.
> - **What is NOT verified for the half day:**
>   1. A must-fill sale at 12:40 that does not fill before 13:00 leaves the lot overnight. The window is 20 minutes, the same as a full day. If you want more margin on a half day, that is a new setting (not in your text).
>   2. A held-read 429 opens a 60 s wait. With HELD-READ-EVERY-5S it no longer opens 900 s for the held read, so the 20 minutes keep most of their room.
>   3. The after-close jobs (the sidecar's daily review, the tuner, shadow auto-promotion, the end-of-day review): whether each one reads the 13:00 close or a fixed 16:00 is not checked here. Either way they run after the close; the only difference is when.
>   4. The profit floor's pause (15 trading minutes) near 12:40 is not tested on a half day; it can only block entries, which stop at 12:29 anyway.
> - **Enhancement:**
>   - No code is needed for `long_term`.
>   - A one-page dry-run script for the night before any early close, `scripts/early_close_check.py <date>`. It prints the gates above for that date and exits non-zero if any gate reads the 16:00 close. It runs on Wed 25 Nov evening and before Thu 24 Dec 2026, the other 13:00 close.
> - **Tests (named after the mistake):** the two existing tests above; new for the script: `test_the_early_close_check_read_a_1600_close`.
> - **Live check (Fri 27 Nov):**
>   - no `long_term` order with `submitted_at` after 17:29 UTC (12:29 ET);
>   - every lot open at 12:40 is sold as `long_term_session_end` (or the log says why not);
>   - no `shadow_prediction` row after 17:39 UTC (12:39 ET).
> - **Rollback:** none needed; the script writes nothing.
> - **Touches / needs his word:** nothing the bot loads (the script is offline). It needs no paper setting.
> - **Depends on / order:** with F11 (#90). A7 (#18) names the same day.

---

<a id="item-98"></a>

| **#98 · G5** · Text drift between docs, defaults and live |
|:--|
| Type: FIX · Confidence: C |

**What you gave (detail)**

- **Gap:** Text drift: stop 0.25 (docs) / 0.20 (default) / 0.15 (live); macd-rsi.md window, stages, fires; signal_desk.py header
- **Fires:** now
- **Confidence:** C
- **Resolution:** Doc sweep; add a test that docs match live settings
- **Type:** FIX
- **Spec (your section 14):** G5 — text drift. docs/long-term.md (stop 0.25 -> "see settings"), docs/macd-rsi.md (window, 12 stages, $30 rule, fires cap), signal_desk.py:44-47 header, config.py:1506-1516 comment, opening_drive.py:839 docstring; add a test that greps docs for numbers that must match DEFAULTS.
- **Also in your text:** none.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Each place you name, read at `20529576`:**
>
>   | Place | What it says | What runs | Drift? |
>   |:--|:--|:--|:--|
>   | `docs/long-term.md:79` | stop `0.25` | built-in 0.20 (`config.py:1861`); paper row 0.15 since 24 Nov | yes, but lines 89-90 already carry a dated note ("the shipped defaults are 0.20 and 10; on 24 Nov 2026 a settings row holds the stop at 0.15") |
>   | `docs/macd-rsi.md:64` | "The last bar close is 15:00 ET" | built-in `macd_rsi_last_signal_min` 330 (15:00); paper row 385 (15:55) since 18 Nov | yes: the doc states the built-in only |
>   | `docs/macd-rsi.md:21`, `:121` | fires cap 10 | built-in 10; paper row 15 | yes, same kind |
>   | `signal_desk.py:44-47` (module docstring) | "20 trades a day, 4 concurrent positions ... $250 a contract" | `max_trades_per_day` 15, `max_cost_per_contract` 1,500 (FRIDAY-MODE, CAP-REVERT) | yes: three numbers are old |
>   | `config.py:1507-1516` (comment) | the drive may fire "**One**" time a session | `opening_drive_max_fires_per_day` 15 on paper (`config.py:1575`); 1 on prod (`PROD_CEILINGS`) | yes: the comment is the 14 Sep record and does not say so |
>   | `opening_drive.py:839` (docstring) | "twenty on paper" | 15 | yes |
>
>   - All six confirmed. None changes a decision: they are text.
>   - **Two more in `docs/macd-rsi.md`, read by hand:** the "$30 rule" matches `DEFAULTS` (`macd_rsi_take_profit_dollars` 30, `:23`, `:134`, `:264`). But `:134` says the $30 target "replaces the global $12 quick-profit tier for these lots": that is true for the exit, not for R6, which still tests the $12 tier (F5, #84). The doc's stage list (`:93-104`) names 8 stages of `select_contract`; whether the code now has 12 was not counted here.
> - **Why a plain "grep the docs for numbers" test would be fragile:** most numbers in the docs are history on purpose (CLAUDE.md keeps dated records and adds pointers). A test that fails on any old number would force the history out.
> - **Already built (the pattern to reuse):** `tests/test_night_21_nov_claude_md_entries.py::test_an_override_without_an_entry_was_pinned_to_other_values_than_the_entry_says` (RULES-4) reads values that CLAUDE.md states and compares them with `config.py`. The repo also has `ACKNOWLEDGED_SHADOW_ROWS` (the deliberate paper rows, in code).
> - **Enhancement:**
>   1. Fix the six texts. For a dial that has a paper row, say both values: "built-in 330 (15:00 ET); paper runs a settings row of 385 since 18 Nov 2026".
>   2. A test that reads only marked rows: a doc row whose first cell is a backticked `DEFAULTS` key and whose second cell is a value. It compares that value with `DEFAULTS`, or with `ACKNOWLEDGED_SHADOW_ROWS` / G2's operator list (#95) when the row says "paper". A history line has no such row shape, so it is left alone.
>   3. The test never reads the live settings cache: tests must not read `~/.trading-bot`.
> - **Tests (named after the mistake):** `test_a_doc_table_named_a_value_the_defaults_do_not_hold`; `test_a_module_docstring_named_an_old_cap` (for the six code texts above, by a small list of key and file).
> - **Live check:** none; text only.
> - **Rollback:** revert the text commit.
> - **Touches / needs his word:** text only. Per Working practice, a change to text alone needs no brief. The two docstrings and the comment are in bot-loaded files but change no code.
> - **Depends on / order:** after G2 (#95) if the operator list is built, so the test can read it.

---

<a id="item-99"></a>

| **#99 · G6** · Reviews written from memory, not the table |
|:--|
| Type: FIX · Confidence: C |

**What you gave (detail)**

- **Gap:** Last capability L4 was 5 Oct; the 23 Nov review said 10 Nov. Reviews are being written from memory, not the table
- **Fires:** now
- **Confidence:** C
- **Resolution:** Reviews query the table
- **Type:** FIX
- **Spec (your section 14):** G6 — reviews from the table. The last-L4 line in the review is a query on capability_event.
- **Also in your text:** none.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Your claim, checked against the table (ledger, read-only, 24 Nov 2026):** `SELECT level, count(*), max(at) FROM capability_event GROUP BY level` gives:
>
>   | Level | Rows | Last |
>   |:--|--:|:--|
>   | L4 | 9 | **5 Oct 2026, 17:07:45 UTC (13:07 ET)** |
>   | L3 | 1,050 | 24 Nov 2026, 15:52 ET |
>   | L2 | 523 | 23 Nov 2026, 14:14 ET |
>   | L1 | 1 | 17 Nov 2026 |
>   | L0 | 207 | 24 Nov 2026, 16:00 ET |
>
>   - The 23 Nov review (`docs/research/day-review-2026-11-23.md:82` and `:117`) says "no L4 since 10 Nov", and line 82 labels it **M** (measured). The table says 5 Oct. **Confirmed: the label claimed a measurement that was not made.** Box #52 (D6) holds the right date.
>   - A likely source of the slip (inferred, not checked): `globe_newswire`'s 403 began near 10 Nov, and the date of the cause was written as the date of the level.
> - **Where reviews come from now:**
>   - The scripted review (`scripts/eod_review.py`) reads `capability_event` for ONE day (`research/eod_review.py:896-905`, `load_capability_events`). It never asks "when was this level last reached".
>   - The hand-written day reviews (`docs/research/day-review-<date>.md`) are written in a session. Nothing forces a figure labelled M to come from a query whose text is kept.
> - **Already built:** the per-day capability reader; the bot's process-start rows (`load_process_starts`); the label convention (M, measured; I, inferred).
> - **Enhancement:**
>   1. The scripted review gains one block, "Capability levels": the day's minutes at each level and, for each level, the last time it was reached, from one query on the whole table. Then a hand review cites that line instead of typing a date.
>   2. A rule for the day review (README of `docs/rules-daily`, and the skill text): a figure labelled M carries its query or the script line it came from; a figure with neither is labelled I.
>   3. Correct the 23 Nov review with a dated note (the file stays as the record): "no L4 since 5 Oct 2026 13:07 ET (`capability_event`), not 10 Nov".
> - **Tests (named after the mistake):** `test_the_review_had_no_last_reached_line_for_a_capability_level`; `test_the_last_l4_line_read_the_day_not_the_table`.
> - **Live check:** tonight's review prints "L4 last reached 2026-10-05 13:07 ET" (or a later instant if L4 returns).
> - **Rollback:** revert the script change; text only otherwise.
> - **Touches / needs his word:** the review script and docs only; nothing the bot loads. No paper key.
> - **Depends on / order:** none. D6 (#52) is the cause of L3 (the dead source); this box is only about how the review reports it.

---

<a id="item-100"></a>

| **#100 · G7** · Three numbers for one float |
|:--|
| Type: V · Confidence: V |

**What you gave (detail)**

- **Gap:** Paper account cash ($3,149) vs stated float ($2,000) vs capital setting (1,000): three numbers for one thing
- **Fires:** now
- **Confidence:** V
- **Resolution:** One source of truth for float; R21/R15 read it
- **Type:** V
- **Spec (your section 14):** G7 — float. One setting float_usd read by R21, R15 and the page; the capital-event logic writes it; the boot line prints it.
- **Also in your text:**
  - Section 10, V7: G7 float: which number R21/R15 read (how to close: config, account snapshots).

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Measured (the bot's own dashboard on this machine, `GET /api/account` and `GET /api/webull`, read-only, 24 Nov 2026 about 17:30 ET):** not three numbers but seven.
>
>   | Figure | Value | What it is | Who reads it |
>   |:--|--:|:--|:--|
>   | `capital` setting | $1,000.00 | the seed the book is rebuilt from (`capital.py:137`, `app.py:13624`) | the rebuild; the readiness check's drawdown base (P3-5) |
>   | Contributed (the "float") | $2,000.00 | seed + two deposits ($520.25 on 14 Oct, $479.75 on 4 Nov 2026) | the boot line, the page |
>   | Book cash = equity | $2,324.26 | contributed + realised trading net (+$324.26) | the page |
>   | Reserve | $1,280.57 | profit swept out of the float | the page |
>   | **Float equity = float cash ("trading base")** | **$1,043.69** | book − reserve (`Portfolio.float_equity`, `engine.py`, `_account_state`) | **R2 (40% = $417.48 a trade), R14 (buying power), R15 (deployment)** |
>   | `long_term` envelope | $2,000.00 | `long_term_capital_dollars` | R21 |
>   | Venue balance | $2,754.59 | the Webull paper account's own figure (`broker_balance`) | the page only; "never used as a risk cap" |
>
>   - The $3,149 in your text is the venue balance at another time; it is not used by any rule.
> - **The finding that matters:**
>   - The figure that sizes trades is **$1,043.69**, and nobody quoted it.
>   - The float "never grows" (profit is swept to the reserve), but losses come out of it. So the trading base falls with every net loss after a sweep and never comes back.
>   - R14 then binds before R21's $2,000. Measured refusals (`rejection`, read-only):
>
>     | Day | R14 | R15 | R21 |
>     |:--|--:|--:|--:|
>     | 19 Nov | 211 | 211 | 0 |
>     | 20 Nov | 220 | 247 | 75 |
>     | 23 Nov | 207 | 207 | 89 |
>     | 24 Nov | 195 | 212 | 32 |
>
>     One R14 refusal of 24 Nov reads "cost $850 exceeds buying power $469".
>   - So `long_term` can in fact hold about $1,044 at a time, not $2,000. The $2,000 envelope you set on 27 Oct is not the cap in force.
> - **A stale text found on the way:** `broker_balance_note` on `/api/webull` says the paper account "is funded with about $1,000,000; the mandate above is the operator's $1,000". The balance it sits beside reads $2,754.59, and the float is $2,000. Both numbers in the note are out of date (G5, #98).
> - **Already built:** the capital ledger and its events, the reserve sweep, the float-equity sizing, R21's envelope, the boot line `float $2000.00`, and the page's `capital` block (it shows `starting`, `added`, `contributed`, `book`, `trading_net`).
> - **The decision for you:** which number should cap `long_term`?
>   - **(a) Keep today's behaviour:** the trading base ($1,043.69, falling with losses). Then say so on the page and in CLAUDE.md, and set R21's envelope to read the same figure, so the two cannot disagree.
>   - **(b) Your $2,000:** R14 must read a buying power of contributed − open cost for `long_term` (a change to the money path, paper only), or the reserve must be released into the float (`python -m tbot.capital release-reserve <amount>`, a ledger event; `--dry-run` shows before and after and writes nothing).
>   - Your spec ("one setting `float_usd` read by R21, R15 and the page") is (a) or (b) once you choose the value. My advice: decide this before any change to the stop or the caps, because it, not R21, sets how many lots `long_term` can hold.
> - **Tests (named after the mistake):** `test_the_envelope_and_the_buying_power_named_different_floats`; `test_a_swept_profit_and_a_later_loss_shrank_the_trading_base_without_a_word`; `test_the_broker_balance_note_named_an_old_float`.
> - **Live check:** the page shows one line with the cap in force and its source, and the boot line prints the trading base beside the float.
> - **Rollback:** a settings row for (a); a revert for (b).
> - **Touches / needs his word:** paper buys (R14, R15, R21). Your decision; then a brief, a review and a verifier.
> - **Depends on / order:** before G2 (#95) is closed and before any change to `long_term_max_cost_per_contract`. V7 in your section 10 is answered here: R21 reads `long_term_capital_dollars`; R14 and R15 read the float equity.

---

<a id="item-101"></a>

| **#101 · G8** · Webull limit 300/60 s per endpoint; one shared breaker |
|:--|
| Type: FIX · Confidence: C (vendor docs) · Linked: D10 |

**What you gave (detail)**

- **Gap:** Webull production market-data limit raised 60 to 300 per 60 s per endpoint on 17 Oct 2026 (vendor changelog); the bot's 240 cap and shared breaker were set when the vendor rate limit was "not known"
- **Fires:** now
- **Confidence:** C (vendor docs)
- **Resolution:** Set the cap per endpoint from the published table; keep a 20% margin; stop sharing one breaker across endpoints (limits are per endpoint). Note the vendor warns repeated 429s can cause temporary IP blocking: a candidate cause for the 401 spells (V)
- **Type:** FIX
- **Spec (your section 14):** G8 — rate caps. As D10.
- **Also in your text:**
  - Section 9, this week, step 8: D1-D7, D9-D11, D14, G8: data fixes, breaker per endpoint, clock check
  - Section 10, V8: G8: which Webull endpoints each read uses (display vs non-display, snapshot vs quote) and whether the 401s correlate with 429 bursts (how to close: webull_chain.py, webull_quotes.py, log).

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Same numbers as D10 (#56).** The caps, the measured load (the option window's daily high was 34 to 39 of 240 on 20, 23 and 24 Nov) and the 429 record are in box #56. This box adds the per-endpoint part.
> - **What is already per endpoint (code at `20529576`):** the request windows. `WebullChainBuilder` keeps three limiters, each with its own ledger file under `~/.trading-bot/webull-rate/` (`data/webull_chain.py:2013-2030`):
>
>   | Endpoint | Window | Cap a minute | Vendor figure in CLAUDE.md |
>   |:--|:--|--:|:--|
>   | option snapshot | `option_snapshot.json` | 240 (`:416`) | 300 per 60 s (17 Oct 2026 changelog); your page shows 1,500 |
>   | option contract list | `option_list.json` | 240 (`:547`) | 300 per 60 s |
>   | stock snapshot | `stock_snapshot.json` | 30 (`:521`) | not stated in CLAUDE.md |
>
>   - The SPY/QQQ lane and the TSLA bars have their own windows (`market_bars.json`, `shadow_bars.json`).
>   - So "set the cap per endpoint with a 20% margin" is already true for the two option endpoints (240 = 80% of 300).
>   - The stock cap of 30 is far under any vendor figure in the repository. Where it comes from is not traced here.
> - **What is NOT per endpoint: the breaker.** `WebullQuotes` keeps one failure count and one deadline (`_record_failure`, `data/webull_quotes.py:2593`) for the option snapshot (scan and entry read), the contract list and the stock print. A 429 on any of them opens 900 s for all of them. Since HELD-READ-EVERY-5S the held read waits only 60 s.
>   - The SPY/QQQ lane, the TSLA bars and the watcher's lane have breakers of their own.
> - **429 and 401, checked against the log (read-only):**
>   - Real 429 answers: 1 Oct (3) and 13 Oct (1), both scan bursts. The `HTTP 429` lines of 22-24 Nov are boot lines that describe the rule, not answers.
>   - So **the 401 spells of 20 and 23 Nov did not follow a 429 burst**: there was no 429 in the six weeks before them.
>   - Your "repeated 429s can cause temporary IP blocking" is a candidate cause that this log does not support. V8 is answered: no correlation is possible, because there were no 429s to correlate with.
> - **The design point, said plainly:** your reason to split the breaker (the limits are per endpoint) is right for a single 429. The vendor's IP-block warning is the reason to keep one shared stop when 429s REPEAT, because an IP block hits every endpoint. The held read already has that ladder (60, 120, 300, 900 s).
> - **Enhancement:**
>   1. A 429 holds only its own endpoint for 60 s (then 120, 300, 900 when it repeats with no answer between), the held read's ladder.
>   2. A second 429 from ANOTHER endpoint inside 15 minutes opens the shared 900 s (the IP-block guard).
>   3. A 401 or 403 stays shared (it is about the key or the address, not one endpoint).
>   4. Timeouts stay as R4 counts them.
> - **Tests (named after the mistake):** `test_a_stock_print_429_stopped_the_option_scan_for_900_s`; `test_two_429s_on_two_endpoints_did_not_open_the_shared_stop`; `test_a_401_was_held_on_one_endpoint_only`; `test_r4_send_order_counting_changed_with_the_per_endpoint_hold`.
> - **Live check:** none possible without a 429. The test suite (a fake venue) carries it, and the review's daily line (D10, #56) shows any 429.
> - **Rollback:** a module constant back to "one shared breaker"; no setting (as R4).
> - **Touches / needs his word:** `webull_quotes.py` is bot-loaded, on the data path every price comes through: on his list, with a brief, a review and a verifier (R4's send-order rule must hold).
> - **Depends on / order:** with D10 (#56) and D2 (#48). Low urgency: no 429 in six weeks.

## H. Process

---

<a id="item-102"></a>

| **#102 · H1** · 5 code waves, 24,208 unit tests, 0 money tests |
|:--|
| Type: - · Confidence: - · Linked: E4, E5 |

**What you gave (detail)**

- **Gap:** 5 code waves and 24,208 unit tests in 6 days; 0 money tests
- **Resolution:** Rule: no paper change without (a) a registered arm, (b) 30 paired sessions, (c) a decision rule written before the data
- **Spec (your section 14):** E4 / E5 / H1 — one change per restart, one per week. Where: process + docs/BUILD-STATUS.md. Change: a CHANGE-LEDGER.md row is required for every restart that changes a trading setting or trading code: date, setting/commit, class, decision rule, who approved (one line, quoted), rollback. A pre-restart script refuses to restart if more than one row is dated for that restart with class in {buys, sells, price}. Tests: script unit. Class: process.
- **Also in your text:**
  - Decisions list, #4: One paper change per week, Sunday restart, pre-registered (default if no answer: confounded changes continue; row: E4, E5, H1).
  - Other rows or specs that name it: E4, E5.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Same decision as #4 (OD4), with E4 (#67) and E5 (#68).** The version history (`long_term` versions 2, 3 and 4 in five sessions) and the confound of 24 Nov are measured in those boxes. This box adds what is new.
> - **Your counts, checked (repo, read-only, 24 Nov 2026):**
>   - 1,486 test files and 19,188 `def test_` functions. Parametrized cases make more, so your 24,208 collected tests is plausible; it was not re-run here.
>   - 49 merges on `base_tsla` since 18 Nov (first parent).
>   - "0 money tests" is right in this sense: every test proves what the code does, and none measures whether a change made or lost money. A money result needs paired sessions (#4, R-J #126), not a unit test.
> - **A fact that changes the plan:** the change ledger built for exactly this on 21-22 Nov (W3-REVIEW: `tbot.ops.change_ledger`, append-only `<data_dir>/change_ledger.jsonl`, with the states `planned`, `written` and `live`, where `live` is the first bot start after the write, read from the bot's own `process start` rows) **does not exist in the live data folder.** No `~/.trading-bot/change_ledger.jsonl`, so `scripts/daily_rule_review.py` has never run there. And no `rule_loop.sqlite3`: the nightly loop has never run either. So none of the three money-measuring tools built this week has produced a row.
> - **Enhancement (reuse, do not add a second ledger):**
>   1. Extend `change_ledger` with a `paper` kind, for a paper setting or a bot-loaded code change. It stores the key or the commit, its class (buys, sells, price, data, display), the decision rule written before the data, your approval quoted with its time, and the rollback.
>   2. The ledger already finds the `live` instant from the bot's starts, so every paper change gets the restart it went live at, with no hand step.
>   3. A check script, `scripts/restart_check.py`, run before any restart we plan and at every merge of bot-loaded code. It refuses (exit 1) when more than one `paper` row of class buys, sells or price would go live at the same start. The 06:00 kickstart cannot be blocked (launchd starts what is on disk), so the check belongs at the merge.
>   4. A boot line names the `paper` rows that went live at this start.
>   5. Your markdown `docs/CHANGE-LEDGER.md` can be generated from the JSONL for reading, not written by hand.
> - **Your rule (a) to (c), said plainly:** a registered arm, 30 paired sessions and a decision rule written first would have held back every paper change of the last two weeks. That includes the 15% stop trial and the profit floor you asked for by name. It is your decision #4. Option: the rule binds a change that is meant to stay; a dated trial like the 15% week is allowed if its end date and its decision rule are in the row before it goes live.
> - **Tests (named after the mistake):** `test_two_paper_changes_went_live_at_one_restart`; `test_a_paper_change_had_no_decision_rule_before_its_data`; `test_a_paper_row_was_marked_live_at_a_restart_that_did_not_load_it`.
> - **Live check:** after the next restart, `change_ledger.jsonl` exists and holds one `paper` row marked `live` with that start's instant.
> - **Rollback:** the script and the row kind are additive; revert them.
> - **Touches / needs his word:** process. The bot reads the same file through `tbot.learning.change_ledger_door` (from `config_sync`), and that door acknowledges only shadow `setting` and `retro` rows, so a `paper` row must be ignored there; add `test_a_paper_row_acknowledged_a_paper_setting_in_config_sync`. Bot-loaded, so on his list.
> - **Depends on / order:** your decision #4, then E4 (#67), E5 (#68), R-J (#126) and INV-10 (#163).

---

<a id="item-103"></a>

| **#103 · H2** · Rule decisions at 02:00-03:00 |
|:--|
| Type: - · Confidence: - |

**What you gave (detail)**

- **Gap:** Rule decisions at 02:00-03:00 under "make no mistakes"
- **Resolution:** Decisions in a written weekly review, daytime, with the numbers in front of you
- **Spec (your section 14):** no spec for this row in section 14.
- **Also in your text:** none.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **No code holds this today; it is a process gap.** Your section 14 has no spec for it.
> - **Measured (the session transcripts, read-only; your own typed messages only, not agent reports or skill prompts; since Mon 16 Nov 2026):** 522 messages, 66 of them (13%) between 00:00 and 04:59 ET. The paper decisions of the last week that went live in the morning after a night message (each quoted in CLAUDE.md with its time):
>
>   | Your words (ET) | What went live, and when |
>   |:--|:--|
>   | Tue 17 Nov 22:50:57, "yes to all" | rows L1 to L10 read as approved (the held read in `act`, batch B, D4 and D5 among them) |
>   | Wed 18 Nov 22:50, "can you push the long term changes for paper aswell?" | LONG-TERM-SAME-DAY and PAPER-LOSS-HALTS-OFF; restart 19 Nov 06:18 |
>   | Sat 21 Nov 23:56:30, "complete evetything dont ask for muy permission ..." | the second wave without asking |
>   | Sun 22 Nov 02:29:56, "Try completing bottle. I have approved and everything." | wave 3 built through the night; `long_term` version 3 from 22 Nov 09:12 |
>   | Tue 24 Nov 03:04:26, "Maybe let's have the stop loss of 15%, not 20%." | the 15% stop row written 03:05:51; live at the 06:00 restart |
>   | Tue 24 Nov 03:13:23 and 03:14:28, "I want these rules to be added. by tomorrow morning open" / "I want everything to be moved. And restarted before the market opens." | wave 5 (ten items, the profit floor among them); live 07:04 |
>
>   - Your gap is confirmed. The 15% stop went live 3 hours after the message that set it, and wave 5 four hours after the message that moved it.
> - **What already helps:** your rule of 22 Nov 23:40:52 ET (list the changes first, act after your yes) and the approval gate of the daily review (`scripts/approve_shadow_steps.py`, his words, his terminal). Neither looks at the hour.
> - **Enhancement (process; it binds you, so it is your decision):**
>   1. A paper change approved between 22:00 and 06:00 ET is recorded as `planned` in the change ledger (H1, #102) and does not go live until you confirm it again in daytime (outside 22:00-06:00).
>   2. The restart check of #102 refuses a `paper` row whose only approval is a night one. Shadow steps are not held this way.
>   3. One written weekly review on Sunday, daytime: the numbers of the week, every planned change, your yes or no on each (your resolution). It is the same document as the Sunday restart of decision #4.
>   4. Exceptions: a fix that only stops a loss (a rollback row, a pause) is never held. You can say "now" in words, recorded with its time.
> - **Tests (named after the mistake):** `test_a_paper_change_approved_at_0300_went_live_at_0600`; `test_a_rollback_row_was_held_for_a_daytime_confirmation`.
> - **Live check:** the next night approval shows as `planned` in the ledger and in the morning boot line ("1 paper change waits for a daytime yes").
> - **Rollback:** delete the rule from the check script; nothing in the bot changes.
> - **Touches / needs his word:** process only. It is a rule on your own decisions, so only you can adopt it.
> - **Depends on / order:** H1 (#102), the change ledger in use; decision #4 (#4).

---

<a id="item-104"></a>

| **#104 · H3** · 'Make it trade' against learning |
|:--|
| Type: - · Confidence: - |

**What you gave (detail)**

- **Gap:** "Make it trade" and "never stop trading" conflict with learning: a trade is data only if it is graded correctly (E2); otherwise it is cost
- **Resolution:** Fewer, correctly graded trades beat more trades
- **Spec (your section 14):** no spec for this row in section 14.
- **Also in your text:**
  - Decisions list, #11: Accept this as the rule: "flat by evidence" is a trade; the bot does not have to trade every day (default if no answer: "make it trade" keeps generating cost, not data; row: 13.6, H3).

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **No code holds this; it is a rule about what counts as progress.** Your section 14 has no spec for it.
> - **Measured: what a trade costs (`trade_postmortem` through the view `long_term_trades`, read-only; the same-day era, 19-24 Nov 2026):** 25 `long_term` lots, net -$285.28. On the 19 lots with a complete cost split:
>
>   | Part | Dollars |
>   |:--|--:|
>   | Stock move (delta) | +175.73 |
>   | Volatility | +296.20 |
>   | Decay | -23.91 |
>   | **Spread paid** | **-637.50** (about $33.55 a lot) |
>   | Fees | -3.28 (all 25 lots) |
>
>   - The spread alone was larger than the whole loss. Each extra trade with no edge adds about $34 of cost. This is your point in dollars: a trade that is not graded correctly is cost, not data.
> - **Where "make it trade" lives in the code today:**
>   - Rule 4 of the daily review: "A shadow strategy with no trade gets a looser rule" (`docs/rules-daily/README.md:37`, your words of 21 Nov 19:40:04 ET). DR-LEARN (22 Nov) already narrowed it: a no-trade day first says why, and loosens only a dial whose one step would let at least one RECORDED near-miss through (reach ≥ 1). A day with no near-miss gets no step.
>   - The lenient shadow rows of 18 Nov 14:19 ET and the what-if row ceiling of 400 a day (DESK-SHADOW-BAR): they make rows, and the rows are graded at a flat one-hour hold (E2, #65), so many of them are not the trade the strategy would make.
>   - For paper: R7 off for `long_term` (PAPER-LOSS-HALTS-OFF) allows up to 10 entries a day.
> - **Your resolution against the code:** the reach rule is the code form of "flat by evidence": with no near-miss, no step is taken and the day file says "no step because ...". What is missing is the word for it: the day file and the review call it a no-trade day, not a "flat by evidence" day, and the learner counts it as nothing.
> - **Enhancement:**
>   1. Adopt your decision #11 in words: in `docs/rules-daily/README.md` rule 4 and in the skill text, a day with no near-miss is recorded as "flat by evidence" and is a result, not a failure.
>   2. The day JSON gets one field per strategy, `flat_by_evidence: true|false`. Then a later reader can count flat days apart from missed days.
>   3. No change to paper: whether `long_term` should trade less is a separate decision (C1, @one_lot; R7 off).
> - **Tests (named after the mistake):** `test_a_day_with_no_near_miss_was_called_a_failed_no_trade_day`; `test_a_flat_by_evidence_day_stepped_a_dial`.
> - **Live check:** the next day file with a quiet strategy says "flat by evidence: no near-miss recorded; no step".
> - **Rollback:** text and one JSON key; revert.
> - **Touches / needs his word:** the review script only (not bot-loaded). The rule itself is your decision #11.
> - **Depends on / order:** E2 (#65), because correct grading is what makes a trade data. 13.6 (#153) states the same rule.

---

<a id="item-105"></a>

| **#105 · H4** · 'Never mess a working rule' cannot be applied |
|:--|
| Type: - · Confidence: - |

**What you gave (detail)**

- **Gap:** "If a rule is working, never mess it" cannot be applied: nothing has enough data to be called working
- **Resolution:** Define "working" as a number: n >= 30 windows, lower confidence bound > 0 after fees
- **Spec (your section 14):** no spec for this row in section 14.
- **Also in your text:** none.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where "working" lives in the code today:** the profit lock of the daily review (DR-MONEY, 22 Nov 2026; `research/rule_review.py`, `profit_lock`, `PROFIT_LOCK_MIN_TRADES` = 1). It reads your 22 Nov words "if a rule is working and making money never mess it" as: on every basis that has a trade, the net is above zero in the independent windows AND in the raw rows, over the clean sessions of the last 10. **No floor**: one clean session at +$0.01 locks a strategy. What-if dollars are before fees.
> - **Your definition against the built one:**
>
>   | | Built (DR-MONEY) | Your H4 |
>   |:--|:--|:--|
>   | Sample | at least 1 independent trade | n ≥ 30 windows |
>   | Test | net > 0 | lower confidence bound > 0 |
>   | Costs | before fees (what-if) | after fees |
>
>   - Your version is the one section 5 asks for ("nothing adapts below its sample floor", 30).
> - **Measured: what qualifies today (ledger, read-only; boxes #4, #68, #86 and the DR-MONEY entry):**
>   - `long_term` same-day era: 25 lots, -$285.28.
>   - `opening_drive`: judged at 31 windows, 10 right, refused.
>   - `signal_desk`: 12 windows since 19 Nov.
>   - `macd_rsi`: 7 graded rows ever.
>   - **Nothing reaches n = 30 with a positive bound.** Your claim is confirmed: no rule can be called working. The built lock locks nothing today either (the drive and the desk are "not in profit" on its own reading).
> - **What changes if your definition replaces the built one:** the lock would bind nothing until a strategy has 30 independent windows (months for the drive and the desk, longer for `macd_rsi`). Until then, the review's other rules decide (the reach rule, the money verdict, the failed-step block). That is more steps, not fewer; say so before you choose it.
> - **Enhancement:**
>   1. `profit_lock` takes your definition: `PROFIT_LOCK_MIN_TRADES` 30 (independent windows on one basis), a one-sided lower bound above zero (the review's own t statistic, `practice_splits.T_STAR` 2.0, or the loop's bootstrap), after modelled costs: for what-if rows, the entry spread and the $0.12 round-trip fees taken off each window.
>   2. The day file prints, for each strategy, "working: no (n of 30; bound $x)". Then the word has one meaning everywhere.
>   3. Paper `long_term` gets the same line (record only; its rules change only on your word).
> - **Tests (named after the mistake):** `test_a_strategy_with_one_lucky_session_was_called_working`; `test_working_was_judged_before_fees`; `test_the_day_file_and_the_lock_disagreed_on_working`.
> - **Live check:** tonight's day file says "working: no" for every strategy, with its n and its bound.
> - **Rollback:** the constants back to 1 and "net > 0" (two lines in `rule_review.py`).
> - **Touches / needs his word:** the review only (not bot-loaded). It changes how your 22 Nov words are read, so it is your decision.
> - **Depends on / order:** E2 (#65) for correct what-if grades, before the bound means much.

---

<a id="item-106"></a>

| **#106 · H5** · The system reviews itself |
|:--|
| Type: - · Confidence: - |

**What you gave (detail)**

- **Gap:** Five research agents wrote the report; one agent claim was wrong (the drive break-even). The system reviews itself
- **Resolution:** An independent verifier on every review, with repo access and no stake in the build
- **Spec (your section 14):** no spec for this row in section 14.
- **Also in your text:** none.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **What exists:** CLAUDE.md "Working practice" puts an adversarial review and an independent verifier (who runs the code and puts known defects back) on every CODE change, and the waves of this week went through them. Nothing like it applies to a RESEARCH report or a day review: they are written and read in the same session. G6 (#99) shows one result: a figure labelled M that no query produced.
> - **Measured, in this file itself:** going through your register against the code at `20529576` found claims that are out of date or do not hold. Each is in its box:
>   - A3 (#14): the bar open has equalled the vendor open on every logged session since 14 Oct.
>   - A8 (#19): R22 already blocks the opposite side; 37 refusals on 24 Nov.
>   - B7 (#30): must-fill would not help; the overshoot comes from seeing the bid late.
>   - B12 (#35): a cap at "paid minus one tick" blocks the floor's own first offer.
>   - B1 and R-G (#24, #123): a 2% spread cap would refuse 29 of the 30 recorded entries.
>   - F2 (#81): the down leg was removed on evidence.
>   - D2 (#48), D16 (#62), F6 (#85, the gate is in `exits.py`, not `macd_rsi.py`), F11 (#90, no what-if can be staged inside the flatten), G8 (#101, the 429 lines of 22-24 Nov are boot text).
>   - My own boxes needed corrections too: #92 first said the rule loop's S1 screen was built (it is not), and #100 named a wrong command. So the gap is real on both sides: one writer checking its own text misses things.
> - **Your resolution, built on what exists:**
>   1. A research report or a day review that will be acted on gets one independent verifier before it is used: a fresh agent with repo and read-only ledger access, given the report and not its author's notes. It re-derives every load-bearing number from the query or the script line named beside it, and returns CONFIRMED, WRONG (with the right figure) or NOT CHECKABLE for each.
>   2. The report shows the verdicts beside the figures. A figure with no query or script beside it is labelled I (inferred), as G6 proposes.
>   3. "No stake in the build": the verifier gets the report and the repo, never the author's conversation (the pattern of the code verifiers here).
> - **For this file:** when the 174 boxes are done, run one verifier over the load-bearing figures of the boxes (the tables and the counts). It costs tokens, so it waits for your yes.
> - **Tests:** none (process). A check script can still find figures with no source: `scripts/check_report_sources.py <file>` lists every number in a table with no query or path in its row (a simple text rule).
> - **Live check:** the next day review carries a verifier line ("12 figures: 11 confirmed, 1 wrong, corrected").
> - **Rollback:** none needed.
> - **Touches / needs his word:** process; each verifier run costs tokens (your call).
> - **Depends on / order:** G6 (#99).

---

<a id="item-107"></a>

| **#107 · H6** · Approvals read from chat transcripts |
|:--|
| Type: - · Confidence: - |

**What you gave (detail)**

- **Gap:** Operator instructions are read from chat transcripts ("can you push the long term changes for paper aswell?" read as approval of two items)
- **Resolution:** Every paper change has a written one-line approval naming the setting and value
- **Spec (your section 14):** no spec for this row in section 14.
- **Also in your text:** none.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Your example, checked in CLAUDE.md (LONG-TERM-SAME-DAY and PAPER-LOSS-HALTS-OFF, 18 Nov 2026):** your words at 22:50 ET were "can you push the long term changes for paper aswell?". CLAUDE.md says plainly that they were read as answer "(a)" to a question listed at 21:58 ET and covering two items (the same-day sale, and no loss halts plus R7 off for `long_term`): "That is a reading: he wrote a question, not '(a)'". Both went live at the 19 Nov 06:18 ET restart. **Confirmed.**
> - **How often this happened (CLAUDE.md, the readings it records):** most paper changes of the last two weeks rest on a stated reading, not on words that name the setting:
>   - "yes to all" (17 Nov) for ten rows;
>   - "everything is good" (21 Nov 18:28:57 ET) for a table of rows;
>   - "Whatever I told you, yes" (19:54:12 ET) as "all advice";
>   - "I'm good with what all you suggested" (24 Nov 03:04:26 ET) for items 1 to 17, and the profit floor's numbers, which you "did not change".
>   - The 15% stop is the one recent paper change where your words name the setting and the value ("Maybe let's have the stop loss of 15%, not 20%.").
> - **What exists:**
>   - CLAUDE.md requires your words quoted with their time and the reading said plainly. That records the reading but does not stop a wide one.
>   - The daily review's approval gate (`scripts/approve_shadow_steps.py <change id> ... --words "<his words>"`, DR-LEARN) records your words per change id, but only for shadow steps, and a session can type them under a pseudo-terminal (the gate "records his words and does not lock").
>   - Your rule of 22 Nov 23:40:52 ET: changes are listed first and wait for your go-ahead.
> - **Enhancement (your resolution, on the ledger of H1, #102):**
>   1. Every `paper` row of the change ledger carries an approval line that names the key or the commit and the value, in your words, with its Eastern time.
>   2. The restart check (#102) refuses a `paper` row whose approval does not contain the key's name or the value: a bare "yes", "go" or "yes to all" is not enough for a paper row. It is enough for a shadow step on a listed change id.
>   3. The approval is written by you in your terminal (the pattern of `approve_shadow_steps.py`), or copied verbatim from the transcript with its timestamp by the session, and marked which.
>   4. The day's list shows one line per paper change, so a one-word answer can name it: "yes 3" for item 3 of a numbered list still names one change.
> - **Tests (named after the mistake):** `test_a_paper_change_went_live_on_a_yes_to_a_table`; `test_an_approval_that_named_no_setting_was_accepted_for_a_paper_row`; `test_a_numbered_yes_was_read_as_approval_of_two_items`.
> - **Live check:** the next paper change shows its approval line in the ledger and in the boot line.
> - **Rollback:** the check is a script; remove the rule from it.
> - **Touches / needs his word:** process. It binds how you approve, so it is your decision.
> - **Depends on / order:** H1 (#102) and H2 (#103): one approval rule, one ledger, one check.

## 10. Not verified (needs the repo and ~/.trading-bot)

---

<a id="item-108"></a>

| **#108 · V1** · Independent read of every C claim against the code |
|:--|
| Type: V (verify) · Linked: all C claims |

**What you gave (detail)**

- **Item:** Every C claim above relies on the report's reading of the code. The report's agents were wrong once (drive break-even)
- **How to close:** Independent read of long_term.py, long_term_exits.py, engine.py entry/exit paths, rules.py

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **This file is that read, done once.** Boxes #1 to #107 read each claim of your rows A to H and OD against the code at `20529576` (`paper_trading/compute/long_term.py`, `paper_trading/risk/long_term_exits.py`, `engine.py`, `risk/rules.py`, `risk/exits.py`, `data/webull_*.py`, `app.py`, `learning/shadow.py`, the review modules), and measured with read-only queries where a number was at stake.
> - **Claims that did not fully hold** (the rest agree with the code, or the box adds to them):
>
>   | Box | Row | What the code or the data says |
>   |:--|:--|:--|
>   | #14 | A3 | out of date: the bar open equalled the vendor open on every logged session since 14 Oct |
>   | #19 | A8 | partly out of date: R22 already blocks the opposite side (37 refusals on 24 Nov) |
>   | #20 | A9 | partly: the "one missing 09:30 bar" case happened once in 42 days |
>   | #24 | B1 | a 2% spread cap would refuse 29 of the 30 recorded entries |
>   | #29 | B6 | partly: the 1-hour 1-sigma of these 12 days is about $4.56, not $2.5-$3 |
>   | #30 | B7 | must-fill would not help; the overshoot comes from seeing the bid late |
>   | #35 | B12 | a cap at "paid minus one tick" blocks the floor's own first offer |
>   | #47, #48 | D1, D2 | partly out of date: the held read already serves held contracts and waits 60 s after a 429 |
>   | #56 | D10 | partly out of date: the vendor's limit is published; the cap is 80% of it |
>   | #61 | D15 | partly built |
>   | #62 | D16 | the LaunchAgent works; 21 Nov was missed because the host was asleep on battery |
>   | #66 | E3 | partly: the spread IS in the what-if price; fees are not |
>   | #81 | F2 | the down leg was removed on evidence, not by mistake |
>   | #85 | F6 | the profit gate is in `risk/exits.py:2557-2569`, not in `macd_rsi.py` |
>   | #90 | F11 | the engine already stops every proposer from 12:39 on 27 Nov |
>   | #94 | G1 | the spec's line 1381 is inside R17 (it starts at 1261); a picker fix wins back 7 of 16 sessions |
>   | #101 | G8 | the windows are already per endpoint; only the breaker is shared |
>
> - **What this read is not:** independent of every error. It is one reader, and #106 lists my own corrections (#92, #100). So it closes V1 for the claims as written, and it does not replace the verifier of H5 (#106).
> - **Enhancement:** run the H5 verifier on this file's tables and counts after the 174 boxes are done (your yes; it costs tokens).
> - **Tests:** none (a read).
> - **Touches / needs his word:** none for the read; the verifier run is your call.
> - **Depends on / order:** H5 (#106).

---

<a id="item-109"></a>

| **#109 · V2** · D12: the 13:08 sandbox reconcile timeout |
|:--|
| Type: V (verify) · Linked: D12 |

**What you gave (detail)**

- **Item:** D12 13:08 sandbox reconcile timeout
- **How to close:** log

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Closed in D12 (#58), from the log (read-only, 24 Nov 2026, 13:08:33 to 13:09:41 ET):**
>   - At 13:08:38, three option-snapshot requests to the market-data host timed out.
>   - At 13:08:45, 16 of 19 news feeds missed the news stage's 5 s cap.
>   - At 13:08:48, the reconcile on the sandbox host timed out.
>   - At 13:09:41, the next cycle reconciled normally ("the venue reports 73 order(s)").
>   - Cause (inferred): two Webull hosts and 16 unrelated news hosts failed in the same 10 seconds, which points to this machine's network for about one cycle, not to the sandbox.
>   - Effect: one cycle with no reconcile and no chain; nothing was bought or sold in that minute.
> - **How often (log):** reconcile failures on 6, 9 to 13, 16 and 24 Nov, 1 to 5 lines a day.
> - **Left open:** whether the machine's network or the home router caused the 10-second stall is not in any log the bot keeps. To tell next time, the enhancement of #58 (one cycle line "network-wide stall: N hosts failed in this cycle") would name the minute. A host-level check (a ping log) is outside the bot.
> - **Enhancement, tests, rollback, touches:** as #58.

---

<a id="item-110"></a>

| **#110 · V3** · D13: the 10:09 entry read with no order |
|:--|
| Type: V (verify) · Linked: D13 |

**What you gave (detail)**

- **Item:** D13 10:09 entry read with no order
- **How to close:** order_events, log

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Closed in D13 (#59), from the log and the ledger (read-only, the cycle that began 10:08:59 ET, 24 Nov 2026):**
>   - At 10:09:07 the entry read of `TSLA261218P00330000` was usable: the chain ask was 5.25 and the read ask was 5.25, 1.9 s old.
>   - Every rule then ran again on the fresh quote, and **R6 (the cost gate) refused it**. The `long_term_prediction` row of that cycle has `risk_allowed` 0 and `refusing_rule` R6, and the cycle line says `cand 1 rejected R6`.
>   - The next minute R6 refused the 345 put the same way ("target $116 a contract ... below 4x friction ($120)").
>   - So no order was sent, as designed.
> - **What was missing:** the entry-read line says "usable" and does not say what followed. The refusal is in the cycle line and the prediction row, which do not name the read.
> - **Enhancement, tests, rollback, touches:** as #59 (one log line names the rule that refused after the read).

---

<a id="item-111"></a>

| **#111 · V4** · D15 and D16: settings source at boot; launchd plist |
|:--|
| Type: V (verify) · Linked: D15, D16 |

**What you gave (detail)**

- **Item:** D15 settings source at boot; D16 launchd plist
- **How to close:** host

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **D16, the plist: closed in #62.** `~/Library/LaunchAgents/ai.wybe.tbot.morning-restart.plist` runs `launchctl kickstart -k gui/501/ai.wybe.tbot` at 06:00 every day. launchd reported `state = active`, `last exit code = 0`. The bot's own `process start` rows show starts at 06:00 on 18, 19, 20, 22 and 23 Nov and at 06:03:58 on 24 Nov. The one miss, **Sat 21 Nov**, was the host asleep on battery at 06:00 (power log: "DarkWake from Deep Idle ... Using BATT (Charge:49%)" at 05:42:33); the bot started at 06:44:16 when the host woke. The agent works; the host must be awake and on power at 06:00.
> - **D15, the settings source at boot: closed in #61.** Every settings load names its source. 19, 20, 23 and 24 Nov: about 230 to 320 loads a day, all "from postgres". "From local cache" appears 4 times in the whole log (17, 23 and 30 Oct at boot, and one undated line). The open part is the alarm: a load from the cache is logged at INFO, the same level as a normal load (#61's enhancement makes it a WARNING and a page item).
> - **Left for the host (your action, not the bot's):** keep the Mac on power overnight, or set a scheduled wake before 06:00 (System Settings, or `pmset repeat wakeorpoweron`). Changing power settings is a system setting; I do not change it.
> - **Enhancement, tests, rollback:** as #61 and #62.

---

<a id="item-112"></a>

| **#112 · V5** · E7: recompute the standard error from the ledger |
|:--|
| Type: V (verify) · Linked: E7 |

**What you gave (detail)**

- **Item:** E7 standard error: recompute from per-lot P&L in the ledger
- **How to close:** trade_postmortem

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Closed in E7 (#70), recomputed from the ledger (after fees, read-only, 24 Nov 2026):**
>   - All 39 `long_term` round trips: **+$782.83**, mean +$20.07 a lot, standard error $28.51, t = 0.70. The standard error of the SUM is about $1,112.
>   - Without the operator Sells: +$448.50 (34 lots, mean +$13.19 ± $32.38).
>   - Clustered on the session (#70), the error is wider again.
>   - So the total is well inside one to two standard errors of zero. Your statement holds: the record cannot tell an edge from none.
> - **Where a standard error is shown today:** only in the exit-arms report (`_clustered_se`, `web/api.py:7378`). The daily review prints n and a noise word and no error; the strategy totals of the page print a net and no error.
> - **Enhancement, tests, rollback:** as #70 (a session-clustered error beside every money total that a decision reads).

---

<a id="item-113"></a>

| **#113 · V6** · E13: desk row-loss rate since the attribution table |
|:--|
| Type: V (verify) · Linked: E13 |

**What you gave (detail)**

- **Item:** E13 row-loss rate since the attribution table
- **How to close:** shadow_prediction

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Closed in E13 (#76), from the ledger (read-only):**
>   - `shadow_prediction_also` (the desk rows displaced by the key `(cycle_at, occ_symbol)`): 54 on 23 Nov and **140 on 24 Nov**, held by `opening_drive_confidence_refused` and, on 24 Nov, also by `macd_rsi`.
>   - The reading fates of 24 Nov (wave 5, F10): `row_written` 393, `displaced` 140, `duplicate_contract_in_cycle` 43, `no_contract:no_side_rows` 46, and more. Their sum, 622, equals the day's 622 desk readings.
>   - **Row-loss rate on 24 Nov:** 140 displaced of 622 readings, 22.5%. Of the 533 readings that reached a written or displaced row, 26.3% lost the row.
> - **Why the key stays narrow:** "a second graded row would count one trade twice" (W2-RECORDS). The displaced rows are kept for attribution, never graded.
> - **What is still open:** whether the displaced readings differ from the kept ones (#76). They are the cycles where the drive held the same contract, so the desk's graded record may leave that regime out.
> - **Enhancement, tests, rollback:** as #76.

---

<a id="item-114"></a>

| **#114 · V7** · G7: which float number R21 and R15 read |
|:--|
| Type: V (verify) · Linked: G7 |

**What you gave (detail)**

- **Item:** G7 float: which number R21/R15 read
- **How to close:** config, account snapshots

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Closed in G7 (#100).** R21 reads `long_term_capital_dollars` ($2,000, a settings row; `long_term_open_cost` summed fresh for each candidate). R15 and R14 read the float equity of the bot's own book: **$1,043.69** on 24 Nov (book $2,324.26 less the reserve $1,280.57; `Portfolio.float_equity`, `Engine._account_state`). R2's per-trade cap is 40% of that, $417.48 (`/api/account`, `per_trade_cap_basis`).
> - **The venue balance** (Webull paper account, $2,754.59 on 24 Nov) is read by no rule; the page shows it with a note that is out of date (#100).
> - **What it means:** R14 binds before R21. On 24 Nov R14 refused 195 times and R21 32 times; one R14 refusal read "cost $850 exceeds buying power $469".
> - **Enhancement, decision, tests:** as #100 (your decision: which number caps `long_term`).

---

<a id="item-115"></a>

| **#115 · V8** · G8: which Webull endpoints each read uses; 401 against 429 |
|:--|
| Type: V (verify) · Linked: G8 |

**What you gave (detail)**

- **Item:** G8: which Webull endpoints each read uses (display vs non-display, snapshot vs quote) and whether the 401s correlate with 429 bursts
- **How to close:** webull_chain.py, webull_quotes.py, log

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Which endpoint each read uses (`data/webull_quotes.py`, the nine SDK call sites at `20529576`):**
>
>   | Read | Method | SDK call | Window (ledger file) |
>   |:--|:--|:--|:--|
>   | the chain scan | `snapshot` (`:2860`) | `get_option_snapshot` | `option_snapshot.json` |
>   | the scan's parallel requests and the `long_term` entry read | `snapshot_attempt` (`:2925`) | `get_option_snapshot` | `option_snapshot.json` |
>   | the held read and the 5 s watch | `_held_request` (`:3336`) | `get_option_snapshot` | `option_snapshot.json` |
>   | the stock print | `stock_snapshot` (`:3034`) | `get_snapshot` (stock category) | `stock_snapshot.json` |
>   | the watch's stock print | `watch_stock_snapshot` (`:3430`) | `get_snapshot` | `stock_snapshot.json` |
>   | the contract list | `:2989` | `list_option_contracts` | `option_list.json` |
>   | the TSLA bars | `stock_bars_fetch` (`:3875`) | `get_batch_history_bar` | no ledger file; its own breaker (`_bar_breaker_open`) |
>   | the watcher's bars | `shadow_bars_fetch` (`:3998`) | `get_batch_history_bar` | `shadow_bars.json` |
>   | SPY and QQQ | `market_bars_fetch` (`:4108`) | `get_batch_history_bar` | `market_bars.json` |
>
>   - Display or non-display: nothing in the code says which tier the key has (the market-lane entry says "the tier of his key is not known"). Your Webull page is the place to read it.
> - **401 against 429 (log, read-only):** the real 429 answers are on 1 Oct (3) and 13 Oct (1), both scan bursts. The `HTTP 429` lines of 22 to 24 Nov are boot text describing the rule. So no 429 came in the six weeks before the 401 spells of 20 and 23 Nov, and **they cannot be linked to 429 bursts.** The vendor's IP-block warning is not supported by this log (G8, #101).
> - **Enhancement, tests:** as #101 and D2 (#48).

---

<a id="item-116"></a>

| **#116 · V9** · Did the 24 Nov 12:45 call close, and at what |
|:--|
| Type: V (verify) · Linked: all C claims |

**What you gave (detail)**

- **Item:** Whether the 24 Nov 12:45 call closed and at what (report cut at 13:47)
- **How to close:** ledger

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Yes, it closed (ledger, read-only, `long_term_trades` with each lot's fills and its exit reason, 24 Nov 2026):**
>
>   | Lot | Contract | Bought (ET) | Paid | Sold (ET) | Sold at | Reason | Net |
>   |:--|:--|:--|--:|:--|--:|:--|--:|
>   | 102 | TSLA261218C00415000 | 09:34:58 | 10.00 | 10:07:07 | 8.15 | stop | -185.13 |
>   | 103 | TSLA261218P00350000 | 10:14:10 | 8.95 | 10:28:10 | 10.45 | target | +149.86 |
>   | 105 | TSLA261218P00325000 | 10:28:15 | 5.60 | 12:40:36 | 4.75 | stop | -85.12 |
>   | 104 | TSLA261224P00330000 | 11:37:31 | 8.00 | 12:12:27 | 6.80 | stop | -120.13 |
>   | **106** | **TSLA261218C00415000** | **12:45:38** | **9.45** | **15:02:53** | **8.00** | **stop** | **-145.13** |
>   | 107 | TSLA261218P00350000 | 15:21:53 | 9.90 | 15:41:09 | 9.50 | same-day sale | -40.13 |
>
>   - The 12:45 call is lot 106: stopped at 15:02:53 ET at $8.00, -15.3% on the price paid, **-$145.13** after fees.
>   - A put bought at 15:21:53 was sold at the session end.
>   - **The day: 6 lots, -$425.78.** All 39 `long_term` lots: +$782.83. The same-day era (19 to 24 Nov, 25 lots): -$285.28.
> - **Your report's status row 9** (cut at 13:47 ET) can now be closed with these figures (`docs/research/strategies-full-report-2026-11-24.md`; it is in the pending list).

## 12. Hard rules to avoid future losses

---

<a id="item-117"></a>

| **#117 · R-A** · No long_term entry before 09:45 or after 15:29 |
|:--|
| Type: hard rule (section 12) · Linked: A10 |

**What you gave (detail)**

- **Rule:** No long_term entry before 09:45 ET and none after 15:29
- **Removes:** first-candle noise entries (3 of 3 lost); already has the 15:29 side
- **Your section 12 note:** these hard rules ship without an arm: they remove failure modes, not bets.
- **Your section 14 names it in the spec of:** A10.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Same rule as A10 (#21); the code, the measurement and the arm are there.** Key facts:
>   - The start is the constant `DIRECTION_FIRST_ENTRY_MIN = 1.0` (`paper_trading/compute/long_term.py:130`, 09:31 on a full day), pinned by `test_long_terms_own_direction_numbers_are_pinned`.
>   - The 15:29 side already exists (`LONG_TERM_LAST_ENTRY_BUFFER_MIN`, LONG-TERM-SAME-DAY).
> - **The "3 of 3 lost", checked again (ledger, read-only, all 39 lots, 4 to 24 Nov 2026):** 6 lots were bought before 09:45 ET:
>
>   | Lot | Day | Bought (ET) | Net |
>   |:--|:--|:--|--:|
>   | 71 | 5 Nov | 09:32:19 | +124.86 |
>   | 72 | 5 Nov | 09:39:19 | +199.86 |
>   | 73 | 6 Nov | 09:35:07 | +164.86 |
>   | 83 | 19 Nov | 09:33:12 | -190.13 |
>   | 98 | 23 Nov | 09:38:08 | -215.13 |
>   | 102 | 24 Nov | 09:34:58 | -185.13 |
>
>   - It is 3 of 3 lost in the same-day era, and 3 wins and 3 losses on the whole record (-$100.81). n = 6 settles nothing.
> - **The conflict in your text, said plainly:**
>   - Section 12 ships R-A as a hard rule "without an arm" because it "removes a failure mode, not a bet".
>   - Your own section 11 quotes the 23 Nov review: "waiting after the open" was tested dead on 20 days.
>   - CLAUDE.md records that for the drive you asked for the EARLY start five times (DRIVE-TRIGGER, the record of DRIVE-ARMS), and both eras lost.
>   - An entry-time filter is a bet on when TSLA's direction is readable, so the evidence says arm, not hard rule.
> - **Two ways, for your word:**
>   - **(a) Arm (my advice):** the loop arm `long_term@after0945`, one field (`entry.window` from minute 15), registered with the long-term arms (#4); it needs a `stated_reason` ("time of day alone" is a dead family).
>   - **(b) Hard rule now:** `DIRECTION_FIRST_ENTRY_MIN` 1 to 15 (one constant and its pin test), a `long_term` parameter version bump, and a change-ledger row (#102). Rollback: the constant back to 1, then a restart.
> - **Tests (named after the mistake), for (b):** `test_a_long_term_entry_was_made_before_0945`; `test_the_entry_start_changed_the_loop_replay_with_no_mark`. The constant is not in `DEFAULTS`, so no rule hash moves, but the loop's replay of `long_term@base` calls the same `read_direction` and its results change with no version mark (the loop stores no replay-code version): the change must be merged before the first counted nightly session, or recorded as a break.
> - **Live check, for (b):** no `long_term` order with `submitted_at` before 09:45 ET.
> - **Touches / needs his word:** (b) changes paper buys: your yes. (a) is shadow research: your registration.
> - **Depends on / order:** with A10 (#21) and the long-term arms' pre-registration (`docs/research/long-term-arms-preregistration-2026-11-24.md`, K = 4; a fifth arm amends it).

---

<a id="item-118"></a>

| **#118 · R-B** · Stop and session-end must-fill; the 5 s watch may sell |
|:--|
| Type: hard rule (section 12) · Linked: B7 |

**What you gave (detail)**

- **Rule:** Stop and session-end are must-fill; the 5 s watch may sell
- **Removes:** overshoot past the stop; blind minutes
- **Your section 12 note:** these hard rules ship without an arm: they remove failure modes, not bets.
- **Your section 14 names it in the spec of:** B7.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **R-B has three parts; each was measured in B7 (#30) and B8 (#31).**
>
>   | Part | Where it is now | What the data says | Advice |
>   |:--|:--|:--|:--|
>   | Session-end must-fill | already must-fill: `long_term`'s same-day sale is in `MUST_FILL_REASONS` (`risk/exits.py:2862`) | done | nothing to build |
>   | Stop must-fill | `long_term_stop` is not in the set, on purpose (`:2869-2870`) | all 14 stop sales filled in their cycle, 12 of 14 at or above the decision bid; the overshoot (-18.5% on lot 102 at a 15% stop) came from seeing the bid late, not from the order | do not ship as a hard rule; it removes no measured failure (#30) |
>   | The 5 s watch may sell | `held_watch_mode: act` is refused ("act is not built yet") | on the 14 stop and target sales with a watch tick, selling at the first watch bid would have changed the total by about +$10; it changes WHICH lots sell (a one-minute dip sells), not the price | shadow first (`shadow_act`, #31); it reverses your 22 Nov 13:58:20 ET answer "go with your recommendation" (one loop, no selling between cycles) |
>
> - **So "removes overshoot past the stop" does not hold for the stop part:** the overshoot is a timing effect. The watch part could cut the lag on lots like 102 (a bid at the level for about one minute, between two cycle reads, 1,391 s before the sale), but on the record it gains about as much as it loses.
> - **What would remove a failure mode for sure, said plainly:** a stop sale that does not fill in its cycle. That has not happened on the record (0 of 14). INV-03 (#156) is the check that would show it.
> - **Enhancement:** as #30 (a per-stop review line: decision bid, level, fill) and #31 (`held_watch_mode: shadow_act`, record only, 30 events before any paper change).
> - **Tests, live check, rollback:** as #30 and #31.
> - **Touches / needs his word:** the shadow mode is record only. A watch that sells reverses your 22 Nov decision: your new word. Stop must-fill is a paper change: your word.
> - **Depends on / order:** B7 (#30), B8 (#31), INV-03 (#156), 15.3 "Held lot cannot be priced" (#168).

---

<a id="item-119"></a>

| **#119 · R-C** · Session-end sells on the last known bid at 15:50 |
|:--|
| Type: hard rule (section 12) · Linked: B10 |

**What you gave (detail)**

- **Rule:** Session-end sells on the last known bid at 15:50 even if stale
- **Removes:** lots passing the bell
- **Your section 12 note:** these hard rules ship without an arm: they remove failure modes, not bets.
- **Your section 14 names it in the spec of:** B10.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Same rule as B10 (#33); the code, the measurement and the build are there.** Key facts:
>   - The same-day sale sells a due lot at the first FRESH printed bid (30 s) from 15:40 ET and HOLDS with none (`long_term_exits.decide`).
>   - Since 19 Nov no lot has passed the bell: all 5 same-day sales went out 15:40:12 to 15:41:14 ET, and the log never holds "same-day sale due, no fresh printed bid".
> - **Why R-C is a fair hard rule, unlike R-A and R-B:**
>   - The decision is made by the clock (it is 15:50 and the lot must go), not by a market reading. So a stale bid is used only to PRICE a must-fill limit, not to decide.
>   - CLAUDE.md's "never off a stale bid" protects decisions taken on prices (the target, the stop, the quick-profit tier); it does not forbid a time-based exit from naming a limit.
>   - It removes a real failure mode (a lot over a night or a report) at a small cost: one wider offer on a blind afternoon.
> - **One limit to say plainly:** an old bid makes a LIMIT order. If the market fell since that bid, the order does not fill. That is why #33 adds a second offer at 15:55, lower. If both fail, the lot is carried overnight as today, with an ERROR line.
> - **On a half day:** the times follow the calendar close (12:50 and 12:55 on Fri 27 Nov and Thu 24 Dec 2026), never 15:50 typed in.
> - **Enhancement, tests, live check, rollback:** as #33 (`long_term_session_end_stale`, the setting `long_term_session_end_stale_ok`; INV-02, #155, is the live check). One more test: `test_the_stale_session_end_used_1550_on_a_1300_close`.
> - **Touches / needs his word:** paper sells, only on a blind afternoon: your word.
> - **Depends on / order:** none; with INV-02 (#155) and 15.3 "Held lot cannot be priced" (#168).

---

<a id="item-120"></a>

| **#120 · R-D** · Sign locked at entry |
|:--|
| Type: hard rule (section 12) · Linked: C2, C3, C7, A8 |

**What you gave (detail)**

- **Rule:** Sign locked at entry; the live sign gates new entries only
- **Removes:** mid-lot flips buying the other side
- **Your section 12 note:** these hard rules ship without an arm: they remove failure modes, not bets.
- **Your section 14 names it in the spec of:** C2, C3, C7.
- **Same wording as (my reading, not stated in your text):** A8.
- **A slip in your text, flagged:** section 12 says R-D is "Sign locked at entry", but your C2 / C3 / C7 spec says "hard rule R-D/C2 sets 15 on paper by decision" (the 15-minute pause after any exit). Section 12 also lists the cooldown after any exit as a bet (arm first), not a hard rule. Which one R-D means is for you to say.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **First, the slip you flagged:** section 12 says R-D is "sign locked at entry", while your C2 / C3 / C7 spec says "hard rule R-D/C2 sets 15" (the 15-minute pause after any exit). They are two different rules. This box answers both; which one R-D means is yours to say.
> - **(1) "Sign locked at entry; the live sign gates new entries only": already true in the code.**
>   - `long_term`'s exits never read the direction: `long_term_exits.decide` reads the target, the stop, the profit floor, the event flatten, the max hold and the same-day sale, all on the lot's own bid. A flip of the live sign cannot sell a lot.
>   - The live sign reaches only new entries, and **R22 (LONG-TERM-ONE-SIDE, wave 3) refuses an opposite-side `long_term` buy while any `long_term` lot is held** (37 refusals on 24 Nov, #19). So "mid-lot flips buying the other side" is already removed while the lot is open. Nothing to build.
> - **(2) "15 minutes after any exit": measured in C2 (#38), C3 (#39) and C7 (#43).**
>   - It is a bet, not a failure mode: your own section 11 says it is negative on the 4 same-day days (-$110, because Friday's re-buys won) and "Do not ship without the arm".
>   - After a target sale the quick re-buys won 2 of 3 (#39). After a stop the other side was not a loss maker on the record (#43).
>   - So as a hard rule it would remove winners as often as losers. An arm with one field ("no buy for 15 minutes after a STOP", tested apart from "after a TARGET") is the honest test.
> - **The one gap left by R22 (C7, #43):** R22 lapses the moment the stop sale fills. The next cycle can buy the other side on the flipped sign. On the record that was not a loss maker, so it is an arm field, not a hard rule.
> - **Enhancement:** none for (1). For (2), the arm(s) of #38, registered with the long-term arms (a fifth or sixth arm amends the pre-registration's K).
> - **Tests:** for (1), the existing R22 tests (`test_a_put_was_bought_beside_a_held_call`, `test_a_flip_of_direction_while_a_lot_was_held_bought_the_other_side`).
> - **Touches / needs his word:** nothing for (1). (2) is an arm (your registration), or a paper change (your word).
> - **Depends on / order:** C2 (#38), C3 (#39), C7 (#43), A8 (#19).

---

<a id="item-121"></a>

| **#121 · R-E** · 3 long_term stops in a day = no more entries |
|:--|
| Type: hard rule (section 12) · Linked: C4 |

**What you gave (detail)**

- **Rule:** 3 long_term stops in a day = no more entries that day (paper too)
- **Removes:** a 10-stop day; keeps the record measurable
- **Your section 12 note:** these hard rules ship without an arm: they remove failure modes, not bets.
- **Your section 14 names it in the spec of:** C4.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Same build and decision as OD3 (#3) and C4 (#40).** Key facts:
>   - The three paper loss halts only log (`paper_loss_halts_enabled` False, PAPER-LOSS-HALTS-OFF, 18 Nov).
>   - The stop count is one ledger query (`order_events.payload_json → meta.reason = 'long_term_stop'` on the Eastern day).
>   - The proposed setting is `long_term_max_stops_per_day` (0 = off).
>   - Record (hindsight, 2 days): 3 stops on 23 Nov and 4 on 24 Nov (lots 102, 104, 105, 106). A 3-stop rule gives -$9.86 on 23 Nov and +$185.26 on 24 Nov.
> - **It reverses your words of 18 Nov 2026** (copied in CLAUDE.md PAPER-LOSS-HALTS-OFF), 10:32 ET: "And other thing is that paper trading is just for trading, right? It shouldn't stop." A narrow rule (`long_term` only, entries only, exits keep running) is still a halt; it needs your new word.
> - **Two facts that size the risk (not in your text):**
>   - With R14 binding at the trading base (#100: about $1,044 of buying power on 24 Nov), `long_term` holds about one lot at a time. A 15% stop on a $850-$950 lot costs about $130 to $145.
>   - R20 allows 10 entries a day, so the worst day of 10 stops is about $1,300 to $1,450 before overshoot, not the "10 x $900" of the first text (#3 corrects it).
> - **"Keeps the record measurable", said plainly:** it does the opposite for a learner. A halt cuts the bad days short, so the record after it is not the strategy's own record. Mark each halted day in the review ("halted after 3 stops at HH:MM") so a reader can see the cut.
> - **Enhancement, tests, live check, rollback:** as #3 (one more test: `test_a_halted_day_was_counted_as_a_full_day_in_the_review`).
> - **Touches / needs his word:** paper buys (a refusal only). Your word: it reverses 18 Nov.
> - **Depends on / order:** OD3 (#3), C4 (#40), 15.3 "3 stops already today" (#173), G7 (#100).

---

<a id="item-122"></a>

| **#122 · R-F** · No entry while the held read pauses or the book is refused |
|:--|
| Type: hard rule (section 12) · Linked: D1 |

**What you gave (detail)**

- **Rule:** No entry while the held read is in a pause or the book is refused
- **Removes:** buying into a blind spell
- **Your section 12 note:** these hard rules ship without an arm: they remove failure modes, not bets.
- **Same wording as (my reading, not stated in your text):** D1.
- **Your section 15.1 names it in:** INV-01.
- **Your section 15.3 names it in:** Chain book refused.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **What the code already does (traced at `20529576`):**
>   - **"The book is refused":** a chain read under the coverage floor gives the cycle no snapshot. The tick then stops before any proposer (`engine.py`: `if not level.may_open or snapshot is None`, with the reason on the cycle record). The 17 Nov record shows it: 45 session minutes refused for low hot coverage, no strategy had a book, and no candidate was made. **No entry is possible on a refused book today.**
>   - **"The held read is in a pause":** a pause of the shared reader (timeouts, or 900 s after a 429) also stops the scan, so that cycle has no new book either. With `held_read_keep_trying` on (paper, since 23 Nov), the held read itself waits only for a 429 (60 s, longer if repeated) or a 401/403 (60 s).
>   - **The one path left:** the book is usable but the `long_term` entry read is skipped by its own gate. Then the buy is priced off the chain row (plan line 58, "buy off the normal price as today"; LONG-TERM-ENTRY-READ).
> - **Measured (ledger, read-only; every `long_term` entry order since the entry read went live, 22-24 Nov 2026):** 11 entry orders (4 on 23 Nov, 7 on 24 Nov), and **all 11 were priced off a usable fresh read** (`meta.long_term.entry_read.used` 1, why `ok`). None fell back to the chain row. So R-F would have refused nothing on the record.
> - **Your text against the code:** two of its three cases are already removed by the engine. The third (the fallback) has not happened since it was built.
> - **Enhancement (small, and the only real one):** set the fallback by a rule instead of a plan line: when the entry read is skipped by a pause or a refused access, refuse the entry (with the reason) instead of buying off the chain row. A row still falls back for a read that answered with a quote that cannot be shown fresh (#59's design). One setting, `long_term_entry_requires_read` (default true on paper after the build; false = today's line 58). It only refuses.
> - **Tests (named after the mistake):** `test_a_long_term_entry_was_priced_off_the_chain_row_during_a_429_wait`; `test_a_refused_book_reached_a_proposer` (pins the engine's existing stop); `test_the_entry_read_rule_refused_a_shadow_candidate`.
> - **Live check:** none expected on a normal day. The review's per-day count of entries priced off the chain row (expected 0).
> - **Rollback:** the setting to false, then a restart.
> - **Touches / needs his word:** paper buys (a refusal only): your word.
> - **Depends on / order:** D1 (#47), INV-01 (#154), 15.3 "Chain book refused" (#169).

---

<a id="item-123"></a>

| **#123 · R-G** · No entry when the spread is over 2% of mid |
|:--|
| Type: hard rule (section 12) · Linked: B1 |

**What you gave (detail)**

- **Rule:** No entry when the chosen contract's spread > 2% of mid
- **Removes:** the 3.75% friction floor
- **Your section 12 note:** these hard rules ship without an arm: they remove failure modes, not bets.
- **Your section 14 names it in the spec of:** B1.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Same as B1 (#24); the code, the measurement and the options are there.** Key facts:
>   - R3 refuses a spread over 5% of the mid (`risk/rules.py:356`, `max_spread_fraction` 0.05).
>   - R6's `long_term` line allows a round trip of at most 3.75% of the premium.
>   - The recorded entries (30 of the 39 lots carry `meta.long_term.spread_fraction`, 12 to 24 Nov): median 3.33%, 90th percentile 3.73%, lowest 1.69%, highest 3.80%.
> - **As a hard rule, R-G stops the strategy:** a 2% cap would have refused **29 of the 30** recorded entries, including all 8 winners of Fri 20 Nov (2.9% to 3.8%). So it does not "remove the 3.75% friction floor" of one trade type. It turns `long_term` off in practice: about one entry a month at the recorded spreads.
> - **Why the measure and the cap disagree, said plainly:** TSLA options 14 to 90 days out at a delta near 0.35 cost $5 to $10. Their bid-ask is 15 to 35 cents, about 2% to 4% of the mid. The 3.75% is the contract class, not a bad pick. The picker ranks by expiry and delta, not by spread. B13 (#36) rebuilt the 6 buys of 24 Nov: on 5 of them a tighter survivor of the same expiry existed (0.1 to 0.6 points tighter inside the expiry; for example the 09:34 call at 2.05% against a 425C at 1.44%), mostly a farther strike.
> - **Your section 12 note against this:** a rule that stops the strategy is a bet that "flat" beats it (your OD9 and decision #11, "flat by evidence"), which may be right. It should be decided as that, in words, not shipped as a failure-mode fix.
> - **Enhancement (as #24):**
>   - (a) An arm `long_term@spread2`, one field (`instrument.spread_max` 0.02), to see what the few tight-spread entries do.
>   - (b) A softer paper rule: the picker prefers the tightest spread among contracts of the same expiry (a ranking change, no refusal), the B13 rebuild (#36) shows it is possible on some entries.
>   - (c) If you want the cap anyway, `long_term_max_spread_fraction` 0.02, knowing it stops most entries.
> - **Tests, live check, rollback:** as #24.
> - **Touches / needs his word:** (a) your registration; (b) and (c) paper buys, your word.
> - **Depends on / order:** B1 (#24), C9 (#45), OD9 (#9).

---

<a id="item-124"></a>

| **#124 · R-H** · Refuse to trade if the host clock is off by over 1 s |
|:--|
| Type: hard rule (section 12) · Linked: D11 |

**What you gave (detail)**

- **Rule:** Refuse to trade if the host clock is off by > 1 s at boot or hourly
- **Removes:** 23 Nov blank post-mortems
- **Your section 12 note:** these hard rules ship without an arm: they remove failure modes, not bets.
- **Your section 14 names it in the spec of:** D11.
- **Your section 15.1 names it in:** INV-05.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Same item as D11 (#57); the code and the measurement are there.** Key facts:
>   - Nothing in the bot watches the host clock.
>   - `sntp` read +0.025 s on 24 Nov (fixed that morning).
>   - The post-mortem's per-fill host lead read +5.4 to +7.1 s on 23 Nov (7.9 s fast) and -2.32 to -0.27 s on 24 Nov.
> - **"Removes 23 Nov blank post-mortems": already removed.** HOST-CLOCK (wave 5, live 24 Nov) judges the host stamps against the host send time and the vendor stamps against the vendor fill. On the ledger copy all 4 lots of 23 Nov settle `complete` under it (CLAUDE.md section 1). A clock rule is no longer needed for that.
> - **What a bad clock does to TRADING today, traced (it fails safe both ways):**
>   - **Host fast** (23 Nov): every quote's age reads too old (host now minus vendor stamp), so R9, the 30 s fresh-bid rule and the entry read refuse more, never less. Safe direction; the cost is fewer trades and later stops.
>   - **Host slow:** a fresh vendor stamp lands "in the future". The held read and the entry read refuse a stamp more than 2 s ahead of the host clock (HELD-WATCH-ACT, LONG-TERM-ENTRY-READ), so the read is refused. Safe again.
>   - So "refuse to trade" adds a stop on top of checks that already refuse in the right direction. It removes no failure mode that the trading path shows.
> - **A correction to #57's passive check:** #57 proposed "the median of (receipt - vendor `quote_time`) above 3 s for 10 minutes". That threshold is too tight. The same median read p50 10 to 12 s on 19-20 Nov, when the host led by only about 1 to 3 s, and 3 s on 24 Nov: it mixes the clock with how old the vendor's quotes are. Use instead a signal only a bad clock can make: **a fill whose vendor stamp is earlier than our own send time** (`timing.sent_at`, recorded since wave 2) by more than 1 s means the host is fast by at least that much. It costs nothing and needs no request; it is exactly the `entry_host_lead_s` the post-mortem already writes.
> - **Enhancement (an alarm, not a refusal; my advice):**
>   1. At boot: one `sntp -t 2 time.apple.com` (a time request, no identity), the offset on the boot line, an ERROR above 1 s.
>   2. In session: on each fill, ERROR when send minus vendor fill is above +1 s, and the same line on the page's health strip.
>   3. Refuse entries only if you want it after seeing the alarm work (your spec; one setting).
> - **Tests (named after the mistake):** `test_a_fast_host_clock_was_seen_only_in_the_post_mortem`; `test_the_quote_age_median_raised_a_clock_alarm_on_a_right_clock` (the corrected check must not fire on 19-20 Nov data); `test_an_unreachable_time_server_stopped_the_boot`.
> - **Live check:** the boot line "host clock offset +0.0xx s (sntp)", and no clock ERROR on a day with fills and a right clock. Your INV-05 (#158).
> - **Rollback:** `host_clock_check_enabled` false.
> - **Touches / needs his word:** an alarm is record only; a refusal is a paper change (your word). Either way bot-loaded, so on your list.
> - **Depends on / order:** D11 (#57), INV-05 (#158), 15.3 "Clock bad" (#170).

---

<a id="item-125"></a>

| **#125 · R-I** · R17 refuses only the 2-day report window |
|:--|
| Type: hard rule (section 12) · Linked: G1 |

**What you gave (detail)**

- **Rule:** R17 refuses only the 2-day report window, not every spanning contract; Q4 date confirmed by hand in January
- **Removes:** the 30 Dec - 27 Jan silent stop
- **Your section 12 note:** these hard rules ship without an arm: they remove failure modes, not bets.
- **Same wording as (my reading, not stated in your text):** G1.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Same rule as G1 (#94); the code, the dates, your words and the options are there.** Key facts:
>   - R17's spanning half refuses the 28-day `long_term` pick on the 16 sessions from Wed 30 Dec 2026 to Fri 22 Jan 2027.
>   - From Wed 27 Jan 16:05 ET the calendar cannot answer (the Q4 row is unconfirmed), so R17 refuses every position until a person confirms Q4 from Tesla's release of 2-4 Jan.
>   - Your words exist: 22 Nov 2026, 13:42:54 ET, "... i dont want that rule to be there remove it it have to trade all year".
> - **"Removes the 30 Dec - 27 Jan silent stop": two corrections.**
>   1. It is not silent: each refusal is a row and a log line naming R17 and "this contract lives through Q4 2026 earnings". What is missing is a warning before it starts (#63 proposes one from 15 Dec).
>   2. The stop has two causes, and R-I as written removes only the first:
>      - the spanning half (30 Dec to 22 Jan);
>      - the blind calendar (from 27 Jan 16:05). The fix for the second is the Q4 confirmation by hand, not a looser R17. The WARN-only branch of your G1 spec would loosen it, which #94 advises against ("Missing data must never become invented data").
> - **The narrowest way to remove the first cause (from #94):**
>   - (1) The picker skips expiries on or after the report date: it wins back 7 of the 16 sessions (30 Dec to 8 Jan) and loosens no rule.
>   - (2) Lift the spanning half only for a `long_term` lot that is sold the same day, on paper: all 16 sessions. Prod stays `full`.
> - **Tests, live check, rollback:** as #94.
> - **Touches / needs his word:** paper buys: your yes to (1), (2) or your `window_only` mode, and the Q4 confirmation on 2-4 Jan (a person reads Tesla's release).
> - **Depends on / order:** G1 (#94), D17 (#63), G3 (#96).

---

<a id="item-126"></a>

| **#126 · R-J** · One paper change per week, pre-registered |
|:--|
| Type: hard rule (section 12) · Linked: E4, E5, H1 |

**What you gave (detail)**

- **Rule:** One paper change per week, Sunday restart, pre-registered, decision rule written first
- **Removes:** confounded changes; un-comparable days
- **Your section 12 note:** these hard rules ship without an arm: they remove failure modes, not bets.
- **Same wording as (my reading, not stated in your text):** E4, E5, H1.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Same rule as H1 (#102), with E4 (#67), E5 (#68) and OD4 (#4).** The record it answers: `long_term` parameter versions 2, 3 and 4 in five sessions (19, 22 and 24 Nov), and on 24 Nov the 15% stop and the profit floor in one morning.
> - **What "one change per week" would have changed, said plainly:** 7 paper changes went live in 6 days: the same-day sale and the halts and R7 off (19 Nov); the entry read and R22 (22 Nov); the held read that keeps trying (23 Nov); the 15% stop and the profit floor (24 Nov). The gate-first record of 22 Nov is record only and not counted. Under R-J at most two of the seven (one a week) would be live by 24 Nov. Each was asked for in your words with a time (CLAUDE.md). So R-J is a rule on your own requests: only you can adopt it.
> - **Why it is a fair hard rule:** it removes a real failure mode of the evidence, the confound, and no arm can measure it. Its cost is speed: a change you want now waits up to a week.
> - **What makes it work in practice (built on H1, #102):**
>   1. A `paper` row in the change ledger with the decision rule written before the data.
>   2. The restart check refuses a second buys/sells/price row going live at the same start.
>   3. The Sunday restart: Sun is no session, so a change goes live with a full week of data ahead of it.
>   4. Exceptions with no wait: a rollback, a pause, a fix that only stops a loss, and a dated trial whose end and rule are in its row before it starts (the 15% week would have fit).
> - **Tests, live check, rollback:** as #102 (`test_two_paper_changes_went_live_at_one_restart`).
> - **Touches / needs his word:** process; your decision #4.
> - **Depends on / order:** H1 (#102), H2 (#103), H6 (#107), INV-10 (#163).

## 13.2 Target architecture

---

<a id="item-127"></a>

| **#127 · L0** · L0 Data |
|:--|
| Type: architecture layer (section 13.2) |

**What you gave (detail)**

- **What it does:** TSLA 1-min tape; SPY, QQQ 1-min; the top-20 QQQ constituents 1-min (cross-section); TSLA option chain with IV surface and IV rank by clock; official open; event calendar; fees and a fill model. All timestamped by the host clock after an sntp check
- **Replaces:** the TSLA-only tape plus a record-only SPY/QQQ lane
- **Acceptance test:** 99% of session minutes have every feed; every row carries age and source; clock offset < 1 s
- **Note:** your heading says 'seven layers'; the table lists eight (L0 to L7).

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **What L0 asks for, against what runs at `20529576`:**
>
>   | L0 part | In the app today | Where |
>   |:--|:--|:--|
>   | TSLA 1-min tape | yes, recorded and read by the rules | `~/.trading-bot/bars/webull-<day>.jsonl` (the bar book) |
>   | SPY, QQQ 1-min | yes since 24 Nov, record only, one batched request a cycle | the market lane (F16, `data/market_lane.py`) |
>   | Top-20 QQQ constituents, 1-min | **no** | — |
>   | Option chain with IV | yes (the option book; `chain_summary.atm_iv`) | `parquet/option_book/`, `chain_summary` |
>   | IV rank by clock | yes for the index ATM IV, at each `long_term` buy, record only | the entry record (F5, `storage/chain_iv_history.py`) |
>   | Official open | yes (the vendor open equals the 09:30 bar open on every logged session since 14 Oct, #14) | `docs/open-basis.md` |
>   | Event calendar | yes, to 27 Jan 2027 for Tesla; CPI and jobs end in Dec 2026 | `data/events.py` (#63, #94) |
>   | Fees | yes, the venue's measured rate ($0.02 a contract, inferred) and the round-trip fee | `/api/account` `fee_basis` |
>   | Fill model | the simulator only (pessimistic); the shadow what-ifs have none beyond the spread | C9 (#45), E3 (#66) |
>   | sntp check | **no** | R-H (#124) |
>
> - **Measured: how close the feeds already are (24 Nov 2026, read-only):** TSLA, SPY and QQQ 1-min bars: **390 of 390** session minutes each. Chain books: 387 session rows, all `book_scope` `partial` (the warm tier is swept in slices, so a `full` book is rare by design; W2-SCHEMA). 24 Nov was a good day. On 17 Nov only 22 of 390 minutes passed the chain's 90% hot-coverage floor. So the acceptance test ("99% of session minutes have every feed") is met on some days and missed badly on others, and nothing reports it daily.
> - **The new piece, the 20 constituents, said plainly:**
>   - It adds 20 symbols of 1-min bars a minute.
>   - The market lane's batch was built for exactly two symbols. Whether the vendor's batch call takes 20, and what it counts, is not verified. The one real ETF batch on record is the 5 Oct probe (the F16 entry).
>   - It partly reverses your N13 removal of extra symbols, as F16 did. It is record only until L2 uses it.
> - **Your note:** the 13.2 heading says "seven layers" and the table lists eight (L0 to L7). This file keeps eight boxes.
> - **Enhancement, in order:**
>   1. A daily coverage line in the review: for each feed, minutes present of 390, the 90th-percentile age and the source (L0's acceptance test, as a report).
>   2. The sntp check (#124).
>   3. Then, on your word and its own brief, a constituents lane: a copy of the market lane with its own window and breaker, starting with 5 symbols, record only.
> - **Tests (named after the mistake):** `test_a_session_with_a_missing_feed_was_reported_as_complete`; for the lane, the market lane's pattern (`test_a_constituent_429_opened_the_shared_breaker`).
> - **Live check:** the review's coverage line (expected on 24 Nov: TSLA 390, SPY 390, QQQ 390, chain 387 partial).
> - **Rollback:** the review line is record; the lane would have its own off row, pinned off on prod (as `market_reading_enabled`).
> - **Touches / needs his word:** the coverage line: none (review). The constituents lane: bot-loaded new requests, your word.
> - **Depends on / order:** R-H (#124), C9 (#45); L1 and L2 (#128, #129) are what would read it.

---

<a id="item-128"></a>

| **#128 · L1** · L1 Regime |
|:--|
| Type: architecture layer (section 13.2) |

**What you gave (detail)**

- **What it does:** A pre-registered classifier of the day so far: gap size, realized range vs ATR, trend ratio so far, QQQ agreement, IV rank, time of day. Output is a state, not a trade
- **Replaces:** nothing (the bot has no notion of day type)
- **Acceptance test:** Walk-forward: the state must be known at decision time; no look-ahead; states are stable across years

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **"Replaces nothing (the bot has no notion of day type)": partly.** There is no day-type STATE, but several readings of the day exist, each used alone:
>   - `read_regime` (`compute/regime.py:234`): the chart's momentum reading (the desk and the drive).
>   - The drive's chart gate: MACD, EMA and RSI on 5-minute bars, record mode on paper.
>   - The entry record of every `long_term` buy (F5, live 24 Nov): gap, minutes since the open, range position, off-high and off-low, the move the target needs, the ATM IV and its rank at the same clock, the copies of the drive's, MACD/RSI's and the chart regime's readings.
>   - Rule vocabulary 4 (wave 5): `gap_pct`, `ret15_pct`, `ret30_pct`.
>   - The big-move record (PD-2, `big_move_record`).
>   - Your L1 inputs (gap, realised range against ATR, trend ratio so far, QQQ agreement, IV rank, time of day) are mostly recorded already; the state built from them is not.
> - **The research ledger on this, said plainly** (`docs/audit/research/dead-families.json`):
>   - `price_bar_regime_classifiers` is dead: the ledger's M5 found 0 of 10 cells surviving (after a strong ADX down-trend the price was higher 30 minutes later 51.9% of the time against a 50.4% base), and M6 found no QQQ or SPY state that helped.
>   - `realised_volatility_regime` is dead too.
>   - Both reopen only with "a new data tier". The QQQ-constituent cross-section of L0 (#127) would be one; SPY and QQQ alone were tested in M6.
>   - So an L1 built from TSLA bars, SPY/QQQ and ATR repeats a dead family. Its acceptance test ("states are stable across years") can be run on the 8-year tape before anything is built.
> - **A good part of your spec:** "output is a state, not a trade" keeps L1 from being one more filter. The walk-forward test (state known at decision time, no look-ahead) is the loop's own rule (vocabulary features read closed bars only, #127).
> - **Enhancement, in order:**
>   1. **Research first, offline:** on the tape to 16 Sep 2025 (the final year stays sealed), compute your six inputs per session clock. Then test only one question: does any state change the 30- and 60-minute return distribution of TSLA, out of sample and across years? Pre-register the states and the statistic first. "Time of day alone" and the two regime families need a `stated_reason`.
>   2. Only if a state passes: record it live beside the entry record (record only), and let L2 read it.
>   3. If none passes (the ledger's prior says so): L1 stays a description in the day file ("gap day, trend so far, IV rank high"), which helps the review without trading on it.
> - **Tests (named after the mistake):** `test_a_regime_state_read_a_bar_that_had_not_closed`; `test_a_regime_state_was_fitted_on_the_sealed_year`.
> - **Live check:** none until step 2.
> - **Rollback:** nothing live until step 2.
> - **Touches / needs his word:** research only (a brief and a pre-registration); any live use is your word.
> - **Depends on / order:** L0 (#127), especially the constituents for a "new data tier". Box #24's mid-limit idea was corrected here: it is in the dead family `passive_limit_orders`.

---

<a id="item-129"></a>

| **#129 · L2** · L2 Signal library |
|:--|
| Type: architecture layer (section 13.2) |

**What you gave (detail)**

- **What it does:** A small set of signals, each with its own edge ledger: walk-forward hit rate, mean return after costs, n, by regime. Candidates: cross-section-driven market direction (Huddleston/Aleti family), first-half-hour -> last-half-hour (index level), level-vs-open (current, as the control), VWAP side, QQQ-beta residual. Each signal says "up / down / no view"
- **Replaces:** one hard-coded 0.15% rule
- **Acceptance test:** A signal is enabled in a regime only when its ledger shows lower confidence bound > 0 after costs with n >= 100 walk-forward sessions

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **"Replaces one hard-coded 0.15% rule": partly.** The bot already has a small library, but no ledger that judges it the way L2 asks:
>   - The 0.15% level-from-open rule, in two copies: `long_term`'s `read_direction` and the drive (#93: the same side in 855 of 855 shared cycles).
>   - The signal desk's five tags (`conviction`, `momentum`, `mean_reversion`, `macd_cross`, `negative_gamma`) and their `_inverted` mirrors (`shadow_learning/research/lab_signals.py`), each with graded what-if rows.
>   - `macd_rsi`.
>   - The rule loop's arms, which pair a signal with its control over sessions.
>   - What none of them has: an edge ledger per signal with a walk-forward hit rate, a mean after costs, n, and a split by regime. The what-if rows are graded at a flat one-hour hold (E2, #65).
> - **Your candidate signals, against the research ledger (`docs/audit/research/LEDGER-what-has-been-tried.md`):**
>
>   | Candidate | What the ledger has |
>   |:--|:--|
>   | First half-hour → last half-hour | **T01 (line 20):** tested on the 8-year TSLA tape among 11 cheap signals, 1,173 validation sessions: 0 of 11 survived, every adjusted p 1.000, the final year never opened. On SPY/QQQ: not tested as a signal; the literature figure is "intraday momentum about 2.6 bp/day" (LL11). |
>   | Level against the open (today's rule) | the control; it is in the T01 family ("direction filters on the tape", dead) |
>   | QQQ agreement / QQQ-beta residual | **M6 (line 208):** market context at the same 5-minute bar (QQQ oversold, falling, TSLA beyond QQQ, EMA20 side) did not make the MACD/RSI rule net-positive out of sample |
>   | VWAP side | W7 (line 219): literature review; no repo test as a TSLA signal |
>   | Cross-section market direction (your "Huddleston/Aleti family") | not in the ledger; I did not check those sources |
>
>   - **LL11 (line 252), the number that frames all of it:** published intraday direction edges are 2 to 6 bp a day gross. A 13 bp move at delta 0.5 is worth about $16 to $29 a contract, at or below the measured round trip of $15 to $46. That is the same arithmetic as #104: about $33.55 of spread a `long_term` lot. A signal must beat the option's cost, not only be right.
> - **Data for a walk-forward, already held:** the 8-year TSLA 1-minute tape, and SPY and QQQ 1-minute bars from 4 Sep 2018 to 16 Oct 2026 (bought for M4, Databento XNAS.ITCH, $2.48 counted; 18 rows in `databento_spend`, 19 Oct 2026; the hold-out 2025-01 to 2026-09 was opened once by that family). Whether those files are still on disk was not confirmed here: the cache (`~/.trading-bot/databento_cache`, 22 GB) names files by another hash, and M4 kept a compressed copy in that session's scratch folder. So n ≥ 100 walk-forward sessions is reachable offline for index-level signals, with no purchase. The constituents (L0) are not held.
> - **Your acceptance test is the right one:** lower bound above zero after costs with n ≥ 100 walk-forward sessions. It is stricter than the 30 of section 5, and it matches H4 (#105). Costs must be the option's (spread plus fees), or the instrument L3 picks.
> - **Enhancement, in order:**
>   1. One edge-ledger table (your spec #145) fed by the research scripts, never by the bot: signal, regime, n, walk-forward hit rate, mean after costs, bound, data tier, and the ledger line that tested it.
>   2. Seed it from the ledger's existing results (T01, M4, M6, LL11) so nothing is tested twice.
>   3. Test only the candidates the ledger has not: the cross-section signal (needs the constituents tier) and the QQQ-beta residual on the bought SPY/QQQ tape. Pre-register each, Holm over the family, on the tape to 16 Sep 2025.
>   4. A signal turns on in the bot only after it passes, as a rule-loop arm first (shadow), never straight to paper.
> - **Tests (named after the mistake):** `test_a_signal_was_enabled_with_a_bound_measured_before_costs`; `test_a_signal_already_dead_in_the_ledger_was_tested_again_without_a_stated_reason`.
> - **Live check:** none until a signal passes.
> - **Touches / needs his word:** research only; the pre-registrations are yours to see first. Any live use is your word.
> - **Depends on / order:** L0 (#127), L1 (#128), the edge ledger (#145), E2 (#65) for grading.

---

<a id="item-130"></a>

| **#130 · L3** · L3 Instrument |
|:--|
| Type: architecture layer (section 13.2) |

**What you gave (detail)**

- **What it does:** Picks how to express the view: TSLA shares (default), TSLL/TSLS, or an option only when IV rank is below a threshold and the move needed for target < 0.6 x expected move to the horizon. A separate premium-selling family when IV rank is high
- **Replaces:** always one long option
- **Acceptance test:** Backtest shows the chosen instrument has higher after-cost expectancy than the alternatives in that regime

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **L3 is outside the scope you set on 16 Nov** ("TSLA single-leg long options only"; the learning-loop plan, section 1). Shares, TSLL/TSLS and premium selling each need your word on the scope first.
> - **What the code can and cannot do (at `20529576`):**
>   - **Shares or TSLL/TSLS:** the bot cannot place a share order. `Leg.quote` is an `OptionQuote`, and the Webull adapter sends `"instrument_type": "OPTION"` hard-coded (`broker/webull.py:2710`, `:4751`). The ledger's W6 (line 218) says a share path "would be a broker/risk rewrite", not a setting.
>   - **Premium selling (spreads):** R1 refuses any spread while equity is under $2,000 (`risk/rules.py:113-124`). The float equity is $1,043.69 (#100), so every spread is refused today.
>   - **The VRP shadow exists, record only** (`shadow_learning/research/vrp_shadow.py`): 8 structures, 16 sessions each, 9 to 24 Nov 2026. Its safety gate `_safe_to_open_structure` (`:376`) still has no caller (plan task T5.2).
> - **Measured (`vrp_shadow_structure`, read-only; modelled marks, one regime, 16 sessions; NOT evidence):**
>
>   | Structure | Rows with a result | Sum | Positive |
>   |:--|--:|--:|--:|
>   | cash-secured put | 11 | +$1,601 | 6 |
>   | short straddle | 10 | +$1,230 | 6 |
>   | short strangle 25d | 8 | +$786 | 4 |
>   | short strangle 16d | 9 | +$606 | 5 |
>   | bear call credit spread | 8 | -$31 | 4 |
>   | iron condor | 8 | -$128 | 2 |
>   | bull put credit spread | 10 | -$290 | 1 |
>   | iron butterfly | 10 | -$1,810 | 1 |
>
>   - The positive rows are the structures with UNDEFINED risk (naked short premium); this account can never hold those. The defined-risk ones, which R1 could one day allow, are negative.
>   - The ledger agrees: R3 (line 106) weakened the "1-3 day iron condor" result (t 0.78 under an equally registered convention; held-to-expiry assignment of $35,750-$38,000 of stock on a $1,000 float). P1 (line 126): "THE BOT COULD NOT TRADE IT".
> - **The part of L3 that fits the current scope:** "an option only when IV rank is low and the move needed for the target is under 0.6 times the expected move to the horizon". The entry record (F5, live 24 Nov) already writes, at every `long_term` buy, the move the target needs (`needed`) and the ATM IV and its rank at the same clock (`iv`). The expected move to the horizon follows from the ATM IV and the minutes left. So this filter can be computed for every buy from 24 Nov on, record only, with no new data.
> - **Enhancement, in order:**
>   1. The review adds one column per `long_term` buy: needed move ÷ expected move, and the IV rank (from the entry record). After 30 lots, compare the lots under 0.6 with the rest (a pre-registered split, not a tuning).
>   2. Only then, an arm `long_term@cheap_move` (one field) in the rule loop.
>   3. Shares and premium selling: a scope decision for you, then a design brief. Both are large rewrites (W6; R1 and margin).
>   4. Note: "longer-dated contracts, in-the-money legs, vertical spreads" are the dead family `longer_dated_itm_vertical_structures`.
> - **Tests (named after the mistake):** `test_the_expected_move_used_a_calendar_year_not_the_minutes_left`; `test_the_needed_move_column_read_a_record_from_another_lot`.
> - **Live check:** the next day file shows the ratio for each buy.
> - **Touches / needs his word:** step 1 is the review only. Steps 2 and 3 are your decisions (the scope).
> - **Depends on / order:** L0 (#127) for the IV rank, the entry record (F5), H4 (#105) for "working".

---

<a id="item-131"></a>

| **#131 · L4** · L4 Execution |
|:--|
| Type: architecture layer (section 13.2) |

**What you gave (detail)**

- **What it does:** Mid-based limits with a 2-step ladder; must-fill exits; the 5 s watch may sell; fill model applied to every grade; per-endpoint rate limits from the vendor table
- **Replaces:** ask-struck entries, 3-tick stops once a minute
- **Acceptance test:** Paper fills reconcile with the fill model within 10%

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Each part of L4, against the code and the boxes above:**
>
>   | L4 part | Today | What the data says | Box |
>   |:--|:--|:--|:--|
>   | Mid-based entry limits, 2-step ladder | entries are struck at the ask (marketable); 10 of 11 entries filled on 23-24 Nov | **dead family `passive_limit_orders`**: the ledger's N3 measured passive-then-chase at the mid at -$5.11 a trade, 25 of 33 sessions negative. It reopens only with second-level quotes and a fill log | #24, #128 |
>   | Must-fill exits | the same-day sale is must-fill; the stop is not, on purpose | all 14 stop sales filled in their cycle; the overshoot is timing, not the order | #30, #118 |
>   | The 5 s watch may sell | `held_watch_mode: act` is refused | about +$10 on 14 sales: it changes which lots sell, not the price; it reverses your 22 Nov answer | #31, #118 |
>   | A fill model applied to every grade | the what-ifs are graded at the bid after a flat one-hour hold; the spread is in, the fee is not | needs E2 first | #65, #66, #45 |
>   | Per-endpoint rate limits | the windows are already per endpoint (240, 240, 30 a minute); only the breaker is shared | no 429 since 13 Oct | #101 |
>
> - **So, said plainly:** of L4's five parts, one is already built (the per-endpoint windows), two do not hold on the data (must-fill stops, mid limits), one is a reversal of your own decision that measures about zero (the watch sells), and one is real and missing: **a fill model applied to every grade** (E2, C9).
> - **Your acceptance test, "paper fills reconcile with the fill model within 10%":** it can be measured today for the part that exists. The post-mortem splits each real round trip into move, volatility, decay, spread and venue fill (`trade_postmortem`: `spread_usd`, `venue_fill_usd`; on the 19 complete same-day lots the spread was -$637.50, #104). A fill model is checked against `venue_fill_usd` and the touch prices (`fill.touch_price`). On the paper venue a marketable order fills at the touch (EXIT-FILL: 13 of 13 sells that filled under the printed bid filled above their limit), so the test is easy to pass on paper and says little about a real venue.
> - **Enhancement, in order:**
>   1. C9 (#45): one fill model (cross the spread, cap at the displayed size, charge the fee) used by the replay, the what-ifs (E2) and the review, never two copies.
>   2. Your test as a daily line: model price against real fill, per real lot, and the share within 10%.
>   3. The rest of L4 only through the boxes named above.
> - **Tests (named after the mistake):** `test_a_what_if_grade_used_another_fill_model_than_the_replay`; `test_the_fill_model_check_read_a_lot_with_no_touch_price`.
> - **Live check:** the review line "fill model: N of N real fills within 10%".
> - **Touches / needs his word:** the model and the line touch no order. A change to the entry limit would be a paper change, and it is a dead family.
> - **Depends on / order:** E2 (#65), C9 (#45), E3 (#66).

---

<a id="item-132"></a>

| **#132 · L5** · L5 Risk |
|:--|
| Type: architecture layer (section 13.2) |

**What you gave (detail)**

- **What it does:** Hard rules R-A to R-J (section 12); position sizing by stop distance (risk 1% of float per trade); daily stop count; one lot per signal unless an arm says otherwise
- **Replaces:** R20/R21 and nothing else
- **Acceptance test:** No day can lose more than 3% of float; verified by replay

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **The hard rules, as this file found them** (#117 to #126): R-A, an arm, not a rule; R-B, already built in part, the rest measured about zero; R-C, a fair hard rule; R-D, already true (R22 and exits that never read the sign); R-E, your word (it reverses 18 Nov); R-F, mostly done by the engine; R-G, it would stop `long_term`; R-H, an alarm, not a refusal; R-I, the picker fix first; R-J, a process rule.
> - **"Risk 1% of float per trade", measured against the contracts `long_term` buys (ledger, read-only, the 25 lots of 19-24 Nov):**
>   - Entry price: lowest $2.68, mean $8.10, highest $10.00 a share of the contract.
>   - At the 15% stop, one contract risks 0.15 × price × 100: **$40 to $150, about $122 on average** (before overshoot; the fills ran 15.0% to 18.5% under the price paid, #30).
>   - 1% of the $2,000 float is $20; 1% of the $1,043.69 trading base is $10.44 (#100).
>   - **So no lot of the record fits a 1% risk with even one contract.** Sizing by stop distance at 1% would refuse every `long_term` entry. To keep the contract class it needs about 6% to 7.5% of the float per lot ($122 to $150 on $2,000), or a cheaper class of contract (L3, #130).
> - **"No day can lose more than 3% of float", against the record:** 3% of $2,000 is $60. The same-day days were -$97.91 (19 Nov), +$768.94 (20 Nov), -$530.53 (23 Nov) and -$425.78 (24 Nov). With about $122 of risk per lot, one stop alone is twice the 3% line. The test fails on 3 of 4 days today, and a replay cannot pass it unless the strategy takes at most one lot a day of a cheaper contract.
> - **"Replaces R20 and R21 and nothing else":** R14 is what binds today (#100), so a new risk layer must also say what it does with R14 and the float's ratchet (losses shrink the base, gains are swept).
> - **What this layer can be, said plainly:** your three numbers (1% a trade, 3% a day, one lot per signal) describe a much smaller strategy than `long_term`. Two consistent choices:
>   - (a) Keep the contract class and set the risk numbers to match it: about 7% a lot, one lot at a time, and a daily stop count (R-E).
>   - (b) Keep your 1% and 3% and change the instrument (L3): cheaper contracts, which the ledger rates no better (#130).
>   - It is your decision. A replay on the 25 lots can show the money of each choice before you take it.
> - **Enhancement:** none to build before the choice. Then: sizing by stop distance in R2 (one function, risk ÷ (stop × price × 100), refuse when under 1 contract), the daily loss line as a refusal of new entries, and both pinned to paper.
> - **Tests (named after the mistake), after the choice:** `test_a_lot_was_bought_whose_stop_risk_was_over_the_per_trade_limit`; `test_the_daily_loss_line_was_judged_after_fees_were_left_out`.
> - **Touches / needs his word:** paper buys; your decision of (a) or (b).
> - **Depends on / order:** G7 (#100), R-E (#121), L3 (#130), H4 (#105).

---

<a id="item-133"></a>

| **#133 · L6** · L6 Learning |
|:--|
| Type: architecture layer (section 13.2) |

**What you gave (detail)**

- **What it does:** Offline: walk-forward backtester that is the single source of truth for enabling anything. Online: paired control/arm forward tests (section 9 rule) and a contextual bandit that allocates weight among already-validated signals by regime. RL only as Phase 4
- **Replaces:** one-hour-hold what-if grades, nothing registered
- **Acceptance test:** Every enabled rule has a ledger row with n, mean, SE, by regime; the bandit never enables a signal the backtester did not

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **What exists for L6 (at `20529576`):**
>
>   | L6 part | In the app | State |
>   |:--|:--|:--|
>   | Offline walk-forward backtester, single source of truth | the rule loop's replay (`shadow_learning/rules/research/replay.py`) on recorded books and bars; the research scripts on the 8-year tape; `Backtester` is unwired on purpose (LL24, "the two-copies defect") | built; the loop has **never run** (no `rule_loop.sqlite3`, #102) |
>   | Paired control/arm forward tests | the rule loop's registry, the arms pre-registrations (`docs/research/opening-drive-arms-preregistration-2026-11-22.md`, `docs/research/long-term-arms-preregistration-2026-11-24.md`), the paired reader `scripts/od_arms_report.py` | built; **nothing registered**: registration is your command |
>   | A ledger row per enabled rule (n, mean, SE, by regime) | the research ledger (prose), the daily review's money sample (n, net and a noise word; no SE), the tuner's eligibility | partial; the edge ledger is your spec #145 |
>   | A contextual bandit over validated signals | none | your spec #146; it needs validated signals to allocate among, and none exists |
>   | RL | none | your spec #147, Phase 4 |
>   | Replaces "one-hour-hold what-if grades" | the what-ifs are still graded at a flat one-hour hold | E2 (#65) |
>
> - **The order your own text implies, said plainly:** the bandit "never enables a signal the backtester did not", so with no validated signal (L2, #129: the ledger's candidates are mostly dead) it has nothing to allocate. Building it first would allocate among noise. The step that unlocks everything else is the one that costs least: **run the loop.**
>   - Install the nightly LaunchAgent: your action, two commands in `docs/ops/README.md`. Or run `python scripts/rule_loop.py nightly --max-sessions 1` by hand after 16:20 ET.
>   - Register the controls and the arms under one freeze: the pin step first, then your `register`.
>   - Until then L6 is code with no rows.
> - **Your acceptance test against the code:** "every enabled rule has a ledger row with n, mean, SE, by regime". Today the enabled paper rule (`long_term`) has n (39 lots, 25 in the same-day era) and a mean, an SE only in this file (#70, #112), and no regime split. The test is not met, and it can be met with a review line (#70) before any new layer.
> - **Enhancement, in order:**
>   1. Run the loop nightly (your LaunchAgent) and register (your command): the paired tests of section 9 start counting sessions.
>   2. E2 (#65): grade the what-ifs with the strategy's own exit and the fill model (#131).
>   3. The edge ledger (#145), fed by the loop and the research scripts.
>   4. The bandit (#146) only when at least two signals pass L2's acceptance test in some regime.
>   5. RL last (#147).
> - **Tests (named after the mistake):** `test_the_bandit_weighted_a_signal_with_no_ledger_row`; `test_a_rule_was_enabled_with_no_backtest_row`.
> - **Live check:** step 1: `~/.trading-bot/rule_loop.sqlite3` exists and holds one judged session per night.
> - **Touches / needs his word:** step 1 is your action and your command; steps 2-5 are research and shadow until a paper change, which is your word.
> - **Depends on / order:** H1 (#102), E2 (#65), L2 (#129), the specs #141 to #147.

---

<a id="item-134"></a>

| **#134 · L7** · L7 Evaluation |
|:--|
| Type: architecture layer (section 13.2) |

**What you gave (detail)**

- **What it does:** P&L with SE and n everywhere; pre-registered splits only; manual trades excluded; weekly review from the tables, daytime
- **Replaces:** reviews written from memory at 02:00
- **Acceptance test:** A reviewer with no stake can reproduce every number from the ledger

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **What exists for L7:**
>
>   | L7 part | In the app | State |
>   |:--|:--|:--|
>   | P&L with SE and n everywhere | n and a noise word in the daily review (DR-MONEY); an SE only in the exit-arms report (`web/api.py:7378`) | partial (#70, #112) |
>   | Pre-registered splits only | the review's fixed split list S1 to S11 (`research/practice_splits.py`, DR-LEARN), pinned by a test; the arms pre-registrations | built for the review; never applied to a paper decision yet |
>   | Manual trades excluded | the review counts an operator Sell apart ("manual" in `path_performance`, LEARN-4; the trade cards label it) | built for the record; the page's totals still pool them (+$782.83 all lots, +$448.50 without the 5 operator Sells, #70) |
>   | Weekly review from the tables, daytime | the scripted review reads the tables; the hand-written day reviews do not, and they are written at night | H2 (#103), G6 (#99) |
>   | Replaces "reviews from memory at 02:00" | G6 found a figure labelled M ("no L4 since 10 Nov") that the table contradicts (5 Oct) | #99 |
>
> - **Your acceptance test, "a reviewer with no stake can reproduce every number from the ledger":** that is H5 (#106). It needs two things that are missing: every figure carries the query or the script line it came from (G6), and the verifier gets only the report and the ledger (H5). Today a day review has neither.
> - **What this file shows about it:** in going through your register, 17 claims did not fully hold against the code (#108). My own boxes needed 2 corrections (#92, #100) plus the two found later (#24, #57). A reviewer with no stake is not a luxury here.
> - **Enhancement, in order:**
>   1. The scripted review adds the lines L7 asks for: SE and n beside every money total (#70), manual trades apart on every total (they are apart in the record already), the capability "last reached" block (#99), the feed coverage (#127).
>   2. One weekly review document, Sunday daytime, made from those lines, with your yes or no on each planned change (H2, #103; R-J, #126).
>   3. Each figure in it carries its source; one independent verifier per week (H5, #106).
> - **Tests (named after the mistake):** `test_a_money_total_was_shown_without_its_n_and_se`; `test_a_weekly_figure_had_no_query_or_script_line`; `test_an_operator_sell_was_pooled_into_a_strategy_total_on_the_page`.
> - **Live check:** the first weekly review reproduces, by its own queries, the 24 Nov figures of #116 (6 lots, -$425.78).
> - **Touches / needs his word:** the review and the page's text (display only); the weekly rhythm is your decision (#4, #103).
> - **Depends on / order:** G6 (#99), H2 (#103), H5 (#106), E7 (#70).

## 13.3 Phased build plan

---

<a id="item-135"></a>

| **#135 · Phase 0** · Stop the bleeding; make the record usable |
|:--|
| Type: build phase (section 13.3) |

**What you gave (detail)**

- **Your text:** Phase 0: stop the bleeding and make the record usable (this week). Items: section 9 "Tonight" and "This week". Gate: nightly loop running; every what-if re-graded with real ladder + fees + fill model; hard rules R-A to R-J live; no new paper bet.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Your section 9 steps, with what this file found for each:**
>
>   | Step | Items | What the boxes found | Box |
>   |:--|:--|:--|:--|
>   | Tonight 1 | E1: pin step, your `register`, two LaunchAgent commands | not done: no `rule_loop.sqlite3`, no `change_ledger.jsonl` in the data folder; all three are your actions | #64, #102, #133 |
>   | Tonight 2 | G1 R17; G2 the 0.15 row; G3 the 2027 rows | G1: the picker fix wins back 7 of 16 sessions with no rule loosened. G2: confirmed; the log prints a deleting remedy 267 times a day. G3: the BLS dates need a person's reading by Thu 3 Dec | #94, #95, #96 |
>   | Tonight 3 | F11/G4 the half day | the engine already stops every proposer from 12:39 on 27 Nov; the `long_term` half-day tests pass on HEAD | #90, #97 |
>   | Tonight 4 | E10 revert the six lenient `macd_rsi` rows | shadow rows; see #73 | #73 |
>   | This week 5 | E2/E3/C9 re-grade every what-if | the real missing piece; nothing graded this way yet | #65, #66, #45 |
>   | This week 6 | B7/B8/B10 must-fill stop, the watch acts, session-end on the last bid | must-fill stop and the acting watch measured about zero; the session-end fallback (R-C) is a fair rule | #30, #31, #33, #118, #119 |
>   | This week 7 | C2/C3/C7 15-min pause after any exit | your own section 11 says it is negative on the same-day days; arm first | #38, #120 |
>   | This week 8 | D1-D11, D14, G8 data fixes | several already built (held read, per-endpoint windows); the clock check is an alarm (#124) | #47-#57, #101 |
>   | This week 9 | F1/F2/F5/F7/F9/F10 the shadow strategies | real: the `macd_rsi` and drive caps are dead in shadow; the what-if risk rules change 0 rows on this week's data | #80-#89 |
>   | This week 10 | C6 gate-first picker; C8 tag manual Sells; E7/E8 SE and n | as boxed | #42, #44, #70, #71 |
>
> - **Your Phase 0 gate, item by item:**
>   1. "Nightly loop running": not met, and it is your action (the LaunchAgent).
>   2. "Every what-if re-graded with real ladder + fees + fill model": not met; E2 and C9 are the build.
>   3. "Hard rules R-A to R-J live": this file advises against shipping four of them as hard rules (R-A arm, R-B measured about zero, R-G would stop `long_term`, R-H alarm only), and R-D is already true (#117-#126). As written, the gate would ship two bets (R-A, R-G) under the "failure mode" label.
>   4. "No new paper bet": consistent with your R-J (#126).
> - **A smaller Phase 0 gate this file can support:** the loop runs; the what-ifs are graded by E2 and C9; R-C, R-F (the read rule), R-I (the picker part) and R-J are live; the 0.15 row is protected (G2); the BLS and Q4 rows are entered by a person; nothing else changes on paper.
> - **Touches / needs his word:** every paper item above is your word; the loop and the registration are your actions.
> - **Depends on / order:** this box is an index of #1-#134.

---

<a id="item-136"></a>

| **#136 · Phase 1** · The backtester |
|:--|
| Type: build phase (section 13.3) |

**What you gave (detail)**

- **Your text:** Phase 1: the backtester (2 weeks). Build research/backtest/: loads the 1,743 tape sessions plus SPY/QQQ plus the option-book snapshots; walk-forward (train 12 months, test 1 month, roll); option pricing by the recorded book where available, else a Black-Scholes bridge with recorded IV; fill model; fees. Runs the signal library of L2 against the regimes of L1 on shares and on options. Gate: reproduces the live record's 37 lots within fees; reports for every (signal, regime, instrument) the mean after-cost return, SE, n, max drawdown. Decision at the gate: if no (signal, regime, instrument) cell has a lower bound > 0, long_term goes to shadow and the shares/index track becomes the paper strategy.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **What exists that Phase 1 would reuse (at `20529576`):**
>   - **The rule loop's replay** (`shadow_learning/rules/research/replay.py`, T1.4): own-book session loop, carried lots, the live exit functions through the frozen config, R1-R22 including R20, R21 and R22, decision parity checked on the 12 real `long_term` entries of 4-12 Nov ("wiring check, n=12, not evidence").
>   - **Two price tiers, never pooled:** the own option book (`webull_chain`, from 28 Sep 2026) and bought OPRA `cbbo-1m` (33 sessions).
>   - **`Backtester`** is unwired on purpose (LL24: a second engine beside `ExitLadder` is "the two-copies defect").
>   - **The 8-year TSLA tape** (2,014 sessions in the research ledger; your "1,743" was not reproduced here) and SPY/QQQ 1-minute from 2018 (bought for M4, #129).
> - **Three facts that change your plan:**
>   1. **Option prices before Sep 2026 do not exist on this machine.** The tape is the underlying only, and the bought OPRA covers 33 sessions. A Black-Scholes bridge with "recorded IV" has no recorded IV before 28 Sep 2026. Before that every option price would be MODELLED: CLAUDE.md section 5, "modelled prices must never be quoted as recorded ones", and tiers are never blended. So a 2018-2025 walk-forward on options is a model of a model. On shares and index levels it is real.
>   2. **"Reproduces the live record's 37 lots":** the record has 39 `long_term` lots (4-24 Nov). Decision parity on the first 12 is already measured (T1.4). Fill parity was reported, not gated.
>   3. **"long_term goes to shadow and the shares/index track becomes the paper strategy":** the bot cannot place a share order (W6; `broker/webull.py:2710`), and index options are R1-refused on this equity (#130). The "shares/index track" is a broker and risk rewrite and a scope change (your 16 Nov decision: TSLA single-leg long options only).
> - **Enhancement (the honest Phase 1):**
>   - (a) A research backtester on the UNDERLYING (shares and index levels), walk-forward (12 months train, 1 month test, roll), on the tape to 16 Sep 2025 with the final year sealed, for the L2 signals by L1 state: real data, cheap, answers "is there any direction edge at all" (the ledger's T01 says none on TSLA).
>   - (b) Options only on the recorded tiers (Sep 2026 on, plus the 33 OPRA sessions), through the existing replay, never pooled with (a).
>   - (c) Your gate decision stays, with one change: if no cell has a positive bound, `long_term` goes to shadow (a settings row, `long_term_mode`), and any shares track waits for its own scope decision and build.
> - **Tests (named after the mistake):** `test_a_modelled_option_price_was_reported_beside_a_recorded_one`; `test_the_walk_forward_trained_on_the_month_it_tested`; `test_the_backtester_opened_the_sealed_year`.
> - **Touches / needs his word:** research only; the gate decision and any shares track are yours.
> - **Depends on / order:** L0 (#127), L1 (#128), L2 (#129), specs #141 (backtester) and #143 (pricing bridge).

---

<a id="item-137"></a>

| **#137 · Phase 2** · Data expansion |
|:--|
| Type: build phase (section 13.3) |

**What you gave (detail)**

- **Your text:** Phase 2: data expansion (parallel with Phase 1). Add the top-20 QQQ constituents 1-min (Webull non-display bars, 300/60 s), IV rank by clock, official open, event calendar through 2027. Gate: L0 acceptance.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Each Phase 2 item, against what runs:**
>
>   | Item | State | Box |
>   |:--|:--|:--|
>   | Top-20 QQQ constituents, 1-min | not built; the market lane (2 symbols, one batch a cycle, record only) is the pattern; whether the vendor's batch takes 20 symbols is not verified | #127 |
>   | "Webull non-display bars, 300/60 s" | the tier of your key is not known in the code ("the tier of his key is not known", F16); 300 per 60 s is CLAUDE.md's figure for the option endpoints (Non-Display, 17 Oct changelog); the bars endpoint's figure is not in the repo | #101, #115 |
>   | IV rank by clock | built for the index ATM IV at each `long_term` buy (F5, 24 Nov); about 27 earlier sessions at 10:04, past 30 about Fri 27 Nov | #127 |
>   | Official open | built; the vendor open equalled the 09:30 bar open on every logged session since 14 Oct | #14 |
>   | Event calendar through 2027 | FOMC through Nov 2027 done; Tesla Q1 2027 rows are guesses; CPI and jobs 2027 wait for a person's reading of bls.gov (403 to the bot); Q4 2026 needs confirming 2-4 Jan | #63, #94, #96 |
>
> - **Gate (L0's acceptance: 99% of session minutes have every feed):** met on 24 Nov for TSLA, SPY and QQQ (390 of 390 each) and 387 chain books (#127); missed badly on 17 Nov (22 of 390 accepted chain minutes). It needs a daily coverage line before it can be called met.
> - **Order, said plainly:** the calendar rows are the only Phase 2 item with a date that bites (4 Dec for the alarm, 30 Dec and 27 Jan for R17). The constituents lane is the only one with new requests and new code; it is record only until L2 uses it, so it can wait for Phase 1's first answer.
> - **Enhancement:** as #127 (the coverage line first, then a constituents lane of 5 symbols, record only, its own window and breaker, pinned off on prod), #96 (the BLS rows) and #94 (Q4).
> - **Touches / needs his word:** the lane is new requests (your word); the BLS rows need a person.
> - **Depends on / order:** L0 (#127); in parallel with Phase 1 (#136), as you wrote.

---

<a id="item-138"></a>

| **#138 · Phase 3** · Signals with published support |
|:--|
| Type: build phase (section 13.3) |

**What you gave (detail)**

- **Your text:** Phase 3: signals with published support (3-4 weeks). Implement the cross-section market-direction signal (regularized linear on lagged constituent returns, 5-min horizon, per Huddleston et al.) and the index first-half-hour -> last-half-hour rule as L2 members; target QQQ/SPY first, TSLA via beta second. Gate: walk-forward lower bound > 0 after costs on at least 24 months out of sample. Then one paper arm at a time under the section 9 rule.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **The two signals, against what is already known (`docs/audit/research/LEDGER-what-has-been-tried.md`):**
>   - **First half-hour → last half-hour:** T01 (line 20) tested it on the TSLA tape with 10 other cheap signals: 0 of 11 survived, 1,173 validation sessions. On the index it is not tested in the repo; LL11 (line 252) puts the published intraday momentum at about 2.6 bp a day gross, and "7,846 intraday rules on 5-minute SPY data: none significant after data-snooping control".
>   - **Cross-section market direction (your "Huddleston et al."):** not in the ledger, and I did not check the source. It needs the constituents tier (L0, #127), which is not held.
> - **"Target QQQ/SPY first, TSLA via beta second": scope and instrument, said plainly.**
>   - The bot trades TSLA options only (your 16 Nov scope).
>   - It cannot place a share order (W6).
>   - An index OPTION spread is refused by R1 under $2,000 of equity (#130).
>   - A single-leg QQQ or SPY option is possible in code only after the same symbol work as N13/F16 reversed. F16 records SPY and QQQ bars, record only, and "nothing trades SPY or QQQ".
>   - A signal on QQQ is tradeable here only as a TSLA option through beta, which adds the TSLA-specific noise the signal does not predict.
> - **The cost bar any of these must clear:** the option's round trip. #104 measured about $33.55 of spread a `long_term` lot. LL11's rough sum: a 13 bp move at delta 0.5 is $16 to $29 a contract. A 2.6 bp/day edge cannot pay that on options; it might on shares (which the bot cannot trade).
> - **Your gate is the right one** (a lower bound above zero after costs on at least 24 months out of sample). Data for an index walk-forward is held (SPY and QQQ 1-minute from 2018, #129; the hold-out 2025-01 to 2026-09 was opened once, by M4, for a different family).
> - **Enhancement, in order:**
>   1. Pre-register the index half-hour rule on SPY/QQQ (2018 to Sep 2025 walk-forward; costs of an index option and of shares stated apart; Holm over the family). One run.
>   2. The cross-section signal only after the constituents tier exists (#127, #137).
>   3. A passing signal goes in as an L2 member, then as one rule-loop arm on a TSLA contract (the section 9 rule: one paper arm at a time).
> - **Tests (named after the mistake):** `test_the_index_rule_was_costed_as_shares_and_traded_as_options`; `test_the_out_of_sample_window_overlapped_the_m4_hold_out`.
> - **Touches / needs his word:** research only. Trading an index or shares is a scope decision for you.
> - **Depends on / order:** Phase 1 (#136), L2 (#129), L0 (#127).

---

<a id="item-139"></a>

| **#139 · Phase 4** · Learning (bandit, then RL) |
|:--|
| Type: build phase (section 13.3) |

**What you gave (detail)**

- **Your text:** Phase 4: learning (after Phase 3 has at least one validated signal). Contextual bandit (Thompson sampling) over validated signals, context = L1 state; reward = after-cost P&L per trade. Then, and only then, an RL research track under a written protocol: offline RL on the backtester's simulator, fixed train/validation/test by time, leakage audit, execution assumptions stated, and a published-benchmark comparison before any shadow deployment. Gate: the RL policy must beat the bandit out of sample after costs on 12 months; otherwise it is shelved with its report.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Its own entry condition is not met:** Phase 4 starts "after Phase 3 has at least one validated signal". Today none exists (#129, #138), and the forward tests that could make one (the rule loop) have not run (#133).
> - **What exists that it would sit on:** the replay (a simulator of the bot's own exits and rules on recorded books), the arms' paired reader, the money sample of the daily review. No bandit, no RL code (your specs #146, #147).
> - **Two cautions for when it starts, said plainly:**
>   1. A bandit with "reward = after-cost P&L per trade" learns from one trade a session or fewer per arm. At ~1.5 independent windows a session (the drive) or about 5 lots a day (`long_term`), the posterior moves on noise for months. A rule that the bandit may only REWEIGHT signals that already passed L2's bound (your text) keeps it from enabling noise; that rule must be a test.
>   2. RL on "the backtester's simulator" inherits its price tier. Before Sep 2026 option prices are modelled (#136), so an RL policy trained on 2018-2025 options learns the model's errors. Train it on the recorded tier only, or on the underlying.
> - **Your gate (RL must beat the bandit out of sample after costs on 12 months, or it is shelved with its report):** sound, and it matches section 8 ("refusing to conclude is a valid outcome").
> - **Enhancement:** none now. When Phase 3 passes: the bandit as a shadow allocator first (it writes weights; nothing reads them for orders) for 30 sessions, then a paper change on your word.
> - **Tests (named after the mistake), for later:** `test_the_bandit_enabled_a_signal_with_no_ledger_row`; `test_the_rl_policy_was_trained_on_modelled_option_prices`.
> - **Touches / needs his word:** nothing now.
> - **Depends on / order:** Phase 3 (#138), specs #146 and #147.

---

<a id="item-140"></a>

| **#140 · Phase 5** · Premium-selling family |
|:--|
| Type: build phase (section 13.3) |

**What you gave (detail)**

- **Your text:** Phase 5: the premium-selling family (research track, separate risk model). Defined-risk credit spreads on QQQ/SPY (and TSLA only if its own ledger supports it) when IV rank is high; sized so a max-loss day is under 2% of float; event windows excluded. Gate: same as Phase 3.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **What the repo already holds on this (L3, #130):**
>   - **The VRP shadow** (record only, 9-24 Nov, 16 sessions of each of 8 structures, modelled marks): the defined-risk spreads lost (iron condor -$128, bull put spread -$290, iron butterfly -$1,810, bear call spread -$31). The undefined-risk ones gained, and this account can never hold those.
>   - **The ledger:**
>     - T09 (line 28): the credit net of friction was positive on 33 of 33 sessions at formation; Stage 2 (exits) was running.
>     - R3 (line 106): the 1-3 day iron condor result was weakened (t 0.78 under an equally registered convention; assignment of $35,750 to $38,000 of stock if held to expiry on a $1,000 float).
>     - P1 (line 126): "THE BOT COULD NOT TRADE IT": a SPY share costs about $769, so 100 shares is 77 times the float; R1 refuses spreads under $2,000 of equity; R5 needs a width of 15 to 30.
> - **"Sized so a max-loss day is under 2% of float":** 2% of $2,000 is $40. A $1-wide condor's max loss is about $100 a lot (P1). No defined-risk spread of the tested widths fits 2% with even one lot. The same arithmetic as L5 (#132): the sizing rule and the instrument disagree.
> - **What it needs before any paper use, in order:**
>   1. Scope (your word: TSLA single-leg long options only today).
>   2. Equity at or above R1's $2,000 floor (the trading base is $1,043.69, #100) and a margin account.
>   3. The spread order path: `OrderIntent.is_spread` exists for R1, but no spread has ever filled on this account: in the ledger 0 of 217 filled orders cover more than one contract (`fill`, grouped by order).
>   4. The research gate (as Phase 3: a bound above zero after costs on 24 months out of sample), on recorded option prices only.
> - **Enhancement now (record only, no scope change):** finish the VRP shadow's own plan item: call `_safe_to_open_structure` (`shadow_learning/research/vrp_shadow.py:376`, still uncalled, plan T5.2), keep only the defined-risk structures in its report, and add the IV rank at the open of each structure, so the "IV rank high" condition can be read after 30 sessions.
> - **Tests (named after the mistake):** `test_the_vrp_shadow_opened_a_structure_its_own_gate_would_refuse`; `test_an_undefined_risk_structure_was_reported_beside_the_defined_risk_ones`.
> - **Touches / needs his word:** the shadow change is bot-loaded (`app.py` calls the VRP step): on your list. Anything on paper is a scope decision.
> - **Depends on / order:** L3 (#130), L5 (#132), Phase 3's gate (#138).

## 13.4 Specs Claude Code needs

---

<a id="item-141"></a>

| **#141 · Spec** · Backtester |
|:--|
| Type: build spec (section 13.4) |

**What you gave (detail)**

- **Your text:** Backtester. Inputs: bars/webull-<day>.jsonl (TSLA, SPY, QQQ), parquet/option_book/date=*/, the event calendar, a fees table (per-contract commission + regulatory fees + spread model). Protocol: no bar used before it would have been final (65 s + confirmation); decisions at the cycle clock; walk-forward only; every parameter sweep reported with the number of configurations tried (multiple-testing correction, Holm or White's reality check). Output: one row per (signal, regime, instrument, horizon, parameter set) with n, mean, SE, hit rate, after-cost Sharpe, max drawdown, and the same for the control.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **How much data your listed inputs hold (the data folder, read-only, 24 Nov 2026):**
>   - `bars/webull-<day>.jsonl` (TSLA): 42 days, from 28 Sep 2026.
>   - SPY/QQQ day files: 31 for SPY (the October lane files and the new lane since 24 Nov).
>   - `parquet/option_book/date=*`: 51 days, from 16 Sep 2026 (16-25 Sep from other sources, excluded by name in the loop).
>   - So these inputs give about 40 sessions, not years. The years are in the bought tapes: the 8-year TSLA 1-minute tape, SPY and QQQ from 2018 (#129), and 33 OPRA sessions. They are other tiers and never pooled with these (CLAUDE.md section 5).
> - **What already implements most of the spec:** the rule loop (`shadow_learning/rules/`, built 17 Nov).
>   - **One engine:** the replay uses the live exit functions and R1 to R22 through a frozen copy of the configuration (T1.4); `Backtester` stays unwired on purpose (LL24).
>   - **Bars used only after they were final:** the bar book's `final_at` and `confirmed_by`. Not a fixed "65 s": vocabulary 4 measured finality 7 to 63 s after the minute on 18 of 40 recorded sessions, 8 sessions with no served bar, and 8 late by 510 to 6,129 s. A fixed delay would read a bar that was not yet final on those days.
>   - **Decisions at the cycle clock**, on frozen inputs, a re-run writing the same rows.
>   - **Statistics** (`rules/stats.py`): the studentised bootstrap-t, Holm, the trial counter that never falls (`~/.trading-bot/trials.json` plus the loop's own count), the deflated Sharpe shown and never used as a gate.
>   - **What it lacks against your spec:** the output row per (signal, regime, instrument, horizon, parameter set) with n, mean, SE, hit rate, Sharpe after costs, max drawdown and the control's same row. The loop stores per rule and per session; the regime and instrument dimensions do not exist (L1, L3).
> - **Your protocol, checked:** "walk-forward only" and "every sweep reported with the number of configurations tried" match the loop's rules (the trial count; a dead family needs a stated reason). White's reality check is not in `stats.py`; Holm is.
> - **Enhancement (one engine, not a second):**
>   1. A report layer over the loop's database and the tape scripts that writes your output table (the edge ledger, #145), one row per cell, with the trial count beside it.
>   2. Regime and instrument as columns only once L1 and L3 exist; until then they read "none".
>   3. White's reality check beside Holm only if a sweep has many correlated cells.
>   4. Never a new backtester beside the replay (the "two copies" defect).
> - **Tests (named after the mistake):** `test_a_bar_was_read_before_its_final_at`; `test_a_backtest_row_had_no_trial_count`; `test_two_engines_disagreed_on_one_session`.
> - **Touches / needs his word:** research only.
> - **Depends on / order:** the loop running (#133), the edge ledger (#145), L1 (#128), L3 (#130).

---

<a id="item-142"></a>

| **#142 · Spec** · Fill model |
|:--|
| Type: build spec (section 13.4) |

**What you gave (detail)**

- **Your text:** Fill model. Entry: limit at mid + 1 tick, filled with probability 0.7 if the touch is reached within 2 cycles, else cancelled; options: mid + 2 ticks. Exit: stop at bid - 3 ticks must-fill (assume fill at bid - 1 tick on average); target at bid. Session-end: fill at bid - 2 ticks. Calibrate against the 2 weeks of recorded paper fills and re-fit monthly.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Measured: the paper fills against the recorded book's touch (`fill`, read-only; Webull fills since 4 Nov 2026; `touch_residual` is favourable-positive on both sides, `storage/trades.py`, `residual_of`):**
>
>   | Side | Fills | Touch known | At the touch exactly | Mean against the touch | Mean against our own limit |
>   |:--|--:|--:|--:|--:|--:|
>   | buy | 39 | 33 | 24 | +$0.039 (better than the ask) | +$0.035 |
>   | sell | 39 | 33 | 14 | -$0.078 (worse than the bid) | +$0.243 (well above the limit) |
>
>   - The book's touch sits on average 16.6 s from the fill (at most 106 s; `touch_gap_s`). So part of each residual is the price moving between the book and the fill. Sells include the stops, sold into falling bids, which explains why they read worse.
>   - Sells filled 24 cents above their own limit on average: the 3-tick concession is mostly not needed on this venue (EXIT-FILL: a marketable sell fills at the best bid).
> - **Your spec against the record:**
>   - **"Entry: limit at mid + 1 tick, fill probability 0.7":** this is the dead family `passive_limit_orders` (the ledger's N3: passive-then-chase at the mid, -$5.11 a trade, 25 of 33 sessions negative; #24, #131). The bot's entries are marketable at the ask and filled 10 of 11 times on 23-24 Nov. A model of a mid limit models an order the bot does not send.
>   - **"Exit: stop at bid - 3 ticks must-fill, assume fill at bid - 1 tick":** the stops filled at or above the decision bid 12 of 14 times (#30). Bid - 1 tick is conservative for this venue, which is the right direction for a model (CLAUDE.md section 4: "the simulator is pessimistic by construction").
>   - **"Calibrate against the 2 weeks of recorded paper fills":** the paper venue fills at the touch. A model calibrated on it is optimistic for any real venue, so calibrate only toward caution.
> - **What exists:** the simulator's fill model (`broker/simulator.py`: crosses the spread, caps at the displayed size, charges fees the paper venue does not, makes partial fills). It is the one model the repo already treats as the conservative reference.
> - **Enhancement:**
>   1. One fill model for every grade (#131, C9 #45), starting from the simulator's rules: buy at the ask, sell at the bid less one tick, the fee per contract, a cap at displayed size.
>   2. The two residual columns above as its daily check (your "re-fit monthly", but only ever toward caution).
>   3. No mid-limit entry model unless that family reopens.
> - **Tests (named after the mistake):** `test_the_fill_model_was_calibrated_toward_the_paper_venues_optimism`; `test_a_what_if_assumed_a_mid_fill_the_bot_never_sends`.
> - **Touches / needs his word:** research and grading only.
> - **Depends on / order:** C9 (#45), E2 (#65), L4 (#131).

---

<a id="item-143"></a>

| **#143 · Spec** · Option pricing bridge |
|:--|
| Type: build spec (section 13.4) |

**What you gave (detail)**

- **Your text:** Option pricing bridge. Use the recorded book when a snapshot exists within 60 s; otherwise Black-Scholes with the recorded IV at that clock and strike, with theta accrued; mark the row as modelled. Never grade a modelled row as evidence for enabling a rule; it is for ranking only.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **What exists (at `20529576`):**
>   - `compute/greeks.py` (Black-Scholes delta, implied vol: `bs_delta`, `implied_vol`).
>   - `compute/repricer.py` (`build_surface` at line 125, `reprice` at line 366: the live drive's pricing step from the book's IVs).
>   - In the rule loop's replay:
>     - the recorded book is the price;
>     - a lot whose contract leaves the book for 3 sessions closes at intrinsic value, labelled `modelled`;
>     - bought OPRA minutes get computed IV and delta, labelled computed;
>     - a stale bid is never a fill.
>   - The pieces of your bridge exist. The bridge itself (book within 60 s, else BS from the recorded IV) is not one function.
> - **Your rule "never grade a modelled row as evidence" is CLAUDE.md section 5** ("Modelled prices must never be quoted as recorded ones"; tiers never blended). The loop already keeps it: its report shows "the share of net that came from carried, modelled and stale prices".
> - **Two limits, said plainly:**
>   1. **"The recorded IV at that clock and strike"** exists only where the book has it: from 28 Sep 2026 on (and the 33 OPRA sessions, as computed IV). For 2018-2025 there is no recorded IV at any strike. So the bridge cannot price the tape years (Phase 1, #136). There it would need a modelled surface, which your rule makes "ranking only": the tape years can rank ideas on options, never enable one.
>   2. **"Within 60 s":** the loop judges freshness by each band's own measured 90th-percentile quote age (the warm band's median was 183 s on 19 Oct). A flat 60 s would call most warm rows modelled. Use the band's own age, as the loop does.
> - **Enhancement:** one function, `price_at(contract, instant)`. It returns the book row with its age when one is fresh for its band, else a Black-Scholes price from the nearest recorded IV of that expiry (the repricer's surface), with `basis` set to `recorded`, `modelled` or `none`. Every reader takes the basis with the price. The grade (E2, #65) refuses a `modelled` basis as evidence and keeps it for ranking.
> - **Tests (named after the mistake):** `test_a_modelled_price_was_graded_as_evidence`; `test_the_bridge_priced_2019_with_an_iv_nobody_recorded`; `test_a_warm_band_row_was_called_stale_at_60_s`.
> - **Touches / needs his word:** research and grading only.
> - **Depends on / order:** E2 (#65), Phase 1 (#136), the fill model (#142).

---

<a id="item-144"></a>

| **#144 · Spec** · Regime features (L1) |
|:--|
| Type: build spec (section 13.4) |

**What you gave (detail)**

- **Your text:** Regime features (L1). gap %, minutes since open, realized range so far / 20-day ATR, trend ratio so far, QQQ open-to-now, TSLA-QQQ beta residual, IV rank at clock, days to next event. Discretize to at most 12 states or the ledger will never reach n.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Each feature, against what is recorded now:**
>
>   | Feature | Recorded where | State |
>   |:--|:--|:--|
>   | gap % | rule vocabulary 4 `gap_pct` (closed bars); the entry record's `tape` | built |
>   | minutes since open | the entry record (`tape`) | built |
>   | realised range so far / 20-day ATR | the range so far is in the entry record (high, low); no 20-day ATR | missing ATR |
>   | trend ratio so far | none | missing |
>   | QQQ open-to-now | the market lane's QQQ 1-minute bars (record only, since 24 Nov; and the M4 tape from 2018) | data held; feature not computed |
>   | TSLA-QQQ beta residual | none | missing (M6 tested QQQ context for MACD/RSI: no effect) |
>   | IV rank at clock | the entry record, index ATM IV, about 27 earlier sessions at 10:04 on 24 Nov | built, young |
>   | days to next event | `data/events.py` (`next_scheduled`) | the calendar is built; the feature is not computed |
>
> - **"At most 12 states or the ledger will never reach n": the arithmetic agrees, and it is tight.** At the floor of 30 independent windows per state and 12 states, a strategy needs 360 windows. The drive makes about 1.5 independent windows a session, so about 240 sessions (about a year); `long_term` makes 4 to 8 lots a day, so about 60 sessions, if the states were equally common, which they will not be. A rare state (a 3% gap day) waits far longer. Fewer states (4 to 6) are more honest for this account.
> - **The research ledger on regimes:** `price_bar_regime_classifiers` and `realised_volatility_regime` are dead families (M5: 0 of 10 cells; #128). This feature set uses price bars, so it needs a `stated_reason` and a new data tier to reopen the family. The QQQ-relative features and the IV rank are the parts that are not purely TSLA price bars.
> - **Enhancement:** compute the 8 features at each cycle clock from closed bars only (the vocabulary's rule), as a record beside the entry record. Fit the discretisation once, on the tape to Sep 2025 with the final year sealed, and pre-register it. Then never re-fit it on the data it judges.
> - **Tests (named after the mistake):** `test_a_regime_feature_read_a_bar_that_had_not_closed`; `test_the_states_were_cut_on_the_sessions_they_judge`; `test_the_atr_used_the_utc_date`.
> - **Touches / needs his word:** record and research only.
> - **Depends on / order:** L1 (#128), L0 (#127).

---

<a id="item-145"></a>

| **#145 · Spec** · Edge ledger schema |
|:--|
| Type: build spec (section 13.4) |

**What you gave (detail)**

- **Your text:** Edge ledger schema. edge_ledger(signal, regime, instrument, horizon, params_hash, window_start, window_end, n, mean_after_cost, se, hit_rate, sharpe, max_dd, enabled, enabled_by, enabled_at). Only the backtester and the paired-arm job may write enabled.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **What exists:** no `edge_ledger` table. The nearest things:
>   - The rule loop's database (`<data_dir>/rule_loop.sqlite3`, never created live yet): per-rule, per-session results; a `promotion` row when a rule passes S6, whose `approved` is set ONLY by your own command `scripts/rule_loop.py approve <rule_id> --words "..."` (LEARNING-LOOP, CLAUDE.md section 5).
>   - The arms reader (`scripts/od_arms_report.py`), read-only.
>   - The research ledger (prose).
> - **The one change your schema needs, said plainly: "Only the backtester and the paired-arm job may write `enabled`."** In this repo no job may turn anything on for paper by itself. The Apply gate refuses a `long_term` change without an approved promotion row, and only you approve. Shadow auto-promotion is the one exception you set (9 Nov: shadow keys only, 5 trades, never `long_term`). So in this ledger `enabled` must mean "eligible": the jobs may write `eligible` and its numbers, and only your `approve` command writes `enabled_by` and `enabled_at`. Otherwise the edge ledger becomes a second path to paper.
> - **Where it should live:** in the rule loop's database, not the live ledger (the loop writes only its own three locations), and not mirrored to the shared Postgres without your yes (RULES-10).
> - **The columns, checked:** `n`, `mean_after_cost`, `se`, `hit_rate`, `sharpe`, `max_dd` match H4 (#105) and L7 (#134). Add three:
>   - `trials` (the count of configurations tried when the row was written, from the trial counter), so a reader can deflate;
>   - `price_basis` (`recorded`, `modelled`, `mixed`), so a row from modelled prices can never be read as evidence (#143);
>   - `data_tier` (own book, OPRA, tape), because tiers are never pooled.
> - **Enhancement:** the table, its writer in the loop's report layer (#141), the `approve` command extended to name a ledger row, and the review reading it.
> - **Tests (named after the mistake):** `test_a_job_wrote_enabled_without_the_operators_approve`; `test_an_edge_row_from_modelled_prices_was_read_as_evidence`; `test_two_data_tiers_were_pooled_in_one_edge_row`.
> - **Touches / needs his word:** research only. Enabling stays your command.
> - **Depends on / order:** the backtester report (#141), the pricing bridge (#143), H4 (#105).

---

<a id="item-146"></a>

| **#146 · Spec** · Bandit |
|:--|
| Type: build spec (section 13.4) |

**What you gave (detail)**

- **Your text:** Bandit. Thompson sampling, Gaussian reward, one arm per validated (signal, instrument); context = regime state; prior from the ledger; exploration capped at 10% of trades; reset on any code version change of the signal.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Nothing exists, and nothing can be allocated yet:** "one arm per validated (signal, instrument)" needs at least two rows of the edge ledger (#145) that passed L2's bound; there are none (#129, #138).
> - **Your spec against the repo's rules, checked:**
>   - "Prior from the ledger": good, and it must be the after-cost mean and SE of the ledger row, not the raw win rate (H4, #105).
>   - "Reset on any code version change of the signal": the repo marks a change by `strategy_parameter_version` (a bump restarts every reader that cuts at the version). A code change of a signal does not bump it today (the loop stores no replay-code version; #117). So "reset on a code change" needs a code-version mark first.
>   - "Exploration capped at 10% of trades": on paper that is still a paper bet chosen by a model. Under your R-J (#126) and the Apply gate, the bandit's allocation can be shadow weights only, until you approve a weighting as a paper change.
> - **What a bandit will see on this account, said plainly:** a few trades a day across arms. With a Gaussian prior and per-trade rewards of SD about $120 (one stop at 15% on an $8 contract, #132), the posterior needs dozens of trades per arm before it moves on evidence rather than noise.
> - **Enhancement, for when two signals pass:** a shadow allocator that writes its weights each evening into the loop's database (record only; nothing that trades reads it), for 30 sessions. Then compare its weighted P&L with equal weights, as a paired test. A paper change only on your word.
> - **Tests (named after the mistake):** `test_the_bandit_weighted_a_signal_with_no_eligible_ledger_row`; `test_the_bandit_kept_its_posterior_across_a_code_change_of_a_signal`; `test_the_bandit_weights_reached_an_order`.
> - **Touches / needs his word:** nothing now.
> - **Depends on / order:** the edge ledger (#145), two validated signals (#129, #138), Phase 4 (#139).

---

<a id="item-147"></a>

| **#147 · Spec** · RL protocol (Phase 4 only) |
|:--|
| Type: build spec (section 13.4) |

**What you gave (detail)**

- **Your text:** RL protocol (Phase 4 only). Environment = the backtester's simulator with the fill model; state = L1 features + position; action = {flat, long, short} x size in {0, 1}; reward = after-cost P&L minus a drawdown penalty; offline data = the walk-forward windows; train on 2018-2023, validate 2024, test 2025-2026, never re-touch test; report the number of seeds and configurations; compare to the bandit and to do-nothing; deploy to shadow only if it wins on test after costs.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Nothing exists; Phase 4 only (#139).** Your protocol is careful: a fixed split by time, the test set never touched again, seeds and configurations reported, do-nothing as a benchmark, shadow only after a win on test after costs.
> - **Three facts from this repo that the protocol must state:**
>   1. **"Train on 2018-2023, validate 2024, test 2025-2026": the repo's own seal is different.** The research ledger keeps the TSLA tape's final year (17 Sep 2025 to 16 Sep 2026) sealed and unopened (T01). SPY and QQQ's hold-out (2025-01 to 2026-09) was opened ONCE, by M4 (#129). So "test 2025-2026" overlaps data already spent by another family. Use the remaining sealed year for TSLA, and say which SPY/QQQ sessions M4 opened.
>   2. **"action = {flat, long, short} x size {0, 1}":** "short" on this account is not a sold option: the bot buys puts only, and a naked short is never allowed (a second SELL is treated as a naked short by the adapter). If the environment is the option simulator, map "short" to "buy a put" and say so. If it is the underlying, it is a shares strategy the bot cannot trade (W6).
>   3. **"Environment = the backtester's simulator with the fill model":** for options before 28 Sep 2026 every price is modelled (#136, #143). Train on the underlying, or on the recorded tier only, or label the policy "trained on modelled prices: ranking only".
> - **The number of configurations is the main risk:** RL searches many policies. Report the trial count beside every result and deflate (the repo's `deflated_sharpe`, `research/trials.py`, shown and never a gate). Section 5's floor of 30 independent windows applies to the test set too.
> - **Enhancement:** none now. When Phase 4 opens: a written protocol file, pre-registered and hashed (the arms pattern), before any training run.
> - **Tests (named after the mistake):** `test_the_rl_test_set_overlapped_the_sealed_or_spent_years`; `test_a_short_action_was_mapped_to_a_sold_option`; `test_the_rl_report_had_no_trial_count`.
> - **Touches / needs his word:** nothing now.
> - **Depends on / order:** Phase 4 (#139), the bandit (#146), the backtester (#141).

## 13.5 Kill criteria

---

<a id="item-148"></a>

| **#148 · Kill 1** · Phase 1 gate: no cell with lower bound > 0 |
|:--|
| Type: kill criterion (section 13.5) |

**What you gave (detail)**

- **Condition:** Phase 1 gate: no (signal, regime, instrument) cell with lower bound > 0 after costs
- **Action:** long_term to shadow; paper moves to the shares/index track

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **The first half is one settings row:** `long_term_mode` `shadow` stops new `long_term` paper entries and keeps the exits of open lots running (the tier gate is re-read every cycle; the learning-loop plan's T5.6). Never `long_term_enabled` false while lots are open: after a restart the shared ladder would sell them on the first priced cycle (plan T5.1).
> - **The second half cannot happen as written:** "paper moves to the shares/index track". The bot cannot place a share order (W6; `broker/webull.py:2710`, `"instrument_type": "OPTION"`), and index spreads are refused by R1 under $2,000 of equity (#130, #140). A shares track is a broker and risk rewrite and a change of your 16 Nov scope ("TSLA single-leg long options only").
> - **So the honest kill action is:** `long_term` to shadow, and paper flat until a validated cell exists. That is your own 13.6 rule ("flat is a trade", #153).
> - **When it can fire:** only after Phase 1 runs (#136), and on options only with the recorded tier (from 28 Sep 2026) or the 33 OPRA sessions. The tape years give no recorded option price.
> - **Tests (named after the mistake):** `test_the_kill_set_long_term_enabled_false_with_lots_open`; `test_the_kill_named_a_track_the_bot_cannot_trade`.
> - **Touches / needs his word:** the settings row is a paper change: your word at the gate.
> - **Depends on / order:** Phase 1 (#136), L3 (#130).

---

<a id="item-149"></a>

| **#149 · Kill 2** · Any paper arm: lower bound < 0 at 30 |
|:--|
| Type: kill criterion (section 13.5) |

**What you gave (detail)**

- **Condition:** Any paper arm: 30 paired sessions, lower bound < 0
- **Action:** arm killed and logged; never re-run with the same parameters

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **What already does this for shadow:** the daily review blocks a failed or money-lost step for its key and direction for 10 sessions (DR-MONEY, `research/rule_review.py`), and the research ledger's dead-family list keeps a dead idea from returning without a `stated_reason` (`docs/audit/research/dead-families.json`). The arms pre-registrations already contain kill rules at fixed looks (the 30th and the 60th paired judged session; 0.025 at each look).
> - **"Lower bound < 0 at 30 paired sessions": a caution.** Read literally, a bound below zero at 30 sessions does not show the arm is worse; it shows it is not proven better. Almost every arm will meet it at 30 (power is low: #4 and the arms notes). The pre-registrations kill on the paired DIFFERENCE being worse, or on futility, not on "not yet proven". Keep the pre-registered rule of each arm; this kill should not be a second, looser one.
> - **"Never re-run with the same parameters":** the rule loop hashes every rule version and registers it once (`rules/registered/<rule_id>.v<N>.<hash>.json`, write-once). A retired hash cannot be registered again, but a version with one changed field can. Add the retired hash to the dead-family list with the result, so a re-run of the same idea needs a `stated_reason`.
> - **Tests (named after the mistake):** `test_a_retired_arm_was_registered_again_under_a_new_version_with_no_reason`; `test_an_arm_was_killed_for_not_being_proven_better`.
> - **Touches / needs his word:** research only.
> - **Depends on / order:** the arms pre-registrations, the loop running (#133).

---

<a id="item-150"></a>

| **#150 · Kill 3** · Any live strategy: lower bound < 0 at n = 60 |
|:--|
| Type: kill criterion (section 13.5) |

**What you gave (detail)**

- **Condition:** Any live strategy: after-cost P&L lower bound < 0 at n = 60
- **Action:** strategy to shadow

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Measured now (`long_term_trades`, read-only, after fees, lots as units):**
>
>   | Sample | n | Sum | Mean a lot | SE | One-sided 95% lower bound |
>   |:--|--:|--:|--:|--:|--:|
>   | All lots, 4-24 Nov | 39 | +$782.83 | +$20.07 | $28.51 | **-$28.10** |
>   | The same-day era, 19-24 Nov | 25 | -$285.28 | -$11.41 | $25.41 | **-$54.35** |
>
>   - The bound is below zero on both samples. n is under 60, so your kill does not fire yet.
>   - At about 6 lots a session (25 lots in 4 same-day sessions), n = 60 comes in about 4 more sessions for all lots, and about 6 for the same-day era alone.
>   - **Lots are not independent windows:** several overlap in a day. On 20 Nov the tuner counted 17 independent windows from 29 graded trades (LEARN-3, CLAUDE.md section 5). Measured in windows, n = 60 is months away. The kill should name its unit; a lot count reaches 60 first.
> - **Which sample counts:** the same-day era is a different strategy from the overnight lots of 4-16 Nov (LONG-TERM-SAME-DAY, "any later reader must treat 19 Nov 2026 as a break"), and the stop changed again on 24 Nov (version 4). By your own E4 rule, n restarts at each version, so under R-J no version would reach 60 soon.
> - **The action is one settings row:** `long_term_mode` `shadow` (#148: never `long_term_enabled` false with lots open).
> - **Enhancement:** the review prints this bound every evening for each live strategy, with its unit and its version window (#70, #134), so the kill is a line anyone can read, not a calculation.
> - **Tests (named after the mistake):** `test_the_kill_counted_overlapping_lots_as_independent`; `test_the_kill_pooled_two_parameter_versions`.
> - **Touches / needs his word:** the shadow row is a paper change: your word when the line says so.
> - **Depends on / order:** E7 (#70), E4 (#67), R-J (#126).

---

<a id="item-151"></a>

| **#151 · Kill 4** · RL fails to beat the bandit |
|:--|
| Type: kill criterion (section 13.5) |

**What you gave (detail)**

- **Condition:** RL: fails to beat the bandit on the untouched test window
- **Action:** shelved with report; no second attempt without new data

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Phase 4 only (#139, #147).** Nothing exists to apply it to.
> - **"No second attempt without new data":** the repo's dead-family list already uses this form ("dead until a new data tier"). When RL is shelved, add it there with the report path and the data tier it was tested on, so the rule is checked by the same tool as every other dead idea.
> - **One addition:** the "untouched test window" must be stated before training (#147: the TSLA tape's final year is sealed; SPY and QQQ's 2025-2026 hold-out was opened once by M4).
> - **Tests:** `test_a_shelved_rl_policy_was_trained_again_on_the_same_tier`.
> - **Touches / needs his word:** nothing now.
> - **Depends on / order:** #139, #147.

---

<a id="item-152"></a>

| **#152 · Kill 5** · Premium-selling: a day loses > 2% of float |
|:--|
| Type: kill criterion (section 13.5) |

**What you gave (detail)**

- **Condition:** Premium-selling: any single day loses > 2% of float in backtest
- **Action:** sizing cut or family shelved

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **It fires at once on the structures the repo tested.** 2% of the $2,000 float is $40. One $1-wide condor can lose about $100 (P1, ledger line 126). The VRP shadow's defined-risk structures lost up to $1,810 over 16 sessions (iron butterfly; #140). So every defined-risk structure of the record breaks 2% on its worst day with one lot.
> - **"Sizing cut" has no room:** the size is already one lot, the minimum. The only cut left is a narrower width, which the ledger rated worse (verticals were the worst of T04's cells; the dead family `longer_dated_itm_vertical_structures`).
> - **So, said plainly:** with this float, Kill 5 shelves the family before it starts, unless the float grows or the 2% line is raised. Both are your decisions. It is consistent with R1 (no spread under $2,000 of equity) and with L5's arithmetic (#132).
> - **Tests:** `test_the_premium_backtest_sized_below_one_lot_to_pass_the_2_percent_line`.
> - **Touches / needs his word:** research only.
> - **Depends on / order:** Phase 5 (#140), L5 (#132).

## 13.6 What 'trades in any circumstance' becomes

---

<a id="item-153"></a>

| **#153 · 13.6** · Flat by evidence is a trade |
|:--|
| Type: design rule (section 13.6) · Linked: OD11, H3 |

**What you gave (detail)**

- **Your text:** For every regime state the bot has one of three measured actions: a validated signal with a validated instrument; a validated premium-selling position; or flat, by evidence. Flat is a trade. A bot that is flat on days its ledger says it loses is the bot that makes money on the other days.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Same rule as H3 (#104) and your decision #11 (OD11, #11).** What the code does today: the daily review's rule 4 loosens a shadow strategy on a no-trade day only when a recorded near-miss would pass the step (reach ≥ 1, DR-LEARN); with none it takes no step. That is "flat by evidence" in code, without the name (#104).
> - **Your three measured actions, against today:** no validated signal (#129, #138); no premium-selling position the account can hold (#130, #140); so by your own rule the measured action today is "flat, by evidence" for every regime state. `long_term` trades on paper anyway, by your earlier decisions (27 Oct, 18 Nov, 24 Nov), with a lower bound below zero on its record (#150).
> - **The cost of not being flat, measured:** the same-day era lost $285.28 on 25 lots, and the spread alone was $637.50 on the 19 lots with a cost split (#104).
> - **Enhancement:** as #104: write "flat by evidence" into the review's words and its JSON. Under your rule, the kill of #150 (and #148) is the step that makes paper follow it.
> - **Touches / needs his word:** the words are the review's; moving `long_term` to shadow is your decision.
> - **Depends on / order:** H3 (#104), OD11 (#11), Kill 1 and Kill 3 (#148, #150).

## 15.1 Operational errors

---

<a id="item-154"></a>

| **#154 · INV-01** · Every held lot has a bid at most 30 s old |
|:--|
| Type: invariant (section 15.1) · Linked: R-F |

**What you gave (detail)**

- **Invariant:** Every held long_term lot has a bid <= 30 s old
- **Checked:** each cycle
- **Action when broken:** WARN; after 3 cycles, ERROR + the entry stage refuses (R-F)
- **Where (your 15.1 build line):** src/tbot/ops/invariants.py, run every cycle and once after the close; each invariant has a code, a severity and an action.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it can be read today:** `position_price_snapshot` (one row per held lot per cycle, with the age of the quote it was priced off; a held read's own age when the read priced it, HELD-WATCH-ACT).
> - **Measured (read-only, session minutes 09:31-15:59 ET):**
>
>   | Day | Lot-cycles | Bid ≤ 30 s | Older |
>   |:--|--:|--:|--:|
>   | 19 Nov | 335 | 309 (92.2%) | 26 |
>   | 20 Nov | 435 | 408 (93.8%) | 27 |
>   | 23 Nov | 505 | 483 (95.6%) | 22 |
>   | 24 Nov | 369 | **369 (100%)** | 0 |
>
>   - Runs of older cycles in a row, 19-24 Nov: 49 runs of 1 cycle, 5 of 2, 2 of 3 and 2 of 5. The longest was 5 cycles, on `TSLA261211C00415000` (23 Nov, to 10:37 ET).
>   - So your rule ("after 3 cycles, ERROR and refuse entries") would have fired 4 times in 4 sessions, and never on 24 Nov, the first full day of the held read that keeps trying.
> - **Already built:** the per-cycle record above; the held read that keeps trying (HELD-READ-EVERY-5S); the finding `HELD READ FAILED:` on the cycle record and the page.
> - **Enhancement:** `src/tbot/ops/invariants.py` as your 15.1 line says: one function per invariant (code, severity, action), called once a cycle after the tick, reading only what the cycle already holds. INV-01 reads the engine's per-lot quote ages of the exit stage (`quote_ages`). The entry refusal is R-F (#122).
> - **Tests (named after the mistake):** `test_three_stale_cycles_in_a_row_raised_no_error`; `test_the_invariant_check_raised_and_stopped_the_cycle`.
> - **Live check:** the daily count of INV-01 firings in the review (expected 0 on a day like 24 Nov).
> - **Touches / needs his word:** the check is record only; the refusal is a paper change (#122).
> - **Depends on / order:** R-F (#122), D1 (#47).

---

<a id="item-155"></a>

| **#155 · INV-02** · No long_term lot open after 16:00:30 ET |
|:--|
| Type: invariant (section 15.1) · Linked: B10 |

**What you gave (detail)**

- **Invariant:** No long_term lot open after 16:00:30 ET
- **Checked:** after close
- **Action when broken:** ERROR; next-day review item; B10 path must fire at 15:50
- **Where (your 15.1 build line):** src/tbot/ops/invariants.py, run every cycle and once after the close; each invariant has a code, a severity and an action.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Measured (#33):** no `long_term` lot has been open after the close since the same-day rule (19 Nov). The 5 same-day sales went out between 15:40:12 and 15:41:14 ET. On 24 Nov the last lot (107) sold at 15:41:09 ET (#116).
> - **Already built:** the same-day sale (must-fill), the event flatten for an earlier-day lot, the 15:29 entry buffer. The B10 fallback at 15:50 (R-C) is not built (#33, #119).
> - **The check, made precise:** "open after 16:00:30" means a lot in the ledger's book with an entry fill and no exit fill whose Eastern date is today, read after the close. On a half day (Fri 27 Nov, Thu 24 Dec) the time is 13:00:30, from the calendar.
> - **Enhancement:** INV-02 in `ops/invariants.py`, run once after the close: an ERROR naming the lot, and a line on the next day file. It also reads the venue's positions (the reconcile's list), so a lot the book lost is not missed.
> - **Tests (named after the mistake):** `test_a_lot_open_after_a_1300_close_was_checked_at_1600`; `test_a_lot_the_book_lost_but_the_venue_held_passed_the_check`.
> - **Live check:** Fri 27 Nov 13:00:30: no open `long_term` lot.
> - **Touches / needs his word:** record only.
> - **Depends on / order:** B10 (#33), R-C (#119).

---

<a id="item-156"></a>

| **#156 · INV-03** · Every stop sale filled within 2 cycles |
|:--|
| Type: invariant (section 15.1) · Linked: B7 |

**What you gave (detail)**

- **Invariant:** Every stop sale filled within 2 cycles of its verdict
- **Checked:** after close
- **Action when broken:** ERROR with the lot and the ticks; feeds B7's calibration
- **Where (your 15.1 build line):** src/tbot/ops/invariants.py, run every cycle and once after the close; each invariant has a code, a severity and an action.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Measured (#30):** all 14 `long_term_stop` sales (4-24 Nov) filled in the cycle of their verdict; 12 of 14 at or above the decision bid, two 1 or 2 ticks under. The check would have passed 14 of 14.
> - **What it needs to read:** the verdict instant (the exit order's `submitted_at`, the cycle clock), the fill (`fill.filled_at`) and, for the ticks, the decision's printed bid (`meta.printed_bid` of the exit order). All are in the ledger now.
> - **Enhancement:** INV-03 in `ops/invariants.py`, run once after the close: an ERROR naming the lot and the ticks when a stop fill came more than two cycles after its verdict, and a daily line "stops: N of N filled within 2 cycles". It is also the trigger #30 named for revisiting must-fill.
> - **Tests (named after the mistake):** `test_a_stop_filled_three_cycles_late_raised_no_error`; `test_the_stop_check_counted_a_manual_sell_as_a_stop`.
> - **Live check:** the review line (expected N of N).
> - **Touches / needs his word:** record only.
> - **Depends on / order:** B7 (#30), R-B (#118).

---

<a id="item-157"></a>

| **#157 · INV-04** · Every entry order has its why, entry record, stamp and open source |
|:--|
| Type: invariant (section 15.1) |

**What you gave (detail)**

- **Invariant:** Every entry order has a why, an entry_record, a quote stamp and an open_source
- **Checked:** each cycle
- **Action when broken:** ERROR; the order is still sent, the gap is logged
- **Where (your 15.1 build line):** src/tbot/ops/invariants.py, run every cycle and once after the close; each invariant has a code, a severity and an action.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Measured (`order_events`, read-only, the 7 `long_term` entry orders of 24 Nov):** all 7 carry `meta.long_term.why`, an `entry_record` with no fault, `quote_stamp`, and the open (`entry_record.tape.open_px`). So the invariant holds on its first day.
> - **One field is not there as named:** "open_source". The entry record keeps the open price, not which source gave it. The vendor open has equalled the 09:30 bar open on every logged session since 14 Oct (#14), so the source matters only on a day they differ. Add `open_basis` to the record's `tape` group (the bar open, or the vendor open).
> - **Older orders:** the entry record exists only from the wave-5 go-live (24 Nov 07:04 ET), so the check must start from that instant, not read older orders as failures.
> - **Enhancement:** INV-04 in `ops/invariants.py`, each cycle that sent an entry order: an ERROR naming the missing field; the order is still sent (your rule).
> - **Tests (named after the mistake):** `test_an_entry_order_with_a_faulted_entry_record_passed_the_check`; `test_an_order_from_before_the_entry_record_was_counted_as_a_failure`.
> - **Live check:** 0 INV-04 errors a day.
> - **Touches / needs his word:** record only; `open_basis` is one more field in a record-only dict.
> - **Depends on / order:** the entry record (F5, live).

---

<a id="item-158"></a>

| **#158 · INV-05** · Host clock offset under 1 s |
|:--|
| Type: invariant (section 15.1) · Linked: R-H |

**What you gave (detail)**

- **Invariant:** Host clock offset < 1 s
- **Checked:** boot + hourly
- **Action when broken:** ERROR; entries refused (R-H)
- **Where (your 15.1 build line):** src/tbot/ops/invariants.py, run every cycle and once after the close; each invariant has a code, a severity and an action.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Same item as R-H (#124) and D11 (#57).** `sntp` read +0.025 s on 24 Nov. The per-fill host lead read +5.4 to +7.1 s on 23 Nov (7.9 s fast) and -2.32 to -0.27 s on 24 Nov.
> - **Two changes from your row, said plainly:**
>   1. "Checked: boot + hourly": at boot by `sntp` (one request to the time server, no identity), and in the session by the per-fill lead, which needs no request (#124). An hourly `sntp` is optional, outside the session.
>   2. "Entries refused": #124 shows that a bad clock already makes the trading checks refuse in the safe direction (fast: quotes read older; slow: vendor stamps land in the future and are refused). An ERROR and a page alert are enough; a refusal is your choice.
> - **Enhancement:** INV-05 in `ops/invariants.py`, with the two signals above.
> - **Tests, live check, rollback:** as #124.
> - **Touches / needs his word:** as #124.
> - **Depends on / order:** R-H (#124).

---

<a id="item-159"></a>

| **#159 · INV-06** · A boot line exists by 06:05 ET |
|:--|
| Type: invariant (section 15.1) |

**What you gave (detail)**

- **Invariant:** A boot line exists by 06:05 ET on a trading day
- **Checked:** 06:05
- **Action when broken:** alert (push/email, VERIFY the alert path the host has)
- **Where (your 15.1 build line):** src/tbot/ops/invariants.py, run every cycle and once after the close; each invariant has a code, a severity and an action.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Measured (#62, `capability_event` "process start"):** the bot started at 06:00 on 18, 19, 20, 22 and 23 Nov and at 06:03:58 on 24 Nov. On Sat 21 Nov it started at 06:44:16 because the host was asleep on battery at 06:00.
> - **The alert path the host has, checked:** the bot has a notifier, `src/tbot/ops/notify.py` (one webhook POST, throttled per message, never on the cycle's critical path). It is OFF unless `TBOT_NOTIFY_WEBHOOK_URL` is set. The bot's log never mentions it, so whether it is on is not known from the log. I did not read `.env`.
> - **The design problem, said plainly:** an alert that the bot did not boot cannot come from the bot. It needs a separate watcher: a small script run by its own LaunchAgent at 06:05 ET on trading days. It looks for today's `process start` row (read-only) and, if there is none, posts to the same webhook (or shows a macOS notification).
> - **Two things only you can do:**
>   1. Set a webhook URL if you want messages off the machine (no URL, no message).
>   2. Install the LaunchAgent (launchd edits are your action).
>   - Also keep the Mac on power overnight, or set a scheduled wake before 06:00 (System Settings, or `pmset repeat wakeorpoweron`): a system setting, your action (#111).
> - **Enhancement:** `scripts/boot_check.py` (read-only; it exits 1 and notifies when no boot row exists by 06:05 ET on a trading day, from the exchange calendar), its LaunchAgent template in `docs/ops/`, and a test.
> - **Tests (named after the mistake):** `test_the_boot_check_alerted_on_a_closed_day`; `test_the_boot_check_read_the_utc_date`; `test_the_boot_check_wrote_to_the_ledger`.
> - **Live check:** the next trading day at 06:05: no alert when the bot started; one alert when it did not.
> - **Touches / needs his word:** your webhook and your LaunchAgent install.
> - **Depends on / order:** D16 (#62), V4 (#111).

---

<a id="item-160"></a>

| **#160 · INV-07** · Chain read under the wall; no 429; breaker time under 300 s |
|:--|
| Type: invariant (section 15.1) · Linked: D2, D3, D10 |

**What you gave (detail)**

- **Invariant:** Chain read time < wall; 429 count = 0; breaker-open seconds per endpoint < 300 per day
- **Checked:** after close
- **Action when broken:** WARN; D2/D3/D10 calibration
- **Where (your 15.1 build line):** src/tbot/ops/invariants.py, run every cycle and once after the close; each invariant has a code, a severity and an action.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Measured (the bot's log, read-only, 24 Nov 2026; the timing line `webull_chain: snapshot timing: read Xs` of F-N4 step 1):**
>   - **In session (09:30-16:00 ET):** 388 reads, median 1.65 s, 90th percentile 3.53 s, longest 10.45 s; 1 read over 10 s.
>   - **Whole day:** 595 reads; the 7 reads over 15 s were all between 03:54 and 04:20 ET, before the open (longest 49.61 s).
>   - **429 answers:** 0 (none since 13 Oct; the `HTTP 429` lines of 22-24 Nov are boot text, #101).
>   - **Breaker openings:** 7, for 240 s in all. Only one was in session (13:08:38, the 10-second network stall of #58); the rest were at night.
>   - So all three parts of INV-07 held in session on 24 Nov.
> - **"Chain read time < wall": there is no wall.** N4 (a hard wall at the budget plus 6 s) was built and cut on 20 Nov, and carried as F-N4. Only its step 1, the timing record, is live. "Nothing bounds a read" still holds (CLAUDE.md section 2). So INV-07 can only measure against a stated number, for example the 10 s budget plus 6 s, and report reads over it.
> - **"Breaker-open seconds per endpoint":** the shared breaker covers the option snapshot, the contract list and the stock print together (#101). Per endpoint needs G8's split first; until then report the shared total and say so.
> - **Enhancement:** INV-07 in `ops/invariants.py`, after the close, from the day's timing lines and breaker lines: reads over 16 s in session, 429 count, breaker seconds (shared, and per endpoint once G8 exists), on one review line.
> - **Tests (named after the mistake):** `test_a_429_answer_was_counted_from_a_boot_line`; `test_a_night_read_was_counted_as_a_session_read`.
> - **Live check:** the review line (24 Nov: in session 0 reads over 16 s, 0 429, 1 opening).
> - **Touches / needs his word:** record only.
> - **Depends on / order:** D2 (#48), D3 (#49), D10 (#56), G8 (#101).

---

<a id="item-161"></a>

| **#161 · INV-08** · Every what-if row has pnl_ladder, fees, grader_version |
|:--|
| Type: invariant (section 15.1) |

**What you gave (detail)**

- **Invariant:** Every what-if row has pnl_ladder, fees, grader_version
- **Checked:** nightly
- **Action when broken:** ERROR; the nightly loop refuses to score until fixed
- **Where (your 15.1 build line):** src/tbot/ops/invariants.py, run every cycle and once after the close; each invariant has a code, a severity and an action.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **The three fields do not exist:** `shadow_prediction` holds `pnl_dollars`, `pnl_pct`, `exit_at`, `exit_price` and `exit_source`; no ladder P&L, no fee, no grader version. Every what-if is graded by `resolve_due` (`learning/shadow.py:1651`) at a flat hold, at the bid (E2, #65).
> - **Who grades, said plainly:** the bot, each cycle (`resolve_due`), not the nightly loop. The nightly loop replays rules on recorded books and never scores `shadow_prediction` rows. So "the nightly loop refuses to score" should read: the readers that judge (the review's money sample, the profit lock, the splits, the tuner) refuse a row without a `grader_version`, and say how many they left out.
> - **What it costs:** three new columns on `shadow_prediction` (schema v25, held from the shared Postgres until you say yes, as v24 was), and the E2 grader that fills them. Rows graded before have no version: they are the old grade, and every reader must treat the restart that loads E2 as a break (the LEARN-5 precedent: `graded_before_hold_ended`).
> - **Enhancement:** with E2: `pnl_ladder` (the strategy's own exit through the replay), `fees` (the round-trip fee per lot), `grader_version` (a constant bumped with any grading change). INV-08 then counts, each night, the rows of the day without a version.
> - **Tests (named after the mistake):** `test_a_what_if_row_without_a_grader_version_was_counted_in_the_money_sample`; `test_two_grader_versions_were_pooled`.
> - **Live check:** the review line "what-if rows without a grader version: 0".
> - **Touches / needs his word:** the schema change and its shared-database release are your word (RULES-10).
> - **Depends on / order:** E2 (#65), E3 (#66), C9 (#45).

---

<a id="item-162"></a>

| **#162 · INV-09** · Settings loaded from Postgres, not the cache |
|:--|
| Type: invariant (section 15.1) |

**What you gave (detail)**

- **Invariant:** Settings loaded from Postgres (not the cache)
- **Checked:** boot
- **Action when broken:** WARN; review item
- **Where (your 15.1 build line):** src/tbot/ops/invariants.py, run every cycle and once after the close; each invariant has a code, a severity and an action.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Measured (#61, the bot's log):** 19, 20, 23 and 24 Nov: about 230 to 320 settings loads a day, all "from postgres". "From local cache" appears 4 times in the whole log (17, 23 and 30 Oct at boot, and one undated line). INV-09 held every day of the record since 30 Oct.
> - **What is missing (#61):** the cache line is INFO, the same level as a normal load, so a boot on the cache looks like any other boot.
> - **Enhancement:** INV-09 at boot: a WARNING when the overlay came from the cache, naming the cache's age, and a review item. It is #61's enhancement under its INV code.
> - **Tests:** as #61 (`test_a_boot_on_the_settings_cache_looked_like_a_normal_boot`).
> - **Touches / needs his word:** record only (a log level), bot-loaded: on your list.
> - **Depends on / order:** D15 (#61).

---

<a id="item-163"></a>

| **#163 · INV-10** · No two trading changes in one restart |
|:--|
| Type: invariant (section 15.1) |

**What you gave (detail)**

- **Invariant:** No two trading changes landed in one restart
- **Checked:** pre-restart
- **Action when broken:** the restart script refuses
- **Where (your 15.1 build line):** src/tbot/ops/invariants.py, run every cycle and once after the close; each invariant has a code, a severity and an action.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Same as R-J (#126) and H1 (#102).** The check is the restart script of #102: it reads the change ledger's `paper` rows and refuses when two of class buys, sells or price would go live at one start.
> - **The hard part, said plainly:** the 06:00 restart is `launchctl kickstart` (launchd), and it boots whatever is on disk with no script in between (#62). So "the restart script refuses" can bind only the restarts we run by hand (the blue-green go-live). For the 06:00 one, the check must run at the MERGE of bot-loaded code and at any `config_sync --set` of a paper key: a change that would make two land at the next start is refused there.
> - **Measured (#126):** 7 paper changes went live in 6 days (19-24 Nov). Two of them, the 15% stop and the profit floor, went live in one morning (#68).
> - **Tests:** `test_two_paper_changes_went_live_at_one_restart` (#102); `test_a_settings_set_bypassed_the_one_change_check`.
> - **Touches / needs his word:** process; your decision #4.
> - **Depends on / order:** H1 (#102), R-J (#126), E5 (#68).

---

<a id="item-164"></a>

| **#164 · INV-11** · Every P&L figure on the page carries n and SE |
|:--|
| Type: invariant (section 15.1) |

**What you gave (detail)**

- **Invariant:** Every P&L figure on the page carries n and SE
- **Checked:** page build
- **Action when broken:** the panel shows "n/a" rather than a bare number
- **Where (your 15.1 build line):** src/tbot/ops/invariants.py, run every cycle and once after the close; each invariant has a code, a severity and an action.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Where it stands (#70, #134):** the page shows an SE in one place, the exit-arms report (`_clustered_se`, `web/api.py:7378`). The strategy totals, the all-trades view and the Shadow tab show nets with no SE; the review shows n and a noise word.
> - **What a page-build check can do:** the repo has page guards that read the served script against the routes (`test_every_endpoint_the_api_serves_has_a_reader_in_the_page`). A guard of the same kind can list every money key a route serves and require its `n` and `se` beside it in the same payload, or the panel draws "n/a".
> - **Enhancement:**
>   1. A helper in `web/api.py` that returns `{net, n, se, unit}` for any list of lots or windows: session-clustered, as `_clustered_se` is.
>   2. Every money total goes through it.
>   3. The guard above, and the page draws "n/a" when the payload has no `se`.
> - **Tests (named after the mistake):** `test_a_money_total_was_served_without_n_and_se`; `test_the_page_drew_a_bare_net_where_the_payload_had_no_se`.
> - **Live check:** the strategy totals show "+$782.83 (n 39, SE ≈ $1,112)" for `long_term` (the SE of the sum, #70).
> - **Touches / needs his word:** display only (bot-loaded page): on your list.
> - **Depends on / order:** E7 (#70), E8 (#71), L7 (#134).

---

<a id="item-165"></a>

| **#165 · INV-12** · The registered control is unchanged |
|:--|
| Type: invariant (section 15.1) |

**What you gave (detail)**

- **Invariant:** The registered control is unchanged (hash of its rule file)
- **Checked:** nightly
- **Action when broken:** ERROR; the arm comparison is void until re-pinned
- **Where (your 15.1 build line):** src/tbot/ops/invariants.py, run every cycle and once after the close; each invariant has a code, a severity and an action.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Built, by construction:** a registered rule file is write-once (`~/.trading-bot/rules/registered/<rule_id>.v<N>.<hash>.json`), and its hash covers the entry, instrument, exit and risk blocks and the frozen configuration. A registered control cannot change; a changed seed becomes a new version with a new hash.
>   - The drive arms' reader (`research/od_arms.py`, `scripts/od_arms_report.py`) already refuses a rule whose version or hash differs from the pinned one (`PREREGISTERED`) and checks the freeze (fix round 1 of DRIVE-ARMS).
>   - The long-term arms have `scripts/registration_pin_step.py check`.
> - **What INV-12 must really watch, said plainly:**
>   1. **Nothing is registered yet** (no `rule_loop.sqlite3`, #102), so there is nothing to hold unchanged.
>   2. **The seed files in the repo** (`rules/seed/`) are what gets registered. A seed edited between the pin step and your `register` gets registered under a new hash, and the reader then refuses it (the drive arms) or the pin step names it. W3-LEARN's guard already fails when a shadow tuning step makes a control seed stale.
>   3. **The live strategy can drift from its control:** the control is frozen at registration, and the paper strategy keeps changing (the profit floor went live on 24 Nov; the seed `long_term@base` already says the 15% stop since REG-PREP, so today it differs from the live strategy in the floor only, which the rule vocabulary cannot express). That is not a broken invariant, but every arm report must say which live version the control equals.
> - **Enhancement:** INV-12 nightly: for each registered control, recompute the hash of its file and compare it with the registry log, and print beside it "the live strategy differs from this control in: <keys>" (from the frozen configuration against the live one).
> - **Tests (named after the mistake):** `test_a_control_file_changed_on_disk_after_registration`; `test_the_arm_report_hid_that_the_live_strategy_had_moved_from_its_control`.
> - **Live check:** after the registration, the nightly line "controls unchanged: N of N; live drift: long_term (profit floor)".
> - **Touches / needs his word:** record only; the registration is your command.
> - **Depends on / order:** the loop running and the registration (#133).

---

<a id="item-166"></a>

| **#166 · 15.1** · ops_incident table and the same-mistake rule |
|:--|
| Type: build (section 15.1) · Linked: INV-01 to INV-12 |

**What you gave (detail)**

- **Your text:** Every broken invariant writes one row to ops_incident(date, code, detail, resolved_at, resolved_by_commit). The same-mistake rule: the daily review lists every code that fired on two consecutive days with no resolved_by_commit; that list is the first item of the next build, before any feature. This is what "it shouldn't make the same mistake every day" means in code: a mistake is a row, and a repeated row blocks new work.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **What exists that is close:** the refusal rows (`rejection`), the capability events (`capability_event`), the cycle's findings (`result.errors`), the AAR lessons (`docs/LESSONS.md`, the aar-loop skill), the daily review's change ledger (#102). None of them is "one row per broken invariant with the commit that fixed it".
> - **Repeated mistakes on the record today, the kind your rule would catch (log, read-only):**
>   - The 0.15 stop row's WARNING, which prints a deleting remedy: 267 times on 24 Nov, every day since the row was set (#95).
>   - The `CALENDAR_STALE` alarm from 4 Dec, every cycle until the BLS rows exist (#96).
>   - A capability level of L3 every day since 5 Oct (#52, #99).
>   - Each would have been a row on two days in a row with no resolving commit, and so the first item of the next build.
> - **Where to store it, said plainly:** a new table in the live ledger is a schema change (v25) and is held from the shared Postgres until you say yes (RULES-10). The repo's newer process records are append-only JSONL files in the data folder (the change ledger). An `ops_incident.jsonl` beside it needs no schema change. Either works; the JSONL is the smaller step.
> - **The same-mistake rule in code:** the daily review reads the incident file and prints, first, every code that fired on the last two trading days with no `resolved_by_commit`. The build plan of the next night starts from that list (your rule). The review cannot block a build; the plan does.
> - **Enhancement:** `ops/invariants.py` (INV-01 to INV-12, #154-#165) writes one row per code per day (not per cycle: the 267 warnings are one row). It records `resolved_by_commit` when a commit names the code ("fixes INV-05"). The review prints the list.
> - **Tests (named after the mistake):** `test_an_incident_firing_every_cycle_wrote_one_row_per_cycle`; `test_a_code_fired_two_days_in_a_row_and_the_review_did_not_list_it`.
> - **Touches / needs his word:** record and process; the schema route needs your yes, the JSONL route does not.
> - **Depends on / order:** INV-01 to INV-12 (#154-#165), H1 (#102).

## 15.2 Strategic errors

---

<a id="item-167"></a>

| **#167 · 15.2** · Nightly correction loop (strategic errors) |
|:--|
| Type: build (section 15.2) · Linked: E1, E2, section 9, 13.4 |

**What you gave (detail)**

- **Your text:** Examples: Monday's four calls, Tuesday's whipsaw. These are not detectable the same day: a losing day is not evidence that a rule is wrong, and a winning day is not evidence it is right (Friday). The only loop that corrects strategic errors is the paired forward test of section 9 plus the backtester of 13.4. The bot "learns" a strategic correction when, and only when, the edge ledger flips enabled on a cell. What the bot must never do is what it did on 18 Nov and 24 Nov: change a rule because yesterday lost.
- **Your text:** Build: the correction loop (nightly, after E1 is installed):
- **Step:** 1.  Grade today's rows with the real ladder (E2).
- **Step:** 2.  Update the edge ledger per (signal, regime, instrument) with n, mean, SE.
- **Step:** 3.  For each registered arm: compute the paired difference against the control; if n >= 30 and the lower bound > 0, write a promotion_candidate row and stop (the operator promotes); if n >= 30 and the upper bound < 0, write killed and disable the arm.
- **Step:** 4.  For the live control: if its own lower bound < 0 at n >= 60, write demotion_candidate (operator moves it to shadow).
- **Step:** 5.  Print the review: P&L with n and SE; invariants fired; arms' status; the repeated-mistake list; the next decision needed from the operator, in one line.
- **Your text:** No step of this loop changes a paper setting. The operator does, by writing the one-line approval the CHANGE-LEDGER requires. That is deliberate: an automatic loop that changes trading rules on 30 observations is an automatic way to overfit.

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Each step against what exists:**
>
>   | Step | Built? | Box |
>   |:--|:--|:--|
>   | 1. Grade today's rows with the real ladder (E2) | no; the what-ifs are graded at a flat one-hour hold | #65 |
>   | 2. Update the edge ledger | no table yet | #145 |
>   | 3. Paired difference per arm, promote or kill at n ≥ 30 | the loop has the stages (S5 retires a rule, S6 writes a `promotion` row that only your `approve` command approves); the arms' reader computes the paired difference; the arms pre-registrations judge at the 30th and 60th paired session at 0.025 a look | #133, #149 |
>   | 4. Demotion candidate for the live control at n ≥ 60 | no; plan T5.4/T5.6 | #150 |
>
>   - **Step 3's kill rule, said plainly:** "n ≥ 30 and the upper bound < 0" is the right test for "worse" (not the "lower bound < 0" of Kill 2, #149). The arms pre-registrations already fix their own rule and looks; this loop must use theirs, not a second rule.
> - **"What the bot must never do is ... change a rule because yesterday lost" — two of your own rules disagree with it:**
>   - The daily review steps a shadow rule from the day's evidence. Your words of 21 Nov 2026, 19:44:20 ET: "We'll be changing every day. We'll be enhancing the parameters every day." (SHADOW-DAILY-TUNING, W3-REVIEW, DR-LEARN.)
>   - Shadow auto-promotion writes a shadow setting after 5 trades (your 9 Nov choice).
>   - Your 15.2 rule, read strictly, ends both. One way to keep both rules: the daily steps stay for SHADOW research and are never evidence for paper (they already are not), and paper changes only through step 3 and 4 of this loop (R-J, #126). That is a reading for you to confirm.
> - **The two days you name, from CLAUDE.md:**
>   - 18 Nov: overnight holding was turned off after overnight losses (LONG-TERM-SAME-DAY), on your 10:32 ET words.
>   - 24 Nov: the stop went from 20% to 15% after the 23 Nov stops (LONG-TERM-STOP-15), on your 03:04:26 ET words.
>   - Both were your decisions, with the evidence shown and the advice given (the bot advised against 10%).
> - **Enhancement:** this loop is the nightly LaunchAgent (E1, your action) plus E2, the edge ledger, and a `demotion_candidate` row. Each writes a row and stops; promotion and demotion stay your command (as the Apply gate does).
> - **Tests (named after the mistake):** `test_the_loop_promoted_an_arm_without_the_operators_approve`; `test_the_loop_killed_an_arm_on_a_lower_bound_below_zero`; `test_a_daily_shadow_step_was_read_as_evidence_for_paper`.
> - **Touches / needs his word:** E1 is your action; the reading of "never change because yesterday lost" against your 21 Nov words is your decision.
> - **Depends on / order:** E1 (#64), E2 (#65), the edge ledger (#145), the arms' pre-registrations.

## 15.3 What the bot does during an error it cannot fix

---

<a id="item-168"></a>

| **#168 · 15.3** · Held lot cannot be priced |
|:--|
| Type: error behaviour (section 15.3) · Linked: D1, D2, B8, B10 |

**What you gave (detail)**

- **Situation:** Held lot cannot be priced
- **Behaviour:** hold; try every 5 s; no new entries; sell on the first fresh bid if the stop or target is crossed; must-fill at 15:50 regardless
- **Spec:** D1, D2, B8, B10

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Each behaviour against the code at `20529576`:**
>
>   | Behaviour | State |
>   |:--|:--|
>   | Hold | built: `long_term_exits.decide` sells only off a fresh printed bid (30 s); with none it holds and says so |
>   | Try every 5 s | built since 23 Nov: the held read keeps trying (HELD-READ-EVERY-5S): the idle-gap watch every `held_watch_seconds` (5 s) while the loop is free, and the in-cycle read with one retry; it waits only for a 429 (60 s, longer if repeated) or a 401/403 (60 s) |
>   | No new entries | partly: a refused book already stops every proposer (#169); a skipped entry read still buys off the chain row (plan line 58; R-F, #122) |
>   | Sell on the first fresh bid past the stop or the target | built for the cycle's decision (once a minute); the 5 s watch only publishes, by your 22 Nov 13:58:20 ET answer (#31) |
>   | Must-fill at 15:50 regardless | not built (R-C, #119; B10, #33) |
>
> - **Measured:** on 24 Nov every held-lot cycle had a bid at most 30 s old (369 of 369, #154). The case this row guards was 17 Nov (the 350 put with no fresh bid from 09:30 to 10:38 ET; HELD-WATCH-ACT).
> - **What is left:** two pieces, R-F's read rule (#122) and R-C's 15:50 fallback (#119). The watch selling between cycles is a separate decision of yours (#31, #118).
> - **Touches / needs his word:** both are paper changes (refusal; must-fill sale).
> - **Depends on / order:** D1 (#47), D2 (#48), B8 (#31), B10 (#33), R-C (#119), R-F (#122).

---

<a id="item-169"></a>

| **#169 · 15.3** · Chain book refused |
|:--|
| Type: error behaviour (section 15.3) · Linked: D1, R-F |

**What you gave (detail)**

- **Situation:** Chain book refused
- **Behaviour:** exits from the held-only book; no entries
- **Spec:** D1, R-F

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Both behaviours are built (code at `20529576`):**
>   - **"Exits from the held-only book":** the exit stage runs whenever the capability level may close (`engine.py:2515-2532`, `if acting.may_close: ... self._run_exits(now, marks, snapshot, ...)`), also with no snapshot. A `long_term` lot with no chain quote fresher than 30 s is priced by the held read (HELD-WATCH-ACT, `held_read_mode` act).
>   - **"No entries":** with no snapshot the tick stops before any proposer (`engine.py:2665`, `if not level.may_open or snapshot is None`), and writes why.
> - **Measured:** on 17 Nov, 45 session minutes in a row were refused for low hot coverage, and no candidate was made (the learning-loop plan's board, W10). On 24 Nov 387 session books were recorded, all `partial` by design (#127).
> - **What could still go wrong:** a book that is USABLE but stale (up to 300 s, the router's ceiling) still lets a proposer run. R9 and the entry read then judge the quote's age. That is R-F's remaining case (#122), not this one.
> - **Enhancement:** none for this situation. A test pins the engine's order: `test_a_refused_book_reached_a_proposer` (#122) and `test_the_exit_stage_was_skipped_on_a_cycle_with_no_book`.
> - **Touches / needs his word:** none (tests only).
> - **Depends on / order:** D1 (#47), R-F (#122).

---

<a id="item-170"></a>

| **#170 · 15.3** · Clock bad |
|:--|
| Type: error behaviour (section 15.3) · Linked: D11 |

**What you gave (detail)**

- **Situation:** Clock bad
- **Behaviour:** no entries; exits unaffected
- **Spec:** D11

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Same as R-H (#124), INV-05 (#158) and D11 (#57).**
> - **"No entries; exits unaffected", against what a bad clock already does (#124):** a fast host clock makes every quote read older, so R9, the 30 s fresh-bid rule and the entry read refuse more. A slow host clock puts vendor stamps in the future, and the held read and the entry read refuse a stamp more than 2 s ahead. Entries are already cut in both directions, and a stop or target may wait longer, because the fresh-bid rule also guards exits. So "exits unaffected" is not quite true today: a fast clock can delay a stop by making a fresh bid look stale (on 23 Nov the clock was 7.9 s fast; the fresh-bid bound is 30 s, so it did not bind then).
> - **Enhancement:** as #124: an alarm at boot (`sntp`) and per fill (send minus vendor fill above +1 s). Refuse entries on top only if you want it. If the offset ever nears the 30 s bound, the exits need a clock-corrected age; until then they need nothing.
> - **Tests:** `test_a_fast_clock_of_25_s_made_a_fresh_bid_too_old_to_stop_on` (a limit test of the exits).
> - **Touches / needs his word:** as #124.
> - **Depends on / order:** R-H (#124).

---

<a id="item-171"></a>

| **#171 · 15.3** · Calendar empty ahead |
|:--|
| Type: error behaviour (section 15.3) · Linked: G1 |

**What you gave (detail)**

- **Situation:** Calendar empty ahead
- **Behaviour:** WARN daily; trade (G1 window_only)
- **Spec:** G1

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Same as G1 (#94), R-I (#125), D17 (#63) and G3 (#96).**
> - **"WARN daily; trade (G1 window_only)" splits into two cases:**
>   - **The Tesla calendar empty ahead** (from Wed 27 Jan 2027 16:05 ET, while the Q4 row is unconfirmed): R17 refuses every position. "Trade" here loosens the blind-calendar refusal. #94 advises against it ("Missing data must never become invented data") and names the fix: a person confirms Q4 from Tesla's release of 2-4 Jan.
>   - **The macro calendars (CPI, jobs) empty ahead** (from Fri 4 Dec 2026): it is an alarm only; their windows are before the open, so no session minute is refused (#96). "WARN daily" fits here, and #96 builds it (one line a day, not one a cycle).
> - **So, said plainly:** "WARN daily" is right for the macro case now. "Trade" for the Tesla case needs your decision against the section 2 rule, and the Q4 confirmation makes it moot.
> - **Touches / needs his word:** the macro alarm change is bot-loaded (on your list); the Tesla case is your decision.
> - **Depends on / order:** #63, #94, #96.

---

<a id="item-172"></a>

| **#172 · 15.3** · Nightly loop did not run |
|:--|
| Type: error behaviour (section 15.3) · Linked: E1 |

**What you gave (detail)**

- **Situation:** Nightly loop did not run
- **Behaviour:** ERROR at boot; trading continues on yesterday's settings; the review says so
- **Spec:** E1

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Today it has never run.** The dashboard route says so already (`GET /api/shadow_learning/rule_loop`, 24 Nov 2026): `"status":"missing"`, "no loop report has been written yet: the nightly loop has not produced rule_loop/latest.json on this machine". There is no `rule_loop.sqlite3` in the data folder (#102).
> - **"Trading continues on yesterday's settings": it continues on today's settings either way.** The loop writes no setting (it writes only its database, its reports and the registry's `retired` lines; LEARNING-LOOP). A missed night changes nothing in trading. It only delays the paired count.
> - **What exists:**
>   - The page's rule-loop panel reports "missing" or "stale" with the due session (T3.5, built 17 Nov).
>   - The automatic pause and switch that would act on a loop verdict (T5.6) are not built, so a missed run cannot make one act late.
> - **Enhancement:**
>   1. A boot line, WARNING (not ERROR, because trading is unaffected): "rule loop: last complete session <date>, N sessions behind" (from the report file the route already reads).
>   2. A line in the daily review.
>   3. Once the LaunchAgent is installed, INV-06's watcher (#159) can also check the loop's run.
> - **Tests (named after the mistake):** `test_the_boot_said_nothing_when_the_loop_had_never_run`; `test_a_missed_loop_night_changed_a_setting`.
> - **Live check:** the next boot line says "never run" until you install the LaunchAgent.
> - **Touches / needs his word:** a boot line (bot-loaded): on your list. Running the loop is your action (E1).
> - **Depends on / order:** E1 (#64), L6 (#133).

---

<a id="item-173"></a>

| **#173 · 15.3** · 3 stops already today |
|:--|
| Type: error behaviour (section 15.3) · Linked: C4 |

**What you gave (detail)**

- **Situation:** 3 stops already today
- **Behaviour:** no entries; exits unaffected
- **Spec:** C4

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Same as R-E (#121), C4 (#40) and OD3 (#3).** Record: 3 stops on 23 Nov, 4 on 24 Nov. A 3-stop rule would have stopped 24 Nov after the third stop (lot 105, sold 12:40:36 ET), so lot 106 (-$145.13, bought 12:45) and lot 107 (-$40.13, bought 15:21) would not have been bought. In hindsight that is +$185.26 on 24 Nov and -$9.86 on 23 Nov (#40).
> - **"No entries; exits unaffected":** a refusal of new `long_term` entries for the rest of the Eastern day, read from the ledger (`meta.reason = 'long_term_stop'` of today's exit orders), with the open lots kept on their exits. It reverses your words of 18 Nov ("paper trading is just for trading, right? It shouldn't stop"), so it needs your new word (#121).
> - **Mark the halted day in the review**, so a reader sees the cut (#121).
> - **Touches / needs his word:** paper buys: your word.
> - **Depends on / order:** #3, #40, #121.

---

<a id="item-174"></a>

| **#174 · 15.3** · Rate limit hit |
|:--|
| Type: error behaviour (section 15.3) · Linked: D2, D10 |

**What you gave (detail)**

- **Situation:** Rate limit hit
- **Behaviour:** per-endpoint back-off; other endpoints unaffected
- **Spec:** D2, D10

> **How we can enhance it — mapped to the app** (code and ledger read at `20529576`, 24 Nov 2026)
>
> - **Same as G8 (#101), D2 (#48) and D10 (#56).**
> - **What already happens on a 429 (code at `20529576`):**
>   - **The held read (paper, `held_read_keep_trying` on):** it waits 60 s, then 120, 300 and 900 s when 429s repeat with no answer between (HELD-READ-EVERY-5S).
>   - **The chain scan, the contract list, the stock print and the entry read:** they share one breaker, and a 429 from any of them opens 900 s for all of them.
>   - **Own breakers:** the SPY/QQQ lane, the TSLA bars and the watcher's lane, so a 429 there stops only that lane.
>   - **The request windows are already per endpoint:** 240, 240 and 30 a minute (#101).
>   - So "other endpoints unaffected" is true for the bars lanes and false for the option and stock endpoints, which share the breaker.
> - **Measured:** no real 429 since 13 Oct 2026 (#101, #160). The 401 spells of 20 and 23 Nov came with no 429 before them.
> - **Enhancement (#101):** a 429 holds only its endpoint (the held read's ladder); a second 429 from another endpoint within 15 minutes opens the shared stop (the vendor's IP-block warning); a 401/403 stays shared.
> - **Touches / needs his word:** `webull_quotes.py` is bot-loaded and on every price's path: on your list, with a brief, a review and a verifier.
> - **Depends on / order:** #101, #48, #56.

---

<a id="reference"></a>

## Reference: your text that is evidence or context (copied in full)

### How to use this document (for Claude Code)

How to use this document (for Claude Code)

1.  Read sections 0, 9, 12 and 13 first. Sections A-H are the register; 11 is the per-trade evidence; 10 is what is unverified.

2.  Work in the order of section 9 and the phases of 13.3. Do not start a phase until the previous gate passes.

3.  Anything tagged FIX may be built and shipped at the next Sunday restart after the full suite passes. Anything tagged ARM is registered against the control and never touches paper until 30 paired sessions pass the rule in section 9. Anything tagged DECIDE waits for the operator's written one-line approval naming the setting and value. RETIRE means remove.

4.  Before building, close the V items in section 10 by reading the code and ledger; if a C claim turns out wrong, correct the row and say so in the commit.

5.  Every number shown on a page or in a review carries n and a standard error. No post-hoc splits.

6.  Never two live changes in one restart. Never a paper change without a written decision rule dated before the data.

7.  The backtester (13.4) is the only thing that may set enabled in the edge ledger. Not a review, not a chat, not a bandit, not an RL policy.

8.  If the Phase 1 gate says no cell has a positive lower bound, the correct build is the shares/index track, not a new filter on long_term.

### 0. Read this first (legends)

Source. docs/research/strategies-full-report-2026-11-24.md (the 24 Nov full report) and its two appendices. Nothing below was verified against the code or the ledger by me; every claim is traceable to a section of that report or to arithmetic on its numbers. Items that need the code or ledger are marked V.

Confidence legend. C = certain from the report's own measurements. H = high confidence (arithmetic/logic on report data). V = needs code or ledger to verify. $ = direct P&L effect.

Resolution legend. FIX = mechanical, no evidence needed, do it. ARM = hypothesis; register against the control, 30 paired sessions before it touches paper. DECIDE = operator's call. RETIRE = stop doing it.

### 0. What is certain and what is not

| Claim | Confidence | Basis |
|:--|:--|:--|
| Why it lost: the signal is a level with no measured edge and the trade is negative-EV by construction | ~100% | 50.4% right, n=419; 0 of 11 filters on 1,173 sessions; fair-price -$21 to -$30 per lot; stop nearer than target in stock terms |
| This register is complete | No | Complete against the report only. The report was written by the agents that built the system |
| Any fix will make money | Never 100%, for anyone | Forward-test question. Needs 30+ paired sessions per arm. The nightly loop is not installed |

### 0. Why it was losing money

1.  The direction rule is a coin flip. It asks only whether TSLA is 0.15% ($0.57) above or below the 09:30 open. That is where price is, not where it is going. Right 50.4% of 30-minute windows (n=419). It buys calls after a rise and puts after a fall, so it always enters late. Monday: gap +8.4%, flat after 10:11, rule read "up" 230/230 cycles, 4 calls at the top, -$531. Tuesday: up-down-up, call 2 minutes before the high, puts near the low, -$241. Friday won (+$769) only because TSLA fell 6.6% in a straight line.

2.  Every trade starts in a hole. Bought at the ask, judged on the bid; spread up to 3.75% of premium. Target needs $4.90-$6.89 of TSLA; stop needs $4.13-$5.20. With a 50% signal the stop is hit first more often. Fair-price model: -$21 to -$30 per lot with zero edge. 37 lots x -$25 = about -$925 expected; actual +$968 is within one standard error (about $970) of zero. Same-day era: 23 lots, -$100, all profit from one day.

3.  Wrong instrument for the hold. 28-DTE, 0.35-delta contract held for hours: a month of IV and theta paid for a 1-hour bet. Monday IV collapse alone: -$181 to -$216 of the -$531.

4.  Each mistake is multiplied. One new lot per cycle while the sign holds; no pause after a stop; re-buy 5 s after a sale. One wrong read became 3 losing calls Monday and 2 losing puts Tuesday.

5.  Nothing was learning. Three shadow strategies cannot produce evidence; no forward test runs; what-if grades use a different exit than the live one. Six days of changes fixed data plumbing (which worked) and never touched the signal.

One line: it pays 3-4% friction per trade to bet on a 50/50 direction call with a stop closer than the target, and wins only on days the market moves in a straight line.

### 9. The evidence rule (applies to every ARM)

1.  Control = the live rule, frozen. Arm = one change. Same signal, same sessions, paired.

2.  Decision rule written before the data: keep the arm if, after 30 paired sessions, its mean paired difference after fees is positive and its 90% lower bound is above zero. Kill it otherwise. No peeking before session 30 except one look at 15 for a safety stop.

3.  One paper change per week; changes land only at the Sunday restart; never two in one restart.

4.  Manual Sells excluded from every comparison.

5.  At about one session a day, each question costs about 6 weeks. That is the real constraint; no document shortens it.

### 9. Tonight (24 Nov)

| Step | Items | Touches paper? |
|:--|:--|:--|
| 1 | E1: pin step, operator register, two LaunchAgent commands | no |
| 2 | G1: R17 narrowed to the report window; G2: pin the 0.15 row; G3: 2027 calendar rows | G1 yes (refusal only) |
| 3 | F11/G4: drive window tied to the exchange close; dry-run the early-close path | no |
| 4 | E10: revert the six lenient macd_rsi rows | shadow only |

### 9. This week (code; no new paper rule beyond one)

| Step | Items |
|:--|:--|
| 5 | E2/E3/C9: re-grade every what-if with the real ladder, fees, fill model; re-grade history |
| 6 | B7/B8/B10: must-fill stop and session-end; the 5 s watch acts; session-end fires on the last known bid |
| 7 | C2/C3/C7: 15-min no-entry after any long_term exit. This is the week's one paper change. Register it as an arm first if you prefer; otherwise ship it Sunday with a written decision rule |
| 8 | D1-D7, D9-D11, D14, G8: data fixes, breaker per endpoint, clock check |
| 9 | F1/F2/F5/F7/F9/F10: unblock the three shadow strategies so they produce correctly graded evidence |
| 10 | C6: gate-first picker; C8: tag manual Sells; E7/E8: SE and n on every page |

### 9. Next 2 weeks

| Step | Items |
|:--|:--|
| 11 | The backtest (A1/A2/B4): 1,743 tape sessions, option model, fees, fill model. Candidates: level-vs-open (current), opening-range breakout 5/15/30 min, VWAP side, QQQ-relative, first-half-hour sign held to the last half-hour only (the one pattern with published support), do-nothing. Horizon: 1 h, to close, last 30 min. Instrument: options at 2/7/21/28 DTE, and shares. This decides whether long_term keeps trading options at all |
| 12 | B1/B2/B13: stop and target in stock terms; rank picks by spread and IV rank. Arms |

### 9. Then, one arm at a time, 30 sessions each

@one_lot (C1) -> @dte7 (B4) -> stock-terms stop/target (B2) -> @stop20 (E6) -> @floor_ride vs @no_floor (B9) -> QQQ-agrees (A6) -> IV-rank gate (A7).

### 9. What is NOT a fix (already tested, do not rebuild)

10% stop (-$1,094 on 20 days); +13% to +18% target band; waiting after the open; one entry a day; extension cap (worse in 8 of 9 sets); skipping gap days; chart-gate veto on paper; longer or in-the-money contracts; wider MACD/RSI lines.

### 10. Outside evidence (checked 24 Nov 2026)

| Finding | Source | What it means for this bot |
|:--|:--|:--|
| Market-level intraday momentum exists: the first half-hour return (measured from the previous close, so including the overnight gap) predicts the last half-hour return of SPY; predictive R-squared about 1.6%; stronger on high-volatility days | Gao, Han, Li, Zhou, Market Intraday Momentum, J. Financial Economics 2018 | The only published intraday-continuation pattern is: first 30 min (gap included) -> last 30 min, at the index level. The bot (a) excludes the gap, (b) trades a single stock, (c) enters any minute from 09:31 to 15:29 and (d) holds about 1 hour mid-day. None of those four matches the published effect. A 1.6% R-squared is also far too small to pay a 3-4% option spread |
| Individual stocks show end-of-day reversal, opposite to the index pattern | Baltussen et al. / Notre Dame working paper on end-of-day reversal | A single-stock continuation bet into the afternoon runs against the documented single-stock pattern |
| Overnight gaps tend to partly reverse intraday; the effect has weakened for S&P 500 names and is strongest in smaller, illiquid stocks | Branch and Ma retrospective; 2026 thesis on overnight-to-intraday reversal | Monday (gap +8.4%, then flat/down) is the textbook case. Buying calls after a large gap is the documented wrong side, weakly |
| Opening-range breakout (first 5-min candle direction): gross +0.13 R per trade, hit rate 23%; after spread and slippage of 6-12% of risk, net zero or negative in every market tested, and negative out of sample 2015-2017. The first candle carries information worth about one round-trip cost | Zarattini and Aziz, SSRN 4416622; independent replication on NQ/SPX/Dow/DAX/FTSE, 2015-2026 | This is the closest published cousin of the bot's rule, and the verdict is: the signal is real but worth exactly its cost on futures. Options cost 3-10x more per round trip than index futures, so the same signal on options is negative by construction. This is the strongest outside confirmation of the diagnosis |
| Webull OpenAPI production market-data limits: 300 requests per 60 s per endpoint for options snapshots/ticks/bars and non-display stock snapshots/bars (raised from 60 on 17 Oct 2026); 60/60 s for the option-contracts list and display stock bars; sandbox 30/60 s everywhere. Limits are per endpoint and per app_key. 429 rejects the request whole. Repeated 429s can cause temporary IP-level blocking. No Retry-After header is documented | developer.webull.com rate-limits page and changelog | G8: the bot's 240/min shared cap is under the 300 snapshot limit but over the 60/min contract-list and display-bars limits if those paths are used (V). One breaker across endpoints is over-conservative. The IP-blocking warning is a candidate cause of the 401/500 spells (V) |

### 10. What would make the word "sure" honest

• Diagnosis: sure now, on the report's measurements, and independently supported by the published record above.

• Register completeness: sure only after V1-V9.

• Any fix making money: sure only after 30 paired sessions per arm under the evidence rule in section 9. There is no shortcut.

### 11. Every losing trade: what caused it, and which enhancement addresses it

All long_term losing lots in the record (report section 10). Hindsight, before fees, n tiny: this says what each rule would have done on these days, not what it will do.

| Lot | Day, time | Trade | Net | What went wrong | Gap | Enhancement that addresses it | Status |
|:--|:--|:--|:--|:--|:--|:--|:--|
| 9 Nov lots (2) | sold 10 Nov | calls held overnight | -$360.26 | Overnight gap went against them | B7 | Same-day sale | Fixed 19 Nov |
| 81, 82 | 16 Nov 13:57, 14:58 -> 18 Nov 09:31 | 4 Dec 360P, 350P | -$290.13, -$250.13 | Held overnight; 17 Nov feed dead so stops could not act; sold at -29% / -33% instead of -20% | B7, D1, B7 (must-fill) | Same-day sale (fixed); held read keeps trying (fixed); must-fill stop (open) | 2 of 3 fixed |
| 83 | 19 Nov 09:33 | 4 Dec 410C | -$190.13 | Bought 3 min after the open on a +1.61% gap; top was 09:35; reversed | A10, A6 | No entry before 09:45; gap-fade awareness | Open |
| 85 | 19 Nov 10:46 | 18 Dec 350P | -$20.13 | Operator manual Sell 14 min later | C8 | Exclude manual Sells from evaluation | Open |
| 87 | 19 Nov 12:18 | 18 Dec 340P | -$195.13 | Bought at -4.09% from the open, 12 min after the day's low (12:06); put IV at its peak; afternoon went flat | A5, A7 | Late-in-move check (tested dead); IV-rank gate | Open (ARM) |
| 98 | 23 Nov 09:38 | 18 Dec 420C | -$215.13 | 8 min after the open, after a +8.39% gap plus +3.3% run; IV above every prior session at that clock; dipped to the stop in 14 min | A10, A6, A7 | No entry before 09:45; gap awareness; IV-rank gate | Open |
| 99 | 23 Nov 10:04 | 11 Dec 420C | -$150.13 | Reached +11%, fell to the -20% stop | B3 (no profit protection) | Profit floor (arm +10%, sell at paid) | Built 24 Nov |
| 100 | 23 Nov 10:11 | 11 Dec 415C | -$175.13 | Bought 7 min after lot 99 while 99 was open (stacking); reached +12%, fell to the stop | C1, B3 | @one_lot (skips it); profit floor (cuts it to about -$5) | Floor built; one_lot ARM |
| 102 | 24 Nov 09:34 | 18 Dec 415C | -$185.13 | 4 min after the open, 2 min before the day's high; reversed | A10 | No entry before 09:45 | Open |
| 105 | 24 Nov 10:28 | 18 Dec 325P | -$85.12 | Bought 5 s after lot 103 sold at its target; TSLA bottomed 11:41 then rose | C3 | 15-min no-entry after any exit | Open |
| 104 | 24 Nov 11:37 | 24 Dec 330P | -$120.13 | Bought while 105 was open and losing (stacking), 4 min before the day's low | C1, A5 | @one_lot | ARM |
| (open) | 24 Nov 12:45 | 18 Dec 415C | -12.7% at 13:46 | Bought at +0.21% from the open (the smallest possible signal) after a whipsaw | A2 | Threshold above noise | ARM |

Pattern across the 12 losers. 3 were bought in the first 10 minutes (all 3 lost). 3 were stacked on an open lot. 2 reached +11-12% and gave it all back. 1 was a 5-second re-buy. 2 were bought at a local extreme after a 4% move. 3 were overnight holds (now impossible). No loser was caused by the data plumbing except the 17-18 Nov pair.

### 11. What each enhancement would have done on the same-day era (19-24 Nov, 23 lots), both sides counted

| Enhancement | Losers avoided or cut | Winners lost | Net on these 4 days | Reading |
|:--|:--|:--|:--|:--|
| No entry before 09:45 (A10) | 83, 98, 102: +$590 | none (no winner was bought before 09:45) | +$590 | 3 of 3 early buys lost. But the 23 Nov review reports "waiting after the open" tested dead on 20 days. Both are tiny samples; register it as an arm, do not ship on this |
| Profit floor (B3) | 99, 100: about +$305 (each ends about -$5 instead of -$150/-$175) | none on Friday (no lot fell back to paid) | +$305 | Already live. Its cost shows up on days a lot dips to paid and then runs: not yet seen |
| @one_lot (C1) | 100: +$175; 104: +$120 | Friday lots 92, 95, 97 overlapped an open lot: -$210 | +$85 | Wins on chop, loses on trend: the same trade-off as the stop size. Needs the arm |
| 15-min no-entry after any exit (C2/C3) | 105: +$85 | Friday 91 (bought 2 s after 90's target) and 93 (1 s after 92's): -$195 | -$110 | Negative on this sample. The re-buy-right-after-a-sale rule is what made Friday's 8-for-8. Do not ship without the arm |
| IV-rank gate (A7) | 98, 99, 100, 101 all above every prior session at that clock: about +$530 | unknown: Friday's puts also had rising IV; a gate may have refused them | unknown | Needs the backtest with the IV record |
| Must-fill stop + 5 s acting (B7/B8) | 81, 82 overshoot about +$180; 23 Nov overshoots about +$20 | none | +$200 (mostly the dead-feed pair) | Mechanical; ship it |
| Threshold above noise (A2) | the 12:45 call | unknown | unknown | Backtest |

### 11. What this table shows

What this table shows. The two rules that look best in hindsight (no-entry-before-09:45, IV gate) each rest on 3-4 lots. Two rules that look obvious (one-lot, cooldown) are near zero or negative once Friday's winners are counted. That is why nothing ships on this table: it is the arm list and its order, not a verdict.

### 12. Rules that are NOT hard rules (bets; arm first)

One lot at a time (C1); cooldown after any exit (C2/C3); IV-rank gate (A7); stop size (E6); profit floor on/off (B9); shorter DTE (B4); stop and target in stock terms (B2); threshold above noise (A2); QQQ-agrees (A6). Each wins on one kind of day and loses on the other; only the paired test says which kind of day TSLA gives more of.

### 13.0 The frame, stated once

Goal as asked: a bot that trades in any circumstance and makes money. Goal as buildable: a bot that has a measured action for every circumstance, including "stay flat", trades only where its measured edge after costs is positive, and learns only from correctly graded outcomes. That is what "intelligent" means here. No system can promise profit in every circumstance; a system that claims to is the one that loses. The current bot is the opposite of this: one unmeasured signal, always on, on the most expensive instrument available.

### 13.1 Research verdicts that shape the design (checked 24 Nov 2026)

| Question | Verdict | Source | Design consequence |
|:--|:--|:--|:--|
| Is buying single-stock options a way to express a directional view? | No. Buyers pay the variance risk premium; expected returns on bought options are negative; a machine-learning study of single-stock options concludes the underlying's expected return fails to forecast option returns and that options are not a suitable instrument to harvest stock risk premia | Stockholm School of Economics working paper Betting on Stocks with Options; Hu and Jacobs on volatility and expected option returns | The bot's core trade (buy a call or put on a direction call) is structurally negative. Direction bets go on shares or a leveraged ETF; options are used only when the trade is about volatility, or when IV rank is low enough that the premium is cheap, and never as the default |
| What do retail buyers of short-dated options earn? | Aggregate losses; about 60% of daily losses are transaction costs; buyers do particularly poorly because they pay the variance risk premium | Beckmeyer, Branger, Gayda, Retail Traders Love 0DTE Options... But Should They? (SSRN 4404704); Bryzgalova, Pavlova, Sikorskaya, J. Finance 2023 | Shorter DTE does not rescue the trade; it raises the cost share. @dte2 is a research arm, not a fix |
| Is intraday direction predictable from price alone on one stock? | Not after costs. Single-stock, price-only ML gives no abnormal profit after transaction costs. First-candle direction carries about +0.13 R gross and nets zero after spread and slippage | Anghel, intraday ML on a frontier market; Zarattini-Aziz ORB and its 2015-2026 replication (net zero, 4 of 5 markets negative) | Price-only features on TSLA are a dead end, consistent with the bot's own 1,743-session result. Stop building price-bar filters |
| Where does intraday predictability exist after costs? | At the market/index level, from the cross-section of constituent returns and factor returns, with regularized ML; Sharpe about 1.0 after costs; strongest mid-day, on high-volatility days and in stress periods. First-half-hour -> last-half-hour momentum at the index level (R-squared 1.6%) | Huddleston, Liu, Stentoft, J. Financial Econometrics 2023; Aleti, Bollerslev, Siggaard, Management Science 2025; Gao, Han, Li, Zhou, JFE 2018 | If the bot is to have a signal with published support, its inputs must include the cross-section (SPY/QQQ constituents or at least the mega-caps) and its target is more plausibly QQQ/SPY (or TSLA's beta to them) than TSLA alone. The new SPY/QQQ lane is the first brick |
| Does reinforcement learning solve this? | Not by itself. Surveys of 167 papers: results are not comparable across studies, overfitting is the dominant failure, data is scarce and RL is sample-inefficient, and implementation quality plus domain knowledge outweigh algorithmic complexity | Pippas, Ludvig, Turkay, ACM Computing Surveys 2025; 2025 systematic review of 167 articles; Zhang et al. on overfitting in RL execution | RL is a Phase-4 research track under a strict protocol, never the first move. With about 1,700 sessions of one stock, deep RL will fit noise. A contextual bandit over a small library of pre-validated signals is the right amount of learning for this data size |

### 13.7 Confidence statement for this section

• The research verdicts in 13.1 are from peer-reviewed or widely replicated sources named in the table; I am confident in them as stated.

• The architecture in 13.2 is the standard shape of a measured trading system; I am confident it is the right shape and that the current bot is the wrong shape.

• That any specific signal in 13.3 will pass its gate on TSLA: not known. The published edges are at the index level; TSLA may inherit some through beta, or none. Phase 1 answers this, and it may answer "no". That answer is also a result: it tells you to move the capital to where the edge is measured.

### 14. Rules for the builder (your section 14 opening)

Rules for the builder. File and line references come from the 24 Nov report and were true for base_tsla at commit 680af31e; re-locate every one with grep before editing, because lines move. Anything marked VERIFY is not known from the report: read the code, confirm, and write what you found in the commit message. Never invent a key, a function or a table name; if it is not named here and not in the code, stop and ask. Every spec has: Where, Now, Change, Settings, Tests, Live check, Rollback. Class = buys / sells / price / data / record / shadow (section 11 vocabulary).

### 15. Self-correction (opening)

The operator's requirement: "even if it makes errors, it has to be able to correct it, so that it doesn't make the same mistake every day." There are two kinds of error and they need two different loops. Mixing them is how the current system ended up with 24,208 unit tests and no idea whether it is losing.

### 15.1 Opening (examples and the build)

Examples from the record: stops not acting because the book was stale (17 Nov); 34 blind minutes after a 401 (23 Nov); a lot held past the bell; post-mortems blank from a clock drift; entry orders cancelled; the 06:00 restart not happening. These are detectable the same day and must be fixed by code, never by a rule change.

Build: an invariant checker (src/tbot/ops/invariants.py, run every cycle and once after the close), each invariant with a code, a severity and an action:

### 15.4 Why this is enough, and what it is not

With 15.1 the bot stops repeating operational mistakes within one day, because a repeat blocks the next build. With 15.2 it stops changing rules on noise, which is the strategic mistake it has been repeating. What this does not do is guarantee profit: a correctly self-correcting bot can conclude, correctly, that it has no edge on TSLA options and should be flat or elsewhere. Section 13 says where "elsewhere" is.
