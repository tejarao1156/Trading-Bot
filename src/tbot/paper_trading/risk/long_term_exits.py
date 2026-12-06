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

**A long-term lot's SESSION_END is its own, and it is last (LONG-TERM-SAME-DAY, 18 Nov 2026).**
Until 18 Nov 2026 this module had no session-end rung at all: a lot was carried overnight, to its
target, its stop, the event flatten or the max-hold ceiling. The operator's risk rule since is that
a ``long_term`` lot is sold the day it is bought (``long_term_same_day_only``, paper default True;
plan ``docs/PLAN-2026-11-18-EVENING-BUILD.md`` section 6.4). It is built HERE, as this strategy's
own :attr:`LongTermExitReason.SESSION_END`, and never by sending the lot back through
``should_exit``: its step 4 flattens every OTHER strategy's lot unconditionally and must stay a
function of its own arguments (``tests/test_long_term_exit_isolation.py``). The rung is the LAST one,
after the target and the stop, so a lot at its target or its stop keeps its own label and, for the
target, the 15-minute re-buy cool-off; SESSION_END is in neither cool-off set. It is due when the
lot opened on an EARLIER Eastern day, or when ``now`` is inside the flatten window
(``close_before_end_min`` minutes before the close, read from the exchange calendar, never a
literal 16:00). A due lot with no fresh printed bid HOLDS and says so in its detail; a stale or
modelled price is never a fill. **Amended 24 Nov 2026 (LONG-TERM-SESSION-END-STALE):** in the last
:data:`STALE_SALE_LEAD_MIN` minutes before the close, and only when the live exit stage passes
``stale_sale_before_end_min``, a due lot with no fresh printed bid is offered for sale off the LAST KNOWN printed bid
of today's session (:func:`_stale_close_sale`; reason ``long_term_session_end_stale``, a must-fill reason): the
one case in which a LIMIT may be struck from an old print, because the alternative is a lot carried overnight against the
operator's same-day rule. The fill price is still the venue's, never the print. A fault in the rung's own reading (a calendar that cannot answer)
is logged and holds, and can never skip the target or the stop, which are decided first.
``close_before_end_min=None`` means "no window": only the earlier-day half can fire, which is what
every caller that does not know the window (the parameter-candidate test, the replays) gets.

A degraded or stale quote (no fresh printed bid) means "no sale this cycle", exactly the universal
behaviour ``fresh_printed_bid`` already gives every other strategy -- no new degraded-mode logic
was invented here -- **except** for a lot that is due for the same-day sale in the last
:data:`STALE_SALE_LEAD_MIN` minutes before the close, while ``long_term_session_end_stale_ok`` is on and the live
exit stage passes the window: that one case is offered off the last known bid of the day (the rung of the amendment above).

**Precedence, cheapest and most decisive first:**

1. already expired / unpriceable (duplicated inline from ``should_exit``'s own steps 1-2, on
   purpose -- the same two lines, so a change to either side is visible as a diff, not a shared
   dependency).
2. event flatten: inside ``event_flatten_lead_days`` calendar days of a known Tesla earnings or
   deliveries date -> flatten, regardless of profit or loss. A CONTINUING check, every cycle this
   lot is held, independent of R17's entry-side refusal: a report that was safely beyond the
   chosen expiry on the day of entry can still fall inside a 14-90-day hold before this lot's own
   exit. On 27 Oct 2026 this strategy did NOT get the same-day-close promise R17-SAME-DAY gives
   other proposers -- a multi-week hold cannot promise to be flat the same day a risk is
   identified; it got a multi-day lead instead. **Amended 21 Nov 2026 (R17-EVERY-REPORT):** while
   the same-day sale is ON and the R17 same-day allowance is on
   (``prof.event_flatten_skips_same_day_lots``), a lot opened TODAY (Eastern date) is not
   event-flattened: the same-day sale (rung 7) sells it before the close, at 15:30 ET on the eve
   and the report day. Without this, R17 let a lot be bought on the eve and the next cycle sold
   it for a round trip of spread. A lot from an earlier day, or with no known fill time, is
   flattened as before. With no fresh printed bid it holds, except (since 26 Nov 2026, his answer of
   20:33:21 ET) in the last :data:`STALE_SALE_LEAD_MIN` minutes before the close for a lot that is due for
   the same-day sale, while the caller passed ``stale_sale_before_end_min``: the same close sale as item 6,
   off the last known printed bid (:func:`_stale_sale_for_a_hold`).
3. max-hold ceiling: ``now`` is ``max_hold_days`` or more past ``opened_at`` -> flatten. With no fresh printed bid it
   holds, except in the same last-ten-minutes case as item 2 (the same close sale as item 6).
4. take-profit: a fresh, PRINTED bid (:func:`tbot.risk.exits.fresh_printed_bid`) at or above
   ``take_profit_fraction`` of the price paid -> sell.
5. stop: the same fresh, printed bid at or below ``stop_fraction`` below the price paid -> sell.
   Both edges fire AT the stated level, to within :data:`EDGE_TOLERANCE` (M-1: a bid at exactly
   +15% or exactly -20% used to miss on floating-point arithmetic).
   **Amended 27 Nov 2026 (LONG-TERM-STOP-2READINGS):** while ``long_term_stop_second_reading`` is on and the engine
   hands in its memory (``stop_memory``), the stop sells at the SECOND fresh printed bid in a row at or under the line
   (``stop_previous_bid`` is the previous fresh reading), or at once at ``stop_hard_fraction`` below the price paid
   (built-in 15%). A FIRST reading at or under the line is not a sale: the rung does not return, so the same-day sale
   (item 6) and the profit floor (item 7) still decide first, and a lot that none of them sells is held with a text that
   says so. A stale cycle neither counts nor resets (:func:`next_stop_reading`). The head of the STOP detail is the old
   sentence word for word (INV-03 and the F14 table parse it); the clause is appended.
6. same-day sale (only while ``long_term_same_day_only`` is on): the lot opened on an earlier
   Eastern day, or ``now`` is inside the flatten window -> sell at the fresh printed bid. With no fresh printed
   bid it holds, except in the last :data:`STALE_SALE_LEAD_MIN` minutes before the close when the caller passed
   ``stale_sale_before_end_min`` (LONG-TERM-SESSION-END-STALE): then the offer is struck off the last known bid of today.
