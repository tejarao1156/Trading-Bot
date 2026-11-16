# Monday 2026-11-16 live validation checklist

Covers every feature cluster merged to `base_tsla` in the 7 days before this file
was written (commits `3521c3d3`..`43724ed6`, 75 commits). Each item names the
exact artifact to check and what "working" looks like. Read `CLAUDE.md` first —
in particular the market-hours rule (section "Working practice"): **09:30-16:00
ET is read-only. Nothing is built, fixed, or merged in that window.** The two
runs below have different authority for exactly this reason.

- **Market-open run (~09:35 ET): READ-ONLY.** Check every item, record the
  result, report it. Do NOT edit, fix, commit, or merge anything, even if
  something is broken. If something real is broken, state it plainly and say
  it will be fixed after close.
- **Market-close run (~16:15 ET, after the 16:00 bell): CHECK AND FIX.** Same
  checklist. Anything found broken may be fixed, tested, and merged, following
  this repo's normal TDD + full-suite + commit discipline.

Print `tbot.__file__` and `git log --oneline -1` at the start of either run, so
the report states exactly which checkout and commit it ran against.

## 1. LLM Console (today's newest work, commit `43724ed6`) — highest priority

- `GET /api/llm_console` on the live bot (`localhost:8787`) returns a
  `history` field. For 2026-11-16 specifically (today's real trading day),
  `daily_review_status` and `council_status` must NOT both still read
  `"no_data"` after the close run — a real entry proves the "quiet success"
  fix actually produced a logged outcome today, not just in tests.
- `data/llm_console_history.json` exists on disk and has an entry for
  `2026-11-16`.
- `data/llm_daily_review_board.json` and `data/llm_council_board.json` have
  content dated today, OR `data/daily_review_nightly.json` /
  `data/council_nightly.json` show `status: "failed"` with a real
  `last_error` (never a silent gap).
- The dashboard's LLM Console tab renders the new history panel
  (`#lc-history-rows`) with a real row for today, not a "no history recorded
  yet" placeholder.
- **Feature 7 (Apply/Reject)**: `src/tbot/learning/long_term_proposal_resolution.py`
  — if any `strategy_parameter_proposal` row for `long_term` is pending,
  confirm the Apply/Reject controls render and a click actually calls
  `apply_row`/rejects via the real endpoint (check `GET
  /api/long_term_council_proposals` and the dashboard panel).
- **Feature 7b (Sell button)**: the manual-close UI control for a long_term
  lot is present and, if exercised, reaches `tbot.storage.manual_close`'s real
  write path (never a second trading path — confirm it still goes through
  the one read-only-dashboard exception this repo allows).
- Re-run: `.venv/bin/pytest -q tests/test_console_history.py
  tests/test_console_history_cannot_reach_the_live_desk.py
  tests/test_daily_review_nightly_gate.py
  tests/test_param_council_nightly_gate.py
  tests/test_llm_console_endpoint.py
  tests/test_a_dashboard_panel_was_added_and_the_browser_check_never_looked_at_it.py`

## 2. Per-decision data capture + rulebooks + GEX summary (`6ecea312`, `b9ccebbb`, `d8180b4c`, `0b2bcbbe`)

- A real decision made today (any of the 4 live strategies) has the richer
  per-decision fields populated in storage, not null/empty.
- The Strategies page shows a per-strategy win/loss summary with real,
  non-zero numbers that change as today's trades resolve.
- The GEX/Greeks plain-English summary renders real text tied to today's
  actual chain reading, not a placeholder string.

## 3. Segregation refactor, Groups A-H (`3521c3d3` .. `c7ea6e80`)

- Every namespaced `/api/*` route added in segregation H responds; the old
  pre-segregation path aliases still work (no 404s introduced for existing
  dashboard calls — check the browser console for any).
- `long_term` cannot read a shadow strategy's decision (re-run
  `tests/test_long_term_*segregation*.py` if present, else confirm by code
  read that the import boundary from step 1 of segregation still holds).
- The per-strategy Switches table (segregation step 4) renders one real table
  per strategy, not one shared table.

## 4. strategy_space removal (`ac1b49af`, cleanup `2026-11-12`)

