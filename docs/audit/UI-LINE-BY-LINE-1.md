# UI Inspector 1 — Data Truth audit

Scope: `src/tbot/web/static/index.html` vs `src/tbot/web/api.py` vs the live
bot at `http://127.0.0.1:8787/` vs `~/.trading-bot/tbot.sqlite3` (opened
read-only). Read-only GETs only; no writes made anywhere. Live snapshot taken
2026-09-24 ~23:30 UTC (19:30 ET), market closed (`market_open:false`),
`run_state:live`, `cycles:200`, 0 open positions.

Method: enumerated every `get("/api/...")` call the page makes (3 batched
`Promise.all` groups, lines ~2701-2722) against every `@app.get("/api/...")`
handler in `api.py` — all 33 JSON endpoints the API serves are fetched by the
page; none is orphaned. Then, for each endpoint, diffed the live JSON's
top-level (and, for list endpoints, per-row) keys against every render
function that consumes it, and cross-checked rendered numbers against the
served JSON and, where the served value is a ledger rollup, against
`account_snapshot`, `fill`, and `position` in the sqlite3 ledger directly.

## Verified correct (no finding)

- **Account / Closed / Every trade / header PnL chips.** `account.realised_pnl`
  (-63.00, gross) + `account.fees_paid` (2.49) reconcile exactly to
  `account_snapshot.realized_pnl` (-65.48994480000003, net) in the ledger, and
  to the per-venue split served in `account.realised_by_venue` (webull net
  -0.41 over 24 trips, simulator net -65.08 over 1 trip; -0.41 + -65.08 =
  -65.49). `/api/closed?limit=200` (25 rows, matching `fill` table's 53 raw
  fills / 2 legs per round trip minus unmatched sells) sums to the same
  gross/fee/net triple. The Account panel deliberately renders the **per-venue**
  split, never a blended sum (comment at index.html:1701 cites this exact
  class of bug), and the Webull mandate table's "Realised — whole book" row is
  explicitly labelled as gross-plus-fees-separately, not net — so what looked
  like a -63 vs -65.49 discrepancy on first read is intentional, documented,
  and consistent with the ledger.
- **Drawdown / float** (`/api/drawdown`): `float 1000`, `equity 934.51`,
  `reserve 110.03`, `float_equity 824.48`, `drawdown_fraction 0.1755`,
  `breached:false` all consistent with `account_snapshot` and with each other
  (`equity - reserve == float_equity`; `(float-float_equity)/float == 0.1755`).
- **Positions** (`/api/positions` → `[]`) matches `select * from position
  where qty!=0` → 0 rows.
