"""Shadow trend/reversal evidence for `long_term`'s real lots (LONG-TERM-TREND-SHADOW,
11 Nov 2026 -- the operator's own ask: he wants the bot to understand real market flow and
sell on a reversal, even while a position is still at a net loss, not only react at a flat
-20% stop; separately and explicitly declined any automatic rebuy after such a sale).

**The gap, confirmed live.** `long_term`'s own exit function (`tbot.paper_trading.risk.long_term_exits.
decide`) has zero trend/channel logic of any kind, on either side -- confirmed by grep, no
match for `donchian`, `trend_verdict`, or `should_exit` in that file; its own module
docstring states the isolation is deliberate ("a defect here cannot reach `should_exit` and
a change to `should_exit` cannot reach here").

**What this module does NOT do: invent a new indicator.**
`tbot.risk.exits.donchian_trend_verdict` ("TR-DON(N)") -- the exact, already-tested chart-
reading exit already live for `opening_drive`/`macd_rsi`/`strategy_space` -- is already
called every cycle for `long_term`'s own lots too (`Engine._trend_verdict` has no strategy
check). Its verdict was computed and then silently thrown away for a `long_term` lot, because
`long_term_exits.decide` is the function that actually decides that lot's exit and never
reads it -- the exact "built, computed, and never called" trap this project's own working-
practice rules name, the same trap LONG-TERM-GIVEBACK-SHADOW (10 Nov 2026) already closed for
the give-back rung. This module is the missing call for the trend rung: capture the verdict
`Engine` already held this cycle (`Engine.long_term_trend_shadows()`, one per lot) and persist it as
evidence, nothing more.

**Both sides, deliberately, in one table.** The shared `should_exit` ladder fires this same
verdict ONLY in profit (`exits.py`'s own net-of-fees gate), after a measured loss-side record
of 0 wins in 6 stops on a DIFFERENT, ~1-hour-hold strategy (`docs/audit/DESIGN-exits-v2.md`
F10). That evidence does not transfer to `long_term`'s own 2-week-to-a-month horizon either
way (a reversal on a 1-minute chart means something different to a position meant to ride
weeks of trend than to one meant to be flat by 15:40 the same day) -- so this collects fresh,
`long_term`-specific evidence on both the profit and the loss side, never assuming either
sign's old conclusion carries over.

**Never applied, never will be by this module.** `long_term`'s real exit decision is computed
independently, earlier in the same cycle, by `Engine._run_exits`; this module is never in
that call path, only a reader of state a decision already made. Proven by
`tests/test_long_term_trend_shadow_cannot_reach_the_live_desk.py` (the same AST import-closure
pattern `tests/test_long_term_giveback_shadow_cannot_reach_the_live_desk.py` uses): this
module imports nothing that could place or modify an order, and nothing under
`tbot.paper_trading.risk.long_term_exits`/`tbot.paper_trading.compute.long_term`/`tbot.engine` imports this module back.
**Also explicitly out of scope**: no automatic rebuy after a reversal-sell is built anywhere
in this module or anywhere else by this change -- that is a separate, independent decision
(a brand new trade with its own risk) the operator has not asked for.

**Idempotent on a natural key** (CLAUDE.md section 6): `(occ_symbol, opened_at)`. Every cycle
overwrites the current reading (`last_fired`/`last_bar_ts`/`last_reason` -- `TrendVerdict` is
recomputed fresh from history every call, so there is no "stale, keep the old value" case the
way a bid can go stale); the FIRST cycle the rung fired WITH a sellable mark available to
price it is latched (`fired_at`/`fired_bar_ts`/`fired_mark`/`fired_in_profit`/
`counterfactual_pnl_dollars`) and never overwritten afterward, so a lot that keeps moving
after a counterfactual sale does not erase the evidence of the earlier one.

**A fired verdict with no sellable mark does not latch.** CLAUDE.md section 2: unknown is not
zero. `TrendVerdict.fired` can be `True` on a cycle with no readable mark (a stale or missing
quote); recording a counterfactual sale with a guessed or absent price would invent data this
module exists specifically not to invent. The latch waits for the first cycle that has BOTH a
fired verdict and a real `sellable` price.

**"A real price" means a bid the real ladder could sell at (F7 D2, 24 Nov 2026).** Until then the
caller passed the cycle's mark whatever its age, and 6 of the 14 latches on the ledger of 23 Nov
2026 were on a quote older than 30 s (one of 356 s: +$25 latched where the next fresh bid said
+$75). The caller now passes `Engine`'s ``fresh_bid`` -- :func:`tbot.risk.exits.fresh_printed_bid`,
the function the give-back rung and the quick-profit tier already use: ``None`` when the quote is
older than 30 s, unstamped or not a finite positive number. A verdict that fires with no fresh bid
keeps ``last_fired`` 1 and says so in ``last_reason`` (`NOT_PRICED_NOTE`); it latches on the FIRST
cycle that has a fire AND a fresh bid, not retroactively -- if the verdict has recovered by then,
nothing latches.

**What this does not measure, stated plainly rather than faked.**
`counterfactual_pnl_dollars` is the raw mark-to-mark gain
(`(fired_mark - price_paid) * 100 * quantity`), never net of the real round-trip friction this
project has separately measured at $15-46/contract -- it overstates the edge in either
direction. That is acceptable for evidence collection far below the 30-trade floor, where no
number here is a finding regardless of sign; it would not be acceptable to report as a
result. No comparison against `long_term`'s real, eventual outcome is written back here
either -- left for the daily review or a future read-only query, same as its sibling module.

**One genuine advantage over the give-back shadow's restart gap.** `donchian_trend_verdict`
needs only N bars of closed-bar history since `opened_at` -- a fact recomputed fresh from the
bar book every cycle, never a running high-water mark this process itself must have observed
first. Unlike `long_term_giveback_shadow` (whose `ArmState` marks a lot ineligible if opened
before `process_started_at`), a restart does not blind this mechanism -- see
`tests/test_engine_long_term_exit_snapshot.py::test_a_lot_opened_before_process_started_at_still_produces_a_real_trend_verdict`.
"""
from __future__ import annotations