7. profit floor (LONG-TERM-PROFIT-FLOOR, 24 Nov 2026; "7a" in the brief): an ARMED lot (a fresh printed
   bid has been at or above ``profit_floor_arm`` of the price paid, remembered by the engine and handed in
   as ``floor_peak``) is sold at the first fresh printed bid at or below ``profit_floor_level`` of the price
   paid (built-in 0.0: the price paid itself, break-even; the settings row of 25 Nov 2026, E2, holds 0.05: +5%).
   It sits after every other rung, so it can only turn a HOLD into a sale: a lot
   at its target, its stop, the event flatten, the max hold or the same-day sale keeps that label, price
   and timing, and a lot inside the flatten window is sold as ``long_term_session_end`` (a must-fill
   offer) and never as a floor sale. Not a must-fill reason, not a profit sale. Inert without a
   ``floor_peak``, so every caller that keeps no memory (the replays, the nightly loop, the hypothetical
   lot of the parameter-candidate test) is unchanged.
8. hold.

The entry side of the same rule (no new ``long_term`` entry in the last
:data:`LONG_TERM_LAST_ENTRY_BUFFER_MIN` minutes before the flatten) is
:func:`too_late_for_a_long_term_entry`, called by the engine's candidate loop.

**PAPER EXPERIMENT, NOT A MEASURED EDGE.** ``docs/audit/research/long-term-strategy.md`` Part A:
every real (non-oracle) variant of this rule lost money on 21 real sessions, below the
30-session floor (CLAUDE.md section 5); INSUFFICIENT, not a finding. The stop fraction and the
max-hold ceiling are the builder's own addition, not the operator's literal instruction -- see
``docs/long-term.md``.
"""

from __future__ import annotations

import datetime as dt
import logging
import math
from enum import StrEnum

from tbot.market_calendar import ET, session_for
from tbot.risk.exits import (
    LONG_TERM_SESSION_END,
    LONG_TERM_SESSION_END_STALE,
    ExitDecision,
    ExitReason,
    ExitRules,
    fresh_printed_bid,
)

log = logging.getLogger(__name__)

__all__ = [
    "COOLOFF_AFTER_PROFIT",
    "COOLOFF_NEEDS_A_GAIN",
    "LONG_TERM_LAST_ENTRY_BUFFER_MIN",
    "PROFIT_FLOOR_PAUSE_DEFAULT_MIN",
    "REBUY_HOLD_ANY_RESULT",
    "STALE_SALE_LEAD_MIN",
    "STOP_COUNT_TIGHT_VALUE",
    "STOP_PAUSE_TIGHT_VALUE_MIN",
    "LongTermExitReason",
    "decide",
    "max_stops_per_day",
    "next_floor_peak",
    "next_stop_reading",
    "pause_after_stop_min",
    "profit_floor_look_text",
    "profit_floor_pause_min",
    "profit_floor_prices",
    "profit_floor_profile",
    "stale_sale_before_end_min",
    "too_late_for_a_long_term_entry",
]

LONG_TERM_LAST_ENTRY_BUFFER_MIN = 10
"""Minutes added to the flatten window for a NEW ``long_term`` entry (LONG-TERM-SAME-DAY).

