# DEFAULT-BAND: the opening drive's rich-expiry skip admits up to +25 points on paper

Built 16 Oct 2026 on `ac71dd1` (base_tsla). A money-path change: it decides what the opening drive
may BUY. **Not claimed: profit.** The record shows no edge; admitting a trade is not predicting it.

## The decision (the operator's words, verbatim)

14 Oct 2026: "increase the price, just make it like maximum of $250 where you can buy per each
contract." and "Don't get this down, just make it like $250 or $300 minimum, but like it can max by,
so that we find all the different dogs [deals]." and, on 13 Oct, "If it is not able to buy, then
there's an issue with your thing, right?"

## The problem, as measured by the lead (not re-measured here)

The drive's rich-expiry skip (`opening_drive_rich_premium_max`, paper default 0.09 = +9 volatility
points over the 21-day realised baseline, bounds 0.05 to 0.25, prod pinned to 0.05) refused every
contract on 14 Oct (75+ cycles, 0 orders; the least rich legal expiry read +9.3 to +11.5) and again
on 16 Oct (a -4.9% day, least rich +14.5). A read-only replay
(`docs/audit/research/arms-replay-2026-10-14.md`) found richer contracts did NOT lose more over an
hour (the opposite sign, confounded with days-to-expiry and delta, 7 clusters, below the 30-
observation floor), so the skip was never protecting anything that was measured. That is "no
evidence the skip helps", not "evidence that richer wins". The per-contract dollar cap
(`max_cost_per_contract` $250) is NOT what binds (a $330 cap bought the same contract as $250 in 9 of
9 sessions) and is not touched.

## What changed

| item | before | after |
|---|---|---|
| `opening_drive_rich_premium_max` paper default | 0.09 | **0.25** (the top of its range) |
| same key, prod / any real-money credentials | pinned 0.05 | pinned 0.05 (unchanged, every door tested) |
| `FAIR_BAND`, signal desk, scoring, R10 | 0.05 | untouched (`volatility.py`, `signal_desk.py`, `risk/rules.py`, `opening_drive.py` byte-identical to base) |
| a settings row below the default | 0.05 kept "on purpose"; 0.07 / 0.09 cleared as drift | **every legal row below the default is kept by a bare `--apply` and named at WARNING as EITHER the rollback OR a seeded copy** |
| `max_trades_per_day` on prod | unclamped (a row or line of 500 passed) | `PROD_CEILINGS` min at 15 (PROD-PINS-2) |

Files: `src/tbot/config.py` (default, `PROD_CEILINGS`, `standing_rollback_rows`, new
`AMBIGUOUS_ROLLBACK_KEYS`, `SEEDED_OR_ROLLBACK_WORDS`, `rich_band_row_is_below_default`,
`RICH_BAND_PREVIOUS`, `_PROD_ZERO_IS_NO_LIMIT`), `src/tbot/risk/cost_gate.py` (the READING only),
`src/tbot/storage/config_sync.py`, `src/tbot/app.py` (one WARNING), `src/tbot/web/static/index.html`
(draws the new field), comments in `config_table.py` and `drive_next_best.py`. The cost gate's DECISION
code (`friction_ceiling`, `cost_gate`, `passes_cost_gate`, `single_leg_target`, ...) is AST-identical
to base; only `_rich_band_reading`, `_RICH_BAND_WHAT`, a new `_rollback_values_text` and one argument
passed through `cost_gate_reading` changed.

## The stale-row hazard (the trap), and the deployment order

The live settings table already holds `opening_drive_rich_premium_max` = 0.09 (seeded at boot as a
copy of the old default; the config cache shows it). A settings row OUTRANKS a default. So a host that
merges this change and restarts with that row keeps skipping at +9 and looks as though it chose to.
`standing_rollback_rows` used to make it worse by calling a row at 0.05 "kept on purpose, nothing to
clear".

Now, for any legal row (0.05 to under 0.25) on a paper host:

* **The boot** logs, at WARNING and every start, `RICH BAND ROW BELOW THE NEW DEFAULT: ... This row is
  EITHER the operator's rollback (set it to go back; nothing to do) OR a copy an earlier boot seeded
  (then the new value is NOT running), and a value cannot say which. While it stands this process
  skips an expiry more than +9 points over realised, where +25 was decided. A bare --apply keeps it.
  Clear it by name: python -m tbot.storage.config_sync --apply opening_drive_rich_premium_max. Then
  restart.` The same sentence (one constant) the drive trigger's rows use.
