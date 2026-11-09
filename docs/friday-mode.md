# FRIDAY-MODE (19 Oct 2026): a $1,500 contract, one trade a day, expiries to 90 days

Paper account only. A decision the operator took, a hypothesis, not a finding. Read the limits
(section 9) before the numbers. Language: ASD-STE100 Simplified Technical English.

**One fact the operator must read first.** The option text he chose said "so 74% of $500-$1,500
contracts pass". That figure is the flat-$60 row of the Part A table (a $60 tier applied to every
contract). The shipped rule is 4% of the price paid, so a $500 contract gets a $20 tier and a
$1,000 contract gets $40. Measured on the recorded books with the shipped rule: **5.5% of the
$500-$1,500 rows pass R6** (1.6% of $500-$1,000, 12.7% of $1,000-$1,500), against 0% at the flat
$12. At least one such contract passes in 94% of the snapshots. See section 6.

## 1. What the operator said

Each quotation below is copied from the build specification (`docs/audit/research/friday-mode-build.md`
section 0), with the date. Nothing is stitched across sentences.

19 Oct 2026:

> "why can you before lower priced once? can you make one trade per day profitiable trade max of
> 1500$ per contract and make money to seell?"

Asked whether to build a Friday paper mode, he chose "Yes, add capital to $5,000". The option text:

> "Paper only. Bot capital $1,000 -> $5,000; per-trade limit up to $1,500; max 1 new trade per day;
> expiries up to 90 days; take-profit and the 25% stop stay; flatten by 15:40 stays. Prod stays
> pinned to today's limits."

Told that the cost gate refuses every $500-$1,500 contract, he chose "Take-profit scales with price
(Recommended)". The option text:

> "Paper only. Take-profit = the larger of $12 and 4% of the price paid (a $1,500 contract sells at
> +$60). Cheap contracts keep $12. The gate scales the same way, so 74% of $500-$1,500 contracts
> pass. New dial, built and checked tonight. Prod unchanged."

Earlier the same day he chose to KEEP the earnings blackout R17 and the rich-expiry band 0.09. This
build touches neither.

## 2. What changed

| # | change | key | paper | prod | bounds (row and `TBOT_*` line) | rollback row to SET |
|---|---|---|---|---|---|---|
| 1 | take-profit scales with the price paid | `quick_profit_fraction` (new) | 0.04 | 0.0 (pinned) | 0.0 to 0.10 | `quick_profit_fraction` 0 |
| 2 | bigger contract | `max_cost_per_contract` | 1500 | 250 (ceiling) | 10 to 5000 | 250 |
| 2 | bigger day | `daily_trading_budget` | 1500 | 900 (ceiling) | 10 to 100000 | 900 |
| 3 | one new trade a day | `max_trades_per_day` | 1 | 1 (the lower number) | 1 to 500 | 15 |
| 3 | drive fire cap | `opening_drive_max_fires_per_day` | 1 | 1 (ceiling, as before) | 1 to 20 | 15 |
| 3 | MACD/RSI fire cap | `macd_rsi_max_fires_per_day` | 1 | strategy off | 1 to 15 | 10 |
| 4 | the drive's budget follows the float | (code, no key) | float in force | float in force, capped by the 250 ceiling | | |
| 5 | expiries to 90 days | `max_dte` | 90 | 45 (ceiling) | 0 to 365 | 45 |
| 5 | chain fetch warm band | `chain_warm_max_dte` (new) | 90 | 60 (ceiling) | 45 to 120 | 60 |
| 5 | recorder band | `option_book_max_dte` | **105** (the brief said 90) | 60 (ceiling) | 0 to 365 | not a rollback row (clear a stale 60) |
| 6 | the blind spot (a defect) | (code, no key) | | | | |

