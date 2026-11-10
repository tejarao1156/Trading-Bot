# Status — 6-9 Nov 2026

🟢 Done · 🟠 In progress · 🔴 Needs your decision

**Updated 2026-11-09 21:20 ET.** Restructured into one boxed section per
item (the old table had cells too long to read as a grid). Only what's
still open lives here — everything finished is written up in full in
[`docs/SESSION-STATUS-2026-11-06-DETAIL.md`](SESSION-STATUS-2026-11-06-DETAIL.md),
append-only, never pruned.

---

## Tonight's post-close merge pass — 🟢 Done

All five pieces (`bing_news` fix, B1 daily-review discussion, B2
opening_drive/long_term greeks fix, B3 manual-close, B4 real
Greeks+15min-delay+paid-fallback) are merged into `base_tsla`. 5 full-suite
runs tonight, each clean except the one pre-existing accepted flake
(`test_trend_strength_reading`) — run 1 found and fixed one real regression
(`7c23dcf3`) along the way. Full account, every commit, every regression
caught and fixed, in the detail file.

---

## Live restart + verification, 20:52 ET — 🟢 Done

Both positions reconciled correctly post-restart (same two `long_term`
lots, no duplication, no errors in the log). Checked live: `/api/health`,
`/api/positions`, `/api/parameter_proposals` (9 proposals),
`/api/shadow_auto_promotions` (none today), `/api/daily_review`,
`/api/llm_council`. LLM sidecar also restarted, now running tonight's
merged code.

---

## Tonight's daily review, re-triggered with the paid fallback — 🟢 Done

