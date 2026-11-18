# Pre-registration: the shadow arms of the nightly learning loop (18 Nov 2026)

Written Wed 18 Nov 2026, from 12:35 ET (the clock was read with `date`; the time is this machine's word). Item 10, phase 1, of
`docs/PLAN-2026-11-18-EVENING-BUILD.md` (sections 6.8, 6.10, 6.14, 6.15). Group C. No arm has run, and no result of any arm was read. (The briefs report replays on past days. Section 2 labels each of them "seen data".)
This note changes no code, no setting and no process. It registers nothing: the operator registers each file with
`python scripts/rule_loop.py register FILE`. No profit is promised. Every credence is an opinion (kind S), not a measurement.

Fix round, Wed 18 Nov 2026 from 13:13 ET: the independent verifier's notes (units, entries, the Holm family and the S6 level, T9's counter-evidence, machine-exact rule fields, registration timing, sources). The sha256 of this file is in the commit message of the commit that last changed it.

Sources (read in full): `docs/research/intelligent-exits-practice-2026-11-18.md` (P), `docs/research/intelligent-exits-academic-2026-11-18.md` (A),
`docs/research/new-strategy-rules-2026-11-18.md` (N), `docs/audit/research/item14-and-shadow-arms-2026-11-18.md` (R4b),
`docs/audit/research/long-term-same-day-and-rules-2026-11-18.md` (R1), `docs/research/auto-parameter-learning-2026-11-18.md` (R2). Code read: `rules/vocabulary.py`, `rules/schema.py`, `rules/bases.py`,
`rules/stats.py`, `rules/store.py`, `rules/research/gates.py`, `rules/seed/NOTES.md`.

**The briefs this note cites are not in this commit.** P, A and N are untracked files in the main checkout's `docs/research/`. R1 and R4b are git-ignored (`.gitignore:71`) under `docs/audit/research/`. Only R2 is tracked.
A reader of this commit alone cannot open the five. Their sha256 at the time of writing, so a later copy can be checked against what was read:

| Brief | sha256 |
|---|---|
| P `intelligent-exits-practice-2026-11-18.md` | `a1cb9eeaaeba091aaf3cdb4cbd3ac5eb8a0eddd3bd107dbd6f3877a8389af1ea` |
| A `intelligent-exits-academic-2026-11-18.md` | `24639928dda1215f028182006d3e15b14bd70a0bfc94c4d14c51313078a96868` |
| N `new-strategy-rules-2026-11-18.md` | `e05d022a2c715bd047ca176adedce659077ac7f20385cb37b28124aaba4a8435` |
| R4b `item14-and-shadow-arms-2026-11-18.md` | `8f94d81e720ae263e74d81ddf1353c6373d3df79fc0de37c9b2a2c9a16d21175` |
| R1 `long-term-same-day-and-rules-2026-11-18.md` | `584bf520875667a957cc0fcb6071591469139d9eb9c0bfba4ec2d6b72c8bc9af` |

## 1. What this note fixes

| Fixed now, before any arm runs | Not done by this note |
|---|---|
| The list of arms, their exact parameters and their control | Registering an arm |
| The hypothesis and the falsifier of each arm | Building any code (section 8 names what needs code) |
| The test, the floors, the caps and the family size | Changing paper trading, a setting or a gate |
| The order in which arms take a slot | Judging any past lot (the descriptive report does that and proves nothing) |
| The "seen data" label of each arm | Promoting an arm. The loop's S6 gate and the operator's `approve` command stay as they are |

Rule 4 of N: **one frozen value set per arm.** A second value is a second trial. This note never tunes a value inside an arm.

## 2. Seen data: what was looked at before this note

Each arm below came from a brief that looked at past days. A replay of an arm on those days is **not** a test of it. Only sessions that
open after the arm is registered count (`nightly.py`: a rule replays only sessions after its registration).

| Source of the ideas | What was looked at | Label |
|---|---|---|
| R1 (20-day chain replay) | About 60 variants on 20 sessions; the nine sets are about three independent looks; all in-sample | **Seen data**: target 20%, expiry 7-21, spread 3%, wide stop, no stop, ride-like "no target" |
| R4b (14 real lots, held-watch prices) | 14 lots, 7 entry days, about 50 variants | **Seen data**: ride 40/50, give-back, trend-turn |
| N, LT-LATE | The 14 `long_term` trips were read before the arm was chosen (all 3 entries at or after 12:50 lost; the 3 fall on 2 sessions) | **Seen data, post hoc.** Frozen as written below. Judged on sessions after 18 Nov only |
| N, ST-DTE3 | The ledger's 1-2 DTE and 3-5 DTE records (evidence digest, 13 Oct 2026) | **Seen data** (the ledger) |
| N, LT-IV50 | `iv_in` of 13 trips (0.40 to 0.56; it does not separate winners from losers) | **Seen data** |
| N, LT-COST | The cost of the 16 Nov puts and 11 other trips; R1 replayed "spread at most 3%" and nearby expiry bands (21-60, 30-90) | **Seen data** (nearby) |
| N, GEX-STATE, RVOL5 | Nothing replayed. Literature only | Not seen. Both need a new feature |
| P and A (ratchet, give-back floor) | Literature on stocks and futures, plus the in-repo give-back replay | Literature; the give-back part is seen data |

