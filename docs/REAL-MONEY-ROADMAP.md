# Plan for moving from paper to real money — 28 Oct 2026

## What's actually being tried right now, and where each one stands

The bot is not one strategy — it's several, running side by side, each
graded **separately** at the horizon it would actually be held for (not a
quick 5-minute read; see `docs/audit/SESSION-STATUS-2026-10-28-tejarao.md`
for why the two are kept apart). Live, right now:

| Strategy | Independent hold-horizon observations | Floor | Result so far |
|---|---|---|---|
| `opening_drive` | 29 | 30 | **1 away** — still "insufficient," net -$443.32 on 47 lots |
| `mean_reversion` | 1 | 30 | Far short — only real data point so far: +$228.67 on 4 lots, 18 Sep, never repeated |
| `macd_rsi` | 1 | 30 | Just started (merged two nights ago); one trade so far, +$5.88 |
| `long_term` (multi-week) | 0 | 30 | Merged last night; has not fired a single trade yet |

No strategy here has enough evidence to be judged yet. `opening_drive` is
closest, and its own hold-horizon number is still negative.

## The actual plan, staged — not "wait 10 days and switch"

**Stage 1 — paper, per strategy, not per bot.** Each strategy above keeps
accumulating its own hold-horizon record independently. A strategy is
considered only once *it*, specifically, clears every check in
`docs/REAL-MONEY-READINESS.md` — not because the bot overall had a good
week. Trying several things at once is useful here precisely because it
means several independent chances to find one that actually clears the bar,
rather than betting everything on one design.

**Stage 2 — one strategy, real money, minimum size.** The first strategy to
clear Stage 1 moves to a real IBKR account (already recognised in the code
as a real-money venue — `REAL_MONEY_VENUES` in `config.py` — so this is a
scoped engineering task, not a redesign) at the smallest size the broker
allows.

**Alternative considered, 28 Oct 2026: Webull itself, instead of IBKR, as
the first real-money venue.** Operator asked specifically about this. The
data side needs no new code — the bot already reads Webull's production
market-data entitlement, confirmed real-time (4-6s age), all day. Only the
*order-execution* side is missing: Webull is deliberately excluded from
`REAL_MONEY_VENUES` today (`config.py`'s own comment: "a venue belongs in
this table the moment a fill on it can lose real money"), and order
submission currently points at the sandbox host
(`api.sandbox.webull.com`). Making Webull itself the real-money venue would
need: live (non-sandbox) Webull brokerage credentials, the order path
re-pointed at `api.webull.com`, and Webull added into the same real-money
gating architecture (tightened, pinned ceilings, enforced by test) every
other venue gets. That is a narrower adapter task than IBKR specifically
because the data-reading half already exists — but it is gated on the
exact same evidence bar as the IBKR path; nothing here skips Stage 1.

**The IBKR broker adapter itself is not built until Stage 2 actually
triggers.** Operator's own words: "whenever you're going to real money, then
we'll think about adding adapters." No strategy has cleared Stage 1 yet
(`opening_drive` is closest, at 29 of 30 observations, still losing money on
that record), so this is explicitly **not** part of tonight's or any
near-term post-market-close work. It only starts once a strategy's own
evidence clears the bar in `docs/REAL-MONEY-READINESS.md` *and* the operator
separately decides to proceed — two conditions, not one. Every other strategy stays on paper. This is not symbolic caution:
the code already enforces tighter, separately-pinned ceilings for any
real-money venue (position size, trade count, strategy fire rate) that
paper-mode settings cannot override, so Stage 2 inherits a stricter risk
posture automatically, by construction.

**Stage 3 — real-money track record, then incremental size.** Only after
Stage 2 itself produces its own 30+ trade record that clears the same bar
(a fresh measurement — paper performance does not transfer, since
execution, fills, and fees differ for real) does size increase, and only in
small, deliberate steps (one contract to two, not a jump), each a separate
decision with its own evidence, the same way every dial in this project's
history has required its own dated justification rather than a blanket
"it's working, do more."

**Stage 4 — repeat per strategy.** Each of the other strategies follows the
same staged path independently, on its own schedule, whenever its own
evidence clears the bar — never promoted as a group because one of them
succeeded.

## What does not change, regardless of outcome

- The sample floor (30 independent observations) and the "most recent
  window must not be worse than average" check never get waived to move
  faster.
- A real-money venue's risk ceilings stay separately pinned, in code,
  enforced by test — not something a config row or a good month can loosen.
- Every stage transition gets written up with its evidence first (same
  discipline as this project's existing dated CLAUDE.md overrides), not
  decided verbally and applied retroactively.

## Honest summary

Right now: four strategies in flight, zero with enough evidence to judge,
the one closest to enough evidence (`opening_drive`) currently losing money
on its own hold-horizon record. The plan above is the path from here to a
real-money decision — it is not a timeline, because the gate is evidence,
not days elapsed.
