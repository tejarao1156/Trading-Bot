# Refutation of study B (`B-entry.md`): entry direction and timing of `long_term`

Written Thu 19 Nov 2026, after the close. Independent refuter. Read-only. I edited nothing except this file.
The ledger `~/.trading-bot/tbot.sqlite3` was opened with `mode=ro` and `PRAGMA query_only=ON`. No venue call. No POST. `.env` not read. No pytest. No subagent.
Labels: **(M)** I measured it. **(I)** My reading. Style: ASD-STE100. "bp" = basis point of the stock price.

Scripts are in `/private/tmp/claude-501/-Users-tejaraognadra-Documents-GitHub-https--github-com-tejarao1156-Trading-Bot-git/bac5f3c9-f843-4f92-9562-e6d5652e3ae0/scratchpad/R/`. Files: `lib.py`, `chk2.py`, `chk3.py`, `chk6.py`, `chk7.py`, `chk8.py`, `tape.py`, `tape_an.py`, `tape_an2.py`, `tape_an3.py`, `tape_an4.py`, `entryk.py`, `entryk2.py`, `ext_an.py`, `live_an.py`. I wrote them from the live code, not from B's scripts. I also re-ran B's `q1_mirror_option.py` (it writes nothing).

**How I used the tape without opening the sealed year.** My loader (`tape.py`) reads the two Databento cache files in chunks of 2,000 rows. It stops at the first row on or after 2025-09-17 00:00 ET. Rows at or after the cutoff are dropped by timestamp before any other column is used. At most one chunk (under 2,000 rows) crossed the boundary. I printed nothing about it. My masked sample is 1,763 full sessions, 2018-09-04 to 2025-09-16.

---

## 0. Verdict in one box

| Item | Verdict |
|---|---|
| Headline "direction is a coin flip" at 15/30/60 min on 38 sessions | **Stands as a hit-rate statement.** Reproduced exactly: 475/899, 230/454, 118/228. Two caveats: at 15 min the mean signed move is +3.6 bp with t = 2.4 (not mentioned), and only 22 of the 38 "live" sessions had bars served in real time. |
| "Rebuild equals live code" | **Confirmed.** My own rebuild matches 300 of 302 (19 Nov) and, with bar finality enforced, 1,294 of 1,294 proposal rows. |
| The 8-year tape results (section 3.5, parts of 4.2 and 5) | **Not clean.** They include the whole sealed final year (251 of 2,014 sessions). They also contain a 30-minute index bug. Their "from 2024 holds" claim fails without the sealed year. |
| F1 to F3 (skip 30 min, wait 15 min) | **Weaker than reported.** Against a 09:35 baseline (what the live bot really does), no variant differs from baseline (paired t = -0.8 to +1.1). |
| Forward power (520 to 1,330 sessions) | **Understated.** It is 50% power. At 80% power: 1,185 to 3,524 sessions on masked, corrected data. |

---

## 1. Claim table