The 14 real lots are described by `scripts/param_evidence_report.py` ("seen data, not evidence"). No arm is judged on them.

## 3. The common rules

| Item | Rule |
|---|---|
| Entries | **Two kinds of arm.** An exit arm (A0, T1, T3 to T8) keeps the control's entries, sessions and signal and changes an exit field only. An entry arm **changes entries**: T2 changes which contract is picked (a DTE band); T9 and T10 a DTE floor; T11 to T13 which contracts pass the cost or DTE filter; T14 and T15 when an entry may happen; T16 to T20 whether an entry happens at all. For an entry arm the control's trips and the arm's trips are not the same trips. The unit and the metric below are defined for both kinds. Origin `claude`. No `paper_setting`. Shadow only |
| Exit and risk | Equal to the control's, except the stated change. Flat by 15:40 (`exit.overnight false`, `exit.max_hold_minutes 370`) for every `long_term` arm except A0 |
| Pricing | The loop's own replay: a decision on one recorded bid fills on the next; sells at the bid; the fee and the spread are paid. A stale or modelled price never fills |
| Unit | One **session** is one unit. Lots held at the same time on one day share one price path and are one independent window. For an entry arm an independent trip is an independent window in which the arm **or** the control held a lot |
| Metric | The paired difference per session: the arm's net minus the control's net, in dollars, on sessions both were judged. A rule that held no lot in a session has net 0 in it (so an entry arm that skips a session the control traded is charged the control's net). **Unit, stated exactly:** every dollar line in this note is **per session**, and a session sums one to three trips. N wrote "+$5 a trip". "+$5 a session" is therefore a **looser** bar per trip than N's: with 3 trips in a session it is $1.67 a trip. This note makes that change on purpose, because the confidence sequence has one observation per session, and says it is looser |
| Degraded sessions | Not judged and not counted. The money of a lot open in one is carried by the loop's own rule (decision D5/P28, unchanged) |
| Floors | **30 independent trips AND 15 judged sessions with exposure** (`MIN_SAMPLE` 30, `MIN_TRADING_DAYS` 15, imported by the code, not retyped). Both are needed. Below them the only word is INSUFFICIENT |
| Floor is not power | The loop's confidence sequence starts at the 30th exposure session (`stats.CS_MIN_OBSERVATIONS`), so for an arm with one trip a session the 30-session floor binds. To detect +$20 a trip with a paired SD of $80 needs about 125 trips (A, section 6); for several arms with t above 3.0, about 236. The floors are the least that may be reported. They are not a sample that can find a small effect |
| Test | A two-sided 97.5 percent **always-valid confidence sequence** (normal mixture, Howard, Ramdas, McAuliffe, Sekhon 2021) for the mean paired difference, valid under a look every night: `stats.confidence_sequence`, with a variance floor fixed beforehand and never lowered (`gates.variance_floor_sd`: $250 flat by the close, $850 overnight, doubled for stacked lots). The floor registered with an arm is the overnight one when either of the two rules holds overnight, and the flat one when both are flat by the close. It will say "undecided" almost always at 30 sessions. That is correct (R2, section 4) |
| Multiple arms | **Holm's step-down over the whole family** (`event_study.holm_adjust`), family-wise error 0.05 one-sided. The family size m is fixed in section 6 before any arm runs. m can only grow, so a threshold can only get stricter |
| This family does not bind the loop's S6 level | **Said plainly:** the Holm family of this note (m = 20, first threshold 0.05/20 = 0.0025) is a convention for the labels of this note. It does not set, replace or bind the loop's S6 level, which is 0.05/14 = 0.00357 one-sided per judgement (`stats.S6_ALPHA_ONE_SIDED`), taken at the loop's own looks (100 and 200 exposure sessions) with its own statistic (a studentised bootstrap-t). The two tests differ in statistic, family and looks. A label here is never a pass at S6, and a pass at S6 is never a label here. The first Holm threshold (0.0025) is stricter than the S6 level; the 20th (0.05) is looser. Nothing in this note changes S6 |
| Labels | INSUFFICIENT (below the floors); UNDECIDED (floors met, not retired, not supported); RETIRED (a retire line below met); SUPPORTED (all three: Holm-adjusted p at most 0.05, interval lower bound above 0, mean at least +$5 a session). SUPPORTED means "not refuted yet". It is never a promotion |
| Not yet in code | `stats.py` returns the interval, not an always-valid p-value. Until a reviewed function holds it, **no arm may be called SUPPORTED.** The labels in use are INSUFFICIENT, UNDECIDED and RETIRED |
| Kill rule of the loop | Unchanged and still applies to every arm (`gates.py`, seed `stated_reason`): retire when the mean session net is at or below zero at 50 exposure sessions; when the interval upper bound is under zero from the 30th session; when fewer than 15 of 60 judged sessions carry a lot. This note adds to it and removes nothing |
| Retire lines of this note | N's rule, kept as written except the unit: at the floors (and at every look after), retire if the mean paired difference is under **+$5 a session** (N: a trip; see Metric: this is looser per trip), or if the arm's session-block 90 percent lower bound is not above 0. The second clause is the same test as "the one-sided block-bootstrap p (`stats.moving_block_bootstrap_p`) is 0.10 or more". Also retire as "too thin" if 30 independent trips cannot be reached in 90 trading days (N). The falsifier written in the arm's own row (section 5) retires it too: for an exit arm, A's line "paired mean at or below the control after 60 trading days". Stop any arm still UNDECIDED at 100 exposure sessions (the first S6 look) or at 31 Dec 2027 (`gates.PERIOD_END`) |
| Dead families | Every exit arm matches the dead family `exit_tuning_on_current_entries` (R4b). It is allowed on a stated reason: each file carries a filled `stated_reason`. LT-LATE carries one too |
| Caps | 7 candidates at a time and 20 observed (`store.MAX_CANDIDATES`, `MAX_OBSERVED`: code today). At most 14 judgements by any route to 31 Dec 2027, two to a slot (`gates.JUDGEMENT_CAP`: code today): so at most 7 arms can ever reach S6. **"At most 3 values for one key" is plan decision L-D7 (R2: the control plus at most two alternatives a key). It is proposed. It is not agreed and it is not in code.** If it were applied to this list, `long_term` `instrument.dte_min` has three alternatives (7 in T2, 21 in T12, 35 in T13) and so does `instrument.dte_max` (21, 35, 60). Rule fixed now: if L-D7 is agreed before T13 is registered, T13 (last in the order of section 7) is not registered |
| Registration | By the operator, after the code each arm needs is merged and reviewed. The freeze is built from the command's own defaults; a key that does not exist yet raises `MissingConfigKey`. **Timing, from `nightly.py`:** a rule replays only sessions that open **after** its registration. A session D is replayed only from 06:15 ET of the next trading day after D, and only after a bot restart that follows D's close. The nightly starts only from 16:20 to 05:30. So: an arm registered after tonight's merge and before the 09:30 open of Thu 19 Nov has **Thu 19 Nov as its first judged session**. That session is replayed no earlier than the **evening of Fri 20 Nov**, and only if the operator has installed the nightly LaunchAgent. It is not replayed on the evening of the 19th, because it is not final until 06:15 on the 20th. An arm registered after the Thu 19 Nov open starts with Fri 20 Nov, replayed no earlier than the evening of Mon 23 Nov (a Friday waits for Monday). An arm that needs code registers later and starts at the first session after its own registration |
| A control's hash changes | If the control's hash changes (item 4 or item 14 follow-up work on `bases.py`), the arms registered against the old hash are retired and registered again as new versions. Each new version is a new trial |

## 4. The controls, said exactly

| Control id | What it is | Caveat that matters |
|---|---|---|
| `long_term@base` | `bases.base_blocks("long_term")`: stop 20%, target 15%, 45-day hold, 10 entries a day, `overnight true` (`bases.py`, hard-coded today) | Item 4 (same-day sale, group A, tonight) makes the base follow `long_term_same_day_only`. **Register no `overnight false` arm before that, or the arm would differ from its control in two ways.** After item 14 (b) the live paper exit is the ride, not the 15% target. `long_term@base` then keeps the rung `[target]`, so **it is not the live rule.** The control in this note is the file the loop replays, with its hash written into the registration. It is not the paper rule |
| `opening_drive@base` | The drive as the loop derives it | none |
| `signal_desk_macd_cross@base` | The desk stream `signal_desk:macd_cross` (`bases.DESK_CONTROLS`) | The desk's tenor floor is 1 day (R18). The mirror stream `_inverted` is not used here |

The existing seed files `long_term@flat1540`, `@one_a_day` and `@trendhold` are not part of this note. If the operator registers them,
they take slots from the same 7. `@flat1540` equals the live base after item 4: do not register it (R4b).

## 5. The arms

`Code` says whether today's rule format can state the arm. Section 5.4 holds every arm's fields in machine-exact form and governs where a cell reads differently. "Yes" means `schema.validate_rule` accepts it as written (R4b validated five drafts; N and
the vocabulary say the rest). "No" means a code task, named in section 8. Trial numbers T1 to T20 are the family of section 6. A0 is not a trial.

### 5.1 Item 8: `long_term` (control `long_term@base`)

| Id | Exact parameters (everything else equals the control) | Hypothesis | Falsifier and retire rule | Code | Seen data |
|---|---|---|---|---|---|
| **A0** `long_term@overnight` | status `observed`; `overnight true`; `max_hold_minutes 64800`; rungs `[target base]`; stop 0.20 | The old rule (hold overnight) is kept as a record after item 4, so the two hold structures can be compared going forward. It makes no claim | None. An observed arm is never judged at S6. It takes an observed slot (of 20), not a candidate slot, and it is **not** a trial | **No**: (1) `bases.base_blocks` follows the key (item 4); (2) `interpret.long_term_profile_for` takes the same-day flag from the rule's `exit.overnight`. Without (2) the replay sells it at the first fresh bid next morning and it measures another rule. Test: `test_the_overnight_arm_was_replayed_under_the_same_day_rule` | Yes (A: the overnight record on real lots is 2 wins in 6) |
| **T1** `long_term@target20` | `exit.rungs [{target 0.20}]`; `overnight false`; `max_hold_minutes 370` | A +20% take-profit (the operator's "10 or 20%", 27 Oct) beats +15% under a same-day sale | The paired mean per session is at or below 0 after costs at the floors; or the sign is lost when the best day is dropped; or the standard retire rule. Prior: R1 8 of 9 sets, 7 of 7 under R7, but -$298 on the lagged-fill set (day level: 17 up and 2 down at immediate fills, 11 and 8 on lag) | **Yes**, no code. No `paper_setting` (the take-profit key is not allowed) | Yes (R1) |
| **T2** `long_term@dte7_21` | `instrument.dte_min 7`, `dte_max 21`; `overnight false`; `max_hold_minutes 370`; rungs `[target base]` | Shorter expiries (7-21 days) beat the live band (14-90) on net after cost under a same-day sale | Standard. **Caveat, said in the hypothesis:** the format has no target-expiry field. The picker uses the frozen target 28 and takes the expiry nearest 28 inside 7-21, so in practice the longest up to 21 days. The study used target 14 (R1: 9 of 9 sets, 7 of 7 under R7, day level 15 up and 4 down). **This arm is not the study.** The operator's 27 Oct words ("from 2 weeks to 1 month, or more") name longer expiries, so the band is shadow only | **Yes**, as the caveat says. To match the study: a `target_dte` instrument field (a new vocabulary version: every hash changes, it is a trial) or a midpoint rule in `long_term_profile_for` | Yes (R1) |

### 5.2 Item 14: exits for `long_term` (control `long_term@base`; every arm flat by 15:40; the stop is live before any arm is armed)

| Id | Exact parameters | Hypothesis | Falsifier and retire rule | Code | Seen data |
|---|---|---|---|---|---|
| **T3** `@ride_40`, **T4** `@ride_50` | No sale at +15%. Armed once the fresh printed bid reaches paid x 1.15. Then sell when the fresh bid is at or below `max(peak - f x (peak - paid), paid x 1.10)`, f = 0.40 (T3) or 0.50 (T4). Two reads at least 5 s apart (the loop replays the recorded book, one row a cycle; two consecutive rows stand in for it). Stop -20% before arming. 15:40 sale stays | Option payoffs are heavy-tailed. A loose trail past +15% earns more than a cap at +15% (A V1; P arm 1; the replay +$275 on 3 lots of one day) | Paired mean per lot that reached +15% is at or below 0 after costs; or the extra dollars on lots that ran past +15% are less than the dollars lost on lots sold below +15%; or the sign flips when the best day is dropped (P, A). Floor in P: 30 lots that reached +15% (about 30 to 60 sessions if half reach it). Against: Lay Quant saw early gains reverse; random-walk theory is neutral to negative | **No.** Ride is not a rung of the format (`trend_turn`, `give_back`, `decay_budget`, `target`). Needs a ride rung in `research/replay.py` and `interpret.py` (R4b: Thursday). **If item 14 (b) ships on paper**, T4 equals the live rule (give-back 0.5, floor 1.10). Then T4 is registered as `observed`, not as a candidate; it is compared with `long_term@base` to measure the live change; and `@ride_40` against `@ride_50` is reported but is not a family hypothesis | Yes (R4b: 3 lots, 12 Nov; R1 "no target" +$1,344, 8 of 9) |
| **T5** `@giveback_floor` | The give-back rung with gate 5% of price paid. Trigger = `max(0.25 x peak gain, 2.5 x the quoted spread in dollars)`. Two reads 5 s apart. Profit side only | A give-back that cannot fire inside one bid-ask width stops selling on quote noise (P arithmetic: the live trigger is 1.25% of price paid, under one spread of 1 to 5%) | Same paired test shows no gain over the control. P: 30 lots where the rung fired | **No.** The format has a give-back fraction but no gate field and no spread floor. The gate is the frozen $5 (`replay.py:837-846`). Needs the scaled gate and the spread floor in the replay; the key `long_term_giveback_gate_fraction` exists only after item 14's code | Yes (R4b: -$434 at the $5 gate, -$20 at 5%) |
| **T6** `@ratchet_R` (rule id `long_term@ratchet_r`) | P's words: "R = 20% of price paid. At +10% (+0.5R) move stop to paid + round-trip cost. Then stop = peak rounded down to 0.5R, minus 1.0R, never below break-even. No +15% sale. Flat 15:40". **Frozen reading in this note:** `peak_R = floor((peak - paid) / (0.5 x 0.20 x paid)) x 0.5`; stop = `paid x (1 + 0.20 x (peak_R - 1.0))`, never below `paid` plus the round-trip cost per share | A ratchet of this shape beat a hold in 66,511 breakout trades (+0.082 R against +0.053 R, t 16.4; Krueger, self-published, in-sample, not options) | Paired mean at or below 0; or break-even sales on lots that then ran to +15% cost more than the winners it keeps (P). Against: the +15% target sits below its 1.0R trail, so it gives back a lot on a reversal | **No.** A ratchet is not a rung kind. Needs a new rung or a replay hook | Literature |
| **T7** `@wide_stop_35` | `exit.stop_fraction 0.35`; target, rungs and flatten as the control | Tight stops lose to costs; on a random walk a stop lowers the expected return (A V2a) | -20% beats -35% on paired sessions by more than the spread cost; or most -20% stops keep falling to 15:40 (A M3). **Prior is against the arm:** R1 found a stop of -25% better than -20% in only 1 of 9 sets, and -30% in only 2 of 9. It is registered because A names it | **Yes.** `stop_fraction` bound 0.10 to 0.50 (`config_table.BOUNDS`) | Yes (R1) |
| **T8** `@no_stop` | No stop. Only the 15:40 sale and the event flatten (A V2b) | Loss is capped at 100% anyway; a stop on a random walk only gives up return | -20% beats no stop by more than the spread cost. Also report the worst lot and the worst day beside the mean (R1: worst lot -$365 against -$215; worst day -$640 against -$1,111; 5 lots at -$200 or worse against 4) | **No.** `stop_fraction` has a top of 0.50 and no "none". "No stop" needs a new vocabulary value (a new version, a trial). Until then it cannot be registered | Yes (R1: +$774 over the same-day baseline, 7 of 9 sets, R7 6 of 7) |

Considered and **not** registered: `@giveback` at the $5 gate and `@trendturn` (R4b section 3.2). Their record is -$434 and -$135 to -$325, and both briefs argue against
tight give-backs and more trend rungs. They would only be negative controls and they would use slots. `@vwap_loss`, `@chandelier`, the exit-limit record and the
per-lot peak and dip record (P arms 4 to 7) wait: the slot cap, and P rank them below the arms above.

### 5.3 New rules (N section 5). Each arm keeps its base's own exit. Each is judged against its base's control

| Id | Strategy, control | Exact parameters | Hypothesis | Falsifier and retire rule (N) | Code | Seen data, credence |
|---|---|---|---|---|---|---|
| **T9** ST-DTE3 | `opening_drive`, control `opening_drive@base` | `instrument.dte_min 3`; rest equals the base | A contract that decays 63% a day (2 DTE) loses more than one that decays about 33% (5 DTE). Own ledger: 1-2 DTE won 0 of 9 (-$27.34 a lot); 3-5 DTE won 8 of 42 (-$11.21); Fisher exact two-sided p = 0.322 (recomputed; the digest and N round it to 0.33). **Counter-evidence, same source:** the evidence digest (13 Oct 2026, row c1, local-only) rates the DTE class **NO DIFFERENCE SHOWN**: "ledger and the comment lean against 1-2 DTE, replays lean the other way; none significant". The OPRA replays say 3-7 DTE minus 1-2 DTE is -$7.8 (t -1.05) and -$2.8 (t -0.70), the other sign. The 1-DTE tape figure (-$7.75 against -$0.56 at 6-8 DTE) is cited in code without a sample | The retire lines of section 3. No early retire; it runs in a week of normal fires (N) | **Yes**, no code. Not the dead family "opening_drive on longer contracts" (that starts at 14 DTE) | Seen (the ledger). 7% |
| **T10** ST-DTE3 | `signal_desk:macd_cross`, control `signal_desk_macd_cross@base` | `instrument.dte_min 3`; rest equals the base | Same, with the same counter-evidence (the digest rates it NO DIFFERENCE SHOWN; the OPRA replays lean the other way; ledger p = 0.322). The desk's own tenor floor is already 1 day, so this arm moves the floor from 1 to 3 | Standard | **Yes** | Seen. 7% |
| **T11** LT-COST (a) `lt_spread3` | `long_term`, `long_term@base` | `instrument.max_spread_share 0.03` (live 0.05) | The round trip costs 17.6 bp of TSLA to break even on spread and fees (23.7 bp with decay). A tighter spread cap removes the costliest picks | Retire at once if it fires on fewer than 60% of the control's days (N). Standard | **Yes** | Seen (R1: "spread at most 3%": 8 of 9 sets). 6% |
| **T12** LT-COST (b) `lt_dte21_35` | `long_term`, `long_term@base` | `dte_min 21`, `dte_max 35` | Same cost argument; mid-band expiries | Same | **Yes** | Seen (nearby bands). 6% |
| **T13** LT-COST (c) `lt_dte35_60` | `long_term`, `long_term@base` | `dte_min 35`, `dte_max 60` | Same | Same | **Yes** | Seen (nearby bands). 6% |
| **T14** LT-LATE (a) `lt_cut1330` | `long_term`, `long_term@base` | `entry.window {start_minute 0, end_minute 240}` (no entry after 13:30). `stated_reason` filled | A late entry has little time to reach +15% before the 15:40 sale, and costs more (N). Reasons that exist before the look: item 4's 15:40 sale; F13 (cost) | Standard. **Post hoc:** judged only on sessions after 18 Nov | **Yes** | Seen, post hoc. 5% |
| **T15** LT-LATE (b) `lt_cut1230` | `long_term`, `long_term@base` | `entry.window {0, 180}` (no entry after 12:30) | Same | Same | **Yes** | Seen, post hoc. 5% |
| **T16** LT-IV50 | `long_term`, `long_term@base` | one condition `iv <= 0.50`, no other | High-IV debit trades lose (Beckmeyer et al., Bryzgalova et al.) | The ledger already says "do not add an IV gate" (BUY-14). The arm closes the question with a count. Standard | **Yes** (`iv` is an alive feature) | Seen (13 trips). 3% |
| **T17** GEX-STATE (a) `lt_gex_neg` | `long_term`, `long_term@base` | New feature `gex_total` (sign, from `gex_levels`, with `oi_asof`). Enter only when `gex_total < 0` | Negative dealer gamma gives bigger moves (Barbon et al. 2021; Baltussen et al. 2021) | **Stage 1, no trades:** over the 51 recorded dates compare the mean absolute open-to-close TSLA move on negative-gamma and positive-gamma sessions. Retire before any P&L test if the negative group is not at least 12% larger (N). Check the sign convention for TSLA first; if it cannot be checked, say so | **No.** One new feature (source, grid, test); a new vocabulary version; a trial | Not seen. 3% |
| **T18** GEX-STATE (b) `lt_gex_wall` | `long_term`, `long_term@base` | Skip a call within 0.30% below `call_wall`, a put within 0.30% above `put_wall` | Pinning at the walls limits the move | Same stage 1 | **No** (same feature) | Not seen. 3% |
| **T19** RVOL5 | `opening_drive`, `opening_drive@base` | New feature `rvol5` = volume of bars 09:30-09:34 over the mean of the same bars in the last 14 sessions. Enter only when `rvol5 >= 1.5` | "Stocks in play" (Zarattini, Barbon, Aziz 2024: shares, not options) | Record the feature beside every signal first. About 14% of sessions qualify, so 30 qualifying sessions take about 215 sessions. Retire if fewer than 15 sessions qualify by 30 Jun 2027 (N) | **No.** One new feature. One source for volume per snapshot (two sources once differed by a factor of three) | Not seen. 2% |
| **T20** RVOL5 | `long_term`, `long_term@base` | The same condition | Same | Same | **No** | Not seen. 2% |

"Standard" in the table means the retire lines of section 3. The N brief wrote "arm 1 has 3 trials ... 11 in all". Its own table, counted by rule file, gives 12.
This note counts files.

### 5.4 The rule-file fields, machine-exact

The prose cells above are the reading. This section is what a rule file would hold. **Where they differ, this section governs.** Each object names a seed file in `rules/seed/` and the dotted field paths (`block.field`) set on a copy of it. Every other field of the copy is the seed's own. Everything else in a file is the same for every arm: `schema 1`, `vocabulary 1`, `version 1`, `parent null`, `origin "claude"`, `paper_setting null`, `operator_words null`, `stated_reason` filled, `status_wanted` as the object says. `hypothesis` is the hypothesis of the arm's row.

Rule ids are lower case: the validator refuses a capital (`rule_id` is 1 to 64 characters of `a-z`, `0-9`, `_`, `@`, `-`). So T6 is `long_term@ratchet_r`, not `@ratchet_R`. Every `long_term` arm sets `exit.overnight false` and `exit.max_hold_minutes 370` itself, so it does not depend on what `long_term@base` says on the day (item 4 changes that; section 4).

**5.4a Fields the format accepts today (`validates: true`).** A test, `tests/test_arms_preregistration_note.py`, reads these objects from this file and runs each through `schema.validate_rule` (without the dead-family list, whose file is git-ignored). A change to the vocabulary or to a seed that refuses one fails that test, and this note must then be read again.

```json
[
  {"rule_id":"long_term@overnight","trial":null,"status":"observed","base_file":"long_term@base","set":{"exit.overnight":true,"exit.max_hold_minutes":64800,"exit.rungs":[{"kind":"target","fraction":"base"}]},"validates":true},
  {"rule_id":"long_term@target20","trial":"T1","status":"candidate","base_file":"long_term@base","set":{"exit.overnight":false,"exit.max_hold_minutes":370,"exit.rungs":[{"kind":"target","fraction":0.2}]},"validates":true},
  {"rule_id":"long_term@dte7_21","trial":"T2","status":"candidate","base_file":"long_term@base","set":{"exit.overnight":false,"exit.max_hold_minutes":370,"instrument.dte_min":7,"instrument.dte_max":21},"validates":true},
  {"rule_id":"long_term@wide_stop_35","trial":"T7","status":"candidate","base_file":"long_term@base","set":{"exit.overnight":false,"exit.max_hold_minutes":370,"exit.stop_fraction":0.35},"validates":true},
  {"rule_id":"opening_drive@dte3","trial":"T9","status":"candidate","base_file":"opening_drive@base","set":{"instrument.dte_min":3},"validates":true},
  {"rule_id":"signal_desk_macd_cross@dte3","trial":"T10","status":"candidate","base_file":"signal_desk_macd_cross@base","set":{"instrument.dte_min":3},"validates":true},
  {"rule_id":"long_term@lt_spread3","trial":"T11","status":"candidate","base_file":"long_term@base","set":{"exit.overnight":false,"exit.max_hold_minutes":370,"instrument.max_spread_share":0.03},"validates":true},
  {"rule_id":"long_term@lt_dte21_35","trial":"T12","status":"candidate","base_file":"long_term@base","set":{"exit.overnight":false,"exit.max_hold_minutes":370,"instrument.dte_min":21,"instrument.dte_max":35},"validates":true},
  {"rule_id":"long_term@lt_dte35_60","trial":"T13","status":"candidate","base_file":"long_term@base","set":{"exit.overnight":false,"exit.max_hold_minutes":370,"instrument.dte_min":35,"instrument.dte_max":60},"validates":true},
  {"rule_id":"long_term@lt_cut1330","trial":"T14","status":"candidate","base_file":"long_term@base","set":{"exit.overnight":false,"exit.max_hold_minutes":370,"entry.window":{"start_minute":0,"end_minute":240}},"validates":true},
  {"rule_id":"long_term@lt_cut1230","trial":"T15","status":"candidate","base_file":"long_term@base","set":{"exit.overnight":false,"exit.max_hold_minutes":370,"entry.window":{"start_minute":0,"end_minute":180}},"validates":true},
  {"rule_id":"long_term@lt_iv50","trial":"T16","status":"candidate","base_file":"long_term@base","set":{"exit.overnight":false,"exit.max_hold_minutes":370,"entry.conditions":[{"feature":"iv","op":"<=","value":0.5}]},"validates":true}
]
```

**5.4b Proposed fields (`validates: false`).** The names `ride`, `arm_gain_fraction`, `giveback_fraction`, `floor_gain_fraction`, `confirm_reads`, `confirm_gap_s`, `gate_fraction`, `spread_floor_multiple`, `ratchet`, `r_fraction`, `step_r`, `trail_r`, `floor`, `gex_total`, `wall_gap_pct`, `rvol5` and a `stop_fraction` of `null` are **not in vocabulary 1**; the validator refuses each of these objects, and the same test requires that it does. **The names are proposed; the group that builds each one may choose others. The values are fixed here.** In terms of the live keys of item 14: T4's `giveback_fraction 0.5` and `floor_gain_fraction 0.1` are `long_term_ride_giveback_fraction` and `long_term_ride_floor_fraction`; T3 is the same with 0.4; T5's `gate_fraction 0.05` and `fraction 0.25` are `long_term_giveback_gate_fraction` and `long_term_giveback_fraction`. `gex_total` is the sign of total gamma exposure from `gex_levels`; `wall_gap_pct` is the distance in percent from spot to the call wall for a call and to the put wall for a put; `rvol5` is the volume of the bars 09:30 to 09:34 over the mean of the same bars in the last 14 sessions.

```json
[
  {"rule_id":"long_term@ride_40","trial":"T3","status":"candidate","base_file":"long_term@base","set":{"exit.overnight":false,"exit.max_hold_minutes":370,"exit.rungs":[{"kind":"ride","arm_gain_fraction":0.15,"giveback_fraction":0.4,"floor_gain_fraction":0.1,"confirm_reads":2,"confirm_gap_s":5}]},"validates":false},
  {"rule_id":"long_term@ride_50","trial":"T4","status":"candidate","base_file":"long_term@base","set":{"exit.overnight":false,"exit.max_hold_minutes":370,"exit.rungs":[{"kind":"ride","arm_gain_fraction":0.15,"giveback_fraction":0.5,"floor_gain_fraction":0.1,"confirm_reads":2,"confirm_gap_s":5}]},"validates":false},
  {"rule_id":"long_term@giveback_floor","trial":"T5","status":"candidate","base_file":"long_term@base","set":{"exit.overnight":false,"exit.max_hold_minutes":370,"exit.rungs":[{"kind":"target","fraction":"base"},{"kind":"give_back","fraction":0.25,"gate_fraction":0.05,"spread_floor_multiple":2.5,"confirm_reads":2,"confirm_gap_s":5}]},"validates":false},
  {"rule_id":"long_term@ratchet_r","trial":"T6","status":"candidate","base_file":"long_term@base","set":{"exit.overnight":false,"exit.max_hold_minutes":370,"exit.rungs":[{"kind":"ratchet","r_fraction":0.2,"arm_gain_fraction":0.1,"step_r":0.5,"trail_r":1.0,"floor":"paid_plus_round_trip_cost"}]},"validates":false},
  {"rule_id":"long_term@no_stop","trial":"T8","status":"candidate","base_file":"long_term@base","set":{"exit.overnight":false,"exit.max_hold_minutes":370,"exit.stop_fraction":null},"validates":false},
  {"rule_id":"long_term@lt_gex_neg","trial":"T17","status":"candidate","base_file":"long_term@base","set":{"exit.overnight":false,"exit.max_hold_minutes":370,"entry.conditions":[{"feature":"gex_total","op":"<","value":0.0}]},"validates":false},
  {"rule_id":"long_term@lt_gex_wall","trial":"T18","status":"candidate","base_file":"long_term@base","set":{"exit.overnight":false,"exit.max_hold_minutes":370,"entry.conditions":[{"feature":"wall_gap_pct","op":">=","value":0.3}]},"validates":false},
  {"rule_id":"opening_drive@rvol5","trial":"T19","status":"candidate","base_file":"opening_drive@base","set":{"entry.conditions":[{"feature":"rvol5","op":">=","value":1.5}]},"validates":false},
  {"rule_id":"long_term@rvol5","trial":"T20","status":"candidate","base_file":"long_term@base","set":{"exit.overnight":false,"exit.max_hold_minutes":370,"entry.conditions":[{"feature":"rvol5","op":">=","value":1.5}]},"validates":false}
]
```

T6, in words, with these names: `r_fraction` R = 0.20 of the price paid; once the fresh bid is at `arm_gain_fraction` 0.10 (+0.5 R) the stop moves to the price paid plus the round-trip cost per share; after that `peak_r = floor((peak - paid) / (step_r x r_fraction x paid)) x step_r` and the stop is `paid x (1 + r_fraction x (peak_r - trail_r))`, never below the break-even stop. There is no target rung. T3 to T5: the ride and the give-back act only on a fresh printed bid at or above the price paid, after the stop and before the 15:40 sale, and need `confirm_reads` consecutive fresh reads at least `confirm_gap_s` seconds apart (the loop's replay has one row a cycle, so two consecutive rows stand in).

## 6. The family, and the Holm thresholds

| Count | Value |
|---|---|
| Trials in the family (T1 to T20) | **m = 20** |
| First Holm threshold (smallest raw p that can pass) | 0.05 / 20 = **0.0025**; then 0.05/19 = 0.0026, 0.05/18 = 0.0028, and so on |
| Not in the family | A0 (`observed`, no judgement); the three seed files; the pairs "ride_40 against ride_50" and "any arm against another arm" |
| May be added later, and only then | GEX-STATE (a) and (b) on `opening_drive`, if stage 1 passes: **m = 22**, first threshold 0.00227. Any other arm, as a new trial. Thresholds only get stricter |
| Judgements | At most 14 by any route to 31 Dec 2027 (`gates.JUDGEMENT_CAP`). A look is taken only when the floors are met. A look below 30 closed lots waits and spends no judgement |

The family is fixed over all arms, not only the first seven. Waiting for a slot therefore does not make the test easier.

## 7. Slots and the order they are filled in

The order was fixed before any result. It follows the rank in N and P and then what the format can state today. A result never moves an arm up.

| Order | Arm | Needs |
|---|---|---|
| 1 | T9 ST-DTE3 `opening_drive` | nothing |
| 2 | T10 ST-DTE3 `signal_desk:macd_cross` | nothing |
| 3 | T11 `lt_spread3` | item 4 merged (control) |
| 4 | T1 `long_term@target20` | item 4 merged |
| 5 | T2 `long_term@dte7_21` | item 4 merged |
| 6 | T14 `lt_cut1330` | item 4 merged |
| 7 | T7 `@wide_stop_35` | item 4 merged |
| then, as the code is merged and reviewed | T3, T4 (ride), T5, T6, T8, then T12, T13, T15, T16, then T17 to T20 | section 8 |

At most 7 candidates run at once. Take away one slot for each seed file the operator registers. A slot frees only when an arm is retired or stopped. The next arm in the order takes it.
An arm that needs code takes the next free slot after its code is merged and reviewed.

## 8. What needs code (none of it tonight, none of it by this note)

| Code | Arms | Where |
|---|---|---|
| Item 4's two learning-loop changes | A0 and every `overnight false` arm | `bases.py` follows the key; `interpret.long_term_profile_for` reads `exit.overnight` |
| A ride rung | T3, T4 | `research/replay.py`, `interpret.py` (after item 14 builds the live rung) |
| A scaled give-back gate and a spread floor | T5 | `research/replay.py:837-846` and the new key |
| A ratchet | T6 | a new rung kind (new vocabulary version) |
| "No stop" | T8 | `stop_fraction` allows "none" (new vocabulary version) |
| `target_dte` (to match the study) | T2 | optional; the arm runs without it, with its caveat |
| An always-valid p-value | every arm, to be called SUPPORTED | `rules/stats.py`, reviewed |
| `gex_total`, `rvol5` | T17 to T20 | new features; each is a trial and a new vocabulary version |

Each new field or rung is a code task with its own test and a reviewer. None is added in market hours (N, section 7, rule 7).

## 9. What this note does not claim

* **No edge.** N puts the best credence of any arm at 7% (an opinion). Published intraday edges are 2 to 6 basis points a day gross; `long_term` needs about 18 to 24 basis points of TSLA to break even.
  Both exit briefs find no study of exits for long single-leg options held intraday. The arms exist to measure, not because a gain is expected.
* **No arm is supported by the 14 lots, or by the 20 replay days.** Those are seen data (section 2).
* **A pre-registration makes a later result readable. It does not make an arm better.** The time on it is this machine's word; the commit that adds this note is its record.
* The loop's judgement of promotion (S6, `approve`, decisions P5 and P27) is unchanged. An arm that is UNDECIDED or SUPPORTED here is not applied anywhere.
* This note does not buy data, does not call a network service, and does not touch a live setting.
* **The Holm family here does not bind S6** (0.05/14 = 0.00357 per judgement, the loop's own level). See section 3.
* **The briefs it cites are not in this commit** (section 0 of the header gives their hashes). Two of them are not even tracked: P, A and N are untracked in the main checkout; R1 and R4b are git-ignored.
* **The +$5 line is per session and is looser per trip than N's line** (section 3).
