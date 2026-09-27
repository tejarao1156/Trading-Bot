# UI Inspector 2 — Staleness, Errors & Safety

Read-only audit of the live dashboard at `http://127.0.0.1:8787/`, run 2026-09-24
~23:30–23:35 UTC (market closed; session `2026-09-24T09:30`–`16:00 ET` already
ended; Cboe/nasdaq option chain old; Webull wired for order execution but not
for chain/quote data). GET requests only — no POST/PUT/DELETE were sent, no
repo files or bot state were touched. Method used: downloaded the served HTML,
statically traced every `fetch()`/DOM-mutating construct in the inline script,
then loaded the live page in headless Chromium (Playwright, via the project's
own `.venv`) to capture the actual rendered DOM, console, page errors and the
full network log, cross-checked against direct `curl` reads of every `/api/*`
endpoint the page calls.

## Scope covered

- 36 `<section>` panels on the page, checked by heading.
- 33 distinct `/api/*` requests the page's own script issues on every refresh
  (verified against a static grep of every `/api/...` string in the HTML —
  counts match exactly; nothing served is left unread and nothing read is
  undeclared).
- The read-only guarantee, both client-side (rendered DOM + intercepted
  network log) and server-side (`curl -I` method probe).
- The refresh/watchdog loop (`tick`/`watchRefresh`) that is supposed to make a
  stalled page visibly stale rather than silently frozen.

## Headline result

This dashboard is unusually well hardened for exactly the failure class this
lens is checking. Every stale/degraded live condition present right now is
shown, in red or amber, with a plain-language reason, and I could not get any
panel to look healthy while its underlying data was absent, old, or wrong.
Below are the checks performed and the one real (low-severity) finding and one
observation worth a second look.

## Read-only enforcement (PASS)

- Rendered DOM has **0** `<form>`, **0** `<button>`, **0** `<input>`/`<select>`/
  `<textarea>` elements anywhere on the page (Playwright `querySelectorAll`
  count). The one `<button>`/`<form>`/`onclick` string on the page is inside an
  HTML comment above the Standing-sell section, documenting the very test
  (`tests/test_protection_panel.py::test_the_dashboard_cannot_touch_a_protective_order`)
  that guards this.
- The page's only network primitive is a single `get(p)` helper
  (`index.html:2382`) that calls `fetch(p, {signal})` with no `method`, `body`
  or `headers` override — i.e. GET by default — and there is exactly one call
  site pattern (`get("/api/...")`) reused 33 times. No other `fetch(`,
  `XMLHttpRequest`, `WebSocket`, or `EventSource` construct exists anywhere in
  the script.
- Captured the full network log of a real page load: 34 requests (1 document +
  33 API calls), **all GET**, zero non-GET requests observed.
- Server-side confirmation: `curl -I http://127.0.0.1:8787/` and `curl -I
  http://127.0.0.1:8787/api/status` (HEAD, sent only as a header probe, no
  state-changing verb) both returned `405 Method Not Allowed` with
  `allow: GET` — the server itself rejects non-GET on these routes, so the
  read-only property does not depend on client-side discipline alone.
- The "Standing sell" panel's own copy states this explicitly and correctly:
  *"This page never calls the venue and has no route that can place, reprice
  or cancel a protective order."*

## Endpoint health (PASS, with one live-state note)

Hit all 29 unique paths the page calls directly with `curl` and separately
watched all 33 requests (some paths are called with query params) during a
real page load:

- **0 non-2xx responses.** Every `/api/*` endpoint returned `HTTP 200` with a
  parseable JSON body, both via direct `curl` and via the browser's own
  fetches.
- Zero browser console errors, zero uncaught page errors (`pageerror`) during
  load and a 3s settle window.
- `node --check` on the extracted inline `<script>` (162,567 chars) parses
  clean — confirms the page cannot silently fail to render from a JS syntax
  error (the exact class of bug the code's own comments say bit it once:
  `renderResilience`'s `const rs` collision, guarded now by
  `tests/test_dashboard_render.py`).
- `/api/positions` and `/api/rejections` currently return empty JSON (`[]`,
  `{}`) — correctly reflects live state (no open positions, nothing proposed
  to reject), not an error; the page renders these as explicit empty-state
  copy ("no open positions", "nothing was proposed, so nothing was rejected"),
  never as a blank table.

## Staleness visibility (PASS against the stated live condition)

The task's stated live condition — Cboe book old, Webull not wired for chain
data, market closed — is exactly what's live now, and the page surfaces all
three correctly:

- **Chain age**: `/api/market` reports `stale: true`, `data_age_s: 922.7`,
  `age_at_least_s: 12669` (~3.5h), `age_is_measured: false`,
  `source: "cboe_delayed"`. The header chip `#c-chain` renders this as
  **`CHAIN ≥4H (ASSUMED) STALE`** in the red/"dead" style, with a tooltip
  spelling out that the age is an exchange-calendar floor, not a measurement,
  because the vendor publishes no timestamp. This is the single most
  load-bearing staleness indicator on the page and it is correct and loud.
- **Data Accuracy panel**: separately shows `Chain age: at least 4h — the
  market has been shut; the feed claims 15m assumed`, `Tradeable: no`,
  `Score: 69% (usable)` — consistent with the header chip, no contradiction
  between panels.
- **Webull not wired for chain data**: the source-health registry
  (`/api/health`) lists `cboe_delayed`, `nasdaq_chain`, `yahoo_chain` as chain
  sources; there is no `webull_chain`/`webull` entry anywhere in that list or
  in the page's health-source rendering, and a grep of the page script for any
  `webull_chain`/`chain_source` reference is empty. Webull *is* wired and
  populated for order execution and the account mandate (its own panel is
  fully populated: connected, 53 recorded fills, account balance, etc.), and
  the page correctly separates the two: the Webull panel never claims to be a
  chain source, and the chain panels never claim Webull as a source. No panel
  papers over the gap.
