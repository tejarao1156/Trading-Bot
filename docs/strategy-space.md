# Strategy space (STRATEGY-SPACE), paper only

Design for the "strategy space": the 50 example strategies of
`quantjourney-bt` (https://github.com/QuantJourneyOrg/quantjourney-bt,
Apache License 2.0) shown one box each on a read-only **Strategies** page.
Their entry signals run on TSLA bars, are validated on past data, and are
shadow-tracked live. A selector buys **one** contract for the best strategy
that has earned it, sells through the bot's own exit ladder, then ranks again.

Status of this document: **pre-registration**. Every rule below was written
before any backtest ran (Tue 3 Nov 2026, about 00:40 ET). A rule changed
after the results are seen must say so, with the date and the reason.

The operator's own words are in section 11.

---

## 1. Scope

- **In:** 50 gallery entries (O01-O20, W01-W25, WF01-WF05) as catalog boxes;
  18 of them as live signals (section 3); the bot's 4 existing strategies as
  read-only boxes; an offline backtest; a live shadow book; a selector that
  places at most one strategy-space position at a time; one dashboard page.
- **Out:** the quantjourney-bt library itself (not a dependency, see J9 in
  the status file); the gallery's own order types and protective exits (the
  bot's exit ladder replaces them); any change to the bot's existing
  proposers or exits.

## 2. Common signal rules (apply to every strategy)

1. **Closed bars only.** A bar is used only when it has closed. A signal
   never reads the bar that is still forming.
2. **Bars.** 1-minute bars come from the bot's live bar source. 5-, 15-, 30-
   and 60-minute bars are built from closed 1-minute bars, anchored at 09:30
   ET, regular session only; a higher bar is closed only when its last
   1-minute bar has closed. Daily bars are regular-session bars of completed
   sessions; today's daily bar is not closed until the session ends. Weekly
   bars are completed Monday-Friday weeks. Early closes (13:00) come from the
   exchange calendar, never a hard-coded list.
3. **Indicators** use the gallery's own definitions, verified line by line
   against the source file, not recalled (for example: the RSI smoothing,
   the EMA seeding and `adjust` flag, and the standard-deviation `ddof` of
   the Bollinger band). The catalog cites the source lines for each one.
4. **Warm-up.** Until enough closed bars exist, a signal is **refused**: it
   returns no direction and a reason ("warm-up: need 51 daily bars, have
   40"). It is never estimated, and missing data is never filled in.
5. **Fire rule (edge-triggered).** A strategy fires on the closed bar where
   its entry condition holds **and did not hold on the previous closed bar**
   of the same timeframe. It fires again only after the condition has been
   false on at least one closed bar.
   - Counter-case: RSI stays under 30 for five 5-minute bars. It fires
     **once**, on the first of those bars, not five times.
   - Counter-case: RSI goes 29, 31, 29. It fires **twice** (bars 1 and 3).
   - Counter-case: a restart during the session must not fire again for an
     event that already fired. Fired events are stored on disk, keyed by
     (strategy, side, bar end time).
6. **Direction.** The gallery's long entry buys a **call**. Its declared
   mirror (section 3) buys a **put**. Evidence is kept per side; the two
   sides are separate hypotheses.
7. **Daily and weekly events** are detected at that bar's close and are
   actionable on the next session from **09:45 to 10:00 ET**. The backtest
   enters on the 09:45 bar. **Intraday events** are actionable for **2
   minutes** after their bar closes; the backtest enters on the next 1-minute
   bar. A fire the selector cannot take inside its window (a lot is open,
   the cap is reached) **expires**: live entries must match what the backtest
   measured, so a stale signal is never bought late. The shadow book still
   records every fire. (Declared, not tuned: the opening drive owns the first
   minutes, when the spreads are widest.)
8. **Exits are the bot's own ladder** (`should_exit`: take-profit tier,
   give-back, stop, trend exit, hold limit, session flatten). The gallery's
   protective exits (stop %, trailing %, bracket %, bar-count exits) are
   order mechanics, so they are not used. Each box says so.
9. **Parameters are exactly as the gallery wrote them.** Nothing is tuned on
   TSLA. The gallery's own WF04/WF05 files say an in-sample optimum "should
   never be trusted".