Without it a lot bought at 15:35 is sold minutes later for a round trip of spread. The engine's own
gate (:func:`tbot.risk.exits.too_late_to_open`) refuses every proposer from the flatten window plus
one cycle; this one refuses ``long_term`` ten minutes earlier still, and only while the same-day
rule is on. A module constant, not a settings key: it is a margin, not a tuning dial."""


class LongTermExitReason(StrEnum):
    """This strategy's OWN six reasons, deliberately NOT members of the shared
    ``tbot.risk.exits.ExitReason`` -- adding them there broke
    ``tests/test_exits.py::test_every_exit_reason_can_actually_fire``, which asserts that every
    member of ``ExitReason`` has a worked example reachable through ``should_exit`` (``set(cases)
    == set(ExitReason)``): these six can NEVER fire through ``should_exit``, by design, so they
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
    SESSION_END = LONG_TERM_SESSION_END
    """The same-day sale (LONG-TERM-SAME-DAY). Its value is declared in ``tbot.risk.exits`` so that
    ``MUST_FILL_REASONS`` can name it without importing this module."""
    PROFIT_FLOOR = "long_term_profit_floor"
    """The profit floor (LONG-TERM-PROFIT-FLOOR, 24 Nov 2026): an armed lot sold when a fresh printed bid falls back to the
    floor level, a share of its price paid (0.0, the price paid itself, as built in; 0.05 since the row of 25 Nov 2026). The name starts
    with ``long_term_`` (the ledger views find an exit order by that prefix), is NOT ``long_term_floor`` (the nightly
    loop's ``floor_ride`` rung already uses that word for a PROFIT sale, and two meanings would file a floor sale as
    a profit sale there) and does not end in ``stop``, ``target`` or ``session_end`` (the trade book reads those endings).
    Not in :data:`COOLOFF_AFTER_PROFIT`, :data:`COOLOFF_NEEDS_A_GAIN` or ``MUST_FILL_REASONS``."""
    SESSION_END_STALE = LONG_TERM_SESSION_END_STALE
    """The same-day sale struck from the LAST KNOWN printed bid (LONG-TERM-SESSION-END-STALE, 24 Nov 2026), in the last
    :data:`STALE_SALE_LEAD_MIN` minutes before the close, for a lot that is due and has had no fresh printed bid. Its value is
    declared in ``tbot.risk.exits`` so that ``MUST_FILL_REASONS`` can name it without importing this module. Starts with
    ``long_term_`` (the ledger views find an exit order by that prefix); in no re-buy set."""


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
``EVENT_FLATTEN``/``SESSION_END`` are neither a profit nor a loss by construction -- they fire on
the calendar, not on the price, so filing any of them as a "profit sale" would be a claim this
reason never makes (``SESSION_END`` is also last in ``decide``, so a lot at its target keeps the
``TARGET`` label and this cool-off).
"""

COOLOFF_NEEDS_A_GAIN: frozenset[LongTermExitReason] = frozenset({LongTermExitReason.TARGET})
"""Mirrors ``tbot.risk.exits.COOLOFF_NEEDS_A_GAIN``'s own reasoning for ``TARGET``/``TREND``:
the fraction check above reads the fresh PRINTED bid, but the actual fill is struck at that bid
and can land a cent under the price paid. A round trip that realised a loss is held by the loss
cooling-off instead (its own, longer window), never filed here as a profit sale."""


REBUY_HOLD_ANY_RESULT: frozenset[LongTermExitReason] = frozenset({LongTermExitReason.PROFIT_FLOOR})
"""The sales after which the contract is not bought straight back WHATEVER the round trip came to (LONG-TERM-PROFIT-FLOOR, fix round,
24 Nov 2026). A floor sale is struck at or under the floor level (at level 0.0 at or under the price paid, at 0.05 at or under +5% of it),
so it is a profit sale in neither re-buy set above, and a sale filled exactly at the price paid is a round trip of 0.0 (gross), which the
loss cool-off (``Portfolio.closed_at_a_loss_since``: ``< 0.0``) does not hold: the contract was bought back at its ask in the same tick,
paying the entry spread twice for one idea (review finding 1).
``Engine`` writes its re-buy memory (``_profit_taken_at``, the same ``reentry_after_profit_cooloff_minutes`` window) for these without the
needs-a-gain test. **Deliberately NOT in** :data:`COOLOFF_AFTER_PROFIT` or :data:`COOLOFF_NEEDS_A_GAIN`: ``Engine``'s ``_ALL_GAIN_REASONS``
is the first, and a gain reason's in-cycle retry is not sent under the price paid, which is where a floor sale at level 0.0 is struck
(and, at a level above 0.0, near it: the floor is not a gain reason either way)."""

PROFIT_FLOOR_PAUSE_DEFAULT_MIN = 15.0
"""The shipped ``long_term_profit_floor_pause_min`` (trading minutes of no new ``long_term`` entry after a floor sale): the PROFIT-TURN
re-buy hold's length (``reentry_after_profit_cooloff_minutes``). Held equal to ``DEFAULTS`` by a test; a copy here because this module
imports no configuration."""

_PAUSE_KEY = "long_term_profit_floor_pause_min"


def profit_floor_pause_min(config: object) -> float:
    """Trading minutes of no new ``long_term`` entry after a floor sale, read from ``config``; 0.0 is off.

    A configuration without the key (a rule frozen before it existed, a hand-built mapping) has no pause: a replay places no live entry.
    A value that is not a number from 0 to 60 (a bool, a string, NaN, a sign typo) is the SHIPPED default, said once at ERROR: unknown
    RESTRAINS, because the pause only ever refuses an entry. ``in`` is asked first, because a frozen configuration raises on a missing
    key. Never raises."""
    try:
        if _PAUSE_KEY not in config:                                                      # type: ignore[operator]
            return 0.0
        raw = config[_PAUSE_KEY]                                                          # type: ignore[index]
    except Exception:
        return 0.0
    if (isinstance(raw, bool) or not isinstance(raw, (int, float)) or not math.isfinite(raw) or not 0.0 <= raw <= 60.0):
        if repr(raw) not in _PAUSE_REPORTED:
            _PAUSE_REPORTED.add(repr(raw))
            log.error("%s=%r is not a number from 0 to 60; the long-term profit floor's pause uses the shipped %s instead",
                      _PAUSE_KEY, raw, PROFIT_FLOOR_PAUSE_DEFAULT_MIN)
        return PROFIT_FLOOR_PAUSE_DEFAULT_MIN
    return float(raw)


_PAUSE_REPORTED: set[str] = set()


STALE_SALE_LEAD_MIN = 10.0
"""Minutes before the exchange calendar's close at which a due ``long_term`` lot with no fresh printed bid is offered for sale
off the last known bid (LONG-TERM-SESSION-END-STALE, 24 Nov 2026): 15:50 on a full day, 12:50 on a 13:00 close, never typed. A
module constant, not a settings key: it is a margin, not a tuning dial (``LONG_TERM_LAST_ENTRY_BUFFER_MIN`` has the same status).
Why the rung cannot sell a lot that has a fresh bid: the rung is only the branch of a due lot with NO fresh printed bid in THIS cycle,
and the normal same-day rung (from the flatten window, 15:40) sells at the first fresh bid. **A lot still held at the lead did not
necessarily have no fresh bid since 15:40:** it may have been held because its fresh-bid offers were declined (the unfilled count, not a
blind spell, held it). What the rung needs is a blind cycle inside the lead, whatever held the lot before."""

_STALE_KEY = "long_term_session_end_stale_ok"


def stale_sale_before_end_min(config: object) -> float | None:
    """The lead in minutes the live exit stage hands :func:`decide` as ``stale_sale_before_end_min``, or ``None`` (the rung is off).

    ``STALE_SALE_LEAD_MIN`` only while ``long_term_session_end_stale_ok`` is exactly ``True`` in ``config``. A configuration without
    the key (a rule frozen before it existed, a hand-built mapping) reads OFF silently: a replay never passes the window. A value
    that is present and is not a bool (a string, a number, ``None``) reads OFF too, said once at ERROR: the rung only ADDS a sale
    off an old print, so unknown restrains. ``in`` is asked first, because a frozen configuration RAISES on a missing key. The
    profile lock (exactly ``paper``) is the engine's own second lock, not this reader's. Never raises."""
    try:
        if _STALE_KEY not in config:                                                       # type: ignore[operator]
            return None
        raw = config[_STALE_KEY]                                                           # type: ignore[index]
    except Exception:
        return None
    if raw is True:
        return STALE_SALE_LEAD_MIN
    if raw is not False and repr(raw) not in _STALE_REPORTED:
        _STALE_REPORTED.add(repr(raw))
        log.error("%s=%r is not a boolean; the long_term close sale off an old print stays OFF", _STALE_KEY, raw)
    return None


_STALE_REPORTED: set[str] = set()


STOP_COUNT_TIGHT_VALUE = 3
"""What the READER takes ``long_term_max_stops_per_day`` to be when the mapping it is handed holds a value that is not a whole number
from 0 to 10 (LONG-TERM-STOP-COUNT, 24 Nov 2026): the proposal's own limit, not 0.

**This is a backstop for a hand-built or frozen mapping, and it is NOT what a real door does.** The doors refuse a bad value BEFORE it
gets here, and what they leave is the default, 0 = OFF: the settings table refuses a bad row with a WARNING (`config row refused`)
and the key stays at its default; an environment line outside the range (`33`, `-1`) is refused with one ERROR and the default is
used; a line that is not a whole number (`2.5`, `abc` and `nan` for this INT key) is a ConfigError at boot (for the float pause key
`nan` is one ERROR and the default 0.0 instead). So a typo in the `.env` switches the halt OFF, with one ERROR line, or stops the
boot. The reader's tight value only reads what a test or a replay hands it."""

