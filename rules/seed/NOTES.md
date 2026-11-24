# Seed rules: notes (LEARNING-LOOP T3.7, 17 Nov 2026)

The `.json` files in this folder are the first rules of the loop. They are files, not registered
rules: the operator registers them (`python scripts/rule_loop.py register <file>`). Nothing here
changes the live bot. Eight other observed rules (written 18 Nov 2026) were registered on 19 Nov 2026;
`python scripts/rule_loop.py status` lists them. They take 8 of the 20 observed slots (the cap is `store.MAX_OBSERVED`).

## What is here (22 files)

| Group | Files | Status | What it tests |
|---|---|---|---|
| Controls (9) | `long_term@base`, `opening_drive@base`, `macd_rsi@base`, six `signal_desk_*@base` | control | The live strategies, as labelled in T1.5. Not counted as rules. They have no `stated_reason` and no kill rule: nothing is judged on them. `long_term@base` is the same-day rule since 18 Nov 2026 (`exit.overnight` false, flat by 15:40), because it follows `long_term_same_day_only`. `macd_rsi@base` follows the live shadow rows of 21 Nov 2026 (cooloff 0, 15 entries a day: `tbot.config.ACKNOWLEDGED_SHADOW_ROWS`), not the code defaults. A control is the strategy as frozen at registration, so a later daily tuning step does not move a registered control. **Since 24 Nov 2026 `long_term@base` differs from the live paper strategy twice:** the live stop is a settings row of 0.15 (the seed and the code default are 0.20) and the live strategy runs the profit floor (`long_term_profit_floor_enabled`; a lot up 10% is sold back at its price paid), which the loop's replay cannot run (it keeps no floor memory, so `interpret.long_term_profile_for` says the floor is off). `tests/test_rule_control_seeds_follow_the_shadow_rows.py` fails when a step makes a control seed stale and names the row |
| Candidate 1 | none | released | It was long_term@flat1540, a hold-structure test of the live entries closed by 15:40. After LONG-TERM-SAME-DAY (18 Nov 2026) paper runs that rule, so the file equalled the base. It was deleted, and the slot is open |
| Candidate 2 | `long_term@one_a_day` | candidate | One entry a day. Better in 4 of 4 replay sets (n=47). `paper_setting`: `long_term_max_fires_per_day` = 1 |
| Candidate 3 | `long_term@trendhold` | candidate | `on_target: hold_while(trend5_with_position == true)`: the operator's stated exit rule. Since 18 Nov 2026 the base is same-day and this file is still `exit.overnight` true, so against the base it differs in the hold as well as in the exit rung. It was not changed: it is the operator's question as filed |
| Observed (11) | `opening_drive@adx20`, `opening_drive@trendhold`, `macd_rsi@trendhold`, `signal_desk_momentum@trendhold`, `signal_desk_mean_reversion@trendhold`, `signal_desk_macd_cross@trendhold`, `long_term@overnight`, `long_term@target20` | observed | Five test the intelligent exit on each shadow strategy: the operator's stated exit rule. The format names one signal per base, so the signal desk is three files. `long_term@overnight` is the rule paper ran until 18 Nov 2026: a lot carried overnight to its target, its stop or the 45-day ceiling (`exit.overnight` true). It keeps the operator's overnight question testable. It has no `paper_setting`, and it is not a control: it is not the live rule. `long_term@target20` is the live same-day rule with a +20% take-profit (the operator's 27 Oct "10 or 20%"): a shadow test. In most replay sets under the same-day sale +20% was ahead of +15%, but about 60 variants were tried on the same 20 days (about three independent looks, all in-sample), so it is a hypothesis and not a finding. `long_term@stop25`, `long_term@dte21` and `long_term@floor_ride` (21 Nov 2026, plan rows 41, 64 and 65; `docs/research/arms-preregistration-2026-11-21.md`) are the live same-day rule with a -25% stop, with a 14-to-21-day expiry window, and with a floor and a ride (sell at +8% after +12%; no sale at +15%, sell at +10% or on a 5-minute turn). The last is the one seed written in vocabulary 2: it is the only file that uses the `floor_ride` rung, and its G1 numbers were built after reading the brief's tables (post hoc, in-sample). `@dte21` is not 'target 21': the format has no target-days field, so the picker takes the longest expiry inside the window. All three are hypotheses and not findings, have no `paper_setting`, and are not registered. `opening_drive@adx20` (22 Nov 2026, vocabulary 3) is the unchanged drive (`opening_drive@base`) with ONE added entry condition, `drive_adx5 >= 20`: the drive's own ADX(14), the number it records as `od_adx` (not `adx5`, which is unknown until 09:36). It is one exception to the dead-family list (`price_bar_regime_classifiers`), on the operator's word of 22 Nov 2026, 13:29:44 ET ("that shoukld work"): one threshold, 20, never tuned. It is read against its control by `scripts/od_arms_report.py` under `docs/research/opening-drive-arms-preregistration-2026-11-22.md`. It is a hypothesis and not a finding, has no `paper_setting`, and is not registered |

## Candidates 2 and 3 enter S4 directly

Candidates 2 and 3 are copies of a live rule. They enter S4 (the forward test) without S1-S3.
Reason: S1 (tape screen) needs the cost surface (T2.5), and S2 (history) needs bought data (T2.4);
neither exists, and a copy of a live rule has no new entry idea to screen. Each file says so in its
`stated_reason`, and so does the stage row the nightly writes. They share one entry stream, so
their results are correlated. They are not independent evidence.

## Every rule that is judged has a kill rule

The kill rule is the S5 early retire of the stage gates (`research/gates.py`). Each file's
`stated_reason` says it in words:

* futility: at 50 exposure sessions, the mean session net is at or below zero;
* safety net: from the 30th exposure session, the upper bound of the confidence sequence is under zero;
* inactive: fewer than 15 of 60 judged sessions carry a lot;
* S6 (the judgement): retired at look 1 (100 exposure sessions) if its t is under 1.28, at look 2
  (200 exposure sessions) if not passed, and at once on a list C fail.

Under 30 exposure sessions every figure reads "insufficient".

## Not seeded, on purpose

* **Candidate 4, the operator's own rule.** It is set when he writes it. Claude drafts the file
  from his words and he registers it. It enters S4 directly, labelled `origin: operator`.
* **Candidates 5-7.** They are open slots. S3 fills them: the operator's rules first, then the
  observed rule with the best record after its registration, then by registration date.

## Left out, with the reason

| Idea | Reason |
|---|---|
| More RSI or MACD thresholds | Dead family (`macd_rsi_threshold_forms`): the research ledger found no edge. A rule in it needs a `stated_reason` that is new |
| Move caps, and a wider stop, for `long_term` | The sign flips across replay sets. A result that changes sign with the sample is noise. One exception, on 21 Nov 2026: a -25% stop was seeded as the shadow arm `long_term@stop25`, on his word, as a hypothesis. Caps and a stop wider than 25% stay left out |
| Puts-only `opening_drive` | n = 12 trades. Under the floor of 30. The side result flips between samples (own trades, what-if rows, the tape), and the operator has not decided a puts-only arm (22 Nov 2026) |
| `signal_desk@trendhold` as one rule | The format names one signal per base. It is three files (above) |

Nothing in this note is a finding. Every seed is a hypothesis that the loop tests forward.