## 3. The 18 adapted signals (pre-registered)

`x` = cross. "crosses above" = condition true on this closed bar and false
on the previous one (rule 5).

| ID | From (and SAME AS) | Bars | Call fires when | Put (mirror) fires when | Warm-up |
|---|---|---|---|---|---|
| S-SMA2050D | O01 (O06, O08, O09, O11, O12, O18) | daily | SMA20 crosses above SMA50 | SMA20 crosses below SMA50 | 51 sessions |
| S-RSI35D | O02 (O13) | daily | RSI14 crosses below 35 | RSI14 crosses above 65 | 15+ sessions |
| S-RSI40D | O03 | daily | RSI14 crosses below 40 | RSI14 crosses above 60 | 15+ sessions |
| S-PULLBACK | O04 | daily filter + 1-min | prior close > SMA50 (daily) and a 1-min close ≤ 0.99 × prior close; first time this session | prior close < SMA50 and a 1-min close ≥ 1.01 × prior close; first time this session | 51 sessions |
| S-BRK20D | O05 (O07) | daily level + 1-min | a 1-min close > 1.002 × highest high of the prior 20 sessions; first time this session | a 1-min close < 0.998 × lowest low of the prior 20 sessions; first time this session | 20 sessions |
| S-RSI38D | O10 | daily | RSI14 crosses below 38 | RSI14 crosses above 62 | 15+ sessions |
| S-RSI30M5 | O15 | 5-min | RSI14 crosses below 30 | RSI14 crosses above 70 | 15+ bars |
| S-BRK12M30 | O16 | 30-min level + 1-min | a 1-min close > 1.001 × highest high of the prior 12 closed 30-min bars (edge on 1-min closes) | a 1-min close < 0.999 × lowest low of the prior 12 closed 30-min bars | 12 bars |
| S-MOM126D | O19 (W23) | daily | 126-session return turns positive | 126-session return turns negative | 127 sessions |
| S-DON55D | O20 | daily | close > highest high of the prior 55 sessions | close < lowest low of the prior 55 sessions | 56 sessions |
| S-SMA50200D | W01 (W02, W10, W17) | daily | SMA50 crosses above SMA200 | SMA50 crosses below SMA200 | 201 sessions |
| S-RSI35W | W03 | weekly | weekly RSI14 crosses below 35 | weekly RSI14 crosses above 65 | 15+ weeks |
| S-RSI35M15 | W07 | 15-min | RSI14 crosses below 35 | RSI14 crosses above 65 | 15+ bars |
| S-EMA921M1 | W08 | 1-min | EMA9 crosses above EMA21 | EMA9 crosses below EMA21 | 21+ bars |
| S-SMA1030H1 | W09 | 60-min | SMA10 crosses above SMA30 | SMA10 crosses below SMA30 | 30 bars |
| S-BB20D | W21 | daily | close crosses below the lower band (SMA20 − 2σ) | close crosses above the upper band (SMA20 + 2σ) | 20 sessions |
| S-MACDD | W22 | daily | MACD(12,26) crosses above its signal(9) | MACD crosses below its signal | 35+ sessions |
| S-MA63252D | W25 | daily | MA63 crosses above MA252 | MA63 crosses below MA252 | 253 sessions |

18 strategies × 2 sides = **36 hypotheses**.

Mirrors are symmetric about the gallery's own rule: RSI thresholds about 50
(35 ↔ 65), price levels about the reference (0.99 ↔ 1.01, high ↔ low),
crossovers in the opposite direction.

Known overlaps (stated so nobody reads them as independent evidence):
S-RSI35D, S-RSI38D and S-RSI40D fire on mostly the same sessions;
S-BRK20D and S-DON55D are the same idea at two lengths.

## 4. Evidence tiers (never blended)

- **Option tier** — recorded option books: the contract this bot's own
  selector would pick, bought at the recorded **ask**, sold by the real
  `should_exit` ladder at recorded **bids**, fees charged. Dollars per
  contract. Short history (the recorded window only). The **live shadow
  book** (section 6) uses exactly this method on live quotes, so its closed
  trades join this tier.
