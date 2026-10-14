# PROFIT-TURN (13 Oct 2026): sell a gain that turns, a tighter stop, the chart-reading exit

Paper account only. A decision the operator took, a hypothesis, not a finding. Read the limits
(section 8) before the numbers.

**One decision on top of the build (the lead, 13 Oct 2026, after the replay below): the 10-minute
loser cut ships OFF**, exactly as at 9e5245d. It was the lead's addition and not in the operator's
words; the replay of the live code found it the costly part of the ladder (-$22.00 on set A,
-$18.00 on set B against the old ladder). The key, its bounds, its boot line, its prod pin and its
rollback row all stay; turning it on is one row (`loser_cut_enabled` true) or
`TBOT_LOSER_CUT_ENABLED=true`, then a restart. Everything else ships as built. The ladder that ships is
the row **SHIPS** in section 6.

## 1. What the operator said

Each quotation below is one of his own sentences, copied from the transcript, with the date and
the time (Eastern) it was written. Nothing is stitched across sentences.

13 Oct 2026, early morning:

> "You don't have to wait for 50% minus, or you have don't have to wait for 50% plus, because it
> can be dynamic, right?"
>
> "Doesn't matter if it is 10% or 5% profit. We don't have to lose money. That's our main goal.
> Don't put hard stops on anything."
>
> "But you can put stop loss for minus 20%. So not 50%, but 20% or 25%."
>
> "Do it intelligently."

13 Oct 2026, about 01:45:

> "Where if you see some profits and if it's going down or something, if you doubt it's going
> down, you have to sell it."

13 Oct 2026, about 13:16:

> "Whenever you think that, whenever you see profits and or whenever you think it goes down, you
> have to exit it. Whatever gains you got."

13 Oct 2026, about 13:20 (the chart-reading exit):

> "It has to look into the graphs it has to look into graphs and everything before it makes trade
> that is what I'm trying to say and it doesn't have to be a hard 50% we will never reach 50
> percent so whenever you think it is going up and if you think that it's going down you have to
> sell it"

One earlier message put the exit at the moment it might go up, where every later message said
down. It was read, together with the later ones, as meaning down; it is not quoted here.

## 2. What changed, in the order the ladder decides

`should_exit`: expired, unpriceable, DTE floor, session end, TARGET (+50%), QUICK_PROFIT (+$12 on a
fresh printed bid), STOP, **GIVEBACK (new)**, TRAIL, **TREND (now fed)**, LOSER_CUT, THETA, TIME.

| piece | before (9e5245d) | now, on paper | prod |
|---|---|---|---|
| GIVEBACK rung | did not exist | on: gate +$5, fraction 0.25 | off, pinned |
| `stop_fraction` | 0.50 | 0.25 (bounds 0.10 to 0.50 unchanged) | 0.50, pinned |
| `loser_cut_enabled` | off | **off** (unchanged; 10 trading minutes, reach $5 when turned on) | off, pinned (as before) |
| `exit_trend_mode` | no key; `trend_mode` never set; no verdict producer: a silent no-op | "act" | "off", pinned |
| THETA, unreadable theta | only `None` was charged at the assumed worst case; 0.0 and NaN read as "no decay" | 0.0, NaN, inf, positive: charged as `None` is | same code: **reaches prod** (a bug fix, not a switch) |
| re-buy cool-off (15 trading minutes) | QUICK_PROFIT only | + TARGET, GIVEBACK, TREND, when the round trip did not realise a loss | same code: the TARGET part **reaches prod** (entry-side only) |

### 2.1 The give-back rule (live)

Per held long position, once a cycle, before `should_exit`, whichever rung then sells
(`exit_arms.giveback_step`, one call, state kept per `(venue, contract, position fill time)`):

* a reading is **usable** only if it is a fresh (30 s) PRINTED bid: the lower of the corrected and
  the printed bid, finite, positive, with a known age. Anything else is "unknown" (`fired=None`),
  never a sale, and does not become the memory the next reading is compared with. **Said
  truthfully:** taking the lower of the two means a freshmark-shifted number can neither trigger
  NOR ARM anything upward, but a corrected bid that sits BELOW the printed one can fire a sale (the
  independent verifier's oracle: 187 of 800 one-second paths sold on a modelled-lower bid, 4% of
  readings contaminated). On the Webull real-time chain the mark is the mid and `sellable` is the
  bid, so that case is unreachable there; it needs a corrected mark (the delayed standby). It
  sells early at a bid the venue would still pay, not at a price nobody offers;