STOP_PAUSE_TIGHT_VALUE_MIN = 15.0
"""What the READER takes ``long_term_pause_after_stop_min`` to be when the mapping it is handed holds a value that is not a number from
0 to 60: the proposal's own 15 trading minutes (the PROFIT-TURN re-buy hold's length, as the floor pause's shipped value is). Held
equal to ``reentry_after_profit_cooloff_minutes`` by a test; a copy here because this module imports no configuration. A backstop for
a hand-built or frozen mapping, as :data:`STOP_COUNT_TIGHT_VALUE` says: through the real doors a bad value leaves the default, 0."""

_STOP_COUNT_KEY = "long_term_max_stops_per_day"
_STOP_PAUSE_KEY = "long_term_pause_after_stop_min"
_STOP_GATE_REPORTED: set[str] = set()


_ABSENT = object()


def _stop_gate_value(config: object, key: str) -> object:
    """The raw value of ``key`` in ``config``, or ``_ABSENT`` when the key is absent or the mapping cannot be asked (a value of ``None``
    is a value, and a bad one). ``in`` is asked first, because a frozen configuration (the rule loop's) RAISES on a missing key: a
    configuration from before the key means OFF."""
    try:
        if key not in config:                                                              # type: ignore[operator]
            return _ABSENT
        return config[key]                                                                 # type: ignore[index]
    except Exception:
        return _ABSENT


def _said_once(key: str, raw: object, text: str) -> None:
    mark = f"{key}={raw!r}"
    if mark not in _STOP_GATE_REPORTED:
        _STOP_GATE_REPORTED.add(mark)
        log.error("%s=%r is not %s; the long-term stop gate reads the proposal's own %s instead (this value did not come "
                  "through the settings table or the environment, which refuse it)", key, raw, text,
                  STOP_COUNT_TIGHT_VALUE if key == _STOP_COUNT_KEY else STOP_PAUSE_TIGHT_VALUE_MIN)


def max_stops_per_day(config: object) -> int:
    """How many ``long_term_stop`` sales on one Eastern day halt new ``long_term`` entries for the rest of it; 0 is off.

    LONG-TERM-STOP-COUNT (24 Nov 2026). A configuration without the key (a rule frozen before it existed, a hand-built mapping) is OFF:
    a replay places no live entry. A value that is not a whole number from 0 to 10 (a bool, a string, NaN, 2.5, a sign typo) in the
    mapping it is handed reads as :data:`STOP_COUNT_TIGHT_VALUE`, said once at ERROR (see that constant: the real doors never hand
    such a value over; they leave 0). A float that is a whole number (``3.0``) is that number. Never raises."""
    raw = _stop_gate_value(config, _STOP_COUNT_KEY)
    if raw is _ABSENT:
        return 0
    if isinstance(raw, bool) or not isinstance(raw, (int, float)) or not math.isfinite(raw) or raw != int(raw) or not 0 <= raw <= 10:
        _said_once(_STOP_COUNT_KEY, raw, "a whole number from 0 to 10")
        return STOP_COUNT_TIGHT_VALUE
    return int(raw)


def pause_after_stop_min(config: object) -> float:
    """Trading minutes of no new ``long_term`` entry after a ``long_term_stop`` sale; 0.0 is off.

    A configuration without the key is OFF. A value that is not a number from 0 to 60 (a bool, a string, NaN, a sign typo) in the
    mapping it is handed reads as :data:`STOP_PAUSE_TIGHT_VALUE_MIN`, said once at ERROR (a backstop for a hand-built mapping: the real
    doors leave the default, 0, as :data:`STOP_COUNT_TIGHT_VALUE` says). Never raises."""
    raw = _stop_gate_value(config, _STOP_PAUSE_KEY)
    if raw is _ABSENT:
        return 0.0
    if isinstance(raw, bool) or not isinstance(raw, (int, float)) or not math.isfinite(raw) or not 0.0 <= raw <= 60.0:
        _said_once(_STOP_PAUSE_KEY, raw, "a number from 0 to 60")
        return STOP_PAUSE_TIGHT_VALUE_MIN
    return float(raw)


_STALE_QUOTE = ExitRules()
"""One throwaway, never-mutated instance, read for ``trail_max_quote_age_s`` alone -- the same
freshness bound ``fresh_printed_bid`` already applies for every other strategy. Never passed to
``should_exit``, and no other field of it is read here."""


def _require_aware(ts: dt.datetime | None, name: str) -> None:
    if ts is not None and ts.tzinfo is None:
        raise ValueError(f"{name} must be timezone-aware")


EDGE_TOLERANCE = 1e-9
"""How far short of its edge a gain fraction may land and still count as AT the edge (M-1,
21 Nov 2026). ``(bid - entry) / entry`` is binary floating point, and a bid that is exactly +15% of
the price paid is not exactly 0.15: 8.00 paid and a 9.20 bid give 0.1499999999999999 (and 6.40 gives
-0.19999999999999996 against the -20% stop), so ``>= 0.15`` held a lot the rule says to sell.

Why 1e-9: the arithmetic's own error is about 1e-16 (a subtraction and a division on prices of a few
dollars), so 1e-9 is ten million times it and absorbs it. And it is far below any real price step:
the smallest move a price can make is one cent, and a cent on the dearest contract this bot may buy
(the ``long_term_max_cost_per_contract`` bound is $5,000, a $50 premium) is 2e-4 of the price paid,
so 1e-9 is about five millionths of one tick. No bid on the tick grid can fall inside the tolerance
without being exactly at the edge. A module constant and not a settings key: it is a numeric
margin, not a tuning dial (it moves no edge by a tick). ``tests/test_a_bid_at_exactly_the_target_
missed_the_target.py`` pins both ends."""


def _reached_target(gain_fraction: float, target_fraction: float) -> bool:
    """Is the gain at or above the target, to within :data:`EDGE_TOLERANCE`? (M-1)"""
    return gain_fraction >= target_fraction - EDGE_TOLERANCE


def _reached_stop(gain_fraction: float, stop_fraction: float) -> bool:
    """Is the gain at or below the stop (``-stop_fraction``), to within :data:`EDGE_TOLERANCE`?
    (M-1)"""
    return gain_fraction <= -stop_fraction + EDGE_TOLERANCE


