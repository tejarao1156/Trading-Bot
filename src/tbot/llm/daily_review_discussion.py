"""The daily review's open discussion: real numbers, one free-text reply, never parsed.

The operator's own words, this session (9 Nov 2026): "we need to send all the trades,
whatever we have done, or if we didn't do any trades... this was the data how we did...
all the gex values... Let them discuss. So that we can make it better... wanted this to
be done every day." :mod:`tbot.llm.daily_review`'s own two closed questions (built 9 Nov
2026, earlier the same day) already cover "was today reasonable" and "was the funnel too
strict" -- both bucketed, both closed yes/no/objection answers. This module is a THIRD,
different thing: real dollar figures, real GEX numbers, real per-trade readings, and an
OPEN question with no enum to parse the reply into at all.

**Why a free-text reply is the safer shape here, not a looser one.** Every other
model-facing question in this package (CLAUDE.md section 3) is closed specifically so a
malformed reply can be told apart from a considered one. An open discussion has no closed
vocabulary to parse into, so this module does not try: :class:`DiscussionReply` has
exactly one field a model's own words land in (``text``, capped, never executed, never
fed back into a decision), and nothing here ever calls :func:`json.loads` on the model's
reply or reaches for an enum. The absence of a parser is the safety property, not a gap.

**Why this prompt may carry real numbers where the other two may not.** CLAUDE.md
section 3 ("every prompt is public") still applies -- this is still a free-tier call,
still redacted the same way, still sent through :mod:`tbot.llm.daily_review_client` and
the same gate. What changed is the operator's own explicit instruction to stop bucketing
and send the real trade P&L, the real GEX series and the real decision-time readings
behind today's trades, by name, in this same session. ``build_discussion_prompt`` is the
one function in this package allowed to format a dollar figure or a real GEX number into
a prompt; the other two questions' own builders are unchanged and still carry neither.

**OCC symbols are still never sent, on purpose, even now.** A real dollar figure is
public information about a paper account's own trading; a contract identifier is not
information the panel's discussion needs, and :mod:`tbot.llm.daily_review_inputs`'s own
``occ_symbol`` fields are decomposed here into strike/right/dte before they reach any
prompt text -- never passed through whole, and never relying on
:func:`tbot.llm.client.redact`'s own OCC pattern to catch what this module could simply
not produce in the first place. Checked structurally in
``tests/test_daily_review_discussion_redaction.py``, in the same style
``tests/test_daily_review_redaction.py`` already checks the other two prompts.

**Yesterday's own discussion, fed back as context, text only.** Every board in this
package starts cold each day -- confirmed by reading ``daily_review_board.py``,
``jev_trade_board.py`` and ``param_council_board.py``: none reads a prior day's own
verdict back into a later prompt. ``prior_note`` is this module's one departure from
that: the operator asked for this to run "every day... so we can keep on improving",
which only means something if one day's discussion can see the last one. It is plain
text, capped at :data:`PRIOR_NOTE_MAX_CHARS`, with no numeric field of its own -- feeding
it forward is not a new path to a decision, because nothing downstream of this module's
own free-text board ever reads it as anything but words for the NEXT prompt or a human.

**This never applies anything.** Same structural guarantee as
:mod:`tbot.llm.daily_review`: nothing here writes a settings row, reads a broker, or is
on the real/paper order path's import closure
(``tests/test_daily_review_discussion_cannot_reach_the_live_desk.py``, extending
``tests/test_daily_review_cannot_reach_the_live_desk.py``'s own NEW_MODULES list). The
only thing a caller does with a :class:`DiscussionReply` is write it to
:mod:`tbot.llm.daily_review_discussion_board`, read by nothing on the trading path.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from tbot.llm.daily_review_inputs import (
    ClosedTradeNote,
    GexSeriesNote,
    MarketDetailSummary,
    ShadowFireNote,
)

__all__ = [
    "MAX_DISCUSSION_OUT_TOKENS",
    "MAX_FIRES_SHOWN",
    "MAX_PROMPT_CHARS",
    "MAX_TRADES_SHOWN",
    "PRIOR_NOTE_MAX_CHARS",
    "REPLY_MAX_CHARS",
    "DiscussionReply",
    "build_discussion_prompt",
    "clean_reply",
]

MAX_PROMPT_CHARS = 4000
"""Four times :mod:`tbot.llm.daily_review`'s own ``MAX_PROMPT_CHARS`` -- this prompt
carries real trade/GEX/feature data where that module's two carry word buckets and
counts, so it is allowed more room, still capped rather than unbounded."""

REPLY_MAX_CHARS = 1500
"""A generous paragraph or two, logged for a human to read -- not a page. Capped so one
unusually verbose model cannot make the board, or the day's own token total, unbounded."""

