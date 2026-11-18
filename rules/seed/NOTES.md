# Seed rules: notes (LEARNING-LOOP T3.7, 17 Nov 2026)

The `.json` files in this folder are the first rules of the loop. They are files, not registered
rules: the operator registers them (`python scripts/rule_loop.py register <file>`). Nothing here
changes the live bot.

## What is here (17 files)

| Group | Files | Status | What it tests |
|---|---|---|---|
| Controls (9) | `long_term@base`, `opening_drive@base`, `macd_rsi@base`, six `signal_desk_*@base` | control | The live strategies, as labelled in T1.5. Not counted as rules. They have no `stated_reason` and no kill rule: nothing is judged on them |
| Candidate 1 | `long_term@flat1540` | candidate | The live rule, closed by 15:40. A hold-structure test, not a direction claim. No `paper_setting` (it needs new paper code, T5.4) |
| Candidate 2 | `long_term@one_a_day` | candidate | One entry a day. Better in 4 of 4 replay sets (n=47). `paper_setting`: `long_term_max_fires_per_day` = 1 |
| Candidate 3 | `long_term@trendhold` | candidate | `on_target: hold_while(trend5_with_position == true)`: the operator's stated exit rule |
| Observed (5) | `opening_drive@trendhold`, `macd_rsi@trendhold`, `signal_desk_momentum@trendhold`, `signal_desk_mean_reversion@trendhold`, `signal_desk_macd_cross@trendhold` | observed | The intelligent exit on each shadow strategy: the operator's stated exit rule. The format names one signal per base, so the signal desk is three files |

## Candidates 1-3 enter S4 directly

Candidates 1, 2 and 3 are copies of a live rule. They enter S4 (the forward test) without S1-S3.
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
| Move caps, and a wider stop, for `long_term` | The sign flips across replay sets. A result that changes sign with the sample is noise |
| Puts-only `opening_drive` | n = 12 trades. Under the floor of 30 |
| `signal_desk@trendhold` as one rule | The format names one signal per base. It is three files (above) |

Nothing in this note is a finding. Every seed is a hypothesis that the loop tests forward.
