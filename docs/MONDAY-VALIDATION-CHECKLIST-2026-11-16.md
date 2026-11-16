# Monday 2026-11-16 live validation checklist

Covers every feature merged to `base_tsla` in the 7 days before this file was
written (commits `3521c3d3`..`43724ed6`, 75 commits, 17 items below). Two
scheduled checks run against this file today: ~09:35 ET (market open) and
~16:15 ET (after the 16:00 close).

**Both runs are CHECK-AND-DOCUMENT ONLY. Neither run changes any code, commits
anything, or pushes anything, automatically.** If something is found broken,
the fix is written down here as a suggestion for the operator to review and
apply by hand — never applied automatically. This file itself gets edited in
place with the results (the Overview table's Time/Status columns, and a
"Suggested fix" line under any item that failed); that edit is NOT committed
or pushed automatically either, so the operator sees the update first (the
file is already open in VS Code) and decides whether to commit it.

Print `python -c "import tbot; print(tbot.__file__)"` and `git log --oneline -1`
at the start of each run, so the result below states exactly which
checkout/commit it ran against.

Status marks: ✅ working · 🔴 broken (suggested fix written below) · 🟡
insufficient data / could not verify · ⬜ not yet checked.

## Overview

| # | Feature | Checked at (ET) | Status |
|---|---|---|---|
| 1 | LLM Console: Features 1-11, console-history, quiet-night fix | ⬜ | ⬜ |
| 2 | Per-decision data capture + rulebooks + GEX summary | ⬜ | ⬜ |
| 3 | Segregation refactor (Groups A-H) | ⬜ | ⬜ |
| 4 | strategy_space — removed cleanly | ⬜ | ⬜ |
| 5 | Manual-close (operator-triggered exit) | ⬜ | ⬜ |
| 6 | Daily review / council evolution | ⬜ | ⬜ |
| 7 | Shadow auto-promotion | ⬜ | ⬜ |
| 8 | opening_drive earn-back + long_term giveback/trend shadow | ⬜ | ⬜ |
| 9 | opening_drive 11-day shadow-recording gap + long_term missing Greeks | ⬜ | ⬜ |
| 10 | GEX/flow/chain recorder | ⬜ | ⬜ |
| 11 | Jev advisory + VRP shadow arm | ⬜ | ⬜ |
| 12 | RF-3 measured-target parameter nudges | ⬜ | ⬜ |
| 13 | UI-8 near-the-money options-chain table | ⬜ | ⬜ |
| 14 | LLM credential fallback (.env first) | ⬜ | ⬜ |
| 15 | bing_news stable-id fix | ⬜ | ⬜ |
| 16 | shadow_decision_features insert fix | ⬜ | ⬜ |
| 17 | Full regression suite (no new failures) | ⬜ | ⬜ |
| 18 | UI / dashboard — cross-cutting render check (all pages, all new panels) | ⬜ | ⬜ |
| 19 | The 3 write-capable dashboard buttons: Sell, Apply, Reject | ⬜ | ⬜ |

When you check an item: edit its row above (fill in the real time, e.g.
`09:37 ET`, and the status mark), then go to that item's section below and
fill in the evidence you actually read. If it's 🔴, add a `**Suggested fix:**`
line describing exactly what should change and in which file — do not make
that change yourself.

## Detail

### 1. LLM Console (commit `43724ed6`)
- `GET /api/llm_console` on the live bot (`localhost:8787`) returns a
  `history` field. For `2026-11-16`, `daily_review_status`/`council_status`
  must not both still read `"no_data"` after the close run.
- `data/llm_console_history.json` has an entry for `2026-11-16`.
- `data/llm_daily_review_board.json` / `data/llm_council_board.json` have
  content dated today, OR the nightly-state files show `status: "failed"`
  with a real `last_error` (never a silent gap).
- Dashboard LLM Console tab renders `#lc-history-rows` with a real row for
  today.
