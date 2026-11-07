# Tonight's requests — status (6-7 Nov 2026, last updated 13:40 ET 7 Nov)

🟢 Done and verified · 🟠 In progress right now · 🔴 Not started yet

This file is hand-maintained as a quick-scan view of everything requested
tonight (and the last few days), kept in sync with the fuller build plan.
It is a normal file in this repo — safe to open, read, and leave open in
VS Code; it updates whenever asked, and nothing else writes to it.

## Already merged and live (verified against `git log`, not memory)

- 🟢 Strategy Space — 18 textbook trading signals adapted onto TSLA options, backtested, gated by evidence, shadow-tracked live, its own "Strategies" page (2-3 Nov, a multi-day build across groups G1-G5, fully merged and closed out)
- 🟢 `learning_act_threshold` revised 0.40 → 0.30 → 0.33, and a `news_cluster_enabled` switch added, pinned True on prod (2 Nov, SENSITIVITY-1102)
- 🟢 `long_term`: its own R2 position cap; cleared a stale `max_cost_per_contract` row (4 Nov, `b040ba46`)
- 🟢 `long_term`: stop its own held lot from starving its next candidate (4 Nov, `91a2d6c4`)
- 🟢 Narrow the live hot-band to 21 DTE, paper only (4 Nov, `4d65628e`)
- 🟢 `opening_drive`: record-only ADX trend-strength logging (5 Nov, `ef13c316`)
- 🟢 Dashboard cut to two tabs — Paper Trading / Shadow-Learning (`a604f499`)
- 🟢 Strategy tier-promotion gate — only `long_term` places real orders, the rest shadow-only (`7b6c197f`/`adfac41f`)
- 🟢 `long_term_max_fires_per_day` widened 2 → 10, deployed and confirmed live (`aafa0edd`)
- 🟢 Disk cleanup — ~11 GB freed (merged worktrees, scratch, 5 stale research-lens directories)
- 🟢 Research-brief triage — 19 stale briefs deleted, cross-checked against citations
- 🟢 Shadow P&L & activity panel — open/closed, win/loss, net $, today/week/all-time, per strategy (`2dad6284`)
- 🟢 LLM given real decision-making authority, shadow only, in Strategy Lab (`ee7227d7`)
- 🟢 CLAUDE.md section 3 override documented with your verbatim words
- 🟢 Safe restart — both commits live on the running bot, verified clean boot, no errors
- 🟢 ngrok tunnel to the dashboard, for remote viewing
- 🟢 Research: can each shadow strategy scale to 5+ profitable trades/day? Done — caught and corrected a real ~20x error in the first pass's own numbers before reporting it. Bottom line: unproven either way, nothing provable by Monday, one real untested idea (the W5 relative-volume breakout) worth trying.

## Done tonight, committed and verified clean (7 Nov, early morning)

