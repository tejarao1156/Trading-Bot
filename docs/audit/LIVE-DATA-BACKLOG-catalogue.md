# Feature catalogue A–J — verified against the code (2026-09-24 night)

Source: the product plan's A–J catalogue (~/.claude/plans/https-github-com-tauricresearch-tradinga-stateful-zephyr.md),
every item checked against base_tsla HEAD 20b69fe by read-only code verification. Companion to LIVE-DATA-BACKLOG.md.

**Cross-cutting:** real-time Webull data is not yet the chain source. `WebullQuotes` (overlay: sizes, greeks, quote_time)
is built and armed but only enriches contracts the delayed Cboe book already chose, and is currently dark because of the
`.env` line-43 `#`. `webull_chain.py` is never instantiated by app.py's router (app.py:4905-4910 = cboe_delayed,
nasdaq_chain, yahoo_chain) until WB-4 merges. Several "unblocked" items below depend on WB-4.

## Blocked on live data — now unblocked (fully or partly)

| ID | Item | Code state (verified) | What real-time Webull changes / still needs |
|---|---|---|---|
| A1 | Measure Webull premium data | exists (overlay app.py:4913-4918; webull_chain.py:958-999 measures book age) | Measured today: delay 0. Needs WB-4 to be primary |
| A2 | Second real-time spot source | not built (RotatingSpot = Pyth only, app.py:4344-4351) | Append Webull stock ticks to RotatingSpot.sources (corroboration, gap_against) |
| A7 | freshmark delayed-quote correction | exists-but-off (marketview.py:816-894; chain.py:1258 underlying_realtime=False) | With real-time option quotes the correction becomes unnecessary → REMOVE after 2 clean sessions |
| A9 | Per-contract quote stamps → R9 | mechanism exists (rules.py:575-579; app.py:3065, 4094), starved | Overlay/WB chain supply quote_time → R9 finally bites on real ages |
| A10 | sources_agreeing / data_factor | computed (chain_router.py:314-320), stuck at 1 | Webull in the router comparison set (WB-4) |
| B5 | Ratcheting take-profit target | not built (only the stop ratchets, engine.py:3007-3069) | Build as part of Exits v2 |
| B6 | Trailing stop | **exists-but-off** — built and wired (engine.py:3007-3069, 3399-3427; webull.py:2120-2135), gated by protective_orders_enabled=False, NOT by data | Arm via Exits v2 after the read-back test |
| I7 | Flow side-classification | partly (free proxy compute/flow.py:23-25 live via decision.py:247,639) | Real-time bid/ask lets it classify buyer/seller side |
| J6 | VWAP reversion | not built | Webull 1-min bars carry volume → VWAP computable |
| J6 | Gamma scalping / delta-neutral / dispersion | not built | Data gate lifted; needs multi-leg + strategy build (LATER) |
| OLD-F7 | Age the mark, don't slide it | fixed (marketview.py:29-73, 872-894; exits.py:970-990) | — |
| A4/A5/A6 | Tradier / IBKR / Databento live | not built | Superseded by Webull (Databento stays research-only) |
| — | Dark-pool / block prints | not built | Not in Webull data — separate product (LATER/never) |

## Discrepancies (plan's reason ≠ code's reason)
- **B6 trailing stop** is already built and wired; gated by the protective-orders switch, not by data.
- **B5** is genuinely unbuilt; code says a late take-profit is "self-correcting" (next cycle sells) — not a data gate.
- **I3 0DTE** stays refused for a measured −4.71%/trade expectancy (t=−10.09) and assignment risk (R18/R11,
  MIN_DTE=1) — real-time data does not change it.
- **OI change** is T-1 by OCC design; no feed fixes it (db.py:724, history.py:185, confidence.py:345, gex.py:49,119, engine.py:512).

## Still open, NOT data-blocked (verified)
| ID | Item | State |
|---|---|---|
| J5.1 | PROMOTED_PATHS promotion gate (needed before real money) | not built (one docstring mention, conviction.py:57) |
| J5.4 | learned_rate gating | built, gates nothing (only importer web/api.py:3636) |
| J6 | GEX reaches only the non-trading proposer (app.py:3990) | wiring gap |
| B2 | Resting take-profit limit | not built |
| B4 | Cancel-on-fill (Webull rejects OCO) | not built → Exits v2 "one resting sell per lot" |
| B7/G1 | Exit-deadlock escalation | partly (alert after 3 cycles, engine.py:2593-2650; no notification) |
| B8 | Session-end flatten verification | partly |
| C1/C2/C4 | Sizing: quantity=1 by design; conviction sizing rejected; Kelly blocked on 30-obs floor | by design / not built |
| D1 | 30-observation learning floor | ~28/30 on the faster track |
| D3 | Option-book replay only offline | exists offline |
| E1 | Served-but-unread fields | 6 open (UI-LINE-BY-LINE.md) |
| E5 | Per-row friction/spread on the dashboard | not built |
| G2 | Placeholder-key loud boot error | partly (endpoint '#' caught; placeholder keys not) |
| G3 | Warnings severity ladder | not built |
| H2 | Corrections log | not built |
| I1/I2/I4/I6 | Multi-symbol; spreads; news-driven entries; sentiment | shelved/by design |
| J5.2/3/5/7/8 | inversion switch, lab→live promotion, limit-vs-fill residual column, friction re-derivation, capability_event persistence | NOT code-verified in this pass — follow-up check |
| F2-F4 | Flatten/arm/approve from the page | not built by design (dashboard read-only, enforced by test) |
| — | Webull production TRADING keys | withheld by policy until a protective order is placed and read back live |
