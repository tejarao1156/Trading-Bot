"""The long-term strategy's own exit, isolated from ``tbot.risk.exits.should_exit``.

**Why a separate function, not a branch inside ``should_exit``.** Read in full
(``src/tbot/risk/exits.py``, ``should_exit``): its step 4 is UNCONDITIONAL -- "Session end.
Nothing in this universe is carried overnight" -- for every open position, drive, MACD/RSI or
desk lot alike, with no strategy branch anywhere in the function. A 14-90 DTE long-term lot
reaching that check at 15:40 on its own entry day would be flattened the same afternoon it was
bought, which defeats the entire point of the strategy. Threading a flag into the shared,
heavily-tested ``should_exit`` to skip its own step 4 would be a change to a function every OTHER
strategy also calls, and a bug in that conditional would risk every existing lot's overnight
safety net.

So: a wholly separate function, called ONLY for a lot ``tbot.engine.Engine._run_exits`` has
identified as this strategy's own (every lot of the position opened by it --
``tbot.paper_trading.storage.long_term_log.LongTermLog.lot_side``). ``should_exit`` is not edited at all for
this change -- not its logic, not even its own docstring. This module calls nothing from
``tbot.risk.exits`` except two READ-ONLY helpers (:func:`tbot.risk.exits.fresh_printed_bid`,
which prices a bid, and the ``ExitDecision``/``ExitReason`` TYPES every exit already returns) --
never the decision function itself -- so a defect here cannot reach ``should_exit`` and a change
to ``should_exit`` cannot reach here.

**No SESSION_END, ever, for a long-term lot.** This is the deliberate, stated departure from
every other strategy in this bot, and the entire reason this is a separate module. A degraded or
stale quote (no fresh printed bid) means "no sale this cycle", exactly the universal behaviour
``fresh_printed_bid`` already gives every other strategy -- no new degraded-mode logic was
invented here.

**Precedence, cheapest and most decisive first:**

1. already expired / unpriceable (duplicated inline from ``should_exit``'s own steps 1-2, on
   purpose -- the same two lines, so a change to either side is visible as a diff, not a shared
   dependency).
2. event flatten: inside ``event_flatten_lead_days`` calendar days of a known Tesla earnings or
   deliveries date -> flatten, regardless of profit or loss. A CONTINUING check, every cycle this
   lot is held, independent of R17's entry-side refusal: a report that was safely beyond the
   chosen expiry on the day of entry can still fall inside a 14-90-day hold before this lot's own
   exit. This strategy does NOT get the same-day-close promise R17-SAME-DAY gives other
   proposers -- a multi-week hold cannot promise to be flat the same day a risk is identified; it
   gets a multi-day lead instead.
3. max-hold ceiling: ``now`` is ``max_hold_days`` or more past ``opened_at`` -> flatten.
4. take-profit: a fresh, PRINTED bid (:func:`tbot.risk.exits.fresh_printed_bid`) at or above
   ``take_profit_fraction`` of the price paid -> sell.
5. stop: the same fresh, printed bid at or below ``stop_fraction`` below the price paid -> sell.
6. hold.

**PAPER EXPERIMENT, NOT A MEASURED EDGE.** ``docs/audit/research/long-term-strategy.md`` Part A:
every real (non-oracle) variant of this rule lost money on 21 real sessions, below the
30-session floor (CLAUDE.md section 5); INSUFFICIENT, not a finding. The stop fraction and the
max-hold ceiling are the builder's own addition, not the operator's literal instruction -- see
``docs/long-term.md``.
"""

from __future__ import annotations

import datetime as dt
import math
from enum import StrEnum

from tbot.market_calendar import ET
from tbot.risk.exits import ExitDecision, ExitReason, ExitRules, fresh_printed_bid

__all__ = ["COOLOFF_AFTER_PROFIT", "COOLOFF_NEEDS_A_GAIN", "LongTermExitReason", "decide"]


