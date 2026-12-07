# Daily rule review

One file per trading day: `docs/rules-daily/<YYYY-MM-DD>.md`, written after that day's close.

The operator's words, 20 Nov 2026, 13:43:45 ET: "1. i want you to look at all the stratgies how it perfirmed
yuesterday and make necessary enhancements to the rules 2. next you have to storage in the repo on what all gaps you
found for that day and why did you take that rule what happends. it need to happen daily"

## How it is started, and the rules decided on 21 Nov 2026 (read this first)

**Started by the operator, not by a timer.** His words, 21 Nov 2026, 19:42:31 ET: "end of the day i will ask it run the checks you
have to run it. store all rules in this git and pish it so that it oicks up when i sa yso". So: at the end of a trading day he asks
("run the checks"); the session that hears it runs this procedure. No startup job is installed for it. These rules live in this
file and in `.claude/skills/daily-review/SKILL.md`, committed and pushed, so any session can pick them up.

His decisions of 21 Nov 2026 (times ET, from the transcript; the record is in `docs/BUILD-STATUS.md`):

1. **Once a day, after the close** (19:23:24 and 19:32:37): one run after the close (about 17:15 ET; about 13:45 on a 13:00 close),
   and on Friday the same run also looks back over the week. The run judges a day only when it is FINAL, tested from data, never
   from a clock: after that day's close plus 30 minutes (from the exchange calendar), an in-session book snapshot in the last 5
   minutes of the session, no due prediction row still ungraded, every table readable. Otherwise it says "day not final", writes a
   marker, judges nothing and proposes nothing; **the NEXT "run the checks" finishes the marked day first** (there is no startup job
   to retry it by itself). From 06:15 ET of the next trading day a missing tail is a data gap that waiting cannot fix: the day is
   judged and the gap is said. It never judges a part day.
   **Correction of 21 Nov 2026 (measured).** This rule and `nightly.py` said the recorder writes a session's last snapshots "only
   at the next restart". That is false: every in-session snapshot is written as its own part file 9 to 66 seconds after its stamp
   (the last book file of 20 Nov: 15:44 to 15:58, written at their own cycle), and every reader reads part files. Only the
   COMPACTION of parts into one `book-*` file waits for a restart. Cycles after the close keep recording and write NEW parts
   stamped at the close (21:00:00.xxx UTC): those are never evidence that the session's tail is on disk. So no flush at the close is
   built; the day-final test above reads the data instead.
2. **Look back 10 trading days first** (19:23:24): before any change, read the last 10 trading days of trades of every strategy AND
   every change made in that window (the change ledger, and the earlier `docs/rules-daily/<date>.md` files).
3. **Never repeat a change that did not work** (19:23:24): "if you made a change a couple of days back ... which didn't work, you
   shouldn't be writing the same thing ... go with a different one". A step tried and failed in the last 10 days is not proposed
   again; propose a different step, or no change with the reason. The block lasts those 10 sessions, counted from the day the step
   was judged: it does not last for ever. A key whose live step is not judged yet is not stepped again; a DIFFERENT key may be.