* **`config_sync`** describes the row in those words, a bare `--apply` KEEPS it ("a bulk clear must
  never undo a rollback") and says so, the read-only check exits non-zero while it stands, and naming
  the key clears it.
* **The Switches page** draws the same sentence (`rich_band.stale_row`).
* An environment line is not a stale row (nothing seeds it): it is described as the operator's
  rollback. A prod host is not told to clear a row its profile clamps anyway.

**Deployment order: merge, clear that row by name, then start the new process.**

    python -m tbot.storage.config_sync --apply opening_drive_rich_premium_max

## Rollback (no deploy)

SET the row (or `TBOT_OPENING_DRIVE_RICH_PREMIUM_MAX`) to 0.09 or 0.05, then restart. Set, not clear:
the built-in default is the decision, so deleting the row re-seeds 0.25. A row you set will then be
named at every boot as above (it cannot be told from a seeded copy); that is the price of the key
having an old default.

## What the boot and the page now say

The default boot line is a WARNING: "the opening drive WILL BUY an expiry the volatility surface calls
rich: up to +25 points of volatility over the stock's realised ... A decision to buy a richer expiry,
not a measured gain: the RICH-FREQUENCY study put the part above the +5 line at about $10 to $16 of a
$100 ask, a figure taken from that study and not re-measured for +25, and a read-only replay found
richer contracts did not lose more over an hour (confounded ..., below the thirty-observation floor),
which is not evidence that they win. Rollback: set opening_drive_rich_premium_max to 0.09 or 0.05 and
restart." The worked example (the funnel note's 390 call) is arithmetic, not a measurement; at +25 the
whole of that far-wing example's value is volatility (the repriced value rounds to $0.00), which the
line states as a relative-value reading, not a forecast.

## Replay: the 14 Oct 10:47 ET recorded chain (spot 368.88)

`scripts/default_band_replay.py` (read-only, no network) on the parquet copy of the book, with the
bot's own `assess_volatility` and a synthetic closes series calibrated so the bot's own `realised_vol`
reads 29.3% (the series is synthetic; the book is real). Legal expiries read +9.8 (19 Oct) to +22.7
(23 Oct) over realised, and the nearest, 16 Oct, +11.6.

* **Base `ac71dd1`, default band +9:** up (call) -> **NONE** ("0 left after the rich-expiry skip (607
  reached it; least rich: 19 Oct is +9.8 pts over realised, the band is +9)"); down (put) -> NONE.
* **Head, default band +25:** up -> **TSLA261016C00382500** (16 Oct, 2 DTE, delta +0.198, bid/ask
  1.57/1.59, cost $159, premium +11.6 pts, friction $2.00, decay 59% of premium a day, spread 1.3%);
  down -> TSLA261016P00355000 (delta -0.171, ask 1.45, friction $3.00, decay 60% a day). The pick is
  what the drive's unchanged ranking gives: the nearest legal expiry that holds anything buyable, the
  highest |delta| in it; the cost gate ($3.00) and the $250 budget still bind.
* The +25 band admits 16 Oct (+11.6), 19 Oct (+9.8) and 23 Oct (+22.7), the three expiries that hold
  a contract passing every other stage (4, 4 and 2 calls); the other legal expiries (+10.8 to +21.0)
  hold nothing buyable.
* Synthetic sweep on the same book (every legal expiry over the old band): least rich +9.5, +14.5 and
  +20 -> the 16 Oct call; +24.9 -> the 19 Oct call; **+25.1 and +26 -> NONE** (refused).

## Differential against `ac71dd1`

`scripts/default_band_differential.py`: 2,500 seeded surfaces (calls and puts, 0-DTE, in-window and
past-window expiries; readings absent / FAIR / in the old band / between the bands / past the new one /
exactly on a band / RICH-but-unreadable) x 5 explicit bands x 2 sides, `git archive ac71dd1 src`
against this tree.

* Explicit bands 0.05, 0.07, 0.09, 0.13, 0.25: **25,000 of 25,000** picks identical to base. With the
  band set explicitly to 0.09 the head equals the base on every surface.
* Shipped defaults (base 0.09, head 0.25): on the 942 surfaces with no legal expiry reading between +9
  and +25, **1,884 of 1,884** picks identical; on the 1,558 surfaces with one, the pick changed in
  1,815 of 3,116 and stayed in 1,301 (an expiry in between that holds nothing buyable, or an earlier
  one already chosen). The picks differ only where some legal expiry reads between +9 and +25.

## PROD-PINS-2

`max_trades_per_day` is 15 on both profiles and was clamped on neither. It is now in `PROD_CEILINGS`
as a `min` at 15 (a literal; the paper value). **This changes nothing on paper.** On prod, a row or
line of 500 gives 15, a stricter value stands, and exactly 0 (R16's "no limit": `if max_trades and
...`) is also clamped to 15 (`_PROD_ZERO_IS_NO_LIMIT`) because it is looser than the ceiling; a
negative (refuse everything) is kept. NaN and infinity are clamped as for every ceiling. A string or a
list in a hand-built configuration is skipped by the clamp, as for every existing ceiling key.

## Tests (named after the mistake)

`tests/test_default_band.py` (new, 79 cases): the drive bought nothing on a day every expiry read over
the old band; bought to +25 and refused +26 (binary-exact edge); the recorded books; a prod profile
ran the paper band at every door; a seeded 0.09 row outranked the new default in silence (end to end,
then cleared by name and the new default runs); the band rollback row was cleared by a bare apply;
the boot warning described round two's nine points; the Switches page; `max_trades_per_day` was
unclamped on prod (every door) and its zero / junk cases. Re-aimed existing tests are listed in the
hand-off report with the reason for each.

## Risks and what is not known

* A decision, not a finding. At +25 the drive may buy a contract priced 25 points over realised; the
  cost per point (about $10 to $16 of a $100 ask above the +5 line) is the RICH-FREQUENCY study's
  figure, was not re-measured for +25 and is not known to be linear.
* The replay's pick sits at 59% decay a day with friction $2.00 against the $3.00 ceiling; the
  record is short and shows no edge (the repository's own tape: 1-DTE expectancy -$7.75 a trade).
* A row below the default now warns at every boot, including a deliberate rollback. That is the
  honest price of an old key.
* On a prod host holding a paper-shaped row, `config_sync`'s settings-table line (which does not know
  the profile) still says "the new value is NOT running"; the profile's pin is what applies there.
* Not verified here: a live boot against the real Postgres-backed settings table (no network, no
  credential, no touch of the live bot).