def _reached_arm(peak_gain_fraction: float, arm_fraction: float) -> bool:
    """Is the highest fresh printed bid since the fill at or above the arm, to within :data:`EDGE_TOLERANCE`?
    (LONG-TERM-PROFIT-FLOOR: paid 6.00 and a bid of 6.60 is exactly +10%, and ``(6.60 - 6.00) / 6.00`` is
    0.09999999999999994 in binary floating point.)"""
    return peak_gain_fraction >= arm_fraction - EDGE_TOLERANCE


def _at_floor(gain_fraction: float, level_fraction: float) -> bool:
    """Is the gain at or below the floor level, to within :data:`EDGE_TOLERANCE`? (paid 8.00 and a bid of 8.40 is
    exactly +5%, and the float says 0.05000000000000004.)"""
    return gain_fraction <= level_fraction + EDGE_TOLERANCE


def _real_price(value: object) -> bool:
    """A finite positive number that is not a bool: the only thing a peak or a price paid may be."""
    return (isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
            and value > 0.0)


def next_floor_peak(peak: float | None, sellable: float | None, printed_bid: float | None,
                    quote_age_s: float | None) -> float | None:
    """The profit floor's memory after this cycle's reading: the highest FRESH PRINTED bid seen since the fill.

    Reads the very bid :func:`decide` reads (``fresh_printed_bid`` with the same 30-second bound: the lower of the sellable
    and the printed bid, a fresh quote, a readable price), so the arm and the sale can never use two freshness bounds. A
    stale, modelled or unreadable bid leaves the peak as it was; no peak and no usable bid is ``None`` (unknown, not
    armed). A peak that is not a real number is treated as unknown, never as a ceiling. Pure; the engine keeps the value."""
    prior = float(peak) if _real_price(peak) else None
    bid = fresh_printed_bid(sellable, printed_bid, quote_age_s, _STALE_QUOTE)
    if bid is None:
        return prior
    return float(bid) if prior is None else max(prior, float(bid))


def next_stop_reading(previous: float | None, sellable: float | None, printed_bid: float | None,
                      quote_age_s: float | None) -> float | None:
    """The stop's memory after this cycle's reading: the last FRESH PRINTED bid seen for the lot (LONG-TERM-STOP-2READINGS).

    The very bid :func:`decide` reads (``fresh_printed_bid``: the lower of the sellable and the printed bid, a fresh quote, a
    readable price). A stale, modelled or unreadable bid leaves the memory as it was: **a stale cycle neither counts nor resets**
    (counting it would sell on a price nobody saw fresh; resetting it would let a blind spell lengthen the wait on a falling
    lot). A memory that is not a real number is unknown, never a ceiling. Pure; the engine keeps the value."""
    prior = float(previous) if _real_price(previous) else None
    bid = fresh_printed_bid(sellable, printed_bid, quote_age_s, _STALE_QUOTE)
    return prior if bid is None else float(bid)


def profit_floor_profile(config: object):
    """The ``LongTermProfile`` ``decide`` builds from ``config``, for a caller that may not import the proposer's module (the
    engine takes its long_term pieces from the leaf modules: ``tests/test_long_term_entry_read.py``, the G2 M4 lesson). Imported
    when called, as :func:`decide` imports it. May raise only what ``profile_from_config`` raises (nothing: it never raises)."""
    from tbot.paper_trading.compute.long_term import profile_from_config

    return profile_from_config(config)


def profit_floor_prices(entry_price: float, arm: float, level: float) -> tuple[float | None, float | None]:
    """``(arm_price, floor_price)`` for a lot: the first whole-cent bid that arms it and the dearest whole-cent bid that sells
    it, by the rung's own comparisons (so the text the page shows is a price the rule acts on, never a cent short, the
    discipline of ``web.api._trigger_cent``). ``(None, None)`` for a price paid that is not a positive number."""
    if not _real_price(entry_price):
        return None, None
    cents = math.ceil(round(entry_price * (1.0 + arm) * 100.0, 6))
    arm_price = None
    for _ in range(4):
        if _reached_arm((cents / 100.0 - entry_price) / entry_price, arm):
            arm_price = cents / 100.0
            break
        cents += 1
    cents = math.floor(round(entry_price * (1.0 + level) * 100.0, 6))
    floor_price = None
    for _ in range(4):
        if _at_floor((cents / 100.0 - entry_price) / entry_price, level):
            floor_price = cents / 100.0
            break
        cents -= 1
    return arm_price, floor_price


def profit_floor_look_text(peak: float | None, entry_price: float, prof: object) -> str | None:
    """The sentence the exit look (``/api/positions`` ``exit_detail``) carries for a held lot's profit floor, or ``None`` when
    the floor is off in ``prof``. Armed, or not armed and why; the prices are the rung's own edges. A pure function of its
    arguments; the HOLD head of :func:`decide` is not touched (the page's alert for a lot that cannot be sold reads that head
    before the first `` | ``)."""
    if not getattr(prof, "profit_floor_enabled", False):
        return None
    arm, level = float(prof.profit_floor_arm), float(prof.profit_floor_level)
    arm_price, floor_price = profit_floor_prices(entry_price, arm, level)
    if arm_price is None or floor_price is None:
        return "profit floor: the price paid is unknown, so no price can be said"
    if not _real_price(peak):
        return (f"profit floor: not armed (no fresh printed bid seen by this process yet; arms at a fresh printed bid "
                f"of ${arm_price:.2f})")
    gain = (float(peak) - entry_price) / entry_price
    if _reached_arm(gain, arm):
        return (f"profit floor: armed (peak ${float(peak):.2f}, {gain:+.1%}); sells at a fresh printed bid of "
                f"${floor_price:.2f} or less")
    return (f"profit floor: not armed (peak ${float(peak):.2f}, {gain:+.1%}; arms at a fresh printed bid of "
            f"${arm_price:.2f})")


