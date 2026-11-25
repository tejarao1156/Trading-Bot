"""Short, plain-English rulebooks for the 4 live strategies, prompt-sized.

**What this is.** One short paragraph per live strategy -- ``opening_drive``, ``macd_rsi``,
``long_term``, ``signal_desk`` (the same four keys :data:`tbot.learning.tier_promotion.
STRATEGIES` already uses) -- distilled by hand from each strategy's own real compute module:
what it watches, what it buys and how it picks a direction, what makes it refuse to buy, and
(briefly, or by pointer when the exit lives in a shared module) when/why it sells. Every
sentence here was checked against the source it describes; none is a guess or a cleaned-up
restatement of something the code does not actually say. The sources read:
:mod:`tbot.shadow_learning.compute.opening_drive`, :mod:`tbot.shadow_learning.compute.macd_rsi`,
:mod:`tbot.paper_trading.compute.long_term`, :mod:`tbot.shadow_learning.compute.signal_desk`
(and, for ``signal_desk``'s five sub-signals, :mod:`tbot.shadow_learning.research.lab_signals`).

**Why this exists now.** The project is building toward an LLM council that reads each live
strategy's own context and debates whether it is working. The council needs a short rulebook
it can put in a prompt; today that rulebook exists only as long, narrative module docstrings
(hundreds of lines each, as the files above show), which is too much to paste into a prompt
budget and was never written to be excerpted. This module is the missing extraction step.

**Write-only infrastructure, by design -- nothing calls this yet.** The council itself does
not exist yet, so nothing in :mod:`tbot.app` or :mod:`tbot.web.api` reaches this module. That
is the same shape several other modules in this repository already ship in deliberately ahead
of their eventual reader (``scripts/dead_symbols_baseline.txt`` carries the standing precedent
and the convention for marking a symbol "pending" on its owning task rather than wired-in
early or deleted). This module's own two public names are expected to need the same "pending"
treatment in that baseline file the first time ``scripts/validate_requirements.py --dead`` is
run against a tree that includes them, until the council lands and calls :func:`rulebook_for`.

**Simplification, stated rather than hidden.** A rulebook here is deliberately not the whole
truth: each strategy's real module carries re-fire cooldowns, config-driven bounds, prod-vs-paper
pinning, and (for ``long_term`` and ``signal_desk``) an exit ladder that lives in a separate
module entirely. Where that detail would blow the prompt budget without changing the strategy's
basic shape, it is named rather than spelled out (e.g. "its own re-fire rules" instead of the
exact cooldown formula) -- CLAUDE.md's own data-honesty rule (section 2) governs the one thing
this module must never do instead: it must never state a number or a condition that is not
really in the code, and must never fabricate a rulebook for a strategy it has none for.

**The data-honesty convention this module follows for an unknown strategy name.**
:func:`rulebook_for` returns ``None``, never ``""`` and never a made-up default, for any name
that is not one of the four keys above -- "unknown is not zero" (CLAUDE.md section 2), applied
to a mapping lookup instead of a market quote.
"""

from __future__ import annotations

from types import MappingProxyType

__all__ = ["STRATEGY_RULEBOOKS", "rulebook_for"]