class LongTermExitReason(StrEnum):
    """This strategy's OWN four reasons, deliberately NOT members of the shared
    ``tbot.risk.exits.ExitReason`` -- adding them there broke
    ``tests/test_exits.py::test_every_exit_reason_can_actually_fire``, which asserts that every
    member of ``ExitReason`` has a worked example reachable through ``should_exit`` (``set(cases)
    == set(ExitReason)``): these four can NEVER fire through ``should_exit``, by design, so they
    must never be members of its enum. ``ExitDecision.reason`` is typed ``ExitReason`` but is not
    runtime-checked, so an :class:`ExitDecision` carrying one of these prints, compares (``is``,
    safely ``False`` against every ``ExitReason`` member) and serialises exactly like one that
    does -- the engine's ``decision.reason is ExitReason.TRAIL`` check and `str(decision.reason)`
    both still work. The three states this module SHARES with ``should_exit`` in spirit
    (already expired, no usable mark, nothing fired) reuse the EXISTING
    ``ExitReason.EXPIRY``/``UNPRICEABLE``/``HOLD`` members rather than minting new ones, because
    those three are already reachable through the ordinary path and already covered by that
    test.
    """

    TARGET = "long_term_target"
    STOP = "long_term_stop"
    MAX_HOLD = "long_term_max_hold"
    EVENT_FLATTEN = "long_term_event_flatten"


COOLOFF_AFTER_PROFIT: frozenset[LongTermExitReason] = frozenset({LongTermExitReason.TARGET})
"""This strategy's own profit-sale reasons, after which the contract is not bought straight
back (F4, 28 Oct 2026): the same property ``tbot.risk.exits.COOLOFF_AFTER_PROFIT`` gives every
OTHER proposer's profit sales. Declared here, NOT merged into that frozenset, because
``tbot.risk.exits`` must not import :class:`LongTermExitReason` -- this module already imports
FROM ``tbot.risk.exits`` (two read-only helpers, see the module docstring), and the reverse
import would cycle. ``Engine`` (which already imports both modules) reads BOTH frozensets
together at the two places a sale is remembered for the re-buy cool-off.

Only ``TARGET``: a stop is a thesis the market falsified (the LOSS cooling-off holds it, for its
own, longer window, the same shape every other strategy's stop already has) and ``MAX_HOLD``/
``EVENT_FLATTEN`` are neither a profit nor a loss by construction -- they fire on the calendar,
not on the price, so filing either as a "profit sale" would be a claim this reason never makes.
"""

COOLOFF_NEEDS_A_GAIN: frozenset[LongTermExitReason] = frozenset({LongTermExitReason.TARGET})
"""Mirrors ``tbot.risk.exits.COOLOFF_NEEDS_A_GAIN``'s own reasoning for ``TARGET``/``TREND``:
the fraction check above reads the fresh PRINTED bid, but the actual fill is struck at that bid
and can land a cent under the price paid. A round trip that realised a loss is held by the loss
cooling-off instead (its own, longer window), never filed here as a profit sale."""


_STALE_QUOTE = ExitRules()
"""One throwaway, never-mutated instance, read for ``trail_max_quote_age_s`` alone -- the same
freshness bound ``fresh_printed_bid`` already applies for every other strategy. Never passed to
``should_exit``, and no other field of it is read here."""


def _require_aware(ts: dt.datetime | None, name: str) -> None:
    if ts is not None and ts.tzinfo is None:
        raise ValueError(f"{name} must be timezone-aware")