| # | Claim in B | Verdict | My number | Evidence |
|---|---|---|---|---|
| 1 | The rebuild of `read_direction` reproduces 300 of 302 proposal minutes of 19 Nov, same side 300/300 | **CONFIRMED** | 300/302 (19 Nov). 1,290/1,294 over all days. With bar finality enforced: **1,294/1,294** | `chk2.py` (my own implementation, cycle_at as `now`), `chk7.py` (only bars with `final_at <= now`). The 2 misses (09:39:00 and 09:41:00 ET on 19 Nov, move +1 bp and -12 bp) are cycles where the newest closed bar was not yet final. In 128 of 1,294 proposal cycles the newest closed bar was not yet final (M). |
| 2 | Inputs and thresholds equal the live code | **CONFIRMED, with notes** | 0.0015, first 1 min, last 360 min, 3-bar age: `long_term.py:123,126,129,133`. Logic `:283-379` (open bar `:349`, closed bar `:357`, age `:362`, move `:370`, threshold `:371`) | Three deviations in B's `rule.py`. (a) Its age bound is 240 s; live is 180 s. It never binds: all 12,932 direction minutes have bar age 90 s (M). (b) Its grid is at HH:MM:30. A bar reaches the bar book about 59 s after it closes, so each grid minute uses a bar the live bot gets about 30 s later. A look-ahead of 30 s, immaterial at 15-60 min (I). Strict `final_at` rerun: 51.1% / 46.2% / 48.4% at 15/30/60 (`chk8.py`). Same answer. (c) The rebuild checks precision only. The 52 direction minutes of 19 Nov with no proposal were never checked against live. |
| 3 | "38 live sessions" of the bot's own bars | **PARTLY** | Only **22 of 38** sessions had bars final within 2 min of close for at least 80% of bars. **16 sessions (29 Sep to 30 Oct) were back-filled**, median final lag from 2,300 s to 251,091 s | My `lib.load_day` reads `final_at` of each bar. Back-filled sessions: 29 Sep, 30 Sep, 1 Oct, 2 Oct, 6, 9, 12, 15, 16, 20, 21, 22, 23, 26, 27 and 30 Oct. Hit rates are the same in both halves: real-time 22: 54.0% / 51.3% / 55.3% (p 0.07 / 0.71 / 0.26). Back-filled 16: 51.2% / 49.7% / 46.9%. The conclusion survives. The word "live" does not fit the back-filled half. |
| 4 | "Independent windows" follow `tbot.learning.shadow.independent_rows` | **CONFIRMED** | Same sweep: sort by (end, start), keep if start is at or after the last kept end | `shadow.py:1611-1658` against B's `common.sweep`. One difference: B uses window length h (15/30/60). The repository uses each row's own `resolve_after`. That gives B more windows than the repository's own count. For the 1-hour row, 58 windows, equal to the repository's. |
| 5 | 230 of 454 right (50.7%), Wilson 46-55%, p = 0.81 | **CONFIRMED** | 230/454. Wilson [0.461, 0.552]. p = 0.815. Day-cluster bootstrap over 38 days: [0.460, 0.552] | `chk3.py`. Clustering by day does not widen the interval. 15 min: 475/899 = 52.8%, p = 0.095. 60 min: 118/228 = 51.8%. All equal B's numbers. |
| 6 | "Hit rate is 47% to 53% in every sample"; "no skill at 15 to 60 min" | **PARTLY** | Own table shows 58% (21 trades at 15 min) and 67% (19 Nov refused rows at 60 min, n = 6). At 15 min on 38 sessions: mean signed move **+3.58 bp, t = 2.39**; per-day means: **t = 2.33, 26 of 38 days positive** (p = 0.03) | `chk3.py`. After the 3-horizon and 6-sample multiplicity this is not a finding. It is a small positive drift, 5 times under the cost hurdle. "Coin flip" is a fair hit-rate summary. "No skill" is stronger than the data. B printed no test on the mean move. |
| 7 | Mirror right 49% (223 of 454); moves of at least 20 bp: 130 up-side vs 120 down-side | **CONFIRMED** | 223/454; 130 vs 120 (15 min: 215 vs 186; 60 min: 77 vs 75). Ties: 1 | `chk3.py`, `rows.pkl` recount. |
| 8 | Option-level mirror: live +0.4%, mirror -5.8%, gap +6.2 [+0.1, +15.1]; "rests on 2 days" | **PARTLY** | Re-ran `q1_mirror_option.py`: identical (19 vs 12 wins of 51; +0.4% vs -5.8%; replica error 0.004). Leave-one-day-out gap: **+3.1 to +8.2**. Live beat mirror on **8 of 15 days** | The "+1.8 without 28 Oct and 5 Nov" trims the two best days after seeing them. Removing any one day leaves the gap at +3.1 or more. The 90% day-block interval excludes zero by 0.1. Honest reading: unresolved, n = 51 windows from 15 days. It is not "no difference". |
| 9 | Break-even cost 17.6 to 23.7 bp | **PARTLY** | My recompute, 1,294 recorded picks: spread plus fees only, median **22.7 bp** (IQR 16.8 to 39.7). The 35 allowed picks: 22.6 bp | The source is ledger LL5, 12 `long_term` trades with books, mixed holds ("as printed"). Formula: (spread x 100 + $1.6) / (\|delta\| x 100 x spot). The lower end (17.6) is too low for today's picks. The decay part (23.7) comes from holds that included overnight; same-day decay is smaller. The range is fine as an order of magnitude. |
| 10 | "Barrier proxy needs 61% to 66% to break even" | **PARTLY** | On the proxy's own geometry (+1.3% / -1.4%) with B's own costs: (1.4 + c) / 2.7 = **58.4% to 60.6%** | The 61-66% comes from the option geometry (C-long-term-gaps M1), not from the proxy B ran. The conclusion (55.8% is under break-even) holds either way. |
| 11 | Timing variants "stated before computing"; all reported | **PARTLY** | The header of `q2_variants.py` says barrier **+1.0%** / -1.4%. `q2_variants13.py` (6 minutes later, one constant changed) uses **+1.3%**. Only +1.3% is reported | The report text says "+1.0% or +1.3%". The +1.0% result is never shown. B's own bp derivation gives +0.9% / -1.2%, which B did not use. On the masked tape, +1.0%: V0 56.5% to V4 61.8% (gap +5.3 pt); +1.3%: 50.0% to 55.7% (gap +5.7 pt). The V4 - V0 gap does not move. The level does, and the 61.8% would sit inside B's "61-66% needed" band. So level-versus-break-even comparisons depend on a free choice made after the first run. |
| 12 | Tape results come from 2,014 sessions; the seal was touched by "a slice from Sep 2025" | **REFUTED** | **All five tape scripts** (`q2_tape8y.py`, `q2_tape8y_ctl.py`, `q2_barrier8y.py`, `q2_power.py`, `q3_ext8y.py`) load both cache files with **no date mask**. **251 of 2,014 sessions (12.5%)** are the sealed final year 2025-09-17 to 2026-09-16. 2,997 of the 24,096 stream windows are in it. `q2_tape8y.py` also prints a stand-alone row "last 12 months to Sep 2026" | `(year, month) >= (2025, 9)` is the whole sealed year plus 16 days, not "a slice". Every tape figure in B sections 0, 3.5, 4.2, 5 and the power numbers contain it. See section 3 below. |
| 13 | Tape V0 first entry -8.6 bp at 30 min (t = -2.42); "matches the 5 Oct study" | **CONFIRMED (masked), but not independent** | Masked 1,763 sessions: **-9.6 bp, t = -2.47** | `tape_an.py`. The 5 Oct study (`entry-timing.md:70-77`, -6.82 bp) loaded all 2,014 sessions on the same prices, threshold 0.30% instead of 0.15%. It is the same data, so it is a re-run, not a replication. |
| 14 | Tape "To 15:40" column and barrier horizon end at 15:40 | **REFUTED (bug)** | Index 339 and 338 are **15:09 / 15:08**, not 15:39 / 15:38. Bar index = minutes after 09:30. `q2_tape8y.py:60` and `q2_tape8y_ctl.py:60-61` (`c[339]`, `k0<340`); `q2_barrier8y.py:30,57` and `q2_power.py:30,58` (`range(k0,339)`) | The tape ends 30 minutes early. The live columns use real timestamps (15:40). The two are not comparable. Effect on levels is small (win shares move 0.0 to 0.2 pt). Effect on significance is real: V4 "+15.2 bp at 15:40, t = 2.99" becomes **+15.0 bp, t = 2.59** (masked and corrected; **t = 2.80** masked with B's bug). B's Bonferroni bar is 2.94. **The one cell B says crosses it does not.** |
| 15 | Barrier win share rises from 49.7% (V0) to 54.6-55.8% (V2-V4) | **CONFIRMED on masked, corrected data, with a baseline note** | V0 50.0%, V1 52.9, V2 55.4, V3 54.2, V4 55.7. Random-side control at the same minutes: 51.7 / 52.0 / 52.2 / 51.4 / 51.9 | `tape_an.py`, `tape_an3.py`. V0 is 1.7 pt below a random side. V2-V4 are 2.8 to 3.8 pt above it. |
| 16 | "The pattern is the same before 2024 and from 2024" | **REFUTED** | Masked 2024-01-02 to 2025-09-16 (428 sessions): V0 52.8%, V1 51.0, V2 53.8, V3 52.8, **V4 51.6**. First-entry eod: V0 -21.8 bp, V4 +5.6 bp (t = 0.49) | `tape_an3.py`. B's "from 2024" set includes the sealed year (251 of about 680 sessions). Without it, the V0 to V4 lift is absent. By year, V4 minus V0 win share: 2024 +0.2 pt, 2025 (to 16 Sep) **-3.3 pt**. The lift comes from 2018-2023, and 2020 and 2022 (V0 41.7% and 45.3%) carry much of it. |
| 17 | "Skip 30" (V3) and "wait 15" (V2) beat V0; F1-F3 | **PARTLY (baseline mismatch)** | V0 is a **09:31 entry**. The live bot's first real entries are minute 2 to 9 (and 17) after the open (B section 1.3). Masked tape, first direction minute at or after: 09:31 -9.7 bp eod, 50.0%; 09:33 -1.4, 50.7%; **09:35 +4.8 bp, 53.8%**; 09:39 +6.7, 53.5%; 09:45 +10.8, 55.0%; 10:00 +13.5, 54.2% | `entryk.py`. Most of the lift is "do not enter 09:31 to 09:34". Paired per-session payoff against a **09:35 baseline**: V1 -0.023 pp (t -0.81), V2 +0.034 (t +0.98), V3 +0.006 (t +0.17), V4 +0.041 (t +1.10) (`entryk2.py`). None is distinguishable from zero. B's +12 bp for F1 is measured against a baseline the bot does not run. |
| 18 | Live-sample tables: V0-V4 first entries (63% / +51.6 bp ... ), stream 454/414/362/416/383, barrier 19/10/9 | **CONFIRMED** | Identical to B (`live_an.py`) | Includes +1.0%: V0 24/8/6, V4 19/5/14. On the live 38 the earliest entry is best; the tape says the reverse. B's reading "one rally" is fair. |
| 19 | What-if rows: V0 38% win (n = 56) vs V3 22% (n = 51) | **PARTLY** | Not re-run. Method check by reading `q2_whatif.py` | The sweep re-picks windows per variant. V3 windows start at 10:00 and later; V0 windows start at 09:31. They are different windows, not "the same windows minus the early ones". A 16-point gap on 51 and 56 windows is not a like-for-like contrast. |
| 20 | 21 trades: 12 at 2% or more from the open (5 won, -$669); 9 under 2% (8 won, +$1,639); V3 removes 7 early entries (+$39.05); 16 of 21 right at 15:40 | **CONFIRMED** | -$668.57 / +$1,638.77; 7 early, +$39.05, 4 wins; 16 of 21 | `chk4.py`. B did not state a test for the extension split. Fisher exact two-sided **p = 0.067** (5/7 vs 8/1). B's dismissal ("one rally, 90%") rests on the tape, which includes the sealed year; on masked tape the extension buckets are still flat (hit 50.1-50.5%; `ext_an.py`). So the dismissal stands. |
| 21 | Extension cap is not supported on the 8-year tape (hit 50.0-50.5% per bucket) | **CONFIRMED (masked)** | 50.3 / 50.1 / 50.5 / 50.2% (30 min); at least 2%: +1.69 bp, t = 1.77 | `ext_an.py` (1,763 sessions). |
| 22 | Forward power: 520 (V2), 540 (V4), 810 (V3), 1,330 (V1) sessions for t = 2; "at 100 sessions it can see 0.46 points"; "not in under about two years" | **PARTLY** | Masked and corrected: paired diff +0.131 / +0.138 / +0.103 / +0.073 pp, sd 1.63 / 1.69 / 1.68 / 1.56. Sessions for **expected t = 2**: V2 625, V4 604, V3 1,072, V1 1,798. For **80% power** (two-sided 5%): **1,225 / 1,185 / 2,102 / 3,524** | `tape_an2.py`. Three errors in B. (a) "t = 2" is 50% power. (b) The 0.46-point figure at 100 sessions uses 2.8 (80% power). The two numbers use different bars. At one bar (80%), B's own sessions are 1.96 times higher: about 1,020 to 2,600. (c) The effect is the best of five variants chosen after looking (winner's curse), and it includes the sealed year. Against a 09:35 baseline (row 17) the effect is about zero, so no session count reaches it. "Two years" should read "five years or more, if the effect exists". |
| 23 | Stream on tape is a coin flip (50.0-50.5%, +0.7 to +1.6 bp) | **CONFIRMED (masked)** | 49.9-50.5%, +0.6 to +1.6 bp at 30 min | `tape_an.py`. |
| 24 | Dead-family labels (section 4, 5) | **PARTLY** | See section 2 below | |
| 25 | Section 4 terciles: no input separates good from bad entries | **NOT RE-RUN** | | I did not rebuild the IV, skew, put/call or GEX joins. B discloses no multiple-comparison correction (about 12 cells x 6 inputs). |
| 26 | Spread by half hour ($30 at 09:30, $20-25 later); "$5 saved by waiting 30 min" | **NOT RE-RUN** | | B notes the 11:30 bucket is $30 again. Plausible, unchecked. |
| 27 | Partial option replay (13-15 of 21 lots graded; V3 +$45 after calibration) | **NOT RE-RUN** | | Read the script. It replays only lots the bot bought, on their recorded paths; it drops lots whose path ended before the delayed entry. B discloses this. |

