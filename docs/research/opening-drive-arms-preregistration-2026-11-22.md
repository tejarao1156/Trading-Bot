# Pre-registration: two shadow arms of the opening drive, read against the unchanged drive (22 Nov 2026)

Written Sun 22 Nov 2026, from 13:50 ET (the clock was read with `date`: 13:49:33 ET). Branch `ll/p22-drive-arms`. The git commit time of this file is its time stamp.
No arm has run. No result of any arm was read as a test. This note **registers nothing**: the operator registers each file with
`python scripts/rule_loop.py register FILE`, after he has decided to run the nightly loop. It changes no setting and no order. No profit is promised.
Every credence is an opinion (kind S).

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
repeat a change that already failed. The four candidates that repeat one are dropped (section 8). (3) "that shoukld work" is read as yes to ONE exception to the dead-family list:
one ADX test, `opening_drive@adx20`, threshold 20, never tuned. That is a reading: he wrote four words to a question that offered that test. (4) He has **not** decided: running the nightly
loop, registering any rule, or a puts-only arm. This note needs none of those words to be written. It needs all three before any arm can run.

## 2. The question

Does one change to the drive's entry make more money per judged session than the unchanged drive, in forward sessions, on the loop's own replay?

The replay is not the live drive. It has no confidence gate, no repricing, no rich-expiry skip, and it exits with the ladder. The arms and the control share all of that, so the
difference is fair. The level is not the live level. Never pool the loop's lots with the live what-if rows.

## 3. The family

| Id | What it changes | State |
|---|---|---|
| `opening_drive@base` | Nothing. The unchanged drive. The control (not a trial) | seed file in the repository, not registered |
| `opening_drive@adx20` | ONE entry condition: `drive_adx5 >= 20.0`, the drive's own ADX(14) (`od_adx`), vocabulary 3 | seed file in the repository, not registered |
| `opening_drive@inverse` | The direction: `inverse` (fade the signal) | registered 19 Nov 2026, 06:19 ET; read here against the control |

**K = 2** (the two arms). The puts-only arm is not in this note: the operator has not decided it. A third arm is a **new pre-registration with a new trial**.
`opening_drive@giveback40` is an exit arm. It is outside this family and is not judged here.

The first paired session of `opening_drive@inverse` is the first session after the control is registered. Its 19 and 20 Nov sessions are watched record with no control.
The control and the ADX arm must be registered together, before the first session they should count, under one freeze (`--rules-root` of the reader says if they were not).

## 4. Sample and unit

- **Start.** The first session that opens after the last file of the family is registered. No earlier session is used. 10 to 20 Nov are in-sample: the ADX split of those rows was seen.
- **Unit: a paired judged session.** `session_result.judged = 1` for the arm AND for `opening_drive@base`, in the loop's judging tier (`webull_chain`), on the same `session_date`, on the newest version of each rule.
  A session that is not judged for both is out for both. Degraded sessions are excluded, never pooled. Tiers are never blended.
- **Net of a session.** `session_result.net`. **A judged session where the rule opened no lot and carried nothing counts as 0.00 for that rule.** The arm may skip a day that the control traded.
  Dropping that session would hide the arm's cost. A judged session with a lot or a carry and no stored net is unknown: it is left out and counted, not zero.

## 5. The statistic

- `D_t` = net of the arm minus net of `opening_drive@base`, on paired session `t`.
- p = the one-sided studentised bootstrap-t p that mean(`D_t`) is above zero: `tbot.shadow_learning.rules.stats.decision_p`, 20,000 resamples.
- **Seed** = the first **4** bytes (big endian) of SHA-256 of `"od-arms-v1|"` plus the arm's registered rule hash. (The brief said 8 bytes. `stats` refuses a seed of 2**32 or more, and the loop's own `gates.seed_for` takes 4.)
- **Holm** over the family: K = 2. An arm with no p stays in the family as a p of 1, so the size never falls.

## 5a. The pass rule (all five)

1. At least 30 paired judged sessions and at least 30 closed lots of the arm in them.
2. The Holm-adjusted p is at most 0.05.
3. The arm's own mean net per judged session is above 0. An arm that loses less than the control but still loses is "not shown".
4. The mean of the loop's `paired_s` and the mean of `paired_r` (the matched random arms S and R, `session_result.paired_json`) are both above 0.
5. Leave-one-session-out: mean(`D_t`) is still above 0 when the best single session is removed.

