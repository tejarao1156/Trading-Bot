# What the dashboard cut removed (6 Nov 2026)

Tonight's dashboard change (commit `a604f499`, "web: cut the dashboard to two
tabs") replaced the old multi-tab page with two tabs: **Paper Trading** and
**Shadow / Learning**. This file is the full accounting of what that commit
touched, verified directly against the diff, not from the commit message's
own (shorter) summary of itself.

**The important fact first: only `src/tbot/web/static/index.html` (plus
`scripts/verify_ui.py` and a 4-line tab-label change in
`strategy_space/catalog.py`) was touched. No backend file was touched.**
Every number below is still being computed and served by its API right now
— GEX, the strategy space, the options chain detail, all of it. Nothing was
deleted from the bot. What's missing is only the HTML/JS that displayed it.
Restoring any of this is a front-end-only job; it does not touch the trading
logic, the risk gates, or CLAUDE.md section 7's dashboard-is-read-only rule.

## Fully removed (not folded in anywhere)

| What | Old location | Backend status |
|---|---|---|
| **Net GEX / gamma-by-strike bar chart** | Market tab, "Gamma by strike" | Still computed (`GexResult`), still served at `/api/market` (`api.py:9423`, the `"gex": {...}` block) |
| **Options chain detail**: "Put / call balance", "How far it is expected to move", "Busiest contracts, next 7 days", "By expiry date, next 65 days", "Every traded contract, next 65 days" | Market tab | Backend untouched; these read the same chain snapshot the bot trades off |
| **Strategy space page** — "Now: what it holds and what it could buy", "Ranking, in rank order", "Every strategy, one box each", **"Potential buys"**, "What happened last time", "What confidence means" | Strategies tab | Still fully live at `GET /api/strategies` — I just confirmed it returns real data (gate status, evidence, per-side eligibility) with `curl` just now |
| **SPY MACD/RSI, QQQ MACD/RSI** (own tabs) | SPY/QQQ MACD/RSI tabs | `macd_rsi_watch.py` and `watch_bars.py` untouched per the commit message — only unlinked |
| **News tab**: "News feed", "Breaking news", "Will this news make it buy?", scheduled/unscheduled event lists | News tab | Backend (news clustering, the news-to-trade panel's data) untouched |
| **Features tab** (the separate `/features` tab — distinct from "Feature status", which survived, see below) | Features tab | — |

## Removed from their old tab, but folded into the new **Shadow / Learning** tab (collapsed `<details>`)

These are **not gone** — they're in Shadow / Learning under the collapsed
"Full detail" section:

- Standing sell, book freshness, data accuracy, staying online, source
  health, model layer, **Switches**, **Feature status**, refusals by
  reason, cycle log (the old System tab's content)
- Cost alternatives on paper, historical event study, daily research run
  after the close, chart read, bars (old Learning-tab sub-panels)

## What this means for your actual question

What you're describing — "if a shadow trade is potential to buy... if it's
potential for paper trade" — is **exactly** what the old **Strategies**
tab did (built 3 Nov 2026, per your own request then: "I want to have a
strategy space... it has to show what are the possible buys"). That page
is the one thing in this list that got removed outright rather than folded
in, and it's still fully live on the backend (`/api/strategies`) — tonight's
cut just dropped its link and its rendering code from the HTML.

GEX is the same situation: still computed, still served, just not drawn
anywhere right now.

## Next step

Tell me which of these you want back, and where:
- Strategy space / "Potential buys" as its own tab again, or folded as a
  panel inside Shadow / Learning?
- GEX as its own panel, or folded into an existing one?
- Anything else from the fully-removed list above?

Since the backend for all of it is intact, adding any of these back is a
contained, low-risk front-end change — no engine, risk-gate, or data-path
changes required.
