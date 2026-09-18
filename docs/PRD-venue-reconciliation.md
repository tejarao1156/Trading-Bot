# PRD — the book, the venue, and the three gaps between them

The operator compared Webull's account screen with the dashboard and asked
whether they align. They mostly do, and the places they do not are real.

**The headline finding first: the book does NOT diverge from the venue.**
Reconciled against Webull's own order export, 2026-09-18:

    venue filled orders          24     net cash  +$170.00
    bot fills tagged 'webull'    24     net cash  +$170.00
    difference                                      $0.00
    at the venue, missing from the book:  0
    in the book, absent from the venue:   0

Every fill is accounted for, at the same price, in the same direction. The
async-fill risk the adapter warns about -- "an order this process sent and then
lost track of" -- did not bite: the 11:33:51 order that logged *"was sent and
its outcome is unknown"* filled at 12:52:10 and **is** in the book.

I had reported a $63.55 discrepancy before doing this reconciliation. That was
wrong, and the reason it looked wrong is gap 1.

---

## Gap 1 — the headline P&L blends a simulator with a real venue

    simulator fills   2   net  -$65.00      (2026-09-14, before the venue was live)
    webull    fills  24   net +$170.00
    UI headline           net +$105.00      <- the sum of the two

CLAUDE.md, learning integrity: **"Data provenance travels with every result and
tiers are never blended."** The rule exists because a simulator is its own
counterparty and its wins are not evidence about a market. The headline number
violates it directly, and it is exactly why Webull (+$168.55) and the dashboard
(+$105.00) look irreconcilable to someone holding both screens.

This is the same defect class that was fixed in `calibrate` three times this
week -- the calibrator sets untiered reflections aside precisely so this cannot
happen to a *learned* number. It was never applied to the *displayed* one.

**Fix.** `/api/account` reports realised P&L per venue, and the page shows the
venue figure as the headline with the simulator's carried separately and
labelled. The blended total is not shown at all: there is no question to which
"a simulator loss plus a real gain" is the answer.

**Upstream:** `fill.venue` (populated correctly on every row -- verified).
**Downstream:** `/api/account`, the header chips, `/api/pnl`.
**Breaks if:** a fill is ever written without a venue. `load_fills` reads NULL as
"unknown provenance", which must render as its own tier and never fold into
either.

---

## Gap 2 — the fee model understates the venue by 33%

    bot charged on webull fills   $0.9699
    venue actually charged        $1.45   ($170.00 gross - $168.55 net)
    understated by                $0.4801   = 33%

Small in dollars and not small in principle: every break-even, every R6 cost
gate and every `_hit_rate_needed` ranking is computed from this figure. A fee
model 33% light makes every contract look slightly more affordable than it is,
in the same direction as the break-even bug fixed earlier today.

**Fix.** Measure the per-contract fee from the venue's own reported net rather
than a modelled constant, and state which is in use. Until measured, the
conservative value is the larger of the two -- the same "unknown is not zero"
rule that governs an absent theta.

**Caveat, stated:** $1.45 is inferred from one account-level number across 24
fills, not read per fill. The honest first step is to *read* the venue's fee
field if one exists, and only fall back to inference if it does not.

---

## Gap 3 — 26 cancelled orders exist at the venue and nowhere in the book

The export carries **26 Cancelled rows against 24 Filled**. More than half of
every order this bot has placed was cancelled, and the book records none of them.

That is not a bookkeeping error -- a cancelled order moves no money -- but it is
a large blind spot in the only record of what the bot actually did. Reading the
cancellations:

* 2026-09-17 09:46-09:52: **seven** consecutive cancelled buys on
  `P00352500`/`P00350000` at 1.03-1.18, one a minute, before a fill at 09:53:46.
* 2026-09-15 09:47-09:53: **six** cancelled buys, then a fill at 09:54:03.
* 2026-09-15 10:51-10:58: **six** cancelled sells at 0.44-0.54, then a fill at
  0.42 -- each re-quote chasing the price down.

This is the repricing loop visible from the outside, and it says something the
book cannot: **the bot spends six to seven minutes and six to seven orders
getting filled**, and on the sell side it walks the price down while doing it.
The 10:51-11:01 sequence ended at 0.42 having started at 0.54.

**Fix.** Record every order and its terminal state, not only the fills. The
`order` table already exists. Then measure what the repricing loop costs, which
is currently unmeasurable and is plausibly larger than the fee gap above.

**Upstream:** the adapter's submit/cancel path.
**Downstream:** a new panel row; nothing that trades.

---

## What is explicitly NOT a gap

