# Pre-registration: two shadow arms of the opening drive, read against the unchanged drive (22 Nov 2026)

Written Sun 22 Nov 2026, from 13:50 ET (the clock was read with `date`: 13:49:33 ET). Amended the same day after the adversarial review (fix round 1: sections 3, 4, 5, 5a, 5b, 6, 7 and 9), before any rule is
registered and before any session was replayed. Branch `ll/p22-drive-arms`. The git commit time of each version of this file is its time stamp. No arm has run. No result of any arm was read as a test.
This note **registers nothing**: the operator registers each file with `python scripts/rule_loop.py register FILE`, after he has decided to run the nightly loop. It changes no setting and no order.
No profit is promised. Every credence is an opinion (kind S).

It follows the research brief of 22 Nov 2026 ("How to test enhancements of `opening_drive` in shadow only") and the report under it ("Why `opening_drive` loses money").
Both are git-ignored and local. Their sha256 at the time of writing (a reader of this commit alone cannot open them):

| Source | sha256 |
|---|---|
| `docs/audit/research/opening-drive-shadow-arms-2026-11-22.md` (the brief) | `cddf9a8231712e4685c9ab70c8f625295d8ba472620e699718be0c37b1d2db80` |
| `docs/audit/research/opening-drive-why-it-loses-2026-11-22.md` (the report) | `80ff2c385804138d43c772ff62b0ff71202ac4fe1abf89cf27d8194952e361d7` |

## 1. The words, and the readings

The operator's words, 22 Nov 2026 (Eastern time, copied from the session):

- 13:04:53 ET: "do it in shqdow only do research on how we can enhace the rules make sure you make no mistakes. do you any on this?"
- 13:07:08 ET: "make sure you look at previous chnages what you made for this opening drive, and depending on it make changes to this. you go it right i want to make it work good"
- 13:29:44 ET: "that shoukld work"

Readings, said plainly. (1) "do it in shadow only" is read as: no paper change, no order path, `opening_drive_mode` stays `shadow`. (2) "look at previous changes" is read as: no arm may
repeat a change that already failed. The candidates that repeat one are dropped (section 8). (3) "that shoukld work" is read as yes to ONE exception to the dead-family list:
one ADX test, `opening_drive@adx20`, threshold 20, never tuned. That is a reading: he wrote four words to a question that offered that test. (4) He has **not** decided: running the nightly
loop, registering any rule, or a puts-only arm. This note needs none of those words to be written. It needs the first two before any arm can run.

## 2. The question

Does one change to the drive's entry make more money per judged session than the unchanged drive, in forward sessions, on the loop's own replay?

The replay is not the live drive. It has no confidence gate, no repricing, no rich-expiry skip, and it exits with the ladder. The arms and the control share all of that, so the
difference is fair. The level is not the live level. Never pool the loop's lots with the live what-if rows.

## 3. The family, and one freeze

| Id | What it changes | State |
|---|---|---|
| `opening_drive@base` | Nothing. The unchanged drive. The control (not a trial) | seed file `rules/seed/opening_drive@base.json`, not registered |
| `opening_drive@adx20` | ONE entry condition: `drive_adx5 >= 20.0`, the drive's own ADX(14) (`od_adx`), vocabulary 3 | seed file `rules/seed/opening_drive@adx20.json`, not registered |
| `opening_drive@inverse` | The direction: `inverse` (fade the signal). **A NEW version 2**, same blocks as version 1 | file `rules/versions/opening_drive@inverse.json` (version 2, parent = the hash of version 1), not registered. Version 1 is registered since 19 Nov 2026, 06:19 ET |

**K = 2** (the two arms). The puts-only arm is not in this note: the operator has not decided it. A third arm is a **new pre-registration with a new trial**.
`opening_drive@giveback40` is an exit arm. It is outside this family and is not judged here.

**One freeze (S2 of the review).** Version 1 of the fade arm was frozen on 19 Nov. Registered beside a control frozen on another day it would differ from the control in seven settings (none a drive key), and the paired
difference would not be a one-field test. So: at the registration (Monday evening 23 Nov 2026) the control, the ADX arm and **version 2 of the fade arm are registered together, in one sitting, under one freeze**, control first.
The reader reads version 2 of the fade arm and **refuses version 1** (the newest version in the loop database must be the pre-registered one). The registration tool takes a new version of a registered rule when its
parent is the hash of the version it replaces; this was tried on a scratch COPY of the live registry on 22 Nov and the three files registered. If a later tool refused a new version, the fade arm would leave this note and K would be 1.
The 19 and 20 Nov sessions of version 1 are watched record with no control. Registering the three files makes 96 trials (94 now; the control adds none).

