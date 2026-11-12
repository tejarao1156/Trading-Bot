"""The strategy-space catalog: the 50 gallery files, the 18 adapted signals, the bot's own 4.

Source: https://github.com/QuantJourneyOrg/quantjourney-bt/tree/main/strategies (Apache
License 2.0; see NOTICE). Every `gallery_*` field and every line number below was read from
the raw file on 3 Nov 2026 (file header: "Copyright (c) 2026 QuantJourney."), not from
memory and not from the design table. `source_lines` cites the lines that define the
signal and its parameters in that file.

Triage (docs/strategy-space.md section 3 and the build brief): 18 ADAPT (a live signal in
`SPECS`), 12 SAME_AS (the same entry as an ADAPT strategy; only order mechanics, sizing or
a portfolio overlay differ), 15 NA (not a single-stock entry signal) and 5 METHOD
(validation or parameter-search tools). The gallery's protective exits (stops, trailing
stops, brackets, bar-count exits) are order mechanics; the bot's own exit ladder replaces
them, so no SPEC carries one.

Where the source disagrees with the pre-registered table (section 3), the SOURCE wins and
the entry's `reason` says so with the line number:

* O05 (S-BRK20D): the level is the highest CLOSE of the prior 20 sessions (line 80), not the
  highest high. O07 (line 80) is the same.
* W03 (S-RSI35W): "weekly" is the rebalance (line 78); the RSI(14) is computed on DAILY bars
  (line 42; `granularity` defaults to "1d").
* W21 (S-BB20D): the band uses pandas `rolling(20).std()`, the sample deviation, ddof=1
  (line 51).
* W22 (S-MACDD): `ewm(span=n, adjust=False)`, seeded with the first value (lines 49-52).
"""

from __future__ import annotations

from types import MappingProxyType

from tbot.shadow_learning.strategy_space.types import (
    BotStrategy,
    CatalogEntry,
    Decision,
    SignalSpec,
)

__all__ = ["BOT_STRATEGIES", "CATALOG", "SPECS", "entry", "spec"]

_BASE = "https://github.com/QuantJourneyOrg/quantjourney-bt/blob/main/strategies/"
_ADAPT = "Entry signal ported; the gallery's own exits are replaced by the bot's exit ladder."

_ETF3 = "SPY, QQQ, IWM (liquid ETFs)"
_SECTORS = "XLB, XLE, XLF, XLI, XLK, XLP, XLU, XLV, XLY (US sector ETFs)"
_MULTI = "SPY, EFA, EEM, TLT, IEF, GLD, DBC, VNQ (multi-asset ETFs)"
_FX = "EURUSD, GBPUSD, AUDUSD, NZDUSD (spot-FX proxies)"


def _e(entry_id: str, source_file: str, title: str, logic: str, bars: str, instrument: str,
       decision: Decision, relevance: int, lines: str, *, strategy_id: str | None = None,
       reason: str = "", real_signal: bool = True) -> CatalogEntry:
    return CatalogEntry(
        id=entry_id, source_file=source_file, source_url=_BASE + source_file, title=title,
        gallery_logic=logic, gallery_bars=bars, gallery_instrument=instrument,
        real_signal=real_signal, relevance=relevance, decision=decision,
        strategy_id=strategy_id, reason=reason, source_lines=lines)


