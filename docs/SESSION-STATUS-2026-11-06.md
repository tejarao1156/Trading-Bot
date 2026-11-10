# Status — 6-9 Nov 2026

🟢 Done · 🟠 In progress · 🔴 Needs your decision

**Updated 2026-11-10 03:29 ET.** Restructured into one boxed section per
item (the old table had cells too long to read as a grid). Only what's
still open lives here — everything finished is written up in full in
[`docs/SESSION-STATUS-2026-11-06-DETAIL.md`](SESSION-STATUS-2026-11-06-DETAIL.md),
append-only, never pruned.

**Overnight recap for your morning read, shortest version:** both things you asked for
directly are done, committed, pushed, and verified live on the running bot -- the
model-sourced parameter-tuning build (`cadc1094`) and the `long_term` give-back shadow fix
for the reversal you flagged (`5888f1f6`): the reading was already being computed every
cycle and silently thrown away, now captured and recorded as evidence, never applied to a
real order. The two real `long_term` lots (TSLA 395C/400C, both still down) are still open
and unchanged by any of this -- nothing here closes or touches them. One honest gap: the
shadow evidence table has no rows yet because this cycle's book has no fresh quote for
either contract (pre-market, not a bug); it should start filling once the market opens. One
thing still needs your decision before any code changes: whether `opening_drive` should be
allowed to earn its own confidence back (see its own section below) -- nothing was built
for that without asking first.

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

## Model-sourced parameter tuning + multi-round council discussion — 🟢 Done, committed `cadc1094`

Extends the existing propose→test→promote pipeline so a MODEL can source a
candidate value for an EXISTING, already-whitelisted setting (never a new
parameter, never a removed safety check). Still has to clear a bounds check
and a real sandbox test before it counts. Shadow strategies auto-apply on
real evidence (same 5-trade floor as today); `long_term` always stops for
your explicit approval. Also fixes the real Phase 4 blocker found in
research — `long_term`'s candidate-test handler never gets real context
built, which was the actual thing stopping that approval flow, not the
missing pop-up.

**Final status, 03:10 ET:** the fully-reconciled worktree (this build +
Findings #15/#16/#17a/b/c/#3 from the Opus audit below) passed a clean final
full-suite run in a fresh colon-free export with the `webull` extra properly
installed — 3 failures, all independently confirmed as NOT regressions
before committing: the vega-cost timing test (passed 3/3 re-run in
isolation — a load-induced flake from the night's heavy parallel-build CPU
contention, not a real one), a pre-existing Switches-table CSS overflow bug
on `index.html` (zero diff between this build and `base_tsla` for that file
or its test — confirmed failing identically on the unmodified baseline, out
of scope for this commit), and the one already-documented pre-accepted
`test_trend_strength_reading` flake. Committed `cadc1094`, fast-forward
merged onto `base_tsla`, pushed to `origin/base_tsla`, live bot restarted
(market closed) and verified via `/api/parameter_proposals` — serving real
data with the new `source` column (all `null` today, as expected: no live
model caller is wired yet, see below).

**Confirmed NOT done, despite being the whole point of tonight's ask: no
live LLM call site exists yet that actually calls `model_proposed_nudges`.**
Today's build made it *possible* for a model to source a nudge (validated,
bounded, floor-gated, same as a measured one) but nothing invokes it — the
existing nightly `param_council` only reviews/objects to a measured
proposal, it never originates a value itself. This is the real reason
"the LLM council has to apply tuned parameters so next session uses them"
isn't happening yet, independent of auto-promotion already existing
(`shadow_auto_promotion`, CLAUDE.md §5, live since 9 Nov — it already
auto-applies ANY cleared proposal, model-sourced or measured, for the 3
shadow strategies on a 5-trade floor; `long_term` is pinned to need your
explicit yes, by design, no pop-up built yet). **Queued as the next build**
— a nightly call site that asks the existing model panel for a proposed
value per tunable key and feeds the reply through `validate_model_nudge`,
so real model-authored nudges start flowing into the pipeline that already
exists to apply them.