- Feature 7 (Apply/Reject, `long_term_proposal_resolution.py`): controls
  render and reach the real endpoint if a proposal is pending.
- Feature 7b (Sell button): present, and if exercised reaches
  `tbot.storage.manual_close`'s real write path.
- Evidence read:
- **Suggested fix (if 🔴):**

### 2. Per-decision data capture + rulebooks + GEX summary (`6ecea312`, `b9ccebbb`, `d8180b4c`, `0b2bcbbe`)
- A real decision made today has the richer per-decision fields populated,
  not null/empty.
- Strategies page shows a per-strategy win/loss summary with real, non-zero,
  changing numbers.
- GEX/Greeks plain-English summary renders real text tied to today's chain.
- Evidence read:
- **Suggested fix (if 🔴):**

### 3. Segregation refactor, Groups A-H (`3521c3d3`..`c7ea6e80`)
- Every namespaced `/api/*` route from segregation H responds; old
  pre-segregation path aliases still work (check browser console for 404s).
- `long_term` cannot read a shadow strategy's decision (import boundary from
  step 1 still holds).
- Per-strategy Switches table (step 4) renders one real table per strategy.
- Evidence read:
- **Suggested fix (if 🔴):**

### 4. strategy_space removal (`ac1b49af`, cleanup 2026-11-12)
- No dashboard tab, API route, or settings key for `strategy_space` is
  reachable (`grep -r strategy_space src/tbot/web/static/index.html` finds
  nothing live).
- Evidence read:
- **Suggested fix (if 🔴):**

### 5. Manual-close (`06ea1e8d`, `0247b8cb`, `01075672`, `e7d1db43`, `44ced8f5`)
- Boot log names the manual-close switch and its source.
- No code path calls it automatically (grep callers).
- Evidence read:
- **Suggested fix (if 🔴):**

### 6. Daily review / council evolution (`b5fb6c03`, `a8569a40`, `0e479cd7`, `f9dde980`)
- Today's daily review produced a real per-strategy discussion (real
  trades/GEX/features referenced, not a stub).
- The review waited the documented 15 minutes past the 16:00 close.
- If free models failed, the paid fallback engaged and spend is under the
  $0.02/day ceiling.
- Evidence read:
- **Suggested fix (if 🔴):**

### 7. Shadow auto-promotion (`8a8f837a`, `7b97cee0`, `39aed690`, `ee3ea996`)
- `GET /api/shadow_auto_promotions` — any promotion today is never for
  `long_term` (hard-excluded). An empty list is a valid, expected result at
  this sample size, not a failure.
- Any promoted row's `current_value` still matches live config.
- Evidence read:
- **Suggested fix (if 🔴):**

### 8. opening_drive earn-back + long_term giveback/trend shadow (`c5825ba5`, `5888f1f6`, `ebc7de95`)
- `GET /api/drive_earn_back` returns today's real eligibility snapshot.
- `long_term_giveback_shadow` / `long_term_trend_shadow` tables gained real
  rows today for any open, moved long_term lot (shadow-only, never applied).
- Evidence read:
- **Suggested fix (if 🔴):**

### 9. opening_drive 11-day shadow gap + long_term missing Greeks (`77fe2689`)
- `long_term`'s shadow predictions include Greeks fields (not null) for any
  prediction written today.
- `opening_drive`'s shadow-recording path has rows from today (the 11-day
  gap this fixed does not recur).
- Evidence read:
- **Suggested fix (if 🔴):**

### 10. GEX/flow/chain recorder (`fe6eacc6`, `a262e197`)
- Recorder tables have rows with today's timestamps, not stale rows from
  last week's boot test.
- Evidence read:
- **Suggested fix (if 🔴):**

### 11. Jev advisory + VRP shadow arm (`e5be4b4f`, `d5cb307a`)
- Jev's per-trade advisory is logged for today's real candidates, and
  confirmed non-blocking.
