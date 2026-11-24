"""Shadow give-back evidence for `long_term`'s real lots (LONG-TERM-GIVEBACK-SHADOW,
10 Nov 2026 -- the operator's own repeated ask: "I did not able to identify the
reversals and everything... need to fix that").

**The gap, confirmed live.** `long_term`'s own exit function (`tbot.paper_trading.risk.long_term_exits.
decide`) has no give-back / profit-protection rung at all -- only the flat +15% target and
-20% stop. `docs/audit/research/long-term-reversal-protection-2026-11-09.md` replayed this
directly: two real calls on 9 Nov 2026 peaked at +$40/+$35 then closed the session at
-$110/-$100 with nothing selling them, a real $255 swing. The research recommended a
SHADOW TEST first, not enforcement: only 5-8 real `long_term` trades exist ever, far below
CLAUDE.md section 5's 30-trade floor, and a give-back rule reacts to single-day noise, which
may sit in tension with this strategy's own "2 weeks to a month, minimise short-term" design
intent.

**What this module does NOT do: invent a new rule.** `tbot.risk.exit_arms.giveback_step` --
the exact, proven PROFIT-TURN give-back rung already live for `opening_drive`/`macd_rsi`/
`strategy_space` -- is already called every cycle for `long_term`'s own lots too
(`Engine._giveback_reading` carries no strategy check; `giveback_enabled` is a
position-generic switch, True by default on paper). Its reading was computed and then
silently thrown away for a `long_term` lot, because `long_term_exits.decide` is the function
that actually decides that lot's exit and never reads it -- the exact "built, computed, and
never called" trap this project's own working-practice rules name. This module is the
missing call: capture the reading `Engine` already held this cycle
(`Engine.long_term_giveback_shadows()`, one per lot) and persist it as evidence, nothing more.

**Never applied, never will be by this module.** `long_term`'s real exit decision is
computed independently, earlier in the same cycle, by `Engine._run_exits`; this module is
never in that call path, only a reader of state a decision already made. Proven by
`tests/test_long_term_giveback_shadow_cannot_reach_the_live_desk.py` (the same AST
import-closure pattern `test_model_proposed_nudges_cannot_reach_the_live_desk.py` uses): this
module imports nothing that could place or modify an order, and nothing under
`tbot.paper_trading.risk.long_term_exits` imports this module back.

**Idempotent on a natural key** (CLAUDE.md section 6): `(occ_symbol, opened_at)`. Every
cycle upserts the latest `last_bid`/`peak_bid`/`armed` state; the FIRST cycle the rung would
have fired is latched (`fired_at`/`fired_bid`/`counterfactual_pnl_dollars`) and never
overwritten afterward, so a lot that keeps climbing after a counterfactual sale does not
erase the evidence of the earlier one.

**What this does not measure, stated plainly rather than faked.**
`counterfactual_pnl_dollars` is the raw bid-to-bid gain
(`(fired_bid - price_paid) * 100 * quantity`), never net of the real round-trip friction
this project has separately measured at $15-46/contract -- it overstates the edge. That is
acceptable for evidence collection far below the 30-trade floor, where no number here is a
finding regardless of sign; it would not be acceptable to report as a result. No comparison
against `long_term`'s real, eventual outcome is written back here either -- that is a read
of two already-correct tables (this one and the real trade ledger), not a third write, and
is left for the daily review or a future read-only query rather than built here, so this
module never has a reason to touch `long_term`'s real close path.
"""
from __future__ import annotations

import datetime as dt
import sqlite3

from tbot.risk.exits import GivebackReading

__all__ = ["giveback_shadow_rows", "record_giveback_shadow_reading"]


def record_giveback_shadow_reading(
    conn: sqlite3.Connection, *, occ_symbol: str, opened_at: dt.datetime, venue: str,
    price_paid: float, quantity: float, reading: GivebackReading, now: dt.datetime,
) -> None:
    """Upsert this cycle's already-computed give-back reading for one `long_term` lot.

    ``reading`` is never recomputed here -- it is exactly what
    :meth:`tbot.engine.Engine.long_term_giveback_shadows` held this cycle, the same reading
    :meth:`tbot.engine.Engine._giveback_reading` already produced and `long_term_exits.decide`
    never read. A reading with ``fired is None`` (unreadable or stale bid, or a lot opened
    before this process started) is still recorded -- CLAUDE.md section 2: unknown is not
    zero -- as ``armed`` carrying forward and ``last_bid``/``fired_at`` left at their prior
    values (a ``None`` sellable this cycle updates nothing about the peak or the latch).
    """
    if now.tzinfo is None:
        raise ValueError("record_giveback_shadow_reading: now must be tz-aware")
    if opened_at.tzinfo is None:
        raise ValueError("record_giveback_shadow_reading: opened_at must be tz-aware")

    fired_now = bool(reading.fired)
    fired_at = now.isoformat() if fired_now else None
    fired_bid = reading.bid if (fired_now and reading.bid is not None) else None
    counterfactual_pnl = (
        round((reading.bid - price_paid) * 100.0 * quantity, 2)
        if (fired_now and reading.bid is not None) else None)

    conn.execute(
        """
        INSERT INTO long_term_giveback_shadow
            (occ_symbol, opened_at, venue, price_paid, quantity, first_seen_at, last_seen_at,
             last_bid, peak_bid, armed, fired_at, fired_bid, counterfactual_pnl_dollars)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT (occ_symbol, opened_at) DO UPDATE SET
            last_seen_at = excluded.last_seen_at,
            last_bid = COALESCE(excluded.last_bid, long_term_giveback_shadow.last_bid),
            peak_bid = COALESCE(excluded.peak_bid, long_term_giveback_shadow.peak_bid),
            armed = CASE WHEN excluded.armed = 1 THEN 1 ELSE long_term_giveback_shadow.armed END,
            fired_at = COALESCE(long_term_giveback_shadow.fired_at, excluded.fired_at),
            fired_bid = COALESCE(long_term_giveback_shadow.fired_bid, excluded.fired_bid),
            counterfactual_pnl_dollars = COALESCE(
                long_term_giveback_shadow.counterfactual_pnl_dollars,
                excluded.counterfactual_pnl_dollars)
        """,
        (occ_symbol, opened_at.isoformat(), venue, price_paid, quantity,
         now.isoformat(), now.isoformat(), reading.bid, reading.peak_bid,
         1 if reading.armed else 0, fired_at, fired_bid, counterfactual_pnl))
    conn.commit()


def giveback_shadow_rows(conn: sqlite3.Connection) -> list[dict[str, object]]:
    """Every lot's current shadow row, most recently seen first. Read-only; for
    ``GET /api/long_term_giveback_shadow`` and the dashboard panel of the same name."""
    rows = conn.execute(
        "SELECT occ_symbol, opened_at, venue, price_paid, quantity, first_seen_at, "
        "last_seen_at, last_bid, peak_bid, armed, fired_at, fired_bid, "
        "counterfactual_pnl_dollars FROM long_term_giveback_shadow "
        "ORDER BY last_seen_at DESC").fetchall()
    return [dict(row) for row in rows]