4. **A shadow strategy with no trade gets a looser rule** (19:40:04): "every day check if traded or not if not change rules". For
   each shadow strategy (`opening_drive`, `macd_rsi`, `signal_desk`): no practice trade that day -> loosen one rule one step,
   starting with the condition that refused most of that day's signals (from the refusal records), never a failed step from the
   last 10 days, every setting inside its allowed range (`config_table.BOUNDS`); still no trade the next day -> keep that change,
   mark it "did not work", and loosen a DIFFERENT rule; once it trades -> judge its last 10 days and loosen, tighten or keep.
   **Amended 22 Nov 2026 (DR-LEARN; his words of 14:04:48 ET: "yes, if no trades it have to look why no trades and try enhcing how and
   better we can do").** A no-trade day says WHY first, then steps. The day file's block "Why no trade (or why few)" names, for every
   strategy, what refused it with a count, the nearest miss (the closest approach to the line, in the line's own units), the data gaps
   (no chain, a data refusal, notes cut short, a capability level) and the step or the reason for none. **A no-trade day loosens a dial
   only when** the refusing rule has a shadow dial, the dial has room, and the step's **reach is at least one**: at least one RECORDED
   near-miss (a move inside the trigger, a bar past an RSI line, an ignored ADX) that the one-step move would let through. A reach that is
   "not counted" is not a reach: no step. When the evidence says a limit should be wider than its grid, the review lists "widen the limit of
   X, because Y" in section 4 for his word and never widens it. A data refusal, a re-fire block and a data gap have no dial and are never a
   reason for a step.
   *A step is live from the FIRST start of the bot after it was applied, not from the time the review ran and not from the bot's latest
   start. The bot writes a durable record of each start (the first `capability_event` row of a process says `process start;`), and the
   review reads it, so a later restart, a day that was not final, an evening with no run, a run made on a Saturday or a gap of many
   sessions do not move the stamp. With no such row the review says so and falls back to the next scheduled 06:00 ET restart of a trading
   day (or the lock file's time when that is earlier): an assumption, written in the event. Its first judged session is the first full
   session after that start; a step whose first session is older than the 10-session window is `expired`, not judged.*
   *How the code reads it (`tbot.research.rule_review`, 21 Nov 2026):*
   - **A practice trade** is a graded `shadow_prediction` row of the strategy that was risk-allowed ("own"). For the drive and the
     desk, whose own rows cannot exist while the act bar stands (0 own rows in the 10 sessions 9 to 20 Nov), a graded what-if row
     counts too, LABELLED "what-if" and counted by independent windows, never by raw rows. For the desk these are its
     `<tag>_below_bar` rows (DESK-SHADOW-BAR). For `macd_rsi` a what-if row is not its trade.
   - **One step a day for a strategy.** A strategy that already has a step applied for this day gets no second one (a run made the next
     morning for the day before adds nothing); a different rule is loosened the next day.
   - **The step** is one grid step of one key from `eod_review.next_value`: 2% of the key's BOUNDS range, at most 10% of the value, in
     the direction `LOOSER_SIGN` gives (read from the code that uses the key). Conditions are walked most-refusing first. A condition
     with **no shadow dial is reported as "no lever", never replaced by an unrelated dial** (the confidence gate, the act bar, the cost
     gate and the MACD turn rule have no shadow dial; they are on the deny list because they also guard paper). Those lines go to
     "needs code, or your word".
   - A key is skipped, with the reason, when it has no room (at its bound), when the same key in the same direction was tried and did
     not work in the last 10 sessions, when a live step of that key is not judged yet, when the strategy has a change written but not
     yet live (no second step on that strategy until a boot has read it), or when a step could turn none of the day's bars into a
     signal. The desk's "no view, reason not recorded" has no dial (an unknown is not the rule saying no).
   - **A day with no practice trade loosens; it never tightens.** The step aimed at the losses (rule 6) is only for the day a strategy
     TRADES and that day completes or extends a losing streak of its last three traded sessions. A day that traded and has no such
     streak is a "keep". *Not built, said plainly:* a loosen step on a day that traded (his words say "loosens, tightens or keeps"; his
     rules do not say which dial, or on what evidence, so the code keeps).
   - **This review never reverses a change he decided by name, for ever; the 18 Nov lenient trial rows get the normal 10-session
     window** (21 Nov 2026 with the build; the split is the coordinator's reading of 22 Nov, built as option B, **for the operator to
     confirm in the morning**; one constant, `rule_review.TRIAL_ROWS_PROTECTED_FOR_EVER`, puts everything back to "for ever").
     *For ever:* his 44.3 of 21 Nov 19:00:26 ET (his line 12: "Okay, I approve 1. ... Okay, you can do it."), and any later change he makes
     by hand (a `hand` row: a change the settings record shows with no ledger row of its own). From 44.3 the only looser step is 45.0,
     which would undo his change: it is never taken. **A value he NAMED (a ledger row marked `named_by_him`: the 44.3) is not stepped in
     EITHER direction** (amended 23 Nov 2026, DR-LEARN fix round 1: the first build blocked only the reversal, so a split could tighten
     his 44.3 to 43.6). A `hand` row keeps the older rule: only the reversal of its direction is blocked. *The 10-session window:* the 18 Nov 14:19 ET rows and the 19 Nov 06:17 ET rows
     (the bot set them under his 14:18 ET words "and just try making the rules more lenient so that it trades will know which is good
     and which is bad, right?" and "every day at the end of the day we'll make sure that we tune it", so they are meant to be tuned
     daily) and shadow auto-promotion's writes. The LATEST protected change of a key decides, and only the OPPOSITE of its direction is
     blocked. A value standing in `ACKNOWLEDGED_SHADOW_ROWS` with a dated reason and NO ledger row at all is also treated as his decision
     (both directions blocked); a key that has any ledger row never falls back to it. A rollback he runs by hand (a step's own
     `rollback` line) is read from the settings record the next run: a `hand` row is written (so the direction he turned away from is
     blocked for ever), and the step is marked `reversed` (a failed step for its 10 sessions).
   - **Verdicts (the first verdict: did it trade?):** a loosening is `worked` if the strategy traded on the first full session after the
     step went live, else `no_effect` ("did not work"); a tightening is `worse` if the net per independent trade after it is below the
     net before it. **A verdict is written once**, with its session, and kept: a later run never writes a second one. A session that was degraded (an outage, most of
     its minutes in a degraded window, or all of the strategy's rows dropped as degraded) is not a "no trade" day: the step waits for the
     first full session. A change whose first session is older than the 10-session window is `expired`: not judged again. A tighten
     verdict shows its n before and after and a noise label (`eod_review.noise_label`: "noisy" under 10, "still noisy" under 30); a loosen
     verdict shows the session it was judged on and whether the strategy's practice trade was its own or a what-if row (it has no n: it
     asks one question, "did it trade"). A change that is written but not live is never judged.
   - **The second verdict: did the trades after it lose money? (22 Nov 2026).** His words, 22 Nov 2026, 11:55:47 ET: "you can check how
     market performed if that st=rategy is working or not if working good else if not worked and you already made that change and it
     didnt work you can try in a diffeent way. and if a rule is working and making money never mess it." A loosening that is `worked`
     also gets a money verdict, written ONCE, when its money window closes: after `MONEY_WINDOW_SESSIONS` (5) clean sessions from its
     first session, or sooner, when the next change of the same strategy is in force. A degraded session is skipped and not counted. Until
     the window closes the verdict is `pending`: nothing is written. The words are `money_ok` and `money_lost` (a `verdict` event with a
     new word; the first verdict is never rewritten, and the code of before this change skips the new word). **`money_lost` = the trades
     after the step lost money (net below zero) AND did worse per trade than the trades before it, or nothing is before it.** Strictly
     worse: after exactly $0.00, after a smaller loss per trade than before, or after an EQUAL loss per trade, it is `money_ok`. "Before" =
     the clean sessions of the look-back before the step. If the look-back holds no clean session before the step, "before" is unknown, not
     "no trade": `insufficient`. No trade on the money basis: `insufficient`, nothing written, no key held. A step whose first session is older than the 10-session look-back: `expired`, no block. **A row with no money
     event is never read as `money_ok`.** A `money_lost` step blocks its key and its direction for the 10 sessions of the look-back
     (counted from the last session of its window); the review then tries a different step, and it shows the step's rollback line. **The
     review never undoes a step: undoing it is his decision.** While a money window is `pending`, only a second LOOSER step on that key
     waits; the tighter direction stays free, so rule 6 can tighten what the step just loosened. A tighten verdict (`worse`) reads the same
     money sample.
   - **The money sample.** It is a second record (`DayPractice.money`), not `DayPractice.n` and `.net` (those answer "did it trade", and
     they count the desk's mirror rows as windows, the drive's experiment arms and rows graded by the old window, and they blend own
     and what-if rows; the desk's `net` is its PLAIN rows, and its mirror rows are printed apart, with wins, beside it: the two were swept into one
     set of windows and the dollars of that sweep depended on the order the ledger gave the rows, F13, 24 Nov 2026; no pooled desk
     money figure exists). The money sample: graded rows outside degraded windows; own rows and what-if rows are **never added together**, and **both
     are always shown** (a verdict reads one basis: own if there is any own trade, else what-if for the drive and the desk; one own trade
     does not hide the what-if windows); the desk's `_inverted` mirror rows are the opposite bet and are shown apart, never counted; the
     drive's experiment arms and rich-lifted rows are left out by name; rows with `graded_before_hold_ended` (the old grading window,
     LEARN-5) are cut FIRST, then the independent windows are swept, and the rows cut are counted ("N row(s) graded by the old rule left
     out"); a what-if row is never a `macd_rsi` trade. Every figure says its basis, "before fees" (no modelled row holds a fee), n
     (independent windows), the raw counted rows and their sum beside it, the noise label, how many CLEAN sessions of the last 10 it
     reads, and what was left out. Under 10 trades is "noisy", under 30 "still noisy". One regime, modelled dollars: a money verdict is a
     hypothesis, not a finding. The sweep is fragile (one early row moves a day by hundreds of dollars): read the raw rows beside it.
5. **One writer** (line 7): the review proposes and writes a change-log row BEFORE the change (reason, expected effect, check,
   rollback). Shadow settings only. **Then it stops: nothing is applied before he approves that day's list** (his words, Sun 22 Nov
   2026, 23:40:52 ET: "dont make any changes doreclty tell me what changes you are planning to make once i apoiorve go ahead"; amended
   23 Nov 2026, DR-LEARN fix round 1). The session shows him the day's whole list (the shadow steps, the paper proposals, a freeze item,
   and the `shadow_auto_promotion_enabled` item) and waits. His go-ahead is written down by him, in his own terminal, with his words:
   `./.venv/bin/python scripts/approve_shadow_steps.py <change id> ... --words "<his words>"` (it needs a terminal, and he types the
   day of the list to confirm; a session must not run it for him: the gate records his words and does not lock). Only then is each
   approved step applied with
   `scripts/apply_shadow_step.py` (dry run first), which refuses a `proposed` row that has no approval of his. A value he named himself
   (a ledger row marked `named_by_him`: his 44.3 of `macd_rsi_rsi_low`) is never stepped by the review in EITHER direction.
6. **A shadow strategy is never switched off** (19:44:20): "update the parameters and rerun it again. Not stopping it." Three losing days in a
   row (read on the money sample, the same rows as the lock) is a report line AND a trigger to change its parameters (a step aimed at the losses, never a failed step from the last 10 days,
   never a key whose step is not judged yet). It fires on the day the third losing traded session is completed, not on later no-trade days.
   The code has no `off` action and no `<strategy>_enabled` key on the allow-list (removed 21 Nov 2026; before it, the review
   switched a strategy off after three losing sessions). Promotion to paper stays blocked while daily tuning runs (the operator's
   plan line 68: a strategy whose settings change every day cannot show 30 trades over 5 days on one version); the 10-day look-back
   reads trades across versions with each change marked from the ledger.
   **The profit lock (22 Nov 2026, amends this rule; his 11:55:47 ET words: "if a rule is working and making money never mess it").**
   A strategy in profit over the clean sessions of its last 10 gets NO step after three losing traded sessions. In profit = **on every
   basis that has data** (own, what-if), at least one independent trade and a net above zero, in the independent windows AND in the raw
   counted rows (net exactly $0.00 is not in profit; a basis with no trade neither locks nor unlocks; a degraded session is skipped, and
   the day file says how many clean sessions it read; an unknown money sample, or no clean session, is no lock). It has no floor: one
   clean session with a net of $0.01 locks. The three losing sessions stay a report line: the day file names them and the profit. "Not stopping it" stands:
   the lock does not stop a strategy, it leaves its rules alone. By default the lock stops only this step. The constant
   `PROFIT_LOCK_COVERS_LOOSEN` (False) would also stop the loosening of a no-trade day (rule 4): it is False because `macd_rsi` trades
   about once in ten sessions, and one lucky winner would stop its loosening for good. The day file and the JSON show the lock for every
   strategy, with its figures. The older report `scripts/eod_review.py` prints its own tighten line after any losing day and does not know
   the lock: this review decides.
   **Amended 22 Nov 2026 (DR-LEARN; his words of 14:02:51 ET: "... decrease wrong trades yyou look at previous trades and chanegs adn do based
   on it. main goal it to make it better"; 14:27:47 ET: "advice on all").** Besides rule 6's losing streak, each evening the review tests a
   FIXED list of splits (S1 to S9 for the shadow strategies, written down before the data is read: `tbot.research.practice_splits.SPLITS`).
   A split names a reading a dial gates (the move from the open, an RSI, an ADX, a minute), a ZONE (the marginal windows the dial's next
   three steps would cut) and a NEAR-MISS stream (what the dial refuses today). **A split acts only when** each side has at least 5 independent
   windows on at least 3 sessions, the one-sided Welch t is at least 2.0 (a tighter step: the zone loses and does worse than the rest; a
   looser step: the near-miss stream would have won), the sign holds with any one session removed and in both halves of the 10-session
   look-back, and the step's reach is at least one. The first split of the fixed order that passes wins (the review does not pick the
   biggest gap of many); one step a day for a strategy; the day file prints K (how many splits were tested), n, sessions, means, t and the
   first failed condition for each. The profit lock stops both kinds of evidence step, and a failed or money-lost step blocks its key and
   direction for 10 sessions (the next split is tried). A step from the list is judged by money after the same 5 clean sessions as a
   loosening step, never on one trade. These steps are shadow only and judged by money; "better" means fewer wrong trades on the recorded
   evidence, not "more profitable". **A strategy that is FROZEN FOR PROMOTION (rule 10) gets no step.**
7. **Paper is never changed by the review**: each proposed paper (`long_term`) change is listed by name for his one-word yes (CLAUDE.md
   section 5). Held by him, do not propose again until he raises them: rows 20, 46, 49, Q12, VIX, row 52.
   **Amended 22 Nov 2026 (DR-LEARN; his 14:07:58 ET words: "this rule applies to all stargtegies").** `long_term` gets the SAME analysis
   (the same trade book, the same "why no trade" block, splits S10 and S11 on its lots since the same-day regime began on 19 Nov 2026) and
   only NAMED PROPOSALS. **Only two keys may be proposed: `long_term_stop_fraction` and `long_term_target_dte`.** A proposal is one step, with its
   evidence (n, sessions, noise label, a replay on the recorded fresh bids: hindsight, not a fill model), its rollback command and the hand
   command for his one-word yes (`python -m tbot.storage.config_sync --set <key>=<value>`, dry run first). It is never a ledger row, never a
   `change_id` and never applied by the review or by `scripts/apply_shadow_step.py` (which refuses every `long_term_*` key). The take-profit
   (row 46), the cost cap and the capital (row 20) and the give-back rung (Q12) are held by him and never proposed.
8. **Where the record goes** (line 6): the run's files go to the data folder; the day's file `docs/rules-daily/<date>.md` and the
   change log are copied into this folder, committed, and pushed with the night's docs.

9. **Every trade is looked at, every day, for all four strategies** (14:07:37 and 14:07:58 ET, 22 Nov 2026). The day file's section 1c is the
   trade book: a card for every paper lot and every independent practice window, with the contract, the entry and exit, the money (paper
   AFTER fees, practice BEFORE fees: always said), the readings it went in on, the path and the cost split where they were recorded, and
   one sentence of what the recorded prices show went right or wrong (a fixed vocabulary of 12 clauses written by code, never by a model).
   The JSON holds every card. A repeat row is counted in its window, never listed as a trade; a degraded row is listed and marked (a
   `macd_rsi` signal bar inside a degraded window too; fix round 1). The fixed split list does not read a stored MACD/RSI reading inside
   a degraded window: it is dropped before the replay, and the bar after it replays as unknown.
   **Section 1d (F12, 24 Nov 2026) sets each paper lot against a modelled fair-price null:** the expected net of the same rule on a fairly
   priced option (Black-Scholes at the implied volatility of the entry mid, a driftless stock, the lot's own entry spread and fees, the
   target and the stop tested on the bid every minute, the same-day sale), with a range over four conventions, the break-even drift in
   the lot's favour and the drift that happened. Every row starts "modelled". The null is never added to a recorded figure, is never one
   point and never gives a verdict word: a day is one window ("insufficient" under 30). The module is `tbot/research/fair_price_null.py`
   (a grid, no random numbers); the stop and target are the settings read at the run.
   **Section 5b (F14, 24 Nov 2026) replays the same paper lots at a 15% stop and at a 20% stop** (the two fixed values, the target at the
   setting), on the lot's recorded fresh bids while held and the option book's fresh bids after its real exit, to the same-day sale: hindsight,
   before fees, a comparison and not a vote ("insufficient" under 30 windows). A lot whose path ends before the same-day sale is left out of BOTH
   arms and counted; a hand sale is replaced by the rule's exit; the post-exit trace is never a fallback. A running table of the week
   (from 24 Nov) is built from the day files already written. The week of the 15% trial ends Fri 27 Nov: after it the section is deleted from
   `tbot/research/stop_pair.py` and `rule_review_record.py` (or left printing the pair, harmlessly). `practice_splits.replay_exit` (S10) still
   scans the held path only; its "looser" arm has the same fault (not fixed here, its own plan row).
   **Since 27 Nov 2026 (W3) section 5b is the evening arms table and F14's pair is section 5d, drawn only when a caller builds it.** 5b starts with his
   target (paper winning days against losing days, an exact 95% interval, net, worst lot, worst day) and keeps the rules-only record apart from his
   hand Sells (never pooled). It replays every lot of the same-day era through the live exit function (`tbot/research/evening_arms.py`), with the rules in
   force at each lot's entry (read from the grader's dated dials), under two fill models: the arms LIVE (no override: the dials of the entry), REF15 and REF20 (plain stops, the second reading off), P2 (the second
   reading under the line: the live rule, `decide` handed the engine's memory of each lot, forgotten at a restart as the engine forgets it; watch-only before its
   dials row) and P4 (a watch-only soft layer on the stop) and CUTOFF (no new buy before 09:50: it removes real lots, or, once the rule is live, adds the candidates it refused, priced on the option
   book alone and labelled modelled; not computable until a refusal record exists). The family is read at two looks (the first 30 and the first 60 independent windows,
   which must lie on 15 clean sessions), never before Mon 30 Nov and never before the first day the current arms version ran. A clean session is not
   degraded (over the whole era), has a host clock that READ ok that day (unknown is not clean) and a replay that matches the bot. Section 5c is the dated log of the paper changes the table holds, which is not every paper change (`live_from` is read from the bot's own `process start` rows,
   never typed; the 20 and 21 Nov joins, D12 and the 26 Nov builds have no row, and option A and T-STAMP touch no file of the paper path, so they have none either).
   A change that is built and not yet live is PENDING and printed apart: `stop-2readings`, `first-entry-20` and `build-id-token` are pending until the go-live
   record of Mon 30 Nov exists, and `more-warm-batches` (R1 step 1) is live from the first start after 27 Nov 18:59 ET with a before-and-after per change and the market of each session beside it; an UNLISTED PAPER CHANGE is printed and refused. Hindsight on
   recorded rows, one regime: a comparison, not a vote.
   **Section 5e (7 Dec 2026) is the practice exit "sell at the gap's maximum", watch only** (`tbot/research/gap_max_shadow.py`; research report R-G, design D, and
   Part E for his custom sell price). Every lot of the same-day era is replayed through the live exit with ONE more exit: the first peak of the MACD histogram (the
   earlier exit wins; the live exits all stay). Two members are judged, `GM_ALL` (a peak on 1, 5 and 15 minutes: the latest instant) and `GM_5` (a peak on 5), with their own
   count (K = 2): looks at the first 30 and the first 60 independent windows on 15 clean sessions, one-sided alpha 0.025 with Holm, counted from Mon 7 Dec 2026 (or the first day of
   the current `gm_version`). `GM_1`, `GM_10`, `GM_15`, `GM_30` and `GM_5P` are descriptive and never ranked. A lot is judged only when the histogram and the RSI recomputed from the
   bot's own recorded bars equal the numbers the gate wrote on the order (parity); otherwise it is "not judged" with the reason, and an unreadable bar book is never "no change".
   Part E (family `tp-gap-E1`, its own count, K = 2: `TG_HG5`, `TG_BOTH5`) sets the take-profit target at the buy from the size of the gap (10 / 15 / 20% by the pinned terciles of
   gap over ATR14); the stop, the floor and the same-day sale stay live; an unknown reading sets 15% and is counted. The fill line says what the spread cost on the real paper fills
   (they fill at the touch); it is not a saving. A pass is a proposal for his word; the most likely result is no pass. Practice dollars are never added to real dollars.