def _same_day_due(prof: object, now: dt.datetime, opened_at: dt.datetime | None,
                  close_before_end_min: float | None) -> str | None:
    """Why a same-day sale is due for this lot now, or ``None`` when it is not.

    Due when the profile says same-day and either the lot opened on an EARLIER Eastern date than
    ``now``'s (the market's date is Eastern, never UTC: a lot bought at 20:05 UTC on 18 Nov is
    the Eastern 15:05 of 18 Nov, not the 19th), or ``now`` is inside the flatten window:
    ``close_before_end_min`` minutes or fewer before the exchange calendar's close for today, and
    not yet past it. ``opened_at=None`` is due only inside the window (an unknown fill time is not
    an old one); ``close_before_end_min=None`` is "no window". May raise (the calendar); the caller
    answers a raise with a HOLD, never by letting it out."""
    if not getattr(prof, "same_day_only", False):
        return None
    today = now.astimezone(ET).date()
    if opened_at is not None:
        entry_day = opened_at.astimezone(ET).date()
        if entry_day < today:
            return (f"the lot opened on {entry_day.isoformat()}, an earlier Eastern day than "
                    f"{today.isoformat()}")
    if close_before_end_min is not None:
        session = session_for(today)
        if session is not None:
            minutes_to_close = (session.close - now).total_seconds() / 60.0
            if 0.0 <= minutes_to_close <= close_before_end_min:
                return (f"{minutes_to_close:.0f} minute(s) to the close, inside the "
                        f"{close_before_end_min:g}-minute flatten window")
    return None


def _lot_opened_today_is_sold_today(prof: object, now: dt.datetime,
                                    opened_at: dt.datetime | None) -> bool:
    """Is this lot exempt from the event flatten because it opened today and the same-day sale sells it?

    True only when the profile says so (``event_flatten_skips_same_day_lots``: the same-day sale ON
    and ``earnings_blackout_mode`` ``same_day``) AND the profile's own ``same_day_only`` is True (an
    overnight rule's profile can carry the field and not the sale) AND the lot's fill time is known AND its Eastern
    date is ``now``'s Eastern date (the market's date is Eastern, never UTC: a lot bought at 20:00
    UTC is the Eastern 15:00 of the same day). Anything unknown is NOT exempt: an unknown fill time
    is not today's, and a fault in this reading answers False, which is the old flatten, so it can
    never raise out of ``decide`` or skip the target and the stop (the caller's rung order is
    unchanged)."""
    if not getattr(prof, "event_flatten_skips_same_day_lots", False):
        return False
    # The exemption is "the same-day sale sells it today", so it needs the same-day sale ON in THIS
    # profile. `profile_from_config` keeps the two together, but the nightly loop's replay builds the
    # profile from the frozen paper configuration and then sets `same_day_only` from the rule's own
    # exit block (`interpret.long_term_profile_for`): an overnight rule is "exemption on, sale off",
    # and nothing would sell its lot today (R17-EVERY-REPORT, review finding S1).
    if getattr(prof, "same_day_only", False) is not True:
        return False
    if opened_at is None:
        return False
    try:
        return opened_at.astimezone(ET).date() == now.astimezone(ET).date()
    except Exception:
        log.exception("long_term event flatten: the lot's fill date could not be read; the event "
                      "flatten applies to it this cycle")
        return False


def too_late_for_a_long_term_entry(now: dt.datetime, rules: ExitRules | None,
                                   config: object) -> bool:
    """Is a NEW ``long_term`` entry refused at ``now`` because its same-day sale is too close?

    The entry side of LONG-TERM-SAME-DAY: only while ``long_term_same_day_only`` is True, the
    flatten window is widened by :data:`LONG_TERM_LAST_ENTRY_BUFFER_MIN` and one cycle is added, as
    the engine's own :func:`tbot.risk.exits.too_late_to_open` adds it. With 60-second
    cycles and the normal 20-minute flatten that refuses from 15:29:00 (the flatten is 15:40, the
    buffer 10 minutes, the cycle one more); the 30-minute pre-release flatten, which ``rules``
    already carries, refuses from 15:19:00. ``rules`` is the engine's own release-aware
    ``_rules_at(now)``, so the half-day and pre-release timing is the other strategies' timing and
    not a copy. Outside a session there is nothing to be late for (``False``, as
    ``too_late_to_open`` answers). Raises ``ValueError`` on a naive ``now``."""
    from tbot.paper_trading.compute.long_term import same_day_only_from_config

    if not same_day_only_from_config(config):
        return False
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("timestamps must be timezone-aware")
    session = session_for(now.astimezone(ET).date())
    if session is None:
        return False
    base = rules if rules is not None else ExitRules()
    # The same arithmetic as `too_late_to_open` (the flatten window plus one cycle), done in whole
    # seconds: its `hours * 60` leaves 31.000000000000004 for a 31-minute lead, so a window ending
    # exactly on a cycle's second would refuse one cycle late (`test_a_long_term_entry_was_opened_
    # inside_the_flatten_window`). Minutes before the close times 60 is exact for these inputs.
    limit_s = ((base.close_before_end_min + LONG_TERM_LAST_ENTRY_BUFFER_MIN) * 60.0
               + base.cycle_seconds)
    return 0.0 <= (session.close - now).total_seconds() <= limit_s


def _stale_close_sale(now: dt.datetime, entry_price: float, sellable: float | None, printed_bid: float | None,
                      quote_age_s: float | None, lead_min: float, due: str) -> ExitDecision | None:
    """The close sale off the LAST KNOWN printed bid (LONG-TERM-SESSION-END-STALE, 24 Nov 2026), or ``None`` (no sale: the caller
    holds the lot with today's text).

    Called by :func:`decide` only inside the branch of a lot that is DUE for the same-day sale and has no FRESH printed bid (from rung 7,
    and, since 26 Nov 2026, through :func:`_stale_sale_for_a_hold` from the HOLD branches of rungs 3 and 4), and
    only when the engine passed the lead. A sale only when ALL hold: the lead is a finite positive number (a bool, a string, NaN,
    zero or a negative is not a lead); ``now`` is between the calendar's close less ``lead_min`` minutes and the close (the close is
    ``session_for(today).close``, never a typed time: 12:50 on a 13:00 close); the sellable and the printed bid are real prices
    (finite, positive, not bool); and the print's age is a known, finite, non-negative number of seconds that puts the print at or
    after TODAY's open (a print from yesterday, the pre-market or of unknown age is not a price for today). The reference bid is the
    LOWER of the printed bid and the corrected ``sellable``, the rule ``fresh_printed_bid`` applies without its age test, so a print
    that is too high never raises a limit. **A stated exception to "``long_term`` sells only off a fresh printed bid":** the offer's
    LIMIT is struck from an old print (the engine's own ``exit_limit``, six ticks under for a must-fill reason, deeper for each
    declined offer); the fill is the venue's own bid and the print is never a fill. May raise (the calendar); the caller answers a
    raise with the HOLD."""
    if not _real_price(lead_min):
        return None
    today = now.astimezone(ET).date()
    session = session_for(today)
    if session is None:
        return None
    minutes_to_close = (session.close - now).total_seconds() / 60.0
    if not 0.0 <= minutes_to_close <= float(lead_min):
        return None
    if not _real_price(sellable) or not _real_price(printed_bid):
        return None
    age = quote_age_s
    if isinstance(age, bool) or not isinstance(age, (int, float)) or not math.isfinite(age) or age < 0.0:
        return None
    if float(age) > (now - session.open).total_seconds():
        return None
    bid = min(float(sellable), float(printed_bid))
    printed_at = now - dt.timedelta(seconds=float(age))
    gain_fraction = (bid - entry_price) / entry_price
    return ExitDecision(
        LongTermExitReason.SESSION_END_STALE,
        f"same-day sale on an old print: {due}; no fresh price this cycle; the newest printed bid ${bid:.2f} was seen "
        f"{float(age):.0f} s ago (about {printed_at.astimezone(ET):%H:%M} ET); offered as a limit under it, and the venue "
        f"fills at its own bid; {gain_fraction:+.1%} of the ${entry_price:.2f} paid", urgency="immediate")