- **Market closed**: `/api/status.market_open == false`, and the header
  session chip correctly reads `MARKET CLOSED · CLOSES 16:00` (not "OPEN").
  `#c-level` chip reads `L0` in the dead/red style (this is the 5-level
  capability ladder from CLAUDE.md §6, `L0` = lowest), consistent with the
  degraded/closed state.
- **Refresh-loop staleness**: the page has a dedicated watchdog
  (`tick()`/`watchRefresh()`, `index.html:3487-3513`) that distinguishes "API
  slow" (amber, still inside its own timeout budget) from "last refresh
  failed" from "page not refreshing" (red, computed from wall-clock time since
  the last **good** header read, not from a value the frozen page itself last
  painted) — the code comments document this was fixed after a prior bug where
  a frozen page kept the "live" chip lit. `lastOk` is only set at the end of a
  render that actually received a non-null `/api/status` body
  (`index.html:2782`), so a hung fetch cannot fake "current."
- **Timeouts**: every read goes through `get()` with a 120s `AbortSignal`, and
  a timeout or HTTP error is recorded per-path in `readFail` and rendered as
  "did not answer" / "gave no answer in Ns" rather than silently treated as
  empty. I could not force a live timeout without violating the read-only
  constraint (would require killing/degrading the bot), so this is a static
  read of the mechanism, not a live-triggered observation — flagged as
  unverified-live, not as a defect.
- **GEX/gamma provenance** (a data-honesty item CLAUDE.md calls out by name as
  a past defect — "computed and read by nobody") is now rendered: the Gamma
  panel shows `struck at $377.93 (recomputed)`, `80.6% of the book`,
  `3646 on vendor IV, 115 fitted`, `open interest as of 2026-09-23`, plus every
  string in `gex.assumptions[]`. Confirmed present in the current DOM.
- **Source health table**: `pr_newswire` is `status: "dead"`,
  `consecutive_failures: 3`, `detail: "circuit open for www.prnewswire.com;
  last error: HTTP 404"`. The rendered health row shows this via
  `.dot.dead` plus a `3x failed` amber label next to the status text — a dead
  source is visually distinct from the many `healthy` rows around it, not
  buried in a tooltip only.
- **"Two cycles on one page" guard**: `/api/status.view.parts_agree == true`
  and `snapshot_is_current == true` right now, so `#c-view` is correctly
  hidden (this chip exists specifically to catch a page showing panels from
  two different cycles at once — confirmed present and correctly silent when
  there's nothing to report, per its own code comment).

## Findings

### 1. (Low / Cosmetic) Negative-P&L styling reuses the "dead/error" red

`file_line: index.html:1285` (`renderPnl`'s `set()` helper)

The day/week/all-time P&L header chips (`#c-pnl-day/week/all`) are given
`className = "chip " + (net>0 ? "live" : net<0 ? "dead" : "")`. Right now all
three read negative (`-$23.24`, `-$169.44`, `-$0.41`) and so all three render
in the exact same red/`chip.dead` styling used everywhere else on this page to
mean "unreachable / stale / broken" (the live chip, the chain-staleness chip,
the capability-level chip, and every dead row in the source-health table all
use this class for that meaning). A quick left-to-right scan for "what's red
= what's broken right now" will also catch three P&L chips that are not a
system-health signal at all, just an ordinary trading loss. This dilutes the
one channel the rest of the page uses consistently for "something here is not
working," rather than being a defect in the P&L numbers themselves (those are
correct and match `/api/pnl`). Suggest a distinct class (e.g. reuse `.neg`,
which is already used for red P&L figures inside tables elsewhere on this same
page) so "dead" stays reserved for actual health/staleness state.

### 2. (Info, not a defect) Session chip prints today's close time with no "already passed" marker

`file_line: index.html:949-960` (`sessionChip`)

With the market closed, `#c-session` reads `MARKET CLOSED · CLOSES 16:00`.
The `16:00` is `session.close` from `/api/status`, which for the already-ended
session is a time in the past, not a future close. The base state
("closed") is correct and not misleading about current tradability, but the
trailing `· closes 16:00` momentarily reads as if the market will close later
today rather than "closed; today's session ran until 16:00." Low severity —
nothing here is stale or wrong, and no operator would act on it — noting it
only because the brief asked for a field-by-field pass.

## What I did not find

- No panel that renders a healthy/green/live state while its backing endpoint
  is null, errored, or timed out — every renderer I traced (`market`,
  `webull`, `protection`, `drawdown`, `freshness`, `quote`, `health`,
  `positions`, `pnl`, `closed`, `trades`, `cycles`, `learning`, `rejections`,
  `lab`) has an explicit `if (!x)`/`x==null` branch that prints a named
  "`/api/... did not answer`" or "nothing here is current" message rather than
  falling through to an empty-but-silent render.
- No control, of any kind, anywhere in the rendered page that could act on the
  bot.
- No endpoint returning a 4xx/5xx during this session.
- No orphaned endpoint (served but never fetched by the page) or phantom fetch
  (page requests a path the server 404s on) among the 33 requests observed.

## Endpoints checked (29 unique paths, 33 requests incl. query variants)

`status, account, positions, health, market, cycles?limit=30, rejections,
news, contracts, confidence, learning, closed?limit=200, regime, blockers,
resilience, watchlist, features, lab, pnl, trades, potential, quote, webull,
signals, precedent, refusals, router, opening_drive, freshness, drawdown,
protection, forecast, news_to_trade`