- 🟢 Per-strategy box: potential / open / closed / all trades, for every strategy on both tabs — your spec, exactly as you described it (one box per strategy, 4 sub-sections, date/time on every trade, win/loss split on closed and all-trades). `GET /api/strategy_boxes`, commit `3e3db6ed`.
- 🟢 Fix folded into the same build: `long_term` removed from Shadow/Learning's display entirely (it's promoted — Shadow/Learning shows virtual/shadow strategies only, never anything tagged "paper"). Applies to `/api/shadow_pnl` and `/api/strategy_boxes` both — commit `3e3db6ed`.
- 🟢 Strategy Lab's 27 books get an "all trades" list too, from their existing event journal — commit `3e3db6ed`.
- 🟢 Every trade entry shows its actual date, time, and dollar profit/loss (not just win/loss) — same build.
- 🟢 Each strategy's box shows its current "potential" read (what it's looking at right now); confirmed the calibration data has no per-strategy learned-adjustment breakdown to show (all global knobs) — correctly didn't fake one.
- 🟢 Two new dashboard panels (`strategy-boxes-paper`, `strategy-boxes-shadow`) registered in `verify_ui.py`'s completeness manifest — the one real bug tonight's combined build surfaced, found independently twice (by me and by a dedicated debugging pass) and fixed once.
- 🟢 Strategy Lab frequency-scaling variants — commit `ce203838`, roster 24 → 27 books:
  - 🟢 `H_lowbar` — a looser confidence bar (0.25 vs. 0.33), ready to fire Monday
  - 🟢 `J_rsimacd_loose` / `_inv` — a loosened macd_rsi-style variant, new signal `rsi_macd_loose`, kept correctly isolated from the live desk via the new `LAB_ONLY_SIGNALS` registry (verified independently: confirmed NOT in `signal_desk.LIVE_SIGNALS`) — honestly incomplete vs. the real rule (no ADX flatness filter, documented in its own hypothesis)
  - 🔴 Long_term-inspired variant — **not built, on purpose.** Strategy Lab's generic books all get same-session flattened; there's no equivalent of `long_term`'s own overnight-hold exemption. Building a real multi-day variant needs its own parallel structure, out of scope tonight — a genuine open item, not quietly dropped.
  - 🔴 W5 (opening-range breakout on relative volume) — **not built, on purpose.** The data it needs (raw volume/OHLCV) isn't available anywhere in Strategy Lab's market-view input. Correctly refused to ship a mislabeled approximation. Still the one idea this repo's own research thinks has real promise — needs new data plumbing before it can be tried at all.
  - A real bug caught and fixed along the way: the new signal almost leaked into the LIVE trading desk's actual signal set before being caught and properly isolated.
- 🟢 The ~50-failure test scare from the combined build: confirmed, via two independent full-suite runs plus two further focused confirmation runs tonight, to be environmental/CPU-contention noise from this machine, not a real code defect. Zero real failures remain across every file touched tonight.
- 🟢 Pushed to `origin/base_tsla` (`ac3a966f`) and restarted live (market closed, Saturday — the one open `long_term` position is a multi-day hold by design, not a blocker). Clean boot, no errors, `strategy lab: 27 books` confirmed in the boot log. `/api/strategy_boxes` and the `long_term`-excluded `/api/shadow_pnl` both confirmed live with correct data. Real browser check (`verify_ui.py`) confirms both new panels render with live content — the only other items it flags (Switches, Model layer, Book freshness, Data accuracy, the Strategies sub-panels, etc.) are pre-existing, deliberately unlinked by the 6 Nov dashboard cut (documented in `docs/DASHBOARD-UI-CUT-2026-11-06.md`), not something tonight's build touched or broke.

## Not started yet (queued, in this order)

- 🔴 Data tab — GEX + graphs + full options-chain detail
- 🔴 Promotion-readiness popup — 5 trading days, 30+ trades, 80% win rate → alert → your confirmation → manual promotion (the eligibility math already exists in the code; just needs wiring to a popup)
- 🔴 LLM sidecar actually running live — blocked on you supplying `OPENROUTER_SHADOW_KEY`
- 🔴 Standing shadow research loop — the model proposing new book variants on its own (needs the sidecar above first)
- 🔴 Real-time, scenario-aware learning for the strategy space (asked 3 Nov) — "adapt in real time, learn by market scenario, converge toward a stable, better way of picking trades." Researched (`docs/audit/research/real-time-scenario-learning-2026-11-03.md`) but never built — checked `git log` and CLAUDE.md by name, found nothing shipped. Related to the item above but not the same thing: that one is the model proposing new book ideas; this one is the bot behaving differently depending on the market scenario it's in. Genuinely open.

## Asked about, explicitly deferred — not being built right now

- Paper → real/production Webull account promotion — you said don't worry about it yet; revisit once shadow→paper is proven out
- Full codebase restructure/modularization — never confirmed as an actual request; nothing done