* the **peak** is the highest usable bid since the fill (this process measured), raw and monotone;
* the gate is **latched** once `peak - paid >= $5 a contract` (whole hundredths of a cent, so
  1.12 - 1.07 is $5 and not $4.9999999);
* it **sells** when `peak - bid >= max($0.02, 0.25 x (peak - paid))`, compared the same way, AND
  `bid >= paid`. At the 0.25 default: the $5 gate sells at +$3 (two ticks bind under an $8 peak), an
  $8 peak gain at +$6 or lower, a $20 peak at +$15 or lower (on paper the +$12 tier sells first, so
  the upper end only matters when the tier cannot fire);
* **never under the price paid.** The rung protects a gain. A bid that has gapped to under what was
  paid has no gain left; selling there turns a drawdown into a realised loss at a reading that may
  be its low. That lot belongs to the stop (25%), the loser cut and the clock. Exactly AT the price
  paid it still sells (the whole gain given back). See section 6: one recorded lot decided this,
  which is a description, not evidence;
* a lot **opened before this process started** has no measured bid path and is ineligible: the rung
  says so in the exit look and every other rung still applies;
* `should_exit` holds no copy of the rule: it applies the verdict at its place in the precedence and
  re-checks that the bid is fresh, printed and not under the price paid.

**Why a peak and not "the first reading below the previous one".** That was the D7P5 shadow arm's
definition, designed and replayed on one reading a minute. At one reading every second or two a bid
that flickers by a cent trips it the moment the gate latches and it sells every gain at the first
tick. The live rule does not sell a gain on a one-cent flicker at any read rate (tested at 1, 2, 3,
15 and 60 seconds on one price path:
`test_the_giveback_rule_depended_on_how_often_the_book_was_read`, whose name is the mistake, not
the claim). **It is not invariant to the read rate**, and the earlier wording of this paragraph
overstated that: a faster read sees more peaks and arms the gate more often, so it sells more
often. The independent verifier measured 600 against 429 sales of 800 same-path, zero-drift hours
read every second against every minute (at 1 to 5 s about 72% of no-edge lots were sold at a mean
of about +$4.3, at 60 s about 52% at about +$3.7). The live cycle is 60 s, which is the rate the
replay numbers describe; the 5 s held-position watch is a separate group and will re-test this.

**The D7P5 shadow arm stays exactly as defined** (it is the evidence stream and must keep meaning
what it meant; held to base by `test_the_giveback_shadow_arm_was_redefined_to_match_the_live_rule`,
a digest of 38,911 verdicts computed against the 9e5245d source). The two rules now DIFFER; the arm
measures the more sensitive alternative; both are in the replay table (section 6). The live rule has
no shadow twin: an arm identical to the live exit is preempted by it and would read "no difference"
for ever; its evidence is the real round trips.

### 2.2 The chart-reading exit (`ExitReason.TREND`)

`donchian_trend_verdict` (TR-DON(10)): a call's adverse edge is a closed bar closing below the
lowest close of the previous ten, a put's above the highest; it fires while the newest closed bar is
still beyond that level and withdraws when the close recovers. Guards it already had, kept: profit
only, net of its own sale's fee, never a loss (design D2); a bar must be closed and 60 s old
(`ExitRules.trend_bar_interval_s`, re-checked in `should_exit`); only bars at or after the fill
count; fewer than eleven bars since the fill is no verdict.