**Before registering, check the pins.** `python scripts/rule_loop.py validate FILE` prints the hash the file would get under the freeze of that moment. The three hashes of section 6 are the ones under the freeze of 22 Nov 2026. If one differs
(a setting or a default moved), STOP: the pins are stale. The pins are then replaced by an addendum to this note (a new commit, with the tests and the reader's constants changed with it, and a new seal), **before the first session**. The reader
refuses any hash that is not the pinned one. The blocks hash of section 6 does not move with the freeze.

## 4. Sample and unit

- **Start.** The first session that opens after the last file of the family is registered. A rule registered after the open is not in that session. Registered on Monday evening, the first paired session is **Tue 24 Nov 2026**.
  No earlier session is used. 10 to 20 Nov are in-sample: the ADX split of those rows was seen.
- **Unit: a paired judged session.** `session_result.judged = 1` for the arm AND for `opening_drive@base`, in the loop's judging tier (`webull_chain`), on the same `session_date`, on the newest version of each rule.
  A session that is not judged for both is out for both. A degraded session is not judged. The net of the first judged session after a degraded one includes the carried net of the loop's D5 rule
  (about zero for a drive that sells the same day); `modelled_net` and `stale_marks` are not read, so a session whose net is mostly modelled counts in full. Tiers are never blended.
- **Net of a session.** `session_result.net`. **A judged session where the rule opened no lot and carried nothing counts as 0.00 for that rule.** The arm may skip a day that the control traded.
  Dropping that session would hide the arm's cost. A judged session with a lot or a carry and no stored net is unknown: it is left out and counted, not zero.

## 5. The statistic

- `D_t` = net of the arm minus net of `opening_drive@base`, on paired session `t`.
- p = the one-sided p that mean(`D_t`) is above zero from the loop's own `tbot.shadow_learning.rules.stats.decision_p`, 20,000 resamples: the studentised bootstrap-t p, and the larger of it and the moving-block p when the lag-1
  autocorrelation is above 0.1 in size.
- **Seed** = the first **4** bytes (big endian) of SHA-256 of `"od-arms-v1|"` plus the arm's registered rule hash plus `"|"` plus the look (30 or 60). (The brief said 8 bytes. `stats` refuses a seed of 2**32 or more, and the
  loop's own `gates.seed_for` takes 4.) There is no other seed: a reader that has no hash has no p.
- **Holm** over the family at each look: K = 2. An arm with no p stays in the family as a p of 1, so the size never falls.

## 5a. The pass rule: exactly two looks (S1 of the review)

The first design read the rule on every night from the 30th paired session on. A null arm then crossed at some night with probability about 0.07 (one arm), and a family of two about 0.14. The rule is read at
**exactly two looks, the 30th and the 60th paired judged session**, and at no other time. Each look reads the FIRST 30 (or 60) paired sessions, so a later session cannot change a look. **The level is 0.025 at each look**
(Holm over the K arms at that look), so the two looks together keep the family error under 0.05. A simulation under the null (40,000 series of two arms, iid normal paired differences, the one-sided t of the first 30 and of the first 60
sessions; `tests/test_od_arms_looks.py`) gives about 0.024 at the first look, about 0.026 at the second and **about 0.043 for the two looks together**, against **about 0.14** for the first design (every night from the 30th to the 60th at the
same level). The five parts below shrink the real error further. They do not enlarge it.

Under 30 paired sessions every figure reads "insufficient". At the 30th session the reader prints the verdict of look 1. **Between the looks (31 to 59 paired sessions) it prints the look-1 figures and "between looks: not judged".**
After the 60th session the later sessions are not read for a verdict.

A pass at a look needs all five:

1. At least 30 paired judged sessions and at least 30 closed lots of the arm in them.
2. The Holm-adjusted p is at most 0.025 at this look.
3. The arm's own mean net per judged session is above 0. An arm that loses less than the control but still loses is "not shown".
4. The mean of the loop's `paired_s` and the mean of `paired_r` (the matched random arms S and R, `session_result.paired_json`) are both above 0.
5. Leave-one-session-out: mean(`D_t`) is still above 0 when the best single session is removed.

A pass at look 1 or at look 2 is a pass. It is a hypothesis of kind S. It changes nothing live. The next step is a second look on a new sample (the loop's S6 at 100 exposure sessions needs the canary and the operator), and any
change to the live shadow dials or to paper is his decision, with a dated entry. The 16 Oct rule (credence 70% with proof) is not met by any arm here.

## 5b. The kill rules

- (a) At the 30th paired session (the first 30 are read): mean(`D_t`) at or below 0, or the arm's own mean net at or below 0. Stop reading the arm. Write "not shown".
- (b) The loop's S5 retire (when the arm holds a slot). Read at any night.
- (c) **Judged at the looks only, from the state at that look.** No pass at look 1 and no pass at look 2: stop at the 60th paired session. An arm that passed at look 1 is not stopped for "no pass".
- (d) Fewer than 15 lots in the first 60 paired sessions: inactive.

## 6. What stays fixed

The threshold (20), the files, K, the looks, the level, the 0.00 rule, the leave-one-out rule, the identity pins and the sample start. Changing one after the first paired session is a new pre-registration with a new trial.
**The reader prints the version and the rule hash it read, compares them with the pins below and refuses a mismatch** (a version that is not the pinned one, a hash that is not the pinned one, rows with no hash or with two).
It checks `meta.schema_version` of the loop database, the freeze (the control and the arm in one freeze: on by default, with the label UNCHECKED FREEZE when no registry is read), that the registered blocks are the pinned blocks, and that the
registered arm differs from the registered control in one field (the freeze stripped first); the same one-field check runs on the files in the repository.

**The seal.** The files named under `sealed` below are fixed by their sha256, and by a commit: `tests/test_opening_drive_arms_preregistration.py` holds the commit that made them final and fails when any sealed file differs from its
version in that commit. A coordinated edit of a file, this note and the reader's constants in one commit therefore fails; it passes only after a second, visible commit that moves the seal. This is the limit of a text pin said plainly:
whoever moves the seal can still change the rule, and git history shows it.

```json
{
  "control": "opening_drive@base",
  "arms": ["opening_drive@adx20", "opening_drive@inverse"],
  "family_k": 2,
  "tier": "webull_chain",
  "looks": [30, 60],
  "look_alpha": 0.025,
  "min_arm_lots": 30,
  "resamples": 20000,
  "seed_prefix": "od-arms-v1|",
  "seed_bytes": 4,
  "inactive_lots": 15,
  "sealed": {
    "rules/seed/opening_drive@adx20.json": "b6e61f0bb9cb74f58a5c0edf12b288c4cdfcf6f764322c139c2198ff37acd57a",
    "rules/seed/opening_drive@base.json": "d95abd9b6870684fbd4e9a100a66b9815e2a00b6d44ff0aefaffc341831c263b",
    "rules/versions/opening_drive@inverse.json": "ed15a198bbd900f0da6361ac6980946aed0bd1e8b8e5ce868abeac0c9fe92df8",
    "tests/fixtures/od_arms_freeze_2026_11_22.json": "decd5c85a82acfb7d30679bea3d208b809d979bcb4b440742856fac2742943c9"
  },
  "registered": {
    "opening_drive@base": {
      "version": 1,
      "rule_hash": "0926186872188994dad212a31e277332eeda14d130a26dfbb2e3f0f1997eab34",
      "blocks_sha256": "1c945c34a231cec30e4220c91a236b32ce77e639d2011615ea2cb6c68ffc5670"
    },
    "opening_drive@adx20": {
      "version": 1,
      "rule_hash": "b7fef9e69079cfa1b23c09eb5d273ed1ac02a2c05d6e6214418f9c4c3bb92bfb",
      "blocks_sha256": "9c394d9e5b5caee01df9baa3a2947af65b04779f627b16f749cdb7faf6866a06"
    },
    "opening_drive@inverse": {
      "version": 2,
      "rule_hash": "a00f299d37eed955c539f7406079bf1ea9cad10205104a54aded51aa396ad988",
      "blocks_sha256": "8012c02fcce0a3596a93a6013bf1ff0f58c11059418c786b302041b9d3526f5f"
    }
  },
  "fade_version_1_registered_rule_hash": "1a84c1b40cc4e265fba119d9d994c2385cb1354986641f1bc4cb7f6fe267e4a4"
}
```

`registered` holds the rule hash the tool computes for each sealed file under the freeze of 22 Nov 2026 (the fixture `tests/fixtures/od_arms_freeze_2026_11_22.json` is that freeze: the settings `rule_loop.py register` read from the live
settings cache at 15:3x ET on 22 Nov, with no provenance), and the hash of each rule's blocks, which does not depend on the freeze. The tests register the three files into a scratch registry under the fixture and get these hashes; on 22 Nov the same
three hashes came out of `register` on a scratch COPY of the live registry. The hash of version 1 of the fade arm (the registry's file name) is the `parent` of the version-2 file.

## 7. The arm of the ADX test, said plainly

- **Why 20.** It is the primary cell that the report froze at 12:21:18 ET on 22 Nov before it read any tape (15 and 25 were reported, not chosen). It is the middle of the grid. Any other value would be chosen
  after the in-sample split was seen, which is the forking path this note must not open. 15 and 25 are **not tested**.
- **Which ADX.** The drive's own: `trend_strength_reading` on the raw high, low and close of the closed regular-session five-minute bars. Not `adx5` (the MACD/RSI reading: gap-adjusted closes, unknown until 09:36).
  On the 451 recorded `od_adx` rows of 10 to 20 Nov the feature gives the same number to the last bit. **From 09:31 to 09:35 the gate reads the previous session's last value**, as the drive's own record does.
  75% of the drive's first fires are at 09:31 (the brief; not re-measured). **The evidence for that reading is thin:** of the 451 ledger rows only 6 are at or before 09:35 ET, and they are confidence-refused what-if rows, not the drive's
  first fires. So for most fires this arm tests "was yesterday's closing chart trending", not "is today's".
- **A filter and an entry delay.** A signal refused at 09:31 (ADX under 20) leaves the arm free to enter on a later minute when the ADX updates (every 5 minutes) or the move clears again. The arm is a filter plus an entry delay, not a pure
  filter. The paired difference is still the right unit; the hypothesis text in the seed describes only the skip.
- **Dead family.** ADX is in `price_bar_regime_classifiers`. The operator's list says dead "until a new data tier". The report found three same-sign samples under the floor (tape +11.0 bp, 972 against 782 sessions;
  Webull bars 20 against 18 sessions; what-if windows 21 against 9), not a new tier. So this arm is an **exception**, on his word of 13:29:44 ET, for this one test.
- **Seen data.** The ADX split of the 10 to 20 Nov rows was seen before this note. It is in-sample. The test sample starts at the first session after registration.

## 8. What the history says, and what is not built

Every past change to the drive was a bundle or a reversal, and none was tested against a control. The 13 Oct 2026 bundle changed eight things in one restart. So: one field per arm (a test fails the build if an arm differs
from the control in more than one, and the reader checks it on the registered files), an unchanged control, a forward-only sample.

| Candidate | Why there is no arm |
|---|---|
| A larger move threshold | 0.30% was the live value 14 Sep to 13 Oct. The operator lowered it. A rule file cannot say it |
| A later start (`first_entry_min` 16) | It is the state before 5 Oct. He asked for the early start five times. Both eras lost. Not separable from the quick-profit change |
| The chart-gate veto | It was the 13 Oct form and became `record` the same evening |
| Fewer fires | One a day was FRIDAY-MODE, reversed 28 Oct. The host slept. One own trade |
| A puts-only drive | The side result flips between samples. He has not decided it |
| Fade a high-volume open | Needs the unopened final tape year. His call |

## 9. Time to a verdict

About 1.5 independent windows a session. The pass rule counts sessions. Registered on Monday evening 23 Nov, the first paired session is Tue 24 Nov. If every session is judged, the 30th paired session is **Thu 7 Jan 2027**
(read on the next trading day after the bot restarts, Fri 8 Jan) and the 60th is **Mon 22 Feb 2027** (read Tue 23 Feb). Each degraded session adds a day. Without the nightly loop the clock does not start.

## 10. What this note does not claim

- **No edge.** Credences (opinion): ADX arm 4%, fade arm 2%, 95% that no arm passes. None is near the 70% rule of 16 Oct.
- That the loop's ADX gate equals the report's tape cell: the tape used the underlying and a one-hour hold; the loop trades the option with ladder exits.
- That 30 sessions is enough. It is the floor, not a proof. 134 windows would be needed to see +$10 a window.
- That any change here restores real trading for the drive. The earn-back record is frozen at 29 Oct and its 80% win bar is a separate reporting problem.
- That the loop will judge most sessions. It has never run; its coverage is unmeasured.
- That the history numbers prove which change helped.
- That the two git-ignored sources named above can be opened from a fresh clone.
- That the pins of section 6 will equal what `register` prints on Monday: they are the values under the freeze of 22 Nov. If the freeze moved, the reader refuses until the pins are replaced (section 3).

## 11. Addendum of 23 Nov 2026 (the wave-4 join)

Written on Mon 23 Nov 2026 at 05:42 ET (clock read with `date`) by the integrator of wave 4, on the join branch `ll/p23-w4-join`, before any
registration. Nothing above is edited except the four values this section names: the three pinned rule hashes in section 6 (and in
`od_arms.PREREGISTERED`) and the sha256 of the fixture in `sealed`. The steps are those of the independent verifier's report (VERIFY-1,
section 2, steps 0 to 6).

**What moved, and why.** Two `DEFAULTS` keys joined the code at the wave-4 join: `held_read_keep_trying` (true; the item HELD-READ-EVERY-5S)
and `learning_archive_enabled` (true; the item LEARNING-ARCHIVE). The freeze stores every resolved `DEFAULTS` key, so the registered rule hash
of each of the three files moved. The rule files, their blocks hashes, K, the looks, the level, the floors, the seed and every other constant
of section 6 are unchanged.

| Rule | Pin under the freeze of 22 Nov (replaced) | Pin under the freeze of 23 Nov (now, in the block of section 6) |
|---|---|---|
| `opening_drive@base` version 1 | d4241b6e12d42ae86fdc4b42e48ffa87cb0d143b6035d01e35d47a7a8cb79f96 | 0926186872188994dad212a31e277332eeda14d130a26dfbb2e3f0f1997eab34 |
| `opening_drive@adx20` version 1 | 96260d771aef5eb9a7f37bd13a21e3668da95b1950344b77c9e2831cc96a7efc | b7fef9e69079cfa1b23c09eb5d273ed1ac02a2c05d6e6214418f9c4c3bb92bfb |
| `opening_drive@inverse` version 2 | 9f9caa003352918d6ee4d1087f45a9b7c15aa57d16777bf1ae2b5b36e6bfff23 | a00f299d37eed955c539f7406079bf1ea9cad10205104a54aded51aa396ad988 |

**The fixture now holds the freeze of 23 Nov 2026; its file name keeps the first date.** It was written by `build_frozen` (the call that
`register` makes) from the live settings cache, read only, at 05:41 ET on 23 Nov 2026, in a clean environment (no `TBOT_*` variable). It is the
freeze of 22 Nov plus exactly two lines, `"held_read_keep_trying": true` and `"learning_archive_enabled": true`. Its sha256 in `sealed` is now
decd5c85a82acfb7d30679bea3d208b809d979bcb4b440742856fac2742943c9 (it was af1f20265266a5a0f5f8e6ac7071525053f0edf1a0816519b1c9eed76c2ae1ce).
Checked: `rule_loop.py validate` on the join head printed the three new hashes, and `validate_rule` under the new fixture gives the same three
rule hashes and the unchanged blocks hashes. A new seal (a commit of its own) follows this one.

**His later words.** Section 1, reading 4, says he has not decided running the nightly loop or registering any rule. The session transcript
holds two later messages of 22 Nov 2026 that bear on both (note N-A of the verifier). 13:32:44 ET: "maybe go with 1 and anyway after eod we
will run right to optimize the parameetrs", his answer to the bot's first question of 13:30:36 ET (run the nightly learning loop by hand each
evening after 16:20 ET). 13:33:14 ET: "when running the evenin update we can add this to that", his answer to the bot's question of 13:33:05 ET
(may I register the control and the ADX test before 09:30 tomorrow?). **Readings, said plainly.** The first is read as: the nightly loop is run
by hand after the close. The second is read as: the registration is done at the evening update of Mon 23 Nov, with his yes to that evening's
list, and not before the open. He wrote neither "yes" nor "register". Section 1 stays as the record of what was known when it was written. This
addendum registers nothing.

**The order of the evening (a trap).** The freeze holds every setting row of the live settings cache. A `config_sync --set` of a shadow dial (the
evening daily review, `scripts/apply_shadow_step.py`) between the writing of the fixture and the last `register` changes all three hashes again.
So: run every shadow `--set` of the evening before the re-check, or after the third `register`; run `rule_loop.py validate` on the three files
right before registering and compare each printed hash with the pins; register from a clean environment (a `TBOT_*` key of the settings in the
shell changes the hashes too). If a hash differs, stop: a new addendum with a new seal, before the first paired session.
