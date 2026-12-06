# Pre-registration: four shadow arms of `long_term`, read against the unchanged `long_term` (24 Nov 2026)

Written Tue 24 Nov 2026, from 04:00 ET (the clock was read with `date`). Branch `ll/p24-reg-prep`. The git commit time of each version of this file is its time stamp. No arm has run. No result of any arm was read as a test.
**State of this note: PREPARED, NOT PINNED.** Every hash field of the block in section 6 reads `PLACEHOLDER`, because the registered rule hash covers the whole frozen configuration and two builds that add `DEFAULTS` keys (the `long_term` profit floor and the SPY and QQQ lane) had not joined when this was written. The pin step (section 11) replaces the placeholders, flips this line to PINNED, and the seal follows it. Until then the note is a draft that registers nothing.
**Amended Thu 26 Nov 2026 (LONG-TERM-STOP-10; when this was written the note was a draft with nothing pinned, as its state line says, so no seal moved and the sealed hashes below were recomputed).** On Thu 26 Nov 2026 at 20:40:38 ET the operator answered "10%" to the bot's question whether to move the `long_term` stop to 10% or to keep 15% until the Fri 27 Nov close (CLAUDE.md, the LONG-TERM-STOP-10 amendment inside the LONG-TERM entry). From the restart that loads the settings row for the Fri 27 Nov open the live stop is 10%, so the control `long_term@base` and the seeds that copy it now say a stop of 10% (they said 15% from 24 to 26 Nov), and `long_term@stop20` reads 10% against 20%. **K stays 4** (no arm is added or dropped). What moved in this note: the stop in sections 2, 3 and 7, the seven sealed seed hashes and the five `blocks_sha256` of the block in section 6 (recomputed; `registered.*.rule_hash` is still `PLACEHOLDER`, written by the pin step). What did not move, and is kept as the record of 24 Nov: the quotations of section 1, the power paragraph's three session differences (they describe a stop of 15% against 20%, not 10% against 20%), the simulations and the dates. A hindsight replay of 31 lots of 19 to 25 Nov (before fees; insufficient by construction) puts a stop of 10% behind one of 20% by $245 without the profit floor and by $270 with it, and ahead of one of 15% by $55 without the floor and behind it by $45 with it. Nothing is registered, and the pin step must run again before any registration (section 11): the freeze moved by the `long_term_stop_fraction` row.
This note **registers nothing**: the operator registers each file with `python scripts/rule_loop.py register FILE`, in one sitting, after the pin step. It changes no setting and no order. No profit is promised. Every credence is an opinion (kind S).

It follows the research brief of 24 Nov 2026 ("Install the nightly loop, register the nine controls and the first family of arms", brief B-REG) and, for the profit floor, the brief "`long_term` profit floor". Both are git-ignored and local.
Their sha256 at the time of writing (a reader of this commit alone cannot open them):

| Source | sha256 |
|---|---|
| `docs/audit/research/register-controls-and-first-family-2026-11-24.md` (brief B-REG) | `2eeeff218a393a326428b9aa02cb0cdd081e423a27db682665599b0acb8b1835` |
| `docs/audit/research/long-term-profit-floor-2026-11-24.md` (the profit floor) | `8f9bbcdfb4a36b30aadfca1820a3e97f3703d2c617d70a2b90841920f79376e1` |

The opening-drive family (K = 2) has its own note, `docs/research/opening-drive-arms-preregistration-2026-11-22.md`, and is read apart. Both families are registered in the same sitting under the same freeze (section 3).

## 1. The words, and the readings

The operator's words (Eastern time). Those of 24 Nov were copied from the session transcript on 24 Nov 2026; the first one is of 23 Nov 2026.

- 23 Nov 13:50:17 ET: "Second thing is that so we have the loss percentage of 20%, right? We have to get down to 10%. And the profit will be same 15%."
- 24 Nov 02:58:33 ET: "So I want to go with the 10% stop loss. And let's try it for this week of 10% stop loss, and later what all rules we are changing. For the strategies, what all we are adding or updating. Can you give me an overview?"
- 24 Nov 03:01:29 ET: "Just tell me all the things that you are planning to apply and how will that affect the application. Just give me all those here. So that once I give approval, then you can start implementing."
- 24 Nov 03:04:26 ET: "Maybe let's have the stop loss of 15%, not 20%. And one more thing, I asked you depending upon the yesterday's trades it was not working right. I asked what all enhancement the rules or strategies will be doing. I'm good with what all you suggested. I want to know about those as well. And can you add these to the build plan? Friday 20, that particular file. Build plan 2026 11:20 evening build file."
- 24 Nov 03:13:23 ET: "So I'm sleeping right now. Once you're done with, I want these rules to be added. by tomorrow morning open. So I think some agents are researching, I'm not sure, what they're currently doing. What I want to do is I want you to complete everything. First thing is fixing these rules in these are main thing, because it used to traits, right? So, and the 15% rule for the stopping, that is other rule, and this need to be done by morning. Before that, this is one thing. And I want you to iterate on all the rules, and everything whatever you're thinking, make sure you're 100% sure that there are no gaps or anything. Look for all the dependencies, gaps, make sure you're 100% sure that this will work before you start implementing. You understand, right? Say yes or no. I'll sleep."