- VRP shadow arm's session gate closed it out at today's close (never
  "stuck open" into tomorrow).
- Evidence read:
- **Suggested fix (if 🔴):**

### 12. RF-3 measured-target parameter nudges (`53bba351`)
- `GET /api/parameter_proposals` — the 4 keys RF-3 covers show a real
  measured-target result if enough data has accumulated; "insufficient" is
  expected and fine if not.
- Evidence read:
- **Suggested fix (if 🔴):**

### 13. UI-8 near-the-money chain table (`2ff6a7af`)
- Data tab's options-chain table renders live rows for today's actual chain
  (timestamp matches the live feed's freshness, not frozen/stale).
- Evidence read:
- **Suggested fix (if 🔴):**

### 14. LLM credential fallback (`551ef94c`)
- Boot log states which credential source the sidecar used today (`.env`
  vs. the bot's own key).
- Evidence read:
- **Suggested fix (if 🔴):**

### 15. bing_news stable-id fix (`c1837455`)
- No duplicate/flapping news items in today's feed (same story twice with
  different ids).
- Evidence read:
- **Suggested fix (if 🔴):**

### 16. shadow_decision_features insert fix (`6a0bf096`)
- Row count in `shadow_decision_features` actually grew today.
- Evidence read:
- **Suggested fix (if 🔴):**

### 17. Full regression suite
- `.venv/bin/pytest -q` — zero new failures. The known environmental flake
  (`test_nightly_learning_rows.py::test_a_nightly_row_wrote_outside_its_output`,
  caused by an orphaned PID rewriting `docs/audit/TRACKER.md`/`RECONCILIATION.md`)
  is pre-existing and unrelated — note if it reappears, don't treat it as new.
- `ruff check` clean.
- Evidence read:
- **Suggested fix (if 🔴):**

### 18. UI / dashboard — cross-cutting render check
Ten commits touched `src/tbot/web/static/index.html` this week (`2ff6a7af`,
`8a8f837a`, `b5fb6c03`, `c5825ba5`, `581f1421`, `72ed09af`, `ac1b49af`,
`0b2bcbbe`, `d8180b4c`, `43724ed6`) — roughly +960/-717 lines, the biggest
single deletion being strategy_space's full teardown (-623 lines). Each
panel is already checked under its own feature item above; this item checks
the UI as a whole, which nothing else does.
- Load every tab in a real browser (Dashboard, Strategies, Data, Switches,
  LLM Console) and read the browser console: zero JS errors on any of them.
- Every panel added this week actually renders with real content or an
  honest empty-state message — never a blank section, a perpetual spinner,
  or `undefined`/`NaN` printed to the page: near-the-money chain table (Data
  tab), shadow auto-promotion panel, parameter council panel, Jev-advisory
  panel, daily-review panel, drive-earn-back panel, long_term
  trend/giveback-shadow panel, per-strategy Switches tables, Strategies
  page win/loss summary, LLM Console history panel (`#lc-history-rows`).
- No leftover reference to `strategy_space` anywhere in the rendered page or
  its JS (`grep -r strategy_space src/tbot/web/static/index.html` → nothing
  live; a CLAUDE.md mention is fine).
- Every `/api/*` call the page makes actually resolves (no 404s from the
  segregation-H route rename) — check the Network tab, not just that the
  page loaded.
- Re-run `scripts/verify_ui.py` and
  `tests/test_a_dashboard_panel_was_added_and_the_browser_check_never_looked_at_it.py`
  and `tests/test_no_control_exists_anywhere_on_the_page.py` — all green.
- Evidence read:
- **Suggested fix (if 🔴):**

### 19. The 3 write-capable dashboard buttons: Sell, Apply, Reject
These are the ONLY controls that exist anywhere on this dashboard — confirmed
by `tests/test_no_control_exists_anywhere_on_the_page.py`, which pins the
exact count (3) and the exact markup of each; a 4th button of any kind, or
either of these in different markup, fails that test. There is **no Buy
button anywhere** — opening a new position from the dashboard remains
impossible, untouched by any of this.

**Sell** (`src/tbot/web/static/index.html`, built by `manualCloseButtonHtml`,
shipped `43724ed6`, "LLM-CONSOLE Feature 7b", 14 Nov 2026):
- Markup: `<button class="lc-act" data-action="sell" data-key="${s}">Sell</button>`,
  one per currently-open position row.
- Click → `POST /api/manual_close/${occ_symbol}/request`, handled by
  `_resolve_manual_close_request` (`src/tbot/web/api.py:8295`).
- That handler does **not** place an order. It inserts one row into
  `manual_close_request` via `tbot.storage.manual_close.insert_request` —
  the exact same write path the original CLI tool
  (`python -m tbot.ops.manual_close`, 9 Nov 2026) already used. It first
  rebuilds the portfolio fresh from fills (never a cached/stale view) to
  confirm the symbol is actually open, refuses if `manual_close_enabled` is
  off or the table doesn't exist yet, and refuses (never silently queues) on
  an already-pending request for the same symbol.
- The running bot picks the row up on its **next cycle** (~1 minute, no
  restart needed) via `Application._apply_manual_close_requests` →
  `Engine.manual_close_requested`, which short-circuits that one lot to
  `ExitReason.OPERATOR_MANUAL` and sells it through the **exact same
  order-building code every other exit reason already uses** — confirmed:
  never a second, parallel order-submission path.
- A restart replays nothing special: the row stays `pending` on disk until
  picked up.

**Apply / Reject** (built by `lcProposalRowHtml`, shipped `43724ed6`,
"LLM-CONSOLE Feature 7", 14 Nov 2026) — **not buy/sell at all**:
- Markup: `<button class="lc-act" data-action="apply"|"dismiss" data-key="${k}">Apply|Reject</button>`,
  one pair per pending `long_term` parameter-tuner proposal (e.g. a proposed
  change to `long_term_stop_fraction`).
- Click → `POST /api/long_term/council_proposals/{key}/apply` or `/dismiss`
  (`src/tbot/web/api.py:12822`), handled by code that re-checks
  `active_profile() == PAPER` **independently** of whatever `state.config`
  says and refuses outright on any other profile, then calls
  `tbot.learning.long_term_proposal_resolution.resolve_proposal`, which
  writes the settings row through `tbot.storage.config_sync.apply_tuned_row`
  — the same validated write path every other settings change in this repo
  uses.
- This changes a settings VALUE (a tunable parameter), never places or
  closes a trade.

**The gap to flag, not fix:** both of these are, in their own docstrings,
explicitly named as deliberate exceptions to CLAUDE.md section 7's rule
("The dashboard is read-only... Enforced by test"). Every OTHER exception
anywhere in CLAUDE.md gets a dated, explicit writeup (what changed, why,
"paper only, enforced", a rollback). **This one has none** — grepped the
live CLAUDE.md for "manual_close", "UI-7", "sell button": zero hits. This is
not something either scheduled check should try to fix; it's a documentation
decision for the operator: either write the CLAUDE.md entry this repo's own
convention requires, or reconsider whether these buttons should exist.
- Evidence read:
- **Suggested fix (if 🔴):** (N/A for the missing-CLAUDE.md-entry gap — flag
  it for the operator's decision, do not write the entry yourself.)

## Rules for whoever (or whatever) fills this in

- Never write "looks fine" without naming the exact thing read (a URL hit, a
  file path, a row count, a timestamp).
- Never mark ✅ for something not actually observed from the live host. If a
  check genuinely cannot be done (no trade fired today, data not available
  yet), mark 🟡 and say why — that is a valid, honest outcome.
- A 🔴 gets a concrete, specific suggested fix (file + what to change) —
  never a vague "investigate this."
- Edit this file directly. Do not edit any other file. Do not run `git
  commit` or `git push`. Leave that decision to the operator.