What was missing (the wiring audit's DEAD item 1) and what now exists:

1. **config key** `exit_trend_mode` ("off" | "shadow" | "act"; "act" on paper; enum-checked at both
   doors; "off" pinned on prod); `app.build` sets `ExitRules.trend_mode` from it; the boot says the
   mode, its source, and (at ERROR) if the mode is "act" and the bar book is not `on`;
2. **the producer**: `Engine._trend_verdict`, per position, every cycle, calling
   `donchian_trend_verdict` and passing `trend_verdict=` to `should_exit` (until today the engine
   passed `trend=`, the hold-extension float, and never `trend_verdict=`);
3. **the bars**: `Engine.fetch_bars`, handed in by `app.build` as the Webull bar book the opening
   drive already reads (`_BarStage.trading_series("1m", now)`, only while its mode is `on`). No new
   provider, no new request. The engine keeps regular-session bars, drops a bar still forming, and
   treats a book more than one bar behind (`missed_bars > 1`) as no chart.

`shadow` computes and shows the verdict in the exit look and sells nothing. The design's gate
("act refuses to arm until 30 resolved shadow rows", DESIGN-exits-v2 section 3.5) is OVERRIDDEN by
the operator for paper money, in writing: it is not implemented and `count_resolved_exit_shadows`
stays unwired.

### 2.3 Smaller items

* **THETA**: "readable" is the entry filters' own `daily_decay_fraction` (finite, negative, over a
  positive premium). A placeholder 0.0, a NaN, an infinity and a positive theta are charged at
  `assumed_daily_decay` exactly as `None` is. A readable theta is charged by the unchanged
  arithmetic. The old test that asserted "a published zero is data" was superseded and says so.
  On the paper one-hour clock THETA is nearly vestigial (the assumed charge reaches 20% at 1.09 h).
  **This one DOES reach a prod profile** (it is code, not a switch): on prod's two-hour clock an
  unreadable theta (0.0, NaN) can now sell at about 1.09 h what the old ladder held to two hours,
  and an infinite theta no longer sells at once (the old code read it as "decay has taken inf% of
  the premium"). The independent verifier's differential found 566 such differences in 45,010
  `should_exit` cases, all of them this charge and none with a missing or a finite negative theta.
* **Re-buy cool-off**: decided as follows. A contract sold in PROFIT by TARGET, GIVEBACK or TREND
  joins the 15-trading-minute memory the quick-profit sale already used (same session only; the
  operator wants more trades, not the same contract churned at the bid). A sale that REALISED a loss
  (a fill struck under the price paid) does not: it is not remembered as a profit sale and the loss
  cooling-off, which keys on the realised result, holds it for its longer window. The boot's
  recovery of the day's sales from the ledger skips a trip whose reason is a gain and whose prices
  are a loss. `TARGET` joining also changes PROD (the tier is off there, so TARGET is its profit
  rung): a 15-trading-minute refusal to RE-BUY the same contract after a +50% sale; entry-side
  only, no exit changes; one line to drop (`COOLOFF_AFTER_PROFIT`). TRAIL was not added.

**So a prod profile is not byte for byte the old ladder.** The two items above, the THETA charge
and the TARGET re-buy suppression, reach it, and they were the only differences the independent
verifier found with the new switches at their old values (its run on c8f4e8e, 13 Oct 2026: in the
engine's exit step 98 of 600 scenarios differed only in the cool-off memory after a TARGET sale,
orders, lines and quantities identical, and 1 by the THETA charge). Every other
change is behind a key that a prod profile pins to its old value.

## 3. Writer, reader, restart, venue (CLAUDE.md "upstream and downstream")

| thing | writer (cycle) | reader (where visible) | across a restart | venue |
|---|---|---|---|---|
| give-back memory (`Engine._giveback_states`) | `_giveback_reading`, once a cycle per held long position, in the exit stage, only while `giveback_enabled` | `should_exit(giveback=...)` and `last_exit_look` -> `/api/positions` `exit_detail` ("giveback: armed (peak bid $1.26 is +$6.00 a contract; gate +$5.00); sells at the first fresh printed bid at or below $1.24") | gone and NOT re-derived: a lot opened before the process is ineligible and says so (the loser cut re-derives its peak from the recorded book; this rung does not, by decision) | key carries the position's venue, contract and fill time |
| trend bars | `_BarStage.refresh` (the cycle's one request), read once a cycle by `Engine._trend_closes` | `donchian_trend_verdict` -> `should_exit(trend_verdict=...)` and `exit_detail` ("trend (act): TR-DON(10) adverse edge at ..., still holding" / "no chart to read: ...") | nothing lost: the verdict is recomputed from the closed bars since the lot's own fill and the bar book re-seeds from disk | the underlying's bars, one series; the fill time bounds which count |
| config keys | `app.build` from the post-overlay configuration | `ExitRules`, the Switches page, the boot lines | rows and lines are read at every start | profile pins apply at every door |

`test_every_exit_reason_the_ladder_can_return_has_a_production_producer` is the structural scan that
fails the build when an `ExitReason` has no switch set by `app.build` or an input the engine does
not pass; `test_a_trend_mode_switch_with_no_verdict_producer_was_a_noop` drives the real exit stage.

## 4. Configuration

| key | paper | prod | bounds | rollback (rows to SET) |
|---|---|---|---|---|
| `giveback_enabled` | true | false (pinned) | bool | false |
| `giveback_gate_dollars` | 5.0 | n/a (rung off) | 3 to 12 | |
| `giveback_fraction` | 0.25 | n/a | 0.10 to 0.50 | |
| `stop_fraction` | 0.25 | 0.50 (pinned) | 0.10 to 0.50 | 0.5 |
| `loser_cut_enabled` | **false** (unchanged; turning it on is one row) | false (pinned) | bool | false (already the default) |
| `exit_trend_mode` | act | off (pinned) | off / shadow / act | off |

Rollback needs no deploy: SET the three rows that differ from the default -- `giveback_enabled`
false, `stop_fraction` 0.5, `exit_trend_mode` off (or `TBOT_GIVEBACK_ENABLED=false`,
`TBOT_STOP_FRACTION=0.5`, `TBOT_EXIT_TREND_MODE=off`) -- and restart. They are in
`PROFIT_TURN_ROLLBACK` / `TREND_ROLLBACK`, so a bare `config_sync --apply` leaves them (the first
group are the rollback only while `giveback_enabled` is false: a lone `stop_fraction` 0.5 under a
live give-back is far more likely STACK-1's seeded copy of the OLD default). `loser_cut_enabled`
false stays in the rollback set although it is the default again, so a stale `true` has a
documented way back.

**Turning the loser cut on** is one row: `loser_cut_enabled` true (or
`TBOT_LOSER_CUT_ENABLED=true`), then a restart. The boot then drops the "cut OFF" paragraph and says
`loser cut ON`. Its numbers (10 trading minutes, reach $5) are unchanged and bounded 3 to 60 and 1 to
20.

**Deployment order.** A row seeded from an old default outranks the new default. STACK-1's first
boot wrote `stop_fraction` 0.5, so: merge, clear it by name
(`python -m tbot.storage.config_sync --apply stop_fraction`), then start. The boot names the row and
that command (only a row that HOLDS the old 0.5: a row of 0.20 was chosen by somebody).
`loser_cut_enabled`'s seeded false is the default again, so there is nothing to clear for it.
`giveback_*` and `exit_trend_mode` are NEW keys: no stale row.

Boot lines (at INFO, with the source of each value): `exit dials: ...`, `exit ladder (PROFIT-TURN):
give-back ON ... loser cut OFF [default]; shipped OFF on 13 Oct 2026: on the 11 / 14 recorded real lots
the 10-minute cut cost -$22 / -$18 against the old ladder ... loser_cut_enabled true (or
TBOT_LOSER_CUT_ENABLED=true) turns it on, then a restart`, and `exit ladder (PROFIT-TURN):
chart-reading exit ON ... Bars: the Webull bar book, mode on`. At WARNING, because the stop is
tighter than the ladder's own and the cut is off (the pair the research flagged): `the stop is 25%,
tighter than the ladder's own 50%, and the loser cut is OFF ...`, with both sets of numbers and the
way out. At ERROR: `exit_trend_mode is 'act' but the Webull bar book is ..., not 'on': the
chart-reading exit will fire NOTHING`.

## 5. Tests (each named after the mistake; each shown red with the defect reinstated)

`tests/test_profit_turn.py`, `tests/test_profit_turn_trend.py`; helpers `tests/profit_turn_paths.py`
(the digests, runnable against 9e5245d) and `tests/profit_turn_replay.py` (the table below).

## 6. The replay: the old ladder and the new one on the same recorded real lots

`python tests/profit_turn_replay.py`. Offline, read-only, the repository's own functions
(`should_exit`, `giveback_step`, the loser cut's `observe`, `donchian_trend_verdict`) driven one
recorded cycle at a time on `tests/fixtures/exit_arms_eleven_paths.json` and
`tests/fixtures/lot_clock_webull_paths.json` (real Webull round trips, `webull_chain` book, 28 Sep to
1 Oct 2026). Net after $0.12 a round trip; **S1** priced on the next recorded bid (the
repository's pessimistic convention), S0 on the firing row's bid.

**Set A**, eleven full-session lots (puts, 28-29 Sep; 2 session dates, 8 independent windows, floor
30: INSUFFICIENT):

| ladder | wins | losses | total S1 | total S0 | exits by reason |
|---|---|---|---|---|---|
| OLD (9e5245d) | 4 | 7 | -$29.32 | -$22.32 | quick_profit 3, session_end 2, time 6 |
| stop 0.25 only | 4 | 7 | -$25.32 | -$26.32 | quick_profit 3, session_end 2, stop 2, time 4 |
| loser cut only | 1 | 10 | -$51.32 | -$54.32 | loser_cut 9, session_end 1, time 1 |
| give-back, D7P5 as defined (previous reading) | 4 | 7 | -$44.32 | -$40.32 | giveback 3, quick_profit 1, session_end 1, time 6 |
| give-back, the live rule | 5 | 6 | -$25.32 | -$20.32 | giveback 2, quick_profit 3, session_end 1, time 5 |
| give-back (live rule) + stop 0.25, chart-reading exit off | 5 | 6 | -$21.32 | -$24.32 | giveback 2, quick_profit 3, session_end 1, stop 2, time 3 |
| **SHIPS: give-back (live rule) + stop 0.25, cut OFF, chart-reading exit "act"** | **5** | **6** | **-$21.32** | **-$24.32** | giveback 2, quick_profit 3, session_end 1, stop 2, time 3 |
| the same with the cut turned ON (one row) | 2 | 9 | -$47.32 | -$52.32 | giveback 2, loser_cut 9 |
| OLD + chart-reading exit "act" | 4 | 7 | -$29.32 | -$22.32 | same as OLD |

**Set B**, fourteen lots (A plus three 1 Oct calls trimmed to about 2 h; the three have no spot
history so the chart-reading exit cannot fire on them; 3 session dates, 10 windows):

| ladder | wins | losses | total S1 | total S0 | exits by reason |
|---|---|---|---|---|---|
| OLD | 5 | 9 | -$63.68 | -$58.68 | quick_profit 4, session_end 2, time 8 |
| stop 0.25 only | 5 | 9 | -$68.68 | -$72.68 | quick_profit 4, session_end 2, stop 3, time 5 |
| loser cut only | 2 | 12 | -$81.68 | -$88.68 | loser_cut 10, quick_profit 1, session_end 1, time 2 |
| give-back, D7P5 as defined | 6 | 8 | -$64.68 | -$59.68 | giveback 4, quick_profit 2, session_end 1, time 7 |
| give-back, the live rule | 6 | 8 | -$48.68 | -$41.68 | giveback 3, quick_profit 4, session_end 1, time 6 |
| give-back (live rule) + stop 0.25, chart-reading exit off | 6 | 8 | -$53.68 | -$55.68 | giveback 3, quick_profit 4, session_end 1, stop 3, time 3 |
| **SHIPS: give-back (live rule) + stop 0.25, cut OFF, chart-reading exit "act"** | **6** | **8** | **-$53.68** | **-$55.68** | giveback 3, quick_profit 4, session_end 1, stop 3, time 3 |
| the same with the cut turned ON (one row) | 3 | 11 | -$66.68 | -$71.68 | giveback 3, loser_cut 10, quick_profit 1 |
| OLD + chart-reading exit "act" | 5 | 9 | -$63.68 | -$58.68 | same as OLD |

**SHIPS against OLD, said in words.** Priced on the next recorded bid (S1, the repository's
convention) the ladder that ships is better than the old one on both sets: -$21.32 against -$29.32
(+$8.00) on A and -$53.68 against -$63.68 (+$10.00) on B. **Priced on the firing row's own bid (S0)
it is WORSE than the old ladder on set A**: -$24.32 against -$22.32 (-$2.00); on B it is better,
-$55.68 against -$58.68 (+$3.00). Every total is negative. Four of eleven lots (six of fourteen)
differ from the old ladder at all:

| set | lot | OLD | SHIPS | difference |
|---|---|---|---|---|
| A, B | 28 Sep 09:47 P335 | time -$2.12 | giveback +$1.88 | +$4.00 |
| A, B | 28 Sep 10:53 P347.5 | time -$20.12 | stop -$24.12 | -$4.00 (stopped at the low, the bid was back to -$20 at the hour) |
| A, B | 29 Sep 09:47 P332.5 | time -$29.12 | stop -$21.12 | +$8.00 |
| A, B | 29 Sep 15:21 P335 | session_end +$2.88 | giveback +$2.88 | $0.00 |
| B | 1 Oct 12:08 C370 | time -$38.12 | stop -$47.12 | -$9.00 (the stop sold a lot that came back) |
| B | 1 Oct 12:48 P330 | time -$12.12 | giveback -$1.12 | +$11.00 |

Per lot, set A (S1 net; `reason@minutes held`):

| lot (paid) | real ledger | OLD | give-back D7P5 | give-back live | SHIPS | SHIPS + cut |
|---|---|---|---|---|---|---|
| 28 Sep 09:47 P335 (0.95) | time -$8.12 | time@61 -$2.12 | time@61 -$2.12 | giveback@58 +$1.88 | **giveback@58 +$1.88** | giveback@58 +$1.88 |
| 28 Sep 10:21 P335 (0.83) | time +$2.88 | quick_profit@24 +$13.88 | same | same | same as OLD | **loser_cut@11 -$7.12** |
| 28 Sep 10:53 P347.5 (1.01) | time -$23.12 | time@60 -$20.12 | same | same | **stop@34 -$24.12** | loser_cut@11 -$16.12 |
| 28 Sep 12:23 P337.5 (0.94) | trail +$9.88 | quick_profit@23 +$14.88 | giveback@17 +$5.88 | same as OLD | same as OLD | **loser_cut@11 -$2.12** |
| 28 Sep 13:48 P335 (0.92) | session_end -$9.12 | time@61 -$4.12 | same | same | same as OLD | loser_cut@14 -$2.12 |
| 28 Sep 15:05 P335 (0.86) | session_end -$4.12 | session_end@35 -$4.12 | same | same | same as OLD | loser_cut@11 -$3.12 |
| 29 Sep 09:47 P332.5 (0.89) | time -$29.12 | time@64 -$29.12 | same | same | **stop@33 -$21.12** | loser_cut@11 -$6.12 |
| 29 Sep 10:17 P335 (0.92) | time -$4.12 | time@60 -$7.12 | same | same | same as OLD | loser_cut@11 -$2.12 |
| 29 Sep 11:25 P335 (0.96) | time -$5.12 | time@60 -$6.12 | same | same | same as OLD | loser_cut@11 -$10.12 |
| 29 Sep 14:44 P335 (0.79) | session_end +$10.88 | quick_profit@46 +$11.88 | giveback@38 +$4.88 | same as OLD | same as OLD | **loser_cut@11 -$3.12** |
| 29 Sep 15:21 P335 (0.86) | session_end +$2.88 | session_end@19 +$2.88 | giveback@10 +$3.88 | giveback@11 +$2.88 | giveback@11 +$2.88 | giveback@11 +$2.88 |

**What this says, and does not.**

* **Give-back, the live rule**: sold 2 of 11 (3 of 14); against the old ladder's own exit on the same
  lot it was better on one (+$4) and worse on none in A; +$15 and none worse in B. It did NOT sell a
  winner that would have run in this sample, because the +$12 tier sells first. The D7P5 rule
  as defined DID: it sold a lot at +$5.88 that the tier sold at +$14.88 six minutes later, and
  another at +$4.88 against +$11.88 eight minutes later (-$16 across two lots in A, +$1 on a third).
* **The floor was chosen on this data.** The first run of this replay, before the rung refused to
  sell under the price paid, had the live rule at -$45.32 (A) and -$68.68 (B): it sold the 28 Sep
  09:47 put at -$18 (the bid had printed +$5, gapped to -$18 within two minutes and was back to -$2
  at the hour). The floor is argued from what the rung is for; one lot is the evidence that it
  matters here, and the table above is in-sample for it.
* **The 10-minute loser cut is the costly part on these lots, and it ships OFF.** -$22 (A) and -$18
  (B) against the old ladder, because three lots under their price at minute 11 went on to +$12 to
  +$15 and were sold at a loss instead (the last column, bold). The research's replay
  (`wk-dynamic-exit-replay-2026-10-13.md`) found the cut the only component with a consistent
  sign on ITS lots (+$35 to +$55 on the lots that by hindsight never reached +$5); that is not
  reproduced on these 11, and neither is a finding (both below the 30-window floor). It was the
  lead's addition and not the operator's words, so it is left off, as at 9e5245d. **The stop at
  0.25 is shipped without the cut it was paired with in the research**: there a 20% stop alone was
  worth -$171 / -$104 against no stop on the whipsawed lots; here the stop alone is +$4.00 (A) and
  -$5.00 (B) against the old ladder, and inside SHIPS it moves three lots, by +$8.00, -$4.00 and
  (set B) -$9.00. The boot says the pair is the research's flagged one.
* **The give-back rule's evidence is thin and mixed in sign**: the two lots it sold on A
  were +$4.00 and $0.00; on B a third was +$11.00. Together with the stop it is the whole of what
  differs. Of the four lots that differ on A, two are the stop's (+$8.00 and -$4.00).
* **The chart-reading exit changed no decision** on these lots, on or off the shipped ladder
  (SHIPS equals "give-back + stop 0.25, chart-reading exit off" lot for lot, and OLD + the exit
  equals OLD). The
  adverse 10-bar edge was "still holding" on many rows and the lot was in profit on some (7 of 11
  lots), but never before another rung had already sold it; the 11 lots are mostly under water. It could
  therefore not be shown to help, hurt or do anything here. Its closes in this replay are the last
  spot reading in each Eastern minute, NOT the Webull bar book the live rung reads (the fixtures
  carry spot, not bars); the earlier exits replay (`EXITS-V2-REPLAY.md`) likewise found TR-DON(10)
  profit-only identical to the old ladder on 21 trips.
* **No cadence replay exists.** The recorded option book stores one row per cycle (about a minute).
  The give-back rule is built so that a one-cent flicker does not sell a gain at any read rate (it
  is tested at 1, 2, 3, 15 and 60 seconds on a synthetic price path), and it is NOT invariant to
  the read rate (section 2.1: a faster read sells more often); no recorded data at a 2 to 3 second
  cadence exists to replay. Do not read the table as a measurement of the rung at that cadence.
* **Totals are negative everywhere**: an exit cannot create an expectancy the entries lack. Nothing
  here is "we do not lose money".

## 7. Left over, said plainly

* `WebullQuotes.stock_bars` is still in the dead-symbol baseline: the bar book calls
  `stock_bars_fetch`, not `stock_bars` (its docstring says so). The audit named `stock_bars` as the
  bar source; the producer is the book. `donchian_trend_verdict` came off the baseline.
  `count_resolved_exit_shadows` stays on it (the 30-row gate is overridden, not built).
* The research harness `ExitLadder` (`research/intraday_exit_replay.py`) takes no give-back
  parameter, so its replay is the old ladder; the table above drives the pure functions directly.
* The give-back peak is the raw highest fresh printed bid: a one-reading upward flash raises it (the
  trail pairs two readings; this rung does not). The cost is a sale near the normal price, early.
* TRAIL sales do not join the re-buy cool-off.
* A lot opened before a restart loses its give-back (it is ineligible); re-deriving the peak from
  the recorded book as the loser cut does is the obvious follow-up and was not built.
* `index.html` labels the new reason ("gain given back"); the Switches page describes the new
  switch. No new route.

## 8. The one honest limit

The repository's 2,014-session study found reversal exits WORSE than a plain hold (-4.77 bp,
t -1.68), and the exit replay found no MACD or RSI exit robust (the sign differed between sets in 4
of 7 contrasts). The operator has decided anyway, and this is built to be measured: the shadow arms
CUT5, CUT10 and D7P5 keep collecting evidence (the loser cut's own arms are the way to learn
whether turning it on would pay, without turning it on), every rung names itself in the ledger's
`why_sold`, and rollback is three rows to set. Thirty independent windows are about 24 more session
dates away.

**Not verified:** significance (none is claimed); behaviour at a 2 to 3 second cadence; the chart-
reading exit on the Webull bar book's own bars (the table used spot-derived closes); the engine's
behaviour on a live book (no live run was made: the live bot was not touched); a second reviewer of
the replay harness.