Eight rows are the documented rollback (`config.FRIDAY_ROLLBACK`) and `standing_rollback_rows` keeps
them through a bare `config_sync --apply`. All nine old values live in one place,
`config.PRE_FRIDAY`; the prod ceilings and the prod pin read from it. `PREVIOUS_CAPS` (the 13 Oct
record) is not edited.

**Why 105 and not 90.** `tests/test_option_book.py::test_the_recorded_band_contains_the_band_the_engine_can_trade`
requires the recorded band to be strictly wider than the traded window (a record that stops where the
rules stop cannot question them). 90 sits on `max_dte` 90. 105 is the same 15 days of margin the 45 / 60
pair had, and it records every expiry the bot may buy.

Unchanged by decision: R17, `opening_drive_rich_premium_max` 0.09, the 25% stop, the 15:40 flatten,
the one-hour hold rule, the multiple 4, the $12 floor.

## 3. Item 1: one function for the take-profit

`tbot.risk.exits.quick_profit_target(dollars, fraction, price_paid)` returns
`max(dollars, fraction x price_paid x 100)` in dollars a contract, rounded to a hundredth of a cent.
A missing or unreadable price, or an unreadable fraction, returns the flat `dollars`: unknown is not
zero, and here the safe answer is the old tier.

| reader | where | price it passes |
|---|---|---|
| exit ladder, quick-profit rung | `exits.should_exit` | the price paid (the fill) |
| R6 and every pre-ranking caller | `cost_gate.single_leg_target` through `_tier_target` | the buy limit |
| positions panel | `api.positions` | the price paid |

`ExitRules.quick_profit_fraction` is 0.0 by default, so a bare `ExitRules()` (every test, the replays,
the Strategy Lab) decides as before. `app.build` hands the engine the configured fraction. A hand-built
cost-gate configuration that lacks the key reads 0.0 (the stated conservative answer), never 0.04.

What the rule means. For a contract above $3.00 a share, the gate's friction ceiling is
`0.04 x price x 100 / 4`, which is `price` in dollars. So a contract above $300 passes R6 only if its
spread is at most **1% of its ask**. Contracts under $300 keep the $3.00 ceiling.

MACD/RSI lots: the exit sells at `max(macd_rsi_take_profit_dollars, fraction x price paid x 100)`
(`profit_target_rules` replaces the floor, the fraction stays). R6 judges the MACD/RSI candidate on
the global tier `max($12, 4%)`, so R6 is never looser than the exit for such a lot, and the two are one
number from a $750 contract up.

The boot logs the fraction with its source and, in the cost-gate sentence, the ceiling the dearest
contract is held to: "a $15.00 premium (a $1,500 contract, the per-contract cap) is admitted with
friction up to $15.00".

## 4. Items 2, 3, 5: the numbers, and what stops them on prod

* `max_cost_per_contract` and `daily_trading_budget` had no prod ceiling (Part A ran it: a prod
  profile asked for 1500 and got 1500). Both are now in `PROD_CEILINGS`. **Zero is no limit in R16**
  (`if max_contract`, `if budget`), and `min()` keeps a zero, so `config._PROD_ZERO_IS_NO_LIMIT` treats
  a zero on these two keys as loose on prod and replaces it.
* `max_trades_per_day` is R16's one account-wide counter. It counts FILLED entries, is re-seeded from
  the ledger after a restart, and never counts an exit. A filled entry that is then stopped out has
  used the day's trade: there is no second try. A lot opened this morning and sold at noon still
  counts. Prod takes the lower number (1) by the precedent of 13 Oct 2026; this tightens prod. Tell
  the operator: it is not a pin to today's 15.
* `chain_warm_max_dte` is wired at `app.py` (`SelectionBand(warm_max_dte=...)`). The hot band stays 45.
  Part B measured: warm-only to 90 adds no hot request; a hot band of 90 would add about five and
  the live scan already reaches its 9.0 s budget on 15% of scans. (That figure is this measurement's
  own, taken when `BUDGET_S` was 9.0; the constant was raised to 10.0 on 3 Nov 2026 after-close for an
  unrelated reason -- see that constant's own docstring in `webull_chain.py` -- so a fresh measurement
  would read a different percentage against a different ceiling.)