---

## 2. Dead-family labels (`docs/audit/research/dead-families.json`, `vocabulary.py:283-292`)

| B label | My check | Verdict |
|---|---|---|
| Distance from the open = `direction_filters_on_tape` | The code predicate matches the feature `move_from_open_pct` (`vocabulary.py:284`). | CONFIRMED |
| F5 `long_term@ext2` is matched by that family | Same predicate. | CONFIRMED |
| F1 `skip30` is "next to `time_of_day_alone` by meaning, not by the code predicate" | `_time_of_day_alone` needs base `clock` or only `minute_of_day` (`vocabulary.py:229-231`). A `long_term` base with a window does not match. | CONFIRMED |
| "IV level against realised volatility" = `realised_volatility_regime` | B computed ATM IV level only. No realised volatility was computed. The family is "realised-volatility regime or a forecast". | **WRONG LABEL** |
| "The drive's chart state" = `price_bar_regime_classifiers` / `macd_rsi_threshold_forms` | Not tested. There are no `od_*` rows for `long_term` (B section 4.1). A label with no test behind it. | UNTESTED |
| "GEX, skew and IV change are not in a dead family: no result in the ledger closes them for `long_term`" | True of the 9 families in the JSON. False of the ledger: `LEDGER-what-has-been-tried.md:36` says "Options-flow/gamma/skew as direction predictors on 8 recorded sessions: **closed until 30+ forward tier-W sessions** (T05)". B had 16-17 sessions. Section 4 runs below the ledger's own reopening condition. B names T05 in the next sentence but still says "no result closes them". | **PARTLY WRONG** |