def _stale_sale_for_a_hold(prof: object, now: dt.datetime, opened_at: dt.datetime | None, close_before_end_min: float | None,
                           entry_price: float, sellable: float | None, printed_bid: float | None, quote_age_s: float | None,
                           lead_min: float | None, hold: str) -> ExitDecision | None:
    """The close sale off the LAST KNOWN printed bid for a lot that the event flatten or the max hold would hold for want of a fresh printed
    bid (26 Nov 2026, his answer of 20:33:21 ET), or ``None`` (the caller holds the lot with its own text).

    ``None`` unless the caller passed the lead (``lead_min``: only the live exit stage does) AND the lot is due for the same-day sale
    (:func:`_same_day_due`, the reading rung 7 makes: the lot opened on an earlier Eastern day, or ``now`` is inside the flatten window,
    and the same-day rule is on). Then it is :func:`_stale_close_sale`, with the same-day reason and ``hold`` named in the detail. Called
    only inside the HOLD branch of rung 3 or 4, where ``fresh_printed_bid`` gave ``None``: the target, the stop and the profit floor read the
    same call with the same four arguments, so none of them could have fired in that cycle. A fault is logged and read as no sale, never an
    exception out of :func:`decide`."""
    if lead_min is None:
        return None
    try:
        due = _same_day_due(prof, now, opened_at, close_before_end_min)
        if due is None:
            return None
        return _stale_close_sale(now, entry_price, sellable, printed_bid, quote_age_s, lead_min, f"{due}; {hold}")
    except Exception:
        log.exception("long_term close sale off an old print could not be read for a lot the event flatten or the max hold holds; "
                      "the lot is held this cycle (the target and the stop need a fresh printed bid and could not have fired)")
        return None