import datetime as dt
import math
import sqlite3

from tbot.risk.exits import TrendVerdict

__all__ = ["NOT_PRICED_NOTE", "record_trend_shadow_reading", "trend_shadow_rows"]

NOT_PRICED_NOTE = " | not priced this cycle: no fresh printed bid ({why})"
"""Appended to ``last_reason`` on a cycle where the verdict fired and no fresh bid existed to price it
(F7 D2). ``why`` is "quote age N s" or "quote age unknown": the age is data, not a verdict (a quote 4 s old can
still have no usable bid), and "this cycle" keeps the note from reading as a failed latch when one already
stands. No reader parses it."""


def record_trend_shadow_reading(
    conn: sqlite3.Connection, *, occ_symbol: str, opened_at: dt.datetime, venue: str,
    price_paid: float, quantity: float, verdict: TrendVerdict, sellable: float | None,
    now: dt.datetime, quote_age_s: float | None = None,
) -> None:
    """Upsert this cycle's already-computed trend verdict for one `long_term` lot.

    ``verdict`` is never recomputed here -- it is exactly what
    :meth:`tbot.engine.Engine.long_term_trend_shadows` held this cycle, the same verdict
    :meth:`tbot.engine.Engine._trend_verdict` already produced and `long_term_exits.decide`
    never reads. ``sellable`` is the bid this cycle could have SOLD at -- the engine's
    ``fresh_bid`` (:func:`tbot.risk.exits.fresh_printed_bid`: 30 s or less, stamped, printed), or
    ``None`` when there was none -- passed in rather than recomputed, so the latch below only ever
    uses a price the real ladder could have sold at. ``quote_age_s`` is the age of the quote the
    cycle held; it is used for the ``last_reason`` note only, never for a decision.
    """
    if now.tzinfo is None:
        raise ValueError("record_trend_shadow_reading: now must be tz-aware")
    if opened_at.tzinfo is None:
        raise ValueError("record_trend_shadow_reading: opened_at must be tz-aware")

    fired_now = bool(verdict.fired) and sellable is not None
    reason = verdict.reason
    if verdict.fired and sellable is None:
        # Fired, but there is no bid the real ladder could sell at: no latch (unknown is not a price),
        # and the row says so, with no new column. Rewritten every cycle, so the note never piles up.
        known = quote_age_s is not None and math.isfinite(quote_age_s) and quote_age_s >= 0.0
        reason = f"{verdict.reason}" + NOT_PRICED_NOTE.format(
            why=f"quote age {quote_age_s:.0f} s" if known else "quote age unknown")
    fired_at = now.isoformat() if fired_now else None
    fired_bar_ts = verdict.bar_ts.isoformat() if (fired_now and verdict.bar_ts is not None) \
        else None
    fired_mark = sellable if fired_now else None
    fired_in_profit = (1 if sellable > price_paid else 0) if fired_now else None
    counterfactual_pnl = (
        round((sellable - price_paid) * 100.0 * quantity, 2) if fired_now else None)

    conn.execute(
        """
        INSERT INTO long_term_trend_shadow
            (occ_symbol, opened_at, venue, price_paid, quantity, first_seen_at, last_seen_at,
             last_fired, last_bar_ts, last_reason, fired_at, fired_bar_ts, fired_mark,
             fired_in_profit, counterfactual_pnl_dollars)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT (occ_symbol, opened_at) DO UPDATE SET
            last_seen_at = excluded.last_seen_at,
            last_fired = excluded.last_fired,
            last_bar_ts = excluded.last_bar_ts,
            last_reason = excluded.last_reason,
            fired_at = COALESCE(long_term_trend_shadow.fired_at, excluded.fired_at),
            fired_bar_ts = COALESCE(long_term_trend_shadow.fired_bar_ts, excluded.fired_bar_ts),
            fired_mark = COALESCE(long_term_trend_shadow.fired_mark, excluded.fired_mark),
            fired_in_profit = COALESCE(
                long_term_trend_shadow.fired_in_profit, excluded.fired_in_profit),
            counterfactual_pnl_dollars = COALESCE(
                long_term_trend_shadow.counterfactual_pnl_dollars,
                excluded.counterfactual_pnl_dollars)
        """,
        (occ_symbol, opened_at.isoformat(), venue, price_paid, quantity,
         now.isoformat(), now.isoformat(), 1 if verdict.fired else 0,
         verdict.bar_ts.isoformat() if verdict.bar_ts is not None else None, reason,
         fired_at, fired_bar_ts, fired_mark, fired_in_profit, counterfactual_pnl))
    conn.commit()


def trend_shadow_rows(conn: sqlite3.Connection) -> list[dict[str, object]]:
    """Every lot's current shadow row, most recently seen first. Read-only; for
    ``GET /api/long_term_trend_shadow`` and the dashboard panel of the same name."""
    rows = conn.execute(
        "SELECT occ_symbol, opened_at, venue, price_paid, quantity, first_seen_at, "
        "last_seen_at, last_fired, last_bar_ts, last_reason, fired_at, fired_bar_ts, "
        "fired_mark, fired_in_profit, counterfactual_pnl_dollars FROM long_term_trend_shadow "
        "ORDER BY last_seen_at DESC").fetchall()
    return [dict(row) for row in rows]