One more point. `dead-families.json`, family `direction_filters_on_tape`, says: "The one use of the unopened final tape year is already planned (Report 7, test 3)." B's scan used that year. See section 3.

---

## 3. The seal: what it is, how much was read, what it means

**What the seal is (M, from the repository).**
- `LEDGER-what-has-been-tried.md:20,35`: the final year 2025-09-17 to 2026-09-16 was "NEVER opened". Cheap directional filters on the tape are closed. "Reopen only with a new data tier ... or the unopened final year used ONCE for ONE frozen rule."
- `signal-scan-prereg-2026-10-16.md:125-131`: opened exactly once, only for survivors, rules frozen at 2025-09-16. The scan itself says it is "untouched, not virgin" (earlier studies printed "2024-on" and "last 250 sessions" slices).
- `money-research-2026-11-16.md:871` (Report 7, split rule 4): "No tape year is clean ... MACD/RSI, regime and context used it. So the tape only screens: failing kills, passing proves nothing ... The final tape year is spent once, on test 3 (L:35)." Review finding S9 (`:1594`) warns that "screening every rule on all 8 years opens the sealed final year".
- The adopted plan and code say the same: `LEARNING-LOOP-PLAN-2026-11-16.md:506` "tape to 16 Sep 2025 (the final year stays sealed)"; `src/tbot/shadow_learning/rules/research/prereg.py:124,518`.