* A boot WARNING names a window wider than the chain fetch (`max_dte` over `chain_warm_max_dte`):
  those expiries are in the window and are never fetched.

## 5. Items 4 and 6

**Item 4.** `lab_budget`, `drive_budget`, `DriveFilter.build`, `select_contract`, `drive_funnel` and
`arm_picks` take an optional `float_in_force`. The desk cap becomes
`min(max(capital, float) x fraction, max_cost_per_contract)`. It never lowers the declared budget and
ignores a float that is not a finite positive number. Writer: `Application._apply_capital_events` and
the boot replay set `Portfolio.float_amount`. Reader: `app._float_in_force(state)` at both live sites
(the drive and MACD/RSI). Restart: the replay rebuilds the float from the ledger. Venue: the float is
one book. Without the argument the result is byte for byte the old one. Research tools that replay a
recorded day (`cost_alternatives`, `entry_arms`) do not pass it, on purpose: they use the declared
capital.

**Item 6, the defect.** `assess_volatility` read an expiry only up to 45 days; the market view and R10
did not pass the configured `max_dte`. An expiry past 45 days had no reading, and `_is_rich` read that
as "not rich". Now `volatility.reading_dte(max_dte)` (never narrower than 45) is passed at both call
sites, and `DriveFilter.not_rich` refuses an expiry that a supplied surface holds no reading for, by
name: "no volatility reading for 18 Dec". Three limits, stated:

* `vols=None` (a replay or research caller that supplies no surface) is not judged, as before. The
  live drive does not run without a view.
* A reading that exists but has no realised baseline (no daily closes) is still UNKNOWN richness and
  is not refused. That is a missing baseline, not a missing expiry. Pinned by a test.
* The existing test that asserted the opposite premise
  (`test_an_expiry_with_no_volatility_reading_is_not_treated_as_rich`) was renamed and its first half
  inverted. The test-double view now carries a fair reading for the chain's expiry.

## 6. Measurements (the gate, not a profit forecast)

Source: copies of the recorded option book (`webull_chain` only, 25 Sep to 19 Oct 2026, 17 sessions,
3,873 snapshots, 2.35 M rows). Filter: bid above 0, ask above bid, R3 (spread at most 5% of mid, open
interest at least 200, mid at least $0.50), delta band 0.08 to 0.65. R6 is `cost_gate` at the ask
rounded up to the tick. The vectorised verdict was checked against `tbot.risk.cost_gate` on 4,000
random rows: 0 disagreements.

| contracts priced | rows | pass at the flat $12 | pass at 4% of the price | snapshots with at least one (4%) |
|---|---|---|---|---|
| $500 to $1,000 | 230,646 | 0 (0.0%) | 3,657 (1.6%) | 2,178 |
| $1,000 to $1,500 | 126,680 | 0 (0.0%) | 16,054 (12.7%) | 3,517 |
| $500 to $1,500 | 357,326 | 0 (0.0%) | 19,711 (5.5%) | 3,623 of 3,873 |

Share of the $500-$1,500 rows that pass, by fraction: 0% 0.0, 2% 0.1, 3% 1.2, **4% 5.5**, 5% 19.8,
6% 36.5, 7% 52.4, 8% 67.5, 8.5% 71.5, 9% 75.4, 10% 82.3. The bound is 0.10. A flat $60 tier on every
contract gives 74.0%, which is the figure in the option text; a fraction of about 9% would give the
same share. The shipped 4% is the operator's choice and is not changed here.
Contracts under $300 give identical verdicts with and without the dial (asserted in the probe).

The 18 Dec 2026 contract on the 19 Oct book (131 sampled snapshots; realised volatility 32.41%, the
figure Part B derived, a model):