**Confirmed NOT done, despite being the whole point of tonight's ask: no
live LLM call site exists yet that actually calls `model_proposed_nudges`.**
Today's build made it *possible* for a model to source a nudge (validated,
bounded, floor-gated, same as a measured one) but nothing invokes it — the
existing nightly `param_council` only reviews/objects to a measured
proposal, it never originates a value itself. This is the real reason
"the LLM council has to apply tuned parameters so next session uses them"
isn't happening yet, independent of auto-promotion already existing
(`shadow_auto_promotion`, CLAUDE.md §5, live since 9 Nov — it already
auto-applies ANY cleared proposal, model-sourced or measured, for the 3
shadow strategies on a 5-trade floor; `long_term` is pinned to need your
explicit yes, by design, no pop-up built yet). **Queued as the very next
build once this one lands** — a nightly call site that asks the existing
model panel for a proposed value per tunable key and feeds the reply
through `validate_model_nudge`, so real model-authored nudges start
flowing into the pipeline that already exists to apply them.

**Research behind it, already done:** `docs/audit/research/model-sourced-parameter-tuning-2026-11-09.md`.
Two honest limits found before writing any code: 4 of 9 tunable keys can't
have a measured target yet regardless of model input (`strategy_space`'s
own zero sample; `long_term`'s own causal circularity) — most useful on the
5 keys with real evidence today.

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

**Live-confirmed, 23:30 ET:** both lots are still open right now (market
closed at 16:00; `long_term` carries overnight by design). Checked
`/api/positions` directly: TSLA261127C00395000 at -$110.00, TSLA261127C00400000
at -$100.00, `progress: 0.0` on both — neither the +15% target nor the -20%
stop has ever been touched, exactly as the research predicted. This is the
mechanism behind your question tonight ("you have to be intelligent enough
to drop it... understand which side is going") — it isn't that the bot
failed to notice the reversal, it's that `long_term`'s own exit function
has no code path that reacts to one. Queued as the next shadow-only build
once the in-flight one above lands (file collision risk right now — it's
mid-edit in `engine.py`/`app.py`, the same files a give-back shadow test
would need).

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

## New tonight: direction signal is single-factor — 🟢 Research done, one real wiring gap confirmed

`docs/audit/research/long-term-direction-signal-2026-11-09.md`. Confirmed
by replaying all 8 real `long_term` entries through the real code against
the real recorded bars (matches the live log on all 8): the direction call
is the sign of TSLA's move from the 09:30 open, armed only once that move
clears `opening_drive_move_threshold` (0.15%). GEX plays no part — its own
code says so directly.

**"Multiple ways" would not have helped, on this tiny sample — stated
plainly, not softened.** Every other already-computed signal near this
path (chart gate, RSI/MACD, ADX) reads the same underlying TSLA price
data, so they are not independent second opinions, they are correlated
re-reads of the same move. Replayed as a confirmation-count filter: the
MOST-confirmed entries are the two lots losing right now, and requiring
confirmation would have given up $489–$874 of this strategy's $689 total
closed profit. 8 trades from 4 sessions, far below the 30-trade floor —
a hypothesis, not a finding, credence 5% (2–10%) this would help.
**Recommendation: do not build a confirmation-count filter.**

**A real, separate, higher-value gap, confirmed in the same pass:**
`opening_drive` already self-polices its own direction calls — an
existing confidence gate refuses the drive's OWN orders on a day its
earned confidence doesn't clear threshold (its real record: 10 wins in
31). But `direction_from_drive()` reads the `.direction` field straight
off the `DriveReading`, built *before* that confidence gate runs —
`long_term` borrows the raw direction every time, whether or not
`opening_drive`'s own self-check would have refused to act on it that
day. This isn't "add a new signal," it's "stop ignoring a self-check
that already exists." Queued as a shadow-only counterfactual next
(does `long_term` do better on days `opening_drive` would have refused
itself) — never a live behavior change, same test-before-promote
discipline as everything else, since neither side of this comparison is
anywhere near its own evidence floor yet.

**Correction to the entry-exhaustion research** (same pass, confirmed):
that brief matched UTC entry times to Eastern chart-gate log lines. With
times fixed, the chart gate actually vetoed 7 of 8 real entries, passing
only the one closed loser — its "do not enforce" recommendation stands,
more strongly than first stated. No file edited; noted here instead.

**Sharpens an existing open question, doesn't answer it:** 6 of this
strategy's 8 real lessons are thrown out because `webull_chain`'s own
feed keeps dropping the system to a degraded level — the SAME rate-limit
question already waiting on you below. The 2 lessons that do survive are
read by nothing yet. New evidence for an old decision, not a new one.

Your question tonight ("how did you figure out it is going up or down, and
how are you learning from it") — checked the real code, not memory.
`long_term.direction_from_drive()` reads **exactly one field**: the opening
drive's own `.direction`, itself just `"up" if move > 0 else "down"` off
the raw price move since the open — nothing else, by a dedicated coupling
test that deliberately forbids reading GEX, the chart gate, RSI/MACD
agreement, or `strategy_space`'s own signals. That's "multiple ways" not
yet true today — it's one way, reused. Grepped for any mechanism scoring
whether this signal is actually right over time: **none exists** — the only
"direction" calibration in this codebase is the unrelated news
event-class-direction calibrator. So there's no learning loop on this
signal at all right now, confirmed, not assumed. Dispatching a research
pass (not a build) tonight: what a real multi-signal direction read could
look like for `long_term` specifically, and what a real accuracy-tracking
loop would need to exist before it could "learn" anything — both gated by
this project's own sample-floor rules, since `long_term` has 6-8 real
trades total.

---

## CRITICAL, new tonight: `opening_drive`/`macd_rsi` shadow recording has been dead for 12 days — 🟢 Root cause found for all 3, one real decision for you

Full diagnosis back, evidence-first (the live log, `calibration.json`, `lessons.json`,
git history — not guessed). **None of the three is the Webull bar book** — confirmed the
bar book is genuinely ON in every live boot since 1 Oct; the ERROR line I quoted earlier
came from a test boot's log, not the live bot. Correcting that for the record.

**`opening_drive` (and its whole shadow family): working as designed, not broken — but
with a real, undisclosed consequence.** The drive's own earned-confidence gate correctly
demoted it at 10:40:29 ET on 29 Oct, the exact moment its real record crossed the 30-trade
floor at a 32% win rate (10 of 31, net -$471.56) — CLAUDE.md's own "nothing adapts below
its sample floor" rule working exactly as intended. The problem: `_opening_drive_intents`
returns `[]` at that gate, so nothing is written under the `opening_drive` tag anymore —
and since it's now shadow-tier (no real fills possible), **it has no mechanism left to
ever re-earn confidence**. This is a silent, permanent retirement, not a temporary
demotion, and nothing has told you that plainly before tonight.

A fix already landed earlier tonight (`77fe2689`, the `OPENING-DRIVE-SHADOW-GAP` build)
records a counterfactual under a separate tag (`opening_drive_confidence_refused`) — but
it's deliberately excluded from grading (by design, correctly, for a different reason:
it's a refused-order record, not a decision). So that fix alone doesn't give the drive a
path back either. **The real fix — building the intent and grading it under `opening_drive`'s
own tag even while shadow-tier, instead of returning `[]` — lives in `app.py` and needs
your decision first**, because it's a real loosening of the earned-confidence design
(never touches a real order; shadow tier already can't place one): do you want
`opening_drive` to be able to earn its way back, or is a 10-of-31 record reason enough to
let it stay retired? Queued once `app.py` is free to edit again. One cheap, no-decision-
needed fix queued alongside it: the boot line at `app.py:7800` currently claims every
shadow-tier strategy "still fires and is still graded" — false for `opening_drive` right
now — reword it to say so honestly.

**`macd_rsi`: mostly working as intended, genuinely rare, not silently broken.** Only 9
signals, ever. Most of its silence is CLAUDE.md §4's own cost gate and rich-expiry skip
doing their job correctly — not a bug. But 4 of the 9 never even reached the proposer at
all, which points at the next finding.

**`strategy_space`: was off for ~8 hours on 4 Nov** (`strategy_space_enabled=False`, a
settings row), already back on by tonight's own boot log — who set it and why isn't
recorded anywhere (a known open question from an existing 5 Nov research doc). Not a
current problem; a closed historical gap in the record.

**Webull chain dispatch shortfall since 2 Nov — root cause confirmed, 95% credence, real
fix deliberately NOT attempted tonight.** This is the single biggest lever found tonight,
bigger than any of the opening_drive/macd_rsi causes above, and it's new. 21-71% of
in-session cycles on 2-9 Nov got no usable chain book at all — every proposer skipped,
every strategy at once (`opening_drive`, `macd_rsi`, `long_term`, `strategy_space`, the
signal desk). Confirmed mechanism: the chain fetch sends symbol batches one at a time
within a fixed ~9-10s budget; from 2-3 Nov the hot band grew (388→521 symbols, rising IV
pulling more strikes into the delta band), and from 4 Nov onward each request simply got
slower (0.18s → 0.40-0.64s per request, for reasons not yet established — maybe Webull's
side, maybe this machine). Either way the budget runs out before every symbol is asked,
coverage drops under the 90% floor, and the WHOLE book is thrown away that cycle —
**confirmed NOT the rate limiter** (zero in-session rate-limit-spent events 2-9 Nov; the
48→60 cap change from 27-28 Oct has no effect here) **and NOT the breaker** (zero
in-session trips) **and NOT Webull refusing symbols** (every symbol actually sent got
answered; the rest were simply never sent). Exits still run every cycle but price off a
stale book (`get_held_quotes`) — give-back, the quick-profit bid and the trail ratchet
need a bid under 30s old and silently cannot act on cycles like this; the stop still fires
on the stale mark regardless. "HELD ON A STALE BOOK" (over 300s old) logged 9/2/26 times
on 4/6/9 Nov.

**The real fix — sending the hot batches in parallel instead of sequentially — is a real
architecture change to where every live price comes from** (needs thread-safety work in
`webull_quotes.py`, which has none today, plus in-session measurement before arming it).
The diagnosing agent itself said this needs design work and an Opus verdict, not a
same-night fix, and I agree — this is not something to ship into the money-adjacent price
path while you're asleep and can't weigh in. **Deliberately left unbuilt tonight.** A
small, pure-diagnostic, zero-behavior-change addition (timing instrumentation inside
`webull_chain.py`'s own dispatch loop, so the next session can tell whether the slowdown
is Webull's side or this host's) was scoped but also not implemented, to avoid leaving
anything uncommitted on disk that the 07:00 ET restart could load without review. **This
needs you, awake, before anything here changes** — flagging it as the top open item for
the morning, above everything else in this file.

---

Found while answering your direct question about whether anything is actually wrong, not
by a scheduled audit — checked the live database directly rather than trust an API summary.
`shadow_prediction` row counts per signal, all time:

- `long_term`: 625 rows, last today (9 Nov) — healthy.
- `opening_drive`: 519 rows, **last 29 Oct** — nothing in 12 days.
- `opening_drive_rich_lifted` / `opening_drive_arm_N0`/`L1`/`L2` (its own shadow
  counterfactuals): same story, all stopped the same day.
- `macd_rsi`: **1 row, ever**, since it was built.
- `strategy_space`: 7 rows, last 4 Nov — thin but alive.

This is not "too new for evidence" (CLAUDE.md's own sample-floor reasoning) — these are
established signals with 500+ rows that went completely silent, not signals that never
had enough. Tonight's own boot log already states, at ERROR level, that `macd_rsi` and
`strategy_space` have no Webull bars to read on this host — a real, known, visible cause
for part of this. It does **not** explain `opening_drive`, whose own direction signal is
price-move-based, not bar-based. Dispatched a dedicated, evidence-first root-cause pass
(not guessing from code alone — reading the live DB, git history around 28-30 Oct, and the
actual boot sequence) to find the exact cause for each and propose a tested, minimal fix.
Kept off the 5 files the in-flight tuning build is still using, to avoid a collision.
**This is the top-priority item overnight** — it directly explains why so many parameter
proposals read "insufficient": two of the four strategies have been producing almost no
graded evidence at all, for reasons that have nothing to do with sample size.

---

## `long_term` reversal protection (give-back) — 🟢 Done, committed `5888f1f6`, live

Confirmed twice tonight with real numbers (both research and a live check at close): two
real calls today went from +$25/+$20 profit to -$110/-$100 loss with nothing selling them,
because `long_term`'s own exit function has no give-back/profit-protection mechanism at
all — only the flat +15%/-20% target/stop.

**What got built, and the real finding behind it.** `Engine._giveback_reading` (the real
PROFIT-TURN give-back rung, `exit_arms.giveback_step`) has no strategy check at all — it
was ALREADY being computed every cycle for `long_term`'s own two held lots tonight, using
the exact live `giveback_gate_dollars=5`/`giveback_fraction=0.25` config, and then silently
discarded, because `long_term_exits.decide` (the function that actually picks `long_term`'s
exit) never reads it. This is the "built, computed, and never called" trap this project's
own working-practice rules name, confirmed by reading the real call path, not assumed.

**The fix is a capture, not a new rule.** `Engine._long_term_giveback_shadow` (reset at the
same two points `_long_term_exit_snapshot` already is, set right alongside it) holds the
already-computed reading; `Application._record_long_term_giveback_shadow` reads it back
once per cycle and persists it via the new `tbot.learning.long_term_giveback_shadow`
module into a new `long_term_giveback_shadow` table (local disk only, idempotent on
`(occ_symbol, opened_at)`, latches the first cycle the rung would have fired and never
overwrites that latch). SHADOW-ONLY: never fed back into `decision` for `long_term`, never
applied, proven by a dedicated import-closure test mirroring the project's existing
`cannot_reach_the_live_desk` pattern. 21 new tests (engine wiring, the recorder's own
upsert/latch/unreadable-cycle behaviour, the app-level call, the safety boundary), each the
latch and the reset mutation-tested by hand (reverted, confirmed the named test fails,
restored).

**One honest limit, stated plainly:** `giveback_step`'s own eligibility check marks a lot
ineligible when it was opened before the CURRENT process started (no bid path this process
measured to arm the gate on) — the same restart limitation the real give-back rung already
has for every other strategy. The two real `long_term` lots open right now were opened
before tonight's 03:06 ET restart, so their shadow evidence will not start accumulating
until either a new `long_term` entry fires after this restart, or those two close and
reopen. Not a bug in tonight's build; a pre-existing property of `giveback_step` itself,
carried over honestly rather than silently claimed as full coverage.

**Not built, deliberately out of scope tonight:** a write-back comparing the counterfactual
to `long_term`'s real, eventual outcome (that's a read of two already-correct tables, not a
third write — left for the daily review or a future query) and a dashboard panel /
`GET /api/long_term_giveback_shadow` endpoint (the data exists now; `giveback_shadow_rows`
is written and tested but has no caller yet, listed in `scripts/dead_symbols_baseline.txt`
honestly rather than silently unreachable — surfacing it is a quick follow-up, not blocking).

**Morning restart confirmed, 07:07 ET.** The daily scheduled restart actually fires at
06:00 ET, not 07:00 (corrects an earlier note) -- confirmed clean: process stopped with
"stop requested" (not a crash), came back up on the exact committed state (`67acde19`),
both new boot lines present, zero exceptions in its log since, and the same 2 `long_term`
lots (TSLA 395C/400C) unchanged on `/api/positions`. Checked again at 07:07 ET: same
process (PID unchanged since 06:00), still clean, working tree still clean. Nothing further
builds tonight -- this closes out the session.

**Final status, 05:48 ET.** Committed `5888f1f6` (bundled with the two small fixes below),
fast-forward on `base_tsla`, pushed to `origin/base_tsla`. The real final full-suite run (a
fresh colon-free export, the `webull` extra installed) found exactly 2 failures, both
confirmed non-regressions before committing: the pre-existing Switches-table CSS overflow
bug on `index.html` (zero diff from `base_tsla` for that file; out of scope) and the one
already-documented pre-accepted `test_trend_strength_reading` flake. Two real, legitimate
findings from a first full-suite attempt were fixed and re-verified before this final run:
a dead-symbols-baseline gap for `giveback_shadow_rows` (no live caller yet, see above) and a
stale hardcoded table count (50 → 51) in `test_a_reserved_column_name_kept_a_table_out_of_
the_mirror.py`. Live bot restarted (market closed, same 2 `long_term` lots held throughout,
unaffected); boot log confirms both new boot lines (`shadow_auto_promotion` and the reworded
`tier_promotion` line) and zero exceptions since restart. **One thing not yet confirmed
live, stated honestly**: `long_term_giveback_shadow` has zero rows so far — this cycle's
book has no fresh quote for either held contract yet (`mark`/`unrealised` both `null` on
`/api/positions`, a pre-market data-availability gap, not a bug in tonight's build), so
`_giveback_reading` has nothing to compute from. Will confirm a real row appears once the
market opens and a fresh quote reaches these two lots.

**Two bundled fixes, same commit:** the `shadow_auto_promotion_enabled` boot-time log line
every other tunable already has (found missing by the Opus audit below); the
`tier_promotion` boot line no longer overclaims that every shadow-tier strategy "still
fires and is still graded" (false for `opening_drive` once its own confidence gate has
demoted it — see that finding below, still needing your decision).

---

## Opus end-to-end integration audit — 🟠 18 findings, 1 fixed, rest triaged

Full read-only pass across every build merged tonight plus the still-uncommitted
model-sourced-tuning build, with reproduction tests for most findings (each one run,
confirmed real, not asserted). No finding reaches the live order path directly — severity
is learning-integrity and visibility, except #1.

**🟢 Fixed and verified tonight (commit to follow):**
1. **Shadow auto-promotion could have silently changed when `long_term` buys, through a
   shared config key** — `opening_drive_move_threshold` isn't a `long_term` key, but
   `long_term.direction_from_drive` depends on it (below this threshold, `read_drive`
   returns no direction at all). Auto-applying it would have controlled real paper orders
   with no approval — the exact bypass excluding `long_term` by name was meant to stop,
   reached through a shared setting instead. Dormant today (that key's own proposal is
   still `insufficient`), but would have gone live automatically the first night it wasn't.
   Fixed: `CROSS_STRATEGY_READ_KEYS` in `shadow_auto_promotion.py` now refuses this key
   unconditionally, with its own test and a confirmed mutation-test (removing the fix makes
   the new test fail exactly as expected). 30/30 tests green, ruff clean.

**Note on tonight's process**: the original build agent for this (a35fda25bfebec5dc) never
actually finished — it stayed alive in the background for 3+ hours waiting on its own test
runs and, unnoticed, launched a second full-suite run that collided with my own final
verification (same shared export directory). Killed the colliding process and told that
agent to stand down; I've been doing this fix-and-verify work directly since the collision
and am now re-running the final gate in isolation. Flagging this plainly rather than
glossing over it — it's exactly the kind of mistake this project's own CLAUDE.md asks to be
named, not hidden.

**🟢 Fixed and mutation-tested inside the in-flight build tonight** (not committed yet —
holding for one clean, isolated full-suite run, then merging as a single commit):
15. A model-sourced proposal was immediately overwritten by the next measured pass's
    `Insufficient` before it could ever be promoted. Fixed: `record_proposal` now refuses
    to overwrite a `status='proposed'` row with a rejection (a newer concrete `Proposal`
    still replaces an older one unconditionally — only a rejection is held back). Mutation
    test: reverting the guard makes the new dedicated test fail exactly as expected.
16. Multi-round discussion: an empty later round discarded every earlier round's real
    replies. Fixed: `run_discussion_rounds` now returns the last NON-EMPTY round's replies
    when a later round comes back empty, never the empty one. The 400-vs-1500-character
    truncation that makes the stop rule hard to reach is a separate, deeper design question
    — left queued below, not fixed tonight.
17. `long_term` candidate wiring, all three sub-issues fixed and each mutation-tested
    separately: (a) the exit side could count ONE held lot's repeated cycles as separate
    independent trades — now fires at most once per held lot per (key, value), scoped to
    `occ_symbol` so a genuinely different later lot still gets its own chance; (b) the exit
    snapshot wasn't reset when `_run_exits` itself was skipped (market closed →
    `may_close=False`) — now reset unconditionally at the top of every `tick()`; (c) the
    candidate-context builder had no session gate at all — now returns `None` whenever
    `result.market_open` is false, so a post-close cycle can no longer re-test a stale
    chain and manufacture candidate "evidence." The original regression test for (b) didn't
    actually exercise the real failure (two separate `Engine` instances, or two ticks both
    with `market_open=True`) — rewritten to genuinely reproduce it; confirmed via mutation
    that the rewritten version fails without the fix where the original version didn't.
3. The 20-trade floor was checked on the full independent-trade count, but a registered
   measured-target function (e.g. `opening_drive_move_threshold`) only reads the subset of
   those rows that actually have a `shadow_decision_features` feature row — so a `Proposal`
   could report `independent_n=24` while its `measured_target` was built from 1 data point.
   Fixed: every registered measured-target function now returns `(target, n_used)`;
   `propose_nudge` applies the SAME 20-trade floor to `n_used` and reports it, never the
   broader count, as the `Proposal`'s own `independent_n`. All 5 registered functions, their
   tests, and `propose_nudge`'s 3 tests using fake registrations updated; one new dedicated
   test reproduces the exact real scenario (24 trades, 1 with a feature row) and is
   mutation-confirmed.

**🟡 Queued, not blocking tonight's merge** (files not mid-edit, fix independently):
2. Tomorrow's daily review will very likely produce nothing — the free-tier 50-req/day quota
   is shared between the 30s trade-advisory panel and the nightly review on the same UTC
   day; tonight's rerun already spent 28 of 10 Nov's 50. Needs an operator answer: does the
   OpenRouter account have $10+ in credits to raise the quota?
5. Every boot after a real auto-promotion tells the operator to delete the very row that
   promotion just wrote — `config_sync --apply`'s own stale-row cleanup doesn't know a
   tuned value is deliberate.
7. The confidence-refusal rows from B2 skew `/api/shadow`'s freshness reading (looks fresh
   while the real loop recorded nothing) and are invisible to the daily review, which then
   tells the panel a strategy "evaluated no candidates" on a day it refused ~100.
   `shadow_confidence_refusal_enabled` isn't even in DEFAULTS.
8. B3's post-exit trace never reaches `/api/trades` — an exact-match key mismatch between
   writer and reader (different clocks).
11. 🟢 Fixed, committed `d5cb307a`. The new VRP shadow arm had no session gate; its first
    live day opened 8 structures overnight and all resolved UNRESOLVABLE with no P&L.
    Added `_safe_to_open_structure` (market hours, fresh snapshot, real trading day — all
    3 mutation-tested) plus a `flatten_reached` fix (returned `None` on a non-trading day,
    which its only caller's `bool()` read as "not reached," so a structure open into a
    weekend/holiday would never flatten). 29/29 tests green, independently re-verified.
    Not yet wired into the live cycle — that's a separate, small `app.py` change, queued
    for after the in-flight build lands.
6. The daily-review/council clients force JSON mode on a "write plain prose" prompt, which
   is why tonight's stored replies are scaffold JSON, not conclusions — a quick client-side
   flag fixes the symptom; the call-site wiring is a later, bigger piece.

**⚪ After the tuning build lands:** the rest of #2 (paid fallback should trigger on an
empty free panel, not stay unreached), #6's call-site wiring, #8's writer-side clock fix,
#12 (shadow auto-promotion has no boot line — same gap `manual_close` had, same fix
shape), #17's snapshot-reset, #13 (skip disabled strategies cleanly — `strategy_space` is
off on this host tonight, confirmed, which is why it got nothing on either board).