**What the bot had said to him before and after, from the same transcript (a promise of the bot decides the reading).** At 02:56:04 ET its summary of the research listed, under "Step 3: shadow tests, one change each, measured against today's rule", among others "Trend must agree", "One lot at a time", "Skip expensive options" and "Market agrees". At 03:02:18 ET, after his 03:01:29 request, it sent "everything I plan to apply": its item 2 was the install of the nightly loop ("your action: two commands I give you"); its item 3 was "register the comparison rules": "The current rule of each strategy (the controls). The opening drive's ADX and fade tests. For `long_term`: a 20%-stop copy, to judge your 10% choice; the shorter-expiry rule (14 to 21 days); and the rule that rides past +15% with a floor", and it said "Ready by 09:30 today: item 1 (the 10% stop), items 3 and 4, and item 2 once you run the two commands." His 03:04:26 ET words answered that message. At 03:14:49 ET, after his 03:13:23 ET message, it wrote: "As shadow tests (practice trades only, no paper change): one lot at a time, a pause after a stop, trend must agree, market must agree, skip expensive options, the 20% comparison, 14 to 21-day contracts, ride with a floor, `macd_rsi`'s default lines, and the opening drive's ADX and fade tests ... That's what I suggested and you approved. I'll register them right after the restart so today's session counts." It also said: "the two commands to install the nightly loop" would be ready when he woke.

**Readings, said plainly.** (1) "I'm good with what all you suggested" (03:04:26 ET) is read as his yes to the list of the 03:02:18 ET message (the controls, the two opening-drive tests, the 20%-stop copy, the 14 to 21 day rule, the ride with a floor) and to the shadow tests of the 02:56:04 ET summary. The bot's 03:10:02 ET table repeated those tests (its `long_term` rows: the 20%-stop copy, one lot at a time, the ride with a floor, the 14 to 21 day expiry, trend must agree, skip expensive options, market must agree, the stop judged on the mid price), and his 03:13:23 ET words ("I want these rules to be added by tomorrow morning open") came after that table. He wrote neither "register" nor a rule name. That is a reading, not his sentence. **`long_term@one_lot` ("one lot at a time") is KEPT and K stays 4: the coordinator's decision of 24 Nov 2026, on this reading.** It is in the 02:56:04 ET summary that he approved at 03:04:26 ET with "I'm good with what all you suggested", and in the 03:10:02 ET table that his 03:13:23 ET message followed. It is NOT in item 3 of the 03:02:18 ET message: this note records that the evidence for `@one_lot` is that reading and no more. The `macd_rsi` default lines are in the recap too and are left out of this family (section 8).
(2) **When.** The bot's recap promised: "I'll register them right after the restart so today's session counts" (the restart between 08:30 and 09:15 ET). His 03:13:23 ET words ("I want these rules to be added by tomorrow morning open") are read as asking for the rules of that list by the open of Tue 24 Nov, 09:30 ET. That is a reading, and it does not lift a gate: the same message asks for no gaps and for 100% sureness before anything is built. So the first counted session is Tue 24 Nov only if the last of the fifteen files is registered before 09:30 ET; otherwise Wed 25 Nov (section 4). This note does not decide which: the pin step, which cannot run before the last build that adds a `DEFAULTS` key has joined, shows how much time is left.
(3) "this week" is read as Tue 24, Wed 25 and Fri 27 Nov (Thu 26 is closed; Fri closes 13:00). The stop is a settings row (15% from 24 to 26 Nov, 10% from his answer of 26 Nov 20:40:38 ET: CLAUDE.md, LONG-TERM-STOP-15 and LONG-TERM-STOP-10) that he decides to keep or revert after the Fri 27 Nov close. **The control is the strategy as frozen at the sitting: 10%.** A later return of the live row to 15% or 20% does not move the control: a registered rule keeps its freeze.
(4) He has **not** decided: a comparator for the two `macd_rsi` arms (left out, section 8), the retirement of the eight arms registered on 19 Nov, or any exit arm beyond the two of section 3. This note needs none of those words.
(5) Shadow only. Nothing here reaches an order, a setting or paper.