- **Underlying tier** — TSLA price only, full history: the signed underlying
  return from the entry bar to min(entry + 60 minutes, 15:40 ET), minus a
  friction hurdle `h` in basis points. `h` is measured from the recorded
  books (median round-trip spread of the contracts the selector picks,
  divided by delta × underlying price, plus fees), and the measured value is
  stated with its date range. This tier says whether the direction holds,
  not what the option earned.

Each number on the page and in the results file carries its tier, its date
range and its count.

## 5. The gate and the ranking (pre-registered)

For one strategy side, with per-fire outcomes `x_i` in its **decisive tier**
(the option tier if it has 30 or more closed trades, otherwise the
underlying tier):

- **ELIGIBLE** only if all hold:
  1. `n ≥ 30` (CLAUDE.md section 5 sample floor);
  2. `mean(x) − z · sd(x) / √n > 0` with **z = 2.77**, the one-sided bound
     after a Bonferroni correction over 36 hypotheses at a 10% family-wise
     error rate;
  3. underlying tier only: the mean is positive in at least **60%** of the
     folds that hold 5 or more fires (stability across time, the WF01/WF02
     idea; nothing is fitted, so every fold is out of sample). Folds are
     **calendar years** for daily and weekly strategies and **calendar weeks**
     (Monday-Friday) for intraday ones, because intraday history is far
     shorter. A side with fewer than 2 qualifying folds fails this check.
- **INSUFFICIENT** if `n < 30`. **NEGATIVE** if the bound is not above 0.
- **Ranking** among eligible sides that fire this cycle: option-tier
  eligibility outranks underlying-tier eligibility, because money evidence
  beats direction evidence. Within a tier, rank by the unit-free score
  `mean/sd − z/√n`. Ties break on the signal's own strength.
- Expect the gate to refuse most or all sides on day one. That is a result,
  not a fault (section 10).
- **Refinements, 3 Nov 2026.** Made in review round 1 of the evidence code,
  before any backtest or shadow result was read. They only make the gate
  stricter. Each one is said in the verdict's note and pinned by a test.
  1. If every sample is identical (sd = 0), the status is INSUFFICIENT,
     whatever the sign. The written bound would equal the mean. A constant is
     not a P&L sample.
  2. A side that fails the fold check is NEGATIVE, even when its bound is above
     0. `Status` has no value for it. The note says "fold check failed". The
     page must show the note next to the status.
  3. If the file gives no fold counts, every listed fold counts as a fold with
     5 or more fires. The note says so. The backtest writer always gives the
     counts.

## 6. The live shadow book

- Every firing side opens a **shadow trade**, traded or not: the contract the
  selector would buy for that direction (cost gate and affordability applied
  first, "rank only what you can buy"), entry at the current **ask**, exit
  when `should_exit` says so at the current **bid**, fees charged.
- A side with no affordable contract that passes the cost gate opens no
  shadow trade, and the box says why.
- The portfolio rules (R16, R17, R21, the strategy space's own one-position
  limit and fire cap) do **not** stop a shadow trade, but each such trade is
  flagged with the rule that would have stopped a real one.
- A shadow trade counts as evidence only after it closes. Trades whose
  quotes were stale are flagged and excluded from evidence.
- **Two rules added on 3 Nov 2026**, in review round 1 of the evidence code,
  before any backtest or shadow result was read:
  1. *A fire counts once.* The recorded books are the live quotes that the
     shadow book grades. So the backtest samples already hold every fire of the
     sessions its books cover. A shadow trade entered on or before the last
     session of those books (`data.option_books.last`, or the side's last
     sample date if that is later) is not pooled. If the file has samples for a
     side and gives neither date, none of that side's shadow trades are pooled.
  2. *A session is one observation.* Fires of one session share the move of
     that session. At most one closed shadow trade of a side counts for each
     Eastern session: the first one entered. Measured on a side with no edge
     (the real gate, 1,000 to 2,000 trials a row): 30 fires in 3 sessions
     called it ELIGIBLE 14.9% of the time. With this rule: 0.00%. A rule that
     only forbids two trades open at once left 3.05% at 10 sessions of 6 fires.
     The cost is time: the shadow trades of a side need 30 sessions on their
     own.
  Each closed shadow trade that is not counted is counted in the side's note,
  with the reason.