10. **Frozen for promotion** (14:13:07 ET, 22 Nov 2026: "yes"). Promotion needs 30 trades over 5 days on ONE parameter version, and every
    step of this review bumps the version. To promote a shadow strategy, it is frozen first: `./.venv/bin/python scripts/review_freeze.py
    freeze <strategy> --words "<his words>"` (dry run first; `--apply` writes `<data_dir>/rules-daily/promotion_freeze.json`). Only that
    command writes the file; the review and the applier only read it. A frozen strategy gets no step from the review and none from
    `scripts/apply_shadow_step.py`; its evidence is still computed. A freeze file that cannot be read freezes every shadow strategy. The
    day file shows, for every shadow strategy, how far it is from the bar (30 trades, 5 days, 80% wins, an average of $0 or better) and says
    FREEZE BROKEN when its parameter version moved after the freeze. While any strategy is frozen the file lists
    `shadow_auto_promotion_enabled` false for his one-row yes (that row can write a tuned value and restart the clock after 5 trades); the review
    never writes it. The review never freezes by itself and never promotes.

Not claimed: that looser rules give good trades. Practice trades from looser rules are judged by their 10-day results. That a split that
passes is an edge: the numbers (5 windows on 3 sessions, t of 2.0) were set by a simulation of noise, not by the data; on pure noise the rule
still steps a strategy on some days (about 3% for the drive, 8.5% for the desk, 2.6% for `macd_rsi`).