* **Webull's $1,000,168.55 against the dashboard's $1,103.95.** By design. The
  bot enforces its own $1,000 float and ignores the venue's $1M balance, because
  every risk cap is a fraction of that float. `rebuild_portfolio(conn,
  config["capital"])` is what keeps it so, and a PRD note already warns about
  "Webull's $1,000,000 balance leaking into AccountState.equity".
* **Open positions.** Venue Market Value $0.00 and Open P&L $0.00; bot `open 0`.
  Aligned.
* **The order that logged an unknown outcome.** It filled and was booked.

## Order of work

1. **Gap 1** — tier separation in the displayed P&L. Small, and it is the one
   that made two screens disagree.
2. **Gap 3** — record cancelled orders. Larger, and it is the only route to
   measuring what repricing costs.
3. **Gap 2** — fees, after checking whether the venue reports them per fill.

## Success criteria

* The dashboard never shows a number that adds a simulator result to a venue one
* Webull's net and the bot's venue-only net agree to the fee, and the fee is
  stated rather than modelled silently
* Every order placed has a terminal state in the book
* Full suite green, ruff clean, safe merge

---

# Gap 4 — "I don't see all the trades", traced to the end

Asked directly: *are there edge cases we are missing that cause this?* There
were six, not one. Four were live and are fixed; two are not defects and the
reasoning is recorded so they are not re-opened.

## The six, measured on the live book (2026-09-18)

| # | edge case | effect | status |
|---|---|---|---|
| 1 | `positions` is keyed by SYMBOL | **13 round trips shown as 8 rows** | **fixed** |
| 2 | `realised` is cumulative per contract | the surviving row carried its predecessors' P&L under its own timestamp | **fixed** |
| 3 | `not p.is_open` drops a re-entered contract | **3 finished trips invisible at once**, at 14:54 on the week's busiest day | **fixed** |
| 4 | stamped UTC while `/api/trades` stamped ET | one trade on one page four hours apart; neither column checkable against the export | **fixed** |
| 5 | `symbol.slice(-9)` hides the expiry | `260921P00355000` and `260928P00355000` render identically, and this book re-traded one strike across two expiries | **fixed** |
| 6 | the page asked for no `limit`, so it got 20 | latent: at ~8 trades/day, the same complaint returns within a week wearing a different face | **fixed** |

Number 3 is the one that answers the question as asked. The collapse alone is a
steady 13→8; the `is_open` filter is *transient*, and it is worst exactly while
the bot is busiest, so the operator looking during an active session saw fewer
trades than the operator looking after the close. Replayed against the real
fill sequence:

    14:24  7 done, 6 shown    re-entered P00352500
    14:54  8 done, 6 shown    re-entered P00355000, two hidden
    16:52 10 done, 7 shown    three hidden

## The same collapse everywhere else it appears — and why none of it is a bug

`positions.values()` is read at four sites. Traced all four before changing one:

* **`engine._opened_on` -> R16's daily trade cap.** **Safe, and safe by
  design.** An undercount here does not loosen the cap: `_observe_day` marks a
  day with inherited positions as *unmeasured* and R16 falls back to open
  exposure. Its own docstring: *"A restart therefore tightens the gate rather
  than resetting it, which is the safe direction: the alternative is a fresh
  budget every crash."* I flagged this as a possible risk gap and it is not one.
* **`portfolio.closed_at_a_loss_since` -> the re-entry cooldown.** **Correct.**
  The question is "did I just lose on this contract", and the latest close is
  the right answer to it. Keeping the newest per symbol is the intended
  semantics, not an accident of the key.
* **`portfolio.open_positions`.** **Correct.** A symbol can only be open once.
* **`lab.trades_today`.** Collapses, lab only, gates no money. Left open.

## What was verified rather than assumed

    /api/closed rows        13  ==  /api/trades count 13
    gross                   $105.00  ==  book realised_pnl  $105.00
    fees                    $1.05    ==  book fees_paid     $1.05
    equity, before/after    $1,103.95 unchanged
    orphan sells            0
    buy qty != sell qty     none
    closed_at tz            all UTC in store, all ET on the wire

Sorting is on the datetimes, not their ISO strings: Eastern offsets change at a
DST boundary (`-05:00` to `-04:00`) and comparing those as text puts an autumn
trade before a summer one — the same class of bug that resolved every signal
reading against the wrong clock last week.

Five regression tests, each named after the specific mistake, in
`tests/test_closed_trades_panel.py`. All five were confirmed to FAIL against the
old handler before the new one was kept; an Eastern-stamped fixture passed
against the broken endpoint, so the timezone test builds its fills in UTC, the
way the venue actually delivers them.

## Still open from this document

Gap 1 (tier separation in the displayed headline), Gap 2 (the fee model 33%
light), Gap 3 (26 cancelled orders recorded nowhere) are unchanged and
unstarted. Gap 4 is closed.