CATALOG: tuple[CatalogEntry, ...] = (
    _e("O01", "example_orders_01_market_sma_cross.py", "Market SMA crossover",
       "Buy on SMA(20) crossing above SMA(50), sell on the reverse cross.",
       "daily", _ETF3, "ADAPT", 3,
       "54-55 SMA features; 67-70 signal and entry; 94 SMA periods 20 and 50",
       strategy_id="S-SMA2050D", reason=_ADAPT),
    _e("O02", "example_orders_02_market_rsi_reversion.py", "Market RSI mean reversion",
       "Buy oversold liquid ETFs when RSI(14) is below 35, sell when RSI is above 60.",
       "daily", _ETF3, "ADAPT", 3,
       "50 RSI feature; 61 entry RSI below 35; 65 exit RSI above 60; 83 RSI period 14",
       strategy_id="S-RSI35D", reason=_ADAPT),
    _e("O03", "example_orders_03_limit_rsi_dip.py", "Limit RSI dip buyer",
       "Buy with a passive limit 1.5% below the close when RSI(14) is below 40, and sell a "
       "limit 3% above the entry.",
       "daily", _ETF3, "ADAPT", 2,
       "50 RSI feature; 63 entry RSI below 40; 72 buy limit 0.985 x close; "
       "84 exit limit 1.03 x entry; 103 RSI period 14",
       strategy_id="S-RSI40D", reason=_ADAPT),
    _e("O04", "example_orders_04_limit_trend_pullback.py", "Limit trend pullback",
       "In an uptrend (close above SMA(50)) place a buy limit 1% below the close; take profit "
       "at 4% or sell at market if the trend fails.",
       "daily", _ETF3, "ADAPT", 4,
       "50 SMA(50) feature; 63 entry close above SMA(50); 72 buy limit 0.99 x close; "
       "87 take-profit 1.04 x entry; 106 SMA period 50",
       strategy_id="S-PULLBACK", reason=_ADAPT),
    _e("O05", "example_orders_05_stop_breakout_entry.py", "Stop breakout entry",
       "Place a buy stop 0.2% above the highest close of the prior 20 bars; hold 10 bars, "
       "then sell at market.",
       "daily", _ETF3, "ADAPT", 3,
       "55 adjusted close; 60 needs 21 bars; 80 prior high = max of the previous 20 closes; "
       "83 stop = 1.002 x prior high; 73 exit after 10 bars",
       strategy_id="S-BRK20D",
       reason="The level is the highest CLOSE of the prior 20 sessions (source line 80), not "
              "the highest high the design table says. " + _ADAPT),
    _e("O06", "example_orders_06_stop_loss_protection.py", "Protective stop loss",
       "Enter on the SMA(20/50) trend and attach a 5% protective stop.",
       "daily", _ETF3, "SAME_AS", 3,
       "50-51 SMA features; 63-69 signal and entry; 82 stop at 0.95 x entry; 107 SMA periods",
       strategy_id="S-SMA2050D",
       reason="same entry; only a 5% protective stop differs (order mechanics; the bot uses "
              "its own exit ladder)"),
    _e("O07", "example_orders_07_stop_limit_breakout.py", "Stop-limit breakout",
       "Buy with a stop-limit above the highest close of the prior 20 bars; the limit caps "
       "the price paid.",
       "daily", _ETF3, "SAME_AS", 2,
       "55 adjusted close; 80 prior high = max of the previous 20 closes; 83 stop = 1.002 x; "
       "84 limit = 1.004 x stop; 73 exit after 12 bars",
       strategy_id="S-BRK20D",
       reason="same breakout; only the stop-limit order type differs"),
    _e("O08", "example_orders_08_stop_limit_protection.py", "Stop-limit protection",
       "Enter on the SMA(20/50) trend, then protect the downside with a stop-limit sell.",
       "daily", _ETF3, "SAME_AS", 3,
       "50-51 SMA features; 63-69 signal and entry; 82-83 stop 0.96 x and limit 0.955 x entry",
       strategy_id="S-SMA2050D",
       reason="same entry; only a stop-limit protective exit differs"),
    _e("O09", "example_orders_09_trailing_stop_trend.py", "Trailing stop trend",
       "Enter on the SMA(20/50) trend and let a 4% trailing stop manage the exit.",
       "daily", _ETF3, "SAME_AS", 3,
       "50-51 SMA features; 63-69 signal and entry; 80 trailing stop 4%",
       strategy_id="S-SMA2050D",
       reason="same entry; only a 4% trailing stop differs"),
    _e("O10", "example_orders_10_trailing_stop_rsi.py", "RSI entry with trailing stop",
       "Buy when RSI(14) is below 38, then let a 5% trailing stop handle risk; sell at market "
       "if RSI rises above 65.",
       "daily", _ETF3, "ADAPT", 4,
       "54 RSI feature; 69 entry RSI below 38; 80 trailing stop 5%; 84 exit RSI above 65; "
       "103 RSI period 14",
       strategy_id="S-RSI38D", reason=_ADAPT),
    _e("O11", "example_orders_11_trailing_stop_limit.py", "Trailing stop-limit",
       "Enter on the SMA(20/50) trend with a trailing stop that converts to a limit order.",
       "daily", _ETF3, "SAME_AS", 3,
       "50-51 SMA features; 63-69 signal and entry; 80-81 trail 4% and limit offset 0.5%",
       strategy_id="S-SMA2050D",
       reason="same entry; only a trailing stop-limit differs"),
    _e("O12", "example_orders_12_bracket_trend.py", "Bracket trend",
       "Enter on the SMA(20/50) trend and attach a +6% take-profit and -3% stop-loss bracket.",
       "daily", _ETF3, "SAME_AS", 3,
       "50-51 SMA features; 63-69 signal and entry; 73-74 bracket 1.06 x and 0.97 x",
       strategy_id="S-SMA2050D",
       reason="same entry; only a +6%/-3% bracket differs"),
    _e("O13", "example_orders_13_bracket_rsi_reversion.py", "Bracket RSI reversion",
       "Buy when RSI(14) is below 35 with a +4% take-profit and -2% stop-loss bracket; sell "
       "at market if RSI rises above 70.",
       "daily", _ETF3, "SAME_AS", 5,
       "50 RSI feature; 62 entry RSI below 35; 66-67 bracket 1.04 x and 0.98 x; "
       "78 exit RSI above 70; 96 RSI period 14",
       strategy_id="S-RSI35D",
       reason="same entry (RSI14 below 35); only the exit (RSI above 70, +4%/-2% bracket) "
              "differs"),
    _e("O14", "example_orders_14_oco_dip_or_breakout.py", "OCO dip or breakout",
       "Every 5th bar submit two competing buy orders, a limit 2% below the close and a stop "
       "2% above it; whichever fills first cancels the other.",
       "daily", _ETF3, "NA", 1,
       "75 acts on every 5th bar; 89 limit 0.98 x close; 100 stop 1.02 x close; "
       "68 exit after 10 bars",
       reason="no signal: it fires on a bar count (every 5th bar), not on the market",
       real_signal=False),
    _e("O15", "example_orders_15_intraday_5m_bracket_reversion.py",
       "Intraday 5m bracket reversion",
       "On 5-minute bars buy oversold RSI(14) dips (below 30) and wrap each entry in a "
       "+0.6% / -0.4% bracket.",
       "5-minute", _ETF3, "ADAPT", 7,
       "60 RSI feature; 75 entry RSI below 30; 79-80 bracket 1.006 x and 0.996 x; "
       "102 granularity 5m; 109 RSI period 14",
       strategy_id="S-RSI30M5", reason=_ADAPT),
    _e("O16", "example_orders_16_intraday_30m_stop_breakout.py", "Intraday 30m stop breakout",
       "On 30-minute bars place a buy stop 0.1% above the highest high of the prior 12 bars; "
       "sell at market after 8 bars.",
       "30-minute", _ETF3, "ADAPT", 6,
       "56-57 lookback 12 and hold 8 bars; 68 high feature; 93 prior high = max of the "
       "previous 12 highs; 105 stop = 1.001 x prior high; 120 granularity 30m",
       strategy_id="S-BRK12M30", reason=_ADAPT),
    _e("O17", "example_orders_17_monthly_rotation_orders.py",
       "Monthly event-driven rotation",
       "On the first bar of each month rank 8 ETFs by 6-month momentum and hold the top 3.",
       "daily (monthly event)", _MULTI, "NA", 1,
       "45-46 lookback 126 and top 3; 54-57 monthly event; 66-67 rank by momentum",
       reason="cross-sectional rotation across 8 ETFs; one stock has no cross-section"),
    _e("O18", "example_orders_18_signal_change_rotation_orders.py",
       "Signal-change rotation (orders)",
       "Trade only when the SMA(20/50) signal flips: buy on a flat-to-long flip, sell on "
       "long-to-flat.",
       "daily", _ETF3, "SAME_AS", 3,
       "52-53 SMA features; 63-68 signal and flat-to-long event; 73 long-to-flat event",
       strategy_id="S-SMA2050D",
       reason="same SMA20/50 flip; market orders only"),
    _e("O19", "example_orders_19_fx_momentum_lots.py", "FX momentum with standard lots",
       "Trade four USD-quoted FX pairs in the direction of six-month (126-session) momentum, "
       "sized in whole lots by ATR risk.",
       "daily", _FX, "ADAPT", 2,
       "91 lookback 126; 123 price 126 sessions ago; 128 direction: long if the price is "
       "above it, else short",
       strategy_id="S-MOM126D", reason=_ADAPT),
    _e("O20", "example_orders_20_futures_donchian_contracts.py", "Futures Donchian contracts",
       "A 55-day Donchian breakout across index, energy and metal futures, sized by ATR risk.",
       "daily", "MES, MNQ, CL, GC (continuous futures)", "ADAPT", 2,
       "94 window 55; 126-127 prior 55-bar high and low; 132-137 long above the high, short "
       "below the low",
       strategy_id="S-DON55D", reason=_ADAPT),
    _e("W01", "example_weights_01_sma_daily.py", "Daily SMA trend",
       "Hold each sector ETF only when SMA(50) is above SMA(200).",
       "daily", _SECTORS, "ADAPT", 2,
       "55-58 signal (fast above slow, valid only when both exist); 97 SMA periods 50 and 200",
       strategy_id="S-SMA50200D", reason=_ADAPT),
    _e("W02", "example_weights_02_monthly_drift_etf.py", "Monthly ETF trend with drift band",
       "SMA(50/200) trend filter on a diversified ETF universe, rebalanced monthly with a 5% "
       "drift band.",
       "daily (monthly rebalance)", _MULTI, "SAME_AS", 1,
       "42-45 signal; 67 monthly rebalance with a 5% drift band; 69 SMA periods 50 and 200",
       strategy_id="S-SMA50200D",
       reason="same trend signal; only a drift-band rebalance differs"),
    _e("W03", "example_weights_03_weekly_rsi_reversion.py", "Weekly RSI mean reversion",
       "Enter when RSI(14) of daily closes is below 35, stay long until it rises above 60; "
       "the book is rebalanced on Fridays.",
       "daily RSI, weekly (Friday) rebalance", _SECTORS, "ADAPT", 6,
       "42 RSI feature; 50 entry RSI below 35; 52 exit RSI above 60; 78 weekly rebalance "
       "(Friday); 80 RSI period 14",
       strategy_id="S-RSI35W",
       reason="RSI(14) is computed on DAILY bars (source lines 42 and 80; granularity "
              "defaults to 1d); only the rebalance is weekly (line 78). Read here at each "
              "completed week's last close, not on weekly bars as the design table says. "
              + _ADAPT),
    _e("W04", "example_weights_04_quarterly_dual_momentum.py", "Quarterly dual momentum",
       "Rank ETFs by 12-month return and hold the top two only if the return is positive.",
       "daily (quarterly rebalance)", _MULTI, "NA", 2,
       "45 adjusted close; 51 picks the top n with a positive return; 76 quarterly rebalance",
       reason="cross-sectional: ranks many assets"),
    _e("W05", "example_weights_05_monthly_inverse_vol.py", "Monthly inverse-volatility basket",
       "Stay long all assets and size each by its inverse 63-day volatility.",
       "daily (monthly rebalance)", _MULTI, "NA", 1,
       "46-50 always invested after warm-up; 52 63-day realized volatility; 71 monthly "
       "rebalance",
       reason="no signal: always invested; inverse-volatility sizing only",
       real_signal=False),
    _e("W06", "example_weights_06_signal_change_defensive.py",
       "Signal-change defensive rotation",
       "If SPY is above its SMA(200) hold risk ETFs, otherwise hold defensive ETFs.",
       "daily", _MULTI, "NA", 3,
       "46 SMA(200) feature; 49 SPY above its SMA(200); 83 SMA period 200",
       reason="needs live SPY bars (a regime filter); not wired"),
    _e("W07", "example_weights_07_intraday_rsi_15m.py", "Intraday RSI on 15-minute bars",
       "Hold an equal-weight basket when RSI(14) on 15-minute bars is oversold: enter below "
       "35, stay in until RSI rises above 55.",
       "15-minute", _ETF3, "ADAPT", 7,
       "51 RSI feature; 59 entry RSI below 35; 61 exit RSI above 55; 81 granularity 15m; "
       "89 RSI period 14",
       strategy_id="S-RSI35M15", reason=_ADAPT),
    _e("W08", "example_weights_08_intraday_1m_ema_scalp.py", "Intraday 1-minute EMA scalp",
       "Hold each name only while its EMA(9) is above its EMA(21) on 1-minute bars.",
       "1-minute", _ETF3, "ADAPT", 5,
       "53-54 EMA features; 55-56 signal (fast above slow); 72 granularity 1m; "
       "80 EMA periods 9 and 21",
       strategy_id="S-EMA921M1", reason=_ADAPT),
    _e("W09", "example_weights_09_intraday_1h_sma_trend.py", "Intraday 1-hour SMA trend",
       "On hourly bars hold each name only while SMA(10) is above SMA(30).",
       "1-hour", _ETF3, "ADAPT", 4,
       "54-55 SMA features; 56-57 signal (fast above slow); 73 granularity 1h; "
       "81 SMA periods 10 and 30",
       strategy_id="S-SMA1030H1", reason=_ADAPT),
    _e("W10", "example_weights_10_monthly_circuit_breaker.py",
       "Monthly trend with circuit breaker",
       "SMA(50/200) trend on an ETF basket, rebalanced monthly, with a -15% drawdown breaker "
       "and a 10-day cooldown.",
       "daily (monthly rebalance)", _MULTI, "SAME_AS", 2,
       "45-48 signal; 69-74 rebalance policy with the 15% drawdown breaker and 10-day "
       "cooldown; 76 SMA periods 50 and 200",
       strategy_id="S-SMA50200D",
       reason="same trend signal; only a drawdown halt differs (the bot has its own halts)"),
    _e("W11", "example_weights_11_quarterly_te_cost_gate.py",
       "Quarterly momentum with tracking-error and cost gate",
       "Quarterly 6-month momentum rotation (top 3) with a tracking-error trigger and an "
       "annual turnover budget.",
       "daily (quarterly rebalance)", _MULTI, "NA", 2,
       "45-46 lookback 126 and top 3; 52 momentum; 76-81 tracking error 6% and turnover 4x",
       reason="portfolio rebalance mechanics (tracking error, turnover budget)"),
    _e("W12", "example_weights_12_daily_partial_drift.py",
       "Daily momentum with partial drift rebalance",
       "Hold names whose 63-session momentum is positive, weighted by momentum, and trade "
       "only the positions that drifted more than 10% from target.",
       "daily", _SECTORS, "NA", 1,
       "44 lookback 63; 48-49 signal (momentum above 0); 72-77 partial-drift rebalance",
       reason="portfolio rebalance mechanics (partial drift)"),
    _e("W13", "example_weights_13_pairs_ratio_zscore.py", "Pairs trading (ratio z-score)",
       "Trade the KO/PEP log-ratio spread: z-score over 60 bars, enter beyond 2, exit inside "
       "0.5.",
       "daily", "KO / PEP pair", "NA", 5,
       "50-52 lookback 60, entry 2.0, exit 0.5; 58 z-score of the spread; 88 instruments",
       reason="needs a second stock (a pair) live; not wired"),
    _e("W14", "example_weights_14_pairs_hedge_ratio.py", "Pairs trading (rolling hedge ratio)",
       "The same pair premise, with the spread built from a rolling OLS hedge ratio.",
       "daily", "EWA / EWC pair", "NA", 3,
       "50-52 lookback 60, entry 2.0, exit 0.5; 58-60 hedge ratio, spread and z-score; "
       "90 instruments",
       reason="needs a second stock (a pair) live; not wired"),
    _e("W15", "example_weights_15_cross_sectional_momentum.py",
       "Cross-sectional momentum (long/short)",
       "Each month rank sector ETFs by 12-month return; long the top 3, short the bottom 3.",
       "daily (monthly rebalance)", _SECTORS, "NA", 1,
       "45-46 lookback 252 and 3 per side; 52-56 ranking; 82 monthly rebalance",
       reason="cross-sectional"),
    _e("W16", "example_weights_16_cross_sectional_reversal.py",
       "Cross-sectional short-term reversal",
       "Each week rank sector ETFs by 1-month return; long the 3 biggest losers, short the "
       "3 biggest winners.",
       "daily (weekly rebalance)", _SECTORS, "NA", 2,
       "47-48 lookback 21 and 3 per side; 54-58 ranking; 84 weekly rebalance (Friday)",
       reason="cross-sectional"),
    _e("W17", "example_weights_17_vol_target_trend.py", "Volatility-targeted trend",
       "SMA(50/200) trend basket scaled to a 10% annualized volatility target.",
       "daily (monthly rebalance)", _MULTI, "SAME_AS", 2,
       "46-49 signal; 71 VolTargetModel(target 0.10, lookback 63, max leverage 1.5); "
       "73 SMA periods 50 and 200",
       strategy_id="S-SMA50200D",
       reason="same trend signal; only volatility-target sizing differs"),
    _e("W18", "example_weights_18_vol_target_momentum.py",
       "Volatility-targeted momentum basket",
       "Hold the top 3 ETFs by positive 6-month return, scaled to a 15% volatility target.",
       "daily (monthly rebalance)", _MULTI, "NA", 2,
       "45-46 lookback 126 and top 3; 52-53 picks with positive momentum; docstring 16 "
       "VolTargetModel(0.15, lookback 42, max leverage 2.0)",
       reason="cross-sectional top-3 selection"),
    _e("W19", "example_weights_19_risk_parity_multiasset.py", "Risk parity (multi-asset)",
       "Hold all assets with equal-risk-contribution weights; there is no entry signal.",
       "daily (monthly rebalance)", _MULTI, "NA", 1,
       "48-53 always invested after warm-up; docstring 17 RiskParityModel(lookback 63)",
       reason="no signal: allocation only", real_signal=False),
    _e("W20", "example_weights_20_risk_parity_capped.py", "Risk parity with position cap",
       "Equal-risk-contribution weights across sector ETFs, capped at 25% each; there is no "
       "entry signal.",
       "daily (monthly rebalance)", _SECTORS, "NA", 1,
       "48-53 always invested after warm-up; docstring 15 RiskParityModel(126) then "
       "PositionLimitModel(0.25)",
       reason="no signal: allocation only", real_signal=False),
    _e("W21", "example_weights_21_bollinger_reversion.py", "Bollinger band mean reversion",
       "Buy when the close is below the lower band (SMA(20) minus 2 sample standard "
       "deviations) and exit when it rises above the midline.",
       "daily", _SECTORS, "ADAPT", 7,
       "45-46 window 20 and 2.0 deviations; 50-52 mid, std and lower band; 61 entry close "
       "below the lower band; 63 exit close above the midline",
       strategy_id="S-BB20D",
       reason="The deviation is the sample one: pandas rolling(20).std(), ddof=1 (source "
              "line 51). " + _ADAPT),
    _e("W22", "example_weights_22_macd_trend.py", "MACD trend",
       "Hold each name while its MACD line (EMA12 minus EMA26) is above its signal line "
       "(EMA9 of the MACD line).",
       "daily", _SECTORS, "ADAPT", 7,
       "45 periods 12, 26 and 9; 49-52 EMAs and signal line with ewm(adjust=False); "
       "54 signal: MACD above its signal line",
       strategy_id="S-MACDD",
       reason="The EMAs are pandas ewm(span, adjust=False), seeded with the first value "
              "(source lines 49-52), not with a mean. " + _ADAPT),
    _e("W23", "example_weights_23_fx_time_series_momentum.py", "FX time-series momentum",
       "Trade each USD-quoted FX pair in the direction of its 126-session return, scaled by "
       "inverse 63-day volatility.",
       "daily (monthly rebalance)", _FX, "SAME_AS", 3,
       "44 momentum lookback 126; 48-49 sign of the return; 50-52 63-day volatility",
       strategy_id="S-MOM126D",
       reason="same 126-session momentum sign; only inverse-volatility sizing differs"),
    _e("W24", "example_weights_24_fx_cross_sectional_momentum.py",
       "FX cross-sectional momentum",
       "Rank four FX pairs by 3-month return; long the strongest, short the weakest.",
       "daily (monthly rebalance)", _FX, "NA", 1,
       "44-45 lookback 63 and 1 name per side; 48 scores; 55-56 longs and shorts",
       reason="cross-sectional"),
    _e("W25", "example_weights_25_continuous_futures_trend.py",
       "Continuous futures trend proxy",
       "Long/short trend following: MA(63) against MA(252), with inverse-volatility weights.",
       "daily (month-end rebalance)", "MES, MNQ, ZN, CL, GC, ZC (continuous futures)",
       "ADAPT", 4,
       "45-47 windows 63, 252 and volatility 63; 50-51 rolling means; 53 signal: sign of "
       "fast minus slow",
       strategy_id="S-MA63252D", reason=_ADAPT),
    _e("WF01", "example_wf_01_rolling_walkforward.py", "Rolling walk-forward validation",
       "Validate an SMA(50/200) trend strategy with a rolling walk-forward and a pre-OOS "
       "purge gap.",
       "daily", _SECTORS, "METHOD", 0,
       "10-12 idea; 108 scheme rolling; 112-113 purge 5 days and 1%",
       reason="a validation method (rolling walk-forward); used to test the others",
       real_signal=False),
    _e("WF02", "example_wf_02_expanding_walkforward.py", "Expanding walk-forward validation",
       "The same SMA(50/200) strategy validated with an expanding walk-forward.",
       "daily", _SECTORS, "METHOD", 0,
       "10-13 idea; 107 scheme expanding; 111-112 purge 5 days and 1%",
       reason="a validation method (expanding walk-forward)", real_signal=False),
    _e("WF03", "example_wf_03_anchored_purge_embargo.py", "Anchored walk-forward with purge",
       "Validate a weekly RSI mean-reversion strategy with an anchored walk-forward and a "
       "pre-OOS purge.",
       "daily RSI, weekly rebalance", _SECTORS, "METHOD", 0,
       "10-12 idea; 117 scheme anchored; 121-122 purge 10 days and 2%",
       reason="a validation method (purge and embargo)", real_signal=False),
    _e("WF04", "example_wf_04_grid_search_optimization.py", "Grid search optimization",
       "Find the best SMA fast/slow pair by an exhaustive 3 x 3 grid search scored by Sharpe.",
       "daily", _SECTORS, "METHOD", 0,
       "105-108 parameter grid; 109 objective sharpe",
       reason="a parameter search; its own docstring says an in-sample optimum should never "
              "be trusted, so nothing is tuned",
       real_signal=False),
    _e("WF05", "example_wf_05_optuna_tpe_optimization.py", "Optuna TPE optimization",
       "Search SMA fast/slow windows with Optuna's TPE sampler (30 trials), then validate the "
       "winner with a rolling walk-forward.",
       "daily", _SECTORS, "METHOD", 0,
       "116-119 parameter space; 120 trials",
       reason="a Bayesian parameter search; not used to tune", real_signal=False),
)