def decide(*, now: dt.datetime, entry_price: float, mark: float | None, sellable: float | None,
          opened_at: dt.datetime | None, expiry: dt.date | None, config: object,
          next_event_date: dt.date | None, printed_bid: float | None = None,
          quote_age_s: float | None = None, profile: object = None,
          close_before_end_min: float | None = None,
          floor_peak: float | None = None,
          stale_sale_before_end_min: float | None = None,
          stop_previous_bid: float | None = None,
          stop_memory: bool = False) -> ExitDecision:
    """The long-term strategy's exit verdict for one held lot, this cycle.

    ``config`` is the live configuration (a :class:`tbot.paper_trading.compute.long_term.LongTermProfile` is
    built from it, unless ``profile`` already supplies one -- the engine may pass either).
    ``printed_bid``/``quote_age_s`` are the SAME values ``Engine._run_exits`` already computes
    for ``should_exit`` (the printed bid off this cycle's quote, and its age); passing them here
    too is what lets this module reuse ``fresh_printed_bid`` safely rather than selling off a
    modelled or stale price. ``close_before_end_min`` is the flatten window in minutes before the
    close (the engine passes its release-aware ``_rules_at(now).close_before_end_min``); ``None``,
    the default, means "no window", so a caller that does not know it gets the earlier-day half of
    the same-day rule only. ``floor_peak`` is the engine's memory of the highest fresh printed bid since this lot's fill
    (LONG-TERM-PROFIT-FLOOR, :func:`next_floor_peak`); ``None`` (the default: every caller that keeps no memory) makes the
    profit-floor rung inert. ``stale_sale_before_end_min`` is the lead in minutes before the close for the close sale off the
    last known bid (LONG-TERM-SESSION-END-STALE, :func:`stale_sale_before_end_min`); ``None`` (the default: every caller but the live
    exit stage) leaves the due-and-blind HOLD exactly as it was. ``stop_previous_bid`` and ``stop_memory`` are the engine's memory
    for the stop's second reading (LONG-TERM-STOP-2READINGS, :func:`next_stop_reading`): the previous fresh printed bid of this lot,
    and whether the engine has a reading path for it (a lot opened since this process started). ``stop_memory`` False (the default:
    every caller that keeps no memory, and a lot opened before the process) is the plain stop, sold at the first fresh reading at or
    under the line. Never raises outward for a bad ``config`` value (the profile reader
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
    # Not for a lot opened today while the R17 same-day allowance is on: the same-day sale (rung 7)
    # sells it before the close (R17-EVERY-REPORT, 21 Nov 2026).
    if next_event_date is not None:
        lead_days = (next_event_date - now.astimezone(ET).date()).days
        if (0 <= lead_days <= prof.event_flatten_lead_days
                and not _lot_opened_today_is_sold_today(prof, now, opened_at)):
            bid = fresh_printed_bid(sellable, printed_bid, quote_age_s, _STALE_QUOTE)
            if bid is not None:
                return ExitDecision(
                    LongTermExitReason.EVENT_FLATTEN,
                    f"{lead_days} calendar day(s) from a known Tesla earnings/deliveries date, "
                    f"inside the {prof.event_flatten_lead_days}-day lead; flattened regardless "
                    f"of profit or loss", urgency="immediate")
            stale = _stale_sale_for_a_hold(prof, now, opened_at, close_before_end_min, entry_price, sellable, printed_bid,
                                           quote_age_s, stale_sale_before_end_min,
                                           f"the event flatten is due ({lead_days} day(s) out)")
            if stale is not None:
                return stale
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
            stale = _stale_sale_for_a_hold(prof, now, opened_at, close_before_end_min, entry_price, sellable, printed_bid,
                                           quote_age_s, stale_sale_before_end_min,
                                           f"the max hold is reached ({held_days:.1f} calendar days held)")
            if stale is not None:
                return stale
            return ExitDecision(
                ExitReason.HOLD,
                f"max-hold reached ({held_days:.1f} days) but no fresh printed bid to sell "
                f"against this cycle")

    # 5/6. Take-profit, then stop -- both read off the SAME fresh, printed bid (never the mark
    # alone, and never a stale or modelled price): CLAUDE.md section 4, "the tier sells only off
    # a fresh, printed bid". Both are decided BEFORE the same-day rung below is even read, so a
    # fault in that rung cannot skip them (`test_a_fault_in_the_new_rung_skipped_the_stop`).
    bid = fresh_printed_bid(sellable, printed_bid, quote_age_s, _STALE_QUOTE)
    pending_stop: str | None = None
    if bid is not None:
        gain_fraction = (bid - entry_price) / entry_price
        if _reached_target(gain_fraction, prof.take_profit_fraction):
            return ExitDecision(
                LongTermExitReason.TARGET,
                f"fresh printed bid ${bid:.2f} is {gain_fraction:+.1%} of the ${entry_price:.2f} "
                f"paid, at or above the {prof.take_profit_fraction:.0%} target")
        if _reached_stop(gain_fraction, prof.stop_fraction):
            head = (f"fresh printed bid ${bid:.2f} is {gain_fraction:+.1%} of the ${entry_price:.2f} "
                    f"paid, at or below the -{prof.stop_fraction:.0%} stop")
            # LONG-TERM-STOP-2READINGS (27 Nov 2026): the stop waits for a SECOND fresh reading at or under the line, unless the bid is at
            # the hard line. The head above is the old sentence word for word (INV-03 `paid_of` and `stop_pair.real_stop` parse it);
            # a clause is appended. A first reading does NOT return: the same-day sale and the profit floor below still decide.
            if not (prof.stop_second_reading and stop_memory is True):
                return ExitDecision(LongTermExitReason.STOP, head, urgency="immediate")
            if _reached_stop(gain_fraction, prof.stop_hard_fraction):
                return ExitDecision(
                    LongTermExitReason.STOP,
                    head + f"; at or below the -{prof.stop_hard_fraction:.0%} line, sold at once", urgency="immediate")
            if (_real_price(stop_previous_bid)
                    and _reached_stop((float(stop_previous_bid) - entry_price) / entry_price, prof.stop_fraction)):
                return ExitDecision(
                    LongTermExitReason.STOP,
                    head + f"; the second fresh reading in a row at or below it (the one before was ${float(stop_previous_bid):.2f})",
                    urgency="immediate")
            pending_stop = (f"fresh printed bid ${bid:.2f} is {gain_fraction:+.1%} of the ${entry_price:.2f} paid: the first fresh "
                            f"reading at or under the -{prof.stop_fraction:.0%} stop line; sold at the next fresh reading at or under "
                            f"it, or at once at -{prof.stop_hard_fraction:.0%}")

    # 7. Same-day sale (LONG-TERM-SAME-DAY): the LAST rung. A reading that raises is a HOLD that
    # says so, never an exception out of this function: the engine's per-position `try` would
    # otherwise skip this lot's whole exit check for the cycle.
    due: str | None = None
    unreadable = ""
    try:
        due = _same_day_due(prof, now, opened_at, close_before_end_min)
    except Exception as exc:
        log.exception("long_term same-day rule could not be read; the lot is held this cycle "
                      "(the target and the stop were already decided)")
        unreadable = (f"; the same-day rule could not be read ({type(exc).__name__}: {exc}), so "
                      f"it did not sell this cycle")
    if due is not None:
        if bid is None:
            stale = None
            if stale_sale_before_end_min is not None:
                try:
                    stale = _stale_close_sale(now, entry_price, sellable, printed_bid, quote_age_s,
                                              stale_sale_before_end_min, due)
                except Exception:
                    log.exception("long_term close sale off an old print could not be read; the lot is held this cycle "
                                  "(the target and the stop were already decided)")
            if stale is not None:
                return stale
            return ExitDecision(
                ExitReason.HOLD,
                f"same-day sale due ({due}), no fresh printed bid to sell against this cycle; "
                f"held, and asked again every cycle")
        return ExitDecision(
            LongTermExitReason.SESSION_END,
            f"same-day sale: {due}; sold at the fresh printed bid ${bid:.2f}, "
            f"{(bid - entry_price) / entry_price:+.1%} of the ${entry_price:.2f} paid",
            urgency="immediate")
    if bid is None:
        return ExitDecision(ExitReason.HOLD,
                            "no fresh printed bid to sell against this cycle" + unreadable)
    gain_fraction = (bid - entry_price) / entry_price
    # 7a. Profit floor (LONG-TERM-PROFIT-FLOOR): after EVERY other rung, so it can only turn a HOLD into a sale. An armed lot
    # (a fresh printed bid has been at or above the arm since the fill) is sold at the first fresh printed bid at or below
    # the level. `floor_peak` None, not a real number or a lot never armed is inert: unknown is not armed. The same fresh
    # printed bid that arms a lot in one cycle cannot sell it in that cycle, because the level is below the arm.
    if (prof.profit_floor_enabled and _real_price(floor_peak)
            and _reached_arm((float(floor_peak) - entry_price) / entry_price, prof.profit_floor_arm)
            and _at_floor(gain_fraction, prof.profit_floor_level)):
        return ExitDecision(
            LongTermExitReason.PROFIT_FLOOR,
            f"profit floor: the highest fresh printed bid since the fill was ${float(floor_peak):.2f}, "
            f"{(float(floor_peak) - entry_price) / entry_price:+.1%} of the ${entry_price:.2f} paid, at or above the "
            f"{prof.profit_floor_arm:.0%} arm; the fresh printed bid ${bid:.2f} is {gain_fraction:+.1%}, at or below "
            f"the {prof.profit_floor_level:+.0%} floor" + unreadable, urgency="immediate")
    if pending_stop is not None:
        return ExitDecision(ExitReason.HOLD, pending_stop + unreadable)
    return ExitDecision(
        ExitReason.HOLD,
        f"fresh printed bid ${bid:.2f} is {gain_fraction:+.1%} of the ${entry_price:.2f} paid; "
        f"inside the target/stop band" + unreadable)