def decide(*, now: dt.datetime, entry_price: float, mark: float | None, sellable: float | None,
          opened_at: dt.datetime | None, expiry: dt.date | None, config: object,
          next_event_date: dt.date | None, printed_bid: float | None = None,
          quote_age_s: float | None = None, profile: object = None) -> ExitDecision:
    """The long-term strategy's exit verdict for one held lot, this cycle.

    ``config`` is the live configuration (a :class:`tbot.paper_trading.compute.long_term.LongTermProfile` is
    built from it, unless ``profile`` already supplies one -- the engine may pass either).
    ``printed_bid``/``quote_age_s`` are the SAME values ``Engine._run_exits`` already computes
    for ``should_exit`` (the printed bid off this cycle's quote, and its age); passing them here
    too is what lets this module reuse ``fresh_printed_bid`` safely rather than selling off a
    modelled or stale price. Never raises outward for a bad ``config`` value (the profile reader
    falls back to the shipped default and logs once); DOES raise ``ValueError`` on a naive
    timestamp, exactly as ``should_exit`` does -- a naive clock is an error, not a default to
    UTC (CLAUDE.md section 1).
    """
    from tbot.paper_trading.compute.long_term import LongTermProfile, profile_from_config

    _require_aware(now, "now")
    _require_aware(opened_at, "opened_at")
    prof = profile if isinstance(profile, LongTermProfile) else profile_from_config(config)

    # 1. Already expired -- the same date-only check `should_exit` makes first, on the Eastern
    # date (CLAUDE.md section 1: the market's date is Eastern, never UTC), duplicated rather than
    # called.
    if expiry is not None:
        days_left = (expiry - now.astimezone(ET).date()).days
        if days_left < 0:
            return ExitDecision(ExitReason.EXPIRY, "already expired", urgency="immediate")

    # 2. No usable mark. Exiting blind is bad; holding blind is worse. The same guard
    # `should_exit` makes second, duplicated rather than called.
    if (mark is None or not math.isfinite(mark) or mark <= 0.0
            or entry_price is None or not math.isfinite(entry_price) or entry_price <= 0.0):
        return ExitDecision(ExitReason.UNPRICEABLE, "no mark available", urgency="immediate")

    # 3. Event flatten: a continuing check, every cycle, independent of R17's entry-side refusal.
    if next_event_date is not None:
        lead_days = (next_event_date - now.astimezone(ET).date()).days
        if 0 <= lead_days <= prof.event_flatten_lead_days:
            bid = fresh_printed_bid(sellable, printed_bid, quote_age_s, _STALE_QUOTE)
            if bid is not None:
                return ExitDecision(
                    LongTermExitReason.EVENT_FLATTEN,
                    f"{lead_days} calendar day(s) from a known Tesla earnings/deliveries date, "
                    f"inside the {prof.event_flatten_lead_days}-day lead; flattened regardless "
                    f"of profit or loss", urgency="immediate")
            return ExitDecision(
                ExitReason.HOLD,
                f"event flatten due ({lead_days} day(s) out) but no fresh printed bid to sell "
                f"against this cycle")

    # 4. Max-hold ceiling: calendar days, not trading hours -- "2 weeks to a month, or more" is
    # the operator's own calendar framing, and this is his stated upper bound made concrete
    # (the builder's own addition, bounded 14-90, default 45).
    if opened_at is not None:
        held_days = (now - opened_at).total_seconds() / 86400.0
        if held_days >= prof.max_hold_days:
            bid = fresh_printed_bid(sellable, printed_bid, quote_age_s, _STALE_QUOTE)
            if bid is not None:
                return ExitDecision(
                    LongTermExitReason.MAX_HOLD,
                    f"held {held_days:.1f} calendar days, at or past the "
                    f"{prof.max_hold_days}-day ceiling", urgency="immediate")
            return ExitDecision(
                ExitReason.HOLD,
                f"max-hold reached ({held_days:.1f} days) but no fresh printed bid to sell "
                f"against this cycle")

    # 5/6. Take-profit, then stop -- both read off the SAME fresh, printed bid (never the mark
    # alone, and never a stale or modelled price): CLAUDE.md section 4, "the tier sells only off
    # a fresh, printed bid".
    bid = fresh_printed_bid(sellable, printed_bid, quote_age_s, _STALE_QUOTE)
    if bid is None:
        return ExitDecision(ExitReason.HOLD, "no fresh printed bid to sell against this cycle")
    gain_fraction = (bid - entry_price) / entry_price
    if gain_fraction >= prof.take_profit_fraction:
        return ExitDecision(
            LongTermExitReason.TARGET,
            f"fresh printed bid ${bid:.2f} is {gain_fraction:+.1%} of the ${entry_price:.2f} "
            f"paid, at or above the {prof.take_profit_fraction:.0%} target")
    if gain_fraction <= -prof.stop_fraction:
        return ExitDecision(
            LongTermExitReason.STOP,
            f"fresh printed bid ${bid:.2f} is {gain_fraction:+.1%} of the ${entry_price:.2f} "
            f"paid, at or below the -{prof.stop_fraction:.0%} stop", urgency="immediate")
    return ExitDecision(
        ExitReason.HOLD,
        f"fresh printed bid ${bid:.2f} is {gain_fraction:+.1%} of the ${entry_price:.2f} paid; "
        f"inside the target/stop band")