PRIOR_NOTE_MAX_CHARS = 400
"""How much of yesterday's own discussion (one representative model's reply, chosen by
the caller) is carried forward as context -- capped well below :data:`REPLY_MAX_CHARS`
so "yesterday's context" cannot itself grow the prompt without bound over many days; it
is one day's note, never an accumulated history."""

MAX_DISCUSSION_OUT_TOKENS = 700
"""Larger than :data:`tbot.llm.daily_review.REVIEW_MAX_OUT_TOKENS` (300): an open
discussion reply is prose, not one JSON object with three short fields."""

MAX_TRADES_SHOWN = 8
MAX_FIRES_SHOWN = 10
"""Bounded for the same reason :data:`tbot.llm.daily_review_inputs.MARKET_DETAIL_TOP_N`
is: a strategy with 40 shadow fires in one day is a real day this module has seen in
testing, and showing all 40 would not make the discussion better, only longer and
costlier. The board itself still holds every trade and fire regardless -- only the
PROMPT is bounded; nothing is dropped from what is recorded, only from what is sent."""

_OCC_RE = re.compile(r"^[A-Z]{1,6}(\d{6})([CP])(\d{8})$")


@dataclass(frozen=True, slots=True)
class DiscussionReply:
    """One model's open-ended reply. **Exactly one field a model's own words land
    in, and it is never parsed into anything else.** Checked by introspecting
    :func:`dataclasses.fields`, not by trusting this docstring, in
    ``tests/test_daily_review_discussion_cannot_originate_a_value.py``.
    """

    model_id: str
    text: str

    def __post_init__(self) -> None:
        if not isinstance(self.model_id, str) or not self.model_id:
            raise TypeError("model_id must be non-empty text")
        if not isinstance(self.text, str):
            raise TypeError("text must be text")
        if len(self.text) > REPLY_MAX_CHARS:
            raise ValueError(f"text is {len(self.text)} characters; "
                             f"the limit is {REPLY_MAX_CHARS}")


def clean_reply(model_id: str, raw: str) -> DiscussionReply | None:
    """A model's raw reply content, capped and stripped, or ``None`` for an empty
    one. There is no "malformed" case to detect here the way the closed questions
    have one -- any non-empty text IS a usable reply, by this module's own design
    (see the module docstring: the absence of a parser is the point)."""
    if not isinstance(model_id, str) or not model_id:
        return None
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text:
        return None
    return DiscussionReply(model_id, text[:REPLY_MAX_CHARS])


def _decompose_occ(occ_symbol: str) -> tuple[str, str, float] | None:
    """``(expiry_label, right_word, strike)`` from an OCC symbol, or ``None`` for
    anything not in that exact shape -- never the symbol itself, which this
    function exists specifically so no caller needs to pass through whole."""
    match = _OCC_RE.match(occ_symbol)
    if match is None:
        return None
    date_part, right, strike_part = match.groups()
    try:
        yy, mm, dd = int(date_part[:2]), int(date_part[2:4]), int(date_part[4:6])
    except ValueError:
        return None
    expiry = f"20{yy:02d}-{mm:02d}-{dd:02d}"
    right_word = "call" if right == "C" else "put"
    strike = int(strike_part) / 1000.0
    return expiry, right_word, strike