A pass is a hypothesis of kind S. It changes nothing live. The next step is a second look on a new sample (the loop's S6 at 100 exposure sessions needs the canary and the operator), and any
change to the live shadow dials or to paper is his decision, with a dated entry. The 16 Oct rule (credence 70% with proof) is not met by any arm here.

## 5b. The kill rules

- (a) At the 30th paired session (the first 30 are read): mean(`D_t`) at or below 0, or the arm's own mean net at or below 0. Stop reading the arm. Write "not shown".
- (b) The loop's S5 retire (when the arm holds a slot).
- (c) 60 paired sessions without a pass: stop.
- (d) Fewer than 15 lots in the first 60 paired sessions: inactive.

**Under 30 paired sessions every figure reads "insufficient".** A session count is shown, never a verdict.

## 6. What stays fixed

The threshold (20), the files, K, the 0.00 rule, the leave-one-out rule and the sample start. Changing one after the first paired session is a new pre-registration with a new trial.
The rule files below are fixed by their sha256. `tests/test_opening_drive_arms_preregistration.py` recomputes them: a file that changes after this note makes the test fail.

```json
{
  "control": "opening_drive@base",
  "arms": ["opening_drive@adx20", "opening_drive@inverse"],
  "family_k": 2,
  "tier": "webull_chain",
  "min_paired_sessions": 30,
  "min_arm_lots": 30,
  "holm_alpha": 0.05,
  "resamples": 20000,
  "seed_prefix": "od-arms-v1|",
  "seed_bytes": 4,
  "kill_paired_sessions": 60,
  "inactive_lots": 15,
  "files": {
    "rules/seed/opening_drive@adx20.json": "b6e61f0bb9cb74f58a5c0edf12b288c4cdfcf6f764322c139c2198ff37acd57a",
    "rules/seed/opening_drive@base.json": "d95abd9b6870684fbd4e9a100a66b9815e2a00b6d44ff0aefaffc341831c263b"
  },
  "inverse_registered_rule_hash": "1a84c1b40cc4e265fba119d9d994c2385cb1354986641f1bc4cb7f6fe267e4a4"
}
```

The registered rule hash of an arm includes its frozen configuration, so it exists only after registration. It is not in this note. The reader reads it from the loop's database.
The hash of `opening_drive@inverse` above is its registered hash (the file name in the registry), as the brief gave it. This note cannot check it: the registry is outside the repository.

## 7. The arm of the ADX test, said plainly

- **Why 20.** It is the primary cell that the report froze at 12:21:18 ET on 22 Nov before it read any tape (15 and 25 were reported, not chosen). It is the middle of the grid. Any other value would be chosen
  after the in-sample split was seen, which is the forking path this note must not open. 15 and 25 are **not tested**.
- **Which ADX.** The drive's own: `trend_strength_reading` on the raw high, low and close of the closed regular-session five-minute bars. Not `adx5` (the MACD/RSI reading: gap-adjusted closes, unknown until 09:36).
  On the 451 recorded `od_adx` rows of 10 to 20 Nov the feature gives the same number to the last bit. **From 09:31 to 09:35 the gate reads the previous session's last value**, as the drive's own record does.
  75% of the drive's first fires are at 09:31.
- **Dead family.** ADX is in `price_bar_regime_classifiers`. The operator's list says dead "until a new data tier". The report found three same-sign samples under the floor (tape +11.0 bp, 972 against 782 sessions;
  Webull bars 20 against 18 sessions; what-if windows 21 against 9), not a new tier. So this arm is an **exception**, on his word of 13:29:44 ET, for this one test.
- **Seen data.** The ADX split of the 10 to 20 Nov rows was seen before this note. It is in-sample. The test sample starts at the first session after registration.

## 8. What the history says, and what is not built

Every past change to the drive was a bundle or a reversal, and none was tested against a control. The 13 Oct 2026 bundle changed eight things in one restart. So: one field per arm (a test fails the build if an arm differs
from the control in more than one), an unchanged control, a forward-only sample.

| Candidate | Why there is no arm |
|---|---|
| A larger move threshold | 0.30% was the live value 14 Sep to 13 Oct. The operator lowered it. A rule file cannot say it |
| A later start (`first_entry_min` 16) | It is the state before 5 Oct. He asked for the early start five times. Both eras lost. Not separable from the quick-profit change |
| The chart-gate veto | It was the 13 Oct form and became `record` the same evening |
| Fewer fires | One a day was FRIDAY-MODE, reversed 28 Oct. The host slept. One own trade |
| A puts-only drive | The side result flips between samples. He has not decided it |
| Fade a high-volume open | Needs the unopened final tape year. His call |

## 9. Time to a verdict

About 1.5 independent windows a session. The pass rule counts sessions. If the nightly loop starts on Mon 23 Nov and every session is judged, the 30th paired session is Wed 6 Jan 2027 and is read on Thu 7 Jan.
Each degraded session adds a day. 60 paired sessions (kill (c)) is about 19 Feb 2027. Without the nightly loop the clock does not start.

## 10. What this note does not claim

- **No edge.** Credences (opinion): ADX arm 4%, fade arm 2%, 95% that no arm passes. None is near the 70% rule of 16 Oct.
- That the loop's ADX gate equals the report's tape cell: the tape used the underlying and a one-hour hold; the loop trades the option with ladder exits.
- That 30 sessions is enough. It is the floor, not a proof. 134 windows would be needed to see +$10 a window.
- That any change here restores real trading for the drive. The earn-back record is frozen at 29 Oct and its 80% win bar is a separate reporting problem.
- That the loop will judge most sessions. It has never run; its coverage is unmeasured.
- That the history numbers prove which change helped.
- That the two git-ignored sources named above can be opened from a fresh clone.