- Stored on local disk, keyed by (strategy, side, signal bar end time), so a
  restart neither loses nor duplicates one.
- Why it exists: on 2 Nov the opening drive froze. Once demoted, it stopped
  trading, so it stopped grading, so it stayed demoted forever. Shadow
  grading keeps every strategy's evidence moving, so a strategy can earn its
  way in or out.

## 7. The selector (live, each 60-second cycle)

1. Compute every signal on closed bars; collect this cycle's fires.
2. Open shadow trades for all fires (section 6).
3. If `strategy_space_enabled` is false, or the mode is `shadow`, stop here.
4. If a strategy-space position is already open, or the day's
   strategy-space fire cap is reached, stop here.
5. Among this cycle's fires, keep the ELIGIBLE sides; pick the top-ranked.
6. Emit **one** order intent in that direction through the same path the
   MACD/RSI proposer uses (contract selection with the cost gate applied
   before ranking, then the full risk engine). Tag it with the strategy id.
7. Publish the page's view: every box, every live reading, the ranking.

Why per cycle and not per second: a signal changes only when a bar closes.
Each 1-minute close is seen within one cycle; acting on an unclosed bar is
the same-bar mistake (CLAUDE.md section 5).

## 8. The page

A read-only **Strategies** tab. One box per catalog entry (50) plus one per
existing bot strategy (4). Each box shows: id, title and source link; the
logic in plain words; bars; decision and reason (ADAPT / SAME AS / N/A /
METHOD); for adapted ones, the live reading (indicator values, last closed
bar time, fired or not); the possible buy now (contract, ask, cost gate
result); evidence per side (tier, n, mean, bound, folds, status); shadow
results; rank. Every live value shows its age, and stale values look stale.

**Two declared UI departures (3 Nov 2026).** The source is printed as plain
text, not a link — the repository's own link lock
(`test_no_control_exists_anywhere_on_the_page`) forbids any outbound link
except the data tab, and relaxing that is an operator decision, not G4's to
make unilaterally. The possible buy is shown once, in a single "Now" block
above the boxes (with its own priced-at timestamp per direction), not
repeated inside each of the 60-odd side boxes.

`GET /api/strategies` also serves four keys beyond what section 13
originally specified: `enabled`, `market_closed`, `cycle_seconds`, and
`box_counts`.

## 9. Configuration, limits, rollback

New keys (paper defaults; each has bounds; a prod profile pins the first one
false whatever a row or a line says):

| Key | Paper default | Bounds | Meaning |
|---|---|---|---|
| `strategy_space_enabled` | true | bool | master switch; pinned **false** on prod |
| `strategy_space_mode` | `act` | `act` / `shadow` | `shadow` = evaluate and shadow-track, never order |
| `strategy_space_max_fires_per_day` | 6 | 0-15 | strategy-space orders a day |
| `strategy_space_max_open_positions` | 1 | 1-1 | one at a time |
| `strategy_space_min_trades` | 30 | 30-500 | the sample floor; cannot go below 30 |
| `strategy_space_bound_z` | 2.77 | 1.64-4.0 | the gate's bound |
| `strategy_space_min_fold_fraction` | 0.6 | 0.5-1.0 | underlying-tier stability |

Rollback needs no deploy: set `strategy_space_enabled` false (or
`TBOT_STRATEGY_SPACE_ENABLED=false`), then restart. All keys are new, so no
stale row needs clearing at deployment.

**What each switch actually stops (3 Nov 2026).** `strategy_space_mode`
`shadow` stops the orders only: every signal is still read and
shadow-tracked, so evidence keeps accumulating. `strategy_space_enabled`
`false` stops everything — the reading and the shadow-tracking too — so
rollback by this switch also stops evidence collection, not only orders.
This is a declared departure from the rollback described above (which
named only the order path); it is kept because evidence collected while a
rollback is in force is not trustworthy evidence of the switch's own
effect.