* The old call (default 45 days) holds no reading for 18 Dec. With `reading_dte(90)` it does: premium
  +8.4 to +10.0 points, median +8.9, against the band +9. At 19:59 UTC the premium is +8.72.
* At the last snapshot 38 of 46 calls fail `cost`, 20 fail `delta`, 19 `liquidity`, 11 `budget`.
* Contracts that pass every stage (cap $1,500, window 90, 4%): calls 11, puts 5, in 14 of 131
  snapshots. At the flat $12 (the same cap and window): 0 of 131. At the pre-Friday settings: 0 of 131.
* When a pick exists it is the highest delta: median $1,370, |delta| median 0.36.

This measures what the gate lets through. It says nothing about whether such a trade makes money.

## 7. Deployment order

1. Merge (while the market is closed).
2. Clear BY NAME every settings row seeded from an old default. The local cache of 19 Oct 12:12 ET
   holds seven (the live table was not read):
   `python -m tbot.storage.config_sync --apply max_cost_per_contract daily_trading_budget
   max_trades_per_day opening_drive_max_fires_per_day macd_rsi_max_fires_per_day max_dte
   option_book_max_dte`. Run the dry run first; clear only the rows it names. A bare `--apply` would
   clear `option_book_max_dte` only: the six old-key rollback rows are kept on purpose and the dry run
   says they may be stale (`OLD_KEY_ROLLBACKS`).
3. The deposit (not code), after 16:00 ET: `python -m tbot.capital add 4000 --allow-large --note
   "<operator's words>"`, then read `/api/account`. Reverse: `remove 4000 --from-float`.
4. A blue-green restart while flat. The boot names any stale row at ERROR.

## 8. Rollback (no deploy): SET these rows, then restart

`quick_profit_fraction` 0, `max_cost_per_contract` 250, `daily_trading_budget` 900,
`max_trades_per_day` 15, `opening_drive_max_fires_per_day` 15, `macd_rsi_max_fires_per_day` 10,
`max_dte` 45, `chain_warm_max_dte` 60 (or the `TBOT_*` lines). Do not delete them: the built-in
defaults are the mode, so a deleted row re-seeds it.

## 9. Not claimed

* No edge and no profit. The repository's evidence on long-dated contracts is negative (M5: burden
  21.6 bp at 31-60 DTE against 9.2 bp at 0-2 DTE; credence that a long-dated system makes money
  0.5%). A 31-60 DTE call nets -$13.7 ($250) and -$32.3 ($1,000) a trade over 30 minutes there.
* The 49-trade record that chose the $12 tier was on cheap contracts. The hit rate of a +4% target on a
  $1,500 contract is unmeasured.
* The give-back rung's gate is a flat $5. On a $1,500 contract with a $15 spread it can sell a gain on
  a move smaller than the spread. This build does not change it. Watch it.
* Warm quotes are minutes old (median 183 s on 19 Oct). How well `reprice` cures a 3-minute-old far
  quote is not measured.
* Nothing was run against the venue. The paper venue's fills of a contract past 45 DTE are unknown.

## 10. Tests

`tests/test_friday_mode_blind_spot.py`, `tests/test_friday_mode_take_profit.py`,
`tests/test_friday_mode_capital.py`, `tests/test_friday_mode_one_trade.py` (the real `Engine.tick`, two
proposers, a closed lot, a restart) and `tests/test_friday_mode_float_live.py` (the proposer's own
function on a $5,000 book and a $1,000 book). Every new test fails when its defect is put back (63
mutants, each file restored and checked by sha256). Premise changes (equal or stronger assertions, each says why) in
`test_config.py`, `test_the_operator_caps.py`, `test_prod_profile.py`, `test_opening_drive.py`,
`test_risk_rules.py`, `test_macd_rsi_config.py`, `test_macd_rsi_wiring.py`,
`test_quick_profit_fix_config.py`. `tests/legacy_friday.py` pins the nine old values for tests whose
subject is not these nine.
