# Strategy space — status (single source of truth for this task)

**Started:** Tue 3 Nov 2026, 00:18 ET. **Market opens:** 09:30 ET.
**Last updated:** 08:00 ET (read from the clock).
**Current phase:** DONE, live before the open. Merged to `base_tsla` at `98f3aca`
(strategy space itself at `2410b59`), restarted while flat at 07:55 ET. Boot log confirms
`strategy_space ON`, gate result 0 of 36 sides eligible today. The Strategies page
(`/api/strategies`) writes its view only on in-session cycles (`docs/strategy-space.md`
§14.1, pre-registered, not a bug) — it will show real boxes starting at the first cycle
after 09:30 ET. Remaining: watch read-only through the session; the after-close review.

Everything about this task goes here, so nothing is forgotten: what each
strategy is, what was decided and why, what was built, what was tested, what
passed, what failed, and what happens next.

---

## 1. What the operator asked for (summary, not quotes)

1. Take every strategy in https://github.com/QuantJourneyOrg/quantjourney-bt/tree/main/strategies.
2. Validate each one end to end against past data before it trades.
3. A page called **Strategies** (a "strategy space"): one box per strategy,
   showing what is inside it and what it would buy right now.
4. The bot picks the best strategy intelligently, buys one, sells when it
   makes money, then ranks again and buys the next best. It moves between
   strategies instead of fixing on one.
5. Everything runs in parallel, merged safely, up before the open.
6. At the open: watch how each strategy behaves. After the close: work out
   why each one worked or did not, and improve it the same night.
7. Use the repo's code where it helps. Do not ask questions; use judgment.
8. Workers: Sonnet 5.5 at max effort, in parallel.

Exact operator words get copied from the session transcript into
`docs/BUILD-STATUS.md` and CLAUDE.md at merge time (never paraphrased in
quote marks).

## 2. Ground truth about the source repo (checked tonight)

- `quantjourney-bt` is a real open-source **backtesting library**
  (Apache 2.0, 529 stars, not archived). The `strategies/` folder is its
  **example gallery**: 51 files = README + 20 order examples (O01-O20) +
  25 weight examples (W01-W25) + 5 walk-forward examples (WF01-WF05).
- **None of the 50 trade options.** All trade ETFs (SPY/QQQ/IWM, sector
  ETFs), FX pairs, or futures, mostly on daily bars from yfinance.
- Many files exist to show an **order type** (limit, stop, bracket, OCO,
  trailing stop) and reuse one simple signal. Several have **no signal at
  all** (O14 fires on a bar count; W05, W19, W20 are always invested).
- The repo's own docstrings disclaim edge ("research approximation", "not an
  executable performance claim"). Its README gives no live-trading claim.