_RULEBOOKS: dict[str, str] = {
    "opening_drive": (
        "Watches TSLA's percent move from the official session open, read off the newest "
        "available intraday bar, inside a daily entry window starting about one minute after "
        "the open (09:31 ET); the window's width and the move threshold are config-driven "
        "(0.15% on paper; a separate, stricter prod default exists but this strategy never "
        "actually runs on prod). Once "
        "the move clears the threshold, it buys in that direction -- a call on an up move, a "
        "put on a down move -- taking the nearest legal expiry's highest-|delta| contract that "
        "clears cost, spread, liquidity, and budget checks; it refuses the session rather than "
        "substitute a cheaper tenor if its target expiry is flagged 'rich' by the volatility "
        "surface. It fires once a day by default (narrow re-fire rules allow more only on a "
        "cooldown gap or a meaningfully changed move). It will NOT buy: outside the window; "
        "before the threshold clears; on a prod profile or with learning_mode off (lab-only, "
        "never real money); with dry-run off and no reading of where orders go; or, if an "
        "optional chart gate is set to 'veto', when the 5-minute MACD/EMA/RSI chart disagrees "
        "with the move or cannot be read. Selling is not decided here -- an opened lot goes to "
        "the shared should_exit exit ladder (tbot.risk.exits), the same one every other "
        "strategy's lot uses."
    ),
    "macd_rsi": (
        "Watches the newest CLOSED 5-minute bar's RSI(14) and MACD(12,26,9) histogram. A CALL "
        "needs RSI at or under a low line (30) AND the histogram below zero AND just turned up "
        "(risen from the prior bar, which had not itself been rising); a PUT is the exact "
        "mirror at a high line (70). A market judged flat -- ADX(14) under a floor (20) -- "
        "throws the signal out as 'flat-ignored' rather than dropping it silently, matching the "
        "operator's own 'detect when flat and ignore'. A qualifying signal must also be within "
        "one bar of its close and under the day's fire cap, inside a signal window (roughly "
        "09:35-15:00). It buys a call on a CALL signal, a put on a PUT signal, sharing the "
        "opening drive's own contract picker. It does NOT buy on: stale/warming/missing bars; "
        "RSI sitting between the two lines; a histogram that hasn't turned the right way; a "
        "flat market; a signal older than one bar; or an already-spent daily fire cap. Selling "
        "has its own rule in this same module: a CALL lot sells when RSI crosses back up "
        "through an exit line (50) or the histogram turns down on a bar that closed after the "
        "fill; a PUT lot is the mirror -- the sale itself only executes while the lot is in "
        "profit (tbot.risk.exits)."
    ),
    "long_term": (
        "Watches this strategy's OWN read of TSLA's move from the official open on the "
        "one-minute tape -- copied from the opening drive's rule (same 0.15% threshold, "
        "roughly 09:31-15:30 window, bars no more than 3 minutes stale) but deliberately "
        "decoupled, so a change to the drive cannot silently change what this strategy buys; "
        "this direction source is explicitly unproven at a multi-week holding horizon. An up "
        "move buys a call, a down move a put, picking the contract nearest a 28-DTE target "
        "(within a 14-90 DTE band) with |delta| closest to 0.35, under a per-contract cost cap "
        "(default $1,000) and a total capital envelope across its open lots (default $2,000), "
        "only if liquid and not already held or on a re-buy cooldown. It does NOT buy: in "
        "live/real-money mode (pinned off entirely on a prod profile); outside its own "
        "direction window; with no fresh closed bar; while under its own 0.15% threshold; once "
        "its daily fire cap is spent; or when nothing in the DTE/delta/cost/liquidity band "
        "survives, including a full capital envelope. Selling lives in "
        "tbot.paper_trading.risk.long_term_exits: a take-profit fraction "
        "(default 15%) or stop fraction (default 20%); a profit floor "
        "(long_term_profit_floor_enabled) sells a lot once up 10% that falls back to its price "
        "paid; while long_term_same_day_only is on (the "
        "paper default) every lot is also sold the day it is bought, inside the "
        "session-end flatten window, and no new entry opens in the last 10 minutes before it; a "
        "due lot that still has no fresh printed bid in the last 10 minutes before the close "
        "(long_term_session_end_stale_ok) is offered for sale under the last known bid of the "
        "day, instead of being carried overnight; a "
        "45-day max hold and an early flatten ahead of an earnings/deliveries event remain as "
        "backstops."
    ),
    "signal_desk": (
        "Runs five signal generators from the Strategy Lab's own research library, each also "
        "run as its exact directional opposite ('_inverted'), ten tags total: conviction (the "
        "desk's own combined news+chart reading); momentum (the 5-minute chart alone, firing "
        "only when price is rising-and-overbought or falling-and-oversold); mean_reversion "
        "(textbook contrarian -- RSI<=30 reads up, RSI>=70 reads down, deliberately momentum's "
        "opposite); macd_cross (a fresh MACD histogram zero-crossing, direction = the cross); "
        "negative_gamma (momentum's own reading, but only while dealers are estimated to be "
        "short gamma). Each '_inverted' tag takes the opposite side of its parent. Any tag "
        "whose reading names a clear direction and clears the acting threshold (capped by the "
        "capability ladder and, for chart-carried readings, a separate chart cap) buys that "
        "direction -- a call for up, a put for down -- through the same scorer, repricer and "
        "cost gate every live proposer shares. It does NOT buy when: that signal's own switch "
        "is off; the reading is missing, unclear, or errors out; confidence doesn't clear the "
        "threshold; the same tag fired the same direction too recently; the shared paper-only "
        "money gate refuses (a prod/real-money profile, or dry-run off with an unknown order "
        "destination); or no contract on the needed side survives the cost gate. Selling is "
        "not in this module: the shared should_exit exit ladder (tbot.risk.exits) manages "
        "every fired lot."
    ),
}

STRATEGY_RULEBOOKS: MappingProxyType[str, str] = MappingProxyType(_RULEBOOKS)
"""One short, plain-English, prompt-sized rulebook per live strategy, keyed by the same
strategy name :data:`tbot.learning.tier_promotion.STRATEGIES` uses. Read-only (a
:class:`types.MappingProxyType`) so a caller cannot mutate the module's own copy -- the risk a
plain ``dict`` carries once more than one reader holds a reference to it."""


def rulebook_for(strategy: str) -> str | None:
    """The rulebook for ``strategy``, or ``None`` for a name that is not one of the four.

    ``None``, never ``""`` and never a fabricated default -- CLAUDE.md section 2's own rule
    ("unknown is not zero") applied to this lookup: a caller that mishandles ``None`` here is a
    caller bug to fix, not a reason to hand back a value that looks like an answer and is not
    one for a strategy this module has never read.
    """
    return STRATEGY_RULEBOOKS.get(strategy)