- No dashboard tab, API route, or settings key for `strategy_space` is
  reachable. `grep -r strategy_space src/tbot/web/static/index.html` should
  find nothing live (a historical CLAUDE.md mention is fine).

## 5. Manual-close (`06ea1e8d`, `0247b8cb`, `01075672`, `e7d1db43`, `44ced8f5`)

- Boot log names the manual-close switch and its source (confirms
  `01075672`'s fix is live).
- The mechanism is operator-triggered only — confirm no code path calls it
  automatically (grep `manual_close` callers).

## 6. Daily review / council evolution (`b5fb6c03`, `a8569a40`, `0e479cd7`, `f9dde980`)

- Today's daily review actually produced a real per-strategy discussion
  (real trades/GEX/features referenced, not a stub).
- The review waited the documented 15 minutes past the 16:00 close before
  running (check the timestamp in `llm_daily_review_board.json` against
  today's actual close time).
- If free models failed, the paid fallback engaged — check
  `llm_council_paid.sqlite3` / the cost ledger for any spend today and
  confirm it is under the stated $0.02/day ceiling.

## 7. Shadow auto-promotion (`8a8f837a`, `7b97cee0`, `39aed690`, `ee3ea996`)

- `GET /api/shadow_auto_promotions` — if anything auto-promoted today, the
  strategy name is never `long_term` (the hard-excluded one). If the list is
  empty, that's a valid, expected result at this sample size — say so, don't
  treat it as broken.
- Any auto-promoted row's `current_value` still matches live config (the
  stale-mismatch guard didn't silently get bypassed).

## 8. opening_drive earn-back + long_term shadow arms (`c5825ba5`, `5888f1f6`, `ebc7de95`)

- `GET /api/drive_earn_back` returns today's real eligibility snapshot
  (not stale from before this week).
- `long_term_giveback_shadow` and `long_term_trend_shadow` tables gained real
  rows today for any long_term lot that was open and moved (these are
  shadow-only — confirm they recorded evidence, never applied anything).

## 9. GEX/flow/chain recorder (`fe6eacc6`, `a262e197`)

- The recorder tables have rows with today's timestamps, not just rows from
  last week's boot test.

## 10. Jev advisory + VRP shadow arm (`e5be4b4f`, `d5cb307a`)

- Jev's per-trade advisory opinion is logged for today's real candidates,
  and confirmed non-blocking (a trade fired even when Jev's logged opinion
  was negative, if that happened today).
- The VRP shadow arm's session gate closed it out properly at today's close
  (it should never show as "stuck open" into tomorrow).

## 11. RF-3 measured-target parameter nudges (`53bba351`)

- `GET /api/parameter_proposals` — the 4 keys RF-3 added real measured-target
  methods for should show something other than the generic "insufficient --
  no measured-target method" message, IF enough data has accumulated; if not
  enough data yet, that's expected, say so.

## 12. UI-8 near-the-money chain table (`2ff6a7af`)

- The Data tab's options-chain table renders live rows for today's actual
  chain, not frozen/stale data (compare its timestamp against the live feed's
  own freshness).

## 13. LLM credential fallback (`551ef94c`)

- Boot log states which credential source the sidecar actually used
  (`.env` vs. the bot's own key) today.

## 14. bing_news stable-id fix (`c1837455`)

- No duplicate/flapping news items in today's feed (same story appearing
  twice with different ids).

## 15. shadow_decision_features insert fix (`6a0bf096`)

- Row count in `shadow_decision_features` actually grew today (confirms the
  silent-failure bug from before 8 Nov has not regressed).

## 16. No regressions

- Full suite: `.venv/bin/pytest -q` — zero new failures. The one known
  environmental flake (`test_nightly_learning_rows.py::test_a_nightly_row_wrote_outside_its_output`,
  caused by an orphaned PID rewriting `docs/audit/TRACKER.md`/`RECONCILIATION.md`)
  is pre-existing and unrelated; note if it reappears, don't treat it as new.
- `ruff check` clean.

## Reporting

For each of the 16 sections above: PASS (with the concrete evidence checked),
FAIL (with the exact broken thing and, on the close run only, the fix
applied), or INSUFFICIENT DATA (say why — e.g. no trades fired today for that
strategy). Never report "looks fine" without naming what was actually read.
State whether the file was PUSHED after any close-run fix, and the resulting
commit hash.
