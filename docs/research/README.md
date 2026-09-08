# Research notes

The evidence base for `../PRD.md`. Nothing in the PRD is asserted
without a source here or a measurement recorded in the plan appendices.

| Topic | File | Findings |
|---|---|---|
| OpenRouter free models and zero-cost, rate-limit-aware LLM model rotation (with fallback f | [openrouter-free-models-and-zero-cost-rate-limit-aware-llm-mo.md](openrouter-free-models-and-zero-cost-rate-limit-aware-llm-mo.md) | 31 |
| Alpaca paper trading for US equity options (TSLA) — capabilities, order rules, market data | [alpaca-paper-trading-for-us-equity-options-tsla.md](alpaca-paper-trading-for-us-equity-options-tsla.md) | 36 |
| Backtesting TSLA option strategies with zero paid data: free historical sources, modelled  | [backtesting-tsla-option-strategies-with-zero-paid-data.md](backtesting-tsla-option-strategies-with-zero-paid-data.md) | 42 |
| FREE, legitimate sources of TSLA/Tesla-moving news and sentiment pollable every 1-2 minute | [free-legitimate-sources-of-tsla-tesla-moving-news-and-sentim.md](free-legitimate-sources-of-tsla-tesla-moving-news-and-sentim.md) | 38 |
| Free US option-chain data sources for TSLA (quotes, OI, volume, IV, greeks) and computing  | [free-us-option-chain-data-sources-for-tsla-quotes-oi-volume-.md](free-us-option-chain-data-sources-for-tsla-quotes-oi-volume-.md) | 35 |
| US equity options market rules and edge cases a rule-enforcing TSLA options paper-trading  | [us-equity-options-market-rules-and-edge-cases-a-rule-enforci.md](us-equity-options-market-rules-and-edge-cases-a-rule-enforci.md) | 38 |
| Supabase FREE tier as system of record for a real-time TSLA options paper-trading bot (lim | [supabase-free-tier-as-system-of-record-for-a-real-time-tsla-.md](supabase-free-tier-as-system-of-record-for-a-real-time-tsla-.md) | 39 |
| Free sources of ~5 years of 5-minute (or 1-minute) historical OHLCV bars for TSLA plus dai | [free-sources-of-5-years-of-5-minute-or-1-minute-historical-o.md](free-sources-of-5-years-of-5-minute-or-1-minute-historical-o.md) | 41 |
| Free historical news archives (5 years back) with minute-level timestamps for explaining T | [free-historical-news-archives-5-years-back-with-minute-level.md](free-historical-news-archives-5-years-back-with-minute-level.md) | 40 |
| Methodology for (a) an automated intraday event study labeling notable 5-minute TSLA candl | [methodology-for-a-an-automated-intraday-event-study-labeling.md](methodology-for-a-an-automated-intraday-event-study-labeling.md) | 64 |
| TradingAgents cited claims | [tradingagents-claims.md](tradingagents-claims.md) | 562 |

## How to read confidence ratings

- **high** — stated by a primary source (official docs, pricing page, API reference) and quoted.
- **medium** — primary source but ambiguous, or corroborated secondary sources.
- **low** — single secondary source. Never used as a load-bearing input.

Where sources conflicted, the conflict is recorded rather than resolved silently. Those
cases became the day-one empirical tests in `../PRD.md` section 15.1.