def _s(strategy_id: str, from_ids: tuple[str, ...], timeframe: str, call_rule: str,
       put_rule: str, params: dict[str, float], warmup_bars: int) -> SignalSpec:
    """One pre-registered signal. Its parameters are READ-ONLY: a frozen dataclass does not
    freeze a dict inside it, and a pre-registered number must not change in a running process
    (`spec("S-RSI35D").params["entry"] = 99` raises TypeError)."""
    return SignalSpec(strategy_id=strategy_id, from_ids=from_ids, timeframe=timeframe,  # type: ignore[arg-type]
                      call_rule=call_rule, put_rule=put_rule,
                      params=MappingProxyType(dict(params)), warmup_bars=warmup_bars)


_RSI = {"period": 14}

SPECS: tuple[SignalSpec, ...] = (
    _s("S-SMA2050D", ("O01", "O06", "O08", "O09", "O11", "O12", "O18"), "1d",
       "SMA20 crosses above SMA50", "SMA20 crosses below SMA50",
       {"fast": 20, "slow": 50}, 51),
    _s("S-RSI35D", ("O02", "O13"), "1d",
       "RSI14 crosses below 35", "RSI14 crosses above 65",
       {**_RSI, "entry": 35, "mirror": 65}, 15),
    _s("S-RSI40D", ("O03",), "1d",
       "RSI14 crosses below 40", "RSI14 crosses above 60",
       {**_RSI, "entry": 40, "mirror": 60}, 15),
    _s("S-PULLBACK", ("O04",), "1m",
       "prior close above SMA50 and a 1-minute close at or below 0.99 x the prior close; "
       "first time this session",
       "prior close below SMA50 and a 1-minute close at or above 1.01 x the prior close; "
       "first time this session",
       {"sma": 50, "call_factor": 0.99, "put_factor": 1.01}, 51),
    _s("S-BRK20D", ("O05", "O07"), "1m",
       "a 1-minute close above 1.002 x the highest close of the prior 20 sessions; first "
       "time this session",
       "a 1-minute close below 0.998 x the lowest close of the prior 20 sessions; first "
       "time this session",
       {"window": 20, "call_factor": 1.002, "put_factor": 0.998}, 20),
    _s("S-RSI38D", ("O10",), "1d",
       "RSI14 crosses below 38", "RSI14 crosses above 62",
       {**_RSI, "entry": 38, "mirror": 62}, 15),
    _s("S-RSI30M5", ("O15",), "5m",
       "RSI14 crosses below 30", "RSI14 crosses above 70",
       {**_RSI, "entry": 30, "mirror": 70}, 15),
    _s("S-BRK12M30", ("O16",), "1m",
       "a 1-minute close above 1.001 x the highest high of the prior 12 closed 30-minute "
       "bars (edge on 1-minute closes)",
       "a 1-minute close below 0.999 x the lowest low of the prior 12 closed 30-minute bars "
       "(edge on 1-minute closes)",
       {"bars": 12, "call_factor": 1.001, "put_factor": 0.999}, 12),
    _s("S-MOM126D", ("O19", "W23"), "1d",
       "126-session return turns positive", "126-session return turns negative",
       {"lookback": 126}, 127),
    _s("S-DON55D", ("O20",), "1d",
       "close above the highest high of the prior 55 sessions",
       "close below the lowest low of the prior 55 sessions",
       {"window": 55}, 56),
    _s("S-SMA50200D", ("W01", "W02", "W10", "W17"), "1d",
       "SMA50 crosses above SMA200", "SMA50 crosses below SMA200",
       {"fast": 50, "slow": 200}, 201),
    _s("S-RSI35W", ("W03",), "1w",
       "daily RSI14, read at each week's last close, crosses below 35",
       "daily RSI14, read at each week's last close, crosses above 65",
       {**_RSI, "entry": 35, "mirror": 65}, 15),
    _s("S-RSI35M15", ("W07",), "15m",
       "RSI14 crosses below 35", "RSI14 crosses above 65",
       {**_RSI, "entry": 35, "mirror": 65}, 15),
    _s("S-EMA921M1", ("W08",), "1m",
       "EMA9 crosses above EMA21", "EMA9 crosses below EMA21",
       {"fast": 9, "slow": 21}, 21),
    _s("S-SMA1030H1", ("W09",), "60m",
       "SMA10 crosses above SMA30", "SMA10 crosses below SMA30",
       {"fast": 10, "slow": 30}, 30),
    _s("S-BB20D", ("W21",), "1d",
       "close crosses below the lower band (SMA20 minus 2 sample standard deviations)",
       "close crosses above the upper band (SMA20 plus 2 sample standard deviations)",
       {"window": 20, "num_std": 2.0}, 20),
    _s("S-MACDD", ("W22",), "1d",
       "MACD(12,26) crosses above its signal(9)", "MACD(12,26) crosses below its signal(9)",
       {"fast": 12, "slow": 26, "signal": 9}, 35),
    _s("S-MA63252D", ("W25",), "1d",
       "MA63 crosses above MA252", "MA63 crosses below MA252",
       {"fast": 63, "slow": 252}, 253),
)