## Procedure ("run the checks": the session runs these, after the close)

The session that hears "run the checks" runs, from the repository root, at `nice 19`, outside market hours (the scripts refuse from 09:20 ET
to five minutes after that day's own close, from the exchange calendar):

1. `./.venv/bin/python scripts/daily_rule_review.py` (add `--date YYYY-MM-DD` for a named session). It reads the ledger `mode=ro`, the
   option book, the bar record and the log. It writes only the data folder: `<data_dir>/rules-daily/<date>.md` and `.json`, and the
   change ledger `<data_dir>/change_ledger.jsonl` (the change row BEFORE any change, the verdicts, the boot check of earlier rows). It
   **never writes a setting**. If the day is not final it says so and writes a marker; run it again later.
2. Read the day file. **Propose the day's list to him and stop** (rule 5; his words, Sun 22 Nov 2026, 23:40:52 ET: "dont make any
   changes doreclty tell me what changes you are planning to make once i apoiorve go ahead"): every `proposed` step with its change id,
   old and new value, reason and rollback; every paper proposal of section 5; any freeze item; and, as a proposal, the row
   `shadow_auto_promotion_enabled` false (shadow auto-promotion writes a shadow value with no human step; its own entry in CLAUDE.md
   section 5). Apply nothing before his go-ahead for that list. He records it himself, in his own terminal:
   `./.venv/bin/python scripts/approve_shadow_steps.py <change id> ... --words "<his words>"`. Then, for each approved step:
   `./.venv/bin/python scripts/apply_shadow_step.py <change id> --dry-run`, then without `--dry-run`. This is the ONE applier (his line 7: "a").
   It refuses a `proposed` row with no approval of his (a dry run too).
   It takes a change ID and no value: it recomputes the value, refuses a prod profile, a real-money credential, a paper or denied key, a
   `*_mode` or `*_enabled` key, a strategy whose mode is not `shadow` (read fresh from the table), and a stale proposal, and it runs
   `config_sync --set` (dry run first). The row takes effect at the next start of the bot (the 06:00 restart), never mid-session.
   The day file also shows the money of the last 10 sessions (section 1b), the money verdict of each step (section 2, with the rollback
   line of a `money_lost` step: his decision, never run by the review) and the profit lock of each strategy (section 3).
3. Paper (`long_term`) changes are listed in section 5 of the day file for his one-word yes, one setting at a time (only
   `long_term_stop_fraction` and `long_term_target_dte` can be named). The review never applies one, and never writes one as a ledger row.
   The rows he holds (20, 46, 49, Q12, VIX, 52) are not proposed again until he raises them. Read section 1c (every trade of the day) and
   the "Why no trade" block of each strategy before any step. To freeze a shadow strategy for promotion, only when he says so, with his
   words: `./.venv/bin/python scripts/review_freeze.py freeze <strategy> --words "..."` (add `--apply` to write; `status` shows every
   strategy's progress toward the bar).
4. Copy the files into the repo when he says so: `./.venv/bin/python scripts/daily_rule_review.py --export-to docs/rules-daily` (it
   copies the day files and `ledger.jsonl`, and `promotion_freeze.json` when there is one), then commit and push with the night's docs.
5. On a Friday (or the last session of a week by the exchange calendar) the same run adds the week.
6. The next run's section 2 checks what happened after each earlier change.

What each part does and why is in `docs/audit/research/w3-daily-review-process-2026-11-21.md` (local) and the CLAUDE.md entry "The daily review
process" (section 5).

## Template

```
# Rule review, <weekday> <date>

Written <time> ET. Data: <what was read>.

## 1. What happened (per strategy)
| Strategy | Trades or what-if rows | Wins / losses | Net | Note |

## 1b. What worked
| # | What worked | Why (traced) | Keep doing |

## 2. Gaps found
| # | Gap | Cause (traced) | Evidence |

## 3. Rule changes
| # | Strategy | Key | Old -> new | Why | Evidence (n, label) | Expected effect | Rollback | Status |
Status: applied <time> / waiting for his word / shadow first / not changed (reason).

## 4. Changes that need code (into tonight's plan)

## 5. What happened after earlier changes
| Change (date) | What was expected | What happened | Keep / undo |

## 6. Not claimed
```

Labels: M measured, I inferred, O opinion (with a credence). Under 30 independent observations a figure is
"insufficient"; under 10 it is "noisy" (CLAUDE.md section 5). No change here claims an edge unless it was measured.