- **Protection panel**: `armed:false` (protective orders switched off),
  `rows:[]`, `unheld:[]`, `alarms:0` with 0 open positions — chip correctly
  renders "standing sell OFF" (warn) rather than an alarm, and the halt banner
  correctly stays off since nothing is exposed. Read-only enforcement intact
  (no `<button>/<form>/<input>/<select>/onclick` in the section, per the test
  named in the panel's own comment).
- **PnL tiering** (`/api/pnl`): day/week/all chips use the recorded-tier `net`
  with the tier named on the chip and the full cross-tier `book_total` in the
  tooltip only — never silently summed (the code comment at index.html:1268
  describes exactly this historical bug and the fix holds on live data).
- **Webull connection staleness**: uses `checked_age_s` (relative), not the
  absolute `checked_at`, consistent with the "stale is always visibly stale,
  never an absolute timestamp nobody ages" rule.

## Findings

### 1. `learning.{observations,is_learning,updated_at,source_weights,class_direction,model_error_abs}` served, never drawn
- Panel: **What it has learned** (`#learning`)
- Field: `/api/learning` → `observations`, `is_learning`, `updated_at`,
  `source_weights`, `class_direction`, `model_error_abs`
- Severity: MISSING
- File/line: `src/tbot/web/api.py:5888-5917` (writer); render at
  `src/tbot/web/static/index.html:3175-3181` (reader)
- Evidence: live payload has `observations: 28`, `is_learning: false`,
  `source_weights` (26 per-source trust weights, e.g.
  `sec_edgar: 1.0, stocktwits: 0.2`), `model_error_abs: null`. The render
  function only consumes `lr.summary`, `lr.adjustments[].key/.describe`,
  `lr.readiness` (elsewhere), `lr.path_performance` (elsewhere), and
  `lr.restatement` (elsewhere) — `grep` for `observations|is_learning|
  source_weights|class_direction|model_error_abs` in `index.html` returns no
  hits outside the endpoint's own doc comments. `is_learning:false` in
  particular is a meaningful status (whether the calibrator is currently
  adapting at all) with no chip or row anywhere on the page.

### 2. `blockers.chain_attempts` (option-chain source-selection reasoning) served, never drawn
- Panel: **Why it is not trading** / **Book freshness** (no panel currently
  shows it)
- Field: `/api/blockers` → `chain_attempts`
- Severity: MISSING
- File/line: `src/tbot/web/api.py:5679-5685` (writer, built from
  `state.chain_router.last.attempts`); no reader anywhere in `index.html`
- Evidence: live payload's `chain_attempts` (3 entries) reads: `cboe_delayed:
  4668 contracts, 96% two-sided, 65 tradeable, quality 69%, age assumed, 3.4h
  old -- past the freshness ceiling, not priced from`; `nasdaq_chain: not
  asked (switched off: api.nasdaq.com/robots.txt is User-agent: * /
  Disallow: / ...)`; `yahoo_chain: not asked (switched off: Yahoo's
  robots.txt is a blanket disallow...)`. This is the live explanation for why
  the chain is currently stale (`market.stale:true`, `market.source:
  cboe_delayed`, `age_at_least_s: 12640` ≈ 3.5h) — the *why*, including that
  two of three fallback providers are permanently disabled by
  `robots.txt`, is computed every cycle and shown nowhere. `bl.factors` has
  only `news/flow/chart/data`; there is no `chain` factor row through which
  this would surface incidentally either.

### 3. `watchlist.{hold_horizon_hours,probability_note,outcomes_note}` served, never drawn
- Panel: **Potential buys** (`#watchlist`)
- Field: `/api/watchlist` → `hold_horizon_hours`, `probability_note`,
  `outcomes_note`
- Severity: MISSING
- File/line: `src/tbot/web/api.py:5354-5361` (writer); render at
  `src/tbot/web/static/index.html:614-647` (`renderWatchlist`)
- Evidence: the "Odds" column shows a bare percentage with a static,
  hard-coded caption ("Odds are the option's own implied probability of
  touching the level, not a forecast" — index.html:644-646); the server
  separately computes `probability_note` and `outcomes_note` (presumably the
  precise caveats/horizon behind that number) and `hold_horizon_hours`, none
  of which the static caption reflects or the page reads.

### 4. Cycle log drops `elapsed_s`, `top_confidence`, `news_items` per row
- Panel: **Cycle log** (`#cycles`)
- Field: `/api/cycles` (list) → per-item `elapsed_s`, `top_confidence`,
  `news_items`
- Severity: MISSING
- File/line: `src/tbot/web/api.py` (cycle recorder writes these fields, see
  live sample below); render at `src/tbot/web/static/index.html:3454-3466`
- Evidence: one live row: `{"at":"2026-09-24T19:30:23...","level":"L0",
  "market_open":false,"news_items":516,"clusters":319,"top_confidence":0.0,
  "candidates":0,"orders":0,...,"elapsed_s":1.9043973330117296,...}`. The row
  renderer draws only `at`, `level`, `clusters`, `candidates`, `orders`, and
  `cycleDetail()` (errors/notes/rejections) — cycle duration (`elapsed_s`,
  useful for spotting a cycle budget overrun, which CLAUDE.md §6 treats as a
  first-class failure mode) and the best score seen that cycle
  (`top_confidence`) are computed and discarded.

### 5. Webull `slippage` structured breakdown only reaches the page as one prose sentence
- Panel: **Webull Trading** (`#webullnote`)
- Field: `/api/webull` → `slippage` (object: `favourable/at_limit/adverse`
  counts, `limit_residual_usd`, `touch_residual_usd`, `touch_sources` split by
  data provider, etc.)
- Severity: MISSING (lower confidence — some of this is summarized in prose)
- File/line: `src/tbot/web/api.py:3326-3406` / `:3549` (writer); page reads
  only `w.trades_note` into `#webullnote` verbatim
  (`src/tbot/web/static/index.html:1800-1804`)
- Evidence: live `slippage` has `fills:53, favourable:39, at_limit:14,
  adverse:0, limit_residual_usd:844.0, touch_residual_usd:-18.0,
  touch_sources:{"nasdaq_chain":19,"cboe_delayed":29}`. Only
  `_slippage_sentence()`'s narrative summary is rendered; the per-provider
  touch-price provenance split (`touch_sources`) — directly relevant to
  CLAUDE.md §2's "data provenance travels with every result, tiers never
  blended" — has no table or row anywhere.

### 6. `webull.halt_basis` (provenance for the halt determination) never drawn
- Panel: **Webull Trading** halt banner
- Field: `/api/webull` → `halt_basis`
- Severity: MISSING (dormant right now — `halted:false`, `halt_basis:null` in
  this snapshot, so not currently misleading anyone, but the wiring is
  missing for when it fires)
- File/line: writer in `api.py` alongside `halted`/`halt_reason`/`halt_note`;
  render at `src/tbot/web/static/index.html:1676-1677` uses only
  `w.halt_reason` and `w.halt_note`
- Evidence: `grep -n "halt_basis" index.html` → no hits. When the venue halts,
  the banner will show the reason and a note but not whether the halt
  determination itself was measured or assumed.

### 7. Empty rejections dict renders a silently blank table
- Panel: **Why not trading (this process, last 50 cycles)** (`#rejections`)
- Field: `/api/rejections` → `{}`
- Severity: COSMETIC
- File/line: `src/tbot/web/static/index.html:3288-3289`
- Evidence: live `/api/rejections` → `{}` (0 rejections in the last 50
  cycles, which is correct — the book is flat and quiet). The renderer
  (`Object.entries(rj||{})` with no fallback row) leaves the `<tbody>`
  completely empty in this state, unlike essentially every other panel on the
  page, which explicitly prints an "empty" placeholder (e.g. "nothing
  rejected", "nothing closed yet"). Not a wrong number, just an
  inconsistency with the page's own stated design principle that absence is
  a state that should read as one, not as a blank rectangle.

## Not checked / out of scope for this pass

Given the size of the page (3,515 lines / 33 endpoints), this pass verified
data-truth exhaustively for the money-and-ledger panels (Account, Drawdown,
Positions, Closed, Trades, PnL, Webull mandate, Protection) by reconciling to
`account_snapshot`/`fill`/`position` directly, and did a served-vs-drawn key
diff across all 33 endpoints to surface orphaned fields (findings 1-7 above).
It did **not** independently re-derive the options-pricing/greeks math in
`potential`/`contracts`/`signals`/`forecast`/`regime`, nor replay the
news-scoring formula (`news_to_trade`'s `R × C × D`) against `news_cluster` —
those would need a second inspector with the pricing/scoring lens. No writes,
restarts, or order actions were performed; no scratch files were left behind.
