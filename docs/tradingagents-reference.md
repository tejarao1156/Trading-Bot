# TradingAgents — architecture reference

Upstream: [TauricResearch/TradingAgents](https://github.com/TauricResearch/TradingAgents)
Version described: **commit `9dee508c44662702281a8dbaad1f7b42179b5ba7`** (v0.4.1, 2026-09-01),
18,085 lines of Python across 155 files.

Every claim below cites `path:line` in that commit. Verified by ten subsystem readers plus
adversarial accuracy and completeness checkers, and spot-checked directly against source.

This document exists so Trading-Bot can borrow what works. Section 11 lists exactly what we take.

---

## 1. What it is

A multi-agent framework that simulates a trading firm. Language-model agents in specialised roles
analyse a ticker for a date, argue about it, and emit a rating. It is built on LangGraph, supports
many model providers, and pulls from Yahoo Finance, Alpha Vantage, Reddit, StockTwits, FRED and
Polymarket.

It produces a **rating**, not an order. There is no execution, no position sizing against a real
account, no fills, and no profit and loss. That gap is the bulk of what Trading-Bot must add.

---

## 2. The graph

`TradingAgentsGraph` (`tradingagents/graph/trading_graph.py:79`) is the single orchestrator.

### Node inventory

Four analysts are registered in a frozen table, `ANALYST_NODE_SPECS`
(`tradingagents/graph/analyst_execution.py:20-53`), each an `AnalystNodeSpec` of
`(key, agent_node, clear_node, tool_node, report_key)`. `build_analyst_execution_plan`
(`analyst_execution.py:56-69`) turns a selection into a plan.

| Key | Node label | Writes to state |
|---|---|---|
| `market` | Market Analyst | `market_report` |
| `social` | Sentiment Analyst | `sentiment_report` |
| `news` | News Analyst | `news_report` |
| `fundamentals` | Fundamentals Analyst | `fundamentals_report` |

Each analyst contributes three nodes: the agent, a tool node, and a message-clear node
(`setup.py:98-101`). Eight further nodes are fixed (`setup.py:104-111`): Bull Researcher, Bear
Researcher, Research Manager, Trader, Aggressive Analyst, Neutral Analyst, Conservative Analyst,
Portfolio Manager.

### Edge wiring (`setup.py:113-154`, verified)

```
START -> first analyst

per analyst:
    analyst --conditional--> [tool node, clear node]
    tool node -> analyst                    (the tool loop)
    clear node -> next analyst, or Bull Researcher if last

Bull Researcher  --conditional(DEBATE_PATH_MAP)--> Bull | Bear | Research Manager
Bear Researcher  --conditional(DEBATE_PATH_MAP)--> Bull | Bear | Research Manager
Research Manager -> Trader
Trader           -> Aggressive Analyst
Aggressive   --conditional(RISK_ANALYSIS_PATH_MAP)--> Aggressive | Conservative | Neutral | Portfolio Manager
Conservative --conditional(RISK_ANALYSIS_PATH_MAP)--> (same)
Neutral      --conditional(RISK_ANALYSIS_PATH_MAP)--> (same)
Portfolio Manager -> END
```

Both routers are given the **complete** path map (`setup.py:28-42`), not just the branches they
expect, so label drift can never crash LangGraph on a missing key. A test enumerates router
outputs against the map (`tests/test_risk_router_path_map.py:25-81`). This is a small idea worth
stealing.

### Debate termination is a counter, not a judgement

`ConditionalLogic` (`tradingagents/graph/conditional_logic.py:9-73`) ends the research debate when
`investment_debate_state.count >= 2 * max_debate_rounds` (`conditional_logic.py:52-61`) and the
risk debate when `risk_debate_state.count >= 3 * max_risk_discuss_rounds`
(`conditional_logic.py:63-73`). Each speaker increments the counter and stamps its identity
(`bull_researcher.py:52-59`, `aggressive_debator.py:53,59`). With the default of one round the
research debate is Bull, then Bear, then Research Manager.

No model decides when to stop. LangGraph's `recursion_limit`, default 100 from `max_recur_limit`,
is the only secondary backstop (`propagation.py:78`, `default_config.py:118`).

### The tool loop and the context reset

An analyst routes to its tool node when the last message carries tool calls, and to its clear node
otherwise (`conditional_logic.py:14-50`). The clear node, `create_msg_delete()`
(`agent_utils.py:204-228`), removes every message and inserts one instrument-anchored placeholder.
So context does not accumulate across analysts; results travel through typed state keys instead of
chat history. For a bot that runs all day this bounding matters more than it does upstream.

---

## 3. State schema

Three TypedDicts in `tradingagents/agents/utils/agent_states.py`.

**`AgentState`** (`agent_states.py:47-76`), extending LangGraph's `MessagesState`:

| Field | Meaning |
|---|---|
| `messages` | `add_messages` reducer; seeded `[("human", ticker)]` |
| `company_of_interest` | ticker as typed, not normalised |
| `asset_type` | `stock` (default) or `crypto` |
| `instrument_context` | identity paragraph; may be empty on the fallback path |
| `trade_date` | `YYYY-MM-DD` |
| `sender` | written only by Trader, never read |
| `market_report`, `sentiment_report`, `news_report`, `fundamentals_report` | analyst outputs |
| `investment_debate_state` | see below |
| `investment_plan` | Research Manager's rendered markdown |
| `trader_investment_plan` | Trader's rendered proposal |
| `risk_debate_state` | see below |
| `final_trade_decision` | Portfolio Manager markdown containing `**Rating**: X` |
| `past_context` | injected lessons; empty when none resolved |

**`InvestDebateState`** (`agent_states.py:8-18`): `bull_history`, `bear_history`, `history`,
`current_response` (prefixed `Bull Analyst:` or `Bear Analyst:`), `judge_decision`, `count`.

**`RiskDebateState`** (`agent_states.py:22-44`): three per-side histories, combined `history`,
`latest_speaker`, three `current_*_response` fields, `judge_decision`, `count`.

---

## 4. Model tiering

Two chat models are built in the constructor (`trading_graph.py:115-129`): `deep_thinking_llm`
and `quick_thinking_llm`. `GraphSetup` assigns the deep model to only two roles, Research Manager
and Portfolio Manager, and the quick model to everything else (`setup.py:75-92`).

This is the whole cost lever. Analysts, debaters and the trader run cheap; only the two judging
roles run expensive.

Provider kwargs are translated in one place with loud coercion (`trading_graph.py:48-76,168-208`):
Google gets `thinking_level`, OpenAI `reasoning_effort`, Anthropic `effort`, plus cross-provider
temperature, retries and max tokens.

---

## 5. Structured output with graceful degradation

`bind_structured` and `invoke_structured_or_freetext`
(`tradingagents/agents/utils/structured.py:42-89`) bind a Pydantic schema once at node creation,
returning `None` if the provider cannot do it, then per call try structured, treat `None` as
failure, and fall back to a plain invoke with the identical prompt. A paired `render_*` function
means both paths emit the same markdown contract (`schemas.py:236-255,333-346`).

Ratings are enum-constrained (`schemas.py:44-65`): a five-tier `PortfolioRating` for analysis, a
three-tier `TraderAction` for execution.

### The REVIEW sentinel

`extract_rating` (`rating.py:45-66`) does NFKC normalisation, a label-first regex, then a
whole-word fallback. When it cannot parse, `process_signal`
(`graph/signal_processing.py:29-38`, verified) returns **`REVIEW`**, not `Hold`.

> An unrecognizable decision yields `REVIEW` rather than a fabricated `Hold`, so a parsing failure
> is visible instead of masquerading as a tradeable neutral signal.

For a bot that places orders, this distinction is the difference between a skipped trade and a
trade on a parser bug. We adopt it end to end.

---

## 6. Memory and deferred reflection

`TradingMemoryLog` (`tradingagents/agents/utils/memory.py`) is an append-only markdown file, not a
vector store. Entries carry a pipe-delimited tag line and are separated by an HTML comment so
model prose containing `---` cannot corrupt the file (`memory.py:13,46,243-246`).

The loop has three phases:

1. **Store pending.** At the end of a run the decision is appended with a `pending` tag and no
   model call (`trading_graph.py:565-569`).
2. **Resolve on outcome.** On the next run for the same ticker, `_resolve_pending_entries`
   (`trading_graph.py:326-365`) fetches a five-day return and an alpha figure against a
   region-appropriate benchmark (`_resolve_benchmark`, `trading_graph.py:252-271`), then makes
   **one** reflection call per settled entry producing two to four sentences
   (`graph/reflection.py:20-57`). Entries are never settled on a partial window
   (`trading_graph.py:300-304`).
3. **Inject.** `get_past_context` returns same-ticker entries with full decision and reflection,
   capped at five, plus cross-ticker reflections only, capped at three (`memory.py:88-107`).
   Memory is injected only into the Portfolio Manager (`portfolio_manager.py:36-41`), so
   intermediate agents cannot invent past lessons.

**Point-in-time gating.** Lessons carry a `resolved:` date and are filtered by an `as_of` argument
(`memory.py:70-84`, `trading_graph.py:379-388`). Undated legacy entries are excluded
conservatively. This is what stops memory leaking future knowledge into a backtest, and it is
non-negotiable for us.

Writes are atomic through a temp file and `Path.replace` (`memory.py:171-175`).

---

## 7. The data layer

`tradingagents/dataflows/interface.py` is a vendor router, and its policies are the most directly
reusable part of the repository.

- **Explicit ordered vendor chains** from config, for example `yfinance,alpha_vantage`, with **no
  implicit fallback** to vendors you did not list (`interface.py:168-193`). A `default` sentinel
  means all registered.
- **Two-tier overrides**: `data_vendors` by category, `tool_vendors` by tool, tool-level wins
  (`interface.py:153-166`, `default_config.py:139-150`).
- **A behaviour-typed error taxonomy** (`dataflows/errors.py:21-55`): `VendorError` splits into
  `NoMarketDataError`, `VendorRateLimitError`, `VendorNotConfiguredError`. The router reacts by
  error class, never by vendor name, so a new source plugs in with no router change.
- **No data is distinguished from a broken vendor** (`interface.py:195-262`). Optional categories
  such as macro and prediction markets degrade to a sentinel; core categories raise.
- **A `NO_DATA_AVAILABLE` sentinel** carrying "Do not estimate" is handed to the model
  (`interface.py:242-247`), so a missing number cannot become an invented one.
- **One look-ahead primitive**, `date_window.in_window` (`dataflows/date_window.py:17-30`):
  UTC-normalised, half-open `[start, end+1d)`, undated items kept only in live windows. Every
  dated feed uses it. Centralising this avoids per-source timezone bugs.
- **Vintage pinning for revised series**: FRED requests pin `realtime_start` and `realtime_end` to
  the as-of date (`dataflows/fred.py:186-190`), so a backtest sees as-published macro values.
- **Cache hygiene** (`stockstats_utils.py:167-268`): never persist an empty frame, validate cached
  files before serving, a 900-second same-day time-to-live so intraday partial candles refresh
  while historical requests always reuse, refuse a latest bar with a NaN close, and a staleness
  guard with an explicit day threshold.

### The anti-confabulation tool

`market_data_validator.py:62-123` computes a deterministic snapshot outside the model: the latest
bar, a fixed indicator set, recent closes, future rows excluded, capped at 30 rows. The Market
Analyst prompt declares it the source of truth and instructs the model to **flag a discrepancy
rather than reconcile it** (`market_analyst.py:51`). Any model that reports prices needs this.

---

## 8. Providers, configuration and the CLI

A declarative `ProviderSpec` registry with lazy imports (`openai_client.py:183-233`,
`llm_clients/factory.py:5-54`) makes adding an OpenAI-compatible vendor a one-line change. A frozen
capability table resolved exact-id, then regex, then default (`capabilities.py:94-135`) encodes
per-model quirks such as `tool_choice` support. Per-provider passthrough allowlists drop parameters
a model would reject (`openai_client.py:166-180`).

Configuration is a plain dict with an environment overlay driven by a single `_ENV_OVERRIDES`
table and coercion by the type of the existing default (`default_config.py:10-69`, verified).
Invalid values raise rather than silently defaulting. Precedence is environment, then explicit
flag, then interactive default (`cli/main.py:974-1001`).

The CLI streams `graph.stream()` into a Rich live layout at 4 frames per second and derives node
status from state chunks without instrumenting the nodes (`cli/main.py:265-492,852-897`).

**Checkpointing.** Per-ticker SQLite savers, with a thread id hashing ticker, date and a
graph-shape signature (`graph/checkpointer.py:28-38`) so a resume under different analysts or
round counts cannot silently continue the wrong graph. Resume feeds `None` as input to avoid
duplicating the seed message (`trading_graph.py:460-468`), and the thread clears on success.

---

## 9. Tests as a specification

The 64-file test suite is the best documentation of intended behaviour. Notable guarantees:

| Test | Pins down |
|---|---|
| `test_social_lookahead.py:38-54` | The shared look-ahead window applies to news, StockTwits, Reddit |
| `test_fred.py:139-192` | Macro vintage pinning to the as-of date |
| `test_vendor_routing.py:58-119` | Exact configured chain, no silent fallback |
| `test_no_data_handling.py:34-65` | Never cache an empty download; explicit no-data sentinel |
| `test_ohlcv_cache_freshness.py` | Same-day refresh, historical immutability |
| `test_yfinance_stale_ohlcv_guard.py` | Reject frames older than the threshold |
| `test_memory_pointintime.py` | Lessons filtered by resolution date |
| `test_checkpoint_lifecycle.py:88-155` | Resume cannot continue a different graph shape |
| `test_signal_processing.py:93-106` | REVIEW instead of a silent Hold |
| `test_debate_opening.py` | An opener must not rebut an absent opponent |
| `test_risk_router_path_map.py:25-81` | Every router output exists in the path map |

---

## 10. Honest limitations for our purposes

1. **No execution layer.** It emits a rating. Orders, fills, fees, positions and profit and loss
   do not exist. This is most of Trading-Bot.
2. **No options.** Everything is equity-shaped. No greeks, no expiries, no multi-leg structures,
   no assignment.
3. **Daily granularity.** The state carries a `trade_date`, not a timestamp. Nothing in the design
   contemplates a decision every few minutes.
4. **Reflection uses a fixed five-day window** benchmarked against an index. An options trade that
   closes in 40 minutes needs a different outcome definition.
5. **One decision per invocation.** There is no scheduler, no session concept, no market calendar.
6. **Memory is a flat file** with hard caps of five and three entries. It works, but it does not
   support learning across thousands of trades.
7. **Debate depth is fixed by config**, not by disagreement. Two rounds cost the same whether the
   agents agree or not.

---

## 11. What Trading-Bot takes, and where from

| Pattern | Source | Why |
|---|---|---|
| Registry-driven node specs | `analyst_execution.py:20-53`, `setup.py:98-135` | Adding a signal source becomes a table row, not wiring |
| Complete router path maps | `setup.py:28-42` | A label typo cannot crash a live session |
| Counter-based loop termination | `conditional_logic.py:52-73` | Deterministic cost; no model decides when to stop |
| Tool loop plus context reset | `conditional_logic.py:14-50`, `agent_utils.py:204-228` | Bounds context growth over a full trading day |
| Two-tier model assignment | `setup.py:75-92` | The main lever against a 50-call daily quota |
| Structured output with free-text fallback | `structured.py:42-89` | Weak free models degrade instead of failing |
| The REVIEW sentinel | `rating.py:45-66`, `signal_processing.py:29-38` | A parse failure must never become a trade |
| Deferred outcome-grounded reflection | `reflection.py:20-57`, `trading_graph.py:326-365` | Learn from realised results, not from intentions |
| Point-in-time memory gating | `memory.py:70-84`, `trading_graph.py:379-388` | The only thing stopping memory leaking into backtests |
| Explicit vendor chains, no silent fallback | `interface.py:168-193` | Cross-vendor inconsistency is worse than a missing value |
| Behaviour-typed vendor errors | `errors.py:21-55` | Rate-limited, misconfigured and absent need different responses |
| The `NO_DATA_AVAILABLE` sentinel | `interface.py:242-247` | Missing data must not become invented data |
| One look-ahead primitive | `date_window.py:17-30` | Centralised, so it can be tested once |
| Vintage pinning | `fred.py:186-190` | As-published values, not revisions |
| Cache hygiene rules | `stockstats_utils.py:167-268` | Never cache empty; refuse stale and NaN bars |
| The verified-snapshot tool | `market_data_validator.py:62-123` | Deterministic ground truth the model must consult |
| Environment overlay with loud coercion | `default_config.py:10-69` | Headless runs fail fast on a typo |
| Provider registry and capability table | `openai_client.py:183-233`, `capabilities.py:94-135` | Exactly the shape our free-model router needs |
| Checkpoint thread keyed by graph shape | `checkpointer.py:28-38` | Resume cannot continue the wrong graph |
| Path-component sanitising for tickers | `dataflows/utils.py:17-42` | Model-influenced strings reach the filesystem |

## 12. What we deliberately do not take

- **The flat-file memory.** Replaced by Postgres tables with versioned history, because we need
  thousands of trades and dashboard queries.
- **The five-day reflection window.** Replaced by an outcome definition matched to the holding
  period of each trade.
- **Free-text debate transcripts as the carrier.** Kept for auditability, but every decision that
  reaches the risk manager is a typed object, never prose.
- **`stockstats` for indicators.** We compute our own with unit-tested parity, because the
  indicator values feed a conditional hit-rate study where a silent convention difference would
  corrupt five years of labels.