## 2. The question

Does one change to the live `long_term` rule make more money per judged session than the unchanged rule, in forward sessions, on the loop's own replay?

The replay is not the live strategy. It fills immediately at the recorded bid and ask (no entry read, no re-send, no cancelled order, no held read, no Sell lane), it trades a virtual float of $5,000 where the live float is $2,000 (R21's $2,000 envelope and R22 act in the replay), and it exits with its own ladder. The arms and the control share all of that, so the difference is fair. The level is not the live level. R7 is not enforced for `long_term` in the replay, as live (paper, `paper_friction_budget_enabled` false, `long_term_mode` act, read from each rule's own frozen config; REPLAY-R7, 24 Nov 2026); the replay does not model the 10-minute last-entry buffer. Never pool the loop's lots with the live lots.

**The control has no profit floor, and it is not the whole live exit.** Since the build of 24 Nov the live strategy also sells a lot that was armed at +10% at the first later fresh printed bid at or under its price paid plus `long_term_profit_floor_level` (the built-in level 0.0 is the price paid itself; the settings row of 25 Nov 2026 sets 0.05) (`long_term_profit_floor`). The rule format has no such rung (a new vocabulary version would be needed) and the replay keeps no floor memory: the floor rung runs only when the engine passes `decide` the lot's best bid, the replay passes none, and the design of the profit-floor build also turns the flag off in `interpret.long_term_profile_for`. So `long_term@base` is the live strategy **without** the profit floor, and each arm is read against that control. **The loop does not test the floor.** *Added Fri 27 Nov 2026 (LONG-TERM-STOP-2READINGS):* from the restart that loads the build of the two Monday rules the live stop also waits for a SECOND fresh reading at or under the line (or sells at once at 15%), a memory the replay does not keep (`decide` gets `stop_memory` False there), so the control and every arm sell at the FIRST fresh reading; the control is therefore the live strategy without the profit floor AND without the second reading. The entry cut-off of the same build (no `long_term` buy before the open plus 20 minutes) is replayed when the rule's frozen configuration holds the key. `rule_loop.py validate` does not refuse the control for it (the control's blocks are derived from named settings only, and `tests/test_long_term_arms_preregistration.py` proves it with the three floor keys added to `DEFAULTS`). The honest options are: this one, labelled; or a vocabulary version with a floor rung, a second control version and a new family (a later control version ends the replay of this control, section 3).

**What that does to the `@stop20` question.** The lots that decide a tighter stop (15% or 10%) against 20% are the ones that rise to about +10% to +12% and then fall to the stop: on 23 Nov the 11 Dec 420C and 415C reached best bids of +10.3% and +11.6% (cycle grain; +11.0% and +12.2% on the 5 s ticks) and were stopped at the -20% line (the profit-floor brief, a hindsight replay before fees, not re-run by the author of this note). The live floor (arm +10%, sell at the first fresh printed bid at or under the price paid plus `long_term_profit_floor_level`) sells exactly such lots at about that level, before any stop. So the replay of `@stop20` against the control measures the stop on a path that the live strategy no longer has, and a pass or a fail of that arm may not transfer to the live strategy once the floor is on. The same caution holds for the other three arms, but the stop is the one most exposed.

## 3. The family, and one freeze

| Id | What it changes (one field against `long_term@base`) | Field | State |
|---|---|---|---|
| `long_term@base` | Nothing. The control (not a trial): the strategy as frozen, stop 10% (15% from 24 to 26 Nov) | none | seed file, not registered |
| `long_term@stop20` | The stop is 20% (the live value until 24 Nov), against the control's 10% | `exit.stop_fraction` | seed file, not registered |
| `long_term@one_lot` | At most ONE lot open at a time (the control: five) | `risk.max_open_lots` | seed file, not registered |
| `long_term@floor_ride` | A floor (sell at +8% after +12%) and a ride (no sale at +15%; sell at +10% or on a 5-minute turn): vocabulary 2 | `exit.rungs` | seed file, not registered |
| `long_term@dte21` | Expiries of 14 to 21 days, not 14 to 90 | `instrument.dte_max` | seed file, not registered |

**K = 4** (the four arms). A fifth arm is a **new pre-registration with a new trial**. The five unregistered `long_term` seeds (`@stop25`, `@target20`, `@overnight`, `@trendhold`, `@one_a_day`) are outside this family.
The family holds exactly **two exit arms** (`@stop20`, `@floor_ride`). The research ledger's own text for the dead family `exit_tuning_on_current_entries` allows "at most two exit arms, only on an entry that passed Half B". `long_term` has not passed Half B (no `long_term` rule has a measured edge). Both exit arms are accepted on his words of 03:04:26 ET and this note says plainly that they stand outside the ledger's own condition, as the note of 21 Nov did for `@stop25` and `@floor_ride`.

**Which pre-registration governs `@dte21` and `@floor_ride`.** The 21 Nov addendum (`docs/research/arms-preregistration-2026-11-21.md`) pre-registered `@stop25`, `@dte21` and `@floor_ride` under "m = 23" (a first Holm threshold of 0.05 / 23 = 0.00217). **None of its files was ever registered.** The `@dte21` and `@floor_ride` files of this note are NEW VERSIONS of those ideas: they say a stop of 10% (15% before 26 Nov), so each has a new rule hash, and each is a NEW TRIAL (the trial count counts it). They are judged under THIS note only: K = 4, Holm over the four arms at each of two looks at 0.025 (the smallest p must be at most 0.025 / 4 = 0.00625), and the pass rule of section 5a. The 21 Nov m = 23 was, in its own words, "a convention for the labels of these notes" that does not set the loop's level; it is not used here. `@stop25` stays unregistered and is judged nowhere. Where this note and the 21 Nov addendum differ for these two arms, this note governs; the 21 Nov addendum governed the old versions (stop 20%), which are not registered.

**One freeze, one sitting.** The sitting registers fifteen files under ONE frozen configuration: the nine controls first (`long_term@base`, `opening_drive@base`, `macd_rsi@base`, the six `signal_desk_*@base` streams), then the two opening-drive arms and the four arms above. The pairs of this note read `long_term@base` against its arms; the pairs of the opening-drive note read `opening_drive@base`. The seven other controls have no arm in this sitting: they give the loop's record of the unchanged shadow strategies, and they leave first if replay time proves too long (a `retired` line, not a deletion).
Registering the fifteen files makes the trial count 100 (94 at the time of the brief: `trials.json` 86 and the loop's 8; the nine controls add none; the six arms add six; version 2 of `opening_drive@inverse` is one of the six). The observed slots go from 8 of 20 to 13 of 20 (version 2 of `opening_drive@inverse` takes the slot of version 1). The candidate slots stay at 0 of 7.
**Before registering, run the check** (`python scripts/registration_pin_step.py --data-dir ~/.trading-bot check`, from `env -i`). It compares the live freeze with the fixture key by key and every hash with every pin the repository holds. A settings change, a new `DEFAULTS` key or a `TBOT_*` variable between the pin step and the last `register` moves every hash: stop, and run the pin step again (section 11).
**A later control version ends this family's pairing.** The loop replays only the newest version of a rule id. A second family that needs another freeze needs a new version of `long_term@base`, and from that session the old control is no longer replayed. Say it before registering a second family.
**No correction across families.** Each family has its own Holm over K and its own two looks at 0.025. Under a global null the chance that at least one arm of the two families crosses is up to about 0.085 (1 - 0.957 x 0.956); with the eight watched arms of 19 Nov as a third family, about 0.12. This note does not correct for it.
**Slots and the loop's own gates.** The seven forward slots go to the rules in order (`gates.slot_order`): the operator's rules, then watched rules with 30 exposure sessions of record, then every other rule by registration date. The eight arms of 19 Nov are older, so seven of them take the seven slots on the first night and **none of the new arms gets one** until a slot is freed. The loop's S5 retire and S6 judgement then do not apply to the new arms. This does not matter for the pre-registered paired reading: it reads `session_result` rows, which exist for every active rule. It means the kill rules of section 5b are the note's own, not the loop's.

## 4. Sample and unit

- **Start.** The first session that opens after the last of the fifteen files is registered. A rule registered after the open is not in that session. If the last file is registered after the Tue 24 Nov open (09:30 ET), the first paired session is **Wed 25 Nov 2026**. It is Tue 24 Nov only if every file is registered before 09:30 ET: the bot promised him that at 03:14:49 ET (section 1), and the brief B-REG advised against rushing a gate for one session (its question Q-T1: "A rushed gate is worse than one session"). The choice is the coordinator's. No earlier session is used. A session is replayed only when it is final: at 06:15 ET of the next trading day and after a bot restart that follows its close, so Wed 25 Nov is replayed on Fri 27 Nov (Thu 26 is closed). 19 to 23 Nov are in-sample (section 7).
- **Unit: a paired judged session.** `session_result.judged = 1` for the arm AND for `long_term@base`, in the loop's judging tier (`webull_chain`), on the same `session_date`, on the newest version of each rule. A session that is not judged for both is out for both. A degraded session is not judged. The net of the first judged session after a degraded one includes the carried net of the loop's D5 rule; `modelled_net` and `stale_marks` are not read, so a session whose net is mostly modelled counts in full. Tiers are never blended.
- **Net of a session.** `session_result.net`. **A judged session where the rule opened no lot and carried nothing counts as 0.00 for that rule.** An arm may skip a day that the control traded (`@one_lot` and `@dte21` often will); dropping that session would hide the arm's cost. A judged session with a lot or a carry and no stored net is unknown: it is left out and counted, not zero.

## 5. The statistic

- `D_t` = net of the arm minus net of `long_term@base`, on paired session `t`.
- p = the one-sided p that mean(`D_t`) is above zero from the loop's own `tbot.shadow_learning.rules.stats.decision_p`, 20,000 resamples: the studentised bootstrap-t p, and the larger of it and the moving-block p when the lag-1 autocorrelation is above 0.1 in size.
- **Seed** = the first **4** bytes (big endian) of SHA-256 of `"lt-arms-v1|"` plus the arm's registered rule hash plus `"|"` plus the look (30 or 60). There is no other seed: a reader that has no hash has no p.
- **Holm** over the family at each look: K = 4. An arm with no p stays in the family as a p of 1, so the size never falls.

## 5a. The pass rule: exactly two looks

The rule is read at **exactly two looks, the 30th and the 60th paired judged session**, and at no other time. Each look reads the FIRST 30 (or 60) paired sessions, so a later session cannot change a look. **The level is 0.025 at each look** (Holm over the K arms at that look: the smallest p must be at most 0.025 / 4 = 0.00625), so the two looks together keep the family error under 0.05. A simulation under the null (40,000 series of four arms, iid normal paired differences, the one-sided t of the first 30 and of the first 60 sessions; `tests/test_long_term_arms_preregistration.py`, seed 20261124) gives about 0.025 at the first look, about 0.025 at the second and **about 0.044 for the two looks together**, against **about 0.087** if the rule were read every night from the 30th to the 60th session at the same level (0.025 for a look, Holm over four), and **about 0.15** if it were read every night at 0.05.
Under 30 paired sessions every figure reads "insufficient". At the 30th session the verdict of look 1 is read. **Between the looks (31 to 59 paired sessions) the look-1 figures are printed and "between looks: not judged".** After the 60th session the later sessions are not read for a verdict.

A pass at a look needs all five:

1. At least 30 paired judged sessions and at least 30 closed lots of the arm in them.
2. The Holm-adjusted p is at most 0.025 at this look.
3. The arm's own mean net per judged session is above 0. An arm that loses less than the control but still loses is "not shown".
4. The mean of the loop's `paired_s` and the mean of `paired_r` (the matched random arms S and R, `session_result.paired_json`) are both above 0.
5. Leave-one-session-out: mean(`D_t`) is still above 0 when the best single session is removed.

A pass at look 1 or at look 2 is a pass. It is a hypothesis of kind S. It changes nothing live. The next step is a second look on a new sample, and any change to the live strategy or to paper is his decision, with a dated entry. The 16 Oct rule (credence 70% with proof) is not met by any arm here.

## 5b. The kill rules

- (a) At the 30th paired session (the first 30 are read): mean(`D_t`) at or below 0, or the arm's own mean net at or below 0. Stop reading the arm. Write "not shown".
- (b) The loop's S5 retire (when the arm holds a slot). Read at any night.
- (c) **Judged at the looks only, from the state at that look.** No pass at look 1 and no pass at look 2: stop at the 60th paired session. An arm that passed at look 1 is not stopped for "no pass".
- (d) Fewer than 15 lots in the first 60 paired sessions: inactive.

## 6. What stays fixed

The files, K, the looks, the level, the 0.00 rule, the leave-one-out rule, the identity pins and the sample start. Changing one after the first paired session is a new pre-registration with a new trial.
**The reader prints the version and the rule hash it read, compares them with the pins below and refuses a mismatch.** That reader is **not built by this preparation** (section 8): it is the family form of `tbot.research.od_arms`, and it must read its pins from the block below. **It must be built and tested before the first look, the 30th paired judged session: Fri 8 Jan 2027 (Thu 7 Jan 2027 if Tue 24 Nov counts), read on the next trading day.** Until it exists, the statistic, the seed rule, Holm over four, the leave-one-out test and the means of the matched random arms are sealed with no code that computes them; a mistake found in them after the registration costs a new pre-registration and a new trial (the opening-drive family found a design error of its own, a family error of about 14 percent, only because its reader and its simulation existed).

**The seal.** The files named under `sealed` below are fixed by their sha256, and by a commit: `tests/test_long_term_arms_preregistration.py` holds the commit that made them final and fails when any sealed file differs from its version in that commit. Until the pin step the block reads `"pin_status": "PLACEHOLDER"` and the seal commit is not set; after it, a block with a placeholder left in it, or a seal that is not set, fails the build.
`registered` holds the rule hash the tool computes for each file under the freeze of the sitting (the fixture `tests/fixtures/od_arms_freeze_2026_11_22.json` is that freeze: the file name keeps the date of its first version, and holds the freeze of the registration sitting once the pin step has run), and the hash of each rule's blocks, which does not depend on the freeze and is final now.
The hashes of the eight controls other than `long_term@base` (`opening_drive@base`, which the opening-drive note also pins, `macd_rsi@base` and the six `signal_desk_*@base` streams) and of the two opening-drive arms are in the pin file `docs/research/registration-pins-2026-11-24.txt` (one line `rule_id hash file` for each of the fifteen files, in registration order), whose sha256 is sealed here.

```json
{
  "control": "long_term@base",
  "arms": [
    "long_term@stop20",
    "long_term@one_lot",
    "long_term@floor_ride",
    "long_term@dte21"
  ],
  "family_k": 4,
  "tier": "webull_chain",
  "looks": [
    30,
    60
  ],
  "look_alpha": 0.025,
  "min_arm_lots": 30,
  "resamples": 20000,
  "seed_prefix": "lt-arms-v1|",
  "seed_bytes": 4,
  "inactive_lots": 15,
  "freeze_fixture": "tests/fixtures/od_arms_freeze_2026_11_22.json",
  "pin_file": "docs/research/registration-pins-2026-11-24.txt",
  "pin_status": "PLACEHOLDER",
  "sealed": {
    "docs/research/registration-pins-2026-11-24.txt": "PLACEHOLDER",
    "rules/seed/long_term@base.json": "7725f89015f26dd1e1eddf8cb9ea34d4b8f68dc61ffc40236adba3eb50daf4f3",
    "rules/seed/long_term@dte21.json": "98bc0df72a57fb6d832c6a357b606c136562f81088791170dafb5e9016f0ca82",
    "rules/seed/long_term@floor_ride.json": "8d042816820b98614182393d63822dd87a8c21275d0315a5d8e6a5ad61c8be76",
    "rules/seed/long_term@one_lot.json": "55ce189c2f1cafc0e170cbbd06ba2839da9e533e84fc77fa385ee607ba3fe4e8",
    "rules/seed/long_term@stop20.json": "8422491a444bdbba328f1b40908acf3ec66606e0f2ff604d0c13c3669dfee57a",
    "rules/seed/macd_rsi@base.json": "8e5b1e033e3b0753f2daac86c7a92db5aac28e251572d747ebf77c5abb97bb0b",
    "rules/seed/signal_desk_macd_cross@base.json": "b97af1e1aaaa276c200ba58dc19caf0fad8a14277629f5b31638b52e3a0975ed",
    "rules/seed/signal_desk_macd_cross_inverted@base.json": "a8ad3e2d0d0bb5a831e03961e96fa607db893c70c80b56bc7b5e24689d03dcb5",
    "rules/seed/signal_desk_mean_reversion@base.json": "c10200ad7c8cb03b4f2d388fe00173b20bb36bd5559238475eb05b491b19ba68",
    "rules/seed/signal_desk_mean_reversion_inverted@base.json": "cf31ad539ed932f266626cc0a94081e7feb94de3e455f7effe8fd89c9375a50d",
    "rules/seed/signal_desk_momentum@base.json": "ba1d647ccd23b2a1d65e419c76a40210b7d553920a52ecb42e3c361453584b02",
    "rules/seed/signal_desk_momentum_inverted@base.json": "dd1fda4300c20a78e0bee0effa0b33e76a5d95b5b1827f64bc43f0890afa4f08",
    "tests/fixtures/od_arms_freeze_2026_11_22.json": "PLACEHOLDER"
  },
  "registered": {
    "long_term@base": {
      "version": 1,
      "rule_hash": "PLACEHOLDER",
      "blocks_sha256": "ae7e4cf74b693cd12549a8e6fd0d9e191419ffe4029a78090f527cd920c32159"
    },
    "long_term@stop20": {
      "version": 1,
      "rule_hash": "PLACEHOLDER",
      "blocks_sha256": "8d94ed5d4524a6127ef5d2daf105d5f2e4cd2912f32c90b860fc548607ff843c"
    },
    "long_term@one_lot": {
      "version": 1,
      "rule_hash": "PLACEHOLDER",
      "blocks_sha256": "4b0e68704268635317717f2e318a3c83aaba87f35fac1c15eb42aabe7599851b"
    },
    "long_term@floor_ride": {
      "version": 1,
      "rule_hash": "PLACEHOLDER",
      "blocks_sha256": "3ce52f9fe3d02caf3f2e42d71a4b89388ecf39724aea9f49c28dad9740c5b7d5"
    },
    "long_term@dte21": {
      "version": 1,
      "rule_hash": "PLACEHOLDER",
      "blocks_sha256": "7dd8e7defbf0dde9ae003a89e8ee563f5c9be6265092701b50e549276a65fb0b"
    }
  }
}
```

## 7. The arms, said plainly

- **`long_term@stop20`.** The stop of 20% against the control's 10% (it was 15% until 26 Nov). It is the counterfactual of the live stop: the operator set 15% for one week on 24 Nov, answered 10% on 26 Nov, and decides after the Fri 27 Nov close. Dead family `exit_tuning_on_current_entries`, allowed on his words of 03:04:26 ET, not on a finding. **Seen data, in-sample, n = 3 sessions (not re-run by the author of this note):** the independent replay of 24 Nov on recorded fresh bids put the 15% stop behind the 20% stop by $380 on the 18 same-day lots of 19 to 23 Nov (CLAUDE.md, LONG-TERM-STOP-15); the brief B-REG counted $285 on 19 lots by another method; the 18 Nov 20-day replay (mostly the overnight era) had 15% ahead by $77 with a flipping sign. These are hindsight replays of one bid a cycle, before fees. None is a finding. They compare 15% with 20%; for 10% against 20% the replay of 26 Nov (31 lots of 19 to 25 Nov) gives -$245 without the profit floor and -$270 with it. **The control has no profit floor (section 2):** the lots that decide this arm are the ones that peak at +10% to +12% and then stop, and the live floor takes those out of the stop's reach, so this arm measures the stop on a path the live strategy no longer has.
- **`long_term@one_lot`.** At most one lot at a time. A concentration test: on 23 Nov the second and the third lot were one signal bought seven minutes apart (the day review). **Seen data, in-sample:** a first-come one-lot rule would have skipped 5 of 19 lots of 19 to 23 Nov whose real net was +$117 (the brief B-REG), so the three sessions give no support. In no dead family.
- **`long_term@floor_ride`.** Vocabulary 2: a floor and a ride beside the +15% target (profile `g1`). **Seen data, post hoc and in-sample:** built after reading the tables of the 18 Nov brief: behind by $18 to $40 a session on 21 ordinary days and ahead by $800 to $1,400 on the one trend day. Dead family `exit_tuning_on_current_entries`. **Not the live profit floor.** The live floor (arm +10%, sell at the first fresh printed bid at or under the price paid plus `long_term_profit_floor_level`, reason `long_term_profit_floor`) is a different rule with a different name; this arm's floor is a profit sale at +8% after +12% (`long_term_floor` in the loop). The names differ on purpose.
- **`long_term@dte21`.** A 14 to 21 day expiry window, not "target 21": the format has no target-days field, so the picker takes the longest expiry inside the window. **Seen data, in-sample:** replays of target 21, target 14 and max DTE 21 were negative on all three days. The stated benefit (fewer cancelled entry orders) **cannot be tested here**: the replay assumes immediate fills. The arm tests the window only.

**Power, said plainly.** Take `@stop20`, the arm with the clearest expected difference (its three session differences below are those of 15% against 20%, written on 24 Nov, and are kept as the record: the arm now reads 10% against 20%, whose spread is not known): the three session differences of the brief are +$155, +$275 and -$145 (mean +$95, sd about $216). With 30 sessions the smallest true mean difference that a test at this level can show is about $98 a session, and at look 1 the Holm level for K = 4 needs t of about 2.6. So look 1 is more likely "not shown" even if the effect is real; look 2 (60 sessions) can show it. The spread of the other three arms is unknown: no arm has run. All of this rests on three sessions of one regime.

## 8. What is not built, and what is left out

| Item | Why |
|---|---|
| The reader of this family (the family form of `tbot.research.od_arms`, with a script) | Not in the preparation. It must be built and tested before the first look: the 30th paired judged session, Fri 8 Jan 2027 (Thu 7 Jan if Tue 24 Nov counts). Without it no pass can be read, and the sealed statistic has never been run |
| `macd_rsi` arms at the default RSI lines (30 and 70) | Against a control that follows the lenient shadow rows, "the default lines" are six settings, and four of them are in the freeze, not in a rule file. The only expressible form removes one side as a side effect, so the paired net mixes sides. A side-matched comparator must be pre-registered first. The `macd_rsi@base` control is registered, so the record exists. The daily review's splits S2 and S3 already read the same question on the recorded bars |
| Trend must agree, market must agree, skip expensive options, a pause after a stop, the stop judged on the mid (the other shadow tests of the 03:10:02 ET table and the 03:14:49 ET recap) | Not in this family. Some need rule features the vocabulary does not have (brief B-VOC, vocabulary 4) or data the loop does not read (a market-wide reading such as QQQ, IV against the time of day, the mid price for a stop). Each is a new pre-registration with its own trial and, if the freeze moves, its own control version, which ends this family's pairing (section 3). They are not lost: they wait for their builds |
| A profit-floor arm | The vocabulary has no floor rung and the replay keeps no floor memory (section 2). A code task with a new control version |
| `@stop25`, `@target20`, `@overnight`, `@trendhold`, `@one_a_day` | The family holds two exit arms already; the others were seeded earlier and stay unregistered |
| A puts-only or calls-only `long_term` arm | Not decided by him |
| Retiring the eight arms of 19 Nov | His call. They take the seven forward slots and have no control at their freeze |

## 9. Time to a verdict

About six lots a session. The pass rule counts sessions. If every session is judged and the last file is registered after the open of Tue 24 Nov, the first paired session is Wed 25 Nov, the 30th paired session is **Fri 8 Jan 2027** (read Mon 11 Jan, after the bot restarts) and the 60th is **Tue 23 Feb 2027** (read Wed 24 Feb). If every file were registered before 09:30 ET on Tue 24 Nov: Thu 7 Jan and Mon 22 Feb. Each degraded session adds a day. Early closes: Fri 27 Nov and Thu 24 Dec. Without the nightly loop the clock does not start.

## 10. What this note does not claim

- **No edge.** No credence is stated for any arm: none exists that rests on more than the three sessions of section 7. None is near the 70% rule of 16 Oct.
- That the replay is the live strategy, or that the control is the whole live exit (it has no profit floor, section 2).
- That 30 sessions is enough. It is the floor, not a proof.
- That the statistic is tested: no code computes it yet (section 6).
- That a result of an arm transfers to the live strategy: the control has no profit floor (section 2).
- That the loop will judge most sessions, or how long a session takes to replay. The loop has never run; its coverage and its replay time are unmeasured.
- That the three sessions of seen data say anything about the arms: they are in-sample and one regime.
- That the pins of section 6 will equal what `register` prints: they hold only under the freeze of the pin step, and only until the next settings change.
- That the two git-ignored sources named above can be opened from a fresh clone.
- That his words of 03:04:26 ET cover each file: the note reads them (section 1) and does not claim that he named any.

## 11. Addendum slot: the pin step of the registration sitting

Not yet written. This section is replaced by the pin step (`scripts/registration_pin_step.py`, and the ordered commands in the hand-off) after every build that adds a `DEFAULTS` key has joined: the freeze stores every `DEFAULTS` key and every settings row, so a key added after the pin step moves every hash.
It will say, in the pattern of section 11 of the opening-drive note: what moved (each key, the old value and the new one); the three opening-drive pins and the five long-term pins, old and new; the sha256 of the fixture, old and new; the sha256 of the pin file; the sha256 of the settings cache at the pin step; the order of the evening (no `config_sync --set`, `--apply` or `--clear`, no `apply_shadow_step.py`, no merge that adds a `DEFAULTS` key and no `TBOT_*` variable between the pin step and the last `register`); his later words; and the commit that holds the seal.
Until it is written the block of section 6 reads `"pin_status": "PLACEHOLDER"`; the reader of section 6 (not built yet) must refuse a note in that state, and `scripts/registration_pin_step.py check` already fails on it.