**How much B read.** The whole year, not a slice. 251 sessions in every pooled figure (12.5% of sessions; 2,997 of 24,096 windows). The sealed year was also printed on its own ("last 12 months to Sep 2026", `q2_tape8y.py` last line). B then wrote "the slice agreed in direction for V2 to V4": that is a sealed-year result used as support.

**State of the seal before B.** Already partly spent for this rule family: the 5 Oct entry-timing study ran "follow the 0.30% first move" on all 2,014 sessions (`entry-timing.md:70-77`). `macd-rsi-2026-10-18.md:18` says "for the MACD/RSI family no tape year is clean". B's phrase "Treat that seal as spent for these rule forms" is correct but understates the extent.

**What it means for future tests (I).**
1. The ledger's one-time final-year test is gone for any rule that follows or fades the first move, uses the entry clock, or conditions on distance from the open. That is V1-V4, F1-F3 and F5. Report 7 test 3 (dealer-gamma sign as a conditioner of trend or reversal) conditions on the same move. Treat it as contaminated too.
2. Any new tape screen must mask at 2025-09-16 (plan S1, `prereg.py:124`). My masked loader is `tape.py`. B's scripts do not mask.
3. The 38 live sessions are also spent. B read the earlier tables first (B says so), designed V0-V4 after, and ran them there. They are in-sample.
4. Clean data is forward data only: sessions after 19 Nov 2026. The prereg (`signal-scan-prereg-2026-10-16.md:54`) names a purchasable slice, 17 Sep 2026 to the present, "a little less contaminated". The recorded Webull book is real-time only from about late October (row 3).
5. Do not cite "V4 t = 2.99 crosses Bonferroni". It does not (row 14).
6. B's trial count is far above Report 7's tape budget of 12 cells (`money-research:869`): 15 first-entry cells, 5 barrier cells, sub-period reruns, 8 extension cells on 3 samples. B says "I used more" without a count. Count at least 60 cells.

