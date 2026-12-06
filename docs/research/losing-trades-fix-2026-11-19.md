# How to fix the losing trades: research report, 19 Nov 2026

Written 19 Nov 2026, 18:52 ET. Read-only research: no code, setting or order was changed. Your asks: 18:01:56 ET
("Do a detailed research on how we can fix this"), about 18:23 ET (today's three large losing trades) and about
18:25 ET (what data we can add to improve the prediction).

Sources, each checked by an independent refuter: `docs/research/losing-trades-2026-11-19/` (A autopsy of all 21
`long_term` trades, B entry direction and timing, C costs and execution, D published evidence, today's three losers,
and each `-refute.md`), `docs/research/data-to-add-for-prediction-2026-11-19.md` and its check `data-refute.md`.
Labels: **M** measured, **I** inferred, **O** opinion with a credence. Under 30 independent observations a number is
"insufficient"; under 10 it is "noisy".

## 0. The answer

1. **The entry rule shows no measured hit-rate edge.** `long_term` buys a call when TSLA is at least 0.15% above the 09:30 open, and a
   put when it is 0.15% below. Its direction was right 50.7% of the time over the next 30 minutes (230 of 454
   independent windows, 95% range 46-55%; 15 and 60 minutes the same) **[B, B-refute: reproduced]**. At 15 minutes
   the average move leans its way by 3.6 bp, about 5 times too small to pay the costs, and at option level the live
   pick against its mirror is still unresolved (+6.2 points, interval +0.1 to +15.1) **[B-refute]**.
2. **Today's three losses** were a normal reversal after a minute-3 entry (410 call), a flat market where the
   spread ate a small gain (350 put), and a put bought 12 minutes after the day's low before a 1.8% bounce (340 put)
   **[today-3-losers]**. The two big ones were large because each contract cost $785 and $930, so a -20% stop is $157 and $186 (the third, $945, lost $20).
3. **Costs matter under today's rule.** Over all 21 trades costs were about 12% of the losers' dollars, but 14 of
   those 21 trades ran under earlier rules (6 were held overnight). Under the same-day rule (19 Nov, 7 trades) costs were
   $141 against a gross gain of +$43.50 at the mid: 3.2 times the gross **[C-refute]** (one day: noisy).
4. **No tuning found in this study fixes it.** Stops, targets, give-back, entry delays, extension caps (the
   "late in the move" idea) and entries-a-day caps made the same or less on this data, or are dead ideas in the
   research ledger; a spread cap moves only $29-85 on 21 trades, in-sample.
5. **I found no published study that shows new data predicting TSLA's direction 15-60 minutes ahead after option costs** (a search, not proof of absence)
   **[data report, data-refute]**.

So the honest choices are: make each loss smaller (size), keep the data honest so later tests are valid, and
research a different entry signal in shadow before it touches paper. None of these is shown to make money.

## 1. Today's three losing trades [today-3-losers, M]

| Trade | Entry | What TSLA did | Exit | Main cause |
|---|---|---|---|---|
| 4 Dec 410 call | 09:33, the first minute the rule read "up" (+0.49%) | Peaked 2 minutes later, then fell 1.4% | Stop 09:54 at $5.95, **-$190.13** | Reversal after an early entry; the stop sold 33 s after the first cross (about $30) |
| 18 Dec 350 put | 10:46, 59 minutes into the "down" signal (entry time set by the risk rules, not the market) | Flat for 14 minutes | Your Sell 11:00 at $9.25, **-$20.13** | The $30 spread was bigger than the +$10 move at the mid |
| 18 Dec 340 put | 12:18, 151 minutes into the signal, -4.0% from the open, 12 minutes after the low | Rose 1.8% in 8 minutes | Stop 12:26 at $7.35, **-$195.13** | Bought the bottom of a fall just before the bounce |

The pattern "entries late in a move lose more" was pre-stated and tested on 430 independent windows: late 52.4% right,
early 52.1% (no difference); on the 21 trades p = 0.071 (not under 0.05). **Not supported** (it looks true on
today alone, 24 windows) **[today-3-losers §8]**.

## 2. Why `long_term` loses, all 21 trades [A, A-refute, C, C-refute]

| Cause | Share of the 8 losers' $1,491 | Still possible? |
|---|---|---|
| Held overnight, gap at the next open (4 trades) | 60% | No: same-day sale since 19 Nov. Its own benefit is not proven: the +$285 flips sign if one of two particular hold episodes is dropped, and CLAUDE.md's 88-lot, 20-day replay found same-day $1,916 worse on all days and $304 better on dense days (no stable sign) |
| Wrong direction (2 trades, both 19 Nov) | 26% | Yes: the coin-flip rule |
| A late reversal (1 trade) | 12% | Yes |
| Cost (1 trade, sold by hand) | 1% | Yes |

Whole record: 21 trades, 13 wins, +$970.20; 91% of it from three 12 Nov call lots. The stop overshoot was $278 in
total, but $224 of it is overnight gaps; the intraday part is $54 on three stops.

## 3. What does not fix it (tested here or dead in the ledger)

| Idea | Result | Source |
|---|---|---|
| Give-back rule for paper (any setting) | Every setting made $184-687 less than none (21 trades, re-based to same-day) | gap audit [C-refute] |
| Act on the faster price ticks between cycles | -$745 to -$975 on 21 trades | stale-candidates report |
| A tighter or different stop or target | Dead family `exit_tuning_on_current_entries` | ledger |
| Skip the first 30 minutes; wait 5-15 minutes for confirmation | No variant beats a 09:35 baseline on the masked tape (1,763 sessions, about 7 years); nothing improves live | [B-refute] |
| An extension cap (do not buy far into a move) | 430 windows flat; dead family `direction_filters_on_tape` | today-3-losers, [A-refute] |
| A spread cap per contract | Moves $29-85 on 21 trades (in-sample, a different bet, not only a saving); spread % does not separate losers from winners | [C, C-refute] |
| A cap of 1, 2 or 3 entries a day | -$466, -$217, -$12.50 on 21 trades (it removes winners too) | [C, C-refute] |
| IV, IV change, skew, put/call, gamma exposure | Insufficient: cells of 14-41 windows, no separation seen, not re-run by the refuter; the ledger keeps these inputs closed until 30 forward sessions (16-17 so far). The opening-drive state was not tested (no `long_term` rows) | [B, B-refute] |

## 4. What can help (each needs your word where marked; none is shown to make money)

| # | Change | What it does | Evidence | Your word | When |
|---|---|---|---|---|---|
| 1 | **Cap `long_term` at about $500 a contract** (today $1,000) | Halves the dollar size of each stop and each target. The ~$30 friction stays, so it doubles as a share of the target (22% to 44%). It trades less: a contract under $500 that passes the cost rule existed on 107 of 302 cycles today, against 258 under the $1,000 cap | Arithmetic on today's book [today-3-losers §6] | **Yes** (one paper setting) | After your word; test first as a shadow rule `long_term@cap500` |
| 2 | **Fresher prices for open lots (Q11, P1/P2)** | Fewer blind cycles for open lots on slow-data days: 25 of 30 held reads were skipped today (whole session). It would NOT have changed today's two big stops (both sold on fresh quotes; at most $9 on the 340 put). Its dollar benefit is not measured (credence 75% that it helps, inferred) | [A-refute, gap audit] | **Yes** (Q11) | Tonight if you say "Q11 yes" |
| 3 | **Grades and replays skip the re-saved old prices (N22 readers)** | Later tests stop grading on stale prices (what-if grades still differ from the live exit ladder on about a third of rows, a separate gap) | 14% of today's what-if grades flip on a fresh price [gap audit] | No | Friday |
| 4 | **Install the nightly learning loop (Q6)** | The shadow rules (`@cap500`, `@ext3`, `@skip30`, an inverse control) are judged every evening | Needed to measure anything forward; honest limit: telling a real timing edge from luck needs 1,185-3,524 sessions for 80% power, and none if the true effect is zero [B-refute] | Your action | Now |
| 5 | **Record the TSLA bid and ask sizes the vendor already sends (the parser ignores them today)** | A free new input to test later as an entry signal | Order-flow information decays within minutes in published work; credence 2-6% that it helps [data-refute] | No (record only) | Friday, a small build |
| 6 | **A new entry-signal research track, shadow first** | Look for a signal better than "up from the open" | No published or internal candidate yet | — | Later |

**StockTwits (a terms issue, not a fix):** its terms forbid automated extraction except with written approval or
through an approved API; the bot polls a keyless legacy endpoint every 60 s with no written approval, and whether that endpoint counts as an
approved API is unresolved, so it is possibly a problem. CLAUDE.md section 8 says such a source is off by default. Advice: switch it off until
approval exists **[data-refute]**. Needs your word (it changes the bot's sources).

**Market context (SPY, QQQ, futures) as an input only:** weak evidence (a correlation of +0.009 at one minute on 26 sessions, with zero inside its interval: no lead shown);
it needs your word because you asked today to remove SPY and QQQ requests **[data report]**.

## 5. Decisions for you (ids LF-1 to LF-5 in the plans)

| # | Decision | My advice |
|---|---|---|
| LF-1 | Cap `long_term` at about $500 a contract | Test it in shadow first (needs the loop, Q6); then decide |
| LF-2 | Switch off StockTwits until written approval | Yes |
| LF-3 | Record the TSLA order-book sizes (a small build, Friday) | Yes |
| LF-4 | Use SPY/QQQ/futures as an input only (no trading) | Not now: weak evidence |
| LF-5 | Start a new entry-signal research track | Yes, shadow only, no paper change |

## 6. What the checks corrected

- Earlier tonight I told you costs were the second cause and about a quarter of the target. Measured: about 12% of
  the losers over 21 trades, but 3.2 times the gross under today's same-day rule (one day).
- "The exit offer cost $0" was true by definition; the real cost is that 6 of 9 first offers at the target were
  declined **[C-refute]**.
- The held-price fix (Q11) would not have saved today's two big stops: both sold on fresh prices **[A-refute]**. Earlier in chat tonight I said it would have saved about $30 on the 410 call; that was wrong (that $30 is what selling at the first 5-second tick would have saved, and tick selling lost money overall).
- **A process mistake:** the entry study read the sealed final year of the 8-year tape (2025-09-17 to 2026-09-16)
  because my brief did not say to mask it. That one-time clean test is spent for timing, first-move and
  distance-from-the-open rules; only sessions after 19 Nov are clean for them now **[B-refute]**. Lesson logged in
  `docs/LESSONS.md`.

## 7. Not verified

Paper fills are not real-money fills. The cheaper-contract and $500-cap results are models on the recorded book.
The 21 trades cover 8 entry days (insufficient). The published-evidence and new-data sources were read partly
through search summaries; the checks confirmed the named papers exist; the new-data report had 4 wrong and 5 not-found claims out of 48; this report does not use them. Of the shadow rules named here only `long_term@inverse` is registered; none has run.
