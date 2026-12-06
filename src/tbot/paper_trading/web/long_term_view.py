"""The long-term strategy's page data: open positions and the closed-trade record. Read-only.

**Reader of** ``tbot.paper_trading.storage.long_term_log.LongTermLog`` (the writer, on every order the ledger
hook sees) and the live ``Portfolio``. Served by ``GET /api/long_term``. It reads the log, the
book and the clock it is handed; it holds no broker and writes nothing: the dashboard cannot act
on the bot (CLAUDE.md section 7).

**Unknown is not zero.** A statistic below 30 closed trades is ``INSUFFICIENT`` and shows the raw
count and nothing else -- no win rate, no average, the same rule
``tbot.web.macd_rsi_watch_view`` already applies.

**NOT CLAIMED: profit, or an edge.** :data:`tbot.paper_trading.compute.long_term.PAPER_EXPERIMENT_LINE` travels
in every payload and the page prints it first, with the direction-source and no-backtest caveats
appended -- this module never softens either
(``test_the_long_term_page_carried_both_caveats_verbatim``).
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from tbot.paper_trading.compute.long_term import PAPER_EXPERIMENT_LINE

__all__ = ["SAMPLE_FLOOR_TRADES", "payload"]

SAMPLE_FLOOR_TRADES = 30
"""Closed trades before any rate or average is shown (CLAUDE.md section 5)."""


def _position_row(pos: Any, side: str) -> dict[str, Any]:
    return {
        "occ_symbol": getattr(pos, "occ_symbol", None),
        "side": side,
        "quantity": getattr(pos, "quantity", None),
        "avg_cost": getattr(pos, "avg_cost", None),
        "opened_at": getattr(pos, "opened_at", None),
        "venue": getattr(pos, "venue", None),
    }


def payload(config: dict | None, log: Any, portfolio: Any, now: dt.datetime) -> dict[str, Any]:
    """The page data at ``now``. Never raises; every field is JSON-safe.

    ``log`` is a :class:`tbot.paper_trading.storage.long_term_log.LongTermLog` (or ``None``, meaning the
    strategy has no runtime wired: ``available`` stays ``True`` with an empty record, never a
    fabricated one). ``portfolio`` is the live book (or ``None``).
    """
    base: dict[str, Any] = {
        "paper_experiment": PAPER_EXPERIMENT_LINE,
        "enabled": bool((config or {}).get("long_term_enabled")),
        # UI-N7 (20 Nov 2026): whether a lot is sold the day it is bought. The caption above is the
        # 27 Oct text and says "multi-week"; the page reads this to say what the hold is TODAY.
        # `None` when the key is not in the configuration: unknown is not "off".
        "same_day_only": (lambda v: v if isinstance(v, bool) else None)(
            (config or {}).get("long_term_same_day_only")),
    }
    try:
        open_positions: list[dict[str, Any]] = []
        if log is not None and portfolio is not None:
            for pos in getattr(portfolio, "open_positions", ()) or ():
                side = log.lot_side(pos)
                if side is not None:
                    open_positions.append(_position_row(pos, side))

        closed = 0
        if log is not None:
            closed = sum(1 for rec in log.lots.values()
                        if isinstance(rec, dict) and rec.get("closed_at"))

        insufficient = closed < SAMPLE_FLOOR_TRADES
        return {
            **base,
            "available": True,
            "now": now,
            "open_positions": open_positions,
            "n_open": len(open_positions),
            "n_closed_trades": closed,
            "sample_floor": SAMPLE_FLOOR_TRADES,
            "insufficient": insufficient,
            "label": (f"INSUFFICIENT: {closed} of {SAMPLE_FLOOR_TRADES} closed trades. These are "
                      "counts, not findings." if insufficient else
                      f"{closed} closed trades. Still a paper experiment, not a measured edge."),
        }
    except Exception as exc:                          # a panel never raises
        return {**base, "available": False,
                "note": f"the long-term page could not be read: {type(exc).__name__}"}