def _trade_line(trade: ClosedTradeNote) -> str:
    parsed = _decompose_occ(trade.occ_symbol)
    contract = (f"{parsed[0]} {parsed[1]} ${parsed[2]:g}" if parsed is not None
               else "a contract")
    legs = []
    for label, value in (("move", trade.move_usd), ("IV change", trade.volatility_usd),
                         ("decay", trade.decay_usd), ("spread", trade.spread_usd),
                         ("fill quality", trade.venue_fill_usd)):
        if value is not None:
            legs.append(f"{label} ${value:+.2f}")
    net = f"${trade.net:+.2f} net" if trade.net is not None else "net unknown"
    legs_text = f" ({', '.join(legs)})" if legs else ""
    features_text = ""
    if trade.entry_features:
        readings = ", ".join(f"{name}={value:g}" for name, value in trade.entry_features)
        features_text = f"; its own entry reading was {readings}"
    greeks = []
    for label, value in (("delta", trade.delta), ("theta", trade.theta),
                         ("gamma", trade.gamma), ("vega", trade.vega), ("iv", trade.iv)):
        if value is not None:
            greeks.append(f"{label}={value:g}")
    greeks_text = f"; entry greeks: {' '.join(greeks)}" if greeks else ""
    return f"- {contract}, status {trade.status}, {net}{legs_text}{features_text}{greeks_text}"


def _fire_line(fire: ShadowFireNote) -> str:
    strike = f"${fire.strike:g}" if fire.strike is not None else "an unknown strike"
    right_word = "call" if fire.right == "C" else "put" if fire.right == "P" else fire.right
    dte_text = f", {fire.dte} DTE" if fire.dte is not None else ""
    if fire.risk_allowed:
        outcome = (f"allowed, resolved {fire.resolution}" if fire.resolved and fire.resolution
                  else "allowed, not yet resolved")
    else:
        outcome = f"refused ({fire.refusing_rule})" if fire.refusing_rule else "refused"
    return f"- {right_word} {strike}{dte_text}: {outcome}"