Real output for the first time all day. `opening_drive`/`macd_rsi` each got
a free-model answer in the open discussion; `long_term`'s paid fallback
fired and a paid model answered with a genuinely sharp read (correctly
noticed the profitable trade wasn't even in the visible evaluated-candidates
sample). On the original 2-question board: `macd_rsi`'s funnel question got
a real 3-of-4 consensus (`NOT_TOO_STRICT`); `long_term`'s trades question
got a real, sound objection from 2 models (`SAMPLE_TOO_THIN` — "2 trades is
noise"), matching everything found independently tonight. `strategy_space`
still got nothing on either board — worth tracing why, not yet done.

---

## Model-sourced parameter tuning + multi-round council discussion — 🟠 Building now

Extends the existing propose→test→promote pipeline so a MODEL can source a
candidate value for an EXISTING, already-whitelisted setting (never a new
parameter, never a removed safety check). Still has to clear a bounds check
and a real sandbox test before it counts. Shadow strategies auto-apply on
real evidence (same 5-trade floor as today); `long_term` always stops for
your explicit approval. Also fixes the real Phase 4 blocker found in
research — `long_term`'s candidate-test handler never gets real context
built, which was the actual thing stopping that approval flow, not the
missing pop-up. Building in the background right now; once it lands I'll
review it, merge it, and run it against today's real data so you can see
exactly what it proposes, for every strategy.

**Research behind it, already done:** `docs/audit/research/model-sourced-parameter-tuning-2026-11-09.md`.
Two honest limits found before writing any code: 4 of 9 tunable keys can't
have a measured target yet regardless of model input (`strategy_space`'s
own zero sample; `long_term`'s own causal circularity) — most useful on the
5 keys with real evidence today. The multi-round discussion's stopping rule
will use verdict-stability across rounds plus a 10-15-round hard ceiling;
the cost ceilings need resizing for that round count, which the build is
also doing.

---

## Pre-market global-markets consolidation research — 🟢 Done

`docs/audit/research/preopen-global-markets-consolidation-2026-11-09.md`.
Built on the existing 8 Nov brief and the 3 Oct overnight-reversal study
(2,002 real sessions) rather than starting cold. **Data availability:** no
realistic free/compliant source found for Nikkei/KOSPI/VN-Index/Nifty/FTSE
— Yahoo Finance and Stooq, the two usual free routes, both blanket-disallow
automated access by their own robots.txt. No futures capability exists
anywhere in the Webull integration today; whether your actual Webull
account offers one needs you to check, not code. **On the correlation
itself:** real in general finance, weaker for TSLA specifically (an EV
maker, not a chipmaker), and the closest existing test already found no
predictive edge even from richer, more direct TSLA-specific signals (GEX,
flow, price action: 54.8% vs. 54.65% baseline, not a real difference).
Credence ~10-15% this is worth building as an actual forecasting signal
right now. **Honest recommendation instead:** a plain, non-predictive page
that just re-surfaces yesterday's already-working daily-review output
(real trades, GEX, the discussion) as this morning's context — cheap,
buildable now, answers the "consolidate yesterday" half of the ask honestly
without claiming to forecast today.

---

## Entry-side exhaustion veto research — 🟢 Done, recommendation: do not enforce

`docs/audit/research/entry-exhaustion-filter-2026-11-09.md`. Today's two
`long_term` calls were bought at a +4.41% move with RSI already at 80.8;
the chart gate logged "would have vetoed this up move" but is record-only
everywhere. Enforcing it is a one-setting flip, not new code — but measured
over all 8 real `long_term` fills ever, it would have blocked 4 of 5
matchable entries, **including the strategy's two best winners (+$124.86,
+$199.86)**. This repo already ran the directly relevant test: a
2,014-session study found RSI/MACD exhaustion has no forecasting power over
the next 30-60 minutes. Credence ~10-15% this helps. Proposed instead: fix
the `long_term` candidate-handler no-op, then test an enforced-veto
counterfactual in shadow — never flip it live on one day's example.

**Extended to all four strategies, as asked.** `chart_gate_mode` turns out
to be defined and read only inside `opening_drive.py` — confirmed by grep,
zero references in `macd_rsi.py` or `strategy_space/*`. So for those two,
"should we enforce it" is a moot question, not an unanswered one — there's
no chart-gate check in their decision logic to enforce. `opening_drive`'s
own real history (63 closed trades) has a 7-trade matchable sample, all
7 VETO-verdict, 6 of 7 (86%) profitable — same direction as `long_term`'s
own finding, though not independent evidence (both read the identical
underlying signal). `strategy_space` already has its own, stricter,
already-active evidence gate — that's the real filter for it, this one was
never going to reach it. Combined recommendation unchanged: do not enforce,
for either strategy it actually reaches.

---

## Reversal-protection + flip-to-puts research for `long_term` — 🟢 Done

`docs/audit/research/long-term-reversal-protection-2026-11-09.md`. Today's
two calls peaked at +$40/+$35 then reversed into a loss by the close.
**Give-back:** replayed against the real tick data — would have sold both
lots ~2:40pm for +$45 combined, instead of -$210 at the close, a real $255
swing today specifically. But only 6 real `long_term` trades exist ever
(far below the 30-trade floor), and this project's own prior give-back
replay on the other 3 strategies was still net negative on an 11-14-lot
sample. Real tension: give-back reacts to single-day noise, which may
conflict with your own "2 weeks to a month, minimize short-term" design
intent for this strategy. Recommended: shadow-test first, don't enforce.
**Flip to puts:** already studied at real scale (3 Oct, 2,002 sessions) —
break-even before slippage, and structurally blocked by the broker's own
single-leg constraint anyway. Not worth building, <10% credence this
changes.

---

## Tonight's integration-gaps audit — 🟢 Done, one fixed, one queued

`docs/audit/research/tonight-integration-gaps-2026-11-09.md`. Specifically
looked for whether the 5 separately-reviewed pieces merged tonight actually
fit together, not just whether each is correct alone. 4 of 6 checks came
back clean (migration order, `post_exit_price_trace` vs
`position_price_snapshot`, B2's confidence-refusal recording vs B3's
manual-close short-circuit, the `_apply_manual_close_requests` wiring).
Two real, low-severity gaps found:

1. **`manual_close_enabled` had no boot-time log line**, unlike every
   other tunable in this project. **Fixed tonight** (commit `01075672`,
   mirrors `_report_macd_rsi`'s own shape, mutation-tested).
2. **`post_exit_price_trace` (B3) is never read by the daily-review
   discussion (B1/B4)** — B3 built exactly the "was the exit well-timed"
   data you kept asking about tonight, but the two were built in separate
   worktrees and nothing wires them together yet. Low urgency (the table
   has 0 rows right now), queued for after the current build lands to
   avoid touching the same files mid-build.

**One structural finding beyond scope, worth knowing**: the 5/20/30-trade
evidence floors used everywhere tonight are computed entirely from
`shadow_prediction`'s own parallel, fixed-horizon simulation — never from
what a real, dynamically-managed position actually did. Confirmed this
doesn't let a manual close contaminate anything. But it also means a
"proposal" number never reflects real trade management (the give-back
research's own $255 real-tick swing, for example, wouldn't show up in any
of tonight's evidence floors at all) — a structural fact about how this
bot measures itself, not a bug, but relevant context for how much weight
to put on any of tonight's floor-gated numbers.

---

## Decisions still waiting on you — 🔴

- **`webull_chain` rate-limit revert (60→48)?** Today's full log: the
  90%-floor warning fired 3,189 times, continuously from the 09:30 open
  through at least 15:38 ET — not just an opening-bell spike. One-line
  rollback ready in `src/tbot/data/webull_chain.py`; asked twice, no answer
  yet.
- **Delete the 21 of 146 confirmed-safe research-brief files (~564 KB)?**
  List in `docs/audit/research/cleanup-triage-2026-11-08.md`.
- **Delete the ~84k existing duplicate `bing_news` rows on disk?** Tonight's
  fix is forward-only; the old duplicates are untouched.
- **Does Jev's own board need longer retention too?** It keeps only 1 day /
  48 entries by design — "track improvement over time" currently only
  covers the daily review, not Jev's advisory.

---

## Not started, no urgency — 🔴 (4 now dispatched in parallel as research — see below)

- **Show the actual LLM conversation** (real prompt + real reply text, not
  just a verdict). 🟢 Design done —
  `docs/audit/research/show-llm-conversation-design-2026-11-09.md`. Exact
  capture point found: `Shadow._ask_review_panel` (`shadow.py:1510`) is the
  single choke point for both the 2-question board and the open discussion
  — the already-redacted prompt text is built there and currently thrown
  away right after sending. Plan: one new `prompt` field per
  strategy/question entry on the existing board files (no schema change,
  these are JSON not SQL), surfaced through the `/api/llm_council`/
  `/api/daily_review` endpoints already fetched every refresh, rendered via
  a native `<details>/<summary>` disclosure (no new JS listener needed —
  stays inside the page-lock test). Scope: medium, ~5 files, no DB
  migration. Not yet built — holding for the in-flight tuning build to
  clear `shadow.py` first.
- **Phase 4 — paper-trading promotion pop-up for `long_term`.** Designed;
  waits on the candidate-handler fix the tuning build above is making. 🟠
  (blocked on the build in progress, not idle)
- **`market_detail_log` has no reader.** 🟢 Design done —
  `docs/audit/research/market-detail-log-consumer-2026-11-09.md`. Only 1
  day of real data exists yet (236 rows, created this morning) — this is
  genuinely new, not a backlog that's been quietly accumulating. Recommended:
  a simple intraday total-GEX chart on the existing Data tab, no caching
  layer needed at this scale, small build. Explicitly kept separate from
  "use this as a trading signal" — that's a much bigger, unevidenced
  decision this research deliberately did not bundle in. Not yet built.
- **`globe_newswire` dead (403).** Looks like a host-side block, non-critical. 🔴
- **`long_term`'s dashboard shows "giveback: armed..." but has no give-back
  rule at all.** Display-only text, doesn't affect the real decision, but
  misleading. Minor fix. 🔴 (holding — touches the same files as the in-flight build)
- **`shadow_decision_features` has zero rows, ever, for any strategy —
  root cause found, and it's a real, live, silently-failing bug, not a
  gap.** `docs/audit/research/shadow-decision-features-empty-2026-11-09.md`.
  Every single INSERT into this table has been failing with a real SQL
  error — `table shadow_decision_features has no column named ss_strength`
  — every cycle, for every strategy, since `strategy_space`'s own `ss_*`
  columns were added to `schema.sql` on 8 Nov with no matching migration
  ever written for already-existing databases. 175 occurrences of this
  exact error in today's log alone — caught by an existing `except
  sqlite3.Error` handler and logged as a mere warning, which is exactly why
  nobody noticed. Confirmed directly against the live DB
  (`PRAGMA table_info`): the real table is missing all 6 `ss_*` columns.
  **Fix is a one-function migration** (`_migrate_v13`, mirrors tonight's
  own `_migrate_v12` exactly) — forward-only, won't recover rows already
  lost since 8 Nov. 🟠 Holding to merge right after the in-flight tuning
  build (it's actively editing `storage/db.py`/`schema.sql` right now —
  applying this at the same time would collide).
- **Bigger deferred research gaps, now prioritized** —
  `docs/audit/research/bigger-gaps-prioritized-2026-11-09.md`. Re-confirmed
  all 4 still real against current code. Ranked: **(1) stored per-strategy
  rollup** — small-medium cost, low risk, purely additive, and the only one
  with concrete consumers already wanting it tonight (the daily-review
  feedback loop, the in-progress tuning build's multi-round discussion).
  **(2) `signal_desk`/`long_term` raw-feature capture** — real, but should
  wait on the `shadow_decision_features` fix above landing first (adding a
  4th writer before diagnosing why the existing 3 produce zero rows is the
  wrong order). **(3) event-linkage on trade rows** — real, low urgency,
  the actual protection already exists at the risk-rule level, this only
  adds narrative. **(4) independent NBBO cross-check** — lowest priority,
  biggest build of the four, and speculative value — no actual observed
  wrong-quote incident to justify it. 🔴 None started — this is a ranking,
  not a build queue yet.

---

## Deferred — paused by your own decision, not queued

- Paper → real/production Webull account promotion — explicitly next
  week's conversation.
- Full codebase restructure/modularization — never actually requested.
- Whether TSLA-only is worth revisiting — needs your own decision, not
  code.

---

Everything else from 6-9 Nov — all builds, all research, every fix — is done
and written up in full in
[`docs/SESSION-STATUS-2026-11-06-DETAIL.md`](SESSION-STATUS-2026-11-06-DETAIL.md).