**Two-provider comparison, disclosed (3 Nov 2026).** S-PULLBACK and
S-BRK20D compare a Webull one-minute close against a stockanalysis.com
daily close — two vendors in one comparison, which section 2's "never mix
sources inside one snapshot" rule exists to catch. Each cycle the daily
vendor's last completed close is checked against the Webull book's own
last close of that session; a disagreement above 1% refuses both specs for
that cycle and states both numbers. A pair that cannot be measured (no
Webull bar yet, or Webull's last bar more than 5 minutes before the bell)
is marked UNCHECKED and the specs still run — refusing on an unmeasurable
pair was rejected because it would starve both signals after any ordinary
recorder gap. The boot line states that this comparison mixes providers.

## 10. Not claimed

- **No edge and no profit is claimed.** These are textbook rules written for
  ETFs. This repo has measured random entries losing about $4.58 a trade and
  the strategy's round trips losing at the mid. The gate exists so the bot
  does not pay again to learn that.
- The option tier is short. Most day-one evidence will be underlying-tier,
  which measures direction, not dollars.
- 36 hypotheses tested together will throw up some that look good by luck.
  The corrected bound (z = 2.77) and the fold check are the guard; neither is
  a guarantee.
- A side passing the gate is "passed the pre-registered minimum", not a
  finding at 70% credence.

## 11. The operator's words (verbatim, Tue 3 Nov 2026, times UTC)

Copied from the session transcript. Not paraphrased.

> [05:17:22] https://github.com/QuantJourneyOrg/quantjourney-bt/tree/main/strategies all the 50 strategies which I called from internet. And I want you to validate those end-to-end, make no mistakes, and I want you to validate it end-to-end, make no mistakes, and if there's something that is pending, just make sure that you complete those in parallel, and what all strategies I gave you, I need to understand each and everything parallelly, and for each strategy, I want a box. Create a page called strategies and in that have all the strategies, and I want you to do something like depending upon all the strategies you have to check each and every second on how each strategy is good, depending upon which strategy works you need to buy that particular strategies, and once you make money sell it, then you again parallelly check on other strategies which all will be working, which will be working good, rate the best, and you again you buy one. This has to be done incrementally so that we make money instead of fixing on one thing. We can do on one thing, and what you do is using all the strategies just validate using the previous data how good it works. I want this to be running end-to-end, make no mistakes. Our main goal is to make money, understood, right? And safely merge, make sure everything is up and running before the market opens.

> [05:18:14] make sure you run everything in parallel.

> [05:19:38] Make no mistakes, make sure you're 100% sure what you do is just have a status.md file and store each and everything. If you are working on a strategy, then have all the details of it. What are in it? Just have as much details as possible before you build. Make sure you cover all the edge cases. Make sure you're 100% confident. And once you got all the details, try comparing that with the previous data and how will that work. To make sure everything is working well, before tomorrow's open. And when tomorrow's open, just validate on how each and everything is working. Once the market closes, parallelly, you have to understand why everything worked, why did all the things didn't work, and make sure you make these enhancements, the post-market. And if that particular repo has all the code running, this you can import those and fix it, add it over here so it will be easy. Whatever you think is good, you just do it. Make no don't ask me anything. I want it to be running and making money.

> [05:20:13] Don't ask me any questions. Your main aim is to make all things running, have the in all the boxes, all the strategies, and I want to have a strategy space and put everything into that. And it has to show what are in that strategies. It has to show what are the possible buys and depending upon it has to OAuth and buy one. So that we can make money for sure. And yeah,

> [05:20:24] with intelligently so that we can make money out of it.

> [05:20:59] Haiku workers to SONET 5.5 Max Ultra Code. Just use it, okay?

> [05:21:18] having status.md file for this particular task. So everything into that, so that you don't forget anything. And open that particular MD file over here.

Read in good faith: "OAuth" as "auto" (speech to text); "SONET 5.5 Max Ultra Code" as Sonnet 5.5 workers at maximum effort, orchestrated in parallel.

## 12. Attribution

The 18 signal definitions are ported from the quantjourney-bt example
gallery (Copyright the QuantJourney authors, Apache License 2.0). The port
re-implements the formulas in this repository; no library code is vendored.
See `NOTICE`.

## 13. Interfaces (the build contract)

Package `src/tbot/shadow_learning/strategy_space/` (it was `src/tbot/strategy_space/` until
12 Nov 2026, when segregation Group G moved it under `tbot.shadow_learning`). Shared types: `types.py` (exists; do not
change a field without saying so in the final report). Each group owns only
the files listed for it. A signature below may not be changed silently; a
group that must change one reports it as a deviation.

### catalog.py, bars.py, signals.py — group G1

```python
# catalog.py
CATALOG: tuple[CatalogEntry, ...]      # exactly 50: O01-O20, W01-W25, WF01-WF05
SPECS: tuple[SignalSpec, ...]          # exactly 18, ids as in section 3
BOT_STRATEGIES: tuple[BotStrategy, ...]   # the bot's own 4, for display only:
                                       # BOT-DRIVE, BOT-MACDRSI, BOT-LONGTERM, BOT-DESK
def entry(entry_id: str) -> CatalogEntry
def spec(strategy_id: str) -> SignalSpec

# bars.py
def from_bot_bars(minutes) -> list[Bar]          # adapter from tbot.data.bars.Bar (ts = OPEN stamp) to types.Bar
def aggregate(minutes: Sequence[Bar], minutes_per_bar: int, *, now: dt.datetime) -> list[Bar]
    # 5/15/30/60; anchored 09:30 ET; regular session; closed buckets only;
    # a bucket missing any minute is dropped, never filled; early closes from the exchange calendar
def daily_from_minutes(minutes: Sequence[Bar], *, now: dt.datetime) -> list[Bar]   # completed sessions only
def weekly_from_daily(daily: Sequence[Bar], *, now: dt.datetime) -> list[Bar]      # completed Mon-Fri weeks only
def build_barset(minutes: Sequence[Bar], daily: Sequence[Bar], *, now: dt.datetime,
                 stale: str | None = None) -> BarSet

# signals.py
def evaluate(spec: SignalSpec, barset: BarSet) -> tuple[Reading, Reading]   # (call, put), latest closed bar
def history_fires(spec: SignalSpec, bars: Mapping[str, Sequence[Bar]]) -> list[Fire]   # whole history, oldest first
def actionable_at(spec: SignalSpec, fire: Fire, *, next_session_open: Callable[[dt.date], dt.datetime | None]
                  ) -> dt.datetime | None
    # intraday: fire.bar_end. daily/weekly: the next session's 09:45 ET (None when unknown)
```

Guarantee, tested: for every closed bar `t` of a fixture history,
`evaluate(spec, barset_as_of(t))` fires on a side **iff** `history_fires`
holds a `Fire` for that side with `bar_end == t`. One rule, two call paths,
the same answer.

### backtest.py, scripts/strategy_space_backtest.py — group G2

```python
def run(data: BacktestData, *, specs=SPECS, z=DEFAULT_BOUND_Z, min_trades=MIN_TRADES_FLOOR,
        min_fold_fraction=DEFAULT_MIN_FOLD_FRACTION) -> dict    # the JSON of section 14.2
def measure_hurdle_bp(...) -> tuple[float, dict]                # value + provenance
```
CLI: `python scripts/strategy_space_backtest.py --data-dir DIR --out PATH
(--float-in-force N | --declared-capital)`. Exactly one of the last two is
required (positive, finite; there is no default, so a run cannot silently
price itself off the pre-FRIDAY-MODE $400 budget); the console's last line
prints the per-contract budget and which of the two set it. It opens every
store read-only and never writes under `--data-dir`.
Default output: `src/tbot/shadow_learning/strategy_space/evidence/backtest.json` (committed).
**Integration note (3 Nov 2026):** at fix time G2 found the pre-registered
entry rule slightly wider than the live engine's own session-end flatten
(`tbot.risk.exits.too_late_to_open`): both tiers now refuse an entry the
live engine would refuse, which drops the 15:39 bar start (1 of 390 entry
minutes a day) and the last 21 minutes of a 13:00 early close. This is a
real, if small, change from what was pre-registered before any result was
read, recorded here because it changes what the backtest measures; detail
and the exact counters are in `docs/strategy-space-backtest.md`.

### evidence.py, selector.py, shadow.py, log.py — group G3a

```python
# evidence.py
def load_backtest(path: Path) -> BacktestEvidence   # .status ok|missing|unreadable|wrong_schema; never raises
def gate(samples: Sequence[float], *, strategy_id: str, side: Side, tier: Tier, units: str,
         z: float, min_trades: int, fold_means: Sequence[float] | None,
         min_fold_fraction: float) -> SideEvidence
def table(backtest: BacktestEvidence, shadow_closed: Sequence[ShadowTrade], *, z: float,
          min_trades: int, min_fold_fraction: float) -> dict[SideKey, SideEvidence]

# selector.py
@dataclass(frozen=True)
class Pick:   fire: Fire; evidence: SideEvidence; rank: int
@dataclass(frozen=True)
class NoPick: reason: str
def rank(fires: Sequence[Fire], evidence: Mapping[SideKey, SideEvidence]) -> list[tuple[Fire, SideEvidence]]
def pick(fires, evidence, *, enabled: bool, mode: str, open_lot: bool, fires_today: int,
         cap: int) -> Pick | NoPick

# shadow.py
class ShadowBook:                      # JSONL under <data_dir>/strategy_space/, natural key
    def __init__(self, path: Path) -> None
    def open_trades(self) -> list[ShadowTrade]
    def closed_trades(self) -> list[ShadowTrade]
    def open_for(self, fire: Fire, *, contract: str, ask: float, at: dt.datetime,
                 blocked_by: str | None) -> ShadowTrade | None   # None when the key exists
    def step(self, *, at: dt.datetime, decide: Callable[[ShadowTrade, dt.datetime], tuple[str, float] | None]
             ) -> list[ShadowTrade]                               # closes the trades `decide` exits
def exit_decision(trade: ShadowTrade, *, quote, at: dt.datetime, config, state) -> tuple[str, float] | None
    # the real tbot.risk.exits.should_exit, fed exactly as Engine._run_exits feeds it

# log.py
class StrategySpaceLog:                # <data_dir>/strategy_space/fires.json (pattern: storage/macd_rsi_log.py)
    def fires_on(self, market_date: dt.date) -> int
    def has_taken(self, signal_key: str) -> bool
    def note_fill(self, *, signal_key: str, occ: str, filled_at: dt.datetime,
                  strategy_id: str, side: Side) -> None
def signal_key(fire: Fire) -> str      # f"{strategy_id}|{side}|{bar_end.isoformat()}"
```

### live.py and the wiring — group G3b

`live.py` owns the per-process runtime and three stages:
1. **readings** — after `bar_stage.refresh(at)` and before `propose`: build
   the BarSet from `bar_stage.trading_series("1m", at)` and the daily
   source, evaluate all 18 specs, keep this cycle's actionable fires.
2. **intents** — inside the `propose` closure, after `_long_term_intents`,
   in its own try: `selector.pick`, then contract selection exactly as
   `_macd_rsi_intents` does it (a `DriveReading(fires=True, direction=...)`
   into `opening_drive.select_contract`), then one `OrderIntent` with
   `meta.strategy = carried_by = event_class = "strategy_space"`,
   `meta.factors = {"strategy_space": score}`, `meta.strategy_space = {strategy_id,
   side, bar_end, tier, n, score, signal_key}`, and `real_money_refusal` checked.
3. **after** — every in-session cycle, **even when the engine does not
   call propose** (halted, too late to open, cooled off): open shadow trades
   for this cycle's fires, step the open ones, append each fire to
   `result.signal_readings`, and write `view.json` atomically.

Wiring: `app.py` (the three calls; `_note_strategy_space` in `_on_order`),
`config.py` (keys of section 9, `STRATEGY_SPACE_RANGES`,
`STRATEGY_SPACE_PINNED`, `_CEILINGS`, `standing_rollback_rows`, boot line),
`storage/config_table.py` (BOUNDS), `learning/promotion.py` (`ALL_PATHS`
gains `"strategy_space"`).

### Page — group G4

`web/strategy_space_view.py`: `payload(data_dir: Path, *, now: dt.datetime,
cycle_seconds: int) -> dict`, reading `view.json` with an mtime cache and
adding `age_s`, `stale`, `stale_why`. Route `GET /api/strategies` in
`web/api.py`. Tab `strategies` in `web/static/index.html`.

### Settings tool — group G5

`python -m tbot.storage.config_sync --set KEY=VALUE [...] [--note TEXT] [--dry-run]`
in `storage/config_sync.py` (section 15).

## 14. File schemas

### 14.1 view.json (written by G3b each in-session cycle; read by G4)

```json
{
  "schema": 1,
  "as_of": "2026-11-03T10:31:05-05:00",
  "market_date": "2026-11-03",
  "enabled": true, "mode": "act",
  "evidence": {"status": "ok", "generated_at": "...", "git_sha": "...",
               "hurdle_bp": 0.0, "z": 2.77, "note": "..."},
  "selector": {"open_lot": null, "fires_today": 0, "cap": 6,
               "last_pick": null, "last_no_pick": "no eligible strategy fired"},
  "possible_buys": {"call": {"occ": "...", "expiry": "YYYY-MM-DD", "strike": 0.0,
                             "ask": 0.0, "bid": 0.0, "delta": 0.0},
                    "put": {"none": "no contract passed the cost gate"}},
  "ranking": [{"strategy_id": "S-RSI30M5", "side": "call", "status": "ELIGIBLE",
               "tier": "underlying", "n": 0, "score": 0.0, "fired_now": false}],
  "boxes": [{"id": "O15", "kind": "gallery", "title": "...", "source_url": "...",
             "logic": "...", "bars": "5-min", "instrument": "...", "decision": "ADAPT",
             "strategy_id": "S-RSI30M5", "reason": "...", "relevance": 7,
             "sides": {"call": {"reading": {"bar_end": "...", "fired": false,
                                            "refused": null, "values": {}, "note": "..."},
                                "evidence": {"status": "INSUFFICIENT", "tier": null,
                                             "units": "", "n": 0, "note": "..."},
                                "shadow": {"open": 0, "closed": 0, "wins": 0,
                                           "pnl_sum": 0.0, "last": null}},
                       "put": {}}}]
}
```
Boxes: all 50 gallery entries (`kind` "gallery") and the 4 bot strategies
(`kind` "bot"; the page fills their live state from their own endpoints).
`SAME_AS` boxes carry their parent's `strategy_id` and show the parent's
sides. Every float that is NaN or infinite is written as `null`.

### 14.2 evidence/backtest.json (written by the G2 CLI; read by G3a)

```json
{
  "schema": 1, "generated_at": "...", "git_sha": "...",
  "z": 2.77, "min_trades": 30, "min_fold_fraction": 0.6,
  "hurdle": {"bp": 0.0, "how": "...", "window_first": "...", "window_last": "...", "n": 0},
  "data": {"minutes": {"source": "...", "first": "...", "last": "...", "sessions": 0},
           "daily": {"source": "...", "first": "...", "last": "...", "sessions": 0},
           "option_books": {"source": "...", "first": "...", "last": "...", "sessions": 0}},
  "sides": [{"strategy_id": "S-RSI30M5", "side": "call",
             "underlying": {"samples_bp": [], "fold_labels": [], "fold_means": [],
                            "first": "...", "last": "..."},
             "option": {"samples_dollars": [], "first": "...", "last": "..."}}]
}
```
Raw samples are stored, not only means, so closed shadow trades can be
pooled into the option tier honestly. A side with no data has empty lists.

## 15. The settings tool (G5)

`--set KEY=VALUE`: VALUE is parsed as JSON (`false`, `10`, `"full"`). All
pairs are validated together by `validate_overlay` against the built-in
defaults (unknown, never-shared, host-only, not-yet-read, type, format,
bounds, relations); if any is refused, **nothing** is written. Otherwise each
row is upserted with `note` and `updated_at`, and the tool prints the old and
new value of each. `--dry-run` prints the plan only. A key pinned on a prod
profile prints that the pin wins there. If Postgres is unreachable, it says
so and writes nothing.