def build_discussion_prompt(strategy: str, day_iso: str, *,
                            trades: Sequence[ClosedTradeNote] = (),
                            fires: Sequence[ShadowFireNote] | None = None,
                            gex: GexSeriesNote | None = None,
                            market_detail: MarketDetailSummary | None = None,
                            prior_note: str | None = None,
                            refused_by_confidence: int | None = None) -> str | None:
    """The redacted-by-construction prompt for the open discussion, or ``None`` when
    ``strategy``/``day_iso`` are not plain strings. Unlike
    :func:`tbot.llm.daily_review.build_trades_prompt`, this one DOES carry real
    dollar figures and real GEX numbers -- the operator's own explicit instruction
    this session -- but never an OCC symbol, an account balance or anything this
    module's own data classes do not themselves carry (there is no parameter here
    for one; see ``test_an_account_balance_is_never_a_parameter_this_module_can_
    even_accept`` in the redaction test file for the structural check).

    ``refused_by_confidence`` (DAILY-REVIEW-CONFIDENCE-COUNT, 10 Nov 2026) is a SEPARATE,
    labelled count of the checks the strategy's own confidence gate refused before any
    candidate reached its risk rules (:meth:`tbot.llm.daily_review_inputs.ReviewInputsDoor.
    confidence_refusals`; a lower bound). Context only, never one of ``fires``. Without it, a
    day the gate refused ~100 checks read "evaluated no candidates at all today". ``None``
    (a strategy with no such count) leaves the prompt exactly as it was; a value that is not
    a non-negative integer is treated as ``None``.
    """
    if not isinstance(strategy, str) or not strategy:
        return None
    if not isinstance(day_iso, str) or not day_iso:
        return None
    refused = (refused_by_confidence
               if isinstance(refused_by_confidence, int)
               and not isinstance(refused_by_confidence, bool) and refused_by_confidence >= 0
               else None)

    lines = [
        "A paper-trading options bot's end-of-day review shares one strategy's real "
        "data for today with a panel of models. This is advisory only: nothing here "
        "is applied automatically, and your reply is logged for a human to read, "
        "never executed or turned into a number by any code. Discuss freely in "
        "plain prose -- there is no fixed format to follow.\n",
        f"Strategy: {strategy}",
        f"Trading day: {day_iso}",
    ]

    if gex is not None:
        parts = []
        if gex.open_total_gex is not None:
            parts.append(f"opened at {gex.open_total_gex:,.0f}")
        if gex.close_total_gex is not None:
            parts.append(f"closed at {gex.close_total_gex:,.0f}")
        if gex.high_total_gex is not None and gex.low_total_gex is not None:
            parts.append(f"ranged {gex.low_total_gex:,.0f} to {gex.high_total_gex:,.0f}")
        if gex.close_zero_gamma_level is not None:
            parts.append(f"zero-gamma level at the close {gex.close_zero_gamma_level:g}")
        if parts:
            lines.append("Today's total GEX (dealer gamma exposure): " + "; ".join(parts) + ".")

    if market_detail is not None:
        if market_detail.last_spot is not None:
            lines.append(f"Underlying's last recorded price today: {market_detail.last_spot:g}.")
        if market_detail.top_gex_strikes:
            strikes = ", ".join(f"${s:g} ({g:+,.0f})" for s, g in market_detail.top_gex_strikes)
            lines.append(f"Largest gamma concentrations by strike today: {strikes}.")
        if market_detail.top_flow_contracts:
            flow = ", ".join(
                f"{'call' if r == 'C' else 'put' if r == 'P' else r} ${s:g} (vol {v:,.0f})"
                for s, r, v in market_detail.top_flow_contracts)
            lines.append(f"Highest-volume contracts today: {flow}.")

    if trades:
        lines.append(f"\n{strategy} closed {len(trades)} trade(s) today:")
        lines.extend(_trade_line(t) for t in trades[:MAX_TRADES_SHOWN])
        if len(trades) > MAX_TRADES_SHOWN:
            lines.append(f"  ...and {len(trades) - MAX_TRADES_SHOWN} more, not shown here.")
    else:
        lines.append(f"\n{strategy} closed no trades today.")

    if fires is not None:
        if fires:
            lines.append(f"\nEvery candidate {strategy} evaluated today ({len(fires)} total):")
            lines.extend(_fire_line(f) for f in fires[:MAX_FIRES_SHOWN])
            if len(fires) > MAX_FIRES_SHOWN:
                lines.append(f"  ...and {len(fires) - MAX_FIRES_SHOWN} more, not shown here.")
        elif refused:
            lines.append(f"\nNo {strategy} candidate reached the risk rules today.")
        else:
            lines.append(f"\n{strategy} evaluated no candidates at all today.")

    if refused is not None:
        lines.append(
            f"Separately, {strategy}'s own confidence gate refused at least {refused} "
            f"check(s) today before any candidate reached its risk rules (what-if rows "
            f"recorded for learning only, capped at a daily sample, never traded and not "
            f"part of the candidates above)."
            if refused else
            f"Separately, {strategy}'s own confidence gate recorded no refusals today.")

    if prior_note:
        lines.append(f"\nYesterday's own discussion for {strategy} noted: "
                     f"{prior_note[:PRIOR_NOTE_MAX_CHARS]}")

    lines.append(
        "\nDiscuss: what does today's data say is working well for this strategy, what "
        "looks wrong or worth questioning, and do any of today's own specific readings "
        "(an RSI/MACD/ADX value, an evidence score, a GEX level) look like a real "
        "candidate worth tuning given what actually happened -- or is there not enough "
        "here yet to say? Be concrete and reference the numbers above; this is a "
        "discussion for a human to read, not a decision.")

    return "\n".join(lines)[:MAX_PROMPT_CHARS]