# The bot's own strategies, for display only. `tab` is a TABS id of src/tbot/web/static/
# index.html. UI-8 step 1 (dashboard-and-shadow-learning redesign, 2026-11-05) cut the dashboard
# from twelve tabs to two ("paper", "shadow"); the opening drive, MACD/RSI and the long-term
# strategy each have their real panel on Paper Trading, and the signal desk's ranking table sits
# on Shadow/Learning.
BOT_STRATEGIES: tuple[BotStrategy, ...] = (
    BotStrategy(
        id="BOT-DRIVE", title="Opening drive",
        logic="If TSLA has moved at least the configured threshold from the official open "
              "inside the entry window, buy the nearest expiry in the direction of the move "
              "and let the existing exit rules manage it out. The setting "
              "opening_drive_max_fires_per_day limits this to 15 times a day on paper and "
              "once a day on a prod profile.",
        endpoint="/api/opening_drive", tab="paper"),
    BotStrategy(
        id="BOT-MACDRSI", title="MACD/RSI reversal (paper)",
        logic="On the newest closed five-minute bar, buy a call when RSI(14) is at or under "
              "30 and the MACD(12,26,9) histogram is below zero and has just turned up (the "
              "put is the mirror), and ignore flat markets.",
        endpoint="/api/macd_rsi", tab="paper"),
    BotStrategy(
        id="BOT-LONGTERM", title="Long-term strategy (paper)",
        logic="Hold a TSLA call or put for weeks, not minutes: a contract of at most $1,000, "
              "14 to 90 days to expiry, sold for a profit of about 15%.",
        endpoint="/api/long_term", tab="paper"),
    BotStrategy(
        id="BOT-DESK", title="Signal desk",
        logic="Runs the lab's own direction generators (conviction, momentum, mean reversion, "
              "MACD cross, negative gamma) live and ranks them every cycle.",
        endpoint="/api/signals", tab="shadow"),
)

_ENTRY_BY_ID = {e.id: e for e in CATALOG}
_SPEC_BY_ID = {s.strategy_id: s for s in SPECS}


def entry(entry_id: str) -> CatalogEntry:
    """The catalog entry with this id (O01..O20, W01..W25, WF01..WF05); KeyError if unknown."""
    return _ENTRY_BY_ID[entry_id]


def spec(strategy_id: str) -> SignalSpec:
    """The adapted signal with this strategy id; KeyError if unknown."""
    return _SPEC_BY_ID[strategy_id]