---

## 4. Missed by B

1. **The 15-minute drift.** Mean signed move +3.6 bp, t = 2.4 on windows, t = 2.3 on 38 day means (26 of 38 days positive). It is under the cost hurdle (about 22 bp), but it is the only nominal signal in the data, and B shows no test on it (row 6).
2. **38 "live" sessions are 22 real-time and 16 back-filled** (row 3).
3. **Baseline mismatch.** The tape V0 enters 09:31. The bot does not (row 17). This removes most of F1-F3's case.
4. **The +1.0% to +1.3% barrier change** after the first run, with the first result unreported (row 11).
5. **The 15:40 index bug** (row 14).
6. **The recall side of the rebuild.** 52 direction minutes on 19 Nov have no proposal. They were not checked against live. They do not change the hit rate (the rebuild is the rule's definition), but "equals live" is shown for precision only.
7. **Bar finality.** In about 10% of proposal cycles (128 of 1,294) the newest closed bar was not yet final. The rebuild reads it as if it was. Immaterial for the result (row 2).
8. **Fisher p = 0.067** for the 12-versus-9 extension split (row 20).
9. **The break-even is from n = 12** mixed-hold trades. A measured recompute from today's picks gives a lower bound near 22 bp, not 17.6 (row 9).
10. **A multiple-testing count.** None. Section 4.2 has about 12 cells for each of 6 inputs, no correction, and B draws "no order" conclusions from noise. That is the safe direction. The tape F-numbers are the unsafe direction.

---

## 5. What stands

- The direction rule has no usable hit-rate edge at 15 to 60 minutes (M, reproduced).
- The cost hurdle is about 20 bp; no measured stock-level edge reaches it (M).
- An extension cap is not supported by the tape (M, masked).
- No timing variant clears break-even (M). With the sealed year removed and the baseline set to 09:35, no variant beats baseline either (M, my numbers).
- B's own credences for F1-F3 (7% to 8%) are, if anything, too high given rows 16 and 17.

## 6. Counts

- Claims checked: 27 (rows 1 to 27).
- **CONFIRMED: 11** (rows 1, 2, 4, 5, 7, 13, 15, 18, 20, 21, 23). Rows 2, 13 and 15 carry notes.
- **PARTLY: 10** (rows 3, 6, 8, 9, 10, 11, 17, 19, 22, 24).
- **REFUTED: 3** (rows 12, 14, 16).
- **NOT RE-RUN: 3** (rows 25, 26, 27).
- Dead-family labels checked: 6. Confirmed 3. Wrong 1. Untested 1. Partly wrong 1.
- Missed items listed: 10.
