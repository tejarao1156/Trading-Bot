# Pre-registration addendum: three more shadow arms of the nightly learning loop (21 Nov 2026)

Written Sat 21 Nov 2026, from 20:30 ET (the clock was read with `date`; the time is this machine's word). Plan rows 41, 64, 65 and 103,
wave 3, item L3-2 (and L3-3 for the third arm). No arm has run. No result of any arm was read as a test. (The briefs report replays on past days. Section 3 labels each of them "seen data".)
This addendum changes no code, no setting and no process. It **registers nothing**: the operator registers each file with
`python scripts/rule_loop.py register FILE`, after the code each arm needs is merged. No profit is promised. Every credence is an opinion (kind S).

It amends `docs/research/arms-preregistration-2026-11-18.md` (the "18 Nov note") and leaves it as written. Where the two differ, this file governs.
`tests/test_arms_preregistration_note.py` keeps pinning the 18 Nov note (21 arms, m = 20). `tests/test_arms_preregistration_addendum.py` pins this file.

Sources, read in full. Their sha256 at the time of writing (the first four are git-ignored or untracked; a reader of this commit alone cannot open them):

| Brief | sha256 |
|---|---|
| `docs/audit/research/intelligent-sell-2026-11-18.md` (G1, sections 5.1 and 6.3) | `0c416399b6abef00f7239786de9f974f2aa537606b849b2c941832fb0cc14907` |
| `docs/rules-daily/2026-11-19/A-long-term.md` (sections 4.3, 4.5, 6) | `4119fa052a35e192cc1356969af33138702e1f341431301c0fa54757e87d2c7f` |
| `docs/rules-daily/2026-11-20.md` (row R5) | `d730f48425b9976b14bb0b934982b00e6083d900143e38603c19fc9721661101` |
| `docs/audit/research/ROW47-unknown-gaps-2026-11-21.md` (J22) | `9a2c21cf8a42dfa602e342b323983d4ff49b5ebaa1daabc07a77c829d3f23052` |

## 1. What this addendum fixes, and what it does not

| Fixed now, before any arm runs | Not done by this addendum |
|---|---|
| The three arms, their exact fields (section 5) and their control (`long_term@base`) | Registering an arm |
| The hypothesis, the falsifier and the "seen data" label of each | Building any code (`@floor_ride` is written in the vocabulary change of item L3-3: its validation is the code's, not a claim) |
| The family size: **m = 23**, and the first threshold | Changing paper trading, a setting or a gate |
| What the loop can and cannot test for each arm | Promoting an arm. S6 and the operator's `approve` stay as they are |

## 2. The words, and the readings

His words (copied from `docs/BUILD-STATUS.md`, which copies the transcript; I did not open the transcript): Sat 21 Nov 18:28:57 ET, "Apart from it, whatever you have told, everything is good. You can start on the remaining stuff." And 19:54:12 ET, "Whatever I told you, yes, can you start working on it right now? Use max agents."

Readings, said plainly. (1) BUILD-STATUS reads the first as taking my advice on "the shadow arms and macd_rsi@base (with the nightly loop)". That is a reading: he named no arm. (2) Rows 64 ("the 21-day practice version uses a 14-21-day window: Yes") and 65 ("`floor_ride` built last, cut first if time is short: Yes") are his "yes" to my advice, not words about the vocabulary change. He has not seen the vocabulary-2 design. (3) Row 41 says the registration itself needs his word. This addendum does not ask for it and does not take it.

## 3. Seen data: what was looked at before this addendum

Each arm came from a brief that looked at past days. A replay of an arm on those days is **not** a test of it. Only sessions that open after an arm is registered count (`nightly.py`).

| Arm | What was looked at | Label |
|---|---|---|
| `@stop25` | A 3-day replay (18 to 20 Nov) of a -25% stop: +$409 against +$275 (+$134; better on 18 Nov, worse on 19 Nov, equal on 20 Nov), inside the noise of about $90. The 20-day sets of the 18 Nov note found -25% ahead of -20% in 1 of 9 sets | **Seen data**, in-sample |
| `@dte21` | Replays of target 21, target 14 and max DTE 21: -$456, -$553 and -$563 against +$275, negative on all three days | **Seen data**, in-sample |
| `@floor_ride` | The 22-session tables of the intelligent-sell brief. G1 "was built after reading the single-rule tables, so its numbers are in-sample and optimistic" | **Seen data, post hoc** |

## 4. What this addendum changes in the 18 Nov note

1. **The family.** This addendum supersedes the family size of the 18 Nov note: T1 to T20 plus T21 to T23 is **m = 23**. The first Holm threshold is 0.05 / 23 = **0.00217**, then 0.05/22, and so on. m can only grow, so a threshold can only get stricter. Q27's four arms and L-C5's `@skip15` are not in this addendum; if they are added by their own addendum, m = 28 (first threshold 0.00179). The Holm family is a convention for the labels of these notes. It does not set, replace or bind the loop's S6 level, which is 0.05/14 = 0.00357 one-sided per judgement (`stats.S6_ALPHA_ONE_SIDED`), taken at the loop's own looks with its own statistic.
2. **The slot order.** The 18 Nov note (section 7) says the order was fixed before any result and that no result can move an arm up. **That statement is wrong for the code.** `gates.slot_order` puts an observed rule with at least 30 exposure sessions of watched record ahead of the others, by its S6 one-sided p, smallest first. So a result does move an arm up. A watched record is shown and never pooled: an arm's clock starts when it fills a slot. This addendum does not repeat the sentence.
3. **The count.** The registry holds 8 observed rules (registered 19 Nov 06:19 ET) and no candidate. The 7 observed seeds, if registered, make 15. These three arms make **8 + 7 + 3 = 18 of 20** observed slots (`store.MAX_OBSERVED`). The 21st registration is refused. Q27's five arms would not fit. The candidate cap is 7 (`MAX_CANDIDATES`); two seeds are candidates. At most 14 judgements by any route to 31 Dec 2027 (`gates.JUDGEMENT_CAP`), two to a slot: at most 7 arms can ever reach S6.
4. **The trial count.** 94 to 97: each arm adds one trial when it is registered. The vocabulary change of item L3-3 is **not a second trial**: the new rung exists only for `@floor_ride`, whose hash is counted once. (`vocabulary.py` says "a new vocabulary version counts as a trial"; this is the one place that trial is counted.)
5. **The dead family, said plainly.** Every arm here that changes an exit is in the dead family `exit_tuning_on_current_entries`. The research ledger's own text for that family is: "An entry that has passed the frozen Half B hold-out test (Report 7 section 2: **at most two exit arms**, only on an entry that passed Half B). Until then, exits do not repair a negative entry." The code's reopen kind is `stated_reason`, so the validator accepts a rule with a reason. **`long_term` has not passed Half B**, and the plan already holds more than two exit arms. `@stop25` and `@floor_ride` are exit arms. They are accepted on his word (section 2) and labelled here as outside the ledger's own condition. `@dte21` is in no dead family.
6. **No `paper_setting`.** None of the three arms carries one (no `paper_setting` on any of them). `long_term_max_dte` is on the allow-list and `@dte21` could carry it, but a setting is not hashed and cannot be added later, and Apply refuses every `long_term` proposal (decision P27), so the row could never be applied. A paper change needs his word, one setting at a time.

## 5. The arms, machine-exact

Each object names a seed file (`base_file`) and the dotted paths set on a copy of it. Everything else in a file is the same for every arm: `schema 1`, `version 1`, `parent null`, `origin "claude"`, `paper_setting null`, `operator_words null`, a filled `stated_reason` with the loop's kill rule, and `status_wanted observed`. `tests/test_arms_preregistration_addendum.py` runs each object through `schema.validate_rule`: a `validates` of true must be accepted and a false must be refused, so a claim here goes stale loudly.

```json
[
  {"rule_id":"long_term@stop25","trial":"T21","status":"observed","base_file":"long_term@base","set":{"exit.stop_fraction":0.25},"validates":true},
  {"rule_id":"long_term@dte21","trial":"T22","status":"observed","base_file":"long_term@base","set":{"instrument.dte_min":14,"instrument.dte_max":21},"validates":true},
  {"rule_id":"long_term@floor_ride","trial":"T23","status":"observed","base_file":"long_term@base","set":{"vocabulary":2,"exit.rungs":[{"kind":"target","fraction":"base"},{"kind":"floor_ride","profile":"g1"}]},"validates":true}
]
```

| Id | Exact parameters (everything else equals the control) | Hypothesis | Falsifier and retire rule | Code |
|---|---|---|---|---|
| **T21** `long_term@stop25` | `exit.stop_fraction` 0.25 (the control's is 0.20) | A -25% stop does better than -20% under the same-day sale: fewer lots stop out and then come back | The standard S5 retire rule of the seed. The sign changes when the best day is dropped. Counter-evidence kept: the 20-day sets found -25% ahead in 1 of 9, and the worst single loss is larger ($235 against $196) | **Yes**, no code |
| **T22** `long_term@dte21` | `instrument.dte_min` 14, `dte_max` 21 | A 14-to-21-day window (the hot band, quotes read fresh every cycle) loses fewer entry orders to cancels than the live 14-to-90-day band | The standard S5 retire rule. **The loop cannot test the stated benefit.** The benefit is fewer cancelled entry orders; the replay assumes immediate fills, so it cannot credit it. The benefit is **not testable by the loop**. It is read from the end-of-day review's hot-band fill share (A-long-term.md section 6: over 70% on 20 or more orders), as a fact and not a verdict. The loop's own result for this arm is expected to be negative (prior: -$456 to -$563 on 3 days) | **Yes**, no code. **This arm is not 'target 21'**: the format has no target-days field, so the picker takes the expiry nearest the frozen target of 28 inside 14 to 21, which is the longest. The replay that gave -$456 used a target of 21 across the whole band |
| **T23** `long_term@floor_ride` | rungs `[target base, floor_ride g1]`, vocabulary 2. G1: once a fresh printed bid has been +12%, sell at +8% (`long_term_floor`); at +15% do not sell, and once armed sell at +10% or when the newest closed 5-minute bar breaks the 3 bars before it (`long_term_ride`); the 15:40 sale stays last; the stop is unchanged; a lot with an unknown peak, or a carried lot, falls back to the fixed +15% target | A floor that sells back at +8% and a ride that lets a winner run do better than the fixed +15% target | The bar of the intelligent-sell brief, section 6.3: the running difference against `long_term@base` is above 0; it is still above 0 without the best day; days better are at least days worse; at least 10 sessions where the two differ. **Expected on the brief's data:** behind by $18 to $40 a session on 21 ordinary days, ahead by $800 to $1,400 on the one trend day (1 session in 22). It will probably retire at 50 exposure sessions by the S5 futility rule unless a trend day comes | **Yes, with vocabulary 2** (item L3-3: one new rung kind, `floor_ride`, and versions 1 and 2 accepted). A file that uses the rung must say `vocabulary` 2 |

## 6. The test, the floors and the labels

As in the 18 Nov note, section 3 (unit: one session; the paired difference per session; floors of 30 independent trips AND 15 judged sessions with exposure; a two-sided 97.5 percent always-valid confidence sequence; labels INSUFFICIENT, UNDECIDED, RETIRED). **No arm may be called SUPPORTED:** no reviewed always-valid p-value exists. The nightly report prints each rule's own nets; item L3-7 (`tbot.research.eod_review_arm_rows`) reads the loop's database read-only and prints the difference against `long_term@base` and the bar above, as a line and never as a verdict. Until the loop runs there is no database and nothing to print.

## 7. What this addendum does not claim

* **No edge.** The three credences are opinions: `@stop25` 7% and `@dte21` 8% (the daily review of 19 and 20 Nov); `@floor_ride` has none in its brief.
* **No arm is supported by the 3-day replays or the 22-session tables.** Those are seen data (section 3).
* **A pre-registration makes a later result readable. It does not make an arm better.**
* The loop's judgement of promotion (S6, `approve`, decisions P5 and P27) is unchanged. An arm that is UNDECIDED is not applied anywhere.
* This addendum buys no data, calls no network service and touches no live setting.