- The walk-forward files (WF01-05) are **validation methods**, not
  strategies. They are the right tools to test the others honestly, and they
  are used for that here (rolling windows, purge/embargo, "search cheaply,
  then re-validate out of sample").

What this means: the TSLA bot can use the **signal logic** of the strategies
that have one (on TSLA's own price), and must supply the options part itself
(which contract, the cost gate, the exit ladder). That is how the existing
MACD/RSI strategy already works.

## 3. All 51 files — what each is, and the decision

Legend for **Decision**:
- **ADAPT** = the signal runs on TSLA bars in the strategy space and gets
  backtested. A bullish signal buys a call. Its declared mirror buys a put.
  Parameters are exactly as the gallery wrote them. Nothing is tuned.
- **SAME AS Sx** = the same entry signal as another strategy. Only the order
  type differs, and this bot replaces order types with its own exit ladder.
  It still gets a box, and the box shows the strategy it follows.
- **N/A** = it cannot apply to one stock's options. The box says why.
- **METHOD** = a validation method, used to test the others.

Relevance = the triage readers' 1-10 score for TSLA options day trading.

### Order examples (O01-O20) — all SPY/QQQ/IWM unless noted

| ID | File | Signal (as written) | Bars | Real signal? | Rel. | Decision |
|---|---|---|---|---|---|---|
| O01 | market_sma_cross | SMA20 crosses above SMA50 → buy; cross back → sell | daily | yes (generic) | 3 | **ADAPT** (S-SMA2050D) |
| O02 | market_rsi_reversion | RSI14 < 35 buy; RSI > 60 sell | daily | yes | 3 | **ADAPT** (S-RSI35D) |
| O03 | limit_rsi_dip | RSI < 40, limit buy 1.5% below close | daily | mostly order demo | 2 | **ADAPT** (S-RSI40D) |
| O04 | limit_trend_pullback | close > SMA50, buy a 1% pullback, +4% take-profit | daily | thin but real | 4 | **ADAPT** (S-PULLBACK) |
| O05 | stop_breakout_entry | buy-stop 0.2% above prior 20-bar high, exit after 10 bars | daily | yes | 3 | **ADAPT** (S-BRK20D) |
| O06 | stop_loss_protection | SMA20/50 cross + 5% stop | daily | same signal | 3 | SAME AS S-SMA2050D |
| O07 | stop_limit_breakout | breakout as stop-limit | daily | order demo | 2 | SAME AS S-BRK20D |
| O08 | stop_limit_protection | SMA20/50 cross + stop-limit protection | daily | same signal | 3 | SAME AS S-SMA2050D |
| O09 | trailing_stop_trend | SMA20/50 cross + 4% trailing stop | daily | same signal | 3 | SAME AS S-SMA2050D |
| O10 | trailing_stop_rsi | RSI < 38 buy, RSI > 65 sell, 5% trailing stop | daily | yes | 4 | **ADAPT** (S-RSI38D) |
| O11 | trailing_stop_limit | SMA20/50 cross + trailing stop-limit | daily | same signal | 3 | SAME AS S-SMA2050D |
| O12 | bracket_trend | SMA20/50 cross + bracket +6% / -3% | daily | same signal | 3 | SAME AS S-SMA2050D |
| O13 | bracket_rsi_reversion | RSI < 35 buy, RSI > 70 sell, bracket +4% / -2% | daily | yes | 5 | SAME AS S-RSI35D (same entry as O02; only the exit differs, and the bot's ladder replaces exits) |
| O14 | oco_dip_or_breakout | every 5th bar, OCO limit/stop pair | daily | **no signal** | 1 | N/A — fires on a bar count, not on the market |
| O15 | intraday_5m_bracket_reversion | RSI14 < 30 buy, bracket +0.6% / -0.4% | **5-min** | yes | 7 | **ADAPT** (S-RSI30M5) |
| O16 | intraday_30m_stop_breakout | buy-stop 0.1% above prior 12-bar high, hold 8 bars | **30-min** | yes | 6 | **ADAPT** (S-BRK12M30) |
| O17 | monthly_rotation_orders | rank 8 ETFs by 6-month momentum, hold top 3 | monthly | yes, cross-sectional | 1 | N/A — needs a universe of many assets |
| O18 | signal_change_rotation_orders | SMA20/50 flip, market orders | daily | same signal | 3 | SAME AS S-SMA2050D |
| O19 | fx_momentum_lots | sign of 126-day momentum, ATR lot sizing | daily, FX | yes | 2 | **ADAPT** (S-MOM126D) |
| O20 | futures_donchian_contracts | 55-day Donchian breakout, ATR sizing | daily, futures | yes | 2 | **ADAPT** (S-DON55D) |

### Weight examples (W01-W25)

| ID | File | Signal (as written) | Bars | Real signal? | Rel. | Decision |
|---|---|---|---|---|---|---|
| W01 | sma_daily | long when SMA50 > SMA200 | daily | yes | 2 | **ADAPT** (S-SMA50200D) |
| W02 | monthly_drift_etf | W01 + 5% drift-band rebalance | daily | same signal | 1 | SAME AS S-SMA50200D |
| W03 | weekly_rsi_reversion | RSI14 < 35 enter, > 60 exit | **weekly** | yes | 6 | **ADAPT** (S-RSI35W) |
| W04 | quarterly_dual_momentum | rank by 12-month return, top 2 if > 0 | quarterly | cross-sectional | 2 | N/A — needs many assets |
| W05 | monthly_inverse_vol | always invested, inverse-vol weights | monthly | **no signal** | 1 | N/A — sizing only, no entry |
| W06 | signal_change_defensive | risk-on/off by SPY vs SMA200 | daily | regime filter | 3 | N/A tonight — needs SPY bars live; noted as a possible filter |
| W07 | intraday_rsi_15m | RSI14 < 35 enter, > 55 exit | **15-min** | yes | 7 | **ADAPT** (S-RSI35M15) |
| W08 | intraday_1m_ema_scalp | EMA9 / EMA21 cross | **1-min** | yes; repo says costs dominate | 5 | **ADAPT** (S-EMA921M1) |
| W09 | intraday_1h_sma_trend | SMA10 / SMA30 cross | **1-hour** | yes | 4 | **ADAPT** (S-SMA1030H1) |
| W10 | monthly_circuit_breaker | W01 + 15% drawdown halt | daily | same signal | 2 | SAME AS S-SMA50200D (the bot already has its own halts) |
| W11 | quarterly_te_cost_gate | momentum rotation + turnover budget | quarterly | rebalance demo | 2 | N/A — portfolio rebalance mechanics |
| W12 | daily_partial_drift | momentum tilt, partial rebalance | daily | rebalance demo | 1 | N/A — portfolio rebalance mechanics |
| W13 | pairs_ratio_zscore | KO/PEP log-ratio z-score, enter at 2, exit at 0.5 | daily | yes | 5 | N/A tonight — needs a second stock's bars live (TSLA has no pair here) |
| W14 | pairs_hedge_ratio | EWA/EWC hedge-ratio z-score | daily | yes | 3 | N/A tonight — same reason as W13 |
| W15 | cross_sectional_momentum | long top 3, short bottom 3 sectors | monthly | cross-sectional | 1 | N/A — needs many assets |
| W16 | cross_sectional_reversal | buy 3 weakest, short 3 strongest | weekly | cross-sectional | 2 | N/A — needs many assets |
| W17 | vol_target_trend | SMA50 > SMA200 + 10% vol target | daily | same signal | 2 | SAME AS S-SMA50200D |
| W18 | vol_target_momentum | 126-day return, top 3, vol target | daily | cross-sectional | 2 | N/A — needs many assets |
| W19 | risk_parity_multiasset | always on, risk-parity weights | daily | **no signal** | 1 | N/A — allocation only |
| W20 | risk_parity_capped | always on, capped risk parity | daily | **no signal** | 1 | N/A — allocation only |
| W21 | bollinger_reversion | close < lower band (20, 2σ) buy, exit at midline | daily | yes | 7 | **ADAPT** (S-BB20D) |
| W22 | macd_trend | long while MACD(12,26) > signal(9) | daily | yes | 7 | **ADAPT** (S-MACDD) — note: the bot already runs its own MACD/RSI strategy; that one is untouched |
| W23 | fx_time_series_momentum | sign of 126-day return | daily, FX | yes | 3 | SAME AS S-MOM126D |
| W24 | fx_cross_sectional_momentum | rank 4 FX pairs | monthly | cross-sectional | 1 | N/A — needs many assets |
| W25 | continuous_futures_trend | sign of MA63 − MA252 | daily, futures | yes | 4 | **ADAPT** (S-MA63252D) |

### Walk-forward examples (WF01-WF05)

| ID | File | What it shows | Decision |
|---|---|---|---|
| WF01 | rolling_walkforward | rolling train/test windows, purge | **METHOD** — used to validate every ADAPT strategy |
| WF02 | expanding_walkforward | growing training window | **METHOD** — second check on stability |
| WF03 | anchored_purge_embargo | purge + embargo before each test window, stops look-ahead leaks | **METHOD** — used |
| WF04 | grid_search_optimization | small parameter grid; warns an in-sample best "should never be trusted" | **METHOD** — not used to tune (parameters stay as written) |
| WF05 | optuna_tpe_optimization | Bayesian search, then re-test out of sample | **METHOD** — not used to tune tonight |

### Count

- **ADAPT: 18 strategies** (each with a call side and a mirrored put side = 36 hypotheses).
  Exact rules: `docs/strategy-space.md` section 3 (pre-registered before any test).
- **SAME AS: 12** — O06, O07, O08, O09, O11, O12, O13, O18, W02, W10, W17, W23
  (each shown in its own box, following its parent).
- **N/A: 15** — O14, O17, W04, W05, W06, W11, W12, W13, W14, W15, W16, W18, W19, W20, W24
  (each shown in its own box with the reason).
- **METHOD: 5** — WF01-WF05 (used to validate; shown in a box too).
- Total: 18 + 12 + 15 + 5 = **50 boxes** (+ README).

The page also shows the bot's **4 existing strategies** (opening drive,
MACD/RSI, long-term, signal desk) as boxes, so one page shows everything the
bot can do.

## 4. Judgment calls made without asking (per the operator's instruction)

| # | Decision | Why |
|---|---|---|
| J1 | Parameters stay exactly as the gallery wrote them. Nothing is tuned to TSLA history. | Tuning 20 strategies on the same history and picking the best is how a fake edge gets made. This repo has three recorded cases of that. |
| J2 | Each strategy's buy rule → call; its declared mirror → put. Evidence is kept per side. | The gallery is long-only on ETFs. Puts on the mirror condition are the natural options form, and they are declared before testing, not discovered after. |
| J3 | Signals are evaluated on **closed** bars every bot cycle (60 s), not every second. | A bar only changes the signal when it closes. Acting on an unclosed bar is the same-bar mistake that invents edge (CLAUDE.md section 5). Each 1-minute close is seen within one cycle. |
| J4 | The bot buys only a strategy whose **out-of-sample** evidence clears a floor: at least 30 trades and a positive result after costs, ranked by a lower confidence bound, not by the best average. | "Buy the strategy that works" means evidence that it works. Ranking by a lower bound stops a lucky strategy with few trades from winning. Thirty is the repo's own minimum sample. |
| J5 | Every firing signal is **shadow-tracked** live, traded or not. | Yesterday's frozen opening drive showed that a strategy that stops trading stops learning. Shadow tracking keeps evidence flowing, so a strategy can earn its way in or be dropped. |
| J6 | One strategy-space position at a time; its own daily cap; the bot's own exit ladder (take-profit, give-back, stop, flatten). | Matches "buy one, sell when it makes money, then the next one". It reuses exits that are already tested instead of writing new ones tonight. |
| J7 | Paper only. A prod profile pins it off. All existing risk rules apply (cost gate, trade caps, capital, earnings blackout). | Same pattern as every strategy added since 13 Oct. It is not a second path to trading. |
| J8 | The page is read-only. It shows; the bot acts. | CLAUDE.md section 7, enforced by test. |
| J9 | The quantjourney-bt library is **not** added as a dependency of the live bot. Its signal logic is ported as small pure functions, with Apache 2.0 attribution. | The library is built for ETF backtests with its own data feed. Putting a third-party engine inside a live trading loop adds risk with no gain. The signals are standard formulas. |
| J10 | **Ratified at integration, 05:5x ET:** both backtest tiers now call the live engine's real `too_late_to_open` (`src/tbot/risk/exits.py`) for the entry-window cutoff, instead of each tier's own slightly-wrong, hand-copied approximation (the option tier let a 15:39 fire count as tradeable; the underlying tier used a hardcoded 15:40 cutoff with no early-close awareness at all, so a 13:00 half day had no cutoff whatsoever). G2 made the fix before any backtest.json existed — no result was seen first, so this is not rule-shopping. It only narrows the sample toward live-realism (drops phantom-tradeable minutes the live bot could never actually act on: ~0.26% of minutes on a normal day, the last 21 minutes on an early close); it never adds anything favorable, and it changes no live trading behavior — `too_late_to_open` itself is untouched, `strategy_space_enabled` stays pinned off on prod regardless. Verified against the integrated tree's actual code (`backtest.py:174`, `:557`, `:1394`), not just the builder's self-report, before ratifying. | A backtest tier that disagrees with the live engine's own rule about when it's too late to enter is measuring a bot that doesn't exist. Pre-registration protects against changing a rule after seeing its answer; it does not forbid fixing a measured mismatch against the live engine discovered before any answer existed. |

## 5. Plan and timeline (times ET)

| Phase | What | Target | Status |
|---|---|---|---|
| 1 | Read all 51 files | 00:25 | **Done** |
| 1b | Map this bot's code: proposers, history data, dashboard, tests/gates | 00:45 | Running (4 readers) |
| 2 | Design: signal library, backtest, selector, page; file-disjoint build groups | 01:15 | Next |
| 3 | Build in parallel (Sonnet 5.5, max effort), each with an adversarial review | 04:30 | **Done 04:58** |
| 4 | Run the backtest on the real history; fill each box's numbers | 05:30 | Running (integration fork) |
| 5 | Independent verifier: full suite, mutation tests, trial merge | 07:30 | **Done 07:53** (safe_to_merge: true) |
| 6 | Merge one at a time, restart while flat, check the page and boot log | 09:00 | **Done 07:55-08:00** |
| Open | Watch read-only, record each strategy's signals and shadow results | 09:30-16:00 | — |
| Close | After-action review per strategy; improvements the same night | 16:05+ | — |

If something cannot be built **and** verified by 09:00, it does not ship
half-tested. It ships after the close, and this file says so.

### Build groups (file-disjoint; Sonnet 5.5 at max effort; each: build → adversarial review → fix)

Contract: branch `strategy-space-2026-11-03`, commit `dd4d960` (design +
`src/tbot/strategy_space/types.py`). Build area:
`/private/tmp/claude-501/-Users-tejaraognadra-Documents-GitHub-https--github-com-tejarao1156-Trading-Bot-git/bac5f3c9-f843-4f92-9562-e6d5652e3ae0/scratchpad/wt/`
(no "https:" in the path, so imports resolve to the branch, not the live checkout).

| Group | Builds | Owns | Starts | Branch |
|---|---|---|---|---|
| G1 | the 50-entry catalog, bar building (5/15/30/60 min, daily, weekly), the 18 signals, NOTICE | `strategy_space/catalog.py`, `bars.py`, `signals.py`, `NOTICE`, their tests | now | `ss-g1-signals` |
| G3a | evidence + the gate, the selector, the shadow book (exits through the real `should_exit`), the fire log | `strategy_space/evidence.py`, `selector.py`, `shadow.py`, `log.py`, their tests | now | `ss-g3a-shadow` |
| G4 | the read-only Strategies page and `/api/strategies` | `web/strategy_space_view.py`, the route in `web/api.py`, `web/static/index.html`, `scripts/verify_ui.py`, the tab-list copies in 7 tests, new page tests | now | `ss-g4-page` |
| G5 | `config_sync --set` (a tested way to set a settings row; needed to turn news off) | `storage/config_sync.py`, its tests, `docs/config-sync-set.md` | now | `ss-g5-set` |
| G2 | the backtest (both tiers, the hurdle, folds) and its script | `strategy_space/backtest.py`, `scripts/strategy_space_backtest.py`, tests | after G1's build | `ss-g2-backtest` |
| G3b | the live wiring: three cycle stages, config keys/pins/bounds, the boot line | `strategy_space/live.py`, `app.py`, `config.py`, `storage/config_table.py`, `learning/promotion.py`, tests | after G1 + G3a builds | `ss-g3b-live` |

Then: integrate in the build area → run the backtest on the real history (read-only) →
one full suite → independent verifier (Opus) → merge → restart while flat.

## 6. Risks and limits (stated now, checked later)

- **No profit is promised.** This repo's own record: random entries lose
  about $4.58 a trade, and a round trip loses at the mid even before costs.
  Most of these 20 signals are textbook rules, and textbook rules usually
  do not beat costs on short-dated options. The floor in J4 exists so the bot
  does not pay to learn that again.
- **The floor may refuse every strategy on day one.** If none has 30
  out-of-sample trades with a positive result after costs, the strategy space
  shows every box with its live signal and shadow result, and buys nothing
  until one earns it. This file will say so with the numbers.
- **Option data covers only the recorded window.** Long history exists only
  for TSLA's price, so most evidence is about direction, not dollars. Each
  number is labelled with its tier, and the tiers are never blended.
- **The live account has stale settings rows** ($250 per contract, $900 a
  day, 45-day expiry) that outrank the code. Handled in phase 6 (section 7).

## 7. Open items

| Item | Status |
|---|---|
| Stale settings rows: `max_cost_per_contract` 250, `daily_trading_budget` 900, `max_dte` 45, `option_book_max_dte` 60 | CLAUDE.md (CAP-REVERT, 27 Oct) says FRIDAY-MODE's $1,500 / $1,500 / 90-day limits **stand**. That is evidence these rows are stale copies, not a rollback. Decision: clear them by name at the restart, per FRIDAY-MODE's own deployment order, and record it. Paper only; prod ceilings stay 250 / 900 / 45. |
| `news_cluster_enabled` is still ON live (yesterday's gap) | No tested tool can set an override value. Fix with a small, tested command in this build, then set it OFF on paper. |
| Frozen opening-drive calibration | Not in tonight's scope. The shadow tracking in J5 is the general fix; applying it to the opening drive is a separate change. |

## 8. Log

- 00:18 Started. Fetched the repo listing (51 files) and metadata.
- 00:20 Five parallel readers launched on all 51 files.
- 00:23-00:25 All five reported. Triage table above.
- 00:24 Four readers launched on this bot's own code.
- 00:25 Laptop on AC power, 58%, charging. 8 cores, 16 GB, load 7.6.
- 00:28 Operator's 8 messages tonight copied verbatim from the transcript (docs/strategy-space.md section 11).
- 00:30 Morning restart job confirmed at 06:00 ET (plist). No merge between 05:50 and 06:10.
- By 00:40 Design written and pre-registered: `docs/strategy-space.md`. Changes after triage:
  O13 is now SAME AS S-RSI35D (same entry; only the exit differs, and the bot's own
  ladder replaces exits). That gives 18 adapted strategies, 36 hypotheses, so the gate's
  bound is z = 2.77 (Bonferroni, 10% family-wise).
- By 00:40 Dashboard map back. FastAPI in `src/tbot/web/api.py`, one page
  `src/tbot/web/static/index.html`, same process as the bot. A lock test bans
  buttons/forms/inputs. The MACD/RSI watch pages are the pattern to copy: the bot writes
  files under the data dir, a view module reads them, live/stale/no-data states. Chromium is
  not installed, so the screenshot check cannot run yet; it gets installed for verification.
  Found in passing: CLAUDE.md section 7 says the dashboard is a separate process, but
  the code runs it inside the bot process. That predates tonight; it is recorded, not changed.
- By 00:50 History map back. Underlying: Databento 1-minute tape, 2,019 sessions
  (2018-09-04 to 2026-09-16), **not split-adjusted** (5:1 on 2020-08-31, 3:1 on 2022-08-25),
  4 sentinel rows; daily bars 2,513 sessions (2016-09-26 to 2026-09-24, split-adjusted);
  Webull 1-minute 26 sessions (09-28 to 11-02). Options: recorded books 31 sessions
  (09-16 to 11-02), only 13 dense Webull sessions. So: the **underlying tier has years of
  data; the option (dollar) tier has weeks**. The live bot gets daily closes with no dates
  and no highs/lows, so the live wiring must find dated daily bars or refuse the daily
  strategies with that reason.
- 00:45 Contract committed: `dd4d960` (action windows: daily 09:45-10:00, intraday 2 minutes;
  intraday folds are calendar weeks).
- 00:53 **Build launched**: run `wf_fc418485-e8b`, 6 groups in parallel (G1, G3a, G4, G5 start
  at once; G2 and G3b do their independent parts first, then pull in G1/G3a when they commit
  `READY:`). Each group: build → adversarial review (re-breaks the key tests to prove they
  catch the bug) → fix.
- 04:58 **All 6 groups finished** (18/18 agents, 0 errors). Independently spot-checked
  (re-ran g1 and g3b in their own worktrees from scratch: `tbot.__file__` confirmed
  worktree, ruff clean, pytest reproduced the claimed pass counts exactly, head SHAs
  matched). Per-group final state:
  - G1 signals/catalog/bars @ `d1733f0` — 381 tests passed, ruff clean. Review found 1
    major (a zero/sentinel price could raise `ZeroDivisionError` or fabricate a fake
    cross in 4 of 18 signals) + 1 doc-contradiction + 5 minor; major and doc-contradiction
    fixed and regression-tested.
  - G3a evidence/selector/shadow/log @ `345e965` — 154 tests passed, ruff clean. Review
    found 2 blocking + 2 major + 11 minor; all blocking/major fixed (incl. a double-counting
    fix and a one-shadow-trade-per-session pooling rule).
  - G2 backtest @ `c4f43c4` — 81 tests passed, ruff clean. Review found 1 blocking + 4
    major + 4 minor; all fixed except 2 minor explicitly deferred to designer sign-off.
  - G3b live wiring @ `d01c03b` — 177 tests passed, ruff clean. Review found 1 **real**
    major (the shadow book kept pricing/selling off a stale chain snapshot when the live
    fetch failed, which could count a stale-book sale as real evidence) + 10 minor; major
    fixed and regression-tested.
  - G4 page @ `aa43e8e` — 228 passed/2 skipped, ruff clean. Review found 1 real major + 5
    minor; major fixed.
  - G5 `config_sync --set` @ `b17c211` — 203 tests passed, ruff clean. Review found 1
    major (an env-fragile test) + 8 minor; fixed.
  Every review stage did real mutation testing (reinstated the named defect, confirmed the
  regression test failed, restored) — all killed clean after fixes. No group left a real
  blocking defect in its own files. The G1→G2/G3b and G3a→G3b `READY:`-commit handshakes
  both completed (confirmed via `git merge-base`) — but those captured each group's
  *pre-review-fix* snapshot, so the integration merge below is required to actually combine
  every fix, not just tidy-up.
- 05:02 **Integration started**: fork merging all 6 final branches (order: g1 → g3a → g2 →
  g3b → g4 → g5) in a fresh worktree off `dd4d960`, applying the g3a/g3b cross-group patches
  and the 5 outstanding doc corrections to `docs/strategy-space.md`, then running the real
  backtest read-only on the actual historical data, one full suite, ruff, and the
  dead-symbol-guard check. Still running — base_tsla untouched, live bot untouched.
- ~05:30 Integration merge clean (zero conflicts, confirmed file-disjoint), both cross-group
  patches and all 5 doc edits applied, dead-symbol guard GREEN, ruff clean. Real backtest ran
  read-only against `~/.trading-bot` (confirmed unchanged via before/after md5): hurdle
  2.745bp over 10,204 picks (28 Sep-2 Nov), gate result **0 of 36 sides ELIGIBLE** — 28
  NEGATIVE, 8 INSUFFICIENT (the 4 longest-warmup strategies, both sides: S-SMA2050D,
  S-RSI35W, S-SMA50200D, S-MA63252D, n<30). Matches the pre-registered §10 expectation
  exactly: on day one the strategy space has nothing to buy. Prod-pin confirmed
  (`STRATEGY_SPACE_PINNED = {"strategy_space_enabled": False}`, wired like
  `LONG_TERM_PINNED`).
- **J10 ratified** (see section 4): both backtest tiers now call the live engine's real
  `too_late_to_open` instead of each tier's own slightly-wrong hand-copied cutoff. Fixed by
  G2 before any backtest.json existed — confirmed independently against the integrated
  code (`backtest.py:174,557,1394`), not just the builder's self-report. Narrows the sample
  toward live-realism only; no live behavior change.
- Independently checked (orchestrator, read-only) a flagged worry from G2's fix-stage log:
  one of its own pytest commands briefly over-collected and ran the whole g2 worktree
  overnight (04:17-04:27 ET), stopped via TaskStop. Checked `~/.trading-bot` myself:
  zero files anywhere in the tree were modified 04:00-05:00 ET. Checked the live bot's own
  `/api/status`: heartbeat current, PID up 15h+ with no restart, `cycles_last_30m: 0` /
  `expected: 0` outside market hours — the correct expected behavior, not a stall. Cleared.
- ~06:20 **A near-miss worth recording**: the first full-suite run was piped through `tail
  -5`, so the `[exited with code 0]` at the end was tail's exit code, not pytest's — the
  same pipe-buffering trap this repo's own memory already names. The fork did not take that
  0 at face value; it found 3 real FAILED tests underneath. All three were integration-time
  regressions invisible to any single group's own narrower test run: (1) a wiring test's
  "no evidence" fixture silently depended on the package's default evidence path having no
  file on disk, which stopped being true once the real `backtest.json` was committed there —
  fixed by pointing the fixture at a guaranteed-nonexistent tmp path; (2) G2's
  `backtest.py` read the HOST_ONLY `commission_per_contract` config key directly, bypassing
  its one sanctioned reader (`broker/fees.py`), breaking
  `test_a_settings_row_the_reader_cannot_use_was_accepted.py` — fixed by defaulting
  `commission=None` so it resolves through that one accessor (numerically identical value,
  correct call path); (3) `backtest.py` duplicated chain/leg/quote construction instead of
  reusing `tbot.research.cost_alternatives`'s existing pure helpers — fixed by importing them
  and adding `backtest.py` to that test's existing read-only-tool `peers` exception set.
  Committed as `e95ae7b`. Orchestrator independently re-read this diff (not just the
  self-report) — matches exactly as described; grep confirms nothing under `src` imports
  `backtest.py` except the CLI script. Full suite relaunched properly (output to a file,
  real exit code captured directly, no masking pipe) — running now, ETA ~82 min from
  ~06:37 ET (≈07:59 ET).
- 07:41 **Full suite clean**: 15,587 passed, 18 skipped, 6 xfailed, 0 failed, 3705.62s,
  real exit code 0. Integration side fully done: branch `strategy-space-integration-2026-11-03`
  @ `e95ae7b`, zero conflicts, both cross-group patches + all 5 doc edits applied, dead-symbol
  guard green, ruff clean.
- 07:42-07:53 **Independent (Opus) safety verifier**, scoped to the integrated diff against
  `a00654c` (not a full re-run of the hour-long suite): traced the code directly rather than
  trusting the design doc or the builders' claims. Confirmed additive-only (zero changed lines
  in `risk/`, `engine.py`, `broker/`); confirmed not a second path to trading (every
  strategy-space intent flows through the same per-candidate `evaluate()` as every other
  proposer, same cost gate/R16/R17/R21, same exit ladder, counted in the same trade/spend
  counters); confirmed `STRATEGY_SPACE_PINNED` enforced in `enforce_profile` identically to
  `LONG_TERM_PINNED`/`MACD_RSI_PINNED` (tested: env var and settings-row overrides both forced
  back to False on a prod profile); confirmed the dashboard stays read-only (`GET
  /api/strategies` only, covered by the existing write-endpoint guard test); confirmed the gate
  implementation matches §5 exactly (n≥30 floor, z=2.77 Bonferroni bound, fold check). Ran a
  scoped 42-file pytest pass: 1,826 passed, 0 failed. Ruff clean. **Verdict: safe_to_merge:
  true.** Non-blocking notes: paper defaults to `strategy_space_mode="act"` (places real paper
  orders once a side clears the gate, not shadow-only by default); shares R16's $1,500 daily
  budget with the other proposers by design; its own 6-fires/day cap counts fills only (same as
  MACD/RSI); `daily_bars` shares a per-host breaker with the existing daily-closes reader.
- 07:53-07:55 **Merged to `base_tsla`** at `2410b59` (`--no-ff`, zero conflicts — base_tsla had
  not moved from `a00654c` since the branch was cut, so this was a clean fast-forward-shaped
  merge). Confirmed flat (`[]` open positions) three times across the merge window. Restarted
  the live service while flat via `launchctl kickstart -k` at 07:55:3x ET — old process released
  its instance lock cleanly, new process (PID 69845) came up, Postgres mirror reconnected.
- 07:56-08:00 **Boot and health confirmed**: boot log prints the full `strategy_space ON`
  status line named in CLAUDE.md's new block — mode, mirror-source cross-check, the gate's own
  numbers, eligible sides today (0 of 36), the honesty caveat, every value and its source.
  `/api/status` shows `run_state: live`, heartbeat current, cycles advancing. `/api/strategies`
  correctly reports "not available yet" — confirmed in the code (`live.py`'s `after()`) that
  `view.json` is written only on in-session cycles, exactly as pre-registered in
  `docs/strategy-space.md` §14.1 ("written by G3b each **in-session** cycle") — not a bug; the
  page will show real boxes from the first cycle after 09:30 ET.
- 07:57-08:00 **Documentation closed out**: added the STRATEGY-SPACE block to CLAUDE.md
  section 4 (operator's verbatim words, what was built, the prod pin, the honest day-one gate
  result, rollback) and committed this status file, `98f3aca`. Logged a board note via
  `board_note.py` (and fixed two accidental stray `--help` entries from a wrong first call,
  in `docs/audit/archive/JOURNAL.md` and `docs/audit/research/launch/FRIDAY-RUNBOOK.md`).
  `docs/BUILD-STATUS.md` is auto-generated and left untouched per its own convention.
- **08:00 ET: done, live, before the open.** Total time 00:18-08:00 ET (≈7h40m), with 89
  minutes of buffer left before 09:30. Next: watch read-only through the session (per the
  operator's ask); after the close, work out why each strategy did or didn't fire and record
  it the same night.