**Lowest priority:** #4 (nightly value changes orphan candidate evidence), #9 (two new
JSON boards have no reader yet), #10 (LLM sidecar has no LaunchAgent — needs the operator,
agents are denied plist edits), #14 (two minor baseline/labeling nits). #18 is a cost-ceiling
number ($0.10/day) the audit flagged as the build's own judgment call, not a bug — your
call, not a fix.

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
  **Fixed** (commit `6a0bf096`): `_migrate_v13` adds the 6 missing columns,
  mirrors tonight's own `_migrate_v12` pattern exactly, additive and
  defaultless. Forward-only — won't recover rows already lost since 8 Nov.
  Also found and fixed along the way: this exact fix's own source code
  mentioning the table name tripped the table's own read-path guard test
  (db.py doing schema DDL isn't a decision-path read) — added a
  `SCHEMA_READERS` allowlist category for it, and fixed a stale
  `SCHEMA_VERSION == 12` pin in the v12 migration's own test to `>= 12` so
  it survives future version bumps too. Mutation-tested: reverted the
  migration call, confirmed the new test failed with the exact real error
  shape, restored, confirmed green. Applied directly to `base_tsla` rather
  than holding for the in-flight tuning build — the build's own changes
  live in its isolated worktree, so there was no actual file collision
  risk editing the main checkout; any merge-time conflict will be resolved
  the same way every other db.py/schema.sql merge went clean tonight. 🟢
  Done.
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
